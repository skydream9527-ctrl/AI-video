# final 导出验收：PASS

- 成片：`E:\video\_qa_temp\bench_render_20261227_final\runs_j1_r2\campaign\episodes\ep_08_蓝色天花板下面\06_剪映工程\render\final.mp4`
- 字幕基线：`E:\video\_qa_temp\bench_render_20261227_final\runs_j1_r2\campaign\episodes\ep_08_蓝色天花板下面\06_剪映工程\render\clean.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 30.00s，计划 30.00s（差 +0.00s） |
| cut@7.12s | OK | OK  {'baseline_luma': 124.2, 'min_near_cut': 101.1, 'ydif_peak': 20.3, 'elevated_frames': 2} |
| cut@14.25s | OK | OK  {'baseline_luma': 123.9, 'min_near_cut': 122.3, 'ydif_peak': 18.5, 'elevated_frames': 2} |
| cut@21.38s | OK | OK  {'baseline_luma': 126.5, 'min_near_cut': 114.9, 'ydif_peak': 20.9, 'elevated_frames': 2} |
| tail | OK | OK {'median_luma': 91.6, 'min': 91.6, 'max': 91.6} |
| 企划时长 | OK | 导出片长 30 秒，企划 30 秒，偏差 +0 秒 |
| sub01@1.66s | OK | OK 字色像素=8699 行结构=[(941, 1013, 72)] 期望「这柜子通哪儿？」 条带图 strip_01_t001.66.jpg |
| sub02@4.60s | OK | OK 字色像素=10872 行结构=[(940, 1014, 74)] 期望「能传送到浴池吗？」 条带图 strip_02_t004.60.jpg |
| sub03@11.19s | OK | OK 字色像素=9000 行结构=[(940, 1013, 73)] 期望「只通你的衣服。」 条带图 strip_03_t011.19.jpg |
| sub04@13.22s | OK | OK 字色像素=8466 行结构=[(940, 1014, 74)] 期望「洗漱台在这边。」 条带图 strip_04_t013.22.jpg |
| sub05@16.17s | OK | OK 字色像素=10649 行结构=[(940, 1014, 74)] 期望「那券放过期了呢？」 条带图 strip_05_t016.17.jpg |
| sub06@19.71s | OK | OK 字色像素=14301 行结构=[(888, 962, 74), (993, 1066, 73)] 期望「过期不怕，／先看券上规则。」 条带图 strip_06_t019.71.jpg |
| sub07@22.53s | OK | OK 字色像素=8433 行结构=[(942, 1013, 71)] 期望「还真到浴池了。」 条带图 strip_07_t022.53.jpg |
| sub08@24.52s | OK | OK 字色像素=8717 行结构=[(941, 1014, 73)] 期望「原来得自己走！」 条带图 strip_08_t024.52.jpg |
| tail_sub09@29.25s | OK | OK 字色像素=10100 行结构=[(991, 1065, 74)] 期望「更衣柜与洗漱区」 条带图 strip_09_t029.25.jpg |
| peak | OK | 峰值 -2.9dB（上限 -1.5dB） |
| bgm | OK | 尾卡区间平均音量 -44.3dB，源音乐目标 -44.0±2.0dB；是否好听需人工听 |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
