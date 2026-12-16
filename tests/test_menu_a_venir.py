"""
Menu public selon ce qui est à venir (lot agenda-3, série agenda, arbitrage 2 ;
revu au lot agenda-3b, arbitrages 5 à 8).

Ce que ce fichier verrouille :

1. « séance publique à venir » (`vues.seance_publique_a_venir`, base des
   tournois) : les jours que montre `/programme`, la règle de la nuit, la fin
   de la séance, ce qui est public ; horloge figée, jamais une date en dur
   comparée à l'horloge réelle ;
2. le menu n'écrit rien, même avec un rendez-vous régulier dont aucune date
   n'est encore créée ;
3. les QUATRE états (séance à venir oui/non × module rendez-vous visible
   oui/non), visiteur et bénévole, dans les trois rendus : ordre exact ;
   « Rendez-vous » dans la barre dès que le module est visible (lot agenda-3b) ;
4. `aria-current` sur « Rendez-vous » ;
5. `/programme` et `/grille` sans rien à venir : message et lien, partagés ;
   « Programme en liste » en tête de la grille ;
6. le coût : une ouverture de chaque base au plus pour un visiteur (une
   seule lecture dans la base de prêt), de même pour un bénévole quand
   « Nos rendez-vous » est visible (sa case de la barre, correctif après
   la 2.5.0), aucune sinon ni sans module de la grille visible.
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
    menu, poser_seance, regler_date_evenement, seance_a_venir, utc_local,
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
    assert "/grille" in menu(visiteur.get("/catalogue").text).hrefs("barre")
    figer_horloge(monkeypatch, _local(LUNDI, 0, 40), menu_mod)
    assert "/grille" not in menu(visiteur.get("/catalogue").text).mobile()


def test_sans_date_d_evenement_l_entree_disparait(visiteur, benevole):
    _tous()
    poser_seance(utc_local(date.today() + timedelta(days=3), 14))
    mv = menu(visiteur.get("/catalogue").text)
    assert "/programme" not in mv.mobile() + mv.hrefs("large")
    assert "/grille" not in mv.mobile() + mv.hrefs("large")
    # Le bénévole garde « Programme », dans « Plus » : sa case de la barre
    # est à « Nos rendez-vous » quand rien n'est à venir (`HORS_EDITION`).
    mb = menu(benevole.get("/catalogue").text)
    assert "/grille" in mb.hrefs("plus")
    assert mb.hrefs("barre") == ["/scanner", "/catalogue", "/rendez-vous"]


# ---------------------------------------------------------------------------
# 2. Le menu n'écrit rien
# ---------------------------------------------------------------------------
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


def _compter(table):
    conn = _conn()
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


def test_le_menu_n_ecrit_rien(visiteur):
    """Un régulier actif dont rien n'est encore créé : l'entrée paraît (module
    visible), mais l'affichage du catalogue ne crée aucun rendez-vous ni
    marque d'horizon (seule la page `/rendez-vous` appelle `preparer`)."""
    _tous()
    _regulier()
    avant = (_compter("rendez_vous"), _compter("parametres"))
    conn = _conn()
    try:
        marque = services.lire_parametre(conn, rendez_vous.CLE_HORIZON)
    finally:
        conn.close()
    m = menu(visiteur.get("/catalogue").text)
    assert "/rendez-vous" in m.hrefs("barre")
    assert (_compter("rendez_vous"), _compter("parametres")) == avant
    conn = _conn()
    try:
        assert services.lire_parametre(conn, rendez_vous.CLE_HORIZON) == marque is None
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 3. Les quatre états, visiteur et bénévole, trois rendus
# ---------------------------------------------------------------------------
def _poser_etat(programme, rdv=True):
    """`programme` : une séance à venir ou une édition passée ; `rdv` : le
    module rendez-vous visible par tous ou désactivé. Après `_tous()`."""
    if programme:
        seance_a_venir()
    else:
        # Une édition passée : sa séance a eu lieu.
        passe = date.today() - timedelta(days=30)
        regler_date_evenement(passe)
        poser_seance(utc_local(passe, 14))
    if not rdv:
        _etat("rendez_vous", "desactive")


VISITEUR = {
    (True, True): (["/catalogue", "/grille", "/rendez-vous"],
                   ["/catalogue", "/grille", "/tournois", "/tombola", "/rendez-vous"]),
    (True, False): (["/catalogue", "/grille"],
                    ["/catalogue", "/grille", "/tournois", "/tombola"]),
    (False, True): (["/catalogue", "/rendez-vous"],
                    ["/catalogue", "/tournois", "/tombola", "/rendez-vous"]),
    (False, False): (["/catalogue"],
                     ["/catalogue", "/tournois", "/tombola"]),
}
ETATS = list(VISITEUR)
IDS_ETATS = ["seance-et-rdv", "seance-seule", "rdv-seul", "rien"]


@pytest.mark.parametrize("programme,rdv", ETATS, ids=IDS_ETATS)
def test_quatre_etats_visiteur(visiteur, programme, rdv):
    _tous()
    _poser_etat(programme, rdv)
    m = menu(visiteur.get("/catalogue").text)
    barre, a_plat = VISITEUR[(programme, rdv)]
    assert m.hrefs("barre") == barre
    assert m.a_plat() == a_plat
    tout = m.mobile()
    assert sorted(tout) == sorted(m.hrefs("large"))           # rien de perdu entre rendus
    assert not set(m.hrefs("barre")) & set(m.hrefs("plus"))  # aucun doublon
    assert ("/grille" in tout) is programme
    assert "/programme" not in tout                           # une seule entrée, vers la grille
    assert ("/rendez-vous" in tout) is rdv
    for rendu in ("barre", "plus", "large"):
        assert "Grille par lieu" not in m.textes(rendu)
    # « Tournois » et « Palmarès » ne changent pas.
    assert "/tournois" in tout and "/palmares" in tout


# La barre du bénévole (correctif après la 2.5.0, `menu.HORS_EDITION`) :
# « Programme » tant qu'une séance est à venir, « Nos rendez-vous » sinon,
# s'il est visible ; sans lui, « Programme » reste.
BENEVOLE_BARRE = {
    (True, True): ["/scanner", "/catalogue", "/grille"],
    (True, False): ["/scanner", "/catalogue", "/grille"],
    (False, True): ["/scanner", "/catalogue", "/rendez-vous"],
    (False, False): ["/scanner", "/catalogue", "/grille"],
}


@pytest.mark.parametrize("programme,rdv", ETATS, ids=IDS_ETATS)
def test_quatre_etats_benevole(benevole, programme, rdv):
    _tous()
    _poser_etat(programme, rdv)
    m = menu(benevole.get("/catalogue").text)
    assert m.hrefs("barre") == BENEVOLE_BARRE[(programme, rdv)]
    assert "/grille" in m.mobile()                            # jamais perdu
    assert not set(m.hrefs("barre")) & set(m.hrefs("plus"))  # aucun doublon
    assert m.a_plat() == ["/scanner", "/catalogue", "/sortis", "/maintenance", "/tournois"]
    assert ("/rendez-vous" in m.mobile()) is rdv
    assert "/programme" not in m.mobile()
    assert sorted(m.mobile()) == sorted(m.hrefs("large"))


def test_aria_current_sur_rendez_vous(visiteur):
    """Dans la barre avec ou sans séance à venir : l'attribut sur la case, une
    fois par rendu, et aucun repère sur « Plus »."""
    _tous()
    for _ in range(2):
        m = menu(visiteur.get("/rendez-vous").text)
        assert m.courants("barre") == ["/rendez-vous"]
        assert m.courants("plus") == []
        assert m.courants("large") == ["/rendez-vous"]
        assert "plus-courant" not in m.summary["classes"]
        seance_a_venir()


# ---------------------------------------------------------------------------
# 5. /programme et /grille quand rien n'est à venir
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


@pytest.mark.parametrize("url", ["/programme", "/grille"])
def test_lien_rendez_vous_suit_le_module(visiteur, url):
    """Le lien suit l'entrée du menu : le module visible suffit, rendez-vous
    annoncés ou non (lot agenda-3b, arbitrage 7)."""
    _tous()
    _poser_etat(False, False)
    bloc = _message(visiteur.get(url).text)
    assert routes_programme.MESSAGE_EDITION_TERMINEE in bloc
    assert "/rendez-vous" not in bloc
    _etat("rendez_vous", "tous")
    assert 'href="/rendez-vous"' in _message(visiteur.get(url).text)


@pytest.mark.parametrize("url", ["/programme", "/grille"])
def test_programme_a_venir_aucun_message(visiteur, url):
    _tous()
    _poser_etat(True, True)
    assert _message(visiteur.get(url).text) is None


def test_grille_edition_terminee_avec_lien(visiteur):
    """Lot agenda-3b : le visiteur qui entre par « Programme » arrive sur la
    grille ; le message d'agenda-3 y est aussi (fragment partagé)."""
    _tous()
    _poser_etat(False, True)
    r = visiteur.get("/grille")
    assert r.status_code == 200
    bloc = _message(r.text)
    assert routes_programme.MESSAGE_EDITION_TERMINEE in bloc
    assert 'href="/rendez-vous"' in bloc and "Voir nos rendez-vous" in bloc
    # La grille de l'édition passée reste affichée dessous.
    assert "Séance" in r.text


def test_grille_message_tournois_seuls(visiteur):
    """Module programme désactivé : la grille ne montre que les tournois, et le
    message ne compte qu'eux."""
    _tous()
    _etat("programme", "desactive")
    seance_a_venir()                 # une animation et un tournoi à venir
    assert _message(visiteur.get("/grille").text) is None
    tdb_conn = tdb.get_connection()
    try:
        tdb_conn.execute("DELETE FROM creneaux WHERE est_tournoi = 1")
        tdb_conn.commit()
    finally:
        tdb_conn.close()
    # Il ne reste qu'une animation, que ce visiteur ne voit pas.
    assert _message(visiteur.get("/grille").text) is not None


def _tete_grille(page):
    return page.split('class="lieux-liens">')[1].split("</p>")[0]


def test_programme_en_liste_en_tete_de_la_grille(visiteur):
    """Lot agenda-3b, arbitrage 5 : le lien de tête de la grille vers la liste
    s'appelle « Programme en liste », présent si le module programme est
    visible."""
    _tous()
    seance_a_venir()
    tete = _tete_grille(visiteur.get("/grille").text)
    assert '<a class="lien" href="/programme">Programme en liste</a>' in tete
    _etat("programme", "desactive")
    assert "/programme" not in _tete_grille(visiteur.get("/grille").text)


def test_grille_sans_date_garde_son_message(visiteur):
    _tous()
    page = visiteur.get("/grille").text
    assert _message(page) is None
    assert "Aucune date d'événement" in page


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
    _poser_etat(False, True)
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
    # Prêt : la date d'événement seule (la lecture des rendez-vous d'agenda-3
    # est retirée au lot agenda-3b) ; tournois : un EXISTS.
    assert compte["instr_pret"] <= 1
    assert compte["instr_tournoi"] <= 1


def test_benevole_une_ouverture_par_base_au_plus(benevole, monkeypatch):
    """Correctif après la 2.5.0 : le bénévole lit ce que lit le visiteur,
    pour sa case « Programme » / « Nos rendez-vous »."""
    _tous()
    _poser_etat(True, True)
    compte = _espionner(monkeypatch)
    assert benevole.get("/catalogue").status_code == 200
    assert compte["pret"] == 1 and compte["tournoi"] == 1
    assert compte["instr_pret"] <= 1 and compte["instr_tournoi"] <= 1


@pytest.mark.parametrize("module", ["rendez_vous", "programme_et_tournois"])
def test_benevole_aucune_lecture_sans_remplacant_possible(benevole, monkeypatch, module):
    """Sans « Nos rendez-vous » visible, rien à mettre à la place : aucune
    lecture, comme avant. Sans module de la grille, rien à remplacer."""
    _tous()
    _poser_etat(True, True)
    for nom in (["rendez_vous"] if module == "rendez_vous" else ["programme", "tournois"]):
        _etat(nom, "desactive")
    compte = _espionner(monkeypatch)
    r = benevole.get("/catalogue")
    assert r.status_code == 200
    assert compte["pret"] == compte["tournoi"] == 0
    # Règle du lot menu-1 intacte : un module désactivé n'a pas de remplaçant.
    assert menu(r.text).hrefs("barre")[:2] == ["/scanner", "/catalogue"]
    if module == "programme_et_tournois":
        assert menu(r.text).hrefs("barre") == ["/scanner", "/catalogue"]


def test_benevole_base_en_panne_garde_programme(benevole, monkeypatch):
    """Ne jamais bloquer : base des tournois en panne, la page s'affiche et
    la barre du bénévole est celle d'avant le correctif."""
    _tous()
    _poser_etat(False, True)

    def panne():
        raise sqlite3.OperationalError("base indisponible")
    monkeypatch.setattr(menu_mod, "get_tournoi_connection", panne)
    r = benevole.get("/catalogue")
    assert r.status_code == 200
    assert menu(r.text).hrefs("barre") == ["/scanner", "/catalogue", "/grille"]


def test_sans_module_visible_aucune_lecture(visiteur, monkeypatch):
    _tous()
    _poser_etat(True, True)
    for nom in ("programme", "tournois"):
        _etat(nom, "desactive")
    compte = _espionner(monkeypatch)
    r = visiteur.get("/catalogue")
    assert r.status_code == 200
    # « Rendez-vous » est au menu sans aucune lecture de données.
    assert "/rendez-vous" in menu(r.text).hrefs("barre")
    assert compte["pret"] == compte["tournoi"] == 0


def test_sans_date_pas_de_lecture_des_tournois(visiteur, monkeypatch):
    _tous()
    compte = _espionner(monkeypatch)
    visiteur.get("/catalogue")
    assert compte["pret"] == 1 and compte["tournoi"] == 0


def test_base_en_panne_le_menu_d_avant(visiteur, monkeypatch):
    """Ne jamais bloquer : si une base ne répond pas, la page s'affiche et
    « Programme » reste au menu, comme avant le lot agenda-3."""
    _tous()
    _poser_etat(False, True)

    def panne():
        raise sqlite3.OperationalError("base indisponible")
    monkeypatch.setattr(menu_mod, "get_tournoi_connection", panne)
    r = visiteur.get("/catalogue")
    assert r.status_code == 200
    m = menu(r.text)
    assert m.hrefs("barre") == ["/catalogue", "/grille", "/rendez-vous"]
