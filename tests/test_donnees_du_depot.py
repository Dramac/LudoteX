"""
La suite de tests n'ouvre jamais une base du dossier `data/` du dépôt.

Garde de la fixture `_donnees_du_depot_intouchables` (tests/conftest.py). Ces
tests n'approchent JAMAIS le vrai `data/` : ils déplacent la surveillance vers
un dossier temporaire.
"""

import sqlite3

import pytest

from app import formation
from tests import conftest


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


def test_le_crochet_ignore_les_autres_bases(tmp_path, monkeypatch):
    surveille = tmp_path / "data"
    surveille.mkdir()
    monkeypatch.setattr(conftest, "DONNEES_DU_DEPOT", str(surveille.resolve()))
    sqlite3.connect(tmp_path / "ailleurs.db").close()
    sqlite3.connect(":memory:").close()
    sqlite3.connect(tmp_path / "data-voisin.db").close()
    assert conftest._acces_donnees_du_depot == []
