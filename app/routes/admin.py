"""
Espace d'ADMINISTRATION — protégé par MOT DE PASSE (voir app/admin_auth.py).

Accessible à un bénévole non technicien pour :
- créer une nouvelle fiche de jeu (id_exemplaire attribué automatiquement) ;
- consulter la fiche d'un jeu et (ré)imprimer l'étiquette de chaque exemplaire
  (utile si une étiquette est abîmée) ;
- changer le mot de passe administrateur, poser celui du bureau.

Différence avec les écrans bénévole : ceux-ci utilisent le JETON (cookie via
/acces) ; l'admin utilise un vrai mot de passe + une session. En cas d'accès non
authentifié, on REDIRIGE vers la page de connexion /admin (et non une 403).

Toutes les routes (sauf la connexion) commencent par vérifier la session via
`_garde(request)` (administrateur seul) ou `_garde_bureau(request)` (bureau
ou administrateur, lot bureau-2). Le périmètre du bureau est un REFUS PAR
DÉFAUT : une route s'ouvre au bureau parce qu'elle appelle `_garde_bureau`
EN PROPRE, jamais par héritage ; sa liste fait foi dans
`tests/test_acces_bureau.py::OUVERTES_AU_BUREAU`. Les routes qui reçoivent un
FICHIER sont en plus déclarées par `_envoi_admin`, qui pose la garde de leur
niveau AVANT la lecture du corps (voir `RouteEnvoiAdmin`).
"""

import json
import os
import re
import sqlite3
from datetime import date, datetime, timezone
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse, Response
from starlette.datastructures import FormData
from fastapi.routing import APIRoute

from app import (admin_auth, admin_menu, auth, bgg, bgg_api, bgg_recherche, carnet,
                 categories_jeu, classement, editions, envois, exports, formation,
                 jeux_rendez_vous, journal, logo, sauvegarde, section_jeux, section_tournois,
                 services, supervision, vignettes)
from app.auth import secondes_avant_essai, trop_de_tentatives  # limite de débit
from app.config import MODE_FORMATION
from app.db import get_connection
from app.etiquettes import (charger_logo, image_etiquette, planche_pdf,
                            texte_imprime, url_fiche)
from app.templating import templates
from app.tournoi import gagnant, interne
from app.tournoi import programme as programme_services
from app.tournoi.db import get_connection as get_tournoi_connection

router = APIRouter(prefix="/admin", tags=["admin"])


# Où va un bureau qui ouvre une page réservée à l'administrateur : son tableau
# de bord, avec un message par CODE (jamais de texte dans l'adresse ; patron
# des `MESSAGES` de `routes/rendez_vous.py`). Lu par `accueil`.
REFUS_RESERVE = "/admin?refus=reserve"
MESSAGES_REFUS = {
    "reserve": "Cette page est réservée à l'administrateur.",
}


def refus_admin(request: Request) -> RedirectResponse:
    """
    La redirection d'une requête qui n'a pas le niveau administrateur.

    - Une session BUREAU valide : vers son tableau de bord, qui dit que la
      page est réservée (`REFUS_RESERVE`). Pas l'écran de connexion : elle
      est déjà connectée, l'y renvoyer laisserait croire à une déconnexion.
    - Sinon (anonyme, bénévole) : l'écran de connexion, comme avant.

    Partagée par les gardes administrateur des trois modules (`_garde` ici,
    `planning/routes.py::_garde_admin`) : le refus est le même partout.
    """
    if admin_auth.bureau_connecte(request):
        return RedirectResponse(REFUS_RESERVE, status_code=303)
    return RedirectResponse("/admin", status_code=303)


def _garde(request: Request):
    """
    Garde ADMINISTRATEUR SEUL : None si une session admin est ouverte, sinon
    la redirection de `refus_admin`. À appeler en tête de chaque route
    protégée qui n'est pas dans le périmètre du bureau.
    """
    if not admin_auth.admin_connecte(request):
        return refus_admin(request)
    return None


def _garde_bureau(request: Request):
    """
    Garde du PÉRIMÈTRE DU BUREAU (lot bureau-2) : None pour une session
    bureau ou admin (`admin_auth.bureau_ou_admin`), sinon la redirection vers
    la connexion. Même forme que `_garde` (appel en tête de fonction, pas de
    dépendance FastAPI : voir `RouteEnvoiAdmin` sur l'ordre de lecture du
    corps). Chaque route ouverte au bureau l'appelle EN PROPRE.
    """
    if not admin_auth.bureau_ou_admin(request):
        return RedirectResponse("/admin", status_code=303)
    return None


class RouteEnvoiAdmin(APIRoute):
    """
    Route d'ENVOI DE FICHIER : la garde passe AVANT que le corps soit lu (SEC-14).

    POURQUOI UNE CLASSE DE ROUTE, ET PAS UNE DÉPENDANCE. FastAPI analyse le
    corps d'un formulaire multipart (`await request.form()`) AVANT de résoudre
    la moindre dépendance, `Depends` en tête de signature compris — lu dans
    `fastapi/routing.py::get_request_handler` (0.115.6) et démontré par test :
    la piste d'un `Depends(exiger_admin)` laissait passer 2 Mo analysés et mis
    sur disque avant le refus. La garde doit donc envelopper le gestionnaire
    de FastAPI lui-même, ce que fait `get_route_handler` ci-dessous : sans
    session, le corps n'est jamais tiré du serveur.

    Le refus est la redirection `303` de la garde, inchangée : délibérée,
    bien meilleure qu'un 403 pour un bureau non technicien.

    NIVEAU (lot bureau-2) : `garde` est `_garde` (administrateur seul) par
    défaut ; la sous-classe `RouteEnvoiBureau` y met `_garde_bureau`. Une
    seule enveloppe, la garde seule change : la lecture différée du corps
    n'est écrite qu'une fois.

    Réservée aux routes qui reçoivent un fichier (`_envoi_admin`) ; les
    autres gardent leur garde en tête de fonction. Toute AUTRE route qui déclare
    un `Form(...)` analyserait, elle aussi, un envoi multipart qu'on lui
    adresserait — fichier compris, même non attendu (constaté au lot 11 sur
    `/admin/evenement` et `/admin/login`). Ce cas est fermé en amont, par le
    middleware `envois.MultipartHorsEnvois` : le multipart n'atteint plus que
    les chemins de `CHEMINS_ENVOI`, que ce décorateur remplit.

    Ce que ça ne change pas : nginx met le corps en tampon avant de le
    transmettre (`client_max_body_size` 20m, `limit_req` sur `/admin/`).
    Ce que ça épargne, c'est l'unique worker de l'application.
    """

    garde = staticmethod(_garde)

    def get_route_handler(self):
        traiter = super().get_route_handler()
        garde_niveau = self.garde

        async def garder_puis_traiter(request: Request):
            if (garde := garde_niveau(request)):
                return garde
            return await traiter(request)

        return garder_puis_traiter


class RouteEnvoiBureau(RouteEnvoiAdmin):
    """Envoi de fichier ouvert au bureau (l'import de la trame du programme)."""

    garde = staticmethod(_garde_bureau)


# Chemins COMPLETS des seules routes qui acceptent un envoi multipart : la
# liste blanche du middleware `envois.MultipartHorsEnvois` (branché dans
# `app/main.py`). Remplie par `_envoi_admin` à la déclaration, jamais à la
# main : une liste recopiée ailleurs se désynchroniserait, et une nouvelle
# route d'envoi déclarée sans ce décorateur verrait son formulaire refusé
# (415) dès le premier essai, plutôt que d'ouvrir une porte sans garde.
CHEMINS_ENVOI: set[str] = set()


def _envoi_admin(chemin: str, routeur: APIRouter | None = None, *,
                 bureau: bool = False):
    """
    `@router.post(chemin)`, mais avec la garde avant lecture de
    `RouteEnvoiAdmin`. `routeur` : un autre routeur de l'administration, déclaré
    dans un autre module (l'import du programme, `app/tournoi/routes_import.py`).
    `bureau=True` : envoi ouvert au bureau (`RouteEnvoiBureau`) ; refus par
    défaut, comme partout.
    """
    cible = routeur if routeur is not None else router
    classe = RouteEnvoiBureau if bureau else RouteEnvoiAdmin

    def declarer(fonction):
        cible.add_api_route(chemin, fonction, methods=["POST"],
                            route_class_override=classe)
        CHEMINS_ENVOI.add(cible.prefix + chemin)
        return fonction
    return declarer


def _base_url(request: Request) -> str:
    """URL de base pour le QR : BASE_URL du .env, sinon l'URL courante."""
    return os.getenv("BASE_URL") or str(request.base_url).rstrip("/")


def _rendre_dashboard(request: Request, message, *, ephemeres_nommes: int = 0,
                      bureau: bool = False):
    """
    Rend le tableau de bord admin, avec l'état de supervision (bases, disque,
    sauvegarde, jeton, version) résumé dans « État du serveur » (voir
    `admin_dashboard.html` ; le détail est sur `/admin/supervision`,
    `admin_supervision.html`). Centralisé ici pour ne pas dupliquer l'appel
    à `supervision.etat_supervision` dans chaque route qui réaffiche le tableau
    de bord (connexion, clôture des prêts, réinitialisation formation).

    `bureau=True` (lot bureau-2, arbitrage 9 de la série) : le tableau de bord
    du BUREAU — « À traiter » et les tuiles de son périmètre, sans l'état du
    serveur ni les actions définitives. La supervision n'est alors PAS
    calculée (tailles de bases, disque, archives) : seul le bloc du jeton,
    dont « À traiter » a besoin, est lu par `supervision.etat_jeton`, la même
    fonction que la supervision appelle — la règle « expire bientôt » n'a
    qu'un domicile.
    """
    conn = get_connection()
    try:
        etat = ({"jeton": supervision.etat_jeton(conn)} if bureau
                else supervision.etat_supervision(conn))
        # Compteur du carnet de maintenance : un COUNT sur l'index partiel,
        # à côté de lectures bien plus coûteuses (tailles de bases, disque).
        # Le gabarit ne l'affiche que s'il est non nul — jamais « 0
        # signalement », règle déjà appliquée au rangement et à l'annonce
        # d'écran de salle.
        nb_signalements = services.compter_signalements_ouverts(conn)
        # Bouton rouge de clôture masqué quand il n'y a rien à clôturer
        # (`services.reste_a_cloturer`) ; le bureau ne le voit jamais.
        a_cloturer = not bureau and services.reste_a_cloturer(conn)
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "admin_dashboard.html",
        {"message": message, "etat": etat, "nb_signalements": nb_signalements,
         "a_cloturer": a_cloturer,
         # Après la clôture (lot comptoir-8b) : les QR éphémères encore
         # nommés, pour proposer de les libérer. 0 ailleurs : rien ne s'affiche.
         "ephemeres_nommes": ephemeres_nommes,
         "vue_bureau": bureau},
    )


# ---------------------------------------------------------------------------
# Connexion / déconnexion
# ---------------------------------------------------------------------------
@router.get("")
def accueil(request: Request):
    """
    Page d'accueil admin : tableau de bord si connecté, sinon formulaire de
    connexion. Une session BUREAU seule ouvre le tableau de bord du bureau
    (lot bureau-2). `?refus=reserve` : un bureau arrivé d'une page réservée à
    l'administrateur (`refus_admin`) ; le message est choisi par son code,
    jamais lu dans l'adresse, et ne s'affiche qu'au bureau.
    """
    if admin_auth.admin_connecte(request):
        return _rendre_dashboard(request, None)
    if admin_auth.bureau_connecte(request):
        texte = MESSAGES_REFUS.get(request.query_params.get("refus", ""))
        return _rendre_dashboard(request, ("attention", texte) if texte else None,
                                 bureau=True)
    conn = get_connection()
    try:
        configure = admin_auth.admin_configure(conn)
    finally:
        conn.close()
    # `suite` : la page demandée avant la connexion, posée par une garde qui
    # la transmet (`routes/rendez_vous.py::_garde`). Filtrée ici ET à la
    # connexion : seul un chemin local de l'administration revient.
    return _rendre_login(request, configure, erreur=False,
                         suite=admin_auth.suite_sure(request.query_params.get("suite")))


def _rendre_login(request: Request, configure: bool, erreur, attente: int = 0,
                  status_code: int = 200, suite: str | None = None):
    """
    Rend l'écran de connexion. `mdp_exemple` permet de dire POURQUOI
    l'administration n'est pas configurée quand `ADMIN_PASSWORD` a été laissée
    à sa valeur d'exemple (`SEC-16`), plutôt que « aucun mot de passe ».
    """
    return templates.TemplateResponse(
        request, "admin_login.html",
        {"configure": configure, "erreur": erreur, "attente": attente,
         "mdp_exemple": admin_auth.mdp_exemple_dans_env(),
         "longueur_min": admin_auth.LONGUEUR_MIN_MDP, "suite": suite},
        status_code=status_code,
    )


@router.post("/login")
def login(request: Request, mot_de_passe: str = Form(""), suite: str = Form("")):
    """
    Vérifie le mot de passe (avec limite de débit) et ouvre une session.
    Ramène à `suite` si c'est un chemin local de l'administration
    (`admin_auth.suite_sure`), au tableau de bord sinon.
    """
    suite = admin_auth.suite_sure(suite)
    ip = request.client.host if request.client else "inconnu"
    # Compteur PROPRE à la connexion admin (`SEC-03`) : ni les activations de
    # /acces ne consomment le quota du bureau, ni l'inverse. Le seuil de /acces
    # (RATE_LIMIT_PER_MINUTE) ne s'applique plus ici.
    cle = admin_auth.cle_debit_connexion(ip)
    if trop_de_tentatives(cle, admin_auth.LIMITE_CONNEXION,
                          admin_auth.FENETRE_CONNEXION_S):
        # Journalisé au même titre qu'un mot de passe faux : c'est le motif
        # qui distingue les deux, pas la présence de la ligne. Une rafale de
        # « trop_de_tentatives » est justement le signal qu'on vient chercher.
        journal.journaliser(
            request, "admin", "connexion_echouee",
            ok=False, detail="trop_de_tentatives",
        )
        attente = secondes_avant_essai(cle, admin_auth.LIMITE_CONNEXION,
                                       admin_auth.FENETRE_CONNEXION_S)
        return _rendre_login(request, True, erreur="trop", attente=attente,
                             status_code=429, suite=suite)

    conn = get_connection()
    try:
        ok = admin_auth.verifier_identifiants(conn, mot_de_passe)
        configure = admin_auth.admin_configure(conn)
        # Le mot de passe du bureau n'est essayé qu'à défaut de celui de
        # l'admin, et seulement si l'administration est configurée : un
        # bureau sans admin n'a pas de sens (lot bureau-1).
        bureau = (not ok and configure
                  and admin_auth.verifier_bureau(conn, mot_de_passe))
    finally:
        conn.close()

    if bureau:
        return _connexion_bureau(request)

    if not ok:
        # Le SEUL signal aujourd'hui d'une tentative d'intrusion : le compteur
        # de limitation de débit est en mémoire et repart à zéro à chaque
        # redémarrage, donc rien n'en garde trace. Le mot de passe saisi n'est
        # évidemment JAMAIS écrit.
        journal.journaliser(
            request, "admin", "connexion_echouee",
            ok=False, detail="mot_de_passe",
        )
        return _rendre_login(request, configure, erreur=True, status_code=403,
                             suite=suite)

    # Identifiant d'appareil (docs/conception-journal.md §4) : second des deux
    # seuls endroits où le cookie est posé, et SEULEMENT s'il est absent — un
    # administrateur qui se reconnecte chaque matin doit rester le même
    # appareil dans la liste.
    appareil = services.appareil_de(request)
    nouveau = appareil is None
    if nouveau:
        appareil = services.nouvel_appareil()

    # L'identifiant est mémorisé À CÔTÉ de la session, en mémoire : c'est la
    # seule source capable de dire si ce poste d'administration est encore
    # ouvert (§4.5). D'où aussi `expire_le` laissé à NULL dans le registre —
    # une date en base serait une seconde vérité, qui divergerait au premier
    # redémarrage du service.
    sid = admin_auth.ouvrir_session(appareil)
    conn = get_connection()
    try:
        services.enregistrer_appareil(conn, appareil, "admin")
    finally:
        conn.close()

    # `qui`/`appareil` passés EXPLICITEMENT (seul appelant autorisé à le faire,
    # voir la docstring de journal.journaliser) : la session et le cookie
    # d'appareil naissent dans la réponse ci-dessous, ils n'existent donc pas
    # encore sur la requête entrante, et la déduction automatique donnerait
    # « visiteur » sans appareil pour une connexion administrateur réussie.
    journal.journaliser(
        request, "admin", "connexion_reussie", qui="admin", appareil=appareil,
    )

    reponse = RedirectResponse(suite or "/admin", status_code=303)
    reponse.set_cookie(
        admin_auth.COOKIE_ADMIN, sid,
        max_age=admin_auth.DUREE_SESSION, httponly=True, samesite="lax",
        secure=(request.url.scheme == "https"),
    )
    if nouveau:
        reponse.set_cookie(
            services.COOKIE_APPAREIL, appareil,
            max_age=admin_auth.DUREE_SESSION, httponly=True, samesite="lax",
            secure=(request.url.scheme == "https"),
        )
    return reponse


def _connexion_bureau(request: Request):
    """
    Ouvre une session BUREAU (mot de passe du bureau reconnu par `login`).

    Même déroulé que la connexion admin : identifiant d'appareil posé s'il
    est absent, appareil inscrit au registre (rôle « bureau », sans effacer
    sa facette bénévole), ligne de journal `connexion_reussie` avec
    `qui="bureau"` (l'échappatoire de `journal.journaliser`, pour la même
    raison : la session naît dans la réponse). Le paramètre `suite` est
    ignoré : la connexion du bureau mène toujours à son tableau de bord
    (sa session dure 90 jours, le retour à la page demandée sert peu).
    """
    appareil = services.appareil_de(request)
    nouveau = appareil is None
    if nouveau:
        appareil = services.nouvel_appareil()
    conn = get_connection()
    try:
        sid = admin_auth.ouvrir_session_bureau(conn, appareil)
        services.enregistrer_appareil(conn, appareil, "bureau")
    finally:
        conn.close()
    journal.journaliser(
        request, "admin", "connexion_reussie", qui="bureau", appareil=appareil,
    )
    reponse = RedirectResponse("/admin", status_code=303)
    admin_auth.poser_cookie_bureau(reponse, request, sid)
    if nouveau:
        reponse.set_cookie(
            services.COOKIE_APPAREIL, appareil,
            max_age=admin_auth.DUREE_SESSION_BUREAU, httponly=True, samesite="lax",
            secure=(request.url.scheme == "https"),
        )
    return reponse


@router.get("/logout")
def logout(request: Request):
    """
    Ferme la session admin ET la session bureau de la requête (ligne
    supprimée en base), et efface les deux cookies.
    """
    admin_auth.fermer_session(request.cookies.get(admin_auth.COOKIE_ADMIN))
    admin_auth.fermer_session_bureau(request.cookies.get(admin_auth.COOKIE_BUREAU))
    reponse = RedirectResponse("/admin", status_code=303)
    reponse.delete_cookie(admin_auth.COOKIE_ADMIN)
    reponse.delete_cookie(admin_auth.COOKIE_BUREAU)
    return reponse


# ---------------------------------------------------------------------------
# Catalogue admin : rechercher un jeu, voir sa fiche, (ré)imprimer les étiquettes
# ---------------------------------------------------------------------------
@router.get("/jeux")
def liste_jeux(request: Request, q: str | None = None,
               categorie: list[str] = Query(default=[]),
               sans_bgg: str | None = None, pas_sur_bgg: str | None = None,
               bgg_lot: str = "", bgg_inconnues: str = "", bgg_echec: str = "",
               bgg_images: str = "", bgg_images_refusees: str = "",
               bgg_images_echec: str = "",
               fait: str = "", precedent: str = ""):
    """
    Liste/recherche des jeux pour atteindre une fiche (réimpression incluse).

    `categorie` (RÉPÉTÉ, une valeur par case cochée) : mêmes cases et même
    lecture qu'au catalogue public (`categories_jeu.cles_du_filtre`, filtre
    en ET, clé inconnue ignorée), par la même fonction de filtre.

    `sans_bgg` (case « sans fiche BoardGameGeek ») : la liste de travail de
    l'association manuelle, une fois la première passe automatique faite.
    Toute valeur non vide coche la case — un paramètre d'URL inattendu ne
    donne jamais d'erreur. Les jeux marqués « pas sur BGG » n'y sont pas ;
    `pas_sur_bgg` les montre, pour revenir sur une marque (lot fiche-3).

    `fait` et `precedent` : on arrive ici après « Enregistrer et passer au
    jeu suivant » quand il ne reste plus aucun jeu à relier (voir
    `_vers_jeu_suivant`).

    `bgg_lot`, `bgg_inconnues`, `bgg_echec` : le compte rendu du dernier clic
    sur « Récupérer les données BGG manquantes » — deux NOMBRES et un CODE
    fermé, jamais un texte libre. `bgg_images`, `bgg_images_refusees`,
    `bgg_images_echec` : la même chose pour les images de boîte copiées dans
    le même clic (série « images »). Le nombre de fiches restantes, lui, est
    recompté ici à chaque affichage (`_bgg_restantes`).
    """
    if (garde := _garde_bureau(request)):
        return garde
    q = (q or "").strip() or None
    filtre_absents = bool((pas_sur_bgg or "").strip())
    filtre_bgg = bool((sans_bgg or "").strip()) and not filtre_absents
    disponible = bgg_api.disponible()
    conn = get_connection()
    try:
        vocabulaire = {c["cle"]: c["nom"] for c in services.lister_categories_jeu(conn)}
        cles = categories_jeu.cles_du_filtre(categorie, vocabulaire)
        # Un jeu dont toutes les boîtes sont retirées reste trouvable ici
        # (lot comptoir-6), sauf dans la liste à relier, que son compteur
        # (`services.compter_a_relier`) borne aux jeux qui ont une boîte.
        jeux = services.lister_catalogue(conn, cles, q=q, sans_bgg=filtre_bgg,
                                         pas_sur_bgg=filtre_absents,
                                         avec_tout_retires=not filtre_bgg)
        restantes = _bgg_restantes(conn) if disponible else 0
        relier = {"restants": services.compter_a_relier(conn),
                  "premier": services.jeu_suivant_a_relier(conn),
                  "marques": services.compter_pas_sur_bgg(conn),
                  "fait": _message_fait(conn, fait, precedent)}
    finally:
        conn.close()
    lot = None
    if bgg_lot.isdigit():
        lot = {"recuperees": int(bgg_lot),
               "inconnues": int(bgg_inconnues) if bgg_inconnues.isdigit() else 0,
               "images": int(bgg_images) if bgg_images.isdigit() else 0,
               "images_refusees": (int(bgg_images_refusees)
                                   if bgg_images_refusees.isdigit() else 0)}
    return templates.TemplateResponse(
        request, "admin_jeux.html",
        # Titre lu dans le menu (lot admin-6, comme les listes d'admin-2).
        {"titre_page": section_jeux.ENTREES["jeux"].libelle,
         "jeux": jeux, "q": q, "sans_bgg": filtre_bgg,
         "cases_categories": categories_jeu.cases_a_cocher(vocabulaire, cles),
         "nb_categories": len(cles),
         "pas_sur_bgg": filtre_absents, "relier": relier,
         "bgg_disponible": disponible, "bgg_restantes": restantes,
         "bgg_lot": lot, "message_bgg": MESSAGES_BGG_FICHE.get(bgg_echec),
         "message_images": MESSAGES_IMAGES_LOT.get(bgg_images_echec)},
    )


def _bgg_restantes(conn) -> int:
    """
    Le nombre de fiches BGG à compléter : sans copie des données, ou dont
    l'image de la boîte reste à copier sur notre serveur. Une fiche qui
    manque des deux ne compte qu'une fois.
    """
    images = {i for i, _ in vignettes.a_copier(services.vignettes_bgg_attendues(conn))}
    return len(set(services.ids_bgg_a_recuperer(conn)) | images)


# Ce qui a arrêté la copie des images dans un clic du lot, par code
# (`vignettes.copier_lot`). Les fiches récupérées restent récupérées, les
# images copiées restent copiées : on dit seulement pourquoi le reste attend.
MESSAGES_IMAGES_LOT = {
    "panne": ("Les images de BoardGameGeek ne répondent pas pour le moment. "
              "Rien n'est perdu : réessayez plus tard."),
    "bloque": ("Le site d'images de BoardGameGeek refuse les demandes venant de "
               "ce serveur. Réessayez plus tard ; si cela dure, prévenez la "
               "personne qui administre le serveur."),
    "attendre": ("Le site d'images de BoardGameGeek demande d'attendre. Rien "
                 "n'est perdu : réessayez dans quelques minutes."),
    "disque": ("Les images n'ont pas pu être enregistrées sur le serveur (disque "
               "plein, ou dossier protégé). Prévenez la personne qui administre "
               "le serveur ; les jeux s'affichent sans image en attendant."),
}


@router.post("/jeux/bgg/recuperer")
def jeux_recuperer_bgg(request: Request):
    """
    « Récupérer les données BGG manquantes » : UN LOT BORNÉ par clic.

    Pas de tâche de fond, pas de minuteur : chaque clic traite les
    identifiants sans copie complète par appels de 20, tant que la borne de
    temps du client le permet (`bgg_api.BORNE_LOT_S`, au plus 40 s, loin des
    60 s de nginx), puis revient à la liste avec « N récupérées, M
    restantes ». Le bouton se représente tant qu'il en reste.

    La route `def` tourne dans le groupe de fils d'uvicorn : l'unique worker
    continue de servir les autres requêtes pendant le lot. Aucune transaction
    n'est ouverte pendant les appels : la base n'est écrite qu'à la fin, en
    une transaction courte.

    Reprenable : seules les fiches sans copie, ou dont la copie n'a pas encore
    lu la vignette (`services.ids_bgg_a_recuperer`), sont demandées ; un
    clic après une coupure reprend là où on en était. Un refus de BGG (202,
    429, panne…) arrête le lot, et ce qui a été obtenu avant est enregistré.

    IMAGES DE BOÎTE (série « images ») : dans le même clic, APRÈS les fiches
    (une image ne se copie que si sa fiche a donné son adresse), et dans le
    temps qui reste sous la même borne, le serveur copie les images qui
    manquent (`vignettes.copier_lot`). Le ménage des copies que plus aucun
    titre ne porte se fait au même moment. Toutes les attentes du clic —
    pauses, créneaux, téléchargements — se mesurent sur l'horloge de
    `bgg_api.CADENCE` : l'échéance des images est le début du clic plus
    `BORNE_LOT_S`, quel que soit le temps pris par les fiches.
    """
    if (garde := _garde_bureau(request)):
        return garde
    if not bgg_api.disponible():
        return RedirectResponse("/admin/jeux?bgg_echec=sans_jeton", status_code=303)
    horloge = bgg_api.CADENCE.horloge
    debut = horloge()
    conn = get_connection()
    try:
        ids = services.ids_bgg_a_recuperer(conn)
    finally:
        conn.close()
    fiches, echec = bgg_api.recuperer_lot(ids, horloge=horloge,
                                          dormir=bgg_api.CADENCE.dormir)
    inconnues = 0
    conn = get_connection()
    try:
        if fiches:
            _, inconnues = services.enregistrer_fiches_bgg(conn, fiches)
        attendues = services.vignettes_bgg_attendues(conn)
    finally:
        conn.close()
    vignettes.menage(attendues)
    reste = max(0.0, bgg_api.BORNE_LOT_S - (horloge() - debut))
    images = vignettes.copier_lot(
        vignettes.a_copier(attendues),
        fin=bgg_api.CADENCE_IMAGES.horloge() + reste)
    conn = get_connection()
    try:
        restantes = _bgg_restantes(conn)
    finally:
        conn.close()
    journal.journaliser(
        request, "admin", "bgg_lot_recupere",
        objet=(f"{len(fiches)} récupérées, "
               + (f"{images['copiees']} images copiées, " if images["copiees"] else "")
               + f"{restantes} restantes"),
        ok=echec is None and images["arret"] is None,
        detail=(echec.code if echec else
                f"image_{images['arret']}" if images["arret"] else None),
    )
    url = f"/admin/jeux?bgg_lot={len(fiches)}&bgg_inconnues={inconnues}"
    if images["copiees"]:
        url += f"&bgg_images={images['copiees']}"
    if images["refusees"]:
        url += f"&bgg_images_refusees={images['refusees']}"
    if echec is not None:
        url += f"&bgg_echec={echec.code}"
    if images["arret"]:
        url += f"&bgg_images_echec={images['arret']}"
    return RedirectResponse(url, status_code=303)


@router.get("/jeu/{reference_titre}")
def fiche_admin(request: Request, reference_titre: str, ok: str = "",
                etiquette: str = "", bgg_echec: str = "",
                reprise: str = Query("", alias="bgg"),
                candidats: str = "", recherche: str = "",
                fait: str = "", precedent: str = "", enchainer: str = "",
                rattacher: str = "", boites: str = "", depuis: str = "",
                repris: str = "", boite: str = ""):
    """
    Fiche admin d'un jeu : l'éditeur de ses champs, ses lettres de
    classement, ses exemplaires + l'étiquette de chacun.

    `ok`, `etiquette` et `bgg_echec` viennent de la redirection qui suit un
    enregistrement ou une récupération BGG : des CODES FERMÉS
    (`MESSAGES_FICHE`, `MESSAGES_BGG_FICHE`), jamais un texte libre dans
    l'URL. Un code inconnu n'affiche rien.

    `?bgg=reprendre` : « Copier les valeurs BGG dans les cases ». Une simple navigation,
    qui réaffiche le formulaire avec les valeurs de la copie BGG à la place
    des nôtres — RIEN n'est écrit, rien n'est journalisé. `?bgg=completer` :
    la même chose pour les seules cases vides, là où mènent une liaison
    (« C'est ce jeu ») et un identifiant BGG nouveau enregistré.

    `candidats` : les IDENTIFIANTS des candidats d'une recherche BGG, dans
    leur ordre (« 83195,118705 »), posés par `fiche_chercher_bgg`. La page ne
    lit que leur copie en base : recharger ne relance AUCUNE recherche, et le
    texte cherché n'est jamais dans l'adresse. `recherche` : un code fermé
    (« aucun », ou un échec de `bgg_api.MESSAGES_ECHEC`).

    `fait` et `precedent` : on arrive ici, jeu suivant de la liste à relier,
    après « Enregistrer et passer au jeu suivant » sur le jeu `precedent`
    (`MESSAGES_FAIT`).

    `enchainer` : on travaille la liste à relier, un jeu après l'autre. Le
    formulaire offre alors « Enregistrer et passer au jeu suivant ».

    `rattacher` : le nom tapé dans « Rattacher ces boîtes à un autre jeu »
    (lot fiche-5). Il sert à la recherche de la liste des jeux, réaffiché
    dans sa case, et va NULLE PART ailleurs (ni base, ni journal).

    `ok=rattache`, `boites`, `depuis`, `repris` : on arrive ici, jeu CIBLE,
    après un rattachement. Un nombre, une référence (`MOTIF_REFERENCE`) et
    des codes fermés (`services.CHAMPS_REPRIS_RATTACHEMENT`) : le nom du jeu
    supprimé n'est plus en base, et aucun texte libre ne passe par l'adresse.

    `ok=retiree|deja_retiree|remise|deja_au_parc` et `boite` : on arrive ici
    après un retrait ou une remise en service (lot comptoir-6). Le code de la
    boîte n'entre dans le message que s'il désigne une boîte DE CE JEU, relue
    en base ; sinon la phrase sans code.
    """
    if (garde := _garde_bureau(request)):
        return garde
    message_boite = (_message_retrait(reference_titre, ok, boite)
                     if ok in MESSAGES_RETRAIT else None)
    message = (_message_rattachement(boites, depuis, repris) if ok == "rattache"
               else None if message_boite and message_boite["code"]
               else message_boite["texte"] if message_boite
               else MESSAGES_FICHE.get(ok))
    return _rendre_fiche(request, reference_titre,
                         message=message,
                         etiquette_perimee=(etiquette == "1"),
                         bgg_echec=bgg_echec,
                         reprise=reprise,
                         candidats=_lire_candidats(candidats),
                         recherche=recherche, fait=fait, precedent=precedent,
                         enchainer=bool(enchainer.strip()),
                         rattacher=rattacher, message_boite=message_boite)


# Ce que dit chaque position du code de classement (app/classement.py).
POSITIONS_LETTRES = ("Public", "Façon de jouer", "Matériel")

# Messages qui suivent un enregistrement sur la fiche d'un jeu, par code.
MESSAGES_FICHE = {
    "enregistre": "Fiche enregistrée.",
    "inchange": "Rien n'a changé : la fiche est telle qu'elle était.",
    "lettres": "Les trois lettres de classement sont effacées.",
    "bgg_recupere": "Données BGG récupérées : elles s'affichent sous les cases.",
    "enregistre_bgg": ("Fiche enregistrée, et données BGG récupérées : elles "
                       "s'affichent sous les cases."),
    "bgg_present": ("La marque « pas sur BGG » est retirée : ce jeu revient "
                    "parmi les jeux à relier."),
    "deja_relie": ("Ce jeu est relié à une fiche BoardGameGeek : il ne peut pas "
                   "être marqué « pas sur BGG ». Pour le délier, videz la case "
                   "« Fiche BoardGameGeek », puis enregistrez."),
}

# Ce qui vient d'être décidé sur le jeu précédent de la liste à relier, par
# code. `{nom}` est lu EN BASE à partir de la référence, jamais dans l'URL.
MESSAGES_FAIT = {
    "enregistre": "La fiche « {nom} » est enregistrée.",
    "inchange": "La fiche « {nom} » est restée telle qu'elle était.",
}

# Le message au-dessus du formulaire pré-rempli (`?bgg=completer`). Après
# « C'est ce jeu », aucun autre message ne l'annonce : il commence alors par
# MESSAGE_RELIE. Après « Interroger BoardGameGeek » ou un enregistrement, le
# message du haut a déjà dit ce qui s'est passé.
MESSAGE_RELIE = "Ce jeu est relié à BoardGameGeek."
MESSAGE_COMPLETE = ("Les valeurs de BoardGameGeek remplissent les cases qui "
                    "étaient vides, marquées « repris de BGG » : rien n'est "
                    "encore enregistré. Gardez-les ou corrigez-les, puis "
                    "enregistrez.")
MESSAGE_RIEN_A_COMPLETER = ("Aucune case vide à remplir : les valeurs de "
                            "BoardGameGeek s'affichent sous les cases, et "
                            "« Copier les valeurs BGG dans les cases » les "
                            "reprend toutes.")

# Issue d'une recherche sans candidat à montrer, par code. Les échecs du
# client BGG gardent leurs messages (`bgg_api.MESSAGES_ECHEC`).
MESSAGES_RECHERCHE = {
    **bgg_api.MESSAGES_ECHEC,
    "aucun": ("BoardGameGeek ne trouve aucun jeu sous ce nom. Essayez un autre "
              "nom (le nom anglais, ou celui du pays d'origine) dans la case "
              "« Chercher un autre nom », ou, si vous êtes sûr qu'il n'y est "
              "pas, touchez « Ce jeu n'est pas sur BGG »."),
}

# Ce qui empêche d'avoir la copie d'une fiche BGG, par code. Affiché en
# avertissement, jamais comme une erreur : la fiche, elle, est toujours
# ouverte et, après un enregistrement, toujours enregistrée.
MESSAGES_BGG_FICHE = {
    **bgg_api.MESSAGES_ECHEC,
    "inconnu": ("BoardGameGeek ne connaît aucune fiche à ce numéro. Vérifiez "
                "le numéro dans la case « Fiche BoardGameGeek » : c'est celui "
                "de l'adresse de la page du jeu sur boardgamegeek.com."),
}


def _lire_candidats(texte: str) -> list[int]:
    """Les identifiants de `?candidats=…`, entiers seulement, cinq au plus."""
    ids: list[int] = []
    for morceau in (texte or "").split(",")[:bgg_recherche.NB_CANDIDATS]:
        bgg_id = bgg.lire_identifiant(morceau)
        if bgg_id is not None and bgg_id not in ids:
            ids.append(bgg_id)
    return ids


def _message_fait(conn, fait: str, precedent: str) -> dict | None:
    """Le message « ce qui vient d'être fait » et le lien de retour, ou None."""
    gabarit = MESSAGES_FAIT.get(fait)
    titre = services.get_titre(conn, precedent) if gabarit and precedent else None
    if titre is None:
        return None
    return {"texte": gabarit.format(nom=titre["nom"]), "nom": titre["nom"],
            "reference_titre": titre["reference_titre"]}


def _contexte_relier(conn, titre: dict, candidats: list[int], recherche: str,
                     fait: str, precedent: str) -> dict | None:
    """
    Le bloc « Relier à BoardGameGeek » d'un jeu sans fiche BGG, ou None.

    AUCUN APPEL RÉSEAU : les candidats sont lus dans la copie en base.
    """
    if titre["bgg_id"] is not None:
        return None
    nous = {c: ("" if titre[c] is None else str(titre[c])) for c in services.CHAMPS_FICHE}
    copies = [c for c in (services.lire_fiche_bgg(conn, i) for i in candidats)
              if c and c["trouve"]]
    relies = services.titres_relies_a(conn, [c["bgg_id"] for c in copies],
                                      sauf=titre["reference_titre"])
    suivant = services.jeu_suivant_a_relier(conn, titre["reference_titre"])
    return {
        "marque": bool(titre["bgg_absent"]),
        "restants": services.compter_a_relier(conn),
        "suivant": suivant,
        "candidats": [{
            "copie": c,
            "indications": services.comparer_avec_bgg(nous, c),
            "relie_a": relies.get(c["bgg_id"], []),
            "lien": bgg.url_fiche(c["bgg_id"]),
        } for c in copies],
        "message_recherche": (None if copies else MESSAGES_RECHERCHE.get(recherche)),
        "recherche_echec": recherche in bgg_api.MESSAGES_ECHEC,
        "fait": _message_fait(conn, fait, precedent),
    }


def _rendre_fiche(request: Request, reference_titre: str, *, message=None,
                  etiquette_perimee=False, saisie=None, erreurs=None,
                  bgg_echec="", reprise="", candidats=(), recherche="",
                  fait="", precedent="", enchainer=False, rattacher="",
                  message_boite=None):
    """
    Rend la fiche d'administration d'un jeu.

    `message_boite` : {"code", "texte"}, le message d'après un retrait ou une
    remise en service (lot comptoir-6), affiché DANS la carte de la boîte —
    c'est là que mène l'ancre de la redirection, le haut de page est loin.

    `saisie` : le formulaire tel que reçu, réaffiché après un refus — rien de
    ce que le bureau a tapé ne se perd. Sans refus, l'éditeur est pré-rempli
    avec les valeurs de la base.

    `reprise` : « reprendre », les valeurs de la copie BGG remplacent les
    nôtres dans le formulaire, pour les seuls champs de `services.CHAMPS_BGG` ;
    « completer », elles ne remplissent que les cases vides. Rien n'est écrit.

    `enchainer` : le formulaire offre « Enregistrer et passer au jeu suivant »
    (liste à relier, `_vers_jeu_suivant`).

    `rattacher` : le nom cherché pour « Rattacher ces boîtes à un autre
    jeu ». Les jeux trouvés le sont par la recherche de la liste des jeux
    (`services.lister_catalogue`, la même), le jeu ouvert en moins.

    AUCUN APPEL RÉSEAU ICI : seule la copie en base est lue. Une panne de BGG
    ne peut pas empêcher d'ouvrir une fiche.
    """
    conn = get_connection()
    try:
        titre = services.get_titre(conn, reference_titre)
        exemplaires = services.lister_exemplaires_du_titre(conn, reference_titre) if titre else []
        # Menu déroulant de l'édition « emplacement local » par exemplaire
        # (§4.c) : mêmes emplacements actifs que partout ailleurs.
        emplacements_locaux = services.emplacements_actifs(conn)
        vocabulaire = {c["cle"]: c["nom"] for c in services.lister_categories_jeu(conn)}
        copie_bgg = services.lire_fiche_bgg(conn, titre["bgg_id"]) if titre else None
        relier = (_contexte_relier(conn, titre, list(candidats), recherche, fait,
                                   precedent) if titre else None)
        suivant = (services.jeu_suivant_a_relier(conn, reference_titre)
                   if titre and enchainer else None)
        homonymes = services.homonymes(conn, reference_titre) if titre else []
        # Vue commune (série soirees, lot 3) : prêts à l'événement et parties
        # en rendez-vous, côte à côte. Deux nombres et une date.
        vue_commune = jeux_rendez_vous.vue_commune(conn, reference_titre) if titre else None
        cherche = rattacher.strip()
        trouves = ([j for j in services.lister_catalogue(conn, q=cherche)
                    if j["reference_titre"] != reference_titre]
                   if titre and cherche else [])
    finally:
        conn.close()
    contexte = {"titre": titre, "exemplaires": exemplaires,
                "emplacements_locaux": emplacements_locaux,
                "message_boite": message_boite}
    vignette_locale = (vignettes.url(copie_bgg["bgg_id"], copie_bgg.get("vignette"))
                       if copie_bgg and copie_bgg["trouve"] else None)
    if titre:
        if saisie is None:
            saisie = {c: ("" if titre[c] is None else str(titre[c]))
                      for c in services.CHAMPS_FICHE}
            saisie["bgg"] = (str(titre["bgg_id"]) if titre["bgg_id"] is not None
                             else bgg.PAS_SUR_BGG if titre["bgg_absent"] else "")
            saisie["categories_cochees"] = categories_jeu.decouper(titre["categorie"])
            saisie["categorie_ajout"] = ""
        repris: set = set()
        message_reprise = None
        if reprise == "reprendre" and copie_bgg and copie_bgg["trouve"]:
            saisie, repris = services.reprendre_valeurs_bgg(saisie, copie_bgg)
            message_reprise = (
                "Valeurs BGG reprises dans le formulaire : rien n'est encore "
                "enregistré. Relisez les cases marquées « repris de BGG », puis "
                "touchez « Enregistrer la fiche »." if repris else
                "Les valeurs BGG sont déjà celles de la fiche : rien à reprendre.")
        elif reprise == "completer" and titre["bgg_id"]:
            # Après une liaison : BGG SUGGÈRE, dans les seules cases vides.
            # Une case déjà remplie garde notre valeur, BGG s'affiche dessous.
            if copie_bgg and copie_bgg["trouve"]:
                saisie, repris = services.reprendre_valeurs_bgg(
                    saisie, copie_bgg, seulement_vides=True)
            corps = (MESSAGE_COMPLETE if repris else
                     MESSAGE_RIEN_A_COMPLETER if copie_bgg and copie_bgg["trouve"]
                     else "")
            message_reprise = (" ".join(filter(None, (MESSAGE_RELIE, corps)))
                               if message is None else corps or None)
        contexte.update({
            "valeurs": saisie,
            "erreurs": erreurs or {},
            # Les cases cochées telles que la saisie les porte : après un
            # refus, une catégorie purgée entre-temps reste affichée, cochée.
            "cases_categories": categories_jeu.cases_a_cocher(
                vocabulaire, saisie.get("categories_cochees") or []),
            "types_jeu": services.TYPES_JEU,
            "vue_commune": vue_commune,
            "message": message,
            "message_reprise": message_reprise,
            "message_bgg": MESSAGES_BGG_FICHE.get(bgg_echec),
            "etiquette_perimee": etiquette_perimee,
            "lien_bgg": bgg.url_fiche(titre["bgg_id"]) if titre["bgg_id"] else None,
            # Copie BGG : affichée seulement si elle existe ; boutons offerts
            # seulement si l'instance a un jeton (bgg_api.disponible).
            "copie_bgg": copie_bgg,
            # La COPIE LOCALE de l'image de la boîte (série « images ») :
            # son adresse de service, ou None. Pas de repli sur l'adresse
            # BGG : la copie est la règle, une fiche qui n'en a pas encore
            # le dit en une phrase (`vignette_a_copier`) au lieu d'envoyer le
            # navigateur chez BGG.
            "vignette_locale": vignette_locale,
            "vignette_a_copier": bool(copie_bgg and copie_bgg.get("vignette")
                                      and vignette_locale is None),
            "date_copie_bgg": (services.format_local(copie_bgg["recupere_le"]).split(" ")[0]
                               if copie_bgg else None),
            "bgg_disponible": bgg_api.disponible(),
            "indications_bgg": services.comparer_avec_bgg(saisie, copie_bgg, repris),
            "relier": relier,
            "enchainer": enchainer,
            "suivant": suivant,
            "homonymes": homonymes,
            "rattacher": {"cherche": cherche,
                          "trouves": trouves[:RESULTATS_RATTACHEMENT],
                          "en_plus": max(0, len(trouves) - RESULTATS_RATTACHEMENT)},
            "champs_fiche": services.CHAMPS_FICHE,
            "lettres": _lettres_affichees(titre),
        })
    return templates.TemplateResponse(
        request, "admin_fiche.html", contexte,
        status_code=(400 if erreurs else 200) if titre else 404,
    )


def _lettres_affichees(titre: dict) -> list[tuple[str, str, str]]:
    """
    Les lettres de classement en base, avec leur libellé quand la lettre est
    dans sa liste (sinon « hors liste ») : affichées, jamais saisissables.
    Lues par la fiche et par la confirmation de leur effacement.
    """
    return [
        (position, lettre, liste.get(lettre, "hors liste"))
        for position, lettre, liste in zip(
            POSITIONS_LETTRES,
            (titre[c] for c in classement.COLONNES_LETTRES),
            (classement.LETTRES_PUBLIC, classement.LETTRES_JEU,
             classement.LETTRES_MATERIEL))
        if lettre is not None
    ]


def _etiquette_change(avant: dict, apres: dict) -> bool:
    """
    True si l'étiquette d'un exemplaire de ce titre ne s'imprime plus pareil :
    on compare ce qui S'IMPRIME (`etiquettes.texte_imprime`), dans le format
    réglé, et non les colonnes.
    """
    conn = get_connection()
    try:
        format_code = services.lire_etiquette_format(conn)
    finally:
        conn.close()
    return texte_imprime(avant, format_code) != texte_imprime(apres, format_code)


def _vers_fiche(reference_titre: str, ok: str, etiquette: bool,
                bgg_echec: str = "", *, completer: bool = False,
                enchainer: bool = False) -> RedirectResponse:
    url = f"/admin/jeu/{quote(reference_titre)}?ok={ok}"
    if etiquette:
        url += "&etiquette=1"
    if bgg_echec:
        url += f"&bgg_echec={bgg_echec}"
    if completer:
        url += "&bgg=completer"
    if enchainer:
        url += "&enchainer=1"
    if completer:
        url += "#modifier"
    return RedirectResponse(url, status_code=303)


@router.post("/jeu/{reference_titre}/modifier")
def fiche_modifier(
    request: Request,
    reference_titre: str,
    nom: str = Form(""),
    type_jeu: str = Form(""),
    categorie: list[str] = Form(default=[]),
    categorie_ajout: str = Form(""),
    nb_joueurs_min: str = Form(""),
    nb_joueurs_max: str = Form(""),
    duree_min: str = Form(""),
    age_min: str = Form(""),
    editeur: str = Form(""),
    auteur: str = Form(""),
    annee_edition: str = Form(""),
    descriptif: str = Form(""),
    # Champ « bgg » du formulaire, lu sous un autre nom pour ne pas masquer le
    # module `app.bgg`.
    fiche_bgg: str = Form("", alias="bgg"),
    enchainer: str = Form(""),
    suite: str = Form(""),
):
    """
    Enregistre les corrections de la fiche d'un jeu, puis REDIRIGE (303).

    `enchainer` (champ caché) : on travaille la liste à relier. `suite` vaut
    « suivant » pour « Enregistrer et passer au jeu suivant » : la fiche
    enregistrée, le jeu suivant s'ouvre — SAUF s'il y a quelque chose à
    voir ici : une étiquette à réimprimer, ou des données BGG qui viennent
    d'arriver. On reste alors sur la fiche, le bouton toujours là.

    La route lit le formulaire et transmet : la lecture des champs est
    `services.lire_saisie_fiche`, l'écriture `services.modifier_titre`. Un
    refus réaffiche la fiche avec TOUTES les saisies et un message sous chaque
    champ fautif ; rien n'est écrit.

    Catégories : les cases cochées (`categorie`, répété, des noms) et le champ
    « Ajouter une catégorie » sont COMPOSÉS ICI en une case
    (`categories_jeu.composer`), contre la liste actuelle du titre que la
    route vient de lire : celles du jeu gardent leur ordre, les nouvelles
    suivent. Ici et pas dans `lire_saisie_fiche`, qui n'a pas de connexion ;
    pas dans `modifier_titre`, dont le contrat (une case, comparée sous sa
    forme canonique) reste celui de l'import. Un enregistrement sans
    changement recompose la case à l'identique : rien n'est écrit.
    """
    if (garde := _garde_bureau(request)):
        return garde
    chaine = bool(enchainer.strip())
    avancer = chaine and suite == "suivant"
    conn = get_connection()
    try:
        titre = services.get_titre(conn, reference_titre)
    finally:
        conn.close()
    if titre is None:
        return _rendre_fiche(request, reference_titre)
    saisie = {
        "nom": nom, "type_jeu": type_jeu,
        "categorie": categories_jeu.composer(
            categories_jeu.decouper(titre["categorie"]), categorie,
            categorie_ajout) or "",
        "categories_cochees": categorie, "categorie_ajout": categorie_ajout,
        "nb_joueurs_min": nb_joueurs_min, "nb_joueurs_max": nb_joueurs_max,
        "duree_min": duree_min, "age_min": age_min, "editeur": editeur,
        "auteur": auteur, "annee_edition": annee_edition,
        "descriptif": descriptif, "bgg": fiche_bgg,
    }
    valeurs, erreurs = services.lire_saisie_fiche(saisie, titre["type_jeu"])
    if erreurs:
        return _rendre_fiche(request, reference_titre, saisie=saisie, erreurs=erreurs,
                             enchainer=chaine)
    conn = get_connection()
    try:
        resultat = services.modifier_titre(conn, reference_titre, valeurs)
    finally:
        conn.close()
    if resultat is None:                 # titre supprimé entre-temps
        return _rendre_fiche(request, reference_titre)
    if not resultat["changes"]:
        if avancer:
            return _vers_jeu_suivant(reference_titre, "inchange")
        return _vers_fiche(reference_titre, "inchange", False, enchainer=chaine)
    journal.journaliser(request, "catalogue", "jeu_modifie",
                        objet=valeurs["nom"], ref=reference_titre)
    etiquette = _etiquette_change(resultat["avant"], resultat["apres"])
    # Un identifiant BGG NOUVEAU ou CHANGÉ, sans copie : on va la chercher
    # dans la foulée — un clic de moins sur chacun des jeux reliés à la main.
    # La fiche est DÉJÀ enregistrée (transaction close) : un échec de BGG ne
    # peut plus rien empêcher, il est seulement dit, et le bouton reste là.
    # Copie obtenue, ou déjà là (un candidat d'une recherche) : ses valeurs
    # remplissent les cases vides, comme après « C'est ce jeu », et on reste
    # sur la fiche pour les relire.
    nouvel_id = valeurs["bgg_id"]
    if "bgg_id" in resultat["changes"]:
        # Délié, ou relié ailleurs : la copie de l'image de l'ancienne fiche
        # part si plus aucun titre ne la porte (série « images »).
        _menage_vignettes()
    if "bgg_id" in resultat["changes"] and nouvel_id:
        conn = get_connection()
        try:
            copie = services.lire_fiche_bgg(conn, nouvel_id)
        finally:
            conn.close()
        if copie is None and bgg_api.disponible():
            echec = _recuperer_copie_bgg(request, valeurs["nom"],
                                         reference_titre, nouvel_id)
            if echec is None:
                return _vers_fiche(reference_titre, "enregistre_bgg", etiquette,
                                   completer=True, enchainer=chaine)
            return _vers_fiche(reference_titre, "enregistre", etiquette,
                               bgg_echec=echec, enchainer=chaine)
        if copie is not None and copie["trouve"]:
            # Fiche déjà copiée (un candidat, ou un autre titre) : son image
            # l'est peut-être, sinon c'est le moment.
            _copier_vignette(nouvel_id)
            return _vers_fiche(reference_titre, "enregistre", etiquette,
                               completer=True, enchainer=chaine)
    if avancer and not etiquette:
        return _vers_jeu_suivant(reference_titre, "enregistre")
    return _vers_fiche(reference_titre, "enregistre", etiquette, enchainer=chaine)


def _recuperer_copie_bgg(request: Request, nom: str, reference_titre: str,
                         bgg_id: int) -> str | None:
    """
    Récupère et enregistre la copie de la fiche BGG `bgg_id` (un appel).

    Returns:
        None si la copie est faite ; sinon le code de ce qui l'a empêchée
        (`MESSAGES_BGG_FICHE`) : « inconnu » quand BGG a répondu sans
        connaître ce numéro (la copie le note), ou le code de l'échec.
        Journalisé dans les deux cas.
    """
    try:
        fiches = bgg_api.recuperer([bgg_id])
    except bgg_api.EchecBGG as echec:
        journal.journaliser(request, "catalogue", "bgg_fiche_recuperee",
                            objet=nom, ref=reference_titre, ok=False,
                            detail=echec.code)
        return echec.code
    conn = get_connection()
    try:
        trouvees, _ = services.enregistrer_fiches_bgg(conn, fiches)
    finally:
        conn.close()
    if not trouvees:
        journal.journaliser(request, "catalogue", "bgg_fiche_recuperee",
                            objet=nom, ref=reference_titre, ok=False,
                            detail="inconnu")
        return "inconnu"
    journal.journaliser(request, "catalogue", "bgg_fiche_recuperee",
                        objet=nom, ref=reference_titre)
    # Geste explicite sur UNE fiche : une image notée « refusée » est
    # retentée (elle a pu revenir chez BGG).
    _copier_vignette(bgg_id, reessayer=True)
    return None


def _copier_vignette(bgg_id: int, *, reessayer: bool = False) -> None:
    """
    Copie sur notre serveur l'image de la boîte de la fiche `bgg_id`, si sa
    copie manque — UN téléchargement, borné à `bgg_api.DELAI_IMAGE_S`.

    Appelée après une liaison ou une récupération de fiche. Sans clé BGG :
    rien. Un échec (BGG, contrôle, disque) n'est NI DIT NI BLOQUANT : la
    liaison est déjà enregistrée, la fiche s'affiche sans image, et
    « Récupérer les données BGG manquantes » la rattrapera.
    """
    if not bgg_api.disponible():
        return
    conn = get_connection()
    try:
        copie = services.lire_fiche_bgg(conn, bgg_id)
    finally:
        conn.close()
    adresse = (copie or {}).get("vignette")
    if not adresse or not copie["trouve"]:
        return
    if reessayer:
        vignettes.oublier_refus(bgg_id, adresse)
    a_faire = vignettes.a_copier({bgg_id: adresse})
    if a_faire:
        vignettes.copier_lot(a_faire, fin=bgg_api.CADENCE_IMAGES.horloge()
                             + bgg_api.DELAI_IMAGE_S)


def _menage_vignettes() -> None:
    """Supprime les copies d'images qu'aucun titre ne porte plus. Ne lève pas."""
    conn = get_connection()
    try:
        attendues = services.vignettes_bgg_attendues(conn)
    finally:
        conn.close()
    vignettes.menage(attendues)


@router.post("/jeu/{reference_titre}/bgg/recuperer")
def fiche_recuperer_bgg(request: Request, reference_titre: str,
                        enchainer: str = Form("")):
    """
    « Interroger BoardGameGeek » : va chercher la fiche BGG du titre, en
    garde une copie datée, puis revient à la fiche avec un message par code.
    Ne modifie AUCUNE valeur du titre : les valeurs fraîches remplissent les
    cases vides du formulaire (`?bgg=completer`), sans rien écrire, comme
    après une liaison. `enchainer` : le travail un par un continue.
    """
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        titre = services.get_titre(conn, reference_titre)
    finally:
        conn.close()
    if titre is None:
        return _rendre_fiche(request, reference_titre)
    if not titre["bgg_id"]:
        # Bouton absent sans identifiant ; une requête forgée revient
        # simplement à la fiche.
        return _vers_fiche(reference_titre, "", False)
    if not bgg_api.disponible():
        return _vers_fiche(reference_titre, "", False, bgg_echec="sans_jeton")
    chaine = bool(enchainer.strip())
    echec = _recuperer_copie_bgg(request, titre["nom"], reference_titre,
                                 titre["bgg_id"])
    if echec is None:
        return _vers_fiche(reference_titre, "bgg_recupere", False,
                           completer=True, enchainer=chaine)
    return _vers_fiche(reference_titre, "", False, bgg_echec=echec, enchainer=chaine)


# ---------------------------------------------------------------------------
# Relier les jeux un par un (série « fiche », lot 3)
# ---------------------------------------------------------------------------
def _ancre_relier(url: str) -> RedirectResponse:
    return RedirectResponse(url + "#relier-bgg", status_code=303)


def _vers_jeu_suivant(reference_titre: str, fait: str) -> RedirectResponse:
    """
    Après « Enregistrer et passer au jeu suivant » sur `reference_titre` : le
    jeu SUIVANT à relier, avec un message par code et un lien de retour. Plus
    aucun : la liste des jeux, qui le dit.

    On n'y arrive QUE par ce bouton. « C'est ce jeu » et « Ce jeu n'est pas
    sur BGG » restent sur le jeu : relier n'est que la moitié du travail, il
    reste à remplir la fiche (retour du bureau, après le lot fiche-3, où la
    décision ouvrait directement le jeu suivant et obligeait à revenir).
    """
    conn = get_connection()
    try:
        suivant = services.jeu_suivant_a_relier(conn, reference_titre)
    finally:
        conn.close()
    retour = f"fait={fait}&precedent={quote(reference_titre)}"
    if suivant is None:
        return RedirectResponse(f"/admin/jeux?sans_bgg=1&{retour}", status_code=303)
    return _ancre_relier(f"/admin/jeu/{quote(suivant['reference_titre'])}"
                         f"?{retour}&enchainer=1")


def _titre_ou_rien(reference_titre: str) -> dict | None:
    conn = get_connection()
    try:
        return services.get_titre(conn, reference_titre)
    finally:
        conn.close()


@router.post("/jeu/{reference_titre}/bgg/chercher")
def fiche_chercher_bgg(request: Request, reference_titre: str,
                       nom: str = Form("")):
    """
    « Chercher sur BGG » : quelques appels à BGG, bornés à
    `bgg_recherche.BORNE_CLIC_S`, puis REDIRECTION (303) vers la fiche avec
    les seuls identifiants des candidats.

    POURQUOI UN POST, PUIS UNE REDIRECTION. Le nom cherché est un texte libre :
    en POST, il voyage dans le corps de la requête, que nginx ne journalise
    pas (son `log_format` écrit la ligne de requête, adresse comprise). La
    redirection ne porte que des entiers ; la page qui suit ne lit que la
    copie en base. Recharger la page ne relance donc rien, et le retour
    arrière non plus — sur un téléphone, pas de « renvoyer le formulaire ? ».

    Les fiches des candidats sont gardées en copie (`fiches_bgg`) : « C'est ce
    jeu » n'a plus rien à demander à BGG. Le texte cherché, lui, n'est écrit
    nulle part : ni en base, ni au journal (qui note le NOM DE NOTRE JEU).
    """
    if (garde := _garde_bureau(request)):
        return garde
    titre = _titre_ou_rien(reference_titre)
    if titre is None:
        return _rendre_fiche(request, reference_titre)
    base = f"/admin/jeu/{quote(reference_titre)}"
    if titre["bgg_id"] is not None or titre["bgg_absent"]:
        # Bouton absent dans ces deux cas ; une requête forgée revient à la fiche.
        return _ancre_relier(base)
    if not bgg_api.disponible():
        return _ancre_relier(f"{base}?recherche=sans_jeton")
    candidats, fiches, echec = bgg_recherche.chercher(titre, nom)
    if fiches:
        conn = get_connection()
        try:
            services.enregistrer_fiches_bgg(conn, fiches)
        finally:
            conn.close()
    journal.journaliser(request, "catalogue", "bgg_recherche",
                        objet=titre["nom"], ref=reference_titre,
                        ok=echec is None, detail=echec)
    if candidats:
        return _ancre_relier(f"{base}?candidats={','.join(map(str, candidats))}")
    return _ancre_relier(f"{base}?recherche={echec or 'aucun'}")


@router.post("/jeu/{reference_titre}/bgg/relier")
def fiche_relier_bgg(request: Request, reference_titre: str,
                     bgg_id: str = Form("")):
    """
    « C'est ce jeu » : relie le titre à la fiche BGG choisie, puis RESTE sur
    le jeu, au formulaire, ses cases vides remplies par BGG (`?bgg=completer`,
    rien d'écrit) : on garde ou on corrige, puis « Enregistrer et passer au
    jeu suivant ». AUCUN APPEL À L'API : la copie est déjà en base (la
    recherche l'y a mise). Seule l'image de la boîte est téléchargée, une
    fois, si elle manque (`_copier_vignette`, série « images »).

    Écrit par `services.modifier_titre`, seul chemin d'écriture de
    l'identifiant : la marque « pas sur BGG » tombe, `modifie_le` ne bouge
    pas (un identifiant BGG seul ne le pose pas, règle du lot fiche-1).
    """
    if (garde := _garde_bureau(request)):
        return garde
    identifiant = bgg.lire_identifiant(bgg_id)
    if identifiant is None:
        return _ancre_relier(f"/admin/jeu/{quote(reference_titre)}")
    conn = get_connection()
    try:
        resultat = services.modifier_titre(conn, reference_titre, {"bgg_id": identifiant})
    finally:
        conn.close()
    if resultat is None:
        return _rendre_fiche(request, reference_titre)
    if resultat["changes"]:
        journal.journaliser(request, "catalogue", "bgg_relie",
                            objet=resultat["apres"]["nom"], ref=reference_titre)
        # L'image de la boîte, dans le même geste si BGG répond vite ; sinon
        # le lot de la liste des jeux la rattrapera. Jamais bloquant.
        _copier_vignette(identifiant)
    return RedirectResponse(f"/admin/jeu/{quote(reference_titre)}"
                            "?bgg=completer&enchainer=1#modifier", status_code=303)


@router.post("/jeu/{reference_titre}/bgg/absent")
def fiche_marquer_absent_bgg(request: Request, reference_titre: str):
    """
    « Ce jeu n'est pas sur BGG » : pose la marque, et RESTE sur le jeu — sa
    fiche se remplit alors à la main. Aucun appel à BGG : marche sans clé
    d'accès, et pendant une panne.
    """
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        resultat = services.modifier_titre(conn, reference_titre, {"bgg_absent": 1})
    finally:
        conn.close()
    if resultat is None:
        return _rendre_fiche(request, reference_titre)
    if resultat["apres"]["bgg_id"] is not None:
        # Un jeu relié ne se marque pas (bouton absent : requête forgée, ou
        # jeu relié depuis un autre onglet).
        return _ancre_relier(f"/admin/jeu/{quote(reference_titre)}?ok=deja_relie")
    if resultat["changes"]:
        journal.journaliser(request, "catalogue", "bgg_absent_marque",
                            objet=resultat["apres"]["nom"], ref=reference_titre)
    return _ancre_relier(f"/admin/jeu/{quote(reference_titre)}?enchainer=1")


@router.post("/jeu/{reference_titre}/bgg/present")
def fiche_retirer_absent_bgg(request: Request, reference_titre: str):
    """
    « Annuler : ce jeu est peut-être sur BGG » : retire la marque et RESTE sur
    la fiche — le jeu revient dans la liste à relier, et on peut le chercher
    tout de suite.
    """
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        resultat = services.modifier_titre(conn, reference_titre, {"bgg_absent": 0})
    finally:
        conn.close()
    if resultat is None:
        return _rendre_fiche(request, reference_titre)
    if not resultat["changes"]:
        return _ancre_relier(f"/admin/jeu/{quote(reference_titre)}?ok=inchange")
    journal.journaliser(request, "catalogue", "bgg_absent_retire",
                        objet=resultat["apres"]["nom"], ref=reference_titre)
    return _ancre_relier(f"/admin/jeu/{quote(reference_titre)}?ok=bgg_present")


# Case non cochée sur la page de confirmation des lettres : rien n'est écrit.
MESSAGE_LETTRES_NON_CONFIRME = ("Cochez la case pour confirmer : aucune lettre "
                                "n'a été effacée.")


def _confirmer_lettres(request: Request, titre: dict, erreur: str | None = None):
    """
    Page de confirmation de l'effacement des lettres de classement (série
    admin, lot 5 ; arbitrage 6 : une page plutôt qu'un bouton immédiat). Les
    lettres ne se saisissent pas sur la fiche : effacées, elles ne reviennent
    qu'avec une prochaine classification. L'afficher n'écrit rien et ne se
    journalise pas. Elle dit si l'étiquette imprimée changera (même calcul que
    l'effacement, sans rien écrire).
    """
    lettres = _lettres_affichees(titre)
    apres = dict(titre, **{c: None for c in classement.COLONNES_LETTRES})
    return templates.TemplateResponse(
        request, "admin_lettres_effacer.html",
        {"titre": titre, "lettres": lettres, "erreur": erreur,
         "etiquette_change": bool(lettres) and _etiquette_change(titre, apres)},
    )


def _titre_ou_none(reference_titre: str) -> dict | None:
    conn = get_connection()
    try:
        return services.get_titre(conn, reference_titre)
    finally:
        conn.close()


@router.get("/jeu/{reference_titre}/lettres/effacer")
def fiche_effacer_lettres_confirmer(request: Request, reference_titre: str):
    """« Effacer les trois lettres… » : la confirmation. Rien n'est écrit."""
    if (garde := _garde_bureau(request)):
        return garde
    titre = _titre_ou_none(reference_titre)
    if titre is None:
        return _rendre_fiche(request, reference_titre)
    return _confirmer_lettres(request, titre)


@router.post("/jeu/{reference_titre}/lettres/effacer")
def fiche_effacer_lettres(request: Request, reference_titre: str,
                          confirmation: str = Form("")):
    """
    Efface les trois lettres de classement du titre, d'un coup. Exige la case
    `confirmation=oui` (lot admin-5) : sans elle, la page de confirmation
    revient avec un message — rien n'est effacé, rien n'est journalisé. Un
    titre inconnu donne la fiche « Jeu inconnu » (404), case ou pas.
    """
    if (garde := _garde_bureau(request)):
        return garde
    if confirmation != "oui":
        titre = _titre_ou_none(reference_titre)
        if titre is None:
            return _rendre_fiche(request, reference_titre)
        return _confirmer_lettres(request, titre, MESSAGE_LETTRES_NON_CONFIRME)
    conn = get_connection()
    try:
        resultat = services.effacer_lettres(conn, reference_titre)
    finally:
        conn.close()
    if resultat is None:
        return _rendre_fiche(request, reference_titre)
    if not resultat["efface"]:
        return _vers_fiche(reference_titre, "inchange", False)
    journal.journaliser(request, "catalogue", "lettres_effacees",
                        objet=resultat["avant"]["nom"], ref=reference_titre)
    return _vers_fiche(reference_titre, "lettres",
                       _etiquette_change(resultat["avant"], resultat["apres"]))


# ---------------------------------------------------------------------------
# Rattacher les boîtes d'un jeu à un autre jeu (série « fiche », lot 5)
# ---------------------------------------------------------------------------
# Les jeux trouvés montrés au plus par la recherche « Rattacher ces boîtes à
# un autre jeu » : au-delà, la fiche demande un nom plus précis.
RESULTATS_RATTACHEMENT = 20

# Une référence de titre telle que la fabrique `services.slug_titre` : seule
# forme acceptée pour `?depuis=` dans l'adresse de la fiche cible.
MOTIF_REFERENCE = re.compile(r"[A-Z0-9_]{1,200}")

# Les refus du rattachement, par code (`services.REFUS_RATTACHEMENT`). Chacun
# est affiché avec un lien de retour à la fiche : rien n'a bougé.
MESSAGES_RATTACHEMENT = {
    "source_inconnue": ("Ce jeu n'existe plus : ses boîtes ont peut-être déjà "
                        "été rattachées à un autre jeu. Rien n'a été modifié."),
    "cible_inconnue": ("Le jeu choisi n'existe pas, ou plus. Rien n'a été "
                       "modifié : cherchez-le de nouveau par son nom."),
    "meme_jeu": ("Les boîtes sont déjà dans ce jeu : choisissez un autre jeu. "
                 "Rien n'a été modifié."),
    "sans_boite": ("Ce jeu n'a aucune boîte à rattacher. Rien n'a été modifié."),
    "boite_etrangere": ("Une des boîtes demandées n'appartient pas à ce jeu. "
                        "Rien n'a été modifié."),
}

# Le message sur la fiche cible après un rattachement réussi, en phrases
# assemblées : le compte, d'où viennent les boîtes, ce qui a été repris.
MESSAGE_RATTACHE = {1: "1 boîte a rejoint ce jeu.",
                    "n": "{n} boîtes ont rejoint ce jeu.",
                    0: "Les boîtes ont rejoint ce jeu."}
MESSAGE_RATTACHE_DEPUIS = {1: "Elle venait du jeu de référence {depuis}, qui est supprimé.",
                           "n": "Elles venaient du jeu de référence {depuis}, qui est supprimé."}
MESSAGE_RATTACHE_REPRIS = "Repris du jeu supprimé, dans les cases qui étaient vides : {champs}."
MESSAGE_RATTACHE_RIEN_REPRIS = "Aucune case vide à compléter : ce jeu garde toutes ses valeurs."


def _message_rattachement(boites: str, depuis: str, repris: str) -> str:
    """
    Le message de la fiche cible, à partir des seuls paramètres fermés de
    l'adresse : un nombre, une référence, des codes. Un paramètre illisible
    retire sa phrase, jamais le message.
    """
    nombre = int(boites) if boites.isdigit() else 0
    cle = nombre if nombre in (0, 1) else "n"
    phrases = [MESSAGE_RATTACHE[cle].format(n=nombre)]
    if MOTIF_REFERENCE.fullmatch(depuis or ""):
        phrases.append(MESSAGE_RATTACHE_DEPUIS[1 if nombre == 1 else "n"]
                       .format(depuis=depuis))
        codes = [c for c in services.CHAMPS_REPRIS_RATTACHEMENT
                 if c in (repris or "").split(",")]
        phrases.append(MESSAGE_RATTACHE_REPRIS.format(champs=", ".join(
            services.CHAMPS_REPRIS_RATTACHEMENT[c] for c in codes))
            if codes else MESSAGE_RATTACHE_RIEN_REPRIS)
    return " ".join(phrases)


def _rendre_rattachement(request: Request, reference_titre: str, cible: str,
                         *, refus: str | None = None, status_code: int = 200):
    """
    L'écran de confirmation du rattachement : ce qui part, ce qui est repris,
    ce qui est perdu. Rien n'est écrit. Un refus s'y affiche avec un retour
    à la fiche en un tap.
    """
    conn = get_connection()
    try:
        plan = services.preparer_rattachement(conn, reference_titre, cible)
        format_code = services.lire_etiquette_format(conn)
    finally:
        conn.close()
    refus = refus or plan["refus"]
    contexte = {"reference_titre": reference_titre, "plan": plan,
                "message_refus": MESSAGES_RATTACHEMENT.get(refus) if refus else None}
    if not refus:
        apres = dict(plan["cible"])
        for code, valeur in plan["reprises"].items():
            if code == "lettres":
                apres.update(zip(classement.COLONNES_LETTRES, valeur))
            else:
                apres[code] = valeur
        contexte.update({
            "reprises": [(services.CHAMPS_REPRIS_RATTACHEMENT[c],
                          " ".join(v or "–" for v in valeur) if c == "lettres"
                          else f"fiche n° {valeur}" if c == "bgg_id"
                          else services._date_fr(valeur) if c == "date_achat"
                          else valeur)
                         for c, valeur in plan["reprises"].items()],
            "etiquette_change": (
                texte_imprime(plan["source"], format_code)
                != texte_imprime(apres, format_code)),
        })
    elif status_code == 200:
        status_code = 404 if refus in ("source_inconnue", "cible_inconnue") else 409
    return templates.TemplateResponse(request, "admin_rattacher.html", contexte,
                                      status_code=status_code)


@router.get("/jeu/{reference_titre}/rattacher")
def rattacher_confirmer(request: Request, reference_titre: str, cible: str = ""):
    """
    « Rattacher les boîtes de ce jeu à… » : l'écran de CONFIRMATION, ouvert
    depuis l'encadré « un autre jeu porte déjà ce nom » ou depuis la
    recherche de la fiche. Une simple lecture : rien n'est écrit.

    Pourquoi une confirmation : le jeu vidé est supprimé (arbitrage du
    2026-10-28), et ce que lui seul portait disparaît avec lui. Refaire le
    geste dans l'autre sens ne le ramène pas. L'écran dit donc, avant le
    tap, ce qui est repris et ce qui est perdu.
    """
    if (garde := _garde_bureau(request)):
        return garde
    return _rendre_rattachement(request, reference_titre, cible)


@router.post("/jeu/{reference_titre}/rattacher")
def rattacher_appliquer(request: Request, reference_titre: str,
                        cible: str = Form("")):
    """
    Rattache TOUTES les boîtes du jeu à `cible`, puis redirige (303) vers la
    fiche cible, qui dit combien de boîtes l'ont rejointe, d'où, ce qui a été
    repris, et propose la réimpression si l'étiquette change.

    Refus (`MESSAGES_RATTACHEMENT`) : l'écran de confirmation réaffiché avec
    le message et le retour à la fiche ; rien n'est écrit.
    """
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        resultat = services.rattacher_exemplaires(conn, reference_titre, cible)
    finally:
        conn.close()
    if resultat["refus"]:
        return _rendre_rattachement(request, reference_titre, cible,
                                    refus=resultat["refus"],
                                    status_code=(404 if resultat["refus"] in (
                                        "source_inconnue", "cible_inconnue") else 409))
    nombre = len(resultat["boites"])
    journal.journaliser(
        request, "catalogue", "exemplaires_rattaches",
        objet=(f"{resultat['apres']['nom']} ← {nombre} "
               f"{services.pluriel(nombre, 'boîte', 'boîtes')} de {reference_titre}"),
        ref=cible)
    if resultat["supprime"]:
        # L'image de la boîte du jeu supprimé part si plus aucun titre ne
        # porte sa fiche BGG (série « images »).
        _menage_vignettes()
    conn = get_connection()
    try:
        format_code = services.lire_etiquette_format(conn)
    finally:
        conn.close()
    etiquette = (
        texte_imprime(resultat["source"], format_code)
        != texte_imprime(resultat["apres"], format_code)
        or texte_imprime(resultat["avant"], format_code)
        != texte_imprime(resultat["apres"], format_code))
    url = f"/admin/jeu/{quote(cible)}?ok=rattache&boites={nombre}"
    if resultat["supprime"]:
        url += f"&depuis={quote(reference_titre)}"
        url += "&repris=" + ",".join(resultat["reprises"])
    if etiquette:
        url += "&etiquette=1"
    return RedirectResponse(url, status_code=303)


# ---------------------------------------------------------------------------
# Retirer une boîte du parc, la remettre en service (série comptoir, lot 6)
#
# Retirer, jamais supprimer : `services.retirer_exemplaire`. Le geste passe
# par une CONFIRMATION sans JS, sur le patron du rattachement : elle dit ce
# que fait le retrait et ce qu'il ne fait pas. La remise en service, elle, se
# fait d'un tap : elle défait une erreur de manipulation, rien ne s'y perd.
# ---------------------------------------------------------------------------
# Messages de la fiche après le geste, par code fermé. `{code}` n'est rempli
# que d'un code relu en base (`_message_retrait`).
MESSAGES_RETRAIT = {
    "retiree": ("La boîte {code} est retirée du catalogue. Pensez à retirer "
                "sa ligne de votre tableur du catalogue."),
    "deja_retiree": "La boîte {code} était déjà retirée : rien n'a changé.",
    "remise": "La boîte {code} est remise en service : elle se prête de nouveau.",
    "deja_au_parc": "La boîte {code} était déjà au catalogue : rien n'a changé.",
}


def _message_retrait(reference_titre: str, ok: str, boite: str) -> dict:
    """
    Le message d'après le geste, {"code", "texte"} ; le code seulement s'il
    désigne une boîte de ce jeu (sinon vide : la phrase va en haut de page).
    """
    conn = get_connection()
    try:
        info = services.info_exemplaire(conn, boite) if boite else None
    finally:
        conn.close()
    code = (info["id_exemplaire"] if info and info["reference_titre"] == reference_titre
            else "")
    texte = MESSAGES_RETRAIT[ok].format(code=code)
    return {"code": code, "texte": " ".join(texte.split())}   # sans code : un espace


def _vers_boite(reference_titre: str, ok: str, id_exemplaire: str) -> RedirectResponse:
    """Redirection 303 vers la fiche du jeu, à l'ancre de la boîte."""
    return RedirectResponse(
        f"/admin/jeu/{quote(reference_titre)}?ok={ok}&boite={quote(id_exemplaire)}"
        f"#boite-{quote(id_exemplaire)}", status_code=303)


def _rendre_retrait(request: Request, reference_titre: str, id_exemplaire: str,
                    *, refus: str | None = None, status_code: int = 200):
    """
    L'écran de confirmation du retrait — une LECTURE : y arriver n'écrit rien.

    `refus` : « sortie » (la boîte est dehors), réaffichée après un envoi
    refusé. La même page le dit d'elle-même à l'ouverture si un prêt est en
    cours : le bouton n'y est alors pas, mais le lien vers sa page de prêt, oui.
    """
    conn = get_connection()
    try:
        titre = services.get_titre(conn, reference_titre)
        info = services.info_exemplaire(conn, id_exemplaire)
        if info is not None and info["reference_titre"] != reference_titre:
            info = None
        pret = services.pret_en_cours(conn, id_exemplaire) if info else None
        nb_prets = (conn.execute("SELECT COUNT(*) FROM prets WHERE id_exemplaire = ?",
                                 (id_exemplaire,)).fetchone()[0] if info else 0)
        au_parc = (conn.execute(
            f"SELECT COUNT(*) FROM exemplaires e WHERE e.reference_titre = ? "
            f"AND {services.condition_au_parc('e')}", (reference_titre,)).fetchone()[0]
            if info else 0)
    finally:
        conn.close()
    if titre is None or info is None:
        status_code = 404
    elif pret is not None and status_code == 200:
        refus = "sortie"
    contexte = {"titre": titre, "info": info, "id_exemplaire": id_exemplaire,
                "reference_titre": reference_titre, "pret": pret,
                "refus": refus, "nb_prets": nb_prets,
                "derniere": au_parc == 1 and info is not None and not info["retiree_le"],
                "motifs": services.MOTIFS_RETRAIT,
                "motifs_proposes": services.MOTIFS_RETRAIT_PROPOSES}
    return templates.TemplateResponse(request, "admin_retirer.html", contexte,
                                      status_code=status_code)


@router.get("/jeu/{reference_titre}/exemplaire/{id_exemplaire}/retirer")
def retirer_confirmer(request: Request, reference_titre: str, id_exemplaire: str):
    """« Retirer » : l'écran de confirmation. Une lecture, rien n'est écrit."""
    if (garde := _garde_bureau(request)):
        return garde
    return _rendre_retrait(request, reference_titre, id_exemplaire)


@router.post("/jeu/{reference_titre}/exemplaire/{id_exemplaire}/retirer")
def retirer_appliquer(request: Request, reference_titre: str, id_exemplaire: str,
                      motif: str = Form("")):
    """
    Retire la boîte, puis revient à la fiche du jeu, à l'ancre de la boîte.

    Double envoi (deux taps, un retour arrière) : `deja_retiree`, la fiche le
    dit, rien ne change et rien n'est journalisé de plus. Boîte sortie : la
    confirmation réaffichée avec le lien vers sa page de prêt (409), rien
    d'écrit. Boîte inconnue ou d'un autre jeu : 404, avec le retour à la fiche.
    """
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        info = services.info_exemplaire(conn, id_exemplaire)
        if info is None or info["reference_titre"] != reference_titre:
            resultat = None
        else:
            resultat = services.retirer_exemplaire(conn, id_exemplaire, motif)
    finally:
        conn.close()
    if resultat is None or resultat["statut"] == "inconnue":
        return _rendre_retrait(request, reference_titre, id_exemplaire, status_code=404)
    if resultat["statut"] == "sortie":
        return _rendre_retrait(request, reference_titre, id_exemplaire,
                               refus="sortie", status_code=409)
    if resultat["statut"] == "retiree":
        journal.journaliser(
            request, "catalogue", "exemplaire_retire",
            objet=services.MOTIFS_RETRAIT.get(resultat["motif"] or "") or None,
            ref=id_exemplaire)
    return _vers_boite(reference_titre, resultat["statut"], id_exemplaire)


@router.post("/jeu/{reference_titre}/exemplaire/{id_exemplaire}/remettre")
def remettre_en_service(request: Request, reference_titre: str, id_exemplaire: str):
    """
    Remet une boîte retirée en service, d'un tap depuis la fiche du jeu (ou
    depuis la confirmation d'une boîte déjà retirée). Une boîte déjà au parc
    (double envoi) : `deja_au_parc`, rien ne change.
    """
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        info = services.info_exemplaire(conn, id_exemplaire)
        if info is None or info["reference_titre"] != reference_titre:
            resultat = None
        else:
            resultat = services.remettre_en_service(conn, id_exemplaire)
    finally:
        conn.close()
    if resultat is None or resultat["statut"] == "inconnue":
        return _rendre_retrait(request, reference_titre, id_exemplaire, status_code=404)
    if resultat["statut"] == "remise":
        journal.journaliser(request, "catalogue", "exemplaire_remis_en_service",
                            objet=services.MOTIFS_RETRAIT.get(info["motif_retrait"] or "") or None,
                            ref=id_exemplaire)
    return _vers_boite(reference_titre, resultat["statut"], id_exemplaire)


@router.post("/jeu/{reference_titre}/exemplaire")
def ajouter_exemplaire(request: Request, reference_titre: str):
    """
    Ajoute un exemplaire (id auto) au titre, puis revient à sa fiche.

    Titre inconnu (onglet resté ouvert sur un jeu rattaché ailleurs ou
    effacé entre-temps) : la fiche « Jeu inconnu » (404), comme les autres
    gestes de la fiche, rien d'écrit ni de journalisé. Elle répondait 500.
    """
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        try:
            id_exemplaire = services.ajouter_exemplaire(conn, reference_titre)
        except ValueError:
            return _rendre_fiche(request, reference_titre)
        titre = services.get_titre(conn, reference_titre)
    finally:
        conn.close()
    journal.journaliser(
        request, "catalogue", "exemplaire_ajoute",
        objet=titre["nom"] if titre else reference_titre, ref=id_exemplaire,
    )
    return RedirectResponse(f"/admin/jeu/{reference_titre}", status_code=303)


# ---------------------------------------------------------------------------
# Édition à l'unité de l'emplacement de rangement d'un exemplaire (§4.c).
# Les DEUX contextes sont éditables indépendamment ici (contrairement au
# scanner, qui n'agit que sur le contexte GLOBALEMENT actif) : texte libre
# pour l'événement, menu déroulant des emplacements actifs pour le local.
#
# `retour` (optionnel, sur le modèle de app/planning/routes.py::_retour) :
# permet à la page des manques (§4.d, saisie rapide en ligne) de réutiliser
# CES MÊMES routes plutôt que d'en dupliquer une variante — on revient sur
# `retour` s'il est fourni et interne (évite tout redirect ouvert), sinon sur
# la fiche admin du titre comme avant.
# ---------------------------------------------------------------------------
def _retour_emplacement(reference_titre: str, retour: str) -> str:
    if retour.startswith("/admin/"):
        return retour
    return f"/admin/jeu/{reference_titre}"


@router.post("/jeu/{reference_titre}/exemplaire/{id_exemplaire}/emplacement-evenement")
def exemplaire_emplacement_evenement(
    request: Request, reference_titre: str, id_exemplaire: str,
    emplacement_texte: str = Form(""), retour: str = Form(""),
):
    """Édite le texte libre « emplacement événement » d'un exemplaire. Vide = retire."""
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        valeur = " ".join(emplacement_texte.split()) or None
        services.affecter_emplacement(conn, id_exemplaire, "evenement", valeur)
    finally:
        conn.close()
    return RedirectResponse(_retour_emplacement(reference_titre, retour), status_code=303)


@router.post("/jeu/{reference_titre}/exemplaire/{id_exemplaire}/emplacement-local")
def exemplaire_emplacement_local(
    request: Request, reference_titre: str, id_exemplaire: str,
    emplacement_id: str = Form(""), retour: str = Form(""),
):
    """
    Édite l'emplacement LOCAL (menu déroulant) d'un exemplaire. Option
    « — aucun — » (valeur vide) retire l'emplacement. Un id invalide/inconnu
    (manipulation directe du formulaire — le <select> ne propose que des ids
    réels, actifs ou l'archivé courant) est ignoré silencieusement, jamais
    bloquant.
    """
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        brut = emplacement_id.strip()
        valeur = None
        id_valide = True
        if brut:
            try:
                valeur = int(brut)
            except ValueError:
                id_valide = False
            else:
                if services.get_emplacement_rangement(conn, valeur) is None:
                    id_valide = False
        if id_valide:
            services.affecter_emplacement(conn, id_exemplaire, "local", valeur)
    finally:
        conn.close()
    return RedirectResponse(_retour_emplacement(reference_titre, retour), status_code=303)


@router.get("/etiquette/{id_exemplaire}.png")
def etiquette_png(request: Request, id_exemplaire: str):
    """
    Renvoie l'étiquette (PNG) d'un exemplaire, pour affichage/impression.

    Utilise le rendu PARTAGÉ (app/etiquettes) : identique aux étiquettes générées
    en lot. C'est ce qui permet de réimprimer une étiquette abîmée sans changer
    le code du QR.

    D'où la lecture des réglages `etiquette_code` et `etiquette_format` ICI
    aussi, alors que cette route n'a aucun formulaire : le code de la boîte se
    porte ou ne se porte pas, le classement s'écrit d'une forme ou de l'autre,
    mais jamais sur la moitié du parc (voir services.CLE_ETIQUETTE_CODE).
    """
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        info = services.info_exemplaire(conn, id_exemplaire)
        afficher_code = services.lire_etiquette_code(conn)
        format_code = services.lire_etiquette_format(conn)
    finally:
        conn.close()
    if info is None:
        return Response(status_code=404)
    url = url_fiche(_base_url(request), id_exemplaire)
    # Boîte éphémère (lot comptoir-8a) : sa réimpression est l'étiquette
    # VIERGE de la feuille, le nom s'écrit au crayon.
    img = image_etiquette(url, info, charger_logo(), afficher_code=afficher_code,
                          format_code=format_code,
                          ephemere=services.est_code_ephemere(id_exemplaire))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png")


def _cle_de_filtre(valeur: str | None, categories: list[dict]) -> str | None:
    """
    La clé de la catégorie d'un menu d'administration (une seule à la fois),
    ou None si la valeur est vide ou ne désigne aucune catégorie existante.
    Même lecture que le catalogue (`categories_jeu.cles_du_filtre`) : une
    graphie (« Stratégie ») ou une ancienne case entière (« Cartes,
    Ambiance », dont seule la première est retenue) valent leur clé.
    """
    cles = categories_jeu.cles_du_filtre([valeur or ""], {c["cle"] for c in categories})
    return cles[0] if cles else None


# ---------------------------------------------------------------------------
# Impression d'étiquettes en lot
# ---------------------------------------------------------------------------
@router.get("/etiquettes")
def etiquettes_selection(request: Request, categorie: str | None = None,
                         message: str | None = None,
                         premier: str = "", dernier: str = ""):
    """
    Page de sélection des jeux à imprimer + paramètres de planche.

    Filtre optionnel par catégorie : le menu envoie la CLÉ, et la liste garde
    les jeux qui PORTENT cette catégorie (parmi d'autres). Une valeur
    inconnue revient à « pas de filtre » : c'est une lecture. Chaque jeu coché
    imprimera les étiquettes de TOUS ses exemplaires.
    """
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        categories = services.lister_categories_jeu(conn)
        filtre = _cle_de_filtre(categorie, categories)
        jeux = services.titres_pour_etiquettes(conn, filtre)
        afficher_code = services.lire_etiquette_code(conn)
        format_code = services.lire_etiquette_format(conn)
        codes_ephemeres = services.codes_ephemeres_nommes(conn)
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "admin_etiquettes.html",
        {"titre_page": section_jeux.ENTREES["etiquettes"].libelle,
         "jeux": jeux, "categories": categories, "filtre": filtre,
         # Feuille de QR éphémères (lot comptoir-8a) : les codes déjà nommés,
         # pour choisir les numéros d'une nouvelle feuille, et la saisie
         # précédente rendue après un refus.
         "codes_ephemeres": codes_ephemeres,
         "ephemere_min": services.EPHEMERE_MIN,
         "ephemere_max": services.EPHEMERE_MAX,
         "premier_saisi": premier, "dernier_saisi": dernier,
         "base_url": _base_url(request), "message": message,
         # Le réglage TEL QU'ENREGISTRÉ : la case doit rouvrir dans l'état où
         # le bureau l'a laissée, jamais sur son défaut.
         "afficher_code": afficher_code,
         # Même règle pour le format du code de classement. Chaque bouton
         # montre un exemple RENDU par le code, jamais un littéral du gabarit.
         "format_code": format_code,
         "formats": [
             (f, classement.code_classement(classement.EXEMPLE_FORMAT, f))
             for f in classement.FORMATS
         ],
         # Lot 3c : le cadre « LOGO » a disparu des étiquettes (voir
         # app/etiquettes.py::charger_logo) — le signal qu'il portait déménage
         # ici, seul endroit où il peut encore être lu et corrigé avant
         # d'imprimer un tirage entier.
         "logo_regle": logo.logo_regle()},
    )


@router.post("/etiquettes/code")
def etiquettes_code(request: Request, afficher_code: str = Form(""),
                    format_code: str | None = Form(None)):
    """
    Enregistre les deux réglages de l'étiquette — « imprimer le code de la
    boîte » et le format du code de classement —, puis REDIRIGE.

    Formulaire SÉPARÉ de celui qui génère la planche, et non une case de plus
    dans celui-ci : `etiquettes_pdf` renvoie un fichier et ne réaffiche jamais
    la page. Un réglage porté par ce formulaire ne serait enregistré qu'en
    imprimant, et son auteur n'aurait aucun retour lui disant que son choix est
    pris — la réponse est un PDF.

    Une case décochée n'est pas transmise par le navigateur : d'où la lecture
    par présence (`Form("")` + `bool`), et non un `Form(True)` qui rendrait la
    case impossible à décocher.

    Le format, lui, est un bouton radio : il est TOUJOURS transmis par la page
    d'aujourd'hui. S'il manque (onglet ouvert avant la mise à jour) ou porte
    une valeur inconnue, le format enregistré NE CHANGE PAS — un vieil onglet
    ne doit pas remettre le réglage du bureau à son défaut en silence.
    """
    if (garde := _garde_bureau(request)):
        return garde
    afficher = bool(afficher_code)
    conn = get_connection()
    try:
        precedent = services.lire_etiquette_code(conn)
        services.ecrire_etiquette_code(conn, afficher)
        format_precedent = services.lire_etiquette_format(conn)
        nouveau_format = (format_code if format_code in classement.FORMATS
                          else format_precedent)
        services.ecrire_etiquette_format(conn, nouveau_format)
    finally:
        conn.close()
    phrases = []
    if afficher != precedent:
        journal.journaliser(
            request, "admin", "etiquette_code_modifie",
            objet="affiché" if afficher else "masqué",
        )
        phrases.append(
            "Le code de la boîte sera imprimé sur les étiquettes."
            if afficher else
            "Le code de la boîte ne sera plus imprimé.")
    if nouveau_format != format_precedent:
        journal.journaliser(request, "admin", "etiquette_format_modifie",
                            objet=nouveau_format)
        exemple = classement.code_classement(classement.EXEMPLE_FORMAT,
                                             nouveau_format)
        phrases.append(f"Le code de classement s'écrira sous la forme « {exemple} ».")
    if phrases:
        message = " ".join(phrases) + " Cela vaut aussi pour les réimpressions."
    else:
        message = "Rien n'a changé : le réglage enregistré est conservé."
    return RedirectResponse(
        "/admin/etiquettes?message=" + quote(message), status_code=303)


def _float_ou(defaut: float, valeur: str) -> float:
    """Convertit une saisie en flottant ≥ 0, ou renvoie `defaut`."""
    try:
        v = float((valeur or "").replace(",", ".").strip())
        return v if v >= 0 else defaut
    except ValueError:
        return defaut


@router.post("/etiquettes/pdf")
def etiquettes_pdf(
    request: Request,
    references: list[str] = Form(default=[]),
    lignes: int = Form(8),
    colonnes: int = Form(2),
    marge_gauche: str = Form("8"),
    marge_droite: str = Form("8"),
    marge_haut: str = Form("8"),
    marge_bas: str = Form("8"),
):
    """
    Génère et télécharge la planche PDF couleur des étiquettes des jeux cochés.

    En cas de sélection vide ou de paramètres invalides, réaffiche la page de
    sélection avec un message (jamais d'erreur brute).
    """
    if (garde := _garde_bureau(request)):
        return garde
    if not references:
        return etiquettes_selection(
            request, message="Sélectionnez au moins un jeu.")
    if lignes < 1 or colonnes < 1:
        return etiquettes_selection(
            request, message="Le nombre de lignes et de colonnes doit être ≥ 1.")

    conn = get_connection()
    try:
        exemplaires = services.exemplaires_pour_etiquettes(conn, references)
        afficher_code = services.lire_etiquette_code(conn)
        format_code = services.lire_etiquette_format(conn)
    finally:
        conn.close()
    if not exemplaires:
        return etiquettes_selection(request, message="Aucune étiquette à imprimer.")

    try:
        pdf = planche_pdf(
            exemplaires, _base_url(request), charger_logo(),
            lignes=lignes, colonnes=colonnes,
            marge_gauche_mm=_float_ou(8, marge_gauche),
            marge_droite_mm=_float_ou(8, marge_droite),
            marge_haut_mm=_float_ou(8, marge_haut),
            marge_bas_mm=_float_ou(8, marge_bas),
            afficher_code=afficher_code,
            format_code=format_code,
        )
    except ValueError as exc:
        return etiquettes_selection(request, message=str(exc))

    return Response(
        content=pdf, media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="etiquettes.pdf"'},
    )


def _numero_ephemere(valeur: str) -> int | None:
    """Un numéro de QR éphémère saisi (« 3 » ou « X03 »), ou None s'il est illisible."""
    valeur = (valeur or "").strip()
    if valeur.isdigit():
        return int(valeur)
    code = services.code_ephemere_saisi(valeur)
    return int(code[len(services.PREFIXE_EPHEMERE):]) if code else None


@router.post("/etiquettes/ephemeres")
def etiquettes_ephemeres_pdf(
    request: Request,
    premier: str = Form(""),
    dernier: str = Form(""),
    lignes: int = Form(8),
    colonnes: int = Form(2),
    marge_gauche: str = Form("8"),
    marge_droite: str = Form("8"),
    marge_haut: str = Form("8"),
    marge_bas: str = Form("8"),
):
    """
    « Imprimer une feuille de QR éphémères » (série comptoir, lot 8a) : la
    planche des codes X<premier> à X<dernier>, étiquettes VIERGES (nom au
    crayon), même mise en page que les étiquettes du catalogue — le bouton
    partage le formulaire de la page et ses champs de mise en page.

    Rien n'est écrit en base : un code n'existe qu'une fois nommé au
    comptoir. Un code déjà nommé se réimprime tel quel (étiquette perdue).
    Bornes illisibles, hors 1–99 ou à l'envers : la page revient avec un
    message et la saisie, jamais une erreur brute.
    """
    if (garde := _garde_bureau(request)):
        return garde
    debut, fin = _numero_ephemere(premier), _numero_ephemere(dernier)
    bornes = f"{services.EPHEMERE_MIN} et {services.EPHEMERE_MAX}"
    message = None
    if debut is None or fin is None:
        message = f"Indiquez le premier et le dernier numéro, entre {bornes}."
    elif not (services.EPHEMERE_MIN <= debut <= services.EPHEMERE_MAX
              and services.EPHEMERE_MIN <= fin <= services.EPHEMERE_MAX):
        message = (f"Les numéros des QR éphémères vont de {services.EPHEMERE_MIN} "
                   f"à {services.EPHEMERE_MAX}.")
    elif debut > fin:
        message = "Le premier numéro doit être plus petit que le dernier."
    elif lignes < 1 or colonnes < 1:
        message = "Le nombre de lignes et de colonnes doit être ≥ 1."
    if message:
        return etiquettes_selection(request, message=message,
                                    premier=premier, dernier=dernier)
    codes = [{"id_exemplaire": services.code_ephemere(n), "nom": ""}
             for n in range(debut, fin + 1)]
    try:
        pdf = planche_pdf(
            codes, _base_url(request), charger_logo(),
            lignes=lignes, colonnes=colonnes,
            marge_gauche_mm=_float_ou(8, marge_gauche),
            marge_droite_mm=_float_ou(8, marge_droite),
            marge_haut_mm=_float_ou(8, marge_haut),
            marge_bas_mm=_float_ou(8, marge_bas),
            ephemere=True,
        )
    except ValueError as exc:
        return etiquettes_selection(request, message=str(exc),
                                    premier=premier, dernier=dernier)
    nom_fichier = f"qr-ephemeres-{codes[0]['id_exemplaire']}-{codes[-1]['id_exemplaire']}.pdf"
    return Response(
        content=pdf, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{nom_fichier}"'},
    )


# ---------------------------------------------------------------------------
# Libérer les QR éphémères en fin d'événement (série comptoir, lot 8b)
#
# Un geste du BUREAU, après la clôture des prêts : chaque boîte nommée prend
# son code libéré (`services.code_libere`), garde ses prêts, quitte le parc,
# et la feuille de QR resservira. Une CONFIRMATION (une lecture) liste ce qui
# va se passer ; un seul bouton libère toutes les boîtes libérables, chacune
# dans sa transaction — une boîte encore sortie n'empêche jamais les autres.
# Le formulaire porte la liste des codes MONTRÉS : un QR nommé au comptoir
# entre l'affichage et l'envoi n'est pas libéré sans avoir été vu.
# ---------------------------------------------------------------------------
def _ecran_liberation(request: Request, *, resultat: dict | None = None):
    """L'écran « Libérer les QR éphémères » : confirmation, puis résultat."""
    conn = get_connection()
    try:
        apercu = services.apercu_liberation(conn)
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "admin_liberer_ephemeres.html",
        {"apercu": apercu,
         "liberables": [l for l in apercu if not l["sortie"]],
         "sorties": [l for l in apercu if l["sortie"]],
         "motif_passage": services.MOTIFS_RETRAIT[services.MOTIF_PASSAGE],
         "resultat": resultat})


@router.get("/etiquettes/ephemeres/liberer")
def liberer_ephemeres_confirmer(request: Request):
    """« Libérer les QR éphémères » : la confirmation. Rien n'est écrit."""
    if (garde := _garde_bureau(request)):
        return garde
    return _ecran_liberation(request)


@router.post("/etiquettes/ephemeres/liberer")
def liberer_ephemeres_appliquer(request: Request, codes: list[str] = Form([])):
    """
    Libère les QR éphémères listés par la confirmation, un par un.

    Un code qui n'est pas éphémère (formulaire forgé) est ignoré ; un QR déjà
    vierge (double envoi) ne compte pas, sans message d'erreur ; une boîte
    sortie est nommée avec la marche à suivre ; un conflit d'accès
    simultané (`database is locked`) laisse la boîte nommée et le dit.
    Une ligne de journal par boîte libérée (`ephemere_libere`).
    """
    if (garde := _garde_bureau(request)):
        return garde
    resultat = {"liberees": [], "sorties": [], "occupees": [], "vierges": 0}
    conn = get_connection()
    try:
        for code in dict.fromkeys(c.strip() for c in codes):
            if not services.est_code_ephemere(code):
                continue
            try:
                r = services.liberer_code_ephemere(conn, code)
            except sqlite3.OperationalError as erreur:
                texte = str(erreur).lower()
                if "lock" not in texte and "busy" not in texte:
                    raise
                resultat["occupees"].append(code)
                continue
            if r["statut"] == "liberee":
                resultat["liberees"].append(r)
                journal.journaliser(request, "catalogue", "ephemere_libere",
                                    objet=r["nom"],
                                    ref=f"{r['code']} → {r['nouveau_code']}")
            elif r["statut"] == "sortie":
                resultat["sorties"].append(r)
            elif r["statut"] == "vierge":
                resultat["vierges"] += 1
    finally:
        conn.close()
    return _ecran_liberation(request, resultat=resultat)


# ---------------------------------------------------------------------------
# Base de données : import d'un catalogue CSV, export CSV / Excel
# ---------------------------------------------------------------------------
# Plafond d'affichage des fiches défaites par un import. Au-delà, la page
# deviendrait illisible sur un téléphone ; un tel nombre veut dire « mauvais
# fichier », et le total le dit. Chaque valeur est coupée au même titre : un
# descriptif entier n'apprendrait rien de plus.
CORRECTIONS_AFFICHEES = 20
LONGUEUR_VALEUR_AFFICHEE = 80
# Plafond des nouvelles catégories de jeu NOMMÉES dans le compte rendu : un
# fichier maladroit (une colonne décalée) peut en créer des centaines. Les
# suivantes sont comptées, « et N autres ».
CATEGORIES_AFFICHEES = 10


def _page_donnees(
    request: Request, message: tuple | None = None, status_code: int = 200,
    manques: int | None = None, corrections: list | None = None,
    refus_case: str | None = None,
):
    """
    Rend la page « Catalogue et sauvegardes » avec les compteurs actuels.

    Page UNIQUE regroupant le catalogue (import/export CSV/Excel) et la
    sauvegarde complète des 3 bases (export/import zip) — anciennement deux
    sous-menus séparés, fusionnés pour plus de cohérence côté admin.

    `manques` (rangement, §4.b/§4.d) : nombre de boîtes sans emplacement dans
    le contexte actif après un import réussi ; None sinon. Passé SÉPARÉMENT
    du `message` (texte libre échappé, potentiellement issu du CSV importé —
    ex. un nom d'emplacement créé à la volée) pour que le lien vers la page
    des manques reste un vrai lien HTML construit côté serveur, jamais une
    valeur utilisateur injectée non échappée dans le gabarit.

    `corrections` : les fiches corrigées à l'écran que l'import vient de
    défaire (`import_csv.corrections_defaites`). Passées à part pour la même
    raison : chaque fiche porte un lien vers elle, construit ici. L'affichage
    est borné à `CORRECTIONS_AFFICHEES` fiches ; le total, lui, est exact.

    `refus_case` : « catalogue » ou « restauration » quand l'envoi est arrivé
    sans sa case de confirmation (`_REFUS_CASE_ENVOI`) ; le message est alors
    rendu SOUS le formulaire concerné, en `role="alert"`, et la case prend le
    focus (série admin, lot 8).
    """
    conn = get_connection()
    try:
        nb_titres = conn.execute("SELECT COUNT(*) FROM titres").fetchone()[0]
        # Les boîtes au parc (lot comptoir-6) : celles de l'export.
        nb_ex = conn.execute(
            f"SELECT COUNT(*) FROM exemplaires e WHERE {services.condition_au_parc('e')}"
        ).fetchone()[0]
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "admin_donnees.html",
        {"titre_page": admin_menu.ENTREES["donnees"].libelle,
         "nb_titres": nb_titres, "nb_ex": nb_ex, "message": message, "manques": manques,
         "corrections": (corrections or [])[:CORRECTIONS_AFFICHEES],
         "corrections_total": len(corrections or []),
         "longueur_valeur": LONGUEUR_VALEUR_AFFICHEE,
         "archives": _archives_du_serveur(),
         "refus_case": refus_case,
         "refus_case_message": _REFUS_CASE_ENVOI.get(refus_case)},
        status_code=status_code,
    )


def _archives_du_serveur() -> list[dict] | None:
    """
    Archives du dossier des sauvegardes, avec leur taille lisible, pour la
    section « Archives du serveur » ; None si le dossier est illisible (la page
    le dit, sans tomber en erreur).
    """
    try:
        archives = sauvegarde.lister_archives()
    except OSError:
        return None
    return [{**a, "taille": services.format_taille(a["octets"])} for a in archives]


def _phrase_categories_nouvelles(noms: list[str]) -> str:
    """
    « 3 nouvelles catégories créées : Hasard, Plis, Dessin. », bornée à
    `CATEGORIES_AFFICHEES` noms ; chaîne vide sans catégorie nouvelle. Une
    espace en tête, pour suivre la phrase précédente du compte rendu.
    """
    if not noms:
        return ""
    n = len(noms)
    phrase = (f" {n} {services.pluriel(n, 'nouvelle catégorie créée', 'nouvelles catégories créées')}"
              f" : {', '.join(noms[:CATEGORIES_AFFICHEES])}")
    reste = n - CATEGORIES_AFFICHEES
    if reste > 0:
        phrase += f" et {reste} {services.pluriel(reste, 'autre', 'autres')}"
    return phrase + "."


# Les deux envois de fichier de « Catalogue et sauvegardes » se confirment par
# une CASE DANS LE FORMULAIRE MÊME, et non par une page qui suivrait (série
# admin, lot 8, à la place des deux derniers `confirm()` de l'administration) :
# une page de confirmation après l'envoi obligerait à GARDER LE FICHIER côté
# serveur entre deux requêtes — et une sauvegarde complète contient le
# planning, donc des données personnelles. Sans `confirmation=oui`, la route
# refuse AVANT de lire le fichier ou d'écrire quoi que ce soit : rien n'est
# importé, remplacé, mis de côté ni journalisé. Le navigateur ne garde pas un
# fichier choisi d'une page à l'autre : le message le dit.
_REFUS_CASE_ENVOI = {
    "catalogue": ("Cochez la case « Je mets à jour le catalogue avec ce fichier » "
                  "pour importer : rien n'a été importé. Choisissez de nouveau "
                  "le fichier, le navigateur ne le garde pas."),
    "restauration": ("Cochez la case « Je remplace toutes les données par cette "
                     "sauvegarde » pour restaurer : rien n'a été remplacé. "
                     "Choisissez de nouveau le fichier, le navigateur ne le "
                     "garde pas."),
}


@router.get("/donnees")
def donnees(request: Request):
    """Page d'import / export du catalogue."""
    if (garde := _garde(request)):
        return garde
    return _page_donnees(request)


@_envoi_admin("/donnees/import")
def donnees_import(request: Request, fichier: UploadFile = File(...),
                   confirmation: str = Form("")):
    """
    Importe un catalogue CSV téléversé (mêmes règles que scripts/import_csv :
    tolérant aux colonnes, idempotent en UPSERT). Réaffiche la page avec un
    compte rendu ; jamais d'erreur brute.

    Borné deux fois, avant toute écriture en base : en octets
    (`import_csv.TAILLE_MAX_CATALOGUE`) à la lecture, en lignes
    (`import_csv.MAX_LIGNES_CATALOGUE`) pendant l'analyse.

    Sans la case `confirmation=oui` (`_REFUS_CASE_ENVOI`) : refus avant toute
    lecture du fichier, rien d'importé, rien de journalisé.
    """
    # Déjà gardée AVANT la lecture du corps (`RouteEnvoiAdmin`) ; celle-ci ne
    # coûte rien et tient si la route perdait un jour sa classe.
    if (garde := _garde(request)):
        return garde
    if confirmation != "oui":
        return _page_donnees(request, status_code=400, refus_case="catalogue")

    import tempfile
    from pathlib import Path

    from scripts import import_csv

    try:
        contenu = envois.lire_borne(fichier.file, import_csv.TAILLE_MAX_CATALOGUE)
    except envois.EnvoiTropLourd as refus:
        journal.journaliser(
            request, "admin", "import_csv",
            objet=fichier.filename or None, ok=False, detail="fichier_trop_lourd",
        )
        return _page_donnees(request, ("erreur", refus.message))
    if not contenu:
        journal.journaliser(
            request, "admin", "import_csv",
            objet=fichier.filename or None, ok=False, detail="fichier_vide",
        )
        return _page_donnees(request, ("erreur", "Fichier vide ou absent."))

    with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tmp:
        tmp.write(contenu)
        chemin = Path(tmp.name)
    manques = None
    corrections = []
    refus_detail = None
    try:
        res = import_csv.importer(chemin,
                                  max_lignes=import_csv.MAX_LIGNES_CATALOGUE)
        texte = (f"Import réussi : {res['exemplaires']} exemplaire(s) / "
                 f"{res['titres']} titre(s).")
        if res["ignores"]:
            texte += f" {len(res['ignores'])} ligne(s) ignorée(s)."
        # Rangement (§4.b) : un nom d'emplacement local inconnu dans la
        # colonne CSV est créé à la volée, tolérant mais JAMAIS silencieux.
        crees = res.get("emplacements_locaux_crees") or []
        if crees:
            texte += (f" {len(crees)} nouvel(aux) emplacement(s) local(-aux) "
                      f"créé(s) : {', '.join(crees)}.")
        # Catégories de jeu inconnues : créées d'office, et toujours dites.
        # Texte du fichier dans un message échappé par le gabarit.
        texte += _phrase_categories_nouvelles(res.get("categories_nouvelles") or [])
        # Lettres de classement : une case remplie mais non reconnue n'empêche
        # pas la ligne d'entrer, ses lettres seules restent dehors. Tant que
        # les listes de lettres ne sont pas complètes, AUCUNE valeur n'est
        # reconnue : la phrase le dit, pour ne pas affoler.
        refusees = res.get("lettres_refusees") or 0
        if refusees:
            texte += (f" Lettres de classement non reconnues sur {refusees} "
                      "ligne(s) : ces jeux sont importés sans leurs lettres, ce "
                      "qui est normal tant que la classification automatique "
                      "n'est pas en service.")
        # Fichier lu dans l'encodage d'Excel faute d'être de l'UTF-8 : le cas
        # courant passe sans geste, mais ce repli ne se vérifie pas (voir
        # `import_csv.detecter_encodage`). On le dit, avec quoi regarder.
        # Fiche BoardGameGeek : même règle que les lettres, sans l'excuse
        # d'une liste incomplète — une case illisible est une faute de frappe.
        bgg_refusees = res.get("bgg_refusees") or 0
        if bgg_refusees:
            texte += (f" Fiche BoardGameGeek non reconnue sur {bgg_refusees} "
                      "ligne(s) : ces jeux sont importés sans elle. Mettez le "
                      "numéro de la fiche ou l'adresse de sa page.")
        # Boîtes retirées encore dans le tableur, ou code d'une boîte retirée
        # donné à un autre jeu (lot comptoir-6) : rien n'est écrit pour ces
        # lignes, et c'est dit, jamais tu.
        for phrase in import_csv.phrases_retirees(res.get("retirees_ecartees") or []):
            texte += " " + phrase
        for phrase in import_csv.phrases_ephemeres(res.get("ephemeres_ecartees") or []):
            texte += " " + phrase
        if res.get("encodage_repli"):
            texte += (" Ce fichier a été lu comme un CSV enregistré par Excel : "
                      "vérifiez dans le catalogue qu'un nom accentué s'affiche "
                      "correctement.")
        message = ("succes", texte)
        corrections = res.get("corrections_defaites") or []
        # §4.d : lien direct vers la page des manques s'il en reste.
        conn = get_connection()
        try:
            manques = services.compter_exemplaires_sans_emplacement(conn)
        finally:
            conn.close()
    except SystemExit as exc:            # colonnes clés absentes
        message = ("erreur", str(exc))
    except import_csv.CatalogueTropLong as exc:  # refusé avant toute écriture
        message = ("erreur", str(exc))
        refus_detail = "catalogue_trop_long"
    except Exception as exc:             # tout autre souci de lecture
        message = ("erreur", f"Import impossible : {exc}")
    finally:
        try:
            chemin.unlink()
        except OSError:
            pass
    # Journalisé DEPUIS LA ROUTE, jamais depuis `scripts.import_csv.importer`
    # (§5.2) : le même import lancé en ligne de commande n'a aucune raison
    # d'écrire ici, et n'a d'ailleurs pas de requête à interroger. `objet` =
    # le nom du fichier tel que téléversé, seul repère dont dispose le bureau
    # (« c'est le bon fichier qui est passé ? »).
    journal.journaliser(
        request, "admin", "import_csv",
        objet=fichier.filename or None,
        ok=(message[0] == "succes"),
        detail=None if message[0] == "succes" else (refus_detail or message[1]),
    )
    if corrections:
        journal.journaliser(request, "admin", "import_corrections_defaites",
                            objet=str(len(corrections)))
    return _page_donnees(request, message, manques=manques,
                         corrections=corrections)


@router.get("/donnees/export.csv")
def donnees_export_csv(request: Request):
    """Télécharge le catalogue au format CSV (ré-importable)."""
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        entetes, lignes = services.lignes_export_catalogue(conn)
    finally:
        conn.close()
    return Response(
        content=exports.catalogue_csv(entetes, lignes),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="catalogue.csv"'},
    )


@router.get("/donnees/export.xlsx")
def donnees_export_xlsx(request: Request):
    """Télécharge le catalogue au format Excel."""
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        entetes, lignes = services.lignes_export_catalogue(conn)
    finally:
        conn.close()
    return Response(
        content=exports.tableau_xlsx(entetes, lignes, "Catalogue"),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="catalogue.xlsx"'},
    )


# ---------------------------------------------------------------------------
# Sauvegarde & restauration complète (3 bases : prêt, tournois, planning)
#
# Page fusionnée avec le catalogue (voir _page_donnees / admin_donnees.html) :
# pas de page dédiée ici, seulement les actions (téléchargement / import).
# ---------------------------------------------------------------------------
@router.get("/sauvegarde/export")
def sauvegarde_export(request: Request):
    """Télécharge une sauvegarde complète (zip des 3 bases + INFO.txt)."""
    if (garde := _garde(request)):
        return garde
    contenu = sauvegarde.creer_zip_sauvegarde()
    nom = sauvegarde.nom_fichier_zip()
    journal.journaliser(
        request, "admin", "sauvegarde_telechargee", objet=sauvegarde.LIBELLE_EXPORT,
    )
    return Response(
        content=contenu, media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{nom}"'},
    )


@router.get("/sauvegarde/archives/{nom}")
def sauvegarde_archive(request: Request, nom: str):
    """
    Télécharge une archive du dossier des sauvegardes du serveur (EXP-06).

    Le nom reçu n'est jamais ouvert tel quel : `archive_telechargeable` exige
    qu'il respecte le motif d'un nom d'archive ET qu'il figure dans la liste
    réellement lue dans le dossier. Refus (nom inconnu, purgé entre-temps,
    tentative de chemin) : la page « Catalogue et sauvegardes » réaffichée avec
    un message et la liste à jour — le rattrapage est sous les yeux.
    """
    if (garde := _garde(request)):
        return garde
    try:
        chemin = sauvegarde.archive_telechargeable(nom)
    except OSError:
        chemin = None
    if chemin is None:
        return _page_donnees(
            request,
            ("erreur", "Cette archive n'est pas (ou plus) sur le serveur : "
                       "choisissez-en une dans la liste à jour ci-dessous."),
            status_code=404,
        )
    # Le NOM seul (motif vérifié par `archive_telechargeable`), jamais le chemin
    # du dossier des sauvegardes. Un refus ne journalise rien : aucune archive
    # n'est sortie.
    journal.journaliser(
        request, "admin", "sauvegarde_telechargee",
        objet=sauvegarde.LIBELLES_NATURE[sauvegarde.nature_archive(chemin.name)],
        ref=chemin.name,
    )
    return FileResponse(chemin, media_type="application/zip", filename=chemin.name)


@_envoi_admin("/sauvegarde/import")
def sauvegarde_import(request: Request, fichier: UploadFile = File(...),
                      confirmation: str = Form("")):
    """
    Restaure les 3 bases depuis un zip de sauvegarde téléversé.

    Validation stricte (présence des 3 bases + intégrité SQLite) avant toute
    modification ; un filet de sécurité de l'état actuel est conservé
    automatiquement (voir `app.sauvegarde.sauvegarde_de_securite`). Jamais
    d'erreur brute : toujours réaffiché avec un message clair.

    Bornée à la lecture (`sauvegarde.TAILLE_MAX_ARCHIVE`), puis sur la taille
    décompressée à la validation (`sauvegarde.TAILLE_MAX_BASES_DECOMPRESSEES`).

    Sans la case `confirmation=oui` (`_REFUS_CASE_ENVOI`) : refus avant toute
    lecture du fichier — aucune base remplacée, aucun filet écrit, rien de
    journalisé.
    """
    # Déjà gardée AVANT la lecture du corps (`RouteEnvoiAdmin`) ; celle-ci ne
    # coûte rien et tient si la route perdait un jour sa classe.
    if (garde := _garde(request)):
        return garde
    if confirmation != "oui":
        return _page_donnees(request, status_code=400, refus_case="restauration")

    import tempfile
    from pathlib import Path

    try:
        contenu = envois.lire_borne(fichier.file, sauvegarde.TAILLE_MAX_ARCHIVE)
    except envois.EnvoiTropLourd as refus:
        journal.journaliser(
            request, "admin", "sauvegarde_restauree",
            objet=fichier.filename or None, ok=False, detail="fichier_trop_lourd",
        )
        return _page_donnees(request, ("erreur", refus.message), status_code=400)
    if not contenu:
        journal.journaliser(
            request, "admin", "sauvegarde_restauree",
            objet=fichier.filename or None, ok=False, detail="fichier_vide",
        )
        return _page_donnees(request, ("erreur", "Fichier vide ou absent."), status_code=400)

    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
        tmp.write(contenu)
        chemin = Path(tmp.name)
    try:
        # ⚠️ ORDRE VOULU : valider, JOURNALISER, puis seulement remplacer.
        #
        # `restaurer_zip_sauvegarde` valide déjà de son côté ; l'appel explicite
        # ici sert uniquement à séparer les deux moments, pour un coût nul en
        # pratique (un integrity_check sur des fichiers temporaires). Il permet
        # d'écrire la ligne AVANT que les fichiers de base ne soient remplacés :
        # après le remplacement, `journal._qui()` lirait le jeton d'une AUTRE
        # base que celle sur laquelle la requête a été authentifiée, et la
        # ligne dirait donc n'importe quoi. Le fichier journal, lui, n'est pas
        # dans l'archive (docs/conception-journal.md §9) : la ligne survit à la
        # restauration.
        #
        # `ok=True` ici veut dire « archive acceptée », pas « copie terminée » —
        # ce qui suit ne fait plus que copier des fichiers déjà validés.
        sauvegarde.valider_zip_sauvegarde(chemin)
        journal.journaliser(
            request, "admin", "sauvegarde_restauree", objet=fichier.filename or None,
        )
        sauvegarde.restaurer_zip_sauvegarde(chemin)
        message = (
            "succes",
            "Restauration réussie : les 3 bases ont été remplacées par le "
            "contenu de la sauvegarde. L'état précédent a été conservé sur le "
            "serveur : il figure dans « Archives du serveur », sur cette "
            "page, sous « Filet avant restauration ».",
        )
        status_code = 200
    except sauvegarde.ZipInvalide as exc:
        # Refus à la validation : rien n'a été remplacé, la ligne est écrite
        # dans le contexte d'origine, intact.
        journal.journaliser(
            request, "admin", "sauvegarde_restauree",
            objet=fichier.filename or None, ok=False, detail=str(exc),
        )
        message = ("erreur", str(exc))
        status_code = 400
    finally:
        try:
            chemin.unlink()
        except OSError:
            pass

    return _page_donnees(request, message, status_code=status_code)


# ---------------------------------------------------------------------------
# Création d'un jeu
# ---------------------------------------------------------------------------
def _int_ou_none(v: str) -> int | None:
    v = (v or "").strip()
    return int(v) if v.isdigit() else None


def _contexte_creation(valeurs: dict | None = None, erreurs: dict | None = None) -> dict:
    """
    Contexte de l'écran de création : saisie réaffichée après un refus, cases
    des catégories existantes (toutes décochées au premier affichage).
    """
    conn = get_connection()
    try:
        vocabulaire = {c["cle"]: c["nom"] for c in services.lister_categories_jeu(conn)}
    finally:
        conn.close()
    valeurs = valeurs or {}
    return {"titre_page": section_jeux.ENTREES["jeu_nouveau"].libelle,
            "valeurs": valeurs, "erreurs": erreurs or {},
            "cases_categories": categories_jeu.cases_a_cocher(
                vocabulaire, valeurs.get("categories_cochees") or [])}


@router.get("/jeu-nouveau")
def nouveau_formulaire(request: Request):
    """Formulaire de création d'un jeu."""
    if (garde := _garde_bureau(request)):
        return garde
    return templates.TemplateResponse(request, "admin_jeu_nouveau.html",
                                      _contexte_creation())


@router.post("/jeu-nouveau")
def nouveau_creer(
    request: Request,
    nom: str = Form(""),
    type_jeu: str = Form("Jeu"),
    categorie: list[str] = Form(default=[]),
    categorie_ajout: str = Form(""),
    nb_joueurs_min: str = Form(""),
    nb_joueurs_max: str = Form(""),
    duree_min: str = Form(""),
    age_min: str = Form(""),
    editeur: str = Form(""),
    auteur: str = Form(""),
    annee_edition: str = Form(""),
    descriptif: str = Form(""),
):
    """
    Crée le jeu (titre + 1 exemplaire id auto) puis ouvre sa fiche admin.

    Catégories : cases cochées puis champ « Ajouter une catégorie », composés
    comme dans l'éditeur (`categories_jeu.composer`, sans liste actuelle).
    """
    if (garde := _garde_bureau(request)):
        return garde
    if not nom.strip():
        saisie = {"nom": nom, "type_jeu": type_jeu,
                  "categories_cochees": categorie, "categorie_ajout": categorie_ajout,
                  "nb_joueurs_min": nb_joueurs_min, "nb_joueurs_max": nb_joueurs_max,
                  "duree_min": duree_min, "age_min": age_min, "editeur": editeur,
                  "auteur": auteur, "annee_edition": annee_edition,
                  "descriptif": descriptif}
        return templates.TemplateResponse(
            request, "admin_jeu_nouveau.html",
            _contexte_creation(saisie, {"nom": "Le nom est obligatoire."}),
            status_code=400,
        )
    conn = get_connection()
    try:
        res = services.creer_jeu(
            conn, nom,
            type_jeu=type_jeu.strip() or None,
            categorie=categories_jeu.composer([], categorie, categorie_ajout),
            nb_joueurs_min=_int_ou_none(nb_joueurs_min),
            nb_joueurs_max=_int_ou_none(nb_joueurs_max),
            duree_min=_int_ou_none(duree_min),
            age_min=_int_ou_none(age_min),
            editeur=editeur.strip() or None,
            auteur=auteur.strip() or None,
            annee_edition=_int_ou_none(annee_edition),
            descriptif=descriptif.strip() or None,
        )
    finally:
        conn.close()
    journal.journaliser(
        request, "catalogue", "jeu_cree",
        objet=nom.strip(), ref=res["reference_titre"],
    )
    return RedirectResponse(f"/admin/jeu/{res['reference_titre']}", status_code=303)


# ---------------------------------------------------------------------------
# Changement de mot de passe
# ---------------------------------------------------------------------------
@router.get("/motdepasse")
def motdepasse_formulaire(request: Request):
    """Formulaire de changement de mot de passe."""
    if (garde := _garde(request)):
        return garde
    return _rendre_motdepasse(request, None)


# Un message par cause de refus (`SEC-13`) : l'ancien message fusionnait « ancien
# incorrect » et « nouveau invalide », et laissait le bureau deviner lequel.
# Les clés sont aussi les `detail` du journal.
_MESSAGES_MOTDEPASSE = {
    "ancien_incorrect": "Le mot de passe actuel est incorrect. Rien n'a été modifié.",
    "trop_court": ("Le nouveau mot de passe est trop court "
                   f"({admin_auth.LONGUEUR_MIN_MDP} caractères minimum). "
                   "Rien n'a été modifié."),
    "exemple": ("Ce mot de passe est celui de l'exemple publié avec le logiciel : "
                "choisissez-en un autre. Rien n'a été modifié."),
    "confirmation": "La confirmation ne correspond pas au nouveau mot de passe.",
    # Série bureau, lot 1 : les deux mots de passe ne peuvent pas être égaux,
    # sans quoi la connexion ne saurait plus quel niveau ouvrir.
    "identique_bureau": ("Ce mot de passe est celui du bureau : choisissez-en un "
                         "autre pour l'administrateur. Rien n'a été modifié."),
}

# Refus du mot de passe du BUREAU (lot bureau-1), une phrase par motif de
# `admin_auth.motif_refus_mdp_bureau` ; les clés sont aussi les `detail` du
# journal. Les deux premiers motifs disent la même chose que pour l'admin.
_MESSAGES_MOTDEPASSE_BUREAU = {
    "trop_court": ("Le mot de passe du bureau est trop court "
                   f"({admin_auth.LONGUEUR_MIN_MDP} caractères minimum). "
                   "Rien n'a été modifié."),
    "exemple": _MESSAGES_MOTDEPASSE["exemple"],
    "identique_admin": ("Ce mot de passe est celui de l'administrateur : "
                        "choisissez-en un autre pour le bureau. Rien n'a été modifié."),
    "confirmation": ("La confirmation ne correspond pas au nouveau mot de passe "
                     "du bureau. Rien n'a été modifié."),
}

# La révocation, dite dans chaque message de succès du mot de passe du bureau.
_RECONNEXION_BUREAU = ("Les appareils connectés avec l'ancien mot de passe "
                       "devront se reconnecter.")


def _rendre_motdepasse(request: Request, message):
    conn = get_connection()
    try:
        bureau_defini = admin_auth.bureau_configure(conn)
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "admin_motdepasse.html",
        {"message": message, "longueur_min": admin_auth.LONGUEUR_MIN_MDP,
         "bureau_defini": bureau_defini},
    )


@router.post("/motdepasse")
def motdepasse_changer(
    request: Request,
    ancien: str = Form(""),
    nouveau: str = Form(""),
    confirmation: str = Form(""),
):
    """Change le mot de passe admin après vérification de l'ancien."""
    if (garde := _garde(request)):
        return garde
    if nouveau != confirmation:
        detail = "confirmation"
    else:
        conn = get_connection()
        try:
            detail = admin_auth.changer_mot_de_passe(conn, ancien, nouveau)
        finally:
            conn.close()
    message = (("succes", "Mot de passe modifié.") if detail is None else
               ("erreur", _MESSAGES_MOTDEPASSE[detail]))
    # Aucun `objet` : il n'y a rien à dire de plus que « le mot de passe a
    # changé ». Ni l'ancien, ni le nouveau, ni leur empreinte n'ont à figurer
    # ici (§8) — seul le fait, et son horodatage, sont l'information.
    journal.journaliser(
        request, "admin", "motdepasse_change",
        ok=(detail is None), detail=detail,
    )
    return _rendre_motdepasse(request, message)


@router.post("/motdepasse/bureau")
def motdepasse_bureau_definir(
    request: Request,
    nouveau_bureau: str = Form(""),
    confirmation_bureau: str = Form(""),
):
    """
    Pose ou remplace le mot de passe du bureau (lot bureau-1). L'ancien n'est
    pas demandé : c'est l'admin, déjà connecté, qui le pose. Toutes les
    sessions bureau sont fermées dans la même transaction.
    """
    if (garde := _garde(request)):
        return garde
    if nouveau_bureau != confirmation_bureau:
        detail = "confirmation"
    else:
        conn = get_connection()
        try:
            detail = admin_auth.definir_mot_de_passe_bureau(conn, nouveau_bureau)
        finally:
            conn.close()
    message = (("succes", "Mot de passe du bureau enregistré. " + _RECONNEXION_BUREAU)
               if detail is None else
               ("erreur", _MESSAGES_MOTDEPASSE_BUREAU[detail]))
    # Même règle que `motdepasse_change` : ni mot de passe ni empreinte.
    journal.journaliser(
        request, "admin", "motdepasse_bureau_change",
        ok=(detail is None), detail=detail,
    )
    return _rendre_motdepasse(request, message)


# Case non cochée sur la page de confirmation du retrait : rien n'est écrit.
MESSAGE_RETRAIT_BUREAU_NON_CONFIRME = ("Cochez la case pour confirmer : le mot "
                                       "de passe du bureau n'a pas été retiré.")


def _confirmer_retrait_bureau(request: Request, erreur: str | None = None):
    """
    Page de confirmation du retrait du mot de passe du bureau, sur le patron
    de la réinitialisation du jeton (une page, pas de `confirm()`). L'afficher
    n'écrit rien et ne se journalise pas.
    """
    return templates.TemplateResponse(
        request, "admin_motdepasse_bureau_retirer.html", {"erreur": erreur},
    )


@router.get("/motdepasse/bureau/retirer")
def motdepasse_bureau_retirer_confirmer(request: Request):
    """« Retirer le mot de passe du bureau » : la confirmation. Rien n'est écrit."""
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        defini = admin_auth.bureau_configure(conn)
    finally:
        conn.close()
    if not defini:
        # Rien à retirer (onglet resté ouvert, double clic) : l'écran du mot
        # de passe dit l'état réel.
        return RedirectResponse("/admin/motdepasse", status_code=303)
    return _confirmer_retrait_bureau(request)


@router.post("/motdepasse/bureau/retirer")
def motdepasse_bureau_retirer(request: Request, confirmation: str = Form("")):
    """
    Retire le mot de passe du bureau : la connexion bureau se ferme et toutes
    les sessions bureau sont supprimées, dans la même transaction. Exige
    `confirmation=oui` ; sans elle, la page de confirmation revient.
    """
    if (garde := _garde(request)):
        return garde
    if confirmation != "oui":
        return _confirmer_retrait_bureau(request, MESSAGE_RETRAIT_BUREAU_NON_CONFIRME)
    conn = get_connection()
    try:
        admin_auth.retirer_mot_de_passe_bureau(conn)
    finally:
        conn.close()
    journal.journaliser(request, "admin", "motdepasse_bureau_retire")
    return _rendre_motdepasse(request, (
        "succes", "Mot de passe du bureau retiré : la connexion bureau est fermée. "
                  + _RECONNEXION_BUREAU))


# ---------------------------------------------------------------------------
# Jeton bénévole : lien d'activation, réinitialisation, partage
# ---------------------------------------------------------------------------
@router.get("/jeton")
def jeton_page(request: Request):
    """Écran « Accès bénévole » (voir `_page_jeton`)."""
    if (garde := _garde_bureau(request)):
        return garde
    return _page_jeton(request)


def _page_jeton(request: Request, message: tuple | None = None):
    """
    Affiche le lien d'activation bénévole, les options de partage et la LISTE
    DES APPAREILS qui ont utilisé ce lien (docs/conception-journal.md §6.2).

    La liste vit ici plutôt que sur une page à elle : cette page porte déjà le
    lien, son échéance et l'accès à la réinitialisation (un lien vers sa page
    de confirmation, lot admin-3) — la liste de ceux qui s'en sont servis y
    est à sa place.

    « Actif » se calcule à la lecture, à partir de deux sources qui n'ont rien
    à voir l'une avec l'autre : l'empreinte du jeton EN VIGUEUR (une rotation
    périme d'un coup tous les appareils bénévoles) et le dictionnaire des
    sessions admin EN MÉMOIRE (un redémarrage ferme tous les postes
    d'administration). Voir `services.lister_appareils`.

    La colonne « Dernière activité » vient d'une TROISIÈME source, le fichier
    journal — pas d'une colonne de base (§6.2) : aucune écriture n'est ajoutée
    au chemin des requêtes pour la produire.

    Réutilisée par la prolongation, qui réaffiche l'écran avec son `message`
    (("succes" | "erreur", texte)). La garde d'administration reste dans chaque
    route appelante.

    VUE DU BUREAU (lot bureau-2, arbitrage 8 de la série) : le lien
    d'activation, ses boutons de partage, l'échéance et « Prolonger » ; ni la
    liste des appareils (ni calculée, ni lue dans le journal), ni les
    libellés, ni la réinitialisation — leurs routes refusent le bureau. Le
    lien contient le jeton : il n'est rendu QUE dans cette page, comme pour
    l'administrateur, jamais journalisé ni mis dans une adresse.
    """
    vue_bureau = not admin_auth.admin_connecte(request)
    conn = get_connection()
    try:
        jeton = auth.jeton_actuel(conn)
        expire_iso = auth.expiration_jeton(conn)
        expire_depasse = auth.jeton_expire(conn)
        registre = None if vue_bureau else services.lister_appareils(
            conn,
            services.empreinte_jeton(jeton),
            admin_auth.appareils_admin_ouverts(),
            admin_auth.appareils_bureau_ouverts(conn),
        )
        # Lu sur la connexion déjà ouverte : le message de partage nomme
        # l'association, et ce nom se règle depuis /admin/identite.
        nom_asso = services.lire_nom_association(conn)
    finally:
        conn.close()

    # Fenêtre PLUS LARGE que celle de l'écran /admin/journal (200) : ici on ne
    # lit pas une page, on cherche la récence de chaque appareil, et une
    # journée d'événement produit beaucoup de lignes sur peu d'appareils.
    if registre is not None:
        activite = journal.derniere_activite_par_appareil(
            journal.chemin_journal(), LIGNES_DERNIERE_ACTIVITE
        )
        for appareil in registre["actifs"] + registre["perimes"]:
            appareil["derniere_activite"] = activite.get(appareil["appareil"])

    expire_local = services.format_local(expire_iso) if expire_iso else None
    lien, partage = None, {}
    if jeton:
        lien = f"{_base_url(request)}/acces?jeton={jeton}"
        texte_partage = f"Accès bénévole — {nom_asso} : {lien}"
        partage = {
            "whatsapp": "https://wa.me/?text=" + quote(texte_partage),
            "mail": ("mailto:?subject=" + quote("Accès bénévole — prêt de jeux")
                     + "&body=" + quote(texte_partage)),
            "sms": "sms:?&body=" + quote(texte_partage),
            # Discord n'a pas de lien de partage pré-rempli : on copie le message
            # (le gabarit fournit un bouton « copier pour Discord »).
            "message": texte_partage,
        }
    return templates.TemplateResponse(
        request, "admin_jeton.html",
        {"jeton": jeton, "lien": lien, "partage": partage,
         "expire_local": expire_local, "expire_depasse": expire_depasse,
         "expire_bientot": auth.echeance_proche(expire_iso),
         "defaut_jours": auth.DUREE_DEFAUT_JOURS, "registre": registre,
         "message": message, "vue_bureau": vue_bureau},
    )


@router.post("/jeton/appareil/{appareil}/libelle")
def jeton_appareil_libelle(request: Request, appareil: str, libelle: str = Form("")):
    """
    Pose (ou efface) le libellé libre d'un appareil — arbitrage 7 de
    docs/conception-journal.md.

    C'est ce qui transforme `3F1A9C` en information exploitable, sans que
    l'application ne déduise jamais rien elle-même. C'est aussi une porte
    d'entrée à donnée personnelle (liste dans CLAUDE.md, « Règles métier ») : la consigne
    « désigner un poste, jamais une personne » est affichée sous les champs,
    pas seulement dans le wiki.

    Un identifiant inconnu ne provoque rien (l'UPDATE ne touche aucune ligne)
    et ramène à la page — jamais d'erreur brute.
    """
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        services.renommer_appareil(conn, appareil, libelle)
    finally:
        conn.close()
    return RedirectResponse("/admin/jeton", status_code=303)


# ---------------------------------------------------------------------------
# Supervision légère (lecture seule) : bases, disque, sauvegarde, jeton, version
# ---------------------------------------------------------------------------
@router.get("/supervision")
def supervision_page(request: Request):
    """
    Page de supervision en LECTURE SEULE : permet à un bureau non technicien de
    vérifier en quelques secondes, le jour de l'événement, que tout va bien
    (3 bases présentes, espace disque, dernière sauvegarde, jeton bénévole,
    version déployée). Aucune action d'écriture sur cette page.
    """
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        etat = supervision.etat_supervision(conn)
    finally:
        conn.close()
    return templates.TemplateResponse(request, "admin_supervision.html", {"etat": etat})


# ---------------------------------------------------------------------------
# Aide en ligne de l'ADMINISTRATEUR
#
# Page STATIQUE (aucune donnée à calculer) mais placée derrière la garde admin
# comme le reste de l'espace : elle décrit des actions qui n'ont de sens que
# pour qui y a accès, et évite d'exposer publiquement la cartographie des
# écrans d'administration. Accès non authentifié => redirection vers /admin
# (motif `_garde`), pas un 403.
# ---------------------------------------------------------------------------
@router.get("/aide")
def aide_admin(request: Request):
    """Mode d'emploi administrateur, organisé par moment de la vie de l'événement."""
    if (garde := _garde_bureau(request)):
        return garde
    return templates.TemplateResponse(
        request, "admin_aide.html",
        {"titre_page": admin_menu.ENTREES["aide"].libelle})


# ---------------------------------------------------------------------------
# Journal d'activité (lecture seule) — docs/conception-journal.md §6.1.
#
# Lit UNIQUEMENT la fenêtre des LIMITE_JOURNAL dernières lignes (jamais tout
# le fichier), puis filtre EN PYTHON dans cette fenêtre : les menus déroulants
# ne proposent que les valeurs RÉELLEMENT présentes dans la fenêtre courante
# (motif de l'ancien menu des catégories du catalogue), pas le vocabulaire fermé entier —
# un menu « action » à 40 entrées serait plus gênant qu'utile. Une recherche
# plus profonde dans l'historique reste possible via `scripts/journal.py` ou
# un `grep`/`jq` direct sur le fichier, documenté à l'écran.
# ---------------------------------------------------------------------------
LIMITE_JOURNAL = 200

# Fenêtre lue pour la colonne « Dernière activité » de /admin/jeton (§6.2).
# Volontairement plus large que l'écran ci-dessus : on n'y lit pas une page,
# on y cherche la dernière trace de chaque appareil, et une journée
# d'événement produit beaucoup de lignes pour une poignée de téléphones. Un
# appareil silencieux depuis plus longtemps que cette fenêtre affiche « — »
# (et surtout pas « jamais », qui serait faux).
LIGNES_DERNIERE_ACTIVITE = 500


def _lignes_journal(chemin: Path) -> list[dict]:
    """
    Lit la fenêtre courante du journal. Une ligne illisible (rotation en
    cours d'écriture, fichier tronqué) est ignorée EN SILENCE, jamais
    affichée comme une erreur.
    """
    lignes = []
    for texte in journal.lire_dernieres_lignes(chemin, LIMITE_JOURNAL):
        try:
            lignes.append(json.loads(texte))
        except ValueError:
            continue
    return lignes


def _puces_filtres_journal(module, qui, action, appareil, q, debut, fin):
    """Puces de filtres actifs, patron exact de `routes/catalogue.py::_puces_filtres`."""
    from urllib.parse import urlencode

    tous = {"module": module, "qui": qui, "action": action, "appareil": appareil,
            "q": q, "debut": debut, "fin": fin}

    def _url_sans(cle):
        params = {k: v for k, v in tous.items() if v not in (None, "") and k != cle}
        requete = urlencode(params)
        return "/admin/journal?" + requete if requete else "/admin/journal"

    libelles = {
        "module": lambda v: f"module : {v}",
        "qui": lambda v: f"qui : {v}",
        "action": lambda v: f"action : {v}",
        "appareil": lambda v: f"appareil : {v}",
        "q": lambda v: f"« {v} »",
        "debut": lambda v: f"depuis {v}",
        "fin": lambda v: f"jusqu'à {v}",
    }
    return [
        {"label": libelles[cle](valeur), "url": _url_sans(cle)}
        for cle, valeur in tous.items() if valeur
    ]


@router.get("/journal")
def journal_page(
    request: Request,
    module: str | None = None, qui: str | None = None, action: str | None = None,
    appareil: str | None = None, q: str | None = None,
    debut: str | None = None, fin: str | None = None,
):
    """
    Écran de lecture du journal d'activité. Fichier absent ou vide -> message
    clair (« Aucune activité enregistrée pour l'instant. »), jamais une erreur
    — au lot B, c'est d'ailleurs le cas courant tant que le lot C (points
    d'appel métier) n'est pas livré.
    """
    if (garde := _garde(request)):
        return garde

    chemin = journal.chemin_journal()
    fichier_absent = not chemin.exists() or chemin.stat().st_size == 0
    toutes = _lignes_journal(chemin)

    q_n = (q or "").strip() or None
    module_n = (module or "").strip() or None
    qui_n = (qui or "").strip() or None
    action_n = (action or "").strip() or None
    appareil_n = (appareil or "").strip() or None
    debut_n = (debut or "").strip() or None
    fin_n = (fin or "").strip() or None

    def _correspond(ligne: dict) -> bool:
        if module_n and ligne.get("module") != module_n:
            return False
        if qui_n and ligne.get("qui") != qui_n:
            return False
        if action_n and ligne.get("action") != action_n:
            return False
        if appareil_n and ligne.get("appareil") != appareil_n:
            return False
        if q_n and q_n.lower() not in (ligne.get("objet") or "").lower():
            return False
        t = ligne.get("t") or ""
        # Comparaison sur le préfixe 'AAAA-MM-JJTHH:MM' (§3.1 : le décalage
        # local reste triable lexicalement tant qu'il ne change pas au fil du
        # filtre — sans conséquence pour la fenêtre d'un week-end).
        if debut_n and t[:16] < debut_n:
            return False
        if fin_n and t[:16] > fin_n:
            return False
        return True

    # Plus récent d'abord à l'écran.
    lignes = [l for l in reversed(toutes) if _correspond(l)]

    modules_presents = sorted({l.get("module") for l in toutes if l.get("module")})
    quis_presents = sorted({l.get("qui") for l in toutes if l.get("qui")})
    actions_presentes = sorted({l.get("action") for l in toutes if l.get("action")})
    appareils_presents = sorted({l.get("appareil") for l in toutes if l.get("appareil")})

    chips = _puces_filtres_journal(module_n, qui_n, action_n, appareil_n, q_n, debut_n, fin_n)

    return templates.TemplateResponse(
        request, "admin_journal.html",
        {
            "lignes": lignes, "fichier_absent": fichier_absent,
            "nb_lues": len(toutes), "limite": LIMITE_JOURNAL,
            "modules": modules_presents, "quis": quis_presents,
            "actions": actions_presentes, "appareils": appareils_presents,
            "module": module_n, "qui": qui_n, "action": action_n, "appareil": appareil_n,
            "q": q_n, "debut": debut_n, "fin": fin_n,
            "chips": chips, "filtres_actifs": bool(chips),
        },
    )


@router.get("/journal/telecharger")
def journal_telecharger(request: Request):
    """Télécharge le fichier journal brut (JSON Lines), tel quel."""
    if (garde := _garde(request)):
        return garde
    chemin = journal.chemin_journal()
    if not chemin.exists() or chemin.stat().st_size == 0:
        return RedirectResponse("/admin/journal", status_code=303)
    return Response(
        content=chemin.read_bytes(),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="journal.log"'},
    )


def _page_identite(request: Request, saisies: dict, message, status_code: int = 200):
    """
    Rendu commun aux deux points d'entrée de « Identité de l'association ».

    `saisies` porte les cinq valeurs STOCKÉES (ou celles que le bureau vient
    de taper), et non les valeurs effectivement affichées par le site : un champ
    ne doit JAMAIS être prérempli avec son repli. La page /admin/ecran-salle a
    déjà payé cette erreur — son champ « Titre » prérempli avec la valeur par
    défaut se figeait en réglage explicite au premier enregistrement, après quoi
    plus rien ne pouvait le remplacer (voir `live.titre_ecran`). Ici, un champ
    vide veut dire « je n'ai rien réglé, prends le repli », et il doit continuer
    à le vouloir dire — pour le nom comme pour l'URL du dépôt.

    `status_code` vaut 400 quand un champ a été refusé : la page est alors
    RÉAFFICHÉE AVEC TOUT CE QUI A ÉTÉ TAPÉ, y compris dans les champs valides.
    Un refus ne doit jamais faire retaper le reste du formulaire.

    La COULEUR suit exactement la même règle que les autres : le champ montre
    ce qui est réglé, et reste vide tant que rien ne l'est. Ce que la pastille
    de couleur affiche à côté, en revanche, est la couleur EFFECTIVE (thème par
    défaut compris) : un `<input type="color">` ne peut pas être vide, il vaut
    #000000 quand on ne lui donne rien — ce qui ferait croire au bureau que son
    site est noir. La pastille n'est pas postée (elle n'a pas d'attribut
    `name`) : c'est le champ texte qui fait foi.

    LE LOGO N'EST PAS DANS `saisies`, ET IL NE PEUT PAS Y ÊTRE : aucun
    navigateur ne laisse préremplir un champ de fichier (ce serait un moyen de
    faire téléverser un fichier à l'insu de son propriétaire). Ce que la page
    montre du logo n'est donc pas une saisie conservée mais un ÉTAT — « un logo
    est déposé » ou non — relu ici à chaque rendu. Conséquence assumée, écrite
    dans le gabarit : après un refus, le fichier est à resélectionner, alors
    que les quatre champs texte, eux, sont conservés.
    """
    from app.config import DEPOT_URL, NOM_ASSOCIATION

    # Avertir sans bloquer (lot-12-pré-production, ACC-02) : une couleur trop
    # pâle pour se lire en texte sur fond clair est acceptée telle quelle, et
    # le site en emploie une version assombrie là où elle sert de texte. Le
    # bureau doit pouvoir le constater ici plutôt que de le découvrir sur
    # l'écran de prêt. Rien quand la saisie est refusée : il n'y a alors pas
    # de couleur dont parler.
    couleur_valide = services.normaliser_couleur_association(
        saisies.get("couleur") or "")
    couleur_lisible = None
    if couleur_valide:
        lisible = services.nuances_theme(couleur_valide)["lisible"]
        if lisible != couleur_valide:
            couleur_lisible = lisible

    # Couleurs tirées du logo déposé (voir `logo.couleurs_du_logo`), avec ce
    # qu'en ferait le site : texte du bandeau, et version foncée là où elle
    # sert de texte. Le bureau choisit ainsi en voyant le résultat, pas un
    # code hexadécimal. Relu à chaque rendu : la page qui suit un dépôt de
    # logo propose donc déjà ses couleurs.
    suggestions_couleur = []
    for suggeree in logo.couleurs_du_logo():
        nuances = services.nuances_theme(suggeree)
        suggestions_couleur.append({
            "couleur": suggeree,
            "texte": nuances["texte"],
            "lisible": (nuances["lisible"]
                        if nuances["lisible"] != suggeree else None),
        })

    return templates.TemplateResponse(
        request, "admin_identite.html",
        {"titre_page": admin_menu.ENTREES["identite"].libelle,
         "logo_regle": logo.logo_regle(),
         "logo_taille_max_mo": logo.TAILLE_MAX_OCTETS // (1024 * 1024),
         "logo_dimension_max": logo.DIMENSION_MAX,
         "nom_association_saisi": saisies.get("nom"),
         "presentation_saisie": saisies.get("presentation"),
         "contact_saisi": saisies.get("contact"),
         "depot_url_saisi": saisies.get("depot_url"),
         "couleur_saisie": saisies.get("couleur"),
         "couleur_effective": (saisies.get("couleur")
                               or services.COULEUR_ASSOCIATION_DEFAUT),
         "couleur_par_defaut": services.COULEUR_ASSOCIATION_DEFAUT,
         "couleur_lisible": couleur_lisible,
         "bgg_lien_public": bool(saisies.get("bgg_lien_public")),
         "bgg_images_publiques": bool(saisies.get("bgg_images_publiques")),
         "suggestions_couleur": suggestions_couleur,
         "nom_par_defaut": NOM_ASSOCIATION,
         "depot_par_defaut": DEPOT_URL,
         "longueur_max": services.LONGUEUR_NOM_ASSOCIATION,
         "longueur_presentation": services.LONGUEUR_PRESENTATION_ASSOCIATION,
         "longueur_contact": services.LONGUEUR_CONTACT_ASSOCIATION,
         "longueur_depot": services.LONGUEUR_DEPOT_ASSOCIATION,
         "message": message},
        status_code=status_code,
    )


@router.get("/identite")
def identite_formulaire(request: Request):
    """
    « Identité de l'association » : qui utilise cette application.

    Écran SÉPARÉ de « Gestion de l'événement », et c'est délibéré : le nom de
    l'association se règle une fois à l'installation, celui de l'événement
    change à chaque édition. Les mêler ferait relire chaque année un réglage
    qui n'a aucune raison de bouger.

    Six réglages, tous ÉDITORIAUX : le nom, le texte de présentation et
    l'adresse de contact de la page « À propos », l'URL du dépôt du code
    source, la COULEUR de thème, et le LOGO. Les cinq premiers sont du texte et
    vivent en base (table `parametres`) ; le logo est un fichier et vit dans
    `data/` — voir `app/logo.py`, qui porte à lui seul tout ce qu'un envoi de
    fichier exige.
    """
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        saisies = {
            "nom": services.lire_parametre(conn, services.CLE_ASSOCIATION_NOM),
            "presentation": services.lire_parametre(
                conn, services.CLE_ASSOCIATION_PRESENTATION),
            "contact": services.lire_parametre(
                conn, services.CLE_ASSOCIATION_CONTACT),
            "depot_url": services.lire_parametre(
                conn, services.CLE_ASSOCIATION_DEPOT),
            "couleur": services.lire_couleur_association(conn),
            "bgg_lien_public": services.lire_bgg_lien_public(conn),
            "bgg_images_publiques": services.lire_bgg_images_publiques(conn),
        }
    finally:
        conn.close()
    return _page_identite(request, saisies, None)


@_envoi_admin("/identite")
def identite_enregistrer(
    request: Request,
    nom_association: str = Form(""),
    presentation: str = Form(""),
    contact: str = Form(""),
    depot_url: str = Form(""),
    couleur: str = Form(""),
    bgg_lien_public: str = Form(""),
    bgg_images_publiques: str = Form(""),
    logo_fichier: UploadFile | None = File(None),
):
    """
    Enregistre (ou efface si vide) les six réglages d'identité.

    Le nom et la présentation sont en saisie libre, simplement normalisés et
    bornés : ces deux champs ne peuvent donc JAMAIS mettre le formulaire en
    échec. Les TROIS AUTRES, si — et c'est une mesure de sécurité, pas une
    exigence de forme : l'URL du dépôt atterrit dans un `href`, l'adresse de
    contact dans un `mailto:`, et la couleur dans un `<style>` en ligne. Un
    `javascript:` saisi ici deviendrait sinon un script exécuté chez chaque
    visiteur de la page « À propos », et une couleur de forme libre une porte
    d'entrée dans la feuille de style de toutes les pages.

    Un refus n'enregistre RIEN — même patron que la date invalide de
    /admin/evenement, qui refuse aussi le nom plutôt que de l'enregistrer en
    silence et de laisser croire que tout est passé — et réaffiche le
    formulaire avec TOUT ce qui a été tapé : le bureau corrige le champ fautif,
    il ne retape pas les trois autres.

    Vidé, chaque champ efface sa clé : le nom et l'URL du dépôt retombent sur
    leur repli (`.env`, puis le littéral d'app/config.py), la couleur revient au
    thème par défaut (plus rien n'est injecté dans les pages), la présentation
    et le contact font disparaître leur section de la page « À propos ».

    Chaque clé n'est journalisée que si elle CHANGE réellement, comme sur
    /admin/evenement : sans cela, réenregistrer la page sans rien toucher
    produirait quatre lignes affirmant des modifications qui n'ont pas eu lieu.

    LE LOGO SUIT LE MÊME PATRON, avec deux particularités :

    - Le formulaire est passé en `multipart/form-data`. Les quatre champs
      texte continuent de fonctionner exactement comme avant, y compris quand
      aucun fichier n'est joint : un champ de fichier vide arrive sous la forme
      d'un `UploadFile` de nom vide, traité ici comme « rien à faire ».
    - Le fichier est CONTRÔLÉ avant toute écriture, et son refus rejoint ceux
      des deux champs d'URL : un seul refus, quel qu'il soit, n'enregistre
      RIEN — ni le logo, ni les quatre valeurs texte. Le contrôle lui-même
      vit dans `app/logo.py` ; la route ne fait que le déclencher et traduire
      son refus en message.

    Le retour au logo LudoteX a sa PROPRE route (`/admin/identite/logo/
    retirer`) et son propre formulaire : un bouton qui supprime des fichiers
    n'a pas à partager son envoi avec quatre champs texte, où il faudrait
    ensuite arbitrer entre « retirer » et « déposer » cochés en même temps.
    Deux gestes distincts, deux actions distinctes.
    """
    # Déjà gardée AVANT la lecture du corps (`RouteEnvoiAdmin`) ; celle-ci ne
    # coûte rien et tient si la route perdait un jour sa classe.
    if (garde := _garde(request)):
        return garde

    saisie_nom = " ".join(nom_association.split())[:services.LONGUEUR_NOM_ASSOCIATION]
    # Multi-ligne : on uniformise les fins de ligne (un navigateur poste du
    # CRLF) et on rogne les blancs de bord, sans toucher aux lignes vides
    # INTÉRIEURES — ce sont elles qui séparent les paragraphes.
    saisie_presentation = (
        presentation.replace("\r\n", "\n").replace("\r", "\n").strip()
        [:services.LONGUEUR_PRESENTATION_ASSOCIATION]
    )
    saisie_contact = services.normaliser_contact_association(contact)
    saisie_depot = services.normaliser_depot_url(depot_url)
    saisie_couleur = services.normaliser_couleur_association(couleur)
    # Case à cocher : un navigateur n'envoie rien quand elle est décochée.
    saisie_bgg_public = bool(bgg_lien_public.strip())
    saisie_images_publiques = bool(bgg_images_publiques.strip())

    # Une saisie non vide qui ressort normalisée à None a été REFUSÉE ; une
    # saisie vide, elle, veut simplement dire « efface ».
    refus = []
    if contact.strip() and saisie_contact is None:
        refus.append(("association_contact_modifie", "contact_invalide",
                      "Adresse de contact invalide (attendu : une adresse "
                      "e-mail, par exemple contact@mon-asso.fr)."))
    if depot_url.strip() and saisie_depot is None:
        refus.append(("association_depot_modifie", "url_invalide",
                      "Adresse du dépôt invalide (elle doit commencer par "
                      "http:// ou https://)."))
    if couleur.strip() and saisie_couleur is None:
        refus.append(("association_couleur_modifiee", "couleur_invalide",
                      "Couleur invalide (attendu : un code de six caractères "
                      "précédé d'un dièse, par exemple #2a2724)."))
    # Le fichier, s'il y en a un. `filename` vide = champ laissé vide par le
    # navigateur : ce n'est pas un envoi, et surtout pas un refus.
    contenu_logo = None
    if logo_fichier is not None and (logo_fichier.filename or "").strip():
        try:
            # Borne de taille D'ABORD, avant que quoi que ce soit ne soit
            # décodé (voir app/logo.py::lire_borne), puis tous les autres
            # contrôles. Aucun de ces appels n'écrit quoi que ce soit.
            contenu_logo = logo.lire_borne(logo_fichier.file)
            logo.controler(contenu_logo)
        except logo.LogoRefuse as refuse:
            refus.append(("association_logo_modifie", refuse.detail, refuse.message))
            contenu_logo = None

    if refus:
        for action, detail, _ in refus:
            journal.journaliser(request, "admin", action, ok=False, detail=detail)
        return _page_identite(
            request,
            # Ce qui a été TAPÉ, pas ce qui a été retenu : rien ne se perd.
            # (Le fichier, lui, est à resélectionner — voir _page_identite.)
            {"nom": saisie_nom or None,
             "presentation": saisie_presentation or None,
             "contact": contact.strip() or None,
             "depot_url": depot_url.strip() or None,
             "couleur": couleur.strip() or None,
             "bgg_lien_public": saisie_bgg_public,
             "bgg_images_publiques": saisie_images_publiques},
            ("erreur", " ".join(m for _, _, m in refus)),
            status_code=400,
        )

    conn = get_connection()
    try:
        # Lus AVANT écriture : servent uniquement à savoir ce qui a changé.
        nom_precedent = services.lire_parametre(conn, services.CLE_ASSOCIATION_NOM)
        presentation_precedente = services.lire_parametre(
            conn, services.CLE_ASSOCIATION_PRESENTATION)
        contact_precedent = services.lire_parametre(
            conn, services.CLE_ASSOCIATION_CONTACT)
        depot_precedent = services.lire_parametre(conn, services.CLE_ASSOCIATION_DEPOT)
        couleur_precedente = services.lire_couleur_association(conn)
        bgg_public_precedent = services.lire_bgg_lien_public(conn)
        services.ecrire_bgg_lien_public(conn, saisie_bgg_public)
        images_publiques_precedent = services.lire_bgg_images_publiques(conn)
        services.ecrire_bgg_images_publiques(conn, saisie_images_publiques)
        services.ecrire_parametre(
            conn, services.CLE_ASSOCIATION_NOM, saisie_nom or None)
        services.ecrire_parametre(
            conn, services.CLE_ASSOCIATION_PRESENTATION, saisie_presentation or None)
        services.ecrire_parametre(
            conn, services.CLE_ASSOCIATION_CONTACT, saisie_contact)
        services.ecrire_parametre(
            conn, services.CLE_ASSOCIATION_DEPOT, saisie_depot)
        services.ecrire_parametre(
            conn, services.CLE_ASSOCIATION_COULEUR, saisie_couleur)
    finally:
        conn.close()

    # Le nom d'une association n'est pas une donnée personnelle : il part tel
    # quel en `objet` (le journal le tronque à 120 caractères, il est borné à 80).
    if (saisie_nom or None) != nom_precedent:
        journal.journaliser(
            request, "admin", "association_nom_modifie", objet=saisie_nom or "effacé",
        )
    # La présentation et le contact, EUX, ne partent pas en clair : une adresse
    # e-mail est une donnée personnelle dès qu'elle désigne quelqu'un, et le
    # journal est conçu pour n'en contenir aucune. Voir app/journal.py.
    if (saisie_presentation or None) != presentation_precedente:
        journal.journaliser(
            request, "admin", "association_presentation_modifiee",
            objet="renseignée" if saisie_presentation else "effacée",
        )
    if saisie_contact != contact_precedent:
        journal.journaliser(
            request, "admin", "association_contact_modifie",
            objet="renseigné" if saisie_contact else "effacé",
        )
    if saisie_depot != depot_precedent:
        journal.journaliser(
            request, "admin", "association_depot_modifie",
            objet=saisie_depot or "effacée",
        )
    # Un code hexadécimal ne désigne personne : il part tel quel en `objet`.
    if saisie_couleur != couleur_precedente:
        journal.journaliser(
            request, "admin", "association_couleur_modifiee",
            objet=saisie_couleur or "effacée",
        )

    if saisie_bgg_public != bgg_public_precedent:
        journal.journaliser(
            request, "admin", "bgg_lien_public_modifie",
            objet="affiché" if saisie_bgg_public else "masqué",
        )
    if saisie_images_publiques != images_publiques_precedent:
        journal.journaliser(
            request, "admin", "bgg_images_publiques_modifie",
            objet="affichées" if saisie_images_publiques else "masquées",
        )

    # Écrit APRÈS les quatre valeurs texte, et seulement si aucun refus n'a
    # eu lieu plus haut : à ce point, le fichier a déjà passé tous les
    # contrôles, il ne reste que l'écriture (atomique, voir app/logo.py).
    if contenu_logo is not None:
        logo.enregistrer(contenu_logo)
        # `objet` ne porte PAS le nom du fichier téléversé : il vient du poste
        # de la personne qui dépose et peut contenir n'importe quoi, y compris
        # un prénom. Le journal dit qu'un logo a été déposé, pas lequel.
        journal.journaliser(request, "admin", "association_logo_modifie",
                            objet="déposé")

    partie_nom = ("Nom enregistré." if saisie_nom
                  else "Nom effacé — le nom par défaut est de nouveau affiché.")
    partie_presentation = (
        "Présentation enregistrée." if saisie_presentation
        else "Présentation effacée — la section « L'association » n'apparaît plus.")
    partie_contact = (
        "Contact enregistré." if saisie_contact
        else "Contact effacé — la section « Contact » n'apparaît plus.")
    partie_depot = (
        "Adresse du dépôt enregistrée." if saisie_depot
        else "Adresse du dépôt effacée — l'adresse par défaut est de nouveau utilisée.")
    partie_couleur = (
        "Couleur enregistrée." if saisie_couleur
        else "Couleur effacée — le thème par défaut est de nouveau appliqué.")
    partie_logo = " Logo déposé." if contenu_logo is not None else ""
    partie_bgg = (" Lien BoardGameGeek affiché sur les fiches publiques."
                  if saisie_bgg_public else
                  " Lien BoardGameGeek retiré des fiches publiques."
                  if bgg_public_precedent else "")
    partie_images = (" Image de la boîte affichée sur les fiches publiques."
                     if saisie_images_publiques else
                     " Image de la boîte retirée des fiches publiques."
                     if images_publiques_precedent else "")
    return _page_identite(
        request,
        {"nom": saisie_nom or None,
         "presentation": saisie_presentation or None,
         "contact": saisie_contact,
         "depot_url": saisie_depot,
         "couleur": saisie_couleur,
         "bgg_lien_public": saisie_bgg_public,
         "bgg_images_publiques": saisie_images_publiques},
        ("succes", f"{partie_nom} {partie_presentation} "
                   f"{partie_contact} {partie_depot} {partie_couleur}"
                   f"{partie_logo}{partie_bgg}{partie_images}"),
    )


@router.post("/identite/logo/retirer")
def identite_logo_retirer(request: Request):
    """
    Retire le logo déposé : retour à l'identité LudoteX versionnée.

    Route SÉPARÉE de l'enregistrement des réglages texte, et formulaire séparé
    dans le gabarit (voir la docstring d'`identite_enregistrer`). Elle ne
    touche à aucune valeur de la table `parametres` : le logo n'y est pas, il
    est fait de trois fichiers de `data/`.

    Idempotente : sans logo déposé, elle n'a rien à supprimer, le dit, et ne
    journalise rien — il ne s'est rien passé.
    """
    if (garde := _garde(request)):
        return garde

    retire = logo.supprimer()
    if retire:
        journal.journaliser(request, "admin", "association_logo_modifie",
                            objet="retiré")
        message = ("succes", "Logo retiré : le logo LudoteX est de nouveau "
                             "affiché sur le site.")
    else:
        message = ("succes", "Aucun logo n'était déposé : rien à retirer.")

    conn = get_connection()
    try:
        saisies = {
            "nom": services.lire_parametre(conn, services.CLE_ASSOCIATION_NOM),
            "presentation": services.lire_parametre(
                conn, services.CLE_ASSOCIATION_PRESENTATION),
            "contact": services.lire_parametre(
                conn, services.CLE_ASSOCIATION_CONTACT),
            "depot_url": services.lire_parametre(
                conn, services.CLE_ASSOCIATION_DEPOT),
            "couleur": services.lire_couleur_association(conn),
            "bgg_lien_public": services.lire_bgg_lien_public(conn),
            "bgg_images_publiques": services.lire_bgg_images_publiques(conn),
        }
    finally:
        conn.close()
    return _page_identite(request, saisies, message)


def _rendre_evenement(request: Request, contexte: dict, status_code: int = 200):
    """
    Rend « Gestion de l'événement » : les trois réglages de `contexte`, plus
    la section des éditions (série bilan, lot 3), relue ici à chaque rendu
    pour que tous les chemins — enregistrement, refus, correction — montrent
    la même liste.

    `formulaire_edition` (facultatif dans `contexte`) : les valeurs du
    formulaire d'édition à réafficher, `erreurs_edition` ses refus par champ,
    `message_edition` le message de la section, (genre, texte).
    """
    conn = get_connection()
    try:
        liste = editions.lister(conn)
    finally:
        conn.close()
    for edition in liste:
        edition["dates"] = editions.dates_fr(edition, annee=True)
    contexte = {
        "message": None,
        "editions": liste,
        "formulaire_edition": {"id": None, "nom": "", "premier_jour": "",
                               "dernier_jour": ""},
        "erreurs_edition": {},
        "message_edition": None,
        "conflit_edition": None,
        "longueur_nom_edition": editions.LONGUEUR_NOM,
        "titre_page": admin_menu.ENTREES["evenement"].libelle,
        **contexte,
    }
    return templates.TemplateResponse(request, "admin_evenement.html", contexte,
                                      status_code=status_code)


def _reglages_evenement(conn) -> dict:
    """Les trois réglages de l'événement, tels qu'ils sont en base."""
    return {
        "date_evenement": services.lire_parametre(conn, "evenement_date"),
        "nom_evenement": services.lire_nom_evenement(conn),
        "inscription_tournoi": services.lire_inscription_tournoi(conn),
    }


@router.get("/evenement")
def evenement_formulaire(request: Request, edition: str = "",
                         depuis_evenement: str = ""):
    """
    « Gestion de l'événement » : le nom de l'édition et sa date, plus des liens
    vers les autres réglages qui la concernent (écran de salle, types de
    programme, planning bénévole), qui gardent leurs pages propres.

    L'URL reste `/admin/evenement` : elle est liée depuis le tableau de bord et
    depuis `admin_aide.html`, et rien ne justifie de casser ces liens pour un
    changement de titre.

    Section « Éditions » (série bilan, lot 3) :
    - `?edition=<id>` ouvre le formulaire en correction de cette édition ; un
      identifiant inconnu le dit et laisse le formulaire d'ajout ;
    - `?depuis_evenement=1` préremplit le formulaire d'ajout avec le nom et le
      premier jour réglés plus haut, SANS RIEN ENREGISTRER. Pas de couplage
      automatique (arbitrage du lot) : ces deux réglages servent l'accueil et
      le programme, et une édition passée ne doit pas les suivre.
    """
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        contexte = _reglages_evenement(conn)
        a_corriger = editions.lire(conn, int(edition)) if edition.isdigit() else None
    finally:
        conn.close()
    if a_corriger is not None:
        contexte["formulaire_edition"] = a_corriger
    elif edition:
        contexte["message_edition"] = ("attention", MESSAGE_EDITION_DISPARUE)
    elif depuis_evenement:
        contexte["formulaire_edition"] = {
            "id": None, "nom": contexte["nom_evenement"] or "",
            "premier_jour": contexte["date_evenement"] or "", "dernier_jour": ""}
        contexte["message_edition"] = ("info", MESSAGE_EDITION_PREREMPLIE)
    return _rendre_evenement(request, contexte)


@router.post("/evenement")
def evenement_enregistrer(
    request: Request,
    nom_evenement: str = Form(""),
    date_evenement: str = Form(""),
    inscription_tournoi: str = Form("visiteurs"),
):
    """
    Enregistre (ou efface si vide) le nom et la date de l'événement, et qui peut
    s'inscrire en ligne aux tournois. Le planning public couvre ce jour-là et le
    lendemain. Format de date : AAAA-MM-JJ.

    Le nom n'a aucune contrainte de forme (saisie libre, simplement normalisée
    et bornée) : il ne peut donc jamais mettre le formulaire en échec. Une date
    invalide, elle, refuse l'enregistrement des DEUX champs — plutôt que
    d'enregistrer le nom en silence et de laisser croire que tout est passé.

    Chaque clé n'est journalisée que si elle CHANGE réellement. Les deux champs
    voyageant désormais dans le même formulaire, écrire une ligne à chaque envoi
    produirait des « date modifiée » alors que seul le nom a bougé — même
    précaution que sur /admin/ecran-salle, où enregistrer le titre seul ne doit
    pas produire une ligne « annonce effacée » imaginaire.
    """
    if (garde := _garde_bureau(request)):
        return garde
    from datetime import datetime as _dt

    saisie = date_evenement.strip()
    saisie_nom = " ".join(nom_evenement.split())[:services.LONGUEUR_NOM_EVENEMENT]
    # Toute valeur inattendue retombe sur « visiteurs » : ce réglage ne doit
    # jamais fermer les inscriptions par accident (même règle qu'à la lecture).
    saisie_inscription = (inscription_tournoi
                          if inscription_tournoi in services.INSCRIPTION_TOURNOI_VALEURS
                          else "visiteurs")
    if saisie:
        try:
            _dt.strptime(saisie, "%Y-%m-%d")
        except ValueError:
            journal.journaliser(
                request, "admin", "evenement_date_modifiee",
                objet=saisie, ok=False, detail="date_invalide",
            )
            return _rendre_evenement(
                request,
                {"date_evenement": saisie, "nom_evenement": saisie_nom,
                 "inscription_tournoi": saisie_inscription,
                 "message": ("erreur", "Date invalide (format attendu : AAAA-MM-JJ).")},
                status_code=400,
            )
    conn = get_connection()
    try:
        # Lus AVANT écriture : servent uniquement à savoir ce qui a changé.
        date_precedente = services.lire_parametre(conn, "evenement_date")
        nom_precedent = services.lire_nom_evenement(conn)
        inscription_precedente = services.lire_inscription_tournoi(conn)
        services.ecrire_parametre(conn, "evenement_date", saisie or None)
        services.ecrire_parametre(conn, services.CLE_EVENEMENT_NOM, saisie_nom or None)
        services.ecrire_parametre(
            conn, services.CLE_INSCRIPTION_TOURNOI, saisie_inscription
        )
    finally:
        conn.close()

    # Le nom d'un événement n'est pas une donnée personnelle : il part tel quel
    # en `objet` (le journal le tronque à 120 caractères, il est borné à 80).
    if (saisie or None) != date_precedente:
        journal.journaliser(
            request, "admin", "evenement_date_modifiee", objet=saisie or "effacée",
        )
    if (saisie_nom or None) != nom_precedent:
        journal.journaliser(
            request, "admin", "evenement_nom_modifie", objet=saisie_nom or "effacé",
        )
    if saisie_inscription != inscription_precedente:
        journal.journaliser(
            request, "admin", "inscription_tournoi_modifiee", objet=saisie_inscription,
        )

    partie_nom = ("Nom enregistré." if saisie_nom
                  else "Nom effacé — il n'est plus rappelé nulle part.")
    partie_date = ("Date enregistrée." if saisie
                   else "Date effacée — le planning est masqué.")
    partie_inscription = (
        "Inscriptions aux tournois réservées aux bénévoles."
        if saisie_inscription == "benevoles"
        else "Inscriptions aux tournois ouvertes aux visiteurs.")
    return _rendre_evenement(
        request,
        {"date_evenement": saisie or None, "nom_evenement": saisie_nom or None,
         "inscription_tournoi": saisie_inscription,
         "message": ("succes", f"{partie_nom} {partie_date} {partie_inscription}")},
    )


# ---------------------------------------------------------------------------
# Éditions de l'événement (série bilan, lot 3 ; app/editions.py)
# ---------------------------------------------------------------------------
# Messages de la section, importés par les tests plutôt que recopiés.
MESSAGE_EDITION_DISPARUE = ("Cette édition n'existe plus : elle a sans doute été "
                            "supprimée entre-temps. Vous pouvez en ajouter une "
                            "ci-dessous.")
MESSAGE_EDITION_PREREMPLIE = ("Formulaire prérempli avec le nom et le premier jour "
                              "de l'événement. Rien n'est enregistré : vérifiez "
                              "les jours, puis appuyez sur « Enregistrer "
                              "l'édition ».")


def _objet_edition(edition: dict) -> str:
    """`objet` du journal : le nom et les jours, textes publiés par le bureau."""
    return f"{edition['nom']} ({edition['premier_jour']} → {edition['dernier_jour']})"


@router.post("/evenement/editions")
def edition_enregistrer(
    request: Request,
    id_edition: str = Form(""),
    nom: str = Form(""),
    premier_jour: str = Form(""),
    dernier_jour: str = Form(""),
):
    """
    Ajoute une édition (`id_edition` vide) ou corrige celle qui est nommée.

    Comme la date invalide de l'événement : un refus — date manquante ou
    invalide, jours dans le désordre, chevauchement avec une autre édition —
    n'écrit RIEN et réaffiche le formulaire avec ce qui a été tapé, le
    message relié au champ fautif. Un chevauchement propose de corriger
    l'autre édition, d'un tap. Le journal n'écrit qu'un changement réel : un
    envoi identique à ce qui est en base n'y laisse rien.
    """
    if (garde := _garde_bureau(request)):
        return garde
    ident = int(id_edition) if id_edition.strip().isdigit() else None
    valeurs, erreurs = editions.lire_saisie(nom, premier_jour, dernier_jour)
    formulaire = {"id": ident, **valeurs}
    conn = get_connection()
    try:
        contexte = _reglages_evenement(conn)
        issue, edition = ((None, None) if erreurs
                          else editions.enregistrer(conn, valeurs, ident))
    finally:
        conn.close()

    if erreurs:
        contexte.update(formulaire_edition=formulaire, erreurs_edition=erreurs,
                        message_edition=("attention", "Édition non enregistrée : "
                                         "corrigez la date indiquée."))
        return _rendre_evenement(request, contexte, status_code=400)
    if issue == "chevauchement":
        contexte.update(
            formulaire_edition=formulaire, conflit_edition=edition,
            erreurs_edition={"premier_jour": (
                f"Ces jours croisent ceux de l'édition « {edition['nom']} » "
                f"({editions.dates_fr(edition, annee=True)}). Deux éditions ne "
                "peuvent pas se chevaucher : corrigez l'une des deux.")},
            message_edition=("attention", "Édition non enregistrée : ses jours "
                             "chevauchent une autre édition."))
        return _rendre_evenement(request, contexte, status_code=409)
    if issue == "introuvable":
        contexte.update(formulaire_edition={**formulaire, "id": None},
                        message_edition=("attention", MESSAGE_EDITION_DISPARUE))
        return _rendre_evenement(request, contexte, status_code=404)

    textes = {
        "creee": "Édition ajoutée",
        "modifiee": "Édition corrigée",
        "inchangee": "Rien à changer : l'édition était déjà ainsi",
    }
    if issue in ("creee", "modifiee"):
        journal.journaliser(request, "admin", f"edition_{issue}",
                            objet=_objet_edition(edition), ref=str(edition["id"]))
    contexte["message_edition"] = (
        "succes", f"{textes[issue]} : « {edition['nom']} », "
        f"{editions.dates_fr(edition, annee=True)}.")
    return _rendre_evenement(request, contexte)


@router.get("/evenement/editions/{id_edition:int}/supprimer")
def edition_supprimer_confirmation(request: Request, id_edition: int):
    """
    Page de confirmation, sans JS (patron de la suppression d'un élément du
    programme) : elle dit ce que la suppression NE fait PAS — aucun prêt
    supprimé. Une édition déjà partie renvoie à la page, avec un message.
    """
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        edition = editions.lire(conn, id_edition)
        contexte = _reglages_evenement(conn) if edition is None else {}
    finally:
        conn.close()
    if edition is None:
        contexte["message_edition"] = ("attention", MESSAGE_EDITION_DISPARUE)
        return _rendre_evenement(request, contexte, status_code=404)
    edition["dates"] = editions.dates_fr(edition, annee=True)
    return templates.TemplateResponse(
        request, "admin_edition_supprimer.html",
        {"edition": edition, "erreur": None})


@router.post("/evenement/editions/{id_edition:int}/supprimer")
def edition_supprimer(request: Request, id_edition: int,
                      confirmation: str = Form("")):
    """
    Retire l'édition si la case est cochée — la période nommée seulement :
    les prêts restent, et la page des statistiques les montre toujours dans
    « Toute la période ». Case non cochée : la page de confirmation revient,
    rien n'est retiré. Double envoi : la seconde fois, rien à retirer, rien
    au journal.
    """
    if (garde := _garde(request)):
        return garde
    conn = get_connection()
    try:
        if confirmation != "oui":
            edition = editions.lire(conn, id_edition)
            if edition is not None:
                edition["dates"] = editions.dates_fr(edition, annee=True)
                return templates.TemplateResponse(
                    request, "admin_edition_supprimer.html",
                    {"edition": edition,
                     "erreur": "Cochez la case pour confirmer la suppression."},
                    status_code=400)
            retiree = None
        else:
            retiree = editions.supprimer(conn, id_edition)
        contexte = _reglages_evenement(conn)
    finally:
        conn.close()
    if retiree is None:
        contexte["message_edition"] = ("attention", MESSAGE_EDITION_DISPARUE)
        return _rendre_evenement(request, contexte, status_code=404)
    journal.journaliser(request, "admin", "edition_supprimee",
                        objet=_objet_edition(retiree), ref=str(retiree["id"]))
    contexte["message_edition"] = (
        "succes", f"Édition « {retiree['nom']} » supprimée. Aucun prêt n'a été "
        "supprimé : ils restent dans « Toute la période » des statistiques.")
    return _rendre_evenement(request, contexte)


def _reglages_alerte(conn) -> dict:
    """
    Les trois réglages de l'alerte tournoi tels qu'ils sont en base, avec les
    délais par défaut du code quand rien n'a été écrit (le modèle de message,
    lui, n'a aucun défaut : vide = alerte éteinte, décision D10).
    """
    from app.routes.live import (
        CLE_ALERTE_DELAI_MAX, CLE_ALERTE_DELAI_MIN, CLE_ALERTE_MESSAGE,
        DELAI_MAX_DEFAUT, DELAI_MIN_DEFAUT,
    )

    return {
        "message": services.lire_parametre(conn, CLE_ALERTE_MESSAGE, None) or "",
        "delai_min": services.lire_parametre(
            conn, CLE_ALERTE_DELAI_MIN, str(DELAI_MIN_DEFAUT)),
        "delai_max": services.lire_parametre(
            conn, CLE_ALERTE_DELAI_MAX, str(DELAI_MAX_DEFAUT)),
    }


REGLAGES_ECRAN_SALLE = ("panneaux", "benevoles", "alerte")


def _page_ecran_salle(request: Request, message=None, saisie_alerte: dict | None = None,
                      saisie_annonce: dict | None = None, ouvrir: str | None = None):
    """
    Rendu commun de /admin/ecran-salle : la page a plusieurs points d'entrée
    (l'affichage, l'ajout et le retrait d'une annonce, les panneaux, l'alerte
    tournoi, l'interrupteur des bénévoles) pour un seul écran. Patron de
    `_page_donnees` et de `_rendre_dashboard`.

    Tout est RELU en base après écriture : l'aperçu doit montrer ce qui est
    réellement projeté en salle, pas ce qu'on croit venir d'écrire.

    `saisie_alerte` / `saisie_annonce` ne sont renseignés que lorsqu'un
    enregistrement a été REFUSÉ (jeton d'alerte inconnu, garde-fou des
    annonces atteint) : le formulaire réaffiche alors la saisie du bureau —
    sans quoi le texte à corriger serait perdu, ce qui est exactement ce qu'un
    refus ne doit jamais faire.

    `ouvrir` (série admin, lot 4) nomme le réglage replié dont le formulaire
    vient d'être envoyé (`REGLAGES_ECRAN_SALLE`) : son <details> est rendu
    ouvert, succès ou refus, pour que le résultat et la saisie se voient sans
    geste. Passé EXPLICITEMENT par chaque route plutôt que déduit du message :
    le texte d'un message change, la route sait toujours d'où elle vient. Une
    saisie d'alerte refusée ouvre l'alerte quoi qu'il arrive. Le repli des
    panneaux s'ouvre aussi de lui-même quand un avertissement est en vigueur
    (gabarit).
    """
    from app.routes.live import (
        CHAMP_VERSION_PANNEAUX, DUREE_DEFILEMENT_S, JETONS_ALERTE,
        MESSAGE_ALERTE_PROPOSE, VERSION_PANNEAUX,
        annonces_affichees, annonces_pour_liste, duree_tour,
        lire_alerte_detaillee, panneaux_actifs, reglages_panneaux, titre_ecran,
    )
    from app.modules import lire_etat_module
    from app.tournoi import gagnant

    conn = get_connection()
    try:
        # Le titre ne se règle plus ici (il vaut le nom de l'événement) : on ne
        # l'affiche qu'à titre indicatif, avec un lien pour aller le changer.
        titre = titre_ecran(conn)
        # Réglages tels que saisis (le formulaire réaffiche le choix du
        # bureau), et panneaux réellement affichés (pour signaler qu'un module
        # désactivé prend le dessus).
        panneaux = reglages_panneaux(conn)
        panneaux_reels = panneaux_actifs(conn)
        etat_tournois = lire_etat_module(conn, "tournois")
        # Aperçu (point C) : ce qui est RÉELLEMENT affiché en salle en ce
        # moment, donc calculé avec la même fonction que /live. Un texte
        # expiré n'est plus « rappelable » : il n'apparaît pas, et il est
        # effacé aux moments d'écriture de `services.purger_annonces_expirees`
        # (ce GET n'efface rien lui-même).
        annonces = annonces_affichees(conn)
        alerte = _reglages_alerte(conn)
        # Même chose pour l'alerte tournoi, précédence de module comprise : un
        # module tournois désactivé n'a plus de tournoi à annoncer, et /live se
        # comporte déjà ainsi. L'aperçu doit dire la salle, pas le réglage.
        detail_alerte = lire_alerte_detaillee(conn)
        benevoles = services.lire_annonce_benevoles(conn)
    finally:
        conn.close()

    # Le résumé du repli dit ce qui est ENREGISTRÉ ; le formulaire, lui,
    # réaffiche la saisie refusée.
    alerte_reglee = alerte
    if saisie_alerte is not None:
        alerte = saisie_alerte
        ouvrir = "alerte"
    if ouvrir not in REGLAGES_ECRAN_SALLE:
        ouvrir = None

    return templates.TemplateResponse(
        request, "admin_live.html",
        {"titre": titre,
         "annonces": annonces_pour_liste(annonces),
         "tour_complet": duree_tour(len(annonces)),
         "duree_defilement_s": DUREE_DEFILEMENT_S,
         "action_effacer": "/admin/ecran-salle/annonce/effacer",
         "saisie_annonce": saisie_annonce or {},
         "annonce_duree": ((saisie_annonce or {}).get("duree")
                           or services.DUREE_ANNONCE_DEFAUT_MIN),
         "annonce_duree_max": services.DUREE_ANNONCE_MAX_MIN,
         "longueur_annonce": services.LONGUEUR_ANNONCE,
         "annonce_benevoles": benevoles,
         "panneaux": panneaux, "panneaux_reels": panneaux_reels,
         "etat_tournois": etat_tournois,
         "minutes_bande_gagnant": gagnant.DUREE_BANDE_S // 60,
         "champ_version_panneaux": CHAMP_VERSION_PANNEAUX,
         "version_panneaux": VERSION_PANNEAUX,
         "alerte": alerte,
         "alerte_reglee": alerte_reglee,
         "ouvrir": ouvrir,
         "alerte_affichee": detail_alerte[0] if detail_alerte else None,
         # Heure à laquelle le bandeau se libère : les annonces reprennent
         # alors d'elles-mêmes. C'est la seule information qui empêche de
         # croire qu'une annonce a été perdue (contrepartie de D8).
         "alerte_reprise": detail_alerte[1] if detail_alerte else None,
         "jetons_alerte": ["{" + jeton + "}" for jeton in JETONS_ALERTE],
         "message_propose": MESSAGE_ALERTE_PROPOSE,
         "message": message},
    )


@router.get("/ecran-salle")
def ecran_salle_formulaire(request: Request):
    """Réglages de l'écran de salle (/live) : annonces, panneaux, alerte tournoi."""
    if (garde := _garde_bureau(request)):
        return garde
    return _page_ecran_salle(request)


@router.post("/ecran-salle/annonce")
def ecran_salle_annonce(request: Request, annonce: str = Form(""),
                        annonce_duree: str = Form("")):
    """
    AJOUTE une annonce à l'écran de salle, par la même fonction que les
    bénévoles (`live.enregistrer_annonce`) : normalisation, durée obligatoire
    et bornée, garde-fou, journal sans le texte.

    FORMULAIRE À PART des panneaux (arbitrage de la série annonce, lot 2) :
    l'ancien formulaire unique enregistrait l'annonce ET les quatre cases, et
    obligeait le bouton d'effacement à rejouer les cases en champs cachés pour
    ne pas éteindre l'écran au passage. Séparés, aucun des deux ne peut plus
    toucher à l'autre.

    Garde-fou atteint : la page est rendue avec la saisie dans le champ.
    """
    if (garde := _garde_bureau(request)):
        return garde
    from app.routes.live import AJOUT_PLAFOND, enregistrer_annonce, message_annonce

    resultat = enregistrer_annonce(request, annonce, annonce_duree)
    saisie = ({"texte": annonce[:services.LONGUEUR_ANNONCE], "duree": annonce_duree}
              if resultat.issue == AJOUT_PLAFOND else None)
    return _page_ecran_salle(request, message=message_annonce(resultat),
                             saisie_annonce=saisie)


@router.post("/ecran-salle/annonce/effacer")
def ecran_salle_annonce_effacer(request: Request, annonce_id: str = Form("")):
    """
    Retire UNE annonce de l'écran, n'importe laquelle — y compris une annonce
    posée par un bénévole —, par la même fonction que les bénévoles
    (`live.retirer_annonce`). Un tap, sans confirmation ; le message nomme
    l'annonce retirée. Identifiant inconnu, forgé ou déjà effacé : message
    neutre, rien d'écrit, jamais une erreur.
    """
    if (garde := _garde_bureau(request)):
        return garde
    from app.routes.live import message_retrait, retirer_annonce

    return _page_ecran_salle(
        request, message=message_retrait(retirer_annonce(request, annonce_id)))


@router.post("/ecran-salle")
def ecran_salle_enregistrer(
    request: Request,
    annonce: str = Form(""),
    annonce_duree: str = Form(""),
    panneau_chiffres: str = Form(""),
    panneau_tournois: str = Form(""),
    panneau_programme: str = Form(""),
    panneau_mouvements: str = Form(""),
    panneau_tombola: str = Form(""),
    panneau_gagnants: str = Form(""),
    panneaux_v: str = Form(""),
):
    """
    Enregistre les PANNEAUX de l'écran de salle. Les annonces ont leurs
    propres formulaires (`ecran_salle_annonce`, `ecran_salle_annonce_effacer`).

    COMPATIBILITÉ, le temps d'une version (1.32.x) : une page
    d'administration chargée AVANT la mise à jour envoie encore ici l'annonce
    avec les panneaux. Un texte non vide est alors AJOUTÉ (même fonction que
    le formulaire d'ajout), pour ne pas perdre ce qui venait d'être tapé ;
    un texte vide ne fait rien — il n'efface plus. À retirer à la version
    suivante, avec les deux champs.

    Le TITRE ne se règle plus ici : il vaut le nom de l'événement (voir
    `live.titre_ecran`). L'ALERTE TOURNOI a son propre formulaire (voir
    `ecran_salle_alerte`) : cette route n'y touche jamais.
    """
    if (garde := _garde_bureau(request)):
        return garde
    from app.routes.live import (
        AJOUT_VIDE, CLES_PANNEAUX, enregistrer_annonce, message_annonce,
        panneaux_inconnus_de, reglages_panneaux,
    )

    # Cases à cocher : une case décochée n'est pas transmise par le navigateur,
    # d'où la lecture par présence. Seul le formulaire des panneaux atteint
    # désormais cette route : il envoie toujours toutes ses cases.
    choix_panneaux = {
        "chiffres": bool(panneau_chiffres),
        "tournois": bool(panneau_tournois),
        "programme": bool(panneau_programme),
        "mouvements": bool(panneau_mouvements),
        "tombola": bool(panneau_tombola),
        "gagnants": bool(panneau_gagnants),
    }
    conn = get_connection()
    try:
        # Page d'administration ouverte AVANT la mise à jour (marqueur
        # `panneaux_v` absent ou plus ancien) : elle ne connaît pas les panneaux
        # nés depuis, dont l'absence ne vaut donc PAS « décoché ». Ils gardent
        # leur valeur.
        actuels = reglages_panneaux(conn)
        for nom in panneaux_inconnus_de(panneaux_v):
            choix_panneaux[nom] = actuels[nom]
        for nom, cle in CLES_PANNEAUX.items():
            services.ecrire_parametre(conn, cle, "1" if choix_panneaux[nom] else "0")
    finally:
        conn.close()

    niveau, texte = "succes", "Panneaux enregistrés."
    resultat = enregistrer_annonce(request, annonce, annonce_duree)
    if resultat.issue != AJOUT_VIDE:
        niveau, partie_annonce = message_annonce(resultat)
        texte = f"{texte} {partie_annonce}"

    # Tout éteindre est un choix légitime (écran d'annonces seules), donc on
    # avertit sans bloquer — comme partout dans le projet.
    if not any(choix_panneaux.values()):
        niveau = "attention"
        texte = (f"{texte} Attention : aucun panneau n'est affiché — l'écran "
                 "de salle ne montrera plus que le titre, l'horloge et les "
                 "annonces.")
    return _page_ecran_salle(request, message=(niveau, texte), ouvrir="panneaux")


@router.post("/ecran-salle/alerte")
def ecran_salle_alerte(
    request: Request,
    alerte_message: str = Form(""),
    alerte_delai_min: str = Form(""),
    alerte_delai_max: str = Form(""),
):
    """
    Enregistre l'alerte « rapportez les exemplaires » avant un tournoi (les
    trois réglages du §4 de docs/conception-alerte-tournoi.md).

    FORMULAIRE SÉPARÉ, MÊME PAGE — délibéré, et contraire au premier plan de
    mise en œuvre, qui prévoyait un seul POST. Deux raisons :
    1. le formulaire du dessus porte quatre CASES À COCHER, qu'un navigateur
       ne transmet pas quand elles sont décochées. Tout fondre en un seul
       envoi ferait qu'enregistrer un délai rejoue les panneaux, et
       qu'enregistrer les panneaux rejoue le modèle de message. Cette page a
       déjà payé ce défaut une fois (« Effacer l'annonce » éteignait les
       panneaux au passage, corrigé depuis par des champs cachés) : trois
       champs de plus l'auraient multiplié ;
    2. l'alerte est le premier réglage de cette page qui peut être REFUSÉ
       (jeton inconnu, délais incohérents). Refuser une alerte mal saisie ne
       doit pas refuser au passage une annonce qui, elle, était bonne.
    Aucune page d'administration n'est créée pour autant : les réglages
    restent voisins, sur le même écran, sous les yeux.

    Message vide = alerte éteinte (D10) : pas d'interrupteur de plus.
    """
    if (garde := _garde_bureau(request)):
        return garde
    from app.routes.live import (
        CLE_ALERTE_DELAI_MAX, CLE_ALERTE_DELAI_MIN, CLE_ALERTE_MESSAGE,
        DELAI_BORNE_MAX, DELAI_MAX_DEFAUT, DELAI_MIN_DEFAUT,
        JETONS_ALERTE, jetons_inconnus,
    )

    # Même traitement que l'annonce : espaces normalisés, 200 caractères.
    saisie = " ".join(alerte_message.split())[:200]
    saisie_brute = {"message": saisie,
                    "delai_min": alerte_delai_min.strip(),
                    "delai_max": alerte_delai_max.strip()}

    def _refus(texte: str):
        """
        Un refus ne perd JAMAIS la saisie : la page est réaffichée avec le
        texte tel qu'il a été tapé, il n'y a qu'à corriger et renvoyer.
        """
        return _page_ecran_salle(request, message=("attention", texte),
                                 saisie_alerte=saisie_brute, ouvrir="alerte")

    liste_jetons = ", ".join("{" + jeton + "}" for jeton in JETONS_ALERTE)

    inconnus = jetons_inconnus(saisie)
    if inconnus:
        if len(inconnus) == 1:
            constat = (f"Le jeton {inconnus[0]} n'existe pas : il resterait "
                       "affiché tel quel sur l'écran de la salle.")
        else:
            constat = (f"Les jetons {', '.join(inconnus)} n'existent pas : ils "
                       "resteraient affichés tels quels sur l'écran de la salle.")
        return _refus(
            f"{constat} Jetons acceptés : {liste_jetons}. Rien n'a été "
            "enregistré — votre texte est conservé ci-dessous, corrigez "
            f"{services.pluriel(len(inconnus), 'le jeton', 'les jetons')} et "
            "enregistrez à nouveau."
        )

    def _entier(valeur: str, defaut: int) -> int | None:
        """Champ vide => valeur par défaut du code ; saisie non numérique => None."""
        texte = (valeur or "").strip()
        if not texte:
            return defaut
        try:
            return int(texte)
        except ValueError:
            return None

    mini = _entier(alerte_delai_min, DELAI_MIN_DEFAUT)
    maxi = _entier(alerte_delai_max, DELAI_MAX_DEFAUT)
    if mini is None or maxi is None:
        return _refus("Les deux délais s'expriment en minutes, en chiffres "
                      "(par exemple 15 et 90). Rien n'a été enregistré — "
                      "votre saisie est conservée ci-dessous.")
    if not 0 <= mini <= DELAI_BORNE_MAX or not 0 <= maxi <= DELAI_BORNE_MAX:
        return _refus(f"Les deux délais doivent être compris entre 0 et "
                      f"{DELAI_BORNE_MAX} minutes (24 heures). Rien n'a été "
                      "enregistré — votre saisie est conservée ci-dessous.")
    if maxi < mini:
        return _refus(f"Le délai maximum ({maxi} min) est inférieur au délai "
                      f"minimum ({mini} min) : l'alerte n'aurait aucune fenêtre "
                      "pour s'afficher. Rien n'a été enregistré — votre saisie "
                      "est conservée ci-dessous.")

    conn = get_connection()
    try:
        # Lu AVANT écriture, comme pour l'annonce et pour le nom de
        # l'événement : les trois réglages voyagent dans le même formulaire,
        # écrire une ligne de journal à chaque envoi produirait une « alerte
        # posée » identique à la précédente dès qu'on ajuste un délai.
        precedent = services.lire_parametre(conn, CLE_ALERTE_MESSAGE, None) or ""
        services.ecrire_parametre(conn, CLE_ALERTE_MESSAGE, saisie or None)
        services.ecrire_parametre(conn, CLE_ALERTE_DELAI_MIN, str(mini))
        services.ecrire_parametre(conn, CLE_ALERTE_DELAI_MAX, str(maxi))
    finally:
        conn.close()

    # Journal (D11) : l'AFFICHAGE de l'alerte n'est jamais journalisé (c'est
    # un calcul de lecture, pas un événement) ; seul l'enregistrement du
    # modèle l'est, et seulement s'il a changé. Les deux délais ne le sont
    # pas : deux entiers sans texte à relire, dont la valeur est de toute
    # façon visible sur cette page.
    if saisie and saisie != precedent:
        journal.journaliser(request, "live", "alerte_posee", objet=saisie)
    elif not saisie and precedent:
        journal.journaliser(request, "live", "alerte_effacee", objet=precedent)

    if saisie:
        texte = (f"Alerte enregistrée : elle s'affichera en salle entre {mini} "
                 f"et {maxi} minutes avant le début d'un tournoi, selon sa durée.")
    else:
        texte = ("Alerte éteinte : plus aucun rappel de tournoi ne s'affichera "
                 "sur l'écran de la salle.")
    return _page_ecran_salle(request, message=("succes", texte), ouvrir="alerte")


@router.post("/ecran-salle/benevoles")
def ecran_salle_benevoles(request: Request, annonce_benevoles: str = Form("")):
    """
    Ouvre ou ferme aux bénévoles l'annonce de l'écran de salle (page
    /live/annonce et son lien dans le menu bénévole).

    FORMULAIRE SÉPARÉ, comme l'alerte et les annonces, et pour la même
    raison : une case décochée n'est pas transmise par le navigateur.

    Fermer NE RETIRE AUCUNE annonce, même posée par un bénévole : le bureau a
    un bouton « Effacer » par annonce, et un réglage d'accès qui effacerait
    aussi l'écran ferait deux choses sous un seul geste.

    Journal : contrairement aux panneaux (un réglage d'affichage, non
    journalisé), ce réglage dit QUI peut écrire un texte servi au public. Il
    est journalisé comme la visibilité des modules (`module_modifie`), au
    changement seulement.
    """
    if (garde := _garde_bureau(request)):
        return garde
    ouverte = bool(annonce_benevoles)
    conn = get_connection()
    try:
        avant = services.lire_annonce_benevoles(conn)
        services.ecrire_annonce_benevoles(conn, ouverte)
    finally:
        conn.close()
    if ouverte != avant:
        journal.journaliser(request, "live", "annonce_benevoles_modifiee",
                            objet="ouverte" if ouverte else "fermée")
    if ouverte:
        texte = ("Les bénévoles peuvent afficher une annonce : le lien "
                 "« Annonce en salle » apparaît dans leur menu.")
    else:
        texte = ("Les bénévoles ne peuvent plus afficher d'annonce. Les annonces "
                 "déjà affichées restent en place jusqu'à leur heure de fin, ou "
                 "jusqu'à ce que vous les effaciez.")
    return _page_ecran_salle(request, message=("succes", texte), ouvrir="benevoles")


def _confirmer_cloture(request: Request, erreur: str | None = None):
    """
    Page de confirmation de la clôture (série admin, lot 1 ; arbitrage 6 : une
    page plutôt qu'un `confirm()`). L'afficher n'écrit rien et ne se
    journalise pas. La tombola n'y est nommée que si son module n'est pas
    désactivé, comme dans l'ancien `confirm()` : une association sans tombola
    garde la phrase d'avant.
    """
    return templates.TemplateResponse(
        request, "admin_cloturer.html",
        {"erreur": erreur, "geste": "cloture"},
    )


@router.get("/cloturer-prets")
def cloturer_prets_confirmer(request: Request):
    """Confirmation sans JavaScript avant la clôture de fin d'événement."""
    if (garde := _garde(request)):
        return garde
    return _confirmer_cloture(request)


@router.post("/cloturer-prets")
def cloturer_prets(request: Request, confirmation: str = Form("")):
    """
    Clôture tous les prêts/sorties en cours (fin d'événement) ; garde
    l'historique. Sans la case cochée, la page de confirmation revient avec un
    message (ne jamais bloquer) : rien n'est clôturé, rien n'est journalisé.
    """
    if (garde := _garde(request)):
        return garde
    if confirmation != "oui":
        return _confirmer_cloture(
            request, "Cochez la case pour confirmer la clôture : rien n'a été clôturé.")
    conn = get_connection()
    try:
        cloture = services.cloturer_evenement(conn)
        # La libération des QR éphémères n'est PAS liée à la clôture (geste
        # déjà chargé, et un bureau peut garder un jeu de passage d'une
        # édition à l'autre) : on la propose seulement (lot comptoir-8b).
        ephemeres_nommes = len(services.codes_ephemeres_nommes(conn))
    finally:
        conn.close()
    nb = cloture.prets
    # Le NOMBRE est l'information : c'est ce qu'on cherche après coup (« combien
    # de boîtes étaient encore ouvertes dimanche soir ? »). Aucun détail de prêt,
    # et surtout aucun numéro de pochette — que cette action vient justement
    # d'effacer partout (spécification §3.2).
    #
    # Le nombre de numéros de tombola non réclamés n'y figure PAS (série
    # tombola, lot 1) : il reste en base, durablement (motif `non_reclame`),
    # là où les statistiques le liront ; et la ligne reste identique à
    # elle-même pour une association sans tombola.
    journal.journaliser(
        request, "pret", "cloture_prets",
        objet=f"{nb} {services.pluriel(nb, 'prêt ou sortie', 'prêts ou sorties')}",
    )
    # Même moment naturel que la purge du registre des appareils (services.
    # cloturer_tous_les_prets, §8.1) : les rotations du journal de plus d'un an
    # disparaissent ici plutôt que d'attendre indéfiniment un trafic suffisant
    # pour les faire tourner d'elles-mêmes.
    journal.purger_rotations_anciennes()
    texte = (f"{nb} prêt(s)/sortie(s) clôturé(s). Tout est de nouveau "
             "disponible, et les annonces de l'écran de salle sont effacées.")
    # La tombola n'est nommée que si elle a laissé des numéros affichés : une
    # base sans tombola garde exactement le message d'avant.
    if cloture.non_reclames:
        n = cloture.non_reclames
        texte += (f" La tombola est terminée : {n} "
                  f"{services.pluriel(n, 'numéro non réclamé', 'numéros non réclamés')}.")
    # Les gagnants restent publics après l'événement : c'est le moment d'y penser. Un
    # rappel, rien d'effacé ; une base des tournois illisible ne gêne pas la clôture.
    # Même rappel pour les responsables et consignes des séances (lot creneaux-7).
    try:
        conn_tournoi = get_tournoi_connection()
        try:
            n = gagnant.compter(conn_tournoi, date.today())["toutes"]
            n_internes = interne.compter(conn_tournoi, date.today())["toutes"]
        finally:
            conn_tournoi.close()
    except sqlite3.Error:
        n = n_internes = 0
    if n:
        texte += (f" {n} {services.pluriel(n, 'gagnant de tournoi reste', 'gagnants de tournoi restent')} "
                  "en base : la page « Palmarès » les efface quand vous le décidez.")
    if n_internes:
        texte += (f" {n_internes} {services.pluriel(n_internes, 'séance garde', 'séances gardent')} "
                  "des responsables ou une consigne interne : la page « Responsables et "
                  "consignes » les efface quand vous le décidez.")
    message = ("succes", texte)
    return _rendre_dashboard(request, message, ephemeres_nommes=ephemeres_nommes)


# ---------------------------------------------------------------------------
# Mode formation : réinitialisation des données de démonstration
# ---------------------------------------------------------------------------
def _confirmer_formation(request: Request, erreur: str | None = None):
    """Page de confirmation de la réinitialisation (même motif que la clôture)."""
    return templates.TemplateResponse(
        request, "admin_cloturer.html", {"erreur": erreur, "geste": "formation"})


@router.get("/formation/reinitialiser")
def formation_reinitialiser_confirmer(request: Request):
    """Confirmation sans JavaScript ; 404 hors mode formation, comme le POST."""
    if (garde := _garde(request)):
        return garde
    if not MODE_FORMATION:
        return Response(status_code=404)
    return _confirmer_formation(request)


@router.post("/formation/reinitialiser")
def formation_reinitialiser(request: Request, confirmation: str = Form("")):
    """
    Vide puis repeuple les bases de l'instance (jeux fictifs, prêts, tournoi
    d'exemple — voir `app.formation`). Lien visible UNIQUEMENT si
    MODE_FORMATION=1 (voir `admin_dashboard.html`), confirmation exigée
    (`confirmation=oui`, lot admin-1) ; on revérifie ici côté
    serveur pour ne jamais exécuter cette action sur une instance de
    production même en cas d'appel direct de la route.

    Sûr par construction : l'instance de formation ne connaît que ses propres
    bases jetables (aucun routage dynamique de connexion dans le code).
    """
    if (garde := _garde(request)):
        return garde
    if not MODE_FORMATION:
        return Response(status_code=404)
    # « Tout ce qui a été modifié sera perdu » : même page de confirmation
    # que la clôture (lot admin-1). Sans la case, rien n'est effacé.
    if confirmation != "oui":
        return _confirmer_formation(
            request, "Cochez la case pour confirmer : rien n'a été réinitialisé.")
    resume = formation.peupler()
    # Depuis la route, pas depuis `app.formation` : le même `peupler()` lancé
    # en ligne de commande (`python -m app.formation`, au déploiement) n'a pas
    # de requête et n'a aucune raison d'écrire ici.
    journal.journaliser(request, "admin", "formation_reinitialisee")
    # Origine du catalogue annoncée explicitement : c'est le seul retour visible
    # qui distingue « le CSV du vrai catalogue a bien été repris » (les QR
    # imprimés fonctionnent) d'un repli silencieux sur des jeux fictifs (ils ne
    # fonctionneront pas). Voir app/formation.py, section « CATALOGUE ».
    origine = ("copie du vrai catalogue"
               if resume["catalogue"] == "csv" else "jeux fictifs")
    message = (
        "succes",
        f"Données de formation réinitialisées : {resume['jeux']} jeux "
        f"({origine}), {resume['tournois']} tournois d'exemple et un planning "
        f"bénévole prérempli ({resume['benevoles']} bénévoles).",
    )
    return _rendre_dashboard(request, message)


# Message affiché quand une réinitialisation est refusée (mêmes motifs que la
# prolongation, levés par la même règle `auth._verifier_echeance`). Les deux
# phrases disent que RIEN n'a changé : c'est la question que se pose le
# bureau devant un refus, l'ancien lien marche-t-il encore ?
_REFUS_REINITIALISATION = {
    "date_absente": ("Cette date de fin de validité est illisible : choisissez-la "
                     "dans le calendrier, ou laissez le champ vide pour "
                     "{jours} jours. Le jeton n'a pas changé."),
    "date_passee": ("Cette date est déjà passée : le nouveau lien ne marcherait "
                    "pas. Choisissez une date à venir, ou laissez le champ vide "
                    "pour {jours} jours. Le jeton n'a pas changé."),
}
_REFUS_REINITIALISATION = {motif: texte.format(jours=auth.DUREE_DEFAUT_JOURS)
                           for motif, texte in _REFUS_REINITIALISATION.items()}


# Case non cochée sur la page de confirmation : rien n'est écrit. Deux
# phrases, selon qu'un jeton existe (il n'a pas changé) ou non (rien n'a été
# créé) : c'est la question que se pose le bureau, l'ancien lien marche-t-il ?
_CONFIRMATION_JETON = {
    "reinitialiser": ("Cochez la case pour confirmer la réinitialisation : "
                      "le jeton n'a pas changé."),
    "creer": "Cochez la case pour confirmer : aucun jeton n'a été créé.",
}


def _confirmer_reinitialisation(request: Request, erreur: str | None = None,
                                champ: str | None = None, saisie: str = ""):
    """
    Page de confirmation de la réinitialisation du jeton (série admin, lot 3 ;
    arbitrage 6 : une page plutôt qu'un `confirm()`). L'afficher n'écrit rien
    et ne se journalise pas. Le jeton n'y transite pas : seule son EXISTENCE
    est lue, pour dire « Créer le jeton » quand il n'y en a pas encore
    (premier jeton : rien n'est coupé, le bouton reste vert).

    `champ` désigne le champ fautif (« confirmation » ou « expire ») ; la date
    saisie est rendue telle quelle, jamais perdue.
    """
    conn = get_connection()
    try:
        premier = not auth.jeton_actuel(conn)
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "admin_jeton_reinitialiser.html",
        {"premier": premier, "erreur": erreur, "champ": champ, "saisie": saisie,
         "defaut_jours": auth.DUREE_DEFAUT_JOURS},
    )


@router.get("/jeton/reinitialiser")
def jeton_reinitialiser_confirmer(request: Request):
    """Confirmation sans JavaScript avant de réinitialiser (ou créer) le jeton."""
    if (garde := _garde(request)):
        return garde
    return _confirmer_reinitialisation(request)


@router.post("/jeton/reinitialiser")
def jeton_reinitialiser(request: Request, expire: str = Form(""),
                        confirmation: str = Form("")):
    """
    Génère un nouveau jeton bénévole (invalide les anciens) puis ramène à
    l'écran « Accès bénévole ».

    Exige `confirmation=oui` (lot admin-3) : sans elle, la page de
    confirmation revient, la date saisie gardée — rien n'est écrit, rien
    n'est journalisé. `expire` (datetime-local, heure locale) fixe la fin de
    validité ; vide → la durée par défaut (1 semaine) est appliquée par
    `auth.reinitialiser_jeton`. Illisible ou passée → la page de confirmation
    revient avec un message, RIEN n'est écrit : même règle que la
    prolongation.
    """
    if (garde := _garde(request)):
        return garde
    saisie = expire.strip()
    if confirmation != "oui":
        conn = get_connection()
        try:
            cle = "reinitialiser" if auth.jeton_actuel(conn) else "creer"
        finally:
            conn.close()
        return _confirmer_reinitialisation(
            request, _CONFIRMATION_JETON[cle], "confirmation", saisie)
    expire_utc = services.local_vers_utc_iso(saisie or None)
    if saisie and expire_utc is None:
        # Saisie présente mais illisible : `local_vers_utc_iso` répond None
        # comme pour un champ vide, et c'est ainsi qu'elle retombait sur la
        # durée par défaut. Seul le champ VIDE vaut « défaut ».
        return _confirmer_reinitialisation(
            request, _REFUS_REINITIALISATION["date_absente"], "expire", saisie)
    conn = get_connection()
    try:
        try:
            auth.reinitialiser_jeton(conn, expire_utc)
        except ValueError as refus:
            return _confirmer_reinitialisation(
                request, _REFUS_REINITIALISATION.get(
                    str(refus), _REFUS_REINITIALISATION["date_absente"]),
                "expire", saisie)
        # L'ÉCHÉANCE seulement — jamais le jeton lui-même, ni son empreinte
        # (§8). C'est pourtant l'information utile : après coup, « tous les
        # téléphones se sont déconnectés » s'explique par cette ligne et par
        # la date de validité qu'elle porte.
        # Journal : horodatage brut « HH:MM » (spécification § 5).
        expire_brut = services.format_local_brut(auth.expiration_jeton(conn))
    finally:
        conn.close()
    journal.journaliser(
        request, "admin", "jeton_reinitialise",
        objet=f"valable jusqu'au {expire_brut}" if expire_brut else None,
    )
    return RedirectResponse("/admin/jeton", status_code=303)


# Message affiché quand une prolongation est refusée, par motif levé par
# `auth.prolonger_jeton`. Jamais d'erreur brute : l'écran est réaffiché, rien
# n'est écrit, et la phrase dit quoi faire.
_REFUS_PROLONGATION = {
    "sans_jeton": ("Aucun jeton n'est actif : il n'y a rien à prolonger. "
                   "Utilisez « Créer le jeton » pour en créer un."),
    "date_absente": ("Choisissez la nouvelle date de fin de validité avant "
                     "d'appuyer sur « Prolonger sans changer le lien »."),
    "date_passee": ("Cette date est déjà passée : choisissez une date à venir. "
                    "Rien n'a été modifié."),
}


@router.post("/jeton/prolonger")
def jeton_prolonger(request: Request, expire: str = Form("")):
    """
    Repousse l'échéance du jeton bénévole SANS changer le jeton (SEC-12).

    Le lien d'activation reste le même : rien à rediffuser, et les téléphones
    déjà activés continuent (y compris après une échéance passée par surprise,
    leur cookie vivant bien au-delà — `auth.DUREE_COOKIE_JETON`).

    Dans la même transaction, l'échéance est reportée sur les appareils de la
    génération en vigueur, pour que la liste des appareils ne les déclare pas
    « Validité dépassée » à tort.

    Ce n'est PAS une révocation : pour retirer l'accès, seule la
    réinitialisation fait foi.
    """
    if (garde := _garde_bureau(request)):
        return garde
    expire_utc = services.local_vers_utc_iso(expire.strip() or None)
    conn = get_connection()
    try:
        try:
            with services.transaction(conn):
                auth.prolonger_jeton(conn, expire_utc)
                services.aligner_echeance_appareils(
                    conn, services.empreinte_jeton(auth.jeton_actuel(conn)), expire_utc
                )
        except ValueError as refus:
            return _page_jeton(
                request, ("erreur", _REFUS_PROLONGATION.get(
                    str(refus), _REFUS_PROLONGATION["date_absente"]))
            )
        expire_lisible = services.format_local(expire_utc)
        expire_brut = services.format_local_brut(expire_utc)
    finally:
        conn.close()
    # Sur le modèle exact de `jeton_reinitialise` : l'ÉCHÉANCE, jamais le jeton
    # ni son empreinte (§8).
    journal.journaliser(
        request, "admin", "jeton_prolonge",
        objet=f"valable jusqu'au {expire_brut}",
    )
    return _page_jeton(
        request, ("succes", f"Accès bénévole prolongé jusqu'au {expire_lisible}. "
                            "Le lien n'a pas changé : rien à rediffuser.")
    )


# ---------------------------------------------------------------------------
# Fonctionnalités : activer / désactiver les modules
# ---------------------------------------------------------------------------
def _page_fonctionnalites(request: Request, message: tuple | None = None):
    """Rend la page de gestion des fonctionnalités (réutilisée par GET et POST)."""
    from app.modules import (
        DESCRIPTIONS_ETATS, ETATS_VALIDES, LABELS_ETATS, MODULES,
        etats_valides_module, lire_etats_modules,
    )

    conn = get_connection()
    try:
        etats = lire_etats_modules(conn)
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "admin_fonctionnalites.html",
        {
            "modules": MODULES,
            "etats": etats,
            "etats_valides": ETATS_VALIDES,
            # Les colonnes restent les quatre mêmes pour tout le tableau ;
            # ce dictionnaire dit, module par module, lesquelles portent un
            # bouton — le carnet de maintenance n'accepte pas « Visible par
            # tous » (app/modules.py, drapeau `jamais_public`).
            "etats_du_module": {nom: etats_valides_module(nom) for nom in MODULES},
            "labels_etats": LABELS_ETATS,
            "descriptions_etats": DESCRIPTIONS_ETATS,
            "message": message,
        },
    )


@router.get("/fonctionnalites")
def fonctionnalites_formulaire(request: Request):
    """Affiche la page de gestion de la visibilité des modules."""
    if (garde := _garde(request)):
        return garde
    message = None
    if request.query_params.get("ok") == "1":
        message = ("succes", "Réglages enregistrés.")
    elif request.query_params.get("ok") == "0":
        message = ("succes", "Aucun réglage n'a changé : rien n'a été modifié.")
    return _page_fonctionnalites(request, message)


@router.post("/fonctionnalites")
def fonctionnalites_enregistrer(request: Request,
                                form: FormData = Depends(envois.formulaire)):
    """
    Enregistre l'état de chaque module soumis dans le formulaire,
    puis redirige vers le GET (pattern POST-Redirect-GET).
    """
    if (garde := _garde(request)):
        return garde
    from app.modules import (
        LABELS_ETATS, MODULES, ecrire_etat_module, etats_valides_module,
        lire_etats_modules,
    )

    conn = get_connection()
    try:
        # État lu AVANT écriture : le formulaire renvoie TOUS les modules à
        # chaque enregistrement, y compris ceux auxquels on n'a pas touché.
        # Journaliser la soumission entière produirait six lignes identiques
        # à chaque passage sur la page ; on ne garde que les changements réels
        # — une ligne par module, lisible telle quelle dans le journal.
        avant = lire_etats_modules(conn)
        soumis, changements = [], []
        for nom in MODULES:
            etat = str(form.get(f"module_{nom}", ""))
            # `etats_valides_module` et non `ETATS_VALIDES` : un « tous »
            # posté à la main sur un module `jamais_public` est ignoré ici
            # comme n'importe quelle valeur inconnue — jamais d'erreur brute,
            # l'état précédent est conservé.
            if etat in etats_valides_module(nom):
                soumis.append((nom, etat))
                if etat != avant.get(nom):
                    changements.append((nom, etat))
        # Lot admin-3 : « Enregistrer » est désormais toujours actif (il
        # restait désactivé sans JavaScript). Un enregistrement SANS
        # changement n'écrit rien, pour que cliquer sans rien toucher n'inscrive
        # pas les états par défaut en base (le défaut d'un module ne joue que
        # tant que le formulaire n'a jamais rien enregistré). Dès qu'un état
        # change, tous les modules soumis sont inscrits, comme avant.
        if changements:
            for nom, etat in soumis:
                ecrire_etat_module(conn, nom, etat)
    finally:
        conn.close()
    for nom, etat in changements:
        journal.journaliser(
            request, "admin", "module_modifie",
            objet=f"{MODULES[nom]['label']} → {LABELS_ETATS.get(etat, etat)}",
            ref=nom,
        )
    return RedirectResponse(
        "/admin/fonctionnalites?ok=1" if changements else "/admin/fonctionnalites?ok=0",
        status_code=303)


# ---------------------------------------------------------------------------
# Listes réglables (série admin, lot 2) : types de séance, publics, lieux et
# tables (base des tournois), catégories de signalement et emplacements du
# local (base de prêt). Une seule macro les rend (`_liste_reglable.html`) et
# une seule page confirme leur suppression (`admin_supprimer_entree.html`).
#
# ARBITRAGE : l'uniformisation se fait côté route, par un RÉGLAGE de même
# forme pour les cinq (dictionnaire décrit en tête de `_liste_reglable.html`),
# plutôt que par des paramètres nommés de la macro. Trois lecteurs s'en
# servent : la macro, la page de confirmation et la route elle-même (adresse
# de retour, libellés des messages) ; les listes du programme en avaient déjà
# un (`_LISTES_PROGRAMME`). Les routes des catégories et du rangement restent
# écrites à la main, hors de la fabrique du programme : elles vivent dans une
# autre base, et un service ne traverse jamais une autre base.
#
# Le TITRE d'une liste qui a sa propre page est lu dans `admin_menu.ENTREES`
# (seul domicile du libellé du menu) — dans `section_jeux.ENTREES` pour les
# outils de « Jeux et boîtes », depuis le lot grand-ecran-3, et dans
# `section_tournois.ENTREES` pour les listes du programme, depuis le lot
# grand-ecran-4 : le `<h1>` et l'entrée du menu ne peuvent plus diverger.
# ---------------------------------------------------------------------------
MESSAGE_SUPPRESSION_NON_CONFIRMEE = (
    "Cochez la case pour confirmer la suppression : rien n'a été supprimé."
)
MESSAGE_ENTREE_INTROUVABLE = (
    "Entrée introuvable : elle a sans doute déjà été supprimée. Rien n'a été modifié."
)


def _confirmer_suppression(request: Request, liste: dict, id_entree: int, nom: str,
                           erreur: str | None = None):
    """
    Page de confirmation commune aux cinq listes réglables. L'afficher
    n'écrit rien et ne se journalise pas (aucune action neuve au journal).
    """
    return templates.TemplateResponse(
        request, "admin_supprimer_entree.html",
        {"liste": liste, "id_entree": id_entree, "nom": nom, "erreur": erreur},
    )


_LISTE_EMPLACEMENTS = {
    "base": "/admin/rangement/emplacements", "retour": "/admin/rangement#liste-entrees",
    "cle": "id_emplacement", "titre": "Emplacements locaux",
    "intitule": "Emplacements locaux", "ajouter": "un emplacement",
    "exemple": "ex. Étagère 3", "etat_actif": "Actif", "etat_archive": "Archivé",
    "usage_titre": "Boîtes", "usage_un": "boîte", "usage_des": "boîtes",
    "modifier": "Renommer", "icone": False, "tables": False,
}


# ---------------------------------------------------------------------------
# Rangement des boîtes : contexte actif, visibilité publique, liste des
# emplacements locaux (voir docs/conception-rangement.md §8). Toutes les
# actions structurantes (créer/renommer/archiver/réactiver/supprimer/
# réordonner) suivent le motif POST-Redirect-GET déjà utilisé par le planning
# bénévole (`app/planning/routes.py::_retour`) : un message texte simple
# transite en query string (`?msg=...`), toujours affiché en confirmation
# (pas de distinction succès/erreur — les actions invalides sont refusées
# silencieusement côté service, jamais bloquant).
# ---------------------------------------------------------------------------
def _page_rangement(request: Request, message: str | None = None):
    conn = get_connection()
    try:
        contexte = services.rangement_contexte(conn)
        visibilite = services.rangement_visibilite(conn)
        emplacements = services.lister_emplacements_rangement(conn)
        # Compteur affiché en tête d'écran + lien vers la page des manques (§4.d).
        nb_manques = services.compter_exemplaires_sans_emplacement(conn)
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "admin_rangement.html",
        {
            "contexte": contexte,
            "visibilite": visibilite,
            "emplacements": emplacements,
            "contextes": services.RANGEMENT_CONTEXTES,
            "visibilites": services.RANGEMENT_VISIBILITES,
            "message": message,
            "nb_manques": nb_manques,
            "liste": _LISTE_EMPLACEMENTS,
        },
    )


@router.get("/rangement")
def rangement_page(request: Request):
    """Écran dédié : contexte actif, visibilité publique, liste des emplacements locaux."""
    if (garde := _garde_bureau(request)):
        return garde
    return _page_rangement(request, request.query_params.get("msg"))


@router.post("/rangement/contexte")
def rangement_contexte_enregistrer(request: Request, contexte: str = Form("")):
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        valide = contexte in services.RANGEMENT_CONTEXTES
        if valide:
            services.ecrire_rangement_contexte(conn, contexte)
    finally:
        conn.close()
    # Ce réglage change la SIGNIFICATION du geste de rangement pour tout le
    # monde (texte libre par boîte / emplacement de la liste du local) : savoir
    # quand il a basculé est exactement le genre de question qu'on se pose
    # après coup en constatant des emplacements « disparus ».
    journal.journaliser(
        request, "rangement", "rangement_contexte_modifie",
        objet=contexte or None, ok=valide,
        detail=None if valide else "contexte_inconnu",
    )
    return RedirectResponse(
        "/admin/rangement?msg=" + quote("Contexte de rangement enregistré."), status_code=303
    )


@router.post("/rangement/visibilite")
def rangement_visibilite_enregistrer(request: Request, visibilite: str = Form("")):
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        valide = visibilite in services.RANGEMENT_VISIBILITES
        if valide:
            services.ecrire_rangement_visibilite(conn, visibilite)
    finally:
        conn.close()
    journal.journaliser(
        request, "rangement", "rangement_visibilite_modifiee",
        objet=visibilite or None, ok=valide,
        detail=None if valide else "visibilite_inconnue",
    )
    return RedirectResponse(
        "/admin/rangement?msg=" + quote("Visibilité publique enregistrée."), status_code=303
    )


@router.post("/rangement/emplacements")
def rangement_emplacement_creer(request: Request, nom: str = Form("")):
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        resultat = services.obtenir_ou_creer_emplacement_rangement(conn, nom)
    finally:
        conn.close()
    if resultat is None:
        msg = "Nom manquant : rien n'a été ajouté."
    else:
        _id, cree = resultat
        msg = "Emplacement ajouté." if cree else "Cet emplacement existait déjà — rien de dupliqué."
    return RedirectResponse("/admin/rangement?msg=" + quote(msg), status_code=303)


@router.post("/rangement/emplacements/{id_emplacement:int}/renommer")
def rangement_emplacement_renommer(request: Request, id_emplacement: int, nom: str = Form("")):
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        ok = services.renommer_emplacement_rangement(conn, id_emplacement, nom)
    finally:
        conn.close()
    msg = "Emplacement renommé." if ok else "Nom manquant : rien n'a été modifié."
    return RedirectResponse("/admin/rangement?msg=" + quote(msg), status_code=303)


@router.post("/rangement/emplacements/{id_emplacement:int}/archiver")
def rangement_emplacement_archiver(request: Request, id_emplacement: int):
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        services.archiver_emplacement_rangement(conn, id_emplacement)
    finally:
        conn.close()
    msg = "Emplacement archivé — il n'apparaît plus dans les menus de saisie."
    return RedirectResponse("/admin/rangement?msg=" + quote(msg), status_code=303)


@router.post("/rangement/emplacements/{id_emplacement:int}/reactiver")
def rangement_emplacement_reactiver(request: Request, id_emplacement: int):
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        services.reactiver_emplacement_rangement(conn, id_emplacement)
    finally:
        conn.close()
    return RedirectResponse(
        "/admin/rangement?msg=" + quote("Emplacement réactivé."), status_code=303
    )


@router.get("/rangement/emplacements/{id_emplacement:int}/supprimer")
def rangement_emplacement_supprimer_confirmer(request: Request, id_emplacement: int):
    """Confirmation sans JavaScript avant de supprimer un emplacement."""
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        emplacement = services.get_emplacement_rangement(conn, id_emplacement)
    finally:
        conn.close()
    if emplacement is None:
        return RedirectResponse(
            "/admin/rangement?msg=" + quote(MESSAGE_ENTREE_INTROUVABLE), status_code=303)
    return _confirmer_suppression(request, _LISTE_EMPLACEMENTS, id_emplacement,
                                  emplacement["nom"])


@router.post("/rangement/emplacements/{id_emplacement:int}/supprimer")
def rangement_emplacement_supprimer(request: Request, id_emplacement: int,
                                    confirmation: str = Form("")):
    """
    Suppression confirmée (case `confirmation=oui`). Sans la case, la page de
    confirmation revient avec un message : rien n'est supprimé. Hors journal,
    comme avant (le vocabulaire de `app/journal.py` n'a pas d'action pour les
    emplacements, et ce lot n'en ajoute aucune).
    """
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        emplacement = services.get_emplacement_rangement(conn, id_emplacement)
        if emplacement is None:
            return RedirectResponse(
                "/admin/rangement?msg=" + quote(MESSAGE_ENTREE_INTROUVABLE), status_code=303)
        if confirmation != "oui":
            return _confirmer_suppression(request, _LISTE_EMPLACEMENTS, id_emplacement,
                                          emplacement["nom"], MESSAGE_SUPPRESSION_NON_CONFIRMEE)
        ok = services.supprimer_emplacement_rangement(conn, id_emplacement)
    finally:
        conn.close()
    msg = (
        "Emplacement supprimé définitivement." if ok else
        "Suppression refusée : des boîtes y sont rangées, ou un lieu, un rendez-vous "
        "ou une sortie de valise le porte encore. Archivez-le plutôt."
    )
    return RedirectResponse("/admin/rangement?msg=" + quote(msg), status_code=303)


@router.post("/rangement/emplacements/{id_emplacement:int}/monter")
def rangement_emplacement_monter(request: Request, id_emplacement: int):
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        services.deplacer_emplacement_rangement(conn, id_emplacement, "haut")
    finally:
        conn.close()
    return RedirectResponse("/admin/rangement", status_code=303)


@router.post("/rangement/emplacements/{id_emplacement:int}/descendre")
def rangement_emplacement_descendre(request: Request, id_emplacement: int):
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        services.deplacer_emplacement_rangement(conn, id_emplacement, "bas")
    finally:
        conn.close()
    return RedirectResponse("/admin/rangement", status_code=303)


# ---------------------------------------------------------------------------
# Programme du week-end : CRUD des trois LISTES administrables, les TYPES, les
# PUBLICS visés (docs/conception-programme.md §4.1/§6.3) et les LIEUX
# (docs/conception-creneaux.md §3.1), groupe « Événement » du tableau de bord.
# Patron EXACT du rangement ci-dessus (même style de table, mêmes actions,
# message en query string) : seule différence, ces listes vivent dans la base
# SÉPARÉE des tournois (`data/tournoi.db`), d'où `get_tournoi_connection` au
# lieu de `get_connection`. La saisie des ÉLÉMENTS eux-mêmes reste bénévole
# (jeton), voir `app/tournoi/routes_programme.py`.
#
# Une seule série de routes, déclarée trois fois par `_routes_liste_programme`,
# plutôt que trois copies : seuls l'adresse, les libellés, la colonne en plus
# (icône des types, nombre de tables des lieux) et les actions de journal
# diffèrent. Archiver, réactiver et réordonner restent hors journal
# (ajustements de présentation, voir le vocabulaire de `app/journal.py`).
#
# Le NOMBRE DE TABLES d'un lieu est le seul champ qui peut être refusé : la
# page est alors rendue directement (400), message en tête et saisie gardée
# dans le formulaire concerné, plutôt qu'une redirection qui la perdrait.
# Il n'entre jamais dans le journal : le nom suffit.
# ---------------------------------------------------------------------------
_LISTES_PROGRAMME = {
    "types": {
        "chemin": "/programme-types", "titre": section_tournois.ENTREES["types"].libelle,
        "intitule": "Types", "un": "Type", "ajouter": "un type", "icone": True, "tables": False,
        "suggestions": False, "action": "programme_type",
        "usage_titre": "Éléments", "usage_un": "élément", "usage_des": "éléments",
        "exemple": "ex. Blind-test",
        "intro": ("La liste utilisée pour classer les éléments du programme du "
                  "week-end (animations, ateliers, initiations…)."),
    },
    "publics": {
        "chemin": "/programme-publics", "titre": section_tournois.ENTREES["publics"].libelle,
        "intitule": "Publics", "un": "Public", "ajouter": "un public", "icone": False, "tables": False,
        "suggestions": False, "action": "programme_public",
        "usage_titre": "Éléments", "usage_un": "élément", "usage_des": "éléments",
        "exemple": "ex. Joueurs débutants",
        "intro": ("La liste des publics visés que l'on coche sur chaque élément "
                  "du programme, et selon laquelle le public peut filtrer la "
                  "page Programme."),
    },
    # Lieux : depuis le lot creneaux-2, tournois ET éléments s'y rattachent
    # (un créneau porte la clé du lieu) ; le compte d'usage les compte tous,
    # et la suppression d'un lieu utilisé est refusée comme pour les types.
    "lieux": {
        "chemin": "/programme-lieux", "titre": section_tournois.ENTREES["lieux"].libelle,
        "intitule": "Lieux", "un": "Lieu", "ajouter": "un lieu", "icone": False, "tables": True,
        "suggestions": True, "action": "programme_lieu",
        "usage_titre": "Utilisé par", "usage_un": "tournoi ou élément",
        "usage_des": "tournois et éléments",
        "exemple": "ex. Scène",
        "intro": ("La liste des zones de la salle où se tiennent les activités "
                  "(une scène, une salle annexe, un coin enfants…), chacune "
                  "avec le nombre de jeux qui peuvent s'y jouer en même temps."),
    },
}


def _routes_liste_programme(liste: str) -> None:
    base = "/admin" + _LISTES_PROGRAMME[liste]["chemin"]
    cle = programme_services.cle_liste(liste)
    # Le réglage complet de la liste réglable (forme décrite dans
    # `_liste_reglable.html`) : ce qui est propre à la liste, plus ce que la
    # fabrique sait seule (adresse, clé) et ce qui est commun aux trois.
    cfg = {
        **_LISTES_PROGRAMME[liste], "base": base, "retour": base, "cle": cle,
        "etat_actif": "Actif", "etat_archive": "Archivé",
        "modifier": "Enregistrer" if _LISTES_PROGRAMME[liste]["tables"] else "Renommer",
    }

    def _vers_liste(msg: str | None = None):
        return RedirectResponse(base + ("?msg=" + quote(msg) if msg else ""), status_code=303)

    def _rendre(request: Request, *, message: str | None = None, erreur: str | None = None,
                saisie: dict | None = None, status_code: int = 200):
        """
        La page de la liste. `erreur` + `saisie` : une saisie refusée (nombre
        de tables), rendue dans le formulaire d'où elle vient (`saisie["id"]`,
        None pour l'ajout).
        """
        conn = get_tournoi_connection()
        try:
            entrees = programme_services.lister_liste(conn, liste, actifs_seulement=False)
            suggestions = (programme_services.suggestions_lieux(conn)
                           if cfg["suggestions"] else [])
        finally:
            conn.close()
        return templates.TemplateResponse(
            request, "admin_programme_liste.html",
            {"entrees": entrees, "cfg": cfg, "base": base, "cle": cle,
             "message": message, "erreur": erreur, "saisie": saisie,
             "suggestions": suggestions},
            status_code=status_code,
        )

    def _lire_tables(tables: str) -> int | None:
        """Nombre de tables d'un lieu ; None pour les autres listes."""
        return programme_services.lire_nombre_tables(tables) if cfg["tables"] else None

    def page(request: Request):
        if (garde := _garde_bureau(request)):
            return garde
        return _rendre(request, message=request.query_params.get("msg"))

    def creer(request: Request, nom: str = Form(""), icone: str = Form(""),
              tables: str = Form("")):
        if (garde := _garde_bureau(request)):
            return garde
        try:
            nombre = _lire_tables(tables)
        except programme_services.NombreTablesInvalide as refus:
            return _rendre(request, erreur=str(refus), status_code=400,
                           saisie={"id": None, "nom": nom, "tables": tables})
        conn = get_tournoi_connection()
        try:
            cree = programme_services.creer_entree(conn, liste, nom, icone, nombre)
        finally:
            conn.close()
        journal.journaliser(
            request, "programme", cfg["action"] + "_cree",
            objet=nom.strip() or None, ref=str(cree) if cree is not None else None,
            ok=cree is not None, detail=None if cree is not None else "nom_manquant",
        )
        return _vers_liste(f"{cfg['un']} ajouté." if cree is not None
                           else "Nom manquant : rien n'a été ajouté.")

    def renommer(request: Request, id_entree: int, nom: str = Form(""), icone: str = Form(""),
                 tables: str = Form("")):
        if (garde := _garde_bureau(request)):
            return garde
        try:
            nombre = _lire_tables(tables)
        except programme_services.NombreTablesInvalide as refus:
            return _rendre(request, erreur=str(refus), status_code=400,
                           saisie={"id": id_entree, "nom": nom, "tables": tables})
        conn = get_tournoi_connection()
        try:
            ok = programme_services.renommer_entree(conn, liste, id_entree, nom, icone, nombre)
        finally:
            conn.close()
        journal.journaliser(
            request, "programme", cfg["action"] + "_modifie",
            objet=nom.strip() or None, ref=str(id_entree), ok=ok,
            detail=None if ok else "nom_manquant",
        )
        fait = f"{cfg['un']} enregistré." if cfg["tables"] else f"{cfg['un']} renommé."
        return _vers_liste(fait if ok else "Nom manquant : rien n'a été modifié.")

    def archiver(request: Request, id_entree: int):
        if (garde := _garde_bureau(request)):
            return garde
        conn = get_tournoi_connection()
        try:
            programme_services.archiver_entree(conn, liste, id_entree)
        finally:
            conn.close()
        return _vers_liste(f"{cfg['un']} archivé — il n'apparaît plus dans les formulaires de saisie.")

    def reactiver(request: Request, id_entree: int):
        if (garde := _garde_bureau(request)):
            return garde
        conn = get_tournoi_connection()
        try:
            programme_services.reactiver_entree(conn, liste, id_entree)
        finally:
            conn.close()
        return _vers_liste(f"{cfg['un']} réactivé.")

    def confirmer_suppression(request: Request, id_entree: int):
        """Confirmation sans JavaScript avant la suppression (arbitrage 6)."""
        if (garde := _garde_bureau(request)):
            return garde
        conn = get_tournoi_connection()
        try:
            entree = programme_services.get_entree(conn, liste, id_entree)
        finally:
            conn.close()
        if entree is None:
            return _vers_liste(MESSAGE_ENTREE_INTROUVABLE)
        return _confirmer_suppression(request, cfg, id_entree, entree["nom"])

    def supprimer(request: Request, id_entree: int, confirmation: str = Form("")):
        """
        Suppression confirmée (case `confirmation=oui`). Sans la case, la page
        de confirmation revient : rien n'est supprimé, rien n'est journalisé.
        Une entrée introuvable ramène à la liste avec un message, hors journal.
        """
        if (garde := _garde_bureau(request)):
            return garde
        conn = get_tournoi_connection()
        try:
            avant = programme_services.get_entree(conn, liste, id_entree)
            if avant is None:
                return _vers_liste(MESSAGE_ENTREE_INTROUVABLE)
            if confirmation != "oui":
                return _confirmer_suppression(request, cfg, id_entree, avant["nom"],
                                              MESSAGE_SUPPRESSION_NON_CONFIRMEE)
            ok = programme_services.supprimer_entree(conn, liste, id_entree)
        finally:
            conn.close()
        journal.journaliser(
            request, "programme", cfg["action"] + "_supprime",
            objet=avant["nom"], ref=str(id_entree),
            ok=ok, detail=None if ok else "rattache",
        )
        return _vers_liste(
            f"{cfg['un']} supprimé définitivement." if ok else
            "Suppression refusée : des éléments de programme y sont encore rattachés."
        )

    def deplacer(sens: str):
        def action(request: Request, id_entree: int):
            if (garde := _garde_bureau(request)):
                return garde
            conn = get_tournoi_connection()
            try:
                programme_services.reordonner_liste(conn, liste, id_entree, sens)
            finally:
                conn.close()
            return _vers_liste()
        return action

    chemin = cfg["chemin"]
    router.add_api_route(chemin, page, methods=["GET"], name=f"programme_{liste}_page")
    router.add_api_route(chemin, creer, methods=["POST"], name=f"programme_{liste}_creer")
    router.add_api_route(
        f"{chemin}/{{id_entree:int}}/supprimer", confirmer_suppression, methods=["GET"],
        name=f"programme_{liste}_supprimer_confirmer",
    )
    for suffixe, fonction in (
        ("renommer", renommer), ("archiver", archiver), ("reactiver", reactiver),
        ("supprimer", supprimer), ("monter", deplacer("haut")), ("descendre", deplacer("bas")),
    ):
        router.add_api_route(
            f"{chemin}/{{id_entree:int}}/{suffixe}", fonction, methods=["POST"],
            name=f"programme_{liste}_{suffixe}",
        )


_routes_liste_programme("types")
_routes_liste_programme("publics")
_routes_liste_programme("lieux")


# ---------------------------------------------------------------------------
# Carnet de maintenance : CRUD de la liste des CATÉGORIES de signalement
# (docs/conception-signalements.md §2). Patron EXACT du rangement et des types
# de programme ci-dessus — mêmes actions, même style de table, message en
# query string. Ces catégories vivent dans la base de PRÊT (`get_connection`),
# comme les emplacements de rangement.
#
# La consigne affichée sur cet écran (« cette liste est lue au comptoir ») n'est
# pas décorative : l'objection consignée au §2 de la note contre une liste
# ouverte porte sur l'enflure, qu'on ne peut freiner qu'en la rappelant à
# l'endroit exact où l'on ajoute une entrée.
# ---------------------------------------------------------------------------
_LISTE_CATEGORIES = {
    "base": "/admin/categories-signalement", "retour": "/admin/categories-signalement",
    "cle": "id_categorie", "titre": section_jeux.ENTREES["categories"].libelle,
    "intitule": "Catégories", "ajouter": "une catégorie",
    "exemple": "ex. Jeton manquant", "etat_actif": "Active", "etat_archive": "Archivée",
    "usage_titre": "Signalements", "usage_un": "signalement", "usage_des": "signalements",
    "modifier": "Renommer", "icone": False, "tables": False,
}


def _categorie_signalement(conn: sqlite3.Connection, id_categorie: int) -> dict | None:
    """
    Une catégorie (active ou archivée), ou None. Pas de requête dédiée dans
    les services : la liste complète tient en quelques entrées par
    construction (§2 de la note, qui met précisément en garde contre son
    enflure).
    """
    return next(
        (c for c in services.lister_categories_signalement(conn)
         if c["id_categorie"] == id_categorie), None
    )


def _page_categories_signalement(request: Request, message: str | None = None):
    conn = get_connection()
    try:
        categories = services.lister_categories_signalement(conn)
    finally:
        conn.close()
    return templates.TemplateResponse(
        request, "admin_categories_signalement.html",
        {"categories": categories, "message": message, "liste": _LISTE_CATEGORIES},
    )


@router.get("/categories-signalement")
def categories_signalement_page(request: Request):
    """Écran dédié : liste des catégories proposées au bénévole qui signale."""
    if (garde := _garde_bureau(request)):
        return garde
    return _page_categories_signalement(request, request.query_params.get("msg"))


@router.post("/categories-signalement")
def categories_signalement_creer(request: Request, nom: str = Form("")):
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        cree = services.creer_categorie_signalement(conn, nom)
    finally:
        conn.close()
    msg = "Catégorie ajoutée." if cree is not None else "Nom manquant : rien n'a été ajouté."
    journal.journaliser(
        request, "pret", "categorie_signalement_creee",
        objet=nom.strip() or None, ref=str(cree) if cree is not None else None,
        ok=cree is not None, detail=None if cree is not None else "nom_manquant",
    )
    return RedirectResponse("/admin/categories-signalement?msg=" + quote(msg), status_code=303)


@router.post("/categories-signalement/{id_categorie:int}/renommer")
def categories_signalement_renommer(request: Request, id_categorie: int, nom: str = Form("")):
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        ok = services.renommer_categorie_signalement(conn, id_categorie, nom)
    finally:
        conn.close()
    # Renommer se répercute sur tout l'historique (référence, pas libellé
    # recopié — §4 de la note) : corriger une faute de frappe ne coupe pas la
    # liste en deux. Raison de plus de journaliser le renommage : c'est la
    # seule action de ce CRUD qui change ce que disent des lignes déjà écrites.
    msg = "Catégorie renommée." if ok else "Nom manquant : rien n'a été modifié."
    journal.journaliser(
        request, "pret", "categorie_signalement_modifiee",
        objet=nom.strip() or None, ref=str(id_categorie), ok=ok,
        detail=None if ok else "nom_manquant",
    )
    return RedirectResponse("/admin/categories-signalement?msg=" + quote(msg), status_code=303)


@router.post("/categories-signalement/{id_categorie:int}/archiver")
def categories_signalement_archiver(request: Request, id_categorie: int):
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        services.archiver_categorie_signalement(conn, id_categorie)
    finally:
        conn.close()
    msg = "Catégorie archivée — elle n'est plus proposée au comptoir."
    return RedirectResponse("/admin/categories-signalement?msg=" + quote(msg), status_code=303)


@router.post("/categories-signalement/{id_categorie:int}/reactiver")
def categories_signalement_reactiver(request: Request, id_categorie: int):
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        services.reactiver_categorie_signalement(conn, id_categorie)
    finally:
        conn.close()
    return RedirectResponse(
        "/admin/categories-signalement?msg=" + quote("Catégorie réactivée."), status_code=303
    )


@router.get("/categories-signalement/{id_categorie:int}/supprimer")
def categories_signalement_supprimer_confirmer(request: Request, id_categorie: int):
    """Confirmation sans JavaScript avant de supprimer une catégorie."""
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        categorie = _categorie_signalement(conn, id_categorie)
    finally:
        conn.close()
    if categorie is None:
        return RedirectResponse(
            "/admin/categories-signalement?msg=" + quote(MESSAGE_ENTREE_INTROUVABLE),
            status_code=303)
    return _confirmer_suppression(request, _LISTE_CATEGORIES, id_categorie, categorie["nom"])


@router.post("/categories-signalement/{id_categorie:int}/supprimer")
def categories_signalement_supprimer(request: Request, id_categorie: int,
                                     confirmation: str = Form("")):
    """
    Suppression confirmée (case `confirmation=oui`). Sans la case, la page de
    confirmation revient : rien n'est supprimé, rien n'est journalisé.
    """
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        # Le libellé est lu AVANT la suppression : après, la ligne de journal
        # ne pourrait plus dire que « la catégorie 4 », ce qui n'aide personne.
        avant = _categorie_signalement(conn, id_categorie)
        if avant is None:
            return RedirectResponse(
                "/admin/categories-signalement?msg=" + quote(MESSAGE_ENTREE_INTROUVABLE),
                status_code=303)
        if confirmation != "oui":
            return _confirmer_suppression(request, _LISTE_CATEGORIES, id_categorie,
                                          avant["nom"], MESSAGE_SUPPRESSION_NON_CONFIRMEE)
        ok = services.supprimer_categorie_signalement(conn, id_categorie)
    finally:
        conn.close()
    msg = (
        "Catégorie supprimée définitivement." if ok else
        "Suppression refusée : des signalements y sont encore rattachés."
    )
    journal.journaliser(
        request, "pret", "categorie_signalement_supprimee",
        objet=avant["nom"], ref=str(id_categorie),
        ok=ok, detail=None if ok else "rattachee",
    )
    return RedirectResponse("/admin/categories-signalement?msg=" + quote(msg), status_code=303)


@router.post("/categories-signalement/{id_categorie:int}/monter")
def categories_signalement_monter(request: Request, id_categorie: int):
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        services.deplacer_categorie_signalement(conn, id_categorie, "haut")
    finally:
        conn.close()
    return RedirectResponse("/admin/categories-signalement", status_code=303)


@router.post("/categories-signalement/{id_categorie:int}/descendre")
def categories_signalement_descendre(request: Request, id_categorie: int):
    if (garde := _garde_bureau(request)):
        return garde
    conn = get_connection()
    try:
        services.deplacer_categorie_signalement(conn, id_categorie, "bas")
    finally:
        conn.close()
    return RedirectResponse("/admin/categories-signalement", status_code=303)


# ---------------------------------------------------------------------------
# Carnet de maintenance : la LISTE des signalements
# (docs/conception-signalements.md §7). Écran de travail du bureau, consulté
# surtout APRÈS l'événement : qu'est-ce qu'on répare, qu'est-ce qu'on rachète.
#
# PAS DE PAGINATION, contrairement à « Ranger les jeux » (piège 4 du lot 3,
# instruit plutôt que recopié) : cette vue liste des incidents, pas le parc.
# Quelques dizaines de lignes par édition — la pagination coûterait un état de
# plus à transporter dans chaque action, pour rien. À reprendre le jour où le
# volume le démentira.
#
# Les deux emplacements (événement ET local) sont ramenés par
# `services.lister_signalements` elle-même, en une jointure : surtout PAS
# `emplacement_actuel`, qui choisit selon le contexte réglé — et le contexte
# est justement repassé en « local » quand on traite une boîte signalée en
# salle (§7).
# ---------------------------------------------------------------------------
# Les états, les libellés, les URL de filtres et la lecture filtrée vivent
# dans `app/carnet.py` : le carnet bénévole (/maintenance, lot agora-5) est le
# MÊME écran à une autre adresse, exports et catégories en moins. Le préfixe
# d'URL est un paramètre — cet écran-ci passe le sien ci-dessous.
PREFIXE_SIGNALEMENTS = "/admin/signalements"


@router.get("/signalements")
def signalements_page(request: Request, etat: str = "ouverts",
                      categorie: str | None = None, msg: str | None = None):
    """
    Carnet de maintenance, version bureau : la liste (partagée avec le carnet
    bénévole via `carnet.contexte_liste`) PLUS les exports, qui restent
    derrière le mot de passe (§7). Le compteur d'ouverts est celui du tableau
    de bord — même service, un seul domicile.
    """
    if (garde := _garde_bureau(request)):
        return garde

    contexte = carnet.contexte_liste(PREFIXE_SIGNALEMENTS, etat, categorie)
    contexte["message"] = msg
    # Les exports emportent la vue courante, filtres compris.
    contexte["url_export_xlsx"] = _url_export_signalements(
        "xlsx", contexte["etat"], contexte["id_categorie"])
    contexte["url_export_pdf"] = _url_export_signalements(
        "pdf", contexte["etat"], contexte["id_categorie"])
    return templates.TemplateResponse(
        request, "admin_signalements.html", contexte
    )


@router.post("/signalements/{id_signalement:int}/traiter")
def signalement_traiter(request: Request, id_signalement: int,
                        etat: str = Form("ouverts"), categorie: str = Form("")):
    """
    Referme un signalement, puis revient sur la liste AVEC LES MÊMES FILTRES
    (d'où les deux champs cachés du formulaire). Idempotent côté service : un
    second appui ne produit ni erreur ni message différent.

    Trois écrans portent ce geste depuis le lot agora-5 — celui-ci, le carnet
    bénévole et la fiche de la boîte : la lecture/écriture est dans
    `services.fermer_signalement`, la décision de journalisation dans
    `carnet.journaliser_traite`.
    """
    if (garde := _garde_bureau(request)):
        return garde
    from app.routes.catalogue import _entier_ou_none

    conn = get_connection()
    try:
        avant = services.fermer_signalement(conn, id_signalement)
    finally:
        conn.close()
    carnet.journaliser_traite(request, avant)
    etat_n = etat if etat in carnet.ETATS else "ouverts"
    return RedirectResponse(
        carnet.url_liste(PREFIXE_SIGNALEMENTS, etat_n, _entier_ou_none(categorie),
                         "Signalement marqué traité."),
        status_code=303,
    )


# ---------------------------------------------------------------------------
# Exports du carnet de maintenance — Excel et PDF (§7)
#
# Depuis CETTE page uniquement, derrière le mot de passe. Surtout pas depuis
# /stats, qui est PUBLIQUE : cette liste nomme des boîtes abîmées et peut
# porter du texte libre saisi au comptoir. La faire sortir par une route
# publique, fût-ce derrière une case à cocher, l'exposerait : même règle que
# pour le numéro de pochette, jamais montré à un visiteur.
#
# Les deux exports respectent les FILTRES actifs : on emporte au local la
# liste qu'on a sous les yeux, pas une autre.
# ---------------------------------------------------------------------------
EN_TETES_SIGNALEMENTS = [
    "Jeu", "Boîte", "Catégorie", "Détail", "Signalé le", "Traité le",
    "Emplacement salle", "Emplacement local",
]


def _url_export_signalements(format_: str, etat: str, id_categorie: int | None) -> str:
    from urllib.parse import urlencode

    params: dict = {"etat": etat}
    if id_categorie is not None:
        params["categorie"] = id_categorie
    return f"/admin/signalements/export.{format_}?" + urlencode(params)


def _signalements_filtres(etat: str, categorie: str | None):
    """
    Relit la liste avec les filtres de la requête — mêmes règles que l'écran
    puisque c'est la même fonction (`carnet.contexte_liste` : valeur inconnue
    ignorée, jamais d'erreur) — et l'enrichit des dates locales.

    Returns:
        (lignes, etat_normalisé, libellé lisible du filtre).
    """
    contexte = carnet.contexte_liste(PREFIXE_SIGNALEMENTS, etat, categorie)
    lignes = contexte["signalements"]

    for l in lignes:
        # Heure LOCALE dans un document destiné à être lu et imprimé : l'ISO
        # UTC de la base n'a pas sa place sous les yeux du bureau.
        l["cree_local"] = services.format_local(l["cree_le"])
        l["traite_local"] = services.format_local(l["traite_le"]) if l["traite_le"] else ""

    filtre_txt = carnet.LIBELLES_ETAT[contexte["etat"]]
    if contexte["id_categorie"] is not None:
        nom = next((c["nom"] for c in contexte["categories"]
                    if c["id_categorie"] == contexte["id_categorie"]), None)
        if nom:
            filtre_txt += f" — catégorie « {nom} »"
    return lignes, contexte["etat"], filtre_txt


@router.get("/signalements/export.xlsx")
def signalements_export_xlsx(request: Request, etat: str = "ouverts",
                             categorie: str | None = None):
    """Télécharge le carnet de maintenance au format Excel (filtres respectés)."""
    if (garde := _garde_bureau(request)):
        return garde
    lignes, _etat, _filtre = _signalements_filtres(etat, categorie)
    donnees = [
        {
            "Jeu": l["jeu_nom"],
            "Boîte": l["id_exemplaire"],
            "Catégorie": l["categorie_nom"] or "",
            "Détail": l["texte"] or "",
            # Cellules horaires : brutes (« HH:MM »), spécification § 5.
            "Signalé le": services.format_local_brut(l["cree_le"]),
            "Traité le": services.format_local_brut(l["traite_le"]),
            "Emplacement salle": l["emplacement_evenement"] or "",
            "Emplacement local": l["emplacement_local_nom"] or "",
        }
        for l in lignes
    ]
    return Response(
        content=exports.tableau_xlsx(EN_TETES_SIGNALEMENTS, donnees, "Signalements"),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="signalements.xlsx"'},
    )


@router.get("/signalements/export.pdf")
def signalements_export_pdf(request: Request, etat: str = "ouverts",
                            categorie: str | None = None):
    """Télécharge la liste imprimable des signalements (filtres respectés)."""
    if (garde := _garde_bureau(request)):
        return garde
    lignes, _etat, filtre_txt = _signalements_filtres(etat, categorie)
    # Couleur d'identité (lot 3c) : la ROUTE la lit et la transmet — voir la
    # note en tête d'app/exports.py. `theme_association()` ne lève jamais et
    # renvoie toujours un `#rrggbb` effectif (l'anthracite par défaut).
    couleur = services.theme_association()["couleur"]
    return Response(
        content=exports.signalements_pdf(lignes, filtre_txt, couleur),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="signalements.pdf"'},
    )


# ---------------------------------------------------------------------------
# « Ranger les jeux » (§13, addendum post-phase 1) : affectation en lot par
# JEU (pas par exemplaire) — réutilise services.lister_catalogue (mêmes
# filtres que le catalogue public, categorie/q/age/joueurs, AUCUNE logique de
# filtre réimplémentée, §13.2) puis enrichit avec services.rangement_par_titre
# pour l'état de rangement dans le contexte actif. Remplace l'ancienne page
# des manques (grain exemplaire, §4.d de la phase 1) : combler les trous en
# masse comme réaffecter une catégorie entière se font désormais depuis ce
# même écran, via l'interrupteur "afficher aussi les jeux déjà rangés".
# ---------------------------------------------------------------------------
PAR_PAGE_RANGER = 50  # grain titre : jusqu'à ~600 lignes au total, pagination sobre

# Issue de « Appliquer », par code : (gravité, texte). Le code voyage dans
# l'URL de retour, jamais le texte : avant, la page affichait tel quel un
# `msg` libre venu de l'adresse, et toujours en vert, refus compris. La
# gravité choisit la classe (`resultat-<gravité>`) et le rôle ARIA : un refus
# est une alerte. « applique » se complète avec les nombres de l'URL
# (`_message_ranger`), des entiers et rien d'autre.
MESSAGES_RANGER = {
    "applique": ("ok", "Emplacement appliqué."),
    "aucune": ("info", "Aucune boîte modifiée (sélection vide, ou tout était "
                       "déjà rempli)."),
    "emplacement_requis": ("attention", "Emplacement requis : rien n'a été "
                                        "modifié."),
    "portee_inconnue": ("attention", "Choix non reçu : rien n'a été modifié. "
                                     "Touchez à nouveau le bouton « Appliquer » "
                                     "voulu."),
    "categorie_inconnue": ("attention", "Cette catégorie n'existe plus (un "
                                        "import a pu la retirer entre-temps) : "
                                        "rien n'a été modifié. Choisissez à "
                                        "nouveau le filtre, puis appliquez."),
}


def _message_ranger(code: str | None, titres: int | None,
                    boites: int | None) -> dict | None:
    """
    Le message à afficher pour un code de `MESSAGES_RANGER`, ou None (code
    absent ou inconnu : une ancienne adresse qui portait un texte libre
    n'affiche plus rien). {"gravite", "texte"}.
    """
    if code not in MESSAGES_RANGER:
        return None
    gravite, texte = MESSAGES_RANGER[code]
    if code == "applique" and titres and boites and titres > 0 and boites > 0:
        texte = (f"Emplacement appliqué à {titres} "
                 f"{services.pluriel(titres, 'jeu', 'jeux')} ({boites} "
                 f"{services.pluriel(boites, 'boîte', 'boîtes')}).")
    return {"gravite": gravite, "texte": texte}


def _url_ranger(
    categorie: str | None, q: str | None, age: int | None, joueurs: int | None,
    tous: bool, page: int, msg: str | None = None,
    titres: int | None = None, boites: int | None = None,
) -> str:
    """
    URL de /admin/rangement/ranger avec filtres + interrupteur + page, et
    l'issue de « Appliquer » : `msg` est un CODE de `MESSAGES_RANGER`,
    `titres` et `boites` ses nombres.
    """
    from urllib.parse import urlencode

    params: dict = {}
    if categorie:
        params["categorie"] = categorie
    if q:
        params["q"] = q
    if age is not None:
        params["age"] = age
    if joueurs is not None:
        params["joueurs"] = joueurs
    if tous:
        params["tous"] = 1
    if page and page != 1:
        params["page"] = page
    if msg:
        params["msg"] = msg
        if titres is not None:
            params["titres"] = titres
        if boites is not None:
            params["boites"] = boites
    requete = urlencode(params)
    return "/admin/rangement/ranger" + (f"?{requete}" if requete else "")


@router.get("/rangement/ranger")
def rangement_ranger_jeux(
    request: Request, categorie: str | None = None, q: str | None = None,
    age: str | None = None, joueurs: str | None = None, tous: int = 0, page: int = 1,
    msg: str | None = None, titres: str | None = None, boites: str | None = None,
):
    """
    Vue « Ranger les jeux » : une ligne par titre, avec l'emplacement courant
    dans le contexte actif (libellé / « — » / « mixte ») et une sélection pour
    appliquer un emplacement en lot (formulaire géré par la route POST
    /rangement/ranger/appliquer, lot suivant).

    Par défaut (`tous=0`), seuls les jeux PAS encore complètement rangés sont
    affichés (§13.5) — un jeu est considéré rangé seulement si TOUTES ses
    boîtes partagent le même emplacement non vide
    (`services.rangement_par_titre`).
    """
    if (garde := _garde_bureau(request)):
        return garde
    from app.routes.catalogue import _entier_ou_none

    q = (q or "").strip() or None
    age_i = _entier_ou_none(age)
    joueurs_i = _entier_ou_none(joueurs)
    page = max(page, 1)
    conn = get_connection()
    try:
        categories = services.lister_categories_jeu(conn)
        ages = services.ages_disponibles(conn)
        max_j = services.max_joueurs(conn)
        filtre_cat = _cle_de_filtre(categorie, categories)
        contexte = services.rangement_contexte(conn)
        emplacements_locaux = services.emplacements_actifs(conn) if contexte == "local" else []
        jeux = services.lister_catalogue(conn, [filtre_cat] if filtre_cat else [],
                                          q, age_i, joueurs_i)
        jeux = services.rangement_par_titre(conn, jeux, contexte)
    finally:
        conn.close()

    jeux_affiches = jeux if tous else [j for j in jeux if not j["rangement_complet"]]
    total_jeux = len(jeux_affiches)
    total_boites = sum(j["total"] for j in jeux_affiches)
    nb_deja_ranges = sum(1 for j in jeux_affiches if j["rangement_complet"])
    nb_pages = max(-(-total_jeux // PAR_PAGE_RANGER), 1)  # division entière arrondie au sup.
    debut = (page - 1) * PAR_PAGE_RANGER
    page_jeux = jeux_affiches[debut: debut + PAR_PAGE_RANGER]

    return templates.TemplateResponse(
        request, "admin_rangement_ranger.html",
        {
            "jeux": page_jeux, "categories": categories, "ages": ages, "max_joueurs": max_j,
            "categorie": filtre_cat, "q": q, "age": age_i, "joueurs": joueurs_i, "tous": bool(tous),
            "page": page, "nb_pages": nb_pages,
            "total_jeux": total_jeux, "total_boites": total_boites, "nb_deja_ranges": nb_deja_ranges,
            "contexte": contexte, "emplacements_locaux": emplacements_locaux,
            "message": _message_ranger(msg, _entier_ou_none(titres),
                                       _entier_ou_none(boites)),
            "url_precedente": (
                _url_ranger(filtre_cat, q, age_i, joueurs_i, tous, page - 1) if page > 1 else None
            ),
            "url_suivante": (
                _url_ranger(filtre_cat, q, age_i, joueurs_i, tous, page + 1) if page < nb_pages else None
            ),
        },
    )


@router.post("/rangement/ranger/appliquer")
def rangement_ranger_appliquer(
    request: Request,
    categorie: str = Form(""), q: str = Form(""), age: str = Form(""), joueurs: str = Form(""),
    tous: str = Form("0"), page: str = Form("1"),
    portee: str = Form(""), titres_coches: list[str] = Form(default=[]),
    emplacement_texte: str = Form(""), emplacement_id: str = Form(""),
    ne_pas_ecraser: str = Form(""),
):
    """
    Applique un emplacement à un lot de titres (§13.3/13.4). Deux portées :

    - `portee="filtre"` : REJOUE le filtre (categorie/q/age/joueurs + le
      toggle `tous`) côté serveur pour reconstituer exactement la même liste
      de titres que celle affichée par le GET qui a rendu ce formulaire —
      couvre tout le résultat même sur plusieurs pages, sans transporter
      d'identifiants (§13.3).
    - `portee="coches"` : n'agit que sur `titres_coches` (cases cochées sur
      la page courante).

    Un emplacement vide est REFUSÉ (§13.4, pas de wipe de masse) : rien n'est
    modifié, message clair, retour sur la même vue (mêmes filtres).

    Une catégorie INCONNUE au moment du POST, en portée « filtre », est
    REFUSÉE de même (lot categories-2). Elle a pu être purgée par un import
    entre l'affichage et le clic : la faire retomber à « pas de filtre »
    appliquerait l'emplacement à TOUS les titres. Un filtre qui disparaît ne
    doit jamais élargir une écriture de masse. En portée « coches », la
    catégorie n'entre pas dans la sélection : rien à refuser.

    Toute AUTRE portée (vide, inconnue) est REFUSÉE : la prendre pour « filtre »
    a fait écraser tous les jeux affichés quand la valeur du bouton se perdait.
    Une écriture de masse ne se déduit jamais d'une valeur absente.
    """
    if (garde := _garde_bureau(request)):
        return garde
    from app.routes.catalogue import _entier_ou_none

    filtre_cat_brut = categorie or None
    q_n = (q or "").strip() or None
    age_i = _entier_ou_none(age)
    joueurs_i = _entier_ou_none(joueurs)
    tous_b = tous == "1"
    page_i = _entier_ou_none(page) or 1

    nb_titres = nb_boites = None  # nombres du message « applique » seulement
    conn = get_connection()
    try:
        categories = services.lister_categories_jeu(conn)
        filtre_cat = _cle_de_filtre(filtre_cat_brut, categories)
        filtre_perdu = (portee != "coches" and bool(filtre_cat_brut)
                        and filtre_cat is None)
        contexte = services.rangement_contexte(conn)

        if contexte == "local":
            id_emp = _entier_ou_none(emplacement_id)
            valeur = id_emp
            emplacement = (services.get_emplacement_rangement(conn, id_emp)
                           if id_emp is not None else None)
            valide = emplacement is not None
            # Le NOM de l'emplacement, pas son id : une ligne de journal doit
            # se lire sans avoir à ouvrir la base pour traduire un nombre.
            libelle = emplacement["nom"] if emplacement else None
        else:
            texte = " ".join(emplacement_texte.split())
            valeur = texte
            valide = bool(texte)
            libelle = texte or None

        if portee not in ("filtre", "coches"):
            msg = "portee_inconnue"
            journal.journaliser(
                request, "rangement", "rangement_lot_applique",
                objet=libelle, ok=False, detail="portee_inconnue",
            )
        elif filtre_perdu:
            msg = "categorie_inconnue"
            journal.journaliser(
                request, "rangement", "rangement_lot_applique",
                objet=libelle, ok=False, detail="categorie_inconnue",
            )
        elif not valide:
            msg = "emplacement_requis"
            journal.journaliser(
                request, "rangement", "rangement_lot_applique",
                objet=libelle, ok=False, detail="emplacement_requis",
            )
        else:
            if portee == "coches":
                reference_titres = [t for t in titres_coches if t]
            else:
                jeux = services.lister_catalogue(conn, [filtre_cat] if filtre_cat else [],
                                                  q_n, age_i, joueurs_i)
                jeux = services.rangement_par_titre(conn, jeux, contexte)
                jeux_affiches = jeux if tous_b else [j for j in jeux if not j["rangement_complet"]]
                reference_titres = [j["reference_titre"] for j in jeux_affiches]

            resultat = services.affecter_emplacement_lot(
                conn, reference_titres, contexte, valeur, ecraser=(ne_pas_ecraser != "1")
            )
            if resultat["boites"] == 0:
                msg = "aucune"
            else:
                msg = "applique"
                nb_titres, nb_boites = resultat["titres"], resultat["boites"]
            # Une seule ligne pour tout le lot, avec les nombres : c'est
            # l'action massive qui compte (« qui a réaffecté 300 boîtes ? »),
            # pas chacune des boîtes touchées.
            journal.journaliser(
                request, "rangement", "rangement_lot_applique",
                objet=(f"{libelle} — {resultat['titres']} "
                       f"{services.pluriel(resultat['titres'], 'jeu', 'jeux')}, "
                       f"{resultat['boites']} "
                       f"{services.pluriel(resultat['boites'], 'boîte', 'boîtes')}"),
            )
    finally:
        conn.close()

    return RedirectResponse(
        _url_ranger(filtre_cat_brut, q_n, age_i, joueurs_i, tous_b, page_i, msg=msg,
                    titres=nb_titres, boites=nb_boites),
        status_code=303,
    )
