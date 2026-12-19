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

La première section est l'administration (`app/admin_menu.py`), la deuxième
« Jeux et boîtes » (`app/section_jeux.py`, lot grand-ecran-3), la troisième
« Tournois et programme » (`app/section_tournois.py`, lot grand-ecran-4).
Une section s'INSCRIT dans `inscrites()` ci-dessous, et nulle part ailleurs.

RENVOIS (lot grand-ecran-3)
---------------------------
Un RENVOI est une entrée qui mène à une page d'UNE AUTRE section, sans la
revendiquer (`renvoi=True`) : il ne fait pas de son adresse une page de la
section, il n'est donc jamais page courante (`aria-current`), `problemes()`
ne le compte pas parmi les débuts d'adresse, et il s'ouvre dans le même
onglet (ce n'est pas un lien `externe`). `problemes()` vérifie en revanche
qu'il mène bien à une page d'une autre section. C'est le chemin d'une
colonne à l'autre : l'administration renvoie vers les outils de « Jeux et
boîtes », qui renvoie vers le tableau de bord.

FIL
---
`fil` : un libellé (le fil mène alors à l'accueil de la section et nomme le
groupe de la page) ou un `Fil` qui précise où il mène et à partir de quel
niveau d'ENTRÉE il paraît. Un fil qui mène hors de la section nomme la
section, pas le groupe : « ← Administration · Jeux et boîtes » sur un outil
du bureau, comme avant que ces outils ne quittent l'administration.

Lot grand-ecran-4 : un `Fil` peut nommer un autre lieu que la section
(`lieu`), quand le fil d'avant le déplacement disait autre chose (« ←
Administration · L'événement » pour les réglages du programme) ; et paraître
AUSSI sur les pages de quelques entrées plus basses (`aussi`, des clés),
mais alors seulement pour un visiteur qui atteint lui-même le niveau du fil :
« Programme et tournois », page bénévole, garde pour le bureau le fil qu'il
avait dans l'administration, et le bénévole n'en voit aucun.

VISIBILITÉ DES ENTRÉES BÉNÉVOLES (lot grand-ecran-3)
----------------------------------------------------
Le cadre ne lit pas `module_visible`. Une entrée de niveau bénévole qui mène
à une page d'un module réglable porte la clé de l'entrée du MENU dont elle
suit la visibilité (`menu="carnet"`) : le cadre la masque quand le menu la
masque, en relisant le menu de la requête (`menu.menu_navigation`, déjà
calculé et mémorisé par `base.html`) — aucune lecture de plus. Sa page doit
être une page de cette entrée du menu (son adresse ou l'un de ses débuts
`aussi`, règle de la page courante) : `/tournoi/aide` suit « Tournois », dont
`/tournoi/` est un début (lot grand-ecran-4 ; au lot 3, l'adresse devait être
la même). Une entrée du bureau ne suit jamais le menu (`problemes()`) : le
bureau prépare un module avant de l'ouvrir.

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

import sqlite3
from dataclasses import dataclass, field, replace
from enum import IntEnum

from starlette.requests import Request

from app import admin_auth, auth, menu
from app.menu import _page_courante


class Niveau(IntEnum):
    """Les trois niveaux d'accès, ordonnés : un niveau voit ce qui est au sien
    et en dessous. Seul domicile de ces valeurs : les tests les importent."""

    BENEVOLE = 1
    BUREAU = 2
    ADMIN = 3


# Ce que le bandeau dit du niveau (lot accueil-1) : seul domicile des mots, les
# tests l'importent. Pas « connecté » : le bénévole n'a pas de session, il a un
# jeton.
LIBELLES_NIVEAU: dict[Niveau, str] = {
    Niveau.BENEVOLE: "Bénévole",
    Niveau.BUREAU: "Bureau",
    Niveau.ADMIN: "Administrateur",
}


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
    # Renvoi vers une page d'une autre section (voir l'en-tête) : jamais page
    # courante, jamais revendiqué, même onglet.
    renvoi: bool = False
    # Clé de l'entrée du menu (`app/menu.py`) dont celle-ci suit la
    # visibilité ; entrées de niveau bénévole seulement (voir l'en-tête).
    menu: str | None = None


@dataclass(frozen=True)
class Fil:
    """Le fil « ← libellé · lieu » en tête des pages d'une section."""

    libelle: str
    # Où il mène ; None : l'accueil de la section (le lieu est alors le groupe
    # de la page), sinon le lieu est le nom de la section.
    adresse: str | None = None
    # Il ne paraît que sur les pages des entrées de ce niveau et au-dessus.
    niveau: Niveau = Niveau.BENEVOLE
    # Ce qu'il nomme après « · » quand il mène hors de la section ; None : le
    # nom de la section.
    lieu: str | None = None
    # Clés d'entrées plus basses où il paraît aussi, pour un visiteur de son
    # niveau au moins (voir l'en-tête).
    aussi: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class Section:
    """Une section qui a son cadre. `nom` est obligatoire : voir l'en-tête."""

    nom: str
    accueil: EntreeSection
    entrees: dict[str, EntreeSection]
    groupes: list[tuple[str, list[str]]]
    fil: Fil | str | None = None             # un libellé vaut `Fil(libellé)`
    sortie: tuple[str, str] | None = None     # (libellé, adresse)

    def __post_init__(self):
        if not self.nom.strip():
            raise ValueError("Une section doit avoir un nom (aria-label du bandeau).")
        if isinstance(self.fil, str):
            object.__setattr__(self, "fil", Fil(self.fil))

    @property
    def niveau(self) -> Niveau:
        """En dessous de ce niveau, la section n'a pas de cadre."""
        return self.accueil.niveau


def inscrites() -> tuple[Section, ...]:
    """
    Le registre des sections, SEUL endroit où l'on en inscrit une. Import
    différé : chaque module qui déclare une section importe celui-ci.
    """
    from app import admin_menu, section_jeux, section_tournois
    return (admin_menu.SECTION, section_jeux.SECTION, section_tournois.SECTION)


def _candidates(section: Section) -> list[tuple[str, EntreeSection]]:
    """Les entrées qui font d'une adresse une page de la section : ni lien
    externe, ni renvoi."""
    return [("accueil", section.accueil)] + [
        (cle, e) for cle, e in section.entrees.items() if not (e.externe or e.renvoi)]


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
    return _page_parmi(inscrites(), chemin)


def _page_dans(registre: tuple[Section, ...], chemin: str) -> Section | None:
    trouve = _page_parmi(registre, chemin)
    return trouve[0] if trouve is not None else None


def _page_parmi(registre: tuple[Section, ...], chemin: str) -> tuple[Section, str] | None:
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
    - une clé de groupe inconnue, ou une entrée hors de tout groupe ;
    - un renvoi qui ne mène pas à une page d'une autre section ;
    - une entrée qui suit une clé inconnue du menu, ou une entrée du menu
      dont sa page n'est pas une page, ou une entrée du bureau qui suit le
      menu ;
    - un fil qui paraît aussi sur une clé inconnue de la section.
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
            if e.renvoi:
                cible = _page_dans(sections, e.url)
                if cible is None or cible is s:
                    erreurs.append(f"« {s.nom} » : le renvoi « {cle} » ne mène à aucune autre section.")
            if e.menu is not None:
                suivie = menu.ENTREES.get(e.menu)
                if suivie is None or _page_courante(e.url, [(e.menu, suivie)]) is None:
                    erreurs.append(f"« {s.nom} » : l'entrée « {cle} » suit une entrée du menu "
                                   f"inconnue ou d'une autre adresse (« {e.menu} »).")
                if e.niveau > Niveau.BENEVOLE:
                    erreurs.append(f"« {s.nom} » : l'entrée « {cle} » est au bureau ; "
                                   "elle ne suit pas le menu.")
        dans_groupes = [c for _, cles in s.groupes for c in cles]
        for c in dans_groupes:
            if c not in s.entrees:
                erreurs.append(f"« {s.nom} » : clé de groupe inconnue « {c} ».")
        for c in s.entrees:
            if dans_groupes.count(c) != 1:
                erreurs.append(f"« {s.nom} » : l'entrée « {c} » doit être dans un groupe et un seul.")
        if s.fil is not None:
            for c in s.fil.aussi:
                if c != "accueil" and c not in s.entrees:
                    erreurs.append(f"« {s.nom} » : le fil paraît aussi sur une clé inconnue « {c} ».")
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
    calcule = getattr(request.state, "_menu_navigation", None)
    benevole = calcule.public == "benevole" if calcule is not None else auth.peut_ecrire(request)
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


def niveau_affiche(request: Request) -> str | None:
    """
    Le libellé du niveau le plus élevé de cette requête pour le bandeau, ou
    None (visiteur : rien du tout). Appelé APRÈS `menu.menu_navigation` dans
    `base.html`, qui lui épargne la lecture du jeton. Ne lève jamais : le
    bandeau est rendu aussi sur les pages d'erreur.
    """
    try:
        niveau = niveau_visiteur(request, plancher=Niveau.BENEVOLE)
    except sqlite3.Error:
        return None
    return LIBELLES_NIVEAU[niveau] if niveau is not None else None


@dataclass
class Cadre:
    """Ce que les rendus du cadre parcourent, pour cette requête."""

    section: Section
    groupes: list[tuple[str, list[tuple[str, EntreeSection]]]]
    courante: str                       # clé de l'entrée courante, "accueil" compris
    groupe: str | None                  # titre du groupe de la page (None : accueil)
    niveau: Niveau | None = None        # celui du visiteur (le fil `aussi` le lit)

    @property
    def accueil(self) -> EntreeSection:
        return self.section.accueil

    @property
    def entree(self) -> EntreeSection:
        return self.accueil if self.courante == "accueil" else self.section.entrees[self.courante]

    @property
    def ordinateur(self) -> bool:
        return self.entree.ordinateur

    @property
    def fil(self) -> dict | None:
        """Le fil de cette page (libellé, adresse, lieu), ou None : section
        sans fil, ou entrée sous le niveau du fil (sauf `Fil.aussi`, pour un
        visiteur de ce niveau)."""
        f = self.section.fil
        if f is None:
            return None
        if self.entree.niveau < f.niveau and not (
                self.courante in f.aussi and self.niveau is not None and self.niveau >= f.niveau):
            return None
        if f.adresse is None:
            return {"libelle": f.libelle, "adresse": self.accueil.url, "lieu": self.groupe}
        return {"libelle": f.libelle, "adresse": f.adresse, "lieu": f.lieu or self.section.nom}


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
                    # Arbitrage C : masquée quand le menu la masque. Le menu
                    # de la requête est déjà calculé (base.html) et mémorisé.
                    if e.menu is not None and not menu.menu_navigation(request).montre(e.menu):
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
            resultat = Cadre(section, groupes, courante, groupe, niveau)
    setattr(request.state, _ETAT_CADRE, resultat)
    return resultat
