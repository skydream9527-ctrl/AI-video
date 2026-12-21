#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成「动物来客五条」战役 5 集 episode.json（Stage 2 创意源，供 campaign.py compile 编译）。

统一遵守：H3 原生出声（禁 TTS/配音）、生成阶段正常语速、句间静默 >=0.8s、
逐镜人数写死、画面不出招牌文字/字幕/水印、只用 store_profile.json 已确认卖点。
"""
import json
from pathlib import Path

ROOT = Path('D:/video/stores/顺风顺水休闲洗浴/campaigns/202612_动物来客5条/episodes')

ANIMALS = {
    'zoo_cat': ('Mizi the zoo kitten', 'Keep the same silver tabby fur, amber eyes, upright ears and single striped tail as the first frame; no human face, no humanoid body, no extra tails, no collar.'),
    'desert_fox': ('Shasha the desert fennec fox', 'Keep the same pale sand fur, oversized upright ears and single bushy tail with dark tip as the first frame; no human face, no humanoid body, no extra tails, no extra ears.'),
    'red_crowned_crane': ('Dandan the red-crowned crane', 'Keep the same bright red crown, white plumage, black wing tips, long beak and long neck as the first frame; no human face, no humanoid body, no extra heads, no extra wings.'),
    'groundhog': ('Tutu the groundhog', 'Keep the same chestnut-brown fur, buff muzzle, round ears, front teeth and single short tail as the first frame; no human face, no humanoid body, no extra tails, no collar.'),
    'mountain_monkey': ('Shange the mountain macaque', 'Keep the same tawny fur, pink hairless face and single medium-length tail as the first frame; no human face, no humanoid body proportions, no extra tails, no hat.'),
}
NO_TEXT = ('No signage, no shop name lettering, no price lists, no posters, no calligraphy, '
           'no phones, no visible screens, no subtitles, no captions, no watermark, '
           'no on-screen text of any kind. ')


def anchor(cast, animal_id):
    name = ANIMALS[animal_id][0]
    others = [c for c in cast if c != animal_id]
    if not others:
        return (f'Exactly one animal figure in the entire frame: {name}; no other animals, '
                'no humans, no staff, no attendant, no background humans, no silhouettes, no reflections of people.')
    other = others[0]
    who = ('Lao Zhou the only human regular guest' if other == 'regular_guest'
           else 'the only front desk attendant')
    ban = ('no other people, no staff, no attendant, no third person, no background humans, no silhouettes'
           if other == 'regular_guest' else
           'no other people, no guests, no second staff member, no third person, no background humans, no silhouettes')
    return f'Exactly two figures in the entire frame: {name} and {who}; {ban}.'


def build_shot(idx, d, animal_id):
    cast = d['cast']
    a = anchor(cast, animal_id)
    dialogues = [
        {'speaker_id': sp, 'text': text, 'start_s': 0.6 if i == 0 else 3.8,
         'end_s': 3.0 if i == 0 else 6.4, 'tone': tone}
        for i, (sp, text, tone) in enumerate(d['lines'])
    ]
    return {
        'id': f'shot_{idx:02d}',
        'title': d['title'],
        'scene_name': d['scene_name'],
        'scene_lock': d['scene_lock'],
        'first_frame_mode': d['mode'],
        'ref_photo_id': d.get('ref', ''),
        'denoise': 0.65 if d['mode'] == 'comfy_i2i' else 1.0,
        'cast_ids': cast,
        'composition': d['composition'],
        'shot_type': d.get('shot_type', 'medium two-shot'),
        'visual_action': d['action'].rstrip('.') + '. ' + a,
        'camera_move': d['camera'],
        'ambience': d['ambience'],
        'forbidden_visuals': NO_TEXT + ANIMALS[animal_id][1] + ' ' + a,
        'dialogues': dialogues,
    }


def build_episode(e):
    animal_id = e['animal']
    style = (
        'cinematic realistic talking-animal comedy with a consistent ' + ANIMALS[animal_id][0] +
        ', vertical 9:16 composition, ' + e['style_mid'] +
        ', shallow depth of field, gentle film grain, no signage, no lettering, no posters, '
        'no price lists, no calligraphy, no text, no subtitles, no captions, no watermark'
    )
    return {
        'schema': 'ai-video-episode/v1',
        'episode_id': e['id'],
        'title': e['title'],
        'pilot': e['pilot'],
        'narrative_template': e['template'],
        'pacing_preset': e['pacing'],
        'primary_selling_point': e['sp'],
        'secondary_selling_points': e['sps'],
        'hook': e['hook'],
        'plot_summary': e['summary'],
        'cast_ids': [animal_id, 'regular_guest', 'front_desk'],
        'opening_card': e.get('opening_card'),
        'tail_subtitle': e['tail'],
        'seed_base': e['seed_base'],
        'style_override': style,
        'shots': [build_shot(i, s, animal_id) for i, s in enumerate(e['shots'], 1)],
    }


EPS = [
    {
        'id': 'ep_01', 'title': '动物园小猫·隔着栏杆闻到热水', 'pilot': True,
        'template': 'hook_first', 'pacing': 'vlog_standard', 'sp': 'sp_01',
        'sps': ['sp_09', 'sp_13'], 'animal': 'zoo_cat', 'seed_base': 20262100,
        'hook': '动物园笼舍边的小猫忽然站起来：这热水味，比罐头香',
        'summary': '5 镜约 39 秒，1.3x 标准探店语速：小猫从动物园笼舍旁溜出→沿街循着水汽走→玻璃门口与老周一问一答→前台与店员一问一答确认七十分钟 SPA 与随时退→暖木 SPA 房体验收尾。全片只有动物主角、老周、店员三人交互，无背景路人，生成画面不出招牌文字。',
        'tail': '顺风顺水 · 小猫都来泡',
        'style_mid': 'soft daytime zoo greens and pale concrete paths transitioning to warm amber bathhouse light',
        'shots': [
            {
                'title': '笼舍边：这热水味', 'scene_name': '动物园笼舍旁 / 清晨',
                'scene_lock': 'A quiet zoo enclosure edge at soft morning light with low pale concrete kerb, green shrub border and an empty service path, no people, no text boards, vertical 9:16 composition',
                'mode': 'comfy_t2i', 'cast': ['zoo_cat'],
                'composition': 'vertical 9:16 low medium close shot of the single silver tabby kitten sitting on the kerb beside the shrub border, muzzle lifted toward the warm air, empty path behind',
                'shot_type': 'low medium close shot',
                'action': 'The single silver tabby kitten sits on the pale kerb, lifts her muzzle and sniffs the warm drifting steam, ears turning toward the path, then speaks two short lines directly to the camera with bright playful curiosity',
                'camera': 'Slow low push-in on the kitten face, shrub leaves drifting slightly in the foreground',
                'ambience': 'quiet zoo birds far away and soft breeze through shrubs, no voices',
                'lines': [('zoo_cat', '这热水味，比罐头香', 'bright playful curiosity'),
                          ('zoo_cat', '溜出去看看，就一趟', 'mischievous and clear')],
            },
            {
                'title': '循着水汽：下班就能去', 'scene_name': '街边人行道 / 无字',
                'scene_lock': 'A clean empty pavement at warm late afternoon with a blank pale wall, soft amber light and a faint ribbon of steam drifting past, no signs, no screens, no people, vertical 9:16 composition',
                'mode': 'comfy_t2i', 'cast': ['zoo_cat'],
                'composition': 'vertical 9:16 low rear tracking shot of the single silver tabby kitten trotting along the empty pavement toward a warm glowing doorway far ahead, faint steam above the ground',
                'shot_type': 'low rear tracking shot',
                'action': 'The same silver tabby kitten trots along the empty pavement following the faint steam, her single striped tail held upright, pausing once to glance back at the camera and speak two short lines',
                'camera': 'Low steady rear tracking shot following the kitten toward the warm doorway',
                'ambience': 'soft footsteps on pavement and distant city hum, no voices',
                'lines': [('zoo_cat', '顺着水汽走，准没错', 'confident and light'),
                          ('zoo_cat', '下班就能去，正好', 'pleased and clear')],
            },
            {
                'title': '门口接应：老周讲七十分钟', 'scene_name': '暖木前台大堂',
                'scene_lock': 'The real warm contemporary bathhouse lobby from the supplied photo, pale wood lattice ceiling, beige stone front desk, warm amber wall lamps and blank landscape artwork, vertical 9:16 composition',
                'mode': 'comfy_i2i', 'ref': 'photo_05', 'cast': ['zoo_cat', 'regular_guest'],
                'composition': 'vertical 9:16 medium two-shot at the beige stone front desk: the silver tabby kitten on the near edge of the desk on the left, Lao Zhou in a plain light grey bathrobe on the right, blank warm wall behind',
                'shot_type': 'medium two-shot',
                'action': 'The silver tabby kitten hops lightly onto the near edge of the beige stone desk and looks up at Lao Zhou, who turns with a knowing smile and answers; the kitten asks one short line and Lao Zhou replies one short line, both lips moving naturally in sync, no one else in frame',
                'camera': 'Steady eye-level medium two-shot with a very slow drift toward the two faces',
                'ambience': 'quiet lobby room tone and faint distant water sound, no other voices',
                'lines': [('zoo_cat', '第一次来，怎么泡', 'curious and polite'),
                          ('regular_guest', '七十分钟，交给我', 'warm low and reassuring')],
            },
            {
                'title': '前台一问一答：随时退', 'scene_name': '暖木前台大堂 / 近景',
                'scene_lock': 'The same real warm contemporary bathhouse lobby front desk, pale wood lattice ceiling, beige stone counter, warm amber wall lamp and completely blank wall, no readable screens, vertical 9:16 composition',
                'mode': 'comfy_i2i', 'ref': 'photo_05', 'cast': ['zoo_cat', 'front_desk'],
                'composition': 'vertical 9:16 tight over-the-shoulder close-up at the front desk: the kitten head and shoulders large on the left, exactly one front desk attendant in a dark charcoal uniform large on the right, plain warm wall behind',
                'shot_type': 'tight over-the-shoulder close-up',
                'action': 'The kitten looks up from the counter and asks one short line; the single front desk attendant in the dark charcoal uniform bends slightly with a polite nod and replies one short line with a closed-mouth smile afterwards, only these two figures in frame',
                'camera': 'Tight over-the-shoulder close-up with a slow lateral drift keeping both faces large',
                'ambience': 'quiet lobby room tone and soft paper rustle, no other voices',
                'lines': [('zoo_cat', '两百多，能退吗', 'slightly cautious'),
                          ('front_desk', '随时退，放心来', 'polite clear and neutral')],
            },
            {
                'title': '暖木 SPA 房：值了', 'scene_name': '暖木 SPA 房 / 扇形灯',
                'scene_lock': 'The real warm wood-panelled SPA treatment room with one shell-shaped amber wall lamp, one massage bed with a dark cushion, soft golden light and plain blank walls, vertical 9:16 composition',
                'mode': 'comfy_i2i', 'ref': 'photo_07', 'cast': ['zoo_cat'],
                'composition': 'vertical 9:16 medium close shot of the single silver tabby kitten curled on the dark cushion of the one massage bed under the amber shell lamp, warm wood wall behind',
                'shot_type': 'medium close shot',
                'action': 'The silver tabby kitten curls contentedly on the dark cushion under the warm amber lamp, kneads once with her front paws, half closes her amber eyes and speaks two short lines directly to the camera with deep relaxation',
                'camera': 'Very slow push-in on the kitten face, warm lamp glow steady in the background',
                'ambience': 'quiet warm room tone and very soft distant water ambience, no voices',
                'lines': [('zoo_cat', '这七十分钟，值了', 'deeply satisfied'),
                          ('zoo_cat', '泡完，真不想走', 'soft comic reluctance')],
            },
        ],
    },
    {
        'id': 'ep_02', 'title': '沙漠狐狸·沙丘尽头有间澡堂', 'pilot': False,
        'template': 'storefront_progressive', 'pacing': 'comedy_fast', 'sp': 'sp_06',
        'sps': ['sp_10', 'sp_14'], 'animal': 'desert_fox', 'seed_base': 20262200,
        'opening_card': {'file': '门头尾卡_720x1280.jpg', 'duration': 0.8, 'mode': 'overlay'},
        'hook': '沙漠狐狸大耳朵一抖：这风太干，得找个有蒸汽的地方',
        'summary': '5 镜约 30 秒，1.7x 快节奏：门头/门口环境交代→沙漠狐狸进店→老周讲桑拿汗蒸→店员补随时退→桑拿房体验收尾。门头递进模板开场，动物主角与老周、店员各有一段一问一答，画面不出招牌文字。',
        'tail': '顺风顺水 · 沙漠来客不想走',
        'style_mid': 'pale desert sand and dry golden dunes transitioning to warm amber bathhouse light and soft steam',
        'shots': [
            {
                'title': '门口环境：风太干', 'scene_name': '浴场玻璃门入口 / 店外',
                'scene_lock': 'A clean contemporary bathhouse glass entrance and doorway seen from outside with plain dark metal frames, completely blank glass and blank exterior wall, warm amber interior light and a thin ribbon of steam at the door gap, no signs or notices anywhere, vertical 9:16 composition',
                'mode': 'comfy_t2i', 'cast': ['desert_fox'],
                'composition': 'vertical 9:16 low wide establishing shot of the blank glass entrance with the single small fennec fox sitting on the pale stone step in the foreground, oversized ears lifted, dry sand dust on her fur',
                'shot_type': 'low wide establishing shot',
                'action': 'The single fennec fox sits on the pale stone step before the blank glass entrance, shakes dry sand dust from her fur and turns her oversized ears toward the thin warm steam at the door, then speaks two short lines to the camera',
                'camera': 'Slow low wide push-in from the doorway exterior toward the fox and the blank glass doors',
                'ambience': 'dry desert wind and very faint warm room hum behind the glass, no voices',
                'lines': [('desert_fox', '这风太干，受不了', 'dry comic complaint'),
                          ('desert_fox', '门口有蒸汽，进去', 'eager and clear')],
            },
            {
                'title': '进店第一层环境：先冲冲', 'scene_name': '暖木前台大堂',
                'scene_lock': 'The real warm contemporary bathhouse lobby from the supplied photo, pale wood lattice ceiling, beige stone front desk, warm amber wall lamps and blank landscape artwork, vertical 9:16 composition',
                'mode': 'comfy_i2i', 'ref': 'photo_05', 'cast': ['desert_fox'],
                'composition': 'vertical 9:16 low medium shot of the single fennec fox walking across the pale stone lobby floor, oversized ears and single bushy tail clearly visible, warm wood lattice ceiling above',
                'shot_type': 'low medium tracking shot',
                'action': 'The fennec fox pads across the pale stone lobby floor, pauses to shake the last sand from her pale fur and looks around the warm wood lattice ceiling, then speaks two short lines to the camera',
                'camera': 'Low steady tracking shot beside the fox as she crosses the lobby',
                'ambience': 'quiet lobby room tone and soft paw steps on stone, no voices',
                'lines': [('desert_fox', '沙子全沾身上了', 'amused and light'),
                          ('desert_fox', '先冲一冲，再去蒸', 'practical and clear')],
            },
            {
                'title': '桑拿房外：老周说解乏', 'scene_name': '桑拿房 / 暖木长凳',
                'scene_lock': 'The real warm all-wood sauna room with two tiers of pale wooden benches, a round ceiling downlight and soft slanted daylight across the wood, blank walls, vertical 9:16 composition',
                'mode': 'comfy_i2i', 'ref': 'photo_09', 'cast': ['desert_fox', 'regular_guest'],
                'composition': 'vertical 9:16 medium two-shot on the lower pale wooden bench: the fennec fox sitting on the left with ears upright, Lao Zhou in a plain light grey bathrobe seated on the right, warm wood wall behind',
                'shot_type': 'seated medium two-shot',
                'action': 'The fennec fox hops onto the lower wooden bench and looks at Lao Zhou with a questioning tilt of her large ears; Lao Zhou leans back comfortably and answers one short line, both lips moving in sync, no one else in frame',
                'camera': 'Steady seated medium two-shot with a slow drift along the wooden bench',
                'ambience': 'quiet warm wood room tone and faint steam hiss, no other voices',
                'lines': [('desert_fox', '哪儿最解乏', 'curious and quick'),
                          ('regular_guest', '桑拿汗蒸，坐一会儿', 'warm low and matter-of-fact')],
            },
            {
                'title': '前台一问一答：随时退', 'scene_name': '暖木前台大堂 / 近景',
                'scene_lock': 'The same real warm contemporary bathhouse lobby front desk, beige stone counter, warm amber wall lamp, pale wood lattice ceiling and completely blank wall, no readable screens, vertical 9:16 composition',
                'mode': 'comfy_i2i', 'ref': 'photo_05', 'cast': ['desert_fox', 'front_desk'],
                'composition': 'vertical 9:16 tight over-the-shoulder close-up at the front desk: the fennec fox head with oversized ears large on the left, exactly one front desk attendant in a dark charcoal uniform large on the right',
                'shot_type': 'tight over-the-shoulder close-up',
                'action': 'The fennec fox rises on her hind paws at the counter and asks one short line; the single front desk attendant nods politely and replies one short line, then closes her mouth, only these two figures in frame',
                'camera': 'Tight over-the-shoulder close-up with a very slow lateral drift',
                'ambience': 'quiet lobby room tone, no other voices',
                'lines': [('desert_fox', '不合适能退吗', 'slightly skeptical'),
                          ('front_desk', '随时退，放心', 'polite clear and neutral')],
            },
            {
                'title': '桑拿房体验：不想走', 'scene_name': '桑拿房 / 暖木长凳',
                'scene_lock': 'The same real warm all-wood sauna room with two tiers of pale wooden benches, a round ceiling downlight, soft slanted daylight and gentle steam, blank walls, vertical 9:16 composition',
                'mode': 'comfy_i2i', 'ref': 'photo_09', 'cast': ['desert_fox'],
                'composition': 'vertical 9:16 medium close shot of the single fennec fox stretched out on the lower pale wooden bench, ears relaxed and single bushy tail draped along the wood, warm steam drifting past',
                'shot_type': 'medium close shot',
                'action': 'The fennec fox stretches out on the warm wooden bench, eyes half closed, oversized ears slowly relaxing as gentle steam drifts past, then speaks two short lines to the camera with deep comic relief',
                'camera': 'Very slow push-in on the fox face through drifting steam',
                'ambience': 'soft warm wood room tone and gentle steam hiss, no voices',
                'lines': [('desert_fox', '蒸完，真不想走', 'deeply relaxed'),
                          ('desert_fox', '去了舍不得走，真的', 'soft comic reluctance')],
            },
        ],
    },
    {
        'id': 'ep_03', 'title': '丹顶鹤·落进蓝色马赛克', 'pilot': False,
        'template': 'ambient_showcase', 'pacing': 'ambient_chill', 'sp': 'sp_04',
        'sps': ['sp_05', 'sp_07'], 'animal': 'red_crowned_crane', 'seed_base': 20262300,
        'hook': '一只丹顶鹤收起翅膀：飞了三千里，就为这一池温水',
        'summary': '5 镜约 50 秒，1.0x 原速治愈氛围：云端飞行→落在休息大厅山水墙前→老周轻声讲蓝色大浴池→店员指向暖木 SPA 房与扇形灯→池边长时间静谧体验。台词短而慢，重环境质感与信任感，三人各有一次交流，画面不出招牌文字。',
        'tail': '顺风顺水 · 飞再远也要泡',
        'style_mid': 'cool pale blue open sky and soft cloud light transitioning to warm amber bathhouse light and blue mosaic water',
        'shots': [
            {
                'title': '云端：飞了三千里', 'scene_name': '高空云层 / 晨光',
                'scene_lock': 'A wide quiet high-altitude sky with soft layered pale clouds and cool early morning light, no birds, no aircraft, no buildings, no text, vertical 9:16 composition',
                'mode': 'comfy_t2i', 'cast': ['red_crowned_crane'],
                'composition': 'vertical 9:16 wide side profile of the single red-crowned crane gliding through soft cloud light, long neck extended, wide white wings with black tips fully spread, red crown clearly visible',
                'shot_type': 'wide aerial side profile',
                'action': 'The single red-crowned crane glides calmly through the soft cloud light with slow steady wingbeats, turns her long neck slightly toward the camera and speaks two short unhurried lines',
                'camera': 'Slow wide aerial side tracking shot keeping the whole crane in frame',
                'ambience': 'high thin wind and soft air currents, no voices',
                'lines': [('red_crowned_crane', '飞了三千里，累了', 'calm dignified and unhurried'),
                          ('red_crowned_crane', '下面有股暖水汽', 'gentle and curious')],
            },
            {
                'title': '山水墙前：收起翅膀', 'scene_name': '休息大厅 / 山水墙',
                'scene_lock': 'The real calm bathhouse lounge from the supplied photo with beige walls, dark reclining chairs with pale cushions, a warm wood lattice ceiling and an ink landscape feature wall, blank of any text, vertical 9:16 composition',
                'mode': 'comfy_i2i', 'ref': 'photo_03', 'cast': ['red_crowned_crane'],
                'composition': 'vertical 9:16 full-body medium shot of the single red-crowned crane standing calmly before the ink landscape feature wall, wings folded, long neck held high, dark reclining chairs to the side',
                'shot_type': 'full-body medium shot',
                'action': 'The red-crowned crane folds her wide white wings slowly and stands still before the ink landscape wall, lowering her long neck once to look at the pale cushions, then speaks two short gentle lines to the camera',
                'camera': 'Very slow steady push-in from the lounge chairs toward the standing crane',
                'ambience': 'quiet lounge room tone and very soft distant water ambience, no voices',
                'lines': [('red_crowned_crane', '这面山水墙，安静', 'soft and appreciative'),
                          ('red_crowned_crane', '收起翅膀，歇一歇', 'calm and unhurried')],
            },
            {
                'title': '池边与老周：慢慢泡', 'scene_name': '蓝色马赛克大浴池',
                'scene_lock': 'The real blue mosaic pool hall from the supplied photo with a large blue mosaic pool, grey granite pool edge, pale wood ceiling with recessed downlights and soft steam, blank tiled walls, vertical 9:16 composition',
                'mode': 'comfy_i2i', 'ref': 'photo_02', 'cast': ['red_crowned_crane', 'regular_guest'],
                'composition': 'vertical 9:16 medium two-shot at the grey granite pool edge: the red-crowned crane standing tall on the left with folded wings, Lao Zhou in a plain light grey bathrobe seated on the right, blue mosaic water and steam behind',
                'shot_type': 'medium two-shot at pool edge',
                'action': 'The crane dips the tip of her long beak toward the blue mosaic water and looks to Lao Zhou, who answers one short gentle line with a small sure nod; the crane asks one short line, both lips moving in sync, no one else in frame',
                'camera': 'Slow settled medium two-shot at pool height, steam drifting across the frame',
                'ambience': 'gentle warm water lapping and quiet pool hall room tone, no other voices',
                'lines': [('red_crowned_crane', '这池水，蓝得好看', 'calm and appreciative'),
                          ('regular_guest', '马赛克大浴池，慢慢泡', 'warm low and reassuring')],
            },
            {
                'title': '暖木房与店员：扇形灯', 'scene_name': '暖木 SPA 房 / 扇形灯',
                'scene_lock': 'The real warm wood-panelled SPA treatment room with one shell-shaped amber wall lamp, one massage bed with a dark cushion, soft golden light and plain blank walls, vertical 9:16 composition',
                'mode': 'comfy_i2i', 'ref': 'photo_07', 'cast': ['red_crowned_crane', 'front_desk'],
                'composition': 'vertical 9:16 tight over-the-shoulder close-up in the warm SPA room: the crane long neck and red crown large on the left, exactly one front desk attendant in a dark charcoal uniform large on the right, amber shell lamp glowing behind',
                'shot_type': 'tight over-the-shoulder close-up',
                'action': 'The crane bends her long neck slightly toward the amber shell lamp and asks one short line; the single front desk attendant gestures gently toward the warm wood room and replies one short line, then stays silent, only these two figures in frame',
                'camera': 'Tight over-the-shoulder close-up with a very slow lateral drift',
                'ambience': 'quiet warm room tone, no other voices',
                'lines': [('red_crowned_crane', '里头还有暖木房？', 'gentle and curious'),
                          ('front_desk', '扇形灯下，安静些', 'polite clear and soft')],
            },
            {
                'title': '池边静谧：飞得值', 'scene_name': '蓝色马赛克大浴池 / 近景',
                'scene_lock': 'The same real blue mosaic pool with steaming pale blue water, grey granite edge, pale tiled wall and soft recessed downlights, completely blank of text, vertical 9:16 composition',
                'mode': 'comfy_i2i', 'ref': 'photo_02', 'cast': ['red_crowned_crane'],
                'composition': 'vertical 9:16 medium close shot of the single red-crowned crane standing at the pool edge with wings fully folded, red crown bright against the pale steam, blue mosaic water filling the lower frame',
                'shot_type': 'medium close shot',
                'action': 'The crane stands perfectly still in the warm steam with her wings folded, lowers her long neck to rest almost parallel to the water, closes her eyes briefly and speaks two short calm lines',
                'camera': 'Very slow push-in on the crane head with steam drifting across the lens',
                'ambience': 'gentle warm water lapping and quiet pool hall room tone, no voices',
                'lines': [('red_crowned_crane', '翅膀都不想抬了', 'deeply calm'),
                          ('red_crowned_crane', '这趟，飞得值', 'soft satisfied and unhurried')],
            },
        ],
    },
    {
        'id': 'ep_04', 'title': '土拨鼠·从地洞钻进洗漱区', 'pilot': False,
        'template': 'ip_series', 'pacing': 'vlog_standard', 'sp': 'sp_08',
        'sps': ['sp_11', 'sp_10'], 'animal': 'groundhog', 'seed_base': 20262400,
        'hook': '土拨鼠从洞口探头：下面太挤，上面居然能洗澡',
        'summary': '5 镜约 39 秒，1.3x 标准探店语速：洞口探头→钻出地面抖土→更衣柜前与老周一问一答→洗漱区与店员一问一答讲过期不怕、随时退→梳妆镜前收尾。常驻老周与店员串场，动物主角换成本集土拨鼠，画面不出招牌文字。',
        'tail': '顺风顺水 · 出土先洗个澡',
        'style_mid': 'earthy brown burrow soil and soft green grass transitioning to clean pale tile and warm amber bathhouse light',
        'shots': [
            {
                'title': '洞口探头：下面太挤', 'scene_name': '草地土洞 / 清晨',
                'scene_lock': 'A low grassy earth bank at soft morning light with one small round burrow hole, loose brown soil and short green grass, completely empty of other animals and people, no text, vertical 9:16 composition',
                'mode': 'comfy_t2i', 'cast': ['groundhog'],
                'composition': 'vertical 9:16 low medium close shot of the single brown groundhog poking his head and shoulders out of the round burrow hole, front paws on the soil rim, buff muzzle and front teeth clearly visible',
                'shot_type': 'low medium close shot',
                'action': 'The single groundhog pushes his head and shoulders out of the burrow, blinks in the morning light, twitches his buff muzzle and speaks two short earnest lines directly to the camera',
                'camera': 'Slow low push-in on the burrow hole and the groundhog face',
                'ambience': 'soft breeze over grass and faint soil rustle, no voices',
                'lines': [('groundhog', '下面太挤，喘不过气', 'earnest comic complaint'),
                          ('groundhog', '上头，居然能洗澡', 'surprised and clear')],
            },
            {
                'title': '钻出地面：抖抖土', 'scene_name': '草地土洞 / 洞口外',
                'scene_lock': 'The same low grassy earth bank with one small round burrow hole and loose brown soil, soft morning light, short green grass and a clean pale path leading away, no people, no text, vertical 9:16 composition',
                'mode': 'comfy_t2i', 'cast': ['groundhog'],
                'composition': 'vertical 9:16 low rear tracking shot of the single round brown groundhog waddling away from the burrow toward the clean pale path, short bushy tail and sturdy forepaws visible, soil dust behind him',
                'shot_type': 'low rear tracking shot',
                'action': 'The groundhog climbs fully out of the hole, shakes soil dust from his chestnut fur with one quick full-body wiggle, then waddles toward the pale path and speaks two short lines over his shoulder',
                'camera': 'Low steady rear tracking shot following the groundhog along the pale path',
                'ambience': 'soft paw steps on grass and light breeze, no voices',
                'lines': [('groundhog', '一身土，得冲冲', 'practical and earnest'),
                          ('groundhog', '顺着这条路，走', 'determined and clear')],
            },
            {
                'title': '更衣柜前与老周', 'scene_name': '洗漱 / 更衣区',
                'scene_lock': 'The real clean bathhouse changing and grooming area from the supplied photo with light wood cabinets, a grey double-basin vanity, square mirrors and a warm pale ceiling, blank of any text, vertical 9:16 composition',
                'mode': 'comfy_i2i', 'ref': 'photo_08', 'cast': ['groundhog', 'regular_guest'],
                'composition': 'vertical 9:16 medium two-shot beside the light wood lockers: the brown groundhog standing on his hind paws on the left, Lao Zhou in a plain light grey bathrobe on the right holding a folded white towel, pale vanity behind',
                'shot_type': 'medium two-shot',
                'action': 'The groundhog rises on his hind paws beside the light wood lockers and looks up at Lao Zhou with a questioning tilt; Lao Zhou gestures gently toward the cabinet and answers one short line, both lips moving in sync, no one else in frame',
                'camera': 'Steady eye-level medium two-shot with a very slow drift toward the two faces',
                'ambience': 'quiet grooming area room tone and soft towel rustle, no other voices',
                'lines': [('groundhog', '更衣柜在哪边', 'earnest and polite'),
                          ('regular_guest', '跟着我，先放东西', 'warm low and reassuring')],
            },
            {
                'title': '洗漱区与店员：过期不怕', 'scene_name': '洗漱 / 梳妆区 / 近景',
                'scene_lock': 'The same real clean bathhouse grooming area with a grey double-basin vanity, square mirrors, light wood cabinets, warm pale ceiling and completely blank walls, no readable screens, vertical 9:16 composition',
                'mode': 'comfy_i2i', 'ref': 'photo_08', 'cast': ['groundhog', 'front_desk'],
                'composition': 'vertical 9:16 tight over-the-shoulder close-up at the vanity: the groundhog head with round ears and front teeth large on the left, exactly one front desk attendant in a dark charcoal uniform large on the right, plain mirror behind',
                'shot_type': 'tight over-the-shoulder close-up',
                'action': 'The groundhog rests his front paws on the vanity edge and asks one short worried line; the single front desk attendant gives a small polite nod and replies one short reassuring line, only these two figures in frame',
                'camera': 'Tight over-the-shoulder close-up with a slow lateral drift',
                'ambience': 'quiet grooming area room tone and very soft water trickle, no other voices',
                'lines': [('groundhog', '过期了怎么办', 'slightly worried'),
                          ('front_desk', '过期不怕，随时退', 'polite clear and reassuring')],
            },
            {
                'title': '梳妆镜前：蓬松多了', 'scene_name': '洗漱 / 梳妆区',
                'scene_lock': 'The same real clean bathhouse grooming area with a grey double-basin vanity, square mirrors, light wood cabinets and warm pale light, blank of any text, vertical 9:16 composition',
                'mode': 'comfy_i2i', 'ref': 'photo_08', 'cast': ['groundhog'],
                'composition': 'vertical 9:16 medium close shot of the single brown groundhog sitting up before the square vanity mirror, chestnut fur freshly fluffed, front paws on the vanity edge, warm pale light on his face',
                'shot_type': 'medium close shot',
                'action': 'The groundhog sits before the square mirror, pats his freshly fluffed chestnut fur with both front paws, blinks at his own reflection and speaks two short pleased lines to the camera',
                'camera': 'Very slow push-in on the groundhog face with the mirror glow behind',
                'ambience': 'quiet grooming area room tone, no voices',
                'lines': [('groundhog', '洗完，蓬松多了', 'pleased and earnest'),
                          ('groundhog', '这洞口，值当', 'warm comic approval')],
            },
        ],
    },
    {
        'id': 'ep_05', 'title': '山顶猴子·被手法按服了', 'pilot': False,
        'template': 'hook_first', 'pacing': 'comedy_fast', 'sp': 'sp_03',
        'sps': ['sp_12', 'sp_09'], 'animal': 'mountain_monkey', 'seed_base': 20262500,
        'hook': '山顶猴子揉着肩膀：爬了一天山，这手法比攀岩管用',
        'summary': '5 镜约 30 秒，1.7x 快节奏：山顶揉肩反差钩子→顺着山路奔向城里→按摩床边与老周一问一答讲一人一床一技师→前台与店员一问一答确认能送兄弟与两百多→按摩床体验收尾。全片只有动物主角、老周、店员交互，画面不出招牌文字。',
        'tail': '顺风顺水 · 猴子也叫好',
        'style_mid': 'cool grey mountain rock and bright high-altitude daylight transitioning to warm amber bathhouse light',
        'shots': [
            {
                'title': '山顶揉肩：爬一天山', 'scene_name': '山顶岩石 / 白天',
                'scene_lock': 'An open high mountain summit of pale grey rock under bright clear daylight with a distant soft city haze below, no other animals, no people, no signboards, no text, vertical 9:16 composition',
                'mode': 'comfy_t2i', 'cast': ['mountain_monkey'],
                'composition': 'vertical 9:16 low medium shot of the single tawny macaque sitting on a pale grey summit rock, pink face squinting, one hand reaching over his own shoulder, single tail curled behind him, distant city haze below',
                'shot_type': 'low medium shot',
                'action': 'The single macaque sits on the summit rock, rolls his shoulder and rubs it with one hand, grimaces comically at the stiffness, then speaks two short lively lines directly to the camera',
                'camera': 'Slow low push-in on the macaque face with the hazy valley behind',
                'ambience': 'high thin mountain wind and distant valley hum, no voices',
                'lines': [('mountain_monkey', '爬一天山，肩报废', 'lively comic complaint'),
                          ('mountain_monkey', '听说下面能按按', 'mischievous and eager')],
            },
            {
                'title': '山路奔向城里', 'scene_name': '山间石阶 / 下行',
                'scene_lock': 'A clean descending stone mountain path between pale grey rocks with a distant softly glowing city below, bright clear daylight, completely empty of people and animals, no signboards, no text, vertical 9:16 composition',
                'mode': 'comfy_t2i', 'cast': ['mountain_monkey'],
                'composition': 'vertical 9:16 low rear tracking shot of the single tawny macaque bounding down the stone path toward the distant city, long agile limbs and single tail clearly visible',
                'shot_type': 'low rear tracking shot',
                'action': 'The macaque bounds down the empty stone path with quick agile strides, glances back over his shoulder at the camera once and speaks two short eager lines',
                'camera': 'Fast low rear tracking shot following the macaque downhill',
                'ambience': 'quick paw steps on stone and thin mountain wind, no voices',
                'lines': [('mountain_monkey', '顺着山路，快下去', 'lively and urgent'),
                          ('mountain_monkey', '两百多，试试看', 'playful and clear')],
            },
            {
                'title': '按摩床边与老周：一人一床一技师', 'scene_name': '淋浴隔间 / 按摩床区',
                'scene_lock': 'The real bright clean bathhouse treatment area from the supplied photo with a row of frosted glass shower partitions and several pale blue massage beds on a light grey floor, blank walls, vertical 9:16 composition',
                'mode': 'comfy_i2i', 'ref': 'photo_04', 'cast': ['mountain_monkey', 'regular_guest'],
                'composition': 'vertical 9:16 medium two-shot beside one pale blue massage bed: the tawny macaque perched on the bed edge on the left, Lao Zhou in a plain light grey bathrobe standing on the right, frosted glass partitions behind',
                'shot_type': 'medium two-shot',
                'action': 'The macaque perches on the edge of the pale blue massage bed and rolls his shoulder with a questioning look; Lao Zhou answers one short knowing line with a small open-hand gesture, both lips moving in sync, no one else in frame',
                'camera': 'Steady medium two-shot with a slow drift along the massage bed',
                'ambience': 'quiet treatment area room tone and very soft distant water ambience, no other voices',
                'lines': [('mountain_monkey', '这手法，谁教的', 'mischievous and impressed'),
                          ('regular_guest', '一人一床一技师', 'warm low and matter-of-fact')],
            },
            {
                'title': '前台与店员：能送兄弟', 'scene_name': '暖木前台大堂 / 近景',
                'scene_lock': 'The real warm contemporary bathhouse lobby front desk with beige stone counter, pale wood lattice ceiling, warm amber wall lamp and completely blank wall, no readable screens, vertical 9:16 composition',
                'mode': 'comfy_i2i', 'ref': 'photo_05', 'cast': ['mountain_monkey', 'front_desk'],
                'composition': 'vertical 9:16 tight over-the-shoulder close-up at the front desk: the macaque head with pink face large on the left, exactly one front desk attendant in a dark charcoal uniform large on the right, plain warm wall behind',
                'shot_type': 'tight over-the-shoulder close-up',
                'action': 'The macaque leans both hands on the beige stone counter and asks one short eager line; the single front desk attendant nods politely and replies one short line, then closes her mouth, only these two figures in frame',
                'camera': 'Tight over-the-shoulder close-up with a slow lateral drift',
                'ambience': 'quiet lobby room tone, no other voices',
                'lines': [('mountain_monkey', '能带兄弟来吗', 'lively and hopeful'),
                          ('front_desk', '能送兄弟，随时退', 'polite clear and neutral')],
            },
            {
                'title': '按摩床体验：服了', 'scene_name': '淋浴隔间 / 按摩床区',
                'scene_lock': 'The same real bright clean bathhouse treatment area with pale blue massage beds, frosted glass shower partitions, light grey floor and soft warm light, blank of any text, vertical 9:16 composition',
                'mode': 'comfy_i2i', 'ref': 'photo_04', 'cast': ['mountain_monkey'],
                'composition': 'vertical 9:16 medium close shot of the single tawny macaque lying face down on one pale blue massage bed, pink face turned toward the camera, shoulders visibly relaxed, single tail hanging loosely',
                'shot_type': 'medium close shot',
                'action': 'The macaque lies face down on the pale blue massage bed, lets his shoulders drop completely, closes his eyes with a blissful grin and speaks two short satisfied lines directly to the camera',
                'camera': 'Very slow push-in on the relaxed macaque face',
                'ambience': 'quiet treatment area room tone and very soft distant water ambience, no voices',
                'lines': [('mountain_monkey', '这手劲，服了', 'comic surrender'),
                          ('mountain_monkey', '下山，就为这一下', 'lively satisfied approval')],
            },
        ],
    },
]

for e in EPS:
    ep_dir = ROOT / f"{e['id']}_{e['title']}"
    if not ep_dir.is_dir():
        raise SystemExit(f'缺少集目录: {ep_dir}')
    out = ep_dir / 'episode.json'
    out.write_text(json.dumps(build_episode(e), ensure_ascii=False, indent=2), encoding='utf-8')
    print(f"{e['id']} -> {out} ({len(e['shots'])} 镜, 主角 {e['animal']})")
