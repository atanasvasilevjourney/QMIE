from backtest.platform import main


def test_platform_list():
    assert main(["list"]) == 0


def test_platform_channel_delegates_exit_code():
    assert (
        main(
            [
                "channel",
                "--symbols",
                "BTCUSDT",
                "--tf",
                "4h",
                "--modes",
                "breakout",
                "--start",
                "2024-06-01",
                "--end",
                "2024-06-15",
            ]
        )
        == 0
    )