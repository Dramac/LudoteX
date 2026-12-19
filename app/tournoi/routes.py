"""
Routes du module « Tournois » — public (lecture + inscription) et bénévole
(création/édition/gestion, derrière le jeton).

CONVENTIONS (alignées sur le reste de l'app)
--------------------------------------------
- Pages servies par Jinja2 (`app.templating.templates`), gabarits `tournoi_*.html`.
- ÉCRITURE bénévole protégée par `Depends(exiger_jeton)` (même jeton que /pret).
- LECTURE publique : liste, page de suivi, inscription, désinscription.
- Connexion à la base SÉPARÉE des tournois via `app.tournoi.db.get_connection`,
  toujours ouverte/fermée dans un try/finally.

CARTE DES URL
-------------
    /tournois                              liste publique
    /tournoi/nouveau            [bénévole] → fiche courte /creneaux/nouveau?tournoi=1
                                           (GET redirigé, ancien POST accepté)
    /tournoi/desinscription                désinscription par code (?code=…)
    /tournoi/{id}                          page publique (suivi + inscription)
    /tournoi/{id}/inscription              formulaire + POST d'inscription
    /tournoi/{id}/gerer         [bénévole] tableau de gestion
    /tournoi/{id}/editer        [bénévole] → /creneaux/{id}/modifier (GET redirigé,
                                           ancien POST accepté)
    /tournoi/{id}/dupliquer     [bénévole] → /creneaux/{id}/dupliquer (idem)
    /tournoi/{id}/annuler       [bénévole] page de confirmation (GET) + POST
    /tournoi/{id}/retablir      [bénévole] défait l'annulation (POST)
    /tournoi/{id}/gagnant       [bénévole] dans `routes_gagnant.py`, avec /palmares
    /tournoi/{id}/etat          [bénévole] transition d'état (POST)
    /tournoi/{id}/inscrits…     [bénévole] dans `routes_inscrits.py`, avec les anciens
                                           POST /tournoi/{id}/participant…
    /tournoi/{id}/supprimer     [bénévole] page de confirmation (GET) + POST

NOTE : les paramètres d'id utilisent le convertisseur `:int`, ce qui évite toute
collision avec les segments littéraux (`nouveau`, `desinscription`).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response
from starlette.datastructures import FormData

from app import auth, envois, journal, organisation
from app.auth import exiger_jeton
from app.services import (
    inscription_tournoi_reservee,
    local_vers_utc_iso,
    nom_association,
    nom_evenement,
    pluriel,
)
from app.templating import templates
from app.routes import preparer
from app.tournoi import creneaux, fiche, gagnant, interne, programme, routes_creneaux, services
from app.tournoi import routes_programme
from app.tournoi.db import get_connection

router = APIRouter(tags=["tournoi"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _int_ou_none(v: str) -> int | None:
    """Convertit une saisie en entier positif, ou None si vide/non numérique."""
    v = (v or "").strip()
    return int(v) if v.isdigit() else None


def _inscription_au_comptoir(request: Request) -> bool:
    """
    True quand la personne qui consulte ne peut PAS s'inscrire elle-même :
    le bureau a réservé les inscriptions aux bénévoles (réglage global de
    /admin/evenement) et cette requête n'est pas celle d'un bénévole.

    Un bénévole ou un administrateur garde le formulaire : c'est lui qui
    inscrit les gens au comptoir. Pour tous les autres, la page du tournoi
    reste entière — horaire, lieu, places, classement, ajout à l'agenda —,
    seul le bouton « S'inscrire » cède la place à une phrase d'orientation.

    Le réglage vit dans la base de PRÊT : c'est la route qui le lit, jamais un
    service du module tournois (indépendance des trois bases).
    """
    return inscription_tournoi_reservee() and not auth.peut_ecrire(request)


def _cache_au_visiteur(request: Request, t: dict | None) -> bool:
    """
    Un brouillon, annulé ou non, n'est pas public : le visiteur reçoit « introuvable »
    (page, formulaire d'inscription, agenda), comme pour une animation.
    """
    return (t is not None and (t["etat"] == "brouillon" or bool(t["masque"]))
            and not auth.peut_ecrire(request))


def _membres_du_formulaire(form) -> list[str]:
    """
    Extrait les pseudos membres d'une équipe depuis les champs `membre_<n>`
    (ordonnés par n). Les valeurs vides sont ignorées.
    """
    membres = []
    for cle in sorted((c for c in form.keys() if c.startswith("membre_")),
                      key=lambda c: int(c.removeprefix("membre_"))
                      if c.removeprefix("membre_").isdigit() else 0):
        valeur = str(form.get(cle) or "").strip()
        if valeur:
            membres.append(valeur)
    return membres


def _parser_manches(form) -> dict[int, tuple[int | None, int | None]]:
    """
    Extrait les manches gagnées (mode BO3) d'un formulaire : champs `ma_<id>`
    (manches A) et `mb_<id>` (manches B). Renvoie {id_rencontre: (a, b)}.
    """
    paires: dict[int, list] = {}
    for cle, valeur in form.items():
        for prefixe, index in (("ma_", 0), ("mb_", 1)):
            if cle.startswith(prefixe):
                try:
                    rid = int(cle.removeprefix(prefixe))
                except ValueError:
                    continue
                paires.setdefault(rid, [None, None])[index] = _int_ou_none(str(valeur))
    return {rid: (v[0], v[1]) for rid, v in paires.items()}


def _refus_annule(id_tournoi: int) -> RedirectResponse:
    """
    Écriture refusée parce que le tournoi est annulé : la gestion le dit, et porte
    le bouton « Rétablir le tournoi » (règle « ne jamais bloquer »).
    """
    return RedirectResponse(f"/tournoi/{id_tournoi}/gerer?refus=annule", status_code=303)


def _refus_autre_mode(request: Request, conn, t: dict, modes: tuple[str, ...],
                      action: str) -> RedirectResponse | None:
    """
    None si le tournoi se joue dans l'un de ces `modes`. Sinon le refus, AVANT
    toute écriture (« Rétablir et enregistrer » compris) : l'écran d'un autre mode
    n'a pas de sens pour lui, et l'afficher tombait en erreur 500.
    """
    if t["mode_scoring"] in modes:
        return None
    annule = services.est_annule(conn, t["id_tournoi"])
    journal.journaliser(request, "tournois", action, objet=t["nom"],
                        ref=str(t["id_tournoi"]), ok=False,
                        detail="annule" if annule else "mode")
    if annule:
        return _refus_annule(t["id_tournoi"])
    return RedirectResponse(f"/tournoi/{t['id_tournoi']}/gerer?refus=autre_mode",
                            status_code=303)


def _retablir_pour_enregistrer(request: Request, conn, t: dict, form) -> None:
    """
    « Rétablir le tournoi et enregistrer » : le bouton d'une saisie de scores refusée
    parce qu'un autre bénévole venait d'annuler. Seulement pour un tournoi LANCÉ ou
    terminé : sur un autre, il n'y a pas de score à saisir, et le publier en passant
    serait un effet de bord.
    """
    if not form.get("retablir"):
        return
    if services.etat_retabli(conn, t["id_tournoi"]) not in ("lance", "termine"):
        return
    etat = services.retablir_tournoi(conn, t["id_tournoi"])
    if etat:
        _journaliser_etat(request, t, etat)


def _journaliser_etat(request: Request, t: dict, etat: str) -> None:
    """Jamais un pseudo : le tournoi et l'état où il arrive."""
    journal.journaliser(request, "tournois", "tournoi_etat_change",
                        objet=f"{t['nom']} → {etat}", ref=str(t["id_tournoi"]))


# ===========================================================================
# PUBLIC — liste, page de suivi, inscription, désinscription
# ===========================================================================
@router.get("/tournois")
def liste(request: Request):
    """
    Liste des tournois. Le public ne voit pas les brouillons ; un bénévole
    connecté les voit (pour les gérer), le bureau et l'administrateur aussi,
    même sans jeton sur l'appareil : `peut_ecrire`, la règle que le gabarit
    applique déjà à ses liens de gestion (`est_benevole`).
    """
    benevole = auth.peut_ecrire(request)
    conn = get_connection()
    try:
        tournois = services.lister_tournois(conn, inclure_brouillons=benevole)
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "tournoi_liste.html", {"tournois": tournois, "message": None}
    )


def _jour_du_programme():
    from datetime import datetime

    from app.services import FUSEAU_LOCAL

    return services.jour_de_programme(datetime.now(FUSEAU_LOCAL))


@router.get("/tournoi/ouvrir-aujourdhui")
def ouvrir_aujourdhui_confirmation(request: Request, _=Depends(exiger_jeton)):
    """
    Confirmation d'« Ouvrir tous les tournois du jour » (série admin, lot 13, à la
    place du `confirm()`) : la page LISTE les tournois concernés, sans rien écrire
    ni journaliser. Le bouton envoie leurs identifiants : ce qui s'ouvre est ce
    qui a été montré (patron de « Tout publier » du programme).
    """
    conn = get_connection()
    try:
        concernes = services.tournois_a_ouvrir_du_jour(conn, _jour_du_programme())
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "tournoi_ouvrir_jour.html", {"concernes": concernes},
    )


@router.post("/tournoi/ouvrir-aujourdhui")
def ouvrir_aujourdhui(request: Request, _=Depends(exiger_jeton), ids: list[int] = Form([])):
    """
    Ouvre d'un coup les inscriptions des tournois du jour MONTRÉS sur la page de
    confirmation (`ids`). Un envoi sans identifiant (l'ancien bouton direct, une
    page restée ouverte d'avant la mise à jour) n'ouvre rien et ramène à la page
    de confirmation : rien d'écrit, rien de journalisé.
    """
    if not ids:
        return RedirectResponse("/tournoi/ouvrir-aujourdhui", status_code=303)
    conn = get_connection()
    try:
        n = services.ouvrir_tournois_du_jour(conn, _jour_du_programme(), ids=ids)
        tournois = services.lister_tournois(conn, inclure_brouillons=True)
    finally:
        conn.close()
    message = (("succes", f"{n} tournoi(s) ouvert(s) aux inscriptions.") if n
               else ("attention", "Aucun tournoi en brouillon ou annoncé n'est programmé aujourd'hui."))
    journal.journaliser(
        request, "tournois", "tournois_jour_ouverts",
        objet=f"{n} {pluriel(n, 'tournoi ouvert', 'tournois ouverts')}",
    )
    return templates.TemplateResponse(
        request, "tournoi_liste.html", {"tournois": tournois, "message": message}
    )


@router.get("/tournoi/aide")
def aide(request: Request):
    """Aide / mode d'emploi spécifique au module tournois (publique)."""
    return templates.TemplateResponse(request, "tournoi_aide.html", {})


@router.get("/tournoi/desinscription")
def desinscription_page(request: Request, code: str = ""):
    """
    Page de désinscription : affiche un bouton de confirmation si un `code` est
    fourni (la suppression se fait par POST, pour éviter toute suppression
    accidentelle au simple chargement du lien).
    """
    return templates.TemplateResponse(
        request, "tournoi_desinscription.html",
        {"code": code.strip(), "resultat": None},
    )


@router.post("/tournoi/desinscription")
def desinscription_action(request: Request, code: str = Form("")):
    """Supprime l'inscription correspondant au code, puis affiche le résultat."""
    conn = get_connection()
    try:
        res = services.desinscrire(conn, code)
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "tournoi_desinscription.html",
        {"code": code.strip(), "resultat": res},
    )


@router.get("/tournoi/{id_tournoi:int}")
def detail(request: Request, id_tournoi: int):
    """
    Page publique d'un tournoi : infos, participants, état d'inscription. Une
    fois le tournoi lancé/terminé en mode high score, le CLASSEMENT remplace la
    simple liste des participants.
    """
    participants, nb_inscrits, ouverte, restantes = [], 0, False, None
    classement, rondes, tours, vainqueur, confrontations = None, None, None, None, None
    plus: dict = {}
    nom_gagnant = None
    au_comptoir = _inscription_au_comptoir(request)
    conn = get_connection()
    try:
        # Un créneau hors tournoi s'affiche par /programme/<id> (série créneaux).
        ailleurs = creneaux.redirection(conn, "tournoi", id_tournoi)
        if ailleurs is not None:
            return RedirectResponse(ailleurs, status_code=301)
        t = services.get_tournoi(conn, id_tournoi)
        if _cache_au_visiteur(request, t):
            t = None
        if t is not None:
            # Les noms ne sont lus que si la page les montre (`noms_publics`).
            nb_inscrits = services.compter_inscriptions(conn, id_tournoi)
            if services.noms_publics(t):
                participants = services.lister_inscriptions(conn, id_tournoi)
            ouverte = services.inscription_ouverte(conn, t) and not au_comptoir
            restantes = services.places_restantes(conn, t)
            nom_gagnant = gagnant.lire_public(conn, t)
            # La fiche d'un brouillon (bénévoles) reste courte. Un annulé garde sa présentation, avec un bandeau ;
            # ni pseudo, ni classement.
            if t["etat"] != "brouillon":
                plus = programme.presentation(conn, id_tournoi)
            lance = t["etat"] in ("lance", "termine")
            if lance and t["mode_scoring"] == "high_score":
                classement = services.classement_high_score(conn, id_tournoi)
            elif lance and t["mode_scoring"] == "ronde_suisse":
                classement = services.classement_suisse(conn, id_tournoi)
                rondes = services.toutes_les_rondes(conn, id_tournoi)
            elif lance and t["mode_scoring"] == "round_robin":
                classement = services.classement_round_robin(conn, id_tournoi)
                rondes = services.toutes_les_rondes(conn, id_tournoi)
                confrontations = services.table_confrontations(conn, id_tournoi)
            elif lance and t["mode_scoring"] == "elimination":
                tours = services.arbre(conn, id_tournoi)
                vainqueur = services.vainqueur(conn, id_tournoi)
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "tournoi_detail.html",
        {"t": t, "plus": plus, "participants": participants, "nb_inscrits": nb_inscrits,
         "noms_publics": bool(t) and services.noms_publics(t),
         "inscription_reservee": inscription_tournoi_reservee(),
         "inscription_ouverte": ouverte, "places_restantes": restantes,
         "inscription_au_comptoir": au_comptoir,
         "classement": classement, "rondes": rondes,
         "tours": tours, "vainqueur": vainqueur, "confrontations": confrontations,
         "nom_gagnant": nom_gagnant},
        status_code=200 if t else 404,
        # Un gagnant y reste affiché : la page ne s'indexe plus (comme /palmares).
        headers={"X-Robots-Tag": "noindex", "Cache-Control": "no-store"} if nom_gagnant else None,
    )


@router.get("/tournoi/{id_tournoi:int}/agenda.ics")
def agenda_ics(request: Request, id_tournoi: int):
    """
    Télécharge l'événement du tournoi au format iCalendar (.ics) — « Ajouter à
    mon agenda ». Public, sans donnée personnelle. 404 si pas de date, ou
    pour un visiteur si c'est un brouillon.
    """
    # Le nom de l'événement ET celui de l'association vivent dans la base de
    # PRÊT : c'est la route qui va les chercher et les transmet, jamais le
    # service (voir `ical_tournoi`).
    nom = nom_evenement()
    asso = nom_association()
    conn = get_connection()
    try:
        ailleurs = creneaux.redirection(conn, "tournoi", id_tournoi, "/agenda.ics")
        if ailleurs is not None:
            return RedirectResponse(ailleurs, status_code=301)
        # Un brouillon n'est pas public : son agenda dirait titre, horaire et
        # description à qui devine l'adresse. Un bénévole le télécharge.
        t = services.get_tournoi(conn, id_tournoi)
        ics = None if _cache_au_visiteur(request, t) else services.ical_tournoi(
            conn, id_tournoi, nom_evenement=nom, nom_association=asso
        )
    finally:
        conn.close()
    if ics is None:
        return Response(status_code=404)
    return Response(
        content=ics,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="tournoi-{id_tournoi}.ics"'},
    )


@router.get("/tournoi/{id_tournoi:int}/inscription")
def inscription_formulaire(request: Request, id_tournoi: int):
    """Formulaire d'inscription publique (si les inscriptions sont ouvertes)."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        if _cache_au_visiteur(request, t):
            t = None
        ouverte = bool(t) and services.inscription_ouverte(conn, t)
    finally:
        conn.close()
    if t is None:
        return templates.TemplateResponse(
            request, "tournoi_detail.html",
            {"t": None, "participants": [], "inscription_ouverte": False,
             "places_restantes": None, "inscription_au_comptoir": False},
            status_code=404,
        )
    # Inscriptions réservées aux bénévoles : la page du tournoi explique où
    # s'adresser, on y renvoie plutôt que de refuser (« ne jamais bloquer »).
    if not ouverte or _inscription_au_comptoir(request):
        return RedirectResponse(f"/tournoi/{id_tournoi}", status_code=303)
    return templates.TemplateResponse(
        request, "tournoi_inscription.html", {"t": t, "erreur": None}
    )


@router.post("/tournoi/{id_tournoi:int}/inscription")
def inscription_action(request: Request, id_tournoi: int,
                       pseudo: str = Form(""),
                       form: FormData = Depends(envois.formulaire)):
    """
    Enregistre une inscription publique. En cas de succès, affiche l'écran de
    confirmation AVEC le code de désinscription (RGPD : e-mail jamais stocké).
    Pour un tournoi par équipes : `pseudo` = nom d'équipe + champs `membre_<n>`.

    Le contrôle « inscriptions réservées aux bénévoles » est refait ICI et pas
    seulement à l'affichage : le formulaire peut avoir été ouvert avant que le
    bureau ne change le réglage, ou l'adresse envoyée directement.
    """
    if _inscription_au_comptoir(request):
        return RedirectResponse(f"/tournoi/{id_tournoi}", status_code=303)
    membres = _membres_du_formulaire(form)
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        if _cache_au_visiteur(request, t):
            return RedirectResponse(f"/tournoi/{id_tournoi}", status_code=303)
        res = (services.inscrire(conn, id_tournoi, pseudo, membres) if t
               else {"ok": False, "raison": "introuvable"})
    finally:
        conn.close()

    if res.get("ok"):
        return templates.TemplateResponse(
            request, "tournoi_inscription_ok.html",
            {"t": t, "pseudo": res["pseudo"], "code": res["code"]},
        )
    libelle_equipe = "équipe" if (t and t["par_equipes"]) else "pseudo"
    messages = {
        "annule": "Ce tournoi est annulé : il n'est plus possible de s'y inscrire.",
        "fermee": "Les inscriptions en ligne ne sont pas ouvertes pour ce tournoi.",
        "complet": "Ce tournoi est complet.",
        "pseudo_vide": f"Merci d'indiquer un nom de {libelle_equipe}.",
        "equipe_incomplete": (
            f"Cette épreuve se joue en équipes de {t['taille_equipe'] if t else ''} : "
            "merci d'indiquer tous les membres."),
        "introuvable": "Tournoi introuvable.",
    }
    erreur = messages.get(res.get("raison"), "Inscription impossible.")
    return templates.TemplateResponse(
        request, "tournoi_inscription.html",
        # Fermé : le formulaire n'est pas reproposé, il échouerait encore.
        {"t": t, "erreur": erreur, "fermee": res.get("raison") in ("annule", "fermee", "introuvable")},
        status_code=400,
    )


# ===========================================================================
# BÉNÉVOLE — création, édition, gestion (protégé par le jeton)
# ===========================================================================
# Création et modification passent par la FICHE COURTE d'un créneau depuis le
# lot creneaux-3 (`routes_creneaux.py`). Les anciennes adresses restent :
# - GET : redirection (303) vers la fiche, paramètres compris ;
# - POST : acceptés (un formulaire ouvert pendant une mise à jour ne perd pas
#   sa saisie), par le même code d'enregistrement que la fiche
#   (`fiche.enregistrer`), avec leurs seuls champs et leurs réponses d'avant.
# À retirer dans une version ultérieure.
def _saisie_ancien_formulaire(jeu, titre, age, date_heure, duree_min, nb_places,
                              emplacement, inscription_en_ligne, par_equipes,
                              taille_equipe) -> fiche.Saisie:
    """Les champs de l'ancien formulaire de tournoi, traduits en saisie de fiche."""
    return fiche.Saisie(
        jeu=jeu, titre=titre, age=age, date_heure=date_heure, duree_min=duree_min,
        joueurs_max=nb_places, lieu=emplacement,
        inscription_en_ligne=bool(inscription_en_ligne), par_equipes=bool(par_equipes),
        taille_equipe=taille_equipe, est_tournoi=True,
        fournis=frozenset({"jeu", "titre", "age", "date_heure", "joueurs_max", "lieu",
                           "inscription_en_ligne", "taille_equipe"}),
    )


@router.get("/tournoi/nouveau")
def nouveau_formulaire(request: Request, _=Depends(exiger_jeton)):
    """Ancienne adresse : la fiche courte, case « C'est un tournoi » cochée."""
    return RedirectResponse(routes_creneaux.url_avec_parametres(
        "/creneaux/nouveau", request, tournoi="1"), status_code=303)


@router.post("/tournoi/nouveau")
def nouveau_creer(
    request: Request,
    _=Depends(exiger_jeton),
    jeu: str = Form(""),
    titre: str = Form(""),
    age: str = Form(""),
    date_heure: str = Form(""),
    duree_min: str = Form(""),
    nb_places: str = Form(""),
    emplacement: str = Form(""),
    inscription_en_ligne: str = Form(""),
    par_equipes: str = Form(""),
    taille_equipe: str = Form(""),
):
    """Ancien formulaire : crée le tournoi (brouillon) puis ouvre sa gestion, comme avant."""
    saisie = _saisie_ancien_formulaire(jeu, titre, age, date_heure, duree_min, nb_places,
                                       emplacement, inscription_en_ligne, par_equipes,
                                       taille_equipe)
    conn = get_connection()
    try:
        res = fiche.enregistrer(conn, None, saisie, genre_attendu=True)
    finally:
        conn.close()
    if not res.ok:
        return routes_creneaux.rendre_refus_ancien(request, None, saisie, res.erreurs,
                                                   arrivee_tournoi=True)
    routes_creneaux.journaliser_enregistrement(request, res)
    return RedirectResponse(f"/tournoi/{res.id_creneau}/gerer", status_code=303)


@router.get("/tournoi/{id_tournoi:int}/gerer")
def gerer(request: Request, id_tournoi: int, _=Depends(exiger_jeton),
          refus: str = "", gagnant: str = ""):
    """
    Tableau de gestion bénévole : infos, état, participants, actions.

    `refus` : code d'un lancement refusé (voir `MESSAGES_REFUS_LANCEMENT`) ;
    un code inconnu est ignoré, le texte affiché ne vient jamais de l'URL.
    `gagnant` : ce qui vient d'être fait du gagnant, liste fermée dans le gabarit.
    """
    return rendre_gerer(request, id_tournoi, refus=refus, fait_gagnant=gagnant)


def rendre_gerer(request: Request, id_tournoi: int, *, refus: str = "", fait_gagnant: str = "",
                 refus_gagnant: str | None = None, saisie_gagnant: dict | None = None,
                 status_code: int = 200):
    """
    La page de gestion. `refus_gagnant` et `saisie_gagnant` : un enregistrement du
    gagnant refusé, rendu en réponse au POST (aucun nom ne passe par l'adresse).
    """
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        participants = services.lister_inscriptions(conn, id_tournoi) if t else []
        restantes = services.places_restantes(conn, t) if t else None
        retabli = services.etat_retabli(conn, id_tournoi) if t else None
        g = gagnant.contexte(conn, t) if t else None
        # Portes (lot creneaux-7) : cette page est derrière le jeton.
        textes_internes = interne.lire(conn, id_tournoi) if t else {}
    finally:
        conn.close()
    if saisie_gagnant is None and g:
        # Le gagnant enregistré, sinon la proposition, jamais enregistrée d'office.
        a = g["actuel"] or {}
        saisie_gagnant = {"inscrit": str(a.get("id_inscription") or g["propose"] or ""),
                          "nom": a["nom"] if a and not a["id_inscription"] else "",
                          "terminer": True}
    etat = t["etat"] if t and not t["annule"] else "annule"
    return templates.TemplateResponse(
        request, "tournoi_gerer.html",
        {"t": t, "participants": participants, "places_restantes": restantes,
         "etat": etat, "annulable": etat in services.ANNULABLES,
         "transitions": services.TRANSITIONS[etat],
         "libelles_etats": organisation.LIBELLES_ETATS_TOURNOI,
         "modes": services.MODES_SCORING,
         "etat_retabli": retabli,
         "g": g, "saisie": saisie_gagnant, "fait_gagnant": fait_gagnant,
         "refus_gagnant": refus_gagnant,
         "refus_gagnant_texte": gagnant.REFUS.get(refus_gagnant),
         "saisie_inscrit_nom": next((p["pseudo"] for p in participants if saisie_gagnant
                                     and str(p["id_inscription"]) == saisie_gagnant["inscrit"]), ""),
         "consigne_gagnant": gagnant.CONSIGNE, "nom_max": gagnant.NOM_MAX,
         # Un refus « annulé » ne se redit pas une fois le tournoi rétabli.
         "message_refus": services.MESSAGES_REFUS_LANCEMENT.get(refus)
         if refus != "annule" or retabli else None,
         "interne": textes_internes, "libelles_internes": interne.LIBELLES,
         # Préparer la sortie des boîtes (lot creneaux-8) : la route lit les deux bases.
         "prep": preparer.bloc_gestion(id_tournoi) if t else None},
        status_code=status_code if t else 404,
        # Des prénoms de bénévoles : pas de cache. Jamais sur une page rendue en réponse
        # à un POST (le retour arrière y finirait en erreur brute, CR 6c).
        headers={"Cache-Control": "no-store"} if request.method == "GET"
        and any((textes_internes or {}).values()) else None,
    )


# ---------------------------------------------------------------------------
# Jeux liés d'un tournoi (lot creneaux-8) : la page des jeux liés du programme,
# même table (`creneaux_jeux`), même écran, sous l'adresse du tournoi.
# ---------------------------------------------------------------------------
def _url_jeux_tournoi(id_tournoi: int, q: str = "", msg: str | None = None) -> str:
    from urllib.parse import urlencode
    params = {k: v for k, v in {"q": q.strip(), "msg": msg}.items() if v}
    return f"/tournoi/{id_tournoi}/jeux" + ("?" + urlencode(params) if params else "")


def _tournoi_ou_none(id_tournoi: int) -> dict | None:
    conn = get_connection()
    try:
        return services.get_tournoi(conn, id_tournoi)
    finally:
        conn.close()


@router.get("/tournoi/{id_tournoi:int}/jeux")
def jeux_tournoi(request: Request, id_tournoi: int, _=Depends(exiger_jeton),
                 q: str = "", msg: str = ""):
    """Jeux du catalogue liés au tournoi ; sans lien, les titres au nom proche du texte « Jeu »."""
    t = _tournoi_ou_none(id_tournoi)
    if t is None:
        return RedirectResponse("/tournois", status_code=303)
    return routes_programme.rendre_jeux(
        request, id_creneau=id_tournoi, intitule=t["nom"], jeu=t["jeu"] or t["nom"],
        base=f"/tournoi/{id_tournoi}", q=q, msg=msg, retour_qs="",
        url_retour=f"/tournoi/{id_tournoi}/gerer", libelle_retour="← Retour à la gestion du tournoi",
        url_gestion=None, est_tournoi=True)


@router.post("/tournoi/{id_tournoi:int}/jeux/lier")
def jeux_tournoi_lier(request: Request, id_tournoi: int, _=Depends(exiger_jeton),
                      reference_titre: str = Form(""), q: str = Form("")):
    """Lie un titre du catalogue au tournoi (vérifié dans la base de prêt)."""
    t = _tournoi_ou_none(id_tournoi)
    if t is None:
        return RedirectResponse("/tournois", status_code=303)
    ok, nom = routes_programme.lier_par_route(request, id_tournoi, reference_titre,
                                              module="tournois", action="tournoi_modifie",
                                              intitule=t["nom"])
    if nom is None:
        msg = "Ce jeu n'est plus au catalogue : rien n'a été lié."
    else:
        msg = f"« {nom} » lié." if ok else f"« {nom} » était déjà lié."
    return RedirectResponse(_url_jeux_tournoi(id_tournoi, q, msg), status_code=303)


@router.post("/tournoi/{id_tournoi:int}/jeux/delier")
def jeux_tournoi_delier(request: Request, id_tournoi: int, _=Depends(exiger_jeton),
                        reference_titre: str = Form(""), q: str = Form("")):
    """Retire un jeu du tournoi (y compris un jeu qui n'existe plus au catalogue)."""
    t = _tournoi_ou_none(id_tournoi)
    if t is None:
        return RedirectResponse("/tournois", status_code=303)
    ok = routes_programme.delier_par_route(request, id_tournoi, reference_titre,
                                           module="tournois", action="tournoi_modifie",
                                           intitule=t["nom"])
    return RedirectResponse(_url_jeux_tournoi(id_tournoi, q, "Jeu retiré." if ok else None),
                            status_code=303)


@router.get("/tournoi/{id_tournoi:int}/editer")
def editer_formulaire(request: Request, id_tournoi: int, _=Depends(exiger_jeton)):
    """Ancienne adresse : la fiche courte du créneau."""
    return RedirectResponse(routes_creneaux.url_avec_parametres(
        f"/creneaux/{id_tournoi}/modifier", request), status_code=303)


@router.post("/tournoi/{id_tournoi:int}/editer")
def editer_action(
    request: Request,
    id_tournoi: int,
    _=Depends(exiger_jeton),
    jeu: str = Form(""),
    titre: str = Form(""),
    age: str = Form(""),
    date_heure: str = Form(""),
    duree_min: str = Form(""),
    nb_places: str = Form(""),
    emplacement: str = Form(""),
    inscription_en_ligne: str = Form(""),
    par_equipes: str = Form(""),
    taille_equipe: str = Form(""),
):
    """
    Ancien formulaire : applique les modifications puis revient à la gestion,
    comme avant. Un identifiant qui n'est pas celui d'un tournoi ne modifie
    rien (lot creneaux-2, arbitrage 5).
    """
    saisie = _saisie_ancien_formulaire(jeu, titre, age, date_heure, duree_min, nb_places,
                                       emplacement, inscription_en_ligne, par_equipes,
                                       taille_equipe)
    conn = get_connection()
    try:
        res = fiche.enregistrer(conn, id_tournoi, saisie, genre_attendu=True)
    finally:
        conn.close()
    if res.erreurs:
        return routes_creneaux.rendre_refus_ancien(request, id_tournoi, saisie, res.erreurs)
    if res.ok:
        routes_creneaux.journaliser_enregistrement(request, res)
    return RedirectResponse(f"/tournoi/{id_tournoi}/gerer", status_code=303)


@router.get("/tournoi/{id_tournoi:int}/dupliquer")
def dupliquer_formulaire(request: Request, id_tournoi: int, _=Depends(exiger_jeton)):
    """Ancienne adresse : la page « Dupliquer » de la fiche courte."""
    return RedirectResponse(routes_creneaux.url_avec_parametres(
        f"/creneaux/{id_tournoi}/dupliquer", request), status_code=303)


@router.post("/tournoi/{id_tournoi:int}/dupliquer")
def dupliquer_action(request: Request, id_tournoi: int,
                     _=Depends(exiger_jeton), date_heure: str = Form("")):
    """
    Ancien formulaire : la copie au nouvel horaire (brouillon), puis sa
    gestion, comme avant ; même duplication que la fiche (`fiche.dupliquer`).
    """
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        nouveau = fiche.dupliquer(
            conn, id_tournoi, local_vers_utc_iso(date_heure.strip() or None)
        ) if t else None
    finally:
        conn.close()
    if nouveau is None:
        return RedirectResponse("/tournois", status_code=303)
    journal.journaliser(
        request, "tournois", "tournoi_cree", objet=t["nom"], ref=str(nouveau),
    )
    return RedirectResponse(f"/tournoi/{nouveau}/gerer", status_code=303)


@router.post("/tournoi/{id_tournoi:int}/etat")
def changer_etat_action(request: Request, id_tournoi: int,
                        _=Depends(exiger_jeton), etat: str = Form("")):
    """Effectue une transition d'état (annoncer, ouvrir/fermer les inscriptions, terminer)."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        res = services.changer_etat(conn, id_tournoi, etat.strip())
        annule = services.est_annule(conn, id_tournoi)
    finally:
        conn.close()
    journal.journaliser(
        request, "tournois", "tournoi_etat_change",
        objet=f"{t['nom']} → {etat.strip()}" if t else etat.strip(),
        ref=str(id_tournoi), ok=bool(res), detail=None if res else "transition_refusee",
    )
    if annule:
        return _refus_annule(id_tournoi)
    return RedirectResponse(f"/tournoi/{id_tournoi}/gerer", status_code=303)


@router.get("/tournoi/{id_tournoi:int}/annuler")
def annuler_confirmation(request: Request, id_tournoi: int, _=Depends(exiger_jeton)):
    """Page de confirmation d'une annulation, sans JS : le nombre d'inscrits, jamais leurs noms."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        nb = services.compter_inscriptions(conn, id_tournoi) if t else 0
    finally:
        conn.close()
    if t is None:
        return RedirectResponse("/tournois", status_code=303)
    if t["annule"]:
        return RedirectResponse(f"/tournoi/{id_tournoi}/gerer", status_code=303)
    if t["etat"] not in services.ANNULABLES:
        return RedirectResponse(f"/tournoi/{id_tournoi}/gerer?refus=annuler_impossible",
                                status_code=303)
    return templates.TemplateResponse(
        request, "tournoi_annuler.html", {"t": t, "nb_inscrits": nb})


@router.post("/tournoi/{id_tournoi:int}/annuler")
def annuler_action(request: Request, id_tournoi: int, _=Depends(exiger_jeton)):
    """Annule le tournoi : ses inscrits et ses scores restent (`services.annuler_tournoi`)."""
    conn = get_connection()
    try:
        fait = services.annuler_tournoi(conn, id_tournoi)
        t = services.get_tournoi(conn, id_tournoi)
    finally:
        conn.close()
    if t is None:
        return RedirectResponse("/tournois", status_code=303)
    if fait:
        _journaliser_etat(request, t, "annule")
    # Déjà annulé par un autre bénévole : la page de gestion le montre.
    refus = "" if fait or t["annule"] else "?refus=annuler_impossible"
    return RedirectResponse(f"/tournoi/{id_tournoi}/gerer{refus}", status_code=303)


@router.post("/tournoi/{id_tournoi:int}/retablir")
def retablir_action(request: Request, id_tournoi: int, _=Depends(exiger_jeton),
                    etat: str = Form(""), retour: str = Form("")):
    """
    Défait l'annulation (`services.retablir_tournoi`) ; `etat=brouillon` pour l'y rendre,
    `retour=inscrits` pour revenir à l'écran des inscrits (liste fermée).
    """
    conn = get_connection()
    try:
        rendu = services.retablir_tournoi(conn, id_tournoi,
                                          en_brouillon=etat.strip() == "brouillon")
        t = services.get_tournoi(conn, id_tournoi)
    finally:
        conn.close()
    if t is None:
        return RedirectResponse("/tournois", status_code=303)
    if rendu:
        _journaliser_etat(request, t, rendu)
    ecran = "inscrits" if retour == "inscrits" else "gerer"
    return RedirectResponse(f"/tournoi/{id_tournoi}/{ecran}", status_code=303)


@router.get("/tournoi/{id_tournoi:int}/supprimer")
def supprimer_confirmation(request: Request, id_tournoi: int,
                           _=Depends(exiger_jeton)):
    """Page de confirmation de suppression (1re des deux confirmations)."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        nb = services.compter_inscriptions(conn, id_tournoi) if t else 0
    finally:
        conn.close()
    if t is None:
        return RedirectResponse("/tournois", status_code=303)
    return templates.TemplateResponse(
        request, "tournoi_supprimer.html", {"t": t, "nb_inscrits": nb}
    )


@router.post("/tournoi/{id_tournoi:int}/supprimer")
def supprimer_action(request: Request, id_tournoi: int,
                     _=Depends(exiger_jeton), confirmation: str = Form("")):
    """
    Supprime définitivement le tournoi (2de confirmation : la case doit être
    cochée). Sans confirmation, on renvoie à la page de confirmation.
    """
    if confirmation != "oui":
        return RedirectResponse(f"/tournoi/{id_tournoi}/supprimer", status_code=303)
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        services.supprimer_tournoi(conn, id_tournoi)
    finally:
        conn.close()
    journal.journaliser(
        request, "tournois", "tournoi_supprime",
        objet=t["nom"] if t else None, ref=str(id_tournoi),
    )
    return RedirectResponse("/tournois", status_code=303)


def _garder_saisie(groupes: list[dict], numero: int, resultats: dict, manches: dict) -> None:
    """Après un refus, remet à l'écran ce qui venait d'être saisi pour cette ronde ou ce tour."""
    for g in groupes:
        if g.get("ronde", g.get("tour")) != numero:
            continue
        for m in g["rencontres"]:
            m["resultat"] = resultats.get(m["id_rencontre"], m["resultat"])
            m["score_a"], m["score_b"] = manches.get(m["id_rencontre"],
                                                     (m["score_a"], m["score_b"]))


# ===========================================================================
# BÉNÉVOLE — lancement + saisie des scores (modes de scoring)
# ===========================================================================
@router.post("/tournoi/{id_tournoi:int}/lancer")
def lancer_action(request: Request, id_tournoi: int,
                  _=Depends(exiger_jeton), mode_scoring: str = Form(""),
                  nb_rondes: str = Form(""), bo3: str = Form("")):
    """
    Lance le tournoi avec le mode choisi (et l'option BO3). En cas de succès,
    bascule vers l'écran de saisie adapté (scores pour high score, rondes pour la
    ronde suisse, arbre pour l'élimination) ; sinon, revient à la gestion.
    """
    mode = mode_scoring.strip()
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        res = services.lancer_tournoi(conn, id_tournoi, mode,
                                      _int_ou_none(nb_rondes), bo3=bool(bo3))
    finally:
        conn.close()
    journal.journaliser(
        request, "tournois", "tournoi_lance",
        objet=f"{t['nom']} — {mode}" if t else mode, ref=str(id_tournoi),
        ok=bool(res.get("ok")),
        detail=None if res.get("ok") else res.get("raison"),
    )
    if res.get("ok") and mode == "high_score":
        return RedirectResponse(f"/tournoi/{id_tournoi}/scores", status_code=303)
    if res.get("ok") and mode in ("ronde_suisse", "round_robin"):
        return RedirectResponse(f"/tournoi/{id_tournoi}/rondes", status_code=303)
    if res.get("ok") and mode == "elimination":
        return RedirectResponse(f"/tournoi/{id_tournoi}/arbre", status_code=303)
    code = services.code_refus_lancement(res.get("raison"), mode)
    suite = f"?refus={code}" if code else ""
    return RedirectResponse(f"/tournoi/{id_tournoi}/gerer{suite}", status_code=303)


@router.get("/tournoi/{id_tournoi:int}/scores")
def scores_formulaire(request: Request, id_tournoi: int, _=Depends(exiger_jeton)):
    """Écran de saisie des scores (high score)."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        lignes = (services.lignes_high_score(conn, id_tournoi)
                  if t and t["mode_scoring"] == "high_score" else [])
    finally:
        conn.close()
    if t is None:
        return RedirectResponse("/tournois", status_code=303)
    if t["annule"]:
        return _refus_annule(id_tournoi)
    if t["mode_scoring"] != "high_score":
        return RedirectResponse(f"/tournoi/{id_tournoi}/gerer", status_code=303)
    return templates.TemplateResponse(
        request, "tournoi_scores.html", {"t": t, "lignes": lignes, "enregistre": False}
    )


@router.post("/tournoi/{id_tournoi:int}/scores")
def scores_action(request: Request, id_tournoi: int, _=Depends(exiger_jeton),
                  form: FormData = Depends(envois.formulaire)):
    """
    Enregistre les scores saisis. Les champs du formulaire sont nommés
    `score_<id_inscription>` (vide = score effacé/non saisi).
    """
    scores: dict[int, int | None] = {}
    for cle, valeur in form.items():
        if not cle.startswith("score_"):
            continue
        try:
            id_inscription = int(cle.removeprefix("score_"))
        except ValueError:
            continue
        scores[id_inscription] = _int_ou_none(str(valeur))

    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        if t is None:
            return RedirectResponse("/tournois", status_code=303)
        if refus := _refus_autre_mode(request, conn, t, ("high_score",),
                                      "tournoi_resultats_saisis"):
            return refus
        _retablir_pour_enregistrer(request, conn, t, form)
        fait = services.enregistrer_scores_high_score(conn, id_tournoi, scores)
        lignes = services.lignes_high_score(conn, id_tournoi)
    finally:
        conn.close()
    journal.journaliser(
        request, "tournois", "tournoi_resultats_saisis",
        objet=t["nom"], ref=str(id_tournoi), ok=fait, detail=None if fait else "annule",
    )
    if not fait:            # la saisie reste à l'écran, à enregistrer en un tap
        for ligne in lignes:
            ligne["score"] = scores.get(ligne["id_inscription"], ligne["score"])
    return templates.TemplateResponse(
        request, "tournoi_scores.html",
        {"t": t, "lignes": lignes, "enregistre": fait, "refus_annule": not fait,
         "message_annule": services.MESSAGES_REFUS_LANCEMENT["annule"]},
        status_code=200 if fait else 409,
    )


# --- Ronde suisse : écran des rondes -----------------------------------------
def _contexte_rondes(conn, t, message=None) -> dict:
    """Contexte commun de l'écran des rondes (rondes + classement + état)."""
    id_tournoi = t["id_tournoi"]
    courante = services.ronde_courante(conn, id_tournoi)
    return {
        "t": t,
        "rondes": services.toutes_les_rondes(conn, id_tournoi),
        "classement": services.classement_suisse(conn, id_tournoi),
        "ronde_courante": courante,
        "ronde_courante_complete": services.ronde_complete(conn, id_tournoi, courante) if courante else False,
        "peut_generer": bool(t["nb_rondes"]) and courante < t["nb_rondes"],
        "message": message,
    }


@router.get("/tournoi/{id_tournoi:int}/rondes")
def rondes_formulaire(request: Request, id_tournoi: int, _=Depends(exiger_jeton)):
    """Écran bénévole des rondes (saisie des résultats, génération, classement)."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        if t is None:
            return RedirectResponse("/tournois", status_code=303)
        if t["mode_scoring"] not in ("ronde_suisse", "round_robin"):
            return RedirectResponse(f"/tournoi/{id_tournoi}/gerer", status_code=303)
        if t["annule"]:
            return _refus_annule(id_tournoi)
        contexte = _contexte_rondes(conn, t)
    finally:
        conn.close()
    return templates.TemplateResponse(request, "tournoi_rondes.html", contexte)


@router.post("/tournoi/{id_tournoi:int}/rondes/{ronde:int}/resultats")
def rondes_resultats(request: Request, id_tournoi: int, ronde: int,
                     _=Depends(exiger_jeton),
                     form: FormData = Depends(envois.formulaire)):
    """
    Enregistre les résultats d'une ronde. En BO3 : manches gagnées (champs
    `ma_<id>`/`mb_<id>`, vainqueur déduit, nul autorisé). Sinon : vainqueur
    direct (champs `res_<id_rencontre>` ∈ {a,b,nul}).
    """
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        if t is None:
            return RedirectResponse("/tournois", status_code=303)
        if refus := _refus_autre_mode(request, conn, t, ("ronde_suisse", "round_robin"),
                                      "tournoi_resultats_saisis"):
            return refus
        _retablir_pour_enregistrer(request, conn, t, form)
        resultats, manches = {}, {}
        if t["bo3"]:
            manches = _parser_manches(form)
            fait = services.enregistrer_manches(conn, id_tournoi, ronde, manches, autoriser_nul=True)
        else:
            resultats = {int(c.removeprefix("res_")): (str(v).strip() or None)
                         for c, v in form.items()
                         if c.startswith("res_") and c.removeprefix("res_").isdigit()}
            fait = services.enregistrer_resultats_suisse(conn, id_tournoi, ronde, resultats)
        contexte = _contexte_rondes(conn, t, message=("succes", "Résultats enregistrés.") if fait
                                   else ("erreur", services.MESSAGES_REFUS_LANCEMENT["annule"]))
        if not fait:
            _garder_saisie(contexte["rondes"], ronde, resultats, manches)
            contexte["refus_annule"] = ronde
    finally:
        conn.close()
    journal.journaliser(
        request, "tournois", "tournoi_resultats_saisis",
        objet=f"{t['nom']} — ronde {ronde}", ref=str(id_tournoi),
        ok=fait, detail=None if fait else "annule",
    )
    return templates.TemplateResponse(request, "tournoi_rondes.html", contexte,
                                      status_code=200 if fait else 409)


@router.post("/tournoi/{id_tournoi:int}/rondes/suivante")
def rondes_suivante(request: Request, id_tournoi: int, _=Depends(exiger_jeton)):
    """Génère la ronde suivante (si la courante est complète et qu'il en reste)."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        if t is None:
            return RedirectResponse("/tournois", status_code=303)
        if refus := _refus_autre_mode(request, conn, t, ("ronde_suisse", "round_robin"),
                                      "tournoi_ronde_generee"):
            return refus
        res = services.generer_ronde_suivante(conn, id_tournoi)
        messages = {
            "incomplete": ("erreur", "Saisissez tous les résultats de la ronde en cours d'abord."),
            "terminee": ("erreur", "Toutes les rondes prévues ont été générées."),
            "mode": ("erreur", "Action indisponible."),
        }
        message = (("succes", f"Ronde {res['ronde']} générée.") if res.get("ok")
                   else messages.get(res.get("raison")))
        contexte = _contexte_rondes(conn, t, message=message)
    finally:
        conn.close()
    journal.journaliser(
        request, "tournois", "tournoi_ronde_generee",
        objet=t["nom"], ref=str(id_tournoi),
        ok=bool(res.get("ok")), detail=None if res.get("ok") else res.get("raison"),
    )
    if res.get("raison") == "annule" or t["annule"]:
        return _refus_annule(id_tournoi)
    return templates.TemplateResponse(request, "tournoi_rondes.html", contexte)


# --- Élimination directe : écran de l'arbre ----------------------------------
def _contexte_arbre(conn, t, message=None) -> dict:
    """Contexte commun de l'écran de l'arbre (tours + vainqueur + état)."""
    id_tournoi = t["id_tournoi"]
    courant = services.ronde_courante(conn, id_tournoi)
    return {
        "t": t,
        "tours": services.arbre(conn, id_tournoi),
        "vainqueur": services.vainqueur(conn, id_tournoi),
        "tour_courant": courant,
        "tour_courant_complet": services.ronde_complete(conn, id_tournoi, courant) if courant else False,
        "peut_generer": bool(t["nb_rondes"]) and courant < t["nb_rondes"],
        "message": message,
    }


@router.get("/tournoi/{id_tournoi:int}/arbre")
def arbre_formulaire(request: Request, id_tournoi: int, _=Depends(exiger_jeton)):
    """Écran bénévole de l'arbre (saisie des vainqueurs, génération des tours)."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        if t is None:
            return RedirectResponse("/tournois", status_code=303)
        if t["mode_scoring"] != "elimination":
            return RedirectResponse(f"/tournoi/{id_tournoi}/gerer", status_code=303)
        if t["annule"]:
            return _refus_annule(id_tournoi)
        contexte = _contexte_arbre(conn, t)
    finally:
        conn.close()
    return templates.TemplateResponse(request, "tournoi_arbre.html", contexte)


@router.post("/tournoi/{id_tournoi:int}/arbre/{tour:int}/resultats")
def arbre_resultats(request: Request, id_tournoi: int, tour: int,
                    _=Depends(exiger_jeton),
                    form: FormData = Depends(envois.formulaire)):
    """
    Enregistre les vainqueurs d'un tour. En BO3 : manches gagnées (`ma_`/`mb_`,
    pas de nul → égalité = pas de vainqueur). Sinon : vainqueur direct
    (`res_<id_rencontre>` ∈ {a,b}).
    """
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        if t is None:
            return RedirectResponse("/tournois", status_code=303)
        if refus := _refus_autre_mode(request, conn, t, ("elimination",),
                                      "tournoi_resultats_saisis"):
            return refus
        _retablir_pour_enregistrer(request, conn, t, form)
        resultats, manches = {}, {}
        if t["bo3"]:
            manches = _parser_manches(form)
            fait = services.enregistrer_manches(conn, id_tournoi, tour, manches, autoriser_nul=False)
        else:
            # Pas de match nul en élimination : on n'accepte que 'a' ou 'b'.
            resultats = {int(c.removeprefix("res_")): (str(v).strip() if str(v).strip() in ("a", "b") else None)
                         for c, v in form.items()
                         if c.startswith("res_") and c.removeprefix("res_").isdigit()}
            fait = services.enregistrer_resultats_suisse(conn, id_tournoi, tour, resultats)
        contexte = _contexte_arbre(conn, t, message=("succes", "Résultats enregistrés.") if fait
                                   else ("erreur", services.MESSAGES_REFUS_LANCEMENT["annule"]))
        if not fait:
            _garder_saisie(contexte["tours"], tour, resultats, manches)
            contexte["refus_annule"] = tour
    finally:
        conn.close()
    journal.journaliser(
        request, "tournois", "tournoi_resultats_saisis",
        objet=f"{t['nom']} — tour {tour}", ref=str(id_tournoi),
        ok=fait, detail=None if fait else "annule",
    )
    return templates.TemplateResponse(request, "tournoi_arbre.html", contexte,
                                      status_code=200 if fait else 409)


@router.post("/tournoi/{id_tournoi:int}/arbre/suivant")
def arbre_suivant(request: Request, id_tournoi: int, _=Depends(exiger_jeton)):
    """Génère le tour suivant de l'arbre (vainqueurs du tour courant appariés)."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        if t is None:
            return RedirectResponse("/tournois", status_code=303)
        if refus := _refus_autre_mode(request, conn, t, ("elimination",),
                                      "tournoi_ronde_generee"):
            return refus
        res = services.generer_tour_suivant(conn, id_tournoi)
        messages = {
            "incomplete": ("erreur", "Désignez tous les vainqueurs du tour en cours d'abord."),
            "terminee": ("erreur", "La finale a déjà été générée."),
            "mode": ("erreur", "Action indisponible."),
        }
        message = (("succes", f"{services.nom_tour(res['ronde'], t['nb_rondes'])} généré(e).")
                   if res.get("ok") else messages.get(res.get("raison")))
        contexte = _contexte_arbre(conn, t, message=message)
    finally:
        conn.close()
    journal.journaliser(
        request, "tournois", "tournoi_ronde_generee",
        objet=t["nom"], ref=str(id_tournoi),
        ok=bool(res.get("ok")), detail=None if res.get("ok") else res.get("raison"),
    )
    if res.get("raison") == "annule" or t["annule"]:
        return _refus_annule(id_tournoi)
    return templates.TemplateResponse(request, "tournoi_arbre.html", contexte)
