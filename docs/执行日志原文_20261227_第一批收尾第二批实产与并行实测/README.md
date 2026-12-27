# 执行日志原文｜2026-12-27 第一批收尾、第二批实产与并行实测

本目录是 [执行全过程日志](../执行全过程日志_20261226_第一批收尾第二批生产与并行实测.md) 的**一手证据归档**，依照 `docs/windows-batch-1-2.md` 在 WIN-4090D（i9-14900KF / 63.83GB / RTX 4090D 24GB）实机执行后整理。原始材料在 `pipeline/_work/perf_20261226/` 与 `pipeline/_work/review_20261226/`，两者被 `.gitignore` 忽略，因此把可复核的关键证据复制到此处随 `main` 一并入库。

**口径**：以下所有数字均为实机实跑结果；Mac 离线编译中位数、H3 外推等模拟数据只在报告正文中单独标注，不与实机数据混算。成片 `*.mp4`、音频 `*.wav` 按仓库规则不入库，成片验收结论见各集 `06_剪映工程/render/final_verify.md` 与 `07_交付/delivery.json`。

## 目录索引

| 目录 | 数量 | 内容 |
|---|---|---|
| `logs/` | 10 | 首帧、视频生成、正式渲染、掩膜修补两轮重跑、编译/渲染对照、质量分析与两次完整回归测试的原始日志 |
| `scripts/` | 21 | 可复现实测脚本：并行对照、隔离快照、资源采样、字幕带全量检测与时间窗精扫、`subtitle_mask` 修补、逐镜复核回执、交付与各类汇总 |
| `json/` | 9 | 原始结果数据：`compile_bench.json`、`render_bench.json`、`production_stats.json`、`quality_all.json`、`caption_all.json`、`caption_windows.json`、`caption_bands.json`、`mask_patches.json`、`resources.csv`（1389 采样点） |
| `frames/` | 21 | 人工看图证据：4 集候选总览、4 集 QA 总览、4 集变速片看帧拼图、字幕带核对图、掩膜修补前后、3 处 UNSURE 剪辑点密集帧、尾卡拼图 |

## 关键结果速查

- **第一批**：ep_02/03/04/06 四条全部 `deliver` PASS；ep_06 由首帧中断续跑至 26.000s 成片，期间处置一次 ComfyUI 初始化自旋卡死。
- **第二批**：17 镜全部第 1 次 H3 生成通过、0 次重出，34 组原速/变速听写全 pass；视频阶段墙钟 2908s（48.47 分钟），纯生成 2786.9s、均值 163.9s/镜；4 条 ffmpeg 成片 `final_verify` 与 `deliver` 均 PASS。最终看板 `delivered=10 / shots=36 / attempts=37 / errors=0`。
- **本轮主要问题**：全 17 镜扫描确认 8 镜（47.1%）出现 H3 自发中文字幕；8fps 精扫时间窗后写入绑定 `clip_sha` 的 `subtitle_mask`，只重做变速与听写、不重出 H3，两轮复验无残留。
- **并行实测**：编译 jobs 1/2/4 中位 0.544/0.521/0.535s（加速 1.044/1.017，几乎无收益）；FFmpeg 渲染 jobs 1/2/4 墙钟 49.055/31.124/22.895s（**加速 1.576/2.143，节约 36.55%/53.33%**），三档成片哈希完全一致。H3 始终单卡串行，占约 96% 机器时间。
- **资源**：H3 期间 GPU 100%、显存峰值 23650 MiB、可用内存最少 29.0GB；渲染 4 路 CPU 峰值 94.7%，无 OOM 或磁盘饱和。
- **质量**：第二批台词密度 1.85 字/秒（第一批 1.07、宣传版 3.25），首句 1.31s、静音合计 4.95s；遗留 ep_07 10.04s 无对白空窗、尾卡 BGM 偏轻、8 镜 delogo 轻微插值带。

## 复现方式

在 `E:\video` 仓库根目录（Windows，ComfyUI 8188 就绪、ffmpeg 位于 `%LOCALAPPDATA%\AIVideoTools\ffmpeg\bin`）：

```powershell
python pipeline/aiv.py status "视频项目/顺风顺水休闲洗浴/campaigns/v3test20" --json
python scripts/compile_bench.py            # 编译 jobs 1/2/4 对照
python scripts/build_render_pristine.py    # 渲染前隔离快照
python scripts/render_bench.py 1,2,4       # FFmpeg 渲染并发对照
python scripts/quality_metrics.py          # 9 条成片客观指标
python scripts/resource_summary.py         # resources.csv 汇总
python -m unittest discover -s tests
```

脚本中的路径按 `pipeline/_work/perf_20261226/` 的原始布局编写，复现时需在该目录保留同名输入；`json/` 是当时的实际输出，可用于核对脚本口径与结论。

## 与 GitHub 同步的关系

本目录与执行全过程日志、进度文档、第二批 4 集及首批 4 集交付回执一起提交到 `main`，合并基线为远端 `5278d4c`（灵感库 v3 与第 3 批候选）。合并后 `python -m unittest discover -s tests` **405 项通过（skipped=1）**、`package_skill.py --check` 通过；`pipeline/` 生产代码本轮未改动。
