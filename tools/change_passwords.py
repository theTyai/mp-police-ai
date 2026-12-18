r"""Give the app's accounts a new password without touching any other data, and sign everyone out.

Run:  scripts\2c_change_passwords.bat   (or: .venv\Scripts\python -m tools.change_passwords [username])
Without a username, all demo accounts get the same new password and DEMO_PASSWORD in .env is updated.
"""
import getpass
import re
import sys

import psycopg

from backend.security import hash_password
from common import config
from database.setup import USERS


def ask() -> str:
    while True:
        first = getpass.getpass("New password (10 or more characters, input is hidden): ")
        if len(first) < 10 or first in config.PUBLISHED_PASSWORDS:
            print("  Too short, or a published default. Try again.")
        elif re.search(r"[\r\n]", first) or first != first.strip():
            print("  Please do not use spaces at the start or end.")
        elif getpass.getpass("Type it again: ") != first:
            print("  The two entries are different. Try again.")
        else:
            return first


def apply(password: str, usernames: list[str]) -> list[str]:
    with psycopg.connect(config.dsn(config.PG_OWNER_USER, config.PG_OWNER_PASSWORD)) as conn:
        changed = []
        for name in usernames:
            row = conn.execute("UPDATE users SET password_hash = %s WHERE username = %s RETURNING user_id",
                               (hash_password(password), name)).fetchone()
            if row:
                conn.execute("DELETE FROM sessions WHERE user_id = %s", (row[0],))
                changed.append(name)
        conn.commit()
    return changed


def save_to_env(password: str) -> None:
    path = config.ROOT / ".env"
    lines = path.read_text(encoding="utf-8").splitlines()
    new = "DEMO_PASSWORD='" + password + "'"
    at = next((i for i, ln in enumerate(lines) if re.match(r"\s*DEMO_PASSWORD\s*=", ln)), None)
    if at is None:
        lines.append(new)
    else:
        lines[at] = new
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    one = sys.argv[1] if len(sys.argv) > 1 else None
    names = [one] if one else [u[0] for u in USERS]
    print("Accounts: " + ", ".join(names))
    password = ask()
    try:
        changed = apply(password, names)
    except psycopg.Error as exc:
        sys.exit(f"ERROR: {str(exc).splitlines()[0]}")
    if not changed:
        sys.exit("No such account.")
    if not one:
        save_to_env(password)
    print(f"Password changed for: {', '.join(changed)}. Everyone was signed out; restart the app.")


if __name__ == "__main__":
    main()
