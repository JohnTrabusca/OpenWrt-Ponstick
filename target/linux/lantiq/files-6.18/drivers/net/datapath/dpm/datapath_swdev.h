// SPDX-License-Identifier: GPL-2.0
/*****************************************************************************
 * Copyright (c) 2020 - 2021, MaxLinear, Inc.
 * Copyright 2016 - 2020 Intel Corporation
 *
 * For licensing information, see the file 'LICENSE' in the root folder of
 * this software module.

*******************************************************************************/

#ifndef DATAPATH_SWDEV_H
#define DATAPATH_SWDEV_H

#include <linux/if.h>
#include <linux/etherdevice.h>
#include <net/switchdev.h>
#include <net/switch_api/lantiq_gsw_api.h> /*Switch related structures */
#include <net/switch_api/lantiq_gsw.h>

#define BRIDGE_ID_ENTRY_HASH_LENGTH 6
#define BR_ID_ENTRY_HASH_TABLE_SIZE BIT(BRIDGE_ID_ENTRY_HASH_LENGTH)

#define ADD_BRENTRY BIT(0)
#define DEL_BRENTRY BIT(1)
#define BRIDGE_NO_ACTION BIT(2)
#define LOGIC_DEV_REGISTER BIT(3)
#define CPU_PORT_DISABLE BIT(4)

/* This flag DP_SWDEV_DUMMY_DEL_IF is used to simulate switchdev call
 * (SWITCHDEV_ATTR_ID_PORT_STP_STATE with dp_swdev_port_attr_set)
 * from dp_deregister_subif or netowrk notifier in case this dev still in
 * bridge during de_register
 */
#define DP_SWDEV_DUMMY_DEL_IF 1
#define DP_DEF_MAX_VLAN_LIMIT 8

struct bridge_id_entry_item {
	struct net_device *dev;
	u16 fid;
	u32 flags;
	u32 bportid; /*Bridge port*/
	u32 dp_port; /*DP port*/
	u32 inst;
	u32 priv_flag; /* to store bp dev priv flags (like IFF_NO_QUEUE) */
};

struct persist_bridge {
	struct list_head list;
	struct net_device *dev;
	struct list_head bp_list;

	/* The following values should be initialized with the desired
	 * default state when calling dp_swdev_bridge_port_add_rcu() or
	 * dp_swdev_bridge_add_rcu().
	 */
	int avm_flood_ratelimit;
	bool mc_snooping;
};

#define DP_PORT_ISOLATED		BIT(0)
#define DP_PORT_HAIRPIN			BIT(1)
#define DP_PORT_MULTICAST_TO_UNICAST	BIT(2)
#define DP_PORT_LEARNING		BIT(3)
#define DP_PORT_MCAST_DEST_LOOKUP	BIT(4)
#define DP_PORT_MCAST_SRC_LOOKUP	BIT(5)
#define DP_PORT_SOFTWARE_FWD		BIT(6)
#define DP_PORT_FLOOD			BIT(7)
#define DP_PORT_MCAST_FLOOD		BIT(8)
#define DP_PORT_BCAST_FLOOD		BIT(9)

struct persist_bridge_port {
	struct list_head list;
	struct net_device *dev;
	struct net_device *base_dev;
	bool is_logic_dev;
	bool offloaded;

	/* The following values should be initialized with the desired
	 * default state when calling dp_swdev_bridge_port_add_rcu().
	 */
	u32 flags;
};

struct dp_mdb_entry {
	struct list_head list;
	u8 addr[ETH_ALEN];
	u16 port_map[16];
};

struct br_info {
	struct hlist_node br_hlist;
	struct net_device *dev; /* bridge dev */
	struct persist_bridge *persist; /* persistent bridge state */
	u16 fid;
	u32 flag;
	u32 inst;
	u32 dp_port;
	struct list_head bp_list;
	struct list_head mdb_list;
	bool br_vlan_en; /* VLAN Enabled for this bridge */
	u32 max_vlan_limit; /* Max Vlan allowed for this bridge */
	u32 max_brid_limit; /* Max Brid allowed for this bridge */
	u32 num_vlan; /* Num of vlans supported in br */
	u32 num_fid; /* Num of vlan aware fid in br */
	struct list_head br_vlan_list; /* List pointing to the vlan entry */
	struct rcu_head rcu_head;
};

struct bridge_member_port {
	struct list_head list;
	u32 bportid; /* bridge port */
	struct net_device *dev; /* bridge port dev for debug */
	struct persist_bridge_port *persist; /* persistent bridge port state */
	u32 dev_reg_flag;
	u16 bport[8];
	u32 dev_priv_flag; /* to store bp dev priv flags (like IFF_NO_QUEUE) */
	u32 dp_port;
	bool isolate;
	bool hairpin;
	struct list_head bport_vlan_list; /* List pointing to the vlan entry */
};

struct vlist_entry {
	struct list_head list;
	struct vlan_entry *vlan_entry; /* Pointer to the VLAN Aware Entry */
};

struct vlan_entry {
	u16 fid; /* New FiD used for this bridge port */
	u16 vlan_id; /* Vlan ID supported in this bridge port */
	u32 ref_cnt; /* Reference count for this VLAN */
	struct list_head pce_list; /* List pointing to PCE */
};

struct pce_entry {
	struct list_head list;
	struct dp_pce_blk_info *blk_info;
	u16 idx; /* pce index */
	bool disable; /* PCE rule index enabled or disabled */
};

struct fdb_tbl {
	struct list_head fdb_list;
	struct net_device *port_dev;
	u8 addr[ETH_ALEN];
	__be16 vid;
};

struct bridge_member_port *get_bp_from_list(struct br_info *br_item,
					    int bport);
extern struct list_head fdb_tbl_list;
int dp_swdev_bridge_id_entry_init(void);
int dp_swdev_bridge_id_entry_de_init(void);
struct br_info *dp_swdev_bridge_entry_lookup_rcu(struct net_device *dev);
int dp_swdev_chk_bport_in_br(struct net_device *bp_dev, int bport,
			     int inst);
int dp_swdev_get_dp_port_from_bp(struct br_info *br_item, int bport,
				 u32 *priv_flag);
int dp_register_bport_vlan(struct br_info *br_info,
			   struct net_device *dev, int bport, int flags);
int dp_register_br_vlan(struct br_info *br_info, int flags);
struct pce_entry *get_pce_entry_from_ventry(struct vlan_entry *ventry,
					    int portid, int subifid);
struct persist_bridge *dp_persist_bridge_lookup_rcu(struct net_device *br_dev);
struct persist_bridge_port *
dp_persist_bridge_port_lookup_rcu(struct net_device *br_dev,
				  struct net_device *dev);
struct persist_bridge_port *
dp_persist_bridge_port_add_rcu(struct net_device *br_dev,
			       const struct persist_bridge *br_init,
			       struct net_device *dev,
			       const struct persist_bridge_port *port_init);
int dp_persist_bridge_port_del_rcu(struct net_device *br_dev,
				   struct net_device *dev);
bool dp_swdev_port_dev_check(const struct net_device *dev);
int dp_ndo_get_port_parent_id(struct net_device *dev,
			      struct netdev_phys_item_id *ppid);
void dp_switchdev_exit(void);

#endif /*DATAPATH_SWDEV_H*/
