"""Apply targeted first-frame fixes and regenerate candidates for affected shots only."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipeline"))

import frames
from orchestrator import save
from production_guard import gpu
from script_v2 import compile_ready

BASE = ROOT / "视频项目" / "顺风顺水休闲洗浴" / "新灵感独立3条"

LOUNGE_LEFT = {"x": 0.0, "y": 0.15, "w": 0.39, "h": 0.85}
POOL_LEFT = {"x": 0.0, "y": 0.0, "w": 0.78, "h": 1.0}

LZ_LOCK = (
    "The exact same middle-aged Chinese man Lao Zhou, around 45 years old, full round face, "
    "thick neat short black hair with natural hairline (strictly not bald, not shaved), warm knowing smile, "
    "wearing a plain light grey cotton bathrobe. "
)
LAMP_LOCK = (
    "Preserve the original glowing fan-shaped shell wall lamp exactly as in the reference photo: "
    "a large semicircular scalloped shell lamp with thin radial light ribs and warm backlight, no ceiling pendant."
)
POOL_DRY = (
    "Both feet firmly planted on the dry stone floor in the immediate foreground, clearly separated in front of "
    "the raised granite pool rim, never standing or sitting inside the pool water."
)

# Regenerate list: (dirname, shot_id, denoise, extra_kf, extra_neg, ref_crop, comp_patch)
PLAN = {
    "ep_01_同一晚两种耗法": [
        ("shot_01", 0.5, POOL_DRY, ["standing in water", "in the pool", "floating"], None,
         "standing on the dry stone floor in the foreground, in front of the granite pool rim"),
        ("shot_03", 0.5, POOL_DRY, ["standing in water", "in the pool", "floating", "sitting on rim edge"], None,
         "crouching on the dry stone floor in the foreground, outside the pool rim"),
        ("shot_06", 0.42, LZ_LOCK + LAMP_LOCK, ["pendant lamp", "chandelier", "different lamp"], None, None),
        ("shot_07", 0.5, LZ_LOCK + "Standing on the floor beside a row of white daybeds, never sitting on top of a pillow. " , ["two men", "second person", "extra man"], LOUNGE_LEFT, None),
        ("shot_08", 0.42, LZ_LOCK + LAMP_LOCK, ["pendant lamp", "chandelier", "different lamp", "ceiling fan"], None, None),
    ],
    "ep_02_工牌还在外套先飞": [
        ("shot_01", 0.5, LZ_LOCK + "Standing beside the grey vanity counter in the locker room, full upper body visible in frame. " ,
         ["duplicate figures", "cut off head"], None, None),
        ("shot_03", 0.5, POOL_DRY, ["sitting in pool", "legs in water", "standing in water"], None,
         "sitting on the dry stone deck floor in front of the pool rim, knees bent, both feet on dry floor"),
        ("shot_04", 0.5, LZ_LOCK + "Sitting naturally on the edge of one white daybed in the row. " , ["two men", "second person", "extra man"], LOUNGE_LEFT, None),
        ("shot_07", 0.5, LZ_LOCK + "Sitting on the edge of one white daybed in the row, leaning back slightly. " , ["two men", "second person", "extra man"], LOUNGE_LEFT, None),
        ("shot_08", 0.42, LZ_LOCK + LAMP_LOCK, ["pendant lamp", "chandelier", "different lamp"], None, None),
    ],
    "ep_03_肩峰抬到一半僵住": [
        ("shot_02", 0.5, POOL_DRY, ["sitting in pool", "legs in water", "standing in water"], None,
         "sitting on the dry stone deck floor in front of the granite rim, both feet on the dry floor"),
        ("shot_04", 0.42, LZ_LOCK + LAMP_LOCK + "Pointing gently to his own left shoulder with his right hand. ",
         ["pendant lamp", "chandelier", "ceiling fan", "different lamp"], None, None),
    ],
}


def apply_overrides(sh, field, value, reason, op="set"):
    ovs = sh.setdefault("overrides", [])
    ovs[:] = [o for o in ovs if o["field"] != field]
    ovs.append({"field": field, "op": op, "value": value, "reason": reason})


def main():
    regen = []
    for dirname, items in PLAN.items():
        folder = BASE / dirname
        ep_path = folder / "episode.json"
        doc = json.loads(ep_path.read_text(encoding="utf-8"))
        smap = {s["id"]: s for s in doc["shots"]}
        only = []
        for sid, denoise, extra_kf, extra_neg, crop, comp in items:
            s = smap[sid]
            apply_overrides(s, "denoise", denoise, "首帧复核修正：降重绘强度保留原扇形灯/池沿与人物特征")
            base_neg = ["green skin", "bald head", "shaved head", "old bald man", "duplicate figures", "extra people", "caption text", "signage"]
            apply_overrides(s, "negative_extra", list(dict.fromkeys(base_neg + extra_neg)), "首帧复核修正：排除光头、多人和场景错误", op="append")
            apply_overrides(s, "kf_extra_en", extra_kf, "首帧复核修正：锁定老周黑发年龄、干区站位与扇形贝壳灯", op="append")
            if crop is not None:
                s["ref_crop"] = crop
            if comp is not None:
                s["action"] = comp
                s["composition"] = comp
            only.append(sid)
        save(ep_path, doc)
        check = compile_ready(ep_path)
        if check["errors"]:
            raise SystemExit(f"{dirname} compile errors: {check['errors']}")
        regen.append((folder, only))
        print(dirname, "compiled", only, flush=True)

    out = {}
    with gpu():
        for folder, only in regen:
            sheets = frames.candidates(folder, only, n=3)
            out[folder.name] = {k: str(Path(v).resolve()) for k, v in sheets.items()}
            print(folder.name, "done", list(sheets), flush=True)
    (ROOT / "examples" / "new_insp_3" / "regen_sheets.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    raise SystemExit("旧批次已交付。第二版请在对应 episode.json 修改后按镜重出候选。")
