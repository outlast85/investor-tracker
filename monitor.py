"""Simple DB monitor for tracking search progress."""
import sqlite3
import time

DB_PATH = "investor_tracker.db"

def check():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    total = conn.execute("SELECT COUNT(*) FROM investors").fetchone()[0]
    discovered = conn.execute("SELECT COUNT(*) FROM discovered_investors").fetchone()[0]
    pending = conn.execute("SELECT COUNT(*) FROM discovered_investors WHERE status = 'pending'").fetchone()[0]
    scored = conn.execute("SELECT COUNT(*) FROM investors WHERE fit_score IS NOT NULL AND fit_score > 0").fetchone()[0]
    recent = conn.execute("SELECT full_name, headline FROM investors ORDER BY id DESC LIMIT 3").fetchall()
    conn.close()
    return total, discovered, pending, scored, recent

prev_total = 0
print("Monitoring Investor Tracker...")
print("=" * 60)
while True:
    total, discovered, pending, scored, recent = check()
    if total != prev_total:
        ts = time.strftime("%H:%M:%S")
        print(f"[{ts}] Investors: {total} | Discovered: {discovered} (pending: {pending}) | Scored: {scored}")
        if recent:
            for r in recent[:2]:
                name = r[0] or "?"
                hl = (r[1] or "")[:50]
                print(f"  + {name} - {hl}")
        print()
        prev_total = total
    time.sleep(5)
