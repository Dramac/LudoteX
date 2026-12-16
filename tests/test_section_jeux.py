"""
La section « Jeux et boîtes » (lot grand-ecran-3 ; app/section_jeux.py,
app/sections.py, app/admin_menu.py, _admin_menu.html).

Ce fichier verrouille, en rendant de vraies pages :

1. la STRUCTURE : la section est inscrite, cohérente, chaque entrée mène à
   une route GET, ses libellés sont uniques ; les sept outils du bureau sont
   les siens (seul domicile) et l'administration n'en garde que des renvois ;
2. les NIVEAUX : le visiteur garde le catalogue sans colonne ; le bénévole
   n'a que l'accueil et « Au comptoir » ; le bureau et l'administrateur ont
   en plus « Outils du bureau » et le renvoi vers l'administration ;
3. les RENVOIS : jamais page courante, jamais revendiqués, même onglet,
   dans les deux sens ;
4. la VISIBILITÉ d'une entrée bénévole qui suit le menu (carnet masqué avec
   son module), et l'entrée du bureau qui reste ;
5. le FIL et le bandeau « page d'ordinateur » des outils du bureau ;
6. les TUILES du tableau de bord : « Jeux et boîtes » en tête, les sept
   outils, la marque 💻 d'« Étiquettes » ;
7. le COÛT : la même page avec et sans cadre, mêmes ouvertures de base et
   mêmes instructions SQL ;
8. les GARDES inchangées : un bénévole reste refusé sur les outils du bureau.
"""

from __future__ import annotations

import html as html_mod
import re
import sqlite3

import pytest

from app import admin_menu, section_jeux, section_tournois, sections, services
from app.sections import Niveau
from tests.test_acces_bureau import (  # noqa: F401 — fixtures partagées
    JETON, _client, _connexion, admin, bases, bureau,
)

JEUX = section_jeux.SECTION
OUTILS = section_jeux.OUTILS_DU_BUREAU
COMPTOIR = ["sortis", "carnet_benevole", "demande"]


@pytest.fixture
def visiteur(bases):
    return _client()


@pytest.fixture
def benevole(bases):
    c = _client()
    r = c.get(f"/acces?jeton={JETON}", follow_redirects=False)
    assert r.status_code in (302, 303, 307)
    return c


def _lateral(html):
    m = re.search(r'<nav class="adm-lateral" aria-label="([^"]*)">(.*?)</nav>', html, re.S)
    return (html_mod.unescape(m.group(1)), m.group(2)) if m else None


def _liens(nav):
    return re.findall(r'<a\b[^>]*href="([^"]*)"', nav)


def _courantes(nav):
    return re.findall(r'<a\b[^>]*href="([^"]*)"[^>]*aria-current="page"', nav)


def _fil(html):
    m = re.search(r'<p class="adm-fil">(.*?)</p>', html, re.S)
    if not m:
        return None
    lien = re.search(r'href="([^"]*)"', m.group(1)).group(1)
    texte = html_mod.unescape(re.sub(r"<[^>]+>", "", m.group(1))).replace("\xa0", " ")
    return lien, texte


def _module(nom, etat):
    conn = _connexion()
    try:
        services.ecrire_parametre(conn, f"module_{nom}", etat)
    finally:
        conn.close()


def _routes_get():
    from starlette.routing import Route

    from app.main import app
    return {r.path for r in app.routes if isinstance(r, Route) and "GET" in (r.methods or set())}


# ---------------------------------------------------------------------------
# 1. Structure
# ---------------------------------------------------------------------------
def test_section_inscrite_et_coherente():
    assert [s.nom for s in sections.inscrites()] == [
        "Administration", "Jeux et boîtes", "Tournois et programme"]
    assert sections.problemes() == []
    assert JEUX.accueil.url == "/catalogue" and JEUX.niveau is Niveau.BENEVOLE


def test_chaque_entree_mene_a_une_route_get_et_libelles_uniques():
    routes = _routes_get()
    for cle, e in [("accueil", JEUX.accueil), *JEUX.entrees.items()]:
        assert e.url in routes, cle
        assert not e.externe, cle
    libelles = [JEUX.accueil.libelle] + [e.libelle for e in JEUX.entrees.values()]
    assert len(set(libelles)) == len(libelles)
    assert not any(re.search(r"\d", x) for x in libelles)      # aucun compteur


def test_groupes_et_niveaux():
    assert JEUX.groupes == [("Au comptoir", COMPTOIR),
                            ("Outils du bureau", OUTILS + ["administration"])]
    for c in COMPTOIR:
        assert JEUX.entrees[c].niveau is Niveau.BENEVOLE, c
    for c in OUTILS + ["administration"]:
        assert JEUX.entrees[c].niveau is Niveau.BUREAU, c
    assert OUTILS == ["jeux", "jeu_nouveau", "etiquettes", "rangement",
                      "carnet", "categories", "demandes"]


def test_l_administration_ne_garde_que_des_renvois():
    """Arbitrage A : les sept outils ont un seul domicile ; l'administration
    en garde des renvois identiques (libellé, icône, adresse, marque 💻,
    niveau), en tête, dans son groupe « Jeux et boîtes »."""
    assert admin_menu.GROUPES[0] == ("Jeux et boîtes", OUTILS)
    for c in OUTILS:
        a, j = admin_menu.ENTREES[c], JEUX.entrees[c]
        assert a.renvoi and not j.renvoi, c
        assert (a.libelle, a.icone, a.url, a.ordinateur, a.niveau, a.aussi) == (
            j.libelle, j.icone, j.url, j.ordinateur, j.niveau, j.aussi), c
    # … et, depuis le lot grand-ecran-4, ceux de « Tournois et programme ».
    assert [c for c, e in admin_menu.ENTREES.items() if e.renvoi] == (
        OUTILS + section_tournois.RENVOYEES)


@pytest.mark.parametrize("chemin,section,cle", [
    ("/catalogue", "Jeux et boîtes", "accueil"),
    ("/sortis", "Jeux et boîtes", "sortis"),
    ("/maintenance", "Jeux et boîtes", "carnet_benevole"),
    ("/maintenance/12/traiter", "Jeux et boîtes", "carnet_benevole"),
    ("/jeux-demandes", "Jeux et boîtes", "demande"),
    ("/jeux-demandes/preparer", "Jeux et boîtes", "demande"),
    ("/admin/jeux", "Jeux et boîtes", "jeux"),
    ("/admin/jeu/KINGDOMINO", "Jeux et boîtes", "jeux"),
    ("/admin/jeu/K/exemplaire/001/retirer", "Jeux et boîtes", "jeux"),
    ("/admin/jeu-nouveau", "Jeux et boîtes", "jeu_nouveau"),
    ("/admin/etiquettes/ephemeres/liberer", "Jeux et boîtes", "etiquettes"),
    ("/admin/etiquette/inconnu", "Jeux et boîtes", "etiquettes"),
    ("/admin/rangement/ranger", "Jeux et boîtes", "rangement"),
    ("/admin/signalements", "Jeux et boîtes", "carnet"),
    ("/admin/categories-signalement", "Jeux et boîtes", "categories"),
    ("/admin/jeux-demandes/purger", "Jeux et boîtes", "demandes"),
    ("/admin", "Administration", "accueil"),          # le renvoi ne le revendique pas
    ("/admin/evenement", "Administration", "evenement"),
])
def test_rattachement_des_pages(chemin, section, cle):
    s, c = sections.page_de(chemin)
    assert (s.nom, c) == (section, cle)
    assert section_jeux.entree_de(chemin) == (cle if section == "Jeux et boîtes" else None)


@pytest.mark.parametrize("chemin", ["/jeu/0001", "/scanner", "/catalogue-x", "/stats"])
def test_hors_de_la_section(chemin):
    assert sections.page_de(chemin) is None


# ---------------------------------------------------------------------------
# 2. Niveaux, sur de vraies pages
# ---------------------------------------------------------------------------
def test_visiteur_sans_cadre(visiteur):
    html = visiteur.get("/catalogue").text
    assert "adm-cadre" not in html and "adm-lateral" not in html and "adm-fil" not in html


def test_benevole_l_accueil_et_le_comptoir(benevole):
    nom, nav = _lateral(benevole.get("/catalogue").text)
    assert nom == "Jeux et boîtes"
    attendus = [JEUX.accueil.url] + [JEUX.entrees[c].url for c in COMPTOIR]
    assert _liens(nav) == attendus
    assert "Au comptoir" in nav and "Outils du bureau" not in nav
    assert "/admin" not in nav                        # aucune entrée du bureau
    assert _courantes(nav) == ["/catalogue"]


@pytest.mark.parametrize("niveau", ["bureau", "admin"])
def test_bureau_et_administrateur_tout_et_le_renvoi(niveau, request):
    client = request.getfixturevalue(niveau)
    nom, nav = _lateral(client.get("/catalogue").text)
    assert nom == "Jeux et boîtes"
    attendus = [JEUX.accueil.url] + [JEUX.entrees[c].url for _, cles in JEUX.groupes
                                     for c in cles]
    assert _liens(nav) == attendus
    assert _courantes(nav) == ["/catalogue"]
    assert "adm-lateral-sortie" not in nav            # pas de « Se déconnecter » ici


@pytest.mark.parametrize("chemin,cle", [
    ("/sortis", "sortis"), ("/maintenance", "carnet_benevole"),
    ("/jeux-demandes", "demande"),
])
def test_pages_du_comptoir_en_benevole(benevole, chemin, cle):
    html = benevole.get(chemin).text
    nom, nav = _lateral(html)
    assert nom == "Jeux et boîtes"
    assert _courantes(nav) == [JEUX.entrees[cle].url]
    assert _fil(html) is None                         # pas de fil au comptoir


def test_deux_nav_de_noms_distincts(benevole):
    html = benevole.get("/catalogue").text
    noms = [html_mod.unescape(n) for n in re.findall(r'<nav\b[^>]*aria-label="([^"]*)"', html)]
    # La barre du bas et le bandeau du menu (un seul affiché à la fois) portent
    # « Menu principal » ; le cadre a son nom à lui, une seule fois.
    assert noms.count("Jeux et boîtes") == 1
    assert set(noms) == {"Menu principal", "Jeux et boîtes"}


# ---------------------------------------------------------------------------
# 3. Renvois
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("niveau", ["bureau", "admin"])
def test_outil_du_bureau_dans_la_colonne_jeux(niveau, request):
    client = request.getfixturevalue(niveau)
    for c in OUTILS:
        e = JEUX.entrees[c]
        r = client.get(e.url)
        assert r.status_code == 200, e.url
        nom, nav = _lateral(r.text)
        assert nom == "Jeux et boîtes", e.url
        assert _courantes(nav) == [e.url], e.url
        # Le renvoi vers le tableau de bord : présent, jamais courant, même onglet.
        assert '<a href="/admin"><span class="menu-ico" aria-hidden="true">🔑</span>Administration</a>' in nav


@pytest.mark.parametrize("niveau", ["bureau", "admin"])
def test_les_renvois_de_l_administration(niveau, request):
    client = request.getfixturevalue(niveau)
    for chemin in ("/admin", "/admin/evenement"):
        nom, nav = _lateral(client.get(chemin).text)
        assert nom == "Administration"
        for c in OUTILS:
            e = admin_menu.ENTREES[c]
            assert f'<a href="{e.url}"><span' in nav, (chemin, e.url)   # même onglet
        assert _courantes(nav) == [chemin]


def test_renvoi_jamais_revendique_ni_courant():
    renvoi = JEUX.entrees["administration"]
    assert renvoi.renvoi and not renvoi.externe
    assert sections.entree_dans(JEUX, "/admin") is None
    for c in OUTILS:
        assert sections.entree_dans(admin_menu.SECTION, admin_menu.ENTREES[c].url) == "accueil"
        assert sections.page_de(admin_menu.ENTREES[c].url)[0] is JEUX


def test_renvoi_sans_cible_signale():
    from app.sections import EntreeSection, Section
    s = Section("Isolée", EntreeSection("Accueil", "🧪", "/isolee", niveau=Niveau.BUREAU),
                {"x": EntreeSection("Vers nulle part", "🧪", "/nulle-part", niveau=Niveau.BUREAU,
                                    renvoi=True),
                 "y": EntreeSection("Vers soi", "🧪", "/isolee/y", niveau=Niveau.BUREAU,
                                    renvoi=True)},
                [("G", ["x", "y"])])
    erreurs = sections.problemes((admin_menu.SECTION, JEUX, section_tournois.SECTION, s))
    assert erreurs == ["« Isolée » : le renvoi « x » ne mène à aucune autre section.",
                       "« Isolée » : le renvoi « y » ne mène à aucune autre section."]


def test_entree_qui_suit_le_menu_controlee():
    from app.sections import EntreeSection, Section
    s = Section("Suiveuse", EntreeSection("Accueil", "🧪", "/suiveuse", niveau=Niveau.BENEVOLE),
                {"a": EntreeSection("A", "🧪", "/suiveuse/a", niveau=Niveau.BENEVOLE,
                                    menu="inconnue"),
                 "b": EntreeSection("B", "🧪", "/suiveuse/b", niveau=Niveau.BENEVOLE,
                                    menu="carnet"),
                 "c": EntreeSection("C", "🧪", "/maintenance-bis", niveau=Niveau.BUREAU,
                                    menu="carnet")},
                [("G", ["a", "b", "c"])])
    erreurs = sections.problemes((s,))
    assert len(erreurs) == 4
    assert "« Suiveuse » : l'entrée « c » est au bureau ; elle ne suit pas le menu." in erreurs


# ---------------------------------------------------------------------------
# 4. Visibilité : l'entrée bénévole suit le menu ; celle du bureau, jamais
# ---------------------------------------------------------------------------
# « discret » : lien masqué au VISITEUR, montré au bénévole (`module_visible`) ;
# le cadre dit exactement ce que dit le menu.
@pytest.mark.parametrize("etat,montree", [
    ("tous", True), ("benevoles", True), ("discret", True), ("desactive", False),
])
def test_carnet_benevole_suit_son_module(benevole, etat, montree):
    _module("maintenance", etat)
    html = benevole.get("/catalogue").text
    _, nav = _lateral(html)
    assert ('href="/maintenance"' in nav) is montree
    # Le menu et le cadre disent la même chose.
    menu_large = html.split('class="menu-large"')[1].split("</nav>")[0]
    assert ('href="/maintenance"' in menu_large) is montree


@pytest.mark.parametrize("niveau", ["bureau", "admin"])
def test_carnet_du_bureau_reste_module_desactive(niveau, request):
    client = request.getfixturevalue(niveau)
    _module("maintenance", "desactive")
    _, nav = _lateral(client.get("/catalogue").text)
    assert 'href="/maintenance"' not in nav                    # page bénévole : masquée
    assert 'href="/admin/signalements"' in nav                 # outil du bureau : toujours
    assert 'href="/admin/categories-signalement"' in nav


def test_entrees_sans_module_toujours_montrees(benevole):
    for nom in ("stats", "maintenance", "tournois", "programme"):
        _module(nom, "desactive")
    _, nav = _lateral(benevole.get("/catalogue").text)
    assert 'href="/sortis"' in nav and 'href="/jeux-demandes"' in nav


# ---------------------------------------------------------------------------
# 5. Fil et bandeau « page d'ordinateur »
# ---------------------------------------------------------------------------
def test_fil_des_outils_du_bureau(bureau):
    for c in OUTILS:
        html = bureau.get(JEUX.entrees[c].url).text
        assert _fil(html) == ("/admin", "← Administration·Jeux et boîtes"), c


def test_pas_de_fil_sur_le_catalogue(bureau, benevole):
    for client in (bureau, benevole):
        assert _fil(client.get("/catalogue").text) is None


def test_bandeau_d_ordinateur_sur_les_etiquettes_seulement(bureau):
    for c in OUTILS:
        html = bureau.get(JEUX.entrees[c].url).text
        main = html.split("<main")[1].split("</main>")[0]
        assert ("adm-ordinateur" in main) is (c == "etiquettes"), c


def test_titres_lus_dans_la_section(bureau):
    for c, chemin in (("jeux", "/admin/jeux"), ("etiquettes", "/admin/etiquettes"),
                      ("jeu_nouveau", "/admin/jeu-nouveau"),
                      ("categories", "/admin/categories-signalement")):
        html = bureau.get(chemin).text
        assert f"<h1>{JEUX.entrees[c].libelle}</h1>" in html, c


# ---------------------------------------------------------------------------
# 6. Tuiles du tableau de bord
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("niveau", ["bureau", "admin"])
def test_tuiles_jeux_et_boites_en_tete(niveau, request):
    html = request.getfixturevalue(niveau).get("/admin").text
    tuiles = html.split('class="carte adm-tuiles-accueil"')[1].split("</section>")[0]
    titres = re.findall(r'<p class="menu-groupe-titre"[^>]*>([^<]*)</p>', tuiles)
    assert html_mod.unescape(titres[0]) == "Jeux et boîtes"
    premier = tuiles.split('<div class="menu-groupe">')[1]
    assert _liens(premier) == [JEUX.entrees[c].url for c in OUTILS]
    assert premier.count("(conseillé sur ordinateur)") == 1
    assert re.search(r'href="/admin/etiquettes">.*?Étiquettes<span class="tuile-pc">', premier)
    assert "aria-current" not in tuiles


# ---------------------------------------------------------------------------
# 7. Coût : aucune lecture de plus
# ---------------------------------------------------------------------------
def _compter(monkeypatch, client, chemin):
    client.get(chemin)
    compte = {"ouvertures": 0, "instructions": 0}
    vraie = sqlite3.connect

    def espion(*a, **k):
        compte["ouvertures"] += 1
        conn = vraie(*a, **k)
        conn.set_trace_callback(
            lambda _: compte.__setitem__("instructions", compte["instructions"] + 1))
        return conn
    with monkeypatch.context() as m:
        m.setattr(sqlite3, "connect", espion)
        assert client.get(chemin).status_code == 200
    return compte


@pytest.mark.parametrize("niveau,chemin", [
    ("visiteur", "/catalogue"), ("benevole", "/catalogue"), ("benevole", "/sortis"),
    ("benevole", "/maintenance"), ("bureau", "/catalogue"), ("bureau", "/admin"),
    ("bureau", "/admin/jeux"), ("admin", "/admin/etiquettes"),
])
def test_le_cadre_ne_coute_aucune_lecture(niveau, chemin, request, monkeypatch):
    client = request.getfixturevalue(niveau)
    avec = _compter(monkeypatch, client, chemin)
    with monkeypatch.context() as m:
        m.setattr(sections, "cadre", lambda request, formation_url=None: None)
        sans = _compter(monkeypatch, client, chemin)
    assert avec == sans


def test_le_filtre_des_modules_ne_relit_rien(benevole, monkeypatch):
    """Le carnet bénévole suit le menu : `module_visible` n'est pas rappelé
    par le cadre (le menu l'a déjà lu, une fois par module)."""
    from app import modules
    appels = []
    vraie = modules.module_visible
    monkeypatch.setattr(modules, "module_visible",
                        lambda request, nom: appels.append(nom) or vraie(request, nom))
    benevole.get("/catalogue")
    assert appels.count("maintenance") == 1


# ---------------------------------------------------------------------------
# 8. Gardes inchangées
# ---------------------------------------------------------------------------
def test_benevole_refuse_sur_les_outils_du_bureau(benevole):
    for c in OUTILS:
        r = benevole.get(JEUX.entrees[c].url, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/admin"), c


def test_visiteur_refuse_sur_les_pages_du_comptoir(visiteur):
    for c in COMPTOIR:
        r = visiteur.get(JEUX.entrees[c].url, follow_redirects=False)
        assert r.status_code in (403, 404), c
        assert "adm-lateral" not in r.text
