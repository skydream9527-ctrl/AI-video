# final 导出验收：PASS

- 成片：`E:\video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_08_蓝色天花板下面\06_剪映工程\render\final.mp4`
- 字幕基线：`E:\video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_08_蓝色天花板下面\06_剪映工程\render\clean.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 30.00s，计划 30.00s（差 +0.00s） |
| cut@7.12s | OK | OK  {'baseline_luma': 124.6, 'min_near_cut': 104.4, 'ydif_peak': 22.5, 'elevated_frames': 2} |
| cut@14.25s | OK | OK  {'baseline_luma': 124.0, 'min_near_cut': 107.6, 'ydif_peak': 22.6, 'elevated_frames': 2} |
| cut@21.38s | OK | OK  {'baseline_luma': 126.7, 'min_near_cut': 114.4, 'ydif_peak': 19.9, 'elevated_frames': 2} |
| tail | OK | OK {'median_luma': 91.6, 'min': 91.6, 'max': 91.6} |
| 企划时长 | OK | 导出片长 30 秒，企划 30 秒，偏差 +0 秒，参考范围 25～45 秒 |
| sub01@2.42s | OK | OK 字色像素=8693 行结构=[(941, 1013, 72)] 期望「这柜子通哪儿？」 条带图 strip_01_t002.42.jpg |
| sub02@5.16s | OK | OK 字色像素=10874 行结构=[(940, 1014, 74)] 期望「能传送到浴池吗？」 条带图 strip_02_t005.16.jpg |
| sub03@11.23s | OK | OK 字色像素=9039 行结构=[(940, 1014, 74)] 期望「只通你的衣服。」 条带图 strip_03_t011.23.jpg |
| sub04@13.24s | OK | OK 字色像素=8489 行结构=[(940, 1014, 74)] 期望「洗漱台在这边。」 条带图 strip_04_t013.24.jpg |
| sub05@15.91s | OK | OK 字色像素=10650 行结构=[(940, 1014, 74)] 期望「那券放过期了呢？」 条带图 strip_05_t015.91.jpg |
| sub06@19.15s | OK | OK 字色像素=14306 行结构=[(888, 962, 74), (993, 1066, 73)] 期望「过期不怕，／先看券上规则。」 条带图 strip_06_t019.15.jpg |
| sub07@23.13s | OK | OK 字色像素=8443 行结构=[(942, 1013, 71)] 期望「还真到浴池了。」 条带图 strip_07_t023.13.jpg |
| sub08@25.38s | OK | OK 字色像素=8732 行结构=[(941, 1014, 73)] 期望「原来得自己走！」 条带图 strip_08_t025.38.jpg |
| tail_sub09@29.25s | OK | OK 字色像素=10136 行结构=[(991, 1065, 74)] 期望「更衣柜与洗漱区」 条带图 strip_09_t029.25.jpg |
| peak | OK | 峰值 -2.9dB（上限 -1.5dB） |
| bgm | OK | 尾卡区间平均音量 -44.5dB，源音乐目标 -44.0±2.0dB；是否好听需人工听 |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
