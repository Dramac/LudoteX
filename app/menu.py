"""
Le menu de navigation : UN SEUL DOMICILE pour ses entrées (série menu, lot 1).

POURQUOI UNE STRUCTURE PYTHON ET NON UNE MACRO JINJA
----------------------------------------------------
Le menu a trois rendus, tous dans `base.html` : la barre fixe du bas et le
panneau « Plus » sous 1024 px, le bandeau au-delà — entrées à plat et son
propre « Plus » déroulant (seuil relevé
de 640 à 1024 px au lot admin-1, qui a aussi retiré la carte « Aller aux
modules » du tableau de bord admin). Chaque entrée est
décrite ICI une seule fois (libellé, icône, adresse, condition), et
`menu_navigation(request)` calcule UNE FOIS par requête la liste visible pour
cet appareil, que les rendus se contentent de parcourir
(`_menu.html`). Une macro Jinja aurait gardé les conditions dans le gabarit,
évaluées à chaque rendu : trois rendus, trois fois les mêmes lectures en
base. Ici, la structure se teste sans rendre de page
(`tests/test_menu.py`).

`module_visible` (app/modules.py) reste l'AUTORITÉ sur la visibilité : on
l'appelle, une fois par module distinct, sans recopier sa logique.

Ce que l'on décrit :
- `ENTREES` : chaque entrée, avec sa condition ;
- `GROUPES` : pour chaque public (visiteur / bénévole), les groupes par thème
  et leurs entrées, dans l'ordre d'affichage ;
- `BARRE` : les entrées de la barre du bas (trois, la quatrième case est
  « Plus ») ; `REMPLACANT` : la seule entrée qui prend une case laissée
  libre (lot agenda-3) ;
- `LARGE` : les entrées à plat du bandeau sur ordinateur ; les autres sont
  dans son propre « Plus », en tuiles par thème comme sur téléphone.

Le menu du VISITEUR regarde aussi les données (lot agenda-3) : « Programme »
et « Grille par lieu » n'y sont que s'il reste une séance publique à venir,
« Nos rendez-vous » que si un rendez-vous annoncé est à venir. Deux lectures
au plus, chacune dans sa base (`vues.seance_publique_a_venir`,
`rendez_vous.annonce_a_venir`) ; le menu lit la date d'événement et la
transmet. Il n'ÉCRIT jamais. Le menu du bénévole ne lit rien de plus.

Aucune donnée saisie n'entre dans le menu : libellés fixes.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime

from starlette.requests import Request

from app import admin_auth, auth, modules, rendez_vous, services
from app.db import get_connection as get_pret_connection
from app.services import FUSEAU_LOCAL, FUSEAU_UTC
from app.tournoi import vues
from app.tournoi.db import get_connection as get_tournoi_connection
from app.tournoi.grille import jours_de_l_evenement


@dataclass(frozen=True)
class Entree:
    """Une entrée de menu, décrite une fois pour tous les rendus."""

    libelle: str
    icone: str          # émoji décoratif, rendu `aria-hidden`
    url: str
    # Condition de visibilité : un nom de module (`module_visible`), un tuple de
    # modules (visible si L'UN d'eux l'est), ou une condition spéciale nommée
    # (`CONDITIONS_SPECIALES`, évaluées dans `menu_navigation`). None : toujours
    # visible.
    condition: str | tuple[str, ...] | None = None
    # Autres débuts d'adresse qui font de cette entrée la page courante
    # (`/tournoi/12` appartient à « Tournois », dont l'adresse est `/tournois`).
    aussi: tuple[str, ...] = field(default_factory=tuple)


ENTREES: dict[str, Entree] = {
    "scanner": Entree("Scanner", "📷", "/scanner"),
    "catalogue": Entree("Catalogue", "🎲", "/catalogue"),
    # Jeux sortis (lot bilan-1) : outil de comptoir du cœur du prêt, comme le
    # scanner — il ne suit PAS la visibilité du module « stats ».
    "sortis": Entree("Jeux sortis", "📤", "/sortis"),
    # Carnet (lot agora-5). Pas de badge « 3 ouverts » : ce serait une requête
    # de comptage au rendu de CHAQUE page bénévole.
    "carnet": Entree("Carnet", "🛠️", "/maintenance", "maintenance"),
    # Lot agenda-3 : pour le VISITEUR, il faut en plus une séance publique à
    # venir (voir `CONDITIONS_SPECIALES`) ; le bénévole garde l'entrée, il
    # prépare l'édition suivante depuis le programme.
    "programme": Entree("Programme", "🗓️", "/programme", "programme_a_venir"),
    # `/grille` est gardée par `garde_un_des_modules("programme", "tournois")` :
    # le lien suit la même règle, vue du menu (l'un des deux visible) ; pour le
    # visiteur, la même condition de séance à venir que « Programme » (elle
    # montre les mêmes jours).
    "grille": Entree("Grille par lieu", "🧭", "/grille", "grille_a_venir"),
    "tournois": Entree("Tournois", "🏆", "/tournois", "tournois", aussi=("/tournoi/",)),
    "palmares": Entree("Palmarès", "🥇", "/palmares", "tournois"),
    "live": Entree("Écran de salle", "📺", "/live", "live"),
    # Série annonce : seulement si `live` est visible ET si le bureau a ouvert
    # l'annonce aux bénévoles (interrupteur de /admin/ecran-salle).
    "annonce": Entree("Annonce en salle", "📣", "/live/annonce", "annonce"),
    "tombola_gestion": Entree("Tombola", "🎟️", "/tombola/gestion", "tombola"),
    "tombola": Entree("Tombola", "🎟️", "/tombola", "tombola"),
    "planning": Entree("Planning", "👥", "/planning", "planning"),
    "planning_public": Entree("Planning bénévoles", "👥", "/planning", "planning"),
    "stats": Entree("Statistiques", "📊", "/stats", "stats"),
    "admin": Entree("Administration", "🔑", "/admin", "admin"),
    # Lot agenda-3 : pour le VISITEUR, seulement si un rendez-vous annoncé est
    # à venir ; c'est aussi le `REMPLACANT` de la barre du bas.
    "rendez_vous": Entree("Nos rendez-vous", "📍", "/rendez-vous", "rendez_vous_a_venir"),
    "aide": Entree("Aide", "❓", "/aide"),
}

# Groupes par thème (arbitrages de la série menu, interne/chantiers.md).
# « À propos » n'y est pas : il vit au pied de page (arbitrage 5).
GROUPES: dict[str, list[tuple[str, list[str]]]] = {
    "benevole": [
        ("Au comptoir", ["scanner", "catalogue", "sortis", "carnet"]),
        ("L'événement", ["programme", "grille", "tournois", "palmares",
                         "live", "annonce", "tombola_gestion"]),
        ("L'équipe", ["planning", "stats", "admin"]),
        ("Infos", ["rendez_vous", "aide"]),
    ],
    "visiteur": [
        ("Les jeux", ["catalogue"]),
        ("L'événement", ["programme", "grille", "tournois", "palmares",
                         "live", "tombola"]),
        # Statistiques : le module vaut « bénévoles » par défaut, mais le
        # bureau peut le rouvrir au public (« tous ») ; l'entrée suit alors.
        # Absente de la maquette, ajoutée pour ne pas perdre ce lien.
        ("Infos", ["rendez_vous", "planning_public", "stats", "aide"]),
    ],
}

# Les gestes fréquents (arbitrage 1), dans la barre du bas. Une entrée non
# visible laisse sa case vide de sens : elle disparaît, les autres
# s'élargissent, sans remplaçant (arbitrage du lot menu-1, voir le compte
# rendu) — une case qui changerait de contenu selon les réglages déroute
# la mémoire du geste. Une seule exception, `REMPLACANT` ci-dessous (lot
# agenda-3) : elle suit les DONNÉES (l'association entre deux éditions),
# pas un réglage, et ne touche que le visiteur.
BARRE: dict[str, list[str]] = {
    "benevole": ["scanner", "catalogue", "programme"],
    "visiteur": ["catalogue", "programme", "grille"],
}

# UNE exception à la règle « sans remplaçant », décidée par Simon le
# 2026-12-15 (série agenda, arbitrage 2) : hors de l'événement, le visiteur
# perd « Programme » et « Grille par lieu » (plus rien à venir) alors que
# l'association a des rendez-vous à annoncer. « Nos rendez-vous » prend alors
# une case laissée libre, APRÈS les cases restantes (leur ordre ne bouge
# pas). Quand l'édition approche ET qu'un rendez-vous est annoncé, les trois
# cases sont prises : l'événement passe d'abord (il est rare et proche),
# « Nos rendez-vous » reste dans « Plus ». C'est la seule : aucune autre
# entrée ne remplace une case, et le bénévole n'en a pas.
REMPLACANT: dict[str, str] = {
    "visiteur": "rendez_vous",
}
CASES_BARRE = 3

# Le bandeau sur ordinateur (>= 1024 px) : les entrées à plat, le reste dans un
# « Plus » déroulant, comme sur téléphone. Il remplace le menu à plat groupé,
# dont les intitulés de groupe (« Au comptoir »…) se lisaient comme des liens
# sans en être. Plus de place que la barre du bas, donc plus d'entrées : les
# gestes du comptoir pour le bénévole, ce que cherche un visiteur dans la
# salle. Une entrée non visible disparaît sans remplaçant, comme dans la barre.
# « Administration » n'apparaît qu'au bureau connecté.
#
# « Nos rendez-vous » (lot agenda-3) : à plat pour le visiteur quand un
# rendez-vous annoncé est à venir, quel que soit l'état du programme, après
# les entrées de l'événement — comme dans la barre, où il vient après les
# cases restantes.
LARGE: dict[str, list[str]] = {
    "benevole": ["scanner", "catalogue", "sortis", "carnet", "tournois",
                 "annonce", "admin"],
    "visiteur": ["catalogue", "programme", "tournois", "tombola", "rendez_vous"],
}

# Les conditions spéciales qui ne sont pas un nom de module. Les trois « à
# venir » (lot agenda-3) valent la visibilité du module pour le bénévole, et
# lisent en plus les données pour le visiteur ; les modules qu'elles
# consultent sont indiqués, pour la borne des lectures (tests/test_menu.py).
CONDITIONS_SPECIALES: dict[str, tuple[str, ...]] = {
    "admin": (),
    "annonce": ("live",),
    "programme_a_venir": ("programme", "tournois"),
    "grille_a_venir": ("programme", "tournois"),
    "rendez_vous_a_venir": ("rendez_vous",),
}


def _page_courante(chemin: str, entrees: list[tuple[str, Entree]]) -> str | None:
    """
    Clé de l'entrée qui correspond à `chemin`, ou None.

    Règle : l'adresse de l'entrée égale le chemin, ou en est un début suivi de
    « / » ; idem pour ses débuts `aussi`. Le plus long début l'emporte
    (`/live/annonce` → Annonce en salle, pas Écran de salle ; `/tombola/gestion`
    → la tombola du bénévole). Une seule entrée au plus.

    Partagée avec `app/admin_menu.py` (lot admin-1), qui l'appelle telle
    quelle : elle ne lit que `url` et `aussi` de chaque entrée, que
    `EntreeAdmin` porte aussi.
    """
    meilleure, longueur = None, -1
    for cle, e in entrees:
        for debut in (e.url, *e.aussi):
            base = debut.rstrip("/")
            if chemin == base or chemin.startswith(base + "/"):
                if len(base) > longueur:
                    meilleure, longueur = cle, len(base)
    return meilleure


@dataclass
class Menu:
    """Ce que les rendus parcourent : déjà filtré pour cet appareil."""

    public: str
    groupes: list[tuple[str, list[tuple[str, Entree]]]]
    barre: list[tuple[str, Entree]]
    courante: str | None
    large: list[tuple[str, Entree]] = field(default_factory=list)

    def _groupes_hors(self, a_plat):
        """Les groupes d'un « Plus » : sans les entrées montrées à plat ; un
        groupe vidé disparaît, intitulé compris."""
        dehors = {cle for cle, _ in a_plat}
        out = []
        for titre, entrees in self.groupes:
            reste = [(c, e) for c, e in entrees if c not in dehors]
            if reste:
                out.append((titre, reste))
        return out

    def groupes_hors_barre(self):
        """Le panneau « Plus » de la barre du bas."""
        return self._groupes_hors(self.barre)

    def groupes_hors_large(self):
        """Le « Plus » déroulant du bandeau sur ordinateur."""
        return self._groupes_hors(self.large)

    def montre(self, cle: str) -> bool:
        """L'entrée `cle` est-elle dans ce menu (barre, bandeau ou « Plus ») ?"""
        return any(c == cle for _, entrees in self.groupes for c, _ in entrees)

    def _dans_plus(self, a_plat) -> bool:
        return self.courante is not None and all(c != self.courante for c, _ in a_plat)

    @property
    def courante_dans_plus(self) -> bool:
        return self._dans_plus(self.barre)

    @property
    def courante_dans_plus_large(self) -> bool:
        return self._dans_plus(self.large)


def menu_navigation(request: Request) -> Menu:
    """
    Le menu de cet appareil pour cette requête, calculé une seule fois
    (mémorisé sur `request.state`) : base.html le rend deux fois (barre et
    menu large).

    Lectures en base : un `module_visible` par module distinct cité par une
    entrée de ce public (huit au plus), plus l'interrupteur de l'annonce pour
    un bénévole dont l'écran de salle est visible. Pour un visiteur, en plus
    (lot agenda-3, `_a_venir`) : une ouverture de la base de prêt (date
    d'événement, rendez-vous annoncés) et une de la base des tournois (séance
    à venir), chacune seulement si un module concerné est visible.
    """
    deja = getattr(request.state, "_menu_navigation", None)
    if deja is not None:
        return deja

    public = "benevole" if auth.peut_ecrire(request) else "visiteur"
    vus: dict[str, bool] = {}

    def visible(nom: str) -> bool:
        if nom not in vus:
            vus[nom] = modules.module_visible(request, nom)
        return vus[nom]

    a_venir = (_a_venir(visible("programme"), visible("tournois"), visible("rendez_vous"))
               if public == "visiteur" else None)

    def condition(c) -> bool:
        if c is None:
            return True
        if isinstance(c, tuple):
            return any(visible(n) for n in c)
        if c == "admin":
            return admin_auth.admin_connecte(request)
        if c == "annonce":
            return visible("live") and services.annonce_benevoles_ouverte()
        if c == "programme_a_venir":
            return visible("programme") and (a_venir is None or a_venir["programme"])
        if c == "grille_a_venir":
            return ((visible("programme") or visible("tournois"))
                    and (a_venir is None or a_venir["programme"]))
        if c == "rendez_vous_a_venir":
            return visible("rendez_vous") and (a_venir is None or a_venir["rendez_vous"])
        return visible(c)

    groupes = []
    for titre, cles in GROUPES[public]:
        entrees = [(cle, ENTREES[cle]) for cle in cles if condition(ENTREES[cle].condition)]
        if entrees:
            groupes.append((titre, entrees))
    montrees = [ce for _, entrees in groupes for ce in entrees]
    cles_montrees = {cle for cle, _ in montrees}
    barre = [(cle, ENTREES[cle]) for cle in BARRE[public] if cle in cles_montrees]
    remplacant = REMPLACANT.get(public)
    if remplacant in cles_montrees and len(barre) < CASES_BARRE:
        barre.append((remplacant, ENTREES[remplacant]))
    large = [(cle, ENTREES[cle]) for cle in LARGE[public] if cle in cles_montrees]

    menu = Menu(public, groupes, barre, _page_courante(request.url.path, montrees), large)
    request.state._menu_navigation = menu
    return menu


def _a_venir(programme: bool, tournois: bool, rdv: bool) -> dict[str, bool]:
    """
    Les deux « à venir » du menu du VISITEUR (lot agenda-3), lus une fois par
    requête et seulement pour un module visible :

    - `programme` : une séance publique à venir dans les jours que montre
      `/programme` (`vues.seance_publique_a_venir`, base des tournois) —
      tournois compris si ce visiteur les voit ;
    - `rendez_vous` : un rendez-vous annoncé à venir
      (`rendez_vous.annonce_a_venir`, base de prêt).

    La date d'événement vit dans la base de prêt : le menu la lit, dans la
    même ouverture que les rendez-vous, et transmet les jours au module
    tournoi (une base, un service). Rien n'est écrit.

    Ne lève jamais : le menu est rendu sur toutes les pages, page d'erreur
    comprise. Si une base ne répond pas, on garde ce que le menu montrait
    avant ce lot : « Programme » présent, « Nos rendez-vous » non promu.
    """
    resultat = {"programme": False, "rendez_vous": False}
    if not (programme or tournois or rdv):
        return resultat
    instant = datetime.now(FUSEAU_UTC)
    jours = []
    try:
        conn = get_pret_connection()
        try:
            if programme or tournois:
                jours = jours_de_l_evenement(services.lire_parametre(conn, "evenement_date"))
            if rdv:
                resultat["rendez_vous"] = rendez_vous.annonce_a_venir(
                    conn, instant.astimezone(FUSEAU_LOCAL).date())
        finally:
            conn.close()
        if jours:
            conn = get_tournoi_connection()
            try:
                resultat["programme"] = vues.seance_publique_a_venir(
                    conn, jours, instant, programme=programme, tournois=tournois)
            finally:
                conn.close()
    except sqlite3.Error:
        return {"programme": True, "rendez_vous": False}
    return resultat
