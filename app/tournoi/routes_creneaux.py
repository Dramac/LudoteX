"""
Routes de la FICHE COURTE d'un créneau (lot creneaux-3) : créer, modifier et
dupliquer un tournoi ou un élément du programme en un écran.

CARTE DES URL (toutes derrière le jeton bénévole, arbitrage 4)
---------------------------------------------------------------
    /creneaux/nouveau            [bénévole] fiche vide (GET) + POST ;
                                            `?tournoi=1` coche la case
    /creneaux/{id}/modifier      [bénévole] fiche pré-remplie (GET) + POST ;
                                            `?fait=` dit ce qui vient d'être fait
    /creneaux/{id}/dupliquer     [bénévole] nouveau début (GET) + POST ; se
                                            rouvre pré-remplie avec le début suivant
    /creneaux/publier            [bénévole] publier d'un coup éléments et tournois :
                                            liste et confirmation (GET) + POST

VISIBILITÉ (arbitrage 14 : deux clés gardées)
---------------------------------------------
Le routeur porte `garde_un_des_modules("programme", "tournois")` (main.py) :
la fiche répond si AU MOINS UN des deux modules n'est pas désactivé. Puis :

- `tournois` désactivé : la case « C'est un tournoi » n'apparaît pas, rien
  ne devient tournoi ; un tournoi existant ne s'ouvre pas par la fiche ;
- `programme` désactivé : la case est cochée et fixe, la fiche ne crée que
  des tournois ; un élément existant ne s'ouvre pas par la fiche.

Le mot « créneau » est celui de l'administration et des adresses ; la page
dit « tournoi » ou « élément du programme » (docs/vocabulaire.md).

Les anciens formulaires (`app/tournoi/routes.py`, `routes_programme.py`)
réutilisent `rendre_fiche` et `journaliser_enregistrement` : un seul gabarit,
un seul chemin d'enregistrement (`fiche.enregistrer`).
"""

from __future__ import annotations

import dataclasses
import re
import sqlite3
from datetime import date, datetime
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from starlette.datastructures import FormData

from app import envois, journal
from app.auth import exiger_jeton
from app.db import get_connection as get_pret_connection
from app.modules import ModuleDesactive, lire_etat_module, modules_actifs
from app.services import FUSEAU_LOCAL, lire_parametre, local_vers_utc_iso
from app.templating import templates
from app.tournoi import capacite, fiche, importation, interne, programme, publication, trame
from app.tournoi.creneaux import ETATS_TOURNOI_VERS_CRENEAU
from app.tournoi.db import get_connection
from app.tournoi.models import FORMATS, LIBELLES_FORMATS

router = APIRouter(tags=["creneaux"])

# Ce que `?fait=` peut annoncer : le texte affiché ne vient jamais de l'URL.
FAITS = {"cree", "modifie"}


# ---------------------------------------------------------------------------
# Lecture du formulaire de la fiche
# ---------------------------------------------------------------------------
# Les champs de la fiche, sans ceux des anciens formulaires (`duree_min`, `par_equipes`).
_CHAMPS_FICHE = frozenset(f.name for f in dataclasses.fields(fiche.Saisie)) - {
    "fournis", "duree_min", "par_equipes"}


def saisie_depuis_formulaire(form) -> fiche.Saisie:
    """
    La fiche postée, en chaînes (tous les champs : `fournis` = None).

    Les deux portes ne comptent que si la page les montrait (`interne`, champ caché) :
    une fiche ouverte avant la mise à jour, sans ces champs, ne les efface pas.
    """
    def texte(nom: str) -> str:
        return str(form.get(nom) or "")
    saisie = fiche.Saisie(
        jeu=texte("jeu"), titre=texte("titre"), id_type=texte("id_type"),
        format=texte("format"), description=texte("description"),
        date_heure=texte("date_heure"), fin=texte("fin"), lieu=texte("lieu"),
        joueurs_max=texte("joueurs_max"), boites=texte("boites"), age=texte("age"),
        publics=[str(v) for v in form.getlist("publics")],
        est_tournoi=bool(form.get("est_tournoi")),
        inscription_en_ligne=bool(form.get("inscription_en_ligne")),
        taille_equipe=texte("taille_equipe"),
        **{c: texte(c) for c in interne.COLONNES},
    )
    if not form.get("interne"):
        saisie.fournis = _CHAMPS_FICHE - set(interne.COLONNES)
    return saisie


def _filtres(retour: str) -> dict:
    # Import local : routes_programme importe ce module pour ses anciens POST.
    from app.tournoi.routes_programme import _filtres_depuis_retour
    return _filtres_depuis_retour(retour)


def _url_programme(retour: str) -> str:
    from app.tournoi.routes_programme import _url_gestion
    return _url_gestion(_filtres(retour))


def _modules() -> tuple[bool, bool]:
    """(programme actif, tournois actif) — actif = pas désactivé."""
    actifs = modules_actifs("programme", "tournois")
    return actifs["programme"], actifs["tournois"]


def _verifier_genre(est_tournoi: bool, programme_actif: bool, tournois_actif: bool) -> None:
    """Un créneau dont le module est désactivé ne s'ouvre pas par la fiche."""
    if est_tournoi and not tournois_actif:
        raise ModuleDesactive("tournois")
    if not est_tournoi and not programme_actif:
        raise ModuleDesactive("programme")


def _imposer_genre(saisie: fiche.Saisie, programme_actif: bool, tournois_actif: bool) -> None:
    """La case suit les modules : absente sans tournois, fixe sans programme."""
    if not tournois_actif:
        saisie.est_tournoi = False
    elif not programme_actif:
        saisie.est_tournoi = True


# ---------------------------------------------------------------------------
# Rendu de la fiche
# ---------------------------------------------------------------------------
def rendre_fiche(request: Request, *, id_creneau: int | None, saisie: fiche.Saisie,
                 erreurs: dict | None = None, arrivee_tournoi: bool = False,
                 retour: str = "", fait: str = "", status_code: int = 200):
    """
    La fiche, vide, pré-remplie ou après un refus (saisie gardée, champs
    fautifs marqués, le premier reprend le focus).

    `arrivee_tournoi` : la page a été ouverte par « + Nouveau tournoi »
    (`?tournoi=1`) ; il ne sert qu'au titre d'une fiche neuve.
    """
    programme_actif, tournois_actif = _modules()
    erreurs = erreurs or {}
    conn = get_connection()
    try:
        actuel = fiche.lire_creneau(conn, id_creneau) if id_creneau is not None else None
        types = _types(conn, actuel["id_type"] if actuel else None)
        coches = [int(p) for p in saisie.publics if str(p).isdigit()]
        publics = _publics(conn, coches)
        lieux = [l["nom"] for l in programme.lister_liste(conn, "lieux", actifs_seulement=True)]
        nb_inscrits = fiche.nombre_inscrits(conn, id_creneau) if actuel else 0
        nb_jeux = len(programme.jeux_element(conn, id_creneau)) if actuel else 0
        trop_plein = _trop_plein(conn, actuel) if actuel and fait in FAITS else []
    finally:
        conn.close()

    genre_tournoi = bool(actuel["est_tournoi"]) if actuel else (
        arrivee_tournoi or not programme_actif)
    if actuel:
        titre_page = "Modifier le tournoi" if genre_tournoi else "Modifier l'élément du programme"
    else:
        titre_page = "Nouveau tournoi" if genre_tournoi else "Nouvel élément du programme"

    ordre = [c for c in fiche.ORDRE_CHAMPS if c in erreurs]
    contexte = {
        "id_creneau": id_creneau, "actuel": actuel, "v": saisie, "erreurs": erreurs,
        "premier_fautif": ordre[0] if ordre else "",
        "titre_page": titre_page, "genre_tournoi": genre_tournoi,
        "case_visible": tournois_actif, "case_fixe": tournois_actif and not programme_actif,
        "programme_actif": programme_actif, "tournois_actif": tournois_actif,
        "types": types, "publics": publics, "lieux": lieux,
        "formats": [(f, LIBELLES_FORMATS[f]) for f in FORMATS],
        "trop_plein": trop_plein,
        "nb_inscrits": nb_inscrits, "nb_jeux": nb_jeux,
        "publie": bool(actuel) and actuel["etat"] == "publie",
        "retour": retour if retour and _filtres(retour) else "",
        "url_programme": _url_programme(retour),
        "fait": fait if fait in FAITS else "",
        "fin_reelle": fiche.libelle_moment(
            fiche.fin_iso(actuel["date_heure"], actuel["duree_min"])) if actuel else "",
        "debut_reel": fiche.libelle_moment(actuel["date_heure"]) if actuel else "",
        "annonce": bool(actuel) and bool(actuel["est_tournoi"])
                   and (actuel["etat"], actuel["etat_tournoi"])
                   == ETATS_TOURNOI_VERS_CRENEAU["annonce"],
        "interne": {"colonnes": interne.COLONNES, "libelles": interne.LIBELLES,
                    "consignes": interne.CONSIGNES, "max": interne.MAX},
    }
    # Des prénoms de bénévoles : la page ne se garde pas en cache. Pas sur une page
    # rendue EN RÉPONSE À UN POST (le retour arrière y finirait en erreur brute, CR 6c).
    entetes = ({"Cache-Control": "no-store"} if request.method == "GET"
               and any(getattr(saisie, c) for c in interne.COLONNES) else None)
    return templates.TemplateResponse(request, "creneau_fiche.html", contexte,
                                      status_code=status_code, headers=entetes)


def _trop_plein(conn, actuel: dict) -> list[str]:
    """
    Les dépassements du lieu du créneau enregistré, pendant ce créneau
    (`capacite`, un seul domicile). Une information, jamais un refus.
    """
    bornes = capacite.bornes(actuel)
    if actuel["id_lieu"] is None or actuel["etat"] == "annule" or bornes is None:
        return []
    lieux = [l for l in programme.lister_liste(conn, "lieux", actifs_seulement=False)
             if l["id_lieu"] == actuel["id_lieu"]]
    voisins = [dict(r) for r in conn.execute(
        "SELECT id_lieu, date_heure, duree_min, boites, etat FROM creneaux WHERE id_lieu = ?",
        (actuel["id_lieu"],))]
    return [capacite.phrase(d) for d in capacite.depassements(voisins, lieux)
            if d.debut < bornes[1] and d.fin > bornes[0]]


def url_avec_parametres(chemin: str, request: Request, **extra: str) -> str:
    """`chemin` suivi des paramètres de la requête (redirection d'une ancienne adresse)."""
    params = {**dict(request.query_params), **extra}
    return chemin + ("?" + urlencode(params) if params else "")


def rendre_refus_ancien(request: Request, id_creneau: int | None, saisie: fiche.Saisie,
                        erreurs: dict, *, arrivee_tournoi: bool = False, retour: str = ""):
    """
    Refus d'un ANCIEN formulaire : la fiche courte, avec sa saisie et ses
    messages. Les champs que l'ancien formulaire ne connaissait pas (type,
    format, boîtes…) sont repris du créneau enregistré, pour qu'un nouvel
    envoi de la fiche ne les efface pas ; une durée en minutes devient une
    heure de fin.
    """
    base = fiche.Saisie(est_tournoi=saisie.est_tournoi)
    if id_creneau is not None:
        conn = get_connection()
        try:
            actuel = fiche.lire_creneau(conn, id_creneau)
            if actuel is not None:
                base = fiche.saisie_depuis_creneau(conn, actuel)
        finally:
            conn.close()
    for nom in ("jeu", "titre", "id_type", "format", "description", "date_heure", "fin",
                "lieu", "joueurs_max", "boites", "age", "publics",
                "inscription_en_ligne", "taille_equipe"):
        if saisie.donne(nom):
            setattr(base, nom, getattr(saisie, nom))
    if saisie.donne("date_heure") and not saisie.donne("fin"):
        base.fin = ""
        if saisie.duree_min and saisie.duree_min.strip().isdigit():
            try:
                debut = local_vers_utc_iso(fiche.lire_debut(saisie.date_heure).isoformat())
                base.fin = fiche.heure_locale(fiche.fin_iso(debut, int(saisie.duree_min)))
            except ValueError:
                pass
    if "T" in base.fin:   # fin complète de l'ancien formulaire du programme : l'heure seule
        base.fin = base.fin.split("T", 1)[1][:5]
    if saisie.par_equipes is not None and not saisie.donne("format"):
        base.format = "equipes" if saisie.par_equipes else (
            "" if base.format == "equipes" else base.format)
    return rendre_fiche(request, id_creneau=id_creneau, saisie=base, erreurs=erreurs,
                        arrivee_tournoi=arrivee_tournoi, retour=retour, status_code=400)


def _types(conn, id_type_courant):
    from app.tournoi.routes_programme import _types_pour_formulaire
    return _types_pour_formulaire(conn, id_type_courant)


def _publics(conn, coches):
    from app.tournoi.routes_programme import _publics_pour_formulaire
    return _publics_pour_formulaire(conn, coches)


def journaliser_enregistrement(request: Request, res: fiche.Resultat) -> None:
    """
    Une ligne de journal selon le genre APRÈS enregistrement (vocabulaire
    existant, aucune action neuve) : `tournoi_cree` / `programme_cree` à la
    création, `tournoi_modifie` / `programme_modifie` sinon. Un changement de
    genre se journalise comme une modification du nouveau genre.
    """
    module = "tournois" if res.est_tournoi else "programme"
    prefixe = "tournoi" if res.est_tournoi else "programme"
    action = f"{prefixe}_{'cree' if res.cree else 'modifie'}"
    journal.journaliser(request, module, action, objet=res.intitule, ref=str(res.id_creneau))


# ---------------------------------------------------------------------------
# Créer
# ---------------------------------------------------------------------------
@router.get("/creneaux/nouveau")
def nouveau(request: Request, _=Depends(exiger_jeton), tournoi: str = "", retour: str = ""):
    """Fiche vide ; `?tournoi=1` pré-coche « C'est un tournoi »."""
    programme_actif, tournois_actif = _modules()
    saisie = fiche.Saisie(est_tournoi=bool(tournoi))
    _imposer_genre(saisie, programme_actif, tournois_actif)
    return rendre_fiche(request, id_creneau=None, saisie=saisie,
                        arrivee_tournoi=bool(tournoi), retour=retour)


@router.post("/creneaux/nouveau")
def nouveau_creer(request: Request, _=Depends(exiger_jeton),
                  form: FormData = Depends(envois.formulaire)):
    saisie = saisie_depuis_formulaire(form)
    programme_actif, tournois_actif = _modules()
    _imposer_genre(saisie, programme_actif, tournois_actif)
    retour = str(form.get("retour") or "")
    arrivee = bool(form.get("arrivee_tournoi"))
    conn = get_connection()
    try:
        res = fiche.enregistrer(conn, None, saisie)
    finally:
        conn.close()
    if not res.ok:
        return rendre_fiche(request, id_creneau=None, saisie=saisie, erreurs=res.erreurs,
                            arrivee_tournoi=arrivee, retour=retour, status_code=400)
    journaliser_enregistrement(request, res)
    return RedirectResponse(_url_fiche(res.id_creneau, "cree", retour), status_code=303)


def _url_fiche(id_creneau: int, fait: str = "", retour: str = "") -> str:
    params = {k: v for k, v in (("fait", fait), ("retour", retour)) if v}
    return f"/creneaux/{id_creneau}/modifier" + ("?" + urlencode(params) if params else "")


# ---------------------------------------------------------------------------
# Modifier
# ---------------------------------------------------------------------------
def _introuvable(request: Request):
    return templates.TemplateResponse(request, "creneau_introuvable.html", {}, status_code=404)


@router.get("/creneaux/{id_creneau:int}/modifier")
def modifier(request: Request, id_creneau: int, _=Depends(exiger_jeton),
             fait: str = "", retour: str = ""):
    programme_actif, tournois_actif = _modules()
    conn = get_connection()
    try:
        actuel = fiche.lire_creneau(conn, id_creneau)
        saisie = fiche.saisie_depuis_creneau(conn, actuel) if actuel else None
    finally:
        conn.close()
    if actuel is None:
        return _introuvable(request)
    _verifier_genre(bool(actuel["est_tournoi"]), programme_actif, tournois_actif)
    return rendre_fiche(request, id_creneau=id_creneau, saisie=saisie,
                        retour=retour, fait=fait)


@router.post("/creneaux/{id_creneau:int}/modifier")
def modifier_enregistrer(request: Request, id_creneau: int, _=Depends(exiger_jeton),
                         form: FormData = Depends(envois.formulaire)):
    saisie = saisie_depuis_formulaire(form)
    retour = str(form.get("retour") or "")
    programme_actif, tournois_actif = _modules()
    conn = get_connection()
    try:
        actuel = fiche.lire_creneau(conn, id_creneau)
        if actuel is not None:
            _verifier_genre(bool(actuel["est_tournoi"]), programme_actif, tournois_actif)
            _imposer_genre(saisie, programme_actif, tournois_actif)
            res = fiche.enregistrer(conn, id_creneau, saisie)
    finally:
        conn.close()
    if actuel is None:
        return _introuvable(request)
    if not res.ok:
        if "est_tournoi" in res.erreurs:
            # Il reste un tournoi : la case le redit, et « Enregistrer » garde
            # alors les autres changements en un tap.
            saisie.est_tournoi = True
        return rendre_fiche(request, id_creneau=id_creneau, saisie=saisie,
                            erreurs=res.erreurs, retour=retour, status_code=400)
    journaliser_enregistrement(request, res)
    return RedirectResponse(_url_fiche(id_creneau, "modifie", retour), status_code=303)


# ---------------------------------------------------------------------------
# Dupliquer : un seul champ, le nouveau début ; la page se rouvre avec le
# début suivant (début de la copie + durée), pour enchaîner les séances.
# ---------------------------------------------------------------------------
def _debut_suivant(date_heure: str | None, duree_min: int | None) -> str:
    """Valeur `datetime-local` du début qui suit un créneau (début + durée), ou son début."""
    return fiche.datetime_local(fiche.fin_iso(date_heure, duree_min) or date_heure)


def _page_dupliquer(request: Request, source: dict, *, valeur_debut: str,
                    copie: dict | None = None, erreur: str = "", retour: str = "",
                    status_code: int = 200):
    conn = get_connection()
    try:
        lieu = fiche.saisie_depuis_creneau(conn, source).lieu
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "creneau_dupliquer.html",
        {"c": source, "lieu": lieu, "valeur_debut": valeur_debut, "copie": copie,
         "copie_debut": fiche.libelle_moment(copie["date_heure"]) if copie else "",
         "copie_fin": fiche.libelle_moment(
             fiche.fin_iso(copie["date_heure"], copie["duree_min"])) if copie else "",
         "erreur": erreur,
         "retour": retour if retour and _filtres(retour) else "",
         "url_programme": _url_programme(retour)},
        status_code=status_code,
    )


@router.get("/creneaux/{id_creneau:int}/dupliquer")
def dupliquer(request: Request, id_creneau: int, _=Depends(exiger_jeton),
              copie: str = "", retour: str = ""):
    programme_actif, tournois_actif = _modules()
    conn = get_connection()
    try:
        source = fiche.lire_creneau(conn, id_creneau)
        la_copie = fiche.lire_creneau(conn, int(copie)) if copie.isdigit() else None
    finally:
        conn.close()
    if source is None:
        return _introuvable(request)
    _verifier_genre(bool(source["est_tournoi"]), programme_actif, tournois_actif)
    # Une copie annoncée n'est montrée que si c'en est bien une de ce genre.
    if la_copie is not None and la_copie["est_tournoi"] != source["est_tournoi"]:
        la_copie = None
    reference = la_copie or source
    return _page_dupliquer(
        request, source, copie=la_copie, retour=retour,
        valeur_debut=_debut_suivant(reference["date_heure"], reference["duree_min"]),
    )


@router.post("/creneaux/{id_creneau:int}/dupliquer")
def dupliquer_creer(request: Request, id_creneau: int, _=Depends(exiger_jeton),
                    form: FormData = Depends(envois.formulaire)):
    debut = str(form.get("date_heure") or "")
    retour = str(form.get("retour") or "")
    programme_actif, tournois_actif = _modules()
    conn = get_connection()
    try:
        source = fiche.lire_creneau(conn, id_creneau)
    finally:
        conn.close()
    if source is None:
        return _introuvable(request)
    _verifier_genre(bool(source["est_tournoi"]), programme_actif, tournois_actif)
    debut_iso = None
    if debut.strip():
        try:
            debut_iso = local_vers_utc_iso(fiche.lire_debut(debut).isoformat())
        except ValueError:
            return _page_dupliquer(request, source, valeur_debut=debut, retour=retour,
                                   erreur=fiche.MESSAGE_DEBUT_ILLISIBLE, status_code=400)
    conn = get_connection()
    try:
        nouveau = fiche.dupliquer(conn, id_creneau, debut_iso)
    finally:
        conn.close()
    res = fiche.Resultat(id_creneau=nouveau, cree=True, est_tournoi=bool(source["est_tournoi"]),
                         intitule=source["intitule"])
    journaliser_enregistrement(request, res)
    params = {"copie": str(nouveau), **({"retour": retour} if retour else {})}
    return RedirectResponse(f"/creneaux/{id_creneau}/dupliquer?{urlencode(params)}",
                            status_code=303)


# ---------------------------------------------------------------------------
# Publier d'un coup : éléments ET tournois (lot creneaux-4c)
# ---------------------------------------------------------------------------
# Un écran à part, et non « Tout publier » étendu : la gestion du programme est
# sous la garde du seul module « programme » (injoignable s'il est désactivé) et
# ses filtres (type, lieu, état d'un élément) ne décrivent pas un tournoi.
PUBLIER = "/creneaux/publier"
MESSAGE_LISTE_CHANGEE = ("Rien n'est publié : le programme a changé depuis l'affichage. "
                         "Vérifiez la liste à jour, puis publiez.")
MESSAGE_OCCUPEE = "La base était occupée, rien n'est publié. Vous pouvez réessayer."


def premier_jour() -> date | None:
    """Le premier jour de l'événement (base de PRÊT), transmis aux services du module."""
    conn = get_pret_connection()
    try:
        valeur = lire_parametre(conn, "evenement_date")
    finally:
        conn.close()
    try:
        premier = datetime.strptime(valeur or "", "%Y-%m-%d").date()
    except ValueError:
        return None
    # Une année hors de ce que la trame sait lire (`trame.lire_jour`) ne borne rien.
    return premier if 2000 <= premier.year <= 2100 else None


def _reference() -> date:
    return trame.reference_publication(premier_jour(), datetime.now(FUSEAU_LOCAL).date())


def _page_publier(request: Request, *, message: str = "", status_code: int = 200):
    programme_actif, tournois_actif = _modules()
    reference = _reference()
    conn = get_connection()
    try:
        seances = publication.publiables(conn, reference, programme_actif=programme_actif,
                                         tournois_actif=tournois_actif)
    finally:
        conn.close()
    for s in seances:
        s["quand"] = fiche.libelle_moment(s["date_heure"])
    conn = get_pret_connection()
    try:
        reserves = [titre for module, titre, tournoi in (
                        ("programme", "Programme", 0), ("tournois", "Tournois", 1))
                    if lire_etat_module(conn, module) == "benevoles"
                    and any(s["est_tournoi"] == tournoi for s in seances)]
    finally:
        conn.close()
    q = request.query_params
    nombre = {n: int(v) if re.fullmatch(r"[0-9]{1,6}", v := q.get(n, "")) else 0
              for n in ("elements", "tournois")}
    return templates.TemplateResponse(
        request, "creneaux_publier.html",
        {"seances": seances, "elements": [s for s in seances if not s["est_tournoi"]],
         "tournois": [s for s in seances if s["est_tournoi"]],
         "reserves": reserves, "message": message,
         "fait": nombre if q.get("fait") == "1" and any(nombre.values()) else None,
         "depuis": importation.libelle_date(trame.debut_edition(reference)),
         "programme_actif": programme_actif, "tournois_actif": tournois_actif},
        status_code=status_code)


@router.get(PUBLIER)
def publier_confirmation(request: Request, _=Depends(exiger_jeton)):
    """La liste de ce qui va être publié, et le bouton qui le publie."""
    return _page_publier(request)


@router.post(PUBLIER)
def publier_action(request: Request, _=Depends(exiger_jeton),
                   form: FormData = Depends(envois.formulaire)):
    """
    Publie exactement la liste affichée (`ids`, un seul champ : pas de limite au
    nombre de champs). Liste changée ou illisible : rien n'est écrit, la liste
    à jour revient. Une ligne de journal par séance, vocabulaire existant.
    """
    texte = str(form.get("ids") or "")
    ids = [int(i) for i in texte.split(",")] \
        if re.fullmatch(r"[0-9]{1,9}(,[0-9]{1,9})*", texte) else []
    programme_actif, tournois_actif = _modules()
    conn = get_connection()
    try:
        seances = publication.publier(conn, ids, _reference(), programme_actif=programme_actif,
                                      tournois_actif=tournois_actif)
    except sqlite3.OperationalError:
        return _page_publier(request, message=MESSAGE_OCCUPEE, status_code=503)
    finally:
        conn.close()
    if seances is None:
        return _page_publier(request, message=MESSAGE_LISTE_CHANGEE, status_code=409)
    for s in seances:
        module, action, etat = (("tournois", "tournoi_etat_change", "annonce")
                                if s["est_tournoi"] else
                                ("programme", "programme_etat_change", "publie"))
        journal.journaliser(request, module, action, objet=f"{s['intitule']} → {etat}",
                            ref=str(s["id_creneau"]))
    tournois = sum(1 for s in seances if s["est_tournoi"])
    return RedirectResponse(f"{PUBLIER}?fait=1&elements={len(seances) - tournois}"
                            f"&tournois={tournois}", status_code=303)
