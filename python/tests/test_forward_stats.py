from rule_engine.forward_stats import decorate_outcome_rows
from rule_engine.ledger import graduation_status


def test_decorate_outcome_rows_win_rate_and_status():
    rows = decorate_outcome_rows([
        {"rule_id": "vwap_long", "wins": 6, "losses": 4, "opens": 2},
    ])
    assert rows[0]["resolved"] == 10
    assert rows[0]["win_rate"] == 0.6
    assert rows[0]["rule_status"] == graduation_status(10)
    assert rows[0]["rule_status"] == "GRADUATED"