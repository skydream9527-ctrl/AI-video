"""Serial SeedVR2 story enhancement and frame-accurate storefront protection."""
import hashlib
import json
import shutil
import threading
from pathlib import Path

from orchestrator import read, save
from state import file_sha256
from verify_export import probe

SIZE = {"width": 1080, "height": 1920}
VERSION = 1
FPS = 24
_SERIAL = threading.Lock()
MODEL = "seedvr2_3b_int8_convrot.safetensors"
VAE = "seedvr2_ema_vae_fp16.safetensors"


def current(out, evidence):
    return evidence.get("renderer") != "ffmpeg" or _is_hybrid(out)


def _is_hybrid(out):
    path = out / "render.json"
    return path.is_file() and read(path).get("enhancement", {}).get("version") == VERSION


def archive_legacy(out):
    if not (out / "final.mp4").is_file():
        return
    if _is_hybrid(out):
        return
    history = out / "_history" / file_sha256(out / "final.mp4")[:16]
    history.mkdir(parents=True, exist_ok=True)
    for name in ("final.mp4", "clean.mp4", "render.json", "final_request.json",
                 "final_verify.json", "final_verify.md"):
        if (out / name).is_file() and not (history / name).exists():
            shutil.copy2(out / name, history / name)


def ranges(data, clips):
    """Partition the composited timeline into half-open frame ranges."""
    tracks = data["video_tracks"]
    overlay = max((round(v["end"] * FPS) for v in tracks if v.get("mode") == "overlay"), default=0)
    main = [v for v in tracks if v.get("mode") != "overlay"]
    spans = []

    def add(start, end, method):
        if start >= end:
            return
        if spans and method == spans[-1]["method"] == "ffmpeg":
            spans[-1]["end"] = end
        else:
            spans.append(dict(start=start, end=end, method=method))

    for i, (clip, track) in enumerate(zip(clips, main, strict=True)):
        start, end = clip.start, clip.start + clip.count
        if (clip.still or track.get("broll") or track.get("storefront")
                or "门头" in str(clip.file) or "门头" in str(track.get("id", ""))):
            add(start, end, "ffmpeg")
            continue
        # Keep both sides of centered dissolves away from temporal inference.
        following = clips[i + 1].dissolve if i + 1 < len(clips) else 0
        left = min(end, max(start + (clip.dissolve + 1) // 2, overlay))
        right = max(left, end - (following + 1) // 2)
        add(start, left, "ffmpeg")
        add(left, right, "seedvr2")
        add(right, end, "ffmpeg")
    return spans


def graph(src, name):
    def node(kind, **args):
        return {"class_type": kind, "inputs": args}

    return {
        "1": node("LoadVideo", file=src),
        "2": node("GetVideoComponents", video=["1", 0]),
        "3": node("ImageScaleBy", image=["2", 0], upscale_method="lanczos", scale_by=1.5),
        "4": node("SeedVR2Preprocess", resized_images=["3", 0]),
        "5": node("VAELoader", vae_name=VAE),
        "6": node("VAEEncode", pixels=["4", 0], vae=["5", 0]),
        "7": node("SeedVR2TemporalChunk", latent=["6", 0], temporal_overlap=2,
                  chunking_mode="manual", **{"chunking_mode.frames_per_chunk": 29}),
        "8": node("UNETLoader", unet_name=MODEL, weight_dtype="default"),
        "9": node("SeedVR2Conditioning", model=["8", 0], vae_conditioning=["7", 0]),
        "10": node("KSampler", model=["8", 0], seed=959948902156062, steps=1, cfg=1.0,
                   sampler_name="euler", scheduler="simple", positive=["9", 0],
                   negative=["9", 1], latent_image=["7", 0], denoise=1.0),
        "11": node("SeedVR2TemporalMerge", latents=["10", 0], temporal_overlap=["7", 1]),
        "12": node("VAEDecode", samples=["11", 0], vae=["5", 0]),
        "13": node("SeedVR2PostProcessing", images=["12", 0], original_resized_images=["3", 0],
                   color_correction_method="none"),
        "14": node("CreateVideo", images=["13", 0], fps=["2", 2], bit_depth=8),
        "15": node("SaveVideo", video=["14", 0], filename_prefix="video/SeedVR2_1080/" + name,
                   format="mp4", **{"format.codec": "h264", "format.codec.encoding": "re-encode",
                                    "format.codec.encoding.crf": 8.0}),
    }


def check_nodes(info):
    missing = sorted({v["class_type"] for v in graph("", "").values()} - info.keys())
    if missing:
        raise ValueError("ComfyUI 缺少超分节点 " + ", ".join(missing))
    for loader, field, weight in (("UNETLoader", "unet_name", MODEL), ("VAELoader", "vae_name", VAE)):
        if weight not in info[loader]["input"]["required"][field][0]:
            raise ValueError("ComfyUI 未加载 SeedVR2 权重 " + weight)


def submit(src, folder, key):
    import bridge
    import comfy_start
    import production_guard

    workflow = folder / "workflow.json"
    pending = workflow.with_suffix(".pending.json")
    meta = {"hold_pending": True, "input_sha": key, "output_node": "15"}
    with _SERIAL, production_guard.gpu_stage():
        comfy_start.ensure(bridge.COMFY_URL, bridge.comfy_status)
        if not pending.exists():
            queue = bridge.http_get("/queue", timeout=10)
            if queue["queue_running"] or queue["queue_pending"]:
                raise ValueError("ComfyUI 队列有其他任务，空闲后请再次执行 render")
            check_nodes(bridge.http_get("/object_info", timeout=30))
            staged = bridge.stage(str(src))
            path = (Path(staged.get("subfolder", "")) / staged["name"]).as_posix()
            save(workflow, graph(path, "up_" + key[:16]))
        try:
            saved = bridge.run_workflow(str(workflow), str(folder), 5400, meta)
        except (SystemExit, OSError) as exc:
            raise ValueError(f"SeedVR2 任务未完成，检查 {pending} 和 ComfyUI 历史。{exc}") from exc
    outputs = [Path(f) for f in saved if f.lower().endswith(".mp4")]
    if len(outputs) != 1:
        raise ValueError(f"SeedVR2 输出异常，请检查 {workflow}")
    return outputs[0], meta["prompt_id"]


def validate(ffmpeg, video, count):
    info = probe(ffmpeg, video)
    if (any(info.get(k) != v for k, v in SIZE.items()) or info.get("fps") != FPS
            or abs(info["duration"] - count / FPS) > 0.011):
        raise ValueError(f"超分输出规格错误，预期 1080×1920、24fps、{count} 帧，实测 {info}")


def upscale(src, cache, ffmpeg, count):
    config = json.dumps([VERSION, graph("", ""), file_sha256(src)], sort_keys=True)
    key = hashlib.sha256(config.encode()).hexdigest()
    folder = cache / key[:20]
    folder.mkdir(parents=True, exist_ok=True)
    result, video = folder / "result.json", folder / "story.mp4"
    pending = folder / "workflow.pending.json"
    if result.exists() and video.exists():
        row = read(result)
        if row["key"] == key and file_sha256(video) == row["sha256"]:
            return video, {**row, "cached": True}
    staged = src.with_name("svr_" + key[:16] + ".mp4")
    src.replace(staged)
    output, prompt = submit(staged, folder, key)
    validate(ffmpeg, output, count)
    output.replace(video)
    row = dict(key=key, sha256=file_sha256(video), prompt_id=prompt)
    save(result, row)
    pending.unlink(missing_ok=True)
    return video, {**row, "cached": False}


def enhance(data, clips, ffmpeg, work, out, run):
    spans = ranges(data, clips)
    inputs, filters, labels = [], [], []
    for i, span in enumerate(spans):
        start, end = span["start"], span["end"]
        trim = f"trim=start_frame={start}:end_frame={end},setpts=PTS-STARTPTS"
        src = work / "source720.mp4"
        if span["method"] == "seedvr2":
            cut = work / "cut.mp4"
            run(ffmpeg, ["-i", str(src), "-vf", trim, "-an", "-c:v", "libx264",
                         "-preset", "veryfast", "-crf", "0", "-pix_fmt", "yuv420p", str(cut)], work)
            src, row = upscale(cut, out / ".seedvr2", ffmpeg, end - start)
            span.update(row)
            transform = "null"
        else:
            transform = trim + ",scale=1080:1920:flags=lanczos+accurate_rnd"
        inputs.extend(["-i", str(src.resolve())])
        filters.append(f"[{i}:v]{transform},setsar=1,settb=1/{FPS},setpts=N[v{i}]")
        labels.append(f"[v{i}]")
    filters.append("".join(labels) + f"concat=n={len(spans)}:v=1:a=0[clean]")
    run(ffmpeg, [*inputs, "-filter_complex", ";".join(filters), "-map", "[clean]", "-an",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(FPS), "-preset", "veryfast",
                 "-crf", "14", "clean.mp4"], work)
    validate(ffmpeg, work / "clean.mp4", spans[-1]["end"])
    return dict(version=VERSION, **SIZE, fps=FPS, model=MODEL, vae=VAE, ranges=spans)
