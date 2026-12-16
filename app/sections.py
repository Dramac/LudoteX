"""
Le cadre de section : bandeau latéral, fil, bandeau « page d'ordinateur »,
tuiles. UN SEUL MÉCANISME pour toutes les sections (lot grand-ecran-2).

Une SECTION est un ensemble de pages qui partagent une colonne gauche sur
ordinateur. Elle déclare, avec les types de ce module :

- son `nom`, OBLIGATOIRE : c'est l'`aria-label` du bandeau latéral, qui
  doit distinguer ce `<nav>` de tous les autres pour un lecteur d'écran
  (« Administration » est pris) ;
- son `accueil` (libellé, icône, adresse), en tête du bandeau ;
- ses `entrees` et ses `groupes` (titre, clés) ;
- ce que son cadre a en plus, en paramètres et jamais par un test sur son
  nom dans les gabarits : `fil` (libellé du lien « ← … · groupe » qui ouvre
  chaque page, vers l'accueil ; None : pas de fil) et `sortie` (un dernier
  lien sous les groupes, « Se déconnecter » pour l'administration).

La première section est l'administration (`app/admin_menu.py`). Une section
s'INSCRIT dans `inscrites()` ci-dessous, et nulle part ailleurs.

NIVEAUX
-------
Trois niveaux ordonnés, bénévole ⊂ bureau ⊂ administrateur (`Niveau`) ; un
visiteur n'en a aucun et ne voit jamais de cadre. Chaque entrée porte le
niveau à partir duquel elle s'affiche ; SANS niveau précisé, elle reste à
l'administrateur : refus par défaut, comme les gardes. Le niveau de l'accueil
est celui de la section : en dessous, pas de cadre du tout. Aucune entrée
n'est plus basse que l'accueil (`problemes()`). Un groupe sans entrée pour
ce niveau est omis. Le cadre SUIT les gardes, il ne les remplace pas : une
entrée ouverte au bénévole ne rend aucune route accessible.

UNE PAGE, UNE SECTION
---------------------
Une adresse appartient à une section au plus : le plus long début d'adresse,
règle de `menu._page_courante` appliquée à l'ensemble des entrées de toutes
les sections. Pas de priorité entre sections : deux sections qui
revendiquent le même début d'adresse sont une erreur (`problemes()`,
vérifié par `tests/test_sections.py`). Pour faire passer une page d'une
section à l'autre, on déplace son entrée.

COÛT
----
- Page hors de toute section : aucune lecture (le chemin seul en décide).
- Section sans entrée bénévole : le niveau se lit par les sessions admin
  (en mémoire) et bureau (lue une fois par requête et mémorisée par
  `admin_auth.bureau_connecte`), comme avant ce lot.
- Section à entrées bénévoles, visiteur ni bureau ni administrateur : il faut
  le jeton, donc la base de prêt. On réutilise le public que le menu
  (`menu.menu_navigation`, appelé plus haut dans `base.html`) a déjà
  calculé par `auth.peut_ecrire` ; à défaut seulement, on l'appelle.
Le niveau et le cadre sont mémorisés sur `request.state` (une fois par
requête). Aucun compteur, aucune donnée saisie, rien de personnel dans le
cadre ; pas de filtrage par `module_visible` (voir `app/admin_menu.py`).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import IntEnum

from starlette.requests import Request

from app import admin_auth, auth
from app.menu import _page_courante


class Niveau(IntEnum):
    """Les trois niveaux d'accès, ordonnés : un niveau voit ce qui est au sien
    et en dessous. Seul domicile de ces valeurs : les tests les importent."""

    BENEVOLE = 1
    BUREAU = 2
    ADMIN = 3


@dataclass(frozen=True)
class EntreeSection:
    """Une entrée d'une section, décrite une fois pour tous les rendus."""

    libelle: str
    icone: str              # émoji décoratif, rendu `aria-hidden`
    url: str
    # Page d'ordinateur (arbitrage 5 de la série admin) : lisible au
    # téléphone, mais « fortement conseillée sur ordinateur ». Marque 💻 sur
    # la tuile, bandeau d'information en tête de la page sur téléphone. On
    # prévient, on ne bloque rien.
    ordinateur: bool = False
    # Autres débuts d'adresse qui appartiennent à cette entrée (fiches,
    # sous-pages) : `/admin/jeu/KINGDOMINO` relève de « Rechercher un jeu ».
    aussi: tuple[str, ...] = field(default_factory=tuple)
    # Lien qui sort du site (ouvert dans un nouvel onglet). Jamais page courante.
    externe: bool = False
    # Seule condition connue : "formation" (lien vers le site de formation,
    # absent EN mode formation et quand aucune adresse n'est réglée). Son
    # adresse n'est pas écrite ici : elle est transmise à `cadre`.
    condition: str | None = None
    # À partir de quel niveau l'entrée s'affiche. Administrateur par défaut :
    # une entrée ajoutée demain reste à l'administrateur tant qu'on ne
    # l'ouvre pas.
    niveau: Niveau = Niveau.ADMIN


@dataclass(frozen=True)
class Section:
    """Une section qui a son cadre. `nom` est obligatoire : voir l'en-tête."""

    nom: str
    accueil: EntreeSection
    entrees: dict[str, EntreeSection]
    groupes: list[tuple[str, list[str]]]
    fil: str | None = None
    sortie: tuple[str, str] | None = None     # (libellé, adresse)

    def __post_init__(self):
        if not self.nom.strip():
            raise ValueError("Une section doit avoir un nom (aria-label du bandeau).")

    @property
    def niveau(self) -> Niveau:
        """En dessous de ce niveau, la section n'a pas de cadre."""
        return self.accueil.niveau


def inscrites() -> tuple[Section, ...]:
    """
    Le registre des sections, SEUL endroit où l'on en inscrit une. Import
    différé : chaque module qui déclare une section importe celui-ci.
    """
    from app import admin_menu
    return (admin_menu.SECTION,)


def _candidates(section: Section) -> list[tuple[str, EntreeSection]]:
    return [("accueil", section.accueil)] + [
        (cle, e) for cle, e in section.entrees.items() if not e.externe]


def entree_dans(section: Section, chemin: str) -> str | None:
    """Clé de l'entrée de `section` à laquelle appartient `chemin` ("accueil"
    pour son accueil), ou None. Sans requête : sert aussi aux tests."""
    return _page_courante(chemin, _candidates(section))


def page_de(chemin: str) -> tuple[Section, str] | None:
    """
    La section et la clé d'entrée de `chemin`, ou None hors de toute section.
    Le plus long début d'adresse l'emporte, toutes sections confondues ; à
    égalité (interdite par `problemes()`), aucune préférence n'est garantie.
    Sans requête, sans lecture en base.
    """
    registre = inscrites()
    toutes = [((i, cle), e) for i, s in enumerate(registre) for cle, e in _candidates(s)]
    trouve = _page_courante(chemin, toutes)
    if trouve is None:
        return None
    i, cle = trouve
    return registre[i], cle


def problemes(sections: tuple[Section, ...] | None = None) -> list[str]:
    """
    Ce qui rend le registre incohérent, en clair (liste vide : rien). Lu par
    `tests/test_sections.py`.
    - deux sections du même nom (le `<nav>` ne serait plus distinct) ;
    - un même début d'adresse revendiqué par deux sections (une page, une
      section) ;
    - une entrée d'un niveau plus bas que l'accueil de sa section (elle ne
      s'afficherait jamais à ce niveau) ;
    - une clé de groupe inconnue, ou une entrée hors de tout groupe.
    """
    sections = inscrites() if sections is None else sections
    erreurs = []
    noms = [s.nom for s in sections]
    for nom in sorted({n for n in noms if noms.count(n) > 1}):
        erreurs.append(f"Deux sections s'appellent « {nom} ».")
    proprietaire: dict[str, str] = {}
    for s in sections:
        debuts = set()
        for _, e in _candidates(s):
            debuts.update(d.rstrip("/") for d in (e.url, *e.aussi))
        for d in sorted(debuts):
            autre = proprietaire.setdefault(d, s.nom)
            if autre != s.nom:
                erreurs.append(f"« {d} » est revendiqué par « {autre} » et « {s.nom} ».")
        for cle, e in s.entrees.items():
            if e.niveau < s.niveau:
                erreurs.append(f"« {s.nom} » : l'entrée « {cle} » est sous le niveau de l'accueil.")
        dans_groupes = [c for _, cles in s.groupes for c in cles]
        for c in dans_groupes:
            if c not in s.entrees:
                erreurs.append(f"« {s.nom} » : clé de groupe inconnue « {c} ».")
        for c in s.entrees:
            if dans_groupes.count(c) != 1:
                erreurs.append(f"« {s.nom} » : l'entrée « {c} » doit être dans un groupe et un seul.")
    return erreurs


# Clés posées sur `request.state`, une fois par requête.
_ETAT_CADRE = "_cadre_section"
_ETAT_BENEVOLE = "_niveau_benevole"


def _est_benevole(request: Request) -> bool:
    """
    Le jeton (ou une session) ouvre-t-il les écrans bénévole ? Réutilise le
    public du menu s'il est déjà calculé (`menu.menu_navigation`, mémorisé
    sur `request.state`) : la lecture du jeton n'est jamais faite deux fois.
    """
    deja = getattr(request.state, _ETAT_BENEVOLE, None)
    if deja is not None:
        return deja
    menu = getattr(request.state, "_menu_navigation", None)
    benevole = menu.public == "benevole" if menu is not None else auth.peut_ecrire(request)
    setattr(request.state, _ETAT_BENEVOLE, benevole)
    return benevole


def niveau_visiteur(request: Request, plancher: Niveau = Niveau.BUREAU) -> Niveau | None:
    """
    Le niveau de cette requête, ou None. Le niveau bénévole n'est cherché que
    si `plancher` le demande : c'est lui qui coûte la lecture du jeton.
    Ordre : administrateur (session en mémoire), bureau (mémorisé par
    `admin_auth.bureau_connecte`), puis le jeton.
    """
    if admin_auth.admin_connecte(request):
        return Niveau.ADMIN
    if admin_auth.bureau_connecte(request):
        return Niveau.BUREAU
    if plancher <= Niveau.BENEVOLE and _est_benevole(request):
        return Niveau.BENEVOLE
    return None


@dataclass
class Cadre:
    """Ce que les rendus du cadre parcourent, pour cette requête."""

    section: Section
    groupes: list[tuple[str, list[tuple[str, EntreeSection]]]]
    courante: str                       # clé de l'entrée courante, "accueil" compris
    groupe: str | None                  # titre du groupe de la page (None : accueil)

    @property
    def accueil(self) -> EntreeSection:
        return self.section.accueil

    @property
    def entree(self) -> EntreeSection:
        return self.accueil if self.courante == "accueil" else self.section.entrees[self.courante]

    @property
    def ordinateur(self) -> bool:
        return self.entree.ordinateur


def cadre(request: Request, formation_url: str | None = None) -> Cadre | None:
    """
    Le cadre de cette page, ou None : page hors de toute section, ou niveau
    du visiteur sous celui de la section. Calculé une seule fois par requête
    (mémorisé sur `request.state`). Chaque niveau ne reçoit que ses entrées,
    et un groupe vide est omis. Coût : voir l'en-tête du module.

    `formation_url` : l'adresse du site de formation, déjà filtrée par
    l'appelant (None en mode formation ou sans adresse réglée). C'est
    `app/templating.py` qui la lit dans les mêmes variables globales que le
    reste des gabarits, et la transmet.
    """
    if hasattr(request.state, _ETAT_CADRE):
        return getattr(request.state, _ETAT_CADRE)
    resultat = None
    trouve = page_de(request.url.path)
    if trouve is not None:
        section, courante = trouve
        niveau = niveau_visiteur(request, plancher=section.niveau)
        if niveau is not None and niveau >= section.niveau:
            groupes = []
            groupe = None
            for titre, cles in section.groupes:
                entrees = []
                for c in cles:
                    e = section.entrees[c]
                    if e.niveau > niveau:
                        continue
                    if e.condition == "formation":
                        if not formation_url:
                            continue
                        e = replace(e, url=formation_url)
                    entrees.append((c, e))
                if entrees:
                    groupes.append((titre, entrees))
                if courante in cles:
                    groupe = titre
            resultat = Cadre(section, groupes, courante, groupe)
    setattr(request.state, _ETAT_CADRE, resultat)
    return resultat
