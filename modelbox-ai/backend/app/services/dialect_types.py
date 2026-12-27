"""Which type names a dialect has, and what one from another dialect is in it.

:mod:`app.services.sql_fragments` checks that a type is written as exactly one
type. That is not enough for a grammar that takes any name as a user-defined
type, or that shares SQLGlot's words for types the engine does not have
(``VARIANT`` parses as PostgreSQL). So:

* a type or default the model's dialect does not have, and Snowflake does, is
  read as Snowflake's and written in the model's dialect (``TIMESTAMP_TZ`` in a
  PostgreSQL model is ``TIMESTAMPTZ``): :func:`read_type`, :func:`read_default`;
* any other name the dialect does not have is a lint finding
  (:func:`type_finding`), and an export to PostgreSQL or DuckDB writes the
  column as ``TEXT`` with a named gap (:mod:`app.services.ddl_export`);
* a structured type loses the types inside it in a Snowflake DDL export, which
  is a named gap, and a lint warning on a Snowflake model
  (:func:`without_inner_types`).

The PostgreSQL and DuckDB lists are checked against the engines themselves:
``test_dialect_types`` asks DuckDB, and ``test_ddl_on_postgres`` PostgreSQL.
"""

from __future__ import annotations

from typing import Any, ClassVar, Literal

from sqlglot import exp
from sqlglot.dialects.snowflake import Snowflake

from app.services.sql_fragments import (
    DEFAULT_DIALECT,
    _parse_single,
    data_type_problem,
    default_problem,
)


class SnowflakeAsDocumented(Snowflake):
    """Snowflake, with its timestamp types spelled as its documentation lists them.

    SQLGlot writes ``TIMESTAMPNTZ``, ``TIMESTAMPLTZ`` and ``TIMESTAMPTZ``.
    Snowflake takes those too, but a linter that holds to the documented names,
    such as sqlfluff, refuses them.
    """

    class Generator(Snowflake.Generator):  # type: ignore[valid-type,misc]  # SQLGlot sets it at run time
        TYPE_MAPPING: ClassVar[dict[Any, str]] = {
            **Snowflake.Generator.TYPE_MAPPING,
            exp.DataType.Type.TIMESTAMPNTZ: "TIMESTAMP_NTZ",
            exp.DataType.Type.TIMESTAMPLTZ: "TIMESTAMP_LTZ",
            exp.DataType.Type.TIMESTAMPTZ: "TIMESTAMP_TZ",
        }


def writer_for(dialect: str) -> str | type[Snowflake]:
    """What SQLGlot is asked to write for ``dialect`` in every exported file."""
    return SnowflakeAsDocumented if dialect == "snowflake" else dialect


# A computed column's placeholder, not a type (`ddl_export.COMPUTED`).
_COMPUTED = "COMPUTED"

# Every type name a column may be given, as SQLGlot writes it for the dialect.
KNOWN_TYPES: dict[str, frozenset[str]] = {
    "postgres": frozenset({
        "ACLITEM", "BIGINT", "BIGSERIAL", "BIT", "BOOLEAN", "BOX", "BPCHAR", "BYTEA", "CHAR", "CID", "CIDR",
        "CIRCLE", "DATE", "DATEMULTIRANGE", "DATERANGE", "DECIMAL", "DOUBLE PRECISION", "FLOAT", "GTSVECTOR",
        "INET", "INT", "INT2VECTOR", "INT4MULTIRANGE", "INT4RANGE", "INT8MULTIRANGE", "INT8RANGE", "INTERVAL",
        "JSON", "JSONB", "JSONPATH", "LINE", "LSEG", "MACADDR", "MACADDR8", "MONEY", "NAME", "NUMMULTIRANGE",
        "NUMRANGE", "OIDVECTOR", "PATH", "PG_LSN", "PG_SNAPSHOT", "POINT", "POLYGON", "REAL", "REFCURSOR",
        "SERIAL", "SERIAL2", "SERIAL4", "SERIAL8", "SMALLINT", "SMALLSERIAL", "TEXT", "TID", "TIME", "TIMESTAMP",
        "TIMESTAMPTZ", "TIMETZ", "TSMULTIRANGE", "TSQUERY", "TSRANGE", "TSTZMULTIRANGE", "TSTZRANGE", "TSVECTOR",
        "TXID_SNAPSHOT", "UUID", "VARBIT", "VARCHAR", "XID", "XID8", "XML",
    }),
    "duckdb": frozenset({
        "BIGINT", "BIGNUM", "BINARY", "BIT", "BITSTRING", "BLOB", "BOOL", "BOOLEAN", "BPCHAR", "BYTEA", "CHAR",
        "DATE", "DATETIME", "DEC", "DECIMAL", "DOUBLE", "ENUM", "FLOAT", "FLOAT4", "FLOAT8", "GEOMETRY", "GUID",
        "HUGEINT", "INT", "INT1", "INT128", "INT16", "INT2", "INT32", "INT4", "INT64", "INT8", "INTEGER",
        "INTEGRAL", "INTERVAL", "JSON", "LIST", "LOGICAL", "LONG", "MAP", "NUMERIC", "NVARCHAR", "OID", "REAL",
        "ROW", "SHORT", "SIGNED", "SMALLINT", "STRING", "STRUCT", "TEXT", "TIME", "TIMESTAMP", "TIMESTAMPTZ",
        "TIMESTAMP_MS", "TIMESTAMP_NS", "TIMESTAMP_S", "TIMESTAMP_US", "TIMETZ", "TIME_NS", "TINYINT", "UBIGINT",
        "UHUGEINT", "UINT128", "UINT16", "UINT32", "UINT64", "UINT8", "UINTEGER", "UNION", "USMALLINT",
        "UTINYINT", "UUID", "VARBINARY", "VARCHAR", "VARIANT", "VARINT",
    }),
}

# Real types that SQLGlot reads as user-defined names. No Oracle or SQL Server
# engine checks these lists, so a name outside them is only a warning.
_ALSO_KNOWN: dict[str, frozenset[str]] = {
    "oracle": frozenset({
        "ANYDATA", "ANYDATASET", "ANYTYPE", "BFILE", "MDSYS.SDO_GEOMETRY", "NCLOB", "RAW", "ROWID",
        "SDO_GEOMETRY", "SYS.ANYDATA", "SYS.XMLTYPE", "UROWID", "XMLTYPE",
    }),
    "tsql": frozenset({"GEOGRAPHY", "GEOMETRY", "HIERARCHYID", "SQL_VARIANT", "SYSNAME", "UTINYINT"}),
}

# PostgreSQL types that come with an extension, and the extension.
EXTENSION_TYPES: dict[str, str] = {
    "CITEXT": "citext", "CUBE": "cube", "GEOGRAPHY": "postgis", "GEOMETRY": "postgis", "HSTORE": "hstore",
    "LTREE": "ltree", "VECTOR": "vector",
}


def _bare_name(node: exp.DataType, dialect: str) -> str:
    """A type's name as written for ``dialect``, without its parameters."""
    bare = node.copy()
    bare.set("expressions", None)
    return bare.sql(dialect=dialect).split("(")[0].strip().replace('"', "").upper()


def unknown_type(kind: exp.Expression | None, dialect: str) -> str | None:
    """The first type name in ``kind`` that ``dialect`` does not have, or None.

    None too where nothing here can tell: for the dialects with no list, whose
    grammar already refuses a name SQLGlot does not know.
    """
    if not isinstance(kind, exp.DataType):
        return None  # PostgreSQL's REGCLASS and its kind are not data types to SQLGlot
    known = KNOWN_TYPES.get(dialect)
    for node in kind.find_all(exp.DataType):
        if not isinstance(node.this, exp.DataType.Type):
            continue  # INTERVAL with a unit
        if node.this == exp.DataType.Type.ARRAY and node.expressions:
            continue  # its element type is a node of its own
        name = _bare_name(node, dialect)
        if known is not None:
            if name not in known:
                return name
        elif node.this == exp.DataType.Type.USERDEFINED and name not in _ALSO_KNOWN.get(dialect, frozenset()):
            return name
    return None


def without_inner_types(kind: exp.Expression | None) -> str | None:
    """The bare name a Snowflake DDL export writes for a structured type, or None.

    ``ARRAY(INT)`` is written ``ARRAY``: SQLGlot drops what is inside a
    structured column type in a Snowflake ``CREATE TABLE``. A type with nothing
    inside it loses nothing.
    """
    if not isinstance(kind, exp.DataType) or kind.this not in exp.DataType.NESTED_TYPES or not kind.expressions:
        return None
    return _bare_name(kind, "snowflake")


def _kind(data_type: str, dialect: str) -> exp.Expression | None:
    select = _parse_single(f"SELECT CAST(NULL AS {data_type})", dialect)
    return select.expressions[0].args.get("to") if select is not None else None


def _has_type(data_type: str, dialect: str) -> bool:
    return data_type_problem(data_type, dialect) is None and unknown_type(_kind(data_type, dialect), dialect) is None


def read_type(data_type: str, dialect: str) -> str:
    """``data_type`` in a model's dialect: Snowflake's reading of it, written in
    ``dialect``, if only Snowflake has it; otherwise as it stands."""
    if (dialect == DEFAULT_DIALECT or data_type == _COMPUTED or _has_type(data_type, dialect)
            or data_type_problem(data_type, DEFAULT_DIALECT) is not None):
        return data_type
    kind = _kind(data_type, DEFAULT_DIALECT)
    if kind is None:
        return data_type
    for node in kind.find_all(exp.DataType):
        node.set("nullable", False)  # the column says whether it may be NULL, not a ClickHouse type
    written = kind.sql(dialect=dialect)
    return written if _has_type(written, dialect) else data_type


def _has_default(default: str, dialect: str) -> bool:
    """One expression in ``dialect`` that calls no function SQLGlot does not know."""
    if default_problem(default, dialect) is not None:
        return False
    select = _parse_single(f"SELECT {default}", dialect)
    return select is not None and select.find(exp.Anonymous) is None


def read_default(default: str | None, dialect: str) -> str | None:
    """:func:`read_type` for a default: ``SYSDATE()`` is Snowflake's function."""
    if (not default or dialect == DEFAULT_DIALECT or _has_default(default, dialect)
            or not _has_default(default, DEFAULT_DIALECT)):
        return default
    select = _parse_single(f"SELECT {default}", DEFAULT_DIALECT)
    if select is None:
        return default
    written = select.expressions[0].sql(dialect=dialect)
    return written if _has_default(written, dialect) else default


def type_finding(data_type: str, dialect: str) -> tuple[Literal["error", "warning"], str] | None:
    """The severity and wording for a type ``dialect`` does not have, or None.

    None as well for one :func:`read_type` translates, and for text that is not
    one type, which :func:`~app.services.sql_fragments.data_type_problem` names.
    A warning where the name may be real: it is schema-qualified, so a type the
    source defines; it comes with an extension; or no engine checks the list.
    A warning too for a Snowflake structured type, which Snowflake has and the
    DDL export writes without the types inside it.
    """
    if data_type == _COMPUTED or data_type_problem(data_type, dialect) is not None:
        return None
    kind = _kind(read_type(data_type, dialect), dialect)
    name = unknown_type(kind, dialect)
    if name is None:
        if dialect == "snowflake" and (bare := without_inner_types(kind)) is not None:
            return "warning", (f"data type {data_type!r} is written as {bare} in a Snowflake DDL export, "
                               "without the types inside it")
        return None
    if dialect == "postgres" and name in EXTENSION_TYPES:
        return "warning", f"data type {data_type!r} needs the PostgreSQL extension {EXTENSION_TYPES[name]}"
    if "." in name:
        return "warning", f"data type {data_type!r} is a user-defined type the model does not define"
    return ("error" if dialect in KNOWN_TYPES else "warning"), f"data type {data_type!r} is not a type {dialect} has"
