"""Pin reviewed evidence to one exact export, keeping previous deliveries."""

import shutil
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

import asset_paths
import duration
import jy_progress
from campaign_common import _now
from editing import EDIT, current
from ffmpeg_path import require_ffmpeg
from orchestrator import read, save, tool
from state import evidence_matches, file_sha256

OUT = Path("07_交付")
CHECK = EDIT / "rounds/r04_verify.json"
EVIDENCE = EDIT / "verified_export.json"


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


def check_path(root, record):
    """ffmpeg 成片与剪映导出各有验收报告，旧记录没有 report 字段时按剪映 r04 读取。"""
    path = root / record.get("report", CHECK.as_posix())
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("验收报告路径越界")
    return path


def report(root):
    result = read(check_path(root, read(root / EVIDENCE)))
    result["video"] = str(asset_paths.report_path(root, result))
    return result


def export_matches(root, record):
    """ffmpeg 成片与剪映会话无关，未结束或失败的剪映任务不影响它。"""
    if record.get("renderer") == "ffmpeg":
        try:
            return rendered(root, record["video_sha"], record["inputs"])
        except (ValueError, KeyError, OSError, SystemExit):
            return False
    receipt, busy = session_state(root)
    return not busy and record.get("export") == receipt


def rendered(root, sha, inputs):
    """这个文件是否为本集 ffmpeg 渲染的成片。时间线或无字幕基线已变时拒绝继续使用。"""
    path = root / EDIT / "render/render.json"
    receipt = read(path) if path.is_file() else {}
    if receipt.get("video_sha") != sha:
        return False
    if receipt.get("inputs") != inputs:
        # A Windows checkout may have converted the receipt's JSON line endings.
        source = root / EDIT / "inputs.json"
        if not (evidence_matches(source, inputs) and evidence_matches(source, receipt.get("inputs"))):
            raise ValueError("剪辑依据已变更，成片由旧时间线渲染，请重新执行 render")
    if receipt.get("profile"):
        from render_ffmpeg import renderer_profile
        if receipt["profile"] != renderer_profile(bool(receipt.get("font"))):
            raise ValueError("渲染版本、FFmpeg 或字体变化，请重新执行 render")
    request = path.with_name("final_request.json")
    if "request_sha" in receipt and not evidence_matches(request, receipt["request_sha"]):
        raise ValueError("成片验收要求已变化，请重新执行 render")
    clean = path.with_name("clean.mp4")
    if not clean.is_file() or receipt.get("clean_sha") != file_sha256(clean):
        raise ValueError("无字幕基线 clean.mp4 已变化，字幕无法核对，请重新执行 render")
    return True


def missing_export(root):
    evidence = root / EVIDENCE
    if not evidence.is_file():
        return False
    record = read(evidence)
    path = check_path(root, record)
    if not evidence_matches(path, record.get("check")):
        return False
    info = read(path)
    if record.get("renderer") == "ffmpeg" and not (root / EDIT / "render/clean.mp4").is_file():
        return True
    return (not asset_paths.report_path(root, info).is_file()
            or bool(info.get("baseline_sha") and not asset_paths.report_path(root, info, "baseline").is_file()))


def verified(root):
    evidence = root / EVIDENCE
    inputs = root / EDIT / "inputs.json"
    if not all(p.is_file() for p in (evidence, inputs)):
        return False
    record = read(evidence)
    if not evidence_matches(inputs, record.get("inputs")):
        return False
    # 旧格式没有 visual 回执，改剧本、字幕、变速片后同样要撤回旧成片的待交付状态。
    for name, digest in read(inputs).items():
        path = root / name
        if not path.resolve().is_relative_to(root.resolve()) or not evidence_matches(path, digest):
            return False
    check = check_path(root, record)
    if not check.is_file():
        return False
    report = read(check)
    try:
        video = asset_paths.report_path(root, report)
        if not asset_paths.baseline_matches(root, report):
            return False
        if (root / EDIT / "timeline.json").is_file():
            import timeline
            timeline.load(root)
    except (ValueError, KeyError, OSError, SystemExit):
        return False
    return (report.get("verdict") == "PASS" and video.is_file()
            and export_matches(root, record)
            and evidence_matches(check, record.get("check"))
            and record.get("video_sha") == report.get("video_sha") == file_sha256(video))


def verify(root, video):
    data = current(root)
    preview = root / EDIT / "preview.mp4"
    sha = file_sha256(video)
    inputs = file_sha256(root / EDIT / "inputs.json")
    local = rendered(root, sha, inputs)
    if not local and video.resolve() in {
        (root / EDIT / "render" / name).resolve() for name in ("final.mp4", "clean.mp4")
    }:
        raise ValueError("渲染文件与回执不符或仅为无字幕基线，请重新执行 render")
    receipt = None if local else export_receipt(root)
    if (
        video.suffix.lower() != ".mp4"
        or any(a["sha256"] == sha for a in data["assets"].values())
        or (preview.is_file() and file_sha256(preview) == sha)
    ):
        raise ValueError("请提交 render 成片或剪映导出的 MP4，粗剪预览仅供审阅")
    # 旧证据与自己的文件、报告和依据按哈希绑定，新文件通过前先保留，精修版没通过时原成片仍可交付
    if local:
        folder = EDIT / "render"
        path = folder / "final_verify.json"
        tool("verify_export.py", root / folder / "final_request.json", "--video", video,
             "--against", root / folder / "clean.mp4")
    else:
        path = CHECK
        plan_file = root / EDIT / "edit_plan.json"
        plan = read(plan_file) if plan_file.is_file() else {}
        if "expect" in plan and not jy_progress.round_ids(root / EDIT, plan):
            # A manual edit may be returned without any MCP session.
            path = EDIT / "manual/r04_verify.json"
            save((root / path).with_name("r04_request.json"), {"round": "r04", "expect": plan["expect"]})
        tool("verify_export.py", (root / path).with_name("r04_request.json"), "--video", video)
    report = read(root / path)
    if (report["verdict"] != "PASS" or report.get("video_sha") != sha
            or not asset_paths.baseline_matches(root, report)
            or (not local and receipt != export_receipt(root))):
        raise ValueError("导出验收未通过或视频已被替换")
    actual = duration.assess(root, report["info"]["duration"], "导出")
    duration.enforce(actual)
    record = {
        "renderer": "ffmpeg" if local else "jianying",
        "report": path.as_posix(),
        "export": receipt,
        **({"duration": actual} if actual else {}),
        "video_sha": sha,
        "inputs": inputs,
        "check": file_sha256(root / path),
        "warnings": [r for r in report["results"] if r["verdict"] == "WARN"],
    }
    save(root / EVIDENCE, record)
    return record


def deliver(root, video, visual, content, promotion):
    notes = {"视觉": visual, "内容": content, "宣传": promotion}
    if any(not v.strip() for v in notes.values()):
        raise ValueError("请记录画面、剧情对白和宣传事实分别通过审查的依据")
    current(root)
    record = read(root / EVIDENCE)
    source = check_path(root, record)
    check = read(source)
    actual = duration.assess(root, check["info"]["duration"], "导出")
    duration.enforce(actual)
    inputs = root / EDIT / "inputs.json"
    if record.get("renderer") != "ffmpeg":
        export_receipt(root)  # 剪映任务未结束时给出 poll 提示
    if (
        file_sha256(video) != record["video_sha"]
        or not export_matches(root, record)
        or not evidence_matches(inputs, record["inputs"])
        or not evidence_matches(source, record["check"])
        or not asset_paths.baseline_matches(root, check)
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
        shutil.copy2(source, stage / "技术验收.json")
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
            "renderer": record.get("renderer", "jianying"),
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
