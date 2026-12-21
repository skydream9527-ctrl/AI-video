#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""编译产物的来源哈希与防手改（设计稿 §4.2 / A3）。

shots.json 顶部写 compiled_from：
  {"episode_sha", "cast_sha", "store_sha", "compiler", "rules", "content_sha"}
content_sha 是 shots.json 去掉 compiled_from、去掉各镜 first_frame（storyboard link 会回写）后的规范化哈希。

重编译前的检查：
  * 旧文件带 compiled_from 且内容哈希对得上 → 没人动过，直接覆盖；
  * 旧文件带 compiled_from 但哈希对不上 → 有人手改过 shots.json，拒绝；
  * 旧文件没有 compiled_from（老项目）→ 只比提示词与台词（忽略运行时回写的 seed / failed_seeds /
    revision 和末尾静默加强），一致才覆盖，不一致拒绝；
  * --force：先备份为 shots_<时间>.bak.json 再覆盖。
覆盖前把老文件里的运行字段（failed_seeds / revision / 静默加强）搬进 state.json，不丢坏 seed 记录。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import state as ledger
from rules import RULES_VERSION

COMPILER_VERSION = "campaign.py/v3-p0"
LINK_MANAGED_KEYS = ("first_frame",)
PROMPT_KEYS = ("kf_prompt", "motion_prompt", "audio_prompt", "lines")


def _canonical(data) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha_file(path: Path) -> str:
    return ledger.file_sha256(path) if Path(path).is_file() else ""


def content_sha(shots_data: dict) -> str:
    body = {k: v for k, v in shots_data.items() if k != "compiled_from"}
    body["shots"] = [{k: v for k, v in s.items() if k not in LINK_MANAGED_KEYS}
                     for s in shots_data.get("shots") or []]
    return ledger.text_sha(_canonical(body))


def stamp(shots_data: dict, episode_path: Path, cast_path: Path, store_path: Path) -> dict:
    """返回带 compiled_from 的新 shots_data。"""
    stamped = {k: v for k, v in shots_data.items() if k != "compiled_from"}
    stamped["compiled_from"] = {
        "episode_sha": _sha_file(episode_path),
        "cast_sha": _sha_file(cast_path),
        "store_sha": _sha_file(store_path),
        "compiler": COMPILER_VERSION,
        "rules": RULES_VERSION,
        "content_sha": content_sha(stamped),
    }
    return stamped


def _strip_boost(text: str, boost_marker: str) -> str:
    text = str(text or "")
    return text[: -len(boost_marker)].rstrip() if boost_marker and text.endswith(boost_marker) else text


def hand_edits(prev: dict, new: dict, boost_marker: str) -> list[str]:
    """旧 shots.json 相对「按当前创意源重编译」多出的人工改动；空列表表示可以安全覆盖。"""
    meta = prev.get("compiled_from")
    if isinstance(meta, dict) and meta.get("content_sha"):
        if meta["content_sha"] == content_sha(prev):
            return []
        return ["shots.json 在编译后被改过（content_sha 对不上）"]
    new_map = {s.get("id"): s for s in new.get("shots") or []}
    edits = []
    for shot in prev.get("shots") or []:
        sid = shot.get("id")
        target = new_map.get(sid)
        if target is None:
            edits.append(f"{sid}: 新编译结果里没有这个镜头")
            continue
        for key in PROMPT_KEYS:
            old = shot.get(key)
            if key == "audio_prompt":
                old = _strip_boost(old, boost_marker)
            if old != target.get(key):
                edits.append(f"{sid}.{key}")
    return edits


def migrate_runtime(prev: dict, state_path: Path, episode_id: str, boost_marker: str) -> list[str]:
    """把旧 shots.json 的运行字段搬进 state.json；返回迁移了的镜头 id。"""
    book = ledger.load(state_path, episode_id)
    book, moved = ledger.migrate_from_shots(book, prev, boost_marker=boost_marker)
    if moved:
        ledger.save(state_path, book)
    return moved


def backup(path: Path) -> Path:
    stamp_ = datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = path.with_name(f"{path.stem}_{stamp_}.bak.json")
    dst.write_bytes(path.read_bytes())
    return dst


def read_previous(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise SystemExit(f"[compile] 旧 {path} 无法解析（{e}）；确认后用 --force 覆盖（会先备份）") from e
