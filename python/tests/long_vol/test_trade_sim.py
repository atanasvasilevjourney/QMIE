from __future__ import annotations

import numpy as np
import pandas as pd

from long_vol.config import LongVolConfig
from long_vol.backtest.trade_sim import summarize_trades


def test_summarize_trades_empty():
    assert summarize_trades(pd.DataFrame())["n"] == 0


def test_summarize_trades_basic():
    df = pd.DataFrame({"r_multiple": [1.0, -1.0, 2.0], "net_ret_pct": [1, -1, 2]})
    s = summarize_trades(df)
    assert s["n"] == 3
    assert s["mean_r"] == 2 / 3