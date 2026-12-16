"""
Série admin, lot 11 — fin du groupe « Données » et pages restées hors série.

1. Gagnants des tournois et Responsables et consignes (deux portes de données
   personnelles) : titre égal à `admin_menu.ENTREES` ; plus de « ← Tableau
   de bord » (le fil y mène) ; les trois purges en dernier, dans la zone
   « Actions définitives », en liens `.adm-bouton-danger` terminés par « … »
   avec leur nombre ; aucune zone quand rien n'est enregistré ; des nombres,
   jamais un pseudo, un nom ni un texte de consigne.
2. Connexion : « Se connecter » en bouton principal ; sans session, ni fil,
   ni bandeau latéral, ni cadre ; un mauvais mot de passe garde le refus lié
   au champ (`aria-describedby`, `aria-invalid`) sans rien dire de plus ;
   `suite` toujours filtrée.

La libération des QR éphémères est gardée dans `test_liberer_ephemeres.py`.
Pseudos, responsables et consignes FICTIFS seulement.
"""

from __future__ import annotations

import re
from html import unescape
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.admin_menu import ENTREES
from app.services import FUSEAU_LOCAL
from tests.test_gagnant import _a_la_date, bureau  # noqa: F401 — fixtures partagées
from tests.test_import_programme import (  # noqa: F401
    MOT_DE_PASSE, anonyme, client, conn)
from tests.test_responsables_consigne import CONS, RESP, _dans, _edition_du_jour, _seance
from tests.test_tournoi_annule import benevole, visiteur  # noqa: F401

PAGES = {"palmares": ("/admin/palmares", "gagnants"),
         "interne": ("/admin/organisation-interne", "séances")}
LIBELLES = ("Purger les éditions passées", "Purger l'édition en cours", "Tout purger")
PSEUDOS = ("Pseudo-Fictif-Passe-QX9", "Pseudo-Fictif-Ici-QX9")


def _main(page: str) -> str:
    return page[page.index("<main"):page.index("</main>")]


def _zone(page: str) -> str:
    debut = page.index('<section class="carte adm-sensible" id="actions-definitives"')
    return page[debut:page.index("</section>", debut)]


@pytest.fixture
def semees(conn):
    """Deux gagnants (édition en cours, édition passée) et deux séances qui
    portent responsables et consigne (mêmes éditions)."""
    _edition_du_jour()  # les séances suivent l'horloge réelle : la date aussi
    jour = datetime.now(FUSEAU_LOCAL).date()
    _a_la_date(conn, jour - timedelta(days=365), PSEUDOS[0])
    _a_la_date(conn, jour, PSEUDOS[1])
    _seance(conn, titre="Initiation")
    _seance(conn, titre="Vieille", quand=_dans(jours=-60))


# ---------------------------------------------------------------------------
# 1. Pages de données
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("cle", PAGES)
def test_titre_egal_au_menu_et_aucun_retour_en_doublon(client, semees, cle):
    url, _ = PAGES[cle]
    r = client.get(url)
    libelle = ENTREES[cle].libelle
    assert f"<title>{libelle} — Administration" in r.text
    page = _main(r.text)
    assert page.count("<h1") == 1 and f"<h1>{libelle}</h1>" in page
    cartes = page[page.index("<section"):page.rindex("</section>")]
    assert "Tableau de bord" not in cartes and 'href="/admin"' not in cartes


@pytest.mark.parametrize("cle", PAGES)
def test_purges_en_dernier_dans_la_zone_rouge(client, semees, cle):
    url, _ = PAGES[cle]
    page = _main(client.get(url).text)
    zone = _zone(page)
    assert 'aria-labelledby="adm-definitif"' in zone
    assert '<h2 id="adm-definitif">Actions définitives</h2>' in zone
    liens = re.findall(r'<a class="adm-bouton-danger" href="([^"]+)">([^<]+)</a>', zone)
    assert [unescape(lib).rsplit(" (", 1)[0] for _, lib in liens] == list(LIBELLES)
    for (href, lib), grain in zip(liens, ("passees", "en_cours", "toutes")):
        assert href == f"{url}/purger?grain={grain}"
        assert re.fullmatch(r".+ \(\d+\)…", lib), lib
    assert "Tout purger (2)…" in zone
    # Rien après la zone ; aucune purge hors d'elle.
    assert "<section" not in page[page.index(zone) + len(zone):]
    avant = page[:page.index(zone)]
    assert "/purger" not in avant and "bouton-secondaire" not in avant
    # Le texte qui explique reste au-dessus.
    if cle == "interne":
        assert "Ce sont souvent des prénoms" in avant


@pytest.mark.parametrize("cle", PAGES)
def test_pas_de_zone_quand_rien_n_est_enregistre(client, cle):
    page = _main(client.get(PAGES[cle][0]).text)
    assert "adm-sensible" not in page and "Actions définitives" not in page
    assert "/purger" not in page and "<em>Aucun" in page


@pytest.mark.parametrize("cle", PAGES)
def test_des_nombres_jamais_un_nom(client, semees, cle):
    page = client.get(PAGES[cle][0]).text
    for texte in (*PSEUDOS, RESP, CONS):
        assert texte not in page, texte
    # Pages de confirmation : même règle.
    for grain in ("passees", "en_cours", "toutes"):
        confirmation = client.get(f"{PAGES[cle][0]}/purger?grain={grain}").text
        assert not any(t in confirmation for t in (*PSEUDOS, RESP, CONS))
        assert '<button type="submit" class="bouton bouton-danger">Purger</button>' in confirmation
        assert f'<a class="lien lieux-cible" href="{PAGES[cle][0]}">Annuler</a>' in confirmation


@pytest.mark.parametrize("cle", PAGES)
def test_message_apres_purge_en_tete(client, semees, cle):
    url = PAGES[cle][0]
    r = client.post(f"{url}/purger", data={"grain": "toutes", "confirmation": "oui"})
    page = _main(r.text)
    statut = page.index('role="status"')
    assert page.index("</h1>") < statut < page.index("<ul>")
    assert "adm-sensible" not in page          # plus rien à purger


@pytest.mark.parametrize("cle", PAGES)
def test_purge_sans_case_garde_le_refus_sous_la_case(client, semees, cle):
    r = client.post(f"{PAGES[cle][0]}/purger", data={"grain": "toutes"})
    assert r.status_code == 400
    page = _main(r.text)
    assert 'aria-invalid="true" aria-describedby="confirmation-erreur" autofocus' in page
    assert page.index('name="confirmation"') < page.index('id="confirmation-erreur" role="alert"')


# ---------------------------------------------------------------------------
# 2. Connexion
# ---------------------------------------------------------------------------
def _sans_session(anonyme):
    from app.main import app
    return TestClient(app)


def test_connexion_bouton_principal_et_aucun_cadre(anonyme):
    c = _sans_session(anonyme)
    r = c.get("/admin")
    page = _main(r.text)
    assert '<button type="submit" class="bouton bouton-principal">Se connecter</button>' in page
    assert "bouton-filtrer" not in page
    for classe in ("adm-lateral", "adm-fil", "adm-cadre", "adm-ordinateur", "adm-tuiles"):
        assert f'class="{classe}' not in r.text, classe
    # Aucun lien vers une page de l'administration, dans la page ni ailleurs.
    for e in ENTREES.values():
        if e.url.startswith("/admin/"):
            assert f'href="{e.url}"' not in r.text, e.url
    # Le champ garde son étiquette visible, son nom et son focus.
    # « Mot de passe » dans tous les cas depuis le lot bureau-1 : le mot de
    # passe saisi, admin ou bureau, décide du niveau.
    assert '<label for="mot_de_passe">Mot de passe</label>' in page
    assert re.search(r'<input type="password" id="mot_de_passe" name="mot_de_passe" autofocus\b',
                     page)


def test_mauvais_mot_de_passe_refus_lie_au_champ_rien_de_plus(anonyme):
    c = _sans_session(anonyme)
    r = c.post("/admin/login", data={"mot_de_passe": "pas-le-bon", "suite": "/admin/jeux"})
    assert r.status_code == 403
    page = _main(r.text)
    assert '<p class="resultat resultat-attention" id="connexion-erreur">Mot de passe incorrect.</p>' in page
    assert 'aria-describedby="connexion-erreur"' in page and 'aria-invalid="true"' in page
    # Le mot de passe saisi n'est jamais renvoyé ; la suite filtrée, si.
    assert "pas-le-bon" not in r.text and 'value="pas-le-bon"' not in r.text
    assert '<input type="hidden" name="suite" value="/admin/jeux">' in page
    assert 'class="adm-lateral' not in r.text and 'class="adm-fil' not in r.text


def test_suite_toujours_filtree(anonyme):
    c = _sans_session(anonyme)
    for suite in ("https://exemple.org/admin", "//exemple.org", "/catalogue"):
        r = c.get("/admin", params={"suite": suite})
        assert 'name="suite"' not in r.text, suite
    r = c.post("/admin/login", data={"mot_de_passe": MOT_DE_PASSE, "suite": "//exemple.org"},
               follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin"
