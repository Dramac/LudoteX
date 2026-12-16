"""
Routes de l'IMPORT DU PROGRAMME depuis un tableur (lot creneaux-4), réservées à
l'administration (arbitrage 4 de la série : import à l'admin, retouches au jeton
bénévole).

CARTE DES URL (session admin)
-----------------------------
    /admin/creneaux/trame.xlsx             la trame, générée à la volée
    /admin/creneaux/importer               déposer un fichier ou coller des lignes
                                           (GET) ; POST multipart : le fichier
    /admin/creneaux/importer/coller        POST : les lignes collées
    /admin/creneaux/importer/confirmer     POST : le formulaire de l'aperçu

L'aperçu est la RÉPONSE à un envoi : il n'a pas d'adresse propre et rien n'est
gardé côté serveur (voir `importation.py`). Recharger une adresse d'envoi ramène
à l'écran d'import.

VISIBILITÉ : même règle que la fiche, `garde_un_des_modules` sur le routeur
(main.py). La garde, elle, est dans chaque route : `_garde_bureau`, tout
l'import étant ouvert au bureau (lot bureau-2) ; celle de l'envoi de fichier
passe AVANT la lecture du corps (`admin.RouteEnvoiBureau`).

Ces routes lisent la base de PRÊT (premier jour de l'événement, état des
modules) et transmettent : `importation.py` et `trame.py` ne lisent que la base
tournois.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime

from fastapi import APIRouter, File, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse, Response

from app import envois, journal
from app.modules import modules_actifs
from app.routes.admin import _envoi_admin, _garde_bureau
from app.services import FUSEAU_LOCAL
from app.templating import templates
from app.tournoi import importation, models, programme, trame
from app.tournoi.creneaux import vider_le_journal_d_ecriture
from app.tournoi.db import get_connection
from app.tournoi.routes_creneaux import premier_jour

router = APIRouter(prefix="/admin/creneaux", tags=["admin"])

ACCUEIL = "/admin/creneaux/importer"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

MESSAGE_PANNE = ("L'import n'a pas pu s'écrire : rien n'est importé. Réessayez dans un "
                 "instant ; vos lignes sont toujours là.")
MESSAGE_APERCU_TROP_LONG = ("Trop de lignes pour un seul import : rien n'est importé. "
                            "Importez le programme en plusieurs fois.")


# ---------------------------------------------------------------------------
# Ce que la route lit et transmet
# ---------------------------------------------------------------------------
def _contexte() -> importation.Contexte:
    actifs = modules_actifs("programme", "tournois")
    return importation.Contexte(
        premier_jour=premier_jour(), aujourd_hui=datetime.now(FUSEAU_LOCAL).date(),
        programme_actif=actifs["programme"], tournois_actif=actifs["tournois"])


def _entier(texte: str | None) -> int:
    return int(texte) if texte and re.fullmatch(r"[0-9]{1,9}", texte) else 0


def _bilan_affiche(request: Request) -> importation.Bilan | None:
    """Le résumé d'un import réussi, lu dans l'adresse : des NOMBRES, jamais un texte."""
    q = request.query_params
    if q.get("fait") != "1":
        return None
    return importation.Bilan(**{n: _entier(q.get(n)) for n in (
        "crees", "modifies", "annules", "lieux", "types", "tournois")})


# ---------------------------------------------------------------------------
# Rendu
# ---------------------------------------------------------------------------
def _edition() -> dict:
    """L'édition en cours, telle que les deux écrans la disent (règle : `trame`)."""
    contexte = _contexte()
    premier = contexte.premier_jour
    return {
        "premier_jour": importation.libelle_date(premier) if premier else "",
        "debut": importation.libelle_date(trame.debut_edition(premier)) if premier else "",
        "marge": trame.MARGE_EDITION.days,
        "date_passee": trame.date_passee(premier, contexte.aujourd_hui),
    }


def _page(request: Request, *, erreur: str = "", colle: str = "", status_code: int = 200):
    """L'écran d'import : la trame, les deux entrées, le résumé du dernier import."""
    return templates.TemplateResponse(
        request, "admin_import_programme.html",
        {"erreur": erreur, "colle": colle, "bilan": _bilan_affiche(request),
         "edition": _edition()},
        status_code=status_code)


def _apercu(request: Request, plan: importation.Plan, choix: importation.Choix,
            inconnues: list[str], *, message: str = "", status_code: int = 200):
    conn = get_connection()
    try:
        lieux = [l["nom"] for l in programme.lister_liste(conn, "lieux")]
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "admin_import_apercu.html",
        {"plan": plan, "edition": _edition(), "choix": choix, "inconnues": inconnues, "message": message,
         "libelles": trame.LIBELLES, "lieux": lieux,
         "formats": [models.LIBELLES_FORMATS[f] for f in models.FORMATS]},
        status_code=status_code)


def _premier_apercu(request: Request, lecture: trame.Lecture):
    conn = get_connection()
    try:
        plan = importation.planifier(conn, lecture.lignes, _contexte())
    finally:
        conn.close()
    return _apercu(request, plan, importation.Choix(), lecture.inconnues)


# ---------------------------------------------------------------------------
# La trame et l'écran d'import
# ---------------------------------------------------------------------------
@router.get("/trame.xlsx")
def telecharger_trame(request: Request):
    if (garde := _garde_bureau(request)):
        return garde
    contexte = _contexte()
    conn = get_connection()
    try:
        contenu = trame.classeur(conn, contexte.premier_jour)
    finally:
        conn.close()
    nom = trame.nom_fichier(contexte.premier_jour)
    return Response(contenu, media_type=XLSX,
                    # Le fichier porte des prénoms de bénévoles (portes, lot creneaux-7).
                    headers={"Content-Disposition": f'attachment; filename="{nom}"',
                             "Cache-Control": "no-store"})


@router.get("/importer")
def ecran(request: Request):
    if (garde := _garde_bureau(request)):
        return garde
    return _page(request)


@router.get("/importer/coller")
@router.get("/importer/confirmer")
def recharger(request: Request):
    """Une adresse d'envoi rechargée ou gardée en favori ramène à l'écran."""
    if (garde := _garde_bureau(request)):
        return garde
    return RedirectResponse(ACCUEIL, status_code=303)


# ---------------------------------------------------------------------------
# Les deux entrées : un fichier, un collage
# ---------------------------------------------------------------------------
def _refus(request: Request, detail: str, message: str, colle: str = ""):
    """Fichier ou collage refusé en entier. Le journal n'en garde que le motif."""
    journal.journaliser(request, "programme", "programme_import", ok=False, detail=detail)
    return _page(request, erreur=message, colle=colle, status_code=400)


@_envoi_admin("/importer", routeur=router, bureau=True)
def importer_fichier(request: Request, fichier: UploadFile | None = File(None)):
    if (garde := _garde_bureau(request)):
        return garde
    try:
        contenu = envois.lire_borne(fichier.file, trame.TAILLE_MAX_TRAME) if fichier else b""
    except envois.EnvoiTropLourd as refus:
        return _refus(request, "fichier_trop_lourd", refus.message)
    try:
        lecture = trame.lire_classeur(contenu)
    except trame.FichierIllisible as refus:
        return _refus(request, "fichier_illisible", str(refus))
    return _premier_apercu(request, lecture)


@router.post("/importer/coller")
async def importer_collage(request: Request):
    if (garde := _garde_bureau(request)):
        return garde
    try:
        champs = dict(await envois.lire_formulaire_borne(
            request, trame.TAILLE_MAX_COLLAGE, 10))
    except envois.EnvoiTropLourd:
        return _refus(request, "collage_trop_long", trame.MESSAGE_COLLAGE_TROP_LONG)
    return await run_in_threadpool(_traiter_collage, request, champs.get("lignes", ""))


def _traiter_collage(request: Request, texte: str):
    try:
        lecture = trame.lire_collage(texte)
    except trame.FichierIllisible as refus:
        # Le texte collé est rendu tel quel, à corriger : rien à recopier.
        return _refus(request, "collage_illisible", str(refus), texte)
    return _premier_apercu(request, lecture)


# ---------------------------------------------------------------------------
# La confirmation
# ---------------------------------------------------------------------------
_CHAMP_LIGNE = re.compile(r"l([0-9]{1,5})-([a-z_]+)")


def _lire_apercu(champs: list[tuple[str, str]]
                 ) -> tuple[list[tuple[int, dict[str, str]]], importation.Choix, dict]:
    """
    Le formulaire de l'aperçu, relu SANS confiance : lignes (n°, textes), choix
    cochés, et le reste (empreinte, en-têtes ignorés). Un nom de champ
    inconnu est ignoré ; les valeurs seront toutes revérifiées.
    """
    lignes: dict[int, dict[str, str]] = {}
    numeros: dict[int, int] = {}
    cotes: set[int] = set()
    choix = importation.Choix()
    reste: dict = {"empreinte": "", "inconnues": []}
    for nom, valeur in champs:
        if m := _CHAMP_LIGNE.fullmatch(nom):
            rang, cle = int(m.group(1)), m.group(2)
            if cle == "n":
                numeros[rang] = _entier(valeur)
                lignes.setdefault(rang, {})
            elif cle == "ecarter":
                cotes.add(rang)
            elif cle in trame.LIBELLES:
                lignes.setdefault(rang, {})[cle] = trame.net(valeur)
        elif nom == "vu":
            choix.vus.add(valeur)
        elif nom == "accepte":
            choix.acceptes.add(valeur)
        elif nom == "annuler":
            choix.annuler.add(_entier(valeur))
        elif nom == "inconnue":
            reste["inconnues"].append(valeur[:60])
        elif nom == "empreinte":
            reste[nom] = valeur
    # Les rangs sont renumérotés dans l'ordre : les choix suivent leur ligne.
    ordre = sorted(lignes)[:trame.MAX_LIGNES]
    choix.mis_de_cote = {i for i, rang in enumerate(ordre) if rang in cotes}
    return [(numeros.get(r, r + 1), lignes[r]) for r in ordre], choix, reste


@router.post("/importer/confirmer")
async def confirmer(request: Request):
    """
    Le formulaire de l'aperçu. `?action=` (bouton, voir le gabarit) : `importer`,
    `importer_sans` (les lignes à corriger), sinon « Vérifier à nouveau ».
    """
    if (garde := _garde_bureau(request)):
        return garde
    try:
        champs = await envois.lire_formulaire_borne(
            request, trame.TAILLE_MAX_APERCU, trame.MAX_CHAMPS)
    except envois.EnvoiTropLourd:
        return _refus(request, "apercu_trop_long", MESSAGE_APERCU_TROP_LONG)
    return await run_in_threadpool(_traiter_confirmation, request, champs)


def _traiter_confirmation(request: Request, champs: list[tuple[str, str]]):
    lignes, choix, reste = _lire_apercu(champs)
    if not lignes:
        return _page(request, erreur=trame.MESSAGE_RIEN, status_code=400)
    contexte = _contexte()
    action = request.query_params.get("action")
    conn = get_connection()
    try:
        if action not in ("importer", "importer_sans"):      # « Vérifier à nouveau »
            return _apercu(request, importation.planifier(conn, lignes, contexte, choix),
                           choix, reste["inconnues"])
        try:
            plan, bilan, refus = importation.importer(
                conn, lignes, contexte, choix, reste["empreinte"],
                sans_les_fautives=action == "importer_sans")
        except Exception as exc:
            # Tout est annulé. Le NOM de l'erreur suffit au journal du serveur :
            # son texte pourrait citer une valeur du fichier.
            logging.getLogger("uvicorn.error").error(
                "Import du programme : %s, rien n'est écrit.", type(exc).__name__)
            journal.journaliser(request, "programme", "programme_import", ok=False,
                                detail="erreur_ecriture")
            plan = importation.planifier(conn, lignes, contexte, choix)
            return _apercu(request, plan, choix, reste["inconnues"],
                           message=MESSAGE_PANNE, status_code=500)
        if bilan is None:
            return _apercu(request, plan, choix, reste["inconnues"], message=refus,
                           status_code=200 if refus == importation.REFUS_RIEN else 409)
        # Un responsable ou une consigne effacés ou remplacés (portes, lot creneaux-7) ne
        # restent pas dans le journal d'écriture.
        vider_le_journal_d_ecriture(conn)
    finally:
        conn.close()
    # Des nombres seulement : jamais un titre, un lieu ni un nom de fichier.
    journal.journaliser(
        request, "programme", "programme_import",
        objet=(f"crees={bilan.crees} modifies={bilan.modifies} annules={bilan.annules} "
               f"lieux={bilan.lieux} types={bilan.types}"))
    return RedirectResponse(
        f"{ACCUEIL}?fait=1&crees={bilan.crees}&modifies={bilan.modifies}"
        f"&annules={bilan.annules}&lieux={bilan.lieux}&types={bilan.types}"
        f"&tournois={bilan.tournois}", status_code=303)
