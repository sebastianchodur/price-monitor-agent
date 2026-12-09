# Price Monitor Agent

A browser agent that finds product prices and availability in online shops and stores them in PostgreSQL. Playwright controls the browser; Claude decides through tool use which page to open next.

The agent is not told where a product is. It reads the page, guesses the likely category, follows pagination if needed, opens the product detail and reports the price. A product that does not exist should be reported as not found, not guessed.

Tested on two sandbox shops built for practising scraping, so no real shop's terms are broken: [books.toscrape.com](https://books.toscrape.com/) (prices in GBP, stock counts) and the [webscraper.io e-commerce test site](https://webscraper.io/test-sites/e-commerce/allinone) (prices in USD, no stock information).

## Results

`monitor.py` runs the agent on 9 products whose correct prices were read from the shops by hand: 4 books (one on the home page, two on page 2 of a category, one in another category), 4 tablets and phones, and one product that does not exist. A result counts as correct only if the name matches, the price matches and the price is found again on the reported product page.

| Run | Correct | Avg. model calls | Time | Input / output tokens |
|---|---|---|---|---|
| 1 | 9 / 9 | 3.6 | 65 s | 133,582 / 8,813 |
| 2 | 9 / 9 | 4.9 | 106 s | 242,360 / 14,933 |

Model: Claude Haiku 5.5. The number of steps varies between runs because the model chooses its own path.

### What the first version got wrong

The first version scored 6 / 9 and used 1,188,444 input tokens:

- It paged through the whole catalogue (50 pages) instead of opening the likely category, and ran out of steps on two books. Fixed in the system prompt: guess the category first, never walk the whole catalogue.
- For "Lenovo IdeaTab" it reported a different product, "IdeaTab A8-50". Fixed in the prompt (a similar name is not the same product) and in the check (the name must match).
- Every model call resent all pages seen so far. Now only the newest page is kept in full and older ones are reduced to their URL, which cut input tokens about 9x.

## How it works

```
task "find X" -> Claude -> open_url -> Playwright reads page text + links -> Claude -> ... -> report_price
                                                                                              |
                         re-open the product page, is the price really there? <---------------+
                                                                                              |
                                                       PostgreSQL table price_checks <--------+
```

- `browser_tools.py`: opens a URL (only the two allowed test shops) and returns the page text and a list of links for the model.
- `agent.py`: the tool-use loop. Tools: `open_url`, `report_price`, `not_found`. At most 15 model calls per product.
- `monitor.py`: runs all tasks, double-checks each reported price on the product page, compares it with the known correct price and writes every result to `price_checks`.
- `sql/schema.sql`: the `price_checks` table. Every run adds rows, so the table keeps the price history.

The results go into the PostgreSQL database of [invoice-data-pipeline](https://github.com/sebastianchodur/invoice-data-pipeline), next to the purchase invoices.

## Running it

```bash
uv sync
uv run playwright install chromium
cp .env.example .env        # Anthropic API key and the invoice-data-pipeline DB credentials
# start the database in invoice-data-pipeline: docker compose up -d
uv run agent.py "Sharp Objects" https://books.toscrape.com/    # one search, prints the agent's path
uv run monitor.py                                              # all 9 products -> price_checks
```

## Playwright groundwork

`learning/learn_playwright.py` covers the browser basics the agent builds on: CSS selectors, product detail, navigation by link text, pagination, screenshots, listing all 50 categories, the cheapest book in a category and parsing the stock count.

![Mystery category](docs/mystery.png)

## Stack

Python 3.13, uv, Playwright, Anthropic API (Claude Haiku 5.5, tool use), PostgreSQL 17.
