"""
Le niveau d'accès en haut à droite du bandeau (lot accueil-1) : « Administrateur »,
« Bureau », « Bénévole », rien pour un visiteur. Les mots viennent de
`sections.LIBELLES_NIVEAU`, jamais recopiés ici.
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest

from app import auth, sections
from app.sections import LIBELLES_NIVEAU, Niveau
from tests.test_acces_bureau import (  # noqa: F401 — fixtures partagées
    JETON, _client, admin, bases, bureau,
)

CSS = (Path(__file__).resolve().parent.parent / "app/static/css/style.css").read_text(encoding="utf-8")


def _mention(html):
    m = re.search(r'<span class="bandeau-niveau"><span class="sr-only">([^<]*)</span>([^<]*)</span>', html)
    return (m.group(1), m.group(2)) if m else None


def _entete(html):
    return re.search(r'<header class="bandeau">(.*?)</header>', html, re.S).group(1)


@pytest.fixture
def visiteur(bases):
    return _client()


@pytest.fixture
def benevole(bases):
    c = _client()
    assert c.get(f"/acces?jeton={JETON}", follow_redirects=False).status_code in (302, 303, 307)
    return c


def test_visiteur_rien_dans_le_dom(visiteur):
    html = visiteur.get("/catalogue").text
    assert "bandeau-niveau" not in html
    assert _entete(html).count("<") == _entete(html).count("</a>") * 2  # le titre seul


def test_benevole(benevole):
    assert _mention(benevole.get("/catalogue").text) == ("Accès : ", LIBELLES_NIVEAU[Niveau.BENEVOLE])


def test_bureau(bureau):
    assert _mention(bureau.get("/catalogue").text)[1] == LIBELLES_NIVEAU[Niveau.BUREAU]


def test_administrateur(admin):
    assert _mention(admin.get("/catalogue").text)[1] == LIBELLES_NIVEAU[Niveau.ADMIN]


def test_administrateur_avec_jeton_benevole_aussi(admin):
    admin.get(f"/acces?jeton={JETON}", follow_redirects=False)
    assert _mention(admin.get("/apropos").text)[1] == LIBELLES_NIVEAU[Niveau.ADMIN]


def test_bureau_avec_jeton_benevole_aussi(bureau):
    bureau.get(f"/acces?jeton={JETON}", follow_redirects=False)
    assert _mention(bureau.get("/apropos").text)[1] == LIBELLES_NIVEAU[Niveau.BUREAU]


def test_jeton_expire_rien(benevole):
    from tests.test_acces_bureau import _connexion
    conn = _connexion()
    try:
        conn.execute("INSERT OR REPLACE INTO parametres (cle, valeur) VALUES "
                     "('pret_token_expire', '2020-01-01T00:00:00+00:00')")
        conn.commit()
    finally:
        conn.close()
    assert "bandeau-niveau" not in benevole.get("/apropos").text


def test_page_d_erreur_rendue(benevole):
    r = benevole.get("/jeu/inconnu-du-test")
    assert r.status_code == 404
    assert _mention(r.text)[1] == LIBELLES_NIVEAU[Niveau.BENEVOLE]


def test_une_base_en_panne_ne_casse_pas_la_page(benevole, monkeypatch):
    def panne(*a, **k):
        raise sqlite3.OperationalError("base indisponible")
    monkeypatch.setattr(sections, "niveau_visiteur", panne)
    r = benevole.get("/apropos")
    assert r.status_code == 200 and "bandeau-niveau" not in r.text


def test_mention_hors_ordre_de_tabulation(benevole):
    entete = _entete(benevole.get("/catalogue").text)
    assert "tabindex" not in entete and entete.count("<a ") == 1


def test_formation_comme_production(benevole, monkeypatch):
    from app.templating import templates
    monkeypatch.setitem(templates.env.globals, "mode_formation", True)
    assert _mention(benevole.get("/apropos").text) is not None


def test_le_jeton_n_est_pas_lu_de_plus(benevole, monkeypatch):
    appels = []
    vraie = auth.peut_ecrire
    monkeypatch.setattr(auth, "peut_ecrire", lambda r: appels.append(1) or vraie(r))
    benevole.get("/apropos")
    avec = len(appels)
    appels.clear()
    monkeypatch.setitem(__import__("app.templating", fromlist=["x"]).templates.env.globals,
                        "niveau_affiche", lambda r: None)
    benevole.get("/apropos")
    assert avec == len(appels)


# --- CSS : masquée sous 1 024 px, même seuil que le menu à plat -----------
def _blocs_media(css):
    for m in re.finditer(r"@media\s*(\([^)]*\))\s*\{", css):
        i, prof = m.end(), 1
        while prof and i < len(css):
            prof += {"{": 1, "}": -1}.get(css[i], 0)
            i += 1
        yield m.group(1), css[m.end():i - 1]


def test_masquee_par_defaut_visible_des_1024px():
    assert re.search(r"\.bandeau-niveau\s*\{\s*display:\s*none;\s*\}", CSS)
    menu = [c for c, corps in _blocs_media(CSS) if re.search(r"\.barre\s*\{\s*display:\s*none;", corps)]
    visibles = [(c, corps) for c, corps in _blocs_media(CSS)
                if re.search(r"\.bandeau-niveau\s*\{[^}]*display:\s*block;", corps)]
    assert menu == ["(min-width: 1024px)"]
    assert [c for c, _ in visibles] == menu


def test_couleur_du_titre_sans_opacite_ni_couleur_en_dur():
    corps = re.search(r"@media \(min-width: 1024px\) \{.*?\.bandeau-niveau \{(.*?)\}", CSS, re.S).group(1)
    assert "color: var(--primaire-texte)" in corps
    assert "opacity" not in corps and not re.search(r"#[0-9a-fA-F]{3,6}", corps)
