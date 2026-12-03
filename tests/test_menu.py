"""
Menu de navigation — barre du bas, « Plus » en tuiles, menu large groupé
(série menu, lot 1 ; app/menu.py, app/templates/_menu.html).

Ce que ce fichier verrouille :

1. la STRUCTURE d'app/menu.py : chaque entrée a un groupe connu, les entrées
   de la barre existent dans les groupes de leur public, « À propos » n'y est
   plus ;
2. la VISIBILITÉ, par public et par état de module, dans les QUATRE rendus
   (barre, « Plus », menu large, carte du tableau de bord admin) ;
3. la BARRE : quatre cases au plus, entrées attendues, aucun doublon dans
   « Plus », case retirée sans remplaçant ;
4. la PAGE COURANTE : `aria-current="page"` sur la bonne entrée, une seule
   par rendu ;
5. un GROUPE VIDE n'apparaît pas, intitulé compris ;
6. « À propos » au pied de page seulement, et seul lien de ce pied de page,
   qui ne répète pas le menu ; « Tombola » publique au menu visiteur ;
7. les LECTURES de visibilité bornées : une par module distinct et par
   requête, quel que soit le nombre de rendus.
"""

import re

import pytest

from app import menu as menu_mod
from app import modules, services
from tests.outils_menu import menu
from tests.test_tombola import (  # noqa: F401 — fixtures partagées
    _conn, admin, bases, benevole, visiteur,
)


def _etat(nom, etat):
    conn = _conn()
    try:
        modules.ecrire_etat_module(conn, nom, etat)
    finally:
        conn.close()


def _tous():
    """Tous les modules visibles par tous (le carnet : bénévoles, seul permis)."""
    for nom in modules.MODULES:
        _etat(nom, "benevoles" if modules.MODULES[nom].get("jamais_public") else "tous")


def _pied(html):
    return html.split('<footer class="pied">')[1].split("</footer>")[0]


def _liens_pied(html):
    return re.findall(r'<a\s[^>]*href="([^"]*)"', _pied(html))


# ---------------------------------------------------------------------------
# 1. Structure
# ---------------------------------------------------------------------------
def test_chaque_entree_des_groupes_existe_et_sert():
    utilisees = set()
    for public, groupes in menu_mod.GROUPES.items():
        cles = [c for _, entrees in groupes for c in entrees]
        assert len(cles) == len(set(cles)), public          # pas de doublon
        assert all(titre for titre, _ in groupes)
        for cle in cles:
            assert cle in menu_mod.ENTREES, cle
        utilisees.update(cles)
    assert utilisees == set(menu_mod.ENTREES)


def test_les_entrees_de_la_barre_sont_dans_les_groupes_de_leur_public():
    assert set(menu_mod.BARRE) == set(menu_mod.GROUPES)
    for public, cles in menu_mod.BARRE.items():
        groupees = {c for _, entrees in menu_mod.GROUPES[public] for c in entrees}
        assert len(cles) <= 3                    # la quatrième case est « Plus »
        assert set(cles) <= groupees, public


def test_les_conditions_nomment_des_modules_connus():
    speciales = {"admin", "annonce"}
    for cle, e in menu_mod.ENTREES.items():
        noms = e.condition if isinstance(e.condition, tuple) else (e.condition,)
        for nom in noms:
            assert nom is None or nom in modules.MODULES or nom in speciales, cle


def test_a_propos_n_est_plus_une_entree():
    assert all(e.url != "/apropos" for e in menu_mod.ENTREES.values())


# ---------------------------------------------------------------------------
# 2. Visibilité, par public et par état, dans les quatre rendus
# ---------------------------------------------------------------------------
# (module, adresse vue par le visiteur, adresse vue par le bénévole)
CAS = [
    ("stats", "/stats", "/stats"),
    ("tournois", "/tournois", "/tournois"),
    ("tournois", "/palmares", "/palmares"),
    ("programme", "/programme", "/programme"),
    ("planning", "/planning", "/planning"),
    ("live", "/live", "/live"),
    ("rendez_vous", "/rendez-vous", "/rendez-vous"),
    ("tombola", "/tombola", "/tombola/gestion"),
    ("maintenance", None, "/maintenance"),
]


def _visible_attendue(etat, public):
    if etat == "desactive":
        return False
    if etat in ("benevoles", "discret"):
        return public != "visiteur"
    return True


@pytest.mark.parametrize("etat", modules.ETATS_VALIDES)
@pytest.mark.parametrize("module,url_v,url_b", CAS, ids=[f"{c[0]}{c[1] or ''}" for c in CAS])
def test_entree_selon_etat_dans_les_quatre_rendus(visiteur, benevole, admin,
                                                    module, url_v, url_b, etat):
    if etat not in modules.etats_valides_module(module):
        pytest.skip("état refusé pour ce module")
    _tous()
    _etat(module, etat)
    mv = menu(visiteur.get("/catalogue").text)
    mb = menu(benevole.get("/catalogue").text)
    ma = menu(admin.get("/admin").text)
    attendu_v = _visible_attendue(etat, "visiteur") and url_v is not None
    attendu_b = _visible_attendue(etat, "benevole")
    if url_v:
        assert (url_v in mv.mobile()) is attendu_v
        assert (url_v in mv.hrefs("large")) is attendu_v
    for m in (mb, ma):
        assert (url_b in m.mobile()) is attendu_b
        assert (url_b in m.hrefs("large")) is attendu_b
    assert (url_b in ma.hrefs("carte")) is attendu_b
    # Le visiteur ne voit jamais d'entrée réservée au bénévole.
    assert "/tombola/gestion" not in mv.mobile() + mv.hrefs("large")
    assert "/maintenance" not in mv.mobile() + mv.hrefs("large")


@pytest.mark.parametrize("programme,tournois,attendu_v,attendu_b", [
    ("tous", "tous", True, True),
    ("desactive", "tous", True, True),
    ("tous", "desactive", True, True),
    ("discret", "desactive", False, True),
    ("desactive", "discret", False, True),
    ("benevoles", "benevoles", False, True),
    ("desactive", "desactive", False, False),
])
def test_grille_par_lieu_suit_ses_deux_modules(visiteur, benevole, programme, tournois,
                                               attendu_v, attendu_b):
    _tous()
    _etat("programme", programme)
    _etat("tournois", tournois)
    mv = menu(visiteur.get("/catalogue").text)
    mb = menu(benevole.get("/catalogue").text)
    assert ("/grille" in mv.mobile()) is attendu_v
    assert ("/grille" in mv.hrefs("large")) is attendu_v
    assert ("/grille" in mb.mobile()) is attendu_b
    assert ("/grille" in mb.hrefs("large")) is attendu_b


def test_entrees_toujours_presentes(visiteur, benevole):
    mv = menu(visiteur.get("/catalogue").text)
    mb = menu(benevole.get("/catalogue").text)
    for url in ("/catalogue", "/aide"):
        assert url in mv.mobile() and url in mv.hrefs("large")
    for url in ("/catalogue", "/scanner", "/sortis", "/aide"):
        assert url in mb.mobile() and url in mb.hrefs("large")
    assert "/scanner" not in mv.mobile() + mv.hrefs("large")


def test_libelle_ecran_de_salle(visiteur):
    _tous()
    m = menu(visiteur.get("/catalogue").text)
    assert "Écran de salle" in m.textes("plus")
    assert "Écran de salle" in m.textes("large")


def test_annonce_en_salle_selon_l_interrupteur(benevole, visiteur):
    _tous()
    assert "/live/annonce" not in menu(benevole.get("/catalogue").text).hrefs("large")
    conn = _conn()
    try:
        services.ecrire_annonce_benevoles(conn, True)
    finally:
        conn.close()
    mb = menu(benevole.get("/catalogue").text)
    assert "/live/annonce" in mb.hrefs("plus") and "/live/annonce" in mb.hrefs("large")
    assert "/live/annonce" not in menu(visiteur.get("/catalogue").text).hrefs("large")
    _etat("live", "desactive")
    assert "/live/annonce" not in menu(benevole.get("/catalogue").text).hrefs("large")


# ---------------------------------------------------------------------------
# 3. La barre
# ---------------------------------------------------------------------------
def test_barre_visiteur_et_benevole(visiteur, benevole):
    _tous()
    mv = menu(visiteur.get("/catalogue").text)
    mb = menu(benevole.get("/catalogue").text)
    assert mv.hrefs("barre") == ["/catalogue", "/programme", "/grille"]
    assert mb.hrefs("barre") == ["/scanner", "/catalogue", "/programme"]
    for m in (mv, mb):
        assert m.summary is not None
        assert m.summary["texte"] == "PlusFermer"      # l'un ou l'autre, en CSS
        # Aucune entrée de la barre n'est répétée dans « Plus ».
        assert not set(m.hrefs("barre")) & set(m.hrefs("plus"))
        # Ensemble, barre et « Plus » montrent tout le menu large.
        assert sorted(m.mobile()) == sorted(m.hrefs("large"))


def test_une_case_masquee_disparait_sans_remplacant(visiteur, benevole):
    _tous()
    _etat("programme", "desactive")
    assert menu(visiteur.get("/catalogue").text).hrefs("barre") == ["/catalogue", "/grille"]
    assert menu(benevole.get("/catalogue").text).hrefs("barre") == ["/scanner", "/catalogue"]


def test_aucun_bouton_dans_le_menu(benevole):
    """Le script anti double-appui désactive les `type=submit` : le menu n'en a pas."""
    html = benevole.get("/catalogue").text
    nav = html[html.index('<nav class="barre"'):html.index("<main")]
    assert "<button" not in nav and "<form" not in nav


def test_barre_absente_de_l_ecran_de_salle(visiteur):
    _tous()
    assert 'class="barre"' not in visiteur.get("/live").text


# ---------------------------------------------------------------------------
# 4. Page courante
# ---------------------------------------------------------------------------
def test_page_courante_marquee_une_fois_par_rendu(benevole, visiteur):
    _tous()
    mv = menu(visiteur.get("/catalogue").text)
    assert mv.courants("barre") == ["/catalogue"]
    assert mv.courants("plus") == []
    assert mv.courants("large") == ["/catalogue"]
    assert "plus-courant" not in mv.summary["classes"]
    # Page dans « Plus » : la tuile porte l'attribut, la case « Plus » un repère.
    mb = menu(benevole.get("/stats").text)
    assert mb.courants("barre") == []
    assert mb.courants("plus") == ["/stats"]
    assert mb.courants("large") == ["/stats"]
    assert "plus-courant" in mb.summary["classes"]


def test_page_courante_du_tableau_de_bord(admin):
    m = menu(admin.get("/admin").text)
    for rendu in ("plus", "large", "carte"):
        assert m.courants(rendu) == ["/admin"]


def test_page_hors_menu_rien_n_est_marque(visiteur):
    m = menu(visiteur.get("/").text)
    assert m.courants("barre") + m.courants("plus") + m.courants("large") == []


@pytest.mark.parametrize("chemin,attendu", [
    ("/catalogue", "catalogue"),
    ("/tournois", "tournois"),
    ("/tournoi/12", "tournois"),          # une fiche de tournoi
    ("/tournoi/12/gagnant", "tournois"),
    ("/tournoisx", None),                 # un préfixe ne suffit pas
    ("/live", "live"),
    ("/live/annonce", "annonce"),         # le plus long début l'emporte
    ("/tombola/gestion", "tombola_gestion"),
    ("/planning/grille", "planning"),
    ("/admin/aide", "admin"),
    ("/aide/scanner", "aide"),
    ("/jeu/001", None),                   # fiche d'un jeu : ni scanner ni catalogue
    ("/", None),
])
def test_regle_de_la_page_courante(chemin, attendu):
    toutes = [(c, e) for c, e in menu_mod.ENTREES.items()
              if c not in ("tombola", "planning_public")]
    assert menu_mod._page_courante(chemin, toutes) == attendu


# ---------------------------------------------------------------------------
# 5. Groupe vide
# ---------------------------------------------------------------------------
def test_groupe_vide_absent_intitule_compris(visiteur, benevole):
    _tous()
    for nom in ("programme", "tournois", "live", "tombola"):
        _etat(nom, "desactive")
    mv = menu(visiteur.get("/catalogue").text)
    assert "L'événement" not in mv.groupes["plus"] + mv.groupes["large"]
    assert "L&#39;événement" not in visiteur.get("/catalogue").text.split("<main")[0]
    _etat("planning", "desactive")
    _etat("stats", "desactive")
    mb = menu(benevole.get("/catalogue").text)
    assert "L'équipe" not in mb.groupes["plus"] + mb.groupes["large"]
    assert "Au comptoir" in mb.groupes["large"]


def test_groupe_de_la_barre_seule_absent_de_plus(visiteur):
    """« Les jeux » du visiteur ne contient que Catalogue, déjà dans la barre."""
    m = menu(visiteur.get("/catalogue").text)
    assert "Les jeux" not in m.groupes["plus"]
    assert "Les jeux" in m.groupes["large"]


# ---------------------------------------------------------------------------
# 6. À propos et Tombola
# ---------------------------------------------------------------------------
def test_a_propos_au_pied_de_page_seulement(visiteur, benevole, admin):
    for client, page in ((visiteur, "/catalogue"), (benevole, "/catalogue"), (admin, "/admin")):
        html = client.get(page).text
        m = menu(html)
        for rendu in ("barre", "plus", "large", "carte"):
            assert "/apropos" not in m.hrefs(rendu)
        assert 'href="/apropos"' in _pied(html)
    _etat("apropos", "desactive")
    assert 'href="/apropos"' not in _pied(visiteur.get("/catalogue").text)


@pytest.mark.parametrize("etat,visiteur_,benevole_,admin_", [
    ("tous", True, True, True),
    ("benevoles", False, True, True),
    ("discret", False, True, True),
    ("desactive", False, False, False),
])
def test_liens_du_pied_liste_fermee(visiteur, benevole, admin, etat,
                                    visiteur_, benevole_, admin_):
    """Tous les modules ouverts : le pied ne porte pourtant qu'« À propos »."""
    _tous()
    _etat("apropos", etat)
    for client, page, visible in ((visiteur, "/catalogue", visiteur_),
                                  (benevole, "/catalogue", benevole_),
                                  (admin, "/admin", admin_)):
        html = client.get(page).text
        assert _liens_pied(html) == (["/apropos"] if visible else [])
        assert "Licence GPLv3" in _pied(html)
        assert 'class="pied-version"' in _pied(html)


@pytest.mark.parametrize("etat,attendu", [
    ("tous", True), ("benevoles", False), ("discret", False), ("desactive", False),
])
def test_tombola_publique_au_menu_visiteur(visiteur, etat, attendu):
    _etat("tombola", etat)
    m = menu(visiteur.get("/catalogue").text)
    assert ("/tombola" in m.hrefs("plus")) is attendu
    assert ("/tombola" in m.hrefs("large")) is attendu


def test_tombola_publique_rangee_dans_l_evenement(visiteur):
    _etat("tombola", "tous")
    html = visiteur.get("/catalogue").text
    large = html[html.index('<nav class="menu-large"'):]
    evenement = large[large.index("L&#39;événement"):large.index("Infos")]
    assert 'href="/tombola"' in evenement


# ---------------------------------------------------------------------------
# 7. Lectures de visibilité bornées
# ---------------------------------------------------------------------------
def test_une_lecture_par_module_et_par_requete(admin, monkeypatch):
    """
    Le tableau de bord rend le menu TROIS fois (barre, large, carte) : les
    visibilités ne sont lues qu'une fois par module distinct.
    """
    _tous()
    vrai = modules.module_visible
    appels = []

    def compte(request, nom):
        appels.append(nom)
        return vrai(request, nom)

    monkeypatch.setattr(modules, "module_visible", compte)
    ann = []
    vraie_annonce = services.annonce_benevoles_ouverte
    monkeypatch.setattr(services, "annonce_benevoles_ouverte",
                        lambda: ann.append(1) or vraie_annonce())
    assert admin.get("/admin").status_code == 200
    menu_appels = [n for n in appels]
    assert len(menu_appels) == len(set(menu_appels))
    distincts = set()
    for e in menu_mod.ENTREES.values():
        c = e.condition
        distincts.update(c if isinstance(c, tuple) else
                         (() if c in (None, "admin") else ("live",) if c == "annonce" else (c,)))
    assert len(menu_appels) <= len(distincts)
    assert len(ann) <= 1
