"""Store-promo inspiration library: validate, search, and render the browse page."""

from __future__ import annotations

import argparse
import html
import json
import re
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from campaign_common import NARRATIVE_TEMPLATES, PACING_PRESETS

ROOT = Path(__file__).resolve().parents[1]
LIBRARY_DIR = ROOT / "library"
SCHEMA = "ai-video-inspiration/v2"
SENTENCE_END = re.compile(r"[。！？]")
ACTIONS = ("list", "show", "search", "render", "check", "preview", "import", "adapt", "audit")
EDIT_STYLES = {"ambient", "comedy", "vlog", "drama", "product", "promo"}
SELLING_KINDS = {"product_feature", "decision_reason"}
FORBIDDEN_CLAIMS = (
    "24小时营业",
    "免费停车",
    "全场五折",
    "包治百病",
    "祖传秘方",
    "医保可用",
    "五星级",
    "米其林",
    "充值返现",
    "连锁加盟",
)
ITEM_FIELDS = (
    "schema",
    "id",
    "title",
    "industry",
    "template",
    "core_idea",
    "hook",
    "plot_summary",
    "selling_point_kind",
    "selling_point",
    "selling_point_hint",
    "scene_desc",
    "dialogue_desc",
    "lines_desc",
    "audience",
    "structure",
    "relationship",
    "emotion",
    "ending",
    "difficulty",
    "duration",
    "estimated_shots",
    "pacing_preset",
    "edit_style",
    "tags",
    "cast",
    "shots",
    "scene_needs",
    "adapt_notes",
    "dialogue_preview",
)
CATALOG_FIELDS = (
    "id",
    "title",
    "industry",
    "template",
    "duration",
    "audience",
    "tags",
    "selling_point_kind",
    "core_idea",
    "selling_point",
)
ID_RE = re.compile(r"insp_(?:0[1-9]|[1-9][0-9]+)")
BATCH_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}")


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"{path.name} 第 {exc.lineno} 行第 {exc.colno} 列 JSON 无效"
        ) from exc


def serialize(data) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def validate_item(item: dict, filename: str) -> None:
    if not isinstance(item, dict):
        raise ValueError(f"{filename} 应为单条 JSON 对象")
    missing = [key for key in ITEM_FIELDS if key not in item]
    if missing:
        raise ValueError(f"{filename} 缺少 {', '.join(missing)}")
    fields = {"duration", "estimated_shots", "tags", "scene_needs", "cast", "shots"}
    for key in set(ITEM_FIELDS) - fields:
        if not _text(item[key]):
            raise ValueError(f"{filename} {key} 应是非空文本")
    if "origin" in item:
        origin = item["origin"]
        if not isinstance(origin, dict) or not all(
            isinstance(origin.get(k), str) and BATCH_RE.fullmatch(origin[k])
            for k in ("source", "batch_id")
        ):
            raise ValueError(f"{filename} 来源或批号无效")
    if item["schema"] != SCHEMA:
        raise ValueError(f"{filename} schema 无效")
    idea = item["core_idea"].strip()
    sentences = [part for part in SENTENCE_END.split(idea) if part.strip()]
    if (
        not 1 <= len(sentences) <= 2
        or not SENTENCE_END.search(idea)
        or idea[-1] not in "。！？"
    ):
        raise ValueError(f"{item['id']} 核心思路须为一到两句完整的话")
    if not ID_RE.fullmatch(item["id"]):
        raise ValueError(f"{filename} 创意 ID 不合法")
    if Path(filename).stem != item["id"]:
        raise ValueError(f"{filename} 与 id {item['id']} 不一致")
    if item["industry"] != item["industry"].strip():
        raise ValueError(f"{filename} 行业名称有多余空白")
    if item["template"] not in NARRATIVE_TEMPLATES:
        raise ValueError(f"{item['id']} 模板无效")
    if item["selling_point_kind"] not in SELLING_KINDS:
        raise ValueError(f"{item['id']} 卖点类型无效")
    if item["pacing_preset"] not in PACING_PRESETS:
        raise ValueError(f"{item['id']} 节奏档无效")
    if item["edit_style"] not in EDIT_STYLES:
        raise ValueError(f"{item['id']} 剪辑风格无效")
    duration = item["duration"]
    if type(duration) not in (int, float) or not 25 <= duration <= 45:
        raise ValueError(f"{item['id']} 时长超范围")
    for key in ("tags", "scene_needs"):
        if (
            not isinstance(item[key], list)
            or not item[key]
            or not all(map(_text, item[key]))
        ):
            raise ValueError(f"{filename} {key} 需要非空文本列表")
    cast = item["cast"]
    if not isinstance(cast, list) or not 1 <= len(cast) <= 3:
        raise ValueError(f"{item['id']} 角色数量须为 1～3")
    cast_ids = []
    for person in cast:
        for key in ("id", "name", "role", "personality", "speech", "description"):
            if not isinstance(person, dict) or not _text(person.get(key)):
                raise ValueError(f"{item['id']} 角色缺少 {key}")
        if person["id"] in cast_ids:
            raise ValueError(f"{item['id']} 角色 ID 重复")
        cast_ids.append(person["id"])
    shots = item["shots"]
    if not isinstance(shots, list) or not 3 <= len(shots) <= 5:
        raise ValueError(f"{item['id']} 分镜数量须为 3～5")
    if type(item["estimated_shots"]) is not int or item["estimated_shots"] != len(
        shots
    ):
        raise ValueError(f"{filename} estimated_shots 与实际镜数不符")
    shot_ids = set()
    spoken = False
    for shot in shots:
        for key in (
            "id",
            "purpose",
            "scene",
            "scene_desc",
            "shot_type",
            "camera",
            "action",
            "line_desc",
        ):
            if not isinstance(shot, dict) or not _text(shot.get(key)):
                raise ValueError(f"{item['id']} 分镜缺少 {key}")
        if shot["id"] in shot_ids:
            raise ValueError(f"{item['id']} 分镜 ID 重复")
        shot_ids.add(shot["id"])
        present = shot.get("cast")
        lines = shot.get("say")
        if not isinstance(present, list) or not isinstance(lines, list):
            raise ValueError(f"{item['id']} {shot['id']} 出场或对白格式无效")
        if (
            not all(map(_text, present))
            or len(set(present)) != len(present)
            or set(present) - set(cast_ids)
        ):
            raise ValueError(f"{item['id']} {shot['id']} 出场角色重复或未登记")
        if len(lines) > 2:
            raise ValueError(f"{item['id']} {shot['id']} 每镜至多两句")
        for line in lines:
            if (
                not isinstance(line, list)
                or len(line) not in (2, 3)
                or not all(map(_text, line))
            ):
                raise ValueError(f"{item['id']} {shot['id']} 对白格式无效")
            if line[0] not in present:
                raise ValueError(f"{item['id']} {shot['id']} 说话人不在本镜出场名单")
            spoken = True
    if not spoken:
        raise ValueError(f"{item['id']} 至少要有一句角色对话")
    blob = re.sub(r"\s+", "", json.dumps(item, ensure_ascii=False))
    hit = next((word for word in FORBIDDEN_CLAIMS if word in blob), None)
    if hit:
        raise ValueError(f"{item['id']} 含禁说口径：{hit}")


def load_items(folder: Path | None = None) -> list[dict]:
    folder = Path(folder or LIBRARY_DIR)
    items_dir = folder / "items"
    if not items_dir.is_dir():
        raise ValueError(f"灵感库目录不存在: {items_dir}")
    items = []
    seen = set()
    for path in sorted(items_dir.glob("*.json")):
        item = _read_json(path)
        validate_item(item, path.name)
        if item["id"] in seen:
            raise ValueError(f"重复的创意 ID {item['id']}")
        seen.add(item["id"])
        items.append(item)
    return sorted(items, key=lambda row: (len(row["id"]), row["id"]))


def validate_library(
    items: list[dict] | None = None, folder: Path | None = None
) -> list[dict]:
    if items is None:
        return load_items(folder)
    rows = list(items)
    for item in rows:
        validate_item(
            item, f"{item.get('id')}.json" if isinstance(item, dict) else "item"
        )
    if len({item["id"] for item in rows}) != len(rows):
        raise ValueError("重复的创意 ID")
    return rows


def catalog_rows(items: list[dict]) -> list[dict]:
    return [
        {key: item[key] for key in (*CATALOG_FIELDS, "origin") if key in item}
        for item in items
    ]


def list_items(industry=None, template=None, folder: Path | None = None) -> list[dict]:
    items = validate_library(folder=folder)
    rows = catalog_rows(items)
    if industry:
        rows = [row for row in rows if row["industry"] == industry]
    if template:
        if template not in NARRATIVE_TEMPLATES:
            raise ValueError(f"模板无效: {template}")
        rows = [row for row in rows if row["template"] == template]
    return rows


def show_item(item_id: str, folder: Path | None = None) -> dict:
    items = validate_library(folder=folder)
    for item in items:
        if item["id"] == item_id:
            return item
    raise ValueError(f"找不到灵感 {item_id}")


def search_items(
    query: str, folder: Path | None = None, industry=None, template=None
) -> list[dict]:
    query = (query or "").strip()
    if not query:
        raise ValueError("搜索词不能为空")
    if template and template not in NARRATIVE_TEMPLATES:
        raise ValueError(f"模板无效: {template}")
    return catalog_rows(
        [
            item
            for item in load_items(folder)
            if (not industry or item["industry"] == industry)
            and (not template or item["template"] == template)
            and query.casefold() in json.dumps(item, ensure_ascii=False).casefold()
        ]
    )


def adapt(item):
    """Planning hints only. Store evidence, cast IDs, scoring and approvals remain local."""
    from duration import fit
    from jy_rounds import preset
    from storyboard import DEFAULT_H3_SPEC

    raw = len(item["shots"]) * DEFAULT_H3_SPEC["seconds"]
    speed = PACING_PRESETS[item["pacing_preset"]]["factor"]
    tail = preset(item["edit_style"])["tail"]
    proposal = fit(raw, tail, item["duration"])
    return {
        "inspiration_id": item["id"],
        "title": item["title"],
        "industry": item["industry"],
        "scene_needs": item["scene_needs"],
        "selling_point": item["selling_point"],
        "selling_point_hint": item["selling_point_hint"],
        "core_idea": item["core_idea"],
        "adapt_notes": item["adapt_notes"],
        "multi_cast_shots": [s["id"] for s in item["shots"] if len(s["cast"]) > 1],
        "target_sec": item["duration"],
        "assumptions": {
            "shot_sec": DEFAULT_H3_SPEC["seconds"],
            "tail_sec": tail,
            "opening_sec": 0,
        },
        "preset_sec": round(raw / speed + tail, 3),
        "same_shots": proposal,
        "review_shot_count": abs(proposal["delta_sec"]) > 1,
    }


def audit(items):
    """只读统计，供收稿人判断是否需要改写，不代表已审查事实或画面。"""
    from duration import fit

    shots = [shot for item in items for shot in item["shots"]]
    timing = []
    for item in items:
        plan = adapt(item)
        if not plan["review_shot_count"]:
            continue
        spec = plan["assumptions"]
        count = len(item["shots"])
        choices = []
        for n in range(3, 6):
            fitted = fit(n * spec["shot_sec"], spec["tail_sec"], item["duration"])
            if abs(fitted["delta_sec"]) <= 1:
                choices.append(n)
        timing.append({
            "id": item["id"], "shots": count, "target_sec": item["duration"],
            "delta_sec": plan["same_shots"]["delta_sec"],
            "suggested_shots": min(choices, key=lambda n: abs(n - count), default=None),
        })
    return {
        "count": len(items),
        "sources": dict(Counter(i.get("origin", {}).get("source", "未标注") for i in items)),
        "templates": dict(Counter(i["template"] for i in items)),
        "shots": len(shots),
        "multi_cast_shots": sum(len(s["cast"]) > 1 for s in shots),
        "empty_cast_shots": sum(not s["cast"] for s in shots),
        "no_dialogue_shots": sum(not s["say"] for s in shots),
        "solo_ids": [i["id"] for i in items
                     if len({c for s in i["shots"] for c in s["cast"]}) == 1],
        "no_multi_cast_ids": [i["id"] for i in items if all(len(s["cast"]) <= 1 for s in i["shots"])],
        "timing_review": timing,
    }


def render_html(items: list[dict]) -> str:
    payload = json.dumps(items, ensure_ascii=False, allow_nan=False).replace(
        "<", r"\u003c"
    )
    industries = "".join(
        f'<option value="{html.escape(name)}">{html.escape(name)}</option>'
        for name in dict.fromkeys(row["industry"] for row in items)
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>门店宣传灵感与素材库</title>
<style>
  :root {{
    --bg:#f4f1ea; --card:#fffdf8; --ink:#1f2430; --sub:#5d6570; --line:#e4dccf;
    --accent:#8a4b2f; --chip:#f3e6d8;
  }}
  * {{ box-sizing:border-box; }}
  body {{
    margin:0; background:var(--bg); color:var(--ink);
    font-family:"PingFang SC","Microsoft YaHei",sans-serif; line-height:1.6;
  }}
  .page {{ max-width:1180px; margin:0 auto; padding:28px 20px 48px; }}
  header {{ margin-bottom:18px; }}
  h1 {{ margin:0 0 6px; font-size:28px; }}
  .lede {{ color:var(--sub); margin:0; }}
  .toolbar {{
    display:flex; gap:10px; flex-wrap:wrap; margin:18px 0;
  }}
  input, select {{
    border:1px solid var(--line); background:var(--card); border-radius:8px;
    padding:8px 10px; font:inherit;
  }}
  input {{ min-width:240px; flex:1; }}
  .layout {{ display:grid; grid-template-columns: 320px 1fr; gap:16px; }}
  .list, .detail {{
    background:var(--card); border:1px solid var(--line); border-radius:12px;
  }}
  .list {{ max-height:78vh; overflow:auto; }}
  .card {{
    width:100%; text-align:left; border:0; border-bottom:1px solid var(--line);
    background:transparent; padding:12px 14px; cursor:pointer; font:inherit;
  }}
  .card.active {{ background:#f8efe6; }}
  .card b {{ display:block; }}
  .meta {{ color:var(--sub); font-size:12px; }}
  .detail {{ padding:18px 20px 24px; }}
  .chips {{ display:flex; gap:6px; flex-wrap:wrap; margin:8px 0 14px; }}
  .chip {{ background:var(--chip); border-radius:999px; padding:2px 8px; font-size:12px; }}
  h2 {{ margin:0 0 8px; font-size:22px; }}
  h3 {{ margin:18px 0 8px; font-size:15px; color:var(--accent); }}
  table {{ width:100%; border-collapse:collapse; font-size:13px; }}
  th, td {{ border-bottom:1px solid var(--line); padding:7px 6px; text-align:left; vertical-align:top; }}
  .empty {{ color:var(--sub); padding:24px; }}
  @media (max-width: 860px) {{
    .layout {{ grid-template-columns:1fr; }}
    .list {{ max-height:40vh; }}
  }}
</style>
</head>
<body>
<div class="page">
  <header>
    <h1>门店宣传灵感与素材库</h1>
    <p class="lede">共 {len(items)} 条灵感，覆盖 {len(set(i["industry"] for i in items))} 个行业。改写前请核对本店已确认的卖点和实拍。</p>
  </header>
  <div class="toolbar">
    <input id="q" type="search" placeholder="搜索标题、台词、场景或投稿批号" aria-label="搜索灵感">
    <select id="industry" aria-label="行业"><option value="">全部行业</option>{industries}</select>
    <output id="matches" aria-live="polite"></output>
  </div>
  <div class="layout">
    <div class="list" id="list"></div>
    <article class="detail" id="detail"><p class="empty">从左侧选一条灵感。</p></article>
  </div>
</div>
<script>
const ITEMS = {payload};
const listEl = document.getElementById("list");
const detailEl = document.getElementById("detail");
const qEl = document.getElementById("q");
const industryEl = document.getElementById("industry");
let activeId = ITEMS[0] ? ITEMS[0].id : "";

function esc(value) {{
  return String(value ?? "").replace(/[&<>"']/g, ch => ({{"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;","'":"&#39;"}}[ch]));
}}

function matches(item) {{
  const q = qEl.value.trim();
  const industry = industryEl.value;
  if (industry && item.industry !== industry) return false;
  if (!q) return true;
  return JSON.stringify(item).toLowerCase().includes(q.toLowerCase());
}}

function renderList() {{
  const rows = ITEMS.filter(matches);
  document.getElementById("matches").textContent = rows.length + " 条匹配";
  if (!rows.length) {{
    listEl.innerHTML = '<p class="empty">没有符合条件的灵感。</p>';
    detailEl.innerHTML = '<p class="empty">换个行业或关键词再试。</p>';
    return;
  }}
  if (!rows.some(item => item.id === activeId)) activeId = rows[0].id;
  listEl.innerHTML = rows.map(item => `
    <button class="card ${{item.id === activeId ? "active" : ""}}" data-id="${{esc(item.id)}}">
      <b>${{esc(item.title)}}</b>
      <span class="meta">${{esc(item.id)}} · ${{esc(item.industry)}} · ${{esc(item.duration)}}s</span>
    </button>`).join("");
  renderDetail(ITEMS.find(item => item.id === activeId));
}}

function renderDetail(item) {{
  const source = item.origin ? esc(item.origin.source) + " · " + esc(item.origin.batch_id) : "首批灵感";
  const cast = item.cast.map(person => `<tr><td>${{esc(person.name)}}</td><td>${{esc(person.role)}}</td><td>${{esc(person.description)}}</td><td>${{esc(person.personality)}} · ${{esc(person.speech)}}</td></tr>`).join("");
  const shots = item.shots.map(shot => {{
    const say = (shot.say || []).map(line => `${{esc(line[0])}}：${{esc(line[1])}}`).join("<br>") || "无对白";
    return `<tr><td>${{esc(shot.id)}}</td><td>${{esc(shot.purpose)}}</td><td>${{esc(shot.scene_desc)}}<br>${{esc(shot.shot_type)}} · ${{esc(shot.camera)}}</td><td>${{esc(shot.action)}}</td><td>${{say}}<br><span class="meta">${{esc(shot.line_desc)}}</span></td></tr>`;
  }}).join("");
  detailEl.innerHTML = `
    <h2>${{esc(item.title)}}</h2>
    <div class="meta">${{esc(item.id)}} · ${{source}} · ${{esc(item.industry)}} · ${{esc(item.template)}} · ${{esc(item.duration)}} 秒 · ${{item.shots.length}} 镜 · ${{esc(item.audience)}}</div>
    <div class="chips">${{(item.tags || []).map(tag => `<span class="chip">${{esc(tag)}}</span>`).join("")}}</div>
    <h3>核心思路</h3>
    <p>${{esc(item.core_idea)}}</p>
    <h3>核心卖点</h3>
    <p>${{esc(item.selling_point)}}</p>
    <p class="meta">卖点提示：${{esc(item.selling_point_hint)}}</p>
    <h3>场景描述</h3>
    <p>${{esc(item.scene_desc)}}</p>
    <h3>对话描述</h3>
    <p>${{esc(item.dialogue_desc)}}</p>
    <h3>台词描述</h3>
    <p>${{esc(item.lines_desc)}}</p>
    <p><b>钩子：</b>${{esc(item.hook)}}</p>
    <p><b>情节：</b>${{esc(item.plot_summary)}}</p>
    <p><b>关系 / 情绪 / 收尾：</b>${{esc(item.relationship)}} · ${{esc(item.emotion)}} · ${{esc(item.ending)}}</p>
    <h3>人物描述</h3>
    <table><thead><tr><th>角色</th><th>身份</th><th>人物描述</th><th>性格 / 说话</th></tr></thead><tbody>${{cast}}</tbody></table>
    <h3>分镜、场景与台词</h3>
    <table><thead><tr><th>镜头</th><th>目的</th><th>场景描述</th><th>动作</th><th>对白 / 台词描述</th></tr></thead><tbody>${{shots}}</tbody></table>
    <h3>改写说明</h3>
    <p><b>场景需求：</b>${{(item.scene_needs || []).map(esc).join("、")}}</p>
    <p>${{esc(item.adapt_notes)}}</p>`;
}}

listEl.addEventListener("click", event => {{
  const button = event.target.closest("button[data-id]");
  if (!button) return;
  activeId = button.dataset.id;
  renderList();
}});
qEl.addEventListener("input", renderList);
industryEl.addEventListener("change", renderList);
renderList();
</script>
</body>
</html>
"""


def _outputs(items):
    catalog = {
        "schema": "ai-video-inspiration-catalog/v1",
        "count": len(items),
        "items": catalog_rows(items),
    }
    return {"catalog.json": serialize(catalog), "index.html": render_html(items)}


@contextmanager
def writer(folder):
    lock = folder / ".writer.lock"
    try:
        lock.touch(exist_ok=False)
    except FileExistsError as exc:
        raise ValueError(
            "灵感库正在写入，待完成后重试。如有残留锁，请先核实没有在途写入"
        ) from exc
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def publish(folder, items):
    # Generate both files before replacing either, retaining the first for rollback.
    outputs = _outputs(items)
    with TemporaryDirectory(dir=folder, prefix=".render-") as tmp:
        stage = Path(tmp)
        for name, body in outputs.items():
            (stage / name).write_bytes(body.encode("utf-8"))
        catalog = folder / "catalog.json"
        previous = catalog.read_bytes() if catalog.exists() else None
        (stage / "catalog.json").replace(catalog)
        try:
            (stage / "index.html").replace(folder / "index.html")
        except OSError:
            if previous is None:
                catalog.unlink()
            else:
                catalog.write_bytes(previous)
            raise


def render(folder: Path | None = None) -> dict:
    folder = Path(folder or LIBRARY_DIR)
    with writer(folder):
        items = load_items(folder)
        publish(folder, items)
    return {
        "count": len(items),
        "catalog": str(folder / "catalog.json"),
        "page": str(folder / "index.html"),
    }


def check(folder=None):
    folder = Path(folder or LIBRARY_DIR)
    items = load_items(folder)
    for name, body in _outputs(items).items():
        path = folder / name
        if not path.is_file() or path.read_text(encoding="utf-8") != body:
            raise ValueError(f"{name} 未同步，请运行 library render")
    return {
        "count": len(items),
        "industries": dict(Counter(i["industry"] for i in items)),
    }


def run(
    action: str,
    query: str | None = None,
    industry: str | None = None,
    template: str | None = None,
) -> dict:
    if (industry or template) and action not in ("list", "search", "audit"):
        raise ValueError("只有 list、search 和 audit 支持行业或模板筛选")
    if query and action in ("list", "check", "render", "audit"):
        raise ValueError(f"{action} 不接收额外路径或参数")
    if action == "audit":
        if template and template not in NARRATIVE_TEMPLATES:
            raise ValueError(f"模板无效: {template}")
        return audit([i for i in load_items()
                      if (not industry or i["industry"] == industry)
                      and (not template or i["template"] == template)])
    if action == "list":
        rows = list_items(industry=industry, template=template)
        return {"count": len(rows), "items": rows}
    if action in ("show", "adapt"):
        if not query:
            raise ValueError(f"{action} 需要灵感 ID，例如 insp_01")
        item = show_item(query)
        return item if action == "show" else adapt(item)
    if action == "search":
        rows = search_items(query or "", industry=industry, template=template)
        return {"count": len(rows), "query": query, "items": rows}
    if action == "render":
        return render()
    if action == "check":
        return check()
    if action in ("preview", "import"):
        from library_intake import intake

        if not query:
            raise ValueError(f"{action} 需要投稿 JSON 文件路径")
        return intake(Path(query), apply=action == "import")
    raise ValueError(f"未知库操作 {action}")


def arguments(parser):
    parser.add_argument("action", choices=ACTIONS)
    parser.add_argument("query", nargs="?")
    parser.add_argument("--industry")
    parser.add_argument("--template")


def main(argv=None):
    parser = argparse.ArgumentParser(description="检索或生成门店宣传灵感库")
    arguments(parser)
    args = parser.parse_args(argv)
    try:
        result = run(args.action, args.query, args.industry, args.template)
    except (ValueError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
