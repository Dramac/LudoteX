"""
Menu de navigation — barre du bas, « Plus » en tuiles, menu large groupé
(série menu, lot 1 ; app/menu.py, app/templates/_menu.html).

Ce que ce fichier verrouille :

1. la STRUCTURE d'app/menu.py : chaque entrée a un groupe connu, les entrées
   de la barre existent dans les groupes de leur public, « À propos » n'y est
   plus ;
2. la VISIBILITÉ, par public et par état de module, dans les TROIS rendus
   (barre, « Plus », menu large ; la carte « Aller aux modules » du tableau
   de bord admin a disparu au lot admin-1) ;
3. la BARRE : quatre cases au plus, entrées attendues, aucun doublon dans
   « Plus », case retirée sans remplaçant — sauf « Nos rendez-vous » pour le
   visiteur (lot agenda-3, `tests/test_menu_a_venir.py`) ;
4. la PAGE COURANTE : `aria-current="page"` sur la bonne entrée, une seule
   par rendu ;
5. un GROUPE VIDE n'apparaît pas, intitulé compris ;
6. « À propos » au pied de page seulement, et seul lien de ce pied de page,
   qui ne répète pas le menu ; « Tombola » publique au menu visiteur ;
   le BANDEAU sur ordinateur : entrées à plat par public, le reste dans son
   « Plus », aucun intitulé de groupe hors de ce « Plus » ;
7. les LECTURES de visibilité bornées : une par module distinct et par
   requête, quel que soit le nombre de rendus.
"""

import re

import pytest

from app import menu as menu_mod
from app import modules, services
from tests.outils_menu import menu, rendez_vous_annonce, seance_a_venir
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
    speciales = {"admin", "annonce", "programme_a_venir", "grille_a_venir",
                 "rendez_vous_a_venir"}
    assert set(menu_mod.CONDITIONS_SPECIALES) == speciales
    for cle, e in menu_mod.ENTREES.items():
        noms = e.condition if isinstance(e.condition, tuple) else (e.condition,)
        for nom in noms:
            assert nom is None or nom in modules.MODULES or nom in speciales, cle
    # Les modules qu'une condition spéciale consulte existent.
    for nom, consultes in menu_mod.CONDITIONS_SPECIALES.items():
        assert set(consultes) <= set(modules.MODULES), nom


def test_un_seul_remplacant_dans_la_barre():
    """L'exception à « sans remplaçant » (lot agenda-3) est unique : le
    visiteur, et « Nos rendez-vous », hors de sa propre barre."""
    assert menu_mod.REMPLACANT == {"visiteur": "rendez_vous"}
    assert menu_mod.CASES_BARRE == 3
    for public, cle in menu_mod.REMPLACANT.items():
        groupees = {c for _, entrees in menu_mod.GROUPES[public] for c in entrees}
        assert cle in groupees and cle not in menu_mod.BARRE[public]


def test_a_propos_n_est_plus_une_entree():
    assert all(e.url != "/apropos" for e in menu_mod.ENTREES.values())


# ---------------------------------------------------------------------------
# 2. Visibilité, par public et par état, dans les trois rendus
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
def test_entree_selon_etat_dans_les_trois_rendus(visiteur, benevole, admin,
                                                    module, url_v, url_b, etat):
    if etat not in modules.etats_valides_module(module):
        pytest.skip("état refusé pour ce module")
    _tous()
    # « Programme » et « Nos rendez-vous » ne s'offrent au visiteur que s'il y
    # a quelque chose à venir (lot agenda-3) : ce test regarde la visibilité.
    seance_a_venir()
    rendez_vous_annonce()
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
    seance_a_venir()        # une animation et un tournoi à venir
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
    seance_a_venir()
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


def test_une_case_masquee_disparait_seuls_les_rendez_vous_remplacent(visiteur, benevole):
    """Règle du lot menu-1, et sa seule exception (lot agenda-3, décision de
    Simon du 2026-12-15) : sans rendez-vous annoncé, rien ne remplace la case ;
    avec, « Nos rendez-vous » la prend chez le visiteur, après les autres."""
    _tous()
    seance_a_venir()
    _etat("programme", "desactive")
    assert menu(visiteur.get("/catalogue").text).hrefs("barre") == ["/catalogue", "/grille"]
    assert menu(benevole.get("/catalogue").text).hrefs("barre") == ["/scanner", "/catalogue"]
    rendez_vous_annonce()
    assert menu(visiteur.get("/catalogue").text).hrefs("barre") == [
        "/catalogue", "/grille", "/rendez-vous"]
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
    for rendu in ("plus", "large"):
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
    assert "Infos" in mb.groupes["large"]
    # Tout « Au comptoir » est à plat dans le bandeau : le groupe n'est pas
    # dans son « Plus ».
    assert "Au comptoir" not in mb.groupes["large"]


def test_groupe_de_la_barre_seule_absent_de_plus(visiteur):
    """« Les jeux » du visiteur ne contient que Catalogue, déjà dans la barre
    et à plat dans le bandeau : il n'est dans aucun des deux « Plus »."""
    m = menu(visiteur.get("/catalogue").text)
    assert "Les jeux" not in m.groupes["plus"]
    assert "Les jeux" not in m.groupes["large"]


# ---------------------------------------------------------------------------
# 6. À propos et Tombola
# ---------------------------------------------------------------------------
def test_a_propos_au_pied_de_page_seulement(visiteur, benevole, admin):
    for client, page in ((visiteur, "/catalogue"), (benevole, "/catalogue"), (admin, "/admin")):
        html = client.get(page).text
        m = menu(html)
        for rendu in ("barre", "plus", "large"):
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


def test_tombola_publique_a_plat_dans_le_bandeau(visiteur):
    _etat("tombola", "tous")
    assert "/tombola" in menu(visiteur.get("/catalogue").text).a_plat()


# ---------------------------------------------------------------------------
# 6 bis. Le bandeau sur ordinateur : entrées à plat et « Plus » déroulant
# ---------------------------------------------------------------------------
def test_bandeau_a_plat_selon_le_public(visiteur, benevole, admin):
    _tous()
    seance_a_venir()
    services_annonce(True)
    assert menu(visiteur.get("/catalogue").text).a_plat() == [
        "/catalogue", "/programme", "/tournois", "/tombola"]
    assert menu(benevole.get("/catalogue").text).a_plat() == [
        "/scanner", "/catalogue", "/sortis", "/maintenance", "/tournois", "/live/annonce"]
    # « Administration » à plat pour le bureau connecté seulement.
    assert menu(admin.get("/catalogue").text).a_plat()[-1] == "/admin"


def test_bandeau_entree_masquee_sans_remplacant(visiteur, benevole):
    _tous()
    seance_a_venir()
    _etat("tombola", "desactive")
    _etat("tournois", "desactive")
    assert menu(visiteur.get("/catalogue").text).a_plat() == ["/catalogue", "/programme"]
    assert menu(benevole.get("/catalogue").text).a_plat() == [
        "/scanner", "/catalogue", "/sortis", "/maintenance"]


def test_plus_du_bandeau_range_tout_le_reste(visiteur, benevole):
    _tous()
    for client in (visiteur, benevole):
        m = menu(client.get("/catalogue").text)
        replies = [l["href"] for l in m.liens["large"] if l["replie"]]
        assert replies and not set(replies) & set(m.a_plat())
        # Bandeau et « Plus » du bandeau montrent ce que montre le téléphone.
        assert sorted(m.a_plat() + replies) == sorted(m.mobile())
        assert m.summary_large is not None and m.summary_large["texte"] == "Plus"


def test_aucun_intitule_de_groupe_hors_du_plus_du_bandeau(benevole):
    """Les intitulés (« Au comptoir »…) se lisaient comme des liens : dans le
    bandeau, ils ne vivent plus qu'au-dessus des tuiles de son « Plus »."""
    _tous()
    html = benevole.get("/catalogue").text
    large = html[html.index('<nav class="menu-large"'):]
    large = large[:large.index("</nav>")]
    avant_plus = large[:large.index('class="plus-large-panneau"')]
    assert "menu-groupe-titre" not in avant_plus
    assert "menu-groupe-titre" in large


def test_page_courante_dans_le_plus_du_bandeau(benevole):
    _tous()
    m = menu(benevole.get("/stats").text)
    assert m.courants("large") == ["/stats"]
    assert "/stats" not in m.a_plat()
    assert "plus-courant" in m.summary_large["classes"]
    m = menu(benevole.get("/scanner").text)
    assert "plus-courant" not in m.summary_large["classes"]


def services_annonce(ouverte):
    conn = _conn()
    try:
        services.ecrire_annonce_benevoles(conn, ouverte)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 7. Lectures de visibilité bornées
# ---------------------------------------------------------------------------
def test_une_lecture_par_module_et_par_requete(admin, monkeypatch):
    """
    Le tableau de bord rend le menu deux fois (barre, large) : les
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
        distincts.update(c if isinstance(c, tuple) else () if c is None else
                         menu_mod.CONDITIONS_SPECIALES.get(c, (c,)))
    assert len(menu_appels) <= len(distincts)
    assert len(ann) <= 1
