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
    M -->|re-open product page,<br>are the price and variant there?| B
    M -->|insert results| DB
    DB -->|v_price_changes| N[macOS notification<br>on price change]
```

- `browser_tools.py`: opens a URL (only the two allowed test shops) and returns the page text and a list of links for the model.
- `agent.py`: the tool-use loop. Tools: `open_url`, `report_price`, `not_found`. At most 15 model calls per product. Only the newest page is kept in full; older pages are reduced to their URL. If the agent has seen two products with the same name and the task does not say which variant to find, the code rejects the result as ambiguous.
- `monitor.py`: checks the database first (if it is down, the model is never called), runs all products, re-opens each product page to verify the reported price and variant, compares it with the known correct price, writes the results and reports changes.
- `sql/schema.sql`: table `price_checks` (every run adds rows, so it keeps the price history) and three views:
  - `v_price_changes` compares each check with the previous one of the same product page (URL) using `LAG()`, and lists price or availability changes with the change in %.
  - `v_product_switches` lists searches that ended on a different page than last time. They are reported as a different product, not as a price change.
  - `v_latest_prices` holds the latest verified price of every product page (`DISTINCT ON`).
- `tests/`: 10 tests of the agent loop, allowed domains, duplicate names and SQL views. They use no LLM calls; the SQL tests need the running database and roll everything back.
- `scripts/install_schedule.sh`: registers a macOS launchd job that runs `monitor.py` every day at 9:00 and writes to `logs/monitor.log`. If the Mac is asleep at 9:00, the job runs after wake-up.

The results go into the PostgreSQL database of [invoice-data-pipeline](https://github.com/sebastianchodur/invoice-data-pipeline), next to the purchase invoices.

## Results

`monitor.py` runs the agent on 11 tasks whose correct results were read from the shops by hand: 4 books (one on the home page, two on page 2 of a category, one in another category), 3 tablets and phones, two tablets with the same name told apart by variant, the same name without a variant (the agent must not pick one) and one product that does not exist. A price counts as correct only if the name matches, the price matches, and the price and variant are found again on the reported product page.

| Version | Run | Correct | Avg. model calls | Time | Input / output tokens |
|---|---|---|---|---|---|
| Current | 1 | 11 / 11 | 3.7 | 90 s | 176,812 / 11,740 |
| Current | 2 | 11 / 11 | 3.5 | 76 s | 157,257 / 9,678 |
| Current | 3 | 11 / 11 | 3.5 | 78 s | 152,831 / 10,308 |

Model: Claude Haiku 5.5. The number of steps varies between runs because the model chooses its own path, for example for "The Silkworm":

```
https://books.toscrape.com/
https://books.toscrape.com/catalogue/category/books/mystery_3/index.html
https://books.toscrape.com/catalogue/category/books/mystery_3/page-2.html
https://books.toscrape.com/catalogue/the-silkworm-cormoran-strike-2_280/index.html
-> £23.05, In stock (3 available)
```

The prices in the test shops do not change, so the alert was tested with one artificial earlier price (Sharp Objects at GBP 44.00, removed afterwards). The next run reported `Sharp Objects: 44.00 -> 47.82 GBP (+8.7 %)` and sent the notification.

### What the first version got wrong

The first version scored 6 / 9 and used 1,188,444 input tokens:

- It paged through the whole catalogue (50 pages) instead of opening the likely category, and ran out of steps on two books. Fixed in the system prompt: guess the category first, never walk the whole catalogue.
- For "Lenovo IdeaTab" it reported a different product, "IdeaTab A8-50". Fixed in the prompt (a similar name is not the same product) and in the check (the name must match).
- Every model call resent all pages seen so far. Now only the newest page is kept in full, which cut input tokens about 9x. The model's thinking blocks are dropped at the same time, because the API rejects them once the text before them has changed.

### Two products with the same name

The previous version had 9 tasks and scored 9 / 9 in four runs, then 8 / 9 in a fifth. The shop sells two tablets called "Galaxy Tab 3", white for $97.99 and yellow for $107.99, and this time the agent picked the other one. Both checks passed, because the name and the price really were on that page, and the monitor reported a price increase that never happened.

- A task can now name a variant, which must also be on the reported page.
- Prices are compared by product page, not by the searched name.
- Without a variant the result must be "ambiguous". Asking for this in the prompt was not enough: the model still picked the white tablet in 3 of 3 runs (10 / 11). The check is now in code, which compares the links the agent has seen.

The code can only notice a duplicate if both products were among the links on the pages the agent opened.

## Running it

```bash
uv sync
uv run playwright install chromium
cp .env.example .env        # Anthropic API key and the invoice-data-pipeline DB credentials
# start the database in invoice-data-pipeline: docker compose up -d

uv run pytest
uv run agent.py "Sharp Objects" https://books.toscrape.com/    # one search, prints the agent's path
uv run monitor.py                                              # all 11 tasks -> price_checks

scripts/install_schedule.sh      # run every day at 9:00 (macOS)
scripts/uninstall_schedule.sh    # stop it
```

Useful queries:

```sql
SELECT * FROM v_latest_prices;
SELECT * FROM v_price_changes ORDER BY checked_at DESC;
```

## Project structure

```
agent.py            tool-use loop for one product
browser_tools.py    opens a page, returns its text and links
monitor.py          all tasks -> checks -> PostgreSQL -> notification
sql/schema.sql      price history table and views
tests/              10 tests without LLM calls
scripts/            install and remove the daily launchd job
learning/           Playwright basics
```

## Learning experiments

`learning/learn_playwright.py` covers the browser basics the agent builds on: CSS selectors, product detail, navigation by link text, pagination, screenshots, listing all 50 categories, the cheapest book in a category and parsing the stock count.

![Mystery category](docs/mystery.png)

## Stack

Python 3.13, uv, Playwright, Anthropic API (Claude Haiku 5.5, tool use), PostgreSQL 17, macOS launchd.

## Related projects

Part of a series of automation projects for a manufacturing company, all with fictional data or test websites:

- [invoice-data-pipeline](https://github.com/sebastianchodur/invoice-data-pipeline): reads PDF invoices with an LLM, validates them and loads them into PostgreSQL with a dashboard
- [policy-rag-assistant](https://github.com/sebastianchodur/policy-rag-assistant): answers questions about internal policies with citations (RAG)
- [lead-research-agents](https://github.com/sebastianchodur/lead-research-agents): three agents that read company websites and pick suitable customers
- [offer-generator](https://github.com/sebastianchodur/offer-generator): turns a customer's request into a priced offer that a salesperson approves
