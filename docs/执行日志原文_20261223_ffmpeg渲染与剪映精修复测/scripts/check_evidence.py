"""一次性复测核对：字幕跨镜、成片哈希、剪映导出状态。仅读，不写入正式目录。"""
import json
import pathlib
import hashlib

BASE = pathlib.Path('pipeline/_work/accept_20261223_103358/isolated')
EPS = [
    BASE / '视频项目/T01_回归样片_WindowsV3_20261223_R1',
    BASE / 'stores/顺风顺水休闲洗浴/campaigns/v3test20/episodes/ep_01_七十分钟，够不够把一天泡掉',
    BASE / 'stores/顺风顺水休闲洗浴/campaigns/v3test20/episodes/ep_05_灯光落在床上的那一秒',
]
for ep in EPS:
    d = ep / '06_剪映工程'
    tl = json.loads((d / 'timeline.json').read_text(encoding='utf-8'))
    req = json.loads((d / 'render/final_request.json').read_text(encoding='utf-8'))['expect']
    r = json.loads((d / 'render/render.json').read_text(encoding='utf-8'))
    print('===', ep.name[:6], '| timeline subs', len(tl['subtitles']),
          '| req subs', len(req['subtitles']), '| tail', req['tail_subtitle']['text'])
    shots = {v['id']: (v['start'], v['end']) for v in tl['video_tracks'] if 'id' in v}
    cross = 0
    for s in tl['subtitles']:
        text = '/'.join(s['lines'])
        if 'shot' not in s:
            print('    tail sub %.3f-%.3f' % (s['start'], s['end']), text)
            continue
        a, b = shots.get(s['shot'], (0, 0))
        flag = 'OK' if a - 0.01 <= s['start'] and s['end'] <= b + 0.16 else 'CROSS'
        cross += flag == 'CROSS'
        print('   ', s['shot'], '%.3f-%.3f' % (s['start'], s['end']),
              'in %.3f-%.3f' % (a, b), flag, text)
    print('    CROSS count', cross)
    for key, name in [('video_sha', 'final.mp4'), ('clean_sha', 'clean.mp4')]:
        h = hashlib.sha256((d / 'render' / name).read_bytes()).hexdigest()
        print('   ', name, 'sha match', h == r[key])
    print('    export-like:', [p.name for p in d.glob('*export*')],
          '| 07_交付 exists', (ep / '07_交付').exists())
