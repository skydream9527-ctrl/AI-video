# final 导出验收：PASS

- 成片：`E:\video\_sync\AI-video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_04_这池子蓝得不像话\06_剪映工程\render\final.mp4`
- 字幕基线：`E:\video\_sync\AI-video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_04_这池子蓝得不像话\06_剪映工程\render\clean.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 30.00s，计划 30.00s（差 +0.00s） |
| cut@9.50s | WARN | UNSURE 前后画面太像，无法自动判定，请人工看 {'baseline_luma': 115.0, 'min_near_cut': 112.8, 'ydif_peak': 8.0, 'elevated_frames': 2} |
| cut@19.00s | OK | OK  {'baseline_luma': 116.4, 'min_near_cut': 101.3, 'ydif_peak': 20.3, 'elevated_frames': 2} |
| tail | OK | OK {'median_luma': 91.9, 'min': 91.9, 'max': 91.9} |
| 企划时长 | OK | 导出片长 30 秒，企划 30 秒，偏差 +0 秒，参考范围 25～45 秒 |
| sub01@1.66s | OK | OK 字色像素=11056 行结构=[(889, 961, 72), (992, 1065, 73)] 期望「你们把天／搬进来了？」 条带图 strip_01_t001.66.jpg |
| sub02@5.44s | OK | OK 字色像素=11039 行结构=[(890, 962, 72), (992, 1065, 73)] 期望「看仔细，／蓝马赛克！」 条带图 strip_02_t005.44.jpg |
| sub03@11.57s | OK | OK 字色像素=10149 行结构=[(940, 1014, 74)] 期望「这得有多少块啊？」 条带图 strip_03_t011.57.jpg |
| sub04@15.09s | OK | OK 字色像素=9854 行结构=[(901, 961, 60), (994, 1065, 71)] 期望「水一晃，／又得重数！」 条带图 strip_04_t015.09.jpg |
| sub05@20.82s | OK | OK 字色像素=8356 行结构=[(942, 1014, 72)] 期望「这回不数了吧？」 条带图 strip_05_t020.82.jpg |
| sub06@24.06s | OK | OK 字色像素=7474 行结构=[(940, 1014, 74)] 期望「这回数木板。」 条带图 strip_06_t024.06.jpg |
| tail_sub07@29.25s | OK | OK 字色像素=11254 行结构=[(990, 1065, 75)] 期望「蓝色马赛克大浴池」 条带图 strip_07_t029.25.jpg |
| peak | OK | 峰值 -2.9dB（上限 -1.5dB） |
| bgm | OK | 尾卡区间平均音量 -44.3dB，源音乐目标 -44.0±2.0dB；是否好听需人工听 |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
