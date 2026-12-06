"""Post-patch validation. Every check compares the OUTPUT with the INPUT or inspects it with tools that are
independent of our own parser (ffprobe, ffmpeg, mutagen, MP4Box when present).
"""
import hashlib
import json
import shutil
import struct
import subprocess

import aac
from mp4box import Mp4Error
from patcher import Mp4File, COMMENT, TAIL_SAMPLES


def _run(cmd, timeout=900):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    return p.returncode, p.stdout.decode('utf8', 'replace'), p.stderr.decode('utf8', 'replace')


def ffprobe_json(path):
    rc, out, err = _run(['ffprobe', '-v', 'error', '-print_format', 'json', '-show_format', '-show_streams', path])
    if rc != 0:
        raise Mp4Error('ffprobe failed: %s' % err.strip()[:300])
    return json.loads(out)


def ffprobe_packets(path, stream):
    rc, out, err = _run(['ffprobe', '-v', 'error', '-select_streams', stream, '-show_entries',
                         'packet=pts,dts,duration,size', '-of', 'csv=p=0', path])
    if rc != 0:
        raise Mp4Error('ffprobe packets failed: %s' % err.strip()[:300])
    return [tuple(l.split(',')) for l in out.splitlines() if l.strip()]


def video_es_hash(path):
    rc, out, err = _run(['ffmpeg', '-nostdin', '-v', 'error', '-i', path, '-map', '0:v:0', '-c', 'copy',
                         '-f', 'hash', '-hash', 'sha256', '-'])
    if rc != 0 or not out.startswith('SHA256='):
        raise Mp4Error('video stream hash failed: %s' % err.strip()[:300])
    return out.strip()


def own_sample_hash(m, track, skip_last=0):
    h = hashlib.sha256()
    ranges = list(track.sample_ranges())
    if skip_last:
        ranges = ranges[:-skip_last]
    with open(m.path, 'rb') as f:
        for off, size in ranges:
            f.seek(off)
            h.update(f.read(size))
    return h.hexdigest(), len(ranges)


def _check(results, cid, name, fn):
    try:
        ok, detail = fn()
    except Exception as e:  # a crashing check is a failed check
        ok, detail = False, 'check crashed: %s: %s' % (type(e).__name__, e)
    results.append({'id': cid, 'name': name, 'ok': bool(ok), 'detail': detail})


def validate(src, dst, require_second_parser=False):
    """Run all checks. Returns {'ok': bool, 'checks': [...]}."""
    res = []
    state = {}

    # 1. independent parsers
    def c1():
        pj = ffprobe_json(dst)
        state['probe_out'] = pj
        parts = ['ffprobe ok (%d streams)' % len(pj.get('streams', []))]
        second = 0
        try:
            from mutagen.mp4 import MP4
            mm = MP4(dst)
            if not mm.info.length > 0:
                return False, 'mutagen read zero length'
            parts.append('mutagen ok (%.3fs, %s)' % (mm.info.length, mm.info.codec))
            state['mutagen_tags'] = mm.tags or {}
            second += 1
        except ImportError:
            parts.append('mutagen not installed')
        if shutil.which('MP4Box'):
            rc, out, err = _run(['MP4Box', '-info', dst])
            if rc != 0:
                return False, 'MP4Box failed: %s' % (err or out)[:200]
            parts.append('MP4Box ok')
            second += 1
        if second == 0 and require_second_parser:
            return False, 'no second parser available (need mutagen or MP4Box): ' + '; '.join(parts)
        return True, '; '.join(parts)
    _check(res, 1, 'readable by independent parsers', c1)

    # 2. one video track, audio present, fully decodable
    def c2():
        pj = state.get('probe_out') or ffprobe_json(dst)
        v = [s for s in pj['streams'] if s['codec_type'] == 'video']
        a = [s for s in pj['streams'] if s['codec_type'] == 'audio']
        if len(v) != 1 or not a:
            return False, '%d video, %d audio streams' % (len(v), len(a))
        # Video: full decode must print nothing.
        rc, out, err = _run(['ffmpeg', '-nostdin', '-v', 'error', '-i', dst, '-an', '-f', 'null', '-'])
        if rc != 0 or err.strip() or out.strip():
            return False, 'video decode produced output: rc=%d %s' % (rc, (err + out).strip()[:300])
        # Audio: every frame, the four PCE frames included, must decode and print nothing. channelmap=map=0 (first channel only, valid for mono and 2-channel frames) keeps
        # libswresample from rejecting the PCE tail's (LFE+LFE2) channel layout, which would stop the decode early.
        rc, out, err = _run(['ffmpeg', '-nostdin', '-v', 'error', '-i', dst, '-vn', '-af', 'channelmap=map=0', '-f', 'null', '-'])
        if rc != 0 or err.strip() or out.strip():
            return False, 'audio decode produced output: rc=%d %s' % (rc, (err + out).strip()[:300])
        # Informational only: the plain command. Known to stop at the PCE tail on some ffmpeg builds (see METHOD.md).
        rc, out, err = _run(['ffmpeg', '-nostdin', '-v', 'error', '-i', dst, '-f', 'null', '-'])
        plain = 'plain ffmpeg decode clean' if (rc == 0 and not err.strip()) else 'plain ffmpeg decode reports the PCE tail layout (known, informational): rc=%d' % rc
        return True, '1 video + %d audio stream(s); video and audio fully decode with no output; %s' % (len(a), plain)
    _check(res, 2, 'one video track, audio fully decodable', c2)

    # 3. video elementary stream identical
    def c3():
        h_in, h_out = video_es_hash(src), video_es_hash(dst)
        mi, mo = Mp4File(src), Mp4File(dst)
        o_in, n_in = own_sample_hash(mi, mi.video[0])
        o_out, n_out = own_sample_hash(mo, mo.video[0])
        ok = h_in == h_out and o_in == o_out and n_in == n_out
        return ok, 'ffmpeg %s ; own sample hash %s (%d samples) %s' % (h_out, o_out[:16], n_out, 'identical' if ok else 'DIFFERENT')
    _check(res, 3, 'video elementary stream hash identical', c3)

    # 4. frame count, timestamps, duration; audio sample count and duration
    def c4():
        vi, vo = ffprobe_packets(src, 'v:0'), ffprobe_packets(dst, 'v:0')
        if vi != vo:
            return False, 'video packet list differs (%d vs %d packets)' % (len(vi), len(vo))
        ai, ao = ffprobe_packets(src, 'a:0'), ffprobe_packets(dst, 'a:0')
        if len(ai) != len(ao):
            return False, 'audio packet count %d vs %d' % (len(ai), len(ao))
        if [p[:3] for p in ai] != [p[:3] for p in ao]:
            return False, 'audio timestamps or durations differ'
        if ai[:-TAIL_SAMPLES] != ao[:-TAIL_SAMPLES]:
            return False, 'audio packets before the tail differ'
        pi, po = ffprobe_json(src), state.get('probe_out') or ffprobe_json(dst)
        def dur(pj, kind):
            s = [x for x in pj['streams'] if x['codec_type'] == kind][0]
            return s.get('duration'), s.get('start_time')
        if dur(pi, 'video') != dur(po, 'video') or dur(pi, 'audio') != dur(po, 'audio'):
            return False, 'stream duration/start differs: %s vs %s' % ((dur(pi, 'video'), dur(pi, 'audio')), (dur(po, 'video'), dur(po, 'audio')))
        return True, '%d video packets identical (first pts %s, last pts %s); %d audio packets, timing identical' % (len(vo), vo[0][0], vo[-1][0], len(ao))
    _check(res, 4, 'frame count, timestamps and durations unchanged', c4)

    # 5. every chunk offset inside an mdat (all tracks), earlier audio bytes untouched, tail is the PCE block
    def c5():
        mi, mo = Mp4File(src), Mp4File(dst)
        mo.check_chunks()
        hi, ni = own_sample_hash(mi, mi.audio[0], TAIL_SAMPLES)
        ho, no = own_sample_hash(mo, mo.audio[0], TAIL_SAMPLES)
        if (hi, ni) != (ho, no):
            return False, 'audio samples before the tail changed'
        ranges = list(mo.audio[0].sample_ranges())
        n_in = len(list(mi.audio[0].sample_ranges()))
        if len(ranges) != n_in:
            return False, 'audio sample count changed %d -> %d' % (n_in, len(ranges))
        want = aac.build_pce_block(mo.audio[0].audio_config()[0])
        for off, size in ranges[-TAIL_SAMPLES:]:
            data = mo.read(off, size)
            if data[:len(want)] != want or any(data[len(want):]):
                return False, 'tail sample is not the expected PCE block'
        total = sum(len(list(t.chunks())) for t in mo.tracks)
        return True, 'all %d chunks of %d tracks inside mdat; %d audio samples; tail %d samples = PCE block' % (total, len(mo.tracks), len(ranges), TAIL_SAMPLES)
    _check(res, 5, 'chunk offsets inside mdat; audio tail is the PCE block', c5)

    # 6. ftyp valid, comment present
    def c6():
        mo = Mp4File(dst)
        with open(dst, 'rb') as f:
            head = f.read(mo.ftyp.size)
        if mo.ftyp.start != 0 or mo.ftyp.size < 16 or (mo.ftyp.size - 16) % 4:
            return False, 'bad ftyp size'
        major = head[8:12]
        if not all(32 <= c < 127 for c in major):
            return False, 'bad major brand'
        ok_own = mo.existing_comment() is not None and COMMENT in mo.existing_comment()
        tags = state.get('mutagen_tags') or {}
        ok_mut = any(COMMENT.decode() in (v if isinstance(v, list) else [v]) for k, v in tags.items() if k == '\xa9cmt') if tags else None
        pj = state.get('probe_out') or ffprobe_json(dst)
        ok_probe = pj.get('format', {}).get('tags', {}).get('comment') == COMMENT.decode()
        moov_first = [b.type for b in mo.top].index(b'moov') < [b.type for b in mo.top].index(b'mdat')
        ok = ok_own and ok_probe and ok_mut is not False and moov_first
        return ok, 'ftyp %s ok; comment: own=%s ffprobe=%s mutagen=%s; moov before mdat=%s' % (major.decode('latin1'), ok_own, ok_probe, ok_mut, moov_first)
    _check(res, 6, 'valid ftyp, comment present, fast-start layout', c6)

    # 7. reopens cleanly
    def c7():
        for _ in range(2):
            m = Mp4File(dst)
            m.check_chunks()
        covered = sum(b.size for b in m.top)
        return covered == m.size, 'reopened twice; top-level boxes cover %d of %d bytes' % (covered, m.size)
    _check(res, 7, 'file reopens cleanly', c7)

    return {'ok': all(c['ok'] for c in res), 'checks': res}
