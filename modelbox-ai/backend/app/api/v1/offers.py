"""Whether the caller could do an act now, answered by the checks that refuse it.

A page needs to know which buttons to offer, and must not work it out itself:
a second copy of a rule is a rule that will disagree with the first. So the
role comes from ``ROUTE_POLICY``, the authorization from
:func:`~app.api.v1.dependencies.refusal_of`, which runs the routes' own checks,
and the record's state from the store function the act itself calls. Nothing
here writes, and nothing relies on it: the act's route checks again.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Request

from app.api.v1.dependencies import CurrentUserDep, SessionDep, refusal_of
from app.api.v1.route_policy import ROUTE_POLICY
from app.schemas.offer import Offer
from app.services import decision_store, mapping_store, separation

#: Raises what the act would raise; its argument asks for a single-operator exception.
Check = Callable[[bool], Awaitable[object]]

_REFUSALS = (decision_store.Refused, mapping_store.Refused, separation.Conflict)


class Offers:
    """Answers for one request's caller."""

    def __init__(self, request: Request, session: SessionDep, user: CurrentUserDep) -> None:
        self._request, self._session, self._user = request, session, user

    async def of(self, method: str, path: str, workspace_id: uuid.UUID, check: Check, *,
                 person: bool = False) -> Offer:
        """``person``: the route also refuses an API key."""
        refusal = await refusal_of(self._request, self._session, self._user, workspace_id,
                                   ROUTE_POLICY[(method, f"/api/v1{path}")], person=person)
        if refusal is not None:
            return Offer(allowed=False, reason=refusal)
        try:
            await check(False)
        except _REFUSALS as exc:
            return Offer(allowed=False, reason=str(exc))
        except separation.Separated as exc:
            return await self._exception(check, str(exc))
        return Offer(allowed=True)

    @staticmethod
    async def _exception(check: Check, separated: str) -> Offer:
        try:
            await check(True)
        except separation.Conflict:  # someone else is eligible
            return Offer(allowed=False, reason=separated)
        except _REFUSALS as exc:
            return Offer(allowed=False, reason=str(exc))
        return Offer(allowed=False, exception_available=True, reason=separated)


OffersDep = Annotated[Offers, Depends()]
