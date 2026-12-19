# v2.0 Pilot 打通：日志驱动的修复与剪映分轮设计（2026-12-19）

> 目的：让 v2.0 批量流程在 WIN-4090D 上一次跑通 Pilot。Mac 端只做流程设计、读 Windows 日志、修代码；
> 全部 Stage 0~5 与 4 个 Gate 在 4090D 上执行（执行提示词见 `Windows执行提示词_20261219_v2Pilot实跑.md`）。
> Pilot 分两步：**第一步只用 `photo_crop`**（实拍裁首帧）验证主链 H3 出片 → ASR 质检 → 变速 → 剪映导出；
> **第二步单独测 `comfy_i2i`**（Z-Image-Turbo 图生图把角色融进真店）。

## 1. 证据：日志里看到的问题

| # | 现象 | 来源 | 影响 |
|---|---|---|---|
| 1 | ComfyUI 产物名 `cell_01_00001_.png`，`link`/`sheet` 只认 `cell_01.png` → 必报「缺设定图」 | Mac 干跑复现 | Stage 3 走不通 |
| 2 | 只要有 `photo_crop` 格，`sheet` 必失败（它找设定图而不是实拍图） | Mac 干跑复现 | Gate 4 无拼图可看 |
| 3 | 含字照片被直接当首帧/图生图底图（ep_01 shot_03 photo_07 右墙标牌被居中裁保留）；`safe_crop_note` 只是备注从未生效；亮屏被 i2v 重绘成假 UI | 干跑 + 12-18 E-video 复盘 | 成片出现乱码招牌 |
| 4 | i2i 工作流缺 `ModelSamplingAuraFlow`（E-video 已验证的工作流有）；种子硬编码 2026140x，不同集同格位撞种子 | 代码对比 | 画质/构图雷同 |
| 5 | 004 的 shot_02 三次「多出人声」不通过，按现匹配算法重放日志里的听写**全部判通过**——约 22 分钟 GPU 白烧 | 004 run.json 重放 | 浪费卡时 |
| 6 | run `015432` 一开始就用上次已失败的 seed 20261503 重出，得到同一条片同样失败（5.5 分钟） | 004 run.json | 浪费卡时 |
| 7 | 剪映 `native_bridge_unavailable` 只能完全重启剪映解决；判据是 `%TEMP%/infinite-canvas-native-bridge.json` | 12-08~12-19 日志 | 环境就绪最大耗时 |
| 8 | 字幕写「单字宽 40–46px / 字号 14–16」＝ 12 号字区间：渲染在位但用户看不见 | 12-19 字号 12 事故 | 返修 |
| 9 | 一次性大需求只落地「落轨」，叠化、字幕、BGM 各返工一轮（004 共 6 轮）；BGM 不给附件选错曲；`jianying_request.json` 附件是字符串（实际要 `{path,name}`）；requestId `edit-日期-00N` 跨集撞号；同名导出被静默加 UUID 后缀 | 004 state + E-video 记录 | 剪映是最大返工源 |

## 2. 修复（P0）

1. **拼图 / 回写认 ComfyUI 原名**：`storyboard.find_cell_image` 先找 `cell_XX.*`，否则取 `cell_XX_*` 最新一张；`sheet` 逐格出缩略图再 tile，`photo_crop` 格直接用实拍（按安全框）。
2. **安全裁切框 `safe_crop`**（`pipeline/safe_crop.py`）：照片级 `{x,y,w,h}`（0~1 比例），镜头级 `ref_crop` 可覆盖。
   - Stage 0 `validate`：格式错误报错；含字 + 生成用途 + 无框给提示；亮屏算含字。
   - Stage 2 `compile`：含字照片无框用于 `photo_crop`/`comfy_i2i` 直接拒绝；`photo_crop` 无 `ref_photo_id` 拒绝；框写进 `story_cards` 的 beat。
   - Stage 3：`link`/`sheet` 先裁框再 cover 缩放；`comfy_i2i` 底图在本地先裁好放 `t2i_workflows/refs/`，清单 `stage` 字段给出要上传的绝对路径。
   - i2i 工作流补 `ModelSamplingAuraFlow(shift=3)`；种子取 `story_cards.seed_base`（按集错开）。
3. **坏 seed 不再重用**：QA 判 fail 的 seed 记入 `shots.json` 的 `failed_seeds`，每次生成前顺延。
4. **旧片先重判**：片 + 听写都在、上次 fail、且听写不早于片子 → 用当前算法 `qa_shot.replay` 重判；通过就跳过生成。仍不通过则记坏 seed 并按原因调整提示词。
5. **`bridge.py check` 增加剪映桥接注册检查**：注册文件是否存在、记录的 pid 是否存活（不读 token、不计入 ready 结论、不自动重启剪映）。
6. **字号**：两行字幕写死 20（下限 18，禁止 12），导出画面单字高约 75px。

## 3. 剪映分轮（P1）

### 3.1 四轮
| 轮次 | 方式 | 内容 | 附件 | 验收重点 |
|---|---|---|---|---|
| r01 | new | 素材落轨 + 段间 0.15s 叠化 + 片头静帧 + 门头尾卡；不加字幕/BGM | 片头、fast_XX、尾卡 | 规格、时长、叠化无黑场无硬切、尾卡稳定 |
| r02 | followup | 只加 2 条最长字幕，字号写死 | — | 2 条字幕像素 ≥2000、行高 ≥60px |
| r03 | followup | 其余字幕 + 尾卡字幕，已有 2 条完全不动 | — | 全部字幕 + 尾卡字幕 |
| r04 | followup | 1 条 BGM 连续铺满、-26dB、末 0.4s 淡出 | BGM 同款曲 | BGM 在位（尾卡区间 > -50dB）、峰值 ≤ -1.5dB |

每轮 prompt 自洽（续轮先写「工程现状，全部保持不动」）、要求 Agent **不要自己导出**（导出由脚本调 `export_video`）。
没有字幕时跳过 r02/r03；没有剩余字幕且无尾卡字幕时跳过 r03。

### 3.2 命令与文件
```
python pipeline/edit_plan.py <ep>/05_ComfyUI工作流/shots.json          # -> 06_剪映工程/rounds/
python pipeline/jy_flow.py submit <ep>/06_剪映工程/rounds/rNN_request.json
python pipeline/jy_flow.py export <ep>/06_剪映工程/rounds/rNN_request.json
python pipeline/verify_export.py  <ep>/06_剪映工程/rounds/rNN_request.json
```
`06_剪映工程/rounds/`（整目录进 git）：`rNN_<主题>.md` 需求、`rNN_request.json` 提交参数与 `expect`、`index.md`、
`session.json`（projectId / hostConversationId / 每次提交与导出回执）、`rNN_verify.json|md` 与 `rNN_verify/strip_XX.jpg`。
重跑 `edit_plan.py` 时旧 `rounds/` 整体归档为 `rounds_<时间>/`。

### 3.3 `jy_flow.py`（移植 E-video `jianying_flow.py`，传输层用本仓 `jy_mcp.mjs`）
- requestId 每次新生成：`aiv-<项目指纹>-<轮次>-<类型>-<时间>-<随机>`。
- 续轮：`get_agent_sessions(resumeBoundSession=true)` → `submit_task(contextVersion, agentSessionId)`，不带 `name`；`agent_context_changed` 自动重取重提 1 次。
- `project_switch_required` → 存回执、退出码 3；**须先向用户说明并获确认**，再 `confirm-switch`。
- 导出标题带时间戳写到 `07_交付/剪映轮次/`，按回执路径或文件名前缀找到导出文件，记入 session。
- 退出码：0 终态，2 错误/未受理，3 需用户确认切换，4 等待超时（`poll` 续跟）。

### 3.4 `verify_export.py`（标准库 + ffmpeg，移植 subtitle_check / video_qa 判据）
spec（720×1280/24fps/有音轨）、时长（±0.5s OK，±1.5s WARN）、每个叠化点（黑场 FAIL / 单帧突变疑似硬切 FAIL / 前后画面太像 WARN）、
尾卡稳定（亮度偏离中位数 >25% FAIL）、字幕（字色 #F8F9FA 像素 ≥2000 且行高 ≥60px；字幕轮默认以 r01 导出为基线，只数新出现的白色像素，排除白墙误判）、
BGM（尾卡区间平均音量）、峰值（BGM 轮超 -1.5dB 为 FAIL，附本地 `-c:v copy` 降增益命令）。

## 4. 未在 Mac 上验证、留给 4090D 的
- 剪映 MCP 真实回执字段（`resumeAction` / `blockedRequest` / `videoPath`）与 `confirm-switch` 全流程；
- `verify_export.py` 在真实成片上的阈值（尤其硬切判据与字幕基线）；
- `failed_seeds` / 重判在真实 run-project 中的表现；
- `comfy_i2i` + 安全框底图的实际融合观感（第二步）。

## 5. 未做 / 后续
- 剪映 `jy_follow.mjs` / `jy_export.mjs` 保留为底层工具，未加 `--save`（由 `jy_flow.py` 统一记录取代）。
- `subtitle_check diff`（返修轮带外回归检查）未移植；需要时按 `本地归档_E-video/脚本库/subtitle_check_字幕验收.py` 补。
