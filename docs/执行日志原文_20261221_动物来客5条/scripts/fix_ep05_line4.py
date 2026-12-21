#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ep_05 shot_03 第四轮：去掉 audio_prompt 里重复的中文台词串。

根因确认：上一轮把「the second line has exactly 4 Chinese characters 手法到家」写进前置规则，
使该中文串在 audio_prompt 中出现 2 次（规则 1 次 + 正文台词 1 次），第一句只出现 1 次。
H3 把提示词里出现的中文串当作要念的词块，于是第二句念两遍、顺序打乱：
「手法到家，这手法，谁教的，手法到家」。其它镜头每句只出现一次，故无此问题。

本轮把前置规则改成纯英文、不带任何中文台词，保持每句中文串在 audio_prompt 中恰好出现 1 次。
"""
import json
from pathlib import Path

SH = (Path('D:/video/stores/顺风顺水休闲洗浴/campaigns/202612_动物来客5条/'
           'episodes/ep_05_山顶猴子·被手法按服了/05_ComfyUI工作流/shots.json'))
OLD_FRONT = ('TWO LINES ONLY: the first line has 6 Chinese characters, the second line has exactly '
             '4 Chinese characters 手法到家; no other words, no repetitions, no combined or merged lines, '
             'no extra syllables anywhere in the clip. ')
NEW_FRONT = ('TWO LINES ONLY, each spoken once, in the given order; '
             'no other words, no repetitions, no combined or merged lines, no extra syllables. ')


def main():
    d = json.loads(SH.read_text(encoding='utf-8-sig'))
    shot = next(x for x in d['shots'] if x['id'] == 'shot_03')
    a = shot['audio_prompt']
    if OLD_FRONT in a:
        a = a.replace(OLD_FRONT, NEW_FRONT, 1)
    shot['audio_prompt'] = a
    shot['revision'] = ((shot.get('revision') or '') +
                        '；第四轮：删除前置规则里重复的中文台词串，每句只出现 1 次').strip('；')
    SH.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding='utf-8')
    print('[fix] audio_prompt 中文串次数:',
          {w: a.count(w) for w in ['手法到家', '这手法，谁教的']})


if __name__ == '__main__':
    main()
