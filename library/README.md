# 持续补充门店视频灵感

## 先写完整故事

打开[文字创意库](index.html#stories)，也可执行 `python pipeline/aiv.py library stories 恐龙`。每条只需一个能讲完的故事。复制 [stories.json](stories.json) 中一项，分配新的 story_数字 编号，填写标题、类型、卖点方向、钩子、动机、矛盾、经过和结尾。封面 cover 和样例 example 可省略。封面是概念画，禁止当作门店照片。

执行 `python pipeline/aiv.py library render` 和 `python pipeline/aiv.py library check` 刷新并核对离线页。文字库和下方分镜灵感库分别计数，门店改写、建集与拍摄见[故事创作流程](../skills/ai-video-production/references/故事创作.md)。

## 已有分镜与对白的灵感

[离线浏览页](index.html) · [给 Grok 的两阶段投稿提示词](inbox/README.md) · [v3 高密度标杆示例](../examples/grok_v3_promo_batch.json) · [v2 兼容示例](../examples/grok_batch.json) · [生产步骤](../skills/ai-video-production/references/批量命令.md)

建议 Grok 按“先筛 12 张一句话创意卡 → 再展开精简 `v3` JSON”两阶段持续提供跨店创意，策划人员或 Agent 用 `library match` 和 `audit` 筛选改写，生产流程继续核验真实素材、企划和成片。只补灵感时不需要启动 ComfyUI 或剪映。

## 一条灵感怎样变成视频

| 阶段 | 文件 | 谁来处理 | 结果 |
|---|---|---|---|
| 创意筛选与投稿 | `library/inbox/批号.json` | Grok 先给 12 张短卡筛选，再展开 5 条 `ai-video-inspiration/v3` JSON（兼容 v2） | 待审原稿，错误不会影响已入库内容 |
| 预检与入库 | `library/items/insp_编号.json` | Agent 运行 `library preview` 核对格式、密度、母题重复和 AI 道具风险，再 `import` | 稳定编号、来源和批号，自动更新 `catalog.json` 与 `index.html` |
| 门店匹配与改写 | `store_profile.json`、`cast_bible.json`、`brief.json` | Agent 先跑 `library match <STORE>` 跨行业初筛，按门店实拍与已确认卖点改写 | 写入本战役 `creative_pool.json`，保留 `inspiration_id` / `track` / `story_pattern` |
| 组合筛选 | `campaign_plan.json`、`creative_review.md`、`总企划表.md` | `creative.py` 结合主观分、母题去重、模板与转化均衡自动挑片并做客观校核 | 确定正式集、备选、试片与组合健康度总览 |
| 制作交付 | `episode.json` → 首帧 → H3 → 变速听写 → FFmpeg | Agent 复核首帧和实片，剪映可用于精修 | 技术检查、人工审片、交付、试片确认后再放量 |

## 三赛道与精简 v3 Schema

灵感库同时支持历史 `ai-video-inspiration/v2`（首批 45 条回归基线原样保留）和新的精简 `ai-video-inspiration/v3`（去掉 5 处重复复述字段，允许 **3～9 镜**与 `broll: true` 零 GPU 实拍空镜）：

- **`promo`（高转化种草）**：6～8 镜短镜快切（5.17s + 实拍 B-roll），目标 ≥2.5 字/秒（30 秒约 90～120 字），带明确 `cta_slot` 与 `decision_reason`。
- **`drama_comedy`（强钩子情景微剧）**：4～6 镜，优先单人自述/正反打（多人同框 ≤50%），目标 ≥1.5 字/秒，避开 10 秒单短句 `R-H3-06` 风险。
- **`sensory`（感官/视觉创意）**：3～4 镜，单人 + 空镜 B-roll，以声画细节与景别变化推进。

每条新增或改写灵感建议标明标准母题 `story_pattern`（如 `counter_intuitive_hook`、`budget_value_breakdown`、`habit_reversal`、`sensory_mystery` 等）和状态 `status`（`draft / verified / gold / archived`）。

## 收稿与入库

从 AI-video 根目录运行。用下面命令试读示例或新投稿：

```sh
python pipeline/aiv.py library preview examples/grok_v3_promo_batch.json
python pipeline/aiv.py library preview library/inbox/spa_20261226_02.json
```

检查 `proposed`、`audit`、`quality_warnings`、`skipped` 和 `similar`，逐条核对原稿。若单批中只有极少数条目未通过校验，可加 `--allow-partial` 只预览或入库合格项并列出 `rejected` 退回原因：

```sh
python pipeline/aiv.py library import library/inbox/spa_20261226_02.json
# 或部分通过入库：
python pipeline/aiv.py library import library/inbox/spa_20261226_02.json --allow-partial

python pipeline/aiv.py library check
python -m unittest discover -s tests -p test_library.py
```

- 投稿由 `source + batch_id` 标识。每次新投稿换批号，灵感自身不传 `id` 与 `origin`。编号从现有最大值加一。
- 同一条完整内容重复提交会跳过。同标题或同钩子且同剧情的改稿会报告原编号并拒绝（或在使用 `--allow-partial` 时记入 `rejected`），防止覆盖原稿。
- `import` 在写入锁内重新验证并独占新文件名，写入失败自动回滚。仅当条目确认无误且索引过期时执行 `python pipeline/aiv.py library render`。

## 检索、审计与门店自动匹配

```sh
# 按多维度筛选检索（支持 --industry / --template / --track / --selling-kind / --style / --solo / --status）
python pipeline/aiv.py library list --industry 洗浴SPA
python pipeline/aiv.py library list --track promo --selling-kind decision_reason
python pipeline/aiv.py library list --solo
python pipeline/aiv.py library search 下班 --track drama_comedy

# 全库或单行业质量体检（含母题分布、平均字/秒、R-H3-06 风险、AI 道具风险、景别单一预警）
python pipeline/aiv.py library audit
python pipeline/aiv.py library audit --industry 洗浴SPA

# 跨行业自动匹配门店：根据门店已确认卖点与实拍照片推荐高性价比灵感
python pipeline/aiv.py library match "stores/顺风顺水休闲洗浴" --limit 15
python pipeline/aiv.py library show insp_01
python pipeline/aiv.py library adapt insp_01
```

改写时按 [门店候选示例](../examples/idea.json) 补入已确认的 `primary_selling_point`、`photo_refs`、`track`、`story_pattern` 和独立评分，保留 `inspiration_id` 追溯来源。`plan` 会结合客观评分校核、母题去重和模板/转化配比选片，并在 `creative_review.md` 输出组合健康度总览。
