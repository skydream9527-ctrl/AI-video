#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""动物来客五条：修复 H3 段落「多出人声」质检连续失败的台词节奏。

依据 2026-12-20 全量重出 7 段实测经验：
- 句间静默比负面词更管用：第二句锚点从 3.8–6.4s 拉开到 4.0–7.2s（静默约 1.4s）；
- 长提示词会稀释尾部约束：严格音频规则前置到 audio_prompt 开头，比只在末尾追加 SILENCE_BOOST 有效。

用法: python pipeline/_work/fix_animal_h3_dialogue.py [ep_id ...]
不传参数则处理下面 TARGETS 中全部段落。只改 05_ComfyUI工作流/shots.json 的 audio_prompt，
不动 episode.json（字幕时间轴始终取变速后 fast_XX.asr.json 的 ASR 实测）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

CAMP = Path('D:/video/stores/顺风顺水休闲洗浴/campaigns/202612_动物来客5条/episodes')
TARGETS = {
    'ep_02_沙漠狐狸·沙丘尽头有间澡堂': 'shot_04',
    'ep_04_土拨鼠·从地洞钻进洗漱区': 'shot_03',
    'ep_05_山顶猴子·被手法按服了': 'shot_03',
}
OLD_ANCHOR = 'beginning around 3.8s and finishing before 6.4s'
NEW_ANCHOR = 'beginning around 4.0s and finishing before 7.2s'
FRONT_RULE = (
    'STRICT AUDIO RULES, HIGHEST PRIORITY: there are exactly two spoken lines in this clip, '
    'one per speaker, each spoken only once; no third voice, no improvised words, no mumbling, '
    'no gibberish; complete silence between the two lines and from the last line until the clip ends; '
    'both speakers keep their mouths closed outside their own line. '
)


def fix(ep_name: str, sid: str) -> None:
    p = CAMP / ep_name / '05_ComfyUI工作流/shots.json'
    d = json.loads(p.read_text(encoding='utf-8-sig'))
    shot = next(s for s in d['shots'] if s['id'] == sid)
    a = shot['audio_prompt']
    changed = []
    if OLD_ANCHOR in a:
        a = a.replace(OLD_ANCHOR, NEW_ANCHOR, 1)
        changed.append('句间静默 0.8s -> 1.4s（第二句 4.0–7.2s）')
    if FRONT_RULE not in a and a.startswith('Audio: '):
        a = 'Audio: ' + FRONT_RULE + a[len('Audio: '):]
        changed.append('严格音频规则前置到开头')
    if changed:
        shot['audio_prompt'] = a
        shot['revision'] = ((shot.get('revision') or '') + '；人工调整台词节奏：' + '、'.join(changed)).strip('；')
        p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'[fix] {ep_name[:6]} {sid}: ' + '、'.join(changed) +
              f'；failed_seeds={shot.get("failed_seeds")} 保留，续跑自动顺延到新 seed')
    else:
        print(f'[fix] {ep_name[:6]} {sid}: 已调整过，跳过')


def main() -> None:
    wanted = set(sys.argv[1:])
    for ep, sid in TARGETS.items():
        if wanted and not any(ep.startswith(w) for w in wanted):
            continue
        fix(ep, sid)


if __name__ == '__main__':
    main()
