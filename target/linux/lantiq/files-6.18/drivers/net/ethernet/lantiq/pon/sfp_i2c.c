// SPDX-License-Identifier: GPL-2.0
/*
 * MaxLinear/Intel PRX300 SFP I2C Slave (ACA GenRISC) driver
 *
 * Reconstructed for Linux 6.18 from PRX126 XG_v0.0.9 mod_sfp_i2c.ko.
 * Loads prx_i2c_aca_fw.bin into the ACA GenRISC core, initializes the
 * emulated SFF-8472 EEPROMs (0x50 / 0x51) in ACA memory, asserts MOD_DEF0,
 * and exposes /dev/sfp_eeprom0 and /dev/sfp_eeprom1 with full ioctl ABI.
 */

#include <linux/cdev.h>
#include <linux/clk.h>
#include <linux/delay.h>
#include <linux/device.h>
#include <linux/firmware.h>
#include <linux/fs.h>
#include <linux/gpio/consumer.h>
#include <linux/i2c.h>
#include <linux/interrupt.h>
#include <linux/io.h>
#include <linux/ioctl.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/poll.h>
#include <linux/reset.h>
#include <linux/slab.h>
#include <linux/spinlock.h>
#include <linux/uaccess.h>
#include <linux/wait.h>

#define DRV_NAME		"sfp_i2c"
#define SFP_EEPROM_SIZE		256
#define SFP_NUM_EEPROMS		2
#define SFP_WFIFO_SIZE		32
#define SFP_MAX_RESETS		5
#define SFP_IOCTL_MAGIC		'S'
#define SFP_IOCTL_MAX_BUF	0x120
#define SFP_FW_MAGIC		0x41434132U /* "ACA2" */
#define SFP_FW_INIT_MAGIC	0x25062016U
#define SFP_FW_IF_MAJOR		0x04

static char *fw_name = "prx_i2c_aca_fw.bin";
module_param(fw_name, charp, 0444);
MODULE_PARM_DESC(fw_name, "ACA GenRISC SFP I2C firmware filename");

static char *eeprom0_init = "sfp_eeprom0.bin";
module_param(eeprom0_init, charp, 0444);
MODULE_PARM_DESC(eeprom0_init, "Initial 256-byte EEPROM0 (0x50) image");

struct sfp_i2c_ioctl_arg {
	s32 error_code;
	u32 length;
	void __user *data;
};

struct sfp_wfifo_entry {
	u8 offset;
	u8 page;
	u8 val;
};

struct sfp_eeprom_ctx {
	void __iomem *data;
	void __iomem *wp_mask;
	u8 i2c_addr;
	u8 mask_6e;
	u8 changed_6e;
	u8 mask_76;
	u8 changed_76;
	wait_queue_head_t waitq;
	struct sfp_wfifo_entry wfifo[SFP_WFIFO_SIZE];
	u8 wfifo_rd;
	u8 wfifo_wr;
	spinlock_t wfifo_lock;
};

struct sfp_i2c_priv {
	struct platform_device *pdev;
	struct device *dev;
	struct cdev cdev;
	int inst_idx;

	struct reset_control *resets[SFP_MAX_RESETS];
	struct clk *clk_host;
	struct clk *clk_sl;
	struct gpio_desc *moddef0_gpio;

	void __iomem *genrisc_reg;
	void __iomem *iram;
	void __iomem *spram;
	void __iomem *mac_ht_reg;
	void __iomem *host_reg;
	void __iomem *aca_mem;
	phys_addr_t aca_mem_phys;

	int irq;
	u32 wfifo_ovf_cnt;
	spinlock_t mem_lock;
	struct sfp_eeprom_ctx eeprom[SFP_NUM_EEPROMS];
};

struct aca_reg_sec {
	u32 sec_id;
	u32 count;
	const __be32 *pairs;
};

struct aca_fw_sec {
	u32 fw_id;
	u32 load_addr;
	u32 size;
	const u8 *data;
};

struct aca_fw_parsed {
	u32 hdr_size;
	u32 fw_size;
	u32 if_version;
	struct aca_reg_sec reg_host;
	struct aca_reg_sec reg_genrisc;
	struct aca_reg_sec reg_mac_ht;
	u32 num_fw_secs;
	struct aca_fw_sec fw_secs[6];
};

static struct class *sfp_i2c_class;
static dev_t sfp_i2c_devt;
static DEFINE_MUTEX(sfp_i2c_ioctl_mutex);
static u8 sfp_i2c_io_buf[SFP_IOCTL_MAX_BUF];
static bool sfp_i2c_used[2];

static inline u32 sfp_rd32(void __iomem *base, u32 off)
{
	return __raw_readl(base + off);
}

static inline void sfp_wr32(void __iomem *base, u32 off, u32 val)
{
	__raw_writel(val, base + off);
}

/*
 * ACA memory requires 32-bit aligned writes (big-endian byte order within u32).
 */
static void sfp_wr8_masked(struct sfp_i2c_priv *priv, void __iomem *base,
			   u32 off, u8 mask, u8 val)
{
	unsigned long flags;
	u32 aligned = off & ~3U;
	u32 shift = (3U - (off & 3U)) * 8U;
	u32 reg;

	spin_lock_irqsave(&priv->mem_lock, flags);
	reg = sfp_rd32(base, aligned);
	reg = (reg & ~((u32)mask << shift)) | ((u32)(val & mask) << shift);
	sfp_wr32(base, aligned, reg);
	spin_unlock_irqrestore(&priv->mem_lock, flags);
}

static u8 sfp_rd8(void __iomem *base, u32 off)
{
	u32 aligned = off & ~3U;
	u32 shift = (3U - (off & 3U)) * 8U;

	return (u8)((sfp_rd32(base, aligned) >> shift) & 0xff);
}

static void sfp_processing_enable(struct sfp_i2c_priv *priv, bool en)
{
	sfp_wr32(priv->spram, 0x10, en ? 1 : 0);
	if (priv->moddef0_gpio) {
		if (en)
			gpiod_direction_output_raw(priv->moddef0_gpio, 0);
		else
			gpiod_direction_input(priv->moddef0_gpio);
	}
}

static void sfp_update_addr(struct sfp_i2c_priv *priv)
{
	sfp_wr32(priv->spram, 0x14, priv->eeprom[0].i2c_addr);
	sfp_wr32(priv->spram, 0x20, priv->eeprom[1].i2c_addr);
}

static void sfp_bridging_enable(struct sfp_i2c_priv *priv, bool en)
{
	sfp_wr32(priv->spram, 0x2c, en ? 1 : 0);
}

static void sfp_handle_int_byte(struct sfp_i2c_priv *priv, u32 off,
				u8 *mask_p, u8 *changed_p, u8 val)
{
	u8 wmask = ~(*mask_p);

	sfp_wr8_masked(priv, priv->eeprom[1].data, off, wmask, val);
	*changed_p = 1;
}

static u32 sfp_drain_wfifo(struct sfp_i2c_priv *priv)
{
	u32 rd_idx = sfp_rd32(priv->spram, 0x104);
	u32 wr_idx = sfp_rd32(priv->spram, 0x108);
	u32 wake_mask = 0;
	u32 ovf;

	while (rd_idx != wr_idx) {
		u32 entry = sfp_rd32(priv->spram, (rd_idx + 0x43) * 4);
		u8 addr = (entry >> 25) & 0x7f;
		int idx = -1;

		if (addr == priv->eeprom[0].i2c_addr)
			idx = 0;
		else if (addr == priv->eeprom[1].i2c_addr)
			idx = 1;

		if (idx >= 0) {
			struct sfp_eeprom_ctx *ep = &priv->eeprom[idx];
			unsigned long flags;
			u8 next_wr;

			spin_lock_irqsave(&ep->wfifo_lock, flags);
			next_wr = (ep->wfifo_wr + 1) % SFP_WFIFO_SIZE;
			if (next_wr == ep->wfifo_rd) {
				spin_unlock_irqrestore(&ep->wfifo_lock, flags);
				dev_err_ratelimited(priv->dev,
						    "write_event: drv fifo overflow\n");
			} else {
				ep->wfifo[ep->wfifo_wr].page = (entry >> 16) & 0xff;
				ep->wfifo[ep->wfifo_wr].offset = (entry >> 8) & 0xff;
				ep->wfifo[ep->wfifo_wr].val = entry & 0xff;
				ep->wfifo_wr = next_wr;
				spin_unlock_irqrestore(&ep->wfifo_lock, flags);
				wake_mask |= BIT(idx);
			}
		}

		rd_idx = (rd_idx == 15) ? 0 : (rd_idx + 1);
	}

	sfp_wr32(priv->spram, 0x104, rd_idx);
	ovf = sfp_rd32(priv->spram, 0x100);
	if (ovf != priv->wfifo_ovf_cnt) {
		dev_err_ratelimited(priv->dev,
				    "write-fifo overflow incremented by %u\n",
				    ovf - priv->wfifo_ovf_cnt);
		priv->wfifo_ovf_cnt = ovf;
	}
	return wake_mask;
}

static irqreturn_t sfp_i2c_isr(int irq, void *dev_id)
{
	struct sfp_i2c_priv *priv = dev_id;
	u32 status = sfp_rd32(priv->genrisc_reg, 0xac);
	u32 wake_mask = 0;

	sfp_wr32(priv->genrisc_reg, 0xa8, status);

	if (status & BIT(0)) {
		u32 v = sfp_rd32(priv->spram, 0x5c);

		sfp_handle_int_byte(priv, 0x6e, &priv->eeprom[1].mask_6e,
				    &priv->eeprom[1].changed_6e, v & 0xff);
		wake_mask |= BIT(1);
	}
	if (status & BIT(1)) {
		u32 v = sfp_rd32(priv->spram, 0x60);

		sfp_handle_int_byte(priv, 0x76, &priv->eeprom[1].mask_76,
				    &priv->eeprom[1].changed_76, v & 0xff);
		wake_mask |= BIT(1);
	}
	if (status & BIT(12))
		wake_mask |= sfp_drain_wfifo(priv);

	if (wake_mask & BIT(0))
		wake_up_interruptible(&priv->eeprom[0].waitq);
	if (wake_mask & BIT(1))
		wake_up_interruptible(&priv->eeprom[1].waitq);

	return IRQ_HANDLED;
}

static int sfp_parse_aca_fw(struct device *dev, const u8 *buf, size_t size,
			    struct aca_fw_parsed *out)
{
	const __be32 *p;
	u32 magic, ver, hdr_size, fw_size, rem;

	if (size < 20)
		return -EINVAL;

	p = (const __be32 *)buf;
	magic = be32_to_cpu(p[0]);
	ver = be32_to_cpu(p[1]);
	hdr_size = be32_to_cpu(p[2]);
	fw_size = be32_to_cpu(p[3]);

	if (magic != SFP_FW_MAGIC || hdr_size > size || (ver >> 28) != 1) {
		dev_err(dev, "Invalid ACA2 header (magic=0x%08X ver=0x%08X hdr=%u)\n",
			magic, ver, hdr_size);
		return -EINVAL;
	}

	out->hdr_size = hdr_size;
	out->fw_size = fw_size;

	p = (const __be32 *)(buf + 20);
	rem = hdr_size - 20;

	while (rem >= 8) {
		u32 sec_id = be32_to_cpu(p[0]);
		u32 len = be32_to_cpu(p[1]);

		p += 2;
		rem -= 8;

		if (sec_id == 0x88) {
			u32 i;

			if (rem < len * 16 || len > ARRAY_SIZE(out->fw_secs))
				return -EINVAL;
			out->num_fw_secs = len;
			for (i = 0; i < len; i++) {
				u32 fw_id = be32_to_cpu(p[0]);
				u32 off = be32_to_cpu(p[1]);
				u32 sz = be32_to_cpu(p[2]);
				u32 laddr = be32_to_cpu(p[3]);

				if ((sz & 3) || hdr_size + off + sz > size)
					return -EINVAL;
				out->fw_secs[i].fw_id = fw_id;
				out->fw_secs[i].load_addr = laddr;
				out->fw_secs[i].size = sz;
				out->fw_secs[i].data = buf + hdr_size + off;
				p += 4;
			}
			rem -= len * 16;
		} else if (sec_id == 0x55) {
			if (rem < len * 8)
				return -EINVAL;
			if (len >= 1)
				out->if_version = be32_to_cpu(p[1]);
			p += len * 2;
			rem -= len * 8;
		} else if (sec_id >= 1 && sec_id <= 3) {
			struct aca_reg_sec *rs;

			if (rem < len * 8)
				return -EINVAL;
			if (sec_id == 1)
				rs = &out->reg_host;
			else if (sec_id == 2)
				rs = &out->reg_genrisc;
			else
				rs = &out->reg_mac_ht;
			rs->sec_id = sec_id;
			rs->count = len;
			rs->pairs = p;
			p += len * 2;
			rem -= len * 8;
		} else if (sec_id >= 4 && sec_id <= 0x0d) {
			if (rem < len * 8)
				return -EINVAL;
			p += len * 2;
			rem -= len * 8;
		} else {
			dev_warn(dev, "Unknown ACA FW section 0x%08X\n", sec_id);
			break;
		}
	}

	return 0;
}

static void sfp_write_reg_sec(const struct aca_reg_sec *rs, void __iomem *base)
{
	u32 i;

	for (i = 0; i < rs->count; i++) {
		u32 off = be32_to_cpu(rs->pairs[i * 2]);
		u32 val = be32_to_cpu(rs->pairs[i * 2 + 1]);

		sfp_wr32(base, off, val);
	}
}

static void sfp_post_fw_init(struct sfp_i2c_priv *priv)
{
	u32 i;

	sfp_wr32(priv->host_reg, 0x238, 0xc00);
	sfp_wr32(priv->spram, 0x18, priv->aca_mem_phys);
	sfp_wr32(priv->spram, 0x24, priv->aca_mem_phys + 0x100);
	sfp_wr32(priv->spram, 0x1c, priv->aca_mem_phys + 0x400);
	sfp_wr32(priv->spram, 0x28, priv->aca_mem_phys + 0x500);

	for (i = 0; i < SFP_EEPROM_SIZE; i++) {
		sfp_wr8_masked(priv, priv->eeprom[0].wp_mask, i, 0xff, 0x06);
		sfp_wr8_masked(priv, priv->eeprom[1].wp_mask, i, 0xff, 0x06);
		if ((i & 3) == 0) {
			sfp_wr32(priv->eeprom[0].data, i, 0);
			sfp_wr32(priv->eeprom[1].data, i, 0);
		}
	}

	sfp_update_addr(priv);

	for (i = 0x180; i < 0x280; i += 4)
		sfp_wr32(priv->spram, i, 0);

	sfp_wr32(priv->genrisc_reg, 0x9c, 0x1003);
}

static int sfp_load_fw(struct sfp_i2c_priv *priv)
{
	const struct firmware *fw;
	struct aca_fw_parsed parsed;
	u32 i, j, magic = 0, fw_ver;
	int ret;

	ret = request_firmware(&fw, fw_name, priv->dev);
	if (ret) {
		dev_err(priv->dev, "request_firmware(%s) failed: %d\n",
			fw_name, ret);
		return ret;
	}

	memset(&parsed, 0, sizeof(parsed));
	ret = sfp_parse_aca_fw(priv->dev, fw->data, fw->size, &parsed);
	if (ret)
		goto out_rel;

	if ((parsed.if_version >> 24) != SFP_FW_IF_MAJOR) {
		dev_err(priv->dev, "Unsupported FW interface version 0x%08X\n",
			parsed.if_version);
		ret = -ENOENT;
		goto out_rel;
	}

	sfp_write_reg_sec(&parsed.reg_host, priv->host_reg);
	sfp_write_reg_sec(&parsed.reg_mac_ht, priv->mac_ht_reg);
	sfp_write_reg_sec(&parsed.reg_genrisc, priv->genrisc_reg);

	for (i = 0; i < parsed.num_fw_secs; i++) {
		if (parsed.fw_secs[i].fw_id == 5 && priv->iram) {
			u32 dst = parsed.fw_secs[i].load_addr & 0xfff;
			const __be32 *src = (const __be32 *)parsed.fw_secs[i].data;

			for (j = 0; j < parsed.fw_secs[i].size; j += 4)
				sfp_wr32(priv->iram, dst + j,
					 be32_to_cpu(src[j / 4]));
		}
	}

	/* Start GenRISC core */
	sfp_wr32(priv->genrisc_reg, 0x90, 1);

	for (i = 0; i < 50; i++) {
		magic = sfp_rd32(priv->spram, 0x54);
		if (magic == SFP_FW_INIT_MAGIC)
			break;
		usleep_range(500, 1000);
	}
	if (magic != SFP_FW_INIT_MAGIC) {
		dev_err(priv->dev, "ACA FW init_done magic mismatch: 0x%08X\n",
			magic);
		ret = -ENOENT;
		goto out_rel;
	}

	fw_ver = sfp_rd32(priv->spram, 0x04);
	dev_info(priv->dev, "ACA SFP I2C FW running (if=0x%08X, fw=0x%08X)\n",
		 parsed.if_version, fw_ver);

	sfp_post_fw_init(priv);
	ret = 0;

out_rel:
	release_firmware(fw);
	return ret;
}

static int sfp_seed_from_i2c_phandle(struct sfp_i2c_priv *priv,
				     const char *prop, int idx)
{
	struct device_node *np;
	struct i2c_client *client;
	u8 buf[SFP_EEPROM_SIZE];
	int i, val;

	np = of_parse_phandle(priv->dev->of_node, prop, 0);
	if (!np)
		return -ENOENT;

	client = of_find_i2c_device_by_node(np);
	of_node_put(np);
	if (!client)
		return -EPROBE_DEFER;

	for (i = 0; i < SFP_EEPROM_SIZE; i++) {
		val = i2c_smbus_read_byte_data(client, i);
		if (val < 0) {
			put_device(&client->dev);
			return val;
		}
		buf[i] = (u8)val;
	}
	put_device(&client->dev);

	for (i = 0; i < SFP_EEPROM_SIZE; i++)
		sfp_wr8_masked(priv, priv->eeprom[idx].data, i, 0xff, buf[i]);

	dev_info(priv->dev, "Seeded EEPROM%d from physical %s (%u bytes)\n",
		 idx, prop, SFP_EEPROM_SIZE);
	return 0;
}

static void sfp_load_initial_eeproms(struct sfp_i2c_priv *priv)
{
	const struct firmware *fw;
	u32 len, i;
	u8 csum = 0;
	int ret;

	/* Prefer real physical onboard optical transceiver EEPROM (0x50 / 0x51) */
	ret = sfp_seed_from_i2c_phandle(priv, "eeprom0", 0);
	sfp_seed_from_i2c_phandle(priv, "eeprom1", 1);
	if (ret == 0) {
		sfp_processing_enable(priv, true);
		dev_info(priv->dev, "SFP I2C enabled with physical transceiver EEPROM\n");
		return;
	}

	if (!eeprom0_init || !eeprom0_init[0])
		return;

	ret = request_firmware(&fw, eeprom0_init, priv->dev);
	if (ret) {
		dev_warn(priv->dev, "Initial EEPROM0 %s not found (%d)\n",
			 eeprom0_init, ret);
		return;
	}
	if (fw->size < 0x60) {
		dev_err(priv->dev, "Initial EEPROM0 %s too small (%zu)\n",
			eeprom0_init, fw->size);
		release_firmware(fw);
		return;
	}

	len = min_t(u32, fw->size, SFP_EEPROM_SIZE);
	for (i = 0; i < len; i++) {
		if (i == 0x3f || i == 0x5f) {
			sfp_wr8_masked(priv, priv->eeprom[0].data, i, 0xff, csum);
			csum = 0;
		} else {
			u8 b = fw->data[i];

			sfp_wr8_masked(priv, priv->eeprom[0].data, i, 0xff, b);
			csum = (csum + b) & 0xff;
		}
	}

	sfp_processing_enable(priv, true);
	dev_info(priv->dev, "Loaded initial %s (%u bytes), SFP I2C enabled\n",
		 eeprom0_init, len);
	release_firmware(fw);
}

/* ---- Character device file operations ---- */

static int sfp_i2c_open(struct inode *inode, struct file *filp)
{
	struct sfp_i2c_priv *priv = container_of(inode->i_cdev,
						 struct sfp_i2c_priv, cdev);

	filp->private_data = priv;
	return 0;
}

static ssize_t sfp_i2c_read(struct file *filp, char __user *buf,
			    size_t count, loff_t *ppos)
{
	struct sfp_i2c_priv *priv = filp->private_data;
	unsigned int idx = iminor(file_inode(filp)) & 1;
	u8 tmp[SFP_EEPROM_SIZE];
	u32 i;

	if (!capable(CAP_SYS_ADMIN))
		return -EPERM;

	for (i = 0; i < SFP_EEPROM_SIZE; i++)
		tmp[i] = sfp_rd8(priv->eeprom[idx].data, i);

	return simple_read_from_buffer(buf, count, ppos, tmp, SFP_EEPROM_SIZE);
}

static ssize_t sfp_i2c_write(struct file *filp, const char __user *buf,
			     size_t count, loff_t *ppos)
{
	struct sfp_i2c_priv *priv = filp->private_data;
	unsigned int idx = iminor(file_inode(filp)) & 1;
	u8 tmp[SFP_EEPROM_SIZE];
	loff_t pos = *ppos;
	size_t len, i;

	if (!capable(CAP_SYS_ADMIN))
		return -EPERM;
	if (pos < 0 || pos >= SFP_EEPROM_SIZE)
		return 0;

	len = min_t(size_t, count, SFP_EEPROM_SIZE - pos);
	if (copy_from_user(tmp, buf, len))
		return -EFAULT;

	for (i = 0; i < len; i++)
		sfp_wr8_masked(priv, priv->eeprom[idx].data, pos + i, 0xff, tmp[i]);

	*ppos = pos + len;
	return len;
}

static __poll_t sfp_i2c_poll(struct file *filp, poll_table *wait)
{
	struct sfp_i2c_priv *priv = filp->private_data;
	unsigned int idx = iminor(file_inode(filp)) & 1;
	struct sfp_eeprom_ctx *ep = &priv->eeprom[idx];

	if (!capable(CAP_SYS_ADMIN))
		return EPOLLERR;

	poll_wait(filp, &ep->waitq, wait);
	if (ep->changed_6e || ep->changed_76 || ep->wfifo_rd != ep->wfifo_wr)
		return EPOLLIN | EPOLLRDNORM;
	return 0;
}

static s32 sfp_ioctl_dispatch(struct sfp_i2c_priv *priv,
			      struct sfp_eeprom_ctx *ep,
			      u32 nr, u8 *buf, u32 *out_len)
{
	u16 len, off, i;

	*out_len = 0;

	switch (nr) {
	case 0: /* write bytes */
		len = (buf[0] << 8) | buf[1];
		off = (buf[2] << 8) | buf[3];
		if ((u32)off + len > SFP_EEPROM_SIZE)
			return -3;
		for (i = 0; i < len; i++)
			sfp_wr8_masked(priv, ep->data, off + i, 0xff, buf[4 + i]);
		return 0;

	case 1: /* read bytes */
		len = (buf[0] << 8) | buf[1];
		off = (buf[2] << 8) | buf[3];
		if ((u32)off + len > SFP_EEPROM_SIZE)
			return -3;
		for (i = 0; i < len; i++)
			buf[4 + i] = sfp_rd8(ep->data, off + i);
		*out_len = 260;
		return 0;

	case 2: /* set i2c addr */
		ep->i2c_addr = buf[0];
		sfp_update_addr(priv);
		return 0;

	case 3: /* get i2c addr */
		buf[0] = ep->i2c_addr;
		*out_len = 1;
		return 0;

	case 4: /* set write protect */
		len = (buf[0] << 8) | buf[1];
		off = (buf[2] << 8) | buf[3];
		if ((u32)off + len > SFP_EEPROM_SIZE)
			return -3;
		for (i = 0; i < len; i++) {
			sfp_wr8_masked(priv, ep->wp_mask, off + i, 0x04, 0x00);
			if (off + i == 0x6e)
				ep->mask_6e = 0xff;
			else if (off + i == 0x76)
				ep->mask_76 = 0xff;
		}
		return 0;

	case 5: /* clear write protect */
		len = (buf[0] << 8) | buf[1];
		off = (buf[2] << 8) | buf[3];
		if ((u32)off + len > SFP_EEPROM_SIZE)
			return -3;
		for (i = 0; i < len; i++) {
			sfp_wr8_masked(priv, ep->wp_mask, off + i, 0x04, 0x04);
			if (off + i == 0x6e)
				ep->mask_6e = 0x00;
			else if (off + i == 0x76)
				ep->mask_76 = 0x00;
		}
		return 0;

	case 6: /* get changed status */
		len = (buf[0] << 8) | buf[1];
		off = (buf[2] << 8) | buf[3];
		if ((u32)off + len > SFP_EEPROM_SIZE)
			return -3;
		for (i = 0; i < len; i++) {
			if (off + i == 0x6e) {
				buf[4 + i] = ep->changed_6e;
				ep->changed_6e = 0;
			} else if (off + i == 0x76) {
				buf[4 + i] = ep->changed_76;
				ep->changed_76 = 0;
			} else {
				buf[4 + i] = 0;
			}
		}
		*out_len = 260;
		return 0;

	case 7:
		*out_len = 260;
		return -1;

	case 8:
		return 0;

	case 9: /* set wp mask per byte */
		len = (buf[0] << 8) | buf[1];
		off = (buf[2] << 8) | buf[3];
		if ((u32)off + len > SFP_EEPROM_SIZE)
			return -3;
		for (i = 0; i < len; i++) {
			u8 m = buf[4 + i];

			if (off + i == 0x6e)
				ep->mask_6e = m;
			else if (off + i == 0x76)
				ep->mask_76 = m;
			sfp_wr8_masked(priv, ep->wp_mask, off + i, 0x04,
				       (m == 0xff) ? 0x00 : 0x04);
		}
		return 0;

	case 10: /* get wp mask per byte */
		len = (buf[0] << 8) | buf[1];
		off = (buf[2] << 8) | buf[3];
		if ((u32)off + len > SFP_EEPROM_SIZE)
			return -3;
		for (i = 0; i < len; i++) {
			if (off + i == 0x6e)
				buf[4 + i] = ep->mask_6e;
			else if (off + i == 0x76)
				buf[4 + i] = ep->mask_76;
			else
				buf[4 + i] = (sfp_rd8(ep->wp_mask, off + i) & 0x04) ? 0x00 : 0xff;
		}
		*out_len = 260;
		return 0;

	case 11: /* write single byte masked */
		off = (buf[0] << 8) | buf[1];
		if (off >= SFP_EEPROM_SIZE)
			return -3;
		sfp_wr8_masked(priv, ep->data, off, buf[3], buf[2]);
		return 0;

	case 12: /* processing enable */
		sfp_processing_enable(priv, buf[0] != 0);
		return 0;

	case 13: /* bridging enable */
		sfp_bridging_enable(priv, buf[0] != 0);
		return 0;

	case 14: { /* wfifo get */
		unsigned long flags;
		s32 r;

		spin_lock_irqsave(&ep->wfifo_lock, flags);
		if (ep->wfifo_rd == ep->wfifo_wr) {
			r = -4;
		} else {
			buf[0] = 0;
			buf[1] = 1;
			buf[2] = 0;
			buf[3] = ep->wfifo[ep->wfifo_rd].offset;
			buf[4] = ep->wfifo[ep->wfifo_rd].val;
			ep->wfifo_rd = (ep->wfifo_rd + 1) % SFP_WFIFO_SIZE;
			r = 0;
		}
		spin_unlock_irqrestore(&ep->wfifo_lock, flags);
		*out_len = 260;
		return r;
	}

	default:
		return -EIO;
	}
}

static long sfp_i2c_ioctl(struct file *filp, unsigned int cmd, unsigned long uarg)
{
	struct sfp_i2c_priv *priv = filp->private_data;
	unsigned int idx = iminor(file_inode(filp)) & 1;
	struct sfp_i2c_ioctl_arg arg;
	u32 type = _IOC_TYPE(cmd);
	u32 nr = _IOC_NR(cmd);
	u32 size = _IOC_SIZE(cmd);
	u32 out_len = 0;

	if (!capable(CAP_SYS_ADMIN))
		return -EPERM;
	if (type != SFP_IOCTL_MAGIC || nr > 14)
		return -EIO;
	if (size > SFP_IOCTL_MAX_BUF)
		return -EINVAL;

	if (copy_from_user(&arg, (void __user *)uarg, sizeof(arg)))
		return -EFAULT;

	mutex_lock(&sfp_i2c_ioctl_mutex);
	memset(sfp_i2c_io_buf, 0, sizeof(sfp_i2c_io_buf));

	if (_IOC_DIR(cmd) & _IOC_WRITE) {
		u32 in_len = min_t(u32, arg.length, min_t(u32, size, SFP_IOCTL_MAX_BUF));

		if (in_len && copy_from_user(sfp_i2c_io_buf, arg.data, in_len)) {
			mutex_unlock(&sfp_i2c_ioctl_mutex);
			return -EFAULT;
		}
	}

	arg.error_code = sfp_ioctl_dispatch(priv, &priv->eeprom[idx], nr,
					    sfp_i2c_io_buf, &out_len);

	if ((_IOC_DIR(cmd) & _IOC_READ) && out_len) {
		if (arg.length < out_len) {
			arg.length = 0;
		} else if (copy_to_user(arg.data, sfp_i2c_io_buf, out_len)) {
			arg.length = 0;
		} else {
			arg.length = out_len;
		}
	} else {
		arg.length = 0;
	}

	mutex_unlock(&sfp_i2c_ioctl_mutex);

	if (copy_to_user((void __user *)uarg, &arg, sizeof(arg)))
		return -EFAULT;

	return 0;
}

static const struct file_operations sfp_i2c_fops = {
	.owner		= THIS_MODULE,
	.open		= sfp_i2c_open,
	.read		= sfp_i2c_read,
	.write		= sfp_i2c_write,
	.poll		= sfp_i2c_poll,
	.unlocked_ioctl	= sfp_i2c_ioctl,
};

static void __iomem *sfp_remap_res(struct platform_device *pdev,
				   const char *name, resource_size_t expected,
				   phys_addr_t *phys_out)
{
	struct resource *res;

	res = platform_get_resource_byname(pdev, IORESOURCE_MEM, name);
	if (!res)
		return ERR_PTR(-ENOENT);
	if (resource_size(res) != expected)
		return ERR_PTR(-EINVAL);
	if (phys_out)
		*phys_out = res->start;
	return devm_ioremap_resource(&pdev->dev, res);
}

static int sfp_i2c_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct sfp_i2c_priv *priv;
	int inst = -1, i, ret;
	dev_t devno;

	for (i = 0; i < ARRAY_SIZE(sfp_i2c_used); i++) {
		if (!sfp_i2c_used[i]) {
			inst = i;
			sfp_i2c_used[i] = true;
			break;
		}
	}
	if (inst < 0)
		return -EBUSY;

	priv = devm_kzalloc(dev, sizeof(*priv), GFP_KERNEL);
	if (!priv) {
		ret = -ENOMEM;
		goto err_inst;
	}

	priv->pdev = pdev;
	priv->dev = dev;
	priv->inst_idx = inst;
	spin_lock_init(&priv->mem_lock);
	platform_set_drvdata(pdev, priv);

	priv->genrisc_reg = sfp_remap_res(pdev, "genrisc-reg", 0x400, NULL);
	priv->iram = sfp_remap_res(pdev, "iram", 0x4000, NULL);
	priv->spram = sfp_remap_res(pdev, "spram", 0x1000, NULL);
	priv->mac_ht_reg = sfp_remap_res(pdev, "mac-ht-reg", 0x800, NULL);
	priv->host_reg = sfp_remap_res(pdev, "host-reg", 0x800, NULL);
	priv->aca_mem = sfp_remap_res(pdev, "aca-mem", 0x800, &priv->aca_mem_phys);

	if (IS_ERR(priv->genrisc_reg) || IS_ERR(priv->iram) ||
	    IS_ERR(priv->spram) || IS_ERR(priv->mac_ht_reg) ||
	    IS_ERR(priv->host_reg) || IS_ERR(priv->aca_mem)) {
		dev_err(dev, "Failed to map SFP I2C MMIO resources\n");
		ret = -EINVAL;
		goto err_inst;
	}

	{
		static const char * const rst_names[] = { "acadma", "host", "acasl" };

		for (i = 0; i < ARRAY_SIZE(rst_names); i++) {
			priv->resets[i] = devm_reset_control_get_optional_exclusive(dev,
										    rst_names[i]);
			if (IS_ERR(priv->resets[i])) {
				ret = PTR_ERR(priv->resets[i]);
				goto err_inst;
			}
		}
	}

	priv->clk_host = devm_clk_get_optional(dev, "host");
	if (IS_ERR(priv->clk_host)) {
		ret = PTR_ERR(priv->clk_host);
		goto err_inst;
	}
	priv->clk_sl = devm_clk_get_optional(dev, "sl");
	if (IS_ERR(priv->clk_sl)) {
		ret = PTR_ERR(priv->clk_sl);
		goto err_inst;
	}

	priv->moddef0_gpio = devm_gpiod_get_optional(dev, "moddef0", GPIOD_ASIS);
	if (IS_ERR(priv->moddef0_gpio)) {
		ret = PTR_ERR(priv->moddef0_gpio);
		goto err_inst;
	}

	priv->eeprom[0].data = priv->aca_mem;
	priv->eeprom[0].wp_mask = priv->aca_mem + 0x400;
	priv->eeprom[0].i2c_addr = 0x50;
	init_waitqueue_head(&priv->eeprom[0].waitq);
	spin_lock_init(&priv->eeprom[0].wfifo_lock);

	priv->eeprom[1].data = priv->aca_mem + 0x100;
	priv->eeprom[1].wp_mask = priv->aca_mem + 0x500;
	priv->eeprom[1].i2c_addr = 0x51;
	init_waitqueue_head(&priv->eeprom[1].waitq);
	spin_lock_init(&priv->eeprom[1].wfifo_lock);

	priv->irq = platform_get_irq(pdev, 0);
	if (priv->irq >= 0) {
		ret = devm_request_irq(dev, priv->irq, sfp_i2c_isr, 0,
				       dev_name(dev), priv);
		if (ret)
			goto err_inst;
	}

	ret = clk_prepare_enable(priv->clk_host);
	if (ret)
		goto err_inst;
	ret = clk_prepare_enable(priv->clk_sl);
	if (ret)
		goto err_clk_host;

	for (i = 0; i < SFP_MAX_RESETS; i++) {
		if (priv->resets[i])
			reset_control_deassert(priv->resets[i]);
	}

	sfp_wr32(priv->mac_ht_reg, 0x0, 0x4000);
	sfp_wr32(priv->mac_ht_reg, 0x1c8, 0xf0001000);

	ret = sfp_load_fw(priv);
	if (ret)
		goto err_clk_sl;

	sfp_load_initial_eeproms(priv);

	cdev_init(&priv->cdev, &sfp_i2c_fops);
	priv->cdev.owner = THIS_MODULE;
	devno = MKDEV(MAJOR(sfp_i2c_devt), inst * 2);
	ret = cdev_add(&priv->cdev, devno, SFP_NUM_EEPROMS);
	if (ret)
		goto err_clk_sl;

	device_create(sfp_i2c_class, dev, devno, NULL, "sfp_eeprom%u", inst * 2);
	device_create(sfp_i2c_class, dev, devno + 1, NULL, "sfp_eeprom%u",
		      inst * 2 + 1);

	return 0;

err_clk_sl:
	clk_disable_unprepare(priv->clk_sl);
err_clk_host:
	clk_disable_unprepare(priv->clk_host);
err_inst:
	sfp_i2c_used[inst] = false;
	return ret;
}

static void sfp_i2c_remove(struct platform_device *pdev)
{
	struct sfp_i2c_priv *priv = platform_get_drvdata(pdev);
	dev_t devno = MKDEV(MAJOR(sfp_i2c_devt), priv->inst_idx * 2);
	int i;

	device_destroy(sfp_i2c_class, devno);
	device_destroy(sfp_i2c_class, devno + 1);
	cdev_del(&priv->cdev);

	if (priv->irq >= 0)
		disable_irq(priv->irq);

	sfp_wr32(priv->genrisc_reg, 0x60, 1);
	sfp_wr32(priv->mac_ht_reg, 0x18, 0x4000);

	for (i = 0; i < SFP_MAX_RESETS; i++) {
		if (priv->resets[i])
			reset_control_assert(priv->resets[i]);
	}

	clk_disable_unprepare(priv->clk_sl);
	clk_disable_unprepare(priv->clk_host);
	sfp_i2c_used[priv->inst_idx] = false;
}

static const struct of_device_id sfp_i2c_of_match[] = {
	{ .compatible = "intel,pon-sfp-i2c" },
	{ }
};
MODULE_DEVICE_TABLE(of, sfp_i2c_of_match);

static struct platform_driver sfp_i2c_driver = {
	.probe	= sfp_i2c_probe,
	.remove	= sfp_i2c_remove,
	.driver	= {
		.name		= DRV_NAME,
		.of_match_table	= sfp_i2c_of_match,
	},
};

static int __init sfp_i2c_init(void)
{
	int ret;

	sfp_i2c_class = class_create(DRV_NAME);
	if (IS_ERR(sfp_i2c_class))
		return PTR_ERR(sfp_i2c_class);

	ret = alloc_chrdev_region(&sfp_i2c_devt, 0, SFP_NUM_EEPROMS * 2, DRV_NAME);
	if (ret) {
		class_destroy(sfp_i2c_class);
		return ret;
	}

	ret = platform_driver_register(&sfp_i2c_driver);
	if (ret) {
		unregister_chrdev_region(sfp_i2c_devt, SFP_NUM_EEPROMS * 2);
		class_destroy(sfp_i2c_class);
		return ret;
	}

	return 0;
}

static void __exit sfp_i2c_exit(void)
{
	platform_driver_unregister(&sfp_i2c_driver);
	unregister_chrdev_region(sfp_i2c_devt, SFP_NUM_EEPROMS * 2);
	class_destroy(sfp_i2c_class);
}

late_initcall(sfp_i2c_init);
module_exit(sfp_i2c_exit);

MODULE_DESCRIPTION("MaxLinear PRX300 SFP I2C Slave (ACA GenRISC) Driver");
MODULE_LICENSE("GPL");
