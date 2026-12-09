# Price Monitor Agent

A browser agent that finds product prices and availability in online shops, stores them in PostgreSQL, runs every day on its own and sends a notification when a price changes. Playwright controls the browser; Claude decides through tool use which page to open next.

The agent is not told where a product is. It reads the page, guesses the likely category, follows pagination if needed, opens the product detail and reports the price. A product that does not exist should be reported as not found, not guessed.

Tested on two sandbox shops built for practising scraping, so no real shop's terms are broken: [books.toscrape.com](https://books.toscrape.com/) (prices in GBP, stock counts) and the [webscraper.io e-commerce test site](https://webscraper.io/test-sites/e-commerce/allinone) (prices in USD, no stock information).

## How it works

```mermaid
flowchart LR
    S[launchd, daily 9:00] --> M[monitor.py]
    M -->|database reachable?| DB[(PostgreSQL<br>price_checks)]
    M -->|for each product| A[agent.py<br>Claude tool use]
    A -->|open_url| B[browser_tools.py<br>Playwright]
    B -->|page text + links| A
    A -->|report_price / not_found| M
    M -->|re-open product page,<br>is the price there?| B
    M -->|insert results| DB
    DB -->|v_price_changes| N[macOS notification<br>on price change]
```

- `browser_tools.py`: opens a URL (only the two allowed test shops) and returns the page text and a list of links for the model.
- `agent.py`: the tool-use loop. Tools: `open_url`, `report_price`, `not_found`. At most 15 model calls per product. Only the newest page is kept in full; older pages are reduced to their URL.
- `monitor.py`: checks the database first (if it is down, the model is never called), runs all products, re-opens each product page to verify the reported price, compares it with the known correct price, writes the results and reports changes.
- `sql/schema.sql`: table `price_checks` (every run adds rows, so it keeps the price history) and two views:
  - `v_price_changes` compares each check with the previous one of the same product using `LAG()`, and lists price or availability changes with the change in %.
  - `v_latest_prices` holds the latest verified price of every product (`DISTINCT ON`).
- `scripts/install_schedule.sh`: registers a macOS launchd job that runs `monitor.py` every day at 9:00 and writes to `logs/monitor.log`. If the Mac is asleep at 9:00, the job runs after wake-up.

The results go into the PostgreSQL database of [invoice-data-pipeline](https://github.com/sebastianchodur/invoice-data-pipeline), next to the purchase invoices.

## Results

`monitor.py` runs the agent on 9 products whose correct prices were read from the shops by hand: 4 books (one on the home page, two on page 2 of a category, one in another category), 4 tablets and phones, and one product that does not exist. A result counts as correct only if the name matches, the price matches and the price is found again on the reported product page.

| Run | Correct | Avg. model calls | Time | Input / output tokens |
|---|---|---|---|---|
| 1 | 9 / 9 | 3.6 | 65 s | 133,582 / 8,813 |
| 2 | 9 / 9 | 4.9 | 106 s | 242,360 / 14,933 |
| 3 | 9 / 9 | 3.6 | 64 s | 127,509 / 7,887 |
| 4 (started by launchd) | 9 / 9 | 3.6 | 64 s | 129,374 / 8,403 |

Model: Claude Haiku 5.5. The number of steps varies between runs because the model chooses its own path.

The prices in the test shops do not change, so the alert was tested with one artificial earlier price (Sharp Objects at GBP 44.00, removed afterwards). The next run reported `Sharp Objects: 44.00 -> 47.82 GBP (+8.7 %)` and sent the notification.

### What the first version got wrong

The first version scored 6 / 9 and used 1,188,444 input tokens:

- It paged through the whole catalogue (50 pages) instead of opening the likely category, and ran out of steps on two books. Fixed in the system prompt: guess the category first, never walk the whole catalogue.
- For "Lenovo IdeaTab" it reported a different product, "IdeaTab A8-50". Fixed in the prompt (a similar name is not the same product) and in the check (the name must match).
- Every model call resent all pages seen so far. Now only the newest page is kept in full, which cut input tokens about 9x. The model's thinking blocks are dropped at the same time, because the API rejects them once the text before them has changed.

## Running it

```bash
uv sync
uv run playwright install chromium
cp .env.example .env        # Anthropic API key and the invoice-data-pipeline DB credentials
# start the database in invoice-data-pipeline: docker compose up -d

uv run agent.py "Sharp Objects" https://books.toscrape.com/    # one search, prints the agent's path
uv run monitor.py                                              # all 9 products -> price_checks

scripts/install_schedule.sh      # run every day at 9:00 (macOS)
scripts/uninstall_schedule.sh    # stop it
```

Useful queries:

```sql
SELECT * FROM v_latest_prices;
SELECT * FROM v_price_changes ORDER BY checked_at DESC;
```

## Playwright groundwork

`learning/learn_playwright.py` covers the browser basics the agent builds on: CSS selectors, product detail, navigation by link text, pagination, screenshots, listing all 50 categories, the cheapest book in a category and parsing the stock count.

![Mystery category](docs/mystery.png)

## Stack

Python 3.13, uv, Playwright, Anthropic API (Claude Haiku 5.5, tool use), PostgreSQL 17, macOS launchd.
