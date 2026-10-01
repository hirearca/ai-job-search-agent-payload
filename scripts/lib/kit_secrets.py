"""Buyer secrets: Adzuna credentials and generated application passwords.

Lives at job-search-kit/secrets.json. Created during installation, never
shipped, never committed anywhere. Every write enforces owner-only file
permissions (0600). The agent reads values transiently to fill forms; it
never pastes them into chat and never writes them to logs.

Shape:
    {"schema_version": 1,
     "adzuna": {"app_id": "...", "app_key": "..."},
     "passwords": {"<employer-domain>": "<generated password>"}}
"""

import json
import os
import secrets as _stdlib_secrets
import string
import sys

SCHEMA_VERSION = 1
SECRETS_NAME = "secrets.json"

_UPPER = string.ascii_uppercase
_LOWER = string.ascii_lowercase
_DIGITS = string.digits
_SYMBOLS = "!@#$%^&*"
_ALL = _UPPER + _LOWER + _DIGITS + _SYMBOLS


def secrets_path(kit_dir):
    return os.path.join(kit_dir, SECRETS_NAME)


def generate_password(length=20):
    """A strong password that satisfies typical employer password rules.

    Guarantees at least one uppercase, one lowercase, one digit, and one
    symbol, so generated passwords are accepted on the first try instead
    of bouncing the signup form.
    """
    if length < 8:
        raise ValueError("password length must be at least 8")
    rng = _stdlib_secrets.SystemRandom()
    chars = [rng.choice(_UPPER), rng.choice(_LOWER),
             rng.choice(_DIGITS), rng.choice(_SYMBOLS)]
    chars += [rng.choice(_ALL) for _ in range(length - 4)]
    rng.shuffle(chars)
    return "".join(chars)


def load_secrets(kit_dir):
    """Read the secrets file; return {} when it does not exist yet."""
    path = secrets_path(kit_dir)
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("secrets.json: unsupported schema_version")
    return data


def save_secrets(kit_dir, data):
    """Write the secrets file with owner-only permissions (0600)."""
    data = dict(data)
    data["schema_version"] = SCHEMA_VERSION
    path = secrets_path(kit_dir)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except BaseException:
        os.close(fd)
        raise
    os.chmod(path, 0o600)
    return path


def get_password(kit_dir, domain):
    """Return the stored password for an employer domain, or None."""
    return load_secrets(kit_dir).get("passwords", {}).get(domain.lower())


def get_or_create_password(kit_dir, domain):
    """Reuse the stored password for a domain, or generate and store one.

    Returns (password, was_created). Prints nothing; the caller decides
    what to do with the value (type it into the employer's form, never
    into chat or logs).
    """
    domain = domain.lower()
    data = load_secrets(kit_dir)
    passwords = data.setdefault("passwords", {})
    if domain in passwords:
        return passwords[domain], False
    password = generate_password()
    passwords[domain] = password
    save_secrets(kit_dir, data)
    return password, True


def set_adzuna(kit_dir, app_id, app_key):
    """Store the buyer's Adzuna credentials in the secrets file."""
    data = load_secrets(kit_dir)
    data["adzuna"] = {"app_id": app_id, "app_key": app_key}
    save_secrets(kit_dir, data)


def get_adzuna(kit_dir):
    """Return (app_id, app_key) from the secrets file, or None."""
    creds = load_secrets(kit_dir).get("adzuna") or {}
    app_id = str(creds.get("app_id") or "").strip()
    app_key = str(creds.get("app_key") or "").strip()
    return (app_id, app_key) if app_id and app_key else None


if __name__ == "__main__":
    # CLI for the agent. Usage:
    #   secrets.py get-or-create <kit-dir> <employer-domain>   -> prints the password
    #   secrets.py has <kit-dir> <employer-domain>              -> exit 0 if stored
    #   secrets.py store-adzuna <kit-dir> <app_id> <app_key>    -> prints nothing secret
    # The printed password goes straight into the employer's form, never
    # into chat, messages, or logs.
    if len(sys.argv) < 4:
        print("usage: secrets.py get-or-create|has <kit-dir> <domain>", file=sys.stderr)
        print("       secrets.py store-adzuna <kit-dir> <app_id> <app_key>", file=sys.stderr)
        sys.exit(2)
    cmd, kit_dir = sys.argv[1], sys.argv[2]
    if cmd == "get-or-create":
        password, _ = get_or_create_password(kit_dir, sys.argv[3])
        print(password)
    elif cmd == "has":
        sys.exit(0 if get_password(kit_dir, sys.argv[3]) else 1)
    elif cmd == "store-adzuna":
        if len(sys.argv) < 5:
            sys.exit(2)
        set_adzuna(kit_dir, sys.argv[3], sys.argv[4])
        print("stored")
    else:
        sys.exit(2)
