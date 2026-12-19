"""
Routes du CATALOGUE PUBLIC — consultation en lecture seule (spec §5.2).

Ces écrans sont PUBLICS : aucune donnée personnelle, aucun bouton d'action, pas
de jeton requis. Ils constituent la « couche de lecture » réutilisable.

Routes principales :
- GET /jeu/<id_exemplaire> : fiche d'un exemplaire (URL encodée dans le QR).
- GET /catalogue          : liste des titres + recherche/filtres.
- GET /apropos            : page « À propos » (association, contact, licence…).

Pattern commun : on ouvre une connexion, on délègue tout le calcul à
`app.services`, on ferme la connexion (try/finally), puis on rend un gabarit.
Les routes ne contiennent PAS de logique métier ni de SQL.
"""

from urllib.parse import urlencode

from fastapi import APIRouter, Query, Request

from app import (admin_auth, auth, bgg, bgg_api, categories_jeu, jeux_rendez_vous,
                 rendez_vous, services, vignettes)
from app.db import get_connection
from app.modules import module_visible
from app.templating import lien_filtre_tous, templates
from app.tournoi import services as tournoi_services
from app.tournoi.db import get_connection as get_tournoi_connection
from app.version import APP_VERSION, nouveautes_recentes, puce_en_html

# `tags` regroupe ces routes dans la doc auto (/docs).
router = APIRouter(tags=["catalogue"])

# Fenêtre du bloc « ça commence bientôt » de l'accueil (minutes). L'écran de
# salle utilise la même fusion avec une fenêtre plus large (2 h) : il est lu de
# loin, de passage, tandis qu'on consulte l'accueil pour savoir quoi faire tout
# de suite.
FENETRE_IMMINENTS_MIN = 60

# Filtre « lieu » du catalogue (lot agenda-1) : au-delà de ce nombre de lieux,
# la ligne de pastilles sous le titre cède la place à une liste déroulante. Huit
# liens de 44 px, un par ligne quand les noms sont longs, occupent déjà
# l'écran d'un téléphone avant le premier jeu ; une association en compte
# ordinairement deux ou trois.
SEUIL_LIENS_LIEUX = 8

# Bloc « Prochains rendez-vous » de l'accueil (lot accueil-2, arbitrage B
# tranché par Simon le 2026-12-19) : les trois prochains, annulés compris.
# La page /rendez-vous montre les autres.
NB_RENDEZ_VOUS_ACCUEIL = 3


@router.get("/")
def accueil(request: Request):
    """
    Page d'accueil publique du système (remplace le catalogue comme point
    d'entrée). Donne accès aux outils publics (catalogue, tournois, programme),
    rappelle le nombre de jeux disponibles au prêt et annonce **ce qui commence
    dans l'heure** — tournois ET animations mélangés, triés par heure.

    Toute l'année (lot accueil-2) : la frise « Programme du week-end » et le
    bouton « Programme » ne paraissent que s'il reste une séance publique à
    venir (même règle que le menu du visiteur) ; les prochains rendez-vous,
    hors des jours de l'événement. Aucune écriture : les rendez-vous
    réguliers ne sont PAS préparés ici (`rendez_vous.preparer` écrit), on lit
    ceux qui existent.

    Lectures. Le menu (`menu_navigation`, mémorisé pour la requête et repris
    tel quel par `base.html`) a déjà lu la visibilité des modules et, pour un
    visiteur, la règle « à venir » : la route les reprend au lieu de les
    relire. Une connexion à la base de prêt (chiffres, date, rendez-vous,
    tombola), une à la base des tournois si l'un de ses modules est visible.
    Chaque base est lue par sa route : la date vit dans la base de prêt, la
    route la transmet au module tournoi.
    """
    from datetime import datetime

    from app import tombola
    from app.menu import menu_navigation
    from app.services import FUSEAU_UTC
    from app.tournoi import programme, vues
    from app.tournoi.grille import jours_de_l_evenement

    menu = menu_navigation(request)
    # Si un module est désactivé (ou réservé aux bénévoles, pour un
    # visiteur non activé), on ne calcule même pas ses données — sinon
    # l'accueil afficherait le contenu d'un module que l'administrateur vient
    # de masquer. Les sources sont indépendantes : l'une peut manquer sans que
    # l'autre disparaisse. La tombola : pour un visiteur, le bloc n'apparaît
    # qu'en état « tous » ; en « discret », /tombola répond mais l'accueil ne
    # la montre pas (« lien masqué »), et en « bénévoles » seuls les
    # bénévoles la voient. Même règle pour les rendez-vous.
    voir_tournois = menu.visible(request, "tournois")
    voir_programme = menu.visible(request, "programme")
    voir_tombola = menu.visible(request, "tombola")
    voir_rdv = menu.visible(request, "rendez_vous")

    jour = rendez_vous.aujourd_hui()
    prochains_rdv = []
    tirages_tombola = []
    conn = get_connection()
    try:
        total, disponible = services.compter_exemplaires_disponibles(conn)
        jours = jours_de_l_evenement(services.lire_parametre(conn, "evenement_date"))
        # Les jours de l'événement, l'accueil est à l'événement : pas de
        # rendez-vous (arbitrage C, Simon, 2026-12-19). En préparation et le
        # reste de l'année, les prochains, annulés compris, comme la page
        # publique (le public venu pour rien est le pire cas).
        if voir_rdv and jour not in jours:
            prochains_rdv = rendez_vous.lister(conn, depuis=jour, publics_seulement=True,
                                               limite=NB_RENDEZ_VOUS_ACCUEIL)
        if voir_tombola:
            tirages_tombola = tombola.numeros_affiches(conn)
    finally:
        conn.close()

    # « Reste-t-il une séance publique à venir ? » : la règle du menu
    # (`vues.seance_publique_a_venir`). Le menu du visiteur l'a déjà lue
    # (`Menu.programme_a_venir`) ; pour un bénévole il ne la lit pas (None),
    # et la route la pose dans la connexion qu'elle ouvre de toute façon.
    a_venir = menu.programme_a_venir
    imminents = []
    planning = []
    if voir_tournois or voir_programme:
        conn_t = get_tournoi_connection()
        try:
            # UNE seule fusion, la même que celle de l'écran de salle : deux
            # implémentations divergeraient le jour de l'événement.
            imminents = [
                e for e in programme.imminents(conn_t, FENETRE_IMMINENTS_MIN)
                if (e["source"] == "tournoi" and voir_tournois)
                or (e["source"] == "programme" and voir_programme)
            ]
            if a_venir is None:
                a_venir = vues.seance_publique_a_venir(
                    conn_t, jours, datetime.now(FUSEAU_UTC),
                    programme=voir_programme, tournois=voir_tournois)
            if a_venir and jours:
                planning = programme.planning_fusionne(
                    conn_t, jours,
                    avec_tournois=voir_tournois, avec_programme=voir_programme)
        finally:
            conn_t.close()
    else:
        a_venir = False

    planning_non_vide = any(not j["vide"] for j in planning)
    return templates.TemplateResponse(
        request, "accueil.html",
        {"total": total, "disponible": disponible, "imminents": imminents,
         "planning": planning, "planning_non_vide": planning_non_vide,
         "tirages_tombola": tirages_tombola, "prochains_rdv": prochains_rdv,
         "voir_tournois": voir_tournois, "voir_programme": voir_programme,
         "programme_a_venir": bool(a_venir),
         "deux_colonnes": bool(planning_non_vide or imminents or prochains_rdv)},
    )


@router.get("/aide")
def aide(request: Request):
    """Page d'aide / mode d'emploi bénévole (publique, liée depuis le menu)."""
    return templates.TemplateResponse(request, "aide.html", {})


@router.get("/rangement/aide")
def rangement_aide(request: Request):
    """Aide / mode d'emploi spécifique au rangement des boîtes (publique)."""
    return templates.TemplateResponse(request, "rangement_aide.html", {})


@router.get("/apropos")
def apropos(request: Request):
    """
    Page « À propos » (publique) : association, objet du site, contact,
    crédits, auteur, licence et version. Sans jeton requis.

    Trois de ces contenus sont des RÉGLAGES et non du texte en dur (présentation
    de l'association, adresse de contact, URL du dépôt du code) : cette page
    n'est donc plus statique, elle ouvre UNE connexion de prêt et lit les trois
    valeurs d'un coup. Une seule connexion, et non trois lectures successives :
    ce sont trois lignes de la même table.

    Ces valeurs ne passent PAS par le context processor d'app/templating.py, à
    la différence du nom de l'association : tout ce qui y passe est injecté dans
    le rendu de TOUTES les pages, page d'erreur 500 comprise, et elles ne
    servent qu'ici.

    LA PAGE RÉPOND MÊME SI LA BASE EST INDISPONIBLE. C'est la seule page qui
    porte la licence, le crédit d'auteur et le lien vers le code source : elle
    doit rester lisible quand le reste du site ne l'est plus. Une lecture qui
    échoue retombe donc sur « aucun réglage » — sections masquées, URL du dépôt
    par repli — plutôt que sur une erreur 500.
    """
    from app.config import DEPOT_URL

    presentation = None
    contact = None
    depot_url = DEPOT_URL
    # Mention « Powered by BGG » (conditions d'utilisation de BoardGameGeek) :
    # dès que l'instance UTILISE BGG — jeton configuré, lien public coché,
    # images publiques cochées, ou copies déjà en base. Ce dernier cas compte :
    # une valeur reprise de BGG finit sur la fiche publique et sur l'étiquette,
    # même une fois le jeton retiré. La case des images est couverte en
    # pratique par les copies (pas d'image sans fiche) ; elle compte quand même,
    # par cohérence avec le lien. Aucun appel réseau : lectures locales.
    mention_bgg = bgg_api.disponible()
    try:
        conn = get_connection()
        try:
            presentation = services.lire_presentation_association(conn)
            contact = services.lire_contact_association(conn)
            depot_url = services.lire_depot_url(conn)
            mention_bgg = (mention_bgg or services.lire_bgg_lien_public(conn)
                           or services.lire_bgg_images_publiques(conn)
                           or services.copies_bgg_presentes(conn))
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - repli volontairement total, voir docstring
        pass

    return templates.TemplateResponse(
        request, "apropos.html",
        {"version": APP_VERSION,
         # Puces du changelog : Markdown simple mis en forme, texte échappé.
         "nouveautes": [puce_en_html(p) for p in nouveautes_recentes()],
         "presentation": services.paragraphes(presentation),
         "contact": contact,
         "depot_url": depot_url,
         "lien_versions": services.lien_journal_versions(depot_url),
         "mention_bgg": mention_bgg},
    )


@router.get("/jeu/{id_exemplaire}")
def fiche(request: Request, id_exemplaire: str):
    """
    Affiche la fiche publique d'un exemplaire.

    C'est la cible des QR codes (``/jeu/<id>``). On montre les caractéristiques
    du jeu et sa disponibilité au niveau titre (X/Y exemplaires dispo).

    Args:
        request: requête (nécessaire à Jinja2).
        id_exemplaire: identifiant lu dans l'URL (TEXT).

    Returns:
        La page fiche.html. Statut 200 si l'exemplaire existe — retiré du
        parc compris, la page dit alors « Cette boîte ne fait plus partie du
        catalogue » —, 404 sinon (le gabarit gère le cas « inconnu » avec un
        message convivial). Un QR ÉPHÉMÈRE encore vierge (lot comptoir-8a)
        reste un 404 — la page n'existe pas encore — mais dit au visiteur de
        demander à un bénévole, et au bénévole mène à « Nommer ce jeu ».
    """
    conn = get_connection()
    try:
        info = services.info_exemplaire(conn, id_exemplaire)
        total = disponible = 0
        emplacement = None
        lien_bgg = None
        image_boite = None
        categories = []
        boites = []
        autre_boite = None
        jeux_rdv = []
        if info is not None and info["retiree_le"]:
            # Boîte RETIRÉE (lot comptoir-6) : son QR est peut-être encore
            # collé. Jamais un 404 : la page le dit, et mène au jeu s'il lui
            # reste une boîte au parc. Rien d'autre n'est calculé.
            autre_boite = services.premiere_boite_au_parc(conn, info["reference_titre"])
        elif info is not None:
            total, disponible = services.dispo_par_titre(conn, info["reference_titre"])
            # État de chaque boîte, avec la durée de sortie : bénévoles
            # seulement (retour terrain, 1.34). Pas de requête pour le public.
            if auth.peut_ecrire(request):
                boites = services.exemplaires_du_titre(conn, info["reference_titre"])
            categories = services.categories_du_titre(conn, info["reference_titre"])
            # Lien vers la fiche BoardGameGeek : seulement si l'instance l'a
            # choisi (/admin/identite, décoché par défaut). Un simple lien,
            # construit du seul identifiant : aucun appel réseau.
            if info["bgg_id"] and services.lire_bgg_lien_public(conn):
                lien_bgg = bgg.url_fiche(info["bgg_id"])
            # Image de la boîte (série « images », lot 2) : seulement si
            # l'instance l'a choisi (/admin/identite, décoché par défaut) et
            # que la copie locale existe pour l'adresse en base. Jamais
            # l'adresse BGG : la page publique ne charge rien d'ailleurs (CSP).
            # Sans copie, rien — ni balise, ni cadre vide.
            if info["bgg_id"] and services.lire_bgg_images_publiques(conn):
                copie = services.lire_fiche_bgg(conn, info["bgg_id"])
                if copie and copie["trouve"]:
                    image_boite = vignettes.url(info["bgg_id"], copie.get("vignette"))
            # Emplacement de rangement (docs/conception-rangement.md §7) :
            # seulement si le réglage de visibilité l'autorise pour ce
            # visiteur ET qu'un emplacement est effectivement renseigné
            # (jamais de « non renseigné » anxiogène).
            if services.rangement_visible(request):
                emplacement = services.emplacement_actuel(conn, id_exemplaire)
            # « Joué ce soir » (série soirees, lot 3) : le QR ouvert par
            # l'appareil photo mène ici, pas à /pret. Session BUREAU OU ADMIN pendant un
            # rendez-vous en cours seulement ; le public ne voit jamais rien.
            if admin_auth.bureau_ou_admin(request):
                jeux_rdv = jeux_rendez_vous.propositions(conn, id_exemplaire)
    finally:
        conn.close()

    # Un lien par catégorie vers le catalogue filtré sur sa CLÉ. Jeu tout
    # sorti : vers les jeux DISPONIBLES de cette catégorie (voir
    # fiche.html), sinon vers tous les autres.
    tout_sorti = disponible == 0
    liens_categories = [
        {"nom": c["nom"],
         "url": _url_catalogue({"cles": [c["cle"]], "dispo": tout_sorti})}
        for c in categories]
    return templates.TemplateResponse(
        request,
        "fiche.html",
        {"id_exemplaire": id_exemplaire, "info": info,
         "total": total, "disponible": disponible, "emplacement": emplacement,
         "lien_bgg": lien_bgg, "image_boite": image_boite,
         "liens_categories": liens_categories, "boites": boites,
         "autre_boite": autre_boite, "jeux_rdv": jeux_rdv,
         "ephemere_vierge": info is None and services.est_code_ephemere(id_exemplaire)},
        status_code=200 if info else 404,
    )


def _entier_ou_none(valeur: str | None) -> int | None:
    """
    Convertit une valeur de formulaire (chaîne) en entier, ou None.

    Les menus du filtre renvoient "" pour « tous » et une valeur numérique
    sinon. On accepte donc des chaînes et on renvoie None si vide ou non
    numérique (plutôt que de laisser FastAPI rejeter la requête en 422).

    Args:
        valeur: la valeur brute du paramètre de requête.

    Returns:
        L'entier correspondant, ou None.
    """
    if valeur is None or valeur.strip() == "":
        return None
    try:
        return int(valeur)
    except ValueError:
        return None


def lieux_du_catalogue(conn) -> list[dict]:
    """
    Les lieux que le filtre « lieu » du catalogue propose : ACTIFS et reliés
    à un emplacement, dans l'ordre de `rendez_vous.lister_lieux`. Seuls
    l'identifiant, le nom du lieu et son emplacement sortent d'ici : le NOM
    de l'emplacement (« Valise 2 ») reste soumis au réglage de rangement et
    ne doit jamais atteindre le gabarit public.
    """
    return [{"id_lieu": l["id_lieu"], "nom": l["nom"],
             "id_emplacement": l["id_emplacement"]}
            for l in rendez_vous.lister_lieux(conn, actifs_seulement=True)
            if l["id_emplacement"] is not None]


def url_catalogue_lieu(id_lieu: int) -> str:
    """
    L'adresse du catalogue filtré sur un lieu de rendez-vous :
    `/catalogue?lieu=<id_lieu>`. Domicile UNIQUE de cette adresse, que la
    page publique des rendez-vous appellera (lot agenda-2) : elle se
    construit ici, à côté de la route qui la lit, par le même
    `_url_catalogue` que tous les filtres. Un lieu archivé ou sans
    emplacement ne casse rien : la route ignore alors le filtre.
    """
    return _url_catalogue({"lieu": id_lieu})


@router.get("/catalogue")
def catalogue(request: Request, categorie: list[str] = Query(default=[]),
              q: str | None = None, age: str | None = None,
              joueurs: str | None = None, dispo: str | None = None,
              lieu: str | None = None):
    """
    Liste publique des jeux, avec recherche et filtres combinés.

    Les filtres (tous optionnels) viennent du panneau dépliable de
    catalogue.html, en GET : `q` (texte), `categorie` (RÉPÉTÉ, une valeur par
    case cochée), `age`, `joueurs`, `dispo` (case « disponibles seulement »,
    `1` si cochée). On les normalise ici (chaînes vides → None, conversion
    entière/booléenne) avant de déléguer la requête à
    `services.lister_catalogue`.

    `categorie` est déclaré en LISTE : en `str | None`, FastAPI ne garderait
    que la dernière valeur d'un paramètre répété. Chaque valeur est découpée
    puis mise en clé (`categories_jeu.cles_du_filtre`) : les anciennes
    adresses, qui portaient la case entière (« Cartes, Ambiance ») ou une
    graphie (« Stratégie »), filtrent comme avant le passage aux cases. Une
    clé inconnue est ignorée (lecture publique : rien à refuser).

    Args:
        request: requête (nécessaire à Jinja2).
        categorie, q, age, joueurs, dispo: paramètres de requête bruts (chaînes).
        lieu: identifiant d'un lieu de rendez-vous (lot agenda-1). Le filtre
            n'existe que si le module « Nos rendez-vous » est visible pour ce
            visiteur (`module_visible`, désactivé par défaut) ; un lieu
            invalide, inconnu, archivé ou sans emplacement est IGNORÉ sans
            erreur (une vieille adresse partagée ne donne jamais une page
            d'erreur), et sans puce.

    Returns:
        La page catalogue.html, avec la liste filtrée, les valeurs possibles des
        menus, et l'état courant des filtres (pour ré-afficher le formulaire).
    """
    # Normalisation des entrées : "" -> None, "12" -> 12.
    q = (q or "").strip() or None
    age_i = _entier_ou_none(age)
    joueurs_i = _entier_ou_none(joueurs)
    dispo_seulement = dispo == "1"

    # Filtre « lieu » : rien n'est lu (ni lieux ni paramètre) si le module
    # des rendez-vous n'est pas visible pour ce visiteur.
    avec_lieux = module_visible(request, "rendez_vous")
    lieu_i = _entier_ou_none(lieu) if avec_lieux else None

    conn = get_connection()
    try:
        vocabulaire = {c["cle"]: c["nom"] for c in services.lister_categories_jeu(conn)}
        cles = categories_jeu.cles_du_filtre(categorie, vocabulaire)
        lieux = lieux_du_catalogue(conn) if avec_lieux else []
        lieu_choisi = next((l for l in lieux if l["id_lieu"] == lieu_i), None)
        ages = services.ages_disponibles(conn)
        max_j = services.max_joueurs(conn)
        jeux = services.lister_catalogue(
            conn, cles, q, age_i, joueurs_i, dispo_seulement,
            id_emplacement=lieu_choisi["id_emplacement"] if lieu_choisi else None)
        derniers = services.derniers_achats(conn, 10)
    finally:
        conn.close()

    filtres = {"q": q, "cles": cles, "age": age_i, "joueurs": joueurs_i,
               "dispo": dispo_seulement,
               "lieu": lieu_choisi["id_lieu"] if lieu_choisi else None}
    noms_lieux = {lieu_choisi["id_lieu"]: lieu_choisi["nom"]} if lieu_choisi else {}
    # Filtres du PANNEAU (le lieu a sa propre ligne hors du panneau) : ils
    # l'ouvrent. `filtres_actifs` affiche « Réinitialiser » dès qu'un filtre,
    # lieu compris, est posé.
    panneau = bool(q or cles or age_i is not None or joueurs_i is not None
                   or dispo_seulement)
    actifs = panneau or lieu_choisi is not None
    chips = _puces_filtres(filtres, vocabulaire, noms_lieux)
    # Hors catégories : le lieu en est un, le message « aucun jeu ne porte
    # cette catégorie » ne peut plus accuser les catégories seules.
    hors_lieu = bool(q or age_i is not None or joueurs_i is not None
                     or dispo_seulement)
    autres_filtres = hors_lieu or lieu_choisi is not None
    # Ligne de pastilles hors du panneau : chaque lien garde les autres filtres.
    liens_lieux = [
        {"nom": l["nom"], "url": _url_catalogue({**filtres, "lieu": l["id_lieu"]}),
         "id_lieu": l["id_lieu"],
         "choisi": lieu_choisi is not None and l["id_lieu"] == lieu_choisi["id_lieu"]}
        for l in lieux]
    return templates.TemplateResponse(
        request,
        "catalogue.html",
        {"jeux": jeux,
         "cases_categories": categories_jeu.cases_a_cocher(vocabulaire, cles),
         "nb_categories": len(cles),
         # Liste vide avec au moins une catégorie cochée : le message le dit,
         # et « Retirer les catégories » garde tous les autres filtres.
         "url_sans_categories": _url_catalogue({**filtres, "cles": []}),
         "autres_filtres": autres_filtres,
         "ages": ages, "max_joueurs": max_j,
         "q": q, "age": age_i, "joueurs": joueurs_i,
         "dispo": dispo_seulement,
         "filtres_actifs": actifs, "panneau_ouvert": panneau,
         "chips": chips, "derniers_achats": derniers,
         "liens_lieux": liens_lieux,
         # Les pastilles (en deçà du seuil) : « Tous » en tête, le catalogue
         # sans lieu, les autres filtres gardés (lot agenda-6). La liste
         # déroulante a déjà son « Tous les lieux ».
         "pastilles_lieux": ([lien_filtre_tous(_url_catalogue({**filtres, "lieu": None}),
                                               lieu_choisi is None)] + liens_lieux
                             if liens_lieux else []),
         "lieux_en_liste": len(liens_lieux) > SEUIL_LIENS_LIEUX,
         "lieu_choisi": lieu_choisi["nom"] if lieu_choisi else None,
         "lieu_id": lieu_choisi["id_lieu"] if lieu_choisi else None,
         # Liste vide avec le lieu seul posé : « aucun jeu rangé à ce lieu ».
         "vide_lieu_seul": lieu_choisi is not None and not cles and not hors_lieu,
         # Champs cachés de la liste déroulante des lieux (au-delà du seuil) :
         # les autres filtres, pour qu'« Afficher » les garde.
         "champs_hors_lieu": [(k, v) for k, v in _params_catalogue(filtres)
                              if k != "lieu"]},
    )


def _url_catalogue(filtres: dict) -> str:
    """
    L'adresse du catalogue pour ces filtres (`q`, `cles`, `age`, `joueurs`,
    `dispo`, `lieu`) : `categorie` y est RÉPÉTÉ, une fois par clé.
    """
    requete = urlencode(_params_catalogue(filtres))
    return "/catalogue?" + requete if requete else "/catalogue"


def _params_catalogue(filtres: dict) -> list[tuple[str, object]]:
    """Les paramètres de requête de ces filtres, dans l'ordre de l'adresse."""
    params: list[tuple[str, object]] = []
    if filtres.get("q"):
        params.append(("q", filtres["q"]))
    params += [("categorie", k) for k in filtres.get("cles") or ()]
    if filtres.get("age") is not None:
        params.append(("age", filtres["age"]))
    if filtres.get("joueurs") is not None:
        params.append(("joueurs", filtres["joueurs"]))
    if filtres.get("dispo"):
        params.append(("dispo", "1"))
    if filtres.get("lieu") is not None:
        params.append(("lieu", filtres["lieu"]))
    return params


def _puces_filtres(filtres: dict, vocabulaire: dict[str, str],
                   noms_lieux: dict[int, str] | None = None) -> list[dict]:
    """
    Construit la liste des « puces » de filtres actifs, chacune avec le lien qui
    RETIRE ce seul filtre (en conservant les autres). Une puce PAR CATÉGORIE
    cochée : la sienne retire cette seule catégorie.

    Args:
        filtres: filtres normalisés en cours (`q`, `cles`, `age`, `joueurs`,
            `dispo`, `lieu`), comme pour `_url_catalogue`.
        vocabulaire: clé -> graphie, pour le libellé des puces de catégorie.
        noms_lieux: id du lieu -> nom du LIEU (jamais celui de son
            emplacement), pour la puce du filtre « lieu ». Un lieu absent de
            ce dictionnaire ne donne pas de puce.

    Returns:
        Liste de dicts ``{"label": str, "url": str}``, dans l'ordre d'affichage.
        Vide si aucun filtre n'est posé.
    """
    def _url_sans(**retrait):
        return _url_catalogue({**filtres, **retrait})

    puces = []
    lieu = filtres.get("lieu")
    if lieu is not None and lieu in (noms_lieux or {}):
        puces.append({"label": noms_lieux[lieu], "url": _url_sans(lieu=None)})
    q, cles = filtres.get("q"), filtres.get("cles") or []
    age, joueurs = filtres.get("age"), filtres.get("joueurs")
    if q:
        puces.append({"label": f"« {q} »", "url": _url_sans(q=None)})
    for k in cles:
        puces.append({"label": vocabulaire.get(k, k),
                      "url": _url_sans(cles=[c for c in cles if c != k])})
    if age is not None:
        puces.append({"label": f"dès {age} ans", "url": _url_sans(age=None)})
    if joueurs is not None:
        pluriel = "s" if joueurs > 1 else ""
        puces.append({"label": f"{joueurs} joueur{pluriel}", "url": _url_sans(joueurs=None)})
    if filtres.get("dispo"):
        puces.append({"label": "disponibles seulement", "url": _url_sans(dispo=False)})
    return puces
