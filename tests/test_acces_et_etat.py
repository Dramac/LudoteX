"""
Série admin, lot 3 — accès et état : accès bénévole, supervision, journal,
fonctionnalités, mot de passe.

1. réinitialisation du jeton confirmée sur une page (GET sans écriture, POST
   sans case, POST confirmé, date refusée, premier jeton) ;
2. le jeton ne transite ni par la page de confirmation, ni par une
   redirection, ni par le journal ;
3. ordre de la page /admin/jeton, sans aucun confirm() ;
4. appareils en cartes, libellé nommé par appareil, consigne sous les champs ;
5. supervision : chemin coupable, un seul <h1>, aucun saut de titre ;
6. journal : tableau dans un cadre qui défile, focalisable et nommé ;
7. fonctionnalités : un <fieldset> par module, libellés visibles, état
   refusé dit en texte, « Enregistrer » jamais désactivé, enregistrement
   sans changement sans effet ;
8. mot de passe : bouton principal, plus de retour en doublon.
"""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.routes.admin import _CONFIRMATION_JETON, _REFUS_REINITIALISATION

MOT_DE_PASSE = "secret-admin-lot3"
GABARITS = Path(__file__).resolve().parent.parent / "app" / "templates"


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


def _conn():
    from app import db
    return db.get_connection()


def _jeton():
    from app import auth
    conn = _conn()
    try:
        return auth.jeton_actuel(conn), auth.expiration_jeton(conn)
    finally:
        conn.close()


def _poser_jeton(jeton="jeton-lot3-assez-long-pour-etre-reconnu"):
    from app import services
    conn = _conn()
    try:
        expire = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(timespec="seconds")
        services.ecrire_parametre(conn, "pret_token", jeton)
        services.ecrire_parametre(conn, "pret_token_expire", expire)
        conn.commit()
    finally:
        conn.close()
    return jeton


def _lignes(chemin, action=None):
    if not Path(chemin).exists():
        return []
    lignes = [json.loads(l) for l in Path(chemin).read_text(encoding="utf-8").splitlines() if l]
    return [l for l in lignes if action is None or l["action"] == action]


def _main(html):
    return html.split("<main")[1].split("</main>")[0]


def _saisie_locale(dt):
    from app.services import FUSEAU_LOCAL
    return dt.astimezone(FUSEAU_LOCAL).strftime("%Y-%m-%dT%H:%M")


# ---------------------------------------------------------------------------
# 1. Réinitialisation confirmée
# ---------------------------------------------------------------------------
def test_la_page_de_confirmation_n_ecrit_rien(client, _journal_isole):
    _poser_jeton()
    avant = _jeton()
    r = client.get("/admin/jeton/reinitialiser")
    assert r.status_code == 200
    assert "<h1>Réinitialiser le jeton</h1>" in r.text
    assert 'name="confirmation" value="oui"' in r.text
    assert 'class="bouton bouton-danger"' in r.text
    assert 'href="/admin/jeton">Annuler' in r.text
    assert _jeton() == avant
    assert [l for l in _lignes(_journal_isole) if "jeton" in l["action"]] == []


def test_la_page_de_confirmation_exige_l_admin(bases):
    from fastapi.testclient import TestClient

    from app.main import app
    r = TestClient(app).get("/admin/jeton/reinitialiser", follow_redirects=False)
    assert r.status_code in (302, 303) and r.headers["location"].startswith("/admin")


def test_sans_la_case_rien_n_est_ecrit_ni_journalise(client, _journal_isole):
    _poser_jeton()
    avant = _jeton()
    futur = _saisie_locale(datetime.now(timezone.utc) + timedelta(days=20))
    r = client.post("/admin/jeton/reinitialiser", data={"expire": futur},
                    follow_redirects=False)
    assert r.status_code == 200
    assert _jeton() == avant
    assert _lignes(_journal_isole, "jeton_reinitialise") == []
    assert _CONFIRMATION_JETON["reinitialiser"].replace("'", "&#39;") in r.text
    assert 'id="confirmation-erreur" role="alert"' in r.text
    assert 'aria-invalid="true" aria-describedby="confirmation-erreur" autofocus' in r.text
    assert f'value="{futur}"' in r.text          # la date saisie est gardée


def test_avec_la_case_nouveau_jeton_et_echeance_seule_au_journal(client, _journal_isole):
    ancien = _poser_jeton()
    r = client.post("/admin/jeton/reinitialiser", data={"confirmation": "oui"},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin/jeton"
    nouveau, _ = _jeton()
    assert nouveau and nouveau != ancien
    lignes = _lignes(_journal_isole, "jeton_reinitialise")
    assert len(lignes) == 1 and lignes[0]["objet"].startswith("valable jusqu'au ")
    texte = Path(_journal_isole).read_text(encoding="utf-8")
    assert nouveau not in texte and ancien not in texte


@pytest.mark.parametrize("saisie, motif", [
    ("demain", "date_absente"),
    ("2000-01-01T00:00", "date_passee"),
])
def test_date_refusee_la_confirmation_revient_date_gardee(client, _journal_isole, saisie, motif):
    _poser_jeton()
    avant = _jeton()
    r = client.post("/admin/jeton/reinitialiser",
                    data={"expire": saisie, "confirmation": "oui"}, follow_redirects=False)
    assert r.status_code == 200
    assert "<h1>Réinitialiser le jeton</h1>" in r.text
    assert _REFUS_REINITIALISATION[motif].replace("'", "&#39;") in r.text
    assert f'value="{saisie}"' in r.text
    assert 'id="expire-erreur" role="alert"' in r.text
    assert _jeton() == avant
    assert _lignes(_journal_isole, "jeton_reinitialise") == []


def test_premier_jeton_meme_route_page_verte(client, _journal_isole):
    """Arbitrage : sans jeton, la même page dit « Créer le jeton », bouton vert."""
    assert _jeton()[0] in (None, "")
    page = client.get("/admin/jeton").text
    assert 'href="/admin/jeton/reinitialiser">Créer le jeton…' in page
    assert "adm-sensible" not in _main(page)          # rien de définitif
    assert "Cliquez sur « Réinitialiser »" not in page
    r = client.get("/admin/jeton/reinitialiser")
    assert "<h1>Créer le jeton</h1>" in r.text
    assert "bouton-danger" not in _main(r.text)
    assert "déconnectés" not in r.text
    sans_case = client.post("/admin/jeton/reinitialiser", data={})
    assert _CONFIRMATION_JETON["creer"].replace("'", "&#39;") in sans_case.text
    assert _jeton()[0] in (None, "")
    client.post("/admin/jeton/reinitialiser", data={"confirmation": "oui"})
    assert _jeton()[0]


def test_prolonger_sans_jeton_renvoie_a_creer(client):
    r = client.post("/admin/jeton/prolonger",
                    data={"expire": _saisie_locale(datetime.now(timezone.utc) + timedelta(days=3))})
    assert "Créer le jeton" in r.text


# ---------------------------------------------------------------------------
# 2. Le jeton ne transite nulle part
# ---------------------------------------------------------------------------
def test_le_jeton_n_apparait_ni_en_confirmation_ni_en_redirection(client, _journal_isole):
    jeton = _poser_jeton()
    assert jeton not in client.get("/admin/jeton/reinitialiser").text
    assert jeton not in client.post("/admin/jeton/reinitialiser", data={}).text
    assert jeton not in client.post("/admin/jeton/reinitialiser",
                                    data={"expire": "demain", "confirmation": "oui"}).text
    r = client.post("/admin/jeton/reinitialiser", data={"confirmation": "oui"},
                    follow_redirects=False)
    nouveau, _ = _jeton()
    assert jeton not in r.headers["location"] and nouveau not in r.headers["location"]
    assert jeton not in r.text and nouveau not in r.text
    texte = Path(_journal_isole).read_text(encoding="utf-8")
    assert jeton not in texte and nouveau not in texte


# ---------------------------------------------------------------------------
# 3. Ordre de la page, aucun confirm()
# ---------------------------------------------------------------------------
def test_ordre_de_la_page_acces_benevole(client):
    _poser_jeton()
    corps = _main(client.get("/admin/jeton").text)
    positions = [corps.index(m) for m in (
        'id="lien"', 'action="/admin/jeton/prolonger"', "<h2>Appareils</h2>",
        'class="carte adm-sensible"', 'href="/admin/jeton/reinitialiser"')]
    assert positions == sorted(positions), positions
    assert 'class="adm-bouton-danger" href="/admin/jeton/reinitialiser">Réinitialiser le jeton…' in corps
    assert '<a class="lien" href="/admin">' not in corps   # plus de retour en doublon du fil


@pytest.mark.parametrize("gabarit", [
    "admin_jeton.html", "admin_jeton_reinitialiser.html", "admin_supervision.html",
    "admin_journal.html", "admin_fonctionnalites.html", "admin_motdepasse.html",
])
def test_aucun_confirm_ni_retour_en_doublon(gabarit):
    texte = (GABARITS / gabarit).read_text(encoding="utf-8")
    assert "return confirm(" not in texte and "onsubmit" not in texte
    assert 'href="/admin"' not in texte
    assert "style=" not in texte


# ---------------------------------------------------------------------------
# 4. Appareils en cartes
# ---------------------------------------------------------------------------
def test_appareils_en_cartes_libelle_nomme_et_consigne(client):
    from app import services
    jeton = _poser_jeton()
    conn = _conn()
    try:
        expire = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(timespec="seconds")
        services.enregistrer_appareil(conn, "AAAAAA", "benevole", expire,
                                      services.empreinte_jeton(jeton))
        services.enregistrer_appareil(conn, "BBBBBB", "benevole", expire, "vieille01")
    finally:
        conn.close()
    corps = _main(client.get("/admin/jeton").text)
    assert 'class="admin-table admin-table--cartes appareils-table"' in corps
    assert '<td class="cartes-titre">AAAAAA</td>' in corps
    for libelle in ("Rôle", "Activé le", "Valable jusqu'au", "Dernière activité"):
        assert f'<span class="cartes-libelle">{libelle}</span>' in corps, libelle
    assert 'aria-label="Libellé de l\'appareil AAAAAA"' in corps
    assert '<span class="sr-only"> le libellé de AAAAAA</span>' in corps
    # La consigne est sous les champs, et reliée à chacun.
    assert corps.index('name="libelle"') < corps.index('id="libelle-consigne"')
    assert 'aria-describedby="libelle-consigne"' in corps
    assert "jamais une personne" in corps
    # Les périmés, repliés, sont en cartes eux aussi.
    repli = corps.split('<details class="recherche appareils-perimes">')[1]
    assert "admin-table--cartes" in repli and '<td class="cartes-titre">BBBBBB</td>' in repli


# ---------------------------------------------------------------------------
# 5. Supervision
# ---------------------------------------------------------------------------
def _niveaux(html):
    return [int(n) for n in re.findall(r"<h([1-6])\b", html)]


def test_supervision_chemin_coupable_titres_sans_saut(client):
    corps = _main(client.get("/admin/supervision").text)
    assert re.search(r'<small class="stats-note texte-coupe">[^<]*\.db</small>', corps)
    assert "admin-table--cartes" in corps
    niveaux = _niveaux(corps)
    assert niveaux.count(1) == 1 and niveaux[0] == 1
    assert all(b - a <= 1 for a, b in zip(niveaux, niveaux[1:])), niveaux
    assert "<h2>Bases de données</h2>" in corps
    assert not (GABARITS / "_supervision_contenu.html").exists()


def test_la_regle_de_coupe_existe():
    css = (GABARITS.parent / "static" / "css" / "style.css").read_text(encoding="utf-8")
    assert ".texte-coupe { overflow-wrap: anywhere;" in css


# ---------------------------------------------------------------------------
# 6. Journal
# ---------------------------------------------------------------------------
def test_journal_dans_un_cadre_qui_defile(client):
    client.post("/admin/jeton/reinitialiser", data={"confirmation": "oui"})   # une ligne
    corps = _main(client.get("/admin/journal").text)
    cadre = re.search(r'<div class="defile-cadre"([^>]*)>\s*<table class="admin-table journal-table">', corps)
    assert cadre, "le tableau n'est pas dans son cadre"
    attributs = cadre.group(1)
    assert 'tabindex="0"' in attributs and 'role="region"' in attributs
    assert re.search(r'aria-label="[^"]+"', attributs)


def test_journal_filtres_retirer_sans_reinitialiser(client):
    client.post("/admin/jeton/reinitialiser", data={"confirmation": "oui"})
    corps = _main(client.get("/admin/journal", params={"module": "admin"}).text)
    assert '<a class="lien lien-cible" href="/admin/journal">Retirer les filtres</a>' in corps
    assert '<a class="lien lien-cible" href="/admin/journal">Tout effacer</a>' in corps
    assert ">Réinitialiser<" not in corps


# ---------------------------------------------------------------------------
# 7. Fonctionnalités
# ---------------------------------------------------------------------------
def test_fonctionnalites_un_fieldset_par_module(client):
    from app.modules import LABELS_ETATS, MODULES
    corps = _main(client.get("/admin/fonctionnalites").text)
    assert corps.count('<fieldset class="fonct-module">') == len(MODULES)
    for infos in MODULES.values():
        assert f'<legend class="fonct-nom">{infos["label"]}</legend>' in corps.replace("&#39;", "'")
    # Libellés visibles, l'étiquette entière pour cible ; plus de sr-only.
    assert f'<span>{LABELS_ETATS["benevoles"]}</span>' in corps
    assert 'for="mod_stats_tous"' in corps and "<table" not in corps
    # L'état refusé du carnet est dit en texte, sans radio.
    assert 'id="mod_maintenance_tous"' not in corps
    assert re.search(r'fonct-etat--refuse">Visible par tous :\s*impossible<span class="sr-only"> pour ce module</span>', corps)


def test_enregistrer_jamais_desactive_ni_script(client):
    corps = _main(client.get("/admin/fonctionnalites").text)
    bouton = re.search(r'<button[^>]*id="btn-enregistrer"[^>]*>', corps).group(0)
    assert "disabled" not in bouton
    assert "<script" not in corps


def test_enregistrer_sans_changement_n_ecrit_rien(client, _journal_isole):
    from app import services
    from app.modules import MODULES, lire_etats_modules
    conn = _conn()
    try:
        etats = lire_etats_modules(conn)
    finally:
        conn.close()
    r = client.post("/admin/fonctionnalites",
                    data={f"module_{nom}": etats[nom] for nom in MODULES})
    assert r.status_code == 200 and "Aucun réglage n&#39;a changé" in r.text
    conn = _conn()
    try:
        for nom in MODULES:
            assert services.lire_parametre(conn, f"module_{nom}") is None, nom
    finally:
        conn.close()
    assert _lignes(_journal_isole, "module_modifie") == []


def test_un_changement_inscrit_tous_les_modules_comme_avant(client):
    from app import services
    from app.modules import MODULES, lire_etats_modules
    conn = _conn()
    try:
        etats = lire_etats_modules(conn)
    finally:
        conn.close()
    donnees = {f"module_{nom}": etats[nom] for nom in MODULES}
    donnees["module_tournois"] = "discret"
    r = client.post("/admin/fonctionnalites", data=donnees)
    assert "Réglages enregistrés." in r.text
    conn = _conn()
    try:
        assert services.lire_parametre(conn, "module_tournois") == "discret"
        assert all(services.lire_parametre(conn, f"module_{nom}") for nom in MODULES)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 8. Mot de passe
# ---------------------------------------------------------------------------
def test_mot_de_passe_bouton_principal(client):
    corps = _main(client.get("/admin/motdepasse").text)
    assert '<button type="submit" class="bouton bouton-principal">Changer le mot de passe</button>' in corps
    assert 'autocomplete="current-password"' in corps and 'autocomplete="new-password"' in corps
