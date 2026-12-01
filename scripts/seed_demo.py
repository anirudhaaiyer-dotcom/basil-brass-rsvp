"""Start a fresh database filled with the sample events (the same ones Settings › Sample data loads).

    DB_PATH=data/demo.db .venv/bin/python -m scripts.seed_demo
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import db  # noqa: E402
from app.demo import load_samples  # noqa: E402


def main():
    path = os.environ.get("DB_PATH") or "data/demo.db"
    for suffix in ("", "-wal", "-shm"):
        if os.path.exists(path + suffix):
            os.remove(path + suffix)
    load_samples(db.connect(path))
    print("sample events written to", path)


if __name__ == "__main__":
    main()
