# r02f 导出验收：FAIL

- 成片：`D:\video\stores\顺风顺水休闲洗浴\campaigns\202612_动物来客5条\episodes\ep_01_动物园小猫·隔着栏杆闻到热水\07_交付\剪映轮次\ep_01_动物园小猫·隔着栏杆闻到热水_r02f_1221_143539.mp4`
- 字幕基线：`D:\video\stores\顺风顺水休闲洗浴\campaigns\202612_动物来客5条\episodes\ep_01_动物园小猫·隔着栏杆闻到热水\07_交付\剪映轮次\ep_01_动物园小猫·隔着栏杆闻到热水_r01_1221_104132.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 41.21s，计划 41.38s（差 -0.17s） |
| cut@7.88s | OK | OK  {'baseline_luma': 123.0, 'min_near_cut': 120.1, 'ydif_peak': 23.7, 'elevated_frames': 2} |
| cut@15.75s | OK | OK  {'baseline_luma': 127.7, 'min_near_cut': 107.4, 'ydif_peak': 26.0, 'elevated_frames': 2} |
| cut@23.62s | OK | OK  {'baseline_luma': 109.1, 'min_near_cut': 99.2, 'ydif_peak': 21.2, 'elevated_frames': 2} |
| cut@31.50s | OK | OK  {'baseline_luma': 114.9, 'min_near_cut': 94.6, 'ydif_peak': 24.8, 'elevated_frames': 2} |
| tail | OK | OK {'median_luma': 91.0, 'min': 91.0, 'max': 91.0} |
| sub01@2.76s | FAIL | TOO-SMALL（在位但字号过小，需放大到 20） 字色像素=2529 行结构=[(704, 728, 24)] 期望「这热水味，／比罐头香」 条带图 strip_01_t002.76.jpg |
| sub02@5.76s | FAIL | MISSING（未渲染或位置不在下方字幕带） 字色像素=1441 行结构=[(704, 726, 22)] 期望「溜出去看看，／就一趟」 条带图 strip_02_t005.76.jpg |
| peak | WARN | 峰值 -0.0dB（上限 -1.5dB）；可本地校准：ffmpeg -i 成片 -c:v copy -af volume=-2dB 新文件（画面不重编码） |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
