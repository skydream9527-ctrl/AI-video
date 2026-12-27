# final 导出验收：PASS

- 成片：`E:\video\_sync\AI-video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_01_七十分钟，够不够把一天泡掉\06_剪映工程\render\final.mp4`
- 字幕基线：`E:\video\_sync\AI-video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_01_七十分钟，够不够把一天泡掉\06_剪映工程\render\clean.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 31.88s，计划 31.88s（差 +0.00s） |
| cut@10.12s | OK | OK  {'baseline_luma': 108.9, 'min_near_cut': 91.0, 'ydif_peak': 23.2, 'elevated_frames': 2} |
| cut@20.25s | OK | OK  {'baseline_luma': 103.9, 'min_near_cut': 101.0, 'ydif_peak': 20.9, 'elevated_frames': 2} |
| tail | OK | OK {'median_luma': 92.2, 'min': 92.2, 'max': 92.2} |
| 企划时长 | WARN | 导出片长 31.875 秒，企划 32 秒，偏差 -0.125 秒，参考范围 25～45 秒。请复核镜头数量、节奏档位及尾卡时长 |
| sub01@4.44s | OK | OK 字色像素=10117 行结构=[(940, 1014, 74)] 期望「七十分钟是罚站吗」 条带图 strip_01_t004.44.jpg |
| sub02@7.68s | OK | OK 字色像素=8812 行结构=[(940, 1014, 74)] 期望「是躺着不许走」 条带图 strip_02_t007.68.jpg |
| sub03@13.71s | OK | OK 字色像素=7213 行结构=[(944, 1013, 69)] 期望「原来不用等」 条带图 strip_03_t013.71.jpg |
| sub04@18.32s | OK | OK 字色像素=7446 行结构=[(940, 1014, 74)] 期望「七十分钟够用」 条带图 strip_04_t018.32.jpg |
| sub05@23.34s | OK | OK 字色像素=11243 行结构=[(940, 1014, 74)] 期望「两百多，泡得舒服」 条带图 strip_05_t023.34.jpg |
| sub06@26.58s | OK | OK 字色像素=7010 行结构=[(940, 1013, 73)] 期望「下班就能去」 条带图 strip_06_t026.58.jpg |
| tail_sub07@31.12s | OK | OK 字色像素=12581 行结构=[(939, 1012, 73), (1043, 1116, 73)] 期望「七十分钟云／舒意境SPA」 条带图 strip_07_t031.12.jpg |
| peak | OK | 峰值 -2.9dB（上限 -1.5dB） |
| bgm | OK | 尾卡区间平均音量 -44.4dB，源音乐目标 -44.0±2.0dB；是否好听需人工听 |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
