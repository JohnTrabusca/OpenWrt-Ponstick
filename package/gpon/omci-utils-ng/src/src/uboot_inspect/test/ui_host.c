/* SPDX-License-Identifier: GPL-2.0-only */
/* ui_host.c — uboot_inspect's PURE core on the host (ASan + UBSan), for uboot_inspect_test.py.
 *
 *   ui_host <image>                    inspect the file as the U-Boot partition; prints the document (cost numbers 0)
 *   ui_host <image> --fuzz SEED COUNT  COUNT runs, each on a copy of the image with 1..64 random bytes set to a random
 *                                      value / NUL / '=' / 0xFF (xorshift, repeatable) and, every 4th run, cut at a random
 *                                      length: every run must render a document of the right shape (the sanitizers abort
 *                                      on any memory error). Prints "fuzz: N runs, M with errors".
 * rc 0 ok · 1 a check failed · 2 usage / I/O. */
#include "ui.h"
#include "omng_status.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "str/str.h"

static char json[UI_JSON_CAP];
static struct ui u;

static int run(const u8 *buf, u32 len, bool print)
{
	ui_init(&u, buf, len, len);
	ui_inspect(&u);
	struct ui_cost c = { "test.img", 0, 0, -1, 1, 0, 0 };
	strbuf sb;
	sb_init(&sb, json, sizeof json);
	ui_render(&u, &c, &sb);
	if (!sb_ok(&sb)) {
		fprintf(stderr, "ui_host: document overflow\n");
		return -1;
	}
	if (sb.len < 2 || sb.buf[0] != '{' || sb.buf[sb.len - 1] != '\n') {
		fprintf(stderr, "ui_host: bad document shape\n");
		return -1;
	}
	if (print) fwrite(sb.buf, 1, sb.len, stdout);
	return (int)u.nerr;
}

static u64 rs;
static u64 rnd(void)
{
	rs ^= rs << 13;
	rs ^= rs >> 7;
	rs ^= rs << 17;
	return rs;
}

int main(int argc, char **argv)
{
	if (argc != 2 && !(argc == 5 && !strcmp(argv[2], "--fuzz"))) {
		fprintf(stderr, "usage: ui_host <image> [--fuzz SEED COUNT]\n");
		return 2;
	}
	FILE *f = fopen(argv[1], "rb");
	if (!f) {
		perror(argv[1]);
		return 2;
	}
	u8 *img = malloc(UI_DEV_CAP);
	size_t n = fread(img, 1, UI_DEV_CAP, f);
	fclose(f);
	if (argc == 2) {
		/* the exact length (a malloc of n bytes: ASan sees a read past the image) */
		u8 *b = malloc(n ? n : 1);
		memcpy(b, img, n);
		int r = run(b, (u32)n, true);
		free(b);
		free(img);
		return r < 0 ? 1 : 0;
	}
	rs = strtoull(argv[3], NULL, 0) | 1;
	long count = strtol(argv[4], NULL, 0);
	long witherr = 0;
	static const u8 vals[] = { 0, '=', 0xFF, 'a', 'Z', '_', ' ', '(', ')', ':', '-' };
	for (long k = 0; k < count; k++) {
		u32 len = (u32)n;
		if (k % 4 == 3 && n) len = (u32)(rnd() % n);
		u8 *b = malloc(len ? len : 1);
		memcpy(b, img, len);
		u32 flips = 1 + (u32)(rnd() % 64);
		for (u32 i = 0; i < flips && len; i++) {
			u64 r = rnd();
			b[r % len] = (r >> 40) & 1 ? vals[(r >> 41) % sizeof vals] : (u8)(r >> 48);
		}
		int r = run(b, len, false);
		free(b);
		if (r < 0) {
			fprintf(stderr, "fuzz: run %ld failed\n", k);
			return 1;
		}
		witherr += r > 0;
	}
	printf("fuzz: %ld runs, %ld with errors\n", count, witherr);
	free(img);
	return 0;
}
