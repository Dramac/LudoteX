"""
L'écran de salle en trois colonnes (lot creneaux-6d) : le programme du jour, les
gagnants du jour et leur annonce, les cases du bureau, la compatibilité.

Deux instants fixes : la sélection se lit à une heure choisie, jamais à celle de la
machine qui joue les tests. Chaque refus a son témoin : la même donnée paraît quand la
condition tombe. Ce qui se mesure (pages, tailles, minuteries) se joue dans un vrai
navigateur, à la fin, s'il y en a un (`playwright`), et jamais autrement.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import journal, modules, sauvegarde
from app import services as pret
from app.routes import live
from app.services import FUSEAU_LOCAL, local_vers_utc_iso
from app.tournoi import db as tdb
from app.tournoi import gagnant, inscrits, models, programme, services, vues
from tests.test_import_programme import _regler, anonyme, client, conn  # noqa: F401
from tests.test_tournoi_annule import _tournoi, benevole, visiteur  # noqa: F401

NOM = "Zebulon-Le-Discret"          # premier inscrit des tournois de `_tournoi`
LIBRE = "Gagnante-Sur-Papier-QX7"
DEUX = {"tournois", "programme"}
JOUR = date(2026, 11, 14)
GABARIT = Path("app/templates/live.html")


def _a(heure: str, jour: date = JOUR) -> str:
    return local_vers_utc_iso(f"{jour.isoformat()}T{heure}")


def _instant(heure: str = "14:18", jour: date = JOUR) -> datetime:
    return datetime.fromisoformat(_a(heure, jour)).astimezone(timezone.utc)


def _t(conn, nom, heure="15:00", etat="annonce", jour=JOUR, date_heure=0, **champs):
    """Un tournoi de ce nom, amené à `etat`."""
    quand = _a(heure, jour) if date_heure == 0 else date_heure
    t = _tournoi(conn, "annonce" if etat == "annule" else etat, nom=nom,
                 date_heure=quand, **champs)
    if etat == "annule":
        assert services.annuler_tournoi(conn, t)
    return t


def _p(conn, nom, heure="15:00", etat="publie", jour=JOUR, **champs):
    """Une animation de ce nom, amenée à `etat`."""
    i = programme.creer_element(conn, intitule=nom, date_heure=_a(heure, jour), **champs)
    if etat != "brouillon":
        programme.changer_etat(conn, i, "publie")
    if etat == "annule":
        programme.changer_etat(conn, i, "annule")
    return i


def _jour(conn, heure="14:18", jour=JOUR, modules=DEUX):
    # Comme la route : un tournoi qui a un gagnant est joué.
    return vues.aujourd_hui(conn, modules=modules, instant=_instant(heure, jour),
                            joues=gagnant.tournois_avec_gagnant(conn))


def _statuts(conn, *a, **k):
    return {s["titre"]: s["statut"] for s in _jour(conn, *a, **k)}


# ===========================================================================
# 1. Aujourd'hui : la sélection
# ===========================================================================
@pytest.mark.parametrize("etat, heure, attendu", [
    ("annonce", "15:00", "a_venir"), ("inscriptions", "15:00", "a_venir"),
    ("annonce", "20:00", "a_venir"), ("lance", "15:00", "en_cours"),
    ("annonce", "14:00", "en_cours"), ("inscriptions", "14:00", "en_cours"),
    ("lance", "14:00", "en_cours"),
    # Lancé, et son heure de fin passée (14:18 ici, durée 60 min) : il déborde peut-être,
    # une heure au plus ; ensuite il a été oublié.
    ("lance", "12:30", "en_cours"), ("lance", "10:00", None), ("annonce", "12:30", None),
    ("termine", "14:00", None), ("termine", "15:00", None),
    ("brouillon", "15:00", None), ("brouillon", "14:00", None),
    ("annule", "15:00", "annule"), ("annule", "14:00", None), ("annule", "17:00", None),
])
def test_chaque_etat_d_un_tournoi(conn, etat, heure, attendu):
    _t(conn, "Azul", heure, etat, duree_min=60)
    assert _statuts(conn) == ({"Azul": attendu} if attendu else {})


@pytest.mark.parametrize("etat, heure, attendu", [
    ("publie", "15:00", "a_venir"), ("publie", "14:00", "en_cours"),
    ("publie", "10:00", None), ("brouillon", "15:00", None),
    ("annule", "15:00", "annule"), ("annule", "14:00", None), ("annule", "17:00", None),
])
def test_chaque_etat_d_une_animation(conn, etat, heure, attendu):
    _p(conn, "Contes", heure, etat, duree_min=60)
    assert _statuts(conn) == ({"Contes": attendu} if attendu else {})


@pytest.mark.parametrize("tournoi", [True, False])
def test_annule_que_le_public_n_a_jamais_vu(conn, tournoi):
    i = (_t if tournoi else _p)(conn, "Surprise", "15:00", "annule")
    assert _statuts(conn) == {"Surprise": "annule"}                 # témoin
    conn.execute("UPDATE creneaux SET jamais_public = 1 WHERE id_creneau = ?", (i,))
    conn.commit()
    assert _statuts(conn) == {}


@pytest.mark.parametrize("cas", DEUX)
def test_un_module_absent_ne_verse_rien(conn, cas):
    _t(conn, "Azul", "15:00")
    _t(conn, "Azul-annulé", "15:10", "annule")
    _p(conn, "Contes", "15:00")
    _p(conn, "Contes-annulés", "15:10", "annule")
    noms = {"tournois": {"Azul", "Azul-annulé"}, "programme": {"Contes", "Contes-annulés"}}
    assert set(_statuts(conn)) == noms["tournois"] | noms["programme"]
    assert set(_statuts(conn, modules={cas})) == noms[cas]
    assert _statuts(conn, modules=set()) == {}


def test_la_nuit_appartient_a_la_veille(conn):
    lendemain = JOUR + timedelta(days=1)
    _p(conn, "Soir", "22:00", duree_min=60)
    _p(conn, "Nuit", "00:30", jour=lendemain, duree_min=60)
    _p(conn, "Matin", "10:00", jour=lendemain, duree_min=60)
    assert set(_statuts(conn, "20:00")) == {"Soir", "Nuit"}
    # À une heure du matin, on est encore la veille ; à six heures, le lendemain.
    assert _statuts(conn, "01:00", lendemain) == {"Nuit": "en_cours"}
    assert _statuts(conn, "05:59", lendemain) == {}
    assert _statuts(conn, "06:00", lendemain) == {"Matin": "a_venir"}


def test_nuit_l_annule_et_la_fenetre_ne_debordent_pas_sur_le_lendemain(conn):
    lendemain = JOUR + timedelta(days=1)
    _p(conn, "Aube", "06:30", jour=lendemain)
    _p(conn, "Aube-annulée", "06:40", "annule", jour=lendemain)
    assert _statuts(conn, "05:30", lendemain) == {}
    assert set(_statuts(conn, "06:10", lendemain)) == {"Aube", "Aube-annulée"}


def test_sans_duree_une_heure(conn):
    """Une séance sans durée dure ce que `vues` lui donne : le même nombre que la grille."""
    _p(conn, "Contes", "14:00")
    assert vues.DUREE_DEFAUT_MIN == 60
    assert _statuts(conn, "14:59") == {"Contes": "en_cours"}
    assert _statuts(conn, "15:00") == {}


@pytest.mark.parametrize("heure, montre", [
    ("14:00", True), ("15:59", True), ("16:00", False), ("23:00", False)])
@pytest.mark.parametrize("duree", [60, None])
def test_lance_et_jamais_termine_sort_une_heure_apres_sa_fin(conn, heure, montre, duree):
    """Fini à 15:00 : à l'écran jusqu'à 16:00, sans que personne n'ait rien à faire."""
    assert vues.DEBORDEMENT == timedelta(hours=1)
    _t(conn, "Oublié", "14:00", "lance", duree_min=duree)
    assert _statuts(conn, heure) == ({"Oublié": "en_cours"} if montre else {})


@pytest.mark.parametrize("etat, heure", [
    ("lance", "14:00"), ("lance", "13:00"), ("lance", "15:00"), ("lance", None),
    ("annonce", "14:00"), ("inscriptions", "14:00"), ("annonce", "15:00")])
@pytest.mark.parametrize("inscrit", [True, False])
def test_gagnant_saisi_sans_terminer_le_tournoi_sort(conn, etat, heure, inscrit):
    """« Terminer aussi » décoché : il a un gagnant, il est joué. Effacé, il revient."""
    if heure is None:
        t = _t(conn, "Azul", etat=etat, date_heure=None)
    else:
        t = _t(conn, "Azul", heure, etat, duree_min=60)
    _t(conn, "Autre", "14:00", "lance", duree_min=60)
    avant = _statuts(conn)
    assert set(avant) == {"Azul", "Autre"}                          # témoin
    qui = ({"id_inscription": services.lister_inscriptions(conn, t)[0]["id_inscription"]}
           if inscrit else {"nom": LIBRE})
    assert gagnant.enregistrer(conn, t, **qui, terminer=False)["ok"]
    assert set(_statuts(conn)) == {"Autre"}
    if inscrit:                         # le gagnant part avec son inscription
        services.supprimer_participant(conn, qui["id_inscription"])
    else:
        gagnant.effacer(conn, t)
    assert _statuts(conn) == avant


@pytest.mark.parametrize("module", ["tous", "benevoles"])
def test_la_route_fait_sortir_un_tournoi_joue(conn, midi, visiteur, module):
    """Même quand aucun nom ne se projette : il sort, sans que son gagnant soit dit."""
    _regler("tournois", module)
    t = _t(conn, "Azul", "14:00", "lance")
    _t(conn, "Autre", "14:00", "lance")
    assert {s["nom"] for s in _data(visiteur)["aujourdhui"]} == {"Azul", "Autre"}
    assert gagnant.enregistrer(conn, t, nom=LIBRE, terminer=False)["ok"]
    d = _data(visiteur)
    assert {s["nom"] for s in d["aujourdhui"]} == {"Autre"}
    assert (LIBRE in json.dumps(d)) is (module == "tous")


def test_un_annule_qui_a_un_gagnant_reste_barre(conn):
    t = _t(conn, "Azul", "15:00")
    assert gagnant.enregistrer(conn, t, nom=LIBRE, terminer=False)["ok"]
    assert services.annuler_tournoi(conn, t)
    assert _statuts(conn) == {"Azul": "annule"}


def test_un_tournoi_de_nuit_qui_deborde_passe_six_heures(conn):
    lendemain = JOUR + timedelta(days=1)
    _t(conn, "Nuit", "04:30", "lance", jour=lendemain, duree_min=60)
    assert _statuts(conn, "06:29", lendemain) == {"Nuit": "en_cours"}
    assert _statuts(conn, "06:30", lendemain) == {}


def test_lance_en_avance_se_compte_depuis_sa_fin_prevue(conn):
    _t(conn, "Tôt", "18:00", "lance", duree_min=60)
    assert _statuts(conn, "19:59") == {"Tôt": "en_cours"}
    assert _statuts(conn, "20:00") == {}


def test_une_longue_seance_lancee_dure_autant_qu_elle(conn):
    _t(conn, "Marathon", "10:00", "lance", duree_min=10 * 60)
    assert _statuts(conn, "20:30") == {"Marathon": "en_cours"}
    assert _statuts(conn, "21:00") == {}


@pytest.mark.parametrize("quand", [None, "demain"])
def test_sans_date_seulement_si_lance(conn, quand):
    t = _t(conn, "Azul", date_heure=None)
    assert services.lancer_tournoi(conn, t, "high_score")["ok"]
    _t(conn, "Catan", date_heure=None)
    conn.execute("UPDATE creneaux SET date_heure = ?", (quand,))
    conn.commit()
    (s,) = _jour(conn)
    assert (s["titre"], s["statut"], s["heure"]) == ("Azul", "en_cours", "")


def test_lance_hier_et_oublie_ne_reste_pas(conn):
    veille = JOUR - timedelta(days=1)
    _t(conn, "Oublié", "14:00", "lance", jour=veille, duree_min=60)
    assert _statuts(conn, "15:30", veille) == {"Oublié": "en_cours"}    # témoin
    assert _statuts(conn) == {}


def test_une_longue_seance_de_la_veille_a_bien_lieu_maintenant(conn):
    _p(conn, "Exposition", "10:00", jour=JOUR - timedelta(days=1), duree_min=48 * 60)
    assert _statuts(conn) == {"Exposition": "en_cours"}


def test_ordre_et_prochaine(conn):
    _t(conn, "Lancé tôt", "18:00", "lance")
    _p(conn, "Commencé", "14:00")
    _p(conn, "Annulé", "14:20", "annule")
    _t(conn, "Suivant", "14:30")
    _p(conn, "Ensuite", "14:30")
    _p(conn, "Plus tard", "17:00")
    lignes = _jour(conn)
    assert [s["titre"] for s in lignes] == [
        "Commencé", "Lancé tôt", "Annulé", "Ensuite", "Suivant", "Plus tard"]
    # Une seule mise en avant : la prochaine qui a lieu, jamais une annulée.
    assert [s["titre"] for s in lignes if s["prochaine"]] == ["Ensuite"]
    assert {s["titre"]: s["detail"] for s in lignes} == {
        "Commencé": True, "Lancé tôt": True, "Annulé": True, "Suivant": True,
        "Ensuite": True, "Plus tard": False}
    assert {s["titre"]: s["minutes"] for s in lignes if s["detail"]}["Ensuite"] == 12


def test_rien_de_proche_rien_de_mis_en_avant(conn):
    _p(conn, "Ce soir", "20:00")
    (s,) = _jour(conn)
    assert not s["prochaine"] and not s["detail"]


def test_places_et_annonce(conn):
    _t(conn, "Places", "15:00", "inscriptions", nb_places=6, emplacement="Scène")
    _t(conn, "Complet", "15:01", "inscriptions", nb_places=2)
    _t(conn, "Libre", "15:02", "inscriptions")
    _t(conn, "Annoncé", "15:03", nb_places=8)
    par_nom = {s["titre"]: s for s in _jour(conn)}
    assert {n: (s["places"], s["annonce"]) for n, s in par_nom.items()} == {
        "Places": (4, False), "Complet": (0, False), "Libre": (None, False),
        "Annoncé": (6, True)}
    assert par_nom["Places"]["lieu"] == "Scène"


def test_aucune_colonne_privee_ni_pseudo(conn):
    t = _t(conn, "Azul", "15:00", "inscriptions")
    conn.execute("UPDATE creneaux SET consigne_interne = 'SECRET-1', responsables = 'SECRET-2', "
                 "boites = 77 WHERE id_creneau = ?", (t,))
    conn.commit()
    texte = str(_jour(conn))
    assert "Azul" in texte and "SECRET" not in texte and NOM not in texte and "77" not in texte


# ===========================================================================
# 2. La route : /live/data
# ===========================================================================
@pytest.fixture
def midi(visiteur, monkeypatch):
    """Les routes et la saisie du gagnant se croient le JOUR à 14:18 ; `midi(heure)` avance."""
    c = __import__("app.db", fromlist=["x"]).get_connection()
    pret.ecrire_parametre(c, "evenement_date", JOUR.isoformat())
    c.commit()
    c.close()

    def regler(heure="14:18", jour=JOUR, secondes=0):
        ici = _instant(heure, jour) + timedelta(seconds=secondes)
        monkeypatch.setattr(live, "_maintenant", lambda: ici)
        monkeypatch.setattr(gagnant, "maintenant", lambda: ici.isoformat(timespec="seconds"))
    regler()
    return regler


def _data(c):
    return c.get("/live/data").json()


def _parametre(cle, valeur):
    c = __import__("app.db", fromlist=["x"]).get_connection()
    pret.ecrire_parametre(c, cle, valeur)
    c.commit()
    c.close()


def _eteindre(*panneaux):
    for nom in panneaux:
        _parametre(live.CLES_PANNEAUX[nom], "0")


def test_json_d_une_seance(conn, midi, visiteur):
    t = _t(conn, "Azul", "14:30", "inscriptions", nb_places=8, emplacement="Scène")
    p = _p(conn, "Contes", "14:00")
    a, b = _data(visiteur)["aujourdhui"]
    assert a == {"id": p, "genre": "programme", "nature": "Animation", "icone": "🎲",
                 "nom": "Contes", "heure": "14:00", "lieu": None, "statut": "en_cours",
                 "detail": True, "prochaine": False, "minutes": 0, "places": None,
                 "annonce": False}
    assert b == {"id": t, "genre": "tournoi", "nature": "Tournoi", "icone": "🏆",
                 "nom": "Azul", "heure": "14:30", "lieu": "Scène", "statut": "a_venir",
                 "detail": True, "prochaine": True, "minutes": 12, "places": 6,
                 "annonce": False}


def test_le_type_d_une_animation_donne_son_mot_et_son_icone(conn, midi, visiteur):
    atelier = next(t for t in programme.lister_types(conn) if t["nom"] == "Atelier")
    _p(conn, "Peinture", "15:00", id_type=atelier["id_type"])
    (s,) = _data(visiteur)["aujourdhui"]
    assert (s["nature"], s["icone"]) == ("Atelier", atelier["icone"])


@pytest.mark.parametrize("comment", ["case", "module"])
@pytest.mark.parametrize("eteints", [(), ("tournois",), ("programme",), ("tournois", "programme")])
def test_les_cases_et_les_modules_choisissent_les_sources(conn, midi, visiteur, comment, eteints):
    _t(conn, "Azul", "15:00")
    _p(conn, "Contes", "15:00")
    for nom in eteints:
        _eteindre(nom) if comment == "case" else _regler(nom, "desactive")
    d = _data(visiteur)
    attendu = {"Azul": "tournois", "Contes": "programme"}
    if len(eteints) == 2:
        assert "aujourdhui" not in d
    else:
        assert {s["nom"] for s in d["aujourdhui"]} == {
            n for n, m in attendu.items() if m not in eteints}
    texte = json.dumps(d, ensure_ascii=False)
    for n, m in attendu.items():
        assert (n in texte) == (m not in eteints)


@pytest.mark.parametrize("etat", ["benevoles", "discret"])
def test_le_programme_se_projette_meme_reserve_aux_benevoles(conn, midi, visiteur, etat):
    """Règle de projection inchangée : seul « désactivé » retire une séance de la salle."""
    _t(conn, "Azul", "15:00")
    _p(conn, "Contes", "15:00")
    for nom in DEUX:
        _regler(nom, etat)
    assert {s["nom"] for s in _data(visiteur)["aujourdhui"]} == {"Azul", "Contes"}


def test_requetes_bornees_a_deux_cents_seances(conn, midi, visiteur, monkeypatch):
    """Le nombre de requêtes ne dépend pas du nombre de séances ni de gagnants."""
    def compter():
        n = []
        vrai = tdb.get_connection

        def espionne():
            c = vrai()
            c.set_trace_callback(lambda sql: n.append(sql))
            return c
        monkeypatch.setattr(live, "get_tournoi_connection", espionne)
        d = _data(visiteur)
        monkeypatch.setattr(live, "get_tournoi_connection", vrai)
        return sum(1 for s in n if s.lstrip().upper().startswith("SELECT")), d
    for i in range(2):
        # Un tournoi qui a un gagnant sort de la liste : les gagnants sont à part.
        gagnant.enregistrer(conn, _t(conn, f"W{i}", "14:30"), nom=f"G{i}")
        _t(conn, f"T{i}", "14:30", "inscriptions")
        _p(conn, f"P{i}", "14:30")
    avant, d = compter()
    assert len(d["aujourdhui"]) == 4
    for i in range(2, 100):
        t = services.creer_tournoi(conn, f"T{i}", date_heure=_a("14:30"))
        services.changer_etat(conn, t, "annonce")
        w = services.creer_tournoi(conn, f"W{i}", date_heure=_a("14:30"))
        services.changer_etat(conn, w, "annonce")
        gagnant.enregistrer(conn, w, nom=f"G{i}")
        _p(conn, f"P{i}", "14:30")
    apres, d = compter()
    assert len(d["aujourdhui"]) == 200 and d["gagnants"]["total"] == 100
    assert 0 < apres == avant < 20


def test_mouvements_autant_que_la_colonne_peut_en_tenir(midi, visiteur):
    from app import db
    c = db.get_connection()
    c.execute("INSERT INTO titres (reference_titre, nom) VALUES ('T', 'Dobble')")
    c.execute("INSERT INTO exemplaires (id_exemplaire, reference_titre) VALUES ('001', 'T')")
    c.executemany("INSERT INTO prets (id_exemplaire, date_sortie, date_retour) VALUES ('001', ?, ?)",
                  [(f"2026-11-14T10:{i:02}:00+00:00", f"2026-11-14T10:{i:02}:30+00:00")
                   for i in range(60)])
    c.commit()
    c.close()
    assert live.NB_MOUVEMENTS == 40 == len(_data(visiteur)["mouvements"])


# ===========================================================================
# 3. Les gagnants : ce qui se projette
# ===========================================================================
def _gagnants(c):
    return _data(c).get("gagnants")


def _noms(c):
    return [g["nom"] for g in (_gagnants(c) or {"liste": []})["liste"]]


def _lies(conn, t):
    return [i["id_inscription"] for i in services.lister_inscriptions(conn, t)]


def test_json_des_gagnants_le_plus_recent_d_abord(conn, midi, visiteur):
    a, b = _t(conn, "Azul", "11:00"), _t(conn, "Catan", "12:00")
    assert "gagnants" not in _data(visiteur)                        # jamais un champ vide
    midi("12:40")
    gagnant.enregistrer(conn, b, nom=LIBRE)
    midi("14:10")
    gagnant.enregistrer(conn, a, id_inscription=_lies(conn, a)[0])
    midi()
    assert _gagnants(visiteur) == {"total": 2, "liste": [
        {"id": a, "titre": "Azul", "nom": NOM, "nouveau": True},
        {"id": b, "titre": "Catan", "nom": LIBRE, "nouveau": False}]}


def test_a_la_meme_seconde_le_dernier_saisi_d_abord_et_rien_ne_se_perd(conn, midi, visiteur):
    a, b = _t(conn, "Azul"), _t(conn, "Catan")
    gagnant.enregistrer(conn, a, nom="A")
    gagnant.enregistrer(conn, b, nom="B")
    assert [(g["nom"], g["nouveau"]) for g in _gagnants(visiteur)["liste"]] == [
        ("B", True), ("A", True)]


def test_bande_quinze_minutes(conn, midi, visiteur):
    gagnant.enregistrer(conn, _t(conn, "Azul"), nom=LIBRE)
    assert gagnant.DUREE_BANDE_S == 15 * 60

    def nouveau(s):
        midi(secondes=s)
        (g,) = _gagnants(visiteur)["liste"]
        return g["nouveau"]
    assert [nouveau(s) for s in (0, 899, 900, 3600)] == [True, True, False, False]
    # Une horloge revenue en arrière n'annonce pas l'avenir, et ne cache pas le nom.
    assert nouveau(-60) is False


def test_ceux_du_jour_de_programme_de_la_saisie(conn, midi, visiteur):
    lendemain = JOUR + timedelta(days=1)
    midi("23:50")
    gagnant.enregistrer(conn, _t(conn, "Soir", "20:00"), nom="Soir-G")
    midi("01:30", lendemain)
    gagnant.enregistrer(conn, _t(conn, "Nuit", "00:30", jour=lendemain), nom="Nuit-G")
    midi("05:59", lendemain)
    assert _noms(visiteur) == ["Nuit-G", "Soir-G"]
    midi("06:00", lendemain)
    assert _gagnants(visiteur) is None
    # Un tournoi de la veille dont on saisit le gagnant aujourd'hui : c'est la SAISIE qui compte.
    gagnant.enregistrer(conn, _t(conn, "Tardif", "18:00"), nom="Tardif-G")
    assert _noms(visiteur) == ["Tardif-G"]


def test_un_gagnant_d_une_edition_passee_saisi_aujourd_hui_ne_se_projette_pas(conn, midi, visiteur):
    t = _t(conn, "Ancien", "15:00", jour=JOUR - timedelta(days=200))
    gagnant.enregistrer(conn, t, nom=LIBRE)
    assert LIBRE not in visiteur.get("/live/data").text
    conn.execute("UPDATE creneaux SET date_heure = ? WHERE id_creneau = ?", (_a("15:00"), t))
    conn.commit()
    assert _noms(visiteur) == [LIBRE]                               # témoin


def test_un_gagnant_d_avant_n_est_jamais_annonce(conn, midi, visiteur):
    t = _t(conn, "Azul")
    gagnant.enregistrer(conn, t, nom=LIBRE)
    assert _noms(visiteur) == [LIBRE]                               # témoin
    for valeur in (None, "hier", "2026-11-14T14:18:00"):
        conn.execute("UPDATE creneaux SET date_gagnant = ?", (valeur,))
        conn.commit()
        assert LIBRE not in visiteur.get("/live/data").text, valeur


@pytest.mark.parametrize("etat", ["annonce", "inscriptions", "lance", "termine"])
@pytest.mark.parametrize("lie", [True, False])
def test_chaque_etat_public(conn, midi, visiteur, etat, lie):
    t = _t(conn, "Azul", "15:00", etat)
    gagnant.enregistrer(conn, t, **({"id_inscription": _lies(conn, t)[0]} if lie else {"nom": LIBRE}))
    assert _noms(visiteur) == [NOM if lie else LIBRE]


# Chaque effacement, et tout ce qui masque : (geste, gagnant lié possible ?, libre possible ?)
def _geste_effacer(conn, t):
    gagnant.effacer(conn, t)


def _geste_vider(conn, t):
    gagnant.enregistrer(conn, t)


def _geste_purger(conn, t):
    gagnant.purger(conn, "toutes", JOUR)


def _geste_desinscrire(conn, t):
    code = services.lister_inscriptions(conn, t)[0]["code_desinscription"]
    assert services.desinscrire(conn, code)["ok"]


def _geste_retirer(conn, t):
    services.supprimer_participant(conn, _lies(conn, t)[0])


def _geste_supprimer(conn, t):
    services.supprimer_tournoi(conn, t)


def _geste_annuler(conn, t):
    assert services.annuler_tournoi(conn, t)


def _geste_depublier(conn, t):
    assert services.changer_etat(conn, t, "brouillon")


def _geste_corriger(conn, t):
    gagnant.enregistrer(conn, t, nom="Autre-Nom")


TOUT, LIE, PAPIER = (True, False), (True,), (False,)
GESTES = [(g, l) for g, lies in [
    (_geste_effacer, TOUT), (_geste_vider, TOUT), (_geste_purger, TOUT),
    (_geste_desinscrire, LIE), (_geste_retirer, LIE), (_geste_supprimer, TOUT),
    (_geste_annuler, TOUT), (_geste_depublier, TOUT), (_geste_corriger, TOUT)] for l in lies]


@pytest.mark.parametrize("geste, lie", GESTES, ids=lambda x: getattr(x, "__name__", str(x)))
def test_chaque_effacement_quitte_le_json_a_la_lecture_suivante(conn, midi, visiteur, geste, lie):
    """Le panneau et la bande n'ont pas d'autre source que le JSON : s'il se tait, ils se taisent."""
    t = _t(conn, "Azul")
    gagnant.enregistrer(conn, t, **({"id_inscription": _lies(conn, t)[0]} if lie else {"nom": LIBRE}))
    nom = NOM if lie else LIBRE
    assert nom in visiteur.get("/live/data").text and nom in visiteur.get("/live").text
    geste(conn, t)
    for adresse in ("/live/data", "/live"):
        assert nom not in visiteur.get(adresse).text, adresse
    # Ni nom, ni ligne vide à sa place : l'instant de saisie survit à une désinscription.
    assert ("gagnants" in _data(visiteur)) == (geste is _geste_corriger)


@pytest.mark.parametrize("etat, montre", [
    ("tous", True), ("discret", True), ("benevoles", False), ("desactive", False)])
def test_chaque_etat_du_module(conn, midi, visiteur, benevole, etat, montre):
    """Aussi ouvert que le palmarès, jamais davantage : ni nom, ni nombre, ni clé."""
    gagnant.enregistrer(conn, _t(conn, "Azul"), nom=LIBRE)
    _regler("tournois", etat)
    assert (visiteur.get("/palmares").status_code == 200) == montre
    for c in (visiteur, benevole):      # la salle est publique : un bénévole n'y voit rien de plus
        d = _data(c)
        assert ("gagnants" in d) == montre == d["panneaux"]["gagnants"]
        assert (LIBRE in c.get("/live").text) == montre


def test_case_gagnants_decochee_ni_panneau_ni_bande(conn, midi, visiteur):
    gagnant.enregistrer(conn, _t(conn, "Azul"), nom=LIBRE)
    assert _noms(visiteur) == [LIBRE]
    _eteindre("gagnants")
    d = _data(visiteur)
    assert "gagnants" not in d and d["panneaux"]["gagnants"] is False
    assert LIBRE not in visiteur.get("/live").text


@pytest.mark.parametrize("eteint", ["case", "module"])
def test_aucune_lecture_des_gagnants_quand_ils_sont_allumes(conn, midi, visiteur, monkeypatch, eteint):
    appels = []
    vrai = gagnant.du_jour
    monkeypatch.setattr(gagnant, "du_jour", lambda *a, **k: appels.append(1) or vrai(*a, **k))
    _data(visiteur)
    assert appels == [1]
    _eteindre("gagnants") if eteint == "case" else _regler("tournois", "benevoles")
    _data(visiteur)
    assert appels == [1]


def test_les_gagnants_ne_dependent_pas_de_la_case_tournois(conn, midi, visiteur):
    gagnant.enregistrer(conn, _t(conn, "Azul"), nom=LIBRE)
    _eteindre("tournois", "programme")
    assert _noms(visiteur) == [LIBRE]
    _eteindre("chiffres", "mouvements")                             # eux seuls à l'écran
    assert _noms(visiteur) == [LIBRE]


def test_une_equipe_sans_ses_membres(conn, midi, visiteur):
    t = services.creer_tournoi(conn, "Duo", date_heure=_a("15:00"), par_equipes=True, taille_equipe=2)
    services.changer_etat(conn, t, "annonce")
    i = services.ajouter_participant(conn, t, "Les Wagonnets", ["Membre-Secret-1", "Membre-Secret-2"])
    gagnant.enregistrer(conn, t, id_inscription=i["id_inscription"])
    texte = visiteur.get("/live/data").text
    assert "Les Wagonnets" in texte and "Membre-Secret" not in texte


def test_le_total_est_juste_au_dela_de_ce_qui_est_envoye(conn, midi, visiteur):
    for i in range(live.NB_GAGNANTS + 5):
        gagnant.enregistrer(conn, _t(conn, f"T{i}", inscrits=0), nom=f"G{i}")
    g = _gagnants(visiteur)
    assert len(g["liste"]) == live.NB_GAGNANTS and g["total"] == live.NB_GAGNANTS + 5


HOSTILES = ["</script><script>alert(1)</script>", "<img src=x onerror=alert(1)>",
            "');alert(1);//", "{{ 7*7 }}", "‮gnp.exe", "O'Brien & \"fils\""]


@pytest.mark.parametrize("nom", HOSTILES)
def test_noms_et_titres_hostiles(conn, midi, visiteur, nom):
    t = _t(conn, nom)
    services.changer_etat(conn, t, "inscriptions")
    i = services.ajouter_participant(conn, t, nom)
    gagnant.enregistrer(conn, t, id_inscription=i["id_inscription"])
    (g,) = _gagnants(visiteur)["liste"]
    assert g["nom"] == nom and g["titre"] == nom
    page = visiteur.get("/live").text
    for morceau in ("<script>alert", "<img src=x", "</script><script>alert"):
        assert morceau not in page
    assert page.count("</script>") == GABARIT.read_text(encoding="utf-8").count("</script>")


def test_jamais_dans_le_journal_ni_les_logs(conn, midi, benevole, caplog, monkeypatch):
    lignes = []
    monkeypatch.setattr(journal, "journaliser", lambda *a, **k: lignes.append((a[1:], k)))
    caplog.set_level(logging.DEBUG)
    t = _t(conn, "Azul")
    benevole.post(f"/tournoi/{t}/gagnant", data={"nom": LIBRE})
    benevole.get("/live")
    assert _noms(benevole) == [LIBRE]
    assert any("gagnant" in str(l) for l in lignes)                 # témoin
    assert LIBRE not in str(lignes) + caplog.text


@pytest.mark.parametrize("adresse", ["/live", "/live/data"])
@pytest.mark.parametrize("avec", [True, False])
def test_ni_cache_ni_index(conn, midi, visiteur, adresse, avec):
    """Un intermédiaire qui garderait la réponse garderait un nom effacé depuis."""
    if avec:
        gagnant.enregistrer(conn, _t(conn, "Azul"), nom=LIBRE)
    r = visiteur.get(adresse)
    assert (LIBRE in r.text) == avec
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-robots-tag"] == "noindex"


# ===========================================================================
# 4. `date_gagnant` : quand la bande se lance, et quand elle ne se relance pas
# ===========================================================================
def _date(conn, t):
    return conn.execute("SELECT date_gagnant FROM creneaux WHERE id_creneau = ?", (t,)).fetchone()[0]


def _lie(i):
    return lambda conn, t: {"id_inscription": _lies(conn, t)[i]}


def _ecrit(nom):
    return lambda conn, t: {"nom": nom}


@pytest.mark.parametrize("avant, apres, relance", [
    (_ecrit("Pion Vetr"), _ecrit("Pion Vert"), False),      # une faute corrigée
    (_ecrit("Pion Vert"), _ecrit("Tout Autre"), False),     # un texte : on ne sait pas, on ne relance pas
    (_lie(0), _lie(0), False),                              # enregistré deux fois
    (_lie(0), _lie(1), True),                               # une autre personne
    (_ecrit(NOM.upper()), _lie(0), False),                  # écrite, puis retrouvée dans la liste
    (_lie(0), _ecrit(" " + NOM.lower()), False),
    (_ecrit("Pion Vert"), _lie(0), True), (_lie(0), _ecrit("Pion Vert"), True),
])
def test_corriger_ne_relance_pas_changer_de_personne_si(conn, midi, avant, apres, relance):
    t = _t(conn, "Azul")
    gagnant.enregistrer(conn, t, **avant(conn, t))
    premiere = _date(conn, t)
    assert datetime.fromisoformat(premiere) == _instant()
    midi("14:40")
    gagnant.enregistrer(conn, t, **apres(conn, t))
    assert (_date(conn, t) != premiere) == relance
    if relance:
        assert datetime.fromisoformat(_date(conn, t)) == _instant("14:40")


def test_corriger_un_gagnant_d_avant_ne_l_annonce_pas(conn, midi, visiteur):
    t = _t(conn, "Azul")
    gagnant.enregistrer(conn, t, nom="Pion Vetr")
    conn.execute("UPDATE creneaux SET date_gagnant = NULL")
    conn.commit()
    gagnant.enregistrer(conn, t, nom="Pion Vert")
    assert _date(conn, t) is None and _noms(visiteur) == []


@pytest.mark.parametrize("geste", [_geste_effacer, _geste_vider, _geste_purger])
def test_effacer_oublie_l_instant_et_ressaisir_relance(conn, midi, visiteur, geste):
    t = _t(conn, "Azul")
    gagnant.enregistrer(conn, t, nom=LIBRE)
    geste(conn, t)
    assert _date(conn, t) is None
    midi("16:00")
    gagnant.enregistrer(conn, t, nom=LIBRE)
    assert datetime.fromisoformat(_date(conn, t)) == _instant("16:00")


@pytest.mark.parametrize("geste", [_geste_desinscrire, _geste_retirer])
def test_apres_un_depart_le_gagnant_suivant_est_neuf(conn, midi, visiteur, geste):
    t = _t(conn, "Azul")
    gagnant.enregistrer(conn, t, id_inscription=_lies(conn, t)[0])
    geste(conn, t)
    midi("16:00")
    gagnant.enregistrer(conn, t, nom=LIBRE)
    assert datetime.fromisoformat(_date(conn, t)) == _instant("16:00")


def test_corriger_le_pseudo_de_l_inscrit_ne_relance_pas(conn, midi, visiteur):
    t = _t(conn, "Azul")
    i = _lies(conn, t)[0]
    gagnant.enregistrer(conn, t, id_inscription=i)
    midi("14:40")
    assert inscrits.corriger(conn, t, i, "Nom-Corrige")["ok"]
    assert _gagnants(visiteur)["liste"] == [
        {"id": t, "titre": "Azul", "nom": "Nom-Corrige", "nouveau": False}]


@pytest.mark.parametrize("raison", ["annule", "brouillon"])
def test_un_refus_ne_date_rien(conn, midi, raison):
    t = _t(conn, "Azul", "15:00", raison)
    assert not gagnant.enregistrer(conn, t, nom=LIBRE)["ok"]
    assert _date(conn, t) is None
    assert gagnant.enregistrer(conn, t, nom=LIBRE, publier=True)["ok"]
    assert _date(conn, t) is not None


def test_date_gagnant_ne_s_ecrit_que_dans_gagnant_py():
    for f in Path("app").rglob("*.py"):
        if f.name in ("gagnant.py", "models.py", "db.py"):
            continue
        assert "date_gagnant" not in f.read_text(encoding="utf-8"), f


# ===========================================================================
# 5. La colonne : base neuve, base d'avant, archive restaurée
# ===========================================================================
def _colonnes(c):
    return {r[1]: r[2] for r in c.execute("PRAGMA table_info(creneaux)")}


def test_base_neuve(conn):
    assert _colonnes(conn)["date_gagnant"] == "TEXT"
    nom, _ = models.COLONNE_DATE_GAGNANT
    assert nom == "date_gagnant"


def test_base_d_avant_le_gagnant_reste_et_ne_s_annonce_pas(conn, midi, visiteur):
    t = _t(conn, "Azul")
    gagnant.enregistrer(conn, t, nom=LIBRE)
    conn.execute("ALTER TABLE creneaux DROP COLUMN date_gagnant")
    tdb.init_db(conn)
    tdb.init_db(conn)                                               # idempotent
    assert _colonnes(conn)["date_gagnant"] == "TEXT" and _date(conn, t) is None
    assert gagnant.lire(conn, t)["nom"] == LIBRE and _noms(visiteur) == []
    assert LIBRE in visiteur.get("/palmares").text


def test_base_d_avant_les_creneaux(tmp_path, monkeypatch):
    from tests.test_migration_creneaux import creer_base_d_avant, peupler_d_avant
    c = creer_base_d_avant(tmp_path / "avant.db")
    peupler_d_avant(c)
    c.close()
    monkeypatch.setattr(tdb, "get_database_path", lambda: tmp_path / "avant.db")
    assert tdb.init_db()["faite"]
    c = tdb.get_connection()
    assert _colonnes(c)["date_gagnant"] == "TEXT"
    assert c.execute("SELECT COUNT(*), COUNT(date_gagnant) FROM creneaux").fetchone()[0] > 0
    assert c.execute("SELECT COUNT(date_gagnant) FROM creneaux").fetchone()[0] == 0
    c.close()


def test_archive_d_avant_restauree(conn, midi, visiteur, tmp_path, monkeypatch):
    t = _t(conn, "Azul")
    gagnant.enregistrer(conn, t, nom=LIBRE)
    conn.execute("ALTER TABLE creneaux DROP COLUMN date_gagnant")
    conn.commit()
    contenu = sauvegarde.creer_zip_sauvegarde()
    archive = tmp_path / "archive.zip"
    archive.write_bytes(contenu)
    tdb.init_db(conn)
    gagnant.effacer(conn, t)
    sauvegarde.restaurer_zip_sauvegarde(archive)
    c = tdb.get_connection()
    assert _colonnes(c)["date_gagnant"] == "TEXT"
    assert gagnant.lire(c, t)["nom"] == LIBRE and _date(c, t) is None
    c.close()
    assert _noms(visiteur) == []


# ===========================================================================
# 6. Les cases du bureau
# ===========================================================================
def _reglage(nom):
    c = __import__("app.db", fromlist=["x"]).get_connection()
    try:
        return live.reglages_panneaux(c)[nom]
    finally:
        c.close()


def _cases(*noms):
    return {f"panneau_{n}": "1" for n in noms}


def test_case_cochee_par_defaut_sans_ligne_en_base(client):
    page = client.get("/admin/ecran-salle").text
    assert re.search(r'name="panneau_gagnants" value="1"\s+checked', page)
    c = __import__("app.db", fromlist=["x"]).get_connection()
    assert pret.lire_parametre(c, live.CLES_PANNEAUX["gagnants"]) is None
    c.close()


@pytest.mark.parametrize("version", [None, "", "2", "abc", "-1", "2.0", "9" * 5000])
@pytest.mark.parametrize("valeur", ["0", "1"])
def test_page_d_admin_ouverte_avant_la_mise_a_jour(client, version, valeur):
    """La case n'y était pas : son absence ne vaut ni cochée ni décochée."""
    _parametre(live.CLES_PANNEAUX["gagnants"], valeur)
    donnees = _cases("chiffres") | ({} if version is None else {live.CHAMP_VERSION_PANNEAUX: version})
    assert client.post("/admin/ecran-salle", data=donnees).status_code == 200
    assert _reglage("gagnants") == (valeur == "1")


@pytest.mark.parametrize("version, garde", [(None, True), ("2", False), ("3", False)])
def test_une_page_de_la_version_2_connait_deja_la_tombola(client, version, garde):
    donnees = _cases("chiffres") | ({} if version is None else {live.CHAMP_VERSION_PANNEAUX: version})
    client.post("/admin/ecran-salle", data=donnees)
    assert _reglage("tombola") is garde


def test_formulaire_a_jour_decoche_et_recoche(client):
    marqueur = {live.CHAMP_VERSION_PANNEAUX: live.VERSION_PANNEAUX}
    client.post("/admin/ecran-salle", data=_cases("chiffres") | marqueur)
    assert _reglage("gagnants") is False
    r = client.post("/admin/ecran-salle", data=_cases("gagnants") | marqueur)
    assert _reglage("gagnants") is True and "aucun panneau" not in r.text.lower()


def test_chaque_panneau_a_sa_version_de_naissance():
    assert set(live.PANNEAUX_DEPUIS) <= set(live.CLES_PANNEAUX)
    assert max(live.PANNEAUX_DEPUIS.values()) == int(live.VERSION_PANNEAUX) == 3


@pytest.mark.parametrize("etat, dit", [
    ("tous", None), ("discret", None), ("desactive", "désactivé"), ("benevoles", "réservé aux bénévoles")])
def test_le_bureau_sait_pourquoi_rien_ne_s_affiche(client, etat, dit):
    _regler("tournois", etat)
    page = " ".join(client.get("/admin/ecran-salle").text.split())
    assert ("La case Gagnants est cochée, mais" in page) == bool(dit)
    if dit:
        phrase = page.split("La case Gagnants est cochée, mais")[1].split("</p>")[0]
        assert dit in phrase and "/admin/fonctionnalites" in phrase
    _parametre(live.CLES_PANNEAUX["gagnants"], "0")
    assert "La case Gagnants est cochée" not in client.get("/admin/ecran-salle").text


# ===========================================================================
# 7. Un téléviseur resté sur la page d'avant
# ===========================================================================
def test_les_cles_d_avant_sont_encore_la(conn, midi, visiteur):
    """Elles ne partent pas d'un coup : à retirer à la version qui suit la 1.39.0."""
    _t(conn, "Azul", "15:00", "lance")
    d = _data(visiteur)
    assert {"titre", "panneaux", "horodatage", "jeux", "nb_tournois_en_cours", "mouvements",
            "tournois_en_cours", "tournois_a_venir", "animations"} <= set(d)
    assert d["tournois_en_cours"] == [{"nom": "Azul", "nb_inscrits": 2, "lieu": None}]


# ===========================================================================
# 8. Le gabarit : ce qui se lit sans navigateur
# ===========================================================================
def _script():
    brut = GABARIT.read_text(encoding="utf-8").split("<script>")[1].split("</script>")[0]
    return "\n".join(l for l in brut.splitlines() if not l.strip().startswith("//"))


def test_aucun_balisage_fabrique_nulle_part():
    script = _script()
    for interdit in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "DOMParser"):
        assert interdit not in script
    assert "textContent" in script


def test_durees_un_seul_domicile(visiteur):
    page = visiteur.get("/live").text
    assert live.DUREE_PAGE_JOUR_S == 10
    assert f"const DUREE_PAGE_JOUR_MS = {live.DUREE_PAGE_JOUR_S} * 1000;" in page
    assert "setInterval(avancerJour, DUREE_PAGE_JOUR_MS)" in page


def test_ni_aria_live_ni_opacite_sur_un_texte_pose():
    g = GABARIT.read_text(encoding="utf-8")
    assert "aria-live=" not in g
    assert "opacity" not in re.search(r"\.ligne\.annule.*?\}", g, re.S).group(0)
    assert "prefers-reduced-motion" in g[g.index(".ligne.apparait"):]


def test_l_icone_est_doublee_d_un_mot():
    s = _script()
    assert 'icone.setAttribute("aria-hidden", "true")' in s
    assert 'element("span", "sr", s.nature + " :")' in s


# ===========================================================================
# 9. Dans un vrai navigateur, s'il y en a un
# ===========================================================================
TAILLES = [(1920, 1080), (1280, 720), (1280, 800), (1366, 768)]


@pytest.fixture(scope="module")
def navigateur():
    api = pytest.importorskip("playwright.sync_api")
    with api.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chromium")
        except Exception:
            pytest.skip("Chromium absent")
        yield b
        b.close()


def _page_fixe(donnees):
    """La vraie page, rendue par le vrai gabarit, sur ces données."""
    from app.templating import templates
    return templates.env.get_template("live.html").render(
        data=donnees, duree_defilement_s=live.DUREE_DEFILEMENT_S,
        duree_page_tombola_s=live.DUREE_PAGE_TOMBOLA_S, duree_page_jour_s=live.DUREE_PAGE_JOUR_S)


def _seance(i, statut="a_venir", **k):
    return {"id": i, "genre": "tournoi" if i % 2 else "programme", "nature": "Tournoi",
            "icone": "🏆", "nom": f"Séance numéro {i}", "heure": f"{10 + i % 12}:30",
            "lieu": "Salle bleue", "statut": statut, "detail": statut != "a_venir" or i < 8,
            "prochaine": False, "minutes": 12, "places": 4, "annonce": False, **k}


def _donnees(jour=0, en_cours=0, gagnants=0, nouveaux=0, tirages=(), annonces=0, alerte=None,
             mouvements=40, **panneaux):
    p = {n: True for n in live.CLES_PANNEAUX} | panneaux
    d = {"titre": "Week-end du jeu", "panneaux": p, "horodatage": "14:18",
         "jeux": {"total": 700, "disponibles": 516, "sortis": 184},
         "aujourdhui": [_seance(i, "en_cours") for i in range(en_cours)]
         + [_seance(100 + i, prochaine=i == 0, detail=i < 5) for i in range(jour)],
         "mouvements": [{"type": "pret" if i % 3 else "retour", "nom": f"Jeu {i}", "motif": "pret",
                         "genre": "prêt" if i % 3 else "retour", "heure": "14:17"}
                        for i in range(mouvements)]}
    if gagnants:
        d["gagnants"] = {"total": gagnants, "liste": [
            {"id": i, "titre": f"Tournoi {i}", "nom": f"Gagnant {i}", "nouveau": i < nouveaux}
            for i in range(min(gagnants, live.NB_GAGNANTS))]}
    if tirages:
        d["tombola"] = [{"tirage_id": i, "heure": "14:15", "numeros": list(t), "nouveau": False}
                        for i, t in enumerate(tirages)]
    if annonces:
        d["annonces"] = [{"id": i + 1, "texte": f"Annonce {i + 1}"} for i in range(annonces)]
    if alerte:
        d["alerte_tournoi"] = alerte
    return d


@pytest.fixture
def ouvrir(navigateur):
    pages = []

    def _ouvrir(donnees, taille=(1920, 1080), **contexte):
        ctx = navigateur.new_context(viewport={"width": taille[0], "height": taille[1]}, **contexte)
        page = ctx.new_page()
        pages.append(ctx)
        page.etat = {"d": donnees}
        page.erreurs = []
        page.on("pageerror", lambda e: page.erreurs.append(str(e)))
        page.route("**/live/data", lambda r: r.fulfill(json=page.etat["d"]))
        page.route("**/live", lambda r: r.fulfill(body=_page_fixe(donnees), content_type="text/html"))
        page.goto("http://salle.test/live")
        return page
    yield _ouvrir
    for ctx in pages:
        ctx.close()


MESURE = """() => {
  const vu = e => e.getClientRects().length > 0;
  const ecran = {l: innerWidth, h: innerHeight};
  const debords = [];
  for (const sel of ['.entete', '.bandeau-annonce', '.bandeau-alerte', '.panneau', '.barre-chiffres',
                     '.ligne', '.mouv', '.gagnant', '.numeros span', '.quand', '.nouveau', '.repere',
                     '.heure', '.droite', '.delai', '.etiquette-annule', '.consigne-tombola', '.reste', '.panneau h2']) {
    for (const e of document.querySelectorAll(sel)) {
      if (!vu(e)) continue;
      const r = e.getBoundingClientRect();
      const cadre = e.closest('.panneau');
      const c = cadre && cadre !== e ? cadre.getBoundingClientRect()
                                     : {left: 0, top: 0, right: ecran.l, bottom: ecran.h};
      if (r.left < c.left - 1 || r.top < c.top - 1 || r.right > c.right + 1 || r.bottom > c.bottom + 1)
        debords.push([sel, e.textContent.slice(0, 30), r.right - c.right, r.bottom - c.bottom]);
    }
  }
  for (const e of document.querySelectorAll('.liste, .panneau h2, .quand, .repere'))
    if (vu(e) && (e.scrollHeight > e.clientHeight + 1 && e.matches('.liste') || e.scrollWidth > e.clientWidth + 1))
      debords.push(['coupe', e.id || e.textContent, e.scrollHeight - e.clientHeight, e.scrollWidth - e.clientWidth]);
  // Un trou : une colonne que ses panneaux ne remplissent pas jusqu'en bas.
  for (const c of document.querySelectorAll('.colonne')) if (vu(c)) {
    const bas = Math.max(...[...c.children].filter(vu).map(e => e.getBoundingClientRect().bottom));
    if (Math.abs(bas - c.getBoundingClientRect().bottom) > 1) debords.push(['trou', c.id, 0, 0]);
  }
  const cols = [...document.querySelectorAll('.colonne')].filter(vu).map(e => e.getBoundingClientRect());
  const bande = document.querySelector('.ecran');
  const larg = bande.clientWidth - 2 * parseFloat(getComputedStyle(bande).paddingLeft);
  return {debords, colonnes: cols.length,
          largeur: cols.length ? Math.round(cols[cols.length - 1].right - cols[0].left - larg) : 0,
          bas: cols.map(c => Math.round(innerHeight - c.bottom))};
}"""


def _verifier_plein(page):
    m = page.evaluate(MESURE)
    assert m["debords"] == []
    assert abs(m["largeur"]) <= 2
    assert len(set(m["bas"])) <= 1
    assert page.erreurs == []
    return m


TOMBOLA = [(4086, 9268, 3805, 8980, 6049)]
SITUATIONS = {
    "tombola": dict(jour=17, en_cours=2, gagnants=5, tirages=TOMBOLA, annonces=1),
    "3 tirages": dict(jour=17, en_cours=2, gagnants=5, annonces=1,
                      tirages=[(214, 1873), (67, 905, 2048), *TOMBOLA]),
    "reste 1 numéro": dict(jour=17, en_cours=2, gagnants=5, tirages=[(2048,)], annonces=1),
    "alerte": dict(jour=17, en_cours=2, gagnants=5, tirages=TOMBOLA, annonces=1,
                   alerte="Le tournoi de 7 Wonders Duel commence dans 12 minutes : merci de "
                          "rapporter tous les exemplaires au stand de prêt."),
    "gagnant": dict(jour=17, en_cours=2, gagnants=5, nouveaux=1, tirages=TOMBOLA, annonces=1),
    "sans tombola": dict(jour=17, en_cours=2, gagnants=5, annonces=1),
    "tombola sans gagnant": dict(jour=17, en_cours=2, tirages=TOMBOLA, annonces=1),
    "ouverture": dict(jour=19),
    "fin de soirée": dict(jour=2, en_cours=2, gagnants=8),
    "plus rien": dict(),
}


@pytest.mark.parametrize("taille", TAILLES, ids=lambda t: f"{t[0]}x{t[1]}")
@pytest.mark.parametrize("situation", SITUATIONS)
def test_chaque_situation_sans_debordement(ouvrir, taille, situation):
    _verifier_plein(ouvrir(_donnees(**SITUATIONS[situation]), taille))


@pytest.mark.parametrize("bits", range(64))
def test_chaque_combinaison_de_panneaux_donne_un_ecran_plein(ouvrir, bits):
    allumes = {n: not bits >> k & 1 for k, n in enumerate(live.CLES_PANNEAUX)}
    d = _donnees(jour=17, en_cours=2, gagnants=5, tirages=TOMBOLA, annonces=1)
    d["panneaux"] = allumes
    # Comme le serveur : un panneau éteint n'est pas collecté.
    for cle, voulus in {"aujourdhui": ("tournois", "programme"), "mouvements": ("mouvements",),
                        "jeux": ("chiffres",), "tombola": ("tombola",), "gagnants": ("gagnants",)}.items():
        if not any(allumes[n] for n in voulus):
            d.pop(cle)
    m = _verifier_plein(ouvrir(d))
    assert m["colonnes"] == (
        (allumes["tournois"] or allumes["programme"]) + (allumes["tombola"] or allumes["gagnants"])
        + (allumes["chiffres"] or allumes["mouvements"]))


# Mesurées sur `f07c527`, mêmes écrans, Chromium : (nombre, chiffres) -> px en 1920 × 1080.
AVANT = {(k, c): 102.0 for k in range(1, 6) for c in range(1, 5)} | {(4, 4): 88.0, (5, 4): 88.0}


@pytest.mark.parametrize("taille", TAILLES, ids=lambda t: f"{t[0]}x{t[1]}")
@pytest.mark.parametrize("gagnants", [True, False])
def test_les_numeros_ne_sont_jamais_plus_petits_qu_avant(ouvrir, taille, gagnants):
    page = ouvrir(_donnees(jour=17, en_cours=2, gagnants=5, annonces=1), taille)
    echelle = page.evaluate("parseFloat(getComputedStyle(document.body).fontSize)") / 30
    for (combien, chiffres), avant in AVANT.items():
        d = _donnees(jour=17, en_cours=2, gagnants=5, annonces=1,
                     tirages=[[int("8" * chiffres)] * combien])
        d["panneaux"]["gagnants"] = gagnants
        px, ecarts = page.evaluate("""d => { rendre(d);
          const b = document.querySelector('.numeros'), r = [...b.children].map(e => e.getBoundingClientRect());
          const e = r.slice(1).map((x, i) => Math.abs(x.top - r[i].top) < 2 ? x.left - r[i].right : null);
          return [parseFloat(getComputedStyle(b).fontSize), e.filter(x => x !== null)]; }""", d)
        assert px >= avant * echelle - 0.01, (combien, chiffres, px)
        assert all(e >= 0.9 * px for e in ecarts), (combien, chiffres, px, ecarts)
        assert page.evaluate(MESURE)["debords"] == [], (combien, chiffres)
        if combien == 1:
            assert px > 1.4 * avant * echelle


@pytest.mark.parametrize("taille", TAILLES, ids=lambda t: f"{t[0]}x{t[1]}")
@pytest.mark.parametrize("police", ["Verdana", "Arial", "system-ui"])
def test_une_police_plus_large_ne_coupe_rien(ouvrir, police, taille):
    """Un téléviseur sous Linux n'a pas la police du poste où l'écran a été dessiné."""
    d = _donnees(jour=17, en_cours=2, gagnants=5, tirages=[(214, 1873), (12,), *TOMBOLA], annonces=2)
    d["tombola"][2]["nouveau"] = True
    page = ouvrir(d, taille)
    page.add_style_tag(content=f"body {{ font-family: {police}, sans-serif !important; }}")
    page.evaluate("document.querySelectorAll('.numeros').forEach(b => b.dataset.ajuste = ''); rendre(DONNEES)")
    assert page.evaluate(MESURE)["debords"] == []
    for _ in range(3):
        page.evaluate("avancerTombola()")
        assert page.evaluate(MESURE)["debords"] == []


PAGES = """() => { const vues = new Set(), n = pagesJour.length; const parPage = [];
  for (let i = 0; i < Math.max(n, 1); i++) { pageJour = i; montrerPageJour(false);
    const l = [...document.querySelectorAll('#jour .ligne')].filter(e => e.getClientRects().length);
    const boite = document.getElementById('jour');
    parPage.push({ids: l.map(e => +e.dataset.id), coupe: boite.scrollHeight > boite.clientHeight + 1});
    l.forEach(e => vues.add(+e.dataset.id)); }
  const h = s => [...document.querySelectorAll(s)].reduce((t, e) => t + e.getBoundingClientRect().height, 0);
  return {parPage, vues: [...vues], flux: pagesJour.flat().map(l => l.id),
          tete: [...document.querySelectorAll('#jour [data-tete="1"]')].map(e => +e.dataset.id),
          hTete: h('#jour [data-tete="1"]'), dispo: document.getElementById('jour').clientHeight}; }"""


@pytest.mark.parametrize("taille", TAILLES, ids=lambda t: f"{t[0]}x{t[1]}")
@pytest.mark.parametrize("en_cours, jour", [
    (0, 1), (0, 12), (0, 200), (2, 17), (2, 3), (6, 10), (12, 0), (30, 3), (30, 170)])
def test_aucune_seance_absente_de_toutes_les_pages(ouvrir, taille, en_cours, jour):
    d = _donnees(jour=jour, en_cours=en_cours, gagnants=5, tirages=TOMBOLA, annonces=1)
    page = ouvrir(d, taille)
    r = page.evaluate(PAGES)
    assert set(r["vues"]) == {s["id"] for s in d["aujourdhui"]}
    assert not any(p["coupe"] for p in r["parPage"])
    # Chacune une fois : en tête, ou dans une seule page ; la tête, sur la moitié au plus.
    assert sorted(r["tete"] + r["flux"]) == sorted(s["id"] for s in d["aujourdhui"])
    assert r["hTete"] <= r["dispo"] / 2
    if len(r["parPage"]) > 1 and en_cours:
        assert all(0 in p["ids"] for p in r["parPage"])             # en tête de CHAQUE page…
        assert all(any(i not in r["parPage"][0]["ids"] for i in p["ids"])   # … sans la remplir
                   for p in r["parPage"][1:])


def _jour_affiche(page):
    return page.evaluate("[...document.querySelectorAll('#jour .ligne')]"
                         ".filter(e => e.getClientRects().length).map(e => +e.dataset.id)")


def _rafraichir(page, d):
    page.etat["d"] = d
    page.evaluate("rafraichir()")


@pytest.mark.parametrize("tirages, gagnants, parts", [
    (TOMBOLA, 5, [38, 36, 26]), (TOMBOLA, 0, [38, 36, 26]), ((), 5, [38, 36, 26]), ((), 0, [62, 38])])
def test_les_proportions_de_la_maquette(ouvrir, tirages, gagnants, parts):
    page = ouvrir(_donnees(jour=17, en_cours=2, tirages=tirages, gagnants=gagnants))
    larg = page.evaluate("[...document.querySelectorAll('.colonne')].map(e => e.getBoundingClientRect().width)"
                         ".filter(x => x)")
    assert [round(100 * x / sum(larg)) for x in larg] == pytest.approx(parts, abs=1)


def test_un_rafraichissement_n_interrompt_pas_le_fondu_d_un_gagnant(ouvrir):
    """L'élément affiché est le MÊME d'une lecture à l'autre, comme pour les annonces."""
    d = _donnees(annonces=1, gagnants=2, nouveaux=2)
    page = ouvrir(d)
    page.evaluate("document.querySelectorAll('.annonce-item').forEach(e => { e.temoin = 1; })")
    _rafraichir(page, d)
    assert page.evaluate("[...document.querySelectorAll('.annonce-item')].map(e => e.temoin)") == [1, 1, 1]


def test_un_rafraichissement_ne_ramene_pas_en_page_1(ouvrir):
    d = _donnees(jour=40, en_cours=2)
    page = ouvrir(d)
    page.evaluate("avancerJour()")
    deux = _jour_affiche(page)
    for _ in range(3):
        _rafraichir(page, d)
    assert _jour_affiche(page) == deux
    assert page.locator("#repere-jour").inner_text().startswith("page 2/")


def test_la_page_suit_ses_seances_pas_son_rang(ouvrir):
    d = _donnees(jour=40)
    page = ouvrir(d)
    page.evaluate("avancerJour()")
    lues = _jour_affiche(page)
    # Tout ce qui précédait a pris fin : ce qu'on lisait est passé en première page.
    _rafraichir(page, {**d, "aujourdhui": [s for s in d["aujourdhui"] if s["id"] >= lues[0]]})
    assert _jour_affiche(page)[0] == lues[0]
    assert page.locator("#repere-jour").inner_text().startswith("page 1/")


def test_toutes_les_seances_lues_sont_parties(ouvrir):
    d = _donnees(jour=40)
    page = ouvrir(d)
    page.evaluate("avancerJour()")
    # Toutes celles qu'on lisait sont parties : le même rang, jamais une page vide.
    _rafraichir(page, {**d, "aujourdhui": d["aujourdhui"][:3]})
    assert _jour_affiche(page) == [100, 101, 102]
    assert page.locator("#repere-jour").inner_text() == ""


def test_seance_passee_puis_plus_rien(ouvrir):
    page = ouvrir(_donnees(jour=1))
    _rafraichir(page, _donnees())
    assert not page.locator("#col-jour").is_visible()
    _verifier_plein(page)


# --- La bande ---------------------------------------------------------------
def _bande(page):
    return page.evaluate("""() => { const b = document.getElementById('bandeau-annonce');
      if (!b.getClientRects().length) return null;
      const c = [...document.querySelectorAll('.annonce-item.courante')];
      return [b.classList.contains('gagne'), document.getElementById('puce-annonce').textContent,
              c.map(e => e.textContent).join('|'), document.getElementById('repere-annonces').textContent]; }""")


PHRASE = "Tournoi {0} : victoire pour Gagnant {0}. Bravo !"


def test_le_tour_annonces_puis_gagnants(ouvrir):
    page = ouvrir(_donnees(annonces=2, gagnants=3, nouveaux=2))
    tour = []
    for _ in range(6):
        tour.append(_bande(page))
        page.evaluate("avancer()")
    assert tour == [
        [False, "📣", "Annonce 1", "1/4"], [False, "📣", "Annonce 2", "2/4"],
        # Deux gagnants en même temps : chacun sa page, le plus ancien d'abord.
        [True, "🏆", PHRASE.format(1), "3/4"], [True, "🏆", PHRASE.format(0), "4/4"],
        [False, "📣", "Annonce 1", "1/4"], [False, "📣", "Annonce 2", "2/4"]]


def test_un_gagnant_ne_change_ni_l_ordre_ni_la_place_des_annonces(ouvrir):
    page = ouvrir(_donnees(annonces=3))
    page.evaluate("avancer()")
    _rafraichir(page, _donnees(annonces=3, gagnants=1, nouveaux=1))
    assert _bande(page)[2] == "Annonce 2"
    page.evaluate("avancer()")
    assert _bande(page)[2] == "Annonce 3"
    page.evaluate("avancer()")
    assert _bande(page)[:3] == [True, "🏆", PHRASE.format(0)]
    _rafraichir(page, _donnees(annonces=3, gagnants=1))             # quinze minutes passées
    assert _bande(page)[:3] == [False, "📣", "Annonce 3"]


@pytest.mark.parametrize("nouveaux", [1, 2])
def test_zero_annonce(ouvrir, nouveaux):
    page = ouvrir(_donnees(gagnants=3, nouveaux=nouveaux))
    vus = set()
    for _ in range(4):
        vus.add(_bande(page)[2])
        page.evaluate("avancer()")
    assert vus == {PHRASE.format(i) for i in range(nouveaux)}
    assert _bande(page)[3] == ("" if nouveaux == 1 else "1/2")
    _rafraichir(page, _donnees(gagnants=3))
    assert _bande(page) is None
    _rafraichir(page, _donnees(gagnants=3, annonces=1))
    assert _bande(page) == [False, "📣", "Annonce 1", ""]


@pytest.mark.parametrize("annonces", [0, 1, 2])
def test_gagnant_efface_pendant_sa_page(ouvrir, annonces):
    page = ouvrir(_donnees(annonces=annonces, gagnants=1, nouveaux=1))
    for _ in range(annonces):
        page.evaluate("avancer()")
    assert _bande(page)[2] == PHRASE.format(0) and "Gagnant 0" in page.content()
    _rafraichir(page, _donnees(annonces=annonces))
    assert _bande(page) == ([False, "📣", f"Annonce {annonces}", "" if annonces < 2 else "2/2"]
                            if annonces else None)
    # Le nom a quitté la page entière, pas seulement ce qui en est visible.
    assert page.evaluate("document.body.querySelector('.ecran').outerHTML.includes('Gagnant 0')") is False


def test_un_seul_des_deux_gagnants_efface_pendant_sa_page(ouvrir):
    page = ouvrir(_donnees(gagnants=2, nouveaux=2, annonces=1))
    page.evaluate("avancer()")
    assert _bande(page)[2] == PHRASE.format(1)
    d = _donnees(gagnants=1, nouveaux=1, annonces=1)
    _rafraichir(page, d)
    assert _bande(page) == [True, "🏆", PHRASE.format(0), "2/2"]


def test_l_alerte_passe_devant_et_le_tour_reprend(ouvrir):
    page = ouvrir(_donnees(annonces=2, gagnants=1, nouveaux=1))
    page.evaluate("avancer(); avancer()")
    avant = _bande(page)
    assert avant[0]
    _rafraichir(page, _donnees(annonces=2, gagnants=1, nouveaux=1, alerte="Rapportez Azul"))
    assert _bande(page) is None and page.locator("#bandeau-alerte-tournoi").is_visible()
    page.evaluate("avancer(); avancer()")
    _rafraichir(page, _donnees(annonces=2, gagnants=1, nouveaux=1))
    assert _bande(page) == avant


def test_un_nom_corrige_change_dans_la_bande(ouvrir):
    page = ouvrir(_donnees(gagnants=1, nouveaux=1))
    d = _donnees(gagnants=1, nouveaux=1)
    d["gagnants"]["liste"][0]["nom"] = "Corrigé"
    _rafraichir(page, d)
    assert _bande(page)[2] == "Tournoi 0 : victoire pour Corrigé. Bravo !"


def test_un_titre_interminable_ne_chasse_pas_le_nom(ouvrir):
    d = _donnees(gagnants=1, nouveaux=1)
    d["gagnants"]["liste"][0]["titre"] = "Le très long tournoi " * 20
    page = ouvrir(d, (1280, 720))
    assert page.evaluate("""() => { const n = document.querySelector('.gagnant-item.courante').children[1].getBoundingClientRect(),
        b = document.getElementById('bandeau-annonce').getBoundingClientRect();
        return n.width > 0 && n.bottom <= b.bottom && n.right <= b.right; }""")
    _verifier_plein(page)


@pytest.mark.parametrize("nom", HOSTILES)
def test_noms_hostiles_dans_la_page(ouvrir, nom):
    d = _donnees(jour=2, gagnants=1, nouveaux=1)
    d["gagnants"]["liste"][0].update(nom=nom, titre=nom)
    d["aujourdhui"][0].update(nom=nom, lieu=nom)
    d["mouvements"][0]["nom"] = nom
    page = ouvrir(d)
    page.on("dialog", lambda x: page.erreurs.append("dialog"))
    assert page.locator(".gagnant .qui").inner_text() == nom
    assert page.locator(".ligne .nom").first.inner_text() == nom
    assert page.locator("img, .ecran script").count() == 0
    assert page.locator(".gagnant-item bdi").count() == 2
    _verifier_plein(page)


def test_et_n_autres_compte_ce_que_le_serveur_n_a_pas_envoye(ouvrir):
    page = ouvrir(_donnees(jour=17, gagnants=live.NB_GAGNANTS + 12, tirages=TOMBOLA))
    visibles = page.evaluate("[...document.querySelectorAll('.gagnant')].filter(e => e.getClientRects().length).length")
    assert visibles >= 3
    assert page.locator("#gagnants .reste").inner_text() == \
        f"et {live.NB_GAGNANTS + 12 - visibles} autres…"


def test_le_flux_remplit_sa_colonne_sans_annoncer_de_reste(ouvrir):
    page = ouvrir(_donnees(jour=17, gagnants=5, tirages=TOMBOLA, annonces=1))
    r = page.evaluate("""() => { const b = document.getElementById('mouvements');
      const l = [...b.querySelectorAll('.mouv')].filter(e => e.getClientRects().length);
      return [l.length, b.getBoundingClientRect().bottom - l[l.length - 1].getBoundingClientRect().bottom,
              l[0].getBoundingClientRect().height]; }""")
    assert r[0] >= 12 and r[1] < r[2] + 1           # il ne reste pas la place d'une ligne
    assert page.locator("#mouvements .reste").count() == 0


# --- Les minuteries ---------------------------------------------------------
def test_deux_heures_sans_derive(ouvrir):
    """Trois défilements et les rafraîchissements, deux heures durant : chacun à son rythme."""
    d = _donnees(jour=40, en_cours=2, gagnants=2, nouveaux=1, annonces=2,
                 tirages=[(1,), (2,), (3,)])
    page = ouvrir(_donnees())
    page.clock.install(time=datetime(2026, 11, 14, 14, 0))
    page.etat["d"] = d
    page.unroute("**/live")
    page.route("**/live", lambda r: r.fulfill(body=_page_fixe(d), content_type="text/html"))
    page.goto("http://salle.test/live")
    page.evaluate("""() => { window.n = {jour: 0, tombola: 0, bande: 0};
      const voir = (id, cle, filtre) => new MutationObserver(m => {
        if (m.some(x => filtre(x))) n[cle]++; }).observe(document.getElementById(id),
        {childList: true, characterData: true, subtree: true}); 
      voir('repere-jour', 'jour', () => true); voir('repere-tombola', 'tombola', () => true);
      voir('repere-annonces', 'bande', () => true);
      window.rafraichir = () => {}; }""")
    nb = page.evaluate("pagesJour.length")
    for minute in range(120):
        page.clock.run_for(60_000)
        page.evaluate("d => rendre(d)", d)
    etat = page.evaluate("[pageJour, tirageCourant, document.querySelectorAll('#jour .ligne').length,"
                         " document.querySelectorAll('.annonce-item').length,"
                         " document.querySelectorAll('.page-tombola').length]")
    s = 2 * 3600
    assert etat[0] == (s // live.DUREE_PAGE_JOUR_S) % nb
    assert etat[1] == (2 + s // live.DUREE_PAGE_TOMBOLA_S) % 3      # part du plus récent
    assert etat[2:] == [42, 3, 3]                                   # rien ne s'accumule
    # Annonce 1, annonce 2, gagnant : 900 pas de 8 s, trois pages.
    assert _bande(page)[3] == f"{(s // live.DUREE_DEFILEMENT_S) % 3 + 1}/3"
    assert page.erreurs == []


def test_un_nouveau_tirage_ne_touche_pas_aux_autres_defilements(ouvrir):
    page = ouvrir(_donnees(jour=40, annonces=2, gagnants=1, nouveaux=1, tirages=[(1,), (2,)]))
    page.evaluate("avancerJour(); avancer()")
    avant = _jour_affiche(page), _bande(page)
    _rafraichir(page, _donnees(jour=40, annonces=2, gagnants=1, nouveaux=1, tirages=[(1,), (2,), (3,)]))
    assert page.evaluate("tirageCourant") == 2
    assert (_jour_affiche(page), _bande(page)) == avant


def test_mouvement_reduit_pas_de_fondu_l_indicateur_reste(ouvrir):
    for mode, duree in (("reduce", "0s"), ("no-preference", "0.3s")):
        page = ouvrir(_donnees(jour=40, annonces=2, gagnants=1, nouveaux=1, tirages=TOMBOLA),
                      reduced_motion=mode)
        page.evaluate("avancerJour()")
        assert page.evaluate("getComputedStyle(document.querySelector('.ligne.apparait')).animationDuration") == duree
        assert page.locator("#repere-jour").inner_text().startswith("page 2/")


def test_le_reseau_qui_tombe_se_dit(ouvrir):
    page = ouvrir(_donnees(jour=3))
    page.unroute("**/live/data")
    page.route("**/live/data", lambda r: r.abort())
    for _ in range(3):
        assert not page.locator("#statut-reseau").is_visible()
        page.evaluate("rafraichir()")
    assert page.locator("#statut-reseau").is_visible()
    page.unroute("**/live/data")
    page.route("**/live/data", lambda r: r.fulfill(json=page.etat["d"]))
    page.evaluate("rafraichir()")
    assert not page.locator("#statut-reseau").is_visible()


def test_contrastes(ouvrir):
    """Texte ≥ 4,5:1, mesuré sur le fond réellement peint dessous."""
    page = ouvrir(_donnees(jour=6, en_cours=2, gagnants=3, nouveaux=1, tirages=TOMBOLA, annonces=1))
    d = _donnees(jour=6, en_cours=2, gagnants=3, nouveaux=1, tirages=TOMBOLA, annonces=1)
    for i, k in enumerate([{"statut": "annule"}, {"places": 0}, {"annonce": True, "places": 3}, {}]):
        d["aujourdhui"][2 + i].update(genre="tournoi", detail=True, **k)
    d["tombola"][0]["nouveau"] = True
    mesure = """d => { rendre(d); avancer();
      document.querySelectorAll('*').forEach(e => e.style.transition = 'none');
      const lum = c => { const [r, v, b] = c.match(/[\\d.]+/g).map(x => { x /= 255;
        return x <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4; });
        return .2126 * r + .7152 * v + .0722 * b; };
      const fond = e => { for (; e; e = e.parentElement) { const c = getComputedStyle(e).backgroundColor;
        if (!/, 0\\)$/.test(c)) return c; } };
      const out = {};
      for (const e of document.querySelectorAll('.ecran *')) {
        if (![...e.childNodes].some(n => n.nodeType === 3 && n.data.trim())) continue;
        if (!e.getClientRects().length || e.matches('.sr')) continue;
        const a = lum(getComputedStyle(e).color), b = lum(fond(e));
        const r = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
        const cle = (e.className || e.parentElement.className) + '/' + fond(e);
        out[cle] = Math.min(out[cle] ?? 99, r); }
      return out; }"""
    fonds = ""
    for _ in range(2):                              # la bande d'un gagnant, puis celle d'une annonce
        r = page.evaluate(mesure, d)
        fonds += str(list(r))
        assert min(r.values()) >= 4.5, {k: v for k, v in r.items() if v < 4.5}
    assert "rgb(22, 101, 52)" in fonds and "rgb(180, 83, 9)" in fonds


def test_vieux_gabarit_sur_les_nouvelles_donnees(conn, midi, visiteur, navigateur):
    """
    Un téléviseur resté sur la page d'avant la mise à jour continue d'afficher l'essentiel.
    La page d'avant est lue dans l'histoire du dépôt ; sans histoire, le test est ignoré.
    """
    import subprocess
    git = shutil.which("git")
    vieux = subprocess.run([git, "show", "f07c527:app/templates/live.html"], capture_output=True,
                           text=True) if git else None
    if not vieux or vieux.returncode:
        pytest.skip("page d'avant introuvable")
    from app.templating import templates
    _t(conn, "Lancé", "14:00", "lance")
    demain = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()
    _t(conn, "Bientôt", date_heure=demain)
    d = _data(visiteur)
    html = templates.env.from_string(vieux.stdout).render(
        data={**d, "aujourdhui": []}, duree_defilement_s=8, duree_page_tombola_s=12)
    page = navigateur.new_page(viewport={"width": 1920, "height": 1080})
    erreurs = []
    page.on("pageerror", lambda e: erreurs.append(str(e)))
    page.route("**/live", lambda r: r.fulfill(body=html, content_type="text/html"))
    page.route("**/live/data", lambda r: r.fulfill(json=d))
    page.goto("http://salle.test/live")
    page.evaluate("rafraichir()")
    texte = page.inner_text("body")
    assert erreurs == [] and "Bientôt" in texte and "TOURNOIS EN COURS" in texte.upper()
    assert not page.locator("#statut-reseau").is_visible()
    page.close()
