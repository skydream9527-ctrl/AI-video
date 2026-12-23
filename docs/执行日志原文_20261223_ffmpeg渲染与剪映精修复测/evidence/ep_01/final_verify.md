# final 导出验收：PASS

- 成片：`D:\video\pipeline\_work\accept_20261223_103358\isolated\stores\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_01_七十分钟，够不够把一天泡掉\06_剪映工程\render\final.mp4`
- 字幕基线：`D:\video\pipeline\_work\accept_20261223_103358\isolated\stores\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_01_七十分钟，够不够把一天泡掉\06_剪映工程\render\clean.mp4`

| 检查项 | 结论 | 说明 |
|---|---|---|
| spec | OK | 720x1280 24.0fps 音轨=有 |
| duration | OK | 实测 19.38s，计划 19.37s（差 +0.00s） |
| cut@5.96s | OK | OK  {'baseline_luma': 108.8, 'min_near_cut': 90.5, 'ydif_peak': 22.9, 'elevated_frames': 2} |
| cut@11.92s | OK | OK  {'baseline_luma': 104.0, 'min_near_cut': 103.1, 'ydif_peak': 21.7, 'elevated_frames': 2} |
| tail | OK | OK {'median_luma': 92.2, 'min': 92.2, 'max': 92.2} |
| 企划时长 | WARN | 导出片长 19.375 秒，企划 32 秒，偏差 -12.625 秒，参考范围 25～45 秒，超出范围。请复核镜头数量、节奏档位及尾卡时长 |
| sub01@2.35s | OK | OK 字色像素=9866 行结构=[(940, 1014, 74)] 期望「七十分钟是罚站吗」 条带图 strip_01_t002.35.jpg |
| sub02@4.30s | OK | OK 字色像素=8558 行结构=[(940, 1014, 74)] 期望「是躺着不许走」 条带图 strip_02_t004.30.jpg |
| sub03@8.00s | OK | OK 字色像素=7438 行结构=[(944, 1013, 69)] 期望「原来不用等」 条带图 strip_03_t008.00.jpg |
| sub04@10.88s | OK | OK 字色像素=7612 行结构=[(940, 1014, 74)] 期望「七十分钟够用」 条带图 strip_04_t010.88.jpg |
| sub05@13.62s | OK | OK 字色像素=10696 行结构=[(943, 1014, 71)] 期望「两百多，泡得舒服」 条带图 strip_05_t013.62.jpg |
| sub06@15.86s | OK | OK 字色像素=7042 行结构=[(940, 1013, 73)] 期望「下班就能去」 条带图 strip_06_t015.86.jpg |
| tail_sub07@18.62s | OK | OK 字色像素=11585 行结构=[(704, 756, 52), (788, 860, 72)] 期望「七十分钟云／舒意境SPA」 条带图 strip_07_t018.62.jpg |
| peak | OK | 峰值 -2.8dB（上限 -1.5dB） |
| bgm | WARN | 尾卡区间平均音量 -59.6dB，源音乐目标 -58.1±2.0dB；是否好听需人工听。配乐在位但偏轻，手机外放可能听不见 |

FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。
