"""Editable time in seconds. Transitions are centred at cuts without moving audio."""

from pathlib import Path

import asset_paths
from orchestrator import read, save
from state import file_sha256


def stamp(t):
    ms = round(t * 1000)
    minutes, ms = divmod(ms, 60000)
    h, m = divmod(minutes, 60)
    return f"{h:02}:{m:02}:{ms // 1000:02},{ms % 1000:03}"


def srt(subtitles):
    lines = []
    last = 0
    for i, sub in enumerate(subtitles, 1):
        if sub["start"] < last or sub["end"] <= sub["start"]:
            raise ValueError("字幕区间无效或重叠")
        lines.extend(
            [
                str(i),
                stamp(sub["start"]) + " --> " + stamp(sub["end"]),
                *sub["lines"],
                "",
            ]
        )
        last = sub["end"]
    return "\n".join(lines)


def build(plan, files, root=None):
    paths = {}
    for p in filter(None, files):
        if p.name in paths and paths[p.name] != p:
            raise ValueError(f"时间线素材同名冲突 {p.name}")
        paths[p.name] = p
    videos = [{**v, "type": "video"} for v in plan["segments"]]
    subtitles = list(plan["subtitles"])
    if plan.get("opening_card"):
        videos.insert(0, {**plan["opening_card"], "type": "still"})
    if plan.get("tail_card"):
        t = plan["tail_card"]
        videos.append({**t, "type": "still"})
        if t.get("subtitle"):
            subtitles.append(
                {
                    "lines": t["subtitle"],
                    "start": t["start"],
                    "end": t["end"],
                    "tail": True,
                }
            )
    assets = {
        name: (asset_paths.reference(root, path) if root else
               {"path": str(path.resolve()), "sha256": file_sha256(path)})
        for name, path in paths.items()
    }
    return {
        "schema": "ai-video-timeline/v3" if root else "ai-video-timeline/v2",
        "canvas": {"width": 720, "height": 1280, "fps": 24},
        "duration": plan["total"],
        "assets": assets,
        "video_tracks": videos,
        "audio_tracks": [
            {"type": "original", "gain_db": plan.get("voice_gain", 0)},
            {"type": "music", **plan["bgm"]},
        ],
        "transitions": plan["transitions"],
        "subtitles": subtitles,
        "style": plan.get("style", {}),
        "export": {"container": "mp4", "video": "h264", "audio": "aac"},
    }


def write(out, plan, files):
    data = build(plan, files, out.parent if out.name == "06_剪映工程" else None)
    text = srt(data["subtitles"])
    save(out / "timeline.json", data)
    (out / "subtitles.srt").write_text(text, encoding="utf-8")
    rows = [s for s in plan["segments"] if "story_kind" in s]
    if rows:
        lines = ["# 按剪辑时间线核对剧情", "逐镜对照待审片，确认观众能从动作看出变化。"]
        for s in rows:
            cut = "硬切" if s["cut_in"] == "hard" else "叠化"
            lines.append(f"- [ ] {s['start']:.2f}–{s['end']:.2f}s　{s['beat_id']} / {s['id']}　{cut}　{s['change']}")
        (out / "剧情核对.md").write_text("\n\n".join(lines) + "\n", encoding="utf-8")


def asset_path(root, data, name):
    info = data["assets"][name]
    if data.get("schema") == "ai-video-timeline/v3" and "scope" not in info:
        raise ValueError(f"{name} 缺少媒体作用域")
    return asset_paths.resolve(root, info)


def load(root):
    data = read(root / "06_剪映工程/timeline.json")
    for name, info in data["assets"].items():
        path = asset_path(root, data, name)
        if not path.is_file() or file_sha256(path) != info["sha256"]:
            raise ValueError(f"{name} 已变更或缺失，请核对媒体")
        info["path"] = str(path)
        info.pop("scope", None)
    return data
