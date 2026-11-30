"""
Migration de la base tournois vers les créneaux :
`app/tournoi/migration_creneaux.py`, écrite au lot creneaux-1, branchée au
démarrage par `init_db` au lot creneaux-2 (les tests de `init_db`, des
lecteurs et des adresses sont dans `tests/test_branchement_creneaux.py`).

LA BASE D'AVANT EST CONSTRUITE PAR SQL, avec les anciens schémas gardés dans
`models.py` (`SCHEMA_ANCIENNES_TABLES`) : depuis le lot creneaux-2, les
services écrivent dans les créneaux et ne savent plus fabriquer une base
d'avant. Les lignes reprennent ce que les services d'avant écrivaient
(mêmes colonnes, mêmes états, rencontres d'une ronde suisse avec un bye et
d'un high score). Les listes (lieux, types, publics) passent toujours par
les services : elles n'ont pas changé.

Voir docs/conception-creneaux.md §4.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

import pytest

from app.tournoi import db as tournoi_db
from app.tournoi import migration_creneaux, models, programme
from app.tournoi import services as tournoi_services

# Pseudos assez singuliers pour être cherchés dans les octets du fichier.
PSEUDO_SEUL = "Zorglubette-XQ7"
EQUIPE = "Les-Hiboux-KW3"
MEMBRE = "Membre-Hibou-PJ9"


# ===========================================================================
# Outils
# ===========================================================================
def _ouvrir(chemin: Path) -> sqlite3.Connection:
    c = sqlite3.connect(chemin)
    c.row_factory = sqlite3.Row
    for pragma in models.PRAGMAS:
        c.execute(pragma)
    return c


# Index qu'une base d'avant portait (l'ancien `SCHEMA_INDEXES`, retiré du
# démarrage au lot creneaux-2) : recopiés ici pour qu'elle soit fidèle.
INDEX_D_AVANT = """
CREATE INDEX IF NOT EXISTS idx_inscriptions_tournoi ON inscriptions (id_tournoi);
CREATE INDEX IF NOT EXISTS idx_inscriptions_code    ON inscriptions (code_desinscription);
CREATE INDEX IF NOT EXISTS idx_rencontres_tournoi   ON rencontres (id_tournoi);
CREATE INDEX IF NOT EXISTS idx_programme_date_heure ON programme (date_heure);
CREATE INDEX IF NOT EXISTS idx_programme_etat       ON programme (etat);
CREATE INDEX IF NOT EXISTS idx_programme_publics_public ON programme_publics (id_public);
"""

CREE_LE = "2026-11-01T08:00:00+00:00"


def creer_base_d_avant(chemin: Path, *, avec_lieux: bool = True) -> sqlite3.Connection:
    """
    Base au schéma d'avant les créneaux, listes amorcées (types et publics par
    défaut), sans aucune ligne de tournoi ni de programme. `avec_lieux=False` :
    celle d'avant le lot creneaux-1 (sans `lieux_creneaux`). Partagée avec
    `tests/test_branchement_creneaux.py`.
    """
    c = _ouvrir(chemin)
    listes = models.SCHEMA_LISTES if avec_lieux else (
        models.SCHEMA_TYPES_PROGRAMME, models.SCHEMA_PUBLICS_PROGRAMME)
    for instruction in listes + models.SCHEMA_ANCIENNES_TABLES + (INDEX_D_AVANT,):
        c.executescript(instruction)
    tournoi_db._seed_types_programme(c)
    tournoi_db._seed_publics_programme(c, base_d_avant=False)
    c.commit()
    return c


def tournoi_d_avant(c: sqlite3.Connection, nom: str, *, etat: str = "brouillon", **champs) -> int:
    """Un tournoi écrit comme les services d'avant l'écrivaient."""
    colonnes = {"nom": nom, "etat": etat, "date_creation": CREE_LE, **champs}
    cur = c.execute(
        f"INSERT INTO tournois ({', '.join(colonnes)}) "
        f"VALUES ({', '.join('?' for _ in colonnes)})", tuple(colonnes.values()))
    return int(cur.lastrowid)


def inscription_d_avant(c: sqlite3.Connection, id_tournoi: int, pseudo: str,
                        membres: list[str] | None = None, code: str | None = None) -> int:
    cur = c.execute(
        "INSERT INTO inscriptions (id_tournoi, pseudo, membres, code_desinscription, "
        "date_inscription) VALUES (?, ?, ?, ?, ?)",
        (id_tournoi, pseudo, json.dumps(membres, ensure_ascii=False) if membres else None,
         code or f"code-{pseudo}", CREE_LE))
    return int(cur.lastrowid)


def rencontre_d_avant(c: sqlite3.Connection, id_tournoi: int, **champs) -> int:
    colonnes = {"id_tournoi": id_tournoi, **champs}
    cur = c.execute(
        f"INSERT INTO rencontres ({', '.join(colonnes)}) "
        f"VALUES ({', '.join('?' for _ in colonnes)})", tuple(colonnes.values()))
    return int(cur.lastrowid)


def element_d_avant(c: sqlite3.Connection, intitule: str, *, etat: str = "brouillon",
                    publics: list[int] = (), jeux: list[str] = (), **champs) -> int:
    colonnes = {"intitule": intitule, "etat": etat, "date_creation": CREE_LE, **champs}
    cur = c.execute(
        f"INSERT INTO programme ({', '.join(colonnes)}) "
        f"VALUES ({', '.join('?' for _ in colonnes)})", tuple(colonnes.values()))
    id_e = int(cur.lastrowid)
    c.executemany("INSERT INTO programme_publics (id_element, id_public) VALUES (?, ?)",
                  [(id_e, p) for p in publics])
    c.executemany("INSERT INTO programme_jeux (id_element, reference_titre) VALUES (?, ?)",
                  [(id_e, j) for j in jeux])
    return id_e


def _empreinte(c: sqlite3.Connection) -> tuple:
    """Schéma complet et toutes les lignes de toutes les tables."""
    schema = tuple(tuple(r) for r in c.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"))
    donnees = []
    for (table,) in c.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name").fetchall():
        lignes = sorted(tuple(r) for r in c.execute(f"SELECT * FROM {table}"))
        donnees.append((table, tuple(map(repr, lignes))))
    return schema, tuple(donnees)


def _tables(c: sqlite3.Connection) -> set[str]:
    return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _colonnes(c: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in c.execute(f"PRAGMA table_info({table})")]


def peupler_d_avant(c: sqlite3.Connection) -> dict:
    """
    Une base d'édition réaliste d'avant les créneaux : lieux, tournois de
    chaque état (individuel, par équipes, sans date), inscrits, rencontres
    dont un bye, éléments de programme de chaque état avec types, publics et
    jeux. Partagée avec `tests/test_branchement_creneaux.py`.
    """
    ids: dict = {}
    # Lieux par SQL : depuis le lot creneaux-2, créer un lieu par le service
    # rattache les créneaux de même texte, et une base d'avant n'en a pas.
    ids["scene"] = c.execute("INSERT INTO lieux_creneaux (nom, tables, actif, ordre) "
                             "VALUES ('Scène', 4, 1, 0)").lastrowid
    ids["archive"] = c.execute("INSERT INTO lieux_creneaux (nom, tables, actif, ordre) "
                               "VALUES ('Hall', NULL, 0, 1)").lastrowid

    # Tournoi en brouillon, sans date, lieu inconnu de la liste.
    ids["t_brouillon"] = tournoi_d_avant(c, "Coupe brouillon", jeu="Jeu A",
                                         emplacement="  Table   9 ")
    # Tournoi aux inscriptions ouvertes, lieu « scène » (casse et espaces).
    ids["t_inscriptions"] = tournoi_d_avant(
        c, "Coupe ouverte", etat="inscriptions", jeu="Jeu B", age="10+",
        date_heure="2026-11-14T13:00:00+00:00", duree_min=90, nb_places=8,
        emplacement="scène  ", inscription_en_ligne=1)
    ids["code_seul"] = "code-seul-avant"
    inscription_d_avant(c, ids["t_inscriptions"], PSEUDO_SEUL, code=ids["code_seul"])
    # Tournoi lancé en ronde suisse à trois joueurs : un bye.
    ids["t_lance"] = tournoi_d_avant(
        c, "Coupe suisse", etat="lance", date_heure="2026-11-14T15:00:00+00:00",
        emplacement="Hall", inscription_en_ligne=0, restriction_nombre=16,
        mode_scoring="ronde_suisse", nb_rondes=2, bo3=1)
    j1, j2, j3 = (inscription_d_avant(c, ids["t_lance"], p)
                  for p in ("Joueur-1", "Joueur-2", "Joueur-3"))
    rencontre_d_avant(c, ids["t_lance"], ronde=1, participant_a=j1, participant_b=j2)
    rencontre_d_avant(c, ids["t_lance"], ronde=1, participant_a=j3, resultat="a")
    # Tournoi par équipes terminé, en high score.
    ids["t_termine"] = tournoi_d_avant(
        c, "Coupe équipes", etat="termine", date_heure="2026-11-15T09:00:00+00:00",
        par_equipes=1, taille_equipe=2, mode_scoring="high_score")
    ids["code_equipe"] = "code-equipe-avant"
    e1 = inscription_d_avant(c, ids["t_termine"], EQUIPE, [MEMBRE, "Membre-2"],
                             code=ids["code_equipe"])
    e2 = inscription_d_avant(c, ids["t_termine"], "Autre-equipe", ["A", "B"])
    rencontre_d_avant(c, ids["t_termine"], participant_a=e1, score_a=12)
    rencontre_d_avant(c, ids["t_termine"], participant_a=e2, score_a=7)

    # Programme : un élément par état, types, publics, jeux.
    # Lus par SQL : le compte d'usage des listes lit `creneaux`, qu'une base
    # d'avant n'a pas encore.
    types = {r[0]: r[1] for r in c.execute("SELECT nom, id_type FROM types_programme")}
    publics = [r[0] for r in c.execute("SELECT id_public FROM publics_programme ORDER BY ordre")]
    ids["e_brouillon"] = element_d_avant(c, "Atelier brouillon", lieu="Loges")
    ids["e_publie"] = element_d_avant(
        c, "Initiation", etat="publie", description="Pour débuter",
        id_type=types["Initiation"], date_heure="2026-11-14T10:00:00+00:00", duree_min=60,
        lieu="SCÈNE", jauge=12, publics=publics[:2], jeux=["JEU-A", "JEU-B"])
    ids["e_annule"] = element_d_avant(c, "Animation annulée", etat="annule",
                                      id_type=types["Animation"])
    c.commit()
    return ids


@pytest.fixture
def base(tmp_path):
    chemin = tmp_path / "tournoi.db"
    c = creer_base_d_avant(chemin)
    ids = peupler_d_avant(c)
    yield chemin, c, ids
    c.close()


# ===========================================================================
# Le schéma de démarrage : les listes d'abord, les anciennes tables à part
# ===========================================================================
def test_les_listes_ne_portent_ni_creneaux_ni_anciennes_tables():
    """
    `init_db` crée les listes AVANT la migration : elles ne doivent rien
    créer de ce que la migration crée ou reconstruit, sinon une base d'avant
    verrait une `inscriptions` neuve qui ne fait rien, ou un index sur
    `inscriptions (id_creneau)` qui échoue.
    """
    listes = "\n".join(models.SCHEMA_LISTES)
    for nom in ("EXISTS creneaux ", "creneaux_jeux", "creneaux_publics", "id_creneau",
                "inscriptions", "rencontres", "EXISTS tournois", "EXISTS programme "):
        assert nom not in listes, nom


def test_le_schema_neuf_ne_cree_plus_les_anciennes_tables():
    neuf = "\n".join(models.SCHEMA_STATEMENTS)
    for ancienne in ("EXISTS tournois", "EXISTS programme ", "programme_jeux",
                     "programme_publics"):
        assert ancienne not in neuf, ancienne
    assert not re.search(r"(?<!ancien_)id_tournoi", neuf)


# ===========================================================================
# Migration : contenu
# ===========================================================================
def test_migration_nombres_et_resume(base):
    _, c, ids = base
    (nb_rencontres,) = c.execute("SELECT COUNT(*) FROM rencontres").fetchone()
    resume = migration_creneaux.migrer_vers_creneaux(c)
    assert resume == {
        "faite": True, "creneaux_tournois": 4, "creneaux_programme": 3,
        "inscriptions": 6, "rencontres": nb_rencontres,
        "inscriptions_ignorees": 0, "rencontres_ignorees": 0,
        # « scène  » (tournoi) et « SCÈNE » (élément) ; « Hall » est archivé.
        "lieux_rattaches": 2,
        # « Table 9 », « Hall » (lieu archivé), « Loges ».
        "textes_non_rattaches": 3,
    }
    assert nb_rencontres == 4
    assert c.execute("SELECT COUNT(*) FROM creneaux").fetchone()[0] == 7


def test_un_tournoi_garde_son_identifiant(base):
    _, c, ids = base
    migration_creneaux.migrer_vers_creneaux(c)
    for cle in ("t_brouillon", "t_inscriptions", "t_lance", "t_termine"):
        (id_creneau,) = c.execute("SELECT id_creneau FROM creneaux WHERE ancien_id_tournoi = ?",
                                  (ids[cle],)).fetchone()
        assert id_creneau == ids[cle], cle


def test_le_programme_passe_au_dela_de_tout_ancien_identifiant(base):
    """
    Les éléments recopiés, puis tout créneau neuf, ont un identifiant
    supérieur au plus grand ancien identifiant, supprimés compris
    (`sqlite_sequence`) : une ancienne adresse `/programme/<n>` ne peut
    jamais désigner un créneau neuf.
    """
    _, c, ids = base
    # Un élément créé puis supprimé : son identifiant ne doit jamais revenir.
    perdu = element_d_avant(c, "Supprimé")
    c.execute("DELETE FROM programme WHERE id_element = ?", (perdu,))
    c.commit()
    plus_grand = max(perdu, *(ids[k] for k in ids if k.startswith(("t_", "e_"))))
    migration_creneaux.migrer_vers_creneaux(c)
    recopies = [r[0] for r in c.execute(
        "SELECT id_creneau FROM creneaux WHERE ancien_id_element IS NOT NULL")]
    assert len(recopies) == 3 and min(recopies) > plus_grand
    neuf = programme.creer_element(c, "Neuf")
    assert neuf > max(recopies)


def test_ancien_tournoi_7_et_ancien_element_7_coexistent(tmp_path):
    c = creer_base_d_avant(tmp_path / "sept.db")
    c.execute("INSERT INTO tournois (id_tournoi, nom, etat, date_creation) "
              "VALUES (7, 'Tournoi sept', 'inscriptions', ?)", (CREE_LE,))
    c.execute("INSERT INTO programme (id_element, intitule, etat, date_creation) "
              "VALUES (7, 'Atelier sept', 'publie', ?)", (CREE_LE,))
    c.commit()
    migration_creneaux.migrer_vers_creneaux(c)
    tournoi = c.execute("SELECT * FROM creneaux WHERE ancien_id_tournoi = 7").fetchone()
    element = c.execute("SELECT * FROM creneaux WHERE ancien_id_element = 7").fetchone()
    assert tournoi["id_creneau"] == 7 and tournoi["intitule"] == "Tournoi sept"
    assert element["id_creneau"] > 7 and element["intitule"] == "Atelier sept"
    c.close()


def test_migration_champ_par_champ_des_tournois(base):
    _, c, ids = base
    avant = {r["id_tournoi"]: dict(r) for r in c.execute("SELECT * FROM tournois")}
    migration_creneaux.migrer_vers_creneaux(c)
    creneaux = {r["ancien_id_tournoi"]: dict(r) for r in c.execute(
        "SELECT * FROM creneaux WHERE ancien_id_tournoi IS NOT NULL")}
    assert set(creneaux) == set(avant)
    for id_t, t in avant.items():
        cr = creneaux[id_t]
        assert cr["intitule"] == t["nom"]
        for champ in ("jeu", "age", "date_heure", "duree_min", "inscription_en_ligne",
                      "par_equipes", "taille_equipe", "mode_scoring", "nb_rondes", "bo3",
                      "restriction_nombre", "date_creation"):
            assert cr[champ] == t[champ], champ
        assert cr["joueurs_max"] == t["nb_places"]
        assert cr["est_tournoi"] == 1 and cr["ancien_id_element"] is None
        assert cr["format"] == ("equipes" if t["par_equipes"] else None)
        assert cr["ref"] is None and cr["boites"] is None and cr["gagnant"] is None
        assert cr["responsables"] is None and cr["consigne_interne"] is None
        etat, etat_tournoi = migration_creneaux.ETATS_TOURNOI_VERS_CRENEAU[t["etat"]]
        assert (cr["etat"], cr["etat_tournoi"]) == (etat, etat_tournoi)

    assert creneaux[ids["t_brouillon"]]["date_heure"] is None
    assert (creneaux[ids["t_brouillon"]]["etat"],
            creneaux[ids["t_brouillon"]]["etat_tournoi"]) == ("brouillon", "prevu")
    assert creneaux[ids["t_inscriptions"]]["etat_tournoi"] == "inscriptions"
    assert creneaux[ids["t_lance"]]["etat_tournoi"] == "lance"
    assert creneaux[ids["t_termine"]]["etat_tournoi"] == "termine"
    for id_t in (ids["t_inscriptions"], ids["t_lance"], ids["t_termine"]):
        assert creneaux[id_t]["etat"] == "publie"

    # Lieux : rattaché, libre (texte aux espaces réduits), archivé = libre.
    assert creneaux[ids["t_inscriptions"]]["id_lieu"] == ids["scene"]
    assert creneaux[ids["t_inscriptions"]]["lieu_libre"] is None
    assert creneaux[ids["t_brouillon"]]["id_lieu"] is None
    assert creneaux[ids["t_brouillon"]]["lieu_libre"] == "Table 9"
    assert creneaux[ids["t_lance"]]["lieu_libre"] == "Hall"
    assert creneaux[ids["t_termine"]]["id_lieu"] is None
    assert creneaux[ids["t_termine"]]["lieu_libre"] is None


def test_correspondance_des_etats_couvre_tous_les_etats():
    assert set(migration_creneaux.ETATS_TOURNOI_VERS_CRENEAU) == set(models.ETATS)
    for etat, etat_tournoi in migration_creneaux.ETATS_TOURNOI_VERS_CRENEAU.values():
        assert etat in models.ETATS_CRENEAU
        # Annuler garde le déroulé (lot creneaux-6a).
        assert etat_tournoi in models.ETATS_TOURNOI_CRENEAU or etat == "annule"


def test_migration_champ_par_champ_du_programme(base):
    _, c, ids = base
    avant = {r["id_element"]: dict(r) for r in c.execute("SELECT * FROM programme")}
    jeux_avant = sorted(tuple(r) for r in c.execute("SELECT * FROM programme_jeux"))
    publics_avant = sorted(tuple(r) for r in c.execute("SELECT * FROM programme_publics"))
    migration_creneaux.migrer_vers_creneaux(c)
    creneaux = {r["ancien_id_element"]: dict(r) for r in c.execute(
        "SELECT * FROM creneaux WHERE ancien_id_element IS NOT NULL")}
    assert set(creneaux) == set(avant)
    for id_e, e in avant.items():
        cr = creneaux[id_e]
        for champ in ("intitule", "description", "id_type", "date_heure", "duree_min",
                      "etat", "date_creation"):
            assert cr[champ] == e[champ], champ
        assert cr["joueurs_max"] == e["jauge"]
        assert cr["est_tournoi"] == 0 and cr["etat_tournoi"] is None
        assert cr["ancien_id_tournoi"] is None and cr["format"] is None
    assert creneaux[ids["e_publie"]]["id_lieu"] == ids["scene"]
    assert creneaux[ids["e_brouillon"]]["lieu_libre"] == "Loges"

    traduction = {e: creneaux[e]["id_creneau"] for e in creneaux}
    jeux = sorted(tuple(r) for r in c.execute("SELECT * FROM creneaux_jeux"))
    publics = sorted(tuple(r) for r in c.execute("SELECT * FROM creneaux_publics"))
    assert jeux == sorted((traduction[e], ref) for e, ref in jeux_avant)
    assert publics == sorted((traduction[e], p) for e, p in publics_avant)
    assert len(jeux) == 2 and len(publics) == 2


def test_inscriptions_et_rencontres_gardent_leurs_identifiants(base):
    _, c, ids = base
    insc_avant = {r["id_inscription"]: dict(r) for r in c.execute("SELECT * FROM inscriptions")}
    renc_avant = {r["id_rencontre"]: dict(r) for r in c.execute("SELECT * FROM rencontres")}
    assert any(r["participant_b"] is None for r in renc_avant.values())  # un bye
    migration_creneaux.migrer_vers_creneaux(c)
    vers_creneau = {r["ancien_id_tournoi"]: r["id_creneau"] for r in c.execute(
        "SELECT ancien_id_tournoi, id_creneau FROM creneaux WHERE est_tournoi = 1")}

    insc = {r["id_inscription"]: dict(r) for r in c.execute("SELECT * FROM inscriptions")}
    assert set(insc) == set(insc_avant)
    for i, avant in insc_avant.items():
        assert insc[i]["id_creneau"] == vers_creneau[avant["id_tournoi"]]
        for champ in ("pseudo", "membres", "code_desinscription", "date_inscription"):
            assert insc[i][champ] == avant[champ]

    renc = {r["id_rencontre"]: dict(r) for r in c.execute("SELECT * FROM rencontres")}
    assert set(renc) == set(renc_avant)
    for r, avant in renc_avant.items():
        assert renc[r]["id_creneau"] == vers_creneau[avant["id_tournoi"]]
        for champ in ("ronde", "participant_a", "participant_b", "score_a", "score_b",
                      "resultat"):
            assert renc[r][champ] == avant[champ]

    # Le code de désinscription d'avant retrouve toujours son inscription.
    ligne = c.execute("SELECT pseudo FROM inscriptions WHERE code_desinscription = ?",
                      (ids["code_seul"],)).fetchone()
    assert ligne["pseudo"] == PSEUDO_SEUL


def test_schema_apres_migration(base):
    _, c, _ = base
    migration_creneaux.migrer_vers_creneaux(c)
    assert c.execute("PRAGMA foreign_key_check").fetchall() == []
    assert c.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    tables = _tables(c)
    assert {"creneaux", "creneaux_jeux", "creneaux_publics", "lieux_creneaux"} <= tables
    # Les anciennes inscriptions et rencontres ont disparu, sans copie renommée.
    assert not {t for t in tables if "avant" in t}
    assert "id_tournoi" not in _colonnes(c, "inscriptions")
    assert "id_creneau" in _colonnes(c, "inscriptions")
    assert "id_creneau" in _colonnes(c, "rencontres")
    # Tournois et programme restent, intacts et non lus.
    assert {"tournois", "programme", "programme_jeux", "programme_publics"} <= tables
    # Index : noms neufs, bien attachés aux nouvelles tables (piège des noms).
    index = {r["name"]: r["tbl_name"] for r in c.execute(
        "SELECT name, tbl_name FROM sqlite_master WHERE type = 'index'")}
    assert index["idx_inscriptions_creneau"] == "inscriptions"
    assert index["idx_inscriptions_creneau_code"] == "inscriptions"
    assert index["idx_rencontres_creneau"] == "rencontres"
    assert index["idx_creneaux_ancien_tournoi"] == "creneaux"
    assert index["idx_creneaux_ancien_element"] == "creneaux"
    assert "idx_inscriptions_tournoi" not in index and "idx_rencontres_tournoi" not in index
    # Cascades refaites : supprimer un créneau supprime ses inscriptions.
    id_cr = c.execute("SELECT id_creneau FROM inscriptions LIMIT 1").fetchone()[0]
    c.execute("DELETE FROM creneaux WHERE id_creneau = ?", (id_cr,))
    assert c.execute("SELECT COUNT(*) FROM inscriptions WHERE id_creneau = ?",
                     (id_cr,)).fetchone()[0] == 0
    # Unicité de l'origine.
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("INSERT INTO creneaux (intitule, date_creation, ancien_id_element) "
                  "SELECT 'Doublon', 'x', ancien_id_element FROM creneaux "
                  "WHERE ancien_id_element IS NOT NULL LIMIT 1")


def test_tournois_et_programme_intacts(base):
    _, c, _ = base
    gardees = ("tournois", "programme", "programme_jeux", "programme_publics",
               "types_programme", "publics_programme", "lieux_creneaux")

    def contenu():
        return {t: sorted(tuple(r) for r in c.execute(f"SELECT * FROM {t}")) for t in gardees}

    def definitions():
        return {t: c.execute("SELECT sql FROM sqlite_master WHERE name = ?", (t,)).fetchone()[0]
                for t in gardees}

    avant, defs_avant = contenu(), definitions()
    migration_creneaux.migrer_vers_creneaux(c)
    assert contenu() == avant
    assert definitions() == defs_avant


def test_compteur_autoincrement_reporte(base):
    """Un identifiant d'inscription supprimé n'est pas redonné après migration."""
    _, c, ids = base
    c.execute("DELETE FROM inscriptions WHERE code_desinscription = ?", (ids["code_seul"],))
    c.commit()
    (plus_haut,) = c.execute("SELECT seq FROM sqlite_sequence WHERE name = 'inscriptions'"
                             ).fetchone()
    migration_creneaux.migrer_vers_creneaux(c)
    (seq,) = c.execute("SELECT seq FROM sqlite_sequence WHERE name = 'inscriptions'").fetchone()
    assert seq == plus_haut
    cur = c.execute("INSERT INTO inscriptions (id_creneau, pseudo, code_desinscription, "
                    "date_inscription) SELECT id_creneau, 'x', 'y', 'z' FROM creneaux LIMIT 1")
    assert cur.lastrowid == plus_haut + 1


# ===========================================================================
# Données personnelles : aucune copie des pseudos ne survit (octets)
# ===========================================================================
def _octets(chemin: Path) -> bytes:
    wal = chemin.with_name(chemin.name + "-wal")
    return chemin.read_bytes() + (wal.read_bytes() if wal.exists() else b"")


def test_les_pseudos_ne_survivent_pas_dans_les_octets(base):
    """
    Après migration, chaque pseudo n'existe qu'UNE fois dans le fichier (la
    nouvelle `inscriptions`) : l'ancienne table n'en garde aucune copie. Puis
    la désinscription et la suppression du créneau l'effacent pour de bon :
    les deux promesses de wiki/Rgpd.md tiennent. Aucun VACUUM n'est fait :
    `secure_delete` et le checkpoint du WAL suffisent.
    """
    chemin, c, ids = base
    c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    assert _octets(chemin).count(PSEUDO_SEUL.encode()) >= 1

    migration_creneaux.migrer_vers_creneaux(c)
    octets = _octets(chemin)
    for pseudo in (PSEUDO_SEUL, EQUIPE, MEMBRE):
        assert octets.count(pseudo.encode()) == 1, pseudo

    # Désinscription (sous secure_delete, comme le promet wiki/Rgpd.md).
    c.execute("PRAGMA secure_delete = ON")
    c.execute("DELETE FROM inscriptions WHERE code_desinscription = ?", (ids["code_seul"],))
    # Suppression du créneau de l'équipe : la cascade emporte l'inscription.
    c.execute("DELETE FROM creneaux WHERE ancien_id_tournoi = ?", (ids["t_termine"],))
    c.commit()
    c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    octets = _octets(chemin)
    for pseudo in (PSEUDO_SEUL, EQUIPE, MEMBRE):
        assert pseudo.encode() not in octets, pseudo


# ===========================================================================
# Idempotence et tout-ou-rien
# ===========================================================================
def test_second_appel_sans_effet(base):
    _, c, _ = base
    assert migration_creneaux.migrer_vers_creneaux(c)["faite"] is True
    empreinte = _empreinte(c)
    resume = migration_creneaux.migrer_vers_creneaux(c)
    assert resume["faite"] is False and resume["creneaux_tournois"] == 0
    assert _empreinte(c) == empreinte


def test_base_vide_migree_puis_sans_effet(tmp_path):
    c = creer_base_d_avant(tmp_path / "vide.db")
    resume = migration_creneaux.migrer_vers_creneaux(c)
    assert resume["faite"] is True and resume["creneaux_tournois"] == 0
    assert "creneaux" in _tables(c)
    assert migration_creneaux.migrer_vers_creneaux(c)["faite"] is False
    c.close()


def test_refuse_une_transaction_deja_ouverte(base):
    _, c, _ = base
    c.execute("UPDATE tournois SET nom = nom")  # ouvre une transaction implicite
    assert c.in_transaction
    with pytest.raises(migration_creneaux.MigrationCreneauxErreur):
        migration_creneaux.migrer_vers_creneaux(c)
    c.rollback()
    assert migration_creneaux.migration_a_faire(c)


def test_erreur_au_milieu_laisse_la_base_identique(base, monkeypatch):
    """Panne APRÈS la recopie et la suppression des anciennes tables."""
    chemin, c, _ = base
    avant = _empreinte(c)
    original = migration_creneaux._recreer_inscriptions_et_rencontres

    def en_panne(conn, resume):
        original(conn, resume)
        raise RuntimeError("panne provoquée")

    monkeypatch.setattr(migration_creneaux, "_recreer_inscriptions_et_rencontres", en_panne)
    with pytest.raises(RuntimeError, match="panne provoquée"):
        migration_creneaux.migrer_vers_creneaux(c)
    assert _empreinte(c) == avant
    assert c.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert not c.in_transaction
    # Vu d'une autre connexion aussi : rien n'a été écrit.
    autre = _ouvrir(chemin)
    try:
        assert _empreinte(autre) == avant
        assert migration_creneaux.migration_a_faire(autre)
    finally:
        autre.close()

    # Une fois la panne levée, la migration passe.
    monkeypatch.setattr(migration_creneaux, "_recreer_inscriptions_et_rencontres", original)
    assert migration_creneaux.migrer_vers_creneaux(c)["faite"] is True


def test_reference_cassee_annule_tout(base):
    """
    Un élément dont le type n'existe plus (base passée un jour sans
    `foreign_keys`) : `foreign_key_check` le voit dans `creneaux`, tout est
    annulé. L'anomalie est fabriquée à la main, aucun service ne la produit.
    """
    _, c, ids = base
    c.execute("PRAGMA foreign_keys = OFF")
    c.execute("UPDATE programme SET id_type = 9999 WHERE id_element = ?", (ids["e_annule"],))
    c.commit()
    c.execute("PRAGMA foreign_keys = ON")
    avant = _empreinte(c)
    with pytest.raises(migration_creneaux.MigrationCreneauxErreur, match="creneaux"):
        migration_creneaux.migrer_vers_creneaux(c)
    assert _empreinte(c) == avant
    assert c.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_participant_disparu_remis_a_vide(base):
    """
    Une rencontre qui pointe une inscription disparue (base passée sans
    `foreign_keys`) : la migration fait ce que la clé promettait, ON DELETE
    SET NULL, au lieu de bloquer. Anomalie fabriquée à la main.
    """
    _, c, ids = base
    c.execute("PRAGMA foreign_keys = OFF")
    id_r = c.execute("SELECT id_rencontre FROM rencontres WHERE participant_b IS NOT NULL "
                     "LIMIT 1").fetchone()[0]
    c.execute("UPDATE rencontres SET participant_b = 9999 WHERE id_rencontre = ?", (id_r,))
    c.commit()
    c.execute("PRAGMA foreign_keys = ON")
    assert migration_creneaux.migrer_vers_creneaux(c)["faite"] is True
    assert c.execute("SELECT participant_b FROM rencontres WHERE id_rencontre = ?",
                     (id_r,)).fetchone()[0] is None
    assert c.execute("PRAGMA foreign_key_check").fetchall() == []
