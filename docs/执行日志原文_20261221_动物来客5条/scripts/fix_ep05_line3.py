#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ep_05 shot_03 第三轮：第二句彻底避开「技师」二字。

累计 11 个 seed 的日志规律：H3 把「技师 X 到位」当成额外角色的话反复念，
甚至打乱两句顺序（先念第二句、再念第一句、再重复第二句）。
推测「技师」这个词与「Exactly TWO figures」人数锚冲突，被 H3 理解成需要第三人出声。
本轮改为纯口语 4 字「手法到家」（常用词、无「技师」、无重复「一」），
sp_03 专业技师手法卖点仍由 shot_05「这手劲，服了」与门头尾卡承接。
"""
import json
from pathlib import Path

EP = Path('D:/video/stores/顺风顺水休闲洗浴/campaigns/202612_动物来客5条/'
          'episodes/ep_05_山顶猴子·被手法按服了')
OLD, NEW = '技师到位', '手法到家'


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
    shot['audio_prompt'] = shot['audio_prompt'].replace(OLD, NEW)
    shot['revision'] = ((shot.get('revision') or '') +
                        f'；第三轮：{OLD} -> {NEW}（避开「技师」触发额外人声）').strip('；')
    sh_path.write_text(json.dumps(sd, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'[fix] ep_05 shot_03: {OLD} -> {NEW}；failed_seeds={shot.get("failed_seeds")} 保留')


if __name__ == '__main__':
    main()
