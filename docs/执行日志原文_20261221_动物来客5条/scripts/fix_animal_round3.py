#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""动物来客五条 · 首帧候选第三轮：极简纯净正向（禁词只留 negative）+ i2i denoise 0.85。"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path('D:/video')
CAMP = ROOT / 'stores/顺风顺水休闲洗浴/campaigns/202612_动物来客5条'
PY = sys.executable

PROMPTS = {
    ('ep_01_动物园小猫·隔着栏杆闻到热水', 4):
        'cinematic realistic photo, vertical 9:16 composition, warm amber bathhouse front desk with pale wood lattice ceiling and plain beige stone counter, one silver tabby cat with large amber eyes and a single striped tail sitting on the counter at left, one young Chinese front desk attendant in a dark charcoal short-sleeve uniform at right, both looking at each other, soft warm light, shallow depth of field, gentle film grain, clean blank wall behind',
    ('ep_03_丹顶鹤·落进蓝色马赛克', 1):
        'cinematic realistic photo, vertical 9:16 composition, one single red-crowned crane gliding alone through soft pale clouds in a wide cool early morning sky, bright red crown, clean white plumage, black wing tips, long slender neck and long black legs, calm elegant motion, gentle film grain',
    ('ep_03_丹顶鹤·落进蓝色马赛克', 2):
        'cinematic realistic photo, vertical 9:16 composition, one single red-crowned crane standing alone quietly before an ink landscape feature wall in a calm bathhouse lounge, dark reclining chairs with pale cushions at the side, warm wood lattice ceiling, bright red crown and long neck clearly visible, warm soft light, gentle film grain',
    ('ep_03_丹顶鹤·落进蓝色马赛克', 5):
        'cinematic realistic photo, vertical 9:16 composition, one single red-crowned crane standing alone at the edge of a blue mosaic pool with soft steam rising, bright red crown and folded white wings with black tips, pale tiled wall and warm downlights, quiet still water, gentle film grain',
    ('ep_04_土拨鼠·从地洞钻进洗漱区', 1):
        'cinematic realistic photo, vertical 9:16 composition, one single chestnut-brown groundhog poking his head and shoulders out of a small round burrow hole in a low grassy earth bank at soft morning light, buff muzzle, round ears and small front paws on the soil rim, loose brown soil and short green grass, gentle film grain',
    ('ep_04_土拨鼠·从地洞钻进洗漱区', 2):
        'cinematic realistic photo, vertical 9:16 composition, one single chestnut-brown groundhog waddling on short green grass beside a clean pale path at soft morning light, sturdy forepaws, buff muzzle, one short bushy brown tail, loose soil dust behind him, gentle film grain',
    ('ep_04_土拨鼠·从地洞钻进洗漱区', 5):
        'cinematic realistic photo, vertical 9:16 composition, one single chestnut-brown groundhog sitting up before a square vanity mirror in a clean pale grooming area, light wood cabinets and grey double-basin vanity, freshly fluffed fur, small front paws on the vanity edge, warm pale light, gentle film grain',
}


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
    eps = {}
    for (ep_name, cell), prompt in PROMPTS.items():
        eps.setdefault(ep_name, []).append((cell, prompt))
    for ep_name, specs in eps.items():
        ep = CAMP / 'episodes' / ep_name
        images = ep / '02_剧情卡/设定图'
        wf_dir = ep / '02_剧情卡/t2i_workflows'
        tasks = {t['cell']: t for t in json.loads((wf_dir / 'comfy_tasks.json').read_text(encoding='utf-8'))}
        picks = []
        print(f'\n===== {ep_name} · 第三轮 =====', flush=True)
        for cell, prompt in specs:
            wf = json.loads(Path(tasks[cell]['workflow']).read_text(encoding='utf-8'))
            pos = next(v for v in wf.values() if isinstance(v, dict)
                       and v.get('class_type') == 'CLIPTextEncode'
                       and str(v.get('inputs', {}).get('text', '')).startswith('cinematic'))
            sampler = next(v for v in wf.values() if isinstance(v, dict) and v.get('class_type') == 'KSampler')
            pos['inputs']['text'] = prompt
            if tasks[cell]['mode'] == 'comfy_i2i':
                sampler['inputs']['denoise'] = 0.85
            base_seed = int(sampler['inputs']['seed'])
            before = set(images.glob(f'cell_{cell:02d}_*.png'))
            cand = wf_dir / f'wf_round3_{cell:02d}_api.json'
            for k in range(1, 5):
                sampler['inputs']['seed'] = base_seed + 2100 + k * 67
                cand.write_text(json.dumps(wf, ensure_ascii=False, indent=2), encoding='utf-8')
                run(['pipeline/bridge.py', 'run', cand, '--out', images, '--timeout', '600'])
            new = sorted(set(images.glob(f'cell_{cell:02d}_*.png')) - before, key=lambda p: p.name)
            print(f'  cell_{cell:02d}: 新候选 {len(new)} 张', flush=True)
            picks.extend((cell, p) for p in new)
        cols = 4
        rows = (len(picks) + cols - 1) // cols
        out = ep / '02_剧情卡/候选总览_第三轮.png'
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
        listing = ep / '02_剧情卡/候选清单_第三轮.txt'
        listing.write_text('\n'.join(
            f'{i:02d}  cell_{cell:02d}  {p.name}  (第{(i-1) // cols + 1}行 第{(i-1) % cols + 1}列)'
            for i, (cell, p) in enumerate(picks, 1)), encoding='utf-8')
        print(f'  候选总览 -> {out}，清单 -> {listing}', flush=True)


if __name__ == '__main__':
    main()
