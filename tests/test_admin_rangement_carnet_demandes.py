"""
RANGER LES JEUX, CARNET DE MAINTENANCE, JEUX DEMANDÉS (série admin, lot 7).

Ce que ce fichier vérifie, et pourquoi :

1. **Chaque case de « Ranger les jeux » a un nom accessible**, celui de SON
   jeu (un `<label for>`) : avant ce lot, les cases n'en avaient aucun.
   La liste passe en cartes sous 640 px ; la garde « Entrée ne range rien »
   reste (`test_revue_2026_12.py::test_ranger_entree_ne_range_rien`).
2. **Plus de liens de retour en doublon du fil** sur les trois pages ;
   « ← Retour au rangement » est gardé (le fil mène à /admin).
3. **Carnet** : la règle de 44 px vit sur les classes des fragments
   PARTAGÉS, donc vaut aussi sur `/maintenance` ; `/maintenance` reste
   réservée aux bénévoles ; « Marquer traité » reste immédiat ; ordre de
   la page du bureau (liste, aide, exports en dernier).
4. **Jeux demandés** : une seule action visible par ligne (« Fusionner »),
   « Supprimer… » replié en dernier, toujours confirmé et en rouge, par un
   formulaire (jamais un lien qui mettrait la clé dans l'adresse) ;
   « Tout purger… » dans la zone « Actions définitives ».
5. **Aucun `confirm(`** dans les gabarits touchés.
"""

import re
from pathlib import Path

import pytest

from app import jeux_demandes
from tests.test_jeux_demandes import admin, bases, _conn as _conn_demandes, _poser  # noqa: F401
from tests.test_maintenance import (  # noqa: F401 — fixtures partagées
    _benevole, _connecter_admin, _creer_signalement, client)

RACINE = Path(__file__).resolve().parent.parent
GABARITS = RACINE / "app" / "templates"
CSS = (RACINE / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
GABARITS_DU_LOT = ("admin_rangement_ranger.html", "admin_signalements.html",
                   "_carnet_filtres.html", "_carnet_liste.html",
                   "admin_jeux_demandes.html", "admin_jeux_demandes_confirmer.html")


def _main(page: str) -> str:
    return page[page.index("<main"):page.index("</main>")]


# --- 1. Ranger les jeux -----------------------------------------------------
def test_chaque_case_de_ranger_est_nommee_par_son_jeu(client):
    _connecter_admin(client)
    page = client.get("/admin/rangement/ranger?tous=1").text
    cases = re.findall(r'<input type="checkbox" name="titres_coches"[^>]*>', page)
    assert len(cases) == 2
    for case, nom in zip(cases, ("Catan", "Dixit")):
        ident = re.search(r'id="([^"]+)"', case)[1]
        etiquette = re.search(rf'<label for="{ident}">([^<]*)</label>', page)
        assert etiquette and etiquette[1] == nom, case


def test_ranger_en_cartes_et_garde_entree(client):
    _connecter_admin(client)
    page = client.get("/admin/rangement/ranger?tous=1").text
    assert 'class="admin-table admin-table--cartes ranger-table"' in page
    assert '<span class="cartes-libelle">Boîtes</span>' in page
    assert '<span class="cartes-libelle">Emplacement</span>' in page
    assert 'contenu-large adm-page-jeu' in page
    # La garde « Entrée ne range rien » : le premier bouton du formulaire.
    formulaire = page.split('id="form-ranger"', 1)[1].split("</form>")[0]
    premier = re.search(r"<button[^>]*>", formulaire)[0]
    assert 'class="sr-only"' in premier and "name=" not in premier
    # Cible de 44 px : la carte entière sous 640 px.
    assert "ranger-table .cartes-titre label::after" in CSS


def test_ranger_garde_retour_au_rangement_en_cible(client):
    _connecter_admin(client)
    page = client.get("/admin/rangement/ranger").text
    assert '<a class="lien lien-cible" href="/admin/rangement">← Retour au rangement</a>' in page


# --- 2. Liens de retour en doublon ----------------------------------------
@pytest.mark.parametrize("url", ["/admin/rangement/ranger", "/admin/signalements"])
def test_plus_de_retour_en_doublon_rangement_carnet(client, url):
    _connecter_admin(client)
    main = _main(client.get(url).text)
    assert "← Tableau de bord" not in main
    assert "Retour à l'administration" not in main
    assert 'class="adm-fil"' in main  # le fil d'admin-1 y mène


def test_plus_de_retour_en_doublon_demandes(admin):
    main = _main(admin.get("/admin/jeux-demandes").text)
    assert "← Tableau de bord" not in main
    assert 'class="adm-fil"' in main


# --- 3. Carnet ----------------------------------------------------------------
def test_regle_44_px_sur_les_fragments_partages():
    for regle in (".carnet-filtres select", ".carnet-filtres .bouton-filtrer",
                  ".carnet-filtres .chip-filtre", ".carnet-liste .bouton-filtrer"):
        assert regle in CSS
    assert ".carnet-filtres > summary { padding-block: 10px; }" in CSS
    # Pas de règle générale changée : le catalogue public garde ses puces.
    assert re.search(r"\n\.chip-filtre \{[^}]*padding: 4px 12px", CSS)
    filtres = (GABARITS / "_carnet_filtres.html").read_text(encoding="utf-8")
    liste = (GABARITS / "_carnet_liste.html").read_text(encoding="utf-8")
    assert 'class="recherche carnet-filtres"' in filtres
    assert 'class="filtres-actifs carnet-filtres"' in filtres
    assert 'carnet-liste' in liste


@pytest.mark.parametrize("profil", ["benevole", "admin"])
def test_les_deux_carnets_portent_les_classes(client, profil):
    _creer_signalement("001", texte="Coin abîmé")
    if profil == "benevole":
        _benevole(client)
        url = "/maintenance"
    else:
        _connecter_admin(client)
        url = "/admin/signalements"
    page = client.get(url + "?etat=tous").text
    assert "carnet-liste" in page and "recherche carnet-filtres" in page
    assert 'class="chip-filtre"' in page  # puce « état : tous »
    assert re.search(r'<button type="submit" class="bouton-filtrer">Marquer traité', page)


def test_maintenance_reste_reservee_aux_benevoles(client):
    r = client.get("/maintenance", follow_redirects=False)
    assert r.status_code != 200 or "Carnet de maintenance" not in r.text
    _benevole(client)
    assert client.get("/maintenance").status_code == 200


def test_marquer_traite_reste_immediat(client):
    _connecter_admin(client)
    ident = _creer_signalement("001")
    r = client.post(f"/admin/signalements/{ident}/traiter", follow_redirects=False)
    assert r.status_code == 303 and "msg=" in r.headers["location"]


def test_ordre_du_carnet_du_bureau(client):
    _connecter_admin(client)
    _creer_signalement("001")
    main = _main(client.get("/admin/signalements").text)
    i_compte = main.index("signalement ouvert")
    i_liste = main.index("carnet-liste")
    i_aide = main.index("Comment se lit ce carnet")
    i_export = main.index("Exporter en Excel")
    assert i_compte < i_liste < i_aide < i_export
    assert main.index("Liste imprimable (PDF)") > i_aide
    assert main.count("<h1") == 1


# --- 4. Jeux demandés -------------------------------------------------------
def _lignes(page: str) -> list[str]:
    corps = page[page.index("<tbody>"):page.index("</tbody>")]
    return corps.split("<tr>")[1:]


def test_une_action_visible_et_supprimer_replie_en_dernier(admin):
    _poser("Azul", "Codenames")
    page = admin.get("/admin/jeux-demandes").text
    assert page.count("<th>Actions</th>") == 1 and "<th>Supprimer</th>" not in page
    for ligne in _lignes(page):
        action = ligne[ligne.index('class="cartes-action"'):]
        avant_repli = action[:action.index('<details class="adm-plus">')]
        # Une seule action visible : Fusionner (sa liste et son bouton).
        assert avant_repli.count("<button") == 1 and "Fusionner" in avant_repli
        repli = action[action.index('<details class="adm-plus">'):action.index("</details>")]
        assert "<summary>Autres actions" in repli
        assert re.search(r'<li class="adm-plus-danger">\s*<form method="post" '
                         r'action="/admin/jeux-demandes/supprimer">', repli)
        assert re.search(r'class="bouton-lien">Supprimer<span class="sr-only"> « [^»]+ »</span>…</button>',
                         repli)
        # Aucun lien qui porterait la clé dans l'adresse.
        assert "/admin/jeux-demandes/supprimer?" not in ligne and "<a " not in repli


def test_supprimer_toujours_confirme_et_en_rouge(admin):
    _poser("Azul")
    cle = jeux_demandes.groupes(_conn_demandes())[0]["cle"]
    r = admin.post("/admin/jeux-demandes/supprimer", data={"cle": cle})
    assert r.status_code == 200 and "Supprimer des demandes" in r.text
    assert 'class="bouton bouton-danger"' in r.text
    assert 'name="confirmation" value="oui"' in r.text
    assert '<a class="lien lien-cible" href="/admin/jeux-demandes">Annuler</a>' in r.text


def test_tout_purger_dans_la_zone_definitive(admin):
    _poser("Azul", "Dixit")
    main = _main(admin.get("/admin/jeux-demandes").text)
    zone = main[main.index('<section class="carte adm-sensible"'):]
    assert "Actions définitives" in zone
    assert re.search(r'<a class="adm-bouton-danger" href="/admin/jeux-demandes/purger">'
                     r'Tout purger \(2 demandes\)…</a>', zone)
    assert main.index("adm-sensible") > main.index("</table>")


def test_une_seule_ligne_sans_fusion_garde_le_repli(admin):
    _poser("Azul")
    page = admin.get("/admin/jeux-demandes").text
    assert "/admin/jeux-demandes/fusionner" not in page
    assert '<details class="adm-plus">' in page


# --- 5. Aucun confirm( ------------------------------------------------------
@pytest.mark.parametrize("nom", GABARITS_DU_LOT)
def test_aucun_confirm_dans_les_gabarits_du_lot(nom):
    assert "confirm(" not in (GABARITS / nom).read_text(encoding="utf-8")
