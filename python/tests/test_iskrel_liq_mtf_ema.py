import numpy as np
import pandas as pd

from iskrel_liq.mtf_ema import ema200_side_ok, mtf_ema200_aligned


def _df(close: np.ndarray) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=len(close), freq="15min", tz="UTC")
    return pd.DataFrame(
        {
            "open": close,
            "high": close + 0.01,
            "low": close - 0.01,
            "close": close,
            "volume": 1.0,
        },
        index=idx,
    )


def test_ema200_buy_ok_when_close_above():
    n = 250
    close = np.linspace(100.0, 120.0, n)
    df = _df(close)
    assert ema200_side_ok(df, "BUY", ema_len=200) is True
    assert ema200_side_ok(df, "SELL", ema_len=200) is False


def test_mtf_all_frames_must_align():
    n = 250
    bull = np.linspace(100.0, 130.0, n)
    bear_tail = bull.copy()
    bear_tail[-30:] = 80.0
    frames = {
        "15m": _df(bull),
        "1h": _df(bull),
        "4h": _df(bear_tail),
    }
    assert mtf_ema200_aligned("BUY", frames, ["15m", "1h", "4h"], ema_len=200) is False
    frames["4h"] = _df(bull)
    assert mtf_ema200_aligned("BUY", frames, ["15m", "1h", "4h"], ema_len=200) is True