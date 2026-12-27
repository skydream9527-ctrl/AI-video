import glob
import json
import os
BASE = r"E:\video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes"
for ep in ("ep_07", "ep_08", "ep_09", "ep_10"):
    d = glob.glob(os.path.join(BASE, ep + "_*"))[0]
    ps = glob.glob(os.path.join(d, "05_ComfyUI工作流", "runs", "*", "run.json"))
    for p in sorted(ps):
        j = json.load(open(p, encoding="utf-8"))
        print(ep, j["run_id"], j["started_at"], j["finished_at"], "elapsed", j["elapsed_sec"],
              "shots", len(j["shots"]), "speedup_pass",
              sum(1 for x in j["speedup"] if x.get("verdict") == "pass"), "/", len(j["speedup"]),
              "status", j["status"])
