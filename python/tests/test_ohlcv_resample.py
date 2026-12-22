from __future__ import annotations


def test_resample_ohlcv_single_implementation():
    from scanner.ohlcv_resample import resample_ohlcv as scanner_rs
    from backtest.data_loader import resample_ohlcv as backtest_rs

    assert scanner_rs is backtest_rs