#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""mkref.py — build config_onu's VIE variant (tool.mk: build/mips/config_onu.vie) from ANOTHER revision of omci-utils-ng, for the
REFERENCE side of port_scoping/scripts/vendor_init_equiv.py --co-old / pin_chain_equiv.py --co-old (TASKS #621 Step 4, W798).

WHY: those tools compare an init-script tree BEFORE a change with the tree after it by RUNNING both in a box. Since Step 4 the
scripts delegate to config_onu (`config_onu pins`, `knobs`, `lct_vlan`, and the whole Save & Apply), so the box must run the
config_onu OF EACH SIDE — the reference side's binary built from the reference revision. A revision from before Step 4 has no
VIE build: this script exports the revision (git archive), adds the VIE bridge to its co_sys.c at fixed anchors (the same code
as the working tree's CONFIG_ONU_VIE blocks: the driver CLIs exec'd as the box's /opt/lantiq/bin/{onu,optic}, every syslog line
also appended to the box's stub log as `logger <-t> <TAG> <MSG>`), adds the build rule, and builds it with this tree's
toolchain. A revision that already carries CONFIG_ONU_VIE is built as it is.

usage: mkref.py --rev <git rev> --out <file> [--work <dir>] [--toolchain <dir>]
rc 0 built · 2 BROKEN (an anchor not found exactly once, git or the build failed)
LIMITATIONS: the anchors are co_sys.c's text as of 2026-10-17 (vlog, the sandbox co_onu_cli, its final `return code ? 1 : 0;`);
an older revision whose co_sys.c differs there is refused (rc 2), never built half-patched. The bridge adds no behaviour of its
own beyond the two hooks — the reference binary is the revision's code otherwise byte for byte in source.
⚠ The anchors and the inserted code are in the OLD revision's API (`rt_*`, `RT_*`, `librt.a`) ON PURPOSE: they patch a revision from
before TASKS #608 (2) (W833), when omci-utils-ng still had rt/ — a rename pass over this tree must leave them alone (W833 did not,
and the luci suite's pin_chain_equiv.tx / vendor_init_equiv references went BROKEN until they were restored).
"""
import argparse, os, re, shutil, subprocess, sys, tarfile, io

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.abspath(os.path.join(HERE, "..", "..", ".."))        # omci-utils-ng
REPO = os.path.dirname(TOP)

VLOG_OLD = '''static void vlog(int pri, const char *pfx, const char *fmt, va_list ap)
{
	char msg[1024];
	rt_vsnprintf(msg, sizeof msg, fmt, ap);
	rt_syslog(pri, "%s%s", pfx, msg);
}
'''
VLOG_NEW = '''static void vie_log(const char *pfx, const char *tag, const char *msg)
{
	char line[1400];
	int fd = rt_open("/tmp/.w532cmd", RT_O_WRONLY | RT_O_APPEND | RT_O_CREAT | RT_O_CLOEXEC, 0644);
	if (fd < 0) return;
	int l = rt_snprintf(line, sizeof line, "logger%s <-t> <%s> <%s>\\n", pfx, tag, msg);
	if (l > 0) rt_write_all(fd, line, RT_MIN((size_t)l, sizeof line - 1));
	rt_close(fd);
}

static void vlog(int pri, const char *pfx, const char *fmt, va_list ap)
{
	char msg[1024];
	rt_vsnprintf(msg, sizeof msg, fmt, ap);
	rt_syslog(pri, "%s%s", pfx, msg);
	if (!rt_strncmp(pfx, "[config_onu] ", 13)) vie_log("", "[config_onu]", msg);
}
'''
CLI_ANCHOR = '''int co_onu_cli(const char *cmd, char *reply, u32 cap)
{
	char line[512], arg1[64] = "", path[160];'''
CLI_VIE = '''#ifdef CONFIG_ONU_VIE
static int run_capture(const char *const argv[], char *out, size_t cap, int timeout_ms);
static int vie_cli(const char *prog, const char *cmd, char *reply, u32 cap)
{
	char buf[512];
	const char *argv[34];
	u32 n = 0;
	if (cap < RT_GPON_CLI_BUF) {
		if (cap) reply[0] = 0;
		return -1;
	}
	argv[n++] = prog;
	rt_strlcpy(buf, cmd, sizeof buf);
	for (char *p = buf; *p && n < 33;) {
		while (*p == ' ') *p++ = 0;
		if (!*p) break;
		argv[n++] = p;
		while (*p && *p != ' ') p++;
	}
	argv[n] = NULL;
	int r = run_capture(argv, reply, cap, 30000);
	u32 l = (u32)rt_strlen(reply);
	while (l && (reply[l - 1] == '\\n' || reply[l - 1] == '\\r')) reply[--l] = 0;
	if (r < 0) return -1;
	return (rt_startswith(reply, "errorcode=") && co_atoi(reply + 10) == 0) ? 0 : 1;
}

int co_onu_cli(const char *cmd, char *reply, u32 cap) { return vie_cli("/opt/lantiq/bin/onu", cmd, reply, cap); }
#else
''' + CLI_ANCHOR
END_ANCHOR = '''	return code ? 1 : 0;
}
'''
UNESC_ANCHOR = "static void unescape_b(char *s)"
RULE = '''
$(BM)/config_onu.vie: $(CO_PURE) $(CO_SYS) $(CO_IMGSRC) $(CO_HDRS) $(BM)/librt.a
	$(CC) $(STATICFL) -I$(CO_DIR) -DCONFIG_ONU_MTD_WRITE=0 -DCONFIG_ONU_SANDBOX -DCONFIG_ONU_VIE $(LDSTATIC) -o $@.full \\
	      $(CO_PURE) $(CO_SYS) $(CO_IMGSRC) $(BM)/librt.a
	$(STRIP) -o $@ $@.full
'''


def broken(msg):
    print("mkref: BROKEN: " + msg)
    sys.exit(2)


def once(text, needle, what):
    if text.count(needle) != 1:
        broken("%s: anchor found %d times, not once" % (what, text.count(needle)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rev", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--work")
    ap.add_argument("--toolchain")
    a = ap.parse_args()
    work = os.path.abspath(a.work or (a.out + ".src"))
    if os.path.exists(work):
        shutil.rmtree(work)
    os.makedirs(work)
    p = subprocess.run(["git", "-C", REPO, "archive", a.rev, "omci-utils-ng"], capture_output=True)
    if p.returncode != 0:
        broken("git archive %s: %s" % (a.rev, p.stderr.decode(errors="replace").strip()))
    tarfile.open(fileobj=io.BytesIO(p.stdout)).extractall(work, filter="data")
    src = os.path.join(work, "omci-utils-ng")
    cs = os.path.join(src, "src/config_onu/co_sys.c")
    tm = os.path.join(src, "src/config_onu/tool.mk")
    text = open(cs).read()
    if "CONFIG_ONU_VIE" not in text:
        once(text, VLOG_OLD, "vlog")
        text = text.replace(VLOG_OLD, "#ifdef CONFIG_ONU_VIE\n" + VLOG_NEW + "#else\n" + VLOG_OLD + "#endif\n")
        once(text, CLI_ANCHOR, "the sandbox co_onu_cli")
        i = text.index(CLI_ANCHOR)
        j = text.index(END_ANCHOR, i) + len(END_ANCHOR)
        text = text[:i] + CLI_VIE + text[i + len(CLI_ANCHOR):j] + "#endif /* CONFIG_ONU_VIE */\n" + text[j:]
        once(text, UNESC_ANCHOR, "unescape_b")
        k = text.index(UNESC_ANCHOR)
        e = text.index("\n}\n", k) + 3
        text = text[:k] + "#ifndef CONFIG_ONU_VIE\n" + text[k:e] + "#endif\n" + text[e:]
        open(cs, "w").write(text)
        mk = open(tm).read()
        if "config_onu.vie:" not in mk:
            open(tm, "a").write(RULE)
    # a FRESH make (no inherited MAKEFLAGS: under a parent `make -C` its -w prints "make[1]: Entering directory" into stdout)
    env = {k: v for k, v in os.environ.items() if k not in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL", "MAKEOVERRIDES")}
    tc = a.toolchain or subprocess.run(["make", "-s", "--no-print-directory", "-C", TOP, "-f", "Makefile", "--eval",
                                        "print-tc:\n\t@echo $(TOOLCHAIN)", "print-tc"], capture_output=True, text=True,
                                       env=env).stdout.strip()
    if not tc or not os.path.isdir(tc):
        broken("no toolchain (%r)" % tc)
    p = subprocess.run(["make", "-C", src, "TOOLCHAIN=" + tc, "STAGING_DIR=" + os.path.dirname(tc), "build/mips/config_onu.vie"],
                       capture_output=True, text=True)
    if p.returncode != 0:
        broken("build failed:\n" + (p.stdout + p.stderr)[-3000:])
    shutil.copy2(os.path.join(src, "build/mips/config_onu.vie"), a.out)
    print("mkref: %s -> %s" % (a.rev, a.out))


if __name__ == "__main__":
    main()
