# final 导出验收：PASS

- 成片：`E:\video\_qa_temp\bench_render_20261227_final\runs_j1_r1\campaign\episodes\ep_10_随时退，这三个字最管用\06_剪映工程\render\final.mp4`
- 字幕基线：`E:\video\_qa_temp\bench_render_20261227_final\runs_j1_r1\campaign\episodes\ep_10_随时退，这三个字最管用\06_剪映工程\render\clean.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 29.96s，计划 29.97s（差 -0.01s） |
| cut@7.04s | OK | OK  {'baseline_luma': 107.1, 'min_near_cut': 104.1, 'ydif_peak': 10.9, 'elevated_frames': 3} |
| cut@14.08s | OK | OK  {'baseline_luma': 107.4, 'min_near_cut': 105.4, 'ydif_peak': 13.2, 'elevated_frames': 3} |
| cut@21.13s | WARN | UNSURE 前后画面太像，无法自动判定，请人工看 {'baseline_luma': 106.9, 'min_near_cut': 105.8, 'ydif_peak': 7.6, 'elevated_frames': 3} |
| tail | OK | OK {'median_luma': 90.8, 'min': 90.8, 'max': 90.9} |
| 企划时长 | OK | 导出片长 29.958 秒，企划 30 秒，偏差 -0.042 秒 |
| sub01@2.87s | OK | OK 字色像素=9869 行结构=[(889, 961, 72), (994, 1066, 72)] 期望「买之前我／先问一句。」 条带图 strip_01_t002.87.jpg |
| sub02@5.61s | OK | OK 字色像素=12378 行结构=[(891, 961, 70), (994, 1065, 71)] 期望「随时退，／是这么退吗？」 条带图 strip_02_t005.61.jpg |
| sub03@10.03s | OK | OK 字色像素=11426 行结构=[(888, 961, 73), (992, 1065, 73)] 期望「人站好，／说的是退券。」 条带图 strip_03_t010.03.jpg |
| sub04@12.70s | OK | OK 字色像素=11665 行结构=[(890, 962, 72), (995, 1065, 70)] 期望「先看团购／页怎么写。」 条带图 strip_04_t012.70.jpg |
| sub05@15.49s | OK | OK 字色像素=9088 行结构=[(943, 1013, 70)] 期望「那我忘了用呢？」 条带图 strip_05_t015.49.jpg |
| sub06@19.00s | OK | OK 字色像素=13288 行结构=[(888, 962, 74), (992, 1066, 74)] 期望「过期不怕，／也得看条件。」 条带图 strip_06_t019.00.jpg |
| sub07@22.42s | OK | OK 字色像素=13801 行结构=[(891, 961, 70), (993, 1066, 73)] 期望「随时退，／规则看明白了。」 条带图 strip_07_t022.42.jpg |
| sub08@24.46s | OK | OK 字色像素=9807 行结构=[(940, 1014, 74)] 期望「这回能往前走了。」 条带图 strip_08_t024.46.jpg |
| tail_sub09@29.07s | OK | OK 字色像素=4886 行结构=[(994, 1064, 70)] 期望「随时退」 条带图 strip_09_t029.07.jpg |
| peak | OK | 峰值 -2.9dB（上限 -1.5dB） |
| bgm | OK | 尾卡区间平均音量 -44.2dB，源音乐目标 -44.0±2.0dB；是否好听需人工听 |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
