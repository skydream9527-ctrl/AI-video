# 执行日志原文｜2026-12-31 顺风顺水新灵感独立 3 条

本目录是 [执行全过程日志](../执行全过程日志_20261231_新灵感独立3条.md) 的**一手证据归档**。

- 实机：WIN-4090D（RTX 4090 D 24GB），H3 生成时间 2026-12-30 18:16:55～18:46:17；12-31 合并远端 `origin/main`（`cf525f8`）后完成全套单测复验。
- **口径**：所有生成次数、seed、耗时、听写结论和验收结论均来自实机 `run.json`、`state.json` 和 `final_verify.json`，无模拟数据。
- 成片 `*.mp4` 按仓库 `.gitignore` 规则不入库，原始成片与打包文件保留在本机 `视频项目/顺风顺水休闲洗浴/新灵感独立3条/<集名>/07_交付/` 与 `06_剪映工程/render/`。跨机看图审片可用本目录的抽帧拼图与字幕条带。

## 目录索引

| 目录 | 文件数 | 内容 |
|---|---|---|
| `logs/` | 4 | 三集 H3 出片+变速+听写的完整 `console.log`（共 3 份）及合并远端后 430 项单测日志 `unittest_20261231.log` |
| `scripts/` | 8 | 首帧与生产关键脚本快照：`scaffold_standalone.py`（独立单集初始化）、`gen_firstframes.py` / `fix_and_regen_frames.py` / `fix_fg_composition.py`（首帧三轮生成与覆写）、`composite_frames.py` / `run_previews.py` / `commit_composites.py`（u2net 抠图合成首帧）、`compute_stats.py`（统计汇总） |
| `json/` | 89 | 三集 `run.json`、`state.json`、42 份原速/变速 `asr.json`、21 份画面复核回执 `visual.json`、`episode.json`、`final_verify.md` / `final_request.json`、交付回执 `delivery.json` 与 `质检报告.md`、`字幕.srt`、汇总表 `production_stats.json`（命名前缀 `ep_01 / ep_02 / ep_03` 区分三集，详见 `json/notes.md`） |
| `frames/` | 27 | 21 张逐镜 QA 抽帧拼图（`*_sheet.jpg`）、3 张正式成片时间线抽帧条带（`final_timeline_ep_0*.jpg`）、初始 9 镜锁定首帧（`locked_9_initial_picks.jpg`）与两轮合成首帧预览对比（`composite_preview_round1/2.jpg`） |
| `strips/` | 35 | 三集 `final.mp4` 全部字幕（含尾卡）的 2 倍放大验收条带：ep_01 13 张、ep_02 13 张、ep_03 9 张 |

## 关键结论速查

- **交付结果**：3 条独立单集（`insp_46` / `insp_47` / `insp_49` 改编，主角老周单人）成片分别为 **31.833s / 31.833s / 30.000s**，均 720×1280、24fps，`final_verify` 与 `deliver` 全部 **PASS**（仅本地交付，未发布）。
- **H3 生成与听写**：21 镜共生成 **22 次**（20 镜首轮过，`ep_03 shot_04` 第 1 次因「护理房/酸处」被识别偏读而换 seed 第 2 次过）；42 份原速/变速 ASR 听写**全部 pass**，21 份画面复核回执**全部 pass**；本轮 **0 次** H3 自发字幕、**0 次**多出人声。
- **首帧方案**：12 个强结构场景镜头（泳池、扇形壁灯）经 i2i 两轮仍有「人进水/扇灯变吊灯」问题，最终用 `u2net_human_seg.onnx` 抠老周立绘合成到干净门店实拍底图做首帧，再进 H3 i2v，人物自然、标志物完整保真。
- **代码修复**：`pipeline/verify_export.py::_line_bands` 增加 ≤5px 笔画间隙合并，修复 66px 中文字幕被拆行误判 `TOO-SMALL` 的问题；新增 `tests/test_verify_export_bands.py`。合并远端 `cf525f8` 后全量单测 **430 项 OK（skipped=1）**，`package_skill.py --check` 通过。
- **复现脚本说明**：`scripts/` 内为过程快照，部分路径指向 `examples/new_insp_3/`（模型权重 `tools/u2net_human_seg.onnx` 与 Pillow 依赖目录不入 git，复现抠图合成时需自备 `u2net_human_seg.onnx` 与 `onnxruntime` + `Pillow`，模型可从 `https://hf-mirror.com/tomjackson2023/rembg/resolve/main/u2net_human_seg.onnx` 下载）。
