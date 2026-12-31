"""Rewrite problem shots to foreground medium shots (like historical passing episodes) and compile."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipeline"))

from orchestrator import save
from script_v2 import compile_ready

BASE = ROOT / "视频项目" / "顺风顺水休闲洗浴" / "新灵感独立3条"

# Per (episode_dir, shot_id): new composition/action, cast_position, scene, denoise, kf_extra, ref_crop
FIXES = {
    ("ep_01_同一晚两种耗法", "shot_01"): {
        "scene": "Close view beside a blue mosaic pool: a broad speckled grey granite pool rim in the lower foreground, rippling blue mosaic water behind it, warm round ceiling lights reflecting on the surface and glass shower stalls far in the background.",
        "comp": "Medium close-up. Lao Zhou sits ON the wide grey granite pool rim in the foreground, chest-up and waist-up filling the lower half of the frame, blue mosaic water and warm reflections directly behind him. He faces the camera.",
        "pos": "foreground left-center, seated on the wide granite pool rim facing the camera, waist-up medium shot, a middle-aged Chinese man around 45 with short black hair and a closed light grey cotton bathrobe",
        "denoise": 0.55,
        "kf": "The man is seated in the near foreground in front of the pool, never far away and never in the water. Keep blue mosaic tiles and grey granite.",
        "crop": None,
    },
    ("ep_01_同一晚两种耗法", "shot_03"): {
        "scene": "Close view of a blue mosaic pool edge: a broad speckled grey granite rim across the lower frame, blue mosaic water and warm light reflections behind it.",
        "comp": "Medium close-up. Lao Zhou sits on the wide grey granite pool rim in the near foreground, leaning forward slightly with one hand resting on the dry stone rim beside his hip. Blue mosaic water fills the background.",
        "pos": "foreground center-left, seated on the wide granite pool rim facing the lens, a middle-aged Chinese man around 45 with short black hair and a closed light grey cotton bathrobe",
        "denoise": 0.55,
        "kf": "Foreground medium shot of one man seated on the stone pool rim, blue mosaic water behind him, natural proportions, one person only.",
        "crop": None,
    },
    ("ep_01_同一晚两种耗法", "shot_06"): {
        "scene": "A warm wood treatment room with one cream massage bed, a sage green pillow, a folded charcoal towel and one glowing fan-shaped shell wall lamp on dark brown landscape wallpaper.",
        "comp": "Medium shot. Lao Zhou sits on the near edge of the cream massage bed in the foreground, facing the camera and patting the folded towel beside him. The fan-shaped shell lamp and brown landscape wall are directly behind his shoulder.",
        "pos": "foreground left-center, seated on the near edge of the cream massage bed facing the camera, a middle-aged Chinese man around 45 with short black hair and a closed light grey cotton bathrobe",
        "denoise": 0.5,
        "kf": "Foreground medium shot, one man seated in front of the bed, keep the glowing fan-shaped wall lamp unchanged behind him, no ceiling pendant.",
        "crop": None,
    },
    ("ep_01_同一晚两种耗法", "shot_07"): {
        "scene": "A dim rest lounge with rows of white daybeds, dark green pillows, folded grey towels and parallel dark wooden ceiling slats.",
        "comp": "Medium shot. Lao Zhou sits upright on the edge of the nearest white daybed in the foreground, hands resting on his knees, facing the camera. Other white daybeds recede softly behind him.",
        "pos": "foreground center, seated on the edge of the nearest white daybed, waist-up medium shot, a middle-aged Chinese man around 45 with short black hair and a closed light grey cotton bathrobe",
        "denoise": 0.55,
        "kf": "One single man seated in the foreground on a white daybed, large and clear in frame, no second person, no person behind him.",
        "crop": {"x": 0.0, "y": 0.12, "w": 0.39, "h": 0.88},
    },
    ("ep_01_同一晚两种耗法", "shot_08"): {
        "scene": "A warm wood treatment room with one cream massage bed, a sage green pillow, a folded charcoal towel and one glowing fan-shaped shell wall lamp on dark brown landscape wallpaper.",
        "comp": "Medium close-up. Lao Zhou sits on the near edge of the cream massage bed facing the camera directly, smiling, chest and head occupying the center of the frame. The fan-shaped shell wall lamp glows softly above and behind his shoulder.",
        "pos": "foreground center, seated on the near edge of the cream bed facing the camera, a middle-aged Chinese man around 45 with short black hair and a closed light grey cotton bathrobe",
        "denoise": 0.5,
        "kf": "Foreground medium close-up of one smiling man centered in frame, glowing fan-shaped shell lamp behind his shoulder, never hidden behind furniture or walls.",
        "crop": None,
    },
    ("ep_02_工牌还在外套先飞", "shot_01"): {
        "scene": "A warm wood locker room with wooden locker doors along the wall, open cubbies of folded white towels and a wood-framed vanity.",
        "comp": "Medium shot. Lao Zhou stands in the foreground directly in front of the wooden lockers, waist-up and facing the camera with a relaxed smile, one hand resting near the locker handle. Warm wood lockers fill the background behind him, not hidden behind a counter.",
        "pos": "foreground center, standing directly in front of the wooden lockers, waist-up medium shot, a middle-aged Chinese man around 45 with short black hair and a closed light grey cotton bathrobe",
        "denoise": 0.6,
        "kf": "Foreground medium shot of one man standing right in front of the wood lockers, full head and torso visible, lockers directly behind him, no counter in front of him.",
        "crop": {"x": 0.0, "y": 0.0, "w": 0.52, "h": 1.0},
    },
    ("ep_02_工牌还在外套先飞", "shot_03"): {
        "scene": "Close view beside a blue mosaic pool: broad speckled grey granite pool rim in the lower foreground, rippling blue mosaic water behind it with warm ceiling reflections.",
        "comp": "Medium close-up. Lao Zhou sits ON the wide grey granite pool rim in the foreground, leaning slightly forward with relaxed shoulders, chest-up and waist-up in the near half of the frame. Blue mosaic water fills the background behind him.",
        "pos": "foreground left-center, seated on the wide granite pool rim, waist-up medium shot, a middle-aged Chinese man around 45 with short black hair and a closed light grey cotton bathrobe",
        "denoise": 0.55,
        "kf": "One man seated in the near foreground on the stone rim, blue mosaic water directly behind him, waist-up framing, no one else in frame.",
        "crop": None,
    },
    ("ep_02_工牌还在外套先飞", "shot_04"): {
        "scene": "A dim rest lounge with rows of white daybeds, dark green pillows, folded grey towels and parallel dark wooden ceiling slats.",
        "comp": "Medium shot. Lao Zhou sits on the near edge of the front white daybed, one hand resting on a dark green pillow beside him, looking toward the camera. White daybeds and wooden ceiling slats frame the background.",
        "pos": "foreground left-center, seated on the near white daybed, waist-up medium shot, a middle-aged Chinese man around 45 with short black hair and a closed light grey cotton bathrobe",
        "denoise": 0.55,
        "kf": "One single man seated in the near foreground on a white daybed, chest and head clearly visible above the mattress, no extra people.",
        "crop": {"x": 0.0, "y": 0.12, "w": 0.39, "h": 0.88},
    },
    ("ep_02_工牌还在外套先飞", "shot_07"): {
        "scene": "A dim rest lounge with rows of white daybeds, dark green pillows, folded grey towels and parallel dark wooden ceiling slats.",
        "comp": "Medium shot. Lao Zhou sits comfortably on the edge of the nearest white daybed in the foreground, leaning back slightly and turning his face to the camera. Neat rows of white beds and dark wood ceiling slats recede behind him.",
        "pos": "foreground center, seated on the nearest white daybed facing the camera, waist-up medium shot, a middle-aged Chinese man around 45 with short black hair and a closed light grey cotton bathrobe",
        "denoise": 0.55,
        "kf": "One single man seated in the foreground on a white daybed, centered, natural size relative to the bed, no second person.",
        "crop": {"x": 0.0, "y": 0.12, "w": 0.39, "h": 0.88},
    },
    ("ep_02_工牌还在外套先飞", "shot_08"): {
        "scene": "A warm wood treatment room with one cream massage bed, a sage green pillow and one glowing fan-shaped shell wall lamp on dark brown landscape wallpaper.",
        "comp": "Medium close-up. Lao Zhou sits on the near edge of the cream massage bed facing the camera directly, nodding with a warm confident smile, head and chest centered in frame. The fan-shaped shell wall lamp glows behind his shoulder.",
        "pos": "foreground center, seated on the near edge of the cream bed facing the camera, a middle-aged Chinese man around 45 with short black hair and a closed light grey cotton bathrobe",
        "denoise": 0.5,
        "kf": "Foreground medium close-up of one smiling man centered in frame, keep the glowing fan-shaped wall lamp behind him, no ceiling pendant, no extra person.",
        "crop": None,
    },
    ("ep_03_肩峰抬到一半僵住", "shot_02"): {
        "scene": "Close view beside a blue mosaic pool: broad speckled grey granite pool rim in the lower foreground, rippling blue mosaic water behind it with warm ceiling reflections.",
        "comp": "Medium close-up. Lao Zhou sits on the wide grey granite pool rim in the foreground, slowly lowering one raised arm toward his side, head and shoulders clearly above the blue mosaic water behind him.",
        "pos": "foreground left-center, seated on the wide granite pool rim, waist-up medium shot, a middle-aged Chinese man around 45 with short black hair and a closed light grey cotton bathrobe",
        "denoise": 0.55,
        "kf": "One man seated on the stone rim in the near foreground, blue mosaic water behind him, never inside the pool water, single person.",
        "crop": None,
    },
    ("ep_03_肩峰抬到一半僵住", "shot_04"): {
        "scene": "A warm wood treatment room with one cream massage bed, a sage green pillow and one glowing fan-shaped shell wall lamp on dark brown landscape wallpaper.",
        "comp": "Medium shot. Lao Zhou sits on the near edge of the cream massage bed in the foreground, pointing gently to his own shoulder while looking at the camera. The glowing fan-shaped shell wall lamp and brown wallpaper are directly behind him.",
        "pos": "foreground left-center, seated on the near edge of the cream bed facing the camera, a middle-aged Chinese man around 45 with short black hair and a closed light grey cotton bathrobe",
        "denoise": 0.5,
        "kf": "Foreground medium shot of one man seated in front of the bed pointing to his shoulder, glowing fan-shaped wall lamp behind him, not hidden by furniture.",
        "crop": None,
    },
}

POOL_DRY_CROP = {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0}


def apply_override(sh, field, value, reason, op="set"):
    ovs = sh.setdefault("overrides", [])
    ovs[:] = [o for o in ovs if o["field"] != field]
    ovs.append({"field": field, "op": op, "value": value, "reason": reason})


def apply_all():
    for (dirname, sid), cfg in FIXES.items():
        ep_path = BASE / dirname / "episode.json"
        doc = json.loads(ep_path.read_text(encoding="utf-8"))
        s = next(r for r in doc["shots"] if r["id"] == sid)
        s["scene"] = cfg["scene"]
        s["action"] = cfg["comp"]
        s["composition"] = cfg["comp"]
        s["cast_positions"] = {"regular_guest": cfg["pos"]}
        s["shot_type"] = "medium close-up" if "Medium close-up" in cfg["comp"] else "medium shot"
        if cfg["crop"] is not None:
            s["ref_crop"] = cfg["crop"]
        apply_override(s, "denoise", cfg["denoise"], "首帧二次修正：近景中景构图配合适度重绘")
        apply_override(
            s, "negative_extra",
            ["bald head", "shaved head", "two men", "second person", "background person", "standing in water", "extra people", "caption text", "signage"],
            "首帧二次修正：防多人、下水与光头漂移",
            op="append",
        )
        apply_override(s, "kf_extra_en", cfg["kf"] + " Lao Zhou has short neat black hair and is about 45 years old.", "首帧二次修正：前景人物与特征锁定", op="append")
        save(ep_path, doc)
    for dirname in sorted({d for d, _ in FIXES}):
        check = compile_ready(BASE / dirname / "episode.json")
        print(dirname, "errors=", check["errors"], "duration=", (check.get("duration") or {}).get("message"), flush=True)


if __name__ == "__main__":
    raise SystemExit("已停用旧版前景拼贴修补，请用同景图生图并检查承托和遮挡。")
