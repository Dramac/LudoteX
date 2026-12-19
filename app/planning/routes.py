"""
Routes du module « Planning bénévole ».

CONVENTIONS (alignées sur le reste de l'app)
--------------------------------------------
- Pages servies par Jinja2 (`app.templating.templates`), gabarits `planning_*.html`.
- Trois niveaux d'accès (docs/conception-planning.md §3) :
  - PUBLIC : entrée /planning, formulaire de collecte, vue publiée, « mon planning ».
  - BUREAU OU ADMIN (mot de passe, `app.admin_auth`) : trame, besoins,
    préremplissage, édition de la grille, états, exports. Garde `_garde`
    (`admin_auth.bureau_ou_admin`, lot bureau-2 ; redirige vers /admin si non
    connecté). La session bureau se lit par `admin_auth`, jamais par une
    requête de ce module vers la base de prêt.
  - ADMIN SEUL : la PURGE d'une édition (arbitrage 4 de la série bureau :
    le bureau consulte et ajuste, l'administrateur purge). Garde
    `_garde_admin`, qui EST `routes/admin.py::_garde` : même refus partout
    (un bureau va vers `/admin?refus=reserve`), aucune règle recopiée.
- Connexion à la base SÉPARÉE du planning via `app.planning.db.get_connection`,
  toujours ouverte/fermée dans un try/finally.

CARTE DES URL
-------------
    /planning                                  entrée publique (planning publié)
    /planning/collecte/{ev}                    formulaire de souhaits (+ ?code=)
    /planning/collecte/{ev}/merci              confirmation (affiche le code)
    /planning/mon                              « mon planning » (?code=)
    /planning/admin                 [bureau]   liste des événements + création + démo
    /planning/admin/{ev}            [bureau]   gestion d'un événement (tout-en-un)
    /planning/admin/{ev}/...        [bureau]   actions POST (trame, besoins, grille…)
    /planning/admin/{ev}/export.xlsx|pdf [bureau] exports
    /planning/admin/{ev}/purger     [admin]    purge (confirmation, puis effacement)

GESTES DÉFINITIFS (série admin, lot 12)
---------------------------------------
Purger une édition, supprimer un poste ou un créneau : un GET affiche une page
de confirmation (des nombres, jamais un nom de bénévole) sans rien écrire ni
journaliser ; le POST n'agit qu'avec `confirmation=oui`, sinon la page revient
en 400 avec un message `role="alert"`, rien d'effacé ni de journalisé. Le
JavaScript n'est plus une garde : il n'y a plus de `confirm()`. « Générer le
planning » ne demande la case que s'il existe des affectations non
verrouillées à recalculer (voir `admin_prefiller`).
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime
from io import BytesIO
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response
from starlette.datastructures import FormData

from app import admin_auth, admin_menu, envois, journal
from app.planning import demo, exports, services
from app.planning.db import get_connection
from app.services import FUSEAU_LOCAL, nom_association, theme_association
from app.routes.admin import _garde as _garde_admin  # purge : admin seul
from app.templating import templates

router = APIRouter(tags=["planning"])


def _garde(request: Request):
    """
    Garde du module, ouverte au BUREAU (lot bureau-2) : None pour une session
    bureau ou admin, sinon la redirection vers la connexion. Les deux routes
    de purge appellent `_garde_admin` à sa place.
    """
    if not admin_auth.bureau_ou_admin(request):
        return RedirectResponse("/admin", status_code=303)
    return None


def _int(v, defaut=0) -> int:
    try:
        return int(str(v).strip())
    except (ValueError, TypeError):
        return defaut


def _objet_case(conn, ev: int, id_creneau: int, id_poste: int | None) -> str | None:
    """
    Libellé lisible d'une case (poste × créneau) pour le journal — JAMAIS un
    nom de bénévole (§8, base séparée avec purge RGPD propre au planning).
    """
    creneau = services.get_creneau(conn, id_creneau)
    if creneau is None:
        return None
    poste_nom = None
    if id_poste is not None:
        poste = next(
            (p for p in services.lister_postes(conn, ev) if p["id_poste"] == id_poste),
            None,
        )
        poste_nom = poste["nom"] if poste else None
    label = poste_nom or creneau.get("libelle") or "créneau"
    jour = creneau.get("libelle_jour") or ""
    return f"{label} — {jour}" if jour else label


# ===========================================================================
# PUBLIC — entrée, collecte, vue publiée, mon planning
# ===========================================================================
@router.get("/planning")
def public(request: Request):
    """
    Entrée publique : montre le planning PUBLIÉ (lecture seule) s'il existe, et
    propose le lien de collecte si une édition est en phase de collecte.
    """
    conn = get_connection()
    try:
        publie = services.evenement_publie(conn)
        grille = services.construire_grille(conn, publie["id_evenement"]) if publie else None
        # Événement le plus récent encore en collecte (pour le lien « déclarer »).
        collecte = next(
            (e for e in services.lister_evenements(conn) if e["etat"] == "collecte"),
            None,
        )
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "planning_public.html",
        {"publie": publie, "grille": grille, "collecte": collecte},
    )


@router.get("/planning/aide")
def aide(request: Request):
    """Aide / mode d'emploi du module planning (publique)."""
    return templates.TemplateResponse(request, "planning_aide.html", {})


# Messages d'échec du formulaire de collecte, par `raison` renvoyée par
# `services.enregistrer_souhaits`. Deux absences volontaires :
# - "fermee" : le gabarit affiche DÉJÀ « La collecte est fermée pour cet
#   événement. » dès que `ev.etat != "collecte"`, et masque le formulaire.
#   Ajouter un second message dirait deux fois la même chose.
# - "introuvable" : il n'y a plus d'événement à afficher, donc pas de page où
#   poser un message — la route redirige vers /planning, comme le fait déjà
#   `collecte_form` dans le même cas.
_MESSAGES_COLLECTE = {
    "nom_vide": "Merci d'indiquer votre nom (ou un pseudo) avant d'envoyer.",
    "occupe": (
        "Votre réponse n'a pas pu être enregistrée : plusieurs personnes "
        "répondaient exactement en même temps. Rien n'a été perdu — vos "
        "réponses sont toujours là, appuyez de nouveau sur « Envoyer mes "
        "souhaits »."
    ),
}


def _rendre_collecte(request: Request, conn, evenement, *, code, benevole,
                     dispos, prefs, erreur=None, status_code=200):
    """
    Rend le formulaire de souhaits — POINT DE RENDU COMMUN au GET et au POST.

    Factorisé parce que le POST doit désormais RÉAFFICHER le formulaire en cas
    d'échec (et non plus rediriger vers une page vierge) : sans ce point unique,
    le regroupement des créneaux par jour existerait en deux exemplaires, à
    tenir en accord — le genre de duplication qui finit par diverger.

    `benevole` n'a pas besoin d'être une ligne de la base : le gabarit ne lit
    que `nom`/`contact`/`max_heures`/`note`, donc le POST y passe simplement ce
    que la personne vient de saisir, et le formulaire se retrouve rempli comme
    elle l'avait laissé.
    """
    ev_id = evenement["id_evenement"]
    postes = services.lister_postes(conn, ev_id)
    creneaux = services.lister_creneaux(conn, ev_id)
    # Regroupe les créneaux par jour pour l'affichage, dans l'ordre CHRONOLOGIQUE
    # (premier créneau de chaque jour), pas alphabétique — voir
    # services.jours_chronologiques (même logique que construire_grille).
    idx: dict[str, dict] = {
        lib: {"libelle": lib, "creneaux": []} for lib in services.jours_chronologiques(creneaux)
    }
    for c in creneaux:
        idx[c["libelle_jour"]]["creneaux"].append(c)
    return templates.TemplateResponse(
        request, "planning_collecte.html",
        {"ev": evenement, "postes": postes, "jours": list(idx.values()),
         "benevole": benevole, "dispos": dispos, "prefs": prefs,
         "niveaux": services.NIVEAUX_PREFERENCE, "code": code or "",
         "erreur": erreur},
        status_code=status_code,
    )


@router.get("/planning/collecte/{ev:int}")
def collecte_form(request: Request, ev: int, code: str = ""):
    """Formulaire de souhaits. Avec `?code=`, recharge une réponse pour l'éditer."""
    conn = get_connection()
    try:
        evenement = services.get_evenement(conn, ev)
        if evenement is None:
            return RedirectResponse("/planning", status_code=303)
        benevole = services.get_benevole_par_code(conn, code, ev) if code else None
        dispos = services.dispos_du_benevole(conn, benevole["id_benevole"]) if benevole else set()
        prefs = services.prefs_du_benevole(conn, benevole["id_benevole"]) if benevole else {}
        return _rendre_collecte(
            request, conn, evenement,
            code=code, benevole=benevole, dispos=dispos, prefs=prefs,
        )
    finally:
        conn.close()


@router.post("/planning/collecte/{ev:int}")
def collecte_post(request: Request, ev: int,
                  form: FormData = Depends(envois.formulaire)):
    """
    Enregistre (ou met à jour) la réponse d'un bénévole, puis confirme.

    EN CAS D'ÉCHEC, le formulaire est RÉAFFICHÉ avec un message et la saisie
    intacte. Il redirigeait auparavant vers un formulaire vierge, sans un mot :
    la personne perdait son nom, son contact, toutes ses cases de disponibilité
    et ses préférences par poste — le formulaire le plus long du site — sans
    comprendre pourquoi. C'était atteignable sans le moindre accès simultané
    (nom laissé vide, ou questionnaire fermé par le bureau entre l'ouverture de
    la page et l'envoi) et contredisait frontalement la règle « ne jamais
    bloquer : message + rattrapage en un tap » (spec §2).
    """
    nom = form.get("nom", "")
    contact = form.get("contact", "")
    note = form.get("note", "")
    max_heures = form.get("max_heures", "")
    code = form.get("code", "") or None
    dispos = {_int(v) for v in form.getlist("dispo")}
    preferences = {}
    for cle in form.keys():
        if cle.startswith("pref_"):
            niveau = form.get(cle)
            if niveau:
                preferences[_int(cle.removeprefix("pref_"))] = niveau

    conn = get_connection()
    try:
        try:
            r = services.enregistrer_souhaits(
                conn, ev, nom, contact=contact, max_heures=max_heures, note=note,
                dispos=dispos, preferences=preferences, code_modif=code,
            )
        except sqlite3.OperationalError as erreur:
            # Seul un CONFLIT D'ACCÈS se traduit en message ; une base illisible
            # ou un disque plein reste une vraie erreur, et la page 500 de
            # main.py (avec sa trace au journal) est alors la bonne réponse.
            # Même règle et même formulation que routes/pret.py::_sans_conflit.
            if "lock" not in str(erreur).lower() and "busy" not in str(erreur).lower():
                raise
            r = {"ok": False, "raison": "occupe", "code": None}

        if r["ok"]:
            return RedirectResponse(
                f"/planning/collecte/{ev}/merci?code={r['code']}", status_code=303
            )

        evenement = services.get_evenement(conn, ev)
        if evenement is None:
            return RedirectResponse("/planning", status_code=303)
        return _rendre_collecte(
            request, conn, evenement,
            code=code,
            # La saisie telle qu'elle vient d'être envoyée, pas la ligne en
            # base : c'est ce que la personne s'attend à retrouver à l'écran.
            benevole={"nom": nom, "contact": contact,
                      "max_heures": max_heures, "note": note},
            dispos=dispos, prefs=preferences,
            erreur=_MESSAGES_COLLECTE.get(r.get("raison")),
            status_code=400,
        )
    finally:
        conn.close()


@router.get("/planning/collecte/{ev:int}/merci")
def collecte_merci(request: Request, ev: int, code: str = ""):
    """Confirmation : affiche le code de modification (filet de sécurité)."""
    conn = get_connection()
    try:
        evenement = services.get_evenement(conn, ev)
        benevole = services.get_benevole_par_code(conn, code, ev) if code else None
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "planning_collecte_ok.html",
        {"ev": evenement, "code": code, "benevole": benevole},
    )


@router.get("/planning/mon")
def mon_planning(request: Request, code: str = ""):
    """
    « Mon planning » : à partir du code de modification, montre les affectations
    du bénévole si l'événement est publié, sinon un rappel de ses souhaits.
    """
    conn = get_connection()
    try:
        benevole = services.get_benevole_par_code(conn, code) if code else None
        evenement = mon = None
        if benevole:
            evenement = services.get_evenement(conn, benevole["id_evenement"])
            mon = services.planning_du_benevole(conn, benevole["id_benevole"])
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "planning_mon.html",
        {"benevole": benevole, "ev": evenement, "mon": mon, "code": code},
    )


@router.get("/planning/mon.ics")
def mon_planning_ics(code: str = ""):
    """
    Télécharge tout « mon planning » au format iCalendar (.ics) — « Ajouter
    tout mon planning à mon agenda ». Public, sans donnée personnelle.
    404 si code invalide ou aucune affectation (jamais d'erreur brute).
    """
    # Le nom de l'association vit dans la base de PRÊT : c'est la route qui va
    # le chercher et le transmet, jamais le service (voir
    # `ical_planning_benevole`).
    asso = nom_association()
    conn = get_connection()
    try:
        benevole = services.get_benevole_par_code(conn, code) if code else None
        ics = (services.ical_planning_benevole(
                   conn, benevole["id_benevole"], nom_association=asso)
               if benevole else None)
    finally:
        conn.close()
    if ics is None:
        return Response(status_code=404)
    return Response(
        content=ics,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="mon-planning.ics"'},
    )


# ===========================================================================
# ADMIN — liste des événements, création, démo
# ===========================================================================
@router.get("/planning/admin")
def admin_liste(request: Request):
    if (r := _garde(request)) is not None:
        return r
    conn = get_connection()
    try:
        evenements = services.lister_evenements(conn)
        # Compte des réponses par événement (pour l'aperçu).
        for e in evenements:
            e["nb_reponses"] = services.compter_reponses(conn, e["id_evenement"])
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "planning_admin.html",
        {"evenements": evenements, "message": request.query_params.get("msg"),
         "titre_page": admin_menu.ENTREES["planning"].libelle},
    )


@router.post("/planning/admin/creer")
def admin_creer(
    request: Request,
    nom: str = Form(""),
    source: str = Form(""),
    date_debut: str = Form(""),
):
    if (r := _garde(request)) is not None:
        return r
    conn = get_connection()
    try:
        id_source = int(source) if source.strip().isdigit() else None
        if id_source is not None and services.get_evenement(conn, id_source) is None:
            id_source = None  # source invalide/disparue : jamais bloquant

        if id_source is None:
            ev = services.creer_evenement(conn, nom)
        else:
            decalage = _decalage_depuis_saisie(conn, id_source, date_debut)
            ev = services.dupliquer_trame(conn, id_source, nom, decalage)
    finally:
        conn.close()
    return RedirectResponse(f"/planning/admin/{ev}", status_code=303)


def _decalage_depuis_saisie(conn, id_source: int, date_debut: str) -> int:
    """
    Calcule le décalage (en jours) entre le 1er jour de la trame source et la
    date saisie pour la nouvelle édition. Repli sur 0 (recopie verbatim) si la
    saisie est absente/invalide ou si la source n'a aucun créneau — jamais
    bloquant.
    """
    if not date_debut:
        return 0
    try:
        cible = date.fromisoformat(date_debut)
    except ValueError:
        return 0

    creneaux = services.lister_creneaux(conn, id_source)
    if not creneaux:
        return 0
    premier_debut = min(c["debut"] for c in creneaux)
    try:
        origine = datetime.fromisoformat(premier_debut).astimezone(FUSEAU_LOCAL).date()
    except (ValueError, TypeError):
        return 0
    return (cible - origine).days


@router.post("/planning/admin/demo")
def admin_demo(request: Request):
    """Crée un événement de DÉMONSTRATION (reproduit le tableur du bureau)."""
    if (r := _garde(request)) is not None:
        return r
    conn = get_connection()
    try:
        ev = demo.creer_demo(conn)
    finally:
        conn.close()
    return RedirectResponse(f"/planning/admin/{ev}", status_code=303)


# ===========================================================================
# ADMIN — gestion d'un événement (écran tout-en-un)
# ===========================================================================
_INTROUVABLE = "Planning introuvable : il a sans doute déjà été purgé. Rien n'a été modifié."


def _page_gerer(request: Request, conn, evenement: dict, *, message=None,
                erreur_generer=None, status_code=200):
    """
    Rend l'écran de gestion — point de rendu commun au GET et au refus de
    « Générer le planning » (case non cochée), qui réaffiche la page en 400.
    """
    ev = evenement["id_evenement"]
    return templates.TemplateResponse(
        request, "planning_gerer.html",
        {"ev": evenement, "postes": services.lister_postes(conn, ev),
         "creneaux_service": services.lister_creneaux(conn, ev, "poste"),
         "besoins": services.matrice_besoins(conn, ev),
         "benevoles": services.lister_benevoles(conn, ev),
         "grille": services.construire_grille(conn, ev),
         "couverture": services.analyser_couverture(conn, ev),
         "affectations_libres": services.compter_affectations_libres(conn, ev),
         "message": message, "erreur_generer": erreur_generer},
        status_code=status_code,
    )


@router.get("/planning/admin/{ev:int}")
def admin_gerer(request: Request, ev: int):
    if (r := _garde(request)) is not None:
        return r
    conn = get_connection()
    try:
        evenement = services.get_evenement(conn, ev)
        if evenement is None:
            return RedirectResponse("/planning/admin", status_code=303)
        return _page_gerer(request, conn, evenement,
                           message=request.query_params.get("msg"))
    finally:
        conn.close()


def _retour(ev: int, msg: str | None = None, retour: str = "") -> RedirectResponse:
    """Redirige vers `retour` (s'il est fourni et interne), sinon vers la grille."""
    from urllib.parse import quote

    if retour.startswith("/planning/"):
        if msg:
            retour += ("&" if "?" in retour else "?") + f"msg={quote(msg)}"
        return RedirectResponse(retour, status_code=303)
    url = f"/planning/admin/{ev}"
    if msg:
        url += f"?msg={quote(msg)}"
    return RedirectResponse(url, status_code=303)


@router.post("/planning/admin/{ev:int}/poste")
def admin_poste(request: Request, ev: int, nom: str = Form(""),
                experience: str = Form("")):
    if (r := _garde(request)) is not None:
        return r
    conn = get_connection()
    try:
        if nom.strip():
            services.ajouter_poste(conn, ev, nom, demande_experience=bool(experience))
    finally:
        conn.close()
    return _retour(ev)


def _objet_a_supprimer(conn, ev: int, objet: str, ident: int) -> dict | None:
    """
    Le poste ou le créneau `ident` S'IL appartient à l'édition `ev`, mis en
    forme pour la page de confirmation commune ; None sinon.
    """
    if objet == "poste":
        poste = next((p for p in services.lister_postes(conn, ev) if p["id_poste"] == ident),
                     None)
        if poste is None:
            return None
        return {"objet": "poste", "id": ident, "nom": f"le poste « {poste['nom']} »",
                "titre": f"Supprimer le poste « {poste['nom']} »"}
    creneau = services.get_creneau(conn, ident)
    if creneau is None or creneau["id_evenement"] != ev:
        return None
    horaire = f"{creneau['libelle_jour']} {_plage(creneau['debut'], creneau['fin'])}"
    quoi = (f"la tâche « {creneau['libelle'] or 'Tâche'} » ({horaire})"
            if creneau["type"] == "tache" else f"le créneau {horaire}")
    return {"objet": "creneau", "id": ident, "nom": quoi, "titre": f"Supprimer {quoi}"}


def _plage(debut: str, fin: str) -> str:
    """« 10h – 12h » en heure locale, par la fonction des gabarits (un seul domicile)."""
    return templates.env.globals["plage_locale"](debut, fin)


def _page_supprimer(request: Request, conn, evenement: dict, cible: dict, *,
                    erreur=None, status_code=200):
    return templates.TemplateResponse(
        request, "planning_supprimer.html",
        {"ev": evenement, "cible": cible, "erreur": erreur,
         "bilan": services.bilan_suppression(conn, cible["objet"], cible["id"])},
        status_code=status_code,
    )


def _supprimer(request: Request, ev: int, objet: str, ident: int, confirmation: str | None):
    """
    Appelée APRÈS la garde, que chaque route porte en propre (le test des
    gardes la lit dans la fonction de la route).
    GET (confirmation is None) : la page, rien d'écrit. POST : la suppression,
    seulement avec `confirmation=oui`. Ni l'un ni le refus ne se journalisent
    (la suppression ne l'était pas avant ce lot : rien de neuf au journal).
    """
    conn = get_connection()
    try:
        evenement = services.get_evenement(conn, ev)
        if evenement is None:
            return RedirectResponse("/planning/admin", status_code=303)
        cible = _objet_a_supprimer(conn, ev, objet, ident)
        if cible is None:
            return _retour(ev, ("Poste" if objet == "poste" else "Créneau")
                           + " introuvable : il a sans doute déjà été supprimé. "
                             "Rien n'a été modifié.")
        if confirmation is None:
            return _page_supprimer(request, conn, evenement, cible)
        if confirmation != "oui":
            return _page_supprimer(
                request, conn, evenement, cible, status_code=400,
                erreur="Cochez la case pour confirmer : rien n'a été supprimé.")
        if objet == "poste":
            services.supprimer_poste(conn, ident)
        else:
            services.supprimer_creneau(conn, ident)
    finally:
        conn.close()
    return _retour(ev, f"Supprimé : {cible['nom']}.")


@router.get("/planning/admin/{ev:int}/poste/{id_poste:int}/supprimer")
def admin_poste_suppr_page(request: Request, ev: int, id_poste: int):
    if (r := _garde(request)) is not None:
        return r
    return _supprimer(request, ev, "poste", id_poste, None)


@router.post("/planning/admin/{ev:int}/poste/{id_poste:int}/supprimer")
def admin_poste_suppr(request: Request, ev: int, id_poste: int,
                      confirmation: str = Form("")):
    if (r := _garde(request)) is not None:
        return r
    return _supprimer(request, ev, "poste", id_poste, confirmation)


@router.post("/planning/admin/{ev:int}/creneau")
def admin_creneau(request: Request, ev: int, libelle_jour: str = Form(""),
                  debut: str = Form(""), fin: str = Form(""),
                  type_creneau: str = Form("poste"), libelle: str = Form("")):
    if (r := _garde(request)) is not None:
        return r
    conn = get_connection()
    try:
        cr = services.ajouter_creneau(conn, ev, libelle_jour, debut, fin,
                                      type_creneau=type_creneau, libelle=libelle)
        msg = None if cr else "Créneau ignoré : horaires invalides."
    finally:
        conn.close()
    return _retour(ev, msg)


@router.get("/planning/admin/{ev:int}/creneau/{id_creneau:int}/supprimer")
def admin_creneau_suppr_page(request: Request, ev: int, id_creneau: int):
    if (r := _garde(request)) is not None:
        return r
    return _supprimer(request, ev, "creneau", id_creneau, None)


@router.post("/planning/admin/{ev:int}/creneau/{id_creneau:int}/supprimer")
def admin_creneau_suppr(request: Request, ev: int, id_creneau: int,
                        confirmation: str = Form("")):
    if (r := _garde(request)) is not None:
        return r
    return _supprimer(request, ev, "creneau", id_creneau, confirmation)


@router.post("/planning/admin/{ev:int}/besoins")
def admin_besoins(request: Request, ev: int,
                  form: FormData = Depends(envois.formulaire)):
    """Enregistre toute la matrice de besoins (champs `b_{creneau}_{poste}`)."""
    if (r := _garde(request)) is not None:
        return r
    conn = get_connection()
    try:
        for cle in form.keys():
            if cle.startswith("b_"):
                _, c, p = cle.split("_")
                services.definir_besoin(conn, int(c), int(p), _int(form.get(cle)))
    finally:
        conn.close()
    return _retour(ev, "Besoins enregistrés.")


@router.post("/planning/admin/{ev:int}/prefiller")
def admin_prefiller(request: Request, ev: int, confirmation: str = Form("")):
    """
    Génère le brouillon. IMMÉDIAT tant qu'aucune affectation non verrouillée
    n'existe (rien à perdre : c'est la première génération, ou tout est
    verrouillé). Sinon `confirmation=oui` est exigée — la case est dans le
    formulaire et dit combien d'affectations seront recalculées : sans elle,
    la page revient (400), rien n'est recalculé ni journalisé. Le compte se
    lit AU MOMENT DE L'ENVOI : une affectation posée entre-temps dans un autre
    onglet fait revenir la case.
    """
    if (r := _garde(request)) is not None:
        return r
    conn = get_connection()
    try:
        evenement = services.get_evenement(conn, ev)
        if evenement is None:
            return RedirectResponse("/planning/admin", status_code=303)
        libres = services.compter_affectations_libres(conn, ev)
        if libres and confirmation != "oui":
            return _page_gerer(
                request, conn, evenement, status_code=400,
                erreur_generer=("Cochez la case pour confirmer : rien n'a été recalculé. "
                                "Pour garder une affectation, verrouillez-la d'abord."))
        bilan = services.prefiller(conn, ev)
    finally:
        conn.close()
    msg = (f"Préremplissage : {bilan['places']} affectation(s), "
           f"{bilan['cases_completes']}/{bilan['cases_total']} cases complètes.")
    # `detail` n'est conservé que si `ok` est faux (§3) : le bilan chiffré,
    # utile même en succès, va donc dans `objet`.
    nom = evenement["nom"] if evenement else "Planning"
    journal.journaliser(
        request, "planning", "planning_genere",
        objet=(f"{nom} — {bilan['places']} affectations, "
               f"{bilan['cases_completes']}/{bilan['cases_total']} cases"),
        ref=str(ev),
    )
    return _retour(ev, msg)


@router.post("/planning/admin/{ev:int}/affecter")
def admin_affecter(request: Request, ev: int, id_creneau: int = Form(...),
                   id_poste: str = Form(""), id_benevole: int = Form(...),
                   retour: str = Form("")):
    if (r := _garde(request)) is not None:
        return r
    poste = _int(id_poste) if id_poste.strip() else None
    conn = get_connection()
    try:
        objet = _objet_case(conn, ev, id_creneau, poste)
        res = services.affecter(conn, id_creneau, poste, id_benevole,
                                origine="manuel", verrouille=True)
    finally:
        conn.close()
    msg = None if res else "Ce bénévole est déjà affecté sur ce créneau."
    journal.journaliser(
        request, "planning", "planning_case_modifiee", objet=objet, ref=str(ev),
        ok=res is not None, detail=None if res else "deja_affecte",
    )
    return _retour(ev, msg, retour)


@router.post("/planning/admin/{ev:int}/affectation/{id_aff:int}/retirer")
def admin_aff_retirer(request: Request, ev: int, id_aff: int, retour: str = Form("")):
    if (r := _garde(request)) is not None:
        return r
    conn = get_connection()
    try:
        aff = services.get_affectation(conn, id_aff)
        objet = (_objet_case(conn, ev, aff["id_creneau"], aff["id_poste"])
                 if aff else None)
        services.retirer_affectation(conn, id_aff)
    finally:
        conn.close()
    journal.journaliser(
        request, "planning", "planning_case_modifiee", objet=objet, ref=str(ev),
    )
    return _retour(ev, retour=retour)


@router.post("/planning/admin/{ev:int}/affectation/{id_aff:int}/verrou")
def admin_aff_verrou(request: Request, ev: int, id_aff: int, retour: str = Form("")):
    if (r := _garde(request)) is not None:
        return r
    conn = get_connection()
    try:
        aff = services.get_affectation(conn, id_aff)
        objet = (_objet_case(conn, ev, aff["id_creneau"], aff["id_poste"])
                 if aff else None)
        services.basculer_verrou(conn, id_aff)
    finally:
        conn.close()
    journal.journaliser(
        request, "planning", "planning_case_modifiee", objet=objet, ref=str(ev),
    )
    return _retour(ev, retour=retour)


@router.post("/planning/admin/{ev:int}/affectation/{id_aff:int}/remplacer")
def admin_aff_remplacer(request: Request, ev: int, id_aff: int,
                        nouveau: int = Form(...), retour: str = Form("")):
    """Remplace le bénévole d'une affectation par un autre (même case)."""
    if (r := _garde(request)) is not None:
        return r
    conn = get_connection()
    try:
        aff = services.get_affectation(conn, id_aff)
        objet = (_objet_case(conn, ev, aff["id_creneau"], aff["id_poste"])
                 if aff else None)
        res = services.remplacer_affectation(conn, id_aff, nouveau)
    finally:
        conn.close()
    msg = None if res else "Ce bénévole est déjà affecté sur ce créneau."
    journal.journaliser(
        request, "planning", "planning_case_modifiee", objet=objet, ref=str(ev),
        ok=res is not None, detail=None if res else "deja_affecte",
    )
    return _retour(ev, msg, retour)


# ---------------------------------------------------------------------------
# Édition « au clic » : page d'une case (créneau × poste) et d'un créneau.
# « Boîte de dialogue » rendue côté serveur (POST classiques, sans JS).
# ---------------------------------------------------------------------------
@router.get("/planning/admin/{ev:int}/case/{id_creneau:int}/{id_poste:int}")
def admin_case(request: Request, ev: int, id_creneau: int, id_poste: int):
    if (r := _garde(request)) is not None:
        return r
    conn = get_connection()
    try:
        evenement = services.get_evenement(conn, ev)
        creneau = services.get_creneau(conn, id_creneau)
        poste = next((p for p in services.lister_postes(conn, ev)
                      if p["id_poste"] == id_poste), None)
        if evenement is None or creneau is None or poste is None:
            conn.close()
            return RedirectResponse(f"/planning/admin/{ev}", status_code=303)
        besoin = services.matrice_besoins(conn, ev).get((id_creneau, id_poste), 0)
        affectes = services.affectations_de_case(conn, id_creneau, id_poste)
        # Bénévoles DÉJÀ occupés sur CE créneau (quel que soit le poste) : exclus
        # des propositions (un bénévole ne peut pas tenir deux postes à la fois).
        occupes = {
            r["id_benevole"] for r in conn.execute(
                "SELECT id_benevole FROM affectations WHERE id_creneau = ?",
                (id_creneau,),
            )
        }
        # Dispo + préférence de chacun pour CE poste (chargés une fois).
        benevoles = services.lister_benevoles(conn, ev)
        info = {}
        for b in benevoles:
            bid = b["id_benevole"]
            dispo = id_creneau in services.dispos_du_benevole(conn, bid)
            niveau = services.prefs_du_benevole(conn, bid).get(id_poste)
            info[bid] = (dispo, niveau)

        def _libre(b):
            return b["id_benevole"] not in occupes

        # Proposables (disponibles, pas « surtout pas ») GROUPÉS par préférence,
        # pour voir d'un coup d'œil qui mettre en priorité sur ce créneau.
        ordre = [("prefere", "⭐ Préféré"), ("ok", "OK"),
                 (None, "Sans préférence"), ("si_vraiment", "Si nécessaire")]
        groupes = []
        for niveau, label in ordre:
            membres = [b for b in benevoles
                       if _libre(b) and info[b["id_benevole"]][0]
                       and info[b["id_benevole"]][1] == niveau]
            if membres:
                groupes.append({"label": label, "benevoles": membres})
        # Au fond : non disponibles sur ce créneau, ou ayant coché « surtout pas ».
        autres = [b for b in benevoles
                  if _libre(b) and (not info[b["id_benevole"]][0]
                                    or info[b["id_benevole"]][1] == "surtout_pas")]
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "planning_case.html",
        {"ev": evenement, "creneau": creneau, "poste": poste, "besoin": besoin,
         "affectes": affectes, "groupes": groupes, "autres": autres,
         "message": request.query_params.get("msg")},
    )


@router.get("/planning/admin/{ev:int}/creneau/{id_creneau:int}/editer")
def admin_creneau_editer(request: Request, ev: int, id_creneau: int):
    if (r := _garde(request)) is not None:
        return r
    conn = get_connection()
    try:
        evenement = services.get_evenement(conn, ev)
        creneau = services.get_creneau(conn, id_creneau)
    finally:
        conn.close()
    if evenement is None or creneau is None:
        return RedirectResponse(f"/planning/admin/{ev}", status_code=303)
    return templates.TemplateResponse(
        request, "planning_creneau.html", {"ev": evenement, "creneau": creneau}
    )


@router.post("/planning/admin/{ev:int}/creneau/{id_creneau:int}/editer")
def admin_creneau_modifier(request: Request, ev: int, id_creneau: int,
                           libelle_jour: str = Form(""), debut: str = Form(""),
                           fin: str = Form(""), libelle: str = Form("")):
    if (r := _garde(request)) is not None:
        return r
    conn = get_connection()
    try:
        ok = services.modifier_creneau(conn, id_creneau, libelle_jour=libelle_jour,
                                       debut_local=debut, fin_local=fin,
                                       libelle=libelle or None)
    finally:
        conn.close()
    return _retour(ev, None if ok else "Horaires invalides : créneau inchangé.")


@router.post("/planning/admin/{ev:int}/etat")
def admin_etat(request: Request, ev: int, etat: str = Form("")):
    if (r := _garde(request)) is not None:
        return r
    conn = get_connection()
    try:
        evenement = services.get_evenement(conn, ev)
        etat_avant = evenement["etat"] if evenement else None
        ok = services.changer_etat(conn, ev, etat)
    finally:
        conn.close()
    # Deux des trois transitions ont un nom métier propre (§2.2) ; la
    # réouverture de la collecte (brouillon -> collecte) et la dépublication
    # (publié -> brouillon) restent hors du vocabulaire fermé pour l'instant,
    # comme le tableau de la conception ne les cite pas.
    nom = evenement["nom"] if evenement else None
    if ok and etat == "publie":
        journal.journaliser(request, "planning", "planning_publie", objet=nom, ref=str(ev))
    elif ok and etat == "brouillon" and etat_avant == "collecte":
        journal.journaliser(
            request, "planning", "planning_questionnaire_ferme", objet=nom, ref=str(ev),
        )
    if not ok:
        return _retour(ev, "Ce changement d'état n'est pas possible depuis l'état actuel : "
                           "rien n'a été modifié.")
    return _retour(ev, _MESSAGES_ETAT.get((etat_avant, etat), "État mis à jour."))


# Après un changement d'état : ce qui vient de se passer et comment revenir
# en arrière (chaque transition a sa réciproque, `services.TRANSITIONS`).
_MESSAGES_ETAT = {
    ("collecte", "brouillon"): ("Questionnaire fermé : les bénévoles ne peuvent plus "
                                "répondre. Pour le rouvrir : « ↩ Rouvrir la collecte »."),
    ("brouillon", "collecte"): "Collecte rouverte : le questionnaire accepte de nouveau les réponses.",
    ("brouillon", "publie"): ("Planning publié. Pour le retirer de la page publique : "
                              "« Dépublier (→ brouillon) »."),
    ("publie", "brouillon"): "Planning dépublié : il est de nouveau en brouillon.",
}


def _page_purger(request: Request, conn, evenement: dict, *, erreur=None, status_code=200):
    return templates.TemplateResponse(
        request, "planning_purger.html",
        {"ev": evenement, "erreur": erreur,
         "bilan": services.bilan_purge(conn, evenement["id_evenement"])},
        status_code=status_code,
    )


@router.get("/planning/admin/{ev:int}/purger")
def admin_purger_page(request: Request, ev: int):
    """Confirmation de la purge : des nombres, jamais un nom ; rien d'écrit."""
    if (r := _garde_admin(request)) is not None:
        return r
    conn = get_connection()
    try:
        evenement = services.get_evenement(conn, ev)
        if evenement is None:
            return RedirectResponse(f"/planning/admin?msg={quote(_INTROUVABLE)}",
                                    status_code=303)
        return _page_purger(request, conn, evenement)
    finally:
        conn.close()


@router.post("/planning/admin/{ev:int}/purger")
def admin_purger(request: Request, ev: int, confirmation: str = Form("")):
    """
    La purge RGPD d'une édition, seulement avec `confirmation=oui` : avant le
    lot admin-12, un seul envoi sans JavaScript (le `confirm()` ignoré)
    effaçait tout. Sans la case, la page revient en 400 ; une édition déjà
    partie ramène à la liste. Ni l'un ni l'autre ne se journalise.
    """
    if (r := _garde_admin(request)) is not None:
        return r
    conn = get_connection()
    try:
        # Le nom de l'ÉDITION (« Week-end jeux 2026 »), lu avant la purge —
        # après, il n'existe plus. Jamais un nom de bénévole : cette base est
        # précisément celle qui en contient, et une trace ailleurs
        # contournerait la purge RGPD qu'on est en train d'exécuter (§8).
        evenement = services.get_evenement(conn, ev)
        if evenement is None:
            return RedirectResponse(f"/planning/admin?msg={quote(_INTROUVABLE)}",
                                    status_code=303)
        if confirmation != "oui":
            return _page_purger(
                request, conn, evenement, status_code=400,
                erreur="Cochez la case pour confirmer : rien n'a été effacé.")
        nom = evenement["nom"]
        services.purger_evenement(conn, ev)
    finally:
        conn.close()
    journal.journaliser(
        request, "planning", "planning_purge", objet=nom, ref=str(ev),
    )
    return RedirectResponse(
        f"/planning/admin?msg={quote(f'Planning « {nom} » purgé.')}", status_code=303)


@router.get("/planning/admin/{ev:int}/export.xlsx")
def admin_export_xlsx(request: Request, ev: int):
    if (r := _garde(request)) is not None:
        return r
    conn = get_connection()
    try:
        evenement = services.get_evenement(conn, ev)
        grille = services.construire_grille(conn, ev)
    finally:
        conn.close()
    contenu = exports.construire_xlsx(grille, evenement["nom"] if evenement else "Planning")
    return Response(
        content=contenu,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="planning.xlsx"'},
    )


@router.get("/planning/admin/{ev:int}/export.pdf")
def admin_export_pdf(request: Request, ev: int):
    if (r := _garde(request)) is not None:
        return r
    conn = get_connection()
    try:
        evenement = services.get_evenement(conn, ev)
        grille = services.construire_grille(conn, ev)
    finally:
        conn.close()
    # Couleur d'identité (lot 3c) : lue et transmise par la ROUTE, jamais par
    # un service du planning — invariant du projet, voir la note en tête
    # d'app/planning/exports.py. `theme_association()` ne lève jamais.
    couleur = theme_association()["couleur"]
    contenu = exports.construire_pdf(
        grille, evenement["nom"] if evenement else "Planning", couleur)
    return Response(
        content=contenu, media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="planning.pdf"'},
    )
