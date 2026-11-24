#include <linux/module.h>
#include <linux/slab.h>
#include <linux/spinlock.h>
#include <linux/string.h>
#include <linux/uaccess.h>
#include <linux/proc_fs.h>
#include <asm/io.h>
#include <net/ppa/ppa_api.h>
#include <net/ppa/ppa_hal_api.h>
#include <net/ppa/ltq_mpe_hal.h>

struct proc_dir_entry *g_ppa_proc_dir;
int g_ppa_proc_dir_flag;

int (*mpe_hal_feature_start_fn)(enum MPE_Feature_Type mpeFeature,
				uint32_t port_id,
				uint32_t *featureCfgBase,
				uint32_t flags);
EXPORT_SYMBOL(mpe_hal_feature_start_fn);

int32_t (*mpe_hal_set_checksum_queue_map_hook_fn)(uint32_t pmac_port,
						  uint32_t flags);
EXPORT_SYMBOL(mpe_hal_set_checksum_queue_map_hook_fn);

void mpe_gic_clear_edge(unsigned int hwirq)
{
	/* PRX300 GIC_SH_WEDGE (0x12320280 / uncached 0xb2320280), bit 31 = 0 clears edge */
	__raw_writel(hwirq & 0x7fffffffU, (void __iomem *)0xb2320280UL);
	wmb();
}

int32_t ppa_lock_init(PPA_LOCK *p_lock)
{
	spin_lock_init(&p_lock->lock);
	return PPA_SUCCESS;
}

void ppa_lock_get(PPA_LOCK *p_lock)
{
	spin_lock_bh(&p_lock->lock);
}

void ppa_lock_release(PPA_LOCK *p_lock)
{
	spin_unlock_bh(&p_lock->lock);
}

void ppa_memcpy(void *dst, const void *src, uint32_t count)
{
	memcpy(dst, src, count);
}

void ppa_memset(void *dst, uint32_t pad, uint32_t n)
{
	memset(dst, pad, n);
}

uint8_t *ppa_strncpy(uint8_t *dest, const uint8_t *src, PPA_SIZE_T n)
{
	return (uint8_t *)strncpy((char *)dest, (const char *)src, n);
}

int32_t ppa_free(void *buff)
{
	kfree(buff);
	return PPA_SUCCESS;
}

uint32_t ppa_copy_from_user(void *to, const void __user *from, uint32_t n)
{
	return (uint32_t)copy_from_user(to, from, n);
}

uint32_t ppa_drv_generic_hal_register(uint32_t hal_id,
				      int32_t (*generic_hook)(PPA_GENERIC_HOOK_CMD cmd, void *buffer, uint32_t flag))
{
	return PPA_SUCCESS;
}

void ppa_drv_generic_hal_deregister(uint32_t hal_id)
{
}

uint32_t ppa_drv_register_cap(PPA_API_CAPS cap, uint8_t wt, PPA_HAL_ID hal_id)
{
	return PPA_SUCCESS;
}

uint32_t ppa_drv_deregister_cap(PPA_API_CAPS cap, PPA_HAL_ID hal_id)
{
	return PPA_SUCCESS;
}

int32_t ppa_form_session_tmpl(PPA_SESSMETA_INFO *p_item)
{
	return PPA_FAILURE;
}

void ppa_remove_session_tmpl(PPA_SESSMETA_INFO *p_item)
{
}

int32_t ppa_tmplbuf_register_hooks(void)
{
	return PPA_SUCCESS;
}

void ppa_tmplbuf_unregister_hooks(void)
{
}

MODULE_DESCRIPTION("MaxLinear/Intel PRX300 MPE L3 Hardware Offload HAL");
