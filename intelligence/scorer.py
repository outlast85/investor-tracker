"""Investor fit scoring engine (0-100 scale).

Scores investors on 6 weighted criteria:
  1. stage_alignment   (0.20) - Does the investor focus on our funding stage?
  2. industry_alignment (0.20) - Does the investor target our industry/sector?
  3. geography         (0.15) - Is the investor in/invests in our target geography?
  4. portfolio_similarity (0.15) - Does their portfolio include companies like ours?
  5. past_investments  (0.15) - How active an investor are they? (count, recency)
  6. activity_level    (0.15) - Signals of current investing activity

Each sub-scorer returns a float 0.0 - 1.0, which is multiplied by the weight,
then all scores are summed and scaled to 0-100.
"""

import json
import re

from rich.console import Console
from core.config import load_config
from core.database import delete_investor, get_all_investors, update_investor

_console = Console()

# Investors scoring below this are removed from the database
MIN_FIT_SCORE = 15


# Titles that strongly indicate someone is NOT an investor — score them near zero
_NON_INVESTOR_HEADLINES = [
    "software engineer", "software developer", "frontend", "backend",
    "full stack", "fullstack", "devops", "sre", "data engineer",
    "machine learning engineer", "ml engineer", "qa engineer",
    "product designer", "ux designer", "ui designer", "graphic designer",
    "marketing manager", "marketing director", "head of marketing",
    "content manager", "social media", "community manager",
    "hr manager", "human resources", "talent acquisition", "recruiter",
    "office manager", "executive assistant", "administrative",
    "accountant", "bookkeeper", "controller", "payroll",
    "sales representative", "account executive", "sdr", "bdr",
    "customer success", "support engineer", "customer support",
    "legal counsel", "compliance officer", "paralegal",
    "project manager", "scrum master", "program manager",
    "data analyst", "business analyst",
]

# Investor role signals — if present, the person is likely relevant
_INVESTOR_HEADLINE_SIGNALS = [
    "partner", "investor", "venture", "angel", "fund", "capital",
    "managing director", "principal", "investment", "portfolio",
    "vc", "lp", "general partner", "limited partner", "gp",
    "board member", "board director", "chairman",
    "mentor", "advisor", "venture partner", "entrepreneur in residence",
    "eir", "scout", "dealflow", "deal flow",
]


def score_investor(investor: dict, config: dict | None = None) -> float:
    """Score a single investor on fit (0-100). Higher = better match.

    Uses the 6 scoring criteria with weights from config. Returns a rounded float.
    If the person's headline clearly indicates a non-investor role, score is capped low.
    """
    if config is None:
        config = load_config()

    # Early check: if headline screams "not an investor", cap score at 5
    headline = (investor.get("headline") or "").lower()
    has_investor_signal = any(s in headline for s in _INVESTOR_HEADLINE_SIGNALS)
    has_non_investor_signal = any(s in headline for s in _NON_INVESTOR_HEADLINES)

    if has_non_investor_signal and not has_investor_signal:
        return 5.0

    weights = config.get("scoring_weights", {})
    prefs = config.get("investor_preferences", {})
    startup = config.get("startup", {})

    stage_score = _score_stage_alignment(investor, startup, prefs) * weights.get("stage_alignment", 0.20)
    industry_score = _score_industry_alignment(investor, prefs) * weights.get("industry_alignment", 0.20)
    geo_score = _score_geography(investor, prefs) * weights.get("geography", 0.15)
    portfolio_score = _score_portfolio_similarity(investor, startup) * weights.get("portfolio_similarity", 0.15)
    past_inv_score = _score_past_investments(investor) * weights.get("past_investments", 0.15)
    activity_score = _score_activity_level(investor) * weights.get("activity_level", 0.15)

    total = (stage_score + industry_score + geo_score + portfolio_score + past_inv_score + activity_score) * 100
    return round(min(total, 100), 1)


def _is_enriched(investor: dict) -> bool:
    """Check if an investor has been enriched beyond just headline/name."""
    return bool(
        (investor.get("about") or "").strip()
        or (investor.get("investment_focus") or "").strip()
        or (investor.get("portfolio") or "[]") not in ("[]", "", None)
    )


def score_all_investors(config: dict | None = None) -> list[dict]:
    """Score every investor in the database and persist the results.

    Enriched investors scoring below MIN_FIT_SCORE are deleted (they've been
    evaluated with full data and found irrelevant). Unenriched investors are
    kept even with low scores since they may improve after enrichment, but
    non-investor headlines are still removed.
    """
    if config is None:
        config = load_config()

    investors = get_all_investors()
    scored = []
    removed = 0

    for inv in investors:
        score = score_investor(inv, config)
        headline = (inv.get("headline") or "").lower()

        # Non-investor headline with no investor signals → always remove
        has_investor_signal = any(s in headline for s in _INVESTOR_HEADLINE_SIGNALS)
        has_non_investor = any(s in headline for s in _NON_INVESTOR_HEADLINES)
        is_clear_non_investor = has_non_investor and not has_investor_signal

        # Remove only clear non-investors (keep low-scoring investors)
        if is_clear_non_investor:
            delete_investor(inv["id"])
            removed += 1
            reason = "non-investor" if is_clear_non_investor else f"score {score}"
            _console.print(
                f"    [dim]⊘ removed ({reason}):[/dim] "
                f"{inv.get('full_name', '?')} — {(inv.get('headline') or '')[:50]}"
            )
            continue

        update_investor(inv["id"], fit_score=score)
        inv["fit_score"] = score
        scored.append(inv)

    if removed:
        _console.print(f"  [yellow]Cleaned {removed} low-quality investors[/yellow]")

    scored.sort(key=lambda x: x["fit_score"], reverse=True)
    return scored


def rescore_all_investors(config: dict | None = None) -> list[dict]:
    """Rescore every investor without deleting anyone. Score-only update."""
    if config is None:
        config = load_config()

    investors = get_all_investors()
    scored = []

    for inv in investors:
        score = score_investor(inv, config)
        update_investor(inv["id"], fit_score=score)
        inv["fit_score"] = score
        scored.append(inv)

    scored.sort(key=lambda x: x["fit_score"], reverse=True)
    return scored


def _score_stage_alignment(investor: dict, startup: dict, prefs: dict) -> float:
    """Score how well the investor's stage focus matches our funding stage.

    Returns 1.0 for exact stage match, 0.5 for partial, 0.0 for no match.
    Checks investment_focus, headline, and about fields for stage keywords.
    """
    focus = (investor.get("investment_focus") or "").lower()
    headline = (investor.get("headline") or "").lower()
    about = (investor.get("about") or "").lower()
    text = f"{focus} {headline} {about}"

    stage_focus = prefs.get("stage_focus", ["pre-seed", "seed"])
    funding_stage = startup.get("funding_stage", "").lower()

    score = 0.0

    for stage in stage_focus:
        if stage.lower() in text:
            score += 0.5

    if funding_stage and funding_stage in text:
        score += 0.5

    # Secondary stage signals — strong indicators of early-stage focus
    secondary_stage_signals = [
        "first check", "micro vc", "pre-series a", "angel syndicate",
        "syndicate lead", "ticket size", "initial investment",
    ]
    for signal in secondary_stage_signals:
        if signal in text:
            score += 0.2
            break

    return min(score, 1.0)


def _score_industry_alignment(investor: dict, prefs: dict) -> float:
    """Score how well the investor's focus matches our target industries.

    Gives 0.4 per matching target industry keyword found in their profile,
    plus 0.1 per generic tech keyword. Capped at 1.0.
    """
    focus = (investor.get("investment_focus") or "").lower()
    headline = (investor.get("headline") or "").lower()
    about = (investor.get("about") or "").lower()
    text = f"{focus} {headline} {about}"

    target_industries = [i.lower() for i in prefs.get("industries", [])]
    score = 0.0

    for industry in target_industries:
        if industry in text:
            score += 0.4

    # Tier 1 — Exact domain keywords (0.3 each, cap contribution at 1.0)
    tier1_keywords = [
        "ai video", "video ai", "generative video", "ai advertising",
        "ai marketing", "creative automation", "adtech", "ad tech",
        "martech", "marketing technology", "content automation",
        "ai content", "automated advertising", "digital advertising",
    ]
    tier1_score = 0.0
    for kw in tier1_keywords:
        if kw in text:
            tier1_score += 0.3
    score += min(tier1_score, 1.0)

    # Tier 2 — Broader AI/SaaS keywords (0.15 each)
    tier2_keywords = [
        "artificial intelligence", "applied ai", "generative ai",
        "multi-agent", "llm", "ai orchestration", "ai automation",
        "synthetic media", "smb saas", "smb technology", "vertical saas",
        "b2b saas", "creator economy", "short-form video", "tiktok",
        "instagram", "ai infrastructure", "ai production",
    ]
    for kw in tier2_keywords:
        if kw in text:
            score += 0.15

    # Tier 3 — Generic tech keywords (0.05 each)
    tier3_keywords = ["technology", "tech", "software", "startup", "digital"]
    for kw in tier3_keywords:
        if kw in text:
            score += 0.05

    return min(score, 1.0)


def _score_geography(investor: dict, prefs: dict) -> float:
    """Score geographic alignment between investor and target geography.

    Returns 1.0 if investor is located in target geography, 0.5 if they
    mention investing in the target geography, 0.0 otherwise.
    Includes Israeli city names for Israel-specific matching.
    """
    location = (investor.get("location") or "").lower()
    target_geo = prefs.get("geography", "Israel").lower()

    if target_geo in location:
        return 1.0

    israel_indicators = ["tel aviv", "herzliya", "raanana", "jerusalem", "haifa", "israel", "il"]
    if target_geo == "israel" and any(ind in location for ind in israel_indicators):
        return 1.0

    about = (investor.get("about") or "").lower()
    if target_geo in about:
        return 0.5

    return 0.0


def _score_portfolio_similarity(investor: dict, startup: dict) -> float:
    """Score how similar the investor's portfolio is to our startup.

    Uses enriched portfolio data (JSON list of company names). If no portfolio
    data exists, checks the about section for industry mentions as a fallback.
    Scores: 3+ matches = 1.0, 1+ matches = 0.6, industry mention = 0.4, unknown = 0.1.
    """
    portfolio_raw = investor.get("portfolio", "[]")
    try:
        portfolio = json.loads(portfolio_raw) if isinstance(portfolio_raw, str) else portfolio_raw
    except (json.JSONDecodeError, TypeError):
        portfolio = []

    startup_industry = startup.get("industry", "").lower()
    startup_desc = startup.get("description", "").lower()

    if portfolio:
        match_keywords = set()
        if startup_industry:
            match_keywords.update(startup_industry.split())
        if startup_desc:
            match_keywords.update(w for w in startup_desc.split()[:10] if len(w) > 3)

        match_count = 0
        for company in portfolio:
            company_str = str(company).lower()
            if startup_industry and startup_industry in company_str:
                match_count += 1
            elif any(kw in company_str for kw in match_keywords):
                match_count += 1

        if match_count >= 3:
            return 1.0
        elif match_count >= 1:
            return 0.6
        return 0.3

    # No portfolio data — check about section as fallback
    about = (investor.get("about") or "").lower()
    focus = (investor.get("investment_focus") or "").lower()
    text = f"{about} {focus}"

    if startup_industry and startup_industry in text:
        return 0.4

    return 0.1


def _score_past_investments(investor: dict) -> float:
    """Score based on investment track record and activity.

    Considers:
    - past_investments_count: more investments = more active investor
    - fund_size: having a fund suggests professional, active investing
    - Recency signals in text: 'currently investing', recent year mentions
    - Whether they appear to have an active fund vs. retired/occasional angel

    Returns 0.0-1.0 where higher means more active track record.
    """
    score = 0.0

    inv_count = investor.get("past_investments_count") or 0
    if inv_count >= 20:
        score += 0.4
    elif inv_count >= 10:
        score += 0.3
    elif inv_count >= 5:
        score += 0.2
    elif inv_count >= 1:
        score += 0.1

    if investor.get("fund_size"):
        score += 0.2

    if investor.get("check_size"):
        score += 0.1

    about = (investor.get("about") or "").lower()
    headline = (investor.get("headline") or "").lower()
    text = f"{about} {headline}"

    recency_signals = [
        "currently investing", "actively deploying", "new fund",
        "fund ii", "fund iii", "fund iv", "2024", "2025", "2026",
        "raising", "deploying capital",
    ]
    for signal in recency_signals:
        if signal in text:
            score += 0.15
            break

    active_fund_signals = [
        "managing partner", "general partner", "founding partner",
        "fund manager", "managing director", "partner at",
    ]
    for signal in active_fund_signals:
        if signal in text:
            score += 0.15
            break

    return min(score, 1.0)


def _score_activity_level(investor: dict) -> float:
    """Score general activity and engagement signals.

    Looks for keywords indicating the investor is actively seeking deals,
    has an online presence, and is engaged in the ecosystem.
    Base score of 0.2, plus bonuses for active signals and having a substantive about section.
    """
    headline = (investor.get("headline") or "").lower()
    about = (investor.get("about") or "").lower()

    score = 0.2

    active_signals = [
        "actively investing", "looking for", "open to",
        "deal flow", "pitches welcome", "investing in",
        "currently deploying", "new fund",
    ]
    for signal in active_signals:
        if signal in about or signal in headline:
            score += 0.3

    if about and len(about) > 50:
        score += 0.2

    if investor.get("experience"):
        score += 0.1

    return min(score, 1.0)
