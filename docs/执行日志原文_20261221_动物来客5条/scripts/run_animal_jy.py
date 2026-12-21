#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""动物来客五条：Stage 5 剪映分轮剪辑 + 每轮导出验收 + 交付（可随时中断续跑）。

用法:
  python pipeline/_work/run_animal_jy.py [ep_id ...] [--plan-only] [--finalize-only]
  python pipeline/_work/run_animal_jy.py ep_01 --plan-only      # 只生成剪映需求
  python pipeline/_work/run_animal_jy.py                        # 全 5 集按序推进

纪律（沿用 SKILL.md Stage 5）：
  - 固定 4 轮 r01 画面骨架 / r02 两条字幕校准 / r03 其余字幕+尾卡字幕 / r04 BGM；
  - 每轮 submit -> export -> verify，verify FAIL 不进下一轮；
  - 剪映退出码 3 = 需用户确认切换草稿，脚本停下并打印确认指令，绝不自动切换；
  - 退出码 4 = 等待超时，用 poll 续跟；
  - 已 PASS 的轮次自动跳过，可随时中断续跑，不重复提交。
  - r04 PASS 的成片复制为 07_交付/final_<集名>_720P.mp4 并写 质检报告.md。
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime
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
ROUNDS = ['r01', 'r02', 'r03', 'r04']
ROUND_DESC = {
    'r01': '画面骨架（落轨 + 叠化 + 片头/尾卡）',
    'r02': '2 条最长字幕校准字号',
    'r03': '其余字幕 + 尾卡字幕',
    'r04': '1 条 BGM（附件同款曲）',
}
PY = sys.executable


def run(args: list, timeout: int = 3900) -> int:
    print('[cmd]', ' '.join(str(a) for a in args), flush=True)
    try:
        p = subprocess.run([PY, *[str(a) for a in args]], cwd=ROOT,
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=timeout)
    except subprocess.TimeoutExpired:
        print('   [TIMEOUT] 单条命令超时，可用同一命令续跑', flush=True)
        return -1
    out = (p.stdout or '').strip()
    for line in out.splitlines():
        print('   ', line, flush=True)
    if p.returncode != 0:
        print('   [code=%s]' % p.returncode, (p.stderr or '')[-1200:], flush=True)
    return p.returncode


def verdict_of(rounds: Path, r: str) -> str | None:
    f = rounds / f'{r}_verify.json'
    if not f.exists():
        return None
    try:
        return json.loads(f.read_text(encoding='utf-8-sig')).get('verdict')
    except Exception:
        return None


def do_plan(name: str, ep: Path) -> bool:
    shots = ep / '05_ComfyUI工作流/shots.json'
    rounds = ep / '06_剪映工程/rounds'
    if (rounds / 'r04_request.json').exists():
        print('   [plan] 剪映需求已存在，跳过生成', flush=True)
        return True
    rc = run(['pipeline/edit_plan.py', shots])
    if rc != 0:
        print('   [plan] edit_plan 未成功，本集暂存（通常是 fast 段/ASR 未齐）', flush=True)
        return False
    return (rounds / 'r01_request.json').exists()


def do_round(ep: Path, r: str) -> str:
    """返回 'PASS' / 'FAIL' / 'SWITCH' / 'ERROR'。"""
    rounds = ep / '06_剪映工程/rounds'
    req = rounds / f'{r}_request.json'
    if not req.exists():
        print(f'   [{r}] 需求文件不存在，跳过', flush=True)
        return 'ERROR'
    v = verdict_of(rounds, r)
    if v == 'PASS':
        print(f'   [{r}] 已 PASS，跳过', flush=True)
        return 'PASS'
    print(f'\n   ----- {r} {ROUND_DESC[r]} -----', flush=True)

    rc = run(['pipeline/jy_flow.py', 'submit', req])
    if rc == 3:
        print(f'   [{r}] 剪映端提示 project_switch_required：需用户确认切换草稿。', flush=True)
        print(f'         确认后执行： python pipeline/jy_flow.py confirm-switch "{req}"', flush=True)
        return 'SWITCH'
    code = rc
    while code == 4:
        print(f'   [{r}] 等待超时，poll 续跟', flush=True)
        code = run(['pipeline/jy_flow.py', 'poll', req])
        if code == 3:
            return 'SWITCH'
    if code not in (0, 2):
        return 'ERROR'
    if code == 2:
        print(f'   [{r}] submit 未受理（2），仍尝试导出核对实际状态', flush=True)

    code = run(['pipeline/jy_flow.py', 'export', req])
    while code == 4:
        code = run(['pipeline/jy_flow.py', 'poll', req])
    if code == 3:
        return 'SWITCH'
    if code not in (0, 2):
        return 'ERROR'

    code = run(['pipeline/verify_export.py', req])
    v = verdict_of(rounds, r)
    if code == 0 and v == 'PASS':
        print(f'   [{r}] 验收 PASS', flush=True)
        return 'PASS'
    print(f'   [{r}] 验收未通过（code={code}, verdict={v}）；按 FAIL 项补一轮再导出验收', flush=True)
    return 'FAIL'


def do_finalize(name: str, ep: Path) -> bool:
    rounds = ep / '06_剪映工程/rounds'
    f = rounds / 'r04_verify.json'
    if not f.exists() or verdict_of(rounds, 'r04') != 'PASS':
        return False
    d = json.loads(f.read_text(encoding='utf-8-sig'))
    src = Path(d['video'])
    if not src.is_absolute():
        src = ROOT / src
    if not src.exists():
        print(f'   [交付] r04 成片路径不存在：{src}', flush=True)
        return False
    deliver = ep / '07_交付'
    deliver.mkdir(parents=True, exist_ok=True)
    dst = deliver / f'final_{name}_720P.mp4'
    if not dst.exists() or dst.stat().st_size != src.stat().st_size:
        shutil.copy2(src, dst)
    info = d.get('info', {})
    lines = [
        f'# 交付说明与质检报告 · {name}',
        '',
        '> 动物来客五条战役 / Stage 5 剪映四轮剪辑验收通过（r04 PASS）。',
        '',
        '## 1. 成片',
        '',
        '| 项 | 值 |',
        '|---|---|',
        f'| 文件 | `{dst.name}` |',
        f'| 时长 | {info.get("duration", "?")} s |',
        f'| 规格 | {info.get("width", "?")}×{info.get("height", "?")} / {info.get("fps", "?")}fps / 音轨={"有" if info.get("has_audio") else "无"} |',
        f'| 原始导出 | `{d["video"]}` |',
        '',
        '## 2. 四轮验收',
        '',
        '| 轮次 | 内容 | verdict |',
        '|---|---|---|',
    ]
    for r in ROUNDS:
        vf = rounds / f'{r}_verify.json'
        v = verdict_of(rounds, r) or '—'
        lines.append(f'| {r} | {ROUND_DESC[r]} | {v} |')
    lines += [
        '',
        f'明细：`06_剪映工程/rounds/r04_verify.md`（含逐项 spec / duration / 叠化 / 尾卡 / 字幕 / BGM / 峰值）。',
        '',
        '## 3. 制作口径',
        '',
        '- H3 `MiniMaxH3ImageToVideo` 一次生成画面 + 人物对白，原生出声口型同步，无 TTS / 配音替换；',
        '- H3 生成段不配字幕、不配 BGM；字幕时间轴取变速后 `fast_XX.asr.json` 的 ASR 实测；',
        '- 字幕与单条 BGM 只在剪映四轮里添加；',
        '- 事实边界沿用 `store_profile.json` 的 `confirmed_facts`，未编造地址 / 电话 / 营业时间 / 优惠数字；',
        '- 生成画面不出招牌文字 / 店名，店名只走真实门头实拍静帧与门头尾卡。',
        '',
        f'生成时间：{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}',
    ]
    (deliver / '质检报告.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'   [交付] {dst} （{dst.stat().st_size / 1048576:.1f} MB）+ 质检报告.md', flush=True)
    return True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('eps', nargs='*', help='集 ID 前缀，缺省全部 5 集')
    ap.add_argument('--plan-only', action='store_true')
    ap.add_argument('--finalize-only', action='store_true')
    a = ap.parse_args()
    wanted = set(a.eps)
    for name in EPISODES:
        if wanted and not any(name.startswith(w) for w in wanted):
            continue
        ep = CAMP / 'episodes' / name
        print(f'\n===== {name} · Stage 5 =====', flush=True)
        if a.finalize_only:
            do_finalize(name, ep)
            continue
        if not do_plan(name, ep):
            print(f'===== {name} 需求未就绪，跳过 =====', flush=True)
            continue
        if a.plan_only:
            print(f'===== {name} 需求生成完毕 =====', flush=True)
            continue
        stopped = False
        for r in ROUNDS:
            res = do_round(ep, r)
            if res in ('FAIL', 'SWITCH', 'ERROR'):
                stopped = True
                print(f'   [{r}] 停在本轮：{res}；处理后重跑同一命令即可续跑', flush=True)
                break
        if stopped:
            print(f'===== {name} 未完成 =====', flush=True)
            continue
        do_finalize(name, ep)
        print(f'===== {name} 完成 =====', flush=True)


if __name__ == '__main__':
    main()
