"""The release checklist's table of default models is held to the router.

A provider can retire a model, and nothing here can see that: no test calls a
provider. What a test can hold is that a person looked. `docs/RELEASE_CHECKLIST.md`
has a row for each cloud provider's default model, checked for the version in the
code, and a model marked "no longer offered" is named in that version's release
notes. A default that changes without its row, or a version that ships on the
last release's check, fails here.

It cannot tell whether a row is true.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import yaml

from app.__version__ import __version__

ROOT = Path(__file__).resolve().parents[2]
CHECKLIST = ROOT / "docs" / "RELEASE_CHECKLIST.md"
STATUSES = {"offered", "offered, deprecated", "no longer offered"}

_ROW = re.compile(r"^\| `(?P<provider>\w+)` \| `(?P<model>[^`]+)` \| (?P<status>[^|]+) \| (?P<retires>[^|]+) "
                  r"\| (?P<checked>\d{4}-\d\d-\d\d) \| \[[^\]]+\]\(https://[^)]+\) \|$", re.MULTILINE)


def _defaults() -> dict[str, str]:
    """Each cloud provider's default model, from the shipped router."""
    router = yaml.safe_load((ROOT / "config" / "model_router.yaml").read_text(encoding="utf-8"))
    return {name: spec["default_model"] for name, spec in router["providers"].items() if spec["egress"] != "local"}


def _problems(checklist: str, defaults: dict[str, str], version: str) -> list[str]:
    """The check, shared by the test and its negative controls."""
    rows = {m["provider"]: m for m in _ROW.finditer(checklist)}
    found = [f"{name}: the router's {model} has no row" for name, model in defaults.items()
             if name not in rows or rows[name]["model"] != model]
    found += [f"{name}: a row for a provider the router does not have" for name in rows if name not in defaults]
    found += [f"{name}: unknown status {row['status']!r}" for name, row in rows.items()
              if row["status"] not in STATUSES]
    found += [f"{name}: checked on a date that has not come" for name, row in rows.items()
              if date.fromisoformat(row["checked"]) > datetime.now(UTC).date() + timedelta(days=1)]
    if f"**Checked for:** v{version}\n" not in checklist:
        found.append(f"the table was not checked for v{version}")
    return found


def test_every_default_model_was_checked_for_this_version() -> None:
    defaults = _defaults()
    assert "anthropic_cloud" in defaults, "fixture sanity: the router was read"
    assert _problems(CHECKLIST.read_text(encoding="utf-8"), defaults, __version__) == []


def test_negative_control_a_changed_default_or_an_old_check_is_found() -> None:
    text, defaults = CHECKLIST.read_text(encoding="utf-8"), _defaults()
    changed = {**defaults, "anthropic_cloud": "another-model"}
    assert _problems(text, changed, __version__) == ["anthropic_cloud: the router's another-model has no row"]
    assert _problems(text, defaults, "99.0.0") == ["the table was not checked for v99.0.0"]


def _unnamed(checklist: str, notes: str) -> list[str]:
    """Models no longer offered that the notes do not name."""
    return [m["model"] for m in _ROW.finditer(checklist)
            if m["status"] == "no longer offered" and f"`{m['model']}`" not in notes]


def test_a_model_no_longer_offered_is_named_in_the_release_notes() -> None:
    notes = (ROOT / "docs" / f"RELEASE_NOTES_v{__version__}.md").read_text(encoding="utf-8")
    assert _unnamed(CHECKLIST.read_text(encoding="utf-8"), notes) == []


def test_negative_control_a_retired_default_the_notes_leave_out_is_found() -> None:
    row = ("| `x_cloud` | `gone-1` | no longer offered | 2026-01-01 | 2026-01-02 "
           "| [models](https://provider.invalid/models) |\n")
    assert _unnamed(row, "Nothing about it.") == ["gone-1"]
