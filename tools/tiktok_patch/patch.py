#!/usr/bin/env python3
"""TikTok quality patch CLI.

    python3 patch.py input.mp4 output.mp4 [--report report.json] [--require-second-parser] [--no-validate]

Exit codes: 0 patched and validated; 3 input rejected (unsupported / malformed); 4 validation failed
(no output file is left behind); 1 unexpected error; 2 usage.
Standard library only (mutagen is used as an optional second parser when installed). No network access.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mp4box import Mp4Error, UnsupportedError  # noqa: E402
import patcher  # noqa: E402
import validate  # noqa: E402


def main(argv):
    args = [a for a in argv[1:] if not a.startswith('--')]
    flags = [a for a in argv[1:] if a.startswith('--')]
    report_path = None
    if '--report' in argv:
        i = argv.index('--report')
        report_path = argv[i + 1]
        args = [a for a in args if a != report_path]
    if len(args) != 2:
        print(__doc__)
        return 2
    src, dst = args
    tmp = dst + '.partial'
    report = {'input': os.path.basename(src), 'method': patcher.METHOD_ID, 'method_version': patcher.METHOD_VERSION}
    code = 0
    try:
        info = patcher.patch_file(src, tmp)
        report.update(info)
        if '--no-validate' not in flags:
            v = validate.validate(src, tmp, require_second_parser='--require-second-parser' in flags)
            report['validation'] = v
            if not v['ok']:
                failed = [c for c in v['checks'] if not c['ok']]
                report['status'] = 'validation_failed'
                report['error'] = '; '.join('check %d: %s' % (c['id'], c['detail']) for c in failed)
                code = 4
        if code == 0:
            os.replace(tmp, dst)
            report['status'] = 'patched'
    except (UnsupportedError, Mp4Error) as e:
        report['status'] = 'rejected'
        report['error'] = '%s: %s' % (type(e).__name__, e)
        code = 3
    except Exception as e:  # never leave a half-written file behind
        report['status'] = 'error'
        report['error'] = '%s: %s' % (type(e).__name__, e)
        code = 1
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    if code != 0 and os.path.exists(dst):
        os.remove(dst)
    text = json.dumps(report, indent=2)
    if report_path:
        with open(report_path, 'w') as f:
            f.write(text)
    print(text)
    return code


if __name__ == '__main__':
    sys.exit(main(sys.argv))
