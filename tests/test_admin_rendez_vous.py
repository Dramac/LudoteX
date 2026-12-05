"""
Série admin, lot 9 — les rendez-vous : agenda, fiche d'un rendez-vous,
réguliers, lieux.

1. Archiver un régulier passe par une page de confirmation sans JavaScript
   (le dernier confirm() de l'administration) : le GET et le POST sans case
   n'écrivent ni ne journalisent rien ; avec la case, le geste d'avant.
2. Plus aucun confirm( dans les gabarits de l'administration.
3. Fiche : sommaire nommé, ordre du soir, « Supprimer » rouge en dernier dans
   la zone définitive, case gardée ; « Annuler » hors de la zone.
4. Le compteur et « joué » restent des POST en un tap, sans case.
5. Lieux : ▲ ▼ et actions nommés par lieu, règle de 44 px de la page.
"""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

import pytest

from app import jeux_rendez_vous as jeux, rendez_vous
from tests.test_jeux_rendez_vous import (  # noqa: F401 — fixtures partagées
    LUNDI, _jeu, _notes, maintenant_fixe, soiree)
from tests.test_rendez_vous import _lieu, _regulier, admin, bases, conn  # noqa: F401

GABARITS = Path(__file__).resolve().parent.parent / "app" / "templates"


def _contenu(page: str) -> str:
    """Le <main> d'une page : le script de base.html cite « onsubmit » en commentaire."""
    return page[page.index("<main"):page.index("</main>")]


def _sans_commentaires(texte: str) -> str:
    """Le gabarit sans ses commentaires Jinja (qui citent « confirm() »)."""
    return re.sub(r"\{#.*?#\}", "", texte, flags=re.S)


@pytest.fixture
def regulier(conn, maintenant_fixe):
    """Un régulier du mardi, actif, avec ses rendez-vous des trois mois."""
    ident, _ = _regulier(conn, _lieu(conn), jour=LUNDI, jour_semaine=1)
    return ident


def _futurs(conn, ident):
    return conn.execute("SELECT COUNT(*) FROM rendez_vous WHERE id_regulier = ? AND date > ?",
                        (ident, LUNDI.isoformat())).fetchone()[0]


def _actif(conn, ident):
    return conn.execute("SELECT actif FROM rendez_vous_reguliers WHERE id_regulier = ?",
                        (ident,)).fetchone()[0]


# ---------------------------------------------------------------------------
# 1. Archiver un régulier
# ---------------------------------------------------------------------------
def test_get_de_l_archivage_n_ecrit_ni_ne_journalise_rien(_journal_isole, admin, conn,
                                                           regulier):
    avant = _futurs(conn, regulier)
    assert avant > 10
    r = admin.get(f"/admin/rendez-vous/reguliers/{regulier}/archiver")
    assert r.status_code == 200
    assert "Archiver « Soirées au Bar du Coin »" in r.text
    assert f"{avant} rendez-vous" in r.text and "seront retirés" in r.text
    assert 'name="confirmation" value="oui"' in r.text
    assert 'class="bouton bouton-danger"' in r.text
    assert "onsubmit" not in _contenu(r.text)
    assert _actif(conn, regulier) == 1 and _futurs(conn, regulier) == avant
    assert "regulier_archive" not in _journal_isole.read_text(encoding="utf-8") \
        if _journal_isole.exists() else True


def test_post_sans_case_rend_la_page_et_ne_fait_rien(_journal_isole, admin, conn, regulier):
    avant = _futurs(conn, regulier)
    for data in ({}, {"confirmation": ""}, {"confirmation": "non"}):
        r = admin.post(f"/admin/rendez-vous/reguliers/{regulier}/archiver", data=data,
                       follow_redirects=False)
        assert r.status_code == 400
        assert 'role="alert"' in r.text and "rien n&#39;a été archivé" in r.text
        assert 'aria-invalid="true"' in r.text and "autofocus" in r.text
    assert _actif(conn, regulier) == 1 and _futurs(conn, regulier) == avant
    journal = _journal_isole.read_text(encoding="utf-8") if _journal_isole.exists() else ""
    assert "regulier_archive" not in journal


def test_post_avec_case_archive_comme_avant(_journal_isole, admin, conn, regulier):
    # Un rendez-vous retouché (annulé) reste ; les autres à venir partent.
    garde = conn.execute("SELECT id_rendez_vous FROM rendez_vous WHERE id_regulier = ? "
                         "AND date > ? ORDER BY date", (regulier, LUNDI.isoformat())).fetchone()[0]
    rendez_vous.annuler(conn, garde, "")
    page = admin.get(f"/admin/rendez-vous/reguliers/{regulier}/archiver").text
    assert "1 rendez-vous que vous avez retouché reste" in page
    r = admin.post(f"/admin/rendez-vous/reguliers/{regulier}/archiver",
                   data={"confirmation": "oui"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/admin/rendez-vous?ok=")
    assert _actif(conn, regulier) == 0
    assert _futurs(conn, regulier) == 1 and rendez_vous.lire(conn, garde) is not None
    assert "regulier_archive" in _journal_isole.read_text(encoding="utf-8")
    # Déjà archivé : la confirmation ne s'affiche plus, rien ne s'écrit.
    r = admin.get(f"/admin/rendez-vous/reguliers/{regulier}/archiver", follow_redirects=False)
    assert r.status_code == 303 and "ok=rien" in r.headers["location"]


def test_la_confirmation_dit_ce_que_reactiver_ne_rend_pas(admin, conn, regulier):
    # Un emplacement ajouté à un rendez-vous à venir part avec lui (CASCADE) :
    # « Réactiver » recrée la date, pas l'ajout. D'où le bouton rouge.
    emplacement = rendez_vous.services.creer_emplacement_rangement(conn, "Valise 2")
    futur = conn.execute("SELECT id_rendez_vous FROM rendez_vous WHERE id_regulier = ? "
                         "AND date > ? ORDER BY date", (regulier, LUNDI.isoformat())).fetchone()[0]
    jeux.ajouter_emplacement(conn, futur, emplacement)
    page = admin.get(f"/admin/rendez-vous/reguliers/{regulier}/archiver").text
    assert "1 de ces rendez-vous a" in page and "ces ajouts partent avec eux" in page
    assert rendez_vous.bilan_archivage(conn, regulier, jour=LUNDI)["avec_ajouts"] == 1
    admin.post(f"/admin/rendez-vous/reguliers/{regulier}/archiver", data={"confirmation": "oui"})
    admin.post(f"/admin/rendez-vous/reguliers/{regulier}/reactiver")
    assert _actif(conn, regulier) == 1 and _futurs(conn, regulier) > 10
    assert conn.execute("SELECT COUNT(*) FROM rendez_vous_emplacements").fetchone()[0] == 0


def test_regulier_disparu_ramene_a_l_accueil(admin, conn, maintenant_fixe):
    # GET et POST sans case : la phrase « n'existe plus » ; POST avec case :
    # « Rien n'a changé » (geste d'avant le lot, inchangé). Jamais d'erreur brute.
    for methode, data, code in (("GET", None, "disparu"), ("POST", {}, "disparu"),
                                ("POST", {"confirmation": "oui"}, "rien")):
        r = admin.request(methode, "/admin/rendez-vous/reguliers/999/archiver",
                          data=data, follow_redirects=False)
        assert r.status_code == 303 and f"ok={code}" in r.headers["location"]


def test_ligne_d_un_regulier_une_action_visible_archiver_replie_en_dernier(admin, conn,
                                                                           regulier):
    page = _contenu(admin.get("/admin/rendez-vous").text)
    bloc = page[page.index("<h2>Rendez-vous réguliers</h2>"):]
    assert "confirm(" not in page and "onsubmit" not in bloc
    modifier = bloc.index(f'href="/admin/rendez-vous/reguliers/{regulier}"')
    repli = bloc.index('<details class="adm-plus">')
    archiver = bloc.index(f'href="/admin/rendez-vous/reguliers/{regulier}/archiver"')
    assert modifier < repli < archiver
    assert 'Autres actions<span class="sr-only"> pour « Soirées au Bar du Coin »</span>' in bloc
    assert '<li class="adm-plus-danger">' in bloc[repli:archiver]
    assert 'Archiver<span class="sr-only"> « Soirées au Bar du Coin »</span>…</a>' in bloc
    # Archivé : « Réactiver » visible, immédiat, sans repli.
    admin.post(f"/admin/rendez-vous/reguliers/{regulier}/archiver", data={"confirmation": "oui"})
    bloc = admin.get("/admin/rendez-vous").text
    bloc = bloc[bloc.index("<h2>Rendez-vous réguliers</h2>"):]
    assert f'action="/admin/rendez-vous/reguliers/{regulier}/reactiver"' in bloc
    assert '<details class="adm-plus">' not in bloc


def test_agenda_sans_retour_en_doublon_et_regle_de_page(admin, conn, regulier):
    page = admin.get("/admin/rendez-vous").text
    assert "← Retour à l&#39;administration" not in page
    assert "← Retour à l'administration" not in page
    assert "adm-page-jeu" in page and "<h1>Nos rendez-vous</h1>" in page
    from app.admin_menu import ENTREES
    assert ENTREES["rdv"].libelle == "Nos rendez-vous"


def test_confirmation_d_archivage_en_rouge():
    # Frère de test_routes.py::test_confirmations_definitives_en_rouge.
    texte = (GABARITS / "admin_rendez_vous_regulier_archiver.html").read_text(encoding="utf-8")
    assert "bouton-danger" in texte and 'value="oui"' in texte


# ---------------------------------------------------------------------------
# 2. Plus aucun confirm( dans l'administration
# ---------------------------------------------------------------------------
# Pages partagées hors administration, qui gardent leur confirm() jusqu'au
# lot des pages partagées (arbitrage 7 de la série) : planning
# (planning_gerer, planning_creneau, planning_admin), programme
# (programme_gestion, programme_supprimer), tournois (tournoi_liste,
# tournoi_supprimer), et base.html. Elles ne commencent pas par « admin_ ».
def test_aucun_confirm_dans_les_gabarits_de_l_administration():
    # Lot admin-12 : la garde s'étend aux gabarits du planning bénévole
    # (gestion côté bureau et pages publiques, qui n'en ont jamais eu).
    # Programme et tournois (pages partagées) : lot admin-13.
    gabarits = sorted(GABARITS.glob("admin_*.html")) + sorted(GABARITS.glob("planning_*.html"))
    fautifs = [g.name for g in gabarits
               if "confirm(" in _sans_commentaires(g.read_text(encoding="utf-8"))]
    assert fautifs == []
    assert len(list(GABARITS.glob("admin_*.html"))) > 40     # le motif voit bien les pages
    assert len(list(GABARITS.glob("planning_*.html"))) >= 10


# ---------------------------------------------------------------------------
# 3. La fiche d'un rendez-vous
# ---------------------------------------------------------------------------
@pytest.fixture
def fiche_du_soir(admin, conn, soiree, maintenant_fixe):
    """Le ponctuel de ce soir (en cours à 21 h), compté, deux jeux notés."""
    admin.post(f"/admin/rendez-vous/{soiree['rdv']}/compter", data={"geste": "plus"})
    jeux.noter(conn, soiree["rdv"], soiree["catan"])
    jeux.noter(conn, soiree["rdv"], soiree["azul"])
    return admin.get(f"/admin/rendez-vous/{soiree['rdv']}").text


def test_fiche_sommaire_nomme_et_ordre_du_soir(fiche_du_soir):
    page = fiche_du_soir
    assert page.count("<h1") == 1 and "adm-page-jeu" in page
    nav = page[page.index('<nav class="adm-sommaire" aria-label="Sur cette page">'):]
    nav = nav[:nav.index("</nav>")]
    ancres = re.findall(r'href="#([a-z-]+)"', nav)
    assert ancres == ["frequentation", "jeux", "disponibles", "valises", "publier",
                      "modifier", "annuler", "actions-definitives"]
    positions = [page.index(f'id="{a}"') for a in ancres]
    assert positions == sorted(positions)
    assert page.index("adm-sommaire") < page.index('id="frequentation"')
    # Le compteur vient avant les jeux, eux-mêmes avant la publication.
    assert page.index('class="rdv-compteur"') < page.index('id="jeux"') < page.index('id="publier"')


def test_fiche_supprimer_rouge_en_dernier_annuler_hors_zone(fiche_du_soir):
    page = fiche_du_soir
    zone = page.index('<section class="carte adm-sensible rdv-ancre" id="actions-definitives"')
    assert page.index('id="annuler"') < zone
    assert "Annuler le rendez-vous" not in page[zone:]
    assert "Jamais le nom d&#39;une personne" in page[:zone] \
        or "Jamais le nom d'une personne" in page[:zone]
    reste = page[zone:]
    assert reste.index("</section>") > reste.index(
        '<button type="submit" class="bouton bouton-danger">Supprimer le rendez-vous</button>')
    assert 'name="confirmation" value="oui" required' in reste
    # Rien d'autre après la zone qu'un script.
    apres = reste[reste.index("</section>") + len("</section>"):]
    assert "<section" not in apres
    assert "bouton-filtrer--secondaire\">Supprimer" not in page


def test_fiche_d_un_rendez_vous_passe_d_un_regulier_sans_zone(admin, conn, regulier):
    rdv = conn.execute("SELECT id_rendez_vous FROM rendez_vous WHERE id_regulier = ? "
                       "ORDER BY date", (regulier,)).fetchone()[0]
    conn.execute("UPDATE rendez_vous SET date = ? WHERE id_rendez_vous = ?",
                 ((LUNDI - timedelta(days=7)).isoformat(), rdv))
    conn.commit()
    page = admin.get(f"/admin/rendez-vous/{rdv}").text
    assert "actions-definitives" not in page and 'href="#annuler"' in page
    # Refus de suppression (passé) : la zone porte la phrase, rien n'est supprimé.
    r = admin.post(f"/admin/rendez-vous/{rdv}/supprimer", data={"confirmation": "oui"})
    assert r.status_code == 409 and 'id="actions-definitives"' in r.text
    assert rendez_vous.lire(conn, rdv) is not None


def test_supprimer_sans_case_garde_la_fiche_et_designe_la_case(admin, conn, soiree,
                                                               maintenant_fixe):
    r = admin.post(f"/admin/rendez-vous/{soiree['rdv']}/supprimer", data={})
    assert r.status_code == 400 and rendez_vous.lire(conn, soiree["rdv"]) is not None
    zone = r.text[r.text.index('id="actions-definitives"'):]
    assert 'aria-invalid="true" autofocus' in zone and 'id="supprimer-erreur"' in zone


def test_creation_d_un_rendez_vous_bouton_principal_sans_sommaire(admin, conn,
                                                                  maintenant_fixe):
    _lieu(conn)
    page = admin.get("/admin/rendez-vous/nouveau").text
    assert "adm-sommaire" not in page and "actions-definitives" not in page
    assert '<button type="submit" class="bouton bouton-principal">Ajouter le rendez-vous</button>' in page
    page = admin.get("/admin/rendez-vous/reguliers/nouveau").text
    assert "adm-page-jeu" in page
    assert ('<button type="submit" class="bouton bouton-principal">Créer le rendez-vous '
            'régulier</button>') in page


# ---------------------------------------------------------------------------
# 4. Le compteur et « joué » : un tap, sans case
# ---------------------------------------------------------------------------
def test_compteur_et_joue_en_un_tap_sans_case(admin, conn, soiree, maintenant_fixe):
    page = admin.get(f"/admin/rendez-vous/{soiree['rdv']}").text
    bloc = page[page.index(f'id="compteur-{soiree["rdv"]}"'):page.index('id="total"')]
    assert 'name="confirmation"' not in bloc and 'onsubmit="' not in bloc
    r = admin.post(f"/admin/rendez-vous/{soiree['rdv']}/compter",
                   data={"geste": "plus", "retour": "fiche"}, follow_redirects=False)
    assert r.status_code == 303
    assert rendez_vous.lire(conn, soiree["rdv"])["presents"] == 1
    r = admin.post(f"/admin/rendez-vous/{soiree['rdv']}/joue",
                   data={"id_exemplaire": soiree["dixit"]}, follow_redirects=False)
    assert r.status_code == 303 and soiree["dixit"] in _notes(conn, soiree["rdv"])
    gabarit = _sans_commentaires((GABARITS / "_rdv_joue.html").read_text(encoding="utf-8"))
    assert 'name="confirmation"' not in gabarit and 'onsubmit="' not in gabarit


# ---------------------------------------------------------------------------
# 5. Lieux
# ---------------------------------------------------------------------------
def test_lieux_ordre_et_actions_nommes_par_lieu(admin, conn, maintenant_fixe):
    _lieu(conn, "Café A")
    _lieu(conn, "Bar B")
    page = admin.get("/admin/rendez-vous/lieux").text
    assert "adm-page-jeu" in page and page.count("<h1") == 1
    for nom in ("Café A", "Bar B"):
        assert f'Modifier<span class="sr-only"> « {nom} »</span>' in page
        assert f'Archiver<span class="sr-only"> « {nom} »</span>' in page
        assert f'Enregistrer<span class="sr-only"> le lieu « {nom} »</span>' in page
    premier, second = (l["nom"] for l in rendez_vous.lister_lieux(conn))
    assert f'aria-label="Descendre « {premier} »"' in page
    assert f'aria-label="Monter « {second} »"' in page
    assert f'aria-label="Monter « {premier} »"' not in page
    assert page.count('class="adm-ordre-vide"') == 2
    # Le repli « Modifier » vient après l'ordre ; Archiver en dernier dans le repli.
    ligne = page[page.index(premier):]
    assert ligne.index("adm-ordre") < ligne.index("adm-plus") < ligne.index("/archiver")


def test_lieu_refuse_ouvre_son_repli(admin, conn, maintenant_fixe):
    ident = _lieu(conn, "Café A")
    r = admin.post(f"/admin/rendez-vous/lieux/{ident}/modifier", data={"nom": ""})
    assert r.status_code == 400
    assert '<details class="adm-plus" open>' in r.text and 'aria-invalid="true"' in r.text


def test_lieu_archive_immediat_et_reversible(admin, conn, maintenant_fixe):
    ident = _lieu(conn, "Café A")
    r = admin.post(f"/admin/rendez-vous/lieux/{ident}/archiver", follow_redirects=False)
    assert r.status_code == 303 and rendez_vous.lire_lieu(conn, ident)["actif"] == 0
    page = admin.get("/admin/rendez-vous/lieux").text
    assert f'action="/admin/rendez-vous/lieux/{ident}/reactiver"' in page
    admin.post(f"/admin/rendez-vous/lieux/{ident}/reactiver")
    assert rendez_vous.lire_lieu(conn, ident)["actif"] == 1


def test_regle_de_44_px_pour_les_lignes_des_rendez_vous(admin):
    css = admin.get("/static/css/style.css").text
    assert ".rdv-admin .adm-plus-form .bouton-filtrer { min-height: 44px; }" in css
    assert ".adm-ordre button" in css
