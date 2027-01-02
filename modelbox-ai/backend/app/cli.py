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

**create-user** makes an account that signs in with a password, in one workspace,
with the role it is given. It is how a second person gets in where there is no
identity provider (`docs/OPERATOR_GUIDE.md`, "Add an account").

* The role is VIEWER, MEMBER, APPROVER or ADMIN. An OWNER is made by another owner,
  on the Members page.
* The password is read as for a reset, and the same rule applies to it.
* `USER_CREATED` is committed with the account, or neither is. `--created-by` is
  recorded as stated and not checked: the appliance cannot know who is at the host.
  No API key can run this, and the event says that it was run on the server.

**deactivate-user** closes an account when someone leaves, and **reactivate-user**
opens it again (`docs/OPERATOR_GUIDE.md`, "When someone leaves").

* Deactivating blocks sign-in, ends every open session and revokes every API key.
  The account, its memberships and what it made stay.
* Reactivating brings back neither a session nor a key. A password works as before.
* `USER_DEACTIVATED` and `USER_REACTIVATED` are committed with the change, or neither
  is. Who ran it is recorded as stated and not checked, as for `create-user`.
* An account that signs in through an identity provider is closed in the same way.

**list-accounts-to-review** prints each active account that is in no workspace it
shares with another active account, and changes nothing (`docs/OPERATOR_GUIDE.md`,
"Look for accounts to close"). Up to v1.15.1, removing someone from their last
workspace left such an account.

* A workspace made for one account by sign-up, or by its first request, counts as
  that account's own, also once someone else is in it.
* It says when the person last signed in, and how many of their API keys still work.
  A sign-in through an identity provider is not recorded after the first.
* `--deactivated` lists the accounts that are closed instead.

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
import datetime
import getpass
import sys
import uuid
from collections.abc import Callable, Sequence

from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import end_password_sessions, hash_password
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


#: What `create-user` may give. An OWNER is made by another owner, in the product.
CREATABLE_ROLES = ("VIEWER", "MEMBER", "APPROVER", "ADMIN")
_EMAIL_MAX, _STATED_NAME_MAX = 255, 120


def _stated_name(given: str, option: str = "--created-by", doing: str = "creating") -> str:
    name = given.strip()
    if not name or len(name) > _STATED_NAME_MAX or not name.isprintable():
        raise CreateOwnerRefused(
            f"{option} must name who is {doing} the account, in 1 to {_STATED_NAME_MAX} characters. "
            "Nothing was changed.")
    return name


async def _workspace_for(session: AsyncSession, wanted: str | None) -> Workspace:
    """The workspace named by its name or id, or the only one there is, or refuse."""
    every = list((await session.execute(select(Workspace).order_by(Workspace.name, Workspace.workspace_id))).scalars())
    found = every if wanted is None else [w for w in every if wanted in (w.name, str(w.workspace_id))]
    if len(found) == 1:
        return found[0]
    why = (f"No workspace is called {wanted!r}." if not found
           else "Name one workspace with --workspace, by its name or its id."
           if wanted is None else f"More than one workspace is called {wanted!r}: use its id.")
    choices = "".join(f"\n  {w.name}  ({w.workspace_id})" for w in every)
    raise CreateOwnerRefused(f"{why} Nothing was changed. The workspaces are:{choices}")


async def check_new_user(
    session: AsyncSession, email: str, role: str, created_by: str, workspace: str | None
) -> tuple[str, str, Workspace]:
    """The email, the stated name and the workspace of an account that can be made, or refuse."""
    if not await owner_exists(session):
        raise CreateOwnerRefused("This appliance has no owner yet. Run create-owner first. Nothing was changed.")
    if role == "OWNER":
        raise CreateOwnerRefused(
            "This does not make an OWNER. Create the account with another role; an owner can then change it "
            "on the Members page. Nothing was changed.")
    if role not in CREATABLE_ROLES:
        raise CreateOwnerRefused(f"{role!r} is not a role. Use {', '.join(CREATABLE_ROLES)}. Nothing was changed.")
    name = _stated_name(created_by)
    address = email.strip()
    local, _, domain = address.rpartition("@")
    if not (local and domain) or len(address) > _EMAIL_MAX or not address.isprintable() or " " in address:
        raise CreateOwnerRefused(f"{email!r} is not an email address. Nothing was changed.")
    taken = (
        await session.execute(select(User.email).where(func.lower(User.email) == address.lower()).limit(1))
    ).scalar_one_or_none()
    if taken is not None:
        raise CreateOwnerRefused(
            f"{taken} already has an account. An owner or admin adds it to a workspace on the Members page. "
            "Nothing was changed.")
    return address, name, await _workspace_for(session, workspace)


async def create_user(
    session: AsyncSession, email: str, password: str, *, role: str, created_by: str, workspace: str | None = None
) -> tuple[User, Workspace]:
    """Create an account with a password in one workspace, or refuse.

    The audit event is added here and not through `audit_log.record`, which never
    fails the action: an account that cannot be recorded must not be made.
    """
    check_new_password(password)
    address, name, home = await check_new_user(session, email, role, created_by, workspace)
    user = User(email=address, hashed_password=hash_password(password))
    session.add(user)
    await session.flush()
    session.add(WorkspaceMember(workspace_id=home.workspace_id, user_id=user.user_id, role=role))
    session.add(
        AuditEvent(
            action="USER_CREATED",
            outcome="SUCCESS",
            scope="workspace",
            workspace_id=home.workspace_id,
            resource_type="user",
            resource_id=str(user.user_id),
            detail={"account": user.email, "role": role, "workspace": home.name, "via": "create-user",
                    "credential": "server_command", "created_by": name, "created_by_checked": False},
        )
    )
    await session.commit()
    return user, home


async def appliance_owner_exists(session: AsyncSession) -> bool:
    """True if an active account holds the appliance-owner flag."""
    row = (
        await session.execute(
            select(User).where(User.is_appliance_owner.is_(True), User.is_active.is_(True)).limit(1))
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


async def _account_of(session: AsyncSession, email: str) -> User:
    """The account, locked until the transaction ends, or refuse."""
    user = (
        await session.execute(select(User).where(User.email == email).with_for_update())
    ).scalar_one_or_none()
    if user is None:
        raise CreateOwnerRefused(f"No account for {email}. Nothing was changed.")
    return user


async def _left_without_an_owner(session: AsyncSession, user: User) -> list[str]:
    """The workspaces this account owns in which no other owner is active."""
    rows = (await session.execute(
        select(Workspace.workspace_id, Workspace.name, WorkspaceMember.user_id)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.workspace_id)
        .join(User, User.user_id == WorkspaceMember.user_id)
        .where(WorkspaceMember.role == "OWNER", or_(User.is_active.is_(True), User.user_id == user.user_id))
        .order_by(Workspace.name)
    )).all()
    owners: dict[tuple[str, str], set[str]] = {}
    for workspace_id, name, user_id in rows:
        owners.setdefault((str(workspace_id), name), set()).add(str(user_id))
    return [name for (_, name), who in owners.items() if who == {str(user.user_id)}]


def _account_event(action: str, user: User, command: str, by: str, said: str, **more: object) -> AuditEvent:
    """Appliance scope, as SCIM's is: an account may be in several workspaces, or in none."""
    return AuditEvent(
        action=action, outcome="SUCCESS", scope="appliance", resource_type="user", resource_id=str(user.user_id),
        detail={"account": user.email, "via": command, "credential": "server_command",
                by: said, f"{by}_checked": False, **more})


async def deactivate_user(session: AsyncSession, email: str, deactivated_by: str) -> tuple[User, int, list[str]]:
    """Close an account, or refuse. Returns it, how many API keys were revoked,
    and the workspaces left with no active owner.

    The event is committed with the change, or neither is, as for `create_user`.
    """
    said = _stated_name(deactivated_by, "--deactivated-by", "deactivating")
    user = await _account_of(session, email)
    if not user.is_active:
        raise CreateOwnerRefused(f"{email} is already deactivated. Nothing was changed.")
    alone = await _left_without_an_owner(session, user)
    user.is_active = False
    end_password_sessions(user)
    gone = delete(ApiKey).where(ApiKey.user_id == user.user_id).returning(ApiKey.api_key_id)
    revoked = len((await session.execute(gone)).all())
    session.add(_account_event("USER_DEACTIVATED", user, "deactivate-user", "deactivated_by", said,
                               api_keys_revoked=revoked))
    await session.commit()
    return user, revoked, alone


async def reactivate_user(session: AsyncSession, email: str, reactivated_by: str) -> User:
    """Open a deactivated account again, or refuse. No session or API key comes back."""
    said = _stated_name(reactivated_by, "--reactivated-by", "reactivating")
    user = await _account_of(session, email)
    if user.is_active:
        raise CreateOwnerRefused(f"{email} is not deactivated. Nothing was changed.")
    user.is_active = True
    session.add(_account_event("USER_REACTIVATED", user, "reactivate-user", "reactivated_by", said))
    await session.commit()
    return user


async def _run_activation(args: argparse.Namespace, session_factory: Callable[[], AsyncSession]) -> int:
    """`deactivate-user` and `reactivate-user`."""
    try:
        async with session_factory() as session:
            if args.command == "reactivate-user":
                user = await reactivate_user(session, args.email, args.reactivated_by)
                print(f"Reactivated {user.email}. Its workspaces and roles are as they were. Its API keys stay revoked.")
                return 0
            user, revoked, alone = await deactivate_user(session, args.email, args.deactivated_by)
    except SQLAlchemyError as exc:
        # Its message can quote the statement's values, so only its type is shown.
        print(f"{args.command} failed: the database did not accept the change ({type(exc).__name__}).",
              file=sys.stderr)
        return 1
    print(f"Deactivated {user.email}. It cannot sign in, and every open session has ended.")
    print(f"API keys of this account revoked: {revoked}.")
    if alone:
        print(f"Workspaces left with no active owner: {', '.join(alone)}.")
    if user.is_appliance_owner:
        print("This was the appliance owner. Name another with designate-appliance-owner.")
    return 0


def _shown(text: str) -> str:
    """Text that someone else chose, without what a terminal would act on."""
    return "".join(c if c.isprintable() else "?" for c in text)


def _utc(when: datetime.datetime) -> str:
    if when.tzinfo is not None:  # SQLite returns naive datetimes, in UTC
        when = when.astimezone(datetime.timezone.utc)
    return f"{when:%Y-%m-%d %H:%M} UTC"


def _made_for_one(workspace: str) -> bool:
    """Whether sign-up, or an account's first request, made the workspace: both name it
    after the account's email, and nothing renames a workspace."""
    return "@" in workspace and workspace.endswith("'s Workspace")


async def accounts_to_review(session: AsyncSession) -> list[list[str]]:
    """Each active account in no workspace that it shares, as the lines to print."""
    members: dict[uuid.UUID, tuple[str, dict[uuid.UUID, str]]] = {}
    for workspace_id, name, user_id, role in (await session.execute(
        select(Workspace.workspace_id, Workspace.name, WorkspaceMember.user_id, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.workspace_id)
        .join(User, User.user_id == WorkspaceMember.user_id)
        .where(User.is_active.is_(True))
        .order_by(Workspace.name, Workspace.workspace_id)
    )).all():
        members.setdefault(workspace_id, (name, {}))[1][user_id] = role
    signed_in = {user_id: when for user_id, when in (await session.execute(
        select(AuditEvent.actor_user_id, func.max(AuditEvent.occurred_at))
        .where(AuditEvent.action == "AUTH_LOGIN").group_by(AuditEvent.actor_user_id)
    )).all()}
    keys = {user_id: (count, used) for user_id, count, used in (await session.execute(
        select(ApiKey.user_id, func.count(), func.max(ApiKey.last_used_at))
        .where(or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > func.current_timestamp()))
        .group_by(ApiKey.user_id)
    )).all()}

    found = []
    for user in (await session.execute(
            select(User).where(User.is_active.is_(True)).order_by(User.email))).scalars():
        theirs = [(name, who) for name, who in members.values() if user.user_id in who]
        if any(len(who) > 1 and not _made_for_one(name) for name, who in theirs):
            continue
        places = "; ".join(f"{_shown(name)} ({who[user.user_id]}, other members: {len(who) - 1})"
                           for name, who in theirs)
        when = signed_in.get(user.user_id)
        last = _utc(when) if when else "none recorded"
        if user.hashed_password is None:
            last = "not recorded here: they sign in through an identity provider"
        count, used = keys.get(user.user_id, (0, None))
        found.append([
            _shown(user.email) + (" (the appliance's owner)" if user.is_appliance_owner else ""),
            f"  Workspaces: {places or 'none'}",
            f"  Account made: {_utc(user.created_at)}",
            f"  Last sign-in: {last}",
            f"  API keys that still work: {count}" + (f", last used {_utc(used)}" if used else ""),
        ])
    return found


async def _run_review(deactivated: bool, session_factory: Callable[[], AsyncSession]) -> int:
    """`list-accounts-to-review`."""
    if deactivated:
        async with session_factory() as session:
            closed = (await session.execute(
                select(User).where(User.is_active.is_(False)).order_by(User.email))).scalars().all()
        print(f"Deactivated accounts: {len(closed)}.")
        for user in closed:
            how = "through an identity provider" if user.hashed_password is None else "with a password"
            print(f"{_shown(user.email)}: signs in {how}")
        return 0
    async with session_factory() as session:
        found = await accounts_to_review(session)
    print(f"Active accounts in no shared workspace: {len(found)}.")
    for account in found:
        print("\n" + "\n".join(account))
    return 0


async def resettable_account(session: AsyncSession, email: str) -> User:
    """The account a new password would open, locked until the transaction ends, or refuse."""
    user = await _account_of(session, email)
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


def _password_for(ask: str) -> str:
    """The password, asked for twice at a terminal, or read once from standard input."""
    try:
        password = read_password(not sys.stdin.isatty(), getpass.getpass, ask)
        password.encode("utf-8")
    except UnicodeError:
        # `from None`: the error quotes what it could not read.
        raise CreateOwnerRefused("The password is not UTF-8 text. Nothing was changed.") from None
    return password


async def _run_create_user(args: argparse.Namespace, session_factory: Callable[[], AsyncSession]) -> int:
    """`create-user`. Everything but the password is checked before anyone types one."""
    async with session_factory() as session:
        email, _, _ = await check_new_user(session, args.email, args.role, args.created_by, args.workspace)
    password = _password_for(f"Password for {email}: ")
    try:
        async with session_factory() as session:
            user, home = await create_user(session, email, password, role=args.role,
                                           created_by=args.created_by, workspace=args.workspace)
    except SQLAlchemyError as exc:
        # Its message can quote the statement's values, so only its type is shown.
        print(f"create-user failed: the database did not accept the change ({type(exc).__name__}).",
              file=sys.stderr)
        return 1
    print(f"Created {user.email} as {args.role} in workspace {home.name!r}.")
    return 0


async def _run_reset(email: str, revoke_api_keys: bool, session_factory: Callable[[], AsyncSession]) -> int:
    """`reset-password`. The account is checked before anyone types a password,
    in a session of its own, so that no lock is held while they do."""
    async with session_factory() as session:
        await resettable_account(session, email)
    password = _password_for(f"New password for {email}: ")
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
    create = commands.add_parser(
        "create-user",
        help="Create an account with a password, read from standard input or asked for twice, "
             "in one workspace.",
    )
    create.add_argument("--email", required=True)
    create.add_argument("--role", required=True, help=", ".join(CREATABLE_ROLES))
    create.add_argument(
        "--created-by", required=True,
        help="Who is creating the account. Recorded in the audit trail as stated, and not checked.",
    )
    create.add_argument(
        "--workspace", help="The workspace's name or id. Needed only if there is more than one.")
    for name, done, what in (
        ("deactivate-user", "deactivated", "Close an account: no sign-in, no open session, no API key."),
        ("reactivate-user", "reactivated", "Open a deactivated account again, without its old sessions and keys."),
    ):
        change = commands.add_parser(name, help=what)
        change.add_argument("--email", required=True)
        change.add_argument(
            f"--{done}-by", required=True,
            help="Who is doing it. Recorded in the audit trail as stated, and not checked.")
    review = commands.add_parser(
        "list-accounts-to-review",
        help="Print each active account that shares no workspace with another. Changes nothing.",
    )
    review.add_argument("--deactivated", action="store_true", help="List the deactivated accounts instead.")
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
        if args.command == "create-user":
            return await _run_create_user(args, session_factory)
        if args.command in ("deactivate-user", "reactivate-user"):
            return await _run_activation(args, session_factory)
        if args.command == "list-accounts-to-review":
            return await _run_review(args.deactivated, session_factory)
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
