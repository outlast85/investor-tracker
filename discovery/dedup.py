"""Fuzzy name matching and merge logic for discovered investors.

Uses thefuzz for fuzzy string matching to deduplicate investors across
sources and against the main investors table. Handles Hebrew↔English
name variants and merges data from multiple sources (keeps richest version).
"""

import re

from rich.console import Console
from thefuzz import fuzz

from core.database import get_all_investors, get_connection

_console = Console()

# Fuzzy match threshold: 85% on name + same organization = duplicate
NAME_MATCH_THRESHOLD = 85
NAME_STRICT_THRESHOLD = 95  # For matches without organization context (raised from 92 to prevent false positives like "David Cohen" vs "Daniel Cohen")


def dedup_all() -> dict:
    """Deduplicate all discovered_investors against each other and the main investors table.

    Returns stats dict: {duplicates_merged, already_in_main}.
    """
    conn = get_connection()
    stats = {"duplicates_merged": 0, "already_in_main": 0}

    try:
        # Get all pending discovered investors
        rows = conn.execute(
            "SELECT * FROM discovered_investors WHERE status = 'pending' ORDER BY id"
        ).fetchall()
        discovered = [dict(r) for r in rows]

        if not discovered:
            return stats

        # Get existing main pipeline investors for cross-check
        main_investors = get_all_investors()

        # Check each discovered investor against main table
        for disc in discovered:
            name = disc["name"]
            org = disc.get("organization") or ""

            # Check against main investors table (by name match — English and Hebrew)
            name_hebrew = disc.get("name_hebrew") or ""
            for main_inv in main_investors:
                main_name = main_inv.get("full_name") or ""
                if not main_name:
                    continue

                matched = names_match(name, main_name, org, main_inv.get("company") or "")
                # Also try Hebrew name against main investor's English name
                if not matched and name_hebrew:
                    matched = names_match(name_hebrew, main_name, org, main_inv.get("company") or "")

                if matched:
                    # Already in main pipeline — mark as merged
                    conn.execute(
                        "UPDATE discovered_investors SET status = 'merged', matched_investor_id = ? WHERE id = ?",
                        (main_inv["id"], disc["id"]),
                    )
                    stats["already_in_main"] += 1
                    break

        # Dedup among discovered investors themselves (mark later duplicates)
        pending = conn.execute(
            "SELECT * FROM discovered_investors WHERE status = 'pending' ORDER BY id"
        ).fetchall()
        pending = [dict(r) for r in pending]

        seen = []  # List of (id, name, name_hebrew, org) we've kept
        for disc in pending:
            name = disc["name"]
            name_hebrew = disc.get("name_hebrew") or ""
            org = disc.get("organization") or ""

            is_dup = False
            for kept_id, kept_name, kept_hebrew, kept_org in seen:
                matched = names_match(name, kept_name, org, kept_org)
                # Cross-match Hebrew ↔ English names
                if not matched and name_hebrew and kept_name:
                    matched = names_match(name_hebrew, kept_name, org, kept_org)
                if not matched and kept_hebrew and name:
                    matched = names_match(name, kept_hebrew, org, kept_org)
                if not matched and name_hebrew and kept_hebrew:
                    matched = names_match(name_hebrew, kept_hebrew, org, kept_org)

                if matched:
                    _merge_discovered(conn, kept_id, disc)
                    conn.execute(
                        "UPDATE discovered_investors SET status = 'merged', matched_investor_id = ? WHERE id = ?",
                        (kept_id, disc["id"]),
                    )
                    stats["duplicates_merged"] += 1
                    is_dup = True
                    break

            if not is_dup:
                seen.append((disc["id"], name, name_hebrew, org))

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    _console.print(
        f"[green]Dedup complete:[/green] {stats['duplicates_merged']} duplicates merged, "
        f"{stats['already_in_main']} already in main pipeline"
    )
    return stats


def names_match(name1: str, name2: str, org1: str = "", org2: str = "") -> bool:
    """Check if two names refer to the same person using fuzzy matching.

    If both have organizations and they match, uses a lower name threshold (85).
    Without org context, requires a stricter match (95).

    Additional safeguards:
    - Names must have the same number of words (prevents "Gal Cohen" matching "Gal Cohen-Amit")
    - Very short names (single word / <4 chars) require exact match to avoid false positives
    """
    if not name1 or not name2:
        return False

    # Normalize names
    n1 = normalize_name(name1)
    n2 = normalize_name(name2)

    # Exact match (after normalization)
    if n1 == n2:
        return True

    # Very short names — require exact match only (too risky for fuzzy)
    if len(n1) < 4 or len(n2) < 4:
        return False

    # Different word count = different person (e.g. "Gal Cohen" vs "Gal")
    words1 = n1.split()
    words2 = n2.split()
    if len(words1) != len(words2):
        return False

    # Fuzzy match on name
    name_score = fuzz.ratio(n1, n2)
    token_score = fuzz.token_sort_ratio(n1, n2)
    best_score = max(name_score, token_score)

    # With matching organization, lower threshold
    if org1 and org2:
        org_score = fuzz.ratio(
            normalize_name(org1), normalize_name(org2)
        )
        if org_score >= 85 and best_score >= NAME_MATCH_THRESHOLD:
            return True

    # Without org context, stricter threshold
    return best_score >= NAME_STRICT_THRESHOLD


def normalize_name(name: str) -> str:
    """Normalize a name for comparison: lowercase, strip titles, collapse whitespace."""
    name = name.lower().strip()
    # Remove common titles/suffixes
    for title in ["dr.", "prof.", "mr.", "ms.", "mrs.", "phd", "mba", "cfa"]:
        name = name.replace(title, "")
    # Remove punctuation except hyphens (for double-barreled names)
    name = re.sub(r"[^\w\s-]", "", name)
    # Collapse whitespace
    name = re.sub(r"\s+", " ", name).strip()
    return name


def _merge_discovered(conn, keep_id: int, merge_from: dict) -> None:
    """Merge richer data from merge_from into the keep_id record.

    Only fills empty fields — never overwrites existing data.
    """
    keep_row = conn.execute(
        "SELECT * FROM discovered_investors WHERE id = ?", (keep_id,)
    ).fetchone()
    if not keep_row:
        return
    keep = dict(keep_row)

    updates = {}
    for field in ["name_hebrew", "organization", "title", "bio", "source_url", "linkedin_url"]:
        if not keep.get(field) and merge_from.get(field):
            updates[field] = merge_from[field]

    if updates:
        sets = ", ".join(f"{k} = ?" for k in updates)
        vals = list(updates.values()) + [keep_id]
        conn.execute(f"UPDATE discovered_investors SET {sets} WHERE id = ?", vals)
