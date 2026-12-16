"""
Peuplement de données de démonstration pour le MODE FORMATION.

Voir `docs/mode-formation.md` pour le principe général : une SECONDE INSTANCE
de l'application (mêmes code, même dépôt), avec ses propres bases SQLite
jetables, exposée sur un sous-domaine séparé (ex. formation.<domaine>) ou, en
local, sur un second port (voir `lancer.py --formation`).

DIFFÉRENCE AVEC `app/planning/demo.py`
---------------------------------------
La démo du planning AJOUTE un événement de démonstration sans toucher à
l'existant. Ce script-ci est au contraire volontairement IDEMPOTENT AU SENS
FORT : il VIDE d'abord les données déjà présentes des bases ciblées puis
repeuple — pratique pour repartir d'un état propre entre deux sessions de
formation. Relancer le script produit toujours le même TYPE d'état final (les
noms de jeux et l'ordre des tirages aléatoires peuvent varier d'une passe à
l'autre, cf. ci-dessous).

DONNÉES CRÉÉES (trois bases de l'instance courante)
---------------------------------------------------
- PRÊT : le catalogue, selon ce qui est disponible (voir « CATALOGUE » plus
  bas) — soit une COPIE du vrai catalogue importée depuis un CSV, soit ~60 jeux
  fictifs dont les noms sont tirés au hasard du vrai catalogue. Des noms réels
  rendent la formation plus parlante qu'une suite « Jeu d'essai n°… » ;
  l'isolation reste assurée par la base jetable et le bandeau « SITE DE
  FORMATION », pas par le libellé des jeux.
  Les prêts sont DATÉS pour simuler un événement en cours depuis plusieurs
  heures : quelques dizaines de prêts terminés aux durées variées (~15 min à
  ~2 h) répartis dans le temps, plus une douzaine de prêts encore en cours — de
  quoi peupler des statistiques crédibles (palmarès, comptoir heure par heure, durée
  moyenne, jeux actuellement sortis) pour une démonstration au bureau.
- TOURNOIS : plusieurs tournois d'exemple couvrant les états et les modes de
  scoring (brouillon, annoncé, annulé, inscriptions ouvertes, par équipes, high score en cours,
  ronde suisse en cours, élimination directe, tournoi terminé avec classement).
  Leur intitulé est le NOM DU JEU seul, comme le propose le formulaire : ni le
  mot « Tournoi », ni l'état, ni le mode de scoring — l'écran les affiche déjà.
  Un seul porte un titre spécifique, pour illustrer le champ facultatif.
- PROGRAMME DU WEEK-END (même base que les tournois) : quatre éléments couvrant
  ce qu'un bénévole doit savoir reconnaître — un publié qui commence dans
  quelques minutes (il apparaît donc tout de suite sur l'accueil ET dans la
  colonne « Animations » de l'écran de salle), un publié plus tard dans la
  journée (frise), un brouillon (invisible du public) et un annulé dans sa
  fenêtre d'affichage (rendu barré en salle).
- PLANNING BÉNÉVOLE : un planning prérempli complet (postes, créneaux, ~28
  bénévoles fictifs, préremplissage) réutilisant la démo du planning, plus un
  jumeau resté « collecte ouverte ».

CATALOGUE : POURQUOI ON PEUT VOULOIR LES VRAIS IDENTIFIANTS
------------------------------------------------------------
Les QR imprimés collés sur les boîtes encodent `<domaine>/jeu/<id_exemplaire>`.
Le scanner embarqué (`static/js/scanner.js`) n'extrait que l'`id_exemplaire` de
l'URL, sans regarder le domaine : un QR imprimé pour la PRODUCTION scanné
depuis `/scanner` du site de formation ouvre donc `/pret/<id>` DE L'INSTANCE DE
FORMATION. Encore faut-il que cet identifiant existe dans sa base — sinon
l'écran affiche « boîte inconnue » (constaté lors de la première session de
formation en conditions réelles : les bénévoles avaient les vraies boîtes en
main et aucune ne s'ouvrait).

D'où `FORMATION_CATALOGUE_CSV` : si cette variable pointe vers un export CSV du
catalogue (celui que produit `/admin/donnees` de la production, dont la colonne
« Code jeu » porte l'`id_exemplaire`), ce script importe ce fichier au lieu de
fabriquer des jeux fictifs. Le site de formation connaît alors exactement les
mêmes boîtes que la production, et les étiquettes déjà imprimées fonctionnent.

C'est un INSTANTANÉ, pas une liaison : un fichier déposé à la main, rafraîchi
quand le bureau le décide. Les deux instances n'échangent rien à l'exécution.
Variable absente, vide ou pointant vers un fichier introuvable : repli
silencieux (un avertissement dans les journaux) sur le catalogue fictif — un
site de formation ne doit jamais refuser de démarrer pour cette raison.

⚠️ Ce que cet import NE corrige PAS : un bénévole qui scanne avec l'APPAREIL
PHOTO NATIF de son téléphone (repli documenté dans `/aide`) ouvre l'URL inscrite
dans le QR, donc le site de PRODUCTION. Aucun réglage côté formation ne peut
l'intercepter. Voir `docs/mode-formation.md`.

SÉCURITÉ — À LIRE AVANT DE LANCER CE SCRIPT
--------------------------------------------
Ce script écrit dans les bases pointées par les variables d'environnement
courantes (`DATABASE_PATH`, `TOURNOI_DATABASE_PATH`, `PLANNING_DATABASE_PATH`),
et COMMENCE PAR TOUT SUPPRIMER dans ces bases. Il n'y a AUCUNE garde technique
ici : la protection vient entièrement de l'isolation de l'instance de formation
(ses propres bases jetables, jamais celles de production) — ne JAMAIS lancer ce
script en pointant vers les bases de production.

Le CSV de `FORMATION_CATALOGUE_CSV` est lu, jamais écrit. La LECTURE du vrai
catalogue (pour en tirer des noms de jeux, quand aucun CSV n'est fourni) se fait
elle aussi en lecture seule, sur la base pointée par `FORMATION_SOURCE_DB` si
définie, sinon sur le chemin de production par défaut (`data/pret-jeux.db`).
Elle ne modifie jamais cette base ; en cas d'échec, on retombe sur une liste de
noms intégrée.

USAGE
-----
    python -m app.formation
"""

from __future__ import annotations

import logging
import os
import random
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import db as pret_db
from app import jeux_demandes, services, tombola, vignettes
from app.planning import db as planning_db
from app.planning import demo as planning_demo
from app.planning import services as planning_services
from app.services import FUSEAU_LOCAL, local_vers_utc_iso, slug_titre
from app.tournoi import db as tournoi_db
from app.tournoi import gagnant, interne, programme
from app.tournoi import services as tournoi_services
from app.tournoi.creneaux import vider_le_journal_d_ecriture

# Journal du serveur (pas le journal d'activité de l'application, qui n'a rien
# à voir) : même logger que les autres avertissements de démarrage, pour qu'un
# repli sur le catalogue fictif se retrouve dans `journalctl -u ludotex-formation`
# au lieu de passer inaperçu.
_LOG = logging.getLogger("uvicorn.error")

# Catalogue de formation volontairement fourni, pour que les STATISTIQUES
# ressemblent à un vrai événement en cours (démo crédible pour le bureau).
NB_JEUX = 60
# Prêts EN COURS (exemplaires actuellement sortis, pochette attribuée).
NB_PRETS_EN_COURS = 12
# Simule un événement démarré il y a plusieurs heures.
DUREE_EVENEMENT_H = 5
# Durées de prêt (minutes) parcourues en boucle : un panachage réaliste allant
# du prêt éclair (~15-20 min) à la longue partie (~2 h), en passant par ~1 h.
_DUREES_PRET_MIN = [17, 20, 30, 45, 60, 60, 75, 90, 105, 120]
# Nombre d'exemplaires (parmi les prêts terminés) prêtés DEUX fois, pour un
# palmarès plus contrasté (certains titres ressortent nettement).
NB_TITRES_DOUBLE_PRET = 12

# Pseudos fictifs pour les inscriptions de tournoi (assez pour le plus gros).
_PSEUDOS = [
    "Alice", "Bruno", "Camille", "David", "Élodie", "Farid", "Gaëlle", "Hugo",
    "Inès", "Jules", "Karim", "Léa",
]

# Équipes fictives (nom d'équipe + membres) pour le tournoi par équipes.
_EQUIPES = [
    ("Les Renards", ["Alice", "Bruno"]),
    ("Les Hiboux", ["Camille", "David"]),
    ("Les Loutres", ["Élodie", "Farid"]),
    ("Les Blaireaux", ["Gaëlle", "Hugo"]),
]

# Liste de SECOURS : jeux de société connus, utilisée si le vrai catalogue
# n'est pas accessible (ex. sur le VPS de formation sans accès au catalogue de
# prod). Uniquement des titres génériques et bien réels.
_NOMS_SECOURS = [
    "Catan", "Carcassonne", "Dixit", "Les Aventuriers du Rail", "7 Wonders",
    "Pandemic", "Azul", "Splendor", "Ticket to Ride", "Cluedo", "Monopoly",
    "Risk", "Time's Up", "Dobble", "Uno", "Jungle Speed", "Concept",
    "Codenames", "Blokus", "Qwirkle", "Kingdomino", "Takenoko", "Patchwork",
    "Small World", "Terraforming Mars", "Wingspan", "Everdell", "Skull King",
    "Loup-Garou", "Perudo", "Abalone", "Puissance 4", "Les Colons",
    "Mysterium", "6 qui prend", "Love Letter", "Gloomhaven", "Scythe",
    "Root", "Brass", "7 Wonders Duel", "Agricola", "Caverna", "Puerto Rico",
    "Stone Age", "Les Loups-Garous de Thiercelieux", "Dominion", "Hanabi",
    "The Crew", "Cascadia", "It's a Wonderful World", "Kingdom Builder",
    "Bohnanza", "Citadelles", "Les Bâtisseurs", "Sushi Go", "Karuba",
    "Machi Koro", "Coup", "The Mind", "Onitama", "Santorini", "Tsuro",
    "Draftosaurus", "Trekking", "Cartographers", "Res Arcana", "Barrage",
    "Ark Nova", "Le Roi des Nains", "Nidavellir", "Marrakech", "Sagrada",
]


# ---------------------------------------------------------------------------
# Catalogue importé (CSV) — voir « CATALOGUE » en tête de module
# ---------------------------------------------------------------------------
def _chemin_catalogue_csv() -> Path | None:
    """
    Chemin du CSV de catalogue à importer, ou None s'il n'y en a pas.

    JAMAIS BLOQUANT : variable absente ou vide -> None sans un mot (cas
    nominal d'une instance de formation qui se contente de jeux fictifs) ;
    variable renseignée mais fichier introuvable -> avertissement dans les
    journaux du serveur PUIS None. Le second cas est une erreur de
    configuration du bureau (fichier pas encore déposé, chemin mal recopié) :
    il ne doit pas empêcher la formation d'avoir lieu, mais il ne doit pas non
    plus être silencieux — sans cet avertissement, le seul symptôme serait un
    catalogue de 60 jeux fictifs là où on en attendait 700.
    """
    brut = (os.getenv("FORMATION_CATALOGUE_CSV") or "").strip()
    if not brut:
        return None
    chemin = Path(brut)
    if not chemin.is_file():
        _LOG.warning(
            "FORMATION_CATALOGUE_CSV pointe vers un fichier introuvable (%s) : "
            "repli sur le catalogue fictif. Les QR imprimés de la production "
            "n'ouvriront donc rien sur ce site de formation.", chemin,
        )
        return None
    return chemin


def _importer_catalogue_csv(chemin: Path) -> int:
    """
    Importe le CSV de catalogue dans la base de PRÊT de l'instance courante.

    Réutilise `scripts.import_csv.importer` — le MÊME code que l'import du
    catalogue en administration (`/admin/donnees`), donc les mêmes tolérances
    (colonnes optionnelles, séparateur, lignes ignorées) et surtout la même
    clé : la colonne « Code jeu » devient l'`id_exemplaire`. C'est précisément
    ce qui fait que les QR déjà imprimés fonctionnent ici.

    Import DIFFÉRÉ (dans la fonction) : `app.formation` ne dépend de `scripts`
    que dans ce cas de figure, et ce module est importé par `routes/admin.py`
    à chaque démarrage.

    Returns:
        Le nombre d'exemplaires importés (0 si le fichier est illisible —
        jamais d'exception propagée : le peuplement retombe alors sur le
        catalogue fictif plutôt que de laisser une base vide).
    """
    from scripts.import_csv import importer

    try:
        rapport = importer(chemin)
    # `SystemExit` est volontairement dans la liste : `construire_donnees` le
    # LÈVE quand les colonnes clés (« Code jeu » / « Nom jeu ») manquent —
    # comportement adapté à un script en ligne de commande, mais qui, non
    # rattrapé ici, interromprait le peuplement et rendrait 500 sur le bouton
    # « Réinitialiser les données de formation ». Il n'hérite pas d'`Exception`.
    except (Exception, SystemExit) as exc:  # CSV illisible, colonnes absentes…
        _LOG.warning(
            "Catalogue de formation : échec de l'import de %s (%s) : repli sur "
            "le catalogue fictif.", chemin, exc,
        )
        return 0
    return int(rapport.get("exemplaires") or 0)


# ---------------------------------------------------------------------------
# Noms de jeux tirés du vrai catalogue
# ---------------------------------------------------------------------------
def _chemin_catalogue_source() -> Path:
    """
    Chemin de la base de PRÊT à lire pour en tirer des noms de jeux réels.

    `FORMATION_SOURCE_DB` (si définie) prime — utile pour pointer explicitement
    vers le catalogue de production. Sinon on retombe sur le chemin de prod par
    défaut (`data/pret-jeux.db`), ce qui suffit en local (un seul dépôt).
    IMPORTANT : on n'utilise PAS `get_database_path()`, qui renverrait la base
    de formation elle-même (celle qu'on est en train de vider).
    """
    return Path(os.getenv("FORMATION_SOURCE_DB") or pret_db.DEFAULT_DATABASE_PATH)


def _lire_noms_catalogue_source() -> list[str]:
    """Noms de titres du vrai catalogue (lecture seule). [] si indisponible."""
    chemin = _chemin_catalogue_source()
    if not chemin.exists():
        return []
    try:
        conn = sqlite3.connect(f"file:{chemin}?mode=ro", uri=True)
        try:
            lignes = conn.execute("SELECT nom FROM titres").fetchall()
        finally:
            conn.close()
        return [ligne[0] for ligne in lignes if ligne and ligne[0]]
    except sqlite3.Error:
        # Base absente, illisible ou schéma inattendu : on retombe sur le repli.
        return []


def noms_jeux_formation(n: int) -> list[str]:
    """
    `n` noms de jeux DISTINCTS (par slug) pour peupler la base de formation.

    Tirés au hasard du vrai catalogue quand il est accessible, complétés au
    besoin par la liste de secours, puis — cas extrême — par des libellés
    numérotés. Toujours exactement `n` noms, tous distincts au sens du
    `reference_titre` (slug), pour ne jamais fusionner deux titres à l'import.
    """
    candidats = _lire_noms_catalogue_source()
    random.shuffle(candidats)
    secours = list(_NOMS_SECOURS)
    random.shuffle(secours)
    candidats += secours

    choisis: list[str] = []
    slugs_vus: set[str] = set()
    for nom in candidats:
        s = slug_titre(nom)
        if s and s not in slugs_vus:
            slugs_vus.add(s)
            choisis.append(nom)
            if len(choisis) >= n:
                return choisis

    # Dernier recours : compléter avec des libellés numérotés distincts.
    i = 1
    while len(choisis) < n:
        nom = f"Jeu d'essai n°{i}"
        i += 1
        s = slug_titre(nom)
        if s not in slugs_vus:
            slugs_vus.add(s)
            choisis.append(nom)
    return choisis


def _noms_en_base(conn: sqlite3.Connection, n: int) -> list[str]:
    """
    `n` noms de titres (au plus) tirés au hasard du catalogue DÉJÀ peuplé de
    l'instance courante — ce qui rend les tournois et le programme cohérents
    avec le catalogue, qu'il soit importé ou fictif.

    Repli sur `noms_jeux_formation` si le catalogue est vide ou anormalement
    court : `peupler_tournoi` a besoin de 7 noms DISTINCTS, sans quoi deux
    tournois deviendraient indiscernables une fois affichés.
    """
    noms = [
        ligne[0] for ligne in
        conn.execute("SELECT nom FROM titres").fetchall()
        if ligne[0]
    ]
    if len(noms) < 7:
        return noms_jeux_formation(n)
    return random.sample(noms, min(len(noms), n))


def _date_locale_dans(minutes: int) -> str | None:
    """Horodatage UTC ISO correspondant à « maintenant + `minutes` » (heure locale)."""
    dt = datetime.now(FUSEAU_LOCAL) + timedelta(minutes=minutes)
    return local_vers_utc_iso(dt.strftime("%Y-%m-%dT%H:%M"))


# ---------------------------------------------------------------------------
# Base de PRÊT
# ---------------------------------------------------------------------------
def _vider_base_pret(conn: sqlite3.Connection) -> None:
    """
    Supprime toutes les lignes des tables du catalogue et des prêts de la base
    de prêt (schéma conservé). `fiches_bgg` en fait partie : une instance de
    formation n'a pas de jeton BGG et n'en remplit aucune, mais une copie
    venue d'ailleurs n'a rien à faire dans un catalogue jetable. Les copies
    d'images de boîte (`app/vignettes.py`) partent avec elle.

    Ordre des clés étrangères (`PRAGMA foreign_keys` est actif).
    `titres_categories` n'est pas dans la liste : sa clé vers `titres` est en
    ON DELETE CASCADE (`models.SCHEMA_CATEGORIES_JEU`), vider `titres` la vide.
    `categories_jeu` vient APRÈS : sa propre clé est sans cascade, une
    catégorie encore portée ne se supprime pas.

    `signalements` vient AVANT `exemplaires` : sa clé vers l'exemplaire est
    sans cascade. Oubliée, un seul signalement posé pendant une formation
    faisait échouer toute réinitialisation (`FOREIGN KEY constraint failed`).
    Les catégories de signalement, elles, sont gardées : ce sont des réglages
    du bureau, pas des données de démonstration.

    Les éditions de l'événement (`editions_evenement`, lot bilan-3) sont
    gardées aussi, comme `parametres` : ce sont des périodes datées par le
    bureau, pas des données de démonstration, et la base de formation
    n'en a que si quelqu'un les y a saisies. Les vider effacerait un réglage
    pour rien : une édition ne porte aucun prêt.

    Les rendez-vous hors événement (série soirees : `lieux_rendez_vous`,
    `rendez_vous_reguliers`, `rendez_vous`) sont gardés pour le même motif :
    des réglages du bureau, sans donnée personnelle ni prêt. Et `lieux_rendez_vous`
    renvoie à `emplacements_rangement`, que cette fonction ne vide pas non plus.
    Leur FRÉQUENTATION (série soirees, lot 2 : `presents`, `premieres_venues`),
    elle, n'est pas un réglage mais ce qu'on a compté pendant l'exercice : elle
    revient à « pas encore compté » (NULL), les rendez-vous restent.
    Leurs JEUX JOUÉS (lot 3, `rendez_vous_jeux_joues`) suivent la même règle :
    des données, vidées — et AVANT `exemplaires`, vers qui leur clé est sans
    cascade. Les emplacements ajoutés à un rendez-vous sont un réglage du
    bureau : gardés, comme les rendez-vous.
    Les SORTIES DE VALISE (lot 4 : `sorties_valise`, leur contenu figé et
    leurs rendez-vous couverts) sont des données aussi, vidées — AVANT
    `signalements` et `exemplaires`, vers qui le contenu pointe sans cascade.
    """
    for table in ("prets", "pochettes", "sorties_valise_contenu",
                  "sorties_valise_rendez_vous", "sorties_valise",
                  "signalements", "rendez_vous_jeux_joues",
                  "exemplaires", "titres",
                  "categories_jeu", "fiches_bgg"):
        conn.execute(f"DELETE FROM {table}")
    # La tombola (série tombola) : ses trois tables, dans l'ordre de leurs
    # clés étrangères (numéros, tirages, éditions — un seul domicile pour cet
    # ordre, `tombola.vider`), et le plus grand numéro vendu retenu. Aucun
    # texte libre : pas de `secure_delete` à poser.
    tombola.vider(conn)
    conn.execute("UPDATE rendez_vous SET presents = NULL, premieres_venues = NULL "
                 "WHERE presents IS NOT NULL OR premieres_venues IS NOT NULL")
    conn.commit()
    # Les copies d'images de boîte suivent `fiches_bgg` (série « images ») :
    # le dossier est celui de CETTE instance, à côté de sa base.
    vignettes.vider()


def _creer_jeux_fictifs(conn: sqlite3.Connection, noms: list[str]) -> list[str]:
    """Crée `NB_JEUX` fiches fictives (ids auto-générés) ; renvoie leurs ids."""
    ids = []
    for nom in noms[:NB_JEUX]:
        resultat = services.creer_jeu(
            conn, nom,
            type_jeu="Jeu", categorie="Formation",
            nb_joueurs_min=2, nb_joueurs_max=6, duree_min=30, age_min=8,
            descriptif=("Fiche FICTIVE créée par le mode formation — sans "
                        "rapport avec le vrai exemplaire du même nom."),
        )
        ids.append(resultat["id_exemplaire"])
    return ids


def peupler_pret(conn: sqlite3.Connection, noms: list[str] | None = None) -> dict:
    """
    Vide puis repeuple la base de PRÊT avec un catalogue et quelques prêts
    (en cours et terminés).

    DEUX SOURCES DE CATALOGUE, dans cet ordre :
      1. le CSV de `FORMATION_CATALOGUE_CSV` s'il est exploitable — copie du
         vrai catalogue, VRAIS `id_exemplaire`, donc les QR déjà imprimés
         ouvrent bien la boîte attendue sur cette instance (voir « CATALOGUE »
         en tête de module) ;
      2. sinon `NB_JEUX` fiches fictives aux ids auto-générés (comportement
         historique, strictement inchangé).
    Le CSV PRIME sur l'argument `noms`, qui ne sert plus qu'au repli.

    Args:
        noms: liste de noms de jeux à utiliser pour le repli fictif (au moins
            `NB_JEUX`). Si None, elle est tirée par `noms_jeux_formation`.

    Returns:
        Résumé {"jeux": n, "prets_en_cours": n, "prets_termines": n,
        "catalogue": "csv"|"fictif"} — `catalogue` dit d'où viennent les jeux,
        pour que la ligne de commande et le message d'administration puissent
        l'annoncer plutôt que de laisser deviner.
    """
    _vider_base_pret(conn)

    ids_exemplaires: list[str] = []
    source = "fictif"

    if (chemin_csv := _chemin_catalogue_csv()) is not None:
        # L'import ouvre sa PROPRE connexion (même base : celle de l'instance
        # courante). Sans risque de verrou : `_vider_base_pret` vient de
        # committer, `conn` n'a donc aucune transaction ouverte, et la lecture
        # ci-dessous verra les lignes committées par l'import.
        if _importer_catalogue_csv(chemin_csv):
            ids_exemplaires = [
                ligne[0] for ligne in
                conn.execute("SELECT id_exemplaire FROM exemplaires").fetchall()
            ]
            source = "csv"

    if not ids_exemplaires:
        if noms is None:
            noms = noms_jeux_formation(NB_JEUX)
        ids_exemplaires = _creer_jeux_fictifs(conn, noms)

    # Les prêts fictifs ne portent que sur un ÉCHANTILLON du catalogue (au plus
    # `NB_JEUX` boîtes) : avec le vrai catalogue (~700 boîtes), en prêter une
    # par ligne donnerait des statistiques absurdes (700 prêts en 5 h). Les
    # chiffres de démonstration restent ainsi les mêmes quelle que soit la
    # source du catalogue.
    ids_prets = random.sample(ids_exemplaires, min(len(ids_exemplaires), NB_JEUX))
    prets_en_cours, prets_termines = _peupler_prets_dates(conn, ids_prets)

    # Date de l'événement = AUJOURD'HUI. Sans ce réglage, la frise de la page
    # d'accueil et la page /programme restent VIDES quoi qu'on y saisisse
    # (c'est l'oubli le plus courant d'une édition à l'autre, cf. le wiki) :
    # sur un site de formation, ce serait un écran mort à expliquer plutôt
    # qu'un outil à découvrir. `parametres` n'est pas vidée par
    # `_vider_base_pret` — elle porte aussi le mot de passe admin.
    services.ecrire_parametre(
        conn, "evenement_date", datetime.now(FUSEAU_LOCAL).date().isoformat()
    )
    # Les annonces de l'écran de salle, elles, sont effacées : la
    # réinitialisation est la « clôture » du site de formation, et une annonce
    # tapée en mise en situation y restait en ligne indéfiniment (constat
    # RGPD-01). Toute la table `annonces_ecran` part ; `parametres` (mot de
    # passe admin, identité, jeton) est conservée.
    #
    # Ici et non dans `_vider_base_pret` : celle-ci vide le catalogue et les
    # prêts sans `secure_delete`, alors qu'effacer un texte libre se prouve
    # sur les octets — la règle a un seul domicile,
    # `services.effacer_toutes_les_annonces`, le même que la clôture. La
    # table n'a aucune clé étrangère : l'ordre des suppressions n'y joue pas.
    services.effacer_toutes_les_annonces(conn)
    # Les jeux demandés au comptoir (série comptoir, lot 11) partent aussi,
    # pour la même raison et de la même façon : un texte libre tapé en mise
    # en situation n'a rien à faire là, et son effacement se prouve sur les
    # octets (`jeux_demandes.purger`, sous `secure_delete`).
    jeux_demandes.purger(conn)

    return {
        "jeux": len(ids_exemplaires),
        "prets_en_cours": prets_en_cours,
        "prets_termines": prets_termines,
        "catalogue": source,
    }


def _iso_utc(dt: datetime) -> str:
    """Horodatage UTC ISO à la seconde (même format que `services.maintenant`)."""
    return dt.replace(microsecond=0).isoformat()


def _peupler_prets_dates(
    conn: sqlite3.Connection, ids_exemplaires: list[str]
) -> tuple[int, int]:
    """
    Insère des prêts DATÉS pour simuler un événement en cours depuis plusieurs
    heures : quelques dizaines de prêts terminés aux durées variées (~15 min à
    ~2 h) répartis sur la durée de l'événement, plus des prêts encore en cours.

    On écrit directement dans `prets`/`pochettes` (plutôt que `services.preter`,
    qui horodate « maintenant ») pour maîtriser les dates. Règles respectées :
    - un prêt terminé porte `date_retour` et `numero_pochette` NULL (effacé à la clôture, spécification §3.2) ;
    - un prêt en cours occupe une pochette (numéro attribué, `occupe = 1`).
    Les exemplaires « en cours » et « terminés » sont disjoints : aucun
    exemplaire n'est à la fois sorti et porteur d'un historique qui chevauche.

    Returns:
        (prêts en cours, prêts terminés) RÉELLEMENT créés — le premier vaut
        `NB_PRETS_EN_COURS` dès que le catalogue est assez grand, mais pas si
        on lui donne moins de boîtes que ça (petit CSV de test) : le résumé
        affiché à l'administration annoncerait alors un chiffre faux.
    """
    maintenant_utc = datetime.now(timezone.utc).replace(microsecond=0)
    debut_evenement = maintenant_utc - timedelta(hours=DUREE_EVENEMENT_H)

    # --- Prêts EN COURS : les premiers exemplaires, sortis dans les 2 dernières
    #     heures, chacun sur sa pochette. ---
    en_cours = ids_exemplaires[:NB_PRETS_EN_COURS]
    for numero, id_ex in enumerate(en_cours, start=1):
        sortie = maintenant_utc - timedelta(minutes=random.randint(10, 120))
        conn.execute(
            "INSERT INTO pochettes (numero_pochette, occupe) VALUES (?, 1)",
            (numero,),
        )
        conn.execute(
            "INSERT INTO prets (id_exemplaire, numero_pochette, date_sortie, "
            "date_retour, motif) VALUES (?, ?, ?, NULL, 'pret')",
            (id_ex, numero, _iso_utc(sortie)),
        )

    # --- Prêts TERMINÉS : chaque exemplaire restant en a un ; les premiers en
    #     ont un second (plus tôt) pour un palmarès contrasté. ---
    restants = ids_exemplaires[NB_PRETS_EN_COURS:]
    a_prêter = list(restants) + restants[:NB_TITRES_DOUBLE_PRET]

    for k, id_ex in enumerate(a_prêter):
        duree = timedelta(minutes=_DUREES_PRET_MIN[k % len(_DUREES_PRET_MIN)])
        # Départ tiré au hasard dans une fenêtre telle que le retour tombe avant
        # « maintenant » (le prêt est bien terminé).
        dernier_depart = maintenant_utc - duree
        span = max(0.0, (dernier_depart - debut_evenement).total_seconds())
        sortie = debut_evenement + timedelta(seconds=random.random() * span)
        retour = sortie + duree
        conn.execute(
            "INSERT INTO prets (id_exemplaire, numero_pochette, date_sortie, "
            "date_retour, motif) VALUES (?, NULL, ?, ?, 'pret')",
            (id_ex, _iso_utc(sortie), _iso_utc(retour)),
        )

    conn.commit()
    return len(en_cours), len(a_prêter)


# ---------------------------------------------------------------------------
# Base des TOURNOIS
# ---------------------------------------------------------------------------
def _vider_base_tournoi(conn: sqlite3.Connection) -> None:
    """
    Supprime toutes les lignes des tables de la base des tournois, éléments de
    programme compris (ils vivent dans la même base).

    `types_programme` et `publics_programme` ne sont PAS vidées : ce sont des
    listes de configuration amorcées au démarrage (types et publics par
    défaut), pas des données d'exemple. Les vider ferait disparaître ce que le
    bureau aurait renommé pendant sa formation, et le peuplement ci-dessous se
    rattache de toute façon aux entrées existantes sans en créer.
    """
    # Tournois et programme vivent dans `creneaux` (série créneaux) ; leurs
    # liaisons partiraient par cascade, on les vide quand même en clair. Sous
    # `secure_delete`, comme toute suppression d'inscription : pendant une
    # formation, quelqu'un a pu taper un vrai pseudo.
    conn.execute("PRAGMA secure_delete = ON")
    for table in ("rencontres", "inscriptions", "creneaux_jeux", "creneaux_publics", "creneaux"):
        conn.execute(f"DELETE FROM {table}")
    conn.commit()
    vider_le_journal_d_ecriture(conn)


def _inscrire_plusieurs(conn: sqlite3.Connection, id_tournoi: int, n: int) -> int:
    """Inscrit `n` pseudos fictifs distincts ; renvoie le nombre inscrit."""
    for pseudo in _PSEUDOS[:n]:
        tournoi_services.inscrire(conn, id_tournoi, pseudo)
    return n


def _scores_high_score(conn: sqlite3.Connection, id_tournoi: int) -> None:
    """Attribue des scores décroissants aux inscrits (pour un classement lisible)."""
    inscrits = tournoi_services.lister_inscriptions(conn, id_tournoi)
    scores = {row["id_inscription"]: max(0, 100 - 15 * i)
              for i, row in enumerate(inscrits)}
    tournoi_services.enregistrer_scores_high_score(conn, id_tournoi, scores)


def _tournoi_lance(conn: sqlite3.Connection, jeu: str, n: int,
                   mode: str, nb_rondes: int | None = None,
                   titre: str | None = None) -> int:
    """
    Crée un tournoi, l'ouvre, inscrit `n` joueurs, puis le lance en `mode`.

    L'intitulé est le nom du jeu, sauf `titre` explicite : comme dans le
    formulaire, le titre spécifique ne sert qu'aux cas particuliers. Ni le mot
    « Tournoi » ni le mode de scoring n'apparaissent dans l'intitulé — la page
    les affiche déjà par ailleurs.
    """
    id_t = tournoi_services.creer_tournoi(
        conn, titre or jeu, jeu=jeu, age="tout public",
        nb_places=max(8, n), duree_min=60, date_heure=_date_locale_dans(0),
    )
    tournoi_services.changer_etat(conn, id_t, "inscriptions")
    _inscrire_plusieurs(conn, id_t, n)
    tournoi_services.lancer_tournoi(conn, id_t, mode, nb_rondes=nb_rondes)
    return id_t


# Prénoms FICTIFS des responsables d'exemple (lot creneaux-7), jamais un vrai bénévole.
FORMATION_RESPONSABLES = "Alex et Sam"


def peupler_tournoi(conn: sqlite3.Connection, noms: list[str] | None = None,
                    references: dict[str, str] | None = None) -> dict:
    """
    Vide puis repeuple la base des TOURNOIS avec plusieurs tournois d'exemple
    couvrant les différents états et modes de scoring.

    Args:
        noms: noms de jeux à réutiliser pour les intitulés (mêmes que le
            catalogue de formation). Si None, ils sont tirés à part.

    Returns:
        Résumé {"tournois": n, "inscrits": n}.
    """
    _vider_base_tournoi(conn)

    if noms is None:
        noms = noms_jeux_formation(NB_JEUX)
    jeux = random.sample(noms, min(len(noms), 10))
    # Dix jeux DISTINCTS : l'intitulé d'un tournoi étant désormais le nom du
    # jeu, deux tournois du même jeu seraient indiscernables dans la liste.
    for n in noms_jeux_formation(10):
        if len(jeux) >= 10:
            break
        if n not in jeux:
            jeux.append(n)

    def jeu(i: int) -> str:
        return jeux[i % len(jeux)]

    nb_tournois = 0
    total_inscrits = 0

    # 1. Brouillon (pas encore ouvert aux inscriptions).
    #    Comme dans le formulaire, l'intitulé est le NOM DU JEU seul : ni le mot
    #    « Tournoi » (on est dans la rubrique Tournois), ni l'état, ni le mode de
    #    scoring, tous déjà lisibles à l'écran.
    tournoi_services.creer_tournoi(
        conn, jeu(0), jeu=jeu(0),
        age="tout public", nb_places=8, duree_min=90,
    )
    nb_tournois += 1

    # 2. Inscriptions ouvertes, imminent (apparaît sur l'accueil et /live).
    id_t = tournoi_services.creer_tournoi(
        conn, jeu(1), jeu=jeu(1),
        age="10+", nb_places=8, duree_min=60, date_heure=_date_locale_dans(45),
    )
    tournoi_services.changer_etat(conn, id_t, "inscriptions")
    total_inscrits += _inscrire_plusieurs(conn, id_t, 5)
    # Organisation interne (lot creneaux-7) : des prénoms FICTIFS, pour montrer où ils se
    # lisent (gestion du tournoi, fiche) et ce que la purge efface.
    interne.ecrire(conn, id_t, responsables=FORMATION_RESPONSABLES,
                   consigne_interne="Feuilles de score dans la caisse bleue, sous le comptoir.")
    # Préparer la sortie des boîtes (lot creneaux-8) : quatre tables, le jeu du
    # catalogue lié. Il commence dans 45 minutes : le scanner le propose.
    conn.execute("UPDATE creneaux SET boites = 4 WHERE id_creneau = ?", (id_t,))
    conn.commit()
    if (references or {}).get(jeu(1)):
        programme.lier_jeu(conn, id_t, references[jeu(1)])
    nb_tournois += 1

    # 2 bis. Annoncé : visible du public, inscriptions pas ouvertes, deux inscrits
    #    reportés par un bénévole (liste papier) et masqués au public.
    id_t = tournoi_services.creer_tournoi(
        conn, jeu(7), jeu=jeu(7),
        age="tout public", nb_places=8, duree_min=60, date_heure=_date_locale_dans(240),
    )
    tournoi_services.changer_etat(conn, id_t, "annonce")
    for pseudo in _PSEUDOS[:2]:
        tournoi_services.ajouter_participant(conn, id_t, pseudo)
        total_inscrits += 1
    nb_tournois += 1

    # 2 ter. Annulé, deux inscrits gardés : lisible avec un bandeau, et à rétablir.
    id_t = tournoi_services.creer_tournoi(
        conn, jeu(8), jeu=jeu(8),
        age="tout public", nb_places=8, duree_min=60, date_heure=_date_locale_dans(100),
    )
    tournoi_services.changer_etat(conn, id_t, "annonce")
    for pseudo in _PSEUDOS[:2]:
        tournoi_services.ajouter_participant(conn, id_t, pseudo)
        total_inscrits += 1
    tournoi_services.annuler_tournoi(conn, id_t)
    nb_tournois += 1

    # 3. Par équipes, inscriptions ouvertes. Seul tournoi à porter un TITRE
    #    SPÉCIFIQUE, pour montrer le champ facultatif du formulaire (le jeu
    #    reste renseigné à part, et s'affiche donc sous l'intitulé).
    id_t = tournoi_services.creer_tournoi(
        conn, "Coupe des familles", jeu=jeu(2),
        age="tout public", nb_places=8, duree_min=60,
        par_equipes=True, taille_equipe=2, date_heure=_date_locale_dans(180),
    )
    tournoi_services.changer_etat(conn, id_t, "inscriptions")
    for nom_equipe, membres in _EQUIPES:
        tournoi_services.inscrire(conn, id_t, nom_equipe, membres=membres)
        total_inscrits += 1
    nb_tournois += 1

    # 4. High score en cours (avec scores saisis).
    id_t = _tournoi_lance(conn, jeu(3), n=5, mode="high_score")
    _scores_high_score(conn, id_t)
    total_inscrits += 5
    nb_tournois += 1

    # 5. Ronde suisse en cours (ronde 1 générée).
    _tournoi_lance(conn, jeu(4), n=6, mode="ronde_suisse", nb_rondes=3)
    total_inscrits += 6
    nb_tournois += 1

    # 6. Élimination directe en cours.
    _tournoi_lance(conn, jeu(5), n=8, mode="elimination")
    total_inscrits += 8
    nb_tournois += 1

    # 7. Terminé (high score + classement figé).
    id_t = _tournoi_lance(conn, jeu(6), n=5, mode="high_score")
    _scores_high_score(conn, id_t)
    tournoi_services.changer_etat(conn, id_t, "termine")
    gagnant.enregistrer(conn, id_t, id_inscription=gagnant.premiers(
        conn, tournoi_services.get_tournoi(conn, id_t))[0])
    total_inscrits += 5
    nb_tournois += 1

    # 8. Joué sur papier, terminé sans inscrit : un gagnant écrit à la main.
    id_t = tournoi_services.creer_tournoi(
        conn, jeu(9), jeu=jeu(9), age="tout public", duree_min=60,
        date_heure=_date_locale_dans(-180),
    )
    tournoi_services.changer_etat(conn, id_t, "annonce")
    gagnant.enregistrer(conn, id_t, nom=_EQUIPES[0][0], terminer=True)
    nb_tournois += 1

    return {"tournois": nb_tournois, "inscrits": total_inscrits}


# ---------------------------------------------------------------------------
# PROGRAMME DU WEEK-END (même base que les tournois)
# ---------------------------------------------------------------------------
def _id_type(conn: sqlite3.Connection, nom: str) -> int | None:
    """
    Id du type de programme portant ce nom (insensible à la casse), ou None.

    Jamais bloquant : si le bureau a renommé ou archivé le type pendant sa
    formation, l'élément est simplement créé sans type plutôt que de faire
    échouer la réinitialisation.
    """
    for t in programme.lister_types(conn, actifs_seulement=False):
        if t["nom"].casefold() == nom.casefold():
            return t["id_type"]
    return None


def _ids_publics(conn: sqlite3.Connection, *noms: str) -> list[int]:
    """
    Ids des publics portant ces noms (insensible à la casse). Même règle que
    `_id_type` : un public renommé ou supprimé est simplement omis.
    """
    par_nom = {p["nom"].casefold(): p["id_public"]
               for p in programme.lister_publics(conn, actifs_seulement=False)}
    return [par_nom[n.casefold()] for n in noms if n.casefold() in par_nom]


def peupler_programme(conn: sqlite3.Connection, noms: list[str] | None = None) -> dict:
    """
    Crée les éléments de programme d'exemple (la base a déjà été vidée par
    `peupler_tournoi`, qui tourne sur la même connexion juste avant).

    Les quatre éléments couvrent les états ET les surfaces d'affichage : voir
    l'en-tête du module. Pas de `_vider_base_tournoi` ici — l'appeler une
    seconde fois effacerait les tournois qui viennent d'être créés.

    Returns:
        Résumé {"programme": n} (nombre d'éléments créés, brouillon compris).
    """
    noms = noms or noms_jeux_formation(NB_JEUX)

    def jeu(i: int) -> str:
        return noms[i % len(noms)] if noms else "un jeu"

    # 1. Publié, commence dans 20 min : visible immédiatement sur l'accueil
    #    (« ça commence bientôt », fenêtre 1 h) et sur l'écran de salle (2 h).
    id_e = programme.creer_element(
        conn, f"Initiation à {jeu(0)}",
        description="Découverte des règles en petit groupe, sans inscription.",
        id_type=_id_type(conn, "Initiation"),
        date_heure=_date_locale_dans(20), duree_min=45,
        lieu="Espace famille", jauge=8,
        publics=_ids_publics(conn, "Enfants 8 ans et plus", "Familles", "Ados", "Adultes"),
    )
    programme.changer_etat(conn, id_e, "publie")
    interne.ecrire(conn, id_e, responsables=FORMATION_RESPONSABLES,
                   consigne_interne="Rallonge et tapis dans la réserve.")

    # 2. Publié plus tard dans la journée : alimente la frise du week-end.
    id_e = programme.creer_element(
        conn, "Atelier création de jeu",
        description="Fabriquer un petit jeu de société de A à Z.",
        id_type=_id_type(conn, "Atelier"),
        date_heure=_date_locale_dans(240), duree_min=90,
        lieu="Salle du fond", jauge=12,
        publics=_ids_publics(conn, "Enfants 8 ans et plus", "Ados"),
    )
    programme.changer_etat(conn, id_e, "publie")

    # 3. Brouillon : montre ce que le public NE voit pas.
    programme.creer_element(
        conn, "Grand loto de clôture",
        description="En préparation — horaire à confirmer avec le bureau.",
        id_type=_id_type(conn, "Temps fort"),
        date_heure=_date_locale_dans(420), duree_min=60,
        lieu="Scène centrale",
    )

    # 4. Annulé dans sa fenêtre d'affichage : reste annoncé, barré, en salle.
    id_e = programme.creer_element(
        conn, "Rencontre avec un éditeur",
        description="Intervention annulée — l'intervenant est empêché.",
        id_type=_id_type(conn, "Intervention partenaire"),
        date_heure=_date_locale_dans(60), duree_min=45,
        lieu="Stand accueil",
    )
    programme.changer_etat(conn, id_e, "publie")
    programme.changer_etat(conn, id_e, "annule")

    return {"programme": 4}


# ---------------------------------------------------------------------------
# Base du PLANNING bénévole
# ---------------------------------------------------------------------------
def _vider_base_planning(conn: sqlite3.Connection) -> None:
    """
    Supprime toutes les lignes des 8 tables du planning, dans l'ordre inverse
    des dépendances de clés étrangères (PRAGMA foreign_keys est actif).
    """
    for table in ("affectations", "preferences", "disponibilites", "besoins",
                  "benevoles", "creneaux", "postes", "evenements"):
        conn.execute(f"DELETE FROM {table}")
    conn.commit()


def peupler_planning(conn: sqlite3.Connection) -> dict:
    """
    Vide puis repeuple la base du PLANNING avec le jeu de démonstration complet
    (postes, créneaux, ~28 bénévoles, préremplissage, publication + jumeau en
    collecte), réutilisé depuis `app.planning.demo`.

    Returns:
        Résumé {"planning_evenements": n, "benevoles": n}.
    """
    _vider_base_planning(conn)
    ev = planning_demo.creer_demo(conn)
    nb_benevoles = len(planning_services.lister_benevoles(conn, ev))
    # creer_demo crée l'événement publié + un jumeau resté en collecte.
    return {"planning_evenements": 2, "benevoles": nb_benevoles}


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------
def peupler() -> dict:
    """
    Vide puis repeuple les TROIS bases (prêt + tournois + planning) de
    l'instance courante (selon les variables d'environnement actives).
    Idempotent au sens fort. Renvoie un résumé fusionné.
    """
    conn_pret = pret_db.get_connection()
    try:
        resume = peupler_pret(conn_pret)
        # Les tournois et les éléments de programme portent des noms de JEUX :
        # on les tire du catalogue tel qu'il vient d'être peuplé, quelle qu'en
        # soit la source. Un seul chemin, donc jamais un tournoi « Catan » sur
        # un site de formation dont le catalogue est celui de l'association.
        noms = _noms_en_base(conn_pret, NB_JEUX)
        # La route du pont, ici l'orchestration : la base des tournois ne lit pas
        # celle de prêt, on lui transmet les références des noms tirés.
        references = {r[1]: r[0] for r in conn_pret.execute(
            "SELECT reference_titre, nom FROM titres ORDER BY reference_titre DESC")}
    finally:
        conn_pret.close()

    conn_tournoi = tournoi_db.get_connection()
    try:
        # Même base, même connexion, dans cet ordre : peupler_tournoi vide la
        # base (programme compris), peupler_programme la complète ensuite.
        resume.update(peupler_tournoi(conn_tournoi, noms, references))
        resume.update(peupler_programme(conn_tournoi, noms))
    finally:
        conn_tournoi.close()

    conn_planning = planning_db.get_connection()
    try:
        resume.update(peupler_planning(conn_planning))
    finally:
        conn_planning.close()

    return resume


# Exécuté via « python -m app.formation ».
if __name__ == "__main__":
    pret_db.init_db()
    tournoi_db.init_db()
    planning_db.init_db()
    resume = peupler()
    print("Données de formation (re)créées :")
    if resume["catalogue"] == "csv":
        origine = ("catalogue importé de FORMATION_CATALOGUE_CSV — vrais "
                   "identifiants, les QR imprimés fonctionnent")
    else:
        origine = "jeux fictifs, noms tirés du catalogue si accessible"
    print(f"  - {resume['jeux']} jeux ({origine}) "
          f"({resume['prets_en_cours']} prêtés, {resume['prets_termines']} rendus)")
    print(f"  - {resume['tournois']} tournois d'exemple "
          f"({resume['inscrits']} inscrits au total)")
    print(f"  - {resume['programme']} éléments de programme "
          f"(dont un brouillon et un annulé)")
    print(f"  - planning bénévole prérempli "
          f"({resume['benevoles']} bénévoles fictifs)")
    print()
    print("RAPPEL : ce script vide puis repeuple les bases pointées par .env "
          "(DATABASE_PATH / TOURNOI_DATABASE_PATH / PLANNING_DATABASE_PATH). "
          "Ne jamais le lancer en pointant vers les bases de PRODUCTION.")
