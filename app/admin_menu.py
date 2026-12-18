"""
Les entrées de l'administration : UN SEUL DOMICILE (série admin, lot 1).

L'administration est la première SECTION du cadre de section (lot
grand-ecran-2) : le mécanisme (niveaux, page courante, coût, rendu) vit dans
`app/sections.py` ; ce module ne fait que DÉCLARER la section (`SECTION`) :
chaque entrée décrite ICI une seule fois (libellé, icône, adresse, marque
« page d'ordinateur », niveau), ses groupes, son accueil, son fil
« ← Administration · groupe » et son lien « Se déconnecter ». Ses rendus
(`_admin_menu.html`) :

- le bandeau latéral, à partir de 1024 px, sur chaque page d'administration ;
- le fil « ← Administration · groupe » en tête de ces pages ;
- le bandeau « page d'ordinateur », sur téléphone, sur les pages marquées ;
- les tuiles du tableau de bord, sur téléphone et tablette.

Depuis le lot grand-ecran-3, les sept outils du bureau sur les jeux
(rechercher et créer un jeu, étiquettes, rangement, carnet de maintenance,
catégories de signalement, jeux demandés) relèvent de la section « Jeux et
boîtes » (`app/section_jeux.py`, leur seul domicile) : leurs pages prennent sa
colonne. Depuis le lot menu-admin-1, l'administration n'en garde plus qu'UN
renvoi, « Catalogue et outils », vers l'accueil de cette section
(`/catalogue`), seul dans son groupe « Jeux et boîtes » : la colonne du
catalogue porte les outils sur ordinateur, et le bas du catalogue les montre
au bureau en tuiles sur téléphone (`catalogue.html`, macro `tuiles`). Sept
renvois répétaient la colonne entière dans un bandeau déjà long.

Depuis le lot grand-ecran-4, de même, « Programme et tournois »
(`/programme/gestion`, page bénévole) et les quatre réglages du programme
(importer, types de séance, publics, lieux et tables) relèvent de la section
« Tournois et programme » (`app/section_tournois.py`, leur seul domicile) ;
l'administration les garde en renvois, à leur place dans « L'événement ».

Le cadre est posé par `base.html` lui-même, sans qu'aucun gabarit
`admin_*.html` ait à le demander (arbitrage de Simon, 2026-12-04) : il
apparaît quand un administrateur OU LE BUREAU est connecté ET que la page
appartient à une entrée d'ici. Une page partagée avec les bénévoles
(`/planning/admin`, `/tombola/gestion`) ne le prend donc que pour eux :
l'accueil, et toutes les entrées, sont au niveau bureau au moins.
`/programme/gestion` a quitté l'administration au lot grand-ecran-4 : elle
prend la colonne « Tournois et programme », bénévole compris.

NIVEAUX (lot bureau-2 ; `niveau` depuis le lot grand-ecran-2)
--------------------------------------------------------------
Chaque entrée dit à partir de quel niveau elle s'affiche (`niveau=BUREAU`) ;
sans niveau, elle reste à l'administrateur : refus par défaut, comme les
gardes. Le bureau ne voit que ses entrées, et un groupe sans entrée ne
s'affiche pas. Le marquage suit les gardes, il ne les remplace pas :
`tests/test_acces_bureau.py` vérifie que chaque entrée ouverte au bureau
mène à une route de `OUVERTES_AU_BUREAU`, et chaque entrée administrateur
seul à une route qui n'y est pas. Aucune entrée de l'administration n'est au
niveau bénévole : sur ses pages, le jeton n'est jamais lu.

RÈGLES
------
- **L'administration n'est pas filtrée par `module_visible`** : le bureau
  prépare un module avant de l'ouvrir (rendez-vous, tombola…). Toutes les
  entrées sont montrées, quel que soit l'état des modules. Seul le lien vers
  le site de formation a une condition (celle d'avant ce lot).
- **Aucune lecture en base** : libellés fixes, aucun compteur. Le niveau se
  lit par les sessions : celle de l'administrateur est en mémoire, celle du
  bureau est lue UNE fois par requête et mémorisée sur `request.state` par
  `admin_auth.bureau_connecte` — la garde de la page l'a déjà lue, le cadre
  ne coûte donc aucune requête de plus. Le nombre de signalements ouverts ne
  figure que dans « À traiter », sur le tableau de bord (arbitrage du lot
  admin-1 : un compteur ici coûterait une requête sur CHAQUE page
  d'administration, motif déjà retenu au lot menu-1 pour le menu des
  bénévoles).
- **Rien de personnel** : aucune donnée saisie n'entre dans le cadre.
- **Page courante** : règle de `menu._page_courante`, réutilisée telle
  quelle (le plus long début d'adresse, avec les débuts `aussi`), appliquée
  à toutes les sections à la fois (`sections.page_de`). Le tableau de bord
  (`/admin`) est le début le plus court de toutes les adresses `/admin/…` :
  une page d'administration qu'aucune entrée ne revendique (la confirmation
  de la clôture, par exemple) se rattache à lui.
"""

from __future__ import annotations

from dataclasses import replace

from app import section_jeux, section_tournois, sections
from app.sections import EntreeSection, Niveau, Section

# Nom gardé (lot grand-ecran-2) : les déclarations ci-dessous et leurs
# commentaires le lisent depuis le lot admin-1.
EntreeAdmin = EntreeSection
BUREAU = Niveau.BUREAU


# Le niveau de l'accueil est celui de la section : le cadre apparaît au
# bureau et à l'administrateur, jamais en dessous.
ACCUEIL = EntreeAdmin("Tableau de bord", "🏠", "/admin", niveau=BUREAU)

ENTREES: dict[str, EntreeAdmin] = {
    # --- Jeux et boîtes : UN renvoi (lot menu-admin-1, arbitrage A) --------
    # Les sept outils vivent dans `app/section_jeux.py` (seul domicile) ; leur
    # entrée est la colonne du catalogue sur ordinateur et, sur téléphone, les
    # tuiles du bas du catalogue (bureau et administrateur). Un renvoi n'est
    # jamais page courante, et s'ouvre dans le même onglet.
    "catalogue": EntreeAdmin("Catalogue et outils", "🎲", section_jeux.ACCUEIL.url,
                             niveau=BUREAU, renvoi=True),
    # --- L'événement --------------------------------------------------------
    "evenement": EntreeAdmin("Nom, date, éditions", "📅", "/admin/evenement", niveau=BUREAU),
    # --- … dont des RENVOIS (lot grand-ecran-4, même recette qu'au lot 3) ---
    # « Programme et tournois » et les quatre réglages du programme relèvent
    # de « Tournois et programme » (`app/section_tournois.py`, leur seul
    # domicile). Même place, même libellé, même icône, même marque 💻 : le
    # bandeau et les tuiles du tableau de bord ne changent pas. Un renvoi de
    # l'administration est au niveau bureau et ne suit jamais le menu (« Programme
    # et tournois » est une entrée bénévole dans sa section).
    **{c: replace(section_tournois.ENTREES[c], renvoi=True, niveau=BUREAU, menu=None)
       for c in section_tournois.RENVOYEES},
    "ecran": EntreeAdmin("Écran de salle", "📺", "/admin/ecran-salle", niveau=BUREAU),
    # Page bénévole (jeton), sous la garde du module : module désactivé, elle
    # répond « Module indisponible », qui mène l'administrateur à
    # « Fonctionnalités » (lot admin-14). La page publique `/tombola` n'en
    # relève pas (règle du plus long début : `/tombola` ≠ `/tombola/gestion`).
    "tombola": EntreeAdmin("Tombola", "🎟️", "/tombola/gestion", niveau=BUREAU),
    "planning": EntreeAdmin("Planning bénévole", "👥", "/planning/admin", niveau=BUREAU),
    # --- Rendez-vous (« Hors événement » jusqu'au lot menu-admin-1, qui l'a
    # remonté sous « Jeux et boîtes » : le groupe qu'ouvre le bureau toute
    # l'année ; même mot que la page publique « Nos rendez-vous ») ----------
    # Toujours proposé au bureau, même module désactivé : il prépare avant
    # d'ouvrir la page.
    # Deux entrées (lot agenda-4, arbitrage 3 de la série agenda) : CONSULTER
    # à l'adresse d'avant (liens « ← », favoris, retour du compteur ; la
    # fiche d'un rendez-vous daté en relève), et CRÉER, avec ce qui ne sert
    # qu'à créer : réguliers, ajout d'un ponctuel, lieux.
    "rdv": EntreeAdmin("Calendrier des rendez-vous", "📆", "/admin/rendez-vous", niveau=BUREAU),
    "rdv_creer": EntreeAdmin("Créer des rendez-vous", "✏️", "/admin/rendez-vous/creer",
                             niveau=BUREAU, aussi=("/admin/rendez-vous/reguliers/",
                                    "/admin/rendez-vous/nouveau",
                                    "/admin/rendez-vous/lieux")),
    "valises": EntreeAdmin("Valises", "🧳", "/admin/rendez-vous/valises", niveau=BUREAU),
    # Le kit de publication du mois (lot soirees-5) : il n'était atteint que
    # par un lien en bas du calendrier et de la fiche d'un rendez-vous.
    # « Communication » depuis le lot menu-admin-1 (« Programme du mois »
    # avant) : l'outil change de nom, pas ce qu'il produit (visuels et texte
    # du programme d'un mois).
    "publier": EntreeAdmin("Communication", "📣", "/admin/rendez-vous/publier", niveau=BUREAU),
    "bilan": EntreeAdmin("Bilan des rendez-vous", "📈", "/admin/rendez-vous/bilan",
                         ordinateur=True, niveau=BUREAU),
    # --- Accès et sécurité --------------------------------------------------
    "jeton": EntreeAdmin("Accès bénévole", "🔗", "/admin/jeton", niveau=BUREAU),
    "motdepasse": EntreeAdmin("Mot de passe", "🔑", "/admin/motdepasse"),
    "journal": EntreeAdmin("Journal d'activité", "📜", "/admin/journal"),
    "supervision": EntreeAdmin("Supervision", "🩺", "/admin/supervision"),
    # --- Données ------------------------------------------------------------
    "donnees": EntreeAdmin("Catalogue et sauvegardes", "🗄️", "/admin/donnees",
                           ordinateur=True, aussi=("/admin/sauvegarde/",)),
    "palmares": EntreeAdmin("Gagnants des tournois", "🏆", "/admin/palmares", niveau=BUREAU),
    "interne": EntreeAdmin("Responsables et consignes", "📝", "/admin/organisation-interne", niveau=BUREAU),
    # --- Réglages -----------------------------------------------------------
    "identite": EntreeAdmin("Identité", "🎨", "/admin/identite"),
    "fonctionnalites": EntreeAdmin("Fonctionnalités", "🔧", "/admin/fonctionnalites"),
    "aide": EntreeAdmin("Aide", "❓", "/admin/aide", niveau=BUREAU),
    "formation": EntreeAdmin("Site de formation", "🎓", "",
                             externe=True, condition="formation", niveau=BUREAU),
}

# Groupes par thème, validés sur maquette par Simon le 2026-12-04
# (interne/maquettes/admin/gen.py) ; « Rendez-vous » remonté en deuxième
# place et renommé au lot menu-admin-1 (demande de Simon, 2026-12-18).
GROUPES: list[tuple[str, list[str]]] = [
    ("Jeux et boîtes", ["catalogue"]),
    ("Rendez-vous", ["rdv", "rdv_creer", "valises", "publier", "bilan"]),
    ("L'événement", ["evenement", "programme", "importer", "types", "publics",
                     "lieux", "ecran", "tombola", "planning"]),
    ("Accès et sécurité", ["jeton", "motdepasse", "journal", "supervision"]),
    ("Données", ["donnees", "palmares", "interne"]),
    ("Réglages", ["identite", "fonctionnalites", "aide", "formation"]),
]


SECTION = Section(
    "Administration", ACCUEIL, ENTREES, GROUPES,
    fil="Administration",
    sortie=("Se déconnecter", "/admin/logout"),
)


def entree_de(chemin: str) -> str | None:
    """
    Clé de l'entrée d'administration à laquelle appartient `chemin`
    ("accueil" pour le tableau de bord), ou None hors administration — y
    compris pour une page `/admin/…` qu'une autre section revendique (les
    outils de « Jeux et boîtes »). Sans requête : sert aussi aux tests.
    """
    trouve = sections.page_de(chemin)
    return trouve[1] if trouve is not None and trouve[0] is SECTION else None
