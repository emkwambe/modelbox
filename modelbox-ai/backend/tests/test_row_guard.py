"""Text that holds rows of data is refused before it is stored or sent to a provider.

Four routes take text that a person wrote and a provider is given: a draft as a
job, a draft in the request, a transform's options and the tutor's conversation.
Each is driven over HTTP with real credentials against a gateway that records
every prompt, so "not sent" means that no prompt was made.

* Each kind of statement is refused on each route: status 422, a message with
  the kind and the line, nothing of the text in the answer, the database or the
  log, and one audit event that says who, where and what kind.
* A job queued by an earlier release is checked again before the worker sends it.
* Text with no rows is sent: plain DDL, DDL whose definitions hold literals (a
  default, a CHECK), the shipped requirements, and ordinary sentences.

Negative controls: with the check finding nothing, the same rows are in the
prompt on every route, as they were before there was a check; and with a check
that refuses every literal, the DDL that must pass is refused.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from httpx import Response
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_llm_gateway
from app.api.v1.endpoints.jobs import get_job_enqueuer
from app.models.metadata_store import (
    AuditEvent,
    Base,
    DataModel,
    SynthesisJob,
    TrainerAssignment,
)
from app.schemas.data_model import (
    ColumnSchema,
    EntitySchema,
    SocraticStepResponse,
    SynthesizedModel,
)
from app.services.job_service import JobService
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent / "fixtures"

#: In a row, and in nothing else.
ROW = "Quillfeather"

#: Text that carries rows or values: what it is called, the line it is on, and the text.
ROWS: dict[str, tuple[str, int, str]] = {
    "insert": ("an INSERT statement", 2,
               f"CREATE TABLE member (no INT);\nINSERT INTO member (no, name) VALUES (7, '{ROW}');"),
    "insert, SQL Server's script": ("an INSERT statement", 1,
                                    f"INSERT [dbo].[Member] ([No], [Name]) VALUES (7, N'{ROW}')"),
    "insert from a select": ("an INSERT statement", 1, f"insert into member select 7, '{ROW}'"),
    "insert, in a comment": ("an INSERT statement", 1, f"-- INSERT INTO member VALUES (7, '{ROW}');"),
    "insert, a comment between": ("an INSERT statement", 1, f"INSERT INTO /* all */ member VALUES (7, '{ROW}');"),
    "merge": ("an INSERT statement", 2, (
        f"MERGE INTO member m USING s ON (m.no = s.no)\nWHEN NOT MATCHED THEN INSERT (no, name) VALUES (7, '{ROW}');")),
    "copy": ("a COPY statement", 1, f"COPY public.member (no, name) FROM stdin;\n7\t{ROW}\n\\.\n"),
    "copy, its rows only": ("a COPY statement", 2, f"7\t{ROW}\n\\.\n"),
    "values": ("a VALUES list", 1, f"VALUES (7, '{ROW}'), (8, 'x')"),
    "values, its rows only": ("a VALUES list", 1, f"(7, '{ROW}'),\n(8, 'x');"),
    "update": ("an UPDATE statement", 1, f"UPDATE member SET name = '{ROW}' WHERE no = 7;"),
    "select of literals": ("rows written as SELECT", 1, f"SELECT 7 AS no, '{ROW}' AS name UNION ALL SELECT 8, 'x'"),
    "query": ("a query with a literal value", 1, f"SELECT * FROM member WHERE name = '{ROW}'"),
    "delete": ("a query with a literal value", 1, f"DELETE FROM member WHERE name = '{ROW}'"),
}

PLAIN_DDL = ("CREATE TABLE member (no INT PRIMARY KEY, name VARCHAR(40) NOT NULL);\n"
             "CREATE TABLE loan (no INT PRIMARY KEY, member_no INT REFERENCES member (no), amount NUMERIC(12,2));")
#: Every literal here is in a definition: a rule of the schema, the same for every row.
DEFINITIONS = ("CREATE TABLE member (no INT PRIMARY KEY, branch VARCHAR(9) DEFAULT 'MAIN', points INT DEFAULT 0,\n"
               "  status CHAR(1) CHECK (status IN ('A', 'C')), CHECK (points >= 0));\n"
               "COMMENT ON COLUMN member.status IS 'A is active; C is closed';\n"
               "CREATE TABLE y24 PARTITION OF loan FOR VALUES FROM ('2024-01-01') TO ('2025-01-01');\n"
               "CREATE INDEX active ON member (no) WHERE status = 'A';\n"
               "CREATE VIEW open_member AS\nSELECT no FROM member\nWHERE status = 'A';")
SENTENCES = [
    "Tellers insert into orders the date and the branch, then select a product.",
    "Status takes one of the values ('A', 'C'). Copy orders from the legacy system nightly.",
    "Merge accounts using the member number, and update balances set by the branch.",
    "Report revenue where status = 'active' and amount > 100, for the year 2024.",
]


class _Gateway:
    """Records every prompt, and answers in the form asked for."""

    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def structured_completion(self, *_: Any, prompt: str, response_model: type[Any], **__: Any) -> Any:
        self.prompts.append(prompt)
        if response_model is SocraticStepResponse:
            return SocraticStepResponse(next_question="What is one row?")
        return SynthesizedModel(paradigm="3NF", entities=[EntitySchema(  # type: ignore[arg-type]
            entity_name="member", entity_type="TABLE", description="People.",  # type: ignore[arg-type]
            columns=[ColumnSchema(name="no", data_type="INT", is_primary_key=True, description="Key.")])])


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for s in sqlite_session(monkeypatch):
        yield s


@pytest_asyncio.fixture
async def world(session: AsyncSession) -> dict[str, Any]:
    member = await make_user(session, "member@example.com")
    workspace = await make_workspace(session, "W", {member: "MEMBER"})
    model = DataModel(workspace_id=workspace.workspace_id, title="Ledger", target_dialect="postgres")
    assignment = TrainerAssignment(workspace_id=workspace.workspace_id, title="Grain", description="Find it.",
                                   expected_graph_invariants={})
    session.add_all([model, assignment])
    await session.commit()
    return {"member": member, "workspace": str(workspace.workspace_id), "model": str(model.model_id),
            "assignment": str(assignment.assignment_id), "gateway": _Gateway(), "queued": []}


#: Each route that is given a person's text: its path and body, and the feature the audit trail names.
ROUTES: dict[str, tuple[str, Any]] = {
    "job": ("synthesis", lambda w, t: ("/jobs/synthesize", {"content": t, "workspace_id": w["workspace"]})),
    "draft": ("synthesis", lambda w, t: (
        "/model/synthesize", {"content": t, "source_type": "raw_ddl", "workspace_id": w["workspace"]})),
    "transform": ("transform", lambda w, t: (
        f"/model/{w['model']}/transform-paradigm",
        {"target_paradigm": "3NF", "options": {"notes": {"for the modeller": ["keep the keys", t]}}})),
    "tutor": ("tutor", lambda w, t: (
        "/trainer/socratic/step", {"assignment_id": w["assignment"], "conversation_history": [
            {"role": "user", "content": "Where do I start?"}, {"role": "user", "content": t}]})),
}


async def _ask(session: AsyncSession, w: dict[str, Any], route: str, given: str) -> Response:
    """Send ``given`` on ``route``; a job is also run, as the worker would run it."""
    path, body = ROUTES[route][1](w, given)
    overrides = {get_llm_gateway: lambda: w["gateway"], get_job_enqueuer: lambda: w["queued"].append}
    async with real_client(session, overrides) as c:  # type: ignore[arg-type]
        response = await c.post(f"/api/v1{path}", json=body, headers=bearer(w["member"]))
    for job in (await session.execute(select(SynthesisJob.job_id))).scalars().all():
        await JobService.process_job(session, w["gateway"], job)
    return response


def _in_a_prompt(given: str, prompt: str) -> bool:
    """A transform's options are written as a Python value, so its text is escaped."""
    return given in prompt or repr(given)[1:-1] in prompt or given.replace("\n", "\\n") in prompt


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("kind", ROWS)
async def test_text_that_holds_rows_is_refused_and_not_sent(session, world, route: str, kind: str) -> None:
    what, line, given = ROWS[kind]
    response = await _ask(session, world, route, given)
    assert world["gateway"].prompts == [], "it was sent"
    assert response.status_code == 422, f"{response.status_code}: {response.text}"
    detail = response.json()["detail"]
    assert detail.startswith("Not sent to an AI provider: ")
    assert f"{what} (line {line})" in detail
    assert "use Import: it reads the structure and keeps none of the rows" in detail
    assert ROW not in response.text
    assert world["queued"] == []


@pytest.mark.parametrize("route", ROUTES)
async def test_a_refusal_is_audited_and_its_text_is_kept_nowhere(
    session, world, caplog: pytest.LogCaptureFixture, route: str,
) -> None:
    with caplog.at_level(logging.DEBUG):
        await _ask(session, world, route, ROWS["insert"][2])
    session.expire_all()
    events = (await session.execute(select(AuditEvent).where(AuditEvent.outcome == "DENIED"))).scalars().all()
    assert [(e.action, e.actor_email, str(e.workspace_id), e.resource_type, e.detail) for e in events] == [(
        "PROMPT_REFUSED", "member@example.com", world["workspace"], "prompt",
        {"feature": ROUTES[route][0], "found": "an INSERT statement", "line": 2})]
    stored = {t: str((await session.execute(text(f'SELECT * FROM "{t}"'))).all()) for t in Base.metadata.tables}
    assert "PROMPT_REFUSED" in stored["audit_event"], "precondition: the rows of the database were read"
    assert [t for t, rows in stored.items() if ROW in rows] == []
    assert ROW not in caplog.text


async def test_a_job_queued_by_an_earlier_release_is_checked_before_it_is_sent(session, world) -> None:
    job = SynthesisJob(workspace_id=uuid.UUID(world["workspace"]), user_id=world["member"].user_id, status="PENDING",
                       prompt=ROWS["copy"][2], paradigm="3NF", dialect="postgres")
    session.add(job)
    await session.commit()
    assert await JobService.process_job(session, world["gateway"], job.job_id) == "FAILED"
    assert world["gateway"].prompts == []
    assert job.error_message is not None and "a COPY statement (line 1)" in job.error_message
    assert ROW not in job.error_message
    events = (await session.execute(select(AuditEvent.action, AuditEvent.outcome))).all()
    assert [tuple(e) for e in events] == [("PROMPT_REFUSED", "DENIED")]


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("given", [PLAIN_DDL, DEFINITIONS, *SENTENCES],
                         ids=["plain DDL", "literals in definitions", *(s[:20] for s in SENTENCES)])
async def test_text_without_rows_is_sent_as_it_was_given(session, world, route: str, given: str) -> None:
    response = await _ask(session, world, route, given)
    assert response.status_code in (200, 201, 202), response.text
    assert any(_in_a_prompt(given, p) for p in world["gateway"].prompts), world["gateway"].prompts


@pytest.mark.parametrize("given", [
    f"no,name,joined\n7,{ROW},2020-01-01", f'[{{"no": 7, "name": "{ROW}"}}]', f"The member {ROW} joined in 2020.",
    f"-- {ROW}, member 7, joined in 2020\nCREATE TABLE member (no INT);",
    f"CREATE TABLE member (no INT);\nCOMMENT ON TABLE member IS 'For example {ROW}, joined 2020-01-01';"],
    ids=["CSV", "JSON", "a sentence", "a comment", "a comment statement"])
async def test_the_limit_data_that_is_not_sql_is_not_recognised(session, world, given: str) -> None:
    await _ask(session, world, "job", given)
    assert any(ROW in p for p in world["gateway"].prompts)


# ---------------------------------------------------------------------------
# Negative controls
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("route", ROUTES)
async def test_negative_control_without_the_check_the_rows_are_sent(
    session, world, monkeypatch: pytest.MonkeyPatch, route: str,
) -> None:
    from app.services import row_guard

    monkeypatch.setattr(row_guard, "find", lambda _: None)
    response = await _ask(session, world, route, ROWS["insert"][2])
    assert response.status_code in (200, 201, 202), response.text
    assert any(ROW in p for p in world["gateway"].prompts), "the rows were not in a prompt"


async def test_negative_control_a_check_that_refuses_every_literal_refuses_a_definition(
    session, world, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import row_guard

    monkeypatch.setattr(row_guard, "_STATEMENTS", (("a literal", re.compile("'")),))
    assert (await _ask(session, world, "job", PLAIN_DDL)).status_code == 202
    assert (await _ask(session, world, "job", DEFINITIONS)).status_code == 422


# ---------------------------------------------------------------------------
# Real files, and hostile ones
# ---------------------------------------------------------------------------
#: Its functions insert rows, so a person must take them out or import it.
_INSERTS_IN_A_FUNCTION = {"ddl/postgres/pagila.sql", "ddl_drift/postgres/pagila.sql"}


def test_real_schema_files_and_the_shipped_requirements_pass() -> None:
    from app.services.row_guard import find

    files = [p for folder in ("ddl", "ddl_drift", "ddl_mappings") for p in sorted((FIXTURES / folder).rglob("*.sql"))]
    assert len(files) > 10, "precondition: the schema files are there"
    refused = {p.relative_to(FIXTURES).as_posix() for p in files
               if find(p.read_text(encoding="utf-8-sig", errors="replace")) is not None}
    assert refused == _INSERTS_IN_A_FUNCTION
    library = (ROOT / "frontend" / "src" / "lib" / "templates.ts").read_text(encoding="utf-8")
    assert library.count("rawPrompt:") >= 6, "precondition: the requirements are in the file"
    assert find(library) is None


@pytest.mark.parametrize("repeated", ["INSERT INTO a (", "SELECT a FROM b WHERE\n", "(1,\n", "VALUES (", "/*", "\n",
                                      "UPDATE a . ", "INSERT INTO a ('"])
def test_a_long_text_is_read_in_time_that_grows_with_its_length(repeated: str) -> None:
    import time

    from app.services.row_guard import find

    began = time.perf_counter()
    find(repeated * (300_000 // len(repeated)))
    assert time.perf_counter() - began < 10, "about 0.3 seconds when written"
