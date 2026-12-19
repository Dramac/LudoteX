"""
Les routes et les gardes de visibilité sont synchrones (`def`).

LudoteX tourne avec UN SEUL worker uvicorn (`deploy/ludotex.service`). FastAPI
fait tourner une route ou une dépendance `def` dans un fil à part ; une
`async def` tourne SUR la boucle d'événements. Si elle ouvre SQLite, chaque
attente de verrou (`busy_timeout`) fige alors toute l'application, comptoir
compris. Une route qui doit lire des champs à nom variable prend le
formulaire par `Depends(envois.formulaire)`.

Exceptions, qui ne touchent SQLite que via `run_in_threadpool` : les deux
routes de l'import du programme, qui lisent leur corps en flux borné.
"""

from __future__ import annotations

import inspect

from fastapi.routing import APIRoute

ASYNC_AUTORISEES = {
    ("POST", "/admin/creneaux/importer/coller"),
    ("POST", "/admin/creneaux/importer/confirmer"),
}


def _routes():
    from app.main import app

    return [r for r in app.routes if isinstance(r, APIRoute)]


def test_aucune_route_async_hors_exceptions():
    fautives = []
    for route in _routes():
        if not inspect.iscoroutinefunction(route.endpoint):
            continue
        cles = {(m, route.path) for m in route.methods}
        if not cles & ASYNC_AUTORISEES:
            fautives.append(f"{sorted(route.methods)} {route.path}")
    assert fautives == [], (
        "Route en `async def` : elle bloque l'unique worker si elle ouvre "
        "SQLite. Passer en `def` avec `Depends(envois.formulaire)`.\n"
        + "\n".join(fautives))


def test_exceptions_toujours_existantes():
    """Une exception qui ne désigne plus rien doit sortir de la liste."""
    presentes = {(m, r.path) for r in _routes() for m in r.methods}
    assert ASYNC_AUTORISEES <= presentes


def test_gardes_de_visibilite_synchrones():
    """Elles lisent la base à chaque requête des modules gardés (/live/data…)."""
    from app.modules import garde_module, garde_un_des_modules

    for garde in (garde_module("tournois"), garde_un_des_modules("programme", "tournois")):
        assert not inspect.iscoroutinefunction(garde.dependency)
