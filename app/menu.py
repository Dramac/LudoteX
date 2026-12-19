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
  « Plus ») ;
- `LARGE` : les entrées à plat du bandeau sur ordinateur ; les autres sont
  dans son propre « Plus », en tuiles par thème comme sur téléphone.

Un « Plus » qui ne rangerait qu'UNE entrée est remplacé par elle (lot
agenda-3b, `Menu.__post_init__`).

Le menu du VISITEUR regarde aussi les données (lot agenda-3) : « Programme »
n'y est que s'il reste une séance publique à venir. Une ouverture de chaque
base au plus (date d'événement dans la base de prêt, puis
`vues.seance_publique_a_venir` dans celle des tournois) ; le menu lit la date
et la transmet. Il n'ÉCRIT jamais. Le menu du bénévole ne lit rien de plus.

Aucune donnée saisie n'entre dans le menu : libellés fixes.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime

from starlette.requests import Request

from app import admin_auth, auth, modules, services
from app.db import get_connection as get_pret_connection
from app.services import FUSEAU_UTC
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
    # Libellé de la seule barre du bas, quand le libellé complet y passerait sur
    # deux lignes (lot agenda-3b). Le bandeau et les tuiles gardent `libelle`.
    # Il doit rester un mot du libellé complet : le nom accessible de la case
    # est son texte visible (WCAG 2.5.3), sans `aria-label` qui le contredirait.
    libelle_court: str | None = None

    @property
    def libelle_barre(self) -> str:
        return self.libelle_court or self.libelle


ENTREES: dict[str, Entree] = {
    "scanner": Entree("Scanner", "📷", "/scanner"),
    "catalogue": Entree("Catalogue", "🎲", "/catalogue"),
    # Jeux sortis (lot bilan-1) : outil de comptoir du cœur du prêt, comme le
    # scanner — il ne suit PAS la visibilité du module « stats ».
    "sortis": Entree("Jeux sortis", "📤", "/sortis"),
    # Carnet (lot agora-5). Pas de badge « 3 ouverts » : ce serait une requête
    # de comptage au rendu de CHAQUE page bénévole.
    "carnet": Entree("Carnet", "🛠️", "/maintenance", "maintenance"),
    # « Programme » mène à la GRILLE PAR LIEU (lot agenda-3b, arbitrage 5 de
    # la série agenda) ; la liste `/programme`, et ses fiches, restent la même
    # entrée (`aussi`). La condition suit la CIBLE : `/grille` est gardée par
    # `garde_un_des_modules("programme", "tournois")`, l'entrée paraît donc si
    # l'un des deux est visible — sinon un lien mènerait à une page fermée.
    # Pour le VISITEUR, il faut en plus une séance publique à venir (lot
    # agenda-3, `CONDITIONS_SPECIALES`) ; le bénévole garde l'entrée, il
    # prépare l'édition suivante.
    "programme": Entree("Programme", "🗓️", "/grille", "programme_a_venir",
                        aussi=("/programme",)),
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
    # Dans la barre du visiteur dès que le module est visible, rendez-vous
    # annoncés ou non (lot agenda-3b, arbitrage 7) : la page dit alors qu'il
    # n'y a rien pour le moment. Libellé court dans la barre (arbitrage 6).
    "rendez_vous": Entree("Nos rendez-vous", "📍", "/rendez-vous", "rendez_vous",
                          libelle_court="Rendez-vous"),
    "aide": Entree("Aide", "❓", "/aide"),
}

# Groupes par thème (arbitrages de la série menu, interne/chantiers.md).
# « À propos » n'y est pas : il vit au pied de page (arbitrage 5).
GROUPES: dict[str, list[tuple[str, list[str]]]] = {
    "benevole": [
        ("Au comptoir", ["scanner", "catalogue", "sortis", "carnet"]),
        ("L'événement", ["programme", "tournois", "palmares",
                         "live", "annonce", "tombola_gestion"]),
        ("L'équipe", ["planning", "stats", "admin"]),
        ("Infos", ["rendez_vous", "aide"]),
    ],
    "visiteur": [
        ("Les jeux", ["catalogue"]),
        ("L'événement", ["programme", "tournois", "palmares",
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
# la mémoire du geste.
#
# Ce n'est pas un remplaçant que le « Plus » à une seule entrée (lot
# agenda-3b, `Menu.__post_init__`) : c'est la case « Plus » elle-même qui
# laisse voir ce qu'elle contient, et aucune autre case ne bouge.
BARRE: dict[str, list[str]] = {
    "benevole": ["scanner", "catalogue", "programme"],
    "visiteur": ["catalogue", "programme", "rendez_vous"],
}

# Hors édition, la case « Programme » du BÉNÉVOLE devient « Nos rendez-vous »
# (correctif après la 2.5.0) : entre deux éditions, les bénévoles servent aux
# rendez-vous, et la grille ne dit plus que « Cette édition est terminée ».
# Le visiteur obtient le même effet autrement : son « Programme » quitte tout
# le menu (`programme_a_venir`) et « Nos rendez-vous » est déjà dans sa barre.
# Le bénévole, lui, garde « Programme » dans « Plus ». Seule exception à la
# règle « sans remplaçant » du lot menu-1, et bornée : elle ne joue que si le
# programme est visible et que rien n'est à venir ; un module désactivé
# laisse toujours sa case vide.
HORS_EDITION: dict[str, dict[str, str]] = {
    "benevole": {"programme": "rendez_vous"},
}

# Le bandeau sur ordinateur (>= 1024 px) : les entrées à plat, le reste dans un
# « Plus » déroulant, comme sur téléphone. Il remplace le menu à plat groupé,
# dont les intitulés de groupe (« Au comptoir »…) se lisaient comme des liens
# sans en être. Plus de place que la barre du bas, donc plus d'entrées : les
# gestes du comptoir pour le bénévole, ce que cherche un visiteur dans la
# salle. Une entrée non visible disparaît sans remplaçant, comme dans la barre.
# « Administration » n'apparaît qu'au bureau connecté.
#
# « Nos rendez-vous » (lot agenda-3) : à plat pour le visiteur dès que le
# module est visible, après les entrées de l'événement.
LARGE: dict[str, list[str]] = {
    "benevole": ["scanner", "catalogue", "sortis", "carnet", "tournois",
                 "annonce", "admin"],
    "visiteur": ["catalogue", "programme", "tournois", "tombola", "rendez_vous"],
}

# Les conditions spéciales qui ne sont pas un nom de module. « Programme à
# venir » (lot agenda-3, cible `/grille` au lot agenda-3b) vaut, pour le
# bénévole, la visibilité de l'un des deux modules de la grille, et lit en
# plus les données pour le visiteur ; les modules qu'elles consultent sont
# indiqués, pour la borne des lectures (tests/test_menu.py).
CONDITIONS_SPECIALES: dict[str, tuple[str, ...]] = {
    "admin": (),
    "annonce": ("live",),
    "programme_a_venir": ("programme", "tournois"),
}


def _page_courante(chemin: str, entrees: list[tuple[str, Entree]]) -> str | None:
    """
    Clé de l'entrée qui correspond à `chemin`, ou None.

    Règle : l'adresse de l'entrée égale le chemin, ou en est un début suivi de
    « / » ; idem pour ses débuts `aussi`. Le plus long début l'emporte
    (`/live/annonce` → Annonce en salle, pas Écran de salle ; `/tombola/gestion`
    → la tombola du bénévole). Une seule entrée au plus.

    Partagée avec `app/sections.py` (lot admin-1, cadre de section depuis le
    lot grand-ecran-2), qui l'appelle telle quelle : elle ne lit que `url` et
    `aussi` de chaque entrée, que `EntreeSection` porte aussi.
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
    # Ce que le menu a déjà lu pour cette requête, que d'autres reprennent
    # sans relire (lot accueil-2, la route de l'accueil) : la règle « à
    # venir » (`_programme_a_venir`), None quand le menu ne l'a pas lue
    # (bénévole sans `HORS_EDITION` en jeu) ; et la visibilité des modules
    # consultés (`visible`).
    programme_a_venir: bool | None = None
    vus: dict[str, bool] = field(default_factory=dict)

    def __post_init__(self):
        """
        Un « Plus » qui ne rangerait qu'UNE entrée est remplacé par elle (lot
        agenda-3b, arbitrage 8), dans la barre comme dans le bandeau : un tap
        de moins, et pas de panneau à une tuile. L'entrée vient en dernier, à
        la place de « Plus » : la barre garde quatre cases au plus. Décidé ici
        et non dans le gabarit, pour se tester sans rendre de page ; le
        « Plus » vidé disparaît de lui-même (`groupes_hors_*` vide).
        """
        self.barre = self._absorber_seule(self.barre)
        self.large = self._absorber_seule(self.large)

    def _absorber_seule(self, a_plat):
        reste = [ce for _, entrees in self._groupes_hors(a_plat) for ce in entrees]
        return a_plat + reste if len(reste) == 1 else a_plat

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

    def visible(self, request: Request, nom: str) -> bool:
        """`modules.module_visible`, lue une fois par requête : reprise du
        menu si elle l'a déjà été, sinon lue et retenue."""
        if nom not in self.vus:
            self.vus[nom] = modules.module_visible(request, nom)
        return self.vus[nom]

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
    (lot agenda-3, `_programme_a_venir`) : une ouverture de la base de prêt
    (date d'événement) et une de la base des tournois (séance à venir),
    seulement si le programme ou les tournois sont visibles. Pour un
    bénévole, les mêmes lectures, seulement si « Nos rendez-vous » est
    visible en plus (`HORS_EDITION`) : sans lui, rien à mettre à la place.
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

    if public == "visiteur" or (HORS_EDITION.get(public) and visible("rendez_vous")):
        a_venir = _programme_a_venir(visible("programme"), visible("tournois"))
        a_venir_lu = a_venir
    else:
        a_venir = True
        a_venir_lu = None

    def condition(c) -> bool:
        if c is None:
            return True
        if isinstance(c, tuple):
            return any(visible(n) for n in c)
        if c == "admin":
            # Bureau ou administrateur (lot bureau-2) : le bureau rejoint
            # son tableau de bord par cette entrée.
            return admin_auth.bureau_ou_admin(request)
        if c == "annonce":
            return visible("live") and services.annonce_benevoles_ouverte()
        if c == "programme_a_venir":
            # Le bénévole garde « Programme » au menu hors édition : seule
            # sa case de la barre change (`HORS_EDITION`).
            return (visible("programme") or visible("tournois")) and (
                a_venir or public != "visiteur")
        return visible(c)

    groupes = []
    for titre, cles in GROUPES[public]:
        entrees = [(cle, ENTREES[cle]) for cle in cles if condition(ENTREES[cle].condition)]
        if entrees:
            groupes.append((titre, entrees))
    montrees = [ce for _, entrees in groupes for ce in entrees]
    cles_montrees = {cle for cle, _ in montrees}
    cles_barre = BARRE[public]
    if not a_venir:
        remplace = HORS_EDITION.get(public, {})
        cles_barre = [remplace[c] if c in remplace and c in cles_montrees else c
                      for c in cles_barre]
    barre = [(cle, ENTREES[cle]) for cle in cles_barre if cle in cles_montrees]
    large = [(cle, ENTREES[cle]) for cle in LARGE[public] if cle in cles_montrees]

    menu = Menu(public, groupes, barre, _page_courante(request.url.path, montrees), large,
                programme_a_venir=a_venir_lu, vus=vus)
    request.state._menu_navigation = menu
    return menu


def _programme_a_venir(programme: bool, tournois: bool) -> bool:
    """
    Le « à venir » du menu du VISITEUR (lot agenda-3), et de la barre du
    bénévole (`HORS_EDITION`) : une séance publique
    à venir dans les jours de l'édition (`vues.seance_publique_a_venir`,
    base des tournois) — tournois compris si ce visiteur les voit. Lu une
    fois par requête, et seulement si l'un des deux modules est visible.

    La date d'événement vit dans la base de prêt : le menu la lit et
    transmet les jours au module tournoi (une base, un service). Rien n'est
    écrit.

    Ne lève jamais : le menu est rendu sur toutes les pages, page d'erreur
    comprise. Si une base ne répond pas, « Programme » reste au menu, comme
    avant le lot agenda-3.
    """
    if not (programme or tournois):
        return False
    try:
        conn = get_pret_connection()
        try:
            jours = jours_de_l_evenement(services.lire_parametre(conn, "evenement_date"))
        finally:
            conn.close()
        if not jours:
            return False
        conn = get_tournoi_connection()
        try:
            return vues.seance_publique_a_venir(
                conn, jours, datetime.now(FUSEAU_UTC), programme=programme, tournois=tournois)
        finally:
            conn.close()
    except sqlite3.Error:
        return True
