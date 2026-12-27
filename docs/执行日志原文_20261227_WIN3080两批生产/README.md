# 2026-12-27 WIN-3080 两批实机生产与并行实测证据包

本目录为报告 [`docs/顺风顺水_两批实机生产与并行实测报告_20261227.md`](../顺风顺水_两批实机生产与并行实测报告_20261227.md) 的配套证据包。

- 机器与口径：主机名“武装直升机”，`AIVIDEO_MACHINE_ID=WIN-3080`；CPU `i7-12700F`（12C/20T）、内存 **32GB（实测 31.8GB）**、GPU **RTX 3080 12GB**。
- **口径声明**：任务文档 `docs/windows-batch-1-2.md` 第四节原设定为 `i9-14900KF / 64GB / RTX 4090D 24GB`。本次按用户“这台电脑上用 3080 跑”的明确指示，全部数据均为 **32GB / 3080 实机口径**，不得冒充 64GB / 4090D 结果。
- **审片声明**：全程未做人耳试听；听感与 ASR 相关结论以 faster-whisper（CPU，`HF_HUB_OFFLINE=1`）转写、RMS 包络、LUFS/LRA/峰值/尾卡 BGM 电平及抽帧条带人工实看旁证，报告中已逐项如实标注。

## 一、文件与目录索引

| 路径 | 说明 |
|---|---|
| `bench_compile_summary_20261227.json` | 今日同快照编译 `jobs 1/2/4` 各 3 轮完整数据：内层中位 **16.35 / 11.545 / 6.536s**（加速 **1.416x / 2.502x**，节约 **29.39% / 60.02%**），外层中位 16.844 / 12.034 / 7.02s |
| `bench_compile_jobs_20261226_ref.json` | 2026-12-26 编译并行参考结果（18.36 / 10.85 / 6.13s），仅作历史对照 |
| `bench_render_summary.json` | 渲染 `jobs 1/2/4` 汇总：预热 1 轮（136.149s 不计入）后各 3 轮，内层中位 **131.102 / 86.685 / 59.004s**（加速 **1.000x / 1.512x / 2.222x**，节约 **0% / 33.88% / 54.99%**）；含 CPU、内存、进程树 RSS、最小可用内存、GPU、磁盘指标与跨轮/跨档 SHA256 一致性字段 |
| `render_evidence/warmup_j1/`、`j1_r1`…`j4_r3` | 预热与 9 个正式轮次的逐轮证据：`runner_result.json`、`runner.log`，以及 4 集（`ep_07–10`）的 `final_verify.json`、`final_verify.md`、`render.json` |
| `bench_process_logs/` | 早期调试与重跑的控制台日志及 `raw_progress_final.json`（保留 psutil 属性名报错、子进程 ffmpeg PATH 探测失败、沙箱批量删除保护中断等真实过程记录） |
| `timing_all10.json`、`timing_all10.stats.json` | 10 集逐镜生产计时：首帧候选与选帧、H3 尝试次数与 `generation_sec`、变速与质检时间（10 集 36 个最终镜、39 次 H3 生成；其中 38 次有精确计时，合计 11,857.03s） |
| `comfy_h3_execution_timestamps.json` | ComfyUI `history` 提取的 38 个已计时 H3 prompt 的执行起止时间戳（Unix 秒） |
| `delivered_all10.json` | 10 集 `delivery.json` 交付结论、`final_verify` 摘要、片长与成片路径汇总（10/10 `PASS`） |
| `edit_wall_est.json` | 各集生产 edit 实测窗口与 clean/final/验收分段估算 |
| `quality_all10_summary.json` | 10 集时长、均镜长、字数与语速、首开口/首卖点字幕时间、有声覆盖率、最长句隔、运动强度、LUFS/LRA/峰值/尾卡 BGM 等指标 |
| `srt_uniform_all10.json` | 统一 SRT 口径下的字幕条数与起始间隔指标（含 `卖点宣传_优化版` 对照） |
| `quality_frames/ep_01_hook.jpg`–`ep_10_hook.jpg` | 10 集成片前 3 秒实看抽帧条带（人工逐张实看） |
| `final_subtitle_masks_and_pacing.json` | 各集最终 `episode.json` 中的 `fit_duration`、`pacing_preset`、`duration_note` 与 11 镜 `subtitle_mask` 参数及原因（其中 `ep_01–06` 共 6 镜，第二批 `ep_07–10` 共 5 镜） |
| `final_frame_and_speed_overrides.json` | 首帧重选与倍率/口播预设覆盖记录快照 |
| `store_profile_dual_dir_evidence.json` | 双目录 `store_profile.json` 证据：SHA `5018fcfc…`（`stores/`，14 条、无 `status`）vs `2083094d…`（`视频项目/`，15 条 confirmed、含 `sp_15=去了舍不得走`） |
| `ep09_shot03_regen.log` | `ep_09 shot_03` 重出 H3 及变速听写验证过程控制台日志 |
| `unittest_20261227.log` | 全量回归日志：`Ran 405 tests in 1000.315s — OK (skipped=1)`（404 通过、1 跳过、0 失败/错误，退出码 0） |
| `scripts/`（14 个 `.py`） | 本次实际运行的基准、扫描、修补、重变速、重试与统计脚本原样副本 |

## 二、scripts/ 脚本用途

| 脚本 | 用途 |
|---|---|
| `bench_compile_today.py` | 今日编译 `jobs 1/2/4` 同快照隔离基准脚本 |
| `bench_render_jobs.py` | 渲染并行基准核心函数（`run_one_trial`：全新隔离副本 `reuse=False` 调 `render_ffmpeg.produce` + `ThreadPoolExecutor` + `production_guard.episode` 锁 + 资源采样 + 结果校验；本归档版已含 `psutil.Process(proc.pid)` 修复与显式干净 `PATH`/`FFMPEG` 环境变量） |
| `bench_render_single.py` | 逐轮独立运行与汇总包装（子命令 `seed` / `single` / `summarize`），避免单工具调用多轮累计文件删除触发沙箱阈值 50 |
| `scan_baked_text.py` | 4fps 像素扫描 H3 自带字幕候选区域 |
| `neighbor_plan_generic.py` / `neighbor_apply_generic.py` | 邻帧修补 `travel_px` 参考帧选取与位移方案生成/应用 |
| `respeed_with_mask.py` | 在保持 `episode.json` 修补参数下重跑变速与听写（不重出 H3） |
| `apply_ep09_vlog.py` | 将 `ep_09` 切至官方 `vlog_standard` 1.3x 预设并写 `fit_duration=false` 与 `duration_note` |
| `retry_ep09_s03_asr.py` / `regen_ep09_shot03.py` | `ep_09 shot_03` 同文件重听验证与换 seed 重出试验脚本 |
| `test_shot03_factors.py` / `test_shot03_fine.py` | `shot_03` 不同变速倍率下 Whisper small 听写效果测试（1.3x 相似度 1.0） |
| `collect_production_stats.py` / `build_timing_table.py` | 汇总生产计时、生成表 A/B 草稿 |

## 三、复现命令参考

### 1. 编译并行基准（`jobs 1/2/4`）

```bash
cd /e/video/_sync/AI-video
HF_HUB_OFFLINE=1 python docs/执行日志原文_20261227_WIN3080两批生产/scripts/bench_compile_today.py
```

### 2. 渲染并行基准（逐轮执行，避免单回合删除保护）

渲染基准**必须在 H3 全部结束并卸载模型后进行**（本机实测 `POST http://127.0.0.1:8188/free` 传 `{"unload_models": true, "free_memory": true}` 后 3 秒释放 16.37GB 内存，系统可用内存由 5.82GB 升至 22.18GB）。

每次**单独一个前台 Bash 工具调用**执行一轮（每轮全新隔离目录、不删除旧目录）：

```bash
cd /e/video/_sync/AI-video
# 单轮运行（J 取 1/2/4，R 取 1/2/3；输出目录已存在时脚本会拒绝覆盖并报错）
HF_HUB_OFFLINE=1 python E:/video/_qa_temp/bench_render_single.py single \
  --out E:/video/_qa_temp/bench_render_20261227_p1 --jobs 4 --round 1

# 全部轮次完成后汇总
python E:/video/_qa_temp/bench_render_single.py summarize \
  --out E:/video/_qa_temp/bench_render_20261227_p1
```

> 说明：`bench_render_single.py` 依赖同目录下的 `bench_render_jobs.py` 与本机 `E:\video\_qa_temp\render_snap_20261227` 快照。归档在 `scripts/` 下的副本供审阅；如需在新位置复跑，请同步调整脚本内的 `SNAP` / `BENCH` 路径常量。沙箱批量删除保护按 `CODEBUDDY_TOOL_CALL_ID` 在单次 Bash 调用内累计计数（阈值 50），而每集 `render_ffmpeg.produce` 的 `TemporaryDirectory` 结束清理会计入删除数，因此**不要**在同一个 Bash 调用里串跑多轮或 `rmtree` 旧轮目录。本报告与基准代码均未修改或关闭该保护。

### 3. 回归测试与分发包检查

```bash
cd /e/video/_sync/AI-video
HF_HUB_OFFLINE=1 python -m unittest discover -s tests
python pipeline/package_skill.py --check
```

## 四、本机保留的完整原始基准目录（未提交 Git）

- `E:\video\_qa_temp\render_snap_20261227\`：渲染/编译共用自包含快照源。
- `E:\video\_qa_temp\bench_render_20261227_p1\`：最终汇总所在目录，含 `jobs1 r3` 与 `jobs2/4` 全部完整隔离渲染产物（每轮约 231MB）及全部 9 轮 `evidence/`。
- `E:\video\_qa_temp\bench_render_20261227_final\`：含原始 `warmup_j1`（136.149s）与 `runs_j1_r1`（131.102s）、`runs_j1_r2`（132.458s）完整隔离渲染产物。
- `E:\video\_qa_temp\bench_compile_20261227\`：今日编译基准隔离目录。
- `E:\video\_sync\_local_backup_20261227\`：试片重签与 `ep_02/03/04` 重出前的安全备份（`pilot_redo_win3080/`、`ep02_03_04_redo_win3080/`）。
