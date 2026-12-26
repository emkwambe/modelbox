"""A type from another dialect is translated, and a name no dialect has is found.

A PostgreSQL model may hold Snowflake's ``TIMESTAMP_TZ``. PostgreSQL's grammar
takes any name as a user-defined type, so the name passed the parser and
reached the file. Two rules now cover it: what Snowflake has and the model's
dialect does not is written in the model's dialect, and any other name the
dialect does not have is a lint finding, and ``TEXT`` with a named gap in an
export.

The list of DuckDB's types is checked against DuckDB here, and PostgreSQL's
against PostgreSQL in ``test_ddl_on_postgres``, which also applies an export
holding ``TIMESTAMP_TZ``.
"""

from __future__ import annotations

import re

import pytest
import sqlglot
from sqlglot import exp
from sqlglot.dialects.dialect import Dialect

from app.schemas.data_model import ColumnSchema, EntitySchema, SynthesizedModel
from app.services import dialect_types
from app.services.dialect_types import KNOWN_TYPES, read_default, read_type
from app.services.exporter_service import ExporterService
from app.services.graph_engine import GraphEngine
from app.services.sql_fragments import data_type_problem

DIALECTS = ["postgres", "duckdb", "redshift", "bigquery", "databricks", "clickhouse", "mysql", "oracle", "tsql"]


def _model(data_type: str, default: str | None = None) -> SynthesizedModel:
    return SynthesizedModel(
        paradigm="3NF",  # type: ignore[arg-type]
        entities=[EntitySchema(entity_name="events", description="An event.", columns=[
            ColumnSchema(name="id", data_type="INTEGER", is_primary_key=True, is_nullable=False, description="Key."),
            ColumnSchema(name="c", data_type=data_type, default_value=default, description="A column."),
        ])],
        relationships=[],
    )


def _type_issues(data_type: str, dialect: str) -> list[tuple[str, str]]:
    model = _model(data_type)
    report = GraphEngine().validate(model.entities, model.relationships, dialect=dialect)
    return [(i.severity, i.message) for i in report.issues if i.code == "INVALID_DATA_TYPE"]


def _exported(data_type: str, dialect: str, target: str, default: str | None = None) -> tuple[str, list[str]]:
    """Column ``c`` as the DDL export writes it, and the export's type gaps."""
    export = ExporterService(source_dialect=dialect).generate_ddl_export(_model(data_type, default), target)
    line = next(ln.strip().rstrip(",") for ln in export.sql.splitlines() if ln.startswith("  c "))
    return line[2:], [g.detail for g in export.gaps if g.kind == "data_type"]


# --- Translation ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("data_type", "dialect", "written"),
    [("TIMESTAMP_TZ", "postgres", "TIMESTAMPTZ"), ("timestamp_tz(3)", "postgres", "TIMESTAMPTZ(3)"),
     ("BYTEINT", "postgres", "INT"), ("SQL_DOUBLE", "postgres", "DOUBLE PRECISION"),
     ("SQL_VARCHAR(20)", "postgres", "VARCHAR(20)"), ("TIMESTAMP_TZ", "duckdb", "TIMESTAMPTZ"),
     ("TIMESTAMP_TZ", "redshift", "TIMESTAMP WITH TIME ZONE"), ("TIMESTAMP_TZ", "bigquery", "TIMESTAMP"),
     ("TIMESTAMP_TZ", "databricks", "TIMESTAMP"), ("TIMESTAMP_TZ", "clickhouse", "Nullable(DateTime)")],
)
def test_a_snowflake_type_is_written_in_the_models_dialect(data_type: str, dialect: str, written: str) -> None:
    assert _exported(data_type, dialect, dialect) == (written, [])
    dbt = ExporterService(source_dialect=dialect).generate_dbt_project(_model(data_type), dialect=dialect)
    assert f"cast(c as {written})" in dbt["models/staging/stg_events.sql"]


@pytest.mark.parametrize("dialect", ["postgres", "duckdb", "redshift", "databricks", "clickhouse"])
def test_a_snowflake_default_is_written_in_the_models_dialect(dialect: str) -> None:
    written, _ = _exported("TIMESTAMP", dialect, dialect, default="SYSDATE()")
    assert "DEFAULT" in written and "SYSDATE()" not in written, written


@pytest.mark.parametrize("default", ["now()", "nextval('s')", "'SYSDATE()'", "my_function(1)", "0", "'a'::text"])
def test_a_postgresql_default_is_left_as_written(default: str) -> None:
    assert read_default(default, "postgres") == default


@pytest.mark.parametrize("dialect", DIALECTS)
def test_every_snowflake_type_is_read_in_the_dialect_or_as_snowflake_did(dialect: str) -> None:
    """Every type word Snowflake's grammar has: the model's dialect has it, or it
    is written exactly as reading the model as Snowflake wrote it, or neither
    reading gives a type the dialect has, and the linter says so."""
    snowflake = Dialect.get_or_raise("snowflake")
    words = sorted(w for w, token in snowflake.tokenizer_class.KEYWORDS.items()
                   if token in snowflake.parser_class.TYPE_TOKENS and re.fullmatch(r"[A-Z0-9_ ]+", w)
                   and data_type_problem(w, "snowflake") is None)
    assert "TIMESTAMP_TZ" in words and len(words) > 50
    translated = []
    for word in words:
        read = read_type(word, dialect)
        if read != word:
            kind = sqlglot.parse_one(f"SELECT CAST(NULL AS {word})", read="snowflake").expressions[0].args["to"]
            for node in kind.find_all(exp.DataType):
                node.set("nullable", False)
            assert read == kind.sql(dialect=dialect)
            translated.append(word)
            # One the dialect's grammar refuses outright is still flagged.
            if data_type_problem(word, dialect) is None:
                assert _type_issues(word, dialect) == []
        elif not dialect_types._has_type(word, dialect):
            assert _type_issues(word, dialect), f"{word} is neither translated nor flagged in {dialect}"
    assert "TIMESTAMP_TZ" in translated


# --- The linter ---------------------------------------------------------------------

INVENTED = ["ZORBLAX", "zorblax(3)", "ZORBLAX[]"]


def _check_it_is_found(data_type: str, dialect: str) -> None:
    """The check, shared by the test and its negative control."""
    issues = _type_issues(data_type, dialect)
    assert [severity for severity, _ in issues] == ["error"], f"the linter found {issues}"
    assert "ZORBLAX" in issues[0][1].upper()


@pytest.mark.parametrize("dialect", ["postgres", "duckdb"])
@pytest.mark.parametrize("data_type", INVENTED)
def test_an_invented_type_name_is_a_lint_error(data_type: str, dialect: str) -> None:
    _check_it_is_found(data_type, dialect)


@pytest.mark.parametrize("dialect", ["postgres", "duckdb"])
def test_negative_control_accepting_unknown_names_finds_nothing(
    dialect: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dialect_types, "unknown_type", lambda kind, dialect: None)
    with pytest.raises(AssertionError, match=r"the linter found \[\]"):
        _check_it_is_found("ZORBLAX", dialect)


@pytest.mark.parametrize("dialect", [*DIALECTS, "snowflake"])
def test_an_invented_type_name_is_found_in_every_dialect(dialect: str) -> None:
    assert len(_type_issues("ZORBLAX", dialect)) == 1


@pytest.mark.parametrize(
    ("data_type", "dialect", "expected"),
    [("VARIANT", "postgres", ["error"]), ("OBJECT", "duckdb", ["error"]), ("ARRAY", "postgres", ["error"]),
     ("STRUCT(a INT, b ZORBLAX)", "duckdb", ["error"]),
     # May be real where the model is deployed.
     ("public.mpaa_rating", "postgres", ["warning"]), ("citext", "postgres", ["warning"]),
     ("geography(Point, 4326)", "postgres", ["warning"]), ("ZORBLAX", "oracle", ["warning"]),
     ("dbo.Flag", "tsql", ["warning"]),
     # The dialect's own.
     ("tsvector", "postgres", []), ("int4range", "postgres", []), ("TEXT[]", "postgres", []),
     ("regclass", "postgres", []), ("BIGSERIAL", "postgres", []), ("serial8", "postgres", []),
     ("INTERVAL DAY TO SECOND", "postgres", []), ("VARIANT", "duckdb", []),
     ("STRUCT(a INT, b MAP(TEXT, INT[]))", "duckdb", []), ("ENUM('a', 'b')", "duckdb", []),
     ("HIERARCHYID", "tsql", []), ("COMPUTED", "tsql", []), ("XMLTYPE", "oracle", []), ("RAW(16)", "oracle", [])],
)
def test_what_the_linter_says_of_a_type(data_type: str, dialect: str, expected: list[str]) -> None:
    assert [severity for severity, _ in _type_issues(data_type, dialect)] == expected


# --- An export of a type the target does not have -----------------------------------


@pytest.mark.parametrize(
    ("data_type", "dialect", "target"),
    [("ZORBLAX", "postgres", "postgres"), ("ZORBLAX", "duckdb", "duckdb"), ("ZORBLAX[]", "postgres", "postgres"),
     ("VARIANT", "snowflake", "postgres"), ("tsvector", "postgres", "duckdb"), ("citext", "postgres", "postgres")],
)
def test_an_export_writes_an_unknown_type_as_text_and_names_it(data_type: str, dialect: str, target: str) -> None:
    written, gaps = _exported(data_type, dialect, target)
    assert written == "TEXT"
    assert len(gaps) == 1 and "emitted as TEXT" in gaps[0]


# --- The list, against DuckDB itself ---------------------------------------------------


def test_the_duckdb_types_are_the_ones_duckdb_has() -> None:
    import duckdb

    with duckdb.connect(config={"memory_limit": "256MB", "threads": 1}) as connection:
        names = {row[0].upper() for row in connection.execute("SELECT type_name FROM duckdb_types()").fetchall()}
    assert KNOWN_TYPES["duckdb"] <= names, f"not DuckDB types: {KNOWN_TYPES['duckdb'] - names}"
    # NULL and TYPE are not types a column is given.
    missed = sorted(n for n in names - {"NULL", "TYPE"} if n not in ("LIST", "MAP", "STRUCT", "ROW", "UNION", "ENUM")
                    and _type_issues(n, "duckdb") and n != "ARRAY")
    assert missed == [], f"DuckDB has these and the linter flags them: {missed}"
