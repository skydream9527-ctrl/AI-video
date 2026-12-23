"""Prepare a new, isolated replay of the 2026-12-23 pilots. Never submit GPU jobs."""

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
import gates
from campaign import _resolve_episode_dir
from orchestrator import SHOTS, read, save
from script_v2 import compile_ready
from state import file_sha256
from store_locator import require_store_dir

OMIT = shutil.ignore_patterns(
    "06_剪映工程", "07_交付", "production.json", ".aiv-claims", "*.lock", "media_manifest.json"
)

REVIEW = (
    ROOT
    / "docs/执行日志原文_20261223_V3交付时长角色复测/reports/角色对照/cast_review_wx44tpm1/review.json"
)
POSITIONS = {
    "shot_01": ("left, standing by the cream bed", "right, seated at the far edge"),
    "shot_02": (
        "left foreground, lowering onto the pillow",
        "right background, standing upright",
    ),
    "shot_03": ("left, seated on the bench", "right, seated on the bench"),
}
AX = "young human man, natural warm skin, neat short black hair, exactly two short thin silver antennae just above his hairline"
ZHOU = (
    "middle-aged human man, plain short dark hair with a smooth uninterrupted hairline"
)


def repair(episode):
    """Patch only the v2 creative source. Preserve revised dialogue and episode-specific overrides."""
    eid = episode["episode_id"]
    rows = {row["id"]: row for row in episode["shots"]}
    if (
        len(episode["shots"]) != 3
        or set(rows) != set(POSITIONS)
        or eid not in ("ep_01", "ep_05")
    ):
        raise ValueError("仅适配本次两条三镜试片")
    episode["fit_duration"] = True
    if eid == "ep_01":
        shot = rows["shot_02"]
        items = shot.setdefault("overrides", [])
        if any(item["field"] == "subtitle_mask" for item in items):
            raise ValueError("已有独立修补框，请先核对版本")
        items.append(
            {
                "field": "subtitle_mask",
                "op": "set",
                "value": {
                    "x": 0.26,
                    "y": 0.675,
                    "w": 0.48,
                    "h": 0.08,
                    "spans": [[1.5, 3.6], [6.5, 8.6]],
                },
                "reason": "2026-12-23 原速逐秒图在第 2、3、7、8 秒可见白字。副本试修，须回看起止时间和衣袖。",
            }
        )
        return
    for sid, row in rows.items():
        left, right = POSITIONS[sid]
        if set(row.get("cast", episode.get("cast_ids", []))) != {
            "alien_guest",
            "regular_guest",
        }:
            raise ValueError(f"{sid} 角色与归档不符")
        row["cast_positions"] = {
            "alien_guest": left + ", " + AX,
            "regular_guest": right + ", " + ZHOU,
        }
        row.setdefault("overrides", []).append(
            {
                "field": "negative_extra",
                "op": "append",
                "value": [
                    "green skin",
                    "bald head",
                    "spherical helmet",
                    "long antennae",
                    "antennae on the older man",
                    "duplicated people",
                    "caption text",
                ],
                "reason": "2026-12-23 阿星变绿、触角转移或过长。保留场景实拍底图并复查两人身份。",
            }
        )


def check_reuse(ep):
    """Read the same evidence as the video stage before asking it to reuse ep_01."""
    import bridge
    import frames
    import qa_shot

    book = read(ep / "state.json")
    data = read(ep / SHOTS)
    jobs = {sid: folder for sid, *_, folder in frames.jobs(ep)}
    for shot in data["shots"]:
        sid = shot["id"]
        clip = ep / "04_切片视频" / f"{sid}.mp4"
        qa = read(ep / "03_分镜/qa" / f"{sid}.asr.json")
        key = bridge.generation_key(ep, shot, data["spec"], True)
        h3 = book["shots"][sid]["h3"]
        if not (
            key
            and key == h3.get("generation_key")
            and h3.get("status") == "passed"
            and h3.get("clip_sha") == file_sha256(clip)
            and frames.ready(ep, sid, jobs[sid])
            and qa_shot.accepted(qa, shot, clip)
        ):
            raise ValueError(f"{sid} 复用依据不全，先核对首帧、输入、源片和原速听写")


def stage(source, workspace, t01=None):
    source = source.resolve()
    workspace = workspace.resolve()
    store = source.parent.parent
    if t01 is not None:
        t01 = t01.resolve()
        if (not (t01 / "episode.json").is_file() or require_store_dir(t01) != store
                or any(t01.rglob("pending.json"))):
            raise ValueError("T01 须与试片共用隔离门店且没有在途任务")
    plan = read(source / "campaign_plan.json")
    pilots = {r["id"]: r for r in plan["episodes"] if r.get("pilot")}
    if set(pilots) != {"ep_01", "ep_05"} or gates.needed(source, "plan"):
        raise ValueError("请使用门店和企划审批有效的原始 v3test20 两集副本")
    paths = {eid: _resolve_episode_dir(source, row) for eid, row in pilots.items()}
    for ep in paths.values():
        if ep.resolve().parent != (source / "episodes").resolve() or list(
            ep.rglob("pending.json")
        ):
            raise ValueError(f"请核对原始单集路径与在途任务 {ep}")
    # Never apply a time-specific delogo mask to a new generation.
    expected = read(REVIEW)["roles"]["alien_guest"]["shots"]
    hashes = {}
    for shot in expected:
        key = Path(shot["project"].replace(chr(92), "/")).name[:5]
        video = paths[key] / "04_切片视频" / (shot["shot"] + ".mp4")
        if not video.is_file() or file_sha256(video) != shot["sha256"]:
            raise ValueError(f"源片与实机证据不一致，停止套用旧参数 {video}")
        hashes[key, shot["shot"]] = shot["sha256"]
    if set(hashes) != {(eid, sid) for eid in paths for sid in POSITIONS}:
        raise ValueError("复测归档不含完整六镜")
    workspace.mkdir(parents=True, exist_ok=True)
    dst = (
        Path(tempfile.mkdtemp(prefix="recheck_", dir=workspace)) / "stores" / store.name
    )
    cam = dst / "campaigns" / source.name
    cam.mkdir(parents=True)
    for name in ("store_profile.json", "cast_bible.json", "approved_store.json"):
        shutil.copy2(store / name, dst / name)
    for name in ("raw_photos", "shared_assets", "cast"):
        if (store / name).is_dir():
            shutil.copytree(store / name, dst / name)
    for name in ("brief.json", "campaign_plan.json", "approved_plan.json"):
        shutil.copy2(source / name, cam / name)
    if gates.needed(cam, "plan"):
        raise ValueError("副本审批摘要不匹配")
    if t01 is not None:
        dest = dst.parent.parent / "视频项目" / t01.name
        shutil.copytree(t01, dest, ignore=OMIT)
        if require_store_dir(dest) != dst:
            raise ValueError("T01 的 store_ref 未指向新副本，请先核对路径")
    for eid, src in paths.items():
        ep = cam / "episodes" / src.name
        shutil.copytree(src, ep, ignore=OMIT)
        path = ep / "episode.json"
        data = read(path)
        if data["episode_id"] != eid:
            raise ValueError("原剧本与目录编号不一致")
        repair(data)
        if eid == "ep_01":
            scene = next(s for s in data["shots"] if s["id"] == "shot_02")
            scene["overrides"][-1]["value"]["clip_sha"] = hashes[eid, "shot_02"]
        save(path, data)
        result = compile_ready(path)
        if result["errors"]:
            raise ValueError(result["errors"])
        print(eid, result["duration"]["message"], file=sys.stderr)
    return cam


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument("--t01", type=Path, help="同时复制同一隔离门店的 T01，不复制旧剪映会话")
    parser.add_argument("--check-reuse", action="store_true", help="只读核对已建副本的 ep_01 缓存")
    args = parser.parse_args()
    if args.check_reuse:
        plan = read(args.campaign / "campaign_plan.json")
        row = next(e for e in plan["episodes"] if e["id"] == "ep_01" and e["pilot"])
        check_reuse(_resolve_episode_dir(args.campaign, row))
        print("ep_01 首帧、生成输入、源片与听写匹配")
    else:
        print(stage(args.campaign, ROOT / "pipeline/_work", args.t01))
