"""Status surface for anonymous community reads."""

from __future__ import annotations

from unittest.mock import patch

from cleanplex import hayaa


async def test_status_reports_public_read_when_not_linked(setup_db):
    with patch("cleanplex.hayaa.is_linked", return_value=False):
        status = await hayaa.status()
    assert status["public_read"] is True
    assert status["linked"] is False
