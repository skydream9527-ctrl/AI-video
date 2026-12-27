# final 导出验收：PASS

- 成片：`E:\video\_qa_temp\bench_render_20261227_final\runs_j1_r1\campaign\episodes\ep_09_两百多，泡得舒服\06_剪映工程\render\final.mp4`
- 字幕基线：`E:\video\_qa_temp\bench_render_20261227_final\runs_j1_r1\campaign\episodes\ep_09_两百多，泡得舒服\06_剪映工程\render\clean.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 40.46s，计划 40.46s（差 -0.00s） |
| cut@7.79s | OK | OK  {'baseline_luma': 112.2, 'min_near_cut': 106.0, 'ydif_peak': 29.1, 'elevated_frames': 2} |
| cut@15.58s | OK | OK  {'baseline_luma': 117.8, 'min_near_cut': 104.9, 'ydif_peak': 21.4, 'elevated_frames': 2} |
| cut@23.38s | OK | OK  {'baseline_luma': 117.0, 'min_near_cut': 113.8, 'ydif_peak': 20.2, 'elevated_frames': 2} |
| cut@31.17s | OK | OK  {'baseline_luma': 118.5, 'min_near_cut': 104.3, 'ydif_peak': 21.0, 'elevated_frames': 2} |
| tail | OK | OK {'median_luma': 91.9, 'min': 91.9, 'max': 91.9} |
| 企划时长 | WARN | 导出片长 40.458 秒，企划 30 秒，偏差 +10.458 秒，调整记录 为保猜价短句『八开头的/五开头的』变速后清晰可辨（原fit_duration拟合1.776x，实测1.32x-1.45x Whisper small变速听写均产生误听，1.3x相似度1.0），改用官方vlog_standard 1.3x口播预设，片长相应由30s调整至约40.4s（在25-45s参考范围内），不改动企划原文件。请复核镜头数量、节奏档位及尾卡时长 |
| sub01@3.75s | OK | OK 字色像素=12029 行结构=[(888, 961, 73), (992, 1017, 25), (1020, 1065, 45)] 期望「七十分钟的／云舒意境。」 条带图 strip_01_t003.75.jpg |
| sub02@6.65s | OK | OK 字色像素=8192 行结构=[(940, 1014, 74)] 期望「得四位数吧？」 条带图 strip_02_t006.65.jpg |
| sub03@10.69s | OK | OK 字色像素=4548 行结构=[(940, 1013, 73)] 期望「少猜一位。」 条带图 strip_03_t010.69.jpg |
| sub04@13.57s | OK | OK 字色像素=9839 行结构=[(940, 1014, 74)] 期望「再给你两次机会。」 条带图 strip_04_t013.57.jpg |
| sub05@18.17s | OK | OK 字色像素=5140 行结构=[(942, 1013, 71)] 期望「八开头的？」 条带图 strip_05_t018.17.jpg |
| sub06@21.36s | OK | OK 字色像素=5620 行结构=[(942, 1013, 71)] 期望「五开头的？」 条带图 strip_06_t021.36.jpg |
| sub07@25.93s | OK | OK 字色像素=11066 行结构=[(888, 961, 73), (995, 1066, 71)] 期望「这款团购，／两百多。」 条带图 strip_07_t025.93.jpg |
| sub08@29.17s | OK | OK 字色像素=10917 行结构=[(940, 1014, 74)] 期望「具体价看团购页。」 条带图 strip_08_t029.17.jpg |
| sub09@32.17s | OK | OK 字色像素=14322 行结构=[(888, 961, 73), (993, 1066, 73)] 期望「随时退的条／件也看清。」 条带图 strip_09_t032.17.jpg |
| sub10@34.99s | OK | OK 字色像素=10427 行结构=[(939, 1014, 75)] 期望「光算账我就累了。」 条带图 strip_10_t034.99.jpg |
| tail_sub11@39.71s | OK | OK 字色像素=11314 行结构=[(991, 1065, 74)] 期望「两百多，泡得舒服」 条带图 strip_11_t039.71.jpg |
| peak | OK | 峰值 -2.9dB（上限 -1.5dB） |
| bgm | OK | 尾卡区间平均音量 -44.1dB，源音乐目标 -44.0±2.0dB；是否好听需人工听 |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
