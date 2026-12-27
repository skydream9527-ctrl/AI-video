# final 导出验收：PASS

- 成片：`E:\video\_sync\AI-video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_02_浴资里还带一池子水\06_剪映工程\render\final.mp4`
- 字幕基线：`E:\video\_sync\AI-video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_02_浴资里还带一池子水\06_剪映工程\render\clean.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 33.00s，计划 33.00s（差 +0.00s） |
| cut@7.88s | OK | OK  {'baseline_luma': 114.8, 'min_near_cut': 114.2, 'ydif_peak': 20.2, 'elevated_frames': 2} |
| cut@15.75s | WARN | UNSURE 前后画面太像，无法自动判定，请人工看 {'baseline_luma': 116.7, 'min_near_cut': 114.7, 'ydif_peak': 7.5, 'elevated_frames': 2} |
| cut@23.62s | OK | OK  {'baseline_luma': 119.9, 'min_near_cut': 110.1, 'ydif_peak': 17.3, 'elevated_frames': 2} |
| tail | OK | OK {'median_luma': 91.8, 'min': 91.8, 'max': 91.8} |
| 企划时长 | OK | 导出片长 33 秒，企划 33 秒，偏差 +0 秒，参考范围 25～45 秒 |
| sub01@1.48s | OK | OK 字色像素=6220 行结构=[(942, 1013, 71)] 期望「老周，等一下！」 条带图 strip_01_t001.48.jpg |
| sub02@5.09s | OK | OK 字色像素=10795 行结构=[(889, 961, 72), (992, 1065, 73)] 期望「泡这个池子／另算钱吗？」 条带图 strip_02_t005.09.jpg |
| sub03@8.95s | OK | OK 字色像素=10157 行结构=[(940, 1014, 74)] 期望「男士浴资含泡澡。」 条带图 strip_03_t008.95.jpg |
| sub04@12.90s | OK | OK 字色像素=11165 行结构=[(888, 961, 73), (992, 1065, 73)] 期望「那我能泡／多大一块？」 条带图 strip_04_t012.90.jpg |
| sub05@19.66s | OK | OK 字色像素=4531 行结构=[(940, 1013, 73)] 期望「多大一块？」 条带图 strip_05_t019.66.jpg |
| sub06@21.90s | OK | OK 字色像素=14110 行结构=[(889, 961, 72), (994, 1065, 71)] 期望「你来泡澡还／是量房啊？」 条带图 strip_06_t021.90.jpg |
| sub07@25.96s | OK | OK 字色像素=7985 行结构=[(940, 1014, 74)] 期望「我先去冲个澡！」 条带图 strip_07_t025.96.jpg |
| sub08@28.84s | OK | OK 字色像素=6851 行结构=[(942, 1013, 71)] 期望「不量尺寸啦？」 条带图 strip_08_t028.84.jpg |
| tail_sub09@32.25s | OK | OK 字色像素=10014 行结构=[(991, 1065, 74)] 期望「男士浴资含泡澡」 条带图 strip_09_t032.25.jpg |
| peak | OK | 峰值 -2.8dB（上限 -1.5dB） |
| bgm | OK | 尾卡区间平均音量 -44.6dB，源音乐目标 -44.0±2.0dB；是否好听需人工听 |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
