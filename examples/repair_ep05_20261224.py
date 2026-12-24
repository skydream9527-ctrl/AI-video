"""只读复核 12-24 的 ep_05，建立隔离副本。仅第二镜需重出 H3，第一镜仅重做变速。"""

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "examples"))
import gates
import ownership
import repair_ep05_20261223 as previous
import state
from flow import shot_progress
from orchestrator import SHOTS, read, save
from script_v2 import compile_ready

EVIDENCE = ROOT / "docs/执行日志原文_20261224_ep05修复验证"
PICKS = ROOT / "docs/执行日志原文_20261223_三条样片复测/logs/ep05"
# 画内白字在床面，时间为原片秒数。只允许对这次实跑的原片试用，须复核两段边界。
MASK = {
    "x": 0.32, "y": 0.68, "w": 0.36, "h": 0.075,
    "spans": [[0.35, 2.25], [3.75, 5.95]],
    "clip_sha": read(EVIDENCE / "logs/ep05/new_shot_01.asr.json")["clip_sha"],
}

# 保留已锁定的生图构图和选图记录。只给图生视频描述实际入选的姿态、空间和动作。
FRAMING = {
    "h3_shot_type": "locked wide two-shot",
    "h3_cast_positions": {
        "alien_guest": "the young man with short black hair and two thin silver antennae, leaning over the "
                       "bed on the left with both hands on the sage pillow",
        "regular_guest": "the middle-aged man with closely cropped hair standing by the wood panels on the right",
    },
    "h3_action": (
        "The camera stays fixed in one continuous take. The entire glowing cloud-shaped wall lamp and its "
        "painted landscape stay clearly visible above the bed. Both men keep their original size and position. "
        "A-Xing gently presses the pillow with his palms. Still leaning over the pillow, {1} "
        "His fingers relax on the fabric. Lao Zhou watches quietly from the right. Both men breathe gently."
    ),
}


def _check_source(ep: Path, data: dict, book: dict) -> dict:
    ownership.check(ep)
    if any(ep.rglob("*pending.json")):
        raise ValueError("还有在途任务，先查清再复制")
    picks = previous._selections(ep)
    seeds = previous._last_seeds(ep, data)
    if (list(seeds) != list(previous.ACTIONS) or data["spec"]["steps"] != 6
            or data["speedup"]["factor"] != 1.215):
        raise ValueError("镜头顺序、步数或变速配置与 12-24 复测不符")
    if data.get("compiled_from", {}).get("episode_sha") != state.file_sha256(ep / "episode.json"):
        raise ValueError("剧本已修改，请核对复测现场")
    for i, shot in enumerate(data["shots"], 1):
        sid = shot["id"]
        run = read(EVIDENCE / f"reports/{sid}_run.json")["shots"][0]
        raw = read(EVIDENCE / f"logs/ep05/new_{sid}.asr.json")
        fast = read(EVIDENCE / f"logs/ep05/new_fast_{i:02d}.asr.json")
        row = book["shots"][sid]
        if not (
            picks[sid][1]["sha256"] == read(PICKS / f"pick_{sid}.log")["sha256"]
            and shot.get("h3_prompt") and not shot.get("subtitle_mask")
            and seeds[sid] == shot["seed"] == run["seed"]
            and row["h3"].get("clip_sha") == raw["clip_sha"]
            and row.get("speed", {}).get("dst_sha") == fast["clip_sha"]
            and shot_progress(ep, data, book, i) == (True, True)
        ):
            raise ValueError(f"{sid} 首帧、seed、原片、变速片或听写与 12-24 复测不符")
    return picks


def stage(source: Path, workspace: Path) -> Path:
    source = source.resolve()
    store = source.parent.parent
    ep = previous._episode(source)
    if workspace.resolve().is_relative_to(store) or ep.parent != source / "episodes":
        raise ValueError("请核对来源和隔离目录")
    old = read(ep / SHOTS)
    book = state.load(ep / "state.json", "ep_05")
    picks = _check_source(ep, old, book)

    keep = {
        source.parent: {source.name},
        source: {"brief.json", "campaign_plan.json", "approved_plan.json", "episodes"},
        ep.parent: {ep.name},
        ep / "04_切片视频": {"shot_01.mp4", "shot_03.mp4", "fast"},
        ep / "04_切片视频/fast": {"fast_03.mp4"},
        ep / "03_分镜/qa": {"shot_01.asr.json", "shot_03.asr.json", "fast_03.asr.json",
                           "shot_01_sheet.png", "shot_03_sheet.png"},
    }
    omit = shutil.ignore_patterns("*.lock", ".aiv-claims", "production.json", "media_manifest.json",
                                  "06_剪映工程", "07_交付", "复测证据", "runs", "wf_*")

    def skip(folder: str, names: list[str]) -> set[str]:
        here = Path(folder)
        return set(names) - keep[here] if here in keep else omit(folder, names)

    workspace.mkdir(parents=True, exist_ok=True)
    dst = Path(tempfile.mkdtemp(prefix="ep05face_", dir=workspace)) / "stores" / store.name
    shutil.copytree(store, dst, ignore=skip)
    campaign = dst / "campaigns" / source.name
    copy = campaign / "episodes" / ep.name
    if gates.needed(campaign, "plan"):
        raise ValueError("副本审批摘要不匹配")
    if read(copy / "state.json") != book or any(ep.rglob("*pending.json")):
        raise ValueError("复制期间检测到账本变化或在途任务，请核对源副本")
    # next_seed 会跳过所有已试过的 seed。保留旧账本和输入快照，只让新副本的第二镜从原 seed 开始。
    archive = copy / "复测证据_20261224"
    archive.mkdir()
    shutil.copy2(copy / "state.json", archive)
    shutil.copy2(copy / SHOTS, archive)
    book["shots"].pop("shot_02")
    book["shots"]["shot_01"].pop("speed")
    state.save(copy / "state.json", book)
    script = read(copy / "episode.json")
    if script["episode_id"] != "ep_05" or [r["id"] for r in script["shots"]] != list(previous.ACTIONS):
        raise ValueError("请核对 ep_05 剧本与三镜顺序")
    script["shots"][0].setdefault("overrides", []).append({
        "field": "subtitle_mask", "op": "set", "value": MASK,
        "reason": "12-24 复测第一镜床面两段 H3 中文字幕，按原片抽帧局部修补",
    })
    script["shots"][1].update(FRAMING)
    save(copy / "episode.json", script)
    result = compile_ready(copy / "episode.json")
    if result["errors"]:
        raise ValueError(result["errors"])
    new = read(copy / SHOTS)
    if new["spec"] != old["spec"] or new["speedup"] != old["speedup"] or previous._selections(copy) != picks:
        raise ValueError("首帧、生成规格或变速配置发生变化")
    first, second, third = old["shots"]
    prompt = new["shots"][1]["h3_prompt"]
    expected = [
        {**first, "subtitle_mask": MASK, "overrides": new["shots"][0]["overrides"]},
        {**second, "h3_prompt": prompt}, third,
    ]
    if new["shots"] != expected or prompt == second["h3_prompt"]:
        raise ValueError("请核对第一镜字幕框和第二镜 H3 提示词，其他输入必须保持不变")
    progress = [shot_progress(copy, new, book, i) for i in (1, 2, 3)]
    if progress != [(True, False), (False, False), (True, True)]:
        raise ValueError("未能保留第一镜原片和第三镜原片、变速片的复用依据")
    print(f"shot_02 seed {second['seed']}\n{prompt}", file=sys.stderr)
    return campaign


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path, help="12-24 ep05fix_* 副本下的 v3test20 目录")
    print(stage(parser.parse_args().campaign, ROOT / "pipeline/_work"))
