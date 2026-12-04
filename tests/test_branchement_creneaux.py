"""
Branchement des créneaux (lot creneaux-2) : la migration jouée par `init_db`,
les tournois et le programme lus et écrits dans `creneaux` par un adaptateur
qui garde signatures et clés, les adresses d'avant, l'effacement sur les
octets.

La migration elle-même (contenu, identifiants, tout-ou-rien) est éprouvée
dans `tests/test_migration_creneaux.py`, dont ce fichier reprend la base
d'avant construite par SQL (`creer_base_d_avant`, `peupler_d_avant`).

Voir docs/conception-creneaux.md §4 et §9.
"""

from __future__ import annotations

import ast
import os
import re
import sqlite3
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from app.tournoi import creneaux, migration_creneaux, models, programme
from app.tournoi import db as tournoi_db
from app.tournoi import services as tournoi_services
from tests.test_migration_creneaux import (
    CREE_LE,
    EQUIPE,
    MEMBRE,
    PSEUDO_SEUL,
    _empreinte,
    _ouvrir,
    _tables,
    creer_base_d_avant,
    peupler_d_avant,
)

RACINE = Path(__file__).resolve().parent.parent

TABLES_CRENEAUX = {"creneaux", "creneaux_jeux", "creneaux_publics", "inscriptions",
                   "rencontres"}
TABLES_LISTES = {"types_programme", "publics_programme", "lieux_creneaux"}
ANCIENNES = {"tournois", "programme", "programme_jeux", "programme_publics"}


@pytest.fixture
def chemin(tmp_path, monkeypatch):
    """La base tournois d'un démarrage : `init_db()` sans argument l'ouvre."""
    c = tmp_path / "tournoi.db"
    monkeypatch.setattr(tournoi_db, "get_database_path", lambda: c)
    return c


@pytest.fixture
def migree(chemin):
    """Une base d'avant peuplée, migrée par `init_db()` comme au démarrage."""
    c = creer_base_d_avant(chemin)
    ids = peupler_d_avant(c)
    c.close()
    resume = tournoi_db.init_db()
    conn = tournoi_db.get_connection()
    yield conn, ids, resume
    conn.close()


def _nouvel_id(conn, ancien_element: int) -> int:
    return creneaux.depuis_ancien_element(conn, ancien_element)


# ===========================================================================
# init_db : base neuve, base d'avant, très vieille base
# ===========================================================================
def test_base_neuve_ne_cree_que_les_listes_et_les_creneaux(chemin):
    resume = tournoi_db.init_db()
    assert resume["faite"] is False
    conn = _ouvrir(chemin)
    try:
        assert _tables(conn) - {"sqlite_sequence"} == TABLES_LISTES | TABLES_CRENEAUX
        index = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index' "
                                            "AND name NOT LIKE 'sqlite_%'")}
        assert {"idx_inscriptions_creneau", "idx_rencontres_creneau",
                "idx_creneaux_ancien_element"} <= index
        assert not any("tournoi " in i or i.startswith("idx_programme") for i in index)
        assert "id_creneau" in [r[1] for r in conn.execute("PRAGMA table_info(inscriptions)")]
        empreinte = _empreinte(conn)
    finally:
        conn.close()
    tournoi_db.init_db()  # second démarrage : sans effet
    conn = _ouvrir(chemin)
    try:
        assert _empreinte(conn) == empreinte
    finally:
        conn.close()


def test_base_d_avant_migree_au_demarrage(migree, chemin):
    conn, ids, resume = migree
    assert resume["faite"] is True
    assert (resume["creneaux_tournois"], resume["creneaux_programme"]) == (4, 3)
    assert (resume["inscriptions"], resume["rencontres"]) == (6, 4)
    tables = _tables(conn)
    assert TABLES_CRENEAUX <= tables and ANCIENNES <= tables  # anciennes gardées, non lues
    index = {r[0]: r[1] for r in conn.execute(
        "SELECT name, tbl_name FROM sqlite_master WHERE type = 'index'")}
    # Les anciens index d'inscriptions et de rencontres sont partis avec leurs tables.
    assert "idx_inscriptions_tournoi" not in index and "idx_rencontres_tournoi" not in index
    assert index["idx_inscriptions_creneau"] == "inscriptions"
    assert len(tournoi_services.lister_tournois(conn, inclure_brouillons=True)) == 4
    assert len(programme.lister_elements(conn, inclure_brouillons=True)) == 3
    empreinte = _empreinte(conn)
    assert tournoi_db.init_db()["faite"] is False  # second démarrage : sans effet
    autre = _ouvrir(chemin)
    try:
        assert _empreinte(autre) == empreinte
    finally:
        autre.close()


def test_tres_vieille_base_completee_puis_migree(chemin):
    """
    Une base d'avant le programme, la liste des publics et les lieux, sans
    les colonnes ajoutées au fil des versions (`nb_rondes`, `age`,
    `par_equipes`, `taille_equipe`, `membres`) : `init_db` les ajoute AVANT
    de migrer, la migration les lit.
    """
    c = sqlite3.connect(chemin)
    c.executescript("""
        CREATE TABLE tournois (
            id_tournoi INTEGER PRIMARY KEY AUTOINCREMENT, nom TEXT NOT NULL, jeu TEXT,
            date_heure TEXT, duree_min INTEGER, nb_places INTEGER, emplacement TEXT,
            inscription_en_ligne INTEGER NOT NULL DEFAULT 1,
            etat TEXT NOT NULL DEFAULT 'brouillon', mode_scoring TEXT,
            bo3 INTEGER NOT NULL DEFAULT 0, restriction_nombre INTEGER,
            date_creation TEXT NOT NULL);
        CREATE TABLE inscriptions (
            id_inscription INTEGER PRIMARY KEY AUTOINCREMENT, id_tournoi INTEGER NOT NULL,
            pseudo TEXT NOT NULL, code_desinscription TEXT NOT NULL,
            date_inscription TEXT NOT NULL,
            FOREIGN KEY (id_tournoi) REFERENCES tournois (id_tournoi) ON DELETE CASCADE);
        CREATE TABLE rencontres (
            id_rencontre INTEGER PRIMARY KEY AUTOINCREMENT, id_tournoi INTEGER NOT NULL,
            ronde INTEGER, participant_a INTEGER, participant_b INTEGER,
            score_a INTEGER, score_b INTEGER, resultat TEXT,
            FOREIGN KEY (id_tournoi) REFERENCES tournois (id_tournoi) ON DELETE CASCADE);
        INSERT INTO tournois (nom, etat, date_creation) VALUES ('Vieux tournoi', 'inscriptions',
            '2026-06-01T09:00:00+00:00');
        INSERT INTO inscriptions (id_tournoi, pseudo, code_desinscription, date_inscription)
            VALUES (1, 'Ancien-joueur', 'code-ancien', '2026-06-01T09:00:00+00:00');
    """)
    c.close()
    resume = tournoi_db.init_db()
    assert resume["faite"] is True and resume["inscriptions"] == 1
    conn = tournoi_db.get_connection()
    try:
        t = tournoi_services.get_tournoi(conn, 1)
        assert (t["nom"], t["etat"], t["age"], t["nb_rondes"], t["par_equipes"]) == (
            "Vieux tournoi", "inscriptions", None, None, 0)
        assert [i["pseudo"] for i in tournoi_services.lister_inscriptions(conn, 1)] == [
            "Ancien-joueur"]
        assert len(programme.lister_types(conn)) == 5
    finally:
        conn.close()


# ===========================================================================
# Refus de migration : le démarrage s'arrête, en français, base intacte
# ===========================================================================
def _base_qui_refuse(chemin: Path) -> None:
    """Un élément dont le type a disparu : `foreign_key_check` refusera."""
    c = creer_base_d_avant(chemin)
    ids = peupler_d_avant(c)
    c.execute("PRAGMA foreign_keys = OFF")
    c.execute("UPDATE programme SET id_type = 9999 WHERE id_element = ?", (ids["e_annule"],))
    c.commit()
    c.close()


def test_refus_leve_et_laisse_la_base_intacte(chemin):
    _base_qui_refuse(chemin)
    c = _ouvrir(chemin)
    avant = _empreinte(c)
    c.close()
    with pytest.raises(migration_creneaux.MigrationCreneauxErreur):
        tournoi_db.init_db()
    c = _ouvrir(chemin)
    try:
        assert _empreinte(c) == avant
        assert migration_creneaux.migration_a_faire(c)
    finally:
        c.close()


def test_refus_arrete_le_demarrage_avec_un_message_en_francais(chemin, capsys):
    _base_qui_refuse(chemin)
    with pytest.raises(SystemExit) as arret:
        tournoi_db.init_db_ou_arreter()
    assert arret.value.code == 1
    erreur = capsys.readouterr().err
    assert "LudoteX ne démarre pas" in erreur
    assert "Rien n'a été modifié" in erreur
    assert "avant-mise-a-jour" in erreur
    assert "docs/deploiement.md" in erreur


def test_refus_a_l_etape_4_d_update_sh(tmp_path):
    """`python -m app.tournoi.db` (étape 4 d'update.sh, sous `set -e`) sort en 1, sans trace."""
    base = tmp_path / "tournoi.db"
    _base_qui_refuse(base)
    env = {**os.environ,
           "TOURNOI_DATABASE_PATH": str(base),
           "DATABASE_PATH": str(tmp_path / "pret.db"),
           "PLANNING_DATABASE_PATH": str(tmp_path / "planning.db"),
           "JOURNAL_PATH": str(tmp_path / "journal.log")}
    res = subprocess.run([sys.executable, "-m", "app.tournoi.db"], cwd=RACINE, env=env,
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 1
    assert "LudoteX ne démarre pas" in res.stderr
    assert "Traceback" not in res.stderr
    assert not (tmp_path / "pret.db").exists()  # aucune autre base touchée


def test_le_demarrage_affiche_le_resume_sans_aucun_nom(tmp_path):
    base = tmp_path / "tournoi.db"
    c = creer_base_d_avant(base)
    peupler_d_avant(c)
    c.close()
    env = {**os.environ,
           "TOURNOI_DATABASE_PATH": str(base),
           "DATABASE_PATH": str(tmp_path / "pret.db"),
           "PLANNING_DATABASE_PATH": str(tmp_path / "planning.db"),
           "JOURNAL_PATH": str(tmp_path / "journal.log")}
    res = subprocess.run([sys.executable, "-m", "app.tournoi.db"], cwd=RACINE, env=env,
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    assert "Passage aux créneaux effectué : 4 tournoi(s), 3 élément(s)" in res.stdout
    for nom in (PSEUDO_SEUL, EQUIPE, "Scène", "Coupe"):
        assert nom not in res.stdout


# ===========================================================================
# Restauration d'une sauvegarde d'avant
# ===========================================================================
@pytest.fixture
def trois_bases(tmp_path, monkeypatch):
    from app import db
    from app.planning import db as pdb
    chemins = {n: tmp_path / "vivant" / f"{n}.db" for n in ("pret", "tournoi", "planning")}
    chemins["pret"].parent.mkdir()
    monkeypatch.setattr(db, "get_database_path", lambda: chemins["pret"])
    monkeypatch.setattr(tournoi_db, "get_database_path", lambda: chemins["tournoi"])
    monkeypatch.setattr(pdb, "get_database_path", lambda: chemins["planning"])
    db.init_db()
    tournoi_db.init_db()
    pdb.init_db()
    return chemins


def _zip_avec_tournoi(tmp_path: Path, chemins: dict, tournoi: Path) -> Path:
    archive = tmp_path / "sauvegarde.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("pret-jeux.db", chemins["pret"].read_bytes())
        zf.writestr("tournoi.db", tournoi.read_bytes())
        zf.writestr("planning.db", chemins["planning"].read_bytes())
    return archive


def test_une_sauvegarde_d_avant_restauree_est_migree(trois_bases, tmp_path):
    from app import sauvegarde
    ancienne = tmp_path / "ancienne.db"
    c = creer_base_d_avant(ancienne)
    ids = peupler_d_avant(c)
    c.close()
    sauvegarde.restaurer_zip_sauvegarde(_zip_avec_tournoi(tmp_path, trois_bases, ancienne))
    conn = tournoi_db.get_connection()
    try:
        assert not migration_creneaux.migration_a_faire(conn)
        assert tournoi_services.get_tournoi(conn, ids["t_lance"])["nom"] == "Coupe suisse"
        assert [i["pseudo"] for i in tournoi_services.lister_inscriptions(
            conn, ids["t_inscriptions"])] == [PSEUDO_SEUL]
    finally:
        conn.close()


def test_une_sauvegarde_que_la_migration_refuse_est_refusee_avant_tout(trois_bases, tmp_path):
    from app import sauvegarde
    ancienne = tmp_path / "ancienne.db"
    _base_qui_refuse(ancienne)
    avant = trois_bases["tournoi"].read_bytes()
    with pytest.raises(sauvegarde.ZipInvalide, match="avant les créneaux"):
        sauvegarde.restaurer_zip_sauvegarde(_zip_avec_tournoi(tmp_path, trois_bases, ancienne))
    assert trois_bases["tournoi"].read_bytes() == avant


# ===========================================================================
# Lecteurs : ce que renvoient les services sur une base migrée
# ===========================================================================
def test_les_services_rendent_les_valeurs_d_avant(migree):
    """
    Valeurs attendues écrites en clair : chaque champ que renvoient les
    services vaut ce qu'il valait avant la migration. Seule différence, voulue
    par la migration (lot creneaux-1) : un lieu tapé « scène  » rattaché au
    lieu « Scène » s'affiche sous le nom du lieu.
    """
    conn, ids, _ = migree
    t = tournoi_services.get_tournoi(conn, ids["t_inscriptions"])
    assert t == {
        "id_tournoi": ids["t_inscriptions"], "nom": "Coupe ouverte", "jeu": "Jeu B",
        "age": "10+", "date_heure": "2026-11-14T13:00:00+00:00", "duree_min": 90,
        "nb_places": 8, "emplacement": "Scène", "inscription_en_ligne": 1,
        "etat": "inscriptions", "annule": 0, "masque": 0, "mode_scoring": None, "nb_rondes": None, "bo3": 0,
        "par_equipes": 0, "taille_equipe": None, "restriction_nombre": None,
        "date_creation": CREE_LE,
    }
    brouillon = tournoi_services.get_tournoi(conn, ids["t_brouillon"])
    assert (brouillon["etat"], brouillon["emplacement"], brouillon["date_heure"]) == (
        "brouillon", "Table 9", None)
    lance = tournoi_services.get_tournoi(conn, ids["t_lance"])
    assert (lance["etat"], lance["emplacement"], lance["mode_scoring"], lance["nb_rondes"],
            lance["bo3"], lance["restriction_nombre"], lance["inscription_en_ligne"]) == (
        "lance", "Hall", "ronde_suisse", 2, 1, 16, 0)
    termine = tournoi_services.get_tournoi(conn, ids["t_termine"])
    assert (termine["etat"], termine["par_equipes"], termine["taille_equipe"],
            termine["emplacement"]) == ("termine", 1, 2, None)

    publics = {d["id_tournoi"]: d for d in tournoi_services.lister_tournois(conn)}
    assert set(publics) == {ids["t_inscriptions"], ids["t_lance"], ids["t_termine"]}
    assert publics[ids["t_inscriptions"]]["nb_inscrits"] == 1
    assert publics[ids["t_inscriptions"]]["places_restantes"] == 7
    assert publics[ids["t_lance"]]["phase"] == "en_cours"
    assert publics[ids["t_termine"]]["nb_inscrits"] == 2

    inscrits = tournoi_services.lister_inscriptions(conn, ids["t_termine"])
    assert [(i["pseudo"], i["membres_liste"], i["id_tournoi"]) for i in inscrits] == [
        (EQUIPE, [MEMBRE, "Membre-2"], ids["t_termine"]),
        ("Autre-equipe", ["A", "B"], ids["t_termine"]),
    ]
    assert inscrits[0]["code_desinscription"] == ids["code_equipe"]
    assert tournoi_services.classement_high_score(conn, ids["t_termine"]) == [
        {"rang": 1, "pseudo": EQUIPE, "score": 12},
        {"rang": 2, "pseudo": "Autre-equipe", "score": 7},
    ]
    rondes = tournoi_services.toutes_les_rondes(conn, ids["t_lance"])
    assert [(r["pseudo_a"], r["pseudo_b"], r["bye"]) for r in rondes[0]["rencontres"]] == [
        ("Joueur-1", "Joueur-2", False), ("Joueur-3", None, True)]

    id_publie = _nouvel_id(conn, ids["e_publie"])
    e = programme.get_element(conn, id_publie)
    initiation = next(ty["id_type"] for ty in programme.lister_types(conn)
                      if ty["nom"] == "Initiation")
    assert e == {
        "id_element": id_publie, "intitule": "Initiation", "description": "Pour débuter",
        "id_type": initiation, "date_heure": "2026-11-14T10:00:00+00:00", "duree_min": 60,
        "lieu": "Scène", "jauge": 12, "etat": "publie", "masque": 0, "date_creation": CREE_LE,
    }
    visibles = programme.lister_elements(conn)
    assert [x["intitule"] for x in visibles] == ["Initiation", "Animation annulée"]
    assert [p["nom"] for p in visibles[0]["publics"]] == [
        "Enfants moins de 8 ans", "Enfants 8 ans et plus"]
    assert programme.jeux_element(conn, id_publie) == ["JEU-A", "JEU-B"]
    brouillon_e = programme.get_element(conn, _nouvel_id(conn, ids["e_brouillon"]))
    assert (brouillon_e["etat"], brouillon_e["lieu"]) == ("brouillon", "Loges")

    bilan = tournoi_services.bilan_periode(conn)
    assert bilan["par_etat"] == {
        "brouillon": 0, "annonce": 0, "inscriptions": 1, "lance": 1, "termine": 1, "annule": 0}
    assert (bilan["total"], bilan["sans_date"], bilan["inscrits"], bilan["equipes"]) == (
        3, 1, 4, 2)
    assert programme.compter_publies(conn) == {"publies": 1, "sans_date": 0}


def test_un_tournoi_ne_se_lit_pas_comme_element_et_inversement(migree):
    conn, ids, _ = migree
    assert programme.get_element(conn, ids["t_lance"]) is None
    id_publie = _nouvel_id(conn, ids["e_publie"])
    assert tournoi_services.get_tournoi(conn, id_publie) is None
    # Une écriture visant le mauvais genre ne fait rien.
    programme.modifier_element(conn, ids["t_lance"], intitule="Piège")
    programme.supprimer_element(conn, ids["t_lance"])
    tournoi_services.modifier_tournoi(conn, id_publie, nom="Piège")
    tournoi_services.supprimer_tournoi(conn, id_publie)
    assert tournoi_services.get_tournoi(conn, ids["t_lance"])["nom"] == "Coupe suisse"
    assert programme.get_element(conn, id_publie)["intitule"] == "Initiation"


# ===========================================================================
# États : la combinaison publié + prévu, un tournoi annulé
# ===========================================================================
def test_publie_prevu_se_presente_annonce(chemin):
    tournoi_db.init_db()
    conn = tournoi_db.get_connection()
    try:
        tid = tournoi_services.creer_tournoi(conn, "Prévu", date_heure="2026-11-14T13:00:00+00:00")
        conn.execute("UPDATE creneaux SET etat = 'publie', etat_tournoi = ? WHERE id_creneau = ?",
                     (models.ETAT_TOURNOI_DEFAUT, tid))
        conn.commit()
        assert tournoi_services.get_tournoi(conn, tid)["etat"] == "annonce"
        assert [t["id_tournoi"] for t in tournoi_services.lister_tournois(conn)] == [tid]
        assert tournoi_services.bilan_periode(conn)["par_etat"]["annonce"] == 1
        assert tournoi_services.ical_tournoi(conn, tid) is not None
        assert tournoi_services.changer_etat(conn, tid, "inscriptions") is True
        etat = conn.execute("SELECT etat, etat_tournoi FROM creneaux WHERE id_creneau = ?",
                            (tid,)).fetchone()
        assert tuple(etat) == ("publie", "inscriptions")
    finally:
        conn.close()


def test_ouvrir_les_tournois_du_jour_ne_rouvre_pas_un_annule(chemin):
    from datetime import date
    tournoi_db.init_db()
    conn = tournoi_db.get_connection()
    try:
        quand = "2026-11-14T13:00:00+00:00"
        ouvert = tournoi_services.creer_tournoi(conn, "À ouvrir", date_heure=quand)
        annule = tournoi_services.creer_tournoi(conn, "Annulé", date_heure=quand)
        conn.execute("UPDATE creneaux SET etat = 'annule' WHERE id_creneau = ?", (annule,))
        conn.commit()
        assert tournoi_services.ouvrir_tournois_du_jour(conn, date(2026, 11, 14)) == 1
        assert tournoi_services.get_tournoi(conn, ouvert)["etat"] == "inscriptions"
        assert tournoi_services.get_tournoi(conn, annule)["etat"] == "annule"
    finally:
        conn.close()


# ===========================================================================
# Lieu : rattaché ou libre à l'écriture ; compte d'usage réel
# ===========================================================================
def test_le_lieu_saisi_est_rattache_ou_reste_libre(chemin):
    tournoi_db.init_db()
    conn = tournoi_db.get_connection()
    try:
        scene = programme.creer_entree(conn, "lieux", "Scène", tables=4)
        hall = programme.creer_entree(conn, "lieux", "Hall")
        programme.archiver_entree(conn, "lieux", hall)
        tid = tournoi_services.creer_tournoi(conn, "T", emplacement="  scène ")
        eid = programme.creer_element(conn, "E", lieu="Buvette")
        archive = programme.creer_element(conn, "A", lieu="Hall")

        def lieu(id_c):
            return tuple(conn.execute("SELECT id_lieu, lieu_libre FROM creneaux "
                                      "WHERE id_creneau = ?", (id_c,)).fetchone())

        assert lieu(tid) == (scene, None)
        assert tournoi_services.get_tournoi(conn, tid)["emplacement"] == "Scène"
        assert lieu(eid) == (None, "Buvette")
        assert lieu(archive) == (None, "Hall")  # un lieu archivé n'est pas proposé
        programme.modifier_element(conn, eid, lieu="SCÈNE")
        assert lieu(eid) == (scene, None)
        tournoi_services.modifier_tournoi(conn, tid, emplacement="")
        assert lieu(tid) == (None, None)
        # Renommer le lieu se répercute : les créneaux ne portent que sa clé.
        programme.renommer_entree(conn, "lieux", scene, "Grande scène", tables=4)
        assert programme.get_element(conn, eid)["lieu"] == "Grande scène"
        # Suggestions : les textes restés libres, sans ceux d'un lieu connu
        # (« Hall » est un lieu archivé).
        assert programme.suggestions_lieux(conn) == []
    finally:
        conn.close()


def test_compte_d_usage_des_lieux_et_suppression_refusee(chemin):
    tournoi_db.init_db()
    conn = tournoi_db.get_connection()
    try:
        scene = programme.creer_entree(conn, "lieux", "Scène")
        tid = tournoi_services.creer_tournoi(conn, "T", emplacement="Scène")
        eid = programme.creer_element(conn, "E", lieu="Scène")
        programme.creer_element(conn, "Libre", lieu="Ailleurs")
        (ligne,) = programme.lister_liste(conn, "lieux")
        assert ligne["usage_count"] == 2
        assert programme.supprimer_entree(conn, "lieux", scene) is False
        tournoi_services.modifier_tournoi(conn, tid, emplacement="Ailleurs")
        programme.supprimer_element(conn, eid)
        assert programme.compteur_usage(conn, "lieux", scene) == 0
        assert programme.supprimer_entree(conn, "lieux", scene) is True
        assert programme.suggestions_lieux(conn) == ["Ailleurs"]
    finally:
        conn.close()


def test_ajouter_comme_lieu_rattache_les_creneaux_de_ce_texte(chemin):
    tournoi_db.init_db()
    conn = tournoi_db.get_connection()
    try:
        tid = tournoi_services.creer_tournoi(conn, "T", emplacement="Buvette")
        eid = programme.creer_element(conn, "E", lieu=" buvette ")
        assert programme.suggestions_lieux(conn) == ["Buvette"]
        buvette = programme.creer_entree(conn, "lieux", "Buvette")
        assert programme.suggestions_lieux(conn) == []
        assert programme.compteur_usage(conn, "lieux", buvette) == 2
        assert tournoi_services.get_tournoi(conn, tid)["emplacement"] == "Buvette"
        assert programme.get_element(conn, eid)["lieu"] == "Buvette"
        # Renommer un lieu actif rattache aussi les textes de son nouveau nom.
        programme.creer_element(conn, "Autre", lieu="Bar")
        programme.renommer_entree(conn, "lieux", buvette, "Bar")
        assert programme.compteur_usage(conn, "lieux", buvette) == 3
    finally:
        conn.close()


def test_page_des_lieux_refuse_la_suppression_d_un_lieu_utilise(client):
    from app.tournoi import db as tdb
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    conn = tdb.get_connection()
    try:
        scene = programme.creer_entree(conn, "lieux", "Scène")
        tournoi_services.creer_tournoi(conn, "T", emplacement="Scène")
    finally:
        conn.close()
    page = client.get("/admin/programme-lieux").text
    assert "Scène" in page
    client.post(f"/admin/programme-lieux/{scene}/supprimer", data={"confirmation": "oui"})
    conn = tdb.get_connection()
    try:
        assert programme.get_entree(conn, "lieux", scene) is not None
    finally:
        conn.close()


def _chaines_de_code(fichier: Path) -> list[str]:
    """Les chaînes d'un fichier Python, docstrings et commentaires exclus."""
    arbre = ast.parse(fichier.read_text(encoding="utf-8"))
    docstrings = {id(n.value) for n in ast.walk(arbre)
                  if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
    return [n.value for n in ast.walk(arbre)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and id(n) not in docstrings]


# ===========================================================================
# Duplication : la même chose qu'avant, jamais les portes
# ===========================================================================
def test_la_duplication_ne_recopie_jamais_les_portes(chemin):
    tournoi_db.init_db()
    conn = tournoi_db.get_connection()
    try:
        scene = programme.creer_entree(conn, "lieux", "Scène")
        tid = tournoi_services.creer_tournoi(conn, "T", jeu="Jeu", emplacement="Scène",
                                             nb_places=8, par_equipes=True, taille_equipe=2)
        eid = programme.creer_element(conn, "E", lieu="Buvette", jauge=5)
        conn.execute("UPDATE creneaux SET responsables = 'Camille', consigne_interne = 'clé', "
                     "gagnant = 'Les As'")
        conn.commit()
        programme.archiver_entree(conn, "lieux", scene)
        copie_t = tournoi_services.dupliquer_tournoi(conn, tid)
        copie_e = programme.dupliquer_element(conn, eid)
        for copie in (copie_t, copie_e):
            r = conn.execute("SELECT responsables, consigne_interne, gagnant FROM creneaux "
                             "WHERE id_creneau = ?", (copie,)).fetchone()
            assert tuple(r) == (None, None, None)
        t = tournoi_services.get_tournoi(conn, copie_t)
        assert (t["nom"], t["jeu"], t["nb_places"], t["par_equipes"], t["taille_equipe"],
                t["etat"]) == ("T", "Jeu", 8, 1, 2, "brouillon")
        # Le lieu suit, même archivé depuis (le texte d'avant suivait aussi).
        assert t["emplacement"] == "Scène"
        e = programme.get_element(conn, copie_e)
        assert (e["intitule"], e["lieu"], e["jauge"], e["etat"]) == ("E", "Buvette", 5,
                                                                   "brouillon")
    finally:
        conn.close()


# Où une requête d'écriture peut nommer une porte. `gagnant` : son module (lot
# creneaux-6b). `responsables` et `consigne_interne` (lot creneaux-7, raison du
# changement de ce test) : `interne.py` seul ; la fiche et l'import les écrivent par
# `fiche.ecrire`, dont la requête est bâtie sur les clés vérifiées, sans les nommer.
_ECRIVAINS_DES_PORTES = {"gagnant": {"gagnant.py"},
                         "responsables": {"interne.py"}, "consigne_interne": {"interne.py"}}


def test_aucun_chemin_n_ecrit_les_portes():
    """
    Aucune requête d'écriture de l'application ne nomme une porte hors du schéma
    (`models.py`) et des modules permis ci-dessus ; les services ignorent ces noms
    s'ils arrivent (test suivant).
    """
    fautifs = []
    for fichier in (RACINE / "app").rglob("*.py"):
        if fichier.name == "models.py" and fichier.parent.name == "tournoi":
            continue
        for texte in _chaines_de_code(fichier):
            if re.search(r"\b(INSERT|UPDATE)\b", texte) and any(
                    re.search(rf"\b{p}\b", texte) for p, permis in _ECRIVAINS_DES_PORTES.items()
                    if fichier.name not in permis):
                fautifs.append(f"{fichier.relative_to(RACINE)}: {texte[:60]!r}")
    assert fautifs == []


def test_seul_interne_nomme_les_deux_portes_internes():
    """
    Lot creneaux-7 : hors du schéma, seul `interne.py` écrit les noms `responsables` et
    `consigne_interne` dans du code (une clé, une requête). Les autres modules passent par
    `interne.COLONNES`. Un nouveau lecteur (vue publique, export, `.ics`, écran de salle)
    devrait donc les nommer, et ce test le refuse.
    """
    fautifs = []
    for fichier in (RACINE / "app").rglob("*.py"):
        if fichier.parent.name == "tournoi" and fichier.name in ("models.py", "interne.py"):
            continue
        for texte in _chaines_de_code(fichier):
            if re.fullmatch(r"\s*(responsables|consigne_interne)\s*", texte) or (
                    re.search(r"\b(responsables|consigne_interne)\b", texte)
                    and re.search(r"\b(SELECT|INSERT|UPDATE|FROM|WHERE|SET)\b", texte)):
                fautifs.append(f"{fichier.relative_to(RACINE)}: {texte[:60]!r}")
    assert fautifs == []


def test_les_services_ignorent_les_portes_s_ils_les_recoivent(chemin):
    tournoi_db.init_db()
    conn = tournoi_db.get_connection()
    try:
        tid = tournoi_services.creer_tournoi(conn, "T")
        eid = programme.creer_element(conn, "E")
        tournoi_services.modifier_tournoi(conn, tid, responsables="X", gagnant="Y")
        programme.modifier_element(conn, eid, consigne_interne="Z")
        assert conn.execute("SELECT COUNT(*) FROM creneaux WHERE responsables IS NOT NULL "
                            "OR gagnant IS NOT NULL OR consigne_interne IS NOT NULL"
                            ).fetchone()[0] == 0
    finally:
        conn.close()


# ===========================================================================
# Plus aucune lecture des anciennes tables hors de la migration et du schéma
# ===========================================================================
_ANCIENNES_RE = re.compile(
    r"\b(FROM|INTO|UPDATE|JOIN|TABLE)\s+(IF NOT EXISTS\s+)?"
    r"(tournois|programme|programme_jeux|programme_publics)\b")


def test_plus_aucune_lecture_des_anciennes_tables():
    """
    Hors de `migration_creneaux.py` et des schémas (`models.py`), aucune
    chaîne de l'application ni des scripts ne vise `tournois`, `programme`,
    `programme_jeux`, `programme_publics`, ni la colonne `id_tournoi` des
    inscriptions et rencontres (seuls restent l'alias `AS id_tournoi` et la
    colonne `t.id_tournoi` de la table dérivée `TOURNOIS_SQL`).
    """
    exclus = {RACINE / "app" / "tournoi" / "migration_creneaux.py",
              RACINE / "app" / "tournoi" / "models.py"}
    fautifs = []
    fichiers = list((RACINE / "app").rglob("*.py")) + list((RACINE / "scripts").rglob("*.py"))
    for fichier in fichiers:
        if fichier in exclus:
            continue
        for texte in _chaines_de_code(fichier):
            if not re.search(r"\b(SELECT|INSERT|UPDATE|DELETE|CREATE|ALTER)\b", texte):
                continue
            if _ANCIENNES_RE.search(texte):
                fautifs.append(f"{fichier.relative_to(RACINE)}: {texte[:70]!r}")
            reste = re.sub(r"\b(AS id_tournoi|t\.id_tournoi|ancien_id_tournoi)\b", "", texte)
            if re.search(r"\bid_tournoi\b", reste):
                fautifs.append(f"{fichier.relative_to(RACINE)}: {texte[:70]!r}")
    assert fautifs == []


# ===========================================================================
# Données personnelles : effacement sur les octets (arbitrage 19)
# ===========================================================================
def _octets(chemin: Path) -> bytes:
    wal = chemin.with_name(chemin.name + "-wal")
    return chemin.read_bytes() + (wal.read_bytes() if wal.exists() else b"")


def _vider_le_wal(chemin: Path) -> None:
    """Le point de contrôle que SQLite fait de lui-même tôt ou tard."""
    c = sqlite3.connect(chemin)
    c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    c.close()


def _base_avec_inscrits(chemin: Path) -> dict:
    tournoi_db.init_db()
    conn = tournoi_db.get_connection()
    try:
        tid = tournoi_services.creer_tournoi(conn, "T", par_equipes=False)
        tournoi_services.changer_etat(conn, tid, "inscriptions")
        seul = tournoi_services.inscrire(conn, tid, PSEUDO_SEUL)
        autre = tournoi_services.ajouter_participant(conn, tid, "Retire-Par-Benevole-ZK4")
        equipe_t = tournoi_services.creer_tournoi(conn, "E", par_equipes=True)
        tournoi_services.changer_etat(conn, equipe_t, "inscriptions")
        tournoi_services.inscrire(conn, equipe_t, EQUIPE, [MEMBRE])
    finally:
        conn.close()
    _vider_le_wal(chemin)
    octets = _octets(chemin)
    for pseudo in (PSEUDO_SEUL, "Retire-Par-Benevole-ZK4", EQUIPE, MEMBRE):
        assert pseudo.encode() in octets, pseudo
    return {"tid": tid, "code": seul["code"], "autre": autre["id_inscription"],
            "equipe_t": equipe_t}


def test_desinscription_retrait_et_suppression_effacent_sur_les_octets(chemin):
    ids = _base_avec_inscrits(chemin)
    conn = tournoi_db.get_connection()
    try:
        assert tournoi_services.desinscrire(conn, ids["code"])["ok"]
        tournoi_services.supprimer_participant(conn, ids["autre"])
        tournoi_services.supprimer_tournoi(conn, ids["equipe_t"])  # cascade
    finally:
        conn.close()
    _vider_le_wal(chemin)
    octets = _octets(chemin)
    for pseudo in (PSEUDO_SEUL, "Retire-Par-Benevole-ZK4", EQUIPE, MEMBRE):
        assert pseudo.encode() not in octets, pseudo


def test_contre_epreuve_sans_secure_delete_le_pseudo_reste(chemin):
    """La méthode voit bien un effacement qui ne fait que détacher la ligne."""
    ids = _base_avec_inscrits(chemin)
    conn = tournoi_db.get_connection()
    try:
        conn.execute("PRAGMA secure_delete = OFF")
        conn.execute("DELETE FROM inscriptions WHERE code_desinscription = ?", (ids["code"],))
        conn.commit()
    finally:
        conn.close()
    _vider_le_wal(chemin)
    assert PSEUDO_SEUL.encode() in _octets(chemin)


# ===========================================================================
# Adresses d'avant : redirections et UID des .ics
# ===========================================================================
@pytest.fixture
def client(tmp_path, monkeypatch):
    """TestClient sur trois bases temporaires ; la base tournois est d'AVANT."""
    from app import db
    from app.planning import db as pdb
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    for nom, variable in (("pret", "DATABASE_PATH"), ("tournoi", "TOURNOI_DATABASE_PATH"),
                          ("planning", "PLANNING_DATABASE_PATH")):
        monkeypatch.setenv(variable, str(tmp_path / f"{nom}.db"))
    monkeypatch.setattr(db, "get_database_path", lambda: tmp_path / "pret.db")
    monkeypatch.setattr(tournoi_db, "get_database_path", lambda: tmp_path / "tournoi.db")
    monkeypatch.setattr(pdb, "get_database_path", lambda: tmp_path / "planning.db")
    db.init_db()
    pdb.init_db()
    tournoi_db.init_db()
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app)


@pytest.fixture
def client_d_avant(tmp_path, monkeypatch):
    c = creer_base_d_avant(tmp_path / "tournoi.db")
    ids = peupler_d_avant(c)
    c.close()
    return ids


def test_ancienne_adresse_du_programme_redirige(client_d_avant, client):
    ids = client_d_avant
    conn = tournoi_db.get_connection()
    try:
        nouveau = _nouvel_id(conn, ids["e_publie"])
    finally:
        conn.close()
    assert nouveau != ids["e_publie"]
    r = client.get(f"/programme/{ids['e_publie']}", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == f"/programme/{nouveau}"
    assert "Initiation" in client.get(f"/programme/{ids['e_publie']}").text
    r = client.get(f"/programme/{ids['e_publie']}/agenda.ics", follow_redirects=False)
    assert r.status_code == 301
    assert r.headers["location"] == f"/programme/{nouveau}/agenda.ics"
    # L'UID garde l'ancien identifiant : un abonné ne voit pas de doublon.
    ics = client.get(f"/programme/{nouveau}/agenda.ics").text
    assert f"UID:programme-{ids['e_publie']}-20261114T100000Z@" in ics
    # Un élément d'avant resté brouillon : redirigé, puis introuvable comme avant.
    assert client.get(f"/programme/{ids['e_brouillon']}").status_code == 404


def test_les_tournois_gardent_leur_adresse_et_leur_uid(client_d_avant, client):
    ids = client_d_avant
    r = client.get(f"/tournoi/{ids['t_inscriptions']}", follow_redirects=False)
    assert r.status_code == 200 and "Coupe ouverte" in r.text
    assert PSEUDO_SEUL in r.text
    ics = client.get(f"/tournoi/{ids['t_inscriptions']}/agenda.ics").text
    assert f"UID:tournoi-{ids['t_inscriptions']}-20261114T130000Z@" in ics
    assert "LOCATION:Scène" in ics
    # La fiche d'un tournoi en brouillon répond, comme avant.
    assert client.get(f"/tournoi/{ids['t_brouillon']}").status_code == 200
    # Le lien de désinscription d'avant marche toujours.
    r = client.post("/tournoi/desinscription", data={"code": ids["code_seul"]})
    assert r.status_code == 200 and PSEUDO_SEUL in r.text


def test_une_adresse_de_l_autre_genre_redirige(client):
    conn = tournoi_db.get_connection()
    try:
        tid = tournoi_services.creer_tournoi(conn, "Tournoi neuf")
        eid = programme.creer_element(conn, "Atelier neuf")
        programme.changer_etat(conn, eid, "publie")
    finally:
        conn.close()
    r = client.get(f"/tournoi/{eid}", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == f"/programme/{eid}"
    r = client.get(f"/programme/{tid}", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == f"/tournoi/{tid}"
    r = client.get(f"/tournoi/{eid}/agenda.ics", follow_redirects=False)
    assert r.headers["location"] == f"/programme/{eid}/agenda.ics"
    assert client.get("/tournoi/9999").status_code == 404
    assert client.get("/programme/9999").status_code == 404


def test_un_creneau_neuf_a_un_uid_sur_son_identifiant(chemin):
    tournoi_db.init_db()
    conn = tournoi_db.get_connection()
    try:
        eid = programme.creer_element(conn, "E", date_heure="2026-11-14T10:00:00+00:00")
        assert f"UID:programme-{eid}-20261114T100000Z@" in programme.ical_element(conn, eid)
    finally:
        conn.close()
