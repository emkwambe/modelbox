"""The approval label an export carries: final, or draft and why.

An export is **final** only when the model is approved at its current version
(:func:`app.services.approval.is_current_version_approved`, the one definition)
and no blocking decision governing the model is still open. Otherwise it is
**draft**, and the label says why:

* ``final``, or ``final (single-operator exceptions: K)``, followed by
  ``; rendered for D`` when the export was rendered in a SQL dialect, because
  approval covers the model and the dialect is chosen when exporting;
* ``draft: open decisions N``, then ``; not approved at version V`` when the
  model is not approved either;
* ``draft: not approved at version V``, or, for a mapping document whose
  approval no longer covers it, ``draft: mapping document approval lapsed
  (target model schema changed)``.

Exports are produced in every state; the label never withholds one. It names
each open blocking decision by its question, and every decision settled by a
single-operator exception, so that such a settlement is never read as an
independent sign-off. A final label also states that model sign-off itself is
not subject to separation of duties.

**Where it goes.** :func:`apply` writes the lines into each format where it
already states its gaps and notes: comment lines after a file's leading
comment block (SQL ``--``, YAML and LookML ``#``, JavaScript and protobuf
``//``), a root ``customProperties`` entry in an ODCS contract, and the record
``doc`` in an Avro schema. dbt's ``.sql`` models are left alone, because dbt
renders comments through Jinja. CSV data files carry nothing: every line of
them is data. The response that delivers any export carries the label as a
field as well, so a format that cannot hold it is never shown as final.

**Determinism.** The label holds no clock and no random value, decisions are
listed in a fixed order, and each question is flattened to one line, so a
question can never end a comment early. With no label passed, every export is
exactly what it was before.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace

import yaml

#: Stated on every final label of a model: model sign-off (``MODEL_APPROVED``)
#: has no second-person rule, whatever the decisions behind it had.
SIGN_OFF_NOTE = "Model sign-off is not subject to separation of duties."

#: The line comment each labelled file type takes, by extension.
_COMMENT = {".sql": "--", ".yml": "#", ".yaml": "#", ".js": "//", ".lkml": "#", ".proto": "//"}


def flatten(text: str) -> str:
    """One line, single-spaced: safe inside any line comment."""
    return " ".join(text.split())


@dataclass(frozen=True)
class DecisionLine:
    """A decision as an export shows it."""

    decision_id: uuid.UUID
    title: str
    #: ``open``, ``proposed``, ``decided, awaiting sign-off``, or ``settled``.
    state: str
    #: How it is settled (``separation.settlement_of``), or None while it is not.
    settled_by: str | None

    def as_dict(self) -> dict[str, object]:
        return {"decision_id": str(self.decision_id), "title": self.title, "state": self.state,
                "settled_by": self.settled_by}


@dataclass(frozen=True)
class ExportApproval:
    """What an export says about its own standing."""

    approved: bool
    version: int
    open_blocking: tuple[DecisionLine, ...] = ()
    single_operator: tuple[DecisionLine, ...] = ()
    #: What ``approved`` is about, when it is not the model: a mapping export
    #: names the mapping document.
    subject: str | None = None
    #: The SQL dialect the export was rendered in, for an export that has one.
    dialect: str | None = None
    #: Why an approval no longer holds: each of the things it covered that moved.
    lapsed: tuple[str, ...] = ()

    def rendered_for(self, dialect: str | None) -> ExportApproval:
        """This standing, for an export rendered in ``dialect`` (None: none)."""
        return replace(self, dialect=dialect)

    @property
    def final(self) -> bool:
        return self.approved and not self.open_blocking

    @property
    def label(self) -> str:
        if self.final:
            count = len(self.single_operator)
            label = f"final (single-operator exceptions: {count})" if count else "final"
            # Flattened: a seed export passes its dialect through unvalidated.
            return f"{label}; rendered for {flatten(self.dialect)}" if self.dialect else label
        reasons = []
        if self.open_blocking:
            reasons.append(f"open decisions {len(self.open_blocking)}")
        if not self.approved:
            what = f"{self.subject} " if self.subject else ""
            if self.lapsed:
                reasons.append(f"{what}approval lapsed ({', '.join(self.lapsed)})")
            else:
                reasons.append(f"{what}not approved at version {self.version}")
        return "draft: " + "; ".join(reasons)

    @property
    def note(self) -> str | None:
        return SIGN_OFF_NOTE if self.final and self.subject is None else None

    def lines(self) -> list[str]:
        """The label and everything it names, one line each, in a fixed order."""
        lines = [f"Approval: {self.label}"]
        lines += [f"Open blocking decision: {d.title} ({d.state})" for d in self.open_blocking]
        lines += [f"Settled by single-operator exception, not an independent sign-off: {d.title}"
                  for d in self.single_operator]
        if self.note:
            lines.append(self.note)
        return lines

    def as_dict(self) -> dict[str, object]:
        return {"label": self.label, "final": self.final, "approved": self.approved, "version": self.version,
                "dialect": self.dialect, "lapsed": list(self.lapsed), "open_blocking_decisions": [d.as_dict() for d in self.open_blocking],
                "single_operator_decisions": [d.as_dict() for d in self.single_operator],
                "note": self.note, "lines": self.lines()}


def apply(files: Mapping[str, str], kind: str, approval: ExportApproval | None) -> dict[str, str]:
    """``files`` with the label written into each file that can hold it.

    ``kind`` is the export: ``ddl``, ``dbt``, ``cube``, ``lookml``,
    ``metricflow``, ``odcs``, ``avro``, ``protobuf`` or ``seed``.
    """
    if approval is None:
        return dict(files)
    return {path: _label(path, text, kind, approval) for path, text in files.items()}


def _label(path: str, text: str, kind: str, approval: ExportApproval) -> str:
    extension = os.path.splitext(path)[1].lower()
    if kind == "odcs" and extension in (".yaml", ".yml"):
        return _odcs(text, approval)
    if extension == ".avsc":
        return _avro(text, approval)
    if kind == "dbt" and extension == ".sql":
        return text  # dbt renders a model's comments through Jinja; the YAML carries the label
    prefix = _COMMENT.get(extension)
    if prefix is None:
        return text  # CSV data and notes files
    return after_leading_comments(text, prefix, approval.lines())


def after_leading_comments(text: str, prefix: str, lines: list[str]) -> str:
    """Insert ``lines`` as comments after the file's leading comment block, so
    a header that is already first (the export gaps) stays first."""
    existing = text.splitlines(keepends=True)
    at = 0
    while at < len(existing) and existing[at].startswith(prefix):
        at += 1
    label = "".join(f"{prefix} {no_jinja(line)}\n" for line in lines)
    return "".join(existing[:at]) + label + "".join(existing[at:])


_JINJA = {"{{": "{ {", "}}": "} }", "{%": "{ %", "%}": "% }", "{#": "{ #", "#}": "# }"}


def no_jinja(line: str) -> str:
    """``line`` with every Jinja delimiter broken apart.

    SQL is often read through Jinja even in its comments (dbt, and sqlfluff's
    default templater), so a question containing ``{{`` would make the file
    unreadable to them. The response carries the question as written.
    """
    while any(delimiter in line for delimiter in _JINJA):  # "{{{" leaves "{{" after one pass
        for delimiter, broken in _JINJA.items():
            line = line.replace(delimiter, broken)
    return line


def _odcs(text: str, approval: ExportApproval) -> str:
    """A root ``customProperties`` entry. ``status`` stays ``draft``."""
    custom = {"customProperties": [{"property": "modelboxApproval", "value": approval.label},
                                   {"property": "modelboxApprovalLines", "value": approval.lines()}]}
    return text + yaml.safe_dump(custom, sort_keys=False, default_flow_style=False)


def _avro(text: str, approval: ExportApproval) -> str:
    """The record's ``doc``: the label and the note, but not the decisions'
    questions, which a schema's doc is no place for (a named limit; the
    response carries them)."""
    record = json.loads(text)
    doc = " ".join(part for part in (f"ModelBox approval: {approval.label}.", approval.note) if part)
    labelled: dict[str, object] = {}
    for key, value in record.items():
        labelled[key] = value
        if key == "namespace":
            labelled["doc"] = doc
    labelled.setdefault("doc", doc)
    return json.dumps(labelled, indent=2)
