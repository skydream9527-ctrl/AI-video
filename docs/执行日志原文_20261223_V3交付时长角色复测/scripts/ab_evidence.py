# -*- coding: utf-8 -*-
"""A/B 证据：工作流实际加载的底图、种子、denoise、模型、候选与拼图归档。"""
import json
import shutil
from pathlib import Path

ROOT = Path(r"D:\video")
ACC = ROOT / "pipeline" / "_work" / "accept_20261223_103358"
EP = (ACC / "lab" / "stores" / "顺风顺水休闲洗浴" / "campaigns" / "v3test20" /
      "episodes" / "ep_01_七十分钟，够不够把一天泡掉")
CAND = EP / "02_剧情卡" / "候选" / "shot_01"
OUT = ACC / "reports" / "角色对照" / "ab"
GROUPS = {"A": "1c0700843261e565dacced66a066447f0fd3cd64b5bd90ae27de5780816f0b9d",
          "B": "f09e65bcca211a972e1f7732c1ca2d8d5d6a1364b372cfcce24b67a3a369b17a"}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    report = {}
    for g, key in GROUPS.items():
        d = CAND / key
        entry = {"key": key, "dir": str(d), "candidates": []}
        for name in ("01", "02"):
            wf = json.loads((d / (name + ".json")).read_text(encoding="utf-8"))
            loads = [v["inputs"].get("image") for v in wf.values() if v.get("class_type") == "LoadImage"]
            samplers = [v["inputs"] for v in wf.values() if v.get("class_type") == "KSampler"]
            unets = [v["inputs"] for v in wf.values() if v.get("class_type") == "UNETLoader"]
            entry["candidates"].append({
                "file": name + ".jpg",
                "sha256": __import__("hashlib").sha256((d / (name + ".jpg")).read_bytes()).hexdigest(),
                "load_image": loads,
                "sampler": samplers,
                "unet": unets,
            })
            shutil.copy2(d / (name + ".jpg"), OUT / ("%s_%s.jpg" % (g, name)))
            shutil.copy2(d / (name + ".json"), OUT / ("%s_%s_workflow.json" % (g, name)))
        if (d / "sheet.jpg").is_file():
            shutil.copy2(d / "sheet.jpg", OUT / ("%s_sheet.jpg" % g))
        report[g] = entry
        print("== %s 组 ==" % g)
        for c in entry["candidates"]:
            print("  %s sha=%s" % (c["file"], c["sha256"][:16]))
            print("    LoadImage.image = %s" % c["load_image"])
            print("    KSampler = %s" % c["sampler"])
            print("    UNETLoader = %s" % c["unet"])
    (OUT / "ab_evidence.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出: %s" % (OUT / "ab_evidence.json"))


if __name__ == "__main__":
    main()
