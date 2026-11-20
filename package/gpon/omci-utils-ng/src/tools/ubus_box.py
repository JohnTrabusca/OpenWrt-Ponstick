# SPDX-License-Identifier: GPL-2.0-only
"""ubus_box.py — the image's ubusd and a scripted `omcid` ubus object (tools/fake_omcid_ubus.uc) inside a test's qemu box
(TASKS #632 N1.1-N1.5: the consumers of OUR omcid's ubus API are tested against the IMAGE's ubusd, libubus and ucode ubus module,
never a host stand-in).

    from ubus_box import UbusBox
    ub = UbusBox(box_root, image_root)          # box_root: a chroot laid out like the image (lib, bin, sbin, usr/lib bound
                                                # from image_root by the caller's own runner, as mib_test.py's Box does)
    ub.start(methods=[...], state={...})        # ubusd + the fake, both under qemu in ONE image_box.ImageBox; waits ready
    ub.state(state)                             # rewrite the fake's state (read again at every call)
    ub.calls()                                  # [{m, args}] every call the fake answered, in order
    ub.stop()

The socket is the box's /var/run/ubus/ubus.sock (libubus's default path), so a client in ANOTHER run of the same box root
(ImageBox(image, root=box_root) or the caller's own runner) (the consumer under test) reaches it by its default path. ubusd needs /dev/urandom (a regular file of fixed bytes here: no
device node can be made in a user namespace) and /etc/passwd + /etc/group (its ACL resolves the peer uid by name).
The server runs on image_box.ImageBox (W919, #658 F-BOX): its own PID namespace, killed whole by stop(), by the process's exit,
and — PR_SET_PDEATHSIG — by a SIGKILL of the tool (until W919 a killed tool left ubusd + the fake running).
LIMITS: one fake object per box; the fake is the API's SHAPE (STATUS_SCHEMA §26), not omcid — the equivalence of the shapes with
the real daemon is api_xdiff.py's (A2), and of the consumers on the real daemon api_xdiff.py --checks consumers.
"""
import json, os, shutil, struct, time

from image_box import ImageBox

HERE = os.path.dirname(os.path.abspath(__file__))
FAKE = os.path.join(HERE, 'fake_omcid_ubus.uc')
FAKE_API = os.path.join(HERE, 'fake_omcid_api.uc')
STATE_DIR = 'tmp/fake_omcid'


class UbusBox:
    def __init__(self, root, image_root):
        self.root, self.image = root, image_root
        self.proc = None
        self.box = None

    def p(self, rel):
        return os.path.join(self.root, rel)

    def _prep(self):
        for d in ('var/run/ubus', 'etc', 'dev', 'proc', STATE_DIR, 'usr/share/omci-ng'):
            os.makedirs(self.p(d), exist_ok=True)
        if not os.path.exists(self.p('dev/null')):
            open(self.p('dev/null'), 'w').close()
        if not os.path.exists(self.p('dev/urandom')):
            x, buf = 0x2545F491, bytearray()
            for _ in range(1 << 14):
                x = (x * 1103515245 + 12345) & 0xffffffff
                buf += struct.pack('>I', x)
            open(self.p('dev/urandom'), 'wb').write(bytes(buf))
        for n, t in (('passwd', 'root:x:0:0:root:/root:/bin/ash\n'), ('group', 'root:x:0:\n')):
            if not os.path.exists(self.p('etc/' + n)):
                open(self.p('etc/' + n), 'w').write(t)
        for f in (FAKE, FAKE_API):              # (#658 W910: the publisher + the API model it answers from)
            shutil.copy(f, self.p('usr/share/omci-ng/' + os.path.basename(f)))

    def state(self, state):
        tmp = self.p(STATE_DIR + '/state.json.tmp')
        json.dump(state, open(tmp, 'w'))
        os.rename(tmp, self.p(STATE_DIR + '/state.json'))

    def calls(self):
        p = self.p(STATE_DIR + '/calls.jsonl')
        return [json.loads(l) for l in open(p)] if os.path.exists(p) else []

    def clear_calls(self):
        p = self.p(STATE_DIR + '/calls.jsonl')
        if os.path.exists(p):
            os.unlink(p)

    def start(self, methods, state=None, timeout=60, obj='omcid'):
        self._prep()
        for f in ('ready', 'calls.jsonl'):
            if os.path.exists(self.p(STATE_DIR + '/' + f)):
                os.unlink(self.p(STATE_DIR + '/' + f))
        if os.path.exists(self.p('var/run/ubus/ubus.sock')):
            os.unlink(self.p('var/run/ubus/ubus.sock'))
        json.dump({'methods': methods, 'object': obj}, open(self.p(STATE_DIR + '/spec.json'), 'w'))
        self.state(state or {})
        inner = ('/sbin/ubusd -s /var/run/ubus/ubus.sock & u=$!; i=0; while [ ! -S /var/run/ubus/ubus.sock ] && [ $i -lt 300 ]; do '
                 'sleep 0.1; i=$((i+1)); done; /usr/bin/ucode /usr/share/omci-ng/fake_omcid_ubus.uc /%s; kill $u' % STATE_DIR)
        if not os.path.exists(self.p('usr/bin/ucode')):
            os.makedirs(self.p('usr/bin'), exist_ok=True)
            shutil.copy(os.path.join(self.image, 'usr/bin/ucode'), self.p('usr/bin/ucode'))
        log = self.p(STATE_DIR + '/server.log')
        open(log, 'w').close()
        self.box = ImageBox(self.image, root=self.root, binds=('lib', 'bin', 'sbin', 'usr/lib'))
        self.proc = self.box.spawn(inner, log=log)
        if not self.box.wait_for(STATE_DIR + '/ready', proc=self.proc, timeout=timeout):
            self.stop()
            raise RuntimeError('ubus_box: the fake omcid did not publish (%s)' % open(log).read()[-600:])

    def stop(self):
        if self.proc:
            self.box.stop(self.proc)
            self.proc = None
