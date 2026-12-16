"""
Routes du module « Programme du week-end » (docs/conception-programme.md,
jalon 2) — public (grille + `.ics` + aide) et bénévole (création/édition/
gestion, derrière le jeton). La configuration des TYPES reste dans
`app/routes/admin.py` (garde mot de passe, groupe « Événement »).

CONVENTIONS (alignées sur `app/tournoi/routes.py`)
---------------------------------------------------
- Pages servies par Jinja2, gabarits `programme_*.html`.
- ÉCRITURE bénévole protégée par `Depends(exiger_jeton)` (même jeton que /pret).
- LECTURE publique : grille, `.ics`, aide.
- Connexion à la base SÉPARÉE des tournois (`data/tournoi.db`, aucune FK vers la
  base de prêt) via `app.tournoi.db.get_connection`, toujours fermée en
  try/finally. La date de l'événement (bornes de la grille) est en revanche
  stockée dans la base de PRÊT (`parametres.evenement_date`, réglée depuis
  `/admin/evenement`, déjà utilisée par la frise des tournois sur l'accueil) :
  une lecture ouvre donc en plus, ponctuellement, une connexion à cette base.

CARTE DES URL
-------------
    /programme                              grille publique (filtres jour/type/public)
    /programme/aide                         aide / mode d'emploi (publique)
    /programme/{id}                         page publique d'un élément (publique)
    /programme/{id}/agenda.ics              « Ajouter à mon agenda » (publique)
    /programme/gestion         [bénévole]  liste de travail (brouillons compris,
                                           filtres type/lieu/public/état)
    /programme/gestion/en-lot  [bénévole]  « Tout publier » / « Tout dépublier »
                                           sur la liste filtrée : confirmation
                                           (GET) + POST
    /programme/nouveau         [bénévole]  → fiche courte /creneaux/nouveau (GET
                                           redirigé, ancien POST accepté)
    /programme/{id}/editer     [bénévole]  → /creneaux/{id}/modifier (idem)
    /programme/{id}/etat       [bénévole]  transition d'état (POST)
    /programme/{id}/dupliquer  [bénévole]  ancien bouton : copie en brouillon, sans
                                           date (POST accepté) ; le bouton mène
                                           désormais à /creneaux/{id}/dupliquer
    /programme/{id}/jeux       [bénévole]  jeux du catalogue liés : recherche (GET),
                                           lier / délier (POST)
    /programme/{id}/supprimer  [bénévole]  page de confirmation (GET) + POST

NOTE : les paramètres d'id utilisent le convertisseur `:int`, ce qui évite toute
collision avec les segments littéraux (`gestion`, `nouveau`, `aide`).

Pas de route `/programme/{id}/gerer` : contrairement aux tournois (participants,
scores, rencontres), un élément de programme n'a que des champs simples — les
actions D'ÉDITION (modifier, changer d'état, dupliquer, supprimer) vivent
directement dans les lignes de la liste `/programme/gestion`, il n'y a toujours
aucun écran de GESTION dédié par élément. Il existe en revanche, depuis la
révision du 09/08/2026 (voir `docs/conception-programme.md`), une page
PUBLIQUE de LECTURE par élément (`/programme/{id}`, ci-dessus) — patron
`tournoi.routes.detail`, avec bouton `.ics` et bandeau « annulé ».
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime
from urllib.parse import parse_qs, urlencode

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response

from app import auth, journal
from app.section_tournois import ENTREES
from app.auth import exiger_jeton
from app.menu import menu_navigation
from app.db import get_connection as get_pret_connection
from app.modules import module_visible
from app.services import (
    FUSEAU_UTC,
    lister_catalogue,
    lire_nom_evenement,
    noms_titres,
    lire_parametre,
    local_vers_utc_iso,
    nom_association,
)
from app.templating import templates
from app.services import FUSEAU_LOCAL
from app.tournoi import creneaux, fiche, interne, programme, routes_creneaux, trame, vues
from app.tournoi.grille import jour_de_programme, jours_de_l_evenement
from app.tournoi.db import get_connection
from app.tournoi.models import ETATS_PROGRAMME

router = APIRouter(tags=["programme"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _int_ou_none(v: str) -> int | None:
    """Convertit une saisie en entier positif, ou None si vide/non numérique."""
    v = (v or "").strip()
    return int(v) if v.isdigit() else None


def _types_pour_formulaire(conn, id_type_courant: int | None) -> list[dict]:
    """
    Types proposés dans le <select> du formulaire : les types actifs, plus le
    type courant de l'élément édité s'il a été archivé depuis — pour ne pas le
    perdre silencieusement à l'enregistrement (même patron que les emplacements
    de rangement sur `admin_fiche.html`).
    """
    types = programme.lister_types(conn, actifs_seulement=True)
    ids_actifs = {t["id_type"] for t in types}
    if id_type_courant is not None and id_type_courant not in ids_actifs:
        archive = programme.get_type(conn, id_type_courant)
        if archive is not None:
            types = types + [archive]
    return types


def _publics_pour_formulaire(conn, coches: list[int]) -> list[dict]:
    """
    Cases « Public visé » du formulaire : les publics actifs, plus ceux déjà
    cochés sur l'élément qui ont été archivés depuis (même règle que
    `_types_pour_formulaire` : rien ne se perd à l'enregistrement). Chaque
    public porte `coche`.
    """
    publics = [p for p in programme.lister_publics(conn, actifs_seulement=False)
               if p["actif"] or p["id_public"] in coches]
    for p in publics:
        p["coche"] = p["id_public"] in coches
    return publics


def _ids(valeurs: list[str]) -> list[int]:
    """Identifiants cochés d'un groupe de cases (saisies non numériques ignorées)."""
    return [i for i in (_int_ou_none(v) for v in valeurs) if i is not None]


def _jeux_lies(refs: list[str], *, public: bool) -> list[dict]:
    """
    Jeux liés à un élément, avec leur nom lu dans la base de PRÊT (c'est la
    route qui traverse, jamais le service : invariant des trois bases).
    `public=True` masque les références dont le titre a disparu ; sinon elles
    restent, marquées `introuvable`, pour que la gestion les signale.
    """
    if not refs:
        return []
    conn_pret = get_pret_connection()
    try:
        noms = noms_titres(conn_pret, refs)
    finally:
        conn_pret.close()
    jeux = [{"reference_titre": r, "nom": noms.get(r), "introuvable": r not in noms} for r in refs]
    return [j for j in jeux if not j["introuvable"]] if public else jeux


def _reglages_evenement() -> tuple[list, str | None]:
    """
    Les deux réglages de l'événement dont ce module a besoin, en UNE seule
    ouverture de la base de PRÊT (où ils vivent tous les deux) :

    - les deux jours couverts par la grille (le jour de l'événement + le
      lendemain), déduits de `parametres.evenement_date` — liste vide si aucune
      date n'est configurée (jamais bloquant : la page l'affiche alors
      clairement plutôt qu'une grille vide sans explication) ;
    - le nom de l'événement, ou None, pour la description des `.ics`.

    Une seule fonction pour les deux : la connexion de prêt était déjà ouverte
    ici, en rouvrir une seconde juste pour le nom serait un travail en double.
    Les appelants qui n'ont besoin que des jours ignorent simplement le second
    membre.
    """
    conn = get_pret_connection()
    try:
        valeur = lire_parametre(conn, "evenement_date")
        nom = lire_nom_evenement(conn)
    finally:
        conn.close()
    return jours_de_l_evenement(valeur), nom


def _jours_evenement() -> list:
    """Raccourci : seulement les jours (voir `_reglages_evenement`)."""
    return _reglages_evenement()[0]


# ===========================================================================
# PUBLIC — grille, .ics, aide
# ===========================================================================
def _jour_valide(jour: str, jours_evenement: list) -> date | None:
    """Parse le paramètre `jour` (AAAA-MM-JJ) ; None si absent/invalide/hors fenêtre."""
    if not jour:
        return None
    try:
        valeur = datetime.strptime(jour, "%Y-%m-%d").date()
    except ValueError:
        return None
    return valeur if valeur in jours_evenement else None


@router.get("/programme")
def grille_publique(request: Request, jour: str = "", type: str = "", public: str = ""):
    """
    Le CALENDRIER du week-end : animations publiées et tournois publics, filtrable
    par jour de programme, par type et par public visé. C'est la frise de l'accueil
    (`programme.planning_fusionne`, `_frise_jour.html`), avec « En ce moment » et
    « Ensuite » en tête (`vues.maintenant`, qui ignore les filtres).
    """
    jours_evenement = _jours_evenement()
    voir_tournois = module_visible(request, "tournois")
    id_type = _int_ou_none(type)
    id_public = _int_ou_none(public)
    jour_choisi = _jour_valide(jour, jours_evenement)
    jours = [jour_choisi] if jour_choisi else jours_evenement

    conn = get_connection()
    try:
        types = programme.lister_types(conn, actifs_seulement=True)
        publics = programme.lister_publics(conn, actifs_seulement=True)
        filtre_type = next((t for t in types if t["id_type"] == id_type), None) if id_type else None
        filtre_public = (next((p for p in publics if p["id_public"] == id_public), None)
                         if id_public else None)
        # La frise de l'accueil, filtrée : tournois compris si ce visiteur les voit.
        donnees_grille = programme.planning_fusionne(
            conn, jours, avec_tournois=voir_tournois,
            id_type=filtre_type["id_type"] if filtre_type else None,
            id_public=filtre_public["id_public"] if filtre_public else None,
        ) if jours else []
        instant = datetime.now(FUSEAU_UTC)
        moment = vues.maintenant(
            vues.seances(conn, modules={"programme"} | ({"tournois"} if voir_tournois else set())),
            instant)
        rien_a_venir = message_rien_a_venir(conn, jours_evenement, instant,
                                            programme=True, tournois=voir_tournois)
    finally:
        conn.close()

    from app.tournoi.grille import label_jour

    chips = _puces_filtres(jour_choisi, filtre_type, filtre_public)
    jours_options = [{"value": j.isoformat(), "label": label_jour(j)} for j in jours_evenement]
    return templates.TemplateResponse(
        request, "programme_public.html",
        {"grille": donnees_grille, "jours_evenement": jours_evenement, "jours_options": jours_options,
         "types": types, "publics": publics, "jour": jour_choisi, "filtre_type": filtre_type,
         "filtre_public": filtre_public, "chips": chips, "filtres_actifs": bool(chips),
         "voir_tournois": voir_tournois, "moment": moment,
         "rien_a_venir": rien_a_venir,
         "lien_rendez_vous": lien_rendez_vous(request)},
    )


# Le message en tête de `/programme` et de `/grille` quand plus rien n'est à
# venir (lot agenda-3 ; la grille au lot agenda-3b), selon où l'on est par
# rapport aux jours de l'édition. Fixé une fois ; le wiki le cite.
MESSAGE_EDITION_TERMINEE = "Cette édition est terminée."
MESSAGE_RIEN_A_VENIR = "Plus rien n'est à venir au programme de cette édition."
MESSAGE_PAS_ENCORE_PUBLIE = "Le programme de cette édition n'est pas encore publié."


def message_rien_a_venir(conn: sqlite3.Connection, jours: list, instant: datetime, *,
                         programme: bool, tournois: bool) -> str | None:
    """
    Le message de tête (fragment `_programme_rien_a_venir.html`) : None s'il
    reste une séance publique à venir dans les jours de l'édition — même
    question que le menu du visiteur (`vues.seance_publique_a_venir`) — ou
    sans date d'événement (la page a alors son propre message). Partagé par
    `/programme` et `/grille` (lot agenda-3b) : l'entrée « Programme » mène
    désormais à la grille.
    """
    if not jours or vues.seance_publique_a_venir(conn, jours, instant,
                                                 programme=programme, tournois=tournois):
        return None
    return _rien_a_venir(jours, instant)


def lien_rendez_vous(request: Request) -> bool:
    """Le lien « Voir nos rendez-vous » du message suit l'entrée du menu
    (module visible pour ce visiteur, lot agenda-3b)."""
    return menu_navigation(request).montre("rendez_vous")


def _rien_a_venir(jours: list, instant: datetime) -> str:
    """La phrase qui dit pourquoi rien n'est à venir : avant, pendant ou après l'édition."""
    debut, fin = vues.fenetre_edition(jours)
    if instant >= fin:
        return MESSAGE_EDITION_TERMINEE
    if instant < debut:
        return MESSAGE_PAS_ENCORE_PUBLIE
    return MESSAGE_RIEN_A_VENIR


def _puces_filtres(jour_choisi, filtre_type, filtre_public=None) -> list[dict]:
    """Puces de retrait des filtres jour/type/public actifs (patron du catalogue)."""
    from app.tournoi.grille import label_jour

    actifs = {}
    if jour_choisi is not None:
        actifs["jour"] = (jour_choisi.isoformat(), label_jour(jour_choisi))
    if filtre_type is not None:
        actifs["type"] = (filtre_type["id_type"], filtre_type["nom"])
    if filtre_public is not None:
        actifs["public"] = (filtre_public["id_public"], filtre_public["nom"])

    puces = []
    for cle, (_, libelle) in actifs.items():
        params = {k: v for k, (v, _) in actifs.items() if k != cle}
        url = "/programme" + (f"?{urlencode(params)}" if params else "")
        puces.append({"label": libelle, "url": url})
    return puces


@router.get("/programme/{id_element:int}")
def detail(request: Request, id_element: int):
    """
    Page publique d'un élément de programme (patron `tournoi.routes.detail`).
    Un BROUILLON n'est jamais public : traité comme un identifiant inconnu
    (404), pas comme un cas particulier. Un élément ANNULÉ reste accessible,
    avec un bandeau — cohérent avec `/live`, qui l'affiche déjà barré pendant
    sa fenêtre : quelqu'un qui a le lien ou l'a mis à son agenda doit
    apprendre l'annulation, pas tomber sur une page introuvable.
    """
    conn = get_connection()
    try:
        # Ancienne adresse d'un élément, ou adresse d'un tournoi : vers la
        # bonne adresse du créneau (série créneaux), en 301.
        ailleurs = creneaux.redirection(conn, "programme", id_element)
        if ailleurs is not None:
            return RedirectResponse(ailleurs, status_code=301)
        e = programme.get_element(conn, id_element)
        if e is not None and (e["etat"] == "brouillon" or e["masque"]):
            e = None
        elem_type = programme.get_type(conn, e["id_type"]) if e and e["id_type"] else None
        publics = programme.libelle_publics(programme.publics_element(conn, id_element)) if e else None
        refs = programme.jeux_element(conn, id_element) if e else []
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "programme_detail.html",
        {"e": e, "type": elem_type, "publics": publics, "jeux": _jeux_lies(refs, public=True)},
        status_code=200 if e else 404,
    )


@router.get("/programme/aide")
def aide(request: Request):
    """Aide / mode d'emploi spécifique au module programme (publique)."""
    return templates.TemplateResponse(request, "programme_aide.html", {})


@router.get("/programme/{id_element:int}/agenda.ics")
def agenda_ics(request: Request, id_element: int):
    """
    Télécharge l'événement au format iCalendar (.ics) — « Ajouter à mon
    agenda ». Public, sans donnée personnelle. 404 si introuvable ou sans date.
    """
    # Le nom de l'événement ET celui de l'association vivent dans la base de
    # PRÊT : c'est la route qui va les chercher et les transmet, jamais le
    # service (voir `ical_element`). Le nom de l'association n'est pas un
    # réglage de l'ÉVÉNEMENT : il a son propre accesseur, pas une place dans
    # `_reglages_evenement`.
    nom = _reglages_evenement()[1]
    asso = nom_association()
    conn = get_connection()
    try:
        ailleurs = creneaux.redirection(conn, "programme", id_element, "/agenda.ics")
        if ailleurs is not None:
            return RedirectResponse(ailleurs, status_code=301)
        # Même règle que l'agenda d'un tournoi : jamais un brouillon au visiteur.
        e = programme.get_element(conn, id_element)
        cache = bool(e) and e["etat"] == "brouillon" and not auth.peut_ecrire(request)
        ics = None if cache else programme.ical_element(
            conn, id_element, nom_evenement=nom, nom_association=asso
        )
    finally:
        conn.close()
    if ics is None:
        return Response(status_code=404)
    return Response(
        content=ics,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="programme-{id_element}.ics"'},
    )


# ===========================================================================
# BÉNÉVOLE — liste de travail, création, édition, état, duplication, suppression
# ===========================================================================
# ---------------------------------------------------------------------------
# Filtres de la liste de gestion — conservés d'une action à l'autre
# ---------------------------------------------------------------------------
# Les actions de la liste (changer d'état, modifier, dupliquer, supprimer)
# reviennent sur la liste AVEC ses filtres : sur une quarantaine d'éléments,
# perdre le tri à chaque geste rendrait les filtres inutiles. Les filtres
# voyagent dans un champ caché `retour` (chaîne de requête), relu par
# `_filtres_depuis_retour` qui n'en garde que les clés connues : aucune
# redirection ne peut donc être détournée vers une autre adresse.
LIBELLES_ETAT = {"brouillon": "Brouillon", "publie": "Publié", "annule": "Annulé"}


def _filtres_gestion(type: str = "", lieu: str = "", etat: str = "", public: str = "") -> dict:
    """Filtres valides de la liste de gestion (clés absentes quand inactifs)."""
    filtres = {}
    if _int_ou_none(type) is not None:
        filtres["type"] = str(_int_ou_none(type))
    if _int_ou_none(public) is not None:
        filtres["public"] = str(_int_ou_none(public))
    if (lieu or "").strip():
        filtres["lieu"] = lieu.strip()
    if etat in ETATS_PROGRAMME:
        filtres["etat"] = etat
    return filtres


def _filtres_depuis_retour(retour: str) -> dict:
    """Relit le champ caché `retour` ; tout ce qui n'est pas un filtre connu est ignoré."""
    valeurs = parse_qs(retour or "")
    return _filtres_gestion(
        type=(valeurs.get("type") or [""])[0],
        lieu=(valeurs.get("lieu") or [""])[0],
        etat=(valeurs.get("etat") or [""])[0],
        public=(valeurs.get("public") or [""])[0],
    )


def _url_gestion(filtres: dict, **extra) -> str:
    """URL de la liste de gestion, filtres (et éventuel compte rendu) compris."""
    params = {**filtres, **extra}
    return "/programme/gestion" + ("?" + urlencode(params) if params else "")


def _elements_filtres(conn, filtres: dict) -> list[dict]:
    return programme.lister_elements(
        conn, inclure_brouillons=True,
        id_type=_int_ou_none(filtres.get("type", "")),
        lieu=filtres.get("lieu"), etat=filtres.get("etat"),
        id_public=_int_ou_none(filtres.get("public", "")),
    )


@router.get("/programme/gestion")
def gestion(request: Request, _=Depends(exiger_jeton),
            type: str = "", lieu: str = "", etat: str = "", public: str = "",
            fait: str = "", nb: str = "", annule: str = ""):
    """
    Liste de travail (brouillons compris) : toutes les actions y sont
    regroupées. Filtrable par type, lieu et état ; « Tout publier » et « Tout
    dépublier » portent sur la liste telle qu'elle est filtrée.
    """
    filtres = _filtres_gestion(type, lieu, etat, public)
    conn = get_connection()
    try:
        elements = _elements_filtres(conn, filtres)
        publics = programme.lister_publics(conn, actifs_seulement=False)
        jeux_par_element = programme.jeux_par_element(conn)
        total = len(programme.lister_elements(conn, inclure_brouillons=True))
        types = programme.lister_types(conn, actifs_seulement=False)
        lieux = programme.lieux_distincts(conn)
        # Portes (lot creneaux-7) : cette liste est derrière le jeton.
        internes = interne.lire_plusieurs(conn, [e["id_element"] for e in elements])
    finally:
        conn.close()
    types_par_id = {t["id_type"]: t for t in types}
    # Liens vers un jeu qui n'existe plus au catalogue : signalés sur la ligne.
    refs = [r for liste in jeux_par_element.values() for r in liste]
    if refs:
        conn_pret = get_pret_connection()
        try:
            connus = noms_titres(conn_pret, refs)
        finally:
            conn_pret.close()
        for e in elements:
            e["jeux_introuvables"] = sum(
                1 for r in jeux_par_element.get(e["id_element"], []) if r not in connus)

    # Puces de retrait : chacune ramène la liste sans CE filtre (patron du catalogue).
    puces = []
    if "type" in filtres:
        t = types_par_id.get(int(filtres["type"]))
        libelle = ((t["icone"] + " ") if t and t["icone"] else "") + (t["nom"] if t else "Type inconnu")
        puces.append({"label": libelle, "url": _url_gestion({k: v for k, v in filtres.items() if k != "type"})})
    if "lieu" in filtres:
        puces.append({"label": filtres["lieu"], "url": _url_gestion({k: v for k, v in filtres.items() if k != "lieu"})})
    if "public" in filtres:
        pu = next((p for p in publics if p["id_public"] == int(filtres["public"])), None)
        puces.append({"label": pu["nom"] if pu else "Public inconnu",
                      "url": _url_gestion({k: v for k, v in filtres.items() if k != "public"})})
    if "etat" in filtres:
        puces.append({"label": LIBELLES_ETAT[filtres["etat"]], "url": _url_gestion({k: v for k, v in filtres.items() if k != "etat"})})

    compte_rendu = None
    if fait in programme.SOURCES_EN_LOT and nb.isdigit():
        n = int(nb)
        verbe = "publié" if fait == "publie" else "repassé en brouillon"
        compte_rendu = f"{n} élément{'s' if n > 1 else ''} {verbe}{'s' if n > 1 else ''}."

    # Après « Annuler » (série admin, lot 13 : geste immédiat, réversible) :
    # le message dit comment rétablir. Seulement si l'élément est bien annulé.
    annule_id = _int_ou_none(annule)
    element_annule = next((e for e in elements if e["id_element"] == annule_id
                           and e["etat"] == "annule"), None)

    brouillons = [e for e in elements if e["etat"] == "brouillon"]
    publiables = [e for e in brouillons if _publiable_en_lot(e)]
    return templates.TemplateResponse(
        request, "programme_gestion.html",
        {"elements": elements, "types_par_id": types_par_id, "types": types,
         "lieux": lieux, "publics": publics, "libelles_etat": LIBELLES_ETAT,
         "transitions": programme.TRANSITIONS_PROGRAMME,
         "filtres": filtres, "puces": puces, "total": total,
         "retour": urlencode(filtres),
         "nb_brouillons": len(publiables),
         "nb_anciens": len(brouillons) - len(publiables),
         "nb_publies": sum(1 for e in elements if e["etat"] == "publie"),
         "compte_rendu": compte_rendu,
         "element_annule": element_annule,
         "titre_page": ENTREES["programme"].libelle,
         "internes": internes, "libelles_internes": interne.LIBELLES},
        headers={"Cache-Control": "no-store"} if internes else None,
    )


def _publiable_en_lot(e: dict) -> bool:
    """
    « Tout publier » se limite à l'édition en cours, comme « Publier le programme » :
    un vieux brouillon oublié ne devient pas public par accident. Il se publie seul.
    """
    jours = _jours_evenement()
    reference = trame.reference_publication(jours[0] if jours else None,
                                            jour_de_programme(datetime.now(FUSEAU_LOCAL)))
    return trame.en_cours(e["date_heure"], reference)


def _page_en_lot(request: Request, vers: str, filtres: dict, *, erreur: str | None = None):
    """Page de confirmation d'un changement d'état groupé (liste recalculée)."""
    source = programme.SOURCES_EN_LOT[vers]
    conn = get_connection()
    try:
        concernes = [e for e in _elements_filtres(conn, filtres) if e["etat"] == source
                     and (vers != "publie" or _publiable_en_lot(e))]
    finally:
        conn.close()
    if not concernes:
        return RedirectResponse(_url_gestion(filtres), status_code=303)
    return templates.TemplateResponse(
        request, "programme_en_lot.html",
        {"vers": vers, "concernes": concernes, "filtres": filtres,
         "retour": urlencode(filtres), "url_gestion": _url_gestion(filtres),
         "erreur": erreur},
        status_code=503 if erreur else 200,
    )


@router.get("/programme/gestion/en-lot")
def en_lot_confirmation(request: Request, _=Depends(exiger_jeton), vers: str = "",
                        type: str = "", lieu: str = "", etat: str = "", public: str = ""):
    """
    Confirmation de « Tout publier » (`vers=publie` : les brouillons affichés)
    ou de « Tout dépublier » (`vers=brouillon` : les publiés affichés). Les
    éléments annulés ne sont jamais concernés (`programme.SOURCES_EN_LOT`).
    """
    filtres = _filtres_gestion(type, lieu, etat, public)
    if vers not in programme.SOURCES_EN_LOT:
        return RedirectResponse(_url_gestion(filtres), status_code=303)
    return _page_en_lot(request, vers, filtres)


@router.post("/programme/gestion/en-lot")
def en_lot_action(request: Request, _=Depends(exiger_jeton), vers: str = Form(""),
                  ids: list[int] = Form([]), retour: str = Form("")):
    """
    Applique le changement groupé aux éléments CONFIRMÉS (les identifiants de
    la page de confirmation : ce qui change est ce qui a été montré, même si
    quelqu'un a ajouté un brouillon entre-temps). Tout ou rien ; un verrou
    trop long donne un message et un bouton pour réessayer, jamais une erreur
    brute.
    """
    filtres = _filtres_depuis_retour(retour)
    if vers not in programme.SOURCES_EN_LOT:
        return RedirectResponse(_url_gestion(filtres), status_code=303)
    conn = get_connection()
    try:
        if vers == "publie":
            elements = (programme.get_element(conn, i) for i in ids)
            ids = [e["id_element"] for e in elements if e and _publiable_en_lot(e)]
        changes = programme.changer_etat_en_lot(conn, ids, vers)
    except sqlite3.OperationalError:
        return _page_en_lot(
            request, vers, filtres,
            erreur="La base était occupée, rien n'a été changé. Vous pouvez réessayer.",
        )
    finally:
        conn.close()
    # Une ligne par élément, avec l'action déjà connue du vocabulaire fermé :
    # le journal permet toujours de retrouver qui a publié quoi.
    for e in changes:
        journal.journaliser(
            request, "programme", "programme_etat_change",
            objet=f"{e['intitule']} → {vers}", ref=str(e["id_element"]),
        )
    return RedirectResponse(_url_gestion(filtres, fait=vers, nb=str(len(changes))), status_code=303)


# Création et modification passent par la FICHE COURTE d'un créneau depuis le
# lot creneaux-3 (`routes_creneaux.py`). Les anciennes adresses restent :
# - GET : redirection (303) vers la fiche, paramètres (`retour`) compris ;
# - POST : acceptés (un formulaire ouvert pendant une mise à jour ne perd pas
#   sa saisie), par le même code d'enregistrement que la fiche
#   (`fiche.enregistrer`), avec leurs seuls champs et leurs réponses d'avant.
# À retirer dans une version ultérieure.
def _saisie_ancien_formulaire(intitule, description, id_type, date_heure, heure_fin,
                              lieu, publics, jauge) -> fiche.Saisie:
    """Les champs de l'ancien formulaire du programme, traduits en saisie de fiche.

    L'intitulé va dans « Titre » : un élément d'avant n'a pas de jeu (règle du
    jeu et du titre, `creneaux.intitule_et_jeu`).
    """
    return fiche.Saisie(
        titre=intitule, description=description, id_type=id_type, date_heure=date_heure,
        fin=heure_fin, lieu=lieu, publics=list(publics), joueurs_max=jauge,
        fournis=frozenset({"titre", "description", "id_type", "date_heure", "fin",
                           "lieu", "publics", "joueurs_max"}),
    )


@router.get("/programme/nouveau")
def nouveau_formulaire(request: Request, _=Depends(exiger_jeton)):
    """Ancienne adresse : la fiche courte, case « C'est un tournoi » décochée."""
    return RedirectResponse(routes_creneaux.url_avec_parametres("/creneaux/nouveau", request),
                            status_code=303)


@router.post("/programme/nouveau")
def nouveau_creer(
    request: Request,
    _=Depends(exiger_jeton),
    intitule: str = Form(""),
    description: str = Form(""),
    id_type: str = Form(""),
    date_heure: str = Form(""),
    heure_fin: str = Form(""),
    lieu: str = Form(""),
    publics: list[str] = Form([]),
    jauge: str = Form(""),
):
    """Ancien formulaire : crée l'élément (brouillon) puis ouvre la liste de gestion, comme avant."""
    saisie = _saisie_ancien_formulaire(intitule, description, id_type, date_heure,
                                       heure_fin, lieu, publics, jauge)
    conn = get_connection()
    try:
        res = fiche.enregistrer(conn, None, saisie, genre_attendu=False)
    finally:
        conn.close()
    if not res.ok:
        return routes_creneaux.rendre_refus_ancien(request, None, saisie, res.erreurs)
    routes_creneaux.journaliser_enregistrement(request, res)
    return RedirectResponse("/programme/gestion", status_code=303)


@router.get("/programme/{id_element:int}/editer")
def editer_formulaire(request: Request, id_element: int, _=Depends(exiger_jeton)):
    """Ancienne adresse : la fiche courte du créneau (filtres de la gestion compris)."""
    return RedirectResponse(routes_creneaux.url_avec_parametres(
        f"/creneaux/{id_element}/modifier", request), status_code=303)


@router.post("/programme/{id_element:int}/editer")
def editer_action(
    request: Request,
    id_element: int,
    _=Depends(exiger_jeton),
    intitule: str = Form(""),
    description: str = Form(""),
    id_type: str = Form(""),
    date_heure: str = Form(""),
    heure_fin: str = Form(""),
    lieu: str = Form(""),
    publics: list[str] = Form([]),
    jauge: str = Form(""),
    retour: str = Form(""),
):
    """
    Ancien formulaire : applique les modifications puis revient à la liste de
    gestion (filtres compris), comme avant. Un identifiant qui n'est pas
    celui d'un élément ne modifie rien (lot creneaux-2, arbitrage 5).
    """
    filtres = _filtres_depuis_retour(retour)
    saisie = _saisie_ancien_formulaire(intitule, description, id_type, date_heure,
                                       heure_fin, lieu, publics, jauge)
    conn = get_connection()
    try:
        res = fiche.enregistrer(conn, id_element, saisie, genre_attendu=False)
    finally:
        conn.close()
    if res.erreurs:
        return routes_creneaux.rendre_refus_ancien(request, id_element, saisie, res.erreurs,
                                                   retour=urlencode(filtres))
    if res.ok:
        routes_creneaux.journaliser_enregistrement(request, res)
    return RedirectResponse(_url_gestion(filtres), status_code=303)


@router.post("/programme/{id_element:int}/etat")
def changer_etat_action(request: Request, id_element: int,
                        _=Depends(exiger_jeton), etat: str = Form(""),
                        retour: str = Form("")):
    """
    Effectue une transition d'état (publier / dépublier / annuler / réinstaurer).

    Tous immédiats, sans confirmation (série admin, lot 13 : le `confirm()`
    d'« Annuler » est retiré) : chaque transition se défait par une autre. Après
    une annulation, la liste dit comment rétablir (`annule=<id>`).
    """
    conn = get_connection()
    try:
        e = programme.get_element(conn, id_element)
        res = programme.changer_etat(conn, id_element, etat.strip())
    finally:
        conn.close()
    journal.journaliser(
        request, "programme", "programme_etat_change",
        objet=f"{e['intitule']} → {etat.strip()}" if e else etat.strip(),
        ref=str(id_element), ok=bool(res), detail=None if res else "transition_refusee",
    )
    extra = {"annule": str(id_element)} if res and etat.strip() == "annule" else {}
    suite = _url_gestion(_filtres_depuis_retour(retour), **extra)
    return RedirectResponse(suite, status_code=303)


@router.post("/programme/{id_element:int}/dupliquer")
def dupliquer_action(request: Request, id_element: int, _=Depends(exiger_jeton),
                     retour: str = Form("")):
    """
    Duplique l'élément en un clic : la copie repart en BROUILLON, SANS date
    (contrairement à la duplication d'un tournoi, qui demande le nouvel horaire
    dans un formulaire dédié) — on ouvre directement son édition pour fixer le
    nouvel horaire, un atelier se rejouant souvent à une heure différente de
    l'original.
    """
    conn = get_connection()
    try:
        e = programme.get_element(conn, id_element)
        # Même duplication que la fiche courte (`fiche.dupliquer`), sans date.
        nouveau = fiche.dupliquer(conn, id_element, None) if e else None
    finally:
        conn.close()
    filtres = _filtres_depuis_retour(retour)
    if nouveau is None:
        return RedirectResponse(_url_gestion(filtres), status_code=303)
    journal.journaliser(
        request, "programme", "programme_cree",
        objet=e["intitule"] if e else None, ref=str(nouveau),
    )
    suite = f"?{urlencode({'retour': urlencode(filtres)})}" if filtres else ""
    return RedirectResponse(f"/programme/{nouveau}/editer{suite}", status_code=303)


# ---------------------------------------------------------------------------
# Jeux liés — page à part plutôt que champ du formulaire : chercher parmi
# ~700 jeux demande un aller-retour (sans JavaScript), qui viderait sinon le
# formulaire en cours de saisie. Chaque geste revient sur cette page, avec la
# recherche en cours : on lie trois jeux d'une même recherche sans la retaper.
# ---------------------------------------------------------------------------
NB_RESULTATS_JEUX = 20


def _url_jeux(id_element: int, q: str = "", retour: str = "", **extra) -> str:
    params = {k: v for k, v in {"q": q.strip(), "retour": retour, **extra}.items() if v}
    return f"/programme/{id_element}/jeux" + ("?" + urlencode(params) if params else "")


def _suggestions(conn_pret, jeu: str | None, exclus: list[str]) -> tuple[str, list[dict]]:
    """
    Titres du catalogue dont le nom ressemble au texte « Jeu » d'une séance sans jeu
    lié (lot creneaux-8) : le texte entier, sinon son mot le plus long (4 lettres au
    moins). Proposés, JAMAIS liés d'office. `(texte cherché, titres)`.
    """
    texte = " ".join((jeu or "").split())
    essais = [texte] + sorted((m for m in texte.split() if len(m) >= 4), key=len, reverse=True)[:1]
    for essai in essais:
        if not essai:
            continue
        trouves = [t for t in lister_catalogue(conn_pret, q=essai) if t["reference_titre"] not in exclus]
        if trouves:
            return essai, trouves[:NB_RESULTATS_JEUX]
    return texte, []


def rendre_jeux(request: Request, *, id_creneau: int, intitule: str, jeu: str | None,
                base: str, q: str, msg: str, retour_qs: str, url_retour: str,
                libelle_retour: str, url_gestion: str | None, est_tournoi: bool):
    """
    La page des jeux liés d'une séance, tournoi ou animation (même table, même écran ;
    lot creneaux-8). `base` : le préfixe des formulaires (`/programme/<id>` ou
    `/tournoi/<id>`). Sans jeu lié ni recherche, elle propose les titres au nom proche
    du texte « Jeu ». Elle montre aussi la préparation de la sortie des boîtes.
    """
    from app.routes import preparer

    conn = get_connection()
    try:
        refs = programme.jeux_element(conn, id_creneau)
    finally:
        conn.close()
    q = q.strip()
    resultats, trop, suggestion = [], False, None
    conn_pret = get_pret_connection()
    try:
        if q:
            trouves = [t for t in lister_catalogue(conn_pret, q=q) if t["reference_titre"] not in refs]
            resultats, trop = trouves[:NB_RESULTATS_JEUX], len(trouves) > NB_RESULTATS_JEUX
        elif not refs and jeu:
            suggestion, resultats = _suggestions(conn_pret, jeu, refs)
    finally:
        conn_pret.close()
    return templates.TemplateResponse(
        request, "programme_jeux.html",
        {"base": base, "intitule": intitule, "est_tournoi": est_tournoi,
         "jeux": _jeux_lies(refs, public=False), "q": q, "resultats": resultats,
         "suggestion": suggestion, "trop": trop, "message": msg or None, "retour": retour_qs,
         "url_retour": url_retour, "libelle_retour": libelle_retour, "url_gestion": url_gestion,
         "prep": preparer.bloc_gestion(id_creneau)},
    )


def lier_par_route(request: Request, id_creneau: int, reference_titre: str, *,
                   module: str, action: str, intitule: str | None) -> tuple[bool, str | None]:
    """
    Lie un titre VÉRIFIÉ dans la base de prêt (la route traverse, jamais le service).
    `(lié, nom)` ; nom None : le titre n'est plus au catalogue, rien n'est lié.
    """
    ref = reference_titre.strip()
    conn_pret = get_pret_connection()
    try:
        nom = noms_titres(conn_pret, [ref]).get(ref)
    finally:
        conn_pret.close()
    if nom is None:
        return False, None
    conn = get_connection()
    try:
        ok = programme.lier_jeu(conn, id_creneau, ref)
    finally:
        conn.close()
    if ok:
        journal.journaliser(request, module, action, objet=f"{intitule} : jeu lié, {nom}",
                            ref=str(id_creneau))
    return ok, nom


def delier_par_route(request: Request, id_creneau: int, reference_titre: str, *,
                     module: str, action: str, intitule: str | None) -> bool:
    """Retire un jeu de la séance (y compris un jeu qui n'existe plus au catalogue)."""
    conn = get_connection()
    try:
        ok = programme.delier_jeu(conn, id_creneau, reference_titre.strip())
    finally:
        conn.close()
    if ok:
        journal.journaliser(request, module, action,
                            objet=f"{intitule} : jeu retiré, {reference_titre.strip()}",
                            ref=str(id_creneau))
    return ok


@router.get("/programme/{id_element:int}/jeux")
def jeux_page(request: Request, id_element: int, _=Depends(exiger_jeton),
              q: str = "", retour: str = "", msg: str = ""):
    """Jeux liés à l'élément, et recherche dans le catalogue pour en lier d'autres."""
    filtres = _filtres_depuis_retour(retour)
    conn = get_connection()
    try:
        e = programme.get_element(conn, id_element)
        jeu = conn.execute("SELECT jeu FROM creneaux WHERE id_creneau = ?",
                           (id_element,)).fetchone() if e else None
    finally:
        conn.close()
    if e is None:
        return RedirectResponse(_url_gestion(filtres), status_code=303)
    retour_qs = urlencode(filtres)
    return rendre_jeux(
        request, id_creneau=id_element, intitule=e["intitule"], jeu=jeu[0] if jeu else None,
        base=f"/programme/{id_element}", q=q, msg=msg, retour_qs=retour_qs,
        url_retour=f"/programme/{id_element}/editer"
                   + (f"?{urlencode({'retour': retour_qs})}" if retour_qs else ""),
        libelle_retour="← Retour à l'élément", url_gestion=_url_gestion(filtres),
        est_tournoi=False)


@router.post("/programme/{id_element:int}/jeux/lier")
def jeux_lier(request: Request, id_element: int, _=Depends(exiger_jeton),
              reference_titre: str = Form(""), q: str = Form(""), retour: str = Form("")):
    """Lie un jeu du catalogue (vérifié dans la base de prêt) puis revient à la page."""
    conn = get_connection()
    try:
        e = programme.get_element(conn, id_element)
    finally:
        conn.close()
    if e is None:
        return RedirectResponse("/programme/gestion", status_code=303)
    ok, nom = lier_par_route(request, id_element, reference_titre, module="programme",
                             action="programme_modifie", intitule=e["intitule"])
    if nom is None:
        return RedirectResponse(_url_jeux(
            id_element, q, retour, msg="Ce jeu n'est plus au catalogue : rien n'a été lié."),
            status_code=303)
    return RedirectResponse(_url_jeux(
        id_element, q, retour, msg=f"« {nom} » lié." if ok else f"« {nom} » était déjà lié."),
        status_code=303)


@router.post("/programme/{id_element:int}/jeux/delier")
def jeux_delier(request: Request, id_element: int, _=Depends(exiger_jeton),
                reference_titre: str = Form(""), q: str = Form(""), retour: str = Form("")):
    """Retire un jeu de l'élément (y compris un jeu qui n'existe plus au catalogue)."""
    conn = get_connection()
    try:
        e = programme.get_element(conn, id_element)
    finally:
        conn.close()
    if e is None:
        return RedirectResponse("/programme/gestion", status_code=303)
    ok = delier_par_route(request, id_element, reference_titre, module="programme",
                          action="programme_modifie", intitule=e["intitule"])
    return RedirectResponse(_url_jeux(id_element, q, retour, msg="Jeu retiré." if ok else None),
                            status_code=303)


@router.get("/programme/{id_element:int}/supprimer")
def supprimer_confirmation(request: Request, id_element: int, _=Depends(exiger_jeton),
                           retour: str = ""):
    """Page de confirmation de suppression (1re des deux confirmations)."""
    filtres = _filtres_depuis_retour(retour)
    conn = get_connection()
    try:
        e = programme.get_element(conn, id_element)
    finally:
        conn.close()
    if e is None:
        return RedirectResponse(_url_gestion(filtres), status_code=303)
    return templates.TemplateResponse(
        request, "programme_supprimer.html",
        {"e": e, "retour": urlencode(filtres), "url_gestion": _url_gestion(filtres)},
    )


@router.post("/programme/{id_element:int}/supprimer")
def supprimer_action(request: Request, id_element: int,
                     _=Depends(exiger_jeton), confirmation: str = Form(""),
                     retour: str = Form("")):
    """Supprime définitivement l'élément (2de confirmation : la case doit être cochée)."""
    filtres = _filtres_depuis_retour(retour)
    if confirmation != "oui":
        suite = f"?{urlencode({'retour': urlencode(filtres)})}" if filtres else ""
        return RedirectResponse(f"/programme/{id_element}/supprimer{suite}", status_code=303)
    conn = get_connection()
    try:
        e = programme.get_element(conn, id_element)
        programme.supprimer_element(conn, id_element)
    finally:
        conn.close()
    journal.journaliser(
        request, "programme", "programme_supprime",
        objet=e["intitule"] if e else None, ref=str(id_element),
    )
    return RedirectResponse(_url_gestion(filtres), status_code=303)
