# Price Monitor Agent

A browser agent that finds and tracks product prices. Playwright controls a real browser; Claude decides through tool use which page to open, what to read and where to click.

Work in progress. So far the repository contains the Playwright groundwork the agent will build on.

## Planned design

- Tools for the model: open a page, read its text, click a link by its text.
- Claude (tool use, the same loop as in [invoice-data-pipeline](https://github.com/sebastianchodur/invoice-data-pipeline)) decides how to reach the price.
- Results stored in PostgreSQL.
- A custom agent instead of a ready-made library, so every step is visible and explainable.

Tested on [books.toscrape.com](https://books.toscrape.com/), a sandbox shop built for practising scraping, so no real shop's terms are broken. Prices there are in GBP.

## Playwright groundwork

`learning/learn_playwright.py` covers the browser actions the agent needs:

1. reading product name, price and availability with CSS selectors
2. opening a product detail and reading its parameter table
3. navigating by link text (how the agent will click)
4. pagination through "next" (Mystery category: 32 books on 2 pages)
5. screenshots
6. listing all 50 categories
7. finding the cheapest book in a category (Travel: GBP 23.21)
8. parsing the stock count from "In stock (22 available)"

![Mystery category](docs/mystery.png)

## Running it

```bash
uv sync
uv run playwright install chromium
uv run learning/learn_playwright.py             # visible browser
uv run learning/learn_playwright.py --headless  # no window
```

## Stack

Python 3.13, uv, Playwright, Anthropic API (Claude), PostgreSQL.
