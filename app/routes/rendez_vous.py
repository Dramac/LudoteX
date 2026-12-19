"""
RENDEZ-VOUS hors événement — page publique, calendrier et écrans du bureau
(série soirees, lot 1 ; `docs/conception-rendez-vous.md`).

- `/rendez-vous` (public, module de visibilité « rendez_vous », désactivé par
  défaut) : les rendez-vous à venir annoncés publiquement, par mois ; un
  annulé reste affiché, barré et dit « Annulé », jusqu'à sa date.
  Calendrier-liste, filtres « Lieu » et « Type », et par rendez-vous ses
  jeux : « Voir les jeux » (catalogue filtré) et liste repliée (lot agenda-2).
- `/rendez-vous/agenda.ics` (abonnement) et `/rendez-vous/{id}/agenda.ics`
  (« Ajouter à mon agenda »).
- `/admin/rendez-vous/*` (bureau), deux entrées de menu (lot agenda-4) :
  le CALENDRIER (`/admin/rendez-vous`, « En ce moment » en tête, puis les
  rendez-vous repliés par lieu, période « À venir » / « Passés », filtres
  et recherche) et CRÉER (`/admin/rendez-vous/creer` : réguliers, ajout
  d'un ponctuel, lieux). La fiche d'un rendez-vous (déplacer, annuler,
  rétablir, supprimer) relève du calendrier.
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
- Valises (lot 4, `app/valises.py`) : `/admin/rendez-vous/valises` — faire
  partir une valise (contenu figé), la liste imprimable, l'écran de contrôle
  du retour avec son propre scanner (écriture idempotente par GET au scan),
  les manquants (« Retrouvé », « Signaler » au carnet), la section
  « Valises » du bilan.
- Kit de publication (lot 5, `app/kit_publication.py`) : section « Publier »
  de la fiche (visuel PNG, texte de l'annonce, texte alternatif, « Copier le
  texte », « Partager l'image ») et écran `/admin/rendez-vous/publier`
  (programme du mois, « Pour la lettre »). Des LECTURES seulement : rien
  n'est écrit, rien n'est journalisé, les images sont dessinées en mémoire.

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

JOURNAL : un geste et un identifiant (`ref`), un nombre ou un identifiant en
`objet` au plus ; jamais un nom de lieu, un intitulé, un motif d'annulation,
un nom de valise ni le texte d'un signalement. Le compteur « + » / « − »
n'est pas journalisé, ni « Joué ce soir » et son annulation, ni chaque boîte
scannée au retour d'une valise (gestes répétés, voir `journal.ACTIONS`).
"""

from __future__ import annotations

from datetime import date, timedelta
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import RedirectResponse, Response
from starlette.datastructures import FormData

from app import (admin_auth, admin_menu, envois, exports, frequentation, jeux_rendez_vous,
                 journal, kit_publication, logo, rendez_vous, services, valises)
from app.categories_jeu import cle
from app.db import get_connection
from app.modules import lire_etat_module, module_visible
from app.routes.catalogue import lieux_du_catalogue, url_catalogue_lieu
from app.templating import lien_filtre_tous, templates

router = APIRouter(tags=["rendez-vous"])
router_admin = APIRouter(prefix="/admin/rendez-vous", tags=["admin"])

MODULE = "rendez_vous"
# Le calendrier (consulter) garde l'adresse d'avant le lot agenda-4 : les
# liens « ← », les favoris du bureau et le retour du compteur la visent.
ACCUEIL = "/admin/rendez-vous"
# La page de création (lot agenda-4) : réguliers, ajout d'un ponctuel, lieux.
# Tout geste sur un régulier y revient.
CREER = f"{ACCUEIL}/creer"


# ---------------------------------------------------------------------------
# La garde unique
# ---------------------------------------------------------------------------
def _garde(request: Request):
    """
    Seule garde des écrans et des écritures du module. Depuis le lot
    bureau-2 : la session bureau OU admin (`admin_auth.bureau_ou_admin`) —
    tout le module est dans le périmètre du bureau, et c'est cette fonction
    qui a changé, pas les routes. Refus : redirection vers la connexion, qui
    ramènera à la page demandée (une lecture) ou à l'accueil du module (après
    un envoi de formulaire, dont l'adresse ne s'affiche pas).
    """
    if admin_auth.bureau_ou_admin(request):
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
# La liste des jeux d'un rendez-vous paraît, repliée, sous son lien « Voir les
# jeux » tant qu'elle compte au plus ce nombre de TITRES (arbitrage 4 de la
# série agenda, tranché par Simon) ; au-delà, le lien seul.
SEUIL_JEUX_REPLIES = 20
LIBELLE_VOIR_JEUX = "Voir les jeux"
LIBELLE_FILTRE_LIEU = "Lieu :"
LIBELLE_FILTRE_TYPE = "Type :"


def _url_publique(lieu: int | None = None, type_: str | None = None) -> str:
    """L'adresse de la page publique filtrée : `/rendez-vous?lieu=…&type=…`."""
    params = [(k, v) for k, v in (("lieu", lieu), ("type", type_)) if v is not None]
    return "/rendez-vous" + ("?" + urlencode(params) if params else "")


def _entier(valeur: str | None) -> int | None:
    v = (valeur or "").strip()
    return int(v) if v.isdigit() else None


def _valeurs_presentes(liste: list[dict], ordre_lieux: list[dict]):
    """
    Les lieux (lignes de `lister_lieux`, dans l'ordre du bureau) et les types
    ((code, libellé), dans l'ordre de `TYPES`) PRÉSENTS parmi `liste`. Une
    ligne de filtre n'existe, et le paramètre ne s'applique, qu'à partir de
    DEUX valeurs : un filtre à une valeur est du bruit (liste vide sinon).
    Un lieu archivé qui porte encore un rendez-vous de la liste y figure :
    la page l'affiche sous son nom, le filtre doit pouvoir le retrouver.
    Partagée par la page publique (agenda-2) et le calendrier du bureau
    (agenda-4).
    """
    ids = {r["id_lieu"] for r in liste}
    lieux = [l for l in ordre_lieux if l["id_lieu"] in ids]
    types = [(k, v) for k, v in rendez_vous.TYPES.items() if k in {r["type"] for r in liste}]
    return (lieux if len(lieux) >= 2 else []), (types if len(types) >= 2 else [])


def _jeux_affiches(rdv: dict, jeux: dict | None, lieux_du_catalogue: set[int]) -> dict | None:
    """
    Ce que la carte d'un rendez-vous montre de ses jeux, ou None (rien).

    - Un annulé, ou un rendez-vous sans aucun jeu : rien (aucun lien vers une
      liste vide).
    - Le lien « Voir les jeux » (`url_catalogue_lieu`) n'existe que si le
      catalogue appliquera le filtre : lieu dans `lieux_du_catalogue` (actif,
      relié à un emplacement, module visible pour CE visiteur — vide en
      « discret ») ET au moins un jeu rangé au lieu.
    - Les jeux APPORTÉS (emplacements ajoutés) ne sont pas dans le catalogue
      filtré : le lien le dit (« plus N jeux apportés… »), la liste repliée
      les comprend.
    - Liste repliée si `SEUIL_JEUX_REPLIES` titres au plus ; au-delà, et sans
      lien, le nombre seul (« 34 jeux sur place. »).
    """
    if rdv["annule"] or not jeux:
        return None
    tous = sorted(jeux["du_lieu"] + jeux["apportes"],
                  key=lambda t: (t["nom"].casefold(), t["reference_titre"]))
    if not tous:
        return None
    lien = None
    if jeux["du_lieu"] and rdv["id_lieu"] in lieux_du_catalogue:
        lien = url_catalogue_lieu(rdv["id_lieu"])
    return {"lien": lien, "nb": len(tous), "nb_apportes": len(jeux["apportes"]),
            "liste": tous if len(tous) <= SEUIL_JEUX_REPLIES else None}


@router.get("/rendez-vous")
def page_publique(request: Request, lieu: str | None = None,
                  type_: str | None = Query(default=None, alias="type")):
    """
    Les rendez-vous à venir annoncés publiquement, regroupés par mois, en
    calendrier-liste (lot agenda-2) : filtres « lieu » et « type » en GET,
    sans JavaScript, et, par rendez-vous, ses jeux.

    Un filtre n'est proposé (et appliqué) que s'il a au moins deux valeurs
    parmi les rendez-vous à venir : un filtre à une valeur est du bruit. Un
    paramètre illisible ou inconnu est ignoré, sans erreur ni puce (ne
    jamais bloquer). Les `.ics` ne lisent pas ces filtres (abonnement
    complet).
    """
    jour = _jour()
    # La visibilité du module pour CE visiteur décide du lien « Voir les
    # jeux » : en « discret », la page est ouverte mais le catalogue ignore
    # `?lieu=` pour un visiteur (agenda-1) ; un lien y mènerait à un
    # catalogue non filtré.
    avec_lien = module_visible(request, MODULE)
    # Le bureau compte depuis cette page, celle du menu « Nos rendez-vous » :
    # au téléphone, en pleine soirée, c'est le chemin qu'il prend. Le
    # rendez-vous en cours et son compteur, en tête, pour lui seul ; les
    # boutons écrivent par la route du bureau, qui garde sa propre garde.
    bureau = admin_auth.bureau_ou_admin(request)
    en_cours = []
    conn = get_connection()
    try:
        rendez_vous.preparer(conn, jour)
        if bureau:
            en_cours = frequentation.rendez_vous_en_cours(conn)
        liste = rendez_vous.lister(conn, depuis=jour, publics_seulement=True)
        ordre_lieux = rendez_vous.lister_lieux(conn)
        jeux = jeux_rendez_vous.jeux_publics(
            conn, [r["id_rendez_vous"] for r in liste if not r["annule"]])
        lieux_cat = ({l["id_lieu"] for l in lieux_du_catalogue(conn)} if avec_lien else set())
    finally:
        conn.close()

    # Filtres : les valeurs PRÉSENTES parmi les rendez-vous affichables
    # (`_valeurs_presentes`, partagée avec le calendrier du bureau).
    presents, types = _valeurs_presentes(liste, ordre_lieux)
    lieux = [(l["id_lieu"], l["nom"]) for l in presents]
    lieu_i = _entier(lieu)
    lieu_choisi = next((l for l in lieux if l[0] == lieu_i), None)
    type_choisi = next((t for t in types if t[0] == (type_ or "").strip()), None)
    id_l = lieu_choisi[0] if lieu_choisi else None
    id_t = type_choisi[0] if type_choisi else None

    affiches = [r for r in liste
                if (id_l is None or r["id_lieu"] == id_l) and (id_t is None or r["type"] == id_t)]
    for r in affiches:
        r["jeux"] = _jeux_affiches(r, jeux.get(r["id_rendez_vous"]), lieux_cat)

    # « Tous » en tête de chaque ligne proposée (lot agenda-6) : la page sans
    # ce filtre, l'autre gardé. Il remplace l'ancienne ligne « Filtres
    # actifs » de l'en-tête ; `chips` sert encore aux liens « Retirer le
    # filtre … » du message « aucun rendez-vous ne correspond ».
    liens_lieux = ([lien_filtre_tous(_url_publique(None, id_t), id_l is None)]
                   + [{"nom": nom, "url": _url_publique(i, id_t), "choisi": i == id_l}
                      for i, nom in lieux]) if lieux else []
    liens_types = ([lien_filtre_tous(_url_publique(id_l, None), id_t is None)]
                   + [{"nom": nom, "url": _url_publique(id_l, k), "choisi": k == id_t}
                      for k, nom in types]) if types else []
    chips = []
    if lieu_choisi:
        chips.append({"label": lieu_choisi[1], "url": _url_publique(None, id_t)})
    if type_choisi:
        chips.append({"label": type_choisi[1], "url": _url_publique(id_l, None)})
    return templates.TemplateResponse(
        request, "rendez_vous.html",
        {"mois": rendez_vous.par_mois(affiches), "aujourd_hui": jour.isoformat(),
         "rien_d_annonce": not liste, "liens_lieux": liens_lieux, "liens_types": liens_types,
         "libelle_lieu": LIBELLE_FILTRE_LIEU, "libelle_type": LIBELLE_FILTRE_TYPE,
         "libelle_voir_jeux": LIBELLE_VOIR_JEUX, "chips": chips,
         "bureau": bureau, "en_cours": en_cours,
         **(_contexte_compteur(request) if bureau else {})})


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
# Bureau — calendrier et création (lot agenda-4)
# ---------------------------------------------------------------------------
# Deux entrées de menu (arbitrage 3 de la série agenda) ; le titre de chaque
# page est le libellé de son entrée, lu dans le menu et jamais recopié.
TITRE_CALENDRIER = admin_menu.ENTREES["rdv"].libelle
TITRE_CREER = admin_menu.ENTREES["rdv_creer"].libelle

# La période du calendrier. « Passés » remplace l'ancienne page
# `/admin/rendez-vous/passes`, qui y redirige ; « À venir », la valeur par
# défaut, n'est pas écrite dans l'adresse.
PERIODE_PASSES = "passes"
PERIODES = {"a_venir": "À venir", PERIODE_PASSES: "Passés"}
LIBELLE_FILTRE_PERIODE = "Période :"
LIBELLE_RECHERCHE = "Rechercher un rendez-vous"
LONGUEUR_RECHERCHE = 100


def _url_calendrier(periode: str | None = None, lieu: int | None = None,
                    type_: str | None = None, q: str | None = None) -> str:
    """L'adresse du calendrier filtré ; une valeur par défaut n'y paraît pas."""
    params = [(k, v) for k, v in (("periode", periode if periode == PERIODE_PASSES else None),
                                   ("lieu", lieu), ("type", type_), ("q", q or None))
              if v is not None]
    return ACCUEIL + ("?" + urlencode(params) if params else "")


def _par_lieu(affiches: list[dict], ordre_lieux: list[dict]) -> list[dict]:
    """
    Les rendez-vous regroupés par lieu, dans l'ordre des lieux du bureau, en
    Python (pas une requête par lieu) ; dans chaque lieu, par mois. `repere` :
    le premier de la liste — le prochain (à venir), le dernier (passés,
    triés du plus récent).
    """
    par_id: dict[int, list[dict]] = {}
    for r in affiches:
        par_id.setdefault(r["id_lieu"], []).append(r)
    connus = {l["id_lieu"]: l for l in ordre_lieux}
    ordre = [i for i in connus if i in par_id] + [i for i in par_id if i not in connus]
    groupes = []
    for i in ordre:
        rdvs = par_id[i]
        lieu = connus.get(i) or {"nom": rdvs[0]["lieu_nom"], "actif": rdvs[0]["lieu_actif"]}
        groupes.append({"id_lieu": i, "nom": lieu["nom"], "actif": lieu["actif"],
                        "nb": len(rdvs), "repere": rdvs[0]["date_txt"],
                        "mois": rendez_vous.par_mois(rdvs)})
    return groupes


@router_admin.get("")
def admin_accueil(request: Request, periode: str | None = None, lieu: str | None = None,
                  type_: str | None = Query(default=None, alias="type"),
                  q: str | None = None):
    """
    Le calendrier des rendez-vous : « En ce moment » (le compteur) en tête,
    puis les rendez-vous de la période, repliés par lieu, avec les filtres
    période / lieu / type et la recherche, en GET, sans JavaScript.

    - Un paramètre illisible ou inconnu est ignoré, sans erreur ni puce (ne
      jamais bloquer) ; un filtre de lieu ou de type n'existe qu'à partir de
      deux valeurs dans la période (`_valeurs_presentes`).
    - La recherche (`q`) : sous-chaîne du titre affiché (intitulé, nom du
      régulier ou type, `_enrichir`) ou du nom du lieu, sans casse ni
      accents (`categories_jeu.cle`, le pliage de `/sortis`). Filtrée en
      Python : le titre se calcule en Python, `LIKE` ne plie pas les accents,
      et la saisie n'atteint donc jamais le SQL. Des données éditoriales que
      le bureau publie : ni conservée, ni journalisée.
    - Repli par lieu : fermé dès deux lieux, ouvert d'office pour un seul
      lieu, un filtre de lieu ou une recherche (on vient voir ce qu'on a
      cherché).
    """
    if (garde := _garde(request)):
        return garde
    instant = frequentation.maintenant()
    jour = instant.date()
    passes = (periode or "").strip() == PERIODE_PASSES
    conn = get_connection()
    try:
        rendez_vous.preparer(conn, jour)
        en_cours = frequentation.rendez_vous_en_cours(conn, instant)
        # À venir : tous, pas seulement les trois mois des réguliers (un
        # ponctuel lointain se retrouve aussi) ; passés : du plus récent.
        liste = (rendez_vous.lister(conn, avant=jour) if passes
                 else rendez_vous.lister(conn, depuis=jour))
        ordre_lieux = rendez_vous.lister_lieux(conn)
        etat_module = _etat_module(conn)
    finally:
        conn.close()

    lieux, types = _valeurs_presentes(liste, ordre_lieux)
    lieu_i = _entier(lieu)
    lieu_choisi = next((l for l in lieux if l["id_lieu"] == lieu_i), None)
    type_choisi = next((t for t in types if t[0] == (type_ or "").strip()), None)
    recherche = " ".join((q or "").split())[:LONGUEUR_RECHERCHE]
    aiguille = cle(recherche)
    per = PERIODE_PASSES if passes else None
    id_l = lieu_choisi["id_lieu"] if lieu_choisi else None
    id_t = type_choisi[0] if type_choisi else None
    q_url = recherche if aiguille else None

    affiches = [r for r in liste
                if (id_l is None or r["id_lieu"] == id_l)
                and (id_t is None or r["type"] == id_t)
                and (not aiguille or aiguille in cle(r["titre"])
                     or aiguille in cle(r["lieu_nom"]))]
    groupes = _par_lieu(affiches, ordre_lieux)

    liens_periodes = [{"nom": nom, "url": _url_calendrier(k, id_l, id_t, q_url),
                       "choisi": (k == PERIODE_PASSES) == passes}
                      for k, nom in PERIODES.items()]
    # « Tous » en tête des lignes facultatives (lieu, type), jamais sur la
    # période, toujours posée (lot agenda-6).
    liens_lieux = ([lien_filtre_tous(_url_calendrier(per, None, id_t, q_url), id_l is None)]
                   + [{"nom": l["nom"] + ("" if l["actif"] else " (archivé)"),
                       "url": _url_calendrier(per, l["id_lieu"], id_t, q_url),
                       "choisi": l["id_lieu"] == id_l} for l in lieux]) if lieux else []
    liens_types = ([lien_filtre_tous(_url_calendrier(per, id_l, None, q_url), id_t is None)]
                   + [{"nom": nom, "url": _url_calendrier(per, id_l, k, q_url),
                       "choisi": k == id_t} for k, nom in types]) if types else []
    # `retraits` : les filtres qu'on propose de retirer quand rien ne
    # correspond — pas la période, qui ne vide jamais seule la page. Puces
    # « Filtres actifs » (lot agenda-6) : la RECHERCHE seule ; période, lieu
    # et type se lisent déjà sur leurs pastilles (« Tous », valeur cochée).
    retraits = []
    if lieu_choisi:
        retraits.append({"label": lieu_choisi["nom"], "url": _url_calendrier(per, None, id_t, q_url)})
    if type_choisi:
        retraits.append({"label": type_choisi[1], "url": _url_calendrier(per, id_l, None, q_url)})
    puce_recherche = ({"label": f"« {recherche} »", "url": _url_calendrier(per, id_l, id_t, None)}
                      if aiguille else None)
    if puce_recherche:
        retraits.append(puce_recherche)
    chips = [puce_recherche] if puce_recherche else []
    champs_caches = [(k, v) for k, v in (("periode", per), ("lieu", id_l), ("type", id_t))
                     if v is not None]
    return templates.TemplateResponse(
        request, "admin_rendez_vous.html",
        {"titre": TITRE_CALENDRIER, "titre_creer": TITRE_CREER, "url_creer": CREER,
         "url_calendrier": ACCUEIL, "message": _message(request), "passes": passes,
         "module_desactive": etat_module == "desactive", "en_cours": en_cours,
         "en_cours_aujourd_hui": jour.isoformat(),
         "groupes": groupes, "ouvrir": len(groupes) == 1 or id_l is not None or bool(aiguille),
         "rien_dans_la_periode": not liste,
         "liens_periodes": liens_periodes, "liens_lieux": liens_lieux, "liens_types": liens_types,
         "libelle_periode": LIBELLE_FILTRE_PERIODE, "libelle_lieu": LIBELLE_FILTRE_LIEU,
         "libelle_type": LIBELLE_FILTRE_TYPE, "libelle_recherche": LIBELLE_RECHERCHE,
         "longueur_recherche": LONGUEUR_RECHERCHE, "q": recherche,
         "champs_caches": champs_caches, "chips": chips, "retraits": retraits,
         **_contexte_compteur(request)})


def _etat_module(conn) -> str:
    return lire_etat_module(conn, MODULE)


@router_admin.get("/passes")
def admin_passes(request: Request):
    """
    Ancienne page des rendez-vous passés (avant le lot agenda-4) : devenue
    la période « Passés » du calendrier, elle y redirige (303) — un favori
    ne casse pas.
    """
    if (garde := _garde(request)):
        return garde
    return RedirectResponse(_url_calendrier(PERIODE_PASSES), status_code=303)


@router_admin.get("/creer")
def admin_creer(request: Request):
    """
    Créer des rendez-vous (lot agenda-4) : les réguliers, leur bouton de
    création EN TÊTE, puis l'ajout d'un ponctuel, puis les lieux.
    """
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        reguliers = rendez_vous.lister_reguliers(conn)
        nb_lieux = len(rendez_vous.lister_lieux(conn, actifs_seulement=True))
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "admin_rendez_vous_creer.html",
        {"titre": TITRE_CREER, "titre_calendrier": TITRE_CALENDRIER, "url_calendrier": ACCUEIL,
         "reguliers": reguliers, "nb_lieux": nb_lieux, "message": _message(request)})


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
         "longueur_nom": rendez_vous.LONGUEUR_NOM, "heures": _heures(saisie),
         "url_creer": CREER},
        status_code=status_code)


def _heures(saisie) -> dict:
    """Les listes de quarts d'heure des deux champs d'heure (lot agenda-4)."""
    return {c: rendez_vous.heures_proposees(saisie.get(c)) for c in ("heure_debut", "heure_fin")}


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
    return _vers(CREER, "regulier_cree")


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
        return _vers(CREER, "disparu")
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
        return _vers(CREER, "disparu")
    if not bilan["change"]:
        return _vers(CREER, "rien")
    journal.journaliser(request, MODULE, "regulier_modifie", ref=str(id_regulier))
    return _vers(CREER, "regulier_recree" if bilan["retires"] or bilan["crees"]
                 else "regulier_modifie")


def _regulier_actif(request: Request, id_regulier: int, actif: bool):
    conn = get_connection()
    try:
        n = rendez_vous.changer_actif_regulier(conn, id_regulier, actif, jour=_jour())
    finally:
        conn.close()
    if n is None:
        return _vers(CREER, "rien")
    journal.journaliser(
        request, MODULE, "regulier_reactive" if actif else "regulier_archive",
        ref=str(id_regulier),
        objet=f"{n} rendez-vous "
              f"{services.pluriel(n, 'créé', 'créés') if actif else services.pluriel(n, 'retiré', 'retirés')}")
    return _vers(CREER, "regulier_reactive" if actif else "regulier_archive")


def _page_archiver(request: Request, id_regulier: int, *, erreur: str | None = None,
                   status_code: int = 200):
    """
    Confirmation sans JavaScript de l'archivage d'un régulier (série admin,
    lot 9 ; arbitrage 6 : une page plutôt qu'un confirm()). L'afficher prépare
    les rendez-vous comme l'accueil (même compte que le geste), n'archive
    rien et ne se journalise pas. Régulier disparu ou déjà archivé : retour à
    la page de création (`CREER`) avec une phrase, rien d'écrit.
    """
    conn = get_connection()
    try:
        jour = _jour()
        rendez_vous.preparer(conn, jour)
        regulier = rendez_vous.lire_regulier(conn, id_regulier)
        bilan = (rendez_vous.bilan_archivage(conn, id_regulier, jour=jour)
                 if regulier is not None else None)
    finally:
        conn.close()
    if regulier is None:
        return _vers(CREER, "disparu")
    if not regulier["actif"]:
        return _vers(CREER, "rien")
    return templates.TemplateResponse(
        request, "admin_rendez_vous_regulier_archiver.html",
        {"regulier": regulier, "bilan": bilan, "erreur": erreur, "url_creer": CREER,
         "titre_creer": TITRE_CREER},
        status_code=status_code)


@router_admin.get("/reguliers/{id_regulier:int}/archiver")
def admin_regulier_archiver_confirmer(request: Request, id_regulier: int):
    if (garde := _garde(request)):
        return garde
    return _page_archiver(request, id_regulier)


@router_admin.post("/reguliers/{id_regulier:int}/archiver")
def admin_regulier_archiver(request: Request, id_regulier: int,
                            confirmation: str = Form("")):
    """Archive après la case cochée ; sans elle, la confirmation revient (400)."""
    if (garde := _garde(request)):
        return garde
    if confirmation != "oui":
        return _page_archiver(request, id_regulier, status_code=400,
                              erreur="Cochez la case pour confirmer l'archivage : "
                                     "rien n'a été archivé.")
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
         "kit": _contexte_kit_rdv(request, rdv) if rdv is not None else None,
         "heures": _heures(saisie), "url_creer": CREER, "url_calendrier": ACCUEIL,
         "titre_creer": TITRE_CREER, "titre_calendrier": TITRE_CALENDRIER,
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
# « publique » : la page « Nos rendez-vous », où le bureau compte depuis le
# menu (son compteur n'y paraît que pour lui).
RETOURS = {"accueil", "fiche", "publique"}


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
    if retour == "publique":
        return RedirectResponse(f"/rendez-vous?{requete}#compteur-{id_rendez_vous}",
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
# Le titre de la page est celui de son entrée de menu (série admin, lot 10).
TITRE_BILAN = admin_menu.ENTREES["bilan"].libelle


def _bilan(request: Request, raccourci, du, au) -> dict:
    """La période demandée et ses chiffres : la même paire pour la page et les exports."""
    jour = _jour()
    periode = frequentation.choisir_periode(raccourci, du, au, jour)
    conn = get_connection()
    try:
        chiffres = frequentation.bilan(conn, periode["du"], periode["au"], jour)
        jeux = jeux_rendez_vous.bilan(conn, periode["du"], periode["au"])
        sorties = valises.bilan(conn, periode["du"], periode["au"])
    finally:
        conn.close()
    return {"periode": periode, "bilan": chiffres, "jour": jour, "jeux": jeux,
            "valises": sorties,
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
        {**e, "f": frequentation, "j": jeux_rendez_vous, "v": valises, "titre": TITRE_BILAN,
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
                                         services.nom_association(), jeux=e["jeux"],
                                         valises=e["valises"])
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
        "sorties_valise": valises.sorties_du_rendez_vous(conn, ident),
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
def admin_rdv_jeux(request: Request, id_rendez_vous: int,
                   formulaire: FormData = Depends(envois.formulaire)):
    """
    La liste à cocher de fin de rendez-vous : cocher ajoute, décocher retire.
    Seule la différence avec l'affichage s'écrit (`avant` : les cases
    cochées à l'affichage). Journalisé : `objet` = les deux nombres.
    """
    if (garde := _garde(request)):
        return garde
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


# ---------------------------------------------------------------------------
# Bureau — les sorties de valise (lot 4, `app/valises.py`)
# ---------------------------------------------------------------------------
# Toutes derrière `_garde`, le GET du contrôle au scan compris : c'est une
# écriture par GET (comme `/scanner/ranger`), sous la seule garde admin.
VALISES = f"{ACCUEIL}/valises"

PHRASES_VALISE = {
    "partie": None,   # phrase composée (`valises.phrase_depart`), voir `_page_sortie`
    "inconnue": "Choisissez une valise dans la liste : celle-ci n'est plus proposée.",
    "date": "La date de départ n'a pas pu être lue : rien n'a été enregistré.",
    "vide": None,     # phrase composée : la valise est nommée
    "modifiee": "Sortie enregistrée.",
    "rien": "Rien n'a changé.",
    "annulee": "Sortie annulée : rien n'a été gardé. Vous pouvez faire repartir la valise.",
    "controle": ("Le contrôle du retour est commencé : la sortie ne s'annule plus. "
                 "Terminez le retour, les jeux non revenus seront notés manquants."),
    "confirmer": "Cochez la case pour confirmer l'annulation de la sortie.",
    "disparue": "Cette sortie n'existe plus (elle a sans doute été annulée depuis une autre page).",
    "termine": None,  # phrase composée (`valises.phrase_termine`)
    "deja_termine": "Le retour était déjà terminé : rien n'a changé.",
    "rouverte": "Contrôle rouvert : les manquants sont de nouveau « pas encore revenus ».",
    "signale": ("Un manquant a déjà été signalé au carnet : le contrôle ne se rouvre plus. "
                "Un jeu revenu depuis se note « Retrouvé »."),
    "repartie": ("La valise est repartie depuis : ce contrôle ne se rouvre plus. "
                 "Un jeu revenu depuis se note « Retrouvé »."),
    "retrouve": None,  # phrase composée : le jeu est nommé
    "deja_retrouve": "Ce jeu était déjà noté retrouvé : rien n'a changé.",
    "pas_manquant": "Ce jeu n'est pas noté manquant : rien n'a changé.",
    "signalement": None,  # phrase composée
    "deja_signale": "Ce jeu est déjà signalé au carnet pour cette sortie : rien n'a changé.",
    "categorie": "Choisissez une catégorie dans la liste : rien n'a été signalé.",
}
# La section de la fiche où s'affiche la phrase d'un geste : celle où la
# redirection est ancrée (en tête de page, elle passerait hors de l'écran).
SECTION_VALISE = {"retrouve": "manquants", "deja_retrouve": "manquants",
                  "pas_manquant": "manquants", "signalement": "manquants",
                  "deja_signale": "manquants", "categorie": "manquants",
                  "modifiee": "corriger", "rien": "corriger",
                  "confirmer": "annuler", "controle": "annuler",
                  "signale": "rouvrir", "repartie": "rouvrir"}
# Les codes qui disent qu'un geste n'a rien fait parce qu'il ne le pouvait pas.
REFUS_VALISE = {"inconnue", "date", "vide", "controle", "confirmer", "disparue", "signale",
                "repartie", "pas_manquant", "categorie"}


def _vers_sortie(id_sortie: int, code: str, ancre: str = "", **extra) -> RedirectResponse:
    requete = urlencode({"ok": code, **extra})
    return RedirectResponse(f"{VALISES}/{id_sortie}?{requete}{'#' + ancre if ancre else ''}",
                            status_code=303)


def _phrase_sortie(conn, request: Request, sortie: dict) -> tuple[str | None, bool]:
    """Le message d'un geste sur la fiche de la sortie : (phrase, refus)."""
    code = request.query_params.get("ok", "")
    if code not in PHRASES_VALISE:
        return None, False
    if code == "partie":
        phrase = valises.phrase_depart(sortie["nb_jeux"], sortie["valise"])
        try:
            en_pret = int(request.query_params.get("en_pret", "0"))
        except ValueError:
            en_pret = 0
        if en_pret:
            phrase += (f" {en_pret} {services.pluriel(en_pret, 'jeu de la valise est noté', 'jeux de la valise sont notés')}"
                       " sorti au comptoir (un prêt jamais clos) : "
                       f"{services.pluriel(en_pret, 'il part', 'ils partent')} quand même dans la liste.")
        return phrase, False
    if code == "termine":
        return valises.phrase_termine(sortie["nb_manquants"]), False
    if code in ("retrouve", "signalement"):
        info = services.info_exemplaire(conn, request.query_params.get("ex", ""))
        nom = f"« {info['nom']} »" if info else "Le jeu"
        return ((f"{nom} noté retrouvé." if code == "retrouve" else
                 f"{nom} signalé au carnet de maintenance."), False)
    return PHRASES_VALISE[code], code in REFUS_VALISE


@router_admin.get("/valises")
def admin_valises(request: Request, rdv: str | None = None, valise: str | None = None):
    """Sorties en cours, puis passées ; « Faire partir une valise »."""
    if (garde := _garde(request)):
        return garde
    jour = _jour()
    code = request.query_params.get("ok", "")
    pre_coche = (int(rdv),) if rdv and rdv.isdigit() else ()
    conn = get_connection()
    try:
        rendez_vous.preparer(conn, jour)
        sorties = valises.lister(conn)
        a_partir = valises.valises_a_partir(conn)
        proposes = valises.rendez_vous_proposes(conn, jour, garder=pre_coche)
        valise_nom = None
        if valise and valise.isdigit():
            e = services.get_emplacement_rangement(conn, int(valise))
            valise_nom = e["nom"] if e else None
    finally:
        conn.close()
    phrase = PHRASES_VALISE.get(code)
    if code == "vide":
        phrase = (f"« {valise_nom or '?'} » est vide : aucune boîte du parc n'y est "
                  "rangée. Rangez-y ses jeux d'abord (mode rangement du scanner, ou "
                  "« Ranger les jeux » dans Rangement), puis faites-la partir.")
    return templates.TemplateResponse(
        request, "admin_valises.html",
        {"v": valises, "sorties": sorties, "a_partir": a_partir, "proposes": proposes,
         "pre_coche": pre_coche, "aujourd_hui": jour.isoformat(),
         "phrase": phrase, "refus": code in REFUS_VALISE})


@router_admin.post("/valises")
def admin_valise_partir(request: Request,
                        formulaire: FormData = Depends(envois.formulaire)):
    """Fait partir une valise : la sortie est créée, son contenu FIGÉ. Journalisé."""
    if (garde := _garde(request)):
        return garde
    id_emplacement = str(formulaire.get("id_emplacement", ""))
    depart_le = str(formulaire.get("depart_le", ""))
    ids_rdv = [str(v) for v in formulaire.getlist("rendez_vous")][:200]
    conn = get_connection()
    try:
        r = valises.faire_partir(conn, id_emplacement, depart_le, ids_rdv)
    finally:
        conn.close()
    if r["code"] == "deja_partie":
        # La valise est déjà dehors : la phrase mène à la sortie en cours.
        return _vers_sortie(r["id_sortie"], "deja_partie")
    if r["code"] != "partie":
        extra = f"&valise={id_emplacement.strip()}" if r["code"] == "vide" else ""
        return RedirectResponse(f"{VALISES}?ok={r['code']}{extra}#partir", status_code=303)
    journal.journaliser(request, MODULE, "valise_partie", ref=str(r["id_sortie"]),
                        objet=id_emplacement.strip())
    return _vers_sortie(r["id_sortie"], "partie", en_pret=len(r["en_pret"]))


def _page_sortie(request: Request, id_sortie: int, *, status_code: int = 200,
                 erreur_annulation: str | None = None):
    jour = _jour()
    conn = get_connection()
    try:
        sortie = valises.lire(conn, id_sortie)
        if sortie is None:
            return None
        liste = valises.contenu(conn, id_sortie)
        proposes = valises.rendez_vous_proposes(
            conn, jour, garder=tuple(r["id_rendez_vous"] for r in sortie["rendez_vous"]))
        categories = [dict(c) for c in services.categories_signalement_actives(conn)]
        phrase, refus = _phrase_sortie(conn, request, sortie)
    finally:
        conn.close()
    if request.query_params.get("ok") == "deja_partie":
        phrase, refus = (f"« {sortie['valise']} » est déjà partie : voici sa sortie "
                         "en cours. Contrôlez son retour avant de la faire repartir."), True
    return templates.TemplateResponse(
        request, "admin_valise.html",
        {"v": valises, "s": sortie, "contenu": liste, "proposes": proposes,
         "rattaches": {r["id_rendez_vous"] for r in sortie["rendez_vous"]},
         "categories": categories, "phrase": phrase, "refus": refus,
         "section": SECTION_VALISE.get(request.query_params.get("ok", "")),
         "erreur_annulation": erreur_annulation,
         "manquants": [j for j in liste if j["etat"] in (valises.MANQUANT, valises.RETROUVE)]},
        status_code=status_code)


@router_admin.get("/valises/{id_sortie:int}")
def admin_valise(request: Request, id_sortie: int):
    """La fiche d'une sortie : contenu figé, état de chaque jeu, manquants, corrections."""
    if (garde := _garde(request)):
        return garde
    page = _page_sortie(request, id_sortie)
    return page if page is not None else RedirectResponse(f"{VALISES}?ok=disparue",
                                                         status_code=303)


@router_admin.get("/valises/{id_sortie:int}/liste.pdf")
def admin_valise_pdf(request: Request, id_sortie: int):
    """« Imprimer la liste » : le contenu figé, une case par jeu, à glisser dans la valise."""
    if (garde := _garde(request)):
        return garde
    asso = services.nom_association()          # la route lit l'identité
    couleur = services.theme_association()["couleur"]
    conn = get_connection()
    try:
        sortie = valises.lire(conn, id_sortie)
        liste = valises.contenu(conn, id_sortie) if sortie else []
    finally:
        conn.close()
    if sortie is None:
        return RedirectResponse(f"{VALISES}?ok=disparue", status_code=303)
    return Response(
        content=exports.valise_pdf(sortie, liste, asso, couleur), media_type="application/pdf",
        headers={"Content-Disposition":
                 f'inline; filename="valise-{sortie["id_emplacement"]}-{sortie["depart_le"]}.pdf"'})


@router_admin.post("/valises/{id_sortie:int}/modifier")
def admin_valise_modifier(request: Request, id_sortie: int,
                          formulaire: FormData = Depends(envois.formulaire)):
    """Corrige la date de départ et les rendez-vous couverts (jamais le contenu). Journalisé."""
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        r = valises.modifier(conn, id_sortie, str(formulaire.get("depart_le", "")),
                             [str(v) for v in formulaire.getlist("rendez_vous")][:200])
    finally:
        conn.close()
    if r["code"] == "disparue":
        return RedirectResponse(f"{VALISES}?ok=disparue", status_code=303)
    if r["code"] == "modifiee":
        journal.journaliser(request, MODULE, "valise_sortie_modifiee", ref=str(id_sortie))
    return _vers_sortie(id_sortie, r["code"], "corriger")


@router_admin.post("/valises/{id_sortie:int}/annuler")
def admin_valise_annuler(request: Request, id_sortie: int, confirmation: str = Form("")):
    """Annule une sortie faite par erreur, avant tout contrôle. Journalisé."""
    if (garde := _garde(request)):
        return garde
    if confirmation != "oui":
        # Case oubliée (série admin, lot 10) : la fiche revient en 400, le
        # message sous la case, en focus ; rien d'écrit ni de journalisé.
        # Une sortie déjà contrôlée garde le refus d'avant, dans la zone.
        conn = get_connection()
        try:
            sortie = valises.lire(conn, id_sortie)
        finally:
            conn.close()
        if sortie is None:
            return RedirectResponse(f"{VALISES}?ok=disparue", status_code=303)
        if not sortie["en_cours"] or sortie["controle_commence"]:
            return _vers_sortie(id_sortie, "controle", "actions-definitives")
        return _page_sortie(request, id_sortie, status_code=400,
                            erreur_annulation=PHRASES_VALISE["confirmer"])
    conn = get_connection()
    try:
        code = valises.annuler(conn, id_sortie)
    finally:
        conn.close()
    if code == "annulee":
        journal.journaliser(request, MODULE, "valise_sortie_annulee", ref=str(id_sortie))
        return RedirectResponse(f"{VALISES}?ok=annulee", status_code=303)
    if code == "disparue":
        return RedirectResponse(f"{VALISES}?ok=disparue", status_code=303)
    return _vers_sortie(id_sortie, code, "actions-definitives")   # « controle » : refus dans la zone


# --- Le contrôle du retour ---------------------------------------------------
PHRASES_SCAN = {
    "revenu": "{nom} : revenu.",
    "deja": "{nom} était déjà noté revenu : rien n'a changé.",
    "retrouve": "{nom} était noté manquant : il est maintenant noté retrouvé.",
    "en_trop": ("{nom} n'était pas dans la valise au départ : rien n'a été noté. "
                "S'il doit y rester, rangez-le dans la valise."),
    "inconnu": "Aucune boîte ne porte le code « {code} » : rien n'a été noté.",
    "termine": "Le retour est terminé : {nom} n'est pas noté manquant, rien n'a changé.",
    "range": "{nom} est rangé dans la valise.",
    "retiree": "{nom} est une boîte retirée du parc : elle n'a pas été rangée.",
}
REFUS_SCAN = {"en_trop", "inconnu", "termine", "retiree"}


def _page_retour(request: Request, id_sortie: int, *, resultat: dict | None = None,
                 erreur_saisie: str | None = None, code_saisi: str = "",
                 status_code: int = 200):
    """L'écran de contrôle : avancée, dernier scan, caméra, ce qui reste, cases."""
    conn = get_connection()
    try:
        sortie = valises.lire(conn, id_sortie)
        if sortie is None:
            return RedirectResponse(f"{VALISES}?ok=disparue", status_code=303)
        liste = valises.contenu(conn, id_sortie)
    finally:
        conn.close()
    if not sortie["en_cours"] and resultat is None:
        return _vers_sortie(id_sortie, "deja_termine")
    phrase_scan = None
    if resultat is not None:
        # Le code de la boîte suit le nom : deux boîtes du même jeu partent
        # souvent dans la même valise.
        phrase_scan = PHRASES_SCAN[resultat["code"]].format(
            nom=(f"« {resultat['nom']} » ({resultat['id_exemplaire']})" if resultat.get("nom")
                 else "Cette boîte"),
            code=resultat.get("id_exemplaire", ""))
    try:
        cases_revenus = int(request.query_params.get("revenus", "-1"))
        cases_retires = int(request.query_params.get("retires", "0"))
    except ValueError:
        cases_revenus, cases_retires = -1, 0
    return templates.TemplateResponse(
        request, "admin_valise_retour.html",
        {"v": valises, "s": sortie, "contenu": liste,
         "restants": [j for j in liste if j["etat"] is None],
         "resultat": resultat, "phrase_scan": phrase_scan,
         "refus_scan": resultat is not None and resultat["code"] in REFUS_SCAN,
         "phrase_cases": (None if cases_revenus < 0 else
                          "Rien n'a changé." if not cases_revenus and not cases_retires else
                          f"Enregistré : {cases_revenus} "
                          f"{services.pluriel(cases_revenus, 'revenu', 'revenus')} de plus"
                          + (f", {cases_retires} remis « pas encore revenu »"
                             if cases_retires else "") + "."),
         "erreur_saisie": erreur_saisie, "code_saisi": code_saisi,
         "lettres": request.query_params.get("lettres") == "1",
         "lien_bascule": services.lien_bascule_clavier(request)},
        status_code=status_code)


@router_admin.get("/valises/{id_sortie:int}/retour")
def admin_valise_retour(request: Request, id_sortie: int):
    """« Contrôler le retour » : l'écran pose sa propre cible de scan."""
    if (garde := _garde(request)):
        return garde
    return _page_retour(request, id_sortie)


@router_admin.get("/valises/{id_sortie:int}/retour/saisie")
def admin_valise_retour_saisie(request: Request, id_sortie: int, code: str = "",
                               lettres: str = ""):
    """
    La saisie du code, sans caméra : le code tapé est résolu comme au scanner
    (`resoudre_code_saisi`, tolérant), puis la boîte passe par la MÊME adresse
    que le scan. Déclarée AVANT `/retour/{id_exemplaire}`, qu'elle masquerait
    sinon.
    """
    if (garde := _garde(request)):
        return garde
    saisi = (code or "").strip()
    conn = get_connection()
    try:
        ident, proches = services.resoudre_code_saisi(conn, saisi) if saisi else (None, [])
    finally:
        conn.close()
    if ident is None:
        return _page_retour(request, id_sortie, code_saisi=saisi,
                            erreur_saisie=(services.message_code_introuvable(saisi, proches)
                                           if saisi else "Tapez le code de la boîte."))
    suite = f"?{urlencode({'lettres': '1'})}" if lettres == "1" else ""
    return RedirectResponse(f"{VALISES}/{id_sortie}/retour/{quote(ident, safe='')}{suite}",
                            status_code=303)


@router_admin.get("/valises/{id_sortie:int}/retour/{id_exemplaire}")
def admin_valise_retour_scan(request: Request, id_sortie: int, id_exemplaire: str):
    """
    Cible du scan à l'écran de contrôle (`data-scan-cible`, voir
    `scanner.js::ouvrir`) : marque la boîte REVENUE, puis réaffiche l'écran,
    caméra prête, avec l'avancée.

    ÉCRITURE PAR GET, comme `/scanner/ranger` : `scanner.js` navigue en GET,
    et l'écriture est IDEMPOTENTE (`valises.scanner_retour`) — rejouer
    l'adresse ne change rien de plus. Pas de `resoudre_code_saisi` ici : le
    code vient d'un QR décodé, donc exact (même motif que `/scanner/ranger`).
    Sous la seule garde admin. Non journalisé (geste répété boîte après boîte).
    """
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        resultat = valises.scanner_retour(conn, id_sortie, id_exemplaire)
    finally:
        conn.close()
    if resultat["code"] == "disparue":
        return RedirectResponse(f"{VALISES}?ok=disparue", status_code=303)
    return _page_retour(request, id_sortie, resultat=resultat)


@router_admin.post("/valises/{id_sortie:int}/retour/cases")
def admin_valise_retour_cases(request: Request, id_sortie: int,
                              formulaire: FormData = Depends(envois.formulaire)):
    """Le contrôle sans caméra : une case par jeu, seule la différence s'écrit. Non journalisé."""
    if (garde := _garde(request)):
        return garde
    coches = [str(v) for v in formulaire.getlist("revenu")][:2000]
    avant = [str(v) for v in formulaire.getlist("avant")][:2000]
    conn = get_connection()
    try:
        r = valises.enregistrer_cases(conn, id_sortie, coches, avant)
    finally:
        conn.close()
    if r["code"] == "disparue":
        return RedirectResponse(f"{VALISES}?ok=disparue", status_code=303)
    if r["code"] == "termine":
        return _vers_sortie(id_sortie, "deja_termine")
    requete = urlencode({"revenus": r["revenus"], "retires": r["retires"]})
    return RedirectResponse(f"{VALISES}/{id_sortie}/retour?{requete}#cases", status_code=303)


@router_admin.post("/valises/{id_sortie:int}/retour/ranger")
def admin_valise_retour_ranger(request: Request, id_sortie: int,
                               id_exemplaire: str = Form("")):
    """« La ranger dans la valise » : une boîte en trop, rangée en un geste. Non journalisé."""
    if (garde := _garde(request)):
        return garde
    ident = id_exemplaire.strip()
    conn = get_connection()
    try:
        code = valises.ranger_dans_la_valise(conn, id_sortie, ident)
        info = services.info_exemplaire(conn, ident)
    finally:
        conn.close()
    if code == "disparue":
        return RedirectResponse(f"{VALISES}?ok=disparue", status_code=303)
    return _page_retour(request, id_sortie, resultat={
        "code": code, "nom": info["nom"] if info else None, "id_exemplaire": ident})


@router_admin.post("/valises/{id_sortie:int}/terminer")
def admin_valise_terminer(request: Request, id_sortie: int):
    """« Terminer le retour » : ce qui n'est pas revenu passe en manquant. Journalisé."""
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        r = valises.terminer(conn, id_sortie, _jour())
    finally:
        conn.close()
    if r["code"] == "disparue":
        return RedirectResponse(f"{VALISES}?ok=disparue", status_code=303)
    if r["code"] == "deja":
        return _vers_sortie(id_sortie, "deja_termine")
    journal.journaliser(request, MODULE, "valise_retour_termine", ref=str(id_sortie),
                        objet=f"{r['manquants']} {services.pluriel(r['manquants'], 'manquant', 'manquants')}")
    return _vers_sortie(id_sortie, "termine")


@router_admin.post("/valises/{id_sortie:int}/rouvrir")
def admin_valise_rouvrir(request: Request, id_sortie: int):
    """Rouvre un contrôle terminé par erreur, tant que rien n'est signalé. Journalisé."""
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        code = valises.rouvrir(conn, id_sortie)
    finally:
        conn.close()
    if code == "disparue":
        return RedirectResponse(f"{VALISES}?ok=disparue", status_code=303)
    if code == "rouverte":
        journal.journaliser(request, MODULE, "valise_retour_rouvert", ref=str(id_sortie))
    return _vers_sortie(id_sortie, "rien" if code == "en_cours" else code,
                        "rouvrir" if code in ("signale", "repartie") else "")


@router_admin.post("/valises/{id_sortie:int}/retrouve")
def admin_valise_retrouve(request: Request, id_sortie: int, id_exemplaire: str = Form("")):
    """« Retrouvé » : un manquant revenu après coup. Journalisé (la boîte en `objet`)."""
    if (garde := _garde(request)):
        return garde
    ident = id_exemplaire.strip()
    conn = get_connection()
    try:
        code = valises.retrouver(conn, id_sortie, ident)
    finally:
        conn.close()
    if code == "disparue":
        return _vers_sortie(id_sortie, "rien", "manquants")
    if code == "retrouve":
        journal.journaliser(request, MODULE, "valise_manquant_retrouve", ref=str(id_sortie),
                            objet=ident)
    return _vers_sortie(id_sortie, {"deja": "deja_retrouve"}.get(code, code), "manquants",
                        ex=ident)


@router_admin.post("/valises/{id_sortie:int}/signaler")
def admin_valise_signaler(request: Request, id_sortie: int, id_exemplaire: str = Form(""),
                          id_categorie: str = Form("")):
    """
    « Signaler » : une entrée au carnet de maintenance, au texte GÉNÉRÉ. La
    catégorie est validée ICI, parmi les catégories actives (`creer_signalement`
    ne le fait pas) ; sans aucune catégorie active, le signalement part sans
    catégorie (patron du signalement « pochette pas vide »), jamais refusé.
    Journalisé : la boîte en `objet`, jamais le texte.
    """
    if (garde := _garde(request)):
        return garde
    ident = id_exemplaire.strip()
    conn = get_connection()
    try:
        actives = {c["id_categorie"] for c in services.categories_signalement_actives(conn)}
        v = id_categorie.strip()
        if actives:
            if not v.isdigit() or int(v) not in actives:
                return _vers_sortie(id_sortie, "categorie", "manquants", ex=ident)
            categorie = int(v)
        else:
            categorie = None
        r = valises.signaler(conn, id_sortie, ident, categorie)
    finally:
        conn.close()
    if r["code"] == "disparue":
        return _vers_sortie(id_sortie, "rien", "manquants")
    if r["code"] == "signale":
        journal.journaliser(request, MODULE, "valise_manquant_signale", ref=str(id_sortie),
                            objet=ident)
    return _vers_sortie(id_sortie, {"signale": "signalement", "deja": "deja_signale"}.get(
        r["code"], r["code"]), "manquants", ex=ident)


# ---------------------------------------------------------------------------
# Bureau — kit de publication (lot 5, `app/kit_publication.py`)
# ---------------------------------------------------------------------------
# Des LECTURES : aucune écriture, aucune ligne de journal (ni à l'affichage
# ni au téléchargement d'une image, qui ne disent rien de ce qui sera publié).
# Les images portent l'adresse et l'horaire d'un rendez-vous, publics par
# ailleurs ; elles restent néanmoins derrière la garde, comme tout l'écran du
# bureau. Le kit ne publie RIEN : ni API de réseau social, ni e-mail.
def _adresses_publiques(request: Request) -> tuple[str, str]:
    """(page publique, abonnement .ics), à partir de `BASE_URL` (figée par les QR)."""
    from app.routes.admin import _base_url
    base = _base_url(request)
    return f"{base}/rendez-vous", f"{base}/rendez-vous/agenda.ics"


def _identite_visuel() -> dict:
    """
    Ce que le dessin prend de l'instance, lu PAR LA ROUTE : la couleur de
    thème (base de prêt), le nom de l'association, et le logo DÉPOSÉ par le
    bureau (aucun logo sinon : voir `kit_publication._logo`).
    """
    conn = get_connection()
    try:
        couleur = services.lire_couleur_association(conn)
    finally:
        conn.close()
    return {"couleur": couleur, "nom_association": services.nom_association(),
            "chemin_logo": logo.chemin_regle(logo.NOM_LOGO) if logo.logo_regle() else None}


def _format_kit(request: Request) -> str:
    valeur = request.query_params.get("format", "")
    return valeur if valeur in kit_publication.FORMATS else kit_publication.FORMAT_DEFAUT


def _reponse_png(contenu: bytes, nom_fichier: str) -> Response:
    # `private` : une image de l'écran du bureau ne va dans aucun cache
    # partagé ; cinq minutes suffisent à ce que l'aperçu et le bouton
    # « Partager » (qui récupère la même adresse) ne la dessinent qu'une fois.
    return Response(content=contenu, media_type="image/png", headers={
        "Content-Disposition": f'inline; filename="{nom_fichier}"',
        "Cache-Control": "private, max-age=300"})


def _contexte_kit_rdv(request: Request, rdv: dict) -> dict:
    """La section « Publier » de la fiche : l'état, puis ce que l'état permet."""
    etat = kit_publication.etat_kit(rdv, _jour())
    url_page, _ = _adresses_publiques(request)
    format_ = _format_kit(request)
    contexte = {"etat": etat, "format": format_, "formats": kit_publication.FORMATS,
                "adresse": f"{ACCUEIL}/{rdv['id_rendez_vous']}"}
    if etat == "annule":
        contexte["texte"] = kit_publication.texte_annulation(rdv, url_page)
    elif etat == "pret":
        nom = services.nom_association()
        contexte.update(
            texte=kit_publication.texte_annonce(rdv, url_page),
            alt=kit_publication.alt_rendez_vous(rdv, nom),
            image=f"{ACCUEIL}/{rdv['id_rendez_vous']}/visuel.png?format={format_}",
            nom_fichier=kit_publication.nom_fichier_rendez_vous(rdv, format_))
    return contexte


@router_admin.get("/{id_rendez_vous:int}/visuel.png")
def admin_rdv_visuel(request: Request, id_rendez_vous: int):
    """Le visuel d'un rendez-vous à annoncer ; 404 s'il n'y a rien à annoncer."""
    if (garde := _garde(request)):
        return garde
    rdv = _lire_rdv(id_rendez_vous)
    if rdv is None or kit_publication.etat_kit(rdv, _jour()) != "pret":
        return Response(status_code=404)
    format_ = _format_kit(request)
    url_page, _ = _adresses_publiques(request)
    visuel = kit_publication.visuel_rendez_vous(
        rdv, format_=format_, adresse_publique=kit_publication.adresse_sans_protocole(url_page),
        **_identite_visuel())
    return _reponse_png(visuel.png(), kit_publication.nom_fichier_rendez_vous(rdv, format_))


def _mois_kit(request: Request) -> tuple[date, bool]:
    """
    Le mois demandé (`?mois=AAAA-MM`), du mois courant à l'horizon des
    rendez-vous créés d'avance ; sinon le mois courant, et Vrai pour le dire.
    """
    jour = _jour()
    courant = jour.replace(day=1)
    valeur = request.query_params.get("mois", "")
    if not valeur:
        return courant, False
    try:
        mois = date.fromisoformat(valeur + "-01")
    except ValueError:
        return courant, True
    if not courant <= mois <= rendez_vous.horizon(jour).replace(day=1):
        return courant, True
    return mois, False


def _programme(mois: date) -> tuple[list[dict], dict]:
    """Les rendez-vous publics non annulés du mois (à partir d'aujourd'hui), et les écartés."""
    jour = _jour()
    fin = rendez_vous.ajouter_mois(mois, 1) - timedelta(days=1)
    conn = get_connection()
    try:
        rendez_vous.preparer(conn, jour)
        tous = rendez_vous.lister(conn, depuis=max(mois, jour), jusqu_au=fin)
    finally:
        conn.close()
    retenus = [r for r in tous if r["annonce_publique"] and not r["annule"]]
    ecartes = {"annules": sum(1 for r in tous if r["annonce_publique"] and r["annule"]),
               "non_annonces": sum(1 for r in tous if not r["annonce_publique"])}
    return retenus, ecartes


@router_admin.get("/publier")
def admin_publier(request: Request):
    """Le programme du mois : visuels, texte, et ce qu'il faut pour la lettre."""
    if (garde := _garde(request)):
        return garde
    mois, mois_inconnu = _mois_kit(request)
    format_ = _format_kit(request)
    retenus, ecartes = _programme(mois)
    mois_iso = mois.isoformat()[:7]
    mois_txt = rendez_vous.libelle_mois(mois.isoformat())
    url_page, url_agenda = _adresses_publiques(request)
    nom = services.nom_association()
    pages = kit_publication.pages_programme(retenus, format_)
    images = [{"url": f"{ACCUEIL}/publier/programme.png?mois={mois_iso}&format={format_}&page={i}",
               "nom_fichier": kit_publication.nom_fichier_programme(mois_iso, format_, i, len(pages)),
               "alt": kit_publication.alt_programme(page, mois_txt, nom),
               "page": i}
              for i, page in enumerate(pages, start=1)]
    jour = _jour()
    choix_mois = [rendez_vous.ajouter_mois(jour.replace(day=1), n) for n in (0, 1)]
    return templates.TemplateResponse(request, "admin_rendez_vous_publier.html", {
        "mois_iso": mois_iso, "mois_txt": mois_txt, "mois_inconnu": mois_inconnu,
        "choix_mois": [{"iso": m.isoformat()[:7], "txt": rendez_vous.libelle_mois(m.isoformat())}
                       for m in choix_mois],
        "format": format_, "formats": kit_publication.FORMATS, "retenus": retenus,
        "ecartes": ecartes, "images": images,
        "texte": kit_publication.texte_programme(retenus, mois_txt, url_page) if retenus else "",
        "texte_lettre": (kit_publication.texte_lettre(retenus, mois_txt, url_page, url_agenda)
                         if retenus else ""),
        "url_page": url_page, "url_agenda": url_agenda})


@router_admin.get("/publier/programme.png")
def admin_publier_png(request: Request):
    """Une image du programme du mois ; 404 si le mois est vide ou la page hors bornes."""
    if (garde := _garde(request)):
        return garde
    mois, _ = _mois_kit(request)
    format_ = _format_kit(request)
    retenus, _ = _programme(mois)
    pages = kit_publication.pages_programme(retenus, format_)
    try:
        page = int(request.query_params.get("page", "1"))
    except ValueError:
        page = 1
    if not 1 <= page <= len(pages):
        return Response(status_code=404)
    url_page, _ = _adresses_publiques(request)
    mois_iso = mois.isoformat()[:7]
    visuel = kit_publication.visuel_programme(
        pages[page - 1], rendez_vous.libelle_mois(mois.isoformat()), format_=format_,
        adresse_publique=kit_publication.adresse_sans_protocole(url_page),
        page=page, nb_pages=len(pages), **_identite_visuel())
    return _reponse_png(visuel.png(),
                        kit_publication.nom_fichier_programme(mois_iso, format_, page, len(pages)))
