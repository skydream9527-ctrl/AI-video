# 持续补充门店视频灵感

[离线浏览页](index.html) · [给 Grok 的投稿提示词](inbox/README.md) · [完整批次示例](../examples/grok_batch.json) · [生产步骤](../skills/ai-video-production/references/批量命令.md)

建议 Grok 持续提供跨店创意，策划人员或 Agent 负责筛选和改写，生产流程继续核验真实素材、企划和成片。只补灵感时不需要启动 ComfyUI 或剪映。

## 一条灵感怎样变成视频

| 阶段 | 文件 | 谁来处理 | 结果 |
|---|---|---|---|
| 投稿 | `library/inbox/批号.json` | Grok 按样例提供核心思路、卖点、场景、人物、对话、台词和分镜 | 待审原稿，错误不会影响已入库内容 |
| 入库 | `library/items/insp_编号.json` | Agent 先预览和复核，再按批次追加 | 稳定编号、来源和批号，自动更新 catalog.json 与 index.html |
| 门店改写 | 门店的 store_profile.json、cast_bible.json 与本次 brief.json | Agent 按卖点、实拍、角色和预算选择灵感 | 写入本战役 creative_pool.json，独立 idea 编号，保留 inspiration_id |
| 筛选 | campaign_plan.json、creative_review.md、总企划表.md | 程序评分、检查卖点和相似项，用户确认企划 | 确定正式集、备选和试片 |
| 制作 | episode.json → 首帧 → H3 → 变速听写 → FFmpeg | Agent 复核首帧和实片，剪映可用于精修 | 技术检查、人工审片、交付、试片确认后再放量 |

首批 45 条均保留在原路径。其行业分布作为首批回归用例。新行业随入库自动出现在浏览页。新增灵感不会重新编译已确认的企划或自动修改角色库。后续优先补单人动作、单人旁白和少切镜场景，给单卡生产保留省时的选择。

## 收稿与入库

从 AI-video 根目录运行。用下面第一条命令可以安全试读示例。实际投稿另存到 inbox，路径按批号替换。

```sh
python pipeline/aiv.py library preview examples/grok_batch.json
python pipeline/aiv.py library preview library/inbox/spa_20261223_01.json
```

检查 proposed、skipped 和 similar，逐条读原稿。程序核对结构、镜数、角色、对白、时长和若干禁说词。近似提示只做文本比对，漏掉的改写、夸大宣传和实拍可行性仍需人或 Agent 判断。确认接受一整批后执行以下操作。

```sh
python pipeline/aiv.py library import library/inbox/spa_20261223_01.json
python pipeline/aiv.py library check
python -m unittest discover -s tests -p test_library.py
```

- 投稿由 `source + batch_id` 标识。每次新投稿换批号，灵感自身不传 id。编号从现有最大值加一，支持 insp_46、insp_100 及更大的编号。以 import 结果为准。
- 同一条完整内容重复提交会跳过。同标题或同钩子且同剧情的改稿会报告原编号并拒绝整批，防止改写覆盖原稿。同批号不能继续追加新条目。确需修订已入库内容时单独审阅变更。
- import 在写入锁内重新验证并独占新文件名。常规写入失败会回滚本批新文件。异常断电后先检查工作区、残留锁和实际编号。仅当条目确认无误且索引过期时执行 `python pipeline/aiv.py library render` 重建索引和浏览页。
- 原始投稿不纳入 Git。入库后检查差异，提交新增条目与两个生成文件。多台机器应先同步最新版本，避免各自从同一编号开始写。

## 收稿统计

`python pipeline/aiv.py library audit --industry 洗浴SPA` 查看选定行业，省略筛选可看全库。preview 和 import 的 audit 只统计拟新增项，跳过项单列。solo_ids 按所有镜头实际出现的角色去重，no_multi_cast_ids 也包含多人分镜反打。timing_review 给出偏差超过 1 秒的条目和就近可行镜数，负数表示短于目标。预检不替代实拍、宣传承诺和剧情复核。见[八条洗浴灵感审阅](../docs/批量生产与创意复核_20261226.md)。

## 改写与生产风险

```sh
python pipeline/aiv.py library list --industry 洗浴SPA
python pipeline/aiv.py library search 下班 --industry 洗浴SPA
python pipeline/aiv.py library show insp_01
python pipeline/aiv.py library adapt insp_01
```

改写时按 [门店候选示例](../examples/idea.json) 补入已确认的 primary_selling_point、photo_refs 和独立评分。保留 `"inspiration_id": "insp_01"` 追溯来源，原创候选可省略。plan 核对引用，标记同源入选项，保留原有 1.5～2 倍候选数量、企划确认和试片确认。

adapt 使用当前默认 H3 每镜 10.125 秒、无独立片头、有对应剪辑风格尾卡的假设。preset_sec 为按原节奏预估的时长。same_shots 为保留镜数、允许 1～2 倍变速的预估。review_shot_count 表示调整后仍偏离目标超过 1 秒，仅供改写前提示。实际生成以本店素材、单集编译和成片测量为准。multi_cast_shots 列出需核对站位的镜头，库内 A、B 等角色代号须重新映射本店角色。

首批 45 条中有 37 条三镜、8 条四镜，全部含多人同框。在上述假设下，按原节奏有 41 条偏差超过 1 秒，按目标适配后有 13 条仍需核对镜数。建议优先重写这些创意，增加有情节作用的镜头或调整目标。原稿和已确认企划均保留。
