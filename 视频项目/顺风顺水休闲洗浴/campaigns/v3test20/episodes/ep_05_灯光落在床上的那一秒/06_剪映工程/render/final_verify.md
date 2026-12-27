# final 导出验收：PASS

- 成片：`E:\video\_sync\AI-video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_05_灯光落在床上的那一秒\06_剪映工程\render\final.mp4`
- 字幕基线：`E:\video\_sync\AI-video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_05_灯光落在床上的那一秒\06_剪映工程\render\clean.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 27.00s，计划 27.00s（差 +0.00s） |
| cut@8.33s | OK | OK  {'baseline_luma': 116.2, 'min_near_cut': 104.9, 'ydif_peak': 10.2, 'elevated_frames': 4} |
| cut@16.67s | OK | OK  {'baseline_luma': 104.8, 'min_near_cut': 100.4, 'ydif_peak': 12.5, 'elevated_frames': 4} |
| tail | OK | OK {'median_luma': 91.9, 'min': 91.9, 'max': 91.9} |
| 企划时长 | OK | 导出片长 27 秒，企划 27 秒，偏差 +0 秒，参考范围 25～45 秒 |
| sub01@1.24s | OK | OK 字色像素=5393 行结构=[(942, 1012, 70)] 期望「先躺一会儿」 条带图 strip_01_t001.24.jpg |
| sub02@3.78s | OK | OK 字色像素=5651 行结构=[(943, 1011, 68)] 期望「这灯真暖」 条带图 strip_02_t003.78.jpg |
| sub03@12.01s | OK | OK 字色像素=8317 行结构=[(943, 1012, 69)] 期望「这里不用说话」 条带图 strip_03_t012.01.jpg |
| sub04@19.63s | OK | OK 字色像素=5292 行结构=[(942, 1011, 69)] 期望「再待一会儿」 条带图 strip_04_t019.63.jpg |
| tail_sub05@26.00s | OK | OK 字色像素=11472 行结构=[(946, 1012, 66), (1042, 1112, 70)] 期望「暖木SPA／房与扇形灯」 条带图 strip_05_t026.00.jpg |
| peak | OK | 峰值 -2.8dB（上限 -1.5dB） |
| bgm | OK | 尾卡区间平均音量 -46.8dB，源音乐目标 -46.5±2.0dB；是否好听需人工听 |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
