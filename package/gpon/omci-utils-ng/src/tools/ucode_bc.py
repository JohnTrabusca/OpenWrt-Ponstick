# SPDX-License-Identifier: GPL-2.0-only
"""ucode_bc.py — run a test's ucode programs as the image ships them: precompiled BYTECODE (W657, TASKS #534).

The image compiles every ucode program with openwrt-build/openwrt/scripts/ucode-bytecode.py (the per-file options are that
script's: template / strict / module / interpreter line, decided by the INSTALL path). With OMNG_UCODE_BYTECODE=1 in the
environment, the tests of model.uc, mib.uc, diagnose.uc/fixes.uc/omci_assist and strip_personal.uc compile their staged files
with that same script before running them, so `make test-model test-mib test-assist test-common-strip-uc` prove the bytecode.
Unset (the default) changes nothing: the tests run the sources.

  enabled()                              OMNG_UCODE_BYTECODE set and not 0
  compile_root(root, native_root)        compile a box laid out like the image (usr/bin/…, usr/share/omci-ng/…) in place
  compile_flat(files, native_root)       {path_in_a_flat_dir: install_rel} -> a temp dir holding each file as bytecode under
                                         its flat name (for tests that point at a directory of sources)
Every call prints `ucode_bc: N file(s) compiled to bytecode (…)` and raises when the script fails or compiles nothing.
"""
import os, re, shutil, subprocess, sys, tempfile

TOP = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))


def _big(top):
    """the checkout holding openwrt-build/ (untracked): this one, or — in a git worktree, which has none — the main checkout
    (git's common dir's parent), as the Makefile's BIG"""
    if os.path.isdir(os.path.join(top, 'openwrt-build', 'openwrt')):
        return top
    try:
        cd = subprocess.run(['git', '-C', top, 'rev-parse', '--path-format=absolute', '--git-common-dir'],
                            capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return top
    return os.path.dirname(cd) if cd else top


OWRT = os.path.join(_big(TOP), 'openwrt-build/openwrt')
HELPER = os.path.join(OWRT, 'scripts/ucode-bytecode.py')
HOST_UCODE = os.path.join(OWRT, 'staging_dir/hostpkg/bin/ucode')
MK = os.path.join(OWRT, 'include/ucode-bytecode.mk')


def enabled():
    return os.environ.get('OMNG_UCODE_BYTECODE', '') not in ('', '0')


def _version():
    return re.search(r'(?m)^UCODE_BYTECODE_VERSION:=(\d+)', open(MK).read()).group(1)


def compile_root(root, native_root, label=''):
    """compile every ucode program under root in place; -> number of files compiled"""
    for p in (HELPER, HOST_UCODE):
        if not os.path.exists(p):
            raise RuntimeError('ucode_bc: %s missing (build ucode/host in the OpenWrt tree)' % p)
    cmd = [sys.executable, HELPER, '--ucode', HOST_UCODE, '--root', root, '--native-root', native_root,
           '--expect-version', _version(), '--package', label or 'test']
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=600)
    bad = re.findall(r'(?m)^ucode-bytecode: .*?: ERROR (\S+): ucode rc', r.stdout)
    if r.returncode == 1 and bad:
        # a file that does not compile (a mutant that breaks the syntax): the image build would refuse it, so the box gets
        # a program that fails loudly in its place — a mutant is caught, a control run fails visibly — and the rest compiles
        for rel in bad:
            with open(os.path.join(root, rel), 'w') as f:
                f.write("die('ucode_bc: %s did not compile to bytecode');\n" % rel)
        print('ucode_bc: %s did not compile — replaced by a failing stub (the build would refuse it)' % ', '.join(bad),
              flush=True)
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=600)
    n = sum(1 for l in r.stdout.splitlines() if ' -> ' in l)
    if r.returncode != 0 or n == 0:
        raise RuntimeError('ucode_bc: the bytecode compile failed (rc %d, %d compiled):\n%s' % (r.returncode, n, r.stdout[-3000:]))
    print('ucode_bc: %d file(s) compiled to bytecode (%s)' % (n, label or root), flush=True)
    return n


def compile_flat(files, native_root, label=''):
    """files = {source path: install rel}; -> temp dir with each file, as bytecode, under its source basename"""
    tmp = tempfile.mkdtemp(prefix='ucode_bc.')
    root = os.path.join(tmp, 'root')
    for src, rel in files.items():
        dst = os.path.join(root, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy(src, dst)
    compile_root(root, native_root, label)
    out = os.path.join(tmp, 'flat')
    os.makedirs(out)
    for src, rel in files.items():
        shutil.copy(os.path.join(root, rel), os.path.join(out, os.path.basename(src)))
    return out
