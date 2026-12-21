#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""动物来客五条：按集串行跑 H3 出片 + ASR 质检 + 变速（Stage 4），并生成剪映需求（Stage 5 前置）。

用法: python pipeline/_work/run_animal_h3.py [ep_id ...]
不传参数则按战役顺序跑全部 5 集；已通过质检的段落自动跳过，可随时中断续跑。
"""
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


def run(args, timeout=14400):
    print('[cmd]', ' '.join(str(a) for a in args), flush=True)
    try:
        p = subprocess.run([PY, *[str(a) for a in args]], cwd=ROOT,
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=timeout)
    except subprocess.TimeoutExpired:
        print('   [TIMEOUT] 单集超时，可用同一命令续跑', flush=True)
        return False
    for line in (p.stdout or '').strip().splitlines():
        print('   ', line, flush=True)
    if p.returncode != 0:
        print('   [FAIL]', (p.stderr or '')[-800:], flush=True)
    return p.returncode == 0


def main():
    wanted = set(sys.argv[1:])
    for name in EPISODES:
        if wanted and not any(name.startswith(w) for w in wanted):
            continue
        ep = CAMP / 'episodes' / name
        shots = ep / '05_ComfyUI工作流/shots.json'
        print(f'\n===== {name} · H3 出片 =====', flush=True)
        ok = run(['pipeline/bridge.py', 'run-project', shots, '--i2v', '--retry', '2',
                  '--asr-model', 'pipeline/_work/asr_models/small'])
        if ok:
            run(['pipeline/edit_plan.py', shots])
        else:
            print('   本集出片未完成，剪映需求延后；修好失败段后重跑同一命令即可续跑', flush=True)
        print(f'===== {name} 结束（{"完成" if ok else "未完成"}）=====', flush=True)


if __name__ == '__main__':
    main()
