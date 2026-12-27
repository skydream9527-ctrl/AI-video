# final 导出验收：PASS

- 成片：`E:\video\_qa_temp\bench_render_20261227_final\runs_j1_r1\campaign\episodes\ep_07_躺床上还能看山水\06_剪映工程\render\final.mp4`
- 字幕基线：`E:\video\_qa_temp\bench_render_20261227_final\runs_j1_r1\campaign\episodes\ep_07_躺床上还能看山水\06_剪映工程\render\clean.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 34.00s，计划 34.00s（差 +0.00s） |
| cut@8.00s | OK | OK  {'baseline_luma': 122.7, 'min_near_cut': 104.5, 'ydif_peak': 11.1, 'elevated_frames': 10} |
| cut@16.00s | OK | OK  {'baseline_luma': 111.1, 'min_near_cut': 107.7, 'ydif_peak': 20.1, 'elevated_frames': 11} |
| cut@24.00s | OK | OK  {'baseline_luma': 106.2, 'min_near_cut': 90.3, 'ydif_peak': 12.2, 'elevated_frames': 8} |
| tail | OK | OK {'median_luma': 91.3, 'min': 91.3, 'max': 91.3} |
| 企划时长 | OK | 导出片长 34 秒，企划 34 秒，偏差 +0 秒 |
| sub01@1.31s | OK | OK 字色像素=7688 行结构=[(944, 1010, 66)] 期望「老周，山在哪儿？」 条带图 strip_01_t001.31.jpg |
| sub02@4.49s | OK | OK 字色像素=10027 行结构=[(898, 962, 64), (990, 1056, 66)] 期望「我看见上／山的路了。」 条带图 strip_02_t004.49.jpg |
| sub03@10.98s | OK | OK 字色像素=10765 行结构=[(897, 963, 66), (990, 1056, 66)] 期望「那是前台／的山水画。」 条带图 strip_03_t010.98.jpg |
| sub04@13.72s | OK | OK 字色像素=9487 行结构=[(943, 1010, 67)] 期望「先带你去歇歇脚。」 条带图 strip_04_t013.72.jpg |
| sub05@24.76s | OK | OK 字色像素=4622 行结构=[(945, 1009, 64)] 期望「还上山吗？」 条带图 strip_05_t024.76.jpg |
| sub06@27.71s | OK | OK 字色像素=8895 行结构=[(943, 1009, 66)] 期望「今天就到山脚吧。」 条带图 strip_06_t027.71.jpg |
| tail_sub07@33.00s | OK | OK 字色像素=7988 行结构=[(994, 1061, 67)] 期望「休息大厅山水墙」 条带图 strip_07_t033.00.jpg |
| peak | OK | 峰值 -2.9dB（上限 -1.5dB） |
| bgm | OK | 尾卡区间平均音量 -44.1dB，源音乐目标 -44.0±2.0dB；是否好听需人工听 |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
