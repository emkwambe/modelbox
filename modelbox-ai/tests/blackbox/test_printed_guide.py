"""The operator guide, followed by its own printed lines, from the install kit to its removal.

`docs/OPERATOR_GUIDE.md` is read and its blocks are run as printed
(`printed.py`); the only thing a test supplies is a value that the guide asks
the reader to set. The tests run in order, on one appliance, in the Install Kit
job: the kit is made from images in a registry, and the images are then removed
from the machine. What must hold, and is asserted from outside:

* the kit installs: each container runs the image that the kit names by digest. A
  changed archive, a changed file and a changed digest are each refused;
* as installed, no AI provider is configured, each AI feature says so, and no call
  is attempted. Without the line that the kit adds to the router file, one is;
* AI is turned on by the printed lines, with the one provider that was chosen and no
  other, and off again. No request is made;
* ModelBox's containers are held, in total, to the processors and memory that the guide
  states, in every test here. In one, what it uses is measured without that limit too;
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
* over HTTPS, with a certificate from a test authority, another container signs in,
  imports and exports. It cannot reach the plain port, and a client that does not
  trust the authority is refused. A missing file or a wrong key starts nothing;
* a diagnostics file holds no secret that was planted in `.env` or in the logs, nor
  a piece of one, with and without the logs;
* removal leaves what the guide says and nothing else, and another project runs on;
* the kit is installed again from a registry of the operator's own, by the same digests,
  and asks no other registry for an image;
* an appliance of the previous release, from its source and its published images, is
  upgraded with the kit and then taken back, with every record it had. Two people who
  were deactivated, one with a password and one of an identity provider, stay out;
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
import re
import shutil
import subprocess
import tarfile
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import conftest
import httpx
import pytest
from conftest import (
    APPLIANCE,
    BASE_COMPOSE,
    ENV_FILE,
    ROOT,
    Account,
    World,
    bearer,
    check,
    compose,
    import_fixture,
    login,
    make_appliance_owner,
    psql,
    read_env,
    remember_secret,
    sql_ok,
    token,
    wait_for_health,
)
from printed import Guide, Result, Terminal
from test_rollback import (
    _KEPT_TABLES,
    _approved_mapping,
    _mapped,
    _rows,
    _signed_off_decision,
)

GUIDE = ROOT / "docs" / "OPERATOR_GUIDE.md"
V1_15_1 = Path(__file__).resolve().parent / "fixtures" / "backup_restore_v1.15.1.md"
ROUTER = APPLIANCE / "config" / "model_router.yaml"
#: Where the kit is, with the file that holds its digest.
KIT = Path(os.environ.get("BLACKBOX_KIT", "no-kit-was-named"))
PREVIOUS, PREVIOUS_HEAD = "1.15.1", "0037_password_reset"
LEDGERS = ("audit_event", "egress_audit", "mapping_decisions", "decision_events", "decision_evidence",
           "separation_exceptions")

pytestmark = pytest.mark.printed


@pytest.fixture(autouse=True)
def _only_where_it_may_destroy() -> None:
    if not (os.environ.get("CI") or os.environ.get("BLACKBOX_MAY_DESTROY")):
        pytest.fail("this removes the appliance's database and .env: set BLACKBOX_MAY_DESTROY to allow it")


#: The group that every container of this machine is in (`one_slice.sh`).
SLICE, GROUP = "modelbox.slice", Path("/sys/fs/cgroup/modelbox.slice")


def _stated() -> tuple[int, int]:
    """The processors, and the memory for ModelBox in GB, that the guide gives as the minimum."""
    text = GUIDE.read_text(encoding="utf-8")
    processors = re.search(r"^\| Processor \| (\d+), ", text, re.MULTILINE)
    memory = re.search(r"^\| Memory \| (\d+) GB for ModelBox alone", text, re.MULTILINE)
    assert processors and memory, "the guide states no minimum where it is expected"
    return int(processors[1]), int(memory[1])


def _limit(stated: bool) -> None:
    """All containers together: to what the guide states, or to nothing."""
    processors, memory = _stated()
    limits = ((f"CPUQuota={processors * 100}%", f"MemoryMax={memory}G", "MemorySwapMax=0") if stated
              else ("CPUQuota=", "MemoryMax=infinity", "MemorySwapMax=infinity"))
    subprocess.run(["sudo", "systemctl", "set-property", "--runtime", SLICE, *limits], check=True, timeout=60)
    held = (GROUP / "memory.max").read_text().strip(), (GROUP / "cpu.max").read_text().split()[0]
    assert (held != ("max", "max")) == stated and (not stated or held[0] == str(memory * 1024**3)), f"the limit: {held}"


@pytest.fixture(scope="session", autouse=True)
def _within_the_stated_minimum() -> None:
    assert GROUP.is_dir(), f"{GROUP} is not there, so nothing would be limited: run one_slice.sh first"
    _limit(stated=True)


@pytest.fixture(scope="session")
def guide() -> Guide:
    """One for every test, so that the last can say what none of them ran."""
    return Guide(GUIDE)


#: What an earlier test made and a later one uses.
_MADE: dict[str, Account] = {}


@pytest.fixture(scope="session")
def appliance_owner() -> Account:
    assert "owner" in _MADE, "setup: the kit was not installed, so the guide has made no owner"
    return _MADE["owner"]


@pytest.fixture()
def terminal(tmp_path: Path) -> Iterator[Terminal]:
    """A new terminal, in the user's home as any is, not in the appliance's folder."""
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    with Terminal(Path.home(), scratch) as opened:
        yield opened


#: The section that every other one begins with.
FOLDER = "Open the appliance's folder"
#: What the kit says never to set.
LOCAL_MODEL = {"LOCAL_OLLAMA_KEY": "blackbox"}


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


def _docker(*args: str, given: str | None = None, cwd: Path | None = None) -> str:
    done = subprocess.run(["docker", *args], input=given, cwd=cwd, capture_output=True, text=True, check=False,
                          timeout=900)
    assert done.returncode == 0, f"docker {' '.join(args[:3])}: {done.stderr[-800:]}"
    return done.stdout.strip()


def _unpack(guide: Guide, terminal: Terminal, folder: Path = KIT) -> list[Result]:
    return guide.follow(terminal, "Check and unpack the kit",
                        {"KIT_FOLDER": str(folder), "KIT": APPLIANCE.name, "INSTALL_TO": str(APPLIANCE.parent)})


def _images() -> dict[str, str]:
    """The image of each of the appliance's containers, as its configuration names it."""
    form = '{{index .Config.Labels "com.docker.compose.service"}} {{.Config.Image}}'
    names = _docker("ps", "-aq", "--filter", "label=com.docker.compose.project=modelbox-ai").split()
    return dict(line.split(" ", 1) for line in _docker("inspect", "--format", form, *names).splitlines())


def _named() -> dict[str, str]:
    """The two images that the kit names, each by its digest."""
    return dict(line.split() for line in (APPLIANCE / "IMAGES").read_text(encoding="utf-8").splitlines())


def test_the_kit_installs_as_printed(guide: Guide, terminal: Terminal, tmp_path: Path) -> None:
    archive = f"{APPLIANCE.name}.tar.gz"
    assert (KIT / archive).is_file(), f"setup: no kit at {KIT / archive}"
    assert not APPLIANCE.exists(), f"setup: {APPLIANCE} is there already"
    APPLIANCE.parent.mkdir(parents=True, exist_ok=True)
    before = _docker("image", "ls", "--digests", "--format", "{{.Repository}} {{.Digest}}")
    assert "modelbox" not in before, f"setup: the machine holds the images already, so nothing would be pulled: {before}"

    # --- An archive that was changed on the way --------------------------------------
    changed = tmp_path / "changed"
    shutil.copytree(KIT, changed)
    with (changed / archive).open("ab") as more:
        more.write(b"x")
    results = _unpack(guide, terminal, changed)
    check("FAILED" in results[-2].output and not APPLIANCE.exists(), f"a changed archive: {results[-2].output}")

    # --- The kit, and a file of it that was changed -----------------------------------
    results = _unpack(guide, terminal)
    check(not _report(results), f"unpacking the kit does not work as printed:\n{_report(results)}")
    for image in _named().values():
        check(image in results[-1].output and "@sha256:" in image, f"what it printed: {results[-1].output}")
    compose_file = BASE_COMPOSE.read_text(encoding="utf-8")
    BASE_COMPOSE.write_text(compose_file + "\n", encoding="utf-8")
    checked = terminal.run(guide.section("Check and unpack the kit")[-1])
    check(bool(checked.failures) and "docker-compose.appliance.yml: FAILED" in checked.output,
          f"a changed file: {checked.output}")

    # --- A digest that no image has ------------------------------------------------------
    digest = _named()["modelbox-backend"].split("@sha256:")[1]
    other = ("0" if digest[0] != "0" else "1") + digest[1:]
    BASE_COMPOSE.write_text(compose_file.replace(digest, other), encoding="utf-8")
    ENV_FILE.write_text("JWT_SECRET=x\nENCRYPTION_KEY=x\nPOSTGRES_PASSWORD=x\nMODELBOX_APP_DB_PASSWORD=x\n",
                          encoding="utf-8")
    refused = compose("pull", "modelbox-backend")
    check(refused.returncode != 0, "an image was pulled by a digest that is not its own")
    BASE_COMPOSE.write_text(compose_file, encoding="utf-8")
    ENV_FILE.unlink()

    # --- Install ----------------------------------------------------------------------------
    _follow(guide, terminal, "Install")
    wait_for_health()
    kit, running = _named(), _images()
    backend, frontend = kit["modelbox-backend"], kit["modelbox-frontend"]
    ours = {name: image for name, image in running.items() if name.startswith("modelbox-")}
    check(ours == {"modelbox-ui": frontend, "modelbox-backend": backend, "modelbox-worker": backend,
                   "modelbox-migrate": backend}, f"the containers run {ours}, and the kit names {kit}")
    check(set(running) - set(ours) == {"postgres-db", "redis-cache"}
          and all("@sha256:" in running[n] for n in ("postgres-db", "redis-cache")), f"what runs: {running}")
    check("build:" not in compose_file, "the kit's compose file builds something")
    _follow(guide, terminal, "Apply a change to the settings")
    wait_for_health()

    # --- The first owner --------------------------------------------------------------------
    email, password = "owner@blackbox.test", remember_secret("bb-" + uuid.uuid4().hex)
    results = guide.follow(terminal, "Create the first owner", {"OWNER": email},
                           answers=[("Password for the new owner: ", password), ("Repeat the password: ", password)])
    shown = "".join(r.output for r in results)
    check(not _report(results) and f"Created owner {email}" in shown, f"making the owner:\n{_report(results)}{shown}")
    check(password not in shown, "the password was shown at the terminal")
    _MADE["owner"] = Account(email, password, sql_ok("SELECT user_id FROM users WHERE email = :'e';",
                                                     variables={"e": email}))


def _attempts() -> int:
    return int(sql_ok("SELECT count(*) FROM egress_audit;"))


def _asks_for_ai(client: httpx.Client, held: dict[str, str], workspace: str) -> dict[str, str]:
    """What each AI feature answers: the tutor, a draft in the request, and a draft as a job."""
    lesson = client.post("/api/v1/trainer/assignments", headers=held, json={
        "title": "T", "description": "D", "workspace_id": workspace, "expected_invariants": {}})
    assert lesson.status_code == 201, f"setup: an assignment: HTTP {lesson.status_code}: {lesson.text[:300]}"
    tutor = client.post("/api/v1/trainer/socratic/step", headers=held, timeout=180, json={
        "assignment_id": lesson.json()["assignment_id"], "conversation_history": []})
    wanted = {"workspace_id": workspace, "content": "Track employees and the departments they work in."}
    draft = client.post("/api/v1/model/synthesize", headers=held, timeout=180, json=wanted)
    job = client.post("/api/v1/jobs/synthesize", headers=held, json=wanted)
    assert job.status_code == 202, f"setup: a drafting job: HTTP {job.status_code}: {job.text[:300]}"
    deadline, state = time.time() + 120, {}
    while time.time() < deadline and state.get("status") not in ("FAILED", "COMPLETED"):
        time.sleep(1)
        state = client.get(f"/api/v1/jobs/{job.json()['job_id']}", headers=held).json()
    return {"the tutor": f"{tutor.status_code} {tutor.text}", "a draft": f"{draft.status_code} {draft.text}",
            "a drafting job": json.dumps(state)}


def test_the_default_setup_has_no_provider_and_calls_none(client: httpx.Client, world: World) -> None:
    """The kit as it was installed, with no key: nothing was edited since."""
    owner = bearer(token(client, world.owner.email, world.owner.password))
    tasks = wait_for_health()["providers"]["tasks"]
    found = {task: entry["providers"] for task, entry in tasks.items() if entry["ready"] or entry["providers"]}
    check(len(tasks) >= 4 and found == {}, f"configured providers, of {len(tasks)} tasks: {found}")
    answers = _asks_for_ai(client, owner, world.workspace_a)
    for feature, answer in answers.items():
        check("No AI provider is configured" in answer, f"{feature} answers: {answer[:600]}")
    check(_attempts() == 0, f"the egress ledger holds {_attempts()} rows, and nothing was to be attempted")

    # --- Negative control, and the limit that the register states: without the kit's line ---
    router = ROUTER.read_bytes()
    line = b'    api_key_env: "LOCAL_OLLAMA_KEY"\n'
    assert router.count(line) == 1, "fixture sanity: the kit's router file holds the line once"
    try:
        # Written in place: the container has this file, not its name, mounted.
        ROUTER.write_bytes(router.replace(line, b""))
        assert compose("restart", "modelbox-backend", "modelbox-worker").returncode == 0
        wait_for_health()
        tutor = _asks_for_ai(client, owner, world.workspace_a)["the tutor"]
        assert "No AI provider is configured" not in tutor and _attempts() > 0, f"{tutor[:600]}, {_attempts()} attempts"
        assert "limiting requests" in tutor, f"the register says what the tutor answers, and it is now: {tutor[:600]}"
    finally:
        ROUTER.write_bytes(router)
        assert compose("restart", "modelbox-backend", "modelbox-worker").returncode == 0
    wait_for_health()


def test_ai_is_turned_on_as_printed(client: httpx.Client, guide: Guide, terminal: Terminal) -> None:
    """With a made-up key. The gateway of the running appliance says what is set up; nothing is sent."""
    key, env = remember_secret("made-up-" + uuid.uuid4().hex), ENV_FILE.read_bytes()
    _follow(guide, terminal, FOLDER, MODELBOX_DIR=str(APPLIANCE))

    def after_setting(variable: str, value: str) -> tuple[str, set[str]]:
        results = guide.follow(terminal, "Turn on AI", {"PROVIDER_KEY": variable},
                               answers=[(f"Key for {variable}: ", value)])
        check(not _report(results), f"setting a key does not work as printed:\n{_report(results)}")
        check(key not in "".join(r.output for r in results), "the key was shown at the terminal")
        _follow(guide, terminal, "Apply a change to the settings")
        tasks = wait_for_health()["providers"]["tasks"]
        printed = _follow(guide, terminal, "See which providers are set up")
        return printed.strip(), {p for entry in tasks.values() for p in entry["providers"]}

    before = _attempts()
    try:
        for variable, name in (("MISTRAL_API_KEY", "mistral_cloud"), ("ANTHROPIC_API_KEY", "anthropic_cloud")):
            found = after_setting(variable, key)
            check(found == (f"Set up: {name}", {name}), f"with {variable} set: {found}")
            check(ENV_FILE.stat().st_mode & 0o077 == 0, "others can read .env")
            text = ENV_FILE.read_text(encoding="utf-8")
            check(text.count(f"{variable}=") == 1 and f"\n{variable}={key}\n" in text, f"{variable} in .env")
            check(after_setting(variable, "") == ("Set up: none", set()), "AI is not off again")
        without = [line for line in env.decode().splitlines() if not line.startswith(("MISTRAL_", "ANTHROPIC_API"))]
        left = [n for n in ENV_FILE.read_text(encoding="utf-8").splitlines()
                if not n.startswith(("MISTRAL_", "ANTHROPIC_API"))]
        check(left == without, "another line of .env was changed")
        # Negative control: a second key is seen.
        after_setting("MISTRAL_API_KEY", key)
        both = after_setting("OPENAI_API_KEY", key)
        assert both[1] == {"openai_cloud", "mistral_cloud"} and both[0].count("_cloud") == 2, f"two keys: {both}"
    finally:
        ENV_FILE.write_bytes(env)
        back = compose("up", "-d")
    assert back.returncode == 0, back.stderr[-800:]
    wait_for_health()
    check(_attempts() == before, "turning AI on asked a provider for something")


def test_negative_control_the_commands_v1_15_1_printed_do_not_work(client: httpx.Client, terminal: Terminal) -> None:
    """They stop at a missing setting and at a volume that does not exist."""
    guide, before = Guide(V1_15_1), set(APPLIANCE.glob("modelbox-*.sql"))
    _follow(Guide(GUIDE), terminal, FOLDER, MODELBOX_DIR=str(APPLIANCE))
    try:
        [backed_up] = guide.follow(terminal, "Back up")
        assert backed_up.failures, "the printed backup command works after all"
        assert "is missing a value" in backed_up.output, backed_up.output[-800:]
        [written] = set(APPLIANCE.glob("modelbox-*.sql")) - before
        assert written.stat().st_size == 0, "the backup it leaves is an empty file"

        restored = guide.follow(terminal, "Restore")
        failed = [f.command for r in restored for f in r.failures]
        assert "docker volume rm modelbox_pgdata" in failed, failed
        assert "no such volume" in restored[0].output.lower(), restored[0].output[-800:]
        assert "is missing a value" in restored[1].output, restored[1].output[-800:]
    finally:
        for left in set(APPLIANCE.glob("modelbox-*.sql")) - before:
            left.unlink()
        started = compose("up", "-d")
    assert started.returncode == 0, started.stderr[-800:]
    wait_for_health()


def test_the_operator_guide_works_as_printed(client: httpx.Client, world: World, guide: Guide, terminal: Terminal,
                                             tmp_path: Path) -> None:
    backups = tmp_path / "backups"
    owner = bearer(token(client, world.owner.email, world.owner.password))

    # --- What people made, and who they are -------------------------------------
    hr = import_fixture(client, world, "oracle/hr.sql", "oracle")["model_id"]
    _signed_off_decision(client, world, owner, hr)
    _approved_mapping(client, owner, hr)

    # --- A second person, in an appliance with one workspace, as it is installed ---
    sql_ok("DELETE FROM workspaces WHERE workspace_id = :'b';", variables={"b": world.workspace_b})
    _follow(guide, terminal, FOLDER, MODELBOX_DIR=str(APPLIANCE))
    second = _MADE["second"] = _add_an_account(guide, terminal)
    _someone_leaves(client, world, guide, terminal)
    _an_identity_providers_person_leaves(client, world, guide, terminal, tmp_path)
    _someone_removed_earlier_is_found(client, world, guide, terminal, second)
    people = (world.owner, second)
    typed = _requirement_text_for(client, owner, world.workspace_a, hr)

    # --- Back up, then change something -----------------------------------------
    before, privileges = _tables(), _privileges()
    assert int(before["entity_columns"].split()[0]) >= 35, "fixture sanity: the database holds the HR model"
    printed = _follow(guide, terminal, "Back up", BACKUPS=str(backups))
    [backup] = backups.iterdir()
    check(f"Backup written to {backup}" in printed, f"the backup's path is not what was printed: {printed}")

    # The documents say so: what a person typed is in the backup, as they typed it.
    check(typed in (backup / "database.sql").read_text(encoding="utf-8"), "requirement text is not in the backup")

    deleted = client.delete(f"/api/v1/model/{hr}", headers=owner)
    assert deleted.status_code == 204, f"setup: deleting the model got HTTP {deleted.status_code}"
    kept = sql_ok("SELECT count(*) FROM synthesis_jobs WHERE prompt = :'t' AND result_model_id IS NULL;",
                  variables={"t": typed})
    check(kept == "1", "deleting the model deleted the requirement text, and the documents say it does not")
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


def _requirement_text_for(client: httpx.Client, held: dict[str, str], workspace: str, model: str) -> str:
    """Typed to draft a model. No provider is set up, so which model it drafted is written by SQL."""
    typed = f"Record each delivery and who signed for it, case {uuid.uuid4()}."
    asked = client.post("/api/v1/jobs/synthesize", headers=held, json={"workspace_id": workspace, "content": typed})
    assert asked.status_code == 202, f"setup: a drafting job: HTTP {asked.status_code}: {asked.text[:300]}"
    job, deadline = asked.json()["job_id"], time.time() + 120
    while client.get(f"/api/v1/jobs/{job}", headers=held).json()["status"] != "FAILED":
        assert time.time() < deadline, "setup: the drafting job did not end"
        time.sleep(1)
    sql_ok("UPDATE synthesis_jobs SET result_model_id = :'m' WHERE job_id = :'j';", variables={"m": model, "j": job})
    return typed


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
    file = conftest.ENV_FILE  # as it is now: `_running_from` changes it
    env = file.read_bytes()
    try:
        file.write_bytes(env.rstrip(b"\n") + b"\n" + "".join(f"{k}={v}\n" for k, v in settings.items()).encode())
        started = compose("up", "-d")
        assert started.returncode == 0, f"setup: starting with {sorted(settings)}: {started.stderr[-800:]}"
        wait_for_health()
        yield
    finally:
        file.write_bytes(env)
        back = compose("up", "-d")
    assert back.returncode == 0, back.stderr[-800:]
    wait_for_health()


class _Provider:
    """An identity provider, with a signing key made for the test."""

    issuer, audience = "https://idp.blackbox.test", "modelbox-blackbox"

    def __init__(self, folder: Path) -> None:
        self._private = folder / "provider.pem"
        self._openssl("genrsa", "-out", str(self._private), "2048")
        public = self._openssl("rsa", "-in", str(self._private), "-pubout").decode().strip().replace("\n", "\\n")
        #: As an operator sets the appliance up to trust it.
        self.settings = {"JWT_ALGORITHM": "RS256", "JWT_PUBLIC_KEY": f'"{public}"', "JWT_ISSUER": self.issuer,
                         "JWT_AUDIENCE": self.audience, "OIDC_ALLOWED_ISSUERS": f"'[\"{self.issuer}\"]'"}

    @staticmethod
    def _openssl(*args: str, given: bytes | None = None) -> bytes:
        return subprocess.run(["openssl", *args], input=given, capture_output=True, check=True, timeout=60).stdout

    def signed_in(self, email: str, minutes: int) -> dict[str, str]:
        def part(raw: bytes) -> str:
            return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

        claims = {"iss": self.issuer, "aud": self.audience, "sub": f"provider|{email}", "email": email,
                  "exp": int(time.time()) + 60 * minutes}
        body = f"{part(json.dumps({'alg': 'RS256', 'typ': 'JWT'}).encode())}.{part(json.dumps(claims).encode())}"
        signature = self._openssl("dgst", "-sha256", "-sign", str(self._private), given=body.encode())
        return bearer(remember_secret(f"{body}.{part(signature)}"))


def _an_identity_providers_person_leaves(client: httpx.Client, world: World, guide: Guide, terminal: Terminal,
                                         tmp_path: Path) -> None:
    """The appliance trusts a provider's signing key, as an operator sets it up. The provider
    goes on signing tokens for the person after the command, and none is accepted."""
    provider, email = _Provider(tmp_path), "federated@blackbox.test"

    def answers(*held: dict[str, str]) -> list[int]:
        return [client.get("/api/v1/auth/me", headers=h).status_code for h in held]

    with _configured(**LOCAL_MODEL, **provider.settings):
        token_held = provider.signed_in(email, 30)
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
        again = provider.signed_in(email, 31)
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

    The kit configures no provider. Given the variable that it says never to set, the
    tutor tries a local runtime, which is not there, so a request leaves attempts in the
    ledger: without that, "no attempt" would say nothing about the account.
    """
    leaver = _add_an_account(guide, terminal, "leaver@blackbox.test", "ADMIN")
    session = bearer(token(client, leaver.email, leaver.password))
    key, assignment = _key_and_assignment(client, session, world.workspace_a)

    def ways_in() -> dict[str, int]:
        return {"password": login(client, leaver.email, leaver.password).status_code,
                "session": client.get("/api/v1/auth/me", headers=session).status_code,
                "API key": client.get("/api/v1/auth/me", headers=key).status_code}

    assert ways_in() == {"password": 200, "session": 200, "API key": 200}, f"setup: each works first: {ways_in()}"
    with _configured(**LOCAL_MODEL):
        status, attempts = _ask_the_tutor(client, session, assignment)
        assert (status, attempts > 0) == (503, True), f"setup: the tutor tries a provider: HTTP {status}, {attempts}"

        printed = _follow(guide, terminal, "When someone leaves", LEAVER=leaver.email,
                          DEACTIVATED_BY="The guide's reader")
        check("API keys of this account revoked: 1." in printed, f"what it printed: {printed[-400:]}")
        check(ways_in() == {"password": 401, "session": 401, "API key": 401}, f"once deactivated: {ways_in()}")
        asked = {name: _ask_the_tutor(client, held, assignment) for name, held in (("session", session), ("API key", key))}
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


# --- HTTPS -------------------------------------------------------------------------------

HOST = "modelbox.blackbox.test"


def _openssl(*args: str) -> None:
    subprocess.run(["openssl", *args], capture_output=True, check=True, timeout=60)


def _authority(folder: Path) -> Path:
    _openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=Blackbox authority",
             "-keyout", str(folder / "authority.key"), "-out", str(folder / "authority.pem"))
    return folder / "authority.pem"


def _certificate(folder: Path, name: str) -> tuple[Path, Path]:
    """A certificate for HOST from the test authority, and its key."""
    key, request, made = folder / f"{name}.key", folder / f"{name}.csr", folder / f"{name}.pem"
    (folder / "names").write_text(f"subjectAltName=DNS:{HOST}\n", encoding="utf-8")
    _openssl("req", "-newkey", "rsa:2048", "-nodes", "-subj", f"/CN={HOST}", "-keyout", str(key), "-out", str(request))
    _openssl("x509", "-req", "-in", str(request), "-days", "2", "-CA", str(folder / "authority.pem"),
             "-CAkey", str(folder / "authority.key"), "-CAcreateserial", "-extfile", str(folder / "names"),
             "-out", str(made))
    return made, key


def _from_another_computer(authority: Path, person: Account, workspace: str) -> dict[str, str]:
    """What `another_computer.py` finds, run in a container outside the appliance's network."""
    script = Path(__file__).with_name("another_computer.py")
    asked = {"host": HOST, "plain_port": int(read_env().get("UI_PORT", "3000")), "email": person.email,
             "password": person.password, "workspace": workspace,
             "ddl": (ROOT / "backend/tests/fixtures/ddl/oracle/hr.sql").read_text(encoding="utf-8")}
    return json.loads(_docker(
        "run", "--rm", "-i", "--add-host", f"{HOST}:host-gateway", "-v", f"{script}:/another_computer.py:ro",
        "-v", f"{authority}:/authority.pem:ro", _named()["modelbox-backend"], "python", "/another_computer.py",
        given=json.dumps(asked)))


def test_https_works_as_printed(client: httpx.Client, world: World, guide: Guide, terminal: Terminal,
                                tmp_path: Path) -> None:
    heading = "Turn on HTTPS"
    authority = _authority(tmp_path)
    (first, first_key), (second, second_key) = _certificate(tmp_path, "first"), _certificate(tmp_path, "second")
    _follow(guide, terminal, FOLDER, MODELBOX_DIR=str(APPLIANCE))

    # --- A file that is missing, and a key of another certificate: each is said, and nothing starts ---
    blocks = guide.section(heading)
    assert [b.sets for b in blocks] == ["CERTIFICATE", "CERTIFICATE_KEY", None, None, None], "the section's blocks"
    assert "caddy validate" in blocks[3].text, "fixture sanity: the fourth block checks the files"
    for certificate, key, says in ((tmp_path / "none.pem", first_key, "/certs/certificate.pem: no such file"),
                                   (first, second_key, "private key does not match public key")):
        terminal.run(blocks[0], str(certificate))
        terminal.run(blocks[1], str(key))
        terminal.run(blocks[2])
        refused = terminal.run(blocks[3])
        check(bool(refused.failures) and says in refused.output, f"{says!r} is not in: {refused.output[-800:]}")
        check("Valid configuration" not in refused.output, "what the guide says to look for was printed")
    check("modelbox-tls" not in _images(), "the HTTPS service runs, and its files were refused")

    # --- As printed, and then again with a renewed certificate ---------------------------------
    served = set()
    for certificate, key in ((first, first_key), (second, second_key)):
        _follow(guide, terminal, heading, CERTIFICATE=str(certificate), CERTIFICATE_KEY=str(key))
        wait_for_health()
        found = _from_another_computer(authority, world.owner, world.workspace_a)
        check(found["signed in"] == "200" and found["imported"] == "201 7 tables" and found["exported"] == "200 True",
              f"over HTTPS, from another container: {found}")
        check(found["plain port"] == "ConnectionRefusedError",
              f"the plain port, from another container: {found['plain port']}")
        check("CERTIFICATE_VERIFY_FAILED" in found["not trusting the authority"],
              f"a client that does not trust the authority: {found['not trusting the authority']}")
        served.add(found["certificate"])
    check(len(served) == 2, "the renewed certificate is not the one that is served")
    check(ENV_FILE.read_text(encoding="utf-8").count("COMPOSE_PROFILES=tls") == 1, "the profile was added twice")


# --- Diagnostics -----------------------------------------------------------------------------


def _pieces(values: set[str]) -> set[str]:
    return {v[i:i + 8] for v in values for i in range(len(v) - 7)}


def test_diagnostics_hold_no_secret(client: httpx.Client, world: World, guide: Guide, terminal: Terminal,
                                    tmp_path: Path) -> None:
    def made(before: str = "", after: str = "") -> str:
        return remember_secret(before + uuid.uuid4().hex + after)

    settings = {"INTERNAL_VLLM_KEY": made("sk-"), "ADDED_LATER_WEBHOOK": made("https://hooks.test/")}
    session = token(client, world.owner.email, world.owner.password)
    key, _ = _key_and_assignment(client, bearer(session), world.workspace_a)
    typed, email = made(), made(after=f"@{uuid.uuid4().hex}.test")
    generated = {read_env()[n] for n in ("JWT_SECRET", "ENCRYPTION_KEY", "POSTGRES_PASSWORD",
                                         "MODELBOX_APP_DB_PASSWORD")}
    planted = {*settings.values(), *generated, session, key["X-API-Key"], typed, email}
    lines = [*(f"a line that holds {value} and goes on" for value in planted),
             *(f"cut short: {value[5:21]}..." for value in {*settings.values(), *generated}),
             f"postgresql+asyncpg://modelbox_app:{read_env()['MODELBOX_APP_DB_PASSWORD']}@postgres-db:5432/x",
             f'{{"password": "{typed}"}} for {email}', "the table PLANTED_TABLE_NAME"]
    report = tmp_path / "report.txt"
    with_logs = Path(f"{report}-with-logs")
    with _configured(**settings):
        wrote = compose("exec", "-T", "modelbox-backend", "sh", "-c", "cat > /proc/1/fd/1",
                        input_text="\n".join(lines) + "\n")
        assert wrote.returncode == 0, f"setup: writing to the log: {wrote.stderr[-300:]}"
        raw = compose("logs", "--no-color", "--tail", "500").stdout
        missing = len([v for v in planted if v not in raw])
        assert missing == 0, f"setup: {missing} planted values are not in the logs, so finding none proves nothing"
        assert all(v in ENV_FILE.read_text(encoding="utf-8") for v in settings.values()), "setup: nor in .env"

        _follow(guide, terminal, FOLDER, MODELBOX_DIR=str(APPLIANCE))
        _follow(guide, terminal, "Collect diagnostics", REPORT=str(report))
        again = guide.follow(terminal, "Collect diagnostics", {"REPORT": str(report)})
    check("already exists" in again[1].output, f"a file that is there was written over: {again[1].output}")

    short, long = report.read_text(encoding="utf-8"), with_logs.read_text(encoding="utf-8")
    for name, text in (("without", short), ("with", long)):
        left = [piece for piece in _pieces(planted) if piece in text]
        check(left == [], f"{len(left)} pieces of planted values are in the file {name} logs")
    check("PLANTED_TABLE_NAME" in long and "a line that holds <removed>" in long, "the logs are not in the file")
    check("PLANTED_TABLE_NAME" not in short, "the logs are in a file that was made without them")
    version = wait_for_health()["version"]
    for line in (f"version: {version}", "status: ok", "migration: 00", "\nusers: ", "INTERNAL_VLLM_KEY: has a value\n",
                 "MISTRAL_API_KEY: empty\n", "ADDED_LATER_WEBHOOK: has a value (not listed in .env.example)",
                 "modelbox-backend: Up", _named()["modelbox-backend"], "MemAvailable: ", " free"):
        check(line in short, f"{line!r} is not in the file:\n{short}")
    check("could not be read" not in short, f"something could not be read:\n{short}")
    check([p.stat().st_mode & 0o077 for p in (report, with_logs)] == [0, 0], "others can read the file")
    check(list(tmp_path.glob("*unfinished*")) == [], "an unfinished file is left")


# --- What it needs ------------------------------------------------------------------------------


class _Use:
    """Processor and memory of all containers together, sampled while something runs."""

    def __init__(self) -> None:
        self.rows: list[str] = []

    @staticmethod
    def _memory() -> int:
        """In use, without the file cache that the kernel gives back when asked."""
        cached = re.search(r"^inactive_file (\d+)$", (GROUP / "memory.stat").read_text(), re.MULTILINE)
        assert cached is not None
        return int((GROUP / "memory.current").read_text()) - int(cached[1])

    @staticmethod
    def _processor() -> int:
        used = re.search(r"^usage_usec (\d+)$", (GROUP / "cpu.stat").read_text(), re.MULTILINE)
        assert used is not None
        return int(used[1])

    @contextlib.contextmanager
    def during(self, limit: str, what: str) -> Iterator[None]:
        most, done = [self._memory()], threading.Event()

        def sample() -> None:
            while not done.wait(0.2):
                most.append(self._memory())

        sampler, began, used = threading.Thread(target=sample), time.time(), self._processor()
        sampler.start()
        try:
            yield
        finally:
            done.set()
            sampler.join()
        took = time.time() - began
        processors = (self._processor() - used) / 1e6 / took
        self.rows.append(f"| {limit} | {what} | {took:.1f} s | {max(most) / 1e9:.2f} GB | {processors:.2f} |")


def _stopped_for_memory() -> int:
    found = re.search(r"^oom_kill (\d+)$", (GROUP / "memory.events").read_text(), re.MULTILINE)
    assert found is not None
    return int(found[1])


def test_it_works_within_what_the_guide_states(client: httpx.Client, world: World, guide: Guide, terminal: Terminal,
                                               tmp_path: Path) -> None:
    """The largest schema of the import tests, without the limit and within it."""
    for pid in _docker("inspect", "--format", "{{.State.Pid}}", *_docker("ps", "-q").split()).split():
        assert SLICE in Path(f"/proc/{pid}/cgroup").read_text(), "a container is outside the limit"
    _follow(guide, terminal, FOLDER, MODELBOX_DIR=str(APPLIANCE))
    owner, use, tables = bearer(token(client, world.owner.email, world.owner.password)), _Use(), 0
    for limit in ("none", "as stated"):
        _limit(stated=limit == "as stated")
        assert compose("restart").returncode == 0
        wait_for_health()
        time.sleep(20)
        with use.during(limit, "Nobody is working"):
            time.sleep(20)
        with use.during(limit, "Import the largest test schema"):
            made = import_fixture(client, world, "tsql/adventureworks.sql", "tsql")["model_id"]
        tables = len(client.get(f"/api/v1/model/{made}", headers=owner).json()["entities"])
        with use.during(limit, "Export it as DDL and as a dbt project"):
            for path, wanted in (("export", {"format": "ddl", "dialect": "postgres"}),
                                 ("export/zip", {"format": "dbt", "dialect": "postgres"})):
                answer = client.get(f"/api/v1/model/{made}/{path}", headers=owner, params=wanted, timeout=300)
                check(answer.status_code == 200, f"limit {limit}: {path}: HTTP {answer.status_code}: {answer.text[:300]}")
        backups = tmp_path / f"backups {limit}"
        with use.during(limit, "Back up"):
            _follow(guide, terminal, "Back up", BACKUPS=str(backups))
        [backup] = backups.iterdir()
        with use.during(limit, "Restore"):
            _follow(guide, terminal, "Restore", BACKUP=str(backup))
            wait_for_health()
        check(client.get(f"/api/v1/model/{made}", headers=owner).status_code == 200, f"limit {limit}: not restored")

    images = sum(int(s) for s in _docker("image", "inspect", "--format", "{{.Size}}", *set(_images().values())).split())
    processors = sum(line.startswith("processor") for line in Path("/proc/cpuinfo").read_text().splitlines())
    docker = _docker("version", "--format", "{{.Server.Version}}")
    written = "\n".join([
        "| Limit | What ran | Time | Most memory in use | Processors used, on average |", "| :-- | :-- | :-- | :-- | :-- |",
        *use.rows, "", (f"{tables} tables in the schema. The machine has {processors} processors. Docker {docker}, Compose "
        f"{_docker('compose', 'version', '--short')}. The images take {images / 1e9:.2f} GB. Containers stopped for want "
        f"of memory: {_stopped_for_memory()}."), ""])
    print(written)
    (Path(os.environ.get("RUNNER_TEMP", str(tmp_path))) / "measured.md").write_text(written, encoding="utf-8")
    check(_stopped_for_memory() == 0, "a process was stopped for want of memory")


# --- Removal ------------------------------------------------------------------------------------


def test_removal_leaves_what_the_guide_says(guide: Guide, terminal: Terminal, tmp_path: Path) -> None:
    redis = _images()["redis-cache"]
    other = tmp_path / "other.yml"
    other.write_text(f"name: blackbox-bystander\nservices:\n  store:\n    image: {redis}\n    volumes: [kept:/data]\n"
                     "volumes:\n  kept:\n", encoding="utf-8")
    _docker("compose", "-f", str(other), "up", "-d")
    bystander = _docker("compose", "-f", str(other), "ps", "-q")
    try:
        backups = tmp_path / "backups"
        _follow(guide, terminal, FOLDER, MODELBOX_DIR=str(APPLIANCE))
        _follow(guide, terminal, "Back up", BACKUPS=str(backups))
        removed = [*{i for i in _images().values() if i != redis}]
        assert len(removed) == 4, f"setup: the backend's, the page's, the database's and the proxy's images: {removed}"

        results = guide.follow(terminal, "Remove ModelBox")
        check(not _report(results), f"removal does not work as printed:\n{_report(results)}")
        listed = results[1].output.strip().splitlines()
        check(len(listed) == 4, f"something of ModelBox is left, or a heading is not printed: {listed}")
        check(not APPLIANCE.exists() and list(APPLIANCE.parent.iterdir()) == [],
              f"left where it was installed: {list(APPLIANCE.parent.iterdir())}")
        check(subprocess.run(["docker", "image", "inspect", *removed], capture_output=True, check=False).stdout.strip()
              == b"[]", "an image of the appliance is left")
        [kept] = backups.iterdir()
        check((kept / "database.sql").stat().st_size > 0 and (KIT / f"{APPLIANCE.name}.tar.gz").is_file(),
              "a backup or the kit, which the guide says remain, is gone")
        check(_docker("inspect", "--format", "{{.State.Running}}", bystander) == "true"
              and "blackbox-bystander_kept" in _docker("volume", "ls", "-q"), "another project was touched")
    finally:
        _docker("compose", "-f", str(other), "down", "--volumes")


# --- From a registry of the operator's own --------------------------------------------------------

#: `registry:2.8.3`, as in the Install Kit job.
REGISTRY_IMAGE = "registry:2.8.3@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373"


def test_it_installs_from_a_registry_of_ones_own_as_printed(guide: Guide, terminal: Terminal) -> None:
    assert not APPLIANCE.exists(), "setup: the removal before this left something"
    name, registry = "blackbox-own-registry", "localhost:5001/modelbox"
    _docker("run", "-d", "--name", name, "-p", "127.0.0.1:5001:5000", REGISTRY_IMAGE)
    try:
        results = _unpack(guide, terminal)
        check(not _report(results), f"unpacking the kit:\n{_report(results)}")
        named = re.findall(r"^ *image: (\S+)$", BASE_COMPOSE.read_text(encoding="utf-8"), re.MULTILINE)
        digests = {image.rsplit("/", 1)[-1]: image.split("@")[1] for image in named}
        assert len(digests) == 5, f"fixture sanity: the images that the kit names: {named}"
        # Nothing may be here already, or Docker would have nothing to ask for.
        for image in {*named}:
            subprocess.run(["docker", "image", "rm", "-f", image], capture_output=True, check=False, timeout=60)
        held = _docker("image", "ls", "-a", "--digests", "--format", "{{.Digest}}").split()
        assert not {*digests.values()} & {*held}, f"setup: an image of the kit is on the machine: {held}"
        ours = [f"{registry}/{image}" for image in digests]
        # Control: before the copy, the registry has none of them.
        for image in ours:
            early = subprocess.run(["docker", "pull", "-q", image], capture_output=True, text=True, check=False,
                                   timeout=60)
            assert early.returncode != 0, f"control: {image} is there before it was copied"

        printed = _follow(guide, terminal, "Install from your own registry", REGISTRY=registry)
        for image in ours:
            check(image in printed, f"{image} is not in what it printed: {printed[-1500:]}")
        now = re.findall(r"^ *image: (\S+)$", BASE_COMPOSE.read_text(encoding="utf-8"), re.MULTILINE)
        check(now == [f"{registry}/{image.rsplit('/', 1)[-1]}" for image in named], f"the compose file names {now}")

        copied = len(_registry_log(name))
        _follow(guide, terminal, "Install")
        wait_for_health()
        running = _images()
        check(len(running) == 6 and {*running.values()} <= {*ours}, f"what runs, and from where: {running}")
        pulled = compose("--profile", "tls", "pull", "modelbox-tls")
        check(pulled.returncode == 0, f"the HTTPS service's image: {pulled.stderr[-500:]}")
        asked = "\n".join(_registry_log(name)[copied:])
        for image, digest in digests.items():
            path = f"/v2/modelbox/{re.split('[:@]', image)[0]}/manifests/{digest}"
            check(path in asked, f"the registry was not asked for {path}")

        _follow(guide, terminal, FOLDER, MODELBOX_DIR=str(APPLIANCE))
        results = guide.follow(terminal, "Remove ModelBox")
        check(not _report(results) and not APPLIANCE.exists(), f"removing it again:\n{_report(results)}")
    finally:
        _docker("rm", "-f", "-v", name)


def _registry_log(name: str) -> list[str]:
    done = subprocess.run(["docker", "logs", name], capture_output=True, text=True, check=True, timeout=60)
    return (done.stdout + done.stderr).splitlines()


# --- Upgrade, and back ---------------------------------------------------------------------------


@contextlib.contextmanager
def _running_from(folder: Path) -> Iterator[None]:
    """The helpers, pointed at an appliance in another folder."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(conftest, "APPLIANCE", folder)
        patch.setattr(conftest, "BASE_COMPOSE", folder / "docker" / "docker-compose.appliance.yml")
        patch.setattr(conftest, "ENV_FILE", folder / ".env")
        yield


def _head() -> str:
    return sql_ok("SELECT version_num FROM alembic_version;")


def test_an_upgrade_and_the_way_back_work_as_printed(client: httpx.Client, guide: Guide, terminal: Terminal,
                                                     tmp_path: Path) -> None:
    """From the previous release as its README installs it: its source, and here its published images."""
    old = APPLIANCE.parent / "modelbox-ai"
    assert not old.exists() and not APPLIANCE.exists(), "setup: the removal before this left something"
    source = tmp_path / "source.tar"
    subprocess.run(["git", "archive", "--output", str(source), f"v{PREVIOUS}", "modelbox-ai"], cwd=ROOT.parent,
                   check=True, timeout=60)
    with tarfile.open(source) as tar:
        tar.extractall(APPLIANCE.parent, filter="data")
    subprocess.run(["sh", str(old / "scripts" / "init-env.sh")], check=True, capture_output=True, timeout=60)
    theirs = {"modelbox-backend": "modelbox/core-engine", "modelbox-frontend": "modelbox/web-ui"}
    for published, local in theirs.items():
        _docker("pull", "-q", f"ghcr.io/emkwambe/{published}:{PREVIOUS}")
        _docker("tag", f"ghcr.io/emkwambe/{published}:{PREVIOUS}", f"{local}:v{PREVIOUS}")

    with _running_from(old):
        started = compose("up", "-d", "--no-build")
        assert started.returncode == 0, f"setup: starting v{PREVIOUS}: {started.stderr[-800:]}"
        assert wait_for_health()["version"] == PREVIOUS
        assert _head() == PREVIOUS_HEAD, f"setup: v{PREVIOUS} is at {_head()}"
        person = make_appliance_owner(client)
        owner = bearer(token(client, person.email, person.password))
        home = client.get("/api/v1/workspaces", headers=owner).json()[0]["workspace_id"]
        world = World(person, person, home, home, "", "")
        hr = import_fixture(client, world, "oracle/hr.sql", "oracle")["model_id"]
        decision = _signed_off_decision(client, world, owner, hr)
        mapping = _approved_mapping(client, owner, hr)
        filled = [t for t in _KEPT_TABLES if not _rows(t).startswith("0 ")]
        assert len(filled) >= 8, f"fixture sanity: only these tables hold rows: {filled}"
        before = {t: _rows(t) for t in _KEPT_TABLES}

    # --- Upgrade ---------------------------------------------------------------------------------
    results = _unpack(guide, terminal)
    check(not _report(results), f"unpacking the new kit:\n{_report(results)}")
    _follow(guide, terminal, "Upgrade to a new release", OLD_DIR=str(old), BACKUPS=str(tmp_path / "backups"))
    wait_for_health()
    kit, running = _named(), _images()
    check((running["modelbox-backend"], running["modelbox-ui"]) == (kit["modelbox-backend"], kit["modelbox-frontend"]),
          f"after the upgrade the containers run {running}")
    check(_head() > PREVIOUS_HEAD, f"after the upgrade the database is at {_head()}")
    check(_differ(before, {t: _rows(t) for t in _KEPT_TABLES}) == [], "the upgrade changed what was recorded")
    owner = bearer(token(client, person.email, person.password))
    for path in (decision, mapping):
        check(client.get(path, headers=owner).status_code == 200, f"after the upgrade, reading {path}")
    listed = _follow(guide, terminal, "Look for accounts to close")
    check("Active accounts in no shared workspace: 1." in listed, f"what it printed: {listed}")
    since = _mapped(client, owner, hr, title="Since the upgrade")

    # --- Two people are deactivated, and two others are not: one of each signs in with a password ---
    provider = _Provider(tmp_path)
    left, stays = (_add_an_account(guide, terminal, f"{who}@blackbox.test", "ADMIN") for who in ("left", "stays"))
    sessions = {a.email: bearer(token(client, a.email, a.password)) for a in (left, stays)}
    keys = {a.email: _key_and_assignment(client, sessions[a.email], home)[0] for a in (left, stays)}
    idp_left, idp_stays = "idp-left@blackbox.test", "idp-stays@blackbox.test"
    with _configured(**provider.settings):
        for email in (idp_left, idp_stays):
            sessions[email] = provider.signed_in(email, 120)
            me = client.get("/api/v1/auth/me", headers=sessions[email])
            assert me.status_code == 200, f"setup: the first sign-in makes the account: HTTP {me.status_code}"
            sql_ok("INSERT INTO workspace_members (membership_id, workspace_id, user_id, role) "
                   "VALUES (gen_random_uuid(), :'w', :'u', 'ADMIN');", variables={"w": home, "u": me.json()["user_id"]})
            keys[email] = _key_and_assignment(client, sessions[email], home)[0]
        for email in (left.email, idp_left):
            _follow(guide, terminal, "When someone leaves", LEAVER=email, DEACTIVATED_BY="The guide's reader")

    def me(held: dict[str, str]) -> int:
        return client.get("/api/v1/auth/me", headers=held).status_code

    def by_password(person: Account) -> tuple[int, int]:
        """What the sign-in answers, and what a request with the session it gives does."""
        answer = login(client, person.email, person.password)
        return answer.status_code, me(bearer(answer.json().get("access_token", "none")))

    # --- And back ----------------------------------------------------------------------------------
    upgraded = {t: _rows(t) for t in _KEPT_TABLES}
    printed = _follow(guide, terminal, "Go back to the release before", OLD_DIR=str(old))
    for line in ("Deactivated accounts: 2.", f"{left.email}: signs in with a password",
                 f"{idp_left}: signs in through an identity provider"):
        check(line in printed, f"{line!r} is not in what it printed: {printed}")
    check(stays.email not in printed and idp_stays not in printed, f"an open account is listed: {printed}")
    with _running_from(old):
        check(wait_for_health()["version"] == PREVIOUS and _head() == PREVIOUS_HEAD, f"gone back to {_head()}")
        running = _images()
        check((running["modelbox-backend"], running["modelbox-ui"])
              == (f"modelbox/core-engine:v{PREVIOUS}", f"modelbox/web-ui:v{PREVIOUS}"), f"what runs: {running}")
        check(_differ(upgraded, {t: _rows(t) for t in _KEPT_TABLES}) == [], "going back changed what was recorded")
        owner = bearer(token(client, person.email, person.password))
        for path in (decision, mapping, since):
            check(client.get(path, headers=owner).status_code == 200, f"gone back, reading {path}")
        _deactivated_people_stay_out(client, guide, terminal, provider, (left, stays), (idp_left, idp_stays),
                                     sessions, keys, me, by_password)

        # --- What v1.15.1 can do about someone who leaves while it runs ---------------------------
        unkept = remember_secret("nobody-keeps-" + uuid.uuid4().hex)
        results = guide.follow(terminal, "If someone leaves while v1.15.1 runs", {"LEAVER": stays.email},
                               answers=[(f"New password for {stays.email}: ", unkept),
                                        ("Repeat the password: ", unkept)])
        check(not _report(results), f"locking an account on v{PREVIOUS}:\n{_report(results)}")
        ways = (login(client, stays.email, stays.password).status_code, me(sessions[stays.email]), me(keys[stays.email]))
        check(ways == (401, 401, 401), f"their password, session and API key once locked: {ways}")

        # It refuses someone of a provider, whose key stops when they are in no workspace.
        refused = compose("exec", "-T", "modelbox-backend", "python", "-m", "app.cli", "reset-password", "--email",
                          idp_stays, "--revoke-api-keys", input_text=unkept + "\n")
        check(refused.returncode != 0 and "signs in through an identity provider" in refused.stderr, refused.stderr[-300:])
        reads = [client.get(f"/api/v1/model/{hr}", headers=keys[idp_stays]).status_code]
        user_id = sql_ok("SELECT user_id FROM users WHERE email = :'e';", variables={"e": idp_stays})
        removed = client.delete(f"/api/v1/workspaces/{home}/members/{user_id}", headers=owner)
        assert removed.status_code == 204, f"setup: removing them: HTTP {removed.status_code}"
        reads.append(client.get(f"/api/v1/model/{hr}", headers=keys[idp_stays]).status_code)
        check(reads[0] == 200 and reads[1] in (403, 404), f"their API key, in the workspace and removed from it: {reads}")


def _deactivated_people_stay_out(
    client: httpx.Client, guide: Guide, terminal: Terminal, provider: _Provider, people: tuple[Account, Account],
    federated: tuple[str, str], sessions: dict[str, dict[str, str]], keys: dict[str, dict[str, str]],
    me: Callable[[dict[str, str]], int], by_password: Callable[[Account], tuple[int, int]],
) -> None:
    """On the previous release, gone back to by the printed lines. Each pair is someone who was
    deactivated and someone who was not: what is refused to the first works for the second."""
    (left, stays), (idp_left, idp_stays) = people, federated
    # The guide says so: that release answers the password, and refuses the session it gives.
    check(by_password(left) == (200, 401), f"a deactivated person's password: {by_password(left)}")
    check((me(sessions[left.email]), me(keys[left.email])) == (401, 401), "their session or their API key works")
    check(me(keys[idp_left]) == 401, "the API key of a deactivated person of a provider works")
    open_ones = (by_password(stays), me(sessions[stays.email]), me(keys[stays.email]), me(keys[idp_stays]))
    assert open_ones == ((200, 200), 200, 200, 200), f"control: an open account is refused too: {open_ones}"
    locked = compose("exec", "-T", "modelbox-backend", "python", "-m", "app.cli", "reset-password", "--email",
                     left.email, "--revoke-api-keys", input_text="a-password-that-is-long\n")
    check(locked.returncode != 0 and "is deactivated. Nothing was changed." in locked.stderr, locked.stderr[-300:])

    reopened = "UPDATE users SET is_active = :'on' WHERE email IN (:'a', :'b');"
    who = {"a": left.email, "b": idp_left}
    with _configured(**provider.settings):
        tokens = (me(sessions[idp_left]), me(provider.signed_in(idp_left, 121)))
        check(tokens == (401, 401), f"a deactivated person's token from the provider, held and new: {tokens}")
        assert me(sessions[idp_stays]) == 200, "control: an open account of the provider is refused too"
        # Negative control: had going back reopened the accounts, these checks would see it.
        sql_ok(reopened, variables={**who, "on": "true"})
        assert me(provider.signed_in(idp_left, 122)) == 200, "control: a reopened account is not seen"
    assert by_password(left) == (200, 200), "control: a reopened account is not seen"
    sql_ok(reopened, variables={**who, "on": "false"})


def test_no_command_in_the_guide_was_left_unrun(guide: Guide) -> None:
    """Last in this file, which pytest runs in order."""
    check(_stopped_for_memory() == 0, "a process was stopped for want of memory in one of the tests above")
    check(guide.not_run() == [], f"commands in the guide that nothing ran: {[str(b) for b in guide.not_run()]}")
