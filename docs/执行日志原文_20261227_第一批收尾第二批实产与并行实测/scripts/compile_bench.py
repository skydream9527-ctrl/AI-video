"""WIN-4090D 编译并发对照：同一份编译前快照，jobs 1/2/4 各 3 轮，真实墙钟计时。"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

BASE = r"E:\video\pipeline\_work\perf_20261226"
SNAP = os.path.join(BASE, "compile_snapshot")
PRISTINE = os.path.join(BASE, "compile_pristine")
REPO = r"E:\video"
EPS = ["ep_07", "ep_08", "ep_09", "ep_10"]
COMPILED = ["05_ComfyUI工作流/shots.json", "02_剧情卡/story_cards.json", "审阅单.md"]


def ep_dir(root, eid):
    return os.path.join(root, "episodes", [x for x in os.listdir(os.path.join(root, "episodes"))
                                          if x.startswith(eid + "_")][0])


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.isfile(p) else None


def outputs(root):
    return {e: sha(os.path.join(ep_dir(root, e), "05_ComfyUI工作流", "shots.json")) for e in EPS}


if os.path.exists(PRISTINE):
    shutil.rmtree(PRISTINE)
shutil.copytree(SNAP, PRISTINE)
for e in EPS:
    for rel in COMPILED:
        p = os.path.join(ep_dir(PRISTINE, e), rel)
        if os.path.isfile(p):
            os.remove(p)
print("pristine outputs (should be all None):", outputs(PRISTINE), flush=True)

rows = []
for jobs in (1, 2, 4):
    for k in range(3):
        case = os.path.join(BASE, "case_c%d_r%d" % (jobs, k))
        if os.path.exists(case):
            shutil.rmtree(case)
        shutil.copytree(PRISTINE, case)
        t = time.perf_counter()
        p = subprocess.run([sys.executable, "pipeline/aiv.py", "run", case, "--batch", "2",
                            "--stage", "compile", "--jobs", str(jobs)],
                           cwd=REPO, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        wall = time.perf_counter() - t
        try:
            out = json.loads(p.stdout[p.stdout.find("{"):p.stdout.rfind("}") + 1])
        except Exception:
            out = {"parse_error": p.stdout[-500:]}
        h = outputs(case)
        errs = {e: r.get("errors") for e, r in out.get("episodes", {}).items()}
        rows.append({"jobs": jobs, "run": k, "wall_sec": round(wall, 3),
                     "exit_code": p.returncode, "tool_exit_code": out.get("exit_code"),
                     "errors": errs, "outputs": h,
                     "stderr": p.stderr[-300:]})
        print("jobs=%d run=%d wall=%.3fs tool=%s errors=%s" %
              (jobs, k, wall, out.get("exit_code"), errs), flush=True)

ref = rows[0]["outputs"]
for r in rows:
    r["identical_to_serial"] = r["outputs"] == ref
summary = {}
for jobs in (1, 2, 4):
    xs = sorted(r["wall_sec"] for r in rows if r["jobs"] == jobs)
    summary[str(jobs)] = {"median_sec": xs[1], "runs": xs}
json.dump({"rows": rows, "summary": summary,
           "speedup": {str(j): summary["1"]["median_sec"] / summary[str(j)]["median_sec"]
                       for j in (2, 4)},
           "saving_pct": {str(j): (summary["1"]["median_sec"] - summary[str(j)]["median_sec"])
                          / summary["1"]["median_sec"] * 100 for j in (2, 4)},
           "reference_outputs": ref},
          open(os.path.join(BASE, "compile_bench.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=2)
print("DONE", json.dumps(summary, ensure_ascii=False), flush=True)
