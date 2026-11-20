// SPDX-License-Identifier: GPL-2.0
/*
 * MaxLinear/Intel PRX300 PON Ethernet Data Plane driver (pon0 / tcont / gem)
 *
 * Reconstructed for Linux 6.18 from PRX126 XG_v0.0.9 mod_pon_eth.ko.
 * Registers the PON WAN port (DPM port 2 / CQM PON dequeue port 26) with
 * GWDPA-DPM, exposes master netdev pon0, and provides RTNL link types "tcont"
 * and "gem" for hardware-accelerated 10G PON <-> SFP+ bridging.
 */

#include <linux/etherdevice.h>
#include <linux/list.h>
#include <linux/module.h>
#include <linux/netdevice.h>
#include <linux/of.h>
#include <linux/of_platform.h>
#include <linux/platform_device.h>
#include <linux/pon_mbox.h>
#include <linux/rtnetlink.h>
#include <linux/skbuff.h>
#include <net/datapath_api.h>
#include <net/rtnetlink.h>

#define DRV_NAME		"pon_eth"
#define PON_MAX_GEM_IDX		256

extern bool cqm_is_ready(void);
extern int32_t (*dp_alloc_port_ext_fn)(int, struct module *, struct net_device *,
				       u32, s32, dp_pmac_cfg_t *,
				       struct dp_port_data *, u32);

struct pon_eth_gem {
	struct net_device *ndev;
	struct pon_eth_priv *master;
	struct list_head list;
	u16 gem_id;
	u8 gem_idx;
	bool subif_registered;
	dp_subif_t subif;
};

struct pon_eth_tcont {
	struct net_device *ndev;
	struct pon_eth_priv *master;
	struct list_head list;
	u16 alloc_id;
};

struct pon_eth_priv {
	struct device *dev;
	struct net_device *ndev;
	u32 dev_port;
	int dp_port_id;
	bool with_rx_fcs;
	bool with_tx_fcs;
	struct list_head gem_list;
	struct list_head tcont_list;
	struct pon_eth_gem *gem_by_idx[PON_MAX_GEM_IDX];
};

static struct pon_eth_priv *g_pon_eth;
static struct module g_pon_eth_module;

static struct module *pon_eth_owner(void)
{
	if (THIS_MODULE)
		return THIS_MODULE;
	if (!g_pon_eth_module.name[0])
		strscpy(g_pon_eth_module.name, DRV_NAME,
			sizeof(g_pon_eth_module.name));
	return &g_pon_eth_module;
}

static int32_t pon_eth_dp_rx(struct net_device *rxif, struct net_device *txif,
			     struct sk_buff *skb, int32_t len)
{
	struct net_device *ndev = rxif;

	if (!ndev && g_pon_eth)
		ndev = g_pon_eth->ndev;
	if (!ndev) {
		dev_kfree_skb_any(skb);
		return 0;
	}

	skb->dev = ndev;
	skb->protocol = eth_type_trans(skb, ndev);
	ndev->stats.rx_packets++;
	ndev->stats.rx_bytes += skb->len;
	netif_rx(skb);
	return 0;
}

static int pon_eth_open(struct net_device *ndev)
{
	netif_start_queue(ndev);
	return 0;
}

static int pon_eth_stop(struct net_device *ndev)
{
	netif_stop_queue(ndev);
	return 0;
}

static netdev_tx_t pon_eth_start_xmit(struct sk_buff *skb,
				      struct net_device *ndev)
{
	dev_kfree_skb_any(skb);
	ndev->stats.tx_dropped++;
	return NETDEV_TX_OK;
}

static const struct net_device_ops pon_eth_master_ops = {
	.ndo_open	= pon_eth_open,
	.ndo_stop	= pon_eth_stop,
	.ndo_start_xmit	= pon_eth_start_xmit,
};

/* ---- GEM netdevice (RTNL link type "gem") ---- */

static netdev_tx_t pon_gem_start_xmit(struct sk_buff *skb,
				      struct net_device *ndev)
{
	struct pon_eth_gem *gem = netdev_priv(ndev);
	unsigned int len = skb->len;
	int ret;

	if (!gem->subif_registered) {
		dev_kfree_skb_any(skb);
		ndev->stats.tx_dropped++;
		return NETDEV_TX_OK;
	}

	ret = dp_xmit(ndev, &gem->subif, skb, len, 0);
	if (ret == DP_SUCCESS) {
		ndev->stats.tx_packets++;
		ndev->stats.tx_bytes += len;
	} else {
		ndev->stats.tx_dropped++;
	}
	return NETDEV_TX_OK;
}

static const struct net_device_ops pon_gem_ops = {
	.ndo_open	= pon_eth_open,
	.ndo_stop	= pon_eth_stop,
	.ndo_start_xmit	= pon_gem_start_xmit,
};

enum {
	IFLA_PON_GEM_UNSPEC,
	IFLA_PON_GEM_IDX,
	IFLA_PON_GEM_ID,
	__IFLA_PON_GEM_MAX,
};
#define IFLA_PON_GEM_MAX (__IFLA_PON_GEM_MAX - 1)

static const struct nla_policy pon_gem_policy[IFLA_PON_GEM_MAX + 1] = {
	[IFLA_PON_GEM_IDX] = { .type = NLA_U8 },
	[IFLA_PON_GEM_ID]  = { .type = NLA_U16 },
};

static void pon_gem_setup(struct net_device *ndev)
{
	ether_setup(ndev);
	ndev->netdev_ops = &pon_gem_ops;
	eth_hw_addr_random(ndev);
}

static int pon_gem_newlink(struct net_device *ndev,
			   struct rtnl_newlink_params *params,
			   struct netlink_ext_ack *extack)
{
	struct pon_eth_gem *gem = netdev_priv(ndev);
	struct pon_eth_priv *master = g_pon_eth;
	struct nlattr **data = params->data;
	struct dp_subif_data sdata = { 0 };
	int ret;

	if (!master || master->dp_port_id < 0)
		return -ENODEV;

	gem->ndev = ndev;
	gem->master = master;
	gem->gem_idx = (data && data[IFLA_PON_GEM_IDX]) ?
		       nla_get_u8(data[IFLA_PON_GEM_IDX]) : 0;
	gem->gem_id = (data && data[IFLA_PON_GEM_ID]) ?
		      nla_get_u16(data[IFLA_PON_GEM_ID]) : gem->gem_idx;

	if (master->gem_by_idx[gem->gem_idx])
		return -EEXIST;

	ret = register_netdevice(ndev);
	if (ret)
		return ret;

	gem->subif.port_id = master->dp_port_id;
	gem->subif.subif = gem->gem_idx;
	sdata.ctp_dev = ndev;
	ret = dp_register_subif_ext(0, pon_eth_owner(), ndev, ndev->name,
				    &gem->subif, &sdata, 0);
	if (ret != DP_SUCCESS) {
		netdev_err(ndev, "dp_register_subif_ext failed: %d\n", ret);
		unregister_netdevice(ndev);
		return -EIO;
	}

	gem->subif_registered = true;
	master->gem_by_idx[gem->gem_idx] = gem;
	list_add_tail(&gem->list, &master->gem_list);
	return 0;
}

static void pon_gem_dellink(struct net_device *ndev, struct list_head *head)
{
	struct pon_eth_gem *gem = netdev_priv(ndev);
	struct pon_eth_priv *master = gem->master;

	if (gem->subif_registered) {
		dp_register_subif_ext(0, pon_eth_owner(), ndev, ndev->name,
				      &gem->subif, NULL, DP_F_DEREGISTER);
		gem->subif_registered = false;
	}
	if (master && master->gem_by_idx[gem->gem_idx] == gem) {
		master->gem_by_idx[gem->gem_idx] = NULL;
		list_del(&gem->list);
	}
	unregister_netdevice_queue(ndev, head);
}

static struct rtnl_link_ops pon_gem_link_ops = {
	.kind		= "gem",
	.priv_size	= sizeof(struct pon_eth_gem),
	.setup		= pon_gem_setup,
	.newlink	= pon_gem_newlink,
	.dellink	= pon_gem_dellink,
	.policy		= pon_gem_policy,
	.maxtype	= IFLA_PON_GEM_MAX,
};

/* ---- TCONT netdevice (RTNL link type "tcont") ---- */

static const struct net_device_ops pon_tcont_ops = {
	.ndo_open	= pon_eth_open,
	.ndo_stop	= pon_eth_stop,
	.ndo_start_xmit	= pon_eth_start_xmit,
};

static void pon_tcont_setup(struct net_device *ndev)
{
	ether_setup(ndev);
	ndev->netdev_ops = &pon_tcont_ops;
	eth_hw_addr_random(ndev);
}

static int pon_tcont_newlink(struct net_device *ndev,
			     struct rtnl_newlink_params *params,
			     struct netlink_ext_ack *extack)
{
	struct pon_eth_tcont *tc = netdev_priv(ndev);

	if (!g_pon_eth)
		return -ENODEV;

	tc->ndev = ndev;
	tc->master = g_pon_eth;
	list_add_tail(&tc->list, &g_pon_eth->tcont_list);
	return register_netdevice(ndev);
}

static void pon_tcont_dellink(struct net_device *ndev, struct list_head *head)
{
	struct pon_eth_tcont *tc = netdev_priv(ndev);

	list_del(&tc->list);
	unregister_netdevice_queue(ndev, head);
}

static struct rtnl_link_ops pon_tcont_link_ops = {
	.kind		= "tcont",
	.priv_size	= sizeof(struct pon_eth_tcont),
	.setup		= pon_tcont_setup,
	.newlink	= pon_tcont_newlink,
	.dellink	= pon_tcont_dellink,
};

static void pon_eth_ploam_cb(u32 state)
{
	if (!g_pon_eth || !g_pon_eth->ndev)
		return;
	if (state == 5)
		netif_carrier_on(g_pon_eth->ndev);
	else
		netif_carrier_off(g_pon_eth->ndev);
}

static int pon_eth_register_dp_port(struct pon_eth_priv *priv)
{
	struct dp_port_data port_data = { 0 };
	struct dp_dev_data dev_data = { 0 };
	dp_cb_t cb = { 0 };
	int port_id, ret;

	port_data.flag_ops = DP_F_DATA_RESV_Q | DP_F_DATA_RESV_SCH;
	if (!priv->with_tx_fcs)
		port_data.flag_ops |= DP_F_DATA_FCS_DISABLE;
	port_data.num_resv_q = 64;
	port_data.num_resv_sched = 64;

	port_id = dp_alloc_port_ext(0, pon_eth_owner(), NULL, priv->dev_port,
				    priv->dev_port, NULL, &port_data,
				    DP_F_GPON);
	if (port_id < 0) {
		dev_err(priv->dev, "dp_alloc_port_ext(DP_F_GPON) failed: %d\n",
			port_id);
		return -ENODEV;
	}

	cb.rx_fn = pon_eth_dp_rx;
	ret = dp_register_dev_ext(0, pon_eth_owner(), port_id, &cb, &dev_data, 0);
	if (ret != DP_SUCCESS) {
		dev_err(priv->dev, "dp_register_dev_ext(port %d) failed: %d\n",
			port_id, ret);
		dp_alloc_port_ext(0, pon_eth_owner(), NULL, priv->dev_port,
				  port_id, NULL, NULL, DP_F_DEREGISTER);
		return -ENODEV;
	}

	priv->dp_port_id = port_id;
	dev_info(priv->dev, "Registered PON WAN DPM port %d (dev_port=%u, rx_fcs=%u)\n",
		 port_id, priv->dev_port, priv->with_rx_fcs);
	return 0;
}

static int pon_eth_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct net_device *ndev;
	struct pon_eth_priv *priv;
	u8 dp_flags;
	int ret;

	if (!cqm_is_ready() || !dp_alloc_port_ext_fn)
		return -EPROBE_DEFER;

	ndev = alloc_netdev_mqs(sizeof(*priv), "pon%d", NET_NAME_UNKNOWN,
				ether_setup, 8, 8);
	if (!ndev)
		return -ENOMEM;

	SET_NETDEV_DEV(ndev, dev);
	ndev->netdev_ops = &pon_eth_master_ops;
	eth_hw_addr_random(ndev);

	priv = netdev_priv(ndev);
	priv->dev = dev;
	priv->ndev = ndev;
	priv->dp_port_id = -1;
	INIT_LIST_HEAD(&priv->gem_list);
	INIT_LIST_HEAD(&priv->tcont_list);

	of_property_read_u32(dev->of_node, "reg", &priv->dev_port);
	priv->with_rx_fcs = of_property_read_bool(dev->of_node, "intel,with-rx-fcs");
	priv->with_tx_fcs = of_property_read_bool(dev->of_node, "intel,with-tx-fcs");
	dp_flags = priv->with_rx_fcs ? 1 : 0;
	pon_mbox_save_pon_dp_flags(&dp_flags);

	platform_set_drvdata(pdev, priv);

	ret = pon_eth_register_dp_port(priv);
	if (ret) {
		free_netdev(ndev);
		return ret;
	}

	ret = register_netdev(ndev);
	if (ret) {
		dp_register_dev_ext(0, pon_eth_owner(), priv->dp_port_id, NULL, NULL,
				    DP_F_DEREGISTER);
		dp_alloc_port_ext(0, pon_eth_owner(), NULL, priv->dev_port,
				  priv->dp_port_id, NULL, NULL, DP_F_DEREGISTER);
		free_netdev(ndev);
		return ret;
	}

	netif_carrier_off(ndev);
	g_pon_eth = priv;
	pon_mbox_ploam_state_callback_func_register(pon_eth_ploam_cb);
	dev_info(dev, "PRX300 PON Ethernet master %s ready (DPM port %d)\n",
		 ndev->name, priv->dp_port_id);
	return 0;
}

static void pon_eth_remove(struct platform_device *pdev)
{
	struct pon_eth_priv *priv = platform_get_drvdata(pdev);

	pon_mbox_ploam_state_callback_func_register(NULL);
	g_pon_eth = NULL;
	unregister_netdev(priv->ndev);
	if (priv->dp_port_id >= 0) {
		dp_register_dev_ext(0, pon_eth_owner(), priv->dp_port_id, NULL, NULL,
				    DP_F_DEREGISTER);
		dp_alloc_port_ext(0, pon_eth_owner(), NULL, priv->dev_port,
				  priv->dp_port_id, NULL, NULL, DP_F_DEREGISTER);
	}
	free_netdev(priv->ndev);
}

static const struct of_device_id pon_eth_of_match[] = {
	{ .compatible = "intel,prx300-pon" },
	{ }
};
MODULE_DEVICE_TABLE(of, pon_eth_of_match);

static struct platform_driver pon_eth_driver = {
	.probe	= pon_eth_probe,
	.remove	= pon_eth_remove,
	.driver	= {
		.name		= DRV_NAME,
		.of_match_table	= pon_eth_of_match,
	},
};

static int __init pon_eth_init(void)
{
	int ret;

	ret = rtnl_link_register(&pon_gem_link_ops);
	if (ret)
		return ret;
	ret = rtnl_link_register(&pon_tcont_link_ops);
	if (ret) {
		rtnl_link_unregister(&pon_gem_link_ops);
		return ret;
	}
	ret = platform_driver_register(&pon_eth_driver);
	if (ret) {
		rtnl_link_unregister(&pon_tcont_link_ops);
		rtnl_link_unregister(&pon_gem_link_ops);
	}
	return ret;
}

static void __exit pon_eth_exit(void)
{
	platform_driver_unregister(&pon_eth_driver);
	rtnl_link_unregister(&pon_tcont_link_ops);
	rtnl_link_unregister(&pon_gem_link_ops);
}

late_initcall(pon_eth_init);
module_exit(pon_eth_exit);

MODULE_DESCRIPTION("MaxLinear PRX300 PON Ethernet Data Plane Driver");
MODULE_LICENSE("GPL");
