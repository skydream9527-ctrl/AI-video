# final 导出验收：PASS

- 成片：`D:\video\pipeline\_work\accept_20261223_103358\isolated\视频项目\T01_回归样片_WindowsV3_20261223_R1\06_剪映工程\render\final.mp4`
- 字幕基线：`D:\video\pipeline\_work\accept_20261223_103358\isolated\视频项目\T01_回归样片_WindowsV3_20261223_R1\06_剪映工程\render\clean.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 25.38s，计划 25.38s（差 -0.00s） |
| cut@7.79s | OK | OK  {'baseline_luma': 115.3, 'min_near_cut': 108.3, 'ydif_peak': 12.4, 'elevated_frames': 4} |
| cut@15.58s | OK | OK  {'baseline_luma': 126.7, 'min_near_cut': 106.2, 'ydif_peak': 10.9, 'elevated_frames': 4} |
| tail | OK | OK {'median_luma': 92.6, 'min': 92.6, 'max': 92.6} |
| sub01@2.69s | OK | OK 字色像素=8338 行结构=[(897, 961, 64), (992, 1061, 69)] 期望「下班了，／上楼泡一个」 条带图 strip_01_t002.69.jpg |
| sub02@8.91s | OK | OK 字色像素=7921 行结构=[(941, 1012, 71)] 期望「老规矩，七十分钟」 条带图 strip_02_t008.91.jpg |
| sub03@11.15s | OK | OK 字色像素=6833 行结构=[(942, 1011, 69)] 期望「好嘞，这边请」 条带图 strip_03_t011.15.jpg |
| sub04@17.91s | OK | OK 字色像素=9832 行结构=[(944, 1012, 68)] 期望「两百多，泡得舒服」 条带图 strip_04_t017.91.jpg |
| sub05@21.65s | OK | OK 字色像素=7707 行结构=[(942, 1012, 70)] 期望「随时退，放心来」 条带图 strip_05_t021.65.jpg |
| tail_sub06@24.38s | OK | OK 字色像素=13960 行结构=[(704, 757, 53), (786, 856, 70)] 期望「两百多随时退，／下班就能去」 条带图 strip_06_t024.38.jpg |
| peak | OK | 峰值 -2.8dB（上限 -1.5dB） |
| bgm | WARN | 尾卡区间平均音量 -51.0dB，源音乐目标 -50.9±2.0dB；是否好听需人工听。配乐在位但偏轻，手机外放可能听不见 |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
