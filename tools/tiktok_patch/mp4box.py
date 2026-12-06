"""Small, bounds-checked MP4 (ISO BMFF) box parser and serializer. Standard library only.

Rules: big-endian; 32-bit sizes, 64-bit extended sizes (size == 1) and size-zero (to end of parent);
every read is checked against the length of its parent; unknown boxes are kept byte for byte;
sizes are recalculated when a changed tree is written back.
"""
import struct

MAX_DEPTH = 16


class Mp4Error(Exception):
    """The file is not a well-formed MP4 (or a structure we cannot read safely)."""


class UnsupportedError(Mp4Error):
    """The file is a valid MP4 but outside what the patch supports. The patch is refused, nothing is guessed."""


# Boxes whose payload is a plain list of child boxes.
CONTAINERS = {b'moov', b'trak', b'mdia', b'minf', b'stbl', b'edts', b'dinf', b'udta', b'ilst'}


def parse_header(head, avail):
    """Parse a box header from `head` (>= 32 bytes where available). `avail` = bytes left to the end of the parent.
    Returns (type, header_size, total_size)."""
    if avail < 8 or len(head) < 8:
        raise Mp4Error('truncated box header')
    size, typ = struct.unpack_from('>I4s', head, 0)
    hdr = 8
    if size == 1:
        if avail < 16 or len(head) < 16:
            raise Mp4Error('truncated 64-bit box header')
        size = struct.unpack_from('>Q', head, 8)[0]
        hdr = 16
    elif size == 0:
        size = avail
    if typ == b'uuid':
        hdr += 16
        if avail < hdr or len(head) < hdr:
            raise Mp4Error('truncated uuid box header')
    if size < hdr:
        raise Mp4Error('box size %d smaller than its header (%s)' % (size, typ))
    if size > avail:
        raise Mp4Error('box %r size %d exceeds its parent (%d bytes left)' % (typ, size, avail))
    return typ, hdr, size


class TopBox(object):
    """A top-level box located in the file (not loaded into memory)."""
    __slots__ = ('type', 'start', 'hdr', 'size', 'size_zero')

    def __init__(self, typ, start, hdr, size, size_zero):
        self.type, self.start, self.hdr, self.size, self.size_zero = typ, start, hdr, size, size_zero

    @property
    def end(self):
        return self.start + self.size

    @property
    def payload_start(self):
        return self.start + self.hdr

    def __repr__(self):
        return 'TopBox(%r,@%d,size=%d)' % (self.type, self.start, self.size)


def scan_top_level(f, file_size):
    """Walk the top-level boxes of an open binary file. The boxes must cover the whole file exactly."""
    boxes, pos = [], 0
    while pos < file_size:
        f.seek(pos)
        head = f.read(32)
        typ, hdr, size = parse_header(head, file_size - pos)
        raw_size32 = struct.unpack_from('>I', head, 0)[0]
        boxes.append(TopBox(typ, pos, hdr, size, raw_size32 == 0))
        if len(boxes) > 100000:
            raise Mp4Error('too many top-level boxes')
        pos += size
    if pos != file_size:
        raise Mp4Error('top-level boxes do not cover the file')
    return boxes


class Box(object):
    """A box inside moov, held in memory. Containers have `children`; leaves have `payload`.
    `raw` keeps the original bytes (header included) of an unmodified leaf so it is re-emitted byte for byte."""

    def __init__(self, typ, payload=b'', children=None, raw=None, prefix=b''):
        self.type = typ
        self.payload = payload
        self.children = children
        self.raw = raw
        self.prefix = prefix  # bytes between the header and the children (meta's version/flags)

    def set_payload(self, payload):
        self.payload = payload
        self.raw = None

    def serialize(self):
        if self.children is not None:
            body = self.prefix + b''.join(c.serialize() for c in self.children)
        elif self.raw is not None:
            return self.raw
        else:
            body = self.payload
        return make_box(self.type, body)

    def find(self, typ):
        return [c for c in (self.children or []) if c.type == typ]

    def one(self, typ, what=None):
        found = self.find(typ)
        if len(found) != 1:
            raise UnsupportedError('expected exactly one %s box in %s, found %d' % (typ.decode('latin1'), (what or self.type.decode('latin1')), len(found)))
        return found[0]


def make_box(typ, body):
    size = 8 + len(body)
    if size > 0xFFFFFFFF:
        return struct.pack('>I4sQ', 1, typ, 16 + len(body)) + body
    return struct.pack('>I4s', size, typ) + body


def _is_iso_meta(payload):
    return len(payload) >= 8 and payload[0:4] == b'\x00\x00\x00\x00'


def parse_children(buf, start, end, depth):
    if depth > MAX_DEPTH:
        raise Mp4Error('excessive box nesting')
    out, pos = [], start
    while pos < end:
        typ, hdr, size = parse_header(buf[pos:pos + 32], end - pos)
        raw = bytes(buf[pos:pos + size])
        body_start, body_end = pos + hdr, pos + size
        if typ in CONTAINERS:
            out.append(Box(typ, children=parse_children(buf, body_start, body_end, depth + 1), raw=raw))
        elif typ == b'meta' and _is_iso_meta(buf[body_start:body_end]):
            out.append(Box(typ, children=parse_children(buf, body_start + 4, body_end, depth + 1), raw=raw, prefix=b'\x00\x00\x00\x00'))
        else:
            out.append(Box(typ, payload=bytes(buf[body_start:body_end]), raw=raw))
        pos += size
    return out


def parse_box_tree(buf):
    """Parse one complete box held in memory (moov). Returns the Box."""
    typ, hdr, size = parse_header(buf[:32], len(buf))
    if size != len(buf):
        raise Mp4Error('trailing bytes after box')
    if typ not in CONTAINERS:
        raise Mp4Error('not a container: %r' % typ)
    return Box(typ, children=parse_children(buf, hdr, size, 1), raw=bytes(buf))


def walk(box):
    yield box
    for c in (box.children or []):
        for x in walk(c):
            yield x
