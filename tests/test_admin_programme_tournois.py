"""
Série admin, lot 13 — pages de gestion partagées avec les bénévoles : liste du
programme, gestion d'un tournoi, liste des tournois, et les quatre derniers
confirm() de l'application.

1. Plus aucun confirm( exécutable dans app/templates/.
2. Liste du programme : une action visible, « Autres actions » nommé par
   l'élément, « Supprimer… » en dernier et rouge ; titre lu dans le menu ;
   responsables et consigne jamais dans la page publique ni dans un nom de geste.
3. Annuler un élément : immédiat, réversible, le message dit comment rétablir.
4. Ouvrir tous les tournois du jour : page qui liste sans rien écrire, envoi
   direct renvoyé vers elle, envoi confirmé qui n'ouvre que ce qui a été montré.
5. Gestion d'un tournoi : zone « Actions définitives » en dernier, lien rouge ;
   « Annuler le tournoi » hors zone ; un seul bouton principal par état.
6. Pages de suppression : plus d'onclick, case et bouton rouge gardés.
7. Pages voisines : règle de 44 px à portée de page.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.admin_menu import ENTREES
from app.services import FUSEAU_LOCAL, local_vers_utc_iso
from app.tournoi import interne, programme, services
from tests.conftest import ouvrir_tournois_du_jour
from tests.test_import_programme import anonyme, client, conn  # noqa: F401 (fixtures)
from tests.test_tournoi_annule import benevole, visiteur  # noqa: F401 (fixtures)

GABARITS = Path(__file__).resolve().parent.parent / "app" / "templates"
RESP = "Resp-Fictif-QL13"
CONS = "Consigne-Fictive-QL13"


def _main(page: str) -> str:
    return page[page.index("<main"):page.index("</main>")]


def _dans(minutes: int) -> str:
    dt = datetime.now(FUSEAU_LOCAL) + timedelta(minutes=minutes)
    return local_vers_utc_iso(dt.strftime("%Y-%m-%dT%H:%M"))


def _element(conn, intitule="Atelier peinture", etat="publie", **portes) -> int:
    e = programme.creer_element(conn, intitule, date_heure=_dans(60), lieu="Salle A")
    if etat in ("publie", "annule"):
        programme.changer_etat(conn, e, "publie")
    if etat == "annule":
        programme.changer_etat(conn, e, "annule")
    if portes:
        interne.ecrire(conn, e, **portes)
    return e


def _tournoi(conn, nom="Coupe fictive", etat="brouillon", minutes=60, inscrits=0) -> int:
    t = services.creer_tournoi(conn, nom, jeu=nom, date_heure=_dans(minutes) if minutes else None)
    if inscrits:
        services.changer_etat(conn, t, "inscriptions")
        for i in range(inscrits):
            services.inscrire(conn, t, f"Joueur fictif {i}")
    if etat != "brouillon":
        if services.get_tournoi(conn, t)["etat"] != etat:
            services.changer_etat(conn, t, etat)
    return t


def _etat(conn, t) -> str:
    return services.get_tournoi(conn, t)["etat"]


# ---------------------------------------------------------------------------
# 1. La garde : plus aucun confirm( exécutable dans les gabarits
# ---------------------------------------------------------------------------
def _sans_commentaires(texte: str) -> str:
    texte = re.sub(r"\{#.*?#\}", "", texte, flags=re.S)           # Jinja
    texte = re.sub(r"<!--.*?-->", "", texte, flags=re.S)           # HTML
    return re.sub(r"(?m)^\s*//.*$", "", texte)                     # lignes de script


def test_aucun_confirm_dans_aucun_gabarit():
    gabarits = sorted(GABARITS.rglob("*.html"))
    assert len(gabarits) > 130                      # le motif voit bien tout le dossier
    fautifs = [g.name for g in gabarits
               if "confirm(" in _sans_commentaires(g.read_text(encoding="utf-8"))]
    assert fautifs == []


def test_la_garde_voit_un_confirm_hors_commentaire():
    assert "confirm(" in _sans_commentaires('<form onsubmit="return confirm(\'x\')">')
    assert "confirm(" not in _sans_commentaires("{# confirm() #}\n  // e.defaultPrevented : confirm(...)")


# ---------------------------------------------------------------------------
# 2. La liste du programme
# ---------------------------------------------------------------------------
def test_ligne_une_action_visible_puis_autres_actions(benevole, conn):  # noqa: F811
    e = _element(conn, "Atelier peinture", "publie")
    page = _main(benevole.get("/programme/gestion").text)
    assert "confirm(" not in page and "onsubmit" not in page
    ligne = page[page.index(f'href="/creneaux/{e}/modifier'):]
    ligne = ligne[:ligne.index("</tr>")]
    repli = ligne.index('<details class="adm-plus">')
    # Une action visible avant le repli : « Modifier », nommée par l'élément.
    assert ligne.index("Modifier<span class=\"sr-only\"> « Atelier peinture »</span>") < repli
    assert ('<summary>Autres actions<span class="sr-only"> pour « Atelier peinture »</span></summary>'
            in ligne)
    ordre = [ligne.index(f'href="/programme/{e}"'),               # page publique
             ligne.index('value="brouillon"'),                     # repasser en brouillon
             ligne.index(f'href="/creneaux/{e}/dupliquer'),
             ligne.index('value="annule"'),
             ligne.index(f'href="/programme/{e}/supprimer')]
    assert repli < ordre[0] and ordre == sorted(ordre)
    danger = ligne[ligne.index('<li class="adm-plus-danger">'):]
    assert f'href="/programme/{e}/supprimer' in danger and "</span>…</a>" in danger
    assert ligne.rindex("<li") == ligne.index('<li class="adm-plus-danger">')


def test_brouillon_publier_dans_le_repli_et_pas_de_page_publique(benevole, conn):  # noqa: F811
    e = _element(conn, "Jeux de rôle express", "brouillon")
    page = _main(benevole.get("/programme/gestion").text)
    ligne = page[page.index(f'href="/creneaux/{e}/modifier'):]
    ligne = ligne[:ligne.index("</tr>")]
    repli = ligne.index('<details class="adm-plus">')
    assert ligne.index('value="publie"') > repli          # « Publier » est replié
    assert f'href="/programme/{e}"' not in ligne          # 404 tant que brouillon : pas de lien


def test_liste_en_cartes_et_titre_du_menu(benevole, client, conn):  # noqa: F811
    _element(conn)
    for qui in (benevole, client):
        r = qui.get("/programme/gestion")
        page = _main(r.text)
        titre = ENTREES["programme"].libelle
        assert f"<h1>{titre}</h1>" in page and page.count("<h1") == 1
        assert f"<title>{titre} — " in r.text
        assert "admin-table admin-table--cartes" in page and "adm-page-jeu" in r.text
        assert 'class="cartes-libelle">État</span>' in page
        assert 'href="/tournois"' in page                   # le titre dit vrai
    # Le bénévole n'a pas le cadre d'administration ; l'administrateur, si.
    assert "adm-fil" not in benevole.get("/programme/gestion").text
    assert "adm-fil" in client.get("/programme/gestion").text


def test_portes_jamais_publiques_ni_dans_un_nom_de_geste(benevole, visiteur, conn):  # noqa: F811
    e = _element(conn, "Atelier peinture", "publie", responsables=RESP, consigne_interne=CONS)
    page = _main(benevole.get("/programme/gestion").text)
    assert RESP in page                              # derrière le jeton (lot creneaux-7)
    noms = re.findall(r'<span class="sr-only">([^<]*)</span>', page)
    noms += re.findall(r'aria-label="([^"]*)"', page) + re.findall(r'href="([^"]*)"', page)
    assert not [n for n in noms if RESP in n or CONS in n]
    for url in (f"/programme/{e}", "/programme", "/tournois"):
        texte = visiteur.get(url).text
        assert RESP not in texte and CONS not in texte, url


# ---------------------------------------------------------------------------
# 3. Annuler un élément : immédiat et réversible
# ---------------------------------------------------------------------------
def test_annuler_est_immediat_et_dit_comment_retablir(benevole, conn, monkeypatch):  # noqa: F811
    from app.tournoi import routes_programme
    lignes = []
    monkeypatch.setattr(routes_programme.journal, "journaliser",
                        lambda request, module, action, **k: lignes.append((action, k)))
    e = _element(conn, "Grand quiz", "publie")
    r = benevole.post(f"/programme/{e}/etat", data={"etat": "annule"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/programme/gestion?annule={e}"
    assert programme.get_element(conn, e)["etat"] == "annule"
    assert [a for a, _ in lignes] == ["programme_etat_change"]          # journal inchangé
    page = _main(benevole.get(r.headers["location"]).text)
    message = page[page.index('role="status"'):]
    message = message[:message.index("</p>")]
    assert "« Grand quiz » est annulé" in message and "Publier" in message
    # Réversible : « Publier » et « Repasser en brouillon » sont offerts.
    ligne = page[page.index(f'href="/creneaux/{e}/modifier'):]
    assert 'value="publie"' in ligne[:ligne.index("</tr>")]
    benevole.post(f"/programme/{e}/etat", data={"etat": "publie"})
    assert programme.get_element(conn, e)["etat"] == "publie"


def test_annuler_garde_les_filtres_et_un_refus_ne_dit_rien(benevole, conn):  # noqa: F811
    e = _element(conn, "Grand quiz", "brouillon")                 # brouillon : pas annulable
    r = benevole.post(f"/programme/{e}/etat", data={"etat": "annule", "retour": "etat=brouillon"},
                      follow_redirects=False)
    assert r.headers["location"] == "/programme/gestion?etat=brouillon"
    assert "est annulé" not in benevole.get(f"/programme/gestion?annule={e}").text


# ---------------------------------------------------------------------------
# 4. Ouvrir tous les tournois du jour
# ---------------------------------------------------------------------------
@pytest.fixture
def lignes_tournois(monkeypatch):
    from app.tournoi import routes
    notees = []
    monkeypatch.setattr(routes.journal, "journaliser",
                        lambda request, module, action, **k: notees.append(action))
    return notees


def test_la_page_liste_sans_rien_ecrire(benevole, conn, lignes_tournois):  # noqa: F811
    a = _tournoi(conn, "Coupe brouillon", "brouillon")
    b = _tournoi(conn, "Coupe annoncée", "annonce", minutes=90)
    autre_jour = _tournoi(conn, "Coupe de demain", "brouillon", minutes=60 * 30)
    r = benevole.get("/tournoi/ouvrir-aujourdhui")
    page = _main(r.text)
    assert r.status_code == 200 and page.count("<h1") == 1
    assert "Coupe brouillon" in page and "Coupe annoncée" in page and "Coupe de demain" not in page
    assert "deviendra public" in page                       # le brouillon le dit
    assert sorted(re.findall(r'name="ids" value="(\d+)"', page)) == sorted([str(a), str(b)])
    assert "bouton bouton-principal" in page and "bouton-danger" not in page
    assert _etat(conn, a) == "brouillon" and _etat(conn, b) == "annonce"
    assert _etat(conn, autre_jour) == "brouillon" and lignes_tournois == []


def test_envoi_direct_renvoye_vers_la_page(benevole, conn, lignes_tournois):  # noqa: F811
    a = _tournoi(conn, "Coupe brouillon")
    r = benevole.post("/tournoi/ouvrir-aujourdhui", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/tournoi/ouvrir-aujourdhui"
    assert _etat(conn, a) == "brouillon" and lignes_tournois == []


def test_n_ouvre_que_ce_qui_a_ete_montre(benevole, conn, lignes_tournois):  # noqa: F811
    a = _tournoi(conn, "Coupe montrée")
    page = benevole.get("/tournoi/ouvrir-aujourdhui").text
    ids = re.findall(r'name="ids" value="(\d+)"', page)
    tard = _tournoi(conn, "Coupe ajoutée entre-temps")
    r = benevole.post("/tournoi/ouvrir-aujourdhui", data={"ids": ids})
    assert r.status_code == 200 and "1 tournoi(s) ouvert(s)" in r.text
    assert _etat(conn, a) == "inscriptions" and _etat(conn, tard) == "brouillon"
    assert lignes_tournois == ["tournois_jour_ouverts"]


def test_aucun_tournoi_du_jour(benevole, conn):  # noqa: F811
    page = _main(benevole.get("/tournoi/ouvrir-aujourdhui").text)
    assert "rien à ouvrir" in page and "<form" not in page
    assert ouvrir_tournois_du_jour(benevole) is None


def test_le_visiteur_n_y_entre_pas(visiteur):  # noqa: F811
    assert visiteur.get("/tournoi/ouvrir-aujourdhui").status_code == 403
    assert visiteur.post("/tournoi/ouvrir-aujourdhui", data={"ids": ["1"]}).status_code == 403


def test_liste_des_tournois_mene_a_la_page(benevole):  # noqa: F811
    page = _main(benevole.get("/tournois").text)
    assert 'href="/tournoi/ouvrir-aujourdhui"' in page and "confirm(" not in page
    assert 'class="lien lien-cible" href="/tournoi/aide"' in page


# ---------------------------------------------------------------------------
# 5. La gestion d'un tournoi
# ---------------------------------------------------------------------------
def test_zone_definitive_en_dernier_et_annuler_hors_zone(benevole, client, conn):  # noqa: F811
    t = _tournoi(conn, "Coupe fictive", "inscriptions")
    for qui in (benevole, client):
        page = _main(qui.get(f"/tournoi/{t}/gerer").text)
        assert "Zone de danger" not in page and "adm-page-jeu" in qui.get(f"/tournoi/{t}/gerer").text
        zone = page[page.index('<section class="carte adm-sensible" id="actions-definitives"'):]
        assert 'aria-labelledby="actions-definitives-titre"' in zone
        assert '<h2 id="actions-definitives-titre">Actions définitives</h2>' in zone
        assert f'<a class="adm-bouton-danger" href="/tournoi/{t}/supprimer">Supprimer ce tournoi…</a>' in zone
        assert zone.count("<section") == 1 and zone.rstrip().endswith("</section>")
        annuler = page.index(f'href="/tournoi/{t}/annuler"')
        assert annuler < page.index('id="actions-definitives"')
        assert "Annuler le tournoi" not in zone.split("</p>")[-2]


def test_liens_de_tete_a_44_px(benevole, conn):  # noqa: F811
    t = _tournoi(conn)
    page = _main(benevole.get(f"/tournoi/{t}/gerer").text)
    assert "&nbsp;·&nbsp;" not in page
    for href in (f"/creneaux/{t}/modifier", f"/creneaux/{t}/dupliquer", f"/tournoi/{t}", "/tournoi/aide"):
        assert f'<a class="lien lien-cible" href="{href}">' in page


@pytest.mark.parametrize("etat, inscrits", [
    ("brouillon", 0), ("annonce", 0), ("annonce", 2), ("inscriptions", 0),
    ("inscriptions", 2), ("lance", 2), ("termine", 2), ("annule", 2)])
def test_un_seul_bouton_principal_par_etat(benevole, conn, etat, inscrits):  # noqa: F811
    t = _tournoi(conn, etat="inscriptions" if inscrits else "brouillon", inscrits=inscrits)
    if etat == "annonce":
        services.changer_etat(conn, t, "annonce")
    elif etat == "inscriptions" and not inscrits:
        services.changer_etat(conn, t, "inscriptions")
    elif etat == "lance":
        services.lancer_tournoi(conn, t, "high_score")
    elif etat == "termine":
        services.lancer_tournoi(conn, t, "high_score")
        services.changer_etat(conn, t, "termine")
    elif etat == "annule":
        services.annuler_tournoi(conn, t)
    page = _main(benevole.get(f"/tournoi/{t}/gerer").text)
    etat_page = page[page.index("<h2>État du tournoi</h2>"):page.index('id="actions-definitives"')]
    # Ouvert sans inscrit : rien à lancer, le geste du moment est « Inscrire »
    # (section des inscrits) ; aucun bouton principal dans l'état, jamais deux.
    attendu = 0 if (etat, inscrits) == ("inscriptions", 0) else 1
    assert etat_page.count("bouton-principal") == attendu, etat


# ---------------------------------------------------------------------------
# 6. Pages de suppression
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("gabarit", ["programme_supprimer.html", "tournoi_supprimer.html"])
def test_suppression_sans_onclick_case_et_bouton_rouge(gabarit):
    texte = (GABARITS / gabarit).read_text(encoding="utf-8")
    assert "onclick" not in texte and "confirm(" not in _sans_commentaires(texte)
    assert 'name="confirmation" value="oui" required' in texte
    assert '<button type="submit" class="bouton bouton-danger">' in texte


def test_suppression_toujours_confirmee_par_le_serveur(benevole, conn):  # noqa: F811
    e, t = _element(conn), _tournoi(conn)
    assert benevole.post(f"/programme/{e}/supprimer", follow_redirects=False).status_code == 303
    assert benevole.post(f"/tournoi/{t}/supprimer", follow_redirects=False).status_code == 303
    assert programme.get_element(conn, e) is not None and services.get_tournoi(conn, t) is not None
    benevole.post(f"/programme/{e}/supprimer", data={"confirmation": "oui"})
    benevole.post(f"/tournoi/{t}/supprimer", data={"confirmation": "oui"})
    assert programme.get_element(conn, e) is None and services.get_tournoi(conn, t) is None


# ---------------------------------------------------------------------------
# 7. Pages voisines : règle de 44 px à portée de page
# ---------------------------------------------------------------------------
VOISINES = ["programme_en_lot", "creneaux_publier", "tournoi_annuler", "tournoi_inscrits",
            "tournoi_inscrit_corriger", "tournoi_inscrit_retirer", "tournoi_rondes",
            "tournoi_scores", "creneau_dupliquer", "programme_jeux", "creneau_fiche",
            "programme_supprimer", "tournoi_supprimer", "programme_gestion", "tournoi_gerer",
            "tournoi_ouvrir_jour"]


@pytest.mark.parametrize("nom", VOISINES)
def test_regle_de_page_posee(nom):
    texte = (GABARITS / f"{nom}.html").read_text(encoding="utf-8")
    bloc = re.search(r"\{% block conteneur_extra %\}(.*?)\{% endblock %\}", texte)
    assert bloc and "adm-page-jeu" in bloc[1].split()


def test_pages_publiques_sans_la_regle_de_page():
    for nom in ("programme_public", "programme_detail", "tournoi_detail", "tournoi_liste",
                "palmares", "grille"):
        assert "adm-page-jeu" not in (GABARITS / f"{nom}.html").read_text(encoding="utf-8"), nom
