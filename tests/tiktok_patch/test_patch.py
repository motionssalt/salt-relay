import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'tiktok_patch'))

import aac  # noqa: E402
import mp4box  # noqa: E402
import patch as patch_cli  # noqa: E402
import patcher  # noqa: E402
import validate  # noqa: E402
from mp4box import Mp4Error, UnsupportedError  # noqa: E402

HAVE_FFMPEG = shutil.which('ffmpeg') is not None and shutil.which('ffprobe') is not None
REQUIRE_SECOND = os.environ.get('REQUIRE_SECOND_PARSER') == '1'


def rd(path):
    with open(path, 'rb') as f:
        return f.read()


def wr(path, data):
    with open(path, 'wb') as f:
        f.write(data)


def box(typ, body):
    return struct.pack('>I4s', 8 + len(body), typ) + body


class ParserEdgeCases(unittest.TestCase):
    def test_32bit_box(self):
        t, hdr, size = mp4box.parse_header(box(b'free', b'abcd'), 12)
        self.assertEqual((t, hdr, size), (b'free', 8, 12))

    def test_64bit_extended_size(self):
        data = struct.pack('>I4sQ', 1, b'mdat', 16 + 5) + b'hello'
        t, hdr, size = mp4box.parse_header(data, len(data))
        self.assertEqual((t, hdr, size), (b'mdat', 16, 21))

    def test_64bit_size_beyond_parent_rejected(self):
        data = struct.pack('>I4sQ', 1, b'mdat', 1 << 40) + b'x'
        with self.assertRaises(Mp4Error):
            mp4box.parse_header(data, len(data))

    def test_size_zero_extends_to_parent_end(self):
        data = struct.pack('>I4s', 0, b'mdat') + b'0123456789'
        t, hdr, size = mp4box.parse_header(data, len(data))
        self.assertEqual((t, hdr, size), (b'mdat', 8, 18))

    def test_size_smaller_than_header_rejected(self):
        for bad in (struct.pack('>I4s', 4, b'free'), struct.pack('>I4s', 7, b'free')):
            with self.assertRaises(Mp4Error):
                mp4box.parse_header(bad + bytes(8), 16)

    def test_size_past_parent_rejected(self):
        with self.assertRaises(Mp4Error):
            mp4box.parse_header(struct.pack('>I4s', 100, b'free') + bytes(8), 16)

    def test_truncated_headers_rejected(self):
        for avail in (0, 4, 7):
            with self.assertRaises(Mp4Error):
                mp4box.parse_header(bytes(8), avail)
        with self.assertRaises(Mp4Error):  # 64-bit header cut short
            mp4box.parse_header(struct.pack('>I4s', 1, b'mdat') + b'\x00\x00', 10)

    def test_uuid_header_is_24_bytes(self):
        data = struct.pack('>I4s', 24 + 3, b'uuid') + bytes(16) + b'abc'
        self.assertEqual(mp4box.parse_header(data, len(data)), (b'uuid', 24, 27))

    def test_scan_top_level_must_cover_file(self):
        import io
        good = box(b'ftyp', b'isom\x00\x00\x02\x00isom') + box(b'free', b'') + struct.pack('>I4s', 0, b'mdat') + b'zzzz'
        boxes = mp4box.scan_top_level(io.BytesIO(good), len(good))
        self.assertEqual([b.type for b in boxes], [b'ftyp', b'free', b'mdat'])
        self.assertTrue(boxes[2].size_zero)
        self.assertEqual(boxes[2].end, len(good))
        sized = box(b'ftyp', b'isom\x00\x00\x02\x00isom') + box(b'free', b'')
        with self.assertRaises(Mp4Error):
            bad = sized + b'\x00\x00\x00'
            mp4box.scan_top_level(io.BytesIO(bad), len(bad))

    def test_nesting_depth_limit(self):
        data = box(b'free', b'')
        for _ in range(30):
            data = box(b'trak', data)
        with self.assertRaises(Mp4Error):
            mp4box.parse_box_tree(box(b'moov', data))

    def test_unmodified_leaf_is_byte_for_byte_and_container_resizes(self):
        leaf = box(b'zzzz', b'\x01\x02\x03')
        moov = box(b'moov', box(b'trak', leaf))
        tree = mp4box.parse_box_tree(moov)
        self.assertEqual(tree.serialize(), moov)
        tree.children[0].children.append(mp4box.Box(b'free', payload=b'12345678'))
        out = tree.serialize()
        self.assertEqual(struct.unpack('>I', out[:4])[0], len(out))
        self.assertEqual(len(out), len(moov) + 16)
        self.assertIn(leaf, out)

    def test_pce_block_shape(self):
        b48 = aac.build_pce_block(3)
        self.assertEqual(len(b48), 15)
        self.assertEqual(b48[0] >> 5, aac.ID_PCE)
        self.assertEqual(b48.hex(), 'a09800400128006400000350000038')
        self.assertNotEqual(aac.build_pce_block(4), b48)

    def test_asc_parsing(self):
        self.assertEqual(aac.parse_asc_lc(bytes([0x11, 0x90])), (3, 2))
        self.assertEqual(aac.parse_asc_lc(bytes([0x11, 0x90, 0x56, 0xE5, 0x00])), (3, 2))
        self.assertEqual(aac.parse_asc_lc(bytes([0x13, 0x90])), (7, 2))  # 22.05 kHz is fine
        for bad in (bytes([0x29, 0x90]),             # SBR object type (5)
                    bytes([0x11, 0x98]),             # channel config 3
                    bytes([0x11, 0x94]),             # 960-sample frames
                    bytes([0x11, 0x90, 0x56, 0xE5, 0x08]),  # real SBR signalled
                    b'\x11'):
            with self.assertRaises(UnsupportedError):
                aac.parse_asc_lc(bad)


@unittest.skipUnless(HAVE_FFMPEG, 'ffmpeg/ffprobe not installed')
class WithFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix='tp-')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def p(self, name):
        return os.path.join(self.dir, name)

    def make(self, name, audio='sine', channels=2, rate=48000, dur=2, extra=(), size='320x568', fps=30, a_extra=()):
        out = self.p(name)
        cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=%s:rate=%d:duration=%s' % (size, fps, dur)]
        if audio:
            src = 'sine=frequency=440:sample_rate=%d:duration=%s' % (rate, dur) if audio == 'sine' else 'anullsrc=r=%d:cl=%s' % (rate, 'mono' if channels == 1 else 'stereo')
            cmd += ['-f', 'lavfi', '-i', src]
        cmd += ['-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p']
        if audio:
            cmd += ['-c:a', 'aac', '-ac', str(channels)] + list(a_extra)
        cmd += ['-t', str(dur)] + list(extra) + [out]
        subprocess.run(cmd, check=True)
        return out


    def rebuild(self, src, dst, moov_first=True, wide=False, co64=False):
        """Re-lay a generated file out with our parser: moov position, 64-bit mdat header and/or co64 tables."""
        m = patcher.Mp4File(src)
        raw = rd(src)
        mdat = m.mdats[0]
        payload = raw[mdat.payload_start:mdat.end]
        hdr = 16 if wide else 8
        orig = {t.track_id: t.chunk_offsets() for t in m.tracks}
        ftyp = raw[m.ftyp.start:m.ftyp.end]
        moov_size = m.moov_top.size
        for _ in range(6):
            mdat_start = len(ftyp) + (moov_size if moov_first else 0)
            for t in m.tracks:
                if co64:
                    t.stco.type = b'co64'
                t.set_offsets([mdat_start + hdr + (o - mdat.payload_start) for o in orig[t.track_id]])
            moov = m.moov.serialize()
            if len(moov) == moov_size:
                break
            moov_size = len(moov)
        mdat_bytes = struct.pack('>I4sQ', 1, b'mdat', 16 + len(payload)) + payload if wide else box(b'mdat', payload)
        wr(dst, ftyp + (moov + mdat_bytes if moov_first else mdat_bytes + moov))
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', dst, '-f', 'null', '-'], check=True)
        return dst

    def patch_ok(self, src, name='out.mp4'):
        dst = self.p(name)
        if os.path.exists(dst):
            os.remove(dst)
        info = patcher.patch_file(src, dst)
        rep = validate.validate(src, dst, require_second_parser=REQUIRE_SECOND)
        failed = [c for c in rep['checks'] if not c['ok']]
        self.assertEqual(failed, [], failed)
        return info, dst

    # --- successful patches -------------------------------------------------
    def test_stereo_faststart_inplace(self):
        src = self.make('a.mp4', extra=['-movflags', '+faststart'])
        info, dst = self.patch_ok(src)
        self.assertEqual(info['mode'], 'inplace')
        self.assertEqual(info['pce_block_hex'], 'a09800400128006400000350000038')

    def test_moov_at_end_is_moved_to_front(self):
        base = self.make('b0.mp4', extra=['-movflags', '+faststart'])
        src = self.rebuild(base, self.p('b.mp4'), moov_first=False)
        kinds = [b.type for b in patcher.Mp4File(src).top]
        self.assertGreater(kinds.index(b'moov'), kinds.index(b'mdat'))
        info, dst = self.patch_ok(src, 'b_out.mp4')
        kinds = [b.type for b in patcher.Mp4File(dst).top]
        self.assertEqual(kinds[0], b'ftyp')
        self.assertLess(kinds.index(b'moov'), kinds.index(b'mdat'))

    def test_mono_44100(self):
        src = self.make('c.mp4', channels=1, rate=44100, extra=['-movflags', '+faststart'])
        info, _ = self.patch_ok(src, 'c_out.mp4')
        self.assertEqual((info['channels'], info['sample_rate']), (1, 44100))
        self.assertEqual(info['pce_block_hex'][:6], 'a0a000')  # sampling index 4

    def test_append_path_when_samples_are_tiny(self):
        src = self.make('d.mp4', audio='silence', channels=1, a_extra=['-b:a', '8k'], extra=['-movflags', '+faststart'])
        self.assertLess(min(patcher.Mp4File(src).audio[0].sizes()), 15)
        info, dst = self.patch_ok(src, 'd_out.mp4')
        self.assertEqual(info['mode'], 'append')
        kinds = [b.type for b in patcher.Mp4File(dst).top]
        self.assertEqual(kinds[-1], b'mdat')
        self.assertEqual(kinds.count(b'mdat'), 2)

    def test_append_path_with_moov_at_end(self):
        base = self.make('d2a.mp4', audio='silence', channels=1, a_extra=['-b:a', '8k'], extra=['-movflags', '+faststart'])
        src = self.rebuild(base, self.p('d2.mp4'), moov_first=False)
        info, dst = self.patch_ok(src, 'd2_out.mp4')
        self.assertEqual(info['mode'], 'append')

    def test_size_zero_trailing_mdat(self):
        src = self.make('e.mp4', extra=['-movflags', '+faststart'])
        m = patcher.Mp4File(src)
        last = m.top[-1]
        self.assertEqual(last.type, b'mdat')
        data = bytearray(rd(src))
        data[last.start:last.start + 4] = b'\x00\x00\x00\x00'
        zero = self.p('e_zero.mp4')
        wr(zero, bytes(data))
        self.assertTrue(patcher.Mp4File(zero).top[-1].size_zero)
        _, dst = self.patch_ok(zero, 'e_out.mp4')
        self.assertFalse(patcher.Mp4File(dst).top[-1].size_zero)

    def test_co64_input_and_64bit_mdat_header(self):
        base = self.make('f0.mp4', extra=['-movflags', '+faststart'])
        wide = self.rebuild(base, self.p('f_wide.mp4'), wide=True, co64=True)
        mw = patcher.Mp4File(wide)
        self.assertEqual(mw.audio[0].stco.type, b'co64')
        self.assertEqual(mw.video[0].stco.type, b'co64')
        self.assertEqual(mw.mdats[0].hdr, 16)
        _, dst = self.patch_ok(wide, 'f_out.mp4')
        md = patcher.Mp4File(dst)
        self.assertEqual(md.audio[0].stco.type, b'co64')
        self.assertEqual(md.mdats[0].hdr, 16)  # the 64-bit header is carried over untouched

    def test_append_path_with_co64_and_moov_at_end(self):
        base = self.make('f2a.mp4', audio='silence', channels=1, a_extra=['-b:a', '8k'], extra=['-movflags', '+faststart'])
        src = self.rebuild(base, self.p('f2.mp4'), moov_first=False, wide=True, co64=True)
        info, dst = self.patch_ok(src, 'f2_out.mp4')
        self.assertEqual(info['mode'], 'append')

    def test_unknown_boxes_are_preserved_byte_for_byte(self):
        src = self.make('g.mp4', extra=['-movflags', '+faststart'])
        m = patcher.Mp4File(src)
        raw = rd(src)
        mdat = [b for b in m.top if b.type == b'mdat'][0]
        extra_a = box(b'free', b'\x00' * 11)
        extra_b = box(b'zzzz', bytes(range(40)))
        extra_c = struct.pack('>I4sQ', 1, b'wide', 16 + 7) + b'7bytes!'
        extra_d = struct.pack('>I4s', 24 + 5, b'uuid') + bytes(range(16)) + b'uuid!'
        shift = len(extra_a) + len(extra_b)
        for t in m.tracks:
            offs = t.chunk_offsets()
            t.set_offsets([o + shift for o in offs])
        moov = m.moov.serialize()
        self.assertEqual(len(moov), m.moov_top.size)
        out = raw[:m.moov_top.start] + moov + extra_a + extra_b + raw[m.moov_top.end:mdat.end] + extra_c + extra_d
        src2 = self.p('g2.mp4')
        wr(src2, out)
        _, dst = self.patch_ok(src2, 'g_out.mp4')
        data = rd(dst)
        for blob in (extra_a, extra_b, extra_c, extra_d):
            self.assertIn(blob, data)

    def test_existing_ilst_is_merged_not_duplicated(self):
        src = self.make('h.mp4', extra=['-movflags', '+faststart', '-metadata', 'title=Keep Me'])
        info, dst = self.patch_ok(src, 'h_out.mp4')
        probe = validate.ffprobe_json(dst)
        tags = probe['format']['tags']
        self.assertEqual(tags['title'], 'Keep Me')
        self.assertEqual(tags['comment'], 'Patched by Compressbase')
        with open(dst, 'rb') as f:
            self.assertEqual(f.read().count(b'\xa9cmt'), 1)

    # --- rejections ---------------------------------------------------------
    def test_reject_fragmented(self):
        src = self.make('frag.mp4', extra=['-movflags', 'frag_keyframe+empty_moov'])
        with self.assertRaises(UnsupportedError):
            patcher.patch_file(src, self.p('x.mp4'))

    def test_reject_encrypted(self):
        src = self.make('enc.mp4', extra=['-encryption_scheme', 'cenc-aes-ctr', '-encryption_key', '76a6c65c5ea762046bd749a2e632ccbb',
                                          '-encryption_kid', 'a7e61c373e219033c21091fa607bf3b8'])
        with self.assertRaises(UnsupportedError):
            patcher.patch_file(src, self.p('x.mp4'))

    def test_reject_synthetic_fragment_and_encryption_boxes(self):
        src = self.make('s.mp4', extra=['-movflags', '+faststart'])
        raw = rd(src)
        for typ in (b'moof', b'mfra', b'sidx', b'ssix'):
            bad = self.p('bad_%s.mp4' % typ.decode())
            wr(bad, raw + box(typ, b'\x00' * 8))
            with self.assertRaises(UnsupportedError):
                patcher.Mp4File(bad)

    def test_reject_two_moov(self):
        src = self.make('m2.mp4', extra=['-movflags', '+faststart'])
        m = patcher.Mp4File(src)
        raw = rd(src)
        bad = self.p('m2_bad.mp4')
        wr(bad, raw + raw[m.moov_top.start:m.moov_top.end])
        with self.assertRaises(UnsupportedError):
            patcher.Mp4File(bad)

    def test_reject_no_audio_and_video_only(self):
        src = self.make('na.mp4', audio=None, extra=['-movflags', '+faststart'])
        with self.assertRaises(UnsupportedError):
            patcher.patch_file(src, self.p('x.mp4'))

    def test_reject_too_few_audio_samples(self):
        src = self.make('few.mp4', dur=0.1, extra=['-movflags', '+faststart'])
        with self.assertRaises(UnsupportedError):
            patcher.patch_file(src, self.p('x.mp4'))

    def test_reject_non_aac_audio(self):
        out = self.p('mp3.mp4')
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=320x240:rate=30:duration=2',
                        '-f', 'lavfi', '-i', 'sine=duration=2', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'libmp3lame',
                        '-movflags', '+faststart', out], check=True)
        with self.assertRaises(UnsupportedError):
            patcher.patch_file(out, self.p('x.mp4'))

    def test_reject_truncated_and_garbage(self):
        src = self.make('t.mp4', extra=['-movflags', '+faststart'])
        raw = rd(src)
        cut = self.p('cut.mp4')
        wr(cut, raw[:len(raw) // 2])
        with self.assertRaises(Mp4Error):
            patcher.Mp4File(cut)
        junk = self.p('junk.mp4')
        wr(junk, os.urandom(4096))
        with self.assertRaises(Mp4Error):
            patcher.Mp4File(junk)

    def test_already_patched_is_refused(self):
        src = self.make('ap.mp4', extra=['-movflags', '+faststart'])
        _, dst = self.patch_ok(src, 'ap_out.mp4')
        with self.assertRaises(patcher.AlreadyPatched):
            patcher.patch_file(dst, self.p('again.mp4'))

    # --- validators really catch damage -------------------------------------
    def test_validator_detects_changed_video_byte(self):
        src = self.make('v.mp4', extra=['-movflags', '+faststart'])
        _, dst = self.patch_ok(src, 'v_out.mp4')
        m = patcher.Mp4File(dst)
        off, size = list(m.video[0].sample_ranges())[3]
        data = bytearray(rd(dst))
        data[off + size // 2] ^= 0xFF
        bad = self.p('v_bad.mp4')
        wr(bad, bytes(data))
        rep = validate.validate(src, bad)
        self.assertFalse(rep['ok'])
        self.assertIn(3, [c['id'] for c in rep['checks'] if not c['ok']])

    def test_validator_detects_offset_outside_mdat(self):
        src = self.make('o.mp4', extra=['-movflags', '+faststart'])
        _, dst = self.patch_ok(src, 'o_out.mp4')
        m = patcher.Mp4File(dst)
        t = m.audio[0]
        offs = t.chunk_offsets()
        offs[-1] += 10 ** 6
        t.set_offsets(offs)
        moov = m.moov.serialize()
        raw = rd(dst)
        bad = self.p('o_bad.mp4')
        wr(bad, raw[:m.moov_top.start] + moov + raw[m.moov_top.end:])
        rep = validate.validate(src, bad)
        self.assertFalse(rep['ok'])

    # --- CLI ----------------------------------------------------------------
    def test_cli_success_and_report(self):
        src = self.make('cli.mp4', extra=['-movflags', '+faststart'])
        dst = self.p('cli_out.mp4')
        rep = self.p('cli_report.json')
        code = patch_cli.main(['patch.py', src, dst, '--report', rep, '--require-second-parser'] if REQUIRE_SECOND else ['patch.py', src, dst, '--report', rep])
        self.assertEqual(code, 0)
        self.assertTrue(os.path.exists(dst) and os.path.exists(rep))
        self.assertFalse(os.path.exists(dst + '.partial'))

    def test_cli_reject_leaves_no_output(self):
        src = self.make('cli_frag.mp4', extra=['-movflags', 'frag_keyframe+empty_moov'])
        dst = self.p('cli_frag_out.mp4')
        self.assertEqual(patch_cli.main(['patch.py', src, dst]), 3)
        self.assertFalse(os.path.exists(dst))
        self.assertFalse(os.path.exists(dst + '.partial'))

    def test_cli_validation_failure_leaves_no_output(self):
        src = self.make('cli_vf.mp4', extra=['-movflags', '+faststart'])
        dst = self.p('cli_vf_out.mp4')
        real = validate.validate
        validate.validate = lambda *a, **k: {'ok': False, 'checks': [{'id': 9, 'name': 'forced', 'ok': False, 'detail': 'forced failure'}]}
        try:
            self.assertEqual(patch_cli.main(['patch.py', src, dst]), 4)
        finally:
            validate.validate = real
        self.assertFalse(os.path.exists(dst))
        self.assertFalse(os.path.exists(dst + '.partial'))


if __name__ == '__main__':
    unittest.main()
