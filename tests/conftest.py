import pytest
from pathlib import Path


FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def launcher_xml() -> str:
    return (FIXTURES_DIR / "launcher_dump.xml").read_text()


@pytest.fixture
def settings_xml() -> str:
    return (FIXTURES_DIR / "settings_dump.xml").read_text()
