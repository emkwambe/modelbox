"""The minimum role for every route in the appliance (Sprint 7, Step 2).

One table, read by `tests/test_route_policy.py`, which walks every route the
application serves and fails if a route is missing here, if an entry names a
route that no longer exists, or if a route's dependency chain does not carry
the role declared below.

Values:

* ``PUBLIC`` — no authentication. Only the routes in :data:`PUBLIC_ALLOWLIST`
  may be public, and adding one is a deliberate edit to that set.
* ``SCIM`` — authenticated by the SCIM bearer token, not by a user.
* ``AUTHENTICATED`` — any signed-in caller; the route reads or computes nothing
  that belongs to a workspace.
* A workspace role — ``VIEWER`` < ``MEMBER`` < ``APPROVER`` < ``ADMIN`` <
  ``OWNER``. Reads, validation and export need ``VIEWER``; anything that
  writes a graph, calls a model provider or introspects a database needs
  ``MEMBER``; connectors, API keys and the audit trail need ``ADMIN``.

Default deny: a route with no entry here fails the test, so a new route is
unreachable in CI until someone decides what it requires.
"""

from __future__ import annotations

PUBLIC = "PUBLIC"
SCIM = "SCIM"
AUTHENTICATED = "AUTHENTICATED"
# The appliance owner flag (`create-owner`), above every workspace role: it
# reads events that belong to no workspace.
APPLIANCE_OWNER = "APPLIANCE_OWNER"

#: The only routes that may be reached without authenticating.
PUBLIC_ALLOWLIST: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/health"),
        ("POST", "/api/v1/auth/token"),
        ("POST", "/api/v1/auth/register"),
    }
)

_V1 = "/api/v1"

ROUTE_POLICY: dict[tuple[str, str], str] = {
    ("GET", "/health"): PUBLIC,
    # --- auth --------------------------------------------------------------
    ("POST", f"{_V1}/auth/token"): PUBLIC,
    ("POST", f"{_V1}/auth/register"): PUBLIC,
    ("GET", f"{_V1}/auth/me"): AUTHENTICATED,
    ("POST", f"{_V1}/auth/api-keys"): "ADMIN",
    ("GET", f"{_V1}/auth/api-keys"): "ADMIN",
    ("DELETE", f"{_V1}/auth/api-keys/{{key_id}}"): "ADMIN",
    # --- synthesis jobs ----------------------------------------------------
    ("POST", f"{_V1}/jobs/synthesize"): "MEMBER",
    ("GET", f"{_V1}/jobs/{{job_id}}"): "VIEWER",
    # --- models ------------------------------------------------------------
    ("POST", f"{_V1}/model/synthesize"): "MEMBER",
    ("GET", f"{_V1}/model"): "VIEWER",
    ("POST", f"{_V1}/model/diff"): "VIEWER",
    ("POST", f"{_V1}/model/validate-graph"): AUTHENTICATED,
    ("GET", f"{_V1}/model/{{model_id}}"): "VIEWER",
    ("PATCH", f"{_V1}/model/{{model_id}}"): "MEMBER",
    ("DELETE", f"{_V1}/model/{{model_id}}"): "ADMIN",
    ("POST", f"{_V1}/model/{{model_id}}/approve"): "APPROVER",
    ("PUT", f"{_V1}/model/{{model_id}}/graph"): "MEMBER",
    ("POST", f"{_V1}/model/{{model_id}}/validate"): "VIEWER",
    ("GET", f"{_V1}/model/{{model_id}}/export"): "VIEWER",
    ("POST", f"{_V1}/model/{{model_id}}/export/synthetic-data"): "VIEWER",
    ("GET", f"{_V1}/model/{{model_id}}/export/contract"): "VIEWER",
    ("GET", f"{_V1}/model/{{model_id}}/export/semantic"): "VIEWER",
    ("GET", f"{_V1}/model/{{model_id}}/export/dictionary"): "VIEWER",
    ("GET", f"{_V1}/model/{{model_id}}/export/zip"): "VIEWER",
    ("POST", f"{_V1}/model/{{model_id}}/transform-paradigm"): "MEMBER",
    ("GET", f"{_V1}/model/{{model_id}}/attestations"): "VIEWER",
    ("POST", f"{_V1}/model/{{model_id}}/drift"): "VIEWER",
    ("POST", f"{_V1}/model/{{model_id}}/attestations/verify"): "APPROVER",
    # --- workspaces --------------------------------------------------------
    ("GET", f"{_V1}/workspaces"): AUTHENTICATED,
    # What the caller may start here, for the page: it reports, and writes nothing.
    ("GET", f"{_V1}/workspaces/{{workspace_id}}/actions"): "VIEWER",
    ("GET", f"{_V1}/workspaces/{{workspace_id}}/overview"): "VIEWER",
    # It calls a model provider, once.
    ("POST", f"{_V1}/workspaces/{{workspace_id}}/provider-test"): "MEMBER",
    ("GET", f"{_V1}/workspaces/{{workspace_id}}/classification"): "VIEWER",
    ("POST", f"{_V1}/workspaces/{{workspace_id}}/classification/levels"): "ADMIN",
    ("PATCH", f"{_V1}/workspaces/{{workspace_id}}/classification/levels/{{level_id}}"): "ADMIN",
    ("DELETE", f"{_V1}/workspaces/{{workspace_id}}/classification/levels/{{level_id}}"): "ADMIN",
    ("GET", f"{_V1}/workspaces/{{workspace_id}}/members"): "VIEWER",
    ("POST", f"{_V1}/workspaces/{{workspace_id}}/members"): "ADMIN",
    ("PATCH", f"{_V1}/workspaces/{{workspace_id}}/members/{{user_id}}"): "ADMIN",
    ("DELETE", f"{_V1}/workspaces/{{workspace_id}}/members/{{user_id}}"): "ADMIN",
    # --- trainer -----------------------------------------------------------
    ("POST", f"{_V1}/trainer/assignments"): "MEMBER",
    ("GET", f"{_V1}/trainer/assignments"): "VIEWER",
    ("GET", f"{_V1}/trainer/assignments/{{assignment_id}}"): "VIEWER",
    ("POST", f"{_V1}/trainer/socratic/step"): "MEMBER",
    ("POST", f"{_V1}/trainer/grade"): "MEMBER",
    # --- connectors --------------------------------------------------------
    ("POST", f"{_V1}/connectors"): "ADMIN",
    ("GET", f"{_V1}/connectors"): "VIEWER",
    ("DELETE", f"{_V1}/connectors/{{connection_id}}"): "ADMIN",
    ("POST", f"{_V1}/connectors/introspect"): "MEMBER",
    # --- audit and egress --------------------------------------------------
    ("GET", f"{_V1}/audit/events"): "ADMIN",
    ("GET", f"{_V1}/audit/export"): "ADMIN",
    ("GET", f"{_V1}/audit/appliance-events"): APPLIANCE_OWNER,
    ("GET", f"{_V1}/audit/appliance-export"): APPLIANCE_OWNER,
    ("GET", f"{_V1}/egress/events"): "VIEWER",
    # --- SCIM --------------------------------------------------------------
    ("GET", f"{_V1}/scim/v2/Users"): SCIM,
    ("GET", f"{_V1}/scim/v2/Users/{{user_id}}"): SCIM,
    ("POST", f"{_V1}/scim/v2/Users"): SCIM,
    ("PATCH", f"{_V1}/scim/v2/Users/{{user_id}}"): SCIM,
    ("DELETE", f"{_V1}/scim/v2/Users/{{user_id}}"): SCIM,
    # --- export status (a statement about the build; needs sign-in) --------
    ("GET", f"{_V1}/export/status"): AUTHENTICATED,
    # --- offline DDL import (Sprint 8) ---------------------------------------
    ("GET", f"{_V1}/import/dialects"): AUTHENTICATED,
    ("POST", f"{_V1}/import/ddl"): "MEMBER",
    ("GET", f"{_V1}/model/{{model_id}}/import-report"): "VIEWER",
    # --- source-to-target mapping (Sprint 9 Step 3). Deciding is MEMBER, and
    # the decision routes also refuse an API key: a decision needs a person.
    ("GET", f"{_V1}/workspaces/{{workspace_id}}/mappings"): "VIEWER",
    ("GET", f"{_V1}/model/{{model_id}}/mappings"): "VIEWER",
    ("POST", f"{_V1}/model/{{model_id}}/mappings"): "MEMBER",
    ("GET", f"{_V1}/mappings/{{document_id}}"): "VIEWER",
    ("DELETE", f"{_V1}/mappings/{{document_id}}"): "MEMBER",
    ("POST", f"{_V1}/mappings/{{document_id}}/proposals"): "MEMBER",
    ("POST", f"{_V1}/mappings/{{document_id}}/proposals/{{proposal_id}}/accept"): "MEMBER",
    ("POST", f"{_V1}/mappings/{{document_id}}/proposals/{{proposal_id}}/reject"): "MEMBER",
    ("POST", f"{_V1}/mappings/{{document_id}}/entries"): "MEMBER",
    ("PUT", f"{_V1}/mappings/{{document_id}}/entries/{{mapping_key}}"): "MEMBER",
    ("DELETE", f"{_V1}/mappings/{{document_id}}/entries/{{mapping_key}}"): "MEMBER",
    ("GET", f"{_V1}/mappings/{{document_id}}/export"): "VIEWER",
    ("GET", f"{_V1}/mappings/{{document_id}}/lineage"): "VIEWER",
    ("GET", f"{_V1}/mappings/{{document_id}}/actions"): "VIEWER",
    # Approving a document is APPROVER, and the store refuses anyone who shaped
    # it (separation of duties), which a role cannot express.
    ("POST", f"{_V1}/mappings/{{document_id}}/approve"): "APPROVER",
    # --- PII and aggregation-time suggestions (Sprint 9 Step 4). Deciding is
    # MEMBER and refuses an API key; verifying what was accepted stays APPROVER.
    ("GET", f"{_V1}/model/{{model_id}}/suggestions"): "VIEWER",
    ("POST", f"{_V1}/model/{{model_id}}/suggestions"): "MEMBER",
    ("POST", f"{_V1}/model/{{model_id}}/suggestions/{{suggestion_id}}/accept"): "MEMBER",
    ("POST", f"{_V1}/model/{{model_id}}/suggestions/{{suggestion_id}}/reject"): "MEMBER",
    # --- the decision ledger. Recording is MEMBER. Attesting and rejecting are
    # VIEWER: only the person recorded as deciding may do either, the store
    # refuses anyone else, and that person may hold no more than VIEWER. The
    # acts that settle a record also refuse an API key (a dependency, so
    # `test_decisions_api.py` can see which routes carry it).
    ("GET", f"{_V1}/workspaces/{{workspace_id}}/decisions"): "VIEWER",
    ("POST", f"{_V1}/workspaces/{{workspace_id}}/decisions"): "MEMBER",
    ("GET", f"{_V1}/workspaces/{{workspace_id}}/decisions/export"): "VIEWER",
    ("GET", f"{_V1}/decisions/{{decision_id}}"): "VIEWER",
    ("GET", f"{_V1}/decisions/{{decision_id}}/export"): "VIEWER",
    # What the caller may do now, for the page: it reports, and writes nothing.
    ("GET", f"{_V1}/decisions/{{decision_id}}/actions"): "VIEWER",
    ("POST", f"{_V1}/decisions/{{decision_id}}/proposals"): "MEMBER",
    ("POST", f"{_V1}/decisions/{{decision_id}}/comments"): "MEMBER",
    ("POST", f"{_V1}/decisions/{{decision_id}}/evidence"): "MEMBER",
    ("POST", f"{_V1}/decisions/{{decision_id}}/decide"): "MEMBER",
    ("POST", f"{_V1}/decisions/{{decision_id}}/attest"): "VIEWER",
    ("POST", f"{_V1}/decisions/{{decision_id}}/reject"): "VIEWER",
    ("POST", f"{_V1}/decisions/{{decision_id}}/supersede"): "MEMBER",
    ("POST", f"{_V1}/decisions/{{decision_id}}/evidence/{{evidence_id}}/withdraw"): "MEMBER",
    ("PUT", f"{_V1}/decisions/{{decision_id}}/assignee"): "MEMBER",
    ("PUT", f"{_V1}/decisions/{{decision_id}}/domain-owner"): "MEMBER",
    ("POST", f"{_V1}/decisions/{{decision_id}}/changes"): "MEMBER",
    # Settling a decision is APPROVER and refuses an API key. The role is the
    # floor only: the store refuses whoever shaped the decision, whatever
    # their role, because separation of duties is not the role ladder.
    ("POST", f"{_V1}/decisions/{{decision_id}}/sign-off"): "APPROVER",
    ("POST", f"{_V1}/decisions/{{decision_id}}/unblock"): "APPROVER",
    ("POST", f"{_V1}/decisions/{{decision_id}}/supersede-blocking"): "APPROVER",
    ("POST", f"{_V1}/decisions/{{decision_id}}/elements/remove"): "APPROVER",
}
