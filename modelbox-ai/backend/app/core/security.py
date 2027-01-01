"""Authentication primitives: JWT verification and password hashing.

Supports HS256 for local/test tokens and RS256 for enterprise OIDC identity
providers (verified against a configured public key). Password hashing uses
bcrypt via passlib.
"""

from __future__ import annotations

import datetime
import hashlib
import secrets
from typing import TYPE_CHECKING, Any

import bcrypt
from jose import JWTError, jwt

from app.core.config import get_settings
from app.schemas.data_model import PASSWORD_MAX_BYTES

if TYPE_CHECKING:
    from app.models.metadata_store import User

# The account that a development seed creates (app.main), published here.
DEV_ACCOUNT = ("dev@modelbox.ai", "password123")

# Programmatic API-key prefix (mb_live_<random>).
_API_KEY_PREFIX = "mb_live_"


def generate_api_key() -> tuple[str, str, str]:
    """Mint a new API key. Returns ``(plaintext, key_prefix, key_hash)``.

    Only the prefix (for display) and the SHA-256 hash (for lookup) are stored;
    the plaintext is returned to the caller once and never persisted.
    """
    key = f"{_API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    return key, key[:12], hash_api_key(key)


def hash_api_key(key: str) -> str:
    """Return the SHA-256 hex digest used to look up a stored API key."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


class TokenError(Exception):
    """Raised when a token cannot be decoded or verified."""


def _encode(password: str) -> bytes:
    # bcrypt operates on the first 72 bytes. A new password that takes more is
    # refused (`new_password_problem`); one set earlier is compared on these.
    return password.encode("utf-8")[:PASSWORD_MAX_BYTES]


def hash_password(password: str) -> str:
    """Return a bcrypt hash for ``password``."""
    return bcrypt.hashpw(_encode(password), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, hashed: str) -> bool:
    """Verify ``password`` against a stored bcrypt ``hashed`` value."""
    try:
        return bcrypt.checkpw(_encode(password), hashed.encode("utf-8"))
    except ValueError:
        return False


#: The claim that holds ``users.session_version`` as it was at sign-in.
_SESSION_CLAIM = "session_version"


def end_password_sessions(user: User) -> None:
    """End every session this appliance opened for the account, for good.

    An account with no password has only its identity provider's tokens. They
    carry no version, so adding one would refuse every later one as well.
    """
    if user.hashed_password is not None:
        user.session_version += 1


def session_is_current(claims: dict[str, Any], current: int) -> bool:
    """Whether the session behind a verified token's ``claims`` is still open.

    A password reset adds one to the account's ``session_version``, which ends
    every session that carries an earlier one. A token without the claim, from
    an identity provider or from before v1.15.1, counts as 0, where every
    account starts.
    """
    return bool(claims.get(_SESSION_CLAIM, 0) == current)


def create_access_token(
    subject: str, expires_minutes: int | None = None, *, session_version: int = 0
) -> str:
    """Mint an HS256 access token for ``subject`` (typically a user id).

    ``session_version`` is the account's own, now: see :func:`session_is_current`.

    Used for local development and tests; enterprise deployments receive tokens
    from their OIDC provider and only the verification path is exercised.
    """
    settings = get_settings()
    expire_minutes = expires_minutes or settings.access_token_expire_minutes
    expire = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(
        minutes=expire_minutes
    )
    payload: dict[str, Any] = {"sub": subject, "exp": expire, _SESSION_CLAIM: session_version}
    if settings.jwt_audience:
        payload["aud"] = settings.jwt_audience
    if settings.jwt_issuer:
        payload["iss"] = settings.jwt_issuer
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def _verification_key(token: str, algorithm: str, settings: Any) -> Any:
    """Choose the key this token must verify against.

    JWKS wins over the static PEM when configured, because a pinned key turns a
    routine IdP rotation into a total outage. **A configured-but-unresolvable
    JWKS raises rather than falling back**: silently reverting to the PEM would
    mean a rotation appeared to work while the appliance verified against a key
    the provider had retired, and the failure would surface later as tokens
    that "randomly" stop working.
    """
    if algorithm.startswith("RS") and getattr(settings, "jwt_jwks_url", None):
        from app.core import jwks

        try:
            kid = jwt.get_unverified_header(token).get("kid")
        except JWTError as exc:
            raise TokenError(f"unreadable token header: {exc}") from exc
        key = jwks.key_for(kid)
        if key is None:
            raise TokenError(
                f"no verification key for kid {kid!r}. The JWKS endpoint is "
                f"configured, so this is refused rather than verified against "
                f"a fallback key."
            )
        return key
    if algorithm.startswith("RS") and settings.jwt_public_key:
        return settings.jwt_public_key
    return settings.jwt_secret


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and verify a JWT, returning its claims.

    HS256 tokens verify against ``jwt_secret``; RS256 tokens verify against the
    configured ``jwt_public_key``. Raises :class:`TokenError` on any failure.

    **Audience and issuer are verified, and under RS256 they are mandatory
    (D9).** A valid signature proves the token came from a key holder. It does
    not prove the token was minted for *this* service. An identity provider
    signing for a dozen applications signs them all with one key, so a token
    issued to any other tenant of that IdP verifies here perfectly — the
    signature check is doing exactly its job and answering a different
    question.

    RS256 means the tokens come from an external provider, which is precisely
    the case where the gap is exploitable, so an RS256 deployment that has not
    pinned both claims is refused rather than served. That is the same posture
    as ``MODELBOX_FIDELITY_STRICT`` and as governance flag D2: a check that
    cannot be performed must be loud, never silently skipped. Under HS256 —
    local and test tokens, minted by this service against its own secret — the
    claims are verified when configured and absent when not.
    """
    settings = get_settings()
    algorithm = settings.jwt_algorithm
    key = _verification_key(token, algorithm, settings)
    if algorithm.startswith("RS") and not (
        settings.jwt_audience and settings.jwt_issuer
    ):
        missing = [
            name
            for name, value in (
                ("jwt_audience", settings.jwt_audience),
                ("jwt_issuer", settings.jwt_issuer),
            )
            if not value
        ]
        raise TokenError(
            f"{algorithm} verification requires {' and '.join(missing)}. "
            f"Without them any token this provider signed for any other "
            f"application is accepted here."
        )

    options = {
        "verify_aud": settings.jwt_audience is not None,
        # python-jose does not gate issuer behind an option; passing None
        # skips the check, so the flag lives in the argument itself.
    }
    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=[algorithm],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            options=options,
        )
    except JWTError as exc:
        raise TokenError(str(exc)) from exc

    # Presence is checked separately because the library treats a MISSING
    # claim as nothing to compare rather than as a failure. A token carrying no
    # `aud` at all therefore passes the audience check outright — absence
    # reading as satisfaction, which is the failure mode the check exists to
    # prevent. Caught by a test, not by reading the docs.
    for claim, expected in (
        ("aud", settings.jwt_audience),
        ("iss", settings.jwt_issuer),
    ):
        if expected and claim not in claims:
            raise TokenError(
                f"token carries no {claim!r} claim, but this deployment pins "
                f"{claim} to {expected!r}"
            )
    return claims
