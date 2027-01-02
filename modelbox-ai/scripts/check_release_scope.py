#!/usr/bin/env python3
"""Fail if this release changes a part of the product it says it leaves alone.

v1.15.2 is a delivery release: scripts, guides and their tests. It changes
nothing in how a model is drafted, checked or mapped, or in how a request to an
AI provider is routed. This check compares the product's own files with the
v1.15.1 tag and names every one that differs.

Every file under a protected part is protected, a new one included, unless it
is in ``ALLOWED`` with its reason. A change that needs a place there adds it in
the same pull request, where a reviewer sees it.

Usage::

    python modelbox-ai/scripts/check_release_scope.py    # exit 1 on any change

Commits are compared, not the working tree: the base tag with ``HEAD``. A base
that cannot be read is an error, never a pass. The next release that means to
change these parts removes this check, or moves ``BASE``, in its first change.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

BASE = "v1.15.1"

#: What is compared: the application, its schema, its page, the router file, and
#: what the images and the appliance are built and started from.
PROTECTED = (
    "modelbox-ai/backend/app/",
    "modelbox-ai/backend/alembic/",
    "modelbox-ai/backend/alembic.ini",
    "modelbox-ai/backend/requirements.txt",
    "modelbox-ai/backend/requirements.lock",
    "modelbox-ai/config/",
    "modelbox-ai/docker/",
    "modelbox-ai/frontend/",
)

#: (pattern for the whole path, why a change there is within the release).
ALLOWED: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"modelbox-ai/frontend/public/content/[A-Z_]+\.md"),
     "a document the app serves, a copy of the one in docs/"),
    (re.compile(r"modelbox-ai/backend/app/cli\.py"),
     "the operator's commands, run on the server: create-user, deactivate-user, reactivate-user and "
     "list-accounts-to-review"),
    (re.compile(r"modelbox-ai/backend/app/(api/v1/endpoints/(auth|scim)|core/security)\.py"),
     "a deactivated account does not sign in, and its sessions do not come back"),
    (re.compile(r"modelbox-ai/backend/app/api/v1/dependencies\.py"),
     "where sign-up is closed, a request makes nobody a workspace of their own"),
    (re.compile(r"modelbox-ai/backend/app/api/v1/endpoints/members\.py"),
     "the audit event of a member change names the API key that made it"),
    (re.compile(r"modelbox-ai/backend/alembic/versions/0038_user_created_action\.py"),
     "admits the audit action of create-user"),
    (re.compile(r"modelbox-ai/backend/alembic/versions/0039_user_deactivated_actions\.py"),
     "admits the audit actions of deactivate-user and reactivate-user"),
    (re.compile(r"modelbox-ai/frontend/src/components/nav/SideNavigation(\.test)?\.tsx"),
     "the Trainer is in the side navigation again, where it was until v1.15.0"),
)

#: A file in which only these lines may be added, and none removed.
ALLOWED_LINES = {
    "modelbox-ai/backend/app/models/metadata_store.py": [
        '    "USER_CREATED",  # An account made by `python -m app.cli create-user` (v1.15.2, migration 0038).',
        '    "USER_DEACTIVATED",  # Closed by `python -m app.cli deactivate-user` (v1.15.2, migration 0039).',
        '    "USER_REACTIVATED",  # Opened again by `reactivate-user` (v1.15.2, migration 0039).',
    ],
}


_VERSION = re.compile(r"(?<=[\"v])\d+\.\d+\.\d+(?=\"|$)")

#: Files in which only the version may change, line for line.
VERSION_ONLY = (
    "modelbox-ai/backend/app/__version__.py",
    "modelbox-ai/docker/docker-compose.appliance.yml",
    "modelbox-ai/frontend/package.json",
    "modelbox-ai/frontend/package-lock.json",
)


class CannotCompare(Exception):
    """The comparison could not be made, which is not the same as no change."""


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True, check=False)
    if done.returncode != 0:
        raise CannotCompare(f"git {args[0]}: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout.decode("utf-8")


def changed_paths(repo: Path, base: str) -> list[str]:
    """Every path that differs between ``base`` and HEAD; a rename is both paths."""
    _git(repo, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}")
    return [p for p in _git(repo, "diff", "--name-only", "--no-renames", "-z", base, "HEAD").split("\0") if p]


def missing_parts(repo: Path, base: str) -> list[str]:
    """Protected parts the base does not hold: a misspelt one would protect nothing."""
    return [part for part in PROTECTED if not _git(repo, "ls-tree", "--name-only", base, "--", part.rstrip("/"))]


def _only_allowed_lines(repo: Path, base: str, path: str) -> bool:
    """Whether the allowed lines, or the version in a line, are the whole difference."""
    if path not in ALLOWED_LINES and path not in VERSION_ONLY:
        return False
    diff = _git(repo, "diff", "--unified=0", "--no-color", "--no-ext-diff", base, "HEAD", "--", path).splitlines()
    # After the first hunk's header, every line but a header is an added or a removed one.
    first = next((i for i, line in enumerate(diff) if line.startswith("@@")), len(diff))
    changed = [line for line in diff[first:] if not line.startswith("@@")]
    if path in ALLOWED_LINES:
        return changed == [f"+{line}" for line in ALLOWED_LINES[path]]
    was, now = ([line[1:] for line in changed if line.startswith(sign)] for sign in "-+")
    return bool(was) and len(was) == len(now) and all(
        old != new and _VERSION.sub("", old) == _VERSION.sub("", new) for old, new in zip(was, now, strict=True))


def out_of_scope(repo: Path, base: str, paths: list[str]) -> list[str]:
    return [p for p in paths if p.startswith(PROTECTED) and not any(rule.fullmatch(p) for rule, _ in ALLOWED)
            and not _only_allowed_lines(repo, base, p)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--base", default=BASE)
    args = parser.parse_args()
    try:
        # From the top of the repository, so that paths are read from there.
        repo = Path(_git(args.repo, "rev-parse", "--show-toplevel").strip())
        missing = missing_parts(repo, args.base)
        paths = changed_paths(repo, args.base)
        found = [] if missing else out_of_scope(repo, args.base, paths)
    except CannotCompare as exc:
        print(f"RELEASE SCOPE: cannot compare with {args.base}: {exc}", file=sys.stderr)
        return 2
    if missing:
        print(f"RELEASE SCOPE: {args.base} has no {', '.join(missing)}", file=sys.stderr)
        return 2
    if found:
        print(f"RELEASE SCOPE: {len(found)} protected file(s) differ from {args.base}:", file=sys.stderr)
        for path in found:
            print(f"  {path}", file=sys.stderr)
        return 1
    inside = [p for p in paths if p.startswith(PROTECTED)]
    print(f"RELEASE SCOPE: {len(paths)} files differ from {args.base}; "
          f"{len(inside)} under a protected part, each allowed by name:")
    for path in inside:
        print(f"  {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
