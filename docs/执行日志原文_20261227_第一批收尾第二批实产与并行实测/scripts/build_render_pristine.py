"""在第二批 edit 之前，从正式战役构建"渲染前"隔离快照（不重复生成任何 H3 视频）。
只复制已存在的媒体与小文件；删除剪辑/渲染/交付产物，使各档对照都从同一状态真实重跑渲染。
"""
import os
import shutil
import sys

sys.stdout.reconfigure(encoding="utf-8")
BASE = r"E:\video\pipeline\_work\perf_20261226"
CAM = r"E:\video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20"
STORE = r"E:\video\视频项目\顺风顺水休闲洗浴"
DST = os.path.join(BASE, "render_pristine")
BATCH2 = ["ep_07", "ep_08", "ep_09", "ep_10"]
PILOTS = ["ep_01", "ep_05"]

if os.path.exists(DST):
    shutil.rmtree(DST)
os.makedirs(os.path.join(DST, "episodes"))

for f in ["brief.json", "approved_plan.json", "approved_pilot.json", "campaign_plan.json"]:
    shutil.copy2(os.path.join(CAM, f), os.path.join(DST, f))
for f in ["store_profile.json", "approved_store.json", "cast_bible.json"]:
    shutil.copy2(os.path.join(STORE, f), os.path.join(DST, f))
for d in ["raw_photos", "shared_assets"]:
    shutil.copytree(os.path.join(STORE, d), os.path.join(DST, d))


def ep_dir(root, eid):
    return os.path.join(root, "episodes", [x for x in os.listdir(os.path.join(root, "episodes"))
                                          if x.startswith(eid + "_")][0])


for eid in PILOTS + BATCH2:
    src = ep_dir(CAM, eid)
    shutil.copytree(src, os.path.join(DST, "episodes", os.path.basename(src)))

# 去掉剪辑/渲染/交付产物：edit 阶段必须重新生成时间线并真正执行 ffmpeg 渲染
DROP_DIRS = ["06_剪映工程/render", "06_剪映工程/rounds", "07_交付"]
DROP_FILES = ["06_剪映工程/edit_plan.json", "06_剪映工程/inputs.json",
              "06_剪映工程/timeline.json", "06_剪映工程/verified_export.json",
              "06_剪映工程/final_verify.json", "06_剪映工程/final_verify.md"]
for eid in BATCH2:
    d = ep_dir(DST, eid)
    for rel in DROP_DIRS:
        p = os.path.join(d, rel)
        if os.path.isdir(p):
            shutil.rmtree(p)
    for rel in DROP_FILES:
        p = os.path.join(d, rel)
        if os.path.isfile(p):
            os.remove(p)
    print(eid, "visual receipts:",
          len([x for x in os.listdir(os.path.join(d, "03_分镜", "qa"))
               if x.endswith(".visual.json")]) if os.path.isdir(os.path.join(d, "03_分镜", "qa")) else 0,
          "fast clips:",
          len([x for x in os.listdir(os.path.join(d, "04_切片视频", "fast"))]))


def sz(p):
    return sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(p) for f in fs)


print("pristine MB:", round(sz(DST) / 1e6, 1), "at", DST)
