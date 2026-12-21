"""Binance TradFi symbol discovery and universe merge."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scanner.binance_tradfi import (
    TRADFI_CATEGORY_FOREX,
    TRADFI_CATEGORY_INDICES,
    TRADFI_CATEGORY_METALS,
    TRADFI_CATEGORY_STOCKS,
    categorize_tradfi_row,
    fallback_tradfi_symbols,
    parse_tradfi_categories,
    select_tradfi_symbols,
)
from scanner.asset_classify import infer_asset_class
from scanner.exchange_clients import BinanceClient
from scanner.symbol_universe import SymbolUniverse
from models import AssetClass

_FIXTURE = Path(__file__).parent / "fixtures" / "binance_tradfi_exchange_info.json"


@pytest.fixture
def tradfi_rows() -> list[dict]:
    data = json.loads(_FIXTURE.read_text())
    return data["symbols"]


class TestParseCategories:
    def test_parses_stocks_indices_metals_forex(self):
        cats = parse_tradfi_categories("stocks, indices, Metals,FOREX")
        assert cats == {
            TRADFI_CATEGORY_STOCKS,
            TRADFI_CATEGORY_INDICES,
            TRADFI_CATEGORY_METALS,
            TRADFI_CATEGORY_FOREX,
        }

    def test_empty_string(self):
        assert parse_tradfi_categories("") == set()


class TestSelectTradfi:
    def test_xau_in_metals(self, tradfi_rows):
        syms = select_tradfi_symbols(tradfi_rows, {TRADFI_CATEGORY_METALS})
        assert "XAUUSDT" in syms
        assert "XAGUSDT" in syms

    def test_spy_qqq_in_indices(self, tradfi_rows):
        syms = select_tradfi_symbols(tradfi_rows, {TRADFI_CATEGORY_INDICES})
        assert "SPYUSDT" in syms
        assert "QQQUSDT" in syms
        assert "TSLAUSDT" not in syms

    def test_nvda_in_stocks_not_indices(self, tradfi_rows):
        stocks = select_tradfi_symbols(tradfi_rows, {TRADFI_CATEGORY_STOCKS})
        assert "NVDAUSDT" in stocks
        assert "SPYUSDT" not in stocks

    def test_crypto_perp_excluded(self, tradfi_rows):
        all_tradfi = select_tradfi_symbols(
            tradfi_rows,
            {TRADFI_CATEGORY_STOCKS, TRADFI_CATEGORY_INDICES, TRADFI_CATEGORY_METALS},
        )
        assert "BTCUSDT" not in all_tradfi

    def test_fallback_includes_xau_and_spy(self):
        fb = fallback_tradfi_symbols({TRADFI_CATEGORY_METALS, TRADFI_CATEGORY_INDICES})
        assert "XAUUSDT" in fb
        assert "SPYUSDT" in fb


class TestAssetClassify:
    def test_xau_is_metal(self):
        assert infer_asset_class("XAUUSDT") is AssetClass.METAL

    def test_spy_is_future(self):
        assert infer_asset_class("SPYUSDT") is AssetClass.FUTURE

    def test_tsla_is_equity(self):
        assert infer_asset_class("TSLAUSDT") is AssetClass.EQUITY

    def test_btc_stays_crypto(self):
        assert infer_asset_class("BTCUSDT") is AssetClass.CRYPTO


class TestSymbolUniverseTradfi:
    @pytest.mark.asyncio
    async def test_merges_tradfi_with_static(self, tradfi_rows):
        client = BinanceClient()

        async def fake_info():
            return tradfi_rows

        client.fetch_exchange_info = fake_info  # type: ignore[method-assign]

        uni = SymbolUniverse(
            client,
            static_symbols=["BTCUSDT"],
            binance_tradfi_categories={TRADFI_CATEGORY_METALS},
        )
        syms = await uni.get()
        assert syms[0] == "BTCUSDT"
        assert "XAUUSDT" in syms
        await client.close()

    @pytest.mark.asyncio
    async def test_okx_client_skips_tradfi(self):
        from scanner.exchange_clients import OkxClient

        client = OkxClient()
        uni = SymbolUniverse(
            client,
            static_symbols=["BTCUSDT"],
            binance_tradfi_categories={TRADFI_CATEGORY_METALS},
        )
        syms = await uni.get()
        assert syms == ["BTCUSDT"]
        await client.close()


def test_categorize_tradfi_row_shape(tradfi_rows):
    xau = next(r for r in tradfi_rows if r["symbol"] == "XAUUSDT")
    assert categorize_tradfi_row(xau) == TRADFI_CATEGORY_METALS