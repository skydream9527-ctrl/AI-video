# WIN-4090D 执行提示词（2026-12-19 v2.0 Pilot 实跑：日志修复版）

> 取代 `archive/执行提示词/Windows执行提示词_20261218_批量流程v2验证.md`。
> 使用方式：把「提示词正文」整段复制给 4090D 上的 AI Agent（WorkBuddy / Trae 等）。
> 背景：Mac 端读完 004 与 12-08~12-19 日志后修了 Stage 3 拼图/回写、含字照片拦截、坏 seed 重用、旧片误杀重出、字号、
> 剪映一次性需求返工等问题，并把剪映改成「4 轮 + 每轮导出验收」。设计说明：`docs/v2_Pilot修复与剪映分轮_设计.md`。
> Mac 单测 104/104 通过；**所有真实环节都没在 Mac 跑过，本轮就是验证**。

---

## 提示词正文（复制以下全部内容给 Windows Agent）

你在 `WIN-4090D` 上操作 `AI-video` 仓库（`D:\video`，远程 `https://github.com/skydream9527-ctrl/AI-video.git`）。
本轮目标：**用 1 条 Pilot 跑通 v2.0 全链路**，分两步——
- **第一步（主链）**：Pilot 的镜头**全部用 `photo_crop`**（门店实拍裁首帧，不生图），验证 H3 出片 → ASR 质检 → 变速 → 剪映 4 轮剪辑与逐轮验收；
- **第二步（单独测）**：`comfy_i2i`（Z-Image-Turbo 图生图把角色融进真店），只生成首帧看效果，不进剪映。

每个 Gate 必须停下等我确认。任何一步出错：**先把完整报错与相关日志文件路径报给我**，小问题可修并补单测，改动大的先别动、报回 Mac 端。

### 默认测试输入（我没另外指定就用这些）
- 门店：`顺风顺水休闲洗浴`（行业：洗浴SPA）
- 照片目录：`视频项目/视频素材图-顺风顺水`（9 张）
- 卖点：商品特点 = 70分钟云舒意境SPA、蓝色大浴池泡澡、暖木独立SPA房专业手法；决策卖点 = 两百多性价比、随时退、下班就能去、能送兄弟
- 条数：10 条企划，只做 1 条 Pilot

---

### 第 0 步：同步与自检（必过）
```bash
git status -sb                          # 有未提交改动先报给我，不要丢
git checkout main
git pull origin main
git log --oneline -3
python -m unittest discover -s tests    # 必须 104/104 通过
python pipeline/bridge.py check
```
`check` 的结论要求 ComfyUI、剪映共享后端、ffmpeg 就绪。第 [4] 项「剪映 Agent 桥接」显示**未注册或注册文件残留**时：
**不要自己重启剪映**，告诉我「需要完全退出全部 JianyingPro 进程（含托盘）后重开」，等我说重开了再跑一次 `check`。
（只把剪映窗口调到前台不会重建桥接，12-10 实测。）

### 第 1 步（Stage 0）门店建档 →【Gate 1】
1. `python pipeline/store_intake.py init "stores/顺风顺水" --name "顺风顺水休闲洗浴" --industry "洗浴SPA" --feature ... --reason ... --photo "视频项目/视频素材图-顺风顺水"`
   （若 `stores/顺风顺水` 已存在，先给我看现状再决定是否沿用。）共享 BGM 与门头尾卡用 `store_intake.py ingest "stores/顺风顺水" <文件> --shared` 导入，
   来源 `视频项目/_系列共享/`；BGM 文件名必须是 `BGM_*.mp3`。
2. **逐张看图**，补全 `store_profile.json` 每张照片的 `area`、`has_text`、`usable_as`、`visual_notes`：
   - 招牌、价目表、海报、标牌、**亮着的屏幕**都算 `has_text: true`；
   - **含字照片要用作 `i2v_first_frame` / `i2i_background` 时必须填 `safe_crop`**：`{"x":..,"y":..,"w":..,"h":..}`（按原图比例 0~1，x/y 是左上角）圈出无字无亮屏的区域。
     例：photo_07 暖木 SPA 房右墙有标牌，取 `{"x":0,"y":0,"w":0.85,"h":1}`。框尽量保持竖长，否则裁 9:16 后剩下的画面很窄。
     确实避不开字的照片只标 `opening_card` / `tail_card` / `broll_reference`；
   - 提炼英文 `style_lock`（必须含 `vertical 9:16 composition, no signage, no lettering, no text, no watermark`），填 `fact_guardrails`。
3. `python pipeline/store_intake.py validate "stores/顺风顺水/store_profile.json"` 必须 0 错误，并且**没有 safe_crop 提示**（有的话补框或改用途）。
4. `python pipeline/store_intake.py summary "stores/顺风顺水/store_profile.json" --out "stores/顺风顺水/门店建档总览.md"`
5. **停：把《门店建档总览》给我确认（Gate 1）**。照片视觉索引表里有「安全裁切框」一列，我会核对。

### 第 2 步（Stage 1）10 条企划 →【Gate 2】
1. `python pipeline/campaign.py init "stores/顺风顺水" "202612_开业10条" --count 10`，一次设计 10 条写进 `campaign_plan.json`（4 种模板混搭、3 档节奏、主卖点/钩子不撞车、`photo_refs` 轮换），标 **1 条** `"pilot": true`。
   **Pilot 的 `photo_refs` 只用无字照片，或已有 `safe_crop` 的含字照片**。
2. `campaign.py validate` 0 错误（含字无框提示也要清掉），`campaign.py render-plan` 出《总企划表.md》。
3. **停：给我审批《总企划表.md》（Gate 2）**。

### 第 3 步（Stage 2）Pilot 编译 →【Gate 3】
1. 填 `stores/顺风顺水/cast_bible.json`（2~4 个角色），`python pipeline/campaign.py scaffold-episodes <campaign_plan.json>`。
2. 只填 Pilot 集 `episode.json` 的 3 个镜头：**每镜 `first_frame_mode` 都写 `photo_crop`**，`ref_photo_id` 用上面允许的照片；
   台词短句（1.7x 档 ≤12 字），不写加速词，不碰禁词。
3. `python pipeline/campaign.py compile "<Pilot集目录>/episode.json"`，必须 0 错误。
   若报「含文字/亮屏……不能直接用于 photo_crop」：给照片补 `safe_crop` 或换照片，**不要绕过**。
4. **停：给我看《审阅单.md》（Gate 3）**。用了安全框的镜头会标「（安全框裁切）」。

### 第 4 步（Stage 3）首帧 →【Gate 4】
```bash
python pipeline/storyboard.py tasks "<Pilot集目录>/02_剧情卡/story_cards.json" --backend comfy --images-dir "<Pilot集目录>/02_剧情卡/设定图"
python pipeline/storyboard.py sheet "<Pilot集目录>/02_剧情卡/story_cards.json" --images-dir "<Pilot集目录>/02_剧情卡/设定图"
```
全 `photo_crop` 时 `tasks` 不会生成工作流，`sheet` 直接用实拍按安全框拼图。
**停：把 `storyboard_sheet_*.png` 给我看（Gate 4）**，重点看画面里还有没有字、标牌、亮屏。确认后：
```bash
python pipeline/storyboard.py link "<Pilot集目录>/02_剧情卡/story_cards.json" --images-dir "<Pilot集目录>/02_剧情卡/设定图" --shots "<Pilot集目录>/05_ComfyUI工作流/shots.json"
```

### 第 5 步（Stage 4）H3 出片 + 质检 + 变速
```bash
python pipeline/bridge.py run-project "<Pilot集目录>/05_ComfyUI工作流/shots.json" --i2v
```
- 显存吃紧再加 `--asr-device cpu`。中断后重跑同一命令即可续跑。
- 本轮要特别观察并记录：
  - 不通过时 `shots.json` 里出现 `failed_seeds`，续跑日志打印「seed X 已判不合格过，顺延到 Y」；
  - 若有旧片，日志打印「旧片按当前质检算法重判为通过，不重出」或「旧片重判仍不通过」；
  - 每段 ASR 判定是否合理：**判不通过但你听着没问题、或判通过但明显多了人声的，都记下来**（含时间点）。
- 连续 3 次不通过会停下：把 `run.json` 和该段 `03_分镜/qa/shot_XX.asr.json` 路径报给我，不要自己改台词硬跑。

### 第 6 步（Stage 5）剪映 4 轮 + 逐轮验收
```bash
python pipeline/edit_plan.py "<Pilot集目录>/05_ComfyUI工作流/shots.json"
```
产出 `06_剪映工程/rounds/`：`index.md` 列出 r01 骨架 → r02 字号校准 → r03 字幕补齐 → r04 BGM，以及每轮的本地预检结果。
如果提示「没有 BGM_*.mp3」，先补到门店 `shared_assets/` 再重跑。

**每轮固定三条命令**（以 r01 为例，之后依次 r02、r03、r04）：
```bash
python pipeline/jy_flow.py submit "<Pilot集目录>/06_剪映工程/rounds/r01_request.json"
python pipeline/jy_flow.py export "<Pilot集目录>/06_剪映工程/rounds/r01_request.json"
python pipeline/verify_export.py  "<Pilot集目录>/06_剪映工程/rounds/r01_request.json"
```
- `verify_export` 结论 **PASS 才进下一轮**。看 `rNN_verify.md` 和 `rNN_verify/strip_XX.jpg`（字幕条带图），条带图要自己看一眼字幕是否清楚。
- **FAIL 时只补这一轮的问题**：复制 `rNN_request.json` 为 `rNNb_request.json`，把 `round` 改成 `rNNb`、`mode` 改成 `followup`、
  `prompt_file` 指向新写的 `rNNb_返修.md`（只写要改的点 + verify 报告里的证据 + 「其余全部保持不动」），`expect` 不改；
  然后对 `rNNb_request.json` 同样跑 submit / export / verify。
- `jy_flow.py` 退出码：
  - **3 = 剪映当前开着别的草稿**：停下告诉我是哪个草稿，**等我确认后**才运行 `python pipeline/jy_flow.py confirm-switch <同一个 request.json>`；
  - **4 = 等待超时**：任务可能还在跑，用 `python pipeline/jy_flow.py poll <同一个 request.json>` 续跟；
  - **2 = 出错/未受理**：把输出原样报给我；如果是 `native_bridge_unavailable`，回到第 0 步的桥接处理。
- 剪映 Agent 的回执只作参考（常见 `outcome=unverified`），以导出文件和 verify 报告为准。
- r04 若报「峰值超 -1.5dB」，按报告里的 `ffmpeg ... -c:v copy -af volume=-2dB` 本地降增益，再对新文件跑 `verify_export.py <r04_request.json> --video <新文件>`。
- r04 PASS 后复制为 `07_交付/final_<集名>_720P.mp4`，写 `07_交付/质检报告.md`。

### 第 7 步：第二步测试 `comfy_i2i`（只生图，不进剪映）
1. 另选 1 集（或在 Pilot 集的副本里），把 2~3 个镜头改为 `first_frame_mode: "comfy_i2i"`（`denoise` 先用 0.65），其中**至少 1 个镜头用带 `safe_crop` 的含字照片**；重新 `compile`。
2. `python pipeline/storyboard.py tasks ... --backend comfy --images-dir ...`，打开 `t2i_workflows/comfy_tasks.json`：
   每个 `comfy_i2i` 格先 `python pipeline/bridge.py stage "<该格的 stage 路径>"`，再**串行** `python pipeline/bridge.py run <该格 workflow> --out "<设定图目录>" --timeout 600`。
   若 Z-Image-Turbo 模型没装好，停下告诉我缺哪个文件，不要换云端。
3. `storyboard.py sheet ...` 出拼图，**停：给我看**。我要看的点：角色是否自然站在真店里、店景是否保持、有没有乱码字、手脸是否崩。
   可再各试一次 `denoise` 0.55 / 0.75 做对比（改 `story_cards.json` 里该 beat 的 `denoise` 后重跑 tasks），结果都留着。

### 第 8 步：回传（我在 Mac 上靠这些分析）
提交到当前分支并推送（`*.mp4` 已被 .gitignore 排除，不用管）：
- `05_ComfyUI工作流/runs/*/run.json` 与 `console.log`、更新后的 `shots.json`（含 `failed_seeds`）；
- `03_分镜/qa/*_sheet.jpg`、`02_剧情卡/storyboard_sheet_*.png`（第一步、第二步各一张）；
- `06_剪映工程/rounds/` 整个目录（需求、`session.json`、每轮 `rNN_verify.md/json`、条带图）；
- `07_交付/质检报告.md`、`.workbuddy/memory/2026-12-19.md` 工作日志。日志按时间写清每一步耗时、卡点、你听/看到的与脚本结论不一致之处。
```bash
git add -A
git commit -m "test: v2.0 Pilot 4090D 实跑（photo_crop 主链 + 剪映分轮 + comfy_i2i 首帧）"
git push origin main
git rev-parse HEAD origin/main          # 两行相同才算推送成功
```

### 红线
- 4 个 Gate 必须停下等我；只做 1 条 Pilot，不批量烧卡；
- 只用本地 ComfyUI，ComfyUI 任务严格串行；生成阶段禁加速词、禁招牌字、禁配音/TTS；
- 剪映：切换草稿必须我确认；不自动重启剪映；不手改剪映草稿文件；
- 不手工编辑 `run.json`；含字照片不许绕过 `safe_crop` 拦截。
