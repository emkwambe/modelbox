"""Take secrets out of the appliance's logs, for scripts/diagnostics.sh.

Reads `.env`, then a line that is MARK, then the logs, all from standard input,
so that no secret is an argument. Prints the logs. It runs in the backend's
container, which has Python, and uses nothing else.

Removed: every value in `.env` but those of PUBLIC, if it has four characters or
more, and every piece of one of eight or more; email addresses; the account part of an address such
as `postgresql://user:password@host`; API keys and session tokens; what follows
a word such as `password=`; the query of a web address; and any other long run
of letters and digits that is not an identifier, a time or a migration.

It cannot recognise a password typed where a name belongs, and it leaves the
names of tables and columns, and other text, as they are.
"""

from __future__ import annotations

import re
import sys

MARK = "=== the logs begin ==="
REMOVED = "<removed>"
PIECE = 8

#: Settings whose values are not secret. An address may still hold a password.
PUBLIC = frozenset({
    "ENVIRONMENT", "DEBUG", "MODELBOX_SEED_DEV_USER", "MODELBOX_ALLOW_REGISTRATION", "DATABASE_URL", "REDIS_URL",
    "MODEL_ROUTER_CONFIG_PATH", "AIRGAPPED", "COST_OPTIMIZATION_MODE", "CORS_ORIGINS", "MODELBOX_FALLTHROUGH_REGIONS",
    "MODELBOX_ALLOW_PROVIDER_CALLS", "UI_PORT", "HTTPS_PORT", "COMPOSE_PROFILES",
})

_SETTING = re.compile(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)", re.DOTALL)
_ACCOUNT = re.compile(r"(://)[^/\s@]+@")
_PATTERNS = (
    (_ACCOUNT, rf"\1{REMOVED}@"),
    (re.compile(r"[A-Za-z0-9._%+-]+(?:@|%40)[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"), REMOVED),
    (re.compile(r"eyJ[A-Za-z0-9_-]*(?:\.[A-Za-z0-9_-]*){0,2}"), REMOVED),
    (re.compile(r"mb_live_[A-Za-z0-9_-]*|\bsk-[A-Za-z0-9_-]+|\bAIza[A-Za-z0-9_-]+"), REMOVED),
    (re.compile(r"(?i)((?:password|passwd|secret|token|api[_-]?key|authorization)[\"']?\s*[:=]\s*(?:bearer\s+)?)"
                r"[^\s,;&]+"), rf"\1{REMOVED}"),
    (re.compile(r"(?i)\bbearer\s+\S+"), REMOVED),
    (re.compile(r"(\s/[^\s?]*\?)\S+"), rf"\1{REMOVED}"),
)
_LONG = re.compile(r"[A-Za-z0-9_+=-]{16,}")
_KEPT = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"  # an identifier
                   r"|\d{4}-\d\d-\d\d[T_-]?[\d-]*Z?"  # a time
                   r"|\d{4}_[a-z0-9_]+")  # a migration


def secret_values(env: str) -> list[str]:
    """What `.env` holds that must not be shown. A line that is not a setting is
    part of a value that began above it, such as a key in several lines."""
    found: list[str] = []
    public = False
    for line in env.splitlines():
        if line.lstrip().startswith("#") or not line.strip():
            continue
        setting = _SETTING.fullmatch(line)
        if setting is None:
            if not public:
                found.append(line.strip())
            continue
        public = setting[1] in PUBLIC
        value = setting[2].strip().strip("\"'")
        if not public:
            # A key in one line has \n written between its parts.
            found += [part for part in value.split("\\n") if part]
        elif account := re.search(r"://[^:/\s]*:([^/\s@]+)@", value):
            found.append(account[1])
    return found


def _without_pieces(line: str, pieces: frozenset[str]) -> str:
    hidden = [False] * len(line)
    for start in range(len(line) - PIECE + 1):
        if line[start:start + PIECE] in pieces:
            hidden[start:start + PIECE] = [True] * PIECE
    shown: list[str] = []
    for index, character in enumerate(line):
        if not hidden[index]:
            shown.append(character)
        elif index == 0 or not hidden[index - 1]:
            shown.append(REMOVED)
    return "".join(shown)


def _long(found: re.Match[str]) -> str:
    text = found[0]
    digits, letters = sum(c.isdigit() for c in text), sum(c.isalpha() for c in text)
    return text if digits < 3 or letters < 3 or _KEPT.fullmatch(text) else REMOVED


def without_secrets(logs: str, env: str) -> str:
    values = secret_values(env)
    pieces = frozenset(v[i:i + PIECE] for v in values for i in range(len(v) - PIECE + 1))
    short = sorted({v for v in values if 4 <= len(v) < PIECE}, key=len, reverse=True)
    shown = []
    for line in logs.splitlines():
        line = _without_pieces(line, pieces)
        for value in short:
            line = line.replace(value, REMOVED)
        for pattern, instead in _PATTERNS:
            line = pattern.sub(instead, line)
        shown.append(_LONG.sub(_long, line))
    return "\n".join(shown) + "\n"


def main() -> int:
    env, mark, logs = sys.stdin.buffer.read().decode("utf-8", "replace").partition(f"\n{MARK}\n")
    if not mark:
        return 1
    sys.stdout.buffer.write(without_secrets(logs, env).encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
