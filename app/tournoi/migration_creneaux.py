"""
Migration de la base tournois vers les CRÉNEAUX (docs/conception-creneaux.md §4).

Une seule fonction publique, `migrer_vers_creneaux(conn)`, qui recopie les
tournois et les éléments de programme en créneaux, puis recrée `inscriptions`
et `rencontres` sur `id_creneau`.

NON BRANCHÉE (lot creneaux-1)
-----------------------------
Rien ne l'appelle encore : ni `init_db`, ni `app/main.py`, ni
`app/formation.py`, ni `app/sauvegarde.py`, ni `deploy/`. Les lecteurs de
`services.py` et `programme.py` lisent encore `tournois`, `programme` et les
anciennes `inscriptions` : la brancher avant de les rebrancher casserait
l'application. Le lot creneaux-2 fait les deux d'un coup. Un test le verrouille
(`tests/test_migration_creneaux.py`, à retirer au lot creneaux-2).

POURQUOI UN MODULE À PART (plutôt que `db.py`)
----------------------------------------------
- `db.py` porte ce qui tourne à CHAQUE démarrage (création, colonnes, premiers
  remplissages) ; cette migration est un geste unique, avec sa propre
  procédure de reconstruction, ses données personnelles à effacer et son
  résumé chiffré : elle mérite son domicile, et sa docstring.
- Le verrou du lot creneaux-1 cherche le NOM de la fonction dans les fichiers
  qui démarrent l'application, dont `db.py` : la définir là l'y ferait
  trouver. Ici, le test peut rester une simple recherche de texte.
- Le module n'importe rien d'`app.main` ni des routes : la migration se teste
  sur une connexion seule.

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
- au lot creneaux-2, `SCHEMA_STATEMENTS` créera `creneaux` (vide) AVANT
  l'appel : sa simple présence ne dirait plus rien, alors que la colonne
  `id_creneau` d'`inscriptions` n'apparaît qu'avec la migration (ou sur une
  base neuve, qui n'a rien à migrer) ;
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
Établie dans le code (docs/conception-creneaux.md §4.2) : le public ne voit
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
from app.tournoi.programme import cle_nom_lieu

# Correspondance ancien `tournois.etat` -> (`etat`, `etat_tournoi`) du créneau.
# Voir la docstring du module et docs/conception-creneaux.md §4.2.
ETATS_TOURNOI_VERS_CRENEAU = {
    "brouillon": ("brouillon", models.ETAT_TOURNOI_DEFAUT),
    "inscriptions": ("publie", "inscriptions"),
    "lance": ("publie", "lance"),
    "termine": ("publie", "termine"),
}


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


def _rattacher_lieu(texte: str | None, lieux: dict[str, int]) -> tuple[int | None, str | None]:
    """
    `(id_lieu, lieu_libre)` pour un ancien texte de lieu : le lieu ACTIF de
    même nom (espaces réduits, casse ignorée), sinon le texte, espaces réduits,
    dans `lieu_libre`. `(None, None)` si le texte est vide.
    """
    cle = cle_nom_lieu(texte)
    if not cle:
        return None, None
    if cle in lieux:
        return lieux[cle], None
    return None, " ".join(texte.split())


def _compter_lieu(resume: dict, id_lieu: int | None, lieu_libre: str | None) -> None:
    if id_lieu is not None:
        resume["lieux_rattaches"] += 1
    elif lieu_libre is not None:
        resume["textes_non_rattaches"] += 1


def _lieux_actifs(conn: sqlite3.Connection) -> dict[str, int]:
    """Clé de nom -> id_lieu des lieux actifs ; à nom égal, le premier dans l'ordre."""
    lieux: dict[str, int] = {}
    for r in conn.execute(
        "SELECT id_lieu, nom FROM lieux_creneaux WHERE actif = 1 ORDER BY ordre, id_lieu"
    ):
        lieux.setdefault(cle_nom_lieu(r["nom"]), r["id_lieu"])
    return lieux


def _copier_tournois(conn: sqlite3.Connection, lieux: dict[str, int], resume: dict) -> None:
    for t in conn.execute("SELECT * FROM tournois ORDER BY id_tournoi").fetchall():
        etat, etat_tournoi = ETATS_TOURNOI_VERS_CRENEAU.get(
            t["etat"], ETATS_TOURNOI_VERS_CRENEAU["brouillon"])
        id_lieu, lieu_libre = _rattacher_lieu(t["emplacement"], lieux)
        conn.execute(
            """
            INSERT INTO creneaux (
                intitule, jeu, age, date_heure, duree_min, joueurs_max,
                inscription_en_ligne, par_equipes, taille_equipe, mode_scoring,
                nb_rondes, bo3, restriction_nombre, date_creation,
                est_tournoi, format, etat, etat_tournoi, id_lieu, lieu_libre,
                ancien_id_tournoi
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?)
            """,
            (t["nom"], t["jeu"], t["age"], t["date_heure"], t["duree_min"], t["nb_places"],
             t["inscription_en_ligne"], t["par_equipes"], t["taille_equipe"], t["mode_scoring"],
             t["nb_rondes"], t["bo3"], t["restriction_nombre"], t["date_creation"],
             "equipes" if t["par_equipes"] else None, etat, etat_tournoi, id_lieu, lieu_libre,
             t["id_tournoi"]),
        )
        resume["creneaux_tournois"] += 1
        _compter_lieu(resume, id_lieu, lieu_libre)


def _copier_programme(conn: sqlite3.Connection, lieux: dict[str, int], resume: dict) -> None:
    for e in conn.execute("SELECT * FROM programme ORDER BY id_element").fetchall():
        id_lieu, lieu_libre = _rattacher_lieu(e["lieu"], lieux)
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
    actuelle = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = ?", (nouvelle,)).fetchone()
    if actuelle is None:
        conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (nouvelle, ligne[0]))
    elif actuelle[0] < ligne[0]:
        conn.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = ?", (ligne[0], nouvelle))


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
        Résumé chiffré, que le lot creneaux-2 journalisera : `faite`,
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
                lieux = _lieux_actifs(conn)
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
