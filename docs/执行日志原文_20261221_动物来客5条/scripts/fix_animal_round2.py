#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""动物来客五条 · 首帧候选第二轮：把人数锚前置到 style 之后，i2i 提 denoise，逐格 6 个新 seed。"""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path('D:/video')
CAMP = ROOT / 'stores/顺风顺水休闲洗浴/campaigns/202612_动物来客5条'
PY = sys.executable
CELLS = {
    'ep_01_动物园小猫·隔着栏杆闻到热水': [2, 4],
    'ep_03_丹顶鹤·落进蓝色马赛克': [1, 2, 5],
    'ep_04_土拨鼠·从地洞钻进洗漱区': [1, 2, 5],
}
BOOST_ONE = ('ONLY ONE animal figure in the entire image, no second animal, no duplicate animal, '
             'no people, no humans, no human silhouettes, no reflections of people, '
             'no mirror reflections, no text of any kind, no subtitles, no captions, no lettering, '
             'no watermark, no speech bubbles, no colored text blocks. ')
BOOST_TWO = ('EXACTLY TWO figures in the entire image, no third person, no background humans, '
             'no human silhouettes, no reflections of people, no mirror reflections, '
             'no duplicate animal, no second animal, no text of any kind, no subtitles, '
             'no captions, no lettering, no watermark, no speech bubbles, no colored text blocks. ')


def run(args):
    p = subprocess.run([PY, *[str(a) for a in args]], cwd=ROOT,
                       capture_output=True, text=True, encoding='utf-8', errors='replace')
    if p.returncode != 0:
        print('   [FAIL]', (p.stdout or '')[-300:], (p.stderr or '')[-300:], flush=True)
    return p.returncode == 0


def main():
    sys.path.insert(0, str(ROOT / 'pipeline'))
    from ffmpeg_path import require_ffmpeg
    ffmpeg = require_ffmpeg()
    for ep_name, cells in CELLS.items():
        ep = CAMP / 'episodes' / ep_name
        images = ep / '02_剧情卡/设定图'
        wf_dir = ep / '02_剧情卡/t2i_workflows'
        tasks = {t['cell']: t for t in json.loads((wf_dir / 'comfy_tasks.json').read_text(encoding='utf-8'))}
        picks = []
        print(f'\n===== {ep_name} · 第二轮 =====', flush=True)
        for cell in cells:
            wf_path = Path(tasks[cell]['workflow'])
            wf = json.loads(wf_path.read_text(encoding='utf-8'))
            pos = next(v for v in wf.values() if isinstance(v, dict)
                       and v.get('class_type') == 'CLIPTextEncode'
                       and str(v.get('inputs', {}).get('text', '')).startswith('cinematic'))
            sampler = next(v for v in wf.values() if isinstance(v, dict) and v.get('class_type') == 'KSampler')
            text = pos['inputs']['text']
            m = re.search(r'(Exactly (?:one|two) figures?[^.]*\.)', text)
            anchor = m.group(1) if m else ''
            two = anchor.lower().startswith('exactly two')
            boost = BOOST_TWO if two else BOOST_ONE
            # 前置到 style 之后（" Scene:" 之前），避免长提示词稀释尾部约束
            cut = text.find(' Scene:')
            if cut > 0:
                text = text[:cut].rstrip('. ') + '. ' + boost + (anchor + ' ' if anchor else '') + text[cut + 1:]
            else:
                text = boost + text
            pos['inputs']['text'] = text
            if tasks[cell]['mode'] == 'comfy_i2i':
                sampler['inputs']['denoise'] = 0.78
            base_seed = int(sampler['inputs']['seed'])
            before = set(images.glob(f'cell_{cell:02d}_*.png'))
            cand = wf_dir / f'wf_round2_{cell:02d}_api.json'
            for k in range(1, 7):
                sampler['inputs']['seed'] = base_seed + 1300 + k * 53
                cand.write_text(json.dumps(wf, ensure_ascii=False, indent=2), encoding='utf-8')
                run(['pipeline/bridge.py', 'run', cand, '--out', images, '--timeout', '600'])
            new = sorted(set(images.glob(f'cell_{cell:02d}_*.png')) - before, key=lambda p: p.name)
            print(f'  cell_{cell:02d}: {"2人镜" if two else "单人镜"} 新候选 {len(new)} 张', flush=True)
            picks.extend((cell, p) for p in new)
        cols = 6
        rows = (len(picks) + cols - 1) // cols
        out = ep / '02_剧情卡/候选总览_第二轮.png'
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            for i, (cell, p) in enumerate(picks, 1):
                subprocess.run([ffmpeg, '-y', '-hide_banner', '-loglevel', 'error', '-i', str(p),
                                '-vf', 'scale=216:384:force_original_aspect_ratio=decrease,'
                                       'pad=216:384:(ow-iw)/2:(oh-ih)/2:color=white',
                                '-frames:v', '1', str(tmp / f'tile_{i:02d}.png')], check=True)
            subprocess.run([ffmpeg, '-y', '-hide_banner', '-loglevel', 'error',
                            '-framerate', '1', '-start_number', '1', '-i', str(tmp / 'tile_%02d.png'),
                            '-filter_complex', f'tile={cols}x{rows}:margin=8:padding=8:color=white',
                            '-frames:v', '1', str(out)], check=True)
        listing = ep / '02_剧情卡/候选清单_第二轮.txt'
        listing.write_text('\n'.join(
            f'{i:02d}  cell_{cell:02d}  {p.name}  (第{(i-1) // cols + 1}行 第{(i-1) % cols + 1}列)'
            for i, (cell, p) in enumerate(picks, 1)), encoding='utf-8')
        print(f'  候选总览 -> {out}，清单 -> {listing}', flush=True)


if __name__ == '__main__':
    main()
