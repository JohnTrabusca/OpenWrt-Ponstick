#ifndef _PON_QOS_TC_H_
#define _PON_QOS_TC_H_
#include <linux/netdevice.h>
extern int (*pon_qos_setup_tc_fn)(struct net_device *dev, enum tc_setup_type type, void *type_data, int port_id, int deq_idx);
#endif
