#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""动物来客五条：批量本地 ComfyUI 首帧（Stage 3），串行提交，最后拼图并 link 回写 shots.json。

用法: python pipeline/_work/gen_animal_firstframes.py [ep_id ...]
不传参数则按战役顺序跑全部 5 集。
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path('D:/video')
CAMP = ROOT / 'stores/顺风顺水休闲洗浴/campaigns/202612_动物来客5条'
EPISODES = [
    'ep_01_动物园小猫·隔着栏杆闻到热水',
    'ep_02_沙漠狐狸·沙丘尽头有间澡堂',
    'ep_03_丹顶鹤·落进蓝色马赛克',
    'ep_04_土拨鼠·从地洞钻进洗漱区',
    'ep_05_山顶猴子·被手法按服了',
]
PY = sys.executable


def run(args, timeout=900):
    print('[cmd]', ' '.join(str(a) for a in args), flush=True)
    p = subprocess.run([PY, *[str(a) for a in args]], cwd=ROOT,
                       capture_output=True, text=True, encoding='utf-8', errors='replace',
                       timeout=timeout)
    tail = (p.stdout or '').strip().splitlines()[-4:]
    for line in tail:
        print('   ', line, flush=True)
    if p.returncode != 0:
        print('   [FAIL]', (p.stderr or '')[-600:], flush=True)
    return p.returncode == 0


def main():
    wanted = set(sys.argv[1:])
    staged: set[str] = set()
    for name in EPISODES:
        if wanted and not any(name.startswith(w) for w in wanted):
            continue
        ep = CAMP / 'episodes' / name
        cards = ep / '02_剧情卡/story_cards.json'
        images = ep / '02_剧情卡/设定图'
        wf_dir = ep / '02_剧情卡/t2i_workflows'
        shots = ep / '05_ComfyUI工作流/shots.json'
        images.mkdir(parents=True, exist_ok=True)
        print(f'\n===== {name} =====', flush=True)
        if not run(['pipeline/storyboard.py', 'tasks', cards, '--backend', 'comfy', '--images-dir', images]):
            print('[skip] tasks 失败', flush=True)
            continue
        tasks = json.loads((wf_dir / 'comfy_tasks.json').read_text(encoding='utf-8'))
        for t in tasks:
            cell = t['id']
            done = list(images.glob(f'{cell}_*.png'))
            if done:
                print(f'  {cell}: 已有 {done[-1].name}，跳过', flush=True)
                continue
            stage = t.get('stage') or ''
            if stage and stage not in staged:
                if not run(['pipeline/bridge.py', 'stage', stage]):
                    print(f'  {cell}: 底图上传失败，跳过', flush=True)
                    continue
                staged.add(stage)
            if not run(['pipeline/bridge.py', 'run', t['workflow'], '--out', images, '--timeout', '600']):
                print(f'  {cell}: 生成失败（后续可换 seed 重出）', flush=True)
        run(['pipeline/storyboard.py', 'sheet', cards, '--images-dir', images])
        run(['pipeline/storyboard.py', 'link', cards, '--images-dir', images, '--shots', shots])
        print(f'===== {name} 完成 =====', flush=True)


if __name__ == '__main__':
    main()
