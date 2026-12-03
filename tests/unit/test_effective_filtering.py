"""Effective per-user levels across the filtering paths."""

import pytest

from cleanplex import database as db
from cleanplex import filter_engine

pytestmark = pytest.mark.usefixtures("setup_db")


async def test_minimal_nudity_is_not_filtered_for_adults_default():
    assert not await filter_engine.is_filtered_for_user(
        {"category": "nudity", "severity": "minimal"}, "newcomer"
    )


async def test_high_nudity_is_filtered_for_adults_default():
    assert await filter_engine.is_filtered_for_user(
        {"category": "nudity", "severity": "high"}, "newcomer"
    )


async def test_jumpscare_uses_its_own_level_not_fear():
    await db.upsert_user_category_pref("viewer", "fear", 0)
    await db.upsert_user_category_pref("viewer", "jumpscare", 1)

    assert await filter_engine.is_filtered_for_user(
        {"category": "jumpscare", "severity": "high"}, "viewer"
    )
    assert not await filter_engine.is_filtered_for_user(
        {"category": "fear", "severity": "high"}, "viewer"
    )
