"""The scraper's SQL and the app's reads, against a real PostgreSQL.

Writes to the database in TEST_DATABASE_URL, never to DATABASE_URL, so a
local run cannot add fake rows to real data. Skipped when it is not set.
"""

import os
from typing import Any

import pandas as pd
import pytest

import scraper.main as scraper
from shared.db import get_holdings, get_latest_run, get_share_classes, get_snapshots
from shared.models import HoldingResponse, ProductResponse

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL is not set"
)


def test_a_scrape_can_be_read_back_by_the_app(
    fake_yf: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    product = ProductResponse(
        product="INVE B",
        productName="Investor B",
        price=300.5,
        previousPrice=298.0,
        priceChange=0.8,
        netAssetValue=280.0,
        netAssetValueCalculated=285.0,
        netAssetValueRebatePremium=-7.3,
        netAssetValueCalculatedRebatePremium=-5.4,
    )
    holding = HoldingResponse(
        holdingProduct="ABB",
        holdingName="ABB",
        holdingExchange="OMX_STOCKHOLM",
        holdingValue=900.0,
        category="LST",
        categoryName="Noterade",
    )
    monkeypatch.setattr(scraper, "fetch_products", lambda: [product])
    monkeypatch.setattr(scraper, "fetch_weights", lambda: {"INVE B": 10.5})
    monkeypatch.setattr(scraper, "fetch_holdings", lambda ticker: [holding])
    fake_yf["quotes"].update(
        {
            "INVE-A.ST": {"history": pd.DataFrame({"Close": [290.0], "Volume": [5000.0]})},
            "INVE-B.ST": {
                "market_cap": 1e12,
                "currency": "SEK",
                "history": pd.DataFrame({"Close": [300.5], "Volume": [9000.0]}),
            },
        }
    )

    # Twice: the schema and the products upsert must accept an existing database.
    scraper.main()
    first_run = get_latest_run()
    scraper.main()
    run = get_latest_run()

    assert first_run is not None and run is not None
    assert run[0] > first_run[0]

    [snapshot] = get_snapshots(run[0])
    assert snapshot.model_dump(exclude={"scraped_at"}) == {
        "ticker": "INVE B",
        "product_name": "Investor B",
        "price": 300.5,
        "previous_price": 298.0,
        "price_change": 0.8,
        "nav": 280.0,
        "nav_calculated": 285.0,
        "nav_rebate_premium": -7.3,
        "nav_calculated_rebate_premium": -5.4,
        "weight": 10.5,
        "market_cap_weight": 100.0,
    }

    [stored_holding] = get_holdings(run[0])
    assert stored_holding.model_dump(exclude={"scraped_at"}) == {
        "owner_ticker": "INVE B",
        "holding_ticker": "ABB",
        "holding_name": "ABB",
        "exchange": "OMX_STOCKHOLM",
        "value": 900.0,
        "category": "LST",
        "category_name": "Noterade",
    }

    classes = [(c.base_ticker, c.ticker, c.price, c.avg_volume) for c in get_share_classes(run[0])]
    assert classes == [("INVE B", "INVE A", 290.0, 5000.0), ("INVE B", "INVE B", 300.5, 9000.0)]
