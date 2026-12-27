# -*- coding: utf-8 -*-
"""与渲染基准使用同一份快照 campaign，验证编译 jobs 1/2/4（每轮全新复制并删除 shots.json 强制重编）。"""
import argparse, json, pathlib, shutil, statistics, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

PIPELINE = r"E:\video\_sync\AI-video\pipeline"
sys.path.insert(0, PIPELINE)
import psutil


def _comp_one(ep_path_str, lock, out_list):
    from script_v2 import compile_ready
    t0 = time.time()
    ts0 = datetime.now().isoformat(timespec="milliseconds")
    res = compile_ready(pathlib.Path(ep_path_str))
    t1 = time.time()
    with lock:
        out_list.append({
            "ep_dir": ep_path_str, "start": ts0, "end": datetime.now().isoformat(timespec="milliseconds"),
            "wall_sec": round(t1 - t0, 3), "errors": res.get("errors") or [],
            "written": res.get("written"), "shots_json": res.get("shots_json"),
        })


def run_trial(snap_camp: pathlib.Path, work_dir: pathlib.Path, jobs: int):
    if work_dir.exists():
        shutil.rmtree(work_dir)
    dst_camp = work_dir / "campaign"
    shutil.copytree(snap_camp, dst_camp)
    ep_paths = sorted(str(p / "episode.json") for p in (dst_camp / "episodes").iterdir() if p.is_dir() and (p / "episode.json").is_file())
    for ep_p in ep_paths:
        sj = pathlib.Path(ep_p).parent / "05_ComfyUI工作流/shots.json"
        if sj.is_file():
            sj.unlink()

    # 预热一次 jobs=1 由外部做；此处只计时子进程内 ThreadPoolExecutor 编译墙钟
    cmd = [sys.executable, str(pathlib.Path(__file__).resolve()), "_worker",
           "--ep-paths", *ep_paths, "--jobs", str(jobs)]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    cpu_s, mem_u, avail_m = [], [], []
    psutil.cpu_percent(None)
    t0 = time.time()
    while proc.poll() is None:
        cpu_s.append(psutil.cpu_percent(None))
        vm = psutil.virtual_memory()
        mem_u.append(vm.used / 1024 ** 3)
        avail_m.append(vm.available / 1024 ** 3)
        time.sleep(0.2)
    wall = time.time() - t0
    so, se = proc.communicate()
    lines = (so or "").strip().splitlines()
    jline = next((l for l in reversed(lines) if l.startswith("{")), None)
    if not jline:
        raise RuntimeError(f"compile worker 无 JSON 输出 rc={proc.returncode}: {so[-500:]} {se[-500:]}")
    inner = json.loads(jline)
    eps = inner["episodes"]
    for e in eps:
        assert not e["errors"], f"编译错误: {e}"
        assert e["shots_json"] and pathlib.Path(e["shots_json"]).is_file(), f"未写出 shots.json: {e}"
        assert str(work_dir) in e["shots_json"], f"shots.json 不在隔离目录: {e}"
    shutil.rmtree(work_dir)
    return {
        "jobs": jobs, "wall_inner_sec": round(inner["wall_sec"], 3), "wall_outer_sec": round(wall, 3),
        "sum_ep_sec": round(sum(e["wall_sec"] for e in eps), 3),
        "ep_sec": [e["wall_sec"] for e in sorted(eps, key=lambda x: x["ep_dir"])],
        "cpu_mean_pct": round(statistics.mean(cpu_s), 1) if cpu_s else None,
        "cpu_peak_pct": round(max(cpu_s), 1) if cpu_s else None,
        "mem_used_peak_gb": round(max(mem_u), 2) if mem_u else None,
        "avail_mem_min_gb": round(min(avail_m), 2) if avail_m else None,
        "gpu_util_max_pct": None,
    }


def worker_main(ep_paths, jobs):
    t0 = time.time()
    lock, out = threading.Lock(), []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(lambda p: _comp_one(p, lock, out), ep_paths))
    print(json.dumps({"wall_sec": round(time.time() - t0, 3), "episodes": out}))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", nargs="?", default="run")
    ap.add_argument("--ep-paths", nargs="*")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--snap", type=pathlib.Path)
    ap.add_argument("--out", type=pathlib.Path)
    ap.add_argument("--rounds", type=int, default=3)
    a = ap.parse_args()
    if a.mode == "_worker":
        worker_main(a.ep_paths, a.jobs)
        return
    snap_camp = (a.snap / "campaign").resolve()
    a.out.mkdir(parents=True, exist_ok=True)
    warm = run_trial(snap_camp, a.out / "warmup", 1)
    print(f"[compile-bench] warmup inner={warm['wall_inner_sec']}s", flush=True)
    raw = []
    for j in (1, 2, 4):
        for r in range(1, a.rounds + 1):
            rec = run_trial(snap_camp, a.out / f"c_j{j}_r{r}", j)
            raw.append(rec)
            print(f"[compile-bench] j={j} r={r} inner={rec['wall_inner_sec']}s outer={rec['wall_outer_sec']}s ep={rec['ep_sec']} cpu_pk={rec['cpu_peak_pct']}% mem_pk={rec['mem_used_peak_gb']}GB", flush=True)
    summary = {}
    base = statistics.median(x["wall_inner_sec"] for x in raw if x["jobs"] == 1)
    for j in (1, 2, 4):
        sub = [x for x in raw if x["jobs"] == j]
        med = statistics.median(x["wall_inner_sec"] for x in sub)
        summary[str(j)] = {
            "rounds_inner_sec": [x["wall_inner_sec"] for x in sub],
            "rounds_outer_sec": [x["wall_outer_sec"] for x in sub],
            "median_inner_sec": round(med, 3),
            "median_outer_sec": round(statistics.median(x["wall_outer_sec"] for x in sub), 3),
            "speedup_vs_jobs1": round(base / med, 3),
            "savings_pct_vs_jobs1": round((base - med) / base * 100, 2),
            "cpu_peak_pct_max": max(x["cpu_peak_pct"] for x in sub),
            "mem_used_peak_gb_max": max(x["mem_used_peak_gb"] for x in sub),
            "avail_mem_min_gb_min": min(x["avail_mem_min_gb"] for x in sub),
        }
    res = {
        "tested_at": datetime.now().isoformat(timespec="seconds"),
        "hardware_note": "WIN-3080：i7-12700F / 31.8GB RAM / RTX 3080 12GB（非64GB设定主机），编译为纯CPU阶段、GPU空闲",
        "method": "与渲染基准同一快照，每轮全新复制 campaign 并删除 shots.json 强制 compile_episode + preflight，ThreadPoolExecutor(max_workers=jobs)，预热1轮不计入，各档位3轮取中位",
        "summary": summary, "raw": raw,
    }
    (a.out / "bench_compile_summary_20261227.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1), flush=True)
    print("[compile-bench] ALL_DONE", flush=True)


if __name__ == "__main__":
    main()
