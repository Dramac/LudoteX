"""
FICHE D'UN JEU EN ADMINISTRATION : SOMMAIRE, ORDRE, ACTIONS DÉFINITIVES (série
admin, lot 5).

Ce que ce fichier vérifie, et pourquoi :

1. **Le sommaire** (« Sur cette page ») : présent, nommé, sans JavaScript, et
   il ne liste que les sections rendues — un lien vers une section absente
   mènerait nulle part.
2. **L'ordre** : BGG à relier, boîtes, fiche, prêts, lettres, puis les actions
   définitives EN DERNIER (arbitrage 6 de la série admin).
3. **« Retirer… »** reste dans la carte de SA boîte, nommé par boîte (écart
   voulu à la maquette : geste réversible, propre à une boîte).
4. **Effacer les lettres** passe par une page de confirmation : l'afficher
   n'écrit rien ; sans la case, rien n'est effacé ni journalisé ; avec elle,
   l'effacement est celui d'avant.
5. **Les couleurs des confirmations** : rattacher (le jeu vidé est supprimé)
   en rouge, retirer (réversible) en vert.
6. **Les ancres venues d'ailleurs** existent toujours.
7. **Aucun `confirm(`** dans les quatre gabarits ; 44 px par une règle à
   portée de page, `.bouton-filtrer` général intouché.
"""

import re
from pathlib import Path

import pytest

from tests.test_fiche_jeu import (  # noqa: F401 — fixtures partagées
    CONFIRMER_LETTRES, _executer, _instantane, _journal, _lettres, _poser_lettres,
    anonyme, bases, client, listes_remplies)

GABARITS = Path(__file__).resolve().parent.parent / "app" / "templates"
CSS = Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css"
PAGES_DU_LOT = ("admin_fiche.html", "admin_retirer.html", "admin_rattacher.html",
                "admin_lettres_effacer.html")


def _sommaire(page: str) -> str:
    debut = page.index('<nav class="adm-sommaire"')
    return page[debut:page.index("</nav>", debut)]


def _ancres_du_sommaire(page: str) -> list[str]:
    return re.findall(r'href="#([^"]+)"', _sommaire(page))


def _section(page: str, ident: str) -> str:
    """La section (ou le bloc) qui porte `id=ident`, jusqu'à sa fermeture."""
    debut = page.rindex("<", 0, page.index(f'id="{ident}"'))
    balise = re.match(r"<(\w+)", page[debut:]).group(1)
    # Un bloc peut en contenir d'autres de même balise : on compte.
    profondeur = 0
    for m in re.finditer(rf"<{balise}\b|</{balise}>", page[debut:]):
        profondeur += -1 if m.group(0).startswith("</") else 1
        if profondeur == 0:
            return page[debut:debut + m.start()]
    raise AssertionError(f"bloc {ident} non fermé")


def _relier_bgg(ref="CATANE", bgg_id=13):
    _executer("UPDATE titres SET bgg_id = ? WHERE reference_titre = ?", (bgg_id, ref))


# ===========================================================================
# 1. LE SOMMAIRE
# ===========================================================================
def test_le_sommaire_est_une_liste_nommee_sans_js(client):
    page = client.get("/admin/jeu/CATANE").text
    sommaire = _sommaire(page)
    assert 'aria-label="Sur cette page"' in sommaire
    assert "<ul>" in sommaire and "<li>" in sommaire
    assert "<script" not in sommaire and "onclick" not in sommaire
    # Le sommaire vient sous le titre, avant toute section.
    assert page.index("<h1>Catane</h1>") < page.index('<nav class="adm-sommaire"') < page.index("<h2")


def test_chaque_lien_du_sommaire_mene_a_une_section_rendue(client):
    _poser_lettres()
    page = client.get("/admin/jeu/CATANE").text
    ancres = _ancres_du_sommaire(page)
    assert ancres == ["relier-bgg", "boites", "modifier", "vue-commune", "lettres",
                      "actions-definitives"]
    for ancre in ancres:
        assert f'id="{ancre}"' in page, ancre


def test_jeu_deja_relie_sans_lettres_le_sommaire_les_omet(client):
    """Jeu relié à BGG : pas de « Relier » ; sans lettres : pas de « Lettres »."""
    _relier_bgg()
    page = client.get("/admin/jeu/CATANE").text
    ancres = _ancres_du_sommaire(page)
    assert "relier-bgg" not in ancres and 'id="relier-bgg"' not in page
    assert "lettres" not in ancres and 'id="lettres"' not in page
    # Il reste des boîtes : le rattachement garde la zone définitive.
    assert "actions-definitives" in ancres


def test_jeu_sans_boite_ni_lettre_sans_zone_definitive(client):
    _executer("INSERT INTO titres (reference_titre, nom, type_jeu) VALUES ('VIDE', 'Vide', 'Jeu')")
    page = client.get("/admin/jeu/VIDE").text
    ancres = _ancres_du_sommaire(page)
    assert "actions-definitives" not in ancres
    assert 'id="actions-definitives"' not in page and 'id="rattacher"' not in page
    # La section des boîtes reste : c'est là qu'on en ajoute une.
    assert "boites" in ancres and "Ajouter un exemplaire" in _section(page, "boites")


def test_jeu_sans_boite_avec_lettres_la_zone_ne_porte_que_les_lettres(client):
    _executer("INSERT INTO titres (reference_titre, nom, type_jeu) VALUES ('VIDE', 'Vide', 'Jeu')")
    _poser_lettres("VIDE")
    page = client.get("/admin/jeu/VIDE").text
    zone = _section(page, "actions-definitives")
    assert "Effacer les trois lettres…" in zone
    assert 'id="rattacher"' not in zone


# ===========================================================================
# 2. L'ORDRE DES SECTIONS
# ===========================================================================
def test_l_ordre_de_la_page(client):
    _poser_lettres()
    page = client.get("/admin/jeu/CATANE").text
    reperes = ['id="relier-bgg"', 'id="boites"', 'id="boite-001"', 'id="modifier"',
               'id="vue-commune"', 'id="lettres"', 'id="actions-definitives"']
    positions = [page.index(r) for r in reperes]
    assert positions == sorted(positions)


def test_les_actions_definitives_viennent_en_dernier(client):
    _poser_lettres()
    page = client.get("/admin/jeu/CATANE").text
    fin_main = page.index("</main>")
    apres = page[page.index('id="actions-definitives"'):fin_main]
    # Aucune autre section ne suit la zone, dans <main>.
    assert apres.count("<section") == 0
    zone = _section(page, "actions-definitives")
    assert 'class="carte adm-sensible"' in page[page.rindex("<section", 0, page.index('id="actions-definitives"')):][:120]
    assert "<h2 id=\"titre-definitives\">Actions définitives</h2>" in zone
    # Rattacher et effacer les lettres sont des <h3> sous ce <h2>.
    assert "<h3>Rattacher ces boîtes à un autre jeu</h3>" in zone
    assert "<h3>Effacer les lettres de classement</h3>" in zone


def test_les_messages_restent_en_tete(client):
    page = client.get("/admin/jeu/CATANE?ok=enregistre").text
    assert page.index("Fiche enregistrée.") < page.index('id="relier-bgg"')


def test_un_seul_h1_et_aucun_saut_de_titre(client):
    _poser_lettres()
    page = client.get("/admin/jeu/CATANE").text
    main = page[page.index("<main"):page.index("</main>")]
    niveaux = [int(n) for n in re.findall(r"<h([1-6])\b", main)]
    assert niveaux.count(1) == 1 and niveaux[0] == 1
    for avant, apres in zip(niveaux, niveaux[1:]):
        assert apres <= avant + 1, niveaux


# ===========================================================================
# 3. LES BOÎTES : « RETIRER… » DANS SA CARTE
# ===========================================================================
def test_retirer_reste_dans_la_carte_de_sa_boite(client):
    page = client.get("/admin/jeu/CATANE").text
    for boite in ("001", "002"):
        carte = _section(page, f"boite-{boite}")
        assert (f'href="/admin/jeu/CATANE/exemplaire/{boite}/retirer">Retirer'
                f'<span class="sr-only"> la boîte {boite} du catalogue</span>…</a>') in carte
    zone = _section(page, "actions-definitives")
    assert "/retirer" not in zone


def test_remettre_en_service_est_nomme_par_boite(client):
    client.post("/admin/jeu/CATANE/exemplaire/002/retirer", data={})
    page = client.get("/admin/jeu/CATANE").text
    carte = _section(page, "boite-002")
    assert "Remettre en service<span class=\"sr-only\"> la boîte 002</span>" in carte


def test_le_rangement_d_une_boite_a_des_libelles_relies(client):
    carte = _section(client.get("/admin/jeu/CATANE").text, "boite-001")
    assert '<label for="evenement-001">' in carte and 'id="evenement-001"' in carte
    assert '<label for="local-001">' in carte and 'id="local-001"' in carte
    # Deux « Enregistrer », chacun dit ce qu'il enregistre.
    assert "l'emplacement événement de la boîte 001" in carte.replace("&#39;", "'")
    assert "l'emplacement local de la boîte 001" in carte.replace("&#39;", "'")


def test_ajouter_un_exemplaire_vit_avec_les_boites(client):
    page = client.get("/admin/jeu/CATANE").text
    assert "➕ Ajouter un exemplaire" in _section(page, "boites")


# ===========================================================================
# 4. EFFACER LES LETTRES : UNE PAGE DE CONFIRMATION
# ===========================================================================
def test_la_fiche_mene_a_la_confirmation_sans_rien_effacer(client):
    _poser_lettres()
    page = client.get("/admin/jeu/CATANE").text
    zone = _section(page, "actions-definitives")
    assert ('<a class="adm-bouton-danger" href="/admin/jeu/CATANE/lettres/effacer">'
            "Effacer les trois lettres…</a>") in zone
    # Plus aucun bouton qui efface en un tap sur la fiche.
    assert 'action="/admin/jeu/CATANE/lettres/effacer"' not in page
    assert "🗑️" not in page


def test_afficher_la_confirmation_n_ecrit_rien(client, listes_remplies, _journal_isole):
    _poser_lettres()
    avant = _instantane()
    r = client.get("/admin/jeu/CATANE/lettres/effacer")
    assert r.status_code == 200
    assert "<h1>Effacer les lettres de classement de « Catane »</h1>" in r.text
    assert "Public : <strong>T</strong> — Tout public" in r.text
    assert 'name="confirmation" value="oui"' in r.text
    assert 'class="bouton bouton-danger">Effacer les trois lettres</button>' in r.text
    assert 'href="/admin/jeu/CATANE#lettres">Annuler</a>' in r.text
    # Les lettres s'imprimaient : la page prévient de l'étiquette à refaire.
    assert "la fiche vous proposera de la réimprimer" in r.text.replace("&#39;", "'")
    assert _instantane() == avant
    assert _journal(_journal_isole, "lettres_effacees") == []


def test_sans_la_case_rien_n_est_efface(client, _journal_isole):
    _poser_lettres()
    r = client.post("/admin/jeu/CATANE/lettres/effacer", data={}, follow_redirects=False)
    assert r.status_code == 200
    assert 'role="alert"' in r.text and 'aria-invalid="true"' in r.text
    assert "aucune lettre n'a été effacée" in r.text.replace("&#39;", "'")
    assert _lettres() == ("T", "P", "C")
    assert _journal(_journal_isole, "lettres_effacees") == []


def test_avec_la_case_l_effacement_est_celui_d_avant(client, listes_remplies, _journal_isole):
    _poser_lettres()
    r = client.post("/admin/jeu/CATANE/lettres/effacer", data=CONFIRMER_LETTRES,
                    follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/admin/jeu/CATANE?ok=lettres&etiquette=1"
    assert _lettres() == (None, None, None)
    ligne, = _journal(_journal_isole, "lettres_effacees")
    assert ligne["ref"] == "CATANE"


def test_confirmation_d_un_jeu_sans_lettre(client, _journal_isole):
    avant = _instantane()
    r = client.get("/admin/jeu/CATANE/lettres/effacer")
    assert r.status_code == 200
    assert "il n'y a rien à effacer" in r.text.replace("&#39;", "'")
    assert 'name="confirmation"' not in r.text
    assert 'href="/admin/jeu/CATANE">' in r.text
    assert _instantane() == avant


def test_confirmation_d_un_jeu_inconnu(client):
    r = client.get("/admin/jeu/INCONNU/lettres/effacer")
    assert r.status_code == 404 and "Jeu inconnu" in r.text


def test_confirmation_refusee_sans_session(anonyme):
    r = anonyme.get("/admin/jeu/CATANE/lettres/effacer", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/admin")


# ===========================================================================
# 5. ROUGE POUR LE DÉFINITIF, VERT POUR LE RÉVERSIBLE
# ===========================================================================
def test_la_confirmation_du_rattachement_est_rouge(client):
    r = client.get("/admin/jeu/DOBBLE/rattacher?cible=CATANE")
    assert r.status_code == 200
    assert re.search(r'<button type="submit" class="bouton bouton-danger">Rattacher la boîte',
                     r.text)
    assert "bouton-filtrer" not in r.text[r.text.index("<main"):r.text.index("</main>")]


def test_la_confirmation_du_retrait_reste_verte(client):
    r = client.get("/admin/jeu/CATANE/exemplaire/001/retirer")
    assert 'class="bouton bouton-principal">Retirer cette boîte</button>' in r.text
    assert "bouton-danger" not in r.text
    # Retour à la fiche en un tap, cible de 44 px.
    assert ('<a class="lien lien-cible" href="/admin/jeu/CATANE#boite-001">'
            "← Annuler et revenir à la fiche du jeu</a>") in r.text


# ===========================================================================
# 6. LES ANCRES VENUES D'AILLEURS
# ===========================================================================
def test_les_ancres_existent_toujours(client):
    _executer("INSERT INTO titres (reference_titre, nom, type_jeu) VALUES "
              "('CATANE_2', 'Catane', 'Jeu')")
    page = client.get("/admin/jeu/CATANE").text
    for ancre in ("boite-001", "boite-002", "relier-bgg", "modifier", "rattacher",
                  "vue-commune", "homonymes"):
        assert f'id="{ancre}"' in page, ancre
    # Les homonymes, en tête, gardent leur bouton vers la même confirmation.
    assert page.index('id="homonymes"') < page.index('id="relier-bgg"')
    assert 'action="/admin/jeu/CATANE/rattacher"' in _section(page, "homonymes")


# ===========================================================================
# 7. GABARITS ET FEUILLE DE STYLE
# ===========================================================================
@pytest.mark.parametrize("nom", PAGES_DU_LOT)
def test_aucun_confirm_et_la_portee_de_page(nom):
    texte = (GABARITS / nom).read_text(encoding="utf-8")
    assert "confirm(" not in texte
    assert re.search(r"{% block conteneur_extra %}[^{]*adm-page-jeu[^{]*{% endblock %}", texte)


def test_les_pages_du_lot_portent_la_classe_de_page(client):
    _poser_lettres()
    for chemin in ("/admin/jeu/CATANE", "/admin/jeu/CATANE/exemplaire/001/retirer",
                   "/admin/jeu/DOBBLE/rattacher?cible=CATANE",
                   "/admin/jeu/CATANE/lettres/effacer"):
        assert re.search(r'<main class="contenu [^"]*adm-page-jeu', client.get(chemin).text), chemin


def test_une_regle_de_44_px_a_portee_de_page():
    css = CSS.read_text(encoding="utf-8")
    debut = css.index(".adm-page-jeu .bouton-filtrer,")
    regle = css[debut:css.index("}", debut)]
    assert "min-height: 44px" in regle
    assert ".adm-page-jeu .champ input" in regle
    # La règle générale de .bouton-filtrer n'a pas de hauteur minimale.
    generale = re.search(r"^\.bouton-filtrer \{[^}]*\}", css, re.M).group(0)
    assert "min-height" not in generale


def test_le_sommaire_a_des_cibles_de_44_px():
    css = CSS.read_text(encoding="utf-8")
    debut = css.index(".adm-sommaire a {")
    assert "min-height: 44px" in css[debut:css.index("}", debut)]


def test_le_cadre_de_la_zone_definitive_est_rouge():
    """
    Constaté au lot admin-5 : `.carte` (plus bas dans la feuille, même poids)
    reprenait la bordure grise de la zone, à 1,23:1 sur le fond de page. Le
    sélecteur `.carte.adm-sensible` l'emporte, quel que soit l'ordre.
    """
    css = CSS.read_text(encoding="utf-8")
    assert ".carte.adm-sensible { border: 2px solid var(--rouge); }" in css
