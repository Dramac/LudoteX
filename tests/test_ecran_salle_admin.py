"""
Écran de salle côté bureau (`/admin/ecran-salle`), série admin, lot 4 :
le geste du jour en tête (ajouter, voir, effacer une annonce), les réglages
repliés dans « Réglages de l'écran », l'état dit dans le résumé, le repli
ouvert après envoi, refus ou avertissement, les durées rapides à 44 px,
« Effacer » immédiat, plus de retour en doublon.
"""
import re
from pathlib import Path

import pytest

MOT_DE_PASSE = "secret-admin-ecran-salle"
RACINE = Path(__file__).resolve().parents[1]
GABARIT = RACINE / "app/templates/admin_live.html"
CSS = RACINE / "app/static/css/style.css"
REPLIS = ("reglage-panneaux", "reglage-benevoles", "reglage-alerte")


@pytest.fixture
def bases(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("TOURNOI_DATABASE_PATH", str(tmp_path / "tournoi.db"))
    monkeypatch.setenv("PLANNING_DATABASE_PATH", str(tmp_path / "planning.db"))
    from app import db
    from app.planning import db as pdb
    from app.tournoi import db as tdb

    monkeypatch.setattr(db, "get_database_path", lambda: tmp_path / "test.db")
    monkeypatch.setattr(tdb, "get_database_path", lambda: tmp_path / "tournoi.db")
    monkeypatch.setattr(pdb, "get_database_path", lambda: tmp_path / "planning.db")
    tdb.init_db()
    pdb.init_db()
    conn = db.get_connection()
    db.init_db(conn)
    conn.close()
    return tmp_path


@pytest.fixture
def client(bases, monkeypatch):
    from app import admin_auth

    monkeypatch.setattr(admin_auth, "_sessions", {})
    monkeypatch.setattr(admin_auth, "_appareils", {})
    monkeypatch.setenv("ADMIN_PASSWORD", MOT_DE_PASSE)
    from fastapi.testclient import TestClient

    from app.main import app

    c = TestClient(app)
    c.post("/admin/login", data={"mot_de_passe": MOT_DE_PASSE}, follow_redirects=False)
    return c


def _etat_module(nom: str, etat: str) -> None:
    from app import db
    from app.modules import ecrire_etat_module

    conn = db.get_connection()
    try:
        ecrire_etat_module(conn, nom, etat)
    finally:
        conn.close()


@pytest.fixture
def sans_avertissement(client):
    """La tombola est désactivée par défaut, sa case cochée : un avertissement.
    L'ouvrir supprime l'avertissement et laisse les six cases cochées."""
    _etat_module("tombola", "tous")
    return client


def _repli(page: str, ident: str) -> str:
    """La balise ouvrante du <details> `ident`."""
    return re.search(r'<details class="adm-reglage" id="' + ident + r'"[^>]*>', page).group(0)


def _ouvert(page: str, ident: str) -> bool:
    return " open" in _repli(page, ident)


def _resume(page: str, ident: str) -> str:
    debut = page.index(_repli(page, ident))
    resume = re.search(r"<summary>(.*?)</summary>", page[debut:], re.S).group(1)
    return " ".join(re.sub(r"<[^>]+>", "", resume).split())


# ---------------------------------------------------------------------------
# 1. Ordre
# ---------------------------------------------------------------------------
def test_le_geste_du_jour_avant_les_reglages(sans_avertissement):
    page = sans_avertissement.get("/admin/ecran-salle").text
    i_ajout = page.index("<h2>Ajouter une annonce</h2>")
    i_liste = page.index("Affichées en salle")
    i_reglages = page.index("<h2>Réglages de l'écran</h2>")
    assert page.index("<h1>Écran de salle</h1>") < i_ajout < i_liste < i_reglages
    positions = [page.index(f'id="{r}"') for r in REPLIS]
    assert i_reglages < positions[0] < positions[1] < positions[2]


def test_chaque_formulaire_de_reglage_est_dans_son_repli(sans_avertissement):
    page = sans_avertissement.get("/admin/ecran-salle").text
    for ident, action in zip(REPLIS, ("/admin/ecran-salle\"", "/admin/ecran-salle/benevoles",
                                       "/admin/ecran-salle/alerte")):
        debut = page.index(_repli(page, ident))
        bloc = page[debut:page.index("</details>", debut)]
        assert f'action="{action}' in bloc


def test_un_seul_h1_et_aucun_titre_dans_un_resume(sans_avertissement):
    page = sans_avertissement.get("/admin/ecran-salle").text
    main = page[page.index("<main"):page.index("</main>")]
    assert main.count("<h1") == 1
    assert "<h3" not in main
    for resume in re.findall(r"<summary>(.*?)</summary>", main, re.S):
        assert not re.search(r"<h\d", resume)


# ---------------------------------------------------------------------------
# 2. Repli ouvert
# ---------------------------------------------------------------------------
def test_replis_fermes_sur_un_simple_get(sans_avertissement):
    page = sans_avertissement.get("/admin/ecran-salle").text
    assert not any(_ouvert(page, r) for r in REPLIS)


def test_les_panneaux_ouverts_apres_leur_envoi(sans_avertissement):
    cases = {f"panneau_{n}": "1" for n in
             ("chiffres", "tournois", "programme", "mouvements", "tombola", "gagnants")}
    from app.routes.live import CHAMP_VERSION_PANNEAUX, VERSION_PANNEAUX
    cases[CHAMP_VERSION_PANNEAUX] = str(VERSION_PANNEAUX)
    page = sans_avertissement.post("/admin/ecran-salle", data=cases).text
    assert "Panneaux enregistrés." in page
    assert [_ouvert(page, r) for r in REPLIS] == [True, False, False]


def test_les_benevoles_ouverts_apres_leur_envoi(sans_avertissement):
    page = sans_avertissement.post("/admin/ecran-salle/benevoles",
                                   data={"annonce_benevoles": "1"}).text
    assert [_ouvert(page, r) for r in REPLIS] == [False, True, False]
    assert _resume(page, "reglage-benevoles") == "Annonce par les bénévoles : oui"


def test_l_alerte_ouverte_apres_son_envoi(sans_avertissement):
    page = sans_avertissement.post("/admin/ecran-salle/alerte", data={
        "alerte_message": "Rapportez {jeu}", "alerte_delai_min": "10",
        "alerte_delai_max": "60"}).text
    assert "Alerte enregistrée" in page
    assert [_ouvert(page, r) for r in REPLIS] == [False, False, True]


def test_l_alerte_refusee_reaffiche_la_saisie_dans_un_repli_ouvert(sans_avertissement):
    page = sans_avertissement.post("/admin/ecran-salle/alerte", data={
        "alerte_message": "Le tournoi de {jeux} commence", "alerte_delai_min": "15",
        "alerte_delai_max": "90"}).text
    assert "Rien n'a été enregistré" in page or "Rien n&#39;a été enregistré" in page
    assert _ouvert(page, "reglage-alerte")
    debut = page.index(_repli(page, "reglage-alerte"))
    bloc = page[debut:page.index("</details>", debut)]
    assert "Le tournoi de {jeux} commence</textarea>" in bloc
    # Le résumé dit ce qui est ENREGISTRÉ, pas la saisie refusée.
    assert _resume(page, "reglage-alerte") == "Alerte avant un tournoi : éteinte"


def test_l_alerte_refusee_sur_les_bornes_ouvre_aussi(sans_avertissement):
    page = sans_avertissement.post("/admin/ecran-salle/alerte", data={
        "alerte_message": "Rapportez {jeu}", "alerte_delai_min": "90",
        "alerte_delai_max": "15"}).text
    assert _ouvert(page, "reglage-alerte")
    assert 'value="90"' in page and 'value="15"' in page


@pytest.mark.parametrize("module,etat", [
    ("tombola", "desactive"),       # case Tombola cochée, module désactivé
    ("programme", "desactive"),     # case Animations cochée, module désactivé
    ("tournois", "benevoles"),      # gagnants masqués
])
def test_un_avertissement_des_panneaux_ouvre_leur_repli(client, module, etat):
    _etat_module("tombola", "tous")
    _etat_module(module, etat)
    page = client.get("/admin/ecran-salle").text
    assert _ouvert(page, "reglage-panneaux")
    assert not _ouvert(page, "reglage-benevoles")
    assert not _ouvert(page, "reglage-alerte")


def test_la_tombola_desactivee_par_defaut_ouvre_les_panneaux(client):
    """Installation neuve : tombola désactivée, case cochée. L'avertissement est
    en vigueur ; le repli ne le cache pas."""
    page = client.get("/admin/ecran-salle").text
    assert _ouvert(page, "reglage-panneaux")
    assert "La case Tombola est cochée" in page


def test_six_cases_decochees_ouvrent_les_panneaux(sans_avertissement):
    from app.routes.live import CHAMP_VERSION_PANNEAUX, VERSION_PANNEAUX
    sans_avertissement.post("/admin/ecran-salle",
                            data={CHAMP_VERSION_PANNEAUX: str(VERSION_PANNEAUX)})
    page = sans_avertissement.get("/admin/ecran-salle").text
    assert _ouvert(page, "reglage-panneaux")
    assert _resume(page, "reglage-panneaux") == "Panneaux affichés : 0 sur 6"


def test_l_effacement_d_une_annonce_n_ouvre_aucun_repli(sans_avertissement):
    sans_avertissement.post("/admin/ecran-salle/annonce",
                            data={"annonce": "Vestiaire fermé", "annonce_duree": "30"})
    page = sans_avertissement.post("/admin/ecran-salle/annonce/effacer",
                                   data={"annonce_id": "999999"}).text
    assert not any(_ouvert(page, r) for r in REPLIS)


def test_ouvrir_un_nom_inconnu_n_ouvre_rien(sans_avertissement):
    from fastapi import Request
    from app.routes import admin
    portee = {"type": "http", "method": "GET", "path": "/admin/ecran-salle",
              "headers": [], "query_string": b""}
    reponse = admin._page_ecran_salle(Request(portee), ouvrir="n_importe_quoi")
    assert reponse.context["ouvrir"] is None


# ---------------------------------------------------------------------------
# 3. Résumés
# ---------------------------------------------------------------------------
def test_resumes_par_defaut(sans_avertissement):
    page = sans_avertissement.get("/admin/ecran-salle").text
    assert _resume(page, "reglage-panneaux") == "Panneaux affichés : 6 sur 6"
    assert _resume(page, "reglage-benevoles") == "Annonce par les bénévoles : non"
    assert _resume(page, "reglage-alerte") == "Alerte avant un tournoi : éteinte"


def test_resumes_selon_les_reglages(sans_avertissement):
    from app.routes.live import CHAMP_VERSION_PANNEAUX, VERSION_PANNEAUX
    sans_avertissement.post("/admin/ecran-salle", data={
        CHAMP_VERSION_PANNEAUX: str(VERSION_PANNEAUX),
        "panneau_chiffres": "1", "panneau_mouvements": "1"})
    sans_avertissement.post("/admin/ecran-salle/benevoles", data={"annonce_benevoles": "1"})
    sans_avertissement.post("/admin/ecran-salle/alerte", data={
        "alerte_message": "Rapportez {jeu}", "alerte_delai_min": "20",
        "alerte_delai_max": "75"})
    page = sans_avertissement.get("/admin/ecran-salle").text
    assert _resume(page, "reglage-panneaux") == "Panneaux affichés : 2 sur 6"
    assert _resume(page, "reglage-benevoles") == "Annonce par les bénévoles : oui"
    assert _resume(page, "reglage-alerte") == \
        "Alerte avant un tournoi : 20 à 75 min avant le début"


def test_le_resume_se_lit_seul(sans_avertissement):
    """Le séparateur « : » est dit au lecteur d'écran, l'état est en texte."""
    page = sans_avertissement.get("/admin/ecran-salle").text
    for ident in REPLIS:
        debut = page.index(_repli(page, ident))
        resume = re.search(r"<summary>(.*?)</summary>", page[debut:], re.S).group(1)
        assert '<span class="sr-only"> : </span>' in resume
        assert 'class="adm-reglage-etat"' in resume


# ---------------------------------------------------------------------------
# 4. Durées rapides à 44 px ; résumés et champs à 44 px
# ---------------------------------------------------------------------------
def _regle(selecteur: str) -> str:
    css = CSS.read_text(encoding="utf-8")
    debut = css.index(selecteur + " {")
    return css[debut:css.index("}", debut)]


def test_les_durees_rapides_font_44_px():
    assert "min-height: 44px" in _regle(".duree-rapide .bouton-filtrer")
    # « Utiliser ce texte » partage la règle.
    gabarit = GABARIT.read_text(encoding="utf-8")
    assert re.search(r'<p class="duree-rapide">\s*<button type="button" class="bouton-filtrer" '
                     r'id="alerte-texte-propose"', gabarit)


def test_le_resume_d_un_repli_fait_au_moins_44_px():
    hauteur = re.search(r"min-height: (\d+)px", _regle(".adm-reglage > summary"))
    assert int(hauteur.group(1)) >= 44


def test_duree_rapide_n_est_employee_que_par_l_ecran_de_salle():
    employes = [p.name for p in (RACINE / "app/templates").glob("*.html")
                if "duree-rapide" in p.read_text(encoding="utf-8")]
    assert employes == ["admin_live.html"]


def test_les_durees_rapides_restent_un_raccourci_du_champ(sans_avertissement):
    """Sans JS, le champ reste éditable et envoyé : les boutons ne sont pas
    des boutons d'envoi."""
    page = sans_avertissement.get("/admin/ecran-salle").text
    assert re.search(r'<input type="number" id="annonce_duree" name="annonce_duree"', page)
    for bouton in re.findall(r"<button[^>]*data-min=[^>]*>", page):
        assert 'type="button"' in bouton


# ---------------------------------------------------------------------------
# 5. « Effacer » immédiat ; 6. Plus de retour en doublon
# ---------------------------------------------------------------------------
def test_aucun_confirm_dans_le_gabarit():
    assert "confirm(" not in GABARIT.read_text(encoding="utf-8")


def test_effacer_poste_directement(sans_avertissement):
    sans_avertissement.post("/admin/ecran-salle/annonce",
                            data={"annonce": "Vestiaire fermé", "annonce_duree": "30"})
    page = sans_avertissement.get("/admin/ecran-salle").text
    formulaire = re.search(r'<form method="post" action="/admin/ecran-salle/annonce/effacer">'
                           r'(.*?)</form>', page, re.S)
    assert formulaire and 'class="bouton bouton-secondaire bouton-effacer-annonce"' \
        in formulaire.group(1)
    # Hors de tout repli : l'effacement est le geste du jour.
    assert formulaire.start() < page.index('id="reglage-panneaux"')
    identifiant = re.search(r'name="annonce_id" value="([^"]+)"', formulaire.group(1)).group(1)
    reponse = sans_avertissement.post("/admin/ecran-salle/annonce/effacer",
                                      data={"annonce_id": identifiant})
    assert "Annonce retirée de l" in reponse.text
    assert "Aucune annonce n" in reponse.text


def test_aucun_retour_en_doublon(sans_avertissement):
    page = sans_avertissement.get("/admin/ecran-salle").text
    main = page[page.index("<main"):page.index("</main>")]
    assert "Retour à l" not in main
    assert not re.search(r'<a [^>]*href="/admin"[^>]*>\s*←', main)
    assert "Retour" not in GABARIT.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Garde-fous
# ---------------------------------------------------------------------------
def test_la_consigne_reste_sous_le_champ_de_l_annonce(sans_avertissement):
    page = sans_avertissement.get("/admin/ecran-salle").text
    champ = re.search(r'<textarea id="annonce"[^>]*>', page).group(0)
    assert 'aria-describedby="annonce-consigne"' in champ
    assert page.index(champ) < page.index('id="annonce-consigne"') < page.index('id="annonce_duree"')


def test_ouvrir_ou_fermer_un_repli_n_ecrit_rien_au_journal():
    """Le repli est un <details> natif : aucun script, aucune requête."""
    gabarit = GABARIT.read_text(encoding="utf-8")
    script = gabarit[gabarit.index("<script>"):]
    assert "details" not in script and "toggle" not in script and "fetch" not in script
