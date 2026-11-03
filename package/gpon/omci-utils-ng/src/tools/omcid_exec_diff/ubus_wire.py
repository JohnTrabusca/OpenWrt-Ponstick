#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""ubus_wire.py - a host-side ubus CLIENT on the wire protocol (libubus / ubusd, big endian: ubusmsg.h), for the omcid API
harness (api_xdiff.py, TASKS #632 N1.0). It talks to the chroot's ubusd socket directly, so a test can make thousands of
calls without a qemu `ubus` process each; the image's own `ubus` CLI (R6) is the reference it is cross-checked against
(api_xdiff.py: the same reply through both, every session).

    c = Client(sock_path)                   HELLO read; c.lookup("omcid") -> object id
    st, data = c.call("omcid", "mib.state", {}, timeout=60)     status (0 = OK) and the reply's blobmsg table as a dict
    c.subscribe("omcid")                    a subscriber object of ours + SUBSCRIBE; c.events() -> [(type, dict)] received
    blobmsg_encode(dict) / blobmsg_decode(bytes)   the table codec (strings, ints -> INT32/INT64, bools, None -> UNSPEC,
                                            lists -> ARRAY, dicts -> TABLE; decode: every blobmsg type, INT8/BOOL -> bool)
    c.call(..., raw=True)                   W914: strings as BYTES both ways (a bytes value is sent as it is; a reply string is
                                            returned undecoded) — omcid's `cli` line and text, byte for byte
    python3 ubus_wire.py --selftest         the codec's round trip on known values

LIMITATIONS: one request at a time per Client (no pipelining; a call waits for its STATUS); a notification that arrives
while a call waits is kept for events(); DOUBLE is decoded, never encoded; no ACL / auth (the chroot's uid 0).
"""
import argparse, os, socket, struct, sys, time

UM_HELLO, UM_STATUS, UM_DATA, UM_PING, UM_LOOKUP, UM_INVOKE, UM_ADD_OBJECT, UM_REMOVE_OBJECT, UM_SUBSCRIBE, \
    UM_UNSUBSCRIBE, UM_NOTIFY = range(11)
UA_UNSPEC, UA_STATUS, UA_OBJPATH, UA_OBJID, UA_METHOD, UA_OBJTYPE, UA_SIGNATURE, UA_DATA, UA_TARGET, UA_ACTIVE, \
    UA_NO_REPLY, UA_SUBSCRIBERS = range(12)
BT_UNSPEC, BT_ARRAY, BT_TABLE, BT_STRING, BT_INT64, BT_INT32, BT_INT16, BT_INT8, BT_DOUBLE = range(9)


def _attr(aid, payload, ext=False):
    n = 4 + len(payload)
    return struct.pack(">I", (0x80000000 if ext else 0) | (aid << 24) | n) + payload + b"\0" * ((4 - n % 4) % 4)


def _attrs(buf):
    out, off = [], 0
    while off + 4 <= len(buf):
        h, = struct.unpack(">I", buf[off:off + 4])
        n = h & 0xffffff
        if n < 4 or off + n > len(buf):
            break
        out.append(((h >> 24) & 0x7f, bool(h & 0x80000000), buf[off + 4:off + n]))
        off += (n + 3) & ~3
    return out


def _bm(typ, name, payload):
    nm = (name or "").encode()
    hdr = struct.pack(">H", len(nm)) + nm + b"\0"
    hdr += b"\0" * ((4 - len(hdr) % 4) % 4)
    return _attr(typ, hdr + payload, ext=True)


def _enc_value(name, v):
    if v is None:
        return _bm(BT_UNSPEC, name, b"")
    if isinstance(v, (bytes, bytearray)):                 # W914: a string's bytes as they are (omcid's `cli` line)
        return _bm(BT_STRING, name, bytes(v) + b"\0")
    if isinstance(v, bool):
        return _bm(BT_INT8, name, bytes([1 if v else 0]))
    if isinstance(v, int):
        if -0x80000000 <= v <= 0x7fffffff:
            return _bm(BT_INT32, name, struct.pack(">i", v))
        return _bm(BT_INT64, name, struct.pack(">q", v))
    if isinstance(v, str):
        return _bm(BT_STRING, name, v.encode() + b"\0")
    if isinstance(v, dict):
        return _bm(BT_TABLE, name, b"".join(_enc_value(k, x) for k, x in v.items()))
    if isinstance(v, (list, tuple)):
        return _bm(BT_ARRAY, name, b"".join(_enc_value("", x) for x in v))
    raise ValueError("blobmsg: cannot encode %r" % type(v))


def blobmsg_encode(d):
    """a dict as the blobmsg table's CONTENT (the attributes, no outer table header)"""
    return b"".join(_enc_value(k, v) for k, v in d.items())


def _dec_value(typ, v, raw=False):
    if typ == BT_STRING:
        s = v.split(b"\0")[0]
        return s if raw else s.decode("utf-8", "replace")
    if typ == BT_INT32:
        return struct.unpack(">i", v[:4])[0]
    if typ == BT_INT64:
        return struct.unpack(">q", v[:8])[0]
    if typ == BT_INT16:
        return struct.unpack(">h", v[:2])[0]
    if typ == BT_INT8:
        return bool(v[0]) if v else False
    if typ == BT_DOUBLE:
        return struct.unpack(">d", v[:8])[0]
    if typ == BT_TABLE:
        return blobmsg_decode(v, raw)
    if typ == BT_ARRAY:
        return [x for _n, x in _dec_list(v, raw)]
    return None


def _dec_list(buf, raw=False):
    out = []
    for typ, ext, p in _attrs(buf):
        if not ext or len(p) < 3:
            continue
        nl, = struct.unpack(">H", p[:2])
        name = p[2:2 + nl].decode("utf-8", "replace")
        hl = (2 + nl + 1 + 3) & ~3
        out.append((name, _dec_value(typ, p[hl:], raw)))
    return out


def blobmsg_decode(buf, raw=False):
    """a blobmsg table's CONTENT as a dict, in wire order (a repeated name keeps the last); raw: strings as bytes"""
    return dict(_dec_list(buf, raw))


class Client:
    def __init__(self, sock_path, timeout=120.0):
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        cwd = os.getcwd()
        os.chdir(os.path.dirname(sock_path))          # sun_path is 108 bytes: connect by a relative name
        try:
            self.s.connect(os.path.basename(sock_path))
        finally:
            os.chdir(cwd)
        self.s.settimeout(timeout)
        self.buf = b""
        self.seq = 0
        self.ids = {}
        self.pending = []                                 # notifications received meanwhile: (type, dict, objid)
        t, _sq, peer, _a = self._recv()
        if t != UM_HELLO:
            raise OSError("no ubus HELLO")
        self.peer = peer
        self.sub_obj = None

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass

    def _send(self, typ, peer, blob, seq=None):
        if seq is None:
            self.seq = (self.seq + 1) & 0xffff
            seq = self.seq
        self.s.sendall(struct.pack(">BBHI", 0, typ, seq, peer) + _attr(0, blob))
        return seq

    def _recv(self):
        while True:
            if len(self.buf) >= 12:
                n = struct.unpack(">I", self.buf[8:12])[0] & 0xffffff
                if len(self.buf) >= 8 + n:
                    m, self.buf = self.buf[:8 + n], self.buf[8 + n:]
                    _v, t, sq, peer = struct.unpack(">BBHI", m[:8])
                    return t, sq, peer, _attrs(m[12:8 + n])
            x = self.s.recv(1 << 20)
            if not x:
                raise OSError("ubusd closed the connection")
            self.buf += x

    def _note(self, t, sq, peer, attrs):
        """an INVOKE to our subscriber object = a notification; anything else unrelated is dropped"""
        if t == UM_INVOKE and self.sub_obj is not None:
            a = {aid: p for aid, _e, p in attrs}
            meth = a.get(UA_METHOD, b"").split(b"\0")[0].decode()
            data = blobmsg_decode(a[UA_DATA]) if UA_DATA in a else {}
            self.pending.append((meth, data, time.monotonic()))
            if UA_NO_REPLY not in a:
                self._send(UM_STATUS, peer, _attr(UA_STATUS, struct.pack(">I", 0)) +
                           _attr(UA_OBJID, struct.pack(">I", self.sub_obj)), seq=sq)

    def _wait(self, seq):
        """the DATA messages and the STATUS of request seq"""
        datas = []
        while True:
            t, sq, peer, attrs = self._recv()
            if sq != seq or t not in (UM_DATA, UM_STATUS):
                self._note(t, sq, peer, attrs)
                continue
            if t == UM_DATA:
                datas.append(attrs)
                continue
            st = 0
            for aid, _e, p in attrs:
                if aid == UA_STATUS:
                    st = struct.unpack(">I", p[:4])[0]
            return st, datas

    def lookup(self, path):
        if path in self.ids:
            return self.ids[path]
        seq = self._send(UM_LOOKUP, 0, _attr(UA_OBJPATH, path.encode() + b"\0"))
        st, datas = self._wait(seq)
        for attrs in datas:
            a = {aid: p for aid, _e, p in attrs}
            if UA_OBJID in a:
                self.ids[path] = struct.unpack(">I", a[UA_OBJID][:4])[0]
        if path not in self.ids:
            raise KeyError("ubus object %s not found (status %d)" % (path, st))
        return self.ids[path]

    def methods(self, path):
        """W914: the method names ubusd lists for the object path (its LOOKUP signature), [] when there is no such object"""
        seq = self._send(UM_LOOKUP, 0, _attr(UA_OBJPATH, path.encode() + b"\0"))
        _st, datas = self._wait(seq)
        for attrs in datas:
            a = {aid: p for aid, _e, p in attrs}
            if UA_SIGNATURE in a:
                return [name for name, _v in _dec_list(a[UA_SIGNATURE])]
        return []

    def call(self, path, method, data=None, timeout=None, raw=False):
        """(status, reply dict or None) — the FIRST data message, as ucode's ubus.call keeps (DESIGN_N1 §2.7); raw: its strings
        as bytes"""
        oid = self.lookup(path)
        old = self.s.gettimeout()
        if timeout:
            self.s.settimeout(timeout)
        try:
            seq = self._send(UM_INVOKE, oid, _attr(UA_OBJID, struct.pack(">I", oid)) +
                             _attr(UA_METHOD, method.encode() + b"\0") + _attr(UA_DATA, blobmsg_encode(data or {})))
            st, datas = self._wait(seq)
        finally:
            self.s.settimeout(old)
        reply = None
        for attrs in datas[:1]:
            a = {aid: p for aid, _e, p in attrs}
            if UA_DATA in a:
                reply = blobmsg_decode(a[UA_DATA], raw)
        return st, reply

    def call_raw_size(self, path, method, data=None):
        """(status, reply dict, bytes of the reply's data attribute) — for the page-size checks"""
        oid = self.lookup(path)
        seq = self._send(UM_INVOKE, oid, _attr(UA_OBJID, struct.pack(">I", oid)) +
                         _attr(UA_METHOD, method.encode() + b"\0") + _attr(UA_DATA, blobmsg_encode(data or {})))
        st, datas = self._wait(seq)
        for attrs in datas[:1]:
            a = {aid: p for aid, _e, p in attrs}
            if UA_DATA in a:
                return st, blobmsg_decode(a[UA_DATA]), len(a[UA_DATA])
        return st, None, 0

    def subscribe(self, path):
        """our own (anonymous) object, then SUBSCRIBE to path: its notifications arrive as INVOKEs (events())"""
        if self.sub_obj is None:
            seq = self._send(UM_ADD_OBJECT, 0, b"")
            st, datas = self._wait(seq)
            for attrs in datas:
                a = {aid: p for aid, _e, p in attrs}
                if UA_OBJID in a:
                    self.sub_obj = struct.unpack(">I", a[UA_OBJID][:4])[0]
            if self.sub_obj is None:
                raise OSError("ubusd refused a subscriber object (status %d)" % st)
        tid = self.lookup(path)
        seq = self._send(UM_SUBSCRIBE, 0, _attr(UA_OBJID, struct.pack(">I", self.sub_obj)) +
                         _attr(UA_TARGET, struct.pack(">I", tid)))
        st, _ = self._wait(seq)
        if st:
            raise OSError("subscribe %s: status %d" % (path, st))

    def publish(self, path):
        """TASKS #632 N2.7 (W828): add an OBJECT named path (no methods: an empty signature) — what omcid's ubus object looks like
        to a subscriber; returns its id. A test plays omcid's events through notify(); the object goes when the socket closes"""
        seq = self._send(UM_ADD_OBJECT, 0, _attr(UA_OBJPATH, path.encode() + b"\0") + _attr(UA_SIGNATURE, b""))
        st, datas = self._wait(seq)
        oid = None
        for attrs in datas:
            a = {aid: p for aid, _e, p in attrs}
            if UA_OBJID in a:
                oid = struct.unpack(">I", a[UA_OBJID][:4])[0]
        if oid is None:
            raise OSError("ubusd refused object %s (status %d)" % (path, st))
        self.ids[path] = oid
        return oid

    def notify(self, oid, typ, data):
        """a notification of our object oid to its subscribers, no reply wanted (libubus ubus_notify with timeout -1, as omcid
        sends its events: UBUS_ATTR_NO_REPLY)"""
        self._send(UM_NOTIFY, oid, _attr(UA_OBJID, struct.pack(">I", oid)) + _attr(UA_METHOD, typ.encode() + b"\0") +
                   _attr(UA_NO_REPLY, struct.pack(">B", 1)) + _attr(UA_DATA, blobmsg_encode(data or {})))

    def drain(self):
        """read and drop what ubusd sent us meanwhile (a publisher is told when its subscribers change)"""
        old = self.s.gettimeout()
        try:
            self.s.settimeout(0.001)
            while True:
                try:
                    self._recv()
                except socket.timeout:
                    break
        finally:
            self.s.settimeout(old)

    def events(self, wait=0.0):
        """the notifications received so far (and for `wait` more seconds): [(type, dict, mono time)]"""
        end = time.monotonic() + wait
        old = self.s.gettimeout()
        try:
            while True:
                # drain what the socket holds even with wait 0: a subscriber that only collects between other work must
                # not leave ubusd's per-client queue (1 MiB) to fill and drop (measured: fs_r647 lost its last 212 events)
                left = end - time.monotonic()
                self.s.settimeout(max(left, 0.001))
                try:
                    t, sq, peer, attrs = self._recv()
                except socket.timeout:
                    break
                self._note(t, sq, peer, attrs)
        finally:
            self.s.settimeout(old)
        out, self.pending = self.pending, []
        return out


def selftest():
    cases = [{"a": 1, "b": "x", "c": True, "d": None, "e": [1, "y", False], "f": {"g": -5, "h": 2 ** 40}},
             {}, {"empty": "", "list": [], "t": {}}]
    bad = 0
    for c in cases:
        got = blobmsg_decode(blobmsg_encode(c))
        if got != c:
            print("ubus_wire selftest: FAIL %r -> %r" % (c, got))
            bad += 1
    rawc = {"line": bytes(range(1, 256)) + b"\xff\xfe", "n": 3, "t": {"s": b"\x01\x7f"}}   # W914: bytes, raw both ways
    got = blobmsg_decode(blobmsg_encode(rawc), raw=True)
    if got != rawc:
        print("ubus_wire selftest: FAIL raw %r -> %r" % (rawc, got))
        bad += 1
    print("ubus_wire selftest: %d of %d cases right" % (len(cases) + 1 - bad, len(cases) + 1))
    return 1 if bad else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--selftest", action="store_true")
    x = ap.parse_args()
    sys.exit(selftest() if x.selftest else 2)
