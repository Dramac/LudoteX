"""Catalogue en grille sur ordinateur (série grand écran, lot 1).

La liste des jeux du catalogue (`/catalogue`) et celle de « Rechercher un
jeu » (`/admin/jeux`) partagent UNE grille, `.catalogue-grille` (section 3d
de `style.css`) : autant de colonnes que la largeur en tient, à partir du
seuil des grilles de mise en page (900 px, sections 3a à 3e). Sous le seuil,
rien ne change : une carte par ligne, page de 540 px.

Ce qui se défait sans bruit, et que ces tests gardent :

1. le catalogue rendu (visiteur ET bénévole : la même page) porte
   `contenu-large` et la classe de grille ;
2. `/admin/jeux` porte toujours la même classe de grille ;
3. la grille ne s'applique qu'au-dessus du seuil, et la liste vide y couvre
   toute la ligne ;
4. sous le seuil, le catalogue revient à la largeur de `.contenu` : sans
   cette règle, `.contenu-large` (min(1180px, 96vw), à toute largeur)
   rétrécirait la page d'un téléphone et étalerait la liste d'une tablette.
"""

import re
from pathlib import Path

import pytest

from tests.test_admin_menu import _blocs_media

# Le seuil retenu, lu ICI seulement : les grilles de mise en page de
# l'administration (sections 3a à 3e) démarrent au même.
SEUIL = 900
GRILLE = f"(min-width: {SEUIL}px)"
SOUS_LE_SEUIL = f"not all and {GRILLE}"

# Sans les commentaires : la section 3d cite ses propres classes en prose.
CSS = re.sub(r"/\*.*?\*/", "", (Path(__file__).resolve().parent.parent / "app" / "static"
             / "css" / "style.css").read_text(encoding="utf-8"), flags=re.S)

JETON = "jeton-test-secret-32-caracteres"
MOT_DE_PASSE = "secret-admin-grille"


@pytest.fixture
def bases(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("TOURNOI_DATABASE_PATH", str(tmp_path / "tournoi.db"))
    monkeypatch.setenv("PLANNING_DATABASE_PATH", str(tmp_path / "planning.db"))
    monkeypatch.setenv("ADMIN_PASSWORD", MOT_DE_PASSE)
    monkeypatch.setenv("PRET_TOKEN", JETON)
    from app import admin_auth, db
    from app.planning import db as pdb
    from app.tournoi import db as tdb

    monkeypatch.setattr(admin_auth, "_sessions", {})
    monkeypatch.setattr(admin_auth, "_appareils", {})
    monkeypatch.setattr(db, "get_database_path", lambda: tmp_path / "test.db")
    monkeypatch.setattr(tdb, "get_database_path", lambda: tmp_path / "tournoi.db")
    monkeypatch.setattr(pdb, "get_database_path", lambda: tmp_path / "planning.db")
    tdb.init_db()
    pdb.init_db()
    conn = db.get_connection()
    db.init_db(conn)
    conn.execute("INSERT INTO titres (reference_titre, nom) VALUES ('CATAN', 'Catan')")
    conn.execute("INSERT INTO exemplaires (id_exemplaire, reference_titre) VALUES ('001', 'CATAN')")
    conn.commit()
    conn.close()
    return tmp_path


def _client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


@pytest.fixture
def visiteur(bases):
    return _client()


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


def _classes_main(html):
    m = re.search(r'<main class="([^"]*)"', html)
    assert m, "pas de <main> rendu"
    return m.group(1).split()


def _classes_liste(html):
    m = re.search(r'<ul class="([^"]*\bcatalogue-liste\b[^"]*)"', html)
    assert m, "pas de liste de jeux rendue"
    return m.group(1).split()


# ---------------------------------------------------------------------------
# 1 et 2. Les gabarits rendus
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("profil", ["visiteur", "benevole"])
def test_catalogue_elargi_et_en_grille(profil, request):
    client = request.getfixturevalue(profil)
    r = client.get("/catalogue")
    assert r.status_code == 200
    assert "Catan" in r.text
    main = _classes_main(r.text)
    assert "contenu-large" in main and "page-catalogue" in main
    assert "catalogue-grille" in _classes_liste(r.text)


def test_catalogue_vide_garde_la_grille_et_le_message(visiteur):
    r = visiteur.get("/catalogue?q=aucun-jeu-de-ce-nom")
    assert "catalogue-grille" in _classes_liste(r.text)
    assert re.search(r'<li class="jeu jeu-vide">', r.text)


def test_admin_jeux_partage_la_meme_grille(admin):
    r = admin.get("/admin/jeux")
    assert r.status_code == 200
    assert "catalogue-grille" in _classes_liste(r.text)
    assert "contenu-large" in _classes_main(r.text)


# ---------------------------------------------------------------------------
# 3. La feuille de style : la grille au-dessus du seuil seulement
# ---------------------------------------------------------------------------
def _blocs_avec(motif):
    return [(c, corps) for c, corps in _blocs_media(CSS) if re.search(motif, corps)]


def test_grille_sous_la_media_query_du_seuil_seulement():
    blocs = _blocs_avec(r"\.catalogue-grille\s*\{[^}]*display:\s*grid")
    assert [c for c, _ in blocs] == [GRILLE]
    corps = blocs[0][1]
    # Autant de colonnes que la largeur en tient (auto-fill), et non un
    # nombre fixe ; jamais de placement « dense », qui défait l'ordre de
    # lecture du HTML.
    assert re.search(r"grid-template-columns:\s*repeat\(auto-fill,", corps)
    assert "dense" not in corps
    # Hors media query, la classe ne pose rien : sous le seuil, une liste.
    dans_les_blocs = sum(corps.count(".catalogue-grille") for _, corps in _blocs_media(CSS))
    assert CSS.count(".catalogue-grille") == dans_les_blocs


def test_liste_vide_couvre_toute_la_ligne_de_la_grille():
    (condition, corps), = _blocs_avec(r"\.catalogue-grille \.jeu-vide\s*\{")
    assert condition == GRILLE
    assert re.search(r"\.catalogue-grille \.jeu-vide\s*\{\s*grid-column:\s*1\s*/\s*-1;", corps)


def test_ecart_unique_entre_rangees():
    # La marge basse de .jeu s'ajouterait à l'écart de la grille : deux
    # écarts différents entre les rangées.
    (_, corps), = _blocs_avec(r"\.catalogue-grille \.jeu\s*\{")
    assert re.search(r"\.catalogue-grille \.jeu\s*\{[^}]*margin-bottom:\s*0;", corps)


# ---------------------------------------------------------------------------
# 4. Sous le seuil, le catalogue garde la largeur de .contenu
# ---------------------------------------------------------------------------
def test_catalogue_sous_le_seuil_a_la_largeur_de_contenu():
    largeur_contenu = re.search(r"^\.contenu\s*\{[^}]*max-width:\s*([^;]+);", CSS, re.M).group(1)
    blocs = _blocs_avec(r"\.page-catalogue\.contenu-large\s*\{")
    assert [c for c, _ in blocs] == [SOUS_LE_SEUIL]
    assert re.search(r"\.page-catalogue\.contenu-large\s*\{\s*max-width:\s*"
                     + re.escape(largeur_contenu) + r";", blocs[0][1])
