"""Notifier fan-out respects per-notifier accepts_signal."""
from __future__ import annotations

import pytest

from models import AssetClass, EventType, Grade, Side, TVSignal
from scanner.dispatcher import SignalDispatcher


class _Rec:
    def __init__(self, name: str, accepts=None):
        self.name = name
        self.enabled = True
        self._accepts = accepts
        self.calls: list[str] = []

    def accepts_signal(self, sig: TVSignal) -> bool:
        if self._accepts is None:
            return True
        return self._accepts(sig)

    async def send_signal(self, sig, broker_resp=None):
        self.calls.append(sig.strategy or "")


@pytest.mark.asyncio
async def test_fan_out_filters_notifiers():
    sd_sig = TVSignal(
        strategy="Iskrel-SD-Exhaust-1h",
        event=EventType.ENTRY,
        symbol="ETHUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe="1h",
        side=Side.BUY,
        setup_type="iskrel_sd_exhaust",
        grade=Grade.A,
    )
    main = _Rec("main", accepts=lambda s: s.setup_type != "iskrel_sd_exhaust")
    sd = _Rec("sd", accepts=lambda s: s.setup_type == "iskrel_sd_exhaust")
    class _Idem:
        async def seen_or_mark(self, _key):
            return False

    disp = SignalDispatcher(db=None, notifiers=[main, sd], idem=_Idem())  # type: ignore[arg-type]
    await disp._fan_out(sd_sig)
    assert main.calls == []
    assert sd.calls == ["Iskrel-SD-Exhaust-1h"]