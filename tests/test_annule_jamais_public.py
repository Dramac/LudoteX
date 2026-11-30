"""
Une séance en BROUILLON annulée par un import n'a jamais été montrée au public :
annulée, elle ne l'est pas davantage (ni page, ni agenda, ni écran de salle), et
se rétablit en brouillon. Une séance PUBLIÉE annulée garde son bandeau.
"""

import sqlite3
from datetime import datetime, timedelta

import pytest

from app import auth
from app.services import FUSEAU_LOCAL
from app.tournoi import db as tdb
from app.tournoi import fiche, importation, programme, services
from tests.test_tournoi import client  # noqa: F401  (fixture)

JETON = "jeton-de-test-assez-long-0123456789"


@pytest.fixture
def conn(client):  # noqa: F811
    c = tdb.get_connection()
    yield c
    c.close()


@pytest.fixture
def visiteur(client, monkeypatch):  # noqa: F811
    """Un jeton en vigueur : sans lui, tout le monde est bénévole."""
    monkeypatch.setenv("PRET_TOKEN", JETON)
    client.cookies.clear()
    assert client.get("/creneaux/publier").status_code == 403
    return client


def _seance(conn, tournoi, publie):
    debut = datetime.now(FUSEAU_LOCAL) + timedelta(minutes=45)
    i = fiche.enregistrer(conn, None, fiche.Saisie(
        titre="Surprise", date_heure=debut.strftime("%Y-%m-%dT%H:%M"),
        est_tournoi=tournoi)).id_creneau
    if publie:
        (services if tournoi else programme).changer_etat(
            conn, i, "annonce" if tournoi else "publie")
    return i


def _annuler_par_import(conn, i):
    contexte = importation.Contexte(premier_jour=datetime.now(FUSEAU_LOCAL).date(),
                                    aujourd_hui=datetime.now(FUSEAU_LOCAL).date())
    choix = importation.Choix(annuler={i})
    plan = importation.planifier(conn, [], contexte, choix)
    importation.importer(conn, [], contexte, choix, plan.empreinte)
    assert conn.execute("SELECT etat FROM creneaux WHERE id_creneau = ?", (i,)).fetchone()[0] == "annule"


def _voit(c, i, tournoi):
    genre = "tournoi" if tournoi else "programme"
    vus = {u for u in ("/live/data", "/", "/tournois", "/programme", "/grille")
           if "Surprise" in c.get(u).text}
    if "Surprise" in c.get(f"/{genre}/{i}").text:
        vus.add("page")
    if c.get(f"/{genre}/{i}/agenda.ics").status_code == 200:
        vus.add("ics")
    return vus


@pytest.mark.parametrize("tournoi", [True, False])
def test_brouillon_annule_par_import_reste_invisible(conn, visiteur, tournoi):
    i = _seance(conn, tournoi, publie=False)
    _annuler_par_import(conn, i)
    assert _voit(visiteur, i, tournoi) == set()
    genre = "tournoi" if tournoi else "programme"
    assert visiteur.get(f"/{genre}/{i}").status_code == 404


@pytest.mark.parametrize("tournoi", [True, False])
def test_publie_annule_par_import_garde_son_bandeau(conn, visiteur, tournoi):
    i = _seance(conn, tournoi, publie=True)
    _annuler_par_import(conn, i)
    assert _voit(visiteur, i, tournoi) == {"/live/data", "page", "ics"}


def test_benevole_lit_la_page_d_un_tournoi_masque(conn, visiteur):
    i = _seance(conn, True, publie=False)
    _annuler_par_import(conn, i)
    visiteur.cookies.set(auth.COOKIE_NAME, JETON)
    assert "Annulé" in visiteur.get(f"/tournoi/{i}").text
    gestion = visiteur.get(f"/tournoi/{i}/gerer").text
    assert "le public ne l'a jamais vu" in gestion and "Sa page publique le dit" not in gestion


def test_retablir_rend_un_brouillon(conn):
    i = _seance(conn, True, publie=False)
    _annuler_par_import(conn, i)
    assert services.etat_retabli(conn, i) == "brouillon"
    assert services.retablir_tournoi(conn, i) == "brouillon"
    assert services.get_tournoi(conn, i)["etat"] == "brouillon"


@pytest.mark.parametrize("tournoi", [True, False])
def test_la_marque_ne_survit_pas_a_une_publication(conn, visiteur, tournoi):
    """Rétablie, publiée, puis annulée par le geste : le public l'a vue, il le saura."""
    i = _seance(conn, tournoi, publie=False)
    _annuler_par_import(conn, i)
    if tournoi:
        services.retablir_tournoi(conn, i)
        services.changer_etat(conn, i, "annonce")
        services.annuler_tournoi(conn, i)
    else:
        programme.changer_etat(conn, i, "publie")
        programme.changer_etat(conn, i, "annule")
    assert _voit(visiteur, i, tournoi) == {"/live/data", "page", "ics"}


def test_base_sans_la_colonne_la_recoit_et_garde_tout():
    """Une base de développement de la série : les annulés d'avant restent lisibles."""
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    tdb.init_db(c)
    i = services.creer_tournoi(c, "T")
    c.execute("UPDATE creneaux SET etat = 'annule'")
    c.execute("ALTER TABLE creneaux DROP COLUMN jamais_public")
    c.commit()
    tdb.init_db(c)
    tdb.init_db(c)
    assert services.get_tournoi(c, i)["etat"] == "annule"
    assert c.execute("SELECT jamais_public FROM creneaux").fetchone()[0] == 0
    c.close()
