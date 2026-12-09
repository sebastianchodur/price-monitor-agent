"""
Playwright basics: controlling a browser from Python.

Runs against books.toscrape.com, a sandbox shop built for practising scraping.
Covers the actions the price agent will need: reading elements with CSS
selectors, opening a product detail, navigating by link text, pagination,
screenshots, listing categories, finding the cheapest product in a category
and parsing the stock count.

Run:
  uv run learning/learn_playwright.py            # visible browser, slowed down
  uv run learning/learn_playwright.py --headless # no window, fast
"""

import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "https://books.toscrape.com/"
HEADLESS = "--headless" in sys.argv

with sync_playwright() as p:
    browser = p.chromium.launch(headless=HEADLESS, slow_mo=0 if HEADLESS else 400)
    page = browser.new_page()

    # 1) Open the page and read elements with CSS selectors
    page.goto(BASE)
    print("Titulok stránky:", page.title())
    cards = page.locator("article.product_pod")
    print(f"Kníh na prvej strane: {cards.count()}\n")
    for i in range(5):
        card = cards.nth(i)
        title = card.locator("h3 a").get_attribute("title")      # full title is in the title attribute
        price = card.locator("p.price_color").inner_text()
        stock = card.locator("p.availability").inner_text().strip()
        print(f"  {title[:45]:<45} {price:>8}  {stock}")

    # 2) Click through to the product detail and read its table
    cards.first.locator("h3 a").click()
    page.wait_for_load_state()
    print("\nDetail:", page.locator("div.product_main h1").inner_text())
    rows = page.locator("table.table-striped tr")
    for i in range(rows.count()):
        print("  ", rows.nth(i).locator("th").inner_text(), "=", rows.nth(i).locator("td").inner_text())

    # 3) Navigate by link text (this is how the agent will click later)
    page.goto(BASE)
    page.get_by_role("link", name="Mystery").click()
    print("\nKategória:", page.locator("div.page-header h1").inner_text())

    # 4) Pagination: follow "next" while it exists
    total, pages = 0, 0
    while True:
        pages += 1
        total += page.locator("article.product_pod").count()
        next_link = page.locator("li.next a")
        if next_link.count() == 0:
            break
        next_link.click()
    print(f"Kníh v kategórii Mystery: {total} (strán: {pages})")

    # 5) Screenshot, useful for debugging the agent
    Path("docs").mkdir(exist_ok=True)
    page.wait_for_load_state("networkidle")  # wait for the cover images
    page.screenshot(path="docs/mystery.png", full_page=True)
    print("Screenshot uložený do docs/mystery.png")

    # 6) All categories from the sidebar
    page.goto(BASE)
    categories = page.locator("div.side_categories ul li ul li a")
    names = [categories.nth(i).inner_text().strip() for i in range(categories.count())]
    print(f"\nKategórií: {len(names)}")
    print("  " + ", ".join(names))

    # 7) Cheapest book in the Travel category (prices are text like "£45.17")
    page.get_by_role("link", name="Travel").click()
    books = page.locator("article.product_pod")
    cheapest_title, cheapest_price = None, None
    for i in range(books.count()):
        title = books.nth(i).locator("h3 a").get_attribute("title")
        price = float(books.nth(i).locator("p.price_color").inner_text()[1:])
        if cheapest_price is None or price < cheapest_price:
            cheapest_title, cheapest_price = title, price
    print(f"\nNajlacnejšia v Travel: {cheapest_title} za £{cheapest_price}")

    # 8) Stock count from "In stock (22 available)" on the first product's detail
    page.goto(BASE)
    page.locator("article.product_pod h3 a").first.click()
    availability = page.locator("p.instock.availability").inner_text().strip()
    pieces = int(re.search(r"\d+", availability).group())
    print(f"\nSkladom: {pieces} ks  (text na stránke: '{availability}')")

    browser.close()  # always last: nothing can use the browser after this
