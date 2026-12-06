#!/usr/bin/env python3
"""Independent re-check of dry-run artifacts: python3 verify_dryrun.py dryrun-out [report.md]

For each <base>.selected.mp4 / <base>.clean.mp4 pair: ffprobe summary of both, SHA-256 of the video
elementary stream, and (when the selected file differs from the clean one) the full F2 validation.
Exit 1 if any patched file fails. Fallback / off pairs are reported as such, never counted as patched.
"""
import glob
import hashlib
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import validate  # noqa: E402


def summary(path):
    d = validate.ffprobe_json(path)
    v = next(s for s in d['streams'] if s['codec_type'] == 'video')
    a = next((s for s in d['streams'] if s['codec_type'] == 'audio'), {})
    return '%sx%s r=%s avg=%s %s/%s %s %s/%s %sch %sHz dur=%.3fs' % (
        v['width'], v['height'], v['r_frame_rate'], v['avg_frame_rate'], v['codec_name'], v.get('profile'), v['pix_fmt'],
        a.get('codec_name'), a.get('profile'), a.get('channels'), a.get('sample_rate'), float(d['format']['duration']))


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def main(argv):
    d = argv[1]
    out = ['## Dry-run artifact verification', '']
    states = {}
    try:
        for r in json.load(open(os.path.join(d, 'summary.json'))):
            states[r['file'].replace('.mp4', '')] = r['patch']
    except Exception as e:  # summary.json is written by the runner
        out.append('- WARNING: summary.json unreadable (%s)' % e)
    bad = 0
    patched_count = 0
    for sel in sorted(glob.glob(os.path.join(d, '*.selected.mp4'))):
        clean = sel.replace('.selected.mp4', '.clean.mp4')
        name = os.path.basename(sel)
        out.append('### %s' % name)
        out.append('- clean:    `%s` (%d bytes)' % (summary(clean), os.path.getsize(clean)))
        out.append('- selected: `%s` (%d bytes)' % (summary(sel), os.path.getsize(sel)))
        same = sha(sel) == sha(clean)
        state = states.get(name.replace('.selected.mp4', ''))
        out.append('- runner state: %s' % state)
        if state == 'on' and same:
            out.append('- FAIL: runner says patched but selected == clean'); bad += 1
        if state in ('off', 'fallback') and not same:
            out.append('- FAIL: runner says %s but selected differs from clean' % state); bad += 1
        if same:
            out.append('- selected is byte-identical to clean: patch was OFF or FELL BACK (not a patched sample)')
        else:
            patched_count += 1
            v = validate.validate(clean, sel, require_second_parser=os.environ.get('REQUIRE_SECOND_PARSER') == '1')
            out.append('- video ES hash clean:    `%s`' % validate.video_es_hash(clean))
            out.append('- video ES hash selected: `%s`' % validate.video_es_hash(sel))
            for c in v['checks']:
                out.append('  - check %s %s: %s %s' % (c['id'], c['name'], 'PASS' if c['ok'] else 'FAIL', c['detail']))
            if not v['ok']:
                bad += 1
            p = subprocess.run(['ffmpeg', '-v', 'error', '-i', sel, '-f', 'null', '-'], capture_output=True, text=True)
            out.append('- plain `ffmpeg -v error -i selected -f null -` (informational, known to object to the tail frames): rc=%d %s' % (p.returncode, (p.stderr or '').strip().splitlines()[:1]))
        out.append('')
    out.append('patched samples: %d, failures: %d' % (patched_count, bad))
    text = '\n'.join(out) + '\n'
    print(text)
    if len(argv) > 2:
        open(argv[2], 'w').write(text)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        open(os.environ['GITHUB_STEP_SUMMARY'], 'a').write(text)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
