"""
RENDEZ-VOUS hors événement — page publique, calendrier et écrans du bureau
(série soirees, lot 1 ; `docs/conception-rendez-vous.md`).

- `/rendez-vous` (public, module de visibilité « rendez_vous », désactivé par
  défaut) : les rendez-vous à venir annoncés publiquement, par mois ; un
  annulé reste affiché, barré et dit « Annulé », jusqu'à sa date.
- `/rendez-vous/agenda.ics` (abonnement) et `/rendez-vous/{id}/agenda.ics`
  (« Ajouter à mon agenda »).
- `/admin/rendez-vous/*` (bureau) : lieux, rendez-vous réguliers, prochains
  rendez-vous (déplacer, annuler, rétablir, ajouter, supprimer), passés.
- Fréquentation (lot 2, `app/frequentation.py`) : le compteur sur la fiche
  d'un rendez-vous et, en tête de l'accueil, sur le rendez-vous en cours ;
  le total saisi sur la fiche ; le bilan `/admin/rendez-vous/bilan` et ses
  exports Excel et PDF. Rien de tout cela n'est public : ni la page
  `/rendez-vous` ni les `.ics` ne lisent ces chiffres.
- Jeux (lot 3, `app/jeux_rendez_vous.py`) : les emplacements d'un rendez-vous
  (celui du lieu, plus des ajouts), « Joué ce soir » au scan (le bouton vit
  sur `/pret/{id}` et `/jeu/{id}`, le geste ici), la liste à cocher de fin de
  rendez-vous, « Le ranger à … », et la section « Jeux » du bilan. Après
  « Joué ce soir », retour au SCANNER, caméra prête.

LA GARDE UNIQUE (`_garde`)
--------------------------
Tout ce qui écrit, et tout l'écran du bureau, appelle `_garde(request)` en
tête de fonction — et rien d'autre. Elle n'accepte aujourd'hui que la session
admin (arbitrage 11 de Simon). Le jour où un rôle « bénévole permanent »
existera (chantier à part), on changera CETTE fonction, pas les routes.

Forme retenue : celle de `routes/admin.py::_garde` (une redirection, appelée
dans le corps), et non une dépendance FastAPI. Trois raisons : le refus d'un
bureau non technicien est une redirection vers la connexion, pas une 403 ;
une dépendance n'aurait rien protégé de plus (FastAPI lit le corps d'un
formulaire AVANT de résoudre les dépendances, voir `RouteEnvoiAdmin`) ; et
c'est la forme que `tests/test_gardes_routes.py` sait reconnaître, où cette
garde est enregistrée.

Elle transmet la page demandée (`?suite=`) : la session admin dure 8 h, en
mémoire, et se perd à chaque redémarrage ; un bureau qui rouvre l'écran
pendant une soirée revient, après connexion, là où il était.

La visibilité du module ne règle QUE la page publique : les écrans du bureau
restent ouverts à l'admin même module désactivé, pour tout préparer avant de
l'ouvrir au public.

JOURNAL : un geste et un identifiant (`ref`), un nombre en `objet` au plus ;
jamais un nom de lieu, un intitulé ni un motif d'annulation. Le compteur
« + » / « − » n'est pas journalisé, ni « Joué ce soir » et son annulation
(gestes répétés, voir `journal.ACTIONS`).
"""

from __future__ import annotations

from datetime import date
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse, Response

from app import (admin_auth, exports, frequentation, jeux_rendez_vous, journal, rendez_vous,
                 services)
from app.db import get_connection
from app.modules import lire_etat_module
from app.templating import templates

router = APIRouter(tags=["rendez-vous"])
router_admin = APIRouter(prefix="/admin/rendez-vous", tags=["admin"])

MODULE = "rendez_vous"
ACCUEIL = "/admin/rendez-vous"


# ---------------------------------------------------------------------------
# La garde unique
# ---------------------------------------------------------------------------
def _garde(request: Request):
    """
    Seule garde des écrans et des écritures du module. Aujourd'hui : la
    session admin. Refus : redirection vers la connexion, qui ramènera à la
    page demandée (une lecture) ou à l'accueil du module (après un envoi de
    formulaire, dont l'adresse ne s'affiche pas).
    """
    if admin_auth.admin_connecte(request):
        return None
    suite = request.url.path
    if request.method == "GET" and request.url.query:
        suite += "?" + request.url.query
    if request.method != "GET":
        suite = ACCUEIL
    return RedirectResponse("/admin?suite=" + quote(suite, safe="/"), status_code=303)


# ---------------------------------------------------------------------------
# Messages (un code dans l'adresse, jamais un texte saisi)
# ---------------------------------------------------------------------------
MESSAGES = {
    "lieu_ajoute": "Lieu ajouté.",
    "lieu_modifie": "Lieu enregistré.",
    "lieu_archive": "Lieu archivé : il n'est plus proposé, les rendez-vous qui le portent le gardent.",
    "lieu_reactive": "Lieu réactivé.",
    "regulier_cree": "Rendez-vous régulier créé : ses rendez-vous des trois prochains mois sont prêts.",
    "regulier_modifie": "Rendez-vous régulier enregistré.",
    "regulier_recree": ("Rendez-vous régulier enregistré : ses rendez-vous à venir ont été "
                        "recréés, sauf ceux que vous aviez retouchés."),
    "regulier_archive": ("Rendez-vous régulier archivé : ses rendez-vous à venir sont retirés, "
                         "sauf ceux que vous aviez retouchés."),
    "regulier_reactive": "Rendez-vous régulier réactivé : ses rendez-vous à venir sont recréés.",
    "ajoute": "Rendez-vous ajouté.",
    "modifie": "Rendez-vous enregistré.",
    "deplace": "Rendez-vous déplacé.",
    "annule": "Rendez-vous annulé : il reste affiché, barré, avec son motif.",
    "retabli": "Rendez-vous rétabli.",
    "supprime": "Rendez-vous supprimé.",
    "rien": "Rien n'a changé.",
    "disparu": ("Ce rendez-vous n'existe plus (il a sans doute été supprimé depuis une "
                "autre page)."),
    "emplacement_ajoute": "Emplacement ajouté : ses jeux sont disponibles à ce rendez-vous.",
    "emplacement_deja": "Cet emplacement est déjà celui de ce rendez-vous : rien n'a changé.",
    "emplacement_inconnu": "Cet emplacement n'est plus proposé : choisissez-en un autre.",
    "emplacement_retire": "Emplacement retiré : ses jeux ne sont plus listés ici (les jeux déjà notés restent).",
}


def _vers(chemin: str, code: str) -> RedirectResponse:
    return RedirectResponse(f"{chemin}?ok={code}", status_code=303)


def _message(request: Request) -> str | None:
    return MESSAGES.get(request.query_params.get("ok", ""))


def _jour() -> date:
    return rendez_vous.aujourd_hui()


# ---------------------------------------------------------------------------
# Public
# ---------------------------------------------------------------------------
@router.get("/rendez-vous")
def page_publique(request: Request):
    """Les rendez-vous à venir annoncés publiquement, regroupés par mois."""
    jour = _jour()
    conn = get_connection()
    try:
        rendez_vous.preparer(conn, jour)
        liste = rendez_vous.lister(conn, depuis=jour, publics_seulement=True)
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "rendez_vous.html",
        {"mois": rendez_vous.par_mois(liste), "aujourd_hui": jour.isoformat()})


def _reponse_ics(contenu: str, nom_fichier: str) -> Response:
    return Response(content=contenu, media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{nom_fichier}"'})


@router.get("/rendez-vous/agenda.ics")
def abonnement_ics(request: Request):
    """
    L'abonnement : tous les rendez-vous publics à venir. Les annulés y
    partent en `STATUS:CANCELLED`, pour qu'un agenda abonné les retire.
    """
    jour = _jour()
    asso = services.nom_association()   # la route lit l'identité, le service la reçoit
    conn = get_connection()
    try:
        rendez_vous.preparer(conn, jour)
        liste = rendez_vous.lister(conn, depuis=jour, publics_seulement=True)
    finally:
        conn.close()
    return _reponse_ics(rendez_vous.ical(liste, asso, abonnement=True), "rendez-vous.ics")


@router.get("/rendez-vous/{id_rendez_vous:int}/agenda.ics")
def rendez_vous_ics(request: Request, id_rendez_vous: int):
    """« Ajouter à mon agenda » : un rendez-vous annoncé publiquement, sinon 404."""
    asso = services.nom_association()
    conn = get_connection()
    try:
        rdv = rendez_vous.lire(conn, id_rendez_vous)
    finally:
        conn.close()
    if rdv is None or not rdv["annonce_publique"]:
        return Response(status_code=404)
    return _reponse_ics(rendez_vous.ical([rdv], asso), f"rendez-vous-{id_rendez_vous}.ics")


# ---------------------------------------------------------------------------
# Bureau — accueil du module
# ---------------------------------------------------------------------------
@router_admin.get("")
def admin_accueil(request: Request):
    """Prochains rendez-vous (trois mois), rendez-vous réguliers, liens."""
    if (garde := _garde(request)):
        return garde
    instant = frequentation.maintenant()
    jour = instant.date()
    conn = get_connection()
    try:
        rendez_vous.preparer(conn, jour)
        en_cours = frequentation.rendez_vous_en_cours(conn, instant)
        prochains = rendez_vous.lister(conn, depuis=jour,
                                       jusqu_au=rendez_vous.horizon(jour))
        reguliers = rendez_vous.lister_reguliers(conn)
        nb_lieux = len(rendez_vous.lister_lieux(conn, actifs_seulement=True))
        etat_module = _etat_module(conn)
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "admin_rendez_vous.html",
        {"mois": rendez_vous.par_mois(prochains), "reguliers": reguliers,
         "nb_lieux": nb_lieux, "message": _message(request), "passes": False,
         "module_desactive": etat_module == "desactive", "en_cours": en_cours,
         "en_cours_aujourd_hui": jour.isoformat(), **_contexte_compteur(request)})


def _etat_module(conn) -> str:
    return lire_etat_module(conn, MODULE)


@router_admin.get("/passes")
def admin_passes(request: Request):
    """Les rendez-vous passés, du plus récent : ils porteront la fréquentation (lot 2)."""
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        passes = rendez_vous.lister(conn, avant=_jour())
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "admin_rendez_vous.html",
        {"mois": rendez_vous.par_mois(passes), "reguliers": [], "nb_lieux": None,
         "message": None, "passes": True, "module_desactive": False, "en_cours": []})


# ---------------------------------------------------------------------------
# Bureau — lieux
# ---------------------------------------------------------------------------
def _page_lieux(request: Request, *, erreurs=None, saisie=None, id_edite=None,
                status_code: int = 200):
    conn = get_connection()
    try:
        lieux = rendez_vous.lister_lieux(conn)
        emplacements = services.emplacements_actifs(conn)
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "admin_rendez_vous_lieux.html",
        {"lieux": lieux, "emplacements": emplacements, "erreurs": erreurs or {},
         "saisie": saisie or {}, "id_edite": id_edite, "message": _message(request),
         "longueur_nom": rendez_vous.LONGUEUR_NOM,
         "longueur_adresse": rendez_vous.LONGUEUR_ADRESSE},
        status_code=status_code)


@router_admin.get("/lieux")
def admin_lieux(request: Request):
    if (garde := _garde(request)):
        return garde
    return _page_lieux(request)


@router_admin.post("/lieux")
def admin_lieu_ajouter(request: Request, nom: str = Form(""), adresse: str = Form(""),
                       id_emplacement: str = Form("")):
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        ident = rendez_vous.creer_lieu(conn, nom, adresse, id_emplacement)
    except rendez_vous.SaisieRefusee as refus:
        return _page_lieux(request, erreurs=refus.erreurs, status_code=400,
                           saisie={"nom": nom, "adresse": adresse,
                                   "id_emplacement": id_emplacement})
    finally:
        conn.close()
    journal.journaliser(request, MODULE, "lieu_cree", ref=str(ident))
    return _vers(f"{ACCUEIL}/lieux", "lieu_ajoute")


@router_admin.post("/lieux/{id_lieu:int}/modifier")
def admin_lieu_modifier(request: Request, id_lieu: int, nom: str = Form(""),
                        adresse: str = Form(""), id_emplacement: str = Form("")):
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        ok = rendez_vous.modifier_lieu(conn, id_lieu, nom, adresse, id_emplacement)
    except rendez_vous.SaisieRefusee as refus:
        return _page_lieux(request, erreurs=refus.erreurs, id_edite=id_lieu, status_code=400,
                           saisie={"nom": nom, "adresse": adresse,
                                   "id_emplacement": id_emplacement})
    finally:
        conn.close()
    if ok:
        journal.journaliser(request, MODULE, "lieu_modifie", ref=str(id_lieu))
    return _vers(f"{ACCUEIL}/lieux", "lieu_modifie" if ok else "rien")


def _lieu_actif(request: Request, id_lieu: int, actif: bool):
    conn = get_connection()
    try:
        ok = rendez_vous.changer_actif_lieu(conn, id_lieu, actif)
    finally:
        conn.close()
    if ok:
        journal.journaliser(request, MODULE, "lieu_reactive" if actif else "lieu_archive",
                            ref=str(id_lieu))
    return _vers(f"{ACCUEIL}/lieux",
                 ("lieu_reactive" if actif else "lieu_archive") if ok else "rien")


@router_admin.post("/lieux/{id_lieu:int}/archiver")
def admin_lieu_archiver(request: Request, id_lieu: int):
    if (garde := _garde(request)):
        return garde
    return _lieu_actif(request, id_lieu, False)


@router_admin.post("/lieux/{id_lieu:int}/reactiver")
def admin_lieu_reactiver(request: Request, id_lieu: int):
    if (garde := _garde(request)):
        return garde
    return _lieu_actif(request, id_lieu, True)


@router_admin.post("/lieux/{id_lieu:int}/monter")
def admin_lieu_monter(request: Request, id_lieu: int):
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        rendez_vous.deplacer_lieu(conn, id_lieu, "haut")
    finally:
        conn.close()
    return RedirectResponse(f"{ACCUEIL}/lieux", status_code=303)


@router_admin.post("/lieux/{id_lieu:int}/descendre")
def admin_lieu_descendre(request: Request, id_lieu: int):
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        rendez_vous.deplacer_lieu(conn, id_lieu, "bas")
    finally:
        conn.close()
    return RedirectResponse(f"{ACCUEIL}/lieux", status_code=303)


# ---------------------------------------------------------------------------
# Bureau — rendez-vous réguliers
# ---------------------------------------------------------------------------
CHAMPS_REGULIER = ("nom", "id_lieu", "type", "heure_debut", "heure_fin", "regle",
                   "jour_semaine", "rang", "annonce_publique")


def _page_regulier(request: Request, *, regulier=None, saisie=None, erreurs=None,
                   status_code: int = 200):
    """Formulaire de création (`regulier` None) ou de modification."""
    conn = get_connection()
    try:
        lieux = rendez_vous.lister_lieux(conn, actifs_seulement=True)
        lieu_actuel = rendez_vous.lire_lieu(conn, regulier["id_lieu"]) if regulier else None
    finally:
        conn.close()
    if lieu_actuel is not None and not lieu_actuel["actif"]:
        lieux.append(dict(lieu_actuel))
    if saisie is None:
        saisie = ({c: regulier[c] for c in CHAMPS_REGULIER} if regulier else
                  {"type": rendez_vous.TYPE_DEFAUT, "regle": "chaque_semaine",
                   "annonce_publique": 1, "heure_debut": "20:00", "heure_fin": "23:00"})
    return templates.TemplateResponse(
        request, "admin_rendez_vous_regulier.html",
        {"regulier": regulier, "saisie": saisie, "erreurs": erreurs or {}, "lieux": lieux,
         "lieu_archive": lieu_actuel if lieu_actuel is not None and not lieu_actuel["actif"]
         else None,
         "types": rendez_vous.TYPES, "regles": rendez_vous.REGLES,
         "jours": rendez_vous.JOURS, "rangs": rendez_vous.RANGS,
         "longueur_nom": rendez_vous.LONGUEUR_NOM},
        status_code=status_code)


def _saisie(champs, valeurs) -> dict:
    return dict(zip(champs, valeurs))


@router_admin.get("/reguliers/nouveau")
def admin_regulier_nouveau(request: Request):
    if (garde := _garde(request)):
        return garde
    return _page_regulier(request)


@router_admin.post("/reguliers/nouveau")
def admin_regulier_creer(request: Request, nom: str = Form(""), id_lieu: str = Form(""),
                         type: str = Form(""), heure_debut: str = Form(""),
                         heure_fin: str = Form(""), regle: str = Form(""),
                         jour_semaine: str = Form(""), rang: str = Form(""),
                         annonce_publique: str = Form("")):
    if (garde := _garde(request)):
        return garde
    saisie = _saisie(CHAMPS_REGULIER, (nom, id_lieu, type, heure_debut, heure_fin, regle,
                                       jour_semaine, rang, annonce_publique))
    conn = get_connection()
    try:
        ident, crees = rendez_vous.creer_regulier(conn, saisie, jour=_jour())
    except rendez_vous.SaisieRefusee as refus:
        return _page_regulier(request, saisie=saisie, erreurs=refus.erreurs, status_code=400)
    finally:
        conn.close()
    journal.journaliser(request, MODULE, "regulier_cree", ref=str(ident),
                        objet=f"{crees} rendez-vous {services.pluriel(crees, 'créé', 'créés')}")
    return _vers(ACCUEIL, "regulier_cree")


@router_admin.get("/reguliers/{id_regulier:int}")
def admin_regulier(request: Request, id_regulier: int):
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        regulier = rendez_vous.lire_regulier(conn, id_regulier)
    finally:
        conn.close()
    if regulier is None:
        return _vers(ACCUEIL, "disparu")
    return _page_regulier(request, regulier=regulier)


@router_admin.post("/reguliers/{id_regulier:int}")
def admin_regulier_modifier(request: Request, id_regulier: int, nom: str = Form(""),
                            id_lieu: str = Form(""), type: str = Form(""),
                            heure_debut: str = Form(""), heure_fin: str = Form(""),
                            regle: str = Form(""), jour_semaine: str = Form(""),
                            rang: str = Form(""), annonce_publique: str = Form("")):
    if (garde := _garde(request)):
        return garde
    saisie = _saisie(CHAMPS_REGULIER, (nom, id_lieu, type, heure_debut, heure_fin, regle,
                                       jour_semaine, rang, annonce_publique))
    conn = get_connection()
    try:
        regulier = rendez_vous.lire_regulier(conn, id_regulier)
        bilan = rendez_vous.modifier_regulier(conn, id_regulier, saisie, jour=_jour())
    except rendez_vous.SaisieRefusee as refus:
        return _page_regulier(request, regulier=regulier, saisie=saisie,
                              erreurs=refus.erreurs, status_code=400)
    finally:
        conn.close()
    if bilan is None:
        return _vers(ACCUEIL, "disparu")
    if not bilan["change"]:
        return _vers(ACCUEIL, "rien")
    journal.journaliser(request, MODULE, "regulier_modifie", ref=str(id_regulier))
    return _vers(ACCUEIL, "regulier_recree" if bilan["retires"] or bilan["crees"]
                 else "regulier_modifie")


def _regulier_actif(request: Request, id_regulier: int, actif: bool):
    conn = get_connection()
    try:
        n = rendez_vous.changer_actif_regulier(conn, id_regulier, actif, jour=_jour())
    finally:
        conn.close()
    if n is None:
        return _vers(ACCUEIL, "rien")
    journal.journaliser(
        request, MODULE, "regulier_reactive" if actif else "regulier_archive",
        ref=str(id_regulier),
        objet=f"{n} rendez-vous "
              f"{services.pluriel(n, 'créé', 'créés') if actif else services.pluriel(n, 'retiré', 'retirés')}")
    return _vers(ACCUEIL, "regulier_reactive" if actif else "regulier_archive")


@router_admin.post("/reguliers/{id_regulier:int}/archiver")
def admin_regulier_archiver(request: Request, id_regulier: int):
    if (garde := _garde(request)):
        return garde
    return _regulier_actif(request, id_regulier, False)


@router_admin.post("/reguliers/{id_regulier:int}/reactiver")
def admin_regulier_reactiver(request: Request, id_regulier: int):
    if (garde := _garde(request)):
        return garde
    return _regulier_actif(request, id_regulier, True)


# ---------------------------------------------------------------------------
# Bureau — un rendez-vous
# ---------------------------------------------------------------------------
CHAMPS_RDV = ("date", "heure_debut", "heure_fin", "id_lieu", "type", "intitule",
              "annonce_publique")


def _page_rdv(request: Request, *, rdv=None, saisie=None, erreurs=None,
              erreur_suppression: str | None = None, status_code: int = 200,
              saisie_frequentation=None, erreurs_frequentation=None):
    """Fiche d'un rendez-vous (`rdv`), ou formulaire d'ajout d'un ponctuel."""
    conn = get_connection()
    try:
        lieux = rendez_vous.lister_lieux(conn, actifs_seulement=True)
        jeux = _contexte_jeux(request, conn, rdv) if rdv is not None else {}
    finally:
        conn.close()
    if rdv is not None and not rdv["lieu_actif"]:
        lieux.append({"id_lieu": rdv["id_lieu"], "nom": rdv["lieu_nom"], "actif": 0})
    if saisie is None:
        saisie = ({c: rdv[c] for c in CHAMPS_RDV} if rdv else
                  {"type": "intervention", "annonce_publique": 0,
                   "heure_debut": "14:00", "heure_fin": "17:00"})
    return templates.TemplateResponse(
        request, "admin_rendez_vous_fiche.html",
        {"rdv": rdv, "saisie": saisie, "erreurs": erreurs or {}, "lieux": lieux,
         "types": rendez_vous.TYPES, "message": _message(request),
         "peut_supprimer": rdv is not None and rendez_vous.peut_supprimer(rdv, _jour()),
         "erreur_suppression": erreur_suppression,
         "longueur_nom": rendez_vous.LONGUEUR_NOM,
         "longueur_motif": rendez_vous.LONGUEUR_MOTIF,
         "refus_comptage": rdv is not None and frequentation.refus_comptage(rdv),
         "saisie_frequentation": saisie_frequentation or (
             {"presents": rdv["presents"], "premieres_venues": rdv["premieres_venues"]}
             if rdv is not None else {}),
         "erreurs_frequentation": erreurs_frequentation or {},
         **jeux, **_contexte_compteur(request)},
        status_code=status_code)


@router_admin.get("/nouveau")
def admin_rdv_nouveau(request: Request):
    if (garde := _garde(request)):
        return garde
    return _page_rdv(request)


@router_admin.post("/nouveau")
def admin_rdv_ajouter(request: Request, date: str = Form(""), heure_debut: str = Form(""),
                      heure_fin: str = Form(""), id_lieu: str = Form(""),
                      type: str = Form(""), intitule: str = Form(""),
                      annonce_publique: str = Form("")):
    if (garde := _garde(request)):
        return garde
    saisie = _saisie(CHAMPS_RDV, (date, heure_debut, heure_fin, id_lieu, type, intitule,
                                  annonce_publique))
    conn = get_connection()
    try:
        ident = rendez_vous.ajouter(conn, saisie)
    except rendez_vous.SaisieRefusee as refus:
        return _page_rdv(request, saisie=saisie, erreurs=refus.erreurs, status_code=400)
    finally:
        conn.close()
    journal.journaliser(request, MODULE, "rendez_vous_ajoute", ref=str(ident))
    return _vers(f"{ACCUEIL}/{ident}", "ajoute")


def _lire_rdv(id_rendez_vous: int):
    conn = get_connection()
    try:
        return rendez_vous.lire(conn, id_rendez_vous)
    finally:
        conn.close()


@router_admin.get("/{id_rendez_vous:int}")
def admin_rdv(request: Request, id_rendez_vous: int):
    if (garde := _garde(request)):
        return garde
    rdv = _lire_rdv(id_rendez_vous)
    if rdv is None:
        return _vers(ACCUEIL, "disparu")
    return _page_rdv(request, rdv=rdv)


@router_admin.post("/{id_rendez_vous:int}/modifier")
def admin_rdv_modifier(request: Request, id_rendez_vous: int, date: str = Form(""),
                       heure_debut: str = Form(""), heure_fin: str = Form(""),
                       id_lieu: str = Form(""), type: str = Form(""),
                       intitule: str = Form(""), annonce_publique: str = Form("")):
    """Déplacer (date, heures, lieu) et modifier (type, intitulé, annonce) : un formulaire."""
    if (garde := _garde(request)):
        return garde
    saisie = _saisie(CHAMPS_RDV, (date, heure_debut, heure_fin, id_lieu, type, intitule,
                                  annonce_publique))
    conn = get_connection()
    try:
        bilan = rendez_vous.modifier(conn, id_rendez_vous, saisie)
    except rendez_vous.SaisieRefusee as refus:
        rdv = rendez_vous.lire(conn, id_rendez_vous)
        return _page_rdv(request, rdv=rdv, saisie=saisie, erreurs=refus.erreurs,
                         status_code=400)
    finally:
        conn.close()
    if bilan is None:
        return _vers(ACCUEIL, "disparu")
    if not bilan["change"]:
        return _vers(f"{ACCUEIL}/{id_rendez_vous}", "rien")
    journal.journaliser(request, MODULE,
                        "rendez_vous_deplace" if bilan["deplace"] else "rendez_vous_modifie",
                        ref=str(id_rendez_vous))
    return _vers(f"{ACCUEIL}/{id_rendez_vous}", "deplace" if bilan["deplace"] else "modifie")


@router_admin.post("/{id_rendez_vous:int}/annuler")
def admin_rdv_annuler(request: Request, id_rendez_vous: int, motif: str = Form("")):
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        ok = rendez_vous.annuler(conn, id_rendez_vous, motif)
    finally:
        conn.close()
    if ok:
        journal.journaliser(request, MODULE, "rendez_vous_annule", ref=str(id_rendez_vous))
    return _vers(f"{ACCUEIL}/{id_rendez_vous}", "annule" if ok else "rien")


@router_admin.post("/{id_rendez_vous:int}/retablir")
def admin_rdv_retablir(request: Request, id_rendez_vous: int):
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        ok = rendez_vous.retablir(conn, id_rendez_vous)
    finally:
        conn.close()
    if ok:
        journal.journaliser(request, MODULE, "rendez_vous_retabli", ref=str(id_rendez_vous))
    return _vers(f"{ACCUEIL}/{id_rendez_vous}", "retabli" if ok else "rien")


@router_admin.post("/{id_rendez_vous:int}/supprimer")
def admin_rdv_supprimer(request: Request, id_rendez_vous: int,
                        confirmation: str = Form("")):
    """Supprime après la case cochée ; sinon la fiche revient avec la phrase."""
    if (garde := _garde(request)):
        return garde
    rdv = _lire_rdv(id_rendez_vous)
    if rdv is None:
        return _vers(ACCUEIL, "disparu")
    if confirmation != "oui":
        return _page_rdv(request, rdv=rdv, status_code=400,
                         erreur_suppression="Cochez la case pour confirmer la suppression.")
    conn = get_connection()
    try:
        ok = rendez_vous.supprimer(conn, id_rendez_vous, jour=_jour())
    finally:
        conn.close()
    if not ok:
        return _page_rdv(request, rdv=rdv, status_code=409, erreur_suppression=(
            "Ce rendez-vous est passé ou a lieu aujourd'hui : il reste dans "
            "l'historique. Annulez-le plutôt s'il n'a pas eu lieu."))
    journal.journaliser(request, MODULE, "rendez_vous_supprime", ref=str(id_rendez_vous))
    return _vers(ACCUEIL, "supprime")



# ---------------------------------------------------------------------------
# Bureau — fréquentation (lot 2, `app/frequentation.py`)
# ---------------------------------------------------------------------------
# Une phrase par code rendu par `frequentation.compter` / `saisir`. Le code
# voyage dans l'adresse (`?compte=`), jamais un texte ; le chiffre à jour est
# relu en base à l'affichage, pas recopié dans l'adresse.
PHRASES_COMPTEUR = {
    "plus": "Un présent de plus.",
    "plus_premiere": "Une première venue de plus (comptée aussi dans les présents).",
    "moins": "Un présent de moins.",
    "moins_aussi_premiere": ("Un présent de moins : tous étaient des premières venues, "
                             "les deux baissent."),
    "moins_premiere": "Une première venue de moins (et un présent de moins).",
    "rien_a_retirer": "Rien à retirer : aucun présent n'est compté.",
    "aucune_premiere": "Rien à retirer : aucune première venue n'est comptée.",
    "borne": (f"Le compteur s'arrête à {frequentation.BORNE} : si c'est juste, "
              "saisissez le total directement."),
    "annule": ("Ce rendez-vous est annulé : on ne le compte pas. S'il a eu lieu "
               "finalement, rétablissez-le."),
    "futur": ("Ce rendez-vous n'a pas encore eu lieu : le compteur s'ouvre le jour "
              "même (une heure avant le début s'il commence après minuit)."),
    "saisi": "Fréquentation enregistrée.",
    "efface": "Comptage effacé : ce rendez-vous est de nouveau « pas encore compté ».",
    "rien": "Rien n'a changé.",
    "geste_inconnu": "Rien n'a changé.",
}
# Les codes où rien n'a été compté parce que le geste ne le pouvait pas : ils
# s'annoncent en `role="alert"`, les autres en `role="status"`.
REFUS_COMPTEUR = {"rien_a_retirer", "aucune_premiere", "borne", "annule", "futur"}
RETOURS = {"accueil", "fiche"}


def _contexte_compteur(request: Request) -> dict:
    """Le résultat du dernier geste, pour le seul compteur qu'il concerne."""
    code = request.query_params.get("compte", "")
    try:
        ident = int(request.query_params.get("rdv", ""))
    except ValueError:
        ident = None
    if code not in PHRASES_COMPTEUR:
        return {"compte_code": None, "compte_rdv": None, "compte_phrase": None,
                "compte_refus": False}
    return {"compte_code": code, "compte_rdv": ident, "compte_phrase": PHRASES_COMPTEUR[code],
            "compte_refus": code in REFUS_COMPTEUR}


def _vers_compteur(id_rendez_vous: int, code: str, retour: str) -> RedirectResponse:
    """Retour sur le même écran, ancré sur le compteur du rendez-vous."""
    requete = urlencode({"compte": code, "rdv": id_rendez_vous})
    if retour == "accueil":
        return RedirectResponse(f"{ACCUEIL}?{requete}#compteur-{id_rendez_vous}",
                                status_code=303)
    return RedirectResponse(f"{ACCUEIL}/{id_rendez_vous}?{requete}#compteur-{id_rendez_vous}",
                            status_code=303)


@router_admin.post("/{id_rendez_vous:int}/compter")
def admin_rdv_compter(request: Request, id_rendez_vous: int, geste: str = Form(""),
                      retour: str = Form("fiche")):
    """
    Un appui sur le compteur (« + 1 présent », « − 1 présent », « + 1 première
    venue », « − 1 première venue »). Non journalisé (voir `journal.ACTIONS`).
    """
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        code = frequentation.compter(conn, id_rendez_vous, geste)
    finally:
        conn.close()
    if code == "disparu":
        return _vers(ACCUEIL, "disparu")
    return _vers_compteur(id_rendez_vous, code, retour if retour in RETOURS else "fiche")


@router_admin.post("/{id_rendez_vous:int}/frequentation")
def admin_rdv_frequentation(request: Request, id_rendez_vous: int,
                            presents: str = Form(""), premieres_venues: str = Form("")):
    """Le total saisi directement (fin de rendez-vous, lendemain, correction)."""
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        code = frequentation.saisir(conn, id_rendez_vous, presents, premieres_venues)
    except rendez_vous.SaisieRefusee as refus:
        rdv = rendez_vous.lire(conn, id_rendez_vous)
        if rdv is None:
            return _vers(ACCUEIL, "disparu")
        return _page_rdv(request, rdv=rdv, status_code=400,
                         saisie_frequentation={"presents": presents,
                                               "premieres_venues": premieres_venues},
                         erreurs_frequentation=refus.erreurs)
    finally:
        conn.close()
    if code == "disparu":
        return _vers(ACCUEIL, "disparu")
    if code in ("saisi", "efface"):
        journal.journaliser(request, MODULE,
                            "frequentation_saisie" if code == "saisi" else "frequentation_effacee",
                            ref=str(id_rendez_vous))
    return _vers_compteur(id_rendez_vous, code, "fiche")


# ---------------------------------------------------------------------------
# Bureau — le bilan de fréquentation
# ---------------------------------------------------------------------------
TITRE_BILAN = "Bilan de fréquentation"


def _bilan(request: Request, raccourci, du, au) -> dict:
    """La période demandée et ses chiffres : la même paire pour la page et les exports."""
    jour = _jour()
    periode = frequentation.choisir_periode(raccourci, du, au, jour)
    conn = get_connection()
    try:
        chiffres = frequentation.bilan(conn, periode["du"], periode["au"], jour)
        jeux = jeux_rendez_vous.bilan(conn, periode["du"], periode["au"])
    finally:
        conn.close()
    return {"periode": periode, "bilan": chiffres, "jour": jour, "jeux": jeux,
            "raccourcis": frequentation.raccourcis(jour),
            "geo": frequentation.geometrie(chiffres["par_mois"])}


def _requete_periode(periode: dict) -> str:
    """Les paramètres qui redonnent la même période (liens d'export)."""
    if periode["raccourci"]:
        return urlencode({"raccourci": periode["raccourci"]})
    return urlencode({"du": periode["du"].isoformat(), "au": periode["au"].isoformat()})


@router_admin.get("/bilan")
def admin_bilan(request: Request, raccourci: str | None = None, du: str | None = None,
                au: str | None = None):
    """Le bilan du bureau, par période : totaux, par mois, par lieu, par régulier, par type."""
    if (garde := _garde(request)):
        return garde
    e = _bilan(request, raccourci, du, au)
    return templates.TemplateResponse(
        request, "admin_rendez_vous_bilan.html",
        {**e, "f": frequentation, "j": jeux_rendez_vous, "titre": TITRE_BILAN,
         "requete": _requete_periode(e["periode"])})


def _nom_fichier(periode: dict, extension: str) -> str:
    return (f"frequentation-rendez-vous-{periode['du'].isoformat()}-"
            f"{periode['au'].isoformat()}.{extension}")


@router_admin.get("/bilan/export.xlsx")
def admin_bilan_xlsx(request: Request, raccourci: str | None = None, du: str | None = None,
                     au: str | None = None):
    if (garde := _garde(request)):
        return garde
    e = _bilan(request, raccourci, du, au)
    contenu = exports.frequentation_xlsx(e["bilan"], e["periode"]["libelle"],
                                         services.nom_association(), jeux=e["jeux"])
    journal.journaliser(request, MODULE, "frequentation_exportee", objet="xlsx")
    return Response(
        content=contenu,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition":
                 f'attachment; filename="{_nom_fichier(e["periode"], "xlsx")}"'})


@router_admin.get("/bilan/export.pdf")
def admin_bilan_pdf(request: Request, raccourci: str | None = None, du: str | None = None,
                    au: str | None = None):
    if (garde := _garde(request)):
        return garde
    e = _bilan(request, raccourci, du, au)
    contenu = exports.frequentation_pdf(e["bilan"], e["geo"], e["periode"]["libelle"],
                                        services.nom_association(),
                                        services.theme_association()["couleur"])
    journal.journaliser(request, MODULE, "frequentation_exportee", objet="pdf")
    return Response(
        content=contenu, media_type="application/pdf",
        headers={"Content-Disposition":
                 f'attachment; filename="{_nom_fichier(e["periode"], "pdf")}"'})


# ---------------------------------------------------------------------------
# Bureau — les jeux d'un rendez-vous (lot 3, `app/jeux_rendez_vous.py`)
# ---------------------------------------------------------------------------
def _contexte_jeux(request: Request, conn, rdv) -> dict:
    """Les sections « Jeux disponibles » et « Jeux joués » de la fiche."""
    ident = rdv["id_rendez_vous"]
    code = request.query_params.get("joue", "")
    try:
        ajoutes = int(request.query_params.get("ajoutes", "0"))
        retires = int(request.query_params.get("retires", "0"))
    except ValueError:
        ajoutes = retires = 0
    liste_phrase = (jeux_rendez_vous.phrase_liste(ajoutes, retires)
                    if request.query_params.get("liste") == "enregistre" else None)
    liste_refus = PHRASES_LISTE.get(request.query_params.get("liste", ""))
    return {
        "j": jeux_rendez_vous,
        "emplacements_rdv": jeux_rendez_vous.emplacements(conn, ident),
        "emplacements_a_ajouter": jeux_rendez_vous.emplacements_a_ajouter(conn, ident),
        "liste_de_fin": jeux_rendez_vous.liste_de_fin(conn, ident),
        "refus_liste": frequentation.refus_comptage(rdv),
        "nb_notes": jeux_rendez_vous.nombre_notes(conn, ident),
        "confirmation_joue": (jeux_rendez_vous.confirmation(
            conn, code, ident, request.query_params.get("ex", ""), retour="fiche")
            if code else None),
        "liste_phrase": liste_phrase, "liste_refus": liste_refus,
        # Le message d'un geste sur les emplacements s'affiche DANS sa section
        # (la redirection y est ancrée), pas en tête de page.
        "message_emplacement": (MESSAGES.get(request.query_params.get("ok", ""))
                                if request.query_params.get("ok", "").startswith("emplacement_")
                                else None),
    }


PHRASES_LISTE = {
    "annule": ("Ce rendez-vous est annulé : la liste ne s'enregistre pas. S'il a eu lieu, "
               "rétablissez-le."),
    "futur": "Ce rendez-vous n'a pas encore eu lieu : la liste s'ouvre le jour même.",
}


def _vers_joue(id_rendez_vous: int, code: str, id_exemplaire: str, retour: str):
    """Après un geste au scan : le scanner, caméra prête ; ou la fiche, à « Jeux joués »."""
    if retour == "fiche":
        requete = urlencode({"joue": code, "ex": id_exemplaire})
        return RedirectResponse(f"{ACCUEIL}/{id_rendez_vous}?{requete}#jeux", status_code=303)
    requete = urlencode({"joue": code, "rdv": id_rendez_vous, "ex": id_exemplaire})
    return RedirectResponse(f"/scanner?{requete}", status_code=303)


@router_admin.post("/{id_rendez_vous:int}/joue")
def admin_rdv_joue(request: Request, id_rendez_vous: int, id_exemplaire: str = Form(""),
                   retour: str = Form("scanner")):
    """
    « Joué ce soir » : note la boîte comme jouée, puis retour au scanner.
    Non journalisé : un geste répété boîte après boîte (`journal.ACTIONS`).
    """
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        code = jeux_rendez_vous.noter(conn, id_rendez_vous, id_exemplaire.strip())
    finally:
        conn.close()
    return _vers_joue(id_rendez_vous, code, id_exemplaire.strip(), retour)


@router_admin.post("/{id_rendez_vous:int}/joue/annuler")
def admin_rdv_joue_annuler(request: Request, id_rendez_vous: int,
                           id_exemplaire: str = Form(""), retour: str = Form("scanner")):
    """Défait une note faite par erreur, en un geste. Non journalisé."""
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        code = jeux_rendez_vous.annuler_note(conn, id_rendez_vous, id_exemplaire.strip())
    finally:
        conn.close()
    return _vers_joue(id_rendez_vous, code, id_exemplaire.strip(), retour)


@router_admin.post("/{id_rendez_vous:int}/ranger")
def admin_rdv_ranger(request: Request, id_rendez_vous: int, id_exemplaire: str = Form("")):
    """
    « Le ranger à … » : la boîte notée hors des emplacements du rendez-vous
    est rangée à celui du lieu, en un geste, sans passer par le mode
    rangement. Comme le rangement au scanner, non journalisé.
    """
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        code = jeux_rendez_vous.ranger_au_lieu(conn, id_rendez_vous, id_exemplaire.strip())
    finally:
        conn.close()
    return _vers_joue(id_rendez_vous, code, id_exemplaire.strip(), "scanner")


@router_admin.post("/{id_rendez_vous:int}/jeux")
async def admin_rdv_jeux(request: Request, id_rendez_vous: int):
    """
    La liste à cocher de fin de rendez-vous : cocher ajoute, décocher retire.
    Seule la différence avec l'affichage s'écrit (`avant` : les cases
    cochées à l'affichage). Journalisé : `objet` = les deux nombres.
    """
    if (garde := _garde(request)):
        return garde
    formulaire = await request.form()
    coches = [str(v) for v in formulaire.getlist("joue")][:2000]
    avant = [str(v) for v in formulaire.getlist("avant")][:2000]
    conn = get_connection()
    try:
        b = jeux_rendez_vous.enregistrer_liste(conn, id_rendez_vous, coches, avant)
    finally:
        conn.close()
    if b["code"] == "disparu":
        return _vers(ACCUEIL, "disparu")
    if b["code"] == "enregistre":
        journal.journaliser(
            request, MODULE, "jeux_joues_enregistres", ref=str(id_rendez_vous),
            objet=f"{b['ajoutes']} {services.pluriel(b['ajoutes'], 'ajouté', 'ajoutés')}, "
                  f"{b['retires']} {services.pluriel(b['retires'], 'retiré', 'retirés')}")
    requete = urlencode({"liste": "enregistre" if b["code"] in ("enregistre", "rien")
                         else b["code"], "ajoutes": b["ajoutes"], "retires": b["retires"]})
    return RedirectResponse(f"{ACCUEIL}/{id_rendez_vous}?{requete}#jeux", status_code=303)


@router_admin.post("/{id_rendez_vous:int}/emplacements")
def admin_rdv_emplacement_ajouter(request: Request, id_rendez_vous: int,
                                  id_emplacement: str = Form("")):
    """Ajoute un emplacement (une valise…) à ce rendez-vous. Journalisé."""
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        code = jeux_rendez_vous.ajouter_emplacement(conn, id_rendez_vous, id_emplacement)
    finally:
        conn.close()
    if code == "disparu":
        return _vers(ACCUEIL, "disparu")
    if code == "ajoute":
        journal.journaliser(request, MODULE, "rendez_vous_emplacement_ajoute",
                            ref=str(id_rendez_vous), objet=id_emplacement.strip())
    return RedirectResponse(f"{ACCUEIL}/{id_rendez_vous}?ok=emplacement_{code}#disponibles",
                            status_code=303)


@router_admin.post("/{id_rendez_vous:int}/emplacements/{id_emplacement:int}/retirer")
def admin_rdv_emplacement_retirer(request: Request, id_rendez_vous: int, id_emplacement: int):
    """Retire un emplacement ajouté (celui du lieu se change sur l'écran des lieux). Journalisé."""
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        code = jeux_rendez_vous.retirer_emplacement(conn, id_rendez_vous, id_emplacement)
    finally:
        conn.close()
    if code == "retire":
        journal.journaliser(request, MODULE, "rendez_vous_emplacement_retire",
                            ref=str(id_rendez_vous), objet=str(id_emplacement))
    return RedirectResponse(
        f"{ACCUEIL}/{id_rendez_vous}?ok={'emplacement_retire' if code == 'retire' else 'rien'}"
        "#disponibles", status_code=303)
