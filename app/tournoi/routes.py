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
    /tournoi/nouveau            [bénévole] formulaire de création
    /tournoi/desinscription                désinscription par code (?code=…)
    /tournoi/{id}                          page publique (suivi + inscription)
    /tournoi/{id}/inscription              formulaire + POST d'inscription
    /tournoi/{id}/gerer         [bénévole] tableau de gestion
    /tournoi/{id}/editer        [bénévole] formulaire d'édition + POST
    /tournoi/{id}/etat          [bénévole] transition d'état (POST)
    /tournoi/{id}/participant   [bénévole] ajout manuel (POST)
    /tournoi/{id}/participant/{id_inscription}/supprimer [bénévole] (POST)
    /tournoi/{id}/supprimer     [bénévole] page de confirmation (GET) + POST

NOTE : les paramètres d'id utilisent le convertisseur `:int`, ce qui évite toute
collision avec les segments littéraux (`nouveau`, `desinscription`).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response

from app import auth, journal
from app.auth import exiger_jeton
from app.services import (
    inscription_tournoi_reservee,
    local_vers_utc_iso,
    nom_association,
    nom_evenement,
    pluriel,
)
from app.templating import templates
from app.tournoi import creneaux, services
from app.tournoi.db import get_connection

router = APIRouter(tags=["tournoi"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _int_ou_none(v: str) -> int | None:
    """Convertit une saisie en entier positif, ou None si vide/non numérique."""
    v = (v or "").strip()
    return int(v) if v.isdigit() else None


def _intitule(jeu: str, titre: str) -> str:
    """
    Intitulé à stocker en base (colonne `nom`) à partir des deux champs du
    formulaire : le titre spécifique s'il est renseigné, sinon le nom du jeu.

    Un tournoi porte presque toujours le nom du jeu ; le titre spécifique ne
    sert qu'aux cas particuliers (« Coupe des familles », tournoi multi-jeux).
    Stocker le résultat dans `nom` évite de toucher aux dizaines d'écrans,
    exports, `.ics` et lignes de journal qui affichent déjà cette colonne.
    """
    return (titre or "").strip() or (jeu or "").strip()


def _champs_nom(t: dict | None) -> tuple[str, str]:
    """
    Décompose un tournoi stocké en (nom du jeu, titre spécifique) pour
    pré-remplir le formulaire d'édition.

    Cas d'un tournoi créé AVANT ce formulaire (intitulé saisi, champ `jeu`
    laissé vide) : son intitulé tient lieu de nom de jeu, pour que l'édition
    n'exige pas une ressaisie et que l'affichage reste inchangé.
    """
    if t is None:
        return "", ""
    jeu = (t["jeu"] or "").strip()
    nom = (t["nom"] or "").strip()
    if not jeu:
        return nom, ""
    return jeu, ("" if nom == jeu else nom)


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


# ===========================================================================
# PUBLIC — liste, page de suivi, inscription, désinscription
# ===========================================================================
@router.get("/tournois")
def liste(request: Request):
    """
    Liste des tournois. Le public ne voit pas les brouillons ; un bénévole
    connecté les voit (pour les gérer).
    """
    benevole = auth.acces_valide(request)
    conn = get_connection()
    try:
        tournois = services.lister_tournois(conn, inclure_brouillons=benevole)
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "tournoi_liste.html", {"tournois": tournois, "message": None}
    )


@router.post("/tournoi/ouvrir-aujourdhui")
def ouvrir_aujourdhui(request: Request, _=Depends(exiger_jeton)):
    """
    Ouvre d'un coup les inscriptions de tous les tournois en brouillon programmés
    aujourd'hui (heure locale). Réservé aux bénévoles ; bouton avec confirmation.
    """
    from datetime import datetime

    from app.services import FUSEAU_LOCAL

    jour = datetime.now(FUSEAU_LOCAL).date()
    conn = get_connection()
    try:
        n = services.ouvrir_tournois_du_jour(conn, jour)
        tournois = services.lister_tournois(conn, inclure_brouillons=True)
    finally:
        conn.close()
    message = (("succes", f"{n} tournoi(s) ouvert(s) aux inscriptions.") if n
               else ("attention", "Aucun tournoi en brouillon programmé aujourd'hui."))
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
    participants, ouverte, restantes = [], False, None
    classement, rondes, tours, vainqueur, confrontations = None, None, None, None, None
    au_comptoir = _inscription_au_comptoir(request)
    conn = get_connection()
    try:
        # Un créneau hors tournoi s'affiche par /programme/<id> (série créneaux).
        ailleurs = creneaux.redirection(conn, "tournoi", id_tournoi)
        if ailleurs is not None:
            return RedirectResponse(ailleurs, status_code=301)
        t = services.get_tournoi(conn, id_tournoi)
        if t is not None:
            participants = services.lister_inscriptions(conn, id_tournoi)
            ouverte = services.inscription_ouverte(conn, t) and not au_comptoir
            restantes = services.places_restantes(conn, t)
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
        {"t": t, "participants": participants,
         "inscription_ouverte": ouverte, "places_restantes": restantes,
         "inscription_au_comptoir": au_comptoir,
         "classement": classement, "rondes": rondes,
         "tours": tours, "vainqueur": vainqueur, "confrontations": confrontations},
        status_code=200 if t else 404,
    )


@router.get("/tournoi/{id_tournoi:int}/agenda.ics")
def agenda_ics(request: Request, id_tournoi: int):
    """
    Télécharge l'événement du tournoi au format iCalendar (.ics) — « Ajouter à
    mon agenda ». Public, sans donnée personnelle. 404 si pas de date.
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
        ics = services.ical_tournoi(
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
async def inscription_action(request: Request, id_tournoi: int,
                             pseudo: str = Form("")):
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
    form = await request.form()
    membres = _membres_du_formulaire(form)
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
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
        {"t": t, "erreur": erreur}, status_code=400,
    )


# ===========================================================================
# BÉNÉVOLE — création, édition, gestion (protégé par le jeton)
# ===========================================================================
@router.get("/tournoi/nouveau")
def nouveau_formulaire(request: Request, _=Depends(exiger_jeton)):
    """Formulaire de création d'un tournoi."""
    return templates.TemplateResponse(
        request, "tournoi_form.html",
        {"t": None, "valeur_date": "", "valeur_jeu": "", "valeur_titre": "",
         "erreur": None},
    )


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
    """Crée le tournoi (état 'brouillon') puis ouvre son tableau de gestion.

    Le format BO3 n'est PAS choisi ici : il se décide au lancement (voir
    lancer_action), car il ne concerne que les modes à base de matchs.
    """
    nom = _intitule(jeu, titre)
    if not nom:
        return templates.TemplateResponse(
            request, "tournoi_form.html",
            {"t": None, "valeur_date": date_heure,
             "valeur_jeu": jeu, "valeur_titre": titre,
             "erreur": "Indiquez au moins le nom du jeu."},
            status_code=400,
        )
    conn = get_connection()
    try:
        id_tournoi = services.creer_tournoi(
            conn, nom,
            jeu=jeu,
            age=age,
            date_heure=local_vers_utc_iso(date_heure.strip() or None),
            duree_min=_int_ou_none(duree_min),
            nb_places=_int_ou_none(nb_places),
            emplacement=emplacement,
            inscription_en_ligne=bool(inscription_en_ligne),
            par_equipes=bool(par_equipes),
            taille_equipe=_int_ou_none(taille_equipe),
        )
    finally:
        conn.close()
    journal.journaliser(
        request, "tournois", "tournoi_cree", objet=nom, ref=str(id_tournoi),
    )
    return RedirectResponse(f"/tournoi/{id_tournoi}/gerer", status_code=303)


@router.get("/tournoi/{id_tournoi:int}/gerer")
def gerer(request: Request, id_tournoi: int, _=Depends(exiger_jeton),
          refus: str = ""):
    """
    Tableau de gestion bénévole : infos, état, participants, actions.

    `refus` : code d'un lancement refusé (voir `MESSAGES_REFUS_LANCEMENT`) ;
    un code inconnu est ignoré, le texte affiché ne vient jamais de l'URL.
    """
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        participants = services.lister_inscriptions(conn, id_tournoi) if t else []
        restantes = services.places_restantes(conn, t) if t else None
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "tournoi_gerer.html",
        {"t": t, "participants": participants, "places_restantes": restantes,
         "transitions": services.TRANSITIONS.get(t["etat"], set()) if t else set(),
         "modes": services.MODES_SCORING,
         "message_refus": services.MESSAGES_REFUS_LANCEMENT.get(refus)},
        status_code=200 if t else 404,
    )


@router.get("/tournoi/{id_tournoi:int}/editer")
def editer_formulaire(request: Request, id_tournoi: int, _=Depends(exiger_jeton)):
    """Formulaire d'édition pré-rempli."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
    finally:
        conn.close()
    if t is None:
        return RedirectResponse("/tournois", status_code=303)
    valeur_jeu, valeur_titre = _champs_nom(t)
    return templates.TemplateResponse(
        request, "tournoi_form.html",
        {"t": t, "valeur_date": services.iso_utc_vers_datetime_local(t["date_heure"]),
         "valeur_jeu": valeur_jeu, "valeur_titre": valeur_titre,
         "erreur": None},
    )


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
    """Applique les modifications d'un tournoi puis revient à la gestion."""
    nom = _intitule(jeu, titre)
    if not nom:
        conn = get_connection()
        try:
            t = services.get_tournoi(conn, id_tournoi)
        finally:
            conn.close()
        return templates.TemplateResponse(
            request, "tournoi_form.html",
            {"t": t, "valeur_date": date_heure,
             "valeur_jeu": jeu, "valeur_titre": titre,
             "erreur": "Indiquez au moins le nom du jeu."},
            status_code=400,
        )
    conn = get_connection()
    try:
        services.modifier_tournoi(
            conn, id_tournoi,
            nom=nom,
            jeu=(jeu or "").strip() or None,
            age=(age or "").strip() or None,
            date_heure=local_vers_utc_iso(date_heure.strip() or None),
            duree_min=_int_ou_none(duree_min),
            nb_places=_int_ou_none(nb_places),
            emplacement=(emplacement or "").strip() or None,
            inscription_en_ligne=1 if inscription_en_ligne else 0,
            par_equipes=1 if par_equipes else 0,
            taille_equipe=_int_ou_none(taille_equipe) if par_equipes else None,
        )
    finally:
        conn.close()
    journal.journaliser(
        request, "tournois", "tournoi_modifie", objet=nom, ref=str(id_tournoi),
    )
    return RedirectResponse(f"/tournoi/{id_tournoi}/gerer", status_code=303)


@router.get("/tournoi/{id_tournoi:int}/dupliquer")
def dupliquer_formulaire(request: Request, id_tournoi: int, _=Depends(exiger_jeton)):
    """Formulaire de duplication : seul l'horaire change (le reste est recopié)."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
    finally:
        conn.close()
    if t is None:
        return RedirectResponse("/tournois", status_code=303)
    return templates.TemplateResponse(
        request, "tournoi_dupliquer.html",
        {"t": t, "valeur_date": services.iso_utc_vers_datetime_local(t["date_heure"])},
    )


@router.post("/tournoi/{id_tournoi:int}/dupliquer")
def dupliquer_action(request: Request, id_tournoi: int,
                     _=Depends(exiger_jeton), date_heure: str = Form("")):
    """Crée la copie au nouvel horaire (état brouillon) puis ouvre sa gestion."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        nouveau = services.dupliquer_tournoi(
            conn, id_tournoi, local_vers_utc_iso(date_heure.strip() or None)
        )
    finally:
        conn.close()
    if nouveau is None:
        return RedirectResponse("/tournois", status_code=303)
    journal.journaliser(
        request, "tournois", "tournoi_cree",
        objet=t["nom"] if t else None, ref=str(nouveau),
    )
    return RedirectResponse(f"/tournoi/{nouveau}/gerer", status_code=303)


@router.post("/tournoi/{id_tournoi:int}/etat")
def changer_etat_action(request: Request, id_tournoi: int,
                        _=Depends(exiger_jeton), etat: str = Form("")):
    """Effectue une transition d'état (ouvrir/fermer les inscriptions, terminer)."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        res = services.changer_etat(conn, id_tournoi, etat.strip())
    finally:
        conn.close()
    journal.journaliser(
        request, "tournois", "tournoi_etat_change",
        objet=f"{t['nom']} → {etat.strip()}" if t else etat.strip(),
        ref=str(id_tournoi), ok=bool(res), detail=None if res else "transition_refusee",
    )
    return RedirectResponse(f"/tournoi/{id_tournoi}/gerer", status_code=303)


@router.post("/tournoi/{id_tournoi:int}/participant")
async def ajouter_participant_action(request: Request, id_tournoi: int,
                                     _=Depends(exiger_jeton), pseudo: str = Form("")):
    """Ajout manuel d'un participant/équipe (bénévole ; membres via `membre_<n>`)."""
    form = await request.form()
    membres = _membres_du_formulaire(form)
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        services.ajouter_participant(conn, id_tournoi, pseudo, membres)
    finally:
        conn.close()
    # JAMAIS le pseudo/nom d'équipe (§8) : objet = le tournoi concerné, pas qui
    # y a été ajouté — la base tournoi.db garde qui, et elle seule.
    journal.journaliser(
        request, "tournois", "participant_ajoute",
        objet=t["nom"] if t else None, ref=str(id_tournoi),
    )
    return RedirectResponse(f"/tournoi/{id_tournoi}/gerer", status_code=303)


@router.post("/tournoi/{id_tournoi:int}/participant/{id_inscription:int}/supprimer")
def supprimer_participant_action(request: Request, id_tournoi: int,
                                 id_inscription: int, _=Depends(exiger_jeton)):
    """Retire un participant d'un tournoi (bénévole)."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        services.supprimer_participant(conn, id_inscription)
    finally:
        conn.close()
    journal.journaliser(
        request, "tournois", "participant_supprime",
        objet=t["nom"] if t else None, ref=str(id_tournoi),
    )
    return RedirectResponse(f"/tournoi/{id_tournoi}/gerer", status_code=303)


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
    if t["mode_scoring"] != "high_score":
        return RedirectResponse(f"/tournoi/{id_tournoi}/gerer", status_code=303)
    return templates.TemplateResponse(
        request, "tournoi_scores.html", {"t": t, "lignes": lignes, "enregistre": False}
    )


@router.post("/tournoi/{id_tournoi:int}/scores")
async def scores_action(request: Request, id_tournoi: int, _=Depends(exiger_jeton)):
    """
    Enregistre les scores saisis. Les champs du formulaire sont nommés
    `score_<id_inscription>` (vide = score effacé/non saisi).
    """
    form = await request.form()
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
        if t and t["mode_scoring"] == "high_score":
            services.enregistrer_scores_high_score(conn, id_tournoi, scores)
        lignes = services.lignes_high_score(conn, id_tournoi) if t else []
    finally:
        conn.close()
    if t is None:
        return RedirectResponse("/tournois", status_code=303)
    journal.journaliser(
        request, "tournois", "tournoi_resultats_saisis",
        objet=t["nom"], ref=str(id_tournoi),
    )
    return templates.TemplateResponse(
        request, "tournoi_scores.html", {"t": t, "lignes": lignes, "enregistre": True}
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
        contexte = _contexte_rondes(conn, t)
    finally:
        conn.close()
    return templates.TemplateResponse(request, "tournoi_rondes.html", contexte)


@router.post("/tournoi/{id_tournoi:int}/rondes/{ronde:int}/resultats")
async def rondes_resultats(request: Request, id_tournoi: int, ronde: int,
                           _=Depends(exiger_jeton)):
    """
    Enregistre les résultats d'une ronde. En BO3 : manches gagnées (champs
    `ma_<id>`/`mb_<id>`, vainqueur déduit, nul autorisé). Sinon : vainqueur
    direct (champs `res_<id_rencontre>` ∈ {a,b,nul}).
    """
    form = await request.form()
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        if t is None:
            return RedirectResponse("/tournois", status_code=303)
        if t["bo3"]:
            services.enregistrer_manches(conn, id_tournoi, ronde,
                                         _parser_manches(form), autoriser_nul=True)
        else:
            resultats = {int(c.removeprefix("res_")): (str(v).strip() or None)
                         for c, v in form.items()
                         if c.startswith("res_") and c.removeprefix("res_").isdigit()}
            services.enregistrer_resultats_suisse(conn, id_tournoi, ronde, resultats)
        contexte = _contexte_rondes(conn, t, message=("succes", "Résultats enregistrés."))
    finally:
        conn.close()
    journal.journaliser(
        request, "tournois", "tournoi_resultats_saisis",
        objet=f"{t['nom']} — ronde {ronde}", ref=str(id_tournoi),
    )
    return templates.TemplateResponse(request, "tournoi_rondes.html", contexte)


@router.post("/tournoi/{id_tournoi:int}/rondes/suivante")
def rondes_suivante(request: Request, id_tournoi: int, _=Depends(exiger_jeton)):
    """Génère la ronde suivante (si la courante est complète et qu'il en reste)."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        if t is None:
            return RedirectResponse("/tournois", status_code=303)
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
        contexte = _contexte_arbre(conn, t)
    finally:
        conn.close()
    return templates.TemplateResponse(request, "tournoi_arbre.html", contexte)


@router.post("/tournoi/{id_tournoi:int}/arbre/{tour:int}/resultats")
async def arbre_resultats(request: Request, id_tournoi: int, tour: int,
                          _=Depends(exiger_jeton)):
    """
    Enregistre les vainqueurs d'un tour. En BO3 : manches gagnées (`ma_`/`mb_`,
    pas de nul → égalité = pas de vainqueur). Sinon : vainqueur direct
    (`res_<id_rencontre>` ∈ {a,b}).
    """
    form = await request.form()
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        if t is None:
            return RedirectResponse("/tournois", status_code=303)
        if t["bo3"]:
            services.enregistrer_manches(conn, id_tournoi, tour,
                                         _parser_manches(form), autoriser_nul=False)
        else:
            # Pas de match nul en élimination : on n'accepte que 'a' ou 'b'.
            resultats = {int(c.removeprefix("res_")): (str(v).strip() if str(v).strip() in ("a", "b") else None)
                         for c, v in form.items()
                         if c.startswith("res_") and c.removeprefix("res_").isdigit()}
            services.enregistrer_resultats_suisse(conn, id_tournoi, tour, resultats)
        contexte = _contexte_arbre(conn, t, message=("succes", "Résultats enregistrés."))
    finally:
        conn.close()
    journal.journaliser(
        request, "tournois", "tournoi_resultats_saisis",
        objet=f"{t['nom']} — tour {tour}", ref=str(id_tournoi),
    )
    return templates.TemplateResponse(request, "tournoi_arbre.html", contexte)


@router.post("/tournoi/{id_tournoi:int}/arbre/suivant")
def arbre_suivant(request: Request, id_tournoi: int, _=Depends(exiger_jeton)):
    """Génère le tour suivant de l'arbre (vainqueurs du tour courant appariés)."""
    conn = get_connection()
    try:
        t = services.get_tournoi(conn, id_tournoi)
        if t is None:
            return RedirectResponse("/tournois", status_code=303)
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
    return templates.TemplateResponse(request, "tournoi_arbre.html", contexte)
