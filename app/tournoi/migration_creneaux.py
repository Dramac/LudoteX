"""
Migration de la base tournois vers les CRÉNEAUX (docs/conception-creneaux.md §4).

La fonction principale, `migrer_vers_creneaux(conn)`, recopie les tournois et
les éléments de programme en créneaux, puis recrée `inscriptions` et
`rencontres` sur `id_creneau`.

BRANCHÉE AU DÉMARRAGE (lot creneaux-2)
--------------------------------------
`app.tournoi.db.init_db` l'appelle sur une base d'avant les créneaux, donc au
démarrage du service, par `python -m app.tournoi.db` (étape 4 de
`deploy/update.sh`), par `app/formation.py` et après une restauration
(`app/sauvegarde.py`, qui l'essaie d'abord sur une copie). L'ordre complet de
`init_db` est écrit dans sa docstring. Si la migration refuse, `init_db` lève
`MigrationCreneauxErreur` et le service refuse de démarrer avec un message en
français (`db.MESSAGE_REFUS_MIGRATION`) : lire des créneaux vides sur une
base non migrée afficherait un programme vide, sans un mot.

LE SEUL DOMICILE DES ANCIENNES TABLES
-------------------------------------
Depuis le lot creneaux-2, plus rien ne lit `tournois`, `programme`,
`programme_jeux`, `programme_publics` ni les anciennes `inscriptions` et
`rencontres` hors de ce module et des schémas de `models.py` (un test le
vérifie). Ce module porte donc aussi ce qu'une base d'avant doit recevoir
AVANT d'être migrée : les anciennes tables qui lui manqueraient et les
colonnes ajoutées au fil des versions (`completer_base_d_avant`), et la
reprise de l'ancien texte libre `programme.public_vise`
(`reprendre_publics_saisis`).

POURQUOI UN MODULE À PART (plutôt que `db.py`)
----------------------------------------------
- `db.py` porte ce qui tourne à CHAQUE démarrage (création, premiers
  remplissages) ; cette migration est un geste unique, avec sa propre
  procédure de reconstruction, ses données personnelles à effacer et son
  résumé chiffré : elle mérite son domicile, et sa docstring.
- Le module n'importe rien d'`app.main` ni des routes : la migration se teste
  sur une connexion seule.

IDENTIFIANTS ET ADRESSES (lot creneaux-2)
-----------------------------------------
- Un créneau issu d'un tournoi garde `id_creneau = ancien id_tournoi` :
  `/tournoi/<n>`, les liens de désinscription et tout lien partagé restent
  justes.
- AVANT de recopier le programme, la séquence de `creneaux` est portée au plus
  grand ancien identifiant (tournoi ou élément, existant ou déjà donné puis
  supprimé, d'après `sqlite_sequence`) : tout créneau créé ensuite, élément
  recopié compris, a un identifiant SUPÉRIEUR à tout ancien identifiant. Une
  ancienne adresse `/programme/<n>` désigne donc sans ambiguïté l'ancien
  élément `n` (`ancien_id_element`), et redirige vers son créneau.

PROCÉDURE (reconstruction de tables SQLite)
-------------------------------------------
`PRAGMA foreign_keys` est SANS EFFET à l'intérieur d'une transaction. On le
coupe donc AVANT d'ouvrir la transaction (sinon renommer et supprimer les
anciennes tables déclencherait les cascades), on fait tout sous une seule
`services.transaction(conn)`, on lance `PRAGMA foreign_key_check` avant de
valider (une seule ligne = exception = annulation complète), et on le rétablit
dans un `finally`, quoi qu'il arrive.

IDEMPOTENCE — le critère
------------------------
La migration est faite quand `inscriptions` a une colonne `id_creneau`.
Pourquoi ce critère plutôt que « la table `creneaux` existe » :
- tout se passe dans UNE transaction : une migration interrompue (erreur,
  coupure) ne laisse RIEN, ni `creneaux` ni nouvelle `inscriptions`. Il n'y a
  pas d'état intermédiaire à détecter (prouvé par un test qui provoque une
  erreur au milieu) ;
- `creneaux` peut exister vide avant l'appel (une base retouchée, un
  démarrage interrompu entre deux étapes de `init_db`) : sa simple présence ne
  dirait rien, alors que la colonne `id_creneau` d'`inscriptions`
  n'apparaît qu'avec la migration (ou sur une base neuve, qui n'a rien à
  migrer) ;
- le critère est relu SOUS le verrou d'écriture : deux démarrages simultanés
  (le `python -m app.tournoi.db` d'update.sh et le service) ne migrent pas
  deux fois.
Une base sans table `inscriptions` du tout n'a rien à migrer.

DONNÉES PERSONNELLES
--------------------
Les anciennes `inscriptions` portent des pseudos et des codes. Les garder dans
une table renommée casserait deux promesses de `wiki/Rgpd.md` : la
désinscription et la suppression du tournoi effacent les pseudos ; une copie
survivrait. Après recopie, les anciennes `inscriptions` et `rencontres` sont
donc SUPPRIMÉES (DROP) sous `PRAGMA secure_delete = ON`, qui écrase de zéros
les pages libérées, puis le WAL est vidé dans le fichier (`wal_checkpoint`) :
les anciennes pages ne traînent pas dans le journal d'écriture. `tournois`,
`programme`, `programme_jeux` et `programme_publics` restent, non lus (rien de
personnel) : un retour de version retrouve le programme, mais PERD les
inscriptions (à écrire dans `docs/notes-de-deploiement.md` au lot creneaux-2).

CORRESPONDANCE DES ÉTATS D'UN ANCIEN TOURNOI
--------------------------------------------
Établie dans le code (docs/conception-creneaux.md §4.3) : le public ne voit
jamais un brouillon dans les listes (`/tournois`, frise et « ça commence »
de l'accueil, `/live`, alerte) ; tout autre état y apparaît. La fiche et
l'`.ics` répondent quel que soit l'état. D'où :

    brouillon     -> etat 'brouillon', etat_tournoi 'prevu'
    inscriptions  -> etat 'publie',    etat_tournoi 'inscriptions'
    lance         -> etat 'publie',    etat_tournoi 'lance'
    termine       -> etat 'publie',    etat_tournoi 'termine'

Un état inconnu (base bricolée à la main) est traité comme un brouillon :
masqué plutôt qu'exposé.
"""

from __future__ import annotations

import sqlite3

from app.services import transaction
from app.tournoi import models
# Correspondance des états et règle du lieu : un seul domicile, partagé avec
# l'écriture des tournois et du programme (voir `app/tournoi/creneaux.py`).
from app.tournoi.creneaux import ETATS_TOURNOI_VERS_CRENEAU, lieux_actifs, rattacher_lieu


# Tables que la migration écrit : `foreign_key_check` porte sur elles seules.
# Une anomalie ANCIENNE dans une table gardée et plus lue (un élément de
# `programme` dont le type a disparu) ne doit pas bloquer à elle seule ; sa
# recopie dans `creneaux`, elle, est vue et annule tout.
_TABLES_ECRITES = ("creneaux", "creneaux_jeux", "creneaux_publics", "inscriptions",
                   "rencontres")


class MigrationCreneauxErreur(RuntimeError):
    """La migration a été annulée : la base est restée exactement comme avant."""


def _colonnes(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def migration_a_faire(conn: sqlite3.Connection) -> bool:
    """
    True tant que la base porte l'ancienne `inscriptions` (sur `id_tournoi`).
    False si elle est déjà migrée (`id_creneau` présent) ou sans `inscriptions`.
    """
    colonnes = _colonnes(conn, "inscriptions")
    return bool(colonnes) and "id_creneau" not in colonnes


def _resume_vide(*, faite: bool) -> dict:
    return {
        "faite": faite,
        "creneaux_tournois": 0, "creneaux_programme": 0,
        "inscriptions": 0, "rencontres": 0,
        "inscriptions_ignorees": 0, "rencontres_ignorees": 0,
        "lieux_rattaches": 0, "textes_non_rattaches": 0,
    }


def _compter_lieu(resume: dict, id_lieu: int | None, lieu_libre: str | None) -> None:
    if id_lieu is not None:
        resume["lieux_rattaches"] += 1
    elif lieu_libre is not None:
        resume["textes_non_rattaches"] += 1


def _copier_tournois(conn: sqlite3.Connection, lieux: dict[str, int], resume: dict) -> None:
    for t in conn.execute("SELECT * FROM tournois ORDER BY id_tournoi").fetchall():
        # Seuls les états que l'ancienne table connaissait : la migration ne
        # publie jamais un tournoi que le public ne voyait pas.
        connu = t["etat"] if t["etat"] in models.ETATS_ANCIENNE_TABLE else "brouillon"
        etat, etat_tournoi = ETATS_TOURNOI_VERS_CRENEAU[connu]
        id_lieu, lieu_libre = rattacher_lieu(t["emplacement"], lieux)
        # `id_creneau` = ancien identifiant : les adresses restent justes.
        conn.execute(
            """
            INSERT INTO creneaux (
                id_creneau, intitule, jeu, age, date_heure, duree_min, joueurs_max,
                inscription_en_ligne, par_equipes, taille_equipe, mode_scoring,
                nb_rondes, bo3, restriction_nombre, date_creation,
                est_tournoi, format, etat, etat_tournoi, id_lieu, lieu_libre,
                ancien_id_tournoi
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?)
            """,
            (t["id_tournoi"], t["nom"], t["jeu"], t["age"], t["date_heure"], t["duree_min"],
             t["nb_places"], t["inscription_en_ligne"], t["par_equipes"], t["taille_equipe"],
             t["mode_scoring"], t["nb_rondes"], t["bo3"], t["restriction_nombre"],
             t["date_creation"], "equipes" if t["par_equipes"] else None, etat, etat_tournoi,
             id_lieu, lieu_libre, t["id_tournoi"]),
        )
        resume["creneaux_tournois"] += 1
        _compter_lieu(resume, id_lieu, lieu_libre)


def _plus_grand_ancien_id(conn: sqlite3.Connection) -> int:
    """
    Le plus grand identifiant qu'un tournoi ou un élément de programme a
    porté : existant (`MAX`) ou déjà donné puis supprimé (`sqlite_sequence`,
    qu'AUTOINCREMENT ne fait jamais redescendre). 0 si rien.
    """
    valeurs = [
        conn.execute("SELECT COALESCE(MAX(id_tournoi), 0) FROM tournois").fetchone()[0],
        conn.execute("SELECT COALESCE(MAX(id_element), 0) FROM programme").fetchone()[0],
    ]
    valeurs += [r[0] or 0 for r in conn.execute(
        "SELECT seq FROM sqlite_sequence WHERE name IN ('tournois', 'programme')")]
    return max(valeurs)


def _porter_sequence(conn: sqlite3.Connection, table: str, valeur: int) -> None:
    """Porte le compteur AUTOINCREMENT de `table` à au moins `valeur`."""
    ligne = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = ?", (table,)).fetchone()
    if ligne is None:
        conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (table, valeur))
    elif (ligne[0] or 0) < valeur:
        conn.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = ?", (valeur, table))


def _copier_programme(conn: sqlite3.Connection, lieux: dict[str, int], resume: dict) -> None:
    # AVANT la recopie : tout créneau créé à partir d'ici (élément recopié ou
    # créneau neuf) a un identifiant supérieur à tout ancien identifiant (voir
    # « IDENTIFIANTS ET ADRESSES »).
    _porter_sequence(conn, "creneaux", _plus_grand_ancien_id(conn))
    for e in conn.execute("SELECT * FROM programme ORDER BY id_element").fetchall():
        id_lieu, lieu_libre = rattacher_lieu(e["lieu"], lieux)
        conn.execute(
            """
            INSERT INTO creneaux (
                intitule, description, id_type, date_heure, duree_min, joueurs_max,
                etat, date_creation, est_tournoi, id_lieu, lieu_libre, ancien_id_element
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (e["intitule"], e["description"], e["id_type"], e["date_heure"], e["duree_min"],
             e["jauge"], e["etat"], e["date_creation"], id_lieu, lieu_libre, e["id_element"]),
        )
        resume["creneaux_programme"] += 1
        _compter_lieu(resume, id_lieu, lieu_libre)
    conn.execute(
        "INSERT INTO creneaux_jeux (id_creneau, reference_titre) "
        "SELECT c.id_creneau, pj.reference_titre FROM programme_jeux pj "
        "JOIN creneaux c ON c.ancien_id_element = pj.id_element"
    )
    conn.execute(
        "INSERT INTO creneaux_publics (id_creneau, id_public) "
        "SELECT c.id_creneau, pp.id_public FROM programme_publics pp "
        "JOIN creneaux c ON c.ancien_id_element = pp.id_element"
    )


def _reporter_sequence(conn: sqlite3.Connection, ancienne: str, nouvelle: str) -> None:
    """
    Reporte le compteur AUTOINCREMENT de l'ancienne table sur la nouvelle : un
    identifiant déjà donné puis supprimé (désinscription) n'est jamais redonné,
    comme avant la migration.
    """
    ligne = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = ?", (ancienne,)).fetchone()
    if ligne is None:
        return
    _porter_sequence(conn, nouvelle, ligne[0])


def _recreer_inscriptions_et_rencontres(conn: sqlite3.Connection, resume: dict) -> None:
    """
    Recrée `inscriptions` et `rencontres` sur `id_creneau` en gardant les
    MÊMES identifiants (les rencontres pointent les inscriptions ; les codes de
    désinscription restent valides), puis supprime les anciennes.

    Une ligne dont le tournoi n'existe plus (base passée un jour sans
    `foreign_keys`) n'a pas de créneau : elle n'est pas recopiée, et comptée
    dans le résumé.
    """
    conn.execute("ALTER TABLE inscriptions RENAME TO inscriptions_avant_creneaux")
    conn.execute("ALTER TABLE rencontres RENAME TO rencontres_avant_creneaux")
    conn.execute(models.SCHEMA_INSCRIPTIONS_CRENEAUX)
    conn.execute(models.SCHEMA_RENCONTRES_CRENEAUX)

    cur = conn.execute(
        "INSERT INTO inscriptions (id_inscription, id_creneau, pseudo, membres, "
        "code_desinscription, date_inscription) "
        "SELECT i.id_inscription, c.id_creneau, i.pseudo, i.membres, "
        "i.code_desinscription, i.date_inscription "
        "FROM inscriptions_avant_creneaux i "
        "JOIN creneaux c ON c.ancien_id_tournoi = i.id_tournoi "
        "ORDER BY i.id_inscription"
    )
    resume["inscriptions"] = cur.rowcount
    (total,) = conn.execute("SELECT COUNT(*) FROM inscriptions_avant_creneaux").fetchone()
    resume["inscriptions_ignorees"] = total - cur.rowcount

    # Un participant qui pointe une inscription disparue (base passée sans
    # `foreign_keys`) est remis à vide : c'est ce que promettait la clé
    # (ON DELETE SET NULL), plutôt qu'une migration refusée.
    cur = conn.execute(
        "INSERT INTO rencontres (id_rencontre, id_creneau, ronde, participant_a, "
        "participant_b, score_a, score_b, resultat) "
        "SELECT r.id_rencontre, c.id_creneau, r.ronde, "
        "(SELECT n.id_inscription FROM inscriptions n WHERE n.id_inscription = r.participant_a), "
        "(SELECT n.id_inscription FROM inscriptions n WHERE n.id_inscription = r.participant_b), "
        "r.score_a, r.score_b, r.resultat "
        "FROM rencontres_avant_creneaux r "
        "JOIN creneaux c ON c.ancien_id_tournoi = r.id_tournoi "
        "ORDER BY r.id_rencontre"
    )
    resume["rencontres"] = cur.rowcount
    (total,) = conn.execute("SELECT COUNT(*) FROM rencontres_avant_creneaux").fetchone()
    resume["rencontres_ignorees"] = total - cur.rowcount

    _reporter_sequence(conn, "inscriptions_avant_creneaux", "inscriptions")
    _reporter_sequence(conn, "rencontres_avant_creneaux", "rencontres")

    # Données personnelles : les pages libérées sont écrasées de zéros
    # (`secure_delete`, posé par l'appelant avant la transaction). Les index
    # des anciennes tables partent avec elles.
    conn.execute("DROP TABLE rencontres_avant_creneaux")
    conn.execute("DROP TABLE inscriptions_avant_creneaux")


def migrer_vers_creneaux(conn: sqlite3.Connection) -> dict:
    """
    Migre une base tournois au schéma d'avant les créneaux. Idempotente : sur
    une base déjà migrée (ou sans `inscriptions`), ne fait rien et renvoie un
    résumé à zéro avec `faite = False`.

    Tout ou rien : à la moindre erreur (y compris une ligne signalée par
    `PRAGMA foreign_key_check`), la transaction est annulée, la base reste
    exactement comme avant et `MigrationCreneauxErreur` est levée.

    Args:
        conn: connexion à la base tournois, SANS transaction ouverte
            (`PRAGMA foreign_keys` y serait sans effet).

    Returns:
        Résumé chiffré (affiché par `python -m app.tournoi.db`) : `faite`,
        `creneaux_tournois`, `creneaux_programme`, `inscriptions`,
        `rencontres`, `inscriptions_ignorees`, `rencontres_ignorees` (lignes
        sans tournoi), `lieux_rattaches` (créneaux rattachés à un lieu de la
        liste), `textes_non_rattaches` (créneaux dont l'ancien texte de lieu
        est resté dans `lieu_libre`).
    """
    if not migration_a_faire(conn):
        return _resume_vide(faite=False)
    if conn.in_transaction:
        raise MigrationCreneauxErreur(
            "Une transaction est déjà ouverte : PRAGMA foreign_keys y serait sans effet.")

    resume = _resume_vide(faite=True)
    (secure_delete_avant,) = conn.execute("PRAGMA secure_delete").fetchone()
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("PRAGMA secure_delete = ON")
    try:
        try:
            with transaction(conn):
                # Relu SOUS le verrou d'écriture (voir « IDEMPOTENCE »).
                if not migration_a_faire(conn):
                    return _resume_vide(faite=False)
                conn.execute(models.SCHEMA_LIEUX_CRENEAUX)
                conn.execute(models.SCHEMA_CRENEAUX)
                conn.execute(models.SCHEMA_CRENEAUX_JEUX)
                conn.execute(models.SCHEMA_CRENEAUX_PUBLICS)
                lieux = lieux_actifs(conn)
                _copier_tournois(conn, lieux, resume)
                _copier_programme(conn, lieux, resume)
                _recreer_inscriptions_et_rencontres(conn, resume)
                for index in models.INDEX_CRENEAUX:
                    conn.execute(index)
                anomalies = [a for table in _TABLES_ECRITES
                             for a in conn.execute(f"PRAGMA foreign_key_check({table})")]
                if anomalies:
                    raise MigrationCreneauxErreur(
                        f"{len(anomalies)} référence(s) cassée(s) après recopie "
                        f"(première : table {anomalies[0][0]}) : migration annulée.")
        except MigrationCreneauxErreur:
            raise
        except sqlite3.Error as exc:
            raise MigrationCreneauxErreur(f"Migration annulée : {exc}") from exc
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(f"PRAGMA secure_delete = {int(secure_delete_avant)}")
    # Hors transaction : vide le WAL dans le fichier et le tronque, pour que les
    # anciennes pages (pseudos compris) ne survivent pas dans le journal
    # d'écriture. Sans effet hors WAL ; « occupé » si un lecteur traîne, ce qui
    # ne compromet pas la migration (le prochain checkpoint s'en chargera).
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return resume


# ===========================================================================
# Préparer une base d'avant (appelé par `db.init_db` AVANT la migration)
# ===========================================================================
# Colonnes ajoutées aux anciennes tables après leur première mise en service
# (ALTER TABLE ; les CREATE TABLE IF NOT EXISTS ne le font pas). Une très vieille
# base doit les recevoir AVANT d'être migrée : la recopie les lit. Format :
# (table, colonne, type_sql). Figée : plus rien n'évolue dans ces tables.
COLONNES_AJOUTEES_D_AVANT: tuple[tuple[str, str, str], ...] = (
    ("tournois", "nb_rondes", "INTEGER"),
    ("tournois", "age", "TEXT"),
    ("tournois", "par_equipes", "INTEGER NOT NULL DEFAULT 0"),
    ("tournois", "taille_equipe", "INTEGER"),
    ("inscriptions", "membres", "TEXT"),
)


def completer_base_d_avant(conn: sqlite3.Connection) -> None:
    """
    Donne à une base d'avant les créneaux tout ce que la migration lit : les
    anciennes tables qui lui manqueraient (une base d'avant le programme, ou
    d'avant la liste des publics) et les colonnes ajoutées au fil des
    versions. Idempotent. Ne crée rien sur une base neuve ou déjà migrée :
    l'appelant ne l'appelle que si `migration_a_faire`.
    """
    for instruction in models.SCHEMA_ANCIENNES_TABLES:
        conn.executescript(instruction)
    for table, colonne, type_sql in COLONNES_AJOUTEES_D_AVANT:
        if colonne not in _colonnes(conn, table):
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {colonne} {type_sql}")
    conn.commit()


# Anciennes saisies libres qui voulaient dire « tous les publics » : reprises
# en cochant TOUS les publics par défaut, ce que le filtre comprend (un élément
# tout public doit sortir sous « Familles » comme sous « Ados »).
_TOUT_PUBLIC = {"tout public", "tous publics", "tout-public", "tous public", "tout publics"}


def reprendre_publics_saisis(conn: sqlite3.Connection, ids: dict[str, int], ordre: int) -> None:
    """
    Reprise de l'ancien texte libre `programme.public_vise` dans
    `programme_publics`, au premier remplissage de la liste des publics
    (`db._seed_publics_programme`, qui a déjà inséré les publics par défaut :
    `ids` = nom en minuscules -> id_public, `ordre` = prochaine position).
    Appelée SOUS la transaction de l'appelant, et seulement sur une base
    d'avant : la migration recopie ensuite `programme_publics` dans
    `creneaux_publics`.

    Chaque valeur distincte (casse et espaces ignorés) est rattachée au public
    par défaut de même nom, ou à TOUS les publics par défaut si elle voulait
    dire « tout public », ou sinon devient un public de plus, en fin de liste.
    La colonne `public_vise` n'est pas vidée : un retour à une version
    précédente retrouve ses données intactes.
    """
    defaut = list(ids.values())
    saisies = conn.execute(
        "SELECT id_element, public_vise FROM programme WHERE public_vise IS NOT NULL"
    ).fetchall()
    for id_element, valeur in saisies:
        texte = " ".join(valeur.split())
        cle = texte.casefold()
        if not cle:
            continue
        if cle in _TOUT_PUBLIC:
            cibles = defaut
        else:
            if cle not in ids:
                cur = conn.execute(
                    "INSERT INTO publics_programme (nom, actif, ordre) VALUES (?, 1, ?)",
                    (texte, ordre),
                )
                ids[cle] = cur.lastrowid
                ordre += 1
            cibles = [ids[cle]]
        conn.executemany(
            "INSERT OR IGNORE INTO programme_publics (id_element, id_public) VALUES (?, ?)",
            [(id_element, i) for i in cibles],
        )
