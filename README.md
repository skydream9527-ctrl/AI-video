# AI-video 短视频生成流水线

ComfyUI（MiniMax H3 音视频联合生成）+ 剪映专业版（MCP 自动化）的竖版短视频生产流水线，
配合本地 ffmpeg 兜底字幕、片尾与电平校准。每个视频项目一个目录，`shots.json` 是唯一数据源。

## 环境准备

| 依赖 | 要求 | 本机说明 |
|---|---|---|
| Python | ≥ 3.10（脚本仅用标准库，无 pip 依赖，见 `requirements.txt`） | ComfyUI 自带 venv 可直接用 |
| Node.js | ≥ 18（剪映 MCP 脚本为 ESM，见 `package.json`） | 任意 Node 18+ 即可 |
| Git | 任意近期版本 | 版本管理与 GitHub 同步 |
| ffmpeg | 含 libx264/aac | 自动探测：`FFMPEG` 环境变量 → PATH → 剪映目录 → bilibili 目录；`python pipeline/ffmpeg_path.py` 可查看当前命中 |
| ComfyUI | 运行在 `http://127.0.0.1:8188`，已装 MiniMax H3 节点与模型 | 模型在 ComfyUI-Shared/models |
| 剪映专业版 + JianyingHubMCP | 完整启动过一次客户端 | runtime 路径自动发现，按修改时间取最新 build，可用 `JIANYING_MCP_SERVER` 覆盖 |

## 仓库地图

```
pipeline/
  bridge.py            # ComfyUI(HTTP) ↔ 剪映(MCP) 桥接：check/stage/run/剪映任务
  ffmpeg_path.py       # ffmpeg 统一探测（所有本地脚本共用，消除硬编码）
  build_workflows.py   # shots.json -> H3 ComfyUI API 工作流（T2V / I2V，全项目唯一入口）
  storyboard.py        # 剧情卡 -> 9/16 幅设定图 -> H3 首帧（新前置流程）
  local_finish.py      # 烧字幕 + 片尾淡出 + 720x1280 + 电平校准（v1/v2 已合并）
  local_tail_v2.py     # 片尾定格淡出（剪映动画残影兜底）
  local_brandcard_v1.py# 门头招牌尾卡静帧拼接
  local_speedup.py     # H3 原生片段整体变速（画面/原声/口型同步，不变调）
  jy_runtime.mjs       # 剪映 MCP 公共客户端（runtime 自动发现/握手/ping/错误处理）
  jy_mcp.mjs           # 单次 MCP 工具调用
  jy_follow.mjs        # 任务轮询到终态（超时退出码 2）
  jy_export.mjs        # 导出轮询到终态（超时退出码 2）
  jy_tools.mjs         # 查看 MCP 工具清单与 schema
  templates/           # 剧情卡模板与 9 宫格示例
  docs/                # 流程文档（剧情卡设定图工作流等）
视频项目/00X_…/        # 每条视频一个目录：01 脚本 / 02 素材 / 03 分镜 / 04 切片 /
                       # 05 工作流(shots.json) / 06 剪映工程 / 07 交付
```

## 标准流程（含剧情卡前置）

```
brief / 口播脚本
  → ① 剧情卡 story_cards.json（人物卡 + 场景卡 + 9/16 剧情格）
  → ② 设定图 9 或 16 幅（Trae GenerateImage 或本地 Z-Image-Turbo），sheet 拼图质检
  → ③ storyboard.py link 裁成 544×960 首帧并回写 shots.json
  → ④ build_workflows.py --i2v 生成 H3 工作流，bridge.py run 串行出片
  → ⑤ 剪映拼接/字幕/BGM（jy_mcp/jy_follow/jy_export）
  → ⑥ local_finish.py 等本地兜底收尾 → 07_交付
```

剧情卡环节的完整说明见 [pipeline/docs/剧情卡设定图工作流.md](pipeline/docs/剧情卡设定图工作流.md)，
字段填写见 [pipeline/templates/剧情卡模板.md](pipeline/templates/剧情卡模板.md)，
可直接改写的 9 宫格示例：[pipeline/templates/story_cards.example.json](pipeline/templates/story_cards.example.json)。
老项目没有剧情卡也不受影响，可直接从 ④ 开始。

## 常用命令

```bash
# 环境自检
python pipeline/bridge.py check

# 剧情卡 → 设定图任务（Trae 后端，零下载）
python pipeline/storyboard.py validate <项目>/02_剧情卡/story_cards.json
python pipeline/storyboard.py tasks <项目>/02_剧情卡/story_cards.json --backend trae --images-dir <项目>/02_剧情卡/设定图
python pipeline/storyboard.py sheet <项目>/02_剧情卡/story_cards.json --images-dir <项目>/02_剧情卡/设定图
python pipeline/storyboard.py link  <项目>/02_剧情卡/story_cards.json --images-dir <项目>/02_剧情卡/设定图 --shots <项目>/05_ComfyUI工作流/shots.json

# H3 工作流与出片
python pipeline/build_workflows.py --shots <项目>/05_ComfyUI工作流/shots.json --i2v
python pipeline/bridge.py stage <首帧.jpg>
python pipeline/bridge.py run <wf_api.json> --out <项目>/04_切片视频 --timeout 5400

# 本地收尾（--gain 负值必须写等号：--gain=-2.5dB）
python pipeline/local_finish.py <干净画面.mp4> <字幕表.json> <输出.mp4> --fade-start 29.0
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
| `本地归档_E-video/` | 另一工作区 `E:\video` 合入的文本资产：9 个脚本 + API 工作流模板、流程手册、项目模板、提示词库、4 个项目共 162 份文档、历史日志；**仅供经验查阅与脚本复用，非当前执行标准**，详见该目录 `README.md` |

当前创作口径见 `skills/ai-video-production/SKILL.md` 三条铁律：门头·门牌 → 店的环境 → 再进入情节；
默认 **1.7x 后期变速**（生成阶段正常语速）；`shots.json` 为唯一数据源。
两份 Skill 各有 `skills/*.zip` 备份，改动 Skill 后需重新打包。

## 约定与经验

- H3 帧数必须落在 **17k+5** 网格；语音实际起始比提示词预定晚约 **1.1s**，字幕时间以 ASR 实测为准；
- 显存一次只够一条任务，ComfyUI 提交必须串行；
- 生成类媒体（mp4/wav/抽帧/过程稿）不进 git，只跟踪代码、`shots.json`、剧情卡、工作流 JSON 与文档（见 `.gitignore`）；
- 根目录 `全流程汇总_流程_日志_提示词.md` 为旧机器历史归档，路径已失效，仅作经验参考；
- 检查与修复记录见 `项目检查报告_20261213.md`；
- `本地归档_E-video/` 是另一台工作区的历史资产归档，与主干口径（剧情卡前置、1.7x 变速、`视频项目/00X_` 编号）不混用；其中的绝对路径与失效路径仅作历史记录。
