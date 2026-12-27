# final 导出验收：PASS

- 成片：`E:\video\_sync\AI-video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_03_这手法，是不是练过\06_剪映工程\render\final.mp4`
- 字幕基线：`E:\video\_sync\AI-video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_03_这手法，是不是练过\06_剪映工程\render\clean.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 31.04s，计划 31.05s（差 -0.01s） |
| cut@9.75s | OK | OK  {'baseline_luma': 105.2, 'min_near_cut': 80.1, 'ydif_peak': 16.9, 'elevated_frames': 3} |
| cut@19.50s | OK | OK  {'baseline_luma': 106.0, 'min_near_cut': 102.7, 'ydif_peak': 17.7, 'elevated_frames': 3} |
| tail | OK | OK {'median_luma': 91.4, 'min': 91.4, 'max': 91.4} |
| 企划时长 | OK | 导出片长 31.042 秒，企划 31 秒，偏差 +0.042 秒，参考范围 25～45 秒 |
| sub01@12.13s | OK | OK 字色像素=8622 行结构=[(940, 1013, 73)] 期望「这手法，练过吧？」 条带图 strip_01_t012.13.jpg |
| sub02@16.27s | OK | OK 字色像素=9540 行结构=[(941, 1014, 73)] 期望「我还有俩问题。」 条带图 strip_02_t016.27.jpg |
| sub03@21.71s | OK | OK 字色像素=6258 行结构=[(940, 1014, 74)] 期望「一人一床一技师。」 条带图 strip_03_t021.71.jpg |
| sub04@27.13s | OK | OK 字色像素=10005 行结构=[(941, 1014, 73)] 期望「哎，那俩问题呢？」 条带图 strip_04_t027.13.jpg |
| tail_sub05@30.15s | OK | OK 字色像素=8206 行结构=[(991, 1065, 74)] 期望「专业技师手法」 条带图 strip_05_t030.15.jpg |
| peak | OK | 峰值 -2.8dB（上限 -1.5dB） |
| bgm | OK | 尾卡区间平均音量 -44.4dB，源音乐目标 -44.0±2.0dB；是否好听需人工听 |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
