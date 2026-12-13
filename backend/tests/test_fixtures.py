import re
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"
FAKE_MARKER = "FAKE — HAND-WRITTEN TEST FIXTURE. NOT HACKATHON DATA. NOT CLINICAL ADVICE."


def fixture_files() -> list[Path]:
    return sorted(FIXTURES.glob("*.txt"))


def test_fixtures_exist() -> None:
    assert len(fixture_files()) >= 2


def test_every_fixture_starts_with_fake_marker() -> None:
    for path in fixture_files():
        first_line = path.read_text(encoding="utf-8").splitlines()[0]
        assert FAKE_MARKER in first_line, path.name


def test_every_fixture_has_fake_patient_name() -> None:
    for path in fixture_files():
        match = re.search(r"Patient Name\s*:\s*(\S+)", path.read_text(encoding="utf-8"))
        assert match is not None, path.name
        assert match.group(1).startswith("FAKE"), path.name
