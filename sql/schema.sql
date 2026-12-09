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
