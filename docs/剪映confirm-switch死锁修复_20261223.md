# 剪映 confirm-switch 死锁修复（2026-12-23）

> 对应 [一页汇报](一页汇报_20261223_V3交付时长角色复测.md) 的 P1 与
> [问题清单](执行日志原文_20261223_V3交付时长角色复测/问题清单.md) 的 P1、P2、P12；
> 完整时间线、命令与四态结论见 [执行全过程日志](执行全过程日志_20261223_剪映confirm-switch修复.md)。
> 结论：**代码层死锁已修复并有实机证据；剪映客户端的「保存并关闭当前草稿」确认仍是用户侧 GUI 安全门，代码不绕过。**

## 1　现象

WIN-4090D / `v3-p0 @ e773fa2` 复测中，T01、ep_01、ep_05 三条线 `submit r01` 均退出码 3 / `next=confirm_switch`，
`get_jianying_state` 返回 `error=close_current_project_first`（12-22 残留为 `project_switch_cancelled`），
当前工程始终是用户历史草稿 `E4A596BD-9418-446E-AF94-6907183641C7`。
按提示词要求未擅自切换，复测报告把其余分轮、导出、验收、交付记为「未测试 / 受阻」。

## 2　根因

### 2.1 客户端 error 是「上一次尝试」的残留码，不是本次结果

剪映 MCP runtime（`%LOCALAPPDATA%/JianyingHubMCP/runtime-builds/dbbab1af…/server.mjs`）：

- `openFailure()`（约 19282 行）：`/editor/project/open` 报 `close_current_project_first` 时，转成
  `project_switch_required` 并签发 `resumeAction = open_project(kind=editor, projectId=目标,
  confirmed=true, switchFromProjectId=当前)`；
- `annotate()`（约 17642 行）与 22474 行把该 `resumeAction` 写进回执，同时写入 `blockedRequest`；
- `switch()`（约 19345 行）用 `POST /editor/project/switch` 让剪映按自身保存流程关闭当前草稿再打开目标；
  用户在保存确认框点取消 → `state.error = project_switch_cancelled`（19365 行）。

即 `get_jianying_state().error` 是客户端状态字段里的**残留错误**，正确做法是按 `resumeAction` 再发起一次 `open_project`。

### 2.2 `pipeline/jy_flow.py cmd_confirm_switch` 的三个死锁点

| # | 修复前 | 后果 |
|---|---|---|
| A | 仅当 `state.error in (None, "", "project_switch_cancelled")` 才允许 `open_project` | 实测 `close_current_project_first` 被当成致命错误，**根本不发起 open_project**，永远不会触发剪映保存/切换流程，`confirm_switch` 死锁 |
| B | 终态判定 `error = state.get("error") or opened.get("error")`，非空即 `exit 3` | 即使切换已成功（`current == target`），残留 error 仍会把成功误判为失败 |
| C | 只在 `current == source` 时打开目标 | 用户按提示**手动关闭当前草稿**后 `current is None`，同样不会打开目标，再次死锁 |

## 3　改动

`pipeline/jy_flow.py`：

- 新增 `SWITCH_RESIDUAL_ERRORS = {"", "project_switch_cancelled", "close_current_project_first"}` 与 `_residual()`，
  明确注释「残留码」（附服务端 `openFailure` / `switch` 依据）；
- `cmd_confirm_switch`：只要 `current != target` 且 error 为残留码，就按三种现场分别处理：
  1. 仍停在已授权的原草稿 → 按 `resumeAction` 调 `open_project(confirmed=true, switchFromProjectId=source)`（原样保留 `switchToken` 等回执参数）；
  2. 用户已手动关闭草稿（`current is None` 且 `ready is False`）→ 普通 `open_project(kind, projectId, hostConversationId)`，**不关闭任何工程**；
  3. 未知/第三方工程 → 不切换，保留现场；
- 终态判定改为以「当前工程 == 目标 + ready」为主，只有**非残留（未知/致命）**错误才阻断；提示里仍打印客户端 error 原文供诊断；
- 校验逻辑不变：`resumeAction` 目标/来源工程一致性、`pending_switch` 本轮匹配、防重复提交、`blockedRequest` 参数沿用均保留。

`tests/test_jianying_rounds.py`：新增 3 项回归（残留 `close_current_project_first` 仍发起切换并绑定目标、
手动切换后残留 error 不阻断、手动关闭草稿用普通 open_project），`_run` 支持状态序列与参数记录。

## 4　验证证据

| 项 | 结果 | 日志 |
|---|---|---|
| 全量单测 | `Ran 274 tests`，`OK (skipped=1)`（修复前 271，skipped 仍为可选 pyJianYingDraft 用例） | `logs/phase6_fix/unittest_final.log` |
| 定向单测 | `test_jianying_rounds.py` 24 项 OK | 同上（含定向轮次） |
| T01 试片实机 | `python pipeline/aiv.py jy "<T01副本>" confirm-switch r01`，37s，exit 3 | `logs/phase6_fix/T01_confirm_switch_r01.log` |
| 修复生效证据 | 日志首行出现 `[jy_flow] 用户已确认切换草稿 → open_project（目标工程 1A6BA342…；客户端残留 error=close_current_project_first，按 resumeAction 重试）` —— **旧版不会发起 open_project** | 同上 |
| 客户端回执 | 「已取消关闭当前草稿，未切换草稿或开始预览。」；`error` 由 `close_current_project_first` 变为 `project_switch_cancelled` | `logs/phase6_fix/jy_state_now.log`、`jy_state_after_switch.log` |
| 现场完整性 | 当前工程仍 `E4A596BD…`，`jy status` 仍 `next=confirm_switch`，`session.json` 的 `pending_switch` 保留、`tasks=[]`、`exports=[]`、无 `projectId`、无 `pending_edit`/`pending_export` | 同上 |

## 5　剩余阻塞与下一步

剪映客户端的「保存并关闭当前草稿」确认属于 GUI 安全门，服务端 `switch()` 明确不会自动关闭；
Agent 不应绕过，也不应强制点击用户界面的确认按钮。用户需在剪映里二选一：

1. 在保存确认框点「确认」（再次执行 confirm-switch 时弹出，服务端轮询 60s）；或
2. 手动保存并关闭当前草稿 `E4A596BD…`（也可直接打开目标工程 `1A6BA342…`，T01 / `52C9AB37…` ep_01 / `C7A49E4A…` ep_05）。

之后在仓库根目录重跑：

```bash
python pipeline/aiv.py jy "<T01 回归副本路径>" confirm-switch r01
python pipeline/aiv.py jy "<T01 回归副本路径>" status --json
```

成功时命令会自动绑定目标工程、把本轮需求作为续轮提交；随后按 `jy status --json` 的 `next` 逐轮
`submit` / `poll` / `export` / `check`，r04 后 `verify` 并 `deliver`。每步重查状态，勿重复 submit。

## 6　四态结论

| 状态 | 内容 |
|---|---|
| **实机通过** | 修复后 `confirm-switch` 确实发起 `open_project`（旧版不发起，死锁点 A 解除）；本机全量 274 项单测 `OK (skipped=1)`；失败后防重复提交与现场保留（`pending_switch` 完整、`tasks=[]`、`exports=[]`）；修复前后状态字段只读对比可复现；`git diff --check` 与提交/推送一致性核对 |
| **模拟通过** | 3 项新增回归以假 MCP 状态序列驱动：残留 `close_current_project_first` 仍发起切换并绑定目标、手动切换后残留 error 不阻断、手动关闭草稿走普通 `open_project` 且不带切换参数 |
| **失败** | 无代码级失败、无单测失败、无生成任务失败。T01 `confirm-switch` 的 exit 3 是外部 GUI 阻塞，不计为程序缺陷 |
| **未测试 / 受阻** | 剪映「保存并关闭当前草稿」用户确认；`r01`–`r04` 分轮、`poll` 恢复、正式/人工 MP4 导出、`verify`、`deliver`、`07_交付` 清单与成片实测时长；「手动关闭草稿后普通 `open_project`」仅单测覆盖；ep_01 / ep_05 两线 `confirm-switch` 未执行（授权范围仅 T01 试片） |

单测演进：271（复测基线 `logs/env_before/07.log`）→ 273（第一轮 +2 回归，`unittest_mid_273.log`，51.365s）→ 274（第二轮 +1 回归，`unittest_final.log`，50.451s），`skipped=1` 恒为可选 pyJianYingDraft 用例。

## 7　日志与证据索引

`docs/执行日志原文_20261223_V3交付时长角色复测/logs/phase6_fix/`（8 份）：

| 文件 | 内容 |
|---|---|
| `T01_confirm_switch_r01.log` | 修复后首次实机 `confirm-switch r01` 完整回执（exit 3 / `open_project` 发起 / 客户端取消） |
| `jy_state_now.log` / `jy_state_after_switch.log` | 修复前后 `get_jianying_state` 完整 JSON |
| `state_compare.json` | 11 个关键字段前后对比，唯一变化 `error` |
| `unittest_mid_273.log` / `unittest_final.log` | 273 / 274 项全量单测完整输出 |
| `jy_flow_fix.patch` | `a9f7d8b..76dcb88` 代码与测试 diff（145 行） |
| `cmd_summary.tsv` | 8 条命令的退出码、耗时与日志路径 |

复测期现场证据仍在 `logs/phase5/`，目录说明见 [归档 README](执行日志原文_20261223_V3交付时长角色复测/README.md) 与 [日志索引](执行日志原文_20261223_V3交付时长角色复测/日志索引.md)。

## 8　合规与同步

本轮未强制关闭草稿、未删除会话、未新建工程、未签发剪辑任务、未导出 MP4、未自动发布、未扩大批次、未代签审批门。
复测当时的 [完整报告](Windows实机测试报告_V3_20261223.md) 与 [一页汇报](一页汇报_20261223_V3交付时长角色复测.md)
**不改写事实**，只追加「事后修复」注记指向本文与执行全过程日志。

代码与首轮证据随提交 `76dcb88` 推送 `origin/v3-p0`；完整执行日志、说明补章、问题清单/索引/汇报的修复注记与 4 份补齐证据随后同步。
`*.mp4` / `*.wav`、`isolated/` / `lab/` / `drafts_output/` 本地副本仍按 `.gitignore` 排除。
