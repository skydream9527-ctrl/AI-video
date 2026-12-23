"""Store-promo inspiration library: validate, search, and render the browse page."""

from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path

from campaign_common import NARRATIVE_TEMPLATES, PACING_PRESETS

ROOT = Path(__file__).resolve().parents[1]
LIBRARY_DIR = ROOT / "library"
SCHEMA = "ai-video-inspiration/v1"
INDUSTRY_COUNTS = {
    "洗浴SPA": 8,
    "餐饮咖啡": 8,
    "美业美发": 6,
    "零售便利": 5,
    "健身运动": 4,
    "亲子教育": 4,
    "酒店民宿": 4,
    "汽车服务": 3,
    "诊所口腔": 3,
}
EDIT_STYLES = {"ambient", "comedy", "vlog", "drama", "product"}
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
    "hook",
    "plot_summary",
    "selling_point_kind",
    "selling_point_hint",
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
)
ID_RE = re.compile(r"insp_\d{2}$")


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _text_blob(item: dict) -> str:
    parts = [
        item.get("title", ""),
        item.get("hook", ""),
        item.get("plot_summary", ""),
        item.get("selling_point_hint", ""),
        item.get("ending", ""),
        item.get("adapt_notes", ""),
        item.get("dialogue_preview", ""),
        " ".join(item.get("tags") or []),
        " ".join(item.get("scene_needs") or []),
    ]
    for shot in item.get("shots") or []:
        parts.extend(
            [
                shot.get("purpose", ""),
                shot.get("scene", ""),
                shot.get("action", ""),
            ]
        )
        for line in shot.get("say") or []:
            if len(line) >= 2:
                parts.append(str(line[1]))
    return "\n".join(str(p) for p in parts)


def validate_item(item: dict, filename: str) -> None:
    missing = [key for key in ITEM_FIELDS if not item.get(key) and item.get(key) != 0]
    if missing:
        raise ValueError(f"{filename} 缺少 {', '.join(missing)}")
    if item["schema"] != SCHEMA:
        raise ValueError(f"{filename} schema 无效")
    if not ID_RE.fullmatch(item["id"]):
        raise ValueError(f"{filename} 创意 ID 不合法")
    if Path(filename).stem != item["id"]:
        raise ValueError(f"{filename} 与 id {item['id']} 不一致")
    if item["industry"] not in INDUSTRY_COUNTS:
        raise ValueError(f"{item['id']} 行业无效")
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
    if not isinstance(item["tags"], list) or not item["tags"]:
        raise ValueError(f"{item['id']} 缺少标签")
    if not isinstance(item["scene_needs"], list) or not item["scene_needs"]:
        raise ValueError(f"{item['id']} 缺少场景需求")
    cast = item["cast"]
    if not isinstance(cast, list) or not 1 <= len(cast) <= 3:
        raise ValueError(f"{item['id']} 角色数量须为 1～3")
    cast_ids = []
    for person in cast:
        for key in ("id", "name", "role", "personality", "speech"):
            if not person.get(key):
                raise ValueError(f"{item['id']} 角色缺少 {key}")
        if person["id"] in cast_ids:
            raise ValueError(f"{item['id']} 角色 ID 重复")
        cast_ids.append(person["id"])
    shots = item["shots"]
    if not isinstance(shots, list) or not 3 <= len(shots) <= 5:
        raise ValueError(f"{item['id']} 分镜数量须为 3～5")
    shot_ids = set()
    spoken = False
    for shot in shots:
        for key in ("id", "purpose", "scene", "shot_type", "camera", "action"):
            if not shot.get(key):
                raise ValueError(f"{item['id']} 分镜缺少 {key}")
        if shot["id"] in shot_ids:
            raise ValueError(f"{item['id']} 分镜 ID 重复")
        shot_ids.add(shot["id"])
        present = shot.get("cast")
        lines = shot.get("say")
        if not isinstance(present, list) or not isinstance(lines, list):
            raise ValueError(f"{item['id']} {shot['id']} 出场或对白格式无效")
        if set(present) - set(cast_ids):
            raise ValueError(f"{item['id']} {shot['id']} 出场角色未登记")
        for line in lines:
            if not isinstance(line, list) or len(line) < 2 or not line[0] or not line[1]:
                raise ValueError(f"{item['id']} {shot['id']} 对白格式无效")
            if line[0] not in present:
                raise ValueError(f"{item['id']} {shot['id']} 说话人不在本镜出场名单")
            spoken = True
    if not spoken:
        raise ValueError(f"{item['id']} 至少要有一句角色对话")
    blob = _text_blob(item)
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
    for path in sorted(items_dir.glob("insp_*.json")):
        item = _read_json(path)
        validate_item(item, path.name)
        if item["id"] in seen:
            raise ValueError(f"重复的创意 ID {item['id']}")
        seen.add(item["id"])
        items.append(item)
    return items


def validate_library(items: list[dict] | None = None, folder: Path | None = None) -> list[dict]:
    items = list(items if items is not None else load_items(folder))
    if len(items) != 45:
        raise ValueError(f"灵感库须正好 45 条，当前 {len(items)} 条")
    expected = {f"insp_{i:02d}" for i in range(1, 46)}
    got = {item["id"] for item in items}
    if got != expected:
        raise ValueError("灵感库 ID 须为 insp_01 至 insp_45")
    counts = {name: 0 for name in INDUSTRY_COUNTS}
    for item in items:
        counts[item["industry"]] += 1
    if counts != INDUSTRY_COUNTS:
        raise ValueError(f"行业条数不符: {counts}")
    return items


def catalog_rows(items: list[dict]) -> list[dict]:
    return [{key: item[key] for key in CATALOG_FIELDS} for item in items]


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


def search_items(query: str, folder: Path | None = None) -> list[dict]:
    query = (query or "").strip()
    if not query:
        raise ValueError("搜索词不能为空")
    items = validate_library(folder=folder)
    hits = []
    for item in items:
        hay = " ".join(
            [
                item["title"],
                item["hook"],
                item["plot_summary"],
                item["dialogue_preview"],
                " ".join(item["tags"]),
                item["industry"],
                item["audience"],
            ]
        )
        if query in hay:
            hits.append({key: item[key] for key in CATALOG_FIELDS})
    return hits


def render_html(items: list[dict]) -> str:
    payload = json.dumps(items, ensure_ascii=False)
    industries = "".join(
        f'<option value="{html.escape(name)}">{html.escape(name)}</option>'
        for name in INDUSTRY_COUNTS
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
    <p class="lede">45 条可改写短视频灵感。每条含创意、角色、分镜和对话。落地前须绑定具体门店已确认的卖点与实拍。</p>
  </header>
  <div class="toolbar">
    <input id="q" type="search" placeholder="搜索标题、钩子、对白或标签">
    <select id="industry"><option value="">全部行业</option>{industries}</select>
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
  const hay = [item.title, item.hook, item.plot_summary, item.dialogue_preview, item.industry, item.audience, ...(item.tags || [])].join(" ");
  return hay.includes(q);
}}

function renderList() {{
  const rows = ITEMS.filter(matches);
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
  const cast = item.cast.map(person => `<tr><td>${{esc(person.name)}}</td><td>${{esc(person.role)}}</td><td>${{esc(person.personality)}}</td><td>${{esc(person.speech)}}</td></tr>`).join("");
  const shots = item.shots.map(shot => {{
    const say = (shot.say || []).map(line => `${{esc(line[0])}}：${{esc(line[1])}}`).join("<br>") || "无对白";
    return `<tr><td>${{esc(shot.id)}}</td><td>${{esc(shot.purpose)}}</td><td>${{esc(shot.scene)}}<br>${{esc(shot.shot_type)}} · ${{esc(shot.camera)}}</td><td>${{esc(shot.action)}}</td><td>${{say}}</td></tr>`;
  }}).join("");
  detailEl.innerHTML = `
    <h2>${{esc(item.title)}}</h2>
    <div class="meta">${{esc(item.id)}} · ${{esc(item.industry)}} · ${{esc(item.template)}} · ${{esc(item.duration)}} 秒 · ${{esc(item.audience)}}</div>
    <div class="chips">${{(item.tags || []).map(tag => `<span class="chip">${{esc(tag)}}</span>`).join("")}}</div>
    <h3>创意</h3>
    <p><b>钩子：</b>${{esc(item.hook)}}</p>
    <p><b>情节：</b>${{esc(item.plot_summary)}}</p>
    <p><b>卖点提示：</b>${{esc(item.selling_point_hint)}}</p>
    <p><b>关系 / 情绪 / 收尾：</b>${{esc(item.relationship)}} · ${{esc(item.emotion)}} · ${{esc(item.ending)}}</p>
    <h3>角色</h3>
    <table><thead><tr><th>角色</th><th>身份</th><th>性格</th><th>说话方式</th></tr></thead><tbody>${{cast}}</tbody></table>
    <h3>分镜与对话</h3>
    <table><thead><tr><th>镜头</th><th>目的</th><th>画面</th><th>动作</th><th>对话</th></tr></thead><tbody>${{shots}}</tbody></table>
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


def render(folder: Path | None = None) -> dict:
    folder = Path(folder or LIBRARY_DIR)
    items = validate_library(folder=folder)
    catalog = {
        "schema": "ai-video-inspiration-catalog/v1",
        "count": len(items),
        "items": catalog_rows(items),
    }
    _write_json(folder / "catalog.json", catalog)
    (folder / "index.html").write_text(render_html(items), encoding="utf-8")
    return {"count": len(items), "catalog": str(folder / "catalog.json"), "page": str(folder / "index.html")}


def run(action: str, query: str | None = None, industry: str | None = None, template: str | None = None) -> dict:
    if action == "list":
        rows = list_items(industry=industry, template=template)
        return {"count": len(rows), "items": rows}
    if action == "show":
        if not query:
            raise ValueError("show 需要灵感 ID，例如 insp_01")
        return show_item(query)
    if action == "search":
        rows = search_items(query or "")
        return {"count": len(rows), "query": query, "items": rows}
    if action == "render":
        return render()
    raise ValueError(f"未知库操作 {action}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="检索或生成门店宣传灵感库")
    parser.add_argument("action", choices=["list", "show", "search", "render"])
    parser.add_argument("query", nargs="?")
    parser.add_argument("--industry")
    parser.add_argument("--template")
    args = parser.parse_args(argv)
    try:
        result = run(args.action, args.query, args.industry, args.template)
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
