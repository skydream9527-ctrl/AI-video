#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""shots.json 校验：在提交 ComfyUI 之前拦截会让 H3 白跑或让成片漂移的配置错误。

用法：
  python pipeline/check_shots.py <项目>/05_ComfyUI工作流/shots.json [--i2v]
build_workflows.py 与 bridge.py run-project 生成工作流前会自动调用同一套校验。

check() 返回 (errors, warnings)：errors 非空时不应继续出片；warnings 只提示。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# 语速铁律：生成阶段不得写加速表述，快节奏只靠 local_speedup.py
SPEED_WORDS = ("faster", "fast pace", "brisk pace", "quick pace", "speed up",
               "语速加快", "加快语速", "语速快", "说得快", "快一点说", "快速说")
LINE_SOFT_LIMIT = 12  # 1.7x 下每句台词建议不超过的汉字数
LINE_HARD_LIMIT = 14
# 门头递进铁律：第一镜必须交代门头/环境，不许开场直接切店内深处
OPENING_WORDS = ("storefront", "entrance", "exterior", "facade", "signboard", "doorway",
                 "门头", "门牌", "招牌", "门口", "店外", "门面", "环境")


def speech_chars(text: str) -> int:
    """台词有效字数：只数汉字、字母、数字，不计标点与空白。"""
    return len(re.sub(r"[^\w]", "", text))


def _has_speed_word(text: str) -> str | None:
    low = str(text or "").lower()
    for word in SPEED_WORDS:
        if word in low:
            return word
    return None


def check(data: dict, i2v: bool = False, need_speedup: bool = True) -> tuple[list[str], list[str]]:
    """need_speedup=False 时用于只生成工作流、不做变速的场合（如老项目）。"""
    errors: list[str] = []
    warnings: list[str] = []

    spec = data.get("spec") or {}
    frames = spec.get("frames")
    if not isinstance(frames, int) or frames % 17 != 5:
        errors.append(f"spec.frames 必须落在 17k+5 网格，当前 {frames!r}")
    for key in ("width", "height", "fps", "steps"):
        val = spec.get(key)
        if not isinstance(val, int) or val <= 0:
            errors.append(f"spec.{key} 必须是正整数，当前 {val!r}")

    speedup = data.get("speedup") or {}
    factor = speedup.get("factor")
    if need_speedup and (not isinstance(factor, (int, float)) or isinstance(factor, bool)
                         or not 1.0 <= factor <= 2.0):
        errors.append(f"speedup.factor 必须落在 [1.0, 2.0]，当前 {factor!r}")
    method = speedup.get("method")
    if (isinstance(method, str) and isinstance(factor, (int, float))
            and abs(factor - 1.0) > 1e-6 and f"/{factor}" not in method):
        warnings.append(f"speedup.method 写的是「{method}」，与 speedup.factor={factor} 不一致")

    # 叙事模板：默认兼容旧项目 storefront_progressive；设为 hook_first / ip_series / ambient_showcase 时放开门头开场约束
    template = str(data.get("narrative_template") or "").strip()
    require_storefront = data.get("require_storefront_opening")
    if require_storefront is None:
        require_storefront = template in ("", "storefront_progressive")

    # 事实边界：可选顶层 fact_guardrails.forbidden_claims（禁止出现在台词/尾卡中的未证实承诺词）
    guardrails = data.get("fact_guardrails") or {}
    forbidden_claims = [
        str(x).strip() for x in (guardrails.get("forbidden_claims") or []) if str(x).strip()
    ]
    tail_sub = str(data.get("tail_subtitle") or "")
    for claim in forbidden_claims:
        if claim in tail_sub:
            errors.append(f"tail_subtitle 触发事实边界禁词「{claim}」")

    style = str(data.get("style") or "").strip()
    if not style:
        errors.append("缺少 style（风格基线），各段画面风格会不一致")
    characters = data.get("characters") or {}
    for cid, desc in characters.items():
        if not isinstance(desc, str) or not desc.strip():
            errors.append(f"characters.{cid} 必须是非空字符串")

    word = _has_speed_word(data.get("dialogue_style"))
    if word:
        warnings.append(f"dialogue_style 含「{word}」，生成阶段应保持正常语速（禁止二次提速）")

    shots = data.get("shots")
    if not isinstance(shots, list) or not shots:
        return errors + ["shots 必须是非空数组"], warnings

    seen: set[str] = set()
    for pos, shot in enumerate(shots):
        sid = str(shot.get("id") or "<无 id>")
        if sid in seen:
            errors.append(f"镜头 id 重复: {sid}")
        seen.add(sid)
        if not isinstance(shot.get("seed"), int) or isinstance(shot.get("seed"), bool):
            errors.append(f"{sid}: seed 必须是整数")
        for key in ("kf_prompt", "motion_prompt", "audio_prompt"):
            if not str(shot.get(key) or "").strip():
                errors.append(f"{sid}: {key} 不能为空")

        kf = str(shot.get("kf_prompt") or "").strip()
        if style and kf and not kf.startswith(style):
            errors.append(f"{sid}: kf_prompt 未以 style 原文开头（画面风格会漂移）")
        present = 0
        for cid, desc in characters.items():
            desc = str(desc or "").strip()
            if not desc:
                continue
            if desc in kf:
                present += 1
            elif len(desc) > 12 and desc[:12] in kf:
                errors.append(f"{sid}: kf_prompt 里的 characters.{cid} 与原文不一致（请逐字复制）")
        if characters and kf and present == 0:
            errors.append(f"{sid}: kf_prompt 没有包含任何 characters 描述（人物会变样）")

        if i2v and not str(shot.get("first_frame") or "").strip():
            errors.append(f"{sid}: 缺少 first_frame，无法生成 I2V 工作流")

        for line in shot.get("lines") or []:
            line_str = str(line)
            n = speech_chars(line_str)
            if n > LINE_SOFT_LIMIT:
                level = "超出上限" if n > LINE_HARD_LIMIT else "偏长"
                warnings.append(f"{sid}: 台词「{line}」{n} 字{level}（建议 ≤{LINE_SOFT_LIMIT}，上限 {LINE_HARD_LIMIT}）")
            for claim in forbidden_claims:
                if claim in line_str:
                    errors.append(f"{sid}: 台词「{line}」触发事实边界禁词「{claim}」")

        word = _has_speed_word(shot.get("audio_prompt"))
        if word:
            warnings.append(f"{sid}: audio_prompt 含「{word}」，生成阶段应保持正常语速（禁止二次提速）")
        audio_str = str(shot.get("audio_prompt") or "")
        for claim in forbidden_claims:
            if claim in audio_str:
                errors.append(f"{sid}: audio_prompt 触发事实边界禁词「{claim}」")

        if pos == 0 and require_storefront:
            opening_text = (str(shot.get("motion_prompt") or "") + " " +
                            str(shot.get("kf_prompt") or "")).lower()
            if not any(w in opening_text for w in OPENING_WORDS):
                warnings.append(f"{sid}: 第一镜未见门头/环境关键词（门头递进模板：门头·门牌 → 店的环境 → 再进入情节），请人工确认开场")

        if not shot.get("lines"):
            warnings.append(f"{sid}: 缺少 lines 字段，run-project 将无法自动台词质检（老项目可从 subtitle[].text 迁移）")
    return errors, warnings


def report(errors: list[str], warnings: list[str], label: str = "[check]") -> None:
    for w in warnings:
        print(f"{label} 提示: {w}")
    for e in errors:
        print(f"{label} 错误: {e}")
    if not errors:
        print(f"{label} shots.json 校验通过（{len(warnings)} 条提示）")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="shots.json 校验")
    ap.add_argument("shots", help="shots.json 路径")
    ap.add_argument("--i2v", action="store_true", help="按图生视频校验（每段必须有 first_frame）")
    a = ap.parse_args()
    path = Path(a.shots).resolve()
    if not path.is_file():
        raise SystemExit(f"[check] shots.json 不存在: {path}")
    errors, warnings = check(json.loads(path.read_text(encoding="utf-8-sig")), a.i2v)
    report(errors, warnings)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
