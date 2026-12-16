"""
Gagnant d'un tournoi et palmarès (lot creneaux-6b ; règles : `app/tournoi/gagnant.py`).

    /tournoi/{id}/gagnant          [bénévole] enregistrer, corriger (POST)
    /tournoi/{id}/gagnant/effacer  [bénévole] (POST)
    /palmares                      public, sous la clé de visibilité « tournois »
    /admin/palmares                [bureau] combien de gagnants, et la purge
    /admin/palmares/purger         [bureau] confirmation (GET) puis purge (POST)

AUCUN NOM DANS UNE ADRESSE NI DANS LE JOURNAL. Le nom ne voyage que dans le corps d'un
POST. Après un succès, l'adresse ne porte qu'un code d'une liste fermée ; après un
refus, la page de gestion est rendue en réponse au POST, saisie gardée.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from app import journal, sauvegarde
from app.auth import exiger_jeton
from app.routes.admin import _garde, _garde_bureau
from app.services import FUSEAU_LOCAL, pluriel
from app.templating import templates
from app.tournoi import gagnant, routes, services
from app.tournoi.db import get_connection
from app.tournoi.grille import jour_de_programme
from app.tournoi.routes_programme import _jours_evenement

router = APIRouter(tags=["tournoi"])
router_admin = APIRouter(prefix="/admin", tags=["admin"])

# Une page durable de pseudos ne s'indexe pas et ne se garde pas en cache. C'est une
# demande : elle n'efface aucune copie déjà faite.
ENTETES_NOMS = {"X-Robots-Tag": "noindex", "Cache-Control": "no-store"}


def _reference():
    jours = _jours_evenement()
    return gagnant.reference(jours[0] if jours else None,
                             jour_de_programme(datetime.now(FUSEAU_LOCAL)))


# ===========================================================================
# Bénévoles
# ===========================================================================
@router.post("/tournoi/{id_tournoi:int}/gagnant")
def enregistrer(request: Request, id_tournoi: int, _=Depends(exiger_jeton),
                inscrit: str = Form(""), nom: str = Form(""), terminer: str = Form(""),
                avec_gagnant: str = Form(""), publier: str = Form("")):
    """Enregistre le gagnant ; un refus rend la gestion, saisie gardée (`gagnant.REFUS`)."""
    inscrit = inscrit.strip()
    # Une valeur illisible n'est pas « personne » : elle effacerait le gagnant.
    id_inscription = None if not inscrit else (
        int(inscrit) if inscrit.isascii() and inscrit.isdigit() and len(inscrit) < 16 else 0)
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        res = gagnant.enregistrer(conn, id_tournoi, id_inscription=id_inscription, nom=nom,
                                  terminer=bool(terminer), vide_efface=bool(avec_gagnant),
                                  publier=bool(publier))
    finally:
        conn.close()
    if res.get("raison") == "introuvable":
        return RedirectResponse("/tournois", status_code=303)
    if not res["ok"]:
        _journaliser(request, t, "tournoi_gagnant_enregistre", raison=res["raison"])
        return routes.rendre_gerer(
            request, id_tournoi, status_code=409 if res["raison"] in ("annule", "brouillon") else 400,
            refus_gagnant=res["raison"],
            saisie_gagnant={"inscrit": inscrit, "nom": gagnant.nettoyer(nom)[:500],
                            "terminer": bool(terminer)})
    for etat in res["etats"]:
        routes._journaliser_etat(request, t, etat)
    if res["fait"] != "rien":
        _journaliser(request, t, "tournoi_gagnant_" + res["fait"])
    return _retour(id_tournoi, res["fait"] + ("_termine" if "termine" in res["etats"] else ""))


@router.post("/tournoi/{id_tournoi:int}/gagnant/effacer")
def effacer(request: Request, id_tournoi: int, _=Depends(exiger_jeton)):
    """Efface le gagnant, dans tout état du tournoi."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        fait = t is not None and gagnant.effacer(conn, id_tournoi)
    finally:
        conn.close()
    if t is None:
        return RedirectResponse("/tournois", status_code=303)
    if fait:
        _journaliser(request, t, "tournoi_gagnant_efface")
    return _retour(id_tournoi, "efface" if fait else "rien")


def _journaliser(request: Request, t: dict, action: str, raison: str | None = None) -> None:
    """Le tournoi, et le code d'un refus. Jamais le nom."""
    journal.journaliser(request, "tournois", action, objet=t["nom"],
                        ref=str(t["id_tournoi"]), ok=raison is None, detail=raison)


def _retour(id_tournoi: int, code: str) -> RedirectResponse:
    return RedirectResponse(f"/tournoi/{id_tournoi}/gerer?gagnant={code}#gagnant",
                            status_code=303)


# ===========================================================================
# Public
# ===========================================================================
@router.get("/palmares")
def palmares(request: Request):
    """Les gagnants de l'édition en cours (arbitrage 15)."""
    conn = get_connection()
    try:
        jours = gagnant.palmares(conn, _reference())
    finally:
        conn.close()
    return templates.TemplateResponse(request, "palmares.html", {"jours": jours},
                                      headers=ENTETES_NOMS)


# ===========================================================================
# Bureau
# ===========================================================================
def _page_admin(request: Request, message: tuple[str, str] | None = None):
    conn = get_connection()
    try:
        nombres = gagnant.compter(conn, _reference())
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "admin_palmares.html",
        {"nombres": nombres, "date_reglee": bool(_jours_evenement()), "message": message})


@router_admin.get("/palmares")
def admin_palmares(request: Request):
    """Combien de gagnants, par édition, et la purge. Aucun nom."""
    if (garde := _garde_bureau(request)):
        return garde
    return _page_admin(request)


def _confirmer(request: Request, grain: str, erreur: str | None = None):
    conn = get_connection()
    try:
        nombre = gagnant.compter(conn, _reference())[grain]
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "admin_palmares_purger.html",
        {"grain": grain, "nombre": nombre, "erreur": erreur,
         "duree_archives": sauvegarde.DUREE_VIE_ARCHIVES_JOURS},
        status_code=400 if erreur else 200)


@router_admin.get("/palmares/purger")
def admin_palmares_confirmer(request: Request, grain: str = ""):
    """Page de confirmation sans JS : le nombre, jamais les noms."""
    if (garde := _garde(request)):
        return garde
    if grain not in gagnant.GRAINS:
        return RedirectResponse("/admin/palmares", status_code=303)
    return _confirmer(request, grain)


@router_admin.post("/palmares/purger")
def admin_palmares_purger(request: Request, grain: str = Form(""), confirmation: str = Form("")):
    """Efface les gagnants du grain si la case est cochée ; sinon la confirmation revient."""
    if (garde := _garde(request)):
        return garde
    if grain not in gagnant.GRAINS:
        return RedirectResponse("/admin/palmares", status_code=303)
    if confirmation != "oui":
        return _confirmer(request, grain, "Cochez la case pour confirmer la purge.")
    conn = get_connection()
    try:
        n = gagnant.purger(conn, grain, _reference())
    finally:
        conn.close()
    if not n:
        return _page_admin(request, ("attention", "Il n'y avait aucun gagnant à effacer."))
    journal.journaliser(request, "admin", "gagnants_purges",
                        objet=f"{n} {pluriel(n, 'gagnant', 'gagnants')} ({grain})")
    return _page_admin(request, (
        "succes", f"{n} {pluriel(n, 'gagnant effacé', 'gagnants effacés')} définitivement. "
        "Les inscriptions et les scores n'ont pas changé."))
