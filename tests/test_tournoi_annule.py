"""
Annuler un tournoi, et le rétablir (lot creneaux-6a, arbitrage 27) : lisible à son
adresse avec un bandeau, inscrits et scores gardés, aucune écriture de déroulé tant
qu'il est annulé, aucun pseudo montré au public.

Visiteur et bénévole sont de vrais clients : un jeton est en vigueur, l'un l'a,
l'autre pas (sans jeton configuré, tout le monde est bénévole).
"""

from __future__ import annotations

import itertools
import re
import sqlite3
import threading
from datetime import date, datetime, timedelta, timezone
from html import unescape

import pytest

from tests.conftest import ouvrir_tournois_du_jour
from fastapi.testclient import TestClient

from app import formation, journal, modules, organisation
from app import services as pret
from app.services import FUSEAU_LOCAL, transaction
from app.tournoi import (capacite, creneaux, fiche, importation, inscrits, models, programme,
                         publication, services, vues)
from tests.test_import_programme import (  # noqa: F401 (fixtures réutilisées)
    _confirmer, _deposer, _regler, _xlsx, anonyme, client, conn)

JETON = "jeton-en-vigueur-pour-ce-test"
PSEUDOS = ("Zebulon-Le-Discret", "Yolande-La-Discrete")
REFERENCE = date(2026, 11, 14)


def _dans(minutes: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


def _couple(conn, t, etat, etat_tournoi):
    conn.execute("UPDATE creneaux SET etat = ?, etat_tournoi = ? WHERE id_creneau = ?",
                 (etat, etat_tournoi, t))
    conn.commit()


def _tournoi(conn, etat="annonce", inscrits=2, mode="high_score", nom="Carcassonne",
             **champs) -> int:
    """Un tournoi amené à `etat` par les gestes, avec de vrais inscrits et de vrais scores."""
    t = services.creer_tournoi(conn, nom, **{"date_heure": _dans(30), **champs})
    for i in range(inscrits):
        services.ajouter_participant(conn, t, PSEUDOS[i] if i < 2 else f"Joueur-Discret-{i}")
    if etat == "brouillon":
        return t
    services.changer_etat(conn, t, "annonce")
    if etat == "inscriptions":
        services.changer_etat(conn, t, "inscriptions")
    if etat in ("lance", "termine"):
        assert services.lancer_tournoi(conn, t, mode, 3, bo3=False)["ok"]
    if etat == "termine":
        services.changer_etat(conn, t, "termine")
    return t


def _contenu(conn, t) -> tuple:
    """Tout ce qu'un aller-retour ne doit pas perdre."""
    ligne = dict(conn.execute("SELECT * FROM creneaux WHERE id_creneau = ?", (t,)).fetchone())
    for c in ("etat", "etat_tournoi", "date_modification"):
        ligne.pop(c)
    return (ligne,
            [tuple(r) for r in conn.execute(
                "SELECT * FROM inscriptions WHERE id_creneau = ? ORDER BY 1", (t,))],
            [tuple(r) for r in conn.execute(
                "SELECT * FROM rencontres WHERE id_creneau = ? ORDER BY 1", (t,))])


def _etat(conn, t) -> str:
    return services.get_tournoi(conn, t)["etat"]


def _bases(conn) -> tuple:
    return conn.execute("SELECT etat, etat_tournoi FROM creneaux").fetchone()


@pytest.fixture
def visiteur(client, monkeypatch):
    c = __import__("app.db", fromlist=["x"]).get_connection()
    pret.ecrire_parametre(c, "evenement_date", datetime.now(FUSEAU_LOCAL).date().isoformat())
    c.commit()
    c.close()
    monkeypatch.setenv("PRET_TOKEN", JETON)
    from app.main import app
    return TestClient(app)


@pytest.fixture
def benevole(visiteur):
    from app.main import app
    c = TestClient(app)
    assert c.get("/acces", params={"jeton": JETON}, follow_redirects=False).status_code == 303
    return c


@pytest.fixture
def lignes(monkeypatch):
    from app.tournoi import routes
    notees = []
    monkeypatch.setattr(routes.journal, "journaliser",
                        lambda request, module, action, **k: notees.append((module, action, k)))
    return notees


# ===========================================================================
# L'état
# ===========================================================================
COUPLES = list(itertools.product((*models.ETATS_CRENEAU, "bizarre"),
                                 (*models.ETATS_TOURNOI_CRENEAU, None, "bizarre")))


def test_un_seul_domicile():
    assert models.ETATS[-1] == "annule"
    assert organisation.LIBELLES_ETATS_TOURNOI["annule"] == "Annulé"
    assert creneaux.ETATS_TOURNOI_VERS_CRENEAU["annule"] == ("annule", creneaux.DEROULE_GARDE)


@pytest.mark.parametrize("etat, deroule", COUPLES)
def test_chaque_couple_a_une_reponse(conn, etat, deroule):
    t = _tournoi(conn, "brouillon", 0)
    _couple(conn, t, etat, deroule)
    lu = services.get_tournoi(conn, t)
    connu = deroule in models.ETATS_TOURNOI_CRENEAU
    if etat == "annule":
        assert lu["etat"] == ("annule" if connu else "brouillon")
    elif etat != "publie" or not connu:
        assert lu["etat"] == "brouillon"
    assert bool(lu["annule"]) is (etat == "annule")


@pytest.mark.parametrize("etat", [e for e in models.ETATS if e != "annule"])
def test_annuler_depuis_chaque_etat(conn, etat):
    t = _tournoi(conn, etat)
    avant, deroule = _contenu(conn, t), _bases(conn)[1]
    permis = etat in ("annonce", "inscriptions", "lance")
    assert (etat in services.ANNULABLES) is permis
    assert services.annuler_tournoi(conn, t) is permis
    assert _etat(conn, t) == ("annule" if permis else etat)
    assert _bases(conn)[1] == deroule
    assert _contenu(conn, t) == avant
    assert services.annuler_tournoi(conn, t) is False       # déjà annulé, ou toujours pas


@pytest.mark.parametrize("deroule, vers, brouillon", [
    ("prevu", "annonce", "brouillon"), ("inscriptions", "annonce", "brouillon"),
    ("lance", "lance", "lance"), ("termine", "termine", "termine"),
    (None, "brouillon", "brouillon"), ("bizarre", "brouillon", "brouillon")])
def test_retablir_depuis_chaque_deroule(conn, deroule, vers, brouillon):
    for en_brouillon, attendu in ((False, vers), (True, brouillon)):
        t = _tournoi(conn, "brouillon")
        _couple(conn, t, "annule", deroule)
        assert services.retablir_tournoi(conn, t, en_brouillon=en_brouillon) == attendu
        lu = services.get_tournoi(conn, t)
        assert (lu["etat"], lu["annule"]) == (attendu, 0)
        assert services.retablir_tournoi(conn, t) is None     # plus annulé


@pytest.mark.parametrize("etat, mode", [("annonce", ""), ("inscriptions", ""),
                                        *(("lance", m) for m in services.MODES_SCORING)])
def test_aller_retour_sans_perte(conn, etat, mode):
    t = _tournoi(conn, etat, 5, mode)
    if mode == "high_score":
        ids = [i["id_inscription"] for i in services.lister_inscriptions(conn, t)]
        services.enregistrer_scores_high_score(conn, t, dict(zip(ids, (4, 9, 2, 7, 1))))
    elif mode:
        rs = services.rencontres_de_ronde(conn, t, 1)
        services.enregistrer_resultats_suisse(conn, t, 1, {r["id_rencontre"]: "a" for r in rs})
    avant = _contenu(conn, t)
    for _ in range(2):
        assert services.annuler_tournoi(conn, t)
        services.retablir_tournoi(conn, t)
    assert _contenu(conn, t) == avant
    assert _etat(conn, t) == ("lance" if mode else "annonce")


@pytest.mark.parametrize("mode", services.MODES_SCORING)
def test_lance_sans_score_se_retablit_en_cours_et_se_joue(conn, mode):
    """Ses rencontres existent : « Annoncé » ferait un second tirage par-dessus."""
    t = _tournoi(conn, "lance", 4, mode)
    services.annuler_tournoi(conn, t)
    assert services.retablir_tournoi(conn, t) == "lance"
    assert not services.lancer_tournoi(conn, t, mode, 3)["ok"]


def test_rien_que_les_tournois(conn):
    e = programme.creer_element(conn, "Conte", date_heure=_dans(30))
    programme.changer_etat(conn, e, "publie")
    assert services.annuler_tournoi(conn, e) is False
    programme.changer_etat(conn, e, "annule")
    assert services.retablir_tournoi(conn, e) is None
    assert programme.get_element(conn, e)["etat"] == "annule"


# ===========================================================================
# Toute écriture de déroulé est refusée
# ===========================================================================
@pytest.mark.parametrize("deroule", [*models.ETATS_TOURNOI_CRENEAU, None, "bizarre"])
@pytest.mark.parametrize("vers", models.ETATS)
def test_changer_etat_refuse(conn, deroule, vers):
    t = _tournoi(conn, "brouillon")
    _couple(conn, t, "annule", deroule)
    assert services.changer_etat(conn, t, vers) is False
    assert tuple(_bases(conn)) == ("annule", deroule)


@pytest.mark.parametrize("de", [e for e in models.ETATS if e != "annule"])
def test_changer_etat_n_annule_pas(conn, de):
    """Annuler passe par son geste et sa confirmation, jamais par `/etat`."""
    t = _tournoi(conn, de)
    assert services.changer_etat(conn, t, "annule") is False and _etat(conn, t) == de


@pytest.mark.parametrize("deroule", [*models.ETATS_TOURNOI_CRENEAU, None, "bizarre"])
@pytest.mark.parametrize("mode", services.MODES_SCORING)
def test_lancer_refuse(conn, deroule, mode):
    t = _tournoi(conn, "brouillon", 4)
    _couple(conn, t, "annule", deroule)
    avant = _contenu(conn, t)
    assert services.lancer_tournoi(conn, t, mode, 3) == {"ok": False, "raison": "annule"}
    assert _contenu(conn, t) == avant


@pytest.mark.parametrize("mode", services.MODES_SCORING)
def test_chaque_service_de_score_refuse(conn, mode):
    t = _tournoi(conn, "lance", 4, mode)
    services.annuler_tournoi(conn, t)
    avant = _contenu(conn, t)
    ids = [i["id_inscription"] for i in services.lister_inscriptions(conn, t)]
    rencontres = [r[0] for r in conn.execute("SELECT id_rencontre FROM rencontres")]
    assert services.enregistrer_scores_high_score(conn, t, {ids[0]: 12}) is False
    assert services.enregistrer_resultats_suisse(conn, t, 1, {rencontres[0]: "a"}) is False
    assert services.enregistrer_manches(conn, t, 1, {rencontres[0]: (2, 0)}, True) is False
    if mode == "ronde_suisse":
        assert services.generer_ronde_suivante(conn, t)["raison"] == "annule"
    if mode == "elimination":
        assert services.generer_tour_suivant(conn, t)["raison"] == "annule"
    assert services.ajouter_participant(conn, t, "Nouveau")["raison"] == "annule"
    assert services.inscrire(conn, t, "Nouveau")["raison"] == "annule"
    assert _contenu(conn, t) == avant


def test_lire_les_scores_d_un_annule_n_ecrit_rien(conn):
    t = _tournoi(conn, "lance")
    conn.execute("DELETE FROM rencontres")
    conn.commit()
    services.annuler_tournoi(conn, t)
    assert len(services.lignes_high_score(conn, t)) == 2
    assert conn.execute("SELECT COUNT(*) FROM rencontres").fetchone()[0] == 0


POSTS = [
    *(("etat", {"etat": e}) for e in models.ETATS),
    *(("lancer", {"mode_scoring": m, "nb_rondes": "3"}) for m in services.MODES_SCORING),
    ("lancer", {}),
    ("scores", {"score_1": "12"}),
    ("rondes/1/resultats", {"res_1": "a"}), ("rondes/1/resultats", {"ma_1": "2", "mb_1": "0"}),
    ("rondes/suivante", {}),
    ("arbre/1/resultats", {"res_1": "a"}), ("arbre/suivant", {}),
    ("participant", {"pseudo": "Intrus"}),
]


@pytest.mark.parametrize("mode", services.MODES_SCORING)
@pytest.mark.parametrize("chemin, corps", POSTS)
def test_chaque_post_est_refuse_et_dit_comment_retablir(conn, benevole, chemin, corps, mode):
    t = _tournoi(conn, "lance", 4, mode)
    services.annuler_tournoi(conn, t)
    avant = _contenu(conn, t)
    r = benevole.post(f"/tournoi/{t}/{chemin}", data=corps)
    page = unescape(r.text)
    assert r.status_code in (200, 409)
    # Lot creneaux-6c : l'ajout refusé reste sur l'écran des inscrits, saisie gardée.
    attendu = inscrits.REFUS["annule"] if chemin == "participant" else \
        services.MESSAGES_REFUS_LANCEMENT["annule"]
    assert attendu in page
    # En un tap : un bouton qui rétablit est sur la page du refus.
    assert f'action="/tournoi/{t}/retablir"' in page or 'name="retablir"' in page
    assert _contenu(conn, t) == avant and _etat(conn, t) == "annule"


@pytest.mark.parametrize("chemin, corps", POSTS)
def test_un_visiteur_ne_fait_rien(conn, visiteur, chemin, corps):
    t = _tournoi(conn, "lance", 4)
    services.annuler_tournoi(conn, t)
    avant = _contenu(conn, t)
    assert visiteur.post(f"/tournoi/{t}/{chemin}", data=corps).status_code == 403
    for geste in ("annuler", "retablir"):
        assert visiteur.post(f"/tournoi/{t}/{geste}").status_code == 403
    assert visiteur.get(f"/tournoi/{t}/annuler").status_code == 403
    assert _contenu(conn, t) == avant and _etat(conn, t) == "annule"


def test_les_gestes_portent_leur_propre_garde():
    from app.auth import exiger_jeton
    from app.tournoi.routes import router
    vus = 0
    for r in router.routes:
        if r.path.endswith(("/annuler", "/retablir")):
            vus += 1
            assert exiger_jeton in [d.call for d in r.dependant.dependencies]
    assert vus == 3


@pytest.mark.parametrize("ecran", ["scores", "rondes", "arbre"])
@pytest.mark.parametrize("mode", services.MODES_SCORING)
def test_ecrans_de_saisie_renvoient_a_la_gestion(conn, benevole, ecran, mode):
    t = _tournoi(conn, "lance", 4, mode)
    services.annuler_tournoi(conn, t)
    r = benevole.get(f"/tournoi/{t}/{ecran}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith(f"/tournoi/{t}/gerer")


def test_score_refuse_saisie_gardee_et_enregistree_en_un_tap(conn, benevole, lignes):
    t = _tournoi(conn, "lance")
    services.annuler_tournoi(conn, t)
    i = services.lister_inscriptions(conn, t)[0]["id_inscription"]
    r = benevole.post(f"/tournoi/{t}/scores", data={f"score_{i}": "47"})
    assert r.status_code == 409 and 'value="47"' in r.text
    assert "Scores enregistrés" not in r.text
    assert lignes[-1][2]["ok"] is False
    r = benevole.post(f"/tournoi/{t}/scores", data={f"score_{i}": "47", "retablir": "1"})
    assert r.status_code == 200 and "Scores enregistrés" in r.text
    assert _etat(conn, t) == "lance"
    assert {l["id_inscription"]: l["score"] for l in services.lignes_high_score(conn, t)}[i] == 47
    assert [l[1] for l in lignes[-2:]] == ["tournoi_etat_change", "tournoi_resultats_saisis"]
    assert all(l[2].get("ok", True) for l in lignes[-2:])


@pytest.mark.parametrize("mode, ecran", [("ronde_suisse", "rondes"), ("round_robin", "rondes"),
                                         ("elimination", "arbre")])
@pytest.mark.parametrize("bo3", [False, True])
def test_resultat_refuse_saisie_gardee(conn, benevole, mode, ecran, bo3):
    t = _tournoi(conn, "annonce", 4)
    assert services.lancer_tournoi(conn, t, mode, 3, bo3=bo3)["ok"]
    services.annuler_tournoi(conn, t)
    r1 = services.rencontres_de_ronde(conn, t, 1)[0]["id_rencontre"]
    corps = {f"ma_{r1}": "2", f"mb_{r1}": "1"} if bo3 else {f"res_{r1}": "b"}
    r = benevole.post(f"/tournoi/{t}/{ecran}/1/resultats", data=corps)
    assert r.status_code == 409
    if bo3:
        assert re.search(rf'name="ma_{r1}"[^>]*value="2"', r.text)
        assert re.search(rf'name="mb_{r1}"[^>]*value="1"', r.text)
    else:
        bloc = r.text.split(f'name="res_{r1}"')[1].split("</select>")[0]
        assert re.search(r'value="b"\s+selected', bloc)
    benevole.post(f"/tournoi/{t}/{ecran}/1/resultats", data={**corps, "retablir": "1"})
    assert _etat(conn, t) == "lance"
    assert services.rencontres_de_ronde(conn, t, 1)[0]["resultat"] == ("a" if bo3 else "b")


def test_retablir_force_sur_un_tournoi_jamais_lance_ne_publie_rien(conn, benevole):
    """Le champ caché `retablir` n'est proposé que pour un tournoi lancé."""
    t = _tournoi(conn, "annonce")
    services.annuler_tournoi(conn, t)
    benevole.post(f"/tournoi/{t}/scores", data={"score_1": "3", "retablir": "1"})
    assert _etat(conn, t) == "annule"


def test_ouvrir_les_tournois_du_jour_et_publier(conn, benevole):
    jour = datetime.now(FUSEAU_LOCAL).date()
    midi = datetime(jour.year, jour.month, jour.day, 12, tzinfo=FUSEAU_LOCAL).isoformat()
    annules = []
    for deroule in (*models.ETATS_TOURNOI_CRENEAU, None, "bizarre"):
        t = _tournoi(conn, "brouillon", 0, date_heure=midi)
        _couple(conn, t, "annule", deroule)
        annules.append(t)
    assert services.ouvrir_tournois_du_jour(conn, jour) == 0
    assert ouvrir_tournois_du_jour(benevole) is None     # la page ne propose rien
    assert publication.publiables(conn, jour) == []
    assert publication.publier(conn, annules, jour, programme_actif=True,
                               tournois_actif=True) is None
    assert {services.get_tournoi(conn, t)["annule"] for t in annules} == {1}


# ===========================================================================
# Deux bénévoles en même temps
# ===========================================================================
@pytest.mark.parametrize("ecriture", ["scores", "resultats", "manches", "ronde", "tour",
                                      "lancer", "etat", "ajout", "ouvrir", "inscrire"])
def test_annule_pendant_qu_un_autre_ecrit(conn, ecriture):
    """
    L'annulation tient le verrou pendant que l'autre écrit : il attend, relit l'état
    SOUS le verrou, et n'écrit rien.
    """
    from app.tournoi import db as tdb
    mode = {"scores": "high_score", "tour": "elimination"}.get(ecriture, "ronde_suisse")
    avant_lance = ecriture in ("lancer", "etat", "ajout", "ouvrir", "inscrire")
    t = _tournoi(conn, "annonce" if avant_lance else "lance", 4, mode,
                 date_heure="2026-11-14T13:00:00+00:00")
    if ecriture == "inscrire":
        services.changer_etat(conn, t, "inscriptions")
    if ecriture in ("ronde", "tour"):
        rs = services.rencontres_de_ronde(conn, t, 1)
        services.enregistrer_resultats_suisse(conn, t, 1, {r["id_rencontre"]: "a" for r in rs})
    r1 = conn.execute("SELECT MIN(id_rencontre) FROM rencontres").fetchone()[0]
    i1 = services.lister_inscriptions(conn, t)[0]["id_inscription"]
    avant = _contenu(conn, t)
    gestes = {
        "scores": lambda c: services.enregistrer_scores_high_score(c, t, {i1: 5}),
        "resultats": lambda c: services.enregistrer_resultats_suisse(c, t, 1, {r1: "a"}),
        "manches": lambda c: services.enregistrer_manches(c, t, 1, {r1: (2, 0)}, True),
        "ronde": lambda c: services.generer_ronde_suivante(c, t)["ok"],
        "tour": lambda c: services.generer_tour_suivant(c, t)["ok"],
        "lancer": lambda c: services.lancer_tournoi(c, t, "high_score")["ok"],
        "etat": lambda c: services.changer_etat(c, t, "inscriptions"),
        "ajout": lambda c: services.ajouter_participant(c, t, "Tardif")["ok"],
        "inscrire": lambda c: services.inscrire(c, t, "Tardif")["ok"],
        "ouvrir": lambda c: bool(services.ouvrir_tournois_du_jour(c, REFERENCE)),
    }
    rendu, parti = [], threading.Event()

    def autre():
        c = tdb.get_connection()
        parti.set()
        try:
            rendu.append(gestes[ecriture](c))
        finally:
            c.close()

    with transaction(conn):
        fil = threading.Thread(target=autre)
        fil.start()
        parti.wait()
        fil.join(0.2)
        assert fil.is_alive()             # il attend le verrou
        assert services.annuler_tournoi(conn, t)
    fil.join(10)
    assert rendu == [False]
    assert _contenu(conn, t) == avant and _etat(conn, t) == "annule"


def test_deux_annulations_et_deux_retablissements(conn, benevole, lignes):
    t = _tournoi(conn)
    for geste, attendu in (("annuler", "annule"), ("retablir", "annonce")):
        for _ in range(2):
            assert benevole.post(f"/tournoi/{t}/{geste}").status_code == 200
            assert _etat(conn, t) == attendu
    # Un geste déjà fait n'est pas journalisé comme un changement.
    assert [l[2].get("ok", True) for l in lignes] == [True, True]


# ===========================================================================
# Ce que voit le public
# ===========================================================================
@pytest.mark.parametrize("etat", ["annonce", "inscriptions", "lance"])
def test_page_publique(conn, visiteur, etat):
    t = _tournoi(conn, etat, 2)
    conn.execute("UPDATE creneaux SET description = 'Venez nombreux'")
    conn.commit()
    services.annuler_tournoi(conn, t)
    r = visiteur.get(f"/tournoi/{t}")
    page = unescape(r.text)
    assert r.status_code == 200
    assert "<strong>Annulé</strong> — ce tournoi ne se tiendra pas." in page
    assert "Venez nombreux" in page
    for absent in (*PSEUDOS, "S'inscrire", "Inscriptions auprès", "Classement", "À venir",
                   "/gerer", "n'est pas encore ouverte"):
        assert absent not in page


def test_gestionnaire_voit_le_lien_de_gestion(conn, benevole):
    t = _tournoi(conn)
    services.annuler_tournoi(conn, t)
    assert f'href="/tournoi/{t}/gerer"' in benevole.get(f"/tournoi/{t}").text


@pytest.mark.parametrize("mode", services.MODES_SCORING)
def test_aucun_pseudo_nulle_part(conn, visiteur, mode):
    t = _tournoi(conn, "lance", 4, mode)
    assert PSEUDOS[0] in visiteur.get(f"/tournoi/{t}").text     # le test prouve quelque chose
    services.annuler_tournoi(conn, t)
    assert services.noms_publics(services.get_tournoi(conn, t)) is False
    for url in (f"/tournoi/{t}", "/tournois", "/", "/programme", "/grille", "/live",
                "/live/data", f"/tournoi/{t}/agenda.ics", f"/tournoi/{t}/inscription"):
        texte = visiteur.get(url).text
        assert "Discret" not in texte, url


@pytest.mark.parametrize("etat", ["annonce", "inscriptions", "lance"])
def test_listes_publiques_muettes(conn, visiteur, benevole, etat):
    t = _tournoi(conn, etat)
    for url in ("/tournois", "/", "/programme", "/grille"):
        assert "Carcassonne" in visiteur.get(url).text, url
    services.annuler_tournoi(conn, t)
    for url in ("/tournois", "/", "/programme", "/grille"):
        assert "Carcassonne" not in visiteur.get(url).text, url
    page = benevole.get("/tournois").text
    assert "Annulés" in page and "<s>Carcassonne</s>" in page
    assert re.search(r'badge badge-sorti">\s*Annulé', page)
    assert "<s>Carcassonne</s>" in benevole.get("/grille").text


def test_agenda_comme_une_animation(conn, visiteur):
    """Une animation annulée garde son `.ics` tel quel : le tournoi aussi, `UID` inchangé."""
    def normal(texte):
        return re.sub(r"DTSTAMP:\S+", "", texte)
    t = _tournoi(conn)
    e = programme.creer_element(conn, "Conte", date_heure=_dans(30))
    programme.changer_etat(conn, e, "publie")
    urls = (f"/tournoi/{t}/agenda.ics", f"/programme/{e}/agenda.ics")
    avant = [normal(visiteur.get(u).text) for u in urls]
    assert "UID:" in avant[0]
    services.annuler_tournoi(conn, t)
    programme.changer_etat(conn, e, "annule")
    assert [normal(visiteur.get(u).text) for u in urls] == avant
    for u in urls:
        assert "agenda.ics" in visiteur.get(u.removesuffix("/agenda.ics")).text


def test_inscription_refusee_et_dite(conn, visiteur):
    t = _tournoi(conn, "inscriptions", 0)
    assert visiteur.get(f"/tournoi/{t}/inscription").status_code == 200
    services.annuler_tournoi(conn, t)
    r = visiteur.get(f"/tournoi/{t}/inscription", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/tournoi/{t}"
    r = visiteur.post(f"/tournoi/{t}/inscription", data={"pseudo": "Trop-Tard"})
    assert r.status_code == 400 and "Ce tournoi est annulé" in r.text
    assert "M'inscrire" not in unescape(r.text)
    assert services.compter_inscriptions(conn, t) == 0


@pytest.mark.parametrize("etat", ["annonce", "inscriptions", "lance"])
def test_desinscription_toujours_possible(conn, visiteur, etat):
    t = _tournoi(conn, etat)
    services.annuler_tournoi(conn, t)
    code = services.lister_inscriptions(conn, t)[0]["code_desinscription"]
    assert PSEUDOS[0] in visiteur.post("/tournoi/desinscription", data={"code": code}).text
    assert [i["pseudo"] for i in services.lister_inscriptions(conn, t)] == [PSEUDOS[1]]
    chemin = conn.execute("PRAGMA database_list").fetchone()[2]
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    octets = open(chemin, "rb").read()
    assert PSEUDOS[0].encode() not in octets and PSEUDOS[1].encode() in octets


def test_un_benevole_retire_un_inscrit(conn, benevole):
    t = _tournoi(conn)
    services.annuler_tournoi(conn, t)
    i = services.lister_inscriptions(conn, t)[0]["id_inscription"]
    benevole.post(f"/tournoi/{t}/participant/{i}/supprimer")
    assert services.compter_inscriptions(conn, t) == 1


# --- Écran de salle ---------------------------------------------------------
@pytest.mark.parametrize("etat", ["annonce", "inscriptions", "lance"])
def test_live_barre_dans_sa_fenetre(conn, visiteur, etat):
    t = _tournoi(conn, etat, date_heure=_dans(60), nb_places=8)
    services.annuler_tournoi(conn, t)
    d = visiteur.get("/live/data").json()
    (ligne,) = d["tournois_a_venir"]
    assert ligne["annule"] is True and ligne["nom"] == "Carcassonne"
    assert d["tournois_en_cours"] == [] and d["nb_tournois_en_cours"] == 0
    services.retablir_tournoi(conn, t)
    assert visiteur.get("/live/data").json()["tournois_a_venir"][0]["annule"] is False


@pytest.mark.parametrize("minutes", [-10, 200])
def test_live_rien_hors_fenetre(conn, visiteur, minutes):
    t = _tournoi(conn, "lance", date_heure=_dans(minutes))
    assert visiteur.get("/live/data").json()["nb_tournois_en_cours"] == 1
    services.annuler_tournoi(conn, t)
    d = visiteur.get("/live/data").json()
    assert d["tournois_a_venir"] == d["tournois_en_cours"] == []
    assert d["nb_tournois_en_cours"] == 0


def test_live_un_brouillon_reste_muet(conn, visiteur):
    t = _tournoi(conn, "brouillon")
    _couple(conn, t, "annule", None)
    assert visiteur.get("/live/data").json()["tournois_a_venir"] == []


@pytest.mark.parametrize("etat", ["annonce", "inscriptions"])
def test_live_aucune_alerte_rapportez(conn, visiteur, etat):
    c = __import__("app.db", fromlist=["x"]).get_connection()
    pret.ecrire_parametre(c, "alerte_tournoi_message", "Rapportez {jeu} {tournoi} {nom}")
    c.commit()
    c.close()
    t = _tournoi(conn, etat, date_heure=_dans(5), duree_min=60, jeu="Carcassonne")
    assert services.tournoi_a_annoncer(conn, 15, 60)[0]["id_tournoi"] == t
    assert "Rapportez" in str(visiteur.get("/live/data").json().get("alerte_tournoi"))
    services.annuler_tournoi(conn, t)
    assert services.tournoi_a_annoncer(conn, 15, 60) is None
    d = visiteur.get("/live/data").json()
    assert "alerte_tournoi" not in d
    d.pop("tournois_a_venir")
    d.pop("aujourdhui")             # lot creneaux-6d : barré dans sa fenêtre, là aussi
    assert "Carcassonne" not in str(d)


def test_live_le_script_dit_annule_en_toutes_lettres(visiteur):
    page = visiteur.get("/live").text
    # Lot creneaux-6d : tournois et animations se dessinent par la même fonction.
    script = page.split("function ligneJour")[1].split("function paginer")[0]
    assert '"etiquette-annule", "annulé"' in script


def test_imminents(conn):
    t = _tournoi(conn)
    services.annuler_tournoi(conn, t)
    assert programme.imminents(conn, 60) == []
    (e,) = programme.imminents(conn, 60, inclure_annules=True)
    assert (e["id"], e["etat"]) == (t, "annule")


@pytest.mark.parametrize("module_etat", ["desactive", "benevoles"])
def test_module_ferme_muet(conn, visiteur, module_etat):
    t = _tournoi(conn)
    services.annuler_tournoi(conn, t)
    _regler("tournois", module_etat)
    assert visiteur.get(f"/tournoi/{t}").status_code in (403, 404)
    for url in ("/", "/programme", "/grille"):
        assert "Carcassonne" not in visiteur.get(url).text, url
    if module_etat == "desactive":
        assert "Carcassonne" not in visiteur.get("/live/data").text


def test_module_desactive_aucun_geste(conn, benevole):
    t = _tournoi(conn)
    _regler("tournois", "desactive")
    assert benevole.post(f"/tournoi/{t}/annuler").status_code in (403, 404)
    assert _etat(conn, t) == "annonce"


# ===========================================================================
# Les gestes
# ===========================================================================
@pytest.mark.parametrize("etat, bouton", [("brouillon", False), ("annonce", True),
                                          ("inscriptions", True), ("lance", True),
                                          ("termine", False)])
def test_bouton_annuler(conn, benevole, etat, bouton):
    t = _tournoi(conn, etat)
    page = benevole.get(f"/tournoi/{t}/gerer").text
    assert ("Annuler le tournoi" in page) is bouton
    assert "Rétablir" not in page


def test_confirmation_dit_le_nombre_jamais_les_noms(conn, benevole):
    t = _tournoi(conn, "inscriptions")
    r = benevole.get(f"/tournoi/{t}/annuler")
    page = " ".join(unescape(r.text).split())
    assert r.status_code == 200 and "<strong>2 inscrits</strong>" in page
    assert "ne les prévient pas" in page and "aucune adresse" in page
    assert not any(p in page for p in PSEUDOS)
    assert _etat(conn, t) == "inscriptions"                # le GET n'écrit rien
    carte = page.split('<section class="carte">')[1].split("</section>")[0]
    assert "onsubmit" not in carte and "onclick" not in carte and "<script" not in carte


@pytest.mark.parametrize("n, phrase", [(0, "aucun inscrit"), (1, "1 inscrit</strong>")])
def test_confirmation_accords(conn, benevole, n, phrase):
    t = _tournoi(conn, "annonce", n)
    page = " ".join(unescape(benevole.get(f"/tournoi/{t}/annuler").text).split())
    assert phrase in page
    assert ("ne le prévient pas" in page) is (n == 1)


@pytest.mark.parametrize("etat", ["brouillon", "termine"])
def test_annuler_impossible_et_dit(conn, benevole, etat):
    t = _tournoi(conn, etat)
    for r in (benevole.get(f"/tournoi/{t}/annuler"), benevole.post(f"/tournoi/{t}/annuler")):
        assert services.MESSAGES_REFUS_LANCEMENT["annuler_impossible"] in unescape(r.text)
    assert _etat(conn, t) == etat


def test_identifiant_inconnu(benevole):
    for r in (benevole.get("/tournoi/999/annuler"), benevole.post("/tournoi/999/annuler"),
              benevole.post("/tournoi/999/retablir"),
              benevole.post("/tournoi/999/retablir", data={"etat": "brouillon"})):
        assert r.status_code in (200, 404)


@pytest.mark.parametrize("etat, boutons, phrase", [
    ("annonce", 2, "inscriptions restent fermées"),
    ("inscriptions", 2, "inscriptions restent fermées"),
    ("lance", 1, "noms des inscrits redeviennent visibles")])
def test_page_de_gestion_d_un_annule(conn, benevole, etat, boutons, phrase):
    t = _tournoi(conn, etat)
    services.annuler_tournoi(conn, t)
    page = " ".join(unescape(benevole.get(f"/tournoi/{t}/gerer").text).split())
    assert "État : Annulé" in page and "Rétablir le tournoi" in page and phrase in page
    assert page.count(f'action="/tournoi/{t}/retablir"') == boutons
    for absent in ("Annuler le tournoi", "Lancer le tournoi", "Ouvrir les inscriptions",
                   "Terminer le tournoi", "Saisir les scores", "Ajouter un participant"):
        assert absent not in page
    # Lot creneaux-6c : la gestion dit le nombre ; la liste est sur l'écran des inscrits.
    assert f'href="/tournoi/{t}/inscrits"' in page and "/supprimer" in page
    liste = unescape(benevole.get(f"/tournoi/{t}/inscrits").text)
    assert PSEUDOS[0] in liste and "/retirer" in liste and "Rétablir le tournoi" in liste


def test_parcours_complet(conn, benevole, lignes):
    t = _tournoi(conn, "inscriptions")
    benevole.post(f"/tournoi/{t}/annuler")
    assert _etat(conn, t) == "annule"
    benevole.post(f"/tournoi/{t}/retablir")
    assert _etat(conn, t) == "annonce"
    benevole.post(f"/tournoi/{t}/annuler")
    benevole.post(f"/tournoi/{t}/retablir", data={"etat": "brouillon"})
    assert _etat(conn, t) == "brouillon"
    assert [(a, k["objet"]) for _, a, k in lignes] == [
        ("tournoi_etat_change", f"Carcassonne → {e}")
        for e in ("annule", "annonce", "annule", "brouillon")]
    assert all(a in journal.ACTIONS for _, a, _ in lignes)
    assert not any(p in str(lignes) for p in PSEUDOS)


def test_incoherent_annule_se_retablit_aussi(conn, benevole):
    t = _tournoi(conn, "brouillon")
    _couple(conn, t, "annule", None)
    page = benevole.get(f"/tournoi/{t}/gerer").text
    assert "Rétablir le tournoi" in page and "Ouvrir les inscriptions" not in page
    benevole.post(f"/tournoi/{t}/retablir")
    assert _etat(conn, t) == "brouillon" and not services.get_tournoi(conn, t)["annule"]


def test_message_de_refus_perime_ne_s_affiche_plus(conn, benevole):
    t = _tournoi(conn)
    page = unescape(benevole.get(f"/tournoi/{t}/gerer?refus=annule").text)
    assert services.MESSAGES_REFUS_LANCEMENT["annule"] not in page


# --- Fiche courte, import ---------------------------------------------------
def test_fiche_courte(conn, benevole):
    t = _tournoi(conn)
    services.annuler_tournoi(conn, t)
    page = benevole.get(f"/creneaux/{t}/modifier").text
    assert "Ce tournoi est annulé" in page and f'href="/tournoi/{t}/gerer"' in page
    saisie = fiche.saisie_depuis_creneau(conn, fiche.lire_creneau(conn, t))
    saisie.jeu, saisie.titre = "Azul", ""
    assert fiche.enregistrer(conn, t, saisie).ok
    lu = services.get_tournoi(conn, t)
    assert (lu["nom"], lu["etat"]) == ("Azul", "annule")
    assert services.compter_inscriptions(conn, t) == 2
    for copie in (fiche.dupliquer(conn, t, _dans(90)), services.dupliquer_tournoi(conn, t)):
        c = services.get_tournoi(conn, copie)
        assert (c["etat"], c["annule"]) == ("brouillon", 0)
        assert services.compter_inscriptions(conn, copie) == 0


def test_decocher_suit_les_regles(conn):
    t = _tournoi(conn)
    vide = _tournoi(conn, "annonce", 0)
    for i in (t, vide):
        services.annuler_tournoi(conn, i)
        saisie = fiche.saisie_depuis_creneau(conn, fiche.lire_creneau(conn, i))
        saisie.est_tournoi = False
        assert fiche.enregistrer(conn, i, saisie).ok is (i == vide)
    assert programme.get_element(conn, vide)["etat"] == "annule"
    saisie.est_tournoi = True
    fiche.enregistrer(conn, vide, saisie)
    assert _etat(conn, vide) == "annule"


ETAT_ANNULABLE = ("annonce", "inscriptions", "lance")


@pytest.mark.parametrize("etat", [e for e in models.ETATS if e != "annule"])
def test_import_absent_engage_dit_le_vrai_geste(conn, etat, client):
    t = _tournoi(conn, etat, date_heure="2026-11-14T13:00:00+00:00")
    page = unescape(_deposer(client, _xlsx(["", "Neuf", REFERENCE, "15:00", None])).text)
    assert importation.ABSENT_INSCRITS in page
    assert (importation.ABSENT_GESTE in page) is (etat in ETAT_ANNULABLE)
    assert f'name="annuler" value="{t}"' not in page
    # Le geste promis existe, mot pour mot.
    gerer = unescape(client.get(f"/tournoi/{t}/gerer").text)
    assert ("Annuler le tournoi" in gerer) is (etat in ETAT_ANNULABLE)
    assert "« Annuler le tournoi »" in importation.ABSENT_GESTE


def test_import_laisse_un_annule_annule(conn, client):
    from app.tournoi import trame
    t = _tournoi(conn, date_heure="2026-11-14T13:00:00+00:00", duree_min=60)
    services.annuler_tournoi(conn, t)
    avant = _contenu(conn, t)[1:]
    r = _deposer(client, _xlsx([trame.ref(t), "Azul", REFERENCE, "16:00", "17:00"]))
    assert importation.AVERTISSEMENT_ANNULE in unescape(r.text)
    _confirmer(client, r.text)
    lu = services.get_tournoi(conn, t)
    assert (lu["nom"], lu["etat"]) == ("Azul", "annule") and _contenu(conn, t)[1:] == avant


def test_annule_d_avant_par_import(conn, client, visiteur, benevole):
    """L'import n'écrit que `etat` : même lecture, et le même geste le défait."""
    t = _tournoi(conn, "annonce", 0)
    conn.execute("UPDATE creneaux SET etat = 'annule' WHERE id_creneau = ?", (t,))
    conn.commit()
    assert _etat(conn, t) == "annule"
    assert "Annulé" in visiteur.get(f"/tournoi/{t}").text
    benevole.post(f"/tournoi/{t}/retablir", data={"etat": "brouillon"})
    assert _etat(conn, t) == "brouillon"


# ===========================================================================
# Le reste
# ===========================================================================
def test_bilan_et_lignes(conn):
    t = _tournoi(conn, "inscriptions", date_heure="2026-11-14T13:00:00+00:00")
    libelles = [l for l, _ in organisation.lignes_etats_tournoi(
        services.bilan_periode(conn)["par_etat"])]
    assert "Annulé" not in libelles                       # une édition sans annulé ne change pas
    services.annuler_tournoi(conn, t)
    bilan = services.bilan_periode(conn)
    assert bilan["par_etat"]["annule"] == 1 and bilan["par_etat"]["brouillon"] == 0
    assert bilan["total"] == 1 and bilan["inscrits"] == 2
    assert ("Annulé", 1) in organisation.lignes_etats_tournoi(bilan["par_etat"])


def test_capacite(conn):
    lieu = programme.creer_entree(conn, "lieux", "Scène", tables=1)
    a = _tournoi(conn, date_heure=_dans(60), emplacement="Scène")
    _tournoi(conn, date_heure=_dans(60), emplacement="Scène")

    def trop():
        c = [dict(r) for r in conn.execute("SELECT * FROM creneaux")]
        return capacite.depassements(c, programme.lister_liste(conn, "lieux"))
    assert len(trop()) == 1 and trop()[0].id_lieu == lieu
    services.annuler_tournoi(conn, a)
    assert trop() == []
    services.retablir_tournoi(conn, a)
    assert len(trop()) == 1


def test_vues(conn):
    t = _tournoi(conn)
    services.annuler_tournoi(conn, t)
    assert vues.seances(conn, modules={"tournois"}) == []
    (s,) = vues.seances(conn, modules={"tournois"}, benevole=True)
    assert s["etat"] == "annule"
    assert vues.maintenant([s], datetime.now(timezone.utc)) == {"en_cours": [], "ensuite": []}
    assert services.planning(conn, [datetime.now(FUSEAU_LOCAL).date()])[0]["blocs"] == []


def test_sauvegarde_d_avant_restauree(conn, tmp_path):
    """Une base d'avant ce lot (annulé par import) s'ouvre sans migration ni perte."""
    from app.tournoi import db as tdb
    t = _tournoi(conn, "lance", 2)
    conn.execute("UPDATE creneaux SET etat = 'annule'")
    conn.commit()
    copie = sqlite3.connect(tmp_path / "restauree.db")
    conn.backup(copie)
    copie.row_factory = sqlite3.Row
    tdb.init_db()
    assert services.get_tournoi(copie, t)["etat"] == "annule"
    assert services.retablir_tournoi(copie, t) == "lance"
    assert services.compter_inscriptions(copie, t) == 2
    copie.close()


def test_edition_passee(conn):
    """Aucun geste groupé n'y touche ; les gestes un à un restent possibles."""
    t = _tournoi(conn, date_heure="2025-11-15T13:00:00+00:00")
    assert services.annuler_tournoi(conn, t)
    assert services.ouvrir_tournois_du_jour(conn, date(2025, 11, 15)) == 0
    assert services.retablir_tournoi(conn, t) == "annonce"


def test_formation_en_montre_un(conn):
    formation.peupler_tournoi(conn)
    (t,) = [t for t in services.lister_tournois(conn, inclure_brouillons=True)
            if t["etat"] == "annule"]
    assert t["nb_inscrits"] == 2 and t["phase"] == "annule"
