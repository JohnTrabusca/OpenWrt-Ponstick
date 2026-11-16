/* SPDX-License-Identifier: GPL-2.0-only */
/* omng_board.h — which BOARD this unit is, for the bring-up, from the board's own evidence (W1178; port_scoping/a4_specs/
 * W1178_g010sa_board.md). ONE fact for every per-board difference our image makes: the bring-up's pins (config_onu boot step P,
 * co_knobs.c), the console-off asc0 value (config_onu switchasc, unit_env's restore), the goi_defaults values the optic
 * calibration loader reads and whether it runs the legacy V0K_Tref rewrite (optic config_apply, goi_decode, goi_normalise).
 *
 * The rows are sticks.json's `boards` (the table `omng stick_id` reads), compiled by src/stick_id/gen_sticks.py into
 * omng_board_gen.h; a board's `bringup` object holds what differs on it. A board without one — the Source Photonics board of the
 * MA5671A / G-010S-P / FS stick, T&W's, an unknown one — gets the DEFAULT row: what the image did before W1178, byte for byte.
 *
 * THE EVIDENCE, strongest first (never a model name, a serial's vendor code or any other value a user sets):
 *   1. the sha256 of the whole U-Boot partition (the mtd /proc/mtd names "uboot", else mtd0) is a row's        basis uboot_sha256
 *   2. the partition's bytes contain "U-Boot <a row's release> (" — that U-Boot's own version banner           basis uboot_release
 *   3. (only when the partition cannot be read) the env's `ver` — which U-Boot writes — contains "U-Boot <release> ("
 *                                                                                                              basis env_ver
 * No flash map is evidence: a G-010S-A after g010sa.sh's layout conversion (the MA5671A's 7424k/8192k map) keeps its U-Boot
 * partition byte for byte and its "uboot" row, so it keeps the A's row (W1183: board_test.py's `sys` clause runs this reader on
 * such a unit's /proc/mtd and /dev/mtdN). The release is the row's exact string (W1175 §6.7: "2015.04-lantiq-gpon-1.3…", never a bare "2015.04"). Nothing is cached
 * (omng_board_sys.c reads the partition at each call; no state file). */
#ifndef OMNG_BOARD_H
#define OMNG_BOARD_H

#include "base/base.h"

struct omng_board_pin { const char *name, *pin, *restriction; };       /* an sfp_pins section the board adds */
struct omng_board_goi { const char *section, *key, *value; };          /* a goi_defaults value of the board */
struct omng_board_row {
	const char *id, *name, *release;
	const char *sha[4];
	u32 nsha;
	const struct omng_board_pin *pins;   /* the sfp_pins names this board has beyond tx_disable / los (an sfp_pins section of
					      * the same name wins) */
	u32 npins;
	bool asc0_pin_mode;                  /* the bring-up selects mod_onu's ASC0 pad state onu_asc0_pin_cfg_set 1 + asc0 */
	const char *asc0_off;                /* the env asc0 value that turns the console off ("1"; "3" on the G-010S-A) */
	const struct omng_board_goi *goi;    /* goi_defaults values of the board: a key goi_config holds still wins */
	u32 ngoi;
	bool goi_legacy_tref;                /* the calibration loader's legacy V0K_Tref 1255 + Tscal_ref rewrite runs */
	bool env_next_active;                /* `config_onu switch` writes next_active too (this U-Boot's select_image reads it) */
};

/* the row of the boards the image treats as before (pins from sfp_pins alone, asc0_off "1", no goi values, the rewrite on) */
const struct omng_board_row *omng_board_default(void);
/* a row by id (NULL: none) */
const struct omng_board_row *omng_board_by_id(const char *id);

/* PURE: the board from its evidence. sha: the partition's sha256 (NULL = not read) · part/plen: its bytes (NULL = not read)
 * · ver: the env's `ver` (NULL = absent; read only when part is NULL). Returns the row, or NULL when nothing matches;
 * *basis (may be NULL) = "uboot_sha256" | "uboot_release" | "env_ver" | "none". */
const struct omng_board_row *omng_board_match(const u8 *sha, const u8 *part, u32 plen, const char *ver, const char **basis);

/* SYSTEM: this unit's row — the default row when nothing matches (never NULL). env_ver: the caller's env reader for `ver`
 * (NULL = none; called only when the U-Boot partition is unreadable). *basis as above. */
typedef bool (*omng_board_env_fn)(const char *name, char *out, size_t cap);
const struct omng_board_row *omng_board_get(omng_board_env_fn env_ver, const char **basis);

/* PURE: the goi_defaults text a calibration reader uses on board b — def byte for byte, then (when b has goi values) ONE
 * appended block per section holding the board's values: the vendor loader reads goi_defaults' "section.key" with the later
 * line winning (gd.h gd_load), and goi_config after it, so a key the unit's calibration holds still wins. out (cap >= len +
 * 2048) receives it; returns its length, 0 when b adds nothing (read def as it is) or it does not fit. */
u32 omng_board_goi_text(const struct omng_board_row *b, const char *def, u32 len, char *out, u32 cap);

#endif
