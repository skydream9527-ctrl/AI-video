---
name: ai-video-production
description: 通用线下门店 AI 短视频批量生产主 Skill（v2.0）。输入门店照片 + 店名 + 原始卖点 + 目标条数（1~20 条），自动驱动 AI 助手完成「视觉看图建档 → 10~20 条情节与卖点矩阵策划 → 系列角色库与单集分镜编译 → 本地 ComfyUI 首帧与 H3 出片 → 剪映 MCP 剪辑交付」全流程，并兼容单条项目与旧仓库结构。This skill should be used when 用户要给一家店批量规划或制作宣传短视频（如 10 条 / 20 条）、导入门店照片并提炼卖点、设计情节/角色/对话/分镜、编译 shots.json、用本地 ComfyUI 生成首帧和 H3 视频、配置剪映 MCP 剪辑导出、或同步交付归档时。
agent_created: true
---

# AI 短视频批量生产全流程 Skill（v2.0 · 方案 A 轻量 Agent 模式）

## 定位与目标

用**「本主 Skill + 标准化三级 JSON 数据协议 + 本地 Python/Node 编排工具」**，把 AI 助手直接变成门店短视频制片 Agent：
- **输入极简**：几张门店实拍照片/视频 + 店名 + 想宣传的卖点 + 计划条数（如 10 条或 20 条）；
- **先规划后烧卡**：先在分钟级完成门店建档、10~20 条情节与卖点矩阵、系列角色库、单集剧本与分镜编译（含 4 个人工审批卡点），再按 **Pilot 试播（1~2 条）→ 批量放量** 推进本地 ComfyUI 渲染与剪映 MCP 剪辑；
- **纯本地算力 + 剪映交付**：首帧生成与 H3 视频生成**全部坚持本地 ComfyUI**（无云端生图额度依赖），成片剪辑**坚持走剪映 MCP**；
- **跨店通用**：不绑定任何具体门店，任何线下门店（洗浴/餐饮/咖啡/美业/健身/亲子等）均直接复用，同时 100% 兼容仓库内既有 `视频项目/001~004`。

---

## 不可动摇的四条底层铁律（与已放开的弹性项）

### 底层铁律（所有门店、所有模板必守）
1. **真实边界与禁字铁律**：只使用门店照片、用户提供资料和已确认卖点，严禁编造地址、电话、营业时间或未核实价格/折扣；**生成画面不出任何招牌文字、价目表、字幕、水印或店名**，真实店名只在实拍片头/尾卡与剪映文字轨出现。
2. **原生出声铁律**：主对白必须由 MiniMax H3 原生出声、口型对齐；**禁止剪映配音 / TTS / 朗读 / 变声 / 静音主视频原声**；生成阶段一律 `no background music`。
3. **生成正常语速铁律**：无论后期用哪种节奏档位，生成阶段 `dialogue_style` 与 `audio_prompt` 一律保持**正常语速、清晰咬字**，严禁写 `faster` / `语速加快` 等加速词（防止二次提速吞字）。
4. **单一数据源与串行算力铁律**：创意源在 `store_profile.json` + `cast_bible.json` + `episode.json`，由编译器自动生成 `shots.json` 与 `story_cards.json`，禁止手工在多份文档间来回复制粘贴；ComfyUI 显存一次只提交一条任务，必须串行。

**补强细则（2026-12-19 Pilot 复盘）**：画面与人物对白在**同一个** `MiniMaxH3ImageToVideo` 工作流一次生成；
H3 生成段**不配字幕、不配 BGM**，字幕与一条连续 BGM 只在剪映添加，且字幕时间轴必须由变速后素材的
**ASR 实测**逐句匹配（严禁用预排锚点推算）；每段画面人数写死（1 外星人 + 1 地球人类，
仅服务镜头白名单多 1 名不出声技师），并在 `kf_prompt` / `motion_prompt` 逐字写入人数锚。
详见 `references/提示词规范.md` §6，校验由 `check_shots.check_av_cast()` 保证。

### 已放开的弹性创作空间（v2.0 批量防同质化）
- **不再要求每条都从门头开场**：按战役目标灵活混搭 4 类叙事模板：
  - `storefront_progressive`（经典门头递进探店）：按 `references/门头递进铁律.md` 从门头→环境→情节递进；
  - `hook_first`（痛点/反差前置钩子）：前 2 秒直接丢生活痛点或反差冲突抓留存，再切入店内解药；
  - `ip_series`（常驻 IP 连续剧）：固定一对反差角色连拍多集，每集攻克一个不同卖点/功能区；
  - `ambient_showcase`（沉浸环境/单品氛围）：重环境质感与体验细节，拉高门店调性与信任感。
- **不再全线一刀切 1.7x 变速**：按题材选择 3 档节奏预设（详见 `references/语速与变速联动.md`）：
  - `comedy_fast`：**1.7x**（搞笑/反转快段子，单句建议 ≤12 字）
  - `vlog_standard`：**1.3x**（自然探店/口播，单句建议 ≤13 字）
  - `ambient_chill`：**1.0x**（原速治愈氛围，仅统一 720×1280）

---

## 六阶段批量工作流（带 4 个人工审批 Gate）

```text
用户输入（店名 + 卖点 + 门店照片 + 条数 N）
  → Stage 0 门店入库与视觉看图建档（store_intake.py）        ──▶ [Gate 1 确认照片分类与事实边界]
  → Stage 1 10~20 条战役情节与卖点矩阵（campaign.py）        ──▶ [Gate 2 审批《总企划表.md》+ 圈 Pilot]
  → Stage 2 系列角色圣经 + 单集剧本/分镜编译（campaign.py）   ──▶ [Gate 3 抽检《审阅单.md》]
  → Stage 3 本地 ComfyUI 首帧融合/裁切（storyboard.py）       ──▶ [Gate 4 看首帧拼图定妆]
  → Stage 4 本地 ComfyUI 串行出片 + ASR 质检 + 变速（bridge.py）
  → Stage 5 剪映分轮剪辑 + 每轮导出验收（edit_plan.py → jy_flow.py → verify_export.py）
```

> 详细字段定义、示例 JSON 与操作命令见 `references/批量战役策划与编译指南.md`。

### Stage 0｜门店入库与多模态看图建档
1. 运行 `python pipeline/store_intake.py init stores/<门店目录> --name "<店名>" --industry "<行业>" --feature "..." --reason "..." --photo <照片目录或文件>`；
2. **AI 助手必须逐张查看 `raw_photos/` 中的照片**，补全 `store_profile.json`：
   - 填写每张照片的 `area`（区域）、`has_text`（含招牌/价目表/海报/**亮着的屏幕**都算 `true`——模型会把屏幕重绘成假 UI）、`usable_as`（`opening_card` / `tail_card` / `i2v_first_frame` / `i2i_background` / `broll_reference` / `exclude`）、`visual_notes`；
   - **含字照片要用于生成（`i2v_first_frame` / `i2i_background`）必须填 `safe_crop`**：`{"x":..,"y":..,"w":..,"h":..}`，按原图比例 0~1 圈出无字无亮屏的区域（例：右墙有标牌 → `{"x":0,"y":0,"w":0.85,"h":1}`）。没有安全框的含字照片会在 compile 时被拒；`safe_crop_note` 只作文字备注；
   - 提炼统一的英文视觉基线 `style_lock`（色温、材质、光线、9:16 质感、无文字约束）；
   - 将卖点拆成 `product_feature`（画面可拍证据）与 `decision_reason`（价格/承诺/转化理由），并补全 `fact_guardrails.confirmed_facts` 与 `forbidden_claims`。
3. 运行 `store_intake.py validate` 与 `store_intake.py summary`，展示给用户完成 **Gate 1 确认**。

### Stage 1｜战役级策划：先定 10~20 条情节与卖点矩阵
1. 运行 `python pipeline/campaign.py init stores/<门店目录> <战役ID> --count <N>`；
2. 填写 `campaign_plan.json` 的 `episodes` 数组，一次性设计全部 N 条视频：
   - 每条明确 `template`（4 选 1 合理配比）、`pacing_preset`（3 选 1）、`primary_selling_point`（每条 1 个主卖点）、`secondary_selling_points`（1~2 个辅助点）、`hook`（前 2 秒钩子，全局不撞车）、`plot_summary`（起承转合梗概）、`photo_refs`（轮换门店照片防审美疲劳）；
   - 圈选 1~2 条覆盖主力模板与角色的视频标为 `"pilot": true`。
3. 运行 `campaign.py validate <campaign_plan.json>`（自动查卖点漏覆盖、模板单一、钩子撞车、连续同图、文字图误用）与 `campaign.py render-plan <campaign_plan.json>` 生成《总企划表.md》，交用户完成 **Gate 2 审批**。

### Stage 2｜系列角色圣经 + 单集对话/分镜编译
1. 在 `stores/<门店目录>/cast_bible.json` 建立 2~4 组常驻角色（中文名、英文名、`lock` 外形锚点、`wardrobe`、`voice_en` 音色描述），跨集按 ID 复用；
2. 运行 `campaign.py scaffold-episodes <campaign_plan.json>` 生成各集目录与 `episode.json` 骨架；
3. 逐集（优先先做 Pilot 集，再补齐其余集）填写 `episode.json`：每镜写清场景、台词（`dialogues`：说话人/台词/起止时间/语气，单句 ≤12~14 字）、可见动作（`visual_action`）、运镜（`camera_move`）、首帧模式（`first_frame_mode`：`photo_crop` / `comfy_i2i` / `comfy_t2i`）与实拍参考图（`ref_photo_id`）；
4. 运行 `campaign.py compile <episode.json>`（或 `compile-all`），**一键自动编译**出：
   - `05_ComfyUI工作流/shots.json`（顶部带 `compiled_from` 来源哈希；自动跑 `check_shots.py` 与规则包 `pipeline/rules.py`：每句中文台词在总 prompt 恰好出现 1 次、句间静默 <0.8s 拦截 / <1.4s 提示、声明 `cast_ids` 的镜头必须有一致的人数锚（缺了编译器自动补进 motion））；
   - `02_剧情卡/story_cards.json`（紧凑网格等于本集镜头数，支持 1~16，省本地生图时间）；
   - `审阅单.md`（交用户完成 **Gate 3 抽检**）。
   - **有 error 时不写任何文件**，旧产物保持可用；规则清单：`python pipeline/rules.py list --md`。
5. **修复一律写进 `episode.json` 对应镜头的 `overrides`，不要改 `shots.json`**（重编译会被拒绝或覆盖）。可用字段：`audio_rules_en`（prepend，严格音频规则置顶）、`kf_extra_en`、`motion_extra_en`、`negative_extra`、`dialogue_timing`（`[{"line":2,"start_s":4.0,"end_s":7.2}]`）、`denoise`、`seed_start`；每条必须写 `reason`（可加 `incident` 事故号），英文字段不得含中文。说明见 `pipeline/overrides.py`，实例见动物来客 ep_02 / ep_04 / ep_05。
   - 旧 `shots.json` 有不在 episode.json 里的改动时 compile 会停下并列出改动；确认可丢弃才加 `--force`（先备份为 `shots_<时间>.bak.json`）。

### Stage 3｜本地 ComfyUI 首帧生成与场景融合（零云端额度）
按每镜的 `first_frame_mode` 自动分流，全部在本地 Windows（ComfyUI + ffmpeg）完成：
- **`photo_crop`**：直接从门店实拍图安全裁成 544×960 首帧（适合空景推门、纯环境展示，0 生图耗时）；
- **`comfy_i2i`（推荐主力）**：以真实门店照片为 `LoadImage` 底图 + 本地 Z-Image-Turbo `KSampler(denoise≈0.65)` 把角色自然融进真实店景；
- **`comfy_t2i`**：纯文生图（适合纯脑洞/非店内镜头）。

命令：
```bash
python pipeline/storyboard.py tasks <ep>/02_剧情卡/story_cards.json --backend comfy --images-dir <ep>/02_剧情卡/设定图
# comfy_i2i 格先 bridge.py stage <门店实拍图>，再逐格 bridge.py run <wf_i2i/t2i.json> --out <ep>/02_剧情卡/设定图
python pipeline/storyboard.py sheet <ep>/02_剧情卡/story_cards.json --images-dir <ep>/02_剧情卡/设定图
# 人工看拼图完成 Gate 4，不合格单格换 seed 重出，通过后裁切回写首帧：
python pipeline/storyboard.py link <ep>/02_剧情卡/story_cards.json --images-dir <ep>/02_剧情卡/设定图 --shots <ep>/05_ComfyUI工作流/shots.json
```
- `comfy_tasks.json` 每格的 `stage` 字段就是要先上传的文件（带安全框的底图已在本地裁好放 `t2i_workflows/refs/`）；生图种子按集区分（`seed_base`），工作流含 `ModelSamplingAuraFlow(shift=3)`。
- ComfyUI 产物原名 `cell_01_00001_.png` 即可，`sheet` / `link` 会自动认；`photo_crop` 格也会出现在拼图里（按安全框裁）。

### Stage 4｜本地 ComfyUI H3 串行出片 + ASR 质检 + 变速
优先只跑 Pilot 条验证，通过后再批量推进：
```bash
python pipeline/bridge.py run-project <ep>/05_ComfyUI工作流/shots.json --i2v
# 听写默认 CPU，3080 12GB 与 4090D 24GB 共用同一条命令；需要改设备时再加 --asr-device
```
- 自动完成：上传首帧 → H3 串行出片 → VAD+全局字符对齐 ASR 质检 → 失败按原因分流（多出人声强化静默约束再换 seed）→ 按本集 `speedup.factor` 变速并统一 720×1280 → 变速后二次 ASR 对齐 → 落盘 `run.json` 与通过版 `*_sheet.jpg`。
- **运行只写 `<ep>/state.json`，不再回写 `shots.json`**：每次尝试的 seed / 质检结论 / 静默加强、选中的 seed、片子哈希、变速记录都在账本里；新 seed = 编译 seed（没试过时）或「已试最大 seed + 1」，不会重出同一条坏片；旧 `failed_seeds` 会自动迁入账本。
- **单镜失败不再中断整集**：连续不合格 / 首帧缺失 / 没产出的镜头记账后继续下一镜，结束时退出码 **5** 并列出失败镜头与原因（0 = 全部完成）；按原因写 override → 重编译 → `--only <镜头>` 重跑。
- 续跑更省卡：已通过且听写哈希与片子一致的镜头跳过；旧片 + 旧听写都在时先用当前质检算法重判（不耗 GPU），通过就不重出；变速段按源片哈希判断是否需要重做（不看文件修改时间）。
- 随时运行 `python pipeline/campaign.py status <campaign_plan.json>` 查看整批 10~20 条的全局进度看板。

### Stage 5｜剪映分轮剪辑 + 每轮导出验收
一次性大需求剪映只会做一部分（004 实测 6 轮返工），改为固定 4 轮、每轮导出后本地验收：
`r01` 画面骨架（落轨 + 叠化 + 片头/尾卡，new）→ `r02` 2 条最长字幕校准字号 → `r03` 其余字幕 + 尾卡字幕 → `r04` 1 条 BGM（附件同款曲）。
1. 生成剪辑计划与分轮需求（自动本地预检 ≤2999 字符 / ≤10 附件；BGM、门头图自动从门店 `shared_assets/` 回退查找）：
   ```bash
   python pipeline/edit_plan.py <ep>/05_ComfyUI工作流/shots.json     # -> 06_剪映工程/rounds/
   # 锁总长：python pipeline/edit_plan.py <ep>/05_ComfyUI工作流/shots.json --target-total 45
   ```
2. 每轮三条命令，**verify FAIL 不进下一轮**（只针对 FAIL 项补一轮再导出验收）：
   ```bash
   python pipeline/jy_flow.py submit <ep>/06_剪映工程/rounds/rNN_request.json
   python pipeline/jy_flow.py export <ep>/06_剪映工程/rounds/rNN_request.json
   python pipeline/verify_export.py  <ep>/06_剪映工程/rounds/rNN_request.json
   ```
   - 字幕写死字号 **20**（下限 18，禁止 12；导出画面单字高约 75px），验收按字色像素 ≥2000 + 行高 ≥60px；
   - `jy_flow.py` 退出码 3 = 剪映当前开着别的草稿：**先向用户说明并获确认**，再 `jy_flow.py confirm-switch <同一 request>`；退出码 4 = 等待超时，用 `poll` 续跟；
   - 回执只作参考，以导出文件 + `rNN_verify.md` 为准；峰值超 -1.5dB 时按验收报告提示本地 `-c:v copy` 降增益。
3. r04 验收 PASS 的成片复制为 `07_交付/final_<集名>_720P.mp4` + 写 `质检报告.md`；`06_剪映工程/rounds/` 整目录（需求、session、验收报告、条带图）进 git。

---

## 单条模式（与批量的集同一套代码）

- 复用已建档门店做单条：`python pipeline/flow.py init 视频项目/<名称> --store stores/<门店>`，写出 `project.json`（`store_ref`）与 `episode.json` 骨架，之后 `campaign.py compile <项目>/episode.json` → Stage 3~5 命令照常；门店照片 / BGM / 尾卡经 `store_ref` 自动找到。
- 独立单条也可把 `store_profile.json` + `cast_bible.json` 直接放项目目录。
- 旧项目 `视频项目/001~004`（只有手写 `shots.json`）走兼容路径，`run-project` / `edit_plan` 照常可用，不迁移。

## 改动验证（工作流有任何改动都按此顺序，T2 不过不上真实战役）

1. **T0 Mac 单测**：`python -m unittest discover -s tests` 全过（含动物来客 5 集重编译逐字重现生产提示词）；
2. **T1 4090D 无 GPU 回放**：对已有产物的集重跑编译 / `edit_plan`，ASR 用缓存；
3. **T2 4090D 回归样片**：全量跑 `视频项目/T01_回归样片`（3 镜覆盖 photo_crop / comfy_i2i / comfy_t2i，固定 seed，参数见其 `project.json` 的 `regression.run_project_args`），跑到 `edit_plan` 为止；首跑 `python pipeline/baseline.py capture 视频项目/T01_回归样片` 生成基线，之后每次 `baseline.py compare`，退出码 1 = 有回退（基线通过的镜头现在失败、字幕重叠、run 非 success），其余差异要能解释。

## 配套参考资料

- `references/批量战役策划与编译指南.md`：Stage 0~5 完整 JSON 结构、模板配比、本地 ComfyUI 首帧融合与批量排期实操。
- `references/全流程作业手册.md`：ComfyUI / 剪映 MCP 命令明细、分轮交接纪律与常见坑表。
- `references/提示词规范.md`：`kf_prompt / motion_prompt / audio_prompt` 分工与规避清单。
- `references/语速与变速联动.md`：`1.7x / 1.3x / 1.0x` 三档节奏参数与台词容量规范。
- `references/门头递进铁律.md`：`storefront_progressive` 模板的开场递进规范与通用禁字底线。
- 历史案例参考：`skills/promo-video-pipeline/`（顺风顺水洗浴中心早期探店策划示例，仅作案例参考，新店请以本主 Skill 为准）。
