"""Pin reviewed evidence to one exact export, keeping previous deliveries."""

import shutil
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

import duration
import jy_progress
from campaign_common import _now
from editing import EDIT, current
from ffmpeg_path import require_ffmpeg
from orchestrator import read, save, tool
from state import file_sha256

OUT = Path("07_交付")
CHECK = EDIT / "rounds/r04_verify.json"


def session_state(root):
    path = root / EDIT / "rounds/session.json"
    session = read(path) if path.is_file() else {}
    receipt = next((t for t in reversed(session.get("tasks", []))
                    if t.get("round") == "r04" and t.get("kind") == "export"), None)
    pending = jy_progress.pending(session)
    return receipt, bool(pending and pending["next"] == "poll")


def export_receipt(root):
    receipt, busy = session_state(root)
    if busy:
        raise ValueError("剪映任务仍未结束，请先 poll 核实结果")
    return receipt


def verified(root):
    out = root / EDIT
    evidence = out / "verified_export.json"
    inputs = out / "inputs.json"
    if not all(p.is_file() for p in (root / CHECK, evidence, inputs)):
        return False
    report = read(root / CHECK)
    record = read(evidence)
    video = Path(report.get("video", ""))
    receipt, busy = session_state(root)
    return (not busy and report.get("verdict") == "PASS" and video.is_file()
            and record.get("export") == receipt
            and record.get("check") == file_sha256(root / CHECK)
            and record.get("inputs") == file_sha256(inputs)
            and record.get("video_sha") == report.get("video_sha") == file_sha256(video))


def verify(root, video):
    data = current(root)
    receipt = export_receipt(root)
    preview = root / EDIT / "preview.mp4"
    sha = file_sha256(video)
    if (
        video.suffix.lower() != ".mp4"
        or any(a["sha256"] == sha for a in data["assets"].values())
        or (preview.is_file() and file_sha256(preview) == sha)
    ):
        raise ValueError("请提交剪映导出的 MP4，粗剪预览仅供审阅")
    inputs = file_sha256(root / EDIT / "inputs.json")
    evidence = root / EDIT / "verified_export.json"
    evidence.unlink(missing_ok=True)
    tool("verify_export.py", root / EDIT / "rounds/r04_request.json", "--video", video)
    report = read(root / CHECK)
    if (report["verdict"] != "PASS" or report.get("video_sha") != sha
            or receipt != export_receipt(root)):
        raise ValueError("导出验收未通过或视频已被替换")
    actual = duration.assess(root, report["info"]["duration"], "导出")
    duration.enforce(actual)
    record = {
        "export": receipt,
        **({"duration": actual} if actual else {}),
        "video_sha": sha,
        "inputs": inputs,
        "check": file_sha256(root / CHECK),
        "warnings": [r for r in report["results"] if r["verdict"] == "WARN"],
    }
    save(evidence, record)
    return record


def deliver(root, video, visual, content, promotion):
    notes = {"视觉": visual, "内容": content, "宣传": promotion}
    if any(not v.strip() for v in notes.values()):
        raise ValueError("请记录画面、剧情对白和宣传事实分别通过审查的依据")
    current(root)
    record = read(root / EDIT / "verified_export.json")
    check = read(root / CHECK)
    actual = duration.assess(root, check["info"]["duration"], "导出")
    duration.enforce(actual)
    inputs = root / EDIT / "inputs.json"
    if (
        file_sha256(video) != record["video_sha"]
        or export_receipt(root) != record.get("export")
        or file_sha256(inputs) != record["inputs"]
        or file_sha256(root / CHECK) != record["check"]
        or check["verdict"] != "PASS"
    ):
        raise ValueError("导出文件或剪辑依据变化，须重新执行 verify")
    dest = root / OUT
    dest.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp)
        final = stage / "成片.mp4"
        shutil.copy2(video, final)
        if file_sha256(final) != record["video_sha"]:
            raise ValueError("交付前文件发生变化")
        subprocess.run(
            [
                require_ffmpeg(),
                "-nostdin",
                "-loglevel",
                "error",
                "-ss",
                str(min(1, check["info"]["duration"] / 3)),
                "-i",
                str(final),
                "-frames:v",
                "1",
                "-q:v",
                "2",
                str(stage / "封面.jpg"),
            ],
            check=True,
        )
        shutil.copy2(root / EDIT / "subtitles.srt", stage / "字幕.srt")
        shutil.copy2(root / CHECK, stage / "技术验收.json")
        lines = [
            "# 成片质检报告",
            "",
            f"视频 SHA-256　{record['video_sha']}",
            "",
            "## 技术验收",
            "",
        ]
        lines.extend(
            f"- {r['item']}　{r['verdict']}　{r['detail']}" for r in check["results"]
        )
        lines += [
            "",
            "## 审阅通过依据",
            "",
            *(f"- {k}　{v.strip()}" for k, v in notes.items()),
        ]
        report = stage / "质检报告.md"
        report.write_text("\n".join(lines) + "\n", encoding="utf-8")
        deps = read(inputs)
        for name in ("封面.jpg", "字幕.srt", "技术验收.json"):
            deps[(OUT / name).as_posix()] = file_sha256(stage / name)
        manifest = {
            "schema": "ai-video-delivery/v1",
            "verdict": "PASS",
            "time": _now(),
            "file": final.name,
            "sha256": record["video_sha"],
            "report_sha": file_sha256(report),
            "reviews": notes,
            **({"duration": actual} if actual else {}),
            "dependencies": deps,
        }
        save(stage / "delivery.json", manifest)
        archive = dest / "历史" / uuid4().hex
        for path in sorted(stage.iterdir(), key=lambda p: p.name == "delivery.json"):
            old = dest / path.name
            if old.exists():
                archive.mkdir(exist_ok=True, parents=True)
                shutil.copy2(old, archive / path.name)
            path.replace(old)
    return {"manifest": str(dest / "delivery.json"), "verdict": "PASS"}
