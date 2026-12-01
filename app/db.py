"""
Accès à la base SQLite : ouverture de connexions et initialisation du schéma.

RÔLE
----
Ce module est le SEUL endroit qui ouvre la base. Les autres modules reçoivent
une connexion (`services.py`) ou en demandent une via `get_connection()`
(les routes). Le schéma (les `CREATE TABLE`) vit dans `app/models.py` ; ici on
ne fait que l'exécuter.

CONFIGURATION
-------------
Le chemin du fichier SQLite est lu dans la variable d'environnement
``DATABASE_PATH`` (chargée depuis le fichier d'environnement de l'instance, voir
`app/environnement.py`), avec un repli sur
``data/pret-jeux.db`` — dossier volontairement non versionné (cf .gitignore).

USAGE
-----
    # En ligne de commande : créer/mettre à jour une base vide.
    python -m app.db

    # Dans le code applicatif :
    from app.db import get_connection
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM titres").fetchall()
    finally:
        conn.close()
"""

from __future__ import annotations

import logging
import os
import sqlite3
from pathlib import Path

from app import models
from app.environnement import charger_env

# Charge le fichier d'environnement de l'instance : le .env de la racine, ou
# celui que désigne LUDOTEX_ENV_FILE (voir app/environnement.py). Sans effet
# s'il est absent (cas des tests, du sandbox, etc.).
charger_env()

# Chemin par défaut si DATABASE_PATH n'est pas défini. Sous data/ (non versionné).
DEFAULT_DATABASE_PATH = "data/pret-jeux.db"

# Combien de temps une écriture accepte d'ATTENDRE son tour avant d'abandonner.
# Depuis que les écritures de prêt s'ouvrent en `BEGIN IMMEDIATE`
# (services.transaction), deux bénévoles qui appuient en même temps ne se
# marchent plus dessus : le second attend le premier. Ces transactions durent
# une fraction de milliseconde, donc l'attente est invisible — mais il faut une
# borne, et le défaut implicite du module `sqlite3` (5 s) mérite d'être écrit
# noir sur blanc plutôt que subi. 15 s laisse passer même une salve absurde ;
# au-delà, les routes de prêt affichent un message de reprise en un tap
# (voir routes/pret.py) plutôt qu'une erreur brute.
TIMEOUT_ECRITURE_S = 15.0


def get_database_path() -> Path:
    """
    Retourne le chemin du fichier SQLite à utiliser.

    Isolée dans une fonction (plutôt qu'une constante) pour que les tests
    puissent la remplacer (monkeypatch) et pointer vers une base temporaire.

    Returns:
        Le chemin (`pathlib.Path`) de la base.
    """
    return Path(os.getenv("DATABASE_PATH", DEFAULT_DATABASE_PATH))


# ---------------------------------------------------------------------------
# Effacer un nom : le journal d'écriture aussi
# ---------------------------------------------------------------------------
# Au plus une demi-seconde : un lecteur en cours ne doit pas bloquer le geste.
_ATTENTE_JOURNAL_MS = 500


def vider_le_journal_d_ecriture(conn: sqlite3.Connection) -> bool:
    """
    Verse le journal d'écriture (WAL) dans la base et le tronque : sans cela, un nom
    effacé y reste lisible tant qu'une autre connexion tient la base ouverte. À appeler
    APRÈS le commit (sans effet dans une transaction). Ne lève jamais et n'attend pas longtemps : faux si un lecteur en
    cours l'a empêché (la fermeture de la dernière connexion s'en chargera).
    """
    if conn.in_transaction:
        return False
    try:
        conn.execute(f"PRAGMA busy_timeout = {_ATTENTE_JOURNAL_MS}")
        occupe = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
    except sqlite3.OperationalError:
        occupe = 1
    finally:
        conn.execute(f"PRAGMA busy_timeout = {int(TIMEOUT_ECRITURE_S * 1000)}")
    return not occupe


def get_connection() -> sqlite3.Connection:
    """
    Ouvre et configure une connexion SQLite.

    Configuration appliquée :
    - ``row_factory = sqlite3.Row`` : les lignes sont accessibles par nom de
      colonne (``row["nom"]``) en plus de l'index.
    - PRAGMA recommandés (voir ``models.PRAGMAS``) : `foreign_keys = ON` pour
      faire respecter les clés étrangères, et `journal_mode = WAL` pour une
      meilleure concurrence en écriture entre bénévoles.
    - ``timeout`` explicite (``TIMEOUT_ECRITURE_S``) : délai d'attente du verrou
      d'écriture, désormais que les prêts s'ouvrent en `BEGIN IMMEDIATE`.
    Le dossier parent de la base est créé si nécessaire.

    Returns:
        Une connexion SQLite prête à l'emploi. L'appelant doit la fermer.
    """
    db_path = get_database_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_path, timeout=TIMEOUT_ECRITURE_S)
    conn.row_factory = sqlite3.Row
    for pragma in models.PRAGMAS:
        conn.execute(pragma)
    return conn


# Colonnes ajoutées APRÈS la première mise en service : on les ajoute aux bases
# existantes via ALTER TABLE (les CREATE TABLE IF NOT EXISTS ne le font pas).
# Format : (table, colonne, type_sql). Étendre cette liste à chaque évolution.
_MIGRATIONS_COLONNES = [
    ("titres", "type_jeu", "TEXT"),
    ("prets", "motif", "TEXT NOT NULL DEFAULT 'pret'"),
    ("titres", "date_achat", "TEXT"),
    ("exemplaires", "emplacement_evenement", "TEXT"),
    ("exemplaires", "emplacement_local_id", "INTEGER"),
    # Lettres du code de classement (app/classement.py) : vides sur une base
    # existante, dont les étiquettes sortent donc sans lettres.
    ("titres", "lettre_public", "TEXT"),
    ("titres", "lettre_jeu", "TEXT"),
    ("titres", "lettre_materiel", "TEXT"),
    # Fiche d'un jeu corrigée à l'écran (série « fiche », lot 1) : vides sur
    # une base existante, qui se comporte donc exactement comme avant — aucun
    # lien BGG, aucun avertissement d'import.
    ("titres", "bgg_id", "INTEGER"),
    ("titres", "modifie_le", "TEXT"),
    # « Ce jeu n'est pas sur BGG » (série « fiche », lot 3) : 0 sur une base
    # existante, aucun jeu marqué, liste des jeux à relier identique. Même
    # contrainte que `models.SCHEMA_TITRES` : SQLite l'accepte dans un
    # ADD COLUMN et la vérifie sur les lignes présentes (toutes à 0).
    ("titres", "bgg_absent", "INTEGER NOT NULL DEFAULT 0 CHECK (bgg_absent IN (0, 1) "
                             "AND (bgg_absent = 0 OR bgg_id IS NULL))"),
    # Année de première parution d'une copie BGG (lot 3) : vide sur les copies
    # d'avant, qui la gagnent à la prochaine récupération.
    ("fiches_bgg", "annee", "INTEGER"),
    # Adresse de la vignette d'une copie BGG (lot 4) : NULL sur les copies
    # d'avant, « jamais lue » (`models.SCHEMA_FICHES_BGG`) — aucune vignette ne
    # s'affiche tant que la récupération par lots ne les a pas complétées.
    ("fiches_bgg", "vignette", "TEXT"),
    # Correction d'une faute de frappe dans la tombola (série tombola, lot 2) :
    # NULL sur les numéros d'avant, qui n'ont remplacé personne. La table est
    # née au lot 1, jamais déployé seul : cette ligne ne sert qu'aux bases
    # d'essai qui l'ont déjà créée.
    ("tombola_numeros", "remplace_id", "INTEGER REFERENCES tombola_numeros (id)"),
    # Pochette écartée par un changement de numéro (1.35) : 0 sur une base
    # existante, aucun numéro écarté, attribution identique à avant.
    ("pochettes", "ecartee", "INTEGER NOT NULL DEFAULT 0"),
    # Retrait d'une boîte du parc (série comptoir, lot 6) : NULL sur une base
    # existante, aucune boîte retirée, tout se comporte comme avant. Le motif
    # est un CODE de `services.MOTIFS_RETRAIT`, jamais un texte libre ; pas de
    # CHECK, pour qu'un motif ajouté plus tard n'impose pas de recopier la
    # table — le service refuse ce qu'il ne connaît pas.
    ("exemplaires", "retiree_le", "TEXT"),
    ("exemplaires", "motif_retrait", "TEXT"),
    # Entrée au parc d'une boîte éphémère (série comptoir, lot 8b) : NULL sur
    # une base existante, « au parc depuis toujours », donc toutes les
    # statistiques donnent exactement les mêmes chiffres qu'avant.
    ("exemplaires", "entree_le", "TEXT"),
    # Fréquentation des rendez-vous (série soirees, lot 2) : la table est née
    # au lot 1 et existe déjà sur les bases qui l'ont fait tourner, d'où ces
    # deux lignes en plus du `CREATE TABLE`. NULL partout sur une base
    # d'avant, « pas encore compté » : tout se comporte comme avant. Mêmes
    # contraintes que `models.SCHEMA_RENDEZ_VOUS` (toutes vraies sur NULL).
    ("rendez_vous", "presents", "INTEGER CHECK (presents IS NULL OR presents >= 0)"),
    ("rendez_vous", "premieres_venues",
     "INTEGER CHECK (premieres_venues IS NULL "
     "OR (premieres_venues >= 0 AND premieres_venues <= presents))"),
]

# Premier remplissage de la liste des emplacements de rangement LOCAL (voir
# docs/conception-rangement.md §3). Appliqué une seule fois : si la table est
# déjà peuplée (première init passée, ou admin qui a modifié la liste), on ne
# touche à rien.
#
# Des noms GÉNÉRIQUES, que le bureau renomme depuis l'administration. Jamais
# les vrais lieux d'une association : ils la désignent aussi sûrement que son
# nom, et ce dépôt est public (ouverture publique, arbitrage 2). Le troisième
# porte une apostrophe à dessein : les tests vérifient son échappement HTML.
# Public parce que les tests le lisent au lieu de recopier les noms.
EMPLACEMENTS_RANGEMENT_INITIAUX = [
    "Armoire",
    "Placard",
    "Bac d'appoint",
    "valise 1",
    "valise 2",
]

# Premier remplissage des catégories du carnet de maintenance (voir
# docs/conception-signalements.md §2). Même logique d'application unique que
# ci-dessus : si le bureau en a supprimé une, elle ne doit jamais ressusciter.
_CATEGORIES_SIGNALEMENT_SEED = [
    "Pièce manquante",
    "Règle manquante",
    "Boîte abîmée",
    "Matériel abîmé",
    "Autre",
]


def _appliquer_migrations(conn: sqlite3.Connection) -> None:
    """Ajoute les colonnes manquantes des bases déjà créées (idempotent)."""
    for table, colonne, type_sql in _MIGRATIONS_COLONNES:
        existantes = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
        if colonne not in existantes:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {colonne} {type_sql}")
    conn.commit()


# Colonnes de `prets`, dans l'ordre, telles que définies par models.SCHEMA_PRETS.
# Utilisées par _migrer_pochette_nullable, qui recopie la table ligne à ligne :
# toute divergence avec le schéma réel FAIT ÉCHOUER la migration plutôt que de
# laisser tomber silencieusement une colonne. Tenir à jour avec models.py.
_COLONNES_PRETS = (
    "id_pret",
    "id_exemplaire",
    "numero_pochette",
    "date_sortie",
    "date_retour",
    "motif",
)


def _pochette_deja_nullable(conn: sqlite3.Connection) -> bool:
    """Vrai si `prets.numero_pochette` a déjà perdu sa contrainte NOT NULL."""
    for _, nom, _type, notnull, _defaut, _pk in conn.execute("PRAGMA table_info(prets)"):
        if nom == "numero_pochette":
            return not notnull
    # Colonne absente : base inattendue, on ne touche à rien.
    return True


def _migrer_pochette_nullable(conn: sqlite3.Connection) -> None:
    """
    Rend `prets.numero_pochette` NULLABLE et purge l'historique déjà constitué
    (fiche D5 ; voir le commentaire de models.SCHEMA_PRETS).

    SQLite ne sait pas retirer un NOT NULL par ALTER TABLE : il faut
    reconstruire la table. `prets` étant la table la plus sensible du projet
    (son historique n'est jamais purgé), la procédure suit à la lettre le motif
    officiel SQLite et s'entoure de trois garde-fous :

    - IDEMPOTENCE : on sort immédiatement si la colonne est déjà nullable —
      c'est le drapeau `notnull` de PRAGMA table_info qui sert de témoin, pas
      une table de versions à maintenir.
    - CLÉS ÉTRANGÈRES : `PRAGMA foreign_keys` est un NO-OP à l'intérieur d'une
      transaction ; il est donc désactivé AVANT le BEGIN, et l'intégrité est
      revérifiée après coup par `PRAGMA foreign_key_check`.
    - AUCUNE LIGNE PERDUE : les lignes sont comptées avant et après, DANS la
      même transaction. Tout écart lève, donc annule le DROP — la base reste
      exactement dans son état d'origine.
    """
    if _pochette_deja_nullable(conn):
        return

    reelles = tuple(r[1] for r in conn.execute("PRAGMA table_info(prets)"))
    if reelles != _COLONNES_PRETS:
        raise RuntimeError(
            "Migration de `prets` impossible : les colonnes réelles "
            f"{reelles} ne correspondent pas à _COLONNES_PRETS "
            f"{_COLONNES_PRETS}. Mettre les deux listes en accord (voir "
            "app/models.py) avant de relancer."
        )

    colonnes = ", ".join(_COLONNES_PRETS)
    conn.commit()                       # rien ne doit rester en cours...
    conn.execute("PRAGMA foreign_keys = OFF")   # ... le pragma serait sinon ignoré
    try:
        conn.execute("BEGIN")
        (avant,) = conn.execute("SELECT COUNT(*) FROM prets").fetchone()

        conn.execute(
            """
            CREATE TABLE prets_nouveau (
                id_pret          INTEGER PRIMARY KEY AUTOINCREMENT,
                id_exemplaire    TEXT NOT NULL,
                numero_pochette  INTEGER,
                date_sortie      TEXT NOT NULL,
                date_retour      TEXT,
                motif            TEXT NOT NULL DEFAULT 'pret',
                FOREIGN KEY (id_exemplaire) REFERENCES exemplaires (id_exemplaire)
            )
            """
        )
        # id_pret est recopié explicitement : la numérotation ne repart pas de
        # zéro et sqlite_sequence se recale sur le maximum inséré.
        conn.execute(
            f"INSERT INTO prets_nouveau ({colonnes}) SELECT {colonnes} FROM prets"
        )

        (apres,) = conn.execute("SELECT COUNT(*) FROM prets_nouveau").fetchone()
        if apres != avant:
            raise RuntimeError(
                f"Migration de `prets` interrompue : {avant} ligne(s) avant, "
                f"{apres} après. Aucune modification n'a été validée."
            )

        # Purge rétroactive : sans elle, tout l'historique déjà constitué
        # resterait en clair (fiche D5). Règle uniforme, sorties tournoi
        # closes comprises — leur marqueur `0` n'est lu nulle part sur une
        # ligne close, c'est `motif` qui porte l'information.
        conn.execute(
            "UPDATE prets_nouveau SET numero_pochette = NULL "
            "WHERE date_retour IS NOT NULL"
        )

        # DROP TABLE emporte aussi les index de `prets` : les recréer ici, car
        # models.SCHEMA_INDEXES a déjà été exécuté (avant les migrations).
        conn.execute("DROP TABLE prets")
        conn.execute("ALTER TABLE prets_nouveau RENAME TO prets")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_prets_exemplaire ON prets (id_exemplaire)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_prets_retour_null "
            "ON prets (id_exemplaire) WHERE date_retour IS NULL"
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")

    orphelines = conn.execute("PRAGMA foreign_key_check(prets)").fetchall()
    if orphelines:
        raise RuntimeError(
            f"Migration de `prets` : {len(orphelines)} ligne(s) orpheline(s) "
            "détectée(s) après reconstruction."
        )


def _creer_index_uniques(conn: sqlite3.Connection) -> list[str]:
    """
    Crée les index UNIQUE partiels de `models.SCHEMA_INDEXES_UNIQUES` — le filet
    de sécurité sur les prêts en cours — SANS JAMAIS FAIRE ÉCHOUER L'APPEL.

    POURQUOI CETTE PRÉCAUTION
    -------------------------
    Un `CREATE UNIQUE INDEX` refuse de se créer si la table contient déjà une
    violation — or c'est précisément l'hypothèse de départ : une base qui a
    tourné avant le correctif de la course peut contenir deux prêts ouverts
    partageant un numéro de pochette. Et `init_db()` est appelée à deux moments
    où lever serait grave :
      - au DÉMARRAGE de l'application (le site ne se lèverait pas) ;
      - après une RESTAURATION de sauvegarde (`sauvegarde._migrer_bases_restaurees`),
        c'est-à-dire potentiellement en pleine soirée, sur la base qu'on vient
        justement de restaurer parce que quelque chose allait mal.
    On avertit donc, et on continue : les index NON uniques restent en place,
    donc les requêtes gardent leurs performances ; seul le filet manque.

    AUCUNE RÉPARATION AUTOMATIQUE. Réattribuer des numéros à des prêts ouverts
    reviendrait à déplacer des pièces d'identité dans des casiers physiques :
    la base ne peut pas savoir laquelle se trouve dans quelle pochette. On
    signale, on n'invente pas. Le diagnostic se fait avec
    `python -m scripts.stress.coherence <base>`.

    Returns:
        La liste des index qui N'ONT PAS pu être créés (vide dans le cas
        nominal). Sert aux tests et à la journalisation.
    """
    refuses: list[str] = []
    for instruction in models.SCHEMA_INDEXES_UNIQUES:
        try:
            conn.execute(instruction)
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            nom = instruction.split("IF NOT EXISTS", 1)[-1].strip().split()[0]
            refuses.append(nom)
            if nom.startswith("idx_tombola"):
                # Filet de la tombola (série tombola) : même règle — avertir,
                # ne jamais empêcher le démarrage —, autre diagnostic.
                logging.getLogger("uvicorn.error").warning(
                    "Filet de sécurité « %s » NON POSÉ : la tombola contient "
                    "déjà un numéro sorti deux fois dans une édition, ou deux "
                    "éditions ouvertes. L'application démarre normalement, "
                    "mais sans ce garde-fou.", nom)
                continue
            logging.getLogger("uvicorn.error").warning(
                "Filet de sécurité « %s » NON POSÉ : la base contient déjà des "
                "prêts en cours incohérents (deux prêts ouverts sur une même "
                "boîte, ou une même pochette attribuée deux fois). "
                "L'application démarre normalement, mais sans ce garde-fou. "
                "Diagnostic : python -m scripts.stress.coherence %s",
                nom, get_database_path(),
            )
    return refuses


def _migrer_titre_live_vers_nom_evenement(conn: sqlite3.Connection) -> str | None:
    """
    Reprend l'ancien réglage `live_titre` dans `evenement_nom` (idempotent).

    POURQUOI
    --------
    Le titre de l'écran de salle et le nom de l'événement étaient deux réglages
    distincts, sur deux pages différentes, disant presque toujours la même
    chose — et le premier l'emportant sur le second, renseigner le nom de
    l'événement restait sans effet sur `/live`. Il n'y a désormais plus qu'un
    seul réglage, dans « Gestion de l'événement ». `live_titre` n'a plus aucun
    lecteur : cette migration le déplace au lieu de le laisser mourir en base.

    Deux cas, aucune perte silencieuse :
    - `evenement_nom` absent : la valeur de `live_titre` DEVIENT le nom de
      l'événement (le bureau n'a rien à ressaisir, et ce qui s'affichait en
      salle continue de s'afficher).
    - `evenement_nom` déjà renseigné : les deux réglages coexistaient, c'est
      donc le nom de l'événement qui fait foi. L'ancien titre est abandonné —
      mais il est AVERTI dans les journaux du serveur, jamais effacé en
      silence.

    Dans les deux cas la clé `live_titre` est supprimée : la laisser en place
    ferait réapparaître l'ancienne valeur au prochain changement de nom, et
    entretiendrait un double domicile que ce lot supprime précisément.

    Returns:
        L'ancienne valeur reprise, ou None s'il n'y avait rien à migrer (cas
        nominal d'une base à jour, et de toute base créée après ce lot).
    """
    ancien = conn.execute(
        "SELECT valeur FROM parametres WHERE cle = 'live_titre'"
    ).fetchone()
    if not ancien or not ancien[0]:
        return None
    ancien = ancien[0]
    actuel = conn.execute(
        "SELECT valeur FROM parametres WHERE cle = 'evenement_nom'"
    ).fetchone()
    if actuel and actuel[0]:
        logging.getLogger("uvicorn.error").warning(
            "Ancien titre d'écran de salle « %s » abandonné : un nom "
            "d'événement (« %s ») est déjà renseigné et fait foi. Le titre de "
            "/live se règle désormais dans « Gestion de l'événement ».",
            ancien, actuel[0],
        )
    else:
        conn.execute(
            "INSERT INTO parametres (cle, valeur) VALUES ('evenement_nom', ?) "
            "ON CONFLICT(cle) DO UPDATE SET valeur = excluded.valeur",
            (ancien,),
        )
        logging.getLogger("uvicorn.error").info(
            "Titre d'écran de salle « %s » repris comme nom de l'événement : "
            "il se règle désormais dans « Gestion de l'événement », et sert "
            "aussi de rappel sur l'accueil, le programme et les tournois.",
            ancien,
        )
    conn.execute("DELETE FROM parametres WHERE cle = 'live_titre'")
    conn.commit()
    return ancien


def _migrer_categories_jeu(conn: sqlite3.Connection) -> int:
    """
    Rattache à leurs catégories de jeu les titres qui n'en ont aucune dans la
    liaison mais dont la copie `titres.categorie` n'est pas NULL (série
    « categories », lot 1). Une copie sans catégorie (« », « , ») devient
    NULL, la jointure d'une liaison vide. Idempotent PAR CONSTRUCTION : un titre rattaché
    n'est plus sélectionné, et sa copie, réécrite sous forme canonique, l'est
    pour de bon. La même règle couvre une base d'avant le lot, une archive
    d'avant restaurée (`sauvegarde._migrer_bases_restaurees` rejoue
    `init_db`) et une ligne insérée en SQL brut.

    Graphie retenue : celle d'une catégorie déjà en base, sinon la plus
    fréquente parmi les titres à rattacher, avec le départage écrit dans
    `categories_jeu.graphie_majoritaire`. C'est un changement de données
    visible et voulu : « bluff » et « Bluff » deviennent une seule catégorie,
    « Cartes,Coopération » s'écrit « Cartes, Coopération ».

    En UNE transaction, via `services.ecrire_categories_titre` (seul chemin
    d'écriture), qui ne pose jamais `modifie_le` : le prochain import ne
    signalera donc aucune « correction défaite » que personne n'a faite. Une
    base neuve ou sans catégorie ne fait rien.

    Returns:
        Le nombre de titres rattachés (0 dans le cas nominal d'une base à jour).
    """
    from app import categories_jeu, services  # différé, comme ci-dessous

    # Colonne de cœur, présente sur toute base réelle ; une table `titres`
    # réduite (fabriquée par un test) n'a rien à rattacher.
    if "categorie" not in [r[1] for r in conn.execute("PRAGMA table_info(titres)")]:
        return 0
    a_rattacher = conn.execute(
        "SELECT reference_titre, categorie FROM titres t "
        "WHERE categorie IS NOT NULL AND NOT EXISTS ("
        "SELECT 1 FROM titres_categories tc "
        "WHERE tc.reference_titre = t.reference_titre) "
        "ORDER BY reference_titre"
    ).fetchall()
    if not a_rattacher:
        return 0
    with services.transaction(conn):
        nouvelles = categories_jeu.vocabulaire_de_migration(
            [r["categorie"] for r in a_rattacher],
            services.lire_vocabulaire_categories(conn))
        conn.executemany("INSERT INTO categories_jeu (nom, cle) VALUES (?, ?)",
                         [(nom, cle) for cle, nom in nouvelles.items()])
        for ref, case in a_rattacher:
            services.ecrire_categories_titre(conn, ref, case, purger=False)
        services.purger_categories_orphelines(conn)
    logging.getLogger("uvicorn.error").info(
        "Catégories de jeu : %d titre(s) rattaché(s) à leur liste de "
        "catégories.", len(a_rattacher))
    return len(a_rattacher)


def _seed_emplacements_rangement(conn: sqlite3.Connection) -> None:
    """
    Premier remplissage de `emplacements_rangement` (idempotent).

    N'insère les emplacements par défaut QUE si la table est vide : ne
    duplique rien si `init_db` est rappelé, et ne recrée jamais une entrée
    qu'un admin aurait supprimée/archivée depuis.
    """
    (nb,) = conn.execute("SELECT COUNT(*) FROM emplacements_rangement").fetchone()
    if nb:
        return
    conn.executemany(
        "INSERT INTO emplacements_rangement (nom, actif, ordre) VALUES (?, 1, ?)",
        [(nom, ordre) for ordre, nom in enumerate(EMPLACEMENTS_RANGEMENT_INITIAUX)],
    )
    conn.commit()


def _seed_categories_signalement(conn: sqlite3.Connection) -> None:
    """
    Premier remplissage de `categories_signalement` (idempotent).

    Copie conforme de `_seed_emplacements_rangement` : n'insère les catégories
    par défaut QUE si la table est vide, donc ne duplique rien si `init_db`
    est rappelé et ne ressuscite jamais une catégorie que le bureau aurait
    supprimée depuis.
    """
    (nb,) = conn.execute("SELECT COUNT(*) FROM categories_signalement").fetchone()
    if nb:
        return
    conn.executemany(
        "INSERT INTO categories_signalement (nom, actif, ordre) VALUES (?, 1, ?)",
        [(nom, ordre) for ordre, nom in enumerate(_CATEGORIES_SIGNALEMENT_SEED)],
    )
    conn.commit()


def _migrer_annonce_vers_table(conn: sqlite3.Connection) -> None:
    """
    Reprend l'annonce UNIQUE d'avant la 1.32 (deux clés de `parametres`) dans
    la table `annonces_ecran`, puis supprime les deux clés. Idempotente : les
    clés disparaissent dans la même transaction que la reprise, un second
    passage ne trouve plus rien.

    - Annonce encore AFFICHABLE (texte et échéance lisible non dépassée) :
      une ligne, avec LA MÊME ÉCHÉANCE. Une base d'avant se comporte comme
      avant : ce qui était à l'écran au moment de la mise à jour y reste
      jusqu'à son heure de fin, et rien d'autre ne change.
    - Annonce expirée, sans échéance ou à l'échéance illisible : NON reprise.
      Elle n'était plus affichée ; la reprendre la ferait revenir à l'écran.
    - Dans tous les cas, les deux clés sont supprimées sous `secure_delete` :
      le texte ne reste ni en clair dans `parametres`, ni dans ses pages
      libres.

    HEURE DE POSE : inconnue, les clés ne la portaient pas. On retient
    l'instant de la migration, c'est-à-dire le redémarrage qui suit
    `update.sh`. C'est la seule valeur VRAIE disponible (« affichée au plus
    tard à cette heure-là ») ; une heure reconstituée (échéance moins une
    durée par défaut) serait inventée, et pourrait même tomber AVANT une
    annonce que l'on sait plus ancienne. Elle n'est lue qu'à l'affichage
    (« Posée à HH:MM »), jamais dans une règle.

    Repasse aussi après une RESTAURATION (`sauvegarde._migrer_bases_restaurees`
    rejoue `init_db`) : une archive d'avant la 1.16.0 peut encore porter les
    deux clés, sans échéance — elles sont alors supprimées sans reprise.

    Le texte n'est JAMAIS écrit dans les journaux du serveur.
    """
    from app import services  # différé : les règles de l'annonce y vivent

    cle_texte, cle_echeance = services.CLES_ANNONCE_HISTORIQUES
    texte = services.lire_parametre(conn, cle_texte, None)
    echeance = services.lire_parametre(conn, cle_echeance, None)
    if texte is None and echeance is None:
        return
    reprise = bool(texte) and services.annonce_affichable(echeance)
    conn.execute("PRAGMA secure_delete = ON")
    with services.transaction(conn):
        if reprise:
            conn.execute(
                "INSERT INTO annonces_ecran (texte, posee_le, expire_le) "
                "VALUES (?, ?, ?)",
                (texte[:services.LONGUEUR_ANNONCE], services.maintenant(), echeance),
            )
        conn.execute(
            "DELETE FROM parametres WHERE cle IN (?, ?)",
            services.CLES_ANNONCE_HISTORIQUES,
        )
    logging.getLogger("uvicorn.error").info(
        "Annonce d'écran de salle d'avant la 1.32 : %s.",
        "reprise dans la table des annonces" if reprise
        else "expirée ou sans durée d'affichage, texte effacé")


def _purger_annonce_ecran_salle(conn: sqlite3.Connection) -> None:
    """
    Efface les annonces de l'écran de salle qui ne sont plus affichables
    (expirées, ou à l'échéance illisible) : le démarrage est l'un des moments
    d'écriture de `services.purger_annonces_expirees`.

    Le texte n'est JAMAIS écrit dans les journaux du serveur, seulement le
    nombre.
    """
    from app import services  # différé : les règles de l'annonce y vivent

    nb = services.purger_annonces_expirees(conn)
    if nb:
        logging.getLogger("uvicorn.error").info(
            "Annonces d'écran de salle expirées : %d texte(s) effacé(s).", nb)


def init_db(conn: sqlite3.Connection | None = None) -> None:
    """
    Crée les tables/index manquants et applique les migrations de colonnes.
    Idempotent : sans danger pour les données existantes.

    - ``CREATE ... IF NOT EXISTS`` crée ce qui manque mais ne MODIFIE pas une
      table déjà présente ; d'où l'étape de migration (``_appliquer_migrations``)
      qui ajoute les colonnes apparues après coup.

    Args:
        conn: connexion existante (utile pour les tests, base en mémoire). Si
            ``None``, une connexion est ouverte puis refermée ici.
    """
    own_connection = conn is None  # a-t-on ouvert la connexion nous-mêmes ?
    if own_connection:
        conn = get_connection()
    try:
        for statement in models.SCHEMA_STATEMENTS:
            conn.executescript(statement)
        conn.commit()
        _appliquer_migrations(conn)
        # Après les migrations de colonnes : celle-ci recopie la table `prets`
        # et suppose donc `motif` déjà présent.
        _migrer_pochette_nullable(conn)
        # APRÈS la reconstruction éventuelle de `prets` (dont le DROP TABLE
        # emporterait les index) : une base ancienne récupère ainsi son filet
        # dans la foulée. Et comme cette étape ne lève jamais, une incohérence
        # préexistante ne peut pas faire échouer la migration ci-dessus.
        _creer_index_uniques(conn)
        # Réglage devenu obsolète : le titre de /live se règle désormais dans
        # « Gestion de l'événement » (une seule saisie au lieu de deux).
        _migrer_titre_live_vers_nom_evenement(conn)
        # Après les migrations de colonnes (la liaison lit `titres`, qu'elles
        # mettent à niveau) ; n'écrit que les titres pas encore rattachés.
        _migrer_categories_jeu(conn)
        # La reprise de l'annonce unique (clés de `parametres`) AVANT la
        # purge : une annonce reprise est affichable par construction, la
        # purge ne la touche pas ; une annonce expirée n'est pas reprise.
        _migrer_annonce_vers_table(conn)
        _purger_annonce_ecran_salle(conn)
        _seed_emplacements_rangement(conn)
        _seed_categories_signalement(conn)
    finally:
        # On ne ferme que si on a ouvert : ne pas fermer la connexion du test.
        if own_connection:
            conn.close()


# Exécuté quand on lance « python -m app.db » : initialise la base puis confirme.
if __name__ == "__main__":
    init_db()
    print(f"Base initialisée : {get_database_path()}")
