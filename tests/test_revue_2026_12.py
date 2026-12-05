"""
Cinq règles tranchées le 2026-12-01 (arbitrages 29, 31, 35, 36 et 38 de la série
créneaux), chacune avec son témoin.
"""

import re
from datetime import datetime, time, timedelta

import pytest

from tests.conftest import ouvrir_tournois_du_jour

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
    ouvrir_tournois_du_jour(client)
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


# --- 35 : vider le Jour d'une séance engagée ---------------------------------
def _engager(conn, i, par):  # noqa: F811
    if par == "inscription":
        conn.execute("INSERT INTO inscriptions (id_creneau, pseudo, code_desinscription, "
                     "date_inscription) VALUES (?, 'P', 'c', '2026-11-01')", (i,))
    elif par == "rencontre":
        conn.execute("INSERT INTO rencontres (id_creneau, ronde) VALUES (?, 1)", (i,))
    conn.commit()


@pytest.mark.parametrize("par, corriger", [("inscription", 1), ("rencontre", 1), (None, 0)])
def test_import_vider_le_jour(client, conn, par, corriger):  # noqa: F811
    i = _creer(conn, est_tournoi=True)
    _engager(conn, i, par)
    avant = _tous(conn)
    page = _deposer(client, _xlsx([trame.ref(i), "Séance", "", "", ""])).text
    assert _compte(page)["corriger"] == corriger
    assert _compte(page)["modifies"] == 1 - corriger
    if corriger:
        r = client.post("/admin/creneaux/importer/confirmer?action=importer",
                        data={n: v for n, v, t, _ in _champs(page) if t != "checkbox"})
        assert r.status_code == 409 and _tous(conn) == avant
        page = _confirmer(client, page, action="verifier", remplacer={
            "l0-jour": "14/11/2026", "l0-debut": "14:00", "l0-fin": "16:00"}).text
        assert _compte(page)["inchanges"] == 1


def test_import_sans_colonne_jour_garde_la_date(client, conn):  # noqa: F811
    i = _creer(conn, est_tournoi=True)
    _engager(conn, i, "inscription")
    avant = _lu(conn, i)["date_heure"]
    r = _deposer(client, _xlsx([trame.ref(i), "Autre titre", time(14, 0)],
                               entetes=("Réf", "Titre", "Début")))
    assert importation.ERREUR_SANS_DATE not in r.text
    assert _lu(conn, i)["date_heure"] == avant


# --- 36 : Entrée sur l'écran Ranger ------------------------------------------
def test_ranger_entree_ne_range_rien(client):  # noqa: F811
    page = client.get("/admin/rangement/ranger?tous=1").text
    formulaire = page.split('id="form-ranger"', 1)
    balise = formulaire[0].rsplit("<form", 1)[1] + formulaire[1].split(">", 1)[0]
    assert "event.key === 'Enter'" in balise and "preventDefault" in balise
    # Sans JavaScript, le premier bouton (celui d'Entrée) ne porte aucune portée.
    premier = re.search(r"<button[^>]*>", formulaire[1].split("</form>")[0])[0]
    assert 'type="submit"' in premier and "name=" not in premier and "value=" not in premier
    r = client.post("/admin/rangement/ranger/appliquer", data={"emplacement_texte": "X"},
                    follow_redirects=False)
    assert "msg=portee_inconnue" in r.headers["location"]


# --- 38 : « Tout publier » et l'édition en cours -----------------------------
def _edition(conn):  # noqa: F811
    _regler_date(datetime.now(FUSEAU_LOCAL).date().isoformat())
    auj = datetime.now(FUSEAU_LOCAL)
    f = "%Y-%m-%dT%H:%M"
    return (_creer(conn, titre="Neuve", date_heure=(auj + timedelta(days=1)).strftime(f), fin=""),
            _creer(conn, titre="Vieille", date_heure=(auj - timedelta(days=300)).strftime(f), fin=""),
            _creer(conn, titre="Sans date", date_heure="", fin=""))


def _etats(conn):  # noqa: F811
    return {r["intitule"]: r["etat"] for r in conn.execute("SELECT intitule, etat FROM creneaux")}


def test_tout_publier_se_limite_a_l_edition(client, conn):  # noqa: F811
    neuve, vieille, sans = _edition(conn)
    assert "Tout publier (2)" in client.get("/programme/gestion").text
    page = client.get("/programme/gestion/en-lot?vers=publie").text
    assert "Neuve" in page and "Sans date" in page and "Vieille" not in page
    # Un identifiant d'une édition passée glissé dans l'envoi est ignoré.
    client.post("/programme/gestion/en-lot",
                data={"vers": "publie", "ids": [str(neuve), str(vieille), str(sans)]})
    assert _etats(conn) == {"Neuve": "publie", "Vieille": "brouillon", "Sans date": "publie"}


def test_une_vieille_seance_se_publie_encore_seule_et_se_depublie_en_lot(client, conn):  # noqa: F811
    _, vieille, _ = _edition(conn)
    assert programme.changer_etat(conn, vieille, "publie")
    client.post("/programme/gestion/en-lot", data={"vers": "brouillon", "ids": [str(vieille)]})
    assert _etats(conn)["Vieille"] == "brouillon"


def test_tout_publier_dit_ce_qu_il_laisse(client, conn):  # noqa: F811
    _edition(conn)
    assert "édition passée" in client.get("/programme/gestion").text
