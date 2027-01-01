"""The operator guide, followed by its own printed lines on a running appliance.

`docs/OPERATOR_GUIDE.md` is read and its blocks are run as printed
(`printed.py`); the only thing a test supplies is a value that the guide asks
the reader to set. What must hold, and is asserted from outside:

* a second person is given an account, by a command that asks for their password
  at a terminal and does not show it;
* when someone leaves, their password, their open session and their API key stop
  working, and nothing they ask for reaches an AI provider; when they come back,
  the password works and the other two do not;
* a backup is made, something changes afterwards, and the restore brings back
  every table exactly: the same rows, by count and by digest;
* both people sign in, and a new mapping by one is approved by the other, whose
  approval the author cannot give, and is then exported;
* the application's database account has the privileges it had, and still cannot
  change a ledger;
* a backup that is cut off is refused with everything still in place;
* a lost server, with no volume and no `.env`, is restored from the backup;
* and no command in the guide was left unrun.

**Negative control:** the two sections as v1.15.1 printed them, run the same way,
must fail on the commands that do not work. A runner that passed those would
prove nothing about the guide.

It removes the appliance's volumes and `.env`, so it refuses to run anywhere but
in CI, unless `BLACKBOX_MAY_DESTROY` is set.
"""

from __future__ import annotations

import os
import shutil
import uuid
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from conftest import (
    ENV_FILE,
    ROOT,
    Account,
    World,
    bearer,
    check,
    compose,
    import_fixture,
    login,
    psql,
    remember_secret,
    sql_ok,
    token,
    wait_for_health,
)
from printed import Guide, Result, Terminal
from test_rollback import _approved_mapping, _mapped, _rows, _signed_off_decision

GUIDE = ROOT / "docs" / "OPERATOR_GUIDE.md"
V1_15_1 = Path(__file__).resolve().parent / "fixtures" / "backup_restore_v1.15.1.md"
ROUTER = ROOT / "config" / "model_router.yaml"
LEDGERS = ("audit_event", "egress_audit", "mapping_decisions", "decision_events", "decision_evidence",
           "separation_exceptions")

pytestmark = pytest.mark.printed


@pytest.fixture(autouse=True)
def _only_where_it_may_destroy() -> None:
    if not (os.environ.get("CI") or os.environ.get("BLACKBOX_MAY_DESTROY")):
        pytest.fail("this removes the appliance's database and .env: set BLACKBOX_MAY_DESTROY to allow it")


@pytest.fixture()
def terminal(tmp_path: Path) -> Iterator[Terminal]:
    """A new terminal, in the user's home as any is, not in the appliance's folder."""
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    with Terminal(Path.home(), scratch) as opened:
        yield opened


def _report(results: list[Result]) -> str:
    return "\n".join(f"{r.block}: {[(f.status, f.command) for f in r.failures]}\n{r.output[-1500:]}"
                     for r in results if r.failures)


def _follow(guide: Guide, terminal: Terminal, heading: str, **values: str) -> str:
    """Every line of the section works; returns what they printed."""
    results = guide.follow(terminal, heading, values)
    check(not _report(results), f"the guide's {heading!r} does not work as printed:\n{_report(results)}")
    return "".join(r.output for r in results)


def _tables() -> dict[str, str]:
    """Every table of the database, each with its row count and a digest of its rows."""
    names = sql_ok("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1;").splitlines()
    return {name: _rows(name) for name in names}


def _privileges() -> str:
    return sql_ok("SELECT table_name || ':' || privilege_type FROM information_schema.role_table_grants "
                  "WHERE grantee = 'modelbox_app' ORDER BY 1;")


def _differ(before: dict[str, str], after: dict[str, str]) -> list[str]:
    return sorted(t for t in before.keys() | after.keys() if before.get(t) != after.get(t))


def _ledgers_hold() -> None:
    for ledger in LEDGERS:
        column = sql_ok("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' "
                        "AND table_name = :'t' ORDER BY ordinal_position LIMIT 1;", variables={"t": ledger})
        for statement in (f"DELETE FROM {ledger};", f"UPDATE {ledger} SET {column} = {column};"):
            refused = psql(statement, role="app")
            check(refused.returncode != 0 and "permission denied" in refused.stderr,
                  f"the application's account was not refused {statement!r}: {refused.stderr[-300:]}")


def test_negative_control_the_commands_v1_15_1_printed_do_not_work(client: httpx.Client, terminal: Terminal) -> None:
    """They stop at a missing setting and at a volume that does not exist."""
    guide, before = Guide(V1_15_1), set(ROOT.glob("modelbox-*.sql"))
    _follow(Guide(GUIDE), terminal, "Before you start", MODELBOX_DIR=str(ROOT))
    try:
        [backed_up] = guide.follow(terminal, "Back up")
        assert backed_up.failures, "the printed backup command works after all"
        assert "is missing a value" in backed_up.output, backed_up.output[-800:]
        [written] = set(ROOT.glob("modelbox-*.sql")) - before
        assert written.stat().st_size == 0, "the backup it leaves is an empty file"

        restored = guide.follow(terminal, "Restore")
        failed = [f.command for r in restored for f in r.failures]
        assert "docker volume rm modelbox_pgdata" in failed, failed
        assert "no such volume" in restored[0].output.lower(), restored[0].output[-800:]
        assert "is missing a value" in restored[1].output, restored[1].output[-800:]
    finally:
        for left in set(ROOT.glob("modelbox-*.sql")) - before:
            left.unlink()
        started = compose("up", "-d")
    assert started.returncode == 0, started.stderr[-800:]
    wait_for_health()


def test_the_operator_guide_works_as_printed(client: httpx.Client, world: World, terminal: Terminal,
                                             tmp_path: Path) -> None:
    guide = Guide(GUIDE)
    backups = tmp_path / "backups"
    owner = bearer(token(client, world.owner.email, world.owner.password))

    # --- What people made, and who they are -------------------------------------
    hr = import_fixture(client, world, "oracle/hr.sql", "oracle")["model_id"]
    _signed_off_decision(client, world, owner, hr)
    _approved_mapping(client, owner, hr)

    # --- A second person, in an appliance with one workspace, as it is installed ---
    sql_ok("DELETE FROM workspaces WHERE workspace_id = :'b';", variables={"b": world.workspace_b})
    _follow(guide, terminal, "Before you start", MODELBOX_DIR=str(ROOT))
    second = _add_an_account(guide, terminal)
    _someone_leaves(client, world, guide, terminal)
    people = (world.owner, second)

    # --- Back up, then change something -----------------------------------------
    before, privileges = _tables(), _privileges()
    assert int(before["entity_columns"].split()[0]) >= 35, "fixture sanity: the database holds the HR model"
    printed = _follow(guide, terminal, "Back up", BACKUPS=str(backups))
    [backup] = backups.iterdir()
    check(f"Backup written to {backup}" in printed, f"the backup's path is not what was printed: {printed}")

    deleted = client.delete(f"/api/v1/model/{hr}", headers=owner)
    assert deleted.status_code == 204, f"setup: deleting the model got HTTP {deleted.status_code}"
    changed = _tables()
    assert "data_models" in _differ(before, changed), "fixture sanity: the database changed after the backup"

    # --- A backup that is cut off is refused, and nothing is removed --------------
    cut = tmp_path / "cut-off"
    shutil.copytree(backup, cut)
    whole = (cut / "database.sql").read_bytes()
    (cut / "database.sql").write_bytes(whole[: len(whole) // 2])
    refused = guide.follow(terminal, "Restore", {"BACKUP": str(cut)})
    output = "".join(r.output for r in refused)
    check("Nothing was changed." in output and "Restored from" not in output, f"a cut-off backup: {output[-800:]}")
    check(_differ(changed, _tables()) == [], "a refused restore changed the database")

    # --- Restore -------------------------------------------------------------------
    _follow(guide, terminal, "Restore", BACKUP=str(backup))
    _is_as_it_was(client, people, before, privileges)
    _two_people_work(client, people, hr)

    # --- The server is lost: no volume, no .env ---------------------------------------
    env, router = ENV_FILE.read_bytes(), ROUTER.read_bytes()
    gone = compose("down", "-v")
    assert gone.returncode == 0, f"setup: removing the appliance: {gone.stderr[-400:]}"
    ENV_FILE.unlink()
    try:
        _follow(guide, terminal, "Restore on a new server", BACKUP=str(backup))
        check(ENV_FILE.read_bytes() == env, "the restored .env is not the one that was backed up")
    finally:
        # Whatever happened, later steps find the files they started with.
        ENV_FILE.write_bytes(env)
        ROUTER.write_bytes(router)
    _is_as_it_was(client, people, before, privileges)
    _two_people_work(client, people, hr)

    check(guide.not_run() == [], f"commands in the guide that nothing ran: {[str(b) for b in guide.not_run()]}")


def _add_an_account(guide: Guide, terminal: Terminal, email: str = "approver@blackbox.test",
                    role: str = "APPROVER") -> Account:
    """By the guide's own lines, typing the password when it is asked for."""
    password = remember_secret("bb-" + uuid.uuid4().hex)
    results = guide.follow(
        terminal, "Add an account", {"EMAIL": email, "ROLE": role, "CREATED_BY": "The guide's reader"},
        answers=[(f"Password for {email}: ", password), ("Repeat the password: ", password)])
    check(not _report(results), f"adding an account does not work as printed:\n{_report(results)}")
    shown = "".join(r.output for r in results)
    check(f"Created {email} as {role}" in shown, f"what it printed: {shown[-400:]}")
    check(password not in shown, "the password was shown at the terminal")
    user_id = sql_ok("SELECT resource_id FROM audit_event WHERE action = 'USER_CREATED' "
                     "AND detail->>'created_by' = 'The guide''s reader' AND detail->>'account' = :'email';",
                     variables={"email": email})
    return Account(email, password, user_id)


def _someone_leaves(client: httpx.Client, world: World, guide: Guide, terminal: Terminal) -> None:
    """Every way in works, and a request for AI reaches a provider call; then none does. And back.

    No provider is configured here. The tutor still tries the appliance's own local
    runtime, which is not running, so each request leaves attempts in the ledger.
    """
    leaver = _add_an_account(guide, terminal, "leaver@blackbox.test", "ADMIN")
    session = bearer(token(client, leaver.email, leaver.password))
    made = client.post("/api/v1/auth/api-keys", headers=session,
                       json={"name": "a leaver's key", "workspace_id": world.workspace_a, "role_cap": "MEMBER"})
    assert made.status_code == 201, f"setup: the leaver's key got HTTP {made.status_code}: {made.text[:300]}"
    key = {"X-API-Key": remember_secret(made.json()["api_key"])}
    lesson = client.post("/api/v1/trainer/assignments", headers=session, json={
        "title": "T", "description": "D", "workspace_id": world.workspace_a, "expected_invariants": {}})
    assert lesson.status_code == 201, f"setup: an assignment got HTTP {lesson.status_code}: {lesson.text[:300]}"

    def ways_in() -> dict[str, int]:
        return {"password": login(client, leaver.email, leaver.password).status_code,
                "session": client.get("/api/v1/auth/me", headers=session).status_code,
                "API key": client.get("/api/v1/auth/me", headers=key).status_code}

    def ask_the_tutor(held: dict[str, str]) -> tuple[int, int]:
        """What it answers, and how many attempts on a provider it left."""
        count = "SELECT count(*) FROM egress_audit WHERE event = 'ATTEMPT';"
        earlier = int(sql_ok(count))
        answer = client.post("/api/v1/trainer/socratic/step", headers=held, timeout=180, json={
            "assignment_id": lesson.json()["assignment_id"], "conversation_history": []})
        return answer.status_code, int(sql_ok(count)) - earlier

    assert ways_in() == {"password": 200, "session": 200, "API key": 200}, f"setup: each works first: {ways_in()}"
    status, attempts = ask_the_tutor(session)
    assert (status, attempts > 0) == (503, True), f"setup: the tutor tries a provider: HTTP {status}, {attempts}"

    printed = _follow(guide, terminal, "When someone leaves", LEAVER=leaver.email, DEACTIVATED_BY="The guide's reader")
    check("API keys of this account revoked: 1." in printed, f"what it printed: {printed[-400:]}")
    check(ways_in() == {"password": 401, "session": 401, "API key": 401}, f"once deactivated: {ways_in()}")
    asked = {"session": ask_the_tutor(session), "API key": ask_the_tutor(key)}
    check(asked == {"session": (401, 0), "API key": (401, 0)}, f"asking for AI once deactivated: {asked}")

    _follow(guide, terminal, "When someone comes back", RETURNING=leaver.email, REACTIVATED_BY="The guide's reader")
    check(ways_in() == {"password": 200, "session": 401, "API key": 401}, f"once reactivated: {ways_in()}")
    events = sql_ok("SELECT string_agg(action, ' ' ORDER BY occurred_at) FROM audit_event WHERE resource_id = :'id' "
                    "AND action IN ('USER_DEACTIVATED', 'USER_REACTIVATED');", variables={"id": leaver.user_id})
    check(events == "USER_DEACTIVATED USER_REACTIVATED", f"the audit trail holds {events!r}")


def _is_as_it_was(client: httpx.Client, people: tuple[Account, ...], before: dict[str, str], privileges: str) -> None:
    """Read before anyone signs in: a sign-in is itself recorded."""
    wait_for_health()
    check(_differ(before, _tables()) == [], f"tables that are not as backed up: {_differ(before, _tables())}")
    check(_privileges() == privileges, "the application's account does not have the privileges it had")
    _ledgers_hold()
    for person in people:
        signed_in = login(client, person.email, person.password).status_code
        check(signed_in == 200, f"{person.email} signing in after the restore: HTTP {signed_in}")


def _two_people_work(client: httpx.Client, people: tuple[Account, Account], model: str) -> None:
    """A new mapping, which its author may not approve and the other person does."""
    author, approver = (bearer(token(client, p.email, p.password)) for p in people)
    path = _mapped(client, author, model, title=f"After a restore {uuid.uuid4()}")
    own = client.post(f"{path}/approve", headers=author, json={})
    check(own.status_code == 403, f"the author approving their own mapping: HTTP {own.status_code}")
    approved = client.post(f"{path}/approve", headers=approver, json={})
    check(approved.status_code == 200 and approved.json()["document"]["status"] == "approved",
          f"the second person approving the mapping: HTTP {approved.status_code}: {approved.text[:300]}")
    exported = client.get(f"{path}/export", headers=approver, params={"format": "csv"})
    check(exported.status_code == 200 and "EMPLOYEE_ID" in exported.text,
          f"exporting the approved mapping: HTTP {exported.status_code}")
