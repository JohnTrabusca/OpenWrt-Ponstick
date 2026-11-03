#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""holdlock.py <sandbox-root> <seconds>: hold flock(LOCK_EX) on <root>/tmp/lock/fw_printenv.lock — the sandbox's
/var/lock/fw_printenv.lock (var -> /tmp inside the copy), the lock every fw_* tool and sfp_i2c take — for <seconds>.
Used by sbx_diff.py's lock_* scenarios (W488 F1 / W494). Refuses any root that is not sbx_diff's sandbox root
(<...>/build/scratch/sfp_i2c_sandbox/sbx/root) and any symlinked lock path."""
import fcntl, os, sys, time

R, secs = os.path.realpath(sys.argv[1]), float(sys.argv[2])
if not R.endswith("/build/scratch/sfp_i2c_sandbox/sbx/root") or not os.path.isdir(os.path.join(R, "cfg", "w472")):
    sys.exit("holdlock: refusing root %r" % R)
d = os.path.join(R, "tmp", "lock")
if os.path.islink(os.path.join(R, "tmp")) or os.path.islink(d) or os.path.islink(os.path.join(d, "fw_printenv.lock")):
    sys.exit("holdlock: refusing: symlinked path")
os.makedirs(d, exist_ok=True)
held = os.path.join(d, "fw_printenv.lock.held")             # W1038: the caller may wait for this marker (the lock is taken)
with open(os.path.join(d, "fw_printenv.lock"), "a") as f:
    fcntl.flock(f, fcntl.LOCK_EX)
    open(held, "w").close()
    time.sleep(secs)
    os.unlink(held)
    fcntl.flock(f, fcntl.LOCK_UN)
