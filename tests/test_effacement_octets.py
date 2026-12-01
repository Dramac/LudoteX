"""
Ce qu'on promet d'effacer (planning, jeux demandés, annonces) disparaît du fichier de
la base ET de son journal d'écriture, une autre connexion tenant la base ouverte (le
serveur en marche), même après des modifications : une ligne réécrite ou une page
déplacée laisse une copie que `secure_delete` posé au seul moment d'effacer n'atteint
plus. Chaque test a son témoin.
"""

import random
import sqlite3

import pytest

from app import db, jeux_demandes, models, services
from app.planning import db as pdb
from app.planning import models as pmodels
from app.planning import services as planning
from app.tournoi import models as tmodels

TRACE = b"TRACEDUNOM"


@pytest.fixture
def bases(tmp_path, monkeypatch):
    chemins = {"pret": tmp_path / "pret.db", "planning": tmp_path / "planning.db"}
    monkeypatch.setattr(db, "get_database_path", lambda: chemins["pret"])
    monkeypatch.setattr(pdb, "get_database_path", lambda: chemins["planning"])
    db.init_db()
    pdb.init_db()
    return chemins


def _octets(chemin):
    journal = chemin.with_name(chemin.name + "-wal")
    return chemin.read_bytes() + (journal.read_bytes() if journal.exists() else b"")


def _sans_secure_delete(monkeypatch):
    for m in (models, pmodels):
        monkeypatch.setattr(m, "PRAGMAS", tuple(
            p for p in m.PRAGMAS if "secure_delete" not in p) + ("PRAGMA secure_delete = OFF;",))


def _planning(graine):
    r = random.Random(graine)
    c = pdb.get_connection()
    e = planning.creer_evenement(c, "Édition")
    c.execute("UPDATE evenements SET etat = 'collecte'")
    c.commit()
    codes = []
    for i in range(40):
        codes.append(planning.enregistrer_souhaits(
            c, e, f"{TRACE.decode()}{i}", contact=TRACE.decode(), note="x" * r.randint(0, 400))["code"])
    for i in r.sample(range(40), 25):
        planning.enregistrer_souhaits(c, e, f"{TRACE.decode()}{i}" + "y" * r.randint(0, 25),
                                      note="z" * r.randint(0, 450), code_modif=codes[i])
    return c, e


@pytest.mark.parametrize("graine", range(4))
def test_purge_du_planning_rien_dans_le_fichier_ni_le_journal(bases, graine):
    c, e = _planning(graine)
    tenue = pdb.get_connection()
    assert TRACE in _octets(bases["planning"])
    planning.purger_evenement(c, e)
    assert TRACE not in _octets(bases["planning"])          # serveur en marche
    c.close()
    tenue.close()
    assert TRACE not in _octets(bases["planning"])


def test_temoin_sans_secure_delete_le_planning_laisse_des_copies(bases, monkeypatch):
    """La méthode voit une trace quand il y en a une : le réglage n'est pas décoratif."""
    _sans_secure_delete(monkeypatch)
    restes = 0
    for graine in range(4):
        c, e = _planning(graine)
        planning.purger_evenement(c, e)
        restes += _octets(bases["planning"]).count(TRACE)
        c.close()
    assert restes


def test_supprimer_un_benevole(bases):
    c, e = _planning(0)
    tenue = pdb.get_connection()
    seul = planning.enregistrer_souhaits(c, e, "SEULAPARTIR")["id"]
    planning.supprimer_benevole(c, seul)
    assert b"SEULAPARTIR" not in _octets(bases["planning"])
    assert TRACE in _octets(bases["planning"])              # les autres restent
    tenue.close()
    c.close()


def _demandes(c):
    for i in range(30):
        jeux_demandes.noter(c, f"{TRACE.decode()} {i}", jeux_demandes.nouveau_jeton())
    return [r[0] for r in c.execute("SELECT DISTINCT cle FROM jeux_demandes ORDER BY 1")]


@pytest.mark.parametrize("geste", ["purger", "supprimer", "fusionner"])
def test_jeux_demandes(bases, geste):
    c = db.get_connection()
    cles = _demandes(c)
    tenue = db.get_connection()
    assert TRACE in _octets(bases["pret"])
    if geste == "purger":
        jeux_demandes.purger(c)
    elif geste == "supprimer":
        for cle in cles:
            jeux_demandes.supprimer_groupe(c, cle)
    else:
        jeux_demandes.noter(c, "Propre", jeux_demandes.nouveau_jeton())
        propre = c.execute("SELECT cle FROM jeux_demandes WHERE nom = 'Propre'").fetchone()[0]
        for cle in cles:
            jeux_demandes.fusionner(c, cle, propre)
    assert TRACE not in _octets(bases["pret"])
    tenue.close()
    c.close()


@pytest.mark.parametrize("geste", ["une", "toutes"])
def test_annonces(bases, geste):
    c = db.get_connection()
    a = services.poser_annonce(c, TRACE.decode(), 60)
    tenue = db.get_connection()
    assert TRACE in _octets(bases["pret"])
    services.effacer_annonce(c, a.id) if geste == "une" else services.effacer_toutes_les_annonces(c)
    assert TRACE not in _octets(bases["pret"])
    tenue.close()
    c.close()


def test_effacer_dans_une_transaction_ne_casse_rien(bases):
    """La clôture efface les annonces DANS sa transaction : pas de troncature possible ici."""
    c = db.get_connection()
    services.poser_annonce(c, TRACE.decode(), 60)
    with services.transaction(c):
        assert services.effacer_toutes_les_annonces(c) == 1
    assert c.execute("SELECT COUNT(*) FROM annonces_ecran").fetchone()[0] == 0
    c.close()
    assert TRACE not in _octets(bases["pret"])


def test_un_lecteur_en_cours_ne_bloque_pas_le_geste(bases):
    """Le geste réussit ; la trace part à la fermeture de la dernière connexion."""
    c, e = _planning(0)
    lecteur = pdb.get_connection()
    lecteur.execute("BEGIN")
    lecteur.execute("SELECT * FROM benevoles").fetchone()
    planning.purger_evenement(c, e)
    assert c.execute("SELECT COUNT(*) FROM benevoles").fetchone()[0] == 0
    (delai,) = c.execute("PRAGMA busy_timeout").fetchone()
    assert delai == int(db.TIMEOUT_ECRITURE_S * 1000)
    lecteur.rollback()
    lecteur.close()
    c.close()
    assert TRACE not in _octets(bases["planning"])


@pytest.mark.parametrize("module", [models, pmodels, tmodels])
def test_secure_delete_sur_toute_connexion_des_trois_bases(module):
    c = sqlite3.connect(":memory:")
    c.execute("PRAGMA secure_delete = OFF")
    for pragma in module.PRAGMAS:
        c.execute(pragma)
    assert c.execute("PRAGMA secure_delete").fetchone()[0] == 1
