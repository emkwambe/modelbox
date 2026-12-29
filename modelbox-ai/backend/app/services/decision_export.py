"""Decisions as a file: one, every one in a workspace, or the open ones.

The **workshop agenda** is this export and nothing else: the same document,
holding only the decisions still open (:func:`is_open`), blocking first and
then oldest.

:func:`build` reads the ledger into one document, and :func:`to_json` and
:func:`to_markdown` both render that document, so the two formats cannot
disagree about what happened. A decision's state is folded from the events the
file lists (``decision_store.project``), never read beside them, so a file
cannot show a state its own history does not add up to.

* **The history is whole.** Every event is listed, in order, and each carries
  its position (``payload.seq``); Markdown says "Event 3 of 9".
* **An exception is never shown as a sign-off by someone else.** Every act done
  under a single-operator exception is labelled :data:`NOT_INDEPENDENT`.
* **Every file states the limits of separation of duties** (:data:`LIMITS`).
* **Text people entered cannot pass for the file's own.** In Markdown it is
  put on one line and escaped (:func:`_text`), so a comment cannot add a
  heading or an event. JSON carries it exactly as entered.
"""

from __future__ import annotations

import datetime
import json
import re
import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.__version__ import __version__
from app.models.metadata_store import (
    DataModel,
    Decision,
    DecisionEvent,
    DecisionEvidence,
    SeparationException,
    User,
    Workspace,
)
from app.services import decision_store as store
from app.services import separation

Scope = Literal["decision", "all", "open"]

FORMAT = "modelbox-decisions"
FORMAT_VERSION = 1

#: What an act under a single-operator exception is called, everywhere.
NOT_INDEPENDENT = "not an independent sign-off"

#: Stated in every file, because every file shows who settled what.
LIMITS = (
    "People are compared by account: one person with two unlinked accounts counts as two.",
    "Model sign-off is not subject to separation of duties.",
    ("A single-operator exception exists: where nobody else in the workspace could settle a decision, the one "
     f"approver may, and the act is recorded and labelled \"{NOT_INDEPENDENT}\"."),
)

_ORDER = {"decision": "one decision", "all": "oldest first", "open": "blocking first, then oldest first"}


def now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _moment(value: datetime.datetime) -> datetime.datetime:
    """The time in UTC. SQLite returns a naive one, which is UTC."""
    aware = value if value.tzinfo else value.replace(tzinfo=datetime.timezone.utc)
    return aware.astimezone(datetime.timezone.utc)


def _utc(value: datetime.datetime) -> str:
    """ISO 8601 in UTC, for showing. Never sorted by: ``00.5Z`` is before ``00Z`` as text."""
    return _moment(value).isoformat().replace("+00:00", "Z")


def is_open(state: store.Projection | Decision, settled_by: str | None) -> bool:
    """Whether a decision still needs an answer or a settlement.

    Undecided is open. A decided one is open only while it is blocking and not
    settled, which is the rule every export's label uses
    (``approval.governing_decisions``). A superseded one is not: its
    replacement is.
    """
    if state.status == "decided":
        return state.blocking and settled_by is None
    return state.status != "superseded"


# ---------------------------------------------------------------------------
# The document
# ---------------------------------------------------------------------------
async def build(session: AsyncSession, workspace: Workspace, scope: Scope, *,
                decision: Decision | None = None) -> dict[str, Any]:
    """The document both formats render. ``decision`` is given for scope ``decision``."""
    if (scope == "decision") != (decision is not None):
        raise ValueError("name the decision for scope 'decision', and only then")
    if decision is not None:
        ids = [decision.decision_id]
    else:
        ids = list((await session.execute(select(Decision.decision_id).where(
            Decision.workspace_id == workspace.workspace_id))).scalars())
    events: dict[uuid.UUID, list[DecisionEvent]] = defaultdict(list)
    for event in (await session.execute(select(DecisionEvent).where(DecisionEvent.decision_id.in_(ids)))).scalars():
        events[event.decision_id].append(event)
    evidence: dict[uuid.UUID, list[DecisionEvidence]] = defaultdict(list)
    for row in (await session.execute(select(DecisionEvidence).where(
            DecisionEvidence.decision_id.in_(ids)))).scalars():
        evidence[row.decision_id].append(row)
    exceptions: dict[uuid.UUID, list[SeparationException]] = defaultdict(list)
    for exc in (await session.execute(select(SeparationException).where(
            SeparationException.subject_kind == "decision", SeparationException.subject_id.in_(ids)))).scalars():
        exceptions[exc.subject_id].append(exc)
    titles = {row.model_id: row.title for row in (await session.execute(select(
        DataModel.model_id, DataModel.title).where(DataModel.workspace_id == workspace.workspace_id))).all()}

    histories = {i: sorted(events[i], key=_position) for i in ids}
    opened = {str(i): _moment(history[0].recorded_at) for i, history in histories.items()}
    decisions = [_decision(i, histories[i], evidence[i], exceptions[i], titles) for i in ids]
    emails = await _emails(session, decisions)
    for entry in decisions:
        entry["assignee_email"] = emails.get(entry["assignee_user_id"])
    if scope == "open":
        decisions = [d for d in decisions if d["open"]]
    decisions.sort(key=lambda d: (scope == "open" and not d["blocking"], opened[d["decision_id"]], d["decision_id"]))
    return {
        "format": FORMAT, "format_version": FORMAT_VERSION, "scope": scope, "order": _ORDER[scope],
        "exported_at": _utc(now()), "appliance_version": __version__,
        "workspace": {"workspace_id": str(workspace.workspace_id), "name": workspace.name},
        "separation_of_duties_limits": list(LIMITS),
        "decision_count": len(decisions), "decisions": decisions,
    }


def _position(event: DecisionEvent) -> tuple[int, datetime.datetime, str]:
    """An event's place in its history. Two acts recorded at the same moment
    can hold one position, and are then ordered by time and id."""
    return int(event.payload[store.SEQ]), _moment(event.recorded_at), str(event.event_id)


async def _emails(session: AsyncSession, decisions: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    ids = {uuid.UUID(d["assignee_user_id"]) for d in decisions if d["assignee_user_id"]}
    rows = (await session.execute(select(User.user_id, User.email).where(User.user_id.in_(ids)))).all()
    return {str(r.user_id): r.email for r in rows}


def _actor(event: DecisionEvent) -> dict[str, Any]:
    return {"kind": event.actor_kind, "user_id": _id(event.actor_user_id), "email": event.actor_email,
            "name": event.actor_name}


def _id(value: uuid.UUID | None) -> str | None:
    return str(value) if value else None


def _event(event: DecisionEvent) -> dict[str, Any]:
    """An event as the API shows it (``schemas.decision.EventView``), its payload as stored."""
    return {
        "event_id": str(event.event_id), "kind": event.kind, "refers_to_event_id": _id(event.refers_to_event_id),
        "actor_kind": event.actor_kind, "actor_user_id": _id(event.actor_user_id), "actor_email": event.actor_email,
        "actor_name": event.actor_name, "recorder_user_id": str(event.recorder_user_id),
        "recorder_email": event.recorder_email, "credential": event.credential, "channel": event.channel,
        "attestation_status": event.attestation_status, "recorded_at": _utc(event.recorded_at),
        "occurred_on": event.occurred_on.isoformat() if event.occurred_on else None, "payload": event.payload,
    }


def _decision(decision_id: uuid.UUID, events: Sequence[DecisionEvent], evidence: Sequence[DecisionEvidence],
              exceptions: Sequence[SeparationException], titles: Mapping[uuid.UUID, str]) -> dict[str, Any]:
    state = store.project(events)
    settled_by = separation.settlement_of(state, events)
    by_id = {e.event_id: e for e in events}
    opened = events[0]
    decided = by_id.get(state.decided_event_id) if state.decided_event_id else None
    accepted = decided.refers_to_event_id if decided else None
    withdrawn = store.withdrawn_evidence(events)
    # In the history's order, by the event that recorded each: a time can be shared.
    place = {e.event_id: at for at, e in enumerate(events)}
    exceptions = sorted((x for x in exceptions if x.approval_ref in place), key=lambda x: place[x.approval_ref])
    cited = {str(e.payload["evidence_id"]): at for at, e in enumerate(events) if e.kind == "evidence_added"}
    evidence = sorted((e for e in evidence if str(e.evidence_id) in cited), key=lambda e: cited[str(e.evidence_id)])
    return {
        "decision_id": str(decision_id), "question": state.question, "status": state.status,
        "open": is_open(state, settled_by), "blocking": state.blocking, "origin": state.origin,
        "domain_owner": state.domain_owner, "assignee_user_id": _id(state.assignee_user_id), "assignee_email": None,
        "opened_at": _utc(opened.recorded_at), "opened_by": _actor(opened), "opened_entered_by": opened.recorder_email,
        "superseded_by": _id(state.superseded_by),
        "elements": state.elements,
        #: Every model the history names, by its title now; null once it is deleted.
        "model_titles": {model_id: titles.get(uuid.UUID(model_id)) for model_id in _models_named(events)},
        "proposals": [{
            "event_id": str(e.event_id), "hypothesis": e.payload["hypothesis"],
            "confidence": e.payload.get("confidence"), "proposed_by": _actor(e), "entered_by": e.recorder_email,
            "recorded_at": _utc(e.recorded_at), "accepted": e.event_id == accepted,
        } for e in events if e.kind == "proposed"],
        "evidence": [{
            "evidence_id": str(e.evidence_id), "kind": e.kind, "ref_id": _id(e.ref_id), "ref_text": e.ref_text,
            "snapshot": e.snapshot, "added_by_email": e.added_by_email, "added_at": _utc(e.added_at),
            "withdrawn": e.evidence_id in withdrawn,
        } for e in evidence],
        "decided": None if decided is None else {
            "event_id": str(decided.event_id), "hypothesis": state.hypothesis, "decided_by": _actor(decided),
            "entered_by": decided.recorder_email, "channel": decided.channel,
            "recorded_at": _utc(decided.recorded_at),
            "occurred_on": decided.occurred_on.isoformat() if decided.occurred_on else None,
            "attestation_status": store.attestation_status(events, decided.event_id),
        },
        "sign_offs": [{
            "event_id": str(e.event_id), "signed_off_by": _actor(e), "recorded_at": _utc(e.recorded_at),
            "single_operator_exception": bool(e.payload.get("single_operator_exception")),
            "label": NOT_INDEPENDENT if e.payload.get("single_operator_exception") else None,
        } for e in events if decided is not None and e.kind == "signed_off"
            and e.refers_to_event_id == decided.event_id],
        "settled_by": settled_by,
        "single_operator_exceptions": [_exception(x, by_id[x.approval_ref]) for x in exceptions],
        "event_count": len(events), "events": [_event(e) for e in events],
    }


def _models_named(events: Sequence[DecisionEvent]) -> list[str]:
    """Each model id in the history, once, in the order first named."""
    named: dict[str, None] = {}
    for event in events:
        for item in [*event.payload.get("elements", []), event.payload]:
            if item.get("model_id"):
                named[str(item["model_id"])] = None
    return list(named)


def _exception(row: SeparationException, act: DecisionEvent) -> dict[str, Any]:
    members = {m["user_id"]: m["email"] for m in row.members_snapshot.get("members", [])}
    return {
        "exception_id": str(row.exception_id), "label": NOT_INDEPENDENT, "act": act.kind,
        "event_id": str(act.event_id), "approver_email": row.approver_email, "recorded_at": _utc(row.recorded_at),
        "other_eligible_approvers": row.eligible_count,
        "excluded": [{"user_id": user_id, "email": members.get(user_id), "reasons": reasons}
                     for user_id, reasons in row.excluded.items()],
    }


# ---------------------------------------------------------------------------
# JSON
# ---------------------------------------------------------------------------
def to_json(document: Mapping[str, Any]) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------
#: Controls, and the marks that reverse the direction text is read in.
_UNSEEN = re.compile("[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
#: Everything Markdown or HTML gives a meaning mid-line. An underscore inside a
#: word has none, so ``order_lines`` stays readable.
_MARKS = re.compile(r"[\\`*\[\]<>|~&$#]|(?<![^\W_])_|_(?![^\W_])")


def _text(value: object) -> str:
    """Entered text, on one line, meaning nothing to Markdown."""
    line = _UNSEEN.sub("\N{REPLACEMENT CHARACTER}", " ".join(str(value).split()))
    return _MARKS.sub(lambda m: "\\" + m.group(), line)


def _who(actor: Mapping[str, Any]) -> str:
    if actor["kind"] == "ai":
        return "the AI"
    if actor["kind"] == "named":
        return f"{_text(actor['name'])} (named in text, no account)"
    return _text(actor["email"])


def _said(actor: Mapping[str, Any], entered_by: str) -> str:
    """Who said it, and who entered it when that is someone else."""
    who = _who(actor)
    return who if actor["kind"] == "person" and actor["email"] == entered_by else (
        f"{who}, entered by {_text(entered_by)}")


def _element(element: Mapping[str, Any], titles: Mapping[str, str | None]) -> str:
    model_id = str(element["model_id"])
    title = titles.get(model_id)
    parts = [f"model {_text(title)}" if title else f"model {model_id} (no longer in this workspace)"]
    if element.get("entity_name"):
        name = str(element["entity_name"])
        if element.get("column_name"):
            name += f".{element['column_name']}"
        parts.append(_text(name))
    if element.get("relationship_ref"):
        parts.append(f"relationship {_text(element['relationship_ref'])}")
    return ", ".join(parts) if len(parts) > 1 else f"{parts[0]}, the whole model"


def _value(value: object) -> str:
    return _text(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))


_TITLE = {"decision": "Decision", "all": "Decisions", "open": "Workshop agenda, open decisions"}
_ACT = {"signed_off": "signed the decision off", "blocking_changed": "turned blocking off",
        "superseded": "superseded the decision", "elements_changed": "removed elements"}
_SETTLED = {"sign_off": "signed off by someone who did not shape it",
            "attestation": "confirmed by the person who decided it, who did not shape it",
            "single_operator_exception": f"signed off under a single-operator exception, **{NOT_INDEPENDENT}**"}


def to_markdown(document: Mapping[str, Any]) -> str:
    count = document["decision_count"]
    lines = [
        f"# {_TITLE[document['scope']]}: {_text(document['workspace']['name'])}", "",
        f"- Exported: {document['exported_at']}",
        f"- ModelBox version: {document['appliance_version']}",
        f"- Workspace ID: {document['workspace']['workspace_id']}",
    ]
    if document["scope"] != "decision":
        lines.append(f"- Decisions: {count}, {document['order']}")
    if not count:
        lines += ["", "No open decisions." if document["scope"] == "open" else "No decisions."]
    for number, decision in enumerate(document["decisions"], start=1):
        lines += ["", *_decision_lines(number, decision)]
    lines += ["", "## Limits of separation of duties", "", *[f"- {limit}" for limit in
                                                            document["separation_of_duties_limits"]],
              "", "Text that people entered is shown on one line. The JSON export carries it exactly as entered."]
    return "\n".join(lines) + "\n"


def _status(decision: Mapping[str, Any]) -> str:
    status = str(decision["status"])
    if status == "decided" and decision["open"]:
        status = "decided, awaiting sign-off"
    return f"{status}, {'**blocking**' if decision['blocking'] else 'not blocking'}"


def _decision_lines(number: int, d: Mapping[str, Any]) -> list[str]:
    titles = d["model_titles"]
    place = {e["event_id"]: at for at, e in enumerate(d["events"], start=1)}
    lines = [f"## {number}. {_text(d['question'])}", "",
             f"- Status: {_status(d)}",
             f"- Domain owner: {_text(d['domain_owner']) if d['domain_owner'] else 'not named'}",
             f"- Assigned to: {_text(d['assignee_email'] or d['assignee_user_id'] or 'nobody')}",
             f"- Opened: {d['opened_at']} by {_said(d['opened_by'], d['opened_entered_by'])}"]
    if d["superseded_by"]:
        lines.append(f"- Superseded by: decision {d['superseded_by']}")
    lines.append(f"- Decision ID: {d['decision_id']}")

    lines += ["", "### Concerns", ""]
    lines += [f"- {_element(e, titles)}" for e in d["elements"]] or ["No model element is named."]

    lines += ["", "### Proposals", ""]
    for p in d["proposals"]:
        confidence = "" if p["confidence"] is None else f", confidence {p['confidence']}"
        # Never a line that starts with entered text: "# x" would be a heading.
        lines.append(f"- {'**Accepted:**' if p['accepted'] else 'Proposed:'} {_text(p['hypothesis'])} "
                     f"({_said(p['proposed_by'], p['entered_by'])}, {p['recorded_at']}{confidence})")
    if not d["proposals"]:
        lines.append("None yet.")

    lines += ["", "### Evidence cited", ""]
    for e in d["evidence"]:
        what = _text(e["ref_text"]) if e["ref_text"] else f"{e['ref_id']}"
        shown = f", shown as {_value(e['snapshot'])}" if e["snapshot"] else ""
        lines.append(f"- {'**Withdrawn:** ' if e['withdrawn'] else ''}{e['kind'].replace('_', ' ')}: {what}{shown} "
                     f"({_text(e['added_by_email'])}, {e['added_at']})")
    if not d["evidence"]:
        lines.append("None cited.")

    lines += ["", "### Decision and sign-off", ""]
    decided = d["decided"]
    if decided is None:
        lines.append("- Not decided.")
    else:
        lines += [f"- Decided: {_text(decided['hypothesis'])}",
                  f"- Decided by: {_said(decided['decided_by'], decided['entered_by'])}, {decided['recorded_at']}"
                  + (f", on {decided['occurred_on']}" if decided["occurred_on"] else "")
                  + f" ({'confirmed' if decided['attestation_status'] == 'attested' else 'not yet confirmed'} "
                    "by that person)"]
        for s in d["sign_offs"]:
            lines.append(f"- Signed off by: {_who(s['signed_off_by'])}, {s['recorded_at']}"
                         + (f", under a single-operator exception: **{s['label']}**" if s["label"] else ""))
        if not d["sign_offs"]:
            lines.append("- Signed off by: nobody")
        unsettled = "not yet" if d["blocking"] else "not required, because it is not blocking"
        lines.append(f"- Settled: {_SETTLED[d['settled_by']] if d['settled_by'] else unsettled}")

    if d["single_operator_exceptions"]:
        lines += ["", "### Single-operator exceptions", ""]
    for x in d["single_operator_exceptions"]:
        excluded = "; ".join(f"{_text(p['email'] or p['user_id'])} ({_text(', '.join(p['reasons']))})"
                             for p in x["excluded"])
        lines.append(f"- **{x['label'][0].upper()}{x['label'][1:]}:** {_text(x['approver_email'])} "
                     f"{_ACT.get(x['act'], x['act'])} at {x['recorded_at']} (event {place[x['event_id']]}). "
                     f"Other eligible approvers then: {x['other_eligible_approvers']}. Excluded: {excluded}.")

    size = "1 event" if d["event_count"] == 1 else f"{d['event_count']} events, in order"
    lines += ["", f"### Event history ({size})", ""]
    for at, event in enumerate(d["events"], start=1):
        lines += _event_lines(at, d["event_count"], event, titles, place)
    return lines


def _event_lines(at: int, count: int, event: Mapping[str, Any], titles: Mapping[str, str | None],
                 place: Mapping[str, int]) -> list[str]:
    actor = {"kind": event["actor_kind"], "email": event["actor_email"], "name": event["actor_name"]}
    line = (f"- **Event {at} of {count}** · {event['recorded_at']} · {event['kind'].replace('_', ' ')} · "
            f"{_said(actor, event['recorder_email'])}")
    if event["channel"] != "portal":
        line += f" · channel: {event['channel'].replace('_', ' ')}"
    if event["credential"] == "api_key":
        line += " · with an API key"
    lines = [line]
    if event["refers_to_event_id"]:
        lines.append(f"  - refers to: event {place.get(event['refers_to_event_id'], event['refers_to_event_id'])}")
    for key in ("attestation_status", "occurred_on"):
        if event[key]:
            lines.append(f"  - {key.replace('_', ' ')}: {event[key]}")
    for key, value in event["payload"].items():
        changed = event["kind"].endswith("_changed")  # clearing a value is the change: say so
        if key == store.SEQ or (value is None and not changed):
            continue
        name = _text(key.replace("_", " "))
        if value is None:
            shown = "none"
        elif key == "elements":
            shown = "; ".join(_element(e, titles) for e in value) or "none"
        elif key == "single_operator_exception":
            shown = f"yes, {NOT_INDEPENDENT}" if value else "no"
        else:
            shown = _value(value)
        lines.append(f"  - {name}: {shown}")
    lines.append(f"  - event ID: {event['event_id']}")
    return lines
