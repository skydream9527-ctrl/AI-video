# final 导出验收：PASS

- 成片：`D:\video\pipeline\_work\accept_20261223_103358\isolated\stores\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_05_灯光落在床上的那一秒\06_剪映工程\render\final.mp4`
- 字幕基线：`D:\video\pipeline\_work\accept_20261223_103358\isolated\stores\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_05_灯光落在床上的那一秒\06_剪映工程\render\clean.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 32.38s，计划 32.38s（差 +0.00s） |
| cut@10.12s | OK | OK  {'baseline_luma': 121.7, 'min_near_cut': 105.4, 'ydif_peak': 10.8, 'elevated_frames': 4} |
| cut@20.25s | OK | OK  {'baseline_luma': 105.3, 'min_near_cut': 102.1, 'ydif_peak': 12.5, 'elevated_frames': 4} |
| tail | OK | OK {'median_luma': 92.0, 'min': 92.0, 'max': 92.0} |
| 企划时长 | WARN | 导出片长 32.375 秒，企划 27 秒，偏差 +5.375 秒，参考范围 25～45 秒。请复核镜头数量、节奏档位及尾卡时长 |
| sub01@2.33s | OK | OK 字色像素=5183 行结构=[(942, 1012, 70)] 期望「先躺一会儿」 条带图 strip_01_t002.33.jpg |
| sub02@5.07s | OK | OK 字色像素=5128 行结构=[(944, 1011, 67)] 期望「这灯真暖」 条带图 strip_02_t005.07.jpg |
| sub03@15.36s | OK | OK 字色像素=7433 行结构=[(943, 1012, 69)] 期望「这里不用说话」 条带图 strip_03_t015.36.jpg |
| sub04@25.84s | OK | OK 字色像素=4649 行结构=[(942, 1011, 69)] 期望「再待一会儿」 条带图 strip_04_t025.84.jpg |
| tail_sub05@31.38s | OK | OK 字色像素=10542 行结构=[(704, 756, 52), (787, 856, 69)] 期望「暖木SPA／房与扇形灯」 条带图 strip_05_t031.38.jpg |
| peak | OK | 峰值 -3.0dB（上限 -1.5dB） |
| bgm | WARN | 尾卡区间平均音量 -50.9dB，源音乐目标 -50.8±2.0dB；是否好听需人工听。配乐在位但偏轻，手机外放可能听不见 |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
