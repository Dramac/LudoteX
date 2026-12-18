"""
La section « Jeux et boîtes » (lot grand-ecran-3) : la colonne gauche du
catalogue sur ordinateur. Mécanisme dans `app/sections.py` ; ce module ne
fait que DÉCLARER la section, et il est le SEUL DOMICILE des entrées qu'elle
porte (libellé, icône, adresse, niveau) : les titres des pages du bureau
(`app/routes/admin.py`) les lisent ici. L'administration n'en garde qu'un
renvoi, « Catalogue et outils », vers l'accueil (lot menu-admin-1,
`app/admin_menu.py`).

QUI VOIT QUOI
-------------
- Le VISITEUR : le catalogue d'avant, sans colonne (aucun niveau).
- Le BÉNÉVOLE (jeton) : l'accueil « Catalogue » et le groupe « Au comptoir »
  (Jeux sortis, Carnet, Noter un jeu demandé), les pages de comptoir qui
  touchent aux boîtes. Chacune mène à une route sous `exiger_jeton`.
- Le BUREAU et l'administrateur : en plus, « Outils du bureau », les sept
  outils qui formaient le groupe « Jeux et boîtes » de l'administration
  jusqu'au lot grand-ecran-2, et un renvoi vers le tableau de bord.

SUR TÉLÉPHONE (lot menu-admin-1, arbitrage B)
---------------------------------------------
La colonne n'existe qu'à partir de 1024 px. En dessous, le catalogue montre au
bureau et à l'administrateur, EN BAS DE PAGE, le groupe « Outils du bureau »
en tuiles (macro `tuiles` de `_admin_menu.html`, sur le même cadre, limitée à
`GROUPE_BUREAU`) : c'est leur chemin vers ces outils depuis que
l'administration n'en garde qu'un renvoi vers le catalogue. Pas « Au
comptoir » : le bureau a déjà le menu des bénévoles (Jeux sortis, Carnet), et
« Noter un jeu demandé » s'ouvre du bouton du catalogue. Le groupe n'existe
dans le cadre qu'à partir du niveau bureau : un bénévole et un visiteur n'ont
rien de neuf. Le bloc est rendu à toute largeur et masqué en CSS à partir de
1024 px (`.adm-tuiles-accueil`, comme les tuiles du tableau de bord) : le
serveur ne connaît pas la largeur de l'écran.

Ce qui n'y est PAS, à dessein :
- les filtres du catalogue (lieu, recherche, « Dernières acquisitions ») :
  ce sont des paramètres d'une même page, pas des pages ; une entrée vers
  `/catalogue?lieu=…` serait marquée page courante en même temps que
  l'accueil (la page courante se décide par l'adresse, sans paramètres) ;
- la fiche d'un exemplaire (`/jeu/<id>`), écran du comptoir (lot 5) ;
- le scanner, geste du comptoir, déjà en tête du menu.

VISIBILITÉ (arbitrage C)
------------------------
Une entrée bénévole qui suit un module réglable porte la clé de l'entrée du
MENU dont elle reprend la visibilité (`menu="carnet"`) : le cadre la masque
quand le menu la masque, sans relire les modules (le menu est calculé une
fois par requête, avant le cadre). « Jeux sortis » et « Noter un jeu
demandé » n'ont pas de module : leur route ne demande que le jeton. Les
entrées du bureau ne sont JAMAIS filtrées : le bureau prépare un module avant
de l'ouvrir (règle de l'administration, `app/admin_menu.py`).

LIBELLÉS
--------
Uniques dans la section. Les pages bénévoles reprennent leur libellé du menu
(« Jeux sortis », « Carnet ») ; « Jeux demandés » est déjà le libellé de la
liste du bureau : la page bénévole, qui sert à NOTER une demande, s'appelle
ici « Noter un jeu demandé », comme le bouton du catalogue (« Noter ce jeu
comme demandé »).
"""

from __future__ import annotations

from app import sections
from app.sections import EntreeSection, Fil, Niveau, Section

BENEVOLE = Niveau.BENEVOLE
BUREAU = Niveau.BUREAU

ACCUEIL = EntreeSection("Catalogue", "🎲", "/catalogue", niveau=BENEVOLE)

ENTREES: dict[str, EntreeSection] = {
    # --- Au comptoir (bénévole) ---------------------------------------------
    "sortis": EntreeSection("Jeux sortis", "📤", "/sortis", niveau=BENEVOLE),
    "carnet_benevole": EntreeSection("Carnet", "🛠️", "/maintenance", niveau=BENEVOLE,
                                     menu="carnet"),
    "demande": EntreeSection("Noter un jeu demandé", "✍️", "/jeux-demandes", niveau=BENEVOLE),
    # --- Outils du bureau (jusqu'au lot grand-ecran-2 dans l'administration) --
    "jeux": EntreeSection("Rechercher un jeu", "🔎", "/admin/jeux", aussi=("/admin/jeu/",),
                          niveau=BUREAU),
    "jeu_nouveau": EntreeSection("Créer un jeu", "➕", "/admin/jeu-nouveau", niveau=BUREAU),
    "etiquettes": EntreeSection("Étiquettes", "🖨️", "/admin/etiquettes", ordinateur=True,
                                niveau=BUREAU, aussi=("/admin/etiquette/",)),
    "rangement": EntreeSection("Rangement", "🗄️", "/admin/rangement", niveau=BUREAU),
    # Pas de compteur « (3) » : voir l'en-tête d'`app/admin_menu.py`.
    "carnet": EntreeSection("Carnet de maintenance", "⚠️", "/admin/signalements", niveau=BUREAU),
    "categories": EntreeSection("Catégories de signalement", "🏷️",
                                "/admin/categories-signalement", niveau=BUREAU),
    "demandes": EntreeSection("Jeux demandés", "🙋", "/admin/jeux-demandes", niveau=BUREAU),
    # Renvoi vers le tableau de bord : il ne fait pas de `/admin` une page de
    # cette section (`sections.EntreeSection.renvoi`).
    "administration": EntreeSection("Administration", "🔑", "/admin", niveau=BUREAU,
                                    renvoi=True),
}

# Les outils du bureau, dans l'ordre du groupe d'avant (administration
# jusqu'au lot grand-ecran-2) ; le bas du catalogue en fait ses tuiles sur
# téléphone (`GROUPE_BUREAU`, voir l'en-tête).
OUTILS_DU_BUREAU = ["jeux", "jeu_nouveau", "etiquettes", "rangement",
                    "carnet", "categories", "demandes"]

# Titre du groupe que le bas du catalogue montre au bureau sur téléphone.
GROUPE_BUREAU = "Outils du bureau"

GROUPES: list[tuple[str, list[str]]] = [
    ("Au comptoir", ["sortis", "carnet_benevole", "demande"]),
    (GROUPE_BUREAU, OUTILS_DU_BUREAU + ["administration"]),
]

SECTION = Section(
    "Jeux et boîtes", ACCUEIL, ENTREES, GROUPES,
    # Arbitrage B du lot grand-ecran-3 : sur les outils du bureau, le fil
    # ramène au tableau de bord (« ← Administration · Jeux et boîtes », comme
    # avant ce lot), d'où le bureau atteint aussi le catalogue. Pas de fil sur les pages du comptoir :
    # le bénévole a sa barre du bas.
    fil=Fil("Administration", adresse="/admin", niveau=BUREAU),
)


def entree_de(chemin: str) -> str | None:
    """Clé de l'entrée de la section à laquelle appartient `chemin`, ou None."""
    trouve = sections.page_de(chemin)
    return trouve[1] if trouve is not None and trouve[0] is SECTION else None
