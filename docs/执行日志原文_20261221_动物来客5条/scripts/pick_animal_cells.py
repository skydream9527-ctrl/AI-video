#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""动物来客五条：按人工目视挑中的候选，定为 cell_XX.png 精确名，再拼图并 link 回写 shots.json。

选择表 PICKS: {(ep目录名, cell序号): '候选文件名'}，目视《候选总览.png》后填写。
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path('D:/video')
CAMP = ROOT / 'stores/顺风顺水休闲洗浴/campaigns/202612_动物来客5条'
PY = sys.executable

PICKS = {
    # ep_01：动物园小猫（cell_01 原图合格）
    ('ep_01_动物园小猫·隔着栏杆闻到热水', 2): 'cell_02_00034_.png',
    ('ep_01_动物园小猫·隔着栏杆闻到热水', 3): 'cell_03_00012_.png',
    ('ep_01_动物园小猫·隔着栏杆闻到热水', 4): 'cell_04_00030_.png',
    # ep_02：沙漠狐狸（cell_01 / cell_04 原图合格）
    ('ep_02_沙漠狐狸·沙丘尽头有间澡堂', 2): 'cell_02_00021_.png',
    ('ep_02_沙漠狐狸·沙丘尽头有间澡堂', 3): 'cell_03_00016_.png',
    ('ep_02_沙漠狐狸·沙丘尽头有间澡堂', 5): 'cell_05_00010_.png',
    # ep_03：丹顶鹤（cell_03 / cell_04 原图合格）
    ('ep_03_丹顶鹤·落进蓝色马赛克', 1): 'cell_01_00035_.png',
    ('ep_03_丹顶鹤·落进蓝色马赛克', 2): 'cell_02_00054_.png',
    ('ep_03_丹顶鹤·落进蓝色马赛克', 5): 'cell_05_00035_.png',
    # ep_04：土拨鼠（5 格全部换新）
    ('ep_04_土拨鼠·从地洞钻进洗漱区', 1): 'cell_01_00038_.png',
    ('ep_04_土拨鼠·从地洞钻进洗漱区', 2): 'cell_02_00057_.png',
    ('ep_04_土拨鼠·从地洞钻进洗漱区', 3): 'cell_03_00021_.png',
    ('ep_04_土拨鼠·从地洞钻进洗漱区', 4): 'cell_04_00022_.png',
    ('ep_04_土拨鼠·从地洞钻进洗漱区', 5): 'cell_05_00037_.png',
    # ep_05：山顶猴子（cell_02~05 原图合格）
    ('ep_05_山顶猴子·被手法按服了', 1): 'cell_01_00020_.png',
}


def run(args):
    p = subprocess.run([PY, *[str(a) for a in args]], cwd=ROOT,
                       capture_output=True, text=True, encoding='utf-8', errors='replace')
    print('[cmd]', ' '.join(str(a) for a in args), flush=True)
    for line in (p.stdout or '').strip().splitlines()[-6:]:
        print('   ', line, flush=True)
    if p.returncode != 0:
        print('   [FAIL]', (p.stderr or '')[-500:], flush=True)
    return p.returncode == 0


def main():
    if not PICKS:
        raise SystemExit('请先在脚本里填好 PICKS 选择表')
    by_ep = {}
    for (ep_name, cell), filename in PICKS.items():
        by_ep.setdefault(ep_name, []).append((cell, filename))
    for ep_name, picks in by_ep.items():
        ep = CAMP / 'episodes' / ep_name
        images = ep / '02_剧情卡/设定图'
        cards = ep / '02_剧情卡/story_cards.json'
        shots = ep / '05_ComfyUI工作流/shots.json'
        for cell, filename in picks:
            src = images / filename
            if not src.is_file():
                print(f'[missing] {src}', flush=True)
                continue
            shutil.copy2(src, images / f'cell_{cell:02d}.png')
            print(f'  定稿 cell_{cell:02d}.png <- {filename}', flush=True)
        run(['pipeline/storyboard.py', 'sheet', cards, '--images-dir', images])
        run(['pipeline/storyboard.py', 'link', cards, '--images-dir', images, '--shots', shots])


if __name__ == '__main__':
    main()
