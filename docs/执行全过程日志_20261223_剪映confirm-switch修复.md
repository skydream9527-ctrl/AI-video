# 执行全过程日志 · 2026-12-23 剪映 confirm-switch 死锁修复

> 与 [修复说明](剪映confirm-switch死锁修复_20261223.md)、[V3 复测完整报告](Windows实机测试报告_V3_20261223.md)、
> [一页汇报](一页汇报_20261223_V3交付时长角色复测.md) 配套：报告记录复测当时的实机事实，
> 本文按**实际执行时间线**记录事后修复的动作、命令、根因推演与证据，便于复跑与复盘。
> 原始输出见 [执行日志原文](执行日志原文_20261223_V3交付时长角色复测/README.md) 的 `logs/phase6_fix/`。

## 0　执行口径

| 项 | 值 |
|---|---|
| 机器 / 目录 | `WIN-4090D` / `D:\video` |
| 分支 / 版本 | `v3-p0`，基线 `a9f7d8b`（复测汇报提交）→ 本轮修复提交 `76dcb88` |
| 触发 | 10:33–10:52 复测中 T01 / ep_01 / ep_05 三线 `submit r01` 全部 exit 3 / `next=confirm_switch`；用户随后要求「剪映的问题，修复下」 |
| 目标 | 区分代码缺陷与客户端状态，定位并修复死锁，在**不擅自切换用户草稿**前提下做实机验证 |
| 口径 | 实机通过 / 模拟通过 / 失败 / 未测试（受阻）四态严格分栏；不虚构审批、不绕过剪映 GUI 安全门、不覆盖历史工程、不导出未验收成片 |
| 时间依据 | 提交时间与 `pipeline/_work/fix_20261223/` 证据文件 mtime（GMT+8）；命令耗时取 unittest 日志内嵌值与会话计时，未单独计时者记 `-` |

## 1　时间线

| 时间 | 阶段 | 动作 / 命令 | 结果与关键输出 |
|---|---|---|---|
| 10:59:09 | 前置 | `git commit` → `a9f7d8b`（一页汇报 + 完整报告 + 98 份证据） | 复测结论入库并推送；P1 仍为「需用户授权切换」 |
| 约 11:00–11:05 | 定位 | 读 `pipeline/jy_flow.py`、`jy_mcp.mjs`、`jy_runtime.mjs`、`jy_tools.mjs`；读 `logs/phase5/jy_state_before.log` / `jy_state_after.log` / `T01_submit_r01.log` / `status_T01.log`；`node pipeline/jy_tools.mjs` 列工具、查 `open_project` / `get_jianying_state` schema | 确认 MCP 传输层与工具 schema 正常，非连接故障 |
| 约 11:05–11:10 | 根因 | 用 unicode_escape 解码 `%LOCALAPPDATA%/JianyingHubMCP/runtime-builds/dbbab1af…/server.mjs` 的 19270–19380、17630–17670、22465–22500 行；对照 `tests/test_jianying_rounds.py` 与 `pipeline/editing.py` | 定位 `openFailure()` → `project_switch_required` + `resumeAction`；`switch()` → `/editor/project/switch`；用户取消 → `project_switch_cancelled`。确认 `get_jianying_state().error` 是**残留码** |
| 约 11:08–11:12 | 第一轮修复 | 改 `cmd_confirm_switch` 允许残留码并按 `resumeAction` 发起 `open_project`；`tests/test_jianying_rounds.py` 增 2 项回归、`_run` 支持状态序列 | 定向 `test_jianying_rounds.py` 通过；全量 `unittest.log`：`Ran 273 tests in 51.365s` / `OK (skipped=1)` |
| 11:12:25 | 现场快照 | `node pipeline/jy_mcp.mjs get_jianying_state '{"kind":"editor"}' 90` → `jy_state_now.log` | `projectId=draftId=E4A596BD…`、`ready=true`、`agentReady=true`、`error=close_current_project_first`、`nativePid=29216`、`taskSwitch.busy=false` |
| 约 11:13 | 现场核对 | 三线 `python pipeline/aiv.py jy <EP> status --json`；读 `session.json` | 三条线均 `next=confirm_switch`，`pending_switch` 完整、`tasks=[]`、`exports=[]`、无 `projectId` |
| 约 11:13 | 授权 | 询问是否实机切换（会动到用户当前打开的草稿） | 用户选「先跑 T01 试片（推荐）」，仅授权 T01 副本 |
| 11:13:39–11:14:16 | **实机验证** | `python pipeline/aiv.py jy "<T01副本>" confirm-switch r01` → `logs/phase6_fix/T01_confirm_switch_r01.log`（37s，按会话计时） | exit 3；日志首行 `[jy_flow] 用户已确认切换草稿 → open_project（目标工程 1A6BA342…；客户端残留 error=close_current_project_first，按 resumeAction 重试）` —— **旧版不会发起 open_project**；剪映回执「已取消关闭当前草稿，未切换草稿或开始预览。」 |
| 约 11:14–11:15 | 二次定位 | 解码 `server.mjs` 19339–19359 行 `switch()`；`Get-Process` 查剪映主窗口；补看 `cmd_confirm_switch` 现场分支 | 发现第二处死锁：用户按提示**手动关闭草稿**后 `current is None`，旧条件 `current == source` 同样不打开目标 |
| 约 11:15–11:16 | 第二轮修复 | `cmd_confirm_switch` 改为三种现场分流（原草稿 / 已手动关闭 / 未知第三方），终态以「当前工程==目标 + ready」为准；再增 1 项回归 | `tests/test_jianying_rounds.py` mtime 11:15:28；定向与全量复跑 |
| 11:15:33–11:16:23 | 验证 | `python -m unittest discover -s tests -v` → `unittest_final.log` | `Ran 274 tests in 50.451s` / `OK (skipped=1)`（修复前基线 271，中间态 273，最终 274） |
| 11:16:48 | 收尾快照 | `get_jianying_state` → `jy_state_after_switch.log`；`jy status --json` | `error` 由 `close_current_project_first` 变为 `project_switch_cancelled`，其余 10 个字段不变（`state_compare.json`：`changed_fields=["error"]`）；当前工程仍 `E4A596BD…`，`next=confirm_switch` |
| 11:17:20–11:17:43 | 归档 | 4 份实机日志复制到 `logs/phase6_fix/`；写 `docs/剪映confirm-switch死锁修复_20261223.md`；更新归档 README；复核 `git diff --stat` 并微调代码注释 | 说明文档 82 行；`jy_flow.py` +52/-13 行、测试 +52 行 |
| 11:17:49 | 同步 | `git commit` → `76dcb88`，`git push origin v3-p0` | 8 文件 +658/-13；`a9f7d8b..76dcb88`，`HEAD=origin/v3-p0` |

## 2　根因推演（代码缺陷，不是剪映故障）

### 2.1 服务端事实

剪映 MCP runtime `server.mjs`：

- `openFailure()`（约 19282 行）：`/editor/project/open` 报 `close_current_project_first` → 转成 `project_switch_required`，
  签发 `resumeAction = open_project(kind=editor, projectId=目标, confirmed=true, switchFromProjectId=当前)`；
- `annotate()`（约 17642 行）与 22474 行把 `resumeAction` 写进回执，同时写 `blockedRequest`；
- `switch()`（约 19345 行）用 `POST /editor/project/switch` 让剪映按自身保存流程关闭当前草稿再打开目标；
  用户在保存确认框点取消 → `state.error = project_switch_cancelled`（约 19365 行）。

所以 `get_jianying_state().error` 是客户端状态里**上一次尝试的残留码**，正确动作是按 `resumeAction` 再发起一次 `open_project`，而不是把 error 当成本次调用结果。

### 2.2 `cmd_confirm_switch` 三个死锁点

| # | 修复前 | 后果 |
|---|---|---|
| A | 仅 `state.error in (None, "", "project_switch_cancelled")` 才允许 `open_project` | 实测 `close_current_project_first` 被当致命错误，**根本不发起 open_project**，剪映的保存/切换流程永远不会被触发 |
| B | 终态 `error = state.get("error") or opened.get("error")`，非空即 `exit 3` | 即使切换已成功（`current == target`），残留 error 仍把成功误判为失败 |
| C | 只在 `current == source` 时打开目标 | 用户按提示手动关闭当前草稿后 `current is None`，同样不打开目标，再次死锁 |

## 3　代码改动

`pipeline/jy_flow.py`（完整 diff 见 `logs/phase6_fix/jy_flow_fix.patch`）：

```python
# 客户端 /editor/state 的 error 是「上一次」打开/切换尝试的残留码，不代表本次结果。
SWITCH_RESIDUAL_ERRORS = frozenset({"", "project_switch_cancelled", "close_current_project_first"})

def _residual(error) -> bool:
    return error is None or (isinstance(error, str) and error in SWITCH_RESIDUAL_ERRORS)
```

`cmd_confirm_switch` 在 `current != target and _residual(state.get("error"))` 时按三种现场分流：

1. 仍停在已授权的原草稿 → 按 `resumeAction` 调 `open_project(confirmed=true, switchFromProjectId=source)`，原样保留 `switchToken` 等回执参数；
2. 用户已手动关闭草稿（`current is None` 且 `ready is False`）→ 普通 `open_project(kind, projectId, hostConversationId)`，**不关闭任何工程**；
3. 未知/第三方工程 → 不切换，保留现场。

终态判定改为「当前工程 == 目标 + ready」为主，只有**非残留（未知/致命）**错误才阻断；诊断仍打印客户端 error 原文。
`resumeAction` 目标/来源工程一致性校验、`pending_switch` 本轮匹配、防重复提交、`blockedRequest` 参数沿用均保留。

`tests/test_jianying_rounds.py` 新增 3 项回归：

- `test_close_current_project_first_residual_retries_open_project`
- `test_residual_error_after_manual_switch_does_not_block`
- `test_manually_closed_draft_reopens_target_without_switch_args`

`_run` 支持状态序列与参数记录，可断言 `open_project` 是否发起及其参数。

## 4　验证证据

| 项 | 结果 | 原始日志 |
|---|---|---|
| 单测基线 / 中间态 / 最终 | 271（`logs/env_before/07.log`）→ 273（`unittest_mid_273.log`，51.365s）→ **274（`unittest_final.log`，50.451s）**，均 `OK (skipped=1)` | `logs/phase6_fix/unittest_*.log` |
| 修复生效的实机证据 | T01 试片 `confirm-switch r01`，exit 3；日志首行证明 `open_project` 已发起且携带目标 `1A6BA342…` 与残留 error 诊断 | `logs/phase6_fix/T01_confirm_switch_r01.log` |
| 客户端回执 | 「已取消关闭当前草稿，未切换草稿或开始预览。」；`error` 由 `close_current_project_first` → `project_switch_cancelled` | `jy_state_now.log`、`jy_state_after_switch.log`、`state_compare.json` |
| 状态对比 | 11 个关键字段中**仅 `error` 变化**；`projectId`/`draftId` 仍 `E4A596BD…`，`ready`/`agentReady`/`agentSessionReady` 全 true，`activeTaskId`/`openingProjectId` 空，`taskSwitch.busy=false` | `state_compare.json` |
| 现场完整性 | `jy status` 仍 `next=confirm_switch`；`session.json` 的 `pending_switch` 保留、`tasks=[]`、`exports=[]`、无 `projectId` / `pending_edit` / `pending_export` | `logs/phase5/status_*.log`、`T01_status_after_submit.log` |
| 代码改动 | `jy_flow.py` +52/-13；`tests/test_jianying_rounds.py` +52/-1；`git diff --check` 无空白错误 | `logs/phase6_fix/jy_flow_fix.patch` |
| 命令账本 | 8 条命令的退出码/耗时/日志路径 | `logs/phase6_fix/cmd_summary.tsv` |

## 5　四态结论

**实机通过（在本机真实执行）**

1. 代码修复后 `confirm-switch` 确实发起 `open_project`（旧版不发起），死锁点 A 解除；
2. 全量 274 项单测在本机真实运行通过（skipped=1 为可选 pyJianYingDraft 用例）；
3. 防重复提交与现场保留：失败后 `pending_switch` 完整、无新建工程/任务/导出；
4. 只读状态核对与修复前后字段对比可复现；
5. `git diff --check`、提交与推送一致性核对。

**模拟通过（单元测试内以假 MCP 状态驱动，非实机客户端）**

1. 残留 `close_current_project_first` 仍发起切换并绑定目标；
2. 手动切换后残留 error 不阻断成功终态；
3. 手动关闭草稿走普通 `open_project`、不带 `switchFromProjectId`/`confirmed`。

**失败**：无代码级失败、无单测失败、无 ComfyUI/生成任务失败。T01 `confirm-switch` 的 exit 3 属**外部 GUI 阻塞**，不计为程序缺陷（见下）。

**未测试 / 受阻**

1. 剪映客户端「保存并关闭当前草稿」确认框的用户侧确认 —— `/editor/project/switch` 的 GUI 安全门，服务端轮询 60s，代码不应绕过；
2. 因此 `r01`–`r04` 分轮剪辑、任务 `poll` 恢复、正式/人工 MP4 导出、`verify`、`deliver`、`07_交付` 六项清单与成片实测时长仍未测；
3. 「用户手动关闭草稿后普通 `open_project`」路径仅单测覆盖，未实机；
4. ep_01 / ep_05 两线的 `confirm-switch` 未执行（授权范围仅 T01 试片）。

## 6　剩余阻塞与下一条安全命令

服务端 `switch()` 明确不会自动关闭当前草稿，Agent 不应强制点击用户界面确认按钮。用户需在剪映里二选一：在保存确认框点「确认」（再次执行时弹出），或手动保存并关闭当前草稿 `E4A596BD…`（也可直接打开目标工程 `1A6BA342…` T01 / `52C9AB37…` ep_01 / `C7A49E4A…` ep_05）。

之后在仓库根目录重跑：

```bash
python pipeline/aiv.py jy "<T01 回归副本路径>" confirm-switch r01
python pipeline/aiv.py jy "<T01 回归副本路径>" status --json
```

成功时命令会自动绑定目标工程、把本轮需求作为续轮提交；随后按 `jy status --json` 的 `next` 逐轮
`submit` / `poll` / `export` / `check`，r04 后 `verify` 并 `deliver`。每步重查状态，勿重复 submit。

## 7　日志与证据索引

| 文件 | 内容 |
|---|---|
| `logs/phase6_fix/T01_confirm_switch_r01.log` | 修复后首次实机 `confirm-switch r01` 完整回执（9 行） |
| `logs/phase6_fix/jy_state_now.log` / `jy_state_after_switch.log` | 修复前后 `get_jianying_state` 完整 JSON |
| `logs/phase6_fix/state_compare.json` | 11 字段前后对比，标记唯一变化字段 |
| `logs/phase6_fix/unittest_mid_273.log` | 第一轮修复后 273 项全量单测完整输出 |
| `logs/phase6_fix/unittest_final.log` | 最终 274 项全量单测完整输出 |
| `logs/phase6_fix/jy_flow_fix.patch` | `a9f7d8b..76dcb88` 的代码 + 测试 diff（145 行） |
| `logs/phase6_fix/cmd_summary.tsv` | 8 条命令的退出码/耗时/日志路径 |

相关的复测期现场证据仍在 `logs/phase5/`；问题状态见 [问题清单](执行日志原文_20261223_V3交付时长角色复测/问题清单.md) 的 P1/P2/P12。

## 8　合规声明与同步结果

本轮未强制关闭草稿、未删除会话、未新建工程、未签发剪辑任务、未导出 MP4、未自动发布、未扩大批次、未代签审批门；
复测当时的报告与一页汇报**不改写事实**，只在末尾追加「事后修复」注记指向本文。

提交 `76dcb88`（`a9f7d8b..76dcb88`，2026-12-23 11:17:49）含 8 文件 +658/-13，已推送 `origin/v3-p0`；
本次追加的完整执行日志、说明补章、问题清单/索引/汇报的修复注记与 4 份补齐证据随后同步。
`*.mp4` / `*.wav`、`isolated/` / `lab/` / `drafts_output/` 本地副本与模型权重仍按 `.gitignore` 排除。
