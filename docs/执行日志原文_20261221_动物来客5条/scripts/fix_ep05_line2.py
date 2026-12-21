#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ep_05 shot_03 第二轮台词节奏收紧（累计 8 个 seed 仍「多出人声」）。

日志特征：H3 反复把两句拼成「这手法正人计到位」「一人一床计师到位」这类长串，
说明两句中文串在 audio_prompt 里靠得太近、尾部约束被稀释。处理：
- 第二句压到 4 个常用汉字「技师到位」（保留 sp_03 专业技师卖点，去掉重复「一」与「床」）；
- 第二句锚点 4.0–7.2 -> 4.5–6.5（第一句 0.6–3.0，句间静默约 1.5s，尾部静默约 3.6s）；
- 把「总共只有两句、第二句只有 4 个音节、不许说别的字」放到 audio_prompt 最开头；
- 同步 episode.json（单一数据源）与 shots.json，不重跑 compile。
"""
import json
from pathlib import Path

EP = Path('D:/video/stores/顺风顺水休闲洗浴/campaigns/202612_动物来客5条/'
          'episodes/ep_05_山顶猴子·被手法按服了')
OLD, NEW = '一人一床技师到位', '技师到位'
OLD_ANCHOR = 'beginning around 4.0s and finishing before 7.2s'
NEW_ANCHOR = 'beginning around 4.5s and finishing before 6.5s'
FRONT = ('TWO LINES ONLY: the first line has 6 Chinese characters, the second line has exactly '
         '4 Chinese characters 技师到位; no other words, no repetitions, no combined or merged lines, '
         'no extra syllables anywhere in the clip. ')


def main():
    ep_path = EP / 'episode.json'
    d = json.loads(ep_path.read_text(encoding='utf-8-sig'))
    for s in d['shots']:
        if s['id'] != 'shot_03':
            continue
        for x in s.get('dialogues', []):
            if x.get('text') == OLD:
                x['text'] = NEW
    ep_path.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding='utf-8')

    sh_path = EP / '05_ComfyUI工作流/shots.json'
    sd = json.loads(sh_path.read_text(encoding='utf-8-sig'))
    shot = next(x for x in sd['shots'] if x['id'] == 'shot_03')
    shot['lines'] = [NEW if x == OLD else x for x in shot['lines']]
    for sub in shot.get('subtitle') or []:
        if sub.get('text') == OLD:
            sub['text'] = NEW
    a = shot['audio_prompt'].replace(OLD, NEW)
    if OLD_ANCHOR in a:
        a = a.replace(OLD_ANCHOR, NEW_ANCHOR, 1)
    if FRONT not in a and a.startswith('Audio: '):
        a = 'Audio: ' + FRONT + a[len('Audio: '):]
    shot['audio_prompt'] = a
    shot['revision'] = ((shot.get('revision') or '') +
                        f'；第二轮收紧：{OLD} -> {NEW}，锚点 4.5–6.5s，规则再前置').strip('；')
    sh_path.write_text(json.dumps(sd, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'[fix] ep_05 shot_03: {OLD} -> {NEW}，锚点 4.5–6.5s，'
          f'failed_seeds={shot.get("failed_seeds")} 保留')


if __name__ == '__main__':
    main()
