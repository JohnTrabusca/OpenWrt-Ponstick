/* SPDX-License-Identifier: GPL-2.0-only */
/* omng_board_sys.c — the board fact's SYSTEM reader (W1178; the rules: omng_board.h): the U-Boot partition, read-only.
 * No state is kept: each call reads the partition again (its callers: the boot's pin and optic steps, a Save & Apply's pins,
 * `optic config_apply` / `config_save`, ocal's loader, goi_decode / goi_normalise — a few calls per boot, a 256 KiB read
 * and one sha256 each). */
#include "omng_board.h"
#include "str/str.h"
#include "sha256/sha256.h"
#include "mtd/mtd.h"
#include "io/io.h"
#include <string.h>
#include <stdio.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/mman.h>

#define UBOOT_CAP (1u << 20)

/* the U-Boot partition by U-Boot's own name (the "uboot" row of /proc/mtd; never a guessed mtd0): true and the row / basis set
 * when it was read whole */
static bool read_uboot(const struct omng_board_row **row, const char **basis)
{
	char mt[4096], dev[32];
	long n = io_read_file("/proc/mtd", mt, sizeof mt - 1);
	if (n <= 0) return false;
	struct mtd_row r[32];
	u32 k = mtd_rows(mt, (size_t)n, r, ARRAY_LEN(r));
	int i = k <= ARRAY_LEN(r) ? mtd_row_find(r, k, "uboot") : -1;
	if (i < 0 || !r[i].size || r[i].size > UBOOT_CAP) return false;
	snprintf(dev, sizeof dev, "/dev/mtd%u", r[i].idx);
	int fd = open(dev, O_RDONLY | O_CLOEXEC, 0);
	if (fd < 0) return false;
	u8 *m = mmap(NULL, r[i].size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	bool ok = m != MAP_FAILED && io_pread_full(fd, m, r[i].size, 0) == (long)r[i].size;
	close(fd);
	if (ok) {
		struct sha256 c;
		u8 h[32];
		sha256_init(&c);
		sha256_update(&c, m, r[i].size);
		sha256_final(&c, h);
		*row = omng_board_match(h, m, r[i].size, NULL, basis);
	}
	if (m != MAP_FAILED) munmap(m, r[i].size);
	return ok;
}

const struct omng_board_row *omng_board_get(omng_board_env_fn env_ver, const char **basis)
{
	const char *bs = "none";
	const struct omng_board_row *row = NULL;
	if (!read_uboot(&row, &bs) && env_ver) {
		char v[256];
		if (env_ver("ver", v, sizeof v)) row = omng_board_match(NULL, NULL, 0, v, &bs);
	}
	if (basis) *basis = bs;
	return row ? row : omng_board_default();
}
