from __future__ import annotations

from rule_engine.protocol import RuleStrategy
from rule_engine.rules.ema5_trend_pullback import Ema5TrendPullbackRule
from rule_engine.rules.trend_pullback import TrendPullbackRule
from rule_engine.rules.trend_stack import TrendStackRule
from rule_engine.rules.vwap_long import VwapLongRule
from rule_engine.rules.vwap_short import VwapShortRule

_RULES: dict[str, RuleStrategy] = {}


def _register(rule: RuleStrategy) -> RuleStrategy:
    _RULES[rule.rule_id] = rule
    return rule


RULE_CATALOG: tuple[RuleStrategy, ...] = (
    _register(VwapLongRule()),
    _register(VwapShortRule()),
    _register(TrendStackRule()),
    _register(TrendPullbackRule()),
    _register(Ema5TrendPullbackRule()),
)


def get_rule(rule_id: str) -> RuleStrategy | None:
    return _RULES.get(rule_id)


def list_rules() -> list[RuleStrategy]:
    return list(_RULES.values())


def rules_for_timeframe(tf: str, enabled: list[str]) -> list[RuleStrategy]:
    tf = tf.strip().lower()
    out: list[RuleStrategy] = []
    for rid in enabled:
        rule = _RULES.get(rid)
        if rule is None:
            continue
        if tf in rule.timeframes:
            out.append(rule)
    return out