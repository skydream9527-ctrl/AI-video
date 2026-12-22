# 执行日志原文 · 2026-12-22 V3 Windows 实机测试

本目录是 [Windows 实机测试报告](../Windows实机测试报告_V3_20261222.md) 与
[执行全过程日志](../执行全过程日志_20261222_V3Windows实机.md) 的**原始证据快照**，
用于把散落在被 `.gitignore` 忽略的 `pipeline/_work/`、`/tmp`（Git Bash 实际为
`C:/Users/123/AppData/Local/Temp`）与各测试副本 `runs/` 下的日志、过程脚本收拢到可同步的文本资产中。

- 执行机器：`WIN-4090D`；分支 `v3-p0`；代码版本 `1ab11ef`；日期 2026-12-22。
- 只收文本（`.log` / `.json` / `.md` / `.py` / 少量说明），合计 51 个文件约 235KB。
- **未纳入**：`*.mp4` / `*.wav` 生成媒体、模型权重、候选首帧大图、QA 抽帧原图、
  剪映素材包、`pipeline/_work/` 其他大文件与本地凭据。视频与草稿仍在本机对应项目目录，
  路径见测试报告 §4.6 与 §Phase 1。
- `review_outputs_production_store/` 是排查隔离方案时在**生产门店**跑 `aiv.py review`
  生成的输出快照（当时 23 项 pending）。**它不是审批依据**，正式 Gate 1 用的是隔离目录
  `pipeline/_work/v3test/stores/顺风顺水休闲洗浴/store_profile.json`；原文件保留在生产门店目录未改动。

## 目录对应关系

| 目录 | 对应阶段 | 内容 |
|---|---|---|
| `logs/phase0/` | Phase 0 环境及基础测试 | 三次 `python -m unittest discover -s tests -v` 完整输出：初始 233 项 4 失败 → 部署 ffmpeg 9.0.2 后 → 修 `find_ffmpeg` 优先级后 |
| `logs/phase1/` + `logs/phase1/runs/` | Phase 1 T01 真实回归样片 | 编译 / preflight / 首帧候选 / GPU 采样 / `run-project` / shot_03 修复 / 剪辑计划 / baseline 的日志，以及 2 次运行的 `console.log` |
| `logs/phase2/` + `logs/phase2/runs/` | Phase 2 断点恢复及缓存 | 动作提示词、替换首帧、台词、变速、原样重跑、失败隔离、`shots.json` 运行前后校验等日志，以及 8 次运行的 `console.log` |
| `logs/phase3/` | Phase 3 剪映剪辑与导出 | `prepare` / `package` / `preview` / `draft` / `jy submit r01` 及两次 `confirm-switch` 日志（第一次是修复前 Bug 04 的复现） |
| `logs/phase4/` + `logs/phase4/runs/` | Phase 4 新版批量工作流 | 隔离门店导入与 review、两条 Pilot 的 H3 出片主日志、ep_05 shot_01 修复重跑日志，以及 5 次运行的 `console.log` |
| `scripts/` | Phase 4 过程脚本快照 | `fill_store_profile.py`（逐张看图结果补齐 V3 建档字段）、`build_ideas.py`（40 条差异化候选创意）、`write_pilot_scripts.py`（两条 Pilot 的 v2 精简剧本） |
| `review_outputs_production_store/` | Phase 4 前置排查 | `scene_bible.json`、`门店分析报告.md`、`卖点清单.md`、`待确认事项.md` 快照 |

## 关键日志索引（复现问题时先看这些）

- `logs/phase0/unittest_v3_initial.log` → 旧 ffmpeg 3.0.1 缺 `xfade` / `amix normalize` 的 4 项失败原始输出。
- `logs/phase1/t01_runproject.log` → `shot_03`「泡得真值」听写含混、退出码 5 的原始记录。
- `logs/phase3/p3_confirm_switch.log` → 修复前 `confirm-switch` 未绑定目标工程、清掉现场的复现（Bug 04）。
- `logs/phase3/p3_confirm_switch2.log` → 修复版检测到 `project_switch_cancelled` 并保留现场的退出码 3 记录。
- `logs/phase4/pilot_video_run.log` → 12 次 H3 提交、逐镜听写/变速、`ep_05/shot_01` 连续 3 次「多出人声」的完整过程。
- `logs/phase4/ep05_shot01_retry.log` → 补第二句锚点后第 1 次即通过的复验记录。
- `logs/phase4/runs/ep_01__20261222_162739_WIN-4090D_console.log` → 单镜耗时、seed、prompt_id、质检结论的账本原文。

结论、修复文件、复验结果与产物路径以 [测试报告](../Windows实机测试报告_V3_20261222.md) 为准；
本目录原文仅供核对，不代表审批记录，也不把模拟结果算作实机通过。
