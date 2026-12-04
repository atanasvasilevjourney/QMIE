from rule_engine.ledger import graduation_status


def test_graduation_status_ticks():
    assert graduation_status(0) == "NEW"
    assert graduation_status(4) == "NEW"
    assert graduation_status(5) == "TRIAL"
    assert graduation_status(9) == "TRIAL"
    assert graduation_status(10) == "GRADUATED"