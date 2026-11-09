/* SPDX-License-Identifier: GPL-2.0-only */
/* sid.h — `omng stick_id`: which FALC ON SFP stick is this? (TASKS #640, W847; design port_scoping/STICK_IDENTIFICATION.md §5;
 * the document: STATUS_SCHEMA.md §33; reference rows: sticks.json, compiled into sticks_gen.h by gen_sticks.py).
 *
 * THREE separate verdicts, never merged into one label, plus one safety line:
 *   board   the board family (ODM): the U-Boot partition's sha256 (S1) and U-Boot's flash map, mtdparts= on /proc/cmdline (S2),
 *           against sticks.json `boards`: both match one row = certain · one = likely · neither = unknown · they name two
 *           different rows = conflicting (both shown)
 *   eeprom  a physical SFF EEPROM on the module or the SoC's emulation: ONLY the boot-time probe `sfp_i2c -d yes` already made
 *           (its record /var/run/omci-ng/sfp_i2c.hw_eeprom, this boot's boot_id) — never a second probe of the bus; without a
 *           record of this boot, the A0h address the sfp_i2c daemon read at its start (sfp_i2c.json `eeprom_addr[0]`: 255 = off =
 *           a chip serves A0h, 0x50 = emulated) with basis `a0_address`; else not_measured. "emulated" only when the env also
 *           holds the stored A0h image (sfp_a0_low_128); without it `undetermined` (W1060: a G-010S-P's chip is not always seen
 *           by the probe, and its env holds no such image). Never inferred from the maker
 *   maker   factory history: the FACTORY-class env marks of sticks.json `marks` (key names and their factory values only),
 *           counted per vendor: two or more marks of one vendor and none of another = factory · one = probably · marks of two
 *           vendors = conflicting (all listed, no label) · none = unknown (an FS unit and a board that never ran its maker's
 *           firmware read the same: say so)
 *   safety  a chip present AND our emulated A0h at 0x50 = both answer the host at one address (STICK_IDENTIFICATION.md §4.1;
 *           W842 switches A0h off when the probe finds a chip, so this should never be seen — reported if it is)
 * USER-class values (anyone can set them: the nSerial vendor code, the MAC's OUI, the EEPROM text, image names, preboot) are
 * SHOWN in `user_set` and never move a verdict. Only a vendor code or an OUI ever leaves a serial or a MAC (D12/D38).
 *
 * PURE tier (no system call): the host tests build it with ASan/UBSan. Inputs are byte runs the caller read; nothing is kept
 * beyond the caller's buffers. */
#ifndef SID_H
#define SID_H

#include "base/base.h"
#include "str/str.h"
#include "mtd/mtd.h"

#define SID_TOOL    "stick_id"
#define SID_VERSION "omci-utils-ng stick_id 1.0"

#define SID_MAX_MODELS 4
#define SID_MAX_SHA    4
#define SID_MAX_MAPS   2
#define SID_MAX_PARTS  16
#define SID_MAX_KEYS   4
#define SID_MAX_ENV    512u            /* env entries looked at (a U-Boot env holds ~90) */
#define SID_MAX_ERRS   12u
#define SID_JSON_CAP   (16u << 10)

/* ---- the reference rows (sticks_gen.h fills them) ---- */
struct sid_board_row {
	const char *id, *name, *release;
	const char *models[SID_MAX_MODELS];
	const char *model_eeprom[SID_MAX_MODELS];   /* chip | emulated | unknown (consistent with either) */
	u32 nmodels;
	const char *sha[SID_MAX_SHA];
	u32 nsha;
	u16 maps[SID_MAX_MAPS][SID_MAX_PARTS];   /* partition sizes in KiB, U-Boot's mtdparts order */
	u8 nparts[SID_MAX_MAPS];
	u32 nmaps;
};
enum { SID_MK_KEY_VENDOR, SID_MK_KEY_PREFIX_VERSION, SID_MK_ANY_KEY };
struct sid_mark_row {
	const char *id, *vendor;
	int kind;
	const char *key;                       /* KEY_VENDOR: the key · KEY_PREFIX_VERSION: the key prefix (+ digits) */
	const char *marker;                    /* KEY_PREFIX_VERSION: the text before V<digits>R<digits> in the value */
	const char *keys[SID_MAX_KEYS];        /* ANY_KEY */
	u32 nkeys;
	const char *without;                   /* the mark counts only when this key is ABSENT (NULL = no condition) */
	const char *text;
};
struct sid_preboot_row { const char *id, *value; };
struct sid_oui_row { const char *oui, *vendor, *name; };
struct sid_vendor_row { const char *id, *name, *aka; };

/* ---- inputs ---- */
struct sid_kv {                        /* one env entry: name and value, NOT NUL-terminated (lengths) */
	const char *k, *v;
	u32 kl, vl;
};
struct sid_in {
	/* S1: the U-Boot partition, already reduced by the caller (uboot_inspect's core): sha256 of the whole partition */
	bool uboot_read;
	u8 uboot_sha256[32];
	u32 uboot_bytes;
	const char *uboot_release;         /* "2011.12-lantiq-gpon-1.2.24" (NUL-terminated) or NULL */
	const char *uboot_dev;             /* the device read (NUL-terminated) or NULL */
	/* S2 */
	const char *cmdline;               /* /proc/cmdline text (may be NULL) */
	u32 cmdline_len;
	/* S4: the env */
	bool env_readable;
	const char *env_source;            /* "uenv" | "text" */
	const struct sid_kv *env;
	u32 nenv;
	bool env_cut;                      /* more than SID_MAX_ENV entries */
	/* S3 */
	const char *hw_rec;                /* /var/run/omci-ng/sfp_i2c.hw_eeprom (may be NULL) */
	u32 hw_rec_len;
	const char *boot_id;               /* this boot's id (NUL-terminated; may be NULL) */
	const char *sfp_json;              /* /var/run/omci-ng/sfp_i2c.json (may be NULL) */
	u32 sfp_json_len;
	/* what this firmware was built for: /proc/device-tree/model (may be NULL) */
	const char *dt_model;
	u32 dt_model_len;
	const char *errs[SID_MAX_ERRS];    /* the caller's error codes (static strings) */
	u32 nerrs;
};

/* ---- the verdicts ---- */
struct sid_mtdpart { u32 size_k; bool rest; };
struct sid_out {
	/* board */
	const char *board_verdict;         /* certain | likely | unknown | conflicting */
	int board_row;                     /* the row the verdict names, -1 none */
	int uboot_row, map_row;            /* the row S1 / S2 matched, -1 none */
	bool uboot_known;                  /* S1 measured (the partition was read) */
	const char *map_source;            /* "uboot" (mtdparts= on the cmdline) | "none" */
	struct sid_mtdpart parts[SID_MAX_PARTS];
	u32 nparts;
	const char *mtdparts;              /* the mtdparts= value (points into cmdline) */
	u32 mtdparts_len;
	bool built_for_differs;            /* the DT model names none of the matched row's models */
	/* eeprom */
	const char *eeprom_verdict;        /* chip | emulated | undetermined | not_measured */
	const char *eeprom_basis;          /* boot_probe | a0_address | none */
	const char *probe;                 /* the record's result chip | none | nobus, NULL when no record of this boot */
	const char *record;                /* this_boot | other_boot | malformed | absent */
	s32 rec_a0;                        /* the A0h address the record says -d yes left, -1 unknown */
	s32 json_a0;                       /* sfp_i2c.json eeprom_addr[0], -1 unknown */
	/* safety */
	const char *safety;                /* ok | collision | unknown (a chip with our A0h address unknown, or an undetermined
					    * EEPROM beside our A0h) | not_applicable */
	/* maker */
	const char *maker_verdict;         /* factory | probably | conflicting | unknown */
	const char *maker_vendor;          /* the vendor id of the verdict (factory/probably), else NULL */
	u32 mark_hit[8];                   /* SID_MARKS index -> 1 when it matched */
	const char *gserial_code;          /* the gSerial vendor code when readable (4 printable alnum), points into a static */
	char gserial_code_buf[5];
	bool gserial_odd;                  /* gSerial present with a readable code that is not the mark's vendor */
	/* user_set (shown, never deciding) */
	char nserial_code[5];              /* "" = absent / unreadable */
	char oui[9];                       /* "XX:XX:XX" or "" */
	const char *preboot_class;         /* a sticks.json preboot id, "other", "absent" */
	int nswlog;                        /* swlog_N keys seen */
	char swlog_version[24];            /* the first matching swlog's source version (V…R…C…S…), "" none */
	/* the EEPROM text from the env's stored A0h image (sfp_a0_low_128; NULL = absent / undecodable) */
	char eeprom_vendor[17], eeprom_pn[17];
	bool eeprom_text;
	const char *errs[SID_MAX_ERRS];
	u32 nerrs;
};

/* record an error code once (static string) */
void sid_error(struct sid_out *o, const char *code);
/* "name=value\n" lines (fw_printenv's output, or a capture reduced to vendor codes) -> kv (values point into text).
 * Lines without '=' or with an empty name are skipped. Returns the count (<= cap); *cut when more were there. */
u32 sid_env_parse_text(const char *text, u32 len, struct sid_kv *kv, u32 cap, bool *cut);
/* the value of key k (NULL when absent); *vl its length */
const char *sid_env_get(const struct sid_in *in, const char *k, u32 *vl);
/* mtdparts=<id>:<part>,<part>… from a /proc/cmdline text: the partition sizes (KiB; '-' = the rest). Returns the number
 * of partitions (0 = no mtdparts= or unparsable), *val / *vlen the value after "mtdparts=". */
u32 sid_mtdparts(const char *cmdline, u32 len, struct sid_mtdpart *parts, u32 cap, const char **val, u32 *vlen);
/* run the three verdicts and the safety line */
void sid_eval(const struct sid_in *in, struct sid_out *o);

struct sid_cost { u32 cost_ms; s32 pid; u32 uptime_s, updated_s; };
/* the omci-ng/1 document (tool stick_id) */
void sid_render_json(const struct sid_in *in, const struct sid_out *o, const struct sid_cost *c, strbuf *sb);
/* the human summary: DIAGNOSTIC values only (no EEPROM text, no nSerial vendor, no image names) — pon_watch's BUILD section
 * stores it as printed */
void sid_render_text(const struct sid_in *in, const struct sid_out *o, strbuf *sb);

#endif
