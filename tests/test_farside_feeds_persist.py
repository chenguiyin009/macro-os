"""Fail-closed persistence of live Farside BTC ETF rows into external_feeds.json."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
MUSE_DIR = REPO_ROOT / "muse"
if str(MUSE_DIR) not in sys.path:
    sys.path.insert(0, str(MUSE_DIR))

import daily_update  # noqa: E402
import farside_persist  # noqa: E402


def _feeds_fixture() -> dict:
    return {
        "updated_at_utc": "2026-12-31T00:54:46Z",
        "farside_btc_flows": {
            "source": "Farside Investors (https://farside.co.uk/btc/)",
            "updated_at_utc": "2026-12-31T00:54:46Z",
            "rows": [
                {
                    "date": "2026-12-23",
                    "ibit": 58.7,
                    "fbtc": 5.1,
                    "arkb": -8.6,
                    "total": 19.8,
                    "status": "FINAL",
                    "source": "Farside Investors",
                },
                {
                    "date": "2026-12-24",
                    "ibit": 135.7,
                    "fbtc": 140.8,
                    "bitb": 5.2,
                    "arkb": 0.0,
                    "gbtc": 0.0,
                    "total": 281.7,
                    "status": "FINAL_EX_TBIT",
                    "source": "Farside Investors",
                },
                {
                    "date": "2026-12-28",
                    "ibit": 78.1,
                    "fbtc": 67.6,
                    "bitb": 6.0,
                    "btc": 2.1,
                    "arkb": 0.0,
                    "total": 147.8,
                    "status": "FINAL_EX_TBIT",
                    "source": "Farside Investors / Coinpaper",
                },
                {
                    "date": "2026-12-29",
                    "ibit": -14.1,
                    "fbtc": 13.5,
                    "tbit": -12.1,
                    "total": -12.7,
                    "status": "FINAL",
                    "source": "Farside Investors / CryptoRank / WEEX",
                },
                {
                    "date": "2026-12-30",
                    "ibit": -8.7,
                    "fbtc": 56.7,
                    "total": 53.2,
                    "status": "PRELIM",
                    "source": "Farside Investors",
                },
            ],
        },
        "fed_hawk_dove": {"status": "READ_ONLY_REFERENCE"},
    }


def _write_feeds(path: Path, payload: dict | None = None) -> Path:
    path.write_text(json.dumps(payload or _feeds_fixture(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _read_rows(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["farside_btc_flows"]["rows"]


def test_merge_adds_new_live_trading_dates_sorted():
    cached = _feeds_fixture()["farside_btc_flows"]["rows"]
    live = [
        {
            "date": "2026-12-31",
            "ibit": -6.7,
            "fbtc": -25.7,
            "tbit": 0.0,
            "total": -32.4,
            "status": "PRELIM",
        },
        {
            "date": "2026-12-30",
            "ibit": -8.7,
            "fbtc": 56.7,
            "tbit": 0.0,
            "bitb": 0.0,
            "total": 53.2,
            "status": "FINAL",
        },
    ]
    merged, changed = farside_persist.merge_farside_rows(cached, live)
    dates = [row["date"] for row in merged]
    assert changed is True
    assert dates == sorted(dates)
    assert "2026-12-31" in dates
    by_date = {row["date"]: row for row in merged}
    assert by_date["2026-12-31"]["total"] == -32.4
    assert by_date["2026-12-30"]["status"] == "FINAL"
    assert by_date["2026-12-30"]["tbit"] == 0.0
    assert by_date["2026-12-23"]["status"] == "FINAL"


def test_upgrade_final_ex_tbit_and_prelim_to_final(tmp_path: Path):
    feeds_path = _write_feeds(tmp_path / "external_feeds.json")
    live = [
        {
            "date": "2026-12-24",
            "ibit": 135.7,
            "fbtc": 140.8,
            "bitb": 5.2,
            "tbit": 0.0,
            "total": 281.7,
            "status": "FINAL",
        },
        {
            "date": "2026-12-28",
            "ibit": 78.1,
            "fbtc": 67.6,
            "bitb": 0.0,
            "tbit": 0.0,
            "btc": 2.1,
            "total": 147.8,
            "status": "FINAL",
        },
        {
            "date": "2026-12-30",
            "ibit": -8.7,
            "fbtc": 56.7,
            "tbit": 0.0,
            "total": 53.2,
            "status": "FINAL",
        },
    ]
    result = farside_persist.persist_live_farside_rows(live, feeds_path=feeds_path)
    rows = {row["date"]: row for row in _read_rows(feeds_path)}
    assert result["wrote"] is True
    assert set(result["upgraded_dates"]) == {"2026-12-24", "2026-12-28", "2026-12-30"}
    assert rows["2026-12-24"]["status"] == "FINAL"
    assert rows["2026-12-24"]["tbit"] == 0.0
    assert rows["2026-12-24"]["gbtc"] == 0.0
    assert rows["2026-12-28"]["status"] == "FINAL"
    assert rows["2026-12-28"]["tbit"] == 0.0
    assert rows["2026-12-28"]["btc"] == 2.1
    assert rows["2026-12-30"]["status"] == "FINAL"
    payload = json.loads(feeds_path.read_text(encoding="utf-8"))
    assert payload["fed_hawk_dove"]["status"] == "READ_ONLY_REFERENCE"
    assert payload["farside_btc_flows"]["source"].startswith("Farside Investors")


def test_persist_adds_new_dates_without_dropping_history(tmp_path: Path):
    feeds_path = _write_feeds(tmp_path / "external_feeds.json")
    live = [
        {
            "date": "2026-12-30",
            "ibit": -8.7,
            "fbtc": 56.7,
            "tbit": 0.0,
            "total": 53.2,
            "status": "FINAL",
        },
        {
            "date": "2026-12-31",
            "ibit": -6.7,
            "fbtc": -25.7,
            "tbit": 0.0,
            "total": -32.4,
            "status": "PRELIM",
        },
    ]
    result = farside_persist.persist_live_farside_rows(live, feeds_path=feeds_path)
    dates = [row["date"] for row in _read_rows(feeds_path)]
    assert result["wrote"] is True
    assert result["added_dates"] == ["2026-12-31"]
    assert dates == sorted(dates)
    assert dates[0] == "2026-12-23"
    assert dates[-1] == "2026-12-31"


@pytest.mark.parametrize(
    "live_rows",
    [
        None,
        [],
        [{"date": "2026-12-31", "status": "FINAL"}],
        [{"date": "not-a-date", "ibit": 1.0, "total": 1.0, "status": "FINAL"}],
        [{"date": "2026-12-29", "ibit": None, "fbtc": None, "total": -12.7, "status": "PRELIM"}],
    ],
)
def test_failed_or_invalid_fetch_does_not_mutate_feeds(tmp_path: Path, live_rows):
    feeds_path = _write_feeds(tmp_path / "external_feeds.json")
    before = feeds_path.read_bytes()
    result = farside_persist.persist_live_farside_rows(live_rows, feeds_path=feeds_path)
    assert result["wrote"] is False
    assert feeds_path.read_bytes() == before


def test_refuse_to_downgrade_final_or_overwrite_with_partial(tmp_path: Path):
    feeds_path = _write_feeds(tmp_path / "external_feeds.json")
    live = [
        {
            "date": "2026-12-29",
            "ibit": -14.1,
            "fbtc": 13.5,
            "total": -12.7,
            "status": "PRELIM",
        },
        {
            "date": "2026-12-23",
            "ibit": 58.7,
            "fbtc": None,
            "total": 19.8,
            "status": "FINAL_EX_TBIT",
        },
        {
            "date": "2026-12-29",
            "ibit": None,
            "fbtc": None,
            "total": None,
            "status": "FINAL",
        },
    ]
    before = {row["date"]: row for row in _read_rows(feeds_path)}
    result = farside_persist.persist_live_farside_rows(live, feeds_path=feeds_path)
    after = {row["date"]: row for row in _read_rows(feeds_path)}
    assert result["wrote"] is False
    assert after["2026-12-29"] == before["2026-12-29"]
    assert after["2026-12-23"]["status"] == "FINAL"
    assert after["2026-12-23"]["fbtc"] == 5.1


def test_atomic_write_replaces_file(tmp_path: Path):
    feeds_path = tmp_path / "external_feeds.json"
    farside_persist.atomic_write_json(feeds_path, {"ok": True})
    assert json.loads(feeds_path.read_text(encoding="utf-8")) == {"ok": True}
    leftovers = list(tmp_path.glob(".external_feeds.json.*"))
    assert leftovers == []


def test_daily_update_rolls_back_external_feeds_on_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    muse_dir = tmp_path / "muse"
    dash_dir = tmp_path / "muse-dashboard"
    muse_dir.mkdir()
    dash_dir.mkdir()
    snapshot = muse_dir / "snapshot_latest.json"
    dashboard = dash_dir / "index.html"
    feeds = muse_dir / "external_feeds.json"
    snapshot.write_text(
        json.dumps({"gold_oil_ratio_card": {"ratio": 1.0}, "fed_net_liquidity_card": {"net_liq_t": 1.0}}),
        encoding="utf-8",
    )
    dashboard.write_text("<html>previous</html>", encoding="utf-8")
    _write_feeds(feeds)
    original_feeds = feeds.read_bytes()
    original_snapshot = snapshot.read_bytes()
    original_dashboard = dashboard.read_bytes()

    monkeypatch.setattr(daily_update, "MUSE_DIR", muse_dir)
    monkeypatch.setattr(daily_update, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(daily_update, "SNAPSHOT_PATH", snapshot)
    monkeypatch.setattr(daily_update, "FEEDS_PATH", feeds)
    monkeypatch.setattr(daily_update, "DASHBOARD_PATH", dashboard)

    def fake_persist(feeds_path=feeds):
        payload = json.loads(Path(feeds_path).read_text(encoding="utf-8"))
        payload["farside_btc_flows"]["rows"].append(
            {
                "date": "2026-12-31",
                "ibit": -6.7,
                "fbtc": -25.7,
                "total": -32.4,
                "status": "PRELIM",
            }
        )
        Path(feeds_path).write_text(json.dumps(payload), encoding="utf-8")
        return {"wrote": True, "added_dates": ["2026-12-31"], "upgraded_dates": [], "reason": "updated"}

    monkeypatch.setattr(daily_update, "persist_live_farside_from_fetch", fake_persist)

    def boom(*_args, **_kwargs):
        raise RuntimeError("snapshot failed")

    monkeypatch.setattr(daily_update.subprocess, "run", boom)

    rc = daily_update.main(["--as-of", "2027-01-02"])
    assert rc == 1
    assert feeds.read_bytes() == original_feeds
    assert snapshot.read_bytes() == original_snapshot
    assert dashboard.read_bytes() == original_dashboard
    restored = json.loads(feeds.read_text(encoding="utf-8"))
    assert all(row["date"] != "2026-12-31" for row in restored["farside_btc_flows"]["rows"])


def test_daily_update_source_backs_up_external_feeds():
    src = (MUSE_DIR / "daily_update.py").read_text(encoding="utf-8")
    assert "external_feeds.json" in src
    assert "feeds_backup" in src
    persist_src = (MUSE_DIR / "farside_persist.py").read_text(encoding="utf-8")
    assert "os.replace" in persist_src
