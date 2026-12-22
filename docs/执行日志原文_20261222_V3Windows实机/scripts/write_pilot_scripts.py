#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Phase 4：为两条 Pilot 写 v2 精简剧本（角色/剧本/对白/导演分镜）。"""
import json
from pathlib import Path

BASE = (Path(__file__).resolve().parent / "stores" / "顺风顺水休闲洗浴"
        / "campaigns" / "v3test20" / "episodes")
EP01 = BASE / "ep_01_七十分钟，够不够把一天泡掉" / "episode.json"
EP05 = BASE / "ep_05_灯光落在床上的那一秒" / "episode.json"

NO_TEXT = ("No signage, no shop name lettering, no price lists, no posters, no calligraphy, "
           "no phones, no visible screens, no subtitles, no captions, no watermark, "
           "no on-screen text of any kind.")
TWO = ("Exactly two figures in the entire frame: A-Xing and Lao Zhou; "
       "no other people, no staff, no attendant, no background figures, no silhouettes.")

ep01 = [
    {
        "id": "shot_01", "purpose": "前2秒反差钩子：把服务时长误听成排队时长",
        "scene": ("The real warm contemporary Chinese spa room from the supplied photo, glowing fan-shaped "
                  "shell wall lamp, dark brown landscape wallpaper, pale wood panels, one cream massage bed "
                  "with a sage pillow, warm amber lighting, vertical 9:16 composition"),
        "photo": "photo_07", "mode": "comfy_i2i",
        "composition": ("vertical 9:16 medium two-shot beside the cream massage bed, A-Xing on the left "
                        "with a tense office-weary posture and Lao Zhou on the right in a plain light grey bathrobe"),
        "shot_type": "medium two-shot",
        "action": ("A-Xing stands stiffly beside the cream massage bed and glances at the fan-shaped lamp, "
                   "then turns to Lao Zhou with a worried look and asks one short line; Lao Zhou answers "
                   "with a relaxed knowing smile, both lips moving naturally in sync. " + TWO),
        "gaze": "A-Xing looks at Lao Zhou; Lao Zhou looks back calmly",
        "camera": "Steady eye-level medium two-shot with a very slow push-in",
        "ambience": "quiet warm spa room tone with faint distant water sound",
        "forbidden_visuals": (NO_TEXT + " Keep both faces, hairstyle and the silver antennae identical to "
                              "the first frame. " + TWO),
        "point": "sp_01", "difficulty": "medium", "transition": "soft dissolve",
        "say": [["alien_guest", "七十分钟是罚站吗", "worried and clipped"],
                ["regular_guest", "是躺着不许走", "dry and amused"]],
    },
    {
        "id": "shot_02", "purpose": "误会解除：暖木房体验与七十分钟的服务真相",
        "scene": ("The real pale blue massage bed and glass shower partition from the supplied photo, "
                  "light grey stone wall and floor, soft steam and warm ambient light, vertical 9:16 composition"),
        "photo": "photo_04", "mode": "comfy_i2i",
        "composition": ("vertical 9:16 medium two-shot at the pale blue massage bed, A-Xing seated on the near "
                        "edge and Lao Zhou standing beside the glass partition"),
        "shot_type": "medium two-shot",
        "action": ("A-Xing slowly sits on the edge of the pale blue massage bed and lets his shoulders drop "
                   "as the warm light settles, then speaks one short line; Lao Zhou leans lightly on the "
                   "glass frame and replies one short line. " + TWO),
        "gaze": "A-Xing looks down at the bed then up at Lao Zhou",
        "camera": "Slow lateral drift from the bed edge toward the two faces",
        "ambience": "soft room tone with quiet water droplets",
        "forbidden_visuals": (NO_TEXT + " No extra limbs, no duplicated characters, no alien face on "
                              "the human character. " + TWO),
        "point": "sp_01", "difficulty": "medium", "transition": "soft dissolve",
        "say": [["alien_guest", "原来不用等", "surprised and clear"],
                ["regular_guest", "七十分钟够用", "warm and matter-of-fact"]],
    },
    {
        "id": "shot_03", "purpose": "决策理由收尾：价格与下班就能去",
        "scene": ("The same real warm contemporary Chinese spa room, glowing fan-shaped shell wall lamp, "
                  "cream massage bed and pale wood wall panels, warm amber light, vertical 9:16 composition"),
        "photo": "photo_07", "mode": "comfy_i2i",
        "composition": ("vertical 9:16 medium two-shot with A-Xing reclining on the cream massage bed and "
                        "Lao Zhou seated calmly at its far edge, fan lamp glowing above"),
        "shot_type": "medium two-shot",
        "action": ("A-Xing reclines with a relieved expression and quietly closes his eyes for a beat, then "
                   "opens them to speak one short line; Lao Zhou nods once and answers one short line, "
                   "both staying still until the take ends. " + TWO),
        "gaze": "A-Xing looks up at the fan lamp; Lao Zhou looks at A-Xing",
        "camera": "Very slow pull-back revealing the fan-shaped lamp above the bed",
        "ambience": "quiet warm spa room tone, no music",
        "forbidden_visuals": (NO_TEXT + " Keep the same facial features, hairstyle, silver antennae and "
                              "light grey bathrobe as the first frame. " + TWO),
        "point": "sp_09", "difficulty": "medium", "transition": "fade to tail card",
        "say": [["alien_guest", "两百多，泡得舒服", "pleased and relaxed"],
                ["regular_guest", "下班就能去", "warm and steady"]],
    },
]

ep05 = [
    {
        "id": "shot_01", "purpose": "扇形灯亮起，暖光扩散到壁纸与床面",
        "scene": ("The real warm contemporary Chinese spa room from the supplied photo, glowing fan-shaped "
                  "shell wall lamp, dark brown landscape wallpaper, pale wood wall panels, one cream massage "
                  "bed with a sage pillow, warm amber light, vertical 9:16 composition"),
        "photo": "photo_07", "mode": "comfy_i2i",
        "composition": ("vertical 9:16 wide two-shot of the cream massage bed under the fan-shaped lamp, "
                        "A-Xing near the bed edge on the left and Lao Zhou seated quietly on the right"),
        "shot_type": "wide two-shot",
        "action": ("Warm light from the fan-shaped lamp slowly spreads across the landscape wallpaper and "
                   "the cream bed; A-Xing looks up at the lamp without moving, Lao Zhou speaks one short "
                   "line in a low voice, then both remain still. " + TWO),
        "gaze": "A-Xing looks up at the lamp; Lao Zhou looks at the bed",
        "camera": "Very slow push-in from the wall panels toward the bed",
        "ambience": "quiet warm spa room tone with faint ventilation hum",
        "forbidden_visuals": (NO_TEXT + " Keep both faces, hairstyle, silver antennae and light grey "
                              "bathrobes identical to the first frame. " + TWO),
        "point": "sp_05", "difficulty": "low", "transition": "soft dissolve",
        "say": [["regular_guest", "先躺一会儿", "low and unhurried"]],
    },
    {
        "id": "shot_02", "purpose": "暖调延续：靠枕与木墙的细节静置",
        "scene": ("The same real warm contemporary spa room, close view of the sage pillow on the cream "
                  "massage bed, dark brown landscape wallpaper and pale wood panels, steady amber light, "
                  "vertical 9:16 composition"),
        "photo": "photo_07", "mode": "comfy_i2i",
        "composition": ("vertical 9:16 medium two-shot with the sage pillow in the foreground, A-Xing "
                        "resting on the bed behind it and Lao Zhou at the far edge"),
        "shot_type": "medium two-shot with foreground detail",
        "action": ("A-Xing slowly lowers himself onto the cream bed, the sage pillow barely moving; "
                   "he speaks one short line in a soft curious voice, then closes his mouth and stays "
                   "silent while Lao Zhou simply breathes and looks around. " + TWO),
        "gaze": "A-Xing looks at the pillow; Lao Zhou looks toward the wall panels",
        "camera": "Almost static medium shot with a barely perceptible drift",
        "ambience": "very quiet warm room tone, no music",
        "forbidden_visuals": (NO_TEXT + " No duplicated characters, no extra limbs, no reflections of "
                              "people. " + TWO),
        "point": "sp_05", "difficulty": "low", "transition": "soft dissolve",
        "say": [["alien_guest", "这里不用说话", "soft and wondering"]],
    },
    {
        "id": "shot_03", "purpose": "桑拿房斜光收束同一种暖调",
        "scene": ("The real all-wood sauna room from the supplied photo, two-tier pale wooden bench, "
                  "horizontal wood plank walls, warm ceiling downlights and a soft diagonal shaft of "
                  "daylight, vertical 9:16 composition"),
        "photo": "photo_09", "mode": "comfy_i2i",
        "composition": ("vertical 9:16 wide two-shot of the two-tier wooden bench with A-Xing and "
                        "Lao Zhou seated apart in the diagonal light"),
        "shot_type": "wide two-shot",
        "action": ("The diagonal shaft of light slowly shifts across the wooden bench while both figures "
                   "sit without getting up; Lao Zhou speaks one short line, then both stay silent and "
                   "still until the take ends. " + TWO),
        "gaze": "Both look toward the diagonal light on the floor",
        "camera": "Slow pull-back along the wooden bench",
        "ambience": "quiet wooden room tone with faint distant water sound",
        "forbidden_visuals": (NO_TEXT + " No extra people, no staff, no background figures. " + TWO),
        "point": "sp_15", "difficulty": "low", "transition": "fade to tail card",
        "say": [["regular_guest", "再待一会儿", "low and content"]],
    },
]


def main():
    for path, shots in ((EP01, ep01), (EP05, ep05)):
        ep = json.loads(path.read_text(encoding="utf-8"))
        ep["shots"] = shots
        path.write_text(json.dumps(ep, ensure_ascii=False, indent=2), encoding="utf-8")
        n_lines = sum(len(s["say"]) for s in shots)
        print(f"{ep['episode_id']}: {len(shots)} 镜 / {n_lines} 句台词 -> {path}")
        for s in shots:
            for line in s["say"]:
                assert len(line[1]) <= 12, (s["id"], line[1], len(line[1]))
                print("  ", s["id"], line[0], line[1], len(line[1]), "字")


if __name__ == "__main__":
    main()
