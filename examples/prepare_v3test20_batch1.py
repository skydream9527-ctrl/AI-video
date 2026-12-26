"""在临时目录预演 v3test20 第一批或第二批四集。仅 --apply 可填入已放行批次的空剧本。"""

import argparse
import json
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pipeline"))

import gates
import ownership
from campaign import _resolve_episode_dir
from campaign_common import _locate_store_dir
from flow import TEMPLATES
from orchestrator import read, save, scaffold, select
from production_guard import episode
from script_v2 import compile_ready
from store_locator import write_project_file

DRAFTS = HERE / "v3test20_batch1"
IDEAS = {"ep_02": "idea_04", "ep_03": "idea_07", "ep_04": "idea_09", "ep_06": "idea_14"}
BATCHES = {
    1: (DRAFTS, IDEAS),
    2: (HERE / "v3test20_batch2", {
        "ep_07": "idea_16", "ep_08": "idea_19", "ep_09": "idea_20", "ep_10": "idea_23",
    }),
}
IDENTITY = {"schema", "episode_id", "title", "primary_selling_point", "cast_ids",
            "narrative_template", "pacing_preset", "planned_duration", "edit_style"}
EDITABLE = {"shots", "hook", "plot_summary", "motivation", "conflict", "emotion", "cta",
            "fit_duration", "style_override"}


def check_empty(path):
    """建批会留下模板和一份只有 project、stage 的 production.json。"""
    root = path.parent
    for p in root.rglob("*"):
        if p.is_symlink():
            raise ValueError(f"请核对链接 {p}")
        if not p.is_file():
            continue
        name = p.relative_to(root).as_posix()
        if name in TEMPLATES or name in {"episode.json", "video_flow.json", ".DS_Store"}:
            continue
        if name == "production.json":
            data = read(p)
            if set(data) == {"project", "stage"} and Path(data["project"]).resolve() == root:
                continue
        raise ValueError(f"目录中已有工作成果，请先核对 {p}")


def preview(cam, tmp, item, confirmed, batch, apply):
    drafts, ideas = BATCHES[batch]
    eid = item["id"]
    draft = read(drafts / f"{eid}.json")
    source = scaffold(tmp, item) / "episode.json"
    base = read(source)
    fixed = IDENTITY | (draft.keys() - EDITABLE)
    if item["idea_id"] != ideas[eid] or any(
        k not in draft or k not in base or draft[k] != base[k] for k in fixed
    ):
        raise ValueError(f"{eid} 草案与当前企划的编号、角色、时长或版本不符")
    if not draft.get("shots") or not draft.get("fit_duration"):
        raise ValueError(f"{eid} 请核对分镜与时长设置")
    if not {item["primary_selling_point"], *item["secondary_selling_points"]} <= confirmed:
        raise ValueError(f"{eid} 企划卖点未确认")
    for shot in draft["shots"]:
        if not shot.get("h3_action"):
            raise ValueError(f"{eid} 缺少 H3 动作，请核对分镜")
        if shot.get("point") and shot["point"] not in confirmed:
            raise ValueError(f"{eid} 卖点未确认 {shot['point']}")
        if shot["photo"] not in item["photo_refs"]:
            raise ValueError(f"{eid} 底图超出企划 {shot['photo']}")

    root = _resolve_episode_dir(cam, item)
    path = root / "episode.json"
    if root.resolve() != root or path.is_symlink():
        raise ValueError(f"{eid} 单集路径异常")
    current = read(path) if path.is_file() else None
    target = {**(current if current is not None else base), **draft}
    if current is None:
        status = "create_batch"
    elif any(current.get(k) != v for k, v in base.items() if k not in EDITABLE):
        raise ValueError(f"{eid} 已建集与企划不一致")
    elif current == target:
        status = "unchanged"
    elif any(current.get(k) != base.get(k) for k in EDITABLE):
        if apply or not current.get("shots"):
            raise ValueError(f"{eid} 已有不同剧本或人工修改，保留现场")
        # 生产中可能已增加字幕修补等 overrides。只读复测应编译实际版本。
        status = "local_revision"
        target = current
    else:
        check_empty(path)
        status = "ready"

    save(source, target)
    check = compile_ready(source)
    if check["errors"]:
        raise ValueError(f"{eid} " + " / ".join(check["errors"]))
    row = {"id": eid, "status": status, "shots": len(target["shots"]),
           "duration": check["duration"]["message"], "warnings": check["warnings"]}
    return row, (path, current, target)


def prepare(cam, apply=False, batch=1):
    cam = cam.resolve()
    store = _locate_store_dir(cam)
    plan = read(cam / "campaign_plan.json")
    profile = read(store / "store_profile.json")
    items = select(cam, batch, None)
    if (profile["store_name"] != "顺风顺水休闲洗浴" or plan["campaign_id"] != "v3test20"
            or [e["id"] for e in items] != list(BATCHES[batch][1])
            or [e["id"] for e in plan["episodes"] if e.get("pilot")] != ["ep_01", "ep_05"]):
        raise ValueError("请指定顺风顺水休闲洗浴 v3test20 的原企划")
    confirmed = {s["id"] for s in profile["selling_points"] if s.get("status") == "confirmed"}
    if not any(p.is_file() for p in (store / "shared_assets").glob("门头尾卡*.jpg")):
        raise ValueError("找不到预期的实拍门头尾卡")
    photos = {p["id"]: p["file"] for p in profile["photos"]}
    for pid in {pid for item in items for pid in item["photo_refs"]}:
        if not (store / "raw_photos" / photos[pid]).is_file():
            raise ValueError(f"缺少门店原图 {pid}")
    rows, changes = [], []
    # Windows 优先用仓库同盘的短路径。跨盘时 write_project_file 会写绝对路径。
    scratch = HERE.parent / "pipeline/_work"
    local = sys.platform == "win32" and store.drive == scratch.drive and scratch.is_dir()
    with TemporaryDirectory(dir=scratch if local else None) as work:
        tmp = Path(work).resolve()
        write_project_file(tmp, store, f"第{batch}批四条预演")
        save(tmp / "campaign_plan.json", plan)
        save(tmp / "brief.json", read(cam / "brief.json"))
        for item in items:
            row, change = preview(cam, tmp, item, confirmed, batch, apply)
            rows.append(row)
            if row["status"] == "ready":
                changes.append(change)

    waiting = gates.waiting(cam, "pilot")
    if not waiting and any(row["status"] == "create_batch" for row in rows):
        waiting = "create_batch"
    written = []
    if apply and not waiting:
        # 四集全部校验完才写入。只写 episode.json，保留所有原始模板和建批记录。
        with ExitStack() as locks:
            for path, _, _ in changes:
                locks.enter_context(episode(path.parent))
            for path, previous, _ in changes:
                ownership.check(path.parent, required=bool(ownership.mount()))
                check_empty(path)
                if read(path) != previous:
                    raise ValueError(f"预演期间剧本已变更 {path}")
            for path, _, target in changes:
                save(path, target)
                written.append(target["episode_id"])
    return {"waiting": waiting, "episodes": rows, "written": written}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument("--batch", type=int, choices=sorted(BATCHES), default=1)
    parser.add_argument("--apply", action="store_true", help="填入四条已建好的空剧本")
    args = parser.parse_args()
    try:
        report = prepare(args.campaign, args.apply, args.batch)
    except (OSError, ValueError, KeyError, TypeError, SystemExit) as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 6 if report["waiting"] else 0


if __name__ == "__main__":
    sys.exit(main())
