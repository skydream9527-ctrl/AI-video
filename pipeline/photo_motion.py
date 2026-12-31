"""Render one reviewed photo crop locally. No H3, ASR, speed-up or speech."""

import subprocess
import tempfile
from pathlib import Path

import shot_spec
import state


def path(root, shot):
    return root / "04_切片视频/fast" / (shot_spec.fast_stem(shot, 0) + ".mp4")


def inputs(root, shot):
    import frames

    sid = shot["id"]
    shot_spec.resolve(shot, {})
    _, beat, _, _, _, directory = next(frames.jobs(root, [sid]))
    frame = frames.frame_path(root, sid)
    if (beat["first_frame_mode"] != "photo_crop" or beat.get("characters")
            or shot.get("first_frame") != frame.name or not frames.ready(root, sid, directory)):
        raise ValueError(f"{sid} 实拍动效需要当前已选定的安全裁切首帧")
    return {"version": 1, "motion": shot.get("motion", "push_in"), **shot_spec.BROLL,
            "audio": "silence", "frame_sha": state.file_sha256(frame),
            "crop_key": directory.name}, frame


def current(root, shot, book):
    info = book["shots"].get(shot["id"], {}).get("broll", {})
    clip = path(root, shot)
    if not clip.is_file() or info.get("sha256") != state.file_sha256(clip):
        return False
    try:
        return inputs(root, shot)[0] == info.get("inputs")
    except (KeyError, OSError, ValueError, StopIteration, SystemExit):
        return False


def command(ffmpeg, frame, dest, params):
    # Upsample before the small, centred zoom to reduce integer rounding jitter.
    count, fps = params["frames"], params["fps"]
    t = f"on/{count - 1}" if params["motion"] == "push_in" else f"(1-on/{count - 1})"
    vf = (f"scale=2880:5120:force_original_aspect_ratio=increase,crop=2880:5120,zoompan=z='1+0.06*{t}':x='(iw-iw/zoom)/2':"
          f"y='(ih-ih/zoom)/2':d={count}:s=720x1280:fps={fps},setsar=1,format=yuv420p")
    return [ffmpeg, "-nostdin", "-loglevel", "error", "-i", str(frame),
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", str(params["seconds"]),
            "-map", "0:v:0", "-map", "1:a:0", "-vf", vf, "-c:v", "libx264",
            "-c:a", "aac", "-movflags", "+faststart", str(dest)]


def prepare(ctx, shot, book, ffmpeg):
    if ctx.out_dir != ctx.project / "04_切片视频":
        raise ValueError("实拍动效需使用项目的标准切片目录")
    params, frame = inputs(ctx.project, shot)
    if not ctx.force and current(ctx.project, shot, book):
        return book
    dest = path(ctx.project, shot)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / dest.name
        subprocess.run(command(ffmpeg, frame, stage, params), check=True)
        if not stage.stat().st_size or inputs(ctx.project, shot)[0] != params:
            raise ValueError("实拍动效为空或制作期间首帧变化，请重新检查")
        receipt = {"inputs": params, "sha256": state.file_sha256(stage)}
        stage.replace(dest)
    return state.record_broll(book, shot["id"], receipt)
