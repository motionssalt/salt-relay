"""TikTok quality patch, method "pce-lfe-tail" v1.

Container-level rewrite. The video track is never touched: its media bytes stay byte-identical.
What changes:
  1. the last four AAC samples of the first audio track are replaced by an in-band Program Config Element
     (two LFE channels) block; sample count, timing and sample rate stay the same;
  2. the MP4 user-data comment "Patched by Compressbase" is added;
  3. the file is laid out as ftyp, moov, ... (fast start) and every chunk offset of every track is remapped.

Honest limit: nothing here guarantees what TikTok does with the file. See METHOD.md.
"""
import struct
from mp4box import (Box, Mp4Error, UnsupportedError, scan_top_level, parse_box_tree, parse_header, walk, make_box)
import aac

METHOD_ID = 'pce-lfe-tail'
METHOD_VERSION = 1
COMMENT = b'Patched by Compressbase'
TAIL_SAMPLES = 4
MIN_AUDIO_SAMPLES = 8
MAX_MOOV = 256 * 1024 * 1024
MAX_SAMPLES = 20 * 1000 * 1000

REJECT_TOP = {b'moof', b'mfra', b'sidx', b'ssix'}
REJECT_ANY = {b'mvex', b'moof', b'sinf', b'schm', b'tenc', b'encv', b'enca', b'pssh', b'senc', b'saio', b'saiz', b'iloc'}


class AlreadyPatched(UnsupportedError):
    pass


def u32(b, o):
    return struct.unpack_from('>I', b, o)[0]


def _table(box, entry_size, head=8, what=''):
    p = box.payload
    if len(p) < head or p[0] != 0:
        raise Mp4Error('invalid %s table header' % what)
    n = u32(p, 4)
    if n > MAX_SAMPLES or len(p) != head + n * entry_size:
        raise Mp4Error('invalid %s table length' % what)
    return n


class Track(object):
    def __init__(self, trak):
        self.trak = trak
        mdia = trak.one(b'mdia', 'trak')
        self.handler = mdia.one(b'hdlr', 'mdia').payload[8:12]
        tk = trak.one(b'tkhd', 'trak').payload
        if len(tk) < 24 or tk[0] not in (0, 1):
            raise Mp4Error('invalid tkhd')
        self.track_id = u32(tk, 12 if tk[0] == 0 else 20)
        md = mdia.one(b'mdhd', 'mdia').payload
        if len(md) < 24 or md[0] not in (0, 1):
            raise Mp4Error('invalid mdhd')
        self.timescale = u32(md, 12 if md[0] == 0 else 20)
        self.minf = mdia.one(b'minf', 'mdia')
        self.stbl = self.minf.one(b'stbl', 'minf')
        self._check_dref()
        self.stsd = self.stbl.one(b'stsd')
        self.stsz = self.stbl.one(b'stsz')
        self.stsc = self.stbl.one(b'stsc')
        self.stts = self.stbl.one(b'stts')
        cands = self.stbl.find(b'stco') + self.stbl.find(b'co64')
        if len(cands) != 1:
            raise UnsupportedError('track %d: expected exactly one chunk offset table' % self.track_id)
        self.stco = cands[0]
        if self.stbl.find(b'stz2'):
            raise UnsupportedError('compact sample sizes (stz2) are not supported')
        self._sizes = None

    def _check_dref(self):
        dref = self.minf.one(b'dinf', 'minf').one(b'dref', 'dinf').payload
        if len(dref) < 8 or u32(dref, 4) < 1:
            raise Mp4Error('invalid dref')
        pos, end = 8, len(dref)
        for _ in range(u32(dref, 4)):
            if end - pos < 12:
                raise Mp4Error('truncated dref entry')
            size, typ = struct.unpack_from('>I4s', dref, pos)
            if size < 12 or pos + size > end:
                raise Mp4Error('invalid dref entry size')
            if typ != b'url ' or not (u32(dref, pos + 8) & 1):
                raise UnsupportedError('track %d refers to external media' % self.track_id)
            pos += size

    # -- tables -----------------------------------------------------------------------------
    def sizes(self):
        if self._sizes is None:
            p = self.stsz.payload
            if len(p) < 12 or p[0] != 0:
                raise Mp4Error('invalid stsz header')
            const, n = u32(p, 4), u32(p, 8)
            if n > MAX_SAMPLES:
                raise UnsupportedError('too many samples')
            if const:
                if len(p) != 12:
                    raise Mp4Error('invalid stsz length')
                self._sizes = [const] * n
            else:
                if len(p) != 12 + 4 * n:
                    raise Mp4Error('invalid stsz length')
                self._sizes = list(struct.unpack_from('>%dI' % n, p, 12))
        return self._sizes

    def chunk_offsets(self):
        wide = self.stco.type == b'co64'
        n = _table(self.stco, 8 if wide else 4, 8, self.stco.type.decode())
        return list(struct.unpack_from('>%d%s' % (n, 'Q' if wide else 'I'), self.stco.payload, 8))

    def stsc_runs(self):
        n = _table(self.stsc, 12, 8, 'stsc')
        return [struct.unpack_from('>III', self.stsc.payload, 8 + 12 * i) for i in range(n)]

    def samples_per_chunk(self, nchunks):
        runs = self.stsc_runs()
        if nchunks == 0:
            if runs:
                raise Mp4Error('stsc has runs but there are no chunks')
            return []
        if not runs or runs[0][0] != 1:
            raise Mp4Error('stsc must start at chunk 1')
        for i, (first, spc, sdi) in enumerate(runs):
            if spc == 0 or sdi == 0 or (i and first <= runs[i - 1][0]) or first > nchunks:
                raise Mp4Error('invalid stsc entry')
        out, r = [], 0
        for c in range(1, nchunks + 1):
            while r + 1 < len(runs) and runs[r + 1][0] <= c:
                r += 1
            out.append(runs[r][1])
        return out

    def chunks(self):
        """[(offset, first_sample, count, length)] for every chunk."""
        sizes = self.sizes()
        offs = self.chunk_offsets()
        spc = self.samples_per_chunk(len(offs))
        if sum(spc) != len(sizes):
            raise Mp4Error('track %d: chunks cover %d samples but stsz has %d' % (self.track_id, sum(spc), len(sizes)))
        out, s = [], 0
        for off, c in zip(offs, spc):
            out.append((off, s, c, sum(sizes[s:s + c])))
            s += c
        return out

    def sample_ranges(self):
        """Yield (offset, size) for every sample in decode order."""
        sizes = self.sizes()
        for off, first, count, _ in self.chunks():
            for i in range(first, first + count):
                yield off, sizes[i]
                off += sizes[i]

    def stts_tail_deltas(self, k):
        p = self.stts.payload
        n = _table(self.stts, 8, 8, 'stts')
        entries = [struct.unpack_from('>II', p, 8 + 8 * i) for i in range(n)]
        total = sum(c for c, _ in entries)
        deltas = []
        for c, d in reversed(entries):
            deltas.extend([d] * min(c, k - len(deltas)))
            if len(deltas) >= k:
                break
        return total, deltas

    def audio_config(self):
        """(sf_index, channels, sample_rate) after strict validation of an unencrypted AAC-LC mp4a entry."""
        p = self.stsd.payload
        if len(p) < 16 or p[0] != 0 or u32(p, 4) != 1:
            raise UnsupportedError('expected exactly one sample description')
        e = p[8:]
        if u32(e, 0) != len(e) or e[4:8] != b'mp4a':
            raise UnsupportedError('audio sample entry is not a plain mp4a entry')
        if len(e) < 36 or struct.unpack_from('>H', e, 16)[0] != 0:
            raise UnsupportedError('expected a version-0 mp4a entry')
        channels = struct.unpack_from('>H', e, 24)[0]
        if channels not in (1, 2):
            raise UnsupportedError('only mono or stereo AAC is supported')
        kids = []
        pos = 36
        while pos < len(e):
            typ, hdr, size = parse_header(e[pos:pos + 32], len(e) - pos)
            kids.append((typ, e[pos + hdr:pos + size]))
            pos += size
        if any(t in (b'wave', b'sinf') for t, _ in kids):
            raise UnsupportedError('unsupported mp4a child box')
        esds = [b for t, b in kids if t == b'esds']
        if len(esds) != 1:
            raise UnsupportedError('expected exactly one esds')
        sfi, chan = aac.parse_asc_lc(aac.parse_esds(esds[0]))
        if chan != channels:
            raise UnsupportedError('mp4a channel count disagrees with the AAC config')
        return sfi, chan, aac.SAMPLE_RATES[sfi]

    def set_offsets(self, offsets):
        biggest = max(offsets) if offsets else 0
        wide = self.stco.type == b'co64' or biggest > 0xFFFFFFFF
        self.stco.type = b'co64' if wide else b'stco'
        body = struct.pack('>II', 0, len(offsets)) + struct.pack('>%d%s' % (len(offsets), 'Q' if wide else 'I'), *offsets)
        self.stco.set_payload(body)


class Mp4File(object):
    def __init__(self, path):
        self.path = path
        with open(path, 'rb') as f:
            f.seek(0, 2)
            self.size = f.tell()
            if self.size < 16:
                raise Mp4Error('file too small')
            self.top = scan_top_level(f, self.size)
            kinds = [b.type for b in self.top]
            bad = [k for k in kinds if k in REJECT_TOP]
            if bad:
                raise UnsupportedError('fragmented / indexed MP4 is not supported (%s)' % bad[0].decode())
            if kinds.count(b'ftyp') != 1 or kinds[0] != b'ftyp':
                raise Mp4Error('expected exactly one ftyp as the first box')
            if kinds.count(b'moov') != 1:
                raise UnsupportedError('expected exactly one moov, found %d' % kinds.count(b'moov'))
            if kinds.count(b'mdat') < 1:
                raise UnsupportedError('no mdat found')
            self.ftyp = self.top[0]
            self.moov_top = [b for b in self.top if b.type == b'moov'][0]
            if self.moov_top.size > MAX_MOOV:
                raise UnsupportedError('moov is too large')
            f.seek(self.moov_top.start)
            moov_bytes = f.read(self.moov_top.size)
        self.moov_bytes = moov_bytes
        self.moov = parse_box_tree(moov_bytes)
        for b in walk(self.moov):
            if b.type in REJECT_ANY:
                raise UnsupportedError('encrypted or fragmented structure present (%s)' % b.type.decode('latin1'))
        self.mdats = [b for b in self.top if b.type == b'mdat']
        self.others = [b for b in self.top if b.type not in (b'ftyp', b'moov')]
        self.tracks = [Track(t) for t in self.moov.find(b'trak')]
        ids = [t.track_id for t in self.tracks]
        if not ids or 0 in ids or len(set(ids)) != len(ids):
            raise Mp4Error('invalid or duplicate track IDs')
        self.video = [t for t in self.tracks if t.handler == b'vide']
        self.audio = [t for t in self.tracks if t.handler == b'soun']

    # -- helpers ----------------------------------------------------------------------------
    def in_mdat(self, start, length):
        for m in self.mdats:
            if start >= m.payload_start and start + length <= m.end:
                return True
        return False

    def check_chunks(self):
        for t in self.tracks:
            for off, _, _, length in t.chunks():
                if not self.in_mdat(off, length):
                    raise Mp4Error('track %d: chunk at %d (%d bytes) lies outside every mdat' % (t.track_id, off, length))

    def read(self, start, length):
        with open(self.path, 'rb') as f:
            f.seek(start)
            data = f.read(length)
        if len(data) != length:
            raise Mp4Error('short read')
        return data

    def existing_comment(self):
        for b in walk(self.moov):
            if b.type == b'\xa9cmt':
                return b.serialize()
        return None


def add_comment(moov, text):
    """Add (or replace) the iTunes-style (c)cmt item in moov/udta/meta/ilst."""
    item = Box(b'\xa9cmt', children=[Box(b'data', payload=struct.pack('>II', 1, 0) + text)])
    udtas = moov.find(b'udta')
    if len(udtas) > 1:
        raise UnsupportedError('more than one udta')
    if udtas:
        udta = udtas[0]
    else:
        udta = Box(b'udta', children=[])
        moov.children.append(udta)
    metas = udta.find(b'meta')
    if len(metas) > 1:
        raise UnsupportedError('more than one meta')
    if metas:
        meta = metas[0]
        if meta.children is None:
            raise UnsupportedError('QuickTime-style meta box is not supported')
        hdlr = meta.find(b'hdlr')
        if len(hdlr) != 1 or hdlr[0].payload[8:12] != b'mdir':
            raise UnsupportedError('existing meta box is not an iTunes-style (mdir) box')
        ilsts = meta.find(b'ilst')
        if len(ilsts) > 1:
            raise UnsupportedError('more than one ilst')
        if ilsts:
            ilst = ilsts[0]
        else:
            ilst = Box(b'ilst', children=[])
            meta.children.append(ilst)
    else:
        hdlr = Box(b'hdlr', payload=struct.pack('>II4s', 0, 0, b'mdir') + bytes(12) + b'\x00')
        ilst = Box(b'ilst', children=[])
        meta = Box(b'meta', children=[hdlr, ilst], prefix=b'\x00\x00\x00\x00')
        udta.children.append(meta)
    ilst.children = [c for c in ilst.children if c.type != b'\xa9cmt'] + [item]


class Plan(object):
    pass


def make_plan(m):
    """Validate the input and decide how to patch it. Raises Mp4Error / UnsupportedError to reject."""
    if len(m.video) != 1:
        raise UnsupportedError('expected exactly one video track, found %d' % len(m.video))
    if not m.audio:
        raise UnsupportedError('no audio track')
    m.check_chunks()
    a = m.audio[0]
    sfi, channels, rate = a.audio_config()
    if a.timescale != rate:
        raise UnsupportedError('audio timescale %d differs from the sample rate %d' % (a.timescale, rate))
    sizes = a.sizes()
    n = len(sizes)
    if n < MIN_AUDIO_SAMPLES:
        raise UnsupportedError('too few audio samples (%d)' % n)
    if any(s == 0 for s in sizes):
        raise UnsupportedError('zero-sized audio sample')
    total, deltas = a.stts_tail_deltas(TAIL_SAMPLES)
    if total != n:
        raise Mp4Error('stts covers %d samples but stsz has %d' % (total, n))
    # deltas[0] is the last sample: the encoder may trim it (a short final frame). The others must be full frames.
    if len(deltas) != TAIL_SAMPLES or deltas[1:] != [1024] * (TAIL_SAMPLES - 1) or not 0 < deltas[0] <= 1024:
        raise UnsupportedError('last audio samples are not 1024-sample frames (stts deltas %s)' % deltas)

    chunks = a.chunks()
    tail, need = [], TAIL_SAMPLES
    for ci in range(len(chunks) - 1, -1, -1):
        off, first, count, _ = chunks[ci]
        for i in range(first + count - 1, first - 1, -1):
            if need == 0:
                break
            o = off + sum(sizes[first:i])
            tail.append((i, o, sizes[i], ci))
            need -= 1
        if need == 0:
            break
    tail.sort()
    if len(tail) != TAIL_SAMPLES or [t[0] for t in tail] != list(range(n - TAIL_SAMPLES, n)):
        raise Mp4Error('could not locate the last audio samples')

    ex = m.existing_comment()
    if ex is not None and COMMENT in ex:
        raise AlreadyPatched('file already carries the patch comment')
    if m.read(tail[-1][1], 1)[0] >> 5 == aac.ID_PCE:
        raise AlreadyPatched('last audio sample already starts with a PCE')

    block = aac.build_pce_block(sfi)
    p = Plan()
    p.audio, p.sfi, p.channels, p.rate = a, sfi, channels, rate
    p.block, p.tail, p.sizes, p.chunks = block, tail, sizes, chunks
    fits = all(t[2] >= len(block) for t in tail)
    if fits:
        for t in m.tracks:
            if t is a:
                continue
            for off, _, _, length in t.chunks():
                for _, to, ts, _ in tail:
                    if to < off + length and off < to + ts:
                        fits = False
    p.mode = 'inplace' if fits else 'append'
    return p


def _copy(src, dst, start, end, patches):
    """Copy src[start:end] to dst, applying (offset, bytes) patches that fall inside."""
    pos = start
    for off, data in patches:
        if off + len(data) <= pos or off >= end:
            continue
        if off < pos or off + len(data) > end:
            raise Mp4Error('patch crosses a copy boundary')
        _stream(src, dst, pos, off)
        dst.write(data)
        pos = off + len(data)
    _stream(src, dst, pos, end)


def _stream(src, dst, start, end):
    src.seek(start)
    left = end - start
    while left > 0:
        buf = src.read(min(left, 1 << 20))
        if not buf:
            raise Mp4Error('unexpected end of file while copying')
        dst.write(buf)
        left -= len(buf)


def patch_file(src_path, dst_path, comment=COMMENT):
    """Patch src_path into dst_path. Returns a dict describing what was done."""
    m = Mp4File(src_path)
    plan = make_plan(m)
    a = plan.audio
    add_comment(m.moov, comment)

    orig_offsets = {t.track_id: t.chunk_offsets() for t in m.tracks}
    append_size = 8 + len(plan.block) * TAIL_SAMPLES if plan.mode == 'append' else 0
    ftyp_size = m.ftyp.size
    for b in m.others:
        if b.size_zero and b.size > 0xFFFFFFFF:
            raise UnsupportedError('size-zero box larger than 4 GiB')

    def build(moov_size):
        starts, pos = {}, ftyp_size + moov_size
        for b in m.others:
            starts[id(b)] = pos
            pos += b.size
        append_start, total = pos, pos + append_size
        if total > 0xFFFFFFFF:
            for b in m.others:
                if b.size_zero:
                    raise UnsupportedError('file would exceed 4 GiB with a size-zero box')

        def remap(o):
            for b in m.others:
                if b.payload_start <= o < b.end:
                    return starts[id(b)] + (o - b.start)
            raise Mp4Error('offset %d is not inside any box' % o)

        for t in m.tracks:
            offs = orig_offsets[t.track_id]
            if t is a and plan.mode == 'append':
                trimmed = []
                for (off, first, count, _), o in zip(plan.chunks, offs):
                    keep = min(count, max(0, len(plan.sizes) - TAIL_SAMPLES - first))
                    if keep:
                        trimmed.append((o, keep))
                runs = []
                for i, (_, cnt) in enumerate(trimmed + [(0, TAIL_SAMPLES)]):
                    if not runs or runs[-1][1] != cnt:
                        runs.append((i + 1, cnt, 1))
                new_offs = [remap(o) for o, _ in trimmed] + [append_start + 8]
                t.set_offsets(new_offs)
                a.stsc.set_payload(struct.pack('>II', 0, len(runs)) + b''.join(struct.pack('>III', *r) for r in runs))
                new_sizes = list(plan.sizes)
                for i in range(len(new_sizes) - TAIL_SAMPLES, len(new_sizes)):
                    new_sizes[i] = len(plan.block)
                a.stsz.set_payload(struct.pack('>III', 0, 0, len(new_sizes)) + struct.pack('>%dI' % len(new_sizes), *new_sizes))
            else:
                t.set_offsets([remap(o) for o in offs])
        data = m.moov.serialize()
        return data, starts, append_start, total

    guess = m.moov_top.size
    for _ in range(8):
        moov_data, starts, append_start, total = build(guess)
        if len(moov_data) == guess:
            break
        guess = len(moov_data)
    else:
        raise Mp4Error('moov size did not converge')

    patches = []
    if plan.mode == 'inplace':
        for _, off, size, _ in plan.tail:
            patches.append((off, plan.block + bytes(size - len(plan.block))))
        patches.sort()

    with open(src_path, 'rb') as src, open(dst_path, 'wb') as dst:
        _stream(src, dst, m.ftyp.start, m.ftyp.end)
        dst.write(moov_data)
        for b in m.others:
            if b.size_zero:
                dst.write(struct.pack('>I', b.size))
                _copy(src, dst, b.start + 4, b.end, patches)
            else:
                _copy(src, dst, b.start, b.end, patches)
        if plan.mode == 'append':
            dst.write(make_box(b'mdat', plan.block * TAIL_SAMPLES))
        written = dst.tell()
    if written != total:
        raise Mp4Error('internal error: wrote %d bytes, expected %d' % (written, total))
    return {
        'method': METHOD_ID, 'method_version': METHOD_VERSION, 'mode': plan.mode,
        'pce_block_hex': plan.block.hex(), 'pce_block_len': len(plan.block),
        'sample_rate': plan.rate, 'channels': plan.channels,
        'audio_samples': len(plan.sizes), 'replaced_samples': [t[0] for t in plan.tail],
        'input_bytes': m.size, 'output_bytes': written,
    }
