# -*- coding: utf-8 -*-
"""角色参考图 A/B 实验：在另建的隔离实验副本配置 A 组 / 切换 B 组。

init      建 lab 副本、登记 identity_en/references、写入 A 组单镜配置
switch-b  只把同一单镜改为 cast_reference（移除 photo/ref_crop），写入 B 组配置
不触碰 isolated/ 下用于交付的两集；不生成 H3 视频。
"""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(r"D:\video")
ACC = ROOT / "pipeline" / "_work" / "accept_20261223_103358"
ISO = ACC / "isolated"
LAB = ACC / "lab"
SRC_STORE = ISO / "stores" / "顺风顺水休闲洗浴"
LAB_STORE = LAB / "stores" / "顺风顺水休闲洗浴"
LABCAM = LAB_STORE / "campaigns" / "v3test20"
EP1 = LABCAM / "episodes" / "ep_01_七十分钟，够不够把一天泡掉"
REF_REL = "cast/A-Xing_front.jpg"
REPORT = ACC / "reports" / "角色对照"

SCENE = ("The real warm contemporary Chinese spa room from the supplied photo, glowing "
         "fan-shaped shell wall lamp, dark brown landscape wallpaper, pale wood panels, "
         "one cream massage bed with a sage pillow, warm amber lighting, vertical 9:16 composition")
ACTION = ("A-Xing stands alone beside the cream massage bed, turns his head slightly toward "
          "the glowing fan-shaped lamp and speaks one short line with natural lip movement. "
          "Exactly ONE figure in the entire frame: no other people, no staff, no attendant, "
          "no background figures, no silhouettes.")
FORBIDDEN = ("No signage, no shop name lettering, no price lists, no posters, no calligraphy, "
             "no phones, no visible screens, no subtitles, no captions, no watermark, "
             "no on-screen text of any kind. Keep the same face, hairstyle, silver antennae "
             "and light grey bathrobe as the reference. Exactly ONE figure in the entire frame.")


def sha(path):
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def excluded(name):
    return name in {"06_剪映工程", "07_交付", ".aiv-claims", "session.json"}


def init_lab():
    if LAB.exists():
        raise SystemExit("lab 已存在，拒绝覆盖: %s" % LAB)
    LAB.mkdir(parents=True)

    def ignore(directory, names):
        return [n for n in names if excluded(n)]

    shutil.copytree(SRC_STORE, LAB_STORE, ignore=ignore)
    ref = LAB_STORE / REF_REL
    ref.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPORT / "ref_candidate_7s.jpg", ref)

    cb = LAB_STORE / "cast_bible.json"
    data = json.loads(cb.read_text(encoding="utf-8"))
    for c in data["characters"]:
        if c["id"] == "alien_guest":
            c["identity_en"] = "a pair of short slim silver antennae growing from the top of the head"
            c["references"] = {"front": REF_REL}
    cb.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("lab 门店: %s" % LAB_STORE)
    print("参考图: %s sha256=%s" % (ref, sha(ref)[:16]))
    print("lock/voice_en 保持原值，仅新增 identity_en 与 references")
    configure("A")
    (REPORT / "ab_variables.json").write_text(json.dumps({
        "lab_campaign": str(LABCAM),
        "episode_id": "ep_01", "shot_id": "shot_01", "role": "alien_guest",
        "fixed": {"scene": SCENE, "action": ACTION, "forbidden_visuals": FORBIDDEN,
                  "seed_base": 20262100, "mode": "comfy_i2i", "denoise": 0.65,
                  "candidates": 2, "canvas": "544x960 (story_cards)"},
        "A": {"photo": "photo_07", "ref_crop": "photo_07.safe_crop via shot", "cast_reference": None},
        "B": {"photo": None, "ref_crop": None,
              "cast_reference": {"id": "alien_guest", "view": "front"},
              "reference_file": REF_REL, "reference_sha256": sha(ref)},
        "note": "两组除底图来源外其余变量固定；参考图取自 ep_01/shot_01 原片 7s 单人特写",
    }, ensure_ascii=False, indent=2), encoding="utf-8")


def shot_config(group):
    shot = {
        "id": "shot_01",
        "purpose": "参考图 A/B 单镜对照",
        "scene": SCENE,
        "cast": ["alien_guest"],
        "mode": "comfy_i2i",
        "denoise": 0.65,
        "composition": "vertical 9:16 medium single shot of A-Xing beside the cream massage bed",
        "shot_type": "medium single shot",
        "action": ACTION,
        "gaze": "A-Xing looks toward the fan-shaped lamp then back to camera",
        "camera": "Steady eye-level medium shot with a very slow push-in",
        "ambience": "quiet warm spa room tone with faint distant water sound",
        "forbidden_visuals": FORBIDDEN,
        "point": "sp_01",
        "difficulty": "medium",
        "transition": "soft dissolve",
        "say": [["alien_guest", "这灯真暖", "calm"], ["alien_guest", "先躺一会儿", "relaxed"]],
    }
    if group == "A":
        shot["photo"] = "photo_07"
        shot["ref_crop"] = {"x": 0.0, "y": 0.02, "w": 0.84, "h": 0.94}
    else:
        shot["cast_reference"] = {"id": "alien_guest", "view": "front"}
    return shot


def configure(group):
    ep_path = EP1 / "episode.json"
    ep = json.loads(ep_path.read_text(encoding="utf-8"))
    ep["shots"] = [shot_config(group) if s["id"] == "shot_01" else s for s in ep["shots"]]
    ep_path.write_text(json.dumps(ep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("已写入 %s 组配置: %s" % (group, ep_path))
    print("  shot_01 keys: %s" % sorted(shot_config(group).keys()))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "init"
    if cmd == "init":
        init_lab()
    elif cmd == "switch-b":
        configure("B")
    else:
        raise SystemExit("用法: setup_lab_ab.py init|switch-b")
