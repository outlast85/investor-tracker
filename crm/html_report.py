"""Generate a styled HTML investor directory from the database."""

import html as html_mod
import os
from datetime import datetime

from core.database import get_all_investors, get_enrichment_sources

# Score → color mapping
_COLORS = {
    "high": "#22c55e",   # 50+
    "medium": "#f59e0b", # 30-49
    "low": "#94a3b8",    # <30
}


def _score_color(score: float) -> str:
    if score >= 50:
        return _COLORS["high"]
    elif score >= 30:
        return _COLORS["medium"]
    return _COLORS["low"]


def _esc(text: str) -> str:
    return html_mod.escape(text or "")


def _is_verified(field: str, sources: dict) -> bool:
    """Return True if a field is trusted (original data or web-verified).

    Fields with no source entry came from the original DuckDuckGo search and are trusted.
    Fields tagged "web_search" are verified. Fields tagged "llm_inference" are hidden.
    """
    source = sources.get(field)
    return source != "llm_inference"


def _build_pills(investor: dict, sources: dict | None = None) -> str:
    if sources is None:
        sources = {}
    pills = []
    if investor.get("location"):
        pills.append(f'<span class="pill loc">{_esc(investor["location"])}</span>')
    if investor.get("investment_focus") and _is_verified("investment_focus", sources):
        for tag in investor["investment_focus"].split(","):
            tag = tag.strip()
            if tag:
                pills.append(f'<span class="pill focus">{_esc(tag)}</span>')
    return " ".join(pills)


def _build_meta(investor: dict, sources: dict | None = None) -> str:
    if sources is None:
        sources = {}
    parts = []
    count = investor.get("past_investments_count") or 0
    if count and _is_verified("past_investments_count", sources):
        parts.append(f"{count} investments")
    if investor.get("fund_size") and _is_verified("fund_size", sources):
        parts.append(f"Fund: {_esc(investor['fund_size'])}")
    if investor.get("check_size") and _is_verified("check_size", sources):
        parts.append(f"Check: {_esc(investor['check_size'])}")
    return " &middot; ".join(parts)


def generate_html_report(output_path: str | None = None) -> str:
    """Generate investors.html and return the file path."""
    investors = get_all_investors(order_by="fit_score DESC")
    count = len(investors)

    if output_path is None:
        project_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        output_path = os.path.join(project_dir, "investors.html")

    # Build sidebar nav items
    nav_items = []
    for i, inv in enumerate(investors, 1):
        score = inv.get("fit_score") or 0
        color = _score_color(score)
        name = _esc(inv.get("full_name") or "Unknown")
        nav_items.append(
            f'<a href="#inv-{i}" class="nav-item">'
            f'<span class="dot" style="background:{color}"></span>'
            f'{name}<span class="nav-score">{score}</span></a>'
        )

    # Build cards
    cards = []
    for i, inv in enumerate(investors, 1):
        sources = get_enrichment_sources(inv["id"])
        score = inv.get("fit_score") or 0
        color = _score_color(score)
        name = _esc(inv.get("full_name") or "Unknown")
        headline = _esc(inv.get("headline") or "")
        linkedin_url = inv.get("linkedin_url") or ""
        about = _esc(inv.get("about") or "") if _is_verified("about", sources) else ""
        pills = _build_pills(inv, sources)
        meta = _build_meta(inv, sources)
        email = inv.get("email") or ""
        website = inv.get("website") or ""

        # Truncate about to 300 chars
        if len(about) > 300:
            about = about[:300] + "..."

        # Build contact links
        contact_parts = []
        if website:
            w_display = _esc(website.replace("https://", "").replace("http://", "").rstrip("/"))
            w_href = _esc(website if website.startswith("http") else f"https://{website}")
            contact_parts.append(f'<a href="{w_href}" target="_blank" class="contact-link web">{w_display}</a>')
        if email:
            contact_parts.append(f'<a href="mailto:{_esc(email)}" class="contact-link email">{_esc(email)}</a>')
        contact_html = f'<div class="contact">{" &middot; ".join(contact_parts)}</div>' if contact_parts else ""

        card = f'''
    <div class="card" id="inv-{i}">
      <div class="card-header">
        <div class="rank">#{i}</div>
        <div class="name-block">
          <a href="{_esc(linkedin_url)}" target="_blank" class="name">{name}</a>
          <div class="headline">{headline}</div>
        </div>
        <div class="score" style="background:{color}">{score}</div>
      </div>
      <div class="pills">{pills}</div>
      {f'<div class="meta">{meta}</div>' if meta else ''}
      {f'<div class="about">{about}</div>' if about else ''}
      {contact_html}
    </div>'''
        cards.append(card)

    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    page = f'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Investor Directory — {count} Investors</title>
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #f1f5f9; color: #1e293b; display: flex; }}

  /* Sidebar */
  .sidebar {{ width: 260px; height: 100vh; position: fixed; top: 0; left: 0; background: #fff; border-right: 1px solid #e2e8f0; overflow-y: auto; padding: 16px 0; }}
  .sidebar h2 {{ padding: 0 16px 12px; font-size: 14px; color: #64748b; text-transform: uppercase; letter-spacing: 0.05em; border-bottom: 1px solid #e2e8f0; margin-bottom: 8px; }}
  .sidebar .search {{ margin: 0 12px 8px; padding: 8px 10px; width: calc(100% - 24px); border: 1px solid #e2e8f0; border-radius: 6px; font-size: 13px; outline: none; }}
  .sidebar .search:focus {{ border-color: #3b82f6; }}
  .nav-item {{ display: flex; align-items: center; padding: 6px 16px; text-decoration: none; color: #334155; font-size: 13px; gap: 8px; }}
  .nav-item:hover {{ background: #f1f5f9; }}
  .dot {{ width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }}
  .nav-score {{ margin-left: auto; font-size: 11px; color: #94a3b8; font-weight: 600; }}

  /* Main */
  .main {{ margin-left: 260px; padding: 24px 32px; flex: 1; max-width: 900px; }}
  .main h1 {{ font-size: 22px; margin-bottom: 4px; }}
  .main .subtitle {{ color: #64748b; font-size: 14px; margin-bottom: 20px; }}

  /* Cards */
  .card {{ background: #fff; border-radius: 10px; padding: 18px 20px; margin-bottom: 12px; box-shadow: 0 1px 3px rgba(0,0,0,0.06); border: 1px solid #e2e8f0; scroll-margin-top: 20px; }}
  .card:hover {{ border-color: #cbd5e1; }}
  .card-header {{ display: flex; align-items: flex-start; gap: 12px; }}
  .rank {{ font-size: 13px; color: #94a3b8; font-weight: 700; min-width: 28px; padding-top: 2px; }}
  .name-block {{ flex: 1; }}
  .name {{ font-size: 16px; font-weight: 600; color: #0a66c2; text-decoration: none; }}
  .name:hover {{ text-decoration: underline; }}
  .headline {{ font-size: 13px; color: #64748b; margin-top: 2px; line-height: 1.4; }}
  .score {{ font-size: 14px; font-weight: 700; color: #fff; border-radius: 8px; padding: 4px 10px; min-width: 40px; text-align: center; }}
  .pills {{ margin-top: 10px; display: flex; flex-wrap: wrap; gap: 6px; }}
  .pill {{ font-size: 11px; padding: 3px 8px; border-radius: 4px; font-weight: 500; }}
  .pill.loc {{ background: #eff6ff; color: #2563eb; }}
  .pill.focus {{ background: #f0fdf4; color: #16a34a; }}
  .meta {{ font-size: 12px; color: #64748b; margin-top: 8px; line-height: 1.5; }}
  .about {{ font-size: 13px; color: #475569; margin-top: 8px; line-height: 1.6; }}
  .contact {{ font-size: 12px; margin-top: 8px; display: flex; flex-wrap: wrap; align-items: center; gap: 4px; }}
  .contact-link {{ color: #2563eb; text-decoration: none; }}
  .contact-link:hover {{ text-decoration: underline; }}
  .contact-link.email::before {{ content: "\\2709 "; }}
  .contact-link.web::before {{ content: "\\1F310 "; }}

  /* Legend */
  .legend {{ display: flex; gap: 16px; margin-bottom: 16px; font-size: 12px; color: #64748b; }}
  .legend span {{ display: flex; align-items: center; gap: 4px; }}
  .legend .swatch {{ width: 12px; height: 12px; border-radius: 3px; }}
</style>
</head>
<body>

<div class="sidebar">
  <h2>{count} Investors</h2>
  <input type="text" class="search" placeholder="Search..." oninput="filterNav(this.value)">
  <div id="nav-list">
    {"".join(nav_items)}
  </div>
</div>

<div class="main">
  <h1>Investor Directory</h1>
  <p class="subtitle">{count} investors sorted by fit score &middot; Generated {now}</p>
  <div class="legend">
    <span><span class="swatch" style="background:#22c55e"></span> 50+ High fit</span>
    <span><span class="swatch" style="background:#f59e0b"></span> 30-49 Medium</span>
    <span><span class="swatch" style="background:#94a3b8"></span> &lt;30 Low</span>
  </div>
  <div id="cards">
    {"".join(cards)}
  </div>
</div>

<script>
function filterNav(q) {{
  q = q.toLowerCase();
  document.querySelectorAll('.nav-item').forEach(a => {{
    a.style.display = a.textContent.toLowerCase().includes(q) ? '' : 'none';
  }});
}}
</script>

</body>
</html>'''

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(page)

    return output_path
