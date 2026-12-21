#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""动物来客五条：修首帧「重复主角/背景人/自发文字」——加强 negative + 逐格多 seed 候选。

1) 给 5 集 story_cards.json 的 negative 追加反复制/反文字约束（幂等），重生成 tasks 工作流；
2) 对 PROBLEM_CELLS 里的问题格，按 3 个新 seed 各出一张候选；
3) 用 PIL 拼候选总览图，供人工目视挑图（挑中后复制为 设定图/cell_XX.png，再跑 sheet/link）。
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path('D:/video')
CAMP = ROOT / 'stores/顺风顺水休闲洗浴/campaigns/202612_动物来客5条'
PY = sys.executable

# 目视盘点（5 张 storyboard_sheet_5grid.png）：需重出的格
PROBLEM_CELLS = {
    'ep_01_动物园小猫·隔着栏杆闻到热水': [2, 3, 4],
    'ep_02_沙漠狐狸·沙丘尽头有间澡堂': [2, 3, 5],
    'ep_03_丹顶鹤·落进蓝色马赛克': [1, 2, 5],
    'ep_04_土拨鼠·从地洞钻进洗漱区': [1, 2, 3, 4, 5],
    'ep_05_山顶猴子·被手法按服了': [1],
}
NEG_EXTRA = ('two animals, duplicate animal, second animal, multiple animals, '
             'duplicate characters, extra people, background humans, human silhouettes, '
             'reflections of people, mirror reflections, subtitles, captions, on-screen text, '
             'lettering, watermark, colored text blocks, gibberish text, speech bubbles')
POS_EXTRA = (' No mirror reflections, no reflections of people or animals, no duplicate animal, '
             'no second animal, no extra people, no text blocks, no subtitles.')


def run(args, timeout=900):
    p = subprocess.run([PY, *[str(a) for a in args]], cwd=ROOT,
                       capture_output=True, text=True, encoding='utf-8', errors='replace',
                       timeout=timeout)
    if p.returncode != 0:
        print('   [FAIL]', (p.stdout or '')[-300:], (p.stderr or '')[-300:], flush=True)
    return p.returncode == 0


def main():
    wanted = set(sys.argv[1:])
    summary = []
    for ep_name, cells in PROBLEM_CELLS.items():
        if wanted and not any(ep_name.startswith(w) for w in wanted):
            continue
        ep = CAMP / 'episodes' / ep_name
        cards = ep / '02_剧情卡/story_cards.json'
        images = ep / '02_剧情卡/设定图'
        wf_dir = ep / '02_剧情卡/t2i_workflows'
        doc = json.loads(cards.read_text(encoding='utf-8'))
        neg = doc.get('negative', '')
        if NEG_EXTRA not in neg:
            doc['negative'] = (neg.rstrip('. ') + ', ' + NEG_EXTRA)
            cards.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding='utf-8')
        run(['pipeline/storyboard.py', 'tasks', cards, '--backend', 'comfy', '--images-dir', images])
        tasks = {t['cell']: t for t in json.loads((wf_dir / 'comfy_tasks.json').read_text(encoding='utf-8'))}
        print(f'\n===== {ep_name} =====', flush=True)
        for cell in cells:
            t = tasks[cell]
            wf_path = Path(t['workflow'])
            wf = json.loads(wf_path.read_text(encoding='utf-8'))
            pos_node = next((v for v in wf.values() if isinstance(v, dict)
                             and v.get('class_type') == 'CLIPTextEncode'
                             and str(v.get('inputs', {}).get('text', '')).startswith('cinematic')), None)
            neg_node = next((v for v in wf.values() if isinstance(v, dict)
                             and v.get('class_type') == 'CLIPTextEncode'
                             and 'no signage' in str(v.get('inputs', {}).get('text', ''))
                             and not str(v.get('inputs', {}).get('text', '')).startswith('cinematic')), None)
            sampler = next((v for v in wf.values() if isinstance(v, dict)
                            and v.get('class_type') == 'KSampler'), None)
            if not (pos_node and neg_node and sampler):
                print(f'  cell_{cell:02d}: 工作流节点异常，跳过', flush=True)
                continue
            pos_node['inputs']['text'] = pos_node['inputs']['text'].rstrip('. ') + '. ' + POS_EXTRA
            neg_node['inputs']['text'] = neg_node['inputs']['text'].rstrip('. ') + ', ' + NEG_EXTRA
            base_seed = int(sampler['inputs']['seed'])
            before = set(images.glob(f'cell_{cell:02d}_*.png'))
            cand = wf_dir / f'wf_cand_{cell:02d}_api.json'
            for k in range(1, 4):
                sampler['inputs']['seed'] = base_seed + 700 + k * 37
                cand.write_text(json.dumps(wf, ensure_ascii=False, indent=2), encoding='utf-8')
                run(['pipeline/bridge.py', 'run', cand, '--out', images, '--timeout', '600'])
            new = sorted(set(images.glob(f'cell_{cell:02d}_*.png')) - before, key=lambda p: p.name)
            print(f'  cell_{cell:02d}: 新候选 {len(new)} 张 ' + ', '.join(p.name for p in new), flush=True)
            summary.append((ep_name, cell, new))
        # 候选总览拼图（ffmpeg tile，无需 PIL）
        picks = [(c, p) for ep_n, c, paths in summary if ep_n == ep_name for p in paths]
        if picks:
            import tempfile
            sys.path.insert(0, str(ROOT / 'pipeline'))
            from ffmpeg_path import require_ffmpeg
            ffmpeg = require_ffmpeg()
            cols = 5
            rows = (len(picks) + cols - 1) // cols
            out = ep / '02_剧情卡/候选总览.png'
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
            listing = ep / '02_剧情卡/候选清单.txt'
            listing.write_text('\n'.join(
                f'{i:02d}  cell_{cell:02d}  {p.name}  (第{(i-1) // cols + 1}行 第{(i-1) % cols + 1}列)'
                for i, (cell, p) in enumerate(picks, 1)
            ), encoding='utf-8')
            print(f'  候选总览 -> {out}，清单 -> {listing}', flush=True)


if __name__ == '__main__':
    main()
