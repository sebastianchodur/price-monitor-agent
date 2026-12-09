"""
Price monitor: runs the agent for every product in TASKS, double-checks each
reported price on the product page and stores the results in PostgreSQL
(the invoice-data-pipeline database, table price_checks).

After saving it compares every price with the previous check (view
v_price_changes) and sends a macOS notification when a price or availability
changed. If the database is not reachable it stops before calling the model,
so no credit is spent.

TASKS also holds the correct price for each product, read from the shops by
hand, so every run measures how often the agent gets it right.

Run:  uv run monitor.py            (needs the invoice-data-pipeline database running)
      scripts/install_schedule.sh  (runs it automatically every day)
"""

import json
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import anthropic
import psycopg
from dotenv import load_dotenv

from agent import find_price
from browser_tools import Browser

load_dotenv()

BOOKS = "https://books.toscrape.com/"
WEBSCRAPER = "https://webscraper.io/test-sites/e-commerce/allinone"

# (product to find, start page, correct price or None if the product does not exist)
TASKS = [
    ("Sharp Objects", BOOKS, 47.82),                       # on the home page
    ("The Silkworm", BOOKS, 23.05),                        # Mystery, page 2
    ("The Girl You Lost", BOOKS, 12.29),                   # Mystery, page 2
    ("The Road to Little Dribbling", BOOKS, 23.21),        # Travel
    ("Galaxy Tab 3", WEBSCRAPER, 97.99),                   # Computers > Tablets
    ("Lenovo IdeaTab", WEBSCRAPER, 69.99),                 # Computers > Tablets
    ("Sony Xperia", WEBSCRAPER, 118.99),                   # Phones > Touch
    ("Nokia X", WEBSCRAPER, 109.99),                       # Phones > Touch
    ("Python pre účtovníkov", BOOKS, None),                # does not exist
]


def connect():
    return psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=os.getenv("POSTGRES_PORT", "5432"),
        user=os.getenv("POSTGRES_USER"),
        password=os.getenv("POSTGRES_PASSWORD"),
        dbname=os.getenv("POSTGRES_DB"),
        autocommit=True,
    )


def notify(title: str, message: str) -> None:
    """macOS notification; does nothing on other systems."""
    quote = lambda text: json.dumps(text, ensure_ascii=False)  # AppleScript string with escaped quotes
    script = f"display notification {quote(message)} with title {quote(title)}"
    try:
        subprocess.run(["osascript", "-e", script], check=False, capture_output=True)
    except FileNotFoundError:
        pass


def report_changes(conn, run_at) -> list[str]:
    changes = conn.execute(
        """SELECT query, prev_price, price, currency, change_pct, prev_in_stock, in_stock
           FROM v_price_changes WHERE checked_at = %s ORDER BY query""",
        (run_at,),
    ).fetchall()
    lines = []
    for query, prev, price, cur, pct, prev_stock, stock in changes:
        if prev != price:
            lines.append(f"{query}: {prev} -> {price} {cur} ({pct:+} %)")
        if prev_stock is not stock and stock is not None:
            lines.append(f"{query}: {'znovu skladom' if stock else 'vypredané'}")
    return lines


def main():
    try:
        connect().close()
    except psycopg.OperationalError:
        print("Databáza nebeží (spusti Docker a v invoice-data-pipeline: docker compose up -d). Agent sa nespustil.")
        notify("Price monitor", "Databáza nebeží, kontrola cien sa nespustila.")
        raise SystemExit(1)

    run_at = datetime.now(timezone.utc)
    client = anthropic.Anthropic()
    browser = Browser(headless=True)
    rows, correct = [], 0
    started = time.perf_counter()
    try:
        for query, start_url, expected in TASKS:
            t0 = time.perf_counter()
            r = find_price(query, start_url, browser, client)
            verified = browser.page_contains(r["url"], r["price_text"]) if r["found"] else None
            if expected is None:
                ok = not r["found"]
            else:
                ok = (r["found"] and abs(r["price"] - expected) < 0.01 and bool(verified)
                      and query.lower() in r["product_name"].lower())
            correct += ok
            shop = urlparse(start_url).hostname
            rows.append((run_at, shop, query, r["found"], r.get("product_name"), r.get("price"), r.get("currency"),
                         r.get("availability"), r.get("in_stock"), r.get("url"), verified,
                         r["steps"], r["tokens_in"], r["tokens_out"], r.get("reason")))
            price = f"{r['price_text']}" if r["found"] else "nenájdené"
            stock = r.get("availability") or "-"
            print(f"{'OK ' if ok else 'ZLE'} {query[:30]:<30} {price:>10}  {stock[:24]:<24} "
                  f"krokov {r['steps']:>2}  {time.perf_counter() - t0:4.1f} s")
    finally:
        browser.close()

    with connect() as conn:
        conn.execute(Path("sql/schema.sql").read_text(encoding="utf-8"))
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO price_checks (checked_at, shop, query, found, product_name, price, currency,
                   availability, in_stock, url, price_verified, steps, tokens_in, tokens_out, note)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                rows,
            )
        total_rows = conn.execute("SELECT COUNT(*) FROM price_checks").fetchone()[0]
        changes = report_changes(conn, run_at)

    n = len(TASKS)
    t_in, t_out = sum(r[12] for r in rows), sum(r[13] for r in rows)
    print(f"\nSprávne: {correct}/{n} = {100 * correct / n:.0f} %")
    print(f"Čas spolu: {time.perf_counter() - started:.0f} s | priemer krokov: {sum(r[11] for r in rows) / n:.1f}")
    print(f"Tokeny: vstup {t_in}, výstup {t_out}")
    print(f"Uložené do price_checks (spolu riadkov v tabuľke: {total_rows})")

    if changes:
        print("\nZmeny oproti minulej kontrole:")
        for line in changes:
            print("  ", line)
        notify("Zmena ceny", "; ".join(changes)[:200])
    else:
        print("\nOproti minulej kontrole sa nič nezmenilo.")
    if correct < n:
        notify("Price monitor", f"Agent mal správne len {correct}/{n} produktov, pozri log.")


if __name__ == "__main__":
    main()
