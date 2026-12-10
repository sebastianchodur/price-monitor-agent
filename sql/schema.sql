-- Price checks written by the agent into the invoice-data-pipeline database.
-- Every run adds rows, so the table keeps the price history.
CREATE TABLE IF NOT EXISTS price_checks (
    id              SERIAL PRIMARY KEY,
    checked_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    shop            TEXT NOT NULL,
    query           TEXT NOT NULL,          -- what the agent was asked to find
    found           BOOLEAN NOT NULL,
    product_name    TEXT,
    price           NUMERIC(12,2),
    currency        CHAR(3),
    availability    TEXT,
    in_stock        BOOLEAN,
    url             TEXT,
    price_verified  BOOLEAN,                -- reported price re-checked on the product page
    steps           INT NOT NULL,           -- model calls the agent needed
    tokens_in       INT NOT NULL,
    tokens_out      INT NOT NULL,
    note            TEXT
);

CREATE INDEX IF NOT EXISTS price_checks_query_time ON price_checks (query, checked_at);

-- Every check compared with the previous successful check of the same product page.
-- LAG() looks one row back within each page, ordered by time. The page (url) identifies
-- the product: a shop can sell two products with the same name at different prices.
CREATE OR REPLACE VIEW v_price_changes AS
WITH ordered AS (
    SELECT
        query, shop, checked_at, price, currency, in_stock, availability,
        LAG(price)    OVER w AS prev_price,
        LAG(in_stock) OVER w AS prev_in_stock,
        LAG(checked_at) OVER w AS prev_checked_at
    FROM price_checks
    WHERE found AND price_verified
    WINDOW w AS (PARTITION BY url ORDER BY checked_at)
)
SELECT
    query, shop, prev_checked_at, checked_at, currency,
    prev_price, price,
    price - prev_price                                  AS change,
    ROUND(100 * (price - prev_price) / prev_price, 1)   AS change_pct,
    prev_in_stock, in_stock
FROM ordered
WHERE prev_price IS NOT NULL
  AND (price <> prev_price OR in_stock IS DISTINCT FROM prev_in_stock);

-- Checks where the same search ended on a different page than last time.
CREATE OR REPLACE VIEW v_product_switches AS
WITH ordered AS (
    SELECT query, checked_at, url, LAG(url) OVER (PARTITION BY query ORDER BY checked_at) AS prev_url
    FROM price_checks
    WHERE found AND price_verified
)
SELECT query, checked_at, prev_url, url FROM ordered WHERE url <> prev_url;

-- Latest known price of every product page.
CREATE OR REPLACE VIEW v_latest_prices AS
SELECT DISTINCT ON (url)
    query, shop, product_name, price, currency, availability, in_stock, checked_at, url
FROM price_checks
WHERE found AND price_verified
ORDER BY url, checked_at DESC;
