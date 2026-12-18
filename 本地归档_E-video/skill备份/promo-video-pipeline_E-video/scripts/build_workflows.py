"""Build ComfyUI API-format workflows from a project's shots.json.

Usage:
  python build_workflows.py --project <项目文件夹> [options]
        (--project defaults to the nearest ancestor folder holding 05_ComfyUI工作流/shots.json)

Reads   <project>/05_ComfyUI工作流/shots.json
Writes  <project>/05_ComfyUI工作流/wf_zimage_turbo[_tag]_api.json          keyframes, one branch per shot
        <project>/05_ComfyUI工作流/wf_minimax_h3_i2v_<shot>[_tag]_api.json  one image-to-video graph per shot

shots.json (list, one entry per shot):
  {"id": "shot_01", "seconds": 3,            edit length in seconds (the clip is trimmed in 剪映)
   "kf_prompt": "...",                       keyframe prompt (Z-Image Turbo)
   "motion_prompt": "...",                   motion prompt (MiniMax H3)
   "audio_prompt": "...",                    RECOMMENDED: native audio block (dialogue / SFX / no music / no on-screen text)
   "subtitle": "..."}

MiniMax H3 generates video AND stereo audio jointly in one forward pass. If audio_prompt is
missing, the model invents its own random voice (verified: an unrelated shot produced a mumbled
Chinese phrase). Always write the exact dialogue, the speaker, timing, "no other speech" and
"no background music". BGM is added later in 剪映 as ONE continuous track. Subtitles are NEVER
burnt into the generated frames — they are added once in 剪映.

Keyframe output  -> <comfy output>/<prefix>_kf/<id>[_tag]_00001_.png
Video output     -> <comfy output>/video/<prefix>/<id>[_tag]_00001_.mp4  (124 frames = ~5 s at 24 fps)
comfy_run.py strips the counter on collection, giving 03_分镜/shot_01.png and 04_切片视频/shot_01.mp4.
The i2v graph reads <id>[_tag].png from the ComfyUI input folder (see comfy_run.py stage).
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import setup_stdout  # noqa: E402

DEFAULTS = {
    "kf_model": "z_image_turbo_bf16.safetensors",
    "kf_clip": "qwen_3_4b.safetensors",
    "kf_vae": "ae.safetensors",
    "i2v_model": "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
    "i2v_lora": "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
    "i2v_clip": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
    "i2v_vae": "minimax_h3_video_vae_fp16.safetensors",
    "i2v_audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
}


def keyframe_graph(shots, o) -> dict:
    g = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": o.kf_model, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": o.kf_clip, "type": "lumina2", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": o.kf_vae}},
        "4": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": 3.0}},
    }
    for i, shot in enumerate(shots):
        enc, neg, lat, ks, dec, save = (f"{10 + i * 6 + k}" for k in range(6))
        g[enc] = {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": shot["kf_prompt"]}}
        g[neg] = {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": [enc, 0]}}
        g[lat] = {"class_type": "EmptySD3LatentImage", "inputs": {"width": o.kf_width, "height": o.kf_height, "batch_size": 1}}
        g[ks] = {"class_type": "KSampler", "inputs": {
            "model": ["4", 0], "seed": o.seed + i, "steps": 8, "cfg": 1.0,
            "sampler_name": "res_multistep", "scheduler": "simple",
            "positive": [enc, 0], "negative": [neg, 0], "latent_image": [lat, 0], "denoise": 1.0}}
        g[dec] = {"class_type": "VAEDecode", "inputs": {"samples": [ks, 0], "vae": ["3", 0]}}
        g[save] = {"class_type": "SaveImage", "inputs": {"images": [dec, 0], "filename_prefix": f"{o.prefix}_kf/{shot['id']}{o.tag}"}}
    return g


def i2v_graph(shot, index, o) -> dict:
    start_image = f"{shot['id']}{o.tag}.png"
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": o.i2v_model, "weight_dtype": "default"}},
        "2": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": o.i2v_lora, "strength_model": 1.0}},
        "3": {"class_type": "CLIPLoader", "inputs": {"clip_name": o.i2v_clip, "type": "minimax", "device": "default"}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": o.i2v_vae}},
        "5": {"class_type": "VAELoader", "inputs": {"vae_name": o.i2v_audio_vae}},
        "6": {"class_type": "LoadImage", "inputs": {"image": start_image}},
        "7": {"class_type": "ImageScaleToTotalPixels", "inputs": {
            "image": ["6", 0], "upscale_method": "lanczos", "megapixels": o.megapixels, "resolution_steps": 32}},
        "8": {"class_type": "GetImageSize", "inputs": {"image": ["7", 0]}},
        "9": {"class_type": "MiniMaxH3ImageToVideo", "inputs": {
            "prompt": (shot["motion_prompt"] + shot.get("audio_prompt", "")).strip(),
            "width": ["8", 0], "height": ["8", 1], "length": o.frames,
            "first_frame": ["7", 0], "clip": ["3", 0], "vae": ["4", 0]}},
        "10": {"class_type": "RandomNoise", "inputs": {"noise_seed": o.seed + 100 + index}},
        "11": {"class_type": "BasicGuider", "inputs": {"model": ["2", 0], "conditioning": ["9", 0]}},
        "12": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "res_multistep"}},
        "13": {"class_type": "BasicScheduler", "inputs": {"model": ["2", 0], "scheduler": "simple", "steps": o.steps, "denoise": 1.0}},
        "14": {"class_type": "SamplerCustomAdvanced", "inputs": {
            "noise": ["10", 0], "guider": ["11", 0], "sampler": ["12", 0], "sigmas": ["13", 0], "latent_image": ["9", 1]}},
        "15": {"class_type": "VAEDecode", "inputs": {"samples": ["14", 0], "vae": ["4", 0]}},
        "16": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["14", 0], "vae": ["5", 0]}},
        "17": {"class_type": "CreateVideo", "inputs": {"images": ["15", 0], "fps": float(o.fps), "audio": ["16", 0]}},
        "18": {"class_type": "SaveVideo", "inputs": {
            "video": ["17", 0], "filename_prefix": f"video/{o.prefix}/{shot['id']}{o.tag}",
            "format": "auto", "format.codec": "auto", "codec": "auto"}},
    }


def parse_args():
    p = argparse.ArgumentParser(description="Build ComfyUI API workflows from shots.json")
    p.add_argument("--project", help="项目文件夹（含 05_ComfyUI工作流/shots.json）")
    p.add_argument("--prefix", default="promo", help="输出文件前缀，建议 ASCII（默认 promo）")
    p.add_argument("--tag", default="", help="重生成时加后缀，如 v2（输出文件名带后缀，不覆盖旧结果）")
    p.add_argument("--only", default="", help="只处理这些镜头，逗号分隔：shot_03,shot_04")
    p.add_argument("--kf-only", action="store_true", help="只生成关键帧工作流")
    p.add_argument("--i2v-only", action="store_true", help="只生成图生视频工作流")
    p.add_argument("--seed", type=int, default=20261209, help="基准种子（重生成时换一个）")
    p.add_argument("--kf-width", type=int, default=720)
    p.add_argument("--kf-height", type=int, default=1280)
    p.add_argument("--megapixels", type=float, default=0.522,
                   help="i2v 总像素：0.522≈544x960（9:16，推荐）；0.9216=720x1280（原生 720P，显存风险高，先单镜头试跑）；"
                        "0.415≈480x864 是旧的 5:9 值，已不推荐")
    p.add_argument("--frames", type=int, default=124,
                   help="MiniMax H3 训练范围约 124-362 帧，且须落在 17k+5 网格上："
                        "124/141/158/175/192/209/226/243/260/277/294/311/328/345/362。"
                        "成片每镜头时长应比切片短至少 0.5s，给叠化留余量")
    p.add_argument("--steps", type=int, default=8, help="turbo LoRA 用 8 步")
    p.add_argument("--fps", type=float, default=24)
    for k in DEFAULTS:
        p.add_argument(f"--{k.replace('_', '-')}", default=DEFAULTS[k], help=f"模型文件：{k}")
    return p.parse_args()


def main() -> None:
    setup_stdout()
    o = parse_args()
    if (o.frames - 5) % 17 != 0 or not 124 <= o.frames <= 362:
        legal = [f for f in range(124, 363) if (f - 5) % 17 == 0]
        raise SystemExit(f"--frames {o.frames} 不合法：MiniMax H3 要求 17k+5 且落在 124-362。"
                         f"可选值：{legal}")
    # 9:16 源图 -> 0.522MP≈544x960，0.9216MP≈720x1280；实际尺寸由 ComfyUI 的
    # ImageScaleToTotalPixels 按 resolution_steps=32 取整，跑完用 video_qa.py info 核对。
    print(f"切片参数：{o.megapixels}MP（9:16 源图，实际尺寸以 ComfyUI 输出为准），"
          f"{o.frames} 帧 ≈ {o.frames / o.fps:.2f}s；关键帧 {o.kf_width}x{o.kf_height}。"
          f" 提醒：成片每镜头时长至少比切片短 0.5s，否则叠化/片尾会吞掉素材。")
    proj = Path(o.project) if o.project else None
    if proj is None:
        cur = Path.cwd().resolve()
        for cand in [cur] + list(cur.parents):
            if (cand / "05_ComfyUI工作流" / "shots.json").exists():
                proj = cand
                break
    if proj is None or not (proj / "05_ComfyUI工作流" / "shots.json").exists():
        raise SystemExit("找不到 05_ComfyUI工作流/shots.json：请用 --project 指定项目文件夹")
    wf_dir = proj / "05_ComfyUI工作流"
    shots = json.loads((wf_dir / "shots.json").read_text(encoding="utf-8"))
    if o.only:
        wanted = [s.strip() for s in o.only.split(",") if s.strip()]
        missing = [w for w in wanted if w not in {s["id"] for s in shots}]
        if missing:
            raise SystemExit(f"shots.json 里没有这些镜头：{missing}")
        shots = [s for s in shots if s["id"] in wanted]
    tag = f"_{o.tag}" if o.tag else ""

    written = []
    if not o.i2v_only:
        fn = wf_dir / f"wf_zimage_turbo{tag}_api.json"
        fn.write_text(json.dumps(keyframe_graph(shots, o), ensure_ascii=False, indent=2), encoding="utf-8")
        written.append((fn.name, f"{len(shots)} 个镜头的关键帧"))
    if not o.kf_only:
        for i, shot in enumerate(shots):
            fn = wf_dir / f"wf_minimax_h3_i2v_{shot['id']}{tag}_api.json"
            fn.write_text(json.dumps(i2v_graph(shot, i, o), ensure_ascii=False, indent=2), encoding="utf-8")
            written.append((fn.name, f"{o.frames} 帧，首帧 {shot['id']}{tag}.png"))
    print(f"项目：{proj}")
    for name, note in written:
        print(f"  写出 {name}  ({note})")
    print("下一步：comfy_run.py run <工作流> --out <目标文件夹>   （i2v 前先 comfy_run.py stage 关键帧）")


if __name__ == "__main__":
    main()
