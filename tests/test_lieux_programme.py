"""
Lieux du programme (série créneaux, lot creneaux-1) : la table
`lieux_creneaux`, sa page d'administration `/admin/programme-lieux` (troisième
liste du patron des types et des publics), le nombre de tables et les
suggestions de reprise des anciens textes de lieu.

Voir docs/conception-creneaux.md §3.1.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from app.admin_menu import ENTREES
from app.tournoi import db as tournoi_db
from app.tournoi import programme
from app.tournoi import services as tournoi_services

MOT_DE_PASSE = "secret-admin-lieux"


# ===========================================================================
# Service — base tournoi temporaire en mémoire
# ===========================================================================
@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    tournoi_db.init_db(c)
    yield c
    c.close()


def _lieu(conn, nom):
    return [l for l in programme.lister_liste(conn, "lieux", actifs_seulement=False)
            if l["nom"] == nom][0]


def test_aucun_lieu_au_depart(conn):
    """Aucun premier remplissage : les lieux sont propres à chaque salle."""
    assert programme.lister_liste(conn, "lieux", actifs_seulement=False) == []


@pytest.mark.parametrize("saisie, attendu", [("", None), ("   ", None), (None, None),
                                             ("1", 1), (" 12 ", 12)])
def test_lire_nombre_tables_accepte(saisie, attendu):
    assert programme.lire_nombre_tables(saisie) == attendu


@pytest.mark.parametrize("saisie", ["0", "-3", "abc", "2.5", "1e3", "²", "١٢"])
def test_lire_nombre_tables_refuse(saisie):
    with pytest.raises(programme.NombreTablesInvalide) as refus:
        programme.lire_nombre_tables(saisie)
    assert "entier" in str(refus.value)


def test_creer_renommer_et_tables(conn):
    id_scene = programme.creer_entree(conn, "lieux", "  Scène   principale ", tables=4)
    programme.creer_entree(conn, "lieux", "Loges")
    scene = programme.get_entree(conn, "lieux", id_scene)
    assert scene["nom"] == "Scène principale" and scene["tables"] == 4
    assert _lieu(conn, "Loges")["tables"] is None

    assert programme.renommer_entree(conn, "lieux", id_scene, "Scène", tables=None)
    scene = programme.get_entree(conn, "lieux", id_scene)
    assert scene["nom"] == "Scène" and scene["tables"] is None
    assert not programme.renommer_entree(conn, "lieux", id_scene, "  ", tables=3)


def test_le_service_refuse_un_nombre_de_tables_nul(conn):
    with pytest.raises(programme.NombreTablesInvalide):
        programme.creer_entree(conn, "lieux", "Scène", tables=0)
    assert programme.lister_liste(conn, "lieux", actifs_seulement=False) == []


def test_archiver_reactiver_ordre_supprimer(conn):
    a = programme.creer_entree(conn, "lieux", "Alpha")
    b = programme.creer_entree(conn, "lieux", "Bravo")
    programme.archiver_entree(conn, "lieux", a)
    assert [l["nom"] for l in programme.lister_liste(conn, "lieux")] == ["Bravo"]
    programme.reactiver_entree(conn, "lieux", a)
    programme.reordonner_liste(conn, "lieux", b, "haut")
    assert [l["nom"] for l in programme.lister_liste(conn, "lieux")] == ["Bravo", "Alpha"]
    # Aucun créneau ne s'y rattache : usage nul, suppression permise.
    assert programme.compteur_usage(conn, "lieux", a) == 0
    assert programme.supprimer_entree(conn, "lieux", a)
    assert programme.get_entree(conn, "lieux", a) is None


def test_seuls_les_creneaux_rattaches_comptent_comme_usage(conn):
    """
    Depuis le lot creneaux-2, un texte égal à un lieu actif est rattaché à ce
    lieu et compte (la suppression est alors refusée, comme pour les types) ;
    un autre texte reste libre et ne compte pas.
    """
    id_scene = programme.creer_entree(conn, "lieux", "Scène")
    tournoi_services.creer_tournoi(conn, "Coupe", emplacement="Scène")
    programme.creer_element(conn, "Atelier", lieu="Scène")
    programme.creer_element(conn, "Ailleurs", lieu="Buvette")
    assert programme.compteur_usage(conn, "lieux", id_scene) == 2
    assert programme.supprimer_entree(conn, "lieux", id_scene) is False


# ===========================================================================
# Suggestions de reprise
# ===========================================================================
def test_suggestions_dedoublonnees_et_filtrees(conn):
    tournoi_services.creer_tournoi(conn, "Coupe A", emplacement="Scène")
    tournoi_services.creer_tournoi(conn, "Coupe B", emplacement="scène  ")
    tournoi_services.creer_tournoi(conn, "Coupe C", emplacement="Table   7")
    tournoi_services.creer_tournoi(conn, "Coupe D", emplacement="   ")
    tournoi_services.creer_tournoi(conn, "Coupe E")
    programme.creer_element(conn, "Atelier", lieu="Loges")
    programme.creer_element(conn, "Démo", lieu="Mezzanine")
    programme.creer_entree(conn, "lieux", "MEZZANINE")

    suggestions = programme.suggestions_lieux(conn)
    assert suggestions == ["Loges", "Scène", "Table 7"]

    # Un lieu archivé de même nom suffit aussi à retirer la suggestion.
    id_loges = programme.creer_entree(conn, "lieux", "loges")
    programme.archiver_entree(conn, "lieux", id_loges)
    assert programme.suggestions_lieux(conn) == ["Scène", "Table 7"]


def test_aucune_suggestion_sur_base_vide(conn):
    assert programme.suggestions_lieux(conn) == []


# ===========================================================================
# Routes — trois bases temporaires
# ===========================================================================
@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "pret.db"))
    monkeypatch.setenv("TOURNOI_DATABASE_PATH", str(tmp_path / "tournoi.db"))
    monkeypatch.setenv("PLANNING_DATABASE_PATH", str(tmp_path / "planning.db"))
    monkeypatch.setenv("ADMIN_PASSWORD", MOT_DE_PASSE)
    from app import admin_auth, db
    from app.planning import db as pdb
    from app.tournoi import db as tdb

    monkeypatch.setattr(admin_auth, "_sessions", {})
    monkeypatch.setattr(admin_auth, "_appareils", {})
    monkeypatch.setattr(db, "get_database_path", lambda: tmp_path / "pret.db")
    monkeypatch.setattr(tdb, "get_database_path", lambda: tmp_path / "tournoi.db")
    monkeypatch.setattr(pdb, "get_database_path", lambda: tmp_path / "planning.db")
    db.init_db()
    tdb.init_db()
    pdb.init_db()

    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def _admin(client):
    client.post("/admin/login", data={"mot_de_passe": MOT_DE_PASSE})


def _lieux_en_base():
    c = tournoi_db.get_connection()
    try:
        return {l["nom"]: l for l in programme.lister_liste(c, "lieux", actifs_seulement=False)}
    finally:
        c.close()


def _journal(chemin, action):
    if not chemin.exists():
        return []
    return [json.loads(l) for l in chemin.read_text(encoding="utf-8").splitlines()
            if l.strip() and json.loads(l).get("action") == action]


def test_page_derriere_la_garde_admin(client):
    for methode, chemin in (("get", "/admin/programme-lieux"),
                            ("post", "/admin/programme-lieux"),
                            ("post", "/admin/programme-lieux/1/renommer"),
                            ("post", "/admin/programme-lieux/1/supprimer")):
        r = getattr(client, methode)(chemin, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/admin"
    assert _lieux_en_base() == {}


def test_lien_dans_le_tableau_de_bord(client):
    _admin(client)
    page = client.get("/admin").text
    assert 'href="/admin/programme-lieux"' in page
    assert page.index("/admin/programme-publics") < page.index("/admin/programme-lieux")


def test_page_vide_et_libelles(client):
    _admin(client)
    page = client.get("/admin/programme-lieux").text
    assert f"<h1>{ENTREES['lieux'].libelle}</h1>" in page
    assert '<label for="tables-nouveau">Nombre de tables</label>' in page
    assert 'inputmode="numeric"' in page
    assert 'aria-describedby="tables-aide"' in page
    assert "Laisser vide si vous ne savez pas." in page
    # Aucune suggestion sur une base vide : la section n'apparaît pas. Liste
    # vide : une phrase plutôt qu'un tableau sans ligne (lot admin-2).
    assert "Ajouter comme lieu" not in page
    assert "<table" not in page and "La liste est vide" in page
    # La colonne d'usage compte tournois et éléments (lot creneaux-2).
    client.post("/admin/programme-lieux", data={"nom": "Scène", "tables": ""})
    assert "<th>Utilisé par</th>" in client.get("/admin/programme-lieux").text


def test_creer_renommer_archiver_supprimer(client, _journal_isole):
    _admin(client)
    r = client.post("/admin/programme-lieux", data={"nom": "Scène", "tables": "37"},
                    follow_redirects=False)
    assert r.status_code == 303
    client.post("/admin/programme-lieux", data={"nom": "Loges", "tables": ""})
    lieux = _lieux_en_base()
    assert lieux["Scène"]["tables"] == 37 and lieux["Loges"]["tables"] is None
    id_scene = lieux["Scène"]["id_lieu"]

    page = client.get("/admin/programme-lieux").text
    assert 'value="37"' in page and "Enregistrer" in page

    client.post(f"/admin/programme-lieux/{id_scene}/renommer",
                data={"nom": "Grande scène", "tables": "41"})
    assert _lieux_en_base()["Grande scène"]["tables"] == 41

    client.post(f"/admin/programme-lieux/{id_scene}/archiver")
    assert "Archivé" in client.get("/admin/programme-lieux").text
    client.post(f"/admin/programme-lieux/{id_scene}/reactiver")
    assert _lieux_en_base()["Grande scène"]["actif"] == 1

    r = client.post(f"/admin/programme-lieux/{id_scene}/supprimer",
                    data={"confirmation": "oui"}, follow_redirects=False)
    assert "supprim" in r.headers["location"]
    assert "Grande scène" not in _lieux_en_base()

    # Journal : trois actions, l'objet est le nom, jamais le nombre de tables.
    cree = _journal(_journal_isole, "programme_lieu_cree")
    modifie = _journal(_journal_isole, "programme_lieu_modifie")
    supprime = _journal(_journal_isole, "programme_lieu_supprime")
    assert [l["objet"] for l in cree] == ["Scène", "Loges"]
    assert modifie[-1]["objet"] == "Grande scène" and modifie[-1]["module"] == "programme"
    assert supprime[-1]["objet"] == "Grande scène" and supprime[-1]["ok"] is True
    for ligne in cree + modifie + supprime:
        assert set(ligne) <= {"t", "qui", "appareil", "module", "action", "objet", "ref", "ok"}
        assert "37" not in ligne["objet"] and "41" not in ligne["objet"]


@pytest.mark.parametrize("saisie", ["0", "-2", "abc"])
def test_ajout_refuse_garde_la_saisie(client, saisie, _journal_isole):
    _admin(client)
    r = client.post("/admin/programme-lieux", data={"nom": "Coin enfants", "tables": saisie})
    assert r.status_code == 400
    assert "doit être un nombre entier" in r.text
    assert 'role="status"' in r.text
    assert 'value="Coin enfants"' in r.text
    assert f'value="{saisie}"' in r.text and 'aria-invalid="true"' in r.text
    assert _lieux_en_base() == {}
    assert _journal(_journal_isole, "programme_lieu_cree") == []


def test_modification_refusee_garde_la_saisie(client):
    _admin(client)
    client.post("/admin/programme-lieux", data={"nom": "Scène", "tables": "3"})
    id_scene = _lieux_en_base()["Scène"]["id_lieu"]
    r = client.post(f"/admin/programme-lieux/{id_scene}/renommer",
                    data={"nom": "Scène A", "tables": "abc"})
    assert r.status_code == 400
    assert 'value="Scène A"' in r.text and 'value="abc"' in r.text
    # Le champ d'ajout, lui, reste vierge.
    assert 'id="nom-nouveau" name="nom" placeholder="ex. Scène" required>' in r.text
    assert _lieux_en_base()["Scène"]["tables"] == 3


def test_suggestion_reprise_en_un_tap(client):
    c = tournoi_db.get_connection()
    try:
        tournoi_services.creer_tournoi(c, "Coupe", emplacement="Scène")
        tournoi_services.creer_tournoi(c, "Coupe 2", emplacement="scène  ")
        programme.creer_element(c, "Atelier", lieu="Loges")
    finally:
        c.close()
    _admin(client)
    page = client.get("/admin/programme-lieux").text
    assert page.count("Ajouter comme lieu</button>") == 2
    assert 'aria-label="Ajouter « Scène » comme lieu"' in page

    client.post("/admin/programme-lieux", data={"nom": "Scène"})
    assert _lieux_en_base()["Scène"]["tables"] is None
    page = client.get("/admin/programme-lieux").text
    assert page.count("Ajouter comme lieu</button>") == 1
    assert 'aria-label="Ajouter « Loges » comme lieu"' in page


def test_types_et_publics_gardent_leur_rendu(client):
    """Le gabarit partagé n'ajoute rien aux deux autres listes."""
    _admin(client)
    for chemin in ("/admin/programme-types", "/admin/programme-publics"):
        page = client.get(chemin).text
        assert "Nombre de tables" not in page and "Ajouter comme lieu" not in page
        assert "<th>Éléments</th>" in page and ">Renommer</button>" in page
