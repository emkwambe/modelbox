"""The evidence scenario: one invented credit-union merger, in seven steps.

It drives ModelBox through its public API, writes a folder of artifacts per
step, and checks each one says what ``EVIDENCE_INDEX.md`` says it says. A check
that does not hold raises :class:`EvidenceError`, naming the step, and the pack
is not produced. Standard library only.

``run.py`` runs it against a fresh appliance. The backend's
``test_evidence_pack.py`` runs the same scenario against the application in
process, then again against an application that answers one step wrongly, and
requires that step to fail.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

HERE = Path(__file__).resolve().parent
SCHEMAS = HERE / "schemas"
INDEX = HERE / "EVIDENCE_INDEX.md"

QUESTION = "What identifies a member after the merger?"
HYPOTHESIS = ("member_no, as Example Legacy CU issued it: it is unique, it is never reused, and it is on every "
              "share account and loan.")
EVIDENCE = ("Example Legacy CU's schema: member_no is the primary key of member, and share_account and loan "
            "both reference it.")
#: The two AI controls (PL-010), as each running service must hold them.
AI_OFF = {"AIRGAPPED": "true", "MODELBOX_ALLOW_PROVIDER_CALLS": "0"}
SERVICES = ("modelbox-backend", "modelbox-worker")

#: Target table, target column, source table, source columns, rule for several.
MAPPED: tuple[tuple[str, str, str, tuple[str, ...], str | None], ...] = (
    ("Member", "MemberNumber", "member", ("member_no",), None),
    ("Member", "FullName", "member", ("first_name", "last_name"), "First name, one space, last name."),
    ("Member", "DateOfBirth", "member", ("birth_date",), None),
    ("Member", "JoinedOn", "member", ("joined_date",), None),
    ("Member", "BranchCode", "member", ("home_branch",), None),
    ("ShareAccount", "AccountNumber", "share_account", ("share_account_no",), None),
    ("ShareAccount", "MemberNumber", "share_account", ("member_no",), None),
    ("ShareAccount", "ShareType", "share_account", ("share_type",), None),
    ("ShareAccount", "CurrentBalance", "share_account", ("balance",), None),
    ("ShareAccount", "OpenedOn", "share_account", ("opened_date",), None),
    ("ShareAccount", "AccountStatus", "share_account", ("status",), None),
    ("Loan", "LoanNumber", "loan", ("loan_no",), None),
    ("Loan", "MemberNumber", "loan", ("member_no",), None),
    ("Loan", "PrincipalBalance", "loan", ("principal_balance",), None),
    ("Loan", "AnnualRate", "loan", ("annual_rate",), None),
    ("Loan", "OriginatedOn", "loan", ("originated_date",), None),
    ("Loan", "MaturesOn", "loan", ("maturity_date",), None),
)
UNMAPPED = ("Member", "EStatementConsent", "Example Legacy CU does not record consent. It must be collected.")
#: What example_core_cu_deployed.sql changes, and the rule that classifies each.
DRIFTS = [
    ("Loan", "MaturesOn", "column_removed", "breaking", "D3"),
    ("Member", "PreferredName", "column_added", "non-breaking", "D5"),
    ("ShareAccount", "AccountStatus", "description_changed", "informational", "D19"),
]


class EvidenceError(Exception):
    """A demonstration did not show what the index says it shows."""


@dataclass(frozen=True)
class Reply:
    status: int
    text: str

    def json(self) -> Any:
        return json.loads(self.text)


class Appliance(Protocol):
    """What the scenario needs. ``person`` is ``modeler`` or ``approver``."""

    workspace_id: str

    def request(self, method: str, path: str, person: str | None, *, params: dict[str, str] | None = None,
                body: Any = None, form: dict[str, str] | None = None, file: Path | None = None) -> Reply: ...

    def configuration(self) -> dict[str, dict[str, Any]]:
        """Per service: each AI control's value, and which provider keys are set (names, never values)."""
        ...

    def images(self) -> dict[str, str]:
        """Per service: the image its container runs. Raises if it is not the one asked for."""
        ...

    def ledger_rows(self) -> int:
        """Every row of the egress ledger, counted in the database, whatever workspace it belongs to."""
        ...


@dataclass
class Run:
    api: Appliance
    out: Path
    step: str = ""
    checks: list[tuple[str, str]] = field(default_factory=list)
    ids: dict[str, str] = field(default_factory=dict)
    #: The label of each export taken, in the order taken.
    labels: list[tuple[str, str]] = field(default_factory=list)

    def check(self, holds: bool, what: str, found: object = None) -> None:
        if not holds:
            raise EvidenceError(f"{self.step}: {what}: NOT shown" + ("" if found is None else f" (found {found!r})"))
        self.checks.append((self.step, what))

    def call(self, method: str, path: str, person: str | None, expect: int, **kwargs: Any) -> Reply:
        reply = self.api.request(method, path, person, **kwargs)
        if reply.status != expect:
            raise EvidenceError(f"{self.step}: {method} {path} answered {reply.status}, not {expect}: "
                                f"{reply.text[:300]}")
        return reply

    def write(self, path: str, text: str) -> None:
        target = self.out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")

    def write_json(self, path: str, value: Any) -> None:
        self.write(path, json.dumps(value, indent=2, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------------------
# The seven steps
# ---------------------------------------------------------------------------
def _import(run: Run, name: str, file: str, dialect: str, title: str) -> dict[str, Any]:
    imported = run.call("POST", "/api/v1/import/ddl", "modeler", 201, params={"workspace_id": run.api.workspace_id},
                        form={"dialect": dialect, "title": title}, file=SCHEMAS / file).json()
    run.ids[name] = imported["model_id"]
    for extension, kind in (("md", "markdown"), ("json", "json")):
        report = run.call("GET", f"/api/v1/model/{imported['model_id']}/import-report", "modeler", 200,
                          params={"format": kind})
        run.write(f"01-import/{name}_import_report.{extension}", report.text)
    stored: dict[str, Any] = report.json()  # the JSON report, read last
    return stored


def step_1_import(run: Run) -> None:
    for name, file, dialect, title in (
        ("example_legacy_cu", "example_legacy_cu.sql", "postgres", "Example Legacy CU (invented)"),
        ("example_core_cu", "example_core_cu.sql", "tsql", "Example Core CU (invented)"),
    ):
        report = _import(run, name, file, dialect, title)
        counts = report["reconciliation"]
        run.check(report["status"] == "reconciled" and counts["gaps"] == [], f"{title} imports reconciled, with no gap",
                  report["status"])
        run.check(counts["source"]["tables"] == counts["imported"]["tables"] and counts["source"]["tables"]["count"] == 3,
                  f"{title}: every count taken from the file matches what was imported, three tables", counts)

    report = _import(run, "unreadable_statement", "example_legacy_cu_unreadable.sql", "postgres",
                     "Example Legacy CU extract, one unreadable statement (invented)")
    lines = (SCHEMAS / "example_legacy_cu_unreadable.sql").read_text(encoding="utf-8").splitlines()
    at = next(i for i, line in enumerate(lines, 1) if "teller_drawer" in line)
    run.check(report["status"] == "unreconciled", "a file with an unreadable statement is saved unreconciled",
              report["status"])
    named = run.out / "01-import" / "unreadable_statement_import_report.md"
    said = [line for line in named.read_text(encoding="utf-8").splitlines()
            if f"line {at}" in line and "teller_drawer" in line]
    run.check(said != [], f"the report names the unreadable statement by its line, {at}")


def _export_model(run: Run, folder: str) -> dict[str, dict[str, Any]]:
    """Example Core CU as PostgreSQL DDL and as dbt, into ``06-exports/<folder>/``."""
    labels = {}
    for kind in ("ddl", "dbt"):
        exported = run.call("GET", f"/api/v1/model/{run.ids['example_core_cu']}/export", "modeler", 200,
                            params={"format": kind, "dialect": "postgres"}).json()
        for name, text in exported["files"].items():
            run.write(f"06-exports/{folder}/{kind}/{name}", text)
        label = exported["approval"]["label"]
        carriers = [text for name, text in exported["files"].items() if kind == "ddl" or name.endswith("schema.yml")]
        run.check(carriers != [] and all(f"Approval: {label}" in text for text in carriers),
                  f"the {kind} files say what the response says: {label}")
        labels[kind] = exported["approval"]
    return labels


def step_2_decision(run: Run) -> None:
    opened = run.call("POST", f"/api/v1/workspaces/{run.api.workspace_id}/decisions", "modeler", 201, body={
        "question": QUESTION, "blocking": True,
        "elements": [{"model_id": run.ids["example_core_cu"], "entity_name": "Member", "column_name": "MemberNumber"}],
    }).json()
    path = f"/api/v1/decisions/{opened['decision_id']}"
    proposed = run.call("POST", f"{path}/proposals", "modeler", 200, body={"hypothesis": HYPOTHESIS}).json()
    run.call("POST", f"{path}/evidence", "modeler", 200, body={"kind": "document", "ref_text": EVIDENCE})
    run.call("PUT", f"{path}/domain-owner", "modeler", 200, body={"domain_owner": "Member Services"})
    accepts = next(e["event_id"] for e in proposed["events"] if e["kind"] == "proposed")
    run.call("POST", f"{path}/decide", "modeler", 200, body={"accepts": accepts})

    agenda = run.call("GET", f"/api/v1/workspaces/{run.api.workspace_id}/decisions/export", "modeler", 200,
                      params={"scope": "open", "format": "markdown"}).text
    run.write("02-decision/open_decisions_agenda.md", agenda)
    run.check(QUESTION in agenda, "until it is signed off, the decision is on the agenda of open decisions")

    # Step 6 shows this export beside the final one. The model itself is approved
    # here, so that the open decision is the only thing keeping it a draft.
    run.call("POST", f"/api/v1/model/{run.ids['example_core_cu']}/approve", "approver", 204)
    drafts = _export_model(run, "draft")
    for kind, approval in drafts.items():
        run.check(approval["label"] == "draft: open decisions 1"
                  and [d["title"] for d in approval["open_blocking_decisions"]] == [QUESTION],
                  f"with the decision open, the {kind} export is a draft and names the decision", approval["label"])
        run.labels.append((f"{kind}, the decision still open", approval["label"]))

    members = run.call("GET", f"/api/v1/workspaces/{run.api.workspace_id}/members", "modeler", 200).json()
    refused = run.api.request("POST", f"{path}/sign-off", "modeler", body={})
    run.write_json("02-decision/own_sign_off_refused.json", {
        "what_this_is": "The person who proposed and recorded the decision tries to sign it off. That person is the "
                        "workspace's OWNER, its highest role.",
        "workspace_members": [{"email": m["email"], "role": m["role"]} for m in members],
        "request": f"POST {path}/sign-off", "response_status": refused.status, "response": refused.json()})
    run.check(refused.status == 403, "whoever shaped the decision is refused its sign-off, an OWNER included",
              refused.status)

    settled = run.call("POST", f"{path}/sign-off", "approver", 200, body={}).json()
    run.check(settled["settled_by"] == "sign_off", "a second person signs it off", settled["settled_by"])
    history = {}
    for extension, kind in (("md", "markdown"), ("json", "json")):
        history[kind] = run.call("GET", f"{path}/export", "modeler", 200, params={"format": kind}).text
        run.write(f"02-decision/decision_history.{extension}", history[kind])
    kinds = [e["kind"] for e in json.loads(history["json"])["decisions"][0]["events"]]
    run.check(kinds == ["opened", "proposed", "evidence_added", "domain_owner_changed", "decided", "signed_off"],
              "the exported history holds every event, in order", kinds)
    run.check(HYPOTHESIS in json.loads(history["json"])["decisions"][0]["events"][1]["payload"]["hypothesis"],
              "the history carries the answer as it was proposed")


def _export_mapping(run: Run, path: str, *kinds: str) -> dict[str, Any]:
    """The mapping as each of ``kinds``, to ``path`` with that extension; its approval."""
    exported: dict[str, Any] = {}
    for kind in kinds:
        exported = run.call("GET", f"/api/v1/mappings/{run.ids['mapping']}/export", "modeler", 200,
                            params={"format": kind}).json()
        run.write(f"{path}.{'md' if kind == 'markdown' else kind}", exported["content"])
    return {**exported["approval"], "content": exported["content"]}


def _completeness(mapped: int, unmapped: int, silent: int) -> str:
    return f"{mapped} of {len(MAPPED) + 1} target columns mapped, {unmapped} explicitly unmapped, {silent} silent"


def step_3_mapping(run: Run) -> None:
    made = run.call("POST", f"/api/v1/model/{run.ids['example_core_cu']}/mappings", "modeler", 201, body={
        "source_model_id": run.ids["example_legacy_cu"], "title": "Example Legacy CU to Example Core CU",
        "source_system": "Example Legacy CU", "target_system": "Example Core CU"}).json()
    run.ids["mapping"] = made["document"]["document_id"]
    path = f"/api/v1/mappings/{run.ids['mapping']}"
    for entity, column, source, columns, rule in MAPPED:
        run.call("POST", f"{path}/entries", "modeler", 201, body={
            "target": {"entity": entity, "column": column}, "kind": "mapped",
            "sources": [{"entity": source, "column": c} for c in columns],
            "fields": {"rule_description": rule} if rule else {}})

    said = _completeness(len(MAPPED), 0, 1)
    run.check(said in _export_mapping(run, "03-mapping/with_one_column_silent", "markdown")["content"],
              f"a target column nobody has accounted for is counted: {said}")
    refused = run.api.request("POST", f"{path}/approve", "approver", body={})
    run.write_json("03-mapping/incomplete_mapping_refused.json", {
        "what_this_is": "An approver tries to approve the mapping while one target column is silent.",
        "request": f"POST {path}/approve", "response_status": refused.status, "response": refused.json()})
    run.check(refused.status == 409, "a mapping with a silent column cannot be approved", refused.status)

    entity, column, why = UNMAPPED
    run.call("POST", f"{path}/entries", "modeler", 201, body={
        "target": {"entity": entity, "column": column}, "kind": "not_yet_mapped", "fields": {"rule_description": why}})
    said = _completeness(len(MAPPED), 1, 0)
    for kind in ("csv", "json", "markdown"):
        content = _export_mapping(run, "03-mapping/mapping", kind)["content"]
        run.check(said in content, f"the {kind} export accounts for every target column: {said}")


def step_4_approval(run: Run) -> None:
    target, path = f"/api/v1/model/{run.ids['example_core_cu']}", f"/api/v1/mappings/{run.ids['mapping']}"
    states: list[tuple[str, str]] = []

    refused = run.api.request("POST", f"{path}/approve", "modeler", body={})
    run.write_json("04-approval/own_approval_refused.json", {
        "what_this_is": "The person who wrote the mapping, the workspace's OWNER, tries to approve it.",
        "request": f"POST {path}/approve", "response_status": refused.status, "response": refused.json()})
    run.check(refused.status == 403, "whoever wrote the mapping is refused its approval", refused.status)

    def export(name: str, when: str, *, final: bool, contains: str | None = None) -> dict[str, Any]:
        approval = _export_mapping(run, f"04-approval/{name}", "markdown")
        run.check(approval["final"] is final and (contains is None or contains in approval["label"]),
                  f"{when}, the mapping export reads {'final' if final else 'draft'}", approval["label"])
        states.append((when, approval["label"]))
        return approval

    run.call("POST", f"{path}/approve", "approver", 200, body={})
    export("1_approved", "approved by a second person", final=True)

    model = run.call("GET", target, "modeler", 200).json()
    balance = next(c for e in model["entities"] if e["entity_name"] == "ShareAccount"
                   for c in e["columns"] if c["name"] == "CurrentBalance")
    before = balance["data_type"]
    balance["data_type"] = before.replace("12", "14")
    balance["source_data_type"] = balance["source_data_type"].replace("12", "14")  # the type as declared
    assert balance["data_type"] != before, "the change must be a change"
    run.call("PUT", f"{target}/graph", "modeler", 200,
             body={"entities": model["entities"], "relationships": model["relationships"]})
    change = f"ShareAccount.CurrentBalance changes from {before} to {balance['data_type']}"
    lapsed = export("2_after_the_type_change", f"after {change}", final=False,
                    contains="mapping document approval lapsed (target model schema changed)")
    run.check(lapsed["lapsed"] == ["target model schema changed"], "the export names what changed", lapsed["lapsed"])

    run.call("POST", f"{path}/approve", "approver", 200, body={})
    export("3_approved_again", "approved again, against the changed schema", final=True)
    run.call("PATCH", target, "modeler", 200, body={"title": "Example Core CU, member platform (invented)"})
    export("4_after_a_retitle", "after the target model is only retitled", final=True)
    run.check("since retitled" in (run.out / "04-approval/4_after_a_retitle.md").read_text(encoding="utf-8"),
              "a retitle leaves the approval standing, and is noted")
    run.write("04-approval/before_and_after.md", _table(
        "The mapping's approval, before and after each change", ("When", "The export's label"), states))


def step_5_drift(run: Run) -> None:
    for extension, kind in (("md", "markdown"), ("json", "json")):
        report = run.call("POST", f"/api/v1/model/{run.ids['example_core_cu']}/drift", "modeler", 200,
                          form={"dialect": "tsql", "format": kind}, file=SCHEMAS / "example_core_cu_deployed.sql").json()
        (content,) = report["files"].values()
        run.write(f"05-drift/drift_report.{extension}", content)
    found = sorted((d["table"], d["column"], d["kind"], d["class"], d["rule"]) for d in json.loads(content)["drifts"])
    run.check(found == DRIFTS, "the drift report finds the three changes, no other, and classifies each", found)


def step_6_exports(run: Run) -> None:
    changed = _export_model(run, "changed_since_approval")
    for kind, approval in changed.items():
        run.check(approval["label"].startswith("draft: not approved at version"),
                  f"after the schema change, the {kind} export is a draft again", approval["label"])
        run.labels.append((f"{kind}, the model changed since its approval", approval["label"]))
    run.call("POST", f"/api/v1/model/{run.ids['example_core_cu']}/approve", "approver", 204)
    for kind, approval in _export_model(run, "final").items():
        run.check(approval["label"] == "final; rendered for postgres",
                  f"signed off and approved, the {kind} export is final", approval["label"])
        run.labels.append((f"{kind}, the decision signed off and the model approved", approval["label"]))
    run.write("06-exports/labels.md", _table("What each export said about itself", ("Export", "Label"), run.labels))


def step_7_egress(run: Run) -> None:
    health = run.call("GET", "/api/health", None, 200).json()
    services = run.api.configuration()
    run.check(health["airgapped"] is True, "the appliance says it is air-gapped", health.get("airgapped"))
    for service in SERVICES:
        run.check(services[service]["controls"] == AI_OFF, f"{service} has AI switched off by both controls",
                  services[service]["controls"])
        run.check(services[service]["provider_keys_set"] == [], f"{service} holds no provider key",
                  services[service]["provider_keys_set"])
    run.write_json("07-egress/configuration.json", {
        "what_this_is": "Read from the running containers. AIRGAPPED removes every cloud provider from routing; "
                        "MODELBOX_ALLOW_PROVIDER_CALLS=0 makes the gateway refuse before it builds a client. "
                        "Provider keys are listed by name, never by value.",
        "health": {k: health[k] for k in ("status", "version", "airgapped")}, "services": services})

    asked = run.call("POST", "/api/v1/jobs/synthesize", "modeler", 202, body={
        "content": "Members hold share accounts and loans.", "workspace_id": run.api.workspace_id,
        "llm_override": "anthropic_cloud"}).json()
    job = run.call("GET", asked["poll_url"], "modeler", 200).json()
    deadline = time.monotonic() + 60
    while job["status"] in ("PENDING", "PROCESSING") and time.monotonic() < deadline:
        time.sleep(0.5)
        job = run.call("GET", asked["poll_url"], "modeler", 200).json()
    run.write_json("07-egress/ai_request_refused.json", {
        "what_this_is": "The one AI request of the run, naming a cloud provider, made to show that it is refused.",
        "request": "POST /api/v1/jobs/synthesize", "job": job})
    run.check(job["status"] == "FAILED" and "calls to AI providers are turned off on this appliance" in job["error"],
              "an AI request that names a cloud provider is refused, and says calls are turned off", job)
    run.check(not job["provider"] and not job["also_contacted"], "the refused request contacted no provider", job)

    ledger = run.call("GET", "/api/v1/egress/events", "modeler", 200).json()
    rows = run.api.ledger_rows()
    run.write_json("07-egress/egress_ledger.json", {
        "what_this_is": "The egress ledger after every step, as the API returns it, and its row count read from the "
                        "database, whatever workspace a row belongs to.",
        "rows_in_the_database": rows, "ledger": ledger})
    run.check(ledger == {"events": [], "total": 0, "unattributed": 0} and rows == 0,
              "the egress ledger holds no request to an AI provider, for the whole run", (ledger["total"], rows))


STEPS: tuple[tuple[str, Callable[[Run], None]], ...] = (
    ("step 1, import", step_1_import), ("step 2, decision", step_2_decision), ("step 3, mapping", step_3_mapping),
    ("step 4, approval", step_4_approval), ("step 5, drift", step_5_drift), ("step 6, exports", step_6_exports),
    ("step 7, egress", step_7_egress),
)


# ---------------------------------------------------------------------------
# The index, and the record of the run
# ---------------------------------------------------------------------------
def _table(title: str, heads: tuple[str, str], rows: list[tuple[str, str]]) -> str:
    lines = [f"# {title}", "", f"| {heads[0]} | {heads[1]} |", "| :-- | :-- |", *(f"| {a} | {b} |" for a, b in rows)]
    return "\n".join(lines) + "\n"


def images_page(images: dict[str, str]) -> str:
    return _table("The images this run used", ("Service", "Image"), sorted(images.items()))


#: A link to an artifact: into a step's folder, or to a page beside the index.
_LINK = re.compile(r"\]\((?!https?://)([^)]+)\)")


def index_problems(index: str, out: Path) -> list[str]:
    """Every way ``index`` and the artifacts in ``out`` disagree. A buyer's
    question needs an artifact, a Proof Log entry and a limit; a linked artifact
    exists and is not empty; and no artifact is missing from the index."""
    problems, linked = [], set()
    questions = [line for line in index.splitlines() if re.match(r"\| \d+ \|", line)]
    if not questions:
        problems.append("the index asks no question")
    for line in questions:
        _, rank, question, artifacts, entries, limit, _ = (cell.strip() for cell in line.split("|"))
        if not (question and _LINK.search(artifacts) and re.search(r"PL-\d{3}", entries) and limit):
            problems.append(f"question {rank} lacks an artifact, a Proof Log entry or a limit")
    for link in _LINK.findall(index):
        target = out / link
        files = [p for p in target.rglob("*") if p.is_file()] if target.is_dir() else [target]
        if not files or not all(p.is_file() and p.stat().st_size for p in files):
            problems.append(f"{link} is linked, and is missing or empty")
        linked.update(p.resolve() for p in files)
    for path in sorted(p for p in out.rglob("*") if p.is_file()):
        if path.resolve() not in linked and path.name != INDEX.name:
            problems.append(f"{path.relative_to(out).as_posix()} is not in the index")
    return problems


def run_scenario(api: Appliance, out: Path) -> Run:
    """Every step, the record of what was checked, and the index beside it."""
    run = Run(api, out)
    run.write("IMAGES.md", images_page(api.images()))
    for name, step in STEPS:
        run.step = name
        step(run)
    version = json.loads((out / "07-egress/configuration.json").read_text(encoding="utf-8"))["health"]["version"]
    run.write("CHECKS.md", _table(f"What this run checked, on ModelBox {version}", ("Step", "Shown"), run.checks))
    index = INDEX.read_text(encoding="utf-8")
    run.write(INDEX.name, index)
    problems = index_problems(index, out)
    if problems:
        raise EvidenceError("the index: " + "; ".join(problems))
    return run
