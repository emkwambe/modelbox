"""Every Snowflake type the exporter writes is one the linter reads.

Export, then lint. A model with one column of each type is exported for
Snowflake by all three writers (the DDL export, the dbt staging casts and the
migration a diff produces) and each file is read by sqlfluff's Snowflake
grammar, which is stricter than the SQLGlot that wrote it. The exported type is
then read back and has to be the type that went in.

The inputs are every type name in Snowflake's documentation (``docs.snowflake.com``,
"Summary of data types", read 2026-12-27) and, so that no spelling is missed,
every type SQLGlot can write for Snowflake at all.
"""

from __future__ import annotations

import re

import pytest
import sqlglot
from sqlfluff.core import FluffConfig, Linter
from sqlglot import exp

from app.schemas.data_model import ColumnSchema, EntitySchema, SynthesizedModel
from app.services import dialect_types
from app.services.diff_engine import DiffEngine
from app.services.exporter_service import ExporterService
from app.services.graph_engine import GraphEngine

TIMESTAMPS = ["TIMESTAMP_NTZ", "TIMESTAMP_LTZ", "TIMESTAMP_TZ"]
DOCUMENTED = [
    "NUMBER", "NUMBER(38, 2)", "DECIMAL(10, 2)", "NUMERIC(10, 2)", "INT", "INTEGER", "BIGINT", "SMALLINT",
    "TINYINT", "BYTEINT", "FLOAT", "FLOAT4", "FLOAT8", "DOUBLE", "DOUBLE PRECISION", "REAL", "DECFLOAT",
    "VARCHAR", "VARCHAR(20)", "CHAR(3)", "CHARACTER(3)", "NCHAR(3)", "STRING", "TEXT", "NVARCHAR(20)",
    "BINARY", "BINARY(16)", "VARBINARY", "BOOLEAN",
    "DATE", "DATETIME", "TIME", "TIME(3)", "TIMESTAMP", "TIMESTAMP(3)",
    *TIMESTAMPS, *(f"{t}(3)" for t in TIMESTAMPS), "TIMESTAMPNTZ", "TIMESTAMPLTZ", "TIMESTAMPTZ",
    "VARIANT", "OBJECT", "ARRAY", "GEOGRAPHY", "GEOMETRY", "VECTOR(FLOAT, 3)",
]
STRUCTURED = ["ARRAY(INT)", "OBJECT(a INT)", "MAP(VARCHAR, INT)"]
# Snowflake documents each as a synonym of the name it is exported as.
SYNONYMS = {
    "FLOAT4": "FLOAT", "REAL": "FLOAT", "NCHAR(3)": "CHAR(3)", "STRING": "VARCHAR", "TEXT": "VARCHAR",
    "NVARCHAR(20)": "VARCHAR(20)",
}


def _entity(data_type: str | None) -> EntitySchema:
    columns = [ColumnSchema(name="id", data_type="INTEGER", is_primary_key=True, is_nullable=False,
                            description="Key.")]
    if data_type is not None:
        columns.append(ColumnSchema(name="c", data_type=data_type, description="A column."))
    return EntitySchema(entity_name="events", description="An event.", columns=columns)


def _model(data_type: str | None) -> SynthesizedModel:
    return SynthesizedModel(paradigm="3NF", entities=[_entity(data_type)], relationships=[])  # type: ignore[arg-type]


def _files(data_type: str) -> dict[str, str]:
    """The type as each writer writes it, as SQL sqlfluff can read."""
    exporter = ExporterService(source_dialect="snowflake")
    staging = exporter.generate_dbt_project(_model(data_type), dialect="snowflake")["models/staging/stg_events.sql"]
    cast = re.search(r"cast\(c as .*\) as c", staging)
    assert cast is not None, staging
    statements, _, _ = DiffEngine("snowflake").diff(_model(None), _model(data_type))
    added = [s for s in statements if "ADD" in s]
    assert added, f"fixture sanity: the diff adds the column; {statements}"
    return {
        "ddl": exporter.generate_ddl(_model(data_type), "snowflake"),
        "dbt": f"SELECT {cast.group()} FROM t;\n",
        "diff": "\n".join(added) + "\n",
    }


_LINTER = Linter(config=FluffConfig(overrides={"dialect": "snowflake", "rules": "none"}))


def _refused(sql: str) -> list[str]:
    parsed = _LINTER.parse_string(sql)
    assert parsed.tree is not None, "sqlfluff produced no parse tree"
    return [segment.raw for segment in parsed.tree.recursive_crawl("unparsable")]


def _check(data_type: str) -> None:
    """The check, shared by the test and its negative control."""
    for writer, sql in _files(data_type).items():
        assert _refused(sql) == [], f"{writer} of {data_type}: {sql}"


def _type_of(sql: str) -> exp.Expression | None:
    column = next(c for c in sqlglot.parse_one(sql, read="snowflake").find_all(exp.ColumnDef) if c.name == "c")
    return column.args.get("kind")


@pytest.mark.parametrize("data_type", [
    *DOCUMENTED,
    *(pytest.param(t, marks=pytest.mark.xfail(strict=True, reason=(
        "the DDL export writes a structured type without its element types: ARRAY(INT) as ARRAY")))
      for t in STRUCTURED),
])
def test_an_exported_type_lints_and_reads_back_as_itself(data_type: str) -> None:
    _check(data_type)
    ddl = _files(data_type)["ddl"]
    assert _type_of(ddl) == _type_of(f"CREATE TABLE events (c {SYNONYMS.get(data_type, data_type)})")
    written = re.search(r"^  c (.+?),?$", ddl, re.MULTILINE)
    assert written is not None, ddl
    # The appliance's own linter accepts what the export wrote, too.
    again = _model(written.group(1))
    report = GraphEngine().validate(again.entities, again.relationships, dialect="snowflake")
    assert [i.message for i in report.issues if i.code == "INVALID_DATA_TYPE"] == []


def test_no_other_spelling_of_a_snowflake_type_is_refused() -> None:
    """Each name SQLGlot can write that sqlfluff refuses is not a Snowflake type.

    Snowflake's names are compared without underscores, so a second spelling of
    a real type, which is what ``TIMESTAMPNTZ`` was, cannot pass as a foreign one.
    """
    real = {t.split("(")[0].replace("_", "") for t in [*DOCUMENTED, *STRUCTURED]}
    written = {
        exp.DataType(this=t).sql(dialect=dialect_types.writer_for("snowflake")) for t in exp.DataType.Type
    }
    assert {"TIMESTAMP_NTZ", "TIMESTAMP_LTZ", "TIMESTAMP_TZ", "VARIANT"} <= written, "fixture sanity"
    refused = {name for name in written if _refused(f"CREATE TABLE t (\n  c {name}\n);\n")}
    assert refused, "fixture sanity: other engines' types are refused"
    assert {name for name in refused if name.replace("_", "") in real} == set()


@pytest.mark.parametrize("data_type", TIMESTAMPS)
def test_negative_control_sqlglots_own_spelling_is_refused(
    data_type: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.services.ddl_export.writer_for", lambda dialect: dialect)
    with pytest.raises(AssertionError, match=f"ddl of {data_type}"):
        _check(data_type)
