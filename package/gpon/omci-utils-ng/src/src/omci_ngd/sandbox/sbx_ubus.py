#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""sbx_ubus.py — TASKS #632 N2.7 (W828): what omci_ngd's sandboxes play of OUR omcid since N2.7 — its ubus object `omcid` and its
events, on the IMAGE's ubusd (build_dir/.../root-lantiq/sbin/ubusd under qemu: the same daemon the unit runs, as api_xdiff.py's R6).
Until N2.7 omci_ngd learnt of omcid from its documents and the stats page (sbx_omcid.py played them); since N2.7 it subscribes.

    ensure_userns()                  re-exec the calling script inside ONE user namespace (`unshare -r`) unless it runs as uid 0:
                                     ubusd's ACL lets uid 0 publish and subscribe, and every process of the sandbox (ubusd, the
                                     daemon, this Python) must see the same uid 0 for its peer credentials
    u = Ubusd(root); u.start()       ubusd on <root>/var/run/ubus/ubus.sock (the sandbox build's socket); u.stop() / u.kill() /
                                     u.pause() / u.resume() (SIGSTOP / SIGCONT: a wedged ubusd)
    o = FakeOmcid(root, pid)         omcid.json (its pid, detect.down_seen) then the object `omcid` published; o.ev(type, data)
                                     one notification (no reply, as omcid notifies); o.close() = omcid ended (the object goes)

LIMITS: the events are played by this harness in the shape omcid sends them (omcid_ubusapi.c); that omcid sends that shape is
api_xdiff.py's `events` check, not this file's. qemu-user: the daemon's logic and libubus's protocol, not the 34Kc's timing.
"""
import json, os, signal, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))


def _wire_dir():
    """tools/omcid_exec_diff of the omci-utils-ng tree this file is in — found walking up, since the mutants run a COPY of the
    sources (test/mutate.py: build/scratch/omci_ngd/mut/<mutant>/src/sandbox/, inside that same tree)"""
    d = HERE
    while True:
        c = os.path.join(d, "tools", "omcid_exec_diff")
        if os.path.isfile(os.path.join(c, "ubus_wire.py")):
            return c
        up = os.path.dirname(d)
        if up == d:
            sys.exit("sbx_ubus: BROKEN PROBE: no tools/omcid_exec_diff/ubus_wire.py above %s" % HERE)
        d = up


sys.path.insert(0, _wire_dir())
import ubus_wire as uw  # noqa: E402

SOCK = "var/run/ubus/ubus.sock"
DOC = "var/run/omci-ng/omcid.json"


def _repo_with(rel):
    """the first parent of this file holding rel (a git worktree has no openwrt-build/: it is in the main checkout above)"""
    d = HERE
    while True:
        if os.path.exists(os.path.join(d, rel)):
            return d
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


def _big():
    """the main checkout through git's common dir (omci-utils-ng Makefile's BIG rule): a worktree ANYWHERE — not only one nested
    under the main checkout, where the parent walk above finds it — reaches openwrt-build/ this way (W912)"""
    import subprocess
    try:
        cd = subprocess.run(["git", "-C", HERE, "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True,
                            text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return os.path.dirname(cd) if cd else None


IMG_REL = "openwrt-build/openwrt/build_dir/target-mips_24kc_musl/root-lantiq"
_r = _repo_with(IMG_REL + "/sbin/ubusd")
if _r is None and _big() and os.path.exists(os.path.join(_big(), IMG_REL, "sbin/ubusd")):
    _r = _big()
IMAGE_ROOT = os.environ.get("NGD_IMAGE_ROOT") or (os.path.join(_r, IMG_REL) if _r else "")


def ensure_userns():
    """re-exec sys.argv inside `unshare -r` (uid 0 in a new user namespace) unless already uid 0; returns only inside it"""
    if os.geteuid() == 0:
        return
    if os.environ.get("NGD_SBX_USERNS") == "1":
        print("sbx_ubus: BROKEN PROBE: still not uid 0 inside unshare -r")
        sys.exit(2)
    env = dict(os.environ, NGD_SBX_USERNS="1")
    os.execvpe("unshare", ["unshare", "-r", "--", sys.executable] + sys.argv, env)


def broken_without_image():
    if not IMAGE_ROOT or not os.path.isfile(os.path.join(IMAGE_ROOT, "sbin/ubusd")):
        print("sbx_ubus: BROKEN PROBE: no image ubusd (%s/sbin/ubusd; NGD_IMAGE_ROOT overrides)" % IMAGE_ROOT)
        sys.exit(2)


class Ubusd:
    def __init__(self, root, log=None):
        self.root = root
        self.proc = None
        self.log = log or os.path.join(root, "..", os.path.basename(root) + ".ubusd.log")

    def sock(self):
        return os.path.join(self.root, SOCK)

    def start(self):
        broken_without_image()
        os.makedirs(os.path.dirname(self.sock()), exist_ok=True)
        if os.path.exists(self.sock()):
            os.unlink(self.sock())
        env = {"QEMU_LD_PREFIX": IMAGE_ROOT, "QEMU_CPU": os.environ.get("QEMU_CPU", "34Kf"), "PATH": "/usr/bin:/bin"}
        import sbx_reap
        self.proc = sbx_reap.popen([os.path.join(IMAGE_ROOT, "sbin/ubusd"), "-s", "./" + SOCK], cwd=self.root, env=env,
                                   stdin=subprocess.DEVNULL, stdout=open(self.log, "ab"), stderr=subprocess.STDOUT)
        end = time.time() + 10
        while time.time() < end and not os.path.exists(self.sock()):
            time.sleep(0.02)
        if not os.path.exists(self.sock()):
            print("sbx_ubus: BROKEN PROBE: ubusd made no socket; log:\n" + open(self.log, errors="replace").read()[-1000:])
            sys.exit(2)
        return self

    def stop(self):
        if self.proc and self.proc.poll() is None:
            import sbx_reap
            sbx_reap.stop(self.proc)
        self.proc = None

    def kill(self):
        if self.proc and self.proc.poll() is None:
            os.kill(self.proc.pid, signal.SIGKILL)
            self.proc.wait()
        self.proc = None

    def pause(self):
        os.kill(self.proc.pid, signal.SIGSTOP)

    def resume(self):
        os.kill(self.proc.pid, signal.SIGCONT)


def omcid_doc(root, pid, down_seen=False, tool="omcid"):
    """omcid.json as omcid writes it (no white space; the key order of omcid_api_facts_render, `detect` last)"""
    sec = {"version": 1, "session": {"ploam_state": None, "ploam_prev": None, "since_mono_ms": None},
           "mib_state": {"gen": 1, "data_sync": 0, "me_count": 10},
           "detect": {"down_seen": bool(down_seen), "cycles": 0, "cycle": "none", "signatures": 0, "provisioned": 0,
                      "refused": 0, "refused_fresh": 0, "stalls": 0, "stalls_routine": 0, "o5_silences": 0}}
    doc = {"schema": "omci-ng/1", "tool": tool, "version": "omci-utils-ng omcid 1", "pid": pid, "omcid": sec,
           "uptime_s": 1, "updated_s": 1}
    p = os.path.join(root, DOC)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".sbx-tmp"
    open(tmp, "w").write(json.dumps(doc, separators=(",", ":")) + "\n")
    os.rename(tmp, p)


class FakeOmcid:
    """omcid as its ubus object shows it: published on start, gone on close"""

    def __init__(self, root, pid, down_seen=False, write_doc=True):
        self.root = root
        if write_doc:
            omcid_doc(root, pid, down_seen)
        # the sandbox's ubusd may not accept yet when a restart scenario brings omcid back at once: under load the connect
        # was refused and the run crashed before its checks (2026-10-22 suite: mutant ev_no_retry "survived" on that crash).
        # Retry a refused / missing socket for up to 10 s — a ubusd that never comes up still fails here, loudly.
        t_end = time.time() + 10.0
        while True:
            try:
                self.c = uw.Client(os.path.join(root, SOCK), timeout=10)
                break
            except (ConnectionRefusedError, FileNotFoundError):
                if time.time() >= t_end:
                    raise
                time.sleep(0.05)
        self.oid = self.c.publish("omcid")

    def ev(self, typ, data):
        self.c.notify(self.oid, typ, data)
        self.c.drain()

    def close(self):
        self.c.close()


# omcid's events in the shape omcid_ubusapi.c sends them (TASKS #632 N1.0 / N2.1 / N2.7)
def ev_mib_reset(by="olt", gen=2, mono_ms=None):
    return "mib.reset", {"gen": gen, "by": by, "data_sync": 0, "mono_ms": mono_ms if mono_ms is not None else int(time.monotonic() * 1000)}


def ev_olt(vendor=b"HWTC", mask=0x8000, known=True, origin="olt", equip=None, version=None):
    return "olt.identity", {"vendor_id": vendor.hex(), "equipment_id": (equip or bytes(20)).hex(),
                            "version": (version or bytes(14)).hex(), "inst": 0, "mask": mask,
                            "mono_ms": int(time.monotonic() * 1000), "origin": origin, "known": known}





