"""
Price agent: Claude navigates a shop with browser tools until it finds a product.

The model gets three tools: open_url (open a page and read it), report_price
(final answer) and not_found. It decides on its own which category or page to
open, the same tool-use loop as in invoice-data-pipeline/learning/learn_03.

Run one search:  uv run agent.py "Sharp Objects" https://books.toscrape.com/
"""

import os
import sys

import anthropic
from dotenv import load_dotenv

from browser_tools import Browser

load_dotenv()
MODEL = os.getenv("LLM_MODEL", "claude-haiku-5-5")
MAX_STEPS = 15

SYSTEM = (
    "Si agent, ktorý v e-shope hľadá konkrétny produkt a zisťuje jeho cenu a dostupnosť. "
    "Stránky otváraj nástrojom open_url, len URL z ponúknutých odkazov. "
    "Postup: najprv odhadni, do ktorej kategórie produkt patrí (napr. cestopis -> Travel, detektívka -> Mystery, "
    "tablet -> Tablets), a otvor ju. Ak tam nie je, skús stránkovanie (next) a potom ďalšiu pravdepodobnú kategóriu. "
    "Celý katalóg stranu po strane neprechádzaj. "
    "Hlás len produkt, ktorého názov zodpovedá hľadanému; podobný produkt s iným názvom nie je ten istý. "
    "Obchod môže mať viac produktov s rovnakým názvom, ktoré sa líšia popisom (farba, veľkosť). "
    "Ak zadanie uvádza variant, vyber produkt, ktorého popis ho obsahuje; ponuka farieb na výber nie je popis. "
    "Cenu a dostupnosť ber z detailu produktu. Keď produkt nájdeš, zavolaj report_price. "
    "Ak ho nenájdeš ani v 2 až 3 najpravdepodobnejších kategóriách, zavolaj not_found. "
    "Nič si nevymýšľaj: cenu prepíš presne tak, ako je na stránke."
)

TOOLS = [
    {
        "name": "open_url",
        "description": "Otvorí stránku a vráti jej text a zoznam odkazov.",
        "input_schema": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
        },
    },
    {
        "name": "report_price",
        "description": "Záverečná odpoveď: nájdený produkt, jeho cena a dostupnosť.",
        "input_schema": {
            "type": "object",
            "properties": {
                "product_name": {"type": "string", "description": "názov presne ako na stránke"},
                "price_text": {"type": "string", "description": "cena presne ako na stránke, napr. £47.82 alebo $69.99"},
                "price": {"type": "number"},
                "currency": {"type": "string", "description": "GBP, USD..."},
                "availability": {"type": ["string", "null"], "description": "text dostupnosti, null ak ho stránka neuvádza"},
                "in_stock": {"type": ["boolean", "null"]},
                "url": {"type": "string", "description": "URL detailu produktu"},
            },
            "required": ["product_name", "price_text", "price", "currency", "availability", "in_stock", "url"],
        },
    },
    {
        "name": "not_found",
        "description": "Produkt sa nepodarilo nájsť alebo sa nedá jednoznačne určiť.",
        "input_schema": {
            "type": "object",
            "properties": {"reason": {"type": "string"}},
            "required": ["reason"],
        },
    },
]


def forget_old_pages(messages: list) -> None:
    """Only the newest page stays in full; older ones are replaced by their URL.

    Without this every model call would resend all pages seen so far and the
    input tokens would grow with each step. Thinking blocks are dropped too:
    the API rejects them once the text before them has changed.
    """
    for msg in messages[:-1]:
        if msg["role"] == "assistant":
            msg["content"] = [b for b in msg["content"] if b.type not in ("thinking", "redacted_thinking")]
            continue
        if isinstance(msg["content"], str):
            if "TEXT STRÁNKY:" in msg["content"]:
                msg["content"] = msg["content"].split("URL:", 1)[0] + "[úvodná stránka už spracovaná]"
            continue
        for part in msg["content"]:
            if part.get("type") == "tool_result" and "TEXT STRÁNKY:" in part["content"]:
                url = part["content"].splitlines()[0]
                part["content"] = f"{url}\n[stránka už spracovaná]"


def same_name(links_seen: dict[str, set[str]], *names: str) -> list[str]:
    """Addresses of different products sharing the name, or an empty list if the name is unique."""
    for name in names:
        urls = links_seen.get(name.strip().lower(), set())
        if len(urls) > 1:
            return sorted(urls)
    return []


def find_price(product: str, start_url: str, browser: Browser, client: anthropic.Anthropic,
               variant: str | None = None) -> dict:
    wanted = f"„{product}“" + (f", variant s popisom „{variant}“," if variant else "")
    browser.links_seen.clear()
    messages = [{
        "role": "user",
        "content": f"Nájdi produkt {wanted} v e-shope a zisti jeho cenu a dostupnosť.\n\n" + browser.open(start_url),
    }]
    tokens_in = tokens_out = 0
    pages = [start_url]

    for step in range(1, MAX_STEPS + 1):
        forget_old_pages(messages)
        response = client.messages.create(
            model=MODEL, max_tokens=2000, system=SYSTEM, tools=TOOLS, messages=messages,
        )
        tokens_in += response.usage.input_tokens
        tokens_out += response.usage.output_tokens
        messages.append({"role": "assistant", "content": response.content})

        calls = [b for b in response.content if b.type == "tool_use"]
        if not calls:
            return {"found": False, "reason": "model skončil bez nástroja", "steps": step,
                    "pages": pages, "tokens_in": tokens_in, "tokens_out": tokens_out}

        results = []
        for call in calls:
            if call.name == "report_price":
                # decided in code: told only in the prompt, the model picked one of the products anyway
                duplicates = [] if variant else same_name(browser.links_seen, product, call.input["product_name"])
                if duplicates:
                    return {"found": False, "reason": "nejednoznačné, rovnaký názov majú: " + ", ".join(duplicates),
                            "steps": step, "pages": pages, "tokens_in": tokens_in, "tokens_out": tokens_out}
                return {"found": True, **call.input, "steps": step, "pages": pages,
                        "tokens_in": tokens_in, "tokens_out": tokens_out}
            if call.name == "not_found":
                return {"found": False, "reason": call.input["reason"], "steps": step, "pages": pages,
                        "tokens_in": tokens_in, "tokens_out": tokens_out}
            pages.append(call.input["url"])
            results.append({"type": "tool_result", "tool_use_id": call.id, "content": browser.open(call.input["url"])})
        messages.append({"role": "user", "content": results})

    return {"found": False, "reason": f"limit {MAX_STEPS} krokov", "steps": MAX_STEPS,
            "pages": pages, "tokens_in": tokens_in, "tokens_out": tokens_out}


if __name__ == "__main__":
    product = sys.argv[1] if len(sys.argv) > 1 else "Sharp Objects"
    start = sys.argv[2] if len(sys.argv) > 2 else "https://books.toscrape.com/"
    browser = Browser(headless="--show" not in sys.argv)
    try:
        result = find_price(product, start, browser, anthropic.Anthropic())
    finally:
        browser.close()
    print("Cesta agenta:")
    for u in result["pages"]:
        print("  ", u)
    print({k: v for k, v in result.items() if k != "pages"})
