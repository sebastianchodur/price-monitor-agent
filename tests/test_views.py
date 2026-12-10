"""
SQL views on a temporary schema that is rolled back, so the real price history
is not touched. Skipped when the database is not running.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
import pytest

from monitor import connect, report_changes

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def db():
    try:
        conn = connect()
    except psycopg.OperationalError:
        pytest.skip("databáza nebeží")
    with conn, conn.transaction(force_rollback=True):
        conn.execute("CREATE SCHEMA test_price_monitor")
        conn.execute("SET LOCAL search_path TO test_price_monitor")
        conn.execute(Path("sql/schema.sql").read_text(encoding="utf-8"))
        yield conn


def add(db, day, price, url="/18", query="Tablet", in_stock=None, verified=True):
    at = T0 + timedelta(days=day)
    db.execute("""INSERT INTO price_checks (checked_at, shop, query, found, price, currency, in_stock, url,
                  price_verified, steps, tokens_in, tokens_out) VALUES (%s,'s',%s,true,%s,'USD',%s,%s,%s,1,1,1)""",
               (at, query, price, in_stock, url, verified))
    return at


def test_price_change_on_the_same_page(db):
    add(db, 0, 100)
    assert report_changes(db, add(db, 1, 110)) == ["Tablet: 100.00 -> 110.00 USD (+10.0 %)"]


def test_same_name_on_another_page_is_not_a_price_change(db):
    add(db, 0, 97.99, "/18")
    lines = report_changes(db, add(db, 1, 107.99, "/22"))
    assert len(lines) == 1 and "iný produkt" in lines[0]
    lines = report_changes(db, add(db, 2, 97.99, "/18"))       # and back again
    assert len(lines) == 1 and "iný produkt" in lines[0]


def test_unverified_price_is_ignored(db):
    add(db, 0, 100)
    assert report_changes(db, add(db, 1, 5, verified=False)) == []


def test_availability_change(db):
    add(db, 0, 100, in_stock=True)
    assert report_changes(db, add(db, 1, 100, in_stock=False)) == ["Tablet: vypredané"]


def test_latest_price_per_page(db):
    add(db, 0, 97.99, "/18")
    add(db, 1, 99.99, "/18")
    add(db, 1, 107.99, "/22")
    assert [float(p) for p, in db.execute("SELECT price FROM v_latest_prices ORDER BY url")] == [99.99, 107.99]
