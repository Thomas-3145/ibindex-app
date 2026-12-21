"""What a scrape stores: foreign quotes in SEK, and a snapshot without ibindex weights."""

from typing import Any
from unittest.mock import MagicMock

import pytest

import scraper.main as scraper
from shared.models import ProductResponse


def _product(ticker: str, price: float) -> ProductResponse:
    return ProductResponse(
        product=ticker,
        productName=ticker,
        price=price,
        previousPrice=price,
        priceChange=1.7,
        netAssetValue=price * 2,
        netAssetValueCalculated=price * 2,
        netAssetValueRebatePremium=50.0,
        netAssetValueCalculatedRebatePremium=50.0,
    )


def test_foreign_amounts_are_converted_but_percentages_are_not(fake_yf: dict[str, Any]) -> None:
    fake_yf["quotes"]["EURSEK=X"] = {"last_price": 11.0}
    bure = _product("BURE", 200.0)

    converted = scraper.convert_prices_to_sek([bure, _product("SON", 2.0)])

    assert converted[0] == bure
    son = converted[1]
    assert (son.price, son.previous_price, son.nav, son.nav_calculated) == (22.0, 22.0, 44.0, 44.0)
    assert (son.price_change, son.nav_rebate_premium) == (1.7, 50.0)


@pytest.mark.parametrize("quote", [{}, {"last_price": float("nan")}, {"last_price": 0.0}])
def test_company_without_a_usable_rate_is_dropped(
    fake_yf: dict[str, Any], quote: dict[str, float]
) -> None:
    fake_yf["quotes"]["EURSEK=X"] = quote

    converted = scraper.convert_prices_to_sek([_product("BURE", 200.0), _product("SON", 2.0)])

    assert [p.ticker for p in converted] == ["BURE"]


@pytest.fixture
def executemany(fake_yf: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> Any:
    """Stub every source and the database; returns the mock that receives the rows."""
    fake_yf["quotes"].update(
        {
            "EURSEK=X": {"last_price": 11.0},
            "SON.LS": {"market_cap": 1e9, "currency": "EUR"},
        }
    )
    connection = MagicMock()
    cursor = connection.return_value.__enter__.return_value.cursor.return_value
    monkeypatch.setattr(scraper, "init_db", lambda: None)
    monkeypatch.setattr(scraper, "get_connection", connection)
    monkeypatch.setattr(scraper, "fetch_products", lambda: [_product("SON", 2.0)])
    monkeypatch.setattr(scraper, "fetch_weights", dict)
    monkeypatch.setattr(scraper, "fetch_holdings", lambda ticker: [])
    return cursor.__enter__.return_value.executemany


def _snapshot_rows(executemany: Any) -> list[tuple[Any, ...]]:
    return next(c.args[1] for c in executemany.call_args_list if "INTO snapshots" in c.args[0])


def test_scrape_stores_the_converted_price(executemany: Any) -> None:
    scraper.main()

    assert _snapshot_rows(executemany)[0][1:3] == ("SON", 22.0)


def test_scrape_survives_missing_ibindex_weights(
    executemany: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scraper, "fetch_weights", MagicMock(side_effect=RuntimeError("503")))

    scraper.main()

    row = _snapshot_rows(executemany)[0]
    assert row[9] is None  # weight
    assert row[10] == pytest.approx(100.0)  # market_cap_weight
