"""What the caller may do to a record now, for a page to show.

Reporting, not permission: each act's own route decides again when it is
called, from the same checks, so an answer that has gone stale is refused
there.
"""

from __future__ import annotations

from pydantic import BaseModel


class Offer(BaseModel):
    allowed: bool
    #: The act is refused, and the caller may ask for a single-operator
    #: exception: nobody else is eligible. It is recorded as an exception.
    exception_available: bool = False
    #: Why it is refused, in the words the act's own route would use.
    reason: str | None = None


class DecisionActions(BaseModel):
    propose: Offer
    cite_evidence: Offer
    name_domain_owner: Offer
    decide: Offer
    sign_off: Offer


class WorkspaceActions(BaseModel):
    """What the caller may start in a workspace."""

    open_decision: Offer
    import_schema: Offer
    synthesize: Offer
    compare_deployed: Offer
    test_provider: Offer


class MappingActions(BaseModel):
    approve: Offer
