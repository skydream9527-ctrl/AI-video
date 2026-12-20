# r02 导出验收：PASS

- 成片：`E:\video\_sync\AI-video\stores\顺风顺水休闲洗浴\campaigns\202612_外星人短剧战役\episodes\ep_11_外星人地球首泡·从太空到浴池\07_交付\剪映轮次\ep_11_外星人地球首泡·从太空到浴池_r02_1220_134439.mp4`
- 字幕基线：`E:\video\_sync\AI-video\stores\顺风顺水休闲洗浴\campaigns\202612_外星人短剧战役\episodes\ep_11_外星人地球首泡·从太空到浴池\07_交付\剪映轮次\ep_11_外星人地球首泡·从太空到浴池_r01_1220_133753.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 33.58s，计划 33.50s（差 +0.08s） |
| cut@5.25s | OK | OK  {'baseline_luma': 114.8, 'min_near_cut': 83.0, 'ydif_peak': 14.8, 'elevated_frames': 4} |
| cut@10.50s | OK | OK  {'baseline_luma': 98.0, 'min_near_cut': 71.3, 'ydif_peak': 12.9, 'elevated_frames': 4} |
| cut@15.75s | WARN | UNSURE 前后画面太像，无法自动判定，请人工看 {'baseline_luma': 109.9, 'min_near_cut': 106.8, 'ydif_peak': 9.2, 'elevated_frames': 7} |
| cut@21.00s | OK | OK  {'baseline_luma': 119.0, 'min_near_cut': 112.1, 'ydif_peak': 11.5, 'elevated_frames': 5} |
| cut@26.25s | OK | OK  {'baseline_luma': 113.5, 'min_near_cut': 102.2, 'ydif_peak': 12.4, 'elevated_frames': 4} |
| tail | OK | OK {'median_luma': 91.0, 'min': 91.0, 'max': 91.0} |
| sub01@19.97s | OK | OK 字色像素=15031 行结构=[(876, 947, 71), (973, 1047, 74)] 期望「飞这么远，／就为这一泡」 条带图 strip_01_t019.97.jpg |
| sub02@29.13s | OK | OK 字色像素=19396 行结构=[(873, 948, 75), (973, 1048, 75)] 期望「地球第一站，／泡得不想走」 条带图 strip_02_t029.13.jpg |
| peak | WARN | 峰值 -0.1dB（上限 -1.5dB）；可本地校准：ffmpeg -i 成片 -c:v copy -af volume=-2dB 新文件（画面不重编码） |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
