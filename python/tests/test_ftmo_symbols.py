"""FTMO public symbol list → QMIE USDT mapping."""
from __future__ import annotations

from ftmo.symbols import (
    ftmo_code_to_qmie_symbol,
    load_fallback_usdt_symbols,
    parse_ftmo_symbols_payload,
)


def test_ftmo_code_mapping_aliases():
    assert ftmo_code_to_qmie_symbol("BTCUSD") == "BTCUSDT"
    assert ftmo_code_to_qmie_symbol("AVAUSD") == "AVAXUSDT"
    assert ftmo_code_to_qmie_symbol("LNKUSD") == "LINKUSDT"
    assert ftmo_code_to_qmie_symbol("NERUSD") == "NEARUSDT"


def test_parse_ftmo_payload_crypto_only():
    payload = {
        "data": {
            "symbols": [
                {"code": "BTCUSD", "assetClass": "Crypto CFD"},
                {"code": "EURUSD", "assetClass": "Forex"},
                {"code": "AVAUSD", "assetClass": "Crypto CFD"},
            ],
        },
    }
    got = parse_ftmo_symbols_payload(payload)
    assert got == {"BTCUSDT", "AVAXUSDT"}


def test_fallback_has_ftmo_crypto_book():
    syms = load_fallback_usdt_symbols()
    assert "BTCUSDT" in syms
    assert "SOLUSDT" in syms
    assert len(syms) >= 28