from __future__ import annotations

import pytest

from support import db_url, reset_database


@pytest.fixture
def fresh_db() -> None:
    db_url()
    reset_database()
