"""
La documentation d'API automatique de FastAPI est fermée.

LudoteX sert des pages, pas une API. `/docs`, `/redoc` et `/openapi.json`
exposaient le schéma de toutes les routes, administration comprise, calculé à
la première visite puis gardé en mémoire par l'unique worker.
"""

from __future__ import annotations

import pytest


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app import db
    from app.planning import db as pdb
    from app.tournoi import db as tdb

    monkeypatch.setattr(db, "get_database_path", lambda: tmp_path / "test.db")
    monkeypatch.setattr(tdb, "get_database_path", lambda: tmp_path / "tournoi.db")
    monkeypatch.setattr(pdb, "get_database_path", lambda: tmp_path / "planning.db")
    tdb.init_db()
    pdb.init_db()
    conn = db.get_connection()
    db.init_db(conn)
    conn.close()

    from app.main import app

    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("chemin", ["/docs", "/redoc", "/openapi.json",
                                    "/docs/oauth2-redirect"])
def test_documentation_api_introuvable(client, chemin):
    assert client.get(chemin).status_code == 404


def test_aucune_route_de_documentation_declaree():
    from app.main import app

    assert app.openapi_url is None
    assert app.docs_url is None
    assert app.redoc_url is None
