from crypto_vol_scanner.vision_loader import ccxt_to_vision_symbol


def test_ccxt_to_vision_symbol():
    assert ccxt_to_vision_symbol("BTC/USDT:USDT") == "BTCUSDT"
    assert ccxt_to_vision_symbol("ETH/USDT") == "ETHUSDT"