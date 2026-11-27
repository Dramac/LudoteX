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
jamais un nom de lieu, un intitulé ni un motif d'annulation.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse, Response

from app import admin_auth, journal, rendez_vous, services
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
    jour = _jour()
    conn = get_connection()
    try:
        rendez_vous.preparer(conn, jour)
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
         "module_desactive": etat_module == "desactive"})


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
         "message": None, "passes": True, "module_desactive": False})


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
              erreur_suppression: str | None = None, status_code: int = 200):
    """Fiche d'un rendez-vous (`rdv`), ou formulaire d'ajout d'un ponctuel."""
    conn = get_connection()
    try:
        lieux = rendez_vous.lister_lieux(conn, actifs_seulement=True)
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
         "longueur_motif": rendez_vous.LONGUEUR_MOTIF},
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
