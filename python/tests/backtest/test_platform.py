from backtest.platform import main


def test_platform_list():
    assert main(["list"]) == 0


def test_platform_prop_missing_books_returns_error(tmp_path):
    missing = tmp_path / "missing.parquet"
    assert (
        main(
            [
                "prop",
                "--tema-parquet",
                str(missing),
                "--tema-15m-parquet",
                str(missing),
                "--channel-parquet",
                str(missing),
            ]
        )
        == 1
    )


def test_platform_channel_delegates_exit_code(tmp_path):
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
                "--out",
                str(tmp_path),
            ]
        )
        == 0
    )