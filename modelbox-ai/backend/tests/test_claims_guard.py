"""The claims guard: wording no public surface may use (Sprint 8, owner decision).

This repository is public, so everything in it is a public surface: the guard
reads every text file git tracks, and every new one not yet added. Barred on
any line:

* "BCBS 239 compliant" in any form, and "BCBS 239 requires ...": BCBS 239
  binds G-SIBs and says little about dictionaries; what may be said is
  "definitions, owners, sources and validation rules of the kind BCBS 239
  expects";
* "meets regulatory requirements";
* "industry-standard STTM": there is no such standard;
* any citation of the superseded model-risk letter. The current guidance is
  SR 26-2 (April 2026), which is what a document cites;
* an accuracy figure for finding PII (Sprint 9 Step 4, owner: "No accuracy
  figures anywhere"): no reliable published precision or recall exists for
  metadata-only PII detection, and ours is not measured. A line naming PII
  with a percentage, or with precision, recall, accuracy or F1 and a number,
  is barred.

Barred in any sentence, however its lines are wrapped (v1.14.0):

* that one provider key enables every AI task, without saying "US or EU": an
  APAC key serves only the tasks that list its provider, unless the operator
  allows that region;
* that separation of duties is guaranteed, ensured or proven, or that every
  approval needs a second person: it is a process control with stated limits.

Barred from v1.14.1 until the egress ledger counted requests, and allowed since
``test_ledger_counts_requests`` holds it to that count:

* that the ledger has one row per request, or that every request is recorded.

And a document that mentions separation of duties states all three limits:
people are compared by account, model sign-off is outside the rule, and a
single-operator exception exists.

This file names the barred wording in order to bar it, so it is the one
surface not scanned.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
#: Tracked files that hold no prose a reader sees as text.
_BINARY = frozenset({".png", ".ico", ".jpg", ".jpeg", ".gif", ".woff", ".woff2", ".pdf", ".zip"})

_OLD_LETTER = "SR 11-7"
_ANY_CASE = re.IGNORECASE
BARRED = {
    "BCBS 239 compliance claim": re.compile(r"BCBS\s*239[\s-]*compliant|compliant\s+with\s+BCBS\s*239", _ANY_CASE),
    "what BCBS 239 requires": re.compile(r"BCBS\s*239\s+requires", _ANY_CASE),
    "meets regulatory requirements": re.compile(r"\bmeets?\s+(all\s+)?regulatory\s+requirements", _ANY_CASE),
    "industry-standard STTM": re.compile(r"industry[\s-]+standard\s+STTM", _ANY_CASE),
    "the superseded model-risk letter": re.compile(r"\bSR\s*11-7\b", _ANY_CASE),
    # On a line naming PII: a metric word and a number close together within
    # one clause ("precision of 0.92", "0.92 recall"), or a percentage with a
    # metric word ("95% accurate"). A percentage alone is not a claim of
    # accuracy: a rubric weight or a survey share names PII with one.
    "an accuracy figure for finding PII": re.compile(
        r"^(?=.*\bPII\b)(?=.*(\b(precision|recall|accuracy|F1)\b[^\d.,;:]{0,12}\d"
        r"|\d(\.\d+)?\s?(precision|recall|accuracy|F1)\b"
        r"|(?=.*\b(precision|recall|accura\w*|F1)\b).*\d+(\.\d+)?\s?%))", _ANY_CASE),
}

# Read on whole sentences, because a claim about keys is usually wrapped. The
# first is anchored: a JSON file has no sentence ends and is read as one, so
# trying the pattern from every position in it would take minutes.
BARRED_SENTENCES = {
    "one key enables every AI task": re.compile(
        r"^(?!.*\bUS\s+or\s+EU\b)"
        r"(?=.*\b(one|any|single|a)\b[^.]{0,60}\b(key|provider)s?\b)"
        r"(?=.*\b(every|all|any)\s+(the\s+)?AI\s+(task|feature)s?\b)"
        r"(?=.*\b(enables?|makes?|unlocks?|enough|covers?|powers?|runs?|available|needs?|needed|works?)\b)",
        _ANY_CASE),
    "a guarantee of separation of duties": re.compile(
        r"\b(guarantee|ensure|prove)[sd]?\b[^.]{0,40}\bseparation\s+of\s+duties\b", _ANY_CASE),
    "every approval needs a second person": re.compile(
        r"\b(every|all)\s+(approval|sign-off|decision)s?\b[^.]{0,30}\b(second|two|independent)\b", _ANY_CASE),
}

_DUTIES = re.compile(r"separation\s+of\s+duties", _ANY_CASE)
DUTIES_LIMITS = {
    "people are compared by account": re.compile(r"compared\s+by\s+account", _ANY_CASE),
    "model sign-off is outside the rule": re.compile(
        r"model\s+sign-off(\s+itself)?\s+is\s+not\s+subject\s+to\s+separation\s+of\s+duties", _ANY_CASE),
    "a single-operator exception exists": re.compile(r"single-operator\s+exception", _ANY_CASE),
}


def _surfaces() -> dict[str, str]:
    """Every text file of the repository, by its path from the root."""
    listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                            cwd=REPO, capture_output=True, check=True).stdout.decode("utf-8")
    paths = [REPO / name for name in sorted(set(listed.split("\0"))) if name]
    this = Path(__file__).resolve()
    return {p.relative_to(REPO).as_posix(): p.read_text(encoding="utf-8", errors="replace")
            for p in paths if p.is_file() and p.suffix.lower() not in _BINARY and p.resolve() != this}


def _sentences(text: str) -> list[tuple[int, str]]:
    """Each sentence with its paragraph's first line, comment and list marks removed."""
    found, block, start = [], [], 1
    for number, line in enumerate([*text.splitlines(), ""], start=1):
        bare = re.sub(r"^\s*([#>*|/-]+\s+)*", "", line).strip().replace("**", "").replace("`", "")
        if bare:
            start = start if block else number
            block.append(bare)
        elif block:
            found += [(start, s) for s in re.split(r"(?<=[.!?:])\s+", " ".join(block))]
            block = []
    return found


def _violations(sources: dict[str, str]) -> list[str]:
    found = []
    for name, text in sources.items():
        for number, line in enumerate(text.splitlines(), start=1):
            found += [f"{name}:{number}: {label}" for label, rule in BARRED.items() if rule.search(line)]
        for number, sentence in _sentences(text):
            found += [f"{name}:{number}: {label}" for label, rule in BARRED_SENTENCES.items()
                      if rule.search(sentence)]
        if name.endswith(".md"):
            whole = " ".join(re.sub(r"[*>`]", "", text).split())
            if _DUTIES.search(whole):
                found += [f"{name}: mentions separation of duties without its limit: {limit}"
                          for limit, rule in DUTIES_LIMITS.items() if not rule.search(whole)]
    return found


def test_no_public_surface_uses_barred_wording() -> None:
    sources = _surfaces()
    for expected in ("modelbox-ai/README.md", "modelbox-ai/CHANGELOG.md", "modelbox-ai/STATE.md",
                     "modelbox-ai/.env.example", "modelbox-ai/config/model_router.yaml",
                     "modelbox-ai/docs/USER_GUIDE.md", "modelbox-ai/docs/marketing/PROOF_LOG.md",
                     "modelbox-ai/frontend/public/content/USER_GUIDE.md", "modelbox-ai/frontend/src/app/page.tsx",
                     ".github/workflows/ci.yml", "ModelBox AI Use Cases.md"):
        assert expected in sources, f"fixture sanity: {expected} is scanned"
    assert _violations(sources) == []


@pytest.mark.parametrize("sentence", [
    "ModelBox makes your dictionary BCBS 239 compliant.",
    "Fully compliant with BCBS 239.",
    "BCBS 239 requires column-level lineage.",
    "The export meets regulatory requirements.",
    "An industry-standard STTM in one click.",
    "Validated as a model under " + _OLD_LETTER + ".",
    "PII suggestions are 95% accurate.",
    "The PII rules reach a precision of 0.92.",
    "Recall of 88 on PII columns.",
    "Provider configuration: one key enables every AI task.",
    "Set any provider key, and\nevery AI task is available.",
    "# A single key is enough\n# for all AI tasks.",
    "One configured provider is enough for every AI task.",
    ("ModelBox guarantees separation of duties. People are compared by account, model sign-off is not "
     "subject to separation of duties, and a single-operator exception exists."),
    "Every approval is made by a second person.",
])
def test_negative_control_each_barred_form_is_found(sentence: str) -> None:
    assert _violations({"docs/synthetic.md": sentence}) != []


_LIMITED = ("Whoever shaped a decision cannot settle it (separation of duties). People are compared by\n"
            "account. Model sign-off is not subject to separation of duties. Where nobody else could settle it,\n"
            "a **single-operator exception** is recorded.")


def test_a_document_on_separation_of_duties_states_its_limits() -> None:
    assert _violations({"docs/synthetic.md": _LIMITED}) == []


@pytest.mark.parametrize("dropped", ["People are compared by\naccount.",
                                     "Model sign-off is not subject to separation of duties.",
                                     "a **single-operator exception** is recorded."])
def test_negative_control_each_missing_limit_is_found(dropped: str) -> None:
    assert dropped in _LIMITED, "fixture sanity: the limit is in the text it is dropped from"
    assert len(_violations({"docs/synthetic.md": _LIMITED.replace(dropped, "")})) == 1


def test_the_allowed_wording_passes() -> None:
    assert _violations({"docs/synthetic.md": (
        "Definitions, owners, sources and validation rules of the kind BCBS 239 expects; "
        "attribute-level lineage from source to target; model-risk guidance is SR 26-2."
    )}) == []
    assert _violations({"docs/synthetic.md": (
        "A PII suggestion carries no accuracy figure; it is anchored on NIST SP 800-122 §2.2."
    )}) == []
    # A weight or a share is not an accuracy claim.
    assert _violations({"docs/synthetic.md": "| PII classification | 25% | Every sensitive column classified |"}) == []
    # Barred from v1.14.1 until the ledger counted requests.
    assert _violations({"docs/synthetic.md": (
        "Every request that carries a prompt is recorded before it is sent, one attempt per request."
    )}) == []
    # The claim about keys, with the condition that makes it true.
    assert _violations({"docs/synthetic.md": (
        "Any single US or EU provider key makes\nevery AI task available. "
        "A configured key is not consent to send every AI task to that provider."
    )}) == []
