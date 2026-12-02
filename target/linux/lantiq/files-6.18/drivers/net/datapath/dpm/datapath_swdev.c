// SPDX-License-Identifier: GPL-2.0
/*****************************************************************************
 * Copyright (c) 2020 - 2021, MaxLinear, Inc.
 * Copyright 2016 - 2020 Intel Corporation
 *
 * For licensing information, see the file 'LICENSE' in the root folder of
 * this software module.

*******************************************************************************/

#include <linux/if_bridge.h>
#include <linux/if_vlan.h>
#include <linux/ethtool.h>
#include <linux/types.h>
#include <net/rtnetlink.h>
#include <net/switchdev.h>

#include <net/datapath_api.h>
#include "datapath.h"
#include "datapath_instance.h"
#include "datapath_ioctl.h"
#include "datapath_swdev.h"

#if IS_ENABLED(CONFIG_INTEL_DATAPATH_SWITCHDEV)

#define DP_SWDEV_BRPORT_FLAGS_SUPP                                            \
	(BR_HAIRPIN_MODE | BR_ISOLATED | BR_LEARNING |                         \
	 BR_MULTICAST_TO_UNICAST | BR_FLOOD | BR_MCAST_FLOOD | BR_BCAST_FLOOD)

static void dp_swdev_insert_bridge_id_entry(struct br_info *);
static void dp_swdev_remove_bridge_id_entry(struct br_info *);
static int dp_swdev_add_bport_to_list(struct br_info *br_item,
				      struct bridge_id_entry_item *brid_item,
				      struct net_device *dev);
static int dp_swdev_del_bport_from_list(struct br_info *br_item, int bport);

struct hlist_head g_bridge_id_entry_hash_table[BR_ID_ENTRY_HASH_TABLE_SIZE];

static struct kmem_cache *cache_br_info_list;
static struct kmem_cache *cache_br_port_list;

static inline u32 dp_swdev_cal_hash(const void *ptr)
{
	return hash_long((unsigned long)ptr, BRIDGE_ID_ENTRY_HASH_LENGTH);
}

struct hlist_head *get_dp_g_bridge_id_entry_hash_table_info(int idx)
{
	return &g_bridge_id_entry_hash_table[idx];
}

struct bridge_member_port *get_bp_from_list(struct br_info *br_item,
					    int bport)
{
	struct bridge_member_port *bmp;

	list_for_each_entry (bmp, &br_item->bp_list, list) {
		if (bmp->bportid != bport)
			continue;
		return bmp;
	}

	return NULL;
}

int dp_get_fid_by_dev(struct net_device *dev, int *inst)
{
	struct br_info *br_info;
	int fid = -1;

	if (unlikely(dp_late_init() <= 0)) {
		pr_err("%s failed: datapath not initialized yet\n", __func__);
		return DP_FAILURE;
	}

	if (!dev || !inst) {
		pr_err("%s failed: dev or inst is NULL\n", __func__);
		return DP_FAILURE;
	}

	rcu_read_lock();

	br_info = dp_swdev_bridge_entry_lookup_rcu(dev);
	if (br_info) {
		*inst = br_info->inst;
		fid = br_info->fid;
	}

	rcu_read_unlock();

	return fid;
}
EXPORT_SYMBOL(dp_get_fid_by_dev);

int dp_swdev_chk_bport_in_br(struct net_device *dev, int bport, int inst)
{
	struct net_device *br_dev;
	struct br_info *br_info;

	br_dev = netdev_master_upper_dev_get(dev);
	if (!br_dev)
		return DP_FAILURE;

	rcu_read_lock();

	br_info = dp_swdev_bridge_entry_lookup_rcu(br_dev);
	if (!br_info)
		goto ERR;

	if (get_bp_from_list(br_info, bport)) {
		DP_DEBUG(DP_DBG_FLAG_SWDEV, "%s: bport(%s) in bridge\n",
			 __func__, dev->name ? dev->name : "NULL");
		rcu_read_unlock();
		return DP_SUCCESS;
	}

ERR:
	DP_DEBUG(DP_DBG_FLAG_SWDEV, "%s: bport(%s) not in bridge\n",
		 __func__, dev->name ? dev->name : "NULL");

	rcu_read_unlock();
	return DP_FAILURE;
}

static LIST_HEAD(persist_bridge_list);

/**
 * dp_swdev_bridge_lookup_rcu - Fetches the persistent bridge shadow state.
 * @br_dev: The struct net_device of the bridge.
 */
struct persist_bridge *
dp_persist_bridge_lookup_rcu(struct net_device *br_dev)
{
	struct persist_bridge *br;

	list_for_each_entry_rcu (br, &persist_bridge_list, list) {
		if (br->dev == br_dev)
			return br;
	}

	return NULL;
}

/**
 * dp_persist_bridge_add_rcu() - Registers the persistent bridge shadow state.
 * @br_dev: The struct net_device of the bridge.
 *
 * This is used internally when calling dp_persist_bridge_port_add_rcu()
 * for an unregistered bridge device.
 */
static struct persist_bridge *
dp_persist_bridge_add_rcu(struct net_device *br_dev,
			  const struct persist_bridge *br_init)
{
	struct persist_bridge *br;

	br = kzalloc(sizeof(*br), GFP_ATOMIC);
	if (!br)
		return NULL;

	*br = *br_init;

	br->dev = br_dev;
	br->mc_snooping = br_multicast_enabled(br_dev);
	INIT_LIST_HEAD(&br->bp_list);

	list_add_rcu(&br->list, &persist_bridge_list);

	return br;
}

/**
 * dp_persist_bridge_del_rcu() - Removes the persistent bridge shadow state.
 * @br: The persistent bridge shadow state to remove.
 *
 * This is used internally when calling dp_persist_bridge_port_del_rcu()
 * for the last registered bridge device.
 */
static void
dp_persist_bridge_del_rcu(struct persist_bridge *br)
{
	list_del_rcu(&br->list);
	kfree(br);
}

/**
 * dp_persist_bridge_port_lookup_by_bridge_rcu() - Fetches the persistent bridge port shadow state.
 * @br: The persistent bridge shadow state.
 * @dev: The struct net_device of the bridge port.
 */
static struct persist_bridge_port *
dp_persist_bridge_port_lookup_by_bridge_rcu(struct persist_bridge *pb,
					    struct net_device *dev)
{
	struct persist_bridge_port *pbp;

	list_for_each_entry_rcu (pbp, &pb->bp_list, list) {
		if (pbp->dev == dev)
			return pbp;
	}

	return NULL;
}

/**
 * dp_persist_bridge_port_lookup_rcu() - Fetches the persistent bridge port shadow state.
 * @br_dev: The struct net_device of the bridge.
 * @dev: The struct net_device of the bridge port.
 */
struct persist_bridge_port *
dp_persist_bridge_port_lookup_rcu(struct net_device *br_dev,
				  struct net_device *dev)
{
	struct persist_bridge *pb;

	pb = dp_persist_bridge_lookup_rcu(br_dev);
	if (!pb)
		return NULL;

	return dp_persist_bridge_port_lookup_by_bridge_rcu(pb, dev);
}

/**
 * dp_persist_bridge_port_add_rcu() - Registers the persistent bridge port shadow state.
 * @br_dev: The struct net_device of the bridge.
 * @dev: The struct net_device of the bridge port.
 * @init: The default initial state of the bridge port.
 *
 * When called on an bridge device with no shadow state, the state is
 * automatically initialized by calling dp_persist_bridge_add_rcu().
 */
struct persist_bridge_port *
dp_persist_bridge_port_add_rcu(struct net_device *br_dev,
			       const struct persist_bridge *br_init,
			       struct net_device *dev,
			       const struct persist_bridge_port *port_init)
{
	struct persist_bridge *pb;
	struct persist_bridge_port *pbp;
	bool br_found;
	int ret;

	pb = dp_persist_bridge_lookup_rcu(br_dev);
	br_found = pb;
	if (!br_found)
		pb = dp_persist_bridge_add_rcu(br_dev, br_init);
	if (!pb)
		return ERR_PTR(-ENOMEM);

	pbp = dp_persist_bridge_port_lookup_by_bridge_rcu(pb, dev);
	if (pbp) {
		ret = -EEXIST;
		goto fail;
	}

	pbp = kzalloc(sizeof(*pbp), GFP_ATOMIC);
	if (!pbp) {
		ret = -ENOMEM;
		goto fail;
	}

	*pbp = *port_init;
	pbp->dev = dev;

	list_add_rcu(&pbp->list, &pb->bp_list);
	return pbp;

fail:
	if (!br_found)
		dp_persist_bridge_del_rcu(pb);

	return ERR_PTR(ret);
}

/**
 * dp_persist_bridge_port_del_rcu() - Removes the persistent bridge port shadow state.
 * @br_dev: The struct net_device of the bridge.
 * @dev: The struct net_device of the bridge port.
 *
 * When called on the last bridge port of a bridge device, the shadow state
 * is automatically cleaned up by calling dp_persist_bridge_del_rcu().
 */
int dp_persist_bridge_port_del_rcu(struct net_device *br_dev,
				   struct net_device *dev)
{
	struct persist_bridge *pb;
	struct persist_bridge_port *pbp;

	pb = dp_persist_bridge_lookup_rcu(br_dev);
	if (!pb)
		return -ENODEV;

	pbp = dp_persist_bridge_port_lookup_by_bridge_rcu(pb, dev);
	if (!pbp)
		return -ENODEV;

	list_del_rcu(&pbp->list);
	kfree(pbp);

	if (list_empty(&pb->bp_list))
		dp_persist_bridge_del_rcu(pb);

	return 0;
}

struct br_info *dp_swdev_bridge_entry_lookup_rcu(struct net_device *dev)
{
	struct br_info *br_item;
	struct hlist_head *head;
	u32 idx;

	idx = dp_swdev_cal_hash(dev);

	head = get_dp_g_bridge_id_entry_hash_table_info(idx);
	hlist_for_each_entry_rcu (br_item, head, br_hlist) {
		if (br_item->dev == dev) {
			DP_DEBUG(DP_DBG_FLAG_SWDEV,
				 "%s: Hash entry found(%s)\n",
				 __func__, dev->name);
			return br_item;
		}
	}

	DP_DEBUG(DP_DBG_FLAG_SWDEV, "%s: Hash entry not found(%s)\n",
		 __func__, dev->name);

	return NULL;
}

static void dp_swdev_rcu_free(struct rcu_head *head)
{
	struct br_info *br_item = container_of(head, struct br_info, rcu_head);

	kmem_cache_free(cache_br_info_list, br_item);
}

static void dp_swdev_remove_bridge_id_entry(struct br_info *br_item)
{
	DP_DEBUG(DP_DBG_FLAG_SWDEV, "%s: Hash del(%s)\n",
		 __func__, br_item->dev->name);

	hlist_del_rcu(&br_item->br_hlist);

	call_rcu(&br_item->rcu_head, dp_swdev_rcu_free);
}

static void dp_swdev_insert_bridge_id_entry(struct br_info *br_item)
{
	struct hlist_head *head;
	u32 idx;

	idx = dp_swdev_cal_hash(br_item->dev);

	head = get_dp_g_bridge_id_entry_hash_table_info(idx);

	hlist_add_head_rcu(&br_item->br_hlist, head);

	DP_DEBUG(DP_DBG_FLAG_SWDEV, "%s: Hash added idx:%d bridge(%s)\n",
		 __func__, idx, br_item->dev->name);
}

void dp_swdev_bridge_id_entry_free(void)
{
	struct hlist_node *node;
	struct hlist_head *head;
	struct br_info *br_item;
	u32 idx;

	for (idx = 0; idx < BR_ID_ENTRY_HASH_TABLE_SIZE; idx++) {
		head = get_dp_g_bridge_id_entry_hash_table_info(idx);
		hlist_for_each_entry_safe (br_item, node, head, br_hlist) {
			DP_INFO("%s: why br_item (%s) not freed yet\n",
				__func__, br_item->dev ? br_item->dev->name : "NULL");
			dp_swdev_remove_bridge_id_entry(br_item);
		}
	}
	/* need further remove other list */
	kmem_cache_destroy(cache_br_port_list);
	kmem_cache_destroy(cache_br_info_list);
}

int dp_swdev_bridge_id_entry_init(void)
{
	int i;

	for (i = 0; i < BR_ID_ENTRY_HASH_TABLE_SIZE; i++)
		INIT_HLIST_HEAD(&g_bridge_id_entry_hash_table[i]);

	cache_br_info_list = kmem_cache_create("dp_br_info_list",
					       sizeof(struct br_info),
					       0, SLAB_HWCACHE_ALIGN, NULL);
	if (!cache_br_info_list)
		return DP_FAILURE;

	cache_br_port_list =
		kmem_cache_create("dp_br_port_list",
				  sizeof(struct bridge_member_port),
				  0, SLAB_HWCACHE_ALIGN, NULL);
	if (!cache_br_port_list)
		goto ERR;

	return DP_SUCCESS;
ERR:
	if (cache_br_info_list)
		kmem_cache_destroy(cache_br_info_list);
	return DP_FAILURE;
}

static int dp_swdev_del_bport_from_list(struct br_info *br_item,
					int bport)
{
	struct bridge_member_port *bmp;

	bmp = get_bp_from_list(br_item, bport);
	if (bmp) {
		DP_DEBUG(DP_DBG_FLAG_SWDEV,
			 "%s: bport:%d reg_flag:%d priv_flag:0x%x\n",
			 __func__, bmp->bportid, bmp->dev_reg_flag,
			 bmp->dev_priv_flag);
		list_del(&bmp->list);
		kmem_cache_free(cache_br_port_list, bmp);
		return DP_SUCCESS;
	}

	return DP_FAILURE;
}

static int dp_swdev_add_bport_to_list(struct br_info *br_item,
				      struct bridge_id_entry_item *brid_item,
				      struct net_device *dev)
{
	struct bridge_member_port *bmp;
	struct persist_bridge_port *pbp;

	if (get_bp_from_list(br_item, brid_item->bportid))
		return DP_SUCCESS;

	pbp = dp_persist_bridge_port_lookup_by_bridge_rcu(br_item->persist, dev);
	if (WARN_ON(!pbp))
		return DP_FAILURE;

	bmp = kmem_cache_zalloc(cache_br_port_list, GFP_ATOMIC);
	if (!bmp)
		return DP_FAILURE;

	INIT_LIST_HEAD(&bmp->bport_vlan_list);
	bmp->dev_priv_flag = brid_item->priv_flag;
	bmp->dev_reg_flag = br_item->flag;
	bmp->bportid = brid_item->bportid;
	bmp->dp_port = br_item->dp_port;
	bmp->dev = dev;
	bmp->persist = pbp;
	DP_DEBUG(DP_DBG_FLAG_SWDEV,
		 "%s: bport:%d reg_flag:%d priv_flag:0x%x\n",
		 __func__, bmp->bportid, bmp->dev_reg_flag, bmp->dev_priv_flag);

	list_add(&bmp->list, &br_item->bp_list);

	return DP_SUCCESS;
}

static bool dp_mdb_portmap_empty(const u16 port_map[16])
{
	int i;

	for (i = 0; i < 16; i++) {
		if (port_map[i])
			return false;
	}
	return true;
}

static void dp_swdev_mdb_purge_bport(struct br_info *br_info, int bport)
{
	struct inst_info *i_info = &dp_port_prop[br_info->inst].info;
	struct dp_mdb_entry *entry, *tmp;

	if (bport < 0 || bport >= 256)
		return;

	list_for_each_entry_safe(entry, tmp, &br_info->mdb_list, list) {
		u16 bit = BIT(bport & 15);
		int word = bport >> 4;

		if (!(entry->port_map[word] & bit))
			continue;

		entry->port_map[word] &= ~bit;
		if (dp_mdb_portmap_empty(entry->port_map)) {
			if (i_info->swdev_mdb_del)
				i_info->swdev_mdb_del(br_info->inst,
						      br_info->fid,
						      entry->addr);
			list_del(&entry->list);
			kfree(entry);
		} else if (i_info->swdev_mdb_set) {
			i_info->swdev_mdb_set(br_info->inst, br_info->fid,
					      entry->addr, entry->port_map);
		}
	}
}

static void dp_swdev_mdb_flush_all(struct br_info *br_info)
{
	struct inst_info *i_info = &dp_port_prop[br_info->inst].info;
	struct dp_mdb_entry *entry, *tmp;

	list_for_each_entry_safe(entry, tmp, &br_info->mdb_list, list) {
		if (i_info->swdev_mdb_del)
			i_info->swdev_mdb_del(br_info->inst, br_info->fid,
					      entry->addr);
		list_del(&entry->list);
		kfree(entry);
	}
}

static int dp_swdev_clr_gswip_cfg(struct bridge_id_entry_item *br_item,
				  u8 *addr, struct net_device *dev)
{
	struct inst_info *i_info;
	struct br_info *br_info;
	int ret;

	if (br_item->flags == BRIDGE_NO_ACTION) {
		DP_DEBUG(DP_DBG_FLAG_SWDEV,
			 "%s: bport not added so no action required\n",
			 __func__);
		return DP_SUCCESS;
	}

	br_info = dp_swdev_bridge_entry_lookup_rcu(br_item->dev);
	if (!br_info)
		goto EXIT;

	i_info = &dp_port_prop[br_item->inst].info;

	dp_swdev_mdb_purge_bport(br_info, br_item->bportid);

	/* dev is the bridge port member dev */
	if (i_info->vlan_aware_flag)
		dp_register_bport_vlan(br_info, dev, br_item->bportid,
				       DP_OPS_RESET);

	if (dp_swdev_del_bport_from_list(br_info, br_item->bportid))
		goto EXIT;

	ret = i_info->swdev_bridge_port_cfg_reset(br_info, br_item->inst,
						  br_item->bportid);
	if (ret == DEL_BRENTRY) {
		dp_swdev_mdb_flush_all(br_info);
		i_info->swdev_free_brcfg(br_item->inst, br_item->fid);

		if (i_info->vlan_aware_flag)
			dp_register_br_vlan(br_info, DP_OPS_RESET);

		dp_swdev_remove_bridge_id_entry(br_info);

		DP_DEBUG(DP_DBG_FLAG_SWDEV,
			 "%s: last bport(%d) to remove from bridge(%s)\n",
			 __func__, br_item->bportid, br_item->dev->name);
	}

EXIT:
	DP_DEBUG(DP_DBG_FLAG_SWDEV, "%s: remove bport(%d)\n",
		 __func__, br_item->bportid);

	return DP_SUCCESS;
}

static int dp_swdev_cfg_vlan(struct bridge_id_entry_item *br_item,
			     struct net_device *dev)
{
	struct pmac_port_info *p_info;
	struct dp_bp_attr conf = { 0 };
	struct inst_info *i_info;
	struct dp_dev *dp_dev;
	int vap;

	p_info = get_dp_port_info(br_item->inst, br_item->dp_port);
	if (!p_info->swdev_en)
		return DP_SUCCESS;

	if (br_item->flags & LOGIC_DEV_REGISTER) {
		dp_dev = dp_dev_lookup(dev);
		if (!dp_dev) {
			pr_err("%s dp_dev is NULL\n", __func__);
			/* Cannot return -1 from here as this fn is
			 * called by swdev commit phase
			 */
			return DP_SUCCESS;
		}

		p_info = get_dp_port_info(br_item->inst, dp_dev->ep);
		vap = GET_VAP(dp_dev->ctp, p_info->vap_offset,
			      p_info->vap_mask);

		DP_DEBUG(DP_DBG_FLAG_SWDEV, "%s: vap=%d ep=%d bp=%d\n",
			 __func__, vap, dp_dev->ep, dp_dev->bp);

		i_info = get_dp_prop_info(br_item->inst);

		if (br_item->flags & CPU_PORT_DISABLE) {
			/* For vUNI vlan dev need to remove CPU
			 * from bp member list
			 */
			conf.inst = br_item->inst;
			conf.dev = dev;
			i_info->dp_set_bp_attr(&conf, br_item->bportid, 0);
		}

		i_info->dp_cfg_vlan(br_item->inst, vap, dp_dev->ep);
	}

	return DP_SUCCESS;
}

static int dp_swdev_cfg_gswip(struct bridge_id_entry_item *br_item,
			      struct net_device *dev)
{
	struct inst_info *i_info;
	struct br_info *br_info;
	int ret;

	i_info = get_dp_prop_info(br_item->inst);
	DP_DEBUG(DP_DBG_FLAG_SWDEV, "%s: britem flags:%x\n",
		 __func__, br_item->flags);

	if (br_item->flags & ADD_BRENTRY) {
		struct persist_bridge *pb;

		DP_DEBUG(DP_DBG_FLAG_SWDEV, "%s: Add bridge entry %s\n",
			 __func__, br_item->dev->name);

		pb = dp_persist_bridge_lookup_rcu(br_item->dev);
		if (WARN_ON(!pb))
			return -ENODEV;

		br_info = kmem_cache_zalloc(cache_br_info_list, GFP_ATOMIC);
		if (!br_info)
			/* Cannot return failure in switchdev commit */
			return DP_SUCCESS;

		br_info->fid = br_item->fid;
		br_info->inst = br_item->inst;
		br_info->dp_port = br_item->dp_port;
		br_info->persist = pb;

		/* Logic dev flag added to verify if SWDEV registered
		 * the logical i.e. VLAN device.Helpful during
		 * br/bport delete
		 */
		if (br_item->flags & LOGIC_DEV_REGISTER)
			br_info->flag = LOGIC_DEV_REGISTER;

		br_info->dev = br_item->dev;

		INIT_LIST_HEAD(&br_info->bp_list);
		INIT_LIST_HEAD(&br_info->mdb_list);
		INIT_LIST_HEAD(&br_info->br_vlan_list);

		ret = i_info->swdev_bridge_cfg_set(br_info);
		if (ret) {
			kmem_cache_free(cache_br_info_list, br_info);
			return DP_SUCCESS;
		}

		dp_swdev_insert_bridge_id_entry(br_info);
		if (i_info->vlan_aware_flag) {
			/* br_info->dev is the bridge device */
			dp_register_br_vlan(br_info, 0);

			/* dev is the bridge device */
			dp_register_bport_vlan(br_info, dev,
					       br_item->bportid, 0);
		}

		dp_swdev_add_bport_to_list(br_info, br_item, dev);

		i_info->swdev_bridge_port_cfg_set(br_info,
						  br_item->inst,
						  br_item->bportid);
		br_item->flags &= ~ADD_BRENTRY;
		DP_DEBUG(DP_DBG_FLAG_SWDEV, "%s: added bport(%d),bridge(%s)\n",
			 __func__, br_item->bportid, br_item->dev->name);
		return DP_SUCCESS;
	} else {
		rcu_read_lock();

		br_info = dp_swdev_bridge_entry_lookup_rcu(br_item->dev);
		if (!br_info)
			goto EXIT;

		br_info->flag = 0;
		br_info->dp_port = br_item->dp_port;

		if (br_item->flags & LOGIC_DEV_REGISTER)
			br_info->flag = LOGIC_DEV_REGISTER;

		if (i_info->vlan_aware_flag) {
			/* br_info->dev is the bridge device */
			dp_register_br_vlan(br_info, 0);
			/* dev is the bridge port device */
			dp_register_bport_vlan(br_info, dev,
					       br_item->bportid, 0);
		}

		dp_swdev_add_bport_to_list(br_info, br_item, dev);
		i_info->swdev_bridge_port_cfg_set(br_info, br_item->inst,
						  br_item->bportid);
		DP_DEBUG(DP_DBG_FLAG_SWDEV, "%s: added bport(%d)\n",
			 __func__, br_item->bportid);
	EXIT:
		rcu_read_unlock();
		return DP_SUCCESS;
	}

	DP_DEBUG(DP_DBG_FLAG_SWDEV, "%s: No configuration, please check!\n",
		 __func__);

	return DP_SUCCESS;
}

static int dp_del_swdev_info(struct bridge_id_entry_item *br_item,
			     struct net_device *dev, u8 *addr)
{
	if (br_item) {
		dp_swdev_clr_gswip_cfg(br_item, addr, dev);

		if (br_item->flags & LOGIC_DEV_REGISTER)
			dp_swdev_cfg_vlan(br_item, dev);
	}

	return DP_SUCCESS;
}

static int dp_swdev_add_if(struct net_device *dev,
			   const struct switchdev_attr *attr,
			   struct net_device *br_dev)
{
	struct bridge_id_entry_item br_item = { 0 };
	struct persist_bridge_port *pbp;
	struct pmac_port_info *p_info;
	struct dp_subif_info *sif;
	struct inst_info *i_info;
	struct br_info *br_info;
	u32 flag = 0, vap;
	dp_subif_t *subif;
	int br_id, ret;

	subif = kzalloc(sizeof(*subif), GFP_ATOMIC);
	if (!subif)
		return -ENOMEM;

	if (dp_get_netif_subifid(dev, NULL, NULL, NULL, subif, 0)) {
		DP_DEBUG(DP_DBG_FLAG_SWDEV,
			 "%s: Get subifid failed for %s\n",
			 __func__, dev->name);
		kfree(subif);
		return -EOPNOTSUPP;
	}

	p_info = get_dp_port_info(subif->inst, subif->port_id);
	i_info = &dp_port_prop[subif->inst].info;
	vap = GET_VAP(subif->subif, p_info->vap_offset, p_info->vap_mask);
	sif = get_dp_port_subif(p_info, vap);

	if (!sif->swdev_en) {
		kfree(subif);
		return -EOPNOTSUPP;
	}

	DP_LIB_LOCK(&dp_lock);

	rcu_read_lock();
	pbp = dp_persist_bridge_port_lookup_rcu(br_dev, dev);
	if (!pbp) {
		rcu_read_unlock();
		DP_LIB_UNLOCK(&dp_lock);
		kfree(subif);
		return -EOPNOTSUPP;
	}

	if (pbp->is_logic_dev)
		flag = LOGIC_DEV_REGISTER;

	br_info = dp_swdev_bridge_entry_lookup_rcu(br_dev);
	if (br_info) {
		br_item.dev = br_info->dev;
		br_item.fid = br_info->fid;
		br_item.flags |= flag;
	}
	rcu_read_unlock();

	br_item.dp_port = subif->port_id;
	br_item.bportid = subif->bport;
	br_item.inst = subif->inst;

	/* dev->priv_flags should be set only for base dev */
	if (!(flag & LOGIC_DEV_REGISTER))
		br_item.priv_flag = dev->priv_flags;

	if (!sif->cpu_port_en)
		br_item.flags |= CPU_PORT_DISABLE;

	if (!br_item.dev) {
		br_item.flags |= ADD_BRENTRY | flag;
		br_id = i_info->swdev_alloc_bridge_id(br_item.inst);
		if (br_id <= 0) {
			pr_err("%s: Switch config failed\n", __func__);
			DP_LIB_UNLOCK(&dp_lock);
			kfree(subif);
			return -EOPNOTSUPP;
		}
		br_item.dev = br_dev;
		br_item.fid = br_id;
	}

	ret = dp_swdev_cfg_gswip(&br_item, dev);
	if (!ret && (br_item.flags & LOGIC_DEV_REGISTER))
		dp_swdev_cfg_vlan(&br_item, dev);

	if (!ret && !(br_item.flags & LOGIC_DEV_REGISTER) &&
	    (dev->flags & IFF_UP) && i_info->dp_mac_set) {
		i_info->dp_mac_set(0, br_item.fid, br_item.inst,
				   (u8 *)dev->dev_addr);
		if (!subif->subif && p_info->lct_idx &&
		    is_valid_ether_addr(p_info->lct_link_partner_mac))
			i_info->dp_mac_set(br_item.bportid, br_item.fid,
					   br_item.inst,
					   p_info->lct_link_partner_mac);
	}

	DP_LIB_UNLOCK(&dp_lock);
	kfree(subif);
	return ret < 0 ? ret : 0;
}

/* flags = DP_SWDEV_DUMMY_DEL_IF - means the call is
 *                                 from dp_deregister_subif flow
 * flags = 0 - caller is switchdev STP disable flow
 */
static int dp_swdev_del_if(struct net_device *dev,
			   struct net_device *br_dev,
			   struct bridge_id_entry_item *britem,
			   int flags)
{
	struct bridge_id_entry_item local_item = {
		.flags = BRIDGE_NO_ACTION,
	};
	struct bridge_id_entry_item *br_item;
	struct bridge_member_port *bmp;
	struct pmac_port_info *p_info;
	struct dp_subif_info *sif;
	struct br_info *br_info;
	dp_subif_t *subif;
	u8 *addr;
	int vap;

	subif = kzalloc(sizeof(*subif), GFP_ATOMIC);
	if (!subif)
		return -ENOMEM;

	/* Get current BR_PORT ID from DP */
	if (dp_get_netif_subifid(dev, NULL, NULL, NULL, subif, 0)) {
		pr_err("%s: get subif failed for %s\n", __func__, dev->name);
		kfree(subif);
		return -EOPNOTSUPP;
	}

	p_info = get_dp_port_info(subif->inst, subif->port_id);
	vap = GET_VAP(subif->subif, p_info->vap_offset,
		      p_info->vap_mask);
	sif = get_dp_port_subif(p_info, vap);
	addr = (u8 *)dev->dev_addr;

	if (flags == DP_SWDEV_DUMMY_DEL_IF) {
		br_item = britem;
	} else {
		rcu_read_lock();
		br_info = dp_swdev_bridge_entry_lookup_rcu(br_dev);
		if (br_info) {
			local_item.dp_port = subif->port_id;
			local_item.bportid = subif->bport;
			local_item.dev = br_info->dev;
			local_item.fid = br_info->fid;
			local_item.inst = subif->inst;
			bmp = get_bp_from_list(br_info, local_item.bportid);
			if (bmp)
				local_item.flags = bmp->dev_reg_flag;
		} else {
			DP_DEBUG(DP_DBG_FLAG_SWDEV,
				 "%s: No bridge entry or bp to delete\n",
				 __func__);
		}
		rcu_read_unlock();
		br_item = &local_item;
	}

	if (sif->swdev_en)
		dp_del_swdev_info(br_item, dev, addr);

	kfree(subif);
	return 0;
}

int dp_del_br_if(struct net_device *dev, struct net_device *br_dev,
		 int inst, int bport)
{
	struct bridge_id_entry_item br_item = {
		.flags = BRIDGE_NO_ACTION,
	};
	struct bridge_member_port *bmp;
	struct br_info *br_info;

	rcu_read_lock();

	br_info = dp_swdev_bridge_entry_lookup_rcu(br_dev);
	if (br_info) {
		br_item.dev = br_info->dev;
		br_item.fid = br_info->fid;
		br_item.bportid = bport;
		br_item.inst = inst;
		bmp = get_bp_from_list(br_info, br_item.bportid);
		if (bmp) {
			br_item.flags = bmp->dev_reg_flag;
			br_item.dp_port = bmp->dp_port;
		}
	} else {
		DP_DEBUG(DP_DBG_FLAG_SWDEV,
			 "%s: No bridge entry or bport to delete\n",
			 __func__);
	}

	rcu_read_unlock();

	return dp_swdev_del_if(dev, br_dev, &br_item, DP_SWDEV_DUMMY_DEL_IF);
}

static void dp_set_bp_flags(struct switchdev_brport_flags flags,
			    struct persist_bridge_port *pbp)
{
	static const struct {
		unsigned long br_flag;
		u32 dp_flag;
	} flag_map[] = {
		{ BR_HAIRPIN_MODE, DP_PORT_HAIRPIN },
		{ BR_ISOLATED, DP_PORT_ISOLATED },
		{ BR_MULTICAST_TO_UNICAST, DP_PORT_MULTICAST_TO_UNICAST },
		{ BR_LEARNING, DP_PORT_LEARNING },
		{ BR_FLOOD, DP_PORT_FLOOD },
		{ BR_MCAST_FLOOD, DP_PORT_MCAST_FLOOD },
		{ BR_BCAST_FLOOD, DP_PORT_BCAST_FLOOD },
	};
	int i;

	for (i = 0; i < ARRAY_SIZE(flag_map); i++) {
		if (!(flags.mask & flag_map[i].br_flag))
			continue;
		if (flags.val & flag_map[i].br_flag)
			pbp->flags |= flag_map[i].dp_flag;
		else
			pbp->flags &= ~flag_map[i].dp_flag;
	}

	DP_DEBUG(DP_DBG_FLAG_SWDEV, "%s: dev=%s flags=0x%08x\n",
		 __func__, pbp->dev->name, pbp->flags);
}

static int dp_swdev_port_attr_bridge_flags_set(struct net_device *dev,
					       struct switchdev_brport_flags flags)
{
	struct inst_info *i_info;
	dp_subif_t *subif;
	struct net_device *br_dev;
	struct br_info *br_info;
	struct persist_bridge_port *pbp;
	int ret = -EOPNOTSUPP;

	br_dev = netdev_master_upper_dev_get(dev);
	if (!br_dev)
		return -EOPNOTSUPP;

	subif = kzalloc(sizeof(*subif), GFP_ATOMIC);
	if (!subif)
		return -ENOMEM;
	if (dp_get_netif_subifid(dev, NULL, NULL, NULL, subif, 0)) {
		DP_DEBUG(DP_DBG_FLAG_SWDEV, "%s: get subif failed for %s\n",
			 __func__, dev->name);
		kfree(subif);
		return -EINVAL;
	}

	i_info = &dp_port_prop[subif->inst].info;
	if (!i_info->swdev_bridge_port_cfg_set || !i_info->swdev_bridge_cfg_set) {
		kfree(subif);
		return ret;
	}

	DP_LIB_LOCK(&dp_lock);
	pbp = dp_persist_bridge_port_lookup_rcu(br_dev, dev);
	if (WARN_ON(!pbp)) {
		ret = -ENODEV;
		goto EXIT;
	}

	dp_set_bp_flags(flags, pbp);

	/* Skip reconfiguring the bridge if it is currently down. */
	br_info = dp_swdev_bridge_entry_lookup_rcu(br_dev);
	if (!br_info) {
		ret = 0;
		goto EXIT;
	}

	ret = i_info->swdev_bridge_cfg_set(br_info);
	if (!ret)
		ret = i_info->swdev_bridge_port_cfg_set(br_info, subif->inst,
							subif->bport);

EXIT:
	DP_LIB_UNLOCK(&dp_lock);
	kfree(subif);
	return ret;
}

static int dp_swdev_port_attr_pre_bridge_flags(struct net_device *dev,
					       const void *ctx,
					       const struct switchdev_attr *attr,
					       struct netlink_ext_ack *extack)
{
	if (dp_mod_exiting)
		return -EOPNOTSUPP;

	if (attr->id != SWITCHDEV_ATTR_ID_PORT_PRE_BRIDGE_FLAGS)
		return -EOPNOTSUPP;

	if (attr->u.brport_flags.mask & ~DP_SWDEV_BRPORT_FLAGS_SUPP)
		return -EINVAL;

	return 0;
}

static int dp_swdev_port_attr_set(struct net_device *dev,
				  const void *ctx,
				  const struct switchdev_attr *attr,
				  struct netlink_ext_ack *extack)
{
	struct net_device *br_dev;
	int ret = -EOPNOTSUPP;

	if (dp_mod_exiting)
		return ret;

	switch (attr->id) {
	case SWITCHDEV_ATTR_ID_PORT_STP_STATE:
		br_dev = netdev_master_upper_dev_get(attr->orig_dev);
		if (!br_dev || !netif_is_bridge_master(br_dev))
			return -EOPNOTSUPP;
		if (attr->u.stp_state == BR_STATE_FORWARDING) {
			/* STP STATE forwarding or ifconfig UP - add bridge */
			ret = dp_swdev_add_if(attr->orig_dev, attr, br_dev);
		} else if (attr->u.stp_state == BR_STATE_DISABLED) {
			/* STP STATE disabled or ifconfig DOWN - del bridge */
			DP_LIB_LOCK(&dp_lock);
			ret = dp_swdev_del_if(attr->orig_dev, br_dev, NULL, 0);
			DP_LIB_UNLOCK(&dp_lock);
		}
		break;
	case SWITCHDEV_ATTR_ID_PORT_BRIDGE_FLAGS:
		ret = dp_swdev_port_attr_bridge_flags_set(attr->orig_dev,
							  attr->u.brport_flags);
		break;
	case SWITCHDEV_ATTR_ID_BRIDGE_MC_DISABLED: {
		struct persist_bridge *pb;
		struct br_info *br_info;
		struct inst_info *i_info;
		bool snooping = !attr->u.mc_disabled;

		br_dev = attr->orig_dev;
		if (!br_dev || !netif_is_bridge_master(br_dev))
			return -EOPNOTSUPP;

		DP_LIB_LOCK(&dp_lock);
		pb = dp_persist_bridge_lookup_rcu(br_dev);
		if (pb && pb->mc_snooping != snooping) {
			pb->mc_snooping = snooping;
			br_info = dp_swdev_bridge_entry_lookup_rcu(br_dev);
			if (br_info) {
				i_info = &dp_port_prop[br_info->inst].info;
				i_info->swdev_bridge_cfg_set(br_info);
			}
		}
		DP_LIB_UNLOCK(&dp_lock);
		ret = 0;
		break;
	}
	default:
		break;
	}

	return ret;
}

static int dp_swdev_port_mdb_update(struct net_device *orig_dev,
				    const struct switchdev_obj_port_mdb *mdb,
				    bool add)
{
	struct net_device *br_dev;
	struct br_info *br_info;
	struct inst_info *i_info;
	struct dp_mdb_entry *entry, *found = NULL;
	dp_subif_t *subif;
	int bp, word, ret = 0;
	u16 bit;

	if (!orig_dev || netif_is_bridge_master(orig_dev))
		return 0;

	br_dev = netdev_master_upper_dev_get(orig_dev);
	if (!br_dev || !netif_is_bridge_master(br_dev))
		return -EOPNOTSUPP;

	subif = kzalloc(sizeof(*subif), GFP_KERNEL);
	if (!subif)
		return -ENOMEM;

	if (dp_get_netif_subifid(orig_dev, NULL, NULL, NULL, subif, 0)) {
		kfree(subif);
		return 0;
	}

	bp = subif->bport;
	kfree(subif);
	if (bp < 0 || bp >= 256)
		return -EINVAL;

	word = bp >> 4;
	bit = BIT(bp & 15);

	DP_LIB_LOCK(&dp_lock);
	br_info = dp_swdev_bridge_entry_lookup_rcu(br_dev);
	if (!br_info) {
		DP_LIB_UNLOCK(&dp_lock);
		return 0;
	}

	i_info = &dp_port_prop[br_info->inst].info;
	if (!i_info->swdev_mdb_set || !i_info->swdev_mdb_del) {
		DP_LIB_UNLOCK(&dp_lock);
		return -EOPNOTSUPP;
	}

	list_for_each_entry(entry, &br_info->mdb_list, list) {
		if (ether_addr_equal(entry->addr, mdb->addr)) {
			found = entry;
			break;
		}
	}

	if (add) {
		if (!found) {
			found = kzalloc(sizeof(*found), GFP_ATOMIC);
			if (!found) {
				DP_LIB_UNLOCK(&dp_lock);
				return -ENOMEM;
			}
			ether_addr_copy(found->addr, mdb->addr);
			list_add_tail(&found->list, &br_info->mdb_list);
		}
		if (!(found->port_map[word] & bit)) {
			found->port_map[word] |= bit;
			ret = i_info->swdev_mdb_set(br_info->inst,
						    br_info->fid,
						    found->addr,
						    found->port_map);
		}
	} else if (found && (found->port_map[word] & bit)) {
		found->port_map[word] &= ~bit;
		if (dp_mdb_portmap_empty(found->port_map)) {
			ret = i_info->swdev_mdb_del(br_info->inst,
						    br_info->fid,
						    found->addr);
			list_del(&found->list);
			kfree(found);
		} else {
			ret = i_info->swdev_mdb_set(br_info->inst,
						    br_info->fid,
						    found->addr,
						    found->port_map);
		}
	}

	DP_LIB_UNLOCK(&dp_lock);
	return ret;
}

static int dp_swdev_port_obj_add(struct net_device *dev,
				 const void *ctx,
				 const struct switchdev_obj *obj,
				 struct netlink_ext_ack *extack)
{
	if (dp_mod_exiting)
		return -EOPNOTSUPP;

	if (obj->id == SWITCHDEV_OBJ_ID_PORT_MDB)
		return dp_swdev_port_mdb_update(obj->orig_dev,
						SWITCHDEV_OBJ_PORT_MDB(obj),
						true);

	return -EOPNOTSUPP;
}

static int dp_swdev_port_obj_del(struct net_device *dev,
				 const void *ctx,
				 const struct switchdev_obj *obj)
{
	if (dp_mod_exiting)
		return -EOPNOTSUPP;

	if (obj->id == SWITCHDEV_OBJ_ID_PORT_MDB)
		return dp_swdev_port_mdb_update(obj->orig_dev,
						SWITCHDEV_OBJ_PORT_MDB(obj),
						false);

	return -EOPNOTSUPP;
}

bool dp_swdev_port_dev_check(const struct net_device *dev)
{
	return dev && dev->netdev_ops &&
	       dev->netdev_ops->ndo_get_port_parent_id ==
		       dp_ndo_get_port_parent_id;
}

int dp_ndo_get_port_parent_id(struct net_device *dev,
			      struct netdev_phys_item_id *ppid)
{
	const struct dp_dev *dp_dev;
	u32 sw_id;

	if (!dp_swdev_port_dev_check(dev))
		return -EOPNOTSUPP;

	dp_dev = container_of(dev->netdev_ops, const struct dp_dev,
			      new_dev_ops);
	sw_id = (u32)(dp_dev->inst + 1);
	ppid->id_len = sizeof(sw_id);
	memcpy(ppid->id, &sw_id, ppid->id_len);
	return 0;
}

static int dp_swdev_atomic_event(struct notifier_block *unused,
				 unsigned long event, void *ptr)
{
	struct net_device *dev = switchdev_notifier_info_to_dev(ptr);
	struct switchdev_notifier_port_attr_info *attr_info;
	int err;

	switch (event) {
	case SWITCHDEV_PORT_ATTR_SET:
		attr_info = ptr;
		if (attr_info->attr->id !=
		    SWITCHDEV_ATTR_ID_PORT_PRE_BRIDGE_FLAGS)
			return NOTIFY_DONE;
		err = switchdev_handle_port_attr_set(dev, ptr,
						     dp_swdev_port_dev_check,
						     dp_swdev_port_attr_pre_bridge_flags);
		return notifier_from_errno(err);
	default:
		return NOTIFY_DONE;
	}
}

static int dp_swdev_blocking_event(struct notifier_block *unused,
				   unsigned long event, void *ptr)
{
	struct net_device *dev = switchdev_notifier_info_to_dev(ptr);
	int err;

	switch (event) {
	case SWITCHDEV_PORT_ATTR_SET:
		err = switchdev_handle_port_attr_set(dev, ptr,
						     dp_swdev_port_dev_check,
						     dp_swdev_port_attr_set);
		return notifier_from_errno(err);
	case SWITCHDEV_PORT_OBJ_ADD:
		err = switchdev_handle_port_obj_add(dev, ptr,
						    dp_swdev_port_dev_check,
						    dp_swdev_port_obj_add);
		return notifier_from_errno(err);
	case SWITCHDEV_PORT_OBJ_DEL:
		err = switchdev_handle_port_obj_del(dev, ptr,
						    dp_swdev_port_dev_check,
						    dp_swdev_port_obj_del);
		return notifier_from_errno(err);
	default:
		return NOTIFY_DONE;
	}
}

static struct notifier_block dp_swdev_atomic_nb = {
	.notifier_call = dp_swdev_atomic_event,
};

static struct notifier_block dp_swdev_blocking_nb = {
	.notifier_call = dp_swdev_blocking_event,
};

/* API to free bridge id from DP notifier event */
int dp_notif_br_free(struct net_device *br_dev)
{
	struct inst_info *i_info = get_dp_prop_info(0);
	struct br_info *br_info;

	br_info = dp_swdev_bridge_entry_lookup_rcu(br_dev);
	if (!br_info)
		goto EXIT;

	if (i_info->swdev_free_brcfg)
		i_info->swdev_free_brcfg(0, br_info->fid);

	if (i_info->vlan_aware_flag)
		dp_register_br_vlan(br_info, DP_OPS_RESET);

	dp_swdev_remove_bridge_id_entry(br_info);

	DP_DEBUG(DP_DBG_FLAG_SWDEV, "Freed device(%s)\n", br_dev->name);
EXIT:
	return DP_SUCCESS;
}

/* API to alloc bridge id from DP notifier event */
int dp_notif_br_alloc(struct net_device *br_dev)
{
	struct inst_info *dp_info = get_dp_prop_info(0);
	struct br_info *br_info;
	struct persist_bridge *pb;
	int br_id;

	pb = dp_persist_bridge_lookup_rcu(br_dev);
	if (WARN_ON(!pb))
		return DP_FAILURE;

	br_id = dp_info->swdev_alloc_bridge_id(0);
	if (br_id <= 0) {
		pr_err("Switch bridge alloc failed\n");
		return DP_FAILURE;
	}

	if (1) {
		br_info = kmem_cache_zalloc(cache_br_info_list, GFP_ATOMIC);
		if (!br_info) {
			dp_info->swdev_free_brcfg(0, br_id);
			return DP_FAILURE;
		}

		INIT_LIST_HEAD(&br_info->bp_list);
		INIT_LIST_HEAD(&br_info->mdb_list);
		INIT_LIST_HEAD(&br_info->br_vlan_list);
		br_info->dev = br_dev;
		br_info->fid = br_id;
		br_info->persist = pb;

		if (dp_info->swdev_bridge_cfg_set(br_info)) {
			kmem_cache_free(cache_br_info_list, br_info);
			pr_err("Switch configuration failed\n");
			return DP_FAILURE;
		}

		if (dp_info->vlan_aware_flag)
			dp_register_br_vlan(br_info, 0);
		dp_swdev_insert_bridge_id_entry(br_info);
	}

	return br_id;
}

/* This function registers the created port in datapath to switchdev */
int dp_register_switchdev_ops(struct net_device *dev, int reset)
{
	struct dp_dev *dp_dev;
	struct inst_info *inst_info;
	u32 vap, flag = DP_OPS_NETDEV;
	struct pmac_port_info *port_info;
	struct dp_subif_info *sif;
	int offset = offsetof(const struct net_device_ops,
			      ndo_get_port_parent_id);

	DP_DEBUG(DP_DBG_FLAG_OPS, "switchdev_ops %s for %s\n",
		 reset ? "reset" : "update", dev->name);
	dp_dev = dp_dev_lookup(dev);
	if (!dp_dev)
		return DP_FAILURE;
	inst_info = get_dp_prop_info(dp_dev->inst);
	port_info = get_dp_port_info(dp_dev->inst, dp_dev->ep);
	vap = GET_VAP(dp_dev->ctp, port_info->vap_offset, port_info->vap_mask);
	sif = get_dp_port_subif(port_info, vap);

	if (inst_info->swdev_flag && sif->swdev_en) {
		if (reset)
			flag |= DP_OPS_RESET;

		if (dp_set_net_dev_ops_priv(dp_dev->dev,
					    &dp_ndo_get_port_parent_id,
					    offset, flag)) {
			pr_err("%s failed to register ndo_get_port_parent_id\n",
			       __func__);
			return DP_FAILURE;
		}
	}

	return DP_SUCCESS;
}

void dp_switchdev_exit(void)
{
	unregister_switchdev_blocking_notifier(&dp_swdev_blocking_nb);
	unregister_switchdev_notifier(&dp_swdev_atomic_nb);
	dp_swdev_bridge_id_entry_free();
}

int dp_switchdev_init(void)
{
	int ret;

	ret = dp_swdev_bridge_id_entry_init();
	if (ret)
		return ret;

	ret = register_switchdev_notifier(&dp_swdev_atomic_nb);
	if (ret) {
		pr_err("%s: register_switchdev_notifier failed: %d\n",
		       __func__, ret);
		goto err_free;
	}

	ret = register_switchdev_blocking_notifier(&dp_swdev_blocking_nb);
	if (ret) {
		pr_err("%s: register_switchdev_blocking_notifier failed: %d\n",
		       __func__, ret);
		goto err_unreg_atomic;
	}

	return DP_SUCCESS;

err_unreg_atomic:
	unregister_switchdev_notifier(&dp_swdev_atomic_nb);
err_free:
	dp_swdev_bridge_id_entry_free();
	return ret;
}
#endif
