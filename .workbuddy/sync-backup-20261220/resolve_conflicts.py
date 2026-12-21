import io
import json

base = 'D:/video/stores/顺风顺水休闲洗浴/campaigns/202612_外星人短剧战役/episodes/ep_01_外星人降临·专程来泡汤（45s_短剧_Pilot/05_ComfyUI工作流/'
files = [base + 'shots.json', base + 'wf_h3_i2v_shot_07_api.json']
sent = ('After the last line both speakers close their mouths and stay silent until the clip ends; '
        'the final 3 seconds are quiet lounge room tone only, no extra syllables, '
        'no sighs with words, no background chatter. ')
key = 'no voice-over. Only very low-level ambience'

for p in files:
    s = io.open(p, encoding='utf-8').read()
    # 1) resolve conflict: keep the stashed (local 2026-12-20) version
    if '<<<<<<< Updated upstream' in s:
        pre = s.split('<<<<<<< Updated upstream', 1)[0]
        rest = s.split('=======', 1)[1]
        st, after = rest.split('>>>>>>> Stashed changes', 1)
        s = pre + st + after
    # 2) merge in the remote-added silence rule, shot_07 audio only
    lines = s.splitlines(True)
    hits = 0
    for i, line in enumerate(lines):
        if key in line and ('两百多？不合适呢' in line or 'wf_h3_i2v_shot_07' in p):
            lines[i] = line.replace(key, 'no voice-over. ' + sent + 'Only very low-level ambience', 1)
            hits += 1
    s = ''.join(lines)
    assert '<<<<<<<' not in s and '>>>>>>>' not in s and '=======' not in s
    json.loads(s)
    io.open(p, 'w', encoding='utf-8', newline='').write(s)
    print(p.split('/')[-1], 'conflict=resolved', 'silence_inserts=', hits,
          'json=valid', 'cast_anchor=', s.count('Exactly ONE horned alien'),
          'silence_rule=', s.count(sent))
