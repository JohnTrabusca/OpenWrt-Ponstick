// SPDX-License-Identifier: GPL-2.0-only
/*
 * MaxLinear PRX300 / PRX126 MPE Hardware Flow Offload (nf_flow_table / TC_SETUP_FT)
 *
 * Bridges Linux netfilter flowtable hardware offload (TC_SETUP_FT / cls_flower)
 * to the PRX300 MPE firmware HAL (prx300_mpe_hal.ko).
 */

#include <linux/module.h>
#include <linux/kernel.h>
#include <linux/netdevice.h>
#include <linux/etherdevice.h>
#include <linux/if_ether.h>
#include <linux/if_vlan.h>
#include <linux/if_pppox.h>
#include <linux/ppp_defs.h>
#include <linux/ip.h>
#include <linux/ipv6.h>
#include <linux/tcp.h>
#include <linux/udp.h>
#include <linux/rhashtable.h>
#include <linux/slab.h>
#include <linux/workqueue.h>
#include <linux/mutex.h>
#include <linux/delay.h>
#include <net/pkt_cls.h>
#include <net/flow_offload.h>
#include <net/datapath_api.h>
#include <net/switch_api/gsw_dev.h>

#include <net/ppa/ltq_mpe_api.h>
#include <net/ppa/avm_mpe_api.h>

/*
 * MPE firmware may still be reading session_action / templ_buf briefly after
 * mpe_del_session_v{4,6}(). Keep a 250ms grace period before freeing memory.
 */
#define MPE_FREE_GRACE_PERIOD	(HZ >> 2)
#define MPE_MAX_TEMPL_LEN	64

extern int (*prx300_mpe_setup_tc_hook)(struct net_device *dev,
				       enum tc_setup_type type,
				       void *type_data);

struct mpe_flow_entry {
	struct rhash_head node;
	unsigned long cookie;
	bool is_v6;
	union {
		struct ipv4_hash_auto_key v4;
		struct ipv6_hash_auto_key v6;
	} key;
	unsigned long hw_entry;
	struct session_mib last_mib;
	unsigned long last_used;
	u8 templ_buf[MPE_MAX_TEMPL_LEN];
	struct session_action action;
	struct list_head free_list_node;
	unsigned long erase_time;
};

struct mpe_flow_parse {
	u8 eth_dst[ETH_ALEN];
	u8 eth_src[ETH_ALEN];
	bool has_eth_dst;
	bool has_eth_src;

	struct {
		__be16 proto;
		u16 vid;
	} vlan_push[2];
	u8 vlan_push_num;
	u8 vlan_pop_num;

	bool pppoe_push;
	u16 pppoe_sid;

	__be16 src_port;
	__be16 dst_port;
	__be16 new_src_port;
	__be16 new_dst_port;

	union {
		struct {
			__be32 saddr;
			__be32 daddr;
			__be32 new_saddr;
			__be32 new_daddr;
		} v4;
		struct {
			struct in6_addr saddr;
			struct in6_addr daddr;
			struct in6_addr new_saddr;
			struct in6_addr new_daddr;
		} v6;
	};

	struct net_device *odev;
	u32 priority;
	bool has_priority;
};

static const struct rhashtable_params mpe_flow_ht_params = {
	.head_offset = offsetof(struct mpe_flow_entry, node),
	.key_offset = offsetof(struct mpe_flow_entry, cookie),
	.key_len = sizeof(unsigned long),
	.automatic_shrinking = true,
};

static struct rhashtable mpe_flow_table;
static DEFINE_MUTEX(mpe_flow_mutex);

static struct kmem_cache *mpe_sess_cache;
static LIST_HEAD(mpe_free_list);
static DEFINE_SPINLOCK(mpe_free_lock);
static struct delayed_work mpe_free_work;

static LIST_HEAD(mpe_block_cb_list);

static void mpe_free_worker(struct work_struct *work)
{
	struct mpe_flow_entry *entry, *tmp;

	spin_lock(&mpe_free_lock);
	list_for_each_entry_safe(entry, tmp, &mpe_free_list, free_list_node) {
		if (time_is_after_eq_jiffies(entry->erase_time)) {
			schedule_delayed_work(&mpe_free_work,
					      entry->erase_time - jiffies + 1);
			spin_unlock(&mpe_free_lock);
			return;
		}
		list_del(&entry->free_list_node);
		kmem_cache_free(mpe_sess_cache, entry);
	}
	spin_unlock(&mpe_free_lock);
}

static void mpe_entry_delete_hw(struct mpe_flow_entry *entry)
{
	entry->action.entry_vld = 0;
	mb();

	if (entry->is_v6)
		mpe_del_session_v6(&entry->key.v6, entry->hw_entry);
	else
		mpe_del_session_v4(&entry->key.v4, entry->hw_entry);

	entry->erase_time = jiffies + MPE_FREE_GRACE_PERIOD;
	spin_lock(&mpe_free_lock);
	list_add_tail(&entry->free_list_node, &mpe_free_list);
	spin_unlock(&mpe_free_lock);
	schedule_delayed_work(&mpe_free_work, MPE_FREE_GRACE_PERIOD);
}

static void mpe_mangle_eth(const struct flow_action_entry *act,
			   struct mpe_flow_parse *p)
{
	u32 val = act->mangle.val;
	u32 mask = ~act->mangle.mask;
	u32 offset = act->mangle.offset;
	u8 buf[12];
	u32 cur;

	if (offset > 8 || (offset & 1))
		return;

#ifdef __BIG_ENDIAN
	/*
	 * nf_flow_table_offload.c builds the 16-bit half-word ETH mangles at
	 * offset 4 using host-endian masks (~0xffff0000 with val16 << 16 for
	 * eth_src[0..1], and ~0x0000ffff with val16 for eth_dst[4..5]), which
	 * assumes little-endian layout and swaps bytes 4..5 with 6..7 on BE.
	 */
	if (offset == 4 && (mask == 0xffff0000 || mask == 0x0000ffff)) {
		val = rol32(val, 16);
		mask = rol32(mask, 16);
	}
#endif

	memcpy(buf, p->eth_dst, ETH_ALEN);
	memcpy(buf + ETH_ALEN, p->eth_src, ETH_ALEN);

	memcpy(&cur, buf + offset, sizeof(cur));
	cur = (cur & ~mask) | (val & mask);
	memcpy(buf + offset, &cur, sizeof(cur));

	memcpy(p->eth_dst, buf, ETH_ALEN);
	memcpy(p->eth_src, buf + ETH_ALEN, ETH_ALEN);

	if (offset < ETH_ALEN)
		p->has_eth_dst = true;
	if (offset + sizeof(u32) > ETH_ALEN)
		p->has_eth_src = true;
}

static int mpe_mangle_ports(const struct flow_action_entry *act,
			    struct mpe_flow_parse *p)
{
	u32 val = ntohl(act->mangle.val);
	u32 mask = ~ntohl(act->mangle.mask);

	if (act->mangle.offset != 0)
		return -EOPNOTSUPP;

	if (mask & 0xffff0000)
		p->new_src_port = htons(val >> 16);
	if (mask & 0x0000ffff)
		p->new_dst_port = htons(val & 0xffff);

	return 0;
}

static int mpe_mangle_ipv4(const struct flow_action_entry *act,
			   struct mpe_flow_parse *p)
{
	switch (act->mangle.offset) {
	case offsetof(struct iphdr, saddr):
		memcpy(&p->v4.new_saddr, &act->mangle.val, sizeof(__be32));
		return 0;
	case offsetof(struct iphdr, daddr):
		memcpy(&p->v4.new_daddr, &act->mangle.val, sizeof(__be32));
		return 0;
	default:
		return -EOPNOTSUPP;
	}
}

static int mpe_mangle_ipv6(const struct flow_action_entry *act,
			   struct mpe_flow_parse *p)
{
	u32 off = act->mangle.offset;

	if (off >= offsetof(struct ipv6hdr, saddr) &&
	    off + sizeof(u32) <= offsetof(struct ipv6hdr, saddr) + 16) {
		u32 idx = (off - offsetof(struct ipv6hdr, saddr)) / 4;
		memcpy(&p->v6.new_saddr.s6_addr32[idx], &act->mangle.val, 4);
		return 0;
	}
	if (off >= offsetof(struct ipv6hdr, daddr) &&
	    off + sizeof(u32) <= offsetof(struct ipv6hdr, daddr) + 16) {
		u32 idx = (off - offsetof(struct ipv6hdr, daddr)) / 4;
		memcpy(&p->v6.new_daddr.s6_addr32[idx], &act->mangle.val, 4);
		return 0;
	}

	return -EOPNOTSUPP;
}

static int mpe_flow_replace(struct flow_cls_offload *f)
{
	struct flow_rule *rule = flow_cls_offload_flow_rule(f);
	struct flow_action_entry *act;
	struct mpe_flow_parse p = {};
	struct mpe_flow_entry *entry;
	struct session_action *a;
	struct dp_subif dp_port = {};
	u16 addr_type;
	u8 l4proto, extn;
	bool is_v6, is_vani;
	bool port_snat, port_dnat, ip_snat, ip_dnat;
	u32 pull_l2_len, push_l2_len;
	u32 ppa_rv;
	int i, err;

	if (rhashtable_lookup_fast(&mpe_flow_table, &f->cookie,
				   mpe_flow_ht_params))
		return -EEXIST;

	if (!flow_rule_match_key(rule, FLOW_DISSECTOR_KEY_CONTROL) ||
	    !flow_rule_match_key(rule, FLOW_DISSECTOR_KEY_BASIC) ||
	    !flow_rule_match_key(rule, FLOW_DISSECTOR_KEY_PORTS))
		return -EOPNOTSUPP;

	{
		struct flow_match_control match;

		flow_rule_match_control(rule, &match);
		addr_type = match.key->addr_type;
		if (flow_rule_has_control_flags(match.mask->flags,
						f->common.extack))
			return -EOPNOTSUPP;
	}

	if (addr_type == FLOW_DISSECTOR_KEY_IPV4_ADDRS)
		is_v6 = false;
	else if (addr_type == FLOW_DISSECTOR_KEY_IPV6_ADDRS)
		is_v6 = true;
	else
		return -EOPNOTSUPP;

	{
		struct flow_match_basic match;

		flow_rule_match_basic(rule, &match);
		l4proto = match.key->ip_proto;
	}

	switch (l4proto) {
	case IPPROTO_TCP:
		extn = 0;
		break;
	case IPPROTO_UDP:
		extn = 1;
		break;
	default:
		return -EOPNOTSUPP;
	}

	{
		struct flow_match_ports match;

		flow_rule_match_ports(rule, &match);
		p.src_port = match.key->src;
		p.dst_port = match.key->dst;
		p.new_src_port = p.src_port;
		p.new_dst_port = p.dst_port;
	}

	if (!is_v6) {
		struct flow_match_ipv4_addrs match;

		if (!flow_rule_match_key(rule, FLOW_DISSECTOR_KEY_IPV4_ADDRS))
			return -EOPNOTSUPP;
		flow_rule_match_ipv4_addrs(rule, &match);
		p.v4.saddr = match.key->src;
		p.v4.daddr = match.key->dst;
		p.v4.new_saddr = p.v4.saddr;
		p.v4.new_daddr = p.v4.daddr;
	} else {
		struct flow_match_ipv6_addrs match;

		if (!flow_rule_match_key(rule, FLOW_DISSECTOR_KEY_IPV6_ADDRS))
			return -EOPNOTSUPP;
		flow_rule_match_ipv6_addrs(rule, &match);
		p.v6.saddr = match.key->src;
		p.v6.daddr = match.key->dst;
		p.v6.new_saddr = p.v6.saddr;
		p.v6.new_daddr = p.v6.daddr;
	}

	pull_l2_len = ETH_HLEN;
	if (flow_rule_match_key(rule, FLOW_DISSECTOR_KEY_VLAN))
		pull_l2_len += VLAN_HLEN;
	if (flow_rule_match_key(rule, FLOW_DISSECTOR_KEY_CVLAN))
		pull_l2_len += VLAN_HLEN;
	if (flow_rule_match_key(rule, FLOW_DISSECTOR_KEY_PPPOE))
		pull_l2_len += PPPOE_SES_HLEN;

	flow_action_for_each(i, act, &rule->action) {
		switch (act->id) {
		case FLOW_ACTION_MANGLE:
			switch (act->mangle.htype) {
			case FLOW_ACT_MANGLE_HDR_TYPE_ETH:
				mpe_mangle_eth(act, &p);
				break;
			case FLOW_ACT_MANGLE_HDR_TYPE_TCP:
			case FLOW_ACT_MANGLE_HDR_TYPE_UDP:
				err = mpe_mangle_ports(act, &p);
				if (err)
					return err;
				break;
			case FLOW_ACT_MANGLE_HDR_TYPE_IP4:
				if (is_v6)
					return -EOPNOTSUPP;
				err = mpe_mangle_ipv4(act, &p);
				if (err)
					return err;
				break;
			case FLOW_ACT_MANGLE_HDR_TYPE_IP6:
				if (!is_v6)
					return -EOPNOTSUPP;
				err = mpe_mangle_ipv6(act, &p);
				if (err)
					return err;
				break;
			default:
				return -EOPNOTSUPP;
			}
			break;
		case FLOW_ACTION_REDIRECT:
			p.odev = act->dev;
			break;
		case FLOW_ACTION_VLAN_PUSH:
			if (p.vlan_push_num >= ARRAY_SIZE(p.vlan_push))
				return -EOPNOTSUPP;
			p.vlan_push[p.vlan_push_num].proto = act->vlan.proto;
			p.vlan_push[p.vlan_push_num].vid = act->vlan.vid;
			p.vlan_push_num++;
			break;
		case FLOW_ACTION_VLAN_POP:
			p.vlan_pop_num++;
			break;
		case FLOW_ACTION_PPPOE_PUSH:
			if (p.pppoe_push)
				return -EOPNOTSUPP;
			p.pppoe_push = true;
			p.pppoe_sid = act->pppoe.sid;
			break;
		case FLOW_ACTION_PRIORITY:
			p.priority = act->priority;
			p.has_priority = true;
			break;
		case FLOW_ACTION_CSUM:
			break;
		default:
			return -EOPNOTSUPP;
		}
	}

	if (!p.odev || !p.has_eth_dst || !p.has_eth_src ||
	    !is_valid_ether_addr(p.eth_dst) || !is_valid_ether_addr(p.eth_src))
		return -EINVAL;

	if (dp_get_netif_subifid(p.odev, NULL, NULL, p.eth_dst, &dp_port, 0))
		return -EOPNOTSUPP;

	is_vani = (dp_port.alloc_flag & DP_F_VUNI) &&
		  (dp_port.data_flag & DP_SUBIF_VANI);
	if (is_vani) {
		struct dp_subif dp_vuni = {};

		if (!dp_port.associate_netif ||
		    dp_get_netif_subifid(dp_port.associate_netif, NULL, NULL,
					 NULL, &dp_vuni, 0))
			return -EOPNOTSUPP;
		dp_port = dp_vuni;
	}

	entry = kmem_cache_zalloc(mpe_sess_cache, GFP_KERNEL);
	if (!entry)
		return -ENOMEM;

	entry->cookie = f->cookie;
	entry->is_v6 = is_v6;
	entry->last_used = jiffies;

	if (!is_v6) {
		entry->key.v4.srcip = p.v4.saddr;
		entry->key.v4.dstip = p.v4.daddr;
		entry->key.v4.srcport = p.src_port;
		entry->key.v4.dstport = p.dst_port;
		entry->key.v4.extn = extn;
	} else {
		memcpy(entry->key.v6.srcip, &p.v6.saddr, 16);
		memcpy(entry->key.v6.dstip, &p.v6.daddr, 16);
		entry->key.v6.srcport = p.src_port;
		entry->key.v6.dstport = p.dst_port;
		entry->key.v6.extn = extn;
	}

	a = &entry->action;
	a->entry_vld = 1;
	a->protocol = (l4proto == IPPROTO_TCP) ? 1 : 0;
	a->reserve2 = !is_vani; /* PRX300 redirect flag */
	a->dst_pmac_port_num = 1;
	a->dst_pmac_port_list[0] = dp_port.port_id;
	a->uc_vap_list[0] = dp_port.subif;
	a->mtu = p.odev->mtu + 1;
	a->tunnel_type = TUNL_NULL;
	a->routing_flag = 1;

	/* Build egress L2 header template */
	{
		u8 *buf = entry->templ_buf;
		u32 pos = 0;

		memcpy(buf + pos, p.eth_dst, ETH_ALEN);
		pos += ETH_ALEN;
		memcpy(buf + pos, p.eth_src, ETH_ALEN);
		pos += ETH_ALEN;

		for (i = 0; i < p.vlan_push_num; i++) {
			__be16 proto = p.vlan_push[i].proto;
			__be16 tci = htons(p.vlan_push[i].vid & VLAN_VID_MASK);

			memcpy(buf + pos, &proto, 2);
			pos += 2;
			memcpy(buf + pos, &tci, 2);
			pos += 2;
		}

		if (p.pppoe_push) {
			__be16 eth_pppoe = htons(ETH_P_PPP_SES);
			__be16 ppp_proto = is_v6 ? htons(PPP_IPV6) : htons(PPP_IP);
			struct pppoe_hdr *ph;

			memcpy(buf + pos, &eth_pppoe, 2);
			pos += 2;

			a->pppoe_offset_en = 1;
			a->pppoe_offset = pos;

			ph = (struct pppoe_hdr *)(buf + pos);
			ph->ver = 1;
			ph->type = 1;
			ph->code = 0;
			ph->sid = htons(p.pppoe_sid);
			ph->length = htons(2); /* PPP protocol field length */
			pos += sizeof(*ph);

			memcpy(buf + pos, &ppp_proto, 2);
			pos += 2;
		} else {
			__be16 etype = is_v6 ? htons(ETH_P_IPV6) : htons(ETH_P_IP);

			memcpy(buf + pos, &etype, 2);
			pos += 2;
		}

		push_l2_len = pos;
		a->templ_buf = entry->templ_buf;
		a->templ_len = push_l2_len;
		a->pkt_len_delta = (int)push_l2_len - (int)pull_l2_len;
		a->in_eth_iphdr_offset = push_l2_len;
		if (p.pppoe_push && p.odev->mtu > PPPOE_SES_HLEN)
			a->mtu = (p.odev->mtu - PPPOE_SES_HLEN) + 1;
		else
			a->mtu = p.odev->mtu + (pull_l2_len - ETH_HLEN) + 1;
	}

	/* NAT */
	port_snat = (p.src_port != p.new_src_port);
	port_dnat = (p.dst_port != p.new_dst_port);
	if (port_snat)
		a->new_src_port = p.new_src_port;
	if (port_dnat)
		a->new_dst_port = p.new_dst_port;

	if (!is_v6) {
		ip_snat = port_snat || (p.v4.saddr != p.v4.new_saddr);
		ip_dnat = port_dnat || (p.v4.daddr != p.v4.new_daddr);
		if (ip_snat) {
			a->new_src_ip_en = 1;
			memcpy(&a->new_src_ip, &p.v4.new_saddr, 4);
		}
		if (ip_dnat) {
			a->new_dst_ip_en = 1;
			memcpy(&a->new_dst_ip, &p.v4.new_daddr, 4);
		}
	} else {
		ip_snat = port_snat ||
			  memcmp(&p.v6.saddr, &p.v6.new_saddr, 16);
		ip_dnat = port_dnat ||
			  memcmp(&p.v6.daddr, &p.v6.new_daddr, 16);
		if (ip_snat) {
			a->new_src_ip_en = 1;
			memcpy(&a->new_src_ip, &p.v6.new_saddr, 16);
		}
		if (ip_dnat) {
			a->new_dst_ip_en = 1;
			memcpy(&a->new_dst_ip, &p.v6.new_daddr, 16);
		}
	}

	a->new_traffic_class_en = 1;
	if (p.has_priority && p.priority)
		a->traffic_class = clamp(TC_H_MIN(p.priority), 1u, 7u);
	else
		a->traffic_class = 0;

	if (is_v6)
		ppa_rv = mpe_add_session_v6(&entry->key.v6, a, &entry->hw_entry);
	else
		ppa_rv = mpe_add_session_v4(&entry->key.v4, a, &entry->hw_entry);

	if (ppa_rv) {
		kmem_cache_free(mpe_sess_cache, entry);
		return -ENOSPC;
	}

	if (a->sess_mib_ix_en)
		mpe_hal_get_session_mib(is_v6, a->sess_mib_ix, &entry->last_mib);

	err = rhashtable_insert_fast(&mpe_flow_table, &entry->node,
				     mpe_flow_ht_params);
	if (err) {
		mpe_entry_delete_hw(entry);
		return err;
	}

	return 0;
}

static int mpe_flow_destroy(struct flow_cls_offload *f)
{
	struct mpe_flow_entry *entry;

	entry = rhashtable_lookup_fast(&mpe_flow_table, &f->cookie,
				       mpe_flow_ht_params);
	if (!entry)
		return -ENOENT;

	rhashtable_remove_fast(&mpe_flow_table, &entry->node,
			       mpe_flow_ht_params);
	mpe_entry_delete_hw(entry);
	return 0;
}

static int mpe_flow_stats(struct flow_cls_offload *f)
{
	struct mpe_flow_entry *entry;
	struct session_mib mib = {};
	u64 dpkts, dbytes;

	entry = rhashtable_lookup_fast(&mpe_flow_table, &f->cookie,
				       mpe_flow_ht_params);
	if (!entry)
		return -ENOENT;

	if (entry->action.sess_mib_ix_en &&
	    !mpe_hal_get_session_mib(entry->is_v6, entry->action.sess_mib_ix,
				     &mib)) {
		dpkts = mib.mib.pkt - entry->last_mib.mib.pkt;
		dbytes = mib.mib.bytes - entry->last_mib.mib.bytes;
		if (dpkts) {
			entry->last_used = jiffies;
			entry->last_mib = mib;
		}
		f->stats.pkts += dpkts;
		f->stats.bytes += dbytes;
		f->stats.lastused = entry->last_used;
	}

	return 0;
}

static int mpe_setup_tc_block_cb(enum tc_setup_type type, void *type_data,
				 void *cb_priv)
{
	struct flow_cls_offload *cls = type_data;
	struct net_device *dev = cb_priv;
	int err;

	if (!tc_can_offload(dev))
		return -EOPNOTSUPP;

	if (type != TC_SETUP_CLSFLOWER)
		return -EOPNOTSUPP;

	mutex_lock(&mpe_flow_mutex);
	switch (cls->command) {
	case FLOW_CLS_REPLACE:
		err = mpe_flow_replace(cls);
		break;
	case FLOW_CLS_DESTROY:
		err = mpe_flow_destroy(cls);
		break;
	case FLOW_CLS_STATS:
		err = mpe_flow_stats(cls);
		break;
	default:
		err = -EOPNOTSUPP;
		break;
	}
	mutex_unlock(&mpe_flow_mutex);

	return err;
}

static int mpe_setup_tc_block(struct net_device *dev,
			      struct flow_block_offload *f)
{
	struct flow_block_cb *block_cb;
	flow_setup_cb_t *cb = mpe_setup_tc_block_cb;

	if (f->binder_type != FLOW_BLOCK_BINDER_TYPE_CLSACT_INGRESS)
		return -EOPNOTSUPP;

	f->driver_block_list = &mpe_block_cb_list;

	switch (f->command) {
	case FLOW_BLOCK_BIND:
		block_cb = flow_block_cb_lookup(f->block, cb, dev);
		if (block_cb) {
			flow_block_cb_incref(block_cb);
			return 0;
		}
		block_cb = flow_block_cb_alloc(cb, dev, dev, NULL);
		if (IS_ERR(block_cb))
			return PTR_ERR(block_cb);

		flow_block_cb_incref(block_cb);
		flow_block_cb_add(block_cb, f);
		list_add_tail(&block_cb->driver_list, &mpe_block_cb_list);
		return 0;
	case FLOW_BLOCK_UNBIND:
		block_cb = flow_block_cb_lookup(f->block, cb, dev);
		if (!block_cb)
			return -ENOENT;

		if (!flow_block_cb_decref(block_cb)) {
			flow_block_cb_remove(block_cb, f);
			list_del(&block_cb->driver_list);
		}
		return 0;
	default:
		return -EOPNOTSUPP;
	}
}

static int prx300_mpe_setup_tc(struct net_device *dev, enum tc_setup_type type,
			       void *type_data)
{
	switch (type) {
	case TC_SETUP_BLOCK:
	case TC_SETUP_FT:
		return mpe_setup_tc_block(dev, type_data);
	default:
		return -EOPNOTSUPP;
	}
}

static void mpe_disable_pmac0_mpe1_fcs(void)
{
	struct core_ops *ops = gsw_get_swcore_ops(0);
	GSW_PMAC_Eg_Cfg_t eg_cfg;
	int i, k;

	if (!ops || !ops->gsw_pmac_ops.Pmac_Eg_CfgGet ||
	    !ops->gsw_pmac_ops.Pmac_Eg_CfgSet)
		return;

	for (k = 0; k <= 3; k++) {
		for (i = 0; i <= 3; i++) {
			memset(&eg_cfg, 0, sizeof(eg_cfg));
			eg_cfg.nPmacId = 0;
			eg_cfg.nDestPortId = 0;
			eg_cfg.bProcFlagsSelect = 1;
			eg_cfg.nTrafficClass = i;
			eg_cfg.bMpe2Flag = 0;
			eg_cfg.bMpe1Flag = 1;
			eg_cfg.nFlowIDMsb = k;

			if (ops->gsw_pmac_ops.Pmac_Eg_CfgGet(ops, &eg_cfg) == 0 &&
			    eg_cfg.bFcsEna) {
				eg_cfg.bFcsEna = 0;
				ops->gsw_pmac_ops.Pmac_Eg_CfgSet(ops, &eg_cfg);
			}
		}
	}
}

static int __init prx300_mpe_offload_init(void)
{
	int err;

	mpe_sess_cache = kmem_cache_create("prx300_mpe_sess",
					   sizeof(struct mpe_flow_entry), 0,
					   SLAB_HWCACHE_ALIGN, NULL);
	if (!mpe_sess_cache)
		return -ENOMEM;

	err = rhashtable_init(&mpe_flow_table, &mpe_flow_ht_params);
	if (err) {
		kmem_cache_destroy(mpe_sess_cache);
		return err;
	}

	mpe_disable_pmac0_mpe1_fcs();

	INIT_DELAYED_WORK(&mpe_free_work, mpe_free_worker);
	WRITE_ONCE(prx300_mpe_setup_tc_hook, prx300_mpe_setup_tc);

	pr_info("prx300_mpe_offload: nf_flow_table TC_SETUP_FT hardware offload registered\n");
	return 0;
}

static void __exit prx300_mpe_offload_exit(void)
{
	struct rhashtable_iter iter;
	struct mpe_flow_entry *entry;

	WRITE_ONCE(prx300_mpe_setup_tc_hook, NULL);
	synchronize_rcu();

	mutex_lock(&mpe_flow_mutex);
	rhashtable_walk_enter(&mpe_flow_table, &iter);
	rhashtable_walk_start(&iter);
	while ((entry = rhashtable_walk_next(&iter)) != NULL) {
		if (IS_ERR(entry)) {
			if (PTR_ERR(entry) != -EAGAIN)
				break;
			continue;
		}
		rhashtable_remove_fast(&mpe_flow_table, &entry->node,
				       mpe_flow_ht_params);
		mpe_entry_delete_hw(entry);
	}
	rhashtable_walk_stop(&iter);
	rhashtable_walk_exit(&iter);
	mutex_unlock(&mpe_flow_mutex);

	flush_delayed_work(&mpe_free_work);
	msleep(jiffies_to_msecs(MPE_FREE_GRACE_PERIOD) + 20);
	flush_delayed_work(&mpe_free_work);

	rhashtable_destroy(&mpe_flow_table);
	kmem_cache_destroy(mpe_sess_cache);

	pr_info("prx300_mpe_offload: unloaded\n");
}

module_init(prx300_mpe_offload_init);
module_exit(prx300_mpe_offload_exit);

MODULE_DESCRIPTION("MaxLinear PRX300 MPE nf_flow_table Hardware Offload Driver");
MODULE_LICENSE("GPL");
