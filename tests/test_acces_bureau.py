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

import html
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.routing import APIRoute

from app import admin_auth, auth, journal, services
from app.routes import admin as admin_routes
from app.routes.admin import REFUS_RESERVE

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
# 1. Le cœur : le PÉRIMÈTRE du bureau (lot bureau-2), refus par défaut
# ---------------------------------------------------------------------------
# LA LISTE DU PÉRIMÈTRE, seul endroit qui l'énumère — à relire par Simon.
# (méthode, chemin tel que FastAPI le déclare). Toute route GET ou POST de
# `/admin` et `/planning/admin` qui N'Y EST PAS doit refuser le bureau
# (redirection `REFUS_RESERVE`) ; toute route qui y est doit l'accepter. Une
# route ajoutée demain reste donc à l'administrateur tant qu'on ne l'inscrit
# pas ici ET qu'elle n'appelle pas `_garde_bureau` en propre.
OUVERTES_AU_BUREAU: frozenset[tuple[str, str]] = frozenset({
    # --- Aide
    ("GET", "/admin/aide"),
    # --- Jeux et boîtes : recherche, fiche d'un jeu et toutes ses sous-routes, création
    ("GET", "/admin/jeu-nouveau"),
    ("POST", "/admin/jeu-nouveau"),
    ("GET", "/admin/jeu/{reference_titre}"),
    ("POST", "/admin/jeu/{reference_titre}/bgg/absent"),
    ("POST", "/admin/jeu/{reference_titre}/bgg/chercher"),
    ("POST", "/admin/jeu/{reference_titre}/bgg/present"),
    ("POST", "/admin/jeu/{reference_titre}/bgg/recuperer"),
    ("POST", "/admin/jeu/{reference_titre}/bgg/relier"),
    ("POST", "/admin/jeu/{reference_titre}/exemplaire"),
    ("POST", "/admin/jeu/{reference_titre}/exemplaire/{id_exemplaire}/emplacement-evenement"),
    ("POST", "/admin/jeu/{reference_titre}/exemplaire/{id_exemplaire}/emplacement-local"),
    ("POST", "/admin/jeu/{reference_titre}/exemplaire/{id_exemplaire}/remettre"),
    ("GET", "/admin/jeu/{reference_titre}/exemplaire/{id_exemplaire}/retirer"),
    ("POST", "/admin/jeu/{reference_titre}/exemplaire/{id_exemplaire}/retirer"),
    ("GET", "/admin/jeu/{reference_titre}/lettres/effacer"),
    ("POST", "/admin/jeu/{reference_titre}/lettres/effacer"),
    ("POST", "/admin/jeu/{reference_titre}/modifier"),
    ("GET", "/admin/jeu/{reference_titre}/rattacher"),
    ("POST", "/admin/jeu/{reference_titre}/rattacher"),
    ("GET", "/admin/jeux"),
    ("POST", "/admin/jeux/bgg/recuperer"),
    # --- Jeux et boîtes : étiquettes (code, PDF, éphémères, libérer)
    ("GET", "/admin/etiquette/{id_exemplaire}.png"),
    ("GET", "/admin/etiquettes"),
    ("POST", "/admin/etiquettes/code"),
    ("POST", "/admin/etiquettes/ephemeres"),
    ("GET", "/admin/etiquettes/ephemeres/liberer"),
    ("POST", "/admin/etiquettes/ephemeres/liberer"),
    ("POST", "/admin/etiquettes/pdf"),
    # --- Jeux et boîtes : rangement et toutes ses sous-routes
    ("GET", "/admin/rangement"),
    ("POST", "/admin/rangement/contexte"),
    ("POST", "/admin/rangement/emplacements"),
    ("POST", "/admin/rangement/emplacements/{id_emplacement:int}/archiver"),
    ("POST", "/admin/rangement/emplacements/{id_emplacement:int}/descendre"),
    ("POST", "/admin/rangement/emplacements/{id_emplacement:int}/monter"),
    ("POST", "/admin/rangement/emplacements/{id_emplacement:int}/reactiver"),
    ("POST", "/admin/rangement/emplacements/{id_emplacement:int}/renommer"),
    ("GET", "/admin/rangement/emplacements/{id_emplacement:int}/supprimer"),
    ("POST", "/admin/rangement/emplacements/{id_emplacement:int}/supprimer"),
    ("GET", "/admin/rangement/ranger"),
    ("POST", "/admin/rangement/ranger/appliquer"),
    ("POST", "/admin/rangement/visibilite"),
    # --- Jeux et boîtes : carnet de maintenance et ses catégories
    ("GET", "/admin/categories-signalement"),
    ("POST", "/admin/categories-signalement"),
    ("POST", "/admin/categories-signalement/{id_categorie:int}/archiver"),
    ("POST", "/admin/categories-signalement/{id_categorie:int}/descendre"),
    ("POST", "/admin/categories-signalement/{id_categorie:int}/monter"),
    ("POST", "/admin/categories-signalement/{id_categorie:int}/reactiver"),
    ("POST", "/admin/categories-signalement/{id_categorie:int}/renommer"),
    ("GET", "/admin/categories-signalement/{id_categorie:int}/supprimer"),
    ("POST", "/admin/categories-signalement/{id_categorie:int}/supprimer"),
    ("GET", "/admin/signalements"),
    ("GET", "/admin/signalements/export.pdf"),
    ("GET", "/admin/signalements/export.xlsx"),
    ("POST", "/admin/signalements/{id_signalement:int}/traiter"),
    # --- Jeux et boîtes : jeux demandés (liste, fusionner, supprimer, export ; PAS la purge)
    ("GET", "/admin/jeux-demandes"),
    ("GET", "/admin/jeux-demandes/export.xlsx"),
    ("POST", "/admin/jeux-demandes/fusionner"),
    ("POST", "/admin/jeux-demandes/supprimer"),
    # --- L'événement : nom, date, créer une édition (PAS la supprimer)
    ("GET", "/admin/evenement"),
    ("POST", "/admin/evenement"),
    ("POST", "/admin/evenement/editions"),
    # --- L'événement : import de la trame du programme
    ("GET", "/admin/creneaux/importer"),
    ("POST", "/admin/creneaux/importer"),
    ("GET", "/admin/creneaux/importer/coller"),
    ("POST", "/admin/creneaux/importer/coller"),
    ("GET", "/admin/creneaux/importer/confirmer"),
    ("POST", "/admin/creneaux/importer/confirmer"),
    ("GET", "/admin/creneaux/trame.xlsx"),
    # --- L'événement : types, publics, lieux du programme
    ("GET", "/admin/programme-lieux"),
    ("POST", "/admin/programme-lieux"),
    ("POST", "/admin/programme-lieux/{id_entree:int}/archiver"),
    ("POST", "/admin/programme-lieux/{id_entree:int}/descendre"),
    ("POST", "/admin/programme-lieux/{id_entree:int}/monter"),
    ("POST", "/admin/programme-lieux/{id_entree:int}/reactiver"),
    ("POST", "/admin/programme-lieux/{id_entree:int}/renommer"),
    ("GET", "/admin/programme-lieux/{id_entree:int}/supprimer"),
    ("POST", "/admin/programme-lieux/{id_entree:int}/supprimer"),
    ("GET", "/admin/programme-publics"),
    ("POST", "/admin/programme-publics"),
    ("POST", "/admin/programme-publics/{id_entree:int}/archiver"),
    ("POST", "/admin/programme-publics/{id_entree:int}/descendre"),
    ("POST", "/admin/programme-publics/{id_entree:int}/monter"),
    ("POST", "/admin/programme-publics/{id_entree:int}/reactiver"),
    ("POST", "/admin/programme-publics/{id_entree:int}/renommer"),
    ("GET", "/admin/programme-publics/{id_entree:int}/supprimer"),
    ("POST", "/admin/programme-publics/{id_entree:int}/supprimer"),
    ("GET", "/admin/programme-types"),
    ("POST", "/admin/programme-types"),
    ("POST", "/admin/programme-types/{id_entree:int}/archiver"),
    ("POST", "/admin/programme-types/{id_entree:int}/descendre"),
    ("POST", "/admin/programme-types/{id_entree:int}/monter"),
    ("POST", "/admin/programme-types/{id_entree:int}/reactiver"),
    ("POST", "/admin/programme-types/{id_entree:int}/renommer"),
    ("GET", "/admin/programme-types/{id_entree:int}/supprimer"),
    ("POST", "/admin/programme-types/{id_entree:int}/supprimer"),
    # --- L'événement : écran de salle
    ("GET", "/admin/ecran-salle"),
    ("POST", "/admin/ecran-salle"),
    ("POST", "/admin/ecran-salle/alerte"),
    ("POST", "/admin/ecran-salle/annonce"),
    ("POST", "/admin/ecran-salle/annonce/effacer"),
    ("POST", "/admin/ecran-salle/benevoles"),
    # --- L'événement : planning bénévole, toutes les routes SAUF la purge
    ("GET", "/planning/admin"),
    ("POST", "/planning/admin/creer"),
    ("POST", "/planning/admin/demo"),
    ("GET", "/planning/admin/{ev:int}"),
    ("POST", "/planning/admin/{ev:int}/affectation/{id_aff:int}/remplacer"),
    ("POST", "/planning/admin/{ev:int}/affectation/{id_aff:int}/retirer"),
    ("POST", "/planning/admin/{ev:int}/affectation/{id_aff:int}/verrou"),
    ("POST", "/planning/admin/{ev:int}/affecter"),
    ("POST", "/planning/admin/{ev:int}/besoins"),
    ("GET", "/planning/admin/{ev:int}/case/{id_creneau:int}/{id_poste:int}"),
    ("POST", "/planning/admin/{ev:int}/creneau"),
    ("GET", "/planning/admin/{ev:int}/creneau/{id_creneau:int}/editer"),
    ("POST", "/planning/admin/{ev:int}/creneau/{id_creneau:int}/editer"),
    ("GET", "/planning/admin/{ev:int}/creneau/{id_creneau:int}/supprimer"),
    ("POST", "/planning/admin/{ev:int}/creneau/{id_creneau:int}/supprimer"),
    ("POST", "/planning/admin/{ev:int}/etat"),
    ("GET", "/planning/admin/{ev:int}/export.pdf"),
    ("GET", "/planning/admin/{ev:int}/export.xlsx"),
    ("POST", "/planning/admin/{ev:int}/poste"),
    ("GET", "/planning/admin/{ev:int}/poste/{id_poste:int}/supprimer"),
    ("POST", "/planning/admin/{ev:int}/poste/{id_poste:int}/supprimer"),
    ("POST", "/planning/admin/{ev:int}/prefiller"),
    # --- Rendez-vous (« Hors événement » avant le lot menu-admin-1) : tout le module
    ("GET", "/admin/rendez-vous"),
    ("GET", "/admin/rendez-vous/bilan"),
    ("GET", "/admin/rendez-vous/bilan/export.pdf"),
    ("GET", "/admin/rendez-vous/bilan/export.xlsx"),
    ("GET", "/admin/rendez-vous/creer"),
    ("GET", "/admin/rendez-vous/lieux"),
    ("POST", "/admin/rendez-vous/lieux"),
    ("POST", "/admin/rendez-vous/lieux/{id_lieu:int}/archiver"),
    ("POST", "/admin/rendez-vous/lieux/{id_lieu:int}/descendre"),
    ("POST", "/admin/rendez-vous/lieux/{id_lieu:int}/modifier"),
    ("POST", "/admin/rendez-vous/lieux/{id_lieu:int}/monter"),
    ("POST", "/admin/rendez-vous/lieux/{id_lieu:int}/reactiver"),
    ("GET", "/admin/rendez-vous/nouveau"),
    ("POST", "/admin/rendez-vous/nouveau"),
    ("GET", "/admin/rendez-vous/passes"),
    ("GET", "/admin/rendez-vous/publier"),
    ("GET", "/admin/rendez-vous/publier/programme.png"),
    ("GET", "/admin/rendez-vous/reguliers/nouveau"),
    ("POST", "/admin/rendez-vous/reguliers/nouveau"),
    ("GET", "/admin/rendez-vous/reguliers/{id_regulier:int}"),
    ("POST", "/admin/rendez-vous/reguliers/{id_regulier:int}"),
    ("GET", "/admin/rendez-vous/reguliers/{id_regulier:int}/archiver"),
    ("POST", "/admin/rendez-vous/reguliers/{id_regulier:int}/archiver"),
    ("POST", "/admin/rendez-vous/reguliers/{id_regulier:int}/reactiver"),
    ("GET", "/admin/rendez-vous/valises"),
    ("POST", "/admin/rendez-vous/valises"),
    ("GET", "/admin/rendez-vous/valises/{id_sortie:int}"),
    ("POST", "/admin/rendez-vous/valises/{id_sortie:int}/annuler"),
    ("GET", "/admin/rendez-vous/valises/{id_sortie:int}/liste.pdf"),
    ("POST", "/admin/rendez-vous/valises/{id_sortie:int}/modifier"),
    ("GET", "/admin/rendez-vous/valises/{id_sortie:int}/retour"),
    ("POST", "/admin/rendez-vous/valises/{id_sortie:int}/retour/cases"),
    ("POST", "/admin/rendez-vous/valises/{id_sortie:int}/retour/ranger"),
    ("GET", "/admin/rendez-vous/valises/{id_sortie:int}/retour/saisie"),
    ("GET", "/admin/rendez-vous/valises/{id_sortie:int}/retour/{id_exemplaire}"),
    ("POST", "/admin/rendez-vous/valises/{id_sortie:int}/retrouve"),
    ("POST", "/admin/rendez-vous/valises/{id_sortie:int}/rouvrir"),
    ("POST", "/admin/rendez-vous/valises/{id_sortie:int}/signaler"),
    ("POST", "/admin/rendez-vous/valises/{id_sortie:int}/terminer"),
    ("GET", "/admin/rendez-vous/{id_rendez_vous:int}"),
    ("POST", "/admin/rendez-vous/{id_rendez_vous:int}/annuler"),
    ("POST", "/admin/rendez-vous/{id_rendez_vous:int}/compter"),
    ("POST", "/admin/rendez-vous/{id_rendez_vous:int}/emplacements"),
    ("POST", "/admin/rendez-vous/{id_rendez_vous:int}/emplacements/{id_emplacement:int}/retirer"),
    ("POST", "/admin/rendez-vous/{id_rendez_vous:int}/frequentation"),
    ("POST", "/admin/rendez-vous/{id_rendez_vous:int}/jeux"),
    ("POST", "/admin/rendez-vous/{id_rendez_vous:int}/joue"),
    ("POST", "/admin/rendez-vous/{id_rendez_vous:int}/joue/annuler"),
    ("POST", "/admin/rendez-vous/{id_rendez_vous:int}/modifier"),
    ("POST", "/admin/rendez-vous/{id_rendez_vous:int}/ranger"),
    ("POST", "/admin/rendez-vous/{id_rendez_vous:int}/retablir"),
    ("POST", "/admin/rendez-vous/{id_rendez_vous:int}/supprimer"),
    ("GET", "/admin/rendez-vous/{id_rendez_vous:int}/visuel.png"),
    # --- Données éditoriales : consultation seule (PAS les purges)
    ("GET", "/admin/organisation-interne"),
    ("GET", "/admin/palmares"),
    # --- Accès bénévole : la page (vue réduite) et « Prolonger » seulement
    ("GET", "/admin/jeton"),
    ("POST", "/admin/jeton/prolonger"),
})

_PARAMETRE = re.compile(r"\{[^}]+\}")


def _modeles(methode: str) -> list[str]:
    """Les chemins MODÈLES (tels que déclarés) des routes d'administration."""
    from app.main import app
    return sorted({r.path for r in app.routes
                   if isinstance(r, APIRoute) and methode in r.methods
                   and r.path.startswith(PREFIXES_ADMIN)})


def _routes(methode: str) -> list[str]:
    """Les chemins concrets des routes d'administration pour `methode`."""
    return sorted({_PARAMETRE.sub("1", m) for m in _modeles(methode)})


# `/admin` : la porte d'entrée, rendue au bureau comme son tableau de bord
# (POINT 3, testé à part). `/admin/logout` : fermerait la session du client
# témoin au milieu de la boucle (testée à part). `/admin/login` : la connexion.
_HORS_BOUCLE = {"/admin", "/admin/logout", "/admin/login"}

# La réponse de refus au bureau : la seule à distinguer « réservée » de
# « ouverte ». Une route ouverte appelée avec des paramètres quelconques peut
# répondre 404 ou rediriger ailleurs : « ouverte », c'est « pas ce refus ».
_REFUS = (303, REFUS_RESERVE)

# Routes OUVERTES qui lèvent une exception quand on les appelle à vide : un
# défaut connu, hors lot, qui ne dit rien du périmètre. Toute autre exception
# est un écart (la route a tourné pour de vrai, et levé).
EXCEPTIONS_CONNUES = {
    ("POST", "/admin/jeu/{reference_titre}/exemplaire"): (
        "défaut antérieur au lot bureau-2 : `services.ajouter_exemplaire` lève "
        "« Titre inconnu » sur un jeu absent (compte rendu bureau-1)"),
}


def _ecarts(anonyme, bureau, methode: str,
            ouvertes: frozenset = OUVERTES_AU_BUREAU) -> list[str]:
    """
    Les routes où le bureau n'obtient pas ce que le périmètre prévoit :
    - inscrite dans `ouvertes` et pourtant refusée (redirection de refus) ;
    - non inscrite et pourtant pas refusée — exception levée comprise.
    L'anonyme, lui, n'obtient JAMAIS la redirection de refus : il va à la
    connexion, comme avant le lot (ou 422, quand FastAPI refuse un formulaire
    incomplet avant même la garde — rien n'a tourné).
    """
    ecarts = []
    for modele in _modeles(methode):
        chemin = _PARAMETRE.sub("1", modele)
        if chemin in _HORS_BOUCLE:
            continue
        cle = (methode, modele)
        envoyer = anonyme.get if methode == "GET" else anonyme.post
        r_anon = envoyer(chemin, follow_redirects=False)
        anon = (r_anon.status_code, r_anon.headers.get("location"))
        vers_connexion = anon[0] == 303 and (anon[1] or "").startswith("/admin")
        if not (vers_connexion or anon[0] == 422) or anon == _REFUS:
            ecarts.append(f"{methode} {chemin} : {anon} sans session")
        envoyer = bureau.get if methode == "GET" else bureau.post
        try:
            r_bureau = envoyer(chemin, follow_redirects=False)
        except Exception as exc:   # la route a tourné pour de vrai, et levé
            if cle not in ouvertes or cle not in EXCEPTIONS_CONNUES:
                ecarts.append(f"{methode} {chemin} : exception au bureau ({exc!r})")
            continue
        obtenu = (r_bureau.status_code, r_bureau.headers.get("location"))
        refusee = obtenu == _REFUS
        if cle in ouvertes and refusee:
            ecarts.append(f"{methode} {modele} : inscrite au périmètre, refusée au bureau")
        elif cle not in ouvertes and not refusee:
            ecarts.append(f"{methode} {modele} : hors périmètre, {obtenu} au bureau")
    return ecarts


def test_les_routes_enumerees_sont_bien_celles_de_l_administration(bases):
    gets = _routes("GET")
    assert len(gets) > 50
    assert "/admin/motdepasse" in gets and "/admin/rendez-vous" in gets
    assert any(c.startswith("/planning/admin") for c in gets)
    assert "/admin/sauvegarde/export" in gets


def test_le_perimetre_ne_nomme_que_des_routes_qui_existent(bases):
    """Une entrée qui ne correspond plus à aucune route ferait de la liste
    un tampon : elle échoue."""
    existantes = {(m, p) for m in ("GET", "POST") for p in _modeles(m)}
    assert OUVERTES_AU_BUREAU - existantes == set()
    assert not any(p in _HORS_BOUCLE for _, p in OUVERTES_AU_BUREAU)
    assert set(EXCEPTIONS_CONNUES) <= OUVERTES_AU_BUREAU


def test_perimetre_du_bureau_get(anonyme, bureau):
    assert _ecarts(anonyme, bureau, "GET") == []


def test_perimetre_du_bureau_post(anonyme, bureau):
    """Toutes les routes POST, pas un échantillon : les gardes
    (`routes/admin.py`, `planning/routes.py`, `routes/rendez_vous.py`,
    `RouteEnvoiAdmin` et `RouteEnvoiBureau`) y passent toutes."""
    posts = _routes("POST")
    assert "/admin/donnees/import" in posts            # RouteEnvoiAdmin
    assert "/admin/creneaux/importer" in posts         # RouteEnvoiBureau
    assert any(c.startswith("/admin/rendez-vous") for c in posts)
    assert any(c.startswith("/planning/admin") for c in posts)
    assert _ecarts(anonyme, bureau, "POST") == []


def test_le_detecteur_voit_une_garde_qui_s_ouvrirait(anonyme, bureau, monkeypatch):
    """Le test de périmètre ÉCHOUE POUR DE VRAI dans le premier sens : si
    `admin_connecte` acceptait le bureau, les routes réservées s'ouvriraient
    et le détecteur les nomme."""
    session_admin = admin_auth.admin_connecte
    monkeypatch.setattr(admin_auth, "admin_connecte",
                        lambda r: session_admin(r) or admin_auth.bureau_connecte(r))
    ecarts = _ecarts(anonyme, bureau, "GET")
    assert any("/admin/motdepasse " in e for e in ecarts)
    assert any("/admin/supervision " in e for e in ecarts)
    assert any("/planning/admin/{ev:int}/purger" in e for e in ecarts)
    ecarts = _ecarts(anonyme, bureau, "POST")
    assert any("/admin/donnees/import " in e for e in ecarts)     # RouteEnvoiAdmin
    assert any("/admin/palmares/purger" in e for e in ecarts)


def test_le_detecteur_voit_une_route_retiree_du_perimetre(anonyme, bureau):
    """Et dans l'autre sens : une route retirée de la liste, mais toujours
    ouverte par son code, est nommée."""
    retirees = {("GET", "/admin/aide"), ("POST", "/admin/jeton/prolonger"),
                ("POST", "/admin/creneaux/importer")}
    moins = OUVERTES_AU_BUREAU - retirees
    assert _ecarts(anonyme, bureau, "GET", moins) == [
        "GET /admin/aide : hors périmètre, (200, None) au bureau"]
    ecarts = _ecarts(anonyme, bureau, "POST", moins)
    assert len(ecarts) == 2
    assert any(e.startswith("POST /admin/jeton/prolonger : hors périmètre") for e in ecarts)
    assert any(e.startswith("POST /admin/creneaux/importer : hors périmètre") for e in ecarts)


def test_le_refus_au_bureau_n_est_pas_l_ecran_de_connexion(anonyme, bureau):
    """Le bureau va à son tableau de bord, qui le dit ; l'anonyme, à la
    connexion (y compris le `?suite=` des rendez-vous, inchangé)."""
    r = bureau.get("/admin/motdepasse", follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == _REFUS
    page = bureau.get(r.headers["location"]).text
    assert admin_routes.MESSAGES_REFUS["reserve"] == "Cette page est réservée à l'administrateur."
    assert html.escape(admin_routes.MESSAGES_REFUS["reserve"], quote=False) in html.unescape(page)
    r = anonyme.get("/admin/motdepasse", follow_redirects=False)
    assert r.headers["location"] == "/admin"
    r = anonyme.get("/admin/rendez-vous/bilan", follow_redirects=False)
    assert r.headers["location"] == "/admin?suite=/admin/rendez-vous/bilan"
    assert bureau.get("/admin/rendez-vous/bilan", follow_redirects=False).status_code == 200


def test_le_message_de_refus_vient_d_un_code_jamais_de_l_adresse(bureau, anonyme):
    page = bureau.get("/admin?refus=<b>pirate</b>").text
    assert "pirate" not in page
    assert "réservée à l'administrateur" not in page
    # L'anonyme ne voit pas le message : l'écran de connexion, tel quel.
    assert "réservée à l'administrateur" not in anonyme.get("/admin?refus=reserve").text


def test_envoi_de_fichier_refuse_au_bureau_avant_lecture_du_corps(bureau, monkeypatch):
    """SEC-14 pour les deux niveaux : la garde de l'envoi du catalogue refuse
    le bureau SANS lire le corps ; l'import de la trame l'accepte."""
    from starlette.requests import Request as RequeteStarlette

    lus = []
    lire = RequeteStarlette.form

    def espion(self, *a, **k):
        lus.append(self.url.path)
        return lire(self, *a, **k)

    monkeypatch.setattr(RequeteStarlette, "form", espion)
    r = bureau.post("/admin/donnees/import", files={"fichier": ("a.csv", b"x" * 2048)},
                    follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == _REFUS
    assert lus == []
    r = bureau.post("/admin/creneaux/importer", files={"fichier": ("a.xlsx", b"x")},
                    follow_redirects=False)
    assert r.headers.get("location") != REFUS_RESERVE


# ---------------------------------------------------------------------------
# 1 bis. Menu et gardes alignés ; pages mixtes ; tableau de bord ; gabarits
# ---------------------------------------------------------------------------
def test_menu_et_gardes_alignes(bureau):
    """Toute entrée ouverte au bureau (niveau bureau ou en dessous) mène à une
    route du périmètre ; toute entrée administrateur seul, à une route qui n'y
    est pas. Les entrées qui mènent à une page BÉNÉVOLE (`/programme/gestion`,
    `/tombola/gestion`, les pages du comptoir de « Jeux et boîtes », celles
    des bénévoles de « Tournois et programme ») ne
    relèvent pas de la liste : le bureau les ouvre comme un bénévole. Le
    niveau se compare aux valeurs d'`app/sections.py` (lot grand-ecran-2),
    jamais à un littéral.

    Lot grand-ecran-3 : TOUTES les sections inscrites, accueils et renvois
    compris, pas seulement l'administration ; et toute entrée de niveau
    BÉNÉVOLE mène à une route que le seul jeton ouvre (client sans session
    d'administration ni du bureau)."""
    from app import admin_menu, sections
    from app.sections import Niveau
    ouvertes_get = {p for m, p in OUVERTES_AU_BUREAU if m == "GET"}
    benevole = _client()
    assert benevole.get(f"/acces?jeton={JETON}", follow_redirects=False).status_code in (302, 303, 307)
    vues = 0
    for section in sections.inscrites():
        for cle, e in [("accueil", section.accueil), *section.entrees.items()]:
            cle = f"{section.nom} : {cle}"
            au_bureau = e.niveau <= Niveau.BUREAU
            if e.externe:
                assert au_bureau, cle                # site de formation : un lien
                continue
            vues += 1
            if e.niveau <= Niveau.BENEVOLE:
                assert not e.url.startswith(PREFIXES_ADMIN), cle
                r = benevole.get(e.url, follow_redirects=False)
                assert r.status_code == 200 and "location" not in r.headers, cle
            elif e.url == "/admin":
                # Le tableau de bord (accueil, renvoi) : sans garde propre, il
                # rend la connexion ou le tableau de bord ; le bureau a le sien.
                assert au_bureau, cle
                r = bureau.get(e.url, follow_redirects=False)
                assert r.status_code == 200 and 'name="mot_de_passe"' not in r.text, cle
            elif e.url.startswith(PREFIXES_ADMIN):
                assert (e.url in ouvertes_get) == au_bureau, cle
            else:
                assert au_bureau, cle
                r = bureau.get(e.url, follow_redirects=False)
                assert r.status_code != 403 and "location" not in r.headers, cle
    # 26 (administration : sept renvois vers les outils de « Jeux et boîtes »
    # remplacés par un seul vers le catalogue au lot menu-admin-1) + 12
    # (« Jeux et boîtes ») + 14 (« Tournois et programme », lot
    # grand-ecran-4), accueils et renvois compris, externe exclu.
    assert vues == 52
    admin_seul = {c for c, e in admin_menu.ENTREES.items() if e.niveau > Niveau.BUREAU}
    assert admin_seul == {"motdepasse", "journal", "supervision", "donnees",
                          "identite", "fonctionnalites"}
    # Aucune entrée administrateur seul hors de l'administration.
    for section in sections.inscrites():
        if section is not admin_menu.SECTION:
            assert all(e.niveau <= Niveau.BUREAU for e in section.entrees.values()), section.nom


def test_le_cadre_du_bureau_ne_montre_que_ses_entrees(bureau, admin):
    """Sur une page de l'administration (`/admin/evenement` : `/admin/jeux`
    relève de « Jeux et boîtes » depuis le lot grand-ecran-3)."""
    from app import admin_menu
    from app.sections import Niveau
    page = bureau.get("/admin/evenement").text
    for cle, e in admin_menu.ENTREES.items():
        if e.externe:
            continue
        assert (f'href="{e.url}"' in page) == (e.niveau <= Niveau.BUREAU), cle
    # Groupe vide : pas de titre orphelin (« Accès et sécurité » garde
    # « Accès bénévole » ; « Réglages » garde « Aide »).
    assert "Accès et sécurité" in page
    page_admin = admin.get("/admin/evenement").text
    for e in admin_menu.ENTREES.values():
        if not e.externe:
            assert f'href="{e.url}"' in page_admin


def _garnir(admin):
    """Une donnée derrière chaque zone de purge ou de suppression."""
    from app import jeux_demandes
    from app.planning import db as pdb
    from app.planning import services as psvc
    from app.tournoi import db as tdb
    from app.tournoi import fiche, gagnant
    from app.tournoi import services as tsvc

    r = admin.post("/admin/evenement/editions", data={
        "nom": "Édition fictive", "premier_jour": "2026-06-01",
        "dernier_jour": "2026-06-02"}, follow_redirects=False)
    assert r.status_code in (200, 303)
    conn = _connexion()
    try:
        jeux_demandes.noter(conn, "Jeu-Fictif", None)
    finally:
        conn.close()
    conn = pdb.get_connection()
    try:
        ev = psvc.creer_evenement(conn, "Planning fictif")
    finally:
        conn.close()
    conn = tdb.get_connection()
    try:
        quand = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        t = tsvc.creer_tournoi(conn, "Tournoi fictif", date_heure=quand)
        tsvc.changer_etat(conn, t, "annonce")
        gagnant.enregistrer(conn, t, nom="Gagnant-Fictif")
        res = fiche.enregistrer(conn, None, fiche.Saisie(
            titre="Séance fictive", date_heure=fiche.datetime_local(quand), fin="",
            est_tournoi=False, responsables="Responsable-Fictif",
            consigne_interne="Consigne-Fictive"))
        assert res.ok, res.erreurs
    finally:
        conn.close()
    return ev


def test_pages_mixtes_sans_purge_ni_suppression_au_bureau(bases, admin):
    ev = _garnir(admin)
    _poser_bureau()
    bureau = _client()
    bureau.cookies.set(admin_auth.COOKIE_BUREAU, _session_bureau())
    pages = {
        "/admin/evenement": "/admin/evenement/editions/",
        "/admin/palmares": "/admin/palmares/purger",
        "/admin/organisation-interne": "/admin/organisation-interne/purger",
        "/admin/jeux-demandes": "/admin/jeux-demandes/purger",
        f"/planning/admin/{ev}": f"/planning/admin/{ev}/purger",
    }
    for page, cible in pages.items():
        texte_admin = admin.get(page).text
        texte_bureau = bureau.get(page)
        assert texte_bureau.status_code == 200, page
        assert cible in texte_admin, page
        assert cible not in texte_bureau.text, page
        assert "Actions définitives" not in texte_bureau.text or page == "/admin/evenement", page


def test_acces_benevole_vue_du_bureau(bureau, admin):
    page_admin = admin.get("/admin/jeton").text      # crée l'appareil admin
    page = bureau.get("/admin/jeton").text
    lien = f"/acces?jeton={JETON}"
    assert lien in page and "Prolonger sans changer le lien" in page
    assert "wa.me" in page                            # les boutons de partage
    for absent in ("<h2>Appareils</h2>", "/admin/jeton/reinitialiser",
                   "/admin/jeton/appareil/", "Réinitialiser le jeton"):
        assert absent not in page, absent
        assert absent in page_admin, absent
    # Les gestes réservés refusent le bureau, la prolongation l'accepte.
    for chemin in ("/admin/jeton/reinitialiser", "/admin/jeton/appareil/ABC123/libelle"):
        r = bureau.post(chemin, follow_redirects=False)
        assert r.headers["location"] == REFUS_RESERVE, chemin
    r = bureau.post("/admin/jeton/prolonger", data={"expire": "2099-01-01T12:00"})
    assert r.status_code == 200 and "Accès bénévole prolongé" in r.text


def test_le_lien_d_activation_n_apparait_nulle_part_ailleurs_au_bureau(bureau, _journal_isole):
    bureau.post("/admin/jeton/prolonger", data={"expire": "2099-01-01T12:00"})
    for chemin in ("/admin", "/admin/aide", "/admin/jeux", "/admin/rendez-vous"):
        assert JETON not in bureau.get(chemin).text, chemin
    assert JETON not in _journal_isole.read_text(encoding="utf-8")


def test_tableau_de_bord_du_bureau(bureau):
    page = bureau.get("/admin").text
    assert "Connecté avec le mot de passe du bureau." in page
    assert 'href="/admin/logout"' in page
    # Ses tuiles : depuis le lot menu-admin-1, « Jeux et boîtes » n'y a plus
    # que le renvoi vers le catalogue (ses outils sont en bas du catalogue).
    from app import admin_menu
    assert f'href="{admin_menu.ENTREES["catalogue"].url}"' in page
    assert 'href="/admin/evenement"' in page
    for absent in ("État du serveur", "/admin/supervision", "Actions définitives",
                   "/admin/cloturer-prets", 'href="/admin/motdepasse"',
                   'name="mot_de_passe"', "réservée à l"):
        assert absent not in page, absent
    # Hiérarchie sans saut : h1 puis des h2, aucun h3 orphelin.
    niveaux = [int(n) for n in re.findall(r"<h([1-6])", page)]
    assert niveaux[0] == 1 and all(b - a <= 1 for a, b in zip(niveaux, niveaux[1:]))
    assert "Cette page est réservée à l" in html.unescape(bureau.get("/admin?refus=reserve").text)


def test_tableau_de_bord_du_bureau_ne_calcule_pas_la_supervision(bureau, monkeypatch):
    from app import supervision

    def interdit(*a, **k):
        raise AssertionError("supervision calculée pour le bureau")

    monkeypatch.setattr(supervision, "etat_supervision", interdit)
    assert bureau.get("/admin").status_code == 200


def test_a_traiter_au_bureau(bureau):
    """Le rappel du jeton lu par `supervision.etat_jeton`, sans le reste."""
    conn = _connexion()
    try:
        auth.prolonger_jeton(conn, (datetime.now(timezone.utc) + timedelta(hours=2))
                             .isoformat(timespec="seconds"))
        conn.commit()
    finally:
        conn.close()
    page = bureau.get("/admin").text
    assert "À traiter" in page and 'href="/admin/jeton"' in page


def test_tableau_de_bord_admin_inchange(admin):
    page = admin.get("/admin").text
    # Le bouton de clôture lui-même n'apparaît que s'il reste quelque chose
    # à clôturer (tests/test_admin_menu.py) : la section, elle, est toujours là.
    for present in ("État du serveur", "Actions définitives", "Fin d'événement",
                    'href="/admin/motdepasse"'):
        assert present in page, present
    assert "mot de passe du bureau" not in page


def test_admin_sans_session_ne_parle_pas_du_bureau(anonyme):
    assert "mot de passe du bureau" not in anonyme.get("/admin").text


@pytest.mark.parametrize("page", ["/admin", "/admin/jeton", "/admin/evenement"])
def test_sans_mot_de_passe_bureau_l_admin_voit_les_memes_pages(bases, page):
    """Une instance sans mot de passe bureau : l'admin voit tout, comme avant."""
    c = _client()
    c.post("/admin/login", data={"mot_de_passe": MDP_ADMIN})
    texte = c.get(page).text
    assert "mot de passe du bureau" not in texte and "réservé à l'administrateur" not in texte
    attendu = {"/admin": "État du serveur", "/admin/jeton": "<h2>Appareils</h2>",
               "/admin/evenement": 'action="/admin/evenement/editions"'}[page]
    assert attendu in texte


def _boite():
    conn = _connexion()
    try:
        conn.execute("INSERT INTO titres (reference_titre, nom) VALUES ('REF-FICTIVE', 'Jeu fictif')")
        conn.execute("INSERT INTO exemplaires (id_exemplaire, reference_titre) "
                     "VALUES ('00042', 'REF-FICTIVE')")
        # Une boîte retirée : sa fiche publique porte « Gérer cette boîte ».
        conn.execute("INSERT INTO exemplaires (id_exemplaire, reference_titre, retiree_le) "
                     "VALUES ('00043', 'REF-FICTIVE', '2026-01-01T00:00:00+00:00')")
        conn.commit()
    finally:
        conn.close()


def test_liens_des_gabarits_selon_la_cible(bureau, admin, anonyme):
    """`est_bureau` pour une cible ouverte au bureau, `est_admin` pour une
    cible réservée — usage par usage (compte rendu de bureau-2)."""
    _boite()
    gerer = 'href="/admin/jeu/REF-FICTIVE#boite-00042">Gérer cette boîte'
    retiree = 'href="/admin/jeu/REF-FICTIVE#boite-00043">Gérer cette boîte'
    for c, voit in ((bureau, True), (admin, True), (anonyme, False)):
        assert (retiree in c.get("/jeu/00043").text) == voit
        assert ('href="/admin/aide"' in c.get("/aide").text) == voit
    assert gerer in bureau.get("/pret/00042").text
    assert 'href="/admin/evenement"' in bureau.get("/grille").text
    # Réservé : la clôture sur /stats, Fonctionnalités sur un module désactivé.
    from app import modules, organisation
    stats = bureau.get("/stats").text
    assert organisation.URL_CLOTURE not in stats
    conn = _connexion()
    try:
        modules.ecrire_etat_module(conn, "tombola", "desactive")
        conn.commit()
    finally:
        conn.close()
    assert 'href="/admin/fonctionnalites"' not in bureau.get("/tombola/gestion").text
    assert 'href="/admin/fonctionnalites"' in admin.get("/tombola/gestion").text


def test_lien_vers_l_ecran_de_salle_depuis_l_annonce(bureau, admin):
    from app import modules
    conn = _connexion()
    try:
        modules.ecrire_etat_module(conn, "live", "tous")
        conn.commit()
    finally:
        conn.close()
    for c in (bureau, admin):
        assert 'href="/admin/ecran-salle"' in c.get("/live/annonce").text


def test_entree_administration_du_menu_benevole(bureau, anonyme):
    assert 'href="/admin"' in bureau.get("/scanner").text


def test_rangement_reserve_s_ouvre_au_bureau(bureau, anonyme):
    from app import services as svc
    conn = _connexion()
    try:
        svc.ecrire_rangement_visibilite(conn, "admin")
        conn.commit()
    finally:
        conn.close()
    requete = SimpleNamespace(cookies=dict(bureau.cookies), state=SimpleNamespace())
    assert svc.rangement_visible(requete)
    assert "Bureau et administrateur" in bureau.get("/admin/rangement").text


def test_le_cadre_ne_coute_aucune_requete_de_plus(bureau, monkeypatch):
    """La session bureau se lit UNE fois par requête, garde et cadre compris."""
    lectures = []
    lire = admin_auth._lire_session_bureau
    monkeypatch.setattr(admin_auth, "_lire_session_bureau",
                        lambda sid: lectures.append(sid) or lire(sid))
    assert bureau.get("/admin/jeux").status_code == 200
    assert len(lectures) == 1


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
    # `suite` ignoré : la connexion du bureau mène à son tableau de bord.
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
    # Connecté au bureau : écrans bénévole, son périmètre ; pas le reste.
    assert anonyme.get("/scanner").status_code == 200
    assert anonyme.get("/admin/jeton", follow_redirects=False).status_code == 200
    r = anonyme.get("/admin/motdepasse", follow_redirects=False)
    assert r.headers["location"] == REFUS_RESERVE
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
