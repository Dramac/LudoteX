"""
Purge des responsables et des consignes internes des séances, par l'administrateur
(lot creneaux-7 ; règles : `app/tournoi/interne.py`).

    /admin/organisation-interne          [bureau] combien de séances, et la purge
    /admin/organisation-interne/purger   [admin] confirmation (GET) puis purge (POST)

Page sœur de `/admin/palmares`, même grain (éditions passées, en cours, toutes). Jamais
un texte à l'écran ni au journal : des NOMBRES. Ouverte même module désactivé : une purge
promise ne dépend pas d'un réglage d'affichage.
"""

from __future__ import annotations

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from app import journal, sauvegarde
from app.routes.admin import _garde, _garde_bureau
from app.services import pluriel
from app.templating import templates
from app.tournoi import gagnant, interne
from app.tournoi.db import get_connection
from app.tournoi.routes_gagnant import _reference
from app.tournoi.routes_programme import _jours_evenement

router_admin = APIRouter(prefix="/admin", tags=["admin"])

ADRESSE = "/admin/organisation-interne"


def _page(request: Request, message: tuple[str, str] | None = None):
    conn = get_connection()
    try:
        nombres = interne.compter(conn, _reference())
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "admin_interne.html",
        {"nombres": nombres, "date_reglee": bool(_jours_evenement()), "message": message,
         "libelles": interne.LIBELLES})


@router_admin.get("/organisation-interne")
def page(request: Request):
    """Combien de séances portent un responsable ou une consigne, par édition. Aucun texte."""
    if (garde := _garde_bureau(request)):
        return garde
    return _page(request)


def _confirmer(request: Request, grain: str, erreur: str | None = None):
    conn = get_connection()
    try:
        nombre = interne.compter(conn, _reference())[grain]
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "admin_interne_purger.html",
        {"grain": grain, "nombre": nombre, "erreur": erreur,
         "duree_archives": sauvegarde.DUREE_VIE_ARCHIVES_JOURS},
        status_code=400 if erreur else 200)


@router_admin.get("/organisation-interne/purger")
def confirmer(request: Request, grain: str = ""):
    """Page de confirmation sans JS : le nombre, jamais les textes."""
    if (garde := _garde(request)):
        return garde
    if grain not in gagnant.GRAINS:
        return RedirectResponse(ADRESSE, status_code=303)
    return _confirmer(request, grain)


@router_admin.post("/organisation-interne/purger")
def purger(request: Request, grain: str = Form(""), confirmation: str = Form("")):
    """Vide les deux colonnes des séances du grain si la case est cochée."""
    if (garde := _garde(request)):
        return garde
    if grain not in gagnant.GRAINS:
        return RedirectResponse(ADRESSE, status_code=303)
    if confirmation != "oui":
        return _confirmer(request, grain, "Cochez la case pour confirmer la purge.")
    conn = get_connection()
    try:
        n = interne.purger(conn, grain, _reference())
    finally:
        conn.close()
    if not n:
        return _page(request, ("attention", "Il n'y avait rien à effacer."))
    journal.journaliser(request, "admin", "internes_purges",
                        objet=f"{n} {pluriel(n, 'séance', 'séances')} ({grain})")
    return _page(request, (
        "succes", f"Responsables et consignes de {n} {pluriel(n, 'séance', 'séances')} "
        "effacés définitivement. Le reste des séances n'a pas changé."))
