"""Scheduler boundary timing."""

from datetime import datetime, timezone

from crypto_vol_scanner.main import seconds_until_next_boundary


def test_sleep_until_next_hour_boundary_with_buffer():
    now = datetime(2024, 1, 1, 12, 30, 0, tzinfo=timezone.utc)
    sleep_s = seconds_until_next_boundary("1h", buffer_seconds=2.0, now=now)
    # 30 min to 13:00 + 2s buffer
    assert sleep_s == 30 * 60 + 2.0