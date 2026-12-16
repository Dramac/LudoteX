"""
La section « Tournois et programme » (lot grand-ecran-4) : la colonne gauche
de la liste des tournois sur ordinateur. Mécanisme dans `app/sections.py` ;
ce module ne fait que DÉCLARER la section, et il est le SEUL DOMICILE des
entrées qu'elle porte (libellé, icône, adresse, niveau) : les titres de
« Programme et tournois » (`app/tournoi/routes_programme.py`), des listes
réglables (`app/routes/admin.py`) et les renvois de l'administration
(`app/admin_menu.py`) les lisent ici.

QUI VOIT QUOI
-------------
- Le VISITEUR : les pages d'avant, sans colonne (aucun niveau). La liste
  des tournois, la fiche d'un tournoi, la grille, le palmarès et les aides
  sont publiques ; elles ne prennent la colonne que pour un bénévole.
- Le BÉNÉVOLE (jeton) : l'accueil « Tournois » (la liste, la fiche d'un
  tournoi et ses pages de gestion, `/tournoi/…`), « Préparer » (Nouveau
  tournoi, Programme et tournois, Publier le programme), « Pendant
  l'événement » (Ouvrir les tournois du jour, Grille par lieu, Palmarès),
  « Aide » (des tournois, du programme). Chacune mène à une route que le
  jeton ouvre.
- Le BUREAU et l'administrateur : en plus, « Outils du bureau », les quatre
  réglages du programme qui vivaient dans le groupe « L'événement » de
  l'administration jusqu'au lot grand-ecran-3, et un renvoi vers le tableau
  de bord.

« Programme et tournois » (`/programme/gestion`) quitte l'administration et
devient une entrée bénévole : le bénévole y gagne la colonne. Son libellé ne
change pas (arbitrage C) : il couvre aussi la fiche d'une séance,
`/creneaux/<id>/…`, tournoi ou élément du programme.

Ce qui n'y est PAS, à dessein :
- « Brouillons », « En cours », « À venir » : des parties de la liste des
  tournois, pas des pages (arbitrage B) ; la liste les sépare elle-même ;
- la liste publique du programme (`/programme`) et la fiche d'un élément
  (`/programme/<id>`, dont les sous-pages de gestion `/programme/<id>/jeux`
  et `…/supprimer` partagent le début) : sans colonne, comme avant ;
- l'écran de salle, la tombola, le planning : ni un tournoi ni le
  programme ; les gagnants des tournois et les responsables et consignes :
  des purges, à côté des autres dans l'administration.

VISIBILITÉ
----------
Une entrée bénévole qui suit un module réglable porte la clé de l'entrée du
MENU qui couvre sa page (`menu="tournois"` : `/tournoi/aide` est une page de
l'entrée « Tournois » du menu, par son début `/tournoi/`) ; le cadre la
masque quand le menu la masque, sans lecture de plus. « Nouveau tournoi » et
« Publier le programme » (`/creneaux/…`, ouverts si l'un des deux modules
l'est) et les pages du seul module « programme » (`/programme/gestion`,
`/programme/aide`) n'ont pas d'entrée de menu qui suive exactement leur
garde : elles restent montrées (voir le compte rendu du lot, écart signalé).
L'accueil n'est jamais masqué. Les entrées du bureau ne sont JAMAIS
filtrées (règle de l'administration).

LIBELLÉS
--------
Uniques dans la section : deux aides, « Aide des tournois » et « Aide du
programme ». Les autres reprennent le titre de leur page.
"""

from __future__ import annotations

from app import sections
from app.sections import EntreeSection, Fil, Niveau, Section

BENEVOLE = Niveau.BENEVOLE
BUREAU = Niveau.BUREAU

# `/tournoi/…` : la fiche publique d'un tournoi et toutes ses pages de
# gestion (gérer, inscrits, rondes, scores…).
ACCUEIL = EntreeSection("Tournois", "🏆", "/tournois", aussi=("/tournoi/",), niveau=BENEVOLE)

ENTREES: dict[str, EntreeSection] = {
    # --- Préparer (bénévole) --------------------------------------------------
    # L'adresse porte `?tournoi=1` (la case « C'est un tournoi » cochée) ; la
    # page courante se décide sur le chemin seul : `aussi` revendique la fiche
    # neuve, tournoi ou élément du programme.
    "nouveau": EntreeSection("Nouveau tournoi", "➕", "/creneaux/nouveau?tournoi=1",
                             aussi=("/creneaux/nouveau",), niveau=BENEVOLE),
    # Déplacée de l'administration (arbitrage C : libellé gardé). Les fiches
    # des séances (`/creneaux/<id>/modifier`, `…/dupliquer`) en relèvent.
    "programme": EntreeSection("Programme et tournois", "🗓️", "/programme/gestion",
                               aussi=("/creneaux/",), niveau=BENEVOLE),
    "publier": EntreeSection("Publier le programme", "📢", "/creneaux/publier", niveau=BENEVOLE),
    # --- Pendant l'événement (bénévole) ---------------------------------------
    "ouvrir": EntreeSection("Ouvrir les tournois du jour", "🔓", "/tournoi/ouvrir-aujourdhui",
                            niveau=BENEVOLE, menu="tournois"),
    "grille": EntreeSection("Grille par lieu", "🗺️", "/grille", niveau=BENEVOLE,
                            menu="programme"),
    "palmares": EntreeSection("Palmarès", "🥇", "/palmares", niveau=BENEVOLE, menu="palmares"),
    # --- Aide (bénévole) ------------------------------------------------------
    "aide_tournois": EntreeSection("Aide des tournois", "❓", "/tournoi/aide", niveau=BENEVOLE,
                                   menu="tournois"),
    "aide_programme": EntreeSection("Aide du programme", "❓", "/programme/aide",
                                    niveau=BENEVOLE),
    # --- Outils du bureau (jusqu'au lot grand-ecran-3 dans l'administration) --
    "importer": EntreeSection("Importer le programme", "📥", "/admin/creneaux/importer",
                              ordinateur=True, niveau=BUREAU, aussi=("/admin/creneaux/",)),
    "types": EntreeSection("Types de séance", "🎪", "/admin/programme-types", niveau=BUREAU),
    "publics": EntreeSection("Publics", "👪", "/admin/programme-publics", niveau=BUREAU),
    "lieux": EntreeSection("Lieux et tables", "📍", "/admin/programme-lieux", niveau=BUREAU),
    # Renvoi vers le tableau de bord (`sections.EntreeSection.renvoi`).
    "administration": EntreeSection("Administration", "🔑", "/admin", niveau=BUREAU,
                                    renvoi=True),
}

# Ce que l'administration garde en renvois, à la place qu'ils avaient dans son
# groupe « L'événement » (`admin_menu`), et dans cet ordre.
RENVOYEES = ["programme", "importer", "types", "publics", "lieux"]

GROUPES: list[tuple[str, list[str]]] = [
    ("Préparer", ["nouveau", "programme", "publier"]),
    ("Pendant l'événement", ["ouvrir", "grille", "palmares"]),
    ("Aide", ["aide_tournois", "aide_programme"]),
    ("Outils du bureau", ["importer", "types", "publics", "lieux", "administration"]),
]

SECTION = Section(
    "Tournois et programme", ACCUEIL, ENTREES, GROUPES,
    # Arbitrage C : le fil d'avant, mot pour mot, là où le bureau arrive de
    # l'administration — ses outils, et « Programme et tournois » (page
    # bénévole, `aussi` du fil : le bureau seul l'y voit). « L'événement » est
    # le groupe de l'administration où vivent les renvois
    # (`tests/test_section_tournois.py` le vérifie). Pas de fil pour le
    # bénévole : il a sa barre du bas.
    fil=Fil("Administration", adresse="/admin", niveau=BUREAU, lieu="L'événement",
            aussi=("programme",)),
)


def entree_de(chemin: str) -> str | None:
    """Clé de l'entrée de la section à laquelle appartient `chemin`, ou None."""
    trouve = sections.page_de(chemin)
    return trouve[1] if trouve is not None and trouve[0] is SECTION else None
