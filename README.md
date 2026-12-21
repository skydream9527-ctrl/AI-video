# AI-video 短视频生成流水线

ComfyUI（MiniMax H3 音视频联合生成）+ 剪映专业版（MCP 自动化）的竖版短视频生产流水线，
配合本地 ffmpeg 兜底字幕、片尾与电平校准。每个视频项目一个目录，`shots.json` 是唯一数据源。

## 环境准备

| 依赖 | 要求 | 本机说明 |
|---|---|---|
| Python | ≥ 3.10（出片与收尾脚本仅用标准库；质检听写另需 `faster-whisper`，见 `requirements.txt`） | 流水线在 Windows 台式机运行；ComfyUI 自带 venv 可直接用 |
| Node.js | ≥ 18（剪映 MCP 脚本为 ESM，见 `package.json`） | 任意 Node 18+ 即可 |
| Git | 任意近期版本 | 版本管理与 GitHub 同步 |
| ffmpeg | 含 libx264/aac | 自动探测：`FFMPEG` 环境变量 → PATH → `FFMPEG_DIRS` 指定的目录 → 内置候选（剪映目录、bilibili 目录）；`python pipeline/ffmpeg_path.py` 可查看当前命中 |
| ComfyUI | 运行在 `http://127.0.0.1:8188`，已装 MiniMax H3 节点与模型 | 共享目录自动探测：`COMFYUI_SHARED` → `%LOCALAPPDATA%\Comfy-Desktop\ComfyUI-Shared` → `C/D/E/F/G:\Comfy-Desktop\ComfyUI-Shared` 与 `X:\ComfyUI-Shared`。两台 Windows 路径可以不同 |
| ComfyUI 自定义节点（3080 12GB / 4090D 24GB 都要装） | `AIVideoH3MemoryBridge` | 把 `pipeline/comfyui_nodes/ai_video_h3_memory_bridge.py` 放入 ComfyUI `custom_nodes/`。工作流在文本/首帧编码完成后卸载文本编码器与 VAE 再采样；未安装会报未知节点。`python pipeline/bridge.py check` 会检查该节点是否已加载 |
| 剪映专业版 + JianyingHubMCP | 完整启动过一次客户端 | 以 `%LOCALAPPDATA%\JianyingHubMCP\runtime-builds\*\server.mjs` 为准，可用 `JIANYING_MCP_SERVER` 覆盖。旧的 `shared-backend.json` 不再作为自检通过条件 |

## 仓库地图

```
pipeline/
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
  build_workflows.py   # shots.json -> H3 ComfyUI API 工作流（T2V / I2V，全项目唯一入口，生成前自动校验）
  check_shots.py       # shots.json 校验：帧数网格、变速倍率 [1.0, 2.0]、模板化门头校验、事实边界禁词、人物描述逐字一致、字幕文本与语音锚点
  preflight.py         # 脚本/分镜阶段剪映可剪辑性预检（只读、不出片）：字幕两行/锚点/镜头数 + 预演 4 轮需求、尾卡与 BGM 时长、目标总长
  qa_shot.py           # 逐段质检：ASR 字符级对齐（缺句 / 含混 / 实质性多出人声）+ 抽帧拼图；支持 --replay-asr 用缓存重判
  edit_plan.py         # 按实测时长与听写结果自动算剪辑计划（含片头 opening_card、尾卡与尾卡字幕），生成剪映分轮需求 rounds/
  jy_rounds.py         # 剪映 4 轮需求：r01 画面骨架 → r02 字号校准 → r03 字幕补齐 → r04 BGM（本地预检字符/附件上限）
  jy_flow.py           # 剪映分轮提交/导出：唯一 requestId、续轮 resumeBoundSession、切换草稿需用户确认、导出不撞名
  verify_export.py     # 每轮导出验收：规格/时长、叠化无黑场无硬切、尾卡稳定、字幕像素与行高、BGM 在位、峰值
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
docs/                  # 单条视频生产框架_v2.md、机器与分工.md、协作SOP.md
tests/                 # 单元测试：python -m unittest discover -s tests（不需要 ComfyUI / 剪映 / ffmpeg）
stores/<门店名>/       # 【v2.0 批量模式】store_profile.json + cast_bible.json + raw_photos/ + shared_assets/ + campaigns/<战役>/episodes/<ep_XX>/
视频项目/00X_…/        # 【单条/历史项目】每条视频一个目录：01 脚本 / 02 素材 / 02 剧情卡 / 03 分镜 / 04 切片 / 05 工作流 / 06 剪映工程 / 07 交付
视频项目/_系列共享/    # 旧项目系列一致性资产：BGM_*.mp3、门头尾卡*.jpg（edit_plan 自动回退查找）
```

## 批量宣传视频标准流程（v2.0 · 门店照片 + 店名 + 卖点 → 10~20 条成片）

采用 **方案 A（统一主 Skill `skills/ai-video-production` v2.0 + 三级 JSON 数据协议 + 本地 Python 编排）**：
- **本地 ComfyUI 生图 + 出片**（支持 `photo_crop` 实拍直裁 / `comfy_i2i` 实拍底图融合角色 / `comfy_t2i`，零云端生图额度依赖）；
- **多叙事模板 + 三档节奏防同质化**：不再要求每条必从门头开场或全线 1.7x，可按配比混搭 `storefront_progressive`（经典门头递进）、`hook_first`（痛点/反差前置钩子）、`ip_series`（常驻 IP 连续剧）、`ambient_showcase`（沉浸氛围）与 `comedy_fast 1.7x / vlog_standard 1.3x / ambient_chill 1.0x`；
- **剪映 MCP 交付**：每集由 `edit_plan.py` 自动算出含片头静帧（可选）、叠化、字幕时间、BGM 与尾卡，拆成 4 轮小需求；
  每轮 `jy_flow.py` 提交并导出、`verify_export.py` 验收导出文件本身，FAIL 不进下一轮。

```
用户输入（门店照片 + 店名 + 卖点 + 条数 N）
  → Stage 0 store_intake.py init + AI 多模态看图打标 → store_profile.json   [Gate 1 确认]
  → Stage 1 campaign.py init/validate/render-plan → 10~20 条《总企划表.md》  [Gate 2 审批 + 圈 Pilot]
  → Stage 2 cast_bible.json + episode.json → campaign.py compile → shots.json + story_cards.json + 审阅单.md [Gate 3 抽检]
  → Stage 3 storyboard.py tasks --backend comfy / sheet / link（本地 ComfyUI 首帧融合或直裁） [Gate 4 看图定妆]
  → Stage 4 bridge.py run-project（先跑 1~2 条 Pilot 校准，再批量串行出片/质检/变速）
  → Stage 5 edit_plan.py → 每轮 jy_flow.py submit/export + verify_export.py（r01~r04）→ 07_交付
```

完整批量流程字段说明与命令见 [skills/ai-video-production/SKILL.md](skills/ai-video-production/SKILL.md) 与 [skills/ai-video-production/references/批量战役策划与编译指南.md](skills/ai-video-production/references/批量战役策划与编译指南.md)。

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
  → ⑥ local_finish.py 等本地兜底收尾 → 07_交付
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

# 门店建档与 10~20 条战役批量策划（Stage 0~2，Mac/Win 均可跑）
python pipeline/store_intake.py init "stores/示例门店" --name "示例门店" --industry "洗浴SPA" --feature "核心服务" --reason "价格随时退" --photo "<照片目录>"
python pipeline/store_intake.py validate "stores/示例门店/store_profile.json"
python pipeline/store_intake.py summary  "stores/示例门店/store_profile.json"
python pipeline/campaign.py init "stores/示例门店" "202612_开业10条" --count 10
python pipeline/campaign.py validate "stores/示例门店/campaigns/202612_开业10条/campaign_plan.json"
python pipeline/campaign.py render-plan "stores/示例门店/campaigns/202612_开业10条/campaign_plan.json"
python pipeline/campaign.py scaffold-episodes "stores/示例门店/campaigns/202612_开业10条/campaign_plan.json"
python pipeline/campaign.py compile-all "stores/示例门店/campaigns/202612_开业10条/campaign_plan.json"
python pipeline/campaign.py status "stores/示例门店/campaigns/202612_开业10条/campaign_plan.json"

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
# 生成 <项目>/06_剪映工程/edit_plan.json 与 rounds/（r01 骨架 → r02 字号校准 → r03 字幕补齐 → r04 BGM）
# 重跑时旧 rounds/ 整体归档为 rounds_<时间>/；BGM 先本项目后门店 shared_assets/ 再 视频项目/_系列共享/
python pipeline/edit_plan.py <项目>/05_ComfyUI工作流/shots.json
# 需要锁死成片总长时：python pipeline/edit_plan.py <shots.json> --target-total 45

# 每轮三步，验收 FAIL 不进下一轮（退出码 3 = 剪映开着别的草稿，先征得用户确认再 confirm-switch）
python pipeline/jy_flow.py submit <项目>/06_剪映工程/rounds/r01_request.json
python pipeline/jy_flow.py export <项目>/06_剪映工程/rounds/r01_request.json
python pipeline/verify_export.py  <项目>/06_剪映工程/rounds/r01_request.json

# 本地收尾（--gain 负值必须写等号：--gain=-2.5dB；--fade-start 按成片实际时长填，约成片结尾前 1.0 秒）
# 字体自动探测（--font / FONT 环境变量 / 系统 simhei/msyh / pipeline/fonts/），不再写死 C:\Windows\Fonts
python pipeline/local_finish.py <干净画面.mp4> <字幕表.json> <输出.mp4> --fade-start 18.65
```

## Skill 与文档资产（随仓库同步）

| 路径 | 作用 |
|---|---|
| `skills/ai-video-production/` | **全流程执行 Skill**：从立项、脚本、剧情卡、shots.json、H3 出片、剪映、变速到交付与 GitHub 同步的 12 步作业规范；`references/` 内含作业手册、提示词规范、语速与变速联动、门头递进铁律 |
| `skills/promo-video-pipeline/` | 创作方法 Skill：探店脚本方法、卖点提炼、小情节设计、005 定稿方案 |
| `idea/` | 未落地创意与待确认脚本思路 |
| `视频项目/00X_…/` | 每条片的 brief / 口播脚本 / 分镜表 / `shots.json`（提示词） / 工作流 / 剪映需求 / 试跑记录 / 质检报告 |
| `.workbuddy/memory/` | 项目长期创作约定（`MEMORY.md`）与当日工作日志（`YYYY-MM-DD.md`） |
| `全流程汇总_流程_日志_提示词.md` | 旧机器历史归档（20 镜 4.5s 版本），路径已失效，仅作提示词体系经验参考 |
| `项目检查报告_20261213.md` | 项目检查、问题与修复记录 |
| `本地归档_E-video/` | 另一工作区 `E:\video` 合入的文本资产（2026-12-19 增量同步）：12 个脚本 + API 工作流模板 + 双机配置、流程手册、项目模板、提示词库、6 个项目文档（含 12-18 35s 流程实测与字幕返修全记录）、skill 全文本备份 + zip、历史日志；**仅供经验查阅与脚本复用，非当前执行标准**，详见该目录 `README.md` |
| `docs/执行全过程日志_20261221_动物来客5条.md` | 「动物来客五条」批量战役的完整执行复盘：时间线、分阶段记录、日志索引、39 项问题与修复、新增铁律、交付验收数据；原始日志与本次专用脚本快照见 `docs/执行日志原文_20261221_动物来客5条/` |

当前创作口径见 `skills/ai-video-production/SKILL.md`（v2.0）：支持任意门店 10~20 条批量策划，
4 类叙事模板与 3 档节奏（1.7x / 1.3x / 1.0x，生成阶段一律正常语速）；坚持本地 ComfyUI 跑图 + 剪映 MCP 剪辑；
`store_profile.json` + `cast_bible.json` + `episode.json` 编译产出 `shots.json` 唯一执行数据源。
两份 Skill 各有 `skills/*.zip` 备份，改动 Skill 后需重新打包。

## 约定与经验

- **多机协作**：两台 Windows（4090D/3080）各自独立全流程、按项目分跑、互为备份；Mac 只开发与 Review。
  机器注册表与 `AIVIDEO_MACHINE_ID` 设置见 [docs/机器与分工.md](docs/机器与分工.md)，
  迭代循环与 Windows 提示词模板见 [docs/协作SOP.md](docs/协作SOP.md)；
- **运行记录自动落盘**：`run-project` 每次执行在 `05_ComfyUI工作流/runs/YYYYMMDD_HHMMSS_<机器ID>/`
  写 `run.json`（机器/GPU/commit/逐段 seed/verdict/耗时，失败与中断也记录）+ `console.log`，两者都进 git；
  **通过版**抽帧拼图另存 `03_分镜/qa/*_sheet.jpg`（≤280KB）进 git，Mac 端可直接看图 Review；
  手写试跑记录.md 记结论与经验，run.json 记事实，两者互补；

- H3 帧数必须落在 **17k+5** 网格；语音实际起始比提示词预定晚约 **1.1s**，字幕时间以 ASR 实测为准；
- **`audio_prompt` 里中文台词只能出现一次**：H3 会把提示词中出现的中文串当作要念的词块，出现几次就念几次；
  往 `audio_prompt` 加规则/音色描述一律用英文，不得重复抄写台词原文（2026-12-21 ep_05 shot_03 累计 11 seed 失败的根因）；
- 显存一次只够一条任务，ComfyUI 提交必须串行；
- 生成类媒体（mp4/wav/抽帧/过程稿）不进 git，只跟踪代码、`shots.json`、剧情卡、工作流 JSON 与文档（见 `.gitignore`）；
- 根目录 `全流程汇总_流程_日志_提示词.md` 为旧机器历史归档，路径已失效，仅作经验参考；
- 检查与修复记录见 `项目检查报告_20261213.md`；
- 变速倍率只写在 `shots.json` 的 `speedup.factor`：`bridge.py run-project` 直接读取它，剪辑需求里的每段时长、叠化点、
  字幕时间、BGM 区间都由 `edit_plan.py` 按实测自动计算，不要再手算后写进文档；
- 字幕由剪映文字轨出，`qa_shot.py` 的听写结果只用来检查台词和提供字幕时间，本地烧字幕（`local_finish.py`）仅作兜底；
- 段尾默认秒数已改为必填参数（`--fade-start` / `--cut` / `--total`），按每条片子的实际时长填写；
- `本地归档_E-video/` 是另一台工作区的历史资产归档，与主干口径（剧情卡前置、1.7x 变速、`视频项目/00X_` 编号）不混用；其中的绝对路径与失效路径仅作历史记录。
