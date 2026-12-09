"""
La suite de tests n'ouvre jamais une base du dossier `data/` du dépôt.

Garde de la fixture `_donnees_du_depot_intouchables` (tests/conftest.py). Ces
tests n'approchent JAMAIS le vrai `data/` : ils déplacent la surveillance vers
un dossier temporaire.
"""

import sqlite3
import sys

import pytest

from app import formation

# La copie de conftest que PYTEST charge, sous le nom `conftest` : c'est la
# sienne qui porte la fixture autouse et vide la liste avant chaque test.
# `from tests import conftest` en charge une SECONDE copie (d'autres fichiers
# le font pour ses constantes), avec son propre crochet et sa propre liste,
# jamais vidée : elle gardait les ouvertures faites à la collecte, et ce test
# échouait en suite complète seulement (constat du 2026-12-09).
conftest = sys.modules.get("conftest") or sys.modules["tests.conftest"]


def test_le_catalogue_source_de_formation_n_est_pas_le_vrai(tmp_path):
    """Sans réglage propre au test, la formation ne lit pas `data/pret-jeux.db`."""
    chemin = formation._chemin_catalogue_source()
    assert not chemin.exists()
    assert formation._lire_noms_catalogue_source() == []
    # Le peuplement retombe alors sur ses noms de secours, toujours au complet.
    assert len(formation.noms_jeux_formation(formation.NB_JEUX)) == formation.NB_JEUX


@pytest.mark.parametrize("forme", ["chemin", "uri", "relatif"])
def test_le_crochet_note_toute_ouverture_sous_le_dossier_surveille(
        tmp_path, monkeypatch, forme):
    surveille = tmp_path / "data"
    surveille.mkdir()
    base = surveille / "pret-jeux.db"
    sqlite3.connect(base).close()
    monkeypatch.setattr(conftest, "DONNEES_DU_DEPOT", str(surveille.resolve()))
    monkeypatch.chdir(tmp_path)
    cible = {"chemin": str(base), "uri": f"file:{base}?mode=ro",
             "relatif": "data/pret-jeux.db"}[forme]
    sqlite3.connect(cible, uri=forme == "uri").close()
    try:
        # Une URI est notée par son chemin, sans `file:` ni paramètres.
        attendu = str(base) if forme == "uri" else cible
        assert conftest._acces_donnees_du_depot == [attendu]
    finally:
        # Vidé ici : sinon la fixture ferait échouer ce test à la sortie.
        conftest._acces_donnees_du_depot.clear()


def test_les_trois_bases_par_defaut_sont_dans_le_dossier_du_test(tmp_path):
    """
    Un test qui ne prépare aucune base n'atteint jamais `data/` : l'export des
    statistiques lit le nom de l'association, et le lisait dans le vrai
    `data/pret-jeux.db` sous un simple `pytest -q`.
    """
    from app import db as pret_db
    from app import exports
    from app.planning import db as planning_db
    from app.tournoi import db as tournoi_db

    for module in (pret_db, tournoi_db, planning_db):
        assert module.get_database_path().parent == tmp_path, module.__name__
    exports.construire_xlsx({"globales": {"total_prets": 0, "en_cours": 0,
                                          "titres_pretes": 0, "nb_titres": 0},
                             "plus": [], "prets": [], "metrique": "total"},
                            "toutes périodes")
    assert conftest._acces_donnees_du_depot == []


def test_le_crochet_ignore_les_autres_bases(tmp_path, monkeypatch):
    surveille = tmp_path / "data"
    surveille.mkdir()
    monkeypatch.setattr(conftest, "DONNEES_DU_DEPOT", str(surveille.resolve()))
    sqlite3.connect(tmp_path / "ailleurs.db").close()
    sqlite3.connect(":memory:").close()
    sqlite3.connect(tmp_path / "data-voisin.db").close()
    assert conftest._acces_donnees_du_depot == []
