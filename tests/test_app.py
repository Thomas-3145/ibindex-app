import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pandas as pd
import psycopg
import pytest
from streamlit.testing.v1 import AppTest

from shared.models import HoldingRow, ShareClassRow, SnapshotRow


def _table_with(app: AppTest, column: str) -> pd.DataFrame:
    """Pick a rendered table by its columns — order shifts as sections are added."""
    return next(df.value for df in app.dataframe if column in df.value.columns)


@contextmanager
def _stubbed_db(
    snapshots: list[SnapshotRow],
    holdings: list[HoldingRow],
    share_classes: list[ShareClassRow],
) -> Iterator[None]:
    with (
        patch("shared.db.get_latest_run", return_value=(1, snapshots[0].scraped_at)),
        patch("shared.db.get_snapshots", return_value=snapshots),
        patch("shared.db.get_holdings", return_value=holdings),
        patch("shared.db.get_share_classes", return_value=share_classes),
    ):
        yield


def test_app_renders_whole_share_portfolio_with_cash(
    sample_snapshots: list[SnapshotRow],
    sample_holdings: list[HoldingRow],
    sample_share_classes: list[ShareClassRow],
) -> None:
    with _stubbed_db(sample_snapshots, sample_holdings, sample_share_classes):
        app = AppTest.from_file("app/main.py").run(timeout=15)

    assert not app.exception
    assert [metric.label for metric in app.metric] == ["Investerat", "Kvar i kassa"]
    assert [metric.value for metric in app.metric] == ["99,950 SEK", "50 SEK"]

    portfolio = _table_with(app, "Antal aktier")
    assert portfolio.iloc[-1]["Bolag"] == "Kassa"
    assert portfolio.iloc[-1]["Investerat (SEK)"] == 50.0
    assert portfolio.iloc[:-1]["Antal aktier"].notna().all()
    # Text columns would sort "9,000" above "10,000".
    numeric = portfolio.drop(columns=["Ticker", "Bolag"])
    assert all(pd.api.types.is_numeric_dtype(dtype) for dtype in numeric.dtypes)


def test_app_offers_a_share_class_choice(
    sample_snapshots: list[SnapshotRow],
    sample_holdings: list[HoldingRow],
    sample_share_classes: list[ShareClassRow],
) -> None:
    with _stubbed_db(sample_snapshots, sample_holdings, sample_share_classes):
        app = AppTest.from_file("app/main.py").run(timeout=15)

    assert not app.exception
    assert "Aktieslag" in [radio.label for radio in app.sidebar.radio]


def test_app_hides_share_class_choice_without_data(
    sample_snapshots: list[SnapshotRow], sample_holdings: list[HoldingRow]
) -> None:
    with _stubbed_db(sample_snapshots, sample_holdings, []):
        app = AppTest.from_file("app/main.py").run(timeout=15)

    assert not app.exception
    assert "Aktieslag" not in [radio.label for radio in app.sidebar.radio]


def test_app_buys_the_cheaper_class_when_asked(
    sample_snapshots: list[SnapshotRow],
    sample_holdings: list[HoldingRow],
    sample_share_classes: list[ShareClassRow],
) -> None:
    with _stubbed_db(sample_snapshots, sample_holdings, sample_share_classes):
        app = AppTest.from_file("app/main.py").run(timeout=15)
        class_mode = next(r for r in app.sidebar.radio if r.label == "Aktieslag")
        app = class_mode.set_value("Billigaste").run(timeout=15)

    assert not app.exception
    portfolio = _table_with(app, "Antal aktier")
    investor = portfolio[portfolio["Bolag"] == "Investor A"]
    assert len(investor) == 1
    assert investor.iloc[0]["Ticker"] == "INVE A"
    assert investor.iloc[0]["Pris (SEK)"] == 285.0
    # KINV A is cheaper but barely traded, so Kinnevik stays on its B class.
    assert (portfolio["Bolag"] == "Kinnevik B").any()


def test_database_errors_are_logged_but_not_shown(caplog: pytest.LogCaptureFixture) -> None:
    error = psycopg.OperationalError('connection to "10.43.0.7" failed for user "ibindex"')
    with patch("shared.db.get_latest_run", side_effect=error):
        app = AppTest.from_file("app/main.py").run(timeout=15)

    assert not app.exception
    assert [e.value for e in app.error] == ["Kunde inte läsa databasen. Försök igen senare."]
    assert "10.43.0.7" in caplog.text


def test_scrape_errors_are_logged_but_not_shown(
    sample_snapshots: list[SnapshotRow],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("ENABLE_SCRAPE_BUTTON", "true")
    failed = subprocess.CompletedProcess([], 1, stdout="", stderr="host 10.43.0.7 refused")
    with _stubbed_db(sample_snapshots, [], []), patch("subprocess.run", return_value=failed):
        app = AppTest.from_file("app/main.py").run(timeout=15)
        app = app.sidebar.button[0].click().run(timeout=15)

    assert [e.value for e in app.error] == ["Kunde inte hämta data. Se loggen för detaljer."]
    assert "10.43.0.7" in caplog.text


@pytest.mark.parametrize(("hours", "warns"), [(73, False), (75, True)])
def test_stale_warning_leaves_room_for_the_monday_scrape(
    sample_snapshots: list[SnapshotRow], hours: int, warns: bool
) -> None:
    scraped_at = datetime.now(UTC) - timedelta(hours=hours)
    snapshots = [s.model_copy(update={"scraped_at": scraped_at}) for s in sample_snapshots]
    with _stubbed_db(snapshots, [], []):
        app = AppTest.from_file("app/main.py").run(timeout=15)

    assert not app.exception
    assert any("timmar gammal" in w.value for w in app.warning) == warns
