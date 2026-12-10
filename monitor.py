"""
Price monitor: runs the agent for every product in TASKS, double-checks each
reported price on the product page and stores the results in PostgreSQL
(the invoice-data-pipeline database, table price_checks).

After saving it compares every price with the previous check of the same
product page (view v_price_changes) and sends a macOS notification when a price
or availability changed. If the agent ended up on a different page than last
time, that is reported as a different product, not as a price change. If the database is not reachable it stops before calling the model,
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
from dataclasses import dataclass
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



@dataclass(frozen=True)
class Task:
    product: str
    start_url: str
    expected: float | None          # correct price, None if the agent should not report any product
    variant: str | None = None      # text from the description, needed when the shop has the same name twice

    @property
    def label(self) -> str:
        return f"{self.product} ({self.variant})" if self.variant else self.product


TASKS = [
    Task("Sharp Objects", BOOKS, 47.82),                       # on the home page
    Task("The Silkworm", BOOKS, 23.05),                        # Mystery, page 2
    Task("The Girl You Lost", BOOKS, 12.29),                   # Mystery, page 2
    Task("The Road to Little Dribbling", BOOKS, 23.21),        # Travel
    # two tablets with the same name; the word "White" alone is on both pages (colour menu)
    Task("Galaxy Tab 3", WEBSCRAPER, 97.99, "Android 4.2, White"),
    Task("Galaxy Tab 3", WEBSCRAPER, 107.99, "Android 4.2, Yellow"),
    Task("Galaxy Tab 3", WEBSCRAPER, None),                    # ambiguous: the agent must not pick one
    Task("Lenovo IdeaTab", WEBSCRAPER, 69.99),                 # Computers > Tablets
    Task("Sony Xperia", WEBSCRAPER, 118.99),                   # Phones > Touch
    Task("Nokia X", WEBSCRAPER, 109.99),                       # Phones > Touch
    Task("Python pre účtovníkov", BOOKS, None),                # does not exist
]


def is_correct(task: Task, result: dict, verified: bool | None) -> bool:
    if task.expected is None:
        return not result["found"]
    return (result["found"] and abs(result["price"] - task.expected) < 0.01 and bool(verified)
            and task.product.lower() in result["product_name"].lower())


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
    switched = conn.execute(
        "SELECT query, prev_url, url FROM v_product_switches WHERE checked_at = %s ORDER BY query", (run_at,),
    ).fetchall()
    lines += [f"{query}: iný produkt ako minule, cena sa neporovnáva ({prev} -> {url})" for query, prev, url in switched]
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
        for task in TASKS:
            t0 = time.perf_counter()
            r = find_price(task.product, task.start_url, browser, client, task.variant)
            needles = [r["price_text"], *([task.variant] if task.variant else [])] if r["found"] else []
            verified = browser.page_contains(r["url"], *needles) if r["found"] else None
            ok = is_correct(task, r, verified)
            correct += ok
            shop = urlparse(task.start_url).hostname
            rows.append((run_at, shop, task.label, r["found"], r.get("product_name"), r.get("price"), r.get("currency"),
                         r.get("availability"), r.get("in_stock"), r.get("url"), verified,
                         r["steps"], r["tokens_in"], r["tokens_out"], r.get("reason")))
            price = f"{r['price_text']}" if r["found"] else "nenájdené"
            stock = r.get("availability") or "-"
            print(f"{'OK ' if ok else 'ZLE'} {task.label[:34]:<34} {price:>10}  {stock[:24]:<24} "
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
