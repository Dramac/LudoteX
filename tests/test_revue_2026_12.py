"""
Cinq règles tranchées le 2026-12-01 (arbitrages 29, 31, 35, 36 et 38 de la série
créneaux), chacune avec son témoin.
"""

import re
from datetime import datetime, time, timedelta

import pytest

from app import auth
from app.services import FUSEAU_LOCAL
from app.tournoi import importation, programme, services, trame
from tests.test_import_programme import (  # noqa: F401  (fixtures et aides)
    SAMEDI, _champs, _compte, _confirmer, _creer, _deposer, _lu, _regler_date, _tous, _xlsx,
    anonyme, client, conn,
)

JETON = "jeton-de-test-assez-long-0123456789"
DIMANCHE = SAMEDI + timedelta(days=1)


@pytest.fixture
def visiteur(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PRET_TOKEN", JETON)
    client.cookies.clear()
    assert client.get("/creneaux/publier").status_code == 403
    return client


# --- 29 : « Ouvrir les tournois du jour » et la nuit -------------------------
@pytest.mark.parametrize("debut, jour, ouvert", [
    ("2026-11-15T00:30", SAMEDI, True), ("2026-11-15T00:30", DIMANCHE, False),
    ("2026-11-15T05:59", SAMEDI, True), ("2026-11-15T06:00", SAMEDI, False),
    ("2026-11-15T06:00", DIMANCHE, True), ("2026-11-14T14:00", SAMEDI, True)])
def test_ouvrir_le_jour_suit_la_nuit(conn, debut, jour, ouvert):  # noqa: F811
    _creer(conn, est_tournoi=True, date_heure=debut, fin="")
    assert services.ouvrir_tournois_du_jour(conn, jour) == int(ouvert)


@pytest.mark.parametrize("heure, ouvert", [(2, True), (7, False)])
def test_ouvrir_aujourd_hui_apres_minuit(client, conn, monkeypatch, heure, ouvert):  # noqa: F811
    """Dimanche à 2 h, « aujourd'hui » est encore le samedi du programme."""
    import datetime as module

    class Fige(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 11, 15, heure, tzinfo=tz)

    _creer(conn, est_tournoi=True, date_heure="2026-11-15T03:30", fin="")
    monkeypatch.setattr(module, "datetime", Fige)
    client.post("/tournoi/ouvrir-aujourdhui")
    etat = conn.execute("SELECT etat FROM creneaux").fetchone()[0]
    assert etat == ("publie" if ouvert else "brouillon")


# --- 31 : la page d'un tournoi en brouillon ----------------------------------
@pytest.mark.parametrize("suite", ["", "/inscription", "/agenda.ics"])
def test_tournoi_brouillon_introuvable_pour_le_visiteur(conn, visiteur, suite):  # noqa: F811
    i = _creer(conn, titre="Surprise", est_tournoi=True)
    r = visiteur.get(f"/tournoi/{i}{suite}")
    assert r.status_code == 404 and "Surprise" not in r.text


def test_tournoi_brouillon_refuse_l_inscription_sans_se_nommer(conn, visiteur):  # noqa: F811
    i = _creer(conn, titre="Surprise", est_tournoi=True)
    r = visiteur.post(f"/tournoi/{i}/inscription", data={"pseudo": "X"})
    assert r.status_code == 404 and "Surprise" not in r.text
    assert services.compter_inscriptions(conn, i) == 0


def test_tournoi_brouillon_lu_par_un_benevole_et_public_une_fois_annonce(conn, visiteur):  # noqa: F811
    i = _creer(conn, titre="Surprise", est_tournoi=True)
    visiteur.cookies.set(auth.COOKIE_NAME, JETON)
    assert "Surprise" in visiteur.get(f"/tournoi/{i}").text
    visiteur.cookies.clear()
    services.changer_etat(conn, i, "annonce")
    assert "Surprise" in visiteur.get(f"/tournoi/{i}").text
