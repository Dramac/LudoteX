"""
Série admin, lot 10 — fin du groupe « Hors événement » (« Rendez-vous » depuis
le lot menu-admin-1) : valises, programme du mois,
bilan des rendez-vous.

1. Fiche d'une sortie : « Annuler la sortie » (une suppression) en dernier,
   dans la zone « Actions définitives », bouton rouge, case gardée dans le
   formulaire ; sans case, la fiche revient (400) avec le message sous la
   case, rien de supprimé ni de journalisé ; « Rouvrir » hors de la zone ;
   le refus « contrôle commencé » dans la même zone.
2. Retours : « ← Calendrier des rendez-vous » gardé (page sœur, pas `/admin`), une
   seule fois par page ; aucun retour vers `/admin` en doublon du fil.
3. Boutons principaux : « Faire partir une valise », « Enregistrer » de
   « Corriger » ; « Rouvrir » et « Terminer le retour » ordinaires.
4. Règle de 44 px de page (`.page-cibles`) sur chaque page du lot ; titres
   égaux à `admin_menu.ENTREES`.
5. Écran de retour : rien ajouté avant la caméra ; « Terminer le retour »
   sans case ni rouge ; « Noter revenu » et la saisie inchangés.
6. Bilan : chaque tableau et le graphique dans un cadre qui défile,
   focalisable et nommé.

Lieux et valises FICTIFS seulement (fixtures de `test_valises.py`).
"""

from __future__ import annotations

import json
from datetime import timedelta

import pytest

from app import frequentation, valises
from app.admin_menu import ENTREES
from tests.test_jeux_rendez_vous import (  # noqa: F401 — fixtures partagées
    LUNDI, _emplacement, _jeu, _lu, _ponctuel, maintenant_fixe)
from tests.test_rendez_vous import _lieu, admin, bases, conn  # noqa: F401
from tests.test_valises import V, _partir, termine, valise  # noqa: F401

DANGER = f'<button type="submit" class="bouton bouton-danger">{valises.LIBELLE_ANNULER}</button>'


def _main(page: str) -> str:
    return page[page.index("<main"):page.index("</main>")]


def _zone(page: str) -> str:
    debut = page.index('<section class="carte adm-sensible rdv-ancre" id="actions-definitives"')
    return page[debut:page.index("</section>", debut)]


# ---------------------------------------------------------------------------
# 1. La fiche d'une sortie
# ---------------------------------------------------------------------------
def test_annuler_la_sortie_en_dernier_dans_la_zone_rouge(admin, conn, valise, maintenant_fixe):
    ident = _partir(conn, valise)
    page = _main(admin.get(f"{V}/{ident}").text)
    assert page.count("<h1") == 1 and "Actions définitives" in page
    zone = _zone(page)
    assert DANGER in zone and 'name="confirmation" value="oui" required' in zone
    assert 'id="annuler-confirmation"' in zone and 'for="annuler-confirmation"' in zone
    # Rien après la zone.
    assert "<section" not in page[page.index(zone) + len(zone):]
    # Ordre : en-tête, contenu, corriger, puis la zone.
    assert (page.index('rdv-ancre" id="contenu"') < page.index('id="corriger"')
            < page.index('id="actions-definitives"'))
    assert valises.LIBELLE_ANNULER not in page[:page.index('id="actions-definitives"')].split(
        "<h2>Corriger</h2>")[0].split("</h1>")[1].replace("annulez la sortie", "")


def test_sans_case_rien_n_est_supprime_ni_journalise(admin, conn, valise, maintenant_fixe,
                                                     _journal_isole):
    ident = _partir(conn, valise)
    r = admin.post(f"{V}/{ident}/annuler")
    assert r.status_code == 400
    zone = _zone(r.text)
    assert 'aria-invalid="true" autofocus' in zone
    assert 'role="alert" id="annuler-erreur">Cochez la case' in zone
    assert zone.index("annuler-confirmation") < zone.index("annuler-erreur\">")
    assert valises.lire(conn, ident) is not None
    texte = _journal_isole.read_text(encoding="utf-8") if _journal_isole.exists() else ""
    assert not [json.loads(l) for l in texte.splitlines() if l.strip()
                and "valise_sortie_annulee" in l]


def test_refus_controle_commence_dans_la_zone(admin, conn, valise, maintenant_fixe):
    ident = _partir(conn, valise)
    valises.scanner_retour(conn, ident, valise["azul"])
    # La zone n'est plus proposée…
    assert "actions-definitives" not in admin.get(f"{V}/{ident}").text
    # …mais un envoi venu d'un autre onglet y lit son refus, avec ou sans case.
    for data in ({"confirmation": "oui"}, {}):
        r = admin.post(f"{V}/{ident}/annuler", data=data, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].endswith("#actions-definitives")
        zone = _zone(admin.get(r.headers["location"]).text)
        assert "ne s&#39;annule plus" in zone or "ne s'annule plus" in zone
        assert "bouton-danger" not in zone
    assert valises.lire(conn, ident) is not None


def test_avec_case_la_sortie_est_annulee(admin, conn, valise, maintenant_fixe):
    ident = _partir(conn, valise)
    r = admin.post(f"{V}/{ident}/annuler", data={"confirmation": "oui"})
    assert "Sortie annulée" in _lu(r) and valises.lire(conn, ident) is None


def test_rouvrir_hors_zone_et_ordinaire(admin, conn, valise, termine, maintenant_fixe):
    page = _main(admin.get(f"{V}/{termine}").text)
    assert "actions-definitives" not in page          # sortie terminée : rien à annuler
    rouvrir = page[page.index('id="rouvrir"'):]
    assert f'class="bouton-filtrer bouton-filtrer--secondaire">{valises.LIBELLE_ROUVRIR}' in rouvrir
    assert "bouton-danger" not in page
    # Ordre : en-tête, manquants, contenu, corriger, rouvrir.
    ordre = [page.index(f'<section class="carte rdv-ancre" id="{a}"')
             for a in ("manquants", "contenu", "corriger", "rouvrir")]
    assert ordre == sorted(ordre)
    # « Retrouvé » et « Signaler » restent en un tap, nommés par leur jeu.
    assert f"{valises.LIBELLE_RETROUVE} <span class=\"sr-only\">: Dixit</span>" in page
    assert f"{valises.LIBELLE_SIGNALER} <span class=\"sr-only\">: Dixit</span>" in page


# ---------------------------------------------------------------------------
# 2. et 3. Retours et boutons principaux
# ---------------------------------------------------------------------------
def test_retours_et_boutons_principaux(admin, conn, valise, maintenant_fixe):
    ident = _partir(conn, valise)
    for chemin in (V, "/admin/rendez-vous/publier", "/admin/rendez-vous/bilan"):
        page = _main(admin.get(chemin).text)
        assert page.count(f"← {ENTREES['rdv'].libelle}") == 1, chemin
        assert "Retour à l" not in page, chemin
    liste = _main(admin.get(V).text)
    assert f'<button type="submit" class="bouton bouton-principal">{valises.LIBELLE_PARTIR}</button>' in liste
    fiche = _main(admin.get(f"{V}/{ident}").text)
    assert ('<button type="submit" class="bouton bouton-principal">Enregistrer'
            '<span class="sr-only"> la sortie</span></button>') in fiche
    assert f"← {valises.TITRE}</a>" in fiche
    # Une sortie : son lien porte le nom de la valise, à 44 px par sa classe.
    assert 'class="lien rdv-cible" href="/admin/rendez-vous/valises/' in liste


# ---------------------------------------------------------------------------
# 4. Règle de page et titres
# ---------------------------------------------------------------------------
def test_regle_de_page_et_titres(admin, conn, valise, termine, maintenant_fixe):
    autre = _emplacement(conn, "Valise 7")
    _jeu(conn, "Kingdomino", autre)
    en_cours = valises.faire_partir(conn, str(autre), LUNDI.isoformat())["id_sortie"]
    for chemin in (V, f"{V}/{termine}", f"{V}/{en_cours}", f"{V}/{en_cours}/retour",
                   "/admin/rendez-vous/publier", "/admin/rendez-vous/bilan"):
        page = admin.get(chemin).text
        assert _main(page).count("<h1") == 1, chemin
    assert f"<h1>{ENTREES['valises'].libelle}</h1>" in admin.get(V).text
    bilan = admin.get("/admin/rendez-vous/bilan").text
    assert f"<h1>{ENTREES['bilan'].libelle}</h1>" in bilan
    assert "contenu-large" in bilan[bilan.index("<main"):bilan.index(">", bilan.index("<main"))]
    # Les liens vers le bilan portent le nom du menu.
    assert f">{ENTREES['bilan'].libelle}</a>" in _main(admin.get("/admin/rendez-vous").text)
    # « Communication » (« Programme du mois » jusqu'au lot menu-admin-1),
    # entrée du menu depuis le 2026-12-16 : titre et lien du calendrier lus
    # dans le menu.
    publier = admin.get(ENTREES["publier"].url).text
    assert f"<h1>{ENTREES['publier'].libelle}</h1>" in publier
    assert (f'href="{ENTREES["publier"].url}">{ENTREES["publier"].libelle}</a>'
            in _main(admin.get("/admin/rendez-vous").text))


def test_les_regles_de_44_px_sont_dans_la_feuille(admin):
    css = admin.get("/static/css/style.css").text
    for regle in (".page-cibles .bouton-filtrer,", ".page-cibles .rdv-cible { min-width: 44px; }",
                  ".rdv-raccourcis a {", ".kit-format {"):
        assert regle in css, regle


# ---------------------------------------------------------------------------
# 5. L'écran de retour
# ---------------------------------------------------------------------------
def test_ecran_de_retour_rien_avant_la_camera(admin, conn, valise, maintenant_fixe):
    ident = _partir(conn, valise)
    page = _main(admin.get(f"{V}/{ident}/retour").text)
    avant = page[page.index("<h1"):page.index('class="scanner-cadre"')]
    # Le titre, l'avancée et sa barre, le statut de la caméra : rien d'autre.
    assert "<section" not in avant and "<form" not in avant and "<a " not in avant
    assert avant.count("<p") == 2 and 'class="valise-avancee" role="status"' in avant
    terminer = page[page.index('id="terminer"'):]
    terminer = terminer[:terminer.index("</section>")]
    assert "bouton-danger" not in terminer and 'type="checkbox"' not in terminer
    assert '<button type="submit" class="bouton-filtrer"' in terminer
    assert f">{valises.LIBELLE_TERMINER}</button>" in terminer
    # La saisie de secours vient avant la liste qui reste, puis « Terminer ».
    assert page.index('/retour/saisie') < page.index('id="reste"') < page.index('id="terminer"')
    # « Noter revenu » en un envoi.
    r = admin.get(f"{V}/{ident}/retour/saisie", params={"code": valise["azul"]})
    assert ": revenu." in _lu(r)


# ---------------------------------------------------------------------------
# 6. Le bilan
# ---------------------------------------------------------------------------
def test_bilan_tableaux_dans_un_cadre_qui_defile(admin, conn, maintenant_fixe):
    lieu = _lieu(conn)
    for semaines in (2, 6, 10):
        r = _ponctuel(conn, LUNDI - timedelta(weeks=semaines), id_lieu=lieu)
        frequentation.saisir(conn, r, "12", "3")
    page = _main(admin.get("/admin/rendez-vous/bilan").text)
    assert page.count('<table class="rdv-tableau">') >= 3
    assert page.count('<table class="rdv-tableau">') == page.count(
        '<div class="rdv-tableau-defile" tabindex="0" role="region" aria-label="')
    assert '<div class="graph-defile" tabindex="0" role="region" aria-label="' in page
    assert "admin-table--cartes" not in page
    # Le bandeau d'ordinateur (arbitrage 5 de la série) : page marquée.
    assert ENTREES["bilan"].ordinateur
