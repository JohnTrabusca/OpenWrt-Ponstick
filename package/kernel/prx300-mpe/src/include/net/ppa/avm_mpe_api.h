#ifndef __AVM_MPE_API_H__
#define __AVM_MPE_API_H__


struct ipv4_hash_auto_key;
struct ipv6_hash_auto_key;
struct session_action;
struct net_device;
struct session_mib;

uint32_t mpe_add_session_v4(const struct ipv4_hash_auto_key *p_key,
                            struct session_action *sess_action,
                            unsigned long *entry_out);

void mpe_del_session_v4(const struct ipv4_hash_auto_key *p_key,
                        unsigned long entry);

uint32_t mpe_add_session_v6(const struct ipv6_hash_auto_key *p_key,
                            struct session_action *sess_action,
                            unsigned long *entry_out);

void mpe_del_session_v6(const struct ipv6_hash_auto_key *p_key,
                        unsigned long entry);

int32_t set_mpe_checksum_netdev(struct net_device *dev);

int32_t mpe_hal_get_session_mib(bool is_ipv6, uint32_t sess_index,
                                struct session_mib *mib);
#endif
