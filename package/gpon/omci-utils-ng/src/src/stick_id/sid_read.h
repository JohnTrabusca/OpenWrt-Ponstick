/* SPDX-License-Identifier: GPL-2.0-only */
/* sid_read.h — the stick's board and maker inputs read from the unit (SYS tier): S1 the U-Boot partition, S2 /proc/cmdline, S4 the
 * U-Boot environment — read-only, every file O_RDONLY, the env through omci-utils-ng's env layer (fw_printenv's lock taken for the
 * read, as fw_printenv takes it). ONE reader for the two programs that judge the board: `omng stick_id` (stick_id.c, which adds S3
 * and renders the document) and `sfp_i2c -d yes` (W1244: sfp_eeprom.default.a0_source 'chip' is refused on a module this
 * evaluation knows has no EEPROM chip — sid.h sid_chipless_model). root prefixes every path ("" on the unit; a test's tree). */
#ifndef SID_READ_H
#define SID_READ_H

#include "sid.h"
#include "omng_env.h"

#define SID_UBOOT_CAP (1u << 20)

/* the U-Boot partition's device: the mtd /proc/mtd names "uboot" (U-Boot's own name, from its mtdparts), else /dev/mtd0 */
void sid_uboot_dev(const char *root, char *out, u32 cap);
/* S1: the whole partition into m (SID_UBOOT_CAP bytes), its sha256 and its release (into rel) -> in; an error code into in->errs */
void sid_read_uboot(struct sid_in *in, u8 *m, const char *dev, char *rel, u32 rel_cap);
/* a small file under root, NUL-terminated: its length, -1 absent / unreadable / a path that does not fit */
long sid_read_small(const char *root, const char *p, char *buf, u32 cap);
/* S2 into in (cmd: the caller's buffer; 4 KiB holds any /proc/cmdline) */
void sid_read_cmdline(struct sid_in *in, const char *root, char *cmd, u32 cap);
/* S4: the env (cfg / lock NULL = the unit's own) into in->env (kv: SID_MAX_ENV entries). The images stay mapped in *x until the
 * caller's omng_uenv_release(x) — the kv point into them. "env_unreadable" into in->errs when it cannot be read. */
void sid_read_env(struct sid_in *in, struct omng_uenv *x, const char *cfg, const char *lock, struct sid_kv *kv);

#endif
