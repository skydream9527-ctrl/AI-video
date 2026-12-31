"""Single source of shot duration, H3 input and position-independent media names."""

import re

LENGTHS = {"micro": 56, "short": 90, "mid": 124, "long": 158, "full": 243}
BROLL = {"frames": 36, "fps": 24, "seconds": 1.5}
MOTIONS = ("push_in", "pull_out")


def resolve(row, spec):
    """Validate authored/compiled fields. H3 inherits the episode frame rate."""
    sid = row.get("id", "分镜")
    if row.get("cut_in", "dissolve") not in ("hard", "dissolve"):
        raise ValueError(f"{sid} cut_in 只能为 hard 或 dissolve")
    if type(row.get("broll", False)) is not bool:
        raise ValueError(f"{sid} broll 必须为布尔值")
    if "length_preset" in row:
        raise ValueError(f"{sid} 请用 length 指定镜长")
    if row.get("broll"):
        if not isinstance(sid, str) or not sid.strip() or any(c in sid for c in '/\\:*?"<>|'):
            raise ValueError("broll 镜号无效")
        if ("length" in row or row.get("motion", "push_in") not in MOTIONS
                or row.get("cast") or row.get("cast_ids") or row.get("lines")
                or row.get("say") or row.get("dialogues") or row.get("speaker")
                or row.get("cast_reference") or row.get("subtitle_mask") or row.get("subtitle_timing")
                or row.get("first_frame_mode", row.get("mode")) != "photo_crop"
                or not (row.get("ref_photo_id") or row.get("photo"))):
            raise ValueError(f"{sid} broll 只支持无人无对白 photo_crop，动效为 push_in 或 pull_out")
        for key, expected in BROLL.items():
            if key in row and (type(row[key]) is not type(expected) or row[key] != expected):
                raise ValueError(f"{sid} broll 固定 {key}={expected}")
        return BROLL.copy()
    if "motion" in row:
        raise ValueError(f"{sid} motion 仅用于实拍动效 broll")
    if "length" in row and (not isinstance(row["length"], str) or row["length"] not in LENGTHS):
        raise ValueError(f"{sid} length 应为 {', '.join(LENGTHS)}")
    fps = spec["fps"]
    preset = LENGTHS.get(row.get("length"))
    frames = row.get("frames", preset or spec["frames"])
    if type(frames) is not int or frames <= 0 or frames % 17 != 5:
        raise ValueError(f"{sid} frames 必须落在 17k+5 网格")
    if preset and preset != frames:
        raise ValueError(f"{sid} length 与 frames 冲突")
    if row.get("fps", fps) != fps:
        raise ValueError(f"{sid} fps 必须与整集一致")
    if "seconds" in row and (type(row["seconds"]) not in (int, float)
                             or not abs(row["seconds"] - frames / fps) <= .0005):
        raise ValueError(f"{sid} seconds 与 frames/fps 冲突")
    if frames == spec["frames"]:
        return spec
    return {**spec, "frames": frames, "seconds": round(frames / fps, 6)}


def slot(sid, index):
    # Standard shot IDs retain their original seeds after an insert or a reorder.
    match = re.fullmatch(r"shot_([0-9]{1,6})", sid)
    return int(match[1]) if match else index


def fast_stem(shot, index):
    if shot.get("broll"):
        return "broll_" + shot["id"]
    return f"fast_{shot.get('fast_slot', index):02d}"


def seconds(shot, default, factor):
    return BROLL["seconds"] if shot.get("broll") else shot.get("seconds", default) / factor
