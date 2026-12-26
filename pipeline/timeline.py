"""Editable time in seconds. Transitions are centred at cuts without moving audio."""

from pathlib import Path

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


def build(plan, files):
    paths = {p.name: p.resolve() for p in files if p}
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
        name: {"path": str(path), "sha256": file_sha256(path)}
        for name, path in paths.items()
    }
    return {
        "schema": "ai-video-timeline/v2",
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
    data = build(plan, files)
    text = srt(data["subtitles"])
    save(out / "timeline.json", data)
    (out / "subtitles.srt").write_text(text, encoding="utf-8")


def load(root):
    data = read(root / "06_剪映工程/timeline.json")
    for name, info in data["assets"].items():
        path = Path(info["path"])
        if not path.is_file() or file_sha256(path) != info["sha256"]:
            raise ValueError(f"{name} 已变更或缺失，需重建时间线")
    return data
