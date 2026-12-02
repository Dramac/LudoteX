"""
Préparer la sortie des boîtes d'une séance (lot creneaux-8, arbitrages 6 et 8).

Trois étages : la séance lue dans la base des tournois (`tournoi.sorties`), les
boîtes lues et sorties dans la base de prêt (`services.etat_preparation`,
`sortir_pour_seance`), et le pont fait par les routes (`routes/preparer.py`, le
scanner, la gestion). Visiteur et bénévole sont de vrais clients, un jeton est en
vigueur. Chaque refus a son témoin : le même geste aboutit quand la condition tombe.
"""

from __future__ import annotations

import html
import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

import pytest

from app import db as pret_db
from app import formation
from app import services as pret
from app.routes import preparer
from app.services import FUSEAU_LOCAL
from app.tournoi import models, programme, sorties
from app.tournoi import db as tdb
from app.tournoi import services as ts
from tests.test_import_programme import _regler, anonyme, client, conn  # noqa: F401
from tests.test_tournoi_annule import JETON, benevole, visiteur  # noqa: F401

UTC = timezone.utc


def _dans(minutes: float, base: datetime | None = None) -> str:
    return ((base or datetime.now(UTC)) + timedelta(minutes=minutes)).isoformat(timespec="seconds")


# ===========================================================================
# Base des tournois seule : quelle séance, quand
# ===========================================================================
@pytest.fixture
def tconn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    for p in models.PRAGMAS:
        c.execute(p)
    for s in models.SCHEMA_STATEMENTS:
        c.executescript(s)
    yield c
    c.close()


def _tournoi(c, etat="annonce", *, minutes=40, boites=4, refs=("AZUL",), nom="Azul",
             base=None, date_heure="auto") -> int:
    t = ts.creer_tournoi(c, nom, jeu=nom, emplacement="Mezzanine",
                         date_heure=_dans(minutes, base) if date_heure == "auto" else date_heure)
    if etat != "brouillon":
        ts.changer_etat(c, t, "annonce")
    if etat in ("inscriptions", "lance", "termine"):
        ts.changer_etat(c, t, "inscriptions")
    if etat in ("lance", "termine"):
        ts.ajouter_participant(c, t, "Joueur-Fictif-1")
        ts.ajouter_participant(c, t, "Joueur-Fictif-2")
        assert ts.lancer_tournoi(c, t, "high_score", 1, bo3=False)["ok"]
    if etat == "termine":
        ts.changer_etat(c, t, "termine")
    if etat == "annule":
        assert ts.annuler_tournoi(c, t)
    c.execute("UPDATE creneaux SET boites = ? WHERE id_creneau = ?", (boites, t))
    c.commit()
    for r in refs:
        programme.lier_jeu(c, t, r)
    return t


def _animation(c, etat="publie", *, minutes=40, boites=2, refs=("DIXIT",)) -> int:
    e = programme.creer_element(c, "Initiation Dixit", date_heure=_dans(minutes), lieu="Scène")
    if etat != "brouillon":
        assert programme.changer_etat(c, e, etat)
    c.execute("UPDATE creneaux SET boites = ? WHERE id_creneau = ?", (boites, e))
    c.commit()
    for r in refs:
        programme.lier_jeu(c, e, r)
    return e


def _proposees(c, instant=None):
    return [s["id_creneau"] for s in sorties.a_proposer(c, instant)]


@pytest.mark.parametrize("etat", ["annonce", "inscriptions"])
def test_fenetre_dedans_proposee_et_temoin(tconn, etat):
    t = _tournoi(tconn, etat, minutes=40)
    assert _proposees(tconn) == [t]
    s = sorties.a_proposer(tconn)[0]
    assert (s["boites"], s["refs"], s["motif"], s["lieu"]) == (4, ["AZUL"], "tournoi", "Mezzanine")


@pytest.mark.parametrize("minutes", [sorties.FENETRE_PREPARER_MIN + 5, -5, -120])
def test_fenetre_avant_et_apres_le_debut(tconn, minutes):
    _tournoi(tconn, minutes=minutes)
    assert _proposees(tconn) == []


def test_fenetre_bornes_exactes(tconn):
    maintenant = datetime.now(UTC).replace(microsecond=0)
    t = _tournoi(tconn, base=maintenant, minutes=sorties.FENETRE_PREPARER_MIN)
    assert _proposees(tconn, maintenant) == [t]
    assert _proposees(tconn, maintenant - timedelta(seconds=1)) == []


@pytest.mark.parametrize("etat", ["brouillon", "annule", "lance", "termine"])
def test_fenetre_etats_non_proposes(tconn, etat):
    _tournoi(tconn, etat)
    assert _proposees(tconn) == []


def test_sans_date_sans_boites_sans_jeu_jamais_proposes(tconn):
    _tournoi(tconn, date_heure=None)
    _tournoi(tconn, boites=0, nom="B")
    t = _tournoi(tconn, refs=(), nom="C")
    assert _proposees(tconn) == []
    programme.lier_jeu(tconn, t, "AZUL")  # témoin : le jeu lié fait tout
    assert _proposees(tconn) == [t]


def test_animation_publiee_proposee_brouillon_non(tconn):
    _animation(tconn, "brouillon")
    e = _animation(tconn)
    s = sorties.a_proposer(tconn)
    assert [x["id_creneau"] for x in s] == [e] and s[0]["motif"] == "demo"


def test_nuit_proposee_et_jour_de_programme(tconn):
    # Samedi 23 h 30 local, séance « samedi 00:30 » = dimanche 0 h 30 : dans la fenêtre.
    samedi = datetime(2026, 11, 14, 23, 30, tzinfo=FUSEAU_LOCAL).astimezone(UTC)
    t = _tournoi(tconn, base=samedi, minutes=60)
    assert _proposees(tconn, samedi) == [t]
    s = sorties.seance(tconn, t)
    # Les sorties comptent depuis samedi 6 h (la nuit appartient au samedi).
    assert sorties.debut_du_jour(s["date_heure"]) == \
        datetime(2026, 11, 14, 6, 0, tzinfo=FUSEAU_LOCAL).astimezone(UTC).isoformat()
    # Témoin : une séance dimanche 10 h compte depuis dimanche 6 h.
    dimanche = datetime(2026, 11, 15, 10, 0, tzinfo=FUSEAU_LOCAL).astimezone(UTC)
    assert sorties.debut_du_jour(dimanche.isoformat()) == \
        datetime(2026, 11, 15, 6, 0, tzinfo=FUSEAU_LOCAL).astimezone(UTC).isoformat()


def test_plusieurs_seances_la_plus_proche_d_abord(tconn):
    loin = _tournoi(tconn, minutes=100, nom="Loin")
    pres = _tournoi(tconn, minutes=20, nom="Pres")
    assert _proposees(tconn) == [pres, loin]


def test_refus_de_preparer(tconn):
    assert sorties.refus(None) == "introuvable"
    assert sorties.seance(tconn, "abc") is None and sorties.seance(tconn, 999) is None
    assert sorties.refus(sorties.seance(tconn, _tournoi(tconn, "annule"))) == "annule"
    assert sorties.refus(sorties.seance(tconn, _tournoi(tconn, "termine"))) == "termine"
    assert sorties.refus(sorties.seance(tconn, _tournoi(tconn, boites=0))) == "sans_boites"
    assert sorties.refus(sorties.seance(tconn, _tournoi(tconn, refs=()))) == "sans_jeu"
    # Préparer ne demande ni la fenêtre ni la publication : un lancé, un brouillon,
    # une séance de demain se préparent depuis la gestion.
    for t in (_tournoi(tconn, "lance"), _tournoi(tconn, "brouillon"), _tournoi(tconn, minutes=2000)):
        assert sorties.refus(sorties.seance(tconn, t)) is None
    assert programme.lier_jeu(tconn, 9999, "AZUL") is False  # créneau inexistant : rien
    assert tconn.execute("SELECT COUNT(*) FROM creneaux_jeux WHERE id_creneau = 9999").fetchone()[0] == 0
    assert set(sorties.REFUS) == {"introuvable", "annule", "termine", "sans_boites", "sans_jeu"}


def test_le_module_sorties_ne_lit_que_la_base_des_tournois():
    import inspect
    source = inspect.getsource(sorties)
    imports = re.findall(r"^(?:from|import) (\S+)", source, re.M)
    assert "app.db" not in imports and not re.search(r"(FROM|JOIN)\s+(exemplaires|prets|titres)", source)
    assert re.search(r"from app\.services import (.*)", source)[1] == "FUSEAU_LOCAL, FUSEAU_UTC"


# ===========================================================================
# Base de prêt seule : compter et sortir
# ===========================================================================
@pytest.fixture
def pconn(tmp_path, monkeypatch):
    chemin = tmp_path / "pret.db"
    monkeypatch.setattr(pret_db, "get_database_path", lambda: chemin)
    pret_db.init_db()
    c = pret_db.get_connection()
    yield c
    c.close()


def _jeu(c, nom, n) -> tuple[str, list[str]]:
    ref = pret.creer_jeu(c, nom)["reference_titre"]
    ids = [r[0] for r in c.execute("SELECT id_exemplaire FROM exemplaires WHERE reference_titre = ?",
                                   (ref,))]
    while len(ids) < n:
        ids.append(pret.ajouter_exemplaire(c, ref))
    return ref, ids


DEPUIS = "2000-01-01T00:00:00+00:00"


def _sortir(c, ident, refs, boites=4, forcer=False, motif="tournoi", depuis=DEPUIS):
    return pret.sortir_pour_seance(c, ident, motif=motif, refs=refs, depuis=depuis,
                                   boites=boites, forcer=forcer)


def test_sortir_bon_titre_regle_de_la_sortie_sans_pochette(pconn):
    azul, ids = _jeu(pconn, "Azul", 2)
    poches = pconn.execute("SELECT COUNT(*) FROM pochettes").fetchone()[0]
    r = _sortir(pconn, ids[0], [azul])
    assert (r["issue"], r["sorties"]) == ("sortie", 1)
    pret_ = pret.pret_en_cours(pconn, ids[0])
    assert (pret_["motif"], pret_["numero_pochette"]) == ("tournoi", 0)
    assert "tournoi" not in pret.MOTIFS_COMPTES and "demo" not in pret.MOTIFS_COMPTES
    assert pconn.execute("SELECT COUNT(*) FROM pochettes").fetchone()[0] == poches
    # Le retour est celui de toujours : « Rendre » clôt, sans pochette.
    pret.rendre(pconn, ids[0])
    assert pret.pret_en_cours(pconn, ids[0]) is None


def test_sortir_chaque_refus_et_son_temoin(pconn):
    azul, ids = _jeu(pconn, "Azul", 3)
    dixit, autres = _jeu(pconn, "Dixit", 1)
    # Autre titre : rien ; témoin forcé.
    assert _sortir(pconn, autres[0], [azul])["issue"] == "autre_titre"
    assert pret.pret_en_cours(pconn, autres[0]) is None
    r = _sortir(pconn, autres[0], [azul], forcer=True)
    assert r["issue"] == "sortie" and r["sorties"] == 0  # une boîte d'un autre jeu ne compte pas
    # Déjà sortie : jamais, même forcée.
    assert _sortir(pconn, autres[0], [dixit], forcer=True)["issue"] == "deja_sortie"
    # De trop : compte atteint (1 / 1) ; témoin forcé.
    assert _sortir(pconn, ids[0], [azul], boites=1)["issue"] == "sortie"
    assert _sortir(pconn, ids[1], [azul], boites=1)["issue"] == "de_trop"
    assert pret.pret_en_cours(pconn, ids[1]) is None
    assert _sortir(pconn, ids[1], [azul], boites=1, forcer=True)["sorties"] == 2
    # Retirée : jamais, même forcée ; témoin : la même boîte réintégrée sort.
    assert pret.retirer_exemplaire(pconn, ids[2])
    assert _sortir(pconn, ids[2], [azul], forcer=True)["issue"] == "retiree"
    pconn.execute("UPDATE exemplaires SET retiree_le = NULL WHERE id_exemplaire = ?", (ids[2],))
    pconn.commit()
    assert _sortir(pconn, ids[2], [azul])["issue"] == "sortie"
    # Inconnue.
    assert _sortir(pconn, "ZZZ", [azul])["issue"] == "inconnue"
    with pytest.raises(ValueError):
        _sortir(pconn, ids[0], [azul], motif="pret")


def test_le_compteur_ne_compte_que_la_seance(pconn):
    azul, ids = _jeu(pconn, "Azul", 4)
    pret.preter(pconn, ids[0])                                   # prêt au public
    pret.sortir_sans_pochette(pconn, ids[1], "demo")             # autre motif
    pret.sortir_sans_pochette(pconn, ids[2], "tournoi")          # la veille
    pconn.execute("UPDATE prets SET date_sortie = '2001-01-01T10:00:00+00:00' WHERE id_exemplaire = ?",
                  (ids[2],))
    pconn.commit()
    etat = pret.etat_preparation(pconn, [azul], "tournoi", "2020-01-01T00:00:00+00:00")
    assert (etat["sorties"], etat["disponibles"]) == (0, 1)
    pret.sortir_sans_pochette(pconn, ids[3], "tournoi")
    assert pret.etat_preparation(pconn, [azul], "tournoi", "2020-01-01T00:00:00+00:00")["sorties"] == 1
    # Témoin de la borne : depuis l'an 2000, la sortie de la veille compte aussi.
    assert pret.etat_preparation(pconn, [azul], "tournoi", DEPUIS)["sorties"] == 2
    # Une boîte rendue ne compte plus.
    pret.rendre(pconn, ids[3])
    assert pret.etat_preparation(pconn, [azul], "tournoi", DEPUIS)["sorties"] == 1


def test_etat_dit_titre_introuvable_sans_boite_et_rangement(pconn):
    azul, ids = _jeu(pconn, "Azul", 3)
    vide, boites_vide = _jeu(pconn, "Vide", 1)
    pret.retirer_exemplaire(pconn, boites_vide[0])
    pret.affecter_emplacement(pconn, ids[0], "evenement", "Étagère B")
    pret.affecter_emplacement(pconn, ids[1], "evenement", "Étagère B")
    etat = pret.etat_preparation(pconn, [azul, "DISPARU", vide], "tournoi", DEPUIS)
    a, disparu, v = etat["titres"]
    assert a["emplacements"] == [("Étagère B", 2), (None, 1)] and a["disponibles"] == 3
    assert disparu["nom"] is None and disparu["au_parc"] == 0
    assert v["nom"] == "Vide" and v["au_parc"] == 0
    assert etat["disponibles"] == 3


def _deux_en_meme_temps(chemin, gestes):
    resultats, barriere = [], threading.Barrier(len(gestes))

    def faire(geste):
        c = sqlite3.connect(chemin, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            barriere.wait()
            resultats.append(geste(c))
        finally:
            c.close()

    fils = [threading.Thread(target=faire, args=(g,)) for g in gestes]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    return sorted(r["issue"] for r in resultats)


def test_deux_benevoles_meme_boite_et_dernier_compte(pconn, tmp_path):
    azul, ids = _jeu(pconn, "Azul", 3)
    chemin = tmp_path / "pret.db"
    # La même boîte : un seul l'obtient.
    issues = _deux_en_meme_temps(chemin, [lambda c: _sortir(c, ids[0], [azul])] * 2)
    assert issues == ["deja_sortie", "sortie"]
    # Le dernier compte (2 / 2) : deux boîtes différentes, une seule sort.
    issues = _deux_en_meme_temps(chemin, [lambda c, i=i: _sortir(c, ids[i], [azul], boites=2)
                                          for i in (1, 2)])
    assert issues == ["de_trop", "sortie"]
    assert pret.etat_preparation(pconn, [azul], "tournoi", DEPUIS)["sorties"] == 2


# ===========================================================================
# Le pont : scanner, cookies, gestion — bénévole par jeton, visiteur
# ===========================================================================
def _catalogue(nom="Azul", n=4):
    c = pret_db.get_connection()
    try:
        return _jeu(c, nom, n)
    finally:
        c.close()


def _seance_tournoi(etat="annonce", **k):
    c = tdb.get_connection()
    try:
        return _tournoi(c, etat, **k)
    finally:
        c.close()


def _texte(r):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", r.text)).split())


@pytest.fixture
def scene(visiteur):
    azul, ids = _catalogue("Azul", 4)
    dixit, autres = _catalogue("Dixit", 1)
    t = _seance_tournoi(refs=(azul,))
    return {"azul": azul, "ids": ids, "autre": autres[0], "t": t}


def test_visiteur_ne_voit_ni_ne_fait_rien(visiteur, scene):
    t = scene["t"]
    for chemin in ("/scanner", f"/scanner/sortir?code={scene['ids'][0]}", f"/tournoi/{t}/jeux"):
        assert visiteur.get(chemin).status_code == 403
    for chemin, corps in (("/scanner/preparer", {"id_creneau": t}), ("/scanner/sortir/forcer", {}),
                          ("/scanner/preparer/arreter", {}), ("/scanner/preparer/pas-besoin", {}),
                          ("/scanner/preparer/remontrer", {}), (f"/tournoi/{t}/jeux/lier", {})):
        assert visiteur.post(chemin, data=corps).status_code == 403
    # Même avec un cookie de préparation posé à la main : rien ne sort, aucun bandeau.
    visiteur.cookies.set(preparer.COOKIE_PREPARER, str(t))
    assert "Préparation des boîtes" not in visiteur.get("/catalogue").text
    assert visiteur.get(f"/scanner/sortir?code={scene['ids'][0]}").status_code == 403
    c = pret_db.get_connection()
    assert c.execute("SELECT COUNT(*) FROM prets").fetchone()[0] == 0
    c.close()
    # Jamais au public, jamais à l'écran de salle.
    for chemin in ("/catalogue", f"/tournoi/{t}", "/live/data"):
        assert "Boîtes à sortir" not in visiteur.get(chemin).text


def test_parcours_complet(benevole, scene, monkeypatch):
    lignes = []
    from app.routes import scanner
    monkeypatch.setattr(scanner.journal, "journaliser",
                        lambda request, module, action, **k: lignes.append((module, action, k)))
    t, ids = scene["t"], scene["ids"]
    page = _texte(benevole.get("/scanner"))
    assert "Boîtes à sortir bientôt" in page and "4 boîtes à sortir — 4 disponibles" in page
    r = benevole.post("/scanner/preparer", data={"id_creneau": t}, follow_redirects=False)
    assert r.status_code == 303 and benevole.cookies.get(preparer.COOKIE_PREPARER) == str(t)
    page = benevole.get("/scanner")
    assert 'data-scan-cible="/scanner/sortir?code="' in page.text
    assert "0 / 4" in _texte(page) and "Arrêter" in _texte(page)
    assert "Boîtes à sortir bientôt" not in _texte(page)
    # Bon titre.
    assert "Azul (" in _texte(benevole.get(f"/scanner/sortir?code={ids[0]}"))
    assert "1 / 4" in _texte(benevole.get("/scanner"))
    # Autre titre : un message, rien de sorti, deux gestes.
    r = benevole.get(f"/scanner/sortir?code={scene['autre']}")
    assert "n'est pas un jeu de la séance" in _texte(r) and 'role="alert"' in r.text
    assert 'action="/scanner/sortir/forcer"' in r.text and 'href="/scanner"' in r.text
    assert "1 / 4" in _texte(r)
    # Déjà sortie : la fiche est proposée.
    r = benevole.get(f"/scanner/sortir?code={ids[0]}")
    assert "déjà sorti pour un tournoi" in _texte(r) and f'href="/pret/{ids[0]}"' in r.text
    # Arrêter, puis reprendre : le compteur, lu en base, n'a rien perdu.
    benevole.post("/scanner/preparer/arreter")
    assert benevole.cookies.get(preparer.COOKIE_PREPARER) is None
    assert "1 déjà sortie" in _texte(benevole.get("/scanner"))
    benevole.post("/scanner/preparer", data={"id_creneau": t})
    # Sans JavaScript : la saisie de secours sort la boîte.
    assert "2 / 4" in _texte(benevole.get("/scanner/saisie", params={"code": ids[1]}))
    benevole.get(f"/scanner/sortir?code={ids[2]}")
    r = benevole.get(f"/scanner/sortir?code={ids[3]}")
    assert "préparation terminée" in _texte(r) and 'role="status"' in r.text
    assert benevole.cookies.get(preparer.COOKIE_PREPARER) is None
    assert "data-scan-cible" not in r.text
    # Fini : plus proposé.
    assert "Boîtes à sortir bientôt" not in _texte(benevole.get("/scanner"))
    # Journal : vocabulaire existant, module prêt.
    assert {(m, a) for m, a, _ in lignes} == {("pret", "sortie_tournoi")}
    assert sum(k["ok"] for _, _, k in lignes) == 4


def test_forcer_une_boite_d_un_autre_jeu(benevole, scene):
    benevole.post("/scanner/preparer", data={"id_creneau": scene["t"]})
    r = benevole.post("/scanner/sortir/forcer", data={"code": scene["autre"]})
    assert "Dixit" in _texte(r) and "sorti pour un tournoi" in _texte(r)
    c = pret_db.get_connection()
    assert pret.pret_en_cours(c, scene["autre"])["motif"] == "tournoi"
    c.close()
    # Hors préparation, « forcer » ne sort rien.
    benevole.post("/scanner/preparer/arreter")
    benevole.post("/scanner/sortir/forcer", data={"code": scene["ids"][0]})
    c = pret_db.get_connection()
    assert pret.pret_en_cours(c, scene["ids"][0]) is None
    c.close()


def test_animation_sort_pour_une_demo(benevole):
    dixit, ids = _catalogue("Dixit", 2)
    c = tdb.get_connection()
    e = _animation(c, refs=(dixit,))
    c.close()
    benevole.post("/scanner/preparer", data={"id_creneau": e})
    assert "sorti pour une démo" in _texte(benevole.get(f"/scanner/sortir?code={ids[0]}"))
    c = pret_db.get_connection()
    assert pret.pret_en_cours(c, ids[0])["motif"] == "demo"
    c.close()


def test_pas_besoin_pose_defait_invalide(benevole, scene):
    t = scene["t"]
    r = benevole.post("/scanner/preparer/pas-besoin", data={"id_creneau": t}, follow_redirects=False)
    assert r.headers["location"] == "/scanner"
    page = _texte(benevole.get("/scanner"))
    assert "Boîtes à sortir bientôt" not in page and "1 séance masquée" in page
    benevole.post("/scanner/preparer/remontrer")
    assert "Boîtes à sortir bientôt" in _texte(benevole.get("/scanner"))
    # Invalide : ignoré, jamais une erreur ; la valeur lisible reste prise en compte.
    benevole.cookies.delete(preparer.COOKIE_PAS_BESOIN)
    benevole.cookies.set(preparer.COOKIE_PAS_BESOIN, f"abc,,-3,{t},9999999999999999999999")
    r = benevole.get("/scanner")
    assert r.status_code == 200 and "1 séance masquée" in _texte(r)
    benevole.cookies.delete(preparer.COOKIE_PAS_BESOIN)
    benevole.cookies.set(preparer.COOKIE_PAS_BESOIN, "%%%")
    assert "Boîtes à sortir bientôt" in _texte(benevole.get("/scanner"))
    # Un retour sûr seulement.
    r = benevole.post("/scanner/preparer/pas-besoin", data={"id_creneau": t, "retour": "//ailleurs.example"},
                      follow_redirects=False)
    assert r.headers["location"] == "/scanner"


def test_cookie_de_preparation_invalide_ou_seance_disparue(benevole, scene):
    benevole.cookies.set(preparer.COOKIE_PREPARER, "abc")
    r = benevole.get("/scanner")
    assert r.status_code == 200 and "Préparation :" not in _texte(r)
    assert "data-scan-cible" not in r.text
    benevole.cookies.delete(preparer.COOKIE_PREPARER)
    # Une séance annulée entre-temps : le mode s'arrête, c'est dit, rien ne sort.
    benevole.post("/scanner/preparer", data={"id_creneau": scene["t"]})
    c = tdb.get_connection()
    ts.annuler_tournoi(c, scene["t"])
    c.close()
    r = benevole.get(f"/scanner/sortir?code={scene['ids'][0]}")
    assert "La préparation s'est arrêtée" in _texte(r) and "annulée" in _texte(r)
    assert benevole.cookies.get(preparer.COOKIE_PREPARER) is None
    c = pret_db.get_connection()
    assert pret.pret_en_cours(c, scene["ids"][0]) is None
    c.close()


@pytest.mark.parametrize("code, attendu", [("annule", "annulée"), ("sans_jeu", "Aucun jeu"),
                                           ("sans_boites", "nombre de boîtes")])
def test_preparer_refuse_dit_pourquoi(benevole, code, attendu):
    azul, _ = _catalogue()
    k = {"sans_jeu": {"refs": ()}, "sans_boites": {"boites": 0}}.get(code, {})
    t = _seance_tournoi("annule" if code == "annule" else "annonce", **{"refs": (azul,), **k})
    r = benevole.post("/scanner/preparer", data={"id_creneau": t}, follow_redirects=False)
    assert r.headers["location"] == f"/scanner?prep={code}"
    assert preparer.COOKIE_PREPARER not in r.headers.get("set-cookie", "")
    assert attendu in _texte(benevole.get(r.headers["location"]))
    # Un code venu de l'URL hors vocabulaire n'affiche rien.
    assert "Rien à préparer" not in _texte(benevole.get("/scanner?prep=<b>x</b>"))


def test_module_desactive_ni_propose_ni_prepare(benevole, scene):
    _regler("tournois", "desactive")
    assert "Boîtes à sortir" not in _texte(benevole.get("/scanner"))
    r = benevole.post("/scanner/preparer", data={"id_creneau": scene["t"]}, follow_redirects=False)
    assert r.headers["location"] == "/scanner?prep=introuvable"
    _regler("tournois", "benevoles")  # témoin : réservé aux bénévoles, ça marche
    assert "Boîtes à sortir bientôt" in _texte(benevole.get("/scanner"))


def test_rangement_et_preparation_un_seul_mode(benevole, scene):
    benevole.post("/scanner/preparer", data={"id_creneau": scene["t"]})
    benevole.post("/scanner/rangement/activer", data={"emplacement_texte": "Étagère B"})
    assert benevole.cookies.get(preparer.COOKIE_PREPARER) is None
    benevole.post("/scanner/preparer", data={"id_creneau": scene["t"]})
    assert benevole.cookies.get("rangement_actif") is None
    # Bandeau global partout ailleurs, pas sur le scanner (qui a le sien).
    page = benevole.get("/catalogue").text
    assert "Préparation des boîtes en cours" in page and 'action="/scanner/preparer/arreter"' in page
    assert "Préparation des boîtes en cours" not in benevole.get("/scanner").text
    r = benevole.post("/scanner/preparer/arreter", data={"retour": "/catalogue"}, follow_redirects=False)
    assert r.headers["location"] == "/catalogue"


def test_sans_preparation_le_scanner_ne_change_pas(benevole, scene):
    r = benevole.get("/scanner")
    assert "data-scan-cible" not in r.text and "Ouvrir la fiche de prêt" in r.text
    r = benevole.get("/scanner/saisie", params={"code": scene["ids"][0]}, follow_redirects=False)
    assert r.headers["location"] == f"/pret/{scene['ids'][0]}?saisi=1"
    # Sans préparation, /scanner/sortir n'écrit rien.
    benevole.get(f"/scanner/sortir?code={scene['ids'][0]}")
    c = pret_db.get_connection()
    assert pret.pret_en_cours(c, scene["ids"][0]) is None
    c.close()


def test_statistiques_et_sortis_inchanges(benevole, scene):
    benevole.post("/scanner/preparer", data={"id_creneau": scene["t"]})
    benevole.get(f"/scanner/sortir?code={scene['ids'][0]}")
    # /sortis la range « En tournoi », comme une sortie faite à la main.
    assert "En tournoi" in _texte(benevole.get("/sortis"))
    # Hors statistiques : aucune ligne aux motifs comptés.
    c = pret_db.get_connection()
    comptees = c.execute(f"SELECT COUNT(*) FROM prets WHERE motif {pret._SQL_MOTIFS_COMPTES}").fetchone()[0]
    toutes = c.execute("SELECT COUNT(*) FROM prets").fetchone()[0]
    c.close()
    assert (comptees, toutes) == (0, 1)


# ===========================================================================
# Jeux liés d'un tournoi, gestion, formation
# ===========================================================================
def test_jeux_lies_d_un_tournoi_suggeres_jamais_lies_d_office(benevole, monkeypatch):
    lignes = []
    from app.tournoi import routes_programme
    monkeypatch.setattr(routes_programme.journal, "journaliser",
                        lambda request, module, action, **k: lignes.append((module, action)))
    azul, _ = _catalogue("Azul", 1)
    _catalogue("Azul Pavillon d'été", 1)
    t = _seance_tournoi(refs=(), nom="Azul")
    page = _texte(benevole.get(f"/tournoi/{t}/jeux"))
    assert "au nom proche de « Azul »" in page and "Pavillon" in page
    c = tdb.get_connection()
    assert programme.jeux_element(c, t) == []
    c.close()
    benevole.post(f"/tournoi/{t}/jeux/lier", data={"reference_titre": azul})
    assert ("tournois", "tournoi_modifie") in lignes
    page = _texte(benevole.get(f"/tournoi/{t}/jeux"))
    assert "au nom proche" not in page and "Retirer" in page
    assert "Plus au catalogue" not in page
    r = benevole.post(f"/tournoi/{t}/jeux/lier", data={"reference_titre": "INVENTE"})
    assert "plus au catalogue" in _texte(r)
    benevole.post(f"/tournoi/{t}/jeux/delier", data={"reference_titre": azul})
    c = tdb.get_connection()
    assert programme.jeux_element(c, t) == []
    c.close()
    # Gestion et fiche y mènent ; la page publique montre le jeu lié.
    assert f'href="/tournoi/{t}/jeux"' in benevole.get(f"/tournoi/{t}/gerer").text
    assert f'href="/tournoi/{t}/jeux"' in benevole.get(f"/creneaux/{t}/modifier").text


def test_suggestion_par_le_mot_le_plus_long_et_aucune(benevole):
    _catalogue("Carcassonne", 1)
    t = _seance_tournoi(refs=(), nom="Grand tournoi Carcassonne")
    assert "Carcassonne" in _texte(benevole.get(f"/tournoi/{t}/jeux"))
    t2 = _seance_tournoi(refs=(), nom="Zzyzx")
    assert "Aucun jeu du catalogue ne ressemble à « Zzyzx »" in _texte(benevole.get(f"/tournoi/{t2}/jeux"))


def test_gestion_du_tournoi_montre_la_preparation(benevole, scene):
    page = _texte(benevole.get(f"/tournoi/{scene['t']}/gerer"))
    assert "Sortir les boîtes" in page and "4 boîtes à sortir — 4 disponibles" in page
    assert "Préparer la sortie des boîtes" in page
    t = _seance_tournoi(refs=())
    assert "Aucun jeu du catalogue n'est lié" in _texte(benevole.get(f"/tournoi/{t}/gerer"))


def test_formation_une_seance_a_preparer(tconn):
    refs = {f"Jeu {i}": f"REF{i}" for i in range(12)}
    formation.peupler_tournoi(tconn, list(refs), refs)
    proposees = sorties.a_proposer(tconn)
    assert len(proposees) == 1 and proposees[0]["boites"] == 4 and proposees[0]["refs"]
    # Sans références (catalogue inconnu), rien n'est lié, rien n'est proposé.
    formation.peupler_tournoi(tconn, list(refs))
    assert sorties.a_proposer(tconn) == []
