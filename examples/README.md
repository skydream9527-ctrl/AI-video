# 只读示例

- [精简单集](episode-v2.json) 和 [角色](cast-character.json) 展示字段，使用前替换角色引用、门店事实和参考图路径。
- [顺风顺水首批 4 条分镜](v3test20_batch1/README.md)与[预检导入脚本](prepare_v3test20_batch1.py)仅适用 `v3test20`。默认在临时目录预演，`--apply` 要求试片已放行且目标为空剧本。见 [Windows 操作步骤](../archive/执行提示词/Windows执行提示词_20261224_首批四条.md)。
- [第二批 4 条分镜](v3test20_batch2/README.md)沿用上述工具，显式指定 `--batch 2`。第一批和第二批均可只读检查现场修订。
- [单人故事投稿示例](spa_solo_batch.json)含 3 条洗浴灵感，使用 `python pipeline/aiv.py library preview examples/spa_solo_batch.json` 在写入前看审阅项。
- [单条候选创意](idea.json) 可放入 creative_pool.json 的 ideas 数组。按目标条数补足不同创意。
- [灵感与素材库](../library/README.md) 首批含 45 条跨行业灵感。用 [Grok 批次示例](grok_batch.json) 预览新投稿，改写后再写入战役候选池。

- [单集回归输入](../视频项目/T01_回归样片/episode.json) 展示三种首帧模式。
- [五条企划](../stores/顺风顺水休闲洗浴/campaigns/202612_动物来客5条/总企划表.md) 供参考，使用前重新核实素材、价格和条款。
- [历史项目](../视频项目/) 沿用原目录。测试在临时副本执行。
- ep_05 的 [12 月 24 日修复副本](repair_ep05_20261224.py) 从 Windows 的 `ep05fix_*` 现场准备输入，[壁灯检查](check_ep05_lamp.py) 可回放归档拼图或读原速视频。两者都不提交生成任务。详见[逐镜复测步骤](../archive/执行提示词/Windows执行提示词_20261224_ep05画面复测.md)。
