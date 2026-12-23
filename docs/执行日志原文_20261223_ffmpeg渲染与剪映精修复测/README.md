# 原始证据归档 · 2026-12-23 ffmpeg 正式渲染与剪映精修复测

> 对应文档：[执行全过程日志](../执行全过程日志_20261223_ffmpeg渲染与剪映精修复测.md)。
> 机器 WIN-4090D（D:\video），复测副本 `pipeline/_work/accept_20261223_103358/isolated/`（被 `.gitignore` 忽略，不入库）。
> 含本 README 共 54 文件约 1.3MB；`*.mp4`/`*.wav`、isolated 副本、素材包按约定排除。

## 目录

| 目录 | 内容 |
|---|---|
| `logs/` | `T01_render.log`、`ep_render.log`（三线命令输出）、`bridge_check.txt`、`session_sha.txt`、`unittest_316.log`（316 项 OK skipped=1）、`check_evidence.out.txt`（字幕跨镜/哈希核对）、`audio_measure.txt`（volumedetect / silencedetect） |
| `evidence/T01`、`evidence/ep_01`、`evidence/ep_05` | 各 4 份 `render.json` / `final_request.json` / `final_verify.json` / `final_verify.md`，加 `strips/` 下全部字幕条带图（6/7/5 张，共 18 张） |
| `frames/` | 7 张整帧抽图：T01 叠化点前后 0.3s 三帧、T01 尾卡、ep_05 首镜与尾卡 |
| `jy/` | `01/02_confirm_switch_r01.log`、`03_package.log`、`04_draft.log`、`client_state_after.json`（24 字段）、`status_after.json`、`draft_content_snapshot.json`、`drafts_output/`（草稿 2 份 JSON） |
| `scripts/` | `check_evidence.py`（只读核对脚本：字幕跨镜、成片哈希、剪映导出目录） |

## 口径说明

- `ep_render.log` 是渲染循环里两条 EP 共用的文件名：**ep_01 的 stdout 被 ep_05 覆盖**。ep_01 的完整验收结论以 `evidence/ep_01/final_verify.md`、`final_verify.json` 与 `final_request.json` 为准，这几份由渲染器直接写出，非事后补录。
- `session_sha.txt` 记录渲染前后 `rounds/session.json` 的 SHA-256，三条线均未变化；`client_state_after.json` 是剪映路径结束后的客户端实时状态。
- 条带图为 `verify_export.py` 从成片按画面高度 55%–92% 裁切，不是整帧；整帧观察看 `frames/`。
- 本轮没有任何剪映导出 MP4：`07_交付/剪映轮次` 不存在，`status_after.json` 仍为 `next=confirm_switch`。
- 单测与音频测量日志为同步前按同一命令重跑所得，内容与复测当时一致；`check_evidence.out.txt` 同理由只读脚本重跑生成。
