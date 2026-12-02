// SPDX-License-Identifier: GPL-2.0
/*****************************************************************************
 * Copyright (c) 2020 - 2021, MaxLinear, Inc.
 * Copyright 2016 - 2020 Intel Corporation
 *
 * For licensing information, see the file 'LICENSE' in the root folder of
 * this software module.

*******************************************************************************/

#include <linux/kernel.h>
#include <linux/types.h>
#include <linux/etherdevice.h>
#include <linux/if_bridge.h>
#include <net/datapath_api.h>
#include "../datapath_swdev.h"
#include "../datapath.h"
#include "../datapath_instance.h"
#include "datapath_misc.h"

#if IS_ENABLED(CONFIG_INTEL_DATAPATH_SWITCHDEV)
int dp_swdev_alloc_bridge_id(int inst)
{
	GSW_BRIDGE_alloc_t br;
	struct core_ops *gsw_ops;

	gsw_ops = dp_port_prop[inst].ops[GSWIP_R];
	if (gsw_ops->gsw_brdg_ops.Bridge_Alloc(gsw_ops, &br)) {
		pr_err("%s Failed to get a FID\n", __func__);
		return DP_FAILURE;
	}
	DP_DEBUG(DP_DBG_FLAG_SWDEV, "FID=%d\n", br.nBridgeId);
	return br.nBridgeId;
}

int dp_swdev_get_dp_port_from_bp(struct br_info *br_item, int bport,
				 u32 *priv_flag)
{
	struct bridge_member_port *bport_list = NULL;

	list_for_each_entry (bport_list, &br_item->bp_list, list) {
		if (bport_list->bportid == bport) {
			*priv_flag = bport_list->dev_priv_flag;
			return bport_list->dp_port;
		}
	}

	return DP_FAILURE;
}

/* bp_member - Bridge port to be configured to cur_bport's port map
 * cur_bp - Bport which is getting configured
 * Note: domain validity check not require for CPU BP,
 * hairpin mode configuration
 */
bool is_valid_domain(int inst, int curr_bp, int bp_member)
{
	struct bp_pmapper *curr_bp_info;
	struct bp_pmapper *bp_mem_info;

	curr_bp_info = get_dp_bp_info(inst, curr_bp);
	bp_mem_info = get_dp_bp_info(inst, bp_member);

	if ((bp_member == CPU_BP) || (bp_member == curr_bp))
		return true;

	DP_DEBUG(DP_DBG_FLAG_SWDEV, "domain_member:0x%x domain_id:%d\n",
		 curr_bp_info->domain_member,
		 bp_mem_info->domain_id);
	/* check BP member's domain id present in current BP domain member */
	if (curr_bp_info->domain_member & (1 << bp_mem_info->domain_id))
		return true;

	return false;
}

/* bport     - Bridge member port in the bport list
 * cfg_bport - Bridge port to be configured to cur_bport port map
 * cur_bport - Bport which is getting configured, only for debug
 * isolate   - 1 - isolate feature is set, otherwise 0
 * priv_flag - bp dev priv flags (like IFF_NO_QUEUE)
 * loop_dis  - If set do not add this dp port's bp into other bp's member
 *			   port map
 * bport_cfg - Gswip structure for the currently configured bridge port
 * reset	 - 1 means bridge config reset, otherwise setting
 */
static void dp_cfg_br_portmap(int inst, struct bridge_member_port *bport,
			      int cfg_bport, int cur_bport, bool isolate, u32 priv_flag,
			      u16 loop_dis, int dp_port, GSW_BRIDGE_portConfig_t *bport_cfg,
			      int reset)
{
	struct bp_pmapper *bp_info;
	struct pmac_port_info *p_info = NULL;

	bp_info = get_dp_bp_info(inst, cur_bport);
	if (dp_port >= 0)
		p_info = get_dp_port_info(inst, dp_port);

	if (reset || isolate) {
		DP_DEBUG(DP_DBG_FLAG_SWDEV,
			 "UnSet BP=%d to BP=%d\n", cfg_bport, cur_bport);
		UNSET_BP_MAP(bport_cfg->nBridgePortMap, cfg_bport);
		/* reset bridge member port info from DP bridge port table */
		UNSET_BP_MAP(bp_info->bp_member_map, cfg_bport);

		return;
	}

	/* if member to be added for current bp,
	 * share same dp_port with no loop set or with IFF_NO_QUEUE set
	 * then don't add the member to its portmap
	 */
	if (((priv_flag & IFF_NO_QUEUE) &&
	     (p_info && is_xpon(p_info->alloc_flags))) ||
	    (loop_dis && bport->dp_port == dp_port)) {
		DP_DEBUG(DP_DBG_FLAG_SWDEV,
			 "UnSet BP=%d to BP=%d\n", cfg_bport, cur_bport);
		UNSET_BP_MAP(bport_cfg->nBridgePortMap, cfg_bport);
		/* reset bridge member port info from DP bridge port table */
		UNSET_BP_MAP(bp_info->bp_member_map, cfg_bport);
	} else {
		DP_DEBUG(DP_DBG_FLAG_SWDEV,
			 "Set BP=%d to BP=%d\n", cfg_bport, cur_bport);
		if (is_valid_domain(inst, cur_bport, cfg_bport))
			SET_BP_MAP(bport_cfg->nBridgePortMap, cfg_bport);
		/* Add bridge member port info to DP bridge port table */
		SET_BP_MAP(bp_info->bp_member_map, cfg_bport);
	}

	return;
}

/* Go through all other bridge ports in list other than cur bridge port,
 * Reset=0
 *     Unset all other bridge ports from the current bridge port if loop_dis=1
 *     Set all other bridge ports to the current bridge port if loop_dis=0
 *     if hairpin=1
 *			set current bridge port to the current bridge port portmap
 * Reset=1
 *     Unset all other bridge ports from the current bridge port
 *     if hairpin=1,
 *			unset current bridge port from the crrent bridge port portmap
 */
static int dp_cfg_own_bridgeport(struct br_info *br_item,
				 struct bridge_member_port *bport_self,
				 int bport, int reset)
{
	struct bridge_member_port *bport_list = NULL;
	GSW_BRIDGE_portConfig_t *brportcfg;
	struct core_ops *gsw_ops;
	struct brdgport_ops *gsw_bp;
	int dp_port = -1;
	u32 inst = br_item->inst;
	struct pmac_port_info *p_info;
	bool hairpin = false;
	bool isolate = false;
	bool learning = false;
	bool mcast_dest_lookup = true;
	bool mcast_src_lookup = false;
	bool software_fwd = false;

	/* In reset case, entry is already removed from bridge port list */
	if (reset) {
		p_info = get_dp_port_info(br_item->inst, br_item->dp_port);
	} else {
		dp_subif_t subif;
		int vap;
		struct dp_subif_info *sif;

		if (WARN_ON(!bport_self))
			return DP_FAILURE;
		dp_port = bport_self->dp_port;
		p_info = get_dp_port_info(inst, dp_port);
		if (!p_info) {
			pr_err("%s dp_port:%d is invalid\n", __func__, dp_port);
			return DP_FAILURE;
		}
		if (dp_get_netif_subifid(bport_self->dev, NULL, NULL, NULL, &subif, 0)) {
			pr_err("%s dev:%s has no associated subif\n", __func__, bport_self->dev->name);
			return DP_FAILURE;
		}

		hairpin = !(bport_self->persist->flags & DP_PORT_ISOLATED) &&
			  !(bport_self->persist->flags & DP_PORT_SOFTWARE_FWD) &&
			   (bport_self->persist->flags & DP_PORT_HAIRPIN);
		isolate = bport_self->persist->flags & DP_PORT_ISOLATED;
		learning = !(bport_self->persist->flags & DP_PORT_SOFTWARE_FWD) &&
			    (bport_self->persist->flags & DP_PORT_LEARNING);
		mcast_dest_lookup = bport_self->persist->flags & DP_PORT_MCAST_DEST_LOOKUP;
		mcast_src_lookup = bport_self->persist->flags & DP_PORT_MCAST_SRC_LOOKUP;
		software_fwd = bport_self->persist->flags & DP_PORT_SOFTWARE_FWD;

		vap = GET_VAP(subif.subif, p_info->vap_offset, p_info->vap_mask);
		sif = get_dp_port_subif(p_info, vap);
		if (sif->mac_learn_dis == DP_MAC_LEARNING_DIS)
			learning = false;
	}

	gsw_ops = dp_port_prop[inst].ops[GSWIP_R];
	gsw_bp = &gsw_ops->gsw_brdgport_ops;
	brportcfg = kzalloc(sizeof(*brportcfg), GFP_ATOMIC);
	if (!brportcfg)
		return DP_FAILURE;
	/* To set other bridge port members to the current bport */
	brportcfg->nBridgePortId = bport;
	brportcfg->eMask = GSW_BRIDGE_PORT_CONFIG_MASK_BRIDGE_PORT_MAP;
	if (gsw_bp->BridgePort_ConfigGet(gsw_ops, brportcfg)) {
		kfree(brportcfg);
		DP_DEBUG(DP_DBG_FLAG_SWDEV,
			 "BridgePort_ConfigGet fail:bp=%d\n", bport);
		return DP_FAILURE;
	}

	if (!hairpin || !is_valid_domain(inst, bport, bport))
		UNSET_BP_MAP(brportcfg->nBridgePortMap, bport);
	else
		SET_BP_MAP(brportcfg->nBridgePortMap, bport);

	DP_DEBUG(DP_DBG_FLAG_SWDEV,
		 "Hairpin %s BP=%d to BP=%d\n",
		 !hairpin ? "Unset" : "Set",
		 bport, bport);

	list_for_each_entry (bport_list, &br_item->bp_list, list) {
		bool isolate_both = isolate &&
				    (bport_list->persist->flags & DP_PORT_ISOLATED);
		bool software_fwd_any = software_fwd ||
					(bport_list->persist->flags & DP_PORT_SOFTWARE_FWD);

		if (bport_list->bportid == bport)
			continue;
		dp_cfg_br_portmap(br_item->inst, bport_list, bport_list->bportid,
				  bport, isolate_both || software_fwd_any,
				  bport_list->dev_priv_flag, p_info->loop_dis,
				  dp_port, brportcfg, reset);
	}

	if (reset || software_fwd)
		brportcfg->nBridgeId = CPU_FID; /* reset of FID */
	else
		brportcfg->nBridgeId = br_item->fid;
	brportcfg->eMask = GSW_BRIDGE_PORT_CONFIG_MASK_BRIDGE_ID |
			   GSW_BRIDGE_PORT_CONFIG_MASK_BRIDGE_PORT_MAP |
			   GSW_BRIDGE_PORT_CONFIG_MASK_MC_SRC_MAC_LEARNING |
			   GSW_BRIDGE_PORT_CONFIG_MASK_MC_DEST_IP_LOOKUP |
			   GSW_BRIDGE_PORT_CONFIG_MASK_MC_SRC_IP_LOOKUP |
			   GSW_BRIDGE_PORT_CONFIG_MASK_MAC_LEARNING_LIMIT;

	/* Limit the MAC learning on each port by default to 254 entries.
	 * The PRX300 SDL TMR requires us to limit this by default.
	 */
	brportcfg->nMacLearningLimit = GSWIP_LEARN_LIMIT_PORT_MAX;
	brportcfg->bMacLearningLimitEnable = 1;
	brportcfg->bSrcMacLearningDisable = !learning;
	brportcfg->bMcDestIpLookupDisable = !mcast_dest_lookup;
	brportcfg->bMcSrcIpLookupEnable = mcast_src_lookup;
	if (gsw_bp->BridgePort_ConfigSet(gsw_ops, brportcfg)) {
		kfree(brportcfg);
		pr_err("%s: Fail in allocating/configuring bridge port\n",
		       __func__);
		return DP_FAILURE;
	}
	kfree(brportcfg);
	return DP_SUCCESS;
}

/* Go through all other bridge ports in list other than cur bridge port,
 * Reset=0
 *     Unset currrent bridge port from all other bridge port if loop_dis=1
 *     Set currrent bridge port from all other bridge port if loop_dis=0
 *	   if isolate=1
 *			Unset current bridge port from all other bridge ports if isolate=1
 * Reset=1
 *     Unset current bridge port from all other bridge ports in list
 */
static int dp_cfg_other_bridgeport(struct br_info *br_item,
				   struct bridge_member_port *bport_self,
				   int bport, int reset)
{
	struct bridge_member_port *bport_list = NULL;
	GSW_BRIDGE_portConfig_t *brportcfg;
	struct core_ops *gsw_ops;
	struct brdgport_ops *gsw_bp;
	int dp_port = -1;
	u32 priv_flag = 0;
	struct pmac_port_info *p_info;
	u32 inst = br_item->inst;
	bool isolate = false;
	bool software_fwd = false;

	/* In reset case, entry is already removed from bridge port list */
	if (reset) {
		p_info = get_dp_port_info(br_item->inst, br_item->dp_port);
	} else {
		if (WARN_ON(!bport_self))
			return DP_FAILURE;
		dp_port = bport_self->dp_port;
		dp_port = dp_swdev_get_dp_port_from_bp(br_item, bport, &priv_flag);
		p_info = get_dp_port_info(inst, dp_port);
		isolate = bport_self->persist->flags & DP_PORT_ISOLATED;
		software_fwd = bport_self->persist->flags & DP_PORT_SOFTWARE_FWD;
 	}

	gsw_ops = dp_port_prop[inst].ops[GSWIP_R];
	gsw_bp = &gsw_ops->gsw_brdgport_ops;
	brportcfg = kmalloc(sizeof(*brportcfg), GFP_ATOMIC);
	if (!brportcfg)
		return DP_FAILURE;
	/* To set other member portmap with current bridge port */
	list_for_each_entry (bport_list, &br_item->bp_list, list) {
		bool isolate_both = isolate &&
				    (bport_list->persist->flags & DP_PORT_ISOLATED);
		bool software_fwd_any = software_fwd ||
					(bport_list->persist->flags & DP_PORT_SOFTWARE_FWD);

		if (bport_list->bportid == bport)
			continue;

		memset(brportcfg, 0, sizeof(GSW_BRIDGE_portConfig_t));
		brportcfg->nBridgePortId = bport_list->bportid;
		brportcfg->eMask = GSW_BRIDGE_PORT_CONFIG_MASK_BRIDGE_PORT_MAP;
		if (gsw_bp->BridgePort_ConfigGet(gsw_ops, brportcfg)) {
			kfree(brportcfg);
			pr_err("%s fail in getting br port config\r\n", __func__);
			return DP_FAILURE;
		}

		dp_cfg_br_portmap(br_item->inst, bport_list, bport,
				  bport_list->bportid,
				  isolate_both || software_fwd_any, priv_flag,
				  p_info->loop_dis, dp_port, brportcfg, reset);

		brportcfg->eMask = GSW_BRIDGE_PORT_CONFIG_MASK_BRIDGE_PORT_MAP;
		if (gsw_bp->BridgePort_ConfigSet(gsw_ops, brportcfg)) {
			kfree(brportcfg);
			pr_err("%s Fail alloc/cfg bridge port\n", __func__);
			return DP_FAILURE;
		}
	}
	kfree(brportcfg);
	return DP_SUCCESS;
}

int dp_swdev_bridge_port_cfg_set(struct br_info *br_item,
				 int inst, int bport)
{
	struct bridge_member_port *bport_self;
	struct pmac_port_info *if_p_info;
	int vap;
	struct dp_subif_info *sif;
	struct dp_dev *dp_dev;
	dp_subif_t subif;

	bport_self = get_bp_from_list(br_item, bport);

	/* Skip reconfiguring the bridge port if it is currently down. */
	if (!bport_self)
		return DP_SUCCESS;

	/* To set other bridge port members to the current bport */
	if (dp_cfg_own_bridgeport(br_item, bport_self, bport, 0)) {
		pr_err("%s fail in dp_cfg_own_bridge\n", __func__);
		return DP_FAILURE;
	}

	/* To set other member portmap with current bridge port map */
	if (dp_cfg_other_bridgeport(br_item, bport_self, bport, 0)) {
		pr_err("%s fail in dp_cfg_other_bridge\n", __func__);
		return DP_FAILURE;
	}

	dp_dev = dp_dev_lookup(bport_self->dev);
	if (WARN_ON(!dp_dev) ||
	    WARN_ON(dp_get_netif_subifid(bport_self->dev, NULL, NULL, NULL, &subif, 0)))
		return DP_FAILURE;

	if_p_info = get_dp_port_info(inst, subif.port_id);
	vap = GET_VAP(subif.subif, if_p_info->vap_offset, if_p_info->vap_mask);
	sif = get_dp_port_subif(if_p_info, vap);

	if (bport_self->persist->flags & DP_PORT_SOFTWARE_FWD) {
		struct inst_info *dp_info;

		dp_info = get_dp_prop_info(inst);
		if (dp_info->dp_mac_reset_port(bport_self->bportid, br_item->fid, inst))
			netdev_err(bport_self->dev, "Failed to remove the old dynamic MAC table entries.\n");

		dp_dev->fid = CPU_FID;
		if (!(bport_self->dev_reg_flag & LOGIC_DEV_REGISTER))
			sif->fid = CPU_FID;
	} else {
		dp_dev->fid = br_item->fid;
		if (!(bport_self->dev_reg_flag & LOGIC_DEV_REGISTER))
			sif->fid = br_item->fid;
	}

	return DP_SUCCESS;
}

int dp_swdev_bridge_port_cfg_reset(struct br_info *br_item,
				   int inst, int bport)
{
	struct bridge_member_port *bport_list = NULL;
	int cnt = 0;

	list_for_each_entry (bport_list, &br_item->bp_list, list) {
		if (bport_list->bportid)
			cnt++;
	}

	/* Unset all other bridge ports from the current bridge port portmap*/
	if (dp_cfg_own_bridgeport(br_item, NULL, bport, 1)) {
		pr_err("%s fail in dp_cfg_own_bridge\n", __func__);
		return DP_FAILURE;
	}

	/* Unset current bridge port from all other bridge ports portmap */
	if (dp_cfg_other_bridgeport(br_item, NULL, bport, 1)) {
		pr_err("%s fail in dp_cfg_other_bridge\n", __func__);
		return DP_FAILURE;
	}

	/* Remove bridge entry if no member in port map of
	 * current bport except CPU port
	 */
	if (cnt == 0)
		return DEL_BRENTRY;

	return DP_SUCCESS;
}

static void dp_swdev_igmp_trap_enable(int inst)
{
	static bool igmp_trap_done;
	struct core_ops *gsw_ops;
	GSW_multicastSnoopCfg_t scfg;

	if (igmp_trap_done)
		return;

	gsw_ops = dp_port_prop[inst].ops[GSWIP_R];
	if (!gsw_ops || !gsw_ops->gsw_multicast_ops.Multicast_SnoopCfgSet)
		return;

	memset(&scfg, 0, sizeof(scfg));
	scfg.eIGMP_Mode = GSW_MULTICAST_SNOOP_MODE_FORWARD;
	scfg.bIGMPv3 = 1;
	scfg.eForwardPort = GSW_PORT_FORWARD_CPU;
	scfg.bCrossVLAN = 0;

	if (gsw_ops->gsw_multicast_ops.Multicast_SnoopCfgSet(gsw_ops, &scfg) ==
	    GSW_statusOk) {
		igmp_trap_done = true;
		DP_DEBUG(DP_DBG_FLAG_SWDEV,
			 "%s: enabled GSWIP IGMP/MLD CPU trap (inst=%d)\n",
			 __func__, inst);
	}
}

int dp_swdev_mdb_set(int inst, u16 fid, const u8 addr[ETH_ALEN],
		     const u16 port_map[16])
{
	struct core_ops *gsw_ops;
	GSW_MAC_tableAdd_t mac_add;

	gsw_ops = dp_port_prop[inst].ops[GSWIP_R];
	if (!gsw_ops || !gsw_ops->gsw_swmac_ops.MAC_TableEntryAdd)
		return -EOPNOTSUPP;

	memset(&mac_add, 0, sizeof(mac_add));
	mac_add.nFId = fid;
	mac_add.nPortId = 0x80000000;
	mac_add.bStaticEntry = 1;
	memcpy(mac_add.nMAC, addr, ETH_ALEN);
	memcpy(mac_add.nPortMap, port_map, sizeof(mac_add.nPortMap));

	if (gsw_ops->gsw_swmac_ops.MAC_TableEntryAdd(gsw_ops, &mac_add) !=
	    GSW_statusOk) {
		pr_err("%s: MAC_TableEntryAdd failed fid=%u mac=%pM\n",
		       __func__, fid, addr);
		return -EIO;
	}

	return 0;
}

int dp_swdev_mdb_del(int inst, u16 fid, const u8 addr[ETH_ALEN])
{
	struct core_ops *gsw_ops;
	GSW_MAC_tableRemove_t mac_rm;

	gsw_ops = dp_port_prop[inst].ops[GSWIP_R];
	if (!gsw_ops || !gsw_ops->gsw_swmac_ops.MAC_TableEntryRemove)
		return -EOPNOTSUPP;

	memset(&mac_rm, 0, sizeof(mac_rm));
	mac_rm.nFId = fid;
	memcpy(mac_rm.nMAC, addr, ETH_ALEN);

	if (gsw_ops->gsw_swmac_ops.MAC_TableEntryRemove(gsw_ops, &mac_rm) !=
	    GSW_statusOk) {
		pr_err("%s: MAC_TableEntryRemove failed fid=%u mac=%pM\n",
		       __func__, fid, addr);
		return -EIO;
	}

	return 0;
}

int dp_swdev_bridge_cfg_set(struct br_info *br_item)
{
	GSW_BRIDGE_config_t brcfg = { 0 };
	GSW_BRIDGE_alloc_t br = { 0 };
	struct core_ops *gsw_ops;
	struct inst_info *info = &dp_port_prop[br_item->inst].info;
	struct persist_bridge_port *pbp;
	bool sw_broadcast = false, sw_multicast = false,
	     sw_unknown_unicast = false;
	bool mc_snooping = br_item->persist->mc_snooping;

	sw_broadcast = br_item->persist->avm_flood_ratelimit != 0;
	sw_multicast = br_item->persist->avm_flood_ratelimit != 0;
	sw_unknown_unicast = br_item->persist->avm_flood_ratelimit != 0;

	list_for_each_entry_rcu (pbp, &br_item->persist->bp_list, list) {
		sw_broadcast |= pbp->flags & DP_PORT_MULTICAST_TO_UNICAST;
		sw_multicast |= pbp->flags & DP_PORT_MULTICAST_TO_UNICAST;

		sw_unknown_unicast |= pbp->flags & DP_PORT_SOFTWARE_FWD;

		sw_broadcast |= !(pbp->flags & DP_PORT_BCAST_FLOOD);
		sw_multicast |= !(pbp->flags & DP_PORT_MCAST_FLOOD);
		sw_unknown_unicast |= !(pbp->flags & DP_PORT_FLOOD);
	}

	if (mc_snooping)
		dp_swdev_igmp_trap_enable(br_item->inst);

	gsw_ops = dp_port_prop[br_item->inst].ops[GSWIP_R];

	brcfg.nBridgeId = br_item->fid;
	brcfg.eMask = GSW_BRIDGE_CONFIG_MASK_FORWARDING_MODE;
	brcfg.eForwardBroadcast = sw_broadcast ? GSW_BRIDGE_FORWARD_CPU : GSW_BRIDGE_FORWARD_FLOOD;
	if (mc_snooping)
		brcfg.eForwardUnknownMulticastIp = GSW_BRIDGE_FORWARD_DISCARD;
	else
		brcfg.eForwardUnknownMulticastIp = sw_multicast ? GSW_BRIDGE_FORWARD_CPU : GSW_BRIDGE_FORWARD_FLOOD;
	brcfg.eForwardUnknownMulticastNonIp = sw_multicast ? GSW_BRIDGE_FORWARD_CPU : GSW_BRIDGE_FORWARD_FLOOD;
	brcfg.eForwardUnknownUnicast = sw_unknown_unicast ? GSW_BRIDGE_FORWARD_CPU : GSW_BRIDGE_FORWARD_FLOOD;
	if (gsw_ops->gsw_brdg_ops.Bridge_ConfigSet(gsw_ops, &brcfg)) {
		pr_err("%s: Fail to set bridge id(%d)\n", __func__,
		       brcfg.nBridgeId);
		br.nBridgeId = br_item->fid;
		gsw_ops->gsw_brdg_ops.Bridge_Free(gsw_ops, &br);
		return DP_FAILURE;
	}

	assign_bit(br_item->fid, info->swdev_sw_broadcast_flag, sw_broadcast);
	assign_bit(br_item->fid, info->swdev_sw_multicast_flag, sw_multicast);
	assign_bit(br_item->fid, info->swdev_sw_unknown_unicast_flag, sw_unknown_unicast);

	DP_DEBUG(DP_DBG_FLAG_SWDEV, "FID(%d) cfg success for inst %d\n",
		 br_item->fid, br_item->inst);

	return DP_SUCCESS;
}

#ifndef DP_SWITCHDEV_NO_HACKING
int dp_swdev_port_learning_limit_set(int inst, int bport, int learning_limit)
{
	GSW_BRIDGE_portConfig_t *bpcfg;
	struct core_ops *gsw_ops;
	struct brdgport_ops *gsw_bp;

	gsw_ops = dp_port_prop[inst].ops[GSWIP_R];
	gsw_bp = &gsw_ops->gsw_brdgport_ops;
	bpcfg = kzalloc(sizeof(*bpcfg), GFP_ATOMIC);
	if (!bpcfg)
		return DP_FAILURE;
	bpcfg->nBridgePortId = bport;
	bpcfg->eMask |= GSW_BRIDGE_PORT_CONFIG_MASK_MAC_LEARNING_LIMIT;
	if (gsw_bp->BridgePort_ConfigGet(gsw_ops, bpcfg)) {
		kfree(bpcfg);
		pr_err("%s: bridge port config get failed\r\n", __func__);
		return DP_FAILURE;
	}

	bpcfg->eMask |= GSW_BRIDGE_PORT_CONFIG_MASK_MAC_LEARNING_LIMIT;
	if (learning_limit == BRPORT_LEARNING_LIMIT_UNLIMITED) {
		bpcfg->bMacLearningLimitEnable = 0;
		/* Learning limit is not enabled thus the value of
		 * nMacLearningLimit makes no difference; the switch
		 * will set it to 0xff no matter what we set (here we set
		 * 0xfe for example)
		 */
		bpcfg->nMacLearningLimit = 0xfe;
	} else {
		/* The check below is rendundant. Values which are not allowed
		 * are rejected already on higher level
		 */
		if (learning_limit > GSWIP_LEARN_LIMIT_PORT_MAX)
			learning_limit = GSWIP_LEARN_LIMIT_PORT_MAX;
		bpcfg->nMacLearningLimit = learning_limit;
		bpcfg->bMacLearningLimitEnable = 1;
	}

	if (gsw_bp->BridgePort_ConfigSet(gsw_ops, bpcfg)) {
		kfree(bpcfg);
		pr_err("%s: config bridge port failed\r\n", __func__);
		return DP_FAILURE;
	}
	kfree(bpcfg);
	return DP_SUCCESS;
}

int dp_swdev_bridge_mcast_flood(int inst, int br_id,
				enum br_mcast_flood_mode mcast_flood)
{
	GSW_BRIDGE_config_t *br_cfg;
	struct core_ops *gsw_ops;
	struct brdgport_ops *gsw_bp;
	GSW_return_t ret;

	gsw_ops = dp_port_prop[inst].ops[GSWIP_R];
	gsw_bp = &gsw_ops->gsw_brdgport_ops;
	br_cfg = kzalloc(sizeof(*br_cfg), GFP_ATOMIC);
	if (!br_cfg)
		return DP_FAILURE;

	br_cfg->nBridgeId = br_id;
	br_cfg->eMask = GSW_BRIDGE_CONFIG_MASK_FORWARDING_MODE;

	ret = gsw_ops->gsw_brdg_ops.Bridge_ConfigGet(gsw_ops, br_cfg);
	if (ret != GSW_statusOk) {
		pr_err("%s: Bridge_ConfigGet returned %d\n", __func__, ret);
		kfree(br_cfg);
		return -EIO;
	}

	/* set bridge parameters */
	br_cfg->nBridgeId = br_id;
	switch (mcast_flood) {
	case BR_MCAST_FLOOD_ALL:
		br_cfg->eForwardUnknownMulticastNonIp = GSW_BRIDGE_FORWARD_FLOOD;
		br_cfg->eForwardUnknownMulticastIp = GSW_BRIDGE_FORWARD_FLOOD;
		break;
	case BR_MCAST_FLOOD_DISCARD:
		br_cfg->eForwardUnknownMulticastNonIp = GSW_BRIDGE_FORWARD_DISCARD;
		br_cfg->eForwardUnknownMulticastIp = GSW_BRIDGE_FORWARD_DISCARD;
		break;
	case BR_MCAST_FLOOD_CPU:
		br_cfg->eForwardUnknownMulticastNonIp = GSW_BRIDGE_FORWARD_CPU;
		br_cfg->eForwardUnknownMulticastIp = GSW_BRIDGE_FORWARD_CPU;
		break;
	default:
		pr_err("%s: unsupported mcast_flood option: %d\n", __func__,
		       mcast_flood);
		break;
	}
	br_cfg->eMask = GSW_BRIDGE_CONFIG_MASK_FORWARDING_MODE;

	ret = gsw_ops->gsw_brdg_ops.Bridge_ConfigSet(gsw_ops, br_cfg);
	if (ret != GSW_statusOk) {
		pr_err("%s: Bridge_ConfigSet returned %d\n", __func__, ret);
		kfree(br_cfg);
		return -EIO;
	}
	kfree(br_cfg);
	return DP_SUCCESS;
}
#endif /* DP_SWITCHDEV_NO_HACKING */

int dp_swdev_free_brcfg(int inst, u16 fid)
{
	GSW_BRIDGE_alloc_t br = { 0 };
	struct core_ops *gsw_ops;

	gsw_ops = dp_port_prop[inst].ops[GSWIP_R];
	br.nBridgeId = fid;
	if (gsw_ops->gsw_brdg_ops.Bridge_Free(gsw_ops, &br)) {
		pr_err("%s Fail to free bridge id(%d)\n", __func__, br.nBridgeId);
		return DP_FAILURE;
	}
	DP_DEBUG(DP_DBG_FLAG_SWDEV, "FID(%d) freed for inst:%d\n",
		 fid, inst);

	return DP_SUCCESS;
}

static GSW_ExtendedVlanFilterTpid_t ext_vlan_proto_to_filter_tpid(__be16 proto)
{
	switch (ntohs(proto)) {
	case ETH_P_8021Q:
		return GSW_EXTENDEDVLAN_FILTER_TPID_8021Q;
	case ETH_P_8021AD:
		return GSW_EXTENDEDVLAN_FILTER_TPID_VTETYPE;
	default:
		return GSW_EXTENDEDVLAN_FILTER_TPID_NO_FILTER;
	}
}

int dp_gswip_ext_vlan(int inst, int vap, int ep)
{
	struct core_ops *gsw_ops;
	struct ext_vlan_info *vlan;
	struct vlan_prop vlan_prop = { 0 };
	struct pmac_port_info *port;
	struct logic_dev *tmp = NULL;
	int flag = 0, ret, i = 0;
	int n1 = 0, n2 = 0;
	int v1 = 0, v2 = 0;
	struct dp_subif_info *sif;

	gsw_ops = dp_port_prop[inst].ops[GSWIP_R];
	port = get_dp_port_info(inst, ep);
	sif = get_dp_port_subif(port, vap);

	list_for_each_entry (tmp, &sif->logic_dev, list) {
		DP_DEBUG(DP_DBG_FLAG_SWDEV, "tmp dev name: %s\n",
			 tmp->dev ? tmp->dev->name : "NULL");
		if (!tmp->dev) {
			pr_err("%s tmp->dev is NULL\n", __func__);
			return DP_SUCCESS;
		}
		if (dp_swdev_chk_bport_in_br(tmp->dev, tmp->bp, inst))
			continue;
		get_vlan_via_dev(tmp->dev, &vlan_prop);
		if (vlan_prop.num == 2)
			n2++;
		else if (vlan_prop.num == 1)
			n1++;
	}

	vlan = kzalloc(sizeof(*vlan), GFP_ATOMIC);
	if (!vlan)
		return 0;
	if (n2) {
		vlan->vlan2_list = kcalloc(n2, sizeof(*vlan->vlan2_list),
					   GFP_ATOMIC);
		if (!vlan->vlan2_list)
			goto exit;
	}
	if (n1) {
		vlan->vlan1_list = kcalloc(n1, sizeof(*vlan->vlan1_list),
					   GFP_ATOMIC);
		if (!vlan->vlan1_list)
			goto exit;
	}

	list_for_each_entry (tmp, &sif->logic_dev, list) {
		if (!tmp->dev) {
			pr_err("%s tmp->dev is NULL\n", __func__);
			goto exit;
		}
		ret = dp_swdev_chk_bport_in_br(tmp->dev, tmp->bp, inst);
		if (ret)
			continue;
		get_vlan_via_dev(tmp->dev, &vlan_prop);
		if (vlan_prop.num == 2 && v2 < n2) {
			DP_DEBUG(DP_DBG_FLAG_SWDEV,
				 "VLAN In-proto=%x vid=%d out-proto=%x vid=%d\n",
				 vlan_prop.in_proto,
				 vlan_prop.in_vid,
				 vlan_prop.out_proto,
				 vlan_prop.out_vid);
			vlan->vlan2_list[v2].outer_vlan.vid = vlan_prop.out_vid;
			vlan->vlan2_list[v2].outer_vlan.pcp = vlan_prop.out_pcp;
			vlan->vlan2_list[v2].outer_vlan.tpid =
				ext_vlan_proto_to_filter_tpid(vlan_prop.out_proto);
			vlan->vlan2_list[v2].ether_type = 0;
			vlan->vlan2_list[v2].inner_vlan.vid = vlan_prop.in_vid;
			vlan->vlan2_list[v2].inner_vlan.pcp = vlan_prop.in_pcp;
			vlan->vlan2_list[v2].inner_vlan.tpid =
				ext_vlan_proto_to_filter_tpid(vlan_prop.in_proto);
			vlan->vlan2_list[v2].bp = tmp->bp;
			v2 += 1;
		} else if (vlan_prop.num == 1 && v1 < n1) {
			DP_DEBUG(DP_DBG_FLAG_SWDEV,
				 "outer VLAN proto=%x, vid=%d, pcp=%u\n",
				 vlan_prop.out_proto,
				 vlan_prop.out_vid,
				 vlan_prop.out_pcp);
			vlan->vlan1_list[v1].outer_vlan.vid = vlan_prop.out_vid;
			vlan->vlan1_list[v1].outer_vlan.pcp = vlan_prop.out_pcp;
			vlan->vlan1_list[v1].outer_vlan.tpid =
				ext_vlan_proto_to_filter_tpid(vlan_prop.out_proto);
			vlan->vlan1_list[v1].bp = tmp->bp;
			v1 += 1;
		}
		i += 1;
	}
	DP_DEBUG(DP_DBG_FLAG_SWDEV, "vlan1=%d vlan2=%d total vlan int=%d\n",
		 v1, v2, i);
	vlan->n_vlan1 = v1;
	vlan->n_vlan2 = v2;
	vlan->bp = sif->bp;
	vlan->logic_port = port->port_id;
	/* subif value */
	vlan->subif_grp = GET_VAP(sif->subif, port->vap_offset, port->vap_mask);
	if (sif->swdev_priv)
		vlan->priv = sif->swdev_priv;
	else
		vlan->priv = NULL;
	ret = set_gswip_ext_vlan(gsw_ops, vlan, flag);
	if (ret == 0)
		sif->swdev_priv = vlan->priv;
	else
		pr_err("%s set gswip ext vlan return error\n", __func__);

exit:
	kfree(vlan->vlan2_list);
	kfree(vlan->vlan1_list);
	kfree(vlan);

	/* return -EIO from GSWIP but later cannot fail swdev */
	return DP_SUCCESS;
}
#endif
