#ifndef __MPE_KLOGGING_COMPAT_H__
#define __MPE_KLOGGING_COMPAT_H__
#include <linux/printk.h>
#define LOGF_KLOG_ERROR(fmt, args...) pr_err("mpe: " fmt, ##args)
#define LOGF_KLOG_INFO(fmt, args...)  pr_info("mpe: " fmt, ##args)
#define LOGF_KLOG_DEBUG(fmt, args...) pr_debug("mpe: " fmt, ##args)
#endif
