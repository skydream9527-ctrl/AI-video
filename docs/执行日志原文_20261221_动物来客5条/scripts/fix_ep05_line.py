#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ep_05 shot_03 台词微调：把拗口的「一人一床一技师」换成发音更稳的同义短句。

原因：连续三个「一」+「技师」组合，H3 累计 5 个 seed 都念成「一人一床一计师 / 以计施」
且常带乱码前缀，ASR 质检连判「多出人声 / 缺句含混」。新句保留「一人一床」私密感与
sp_03 专业技师主卖点，全部用常用词，仍是 8 汉字（≤12 上限）。

同步改 episode.json（单一数据源）与 shots.json（编译产物），不重跑 compile，
以免覆盖首帧 link 结果、failed_seeds / revision 等运行态字段。
"""
import json
from pathlib import Path

EP = Path('D:/video/stores/顺风顺水休闲洗浴/campaigns/202612_动物来客5条/'
          'episodes/ep_05_山顶猴子·被手法按服了')
OLD = '一人一床一技师'
NEW = '一人一床技师到位'


def main():
    ep_path = EP / 'episode.json'
    d = json.loads(ep_path.read_text(encoding='utf-8-sig'))
    n = 0
    for s in d['shots']:
        if s['id'] != 'shot_03':
            continue
        for x in s.get('dialogues', []):
            if x.get('text') == OLD:
                x['text'] = NEW
                n += 1
        if OLD in str(s.get('visual_action', '')):
            s['visual_action'] = s['visual_action'].replace(OLD, NEW)
    ep_path.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding='utf-8')

    sh_path = EP / '05_ComfyUI工作流/shots.json'
    sdata = json.loads(sh_path.read_text(encoding='utf-8-sig'))
    shot = next(x for x in sdata['shots'] if x['id'] == 'shot_03')
    shot['lines'] = [NEW if x == OLD else x for x in shot['lines']]
    for sub in shot.get('subtitle') or []:
        if sub.get('text') == OLD:
            sub['text'] = NEW
    if OLD in shot['audio_prompt']:
        shot['audio_prompt'] = shot['audio_prompt'].replace(OLD, NEW)
        n += 1
    shot['revision'] = ((shot.get('revision') or '') +
                        f'；人工台词微调：{OLD} -> {NEW}（H3 连念错 5 个 seed）').strip('；')
    sh_path.write_text(json.dumps(sdata, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'[fix] ep_05 shot_03: {OLD} -> {NEW}，替换点 {n} 处；'
          f'failed_seeds={shot.get("failed_seeds")} 保留')


if __name__ == '__main__':
    main()
