"""
Série bureau, lot 1 — le niveau d'accès « bureau » : mot de passe posé par
l'admin, sessions durables en base, et RIEN d'ouvert au-delà du bénévole.

Le cœur du lot est le premier groupe : avec une session bureau valide et sans
session admin, chaque route d'administration répond EXACTEMENT comme sans
aucune session. Les routes sont énumérées depuis l'application, jamais
recopiées : une route ajoutée demain est couverte sans y penser. Un test
témoin fait accepter le bureau par `admin_connecte` et vérifie que le
détecteur le voit (le test échoue pour de vrai, à chaque exécution).

Mots de passe et jetons FICTIFS.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.routing import APIRoute

from app import admin_auth, auth, journal, services

MDP_ADMIN = "secret-admin-bureau-1"
MDP_BUREAU = "secret-bureau-fictif"
JETON = "jeton-fictif-bureau-1-assez-long"

PREFIXES_ADMIN = ("/admin", "/planning/admin")


# ---------------------------------------------------------------------------
# Fixtures et aides
# ---------------------------------------------------------------------------
@pytest.fixture
def bases(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "pret.db"))
    monkeypatch.setenv("TOURNOI_DATABASE_PATH", str(tmp_path / "tournoi.db"))
    monkeypatch.setenv("PLANNING_DATABASE_PATH", str(tmp_path / "planning.db"))
    monkeypatch.setenv("ADMIN_PASSWORD", MDP_ADMIN)
    monkeypatch.setenv("PRET_TOKEN", JETON)
    from app import db
    from app.planning import db as pdb
    from app.tournoi import db as tdb

    monkeypatch.setattr(db, "get_database_path", lambda: tmp_path / "pret.db")
    monkeypatch.setattr(tdb, "get_database_path", lambda: tmp_path / "tournoi.db")
    monkeypatch.setattr(pdb, "get_database_path", lambda: tmp_path / "planning.db")
    monkeypatch.setattr(admin_auth, "_sessions", {})
    monkeypatch.setattr(admin_auth, "_appareils", {})
    db.init_db()
    tdb.init_db()
    pdb.init_db()
    return tmp_path


def _connexion():
    from app import db
    return db.get_connection()


def _client():
    from fastapi.testclient import TestClient

    from app.main import app
    return TestClient(app)


@pytest.fixture
def anonyme(bases):
    return _client()


def _poser_bureau(mdp: str = MDP_BUREAU) -> None:
    conn = _connexion()
    try:
        assert admin_auth.definir_mot_de_passe_bureau(conn, mdp) is None
    finally:
        conn.close()


def _session_bureau(appareil: str | None = None) -> str:
    conn = _connexion()
    try:
        return admin_auth.ouvrir_session_bureau(conn, appareil)
    finally:
        conn.close()


@pytest.fixture
def bureau(bases):
    """Un client qui porte une session bureau valide, et rien d'autre."""
    _poser_bureau()
    c = _client()
    c.cookies.set(admin_auth.COOKIE_BUREAU, _session_bureau())
    return c


@pytest.fixture
def admin(bases):
    c = _client()
    r = c.post("/admin/login", data={"mot_de_passe": MDP_ADMIN}, follow_redirects=False)
    assert r.status_code == 303
    return c


def _requete(**cookies):
    """Un objet requête minimal (le journal ne demande que `.cookies`)."""
    return SimpleNamespace(cookies=cookies, state=SimpleNamespace())


def _nb_sessions() -> int:
    conn = _connexion()
    try:
        return conn.execute("SELECT COUNT(*) FROM sessions_bureau").fetchone()[0]
    finally:
        conn.close()


def _lignes_journal(chemin: Path) -> list[dict]:
    if not chemin.exists():
        return []
    return [json.loads(l) for l in chemin.read_text(encoding="utf-8").splitlines() if l.strip()]


# ---------------------------------------------------------------------------
# 1. Le cœur : aucune garde d'administration ne s'ouvre au bureau
# ---------------------------------------------------------------------------
_PARAMETRE = re.compile(r"\{[^}]+\}")


def _routes(methode: str) -> list[str]:
    """Les chemins concrets des routes d'administration pour `methode`."""
    from app.main import app
    chemins = set()
    for route in app.routes:
        if not isinstance(route, APIRoute) or methode not in route.methods:
            continue
        if not route.path.startswith(PREFIXES_ADMIN):
            continue
        chemins.add(_PARAMETRE.sub("1", route.path))
    return sorted(chemins)


# `/admin` : l'écran de connexion, rendu différemment au bureau (POINT 3,
# testé à part). `/admin/logout` : fermerait la session du client témoin au
# milieu de la boucle (testée à part). `/admin/login` : la connexion elle-même.
_HORS_BOUCLE = {"/admin", "/admin/logout", "/admin/login"}


def _ecarts(anonyme, bureau, methode: str) -> list[str]:
    """Routes où le bureau obtient autre chose que l'anonyme (code ou Location)."""
    ecarts = []
    for chemin in _routes(methode):
        if chemin in _HORS_BOUCLE:
            continue
        envoyer = anonyme.get if methode == "GET" else anonyme.post
        r_anon = envoyer(chemin, follow_redirects=False)
        envoyer = bureau.get if methode == "GET" else bureau.post
        try:
            r_bureau = envoyer(chemin, follow_redirects=False)
        except Exception as exc:   # la route a tourné pour de vrai, et levé
            ecarts.append(f"{methode} {chemin} : exception au bureau ({exc!r})")
            continue
        attendu = (r_anon.status_code, r_anon.headers.get("location"))
        obtenu = (r_bureau.status_code, r_bureau.headers.get("location"))
        if attendu != obtenu:
            ecarts.append(f"{methode} {chemin} : {attendu} sans session, {obtenu} au bureau")
    return ecarts


def test_les_routes_enumerees_sont_bien_celles_de_l_administration(bases):
    gets = _routes("GET")
    assert len(gets) > 50
    assert "/admin/motdepasse" in gets and "/admin/rendez-vous" in gets
    assert any(c.startswith("/planning/admin") for c in gets)
    assert "/admin/sauvegarde/export" in gets


def test_aucune_route_get_d_administration_ne_s_ouvre_au_bureau(anonyme, bureau):
    assert _ecarts(anonyme, bureau, "GET") == []


def test_aucune_route_post_d_administration_ne_s_ouvre_au_bureau(anonyme, bureau):
    """Toutes les routes POST, pas un échantillon : les quatre gardes
    (`routes/admin.py`, `planning/routes.py`, `routes/rendez_vous.py`,
    `RouteEnvoiAdmin`) y passent toutes."""
    posts = _routes("POST")
    assert "/admin/donnees/import" in posts            # RouteEnvoiAdmin
    assert any(c.startswith("/admin/rendez-vous") for c in posts)
    assert any(c.startswith("/planning/admin") for c in posts)
    assert _ecarts(anonyme, bureau, "POST") == []


def test_le_detecteur_voit_une_garde_qui_s_ouvrirait(anonyme, bureau, monkeypatch):
    """Le test du cœur ÉCHOUE POUR DE VRAI : si `admin_connecte` acceptait le
    bureau, des dizaines de routes s'ouvriraient et le détecteur les nomme."""
    session_admin = admin_auth.admin_connecte
    monkeypatch.setattr(admin_auth, "admin_connecte",
                        lambda r: session_admin(r) or admin_auth.bureau_connecte(r))
    ecarts = _ecarts(anonyme, bureau, "GET")
    assert len(ecarts) > 50
    assert any("/admin/motdepasse" in e for e in ecarts)
    assert any("/planning/admin" in e for e in ecarts)
    assert any("/admin/rendez-vous" in e for e in ecarts)
    ecarts = _ecarts(anonyme, bureau, "POST")
    assert any("/admin/donnees/import" in e for e in ecarts)     # RouteEnvoiAdmin
    assert any("/planning/admin" in e for e in ecarts)


def test_admin_au_bureau_rend_la_connexion_et_le_dit(bureau):
    r = bureau.get("/admin")
    assert r.status_code == 200
    assert "Vous êtes connecté avec le mot de passe du bureau." in r.text
    assert 'href="/admin/logout">Se déconnecter</a>' in r.text
    assert '<label for="mot_de_passe">Mot de passe</label>' in r.text
    assert "État du serveur" not in r.text          # pas le tableau de bord


def test_admin_sans_session_ne_parle_pas_du_bureau(anonyme):
    assert "mot de passe du bureau" not in anonyme.get("/admin").text


def test_les_ecrans_benevole_de_gestion_s_ouvrent_au_bureau(anonyme, bureau):
    """`/programme/gestion` et `/tombola/gestion` sont des pages BÉNÉVOLES
    (`exiger_jeton`) : le bureau les atteint sans jeton."""
    from app import modules
    conn = _connexion()
    try:
        modules.ecrire_etat_module(conn, "tombola", "tous")
        conn.commit()
    finally:
        conn.close()
    for chemin in ("/programme/gestion", "/tombola/gestion", "/scanner"):
        assert anonyme.get(chemin).status_code == 403, chemin
        assert bureau.get(chemin).status_code == 200, chemin


# ---------------------------------------------------------------------------
# 2. Les deux cookies ne se confondent pas
# ---------------------------------------------------------------------------
def test_un_identifiant_bureau_dans_le_cookie_admin_n_ouvre_rien(bases):
    _poser_bureau()
    sid = _session_bureau()
    c = _client()
    c.cookies.set(admin_auth.COOKIE_ADMIN, sid)
    assert c.get("/admin/motdepasse", follow_redirects=False).status_code == 303
    assert c.get("/scanner").status_code == 403
    assert not admin_auth.bureau_connecte(_requete(**{admin_auth.COOKIE_ADMIN: sid}))


def test_un_identifiant_admin_dans_le_cookie_bureau_n_ouvre_rien(admin):
    sid_admin = admin.cookies.get(admin_auth.COOKIE_ADMIN)
    assert sid_admin
    c = _client()
    c.cookies.set(admin_auth.COOKIE_BUREAU, sid_admin)
    assert c.get("/scanner").status_code == 403
    assert not admin_auth.bureau_connecte(_requete(**{admin_auth.COOKIE_BUREAU: sid_admin}))
    assert not admin_auth.admin_connecte(_requete(**{admin_auth.COOKIE_BUREAU: sid_admin}))


# ---------------------------------------------------------------------------
# 3. Une seule connexion, deux niveaux
# ---------------------------------------------------------------------------
def _login(c, mdp, **extra):
    return c.post("/admin/login", data={"mot_de_passe": mdp, **extra}, follow_redirects=False)


def test_mot_de_passe_admin_ouvre_l_admin(anonyme, _journal_isole):
    _poser_bureau()
    r = _login(anonyme, MDP_ADMIN)
    assert r.status_code == 303 and r.headers["location"] == "/admin"
    assert admin_auth.COOKIE_ADMIN in r.cookies
    assert admin_auth.COOKIE_BUREAU not in r.cookies
    assert _lignes_journal(_journal_isole)[-1]["qui"] == "admin"


def test_mot_de_passe_bureau_ouvre_le_bureau(anonyme, _journal_isole):
    _poser_bureau()
    r = _login(anonyme, MDP_BUREAU, suite="/admin/jeton")
    # `suite` ignoré : toutes ses cibles sont des pages d'administration.
    assert r.status_code == 303 and r.headers["location"] == "/admin"
    assert admin_auth.COOKIE_BUREAU in r.cookies
    assert admin_auth.COOKIE_ADMIN not in r.cookies
    entete = [v for v in r.headers.get_list("set-cookie")
              if v.startswith(admin_auth.COOKIE_BUREAU + "=")][0]
    assert f"Max-Age={admin_auth.DUREE_SESSION_BUREAU}" in entete
    assert "HttpOnly" in entete and "SameSite=lax" in entete
    ligne = _lignes_journal(_journal_isole)[-1]
    assert (ligne["action"], ligne["qui"]) == ("connexion_reussie", "bureau")
    assert ligne["appareil"] == r.cookies.get(services.COOKIE_APPAREIL)
    # Connecté au bureau : écrans bénévole oui, administration non.
    assert anonyme.get("/scanner").status_code == 200
    assert anonyme.get("/admin/jeton", follow_redirects=False).status_code == 303
    assert _nb_sessions() == 1


def test_mauvais_mot_de_passe_echoue_a_l_identique(anonyme):
    sans_bureau = _login(anonyme, "pas-le-bon-mot-de-passe")
    _poser_bureau()
    avec_bureau = _login(anonyme, "pas-le-bon-mot-de-passe")
    assert sans_bureau.status_code == avec_bureau.status_code == 403
    assert sans_bureau.text == avec_bureau.text
    assert _nb_sessions() == 0


def test_sans_mot_de_passe_bureau_rien_ne_l_ouvre(anonyme):
    for mdp in (MDP_BUREAU, "", admin_auth.MDP_EXEMPLE):
        assert _login(anonyme, mdp).status_code == 403
    assert _nb_sessions() == 0


def test_limitation_de_debit_partagee(anonyme):
    _poser_bureau()
    for _ in range(admin_auth.LIMITE_CONNEXION):
        assert _login(anonyme, "faux-mot-de-passe").status_code == 403
    # Le bon mot de passe du bureau n'échappe pas au même compteur.
    assert _login(anonyme, MDP_BUREAU).status_code == 429
    assert _nb_sessions() == 0


def test_deconnexion_ferme_les_deux_sessions(bases):
    _poser_bureau()
    c = _client()
    assert _login(c, MDP_BUREAU).status_code == 303
    assert _login(c, MDP_ADMIN).status_code == 303
    assert _nb_sessions() == 1
    r = c.get("/admin/logout", follow_redirects=False)
    assert r.status_code == 303
    poses = r.headers.get_list("set-cookie")
    for nom in (admin_auth.COOKIE_ADMIN, admin_auth.COOKIE_BUREAU):
        assert any(v.startswith(nom + "=") and "Max-Age=0" in v for v in poses), nom
    assert _nb_sessions() == 0
    assert c.get("/scanner").status_code == 403


# ---------------------------------------------------------------------------
# 4. Le mot de passe du bureau
# ---------------------------------------------------------------------------
def _poser_par_ecran(c, nouveau, confirmation=None):
    return c.post("/admin/motdepasse/bureau", data={
        "nouveau_bureau": nouveau,
        "confirmation_bureau": nouveau if confirmation is None else confirmation})


def test_ecran_dit_l_etat_sans_jamais_montrer_le_mot_de_passe(admin):
    page = admin.get("/admin/motdepasse").text
    assert "Aucun mot de passe du bureau : la connexion bureau est fermée." in page
    assert "Retirer le mot de passe du bureau" not in page
    assert '<h2 id="mdp-bureau">Mot de passe du bureau</h2>' in page
    for champ in ("nouveau_bureau", "confirmation_bureau"):
        assert re.search(rf'<label for="{champ}">', page)
        assert re.search(rf'id="{champ}"[^>]*autocomplete="new-password"', page)
    r = _poser_par_ecran(admin, MDP_BUREAU)
    assert "Mot de passe du bureau enregistré." in r.text
    assert "Les appareils connectés avec l&#39;ancien mot de passe devront se reconnecter." in r.text
    assert "Un mot de passe du bureau est défini." in r.text
    assert "Retirer le mot de passe du bureau…" in r.text
    conn = _connexion()
    try:
        empreinte = admin_auth.get_bureau_hash(conn)
    finally:
        conn.close()
    assert MDP_BUREAU not in r.text and empreinte.split("$")[-1] not in r.text


@pytest.mark.parametrize("nouveau,confirmation,motif", [
    ("court", None, "trop_court"),
    (admin_auth.MDP_EXEMPLE, None, "exemple"),
    (MDP_ADMIN, None, "identique_admin"),
    (MDP_BUREAU, "autre-chose-de-long", "confirmation"),
])
def test_refus_du_mot_de_passe_bureau(admin, _journal_isole, nouveau, confirmation, motif):
    from app.routes.admin import _MESSAGES_MOTDEPASSE_BUREAU
    r = _poser_par_ecran(admin, nouveau, confirmation)
    assert _MESSAGES_MOTDEPASSE_BUREAU[motif].replace("'", "&#39;") in r.text
    conn = _connexion()
    try:
        assert not admin_auth.bureau_configure(conn)
    finally:
        conn.close()
    ligne = _lignes_journal(_journal_isole)[-1]
    assert ligne["action"] == "motdepasse_bureau_change"
    assert ligne["ok"] is False and ligne["detail"] == motif


def test_l_admin_ne_peut_pas_prendre_le_mot_de_passe_du_bureau(admin):
    from app.routes.admin import _MESSAGES_MOTDEPASSE
    _poser_par_ecran(admin, MDP_BUREAU)
    r = admin.post("/admin/motdepasse", data={
        "ancien": MDP_ADMIN, "nouveau": MDP_BUREAU, "confirmation": MDP_BUREAU})
    assert _MESSAGES_MOTDEPASSE["identique_bureau"].replace("'", "&#39;") in r.text
    conn = _connexion()
    try:
        assert admin_auth.verifier_identifiants(conn, MDP_ADMIN)
        assert admin_auth.motif_refus_mdp_admin(conn, MDP_BUREAU) == "identique_bureau"
    finally:
        conn.close()


def test_le_script_de_reinitialisation_refuse_le_mot_de_passe_du_bureau(
        bases, monkeypatch, capsys):
    import io
    import sys
    from scripts import reinitialiser_mot_de_passe as script
    _poser_bureau()
    monkeypatch.setattr(sys, "stdin", io.StringIO(MDP_BUREAU + "\n"))
    assert script.main(["--stdin"]) == script.REFUS
    assert "celui du bureau" in capsys.readouterr().err
    conn = _connexion()
    try:
        assert admin_auth.verifier_identifiants(conn, MDP_ADMIN)
    finally:
        conn.close()


def test_changer_le_mot_de_passe_bureau_ferme_toutes_les_sessions(admin, _journal_isole):
    _poser_par_ecran(admin, MDP_BUREAU)
    a, b = _client(), _client()
    for c in (a, b):
        assert _login(c, MDP_BUREAU).status_code == 303
        assert c.get("/scanner").status_code == 200
    assert _nb_sessions() == 2
    _poser_par_ecran(admin, "nouveau-secret-bureau")
    assert _nb_sessions() == 0
    for c in (a, b):
        assert c.get("/scanner").status_code == 403
    ligne = _lignes_journal(_journal_isole)[-1]
    assert (ligne["action"], ligne["ok"]) == ("motdepasse_bureau_change", True)


def test_retirer_le_mot_de_passe_bureau(admin, _journal_isole):
    _poser_par_ecran(admin, MDP_BUREAU)
    c = _client()
    assert _login(c, MDP_BUREAU).status_code == 303
    # La confirmation : une page, rien n'est écrit.
    page = admin.get("/admin/motdepasse/bureau/retirer")
    assert page.status_code == 200 and 'name="confirmation" value="oui"' in page.text
    # Sans la case : la page revient, rien n'est retiré.
    r = admin.post("/admin/motdepasse/bureau/retirer", data={})
    assert "n&#39;a pas été retiré" in r.text
    assert _nb_sessions() == 1
    r = admin.post("/admin/motdepasse/bureau/retirer", data={"confirmation": "oui"})
    assert "Mot de passe du bureau retiré : la connexion bureau est fermée." in r.text
    assert "Aucun mot de passe du bureau : la connexion bureau est fermée." in r.text
    assert _nb_sessions() == 0
    assert _lignes_journal(_journal_isole)[-1]["action"] == "motdepasse_bureau_retire"
    assert c.get("/scanner").status_code == 403
    assert _login(c, MDP_BUREAU).status_code == 403
    # Plus rien à retirer : la confirmation ramène à l'écran du mot de passe.
    r = admin.get("/admin/motdepasse/bureau/retirer", follow_redirects=False)
    assert r.headers["location"] == "/admin/motdepasse"


def test_le_journal_ne_garde_ni_mot_de_passe_ni_empreinte(admin, _journal_isole):
    _poser_par_ecran(admin, MDP_BUREAU)
    _poser_par_ecran(admin, MDP_ADMIN)                  # refus identique_admin
    c = _client()
    _login(c, MDP_BUREAU)
    sid = c.cookies.get(admin_auth.COOKIE_BUREAU)
    admin.post("/admin/motdepasse/bureau/retirer", data={"confirmation": "oui"})
    texte = _journal_isole.read_text(encoding="utf-8")
    for interdit in (MDP_BUREAU, MDP_ADMIN, sid, admin_auth.empreinte_session(sid), "pbkdf2"):
        assert interdit not in texte
    actions = [l["action"] for l in _lignes_journal(_journal_isole)]
    assert "motdepasse_bureau_change" in actions and "motdepasse_bureau_retire" in actions


# ---------------------------------------------------------------------------
# 5. La base : empreinte seule, expiration, glissement, aucune lecture sans cookie
# ---------------------------------------------------------------------------
def test_seule_l_empreinte_est_stockee(bases):
    _poser_bureau()
    c = _client()
    _login(c, MDP_BUREAU)
    sid = c.cookies.get(admin_auth.COOKIE_BUREAU)
    assert sid
    octets = b"".join(p.read_bytes() for p in bases.glob("pret.db*"))
    assert sid.encode() not in octets
    assert admin_auth.empreinte_session(sid).encode() in octets
    assert MDP_BUREAU.encode() not in octets


def _horloge(monkeypatch, instant: datetime):
    monkeypatch.setattr(admin_auth, "_maintenant_utc", lambda: instant)


def _echeance(sid: str) -> str:
    conn = _connexion()
    try:
        return conn.execute("SELECT expire_le FROM sessions_bureau WHERE empreinte = ?",
                            (admin_auth.empreinte_session(sid),)).fetchone()[0]
    finally:
        conn.close()


def test_session_expiree_refusee_et_balayee(bases, monkeypatch):
    _poser_bureau()
    depart = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    _horloge(monkeypatch, depart)
    sid = _session_bureau()
    duree = timedelta(seconds=admin_auth.DUREE_SESSION_BUREAU)
    _horloge(monkeypatch, depart + duree + timedelta(seconds=1))
    assert not admin_auth.bureau_connecte(_requete(**{admin_auth.COOKIE_BUREAU: sid}))
    # Balayage paresseux au passage d'une connexion bureau.
    _session_bureau()
    assert _nb_sessions() == 1
    assert not admin_auth.bureau_connecte(_requete(**{admin_auth.COOKIE_BUREAU: sid}))


def test_le_glissement_s_ecrit_au_plus_une_fois_par_jour(bases, monkeypatch):
    _poser_bureau()
    depart = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    duree = timedelta(seconds=admin_auth.DUREE_SESSION_BUREAU)
    _horloge(monkeypatch, depart)
    sid = _session_bureau()
    initiale = _echeance(sid)
    ecritures = []
    reel = admin_auth.get_connection

    def compter():
        conn = reel()
        conn.set_trace_callback(
            lambda sql: ecritures.append(sql) if sql.lstrip().upper().startswith("UPDATE") else None)
        return conn
    monkeypatch.setattr(admin_auth, "get_connection", compter)

    # Toute la première journée : reconnue, rien d'écrit.
    for heures in (1, 12, 23):
        _horloge(monkeypatch, depart + timedelta(hours=heures))
        requete = _requete(**{admin_auth.COOKIE_BUREAU: sid})
        assert admin_auth.bureau_connecte(requete)
        assert not getattr(requete.state, admin_auth.ETAT_RAFRAICHIR_BUREAU, False)
    assert ecritures == [] and _echeance(sid) == initiale

    # Plus d'un jour après : une écriture, l'échéance repart pour 90 jours,
    # et la requête demande que le cookie soit reposé.
    lendemain = depart + timedelta(days=1, minutes=1)
    _horloge(monkeypatch, lendemain)
    requete = _requete(**{admin_auth.COOKIE_BUREAU: sid})
    assert admin_auth.bureau_connecte(requete)
    assert getattr(requete.state, admin_auth.ETAT_RAFRAICHIR_BUREAU)
    assert len(ecritures) == 1
    assert _echeance(sid) == (lendemain + duree).isoformat(timespec="seconds")

    # Le même jour, plus rien.
    _horloge(monkeypatch, lendemain + timedelta(hours=5))
    assert admin_auth.bureau_connecte(_requete(**{admin_auth.COOKIE_BUREAU: sid}))
    assert len(ecritures) == 1


def test_le_glissement_repose_le_cookie(bases, monkeypatch):
    _poser_bureau()
    depart = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    _horloge(monkeypatch, depart)
    c = _client()
    _login(c, MDP_BUREAU)
    r = c.get("/scanner")
    assert not any(v.startswith(admin_auth.COOKIE_BUREAU + "=")
                   for v in r.headers.get_list("set-cookie"))
    _horloge(monkeypatch, depart + timedelta(days=2))
    r = c.get("/scanner")
    assert r.status_code == 200
    poses = [v for v in r.headers.get_list("set-cookie")
             if v.startswith(admin_auth.COOKIE_BUREAU + "=")]
    assert len(poses) == 1 and f"Max-Age={admin_auth.DUREE_SESSION_BUREAU}" in poses[0]


def test_glissement_impossible_ne_bloque_pas(bases, monkeypatch):
    """Base occupée au moment d'écrire le glissement : la session reste
    reconnue, rien ne remonte."""
    _poser_bureau()
    depart = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    _horloge(monkeypatch, depart)
    sid = _session_bureau()
    _horloge(monkeypatch, depart + timedelta(days=3))
    verrou = sqlite3.connect(bases / "pret.db")
    verrou.execute("BEGIN IMMEDIATE")
    try:
        requete = _requete(**{admin_auth.COOKIE_BUREAU: sid})
        assert admin_auth.bureau_connecte(requete)
        assert not getattr(requete.state, admin_auth.ETAT_RAFRAICHIR_BUREAU, False)
    finally:
        verrou.rollback()
        verrou.close()


def test_sans_cookie_aucune_lecture_en_base(bases, monkeypatch):
    def interdit():
        raise AssertionError("bureau_connecte a ouvert la base sans cookie")
    monkeypatch.setattr(admin_auth, "get_connection", interdit)
    assert admin_auth.bureau_connecte(_requete()) is False
    assert admin_auth.bureau_connecte(SimpleNamespace(cookies={})) is False


def test_resultat_memorise_pour_la_requete(bases, monkeypatch):
    _poser_bureau()
    sid = _session_bureau()
    appels = []
    reel = admin_auth._lire_session_bureau
    monkeypatch.setattr(admin_auth, "_lire_session_bureau",
                        lambda s: appels.append(s) or reel(s))
    requete = _requete(**{admin_auth.COOKIE_BUREAU: sid})
    assert admin_auth.bureau_connecte(requete) and admin_auth.bureau_connecte(requete)
    assert auth.peut_ecrire(requete) and journal._qui(requete) == "bureau"
    assert len(appels) == 1


# ---------------------------------------------------------------------------
# 6. Bureau ⊃ bénévole ; journal
# ---------------------------------------------------------------------------
def test_peut_ecrire_au_bureau_meme_jeton_expire(bureau, anonyme):
    conn = _connexion()
    try:
        services.ecrire_parametre(conn, "pret_token_expire",
                                  (datetime.now(timezone.utc) - timedelta(days=1))
                                  .isoformat(timespec="seconds"))
        conn.commit()
        assert auth.jeton_expire(conn)
    finally:
        conn.close()
    assert bureau.get("/scanner").status_code == 200
    jeton_seul = _client()
    jeton_seul.cookies.set(auth.COOKIE_NAME, JETON)
    assert jeton_seul.get("/scanner").status_code == 403


def test_qui_vaut_bureau(bases, monkeypatch):
    _poser_bureau()
    sid = _session_bureau()
    assert journal._qui(_requete(**{admin_auth.COOKIE_BUREAU: sid})) == "bureau"
    # Avec le jeton aussi : toujours « bureau ».
    assert journal._qui(_requete(**{admin_auth.COOKIE_BUREAU: sid,
                                    auth.COOKIE_NAME: JETON})) == "bureau"
    # Mode ouvert (aucun jeton) : le bureau reste « bureau », pas « indéterminé ».
    monkeypatch.delenv("PRET_TOKEN")
    assert journal._qui(_requete(**{admin_auth.COOKIE_BUREAU: sid})) == "bureau"
    assert journal._qui(_requete()) == "indetermine"


def test_qui_admin_l_emporte_sur_bureau(admin):
    _poser_bureau()
    sid = _session_bureau()
    requete = _requete(**{admin_auth.COOKIE_BUREAU: sid,
                          admin_auth.COOKIE_ADMIN: admin.cookies.get(admin_auth.COOKIE_ADMIN)})
    assert journal._qui(requete) == "admin"


def test_les_actions_nouvelles_sont_au_vocabulaire():
    assert {"motdepasse_bureau_change", "motdepasse_bureau_retire"} <= journal.ACTIONS


# ---------------------------------------------------------------------------
# Registre des appareils (POINT 5)
# ---------------------------------------------------------------------------
def test_registre_facette_bureau(bases):
    _poser_bureau()
    c = _client()
    # D'abord bénévole, puis bureau : la facette bénévole n'est pas effacée.
    c.get(f"/acces?jeton={JETON}")
    appareil = c.cookies.get(services.COOKIE_APPAREIL)
    assert appareil
    _login(c, MDP_BUREAU)
    conn = _connexion()
    try:
        ligne = conn.execute("SELECT role, generation FROM appareils WHERE appareil = ?",
                             (appareil,)).fetchone()
        assert ligne["role"] == "bureau" and ligne["generation"] is not None
        ouverts = admin_auth.appareils_bureau_ouverts(conn)
        assert ouverts == {appareil}
        registre = services.lister_appareils(
            conn, services.empreinte_jeton(JETON), set(), ouverts)
    finally:
        conn.close()
    (a,) = registre["actifs"]
    assert a["bureau_actif"] and a["benevole_actif"] and not a["admin_actif"]


def test_appareil_bureau_sans_session_est_session_fermee(bases):
    conn = _connexion()
    try:
        services.enregistrer_appareil(conn, "B0B0B0", "bureau")
        registre = services.lister_appareils(conn, None, set(),
                                             admin_auth.appareils_bureau_ouverts(conn))
    finally:
        conn.close()
    assert registre["actifs"] == []
    assert registre["perimes"][0]["motif"] == "session_fermee"


def test_page_jeton_affiche_le_role_bureau(admin):
    _poser_bureau()
    c = _client()
    _login(c, MDP_BUREAU)
    page = admin.get("/admin/jeton").text
    assert '<span class="badge badge-ok">Bureau</span>' in page
    # Une fois la session fermée : le rôle « Bureau » parmi les périmés.
    c.get("/admin/logout")
    page = admin.get("/admin/jeton").text
    assert '<span class="cartes-libelle">Rôle</span> Bureau</td>' in page


# ---------------------------------------------------------------------------
# 7. Une base de la version d'avant
# ---------------------------------------------------------------------------
def test_base_d_avant_demarre_et_la_connexion_admin_est_inchangee(bases):
    from app import db
    conn = _connexion()
    try:
        conn.execute("DROP TABLE sessions_bureau")
        conn.commit()
        assert not admin_auth.bureau_configure(conn)
    finally:
        conn.close()
    # Avant le redémarrage : un cookie bureau quelconque n'ouvre rien et ne
    # lève rien, même sans la table.
    assert not admin_auth.bureau_connecte(_requete(**{admin_auth.COOKIE_BUREAU: "x"}))
    db.init_db()                                   # le démarrage
    conn = _connexion()
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    finally:
        conn.close()
    assert "sessions_bureau" in tables
    c = _client()
    r = _login(c, MDP_ADMIN)
    assert r.status_code == 303 and r.headers["location"] == "/admin"
    assert admin_auth.COOKIE_BUREAU not in r.cookies
    assert c.get("/admin").status_code == 200
    assert _nb_sessions() == 0
