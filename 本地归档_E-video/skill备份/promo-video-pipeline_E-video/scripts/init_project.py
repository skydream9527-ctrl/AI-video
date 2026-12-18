"""Create a complete project skeleton for one promo video (stdlib only).

Usage:
  python init_project.py --industry 按摩店推广 --name 20261209_云肩_闺蜜下班解压 \
                         --title "云肩 · 闺蜜下班解压" [--base E:/video] [--force]

Creates every folder and placeholder file defined in E:\\video\\README.md section 2,
copies the 9:16 pure-black card into 02_素材/, and seeds shots.json + 剪辑需求_001.md.
Existing files are never overwritten unless --force is given.
"""
import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import setup_stdout  # noqa: E402

ASSETS = Path(__file__).resolve().parent.parent / "assets"

DIRS = [
    "01_需求与脚本", "02_素材", "03_分镜", "04_切片视频",
    "05_ComfyUI工作流", "06_剪映工程", "07_交付", "07_交付/_旧版",
]

FILES = {
    "00_项目说明.md": """# 项目说明：{title}

## 基本信息
- **客户 / 门店**：（待确认；未确认前画面与字幕不出现店名、地址、电话、价格）
- **行业**：{industry}
- **主题**：{title}
- **创建日期**：{date}
- **当前状态**：需求确认 → 脚本 → 分镜 → 生成切片 → 剪辑 → 交付

## 交付要求
- **投放平台**：抖音 / 视频号 / 小红书（竖版优先）
- **画幅**：竖版 9:16，**720P = 720x1280**（源切片建议 544x960 / 0.522MP，9:16）
- **目标时长**：{duration}
- **核心卖点**（不超过 3 个）：
  1.
  2.
  3.
- **必须出现的信息**：（待确认）
- **风格参考**：

## 镜头清单

| 编号 | 镜头内容 | 时长 | 景别 | 首帧图 | 切片视频 | 状态 |
|---|---|---|---|---|---|---|
| shot_01 | | | | 03_分镜/shot_01.png | 04_切片视频/shot_01.mp4 | 待生成 |

## 生成记录
| 项目 | 内容 |
|---|---|
| 镜头数据源 | 05_ComfyUI工作流/shots.json |
| 工作流 | build_workflows.py 生成 |
| 模型 | Z-Image Turbo（关键帧）/ MiniMax H3 + turbo 8 步 LoRA（切片） |
| 关键参数 | 720x1280 关键帧；切片 0.522MP / 124 帧 / 24fps / 8 步 |

## 交付记录
| 版本 | 文件 | 日期 | 备注 |
|---|---|---|---|
| v1 | | | |

## 已知不足 / 待验证
- 源切片分辨率低于 720P，导出为放大，画面偏软。
- 音乐由剪映 Agent 自选，未人工试听，需确认版权与情绪。
- 对白由 MiniMax H3 在生成阶段原生出声（台词写进 audio_prompt）；剪映禁止配音/TTS/朗读。
""",
    "01_需求与脚本/情节设计.md": """# 情节设计 — {title}

> 按 `references/前期创作规范.md` A3–A5 填写；设计定稿并经用户确认后才写 shots.json。

## 1. 一句话情节
（小情节让人看下去，商品特点让人相信，店铺卖点让人行动）

## 2. 人物设定与角色固定串
| 角色 | 设定 | 说话方式 |
|---|---|---|

```
CAST = （外貌/发型/左右位置，不含服装，全片逐字不变）
OUTFIT_<场景> = （每场景一套；浴袍场景写死 NO trousers/pants/shorts/jeans/leggings underneath the bathrobe）
STAFF = （配角固定串，跨镜头不变，全程不出声）
KEEP = （一致性声明写 within this clip，禁写 in all three clips）
```

## 3. 场景表（动线 = 卖点递进）
| 段 | 场景/空间层次 | 光线色调 | 关键道具（画面证据） | 服装串 | 环境音 |
|---|---|---|---|---|---|

## 4. 配角互动节拍（每段一次）
出现 → 招待动作 → 主角可见回应 → 退场；动作与主角台词呼应，配角不出声。

## 5. 时长口径
- 模式：长片 124 帧（seconds≤4.5）/ 3 段情节 260 帧（seconds=变速前取用长度）
- 后期变速：本机默认 1.4x；成片目标时长：
""",
    "01_需求与脚本/需求brief.md": """# 需求 Brief — {title}

## 1. 项目性质
（商业投放 / 流程验证样片）

## 2. 品牌背景
（公开信息，注明来源；不确定的一律留空，不编造）

## 3. 目标人群

## 4. 这条片要传达的
一句话：
情绪关键词：

## 5. 约束
- 竖版 9:16，720P（720x1280），时长 {duration}。
- 画面文字一律在剪映中以字幕添加，不让视频模型生成文字。
- 不出现未经确认的价格、地址、电话、活动信息。

## 6. 验收标准
- [ ] 所有镜头生成成功，关键帧与切片逐张/逐个看图无崩坏
- [ ] 成片拼接顺畅，字幕与画面节拍对齐、逐字正确
- [ ] 有背景音乐，峰值低于 -1.5dB（不削波）
- [ ] 导出 720x1280 H.264 MP4，画幅确为 9:16
- [ ] 片尾 `video_qa.py tail` 逐帧拼图无特效、无回亮、无字幕残留
""",
    "01_需求与脚本/口播脚本.md": """# 口播脚本 / 字幕脚本 — {title}

> 竖版 9:16，总长约 {duration}。**台词由 MiniMax H3 生成阶段原生出声**（写进 shots.json 的 audio_prompt），
> 字幕原文 = 台词原文；空镜用纯上屏字幕。剪映禁止配音/TTS。台词避开镜头首尾各 0.5s，每行 ≤8 汉字。

| 时间 | 镜头 | 字幕（上屏） | 说明 |
|---|---|---|---|
| 0.0 – | shot_01 | | |

## 节拍与剪辑点
- 镜头之间用 0.2s 叠化（交叉溶解，不经过黑场），不用硬切。
- 字幕统一：白色、居中偏下，避开主体；**不加入场/退场动画**。
- 片尾最后约 0.4s 线性压暗到黑，字幕提前结束，不跨进片尾区间。
""",
    "03_分镜/分镜表.md": """# 分镜表 — {title}

> 统一画风（每个镜头的首帧提示词都带上）：
> `[在此写统一风格串：风格、竖版构图、光线、配色、景深]，no text, no watermark`

| 编号 | 时长 | 画面 | 首帧提示词（Z-Image Turbo） | 运动提示词（MiniMax H3） | 字幕 |
|---|---|---|---|---|---|
| shot_01 | | | | | |

## 技术参数
- 首帧：720x1280（Z-Image Turbo，8 步，cfg 1）。
- 切片：0.522MP ≈ 544x960（9:16），24fps，124 帧 ≈ 5.17s，turbo 8 步 LoRA。
- **成片每镜头时长比切片短至少 0.5s**，给叠化和片尾留余量。
- 人物镜头：两个角色外貌/服装描述固定不变，每个 kf_prompt 都重复；多用背影、局部、空镜规避崩坏。
""",
    "05_ComfyUI工作流/shots.json": "[]\n",
    "06_剪映工程/剪辑记录.md": """# 剪映工程记录 — {title}

- **剪映工程名**：
- **草稿位置**：（加密，只能经剪映 Agent 修改）
- **画幅 / 时长**：720x1280 / {duration}
- **脚本状态文件**：`jianying_state.json`

## 时间线结构（最终）

| 时间 | 画面 | 字幕 | 备注 |
|---|---|---|---|

## 通过 jianying-mcp 的操作记录

| 轮 | 调用 | 要求 | 结果（以导出核对为准） |
|---|---|---|---|

## 质检记录
- `video_qa.py info`：分辨率 / 帧率 / 时长 / 音轨 / 峰值
- `video_qa.py cuts`：每处衔接无黑场
- `video_qa.py tail`：**逐帧拼图看图**，片尾无特效、无回亮、无字幕残留
- `video_qa.py sheet` / `frames`：镜头顺序、字幕逐字
- `video_qa.py diff`：与上一版对比，范围外无回归
""",
    "06_剪映工程/剪辑需求_001.md": "",  # filled from the template below
    "02_素材/README.md": "存放客户提供的原图/实拍素材，以及自制素材（如 black_720x1280.png 纯黑图片）。\n",
    "04_切片视频/README.md": "ComfyUI 生成的单镜头切片，命名 shot_XX.mp4，与分镜一一对应。\n",
    "07_交付/README.md": "通过质检的版本才用正式名 final_竖版720P.mp4；被替换的版本放 _旧版/ 并在文件名注明原因。\n",
}


def main() -> None:
    setup_stdout()
    p = argparse.ArgumentParser(description="Create a promo-video project skeleton")
    p.add_argument("--base", default="E:/video", help="视频工作区根目录")
    p.add_argument("--industry", default="", help="项目/ 下的行业目录名，如 按摩店推广")
    p.add_argument("--name", default="", help="项目文件夹名，如 20261209_云肩_闺蜜下班解压")
    p.add_argument("--out", default="", help="直接指定项目根目录（给了就不再用 --base/--industry/--name）")
    p.add_argument("--title", default="", help="项目名称（中文）")
    p.add_argument("--date", default="", help="创建日期 YYYY-MM-DD")
    p.add_argument("--duration", default="90 秒", help="目标时长")
    p.add_argument("--force", action="store_true", help="覆盖已存在的占位文件")
    a = p.parse_args()

    if not a.out and (not a.industry or not a.name):
        raise SystemExit("请同时给 --industry 和 --name，或直接给 --out")
    root = Path(a.out) if a.out else Path(a.base) / "项目" / a.industry / a.name
    if root.exists() and not a.force:
        print(f"项目已存在：{root}（加 --force 可覆盖占位文件，已有成品不会被删）")
    root.mkdir(parents=True, exist_ok=True)
    for d in DIRS:
        (root / d).mkdir(parents=True, exist_ok=True)

    ctx = {"title": a.title or a.name, "industry": a.industry,
           "date": a.date, "duration": a.duration}
    for rel, text in FILES.items():
        dest = root / rel
        if rel == "06_剪映工程/剪辑需求_001.md":
            src = ASSETS / "剪辑需求模板.md"
            if not dest.exists() or a.force:
                shutil.copyfile(src, dest)
            continue
        if not dest.exists() or a.force:
            dest.write_text(text.format(**ctx), encoding="utf-8")

    black = ASSETS / "black_720x1280.png"
    if black.is_file():
        dest = root / "02_素材" / black.name
        if not dest.exists() or a.force:
            shutil.copyfile(black, dest)

    print(f"项目已就绪：{root}")
    for d in DIRS:
        print(f"  {d}/")
    print("下一步：填 01_需求与脚本/、03_分镜/分镜表.md、05_ComfyUI工作流/shots.json")


if __name__ == "__main__":
    main()
