# 剪映分轮记录：顺风顺水休闲洗浴 · ep_01 顺风顺水·下班就能去（全卖点高密度宣传）

| 轮次 | 内容 | 方式 | 需求字符 | 附件 | 本地预检 |
|---|---|---|---|---|---|
| r01 | 画面骨架 | new | 1102 | 10 | 可提交 |
| r02 | 字号校准 | followup | 782 | 0 | 可提交 |
| r03 | 字幕补齐 | followup | 1332 | 0 | 可提交 |
| r04 | BGM | followup | 453 | 1 | 可提交 |

每轮固定三步（在仓库根目录执行），验收 FAIL 不进下一轮：

```
python pipeline/jy_flow.py submit <本目录>/rNN_request.json
python pipeline/jy_flow.py export <本目录>/rNN_request.json
python pipeline/verify_export.py <本目录>/rNN_request.json
```

会话绑定与每次提交/导出回执记录在 session.json，验收结果写 rNN_verify.md；本目录整体进 git。
