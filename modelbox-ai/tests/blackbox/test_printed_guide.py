"""The operator guide, followed by its own printed lines on a running appliance.

`docs/OPERATOR_GUIDE.md` is read and its blocks are run as printed
(`printed.py`); the only thing a test supplies is a value that the guide asks
the reader to set. What must hold, and is asserted from outside:

* a second person is given an account, by a command that asks for their password
  at a terminal and does not show it;
* when someone leaves, their password, their open session and their API key stop
  working, and nothing they ask for reaches an AI provider; when they come back,
  the password works and the other two do not;
* the same command closes the account of someone who signs in through an identity
  provider: no token of theirs, old or new, and no API key works after it;
* an account that was removed from its workspace, and has one of its own, is found
  by the guide's list and then closed;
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

import base64
import contextlib
import json
import os
import shutil
import subprocess
import time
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
    _an_identity_providers_person_leaves(client, world, guide, terminal, tmp_path)
    _someone_removed_earlier_is_found(client, world, guide, terminal, second)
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


def _ask_the_tutor(client: httpx.Client, held: dict[str, str], assignment: str) -> tuple[int, int]:
    """What it answers, and how many attempts on a provider it left in the egress ledger."""
    count = "SELECT count(*) FROM egress_audit WHERE event = 'ATTEMPT';"
    earlier = int(sql_ok(count))
    answer = client.post("/api/v1/trainer/socratic/step", headers=held, timeout=180, json={
        "assignment_id": assignment, "conversation_history": []})
    return answer.status_code, int(sql_ok(count)) - earlier


def _key_and_assignment(client: httpx.Client, held: dict[str, str], workspace: str) -> tuple[dict[str, str], str]:
    made = client.post("/api/v1/auth/api-keys", headers=held,
                       json={"name": "theirs", "workspace_id": workspace, "role_cap": "MEMBER"})
    assert made.status_code == 201, f"setup: the API key got HTTP {made.status_code}: {made.text[:300]}"
    lesson = client.post("/api/v1/trainer/assignments", headers=held, json={
        "title": "T", "description": "D", "workspace_id": workspace, "expected_invariants": {}})
    assert lesson.status_code == 201, f"setup: an assignment got HTTP {lesson.status_code}: {lesson.text[:300]}"
    return {"X-API-Key": remember_secret(made.json()["api_key"])}, lesson.json()["assignment_id"]


@contextlib.contextmanager
def _configured(**settings: str) -> Iterator[None]:
    """The appliance with these lines added to its `.env`, and then as it was."""
    env = ENV_FILE.read_bytes()
    try:
        ENV_FILE.write_bytes(env.rstrip(b"\n") + b"\n" + "".join(f"{k}={v}\n" for k, v in settings.items()).encode())
        started = compose("up", "-d")
        assert started.returncode == 0, f"setup: starting with {sorted(settings)}: {started.stderr[-800:]}"
        wait_for_health()
        yield
    finally:
        ENV_FILE.write_bytes(env)
        back = compose("up", "-d")
    assert back.returncode == 0, back.stderr[-800:]
    wait_for_health()


def _an_identity_providers_person_leaves(client: httpx.Client, world: World, guide: Guide, terminal: Terminal,
                                         tmp_path: Path) -> None:
    """The appliance trusts a provider's signing key, as an operator sets it up. The provider
    goes on signing tokens for the person after the command, and none is accepted."""
    issuer, audience, email = "https://idp.blackbox.test", "modelbox-blackbox", "federated@blackbox.test"
    private = tmp_path / "provider.pem"

    def openssl(*args: str, given: bytes | None = None) -> bytes:
        return subprocess.run(["openssl", *args], input=given, capture_output=True, check=True, timeout=60).stdout

    openssl("genrsa", "-out", str(private), "2048")
    public = openssl("rsa", "-in", str(private), "-pubout").decode().strip().replace("\n", "\\n")

    def signed_in(minutes: int) -> dict[str, str]:
        def part(raw: bytes) -> str:
            return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

        claims = {"iss": issuer, "aud": audience, "sub": "provider|42", "email": email,
                  "exp": int(time.time()) + 60 * minutes}
        body = f"{part(json.dumps({'alg': 'RS256', 'typ': 'JWT'}).encode())}.{part(json.dumps(claims).encode())}"
        signature = openssl("dgst", "-sha256", "-sign", str(private), given=body.encode())
        return bearer(remember_secret(f"{body}.{part(signature)}"))

    def answers(*held: dict[str, str]) -> list[int]:
        return [client.get("/api/v1/auth/me", headers=h).status_code for h in held]

    with _configured(JWT_ALGORITHM="RS256", JWT_PUBLIC_KEY=f'"{public}"', JWT_ISSUER=issuer, JWT_AUDIENCE=audience,
                     OIDC_ALLOWED_ISSUERS=f"'[\"{issuer}\"]'"):
        token_held = signed_in(30)
        me = client.get("/api/v1/auth/me", headers=token_held)
        assert me.status_code == 200, f"setup: the first sign-in makes the account: HTTP {me.status_code}"
        # As an admin adds them on the Members page; no password signs in while the provider does.
        sql_ok("INSERT INTO workspace_members (membership_id, workspace_id, user_id, role) "
               "VALUES (gen_random_uuid(), :'w', :'u', 'ADMIN');",
               variables={"w": world.workspace_a, "u": me.json()["user_id"]})
        key, assignment = _key_and_assignment(client, token_held, world.workspace_a)
        assert answers(token_held, key) == [200, 200], "setup: both work first"
        status, attempts = _ask_the_tutor(client, token_held, assignment)
        assert (status, attempts > 0) == (503, True), f"setup: the tutor tries a provider: HTTP {status}, {attempts}"

        printed = _follow(guide, terminal, "When someone leaves", LEAVER=email, DEACTIVATED_BY="The guide's reader")
        check("API keys of this account revoked: 1." in printed, f"what it printed: {printed[-400:]}")
        again = signed_in(31)
        check(answers(token_held, again, key) == [401, 401, 401],
              f"the token held, a new sign-in and the API key once deactivated: {answers(token_held, again, key)}")
        asked = [_ask_the_tutor(client, h, assignment) for h in (token_held, again, key)]
        check(asked == [(401, 0)] * 3, f"asking for AI once deactivated: {asked}")


def _someone_removed_earlier_is_found(client: httpx.Client, world: World, guide: Guide, terminal: Terminal,
                                      colleague: Account) -> None:
    """Made, removed on the Members page, then in a workspace of their own, which the product
    makes only where sign-up is open. As up to v1.15.1 it did everywhere, so that is how one is made."""
    heading = "Look for accounts to close"
    gone = _add_an_account(guide, terminal, "gone@blackbox.test", "ADMIN")
    session = bearer(token(client, gone.email, gone.password))
    key, _ = _key_and_assignment(client, session, world.workspace_a)
    check(f"\n{gone.email}\n" not in _follow(guide, terminal, heading), "someone in a shared workspace is listed")
    removed = client.delete(f"/api/v1/workspaces/{world.workspace_a}/members/{gone.user_id}",
                            headers=bearer(token(client, world.owner.email, world.owner.password)))
    assert removed.status_code == 204, f"setup: removing them: HTTP {removed.status_code}"
    with _configured(MODELBOX_ALLOW_REGISTRATION="true"):
        own = client.post("/api/v1/trainer/assignments", headers=session,
                          json={"title": "T", "description": "D", "expected_invariants": {}})
        assert own.status_code == 201, f"setup: a workspace of their own: HTTP {own.status_code}: {own.text[:300]}"

    listed = _follow(guide, terminal, heading)
    blocks = {block.splitlines()[0]: block for block in listed.strip().split("\n\n")[1:]}
    check(gone.email in blocks, f"the removed account is not listed: {listed}")
    block = blocks[gone.email]
    for line in (f"Workspaces: {gone.email}'s Workspace (OWNER, other members: 0)",
                 f"Last sign-in: {time.strftime('%Y-', time.gmtime())}", "API keys that still work: 1"):
        check(line in block, f"{line!r} is not in what it printed: {block}")
    check(not {colleague.email, world.owner.email, "federated@blackbox.test"} & {b.split(" (")[0] for b in blocks},
          f"someone in a shared workspace, or already deactivated, is listed: {listed}")

    _follow(guide, terminal, "When someone leaves", LEAVER=gone.email, DEACTIVATED_BY="The guide's reader")
    ways = [login(client, gone.email, gone.password).status_code,
            *(client.get("/api/v1/auth/me", headers=h).status_code for h in (session, key))]
    check(ways == [401, 401, 401], f"their password, session and API key once deactivated: {ways}")
    check(gone.email not in _follow(guide, terminal, heading), "a deactivated account is still listed")


def _someone_leaves(client: httpx.Client, world: World, guide: Guide, terminal: Terminal) -> None:
    """Every way in works, and a request for AI reaches a provider call; then none does. And back.

    No provider is configured here. The tutor still tries the appliance's own local
    runtime, which is not running, so each request leaves attempts in the ledger.
    """
    leaver = _add_an_account(guide, terminal, "leaver@blackbox.test", "ADMIN")
    session = bearer(token(client, leaver.email, leaver.password))
    key, assignment = _key_and_assignment(client, session, world.workspace_a)

    def ways_in() -> dict[str, int]:
        return {"password": login(client, leaver.email, leaver.password).status_code,
                "session": client.get("/api/v1/auth/me", headers=session).status_code,
                "API key": client.get("/api/v1/auth/me", headers=key).status_code}

    assert ways_in() == {"password": 200, "session": 200, "API key": 200}, f"setup: each works first: {ways_in()}"
    status, attempts = _ask_the_tutor(client, session, assignment)
    assert (status, attempts > 0) == (503, True), f"setup: the tutor tries a provider: HTTP {status}, {attempts}"

    printed = _follow(guide, terminal, "When someone leaves", LEAVER=leaver.email, DEACTIVATED_BY="The guide's reader")
    check("API keys of this account revoked: 1." in printed, f"what it printed: {printed[-400:]}")
    check(ways_in() == {"password": 401, "session": 401, "API key": 401}, f"once deactivated: {ways_in()}")
    asked = {"session": _ask_the_tutor(client, session, assignment), "API key": _ask_the_tutor(client, key, assignment)}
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
