"""
Browser tools the agent can call: open a URL and read what is on the page.

The page is returned to the model as plain text plus a numbered list of links,
so the model can decide where to go next. Only allow-listed test shops can be
opened.
"""

from urllib.parse import urljoin, urlparse

from playwright.sync_api import sync_playwright

ALLOWED_HOSTS = {"books.toscrape.com", "webscraper.io"}
MAX_TEXT = 3000    # characters of page text sent to the model
MAX_LINKS = 80


class Browser:
    def __init__(self, headless: bool = True):
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=headless)
        self.page = self._browser.new_page()
        self.links_seen: dict[str, set[str]] = {}    # link text -> addresses, for the duplicate name check

    def close(self):
        self._browser.close()
        self._pw.stop()

    def open(self, url: str) -> str:
        host = urlparse(url).hostname or ""
        if host not in ALLOWED_HOSTS:
            return f"Chyba: {host} nie je povolená stránka. Povolené: {', '.join(sorted(ALLOWED_HOSTS))}."
        try:
            self.page.goto(url, wait_until="domcontentloaded", timeout=20000)
        except Exception as e:
            return f"Chyba pri otváraní {url}: {e}"
        return self.read()

    def read(self) -> str:
        text = self.page.locator("body").inner_text()
        text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
        links, seen = [], set()
        for a in self.page.locator("a[href]").all():
            href = urljoin(self.page.url, a.get_attribute("href") or "")
            label = (a.get_attribute("title") or a.inner_text() or "").strip()
            if not label or href in seen or urlparse(href).hostname not in ALLOWED_HOSTS:
                continue
            seen.add(href)
            self.links_seen.setdefault(label.lower(), set()).add(href.split("#")[0])
            links.append(f"- {label[:80]} -> {href}")
            if len(links) >= MAX_LINKS:
                break
        return (
            f"URL: {self.page.url}\nTitulok: {self.page.title()}\n\n"
            f"TEXT STRÁNKY:\n{text[:MAX_TEXT]}\n\nODKAZY:\n" + "\n".join(links)
        )

    def page_contains(self, url: str, *needles: str) -> bool:
        """Used to double-check the agent: are the reported price and the variant really on that page?"""
        if urlparse(url).hostname not in ALLOWED_HOSTS:
            return False
        try:
            self.page.goto(url, wait_until="domcontentloaded", timeout=20000)
            text = self.page.locator("body").inner_text()
            return all(n in text for n in needles)
        except Exception:
            return False
