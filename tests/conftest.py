import os

import pytest


@pytest.fixture
def database():
    if not os.getenv("DATABASE_URL"):
        pytest.skip("Требуется запущенный Compose")
    from db import connect
    with connect() as conn:
        yield conn
