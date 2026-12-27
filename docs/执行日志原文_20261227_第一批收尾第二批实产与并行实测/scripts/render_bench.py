"""WIN-4090D FFmpeg 渲染并发对照：同一份渲染前快照，jobs 1/2(/4)，真实执行渲染并验收。"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

BASE = r"E:\video\pipeline\_work\perf_20261226"
PRISTINE = os.path.join(BASE, "render_pristine")
REPO = r"E:\video"
EPS = ["ep_07", "ep_08", "ep_09", "ep_10"]
JOBS = [int(x) for x in (sys.argv[1].split(",") if len(sys.argv) > 1 else ["1", "2"])]


def ep_dir(root, eid):
    return os.path.join(root, "episodes", [x for x in os.listdir(os.path.join(root, "episodes"))
                                          if x.startswith(eid + "_")][0])


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.isfile(p) else None


def inspect(case):
    out = {"finals": {}, "verify": {}, "render_receipt": {}, "timeline_paths_ok": {}}
    for e in EPS:
        d = ep_dir(case, e)
        render = os.path.join(d, "06_剪映工程", "render")
        out["finals"][e] = sha(os.path.join(render, "final.mp4"))
        md = os.path.join(render, "final_verify.md")
        out["verify"][e] = ("PASS" if "验收：PASS" in open(md, encoding="utf-8").read()
                            else "OTHER") if os.path.isfile(md) else "MISSING"
        rr = os.path.join(render, "render.json")
        out["render_receipt"][e] = (json.load(open(rr, encoding="utf-8")).get("renderer")
                                    if os.path.isfile(rr) else None)
        tl = os.path.join(d, "06_剪映工程", "timeline.json")
        if os.path.isfile(tl):
            data = json.load(open(tl, encoding="utf-8"))
            paths = [v["path"] for v in data.get("assets", {}).values()]
            out["timeline_paths_ok"][e] = all(p.lower().startswith(case.lower()) for p in paths)
        else:
            out["timeline_paths_ok"][e] = False
    return out


rows = []
for jobs in JOBS:
    case = os.path.join(BASE, "case_r%d" % jobs)
    if os.path.exists(case):
        shutil.rmtree(case)
    shutil.copytree(PRISTINE, case)
    t = time.perf_counter()
    p = subprocess.run([sys.executable, "pipeline/aiv.py", "resume", case, "--batch", "2",
                        "--stage", "edit", "--jobs", str(jobs)],
                       cwd=REPO, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    wall = time.perf_counter() - t
    try:
        s = p.stdout[p.stdout.find("{"):p.stdout.rfind("}") + 1]
        out = json.loads(s)
    except Exception:
        out = {"parse_error": p.stdout[-800:]}
    info = inspect(case)
    rows.append({"jobs": jobs, "wall_sec": round(wall, 3), "exit_code": p.returncode,
                 "tool_exit_code": out.get("exit_code"), "tool_result": out,
                 "stderr_tail": p.stderr[-600:], **info})
    print("jobs=%d wall=%.2fs tool=%s finals=%s verify=%s renderer=%s paths_ok=%s" %
          (jobs, wall, out.get("exit_code"),
           {e: bool(v) for e, v in info["finals"].items()}, info["verify"],
           info["render_receipt"], info["timeline_paths_ok"]), flush=True)

ref = rows[0]["finals"]
for r in rows:
    r["identical_to_serial"] = r["finals"] == ref
    r["all_rendered"] = all(r["finals"].values()) and all(v == "PASS" for v in r["verify"].values()) \
        and all(v == "ffmpeg" for v in r["render_receipt"].values())
base = rows[0]["wall_sec"]
json.dump({"rows": rows,
           "speedup": {str(r["jobs"]): round(base / r["wall_sec"], 3) for r in rows},
           "saving_pct": {str(r["jobs"]): round((base - r["wall_sec"]) / base * 100, 2) for r in rows},
           "reference_finals": ref},
          open(os.path.join(BASE, "render_bench.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=2)
print("DONE", flush=True)
