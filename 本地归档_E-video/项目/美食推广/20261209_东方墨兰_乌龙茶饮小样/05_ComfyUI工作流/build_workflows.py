"""Build ComfyUI API-format workflows for the 东方墨兰 sample from shots.json.

Usage:  python build_workflows.py            # build keyframe + all i2v workflows
        python build_workflows.py --kf-only  # only the keyframe (Z-Image Turbo) graph

Outputs (same folder):
  wf_zimage_turbo_api.json            one graph, one branch per shot -> 03_分镜/shot_XX.png
  wf_minimax_h3_i2v_shot_XX_api.json  one graph per shot (124 frames, trimmed in the edit) -> output/video/molan_shot_XX
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
SHOTS = json.loads((HERE / "shots.json").read_text(encoding="utf-8"))

KF_W, KF_H, KF_SEED = 720, 1280, 20261209
VIDEO_MEGAPIXELS = 0.415      # ~480x864 after rounding to multiples of 32
TURBO_STEPS = 8


# Node tooltip: "Frame count at 24 fps, snapped up to the model's 17k+5 grid (124 = ~5s;
# trained range is ~124-362, longer is untested)". Anything shorter is outside the trained
# range, so every shot is generated at 124 frames and trimmed to its edit length in 剪映.
H3_FRAMES = 124


def keyframe_graph() -> dict:
    g = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "z_image_turbo_bf16.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen_3_4b.safetensors", "type": "lumina2", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "ae.safetensors"}},
        "4": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": 3.0}},
    }
    for i, shot in enumerate(SHOTS):
        enc, neg, lat, ks, dec, save = (f"{10 + i * 6 + k}" for k in range(6))
        g[enc] = {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": shot["kf_prompt"]}}
        g[neg] = {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": [enc, 0]}}
        g[lat] = {"class_type": "EmptySD3LatentImage", "inputs": {"width": KF_W, "height": KF_H, "batch_size": 1}}
        g[ks] = {"class_type": "KSampler", "inputs": {
            "model": ["4", 0], "seed": KF_SEED + i, "steps": 8, "cfg": 1.0,
            "sampler_name": "res_multistep", "scheduler": "simple",
            "positive": [enc, 0], "negative": [neg, 0], "latent_image": [lat, 0], "denoise": 1.0}}
        g[dec] = {"class_type": "VAEDecode", "inputs": {"samples": [ks, 0], "vae": ["3", 0]}}
        g[save] = {"class_type": "SaveImage", "inputs": {"images": [dec, 0], "filename_prefix": f"molan_kf/{shot['id']}"}}
    return g


def i2v_graph(shot: dict, index: int, start_image: str, clip_name: str, image_input: str) -> dict:
    frames = H3_FRAMES
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "minimax_h3_fl2va_pruned_int8_convrot.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors", "strength_model": 1.0}},
        "3": {"class_type": "CLIPLoader", "inputs": {"clip_name": clip_name, "type": "minimax", "device": "default"}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_video_vae_fp16.safetensors"}},
        "5": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_audio_vae_fp32.safetensors"}},
        "6": {"class_type": "LoadImage", "inputs": {"image": start_image}},
        "7": {"class_type": "ImageScaleToTotalPixels", "inputs": {"image": ["6", 0], "upscale_method": "lanczos", "megapixels": VIDEO_MEGAPIXELS, "resolution_steps": 32}},
        "8": {"class_type": "GetImageSize", "inputs": {"image": ["7", 0]}},
        "9": {"class_type": "MiniMaxH3ImageToVideo", "inputs": {
            "prompt": shot["motion_prompt"], "width": ["8", 0], "height": ["8", 1], "length": frames,
            image_input: ["7", 0], "clip": ["3", 0], "vae": ["4", 0]}},
        "10": {"class_type": "RandomNoise", "inputs": {"noise_seed": KF_SEED + 100 + index}},
        "11": {"class_type": "BasicGuider", "inputs": {"model": ["2", 0], "conditioning": ["9", 0]}},
        "12": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "res_multistep"}},
        "13": {"class_type": "BasicScheduler", "inputs": {"model": ["2", 0], "scheduler": "simple", "steps": TURBO_STEPS, "denoise": 1.0}},
        "14": {"class_type": "SamplerCustomAdvanced", "inputs": {
            "noise": ["10", 0], "guider": ["11", 0], "sampler": ["12", 0], "sigmas": ["13", 0], "latent_image": ["9", 1]}},
        "15": {"class_type": "VAEDecode", "inputs": {"samples": ["14", 0], "vae": ["4", 0]}},
        "16": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["14", 0], "vae": ["5", 0]}},
        "17": {"class_type": "CreateVideo", "inputs": {"images": ["15", 0], "fps": 24.0, "audio": ["16", 0]}},
        "18": {"class_type": "SaveVideo", "inputs": {"video": ["17", 0], "filename_prefix": f"video/molan_{shot['id']}", "format": "auto", "format.codec": "auto", "codec": "auto"}},
    }


def main() -> None:
    (HERE / "wf_zimage_turbo_api.json").write_text(json.dumps(keyframe_graph(), ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote wf_zimage_turbo_api.json")
    if "--kf-only" in sys.argv:
        return
    # Defaults; patch after the server reports the exact input name / encoder options (see check_nodes.py).
    clip = sys.argv[sys.argv.index("--clip") + 1] if "--clip" in sys.argv else "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
    image_input = sys.argv[sys.argv.index("--image-input") + 1] if "--image-input" in sys.argv else "first_frame"
    for i, shot in enumerate(SHOTS):
        g = i2v_graph(shot, i, f"{shot['id']}.png", clip, image_input)
        fn = HERE / f"wf_minimax_h3_i2v_{shot['id']}_api.json"
        fn.write_text(json.dumps(g, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote {fn.name}  ({g['9']['inputs']['length']} frames)")


if __name__ == "__main__":
    main()
