# AI-video 短视频生成流水线

[文字创意库](library/index.html#stories) · [奇想季两条 34 秒样例](idea/顺风顺水_奇想季/README.md) · [故事创作流程](skills/ai-video-production/references/故事创作.md)

自动成片默认输出 **1080×1920 / 24 fps**。剧情用 SeedVR2，门头与叠化区用 FFmpeg Lanczos，拼接后再加字幕和混音。首次使用请参阅[模型安装、缓存与续跑](skills/ai-video-production/references/08_剪映剪辑.md)。

H3 保持原有生成设置。需要对照测试时，可在支持 BlockSparseAttention 的环境里用 `spec.h3_attention = "sol"` 启用 SOL。运行 `python pipeline/h3_compare.py API_JSON NEW_DIR` 可生成四组对照工作流。用 `python pipeline/preview_1080.py INPUT_720_MP4 NEW_DIR` 可单独制作 FFmpeg 放大预览。

ComfyUI（MiniMax H3 音视频联合生成）出片段，本地 ffmpeg 按时间线渲染正式成片（叠化、字幕、配乐、尾卡、电平），
剪映专业版用于可选的人工精修。每条视频一个目录。创意源写在 episode.json，运行账本写在 state.json。

当前排产见[批量生产与创意复核](docs/批量生产与创意复核_20261226.md)和[顺风顺水第二批 17 镜](examples/v3test20_batch2/README.md)。64 GB 单卡主机可按集并行编译和渲染，分别试用 `--stage compile --jobs 2`、`--stage edit --jobs 2`。首帧和 H3 串行。收稿统计用 `python pipeline/aiv.py library audit --industry 洗浴SPA`。

[第三阶段操作说明](skills/ai-video-production/references/逐镜时长与跨机剪辑.md) 包含逐镜时长、可选实拍动效、剪映按需准备及跨机只读检查。已有时间线可用 `python pipeline/aiv.py check-edit EP` 核对本机素材。

## 环境准备

Windows 下如果 `python` 指向 Microsoft Store 占位程序，可在仓库根目录用 `.\aiv-python.cmd pipeline/bridge.py check`。后续命令也可把开头的 `python` 换成 `.\aiv-python.cmd`。它依次查找仓库的 .venv、当前 WorkBuddy Python 和系统 Python，只在本次运行启用 UTF-8。

| 依赖 | 要求 | 本机说明 |
|---|---|---|
| Python | ≥ 3.10。听写需 `faster-whisper`，邻帧修补需 `numpy`，见 `requirements.txt` | 流水线在 Windows 台式机运行，ComfyUI 自带 venv 可直接用 |
| Node.js | ≥ 18（剪映 MCP 脚本为 ESM，见 `package.json`） | 任意 Node 18+ 即可 |
| Git | 任意近期版本 | 版本管理与 GitHub 同步 |
| ffmpeg | 渲染正式成片必需。`bridge.py check` 检查 libx264、aac、tile、xfade、amix normalize 和 ass（libass 烧字幕）。画内字幕修补另需 delogo。Homebrew 默认版不含 libass，只能渲染无字幕的片子 | 优先选能力齐全的版本。同等条件下按 `FFMPEG` → PATH → `FFMPEG_DIRS` → 内置目录查找。内置目录包括 `%LOCALAPPDATA%\AIVideoTools\ffmpeg\bin`。用 `python pipeline/ffmpeg_path.py` 查看命中路径 |
| ComfyUI | 运行在 `http://127.0.0.1:8188`，已装 MiniMax H3 节点与模型 | 共享目录自动探测：`COMFYUI_SHARED` → `%LOCALAPPDATA%\Comfy-Desktop\ComfyUI-Shared` → `C/D/E/F/G:\Comfy-Desktop\ComfyUI-Shared` 与 `X:\ComfyUI-Shared`。两台 Windows 路径可以不同 |
| ComfyUI 自定义节点（3080 12GB / 4090D 24GB 都要装） | `AIVideoH3MemoryBridge` | 把 `pipeline/comfyui_nodes/ai_video_h3_memory_bridge.py` 放入 ComfyUI `custom_nodes/`。工作流在文本/首帧编码完成后卸载文本编码器与 VAE 再采样；未安装会报未知节点。`python pipeline/bridge.py check` 会检查该节点是否已加载 |
| 字幕字体 | 任一中文 ttf/ttc | 按 `FONT` → 微软雅黑 → 黑体 → 宋体 → `pipeline/fonts/` 查找。字号按字体度量换算，换字体后单字高不变 |
| 剪映专业版 + JianyingHubMCP（可选，人工精修用） | 完整启动过一次客户端 | 以 `%LOCALAPPDATA%\JianyingHubMCP\runtime-builds\*\server.mjs` 为准，可用 `JIANYING_MCP_SERVER` 覆盖。旧的 `shared-backend.json` 不再作为自检通过条件 |
| pyJianYingDraft（路径 A 草稿） | 0.3.1 及 `pymediainfo`/`imageio`/`uiautomation`/`pillow`/`comtypes` | `aiv.py draft` 在 Python 默认搜索路径和 `PYTHONPATH` 之后自动查找 `%LOCALAPPDATA%\AIVideoTools\pydeps`，仅新建草稿 |

### 本机配置（2026-12-26 实测，WIN-4090D）

| 部件 | 实测配置 |
|---|---|
| 系统 | Windows 11 专业版 10.0.26300 |
| CPU | Intel Core i9-14900KF（24 核 / 32 线程） |
| 主板 | Gigabyte Z790 AORUS ELITE AX ICE |
| 内存 | 64 GB（4 × 16 GB G.Skill DDR5-4800，`F5-6400J3239G16G`） |
| 显卡 | NVIDIA GeForce RTX 4090 D 24 GB（驱动 621.24 / CUDA 13.5） |
| 页面文件 | `D:\pagefile.sys` 84 GB |
| ComfyUI | v0.42.1（`D:\comfyui01\ComfyUI (1)\ComfyUI`，torch 2.12.1+cu130，`AIVideoH3MemoryBridge` 已加载） |
| ffmpeg / 字体 | `%LOCALAPPDATA%\AIVideoTools\ffmpeg\bin\ffmpeg.exe`（含 libass）/ 微软雅黑 `msyh.ttc` |
| 仓库路径 | 当前 `E:\video`（此前登记 `D:\video`） |

> 配置更新说明：相较 [项目检查报告_20261216](archive/检查报告/项目检查报告_20261216.md) 记录的「32 GB RAM + 37.5 GB 页面文件」，本机已升级为 **64 GB RAM + 84 GB 页面文件**，并补齐 CPU、主板与系统实测值。2026-12-26 实测 `python pipeline/bridge.py check`：ComfyUI + ffmpeg + 字幕字体均就绪，可以出片并渲染成片。

## 仓库地图

```
pipeline/
  aiv.py               # 新批量项目统一入口，子命令支持 --json
  orchestrator.py      # 逐批调度、恢复与看板
  creative.py          # 候选评分、重复检测、重点覆盖和备用池
  library.py           # 跨门店灵感库：校验、检索、生成浏览页
  render_ffmpeg.py     # 正式成片：按 timeline.json 逐帧渲染画面、字幕和混音，验收后等待审阅
  subtitle_font.py     # 查找字幕字体并读取族名与高度，供 ASS 字号换算
  editing.py           # 剪辑依据校验，以及可选的剪映分轮、草稿、素材包和本地粗剪
  jy_progress.py       # jy EP status 从本地回执恢复轮次、任务号及下一步
  duration.py          # 企划片长与预演、实测时间线、导出 MP4 的对照和硬范围检查
  cast_review.py       # cast-review EP1 --compare EP2 按角色汇集跨镜画面与原速对白
  delivery.py          # 校验导出、留存审阅依据和正式交付
  media.py             # 按单集显式推送、恢复和核对 NAS 媒体
  store_intake.py      # 门店资产入库与视觉建档（Stage 0：init/ingest/validate/summary，产出 store_profile.json 与 cast_bible.json）
  campaign.py          # 10~20 条战役批量策划、防同质化校验、总企划表渲染、进度看板；compile / compile-all 命令入口
  campaign_common.py   # 战役与编译共用：叙事模板、节奏档位、episode.json 骨架、JSON 读写
  episode_compiler.py  # 单集编译（episode.json → shots.json + story_cards.json + 审阅单.md）：应用 overrides → 跑全部规则 → 无 error 才写
  overrides.py         # episode.json 镜头级 overrides（修复写在创意源里，重编译不丢；每条必须带 reason）
  provenance.py        # 编译产物来源哈希 compiled_from + 防手改（旧 shots.json 有额外改动时拒绝覆盖，--force 先备份）
  rules.py             # 规则即代码：R-H3-01 台词恰好一次 / R-H3-02 句间静默 / R-H3-05 人数锚 / R-IMG-01 生图正向无否定 / R-SUB-01 字幕不重叠；list --md、scan
  state.py             # 执行账本 <集>/state.json：seed、质检结论、静默加强、变速记录（run-project 不再回写 shots.json）
  store_locator.py     # 门店定位：向上找 store_profile.json，或单条项目 project.json 的 store_ref
  baseline.py          # 回归样片基线：capture 采集 / compare 对比（退出码 1 = 有回退）
  bridge.py            # ComfyUI(HTTP) ↔ 剪映(MCP) 桥接：check/stage/run/run-project
  flow.py              # 单条视频九阶段框架：init [--store 门店]/ingest/status（--store 写 project.json + episode.json 骨架）
  runlog.py            # 结构化运行记录：run-project 自动落 run.json + console.log（机器ID/GPU/commit/逐段verdict）
  ffmpeg_path.py       # ffmpeg 统一探测与时长读取（所有本地脚本共用，消除硬编码）
  h3_prompt.py         # 镜头写了 h3_action 时，编译成 MiniMax 官方首帧生视频格式（R-H3-07）
  visual_review.py     # 逐镜记录原片、变速片的画面复核，换片后旧结论失效
  build_workflows.py   # shots.json -> H3 ComfyUI API 工作流（T2V / I2V，全项目唯一入口，生成前自动校验）
  check_shots.py       # shots.json 校验：帧数网格、变速倍率 [1.0, 2.0]、模板化门头校验、事实边界禁词、人物描述逐字一致、字幕文本与语音锚点
  preflight.py         # 脚本/分镜阶段剪映可剪辑性预检（只读、不出片）：字幕两行/锚点/镜头数 + 预演 4 轮需求、尾卡与 BGM 时长、目标总长
  qa_shot.py           # 逐段质检：ASR 字符级对齐（缺句 / 含混 / 实质性多出人声）+ 抽帧拼图；支持 --replay-asr 用缓存重判
  edit_plan.py         # 按实测时长与听写结果自动算剪辑计划（含片头 opening_card、尾卡与尾卡字幕），输出时间线和独立验收要求
  jy_rounds.py         # 剪映 4 轮需求：r01 画面骨架 → r02 字号校准 → r03 字幕补齐 → r04 BGM（本地预检字符/附件上限）
  jy_flow.py           # 剪映分轮提交/导出：唯一 requestId、续轮 resumeBoundSession、切换草稿需用户确认、导出不撞名
  verify_export.py     # 成片验收（ffmpeg 成片与剪映导出共用）：规格/时长、叠化无黑场无硬切、尾卡稳定、字幕像素与行高、BGM 在位、峰值
  safe_crop.py         # 含字照片安全裁切框（photo_crop 首帧 / comfy_i2i 底图 / 拼图共用）
  storyboard.py        # 剧情卡 -> 本地 ComfyUI 首帧（支持 photo_crop / comfy_i2i 实拍融合 / comfy_t2i 与 1~16 网格）-> H3 首帧
  local_finish.py      # 烧字幕 + 片尾淡出 + 720x1280 + 电平校准（v1/v2 已合并）
  local_tail_v2.py     # 片尾定格淡出（剪映动画残影兜底）
  local_brandcard_v1.py# 门头招牌尾卡静帧拼接
  local_speedup.py     # H3 原生片段整体变速（[1.0, 2.0]，画面/原声/口型同步，不变调，统一 720x1280）
  jy_runtime.mjs       # 剪映 MCP 公共客户端（runtime 自动发现/握手/ping/错误处理）
  jy_mcp.mjs           # 单次 MCP 工具调用（jy_flow.py 的传输层）
  jy_follow.mjs        # 任务轮询到终态（超时退出码 2）
  jy_export.mjs        # 导出轮询到终态（超时退出码 2）
  jy_tools.mjs         # 查看 MCP 工具清单与 schema
  templates/           # 剧情卡模板与 9 宫格示例
  docs/                # 流程文档（剧情卡设定图工作流等）
  machine_profile.py   # 双机探测：GPU / Comfy 共享目录 / 剪映 runtime / 听写默认 CPU
  comfyui_nodes/       # 自定义 ComfyUI 节点（AIVideoH3MemoryBridge，12GB 与 24GB 都要装入 custom_nodes/）
library/               # 跨店创意灵感库（唯一正式入口）：inbox/ 接收新批次，items/ 存原文，index.html 可离线浏览
idea/                  # 早期未结构化的脚本草稿（历史遗留；新创意一律走 library/）
skills/                # 主 Skill（ai-video-production）与分发 zip；archive/skill-v2 为旧版快照
examples/              # 只读示例与一次性批次导入/修复参考脚本
docs/                  # 流程文档、架构设计、复盘与实机报告；日志原文按日期归入 执行日志原文_YYYYMMDD_*/
                       # V3 Windows 实机：Windows实机测试报告_V3_20261222.md、执行全过程日志_20261222_V3Windows实机.md、
                       # 执行日志原文_20261222_V3Windows实机/（51 份日志与过程脚本快照，不含生成媒体）
archive/               # 所有历史文本归档：执行提示词/、检查报告/、全流程汇总、本地归档_E-video/、skill-v2/（媒体不在此）
tests/                 # 单元测试：python -m unittest discover -s tests（需要 ffmpeg，模拟 ComfyUI 和剪映，可选 pyJianYingDraft）
stores/<门店名>/       # 【v2.0 批量模式标准位置】store_profile.json + cast_bible.json + raw_photos/ + shared_assets/ + campaigns/<战役>/episodes/<ep_XX>/
视频项目/00X_…/        # 【早期单条/历史项目】每条视频一个目录：01 脚本 / 02 素材 / 02 剧情卡 / 03 分镜 / 04 切片 / 05 工作流 / 06 剪映工程 / 07 交付
视频项目/_系列共享/    # 旧项目系列一致性资产：BGM_*.mp3、门头尾卡*.jpg（edit_plan 自动回退查找）
注：视频项目/顺风顺水休闲洗浴/ 是 2026-12-22 隔离测试建档形成的第二个门店副本（含 v3test20、卖点宣传_优化版 战役），
    因剧集内 store_profile 向上查找、时间线绝对路径与成片哈希绑定，保持原位冻结使用；新战役请建在 stores/<门店名>/campaigns/ 下。
```

## 批量制作 15～20 条门店宣传片

从 [Agent 作业手册](skills/ai-video-production/SKILL.md) 和 [批量命令指南](skills/ai-video-production/references/批量命令.md) 开始。进度和实机验收记录见 [开发计划](开发计划与进度.md)。

持续补充创意可用 [Grok 投稿提示词](library/inbox/README.md) 和 [增量入库指南](library/README.md)。三条样片的复测见 [Windows 执行提示词](archive/执行提示词/Windows执行提示词_20261223_三条样片复测.md)。

顺风顺水休闲洗浴 `v3test20` 的 ep_01 和 ep_05 已在 WIN-4090D 交付并获试片确认，见[试片续跑与交付记录](docs/顺风顺水_试片续跑与交付_20261224.md)。正式企划在 `视频项目/顺风顺水休闲洗浴/campaigns/v3test20`。Git 不包含 MP4，其他机器的看板只统计本机能核验的交付。

ep_05 修复过程见 [12 月 24 日实机报告](docs/执行全过程日志_20261224_ep05修复验证.md) 和 [悬空人脸与画内字幕复测步骤](archive/执行提示词/Windows执行提示词_20261224_ep05画面复测.md)。隔离副本只重出第二镜，第一镜复用原片做局部去字，第三镜沿用上轮片段。

顺风顺水休闲洗浴 `v3test20` 的[首批四条剧本与分镜](examples/v3test20_batch1/README.md)共 13 镜。当前用 [续跑检查](docs/批量生产与创意复核_20261226.md) 核对实际修订稿，旧版首批提示词仅作历史参考。若返回 `waiting=verify_media`，从生产机恢复两集的原片、变速片和交付成片，再核对看板和预检结果。无需重复签署同一版本的审批。详见[单机批量验收与排产](docs/AI-video_单机批量验收与排产.md)。2026-12-26 首批三条样片（ep_02/03/04）与本轮本机配置更新见[样片与配置更新说明](docs/顺风顺水_首批三条样片与配置更新_20261226.md)。

1. 导入 N 张实拍照，Agent 对照原图标记用途、场景、文字与安全裁切，核实宣传事实。用户确认门店档案。
2. 设定目标、受众、重点和时长。Agent 先查 `library/` 灵感库，再按该店事实改写并提交 1.5～2 倍候选。程序排序并提示相似项，用户审总企划和两条试片。
3. 只展开当前批次的单集目录。Agent 写剧本、人物、对白和镜头动作，程序编译和预检。查看候选首帧并逐镜选定。
4. 在 Windows 上运行 ComfyUI，检查生成片与变速片。`run --stage edit` 用 ffmpeg 渲染正式成片并自动做技术验收，再逐片审画面、内容及宣传。需要时可在剪映里精修后替换。
5. 用户确认试片后再分批推进。20 条默认分为 2、4、4、5、5 条。正式成片、封面、SRT、报告和交付清单位于每集的 `07_交付/`。

```sh
python pipeline/aiv.py --help
python pipeline/aiv.py status "stores/示例门店/campaigns/开业宣传"
python pipeline/aiv.py stats "stores/示例门店/campaigns/开业宣传" --json
```

看板的 `h3_pass`、`fast_pass` 分别统计原速和变速听写。只要一镜启用 `h3_action`，整集剪辑前就要[逐镜复核画面](skills/ai-video-production/references/07_视频生成.md)。用 `python pipeline/aiv.py review-shot EP shot_02 fail --note "2 至 10 秒壁灯上出现第三张脸"` 记录实际发现。看过原片及变速片并确认合格时填写 `pass` 和相应依据。查看 `visual_pass`、`visual_pending` 和 `visual_failed`，全部通过后继续剪辑。全旧格式项目沿用原流程。

单集渲染用 `python pipeline/aiv.py render EP`，成片在 `06_剪映工程/render/final.mp4`，验收报告为同目录的 `final_verify.md`，
字幕条带图在 `final_verify/`。`clean.mp4` 是同一条片子的无字幕画面，可导入剪映精修。preview 只用于检查节奏，不能交付。
早期架构设计记录保留当时的默认值。实际批量命令和审批顺序以本页及主 Skill 为准。

选择剪映精修且返回 `waiting=confirm_switch` 时，先核对当前工程、目标工程和用户授权。按实际轮次执行 `python pipeline/aiv.py jy EP confirm-switch r01`。客户端取消切换后可手动打开目标再用同一命令续跑。任务超时用 `python pipeline/aiv.py jy EP poll r01`。画面已有字幕时，按[画内字幕修补说明](skills/ai-video-production/references/07_视频生成.md)处理对应镜头。

## 单条项目流程（兼容旧项目）

逻辑阶段与目录映射见 [docs/单条视频生产框架_v2.md](docs/单条视频生产框架_v2.md)。
新项目可先用 `python pipeline/flow.py init <项目目录>` 建目录和阶段模板，用
`python pipeline/flow.py ingest <项目目录> <素材...>` 归档原始图片/视频，并随时运行
`python pipeline/flow.py status <项目目录>` 查看缺口。

```
brief / 口播脚本
  → ① 剧情卡 story_cards.json（人物卡 + 场景卡 + 9/16 剧情格）
  → ② 设定图 9 或 16 幅（Trae GenerateImage 或本地 Z-Image-Turbo），sheet 拼图质检
  → ③ storyboard.py link 裁成 544×960 首帧并回写 shots.json
  → ④ build_workflows.py --i2v 生成 H3 工作流；bridge.py run-project 串行出片、逐段听写质检、整体变速
  → ⑤ edit_plan.py 自动算出剪辑计划并生成剪辑需求，剪映拼接/字幕/BGM（jy_mcp/jy_follow/jy_export）
  → ⑥ local_finish.py 等本地兜底收尾 → 07_交付（试片确认 Gate 3）
```

剧情卡环节的完整说明见 [pipeline/docs/剧情卡设定图工作流.md](pipeline/docs/剧情卡设定图工作流.md)，
字段填写见 [pipeline/templates/剧情卡模板.md](pipeline/templates/剧情卡模板.md)，
可直接改写的 9 宫格示例：[pipeline/templates/story_cards.example.json](pipeline/templates/story_cards.example.json)。
老项目没有剧情卡可直接从 ④ 开始：`run-project` 会把缺失的 `lines` 自动从 `subtitle[].text` 回填；
`speedup` 字段缺失时需在 shots.json 顶层补 `"speedup": {"factor": 1.7}`（或该项目实际倍率）。

## 常用命令

```bash
# 环境自检
python pipeline/bridge.py check

# 新的批量项目使用 aiv.py，以下接口用于已有项目和逐步排查。
python pipeline/aiv.py --help

# 剧情卡 → 设定图任务（默认本地 ComfyUI，支持 photo_crop / comfy_i2i 实拍融合 / comfy_t2i）
python pipeline/storyboard.py validate <项目>/02_剧情卡/story_cards.json
python pipeline/storyboard.py tasks <项目>/02_剧情卡/story_cards.json --backend comfy --images-dir <项目>/02_剧情卡/设定图
python pipeline/storyboard.py sheet <项目>/02_剧情卡/story_cards.json --images-dir <项目>/02_剧情卡/设定图
python pipeline/storyboard.py link  <项目>/02_剧情卡/story_cards.json --images-dir <项目>/02_剧情卡/设定图 --shots <项目>/05_ComfyUI工作流/shots.json

# H3 工作流与出片
python pipeline/check_shots.py <项目>/05_ComfyUI工作流/shots.json --i2v
python pipeline/build_workflows.py --shots <项目>/05_ComfyUI工作流/shots.json --i2v
python pipeline/bridge.py stage <首帧.jpg>
python pipeline/bridge.py run <wf_api.json> --out <项目>/04_切片视频 --timeout 5400

# 一条命令跑完出片段：上传首帧 → 串行出片 → 逐段听写质检（不合格按原因处置后换 seed 重出）→ 1.7x 变速 → 变速后听写
# 运行记录写 <项目>/state.json（seed / 质检 / 静默加强 / 变速），不回写 shots.json；新 seed 永不重用试过的
# 单镜失败记账后继续下一镜，结束退出码 5 列出失败镜头（0 = 全部完成）；旧片+旧听写都在时先按当前质检重判，通过就不重出
# 已通过质检的段落自动跳过（verdict=unchecked 不算通过），中断后重跑同一命令即可续跑
# --only 只出所选段并只刷新对应 fast 段；听写默认 CPU，两台 Windows 都不用再手写 --asr-device cpu
python pipeline/bridge.py run-project <项目>/05_ComfyUI工作流/shots.json --i2v
python pipeline/bridge.py run-project <项目>/05_ComfyUI工作流/shots.json --i2v --only shot_03 --force  # 只重出一段

# 单独质检一段（听写结果与抽帧拼图写入 <项目>/03_分镜/qa/）
# 注意：单独重出某段后必须重跑 run-project（会自动变速+听写）刷新 fast 段，否则剪辑用的还是旧素材
python pipeline/qa_shot.py <项目>/04_切片视频/fast/fast_01.mp4 --shots <项目>/05_ComfyUI工作流/shots.json --shot shot_01

# 剪辑计划：按变速后素材实测时长 + 听写结果算出叠化点、字幕时间表、BGM 区间、尾卡区间，
# 生成 <项目>/06_剪映工程/edit_plan.json、timeline.json、subtitles.srt 与剪辑说明
# 重跑时旧 rounds/ 整体归档为 rounds_<时间>/；BGM 先本项目后门店 shared_assets/ 再 视频项目/_系列共享/
python pipeline/edit_plan.py <项目>/05_ComfyUI工作流/shots.json
# 需要锁死成片总长时：python pipeline/edit_plan.py <shots.json> --target-total 45

# 每轮三步，验收 FAIL 不进下一轮（退出码 3 = 剪映开着别的草稿，先征得用户确认再 confirm-switch）
# 仅需剪映分轮精修时先按需创建 rounds/
python pipeline/aiv.py jy <项目> prepare
python pipeline/jy_flow.py submit <项目>/06_剪映工程/rounds/r01_request.json
python pipeline/jy_flow.py export <项目>/06_剪映工程/rounds/r01_request.json
python pipeline/verify_export.py  <项目>/06_剪映工程/rounds/r01_request.json

# 本地收尾（--gain 负值必须写等号：--gain=-2.5dB；--fade-start 按成片实际时长填，约成片结尾前 1.0 秒）
# 字体自动探测（--font / FONT 环境变量 / 系统 simhei/msyh / pipeline/fonts/），不再写死 C:\Windows\Fonts
python pipeline/local_finish.py <干净画面.mp4> <字幕表.json> <输出.mp4> --fade-start 18.65
```

## 维护

- 生产标准见 [Agent 入口](AGENTS.md)、[主 Skill](skills/ai-video-production/SKILL.md) 和 [程序规则](docs/执行规则.md)。
- 修改主 Skill 或规则后运行 `python pipeline/package_skill.py`，再用 `--check` 校验分发包。
- [示例](examples/README.md) 与 [历史资料](archive/README.md) 保留原生产记录。旧文档中的确认环节、重试参数和交付路线以当前版本为准。
- 运行 `python -m unittest discover -s tests` 验证本地修改。T01 的 Windows 生产基线仅在实跑成功后采集。
