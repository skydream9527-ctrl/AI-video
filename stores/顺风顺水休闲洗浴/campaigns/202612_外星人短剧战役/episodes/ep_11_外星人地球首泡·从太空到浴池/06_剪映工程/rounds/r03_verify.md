# r03 导出验收：PASS

- 成片：`E:\video\_sync\AI-video\stores\顺风顺水休闲洗浴\campaigns\202612_外星人短剧战役\episodes\ep_11_外星人地球首泡·从太空到浴池\07_交付\剪映轮次\ep_11_外星人地球首泡·从太空到浴池_r03_1220_134747.mp4`
- 字幕基线：`E:\video\_sync\AI-video\stores\顺风顺水休闲洗浴\campaigns\202612_外星人短剧战役\episodes\ep_11_外星人地球首泡·从太空到浴池\07_交付\剪映轮次\ep_11_外星人地球首泡·从太空到浴池_r01_1220_133753.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 33.58s，计划 33.50s（差 +0.08s） |
| cut@5.25s | OK | OK  {'baseline_luma': 114.8, 'min_near_cut': 85.7, 'ydif_peak': 14.6, 'elevated_frames': 4} |
| cut@10.50s | OK | OK  {'baseline_luma': 98.0, 'min_near_cut': 73.7, 'ydif_peak': 12.6, 'elevated_frames': 5} |
| cut@15.75s | WARN | UNSURE 前后画面太像，无法自动判定，请人工看 {'baseline_luma': 112.4, 'min_near_cut': 106.8, 'ydif_peak': 9.1, 'elevated_frames': 9} |
| cut@21.00s | OK | OK  {'baseline_luma': 119.0, 'min_near_cut': 112.1, 'ydif_peak': 11.6, 'elevated_frames': 5} |
| cut@26.25s | OK | OK  {'baseline_luma': 117.8, 'min_near_cut': 102.2, 'ydif_peak': 11.9, 'elevated_frames': 4} |
| tail | OK | OK {'median_luma': 95.0, 'min': 95.0, 'max': 95.0} |
| sub01@3.86s | OK | OK 字色像素=16723 行结构=[(873, 948, 75), (973, 1047, 74)] 期望「目标地球，／先去泡澡」 条带图 strip_01_t003.86.jpg |
| sub02@9.00s | OK | OK 字色像素=15704 行结构=[(875, 948, 73), (974, 1048, 74)] 期望「穿过云层，／马上就到」 条带图 strip_02_t009.00.jpg |
| sub03@14.03s | OK | OK 字色像素=16252 行结构=[(875, 948, 73), (974, 1048, 74)] 期望「顺风顺水，／总算到了」 条带图 strip_03_t014.03.jpg |
| sub04@19.97s | OK | OK 字色像素=15028 行结构=[(876, 947, 71), (973, 1047, 74)] 期望「飞这么远，／就为这一泡」 条带图 strip_04_t019.97.jpg |
| sub05@24.63s | OK | OK 字色像素=19041 行结构=[(873, 948, 75), (973, 1048, 75)] 期望「这池热水，／值得跨星球」 条带图 strip_05_t024.63.jpg |
| sub06@29.13s | OK | OK 字色像素=19405 行结构=[(873, 948, 75), (973, 1048, 75)] 期望「地球第一站，／泡得不想走」 条带图 strip_06_t029.13.jpg |
| tail_sub07@32.50s | OK | OK 字色像素=17754 行结构=[(704, 742, 38), (767, 842, 75)] 期望「顺风顺水 · ／地球泡澡第一站」 条带图 strip_07_t032.50.jpg |
| peak | WARN | 峰值 -0.1dB（上限 -1.5dB）；可本地校准：ffmpeg -i 成片 -c:v copy -af volume=-2dB 新文件（画面不重编码） |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
