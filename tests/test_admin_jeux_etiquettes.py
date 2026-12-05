"""
LISTE DES JEUX, CRÉATION D'UN JEU, ÉTIQUETTES (série admin, lot 6).

Ce que ce fichier vérifie, et pourquoi :

1. **Les titres** : le `<h1>` et le `<title>` des trois pages sont l'entrée
   du menu, lue dans `admin_menu.ENTREES` (un seul domicile, comme les listes
   du lot admin-2) ; le lien « ← Tableau de bord », doublon du fil d'admin-1,
   a disparu.
2. **Le filtre des étiquettes marche sans JavaScript** : un bouton
   « Filtrer » l'envoie ; une clé filtre comme avant, une clé inconnue ne
   filtre rien (c'est une lecture).
3. **Les cibles de 44 px** : les trois pages prennent la règle à portée de
   page d'admin-5 (`adm-page-jeu`), qui couvre aussi les champs de mise en
   page, le filtre et « Tout cocher » / « Tout décocher » des étiquettes ;
   `.bouton-filtrer` et `.lien-bouton` généraux restent intouchés
   (catalogue public, rangement).
4. **Le débordement à 375 px** : la grille des champs de mise en page
   descend sous la largeur propre d'un champ numérique.
5. **La création** : le refus garde la saisie (test existant,
   `test_fiche_jeu.py::test_la_creation_partage_le_bloc_et_garde_la_saisie`)
   et remet le focus sur le nom.
"""

import re
from pathlib import Path

import pytest

from app import admin_menu
from tests.test_fiche_jeu import (  # noqa: F401 — fixtures partagées
    _executer, anonyme, bases, client)

GABARITS = Path(__file__).resolve().parent.parent / "app" / "templates"
CSS = Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css"

PAGES = (
    ("/admin/jeux", "jeux", "admin_jeux.html"),
    ("/admin/jeu-nouveau", "jeu_nouveau", "admin_jeu_nouveau.html"),
    ("/admin/etiquettes", "etiquettes", "admin_etiquettes.html"),
)


def _main(page: str) -> str:
    debut = page.index("<main")
    return page[debut:page.index("</main>", debut)]


def _references(page: str) -> list[str]:
    return sorted(re.findall(r'name="references" value="([^"]*)"', page))


def _filtre(page: str) -> str:
    debut = page.index('<form method="get" action="/admin/etiquettes" class="filtre-cat">')
    return page[debut:page.index("</form>", debut)]


# ===========================================================================
# 1. TITRES ET LIEN DE RETOUR
# ===========================================================================
@pytest.mark.parametrize("chemin, cle, _gabarit", PAGES)
def test_titre_lu_dans_le_menu(client, chemin, cle, _gabarit):
    page = client.get(chemin).text
    libelle = admin_menu.ENTREES[cle].libelle
    assert re.findall(r"<h1[^>]*>(.*?)</h1>", page) == [libelle]
    titre = re.search(r"<title>(.*?)</title>", page, re.S).group(1).strip()
    assert titre.startswith(f"{libelle} — Administration")


@pytest.mark.parametrize("chemin, _cle, gabarit", PAGES)
def test_plus_de_lien_tableau_de_bord_en_doublon(client, chemin, _cle, gabarit):
    texte = (GABARITS / gabarit).read_text(encoding="utf-8")
    assert "Tableau de bord" not in texte
    # Le fil d'admin-1 porte le retour vers l'administration.
    assert 'class="adm-fil' in client.get(chemin).text


def test_le_champ_de_recherche_garde_un_libelle_distinct_du_titre(client):
    page = client.get("/admin/jeux").text
    assert '<label for="q">Nom du jeu</label>' in page
    assert 'name="q"' in page


# ===========================================================================
# 2. LE FILTRE DES ÉTIQUETTES
# ===========================================================================
def test_le_filtre_a_un_bouton_et_une_etiquette(client):
    filtre = _filtre(client.get("/admin/etiquettes").text)
    assert '<button type="submit" class="bouton-filtrer">Filtrer</button>' in filtre
    assert '<label for="filtre-categorie">Catégorie</label>' in filtre
    assert 'id="filtre-categorie" name="categorie"' in filtre
    # Le raccourci reste ; il n'est plus le seul moyen d'envoyer.
    assert 'onchange="this.form.submit()"' in filtre


def test_le_filtre_garde_sa_lecture(client):
    tous = _references(client.get("/admin/etiquettes").text)
    assert tous == ["CATANE", "DOBBLE"]
    page = client.get("/admin/etiquettes", params={"categorie": "ambiance"}).text
    assert _references(page) == ["DOBBLE"]
    assert '<option value="ambiance" selected>Ambiance</option>' in page
    assert _references(client.get("/admin/etiquettes",
                                   params={"categorie": "strategie"}).text) == ["CATANE"]
    # Clé inconnue ou vide : aucun filtre, aucune erreur.
    for valeur in ("inconnue", ""):
        r = client.get("/admin/etiquettes", params={"categorie": valeur})
        assert r.status_code == 200
        assert _references(r.text) == tous


def test_la_page_reste_dans_son_ordre(client):
    # Arbitrage 5 : page d'ordinateur, pas réorganisée.
    page = _main(client.get("/admin/etiquettes").text)
    reperes = ['action="/admin/etiquettes/code"', 'class="filtre-cat"',
               'id="form-etiquettes"', "Générer le PDF", 'id="ephemeres"',
               "Imprimer une feuille de QR éphémères"]
    positions = [page.index(r) for r in reperes]
    assert positions == sorted(positions)
    assert 'class="resultat resultat-info adm-ordinateur"' in page


# ===========================================================================
# 3. CIBLES DE 44 PX
# ===========================================================================
@pytest.mark.parametrize("chemin, _cle, _gabarit", PAGES)
def test_la_regle_de_page_est_posee(client, chemin, _cle, _gabarit):
    assert re.search(r'<main class="[^"]*\badm-page-jeu\b', client.get(chemin).text)


def test_la_regle_couvre_les_boutons_des_etiquettes():
    css = CSS.read_text(encoding="utf-8")
    debut = css.index(".adm-page-jeu .bouton-filtrer,")
    regle = css[debut:css.index("}", debut)]
    assert "min-height: 44px" in regle
    for selecteur in (".adm-page-jeu .grille-params input",
                      ".adm-page-jeu .filtre-cat select",
                      ".adm-page-jeu .select-actions .lien-bouton",
                      ".adm-page-jeu .champ input"):
        assert selecteur in regle, selecteur
    # Les composants partagés gardent leur règle générale.
    assert ".lien-bouton { background: none; border: none; color: var(--bleu); " \
           "font-weight: 600; cursor: pointer; padding: 0; }" in css
    generale = css[css.index("\n.bouton-filtrer {"):]
    assert "min-height" not in generale[:generale.index("}")]


def test_les_boutons_des_etiquettes_sont_couverts(client):
    page = _main(client.get("/admin/etiquettes").text)
    for libelle in ("Enregistrer ce réglage", "Filtrer", "Générer le PDF",
                    "Imprimer une feuille de QR éphémères"):
        assert re.search(rf'<button type="submit" class="bouton-filtrer"[^>]*>\s*{libelle}',
                         page), libelle
    assert page.count('class="lien-bouton"') == 2


def test_creer_le_jeu_reste_coherent_avec_la_fiche(client):
    # « Enregistrer la fiche » et « Créer le jeu » partagent `_champs_jeu.html` :
    # même habit, le bouton principal (tranché par Simon le 2026-12-05).
    page = client.get("/admin/jeu-nouveau").text
    assert '<button type="submit" class="bouton bouton-principal">Créer le jeu</button>' in page
    fiche = (GABARITS / "admin_fiche.html").read_text(encoding="utf-8")
    assert '<button type="submit" class="bouton bouton-principal">Enregistrer la fiche</button>' in fiche


# ===========================================================================
# 4. DÉBORDEMENT À 375 PX
# ===========================================================================
def test_la_grille_de_mise_en_page_ne_deborde_plus():
    css = CSS.read_text(encoding="utf-8")
    assert ".grille-params { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr));" in css
    debut = css.index(".grille-params input {")
    regle = css[debut:css.index("}", debut)]
    assert "width: 100%" in regle and "min-width: 0" in regle and "box-sizing: border-box" in regle


# ===========================================================================
# 5. LA CRÉATION
# ===========================================================================
def test_le_refus_garde_la_saisie_et_le_focus(client):
    r = client.post("/admin/jeu-nouveau", data={"nom": " ", "auteur": "Antoine Bauza"})
    assert r.status_code == 400
    nom = re.search(r'<input[^>]*id="nom"[^>]*>', r.text).group(0)
    assert "autofocus" in nom and 'aria-invalid="true"' in nom
    assert 'value="Antoine Bauza"' in r.text
    assert re.findall(r"<h1[^>]*>(.*?)</h1>", r.text) == [admin_menu.ENTREES["jeu_nouveau"].libelle]


def test_les_pages_restent_gardees(anonyme):
    for chemin, _cle, _gabarit in PAGES:
        r = anonyme.get(chemin, follow_redirects=False)
        assert r.status_code in (302, 303, 401) or "mot_de_passe" in r.text, chemin
