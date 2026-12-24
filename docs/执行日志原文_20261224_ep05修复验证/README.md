# 执行日志原文 · 2026-12-24 ep_05 修复验证

小体积、可回传证据集（28 文件 / 约 1.8 MB，含本 README）。仅收录抽帧压缩 jpg、脱敏日志与结构化 JSON；`*.mp4` 原速片与变速片按 `.gitignore` 不入库，现场副本在 `pipeline/_work/` 内整体排除。主报告：[执行全过程日志_20261224_ep05修复验证.md](../执行全过程日志_20261224_ep05修复验证.md)。

| 目录 | 文件数 | 内容 |
|---|---|---|
| `frames/ep05/` | 12 | 旧现场 `old_shot_01/02/03_sheet.jpg` 与 `old_fast_01/02_grid.jpg`（碎片证据）；本轮 `new_shot_01/02/03_sheet.jpg`；关键单帧 `new_shot_02_raw_03.jpg`、`new_shot_02_raw_06.jpg`（放大人脸异常）、`new_shot_01_raw_04.jpg`（自带字幕）、`new_shot_03_raw_03.jpg` |
| `logs/ep05/` | 10 | 三次 H3 提交的 `shot_0X_console.log`；六个 `new_[fast_]0X.asr.json` 原速/变速听写；旧 `old_shot_03.asr.json`（两次多出人声之一的原始听写，含 `extra` insert 段） |
| `reports/` | 5 | 三次提交的 `shot_0X_run.json`（commit、seed、prompt_id、generation_sec）、`status_before.json` / `status_after.json`（前后看板计数） |
| 根目录 | 1 | 本 README |

## 脱敏与保全口径

- 日志/JSON 中的 `D:\video`、`C:\Users\123`、`DESKTOP-5SV9MKH` 已分别替换为 `<ROOT>`、`<USER>`、`<HOST>`；不含凭据、媒体原片或个人信息，已用 `grep` 复核无残留。
- 两份现场均完整保留、未删除未覆盖：源副本 `pipeline/_work/recheck_3egu1x5k/stores/顺风顺水休闲洗浴/campaigns/v3test20`（旧首帧、原速片、变速片、抽帧 PNG、账本、历史成片）；新副本 `pipeline/_work/ep05fix_os217xnj/.../v3test20`，其中 `ep_05_灯光落在床上的那一秒/复测证据/<prompt_id>/` 保存每次提交的工作流、抽帧 PNG、听写 JSON、run.json 与 console.log。
- `reports/` 与 `logs/` 内的听写时间戳来自两个不同转录引擎（`faster-whisper small` 逐句听写 vs 独立音频转录），时间点有差异但台词内容与句数一致，详见主报告 §3.1 注。

## 事后同步注记（2026-12-24）

用户要求「将执行过程整理好之后同步到 GitHub」。整理动作：复核证据目录为 27 文件 / 1.8 MB（分类 `frames/` 12、`logs/` 10、`reports/` 5），补本 README 与目录/脱敏说明，主报告追加 §8 事后同步注记；**§0–§7 为复测当时的事实快照，不改写**（含「未推送」「不自动推送」「未执行 edit / 对照」等当时口径）。同步范围为本报告、证据目录与 `.workbuddy/memory/2026-12-24.md` 当日日志；6 项既有未跟踪素材原样保留、不纳入提交；`pipeline/_work/` 现场按 `.gitignore` 排除。未改工作流代码、未 deliver、未放量、未切换剪映草稿、未替换历史成片。
