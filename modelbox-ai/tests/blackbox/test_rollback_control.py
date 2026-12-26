"""Negative control for the rollback check: a downgrade that loses history fails it.

`test_rollback.py` says a downgrade keeps every decision, exception and mapping
row. Here the same check, `roll_back`, is given a downgrade that also drops one
kept table, or changes the rows of one, and it must fail, naming that table.

The release's own files are not changed. The variant is a copy of the newest
migration with one statement added to its downgrade, written to a temporary
directory and mounted over the original in the one container that downgrades.

Each variant leaves its database downgraded and damaged, so the CI job runs each
on its own appliance, from empty volumes.
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from conftest import ROOT, CheckFailed, World
from test_rollback import roll_back

pytestmark = pytest.mark.rollback_control

_NEWEST = "0034_synthesis_job_provider.py"
_MIGRATION = ROOT / "backend" / "alembic" / "versions" / _NEWEST
_IN_IMAGE = f"/app/alembic/versions/{_NEWEST}"

_ADDED = '''

_as_released = downgrade


def downgrade() -> None:
    _as_released()
    op.execute("{sql}")
'''


@pytest.mark.parametrize(
    ("sql", "failure"),
    [
        pytest.param("DROP TABLE separation_exceptions",
                     "tables the downgrade dropped, which it keeps: ['separation_exceptions']", id="drops_a_table"),
        pytest.param("UPDATE decisions SET question = question || '.'",
                     "tables whose rows the downgrade changed: ['decisions']", id="alters_a_table"),
    ],
)
def test_the_rollback_check_fails_on_a_downgrade_that_loses_history(
    client: httpx.Client, world: World, tmp_path: Path, sql: str, failure: str
) -> None:
    variant = tmp_path / _NEWEST
    variant.write_text(_MIGRATION.read_text(encoding="utf-8") + _ADDED.format(sql=sql), encoding="utf-8")

    with pytest.raises(CheckFailed) as failed:
        roll_back(client, world, downgrade_options=("--volume", f"{variant}:{_IN_IMAGE}:ro"))

    # Exactly this failure: a downgrade that did not run would raise CheckFailed too.
    assert str(failed.value) == failure
    print(f"the rollback check failed, as it must: {failed.value}")
