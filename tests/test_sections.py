"""
Le cadre de section (lot grand-ecran-2 ; app/sections.py, _admin_menu.html,
base.html).

Le niveau bénévole se prouve ici avec une SECTION D'ESSAI, inscrite par une
fixture (`monkeypatch` sur `sections.inscrites`) à côté des sections réelles
et retirée après chaque test ; son accueil est l'aide (`/aide`), le catalogue
étant depuis le lot grand-ecran-3 l'accueil de « Jeux et boîtes »
(`tests/test_section_jeux.py`). Ce fichier verrouille :

1. les niveaux : visiteur sans cadre ; bénévole, bureau et administrateur
   voient chacun leurs entrées, un groupe vide est omis ;
2. le coût : une page hors de toute section ne lit pas le jeton ; une page
   d'une section bénévole le lit au plus une fois, et pas du tout si le menu
   l'a déjà lu ; le cadre n'ajoute aucune ouverture de base ni instruction
   SQL (comparé à la même page sans cadre) ;
3. une page, une section : `sections.problemes()` est vide pour le registre
   réel, et signale deux sections qui revendiquent le même début d'adresse ;
4. les paramètres obligatoires : nom de section, niveau administrateur par
   défaut.
"""

from __future__ import annotations

import html as html_mod
import re
import sqlite3
from types import SimpleNamespace

import pytest

from app import admin_menu, auth, section_jeux, section_tournois, sections
from app.sections import EntreeSection, Niveau, Section
from tests.test_acces_bureau import (  # noqa: F401 — fixtures partagées
    JETON, _client, admin, bases, bureau,
)


@pytest.fixture
def visiteur(bases):
    return _client()


@pytest.fixture
def benevole(bases):
    c = _client()
    r = c.get(f"/acces?jeton={JETON}", follow_redirects=False)
    assert r.status_code in (302, 303, 307)
    return c


# Section d'essai : son accueil est l'aide (une page publique rendue par
# base.html, hors de toute section réelle), ses entrées mènent à des adresses
# qui n'existent pas : le cadre n'en lit que le libellé et l'adresse.
ESSAI_ACCUEIL = "/aide"
ESSAI = Section(
    "Section d'essai",
    EntreeSection("Accueil d'essai", "🧪", ESSAI_ACCUEIL, niveau=Niveau.BENEVOLE),
    {
        "pour_benevole": EntreeSection("Entrée bénévole", "🅰", "/essai/benevole",
                                       niveau=Niveau.BENEVOLE),
        "pour_bureau": EntreeSection("Entrée bureau", "🅱", "/essai/bureau",
                                     niveau=Niveau.BUREAU),
        "pour_admin": EntreeSection("Entrée administrateur", "🅲", "/essai/admin"),
    },
    [("Groupe bénévole", ["pour_benevole"]),
     ("Groupe bureau", ["pour_bureau"]),
     ("Groupe administrateur", ["pour_admin"])],
)


@pytest.fixture
def essai(monkeypatch):
    """Inscrit la section d'essai à côté des sections réelles, le temps d'un test."""
    reelles = sections.inscrites()
    monkeypatch.setattr(sections, "inscrites", lambda: (*reelles, ESSAI))
    return ESSAI


def _lateral(html):
    m = re.search(r'<nav class="adm-lateral" aria-label="([^"]*)">(.*?)</nav>', html, re.S)
    return (html_mod.unescape(m.group(1)), m.group(2)) if m else None


# ---------------------------------------------------------------------------
# 1. Niveaux
# ---------------------------------------------------------------------------
def test_visiteur_aucun_cadre(essai, visiteur):
    html = visiteur.get(ESSAI_ACCUEIL).text
    assert _lateral(html) is None
    assert "adm-cadre" not in html


@pytest.mark.parametrize("niveau,attendues", [
    ("benevole", {"pour_benevole"}),
    ("bureau", {"pour_benevole", "pour_bureau"}),
    ("admin", {"pour_benevole", "pour_bureau", "pour_admin"}),
])
def test_chaque_niveau_ses_entrees(essai, niveau, attendues, request):
    client = request.getfixturevalue(niveau)
    html = client.get(ESSAI_ACCUEIL).text
    nom, lateral = _lateral(html)
    assert nom == "Section d'essai"
    assert f'href="{ESSAI_ACCUEIL}" aria-current="page"' in lateral    # l'accueil, page courante
    for cle, e in ESSAI.entrees.items():
        assert (f'href="{e.url}"' in lateral) == (cle in attendues), cle
    # Un groupe sans entrée pour ce niveau est omis, titre compris.
    for titre, cles in ESSAI.groupes:
        assert (titre in lateral) == (cles[0] in attendues), titre
    # Ni fil ni sortie : la section d'essai ne les déclare pas.
    assert "adm-fil" not in html
    assert "adm-lateral-sortie" not in lateral


def test_la_section_d_essai_ne_touche_pas_l_administration(essai, admin):
    nom, lateral = _lateral(admin.get("/admin/evenement").text)
    assert nom == "Administration"
    assert "/essai/" not in lateral


# ---------------------------------------------------------------------------
# 2. Coût
# ---------------------------------------------------------------------------
@pytest.fixture
def lectures_du_jeton(monkeypatch):
    """Compte les appels à `auth.acces_valide`, seule lecture du jeton."""
    compte = {"n": 0}
    vraie = auth.acces_valide

    def espion(request):
        compte["n"] += 1
        return vraie(request)
    monkeypatch.setattr(auth, "acces_valide", espion)
    return compte


def _requete(chemin, **etat):
    """Une requête minimale : chemin, aucun cookie, état vide."""
    return SimpleNamespace(url=SimpleNamespace(path=chemin), cookies={},
                           state=SimpleNamespace(**etat))


def test_hors_section_aucune_lecture_du_jeton(essai, bases, lectures_du_jeton):
    assert sections.page_de("/apropos") is None
    assert sections.cadre(_requete("/apropos")) is None
    assert lectures_du_jeton["n"] == 0


def test_section_sans_entree_benevole_aucune_lecture_du_jeton(essai, bases, lectures_du_jeton):
    # `/admin/evenement` : l'administration, sans entrée bénévole (`/admin/jeux`
    # relève de « Jeux et boîtes », section bénévole, depuis le lot grand-ecran-3).
    assert sections.cadre(_requete("/admin/evenement")) is None
    assert lectures_du_jeton["n"] == 0


def test_section_benevole_une_lecture_au_plus(essai, bases, lectures_du_jeton):
    requete = _requete(ESSAI_ACCUEIL)
    sections.cadre(requete)
    sections.cadre(requete)          # mémorisé : pas de seconde lecture
    assert sections.niveau_visiteur(requete, Niveau.BENEVOLE) is None
    assert lectures_du_jeton["n"] == 1


def test_section_benevole_reutilise_le_menu(essai, bases, lectures_du_jeton):
    """Le menu a déjà lu le jeton (`menu_navigation`, plus haut dans base.html) :
    le cadre réutilise son public, sans relire."""
    menu = SimpleNamespace(public="benevole")
    c = sections.cadre(_requete(ESSAI_ACCUEIL, _menu_navigation=menu))
    assert c is not None and c.section is ESSAI
    assert [cle for _, ee in c.groupes for cle, _ in ee] == ["pour_benevole"]
    assert lectures_du_jeton["n"] == 0


@pytest.mark.parametrize("niveau,chemin", [
    ("visiteur", ESSAI_ACCUEIL), ("benevole", ESSAI_ACCUEIL), ("visiteur", "/apropos"),
    ("benevole", "/apropos"),
])
def test_la_section_benevole_ne_relit_pas_le_jeton(niveau, chemin, request, monkeypatch,
                                                   lectures_du_jeton):
    """Sur une page entière, le jeton est lu autant de fois avec la section
    d'essai inscrite que sans elle : dans la section (/aide), le cadre
    reprend ce que le menu a lu ; hors section (/apropos), il ne lit rien."""
    client = request.getfixturevalue(niveau)
    client.get(chemin)
    lectures_du_jeton["n"] = 0
    assert client.get(chemin).status_code == 200
    sans = lectures_du_jeton["n"]
    reelles = sections.inscrites()
    with monkeypatch.context() as m:
        m.setattr(sections, "inscrites", lambda: (*reelles, ESSAI))
        lectures_du_jeton["n"] = 0
        html = client.get(chemin).text
        avec = lectures_du_jeton["n"]
    assert sans >= 1 and avec == sans
    assert (_lateral(html) is not None) == (niveau == "benevole" and chemin == ESSAI_ACCUEIL)


def _compter(monkeypatch, client, chemin):
    """Ouvertures de base et instructions SQL d'une page, toutes bases
    confondues (méthode de `tests/test_menu_a_venir.py`, § 6, étendue à
    `sqlite3.connect`). La page est d'abord demandée une fois à blanc."""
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


@pytest.mark.parametrize("niveau,chemin,avec_essai", [
    ("visiteur", "/catalogue", False), ("benevole", "/catalogue", False),
    ("admin", "/admin", False), ("bureau", "/admin/jeux", False),
    ("visiteur", ESSAI_ACCUEIL, True), ("benevole", ESSAI_ACCUEIL, True),
])
def test_le_cadre_ne_coute_aucune_lecture(niveau, chemin, avec_essai, request, monkeypatch):
    """La même page, avec et sans cadre (`sections.cadre` neutralisé) : mêmes
    ouvertures, mêmes instructions."""
    if avec_essai:
        request.getfixturevalue("essai")
    client = request.getfixturevalue(niveau)
    avec = _compter(monkeypatch, client, chemin)
    with monkeypatch.context() as m:
        m.setattr(sections, "cadre", lambda request, formation_url=None: None)
        sans = _compter(monkeypatch, client, chemin)
    assert avec == sans


# ---------------------------------------------------------------------------
# 3. Une page, une section
# ---------------------------------------------------------------------------
def test_registre_coherent():
    assert sections.problemes() == []
    assert [s.nom for s in sections.inscrites()] == [
        "Administration", "Jeux et boîtes", "Tournois et programme"]


def test_deux_sections_pour_un_meme_debut_d_adresse():
    rivale = Section(
        "Rivale", EntreeSection("Accueil rival", "🧪", "/rivale", niveau=Niveau.BENEVOLE),
        {"programme": EntreeSection("Programme", "🗓️", "/programme/gestion/",
                                    niveau=Niveau.BENEVOLE)},
        [("Groupe", ["programme"])])
    # Les sections réelles, plus la rivale : les renvois de l'administration
    # trouvent leur cible. `/programme/gestion` est à « Tournois et
    # programme » depuis le lot grand-ecran-4.
    erreurs = sections.problemes((admin_menu.SECTION, section_jeux.SECTION,
                                  section_tournois.SECTION, rivale))
    assert erreurs == [
        "« /programme/gestion » est revendiqué par « Tournois et programme » et « Rivale »."]


def test_section_d_essai_coherente_et_rattachee(essai):
    assert sections.problemes() == []
    assert sections.page_de(ESSAI_ACCUEIL) == (ESSAI, "accueil")
    assert sections.page_de("/catalogue") == (section_jeux.SECTION, "accueil")
    assert sections.page_de("/admin/jeu/X") == (section_jeux.SECTION, "jeux")
    assert sections.page_de("/apropos") is None


def test_entree_plus_basse_que_l_accueil_signalee():
    s = Section("Basse", EntreeSection("Accueil", "🧪", "/basse", niveau=Niveau.BUREAU),
                {"x": EntreeSection("X", "🧪", "/basse/x", niveau=Niveau.BENEVOLE)},
                [("G", ["x"])])
    assert sections.problemes((s,)) == [
        "« Basse » : l'entrée « x » est sous le niveau de l'accueil."]


# ---------------------------------------------------------------------------
# 4. Paramètres obligatoires
# ---------------------------------------------------------------------------
def test_nom_obligatoire_et_distinct():
    accueil = EntreeSection("Accueil", "🧪", "/x", niveau=Niveau.BENEVOLE)
    with pytest.raises(TypeError):
        Section(accueil=accueil, entrees={}, groupes=[])     # sans nom
    with pytest.raises(ValueError):
        Section("  ", accueil, {}, [])
    homonyme = Section("Administration", accueil, {}, [])
    assert "Deux sections s'appellent « Administration »." in sections.problemes(
        (admin_menu.SECTION, section_jeux.SECTION, homonyme))


def test_niveau_par_defaut_administrateur():
    assert EntreeSection("X", "🧪", "/x").niveau is Niveau.ADMIN
    assert Niveau.BENEVOLE < Niveau.BUREAU < Niveau.ADMIN
