"""
Le poste de comptoir — `/scanner` en trois zones sur ordinateur (série grand
écran, lot 5).

Ce qui est verrouillé ici :

1. les zones selon le niveau et l'interrupteur de l'annonce : la zone
   « Annonce en salle » existe exactement quand `/live/annonce` accepte ce
   visiteur (même fonction), jamais pour un module `live` désactivé ;
2. le formulaire de l'annonce est le MÊME fragment sur les deux pages ;
3. le retour après envoi : valeurs fermées (une valeur inconnue retombe sur
   /live/annonce), messages affichés sur le scanner quand on en vient ;
4. les derniers mouvements : flux global, mots du comptoir, lien vers l'écran
   de prêt, et AUCUN numéro de pochette, ni dans la zone ni sur `/live` ;
5. la classe de page et sa largeur sous le seuil (le piège du lot 1), les
   zones masquées sous le seuil ;
6. le coût : lectures de `/scanner` bornées ;
7. ne jamais bloquer : une zone qui échoue n'empêche pas le scanner ;
8. la garde de `scanner.js` (lecture du source).

Aucun exemple ne nomme personne : les textes d'annonce sont des situations.
"""

import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import admin_auth, services
from app.routes import live
from app.routes import scanner as routes_scanner

JETON = "jeton-test-comptoir-32-caracteres"
MOT_DE_PASSE = "secret-admin-comptoir"
MDP_BUREAU = "secret-bureau-comptoir"
RACINE = Path(__file__).resolve().parent.parent
CSS = (RACINE / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
JS = (RACINE / "app" / "static" / "js" / "scanner.js").read_text(encoding="utf-8")
GABARIT = (RACINE / "app" / "templates" / "scanner.html").read_text(encoding="utf-8")
SEUIL = 1024
GRILLE = f"(min-width: {SEUIL}px)"
SOUS_LE_SEUIL = f"not all and {GRILLE}"
# Un numéro de pochette impossible à confondre avec une heure ou un compte.
POCHETTE_TEMOIN = 987654


@pytest.fixture
def bases(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("TOURNOI_DATABASE_PATH", str(tmp_path / "tournoi.db"))
    monkeypatch.setenv("PLANNING_DATABASE_PATH", str(tmp_path / "planning.db"))
    monkeypatch.setenv("ADMIN_PASSWORD", MOT_DE_PASSE)
    monkeypatch.setenv("PRET_TOKEN", JETON)
    from app import db
    from app.planning import db as pdb
    from app.tournoi import db as tdb

    monkeypatch.setattr(admin_auth, "_sessions", {})
    monkeypatch.setattr(admin_auth, "_appareils", {})
    monkeypatch.setattr(db, "get_database_path", lambda: tmp_path / "test.db")
    monkeypatch.setattr(tdb, "get_database_path", lambda: tmp_path / "tournoi.db")
    monkeypatch.setattr(pdb, "get_database_path", lambda: tmp_path / "planning.db")
    tdb.init_db()
    pdb.init_db()
    db.init_db()
    conn = db.get_connection()
    for ref, nom in (("CATAN", "Catan"), ("DIXIT", "Dixit"), ("AZUL", "Azul")):
        conn.execute("INSERT INTO titres (reference_titre, nom) VALUES (?, ?)", (ref, nom))
    for ex, ref in (("001", "CATAN"), ("002", "DIXIT"), ("003", "AZUL"), ("004", "CATAN")):
        conn.execute("INSERT INTO exemplaires (id_exemplaire, reference_titre) VALUES (?, ?)",
                     (ex, ref))
    conn.commit()
    conn.close()
    return tmp_path


def _client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


@pytest.fixture
def benevole(bases):
    c = _client()
    c.get(f"/acces?jeton={JETON}", follow_redirects=False)
    return c


@pytest.fixture
def admin(bases):
    c = _client()
    c.post("/admin/login", data={"mot_de_passe": MOT_DE_PASSE})
    return c


@pytest.fixture
def bureau(bases):
    """Une session bureau, sans jeton bénévole."""
    conn = _conn()
    try:
        assert admin_auth.definir_mot_de_passe_bureau(conn, MDP_BUREAU) is None
        session = admin_auth.ouvrir_session_bureau(conn, None)
    finally:
        conn.close()
    c = _client()
    c.cookies.set(admin_auth.COOKIE_BUREAU, session)
    return c


@pytest.fixture
def visiteur(bases):
    return _client()


def _conn():
    from app import db
    return db.get_connection()


def _ouvrir(ouverte=True):
    conn = _conn()
    try:
        services.ecrire_annonce_benevoles(conn, ouverte)
    finally:
        conn.close()


def _etat_live(etat):
    from app.modules import ecrire_etat_module
    conn = _conn()
    try:
        ecrire_etat_module(conn, "live", etat)
    finally:
        conn.close()


def _section(page, classe):
    """Le HTML de la <section> qui porte `classe`, ou None."""
    m = re.search(r'<section class="[^"]*\b' + re.escape(classe) + r'\b[^"]*".*?</section>',
                  page, re.S)
    return m.group(0) if m else None


def _formulaire(page):
    """Le formulaire d'ajout d'annonce rendu dans la page."""
    m = re.search(r'<form method="post" action="/live/annonce".*?</form>', page, re.S)
    return m.group(0) if m else None


def _blocs_avec(motif):
    """Les règles CSS (condition de media, corps) dont le sélecteur suit
    `motif`, avec la condition englobante ('' hors media query)."""
    trouves, pile = [], []
    sans_commentaires = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    for m in re.finditer(r"@media([^{]+)\{|([^{}]+)\{([^{}]*)\}|\}", sans_commentaires):
        if m.group(1) is not None:
            pile.append(m.group(1).strip())
        elif m.group(2) is not None:
            if re.search(motif, m.group(2).strip() + " {"):
                trouves.append((pile[-1] if pile else "", m.group(3)))
        elif pile:
            pile.pop()
    return trouves


# ---------------------------------------------------------------------------
# 1. Les zones selon le niveau et l'interrupteur
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("profil", ["benevole", "bureau", "admin"])
@pytest.mark.parametrize("ouverte", [True, False])
def test_zone_annonce_suit_la_page_annonce(request, profil, ouverte):
    client = request.getfixturevalue(profil)
    _ouvrir(ouverte)
    scanner = client.get("/scanner")
    assert scanner.status_code == 200
    page_annonce = client.get("/live/annonce").text
    accepte = 'name="annonce"' in page_annonce
    assert accepte is ouverte
    assert (_section(scanner.text, "comptoir-annonce") is not None) is accepte
    # Deux zones quand l'annonce manque : la grille le sait par sa classe.
    assert ('comptoir-sans-annonce' in scanner.text) is (not accepte)
    # Les mouvements sont toujours là (masqués sous le seuil, en CSS).
    assert _section(scanner.text, "comptoir-mouvements") is not None


@pytest.mark.parametrize("etat", ["desactive", "benevoles", "discret", "tous"])
def test_module_live_desactive_pas_de_zone(benevole, etat):
    _ouvrir(True)
    _etat_live(etat)
    page = benevole.get("/scanner").text
    assert (_section(page, "comptoir-annonce") is None) is (etat == "desactive")


def test_visiteur_sans_jeton_toujours_refuse(visiteur):
    _ouvrir(True)
    r = visiteur.get("/scanner")
    assert r.status_code == 403
    assert "comptoir" not in r.text


def test_ordre_du_dom_scanner_mouvements_annonce(benevole):
    _ouvrir(True)
    page = benevole.get("/scanner").text
    positions = [page.index(t) for t in (
        "<h1>Scanner un jeu</h1>", "<h2>Saisie manuelle</h2>",
        'id="comptoir-mouvements-titre"', 'id="comptoir-annonce-titre"')]
    assert positions == sorted(positions)
    # Un seul h1 ; chaque zone a un titre de niveau 2 et s'y rattache.
    assert page.count("<h1") == 1
    for zone in ("comptoir-mouvements", "comptoir-annonce"):
        assert f'aria-labelledby="{zone}-titre"' in _section(page, zone)
        assert f'<h2 id="{zone}-titre">' in _section(page, zone)
    # La garde de scanner.js porte sur la zone de l'annonce, et elle seule.
    assert page.count("data-scan-garde") == 1
    assert "data-scan-garde" in _section(page, "comptoir-annonce")


# ---------------------------------------------------------------------------
# 2. Le formulaire de l'annonce : un seul fragment
# ---------------------------------------------------------------------------
def test_formulaire_identique_sur_les_deux_pages(benevole):
    _ouvrir(True)
    sur_scanner = _formulaire(benevole.get("/scanner").text)
    sur_page = _formulaire(benevole.get("/live/annonce").text)
    champ_retour = '<input type="hidden" name="retour" value="/scanner">'
    assert sur_scanner.count(champ_retour) == 1
    assert champ_retour not in sur_page
    assert re.sub(r"\s+", " ", sur_scanner.replace(champ_retour, "")) == \
        re.sub(r"\s+", " ", sur_page)
    # La consigne reste liée au champ, sur le scanner aussi.
    assert 'aria-describedby="annonce-consigne"' in sur_scanner
    assert 'id="annonce-consigne"' in _section(benevole.get("/scanner").text, "comptoir-annonce")


def test_un_seul_domicile_du_formulaire():
    gabarits = RACINE / "app" / "templates"
    porteurs = sorted(p.name for p in gabarits.glob("*.html")
                      if 'action="/live/annonce"' in p.read_text(encoding="utf-8"))
    assert porteurs == ["_annonce_formulaire.html"]
    inclus = sorted(p.name for p in gabarits.glob("*.html")
                    if '"_annonce_formulaire.html"' in p.read_text(encoding="utf-8"))
    assert inclus == ["live_annonce.html", "scanner.html"]


# ---------------------------------------------------------------------------
# 3. Le retour après envoi : valeurs fermées
# ---------------------------------------------------------------------------
def test_retour_scanner_et_message_sur_le_scanner(benevole):
    _ouvrir(True)
    r = benevole.post("/live/annonce", data={
        "annonce": "Le tournoi commence en salle B", "annonce_duree": "30",
        "retour": "/scanner"}, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"].startswith("/scanner?ok=posee&fin=")
    page = benevole.get(r.headers["location"]).text
    zone = _section(page, "comptoir-annonce")
    assert "Annonce ajoutée, affichée en salle jusqu&#39;à" in zone or \
        "Annonce ajoutée, affichée en salle jusqu'à" in zone
    # Le texte ne voyage jamais dans l'adresse.
    assert "tournoi" not in r.headers["location"]


def test_retour_scanner_texte_vide(benevole):
    _ouvrir(True)
    r = benevole.post("/live/annonce", data={"annonce": "   ", "annonce_duree": "30",
                                             "retour": "/scanner"}, follow_redirects=False)
    assert r.headers["location"] == "/scanner?ok=vide"
    zone = _section(benevole.get(r.headers["location"]).text, "comptoir-annonce")
    assert "Rien à afficher : le texte est vide." in zone


def test_retour_scanner_duree_forgee_corrigee(benevole):
    _ouvrir(True)
    r = benevole.post("/live/annonce", data={"annonce": "Buvette ouverte", "annonce_duree": "abc",
                                             "retour": "/scanner"}, follow_redirects=False)
    assert r.headers["location"].startswith("/scanner?ok=posee&fin=")
    assert r.headers["location"].endswith("&corrigee=1")
    zone = _section(benevole.get(r.headers["location"]).text, "comptoir-annonce")
    assert live.CORRECTION_BENEVOLE.replace("'", "&#39;") in zone or live.CORRECTION_BENEVOLE in zone


@pytest.mark.parametrize("retour", [
    "", "/scanner/", "/scanner?x=1", "//exemple.invalid", "https://exemple.invalid/scanner",
    "/admin", "/\\exemple.invalid", " /scanner", "/SCANNER", "/live"])
def test_retour_inconnu_retombe_sur_la_page_annonce(benevole, retour):
    _ouvrir(True)
    r = benevole.post("/live/annonce", data={"annonce": "Buvette ouverte", "annonce_duree": "30",
                                             "retour": retour}, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"].startswith("/live/annonce?ok=posee&fin=")


def test_destination_valeurs_fermees():
    assert live.RETOURS_ANNONCE == frozenset({"/scanner"})
    assert live.destination_annonce("/scanner") == "/scanner"
    assert live.destination_annonce("/scanner#x") == live.URL_ANNONCE_BENEVOLE


def test_interrupteur_ferme_depuis_le_scanner_revient_a_la_page_qui_explique(benevole):
    _ouvrir(False)
    r = benevole.post("/live/annonce", data={"annonce": "Buvette ouverte", "annonce_duree": "30",
                                             "retour": "/scanner"}, follow_redirects=False)
    assert r.headers["location"] == "/live/annonce"
    conn = _conn()
    try:
        assert conn.execute("SELECT COUNT(*) FROM annonces_ecran").fetchone()[0] == 0
    finally:
        conn.close()


def test_garde_fou_depuis_le_scanner_garde_la_saisie_et_la_liste(benevole, monkeypatch):
    _ouvrir(True)
    monkeypatch.setattr(services, "ANNONCES_MAX_ACTIVES", 1)
    benevole.post("/live/annonce", data={"annonce": "Buvette ouverte", "annonce_duree": "30"})
    r = benevole.post("/live/annonce", data={"annonce": "Vestiaire plein", "annonce_duree": "60",
                                             "retour": "/scanner"}, follow_redirects=False)
    # Rendu direct de /live/annonce : la saisie est dans le champ, et la liste
    # où effacer une annonce est là (le scanner ne la montre pas).
    assert r.status_code == 200
    assert ">Vestiaire plein</textarea>" in r.text
    assert 'action="/live/annonce/effacer"' in r.text


def test_message_forge_sur_le_scanner_ignore(benevole):
    _ouvrir(True)
    for adresse in ("/scanner?ok=posee&fin=<script>", "/scanner?ok=inconnu",
                    "/scanner?ok=posee&fin=Appelez%20le%20bureau"):
        r = benevole.get(adresse)
        assert r.status_code == 200
        zone = _section(r.text, "comptoir-annonce")
        assert "resultat" not in zone.split("<form")[0]


# ---------------------------------------------------------------------------
# 4. Les derniers mouvements
# ---------------------------------------------------------------------------
def _preter(client, code):
    return client.post(f"/pret/{code}/preter", follow_redirects=False)


def _inserer_pret(code, sortie, retour=None, motif="pret", pochette=None):
    conn = _conn()
    try:
        conn.execute("INSERT INTO prets (id_exemplaire, numero_pochette, date_sortie, "
                     "date_retour, motif) VALUES (?, ?, ?, ?, ?)",
                     (code, pochette, sortie.isoformat(timespec="seconds"),
                      retour.isoformat(timespec="seconds") if retour else None, motif))
        conn.commit()
    finally:
        conn.close()


def test_mouvements_mots_et_liens(benevole):
    t = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=30)
    _inserer_pret("001", t, t + timedelta(minutes=10))                 # prêt rendu
    _inserer_pret("002", t + timedelta(minutes=12), pochette=1)        # prêt en cours
    _inserer_pret("003", t + timedelta(minutes=14), motif="tournoi", pochette=0)
    zone = _section(benevole.get("/scanner").text, "comptoir-mouvements")
    lignes = re.findall(r'<a class="comptoir-mouvement" href="([^"]+)">(.*?)</a>', zone, re.S)
    textes = [(href, " ".join(re.sub(r"<[^>]+>", " ", t).split())) for href, t in lignes]
    assert [h for h, _ in textes] == ["/pret/003", "/pret/002", "/pret/001", "/pret/001"]
    gestes = [t.split(" ", 1)[1] for _, t in textes]
    assert gestes == ["Sorti pour un tournoi Azul", "Prêté Dixit", "Rendu Catan", "Prêté Catan"]
    heures = [t.split(" ", 1)[0] for _, t in textes]
    assert all(re.fullmatch(r"\d{1,2}h(\d{2})?", h) for h in heures)
    # Le flux suit l'instant, du plus récent au plus ancien : le retour de
    # 001 (t + 10 min) passe après la sortie de 002 (t + 12 min).


def test_retour_et_pret_a_la_meme_seconde(benevole):
    t = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=5)
    _inserer_pret("001", t - timedelta(hours=1), t)
    _inserer_pret("002", t, pochette=1)
    zone = _section(benevole.get("/scanner").text, "comptoir-mouvements")
    # À instant égal, le retour avant le prêt (tri du flux, inchangé).
    assert zone.index("Rendu") < zone.index("Prêté")


@pytest.mark.parametrize("type_, motif, attendu", [
    ("pret", "pret", "Prêté"), ("retour", "pret", "Rendu"),
    ("pret", "tournoi", "Sorti pour un tournoi"), ("retour", "tournoi", "Retour de tournoi"),
    ("pret", "demo", "Sorti pour une démo"), ("retour", "demo", "Retour de démo"),
    ("pret", "erreur", "Prêté (erreur, annulé)"), ("retour", "erreur", "Prêt annulé"),
    ("pret", "oubli", "Prêté"), ("retour", "oubli", "Rendu (retour non scanné)"),
])
def test_libelle_selon_le_motif(type_, motif, attendu):
    assert routes_scanner.libelle_mouvement({"type": type_, "motif": motif}) == attendu


def test_mouvement_d_un_autre_jour_porte_sa_date():
    hier = datetime.now(timezone.utc) - timedelta(days=2)
    quand = routes_scanner._quand_mouvement(hier.isoformat(), datetime.now(timezone.utc)
                                            .astimezone(services.FUSEAU_LOCAL).date())
    assert re.fullmatch(r"\d{2}/\d{2} \d{1,2}h(\d{2})?", quand)
    assert routes_scanner._quand_mouvement("illisible", hier.date()) == ""


def test_dix_mouvements_au_plus(benevole):
    for _ in range(4):
        for code in ("001", "002", "003"):
            _preter(benevole, code)
            benevole.post(f"/pret/{code}/rendre")
    zone = _section(benevole.get("/scanner").text, "comptoir-mouvements")
    assert zone.count('class="comptoir-mouvement"') == routes_scanner.NB_MOUVEMENTS_COMPTOIR == 10


def test_aucun_mouvement(benevole):
    zone = _section(benevole.get("/scanner").text, "comptoir-mouvements")
    assert "Aucun prêt ni retour pour l&#39;instant." in zone or \
        "Aucun prêt ni retour pour l'instant." in zone


def test_aucun_numero_de_pochette_ni_dans_la_zone_ni_sur_live(benevole):
    _preter(benevole, "001")
    _preter(benevole, "002")
    benevole.post("/pret/002/rendre")
    conn = _conn()
    try:
        conn.execute("UPDATE prets SET numero_pochette = ? WHERE id_exemplaire = '001'",
                     (POCHETTE_TEMOIN,))
        conn.commit()
        lignes = services.derniers_mouvements(conn, 10)
    finally:
        conn.close()
    assert lignes and all("numero_pochette" not in l for l in lignes)
    zone = _section(benevole.get("/scanner").text, "comptoir-mouvements")
    assert zone.count('class="comptoir-mouvement"') == 3
    assert str(POCHETTE_TEMOIN) not in zone
    assert str(POCHETTE_TEMOIN) not in benevole.get("/live/data").text
    assert str(POCHETTE_TEMOIN) not in benevole.get("/live").text
    # /live garde exactement ses champs : l'identifiant de la boîte n'y part pas.
    mouvements = benevole.get("/live/data").json()["mouvements"]
    assert {frozenset(m) for m in mouvements} == {
        frozenset({"type", "nom", "motif", "genre", "heure"})}
    assert all(set(m) == {"quand", "geste", "type", "nom", "id_exemplaire"}
               for m in _mouvements_comptoir())


def _mouvements_comptoir():
    conn = _conn()
    try:
        return routes_scanner.mouvements_comptoir(conn)
    finally:
        conn.close()


def test_flux_porte_l_identifiant_de_la_boite(benevole):
    _preter(benevole, "004")
    conn = _conn()
    try:
        (ligne,) = services.derniers_mouvements(conn, 10)
    finally:
        conn.close()
    assert ligne["id_exemplaire"] == "004" and ligne["nom"] == "Catan"


# ---------------------------------------------------------------------------
# 5. Largeur et seuil
# ---------------------------------------------------------------------------
def test_page_declare_contenu_large_et_page_comptoir(benevole):
    assert re.search(r"\{% block conteneur_extra %\}contenu-large page-comptoir\{% endblock %\}",
                     GABARIT)
    main = re.search(r"<main[^>]*>", benevole.get("/scanner").text).group(0)
    assert "contenu-large" in main and "page-comptoir" in main


def test_sous_le_seuil_la_largeur_de_contenu():
    largeur = re.search(r"^\.contenu\s*\{[^}]*max-width:\s*([^;]+);", CSS, re.M).group(1)
    blocs = _blocs_avec(r"^\.page-comptoir\.contenu-large\s*\{")
    assert [c for c, _ in blocs] == [SOUS_LE_SEUIL]
    assert re.search(r"max-width:\s*" + re.escape(largeur) + ";", blocs[0][1])


def test_zones_masquees_sous_le_seuil_visibles_au_dessus():
    hors = _blocs_avec(r"^\.comptoir-mouvements, \.comptoir-annonce\s*\{")
    assert hors == [("", " display: none; ")]
    for zone in ("mouvements", "annonce"):
        (condition, corps), = _blocs_avec(rf"^\.comptoir-{zone}\s*\{{")
        assert condition == GRILLE and "display: block" in corps
    (condition, corps), = _blocs_avec(r"^\.comptoir\s*\{")
    assert condition == GRILLE and "display: grid" in corps
    # Le scanner au centre, sans `order` : l'ordre du DOM reste celui de la lecture.
    corps = "".join(c for _, c in _blocs_avec(
        r"^\.comptoir(?:\s|,|>|-(?:scanner|mouvements|annonce|sans-annonce)\b)"))
    assert corps and not re.search(r"(?<![-\w])order\s*:", corps)


# ---------------------------------------------------------------------------
# 6. Coût : lectures de /scanner
# ---------------------------------------------------------------------------
def _compter(monkeypatch):
    compte = {"connexions": 0, "instructions": 0}
    vraie = sqlite3.connect

    def connect(*args, **kwargs):
        compte["connexions"] += 1
        conn = vraie(*args, **kwargs)
        conn.set_trace_callback(
            lambda sql: compte.__setitem__("instructions", compte["instructions"] + 1))
        return conn
    monkeypatch.setattr(sqlite3, "connect", connect)
    return compte


@pytest.mark.parametrize("ouverte, connexions_max, instructions_max",
                         [(False, 22, 96), (True, 23, 101)])
def test_lectures_de_scanner_bornees(benevole, monkeypatch, ouverte,
                                     connexions_max, instructions_max):
    """
    Mesuré au lot (bénévole, aucune séance, mode rangement inactif, second
    affichage) : avant le lot, 20 connexions et 87 instructions SQL. Après :
    22 et 96 interrupteur fermé (état du module `live` et interrupteur, lus
    pour la zone de l'annonce ; la requête des mouvements passe par la
    connexion déjà ouverte par la route), 23 et 101 ouvert (l'alerte tournoi
    du fragment, sur la base des tournois). Une lecture de plus, ici, se voit.
    """
    _ouvrir(ouverte)
    benevole.get("/scanner")
    compte = _compter(monkeypatch)
    assert benevole.get("/scanner").status_code == 200
    assert compte["connexions"] <= connexions_max
    assert compte["instructions"] <= instructions_max


def test_visiteur_sans_lecture_de_plus(visiteur, monkeypatch):
    """Le visiteur sans jeton est refusé avant toute zone : 16 connexions et
    68 instructions, avant comme après le lot."""
    _ouvrir(True)
    visiteur.get("/scanner")
    compte = _compter(monkeypatch)
    assert visiteur.get("/scanner").status_code == 403
    assert compte["connexions"] <= 16 and compte["instructions"] <= 68


# ---------------------------------------------------------------------------
# 7. Ne jamais bloquer
# ---------------------------------------------------------------------------
def test_mouvements_illisibles_le_scanner_s_affiche(benevole, monkeypatch):
    def panne(conn, limite=10):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(services, "derniers_mouvements", panne)
    r = benevole.get("/scanner")
    assert r.status_code == 200
    assert "<h1>Scanner un jeu</h1>" in r.text
    zone = " ".join(_section(r.text, "comptoir-mouvements").split())
    assert "ne peuvent pas être lus pour le moment" in zone


def test_annonce_illisible_pas_de_zone_et_le_scanner_s_affiche(benevole, monkeypatch):
    _ouvrir(True)

    def panne(conn):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(live, "lire_alerte_detaillee", panne)
    r = benevole.get("/scanner")
    assert r.status_code == 200
    assert _section(r.text, "comptoir-annonce") is None
    assert "<h1>Scanner un jeu</h1>" in r.text


def test_annonce_accessible_ne_leve_jamais(benevole, monkeypatch):
    def panne():
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(live, "_interrupteur_ouvert", panne)
    assert benevole.get("/scanner").status_code == 200


# ---------------------------------------------------------------------------
# 8. scanner.js : pas de navigation pendant une saisie d'annonce
# ---------------------------------------------------------------------------
def test_scanner_js_suspend_la_navigation_pendant_une_saisie():
    assert 'querySelectorAll("[data-scan-garde]")' in JS
    # La navigation passe par la garde, et la pause se lève d'elle-même.
    assert re.search(r"if \(!saisieEnCours\(\)\) \{\s*ouvrir\(id\);", JS)
    assert "if (enPause && !saisieEnCours()) marquerPause(false);" in JS
    # Une zone masquée (fenêtre étroite) ne bloque rien.
    assert "if (!zone.getClientRects().length) continue;" in JS
    # Le texte de pause n'est écrit qu'au changement d'état (aria-live).
    assert "if (pause === enPause) return;" in JS
    # Ni dépendance ni adresse extérieure.
    assert "http" not in re.sub(r"/\*.*?\*/|//[^\n]*", "", JS, flags=re.S)
