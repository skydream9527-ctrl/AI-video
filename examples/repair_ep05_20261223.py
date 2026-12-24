"""Copy the 2026-12-23 recheck campaign and give ep_05 official H3 prompts. Never submit GPU jobs.

首帧、选图记录、seed、步数都沿用出问题的那一轮，只换 H3 提示词，便于判断碎片是否由提示词引起。
"""

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
import bridge
import frames
import gates
import state
from campaign import _resolve_episode_dir
from orchestrator import SHOTS, read, save
from script_v2 import compile_ready

ACTIONS = {
    "shot_01": (
        "The camera pushes in with small amplitude at slow speed as the fan-shaped wall lamp glows and warm "
        "light spreads across the landscape wallpaper and the cream bed. Lao Zhou slowly turns his head toward "
        "A-Xing. {1} A-Xing lifts his gaze to the glowing lamp and a small smile forms on his face. {2} Both men "
        "close their lips and breathe slowly while the light rests on the wallpaper."
    ),
    "shot_02": (
        "The camera holds a static shot. A-Xing slowly lowers himself onto the cream bed until his head rests on "
        "the sage pillow, and his shoulders relax. {1} His lips close, his eyelids lower halfway, and his chest "
        "rises and falls with slow breaths. Lao Zhou stands still in the background and looks toward the wood "
        "panels under the steady amber light."
    ),
    "shot_03": (
        "The camera pulls out with small amplitude at slow speed along the wooden bench while the diagonal shaft "
        "of daylight slides slowly across the planks. Both men watch the light on the floor, and Lao Zhou takes "
        "one slow breath. {1} His lips close into a calm smile. A-Xing gives a small nod with his lips closed, "
        "and both men sit back and breathe slowly as the light reaches the edge of the bench."
    ),
}
# 旧片、旧账本和旧成片留在源副本里作证据，新副本从零记账
FRESH = {"state.json", "production.json", "04_切片视频", "qa", "runs", "06_剪映工程", "07_交付", "media_manifest.json"}


def _episode(campaign: Path) -> Path:
    row = next(r for r in read(campaign / "campaign_plan.json")["episodes"] if r["id"] == "ep_05")
    return _resolve_episode_dir(campaign, row).resolve()


def _selections(episode: Path) -> dict:
    picks = {}
    for sid, *_, folder in frames.jobs(episode):
        if not frames.ready(episode, sid, folder):
            raise ValueError(f"{sid} 首帧与选图记录不符，先核对源副本")
        picks[sid] = (folder.name, read(folder / "pick.json"))
    if set(picks) != set(ACTIONS):
        raise ValueError("ep_05 缺少三镜对应的选图记录")
    return picks


def _last_seeds(episode: Path, source: dict) -> dict[str, int]:
    book = state.load(episode / "state.json", "ep_05")
    seeds = {}
    for shot in source["shots"]:
        sid = shot["id"]
        if shot["first_frame"] != frames.frame_path(episode, sid).name:
            raise ValueError(f"{sid} 实际输入未指向已选首帧")
        attempts = state.h3_of(book, sid).get("attempts") or []
        last = attempts[-1] if attempts else {}
        key = bridge.generation_key(episode, shot, source["spec"], True)
        if not key or last.get("generation_key") != key:
            raise ValueError(f"{sid} 上次生成记录缺失或与当前首帧、规格、台词、提示词不符")
        seed = last.get("seed")
        if type(seed) is not int or seed < 0:
            raise ValueError(f"{sid} 上次生成的 seed 无效")
        seeds[sid] = seed
    if len(source["shots"]) != len(ACTIONS) or set(seeds) != set(ACTIONS):
        raise ValueError("仅适配 ep_05 的三镜试片")
    return seeds


def _repair_shot(row: dict, seed: int) -> dict:
    row = {**row, "seed": seed, "h3_action": ACTIONS[row["id"]]}
    # 编译时 seed_start 的最后一条优先于 seed，普通 seed=0 会回退到默认值。
    overrides = row.get("overrides") or []
    if seed == 0 or any(o["field"] == "seed_start" for o in overrides):
        row["overrides"] = [*overrides, {
            "field": "seed_start", "op": "set", "value": seed,
            "reason": "隔离复测沿用上一轮最后一次 H3 提交的 seed",
        }]
    return row


def stage(source: Path, workspace: Path) -> Path:
    source = source.resolve()
    store, episode = source.parent.parent, _episode(source)
    if any(episode.rglob("*.pending.json")):
        raise ValueError(f"还有在途任务，先查清再复制 {episode}")
    picks = _selections(episode)
    original = read(episode / SHOTS)
    seeds = _last_seeds(episode, original)

    def skip(folder: str, names: list[str]) -> set[str]:
        here = Path(folder).resolve()
        dropped = {n for n in names if n.endswith(".lock") or n == ".aiv-claims"}
        if here == source.parent:
            dropped |= set(names) - {source.name}
        if here == episode or episode in here.parents:
            dropped |= {n for n in names if n in FRESH or n.startswith("wf_")}
        return dropped

    workspace.mkdir(parents=True, exist_ok=True)
    target = Path(tempfile.mkdtemp(prefix="ep05fix_", dir=workspace)) / "stores" / store.name
    shutil.copytree(store, target, ignore=skip)
    campaign = target / "campaigns" / source.name
    if gates.needed(campaign, "plan"):
        raise ValueError("副本审批摘要不匹配")
    copy = _episode(campaign)
    data = read(copy / "episode.json")
    if data["episode_id"] != "ep_05" or [row["id"] for row in data["shots"]] != list(seeds):
        raise ValueError("仅适配 ep_05 的三镜试片")
    shots = [_repair_shot(row, seeds[row["id"]]) for row in data["shots"]]
    save(copy / "episode.json", {**data, "shots": shots})
    result = compile_ready(copy / "episode.json")
    if result["errors"]:
        raise ValueError(result["errors"])
    if _selections(copy) != picks:
        raise ValueError("首帧输入发生变化，停止，避免同时改两个变量")
    new = read(copy / SHOTS)
    if new["spec"] != original["spec"] or new["speedup"] != original["speedup"]:
        raise ValueError("副本的生成规格或变速配置与上一轮不一致")
    for old, shot in zip(original["shots"], new["shots"], strict=True):
        # overrides 在编译产物里仅为原因摘要，实际生效的值在其余字段和首帧中。
        sid = old["id"]
        if shot["seed"] != seeds[sid] or not shot.get("h3_prompt"):
            raise ValueError(f"{sid} 编译后的 seed 或 H3 提示词不符合复测要求")
        expected = {**old, "seed": seeds[sid], "h3_prompt": shot["h3_prompt"]}
        expected.pop("overrides", None)
        if {k: v for k, v in shot.items() if k != "overrides"} != expected:
            raise ValueError(f"{sid} 除 H3 提示词外还有其他输入变化，请核对源副本")
    for shot in new["shots"]:
        print(f"{shot['id']} seed {shot['seed']}\n{shot['h3_prompt']}\n", file=sys.stderr)
    return campaign


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path, help="recheck_* 副本里的 v3test20 目录，只读")
    print(stage(parser.parse_args().campaign, ROOT / "pipeline/_work"))
