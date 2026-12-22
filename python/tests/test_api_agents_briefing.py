"""API smoke: GET /agents/briefing contract (eight agents, no orders)."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from improve.agents import AGENT_NAMES


@pytest.mark.asyncio
async def test_agents_briefing_endpoint_eight_agents():
    """Same code path as GET /agents/briefing (main.agents_briefing)."""
    from main import agents_briefing, state

    saved_db, saved_sched = state.db, state.scheduler
    mock_db = MagicMock()
    mock_db.path = ":memory:"
    mock_db.recent_signals = AsyncMock(return_value=[])
    mock_db.rule_outcome_stats = AsyncMock(return_value=[])
    mock_db.latest_flow_snapshots = AsyncMock(return_value=[])
    mock_sched = MagicMock()
    mock_sched.last_radar = None
    mock_sched.last_allocation = None
    state.db = mock_db
    state.scheduler = mock_sched
    try:
        body = await agents_briefing()
    finally:
        state.db, state.scheduler = saved_db, saved_sched

    assert body.get("places_orders") is False
    agents = body.get("agents") or {}
    assert set(agents.keys()) == set(AGENT_NAMES)
    assert len(agents) == 8
    assert all(agents[name].get("ok") is True for name in AGENT_NAMES)
    assert all(agents[name].get("places_orders") is False for name in AGENT_NAMES)
    summary = body.get("summary") or {}
    assert "terminal_headline" in summary
    assert "flow_headline" in summary