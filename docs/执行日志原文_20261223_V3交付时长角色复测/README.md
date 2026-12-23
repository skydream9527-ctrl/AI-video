# 执行日志原文 · 2026-12-23 V3 交付 / 时长 / 角色复测

本目录是 [一页汇报](../一页汇报_20261223_V3交付时长角色复测.md)、
[完整复测报告](../Windows实机测试报告_V3_20261223.md)、
[问题清单](问题清单.md)、[日志索引](日志索引.md) 的**原始证据快照**，
把散落在被 `.gitignore` 忽略的 `pipeline/_work/accept_20261223_103358/` 下的日志、
过程脚本、角色对照图与音频客观证据收拢为可同步的文本与图片资产。

- 执行机器：`WIN-4090D`；分支 `v3-p0`；代码版本 `e773fa2`；日期 2026-12-23 10:33–10:52（GMT+8）。
- 执行依据：仓库根目录 `Windows执行提示词_20261222_V3交付时长角色复测.md`。
- 归档规模（含事后修复补齐）：**107 个文件约 2.4MB**（55 `.log` / 21 `.jpg` / 12 `.json` / 8 `.py` / 6 `.tsv` / 4 `.md` / 1 `.patch`）。
  复测当时的 99 个文件中曾按 98 计数（漏计 `reports/角色对照/cast_review_wx44tpm1/角色复核.md`），此处按实际清点修正；
  `76dcb88` 补 4 份实机日志，本次再补 4 份（273 项单测、状态对比、代码补丁、命令账本）。
- **未纳入**：`*.mp4` / `*.wav`（按 `.gitignore` 不进仓库）、`isolated/` 与 `lab/` 测试副本、
  `drafts_output/` 剪映草稿、模型权重、本地凭据。原速片段、voice.wav、三份可编辑草稿仍在本机
  `$ACC` 对应目录，**不能替代剪映正式 MP4**，本轮也无正式成片。
- 结论判定以完整复测报告为准；本目录原文仅供核对。四态严格分栏：实机通过 / 模拟通过 / 失败 / 未测试。

## 目录对应关系

| 目录 | 对应阶段 | 内容 |
|---|---|---|
| `logs/env_before/` | 环境自检 | 7 条检查命令完整输出（Python/Node、nvidia-smi、`bridge.py check`、ffmpeg、pyJianYingDraft、`package_skill.py --check`、271 项 unittest）与 `summary.tsv`（退出码/耗时） |
| `logs/phase2/` | 旧数据保护与隔离副本 | `setup_isolated.log`、`baseline_compare.log`、`gate_digest.log` |
| `logs/phase3/` | 企划时长控制 | `status`/`stats`/`compile`/`resume edit`/`jy prepare` 输出、T01 编译签名探针与安全恢复、`path_check.log`、`summary.tsv` |
| `logs/phase4/` | 角色一致性 | `cast_review.log`、`audio_evidence.log`、A/B 两组 compile + firstframe 日志、`lab_init`/`lab_switch_b`/`lab_jobs_*`/`ab_evidence`、`ab_summary.tsv` |
| `logs/phase5/` | 剪映正式交付 | 三线 `jy status` / `submit r01` / 防重复提交 / `draft_*` 静态核对 / 看板与统计 / `get_jianying_state` 前后 / `summary.tsv` |
| `logs/phase6_fix/` | 事后 confirm-switch 死锁修复（8 份） | T01 试片 `confirm-switch r01` 实机日志、修复前后 `get_jianying_state`、`state_compare.json`、273/274 项全量单测、`jy_flow_fix.patch`、`cmd_summary.tsv`（详见 [修复说明](../剪映confirm-switch死锁修复_20261223.md) 与 [执行全过程日志](../执行全过程日志_20261223_剪映confirm-switch修复.md)） |
| `logs/git_status_final.log` | 收尾 | 复测结束时的 `git status -sb` 原文 |
| `scripts/` | 过程脚本快照 | 8 个脚本：隔离副本、编译探针、路径核对、音频证据、A/B 实验、逐镜快照、A/B 证据提取、草稿核对 |
| `reports/角色对照/` | 角色逐镜目视 | 6 张逐秒时间线拼图、2 张头部放大、3 张参考帧候选、`cast_review_wx44tpm1/`（角色复核.md、review.json、4 张 sheet）、`ab/`（A/B 各 2 张候选 + 工作流 JSON + 拼图 + `ab_evidence.json`）、`ab_variables.json`、`lab_jobs_*_after.json` |
| `reports/音频证据/` | 原声客观证据 | `audio_evidence.json`：两份 voice.wav 的规格、响度、静音事件与 faster-whisper ASR 实跑转写（wav 本体不入库） |

## 关键日志索引（复现问题时先看这些）

- `logs/env_before/07.log` → 271 项 unittest 完整输出；`test_workflow_readiness.py` 5 项 Duration 专项（含越界在首帧提交前拦截）在模拟环境通过。
- `logs/phase3/05.log` + `probe_compile_diff.log` + `07.log` → T01 编译签名失效（`compiled_from.store_sha` 差异）与安全恢复全过程。
- `logs/phase4/A_02.log` / `B_02.log` + `reports/角色对照/ab/ab_evidence.json` → 单人参考图 A/B 实机对照：工作流 `LoadImage.image` 从场景底图切到 `A-Xing_front.jpg`。
- `logs/phase5/T01_submit_r01.log`、`02.log`、`03.log` → 三条线 `next=confirm_switch` 与防重复提交（重复 submit 1s 返回同一 `confirm_switch`）。
- `logs/phase5/jy_state_before.log` / `jy_state_after.log` → 剪映客户端始终停在用户历史草稿 `E4A596BD…`，`error` 由 `project_switch_cancelled` 变为 `close_current_project_first`。
- `logs/phase5/draft_check.log` → 三份独立草稿的 fps / 画幅 / 时长 / 轨道 / 素材静态核对（missing=0）。
- `logs/phase6_fix/T01_confirm_switch_r01.log` → 事后修复 `cmd_confirm_switch` 后，首次实机发起 `open_project` 的原始回执（剪映返回「已取消关闭当前草稿」）。
- `logs/phase6_fix/jy_flow_fix.patch` + `state_compare.json` + `cmd_summary.tsv` → 代码改动原文、修复前后字段对比（唯一变化 `error`）、8 条命令账本。
- `logs/phase6_fix/unittest_mid_273.log` / `unittest_final.log` → 单测 271（复测基线）→ 273 → 274 的演进证据。

本轮**无剪映正式 MP4**，`07_交付`、`verified_export.json`、`delivery.json` 均不存在；
未切换用户草稿、未代签 Gate 3、未自动发布、未扩大批次。
事后修复只解除 `cmd_confirm_switch` 的代码死锁，剪映「保存并关闭当前草稿」的 GUI 确认仍需用户处理，
故上述「无正式 MP4」结论不变；四态判定与完整时间线见 [执行全过程日志](../执行全过程日志_20261223_剪映confirm-switch修复.md)。
