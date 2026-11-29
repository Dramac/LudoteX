"""
Migration de la base tournois vers les créneaux (lot creneaux-1) :
`app/tournoi/migration_creneaux.py`, écrite et éprouvée ici, NON BRANCHÉE.

Les bases sont construites avec le schéma actuel puis peuplées par les
services existants (pas par SQL à la main), pour rester fidèles à ce qu'une
instance contient vraiment. Seules exceptions, dites sur place : les états
qu'aucun service n'atteint sans passer par d'autres (aucune), et les
anomalies volontaires des tests d'annulation.

Voir docs/conception-creneaux.md §4.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.tournoi import db as tournoi_db
from app.tournoi import migration_creneaux, models, programme
from app.tournoi import services as tournoi_services

RACINE = Path(__file__).resolve().parent.parent

# Pseudos assez singuliers pour être cherchés dans les octets du fichier.
PSEUDO_SEUL = "Zorglubette-XQ7"
EQUIPE = "Les-Hiboux-KW3"
MEMBRE = "Membre-Hibou-PJ9"


# ===========================================================================
# Outils
# ===========================================================================
def _ouvrir(chemin: Path) -> sqlite3.Connection:
    c = sqlite3.connect(chemin)
    c.row_factory = sqlite3.Row
    for pragma in models.PRAGMAS:
        c.execute(pragma)
    return c


def _creer_base_actuelle(chemin: Path, *, avec_lieux: bool = True) -> sqlite3.Connection:
    """
    Base au schéma d'avant les créneaux. `avec_lieux=False` : exactement celui
    d'avant ce lot (sans `lieux_creneaux`), pour éprouver `init_db`.
    """
    c = _ouvrir(chemin)
    if avec_lieux:
        tournoi_db.init_db(c)
    else:
        for instruction in models.SCHEMA_STATEMENTS:
            if instruction is not models.SCHEMA_LIEUX_CRENEAUX:
                c.executescript(instruction)
        c.commit()
    return c


def _empreinte(c: sqlite3.Connection) -> tuple:
    """Schéma complet et toutes les lignes de toutes les tables."""
    schema = tuple(tuple(r) for r in c.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"))
    donnees = []
    for (table,) in c.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name").fetchall():
        lignes = sorted(tuple(r) for r in c.execute(f"SELECT * FROM {table}"))
        donnees.append((table, tuple(map(repr, lignes))))
    return schema, tuple(donnees)


def _tables(c: sqlite3.Connection) -> set[str]:
    return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _colonnes(c: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in c.execute(f"PRAGMA table_info({table})")]


def _peupler(c: sqlite3.Connection) -> dict:
    """
    Une base d'édition réaliste, par les services : lieux, tournois de chaque
    état (individuel, par équipes, sans date), inscrits, rencontres dont un
    bye, éléments de programme de chaque état avec types, publics et jeux.
    """
    ids: dict = {}
    ids["scene"] = programme.creer_entree(c, "lieux", "Scène", tables=4)
    ids["archive"] = programme.creer_entree(c, "lieux", "Hall")
    programme.archiver_entree(c, "lieux", ids["archive"])

    # Tournoi en brouillon, sans date, lieu inconnu de la liste.
    ids["t_brouillon"] = tournoi_services.creer_tournoi(
        c, "Coupe brouillon", jeu="Jeu A", emplacement="  Table   9 ")
    # Tournoi aux inscriptions ouvertes, lieu « scène » (casse et espaces).
    ids["t_inscriptions"] = tournoi_services.creer_tournoi(
        c, "Coupe ouverte", jeu="Jeu B", age="10+", date_heure="2026-11-14T13:00:00+00:00",
        duree_min=90, nb_places=8, emplacement="scène  ", inscription_en_ligne=True)
    tournoi_services.changer_etat(c, ids["t_inscriptions"], "inscriptions")
    ids["code_seul"] = tournoi_services.inscrire(c, ids["t_inscriptions"], PSEUDO_SEUL)["code"]
    # Tournoi lancé en ronde suisse à trois joueurs : un bye.
    ids["t_lance"] = tournoi_services.creer_tournoi(
        c, "Coupe suisse", date_heure="2026-11-14T15:00:00+00:00", emplacement="Hall",
        inscription_en_ligne=False, restriction_nombre=16)
    tournoi_services.changer_etat(c, ids["t_lance"], "inscriptions")
    for p in ("Joueur-1", "Joueur-2", "Joueur-3"):
        tournoi_services.ajouter_participant(c, ids["t_lance"], p)
    assert tournoi_services.lancer_tournoi(c, ids["t_lance"], "ronde_suisse", nb_rondes=2,
                                           bo3=True)["ok"]
    # Tournoi par équipes terminé, en high score.
    ids["t_termine"] = tournoi_services.creer_tournoi(
        c, "Coupe équipes", date_heure="2026-11-15T09:00:00+00:00",
        par_equipes=True, taille_equipe=2)
    tournoi_services.changer_etat(c, ids["t_termine"], "inscriptions")
    ids["code_equipe"] = tournoi_services.inscrire(
        c, ids["t_termine"], EQUIPE, [MEMBRE, "Membre-2"])["code"]
    tournoi_services.ajouter_participant(c, ids["t_termine"], "Autre-equipe", ["A", "B"])
    assert tournoi_services.lancer_tournoi(c, ids["t_termine"], "high_score")["ok"]
    tournoi_services.changer_etat(c, ids["t_termine"], "termine")

    # Programme : un élément par état, types, publics, jeux.
    types = {t["nom"]: t["id_type"] for t in programme.lister_types(c)}
    publics = [p["id_public"] for p in programme.lister_publics(c)]
    ids["e_brouillon"] = programme.creer_element(c, "Atelier brouillon", lieu="Loges")
    ids["e_publie"] = programme.creer_element(
        c, "Initiation", description="Pour débuter", id_type=types["Initiation"],
        date_heure="2026-11-14T10:00:00+00:00", duree_min=60, lieu="SCÈNE",
        publics=publics[:2], jauge=12)
    programme.changer_etat(c, ids["e_publie"], "publie")
    programme.lier_jeu(c, ids["e_publie"], "JEU-A")
    programme.lier_jeu(c, ids["e_publie"], "JEU-B")
    ids["e_annule"] = programme.creer_element(c, "Animation annulée", id_type=types["Animation"])
    programme.changer_etat(c, ids["e_annule"], "publie")
    programme.changer_etat(c, ids["e_annule"], "annule")
    return ids


@pytest.fixture
def base(tmp_path):
    chemin = tmp_path / "tournoi.db"
    c = _creer_base_actuelle(chemin)
    ids = _peupler(c)
    yield chemin, c, ids
    c.close()


# ===========================================================================
# init_db : ce lot n'ajoute QUE lieux_creneaux
# ===========================================================================
def test_init_db_ajoute_seulement_lieux_creneaux(tmp_path):
    c = _creer_base_actuelle(tmp_path / "t.db", avec_lieux=False)
    tournoi_db.init_db(c)  # premiers remplissages, comme un démarrage d'avant
    c.execute("DROP TABLE lieux_creneaux")  # le démarrage d'avant ne l'avait pas
    c.commit()
    id_t = tournoi_services.creer_tournoi(c, "Coupe", emplacement="Scène")
    tournoi_services.changer_etat(c, id_t, "inscriptions")
    tournoi_services.inscrire(c, id_t, PSEUDO_SEUL)
    programme.creer_element(c, "Atelier", lieu="Loges")
    schema_avant, donnees_avant = _empreinte(c)
    tables_avant = _tables(c)

    tournoi_db.init_db(c)
    assert _tables(c) == tables_avant | {"lieux_creneaux"}
    schema_apres, donnees_apres = _empreinte(c)
    # Rien d'autre n'a bougé : mêmes définitions, mêmes lignes.
    nouveautes = {r[1] for r in schema_apres} - {r[1] for r in schema_avant}
    assert nouveautes == {"lieux_creneaux"}
    assert set(schema_avant) <= set(schema_apres)
    assert set(donnees_avant) <= set(donnees_apres)
    assert "id_tournoi" in _colonnes(c, "inscriptions")
    assert not {"creneaux", "creneaux_jeux", "creneaux_publics"} & _tables(c)
    assert programme.lister_liste(c, "lieux", actifs_seulement=False) == []

    # Second appel sans effet.
    empreinte = _empreinte(c)
    tournoi_db.init_db(c)
    assert _empreinte(c) == empreinte
    c.close()


def test_aucune_table_des_creneaux_dans_le_schema_de_demarrage():
    demarrage = "\n".join(models.SCHEMA_STATEMENTS)
    assert "EXISTS creneaux " not in demarrage
    for nom in ("creneaux_jeux", "creneaux_publics", "id_creneau"):
        assert nom not in demarrage


# ===========================================================================
# Migration : contenu
# ===========================================================================
def test_migration_nombres_et_resume(base):
    _, c, ids = base
    (nb_rencontres,) = c.execute("SELECT COUNT(*) FROM rencontres").fetchone()
    resume = migration_creneaux.migrer_vers_creneaux(c)
    assert resume == {
        "faite": True, "creneaux_tournois": 4, "creneaux_programme": 3,
        "inscriptions": 6, "rencontres": nb_rencontres,
        "inscriptions_ignorees": 0, "rencontres_ignorees": 0,
        # « scène  » (tournoi) et « SCÈNE » (élément) ; « Hall » est archivé.
        "lieux_rattaches": 2,
        # « Table 9 », « Hall » (lieu archivé), « Loges ».
        "textes_non_rattaches": 3,
    }
    assert nb_rencontres >= 3
    assert c.execute("SELECT COUNT(*) FROM creneaux").fetchone()[0] == 7


def test_migration_champ_par_champ_des_tournois(base):
    _, c, ids = base
    avant = {r["id_tournoi"]: dict(r) for r in c.execute("SELECT * FROM tournois")}
    migration_creneaux.migrer_vers_creneaux(c)
    creneaux = {r["ancien_id_tournoi"]: dict(r) for r in c.execute(
        "SELECT * FROM creneaux WHERE ancien_id_tournoi IS NOT NULL")}
    assert set(creneaux) == set(avant)
    for id_t, t in avant.items():
        cr = creneaux[id_t]
        assert cr["intitule"] == t["nom"]
        for champ in ("jeu", "age", "date_heure", "duree_min", "inscription_en_ligne",
                      "par_equipes", "taille_equipe", "mode_scoring", "nb_rondes", "bo3",
                      "restriction_nombre", "date_creation"):
            assert cr[champ] == t[champ], champ
        assert cr["joueurs_max"] == t["nb_places"]
        assert cr["est_tournoi"] == 1 and cr["ancien_id_element"] is None
        assert cr["format"] == ("equipes" if t["par_equipes"] else None)
        assert cr["ref"] is None and cr["boites"] is None and cr["gagnant"] is None
        assert cr["responsables"] is None and cr["consigne_interne"] is None
        etat, etat_tournoi = migration_creneaux.ETATS_TOURNOI_VERS_CRENEAU[t["etat"]]
        assert (cr["etat"], cr["etat_tournoi"]) == (etat, etat_tournoi)

    assert creneaux[ids["t_brouillon"]]["date_heure"] is None
    assert (creneaux[ids["t_brouillon"]]["etat"],
            creneaux[ids["t_brouillon"]]["etat_tournoi"]) == ("brouillon", "prevu")
    assert creneaux[ids["t_inscriptions"]]["etat_tournoi"] == "inscriptions"
    assert creneaux[ids["t_lance"]]["etat_tournoi"] == "lance"
    assert creneaux[ids["t_termine"]]["etat_tournoi"] == "termine"
    for id_t in (ids["t_inscriptions"], ids["t_lance"], ids["t_termine"]):
        assert creneaux[id_t]["etat"] == "publie"

    # Lieux : rattaché, libre (texte aux espaces réduits), archivé = libre.
    assert creneaux[ids["t_inscriptions"]]["id_lieu"] == ids["scene"]
    assert creneaux[ids["t_inscriptions"]]["lieu_libre"] is None
    assert creneaux[ids["t_brouillon"]]["id_lieu"] is None
    assert creneaux[ids["t_brouillon"]]["lieu_libre"] == "Table 9"
    assert creneaux[ids["t_lance"]]["lieu_libre"] == "Hall"
    assert creneaux[ids["t_termine"]]["id_lieu"] is None
    assert creneaux[ids["t_termine"]]["lieu_libre"] is None


def test_correspondance_des_etats_couvre_tous_les_etats():
    assert set(migration_creneaux.ETATS_TOURNOI_VERS_CRENEAU) == set(models.ETATS)
    for etat, etat_tournoi in migration_creneaux.ETATS_TOURNOI_VERS_CRENEAU.values():
        assert etat in models.ETATS_CRENEAU
        assert etat_tournoi in models.ETATS_TOURNOI_CRENEAU


def test_migration_champ_par_champ_du_programme(base):
    _, c, ids = base
    avant = {r["id_element"]: dict(r) for r in c.execute("SELECT * FROM programme")}
    jeux_avant = sorted(tuple(r) for r in c.execute("SELECT * FROM programme_jeux"))
    publics_avant = sorted(tuple(r) for r in c.execute("SELECT * FROM programme_publics"))
    migration_creneaux.migrer_vers_creneaux(c)
    creneaux = {r["ancien_id_element"]: dict(r) for r in c.execute(
        "SELECT * FROM creneaux WHERE ancien_id_element IS NOT NULL")}
    assert set(creneaux) == set(avant)
    for id_e, e in avant.items():
        cr = creneaux[id_e]
        for champ in ("intitule", "description", "id_type", "date_heure", "duree_min",
                      "etat", "date_creation"):
            assert cr[champ] == e[champ], champ
        assert cr["joueurs_max"] == e["jauge"]
        assert cr["est_tournoi"] == 0 and cr["etat_tournoi"] is None
        assert cr["ancien_id_tournoi"] is None and cr["format"] is None
    assert creneaux[ids["e_publie"]]["id_lieu"] == ids["scene"]
    assert creneaux[ids["e_brouillon"]]["lieu_libre"] == "Loges"

    traduction = {e: creneaux[e]["id_creneau"] for e in creneaux}
    jeux = sorted(tuple(r) for r in c.execute("SELECT * FROM creneaux_jeux"))
    publics = sorted(tuple(r) for r in c.execute("SELECT * FROM creneaux_publics"))
    assert jeux == sorted((traduction[e], ref) for e, ref in jeux_avant)
    assert publics == sorted((traduction[e], p) for e, p in publics_avant)
    assert len(jeux) == 2 and len(publics) == 2


def test_inscriptions_et_rencontres_gardent_leurs_identifiants(base):
    _, c, ids = base
    insc_avant = {r["id_inscription"]: dict(r) for r in c.execute("SELECT * FROM inscriptions")}
    renc_avant = {r["id_rencontre"]: dict(r) for r in c.execute("SELECT * FROM rencontres")}
    assert any(r["participant_b"] is None for r in renc_avant.values())  # un bye
    migration_creneaux.migrer_vers_creneaux(c)
    vers_creneau = {r["ancien_id_tournoi"]: r["id_creneau"] for r in c.execute(
        "SELECT ancien_id_tournoi, id_creneau FROM creneaux WHERE est_tournoi = 1")}

    insc = {r["id_inscription"]: dict(r) for r in c.execute("SELECT * FROM inscriptions")}
    assert set(insc) == set(insc_avant)
    for i, avant in insc_avant.items():
        assert insc[i]["id_creneau"] == vers_creneau[avant["id_tournoi"]]
        for champ in ("pseudo", "membres", "code_desinscription", "date_inscription"):
            assert insc[i][champ] == avant[champ]

    renc = {r["id_rencontre"]: dict(r) for r in c.execute("SELECT * FROM rencontres")}
    assert set(renc) == set(renc_avant)
    for r, avant in renc_avant.items():
        assert renc[r]["id_creneau"] == vers_creneau[avant["id_tournoi"]]
        for champ in ("ronde", "participant_a", "participant_b", "score_a", "score_b",
                      "resultat"):
            assert renc[r][champ] == avant[champ]

    # Le code de désinscription d'avant retrouve toujours son inscription.
    ligne = c.execute("SELECT pseudo FROM inscriptions WHERE code_desinscription = ?",
                      (ids["code_seul"],)).fetchone()
    assert ligne["pseudo"] == PSEUDO_SEUL


def test_schema_apres_migration(base):
    _, c, _ = base
    migration_creneaux.migrer_vers_creneaux(c)
    assert c.execute("PRAGMA foreign_key_check").fetchall() == []
    assert c.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    tables = _tables(c)
    assert {"creneaux", "creneaux_jeux", "creneaux_publics", "lieux_creneaux"} <= tables
    # Les anciennes inscriptions et rencontres ont disparu, sans copie renommée.
    assert not {t for t in tables if "avant" in t}
    assert "id_tournoi" not in _colonnes(c, "inscriptions")
    assert "id_creneau" in _colonnes(c, "inscriptions")
    assert "id_creneau" in _colonnes(c, "rencontres")
    # Tournois et programme restent, intacts et non lus.
    assert {"tournois", "programme", "programme_jeux", "programme_publics"} <= tables
    # Index : noms neufs, bien attachés aux nouvelles tables (piège des noms).
    index = {r["name"]: r["tbl_name"] for r in c.execute(
        "SELECT name, tbl_name FROM sqlite_master WHERE type = 'index'")}
    assert index["idx_inscriptions_creneau"] == "inscriptions"
    assert index["idx_inscriptions_creneau_code"] == "inscriptions"
    assert index["idx_rencontres_creneau"] == "rencontres"
    assert index["idx_creneaux_ancien_tournoi"] == "creneaux"
    assert index["idx_creneaux_ancien_element"] == "creneaux"
    assert "idx_inscriptions_tournoi" not in index and "idx_rencontres_tournoi" not in index
    # Cascades refaites : supprimer un créneau supprime ses inscriptions.
    id_cr = c.execute("SELECT id_creneau FROM inscriptions LIMIT 1").fetchone()[0]
    c.execute("DELETE FROM creneaux WHERE id_creneau = ?", (id_cr,))
    assert c.execute("SELECT COUNT(*) FROM inscriptions WHERE id_creneau = ?",
                     (id_cr,)).fetchone()[0] == 0
    # Unicité de l'origine.
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("INSERT INTO creneaux (intitule, date_creation, ancien_id_element) "
                  "SELECT 'Doublon', 'x', ancien_id_element FROM creneaux "
                  "WHERE ancien_id_element IS NOT NULL LIMIT 1")


def test_tournois_et_programme_intacts(base):
    _, c, _ = base
    gardees = ("tournois", "programme", "programme_jeux", "programme_publics",
               "types_programme", "publics_programme", "lieux_creneaux")

    def contenu():
        return {t: sorted(tuple(r) for r in c.execute(f"SELECT * FROM {t}")) for t in gardees}

    def definitions():
        return {t: c.execute("SELECT sql FROM sqlite_master WHERE name = ?", (t,)).fetchone()[0]
                for t in gardees}

    avant, defs_avant = contenu(), definitions()
    migration_creneaux.migrer_vers_creneaux(c)
    assert contenu() == avant
    assert definitions() == defs_avant


def test_compteur_autoincrement_reporte(base):
    """Un identifiant d'inscription supprimé n'est pas redonné après migration."""
    _, c, ids = base
    tournoi_services.desinscrire(c, ids["code_seul"])
    (plus_haut,) = c.execute("SELECT seq FROM sqlite_sequence WHERE name = 'inscriptions'"
                             ).fetchone()
    migration_creneaux.migrer_vers_creneaux(c)
    (seq,) = c.execute("SELECT seq FROM sqlite_sequence WHERE name = 'inscriptions'").fetchone()
    assert seq == plus_haut
    cur = c.execute("INSERT INTO inscriptions (id_creneau, pseudo, code_desinscription, "
                    "date_inscription) SELECT id_creneau, 'x', 'y', 'z' FROM creneaux LIMIT 1")
    assert cur.lastrowid == plus_haut + 1


# ===========================================================================
# Données personnelles : aucune copie des pseudos ne survit (octets)
# ===========================================================================
def _octets(chemin: Path) -> bytes:
    wal = chemin.with_name(chemin.name + "-wal")
    return chemin.read_bytes() + (wal.read_bytes() if wal.exists() else b"")


def test_les_pseudos_ne_survivent_pas_dans_les_octets(base):
    """
    Après migration, chaque pseudo n'existe qu'UNE fois dans le fichier (la
    nouvelle `inscriptions`) : l'ancienne table n'en garde aucune copie. Puis
    la désinscription et la suppression du créneau l'effacent pour de bon :
    les deux promesses de wiki/Rgpd.md tiennent. Aucun VACUUM n'est fait :
    `secure_delete` et le checkpoint du WAL suffisent.
    """
    chemin, c, ids = base
    c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    assert _octets(chemin).count(PSEUDO_SEUL.encode()) >= 1

    migration_creneaux.migrer_vers_creneaux(c)
    octets = _octets(chemin)
    for pseudo in (PSEUDO_SEUL, EQUIPE, MEMBRE):
        assert octets.count(pseudo.encode()) == 1, pseudo

    # Désinscription (sous secure_delete, comme le promet wiki/Rgpd.md).
    c.execute("PRAGMA secure_delete = ON")
    c.execute("DELETE FROM inscriptions WHERE code_desinscription = ?", (ids["code_seul"],))
    # Suppression du créneau de l'équipe : la cascade emporte l'inscription.
    c.execute("DELETE FROM creneaux WHERE ancien_id_tournoi = ?", (ids["t_termine"],))
    c.commit()
    c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    octets = _octets(chemin)
    for pseudo in (PSEUDO_SEUL, EQUIPE, MEMBRE):
        assert pseudo.encode() not in octets, pseudo


# ===========================================================================
# Idempotence et tout-ou-rien
# ===========================================================================
def test_second_appel_sans_effet(base):
    _, c, _ = base
    assert migration_creneaux.migrer_vers_creneaux(c)["faite"] is True
    empreinte = _empreinte(c)
    resume = migration_creneaux.migrer_vers_creneaux(c)
    assert resume["faite"] is False and resume["creneaux_tournois"] == 0
    assert _empreinte(c) == empreinte


def test_base_vide_migree_puis_sans_effet(tmp_path):
    c = _creer_base_actuelle(tmp_path / "vide.db")
    resume = migration_creneaux.migrer_vers_creneaux(c)
    assert resume["faite"] is True and resume["creneaux_tournois"] == 0
    assert "creneaux" in _tables(c)
    assert migration_creneaux.migrer_vers_creneaux(c)["faite"] is False
    c.close()


def test_refuse_une_transaction_deja_ouverte(base):
    _, c, _ = base
    c.execute("UPDATE tournois SET nom = nom")  # ouvre une transaction implicite
    assert c.in_transaction
    with pytest.raises(migration_creneaux.MigrationCreneauxErreur):
        migration_creneaux.migrer_vers_creneaux(c)
    c.rollback()
    assert migration_creneaux.migration_a_faire(c)


def test_erreur_au_milieu_laisse_la_base_identique(base, monkeypatch):
    """Panne APRÈS la recopie et la suppression des anciennes tables."""
    chemin, c, _ = base
    avant = _empreinte(c)
    original = migration_creneaux._recreer_inscriptions_et_rencontres

    def en_panne(conn, resume):
        original(conn, resume)
        raise RuntimeError("panne provoquée")

    monkeypatch.setattr(migration_creneaux, "_recreer_inscriptions_et_rencontres", en_panne)
    with pytest.raises(RuntimeError, match="panne provoquée"):
        migration_creneaux.migrer_vers_creneaux(c)
    assert _empreinte(c) == avant
    assert c.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert not c.in_transaction
    # Vu d'une autre connexion aussi : rien n'a été écrit.
    autre = _ouvrir(chemin)
    try:
        assert _empreinte(autre) == avant
        assert migration_creneaux.migration_a_faire(autre)
    finally:
        autre.close()

    # Une fois la panne levée, la migration passe.
    monkeypatch.setattr(migration_creneaux, "_recreer_inscriptions_et_rencontres", original)
    assert migration_creneaux.migrer_vers_creneaux(c)["faite"] is True


def test_reference_cassee_annule_tout(base):
    """
    Un élément dont le type n'existe plus (base passée un jour sans
    `foreign_keys`) : `foreign_key_check` le voit dans `creneaux`, tout est
    annulé. L'anomalie est fabriquée à la main, aucun service ne la produit.
    """
    _, c, ids = base
    c.execute("PRAGMA foreign_keys = OFF")
    c.execute("UPDATE programme SET id_type = 9999 WHERE id_element = ?", (ids["e_annule"],))
    c.commit()
    c.execute("PRAGMA foreign_keys = ON")
    avant = _empreinte(c)
    with pytest.raises(migration_creneaux.MigrationCreneauxErreur, match="creneaux"):
        migration_creneaux.migrer_vers_creneaux(c)
    assert _empreinte(c) == avant
    assert c.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_participant_disparu_remis_a_vide(base):
    """
    Une rencontre qui pointe une inscription disparue (base passée sans
    `foreign_keys`) : la migration fait ce que la clé promettait, ON DELETE
    SET NULL, au lieu de bloquer. Anomalie fabriquée à la main.
    """
    _, c, ids = base
    c.execute("PRAGMA foreign_keys = OFF")
    id_r = c.execute("SELECT id_rencontre FROM rencontres WHERE participant_b IS NOT NULL "
                     "LIMIT 1").fetchone()[0]
    c.execute("UPDATE rencontres SET participant_b = 9999 WHERE id_rencontre = ?", (id_r,))
    c.commit()
    c.execute("PRAGMA foreign_keys = ON")
    assert migration_creneaux.migrer_vers_creneaux(c)["faite"] is True
    assert c.execute("SELECT participant_b FROM rencontres WHERE id_rencontre = ?",
                     (id_r,)).fetchone()[0] is None
    assert c.execute("PRAGMA foreign_key_check").fetchall() == []


# ===========================================================================
# VERROU — à retirer au lot creneaux-2, qui branche la migration.
#
# Tant que les lecteurs de services.py et programme.py lisent l'ancien schéma,
# appeler la migration au démarrage casserait l'application. Ce test échoue si
# son nom apparaît dans un fichier qui démarre l'application.
# ===========================================================================
def test_verrou_migration_non_branchee():
    fichiers = [RACINE / "app" / "tournoi" / "db.py", RACINE / "app" / "main.py",
                RACINE / "app" / "formation.py", RACINE / "app" / "sauvegarde.py"]
    fichiers += [f for f in (RACINE / "deploy").rglob("*") if f.is_file()]
    for fichier in fichiers:
        texte = fichier.read_text(encoding="utf-8", errors="ignore")
        assert "migrer_vers_creneaux" not in texte, fichier
        assert "migration_creneaux" not in texte, fichier
