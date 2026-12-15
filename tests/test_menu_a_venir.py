"""
Menu public selon ce qui est à venir (lot agenda-3, série agenda, arbitrage 2).

Ce que ce fichier verrouille :

1. « séance publique à venir » (`vues.seance_publique_a_venir`, base des
   tournois) : les jours que montre `/programme`, la règle de la nuit, la fin
   de la séance, ce qui est public ; horloge figée, jamais une date en dur
   comparée à l'horloge réelle ;
2. « rendez-vous annoncé à venir » (`rendez_vous.annonce_a_venir`, base de
   prêt), en lecture seule ; le menu n'écrit rien ;
3. les QUATRE états (programme à venir oui/non × rendez-vous à venir
   oui/non), visiteur et bénévole, dans les trois rendus : ordre exact,
   jamais plus de trois cases ;
4. la visibilité du module rendez-vous, `aria-current` sur l'entrée promue ;
5. `/programme` sans rien à venir : message et lien ;
6. le coût : une ouverture de chaque base au plus pour un visiteur, aucune
   pour un bénévole ni sans module visible.
"""

import html
import sqlite3
from datetime import date, datetime, timedelta

import pytest

from app import menu as menu_mod
from app import modules, rendez_vous, services
from app.services import FUSEAU_LOCAL
from app.tournoi import db as tdb
from app.tournoi import routes_programme, vues
from tests.outils_horloge import HEURES_PIEGES, IDS_HEURES, figer_horloge
from tests.outils_menu import (
    menu, poser_rendez_vous, poser_seance, regler_date_evenement, rendez_vous_annonce,
    seance_a_venir, utc_local,
)
from tests.test_tombola import (  # noqa: F401 — fixtures partagées
    _conn, admin, bases, benevole, visiteur,
)

# Un samedi d'édition fictif, loin de l'horloge réelle : chaque test qui le
# compare à « maintenant » fige l'horloge.
SAMEDI = date(2031, 6, 14)
DIMANCHE = SAMEDI + timedelta(days=1)
LUNDI = SAMEDI + timedelta(days=2)


def _local(jour, h, m=0):
    return datetime(jour.year, jour.month, jour.day, h, m, tzinfo=FUSEAU_LOCAL)


def _etat(nom, etat):
    conn = _conn()
    try:
        modules.ecrire_etat_module(conn, nom, etat)
    finally:
        conn.close()


def _tous():
    for nom in modules.MODULES:
        _etat(nom, "benevoles" if modules.MODULES[nom].get("jamais_public") else "tous")


def _a_venir(instant, *, programme=True, tournois=True, jours=(SAMEDI, DIMANCHE)):
    conn = tdb.get_connection()
    try:
        return vues.seance_publique_a_venir(conn, list(jours), instant,
                                            programme=programme, tournois=tournois)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 1. Séance publique à venir
# ---------------------------------------------------------------------------
def test_sans_jour_ni_module_rien_n_est_a_venir(bases):
    poser_seance(utc_local(SAMEDI, 14))
    instant = _local(SAMEDI, 10)
    assert _a_venir(instant) is True
    assert _a_venir(instant, jours=()) is False
    assert _a_venir(instant, programme=False, tournois=False) is False


@pytest.mark.parametrize("champs,attendu", [
    ({}, True),                                        # animation publiée
    ({"etat": "brouillon"}, False),
    ({"etat": "annule"}, False),
    ({"date_heure": None}, False),                     # séance sans date
    ({"date_heure": "pas une date"}, False),           # illisible : ignorée
    ({"tournoi": True}, True),                         # tournoi annoncé
    ({"tournoi": True, "inscription_en_ligne": 0}, True),  # sans inscription en ligne
    ({"tournoi": True, "etat": "annule"}, False),
    ({"tournoi": True, "etat": "brouillon"}, False),
], ids=["publiee", "brouillon", "annulee", "sans-date", "illisible", "tournoi",
        "tournoi-sans-inscription", "tournoi-annule", "tournoi-brouillon"])
def test_ce_qui_est_public(bases, champs, attendu):
    champs = dict(champs)
    quand = champs.pop("date_heure", utc_local(DIMANCHE, 15))
    poser_seance(quand, **champs)
    assert _a_venir(_local(SAMEDI, 10)) is attendu


def test_chaque_module_ne_compte_que_ses_seances(bases):
    """Module « programme » visible mais « tournois » non, et l'inverse."""
    poser_seance(utc_local(SAMEDI, 15), tournoi=True)
    instant = _local(SAMEDI, 10)
    assert _a_venir(instant, programme=True, tournois=False) is False
    assert _a_venir(instant, programme=False, tournois=True) is True
    poser_seance(utc_local(SAMEDI, 16))
    assert _a_venir(instant, programme=True, tournois=False) is True


@pytest.mark.parametrize("debut,duree,instant,attendu", [
    ((SAMEDI, 14), 60, (SAMEDI, 13, 59), True),     # pas commencée
    ((SAMEDI, 14), 60, (SAMEDI, 14, 30), True),     # en cours : compte
    ((SAMEDI, 14), 60, (SAMEDI, 15, 0), False),     # finie à l'instant
    ((SAMEDI, 14), None, (SAMEDI, 14, 59), True),   # durée absente : 60 min
    ((SAMEDI, 14), 0, (SAMEDI, 15, 1), False),      # durée nulle : 60 min aussi
    ((SAMEDI, 14), 600, (SAMEDI, 23, 0), True),     # longue séance
], ids=["avant", "en-cours", "finie", "duree-absente", "duree-nulle", "longue"])
def test_fin_de_la_seance(bases, debut, duree, instant, attendu):
    poser_seance(utc_local(*debut), duree=duree)
    assert _a_venir(_local(*instant)) is attendu


@pytest.mark.parametrize("debut,attendu", [
    ((SAMEDI, 5, 30), False),      # 5 h 30 samedi : nuit de vendredi, hors édition
    ((SAMEDI, 6, 0), True),        # 6 h samedi : premier jour
    ((LUNDI, 0, 30), True),        # 0 h 30 lundi : nuit de dimanche, dans l'édition
    ((LUNDI, 5, 59), True),
    ((LUNDI, 6, 0), False),        # 6 h lundi : un troisième jour, hors édition
], ids=["vendredi-5h30", "samedi-6h", "lundi-0h30", "lundi-5h59", "lundi-6h"])
def test_regle_de_la_nuit(bases, debut, attendu):
    poser_seance(utc_local(*debut), duree=30)
    assert _a_venir(_local(SAMEDI, 1)) is attendu


def test_fenetre_de_l_edition():
    debut, fin = vues.fenetre_edition([SAMEDI, DIMANCHE])
    assert debut == _local(SAMEDI, 6)
    assert fin == _local(LUNDI, 6)


@pytest.mark.parametrize("heure", HEURES_PIEGES, ids=IDS_HEURES)
def test_menu_autour_de_minuit(visiteur, monkeypatch, heure):
    """Une séance de la nuit de dimanche (23 h 30 – 0 h 30) : à midi, 23 h 45
    et 0 h 10 du lundi, il reste quelque chose ; à 0 h 40, plus rien."""
    _tous()
    regler_date_evenement(SAMEDI)
    poser_seance(utc_local(DIMANCHE, 23, 30), duree=60)
    jour = LUNDI if heure[0] < 6 else DIMANCHE
    figer_horloge(monkeypatch, _local(jour, *heure), menu_mod)
    assert "/programme" in menu(visiteur.get("/catalogue").text).hrefs("barre")
    figer_horloge(monkeypatch, _local(LUNDI, 0, 40), menu_mod)
    assert "/programme" not in menu(visiteur.get("/catalogue").text).mobile()


def test_sans_date_d_evenement_l_entree_disparait(visiteur, benevole):
    _tous()
    poser_seance(utc_local(date.today() + timedelta(days=3), 14))
    mv = menu(visiteur.get("/catalogue").text)
    assert "/programme" not in mv.mobile() + mv.hrefs("large")
    assert "/grille" not in mv.mobile() + mv.hrefs("large")
    assert "/programme" in menu(benevole.get("/catalogue").text).hrefs("barre")


# ---------------------------------------------------------------------------
# 2. Rendez-vous annoncé à venir — en lecture seule
# ---------------------------------------------------------------------------
JOUR = date(2031, 3, 10)


def _rdv_a_venir(jour=JOUR):
    conn = _conn()
    try:
        return rendez_vous.annonce_a_venir(conn, jour)
    finally:
        conn.close()


def _regulier(*, actif=1, annonce=1):
    conn = _conn()
    try:
        id_lieu = conn.execute("INSERT INTO lieux_rendez_vous (nom) VALUES ('Lieu R')").lastrowid
        cur = conn.execute(
            "INSERT INTO rendez_vous_reguliers (nom, id_lieu, type, heure_debut, heure_fin, "
            "regle, jour_semaine, annonce_publique, actif) "
            "VALUES ('Soirée fictive', ?, 'soiree', '20:00', '23:00', 'chaque_semaine', 1, ?, ?)",
            (id_lieu, annonce, actif))
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


@pytest.mark.parametrize("decalage,annonce,annule,attendu", [
    (7, 1, 0, True),       # public, futur
    (0, 1, 0, True),       # aujourd'hui : la page le liste encore
    (7, 1, 1, False),      # annulé
    (7, 0, 0, False),      # non annoncé
    (-1, 1, 0, False),     # passé
], ids=["futur", "aujourd-hui", "annule", "non-annonce", "passe"])
def test_rendez_vous_ponctuel(bases, decalage, annonce, annule, attendu):
    poser_rendez_vous(JOUR + timedelta(days=decalage), annonce=annonce, annule=annule)
    assert _rdv_a_venir() is attendu


def test_aucun_rendez_vous(bases):
    assert _rdv_a_venir() is False


def test_regulier_actif_sans_occurrence_creee(bases):
    _regulier()
    assert _rdv_a_venir() is True


@pytest.mark.parametrize("actif,annonce", [(0, 1), (1, 0)], ids=["archive", "non-annonce"])
def test_regulier_archive_ou_non_annonce(bases, actif, annonce):
    _regulier(actif=actif, annonce=annonce)
    assert _rdv_a_venir() is False


def test_regulier_dont_les_dates_ont_ete_retirees(bases):
    """Horizon couvert, ses rendez-vous supprimés ou annulés à la main : la
    page n'aurait rien d'annoncé à montrer, l'entrée ne paraît pas."""
    _regulier()
    conn = _conn()
    try:
        assert rendez_vous.preparer(conn, JOUR) > 0
        assert rendez_vous.annonce_a_venir(conn, JOUR) is True
        conn.execute("UPDATE rendez_vous SET annule = 1 WHERE date < '2031-04-01'")
        conn.execute("DELETE FROM rendez_vous WHERE date >= '2031-04-01'")
        conn.commit()
        assert rendez_vous.annonce_a_venir(conn, JOUR) is False
        # Le lendemain, `preparer` a de nouveau un jour à créer : il compte.
        assert rendez_vous.annonce_a_venir(conn, JOUR + timedelta(days=1)) is True
    finally:
        conn.close()


def _compter(table):
    conn = _conn()
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


def test_le_menu_n_ecrit_rien(visiteur):
    """Un régulier actif dont rien n'est encore créé : l'entrée paraît, mais
    l'affichage du catalogue ne crée aucun rendez-vous ni marque d'horizon."""
    _tous()
    _regulier()
    avant = (_compter("rendez_vous"), _compter("parametres"))
    conn = _conn()
    try:
        marque = services.lire_parametre(conn, rendez_vous.CLE_HORIZON)
    finally:
        conn.close()
    m = menu(visiteur.get("/catalogue").text)
    assert "/rendez-vous" in m.hrefs("barre") or "/rendez-vous" in m.hrefs("plus")
    assert (_compter("rendez_vous"), _compter("parametres")) == avant
    conn = _conn()
    try:
        assert services.lire_parametre(conn, rendez_vous.CLE_HORIZON) == marque is None
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 3. Les quatre états, visiteur et bénévole, trois rendus
# ---------------------------------------------------------------------------
def _poser_etat(programme, rdv):
    if programme:
        seance_a_venir()
    else:
        # Une édition passée : sa séance a eu lieu.
        passe = date.today() - timedelta(days=30)
        regler_date_evenement(passe)
        poser_seance(utc_local(passe, 14))
    if rdv:
        rendez_vous_annonce()


VISITEUR = {
    (True, True): (["/catalogue", "/programme", "/grille"],
                   ["/catalogue", "/programme", "/tournois", "/tombola", "/rendez-vous"]),
    (True, False): (["/catalogue", "/programme", "/grille"],
                    ["/catalogue", "/programme", "/tournois", "/tombola"]),
    (False, True): (["/catalogue", "/rendez-vous"],
                    ["/catalogue", "/tournois", "/tombola", "/rendez-vous"]),
    (False, False): (["/catalogue"],
                     ["/catalogue", "/tournois", "/tombola"]),
}
ETATS = list(VISITEUR)
IDS_ETATS = ["programme-et-rdv", "programme-seul", "rdv-seul", "rien"]


@pytest.mark.parametrize("programme,rdv", ETATS, ids=IDS_ETATS)
def test_quatre_etats_visiteur(visiteur, programme, rdv):
    _tous()
    _poser_etat(programme, rdv)
    m = menu(visiteur.get("/catalogue").text)
    barre, a_plat = VISITEUR[(programme, rdv)]
    assert m.hrefs("barre") == barre
    assert len(m.hrefs("barre")) <= 3
    assert m.a_plat() == a_plat
    tout = m.mobile()
    assert sorted(tout) == sorted(m.hrefs("large"))           # rien de perdu entre rendus
    assert not set(m.hrefs("barre")) & set(m.hrefs("plus"))  # aucun doublon
    assert ("/programme" in tout) is programme
    assert ("/grille" in tout) is programme
    assert ("/rendez-vous" in tout) is rdv
    if programme and rdv:
        assert "/rendez-vous" in m.hrefs("plus")              # l'événement a la case
    # « Tournois » et « Palmarès » ne changent pas.
    assert "/tournois" in tout and "/palmares" in tout


@pytest.mark.parametrize("programme,rdv", ETATS, ids=IDS_ETATS)
def test_quatre_etats_benevole_inchange(benevole, programme, rdv):
    _tous()
    _poser_etat(programme, rdv)
    m = menu(benevole.get("/catalogue").text)
    assert m.hrefs("barre") == ["/scanner", "/catalogue", "/programme"]
    assert m.a_plat() == ["/scanner", "/catalogue", "/sortis", "/maintenance", "/tournois"]
    assert "/grille" in m.hrefs("plus") and "/rendez-vous" in m.hrefs("plus")
    assert sorted(m.mobile()) == sorted(m.hrefs("large"))


@pytest.mark.parametrize("etat", ["benevoles", "discret", "desactive"])
def test_module_rendez_vous_non_public_pas_d_entree_promue(visiteur, benevole, etat):
    _tous()
    _poser_etat(False, True)
    _etat("rendez_vous", etat)
    mv = menu(visiteur.get("/catalogue").text)
    assert "/rendez-vous" not in mv.mobile() + mv.hrefs("large")
    assert mv.hrefs("barre") == ["/catalogue"]
    mb = menu(benevole.get("/catalogue").text)
    assert ("/rendez-vous" in mb.hrefs("plus")) is (etat != "desactive")


def test_aria_current_sur_l_entree_promue(visiteur):
    _tous()
    _poser_etat(False, True)
    m = menu(visiteur.get("/rendez-vous").text)
    assert m.courants("barre") == ["/rendez-vous"]
    assert m.courants("plus") == []
    assert m.courants("large") == ["/rendez-vous"]
    assert "plus-courant" not in m.summary["classes"]
    # Dans « Plus » quand l'événement a la case : la tuile porte l'attribut.
    seance_a_venir()
    m = menu(visiteur.get("/rendez-vous").text)
    assert m.courants("barre") == []
    assert m.courants("plus") == ["/rendez-vous"]
    assert "plus-courant" in m.summary["classes"]


# ---------------------------------------------------------------------------
# 5. /programme quand rien n'est à venir
# ---------------------------------------------------------------------------
def _message(page):
    if 'programme-termine' not in page:
        return None
    return html.unescape(page.split('programme-termine">')[1].split("</div>")[0])


def test_programme_edition_terminee_avec_lien(visiteur):
    _tous()
    _poser_etat(False, True)
    r = visiteur.get("/programme")
    assert r.status_code == 200
    bloc = _message(r.text)
    assert routes_programme.MESSAGE_EDITION_TERMINEE in bloc
    assert 'href="/rendez-vous"' in bloc and "Voir nos rendez-vous" in bloc
    assert 'class="lien lien-cible"' in bloc
    # Le programme de l'édition passée reste affiché dessous.
    assert "Séance" in r.text


def test_programme_sans_lien_si_les_rendez_vous_ne_se_montrent_pas(visiteur):
    _tous()
    _poser_etat(False, True)
    _etat("rendez_vous", "desactive")
    bloc = _message(visiteur.get("/programme").text)
    assert routes_programme.MESSAGE_EDITION_TERMINEE in bloc
    assert "/rendez-vous" not in bloc
    _etat("rendez_vous", "tous")
    conn = _conn()
    try:
        conn.execute("DELETE FROM rendez_vous")
        conn.commit()
    finally:
        conn.close()
    assert "/rendez-vous" not in _message(visiteur.get("/programme").text)


def test_programme_a_venir_aucun_message(visiteur):
    _tous()
    _poser_etat(True, True)
    assert _message(visiteur.get("/programme").text) is None


def test_programme_sans_date_garde_son_message(visiteur):
    _tous()
    html = visiteur.get("/programme").text
    assert _message(html) is None
    assert "Aucune date d'événement" in html


@pytest.mark.parametrize("instant,attendu", [
    (_local(SAMEDI, 5), routes_programme.MESSAGE_PAS_ENCORE_PUBLIE),
    (_local(DIMANCHE, 20), routes_programme.MESSAGE_RIEN_A_VENIR),
    (_local(LUNDI, 6), routes_programme.MESSAGE_EDITION_TERMINEE),
], ids=["avant", "pendant", "apres"])
def test_programme_message_selon_le_moment(visiteur, monkeypatch, instant, attendu):
    _tous()
    regler_date_evenement(SAMEDI)
    poser_seance(utc_local(SAMEDI, 14))
    figer_horloge(monkeypatch, instant, routes_programme, menu_mod)
    if instant < _local(SAMEDI, 15):
        # Avant l'édition, rien de PUBLIÉ : la séance est un brouillon.
        conn = tdb.get_connection()
        try:
            conn.execute("UPDATE creneaux SET etat = 'brouillon'")
            conn.commit()
        finally:
            conn.close()
    assert attendu in _message(visiteur.get("/programme").text)


def test_programme_le_benevole_lit_aussi_le_message(benevole):
    _tous()
    _poser_etat(False, False)
    bloc = _message(benevole.get("/programme").text)
    assert routes_programme.MESSAGE_EDITION_TERMINEE in bloc
    assert 'href="/rendez-vous"' in bloc     # module visible : son entrée est au menu


# ---------------------------------------------------------------------------
# 6. Coût : lectures bornées
# ---------------------------------------------------------------------------
def _espionner(monkeypatch):
    """Compte les ouvertures et les instructions des deux connexions du menu."""
    compte = {"pret": 0, "tournoi": 0, "instr_pret": 0, "instr_tournoi": 0}
    for nom in ("pret", "tournoi"):
        vraie = getattr(menu_mod, f"get_{nom}_connection")

        def ouvrir(nom=nom, vraie=vraie):
            compte[nom] += 1
            conn = vraie()
            conn.set_trace_callback(
                lambda sql, nom=nom: compte.__setitem__(f"instr_{nom}", compte[f"instr_{nom}"] + 1))
            return conn
        monkeypatch.setattr(menu_mod, f"get_{nom}_connection", ouvrir)
    return compte


def test_visiteur_une_ouverture_par_base_au_plus(visiteur, monkeypatch):
    _tous()
    _poser_etat(True, True)
    compte = _espionner(monkeypatch)
    assert visiteur.get("/catalogue").status_code == 200
    assert compte["pret"] == 1 and compte["tournoi"] == 1
    # Prêt : la date d'événement et les rendez-vous ; tournois : un EXISTS.
    assert compte["instr_pret"] <= 2
    assert compte["instr_tournoi"] <= 1


def test_benevole_aucune_lecture_de_plus(benevole, monkeypatch):
    _tous()
    _poser_etat(True, True)
    compte = _espionner(monkeypatch)
    assert benevole.get("/catalogue").status_code == 200
    assert compte["pret"] == compte["tournoi"] == 0


def test_sans_module_visible_aucune_lecture(visiteur, monkeypatch):
    _tous()
    _poser_etat(True, True)
    for nom in ("programme", "tournois", "rendez_vous"):
        _etat(nom, "desactive")
    compte = _espionner(monkeypatch)
    assert visiteur.get("/catalogue").status_code == 200
    assert compte["pret"] == compte["tournoi"] == 0


def test_sans_date_pas_de_lecture_des_tournois(visiteur, monkeypatch):
    _tous()
    compte = _espionner(monkeypatch)
    visiteur.get("/catalogue")
    assert compte["pret"] == 1 and compte["tournoi"] == 0


def test_base_en_panne_le_menu_d_avant(visiteur, monkeypatch):
    """Ne jamais bloquer : si une base ne répond pas, la page s'affiche avec
    le menu d'avant ce lot (« Programme » présent, rien de promu)."""
    _tous()
    _poser_etat(False, True)

    def panne():
        raise sqlite3.OperationalError("base indisponible")
    monkeypatch.setattr(menu_mod, "get_tournoi_connection", panne)
    r = visiteur.get("/catalogue")
    assert r.status_code == 200
    m = menu(r.text)
    assert m.hrefs("barre") == ["/catalogue", "/programme", "/grille"]
    assert "/rendez-vous" not in m.mobile()
