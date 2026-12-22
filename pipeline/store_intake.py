#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""门店资产入库与视觉建档工具（Stage 0）。

把「店名 + 原始卖点 + 门店照片/视频」沉淀为门店级长期数据源，供后续 10~20 条宣传视频战役复用：
  stores/<门店目录>/
  ├─ store_profile.json   # 店名、行业、视觉基线、卖点拆表、事实边界、照片视觉索引、共享资产
  ├─ cast_bible.json      # 本店/本系列常驻角色库（跨集复用，锁定外形与音色）
  ├─ raw_photos/          # 原始门店实拍照片/视频（只读归档，不覆盖原件）
  ├─ shared_assets/       # 共享门头片头静帧、门头尾卡、共享 BGM
  └─ campaigns/           # 各期批量宣传战役（如 202612_开业20条）

用法：
  python pipeline/store_intake.py init <store_dir> --name <店名> [--industry 行业]
      [--feature 商品特点...] [--reason 决策卖点...] [--photo 照片或目录...]
  python pipeline/store_intake.py ingest <store_dir> <文件或目录...> [--shared]
  python pipeline/store_intake.py validate <store_profile.json>
  python pipeline/store_intake.py summary <store_profile.json>
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from ffmpeg_path import find_ffmpeg
from safe_crop import parse_safe_crop
from state import file_sha256

STORE_SCHEMA = "ai-video-store-profile/v1"
CAST_SCHEMA = "ai-video-cast-bible/v1"

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac"}
MEDIA_EXTS = IMAGE_EXTS | VIDEO_EXTS | AUDIO_EXTS

USABLE_ROLES = {
    "opening_card",      # 片头真实门头静帧（允许含店名招牌字）
    "tail_card",         # 片尾门头尾卡（允许含店名招牌字）
    "i2v_first_frame",   # 无字空景实拍，可直接裁成 H3 I2V 首帧
    "i2i_background",    # 实拍场景底图，用于本地 ComfyUI 图生图融合角色
    "broll_reference",   # 仅作视觉风格/环境参考或剪映实拍混剪
    "exclude",           # 杂乱/水印/大面积价目表等，不用于生成
}
# 会被送进生成模型的用途：画面里的字/亮屏会被模型重绘成乱码或假 UI，须给 safe_crop 避开
GENERATION_ROLES = {"i2v_first_frame", "i2i_background"}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _load_json(path: Path) -> dict:
    if not path.is_file():
        raise SystemExit(f"[store] 文件不存在: {path}")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _collect_media(paths: list[str]) -> list[Path]:
    found: list[Path] = []
    for raw in paths:
        p = Path(raw).expanduser().resolve()
        if p.is_dir():
            for child in sorted(p.iterdir()):
                if child.is_file() and child.suffix.lower() in MEDIA_EXTS:
                    found.append(child)
        elif p.is_file():
            found.append(p)
        else:
            raise SystemExit(f"[store] 素材不存在: {p}")
    return found


def _media_kind(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    return "file"


def init_store(
    store_dir: Path,
    name: str,
    industry: str = "",
    features: list[str] | None = None,
    reasons: list[str] | None = None,
    photos: list[str] | None = None,
) -> dict:
    store_dir = store_dir.resolve()
    for sub in ("raw_photos", "shared_assets", "campaigns"):
        (store_dir / sub).mkdir(parents=True, exist_ok=True)

    profile_path = store_dir / "store_profile.json"
    if profile_path.is_file():
        profile = _load_json(profile_path)
    else:
        selling_points: list[dict] = []
        sp_idx = 1
        for feat in features or []:
            text = str(feat).strip()
            if text:
                selling_points.append({
                    "id": f"sp_{sp_idx:02d}",
                    "type": "product_feature",
                    "label": text,
                    "detail": "",
                    "evidence_photos": [], "status": "pending", "source": "user", "source_note": "",
                })
                sp_idx += 1
        for reason in reasons or []:
            text = str(reason).strip()
            if text:
                selling_points.append({
                    "id": f"sp_{sp_idx:02d}",
                    "type": "decision_reason",
                    "label": text,
                    "detail": "",
                    "evidence_photos": [], "status": "pending", "source": "user", "source_note": "",
                })
                sp_idx += 1

        profile = {
            "schema": STORE_SCHEMA,
            "store_name": name,
            "industry": industry,
            "created_at": _now(),
            "updated_at": _now(),
            "style_lock": "",
            "style_notes_zh": "",
            "selling_points": selling_points,
            "fact_guardrails": {
                "confirmed_facts": [],
                "forbidden_claims": [],
                "note": "仅可使用门店实拍、用户提供信息及已确认卖点；严禁编造地址、电话、营业时间或未核实价格优惠。",
            },
            "shared_assets": {
                "opening_card": "",
                "tail_card": "",
                "bgm_files": [],
            },
            "photos": [],
        }
        _save_json(profile_path, profile)

    cast_path = store_dir / "cast_bible.json"
    if not cast_path.is_file():
        _save_json(cast_path, {
            "schema": CAST_SCHEMA,
            "store_name": name,
            "updated_at": _now(),
            "note": "本店/本系列常驻角色库。英文 lock 与 wardrobe 在同系列视频中逐字复用，避免跨镜换脸或服装漂移。",
            "characters": [],
            "groups": [],
        })

    imported = []
    if photos:
        res = ingest_store_media(store_dir, photos, shared=False)
        imported = res["imported"]

    return {
        "store_dir": str(store_dir),
        "profile": str(profile_path),
        "cast_bible": str(cast_path),
        "imported": imported,
    }


def image_info(src: Path) -> dict:
    """Decode a small luminance plane. Low contrast is a review hint, not a rejection."""
    ff = find_ffmpeg()
    if not ff:
        return {"decode": "unchecked"}
    try:
        proc = subprocess.run([ff, "-hide_banner", "-nostdin", "-i", str(src), "-frames:v", "1",
                               "-vf", "scale=128:128,format=gray", "-f", "rawvideo", "-"],
                              capture_output=True, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return {"decode": "unchecked"}
    dims = re.search(rb"Video: [^\n]*?\b(\d+)x(\d+)\b", proc.stderr)
    pix = proc.stdout
    if proc.returncode or not dims or len(pix) != 128 * 128:
        return {"decode": "invalid"}
    w, h = map(int, dims.groups())
    edge = sum(abs(pix[i-1] + pix[i+1] + pix[i-128] + pix[i+128] - 4*pix[i])
               for i in range(129, len(pix)-129) if i % 128 not in (0, 127)) / (126*126)
    return {"decode": "ok", "width": w, "height": h, "ratio": round(w/h, 3),
            "orientation": "portrait" if h>w else "landscape" if w>h else "square",
            "edge_strength": round(edge, 2), "review_blur": edge < 4}


def contact_sheet(store: Path, photos: list[dict]) -> None:
    lines = ["# 素材总览", "", "| 编号 | 图片 | 尺寸 | 检查 |", "|---|---|---|---|"]
    for p in photos:
        info = p.get("image_info", {})
        link = quote(p["file"])
        flag = "复核清晰度" if info.get("review_blur") else info.get("decode", "待检查")
        lines.append(f"| {p['id']} | ![](raw_photos/{link}) | {info.get('width','?')}×{info.get('height','?')} | {flag} |")
    (store / "素材总览.md").write_text("\n".join(lines)+"\n", encoding="utf-8")


def ingest_store_media(store_dir: Path, sources: list[str], shared: bool = False) -> dict:
    store_dir = store_dir.resolve()
    profile_path = store_dir / "store_profile.json"
    profile = _load_json(profile_path)
    original = json.dumps(profile, sort_keys=True)
    media_files = _collect_media(sources)

    target_dir = store_dir / ("shared_assets" if shared else "raw_photos")
    target_dir.mkdir(parents=True, exist_ok=True)
    photos = profile.setdefault("photos", [])
    shared_cfg = profile.setdefault("shared_assets", {"opening_card": "", "tail_card": "", "bgm_files": []})

    existing = set()
    for p in photos:
        raw = store_dir / "raw_photos" / p["file"]
        if raw.is_file():
            if not p.get("sha256"):
                p["sha256"] = file_sha256(raw)
            existing.add(p["sha256"])
    next_num = 1 + max((int(p["id"][6:]) for p in photos if re.fullmatch(r"photo_\d+", p["id"])), default=0)
    imported: list[dict] = []

    for src in media_files:
        kind = _media_kind(src)
        if shared:
            dest = target_dir / src.name
            if dest.exists() and file_sha256(dest) != file_sha256(src):
                raise SystemExit(f"共享素材同名但内容不同，请先另命名: {dest}")
            if not dest.exists():
                shutil.copy2(src, dest)
            if kind == "audio":
                bgms = shared_cfg.setdefault("bgm_files", [])
                if dest.name not in bgms:
                    bgms.append(dest.name)
            rec = {"file": dest.name, "kind": kind, "shared": True, "size": dest.stat().st_size}
            imported.append(rec)
            continue

        digest = file_sha256(src)
        if digest in existing:
            continue
        pid = f"photo_{next_num:02d}"
        dest_name = f"{pid}_{src.name}"
        dest = target_dir / dest_name
        if dest.exists():
            raise SystemExit(f"已有未登记素材 {dest}")
        shutil.copy2(src, dest)
        rec = {
            "id": pid,
            "file": dest_name,
            "original_name": src.name, "sha256": digest,
            "image_info": image_info(src) if kind == "image" else {},
            "kind": kind,
            "size": dest.stat().st_size,
            "area": "",
            "has_text": None, "has_screen": None, "scene_type": "",
            "visible_objects": [], "visual_anchors": [], "camera_options": [],
            "selling_point_ids": [], "generation_risk": "",
            "usable_as": [],
            "safe_crop": None,
            "safe_crop_note": "",
            "visual_notes": "",
            "imported_at": _now(),
        }
        photos.append(rec)
        existing.add(digest)
        imported.append(rec)
        next_num += 1

    if json.dumps(profile, sort_keys=True) != original:
        profile["updated_at"] = _now()
        _save_json(profile_path, profile)
    contact_sheet(store_dir, photos)
    return {"profile": str(profile_path), "imported": imported}


def validate_store(profile: dict, store_dir: Path | None = None) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    if not str(profile.get("store_name") or "").strip():
        errors.append("store_name 不能为空")

    if not str(profile.get("style_lock") or "").strip():
        warnings.append("style_lock 为空：看图建档后应提炼统一的英文视觉风格基线（色温、材质、光线、no signage/no text）")

    sps = profile.get("selling_points")
    if not isinstance(sps, list) or not sps:
        errors.append("selling_points 至少需要 1 条卖点")
    else:
        seen_sp: set[str] = set()
        for sp in sps:
            sid = str(sp.get("id") or "").strip()
            if not sid:
                errors.append("selling_points 中存在缺少 id 的条目")
            elif sid in seen_sp:
                errors.append(f"selling_points id 重复: {sid}")
            seen_sp.add(sid)
            if sp.get("type") not in ("product_feature", "decision_reason"):
                warnings.append(f"卖点 {sid} 的 type 应为 product_feature 或 decision_reason，当前 {sp.get('type')!r}")
            if not str(sp.get("label") or "").strip():
                errors.append(f"卖点 {sid} 的 label 不能为空")

    photos = profile.get("photos")
    if not isinstance(photos, list) or not photos:
        warnings.append("photos 为空：尚未导入门店实拍照片/视频")
    else:
        seen_p: set[str] = set()
        untagged = 0
        for p in photos:
            pid = str(p.get("id") or "").strip()
            if not pid:
                errors.append("photos 中存在缺少 id 的条目")
            elif pid in seen_p:
                errors.append(f"photos id 重复: {pid}")
            seen_p.add(pid)

            fname = str(p.get("file") or "").strip()
            if store_dir is not None and fname:
                if not (store_dir / "raw_photos" / fname).is_file():
                    errors.append(f"照片 {pid} 对应的文件缺失: raw_photos/{fname}")

            if not str(p.get("area") or "").strip() or p.get("has_text") is None:
                untagged += 1

            roles = p.get("usable_as") or []
            unknown_roles = [r for r in roles if r not in USABLE_ROLES]
            if unknown_roles:
                errors.append(f"照片 {pid} 包含未知 usable_as 角色: {unknown_roles}")
            crop, crop_err = parse_safe_crop(p.get("safe_crop"))
            if crop_err:
                errors.append(f"照片 {pid} 的 safe_crop 格式错误：{crop_err}")
            gen_roles = sorted(GENERATION_ROLES.intersection(roles))
            if (p.get("has_text") or p.get("has_screen")) and gen_roles and crop is None and not crop_err:
                warnings.append(
                    f"照片 {pid} 含文字/亮屏（has_text=true）却标为 {gen_roles}：须填 safe_crop "
                    "{x,y,w,h}（0~1 比例框，框内无字无亮屏），否则 compile 会拒绝用它生成；"
                    "或改为仅作 opening_card/tail_card"
                )
        if untagged:
            warnings.append(f"有 {untagged}/{len(photos)} 张门店照片尚未完成视觉打标（area / has_text）")

    return errors, warnings


def render_summary(profile: dict) -> str:
    photos = profile.get("photos") or []
    sps = profile.get("selling_points") or []
    features = [s for s in sps if s.get("type") == "product_feature"]
    reasons = [s for s in sps if s.get("type") == "decision_reason"]
    guard = profile.get("fact_guardrails") or {}
    lines = [
        f"# 门店建档总览：{profile.get('store_name', '')}",
        "",
        f"- 行业：{profile.get('industry') or '待补'}",
        f"- 视觉风格基线（style_lock）：{profile.get('style_lock') or '⚠️ 待看图提炼'}",
        f"- 照片/素材总数：{len(photos)}（已打标 {sum(1 for p in photos if p.get('area') and p.get('has_text') is not None)} 张）",
        f"- 卖点总数：{len(sps)}（商品/服务特点 {len(features)} 条，决策理由 {len(reasons)} 条）",
        "",
        "## 1. 卖点拆表",
        "| ID | 类型 | 卖点 | 说明 | 画面证据照片 |",
        "|---|---|---|---|---|",
    ]
    for s in sps:
        t_label = "商品/服务特点" if s.get("type") == "product_feature" else "决策理由/转化"
        ev = ", ".join(s.get("evidence_photos") or []) or "—"
        lines.append(f"| {s.get('id')} | {t_label} | {s.get('label')} | {s.get('detail') or '—'} | {ev} |")

    lines.extend([
        "",
        "## 2. 照片视觉索引",
        "| ID | 文件 | 区域 | 含文字/亮屏 | 可用用途 | 安全裁切框 | 视觉备注 |",
        "|---|---|---|---|---|---|---|",
    ])
    for p in photos:
        has_t = "待检" if p.get("has_text") is None else ("是" if p["has_text"] else "否")
        roles = ", ".join(p.get("usable_as") or []) or "待定"
        crop, _ = parse_safe_crop(p.get("safe_crop"))
        crop_t = "—" if crop is None else "x{x:.2f} y{y:.2f} w{w:.2f} h{h:.2f}".format(**crop)
        lines.append(
            f"| {p.get('id')} | `{p.get('file')}` | {p.get('area') or '待标'} | {has_t} | {roles} | {crop_t} | {p.get('visual_notes') or '—'} |"
        )

    lines.extend([
        "",
        "## 3. 事实边界（严禁越界编造）",
        f"- 已确认事实：{('；'.join(guard.get('confirmed_facts') or [])) or '待补'}",
        f"- 禁止出现/编造：{('；'.join(guard.get('forbidden_claims') or [])) or '未设显式禁词（仍遵循不编造地址/电话/营业时间/未确认价格）'}",
    ])
    return "\n".join(lines) + "\n"


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="门店资产入库与视觉建档（Stage 0）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="初始化门店档案目录与初始照片导入")
    p_init.add_argument("store_dir", help="门店根目录，例如 stores/顺风顺水")
    p_init.add_argument("--name", required=True, help="门店名称")
    p_init.add_argument("--industry", default="", help="行业品类，如 洗浴SPA / 餐饮 / 咖啡")
    p_init.add_argument("--feature", action="append", default=[], help="商品/服务特点（可多次传入）")
    p_init.add_argument("--reason", action="append", default=[], help="店铺决策卖点（可多次传入）")
    p_init.add_argument("--photo", action="append", default=[], help="门店照片文件或文件夹（可多次传入）")

    p_ing = sub.add_parser("ingest", help="向已有门店补充导入照片/视频或共享素材")
    p_ing.add_argument("store_dir", help="门店根目录")
    p_ing.add_argument("files", nargs="+", help="照片/视频/音频文件或文件夹")
    p_ing.add_argument("--shared", action="store_true", help="放入 shared_assets/（如 BGM、门头尾卡）")

    p_val = sub.add_parser("validate", help="校验 store_profile.json")
    p_val.add_argument("profile", help="store_profile.json 路径")

    p_sum = sub.add_parser("summary", help="输出人类可读的门店建档总览（Gate 1 审阅用）")
    p_sum.add_argument("profile", help="store_profile.json 路径")
    p_sum.add_argument("--out", default=None, help="可选，写入 Markdown 文件路径")

    a = ap.parse_args()
    if a.cmd == "init":
        res = init_store(Path(a.store_dir), a.name, a.industry, a.feature, a.reason, a.photo)
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif a.cmd == "ingest":
        res = ingest_store_media(Path(a.store_dir), a.files, shared=a.shared)
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif a.cmd == "validate":
        pp = Path(a.profile).resolve()
        errors, warnings = validate_store(_load_json(pp), pp.parent)
        for w in warnings:
            print(f"[store] 提示: {w}")
        for e in errors:
            print(f"[store] 错误: {e}")
        if not errors:
            print(f"[store] 门店档案校验通过（{len(warnings)} 条提示）")
        sys.exit(1 if errors else 0)
    elif a.cmd == "summary":
        pp = Path(a.profile).resolve()
        md = render_summary(_load_json(pp))
        if a.out:
            Path(a.out).write_text(md, encoding="utf-8")
            print(f"[store] 建档总览 -> {a.out}")
        else:
            print(md)


if __name__ == "__main__":
    main()
