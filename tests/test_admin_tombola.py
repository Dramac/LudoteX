"""
Gestion de la tombola dans l'administration (série admin, lot 14).

`/tombola/gestion` est une page BÉNÉVOLE (jeton), sous la garde du module
(désactivé par défaut). Le lot 14 lui donne une entrée dans
`app/admin_menu.py`, groupe « L'événement », comme « Programme et tournois »
et « Planning bénévole », pages partagées elles aussi.

Ce que ce fichier verrouille :

1. l'entrée : groupe, libellé égal au titre de la page (`<h1>` et
   `<title>`), adresse ; la page publique `/tombola` n'en relève pas ;
2. le cadre d'administration pour l'administrateur seul, jamais pour un
   bénévole ni un visiteur, ni sur la page publique ; aussi après un envoi
   (la page est rendue à l'adresse du `POST`) ;
3. module désactivé : la garde du module répond toujours (404, rien
   d'écrit), et l'administrateur y trouve le chemin de « Fonctionnalités » ;
   un bénévole non ;
4. la règle de 44 px de page et le lien « Voir la page publique » à 44 px ;
5. « Tirer 5 numéros » reste un bouton secondaire, hors zone « Actions
   définitives » (arbitrage B), et « Lot remis » un seul envoi sans
   confirmation.
"""

import re

import pytest

from app import admin_menu
from tests.test_tombola import (  # noqa: F401 — fixtures partagées
    _etat, _saisir, _tirages, actif, admin, bases, benevole, visiteur,
)


def _lateral(html):
    m = re.search(r'<nav class="adm-lateral"[^>]*>(.*?)</nav>', html, re.S)
    return m.group(1) if m else None


def _fil(html):
    m = re.search(r'<p class="adm-fil">(.*?)</p>', html, re.S)
    return re.sub(r"<[^>]+>", "", m.group(1)).replace("&#39;", "'") if m else None


def _main(html):
    return html.split("<main")[1].split("</main>")[0]


# ---------------------------------------------------------------------------
# 1. L'entrée
# ---------------------------------------------------------------------------
def test_entree_dans_le_groupe_de_l_evenement():
    e = admin_menu.ENTREES["tombola"]
    assert (e.libelle, e.url, e.ordinateur) == ("Tombola", "/tombola/gestion", False)
    groupe = dict(admin_menu.GROUPES)["L'événement"]
    assert "tombola" in groupe
    # À côté des deux autres pages partagées de l'événement.
    assert groupe.index("ecran") < groupe.index("tombola") < groupe.index("planning")


@pytest.mark.parametrize("chemin,attendu", [
    ("/tombola/gestion", "tombola"),
    ("/tombola/gestion/remettre", "tombola"),
    ("/tombola/gestion/tirage-aleatoire", "tombola"),
    ("/tombola", None),                                       # page publique
])
def test_rattachement(chemin, attendu):
    assert admin_menu.entree_de(chemin) == attendu


def test_titre_de_la_page_egal_a_l_entree(admin, actif):
    r = admin.get("/tombola/gestion")
    libelle = admin_menu.ENTREES["tombola"].libelle
    assert r.status_code == 200
    assert _main(r.text).count("<h1") == 1 and f"<h1>{libelle}</h1>" in r.text
    assert f"<title>{libelle} — " in r.text


# ---------------------------------------------------------------------------
# 2. Le cadre : administrateur seul
# ---------------------------------------------------------------------------
def test_cadre_pour_l_administrateur(admin, actif):
    html = admin.get("/tombola/gestion").text
    nav = _lateral(html)
    assert nav is not None and html.count('class="adm-lateral"') == 1
    assert re.findall(r'<a\b[^>]*href="([^"]*)"[^>]*aria-current="page"', nav) == ["/tombola/gestion"]
    fil = _fil(html)
    assert fil is not None and "Administration" in fil and "L'événement" in fil


def test_cadre_aussi_apres_un_envoi(admin, actif):
    _saisir("12")
    r = admin.post("/tombola/gestion/remettre", data={"numero": "12"})
    assert r.status_code == 200 and "Annuler" in r.text
    assert _lateral(r.text) is not None


def test_aucun_cadre_pour_un_benevole(benevole, actif):
    r = benevole.get("/tombola/gestion")
    assert r.status_code == 200 and "Numéro présenté" in r.text
    assert 'class="adm-lateral"' not in r.text and 'class="adm-fil"' not in r.text
    _saisir("12")
    r = benevole.post("/tombola/gestion/remettre", data={"numero": "12"})
    assert 'class="adm-lateral"' not in r.text and 'class="adm-fil"' not in r.text


def test_aucun_cadre_sur_la_page_publique(admin, visiteur):
    _etat("tous")
    for client in (admin, visiteur):
        r = client.get("/tombola")
        assert r.status_code == 200
        assert 'class="adm-lateral"' not in r.text and 'class="adm-fil"' not in r.text


def test_l_entree_ne_remplace_pas_la_garde(visiteur, actif):
    """Une entrée de menu n'ouvre rien : sans jeton ni session, 403."""
    assert visiteur.get("/tombola/gestion").status_code == 403


# ---------------------------------------------------------------------------
# 3. Module désactivé
# ---------------------------------------------------------------------------
def test_module_desactive_l_administrateur_trouve_fonctionnalites(admin):
    r = admin.get("/tombola/gestion")
    assert r.status_code == 404
    assert "Numéro présenté" not in r.text
    page = _main(r.text)
    assert "Module indisponible" in page
    assert '<a class="lien" href="/admin/fonctionnalites">Fonctionnalités</a>' in page
    # Le cadre reste : l'administrateur n'est pas perdu.
    assert _lateral(r.text) is not None
    # Aucun envoi ne passe.
    assert admin.post("/tombola/gestion/tirage",
                      data={"numero_1": "12", "jeton": "abc"}).status_code == 404
    assert _tirages() == []


def test_module_desactive_un_benevole_ne_voit_pas_le_lien(benevole):
    r = benevole.get("/tombola/gestion")
    assert r.status_code == 404
    assert "/admin/fonctionnalites" not in r.text


def test_le_bandeau_lateral_montre_la_tombola_module_desactive(admin):
    """L'administration n'est pas filtrée par `module_visible`. Page de
    l'administration : `/admin/jeux` relève de « Jeux et boîtes » depuis le
    lot grand-ecran-3."""
    assert 'href="/tombola/gestion"' in _lateral(admin.get("/admin/evenement").text)


# ---------------------------------------------------------------------------
# 4 et 5. Cibles et gestes
# ---------------------------------------------------------------------------
def test_regle_de_page_et_lien_public_a_44_px(benevole, actif):
    html = benevole.get("/tombola/gestion").text
    assert re.search(r'<main class="contenu [^"]*\bpage-cibles\b', html)
    assert '<a class="lien lien-cible" href="/tombola">Voir la page publique</a>' in html


def test_tirer_5_numeros_reste_un_secours_sans_zone_definitive(benevole, actif):
    page = _main(benevole.get("/tombola/gestion").text)
    assert '<button type="submit" class="bouton bouton-secondaire">Tirer 5 numéros</button>' in page
    assert "adm-sensible" not in page and "bouton-danger" not in page
    assert "un tirage ne peut pas" in page


def test_lot_remis_un_seul_envoi_sans_confirmation(benevole, actif):
    _saisir("12")
    r = benevole.post("/tombola/gestion/remettre", data={"numero": "12"})
    assert r.status_code == 200 and "confirmation" not in r.text.lower().split("<main")[1]
    page = _main(benevole.get("/tombola/gestion").text)
    form = page[page.index('class="tombola-remise"'):]
    form = form[:form.index("</form>")]
    assert form.count('type="submit"') == 1 and "confirm" not in form
