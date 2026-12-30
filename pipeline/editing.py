"""Use the same verified assets for Jianying, transfer and local previews."""

import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import duration
import fact_review
import state
import timeline
import visual_review
from ffmpeg_path import require_ffmpeg
from orchestrator import SHOTS, read, save, tool
from state import file_sha256

EDIT = Path("06_剪映工程")
CLIPS = Path("04_切片视频")
QA = Path("03_分镜/qa")


def check_compilation(root, data):
    from campaign_common import _locate_store_dir
    from provenance import stamp

    store = _locate_store_dir(root)
    if (
        data.get("compiled_from")
        != stamp(
            data,
            root / "episode.json",
            store / "cast_bible.json",
            store / "store_profile.json",
        )["compiled_from"]
    ):
        raise ValueError("剧本、角色、门店或编译产物变化，请先运行 compile")


def sources(root):
    import bridge
    from flow import shot_progress

    data = read(root / SHOTS)
    check_compilation(root, data)
    book = state.load(root / "state.json", root.name)
    files = [root / "episode.json", root / SHOTS]
    for n, shot in enumerate(data["shots"], 1):
        sid = shot["id"]
        if shot.get("cast_reference") or shot.get("cast_positions"):
            import frames

            directory = next(frames.jobs(root, [sid]))[-1]
            if not frames.ready(root, sid, directory):
                raise ValueError(f"{sid} 角色参考图、站位或所选首帧已改变，请重新审图")
        clip = root / CLIPS / (sid + ".mp4")
        qa = root / QA / (sid + ".asr.json")
        fast = root / CLIPS / "fast" / f"fast_{n:02d}.mp4"
        asr = root / QA / f"fast_{n:02d}.asr.json"
        if not shot.get("first_frame") or not shot_progress(root, data, book, n)[1]:
            raise ValueError(f"{sid} 源片、变速或听写未通过当前输入校验，先续跑 video")
        files.extend(
            [clip, qa, fast, asr, bridge._find_first_frame(root, shot["first_frame"])]
        )
    files.extend(visual_review.require(root, data, book, checked=True))
    files.extend(fact_review.require(root, data))
    return {p.relative_to(root).as_posix(): file_sha256(p) for p in files}


def dependencies(root):
    out = root / EDIT
    plan = read(out / "edit_plan.json")
    files = [
        out / name for name in ("timeline.json", "edit_plan.json", "subtitles.srt")
    ]
    for r in plan["rounds"]:
        req = out / "rounds" / (r["id"] + "_request.json")
        files.extend([req, req.parent / Path(read(req)["prompt_file"]).name])
    return {
        **sources(root),
        **{p.relative_to(root).as_posix(): file_sha256(p) for p in files},
    }


def current(root, *, check_duration=True):
    data = timeline.load(root)
    if read(root / EDIT / "inputs.json") != dependencies(root):
        raise ValueError("剪辑依据已变更，请重新执行 edit")
    if check_duration:
        duration.enforce(duration.assess(root, data["duration"], "时间线"))
    return data


def prepare(root):
    from campaign import delivery_status
    from edit_plan import _find_bgm, _find_in_assets
    import post

    out = root / EDIT
    if (root / "07_交付/delivery.json").is_file() and delivery_status(root) == "delivered":
        return {"ready": "delivered"}
    try:
        sources(root)
    except (visual_review.ReviewRequired, fact_review.Pending) as exc:
        return exc.result
    try:
        data = current(root, check_duration=False)
        shots = read(root / SHOTS) if (root / SHOTS).is_file() else {}
        if shots and data.get("style") != post.style(shots):
            raise ValueError("后期配置已更新")
        files = [_find_bgm(root, shots), _find_in_assets(root, "门头尾卡*.jpg")]
        if opening := shots.get("opening_card"):
            files.append(_find_in_assets(root, opening["file"]))
        if any(
            p and str(p.resolve()) not in {v["path"] for v in data["assets"].values()}
            for p in files
        ):
            raise ValueError("更新共享素材")
    except (OSError, ValueError, KeyError, SystemExit):
        from jy_progress import pending

        session_file = out / "rounds/session.json"
        waiting = pending(read(session_file)) if session_file.is_file() else None
        # 待确认切换时剪映里没有任务在跑，旧会话会随轮次归档，不挡重排
        if waiting and waiting["next"] == "poll":
            raise ValueError("剪映仍有待处理任务，先查 jy status，保留原轮次和回执")
        tool("edit_plan.py", root / SHOTS)
        save(out / "inputs.json", dependencies(root))
    measured = duration.assess(root, read(out / "timeline.json")["duration"], "时间线")
    if measured and measured["status"] == "blocked":
        return {"duration": measured, "error": measured["message"], "action": "调整镜头数量或节奏"}
    if delivery_status(root) == "delivered":
        return {"ready": "delivered"}
    return {
        "waiting": "edit_in_jianying",
        **({"duration": measured} if measured else {}),
        "rounds": [r["id"] for r in read(out / "edit_plan.json")["rounds"]],
        "timeline": str(out / "timeline.json"),
    }


def jy(root, action, rid):
    from jy_progress import FAILED, checked, last_task, pending

    if action != "poll":
        current(root)
    out = root / EDIT
    rounds = out / "rounds"
    req = rounds / f"{rid}_request.json"
    ids = [r["id"] for r in read(out / "edit_plan.json")["rounds"]]
    if rid not in ids:
        raise ValueError("本集无需该轮")
    session_file = rounds / "session.json"
    session = read(session_file) if session_file.exists() else {}
    wait = pending(session)
    if wait and (rid != wait["round"] or action != wait.get("resume", wait["next"].replace("_", "-"))):
        return {"exit_code": 4 if wait["next"] == "poll" else 3,
                "waiting": wait["next"], **wait}
    if action != "poll":
        for prev in ids[: ids.index(rid)]:
            if not checked(rounds, prev, session):
                raise ValueError(f"{prev} 尚未验收")
    if action in ("submit", "confirm-switch") and any(
        t["round"] == rid for t in session.get("tasks", [])
    ):
        raise ValueError("已有该轮任务，请先核对 jy status 和原回执，避免重复提交")
    if action == "export":
        task = last_task(session, rid)
        if not task or task.get("status") != "completed":
            raise ValueError("未找到本轮完成的剪辑回执，请核对 jy status")
        if any(e["round"] in ids[ids.index(rid) + 1:] for e in session.get("tasks", [])):
            raise ValueError("已有后续轮次，不能以当前工程覆盖早期轮次")
    if action == "check":
        latest = next((t for t in reversed(session.get("tasks", [])) if t["round"] == rid), {})
        if latest.get("status") in FAILED or latest.get("export_failed"):
            raise ValueError("本轮最新任务失败，不能复用之前的导出，请先核对 jy status")
        if rid == "r04":
            from delivery import verify
            from verify_export import pick_video

            return verify(root, pick_video(req, rid, None).resolve())
        tool("verify_export.py", req)
    else:
        try:
            tool("jy_flow.py", action, req)
        except subprocess.CalledProcessError as exc:
            from jy_flow import switch_details

            if not session_file.exists():
                raise
            session = read(session_file)
            wait = pending(session)
            if wait and wait["next"] == "poll":
                return {"exit_code": 4, "waiting": "poll", **wait}
            if exc.returncode not in (3, 4):
                raise
            if session.get("pending_switch") and not session.get("pending_edit"):
                return {"exit_code": 3, "waiting": wait["next"],
                        **switch_details(session["pending_switch"])}
            if exc.returncode == 4:
                return {"exit_code": 4, "waiting": "poll", "round": rid}
            raise
    return {"round": rid, "operation": action}


def package(data, out):
    dest = out / "素材包" / uuid.uuid4().hex[:10]
    assets = dest / "media"
    assets.mkdir(parents=True)
    for name, info in data["assets"].items():
        if Path(name).name != name:
            raise ValueError("素材名含路径")
        path = assets / name
        shutil.copy2(info["path"], path)
        if file_sha256(path) != info["sha256"]:
            raise ValueError("素材复制校验失败")
        info["path"] = path.relative_to(dest).as_posix()
    save(dest / "timeline.json", data)
    shutil.copy2(out / "subtitles.srt", dest / "subtitles.srt")
    shutil.copy2(out / "rounds/总览_整片需求.md", dest / "剪辑说明.md")
    return dest


def preview(data, out):
    """Hard-cut proof with original audio, optional music and selectable subtitles."""
    paths = {k: v["path"] for k, v in data["assets"].items()}
    args = [require_ffmpeg(), "-nostdin", "-loglevel", "error", "-y"]
    filters = []
    seq = []
    overlay = None
    tracks = data["video_tracks"]
    for i, seg in enumerate(tracks):
        d = round(seg["end"] - seg["start"], 3)
        if seg["type"] == "still":
            args += ["-loop", "1", "-framerate", "24", "-t", str(d)]
        args += ["-i", paths[seg["file"]]]
        filters.append(
            f"[{i}:v]scale=720:1280:force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=24,format=yuv420p,trim=duration={d},setpts=PTS-STARTPTS[v{i}]"
        )
        if seg.get("mode") == "overlay":
            overlay = i
            continue
        src = (
            f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo,apad"
            if seg["type"] == "video"
            else "anullsrc=r=48000:cl=stereo"
        )
        filters.append(f"{src},atrim=duration={d},asetpts=PTS-STARTPTS[a{i}]")
        seq.append(f"[v{i}][a{i}]")
    filters.append("".join(seq) + f"concat=n={len(seq)}:v=1:a=1[v][a]")
    video, audio = "[v]", "[a]"
    if overlay is not None:
        filters.append(f"[v][v{overlay}]overlay=eof_action=pass:repeatlast=0[over]")
        video = "[over]"
    music = data["audio_tracks"][1]
    idx = len(tracks)
    if music.get("file"):
        args += ["-stream_loop", "-1", "-i", paths[music["file"]]]
        filters.extend(
            [
                f"[{idx}:a]volume={music['volume_db']}dB,afade=t=out:st={max(0, data['duration'] - 0.4)}:d=0.4[m]",
                "[a][m]amix=inputs=2:duration=first:normalize=0[mix]",
            ]
        )
        audio = "[mix]"
        idx += 1
    sub = out / "subtitles.srt"
    if data["subtitles"]:
        args += ["-i", str(sub)]
    args += ["-filter_complex", ";".join(filters), "-map", video, "-map", audio]
    if data["subtitles"]:
        args += ["-map", f"{idx}:s", "-c:s", "mov_text", "-disposition:s:0", "default"]
    path = out / "preview.mp4"
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        video = Path(tmp) / path.name
        subprocess.run(
            [
                *args,
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-c:a",
                "aac",
                "-t",
                str(data["duration"]),
                str(video),
            ],
            check=True,
        )
        video.replace(path)
    return path


def draft_module():
    from machine_profile import LOCALAPPDATA

    deps = LOCALAPPDATA / "AIVideoTools/pydeps"
    if deps.is_dir() and str(deps) not in sys.path:
        # 已安装包和显式 PYTHONPATH 优先。草稿依赖还会延迟导入同目录下的包。
        sys.path.append(str(deps))
    try:
        import pyJianYingDraft
    except ImportError as exc:
        raise ValueError(f"draft 需要 pyJianYingDraft==0.3.1 及其依赖，请检查 PYTHONPATH 或 {deps}（{exc}）") from exc
    return pyJianYingDraft


def draft(data, name, folder):
    d = draft_module()
    if not folder.is_dir() or (folder / name).exists():
        raise ValueError("请选择已有的草稿根目录，且不能有同名草稿")

    def span(s):
        start = round(s["start"] * 1000000)
        return d.Timerange(start, round(s["end"] * 1000000) - start)

    paths = {k: v["path"] for k, v in data["assets"].items()}
    script = d.DraftFolder(str(folder)).create_draft(
        name, 720, 1280, fps=24, allow_replace=False
    )
    script.append_track(d.TrackSpec(d.TrackType.video, "main"))
    transitions = {x["time"]: x["duration"] for x in data["transitions"]}
    for s in data["video_tracks"]:
        if s.get("dissolve"):
            transitions[s["start"]] = s["dissolve"]
    for seg in data["video_tracks"]:
        track = "main"
        if seg.get("mode") == "overlay":
            track = "opening"
            script.append_track(d.TrackSpec(d.TrackType.video, track))
        clip = d.VideoSegment(paths[seg["file"]], span(seg))
        if track == "main" and seg["end"] in transitions:
            clip.add_transition(
                d.TransitionType.叠化, duration=round(transitions[seg["end"]] * 1e6)
            )
        script.add_segment(clip, track=track)
    music = data["audio_tracks"][1]
    if music.get("file"):
        script.append_track(d.TrackSpec(d.TrackType.audio, "music"))
        bgm = d.AudioSegment(
            paths[music["file"]], span(music), volume=10 ** (music["volume_db"] / 20)
        )
        bgm.add_fade(0, round(music["fade_out"] * 1e6))
        script.add_segment(bgm, track="music")
    if data["subtitles"]:
        script.append_track(d.TrackSpec(d.TrackType.text, "subs"))
    for s in data["subtitles"]:
        text = d.TextSegment(
            "\n".join(s["lines"]),
            span(s),
            style=d.TextStyle(size=data["style"].get("font", 20), align=1),
            clip_settings=d.ClipSettings(transform_y=1 - 2 * (
                data["style"].get("tail_center", 0.80) if s.get("tail")
                else data["style"].get("subtitle_center", 0.76))),
        )
        script.add_segment(text, track="subs")
    script.save()
    return folder / name


def render(root, cmd, folder):
    data = current(root)
    if cmd == "draft":
        path = draft(data, root.name, folder.resolve())
    elif cmd == "package":
        path = package(data, root / EDIT)
    else:
        path = preview(data, root / EDIT)
    return {
        "output": str(path),
        "music": data["audio_tracks"][1].get("file"),
        "requires_review": True,
    }
