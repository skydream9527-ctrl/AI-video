#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""门店目录定位（设计稿 §4.7）：批量的集、独立单条、复用门店的单条（如回归样片 T01）走同一个入口。

按顺序取第一个：
  1. 从给定路径向上找到含 store_profile.json 的目录（批量：stores/<店>/campaigns/.../ep_XX；
     独立单条：项目目录自带 store_profile.json / cast_bible.json，向上找时最先命中）；
  2. 向上找到的第一个 project.json 里的 store_ref（相对 project.json 所在目录，或绝对路径）。

门店的 raw_photos / shared_assets 也经这里找，单条项目不在门店目录下时同样能取到实拍图、BGM、尾卡。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

PROJECT_FILE = "project.json"
PROJECT_SCHEMA = "ai-video-project/v1"
PROFILE_NAME = "store_profile.json"


def _start_dir(path: Path) -> Path:
    p = Path(path).resolve()
    return p if p.is_dir() else p.parent


def _store_ref_dir(project_file: Path) -> Path | None:
    try:
        data = json.loads(project_file.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise SystemExit(f"[store] {project_file} 无法解析（{e}）") from e
    ref = str(data.get("store_ref") or "").strip() if isinstance(data, dict) else ""
    if not ref:
        return None
    store = (project_file.parent / ref).resolve()
    if not (store / PROFILE_NAME).is_file():
        raise SystemExit(f"[store] {project_file} 的 store_ref 指向 {store}，那里没有 {PROFILE_NAME}")
    return store


def find_store_dir(path: Path) -> Path | None:
    """返回门店目录；三种来源都找不到时返回 None。"""
    start = _start_dir(path)
    for cand in (start, *start.parents):
        if (cand / PROFILE_NAME).is_file():
            return cand
    for cand in (start, *start.parents):
        if (cand / PROJECT_FILE).is_file():
            return _store_ref_dir(cand / PROJECT_FILE)
    return None


def require_store_dir(path: Path) -> Path:
    store = find_store_dir(path)
    if store is None:
        raise SystemExit(
            f"[store] 从 {path} 找不到门店：向上没有 {PROFILE_NAME}，也没有带 store_ref 的 {PROJECT_FILE}。"
            "批量请先 store_intake.py init 建档；单条请 flow.py init <项目> --store <门店目录>"
        )
    return store


def store_subdir(path: Path, name: str) -> Path | None:
    """门店下的 raw_photos / shared_assets 等子目录；没有门店或子目录不存在返回 None。"""
    store = find_store_dir(path)
    sub = store / name if store else None
    return sub if sub and sub.is_dir() else None


def write_project_file(project: Path, store: Path, title: str) -> Path:
    """单条项目绑定门店：写 project.json（store_ref 用相对路径，Mac / Windows 通用）。"""
    store = Path(store).resolve()
    if not (store / PROFILE_NAME).is_file():
        raise SystemExit(f"[store] {store} 不是门店目录（缺 {PROFILE_NAME}）；先用 store_intake.py init 建档")
    project = Path(project).resolve()
    try:
        ref = Path(os.path.relpath(store, project)).as_posix()
    except ValueError:  # Windows 跨盘符无法求相对路径
        ref = store.as_posix()
    out = project / PROJECT_FILE
    out.write_text(json.dumps({"schema": PROJECT_SCHEMA, "title": title, "store_ref": ref},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    return out
