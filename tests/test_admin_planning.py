"""
Série admin, lot 12 — le planning bénévole côté bureau.

1. Purger une édition : page de confirmation (GET sans écriture), POST sans
   case refusé (400, rien d'effacé ni de journalisé), avec case : la purge
   d'avant. Des nombres, jamais un nom de bénévole.
2. Supprimer un poste, un créneau : même motif, page commune.
3. Générer le planning : immédiat sans affectation libre ; sinon la case du
   formulaire, refus en 400 sans elle.
4. Fermer le questionnaire et le planning de démonstration : immédiats.
5. Grille : cadres focalisables nommés, état de chaque case en mots.
6. Liste : titre du menu, aucun retour en doublon ; sommaire et zone
   définitive en dernier sur la gestion et le créneau.
"""

from __future__ import annotations

import json
import re

import pytest

from app.admin_menu import ENTREES
from tests.conftest import CONFIRMER_ENVOI

NOMS = ("Bénévole-Fictif-Alpha", "Bénévole-Fictif-Beta", "Bénévole-Fictif-Gamma")
CONTACT = "contact-fictif@exemple.invalid"


@pytest.fixture
def client(tmp_path, monkeypatch, _journal_isole):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "pret.db"))
    monkeypatch.setenv("TOURNOI_DATABASE_PATH", str(tmp_path / "tournoi.db"))
    monkeypatch.setenv("PLANNING_DATABASE_PATH", str(tmp_path / "planning.db"))
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    from app import db
    from app.planning import db as pdb
    from app.tournoi import db as tdb

    monkeypatch.setattr(db, "get_database_path", lambda: tmp_path / "pret.db")
    monkeypatch.setattr(tdb, "get_database_path", lambda: tmp_path / "tournoi.db")
    monkeypatch.setattr(pdb, "get_database_path", lambda: tmp_path / "planning.db")
    db.init_db()
    tdb.init_db()
    pdb.init_db()
    from fastapi.testclient import TestClient

    from app.main import app
    c = TestClient(app)
    c.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    return c


def _conn():
    from app.planning.db import get_connection
    return get_connection()


@pytest.fixture
def edition():
    """Une édition : deux postes, deux créneaux, besoins, trois bénévoles
    fictifs, un brouillon généré (affectations non verrouillées)."""
    from app.planning import services as ps
    c = _conn()
    try:
        ev = ps.creer_evenement(c, "Édition de test")
        accueil = ps.ajouter_poste(c, ev, "Accueil")
        bar = ps.ajouter_poste(c, ev, "Bar")
        matin = ps.ajouter_creneau(c, ev, "Samedi", "2026-09-12T10:00", "2026-09-12T12:00")
        aprem = ps.ajouter_creneau(c, ev, "Samedi", "2026-09-12T14:00", "2026-09-12T16:00")
        for cr in (matin, aprem):
            ps.definir_besoin(c, cr, accueil, 1)
            ps.definir_besoin(c, cr, bar, 2)
        for nom in NOMS:
            ps.enregistrer_souhaits(c, ev, nom, contact=CONTACT, dispos={matin, aprem},
                                    preferences={accueil: "prefere"})
        ps.changer_etat(c, ev, "brouillon")
        ps.prefiller(c, ev)
        return {"ev": ev, "accueil": accueil, "bar": bar, "matin": matin, "aprem": aprem}
    finally:
        c.close()


def _main(page: str) -> str:
    return page[page.index("<main"):page.index("</main>")]


def _actions(journal, action=None):
    if not journal.exists():
        return []
    lignes = [json.loads(l) for l in journal.read_text(encoding="utf-8").splitlines() if l.strip()]
    return [l for l in lignes if action is None or l["action"] == action]


def _compte(sql, *params):
    c = _conn()
    try:
        return c.execute(sql, params).fetchone()[0]
    finally:
        c.close()


# ---------------------------------------------------------------------------
# 1. Purge
# ---------------------------------------------------------------------------
def test_purge_page_de_confirmation_sans_nom_et_sans_ecriture(client, edition, _journal_isole):
    ev = edition["ev"]
    avant = _actions(_journal_isole)
    r = client.get(f"/planning/admin/{ev}/purger")
    assert r.status_code == 200
    page = _main(r.text)
    assert "<h1>Purger « Édition de test »</h1>" in page
    assert "3 réponses de bénévoles" in page
    assert re.search(r"\d+ affectations", page)
    assert "jours" in page and "ne touche pas les archives" in page
    assert 'class="bouton bouton-danger"' in page and 'name="confirmation" value="oui"' in page
    assert f'href="/planning/admin/{ev}">Annuler' in page
    for nom in NOMS:
        assert nom not in page
    assert CONTACT not in page
    assert _compte("SELECT COUNT(*) FROM benevoles") == 3
    assert _actions(_journal_isole) == avant


def test_purge_sans_case_refusee_rien_efface_rien_journalise(client, edition, _journal_isole):
    ev = edition["ev"]
    r = client.post(f"/planning/admin/{ev}/purger", follow_redirects=False)
    assert r.status_code == 400
    page = _main(r.text)
    assert 'role="alert"' in page and 'aria-invalid="true"' in page
    for nom in NOMS:
        assert nom not in page
    assert _compte("SELECT COUNT(*) FROM benevoles") == 3
    assert _compte("SELECT COUNT(*) FROM evenements") == 1
    assert _actions(_journal_isole, "planning_purge") == []
    # Toute autre valeur que « oui » vaut refus.
    assert client.post(f"/planning/admin/{ev}/purger", data={"confirmation": "1"}).status_code == 400
    assert _compte("SELECT COUNT(*) FROM benevoles") == 3


def test_purge_confirmee_efface_et_journalise_le_nom_de_l_edition(client, edition, _journal_isole):
    ev = edition["ev"]
    r = client.post(f"/planning/admin/{ev}/purger", data=CONFIRMER_ENVOI, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/planning/admin?msg=")
    assert _compte("SELECT COUNT(*) FROM evenements") == 0
    assert _compte("SELECT COUNT(*) FROM benevoles") == 0
    assert _compte("SELECT COUNT(*) FROM affectations") == 0
    ligne = _actions(_journal_isole, "planning_purge")[-1]
    assert ligne["objet"] == "Édition de test"
    for nom in NOMS:
        assert nom not in json.dumps(ligne)
    liste = client.get(r.headers["location"]).text
    assert 'role="status"' in liste and "Planning « Édition de test » purgé." in liste


def test_purge_d_une_edition_disparue_ramene_a_la_liste_sans_journal(client, _journal_isole):
    for methode in (client.get, lambda u, **kw: client.post(u, data=CONFIRMER_ENVOI, **kw)):
        r = methode("/planning/admin/999/purger", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/planning/admin?msg=")
    assert _actions(_journal_isole, "planning_purge") == []


def test_la_purge_vit_en_dernier_dans_la_zone_definitive(client, edition):
    ev = edition["ev"]
    page = _main(client.get(f"/planning/admin/{ev}").text)
    zone = page.index('<section class="carte adm-sensible" id="actions-definitives"')
    assert page.index('id="reponses"') < zone
    assert "<section" not in page[zone + 10:]
    lien = f'<a class="adm-bouton-danger" href="/planning/admin/{ev}/purger">🗑️ Purger cet événement…</a>'
    assert lien in page[zone:]
    assert f'action="/planning/admin/{ev}/purger"' not in page


# ---------------------------------------------------------------------------
# 2. Supprimer un poste, un créneau
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("objet", ["poste", "creneau"])
def test_suppression_confirmee_page_commune(client, edition, _journal_isole, objet):
    ev = edition["ev"]
    ident = edition["bar"] if objet == "poste" else edition["matin"]
    colonne = "id_poste" if objet == "poste" else "id_creneau"
    url = f"/planning/admin/{ev}/{objet}/{ident}/supprimer"
    affectees = _compte(f"SELECT COUNT(*) FROM affectations WHERE {colonne} = ?", ident)
    assert affectees > 0
    avant = _actions(_journal_isole)

    page = _main(client.get(url).text)
    titre = "Supprimer le poste « Bar »" if objet == "poste" else "Supprimer le créneau Samedi 10:00–12:00"
    assert f"<h1>{titre}</h1>" in page
    assert f"{affectees} affectation" in page and "2 cases à besoin" in page
    assert 'class="bouton bouton-danger"' in page
    for nom in NOMS:
        assert nom not in page

    r = client.post(url)
    assert r.status_code == 400 and 'role="alert"' in r.text
    assert _compte(f"SELECT COUNT(*) FROM affectations WHERE {colonne} = ?", ident) == affectees
    assert _actions(_journal_isole) == avant

    r = client.post(url, data=CONFIRMER_ENVOI, follow_redirects=False)
    assert r.status_code == 303
    table = "postes" if objet == "poste" else "creneaux"
    assert _compte(f"SELECT COUNT(*) FROM {table} WHERE {colonne} = ?", ident) == 0
    assert _compte(f"SELECT COUNT(*) FROM affectations WHERE {colonne} = ?", ident) == 0
    assert _compte(f"SELECT COUNT(*) FROM besoins WHERE {colonne} = ?", ident) == 0
    assert _actions(_journal_isole) == avant
    # Déjà supprimé : retour à la gestion avec une phrase, rien d'autre.
    r = client.get(url, follow_redirects=False)
    assert r.status_code == 303 and "introuvable" in r.headers["location"].replace("%20", " ")


def test_un_poste_d_une_autre_edition_n_est_pas_supprime(client, edition):
    from app.planning import services as ps
    c = _conn()
    try:
        autre = ps.creer_evenement(c, "Autre")
    finally:
        c.close()
    r = client.post(f"/planning/admin/{autre}/poste/{edition['bar']}/supprimer",
                    data=CONFIRMER_ENVOI, follow_redirects=False)
    assert r.status_code == 303
    assert _compte("SELECT COUNT(*) FROM postes WHERE id_poste = ?", edition["bar"]) == 1


def test_les_croix_deviennent_des_liens_nommes(client, edition):
    ev = edition["ev"]
    page = _main(client.get(f"/planning/admin/{ev}").text)
    assert "pl-x" not in page and "confirm(" not in page and "onsubmit" not in page
    assert (f'href="/planning/admin/{ev}/poste/{edition["bar"]}/supprimer">Supprimer'
            '<span class="sr-only"> le poste « Bar »</span>…</a>') in page
    assert (f'href="/planning/admin/{ev}/creneau/{edition["matin"]}/supprimer">Supprimer'
            '<span class="sr-only"> le créneau Samedi 10:00–12:00</span>…</a>') in page


def test_le_creneau_porte_sa_suppression_en_zone_definitive_en_dernier(client, edition):
    ev, cr = edition["ev"], edition["matin"]
    page = _main(client.get(f"/planning/admin/{ev}/creneau/{cr}/editer").text)
    assert 'class="contenu adm-page-jeu"' in client.get(f"/planning/admin/{ev}/creneau/{cr}/editer").text
    zone = page.index('id="actions-definitives"')
    assert page.index('class="bouton bouton-principal">Enregistrer') < zone
    assert f'class="adm-bouton-danger" href="/planning/admin/{ev}/creneau/{cr}/supprimer"' in page[zone:]
    assert "<section" not in page[zone:] and "confirm(" not in page


# ---------------------------------------------------------------------------
# 3. Générer le planning
# ---------------------------------------------------------------------------
def test_generer_immediat_sans_affectation_libre(client, _journal_isole):
    from app.planning import services as ps
    c = _conn()
    try:
        ev = ps.creer_evenement(c, "Vierge")
    finally:
        c.close()
    page = client.get(f"/planning/admin/{ev}").text
    assert 'name="confirmation"' not in page[page.index('id="generer"'):page.index('id="grille"')]
    r = client.post(f"/planning/admin/{ev}/prefiller", follow_redirects=False)
    assert r.status_code == 303
    assert _actions(_journal_isole, "planning_genere")


def test_generer_demande_la_case_s_il_y_a_des_affectations_libres(client, edition, _journal_isole):
    ev = edition["ev"]
    libres = _compte("SELECT COUNT(*) FROM affectations WHERE verrouille = 0")
    assert libres > 1
    page = client.get(f"/planning/admin/{ev}").text
    section = page[page.index('id="generer"'):page.index('id="grille"')]
    assert f"Je recalcule les {libres} affectations non verrouillées" in section
    assert 'class="bouton bouton-principal">⚙️ Générer le planning' in section
    assert "required" not in section             # le serveur refuse, pas une bulle muette

    r = client.post(f"/planning/admin/{ev}/prefiller")
    assert r.status_code == 400
    section = r.text[r.text.index('id="generer"'):r.text.index('id="grille"')]
    assert 'role="alert"' in section and 'aria-invalid="true" autofocus' in section
    assert _actions(_journal_isole, "planning_genere") == []

    r = client.post(f"/planning/admin/{ev}/prefiller", data=CONFIRMER_ENVOI, follow_redirects=False)
    assert r.status_code == 303
    assert len(_actions(_journal_isole, "planning_genere")) == 1


# ---------------------------------------------------------------------------
# 4. Gestes immédiats
# ---------------------------------------------------------------------------
def test_fermer_le_questionnaire_est_immediat_et_dit_comment_rouvrir(client, _journal_isole):
    from app.planning import services as ps
    c = _conn()
    try:
        ev = ps.creer_evenement(c, "Collecte")
    finally:
        c.close()
    page = _main(client.get(f"/planning/admin/{ev}").text)
    assert "🔒 Fermer le questionnaire" in page and "confirm(" not in page
    r = client.post(f"/planning/admin/{ev}/etat", data={"etat": "brouillon"})
    assert r.status_code == 200
    assert 'role="status"' in r.text and "« ↩ Rouvrir la collecte »" in r.text
    assert "↩ Rouvrir la collecte</button>" in r.text
    assert _actions(_journal_isole, "planning_questionnaire_ferme")


def test_planning_de_demonstration_immediat(client):
    page = _main(client.get("/planning/admin").text)
    assert "confirm(" not in page and "Créer un planning de démonstration" in page
    r = client.post("/planning/admin/demo", follow_redirects=False)
    assert r.status_code == 303


# ---------------------------------------------------------------------------
# 5. Grille
# ---------------------------------------------------------------------------
def test_grille_dans_des_cadres_focalisables_nommes_et_etats_en_mots(client, edition):
    ev = edition["ev"]
    page = _main(client.get(f"/planning/admin/{ev}").text)
    grille = page[page.index('id="grille"'):page.index('id="reponses"')]
    assert '<div class="defile-cadre" tabindex="0" role="region" aria-label="Grille du Samedi">' in grille
    assert "pl-scroll" not in page
    liens = re.findall(r'<a class="pl-case-lien".*?</a>', grille, re.S)
    assert len(liens) == 4
    mots = ("en manque", "incomplet", "complet", "trop de monde")
    for lien in liens:
        assert any(f'<span class="sr-only"> — {m}</span>' in lien for m in mots), lien
        assert '<span class="sr-only">' in lien and ", Samedi " in lien
    assert '<th scope="col">Horaire</th>' in grille and '<th scope="row" class="pl-horaire">' in grille
    assert '<span class="sr-only">Modifier le créneau du Samedi </span>10:00–12:00' in grille


@pytest.mark.parametrize("ajout, mot", [(0, "en manque"), (1, "incomplet"), (2, "complet"), (3, "trop de monde")])
def test_chaque_etat_a_son_mot(client, edition, ajout, mot):
    from app.planning import services as ps
    ev, cr, bar = edition["ev"], edition["aprem"], edition["bar"]
    c = _conn()
    try:
        c.execute("DELETE FROM affectations")
        c.commit()
        benevoles = ps.lister_benevoles(c, ev)
        for b in benevoles[:ajout]:
            ps.affecter(c, cr, bar, b["id_benevole"])
    finally:
        c.close()
    page = client.get(f"/planning/admin/{ev}").text
    lien = re.search(rf'href="/planning/admin/{ev}/case/{cr}/{bar}">(.*?)</a>', page, re.S)[1]
    assert f"{ajout}/2" in lien and f"— {mot}</span>" in lien


# ---------------------------------------------------------------------------
# 6. Liste, case, ordre
# ---------------------------------------------------------------------------
def test_liste_titre_du_menu_sans_retour_en_doublon(client, edition):
    r = client.get("/planning/admin")
    libelle = ENTREES["planning"].libelle
    page = _main(r.text)
    assert page.count("<h1") == 1 and f"<h1>{libelle}</h1>" in page
    assert f"<title>{libelle} — Administration" in r.text
    cartes = page[page.index("<section"):]
    assert "Retour à l'administration" not in cartes and 'href="/admin"' not in cartes
    assert 'class="contenu adm-page-jeu"' in r.text
    assert 'class="bouton bouton-principal">Créer</button>' in page


def test_gestion_sommaire_et_ordre(client, edition):
    ev = edition["ev"]
    r = client.get(f"/planning/admin/{ev}")
    assert 'class="contenu contenu-large adm-page-jeu"' in r.text
    page = _main(r.text)
    assert '<nav class="adm-sommaire" aria-label="Sur cette page">' in page
    ordre = [page.index(f'id="{a}"') for a in
             ("trame", "besoins", "generer", "grille", "reponses", "actions-definitives")]
    assert ordre == sorted(ordre)
    for ancre in ("trame", "besoins", "generer", "grille", "reponses", "actions-definitives"):
        assert f'href="#{ancre}"' in page
    assert "&nbsp;·&nbsp;" not in page
    assert page.count("<h1") == 1


def test_trame_ouverte_tant_qu_elle_est_vide(client, edition):
    from app.planning import services as ps
    c = _conn()
    try:
        vide = ps.creer_evenement(c, "Vide")
    finally:
        c.close()
    def repli(ev):
        page = client.get(f"/planning/admin/{ev}").text
        return re.search(r'id="trame">\s*<details( open)?>', page)[1]
    assert repli(vide) == " open" and repli(edition["ev"]) is None


def test_case_gestes_nommes_par_le_benevole(client, edition):
    ev, cr, acc = edition["ev"], edition["matin"], edition["accueil"]
    r = client.get(f"/planning/admin/{ev}/case/{cr}/{acc}")
    assert 'class="contenu adm-page-jeu"' in r.text
    page = _main(r.text)
    nom = re.search(r'<span class="pl-nom ?">([^<]+)</span>', page)[1]
    assert nom in NOMS
    assert f'Remplacer<span class="sr-only"> {nom}</span></button>' in page
    assert f'verrouiller<span class="sr-only"> {nom}</span></button>' in page
    assert f'Retirer<span class="sr-only"> {nom} de cette case</span></button>' in page
    assert f'<label class="sr-only" for="remplacer-' in page
    assert f'href="/planning/admin/{ev}#grille">← Retour à la grille</a>' in page
    # Aucun nom dans une adresse.
    for nom in NOMS:
        assert not re.search(rf'href="[^"]*{re.escape(nom)}', page)
