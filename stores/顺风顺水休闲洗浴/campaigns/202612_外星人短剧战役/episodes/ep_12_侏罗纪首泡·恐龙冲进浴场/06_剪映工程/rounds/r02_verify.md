# r02 导出验收：PASS

- 成片：`E:\video\_sync\AI-video\stores\顺风顺水休闲洗浴\campaigns\202612_外星人短剧战役\episodes\ep_12_侏罗纪首泡·恐龙冲进浴场\07_交付\剪映轮次\ep_12_侏罗纪首泡·恐龙冲进浴场_r02_1220_171921.mp4`
- 字幕基线：`E:\video\_sync\AI-video\stores\顺风顺水休闲洗浴\campaigns\202612_外星人短剧战役\episodes\ep_12_侏罗纪首泡·恐龙冲进浴场\07_交付\剪映轮次\ep_12_侏罗纪首泡·恐龙冲进浴场_r01_1220_171524.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 41.21s，计划 41.38s（差 -0.17s） |
| cut@7.88s | OK | OK  {'baseline_luma': 108.7, 'min_near_cut': 84.0, 'ydif_peak': 14.9, 'elevated_frames': 13} |
| cut@15.75s | OK | OK  {'baseline_luma': 109.2, 'min_near_cut': 103.7, 'ydif_peak': 14.3, 'elevated_frames': 9} |
| cut@23.62s | OK | OK  {'baseline_luma': 105.0, 'min_near_cut': 103.1, 'ydif_peak': 13.6, 'elevated_frames': 4} |
| cut@31.50s | OK | OK  {'baseline_luma': 99.6, 'min_near_cut': 95.1, 'ydif_peak': 10.2, 'elevated_frames': 5} |
| tail | OK | OK {'median_luma': 91.0, 'min': 91.0, 'max': 91.0} |
| sub01@3.10s | OK | OK 字色像素=18944 行结构=[(885, 960, 75), (986, 1061, 75)] 期望「侏罗纪太冷，／我来泡个澡」 条带图 strip_01_t003.10.jpg |
| sub02@11.00s | OK | OK 字色像素=18919 行结构=[(885, 961, 76), (986, 1060, 74)] 期望「闻到热水味，／就在前面」 条带图 strip_02_t011.00.jpg |
| peak | WARN | 峰值 -0.1dB（上限 -1.5dB）；可本地校准：ffmpeg -i 成片 -c:v copy -af volume=-2dB 新文件（画面不重编码） |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
