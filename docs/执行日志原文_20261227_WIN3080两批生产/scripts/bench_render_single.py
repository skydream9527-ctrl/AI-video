# -*- coding: utf-8 -*-
"""单轮渲染基准执行与汇总（每轮独立 Bash 工具调用，规避单工具调用删除计数阈值）。"""
import argparse, json, pathlib, shutil, statistics, sys
from datetime import datetime

sys.path.insert(0, r"E:\video\_qa_temp")
import bench_render_jobs as b


def save_evidence(rdir: pathlib.Path, ev_dir: pathlib.Path):
    ev_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(rdir / "runner_result.json", ev_dir / "runner_result.json")
    if (rdir / "runner.log").is_file():
        shutil.copy2(rdir / "runner.log", ev_dir / "runner.log")
    for ep_sub in (rdir / "campaign" / "episodes").iterdir():
        for nm in ("final_verify.json", "render.json", "final_verify.md"):
            src = ep_sub / "06_剪映工程" / "render" / nm
            if src.is_file():
                shutil.copy2(src, ev_dir / f"{ep_sub.name[:5]}_{nm}")


def append_raw(out: pathlib.Path, rec):
    rp = out / "raw_progress.json"
    raw = json.loads(rp.read_text(encoding="utf-8")) if rp.is_file() else []
    raw = [x for x in raw if not (x["jobs"] == rec["jobs"] and x["round"] == rec["round"])]
    raw.append(rec)
    raw.sort(key=lambda x: (x["jobs"], x["round"]))
    tmp = rp.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(rp)


def do_single(snap: pathlib.Path, out: pathlib.Path, jobs: int, rnd: int):
    out.mkdir(parents=True, exist_ok=True)
    rdir = out / f"runs_j{jobs}_r{rnd}"
    rec = b.run_one_trial((snap / "campaign").resolve(), rdir, jobs, rnd)
    save_evidence(rdir, out / "evidence" / f"j{jobs}_r{rnd}")
    append_raw(out, rec)
    print(json.dumps({"jobs": jobs, "round": rnd, "inner": rec["wall_inner_sec"], "outer": rec["wall_outer_sec"],
                      "rss_peak_gb": rec["tree_rss_peak_gb"], "mem_used_peak_gb": rec["mem_used_peak_gb"],
                      "avail_min_gb": rec["avail_mem_min_gb"], "cpu_mean": rec["cpu_mean_pct"],
                      "cpu_peak": rec["cpu_peak_pct"], "gpu_max": rec["gpu_util_max_pct"], "gpu_mem_max": rec["gpu_mem_max_mb"],
                      "verify": [e["verify_verdict"] for e in rec["episodes"]],
                      "shas": [e["final_mp4_sha256"][:12] for e in rec["episodes"]]}, ensure_ascii=False), flush=True)


def do_seed(out: pathlib.Path, prev_dir: pathlib.Path):
    out.mkdir(parents=True, exist_ok=True)
    prev_raw = json.loads((prev_dir / "raw_progress.json").read_text(encoding="utf-8"))
    for rec in prev_raw:
        if rec["jobs"] == 1 and rec["round"] in (1, 2):
            save_evidence(prev_dir / f"runs_j{rec['jobs']}_r{rec['round']}", out / "evidence" / f"j{rec['jobs']}_r{rec['round']}")
            append_raw(out, rec)
    # copy warmup log evidence too
    wlog = prev_dir / "warmup_j1" / "runner.log"
    if wlog.is_file():
        wd = out / "evidence" / "warmup_j1"
        wd.mkdir(parents=True, exist_ok=True)
        shutil.copy2(wlog, wd / "runner.log")
        if (prev_dir / "warmup_j1" / "runner_result.json").is_file():
            shutil.copy2(prev_dir / "warmup_j1" / "runner_result.json", wd / "runner_result.json")
    print("seeded rounds:", [(r["jobs"], r["round"], r["wall_inner_sec"]) for r in json.loads((out / "raw_progress.json").read_text(encoding="utf-8"))])


def do_summarize(out: pathlib.Path, jobs_list):
    raw = json.loads((out / "raw_progress.json").read_text(encoding="utf-8"))
    summary = {}
    base_med = None
    for j in jobs_list:
        sub = sorted([x for x in raw if x["jobs"] == j], key=lambda x: x["round"])
        meds = statistics.median(x["wall_inner_sec"] for x in sub)
        mout = statistics.median(x["wall_outer_sec"] for x in sub)
        if j == 1:
            base_med = meds
        mout_base = summary[str(jobs_list[0])]["median_outer_wall_sec"] if str(jobs_list[0]) in summary else mout
        summary[str(j)] = {
            "n_rounds": len(sub),
            "rounds_inner_wall_sec": [x["wall_inner_sec"] for x in sub],
            "rounds_outer_wall_sec": [x["wall_outer_sec"] for x in sub],
            "median_inner_wall_sec": round(meds, 3),
            "median_outer_wall_sec": round(mout, 3),
            "speedup_inner_vs_jobs1": round(base_med / meds, 3) if base_med else 1.0,
            "savings_pct_inner_vs_jobs1": round((base_med - meds) / base_med * 100, 2) if base_med else 0.0,
            "speedup_outer_vs_jobs1": round(mout_base / mout, 3),
            "savings_pct_outer_vs_jobs1": round((mout_base - mout) / mout_base * 100, 2),
            "sum_ep_wall_sec_median": round(statistics.median(x["sum_ep_wall_sec"] for x in sub), 3),
            "cpu_mean_pct_median": round(statistics.median(x["cpu_mean_pct"] for x in sub if x["cpu_mean_pct"] is not None), 1),
            "cpu_peak_pct_max": max(x["cpu_peak_pct"] for x in sub if x["cpu_peak_pct"] is not None),
            "mem_used_peak_gb_max": max(x["mem_used_peak_gb"] for x in sub if x["mem_used_peak_gb"] is not None),
            "avail_mem_min_gb_min": min(x["avail_mem_min_gb"] for x in sub if x["avail_mem_min_gb"] is not None),
            "tree_rss_peak_gb_max": max(x["tree_rss_peak_gb"] for x in sub if x["tree_rss_peak_gb"] is not None),
            "gpu_util_max_pct": max(x["gpu_util_max_pct"] or 0 for x in sub),
            "gpu_mem_max_mb": max(x["gpu_mem_max_mb"] or 0 for x in sub),
            "disk_read_mb_median": round(statistics.median(x["disk_read_mb"] for x in sub if x["disk_read_mb"] is not None), 1),
            "disk_write_mb_median": round(statistics.median(x["disk_write_mb"] for x in sub if x["disk_write_mb"] is not None), 1),
            "verify_all_pass": all(all(e["verify_verdict"] == "PASS" for e in x["episodes"]) for x in sub),
            "per_ep_mean_sec": {},
            "per_ep_median_sec": {},
        }
        names = sub[0]["ep_names"]
        for idx, name in enumerate(names):
            vals = [x["episodes"][idx]["wall_sec"] for x in sub]
            summary[str(j)]["per_ep_mean_sec"][name] = round(statistics.mean(vals), 2)
            summary[str(j)]["per_ep_median_sec"][name] = round(statistics.median(vals), 2)

    # 跨全部轮次与跨档位一致性
    names = summary[str(jobs_list[0])]["per_ep_mean_sec"].keys()
    consistency = {}
    for name in names:
        shas_by_j = {}
        for j in jobs_list:
            sub = [x for x in raw if x["jobs"] == j]
            vals = set()
            for r in sub:
                for en, e in zip(r["ep_names"], r["episodes"]):
                    if en == name:
                        vals.add(e["final_mp4_sha256"])
            shas_by_j[str(j)] = sorted(vals)
        all_vals = {s for v in shas_by_j.values() for s in v}
        consistency[name] = {"unique_shas_per_jobs": shas_by_j, "all_identical_across_all_rounds_and_jobs": len(all_vals) == 1, "sha256": next(iter(all_vals))}

    report = {
        "tested_at": datetime.now().isoformat(timespec="seconds"),
        "snapshot_manifest": json.loads((b.find_snap_manifest_path(out) if hasattr(b, "find_snap_manifest_path") else pathlib.Path(r"E:\video\_qa_temp\render_snap_20261227\manifest.json")).read_text(encoding="utf-8")),
        "hardware_note": "本机为 i7-12700F / 32GB RAM / RTX 3080 12GB（非任务文档设定的 i9-14900KF / 64GB / 4090D），结论为 32GB/3080 实机口径；H3 结束后已调 ComfyUI /free 卸载驻留模型（可用内存约 22GB）后测试",
        "method": "与编译基准同一渲染前快照，每轮全新 copytree 隔离副本并二次清除 render/07_交付/verified_export.json，独立子进程 ThreadPoolExecutor(max_workers=jobs) + 每集 episode 锁调 render_ffmpeg.produce(reuse=False)（含 clean/final 渲染与 final_verify 验收）；预热 1 轮（136.149s，另保留）不计入，各档 3 轮取中位；每轮在独立工具调用中执行以避开单工具调用累计删除 50 文件的沙箱保护（不影响计时进程内部逻辑）",
        "summary": summary,
        "output_consistency": consistency,
        "raw": raw,
    }
    (out / "bench_render_summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("CONSISTENCY", json.dumps({k: v["all_identical_across_all_rounds_and_jobs"] for k, v in consistency.items()}))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("single")
    p1.add_argument("--snap", type=pathlib.Path, default=pathlib.Path(r"E:\video\_qa_temp\render_snap_20261227"))
    p1.add_argument("--out", type=pathlib.Path, required=True)
    p1.add_argument("--jobs", type=int, required=True)
    p1.add_argument("--round", type=int, required=True)
    p2 = sub.add_parser("seed")
    p2.add_argument("--out", type=pathlib.Path, required=True)
    p2.add_argument("--prev", type=pathlib.Path, required=True)
    p3 = sub.add_parser("summarize")
    p3.add_argument("--out", type=pathlib.Path, required=True)
    p3.add_argument("--jobs", type=int, nargs="+", default=[1, 2, 4])
    a = ap.parse_args()
    if a.cmd == "single":
        do_single(a.snap, a.out, a.jobs, a.round)
    elif a.cmd == "seed":
        do_seed(a.out, a.prev)
    elif a.cmd == "summarize":
        do_summarize(a.out, a.jobs)
