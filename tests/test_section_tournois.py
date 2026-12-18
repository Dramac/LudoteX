"""
La section « Tournois et programme » (lot grand-ecran-4 ;
app/section_tournois.py, app/sections.py, app/admin_menu.py,
tournoi_liste.html).

Ce fichier verrouille, en rendant de vraies pages :

1. la STRUCTURE : la section est inscrite, cohérente, chaque entrée mène à
   une route GET, ses libellés sont uniques (deux aides, deux libellés) ;
   « Programme et tournois » et les quatre réglages du programme sont les
   siens (seul domicile) et l'administration n'en garde que des renvois, à
   leur place dans « L'événement » ;
2. le RATTACHEMENT des pages : la liste, la fiche d'un tournoi et ses pages
   de gestion (`/tournoi/…`), les fiches des séances (`/creneaux/…`), pas la
   liste publique du programme ;
3. les NIVEAUX : le visiteur garde ses pages sans colonne ; le bénévole a
   l'accueil, « Préparer », « Pendant l'événement », « Aide » ; le bureau et
   l'administrateur, en plus, « Outils du bureau » et le renvoi ;
4. les BROUILLONS : une section à part dans la liste, pour le bénévole
   seulement, jamais pour le visiteur ;
5. le FIL : « ← Administration · L'événement » pour le bureau, sur ses
   outils et sur « Programme et tournois » ; aucun pour le bénévole ;
6. la VISIBILITÉ : les entrées qui suivent le menu disparaissent avec leur
   module ; la règle « page de l'entrée du menu suivie » ;
7. le COÛT : la même page avec et sans cadre, mêmes ouvertures et mêmes
   instructions SQL ;
8. les GARDES inchangées.
"""

from __future__ import annotations

import html as html_mod
import re
import sqlite3

import pytest

from app import admin_menu, section_tournois, sections, services
from app.sections import EntreeSection, Fil, Niveau, Section
from tests.test_acces_bureau import (  # noqa: F401 — fixtures partagées
    JETON, _client, _connexion, admin, bases, bureau,
)

TOURNOIS = section_tournois.SECTION
BENEVOLES = ["nouveau", "programme", "publier", "ouvrir", "grille", "palmares",
             "aide_tournois", "aide_programme"]
OUTILS = ["importer", "types", "publics", "lieux"]


@pytest.fixture
def visiteur(bases):
    return _client()


@pytest.fixture
def benevole(bases):
    c = _client()
    r = c.get(f"/acces?jeton={JETON}", follow_redirects=False)
    assert r.status_code in (302, 303, 307)
    return c


@pytest.fixture
def tournois(bases):
    """Un tournoi annoncé, un brouillon ; renvoie (id annoncé, id brouillon)."""
    from app.tournoi import db as tdb
    from app.tournoi import services as ts
    conn = tdb.get_connection()
    try:
        annonce = ts.creer_tournoi(conn, "Tournoi annoncé", jeu="Azul", nb_places=8)
        ts.changer_etat(conn, annonce, "annonce")
        brouillon = ts.creer_tournoi(conn, "Tournoi en préparation", jeu="Skull", nb_places=8)
        return annonce, brouillon
    finally:
        conn.close()


def _lateral(html):
    m = re.search(r'<nav class="adm-lateral" aria-label="([^"]*)">(.*?)</nav>', html, re.S)
    return (html_mod.unescape(m.group(1)), m.group(2)) if m else None


def _liens(nav):
    return [html_mod.unescape(u) for u in re.findall(r'<a\b[^>]*href="([^"]*)"', nav)]


def _courantes(nav):
    return [html_mod.unescape(u)
            for u in re.findall(r'<a\b[^>]*href="([^"]*)"[^>]*aria-current="page"', nav)]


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
    assert TOURNOIS.accueil.url == "/tournois" and TOURNOIS.niveau is Niveau.BENEVOLE
    assert TOURNOIS.accueil.libelle == "Tournois"


def test_chaque_entree_mene_a_une_route_get_et_libelles_uniques():
    routes = _routes_get()
    for cle, e in [("accueil", TOURNOIS.accueil), *TOURNOIS.entrees.items()]:
        assert e.url.split("?")[0] in routes, cle
        assert not e.externe, cle
    libelles = [TOURNOIS.accueil.libelle] + [e.libelle for e in TOURNOIS.entrees.values()]
    assert len(set(libelles)) == len(libelles)
    assert {"Aide des tournois", "Aide du programme"} <= set(libelles)
    assert not any(re.search(r"\d", x) for x in libelles)      # aucun compteur


def test_groupes_et_niveaux():
    assert TOURNOIS.groupes == [
        ("Préparer", ["nouveau", "programme", "publier"]),
        ("Pendant l'événement", ["ouvrir", "grille", "palmares"]),
        ("Aide", ["aide_tournois", "aide_programme"]),
        ("Outils du bureau", OUTILS + ["administration"]),
    ]
    for c in BENEVOLES:
        assert TOURNOIS.entrees[c].niveau is Niveau.BENEVOLE, c
    for c in OUTILS + ["administration"]:
        assert TOURNOIS.entrees[c].niveau is Niveau.BUREAU, c
        assert TOURNOIS.entrees[c].menu is None, c
    assert TOURNOIS.entrees["administration"].renvoi
    assert TOURNOIS.entrees["importer"].ordinateur


def test_l_administration_ne_garde_que_des_renvois():
    """Arbitrage A : un seul domicile ; l'administration garde des renvois
    identiques (libellé, icône, adresse, marque 💻), à leur place dans
    « L'événement », au niveau bureau et sans suivre le menu."""
    assert section_tournois.RENVOYEES == ["programme"] + OUTILS
    # Lu par son titre : « Rendez-vous » est passé devant au lot menu-admin-1
    # (ordre des groupes : tests/test_admin_menu.py).
    cles = dict(admin_menu.GROUPES)["L'événement"]
    assert cles == ["evenement", "programme", "importer", "types", "publics", "lieux",
                    "ecran", "tombola", "planning"]
    for c in section_tournois.RENVOYEES:
        a, t = admin_menu.ENTREES[c], TOURNOIS.entrees[c]
        assert a.renvoi and not t.renvoi, c
        assert (a.libelle, a.icone, a.url, a.ordinateur, a.aussi) == (
            t.libelle, t.icone, t.url, t.ordinateur, t.aussi), c
        assert a.niveau is Niveau.BUREAU and a.menu is None, c
    # Restent dans l'administration, comme le recommandait le prompt.
    for c in ("evenement", "ecran", "tombola", "planning", "palmares", "interne"):
        assert not admin_menu.ENTREES[c].renvoi, c
        assert sections.page_de(admin_menu.ENTREES[c].url)[0] is admin_menu.SECTION, c


def test_le_fil_nomme_le_groupe_des_renvois():
    """Le fil dit, mot pour mot, le groupe de l'administration où le bureau
    trouve ces pages : celui des renvois."""
    f = TOURNOIS.fil
    groupe = next(t for t, cles in admin_menu.GROUPES
                  if set(section_tournois.RENVOYEES) <= set(cles))
    assert (f.libelle, f.adresse, f.niveau, f.lieu, f.aussi) == (
        "Administration", "/admin", Niveau.BUREAU, groupe, ("programme",))


# ---------------------------------------------------------------------------
# 2. Rattachement
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("chemin,cle", [
    ("/tournois", "accueil"),
    ("/tournoi/12", "accueil"),                      # fiche publique (bénévole : colonne)
    ("/tournoi/12/gerer", "accueil"),
    ("/tournoi/12/inscrits", "accueil"),
    ("/tournoi/12/rondes", "accueil"),
    ("/tournoi/desinscription", "accueil"),
    ("/tournoi/ouvrir-aujourdhui", "ouvrir"),
    ("/tournoi/aide", "aide_tournois"),
    ("/creneaux/nouveau", "nouveau"),                # tournoi ou élément : même fiche
    ("/creneaux/12/modifier", "programme"),
    ("/creneaux/12/dupliquer", "programme"),
    ("/creneaux/publier", "publier"),
    ("/programme/gestion", "programme"),
    ("/programme/gestion/en-lot", "programme"),
    ("/programme/aide", "aide_programme"),
    ("/grille", "grille"),
    ("/palmares", "palmares"),
    ("/admin/creneaux/importer", "importer"),
    ("/admin/creneaux/importer/confirmer", "importer"),
    ("/admin/programme-types", "types"),
    ("/admin/programme-publics/3/supprimer", "publics"),
    ("/admin/programme-lieux", "lieux"),
])
def test_rattachement_des_pages(chemin, cle):
    s, c = sections.page_de(chemin)
    assert (s.nom, c) == ("Tournois et programme", cle)
    assert section_tournois.entree_de(chemin) == cle
    assert admin_menu.entree_de(chemin) is None


@pytest.mark.parametrize("chemin", ["/programme", "/programme/12", "/programme/12/jeux",
                                    "/tournoisx", "/live", "/tombola/gestion"])
def test_hors_de_la_section(chemin):
    trouve = sections.page_de(chemin)
    assert trouve is None or trouve[0] is not TOURNOIS


def test_renvoi_jamais_revendique():
    assert sections.entree_dans(TOURNOIS, "/admin") is None
    for c in section_tournois.RENVOYEES:
        assert sections.entree_dans(admin_menu.SECTION, admin_menu.ENTREES[c].url) in (
            None, "accueil")
        assert sections.page_de(admin_menu.ENTREES[c].url)[0] is TOURNOIS


# ---------------------------------------------------------------------------
# 3. Niveaux, sur de vraies pages
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("chemin", ["/tournois", "/tournoi/{a}", "/grille", "/palmares",
                                    "/tournoi/aide", "/programme/aide", "/programme"])
def test_visiteur_sans_cadre(visiteur, tournois, chemin):
    r = visiteur.get(chemin.format(a=tournois[0]))
    assert r.status_code == 200, chemin
    assert "adm-cadre" not in r.text and "adm-lateral" not in r.text and "adm-fil" not in r.text


def test_benevole_ses_entrees_seulement(benevole, tournois):
    nom, nav = _lateral(benevole.get("/tournois").text)
    assert nom == "Tournois et programme"
    assert _liens(nav) == [TOURNOIS.accueil.url] + [TOURNOIS.entrees[c].url for c in BENEVOLES]
    assert "Outils du bureau" not in nav and "/admin" not in nav
    assert _courantes(nav) == ["/tournois"]


@pytest.mark.parametrize("niveau", ["bureau", "admin"])
def test_bureau_et_administrateur_tout_et_le_renvoi(niveau, request, tournois):
    client = request.getfixturevalue(niveau)
    nom, nav = _lateral(client.get("/tournois").text)
    assert nom == "Tournois et programme"
    assert _liens(nav) == [TOURNOIS.accueil.url] + [
        TOURNOIS.entrees[c].url for _, cles in TOURNOIS.groupes for c in cles]
    assert _courantes(nav) == ["/tournois"]
    assert '<a href="/admin"><span class="menu-ico" aria-hidden="true">🔑</span>Administration</a>' in nav
    assert "adm-lateral-sortie" not in nav


@pytest.mark.parametrize("chemin,courante", [
    ("/tournoi/{a}", "/tournois"), ("/tournoi/{a}/gerer", "/tournois"),
    ("/tournoi/{a}/inscrits", "/tournois"),
    ("/creneaux/nouveau", "/creneaux/nouveau?tournoi=1"),
    ("/creneaux/nouveau?tournoi=1", "/creneaux/nouveau?tournoi=1"),
    ("/creneaux/{a}/modifier", "/programme/gestion"),
    ("/programme/gestion", "/programme/gestion"), ("/creneaux/publier", "/creneaux/publier"),
    ("/tournoi/ouvrir-aujourdhui", "/tournoi/ouvrir-aujourdhui"),
    ("/grille", "/grille"), ("/palmares", "/palmares"),
    ("/tournoi/aide", "/tournoi/aide"), ("/programme/aide", "/programme/aide"),
])
def test_pages_du_benevole_une_page_courante(benevole, tournois, chemin, courante):
    r = benevole.get(chemin.format(a=tournois[0]))
    assert r.status_code == 200, chemin
    nom, nav = _lateral(r.text)
    assert nom == "Tournois et programme"
    assert _courantes(nav) == [courante]
    assert _fil(r.text) is None                      # aucun fil pour le bénévole


def test_un_seul_nav_de_ce_nom(benevole, tournois):
    html = benevole.get("/tournois").text
    noms = [html_mod.unescape(n) for n in re.findall(r'<nav\b[^>]*aria-label="([^"]*)"', html)]
    assert noms.count("Tournois et programme") == 1
    assert set(noms) == {"Menu principal", "Tournois et programme"}


@pytest.mark.parametrize("niveau", ["bureau", "admin"])
def test_outils_du_bureau_dans_la_colonne(niveau, request):
    client = request.getfixturevalue(niveau)
    for c in OUTILS:
        e = TOURNOIS.entrees[c]
        r = client.get(e.url)
        assert r.status_code == 200, e.url
        nom, nav = _lateral(r.text)
        assert nom == "Tournois et programme", e.url
        assert _courantes(nav) == [e.url], e.url


@pytest.mark.parametrize("niveau", ["bureau", "admin"])
def test_les_renvois_de_l_administration(niveau, request):
    client = request.getfixturevalue(niveau)
    for chemin in ("/admin", "/admin/evenement"):
        nom, nav = _lateral(client.get(chemin).text)
        assert nom == "Administration"
        for c in section_tournois.RENVOYEES:
            assert f'<a href="{admin_menu.ENTREES[c].url}"><span' in nav, (chemin, c)
        assert _courantes(nav) == [chemin]


@pytest.mark.parametrize("niveau", ["bureau", "admin"])
def test_tuiles_du_tableau_de_bord_inchangees(niveau, request):
    """« L'événement » garde ses neuf tuiles, dans l'ordre, 💻 sur « Importer
    le programme »."""
    html = request.getfixturevalue(niveau).get("/admin").text
    tuiles = html.split('class="carte adm-tuiles-accueil"')[1].split("</section>")[0]
    groupe = [g for g in tuiles.split('<div class="menu-groupe">')
              if "L&#39;événement" in g or "L'événement" in g][0]
    assert _liens(groupe) == [admin_menu.ENTREES[c].url
                              for c in dict(admin_menu.GROUPES)["L'événement"]]
    assert re.search(r'href="/admin/creneaux/importer">.*?Importer le programme'
                     r'<span class="tuile-pc">', groupe)


def test_titres_lus_dans_la_section(bureau):
    for c in ("programme", "types", "publics", "lieux"):
        html = bureau.get(TOURNOIS.entrees[c].url).text
        assert f"<h1>{TOURNOIS.entrees[c].libelle}</h1>" in html, c


# ---------------------------------------------------------------------------
# 4. Brouillons (arbitrage B)
# ---------------------------------------------------------------------------
def test_brouillons_a_part_pour_le_benevole(benevole, tournois):
    html = benevole.get("/tournois").text
    main = html.split("<main")[1].split("</main>")[0]
    titres = [html_mod.unescape(t) for t in re.findall(r"<h2[^>]*>([^<]*)</h2>", main)]
    assert titres == ["À venir", "Brouillons (1)"]
    assert main.count("<h1") == 1
    a_venir, brouillons = main.split("Brouillons (1)")
    assert "Tournoi annoncé" in a_venir and "Tournoi en préparation" not in a_venir
    assert "Tournoi en préparation" in brouillons and "Tournoi annoncé" not in brouillons
    assert "Brouillons" not in _lateral(html)[1]      # une partie de page, pas une entrée


@pytest.mark.parametrize("niveau", ["bureau", "admin"])
def test_le_bureau_et_l_administrateur_voient_les_brouillons(niveau, request, tournois):
    """Sans jeton sur l'appareil, la session suffit : la liste suit la même
    règle que les liens de gestion du gabarit (écart relevé au lot 4)."""
    main = request.getfixturevalue(niveau).get("/tournois").text.split("<main")[1]
    assert "Brouillons (1)" in main and "Tournoi en préparation" in main


def test_le_visiteur_ne_voit_jamais_de_brouillon(visiteur, tournois):
    html = visiteur.get("/tournois").text
    assert "Brouillons" not in html and "Tournoi en préparation" not in html
    assert "Tournoi annoncé" in html


def test_sans_brouillon_pas_de_section(benevole, bases):
    from app.tournoi import db as tdb
    from app.tournoi import services as ts
    conn = tdb.get_connection()
    try:
        ts.changer_etat(conn, ts.creer_tournoi(conn, "Seul", nb_places=4), "annonce")
    finally:
        conn.close()
    assert "Brouillons" not in benevole.get("/tournois").text


# ---------------------------------------------------------------------------
# 5. Fil
# ---------------------------------------------------------------------------
def test_fil_du_bureau_comme_avant(bureau):
    for c in OUTILS + ["programme"]:
        html = bureau.get(TOURNOIS.entrees[c].url).text
        assert _fil(html) == ("/admin", "← Administration·L'événement"), c


def test_pas_de_fil_sur_les_pages_du_benevole_meme_pour_le_bureau(bureau, tournois):
    """`Fil.aussi` ne vaut que pour « Programme et tournois » : la liste des
    tournois et la gestion d'un tournoi n'ont jamais eu de fil."""
    for chemin in ("/tournois", f"/tournoi/{tournois[0]}/gerer", "/creneaux/publier", "/grille"):
        assert _fil(bureau.get(chemin).text) is None, chemin


def test_bandeau_d_ordinateur_sur_l_import_seulement(bureau):
    for c in OUTILS + ["programme"]:
        main = bureau.get(TOURNOIS.entrees[c].url).text.split("<main")[1].split("</main>")[0]
        assert ("adm-ordinateur" in main) is (c == "importer"), c


def test_fil_aussi_seulement_au_niveau_du_fil():
    cadre = sections.Cadre(TOURNOIS, [], "programme", "Préparer", Niveau.BENEVOLE)
    assert cadre.fil is None
    cadre = sections.Cadre(TOURNOIS, [], "programme", "Préparer", Niveau.BUREAU)
    assert cadre.fil == {"libelle": "Administration", "adresse": "/admin", "lieu": "L'événement"}
    cadre = sections.Cadre(TOURNOIS, [], "accueil", None, Niveau.ADMIN)
    assert cadre.fil is None


# ---------------------------------------------------------------------------
# 6. Visibilité
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("etat,montre", [
    ("tous", True), ("benevoles", True), ("discret", True), ("desactive", False),
])
def test_entrees_des_tournois_suivent_le_module(benevole, etat, montre):
    _module("tournois", etat)
    html = benevole.get("/programme/gestion").text
    _, nav = _lateral(html)
    for url in ("/tournoi/ouvrir-aujourdhui", "/tournoi/aide", "/palmares"):
        assert (f'href="{url}"' in nav) is montre, (etat, url)
    # La grille suit « Programme » du menu : l'un des deux modules suffit.
    assert 'href="/grille"' in nav
    # Le menu et la colonne disent la même chose du palmarès.
    plus = html.split('class="menu-large"')[1].split("</nav>")[0]
    assert ('href="/palmares"' in plus) is montre


def test_le_bureau_garde_ses_outils_modules_desactives(bureau):
    _module("tournois", "desactive")
    _module("programme", "desactive")
    _, nav = _lateral(bureau.get("/admin/programme-types").text)
    for c in OUTILS:
        assert f'href="{TOURNOIS.entrees[c].url}"' in nav, c


def test_suivre_une_entree_du_menu_qui_couvre_la_page():
    """Lot grand-ecran-4 : la page de l'entrée doit être une page de l'entrée
    du menu suivie (son adresse ou un début `aussi`), pas forcément la même
    adresse."""
    s = Section("Suiveuse", EntreeSection("Accueil", "🧪", "/suiveuse", niveau=Niveau.BENEVOLE),
                {"a": EntreeSection("A", "🧪", "/tournoi/aide", niveau=Niveau.BENEVOLE,
                                    menu="tournois"),
                 "b": EntreeSection("B", "🧪", "/creneaux/x", niveau=Niveau.BENEVOLE,
                                    menu="tournois"),
                 "c": EntreeSection("C", "🧪", "/tournoisx", niveau=Niveau.BENEVOLE,
                                    menu="tournois")},
                [("G", ["a", "b", "c"])])
    erreurs = sections.problemes((s,))
    assert erreurs == [
        "« Suiveuse » : l'entrée « b » suit une entrée du menu inconnue ou d'une autre "
        "adresse (« tournois »).",
        "« Suiveuse » : l'entrée « c » suit une entrée du menu inconnue ou d'une autre "
        "adresse (« tournois »)."]


def test_fil_aussi_sur_une_cle_inconnue_signale():
    s = Section("Filante", EntreeSection("Accueil", "🧪", "/filante", niveau=Niveau.BENEVOLE),
                {"a": EntreeSection("A", "🧪", "/filante/a", niveau=Niveau.BENEVOLE)},
                [("G", ["a"])], fil=Fil("Retour", adresse="/", aussi=("a", "z")))
    assert sections.problemes((s,)) == [
        "« Filante » : le fil paraît aussi sur une clé inconnue « z »."]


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
    ("visiteur", "/tournois"), ("benevole", "/tournois"), ("benevole", "/tournoi/{a}/gerer"),
    ("benevole", "/programme/gestion"), ("bureau", "/programme/gestion"),
    ("bureau", "/admin"), ("bureau", "/admin/programme-lieux"), ("admin", "/grille"),
])
def test_le_cadre_ne_coute_aucune_lecture(niveau, chemin, request, monkeypatch, tournois):
    client = request.getfixturevalue(niveau)
    chemin = chemin.format(a=tournois[0])
    avec = _compter(monkeypatch, client, chemin)
    with monkeypatch.context() as m:
        m.setattr(sections, "cadre", lambda request, formation_url=None: None)
        sans = _compter(monkeypatch, client, chemin)
    assert avec == sans


def test_les_modules_ne_sont_lus_qu_une_fois(benevole, tournois, monkeypatch):
    from app import modules
    appels = []
    vraie = modules.module_visible
    monkeypatch.setattr(modules, "module_visible",
                        lambda request, nom: appels.append(nom) or vraie(request, nom))
    benevole.get("/tournois")
    assert appels.count("tournois") == 1 and appels.count("programme") == 1


# ---------------------------------------------------------------------------
# 8. Gardes inchangées
# ---------------------------------------------------------------------------
def test_visiteur_refuse_sur_la_gestion(visiteur, tournois):
    for chemin in (f"/tournoi/{tournois[0]}/gerer", "/programme/gestion", "/creneaux/nouveau",
                   "/creneaux/publier", "/tournoi/ouvrir-aujourdhui"):
        r = visiteur.get(chemin)
        assert r.status_code == 403, chemin
        assert "adm-lateral" not in r.text, chemin


def test_benevole_refuse_sur_les_outils_du_bureau(benevole):
    for c in OUTILS:
        r = benevole.get(TOURNOIS.entrees[c].url, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/admin"), c
