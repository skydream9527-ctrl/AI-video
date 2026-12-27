"""第二批 4 条成片正式本地交付（不发布、不改审批）。"""
import glob
import os
import subprocess
import sys
sys.stdout.reconfigure(encoding="utf-8")
REPO = r"E:\video"
CAM = r"E:\video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes"
R = "pipeline/_work/review_20261226/"
E = {
"ep_07": {
 "visual": ("实看 " + R + "ep_07_fast_review.jpg 四镜 1fps 变速片全帧、03_分镜/qa 四张 QA 拼图、"
   + R + "batch2_cuts.jpg 中 8.00s 剪辑点 10fps 密集帧与 " + R + "batch2_tails.jpg 尾卡："
   "前台山水画前阿星近景→老周前台中景→休息厅空床→双人躺床四段景别/人数变化明确，8.00s 由近景切中景无黑帧（1 项 UNSURE WARN 已人工看帧确认有效）；"
   "灰袍与阿星短银触角跨镜一致、无多余人物；shot_02 原片 706-756px 的 H3 自发字幕经分时 subtitle_mask 修补后成片无双行叠影，仅柜面/床面留轻微插值带；"
   "7 条字幕与尾卡单行白字清晰可读；ep_07 shot_04 老周头顶细线属已记录 WARN，成片复核不显著"),
 "content": ("剧情为「山在哪儿→那是前台的山水画→先带你去歇歇脚→今天就到山脚吧」，前台山水画与休息厅分开拍摄、叙事闭环；"
   "4 镜原速/变速 ASR 8 组全 pass，17 镜 review-shot pass 回执齐备；final_verify PASS，34.00s 命中企划 34s，"
   "3 处剪辑点（8.00s 人工确认、16.00/24.00s 自动 OK）、7 条字幕 OK、峰值 -2.9dB、尾卡 BGM -44.2dB；"
   "音乐是否好听与对白主观清晰度未实际试听，如实标注"),
 "promotion": ("尾卡「休息大厅山水墙」对应 store_profile sp_07（confirmed，photo_05/photo_03 实拍依据）；"
   "台词「那是前台的山水画」明确前台山水画与休息厅分开，符合本批风险项；全片无地址、电话、营业时间、未核实价格优惠，"
   "无 forbidden_claims 禁词，宣传事实与已确认门店档案一致"),
},
"ep_08": {
 "visual": ("实看 " + R + "ep_08_fast_review.jpg 四镜 1fps 变速片全帧、QA 拼图、final_verify 字幕条带图与 "
   + R + "batch2_tails.jpg 尾卡：蓝色斜顶天花板→更衣柜/床尾→台面镜面反射→蓝马赛克池沿四段连贯，"
   "阿星短银触角与镜像关系跨帧稳定、无第三人与顶部多余肢体；shot_04 原片 688-733px 的 H3 自发字幕经分时掩膜后成片无叠影；"
   "3 处剪辑点自动判定 OK，9 条字幕与尾卡「更衣柜与洗漱区」单行白字清晰，无黑帧"),
 "content": ("剧情为「柜子通哪儿→只通你的衣服→券放过期了→还真到浴池了」，镜面反射母题贯穿，"
   "4 镜原速/变速 ASR 8 组全 pass、逐镜 review-shot pass；final_verify PASS，30.00s 命中企划 30s，"
   "0 WARN、9 条字幕 OK、峰值 -2.9dB、尾卡 BGM -44.5dB；音乐是否好听与对白主观清晰度未实际试听"),
 "promotion": ("尾卡「更衣柜与洗漱区」对应 sp_08（confirmed，photo_08）；「过期不怕，先看券上规则」使用 sp_11 已确认话术且明确要求看券上规则，"
   "未承诺无条件延期或退款；全片无地址、电话、营业时间、未核实价格优惠与 forbidden_claims 禁词"),
},
"ep_09": {
 "visual": ("实看 " + R + "ep_09_fast_review.jpg 五镜 1fps 变速片全帧、QA 拼图、" + R + "ep09_s03_band.jpg 字幕带时间序列与 "
   + R + "batch2_tails.jpg 尾卡：扇形灯床边→对称床侧→池边俯身→老周池边→双人床尾五段景别清楚，"
   "补候选修正后的 shot_05 为 2 人分立床尾、扇形灯居中；shot_02/03/05 三处 H3 自发字幕经 8fps 精扫分时掩膜后成片无双行叠影；"
   "4 处剪辑点自动 OK，11 条字幕与尾卡「两百多，泡得舒服」清晰可读"),
 "content": ("剧情为猜价钩子「得四位数吧→少猜一位→八开头的？→五开头的？→这款团购，两百多」，"
   "5 镜原速/变速 ASR 10 组全 pass、逐镜 review-shot pass；final_verify PASS，30.042s 与企划 30s 偏差 +0.042s，"
   "11 条字幕 OK（含 sub01 双行）、峰值 -2.8dB、尾卡 BGM -44.3dB；音乐是否好听与对白主观清晰度未实际试听"),
 "promotion": ("尾卡「两百多，泡得舒服」对应 sp_09（confirmed，用户已确认话术）；猜价只说首位、未编造具体数字，"
   "「这款团购，两百多／具体价看团购页」同时对应 sp_13 团购且把具体价格指向团购页，"
   "「随时退的条件也看清」对应 sp_10 且强调看条件；无未核实价格优惠、地址、电话、营业时间与 forbidden_claims 禁词"),
},
"ep_10": {
 "visual": ("实看 " + R + "ep_10_fast_review.jpg 四镜 1fps 变速片全帧、QA 拼图、"
   + R + "batch2_cuts.jpg 中 7.04s/21.13s 两处 10fps 密集帧与 " + R + "batch2_tails.jpg 尾卡："
   "前台山水画阿星全身→老周前台侧身→扇形灯双人→山水墙前单人四段清楚，两处 UNSURE WARN 经人工看帧确认"
   "（阿星→老周、双人→单人）均为有效切换、无黑帧；shot_01/03/04 三处 H3 自发字幕经 8fps 精扫修正时段后分时掩膜，"
   "成片逐帧复核无字幕残留；9 条字幕与尾卡「随时退」单行白字清晰"),
 "content": ("剧情为「买之前我先问一句→人站好，说的是退券→先看团购页怎么写→过期不怕，也得看条件→规则看明白了」，"
   "退券条件表述收束于看团购页规则；4 镜原速/变速 ASR 8 组全 pass、逐镜 review-shot pass；"
   "final_verify PASS，29.958s 与企划 30s 偏差 -0.042s，9 条字幕 OK、峰值 -2.7dB、尾卡 BGM -44.4dB；"
   "音乐是否好听与对白主观清晰度未实际试听"),
 "promotion": ("尾卡「随时退」对应 sp_10（confirmed，用户已确认话术）；「先看团购页怎么写」「过期不怕，也得看条件」"
   "分别对应 sp_13/sp_11 且都附加看条件/看页面的限定，未承诺无条件退券或过期可用；"
   "全片无地址、电话、营业时间、未核实价格优惠与 forbidden_claims 禁词"),
},
}
for ep, x in E.items():
    root = glob.glob(os.path.join(CAM, ep + "_*"))[0]
    video = os.path.join(root, "06_剪映工程", "render", "final.mp4")
    p = subprocess.run([sys.executable, "pipeline/aiv.py", "deliver", root, "--video", video,
                        "--visual", x["visual"], "--content", x["content"],
                        "--promotion", x["promotion"], "--json"],
                       cwd=REPO, capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    print(ep, "rc=", p.returncode, (p.stdout or p.stderr).strip()[:500], flush=True)
