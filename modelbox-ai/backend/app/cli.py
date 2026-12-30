"""Operator commands for the appliance.

    docker compose --env-file .env -f docker/docker-compose.appliance.yml \\
        exec modelbox-backend python -m app.cli create-owner --email you@example.com

**create-owner** is how a production appliance gets its first account. There is
no seeded account, self-registration is off in production, and just-in-time
OIDC provisioning is off until an issuer is allowed, so without it nobody
could ever sign in (owner decision H3, Sprint 7).

* The password is **prompted for**, twice, and never taken as an argument: an
  argument is visible in the process table and kept in shell history.
  `--password-stdin` reads it from standard input instead, for automation,
  in the same way as `docker login --password-stdin`.
* It **refuses if any owner already exists** on the appliance. It bootstraps;
  it is not a way to mint a second owner around the product's own controls.
* The user it creates is the **appliance owner** (`is_appliance_owner`), the
  one account that reads appliance-scope audit events such as logins.

**designate-appliance-owner** is the same step for an appliance upgraded from
before v1.11.0, which has workspace owners but no appliance owner, so
`create-owner` refuses. It sets the flag on an existing account that is OWNER of
some workspace, refuses if an appliance owner already exists, and records
`APPLIANCE_OWNER_DESIGNATED`, because designating grants the right to read
appliance-scope audit events, and a grant of that right must itself be in the
audit log.

**reset-password** replaces the forgotten password of an account that exists.
No API route and no page does this: whoever controls the host does, here
(`docs/AVAILABILITY.md`, "Recover an account").

* The password is read from standard input, or asked for twice at a terminal,
  and must meet sign-up's rules.
* It ends every session open for the account. The account's API keys are
  credentials of their own and keep working; the command says how many there are.
  `--revoke-api-keys` revokes every one of them, for an account that may be compromised.
* `PASSWORD_RESET` is committed with the change, or neither is. It names the
  account and no actor, because the appliance cannot know who is at the host.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys
from collections.abc import Callable, Sequence

from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models.metadata_store import (
    ApiKey,
    AuditEvent,
    User,
    Workspace,
    WorkspaceMember,
)
from app.schemas.data_model import new_password_problem
from app.services import audit_log


class CreateOwnerRefused(Exception):
    """The command declined; the message says why and names no secret."""


def check_new_password(password: str) -> None:
    """Refuse a password that sign-up would refuse."""
    problem = new_password_problem(password)
    if problem is not None:
        raise CreateOwnerRefused(f"{problem} Nothing was changed.")


async def owner_exists(session: AsyncSession) -> bool:
    """True if any workspace on the appliance has an OWNER."""
    row = (
        await session.execute(select(WorkspaceMember).where(WorkspaceMember.role == "OWNER").limit(1))
    ).scalar_one_or_none()
    return row is not None


async def create_owner(
    session: AsyncSession, email: str, password: str, workspace_name: str
) -> User:
    """Create the first user as OWNER of a new workspace, or refuse."""
    if await owner_exists(session):
        raise CreateOwnerRefused(
            "An owner already exists on this appliance. Ask an owner to add you."
        )
    check_new_password(password)
    existing = (
        await session.execute(select(User).where(User.email == email))
    ).scalar_one_or_none()
    if existing is not None:
        raise CreateOwnerRefused(f"{email} already has an account.")

    user = User(email=email, hashed_password=hash_password(password), is_appliance_owner=True)
    session.add(user)
    await session.flush()
    workspace = Workspace(name=workspace_name)
    session.add(workspace)
    await session.flush()
    session.add(
        WorkspaceMember(workspace_id=workspace.workspace_id, user_id=user.user_id, role="OWNER")
    )
    await session.commit()
    await audit_log.record(
        action="MEMBER_ADDED",
        actor_user_id=user.user_id,
        actor_email=user.email,
        workspace_id=workspace.workspace_id,
        resource_type="user",
        resource_id=str(user.user_id),
        detail={"role": "OWNER", "via": "create-owner", "appliance_owner": True},
    )
    return user


async def appliance_owner_exists(session: AsyncSession) -> bool:
    """True if any account already holds the appliance-owner flag."""
    row = (
        await session.execute(select(User).where(User.is_appliance_owner.is_(True)).limit(1))
    ).scalar_one_or_none()
    return row is not None


async def designate_appliance_owner(session: AsyncSession, email: str) -> User:
    """Give an existing workspace OWNER the appliance-owner flag, or refuse."""
    if await appliance_owner_exists(session):
        raise CreateOwnerRefused("This appliance already has an appliance owner.")
    user = (
        await session.execute(select(User).where(User.email == email))
    ).scalar_one_or_none()
    if user is None:
        raise CreateOwnerRefused(f"No account for {email}.")
    owns = (
        await session.execute(
            select(WorkspaceMember).where(
                WorkspaceMember.user_id == user.user_id, WorkspaceMember.role == "OWNER"
            ).limit(1)
        )
    ).scalar_one_or_none()
    if owns is None:
        raise CreateOwnerRefused(f"{email} is not the OWNER of any workspace.")
    user.is_appliance_owner = True
    await session.commit()
    await audit_log.record(
        action="APPLIANCE_OWNER_DESIGNATED",
        actor_user_id=user.user_id,
        actor_email=user.email,
        resource_type="user",
        resource_id=str(user.user_id),
        detail={"via": "designate-appliance-owner"},
    )
    return user


async def resettable_account(session: AsyncSession, email: str) -> User:
    """The account a new password would open, locked until the transaction ends, or refuse."""
    user = (
        await session.execute(select(User).where(User.email == email).with_for_update())
    ).scalar_one_or_none()
    if user is None:
        raise CreateOwnerRefused(f"No account for {email}. Nothing was changed.")
    if user.hashed_password is None:
        raise CreateOwnerRefused(
            f"{email} signs in through an identity provider and has no password here. Nothing was changed."
        )
    if not user.is_active:
        raise CreateOwnerRefused(f"{email} is deactivated. Nothing was changed.")
    return user


async def reset_password(
    session: AsyncSession, email: str, password: str, *, revoke_api_keys: bool = False
) -> tuple[int, int]:
    """Replace the account's password and end its sessions, or refuse.

    Returns how many of its API keys were revoked, which is every one if asked
    and otherwise none, and how many still work. The audit event is added here
    and not through `audit_log.record`, which commits on its own and never
    fails the action: a reset that cannot be recorded must not happen.
    """
    check_new_password(password)
    user = await resettable_account(session, email)
    user.hashed_password = hash_password(password)
    user.session_version += 1
    revoked = 0
    if revoke_api_keys:
        gone = delete(ApiKey).where(ApiKey.user_id == user.user_id).returning(ApiKey.api_key_id)
        revoked = len((await session.execute(gone)).all())
    keys = (
        await session.execute(
            select(func.count()).select_from(ApiKey).where(
                ApiKey.user_id == user.user_id,
                or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > func.current_timestamp()),
            )
        )
    ).scalar_one()
    session.add(
        AuditEvent(
            action="PASSWORD_RESET",
            outcome="SUCCESS",
            scope="appliance",
            resource_type="user",
            resource_id=str(user.user_id),
            detail={"account": user.email, "via": "reset-password",
                    "api_keys_revoked": revoked, "api_keys_still_valid": keys},
        )
    )
    await session.commit()
    return revoked, keys


async def _run_reset(email: str, revoke_api_keys: bool, session_factory: Callable[[], AsyncSession]) -> int:
    """`reset-password`. The account is checked before anyone types a password,
    in a session of its own, so that no lock is held while they do."""
    async with session_factory() as session:
        await resettable_account(session, email)
    try:
        password = read_password(
            not sys.stdin.isatty(), getpass.getpass, f"New password for {email}: "
        )
        password.encode("utf-8")
    except UnicodeError:
        # `from None`: the error quotes what it could not read.
        raise CreateOwnerRefused("The password is not UTF-8 text. Nothing was changed.") from None
    try:
        async with session_factory() as session:
            revoked, keys = await reset_password(session, email, password, revoke_api_keys=revoke_api_keys)
    except SQLAlchemyError as exc:
        # Its message can quote the statement's values, so only its type is shown.
        print(f"reset-password failed: the database did not accept the change ({type(exc).__name__}).",
              file=sys.stderr)
        return 1
    print(f"Password reset for {email}. Every open session of this account has ended.")
    if revoke_api_keys:
        print(f"API keys of this account revoked: {revoked}.")
    print(f"API keys of this account that still work: {keys}.")
    return 0


def _without_bom(text: str) -> str:
    """``text`` without a leading byte-order mark, which some shells
    (PowerShell among them) can put in front of piped input."""
    return text.removeprefix("\ufeff")


def read_password(
    from_stdin: bool,
    prompt: Callable[[str], str] = getpass.getpass,
    ask: str = "Password for the new owner: ",
) -> str:
    """The password from a prompt (entered twice) or from standard input."""
    if from_stdin:
        return _without_bom(sys.stdin.readline()).rstrip("\r\n")
    first = prompt(ask)
    second = prompt("Repeat the password: ")
    if first != second:
        raise CreateOwnerRefused("The passwords did not match.")
    return first


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    owner = commands.add_parser("create-owner", help="Create the appliance's first owner.")
    owner.add_argument("--email", required=True)
    owner.add_argument("--workspace-name", default="Default Workspace")
    owner.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read the password from standard input instead of prompting.",
    )
    designate = commands.add_parser(
        "designate-appliance-owner",
        help="Upgraded installs: make an existing workspace OWNER the appliance owner.",
    )
    designate.add_argument("--email", required=True)
    reset = commands.add_parser(
        "reset-password",
        help="Replace an account's password, read from standard input or asked for twice, "
             "and end its open sessions.",
    )
    reset.add_argument("--email", required=True)
    reset.add_argument(
        "--revoke-api-keys",
        action="store_true",
        help="Also revoke every API key of the account. Use it if the account may be compromised.",
    )
    return parser


async def run(argv: Sequence[str] | None, session_factory: Callable[[], AsyncSession]) -> int:
    """The command: parse, dispatch, report. Returns the exit code.

    Separate from :func:`main` only so a test can drive the real command
    against its own database; ``main`` passes the appliance's session factory.
    """
    args = _parser().parse_args(argv)
    try:
        if args.command == "reset-password":
            return await _run_reset(args.email, args.revoke_api_keys, session_factory)
        async with session_factory() as session:
            if args.command == "designate-appliance-owner":
                user = await designate_appliance_owner(session, args.email)
                print(f"{user.email} is now the appliance owner.")
                return 0
            password = read_password(args.password_stdin)
            user = await create_owner(session, args.email, password, args.workspace_name)
    except CreateOwnerRefused as exc:
        print(f"{args.command} refused: {exc}", file=sys.stderr)
        return 1
    print(f"Created owner {user.email} in workspace {args.workspace_name!r}.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    from app.core.database import get_sessionmaker

    return asyncio.run(run(argv, get_sessionmaker()))


if __name__ == "__main__":
    raise SystemExit(main())
