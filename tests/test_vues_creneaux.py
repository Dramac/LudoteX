"""
Les vues du programme (lot creneaux-5) : sélection unique, grille par lieu, règle de la
nuit sur les frises, « En ce moment », page publique d'un tournoi.

Dates : événement le samedi 14 novembre 2026.
"""

from __future__ import annotations

import itertools
import re
import time as horloge
from datetime import date, datetime, timedelta, timezone
from html import unescape

import pytest

from app import modules, services as pret
from app.services import FUSEAU_LOCAL
from app.tournoi import capacite, creneaux, grille, models, programme, services, trame, vues
from tests.outils_horloge import figer_horloge
from tests.test_import_programme import _regler, anonyme, conn  # noqa: F401 (fixtures)

SAMEDI = date(2026, 11, 14)
DIMANCHE = date(2026, 11, 15)
DEUX = {"programme", "tournois"}
JETON = "jeton-d-essai-des-vues"
PORTES = {"responsables": "Nom-Responsable-Interdit", "consigne_interne": "Consigne-Interdite",
          "gagnant": "Gagnant-Interdit"}
PSEUDO = "Pseudo-Interdit"


def utc(jour: date, heure: str) -> str:
    h, m = map(int, heure.split(":"))
    local = datetime(jour.year, jour.month, jour.day, h, m, tzinfo=FUSEAU_LOCAL)
    return local.astimezone(timezone.utc).isoformat()


def lieu(conn, nom, tables=None, actif=1) -> int:
    i = programme.creer_entree(conn, "lieux", nom, tables=tables)
    conn.execute("UPDATE lieux_creneaux SET actif = ? WHERE id_lieu = ?", (actif, i))
    conn.commit()
    return i


def poser(conn, titre, quand=None, duree=60, tournoi=False, etat="publie", **champs) -> int:
    valeurs = {"intitule": titre, "date_heure": quand, "duree_min": duree,
               "est_tournoi": int(tournoi), "etat": etat,
               "etat_tournoi": "prevu" if tournoi else None,
               "date_creation": "2026-11-01T10:00:00+00:00", **champs}
    cur = conn.execute(f"INSERT INTO creneaux ({', '.join(valeurs)}) "
                       f"VALUES ({', '.join('?' * len(valeurs))})", list(valeurs.values()))
    conn.commit()
    return cur.lastrowid


def calcul(conn, **kw):
    kw.setdefault("benevole", True)
    liste = vues.seances(conn, modules=DEUX, benevole=kw["benevole"])
    lieux = programme.lister_liste(conn, "lieux", actifs_seulement=False)
    return vues.grille_par_lieu(liste, lieux, SAMEDI, **kw)


def jour(donnees, j):
    return next(x for x in donnees["jours"] if x["date"] == j)


def blocs(j):
    return [b for l in j.get("lignes", []) for b in l["blocs"]]


def titres(liste):
    return [s["titre"] for s in liste]


def date_evenement(valeur="2026-11-14"):
    from app import db
    c = db.get_connection()
    pret.ecrire_parametre(c, "evenement_date", valeur)
    c.commit()
    c.close()


@pytest.fixture
def visiteur(anonyme, monkeypatch):
    """Sans jeton configuré, tout le monde est bénévole : il en faut un, qu'il n'a pas."""
    from fastapi.testclient import TestClient
    from app.main import app
    monkeypatch.setenv("PRET_TOKEN", JETON)
    date_evenement()
    return TestClient(app)


@pytest.fixture
def benevole(visiteur):
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    assert c.get("/acces", params={"jeton": JETON}, follow_redirects=False).status_code == 303
    return c


def veille_de_l_evenement(monkeypatch):
    """L'accueil ne montre la frise que s'il reste une séance à venir (lot
    accueil-2) : l'heure est figée la veille de SAMEDI, pour la route et
    pour le menu, qui lisent l'heure chacun de leur côté."""
    from app import menu
    ici = datetime.combine(SAMEDI - timedelta(days=1), datetime.min.time().replace(hour=12),
                           FUSEAU_LOCAL)
    figer_horloge(monkeypatch, ici, menu)


def lire(c, url="/grille"):
    r = c.get(url)
    assert r.status_code == 200, r.status_code
    return unescape(r.text)


# ===========================================================================
# La sélection : ce qui se montre, à qui
# ===========================================================================
def _tout(conn):
    """Un créneau par état possible, portes et pseudo remplis. {titre: id}"""
    ids = {}
    for i, e in enumerate(models.ETATS_CRENEAU):
        ids[f"P-{e}"] = poser(conn, f"P-{e}", utc(SAMEDI, "10:00"), etat=e, boites=7, **PORTES)
        for et in (*models.ETATS_TOURNOI_CRENEAU, None):
            t = f"T-{e}-{et}"
            ids[t] = poser(conn, t, utc(SAMEDI, "11:00"), tournoi=True, etat=e, etat_tournoi=et,
                           boites=7, **PORTES)
            conn.execute("INSERT INTO inscriptions (id_creneau, pseudo, code_desinscription, "
                         "date_inscription) VALUES (?, ?, ?, ?)",
                         (ids[t], PSEUDO, f"c{ids[t]}", "2026-11-01T10:00:00+00:00"))
    conn.commit()
    return ids


def _frise(conn):
    return {b.get("id_tournoi") or b.get("id_element")
            for j in programme.planning_fusionne(conn, [SAMEDI, DIMANCHE]) for b in j["blocs"]}


def test_le_public_voit_exactement_ce_que_montrent_les_listes(conn):
    _tout(conn)
    vus = {s["id"] for s in vues.seances(conn, modules=DEUX)}
    assert vus == _frise(conn)
    assert vus == ({t["id_tournoi"] for t in services.lister_tournois(conn)}
                   | {e["id_element"] for e in programme.lister_elements(conn)
                      if e["etat"] == "publie"})
    assert {s["etat"] for s in vues.seances(conn, modules=DEUX)} == {"publie"}


def test_si_la_visibilite_change_les_vues_suivent(conn, monkeypatch):
    """Une règle commune aux listes et aux vues : la restreindre restreint les deux."""
    _tout(conn)
    avant = {s["id"] for s in vues.seances(conn, modules=DEUX)}
    for sql in ("TOURNOI_PUBLIC_SQL", "ELEMENT_PUBLIC_SQL"):
        for m in (services, programme, vues):
            if hasattr(m, sql):
                assert getattr(m, sql) is getattr(creneaux, sql)
    # Les états eux-mêmes viennent de TOURNOIS_SQL, partagé aussi.
    for m in (services, vues):
        monkeypatch.setattr(m, "TOURNOIS_SQL", creneaux.TOURNOIS_SQL.replace(
            "'annonce'", "'brouillon'"))
    apres = {s["id"] for s in vues.seances(conn, modules=DEUX)}
    assert apres < avant and apres == _frise(conn)


def test_le_benevole_voit_tout_et_l_etat_est_dit(conn):
    ids = _tout(conn)
    par_titre = {s["titre"]: s for s in vues.seances(conn, modules=DEUX, benevole=True)}
    assert set(par_titre) == set(ids)
    for titre, s in par_titre.items():
        attendu = "annule" if "annule" in titre else "publie"
        if "brouillon" in titre or titre == "T-publie-None":
            attendu = "brouillon"
        assert s["etat"] == attendu, titre


@pytest.mark.parametrize("ep, et", itertools.product(modules.ETATS_VALIDES, repeat=2))
@pytest.mark.parametrize("qui", ["visiteur", "benevole"])
def test_modules_croises(conn, visiteur, benevole, ep, et, qui):
    poser(conn, "Titre-Programme", utc(SAMEDI, "10:00"), boites=3, id_lieu=lieu(conn, "Scène", 1))
    poser(conn, "Titre-Tournoi", utc(SAMEDI, "10:00"), tournoi=True, boites=5,
          id_lieu=lieu(conn, "Loges", 1))
    _regler("programme", ep)
    _regler("tournois", et)
    c = {"visiteur": visiteur, "benevole": benevole}[qui]
    r = c.get("/grille")
    if qui == "benevole":
        vus = {n for n, e in (("Programme", ep), ("Tournoi", et)) if e != "desactive"}
        attendu = 200 if vus else 404
    else:
        ouverts = {"Programme": ep, "Tournoi": et}
        vus = {n for n, e in ouverts.items() if e == "tous"} or {
            n for n, e in ouverts.items() if e == "discret"}
        attendu = 200 if vus else (404 if ep == et == "desactive" else 403)
    assert r.status_code == attendu
    page = unescape(r.text)
    for n in ("Programme", "Tournoi"):
        assert (f"Titre-{n}" in page) is (n in vus)
    if attendu == 200:
        assert ("3/1" in page) is (qui == "benevole" and "Programme" in vus)
        assert ("5/1" in page) is (qui == "benevole" and "Tournoi" in vus)


@pytest.mark.parametrize("et", modules.ETATS_VALIDES)
@pytest.mark.parametrize("qui", ["visiteur", "benevole"])
def test_programme_suit_la_visibilite_des_tournois(conn, visiteur, benevole, et, qui):
    moment = datetime.now(timezone.utc) - timedelta(minutes=5)
    date_evenement(grille.jour_de_programme(moment.astimezone(FUSEAU_LOCAL)).isoformat())
    poser(conn, "Titre-Tournoi", moment.isoformat(), tournoi=True)
    _regler("tournois", et)
    page = lire({"visiteur": visiteur, "benevole": benevole}[qui], "/programme")
    vu = et == "tous" or (qui == "benevole" and et != "desactive")
    # Deux fois : « En ce moment » et la frise.
    assert page.count("Titre-Tournoi") == (2 if vu else 0)
    assert ("href=\"/tournois\"" in page) is vu


@pytest.mark.parametrize("url", ["/grille", "/programme", "/"])
@pytest.mark.parametrize("qui", ["visiteur", "benevole"])
def test_ni_porte_ni_pseudo(conn, visiteur, benevole, url, qui, monkeypatch):
    veille_de_l_evenement(monkeypatch)
    _tout(conn)
    page = lire({"visiteur": visiteur, "benevole": benevole}[qui], url)
    assert "T-publie-prevu" in page
    for interdit in (*PORTES.values(), PSEUDO):
        assert interdit not in page


def test_le_module_ne_lit_aucune_porte():
    source = open(vues.__file__, encoding="utf-8").read()
    for mot in (*PORTES, "inscriptions", "pseudo"):
        assert mot not in source


def test_boites_et_capacite_aux_benevoles_seulement(conn, visiteur, benevole):
    l = lieu(conn, "Scène", 2)
    poser(conn, "Gros", utc(SAMEDI, "14:00"), boites=5, id_lieu=l)
    page = lire(visiteur)
    assert "Gros" in page and "Scène" in page
    for mot in ("boîte", "table", "trop plein", "5/2", "Sans date", "Gérer le programme"):
        assert mot not in page, mot
    page = lire(benevole)
    assert "5 boîtes" in page and "5/2" in page and "Lieu trop plein" in page
    assert "2 tables" in page and "5 tables occupées pour 2" in page
    assert all(s["boites"] is None for s in vues.seances(conn, modules=DEUX))


def test_brouillons_et_annules(conn, visiteur, benevole):
    p = poser(conn, "Pas-prêt", utc(SAMEDI, "10:00"), etat="brouillon")
    a = poser(conn, "Tombé", utc(SAMEDI, "11:00"), tournoi=True, etat="annule")
    e = poser(conn, "Elt-tombé", utc(SAMEDI, "12:00"), etat="annule")
    s = poser(conn, "Sans-jour")
    page = lire(visiteur)
    for t in ("Pas-prêt", "Tombé", "Elt-tombé", "Sans-jour", "Brouillon", "Annulé"):
        assert t not in page
    page = lire(benevole)
    assert "Brouillon" in page and "<s>Tombé</s>" in page and "<s>Elt-tombé</s>" in page
    assert page.count("Annulé</span>") == 2
    for i in (p, a, e, s):
        assert f'href="/creneaux/{i}/modifier"' in page
        assert benevole.get(f"/creneaux/{i}/modifier").status_code == 200


def test_chaque_bloc_mene_a_sa_page(conn, visiteur):
    t = poser(conn, "Duel", utc(SAMEDI, "10:00"), tournoi=True)
    e = poser(conn, "Quiz", utc(SAMEDI, "10:00"))
    page = lire(visiteur)
    for url in (f"/tournoi/{t}", f"/programme/{e}"):
        assert f'href="{url}"' in page
        assert visiteur.get(url, follow_redirects=False).status_code == 200


def test_jeton_absent_tout_le_monde_est_benevole(conn, anonyme):
    """Comportement de l'application, pas de la page : d'où le jeton des autres essais."""
    date_evenement()
    poser(conn, "Pas-prêt", utc(SAMEDI, "10:00"), etat="brouillon")
    assert "Pas-prêt" in lire(anonyme)


# ===========================================================================
# La grille : jours et lieux
# ===========================================================================
def test_sans_seance(conn, visiteur):
    page = lire(visiteur)
    assert page.count("Rien de prévu ce jour-là.") == 2
    assert 'class="lieux-grille"' not in page


@pytest.mark.parametrize("valeur", ["", "n'importe quoi", "2026-13-45"])
def test_sans_date_d_evenement(conn, visiteur, benevole, valeur):
    poser(conn, "Quiz", utc(SAMEDI, "10:00"))
    date_evenement(valeur)
    for c in (visiteur, benevole):
        page = lire(c)
        assert "Aucune date d'événement" in page and "Quiz" not in page


def test_jours_de_l_edition(conn):
    for titre, j in (("Montage", SAMEDI - timedelta(days=1)), ("Veille", SAMEDI - timedelta(days=30)),
                     ("Vieux", SAMEDI - timedelta(days=31)), ("Lundi", SAMEDI + timedelta(days=2))):
        poser(conn, titre, utc(j, "18:00"))
    d = calcul(conn)
    assert [j["date"] for j in d["jours"]] == [
        SAMEDI - timedelta(days=30), SAMEDI - timedelta(days=1), SAMEDI, DIMANCHE,
        SAMEDI + timedelta(days=2)]
    assert [j["vide"] for j in d["jours"]] == [False, False, True, True, False]


@pytest.mark.parametrize("date_heure", ["", "pas une date", "0001-01-01T00:00:00+00:00",
                                        "9999-12-31T23:59:00+00:00"])
def test_debut_illisible_est_sans_date(conn, date_heure):
    poser(conn, "Bizarre", date_heure)
    assert titres(calcul(conn)["sans_date"]) == ["Bizarre"]
    assert calcul(conn, benevole=False)["sans_date"] == []


def test_lignes_dans_l_ordre(conn):
    c, a = lieu(conn, "Zone C"), lieu(conn, "Zone A")
    vieux = lieu(conn, "Ancien", actif=0)
    lieu(conn, "Jamais", actif=0)
    for titre, kw in (("1", {"id_lieu": a}), ("2", {"id_lieu": vieux}),
                      ("3", {"lieu_libre": "Couloir"}), ("4", {})):
        poser(conn, titre, utc(SAMEDI, "10:00"), **kw)
    j = jour(calcul(conn), SAMEDI)
    assert [(l["nom"], titres(l["blocs"])) for l in j["lignes"]] == [
        ("Zone C", []), ("Zone A", ["1"]), ("Ancien (archivé)", ["2"]),
        ("Couloir", ["3"]), (vues.LIEU_A_PRECISER, ["4"])]
    # Chaque lieu ouvre par sa ligne de titre, puis ses séances.
    assert c and [(l["ligne_titre"], l["ligne"]) for l in j["lignes"]] == [
        (2, 3), (4, 5), (6, 7), (8, 9), (10, 11)]
    assert [l["libre"] for l in j["lignes"]] == [False, False, False, True, False]


def test_une_ligne_par_lieu_tape_a_la_main(conn):
    """Plus de ligne fourre-tout « Autre lieu » : chaque texte a la sienne, par
    ordre alphabétique ; casse et espaces ne font pas deux lignes."""
    lieu(conn, "Zone A")
    for titre, texte in (("1", "Scène"), ("2", "Loges"), ("3", "scène "),
                         ("4", "En face  de la ludothèque")):
        poser(conn, titre, utc(SAMEDI, "16:00"), lieu_libre=texte)
    j = jour(calcul(conn), SAMEDI)
    assert [(l["nom"], titres(l["blocs"])) for l in j["lignes"]] == [
        ("Zone A", []), ("En face de la ludothèque", ["4"]), ("Loges", ["2"]),
        ("Scène", ["1", "3"])]
    _verifier(j)


def test_lieu_tape_a_la_main_dit_aux_benevoles_seulement(conn, visiteur, benevole):
    poser(conn, "Quiz", utc(SAMEDI, "16:00"), lieu_libre="Scène")
    assert "hors de la liste des lieux" in lire(benevole)
    page = lire(visiteur)
    assert "hors de la liste des lieux" not in page
    assert "Autre lieu" not in page and "<h3>Scène</h3>" in page


# ===========================================================================
# La grille : l'axe et les positions
# ===========================================================================
def _position(b):
    return tuple(int(x) for x in b["colonnes"].split(" / "))


def _verifier(j):
    """Invariant : deux blocs d'une même ligne ne se recouvrent jamais, même à l'œil."""
    occupees = set()
    for b in blocs(j):
        a, z = _position(b)
        assert a < z
        for col in range(a, z):
            assert (b["ligne"], col) not in occupees, b["titre"]
            occupees.add((b["ligne"], col))
        assert sum(j["poids"][a - 2:z - 2]) >= vues.LARGEUR_MIN - 0.5
    assert len(j["poids"]) + 1 >= max(_position(b)[1] for b in blocs(j)) - 1


def test_la_nuit_est_sous_la_veille(conn):
    poser(conn, "Soir", utc(SAMEDI, "22:00"), 60)
    poser(conn, "Nuit", utc(DIMANCHE, "00:30"), 60)
    poser(conn, "Matin", utc(DIMANCHE, "06:00"), 60)
    d = calcul(conn)
    samedi = jour(d, SAMEDI)
    assert titres(blocs(samedi)) == ["Soir", "Nuit"]
    assert titres(blocs(jour(d, DIMANCHE))) == ["Matin"]
    assert [h["label"] for h in samedi["heures"]] == ["22h", "23h", "minuit", "1h"]
    assert [h["minuit"] for h in samedi["heures"]] == [False, False, True, False]
    assert blocs(samedi)[1]["heure_txt"] == "0h30 – 1h30"


@pytest.mark.parametrize("a, duree_a, b, bout_a_bout", [
    ("14:00", 60, "15:00", True), ("14:10", 45, "14:55", True), ("14:07", 10, "14:17", True),
    ("14:00", 1, "14:01", True), ("14:00", 61, "15:00", False), ("14:00", 60, "14:59", False)])
def test_bout_a_bout_et_hors_demi_heure(conn, a, duree_a, b, bout_a_bout):
    poser(conn, "A", utc(SAMEDI, a), duree_a)
    poser(conn, "B", utc(SAMEDI, b), 10)
    j = jour(calcul(conn), SAMEDI)
    ba, bb = blocs(j)
    assert (ba["voie"] == bb["voie"]) is bout_a_bout
    assert (_position(ba)[1] <= _position(bb)[0]) is bout_a_bout
    _verifier(j)


def test_le_court_elargit_l_axe_de_toutes_les_lignes(conn):
    poser(conn, "Éclair", utc(SAMEDI, "14:10"), 10, id_lieu=lieu(conn, "X"))
    poser(conn, "Long", utc(SAMEDI, "14:00"), 120, id_lieu=lieu(conn, "Y"))
    j = jour(calcul(conn), SAMEDI)
    eclair, long_ = blocs(j)
    a, z = _position(eclair)
    assert sum(j["poids"][a - 2:z - 2]) == pytest.approx(vues.LARGEUR_MIN, abs=0.1)
    assert j["total"] == pytest.approx(120 - 10 + vues.LARGEUR_MIN, abs=0.1)
    assert _position(long_) == (2, len(j["poids"]) + 2)


def test_sans_duree(conn):
    for duree in (None, 0):
        poser(conn, "X", utc(SAMEDI, "14:00"), duree)
    assert {b["heure_txt"] for b in blocs(jour(calcul(conn), SAMEDI))} == {"14h – 15h"}


def test_secondes_et_duree_absurde(conn):
    poser(conn, "Secondes", "2026-11-14T13:00:42.5+00:00", 60)
    poser(conn, "Négatif", utc(SAMEDI, "14:00"), -5)
    poser(conn, "Énorme", utc(SAMEDI, "14:00"), 10 ** 9)
    for j in calcul(conn)["jours"]:
        _verifier(j)


def test_heure_d_hiver(conn):
    """Nuit du 24 au 25 octobre 2026 : deux fois 2h, sept heures réelles de 22h à 4h."""
    j = date(2026, 10, 24)
    poser(conn, "Nuit blanche", utc(j, "22:00"), 7 * 60)
    # 2:30 (été) puis, trente minutes plus tard, 2:00 (hiver).
    poser(conn, "Avant", "2026-10-25T00:30:00+00:00", 30, lieu_libre="X")
    poser(conn, "Après", "2026-10-25T01:00:00+00:00", 30, lieu_libre="X")
    d = jour(calcul(conn), j)
    assert [h["label"] for h in d["heures"]] == [
        "22h", "23h", "minuit", "1h", "2h", "2h", "3h"]
    par = {b["titre"]: b for b in blocs(d)}
    assert par["Nuit blanche"]["heure_txt"] == "22h – 4h"
    assert (par["Avant"]["voie"], par["Après"]["voie"]) == (0, 0)
    assert _position(par["Avant"])[1] == _position(par["Après"])[0]
    _verifier(d)


def test_plus_de_vingt_quatre_heures(conn):
    poser(conn, "Expo", utc(SAMEDI, "10:00"), 32 * 60)
    poser(conn, "Quiz", utc(DIMANCHE, "14:00"), 60)
    poser(conn, "Soir", utc(SAMEDI, "20:00"), 60)
    d = calcul(conn)
    s, dim = jour(d, SAMEDI), jour(d, DIMANCHE)
    expo_s = next(b for b in blocs(s) if b["titre"] == "Expo")
    expo_d = next(b for b in blocs(dim) if b["titre"] == "Expo")
    # L'axe du samedi s'arrête aux autres séances, pas à la nuit.
    assert [s["heures"][0]["label"], s["heures"][-1]["label"]] == ["10h", "20h"]
    assert expo_s["continue"] and not expo_s["suite"]
    assert expo_d["suite"] and not expo_d["continue"]
    assert expo_s["heure_txt"] == "samedi 14 10h – dimanche 15 18h"
    assert [dim["heures"][0]["label"], dim["heures"][-1]["label"]] == ["14h", "17h"]
    for x in (s, dim):
        _verifier(x)


def test_longue_seule_toute_la_fin_de_semaine(conn):
    poser(conn, "Expo", utc(SAMEDI, "10:00"), 60 * 60)
    for j in calcul(conn)["jours"]:
        assert titres(blocs(j)) == ["Expo"]
        _verifier(j)


def test_occupation_et_alerte(conn):
    l = lieu(conn, "Scène", 2)
    poser(conn, "A", utc(SAMEDI, "14:00"), 120, id_lieu=l)
    poser(conn, "B", utc(SAMEDI, "15:00"), 120, id_lieu=l, boites=2, etat="brouillon")
    poser(conn, "C", utc(SAMEDI, "15:00"), 60, id_lieu=l, boites=9, etat="annule")
    j = jour(calcul(conn), SAMEDI)
    assert [(o["prises"], o["trop"], o["heure_txt"]) for o in j["lignes"][0]["occupation"]] == [
        (1, False, "14h – 15h"), (3, True, "15h – 16h"), (2, False, "16h – 17h")]
    assert j["alertes"] == ["Scène, samedi 14 novembre de 15h à 16h : "
                            "3 tables occupées pour 2"]
    assert jour(calcul(conn, benevole=False), SAMEDI)["alertes"] == []


def test_l_alerte_de_nuit_est_sous_la_veille(conn):
    l = lieu(conn, "Scène", 1)
    poser(conn, "Nuit", utc(DIMANCHE, "00:30"), 60, id_lieu=l, boites=2)
    d = calcul(conn)
    assert len(jour(d, SAMEDI)["alertes"]) == 1 and jour(d, DIMANCHE)["alertes"] == []


def test_occupation_et_depassements_d_accord():
    """`depassements` découle d'`occupation` : mêmes minutes de trop, au hasard (graine fixe)."""
    import random
    alea = random.Random(5)
    for _ in range(60):
        cs = [{"id_lieu": 1, "etat": "publie", "boites": alea.choice([None, 1, 2, 4]),
               "date_heure": f"2026-11-14T{alea.randint(8, 20):02d}:{alea.choice([0, 10, 30]):02d}:00+00:00",
               "duree_min": alea.choice([None, 10, 45, 180])} for _ in range(9)]
        trop = timedelta()
        for a, b, n in capacite.occupation(cs, 1):
            if n > 3:
                trop += b - a
        deps = capacite.depassements(cs, [{"id_lieu": 1, "nom": "X", "tables": 3}])
        assert sum((d.fin - d.debut for d in deps), timedelta()) == trop
        assert all(x.fin < y.debut for x, y in zip(deps, deps[1:]))


def test_deux_cents_seances(conn, benevole):
    ids = [lieu(conn, f"Lieu {n}", 3) for n in range(6)]
    def remplir(n):
        for i in range(n):
            poser(conn, f"Séance {i}", utc(SAMEDI + timedelta(days=i % 2), f"{8 + i % 14}:{i % 60:02d}"),
                  10 + i % 170, tournoi=bool(i % 3), id_lieu=ids[i % 6])
    def requetes():
        n = []
        conn.set_trace_callback(n.append)
        d = calcul(conn)
        conn.set_trace_callback(None)
        return len(n), d
    remplir(5)
    peu, _ = requetes()
    remplir(195)
    beaucoup, d = requetes()
    assert peu == beaucoup <= 3
    for j in d["jours"]:
        _verifier(j)
    debut = horloge.perf_counter()
    page = lire(benevole)
    assert horloge.perf_counter() - debut < 3
    assert page.count('class="lieux-bloc ') == 200


# ===========================================================================
# La page
# ===========================================================================
HOSTILE = """<script>alert(1)</script>"><img src=x onerror=y>"""


@pytest.mark.parametrize("url", ["/grille", "/programme", "/"])
def test_titre_hostile_echappe(conn, benevole, url):
    moment = datetime.now(timezone.utc) - timedelta(minutes=5)
    date_evenement(grille.jour_de_programme(moment.astimezone(FUSEAU_LOCAL)).isoformat())
    for tournoi in (False, True):
        poser(conn, HOSTILE, moment.isoformat(), tournoi=tournoi, jeu=HOSTILE + "j",
              lieu_libre=HOSTILE)
    lieu(conn, HOSTILE + "lieu", 2)
    brut = benevole.get(url).text
    assert "<script>alert" not in brut and "<img src=x" not in brut
    assert "&lt;script&gt;alert" in brut


def test_structure_accessible(conn, visiteur):
    l = lieu(conn, "Scène")
    poser(conn, "Tard", utc(SAMEDI, "16:00"), tournoi=True, id_lieu=l)
    poser(conn, "Tôt", utc(SAMEDI, "14:00"), id_lieu=l)
    poser(conn, "Ailleurs", utc(SAMEDI, "09:00"), lieu_libre="Couloir")
    page = lire(visiteur)
    corps = page[page.index('id="contenu"'):]
    assert re.findall(r"<h([1-6])", corps[:corps.index("Dimanche")]).count("1") == 1
    # Ordre de lecture : lieu, puis heure.
    assert corps.index("Tôt") < corps.index("Tard") < corps.index("Ailleurs")
    assert 'role="region"' in corps and 'tabindex="0"' in corps and "aria-label=\"Grille du" in corps
    bloc = re.search(r'<a class="lieux-bloc lieux-bloc--tournoi".*?</a>', corps, re.S).group()
    texte = " ".join(re.sub(r"<[^>]+>", " ", bloc).split())
    assert texte == "🏆 Tournoi Tard 16h – 17h , Scène"
    assert "title=" not in bloc
    assert "<script" not in corps[:corps.index("<footer")]


def test_ancre_du_jour_courant(conn, visiteur):
    auj = grille.jour_de_programme(datetime.now(FUSEAU_LOCAL))
    date_evenement(auj.isoformat())
    page = lire(visiteur)
    assert f'href="#jour-{auj.isoformat()}" aria-current="date"' in page
    assert f'id="jour-{auj.isoformat()}"' in page


@pytest.mark.parametrize("url", ["/programme", "/tournois", "/programme/gestion"])
def test_liens_vers_la_grille(conn, benevole, url):
    assert 'href="/grille"' in lire(benevole, url)


def test_liens_de_la_grille(conn, visiteur, benevole):
    assert 'href="/programme/gestion"' in lire(benevole)
    corps = lire(visiteur).split('id="contenu"')[1].split("<footer")[0]
    assert 'href="/programme"' in corps and 'href="/tournois"' in corps
    _regler("tournois", "desactive")
    corps = lire(visiteur).split('id="contenu"')[1].split("<footer")[0]
    assert 'href="/tournois"' not in corps and "🏆 Tournoi" not in corps


def test_accueil_mene_a_la_grille_quand_il_a_une_frise(conn, visiteur, monkeypatch):
    # Le contenu seul : le menu mène à la grille sur toutes les pages, et le
    # bouton « Programme » de l'accueil aussi (lot agenda-3b) ; c'est le lien
    # « Voir la grille par lieu » de la frise qui suit la frise.
    lien = 'class="lien lieux-cible" href="/grille"'
    veille_de_l_evenement(monkeypatch)

    def contenu():
        return lire(visiteur, "/").split('id="contenu"')[1].split("<footer")[0]
    assert lien not in contenu()
    poser(conn, "Quiz", utc(SAMEDI, "10:00"))
    assert lien in contenu()


def test_une_seule_route_grille():
    from app.main import app
    assert [r.path for r in app.routes if getattr(r, "path", "").startswith("/grille")] == ["/grille"]


# ===========================================================================
# La nuit sur les frises
# ===========================================================================
def test_une_seule_regle_de_la_nuit():
    assert trame.FIN_DE_NUIT is grille.FIN_DE_NUIT
    for h in range(24):
        dt = datetime(2026, 11, 15, h, 30, tzinfo=FUSEAU_LOCAL)
        assert grille.jour_de_programme(dt) == trame.jour_et_debut(dt.isoformat())[0]


@pytest.mark.parametrize("tournoi", [False, True])
@pytest.mark.parametrize("heure, attendu", [("23:30", SAMEDI), ("00:30", SAMEDI),
                                            ("05:59", SAMEDI), ("06:00", DIMANCHE)])
def test_frise_range_la_nuit_sous_la_veille(conn, tournoi, heure, attendu):
    poser(conn, "X", utc(SAMEDI if heure == "23:30" else DIMANCHE, heure), 60, tournoi=tournoi)
    frise = programme.planning_fusionne(conn, [SAMEDI, DIMANCHE])
    assert [j["date"] for j in frise if not j["vide"]] == [attendu]


@pytest.mark.parametrize("tournoi", [False, True])
def test_frise_ne_coupe_plus_a_minuit(conn, tournoi):
    poser(conn, "X", utc(SAMEDI, "23:00"), 150, tournoi=tournoi)
    b = programme.planning_fusionne(conn, [SAMEDI])[0]["blocs"][0]
    assert b["heure_txt"] == "23h – 1h30" and b["row_span"] == 5


def test_frise_bornee_a_six_heures_mais_l_heure_dite_est_vraie(conn):
    poser(conn, "X", utc(SAMEDI, "22:00"), 600)
    j = programme.planning_fusionne(conn, [SAMEDI])[0]
    assert j["blocs"][0]["heure_txt"] == "22h – 8h" and j["nb_slots"] == 16


def test_frise_une_seance_courte_n_en_cache_pas_une_autre(conn):
    poser(conn, "Éclair", utc(SAMEDI, "14:10"), 10)
    poser(conn, "Suivante", utc(SAMEDI, "14:20"), 30, tournoi=True)
    poser(conn, "Plus tard", utc(SAMEDI, "14:50"), 45)
    blocs_ = programme.planning_fusionne(conn, [SAMEDI])[0]["blocs"]
    cases = [(b["col"], r) for b in blocs_ for r in range(b["row_debut"], b["row_debut"] + b["row_span"])]
    assert len(cases) == len(set(cases))


def test_frise_heure_d_hiver(conn):
    poser(conn, "X", "2026-10-24T23:30:00+00:00", 120)     # 1h30, heure d'été
    b = programme.planning_fusionne(conn, [date(2026, 10, 24)])[0]["blocs"][0]
    assert b["heure_txt"] == "1h30 – 2h30"


# ===========================================================================
# /programme : calendrier, filtres, « En ce moment »
# ===========================================================================
def test_calendrier_montre_les_tournois_et_filtre_les_deux_genres(conn, visiteur):
    t1, t2 = programme.creer_type(conn, "Type-Un"), programme.creer_type(conn, "Type-Deux")
    pub = programme.creer_entree(conn, "publics", "Géants")
    ids = {}
    for nom, tournoi, idt in (("E-un", 0, t1), ("E-deux", 0, t2), ("T-un", 1, t1), ("T-deux", 1, t2)):
        ids[nom] = poser(conn, nom, utc(SAMEDI, "10:00"), tournoi=bool(tournoi), id_type=idt)
    for nom in ("E-un", "T-deux"):
        conn.execute("INSERT INTO creneaux_publics (id_creneau, id_public) VALUES (?, ?)",
                     (ids[nom], pub))
    conn.commit()
    def vus(q=""):
        page = lire(visiteur, "/programme" + q)
        return {n for n in ids if f">{n}<" in page.replace("🏆 ", "")}
    assert vus() == set(ids)
    assert vus(f"?type={t1}") == {"E-un", "T-un"}
    assert vus(f"?public={pub}") == {"E-un", "T-deux"}
    assert vus(f"?type={t2}&public={pub}") == {"T-deux"}
    assert vus("?jour=2026-11-15") == set()


def _s(titre, debut, duree=60, **kw):
    d = datetime(2026, 11, 14, tzinfo=timezone.utc) + timedelta(minutes=debut)
    return {"titre": titre, "debut": d, "fin": d + timedelta(minutes=duree), "etat": "publie",
            "deroule": None, **kw}


def test_maintenant_bornes():
    instant = datetime(2026, 11, 14, 10, tzinfo=timezone.utc)
    m = vues.maintenant([
        _s("fini", 540), _s("commence", 600), _s("finit", 541), _s("bientôt", 601),
        _s("2 h", 720), _s("2 h 01", 721), _s("terminé", 590, deroule="termine"),
        _s("brouillon", 590, etat="brouillon"), _s("annulé", 590, etat="annule"),
        _s("lancé", 590, deroule="lance"), {**_s("sans", 0), "debut": None}], instant)
    assert titres(m["en_cours"]) == ["commence", "finit", "lancé"]
    assert titres(m["ensuite"]) == ["bientôt", "2 h"]


def test_en_ce_moment_sur_la_page(conn, visiteur):
    page = lire(visiteur, "/programme")
    assert "En ce moment" not in page and "Ensuite" not in page
    moment = datetime.now(timezone.utc)
    poser(conn, "Là", (moment - timedelta(minutes=10)).isoformat())
    poser(conn, "Après", (moment + timedelta(minutes=40)).isoformat(), tournoi=True)
    poser(conn, "Caché", moment.isoformat(), etat="brouillon")
    page = lire(visiteur, "/programme")
    assert page.index("En ce moment") < page.index("Là") < page.index("Ensuite") < page.index("Après")
    assert "Caché" not in page


def test_en_ce_moment_ne_dit_pas_les_brouillons_au_benevole(conn, benevole):
    poser(conn, "Caché", datetime.now(timezone.utc).isoformat(), etat="brouillon")
    assert "Caché" not in lire(benevole, "/programme")


# ===========================================================================
# Page publique d'un tournoi
# ===========================================================================
def _tournoi_complet(conn, **kw):
    t = programme.creer_type(conn, "Défi", "⚡")
    i = poser(conn, "Duel", utc(SAMEDI, "10:00"), tournoi=True, id_type=t,
              format="un_contre_un", description="Trois <b>manches</b>.", boites=9, **PORTES, **kw)
    conn.execute("INSERT INTO creneaux_publics VALUES (?, (SELECT MIN(id_public) "
                 "FROM publics_programme))", (i,))
    conn.commit()
    return i


def test_page_tournoi_complete(conn, visiteur):
    r = visiteur.get(f"/tournoi/{_tournoi_complet(conn)}").text
    page = unescape(r)
    for mot in ("⚡ Défi", models.LIBELLES_FORMATS["un_contre_un"], "Public visé", "Trois"):
        assert mot in page
    assert "Trois &lt;b&gt;manches" in r
    # Le gagnant y est public (lot creneaux-6b) ; les deux autres portes, jamais.
    for mot in ("boîte", "Boîte", PORTES["responsables"], PORTES["consigne_interne"]):
        assert mot not in page
    assert PORTES["gagnant"] in page


def test_page_tournoi_vide_n_a_rien_de_plus(conn, visiteur):
    page = lire(visiteur, f"/tournoi/{poser(conn, 'Duel', utc(SAMEDI, '10:00'), tournoi=True)}")
    for mot in ("<dt>Type", "<dt>Format", "<dt>Public visé", "descriptif"):
        assert mot not in page


def test_page_tournoi_brouillon_n_en_dit_pas_plus(conn, benevole):
    page = lire(benevole, f"/tournoi/{_tournoi_complet(conn, etat='brouillon')}")
    for mot in ("Défi", "Trois", "Public visé"):
        assert mot not in page
