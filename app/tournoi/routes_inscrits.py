"""
Inscrire les joueurs au comptoir (lot creneaux-6c ; règles : `app/tournoi/inscrits.py`).

    /tournoi/{id}/inscrits                  [bénévole] l'écran, et l'inscription (POST)
    /tournoi/{id}/inscrits/{i}/corriger     [bénévole] page (GET) puis POST
    /tournoi/{id}/inscrits/{i}/membres      [bénévole] efface les membres (POST)
    /tournoi/{id}/inscrits/{i}/retirer      [bénévole] confirmation sans JS (GET) puis POST
    /tournoi/{id}/participant…              anciens POST de la gestion, toujours acceptés

AUCUN NOM DANS UNE ADRESSE, LE JOURNAL NI LES LOGS. Le nom ne voyage que dans le corps
d'un POST. Après un succès, redirection : l'adresse porte un code d'une liste fermée et
l'IDENTIFIANT de l'inscription, et la page relit le nom en base (recharger n'inscrit donc
rien). Après un refus, la page est rendue en réponse au POST, saisie gardée. `no-store` :
le retour en arrière redemande la page, avec un jeton d'envoi neuf.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from starlette.datastructures import FormData

from app import envois, journal
from app.auth import exiger_jeton
from app.templating import templates
from app.tournoi import gagnant, inscrits, routes, services
from app.tournoi.db import get_connection
from app.tournoi.routes_gagnant import ENTETES_NOMS

router = APIRouter(tags=["tournoi"])

# La page rendue EN RÉPONSE À UN POST n'est pas `no-store` : le navigateur ne peut pas la
# redemander, et le retour en arrière donnerait son erreur brute (essayé :
# ERR_CACHE_MISS). Son jeton d'envoi, s'il a servi, pose une question.
ENTETES_REFUS = {"X-Robots-Tag": "noindex", "Cache-Control": "private"}
# Saisie rendue après un refus : bornée, pour ne pas renvoyer un envoi démesuré.
_SAISIE_MAX = 200


def _nombre(v: str) -> int:
    """Un entier de formulaire ou d'adresse, 0 si illisible."""
    v = (v or "").strip()
    return int(v) if v.isascii() and v.isdigit() and len(v) < 16 else 0


def _journaliser(request: Request, t: dict | None, id_tournoi: int, action: str,
                 raison: str | None = None) -> None:
    """Le tournoi, et le code d'un refus. Jamais un nom, ni celui d'un membre."""
    journal.journaliser(request, "tournois", action, objet=t["nom"] if t else None,
                        ref=str(id_tournoi), ok=raison is None, detail=raison)


def _retour(id_tournoi: int, fait: str, id_inscription: int | None = None) -> RedirectResponse:
    suite = f"&i={id_inscription}" if id_inscription else ""
    return RedirectResponse(f"/tournoi/{id_tournoi}/inscrits?fait={fait}{suite}",
                            status_code=303)


def _rendre(request: Request, id_tournoi: int, *, fait: str = "", i: int = 0,
            refus: dict | None = None, saisie: dict | None = None, status_code: int = 200):
    """L'écran des inscrits. `refus` et `saisie` : une inscription refusée, rendue au POST."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        contexte: dict = {"t": t}
        if t:
            liste = services.lister_inscriptions(conn, id_tournoi)
            retabli = services.etat_retabli(conn, id_tournoi)
            etat_refus = inscrits.refus_etat(conn, t)
            contexte |= {
                "inscrits": liste[::-1],              # le dernier inscrit en tête
                "places_restantes": None if t["nb_places"] is None
                else max(0, t["nb_places"] - len(liste)),
                "etat_refus": etat_refus,
                "etat_refus_texte": inscrits.REFUS.get(etat_refus),
                "etat_retabli": retabli,
                # Rétablir puis inscrire : seulement si l'inscription passerait ensuite.
                "retablir_inscrit": etat_refus == "annule"
                and inscrits.refus_etat(conn, t, retabli) is None,
                "ronde_suivante": services.ronde_courante(conn, id_tournoi) + 1
                if t["etat"] == "lance" and t["mode_scoring"] == "ronde_suisse" else None,
                "noms_publics": services.noms_publics(t),
            }
    finally:
        conn.close()
    if t is None:
        return templates.TemplateResponse(
            request, "tournoi_gerer.html", {"t": None}, status_code=404)
    raisons = refus["raisons"] if refus else []
    return templates.TemplateResponse(
        request, "tournoi_inscrits.html",
        {**contexte, "fait": fait,         # le gabarit n'en connaît qu'une liste fermée
         # Le nom se relit ici : une inscription d'un autre tournoi n'en donne aucun.
         "fait_inscrit": next((p for p in contexte["inscrits"] if p["id_inscription"] == i), None),
         "raisons": raisons, "textes": [inscrits.REFUS[r] for r in raisons],
         "homonymes": refus["homonymes"] if refus else 0,
         # « Inscrire quand même » répond à une question, pas à un refus.
         "quand_meme": bool(raisons) and set(raisons) <= {"complet", "deja_inscrit",
                                                         "formulaire_servi"},
         "saisie": saisie or {"pseudo": "", "membres": [], "retablir": False, "complet": False},
         "jeton": (saisie or {}).get("jeton") if raisons and "formulaire_servi" not in raisons
         and (saisie or {}).get("jeton") else inscrits.nouveau_jeton(),
         "refus_etat": bool(set(raisons) & set(inscrits.REFUS_ETAT)), "nom_max": inscrits.NOM_MAX,
         "nb_membres": t["taille_equipe"] or 2,
         "consigne": inscrits.CONSIGNE_EQUIPE if t["par_equipes"] else inscrits.CONSIGNE},
        status_code=status_code, headers=ENTETES_REFUS if raisons else ENTETES_NOMS)


@router.get("/tournoi/{id_tournoi:int}/inscrits")
def page(request: Request, id_tournoi: int, _=Depends(exiger_jeton), fait: str = "", i: str = ""):
    """L'écran des inscrits, le champ en haut."""
    return _rendre(request, id_tournoi, fait=fait, i=_nombre(i))


@router.post("/tournoi/{id_tournoi:int}/inscrits")
@router.post("/tournoi/{id_tournoi:int}/participant")
def inscrire(request: Request, id_tournoi: int, _=Depends(exiger_jeton),
             pseudo: str = Form(""), jeton: str = Form(""), complet: str = Form(""),
             homonymes: str = Form(""), retablir: str = Form(""),
             form: FormData = Depends(envois.formulaire)):
    """Inscrit au comptoir ; un refus ou une question rend la page, saisie gardée."""
    membres = routes._membres_du_formulaire(form)
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        res = inscrits.inscrire(conn, id_tournoi, pseudo, membres, jeton=jeton,
                                complet_vu=bool(complet), homonymes_vus=_nombre(homonymes),
                                retablir=bool(retablir))
    finally:
        conn.close()
    if not res["ok"]:
        _journaliser(request, t, id_tournoi, "participant_ajoute", raison=res["raisons"][0])
        return _rendre(
            request, id_tournoi, refus=res,
            saisie={"pseudo": gagnant.nettoyer(pseudo)[:_SAISIE_MAX],
                    "membres": [gagnant.nettoyer(m)[:_SAISIE_MAX] for m in membres],
                    "retablir": bool(retablir), "complet": bool(complet),
                    "jeton": jeton if inscrits._JETON.fullmatch(jeton) else ""},
            status_code=400 if {"vide", "long", "membre_long"} & set(res["raisons"]) else 409)
    if res["retabli"]:
        routes._journaliser_etat(request, t, res["retabli"])
    if not res["deja"]:
        _journaliser(request, t, id_tournoi, "participant_ajoute")
    return _retour(id_tournoi, "inscrit", res["id_inscription"])


# ===========================================================================
# Corriger, effacer les membres
# ===========================================================================
def _rendre_corriger(request: Request, id_tournoi: int, id_inscription: int, *,
                     refus: dict | None = None, saisie: dict | None = None):
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        p = inscrits.lire(conn, id_tournoi, id_inscription) if t else None
    finally:
        conn.close()
    if p is None:
        return _retour(id_tournoi, "inconnue")
    raisons = refus["raisons"] if refus else []
    return templates.TemplateResponse(
        request, "tournoi_inscrit_corriger.html",
        {"t": t, "p": p, "raisons": raisons, "textes": [inscrits.REFUS[r] for r in raisons],
         "homonymes": refus["homonymes"] if refus else 0,
         "quand_meme": raisons == ["deja_inscrit"],
         "saisie": saisie or {"pseudo": p["pseudo"], "membres": p["membres_liste"]},
         "nom_max": inscrits.NOM_MAX,
         "nb_membres": t["taille_equipe"] or 2,
         "consigne": inscrits.CONSIGNE_EQUIPE if t["par_equipes"] else inscrits.CONSIGNE},
        status_code=400 if raisons else 200, headers=ENTETES_REFUS if raisons else ENTETES_NOMS)


@router.get("/tournoi/{id_tournoi:int}/inscrits/{id_inscription:int}/corriger")
def corriger_page(request: Request, id_tournoi: int, id_inscription: int,
                  _=Depends(exiger_jeton)):
    """La page « Corriger » d'une inscription."""
    return _rendre_corriger(request, id_tournoi, id_inscription)


@router.post("/tournoi/{id_tournoi:int}/inscrits/{id_inscription:int}/corriger")
def corriger(request: Request, id_tournoi: int, id_inscription: int,
             _=Depends(exiger_jeton), pseudo: str = Form(""), homonymes: str = Form(""),
             avec_membres: str = Form(""),
             form: FormData = Depends(envois.formulaire)):
    """Corrige ; les membres ne changent que si le formulaire les montrait."""
    membres = routes._membres_du_formulaire(form)
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        res = inscrits.corriger(conn, id_tournoi, id_inscription, pseudo,
                                membres if avec_membres else None,
                                homonymes_vus=_nombre(homonymes))
    finally:
        conn.close()
    if not res["ok"]:
        _journaliser(request, t, id_tournoi, "participant_corrige", raison=res["raisons"][0])
        if res["raisons"] == ["inconnue"]:
            return _retour(id_tournoi, "inconnue")
        return _rendre_corriger(
            request, id_tournoi, id_inscription, refus=res,
            saisie={"pseudo": gagnant.nettoyer(pseudo)[:_SAISIE_MAX],
                    "membres": [gagnant.nettoyer(m)[:_SAISIE_MAX] for m in membres]})
    if res["fait"] == "corrige":
        _journaliser(request, t, id_tournoi, "participant_corrige")
    return _retour(id_tournoi, res["fait"], id_inscription)


@router.post("/tournoi/{id_tournoi:int}/inscrits/{id_inscription:int}/membres")
def vider_membres(request: Request, id_tournoi: int, id_inscription: int,
                  _=Depends(exiger_jeton)):
    """Efface les membres d'une inscription, en un tap."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        fait = inscrits.vider_membres(conn, id_tournoi, id_inscription)
    finally:
        conn.close()
    _journaliser(request, t, id_tournoi, "participant_corrige",
                 raison=None if fait else "inconnue")
    return _retour(id_tournoi, "membres" if fait else "rien", id_inscription)


# ===========================================================================
# Retirer
# ===========================================================================
@router.get("/tournoi/{id_tournoi:int}/inscrits/{id_inscription:int}/retirer")
def retirer_page(request: Request, id_tournoi: int, id_inscription: int,
                 _=Depends(exiger_jeton)):
    """Confirmation, sans JS : ce que le retrait emporte."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        p = inscrits.lire(conn, id_tournoi, id_inscription) if t else None
        suites = inscrits.consequences(conn, t, id_inscription) if p else None
    finally:
        conn.close()
    if p is None:
        return _retour(id_tournoi, "inconnue")
    return templates.TemplateResponse(
        request, "tournoi_inscrit_retirer.html", {"t": t, "p": p, "suites": suites},
        headers=ENTETES_NOMS)


@router.post("/tournoi/{id_tournoi:int}/inscrits/{id_inscription:int}/retirer")
@router.post("/tournoi/{id_tournoi:int}/participant/{id_inscription:int}/supprimer")
def retirer(request: Request, id_tournoi: int, id_inscription: int, _=Depends(exiger_jeton)):
    """Retire l'inscription, seulement si elle est de CE tournoi. Permis dans tout état."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        fait = services.supprimer_participant(conn, id_inscription, id_tournoi)
    finally:
        conn.close()
    _journaliser(request, t, id_tournoi, "participant_supprime",
                 raison=None if fait else "inconnue")
    return _retour(id_tournoi, "retire" if fait else "inconnue")
