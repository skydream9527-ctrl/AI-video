# -*- coding: utf-8 -*-
"""第二批 4 集 FFmpeg 渲染 jobs 1/2/4 真实对照基准（隔离快照、禁用缓存复用）。

子命令：
  snapshot --camp <正式战役目录> --snap <快照目录> --episodes ep_07 ep_08 ep_09 ep_10
  run      --snap <快照目录> --out <结果目录> --jobs 1 2 4 --rounds 3
"""
import argparse, hashlib, json, os, pathlib, shutil, statistics, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

PIPELINE = r"E:\video\_sync\AI-video\pipeline"
sys.path.insert(0, PIPELINE)

import psutil

NV_SMI = "nvidia-smi"


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def ignore_copy(src, names):
    s = pathlib.Path(src)
    skipped = []
    for n in names:
        if n in ("render", "07_交付", "runs", "__pycache__"):
            p = s / n
            if p.is_dir():
                skipped.append(n)
    return skipped


def find_ep_dir(camp: pathlib.Path, eid: str):
    for d in (camp / "episodes").iterdir():
        if d.is_dir() and d.name.startswith(eid + "_"):
            return d
    raise FileNotFoundError(f"episode {eid} not found in {camp}")


def do_snapshot(camp: pathlib.Path, snap: pathlib.Path, episode_ids):
    import editing
    import store_locator

    if snap.exists():
        shutil.rmtree(snap)
    camp_out = snap / "campaign"
    ep_out_root = camp_out / "episodes"
    ep_out_root.mkdir(parents=True)
    store_dir = None
    for eid in episode_ids:
        src_ep = find_ep_dir(camp, eid)
        store_dir = store_locator.require_store_dir(src_ep)
        dst_ep = ep_out_root / src_ep.name
        shutil.copytree(src_ep, dst_ep, ignore=ignore_copy)
    assert store_dir is not None and (store_dir / "store_profile.json").is_file()
    (camp_out / "project.json").write_text(json.dumps({
        "schema": "ai-video-project/v1",
        "title": "render-parallel-benchmark-snapshot",
        "store_ref": str(store_dir),
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    manifest = {"created_at": datetime.now().isoformat(timespec="seconds"), "store_ref": str(store_dir), "episodes": {}}
    for eid in episode_ids:
        dst_ep = next(ep_out_root.glob(eid + "_*"))
        # 在快照内重建 timeline/edit_plan/inputs（不渲染成片），确保 assets 指向快照内而非原生产目录
        tl_old = dst_ep / "06_剪映工程/timeline.json"
        if tl_old.exists():
            tl_old.unlink()
        prep = editing.prepare(dst_ep)
        if prep.get("ready") or prep.get("error"):
            raise RuntimeError(f"{eid} prepare 未就绪: {prep}")
        manifest["episodes"][eid] = {
            "dir": dst_ep.name,
            "inputs_sha": sha256_file(dst_ep / "06_剪映工程/inputs.json"),
            "timeline_sha": sha256_file(dst_ep / "06_剪映工程/timeline.json"),
            "edit_plan_sha": sha256_file(dst_ep / "06_剪映工程/edit_plan.json"),
            "delivery_status": "not_delivered_in_snapshot",
        }
    (snap / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"snapshot": str(snap), "episodes": manifest["episodes"]}, ensure_ascii=False, indent=1), flush=True)


def _worker_render(ep_dir_str, jobs_lock_list):
    from production_guard import episode as episode_lock
    from render_ffmpeg import produce

    ep_dir = pathlib.Path(ep_dir_str)
    t0 = time.time()
    ts0 = datetime.now().isoformat(timespec="milliseconds")
    with episode_lock(ep_dir):
        res = produce(ep_dir, reuse=False)
    t1 = time.time()
    ts1 = datetime.now().isoformat(timespec="milliseconds")
    fv_path = ep_dir / "06_剪映工程/render/final_verify.json"
    fv = json.loads(fv_path.read_text(encoding="utf-8")) if fv_path.is_file() else {}
    rj_path = ep_dir / "06_剪映工程/render/render.json"
    final_mp4 = ep_dir / "06_剪映工程/render/final.mp4"
    info = {
        "ep_dir": str(ep_dir),
        "start": ts0,
        "end": ts1,
        "wall_sec": round(t1 - t0, 3),
        "waiting": res.get("waiting"),
        "error": res.get("error"),
        "final_mp4_exists": final_mp4.is_file(),
        "final_mp4_sha256": sha256_file(final_mp4) if final_mp4.is_file() else None,
        "final_mp4_mtime_after_start": final_mp4.stat().st_mtime >= (t0 - 1) if final_mp4.is_file() else False,
        "render_json_sha256": sha256_file(rj_path) if rj_path.is_file() else None,
        "verify_verdict": fv.get("verdict"),
        "duration_sec": (fv.get("info") or {}).get("duration"),
    }
    with jobs_lock_list[0]:
        jobs_lock_list[1].append(info)
    return info


def do_runner(work_ep_root: pathlib.Path, jobs: int, result_json: pathlib.Path):
    from production_guard import episode as episode_lock  # noqa: F401 (import check)

    ep_dirs = sorted(str(p) for p in work_ep_root.iterdir() if p.is_dir())
    lock = threading.Lock()
    out_list = []
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(lambda d: _worker_render(d, (lock, out_list)), ep_dirs))
    wall = time.time() - t0
    result_json.write_text(json.dumps({"wall_sec": round(wall, 3), "episodes": out_list}, ensure_ascii=False, indent=1), encoding="utf-8")


def gpu_sample():
    try:
        out = subprocess.check_output(
            [NV_SMI, "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL, timeout=3,
        ).decode().strip()
        a, b = [x.strip() for x in out.splitlines()[0].split(",")]
        return float(a), float(b)
    except Exception:
        return None, None


def run_one_trial(snap_camp: pathlib.Path, run_dir: pathlib.Path, jobs: int, round_idx: int):
    if run_dir.exists():
        raise RuntimeError(f"run_dir 已存在，拒绝覆盖或批量删除: {run_dir}")
    dst_camp = run_dir / "campaign"
    shutil.copytree(snap_camp, dst_camp)
    # 二次保险：删除任何可能携带的 render 输出与交付目录
    for ep in (dst_camp / "episodes").iterdir():
        for sub in ("render",):
            p = ep / "06_剪映工程" / sub
            if p.exists():
                shutil.rmtree(p)
        d7 = ep / "07_交付"
        if d7.exists():
            shutil.rmtree(d7)
        # 清除上一轮残留的 export receipt
        ve = ep / "06_剪映工程" / "verified_export.json"
        if ve.exists():
            ve.unlink()

    result_json = run_dir / "runner_result.json"
    log_path = run_dir / "runner.log"
    t_start = time.time()
    ts_start = datetime.now().isoformat(timespec="seconds")
    dio0 = psutil.disk_io_counters()

    cmd = [sys.executable, str(pathlib.Path(__file__).resolve()), "_runner",
           "--work-ep-root", str(dst_camp / "episodes"), "--jobs", str(jobs), "--result-json", str(result_json)]
    ffmpeg_exe = r"C:\Users\Zz\AppData\Local\AIVideoTools\ffmpeg\bin\ffmpeg.exe"
    env = dict(os.environ)
    env["FFMPEG"] = ffmpeg_exe
    env["PATH"] = os.path.dirname(ffmpeg_exe) + r";C:\Windows\System32;C:\Windows"
    env["PYTHONUTF8"] = "1"
    with open(log_path, "w", encoding="utf-8", errors="replace") as lf:
        proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, cwd=r"E:\video\_sync\AI-video", env=env)

    cpu_samples = []
    mem_used_gb = []
    avail_mem_gb = []
    tree_rss_gb = []
    gpu_utils, gpu_mems = [], []
    psutil.cpu_percent(interval=None)
    last_gpu = 0.0
    while proc.poll() is None:
        cpu_samples.append(psutil.cpu_percent(interval=None))
        vm = psutil.virtual_memory()
        mem_used_gb.append(vm.used / (1024 ** 3))
        avail_mem_gb.append(vm.available / (1024 ** 3))
        try:
            ps_proc = psutil.Process(proc.pid)
            procs = [ps_proc] + ps_proc.children(recursive=True)
            rss = 0
            for p in procs:
                try:
                    rss += p.memory_info().rss
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            tree_rss_gb.append(rss / (1024 ** 3))
        except psutil.NoSuchProcess:
            pass
        if time.time() - last_gpu >= 1.0:
            gu, gm = gpu_sample()
            if gu is not None:
                gpu_utils.append(gu)
                gpu_mems.append(gm)
            last_gpu = time.time()
        time.sleep(0.25)
    wall_outer = time.time() - t_start
    dio1 = psutil.disk_io_counters()

    if not result_json.is_file():
        raise RuntimeError(f"runner 未产出结果文件，退出码 {proc.returncode}，日志 {log_path}")
    inner = json.loads(result_json.read_text(encoding="utf-8"))
    eps = sorted(inner["episodes"], key=lambda e: e["ep_dir"])
    for e in eps:
        assert e["error"] is None, f"渲染出错: {e}"
        assert e["verify_verdict"] == "PASS", f"验收未过: {e}"
        assert e["final_mp4_exists"] and e["final_mp4_mtime_after_start"], f"未生成新成片: {e}"
        assert e["final_mp4_sha256"] is not None
        assert str(run_dir) in e["ep_dir"] or str(run_dir.resolve()) in str(pathlib.Path(e["ep_dir"]).resolve()), "输出未指向隔离目录"

    return {
        "jobs": jobs,
        "round": round_idx,
        "start": ts_start,
        "wall_outer_sec": round(wall_outer, 3),
        "wall_inner_sec": inner["wall_sec"],
        "sum_ep_wall_sec": round(sum(e["wall_sec"] for e in eps), 3),
        "episodes": [{k: e[k] for k in ("start", "end", "wall_sec", "final_mp4_sha256", "verify_verdict", "duration_sec")} for e in eps],
        "ep_names": [pathlib.Path(e["ep_dir"]).name[:5] for e in eps],
        "cpu_mean_pct": round(statistics.mean(cpu_samples), 1) if cpu_samples else None,
        "cpu_peak_pct": round(max(cpu_samples), 1) if cpu_samples else None,
        "mem_used_peak_gb": round(max(mem_used_gb), 2) if mem_used_gb else None,
        "avail_mem_min_gb": round(min(avail_mem_gb), 2) if avail_mem_gb else None,
        "tree_rss_peak_gb": round(max(tree_rss_gb), 2) if tree_rss_gb else None,
        "gpu_util_max_pct": max(gpu_utils) if gpu_utils else None,
        "gpu_mem_max_mb": max(gpu_mems) if gpu_mems else None,
        "disk_read_mb": round((dio1.read_bytes - dio0.read_bytes) / (1024 ** 2), 1) if dio0 and dio1 else None,
        "disk_write_mb": round((dio1.write_bytes - dio0.write_bytes) / (1024 ** 2), 1) if dio0 and dio1 else None,
        "sample_count": len(cpu_samples),
    }


def do_run(snap: pathlib.Path, out: pathlib.Path, jobs_list, rounds):
    out.mkdir(parents=True, exist_ok=True)
    snap_camp = (snap / "campaign").resolve()
    raw = []
    # 先跑 1 次 jobs=1 预热磁盘与文件缓存（计入预热，不计入中位数）
    warm_dir = out / "warmup_j1"
    print("[bench] warmup jobs=1 ...", flush=True)
    warm = run_one_trial(snap_camp, warm_dir, 1, 0)
    print(f"[bench] warmup done in {warm['wall_inner_sec']}s", flush=True)
    # 保留预热目录不删除（避免触发沙箱单回合删除阈值，E 盘空间充足）

    for j in jobs_list:
        for r in range(1, rounds + 1):
            rdir = out / f"runs_j{j}_r{r}"
            print(f"[bench] start jobs={j} round={r}", flush=True)
            rec = run_one_trial(snap_camp, rdir, j, r)
            raw.append(rec)
            # 保存本轮 runner 结果、日志与每集验收报告证据，再删除大体积媒体目录
            ev_dir = out / "evidence" / f"j{j}_r{r}"
            ev_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(rdir / "runner_result.json", ev_dir / "runner_result.json")
            if (rdir / "runner.log").is_file():
                shutil.copy2(rdir / "runner.log", ev_dir / "runner.log")
            for ep_sub in (rdir / "campaign" / "episodes").iterdir():
                fv_src = ep_sub / "06_剪映工程" / "render" / "final_verify.json"
                if fv_src.is_file():
                    shutil.copy2(fv_src, ev_dir / f"{ep_sub.name[:5]}_final_verify.json")
                rj_src = ep_sub / "06_剪映工程" / "render" / "render.json"
                if rj_src.is_file():
                    shutil.copy2(rj_src, ev_dir / f"{ep_sub.name[:5]}_render.json")
            (out / "raw_progress.json").write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"[bench] done jobs={j} round={r}: inner={rec['wall_inner_sec']}s outer={rec['wall_outer_sec']}s rss_peak={rec['tree_rss_peak_gb']}GB avail_min={rec['avail_mem_min_gb']}GB verify={[e['verify_verdict'] for e in rec['episodes']]}", flush=True)
            # 保留本轮完整目录与成片不删除，作为真实渲染与验收的原始证据

    summary = {}
    base_med = None
    # 以 jobs1 的中位墙钟（inner 与 outer 均记录，主口径 inner 纯渲染墙钟）
    for j in jobs_list:
        sub = [x for x in raw if x["jobs"] == j]
        meds = statistics.median(x["wall_inner_sec"] for x in sub)
        mout = statistics.median(x["wall_outer_sec"] for x in sub)
        if j == 1:
            base_med = meds
        summary[str(j)] = {
            "rounds_inner_wall_sec": [x["wall_inner_sec"] for x in sub],
            "rounds_outer_wall_sec": [x["wall_outer_sec"] for x in sub],
            "median_inner_wall_sec": round(meds, 3),
            "median_outer_wall_sec": round(mout, 3),
            "speedup_inner_vs_jobs1": round(base_med / meds, 3) if base_med else 1.0,
            "savings_pct_inner_vs_jobs1": round((base_med - meds) / base_med * 100, 2) if base_med else 0.0,
            "sum_ep_wall_sec_median": round(statistics.median(x["sum_ep_wall_sec"] for x in sub), 3),
            "cpu_mean_pct_median": round(statistics.median(x["cpu_mean_pct"] for x in sub if x["cpu_mean_pct"] is not None), 1),
            "cpu_peak_pct_max": max(x["cpu_peak_pct"] for x in sub if x["cpu_peak_pct"] is not None),
            "mem_used_peak_gb_max": max(x["mem_used_peak_gb"] for x in sub if x["mem_used_peak_gb"] is not None),
            "avail_mem_min_gb_min": min(x["avail_mem_min_gb"] for x in sub if x["avail_mem_min_gb"] is not None),
            "tree_rss_peak_gb_max": max(x["tree_rss_peak_gb"] for x in sub if x["tree_rss_peak_gb"] is not None),
            "gpu_util_max_pct": max(x["gpu_util_max_pct"] or 0 for x in sub),
            "verify_all_pass": all(all(e["verify_verdict"] == "PASS" for e in x["episodes"]) for x in sub),
            "per_ep_mean_sec": {},
        }
        names = sub[0]["ep_names"]
        for idx, name in enumerate(names):
            vals = [x["episodes"][idx]["wall_sec"] for x in sub]
            summary[str(j)]["per_ep_mean_sec"][name] = round(statistics.mean(vals), 2)

    # 跨档位 SHA256 一致性检查（同集在不同 jobs 档位下 final.mp4 sha256 是否完全一致）
    by_j_sha = {}
    for j in jobs_list:
        sub = [x for x in raw if x["jobs"] == j][0]
        by_j_sha[str(j)] = {name: e["final_mp4_sha256"] for name, e in zip(sub["ep_names"], sub["episodes"])}
    consistency = {}
    for name in summary[jobs_list[0]]["per_ep_mean_sec"]:
        vals = {j: by_j_sha[j][name] for j in by_j_sha}
        consistency[name] = {"shas": vals, "all_identical": len(set(vals.values())) == 1}

    report = {
        "tested_at": datetime.now().isoformat(timespec="seconds"),
        "snapshot_manifest": json.loads((snap / "manifest.json").read_text(encoding="utf-8")),
        "hardware_note": "本机为 i7-12700F / 32GB RAM / RTX 3080 12GB（非任务文档设定的 i9-14900KF / 64GB / 4090D），结论为 32GB/3080 实机口径",
        "method": "独立子进程 ThreadPoolExecutor(max_workers=jobs) 调 render_ffmpeg.produce(reuse=False)，每集独立 episode 锁，全新隔离目录，预热 1 轮不计入，各档位依次测试 rounds 轮取中位，输出 SHA256 跨档位比对",
        "summary": summary,
        "output_consistency": consistency,
        "raw": raw,
    }
    (out / "bench_render_summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1), flush=True)
    print("[bench] ALL_DONE", flush=True)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s1 = sub.add_parser("snapshot")
    s1.add_argument("--camp", type=pathlib.Path, required=True)
    s1.add_argument("--snap", type=pathlib.Path, required=True)
    s1.add_argument("--episodes", nargs="+", required=True)
    s2 = sub.add_parser("run")
    s2.add_argument("--snap", type=pathlib.Path, required=True)
    s2.add_argument("--out", type=pathlib.Path, required=True)
    s2.add_argument("--jobs", type=int, nargs="+", default=[1, 2, 4])
    s2.add_argument("--rounds", type=int, default=3)
    s3 = sub.add_parser("_runner")
    s3.add_argument("--work-ep-root", type=pathlib.Path, required=True)
    s3.add_argument("--jobs", type=int, required=True)
    s3.add_argument("--result-json", type=pathlib.Path, required=True)
    a = ap.parse_args()
    if a.cmd == "snapshot":
        do_snapshot(a.camp, a.snap, a.episodes)
    elif a.cmd == "run":
        do_run(a.snap, a.out, a.jobs, a.rounds)
    elif a.cmd == "_runner":
        do_runner(a.work_ep_root, a.jobs, a.result_json)


if __name__ == "__main__":
    main()
