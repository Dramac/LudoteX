"""
RÉGLAGES ET DONNÉES (série admin, lot 8) : Nom, date, éditions ; Identité ;
Catalogue et sauvegardes ; Importer le programme ; Aide.

Ce que ce fichier vérifie, et pourquoi :

1. **Restaurer sans la case** : refus AVANT de lire le fichier — aucune base
   remplacée, aucun filet écrit, rien de journalisé, message `role="alert"`
   sous le formulaire, case en focus. Avec la case, le comportement d'avant
   (couvert par `test_envois_bornes.py`, `test_sauvegarde.py`,
   `test_journal_appels.py`, qui envoient tous `CONFIRMER_ENVOI`).
2. **Importer le catalogue sans la case** : catalogue inchangé, rien de
   journalisé. Avec la case : l'import d'avant.
3. **Plus aucun `confirm(`** sur « Catalogue et sauvegardes » ; « Restaurer »
   est rouge, dans la zone « Actions définitives », en dernier. Aucun
   fichier gardé entre deux requêtes : il n'y a qu'un `POST` par geste.
4. **Titres des cinq pages égaux à leur entrée du menu**.
5. **Aide** : sommaire nommé sous le titre ; toutes les ancres citées
   ailleurs existent ; parties ouvertes (aucun `<details>` de partie).
6. **Aucun lien de retour en doublon** du fil sur les cinq pages.
"""

import html
import re
from pathlib import Path

import pytest

from app import admin_menu
from tests.conftest import CONFIRMER_ENVOI
from tests.test_journal_appels import (  # noqa: F401 — fixtures partagées
    _actions, _connexion, bases, client)

RACINE = Path(__file__).resolve().parent.parent
GABARITS = RACINE / "app" / "templates"
CSS = (RACINE / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")

PAGES = {
    "/admin/evenement": "evenement",
    "/admin/identite": "identite",
    "/admin/donnees": "donnees",
    "/admin/creneaux/importer": "importer",
    "/admin/aide": "aide",
}


def _main(page: str) -> str:
    return page[page.index("<main"):page.index("</main>")]


def _exemplaires(bases):
    import sqlite3

    c = sqlite3.connect(bases / "test.db")
    try:
        return c.execute("SELECT COUNT(*) FROM exemplaires").fetchone()[0]
    finally:
        c.close()


# --- 1. Restaurer sans la case ----------------------------------------------
def test_restaurer_sans_case_ne_touche_a_rien(client, bases, _journal_isole, monkeypatch):
    from app import sauvegarde

    _connexion(client)
    archive = sauvegarde.creer_zip_sauvegarde()

    def interdit(*args, **kwargs):
        raise AssertionError("la restauration ne devait pas commencer")

    for nom in ("valider_zip_sauvegarde", "restaurer_zip_sauvegarde",
                "sauvegarde_de_securite"):
        monkeypatch.setattr(sauvegarde, nom, interdit)
    octets_avant = {n: (bases / n).read_bytes()
                    for n in ("test.db", "tournoi.db", "planning.db")}

    for donnees in ({}, {"confirmation": ""}, {"confirmation": "non"}):
        r = client.post("/admin/sauvegarde/import", data=donnees,
                        files={"fichier": ("s.zip", archive, "application/zip")})
        assert r.status_code == 400
        m = _main(r.text)
        assert '<p class="resultat resultat-attention" role="alert" id="restauration-refus">' in m
        assert "rien n'a été remplacé" in html.unescape(m) and "Choisissez de nouveau" in m
        case = re.search(r'<input type="checkbox" id="restauration-confirmation"[^>]*>', m)[0]
        assert 'aria-invalid="true"' in case and "autofocus" in case
        assert 'aria-describedby="restauration-refus restauration-consigne"' in case
        # Le refus vient sous SON formulaire, pas sous celui du catalogue.
        assert 'id="catalogue-refus"' not in m

    for n, octets in octets_avant.items():
        assert (bases / n).read_bytes() == octets, n
    assert not (bases / "sauvegardes").exists()
    assert _actions(_journal_isole, "sauvegarde_restauree") == []


def test_restaurer_avec_case_restaure_et_met_de_cote(client, bases):
    from app import sauvegarde

    _connexion(client)
    archive = sauvegarde.creer_zip_sauvegarde()
    r = client.post("/admin/sauvegarde/import", data=CONFIRMER_ENVOI,
                    files={"fichier": ("s.zip", archive, "application/zip")})
    assert r.status_code == 200
    assert "Restauration réussie" in r.text
    filets = list((bases / "sauvegardes").glob("avant-restauration-*.zip"))
    assert len(filets) == 1


# --- 2. Importer le catalogue sans la case ----------------------------------
CSV = "Code jeu;Nom jeu;Type\n900;Jeu Importé;Jeu\n".encode("utf-8")


def test_importer_sans_case_laisse_le_catalogue(client, bases, _journal_isole):
    _connexion(client)
    avant = _exemplaires(bases)
    r = client.post("/admin/donnees/import",
                    files={"fichier": ("c.csv", CSV, "text/csv")})
    assert r.status_code == 400
    m = _main(r.text)
    assert 'role="alert" id="catalogue-refus"' in m and "rien n'a été importé" in html.unescape(m)
    case = re.search(r'<input type="checkbox" id="catalogue-confirmation"[^>]*>', m)[0]
    assert 'aria-invalid="true"' in case and "autofocus" in case
    assert _exemplaires(bases) == avant
    assert _actions(_journal_isole, "import_csv") == []


def test_importer_avec_case_importe(client, bases):
    _connexion(client)
    avant = _exemplaires(bases)
    r = client.post("/admin/donnees/import", data=CONFIRMER_ENVOI,
                    files={"fichier": ("c.csv", CSV, "text/csv")})
    assert r.status_code == 200 and "Import réussi" in r.text
    assert _exemplaires(bases) == avant + 1


# --- 3. La page « Catalogue et sauvegardes » --------------------------------
def test_donnees_sans_confirm_et_restaurer_rouge_en_dernier(client):
    gabarit = (GABARITS / "admin_donnees.html").read_text(encoding="utf-8")
    assert "confirm(" not in gabarit
    _connexion(client)
    m = _main(client.get("/admin/donnees").text)
    assert "confirm(" not in m
    # Ordre : exports et archives, import du catalogue, zone définitive.
    reperes = ["Catalogue — exporter", "Sauvegarde complète — exporter",
               'id="archives"', 'id="importer-catalogue"', 'id="restaurer"']
    positions = [m.index(r) for r in reperes]
    assert positions == sorted(positions)
    zone = m[m.index('<section class="carte adm-sensible" id="restaurer">'):]
    assert zone.count("<section") == 1  # la dernière section de la page
    assert 'action="/admin/sauvegarde/import"' in zone
    assert '<button type="submit" class="bouton bouton-danger">Restaurer</button>' in zone
    # L'import du catalogue n'efface rien : bouton principal, hors zone.
    importer = m[m.index('id="importer-catalogue"'):m.index('id="restaurer"')]
    assert '<button type="submit" class="bouton bouton-principal">Importer</button>' in importer
    # Les deux cases : jamais désactivées, reliées à leur consigne.
    for cle in ("catalogue", "restauration"):
        case = re.search(rf'<input type="checkbox" id="{cle}-confirmation"[^>]*>', m)[0]
        assert 'name="confirmation" value="oui"' in case
        assert "disabled" not in case and "required" not in case
        assert f'aria-describedby="{cle}-consigne"' in case
        assert f'id="{cle}-consigne"' in m
    # La consigne de l'import dit qu'il écrase (vérifié dans le code : UPSERT,
    # colonnes vides comprises, rangement préservé).
    assert "remplacée</strong> par le fichier" in importer
    # La mention des données personnelles reste, deux fois.
    assert m.count("les noms et contacts des bénévoles y figurent") == 2


def test_restauration_a_un_test_frere_des_confirmations_rouges():
    """`test_confirmations_definitives_en_rouge` lit des pages de confirmation ;
    la restauration se confirme dans son formulaire : son bouton est rouge."""
    gabarit = (GABARITS / "admin_donnees.html").read_text(encoding="utf-8")
    assert re.search(r'action="/admin/sauvegarde/import".*?class="bouton bouton-danger">Restaurer<',
                     gabarit, re.S)


# --- 4. Titres égaux au menu -------------------------------------------------
@pytest.mark.parametrize("url,cle", PAGES.items())
def test_titre_egal_a_l_entree_du_menu(client, url, cle):
    _connexion(client)
    page = client.get(url).text
    libelle = admin_menu.ENTREES[cle].libelle
    titres = re.findall(r"<h1[^>]*>(.*?)</h1>", _main(page), re.S)
    assert titres == [libelle.replace("'", "&#39;")] or titres == [libelle]
    assert f"<title>{libelle}" in page.replace("&#39;", "'")


# --- 5. Aide -----------------------------------------------------------------
def test_aide_sommaire_et_ancres_citees(client):
    _connexion(client)
    m = _main(client.get("/admin/aide").text)
    nav = re.search(r'<nav class="adm-sommaire" aria-label="Sur cette page">(.*?)</nav>', m, re.S)
    assert nav and m.index("<h1") < m.index('<nav class="adm-sommaire"')
    assert re.findall(r'href="#([^"]+)"', nav[1]) == ["avant", "pendant", "apres", "probleme"]
    ids = set(re.findall(r'id="([^"]+)"', m))
    citees = set()
    for f in (RACINE / "app").rglob("*"):
        if f.suffix in (".html", ".py"):
            citees |= set(re.findall(r"/admin/aide#([\w-]+)", f.read_text(encoding="utf-8")))
    assert citees and citees <= ids, citees - ids
    # Parties ouvertes : aucun repli qui cacherait une ancre.
    assert "<details" not in (GABARITS / "admin_aide.html").read_text(encoding="utf-8")


# --- 6. Pas de retour en doublon du fil --------------------------------------
@pytest.mark.parametrize("url", PAGES)
def test_aucun_retour_en_doublon(client, url):
    _connexion(client)
    m = _main(client.get(url).text)
    assert "← Tableau de bord" not in m
    assert "Retour à l'administration" not in m and "Retour à l&#39;administration" not in m


def test_regle_de_page_sur_les_cinq_pages_et_l_apercu():
    for nom in ("admin_evenement.html", "admin_identite.html", "admin_donnees.html",
                "admin_import_programme.html", "admin_import_apercu.html",
                "admin_aide.html"):
        texte = (GABARITS / nom).read_text(encoding="utf-8")
        assert re.search(r"\{% block conteneur_extra %\}[^{]*\badm-page-jeu\b", texte), nom
    assert ".adm-page-jeu .champ-couleur input { min-height: 44px; }" in CSS
    # La règle générale de `.bouton-filtrer` ne prend pas les 44 px.
    generale = re.search(r"^\.bouton-filtrer \{([^}]*)\}", CSS, re.M)
    assert generale and "min-height: 44px" not in generale[1]


def test_identite_revenir_au_logo_reste_immediat_et_separe():
    gabarit = (GABARITS / "admin_identite.html").read_text(encoding="utf-8")
    form = gabarit[gabarit.index('action="/admin/identite/logo/retirer"'):]
    assert "bouton-danger" not in form.split("</form>")[0]
    assert "confirmation" not in form.split("</form>")[0]
    # Après « Enregistrer », dans son propre formulaire.
    assert gabarit.index('class="bouton bouton-principal">Enregistrer<') < gabarit.index(
        'action="/admin/identite/logo/retirer"')


def test_evenement_renvois_aux_libelles_du_menu(client):
    """« Autres réglages de l'événement » : mêmes libellés que le menu (les
    titres « Types de programme » et « Publics du programme » ont changé au lot
    admin-2), en cibles de 44 px par la règle de page."""
    _connexion(client)
    m = _main(client.get("/admin/evenement").text)
    for cle in ("ecran", "types", "publics", "planning"):
        e = admin_menu.ENTREES[cle]
        assert f'href="{e.url}"><span class="admin-icone">{e.icone}</span>{e.libelle}</a>' in m, cle
    assert ".adm-page-jeu .admin-menu li a { min-height: 44px; }" in CSS
