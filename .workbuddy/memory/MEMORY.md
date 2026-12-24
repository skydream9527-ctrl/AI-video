# 项目长期记忆 · AI-video 短视频流水线

## 创作约定（长期遵守；2026-12-19 按 GitHub v2.0 新方案校订适用范围）

> **重要口径更新（2026-12-19）**：从 `origin/main` 同步的「批量短视频生产体系 v2.0」已把下列两项
> 从**全局硬约束**降级为**按模板/档位适用的可选规范**（见 `skills/ai-video-production/SKILL.md` v2.0）：
> - 门头递进只约束 `storefront_progressive` 模板；`hook_first` / `ip_series` / `ambient_showcase` 可不用门头开场；
> - 变速由全线 1.7x 改为 `comedy_fast 1.7x` / `vlog_standard 1.3x` / `ambient_chill 1.0x` 三档。
> **仍是全局铁律**：真实边界与禁字、H3 原生出声（禁 TTS）、生成阶段正常语速、单一数据源 + 串行算力；
> 「生成画面不出招牌文字/店名，真实门头只走实拍片头静帧与门头尾卡」升为所有模板通用的底线。
> 下文的门头递进与 1.7x 细节**保留为原始约定的完整记录**，供 `storefront_progressive` / `comedy_fast` 集复用，
> 不再作为所有新项目的默认全局口径。复查详见 `docs/合并复查与调整建议_20261219.md`。

### 探店类视频：门头·门牌 → 环境 → 情节，逐步递进（适用 `storefront_progressive` 模板）
> 2026-12-14 用户明确要求「要记住」，适用于探店 / 门店宣传类视频；同日晚按用户要求进一步优化开场顺序与语速。

- **必须从门头 / 招牌开始**，不能一上来就切到店内深处，也不能打乱场景顺序。
- **本轮细化的开场顺序（用户要求记住并优化）**：**先介绍店的门头、门牌 → 再介绍店的环境 → 然后才开始进入情节**。
  不许环境没交代完就进包袱 / 一问一答 / 抛价格。
- 整条片子是**逐步递进的过程**：门头·门牌 → 店的环境 → 情节 → 依次深入各功能区 → 体验 → 收尾 CTA，
  镜头与动线一层层往里走，每一段都比上一段"更进一层"。
- **卖点也跟着动线由浅入深**：环境 / 门面 → 商品或服务特点 → 店铺决策理由（价格、承诺、CTA），
  不要在第一段就把核心卖点或价格抛完。
- 与既有结构兼容：3 段 × 10s 时，片头 0.5–1s 真实门头静帧；段 01 前半 = 门框 / 推门进店 + 第一层环境全景（不进情节），
  段 01 后半 = 一问一答启动；段 02 深入核心服务场景与情节主体，段 03 收体感、决策理由与 CTA。
  段 01 `motion_prompt` 以门框 / 玻璃门 establishing shot 起手，`audio_prompt` 第一句只讲门面 / 环境。
- 门头招牌实拍（`20261213-182352.jpg`）带文字，与"生成画面不出招牌文字"冲突，处理方式：**片头由剪映叠 0.5–1s 真实门头静帧**（实拍非生成，叠在段 01 开头不加长成片），段 01 首帧取避开招牌文字的门框 / 玻璃门裁切、画面从"推门进店"开始；**店名不进生成画面**，避免乱码招牌，尾卡沿用现有门头图。

### 语速与节奏（本轮调优；适用 `comedy_fast` 档位）
- **当前 `comedy_fast` 档 1.7x 后期变速**（`pipeline/local_speedup.py`，比上一版 1.5x 又快 13.3%）；用户要求"比现在这版依旧要更快一点"。v2.0 另两档为 1.3x / 1.0x。
- 生成阶段 `dialogue_style` / `audio_prompt` 一律正常语速、清晰咬字；**禁止生成提速 + 后期变速二次提速**（004 吞字教训）。
- 改 factor 必须联动：每段 5.88s、三段约 17.65s（+尾卡 2.0s ≈ 19.65s）、叠化点 5.88/11.76s、字幕 = ASR 实测 ÷1.7、BGM 单条 0–17.65s、台词建议 ≤12 汉字。atempo 上限 2.0，1.8x 为可考虑上限。
- 生成段仍 243 帧 / 10.125s 不缩短，留足语音空间保口型对齐。

## 相关文档
- 未落地创意与脚本思路：`idea/探店宣传_脚本与思路_v0.md`
- **全流程执行 Skill（项目内单独子目录）**：`skills/ai-video-production/SKILL.md` + 4 份 `references/`（作业手册 / 提示词规范 / 语速与变速联动 / 门头递进铁律），备份 `skills/ai-video-production.zip`
- 创作方法 Skill：`skills/promo-video-pipeline/SKILL.md` + `references/探店宣传_脚本与思路.md`，备份 `skills/promo-video-pipeline.zip`
- 流水线与硬约束：`README.md`；当日工作记录：`.workbuddy/memory/YYYY-MM-DD.md`
- GitHub：`https://github.com/skydream9527-ctrl/AI-video`（main），文本资产随代码同步，媒体按 `.gitignore` 不进仓库

## 视听分工与角色一致性底线（2026-12-19 用户复盘后新增，全局适用）

- **画面 + 人物对白在同一个 `MiniMaxH3ImageToVideo` 工作流一次生成**：`kf_prompt + motion_prompt + audio_prompt`
  拼成同一个 prompt，H3 原生出声口型同步；禁 TTS / 配音 / 后期替换人声，不做额外音画对齐。
- **H3 生成段不配字幕、不配 BGM**；字幕与一条连续 BGM（-26dB、末 0.4s 淡出）只在剪映添加。
  **字幕时间轴只能用变速后 `fast_XX.asr.json` 的 ASR 实测逐句匹配**（`edit_plan.py` + `qa_shot.match_lines`，
  段内偏移 + 段起始绝对时间 ± SUB_PAD=0.2s，fast 已变速不再除倍率）；
  `audio_prompt` 预排锚点只用于出片前 `preflight.py` 预估，**绝不可写进剪映需求**。
  12-19 实测：预排字幕与实测最大错位 2.52s、14 条全部对不上；相邻句交叠按重叠中点切分留 0.08s。
- **逐镜角色数量写死**：基础 1 外星人 + 1 地球人类；仅 `cast_policy.therapist_shots` 白名单镜头多
  1 名不出声技师；其余镜头禁店员/接待/顾客/背景路人。`kf_prompt` 与 `motion_prompt` 逐字写入
  `frame_anchor_two/three` 人数锚，每镜显式 `cast` 人数声明，`check_shots.check_av_cast()` 统一拦截。
- 外形微调只改 `characters` 并同步全文替换所有提示词；外星人的角要醒目
  （`TWO PROMINENT LONG SLENDER SILVER HORNS`），**人类造型/浴袍/五官保持用户认可的版本**。
- 规范落地：`skills/ai-video-production/references/提示词规范.md` §6、SKILL.md 铁律补强细则、
  `docs/优化方案_20261219_视听一致_时间轴匹配_角色一致性.md`。

## H3 实操经验（2026-12-20 全量重出 7 段后实测）

- **句间静默比负面词更管用**：`audio_prompt` 两句锚点间隔 0.30s 时，H3 高频「多出人声」
  （shot_03 连续 5 个 seed 失败）；把第二句从 2.9–6.5s 拉开到 4.0–7.2s（静默 1.4s）后一次通过。
  `check_shots` 的 need_gap 提示（≥0.68s）不是可忽略的软提示。
- **句后长静默同样会诱发复念（2026-12-22 V3 实机新增）**：`ambient_showcase` 每镜只写 1 句
  5 字台词（锚 0.4–2.6s）时，后面约 7.5s 空白会让 H3 复读/补念（ep_05 shot_01 连续 3 seed
  「多出人声」失败，换 seed + SILENCE_BOOST 均无效）。补第二句锚在 4.0–7.6s（句间 1.4s）后
  第 1 次即通过。**少台词氛围款也建议每镜至少 2 句短锚点**，比堆负面词有效。
- **长提示词会稀释尾部约束**：`kf + motion + audio` 拼装后 audio 在最后，
  把禁字幕/禁重复角色规则插到 `kf_prompt` 的 style 原文之后、严格音频规则插到 `audio_prompt` 开头，
  比在末尾追加 `SILENCE_BOOST` 有效；注意 `kf_prompt` 必须以 style 原文开头否则 check_shots 报错。
- **H3 会自发渲染中英双语台词字幕**（新旧版均出现，仅人物说话时动态出现），`no subtitles` +
  换 seed 均不能稳定抑制。这是「字幕只在剪映配」的实质障碍，需剪映侧裁切/遮挡画面底部
  约 78%–92% 的字幕带，否则与剪映字幕重影。
- **i2i 角色复制**：实拍底图含镜子/多人时 Z-Image 会画出两个带角外星人或把技师"外星化"；
  人数锚须写「Exactly ONE horned alien / no horned staff」，`negative` 加
  duplicate characters / alien face on human characters；多 seed 候选目视挑图（每格约 3s）最省卡。
- `run-project` 因某段连续质检失败异常退出时，变速阶段不会执行，fast 段会滞后于源片；
  用 `pipeline/_work/refresh_fast.py <镜头序号...>` 补跑（speed_up + qa_shot.run 同源）。

## H3 提示词铁律（2026-12-21 ep_05 shot_03 累计 11 seed 失败后确立，全局适用）

- **`audio_prompt` 中每句中文台词只能出现一次**。H3 会把提示词里出现的中文串当作要念的词块，
  出现几次就念几次：前置规则里写了 `...4 Chinese characters 手法到家`，第二句就被念两遍、
  台词顺序打乱，换 seed / 拉长静默 / 改台词都无效。规则与音色描述一律用英文，
  中文台词只在各自的 `speaks ... : <台词>` 处出现一次。检查方法：统计中文串在
  `kf_prompt + motion_prompt + audio_prompt` 拼成的总 prompt 中出现次数。
- 剪映 Agent 不可用时的合规降级：`pipeline/_work/local_finish_animal.py` 用两份 ffmpeg 能力互补
  （剪映版 `xfade` 叠化拼接、bilibili 版 libass 烧字幕 + 混音 + `libx264`），
  只用变速后 fast 段 + `fast_XX.asr.json` 实测时间轴（叠化段偏移 0/-0.15/-0.30/-0.45/-0.60s），
  ASS `Fontsize=100` + `ScaleX=70` + `MarginV=230` 才够验收行高 ≥60px。
- 完整复盘见 `docs/执行全过程日志_20261221_动物来客5条.md`，日志原文与脚本快照见
  `docs/执行日志原文_20261221_动物来客5条/`。

## 交付口径（2026-12-23 `e6315ff` 后，全局适用；覆盖上文「字幕与 BGM 只在剪映添加」）

- **正式成片由 ffmpeg 渲染**：`aiv.py render EP` / `run --stage edit`，按 `timeline.json` 落画面、叠化、字幕、配乐、尾卡与电平；产物 `06_剪映工程/render/final.mp4` + `clean.mp4`（无字幕基线，可导入剪映精修）、`final_verify.md`、`final_verify/` 条带图、`render.json`。需 ffmpeg 含 libass 与中文字体（`subtitle_font.py` 按字体度量换算字号，单字高约 75px）。
- **剪映降级为可选人工精修**：`jy` 分轮、`confirm-switch` 需用户授权切换草稿，且仍受剪映「保存并关闭当前草稿」GUI 安全门限制（12-23 两次授权切换均被客户端取消，非代码缺陷）；精修版可用 `verify` + `deliver --video <EXPORT>` 替换 ffmpeg 成片。
- 成片、时间线、报告与无字幕基线按哈希绑定，渲染途中重排时间线会拒绝旧成片；剪映会话卡住不影响 ffmpeg 交付；剪映在线不再计入 `bridge.py check` 结论。
- **仍是铁律**：H3 原生出声（禁 TTS）、字幕时间轴只能用变速后 ASR 实测逐句匹配、生成阶段正常语速、真实边界与禁字、单一数据源与串行算力。
- 实机复测：316 项单测 OK(skipped=1)；T01/ep_01/ep_05 三条 PASS（11–12s/条），配乐偏轻与企划时长偏差为 WARN；完整日志 `docs/执行全过程日志_20261223_ffmpeg渲染与剪映精修复测.md`，证据 `docs/执行日志原文_20261223_ffmpeg渲染与剪映精修复测/`。
