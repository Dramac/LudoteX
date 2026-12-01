"""
Accès à la base SQLite SÉPARÉE des tournois (`data/tournoi.db`).

Pendant de `app/db.py`, mais pour la base des tournois. Volontairement DISTINCT
afin que les deux bases (prêt / tournoi) restent indépendantes (ouverture,
init, migrations, sauvegarde). Aucun module de prêt n'ouvre cette base, et
réciproquement.

DÉLAI D'ATTENTE DU VERROU D'ÉCRITURE
------------------------------------
`TIMEOUT_ECRITURE_S` est IMPORTÉE de `app/db.py` plutôt que redéfinie ici.
L'indépendance revendiquée ci-dessus porte sur les DONNÉES (aucune FK, aucune
requête croisée, sauvegardes séparées), pas sur les constantes de réglage : la
patience d'un écrivain face au verrou SQLite est un choix d'exploitation unique,
et deux valeurs qui dérivent l'une de l'autre seraient un piège silencieux — une
base répondrait au bout de 15 s, l'autre abandonnerait à 5 s, sans que rien ne
le signale. C'est aussi le précédent du projet : `tournoi/` et `planning/`
importent déjà une dizaine d'helpers de `app/services.py` (`maintenant`,
`FUSEAU_LOCAL`, `local_vers_utc_iso`…), et `services.transaction` a été importée
plutôt que dupliquée (02/08). La duplication d'`_ics_horodatage` était un cas
particulier assumé — quelques lignes de formatage sans réglage à tenir en
accord — pas une règle contre l'import.

CONFIGURATION
-------------
Le chemin du fichier SQLite est lu dans la variable d'environnement
``TOURNOI_DATABASE_PATH`` (chargée depuis `.env`), avec un repli sur
``data/tournoi.db`` (dossier non versionné, cf .gitignore).

USAGE
-----
    # En ligne de commande : créer/mettre à jour la base des tournois.
    python -m app.tournoi.db

    # Dans le code applicatif :
    from app.tournoi.db import get_connection
    conn = get_connection()
    try:
        ...
    finally:
        conn.close()
"""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

from app.db import TIMEOUT_ECRITURE_S
from app.services import transaction
from app.environnement import charger_env
from app.tournoi import migration_creneaux, models

# Fichier d'environnement de l'instance (voir app/environnement.py).
charger_env()

# Chemin par défaut si TOURNOI_DATABASE_PATH n'est pas défini.
DEFAULT_DATABASE_PATH = "data/tournoi.db"


def get_database_path() -> Path:
    """
    Retourne le chemin du fichier SQLite des tournois.

    Isolée dans une fonction (et non une constante) pour que les tests puissent
    la remplacer (monkeypatch) et pointer vers une base temporaire.
    """
    return Path(os.getenv("TOURNOI_DATABASE_PATH", DEFAULT_DATABASE_PATH))


def get_connection() -> sqlite3.Connection:
    """
    Ouvre et configure une connexion vers la base des tournois.

    Mêmes réglages que la base de prêt : `row_factory = Row` (accès par nom),
    `foreign_keys = ON` (cascade de suppression effective), WAL, et le même
    délai d'attente du verrou d'écriture (`db.TIMEOUT_ECRITURE_S`) — voir le
    commentaire d'import en tête de module. Le dossier parent est créé si
    nécessaire. L'appelant doit fermer la connexion.
    """
    db_path = get_database_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_path, timeout=TIMEOUT_ECRITURE_S)
    conn.row_factory = sqlite3.Row
    for pragma in models.PRAGMAS:
        conn.execute(pragma)
    return conn


# Premier remplissage de la liste des types de programme (docs/conception-
# programme.md §4.1) : les 5 types de la note d'intention, pour que le module
# soit utilisable sans configuration préalable. Le bureau renomme/archive
# ensuite depuis l'administration (jalon 2).
_TYPES_PROGRAMME_SEED = [
    ("Animation", "🎉"),
    ("Atelier", "🛠️"),
    ("Initiation", "🎓"),
    ("Temps fort", "✨"),
    ("Intervention partenaire", "🤝"),
]


# Premier remplissage de la liste des PUBLICS visés. Les deux tranches d'âge
# enfants sont un choix du bureau : l'âge et le public tiennent dans une seule
# liste, sans troisième axe à filtrer.
_PUBLICS_PROGRAMME_SEED = [
    "Enfants moins de 8 ans",
    "Enfants 8 ans et plus",
    "Ados",
    "Adultes",
    "Familles",
    "Joueurs confirmés",
]


def _seed_types_programme(conn: sqlite3.Connection) -> None:
    """
    Premier remplissage de `types_programme` (idempotent) : n'insère les types
    par défaut QUE si la table est vide, pour ne rien dupliquer si `init_db`
    est rappelé et ne jamais recréer un type que le bureau aurait supprimé
    depuis (même patron que `_seed_emplacements_rangement` côté prêt).
    """
    (nb,) = conn.execute("SELECT COUNT(*) FROM types_programme").fetchone()
    if nb:
        return
    conn.executemany(
        "INSERT INTO types_programme (nom, icone, actif, ordre) VALUES (?, ?, 1, ?)",
        [(nom, icone, ordre) for ordre, (nom, icone) in enumerate(_TYPES_PROGRAMME_SEED)],
    )
    conn.commit()


def _seed_publics_programme(conn: sqlite3.Connection, *, base_d_avant: bool) -> None:
    """
    Premier remplissage de `publics_programme` (idempotent) et, sur une base
    d'avant les créneaux, reprise de l'ancien texte libre
    `programme.public_vise` (`migration_creneaux.reprendre_publics_saisis`).

    Ne fait rien dès que la liste compte un public : la reprise ne se joue
    donc qu'une fois, au premier démarrage de la version qui introduit la
    liste, et ne recrée jamais un public que le bureau aurait supprimé depuis
    (même règle que `_seed_types_programme`). Sur une base neuve ou migrée,
    seuls les publics par défaut sont posés : `programme` n'est plus le
    domicile des éléments.
    """
    with transaction(conn):
        # Compté SOUS le verrou d'écriture : deux démarrages simultanés (le
        # `python -m app.tournoi.db` d'update.sh et le service) ne peuvent pas
        # amorcer la liste deux fois.
        (nb,) = conn.execute("SELECT COUNT(*) FROM publics_programme").fetchone()
        if nb:
            return
        ids: dict[str, int] = {}
        for ordre, nom in enumerate(_PUBLICS_PROGRAMME_SEED):
            cur = conn.execute(
                "INSERT INTO publics_programme (nom, actif, ordre) VALUES (?, 1, ?)", (nom, ordre)
            )
            ids[nom.casefold()] = cur.lastrowid
        if base_d_avant:
            migration_creneaux.reprendre_publics_saisis(conn, ids, len(_PUBLICS_PROGRAMME_SEED))


# Message affiché si la migration vers les créneaux refuse (POINT 3 du lot
# creneaux-2) : sur la sortie d'erreur, donc dans le journal du service
# (`journalctl -u ludotex`) et dans la sortie d'`update.sh` (étape 4).
# Pourquoi refuser de démarrer plutôt que « ne jamais bloquer » : lire des
# créneaux sur une base non migrée afficherait un programme VIDE et des
# tournois disparus, sans un mot, à des bénévoles qui ne peuvent rien y faire.
# Un service arrêté se voit tout de suite, et la base, elle, est intacte.
MESSAGE_REFUS_MIGRATION = """\
LudoteX ne démarre pas : la base des tournois n'a pas pu passer aux créneaux.
Cause : {cause}
Rien n'a été modifié dans la base ({base}).
Démarrer sans cette étape afficherait un programme vide et des tournois
disparus : LudoteX préfère s'arrêter.
Que faire :
  - revenir au code de la version précédente et redémarrer le service : la
    base, intacte, est relue telle qu'avant ;
  - la sauvegarde prise juste avant la mise à jour est dans {sauvegardes}
    (fichier avant-mise-a-jour-….zip le plus récent), en cas de besoin ;
  - transmettre ce message à la personne qui maintient LudoteX.
Conduite détaillée : docs/deploiement.md, § 9 « En cas de problème ».\
"""


def message_refus_migration(exc: Exception) -> str:
    """Le message de `MESSAGE_REFUS_MIGRATION`, rempli pour la base en cours."""
    # Import ici : `app.sauvegarde` importe ce module (cycle à l'import).
    try:
        from app.sauvegarde import dossier_sauvegardes
        sauvegardes = dossier_sauvegardes()
    except Exception:  # le message doit sortir quoi qu'il arrive
        sauvegardes = "le dossier « sauvegardes » à côté des bases"
    return MESSAGE_REFUS_MIGRATION.format(
        cause=exc, base=get_database_path(), sauvegardes=sauvegardes)


# Colonnes ajoutées APRÈS la création de leur table : une base de
# développement de la série (jamais déployée) l'a déjà.
_COLONNES_CRENEAUX = (("jamais_public", "INTEGER NOT NULL DEFAULT 0"),
                      models.COLONNE_GAGNANT_LIE, models.COLONNE_DATE_GAGNANT)


_COLONNES_INSCRIPTIONS = (models.COLONNE_JETON_ENVOI,)


def _ajouter_colonnes_creneaux(conn: sqlite3.Connection) -> None:
    """Ajoute à `creneaux` et `inscriptions` les colonnes qui leur manquent (idempotent)."""
    for table, colonnes in (("creneaux", _COLONNES_CRENEAUX),
                            ("inscriptions", _COLONNES_INSCRIPTIONS)):
        existantes = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        for colonne, type_sql in colonnes:
            if colonne not in existantes:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {colonne} {type_sql}")


def init_db(conn: sqlite3.Connection | None = None) -> dict:
    """
    Crée les tables manquantes de la base des tournois et, sur une base
    d'avant les créneaux, la migre. Idempotent : sans danger pour les
    données existantes.

    ORDRE (lot creneaux-2), le même pour une base neuve, une base d'avant et
    une sauvegarde d'avant restaurée :

    1. les trois listes (`types_programme`, `publics_programme`,
       `lieux_creneaux`), qu'aucune migration ne touche ;
    2. base d'avant seulement (`inscriptions` sur `id_tournoi`) : les
       anciennes tables qui lui manqueraient et les colonnes ajoutées au fil
       des versions, que la migration lit
       (`migration_creneaux.completer_base_d_avant`) ;
    3. premiers remplissages des types et des publics (avec, sur une base
       d'avant, la reprise de l'ancien texte libre `public_vise`, que la
       migration recopie ensuite) ;
    4. base d'avant seulement : `migrer_vers_creneaux`, tout ou rien ;
    5. les tables et index des créneaux (`CREATE … IF NOT EXISTS` : sur une
       base migrée, seules manquent les liaisons d'une base qui n'en avait
       pas ; sur une base neuve, tout est créé ici).

    Une base NEUVE ne crée plus les anciennes tables (`tournois`,
    `programme`…) : elles ne servent qu'à la migration et au retour de
    version d'une base d'avant.

    Args:
        conn: connexion existante (tests, base en mémoire). Si ``None``, une
            connexion est ouverte puis refermée ici.

    Returns:
        Le résumé de la migration (`faite = False` si rien n'était à migrer).

    Raises:
        migration_creneaux.MigrationCreneauxErreur: la migration a refusé ;
            la base est restée exactement comme avant. L'appelant qui démarre
            le service affiche `message_refus_migration` et s'arrête.
    """
    own_connection = conn is None
    if own_connection:
        conn = get_connection()
    try:
        for statement in models.SCHEMA_LISTES:
            conn.executescript(statement)
        conn.commit()
        base_d_avant = migration_creneaux.migration_a_faire(conn)
        if base_d_avant:
            migration_creneaux.completer_base_d_avant(conn)
        _seed_types_programme(conn)
        _seed_publics_programme(conn, base_d_avant=base_d_avant)
        resume = migration_creneaux.migrer_vers_creneaux(conn)
        for statement in models.SCHEMA_CRENEAUX_TABLES:
            conn.executescript(statement)
        _ajouter_colonnes_creneaux(conn)
        for index in models.INDEX_CRENEAUX:
            conn.execute(index)
        conn.commit()
        return resume
    finally:
        if own_connection:
            conn.close()


def init_db_ou_arreter() -> dict:
    """
    `init_db()` pour qui DÉMARRE LudoteX (`app/main.py`, `python -m
    app.tournoi.db`) : si la migration refuse, écrit le message en français
    sur la sortie d'erreur et arrête le processus (code 1). Les autres
    appelants (restauration, formation, tests) appellent `init_db` et
    reçoivent l'exception.
    """
    try:
        return init_db()
    except migration_creneaux.MigrationCreneauxErreur as exc:
        print(message_refus_migration(exc), file=sys.stderr, flush=True)
        raise SystemExit(1) from exc


def _resume_lisible(resume: dict) -> str:
    """Le résumé chiffré de la migration, en français, sans aucun nom."""
    return (
        "Passage aux créneaux effectué : "
        f"{resume['creneaux_tournois']} tournoi(s), "
        f"{resume['creneaux_programme']} élément(s) de programme, "
        f"{resume['inscriptions']} inscription(s), {resume['rencontres']} rencontre(s) "
        f"recopiés ; {resume['inscriptions_ignorees']} inscription(s) et "
        f"{resume['rencontres_ignorees']} rencontre(s) sans tournoi ignorées ; "
        f"{resume['lieux_rattaches']} créneau(x) rattaché(s) à un lieu de la liste, "
        f"{resume['textes_non_rattaches']} lieu(x) resté(s) en texte libre."
    )


# Exécuté via « python -m app.tournoi.db » (étape 4 de deploy/update.sh).
if __name__ == "__main__":
    resume = init_db_ou_arreter()
    if resume["faite"]:
        print(_resume_lisible(resume))
    print(f"Base des tournois initialisée : {get_database_path()}")
