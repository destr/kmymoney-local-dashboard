from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def sample_kmy_bytes() -> bytes:
    return (FIXTURES_DIR / "sample.kmy").read_bytes()
