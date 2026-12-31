import json
import shutil
from pathlib import Path

ROOT = Path(r"E:/video")
ARCH = ROOT / "docs/执行日志原文_20261231_新灵感独立3条"
SRC = ROOT / "examples/new_insp_3/_collected"
for sub in ("logs", "scripts", "json", "frames", "strips"):
    (ARCH / sub).mkdir(parents=True, exist_ok=True)

# 1. logs & json
for sub in ("logs", "json"):
    for f in (SRC / sub).iterdir():
        if f.is_file():
            shutil.copy2(f, ARCH / sub / f.name)

# 2. scripts (only our production/inspection scripts, NOT collect/stage utilities or pylib/onnx)
script_names = [
    "scaffold_standalone.py",
    "gen_firstframes.py",
    "fix_and_regen_frames.py",
    "fix_fg_composition.py",
    "composite_frames.py",
    "run_previews.py",
    "commit_composites.py",
    "compute_stats.py",
]
for name in script_names:
    p = ROOT / "examples/new_insp_3" / name
    if p.exists():
        shutil.copy2(p, ARCH / "scripts" / name)

# 3. frames from _collected/frames
for f in (SRC / "frames").iterdir():
    if f.is_file():
        shutil.copy2(f, ARCH / "frames" / f.name)

# 4. representative final_verify subtitle strips + all summary sheets
B = ROOT / "视频项目/顺风顺水休闲洗浴/新灵感独立3条"
for idx, ep in enumerate(sorted(B.iterdir()), 1):
    tag = f"ep_{idx:02d}"
    strips = sorted((ep / "06_剪映工程/render/final_verify").glob("strip_*.jpg"))
    # copy all strips (each ~30KB, ~30 strips total, useful for cross-machine visual review)
    for s in strips:
        shutil.copy2(s, ARCH / "strips" / f"{tag}_{s.name}")
    # final timeline contact sheet is already in _collected/frames
    # delivery manifest copy
    shutil.copy2(ep / "07_交付/delivery.json", ARCH / "json" / f"{tag}_delivery.json")
    shutil.copy2(ep / "06_剪映工程/render/final_request.json", ARCH / "json" / f"{tag}_final_request.json")

# 5. H3 prompt examples + first_frame composite mapping (one md table for reference)
(ARCH / "json" / "notes.md").write_text(
    "JSON 文件命名前缀 ep_01 / ep_02 / ep_03 对应三集。\n"
    "- `*_run.json` / `*_console.log`：bridge.run_project 的 runlog 记录（含每次生成 seed、generation_sec、prompt_id 和听写文本）。\n"
    "- `*_state.json`：项目 state.json，记录各镜 H3 尝试历史、selected_seed 和 speed 变速与听写结论。\n"
    "- `*.asr.json`：原速（shot_XX）与变速后（fast_XX）的听写结果，字幕时间轴以 fast 为准。\n"
    "- `*.visual.json`：21 份逐镜画面复核回执（绑定原片与变速片哈希）。\n"
    "- `*_final_verify.md` / `final_request.json`：ffmpeg 正式成片渲染的逐项验收报告与请求参数。\n"
    "- `*_delivery.json` / `*_质检报告.md`：07_交付 打包回执与质检报告。\n"
    "- `production_stats.json`：汇总的生成耗时、倍率、验收结论与全部非 OK（WARN）项。\n"
    "- `strips/`：三集正式成片所有字幕（含尾卡）的 2 倍放大验收条带，供不下载 mp4 的机器直接看图复核。\n",
    encoding="utf-8",
)

# remove duplicate notes.md if created in json? we wrote to json/notes.md intentionally
for p in sorted(ARCH.rglob("*")):
    if p.is_file():
        print(p.relative_to(ARCH), p.stat().st_size)
