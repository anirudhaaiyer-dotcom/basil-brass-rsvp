"""pytest -p tests.pg_plugin: run the suite against Postgres (schema t_basil), not SQLite :memory:."""
import os, pytest, psycopg
from app import db

URL = open(os.environ["PG_URL_FILE"]).read().strip().replace("-pooler", "")
_real = db.connect

def _pg_connect(path=None):
    if path == ":memory:":
        os.environ["DATABASE_URL"] = URL + "&options=-csearch_path%3Dt_basil"
        try:
            return _real()
        finally:
            os.environ.pop("DATABASE_URL")
    return _real(path)

@pytest.fixture(autouse=True)
def _fresh_schema(monkeypatch):
    with psycopg.connect(URL, autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS t_basil CASCADE; CREATE SCHEMA t_basil")
    monkeypatch.setattr(db, "connect", _pg_connect)
