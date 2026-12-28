"""Negative control for the rollback check: a downgrade that loses history fails it.

`test_rollback.py` says a downgrade keeps every decision, exception and mapping
row, and every audit event. Here the same check, `roll_back`, is given a
downgrade that also drops one kept table, changes the rows of one, or removes
the event of an export, and it must fail, naming the table or the action.

The release's own files are not changed. The variant is a copy of Alembic's
`env.py` with one statement added after the migrations run, written to a
temporary directory and mounted over the original in the one container that
downgrades. It is `env.py` and not a migration because a release may add none:
then the downgrade has no step to change, and still loads `env.py`.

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

_ENVIRONMENT = ROOT / "backend" / "alembic" / "env.py"
_IN_IMAGE = "/app/alembic/env.py"

_AS_RELEASED = """    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()
"""


@pytest.mark.parametrize(
    ("sql", "failure"),
    [
        pytest.param("DROP TABLE separation_exceptions",
                     "tables the downgrade dropped, which it keeps: ['separation_exceptions']", id="drops_a_table"),
        pytest.param("UPDATE decisions SET question = question || '.'",
                     "tables whose rows the downgrade changed: ['decisions']", id="alters_a_table"),
        # One statement, because the driver runs one at a time. The ledger's own
        # trigger refuses the DELETE while it is enabled.
        pytest.param("DO $$ BEGIN ALTER TABLE audit_event DISABLE TRIGGER USER; "
                     "DELETE FROM audit_event WHERE action = 'RECORDS_EXPORTED'; END $$",
                     "audit actions whose events the downgrade changed: ['RECORDS_EXPORTED']",
                     id="removes_an_audit_event"),
    ],
)
def test_the_rollback_check_fails_on_a_downgrade_that_loses_history(
    client: httpx.Client, world: World, tmp_path: Path, sql: str, failure: str
) -> None:
    released = _ENVIRONMENT.read_text(encoding="utf-8")
    assert released.count(_AS_RELEASED) == 1, "fixture sanity: env.py runs the migrations in one place"
    variant = tmp_path / "env.py"
    variant.write_text(
        released.replace(_AS_RELEASED, f'{_AS_RELEASED}        connection.exec_driver_sql("{sql}")\n'),
        encoding="utf-8")

    with pytest.raises(CheckFailed) as failed:
        roll_back(client, world, downgrade_options=("--volume", f"{variant}:{_IN_IMAGE}:ro"))

    # Exactly this failure: a downgrade that did not run would raise CheckFailed too.
    assert str(failed.value) == failure
    print(f"the rollback check failed, as it must: {failed.value}")
