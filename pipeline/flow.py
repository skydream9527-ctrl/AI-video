#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""单条宣传视频的阶段框架与项目导航。

这个模块不替代 shots.json / bridge.py / edit_plan.py，只负责把一条视频的生产过程
显式拆成可检查的阶段，并为新项目创建统一目录、素材清单和状态看板。

故事项目按 story_flow.STAGES 的四步展示。存量项目保留以下阶段：
  intake      图片 / 照片 / 实拍视频 / 音频素材输入
  plot        情节设计
  character   角色设计
  dialogue    对话设计
  scene       实拍素材与角色 / 场景融合
  storyboard  分镜设计
  generate    分镜生成视频片段、ASR 质检与变速
  edit        剪辑计划、剪映合成与导出
  deliver     成片交付与质检报告

为兼容既有项目，物理目录仍沿用 01–07 编号；video_flow.json 只记录阶段映射，
不复制 shots.json 中的执行数据。

用法：
  python pipeline/flow.py init <项目目录> [--title 项目名] [--store <门店目录>]
      --store：单条项目复用已建档门店（写 project.json 的 store_ref + episode.json 骨架，
               之后走 campaign.py compile <项目>/episode.json，与批量的集同一套编译/出片/剪辑）
  python pipeline/flow.py ingest <项目目录> <素材文件...>
  python pipeline/flow.py status <项目目录> [--json]
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

import qa_shot
import photo_motion
from shot_spec import fast_stem
import state as ledger
import visual_review
from campaign_common import episode_skeleton
from store_locator import write_project_file

SCHEMA = "ai-video-flow/v2"

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac"}
MEDIA_EXTS = IMAGE_EXTS | VIDEO_EXTS | AUDIO_EXTS

DIRS = [
    "01_需求与脚本",
    "02_素材/raw",
    "02_素材/first_frames",
    "02_剧情卡/设定图",
    "03_分镜/qa",
    "04_切片视频/fast",
    "05_ComfyUI工作流/runs",
    "06_剪映工程",
    "07_交付",
]

STAGES = [
    {
        "id": "intake",
        "name": "素材输入",
        "question": "原始图片、照片、实拍视频、参考音频是否已归档并登记？",
        "outputs": ["01_需求与脚本/需求brief.md", "02_素材/raw/", "02_素材/素材清单.json"],
        "command": "python pipeline/flow.py ingest <项目目录> <图片或视频文件...>",
    },
    {
        "id": "plot",
        "name": "情节设计",
        "question": "这条片的目标受众、核心卖点、情节转折和结尾行动指令是否确定？",
        "outputs": ["01_需求与脚本/需求brief.md", "01_需求与脚本/情节设计.md", "01_需求与脚本/口播脚本.md"],
        "command": "先写 brief 与情节设计，再压缩成可拍摄/可生成的短台词。",
    },
    {
        "id": "character",
        "name": "角色设计",
        "question": "角色身份、外形锚点、服装、音色和跨镜头一致性约束是否确定？",
        "outputs": ["02_剧情卡/角色设计.md", "02_剧情卡/story_cards.json", "05_ComfyUI工作流/shots.json#characters"],
        "command": "python pipeline/storyboard.py validate <02_剧情卡/story_cards.json>",
    },
    {
        "id": "dialogue",
        "name": "对话设计",
        "question": "每句台词是否短、清楚、符合人物，并明确说话人、时间和情绪？",
        "outputs": ["01_需求与脚本/对话设计.md", "01_需求与脚本/口播脚本.md", "05_ComfyUI工作流/shots.json#shots[].lines"],
        "command": "台词最终落入 shots.json；H3 原生出声，不使用后期 TTS 替换主对白。",
    },
    {
        "id": "scene",
        "name": "场景融合",
        "question": "实拍门店、生成角色、服装、光线和首帧构图是否融合，且门头递进顺序正确？",
        "outputs": ["02_剧情卡/场景融合.md", "02_素材/", "02_素材/first_frames/", "02_剧情卡/设定图/"],
        "command": "python pipeline/storyboard.py link <剧情卡> --images-dir <设定图> --shots <shots.json>",
    },
    {
        "id": "storyboard",
        "name": "分镜设计",
        "question": "每个镜头的景别、动作、运镜、台词、时长、首帧和提示词是否可执行？",
        "outputs": ["03_分镜/分镜表.md", "02_剧情卡/story_cards.json", "05_ComfyUI工作流/shots.json"],
        "command": "python pipeline/check_shots.py <shots.json> --i2v",
    },
    {
        "id": "generate",
        "name": "分镜生成视频",
        "question": "每个分镜是否已生成源片段、通过 ASR/抽帧质检，并完成统一变速？",
        "outputs": ["04_切片视频/shot_*.mp4", "03_分镜/qa/*.asr.json", "04_切片视频/fast/fast_*.mp4"],
        "command": "python pipeline/bridge.py run-project <shots.json> --i2v --asr-device cpu",
    },
    {
        "id": "edit",
        "name": "剪辑合成",
        "question": "片段顺序、字幕、BGM、转场、尾卡和节奏是否已在剪映中合成并导出？",
        "outputs": ["06_剪映工程/edit_plan.json", "06_剪映工程/剪辑需求.md", "06_剪映工程/jianying_request.json"],
        "command": "python pipeline/edit_plan.py <shots.json>",
    },
    {
        "id": "deliver",
        "name": "完整交付",
        "question": "最终竖版成片、质检报告、封面/尾卡和归档记录是否进入 07_交付？",
        "outputs": ["07_交付/*.mp4", "07_交付/质检报告.md"],
        "command": "必要时运行 local_finish.py 做电平、字幕兜底和片尾处理。",
    },
]

TEMPLATES = {
    "01_需求与脚本/情节设计.md": """# 情节设计

- 视频目标：
- 目标受众：
- 核心卖点（只保留 1–3 个）：
- 开头 3 秒钩子：
- 情节推进：
  1. 门头/环境建立：
  2. 冲突或需求出现：
  3. 体验/服务过程：
  4. 反转、金句或行动号召：
- 结尾 CTA：
- 时长与镜头数：

> 验收：能用一句话说明“谁在什么场景遇到什么问题，如何被服务解决，最后希望观众做什么”。
""",
    "01_需求与脚本/对话设计.md": """# 对话设计

| 镜头 | 说话人 | 台词 | 情绪/语速 | 预计时间 | 备注 |
|---|---|---|---|---|---|
| shot_01 |  |  |  |  |  |

## 台词约束

- 单句尽量不超过 12–14 个汉字；快节奏由后期变速完成，生成提示词不要求模型“加速念”。
- 每句必须能对应明确说话人、口型动作和镜头时间。
- 不写无法由当前素材/模型稳定生成的复杂动作、文字或多人交互。
- 最终台词同步到 `05_ComfyUI工作流/shots.json` 的 `shots[].lines` 与 `audio_prompt`。
""",
    "02_剧情卡/角色设计.md": """# 角色设计

## 角色 A

- 身份/性格：
- 外形锚点（跨镜头不可变特征）：
- 服装：
- 音色：
- 禁止出现的元素：

## 角色 B

- 身份/性格：
- 外形锚点：
- 服装：
- 音色：
- 禁止出现的元素：

> 角色 lock 描述最终写入 `story_cards.json#characters` 与 `shots.json#characters`；每个镜头的 `kf_prompt` 必须逐字复用。
""",
    "02_剧情卡/场景融合.md": """# 场景融合与素材映射

| 镜头 | 实拍素材 | 场景 | 生成角色/元素 | 首帧文件 | 融合风险 |
|---|---|---|---|---|---|
| shot_01 | `02_素材/raw/` |  |  | `02_素材/first_frames/` |  |

## 门头递进检查

1. 门头/门牌或明确店外标识；
2. 店内环境与功能区；
3. 再进入人物情节。

## 融合约束

- 实拍图负责空间、材质、光线和构图；生成角色负责人物与表演。
- 角色服装、奇幻特征、光线方向、镜头比例必须跨镜头一致。
- 生成画面不出现招牌文字、字幕、价格表或水印；门店真实文字优先保留在实拍首帧/尾卡。
""",
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _files(root: Path, patterns: list[str]) -> list[Path]:
    found: set[Path] = set()
    for pattern in patterns:
        for path in root.glob(pattern):
            if path.is_file():
                found.add(path.resolve())
    return sorted(found)


def _rel(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _load_json(path: Path) -> dict | list | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return None


def init_project(root: Path, title: str | None = None, store: Path | None = None, *, story_first=False) -> dict:
    """建 01–07 目录与阶段模板；给 store 时再写 project.json（store_ref）与 episode.json 骨架（已有不覆盖）。"""
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    created_dirs: list[str] = []
    for dirname in DIRS:
        target = root / dirname
        if not target.exists():
            target.mkdir(parents=True, exist_ok=True)
            created_dirs.append(dirname)

    created_docs: list[str] = []
    for rel, content in ({} if story_first else TEMPLATES).items():
        doc = root / rel
        if not doc.exists():
            doc.parent.mkdir(parents=True, exist_ok=True)
            doc.write_text(content, encoding="utf-8")
            created_docs.append(rel)

    manifest_path = root / "video_flow.json"
    if not manifest_path.exists():
        import story_flow

        manifest = {
            "schema": SCHEMA,
            "project": title or root.name,
            "created_at": _now(),
            "source_of_truth": "episode.json" if store or story_first else "05_ComfyUI工作流/shots.json",
            "note": "阶段清单用于导航；镜头执行参数、seed、提示词和质检结果仍以 shots.json / runs/ 为准。",
            "stages": story_flow.STAGES if story_first else STAGES,
        }
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    result = {
        "root": str(root),
        "created_dirs": created_dirs,
        "created_docs": created_docs,
        "manifest": str(manifest_path),
    }
    return {**result, **_bind_store(root, title or root.name, store)} if store else result


def _bind_store(root: Path, title: str, store: Path) -> dict:
    project_file = write_project_file(root, store, title)
    episode = root / "episode.json"
    created = not episode.exists()
    if created:
        doc = episode_skeleton(root.name, title=title, template="hook_first", pacing="vlog_standard")
        episode.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"project_file": str(project_file), "episode": str(episode), "episode_created": created}


def ingest_files(root: Path, sources: list[str], kind: str | None = None) -> dict:
    root = root.resolve()
    raw_dir = root / "02_素材" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    list_path = root / "02_素材" / "素材清单.json"
    manifest = _load_json(list_path)
    if not isinstance(manifest, dict):
        manifest = {"schema": "material-manifest/v1", "files": []}
    files = manifest.setdefault("files", [])

    imported: list[dict] = []
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    for index, source_name in enumerate(sources, 1):
        src = Path(source_name).expanduser().resolve()
        if not src.is_file():
            raise SystemExit(f"[flow ingest] 素材不存在: {src}")
        ext = src.suffix.lower()
        detected = "video" if ext in VIDEO_EXTS else "image" if ext in IMAGE_EXTS else "audio" if ext in AUDIO_EXTS else "file"
        item_kind = kind or detected
        destination = raw_dir / f"{item_kind}_{index:03d}_{stamp}{ext}"
        shutil.copy2(src, destination)
        record = {
            "id": f"{item_kind}_{stamp}_{index:03d}",
            "name": destination.name,
            "original_name": src.name,
            "kind": item_kind,
            "size": destination.stat().st_size,
            "imported_at": _now(),
        }
        files.append(record)
        imported.append(record)

    list_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"raw_dir": str(raw_dir), "manifest": str(list_path), "imported": imported}


def _qa_pass(path: Path) -> bool:
    data = _load_json(path)
    return isinstance(data, dict) and data.get("verdict") == "pass"


def _is_blank_template(path: Path, root: Path) -> bool:
    rel = _rel(path, root)
    tpl = TEMPLATES.get(rel)
    if tpl is None:
        return False
    try:
        return path.read_text(encoding="utf-8-sig").strip() == tpl.strip()
    except Exception:
        return False


def _generic_stage(stage_id: str, root: Path) -> tuple[str, str, list[str]]:
    checks = {
        "intake": (
            ["01_需求与脚本/*brief*.md", "01_需求与脚本/需求brief.md"],
            ["02_素材/raw/**/*", "02_素材/*"],
        ),
        "plot": (
            ["01_需求与脚本/情节设计.md", "01_需求与脚本/口播脚本.md", "01_需求与脚本/*.md"],
            [],
        ),
        "character": (
            ["02_剧情卡/角色设计.md", "02_剧情卡/story_cards.json"],
            [],
        ),
        "dialogue": (
            ["01_需求与脚本/对话设计.md", "01_需求与脚本/口播脚本.md"],
            [],
        ),
        "scene": (
            ["02_剧情卡/场景融合.md", "02_剧情卡/story_cards.json"],
            ["02_素材/first_frames/*", "02_素材/*.jpg", "02_素材/*.png", "02_素材/raw/**/*"],
        ),
        "storyboard": (
            ["03_分镜/分镜表.md", "02_剧情卡/story_cards.json", "05_ComfyUI工作流/shots.json"],
            [],
        ),
        "edit": (
            [
                "06_剪映工程/edit_plan.json",
                "06_剪映工程/jianying_request*.json",
                "06_剪映工程/剪辑需求*.md",
            ],
            ["06_剪映工程/**/*.mp4"],
        ),
        "deliver": (
            ["07_交付/*.md"],
            ["07_交付/**/*.mp4"],
        ),
    }
    doc_patterns, media_patterns = checks.get(stage_id, ([], []))
    raw_docs = _files(root, doc_patterns)
    docs = [p for p in raw_docs if not _is_blank_template(p, root)]
    blank_only = bool(raw_docs) and not docs
    media = [p for p in _files(root, media_patterns) if p.suffix.lower() in MEDIA_EXTS or p.suffix.lower() == ".mp4"]
    all_files = docs + media
    if not all_files:
        if blank_only:
            return "missing", "仅有空白模板，尚未填写", []
        return "missing", "尚无过程产物", []
    shown = [_rel(p, root) for p in all_files[:8]]
    if stage_id == "edit" and not media:
        return "partial", "已有剪辑计划/剪映请求，但未检测到导出的 mp4", shown
    if stage_id == "deliver" and not media:
        return "partial", "已有交付文档，但未检测到最终 mp4", shown
    return "done", f"检测到 {len(all_files)} 个相关文件", shown


def generation_book(root: Path, data: dict) -> dict | None:
    """没有编译指纹和运行账本的老项目才允许回退到历史证据。"""
    path = root / ledger.STATE_NAME
    if not path.is_file() and "compiled_from" not in data and not visual_review.required(data):
        return None
    return ledger.load(path, data.get("episode_id") or root.name)


def shot_progress(root: Path, data: dict, book: dict, idx: int, *, reports_only: bool = False) -> tuple[bool, bool]:
    """变速通过必须以当前源片通过为前提，不能拿上轮的 fast 听写补足本轮失败镜。"""
    import bridge

    shot = data["shots"][idx - 1]
    sid = shot.get("id") or f"shot_{idx:02d}"
    qa_dir = root / "03_分镜/qa"
    if shot.get("broll"):
        ok = photo_motion.current(root, shot, book)
        return ok, ok
    fast_name = fast_stem(shot, idx)

    def matches(clip: Path, digest: str | None) -> bool:
        receipt = _load_json(qa_dir / f"{clip.stem}.asr.json")
        if not digest or not isinstance(receipt, dict) or receipt.get("clip_sha") != digest:
            return False
        # Git 不含 MP4，整集仅有报告时交叉核对账本与听写。本机有片时必须核对文件。
        if reports_only:
            return qa_shot.matches_shot(receipt, shot)
        return qa_shot.accepted(receipt, shot, clip)

    clips = root / "04_切片视频"
    row = book["shots"].get(sid, {})
    h3, speed = row.get("h3", {}), row.get("speed", {})
    digest = h3.get("clip_sha")
    if (h3.get("status") != "passed" or not h3.get("generation_key")
            or "seed" not in shot or "spec" not in data):
        return False, False
    key = bridge.generation_key(root, shot, data["spec"], bool(shot.get("first_frame")))
    if key != h3["generation_key"] or not matches(clips / f"{sid}.mp4", digest):
        return False, False
    fast = clips / "fast" / f"{fast_name}.mp4"
    factor = data.get("speedup", {}).get("factor")
    return True, (speed.get("asr") == "pass" and speed.get("dst") == fast.name
                  and factor is not None and ledger.speed_fresh(book, sid, factor, digest, shot.get("subtitle_mask"))
                  and matches(fast, speed.get("dst_sha")))


def _generate_status(root: Path, details: dict | None = None) -> tuple[str, str, list[str]]:
    shots_path = root / "05_ComfyUI工作流" / "shots.json"
    data = _load_json(shots_path)
    if not isinstance(data, dict) or not isinstance(data.get("shots"), list) or not data["shots"]:
        return "missing", "缺少 shots.json 或 shots 为空", []

    shots = data["shots"]
    book = generation_book(root, data)
    qa_dir = root / "03_分镜" / "qa"
    clip_dir = root / "04_切片视频"
    fast_dir = clip_dir / "fast"
    local_pass = 0
    source_pass = 0
    fast_pass = 0
    ready = set()
    outputs: list[str] = [_rel(shots_path, root)]

    for index, shot in enumerate(shots, 1):
        sid = str(shot.get("id") or f"shot_{index:02d}")
        clip = clip_dir / f"{sid}.mp4"
        if shot.get("broll"):
            clip = photo_motion.path(root, shot)
            source_ok = fast_ok = bool(book and photo_motion.current(root, shot, book))
            local_pass += fast_ok
        elif book is None:
            source_ok = clip.is_file() and _qa_pass(qa_dir / f"{sid}.asr.json")
            fast = fast_dir / f"fast_{index:02d}.mp4"
            fast_ok = source_ok and fast.is_file() and _qa_pass(qa_dir / f"{fast.stem}.asr.json")
        else:
            source_ok, fast_ok = shot_progress(root, data, book, index)
        if source_ok:
            source_pass += 1
            outputs.append(_rel(clip, root))
        fast_pass += fast_ok
        if fast_ok:
            ready.add(sid)

    total = len(shots)
    local_count = sum(bool(s.get("broll")) for s in shots)
    h3 = total - local_count
    summary = f"源片质检通过 {source_pass}/{total}；变速片质检通过 {fast_pass}/{total}"
    visual = visual_review.summary(root, data, book, ready)
    if visual:
        if details is not None:
            details.update(visual)
        summary = (f"原速听写 {source_pass - local_pass}/{h3}，变速听写 {fast_pass - local_pass}/{h3}，"
                   f"画面通过 {visual['visual_pass']}")
        for key, label in (("visual_failed", "未通过"), ("visual_pending", "待复核")):
            if visual[key]:
                summary += f"，{label} " + "、".join(visual[key])
    if local_count:
        summary = f"实拍动效 {local_pass}/{local_count}（无听写），" + summary
    facts = []
    if book and not (root / "07_交付/delivery.json").exists():
        import fact_review

        facts = [s["id"] for i, s in enumerate(shots, 1)
                 if s.get("id") in ready and fact_review.inspect(root, s, i, data)["pending"]]
        if facts:
            summary += "，待复听宣传事实 " + "、".join(facts)
            if details is not None:
                details["fact_pending"] = facts
    if fast_pass == total and not (facts or visual.get("visual_pending") or visual.get("visual_failed")):
        status = "done"
    elif source_pass or fast_pass:
        status = "partial"
    else:
        status = "missing"
    return status, summary, outputs[:10]


def _dialogue_status(root: Path) -> tuple[str, str, list[str]]:
    shots_path = root / "05_ComfyUI工作流" / "shots.json"
    data = _load_json(shots_path)
    line_count = 0
    if isinstance(data, dict):
        for shot in data.get("shots") or []:
            if isinstance(shot, dict):
                line_count += len(shot.get("lines") or [])
    if line_count:
        return "done", f"shots.json 中已有 {line_count} 句台词", [_rel(shots_path, root)]
    return _generic_stage("dialogue", root)


def _character_status(root: Path) -> tuple[str, str, list[str]]:
    cards = _load_json(root / "02_剧情卡" / "story_cards.json")
    if isinstance(cards, dict) and cards.get("characters"):
        chars = cards["characters"]
        count = len(chars) if isinstance(chars, (list, dict)) else 0
        return "done", f"剧情卡中已有 {count} 个角色", ["02_剧情卡/story_cards.json"]
    shots = _load_json(root / "05_ComfyUI工作流" / "shots.json")
    if isinstance(shots, dict) and shots.get("characters"):
        count = len(shots["characters"])
        return "done", f"shots.json 中已有 {count} 组角色描述", ["05_ComfyUI工作流/shots.json"]
    return _generic_stage("character", root)


def status_project(root: Path) -> list[dict]:
    import story_flow

    root = root.resolve()
    ep = _load_json(root / "episode.json")
    if isinstance(ep, dict) and story_flow.enabled(ep):
        return story_flow.status(root, ep)
    results = []
    for stage in STAGES:
        sid = stage["id"]
        details = {}
        command = stage["command"]
        if sid == "generate":
            state, summary, outputs = _generate_status(root, details)
            if details.get("visual_failed"):
                command = "核对未通过的镜头，在 episode.json 修复后仅重跑受影响的镜头"
            elif details.get("visual_pending"):
                command = '检查原片和变速片后执行 python pipeline/aiv.py review-shot <项目> <镜号> <pass或fail> --note "依据"'
            elif details.get("fact_pending"):
                command = '复听原片与变速片后执行 python pipeline/aiv.py review-facts <项目> <镜号> <pass或fail> --note "依据"'
        elif sid == "dialogue":
            state, summary, outputs = _dialogue_status(root)
        elif sid == "character":
            state, summary, outputs = _character_status(root)
        else:
            state, summary, outputs = _generic_stage(sid, root)
        results.append({
            "id": sid,
            "name": stage["name"],
            "status": state,
            "summary": summary,
            "outputs": outputs,
            "next": command,
            **details,
        })
    return results


def print_status(root: Path, as_json: bool = False) -> None:
    rows = status_project(root)
    if as_json:
        print(json.dumps({"root": str(root.resolve()), "stages": rows}, ensure_ascii=False, indent=2))
        return
    icons = {"done": "✅", "partial": "🟡", "missing": "⬜"}
    print(f"\n视频框架状态：{root.resolve()}")
    print("=" * 88)
    for i, row in enumerate(rows, 1):
        print(f"{i}. {icons.get(row['status'], '•')} {row['name']}  [{row['status']}]")
        print(f"   {row['summary']}")
        if row["outputs"]:
            print(f"   产物: {', '.join(row['outputs'][:5])}")
        print(f"   下一步: {row['next']}")
    print("=" * 88)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="单条宣传视频阶段框架与素材归档")
    sub = parser.add_subparsers(dest="cmd", required=True)

    init_p = sub.add_parser("init", help="初始化视频项目目录和阶段模板")
    init_p.add_argument("project", help="项目目录")
    init_p.add_argument("--title", default=None)
    init_p.add_argument("--store", default=None, help="复用已建档门店目录（单条模式）")

    ingest_p = sub.add_parser("ingest", help="把原始素材复制归档到 02_素材/raw")
    ingest_p.add_argument("project", help="项目目录")
    ingest_p.add_argument("files", nargs="+", help="图片、照片或视频文件")
    ingest_p.add_argument("--kind", choices=["image", "video", "audio"], default=None)

    status_p = sub.add_parser("status", help="检查各阶段产物")
    status_p.add_argument("project", help="项目目录")
    status_p.add_argument("--json", action="store_true", dest="as_json")

    args = parser.parse_args()
    if args.cmd == "init":
        result = init_project(Path(args.project), args.title, Path(args.store) if args.store else None)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.cmd == "ingest":
        result = ingest_files(Path(args.project), args.files, args.kind)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.cmd == "status":
        print_status(Path(args.project), args.as_json)


if __name__ == "__main__":
    main()
