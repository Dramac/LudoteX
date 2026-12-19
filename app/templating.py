"""
Objet Jinja2 partagé pour le rendu des pages HTML.

POURQUOI UN MODULE DÉDIÉ
------------------------
`Jinja2Templates` doit être instancié une seule fois et réutilisé par toutes les
routes. Le placer ici (plutôt que dans app/main.py) évite les imports circulaires
(les routes importent `templates` sans dépendre de `main`, et `main` importe les
routes).

USAGE DANS UNE ROUTE
--------------------
    from app.templating import templates

    @router.get("/exemple")
    def exemple(request: Request):
        # Signature : (request, nom_du_template, contexte, status_code=...)
        return templates.TemplateResponse(request, "exemple.html", {"cle": valeur})

Les gabarits se trouvent dans app/templates/ ; tous héritent de base.html.
"""

from pathlib import Path

from fastapi.templating import Jinja2Templates
from starlette.requests import Request

from app import admin_auth, admin_menu, auth, logo, menu, modules, section_jeux, sections, services
from app.sauvegarde import DUREE_VIE_ARCHIVES_JOURS
from app.config import FORMATION_URL, MODE_FORMATION
from app.version import APP_VERSION

# Dossier contenant les gabarits HTML (app/templates/).
BASE_DIR = Path(__file__).resolve().parent


def _identite(request: Request) -> dict:
    """
    Valeurs calculées À CHAQUE RENDU et injectées dans tous les gabarits.

    POURQUOI UN CONTEXT PROCESSOR ET NON UN GLOBAL JINJA
    ----------------------------------------------------
    `nom_association` était un global posé à l'import, depuis une constante
    d'app/config.py : sa valeur était donc figée au démarrage du serveur. Le
    nom se règle désormais depuis /admin/identite et vit en base (voir
    app/services.py, section « Identité de l'ASSOCIATION ») : il doit être relu
    à chaque requête, sans quoi une modification n'apparaîtrait qu'au
    redémarrage suivant.

    Un context processor est ce qui permet ce changement SANS toucher aux
    gabarits : `{{ nom_association }}` y reste écrit tel quel — il y est lu dans
    66 fichiers — au lieu de devenir un appel `{{ nom_association() }}`.

    `services.nom_association()` ne lève jamais et ouvre puis referme sa propre
    connexion : cette fonction est appelée y compris pendant le rendu de la
    page d'erreur 500, où la base peut précisément être en cause.

    POURQUOI LA COULEUR DE THÈME EST ICI, ET PAS LA PRÉSENTATION NI LE CONTACT
    --------------------------------------------------------------------------
    Les trois réglages de la page « À propos » sont lus par LA route qui en a
    besoin (voir app/services.py) : les faire passer ici les injecterait dans
    le rendu de toutes les pages pour n'en servir qu'une. La couleur, elle, est
    exactement l'inverse — elle habille le bandeau, les boutons et les aplats
    de CHAQUE page, y compris celles des modules tournois et planning. C'est le
    même critère qui a mis `nom_association` ici et laissé `logo_v` en global
    Jinja appelé par les seuls gabarits qui affichent une image.

    Deux contraintes en découlent, héritées du lot 1 : `theme_association()` ne
    lève jamais (même raison que ci-dessus), et `theme` devient un nom RÉSERVÉ
    dans les 66 gabarits — aucun `{% set theme = ... %}` ne doit apparaître
    ailleurs, il masquerait cette valeur.
    """
    return {"nom_association": services.nom_association(),
            "theme": services.theme_association()}


templates = Jinja2Templates(
    directory=str(BASE_DIR / "templates"), context_processors=[_identite]
)

# Pastilles de filtre (`_liens_filtre.html`, docs/ui-composants.md § 29,
# lot agenda-6) : la valeur « Tous » en tête d'une ligne FACULTATIVE (lieu,
# type, « Jeux rangés à : »), choisie quand le filtre n'est pas posé. Domicile
# unique du libellé, que les routes et les tests importent. Jamais sur une
# ligne toujours posée (« Période : » du bureau).
LIBELLE_FILTRE_TOUS = "Tous"


def lien_filtre_tous(url: str, choisi: bool) -> dict:
    """
    L'entrée « Tous » d'une ligne de filtre : `url` est celle de la page SANS
    ce filtre, les autres filtres conservés. `tous` fait lire au lecteur
    d'écran le titre de la ligne devant (« Lieu : Tous ») : seul, « Tous »
    ne dirait pas quoi, dans la liste des liens d'une page qui en a deux.
    """
    return {"nom": LIBELLE_FILTRE_TOUS, "url": url, "choisi": choisi, "tous": True}


# Mode formation (voir app/config.py + docs/mode-formation.md) : bandeau et
# filigrane dans base.html, condition du bouton de réinitialisation en admin.
templates.env.globals["mode_formation"] = MODE_FORMATION
# URL de l'instance de formation (lien admin côté PRODUCTION), None si absente.
templates.env.globals["formation_url"] = FORMATION_URL

# Fonction disponible dans tous les gabarits : `est_benevole(request)` indique si
# l'appareil peut accéder aux écrans bénévole — jeton bénévole activé OU session
# admin ouverte. Sert à n'afficher le menu bénévole qu'aux personnes autorisées.
templates.env.globals["est_benevole"] = auth.peut_ecrire

# Fonction disponible dans tous les gabarits : `est_admin(request)` indique si
# une SESSION ADMIN (mot de passe, distincte du jeton bénévole) est active sur
# cet appareil. Sert à afficher un lien de retour vers /admin dans le menu du
# bandeau, pour qu'un administrateur connecté puisse y revenir depuis
# n'importe quelle page sans repasser par l'URL /admin à la main.
templates.env.globals["est_admin"] = admin_auth.admin_connecte

# `est_bureau(request)` (lot bureau-2) : session BUREAU ou admin — vrai aussi
# pour l'administrateur. Règle d'emploi : un lien vers une page du périmètre
# du bureau se conditionne à `est_bureau` ; un lien vers une page réservée à
# l'administrateur (clôture des prêts, Fonctionnalités…) reste à `est_admin`.
templates.env.globals["est_bureau"] = admin_auth.bureau_ou_admin

# Indique si un module est visible pour ce visiteur (tient compte de son état
# et de l'accès bénévole). Usage dans les gabarits :
#   {% if module_visible(request, "tournois") %} ... {% endif %}
templates.env.globals["module_visible"] = modules.module_visible

# Le menu de navigation de cet appareil (série menu, lot 1) : entrées décrites
# une seule fois dans app/menu.py, liste visible calculée UNE fois par requête
# et rendue par _menu.html (barre du bas, « Plus », menu large, carte du
# tableau de bord). Usage : {% set menu_nav = menu_navigation(request) %}
templates.env.globals["menu_navigation"] = menu.menu_navigation

# Le cadre de section (série admin, lot 1 ; générique depuis le lot
# grand-ecran-2) : bandeau latéral, fil « ← … · groupe », bandeau « page
# d'ordinateur », tuiles. Mécanisme dans app/sections.py, sections déclarées
# chacune dans son module (app/admin_menu.py pour l'administration,
# app/section_jeux.py pour « Jeux et boîtes », app/section_tournois.py pour
# « Tournois et programme ») ;
# base.html le pose de lui-même quand la page appartient à une section et que
# le niveau du visiteur l'ouvre. L'adresse du site de formation est lue ICI,
# dans les mêmes globales que le reste des gabarits, au moment du rendu (un
# test peut les remplacer), puis transmise. `sections.cadre` est lu à chaque
# appel (un test peut le remplacer).
def cadre_section(request: Request):
    g = templates.env.globals
    url = None if g.get("mode_formation") else g.get("formation_url")
    return sections.cadre(request, formation_url=url)


templates.env.globals["cadre_section"] = cadre_section
# Le niveau de cet appareil, en toutes lettres, pour le bandeau (lot accueil-1) ;
# None pour un visiteur. Les mots vivent à côté de `Niveau` (app/sections.py).
templates.env.globals["niveau_affiche"] = sections.niveau_affiche
# Les entrées elles-mêmes (lot agenda-4) : un lien « ← » vers la page d'une
# entrée en lit le libellé et l'adresse ici, au lieu de les recopier
# (`entrees_admin.rdv.libelle`, « Calendrier des rendez-vous »).
templates.env.globals["entrees_admin"] = admin_menu.ENTREES
# Le groupe de « Jeux et boîtes » que le bas du catalogue montre au bureau sur
# téléphone (lot menu-admin-1) : son titre vit dans `app/section_jeux.py`.
templates.env.globals["groupe_outils_du_bureau"] = section_jeux.GROUPE_BUREAU

# Le bureau a-t-il ouvert l'annonce de l'écran de salle aux bénévoles
# (interrupteur de /admin/ecran-salle, fermé par défaut) ? Lu par le menu
# bénévole pour afficher, ou non, le lien « Annonce en salle ». Même patron que
# `module_visible` : un global, aucune requête ajoutée dans chaque route. Ne
# lève jamais (voir sa docstring). Usage : {% if annonce_benevoles_ouverte() %}
templates.env.globals["annonce_benevoles_ouverte"] = services.annonce_benevoles_ouverte

# Indique si l'emplacement de rangement doit être affiché à ce visiteur sur le
# catalogue / la fiche publique (3 niveaux réglables en admin, voir
# docs/conception-rangement.md §7). Usage : {% if rangement_visible(request) %}
templates.env.globals["rangement_visible"] = services.rangement_visible

# État du MODE RANGEMENT de cet appareil (cookie de 12 h), pour le bandeau
# global de base.html : tant qu'il est actif, scanner un QR range la boîte au
# lieu d'ouvrir l'écran de prêt. Le mode n'était visible que sur /scanner, ce
# qui en faisait le seul mode caché de l'application.
# Usage : {% set rgt = rangement_actif(request) %}
templates.env.globals["rangement_actif"] = services.rangement_actif


def preparation_en_cours(request) -> bool:
    """
    Cet appareil prépare-t-il la sortie des boîtes d'une séance (lot creneaux-8) ?
    Comme le mode rangement, la préparation change le sens du scan : un bandeau le
    dit sur toutes les pages. Lecture du SEUL cookie, sans base : la séance se
    vérifie au scanner, qui arrête une préparation devenue impossible.
    """
    from app import auth
    from app.routes.preparer import COOKIE_PREPARER

    return (request.cookies.get(COOKIE_PREPARER) or "").strip().isdigit() \
        and auth.peut_ecrire(request)


templates.env.globals["preparation_en_cours"] = preparation_en_cours

# Nom de l'événement en cours (« Festival du Jeu 2026 »), réglé depuis
# /admin/evenement — à ne pas confondre avec `nom_association`, réglé depuis
# /admin/identite (repli .env) et qui, lui, ne change pas d'une édition à
# l'autre. Vaut None tant qu'il n'a pas
# été renseigné : les gabarits doivent donc TOUJOURS le tester avant de
# l'afficher ({% if nom_evenement() %}), pour ne jamais montrer un rappel vide.
# Ouvre sa propre connexion, comme `rangement_visible`/`rangement_actif` (seule
# la requête est disponible dans un gabarit) — mais sans paramètre : le nom ne
# dépend pas du visiteur.
templates.env.globals["nom_evenement"] = services.nom_evenement

# Accord singulier/pluriel disponible dans TOUS les gabarits, sans import :
# {{ n }} {{ pluriel(n, 'jeu', 'jeux') }} -- remplace les pluriels parenthésés
# type « jeu(x) », « prêt(s) ».
templates.env.globals["pluriel"] = services.pluriel

# La date d'un retrait de boîte (lot comptoir-6), « JJ/MM/AAAA » en heure
# locale : page de prêt, fiche publique et fiche d'administration.
templates.env.globals["date_retrait_txt"] = services.date_retrait_txt

# Les sorties sans pochette (tournoi, démo — lot comptoir-3) : la règle et ses
# mots, au lieu d'un `motif == "tournoi"` écrit dans chaque gabarit.
templates.env.globals["sortie_sans_pochette"] = services.sortie_sans_pochette
templates.env.globals["SORTIES_SANS_POCHETTE"] = services.SORTIES_SANS_POCHETTE

# Codes éphémères (lot comptoir-8a) : un seul domicile de la forme du code.
templates.env.globals["est_code_ephemere"] = services.est_code_ephemere

# Filtre d'affichage : un horodatage UTC ISO -> heure locale « 15/12/2026 19h17 »
# (écriture des heures, spécification § 5). Gabarits des tournois
# ({{ t.date_heure | dt_local }}).
templates.env.filters["dt_local"] = services.format_local

# Filtre d'affichage : un horodatage UTC ISO -> heure locale courte « 19h17 ».
# Gabarits du planning ({{ c.debut | heure_local }}).
templates.env.filters["heure_local"] = services.heure_locale

# Filtre d'affichage : une heure « HH:MM » (valeur d'un champ, heure murale en
# base) -> « 20h30 », pour le TEXTE d'une option ; la valeur reste « HH:MM ».
templates.env.filters["heure"] = services.format_heure

# Deux horodatages UTC ISO -> « 18h – 20h » (planning : {{ plage_locale(c.debut, c.fin) }}).
templates.env.globals["plage_locale"] = services.plage_locale


def _dt_input(iso_utc: str | None) -> str:
    """UTC ISO -> 'AAAA-MM-JJTHH:MM' (heure locale) pour un input datetime-local."""
    if not iso_utc:
        return ""
    from datetime import datetime

    from app.services import FUSEAU_LOCAL
    try:
        dt = datetime.fromisoformat(iso_utc)
    except ValueError:
        return ""
    return dt.astimezone(FUSEAU_LOCAL).strftime("%Y-%m-%dT%H:%M")


# Filtre : pré-remplir un champ <input type="datetime-local"> depuis l'UTC ISO.
templates.env.filters["dt_input"] = _dt_input

# Numéro de version de l'application, rappelé dans le pied de page de toutes
# les pages (à côté de la licence). Constante importée d'`app/version.py`, le
# porteur canonique du numéro — jamais recopié en dur dans un gabarit.
templates.env.globals["app_version"] = APP_VERSION

# Combien de jours une donnée effacée survit dans les archives du serveur.
# Cité par les écrans qui promettent une suppression (collecte et purge du
# planning, aides) : lu à sa source, `app/sauvegarde.py`, pour qu'aucune de
# ces phrases ne périme en silence au prochain changement de rétention.
templates.env.globals["duree_archives_jours"] = DUREE_VIE_ARCHIVES_JOURS

def asset_v(chemin_relatif: str) -> int:
    """
    Entier qui change quand le fichier statique `chemin_relatif` change —
    paramètre `?v=` posé par les gabarits sur une ressource de `/static/`,
    ex. `?v={{ asset_v('js/scanner.js') }}`. `chemin_relatif` est relatif à
    `app/static/` (ex. `"css/style.css"`, `"js/jsQR.js"`, `"js/scanner.js"`).

    GÉNÉRALISATION de l'ancien `static_v` (lot agora-2) : celui-ci ne portait
    la date de modification que de `style.css`, posée en dur. Les deux
    scripts du scanner, eux, n'avaient AUCUN paramètre de version. Combiné à
    `expires 7d` sur `/static/` (deploy/nginx-ludotex*.conf), un `scanner.js`
    corrigé et déployé restait ignoré des navigateurs jusqu'à une semaine —
    voir interne/comptes-rendus/lot-agora-2-statiques-et-logs.md. Un seul
    domicile pour les trois : `static_v` a disparu, ses gabarits appelants
    sont passés à `asset_v`.

    UNE FONCTION, comme `logo_v` juste ci-dessous et pour la même raison
    (voir sa docstring) : figer la date à l'import suffirait pour ces trois
    fichiers, que seul un déploiement modifie (uvicorn --reload redémarre
    alors le processus, qui la recalcule) — mais laisser une constante pour
    les uns et une fonction pour les autres aurait fait deux mécanismes pour
    une seule idée.

    PAS DE CACHE mémoire : un cache invalidé par date de modification devrait
    de toute façon lire cette date à chaque appel pour savoir s'il est
    encore valable — le `stat()` qu'on cherche à éviter reste donc payé une
    fois sur deux. Le seul vrai gain serait un cache PERMANENT (sans relire
    le fichier), qui suppose un signal explicite d'invalidation ; en
    construire un pour trois fichiers serait sur-dimensionné (le lot ne le
    demande pas). Le coût réel est celui déjà payé, sans qu'il ait jamais
    posé de problème, par `logo_v()` sur chaque page.

    Ne lève JAMAIS — un global Jinja tourne aussi pendant le rendu de la
    page d'erreur 500 (enseignement du lot agora-1) : un fichier absent ou
    illisible rend 0, valeur de repli sans conséquence pour le navigateur.
    """
    chemin = BASE_DIR / "static" / chemin_relatif
    try:
        return int(chemin.stat().st_mtime)
    except OSError:
        return 0


# Disponible dans tous les gabarits qui chargent une ressource de /static/ :
# {{ asset_v('css/style.css') }}, {{ asset_v('js/jsQR.js') }},
# {{ asset_v('js/scanner.js') }}.
templates.env.globals["asset_v"] = asset_v

# Même motif, pour les images d'identité servies par /image/* (voir
# app/routes/images.py) : {{ logo_v() }} rend la date de modification du
# fichier effectivement servi — sans paramètre, puisque le nom du fichier ne
# dépend pas du gabarit appelant (toujours celui de l'identité réglée, ou à
# défaut celui de LudoteX).
#
# Une fonction dédiée plutôt qu'un appel `asset_v('...')` : le logo n'est PAS
# sous `app/static/` (voir la docstring d'`app/logo.py`, section CACHE) — il
# se dépose depuis /admin/identite dans `data/`, EN COURS DE SERVICE, avec un
# repli sur le fichier versionné si rien n'a été déposé. `asset_v` ne connaît
# qu'un seul dossier et aucun repli ; lui faire porter ce cas particulier
# aurait mélangé deux domiciles dans une seule fonction. `version_servie` ne
# lève jamais non plus (voir sa docstring).
templates.env.globals["logo_v"] = logo.version_servie
