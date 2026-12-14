from backtest.platform import main


def test_platform_list():
    assert main(["list"]) == 0