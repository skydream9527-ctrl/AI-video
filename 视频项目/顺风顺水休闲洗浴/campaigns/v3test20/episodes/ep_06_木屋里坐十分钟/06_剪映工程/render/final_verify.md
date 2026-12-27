# final 导出验收：PASS

- 成片：`E:\video\_sync\AI-video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_06_木屋里坐十分钟\06_剪映工程\render\final.mp4`
- 字幕基线：`E:\video\_sync\AI-video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_06_木屋里坐十分钟\06_剪映工程\render\clean.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 26.00s，计划 26.00s（差 +0.00s） |
| cut@8.00s | OK | OK  {'baseline_luma': 115.3, 'min_near_cut': 101.4, 'ydif_peak': 10.4, 'elevated_frames': 4} |
| cut@16.00s | WARN | UNSURE 前后画面太像，无法自动判定，请人工看 {'baseline_luma': 118.9, 'min_near_cut': 99.8, 'ydif_peak': 9.7, 'elevated_frames': 4} |
| tail | OK | OK {'median_luma': 90.9, 'min': 90.9, 'max': 90.9} |
| 企划时长 | OK | 导出片长 26 秒，企划 26 秒，偏差 +0 秒，参考范围 25～45 秒 |
| sub01@10.32s | OK | OK 字色像素=9304 行结构=[(941, 1012, 71)] 期望「十分钟还掐表啊？」 条带图 strip_01_t010.32.jpg |
| sub02@13.89s | OK | OK 字色像素=8877 行结构=[(893, 961, 68), (993, 1061, 68)] 期望「坐一会儿，／别硬撑。」 条带图 strip_02_t013.89.jpg |
| tail_sub03@25.00s | OK | OK 字色像素=5494 行结构=[(993, 1063, 70)] 期望「桑拿汗蒸」 条带图 strip_03_t025.00.jpg |
| peak | OK | 峰值 -3.0dB（上限 -1.5dB） |
| bgm | OK | 尾卡区间平均音量 -44.0dB，源音乐目标 -44.0±2.0dB；是否好听需人工听 |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
