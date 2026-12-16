"""
Les entrées de l'administration : UN SEUL DOMICILE (série admin, lot 1).

Même principe que `app/menu.py` pour le menu des visiteurs et des bénévoles :
chaque entrée est décrite ICI une seule fois (libellé, icône, adresse, marque
« page d'ordinateur »), et `cadre_admin(request)` calcule UNE FOIS par requête
ce que les rendus parcourent (`_admin_menu.html`) :

- le bandeau latéral, à partir de 1024 px, sur chaque page d'administration ;
- le fil « ← Administration · groupe » en tête de ces pages ;
- le bandeau « page d'ordinateur », sur téléphone, sur les pages marquées ;
- les tuiles du tableau de bord, sur téléphone et tablette.

Le cadre est posé par `base.html` lui-même, sans qu'aucun gabarit
`admin_*.html` ait à le demander (arbitrage de Simon, 2026-12-04) : il
apparaît quand un administrateur OU LE BUREAU est connecté ET que la page
appartient à une entrée d'ici. Une page partagée avec les bénévoles
(`/programme/gestion`, `/planning/admin`, `/tombola/gestion`) ne le prend donc
que pour eux.

NIVEAUX (lot bureau-2)
----------------------
Chaque entrée dit si elle est ouverte au bureau (`bureau=True`) ; par défaut,
non : refus par défaut, comme les gardes. Le bureau ne voit que ses entrées,
et un groupe sans entrée ne s'affiche pas. Le marquage suit les gardes, il ne
les remplace pas : `tests/test_acces_bureau.py` vérifie que chaque entrée
`bureau=True` mène à une route de `OUVERTES_AU_BUREAU`, et chaque entrée
administrateur seul à une route qui n'y est pas.

RÈGLES
------
- **L'administration n'est pas filtrée par `module_visible`** : le bureau
  prépare un module avant de l'ouvrir (rendez-vous, tombola…). Toutes les
  entrées sont montrées, quel que soit l'état des modules. Seul le lien vers
  le site de formation a une condition (celle d'avant ce lot).
- **Aucune lecture en base** : libellés fixes, aucun compteur. Le niveau se
  lit par `admin_auth.bureau_ou_admin` : la session admin est en mémoire, la
  session bureau est lue UNE fois par requête et mémorisée sur
  `request.state` par `bureau_connecte` — la garde de la page l'a déjà lue,
  le cadre ne coûte donc aucune requête de plus. Le nombre de
  signalements ouverts ne figure que dans « À traiter », sur le tableau de
  bord (arbitrage du lot admin-1 : un compteur ici coûterait une requête sur
  CHAQUE page d'administration, motif déjà retenu au lot menu-1 pour le
  menu des bénévoles).
- **Rien de personnel** : aucune donnée saisie n'entre dans le cadre.
- **Page courante** : règle de `menu._page_courante`, réutilisée telle
  quelle (le plus long début d'adresse, avec les débuts `aussi`). Le tableau
  de bord (`/admin`) est le début le plus court de toutes les adresses
  `/admin/…` : une page d'administration qu'aucune entrée ne revendique (la
  confirmation de la clôture, par exemple) se rattache à lui.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from starlette.requests import Request

from app import admin_auth
from app.menu import _page_courante


@dataclass(frozen=True)
class EntreeAdmin:
    """Une entrée de l'administration, décrite une fois pour tous les rendus."""

    libelle: str
    icone: str              # émoji décoratif, rendu `aria-hidden`
    url: str
    # Page d'ordinateur (arbitrage 5 de la série) : lisible au téléphone, mais
    # « fortement conseillée sur ordinateur ». Marque 💻 sur la tuile, bandeau
    # d'information en tête de la page sur téléphone. On prévient, on ne
    # bloque rien.
    ordinateur: bool = False
    # Autres débuts d'adresse qui appartiennent à cette entrée (fiches,
    # sous-pages) : `/admin/jeu/KINGDOMINO` relève de « Rechercher un jeu ».
    aussi: tuple[str, ...] = field(default_factory=tuple)
    # Lien qui sort du site (ouvert dans un nouvel onglet). Jamais page courante.
    externe: bool = False
    # Seule condition connue : "formation" (lien vers le site de formation,
    # absent EN mode formation et quand aucune adresse n'est réglée). Son
    # adresse n'est pas écrite ici : elle est transmise à `cadre_admin`.
    condition: str | None = None
    # Ouverte au bureau (lot bureau-2). Faux par défaut : une entrée ajoutée
    # demain reste à l'administrateur tant qu'on ne l'y ouvre pas.
    bureau: bool = False


ACCUEIL = EntreeAdmin("Tableau de bord", "🏠", "/admin")

ENTREES: dict[str, EntreeAdmin] = {
    # --- Jeux et boîtes -----------------------------------------------------
    "jeux": EntreeAdmin("Rechercher un jeu", "🔎", "/admin/jeux", aussi=("/admin/jeu/",), bureau=True),
    "jeu_nouveau": EntreeAdmin("Créer un jeu", "➕", "/admin/jeu-nouveau", bureau=True),
    "etiquettes": EntreeAdmin("Étiquettes", "🖨️", "/admin/etiquettes", ordinateur=True, bureau=True,
                              aussi=("/admin/etiquette/",)),
    "rangement": EntreeAdmin("Rangement", "🗄️", "/admin/rangement", bureau=True),
    # Pas de compteur « (3) » : voir l'en-tête du module.
    "carnet": EntreeAdmin("Carnet de maintenance", "⚠️", "/admin/signalements", bureau=True),
    "categories": EntreeAdmin("Catégories de signalement", "🏷️", "/admin/categories-signalement", bureau=True),
    "demandes": EntreeAdmin("Jeux demandés", "🙋", "/admin/jeux-demandes", bureau=True),
    # --- L'événement --------------------------------------------------------
    "evenement": EntreeAdmin("Nom, date, éditions", "📅", "/admin/evenement", bureau=True),
    # Page partagée avec les bénévoles : le cadre n'y apparaît que pour
    # l'administrateur (base.html).
    "programme": EntreeAdmin("Programme et tournois", "🗓️", "/programme/gestion", bureau=True),
    "importer": EntreeAdmin("Importer le programme", "📥", "/admin/creneaux/importer",
                            ordinateur=True, bureau=True, aussi=("/admin/creneaux/",)),
    "types": EntreeAdmin("Types de séance", "🎪", "/admin/programme-types", bureau=True),
    "publics": EntreeAdmin("Publics", "👪", "/admin/programme-publics", bureau=True),
    "lieux": EntreeAdmin("Lieux et tables", "📍", "/admin/programme-lieux", bureau=True),
    "ecran": EntreeAdmin("Écran de salle", "📺", "/admin/ecran-salle", bureau=True),
    # Page bénévole (jeton), sous la garde du module : module désactivé, elle
    # répond « Module indisponible », qui mène l'administrateur à
    # « Fonctionnalités » (lot admin-14). La page publique `/tombola` n'en
    # relève pas (règle du plus long début : `/tombola` ≠ `/tombola/gestion`).
    "tombola": EntreeAdmin("Tombola", "🎟️", "/tombola/gestion", bureau=True),
    "planning": EntreeAdmin("Planning bénévole", "👥", "/planning/admin", bureau=True),
    # --- Hors événement -----------------------------------------------------
    # Toujours proposé au bureau, même module désactivé : il prépare avant
    # d'ouvrir la page.
    # Deux entrées (lot agenda-4, arbitrage 3 de la série agenda) : CONSULTER
    # à l'adresse d'avant (liens « ← », favoris, retour du compteur ; la
    # fiche d'un rendez-vous daté en relève), et CRÉER, avec ce qui ne sert
    # qu'à créer : réguliers, ajout d'un ponctuel, lieux.
    "rdv": EntreeAdmin("Calendrier des rendez-vous", "📆", "/admin/rendez-vous", bureau=True),
    "rdv_creer": EntreeAdmin("Créer des rendez-vous", "✏️", "/admin/rendez-vous/creer",
                             bureau=True, aussi=("/admin/rendez-vous/reguliers/",
                                    "/admin/rendez-vous/nouveau",
                                    "/admin/rendez-vous/lieux")),
    "valises": EntreeAdmin("Valises", "🧳", "/admin/rendez-vous/valises", bureau=True),
    # Le kit de publication du mois (lot soirees-5) : il n'était atteint que
    # par un lien en bas du calendrier et de la fiche d'un rendez-vous.
    "publier": EntreeAdmin("Programme du mois", "📣", "/admin/rendez-vous/publier", bureau=True),
    "bilan": EntreeAdmin("Bilan des rendez-vous", "📈", "/admin/rendez-vous/bilan",
                         ordinateur=True, bureau=True),
    # --- Accès et sécurité --------------------------------------------------
    "jeton": EntreeAdmin("Accès bénévole", "🔗", "/admin/jeton", bureau=True),
    "motdepasse": EntreeAdmin("Mot de passe", "🔑", "/admin/motdepasse"),
    "journal": EntreeAdmin("Journal d'activité", "📜", "/admin/journal"),
    "supervision": EntreeAdmin("Supervision", "🩺", "/admin/supervision"),
    # --- Données ------------------------------------------------------------
    "donnees": EntreeAdmin("Catalogue et sauvegardes", "🗄️", "/admin/donnees",
                           ordinateur=True, aussi=("/admin/sauvegarde/",)),
    "palmares": EntreeAdmin("Gagnants des tournois", "🏆", "/admin/palmares", bureau=True),
    "interne": EntreeAdmin("Responsables et consignes", "📝", "/admin/organisation-interne", bureau=True),
    # --- Réglages -----------------------------------------------------------
    "identite": EntreeAdmin("Identité", "🎨", "/admin/identite"),
    "fonctionnalites": EntreeAdmin("Fonctionnalités", "🔧", "/admin/fonctionnalites"),
    "aide": EntreeAdmin("Aide", "❓", "/admin/aide", bureau=True),
    "formation": EntreeAdmin("Site de formation", "🎓", "",
                             externe=True, condition="formation", bureau=True),
}

# Groupes par thème, validés sur maquette par Simon le 2026-12-04
# (interne/maquettes/admin/gen.py).
GROUPES: list[tuple[str, list[str]]] = [
    ("Jeux et boîtes", ["jeux", "jeu_nouveau", "etiquettes", "rangement",
                        "carnet", "categories", "demandes"]),
    ("L'événement", ["evenement", "programme", "importer", "types", "publics",
                     "lieux", "ecran", "tombola", "planning"]),
    ("Hors événement", ["rdv", "rdv_creer", "valises", "publier", "bilan"]),
    ("Accès et sécurité", ["jeton", "motdepasse", "journal", "supervision"]),
    ("Données", ["donnees", "palmares", "interne"]),
    ("Réglages", ["identite", "fonctionnalites", "aide", "formation"]),
]


@dataclass
class CadreAdmin:
    """Ce que les rendus du cadre parcourent, pour cette requête."""

    groupes: list[tuple[str, list[tuple[str, EntreeAdmin]]]]
    courante: str                       # clé de l'entrée courante, "accueil" compris
    groupe: str | None                  # titre du groupe de la page (None : tableau de bord)

    @property
    def accueil(self) -> EntreeAdmin:
        return ACCUEIL

    @property
    def entree(self) -> EntreeAdmin:
        return ACCUEIL if self.courante == "accueil" else ENTREES[self.courante]

    @property
    def ordinateur(self) -> bool:
        return self.entree.ordinateur


def entree_de(chemin: str) -> str | None:
    """
    Clé de l'entrée d'administration à laquelle appartient `chemin`
    ("accueil" pour le tableau de bord), ou None hors administration.
    Sans requête : sert aussi aux tests.
    """
    candidates = [("accueil", ACCUEIL)] + [
        (cle, e) for cle, e in ENTREES.items() if not e.externe]
    return _page_courante(chemin, candidates)


def cadre_admin(request: Request, formation_url: str | None = None) -> CadreAdmin | None:
    """
    Le cadre de cette page, ou None : ni administrateur ni bureau connecté,
    ou page qui n'appartient à aucune entrée. Calculé une seule fois par
    requête (mémorisé sur `request.state`). Le bureau ne reçoit que les
    entrées `bureau=True`, et un groupe vide est omis. Aucune lecture en base
    de plus : voir « Aucune lecture en base » en tête du module.

    `formation_url` : l'adresse du site de formation, déjà filtrée par
    l'appelant (None en mode formation ou sans adresse réglée). C'est
    `app/templating.py` qui la lit dans les mêmes variables globales que le
    reste des gabarits, et la transmet.
    """
    if hasattr(request.state, "_cadre_admin"):
        return request.state._cadre_admin
    cadre = None
    if admin_auth.bureau_ou_admin(request):
        admin = admin_auth.admin_connecte(request)
        courante = entree_de(request.url.path)
        if courante is not None:
            groupes = []
            groupe = None
            for titre, cles in GROUPES:
                entrees = []
                for c in cles:
                    e = ENTREES[c]
                    if not (admin or e.bureau):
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
            cadre = CadreAdmin(groupes, courante, groupe)
    request.state._cadre_admin = cadre
    return cadre
