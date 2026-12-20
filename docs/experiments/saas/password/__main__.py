"""Run with python -m password from the kit directory."""

from getpass import getpass
from pathlib import Path
from tempfile import TemporaryDirectory

from .app import HERE, create
from .store import Store
from .contract import load


def main():
    snapshot = HERE.parent / "snapshot.json"
    current = next(f for f in load(snapshot).fields if f.name == "currentPassword")
    secret = getpass("Temporary demo password (do not use a real password): ")
    if not current.minimum <= len(secret.encode("utf-16-le")) // 2 <= current.maximum:
        raise SystemExit(f"Choose {current.minimum} to {current.maximum} UTF-16 units.")
    with TemporaryDirectory() as tmp:
        store = Store(Path(tmp) / "account.sqlite3")
        store.enroll(1, secret, team_id=9)
        del secret
        create(store, snapshot).run(host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
