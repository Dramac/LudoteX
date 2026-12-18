"""
Listes réglables de l'administration (série admin, lot 2) : types de séance,
publics, lieux et tables (base des tournois), catégories de signalement et
emplacements du local (base de prêt).

Une seule macro les rend (`_liste_reglable.html`), une seule page confirme
leur suppression (`admin_supprimer_entree.html`). Ces tests parcourent les
cinq listes avec les MÊMES assertions : la structure d'une ligne en cartes,
l'ordre ▲ ▼ nommé, « Supprimer… » lien seulement pour un usage nul, la
confirmation sans JavaScript, la saisie refusée d'un lieu dans un repli
ouvert, les titres lus dans `admin_menu`.

Les pages sont lues avec l'analyseur HTML de la bibliothèque standard, comme
`outils_menu.py` : un attribut ajouté ne casse pas les tests.
"""

from __future__ import annotations

import json
from html.parser import HTMLParser
from pathlib import Path

import pytest
from markupsafe import escape

from app import section_jeux
from app.admin_menu import ENTREES as _ENTREES_ADMIN

# « Catégories de signalement » et « Rangement » vivent dans la section « Jeux
# et boîtes » ; l'administration n'en garde plus de renvoi depuis le lot
# menu-admin-1. Clés distinctes dans les deux sections.
ENTREES = {**_ENTREES_ADMIN, **section_jeux.ENTREES}
from app.routes.admin import (MESSAGE_ENTREE_INTROUVABLE,
                              MESSAGE_SUPPRESSION_NON_CONFIRMEE)

MOT_DE_PASSE = "secret-admin-listes"
GABARITS = Path(__file__).resolve().parent.parent / "app" / "templates"

# Les cinq listes : adresse de la page, préfixe des actions, base, action de
# journal à la suppression (None : les emplacements restent hors journal,
# comme avant le lot ; aucune action neuve).
LISTES = {
    "types": {"page": "/admin/programme-types", "base": "/admin/programme-types",
              "journal": "programme_type_supprime"},
    "publics": {"page": "/admin/programme-publics", "base": "/admin/programme-publics",
                "journal": "programme_public_supprime"},
    "lieux": {"page": "/admin/programme-lieux", "base": "/admin/programme-lieux",
              "journal": "programme_lieu_supprime"},
    "categories": {"page": "/admin/categories-signalement",
                   "base": "/admin/categories-signalement",
                   "journal": "categorie_signalement_supprimee"},
    "emplacements": {"page": "/admin/rangement", "base": "/admin/rangement/emplacements",
                     "journal": None},
}


# ---------------------------------------------------------------------------
# Instance de test : trois bases jetables, une boîte pour les usages.
# ---------------------------------------------------------------------------
@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "pret.db"))
    monkeypatch.setenv("TOURNOI_DATABASE_PATH", str(tmp_path / "tournoi.db"))
    monkeypatch.setenv("PLANNING_DATABASE_PATH", str(tmp_path / "planning.db"))
    monkeypatch.setenv("ADMIN_PASSWORD", MOT_DE_PASSE)
    from app import admin_auth, db
    from app.planning import db as pdb
    from app.tournoi import db as tdb

    monkeypatch.setattr(admin_auth, "_sessions", {})
    monkeypatch.setattr(admin_auth, "_appareils", {})
    monkeypatch.setattr(db, "get_database_path", lambda: tmp_path / "pret.db")
    monkeypatch.setattr(tdb, "get_database_path", lambda: tmp_path / "tournoi.db")
    monkeypatch.setattr(pdb, "get_database_path", lambda: tmp_path / "planning.db")
    db.init_db()
    tdb.init_db()
    pdb.init_db()
    conn = db.get_connection()
    try:
        conn.execute("INSERT INTO titres (reference_titre, nom) VALUES ('CATAN', 'Catan')")
        conn.execute("INSERT INTO exemplaires (id_exemplaire, reference_titre) "
                     "VALUES ('001', 'CATAN')")
        conn.commit()
    finally:
        conn.close()

    from fastapi.testclient import TestClient

    from app.main import app

    c = TestClient(app)
    c.post("/admin/login", data={"mot_de_passe": MOT_DE_PASSE})
    return c


def _entrees(liste: str) -> list[dict]:
    """Les entrées d'une liste, dans l'ordre affiché, avec une clé `id`."""
    if liste in ("types", "publics", "lieux"):
        from app.tournoi import db as tdb
        from app.tournoi import programme
        conn = tdb.get_connection()
        try:
            cle = programme.cle_liste(liste)
            lignes = programme.lister_liste(conn, liste, actifs_seulement=False)
        finally:
            conn.close()
    else:
        from app import db, services
        conn = db.get_connection()
        try:
            if liste == "categories":
                cle, lignes = "id_categorie", services.lister_categories_signalement(conn)
            else:
                cle, lignes = "id_emplacement", services.lister_emplacements_rangement(conn)
        finally:
            conn.close()
    return [{**dict(l), "id": l[cle]} for l in lignes]


def _id(liste: str, nom: str) -> int:
    return next(e["id"] for e in _entrees(liste) if e["nom"] == nom)


def _ajouter(client, liste: str, nom: str) -> int:
    client.post(LISTES[liste]["base"], data={"nom": nom})
    return _id(liste, nom)


def _utiliser(liste: str, id_entree: int, nom: str) -> None:
    """Rattache quelque chose à l'entrée : son usage passe à 1."""
    if liste in ("types", "publics", "lieux"):
        from app.tournoi import db as tdb
        from app.tournoi import programme
        from app.tournoi import services as tournoi_services
        conn = tdb.get_connection()
        try:
            if liste == "types":
                programme.creer_element(conn, "Séance d'essai", id_type=id_entree)
            elif liste == "publics":
                element = programme.creer_element(conn, "Séance d'essai")
                programme.definir_publics(conn, element, [id_entree])
            else:
                tournoi_services.creer_tournoi(conn, "Coupe d'essai", emplacement=nom)
        finally:
            conn.close()
    else:
        from app import db, services
        conn = db.get_connection()
        try:
            if liste == "categories":
                services.creer_signalement(conn, "001", id_entree, None)
            else:
                conn.execute("UPDATE exemplaires SET emplacement_local_id = ? "
                             "WHERE id_exemplaire = '001'", (id_entree,))
                conn.commit()
        finally:
            conn.close()


def _journal(chemin: Path, action: str) -> list[dict]:
    if not chemin.exists():
        return []
    lignes = [json.loads(l) for l in chemin.read_text(encoding="utf-8").splitlines()
              if l.strip()]
    return [l for l in lignes if l.get("action") == action]


# ---------------------------------------------------------------------------
# Lecture d'une liste rendue : une ligne par <tr> du corps du tableau.
# ---------------------------------------------------------------------------
VIDES = {"br", "hr", "img", "input", "link", "meta", "wbr"}


class _Lecteur(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pile: list[str] = []
        self.tables: list[list[str]] = []   # classes de chaque <table>
        self.lignes: list[dict] = []
        self.h1: list[str] = []
        self._ligne = None
        self._cellule = None
        self._texte = None                  # [cible, clé] du texte en cours

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag == "table":
            self.tables.append(classes)
        if tag == "h1":
            self.h1.append("")
            self._texte = ["h1", None]
        if tag == "tr" and "tbody" in self.pile:
            self._ligne = {"cellules": [], "boutons_ordre": [], "vides_ordre": 0,
                           "details": None, "summary": "", "liens_danger": [],
                           "boutons_danger": [], "note_danger": "", "invalides": [],
                           "dans_plus": [], "confirm": "onsubmit" in a}
        ligne = self._ligne
        if ligne is not None:
            if tag == "td":
                self._cellule = {"classes": classes, "libelle": "", "texte": ""}
                ligne["cellules"].append(self._cellule)
            if "cartes-libelle" in classes:
                self._texte = ["libelle", None]
            if "adm-ordre-vide" in classes:
                ligne["vides_ordre"] += 1
            if tag == "button" and "adm-ordre" in self._classes_ancetres():
                ligne["boutons_ordre"].append(a.get("aria-label"))
            if tag == "details":
                ligne["details"] = {"classes": classes, "open": "open" in a}
            if tag == "summary":
                self._texte = ["summary", None]
            danger = "adm-plus-danger" in self._classes_ancetres()
            if danger and tag == "a":
                ligne["liens_danger"].append({"href": a.get("href"), "texte": ""})
                self._texte = ["lien_danger", None]
            if danger and tag == "button":
                ligne["boutons_danger"].append(a)
            if danger and tag == "p":
                self._texte = ["note_danger", None]
            if tag in ("button", "a", "input") and "adm-plus" in self._classes_ancetres():
                ligne["dans_plus"].append((tag, a))
            if tag == "input" and a.get("aria-invalid") == "true":
                ligne["invalides"].append(a)
            if "onsubmit" in a:
                ligne["confirm"] = True
        if tag not in VIDES:
            self.pile.append(tag)
            self._pile_classes.append(classes)

    def reset(self):
        super().reset()
        self._pile_classes = []

    def _classes_ancetres(self) -> set[str]:
        return {c for cl in self._pile_classes for c in cl}

    def handle_endtag(self, tag):
        if tag == "tr" and self._ligne is not None:
            self.lignes.append(self._ligne)
            self._ligne = None
        if tag == "td":
            self._cellule = None
        if tag in ("span", "summary", "a", "p", "h1") and self._texte:
            self._texte = None
        for i in range(len(self.pile) - 1, -1, -1):
            if self.pile[i] == tag:
                del self.pile[i:]
                del self._pile_classes[i:]
                break

    def handle_data(self, data):
        if self._texte:
            cible = self._texte[0]
            if cible == "h1":
                self.h1[-1] += data
            elif cible == "libelle" and self._cellule is not None:
                self._cellule["libelle"] += data
            elif cible == "summary":
                self._ligne["summary"] += data
            elif cible == "lien_danger":
                self._ligne["liens_danger"][-1]["texte"] += data
            elif cible == "note_danger":
                self._ligne["note_danger"] += data
        if self._cellule is not None:
            self._cellule["texte"] += data


def _lire(html: str) -> _Lecteur:
    lecteur = _Lecteur()
    lecteur.feed(html)
    for ligne in lecteur.lignes:
        ligne["summary"] = " ".join(ligne["summary"].split())
        for cellule in ligne["cellules"]:
            cellule["libelle"] = " ".join(cellule["libelle"].split())
            cellule["texte"] = " ".join(cellule["texte"].split())
    return lecteur


def _ligne(html: str, nom: str) -> dict:
    return next(l for l in _lire(html).lignes
                if l["cellules"] and l["cellules"][0]["texte"].endswith(nom))


# ---------------------------------------------------------------------------
# 1. Même structure de ligne, en cartes, pour les cinq listes.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("liste", list(LISTES))
def test_les_cinq_listes_ont_la_meme_ligne_en_cartes(client, liste):
    _ajouter(client, liste, "Entrée d'essai")
    page = client.get(LISTES[liste]["page"]).text
    lecteur = _lire(page)
    assert ["admin-table", "admin-table--cartes"] in lecteur.tables
    ligne = _ligne(page, "Entrée d'essai")
    cellules = ligne["cellules"]
    # Le nom en tête de carte, puis des cellules à libellé, l'action en dernier.
    assert "cartes-titre" in cellules[0]["classes"]
    assert "cartes-action" in cellules[-1]["classes"]
    libelles = [c["libelle"] for c in cellules[1:-1]]
    assert libelles[-3] == "État" and libelles[-1] == "Ordre"
    assert libelles[-2]                       # l'usage, nommé par la liste
    assert all(libelles)                       # chaque valeur a son libellé
    # Une seule action visible : « Modifier » replié, nommé par l'entrée.
    assert ligne["details"] == {"classes": ["adm-plus"], "open": False}
    assert ligne["summary"] == "Modifier « Entrée d'essai »"
    assert not ligne["confirm"]


@pytest.mark.parametrize("liste", list(LISTES))
def test_le_repli_porte_modifier_archiver_puis_supprimer(client, liste):
    _ajouter(client, liste, "Entrée d'essai")
    ligne = _ligne(client.get(LISTES[liste]["page"]).text, "Entrée d'essai")
    gestes = [(tag, a.get("type"), a.get("class"), a.get("href")) for tag, a in ligne["dans_plus"]
              if tag != "input"]
    base = LISTES[liste]["base"]
    id_entree = _id(liste, "Entrée d'essai")
    # Modifier (bouton du formulaire), Archiver, puis le lien « Supprimer… » en dernier.
    assert [g[0] for g in gestes] == ["button", "button", "a"]
    assert gestes[-1][3] == f"{base}/{id_entree}/supprimer"
    assert ligne["liens_danger"][0]["texte"] == "Supprimer…"


# ---------------------------------------------------------------------------
# 2. Ordre : cibles nommées par l'entrée ; ni « monter » au premier, ni
#    « descendre » au dernier (une case vide de même taille à leur place).
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("liste", list(LISTES))
def test_ordre_nomme_et_bouts_de_liste(client, liste):
    for nom in ("Ordre A", "Ordre B", "Ordre C"):
        _ajouter(client, liste, nom)
    noms = [e["nom"] for e in _entrees(liste)]
    page = client.get(LISTES[liste]["page"]).text
    premier, dernier = _ligne(page, noms[0]), _ligne(page, noms[-1])
    assert premier["boutons_ordre"] == [f"Descendre « {noms[0]} »"]
    assert premier["vides_ordre"] == 1
    assert dernier["boutons_ordre"] == [f"Monter « {noms[-1]} »"]
    assert dernier["vides_ordre"] == 1
    milieu = _ligne(page, noms[1])
    assert milieu["boutons_ordre"] == [f"Monter « {noms[1]} »", f"Descendre « {noms[1]} »"]
    assert milieu["vides_ordre"] == 0
    # Le `title` seul n'est plus le nom : aucun ne reste.
    assert 'title="Monter dans la liste"' not in page


def test_une_seule_entree_n_a_aucun_bouton_d_ordre(client):
    _ajouter(client, "lieux", "Seul lieu")
    ligne = _ligne(client.get("/admin/programme-lieux").text, "Seul lieu")
    assert ligne["boutons_ordre"] == [] and ligne["vides_ordre"] == 2


# ---------------------------------------------------------------------------
# 3. « Supprimer… » : un lien, seulement pour un usage nul ; plus de confirm().
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("liste", list(LISTES))
def test_supprimer_n_existe_que_sans_usage(client, liste):
    id_entree = _ajouter(client, liste, "Entrée utilisée")
    _utiliser(liste, id_entree, "Entrée utilisée")
    ligne = _ligne(client.get(LISTES[liste]["page"]).text, "Entrée utilisée")
    assert ligne["liens_danger"] == [] and ligne["boutons_danger"] == []
    assert ligne["note_danger"].startswith("Pas de suppression possible")
    assert "Archiver" in ligne["note_danger"]


@pytest.mark.parametrize("gabarit", ["admin_programme_liste.html",
                                     "admin_categories_signalement.html",
                                     "admin_rangement.html", "_liste_reglable.html",
                                     "admin_supprimer_entree.html"])
def test_aucun_confirm_ni_retour_en_doublon(gabarit):
    texte = (GABARITS / gabarit).read_text(encoding="utf-8")
    assert "return confirm(" not in texte and "onsubmit" not in texte
    assert 'href="/admin"' not in texte          # le fil du cadre suffit


# ---------------------------------------------------------------------------
# 4. Page de confirmation, commune aux cinq listes.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("liste", list(LISTES))
def test_confirmation_get_n_ecrit_rien(client, liste, _journal_isole):
    id_entree = _ajouter(client, liste, "À supprimer")
    base = LISTES[liste]["base"]
    r = client.get(f"{base}/{id_entree}/supprimer")
    assert r.status_code == 200
    assert "<h1>Supprimer « À supprimer »</h1>" in r.text
    assert 'name="confirmation" value="oui"' in r.text
    assert f'action="{base}/{id_entree}/supprimer"' in r.text
    assert "C'est définitif." in r.text and ">Annuler</a>" in r.text
    assert r.text.count("<h1") == 1
    assert _id(liste, "À supprimer") == id_entree
    if LISTES[liste]["journal"]:
        assert _journal(_journal_isole, LISTES[liste]["journal"]) == []


@pytest.mark.parametrize("liste", list(LISTES))
def test_post_sans_case_ne_supprime_rien(client, liste, _journal_isole):
    id_entree = _ajouter(client, liste, "À garder")
    r = client.post(f"{LISTES[liste]['base']}/{id_entree}/supprimer")
    assert r.status_code == 200
    assert escape(MESSAGE_SUPPRESSION_NON_CONFIRMEE) in r.text
    assert 'role="alert"' in r.text and 'aria-invalid="true"' in r.text
    assert "autofocus" in r.text
    assert _id(liste, "À garder") == id_entree
    if LISTES[liste]["journal"]:
        assert _journal(_journal_isole, LISTES[liste]["journal"]) == []


@pytest.mark.parametrize("liste", list(LISTES))
def test_post_confirme_supprime_et_journalise(client, liste, _journal_isole):
    id_entree = _ajouter(client, liste, "À supprimer")
    r = client.post(f"{LISTES[liste]['base']}/{id_entree}/supprimer",
                    data={"confirmation": "oui"}, follow_redirects=False)
    assert r.status_code == 303
    assert "supprim" in r.headers["location"]
    assert all(e["nom"] != "À supprimer" for e in _entrees(liste))
    if LISTES[liste]["journal"]:
        ligne = _journal(_journal_isole, LISTES[liste]["journal"])[-1]
        assert ligne["objet"] == "À supprimer" and ligne["ok"] is True


@pytest.mark.parametrize("liste", list(LISTES))
@pytest.mark.parametrize("methode", ["get", "post"])
def test_entree_introuvable_ramene_a_la_liste(client, liste, methode, _journal_isole):
    base = LISTES[liste]["base"]
    kw = {"data": {"confirmation": "oui"}} if methode == "post" else {}
    r = getattr(client, methode)(f"{base}/987654/supprimer", follow_redirects=False, **kw)
    assert r.status_code == 303
    assert r.headers["location"].startswith(LISTES[liste]["page"] + "?msg=")
    suite = client.get(r.headers["location"])
    assert suite.status_code == 200 and escape(MESSAGE_ENTREE_INTROUVABLE) in suite.text
    if LISTES[liste]["journal"]:
        assert _journal(_journal_isole, LISTES[liste]["journal"]) == []


@pytest.mark.parametrize("liste", list(LISTES))
def test_entree_devenue_utilisee_est_refusee(client, liste):
    id_entree = _ajouter(client, liste, "Prise entre-temps")
    assert client.get(f"{LISTES[liste]['base']}/{id_entree}/supprimer").status_code == 200
    _utiliser(liste, id_entree, "Prise entre-temps")
    r = client.post(f"{LISTES[liste]['base']}/{id_entree}/supprimer",
                    data={"confirmation": "oui"})
    assert "Suppression refusée" in r.text
    assert _id(liste, "Prise entre-temps") == id_entree


@pytest.mark.parametrize("liste", list(LISTES))
def test_confirmation_derriere_la_garde_admin(client, liste):
    id_entree = _ajouter(client, liste, "Gardée")
    client.cookies.clear()
    r = client.get(f"{LISTES[liste]['base']}/{id_entree}/supprimer", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin"
    r = client.post(f"{LISTES[liste]['base']}/{id_entree}/supprimer",
                    data={"confirmation": "oui"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin"
    assert _id(liste, "Gardée") == id_entree


# ---------------------------------------------------------------------------
# 5. Lieux : une saisie refusée ouvre le repli de SA ligne, pas des autres.
# ---------------------------------------------------------------------------
def test_saisie_refusee_ouvre_le_repli_de_sa_ligne(client):
    _ajouter(client, "lieux", "Scène")
    _ajouter(client, "lieux", "Loges")
    id_scene = _id("lieux", "Scène")
    r = client.post(f"/admin/programme-lieux/{id_scene}/renommer",
                    data={"nom": "Scène A", "tables": "abc"})
    assert r.status_code == 400
    scene, loges = _ligne(r.text, "Scène"), _ligne(r.text, "Loges")
    assert scene["details"]["open"] is True
    assert loges["details"]["open"] is False
    (champ,) = scene["invalides"]
    assert champ["value"] == "abc" and "autofocus" in champ
    assert champ["aria-describedby"].split()[0] == "saisie-erreur"
    assert loges["invalides"] == []
    # Le message est DANS le repli ouvert, à côté du champ.
    debut = r.text.index(f'id="id_lieu-{id_scene}-tables"')
    assert r.text.index('id="saisie-erreur"') > debut
    assert r.text.count('id="saisie-erreur"') == 1
    assert 'value="Scène A"' in r.text


def test_ajout_refuse_laisse_les_replis_fermes(client):
    _ajouter(client, "lieux", "Scène")
    r = client.post("/admin/programme-lieux", data={"nom": "Coin", "tables": "0"})
    assert r.status_code == 400
    assert _ligne(r.text, "Scène")["details"]["open"] is False
    assert r.text.count('id="saisie-erreur"') == 1


# ---------------------------------------------------------------------------
# 6. Titres alignés sur le menu de l'administration (un seul domicile).
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("cle, chemin", [
    ("types", "/admin/programme-types"),
    ("publics", "/admin/programme-publics"),
    ("lieux", "/admin/programme-lieux"),
    ("categories", "/admin/categories-signalement"),
])
def test_titre_de_page_egal_au_menu(client, cle, chemin):
    page = client.get(chemin).text
    assert _lire(page).h1 == [ENTREES[cle].libelle]
    assert f"<title>{ENTREES[cle].libelle} — Administration" in page


def test_rangement_garde_son_titre_qui_commence_par_le_menu(client):
    """« Rangement des boîtes » : le libellé du menu en tête, précisé."""
    assert _lire(client.get("/admin/rangement").text).h1[0].startswith(
        ENTREES["rangement"].libelle)


# ---------------------------------------------------------------------------
# 7. Un nom hostile reste du texte : ni geste, ni balise, ni code (le lot a
#    retiré les trois `confirm()` que tests/test_textes_dans_les_gestes.py
#    lisait).
# ---------------------------------------------------------------------------
HOSTILES = ["x'+(document.title='INJECTE')+'", "</script><script>alert(1)</script>",
            "'><img src=x onerror=alert(1)>", "{{ 7*7 }}", "L'Équipe « A » & Cie"]


class _Balises(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.balises, self.gestes, self.textes = [], [], []

    def handle_starttag(self, tag, attrs):
        self.balises.append(tag)
        self.gestes += [n for n, _ in attrs if n.startswith("on")]
        self.textes += [v for n, v in attrs if n in ("value", "aria-label") and v]

    def handle_data(self, data):
        self.textes.append(data)


@pytest.mark.parametrize("nom", HOSTILES)
@pytest.mark.parametrize("liste", ["types", "categories", "emplacements"])
def test_un_nom_hostile_reste_du_texte(client, liste, nom):
    id_entree = _ajouter(client, liste, nom)
    for adresse in (LISTES[liste]["page"], f"{LISTES[liste]['base']}/{id_entree}/supprimer"):
        lu = _Balises()
        lu.feed(client.get(adresse).text)
        assert not lu.gestes and "img" not in lu.balises
        assert lu.balises.count("script") == 1          # celui de base.html
        assert any(nom in t for t in lu.textes)
