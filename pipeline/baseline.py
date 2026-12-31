#!/usr/bin/env python3
"""
baseline.py — 回归样片（如 T01）的基线采集与对比。只读项目产物，不改任何生产数据。

  capture <项目目录> [--out baseline.json] [--force]
      汇总 state.json / shots.json 出处 / runs/*/run.json / fast ASR / edit_plan.json，
      写 <项目>/baseline.json（已存在需 --force，旧文件备份为 baseline_<ts>.bak.json）。
  compare <项目目录> [--baseline baseline.json]
      以当前产物现采一份，与基线逐项对比；有回退（基线通过的镜头现在失败、字幕重叠 > 0、
      最近一次 run 非 success）退出码 1，否则 0。只打印差异，不写文件。

用途：改了工作流之后用单条模式跑 T01，再 compare，判断有没有把以前能过的东西弄坏。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

import rules
from shot_spec import fast_stem
import state as ledger

SCHEMA = "ai-video-baseline/v1"
SHOTS_REL = Path("05_ComfyUI工作流") / "shots.json"
RUNS_REL = Path("05_ComfyUI工作流") / "runs"
QA_REL = Path("03_分镜") / "qa"
PLAN_REL = Path("06_剪映工程") / "edit_plan.json"
DURATION_TOLERANCE = 0.5  # 秒；快切时长漂移超过这个值记为差异（不算回退）
RUN_OK = "success"  # runlog.finish 的正常结束状态


def _read_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"[baseline] 读不了 {path}: {exc}") from exc
    return data if isinstance(data, dict) else None


def _latest_run(project: Path) -> dict | None:
    runs = sorted((project / RUNS_REL).glob("*/run.json"))
    return _read_json(runs[-1]) if runs else None


def _shot_summary(h3: dict, asr: dict | None) -> dict:
    attempts = h3.get("attempts") or []
    return {
        "status": h3.get("status", "pending"),
        "attempts": len([a for a in attempts if not a.get("legacy")]),
        "seeds": [a.get("seed") for a in attempts if not a.get("legacy")],
        "selected_seed": h3.get("selected_seed"),
        "boost": bool(h3.get("boost")),
        "fast_duration": asr.get("duration") if asr else None,
        "fast_verdict": asr.get("verdict") if asr else None,
    }


def _timeline_summary(plan: dict | None) -> dict | None:
    if plan is None:
        return None
    errors, _ = rules.run("timeline", plan)
    return {
        "subtitles": len(plan.get("subtitles") or []),
        "overlaps": len(errors),
        "overlap_messages": errors,
        "adjustments": len(plan.get("subtitle_adjustments") or []),
        "total": plan.get("total"),
    }


def collect(project: Path) -> dict:
    """从项目产物汇总出一份基线快照（不写文件）。"""
    shots_data = _read_json(project / SHOTS_REL)
    if shots_data is None:
        raise SystemExit(f"[baseline] 没有 {project / SHOTS_REL}，先 compile 再采基线")
    episode_id = shots_data.get("episode_id") or project.name
    st = ledger.load(project / "state.json", episode_id)
    shots = {}
    for idx, shot in enumerate(shots_data.get("shots") or [], start=1):
        sid = shot.get("id") or f"shot_{idx:02d}"
        if shot.get("broll"):
            from photo_motion import current
            shots[sid] = {**_shot_summary({}, None), "source": "broll", "fast_duration": shot["seconds"],
                          "status": "passed" if current(project, shot, st) else "pending"}
            continue
        asr = _read_json(project / QA_REL / (fast_stem(shot, idx) + ".asr.json"))
        shots[sid] = _shot_summary(ledger.h3_of(st, sid), asr)
    run = _latest_run(project)
    return {
        "schema": SCHEMA,
        "project": project.name,
        "captured_at": datetime.now().isoformat(timespec="seconds"),
        "machine": run.get("machine") if run else None,
        "commit": run.get("commit") if run else None,
        "compiled_from": shots_data.get("compiled_from"),
        "shots": shots,
        "timeline": _timeline_summary(_read_json(project / PLAN_REL)),
        "run": ({"run_id": run.get("run_id"), "status": run.get("status"),
                 "elapsed_sec": run.get("elapsed_sec")} if run else None),
    }


def capture(project: Path, out: Path, force: bool = False) -> Path:
    if out.exists() and not force:
        raise SystemExit(f"[baseline] {out} 已存在；确认要覆盖请加 --force")
    snapshot = collect(project)
    if out.exists():
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        shutil.copy2(out, out.with_name(f"{out.stem}_{stamp}.bak.json"))
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(out)
    return out


def _compare_shot(sid: str, old: dict | None, new: dict | None) -> tuple[list[str], list[str]]:
    if new is None:
        return [f"{sid}: 镜头在当前 shots.json 里消失了"], []
    if old is None:
        return [], [f"{sid}: 基线里没有这个镜头（新增）"]
    regressions: list[str] = []
    diffs: list[str] = []
    if old["status"] == "passed" and new["status"] != "passed":
        regressions.append(f"{sid}: 基线通过，现在 {new['status']}")
    if old.get("fast_verdict") == "pass" and new.get("fast_verdict") not in (None, "pass"):
        regressions.append(f"{sid}: 快切 ASR 基线 pass，现在 {new['fast_verdict']}")
    if new["attempts"] > old["attempts"]:
        diffs.append(f"{sid}: 尝试次数 {old['attempts']} → {new['attempts']}")
    if new["boost"] != old["boost"]:
        diffs.append(f"{sid}: boost {old['boost']} → {new['boost']}")
    od, nd = old.get("fast_duration"), new.get("fast_duration")
    if od is not None and nd is not None and abs(nd - od) > DURATION_TOLERANCE:
        diffs.append(f"{sid}: 快切时长 {od:.2f}s → {nd:.2f}s")
    return regressions, diffs


def _compare_timeline(old: dict | None, new: dict | None) -> tuple[list[str], list[str]]:
    if new is None:
        return ([], ["时间线: 当前没有 edit_plan.json"]) if old is None else (
            ["时间线: 基线有 edit_plan.json，现在没有"], [])
    regressions = [f"时间线: 字幕重叠 {new['overlaps']} 处 — {m}" for m in new["overlap_messages"]]
    diffs: list[str] = []
    if old is not None:
        for key in ("subtitles", "adjustments"):
            if new[key] != old[key]:
                diffs.append(f"时间线: {key} {old[key]} → {new[key]}")
        if old.get("total") is not None and new.get("total") is not None \
                and abs(new["total"] - old["total"]) > DURATION_TOLERANCE:
            diffs.append(f"时间线: 总长 {old['total']:.2f}s → {new['total']:.2f}s")
    return regressions, diffs


def compare(baseline: dict, current: dict) -> tuple[list[str], list[str]]:
    """返回 (regressions, diffs)。regressions 非空即视为回归失败。"""
    regressions: list[str] = []
    diffs: list[str] = []
    old_shots, new_shots = baseline.get("shots") or {}, current.get("shots") or {}
    for sid in sorted(set(old_shots) | set(new_shots)):
        r, d = _compare_shot(sid, old_shots.get(sid), new_shots.get(sid))
        regressions += r
        diffs += d
    r, d = _compare_timeline(baseline.get("timeline"), current.get("timeline"))
    regressions += r
    diffs += d
    run = current.get("run")
    if run and run.get("status") != RUN_OK:
        regressions.append(f"run: 最近一次 {run.get('run_id')} 状态 {run.get('status')}")
    old_run = baseline.get("run") or {}
    if (run and old_run.get("elapsed_sec") is not None and run.get("elapsed_sec") is not None
            and old_run["elapsed_sec"] != run["elapsed_sec"]):
        diffs.append(f"run: 耗时 {old_run['elapsed_sec']}s → {run['elapsed_sec']}s")
    return regressions, diffs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    cap = sub.add_parser("capture")
    cap.add_argument("project", type=Path)
    cap.add_argument("--out", type=Path)
    cap.add_argument("--force", action="store_true")
    cmp_ = sub.add_parser("compare")
    cmp_.add_argument("project", type=Path)
    cmp_.add_argument("--baseline", type=Path)
    args = ap.parse_args(argv)
    project = args.project.resolve()
    if args.cmd == "capture":
        out = capture(project, (args.out or project / "baseline.json").resolve(), args.force)
        print(f"[baseline] 已写 {out}")
        return 0
    base_path = (args.baseline or project / "baseline.json").resolve()
    baseline = _read_json(base_path)
    if baseline is None:
        raise SystemExit(f"[baseline] 没有基线 {base_path}，先 capture")
    regressions, diffs = compare(baseline, collect(project))
    for line in regressions:
        print(f"[回退] {line}")
    for line in diffs:
        print(f"[差异] {line}")
    print(f"[baseline] 回退 {len(regressions)} 项，差异 {len(diffs)} 项")
    return 1 if regressions else 0


if __name__ == "__main__":
    sys.exit(main())
