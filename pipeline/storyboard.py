#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""剧情卡 -> 9/16 幅人物与剧情设定图 -> H3 视频生成 的前置编排工具。

新流程（详见 pipeline/docs/剧情卡设定图工作流.md）：
  1. 写 story_cards.json：风格基线 + 人物设定卡 + 场景卡 + 9/16 个剧情格（beat）
  2. validate   校验剧情卡结构与引用完整性
  3. tasks      生成设定图任务清单：
                  --backend trae  输出 image_tasks.json，由 Trae GenerateImage 逐格执行
                  --backend comfy 输出 ComfyUI 文生图 API 工作流，用 bridge.py run 执行
  4. 人工看图、不合格格换种子/改卡重出；sheet 拼 3x3 / 4x4 总览图辅助质检
  5. link       把确认后的设定图裁成 H3 首帧尺寸并回写 shots.json 的 first_frame
  6. scaffold   （可选）从剧情卡直接生成 shots.json 骨架，再人工细化提示词
  7. 后续交给 build_workflows.py --i2v 与 bridge.py run，流程不变
"""
from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import tempfile
from pathlib import Path

from ffmpeg_path import require_ffmpeg
from rules import CJK_RUN_RE, split_negations
from store_locator import store_subdir
from safe_crop import crop_vf, parse_safe_crop, pre_crop_vf

GRID_LAYOUT = {3: (3, 1), 4: (2, 2), 6: (3, 2), 9: (3, 3), 16: (4, 4)}
GRID_MIN, GRID_MAX = 1, 16


def grid_layout(grid: int) -> tuple[int, int]:
    """拼图行列：常用规格沿用固定布局，其余 1~16 按接近正方形自动排。"""
    if grid in GRID_LAYOUT:
        return GRID_LAYOUT[grid]
    cols = math.ceil(math.sqrt(grid))
    rows = math.ceil(grid / cols)
    return cols, rows
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
DEFAULT_SEED_BASE = 20261400
# Z-Image-Turbo 采样前的模型偏移，与 E:/video 实测通过的关键帧工作流一致（shift=3）
AURAFLOW_SHIFT = 3.0
# Z-Image-Turbo 官方 ComfyUI 拆分格式（docs.comfy.org 模板实测）：
# diffusion_models + text_encoders(lumina2) + 独立 VAE，8 步 / cfg 1 / res_multistep+simple
# 默认用 int8 主模型 + fp8 文本编码器：BF16 版合计约 19 GiB，在 32GB 内存机器上
# 会在加载阶段耗尽系统提交内存或显存
DEFAULT_T2I = {
    "unet": "z_image_turbo_int8_convrot.safetensors",
    "clip": "qwen_3_4b_fp8_mixed.safetensors",
    "clip_type": "lumina2",
    "vae": "ae.safetensors",
    "steps": 8,
    "cfg": 1.0,
    "sampler": "res_multistep",
    "scheduler": "simple",
    "width": 544,
    "height": 960,
}
DEFAULT_NEGATIVE = (
    "no signage, no lettering, no posters, no price lists, no calligraphy, "
    "no text, no watermark, no logo, no phones, no visible screens, distorted faces, extra fingers"
)
# scaffold 出的 shots.json 默认 H3 规格（与 002/003 项目实测档一致）
DEFAULT_H3_SPEC = {
    "width": 544, "height": 960, "fps": 24, "frames": 243, "seconds": 10.125,
    "steps": 6, "scheduler": "simple", "sampler": "res_multistep",
    "diffusion_model": "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
    "text_encoder": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
    "video_vae": "minimax_h3_video_vae_int8_convrot.safetensors",
    "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
    "turbo_lora": "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
}


# ---------- 加载与校验 ----------

def load_cards(path: Path) -> dict:
    if not path.is_file():
        raise SystemExit(f"[storyboard] 剧情卡不存在: {path}")
    cards = json.loads(path.read_text(encoding="utf-8-sig"))
    return validate_cards(cards)


def validate_cards(cards: dict) -> dict:
    for key in ("project", "grid", "style", "characters", "scenes", "beats"):
        if key not in cards:
            raise SystemExit(f"[storyboard] 剧情卡缺少顶层字段: {key}")
    grid = cards["grid"]
    if not isinstance(grid, int) or not (GRID_MIN <= grid <= GRID_MAX):
        raise SystemExit(f"[storyboard] grid 须为 {GRID_MIN}~{GRID_MAX} 的整数，当前 {grid}")
    if not isinstance(cards["characters"], list) or (not cards["characters"] and any(b.get("characters") for b in cards["beats"])):
        raise SystemExit("[storyboard] characters 至少需要一张人物设定卡")
    if not isinstance(cards["scenes"], list) or not cards["scenes"]:
        raise SystemExit("[storyboard] scenes 至少需要一张场景卡")

    char_ids = {c["id"] for c in cards["characters"] if "id" in c}
    scene_ids = {s["id"] for s in cards["scenes"] if "id" in s}
    beats = cards["beats"]
    if not isinstance(beats, list) or not beats:
        raise SystemExit("[storyboard] beats 不能为空")
    seen_cells = set()
    for i, b in enumerate(beats, 1):
        for key in ("cell", "shot", "scene", "characters", "composition", "action"):
            if key not in b:
                raise SystemExit(f"[storyboard] 第 {i} 个 beat 缺少字段: {key}")
        if not isinstance(b["cell"], int) or not (1 <= b["cell"] <= grid):
            raise SystemExit(f"[storyboard] beat cell 必须是 1~{grid} 的整数: {b.get('cell')}")
        if b["cell"] in seen_cells:
            raise SystemExit(f"[storyboard] cell {b['cell']} 重复")
        seen_cells.add(b["cell"])
        if b["scene"] not in scene_ids:
            raise SystemExit(f"[storyboard] cell {b['cell']} 引用了未定义场景: {b['scene']}")
        unknown = [c for c in b["characters"] if c not in char_ids]
        if unknown:
            raise SystemExit(f"[storyboard] cell {b['cell']} 引用了未定义人物: {unknown}")
    if len(beats) != grid:
        print(f"[storyboard] 提示: grid={grid} 但只定义了 {len(beats)} 个 beat，空缺格需补齐后再拼图")
    cards.setdefault("negative", DEFAULT_NEGATIVE)
    return cards


# ---------- 提示词组装 ----------

def _index(cards: dict, key: str) -> dict:
    return {item["id"]: item for item in cards[key]}


def _raw_prompt_parts(cards: dict, beat: dict, exclusions: list[str] | None = None) -> list[str]:
    scenes = _index(cards, "scenes")
    chars = _index(cards, "characters")
    scene = scenes[beat["scene"]]
    scene_desc = scene.get("lock") or scene.get("name", "")
    parts = [cards["style"].strip(), f"Scene: {scene_desc}".strip()]
    positions = beat.get("cast_positions")
    if positions and beat.get("image_prompt_extra"):
        parts.append(beat["image_prompt_extra"])
    for cid in beat["characters"]:
        c = chars[cid]
        # 只用英文名：中文进正向提示词会诱发模型在画面里写字（R-IMG-01）
        name = str(c.get("name_en") or "").strip()
        label = f"Character {cid} ({name})" if name else f"Character {cid}"
        lock = c.get("lock", "")
        if positions:
            # A restriction on the second actor must never suppress the first
            # actor's distinguishing feature across the entire frame.
            label = name.split(",")[0] or cid
            lock, terms = split_negations(re.sub(r"(?i)\babsolutely\s+no\s+", "no ", lock))
            if exclusions is not None:
                exclusions.extend(f"{term} on {label}" for term in terms)
        parts.append(f"{label}: {lock}".strip())
        if c.get("wardrobe"):
            owner = label if positions else f"Character {cid}"
            parts.append(f"{owner} wardrobe: {c['wardrobe']}".strip())
    shot_type = beat.get("shot_type", "medium shot")
    parts.append(
        f"Shot: {shot_type}. Composition: {beat['composition']}. "
        f"Action: {beat['action']}. Emotion: {beat.get('emotion', 'natural')}."
    )
    if beat.get("image_prompt_extra") and not positions:
        parts.append(str(beat["image_prompt_extra"]).strip())
    return [p for p in parts if p]


def compose_prompts(cards: dict, beat: dict) -> tuple[str, str]:
    """返回 (正向, 负向)。R-IMG-01（P18 2026-12-21）：正向只留纯净描述，否定子句一律移进负向。

    第二轮把 no subtitles / no text 堆进正向，Z-Image 反而画出字幕；第三轮正向零否定才稳定。
    """
    positives: list[str] = []
    moved: list[str] = []
    for part in _raw_prompt_parts(cards, beat, moved):
        pos, negs = split_negations(part)
        pos = CJK_RUN_RE.sub("", pos).strip(" ,")
        if pos:
            positives.append(pos)
        moved.extend(negs)
    negative = str(cards.get("negative") or DEFAULT_NEGATIVE).strip()
    raw_extra = beat.get("negative_extra") or []
    extra = [str(x).strip() for x in (raw_extra if isinstance(raw_extra, list) else [raw_extra])]
    seen = {t.strip().lower() for t in negative.split(",")}
    for term in [*moved, *extra]:
        if term and term.lower() not in seen and f"no {term.lower()}" not in seen:
            negative += f", {term}"
            seen.add(term.lower())
    return ". ".join(positives), negative


def compose_prompt(cards: dict, beat: dict) -> str:
    """正向提示词（兼容旧调用）；负向见 compose_prompts。"""
    return compose_prompts(cards, beat)[0]


def cell_filename(cell: int) -> str:
    return f"cell_{cell:02d}"


def find_cell_image(images_dir: Path, cell: int) -> Path | None:
    """找某格设定图：优先 cell_XX.png/jpg，其次 ComfyUI SaveImage 原名 cell_XX_00001_.png（取最新）。

    bridge.py run 会按 ComfyUI 返回的文件名原样下载（cell_01_00001_.png），
    旧逻辑只认 cell_01.png，导致 link/sheet 必报「缺设定图」。
    """
    base = cell_filename(cell)
    for ext in IMAGE_EXTS:
        exact = images_dir / f"{base}{ext}"
        if exact.is_file():
            return exact
    candidates = [p for p in images_dir.glob(f"{base}_*")
                  if p.suffix.lower() in IMAGE_EXTS and p.is_file()]
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def ref_search_dirs(cards_path: Path, project: Path) -> list[Path]:
    """实拍底图查找顺序：剧情卡目录 → 项目 02_素材/raw → 02_素材 → 上层门店 raw_photos → store_ref 门店 raw_photos。"""
    dirs = [cards_path.parent, project / "02_素材" / "raw", project / "02_素材"]
    for parent in project.parents:
        raw_photos = parent / "raw_photos"
        if raw_photos.is_dir():
            dirs.append(raw_photos)
            break
    store_raw = store_subdir(project, "raw_photos")  # 单条项目经 project.json 的 store_ref 复用门店
    if store_raw and store_raw.resolve() not in {d.resolve() for d in dirs}:
        dirs.append(store_raw)
    return dirs


def beat_crop(beat: dict) -> dict | None:
    crop, err = parse_safe_crop(beat.get("ref_crop"))
    if err:
        raise SystemExit(f"[storyboard] cell {beat.get('cell')}: {err}")
    return crop


# ---------- 子命令 ----------

def build_comfy_image_workflow(cards: dict, beat: dict, seed: int) -> tuple[dict, str]:
    """按 beat 模式构建本地 ComfyUI 生图工作流：
    - 若 beat 含 ref_image 且未指定纯 t2i，则走本地 Img2Img（LoadImage -> ImageScale -> VAEEncode -> KSampler(denoise<1)），
      以真实门店照片做场景底图融合角色与构图；
    - 否则走本地 Z-Image-Turbo 纯文生图（EmptySD3LatentImage 16 通道 latent, denoise=1.0）。
    返回 (workflow_dict, mode_label)。
    """
    t2i = dict(DEFAULT_T2I)
    t2i.update(cards.get("t2i", {}))
    mode = str(beat.get("first_frame_mode") or "").strip().lower()
    ref_image = str(beat.get("ref_image") or "").strip()
    if mode == "comfy_i2i" and not ref_image:
        raise SystemExit("comfy_i2i 缺少 ref_image")
    use_i2i = bool(ref_image) and mode != "comfy_t2i"
    # 纯文生图（EmptySD3LatentImage 16 通道）必须 denoise=1.0；仅图生图融合模式使用较低 denoise 保留真实门店底图
    denoise = float(beat.get("denoise", 0.65)) if use_i2i else 1.0
    positive, negative = compose_prompts(cards, beat)

    wf = {
        "1": {"class_type": "UNETLoader", "inputs": {
            "unet_name": t2i["unet"], "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": t2i["clip"], "type": t2i["clip_type"], "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": t2i["vae"]}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": positive}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": negative}},
    }
    wf["13"] = {"class_type": "ModelSamplingAuraFlow", "inputs": {
        "model": ["1", 0], "shift": AURAFLOW_SHIFT}}
    if use_i2i:
        # 含字底图先在本地按安全裁切框裁好（cmd_tasks 写入 ref_image_staged），再上传给 LoadImage
        staged = str(beat.get("ref_image_staged") or "").strip() or Path(ref_image).name
        wf["10"] = {"class_type": "LoadImage", "inputs": {"image": staged}}
        wf["11"] = {"class_type": "ImageScale", "inputs": {
            "image": ["10", 0], "upscale_method": "lanczos",
            "width": t2i["width"], "height": t2i["height"], "crop": "center"}}
        wf["6"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["11", 0], "vae": ["3", 0]}}
        mode_label = "comfy_i2i"
    else:
        # Z-Image 的 VAE 是 16 通道（ae.safetensors decoder.conv_in 为 [512,16,3,3]），
        # EmptyLatentImage 固定 4 通道会在解码时维度不符，t2i 必须用 EmptySD3LatentImage
        wf["6"] = {"class_type": "EmptySD3LatentImage", "inputs": {
            "width": t2i["width"], "height": t2i["height"], "batch_size": 1}}
        mode_label = "comfy_t2i"

    wf["7"] = {"class_type": "KSampler", "inputs": {
        "model": ["13", 0], "positive": ["4", 0], "negative": ["5", 0], "latent_image": ["6", 0],
        "seed": seed, "steps": t2i["steps"], "cfg": t2i["cfg"],
        "sampler_name": t2i["sampler"], "scheduler": t2i["scheduler"], "denoise": denoise}}
    wf["8"] = {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["3", 0]}}
    wf["9"] = {"class_type": "SaveImage", "inputs": {
        "images": ["8", 0], "filename_prefix": f"storyboard/{cell_filename(beat['cell'])}"}}
    return wf, mode_label


def select_first_frame_beats(beats: list[dict]) -> dict[str, dict]:
    """每个 shot 只选一张首帧格：优先显式 is_first_frame=True，否则取最小 cell 号（避免多格覆盖成尾帧）。"""
    chosen: dict[str, dict] = {}
    for b in sorted(beats, key=lambda x: x["cell"]):
        sid = b["shot"]
        if sid not in chosen:
            chosen[sid] = b
        elif b.get("is_first_frame") and not chosen[sid].get("is_first_frame"):
            chosen[sid] = b
    return chosen


def _resolve_ref_image(ref: str, search_dirs: list[Path]) -> Path | None:
    p = Path(ref)
    if p.is_file():
        return p.resolve()
    for d in search_dirs:
        cand = d / ref
        if cand.is_file():
            return cand.resolve()
        cand2 = d / p.name
        if cand2.is_file():
            return cand2.resolve()
    return None


def cmd_tasks(a: argparse.Namespace) -> None:
    cards = load_cards(Path(a.cards))
    images_dir = Path(a.images_dir).resolve()
    images_dir.mkdir(parents=True, exist_ok=True)
    beats = sorted(cards["beats"], key=lambda b: b["cell"])

    if a.backend == "trae":
        tasks = [{
            "id": cell_filename(b["cell"]),
            "path": str(images_dir / cell_filename(b["cell"])),
            "image_size": a.image_size,
            "prompt": compose_prompt(cards, b),
        } for b in beats if str(b.get("first_frame_mode") or "").lower() != "photo_crop"]
        out = Path(a.out).resolve() if a.out else images_dir.parent / "image_tasks.json"
        out.write_text(json.dumps(tasks, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[tasks] {len(tasks)} 个 Trae GenerateImage 任务 -> {out}")
        print("[tasks] 由 Trae 代理逐格调用 GenerateImage，产物落在 " + str(images_dir))
        return

    # backend == comfy：每格一个本地 ComfyUI 工作流（支持 comfy_i2i 实拍融合 / comfy_t2i 文生图 / photo_crop 直裁跳过）
    t2i = dict(DEFAULT_T2I)
    t2i.update(cards.get("t2i", {}))
    out_dir = Path(a.out).resolve() if a.out else images_dir.parent / "t2i_workflows"
    out_dir.mkdir(parents=True, exist_ok=True)
    cards_path = Path(a.cards).resolve()
    search_dirs = ref_search_dirs(cards_path, cards_path.parent.parent)
    # 种子跟随本集 seed_base（campaign 编译写入），避免不同集同一格位用同一个种子、构图雷同
    seed_base = a.seed_base if a.seed_base is not None else int(cards.get("seed_base") or DEFAULT_SEED_BASE)
    manifest: list[dict] = []
    generated_count = 0
    for b in beats:
        cid = cell_filename(b["cell"])
        mode = str(b.get("first_frame_mode") or "").strip().lower()
        if mode == "photo_crop":
            manifest.append({
                "cell": b["cell"], "id": cid, "shot": b["shot"],
                "mode": "photo_crop", "ref_image": b.get("ref_image", ""), "workflow": None,
            })
            continue
        stage_path = _prepare_i2i_ref(b, search_dirs, out_dir / "refs", cid)
        beat = dict(b, ref_image_staged=stage_path.name) if stage_path else b
        seed = seed_base + b["cell"]
        wf, mode_label = build_comfy_image_workflow(cards, beat, seed)
        prefix = "wf_i2i" if mode_label == "comfy_i2i" else "wf_t2i"
        f = out_dir / f"{prefix}_{cid}_api.json"
        f.write_text(json.dumps(wf, ensure_ascii=False, indent=2), encoding="utf-8")
        generated_count += 1
        manifest.append({
            "cell": b["cell"], "id": cid, "shot": b["shot"], "seed": seed,
            "mode": mode_label, "ref_image": b.get("ref_image", ""),
            "stage": str(stage_path) if stage_path else "",
            "workflow": str(f),
        })
    (out_dir / "comfy_tasks.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[tasks] {generated_count} 个本地 ComfyUI 工作流（共 {len(beats)} 格，清单见 comfy_tasks.json）-> {out_dir}")
    print(f"[tasks] 模型 {t2i['unet']} + {t2i['clip']} + {t2i['vae']}，种子基数 {seed_base}"
          "（comfy_i2i 格提交前需先 bridge.py stage <清单里的 stage 文件>）")
    print(f"[tasks] 逐格提交: python pipeline/bridge.py run <wf.json> --out {images_dir}")


def reference_path(beat: dict, search_dirs: list[Path]) -> Path | None:
    """A cast image may not fall back to a same-named scene photo."""
    from state import file_sha256
    from store_locator import require_store_dir

    role = beat.get("cast_reference")
    if not role:
        return _resolve_ref_image(beat["ref_image"], search_dirs)
    store = require_store_dir(search_dirs[0])
    path = (store / role["file"]).resolve()
    if (not path.is_relative_to(store) or not path.is_file()
            or file_sha256(path) != role["sha256"]):
        raise ValueError("角色参考图缺失或已变化，请检查后重新编译并选择首帧")
    return path


def _prepare_i2i_ref(beat: dict, search_dirs: list[Path], refs_dir: Path, cid: str) -> Path | None:
    """返回图生图需要 stage 到 ComfyUI input 的本地文件（绝对路径）；文生图返回 None。

    带安全裁切框时先在本地裁好写到 refs/，避免把招牌/亮屏送进模型。
    """
    mode = str(beat.get("first_frame_mode") or "").strip().lower()
    ref = str(beat.get("ref_image") or "").strip()
    if mode == "comfy_t2i" or not ref:
        return None
    src = reference_path(beat, search_dirs)
    if src is None:
        raise SystemExit(f"[tasks] {cid} 找不到图生图底图: {ref}（查找目录: {[str(d) for d in search_dirs]}）")
    crop = beat_crop(beat)
    if not crop:
        return src.resolve()
    refs_dir.mkdir(parents=True, exist_ok=True)
    dest = refs_dir / f"{cid}_ref_{Path(ref).stem}.jpg"
    ffmpeg = require_ffmpeg()
    # 只裁安全区、不缩放：ComfyUI 的 ImageScale 再按 544x960 居中裁
    subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
                    "-vf", pre_crop_vf(crop), "-q:v", "2", str(dest)], check=True)
    return dest


def beat_source(beat: dict, images_dir: Path, search_dirs: list[Path]) -> tuple[Path | None, dict | None]:
    """某格的画面来源：photo_crop 取门店实拍（附安全裁切框），其余取生成的设定图。"""
    mode = str(beat.get("first_frame_mode") or "").strip().lower()
    if mode == "photo_crop" and beat.get("ref_image"):
        return _resolve_ref_image(str(beat["ref_image"]), search_dirs), beat_crop(beat)
    return find_cell_image(images_dir, beat["cell"]), None


def cmd_sheet(a: argparse.Namespace) -> None:
    cards_path = Path(a.cards).resolve()
    cards = load_cards(cards_path)
    images_dir = Path(a.images_dir).resolve()
    grid = cards["grid"]
    cols, rows = grid_layout(grid)
    canvas = cards.get("canvas", {"width": 544, "height": 960})
    thumb_w = 324 if grid <= 9 else 270
    thumb_h = round(thumb_w * canvas["height"] / canvas["width"])
    search_dirs = ref_search_dirs(cards_path, cards_path.parent.parent)
    by_cell = {b["cell"]: b for b in cards["beats"]}

    sources: dict[int, tuple[Path, dict | None]] = {}
    missing: list[str] = []
    for cell in sorted(by_cell):
        src, crop = beat_source(by_cell[cell], images_dir, search_dirs)
        if src is None:
            missing.append(cell_filename(cell))
        else:
            sources[cell] = (src, crop)
    if missing:
        raise SystemExit(f"[sheet] 缺设定图 {missing}（目录 {images_dir}；photo_crop 格取门店实拍，无需生图）")

    ffmpeg = require_ffmpeg()
    out = Path(a.out).resolve() if a.out else images_dir.parent / f"storyboard_sheet_{grid}grid.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for cell in range(1, cards["grid"] + 1):
            tile = Path(tmp) / f"tile_{cell:02d}.png"
            if cell in sources:
                src, crop = sources[cell]
                vf = crop_vf(crop, canvas["width"], canvas["height"]) + f",scale={thumb_w}:{thumb_h}"
                cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
                       "-vf", vf, "-frames:v", "1", str(tile)]
            else:  # 网格空位补白
                cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                       "-i", f"color=c=white:s={thumb_w}x{thumb_h}", "-frames:v", "1", str(tile)]
            subprocess.run(cmd, check=True)
        subprocess.run([
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-framerate", "1", "-i", str(Path(tmp) / "tile_%02d.png"),
            "-filter_complex", f"tile={cols}x{rows}:margin=8:padding=8:color=white",
            "-frames:v", "1", str(out),
        ], check=True)
    print(f"[sheet] {cols}x{rows} 总览图 -> {out}")


def cmd_link(a: argparse.Namespace) -> None:
    cards_path = Path(a.cards).resolve()
    cards = load_cards(cards_path)
    images_dir = Path(a.images_dir).resolve()
    shots_path = Path(a.shots).resolve()
    if not shots_path.is_file():
        raise SystemExit(f"[link] shots.json 不存在: {shots_path}（可先运行 scaffold 生成骨架）")
    shots = json.loads(shots_path.read_text(encoding="utf-8-sig"))
    canvas = cards.get("canvas", {"width": 544, "height": 960})
    project = shots_path.parent.parent
    frames_dir = Path(a.frames_out).resolve() if a.frames_out else project / "02_素材" / "first_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = require_ffmpeg()
    search_dirs = ref_search_dirs(cards_path, project)

    shot_index = {s["id"]: s for s in shots["shots"]}
    selected = select_first_frame_beats(cards["beats"])
    for sid, b in selected.items():
        if sid not in shot_index:
            raise SystemExit(f"[link] shots.json 中找不到镜头 {sid}（cell {b['cell']}）")
        src, crop = beat_source(b, images_dir, search_dirs)
        if src is None:
            what = f"photo_crop 实拍底图 {b.get('ref_image')}" if str(b.get("first_frame_mode") or "").lower() == "photo_crop" \
                else f"设定图 {images_dir / (cell_filename(b['cell']) + '.png')}"
            raise SystemExit(f"[link] 缺{what}")
        frame_name = f"{sid}_firstframe.jpg"
        dest = frames_dir / frame_name
        subprocess.run([
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
            "-vf", crop_vf(crop, canvas["width"], canvas["height"]),
            "-q:v", "2", str(dest),
        ], check=True)
        shot_index[sid]["first_frame"] = frame_name
        note = "（已按安全裁切框避字）" if crop else ""
        print(f"[link] {sid} <- {src.name}{note}")
    shots_path.write_text(json.dumps(shots, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[link] {len(selected)} 张首帧 -> {frames_dir}")
    print(f"[link] 已回写 {shots_path} 的 first_frame；run-project 会自动上传首帧")


def cmd_scaffold(a: argparse.Namespace) -> None:
    cards = load_cards(Path(a.cards))
    scenes = _index(cards, "scenes")
    chars = _index(cards, "characters")
    shots_order: list[str] = []
    for b in cards["beats"]:
        if b["shot"] not in shots_order:
            shots_order.append(b["shot"])

    speedup_cfg = cards.get("speedup")
    if not isinstance(speedup_cfg, dict) or "factor" not in speedup_cfg:
        factor = 1.7
        speedup_cfg = {
            "factor": factor,
            "tool": "pipeline/local_speedup.py",
            "method": f"setpts=PTS/{factor} + atempo={factor} (pitch-preserving) + scale to 720x1280",
        }
    shots_data = {
        "_draft": True,
        "project": cards["project"],
        "version": "scaffold-from-story-cards",
        "narrative_template": cards.get("narrative_template", "storefront_progressive"),
        "note": "由 storyboard.py scaffold 从剧情卡生成的骨架：first_frame 经 link 回写；"
                "motion_prompt/audio_prompt 的时间与运镜为草稿，需人工细化后再 build_workflows。",
        "spec": dict(DEFAULT_H3_SPEC),
        "speedup": speedup_cfg,
        "style": cards["style"],
        "characters": {cid: c.get("lock", "") for cid, c in chars.items()},
        "dialogue_style": "Natural conversational Mandarin pace, crisp articulation, every Chinese syllable pronounced clearly, no slurring.",
        "shots": [],
    }
    for idx, shot_id in enumerate(shots_order, 1):
        beats = [b for b in cards["beats"] if b["shot"] == shot_id]
        first = beats[0]
        char_ids = []
        for b in beats:
            for cid in b["characters"]:
                if cid not in char_ids:
                    char_ids.append(cid)
        kf = " ".join([cards["style"], scenes[first["scene"]].get("lock", "")] +
                      [chars[cid].get("lock", "") for cid in char_ids])
        dialogues = [str(b.get("dialogue", "")).strip() for b in beats if b.get("dialogue")]
        clean_lines = [d.split("：", 1)[-1].split(":", 1)[-1].strip() for d in dialogues]
        shots_data["shots"].append({
            "id": shot_id,
            "title": scenes[first["scene"]].get("name", shot_id),
            "seconds": DEFAULT_H3_SPEC["seconds"],
            "frames": DEFAULT_H3_SPEC["frames"],
            "seed": a.seed_base + idx,
            "speaker": " + ".join(char_ids),
            "first_frame": f"{shot_id}_firstframe.jpg",
            "scene": scenes[first["scene"]].get("name", ""),
            "lines": clean_lines,
            "subtitle": [{"time": "TODO-按ASR实测", "text": t} for t in clean_lines],
            "kf_prompt": kf,
            "motion_prompt": "TODO 运镜草稿: " + " / ".join(b["action"] for b in beats),
            "audio_prompt": "TODO 台词草稿（需补精确时间与音色描述）: " + " ".join(dialogues),
        })
    out = Path(a.shots_out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(shots_data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[scaffold] {len(shots_order)} 个镜头骨架 -> {out}")


def main() -> None:
    ap = argparse.ArgumentParser(description="剧情卡 -> 9/16 幅设定图 -> H3 首帧 的前置编排")
    sub = ap.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("validate", help="校验剧情卡")
    v.add_argument("cards")

    t = sub.add_parser("tasks", help="生成设定图任务清单/工作流（默认本地 ComfyUI）")
    t.add_argument("cards")
    t.add_argument("--backend", choices=["comfy", "trae"], default="comfy")
    t.add_argument("--images-dir", required=True, help="设定图输出目录")
    t.add_argument("--out", default=None, help="清单 JSON 或工作流目录（默认放在 images-dir 同级）")
    t.add_argument("--image-size", default="portrait_16_9", help="Trae GenerateImage 尺寸预设")
    t.add_argument("--seed-base", type=int, default=None,
                   help="默认取剧情卡 seed_base（campaign 编译按集写入），缺省 20261400")

    s = sub.add_parser("sheet", help="拼 3x3 / 4x4 设定图总览")
    s.add_argument("cards")
    s.add_argument("--images-dir", required=True)
    s.add_argument("--out", default=None)

    l = sub.add_parser("link", help="设定图裁成 H3 首帧并回写 shots.json")
    l.add_argument("cards")
    l.add_argument("--images-dir", required=True)
    l.add_argument("--shots", required=True, help="目标 shots.json")
    l.add_argument("--frames-out", default=None)

    sc = sub.add_parser("scaffold", help="从剧情卡生成 shots.json 骨架")
    sc.add_argument("cards")
    sc.add_argument("--shots-out", required=True)
    sc.add_argument("--seed-base", type=int, default=20261400)

    a = ap.parse_args()
    {"validate": lambda: load_cards(Path(a.cards)) and print("[validate] 剧情卡校验通过"),
     "tasks": lambda: cmd_tasks(a),
     "sheet": lambda: cmd_sheet(a),
     "link": lambda: cmd_link(a),
     "scaffold": lambda: cmd_scaffold(a)}[a.cmd]()


if __name__ == "__main__":
    main()
