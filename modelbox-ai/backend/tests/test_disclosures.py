"""What the documents say of backups, model weights and typed text, and that no route deletes it."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.routing import APIRoute

from app.api.v1.endpoints import jobs

DOCS = Path(__file__).resolve().parents[2] / "docs"

SAID = [
    ("OPERATOR_GUIDE.md", ("Keep backups on encrypted storage with restricted access. The folder holds .env, and with it "
                          "any provider key.")),
    ("AVAILABILITY.md", ("If you run a local model, keep your own copy of its weights: a host without internet access "
                        "can't download them again.")),
    ("marketing/PROOF_LOG.md", ("The lost-server restore was tested on the same machine after it was wiped, not on a "
                               "second machine.")),
    ("SECURITY_FAQ.md", ("stored unencrypted with the drafting job, whether or not the draft succeeds, so it is in every "
                        "backup. It can't be deleted on its own")),
    ("USER_GUIDE.md", "stored unencrypted in the database, so it is in every backup, and it can't be deleted on its own"),
    ("OPERATOR_GUIDE.md", "It also holds, unencrypted, the requirement text that people typed"),
]


@pytest.mark.parametrize(("document", "sentence"), SAID)
def test_it_is_said(document: str, sentence: str) -> None:
    text = (DOCS / document).read_text(encoding="utf-8")
    assert sentence in " ".join(text.replace("**", "").replace("`", "").split())


def test_no_route_deletes_or_changes_a_drafting_job() -> None:
    methods = {m for r in jobs.router.routes if isinstance(r, APIRoute) for m in r.methods}
    assert "POST" in methods, "fixture sanity: the routes are read"
    assert methods & {"DELETE", "PUT", "PATCH"} == set()
