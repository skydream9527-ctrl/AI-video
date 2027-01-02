"""Export a separate 1080p preview from a verified vertical episode or a 720p MP4."""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import delivery
import editing
import render_ffmpeg as renderer
import verify_export
from ffmpeg_path import require_ffmpeg
from orchestrator import read, save
from state import file_sha256


def target(info):
    size = info.get("width"), info.get("height")
    if size == (720, 1280):
        return 1080, 1920
    if size == (1280, 720):
        return 1920, 1080
    raise ValueError(f"仅支持 720×1280 或 1280×720，输入为 {size}")


def audio_hash(ff, path):
    return subprocess.check_output(
        [ff, "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0",
         "-c:a", "copy", "-f", "hash", "-hash", "sha256", "-"], text=True, timeout=600
    ).strip()


def preview(source, out):
    source, out = source.resolve(), out.resolve()
    ff = require_ffmpeg()
    episode = source.is_dir()
    if episode:
        if not delivery.verified(source):
            raise ValueError("请指定已通过技术验收的集目录")
        data = editing.current(source)
        base = source / renderer.RENDER
        video, audio = base / renderer.CLEAN, base / renderer.FINAL
        if Path(delivery.report(source)["video"]).resolve() != audio.resolve():
            raise ValueError("该集当前验收的不是 FFmpeg 成片")
        request = read(base / renderer.REQUEST)
    else:
        video = audio = source
    before = verify_export.probe(ff, video)
    w, h = target(before)
    if episode and ((w, h) != (1080, 1920) or before["fps"] != 24):
        raise ValueError("项目时间线需要 720×1280、24 fps")
    original = file_sha256(audio)
    sound = audio_hash(ff, audio) if episode or before["has_audio"] else None
    out.mkdir(parents=True, exist_ok=False)
    clean, final = out / "clean_1080.mp4", out / "preview_1080.mp4"
    codec = ["-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
             "-threads", "4", "-movflags", "+faststart"]
    scale = f"scale={w}:{h}:flags=lanczos+accurate_rnd"
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        burn = None
        if episode:
            burn, _ = renderer._subtitle_filter(data, ff, work)
            renderer._run(ff, ["-i", str(video), "-map", "0:v:0", "-vf", scale,
                               "-an", *codec, str(clean)], work)
        inputs = ["-i", str(video)]
        if episode:
            inputs += ["-i", str(audio)]
        vf = scale + ("," + burn if burn else "")
        renderer._run(ff, [*inputs, "-map", "0:v:0", "-map", "1:a:0" if episode else "0:a:0?",
                           "-vf", vf, *codec, "-c:a", "copy", str(final)], work)
    after = verify_export.probe(ff, final)
    if ((after.get("width"), after.get("height")) != (w, h)
            or after.get("fps") != before["fps"]
            or abs(after["duration"] - before["duration"]) > 0.05
            or after["has_audio"] != bool(sound)
            or (sound and sound != audio_hash(ff, final))):
        raise ValueError("预览片尺寸、帧率、时长或原声复核失败")
    if file_sha256(audio) != original or (episode and not delivery.verified(source)):
        raise ValueError("处理期间源片或时间线发生变化，预览无效")
    if episode:
        request["expect"].update(width=w, height=h)
        save(out / renderer.REQUEST, request)
        subprocess.run([sys.executable, str(Path(verify_export.__file__).resolve()),
                        str(out / renderer.REQUEST), "--video", str(final),
                        "--against", str(clean)], check=True)
    result = {"source": str(source), "source_sha256": original, "filter": scale,
              "before": before, "after": after, "audio_hash": sound, "subtitles_redrawn": bool(burn),
              "preview": str(final), "preview_sha256": file_sha256(final)}
    save(out / "preview.json", result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="独立导出 1080P 预览，保留原声，不覆盖原片")
    parser.add_argument("source", type=Path, help="已验收的集目录，或 720P MP4 文件")
    parser.add_argument("out", type=Path, help="新目录，不能已存在")
    args = parser.parse_args()
    try:
        print(json.dumps(preview(args.source, args.out), ensure_ascii=False, indent=2))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"预览失败，未更新正式成片。{exc}\n")
