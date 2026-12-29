"""Text with rows of data in it is refused before it is stored or sent to a provider.

Three features send text that a person wrote: a draft (requirements text), a
transform (its options) and the Trainer's tutor (the conversation). Each passes
that text here first. What is looked for is SQL that carries rows or values:

* ``INSERT``, ``REPLACE INTO`` and ``UPDATE … SET`` statements;
* ``COPY … FROM``, and the ``\\.`` line that ends its rows;
* ``VALUES`` lists, and lists of rows with the statement cut off;
* rows written as ``SELECT`` with literals;
* a query or a ``DELETE`` that compares a column with a literal value.

**A literal in a definition is allowed:** a column's ``DEFAULT``, the values a
``CHECK`` or an ``ENUM`` permits, a partition's bounds, a comment, the filter of
a view or an index. It is a rule of the schema, the same for every row; an
import keeps it for the same reason; and refusing it would refuse nearly every
real schema file, for a zero in a default.

The check is a fixed set of patterns. It does not recognise data that is not
SQL: comma-separated lines, JSON, or a value written in a sentence.

What was found is named by its kind and line. The text itself goes into no
message, log or audit event.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.metadata_store import User
from app.services import audit_log

_NAME = r"(?:\"[^\"\n]+\"|\[[^\]\n]+\]|`[^`\n]+`|[\w$#@]+)"
_TABLE = rf"{_NAME}(?:\s*\.\s*{_NAME})*"
_COLUMNS = r"\((?:[^()']|'[^'\n]*')*\)"
#: A quoted text or a number, as SQL writes one; the curly quote is a word processor's.
_LITERAL = r"(?:(?:[NEBX]|DATE|TIMESTAMP|TIME)?\s*['\u2018]|[-+]?\.?\d)"
#: In a list of values, a double quote also opens a text (MySQL, BigQuery), and a word can be one.
_LISTED = rf"(?:{_LITERAL}|\"|NULL\b|TRUE\b|FALSE\b|DEFAULT\b)"
_FLAGS = re.IGNORECASE | re.MULTILINE


def _pattern(text: str) -> re.Pattern[str]:
    return re.compile(text, _FLAGS)


#: What may stand between an INSERT's table and its rows.
_BETWEEN = (rf"(?:\s*{_COLUMNS}|\s+AS\s+{_NAME}|\s+WITH(?=\s*\()|\s+PARTITION(?=\s*\()"
            r"|\s+OVERRIDING\s+\w+\s+VALUE)*")
_ROWS_FOLLOW = (rf"(?:VALUES?\s*(?:ROW\s*)?\(|DEFAULT\s+VALUES\b|SELECT\b|EXEC(?:UTE)?\b|WITH\s+{_NAME}\s+AS\s*\("
                rf"|SET\s+{_TABLE}\s*=)")

_STATEMENTS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("an INSERT statement", _pattern(
        rf"\b(?:INSERT|REPLACE|UPSERT)\s+(?:\w+\s+){{0,2}}?INTO\s+(?:TABLE\s+)?{_TABLE}{_BETWEEN}\s*{_ROWS_FOLLOW}")),
    # Without INTO (T-SQL, MySQL), and without a table inside a MERGE.
    ("an INSERT statement", _pattern(
        rf"\bINSERT(?:\s+{_TABLE})?{_BETWEEN}\s*VALUES?\s*\(|\bINSERT\s+{_TABLE}\s*{_COLUMNS}\s*SELECT\b")),
    ("a COPY statement", _pattern(
        rf"\bCOPY\s+(?:INTO\s+)?{_TABLE}\s*(?:{_COLUMNS})?\s*FROM\s+(?:STDIN\b|PROGRAM\b|['@\u2018])"
        r"|^\\\.[ \t\r]*$")),
    ("an UPDATE statement", _pattern(
        rf"\bUPDATE\s+(?:ONLY\s+)?{_TABLE}(?:\s+(?:AS\s+)?(?!SET\b)\w+)?\s+SET\s+{_TABLE}\s*="
        rf"|\bUPDATE\s+SET\s+{_TABLE}\s*=\s*{_LITERAL}")),
    ("a VALUES list", _pattern(
        rf"(?:^[ \t]*|[(;]\s*|\bAS\s+)VALUES\s*(?:ROW\s*)?\(\s*{_LISTED}"
        # Two rows of a list, wherever its first line went.
        rf"|\bVALUES\s*\([^()]*\)\s*,\s*\(\s*{_LISTED}"
        rf"|^[ \t]*\(\s*{_LISTED}[^\n]*,[^\n]*\)[ \t]*,[ \t]*\r?\n[ \t]*\(\s*{_LISTED}")),
)
_SELECTED_ROWS = _pattern(
    rf"\bUNION\s+(?:ALL\s+)?SELECT\s+{_LITERAL}|^[ \t]*SELECT\s+{_LITERAL}[^\n,]*\bAS\s+{_NAME}\s*,")
_QUERY = _pattern(r"^[ \t]*(?:SELECT|DELETE|WITH)\b")
_FROM = _pattern(r"\bFROM\b")
_WHERE = _pattern(r"\bWHERE\b")
_COMPARED = _pattern(rf"(?:[=<>]|\bI?LIKE\b|\bIN\s*\(|\bBETWEEN\b)\s*(?:{_LITERAL}|\")")

#: A list partition's bounds are written ``PARTITION name VALUES (…)``.
_PARTITION = re.compile(rf"\bPARTITION\s+{_NAME}\s*$", re.IGNORECASE)
_STATEMENT_END = _pattern(r";|^[ \t]*GO[ \t]*$")
#: A query inside one of these is part of a definition. A table made from a query is not: its rows are data.
_DEFINITION = _pattern(
    r"\bCREATE\s+(?:OR\s+(?:REPLACE|ALTER)\s+)?(?:(?:UNIQUE|MATERIALIZED|SECURE|RECURSIVE|TEMP|TEMPORARY|FORCE"
    r"|EDITIONABLE|NONEDITIONABLE|CLUSTERED|NONCLUSTERED|CONSTRAINT)\s+)*"
    r"(?:VIEW|INDEX|FUNCTION|PROC(?:EDURE)?|TRIGGER|POLICY|RULE|TASK|PACKAGE)\b")
_BLANK_LINE = re.compile(r"\n[ \t\r]*\n")
_COMMENT = re.compile(r"--[^\n]*|/\*.*?\*/", re.DOTALL)


@dataclass(frozen=True)
class Found:
    """What was found, by its kind and where it starts; never what it says."""

    kind: str
    line: int


def find(text: str) -> Found | None:
    """The first row statement or literal value in ``text``, or None."""
    # Twice: a comment may stand between two words of a statement, and a
    # statement may stand in a comment.
    bare = _COMMENT.sub(lambda c: re.sub(r"[^\n]", " ", c.group(0)), text)
    places = [place for version in dict.fromkeys((text, bare)) for place in _places(version)]
    if not places:
        return None
    start, kind = min(places)
    return Found(kind, text.count("\n", 0, start) + 1)


def _places(text: str) -> Iterator[tuple[int, str]]:
    for kind, pattern in _STATEMENTS:
        for match in pattern.finditer(text):
            if kind == "a VALUES list" and _PARTITION.search(text[max(0, match.start() - 300): match.start()]):
                continue
            yield _first_word(text, match.start()), kind
            break
    for begin, end in _outside_definitions(text):
        if (rows := _SELECTED_ROWS.search(text, begin, end)) is not None:
            yield _first_word(text, rows.start()), "rows written as SELECT"
        if (query := _query_with_a_literal(text, begin, end)) is not None:
            yield _first_word(text, query), "a query with a literal value"


def _first_word(text: str, start: int) -> int:
    """Past the space, bracket or semicolon that a pattern may begin with."""
    while start < len(text) - 1 and text[start] in " \t\r\n(;":
        start += 1
    return start


def _outside_definitions(text: str) -> Iterator[tuple[int, int]]:
    """Each statement's span, up to where it begins to define a view, an index or a routine."""
    begin = 0
    for end in [*_STATEMENT_END.finditer(text), None]:
        stop = end.start() if end is not None else len(text)
        definition = _DEFINITION.search(text, begin, stop)
        yield begin, definition.start() if definition is not None else stop
        begin = end.end() if end is not None else stop


def _query_with_a_literal(text: str, begin: int, end: int) -> int | None:
    """Where a query starts that compares a column with a literal. One is read
    to the next blank line, so prose further down does not complete it."""
    while (query := _QUERY.search(text, begin, end)) is not None:
        blank = _BLANK_LINE.search(text, query.end(), end)
        stop = blank.start() if blank is not None else end
        at = query.end()
        for pattern in (_FROM, _WHERE, _COMPARED):
            step = pattern.search(text, at, stop)
            if step is None:
                break
            at = step.end()
        else:
            return query.start()
        begin = stop
    return None


class RowsRefused(Exception):
    """Text for a provider holds rows of data, so it was not sent.

    Its message is written for the person who asked, and quotes nothing.
    """

    def __init__(self, found: Found, where: str) -> None:
        self.found = found
        super().__init__(
            f"Not sent to an AI provider: {where} holds {found.kind} (line {found.line}), which can carry data "
            "values. Take it out and try again. To bring in a schema file, use Import: it reads the structure and "
            "keeps none of the rows.")


def strings(value: object) -> Iterator[str]:
    """Every text inside ``value``, the names of its fields included."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for name, inner in value.items():
            yield str(name)
            yield from strings(inner)
    elif isinstance(value, (list, tuple)):
        for inner in value:
            yield from strings(inner)


async def refuse_rows(
    session: AsyncSession,
    texts: Iterable[str],
    *,
    feature: str,
    where: str,
    user_id: uuid.UUID | None,
    workspace_id: uuid.UUID | None,
) -> None:
    """Raise :class:`RowsRefused` if any of ``texts`` holds rows, and record the refusal.

    The audit event says who, where, which feature and what kind of statement
    on which line. It is written in its own transaction, so it stays when the
    request is rolled back.
    """
    found = next((f for f in map(find, texts) if f is not None), None)
    if found is None:
        return
    user = await session.get(User, user_id) if user_id else None
    await audit_log.record(
        action="PROMPT_REFUSED",
        outcome="DENIED",
        actor_user_id=user_id,
        actor_email=user.email if user else None,
        workspace_id=workspace_id,
        resource_type="prompt",
        detail={"feature": feature, "found": found.kind, "line": found.line},
    )
    raise RowsRefused(found, where)
