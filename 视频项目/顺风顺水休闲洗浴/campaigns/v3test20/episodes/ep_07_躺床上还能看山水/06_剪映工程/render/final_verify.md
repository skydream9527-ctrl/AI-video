# final 导出验收：PASS

- 成片：`E:\video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_07_躺床上还能看山水\06_剪映工程\render\final.mp4`
- 字幕基线：`E:\video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_07_躺床上还能看山水\06_剪映工程\render\clean.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 34.00s，计划 34.00s（差 +0.00s） |
| cut@8.00s | WARN | UNSURE 前后画面太像，无法自动判定，请人工看 {'baseline_luma': 116.8, 'min_near_cut': 105.1, 'ydif_peak': 9.7, 'elevated_frames': 11} |
| cut@16.00s | OK | OK  {'baseline_luma': 110.9, 'min_near_cut': 102.9, 'ydif_peak': 12.9, 'elevated_frames': 14} |
| cut@24.00s | OK | OK  {'baseline_luma': 103.6, 'min_near_cut': 91.2, 'ydif_peak': 11.6, 'elevated_frames': 8} |
| tail | OK | OK {'median_luma': 91.3, 'min': 91.3, 'max': 91.3} |
| 企划时长 | OK | 导出片长 34 秒，企划 34 秒，偏差 +0 秒，参考范围 25～45 秒 |
| sub01@1.99s | OK | OK 字色像素=7707 行结构=[(944, 1010, 66)] 期望「老周，山在哪儿？」 条带图 strip_01_t001.99.jpg |
| sub02@4.73s | OK | OK 字色像素=10051 行结构=[(898, 962, 64), (991, 1056, 65)] 期望「我看见上／山的路了。」 条带图 strip_02_t004.73.jpg |
| sub03@10.36s | OK | OK 字色像素=10797 行结构=[(897, 963, 66), (990, 1056, 66)] 期望「那是前台／的山水画。」 条带图 strip_03_t010.36.jpg |
| sub04@13.60s | OK | OK 字色像素=9513 行结构=[(943, 1010, 67)] 期望「先带你去歇歇脚。」 条带图 strip_04_t013.60.jpg |
| sub05@25.09s | OK | OK 字色像素=4635 行结构=[(945, 1009, 64)] 期望「还上山吗？」 条带图 strip_05_t025.09.jpg |
| sub06@27.83s | OK | OK 字色像素=8897 行结构=[(943, 1010, 67)] 期望「今天就到山脚吧。」 条带图 strip_06_t027.83.jpg |
| tail_sub07@33.00s | OK | OK 字色像素=7981 行结构=[(994, 1061, 67)] 期望「休息大厅山水墙」 条带图 strip_07_t033.00.jpg |
| peak | OK | 峰值 -2.9dB（上限 -1.5dB） |
| bgm | OK | 尾卡区间平均音量 -44.2dB，源音乐目标 -44.0±2.0dB；是否好听需人工听 |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
