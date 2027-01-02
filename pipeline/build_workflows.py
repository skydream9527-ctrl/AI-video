#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""由 shots.json 生成 MiniMax H3 的 ComfyUI API 工作流（全项目统一入口）。

合并自各视频项目 05_ComfyUI工作流/ 下的三份拷贝（001 仅 T2V 旧版已被本版覆盖）。

用法：
  python build_workflows.py --shots <项目>/05_ComfyUI工作流/shots.json
  python build_workflows.py --shots shots.json --i2v                 # 图生视频，首帧取 shot.first_frame
  python build_workflows.py --shots shots.json --only shot_01 --i2v  # 只生成一镜
  python build_workflows.py --shots shots.json --frames 243 --steps 6 --out <目录>
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import shot_spec
from check_shots import check, report
from rules import total_prompt


def apply_sol(wf: dict) -> None:
    """Opt-in SOL for native H3. Keep the audio and conditioning rows dense."""
    wf["18"] = {"class_type": "BlockSparseAttention", "inputs": {
        "model": ["2", 0], "selection": "sol-attn", "selection.tau": 1.0,
        "start_percent": 0.2, "end_percent": 0.9, "dense_blocks": "",
        "min_tokens": 12288, "extra_tokens": 256,
        "sink_conditioning": "exact_kv_and_rows", "verbose": True}}
    wf["10"]["inputs"]["model"] = ["18", 0]


def build(shot: dict, spec: dict, i2v: bool) -> dict:
    if shot.get("broll"):
        raise ValueError("实拍动效无需 H3 工作流")
    if "frames" in shot or "length" in shot:
        spec = shot_spec.resolve(shot, spec)
    if shot.get("h3_prompt") and not i2v:
        raise SystemExit(f"[build] {shot['id']} 的 h3_prompt 需要首帧，请使用 --i2v")
    prompt = total_prompt(shot)
    unet, clip = spec["diffusion_model"], spec["text_encoder"]
    vvae, avae, lora = spec["video_vae"], spec["audio_vae"], spec["turbo_lora"]
    w, h, length = spec["width"], spec["height"], spec["frames"]
    h3_inputs = {
        "clip": ["3", 0], "vae": ["4", 0], "prompt": prompt,
        "width": w, "height": h, "length": length,
    }
    wf = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": unet, "weight_dtype": "default"}},
        "2": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": lora, "strength_model": 1.0}},
        "3": {"class_type": "CLIPLoader", "inputs": {"clip_name": clip, "type": "minimax", "device": "default"}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": vvae}},
        "5": {"class_type": "VAELoader", "inputs": {"vae_name": avae}},
        "6": {"class_type": "MiniMaxH3ImageToVideo", "inputs": h3_inputs},
        "7": {"class_type": "RandomNoise", "inputs": {"noise_seed": shot["seed"]}},
        "8": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": spec["sampler"]}},
        "9": {"class_type": "BasicScheduler", "inputs": {
            "model": ["2", 0], "scheduler": spec["scheduler"], "steps": spec["steps"], "denoise": 1.0}},
        # 12GB / 24GB 都需要：DynamicVRAM 会让约 15GB 文本编码器常驻，导致 DiT 无显存可加载。
        # 先完成 H3 文本/首帧编码，再经桥接节点卸载编码器与 VAE，最后进入采样。
        "17": {"class_type": "AIVideoH3MemoryBridge", "inputs": {
            "conditioning": ["6", 0], "latent": ["6", 1]}},
        "10": {"class_type": "BasicGuider", "inputs": {"model": ["2", 0], "conditioning": ["17", 0]}},
        "11": {"class_type": "SamplerCustomAdvanced", "inputs": {
            "noise": ["7", 0], "guider": ["10", 0], "sampler": ["8", 0],
            "sigmas": ["9", 0], "latent_image": ["17", 1]}},
        "12": {"class_type": "VAEDecode", "inputs": {"samples": ["11", 0], "vae": ["4", 0]}},
        "13": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["11", 0], "vae": ["5", 0]}},
        "14": {"class_type": "CreateVideo", "inputs": {
            "images": ["12", 0], "audio": ["13", 0], "fps": spec["fps"], "bit_depth": 8}},
        "15": {"class_type": "SaveVideo", "inputs": {
            "video": ["14", 0], "filename_prefix": f"video/{shot['id']}",
            "format": "auto", "codec": "auto"}},
    }
    if i2v:
        if not str(shot.get("first_frame") or "").strip():
            raise SystemExit(f"[build] {shot['id']} 缺少 first_frame 字段，无法生成 I2V 工作流")
        wf["16"] = {"class_type": "LoadImage", "inputs": {"image": shot["first_frame"]}}
        h3_inputs["first_frame"] = ["16", 0]
    attention = spec.get("h3_attention", "default")
    if attention == "sol":
        apply_sol(wf)
    elif attention != "default":
        raise ValueError("spec.h3_attention 仅支持 default 或 sol")
    return wf


def set_first_frame(wf: dict, image: str) -> dict:
    """把首帧文件名写进唯一的 LoadImage 节点（按 class_type 找，不写死节点号）；返回新工作流。"""
    node_ids = [k for k, node in wf.items() if node.get("class_type") == "LoadImage"]
    if len(node_ids) != 1:
        raise SystemExit(f"[build] 工作流应恰好有 1 个 LoadImage 节点，实际 {len(node_ids)} 个: {node_ids}")
    node = wf[node_ids[0]]
    return {**wf, node_ids[0]: {**node, "inputs": {**node["inputs"], "image": image}}}


def main() -> None:
    ap = argparse.ArgumentParser(description="shots.json -> MiniMax H3 ComfyUI API 工作流")
    ap.add_argument("--shots", required=True, help="shots.json 路径（唯一数据源）")
    ap.add_argument("--out", default=None, help="工作流输出目录，默认与 shots.json 同目录")
    ap.add_argument("--only", nargs="*", default=None)
    ap.add_argument("--i2v", action="store_true", help="以 shots.json 中的 first_frame 作首帧（图生视频）")
    ap.add_argument("--frames", type=int)
    ap.add_argument("--width", type=int)
    ap.add_argument("--height", type=int)
    ap.add_argument("--steps", type=int)
    ap.add_argument("--tag", default="")
    a = ap.parse_args()

    shots_path = Path(a.shots).resolve()
    if not shots_path.is_file():
        raise SystemExit(f"[build] shots.json 不存在: {shots_path}")
    out_dir = Path(a.out).resolve() if a.out else shots_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    data = json.loads(shots_path.read_text(encoding="utf-8-sig"))
    spec = dict(data["spec"])
    for key in ("frames", "width", "height", "steps"):
        val = getattr(a, key)
        if val is not None:
            spec[key] = val
    if spec["frames"] % 17 != 5:
        raise SystemExit(f"frames 必须落在 17k+5 网格，当前 {spec['frames']}")

    errors, warnings = check(data, i2v=a.i2v, need_speedup=False, only=a.only)
    report(errors, warnings, "[build]")
    if errors:
        raise SystemExit("[build] shots.json 校验未通过，已停止；修正后重跑")

    for shot in data["shots"]:
        if a.only and shot["id"] not in a.only:
            continue
        if shot.get("broll"):
            print(f"[build] {shot['id']} 实拍动效，跳过 H3")
            continue
        if a.frames is not None:
            shot = {**shot, "frames": a.frames, "seconds": a.frames / spec["fps"]}
        wf = build(shot, spec, a.i2v)
        suffix = ("_" + a.tag) if a.tag else ""
        prefix = "h3_i2v" if a.i2v else "h3_t2v"
        out = out_dir / f"wf_{prefix}_{shot['id']}{suffix}_api.json"
        out.write_text(json.dumps(wf, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[build] {out.name}  {spec['width']}x{spec['height']} / {wf['6']['inputs']['length']} 帧 / "
              f"{spec['steps']} 步 / seed {shot['seed']} / "
              f"{'首帧 ' + shot['first_frame'] if a.i2v else 'T2V'}")


if __name__ == "__main__":
    main()
