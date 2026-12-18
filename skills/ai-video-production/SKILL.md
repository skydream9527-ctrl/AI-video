---
name: ai-video-production
description: 为 D:/video（AI-video）仓库提供竖版 AI 短视频从需求、脚本、剧情卡、设定图、shots.json、MiniMax H3 出片、剪映剪辑、变速、交付归档到 GitHub 同步的全流程作业规范与提示词体系。This skill should be used when 用户要新建视频项目、制作或重做一条探店/门店宣传短视频、写需求 brief 与口播脚本、填 shots.json 提示词或剧情卡、跑 ComfyUI 工作流、配置语速与变速、做剪映字幕 BGM 门头尾卡、质检交付、写工作日志或同步仓库时。
agent_created: true
---

# AI 短视频制作全流程（从立项到交付同步）

## 目的

把 ComfyUI（MiniMax H3 音视频联合生成）+ 剪映专业版（MCP 自动化）+ 本地 ffmpeg 兜底的生产流水线，
固化为一套可复现的作业流程：每条视频一个 `视频项目/00X_…/` 目录，`shots.json` 是唯一数据源，
全流程的文本资产（流程、脚本、提示词、日志、文档、Skill）随代码一起进 GitHub。

## 何时使用

- 新建视频项目、从 brief / 口播脚本开始做一条新片，或复用旧项目改版；
- 需要写 `shots.json`、剧情卡 `story_cards.json`、剪映剪辑需求文档等提示词资产；
- 需要跑 ComfyUI 出片、变速、剪映拼接导出、本地电平校准、质检交付；
- 需要收尾归档：写工作日志、更新 README/检查报告、提交并推送 GitHub。

## 三条铁律（开工前先确认）

1. **顺序铁律**：探店 / 门店宣传必须按「门头·门牌 → 店的环境 → 再进入情节」逐步递进，
   不许开场切店内深处、不许环境还没交代就进包袱。详见 `references/门头递进铁律.md`。
2. **语速铁律**：当前默认 **1.7x 后期变速**（`local_speedup.py`，比上一版 1.5x 更快），
   生成阶段 `dialogue_style` / `audio_prompt` 保持正常语速、清晰咬字；
   快节奏全部交给后期变速，禁止生成提速叠加后期变速。详见 `references/语速与变速联动.md`。
3. **数据源铁律**：`shots.json` 是唯一数据源；台词必须由 H3 原生出声、口型对齐，
   禁止剪映配音 / TTS / 朗读 / 变声 / 静音主视频原声；生成画面不出任何文字、不带 BGM。

## 九阶段创作框架

无论使用实拍素材还是 AI 生成素材，都按以下逻辑顺序推进，并让每一步留下可检查产物：

`素材输入 → 情节设计 → 角色设计 → 对话设计 → 场景融合 → 分镜设计 → 分镜生成视频 → 剪辑合成 → 完整交付`

物理目录仍映射到现有 `01–07` 结构；详细映射、模板和恢复命令见
`docs/单条视频生产框架_v2.md`。新项目优先执行：

```bash
python pipeline/flow.py init "视频项目/00X_新片"
python pipeline/flow.py ingest "视频项目/00X_新片" <原始图片/照片/视频...>
python pipeline/flow.py status "视频项目/00X_新片"
```

## 全流程 12 步

| # | 阶段 | 关键动作 / 命令 | 产物 | 通过条件 |
|---|---|---|---|---|
| 0 | 环境与仓库自检 | `python pipeline/bridge.py check`、`python pipeline/ffmpeg_path.py`、`git status -sb` | 自检结论 | ComfyUI 8188 通、ffmpeg 命中、工作区干净 |
| 1 | 立项建骨架 | 新建 `视频项目/00X_…/`，建 01–07 子目录（空目录放 `.gitkeep`） | 项目目录 | 目录齐、`shots.json` 尚未写死 |
| 2 | 脚本与思路 | `idea/` 下先定思路 → `01_需求与脚本/需求brief.md`、`口播脚本.md`、`示例参考.md` | brief/脚本 | 动线符合门头递进、卖点由浅入深、事实有出处 |
| 3 | 剧情卡与设定图 | `storyboard.py validate/tasks/sheet/link`（无卡时用 `scaffold`） | `story_cards.json`、9/16 幅设定图、544×960 首帧 | sheet 总览人物/场景一致、无乱码文字 |
| 4 | 写 `shots.json` | 按 `references/提示词规范.md` 填 `spec/characters/dialogue_style/speedup/shots` | `05_ComfyUI工作流/shots.json` | `speedup.factor=1.7`、三块提示词分工正确、台词避开首尾 0.5s |
| 5 | 生成工作流 | `build_workflows.py --shots … --i2v`（自动先跑 `check_shots.py` 校验）；`bridge.py stage <首帧>` | `wf_h3_i2v_shot_XX_api.json` | 243 帧 / 24fps / 544×960、首帧已上传 |
| 6 | 串行出片 | `bridge.py run-project <shots.json> --i2v`：上传首帧 → 串行出片，一次一条；显存吃紧加 `--asr-device cpu` | `shot_01..03.mp4` | 三段全部产出，verdict=pass 的段落自动跳过（unchecked 不算通过），可中断续跑 |
| 7 | 生成段质检 | 同一条命令内的 `qa_shot.py`：ASR 听写（默认开 VAD）后做字符级对齐 + `03_分镜/qa/` 抽帧拼图；算法调整后可用 `--replay-asr` 基于缓存重判 | `03_分镜/qa/shot_XX.asr.json`、`试跑记录.md` | 缺句/含混换 seed 重出；实质性多出人声先加强静默约束再换 seed；同音字、ASR 拆段和不足阈值的短语气词不得误判为额外台词；口型、乱码文字、互按需目视拼图 |
| 8 | 整体变速 | 同一条命令：按 `shots.json` 的 `speedup.factor` 调 `local_speedup.py`，变速后再听写 | `fast/fast_01..03.mp4`、`qa/fast_XX.asr.json` | 画面/原声/口型同步、不变调、无吞字 |
| 9 | 剪映剪辑 | `edit_plan.py <shots.json>` 自动算剪辑计划并生成 `剪辑需求.md` + `jianying_request.json`（同日重跑轮次递增、旧版归档；BGM/尾卡先本项目后 `_系列共享/`）→ `jy_mcp.mjs` / `jy_follow.mjs` / `jy_export.mjs`，每轮只做 1–2 类操作 | 剪映导出 mp4 | 顺序拼接、片头真实门头静帧、字幕/BGM/叠化/门头尾卡到位 |
| 10 | 本地兜底 | `local_finish.py`、`local_tail_v2.py`、`local_brandcard_v1.py`；必要时 `-c:v copy -af volume=-2dB` | 干净成片 | 720×1280 / H.264+AAC、峰值约 -2dB |
| 11 | 交付 | `07_交付/final_…_720P.mp4` + `质检报告.md` | 交付件 | 按实测（只信实测）逐项勾检 |
| 12 | 日志与同步 | 追加 `.workbuddy/memory/YYYY-MM-DD.md`、更新 README/检查报告、`git add/commit/push` | 提交 | `git rev-parse HEAD` == `origin/main`，工作区干净 |

每步的命令、目录骨架、检查点与常见坑见 `references/全流程作业手册.md`。

## 执行纪律

- ComfyUI 显存一次只够一条任务，提交必须串行；每段 ASR + 抽帧质检通过后再提交下一段。
- H3 帧数落 **17k+5** 网格（243 帧 @24fps = 10.125s）；语音实际起始比提示词预定晚约 **1.1s**，
  剪映字幕一律按变速后 ASR 实测时间排。
- 生成阶段一律 `no background music`；字幕与 BGM 由剪映出，BGM 单条连续、约 -26dB、不 ducking。
- 事实边界：只用示例视频口播转写、用户给的示例提示词、门店实拍三个来源能确认的内容；
  不编造地址、电话、营业时间、优惠数字；店名不进生成画面。
- 生成类媒体（mp4/wav/qa 抽帧 png 与 asr.json/过程稿/`_work`/`output`、示例视频与引用素材）按 `.gitignore` 不进 git；
  只跟踪代码、`shots.json`、剧情卡、工作流 JSON、脚本、提示词、日志与文档；
  **例外**：通过版抽帧小图 `qa/*_sheet.jpg`（≤280KB）与 `runs/` 下 run.json/console.log 进 git，供 Mac 端 Review。
- 执行记录纪律：run-project 自动落 run.json（机器ID/GPU/commit/逐段 verdict），不许手改；
  试跑记录.md 只记结论与经验；Windows 执行机必须设 `AIVIDEO_MACHINE_ID`（见 `docs/机器与分工.md`）；
  同一项目同一时间只在一台 Windows 上跑。
- 收尾必写当日工作日志；用户明示的长期约定写进 `.workbuddy/memory/MEMORY.md`。

## 版本与调优记录

- v1.0：固化现有 12 步全流程；基线 `speedup.factor=1.5`，探店按门头 → 进店 → 功能区 → 体验 → CTA 递进。
- v1.1：语速升级 **1.5x → 1.7x**（连带时长/叠化/字幕/BGM/台词容量一起改）；
  开场顺序细化为 **门头·门牌 → 店的环境 → 再进入情节**，并写死与"生成画面不出文字"的冲突处理方式。
- v1.2（2026-12-16 第二期检查落地）：老项目 lines 自动回填 + verdict=unchecked 不算通过；
  重出按失败原因分流（多出人声先加强静默约束）；台词匹配加时序约束防抢片段；
  听写默认开 VAD、支持 `--asr-device cpu` 与自动降级；fast 段续跑跳过；`--only` 只刷新所选 fast 段；
  edit_plan 轮次递增留档 + 系列共享 BGM/尾卡 + `tail_subtitle` 尾卡字幕；字体统一探测；
  check_shots 补中文加速禁词与第一镜头递进 warning。详见 `项目检查报告_20261216.md`。
- v1.3（2026-12-16 多机协作落地）：新增 `docs/机器与分工.md` + `docs/协作SOP.md`（四机注册表、
  Mac→Windows→Review 循环、提示词模板）；`pipeline/runlog.py` 结构化运行记录（run.json + console.log，
  失败/中断也落盘）；通过版抽帧小图 `qa/*_sheet.jpg` ≤280KB 进 git；`run_workflow` 可选 meta 回写 prompt_id。
- v1.4（2026-12-18 单条视频框架整理）：新增 `docs/单条视频生产框架_v2.md` 与 `pipeline/flow.py`
  （`init/ingest/status`），显式覆盖素材输入、情节、角色、对话、场景融合、分镜、生成、剪辑和交付；
  `qa_shot.py` 改为全局字符对齐，修复同音字、ASR 拆段和短语气词导致的“多出人声”误判，并支持 `--replay-asr`。

## 资源

- `references/全流程作业手册.md`：12 步详细命令、目录骨架、剪映分轮交接规则、复现命令与坑表。
- `references/提示词规范.md`：剧情卡 lock 规则、`kf/motion/audio` 三块分工、`audio_prompt` 模板、剪映需求模板、规避清单。
- `references/语速与变速联动.md`：1.15x → 1.5x → 1.7x 演进、1.7x 连锁参数表、台词容量与验收。
- `references/门头递进铁律.md`：门头/门牌 → 环境 → 情节的段内分配、片头静帧与尾卡处理、质检清单。
- 仓库级：`README.md`（流程与命令）、`pipeline/docs/剧情卡设定图工作流.md`、`项目检查报告_20261213.md`、
  `全流程汇总_流程_日志_提示词.md`（旧机器归档，路径失效，仅作提示词体系经验参考）。
- 创作方法子 Skill：`skills/promo-video-pipeline/`（探店脚本方法、卖点提炼、小情节设计与 005 定稿方案）；
  写 brief 或 `shots.json` 前先读其 `references/探店宣传_脚本与思路.md`。
