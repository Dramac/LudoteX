"""
L'agenda (.ics) d'un BROUILLON, tournoi ou animation, est « introuvable » pour un
visiteur : il donnait le titre, l'horaire et la description à qui devine l'adresse.
"""

import pytest

from app import auth
from app.tournoi import db as tdb
from app.tournoi import fiche, programme, services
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


def _seance(conn, tournoi):
    return fiche.enregistrer(conn, None, fiche.Saisie(
        titre="Surprise", description="Secret", date_heure="2027-11-13T14:00",
        est_tournoi=tournoi)).id_creneau


def _adresse(i, tournoi):
    return f"/{'tournoi' if tournoi else 'programme'}/{i}/agenda.ics"


@pytest.mark.parametrize("tournoi", [True, False])
def test_brouillon_introuvable_pour_le_visiteur(conn, visiteur, tournoi):
    r = visiteur.get(_adresse(_seance(conn, tournoi), tournoi))
    assert r.status_code == 404
    assert "Surprise" not in r.text and "Secret" not in r.text


@pytest.mark.parametrize("tournoi", [True, False])
def test_brouillon_telechargeable_par_un_benevole(conn, visiteur, tournoi):
    visiteur.cookies.set(auth.COOKIE_NAME, JETON)
    r = visiteur.get(_adresse(_seance(conn, tournoi), tournoi))
    assert r.status_code == 200 and "Surprise" in r.text


@pytest.mark.parametrize("tournoi, etats", [
    (True, ("annonce",)), (True, ("annonce", "inscriptions")), (True, ("annonce", "termine")),
    (False, ("publie",)), (False, ("publie", "annule"))])
def test_les_autres_etats_ne_changent_pas(conn, visiteur, tournoi, etats):
    i = _seance(conn, tournoi)
    service = services if tournoi else programme
    texte = (services.ical_tournoi if tournoi else programme.ical_element)
    uid = next(l for l in texte(conn, i).splitlines() if l.startswith("UID"))
    for etat in etats:
        assert service.changer_etat(conn, i, etat)
    r = visiteur.get(_adresse(i, tournoi))
    assert r.status_code == 200 and uid in r.text


def test_lance_et_annule_ne_changent_pas(conn, visiteur):
    i = _seance(conn, True)
    services.ajouter_participant(conn, i, "A")
    services.changer_etat(conn, i, "annonce")
    assert services.lancer_tournoi(conn, i, "high_score")["ok"]
    assert visiteur.get(_adresse(i, True)).status_code == 200
    assert services.annuler_tournoi(conn, i)
    assert visiteur.get(_adresse(i, True)).status_code == 200


@pytest.mark.parametrize("tournoi", [True, False])
def test_depublier_referme_l_agenda(conn, visiteur, tournoi):
    i = _seance(conn, tournoi)
    service = services if tournoi else programme
    for etat in ("annonce" if tournoi else "publie", "brouillon"):
        assert service.changer_etat(conn, i, etat)
    assert visiteur.get(_adresse(i, tournoi)).status_code == 404


def test_pas_de_bouton_mort_sur_la_page_d_un_tournoi_brouillon(conn, visiteur):
    i = _seance(conn, True)
    assert "agenda.ics" not in visiteur.get(f"/tournoi/{i}").text
    visiteur.cookies.set(auth.COOKIE_NAME, JETON)
    assert "agenda.ics" in visiteur.get(f"/tournoi/{i}").text
    visiteur.cookies.clear()
    services.changer_etat(conn, i, "annonce")
    assert "agenda.ics" in visiteur.get(f"/tournoi/{i}").text


@pytest.mark.parametrize("tournoi", [True, False])
def test_adresse_de_l_autre_genre_ne_contourne_pas(conn, visiteur, tournoi):
    i = _seance(conn, tournoi)
    r = visiteur.get(_adresse(i, not tournoi))          # redirection suivie
    assert r.status_code == 404 and "Surprise" not in r.text
