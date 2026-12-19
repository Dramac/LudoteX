"""
Le tournoi ANNONCÉ (lot creneaux-4c) : publié, visible du public, inscriptions
pas ouvertes ; et la publication groupée du programme, tournois compris.

Décision du 2026-11-30 (arbitrage 24) : le bureau annonce ses tournois et inscrit
sur une liste papier. Un tournoi annoncé n'expose aucun pseudo et n'accepte
aucune inscription publique.
"""

from __future__ import annotations

import itertools
import re
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from html import unescape

import pytest

from app import modules, organisation, services as pret
from app.services import FUSEAU_LOCAL
from app.tournoi import creneaux, fiche, models, programme, publication, services, trame
from app.tournoi.grille import jour_de_programme
from tests.outils_horloge import HEURES_PIEGES, IDS_HEURES, figer_horloge
from tests.test_import_programme import (  # noqa: F401 (fixtures réutilisées)
    _confirmer, _creer, _deposer, _lu, _regler, _tous, _xlsx, anonyme, client, conn)

PSEUDO = "Zebulon-Le-Discret"
MEMBRE = "Membre-Discret"
REFERENCE = date(2026, 11, 14)


def _dans(minutes: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


def _tournoi(conn, nom="Catan", etat="annonce", **champs) -> int:
    t = services.creer_tournoi(conn, nom, **{"date_heure": _dans(30), **champs})
    _forcer(conn, t, etat)
    return t


def _forcer(conn, t, etat):
    services._ecrire_etat(conn, t, etat)
    conn.commit()


def _couple(conn, t, etat, etat_tournoi):
    conn.execute("UPDATE creneaux SET etat = ?, etat_tournoi = ? WHERE id_creneau = ?",
                 (etat, etat_tournoi, t))
    conn.commit()


@pytest.fixture
def visiteur(client, monkeypatch):
    """Un visiteur sans jeton ni session, sur la même instance."""
    from fastapi.testclient import TestClient
    from app.main import app
    pret_conn = __import__("app.db", fromlist=["x"]).get_connection()
    pret.ecrire_parametre(pret_conn, "evenement_date",
                          datetime.now(FUSEAU_LOCAL).date().isoformat())
    pret_conn.commit()
    pret_conn.close()
    # Sans jeton configuré, l'écriture est ouverte à tous : un vrai visiteur
    # suppose un jeton, qu'il n'a pas.
    monkeypatch.setenv("PRET_TOKEN", "jeton-que-le-visiteur-n-a-pas")
    return TestClient(app)


@pytest.fixture(params=HEURES_PIEGES, ids=IDS_HEURES)
def horloge(request, monkeypatch):
    """L'heure qu'il est, figée de part et d'autre de minuit (voir outils_horloge)."""
    ici = datetime.combine(REFERENCE, time(*request.param), FUSEAU_LOCAL)
    # Le menu aussi : il décide, pour un visiteur, s'il reste une séance à
    # venir, et l'accueil reprend sa réponse (lot accueil-2).
    from app import menu
    figer_horloge(monkeypatch, ici, services, programme, menu)
    return ici


def _dans_figee(horloge, minutes: float) -> str:
    return (horloge + timedelta(minutes=minutes)).astimezone(timezone.utc).isoformat()


@pytest.fixture
def lignes(monkeypatch):
    from app.tournoi import routes_creneaux
    notees = []
    monkeypatch.setattr(routes_creneaux.journal, "journaliser",
                        lambda request, module, action, **k: notees.append((module, action, k)))
    return notees


# ===========================================================================
# La correspondance, dans les deux sens
# ===========================================================================
COUPLES = list(itertools.product((*models.ETATS_CRENEAU, "bizarre"),
                                 (*models.ETATS_TOURNOI_CRENEAU, None, "bizarre")))


def test_tout_etat_a_un_couple_un_libelle_et_une_transition():
    etats = set(models.ETATS)
    assert set(creneaux.ETATS_TOURNOI_VERS_CRENEAU) == etats
    assert set(services.TRANSITIONS) == etats
    assert set(organisation.LIBELLES_ETATS_TOURNOI) == etats
    assert organisation.LIBELLES_ETATS_TOURNOI["annonce"] == "Annoncé"
    assert creneaux.ETATS_TOURNOI_VERS_CRENEAU["annonce"] == ("publie", "prevu")
    couples = list(creneaux.ETATS_TOURNOI_VERS_CRENEAU.values())
    assert len(set(couples)) == len(couples)


@pytest.mark.parametrize("etat, etat_tournoi", COUPLES)
def test_aucun_couple_sans_reponse(conn, etat, etat_tournoi):
    t = _tournoi(conn, etat="brouillon")
    _couple(conn, t, etat, etat_tournoi)
    attendu = {("publie", "prevu"): "annonce", ("publie", "inscriptions"): "inscriptions",
               ("publie", "lance"): "lance", ("publie", "termine"): "termine",
               **{("annule", d): "annule" for d in models.ETATS_TOURNOI_CRENEAU},
               }.get((etat, etat_tournoi), "brouillon")
    assert services.get_tournoi(conn, t)["etat"] == attendu
    assert bool(services.lister_tournois(conn)) is (attendu not in ("brouillon", "annule"))


@pytest.mark.parametrize("etat", models.ETATS)
def test_ce_qui_est_ecrit_se_relit(conn, etat):
    assert services.get_tournoi(conn, _tournoi(conn, etat=etat))["etat"] == etat


# ===========================================================================
# Transitions : la table complète
# ===========================================================================
PERMISES = {
    ("brouillon", "annonce"), ("brouillon", "inscriptions"),
    ("annonce", "brouillon"), ("annonce", "inscriptions"), ("annonce", "lance"),
    ("annonce", "termine"),
    ("inscriptions", "annonce"), ("inscriptions", "brouillon"), ("inscriptions", "lance"),
    ("inscriptions", "termine"), ("lance", "termine"),
}


@pytest.mark.parametrize("de, vers", list(itertools.product(models.ETATS, models.ETATS)))
def test_table_des_transitions(conn, de, vers):
    t = _tournoi(conn, etat="annonce")
    services.ajouter_participant(conn, t, PSEUDO)      # refusé sur un annulé
    _forcer(conn, t, de)
    permise = (de, vers) in PERMISES
    assert (vers in services.TRANSITIONS[de]) is permise
    assert services.changer_etat(conn, t, vers) is permise
    assert services.get_tournoi(conn, t)["etat"] == (vers if permise else de)
    assert services.compter_inscriptions(conn, t) == 1


@pytest.mark.parametrize("etat, accepte", [
    ("brouillon", False), ("annonce", True), ("inscriptions", True), ("lance", False),
    ("termine", False)])
def test_lancer_depuis_chaque_etat(conn, etat, accepte):
    t = _tournoi(conn, etat=etat)
    services.ajouter_participant(conn, t, PSEUDO)
    assert services.lancer_tournoi(conn, t, "high_score")["ok"] is accepte


def test_annonce_liste_papier_lance_score(client, conn):
    """Un bénévole ajoute les inscrits du papier, lance et note, sans ouvrir."""
    t = _tournoi(conn)
    for nom in ("Ada", "Bob"):
        client.post(f"/tournoi/{t}/participant", data={"pseudo": nom})
    page = client.get(f"/tournoi/{t}/gerer").text
    assert "État : Annoncé" in page and "Lancer le tournoi" in page
    client.post(f"/tournoi/{t}/lancer", data={"mode_scoring": "high_score"})
    assert services.get_tournoi(conn, t)["etat"] == "lance"
    ids = [i["id_inscription"] for i in services.lister_inscriptions(conn, t)]
    services.enregistrer_scores_high_score(conn, t, {ids[0]: 3, ids[1]: 9})
    assert services.classement_high_score(conn, t)[0]["pseudo"] == "Bob"


def test_boutons_de_la_page_de_gestion(client, conn):
    t = _tournoi(conn, etat="brouillon")
    page = client.get(f"/tournoi/{t}/gerer").text
    assert "Annoncer au public" in page and "Ouvrir les inscriptions" in page
    assert "Retirer de l'annonce" not in page
    client.post(f"/tournoi/{t}/etat", data={"etat": "annonce"})
    page = client.get(f"/tournoi/{t}/gerer").text
    assert "Retirer de l'annonce" in page and "Annoncer au public" not in page
    assert "Ouvrir les inscriptions" in page and "Terminer le tournoi" in page
    client.post(f"/tournoi/{t}/etat", data={"etat": "inscriptions"})
    page = client.get(f"/tournoi/{t}/gerer").text
    assert "Fermer les inscriptions (rester annoncé)" in page
    assert "Fermer les inscriptions (brouillon)" in page


# ===========================================================================
# Aucune inscription publique, aucun pseudo
# ===========================================================================
@pytest.mark.parametrize("en_ligne", [True, False])
@pytest.mark.parametrize("etat", ["annonce"])
def test_inscription_publique_refusee(visiteur, conn, etat, en_ligne):
    t = _tournoi(conn, etat=etat, inscription_en_ligne=en_ligne)
    assert services.inscription_ouverte(conn, services.get_tournoi(conn, t)) is False
    assert services.inscrire(conn, t, PSEUDO) == {"ok": False, "raison": "fermee"}
    r = visiteur.get(f"/tournoi/{t}/inscription", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/tournoi/{t}"
    r = visiteur.post(f"/tournoi/{t}/inscription", data={"pseudo": PSEUDO})
    assert r.status_code == 400
    assert f'action="/tournoi/{t}/inscription"' not in r.text
    assert f'href="/tournoi/{t}"' in r.text
    assert services.compter_inscriptions(conn, t) == 0
    assert f'/tournoi/{t}/inscription' not in visiteur.get(f"/tournoi/{t}").text


@pytest.mark.parametrize("etat, visibles", [
    ("brouillon", False), ("annonce", False), ("inscriptions", True), ("lance", True)])
def test_pseudos_de_la_page_publique(visiteur, client, conn, etat, visibles):
    t = _tournoi(conn, etat=etat, par_equipes=True, taille_equipe=2)
    services.ajouter_participant(conn, t, PSEUDO, [MEMBRE, "Autre"])
    for lecteur in (visiteur, client):
        page = lecteur.get(f"/tournoi/{t}").text
        assert (PSEUDO in page) is visibles
        assert MEMBRE not in page
    assert "<dd>1</dd>" in re.sub(r"\s+", "", page)      # le nombre, lui, est dit
    # Lot creneaux-6c : la liste est sur l'écran des inscrits, plus sur la gestion.
    assert PSEUDO in client.get(f"/tournoi/{t}/inscrits").text


def test_aucun_pseudo_dans_aucune_page_publique(visiteur, conn):
    t = _tournoi(conn, nb_places=8)
    services.ajouter_participant(conn, t, PSEUDO)
    for adresse in ("/tournois", f"/tournoi/{t}", "/", "/live", "/live/data",
                    f"/tournoi/{t}/agenda.ics", "/programme"):
        assert PSEUDO not in visiteur.get(adresse).text


def test_refermer_les_inscriptions_masque_les_pseudos_et_les_garde(visiteur, conn):
    t = _tournoi(conn, etat="inscriptions")
    code = services.inscrire(conn, t, PSEUDO)["code"]
    assert PSEUDO in visiteur.get(f"/tournoi/{t}").text
    assert services.changer_etat(conn, t, "annonce")
    assert PSEUDO not in visiteur.get(f"/tournoi/{t}").text
    # La désinscription par code reste ouverte.
    visiteur.post("/tournoi/desinscription", data={"code": code})
    assert services.compter_inscriptions(conn, t) == 0


def test_termine_sans_avoir_ete_lance_ne_montre_aucun_pseudo(visiteur, conn):
    """« Terminer » un tournoi annoncé ne publie pas les noms de la liste papier."""
    t = _tournoi(conn)
    services.ajouter_participant(conn, t, PSEUDO)
    assert services.changer_etat(conn, t, "termine")
    assert PSEUDO not in visiteur.get(f"/tournoi/{t}").text


# ===========================================================================
# Chaque lecteur public
# ===========================================================================
def test_liste_et_page(visiteur, conn):
    t = _tournoi(conn)
    page = visiteur.get("/tournois").text
    assert "À venir" in page and "Catan" in page and "Annoncé" in page
    page = visiteur.get(f"/tournoi/{t}").text
    assert "Annoncé" in page
    assert services.phase("annonce") == "a_venir"


@pytest.mark.parametrize("en_ligne, reserve, phrase", [
    (True, False, "L'inscription en ligne est prévue ; elle n'est pas encore ouverte."),
    (False, False, "Pas d'inscription en ligne : adressez-vous à un bénévole, sur place."),
    (True, True, "Inscriptions auprès d'un bénévole, sur place."),
])
def test_ce_que_dit_la_page(visiteur, conn, monkeypatch, en_ligne, reserve, phrase):
    from app.tournoi import routes
    monkeypatch.setattr(routes, "inscription_tournoi_reservee", lambda: reserve)
    t = _tournoi(conn, inscription_en_ligne=en_ligne)
    assert phrase in " ".join(visiteur.get(f"/tournoi/{t}").text.split())


def test_accueil(horloge, visiteur, conn):
    # L'accueil montre les deux jours de l'événement à partir de sa date :
    # celle du jour de programme de l'heure figée.
    pret_conn = __import__("app.db", fromlist=["x"]).get_connection()
    pret.ecrire_parametre(pret_conn, "evenement_date",
                          jour_de_programme(horloge).isoformat())
    pret_conn.commit()
    pret_conn.close()
    t = _tournoi(conn, date_heure=_dans_figee(horloge, 30))
    page = visiteur.get("/").text
    assert "Ça commence bientôt" in page and page.count(f'href="/tournoi/{t}"') == 2
    assert "0 inscrit" not in page and "Annoncé" in page


def test_planning_et_imminents(horloge, conn):
    t = _tournoi(conn, date_heure=_dans_figee(horloge, 30))
    assert [x["id_tournoi"] for x in services.tournois_imminents(conn)] == [t]
    # Le planning range une séance dans son jour de PROGRAMME (règle de la
    # nuit) : 0 h 15 est encore de la veille.
    jour = jour_de_programme(
        datetime.fromisoformat(services.get_tournoi(conn, t)["date_heure"])
        .astimezone(FUSEAU_LOCAL))
    assert [b["etat"] for b in services.planning(conn, [jour])[0]["blocs"]] == ["annonce"]
    assert programme.imminents(conn, 60)[0]["annonce"] is True
    _forcer(conn, t, "inscriptions")
    assert programme.imminents(conn, 60)[0]["annonce"] is False


def test_ecran_de_salle(visiteur, conn):
    _tournoi(conn)
    _tournoi(conn, "Ouvert", etat="inscriptions")
    donnees = visiteur.get("/live/data").json()
    assert donnees["tournois_en_cours"] == [] and donnees["nb_tournois_en_cours"] == 0
    assert {t["nom"]: t["annonce"] for t in donnees["tournois_a_venir"]} == {
        "Catan": True, "Ouvert": False}


def test_alerte_avant_tournoi(visiteur, conn):
    from app import db
    from app.routes import live
    c = db.get_connection()
    pret.ecrire_parametre(c, live.CLE_ALERTE_MESSAGE, "Rapportez {jeu} dans {minutes}")
    pret.ecrire_parametre(c, live.CLE_ALERTE_DELAI_MIN, "60")
    pret.ecrire_parametre(c, live.CLE_ALERTE_DELAI_MAX, "90")
    c.commit()
    c.close()
    t = _tournoi(conn, jeu="Catan")
    assert "alerte_tournoi" in visiteur.get("/live/data").json()
    for etat in ("brouillon", "lance", "termine"):
        _forcer(conn, t, etat)
        assert "alerte_tournoi" not in visiteur.get("/live/data").json()


def test_agenda_et_uid_inchanges(visiteur, conn):
    t = _tournoi(conn)
    r = visiteur.get(f"/tournoi/{t}/agenda.ics")
    assert r.status_code == 200
    uid = re.search(r"UID:\S+", r.text).group()
    _forcer(conn, t, "inscriptions")
    assert uid in visiteur.get(f"/tournoi/{t}/agenda.ics").text


@pytest.mark.parametrize("etat", ["desactive", "benevoles"])
def test_module_ferme_muet(visiteur, conn, etat):
    t = _tournoi(conn)
    _regler("tournois", etat)
    assert visiteur.get(f"/tournoi/{t}").status_code in (403, 404)
    assert "Catan" not in visiteur.get("/").text


def test_ouvrir_les_tournois_du_jour(conn):
    ids = {e: _tournoi(conn, e, etat=e, date_heure="2026-11-14T13:00:00+00:00")
           for e in models.ETATS}
    annule = _tournoi(conn, "annulé", date_heure="2026-11-14T13:00:00+00:00")
    _couple(conn, annule, "annule", "prevu")
    ailleurs = _tournoi(conn, "ailleurs", date_heure="2026-11-15T13:00:00+00:00")
    assert services.ouvrir_tournois_du_jour(conn, REFERENCE) == 2
    etats = {e: services.get_tournoi(conn, i)["etat"] for e, i in ids.items()}
    assert etats == {"brouillon": "inscriptions", "annonce": "inscriptions",
                     "inscriptions": "inscriptions", "lance": "lance", "termine": "termine", "annule": "annule"}
    assert _lu(conn, annule)["etat"] == "annule"
    assert services.get_tournoi(conn, ailleurs)["etat"] == "annonce"


# ===========================================================================
# Statistiques, exports, formation, duplication, migration
# ===========================================================================
def test_bilan_compte_l_etat_annonce(conn):
    _tournoi(conn)
    bilan = services.bilan_periode(conn)
    assert bilan["par_etat"]["annonce"] == 1 and bilan["total"] == 1
    assert sum(bilan["par_etat"].values()) == bilan["total"]


def test_lignes_d_etat_sans_annonce_identiques_a_avant():
    par_etat = {e: 0 for e in models.ETATS}
    assert [l for l, _ in organisation.lignes_etats_tournoi(par_etat)] == [
        "Brouillon", "Inscriptions ouvertes", "En cours", "Terminé"]
    assert ("Annoncé", 2) in organisation.lignes_etats_tournoi({**par_etat, "annonce": 2})


def test_stats_et_exports_avec_un_tournoi_annonce(client, conn):
    _tournoi(conn)
    page = client.get("/stats").text
    assert "Annoncé" in page.split('id="tournois"', 1)[1].split("</details>", 1)[0]
    for adresse in re.findall(r'href="(/stats[^"]*(?:xlsx|pdf)[^"]*)"', page):
        assert client.get(adresse.replace("&amp;", "&")).status_code == 200


def test_la_copie_d_un_tournoi_annonce_est_un_brouillon(conn):
    t = _tournoi(conn)
    assert services.get_tournoi(conn, fiche.dupliquer(conn, t, None))["etat"] == "brouillon"
    assert services.get_tournoi(conn, services.dupliquer_tournoi(conn, t))["etat"] == "brouillon"


def test_la_migration_ne_cree_aucun_tournoi_annonce(tmp_path, monkeypatch):
    from app.tournoi import db as tdb
    from tests.test_migration_creneaux import creer_base_d_avant, peupler_d_avant
    chemin = tmp_path / "avant.db"
    monkeypatch.setattr(tdb, "get_database_path", lambda: chemin)
    c = creer_base_d_avant(chemin)
    ids = peupler_d_avant(c)
    # Même une base retouchée à la main, qui porterait le mot « annonce ».
    c.execute("UPDATE tournois SET etat = 'annonce' WHERE id_tournoi = ?", (ids["t_inscriptions"],))
    c.commit()
    c.close()
    tdb.init_db()
    c = tdb.get_connection()
    assert c.execute("SELECT COUNT(*) FROM creneaux WHERE etat = 'publie' "
                     "AND etat_tournoi = 'prevu'").fetchone()[0] == 0
    assert services.get_tournoi(c, ids["t_inscriptions"])["etat"] == "brouillon"
    c.close()


# ===========================================================================
# Élément ↔ tournoi
# ===========================================================================
def test_aller_retour_element_tournoi_reste_public(client, visiteur, conn):
    i = _creer(conn, titre="Blind test", date_heure="2026-11-14T14:00", fin="16:00")
    assert programme.changer_etat(conn, i, "publie")
    page = " ".join(client.get(f"/creneaux/{i}/modifier").text.split())
    assert "quittera le programme" not in page and "il reste public" in page
    champs = {"titre": "Blind test", "date_heure": "2026-11-14T14:00", "fin": "16:00"}
    client.post(f"/creneaux/{i}/modifier", data={**champs, "est_tournoi": "1"})
    assert services.get_tournoi(conn, i)["etat"] == "annonce"
    assert "Blind test" in visiteur.get("/tournois").text
    page = client.get(f"/creneaux/{i}/modifier?fait=modifie").text
    assert "Ouvrir les inscriptions" in page and "n'apparaît au programme" not in page
    client.post(f"/creneaux/{i}/modifier", data=champs)
    assert programme.get_element(conn, i)["etat"] == "publie"
    assert visiteur.get(f"/programme/{i}").status_code == 200


# ===========================================================================
# Publier d'un coup
# ===========================================================================
URL = "/creneaux/publier"


@pytest.fixture
def jour_de_reference(monkeypatch):
    """
    Aujourd'hui = le samedi de l'événement des fixtures (`REFERENCE`), pour la
    page de publication groupée.

    Ses séances sont datées du 2026-11-14 (`_creer`) et la date d'événement
    aussi ; la page compare cette date à l'horloge réelle
    (`routes_creneaux._reference`). Passé 30 jours (`trame.MARGE_EDITION`),
    elle tient la date pour celle de l'édition précédente et ne propose plus
    rien : ces tests tombaient à partir du 2026-12-14 sans qu'aucun code n'ait
    bougé. Midi : loin de la frontière de minuit (`outils_horloge`).
    """
    from app.tournoi import routes_creneaux
    figer_horloge(monkeypatch, datetime.combine(REFERENCE, time(12, 0), FUSEAU_LOCAL),
                  routes_creneaux)


def _ids(page: str) -> str:
    return re.search(r'name="ids" value="([\d,]*)"', page).group(1)


def _etats(conn):
    return {c["id_creneau"]: (c["etat"], c["etat_tournoi"]) for c in _tous(conn)}


@pytest.mark.usefixtures("jour_de_reference")
def test_publier_elements_et_tournois_d_un_coup(client, conn, lignes):
    e = _creer(conn, titre="Atelier")
    t = _creer(conn, titre="Duel", est_tournoi=True)
    page = client.get(URL).text
    assert "Atelier" in page and "Duel" in page
    r = client.post(URL, data={"ids": _ids(page)}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"{URL}?fait=1&elements=1&tournois=1"
    assert _etats(conn) == {e: ("publie", None), t: ("publie", "prevu")}
    assert [(m, a, k["objet"], k["ref"]) for m, a, k in lignes] == [
        ("programme", "programme_etat_change", "Atelier → publie", str(e)),
        ("tournois", "tournoi_etat_change", "Duel → annonce", str(t))]
    page = client.get(r.headers["location"]).text
    assert "1 élément publié" in page and "1 tournoi annoncé" in page


@pytest.mark.usefixtures("jour_de_reference")
def test_jamais_un_annule_un_lance_un_ouvert_ni_une_edition_passee(client, conn):
    publiable = _creer(conn, titre="Publiable", est_tournoi=True)
    autres = {}
    for nom, couple in {"annule": ("annule", "prevu"), "lance": ("publie", "lance"),
                        "ouvert": ("publie", "inscriptions"), "fini": ("publie", "termine"),
                        "incoherent": ("brouillon", "lance"), "sans": ("brouillon", None)}.items():
        autres[nom] = _creer(conn, titre=nom, est_tournoi=True)
        _couple(conn, autres[nom], *couple)
    autres["element annulé"] = _creer(conn, titre="element annulé")
    _couple(conn, autres["element annulé"], "annule", None)
    for titre, tournoi in (("passé", True), ("atelier passé", False)):
        autres[titre] = _creer(conn, titre=titre, est_tournoi=tournoi,
                               date_heure="2025-11-15T14:00")
    avant = _etats(conn)
    page = client.get(URL).text
    assert _ids(page) == str(publiable)
    # Identifiants ajoutés à la main dans le formulaire : rien n'est écrit.
    for intrus in autres.values():
        r = client.post(URL, data={"ids": f"{publiable},{intrus}"})
        assert r.status_code == 409 and "Rien n'est publié" in unescape(r.text)
        assert _etats(conn) == avant
    client.post(URL, data={"ids": str(publiable)})
    assert {i: e for i, e in _etats(conn).items() if i != publiable} == {
        i: e for i, e in avant.items() if i != publiable}
    assert _etats(conn)[publiable] == ("publie", "prevu")


@pytest.mark.usefixtures("jour_de_reference")
def test_liste_affichee_egale_liste_ecrite(client, conn):
    a = _creer(conn, titre="A")
    b = _creer(conn, titre="B", est_tournoi=True)
    ids = _ids(client.get(URL).text)
    ajout = _creer(conn, titre="Arrivé entre-temps")
    client.post(URL, data={"ids": ids})
    assert _etats(conn)[ajout] == ("brouillon", None)
    assert _etats(conn)[a][0] == _etats(conn)[b][0] == "publie"
    # Une séance affichée a été annulée entre-temps : rien n'est écrit, la liste revient.
    c = _creer(conn, titre="C")
    ids = _ids(client.get(URL).text)
    _couple(conn, c, "annule", None)
    r = client.post(URL, data={"ids": ids})
    assert r.status_code == 409 and _ids(r.text) == str(ajout)
    assert _etats(conn)[ajout] == ("brouillon", None)
    # Deux tapes : la seconde ne trouve plus rien, sans erreur.
    client.post(URL, data={"ids": str(ajout)})
    r = client.post(URL, data={"ids": str(ajout)})
    assert r.status_code == 409 and "Aucune séance à publier" in r.text


@pytest.mark.parametrize("ids", ["", "abc", "1,;DROP", "9" * 40, "-3"])
def test_ids_illisibles_sans_erreur_brute(client, conn, ids):
    _creer(conn, titre="A")
    avant = _etats(conn)
    r = client.post(URL, data={"ids": ids})
    assert r.status_code == 409 and _etats(conn) == avant


def test_tout_ou_rien(conn):
    a, b = _creer(conn, titre="A"), _creer(conn, titre="B", est_tournoi=True)
    avant = _etats(conn)

    class Piege:
        def __init__(self, vraie): self.vraie, self.n = vraie, 0
        def __getattr__(self, nom): return getattr(self.vraie, nom)
        def execute(self, sql, *args):
            if sql.lstrip().upper().startswith("UPDATE"):
                self.n += 1
                if self.n == 2:
                    raise sqlite3.OperationalError("database is locked")
            return self.vraie.execute(sql, *args)

    with pytest.raises(sqlite3.OperationalError):
        publication.publier(Piege(conn), [a, b], REFERENCE, programme_actif=True,
                            tournois_actif=True)
    assert _etats(conn) == avant


@pytest.mark.usefixtures("jour_de_reference")
def test_base_occupee(client, conn, monkeypatch, lignes):
    a = _creer(conn, titre="A")
    def occupee(*args, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(publication, "publier", occupee)
    r = client.post(URL, data={"ids": str(a)})
    assert r.status_code == 503 and "La base était occupée" in r.text
    assert _ids(r.text) == str(a) and lignes == []


@pytest.mark.parametrize("prog, tourn", list(itertools.product((True, False), repeat=2)))
@pytest.mark.usefixtures("jour_de_reference")
def test_quatre_combinaisons_de_modules(client, conn, prog, tourn):
    e, t = _creer(conn, titre="Atelier"), _creer(conn, titre="Duel", est_tournoi=True)
    _regler("programme", "tous" if prog else "desactive")
    _regler("tournois", "tous" if tourn else "desactive")
    avant = _etats(conn)
    r = client.get(URL)
    if not prog and not tourn:
        assert r.status_code == 404
        assert client.post(URL, data={"ids": f"{e},{t}"}).status_code == 404
        assert _etats(conn) == avant
        return
    attendus = [str(i) for i, actif in ((e, prog), (t, tourn)) if actif]
    assert _ids(r.text).split(",") == attendus
    if not (prog and tourn):
        assert client.post(URL, data={"ids": f"{e},{t}"}).status_code == 409
        assert _etats(conn) == avant
    client.post(URL, data={"ids": ",".join(attendus)})
    assert [i for i in (e, t) if _etats(conn)[i][0] == "publie"] == [int(i) for i in attendus]


@pytest.mark.usefixtures("jour_de_reference")
def test_module_reserve_aux_benevoles_dit_a_l_ecran(client, conn):
    _creer(conn, titre="Duel", est_tournoi=True)
    assert "réservée aux bénévoles" not in client.get(URL).text
    _regler("tournois", "benevoles")
    assert "La page Tournois est réservée aux bénévoles" in client.get(URL).text


def test_publier_exige_le_jeton(visiteur, conn):
    a = _creer(conn, titre="A")
    assert visiteur.get(URL).status_code == 403
    assert visiteur.post(URL, data={"ids": str(a)}).status_code == 403
    assert _etats(conn)[a][0] == "brouillon"


@pytest.mark.parametrize("premier, aujourd_hui, attendu", [
    (date(2026, 11, 14), date(2026, 10, 1), date(2026, 11, 14)),
    (date(2026, 11, 14), date(2026, 11, 16), date(2026, 11, 14)),
    (date(2026, 11, 14), date(2027, 6, 1), date(2027, 6, 1)),      # date de l'an dernier
    (None, date(2027, 6, 1), date(2027, 6, 1)),                    # date pas réglée
])
def test_reference_de_publication(premier, aujourd_hui, attendu):
    assert trame.reference_publication(premier, aujourd_hui) == attendu


def test_sans_date_d_evenement_une_edition_passee_reste_exclue(conn):
    passe = _creer(conn, titre="Passé", date_heure="2025-11-15T14:00")
    futur = _creer(conn, titre="Futur", date_heure="2027-11-15T14:00")
    sans = _creer(conn, titre="Sans date", date_heure="", fin="")
    reference = trame.reference_publication(None, date(2026, 11, 30))
    ids = [c["id_creneau"] for c in publication.publiables(conn, reference)]
    assert passe not in ids and set(ids) == {futur, sans}


def test_apres_un_import_un_lien_vers_la_publication(client, conn):
    r = _confirmer(client, _deposer(client, _xlsx(
        ["", "Atelier", REFERENCE, "14:00", "15:00"])).text)
    assert f'href="{URL}"' in r.text
    assert "devient public quand vous ouvrez" not in r.text


def test_tout_depublier_ne_touche_aucun_tournoi_et_le_dit(client, conn):
    e, t = _creer(conn, titre="Atelier"), _tournoi(conn)
    programme.changer_etat(conn, e, "publie")
    page = " ".join(client.get("/programme/gestion").text.split())
    assert "Ces deux boutons ne touchent pas aux tournois" in page and URL in page
    page = " ".join(client.get("/programme/gestion/en-lot?vers=brouillon").text.split())
    assert "Les tournois ne sont pas concernés" in page
    client.post("/programme/gestion/en-lot", data={"vers": "brouillon", "ids": [str(e), str(t)]})
    assert services.get_tournoi(conn, t)["etat"] == "annonce"
    assert programme.get_element(conn, e)["etat"] == "brouillon"
