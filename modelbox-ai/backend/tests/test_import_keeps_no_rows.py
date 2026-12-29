"""An import keeps a file's definitions, and none of the rows it may also hold.

An export taken without a schema-only option carries rows: ``INSERT``
statements, or the lines under a ``COPY … FROM stdin``. Each file here holds a
definition before its rows and one after them. Both must be imported, and no
value of a row may be in the model, in the reconciliation report, or in any
table of the database.

What a definition itself says is kept, and is not a row: a default, a CHECK
list, a description. The last test holds that boundary.

Reading a connected database is held to its catalog by the statements in
``introspection.py``: each reads a catalog view, and none a table.

Negative control: a report that quotes a statement's first six words, whatever
it is, and every file's rows are found.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.metadata_store import Base
from app.services import introspection
from app.services.ddl_import import splitter
from app.services.ddl_import.importer import import_ddl
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)

#: In every row below, and in nothing else.
VALUES = ("Quillfeather", "71190437")

_BEFORE = "CREATE TABLE member (name VARCHAR(40), member_no INT);\n"
_AFTER = "\nCREATE TABLE loan (loan_no INT);\n"

FILES: dict[str, tuple[str, str]] = {
    "postgres, insert": ("postgres", f"{_BEFORE}INSERT INTO member VALUES ('Quillfeather', 71190437);{_AFTER}"),
    "postgres, copy": ("postgres", (
        f"{_BEFORE}COPY member (name, member_no) FROM stdin;\n"
        "Quillfeather\t71190437\nO'Quillfeather; Ann\t71190437\nCREATE TABLE Quillfeather\t1\n\\.\n"
        f"{_AFTER}")),
    "postgres, a select": ("postgres", f"{_BEFORE}SELECT 'Quillfeather', 71190437;{_AFTER}"),
    "postgres, a view of constants": (
        "postgres", f"{_BEFORE}CREATE VIEW v AS SELECT 'Quillfeather' AS n;{_AFTER}"),
    "oracle, insert": ("oracle", (
        "CREATE TABLE member (name VARCHAR2(40), member_no NUMBER);\n"
        "REM INSERTING into Quillfeather\nSET DEFINE OFF;\n"
        "Insert into member (name,member_no) values ('Quillfeather',71190437);\n"
        "CREATE TABLE loan (loan_no NUMBER);\n")),
    "oracle, a block": ("oracle", (
        "CREATE TABLE member (name VARCHAR2(40), member_no NUMBER);\n"
        "BEGIN INSERT INTO member VALUES ('Quillfeather', 71190437); END;\n/\n"
        "CREATE TABLE loan (loan_no NUMBER);\n")),
    "snowflake, insert": ("snowflake", (
        f"{_BEFORE}INSERT INTO member SELECT 'Quillfeather', 71190437;{_AFTER}")),
    "tsql, insert": ("tsql", (
        "CREATE TABLE member (name NVARCHAR(40), member_no INT)\nGO\n"
        "INSERT [dbo].[member] VALUES (N'Quillfeather', 71190437)\nGO\n"
        "SET NOCOUNT ON INSERT member VALUES ('Quillfeather', 71190437)\nGO\n"
        "DROP TABLE x INSERT member VALUES ('Quillfeather', 71190437)\nGO\n"
        "EXEC add_member 'Quillfeather', 71190437\nGO\n"
        "UPDATE member SET name='Quillfeather'\nGO\n"
        "CREATE TABLE loan (loan_no INT)\nGO\n")),
}


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for s in sqlite_session(monkeypatch):
        yield s


def _kept(dialect: str, ddl: str) -> str:
    """Everything an import returns, once both definitions are shown to be in it."""
    result = import_ddl(ddl.encode("utf-8"), dialect, "dump.sql")
    assert result.model is not None, result.report
    names = {e.entity_name.lower() for e in result.model.entities}
    assert names == {"member", "loan"}, f"a definition was lost or a row was read as one: {names}"
    return json.dumps(result.report) + result.model.model_dump_json()


def _found(kept: str) -> list[str]:
    return [value for value in VALUES if value in kept]


@pytest.mark.parametrize("name", FILES)
def test_no_value_of_a_row_is_in_what_an_import_returns(name: str) -> None:
    assert _found(_kept(*FILES[name])) == []


def test_a_file_with_rows_still_reconciles_and_its_statements_are_still_listed() -> None:
    result = import_ddl(FILES["postgres, copy"][1].encode("utf-8"), "postgres", "dump.sql")
    assert result.status == "reconciled", result.report
    assert [i["statement"] for i in result.report["not_imported"]] == ["COPY member"]


@pytest.mark.parametrize(("dialect", "ddl", "reason"), [
    ("tsql", "CREATE TABLE loan (loan_no INT) INSERT loan VALUES ('Quillfeather', 71190437)", "opaque Command"),
    ("tsql", "CREATE TABLE loan (loan_no INT) INSERT loan VALUES ('Quillfeather', 71190437, 'x", "is not closed"),
    ("tsql", "DROP TABLE x EXEC add_loan 71190437 CREATE TABLE loan (loan_no INT)", ""),
    ("postgres", "CREATE TABLE loan AS SELECT 'Quillfeather' AS n, 71190437 AS m;", ""),
])
def test_a_statement_that_fails_is_reported_without_its_values(dialect: str, ddl: str, reason: str) -> None:
    result = import_ddl(ddl.encode("utf-8"), dialect, "dump.sql")
    assert result.status == "unreconciled"
    assert reason in " ".join(f["reason"] for f in result.report["failures"])
    assert _found(json.dumps(result.report)) == []


def _logged(before_import: str) -> str:
    """What a process of its own writes while it imports a statement the parser does not know."""
    ddl = "CREATE TABLE loan (loan_no INT) INSERT loan VALUES ('Quillfeather', 71190437)"
    code = (f"import logging; logging.basicConfig()\nfrom app.services.ddl_import.importer import import_ddl\n"
            f"{before_import}\nassert import_ddl({ddl!r}.encode(), 'tsql').status == 'unreconciled'")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=120,
                         cwd=Path(__file__).resolve().parents[1])
    return run.stdout + run.stderr


def test_a_statement_that_fails_is_not_written_to_the_log() -> None:
    """In its own process: other test modules silence the parser's log for theirs."""
    assert _found(_logged("")) == []
    # Negative control: the parser's own level, and the statement is there.
    assert _found(_logged("logging.getLogger('sqlglot').setLevel(logging.WARNING)")) == list(VALUES)


def test_a_copy_with_no_end_line_is_a_gap_and_not_a_silent_loss() -> None:
    ddl = f"{_BEFORE}COPY member FROM stdin;\nQuillfeather\t71190437\n{_AFTER}"
    result = import_ddl(ddl.encode("utf-8"), "postgres", "dump.sql")
    assert result.status == "unreconciled"
    assert [(g["table"], g["source"], g["imported"]) for g in result.report["reconciliation"]["gaps"]] == [("loan", 1, 0)]
    assert _found(json.dumps(result.report)) == []


async def test_no_value_of_a_row_is_in_any_table_of_the_database(session: AsyncSession) -> None:
    member = await make_user(session, "member@example.com")
    ws = await make_workspace(session, "W", {member: "MEMBER"})
    await session.commit()
    async with real_client(session) as c:
        for dialect, ddl in FILES.values():
            made = await c.post("/api/v1/import/ddl", params={"workspace_id": str(ws.workspace_id)},
                                headers=bearer(member), data={"dialect": dialect},
                                files={"file": ("dump.sql", ddl.encode("utf-8"), "application/sql")})
            assert made.status_code == 201, made.text
            assert _found(made.text) == []
    stored = {t: str((await session.execute(text(f'SELECT * FROM "{t}"'))).all()) for t in Base.metadata.tables}
    assert "loan_no" in stored["entity_columns"], "precondition: the rows of the database were read"
    assert {t: _found(rows) for t, rows in stored.items() if _found(rows)} == {}


def test_negative_control_quoting_every_statements_first_words_keeps_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(splitter.Statement, "head", property(lambda self: " ".join(self.text.split()[:6])[:120]))
    clean = [name for name in FILES if not _found(_kept(*FILES[name]))]
    # A COPY's rows are not statements at all, whatever is quoted.
    assert clean == ["postgres, copy"]


def test_what_a_definition_says_is_kept() -> None:
    ddl = ("CREATE TABLE member (state CHAR(2) DEFAULT 'NC' CHECK (state IN ('NC', 'SC')));\n"
           "COMMENT ON TABLE member IS 'One row for each member.';")
    result = import_ddl(ddl.encode("utf-8"), "postgres", "dump.sql")
    assert result.model is not None
    kept = result.model.model_dump_json()
    assert "NC" in kept and "SC" in kept and "One row for each member." in kept


# ---------------------------------------------------------------------------
# A connected database
# ---------------------------------------------------------------------------
_CATALOGS = ("information_schema.", "pg_catalog.", "pg_", "{base}.", "{information_schema}.")


def _read_from(source: str) -> list[str]:
    """What each SELECT in a Python source reads, joined literals taken together."""
    sql = re.sub(r'"\s*\n\s*(?:f?")', "", source)
    return [name.lower() for statement in re.findall(r'"(SELECT .*?)"', sql, re.DOTALL)
            for name in re.findall(r"\b(?:FROM|JOIN)\s+([\w.{}]+)", statement, re.IGNORECASE)]


def test_reading_a_database_reads_its_catalog_and_no_table() -> None:
    read = _read_from(Path(introspection.__file__).read_text(encoding="utf-8"))
    assert len(read) > 15, "precondition: the statements were found"
    assert [name for name in read if not name.startswith(_CATALOGS)] == []


def test_negative_control_a_statement_that_reads_a_table_is_found() -> None:
    assert _read_from('execute("SELECT name "\n    "FROM member JOIN pg_class ON true")') == ["member", "pg_class"]
