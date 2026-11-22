// SPDX-License-Identifier: GPL-2.0
/*****************************************************************************
 * Copyright (c) 2020 - 2021, MaxLinear, Inc.
 * Copyright 2018 - 2020 Intel Corporation
 *
 * For licensing information, see the file 'LICENSE' in the root folder of
 * this software module.

*******************************************************************************/

#include <linux/module.h>
#include <linux/types.h> /* size_t */
#include <linux/inetdevice.h>
#include <linux/if_vlan.h>
#include <net/switchdev.h>
#include <net/datapath_api.h>
#include <net/datapath_proc_api.h>
#include "datapath.h"
#include "datapath_instance.h"
#include "datapath_swdev_api.h"
#include "datapath_swdev.h"

static int dp_event(struct notifier_block *this,
		    unsigned long event, void *ptr);
static struct notifier_block dp_dev_notifier = {
	dp_event, /*handler*/
	NULL,
	0
};

int register_notifier(u32 flag)
{
	return register_netdevice_notifier(&dp_dev_notifier);
}

int unregister_notifier(u32 flag)
{
	return unregister_netdevice_notifier(&dp_dev_notifier);
}

int dp_notifier_invoke(int inst, struct net_device *dev,
		       u32 port_id, u32 subif_id, enum DP_EVENT_TYPE type)
{
	struct pmac_port_info *port_info;
	struct dp_evt_notif_data notif_data = { 0 };

	if (dp_mod_exiting)
		return DP_FAILURE;
	port_info = get_dp_port_info(inst, port_id);

	notif_data.inst = inst;
	notif_data.dev = dev;
	notif_data.dev_port = port_info->dev_port;
	notif_data.mod = port_info->owner;
	notif_data.dpid = port_id;

	switch (type) {
	case DP_EVENT_ALLOC_PORT:
		break;
	case DP_EVENT_DE_ALLOC_PORT:
		break;
	case DP_EVENT_REGISTER_DEV:
		break;
	case DP_EVENT_DE_REGISTER_DEV:
		break;
	case DP_EVENT_REGISTER_SUBIF:
	case DP_EVENT_DE_REGISTER_SUBIF:
		notif_data.subif = subif_id;
		break;
	default:
		pr_err("%s Unsupported Event %d\n", __func__, type);
		return DP_FAILURE;
	}

#ifdef DP_SPIN_LOCK
#warning blocking_notifier will not work with DP_SPIN_LOCK, use atomic_notifier
#endif
	/* blocking_notifier_call_chain uses a semaphore to lock the execution,
	 * the atomic_notifier uses a rcu_read_lock. Using the semaphore is
	 * preferred, but only possible when it is not called inside a spinlock.
	 * When DP_SPIN_LOCK is defined this is called from a spinlock.
	 */
	blocking_notifier_call_chain(&dp_evt_notif_list, type, &notif_data);

	return DP_SUCCESS;
}

static bool has_valid_lct_link_partner(struct pmac_port_info *port)
{
	return port->lct_idx && is_valid_ether_addr(port->lct_link_partner_mac);
}

#if IS_ENABLED(CONFIG_INTEL_DATAPATH_SWITCHDEV)
static void dp_event_mac_cfg(struct inst_info *dp_info, struct dp_dev *dp_dev,
			     struct pmac_port_info *port, dp_subif_t *subif,
			     u8 *addr, bool add)
{
	if (add) {
		if (dp_info->dp_mac_set)
			dp_info->dp_mac_set(0, dp_dev->fid, dp_dev->inst, addr);
		if (!subif->subif && has_valid_lct_link_partner(port) &&
		    dp_info->dp_mac_set)
			dp_info->dp_mac_set(dp_dev->bp, dp_dev->fid,
					    dp_dev->inst,
					    port->lct_link_partner_mac);
	} else {
		if (dp_info->dp_mac_reset)
			dp_info->dp_mac_reset(0, dp_dev->fid, dp_dev->inst,
					      addr);
		if (!subif->subif && has_valid_lct_link_partner(port) &&
		    dp_info->dp_mac_reset)
			dp_info->dp_mac_reset(dp_dev->bp, dp_dev->fid,
					      dp_dev->inst,
					      port->lct_link_partner_mac);
	}
}

static void dp_event_set_sif_fid(struct pmac_port_info *port, int inst,
				 struct net_device *dev, u16 fid)
{
	struct inst_property *prop = &dp_port_prop[inst];
	int i;

	for (i = 0; i < prop->info.cap.max_num_subif_per_port; i++) {
		struct dp_subif_info *sif = get_dp_port_subif(port, i);

		if (sif->netif == dev) {
			DP_DEBUG(DP_DBG_FLAG_NOTIFY, "vap:%d fid:%u\n", i, fid);
			sif->fid = fid;
		}
	}
}

/* Caller must hold dp_lock */
static void dp_event_cleanup_unused_br(struct net_device *br_dev)
{
	struct br_info *br_info;
	bool free_br = false;

	rcu_read_lock();
	if (!dp_persist_bridge_lookup_rcu(br_dev)) {
		br_info = dp_swdev_bridge_entry_lookup_rcu(br_dev);
		if (br_info && list_empty(&br_info->bp_list))
			free_br = true;
	}
	rcu_read_unlock();

	if (free_br)
		dp_notif_br_free(br_dev);
}

static void dp_event_changeupper_link(struct net_device *dev,
				      struct net_device *br_dev,
				      struct netlink_ext_ack *extack)
{
	struct persist_bridge_port pbp_init = { 0 }, *pbp;
	struct persist_bridge pb_init = { 0 };
	struct dp_subif_data data = { 0 };
	dp_subif_t *subif = NULL;
	dp_subif_t base_subif = { 0 };
	dp_subif_t logic_subif;
	struct net_device *base_dev = NULL;
	struct module *owner = NULL;
	struct pmac_port_info *port;
	struct dp_subif_info *sif;
	struct inst_info *dp_info;
	struct br_info *br_info;
	struct dp_dev *dp_dev;
	u8 *addr = (u8 *)dev->dev_addr;
	bool is_logic = false;
	bool have_br = false;
	int inst, vap, fid = 0, err;

	subif = kzalloc(sizeof(*subif), GFP_ATOMIC);
	if (!subif)
		return;

	DP_LIB_LOCK(&dp_lock);
	dp_dev = dp_dev_lookup(dev);
	if (dp_dev) {
		if (!(dp_dev->owner & DP_OPS_OWNER_DPM))
			goto out_unlock;
		if (dp_get_netif_subifid(dev, NULL, NULL, NULL, subif, 0))
			goto out_unlock;
		inst = dp_dev->inst;
		port = get_dp_port_info(inst, dp_dev->ep);
		vap = GET_VAP(subif->subif, port->vap_offset, port->vap_mask);
		sif = get_dp_port_subif(port, vap);
		if ((sif->data_flag_ops & DP_SUBIF_NON_CPU_MAC) ||
		    sif->swdev_en != 1)
			goto out_unlock;
		base_dev = dev;
	} else if (is_vlan_dev(dev)) {
		struct pmac_port_info *base_port;
		struct dp_subif_info *base_sif;
		struct dp_dev *base_dp_dev;
		struct bp_pmapper *bp_info;
		bool cpu_port_en;

		base_dev = get_base_dev(dev, -1);
		if (!base_dev || !dp_swdev_port_dev_check(base_dev))
			goto out_unlock;
		base_dp_dev = dp_dev_lookup(base_dev);
		if (!base_dp_dev || !(base_dp_dev->owner & DP_OPS_OWNER_DPM))
			goto out_unlock;
		if (dp_get_netif_subifid(base_dev, NULL, NULL, NULL,
					 &base_subif, 0))
			goto out_unlock;

		base_port = get_dp_port_info(base_subif.inst,
					     base_subif.port_id);
		vap = GET_VAP(base_subif.subif, base_port->vap_offset,
			      base_port->vap_mask);
		base_sif = get_dp_port_subif(base_port, vap);
		if ((base_sif->data_flag_ops & DP_SUBIF_NON_CPU_MAC) ||
		    base_sif->swdev_en != 1)
			goto out_unlock;

		bp_info = get_dp_bp_info(base_subif.inst, base_subif.bport);
		owner = base_port->owner;
		cpu_port_en = base_sif->cpu_port_en;
		inst = base_subif.inst;

		data.flag_ops |= DP_SUBIF_BR_DOMAIN;
		data.domain_id = bp_info->domain_id;
		data.domain_members = bp_info->domain_member;
		if (!cpu_port_en)
			data.flag_ops |= DP_SUBIF_BP_CPU_DISABLE;

		DP_LIB_UNLOCK(&dp_lock);

		logic_subif = base_subif;
		logic_subif.subif = -1;
		if (dp_register_subif_ext(inst, owner, dev, dev->name,
					  &logic_subif, &data,
					  DP_F_SUBIF_LOGICAL)) {
			pr_err("%s: register subif-%s fail\n",
			       __func__, dev->name);
			goto out_free;
		}
		is_logic = true;

		DP_LIB_LOCK(&dp_lock);
		dp_dev = dp_dev_lookup(dev);
		if (!dp_dev ||
		    dp_get_netif_subifid(dev, NULL, NULL, NULL, subif, 0)) {
			DP_LIB_UNLOCK(&dp_lock);
			goto err_dereg_logic;
		}
		inst = dp_dev->inst;
		port = get_dp_port_info(inst, dp_dev->ep);
		vap = GET_VAP(subif->subif, port->vap_offset, port->vap_mask);
		sif = get_dp_port_subif(port, vap);
	} else {
		goto out_unlock;
	}

	dp_info = get_dp_prop_info(inst);
	if (!is_logic)
		dp_event_mac_cfg(dp_info, dp_dev, port, subif, addr, false);

	pb_init.avm_flood_ratelimit = 0;
	pbp_init.base_dev = base_dev;
	pbp_init.is_logic_dev = is_logic;
	pbp_init.offloaded = false;
	pbp_init.flags = DP_PORT_LEARNING | DP_PORT_FLOOD |
			 DP_PORT_MCAST_FLOOD | DP_PORT_BCAST_FLOOD;
	pbp_init.flags |= port->bp_hairpin_cap ? DP_PORT_HAIRPIN : 0;

	pbp = dp_persist_bridge_port_add_rcu(br_dev, &pb_init, dev, &pbp_init);
	if (IS_ERR(pbp)) {
		pr_err("Failed to initialize persistent bridge port for %s on %s: %ld\n",
		       dev->name, br_dev->name, PTR_ERR(pbp));
		DP_LIB_UNLOCK(&dp_lock);
		goto err_dereg_logic;
	}

	rcu_read_lock();
	br_info = dp_swdev_bridge_entry_lookup_rcu(br_dev);
	if (br_info) {
		have_br = true;
		fid = br_info->fid;
	}
	rcu_read_unlock();

	if (!have_br) {
		fid = dp_notif_br_alloc(br_dev);
		if (fid <= 0) {
			pr_err("FID alloc failed in %s\n", __func__);
			dp_persist_bridge_port_del_rcu(br_dev, dev);
			DP_LIB_UNLOCK(&dp_lock);
			goto err_dereg_logic;
		}
	}

	dp_dev->fid = fid;
	if (!is_logic) {
		dp_event_set_sif_fid(port, inst, dev, fid);
		if (dev->flags & IFF_UP)
			dp_event_mac_cfg(dp_info, dp_dev, port, subif,
					 addr, true);
	}

	DP_LIB_UNLOCK(&dp_lock);

	err = switchdev_bridge_port_offload(dev, base_dev, NULL, NULL, NULL,
					    false, extack);

	DP_LIB_LOCK(&dp_lock);
	if (!err) {
		rcu_read_lock();
		pbp = dp_persist_bridge_port_lookup_rcu(br_dev, dev);
		if (pbp)
			pbp->offloaded = true;
		rcu_read_unlock();
		goto out_unlock;
	}

	/* Roll back DPM state if switchdev offload failed */
	dp_dev = dp_dev_lookup(dev);
	if (!is_logic && dp_dev) {
		dp_event_mac_cfg(dp_info, dp_dev, port, subif, addr, false);
		dp_dev->fid = 0;
		dp_event_set_sif_fid(port, inst, dev, 0);
		if (dev->flags & IFF_UP)
			dp_event_mac_cfg(dp_info, dp_dev, port, subif,
					 addr, true);
	}
	dp_persist_bridge_port_del_rcu(br_dev, dev);
	dp_event_cleanup_unused_br(br_dev);
	DP_LIB_UNLOCK(&dp_lock);

err_dereg_logic:
	if (is_logic && owner)
		dp_register_subif(owner, dev, dev->name, &base_subif,
				  DP_F_DEREGISTER | DP_F_SUBIF_LOGICAL);
	goto out_free;

out_unlock:
	DP_LIB_UNLOCK(&dp_lock);
out_free:
	kfree(subif);
}

static void dp_event_changeupper_unlink(struct net_device *dev,
					struct net_device *br_dev)
{
	struct persist_bridge_port *pbp;
	struct net_device *base_dev = NULL;
	struct module *owner = NULL;
	dp_subif_t base_subif = { 0 };
	dp_subif_t *subif = NULL;
	struct dp_dev *dp_dev;
	struct br_info *br_info;
	bool was_offloaded, was_logic, in_br = false;
	bool have_base_subif = false;

	subif = kzalloc(sizeof(*subif), GFP_ATOMIC);
	if (!subif)
		return;

	DP_LIB_LOCK(&dp_lock);
	rcu_read_lock();
	pbp = dp_persist_bridge_port_lookup_rcu(br_dev, dev);
	if (!pbp) {
		rcu_read_unlock();
		DP_LIB_UNLOCK(&dp_lock);
		kfree(subif);
		return;
	}
	was_offloaded = pbp->offloaded;
	was_logic = pbp->is_logic_dev;
	base_dev = pbp->base_dev;
	rcu_read_unlock();

	dp_dev = dp_dev_lookup(dev);
	if (dp_dev) {
		rcu_read_lock();
		br_info = dp_swdev_bridge_entry_lookup_rcu(br_dev);
		if (br_info && get_bp_from_list(br_info, dp_dev->bp))
			in_br = true;
		rcu_read_unlock();

		if (in_br)
			dp_del_br_if(dev, br_dev, dp_dev->inst, dp_dev->bp);

		if (!was_logic) {
			struct pmac_port_info *port =
				get_dp_port_info(dp_dev->inst, dp_dev->ep);
			struct inst_info *dp_info =
				get_dp_prop_info(dp_dev->inst);
			u8 *addr = (u8 *)dev->dev_addr;

			if (!dp_get_netif_subifid(dev, NULL, NULL, NULL,
						  subif, 0))
				dp_event_mac_cfg(dp_info, dp_dev, port, subif,
						 addr, false);
			dp_dev->fid = 0;
			dp_event_set_sif_fid(port, dp_dev->inst, dev, 0);
			if (dev->flags & IFF_UP)
				dp_event_mac_cfg(dp_info, dp_dev, port, subif,
						 addr, true);
		}
	}

	dp_persist_bridge_port_del_rcu(br_dev, dev);
	dp_event_cleanup_unused_br(br_dev);

	if (was_logic && base_dev &&
	    !dp_get_netif_subifid(base_dev, NULL, NULL, NULL, &base_subif, 0)) {
		owner = get_dp_port_info(base_subif.inst,
					 base_subif.port_id)->owner;
		have_base_subif = true;
	}
	DP_LIB_UNLOCK(&dp_lock);

	if (was_offloaded)
		switchdev_bridge_port_unoffload(dev, NULL, NULL, NULL);

	if (was_logic && have_base_subif && owner)
		dp_register_subif(owner, dev, dev->name, &base_subif,
				  DP_F_DEREGISTER | DP_F_SUBIF_LOGICAL);

	kfree(subif);
}
#endif

int dp_event(struct notifier_block *this, unsigned long event, void *ptr)
{
#if IS_ENABLED(CONFIG_INTEL_DATAPATH_SWITCHDEV)
	struct netdev_notifier_changeupper_info *cu;
	struct netlink_ext_ack *extack;
	struct net_device *dev;
	u8 *addr;
	struct dp_dev *dp_dev;
	int inst, vap = 0;
	struct pmac_port_info *port;
	dp_subif_t *subif = NULL;
	struct dp_subif_info *sif;
	struct inst_info *dp_info;

	if (dp_late_init() <= 0)
		return NOTIFY_DONE;
	dev = netdev_notifier_info_to_dev(ptr);
	if (!dev)
		return NOTIFY_DONE;

	if (event == NETDEV_UNREGISTER && netif_is_bridge_master(dev)) {
		DP_LIB_LOCK(&dp_lock);
		dp_notif_br_free(dev);
		DP_LIB_UNLOCK(&dp_lock);
		return NOTIFY_DONE;
	}

	addr = (u8 *)dev->dev_addr;
	if (!addr || dev->addr_len != ETH_ALEN) /* only support ethernet */
		return NOTIFY_DONE;
	if (is_zero_ether_addr(addr)) {
		DP_DEBUG(DP_DBG_FLAG_NOTIFY,
			 "Skip zero mac address for %s\n", dev->name);
		return NOTIFY_DONE;
	}

	if (event == NETDEV_CHANGEUPPER) {
		cu = ptr;
		if (!cu || !cu->upper_dev ||
		    !netif_is_bridge_master(cu->upper_dev))
			return NOTIFY_DONE;
		if (cu->linking) {
			extack = netdev_notifier_info_to_extack(ptr);
			dp_event_changeupper_link(dev, cu->upper_dev, extack);
		} else {
			dp_event_changeupper_unlink(dev, cu->upper_dev);
		}
		return NOTIFY_DONE;
	}

	DP_LIB_LOCK(&dp_lock);
	dp_dev = dp_dev_lookup(dev);
	if (!dp_dev) {
		DP_DEBUG(DP_DBG_FLAG_NOTIFY,
			 "datapath dev(%s) not exists!!,No mac config\n",
			 dev->name);
		goto out_unlock;
	}

	if (!(dp_dev->owner & DP_OPS_OWNER_DPM))
		goto out_unlock;

	subif = kzalloc(sizeof(*subif), GFP_ATOMIC);
	if (!subif)
		goto out_unlock;

	inst = dp_dev->inst;
	port = get_dp_port_info(inst, dp_dev->ep);
	if (dp_get_netif_subifid(dev, NULL, NULL, NULL, subif, 0)) {
		DP_DEBUG(DP_DBG_FLAG_DBG,
			 "get subifid fail(%s), No Mac config\n",
			 dev->name);
		goto out_unlock;
	}
	vap = GET_VAP(subif->subif, port->vap_offset,
		      port->vap_mask);
	sif = get_dp_port_subif(port, vap);
	if (sif->data_flag_ops & DP_SUBIF_NON_CPU_MAC) {
		DP_DEBUG(DP_DBG_FLAG_DBG,
			 "dev(%s) %s for %s\n",
			 dev->name,
			 "Skip Manual CPU MAC address setting",
			 "DP_SUBIF_NON_CPU_MAC");
		goto out_unlock;
	}
	dp_info = get_dp_prop_info(inst);

	switch (event) {
	case NETDEV_GOING_DOWN:
		if (sif->netif != dev)
			break;
		DP_DEBUG(DP_DBG_FLAG_NOTIFY,
			 "%s%d %s%d %s%s %s%02x%02x%02x%02x%02x%02x\n",
			 "Rem MAC with BP:",
			 sif->bp, "FID:", dp_dev->fid,
			 "dev:", dev->name,
			 "MAC:", addr[0], addr[1], addr[2],
			 addr[3], addr[4], addr[5]);
		dp_event_mac_cfg(dp_info, dp_dev, port, subif, addr, false);
		break;
	case NETDEV_UP:
		if (sif->netif != dev)
			break;
		DP_DEBUG(DP_DBG_FLAG_NOTIFY,
			 "%s%d %s%d %s%s %s%02x%02x%02x%02x%02x%02x\n",
			 "ADD MAC with BP:",
			 sif->bp, "FID:", dp_dev->fid,
			 "dev:", dev->name,
			 "MAC:", addr[0], addr[1], addr[2],
			 addr[3], addr[4], addr[5]);
		dp_event_mac_cfg(dp_info, dp_dev, port, subif, addr, true);
		break;
	case NETDEV_UNREGISTER:
		DP_DEBUG(DP_DBG_FLAG_NOTIFY,
			 "DevUnreg %s:%02x:%02x:%02x:%02x:%02x:%02x\n",
			 dev->name,
			 addr[0], addr[1], addr[2],
			 addr[3], addr[4], addr[5]);
		break;
	case NETDEV_CHANGEADDR:
		DP_DEBUG(DP_DBG_FLAG_NOTIFY,
			 "DevChg %s:%02x:%02x:%02x:%02x:%02x:%02x\n",
			 dev->name,
			 addr[0], addr[1], addr[2],
			 addr[3], addr[4], addr[5]);
		break;
	default:
		break;
	}

out_unlock:
	kfree(subif);
	DP_LIB_UNLOCK(&dp_lock);
#endif
	return NOTIFY_DONE;
}

BLOCKING_NOTIFIER_HEAD(dp_evt_notif_list);
static int dp_notifier_cb(struct notifier_block *self, unsigned long action,
			  void *data)
{
	struct dp_evt_notif_data *notif_data = data;
	struct dp_evt_notif_info *evt_notif = NULL;
	struct dp_event_info info;

	if (!data) {
		pr_err("invalid notifier data\n");
		return -EINVAL;
	}

	evt_notif = container_of(self, struct dp_evt_notif_info, nb);
	if (!evt_notif->evt_info.dp_event_cb) {
		pr_err("skipping event 0x%lx, callback not registerd: owner[%d] type[0x%x]\n",
		       action, evt_notif->evt_info.owner,
		       evt_notif->evt_info.type);
		goto end;
	}

	if (evt_notif->evt_info.inst != notif_data->inst)
		goto end;

	switch (evt_notif->evt_info.type & action) {
	case DP_EVENT_INIT:
		info.init_info.dev = notif_data->dev;
		info.init_info.owner = notif_data->mod;
		info.init_info.dev_port = notif_data->dev_port;
		break;
	case DP_EVENT_ALLOC_PORT:
		info.alloc_info.dev = notif_data->dev;
		info.alloc_info.owner = notif_data->mod;
		info.alloc_info.dev_port = notif_data->dev_port;
		break;
	case DP_EVENT_DE_ALLOC_PORT:
		info.de_alloc_info.dev = notif_data->dev;
		info.de_alloc_info.owner = notif_data->mod;
		info.de_alloc_info.dev_port = notif_data->dev_port;
		break;
	case DP_EVENT_REGISTER_DEV:
		info.reg_dev_info.dev = notif_data->dev;
		info.reg_dev_info.dpid = notif_data->dpid;
		info.reg_dev_info.owner = notif_data->mod;
		break;
	case DP_EVENT_DE_REGISTER_DEV:
		info.dereg_dev_info.dev = notif_data->dev;
		info.dereg_dev_info.dpid = notif_data->dpid;
		info.dereg_dev_info.owner = notif_data->mod;
		break;
	case DP_EVENT_REGISTER_SUBIF:
		info.reg_subif_info.dev = notif_data->dev;
		info.reg_subif_info.dpid = notif_data->dpid;
		info.reg_subif_info.subif = notif_data->subif;
		break;
	case DP_EVENT_DE_REGISTER_SUBIF:
		info.de_reg_subif_info.dev = notif_data->dev;
		info.de_reg_subif_info.dpid = notif_data->dpid;
		info.de_reg_subif_info.subif = notif_data->subif;
		break;
	case DP_EVENT_OWNER_SWITCH:
		info.owner_info.dpid = notif_data->dpid;
		info.owner_info.new_owner = notif_data->type;
		break;
	default:
		goto end;
	}

	info.inst = notif_data->inst;
	info.type = action;
	info.data = evt_notif->evt_info.data;
	evt_notif->evt_info.dp_event_cb(&info);
end:
	return NOTIFY_DONE;
}

int register_dp_event_notifier(struct dp_event *info)
{
	struct dp_evt_notif_info *evt_notif;
	struct notifier_block *nb = NULL;
	int ret = 0;

	if (!info) {
		pr_err("%s: invalid info\n", __func__);
		return DP_FAILURE;
	}

	if (!info->id) {
		evt_notif = devm_kzalloc(&g_dp_dev->dev, sizeof(*evt_notif),
					 GFP_ATOMIC);
		if (!evt_notif)
			return DP_FAILURE;

		evt_notif->nb.notifier_call = dp_notifier_cb;
		info->id = &evt_notif->nb;
		nb = &evt_notif->nb;
	} else {
		/* to avoid race between dp_notifier_cb and update_dp_evt_notif_info,
		 * remove nb from list, modify evt_info and re-insert the nb
		 */
		nb = info->id;
		ret = blocking_notifier_chain_unregister(&dp_evt_notif_list,
							 nb);
		if (ret) {
			pr_err("%s: invalid handle\n", __func__);
			return DP_FAILURE;
		}

		evt_notif = container_of(nb, struct dp_evt_notif_info, nb);
	}

	memcpy(&evt_notif->evt_info, info, sizeof(*info));
	blocking_notifier_chain_register(&dp_evt_notif_list, nb);
	return 0;
}

int unregister_dp_event_notifier(struct dp_event *info)
{
	struct dp_evt_notif_info *evt_notif;
	int ret = 0;

	if (!info || !info->id) {
		pr_err("%s:%d: invalid handle\n", __func__, __LINE__);
		return DP_FAILURE;
	}

	ret = blocking_notifier_chain_unregister(&dp_evt_notif_list, info->id);
	if (ret) {
		pr_err("%s:%d: invalid handle\n", __func__, __LINE__);
		return DP_FAILURE;
	}

	evt_notif = container_of(info->id, struct dp_evt_notif_info, nb);
	devm_kfree(&g_dp_dev->dev, evt_notif);
	info->id = NULL;
	return 0;
}

/* NOTE: keep in sync with enum DP_EVENT_OWNER */
const char *dp_event_owner_str[] = {
	[DP_EVENT_OWNER_OTHERS] = "OTHERS",
	[DP_EVENT_OWNER_DPDK] = "DPDK",
	[DP_EVENT_OWNER_PPA] = "PPA",
	[DP_EVENT_OWNER_MIB] = "MIB",
};

/* NOTE: keep in sync with enum DP_EVENT_TYPE_BITS */
const char *dp_event_type_str[] = {
	[DP_EVENT_INIT_BIT] = "INIT",
	[DP_EVENT_ALLOC_PORT_BIT] = "ALLOC_PORT",
	[DP_EVENT_DE_ALLOC_PORT_BIT] = "DE_ALLOC_PORT",
	[DP_EVENT_REGISTER_DEV_BIT] = "REGISTER_DEV",
	[DP_EVENT_DE_REGISTER_DEV_BIT] = "DE_REGISTER_DEV",
	[DP_EVENT_REGISTER_SUBIF_BIT] = "REGISTER_SUBIF",
	[DP_EVENT_DE_REGISTER_SUBIF_BIT] = "DEREGISTER_SUBIF",
	[DP_EVENT_OWNER_SWITCH_BIT] = "OWNER_SWITCH"
};

int proc_dp_event_list_dump(struct seq_file *s, int pos)
{
	struct dp_evt_notif_info *evt_notif;
	struct notifier_block *nb, *next_nb;
	int i;

	if (!capable(CAP_SYS_PACCT))
		return -1;
	if (!dp_port_prop[pos].valid)
		goto NEXT;

	seq_printf(s, "Inst[%d]\n", pos);
	rcu_read_lock();
	nb = rcu_dereference_raw(dp_evt_notif_list.head);
	while (nb) {
		next_nb = rcu_dereference_raw(nb->next);
		evt_notif = container_of(nb, struct dp_evt_notif_info, nb);
		if (evt_notif->evt_info.inst != pos) {
			nb = next_nb;
			continue;
		}
		if (evt_notif->evt_info.owner < DP_EVENT_OWNER_MAX)
			seq_printf(s, " owner: %s\n",
				   dp_event_owner_str[evt_notif->evt_info.owner]);

		seq_puts(s, " type:\n");
		for (i = 0; i < DP_EVENT_MAX_BIT; i++)
			if (evt_notif->evt_info.type & BIT(i))
				seq_printf(s, "  %s\n", dp_event_type_str[i]);

		seq_printf(s, " id: 0x%px\n", evt_notif->evt_info.id);
		nb = next_nb;
	}
	rcu_read_unlock();
NEXT:
	pos++;
	if (pos == DP_MAX_INST)
		return -1;
	return pos;
}
