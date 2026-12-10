"""The agent loop with a scripted model and a fake browser (no LLM calls, no internet)."""

from types import SimpleNamespace as NS

import agent
from browser_tools import Browser
from monitor import Task, is_correct

SHOP = "https://webscraper.io/test-sites/e-commerce/allinone"


class FakeBrowser:
    def __init__(self, links=None):
        self.links_seen, self._links = {}, links or {}

    def open(self, url):
        self.links_seen.update(self._links)
        return f"URL: {url}\nTitulok: x\n\nTEXT STRÁNKY:\nobsah {url}\n\nODKAZY:\n"


class FakeClient:
    """Returns the prepared tool calls one by one and remembers what it was sent."""

    def __init__(self, *calls):
        self.calls, self.sent = list(calls), []
        self.messages = self

    def create(self, messages, **_):
        self.sent.append(str(messages))
        name, args = self.calls.pop(0) if len(self.calls) > 1 else self.calls[0]
        return NS(content=[NS(type="thinking"), NS(type="tool_use", name=name, input=args, id="1")],
                  usage=NS(input_tokens=10, output_tokens=1))


def test_variant_is_in_the_task_and_old_pages_are_dropped():
    client = FakeClient(("open_url", {"url": f"{SHOP}/a"}), ("open_url", {"url": f"{SHOP}/b"}),
                        ("not_found", {"reason": "nič"}))
    result = agent.find_price("Galaxy Tab 3", SHOP, FakeBrowser(), client, "Android 4.2, White")
    assert result["found"] is False and result["steps"] == 3 and result["tokens_in"] == 30
    assert "Android 4.2, White" in client.sent[0]
    last = client.sent[-1]
    assert f"obsah {SHOP}/b" in last and f"obsah {SHOP}/a" not in last
    assert last.count("thinking") <= 1            # only the newest answer may keep its thinking block


def test_two_products_with_one_name_need_a_variant():
    links = {"galaxy tab 3": {f"{SHOP}/product/18", f"{SHOP}/product/22"}, "nokia x": {f"{SHOP}/product/4"}}
    report = {"product_name": "Galaxy Tab 3", "price": 97.99, "price_text": "$97.99", "url": f"{SHOP}/product/18"}
    run = lambda name, variant, answer: agent.find_price(
        name, SHOP, FakeBrowser(links), FakeClient(("report_price", answer)), variant)
    ambiguous = run("Galaxy Tab 3", None, report)
    assert ambiguous["found"] is False and "product/22" in ambiguous["reason"]
    assert run("Galaxy Tab 3", "Android 4.2, White", report)["found"] is True
    assert run("Nokia X", None, report | {"product_name": "Nokia X"})["found"] is True


def test_step_limit_stops_the_loop():
    client = FakeClient(("open_url", {"url": SHOP}))
    result = agent.find_price("X", SHOP, FakeBrowser(), client)
    assert result["found"] is False and result["steps"] == agent.MAX_STEPS == len(client.sent)


def test_other_domains_are_not_opened():
    browser = Browser.__new__(Browser)            # no real browser: the check comes before any navigation
    for url in ("https://example.com/", "https://webscraper.io.example.com/", "file:///etc/passwd"):
        assert "nie je povolená" in browser.open(url)
        assert browser.page_contains(url, "x") is False


def test_is_correct():
    task = Task("Galaxy Tab 3", SHOP, 97.99, "Android 4.2, White")
    good = {"found": True, "price": 97.99, "product_name": "Galaxy Tab 3"}
    assert is_correct(task, good, True)
    assert not is_correct(task, good, False)                        # variant or price not on the page
    assert not is_correct(task, good | {"price": 107.99}, True)
    assert not is_correct(task, good | {"product_name": "Galaxy Note"}, True)
    assert not is_correct(Task("Galaxy Tab 3", SHOP, None), good, True)   # ambiguous: nothing may be reported
    assert is_correct(Task("Galaxy Tab 3", SHOP, None), {"found": False}, None)
