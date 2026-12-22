#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Phase 4 隔离测试门店：把 Agent 逐张看图分析结果写入 V3 建档字段。

只改 pipeline/_work/v3test 下的测试副本，不触碰 stores/ 生产门店。
事实来源：生产门店 stores/顺风顺水休闲洗浴/store_profile.json 的
fact_guardrails.confirmed_facts 与 selling_points（用户此前已确认，内容未变化）。
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "stores" / "顺风顺水休闲洗浴"
PROFILE = ROOT / "store_profile.json"
PROD = Path(__file__).resolve().parents[3] / "stores" / "顺风顺水休闲洗浴" / "store_profile.json"

NOTE_PHOTO = "沿用生产门店已确认宣传事实与实拍依据（stores/顺风顺水休闲洗浴），隔离测试目录复用"
NOTE_USER = "沿用生产门店 fact_guardrails.confirmed_facts 已确认商业/体验话术（用户此前确认且内容未变化），隔离测试目录复用"

# 8 条 product_feature 的实拍依据，沿用生产门店已确认映射
EVIDENCE = {
    "sp_01": ["photo_07"],
    "sp_02": ["photo_02", "photo_04"],
    "sp_03": ["photo_04", "photo_07"],
    "sp_04": ["photo_02"],
    "sp_05": ["photo_07"],
    "sp_06": ["photo_09"],
    "sp_07": ["photo_05", "photo_03"],
    "sp_08": ["photo_08"],
}

TAGS = {
    "photo_01": {
        "area": "门头/招牌/玻璃门",
        "has_text": True, "has_screen": False,
        "scene_type": "exterior_storefront",
        "visible_objects": ["玻璃门", "门头招牌", "招聘海报", "门框", "门厅灯光"],
        "visual_anchors": ["玻璃门框竖线", "招牌横向灯带", "暖色门厅透光"],
        "camera_options": ["正面固定机位拍门头", "门外向内推门 establishing shot", "低角度带门框"],
        "usable_as": ["opening_card", "tail_card", "broll_reference"],
        "generation_risk": "含店名招牌与招聘海报中文文字，生成画面会被重绘成乱码招牌；仅作实拍片头静帧、尾卡与实拍混剪",
        "selling_point_ids": [],
        "safe_crop": None,
        "safe_crop_note": "禁止用于生成角色，不做安全裁切；店名只走实拍片头静帧与门头尾卡",
        "visual_notes": "实拍含字门头，片头 0.5–1s 静帧与尾卡使用；生成画面不出店名",
    },
    "photo_02": {
        "area": "大浴池区",
        "has_text": False, "has_screen": False,
        "scene_type": "indoor_pool",
        "visible_objects": ["蓝色马赛克大浴池", "灰色花岗岩池沿", "玻璃淋浴隔间", "淡蓝躺床", "水汽"],
        "visual_anchors": ["蓝色马赛克池面", "灰色石材池沿", "玻璃隔断竖线", "顶部暖光反射"],
        "camera_options": ["池沿平视全景", "贴水面低角度", "由池沿向淋浴隔断横移"],
        "usable_as": ["i2v_first_frame", "i2i_background", "broll_reference"],
        "generation_risk": "马赛克重复纹理与水面高光易出现摩尔纹、水面抖动；角色入画需避免站在水面上",
        "selling_point_ids": ["sp_02", "sp_04"],
        "safe_crop": None,
        "safe_crop_note": "",
        "visual_notes": "环境卖点主图，蓝马赛克是最强视觉识别锚点；横版，作首帧需 cover 竖裁",
    },
    "photo_03": {
        "area": "休息大厅/躺椅区",
        "has_text": True, "has_screen": True,
        "scene_type": "rest_lounge",
        "visible_objects": ["白色躺床", "深绿靠枕", "灰色叠放毛巾", "投影亮屏", "深色木格栅吊顶", "金属扶手", "监控摄像头"],
        "visual_anchors": ["木格栅吊顶斜向线条", "成排白色躺床", "深绿靠枕", "投影亮屏（需避开）"],
        "camera_options": ["沿躺床排布的低机位纵深", "从格栅吊顶斜切到躺床", "避开投影幕的侧向平移"],
        "usable_as": ["i2i_background", "broll_reference"],
        "generation_risk": "投影幕为亮屏且含粉色文字/LOGO，居中裁会被 H3 重绘成伪 UI；须先按 safe_crop 取右侧躺床区",
        "selling_point_ids": ["sp_07"],
        "safe_crop": {"x": 0.64, "y": 0.03, "w": 0.34, "h": 0.94},
        "safe_crop_note": "取画面右侧 64%–98% 竖向带，避开中部 40%–62% 的投影亮屏与粉色文字",
        "visual_notes": "含亮屏，已给无字安全裁切框；右上角小监控摄像头无文字",
    },
    "photo_04": {
        "area": "淋浴隔间/按摩床",
        "has_text": False, "has_screen": False,
        "scene_type": "shower_and_massage",
        "visible_objects": ["淡蓝按摩床", "玻璃淋浴隔间", "浅灰墙地面", "叠放毛巾", "地漏"],
        "visual_anchors": ["淡蓝按摩床水平面", "玻璃隔断", "浅灰石材墙面"],
        "camera_options": ["床侧 45 度俯拍", "沿按摩床纵向推近", "玻璃隔断前景虚化"],
        "usable_as": ["i2v_first_frame", "i2i_background"],
        "generation_risk": "浅色墙面与床品易过曝；玻璃反射可能出现多余人影，须守住单一角色人数锚",
        "selling_point_ids": ["sp_02", "sp_03"],
        "safe_crop": None,
        "safe_crop_note": "",
        "visual_notes": "竖版原图，无字无亮屏，最适合作 i2v_first_frame",
    },
    "photo_05": {
        "area": "前台/大堂",
        "has_text": False, "has_screen": False,
        "scene_type": "reception_lobby",
        "visible_objects": ["暖木格栅吊顶", "山水装饰画", "石材前台", "暖色壁灯", "前台台面"],
        "visual_anchors": ["暖木格栅条", "石材前台横向体块", "山水装饰画", "暖色壁灯"],
        "camera_options": ["正对前台固定机位", "从格栅吊顶下摇到前台", "侧向横移带山水墙"],
        "usable_as": ["i2i_background", "broll_reference"],
        "generation_risk": "山水装饰画细节易被模型重绘成杂乱笔触；原图仅 688x389，不宜作大比例放大首帧",
        "selling_point_ids": ["sp_07"],
        "safe_crop": None,
        "safe_crop_note": "",
        "visual_notes": "低分辨率，仅作风格参考与实拍混剪",
    },
    "photo_06": {
        "area": "楼梯/大堂入口",
        "has_text": True, "has_screen": False,
        "scene_type": "stair_entrance",
        "visible_objects": ["楼梯", "黄色防滑条", "促销立牌", "安全出口标识", "扶手"],
        "visual_anchors": ["楼梯斜向线条", "黄色防滑条", "立牌矩形"],
        "camera_options": ["楼梯下方仰拍", "沿扶手跟拍上楼", "固定机位带入立牌前景"],
        "usable_as": ["broll_reference"],
        "generation_risk": "含促销立牌、安全出口标识与防滑条多处中文文字，禁止进生成画面；仅作实拍混剪参考",
        "selling_point_ids": [],
        "safe_crop": None,
        "safe_crop_note": "生成禁用，不做安全裁切",
        "visual_notes": "三处文字，生成禁用",
    },
    "photo_07": {
        "area": "暖木 SPA 房",
        "has_text": True, "has_screen": False,
        "scene_type": "warm_wood_spa_room",
        "visible_objects": ["单人按摩床", "扇形贝壳壁灯", "深棕山水壁纸", "灰绿靠枕", "深灰毛巾卷", "木质墙板", "顶置投影仪"],
        "visual_anchors": ["发光扇形贝壳壁灯", "米白按摩床", "深棕山水壁纸", "暖木墙板纵线"],
        "camera_options": ["床尾正向平视", "从扇形壁灯下摇到床面", "床侧 45 度带入壁纸"],
        "usable_as": ["i2i_background", "i2v_first_frame"],
        "generation_risk": "右墙橙色标牌含中文文字，居中裁易被裁进首帧（v2 干跑已实证）；扇形灯与山水壁纸高对比易过曝；须按 safe_crop 去掉右侧标牌带",
        "selling_point_ids": ["sp_01", "sp_03", "sp_05"],
        "safe_crop": {"x": 0.0, "y": 0.02, "w": 0.84, "h": 0.94},
        "safe_crop_note": "取左侧 0–84% 竖带，避开右墙 88%–100% 的橙色中文标牌；保留扇形壁灯",
        "visual_notes": "竖版，扇形贝壳灯是核心视觉锚点；右侧小标牌已由 safe_crop 排除",
    },
    "photo_08": {
        "area": "更衣柜/洗漱区",
        "has_text": False, "has_screen": False,
        "scene_type": "locker_and_vanity",
        "visible_objects": ["木质更衣柜", "双盆洗漱台", "镜面", "蓝色天花", "台面收纳"],
        "visual_anchors": ["木质柜门纵线", "双盆台面", "蓝色天花", "镜面高光"],
        "camera_options": ["正对洗漱台固定", "沿更衣柜走廊纵深", "台面低角度带镜面"],
        "usable_as": ["i2i_background", "broll_reference"],
        "generation_risk": "镜面会反射出多余人影，与单一角色人数锚冲突；生成时应避开或减少镜面占比",
        "selling_point_ids": ["sp_08"],
        "safe_crop": None,
        "safe_crop_note": "",
        "visual_notes": "镜面风险高，作背景需裁掉镜面区域",
    },
    "photo_09": {
        "area": "桑拿房",
        "has_text": False, "has_screen": False,
        "scene_type": "sauna_room",
        "visible_objects": ["全木质双层座台", "木墙木板", "顶面筒灯", "自然光斜射", "木门"],
        "visual_anchors": ["木质双层座台", "木板横向纹理", "顶灯暖光", "斜射光束"],
        "camera_options": ["正对座台低机位", "沿座台纵深推近", "带斜射光的侧逆光"],
        "usable_as": ["i2v_first_frame", "i2i_background"],
        "generation_risk": "木板重复纹理易被重绘成错位线条；强斜射光可能让人物面部过曝",
        "selling_point_ids": ["sp_06"],
        "safe_crop": None,
        "safe_crop_note": "",
        "visual_notes": "竖版无字无亮屏，适合作首帧",
    },
}


def main():
    profile = json.loads(PROFILE.read_text(encoding="utf-8"))
    prod = json.loads(PROD.read_text(encoding="utf-8"))

    profile["style_lock"] = prod["style_lock"]
    profile["style_notes_zh"] = prod.get("style_notes_zh", "")
    profile["fact_guardrails"] = prod["fact_guardrails"]
    profile["shared_assets"] = prod["shared_assets"]

    for sp in profile["selling_points"]:
        sp["status"] = "confirmed"
        if sp["type"] == "product_feature":
            sp["source"] = "photo"
            sp["evidence_photos"] = EVIDENCE.get(sp["id"], [])
            sp["source_note"] = NOTE_PHOTO
        else:
            sp["source"] = "user"
            sp["evidence_photos"] = []
            sp["source_note"] = NOTE_USER

    for photo in profile["photos"]:
        tag = TAGS.get(photo["id"])
        if not tag:
            raise SystemExit(f"缺少看图记录: {photo['id']}")
        photo.update(tag)

    PROFILE.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已补齐 {len(TAGS)} 张照片视觉字段、{len(profile['selling_points'])} 条卖点来源/状态")
    print("style_lock:", profile["style_lock"][:80], "...")
    print("shared_assets:", profile["shared_assets"])


if __name__ == "__main__":
    main()
