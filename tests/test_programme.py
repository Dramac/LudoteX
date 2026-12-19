"""
Tests du module « Programme du week-end » — jalon 1 (docs/conception-programme.md) :
schéma, migrations, seed des types, CRUD (types + éléments), machine à états,
`duree_depuis_fin` et la fusion `imminents`.

Aucune route, aucun gabarit à ce stade : uniquement `app/tournoi/models.py`,
`app/tournoi/db.py` et `app/tournoi/programme.py`.
"""

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from app.tournoi import creneaux
from app.tournoi import db as tournoi_db
from app.tournoi import models, programme
from app.tournoi import services as tournoi_services


# Retrouver un élément PAR LE SERVICE (série créneaux, lot 2) plutôt que par
# une requête sur une table : les éléments vivent dans `creneaux`, et le test
# n'a pas à le savoir.
def _ids_elements(conn) -> list[int]:
    """Identifiants des éléments, brouillons et annulés compris."""
    return [e["id_element"] for e in programme.lister_elements(conn, inclure_brouillons=True)]


def _id_par_intitule(conn, intitule: str) -> int:
    return next(e["id_element"] for e in programme.lister_elements(conn, inclure_brouillons=True)
                if e["intitule"] == intitule)


# ===========================================================================
# Schéma + migrations + seed (base réelle temporaire, comme test_rangement.py)
# ===========================================================================
@pytest.fixture
def db_path(tmp_path, monkeypatch):
    """Chemin de base temporaire, isolé de la vraie base (monkeypatch TOURNOI_DATABASE_PATH)."""
    chemin = tmp_path / "test-tournoi.db"
    monkeypatch.setattr(tournoi_db, "get_database_path", lambda: chemin)
    return chemin


def test_tables_programme_creees_sur_base_neuve(db_path):
    tournoi_db.init_db()
    conn = tournoi_db.get_connection()
    try:
        tables = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert {"types_programme", "creneaux", "creneaux_jeux", "creneaux_publics"} <= tables
        # Une base NEUVE ne crée plus les anciennes tables (série créneaux).
        assert not tables & {"tournois", "programme", "programme_jeux", "programme_publics"}
    finally:
        conn.close()


def test_seed_types_programme(db_path):
    tournoi_db.init_db()
    conn = tournoi_db.get_connection()
    try:
        lignes = conn.execute(
            "SELECT nom, icone, actif, ordre FROM types_programme ORDER BY ordre"
        ).fetchall()
        noms = [r["nom"] for r in lignes]
        assert noms == [
            "Animation", "Atelier", "Initiation", "Temps fort", "Intervention partenaire",
        ]
        assert all(r["actif"] == 1 for r in lignes)
        assert all(r["icone"] for r in lignes)  # une icône par défaut pour chacun
        assert [r["ordre"] for r in lignes] == [0, 1, 2, 3, 4]
    finally:
        conn.close()


def test_migrations_et_seed_idempotents(db_path):
    tournoi_db.init_db()
    tournoi_db.init_db()  # second passage volontaire : sans effet
    conn = tournoi_db.get_connection()
    try:
        (nb,) = conn.execute("SELECT COUNT(*) FROM types_programme").fetchone()
        assert nb == 5
        # Les tables des créneaux ne sont pas perturbées par le second passage.
        colonnes = [r[1] for r in conn.execute("PRAGMA table_info(creneaux)")]
        assert "nb_rondes" in colonnes
    finally:
        conn.close()


def test_seed_ne_ressuscite_pas_un_type_supprime(db_path):
    tournoi_db.init_db()
    conn = tournoi_db.get_connection()
    try:
        types = programme.lister_types(conn, actifs_seulement=False)
        premier = types[0]["id_type"]
        assert programme.supprimer_type(conn, premier) is True
        tournoi_db.init_db(conn)  # ré-appel : ne doit pas recréer l'entrée supprimée
        (nb,) = conn.execute("SELECT COUNT(*) FROM types_programme").fetchone()
        assert nb == 4
    finally:
        conn.close()


# ===========================================================================
# Base en mémoire pour les tests de logique (patron test_tournoi.py::conn)
# ===========================================================================
@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    for p in models.PRAGMAS:
        c.execute(p)
    for s in models.SCHEMA_STATEMENTS:
        c.executescript(s)
    yield c
    c.close()


def _iso(minutes_depuis_maintenant: float) -> str:
    """Horodatage UTC ISO à `minutes_depuis_maintenant` minutes de maintenant."""
    dt = datetime.now(timezone.utc) + timedelta(minutes=minutes_depuis_maintenant)
    return dt.isoformat(timespec="seconds")


# ===========================================================================
# CRUD des types
# ===========================================================================
def test_creer_type_ajoute_en_fin_de_liste(conn):
    id1 = programme.creer_type(conn, "Atelier", icone="🛠️")
    id2 = programme.creer_type(conn, "Temps fort")
    types = programme.lister_types(conn, actifs_seulement=False)
    assert [t["id_type"] for t in types] == [id1, id2]
    assert types[0]["icone"] == "🛠️"
    assert types[1]["icone"] is None


def test_creer_type_nom_vide_ne_cree_rien(conn):
    assert programme.creer_type(conn, "   ") is None
    assert programme.lister_types(conn, actifs_seulement=False) == []


def test_renommer_type_propage_et_met_a_jour_icone(conn):
    id1 = programme.creer_type(conn, "Atelier")
    assert programme.renommer_type(conn, id1, "Grand atelier", icone="🎨") is True
    t = programme.get_type(conn, id1)
    assert t["nom"] == "Grand atelier"
    assert t["icone"] == "🎨"


def test_renommer_type_nom_vide_refuse(conn):
    id1 = programme.creer_type(conn, "Atelier")
    assert programme.renommer_type(conn, id1, "   ") is False
    assert programme.get_type(conn, id1)["nom"] == "Atelier"


def test_archiver_reactiver_type(conn):
    id1 = programme.creer_type(conn, "Atelier")
    programme.archiver_type(conn, id1)
    assert programme.lister_types(conn, actifs_seulement=True) == []
    assert len(programme.lister_types(conn, actifs_seulement=False)) == 1
    programme.reactiver_type(conn, id1)
    assert len(programme.lister_types(conn, actifs_seulement=True)) == 1


def test_supprimer_type_refuse_si_rattache(conn):
    id_type = programme.creer_type(conn, "Atelier")
    programme.creer_element(conn, "Atelier peinture", id_type=id_type)
    assert programme.supprimer_type(conn, id_type) is False
    assert programme.get_type(conn, id_type) is not None


def test_supprimer_type_ok_si_libre(conn):
    id_type = programme.creer_type(conn, "Atelier")
    assert programme.supprimer_type(conn, id_type) is True
    assert programme.get_type(conn, id_type) is None


def test_archiver_ou_supprimer_type_ninflue_pas_sur_un_element_existant(conn):
    id_type = programme.creer_type(conn, "Atelier")
    id_element = programme.creer_element(conn, "Atelier peinture", id_type=id_type)
    programme.archiver_type(conn, id_type)
    # L'élément garde son type et reste consultable.
    e = programme.get_element(conn, id_element)
    assert e["id_type"] == id_type
    assert e["intitule"] == "Atelier peinture"


def test_reordonner_types(conn):
    id1 = programme.creer_type(conn, "A")
    id2 = programme.creer_type(conn, "B")
    id3 = programme.creer_type(conn, "C")
    programme.reordonner_types(conn, id2, "haut")
    ordre = [t["id_type"] for t in programme.lister_types(conn, actifs_seulement=False)]
    assert ordre == [id2, id1, id3]
    # Sans effet en tête de liste.
    programme.reordonner_types(conn, id2, "haut")
    ordre = [t["id_type"] for t in programme.lister_types(conn, actifs_seulement=False)]
    assert ordre == [id2, id1, id3]
    # Sans effet pour un id inconnu.
    programme.reordonner_types(conn, 9999, "bas")


# ===========================================================================
# CRUD des éléments + machine à états
# ===========================================================================
def test_creer_et_get_element(conn):
    id_element = programme.creer_element(
        conn, "Loto des familles", description="Un loto convivial",
        date_heure=_iso(60), duree_min=45, lieu="Table 1", jauge=20,
    )
    e = programme.get_element(conn, id_element)
    assert e["intitule"] == "Loto des familles"
    assert e["description"] == "Un loto convivial"
    assert e["duree_min"] == 45
    assert e["etat"] == "brouillon"
    assert e["jauge"] == 20


def test_modifier_element(conn):
    id_element = programme.creer_element(conn, "Loto")
    programme.modifier_element(conn, id_element, intitule="Grand loto", jauge=30)
    e = programme.get_element(conn, id_element)
    assert e["intitule"] == "Grand loto"
    assert e["jauge"] == 30


def test_modifier_element_ignore_colonnes_inconnues(conn):
    id_element = programme.creer_element(conn, "Loto")
    programme.modifier_element(conn, id_element, colonne_inexistante="x")  # ne doit pas planter
    assert programme.get_element(conn, id_element)["intitule"] == "Loto"


def test_supprimer_element(conn):
    id_element = programme.creer_element(conn, "Loto")
    programme.supprimer_element(conn, id_element)
    assert programme.get_element(conn, id_element) is None


def test_machine_a_etats_programme(conn):
    id_element = programme.creer_element(conn, "Loto")
    # brouillon -> annule refusé, brouillon -> publie OK.
    assert programme.changer_etat(conn, id_element, "annule") is False
    assert programme.changer_etat(conn, id_element, "publie") is True
    assert programme.get_element(conn, id_element)["etat"] == "publie"
    # publie -> annule OK, annule -> publie OK (réinstauration).
    assert programme.changer_etat(conn, id_element, "annule") is True
    assert programme.changer_etat(conn, id_element, "publie") is True
    # publie -> brouillon OK.
    assert programme.changer_etat(conn, id_element, "brouillon") is True
    # État inconnu refusé.
    assert programme.changer_etat(conn, id_element, "n_importe_quoi") is False
    # Élément absent refusé.
    assert programme.changer_etat(conn, 9999, "publie") is False


def test_lister_elements_filtre_jour_type_brouillons(conn):
    id_type = programme.creer_type(conn, "Atelier")
    autre_type = programme.creer_type(conn, "Animation")
    jour = datetime.now(timezone.utc).date()
    demain = jour + timedelta(days=1)

    id_a = programme.creer_element(conn, "A", id_type=id_type,
                                    date_heure=f"{jour.isoformat()}T10:00:00+00:00")
    id_b = programme.creer_element(conn, "B", id_type=autre_type,
                                    date_heure=f"{jour.isoformat()}T11:00:00+00:00")
    id_c = programme.creer_element(conn, "C", id_type=id_type,
                                    date_heure=f"{demain.isoformat()}T10:00:00+00:00")
    for i in (id_a, id_b, id_c):
        programme.changer_etat(conn, i, "publie")

    # Filtre par jour.
    du_jour = [e["id_element"] for e in programme.lister_elements(conn, jour=jour)]
    assert set(du_jour) == {id_a, id_b}

    # Filtre par type.
    du_type = [e["id_element"] for e in programme.lister_elements(conn, id_type=id_type)]
    assert set(du_type) == {id_a, id_c}

    # Brouillons masqués par défaut.
    id_brouillon = programme.creer_element(conn, "D")
    visibles = [e["id_element"] for e in programme.lister_elements(conn)]
    assert id_brouillon not in visibles
    avec_brouillons = [e["id_element"] for e in programme.lister_elements(conn, inclure_brouillons=True)]
    assert id_brouillon in avec_brouillons


def test_dupliquer_element(conn):
    id_type = programme.creer_type(conn, "Atelier")
    familles = programme.creer_entree(conn, "publics", "Familles")
    ados = programme.creer_entree(conn, "publics", "Ados")
    id_element = programme.creer_element(
        conn, "Loto", description="desc", id_type=id_type,
        date_heure=_iso(60), duree_min=30, lieu="Table 2",
        publics=[familles, ados], jauge=10,
    )
    programme.changer_etat(conn, id_element, "publie")
    nouvel_horaire = _iso(24 * 60)
    id_copie = programme.dupliquer_element(conn, id_element, nouvel_horaire)
    copie = programme.get_element(conn, id_copie)
    assert copie["intitule"] == "Loto"
    assert copie["id_type"] == id_type
    assert copie["duree_min"] == 30
    assert copie["etat"] == "brouillon"  # repart propre
    assert copie["date_heure"] == nouvel_horaire
    assert {p["id_public"] for p in programme.publics_element(conn, id_copie)} == {familles, ados}


def test_dupliquer_element_source_introuvable(conn):
    assert programme.dupliquer_element(conn, 9999) is None


# ===========================================================================
# duree_depuis_fin
# ===========================================================================
def test_duree_depuis_fin_cas_normal():
    debut = "2026-08-01T10:00:00+00:00"
    fin = "2026-08-01T10:45:00+00:00"
    assert programme.duree_depuis_fin(debut, fin) == 45


def test_duree_depuis_fin_fin_avant_debut():
    debut = "2026-08-01T10:00:00+00:00"
    fin = "2026-08-01T09:00:00+00:00"
    assert programme.duree_depuis_fin(debut, fin) is None


def test_duree_depuis_fin_fin_egale_debut():
    debut = "2026-08-01T10:00:00+00:00"
    assert programme.duree_depuis_fin(debut, debut) is None


def test_duree_depuis_fin_bornes_absentes():
    assert programme.duree_depuis_fin(None, "2026-08-01T10:00:00+00:00") is None
    assert programme.duree_depuis_fin("2026-08-01T10:00:00+00:00", None) is None
    assert programme.duree_depuis_fin(None, None) is None


def test_duree_depuis_fin_format_invalide():
    assert programme.duree_depuis_fin("pas une date", "2026-08-01T10:00:00+00:00") is None


# ===========================================================================
# ical_element
# ===========================================================================
def test_ical_element(conn):
    id_element = programme.creer_element(
        conn, "Loto", description="Un loto", date_heure=_iso(60),
        duree_min=45, lieu="Table 3",
    )
    ics = programme.ical_element(conn, id_element)
    assert ics is not None
    assert "SUMMARY:Loto" in ics
    assert "LOCATION:Table 3" in ics


def test_ical_element_sans_date(conn):
    id_element = programme.creer_element(conn, "Loto")
    assert programme.ical_element(conn, id_element) is None


def test_ical_element_introuvable(conn):
    assert programme.ical_element(conn, 9999) is None


# ===========================================================================
# Fusion imminents()
# ===========================================================================
def test_imminents_ordre_chronologique_et_melange_des_sources(conn):
    id_type = programme.creer_type(conn, "Atelier")
    id_prog = programme.creer_element(conn, "Atelier peinture", id_type=id_type,
                                       date_heure=_iso(10))
    programme.changer_etat(conn, id_prog, "publie")

    id_tournoi = tournoi_services.creer_tournoi(conn, "Tournoi Catan", date_heure=_iso(30))
    tournoi_services.changer_etat(conn, id_tournoi, "inscriptions")

    resultat = programme.imminents(conn, 60)
    assert [e["source"] for e in resultat] == ["programme", "tournoi"]
    assert resultat[0]["intitule"] == "Atelier peinture"
    assert resultat[1]["intitule"] == "Tournoi Catan"
    assert resultat[0]["minutes_avant"] <= resultat[1]["minutes_avant"]
    assert resultat[0]["icone"] is None or isinstance(resultat[0]["icone"], str)
    assert resultat[1]["icone"] is None  # pas de champ icône pour un tournoi


def test_imminents_respecte_la_fenetre(conn):
    id_dans_fenetre = programme.creer_element(conn, "Proche", date_heure=_iso(30))
    id_hors_fenetre = programme.creer_element(conn, "Loin", date_heure=_iso(180))
    programme.changer_etat(conn, id_dans_fenetre, "publie")
    programme.changer_etat(conn, id_hors_fenetre, "publie")

    resultat = programme.imminents(conn, 60)
    assert [e["id"] for e in resultat] == [id_dans_fenetre]


def test_imminents_brouillons_exclus(conn):
    programme.creer_element(conn, "Brouillon", date_heure=_iso(10))  # jamais publié
    assert programme.imminents(conn, 60) == []


def test_imminents_annules_exclus_par_defaut_et_inclus_sur_demande(conn):
    id_element = programme.creer_element(conn, "Atelier", date_heure=_iso(10))
    programme.changer_etat(conn, id_element, "publie")
    programme.changer_etat(conn, id_element, "annule")

    assert programme.imminents(conn, 60) == []
    resultat = programme.imminents(conn, 60, inclure_annules=True)
    assert len(resultat) == 1
    assert resultat[0]["etat"] == "annule"


def test_imminents_liste_vide_quand_il_ny_a_rien(conn):
    assert programme.imminents(conn, 60) == []


# ===========================================================================
# fin_iso (jalon 2 : préremplissage du champ « heure de fin » à l'édition)
# ===========================================================================
def test_fin_iso_cas_normal():
    debut = "2026-08-01T10:00:00+00:00"
    assert programme.fin_iso(debut, 45) == "2026-08-01T10:45:00+00:00"


def test_fin_iso_sans_duree():
    assert programme.fin_iso("2026-08-01T10:00:00+00:00", None) is None
    assert programme.fin_iso("2026-08-01T10:00:00+00:00", 0) is None


def test_fin_iso_sans_debut():
    assert programme.fin_iso(None, 45) is None


def test_fin_iso_format_invalide():
    assert programme.fin_iso("pas une date", 45) is None


# ===========================================================================
# grille() — grand horaire publique (jalon 2, patron tournoi.services.planning)
# ===========================================================================
def test_grille_ne_montre_que_les_elements_publies(conn):
    jour = datetime.now(timezone.utc).date()
    id_brouillon = programme.creer_element(conn, "Brouillon", date_heure=f"{jour.isoformat()}T10:00:00+00:00")
    id_publie = programme.creer_element(conn, "Publié", date_heure=f"{jour.isoformat()}T11:00:00+00:00")
    id_annule = programme.creer_element(conn, "Annulé", date_heure=f"{jour.isoformat()}T12:00:00+00:00")
    programme.changer_etat(conn, id_publie, "publie")
    programme.changer_etat(conn, id_annule, "publie")
    programme.changer_etat(conn, id_annule, "annule")

    resultat = programme.grille(conn, [jour])
    assert len(resultat) == 1
    noms = [b["intitule"] for b in resultat[0]["blocs"]]
    assert noms == ["Publié"]


def test_grille_filtre_par_type(conn):
    jour = datetime.now(timezone.utc).date()
    id_type = programme.creer_type(conn, "Atelier")
    autre_type = programme.creer_type(conn, "Animation")
    id_a = programme.creer_element(conn, "A", id_type=id_type,
                                    date_heure=f"{jour.isoformat()}T10:00:00+00:00")
    id_b = programme.creer_element(conn, "B", id_type=autre_type,
                                    date_heure=f"{jour.isoformat()}T11:00:00+00:00")
    programme.changer_etat(conn, id_a, "publie")
    programme.changer_etat(conn, id_b, "publie")

    resultat = programme.grille(conn, [jour], id_type=id_type)
    noms = [b["intitule"] for b in resultat[0]["blocs"]]
    assert noms == ["A"]


def test_grille_jour_vide():
    conn_ = sqlite3.connect(":memory:")
    conn_.row_factory = sqlite3.Row
    for p in models.PRAGMAS:
        conn_.execute(p)
    for s in models.SCHEMA_STATEMENTS:
        conn_.executescript(s)
    jour = datetime.now(timezone.utc).date()
    resultat = programme.grille(conn_, [jour])
    conn_.close()
    assert resultat[0]["vide"] is True
    assert resultat[0]["blocs"] == []


# ===========================================================================
# Routes — TestClient avec les DEUX bases temporaires (patron test_tournoi.py)
# ===========================================================================
@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "pret.db"))
    monkeypatch.setenv("TOURNOI_DATABASE_PATH", str(tmp_path / "tournoi.db"))
    monkeypatch.setenv("PLANNING_DATABASE_PATH", str(tmp_path / "planning.db"))
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")

    from app import db
    from app.planning import db as pdb
    from app.tournoi import db as tdb

    monkeypatch.setattr(db, "get_database_path", lambda: tmp_path / "pret.db")
    monkeypatch.setattr(tdb, "get_database_path", lambda: tmp_path / "tournoi.db")
    monkeypatch.setattr(pdb, "get_database_path", lambda: tmp_path / "planning.db")
    db.init_db()
    tdb.init_db()
    pdb.init_db()

    from fastapi.testclient import TestClient
    from app.main import app

    return TestClient(app)


def _connecter_admin(client):
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})


def _dans_un_mois() -> str:
    """Un jour d'événement à venir ('AAAA-MM-JJ'), qui ne passera jamais."""
    from app.services import FUSEAU_LOCAL
    return (datetime.now(FUSEAU_LOCAL) + timedelta(days=30)).date().isoformat()


def _regler_date_evenement(client, iso_jour="2026-08-01"):
    """Règle `evenement_date` (base de PRÊT) — ouvre une session admin (au besoin)
    pour poser le réglage ; la session admin reste ouverte ensuite (sans effet
    sur les assertions de ces tests, qui ne portent pas sur le statut visiteur)."""
    _connecter_admin(client)
    client.post("/admin/evenement", data={"date_evenement": iso_jour})


def test_gestion_bloque_sans_jeton(client, monkeypatch):
    monkeypatch.setenv("PRET_TOKEN", "jeton-programme-secret")
    assert client.get("/programme/gestion").status_code == 403
    assert client.get("/programme/nouveau").status_code == 403
    assert client.post("/programme/nouveau", data={"intitule": "X"}).status_code == 403


def test_creation_edition_publication_et_liste(client):
    r = client.post("/programme/nouveau", data={
        "intitule": "Atelier peinture",
        "date_heure": "2026-08-01T10:00",
        "heure_fin": "2026-08-01T11:00",
        "lieu": "Table 1",
    }, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/programme/gestion"

    gestion = client.get("/programme/gestion")
    assert gestion.status_code == 200
    assert "Atelier peinture" in gestion.text
    assert "brouillon" in gestion.text

    from app.tournoi import db as tdb
    conn = tdb.get_connection()
    try:
        id_element = _id_par_intitule(conn, "Atelier peinture")
        # La durée est bien déduite du début/fin saisis (1h -> 60 min).
        duree = programme.get_element(conn, id_element)["duree_min"]
    finally:
        conn.close()
    assert duree == 60

    # Édition.
    r = client.post(f"/programme/{id_element}/editer", data={
        "intitule": "Grand atelier peinture",
        "date_heure": "2026-08-01T10:00",
        "heure_fin": "2026-08-01T12:00",
        "lieu": "Table 1",
    }, follow_redirects=False)
    assert r.status_code == 303
    assert "Grand atelier peinture" in client.get("/programme/gestion").text

    # Publication.
    r = client.post(f"/programme/{id_element}/etat", data={"etat": "publie"}, follow_redirects=False)
    assert r.status_code == 303
    assert "publie" in client.get("/programme/gestion").text.lower()


def test_creation_intitule_vide_refusee(client):
    r = client.post("/programme/nouveau", data={"intitule": "   "})
    assert r.status_code == 400
    assert "obligatoire" in r.text.lower()


def test_dupliquer_cree_un_brouillon_sans_date_et_ouvre_edition(client):
    r = client.post("/programme/nouveau", data={
        "intitule": "Loto", "date_heure": "2026-08-01T10:00", "heure_fin": "2026-08-01T11:00",
    }, follow_redirects=False)
    from app.tournoi import db as tdb
    conn = tdb.get_connection()
    try:
        id_element = _ids_elements(conn)[0]
    finally:
        conn.close()

    r = client.post(f"/programme/{id_element}/dupliquer", follow_redirects=False)
    assert r.status_code == 303
    nouvel_id = r.headers["location"].split("/")[2]
    assert r.headers["location"] == f"/programme/{nouvel_id}/editer"

    conn = tdb.get_connection()
    try:
        copie = programme.get_element(conn, nouvel_id)
    finally:
        conn.close()
    assert copie["intitule"] == "Loto"
    assert copie["date_heure"] is None
    assert copie["etat"] == "brouillon"


def test_suppression_double_confirmation(client):
    r = client.post("/programme/nouveau", data={"intitule": "À supprimer"}, follow_redirects=False)
    from app.tournoi import db as tdb
    conn = tdb.get_connection()
    try:
        id_element = _ids_elements(conn)[0]
    finally:
        conn.close()

    page = client.get(f"/programme/{id_element}/supprimer")
    assert page.status_code == 200 and "irréversible" in page.text.lower()

    # Sans la case cochée : rien n'est supprimé, on revient sur la confirmation.
    r = client.post(f"/programme/{id_element}/supprimer", data={}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/programme/{id_element}/supprimer"

    r = client.post(f"/programme/{id_element}/supprimer", data={"confirmation": "oui"},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/programme/gestion"
    assert "À supprimer" not in client.get("/programme/gestion").text


def test_aide_programme(client):
    r = client.get("/programme/aide")
    assert r.status_code == 200 and "Aide" in r.text
    assert 'href="/programme/aide"' in client.get("/aide").text


# ===========================================================================
# Admin — CRUD des types (garde, création, archivage, refus de suppression)
# ===========================================================================
def test_programme_types_redirige_sans_session_admin(client):
    r = client.get("/admin/programme-types", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin"


def test_programme_types_crud(client):
    _connecter_admin(client)
    r = client.post("/admin/programme-types", data={"nom": "Blind-test", "icone": "🎵"},
                    follow_redirects=False)
    assert r.status_code == 303
    page = client.get("/admin/programme-types")
    assert "Blind-test" in page.text

    from app.tournoi import db as tdb, programme as prog
    conn = tdb.get_connection()
    try:
        id_type = [t for t in prog.lister_types(conn, actifs_seulement=False)
                   if t["nom"] == "Blind-test"][0]["id_type"]
    finally:
        conn.close()

    # Archivage puis réactivation.
    client.post(f"/admin/programme-types/{id_type}/archiver")
    assert "Archivé" in client.get("/admin/programme-types").text
    client.post(f"/admin/programme-types/{id_type}/reactiver")

    # Suppression refusée si rattaché.
    client.post("/programme/nouveau", data={"intitule": "Session", "id_type": str(id_type)})
    r = client.post(f"/admin/programme-types/{id_type}/supprimer",
                    data={"confirmation": "oui"}, follow_redirects=False)
    assert "refusée" in r.headers["location"].lower() or "refus" in r.headers["location"].lower()
    assert client.get("/admin/programme-types").text.count("Blind-test") >= 1

    # Un type libre, lui, se supprime.
    client.post("/admin/programme-types", data={"nom": "Libre"})
    conn = tdb.get_connection()
    try:
        id_libre = [t for t in prog.lister_types(conn, actifs_seulement=False)
                    if t["nom"] == "Libre"][0]["id_type"]
    finally:
        conn.close()
    client.post(f"/admin/programme-types/{id_libre}/supprimer", data={"confirmation": "oui"})
    assert "Libre" not in client.get("/admin/programme-types").text


def test_programme_types_nom_vide_ne_cree_rien(client):
    _connecter_admin(client)
    r = client.post("/admin/programme-types", data={"nom": "   "}, follow_redirects=False)
    assert "manquant" in r.headers["location"].lower()


# ===========================================================================
# /programme — page publique (grille, filtres, puces, module désactivé)
# ===========================================================================
def test_programme_page_sans_date_evenement(client):
    r = client.get("/programme")
    assert r.status_code == 200
    assert "aucune date" in r.text.lower()


def test_programme_page_affiche_seulement_les_publies(client):
    _regler_date_evenement(client, "2026-08-01")
    client.post("/programme/nouveau", data={
        "intitule": "Brouillon invisible", "date_heure": "2026-08-01T10:00",
    })
    r = client.post("/programme/nouveau", data={
        "intitule": "Loto public", "date_heure": "2026-08-01T14:00",
    }, follow_redirects=False)
    from app.tournoi import db as tdb
    conn = tdb.get_connection()
    try:
        id_element = _id_par_intitule(conn, "Loto public")
    finally:
        conn.close()
    client.post(f"/programme/{id_element}/etat", data={"etat": "publie"})

    page = client.get("/programme")
    assert "Loto public" in page.text
    assert "Brouillon invisible" not in page.text


def test_programme_page_filtre_jour_et_puces(client):
    _regler_date_evenement(client, "2026-08-01")
    r = client.post("/programme/nouveau", data={
        "intitule": "Jour 1", "date_heure": "2026-08-01T10:00",
    }, follow_redirects=False)
    from app.tournoi import db as tdb
    conn = tdb.get_connection()
    try:
        id_j1 = _id_par_intitule(conn, "Jour 1")
    finally:
        conn.close()
    client.post(f"/programme/{id_j1}/etat", data={"etat": "publie"})

    r = client.post("/programme/nouveau", data={
        "intitule": "Jour 2", "date_heure": "2026-08-02T10:00",
    }, follow_redirects=False)
    conn = tdb.get_connection()
    try:
        id_j2 = _id_par_intitule(conn, "Jour 2")
    finally:
        conn.close()
    client.post(f"/programme/{id_j2}/etat", data={"etat": "publie"})

    page = client.get("/programme?jour=2026-08-01")
    assert "Jour 1" in page.text and "Jour 2" not in page.text
    assert "Retirer ce filtre" in page.text  # puce affichée

    page = client.get("/programme?jour=2026-08-02")
    assert "Jour 2" in page.text and "Jour 1" not in page.text


def test_module_programme_desactive(client):
    from app.db import get_connection as get_pret_connection
    from app.modules import ecrire_etat_module

    conn = get_pret_connection()
    try:
        ecrire_etat_module(conn, "programme", "desactive")
    finally:
        conn.close()

    r = client.get("/programme")
    assert r.status_code == 404
    assert "indisponible" in r.text.lower()
    assert 'href="/programme"' not in client.get("/catalogue").text


# ===========================================================================
# .ics — contenu, 404 sans date, aucune donnée personnelle
# ===========================================================================
def test_ics_programme(client):
    r = client.post("/programme/nouveau", data={
        "intitule": "Loto", "description": "Un loto convivial",
        "date_heure": "2026-08-01T10:00", "heure_fin": "2026-08-01T10:45",
        "lieu": "Table 3",
    }, follow_redirects=False)
    from app.tournoi import db as tdb
    conn = tdb.get_connection()
    try:
        id_element = _ids_elements(conn)[0]
    finally:
        conn.close()

    r = client.get(f"/programme/{id_element}/agenda.ics")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/calendar")
    assert "SUMMARY:Loto" in r.text
    assert "LOCATION:Table 3" in r.text
    # Aucune donnée personnelle : ni participant, ni organisateur, ni contact.
    assert "ATTENDEE" not in r.text and "ORGANIZER" not in r.text


def test_ics_programme_sans_date_404(client):
    client.post("/programme/nouveau", data={"intitule": "Sans date"})
    from app.tournoi import db as tdb
    conn = tdb.get_connection()
    try:
        id_element = _ids_elements(conn)[0]
    finally:
        conn.close()
    assert client.get(f"/programme/{id_element}/agenda.ics").status_code == 404


def test_ics_programme_introuvable_404(client):
    assert client.get("/programme/9999/agenda.ics").status_code == 404


# ===========================================================================
# Jalon 3 — page d'accueil : « ce qui commence » et frise, deux sources
# ===========================================================================
def _dans_minutes_local(minutes: int) -> str:
    """Saisie `datetime-local` (heure locale) dans N minutes."""
    from app.services import FUSEAU_LOCAL
    return (datetime.now(FUSEAU_LOCAL) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M")


def _desactiver_module(nom: str) -> None:
    """Désactive un module (même écriture que l'écran /admin/fonctionnalites)."""
    from app import db, modules
    conn = db.get_connection()
    try:
        modules.ecrire_etat_module(conn, nom, "desactive")
    finally:
        conn.close()


def _tournoi_publie(client, nom: str, quand: str) -> str:
    r = client.post("/tournoi/nouveau", data={"jeu": nom, "date_heure": quand},
                    follow_redirects=False)
    tid = r.headers["location"].split("/")[2]
    client.post(f"/tournoi/{tid}/etat", data={"etat": "inscriptions"})
    return tid


def _element_publie(client, intitule: str, quand: str, **extra) -> int:
    from app.tournoi import db as tdb
    data = {"intitule": intitule, "date_heure": quand}
    data.update(extra)
    client.post("/programme/nouveau", data=data, follow_redirects=False)
    conn = tdb.get_connection()
    try:
        id_element = _id_par_intitule(conn, intitule)
    finally:
        conn.close()
    client.post(f"/programme/{id_element}/etat", data={"etat": "publie"})
    return id_element


def test_accueil_ce_qui_commence_fusionne_les_deux_sources(client):
    # Le bloc « Ça commence bientôt » mélange tournois et animations, triés
    # par heure : le visiteur n'a pas à savoir de quelle rubrique il s'agit.
    _tournoi_publie(client, "Tournoi de 40 min", _dans_minutes_local(40))
    _element_publie(client, "Initiation dans 10 min", _dans_minutes_local(10),
                    lieu="Espace famille")

    page = client.get("/").text
    assert "Ça commence bientôt" in page
    assert "Initiation dans 10 min" in page and "Tournoi de 40 min" in page
    # Ordre chronologique, toutes sources confondues.
    assert page.index("Initiation dans 10 min") < page.index("Tournoi de 40 min")
    # Révision du 09/08/2026 : un élément de programme a désormais sa propre
    # page publique, comme un tournoi — le bloc y renvoie.
    assert 'href="/programme/' in page


def test_accueil_frise_fusionnee(client):
    # Date relative (lot accueil-2) : l'accueil ne montre plus la frise
    # d'un événement passé.
    jour = _dans_un_mois()
    # La frise deux jours porte les deux sources, avec des couloirs calculés
    # sur l'ensemble (deux créneaux simultanés ne se superposent pas).
    _regler_date_evenement(client, jour)
    _tournoi_publie(client, "Tournoi du samedi", f"{jour}T14:00")
    _element_publie(client, "Atelier du samedi", f"{jour}T14:00", heure_fin=f"{jour}T15:00")

    page = client.get("/").text
    assert "Programme du week-end" in page
    assert "Tournoi du samedi" in page and "Atelier du samedi" in page
    assert "planning-bloc--programme" in page      # teinte propre aux animations
    # Deux blocs simultanés -> deux couloirs, donc deux colonnes distinctes.
    assert "grid-column: 2" in page and "grid-column: 3" in page


def test_accueil_module_programme_desactive(client):
    # Le contenu d'un module masqué ne doit pas apparaître, et la
    # page ne doit pas casser pour autant.
    _tournoi_publie(client, "Tournoi visible", _dans_minutes_local(20))
    _element_publie(client, "Animation masquée", _dans_minutes_local(10))

    _desactiver_module("programme")

    r = client.get("/")
    assert r.status_code == 200
    assert "Animation masquée" not in r.text
    assert "Tournoi visible" in r.text
    assert 'href="/programme"' not in r.text


def test_accueil_module_tournois_desactive_garde_le_programme(client):
    # Non-régression symétrique : chaque source disparaît sans emporter l'autre.
    _tournoi_publie(client, "Tournoi masqué", _dans_minutes_local(20))
    _element_publie(client, "Animation visible", _dans_minutes_local(10))

    _desactiver_module("tournois")

    r = client.get("/")
    assert r.status_code == 200
    assert "Tournoi masqué" not in r.text
    assert "Animation visible" in r.text


def test_accueil_sans_rien_a_annoncer(client):
    # Rien de prévu : ni bloc « ça commence bientôt », ni frise.
    page = client.get("/").text
    assert "Ça commence bientôt" not in page
    assert "Programme du week-end" not in page


# ===========================================================================
# Révision du 09/08/2026 — page publique de détail (/programme/{id})
# ===========================================================================
def _id_type(nom: str) -> int:
    """Id d'un type de programme amorcé au seed, par son nom."""
    from app.tournoi import db as tdb

    conn = tdb.get_connection()
    try:
        return conn.execute(
            "SELECT id_type FROM types_programme WHERE nom = ?", (nom,)
        ).fetchone()[0]
    finally:
        conn.close()


def _id_public(nom):
    from app.tournoi import db as tdb
    conn = tdb.get_connection()
    try:
        return conn.execute(
            "SELECT id_public FROM publics_programme WHERE nom = ?", (nom,)
        ).fetchone()[0]
    finally:
        conn.close()


def test_detail_element_publie(client):
    id_type = _id_type("Atelier")
    r = client.post("/programme/nouveau", data={
        "intitule": "Peinture de figurines", "description": "Un atelier calme.",
        "id_type": str(id_type), "date_heure": "2026-08-01T10:00",
        "heure_fin": "2026-08-01T11:00", "lieu": "Table 3",
        "publics": [str(_id_public("Enfants 8 ans et plus")), str(_id_public("Familles"))],
        "jauge": "6",
    }, follow_redirects=False)
    from app.tournoi import db as tdb
    conn = tdb.get_connection()
    try:
        id_element = _id_par_intitule(conn, "Peinture de figurines")
    finally:
        conn.close()
    client.post(f"/programme/{id_element}/etat", data={"etat": "publie"})

    r = client.get(f"/programme/{id_element}")
    assert r.status_code == 200
    page = r.text
    assert "Peinture de figurines" in page
    assert "Atelier" in page  # type
    assert "Table 3" in page
    assert "Enfants 8 ans et plus, Familles" in page
    assert "6" in page and "place" in page  # jauge indicative
    assert "Un atelier calme." in page
    assert f'href="/programme/{id_element}/agenda.ics"' in page
    # Aucune donnée personnelle sur cette page publique.
    assert "ATTENDEE" not in page and "ORGANIZER" not in page and "@" not in page


def test_detail_element_sans_date_pas_de_bouton_agenda(client):
    client.post("/programme/nouveau", data={"intitule": "Sans horaire"})
    from app.tournoi import db as tdb
    conn = tdb.get_connection()
    try:
        id_element = _id_par_intitule(conn, "Sans horaire")
    finally:
        conn.close()
    client.post(f"/programme/{id_element}/etat", data={"etat": "publie"})

    r = client.get(f"/programme/{id_element}")
    assert r.status_code == 200
    assert "agenda.ics" not in r.text


def test_detail_brouillon_404(client):
    client.post("/programme/nouveau", data={"intitule": "Encore un brouillon"})
    from app.tournoi import db as tdb
    conn = tdb.get_connection()
    try:
        id_element = _id_par_intitule(conn, "Encore un brouillon")
    finally:
        conn.close()
    # Jamais public, quand bien même l'identifiant existe : même sort qu'un id inconnu.
    r = client.get(f"/programme/{id_element}")
    assert r.status_code == 404
    assert "introuvable" in r.text.lower()


def test_detail_id_inconnu_404(client):
    r = client.get("/programme/999999")
    assert r.status_code == 404
    assert "introuvable" in r.text.lower()


def test_detail_annule_affiche_un_bandeau(client):
    id_element = _element_publie(client, "Loto du samedi", "2026-08-01T14:00")
    client.post(f"/programme/{id_element}/etat", data={"etat": "annule"})

    r = client.get(f"/programme/{id_element}")
    assert r.status_code == 200
    assert "Annulé" in r.text
    # Toujours accessible, pas un cul-de-sac : quelqu'un qui a le lien apprend
    # l'annulation au lieu de tomber sur une page « introuvable ».
    assert "Loto du samedi" in r.text


def test_grille_publique_pointe_vers_le_detail_et_pas_dagenda(client):
    id_element = _element_publie(client, "Quiz musical", "2026-08-01T16:00",
                                 heure_fin="2026-08-01T17:00")
    _regler_date_evenement(client, "2026-08-01")

    page = client.get("/programme").text
    assert f'href="/programme/{id_element}"' in page
    # Le piège du lot : le lien .ics a quitté la grille (aurait imbriqué un
    # <a> dans un <a> une fois le bloc lui-même cliquable).
    assert "agenda.ics" not in page


def test_accueil_frise_pointe_vers_le_detail(client):
    # Date relative (lot accueil-2) : l'accueil ne montre plus la frise
    # d'un événement passé.
    jour = _dans_un_mois()
    id_element = _element_publie(client, "Atelier du dimanche", f"{jour}T14:00",
                                 heure_fin=f"{jour}T15:00")
    _regler_date_evenement(client, jour)

    page = client.get("/").text
    assert f'href="/programme/{id_element}"' in page


def test_module_desactive_bloque_aussi_la_page_de_detail(client):
    id_element = _element_publie(client, "Cache-cache", _dans_minutes_local(30))
    _desactiver_module("programme")

    r = client.get(f"/programme/{id_element}")
    assert r.status_code == 404
    assert "indisponible" in r.text.lower()


def test_gestion_propose_un_lien_vers_la_page_publique(client):
    id_element = _element_publie(client, "Belote", "2026-08-01T09:00")
    page = client.get("/programme/gestion").text
    assert f'href="/programme/{id_element}"' in page


# ===========================================================================
# Liste de gestion — filtres type / lieu / état, publication groupée
# ===========================================================================
def test_lister_elements_filtre_lieu_insensible_a_la_casse_et_etat(conn):
    a = programme.creer_element(conn, "A", lieu="Salle du fond")
    b = programme.creer_element(conn, "B", lieu="  salle du FOND ")
    programme.creer_element(conn, "C", lieu="Table 1")
    programme.changer_etat(conn, b, "publie")
    par_lieu = programme.lister_elements(conn, inclure_brouillons=True, lieu="salle du fond")
    assert {e["id_element"] for e in par_lieu} == {a, b}
    publies = programme.lister_elements(conn, inclure_brouillons=True, etat="publie")
    assert [e["id_element"] for e in publies] == [b]


def test_lieux_distincts_regroupe_les_graphies(conn):
    programme.creer_element(conn, "A", lieu="Salle du fond")
    programme.creer_element(conn, "B", lieu="salle du fond")
    programme.creer_element(conn, "C", lieu="Bar")
    programme.creer_element(conn, "D")
    assert programme.lieux_distincts(conn) == ["Bar", "Salle du fond"]


def test_changer_etat_en_lot_ne_touche_jamais_aux_annules(conn):
    brouillon = programme.creer_element(conn, "Brouillon")
    annule = programme.creer_element(conn, "Annulé")
    programme.changer_etat(conn, annule, "publie")
    programme.changer_etat(conn, annule, "annule")
    deja = programme.creer_element(conn, "Déjà publié")
    programme.changer_etat(conn, deja, "publie")

    changes = programme.changer_etat_en_lot(conn, [brouillon, annule, deja, 9999], "publie")
    assert [e["id_element"] for e in changes] == [brouillon]
    assert programme.get_element(conn, brouillon)["etat"] == "publie"
    assert programme.get_element(conn, annule)["etat"] == "annule"

    changes = programme.changer_etat_en_lot(conn, [brouillon, annule, deja], "brouillon")
    assert {e["id_element"] for e in changes} == {brouillon, deja}
    assert programme.get_element(conn, annule)["etat"] == "annule"


def test_changer_etat_en_lot_etat_non_groupable(conn):
    e = programme.creer_element(conn, "X")
    programme.changer_etat(conn, e, "publie")
    assert programme.changer_etat_en_lot(conn, [e], "annule") == []
    assert programme.get_element(conn, e)["etat"] == "publie"


def test_changer_etat_en_lot_tout_ou_rien(conn, monkeypatch):
    """Une erreur au milieu du lot défait les changements déjà faits."""
    ids = [programme.creer_element(conn, f"E{i}") for i in range(3)]
    vrai_execute = conn.execute
    appels = {"n": 0}

    class ConnPiegee:
        in_transaction = property(lambda self: conn.in_transaction)

        def execute(self, sql, *args):
            if sql.startswith("UPDATE"):
                appels["n"] += 1
                if appels["n"] == 2:
                    raise sqlite3.OperationalError("database is locked")
            return vrai_execute(sql, *args)

        def commit(self):
            conn.commit()

        def rollback(self):
            conn.rollback()

    with pytest.raises(sqlite3.OperationalError):
        programme.changer_etat_en_lot(ConnPiegee(), ids, "publie")
    assert all(programme.get_element(conn, i)["etat"] == "brouillon" for i in ids)


def _creer_par_route(client, intitule, **champs):
    client.post("/programme/nouveau", data={"intitule": intitule, **champs})
    from app.tournoi import db as tdb
    c = tdb.get_connection()
    try:
        return _id_par_intitule(c, intitule)
    finally:
        c.close()


def _etat(id_element):
    from app.tournoi import db as tdb
    c = tdb.get_connection()
    try:
        return programme.get_element(c, id_element)["etat"]
    finally:
        c.close()


def test_gestion_filtre_par_lieu_et_etat(client):
    _creer_par_route(client, "Atelier bois", lieu="Salle du fond")
    b = _creer_par_route(client, "Initiation go", lieu="Bar")
    client.post(f"/programme/{b}/etat", data={"etat": "publie"})

    r = client.get("/programme/gestion", params={"lieu": "salle du fond"})
    assert "Atelier bois" in r.text and "Initiation go" not in r.text
    assert "1 élément affiché sur 2" in r.text

    r = client.get("/programme/gestion", params={"etat": "publie"})
    assert "Initiation go" in r.text and "Atelier bois" not in r.text

    r = client.get("/programme/gestion", params={"lieu": "Nulle part"})
    assert "Aucun élément ne correspond à ces filtres." in r.text


def test_gestion_filtre_par_type(client):
    from app.tournoi import db as tdb
    c = tdb.get_connection()
    try:
        id_type = programme.creer_type(c, "Tournoi", "🏆")
    finally:
        c.close()
    _creer_par_route(client, "Tournoi Azul", id_type=str(id_type))
    _creer_par_route(client, "Atelier bois")
    r = client.get("/programme/gestion", params={"type": str(id_type)})
    assert "Tournoi Azul" in r.text and "Atelier bois" not in r.text


def test_tout_publier_sur_liste_filtree_avec_confirmation(client, monkeypatch):
    lignes = []
    from app import journal
    monkeypatch.setattr(journal, "journaliser", lambda *a, **k: lignes.append((a[2], k.get("ref"))))

    a = _creer_par_route(client, "Atelier A", lieu="Bar")
    b = _creer_par_route(client, "Atelier B", lieu="Bar")
    autre = _creer_par_route(client, "Ailleurs", lieu="Table 1")
    annule = _creer_par_route(client, "Annulé", lieu="Bar")
    client.post(f"/programme/{annule}/etat", data={"etat": "publie"})
    client.post(f"/programme/{annule}/etat", data={"etat": "annule"})
    lignes.clear()

    gestion = client.get("/programme/gestion", params={"lieu": "Bar"})
    assert "Tout publier (2)" in gestion.text

    # La confirmation ne change rien et ne liste que les brouillons filtrés.
    conf = client.get("/programme/gestion/en-lot", params={"vers": "publie", "lieu": "Bar"})
    assert conf.status_code == 200
    assert "Atelier A" in conf.text and "Atelier B" in conf.text
    assert "Ailleurs" not in conf.text and "Annulé</li>" not in conf.text
    assert _etat(a) == "brouillon"

    r = client.post("/programme/gestion/en-lot", data={
        "vers": "publie", "ids": [str(a), str(b)], "retour": "lieu=Bar",
    }, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/programme/gestion?lieu=Bar&fait=publie&nb=2"
    assert (_etat(a), _etat(b), _etat(autre), _etat(annule)) == ("publie", "publie", "brouillon", "annule")
    # Une ligne de journal par élément, avec l'action déjà connue.
    assert sorted(lignes) == sorted([("programme_etat_change", str(a)), ("programme_etat_change", str(b))])
    assert "2 éléments publiés." in client.get(r.headers["location"]).text

    # Et le bouton inverse.
    r = client.post("/programme/gestion/en-lot", data={
        "vers": "brouillon", "ids": [str(a), str(b), str(annule)], "retour": "lieu=Bar",
    })
    assert (_etat(a), _etat(b), _etat(annule)) == ("brouillon", "brouillon", "annule")


def test_en_lot_sans_element_concerne_ou_cible_invalide_revient_a_la_liste(client):
    _creer_par_route(client, "Brouillon seul")
    r = client.get("/programme/gestion/en-lot", params={"vers": "brouillon"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/programme/gestion"
    r = client.get("/programme/gestion/en-lot", params={"vers": "annule"}, follow_redirects=False)
    assert r.status_code == 303


def test_en_lot_base_occupee_donne_un_message_et_reessayer(client, monkeypatch):
    a = _creer_par_route(client, "Atelier A")

    def occupee(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(programme, "changer_etat_en_lot", occupee)
    r = client.post("/programme/gestion/en-lot", data={"vers": "publie", "ids": [str(a)]})
    assert r.status_code == 503
    assert "La base était occupée" in r.text and "Réessayer" in r.text
    assert _etat(a) == "brouillon"


def test_en_lot_exige_le_jeton(client, monkeypatch):
    monkeypatch.setenv("PRET_TOKEN", "jeton-programme-secret")
    assert client.get("/programme/gestion/en-lot?vers=publie").status_code == 403
    assert client.post("/programme/gestion/en-lot", data={"vers": "publie"}).status_code == 403


def test_actions_de_ligne_conservent_les_filtres(client):
    a = _creer_par_route(client, "Atelier A", lieu="Bar")
    r = client.post(f"/programme/{a}/etat", data={"etat": "publie", "retour": "lieu=Bar&etat=brouillon"},
                    follow_redirects=False)
    assert r.headers["location"] == "/programme/gestion?lieu=Bar&etat=brouillon"

    r = client.post(f"/programme/{a}/editer", data={"intitule": "Atelier A2", "retour": "lieu=Bar"},
                    follow_redirects=False)
    assert r.headers["location"] == "/programme/gestion?lieu=Bar"

    edition = client.get(f"/programme/{a}/editer", params={"retour": "lieu=Bar"})
    assert 'name="retour" value="lieu=Bar"' in edition.text

    r = client.post(f"/programme/{a}/supprimer", data={"confirmation": "oui", "retour": "lieu=Bar"},
                    follow_redirects=False)
    assert r.headers["location"] == "/programme/gestion?lieu=Bar"


def test_retour_ne_peut_pas_detourner_la_redirection(client):
    a = _creer_par_route(client, "Atelier A")
    r = client.post(f"/programme/{a}/etat", data={
        "etat": "publie", "retour": "next=https://exemple.invalid&etat=nimporte",
    }, follow_redirects=False)
    assert r.headers["location"] == "/programme/gestion"


# ===========================================================================
# Publics visés — liste administrable, cases à cocher, filtres
# ===========================================================================
PUBLICS_PAR_DEFAUT = [
    "Enfants moins de 8 ans", "Enfants 8 ans et plus", "Ados", "Adultes",
    "Familles", "Joueurs confirmés",
]


def test_seed_publics_programme(db_path):
    tournoi_db.init_db()
    tournoi_db.init_db()  # idempotent
    conn = tournoi_db.get_connection()
    try:
        noms = [p["nom"] for p in programme.lister_publics(conn)]
    finally:
        conn.close()
    assert noms == PUBLICS_PAR_DEFAUT


def _base_d_avant_les_publics(saisies: list[str | None]) -> list[int]:
    """
    Une base d'AVANT la liste des publics (et d'avant les créneaux) : anciens
    schémas, sans `programme_publics` ni liste des publics, `public_vise`
    rempli. Construite par SQL, sans `init_db` (série créneaux : `init_db`
    migre ; le premier démarrage reprend le texte libre AVANT la migration,
    qui recopie ensuite les publics dans les créneaux). Renvoie les anciens
    identifiants des éléments.
    """
    conn = tournoi_db.get_connection()
    try:
        for schema in (models.SCHEMA_TOURNOIS, models.SCHEMA_INSCRIPTIONS,
                       models.SCHEMA_RENCONTRES, models.SCHEMA_TYPES_PROGRAMME,
                       models.SCHEMA_PROGRAMME):
            conn.executescript(schema)
        ids = []
        for i, valeur in enumerate(saisies):
            cur = conn.execute(
                "INSERT INTO programme (intitule, public_vise, etat, date_creation)"
                " VALUES (?, ?, 'brouillon', '2026-08-01T00:00:00+00:00')",
                (f"E{i}", valeur),
            )
            ids.append(cur.lastrowid)
        conn.commit()
    finally:
        conn.close()
    return ids


def _nouvel_id(conn, ancien: int) -> int:
    """Le créneau issu de l'ancien élément `ancien` (après migration)."""
    return creneaux.depuis_ancien_element(conn, ancien)


def test_reprise_du_texte_libre(db_path):
    ids = _base_d_avant_les_publics(
        ["tout public", "  familles ", "8 ans et +", "8 ANS et +", None, "   "]
    )
    tournoi_db.init_db()
    conn = tournoi_db.get_connection()
    try:
        ids = [_nouvel_id(conn, i) for i in ids]
        noms = lambda i: [p["nom"] for p in programme.publics_element(conn, i)]  # noqa: E731
        assert noms(ids[0]) == PUBLICS_PAR_DEFAUT  # « tout public » : tout coché
        assert noms(ids[1]) == ["Familles"]
        assert noms(ids[2]) == noms(ids[3]) == ["8 ans et +"]  # une seule entrée créée
        assert noms(ids[4]) == noms(ids[5]) == []
        assert [p["nom"] for p in programme.lister_publics(conn)] == PUBLICS_PAR_DEFAUT + ["8 ans et +"]
        # L'ancienne colonne n'est pas vidée : un retour de version la retrouve
        # dans l'ancienne table, gardée et plus lue.
        (texte,) = conn.execute(
            "SELECT public_vise FROM programme WHERE intitule = 'E1'").fetchone()
        assert texte == "  familles "
    finally:
        conn.close()


def test_reprise_ne_se_rejoue_pas(db_path):
    ids = _base_d_avant_les_publics(["Familles"])
    tournoi_db.init_db()
    conn = tournoi_db.get_connection()
    try:
        ids = [_nouvel_id(conn, i) for i in ids]
        programme.definir_publics(conn, ids[0], [])  # le bureau décoche
    finally:
        conn.close()
    tournoi_db.init_db()
    conn = tournoi_db.get_connection()
    try:
        assert programme.publics_element(conn, ids[0]) == []
    finally:
        conn.close()


def test_supprimer_element_supprime_ses_liens(conn):
    pu = programme.creer_entree(conn, "publics", "Ados")
    e = programme.creer_element(conn, "X", publics=[pu])
    assert programme.supprimer_entree(conn, "publics", pu) is False  # rattaché
    programme.supprimer_element(conn, e)
    assert programme.publics_par_element(conn) == {}
    assert programme.supprimer_entree(conn, "publics", pu) is True


def test_definir_publics_ignore_les_inconnus_et_garde_les_archives(conn):
    a = programme.creer_entree(conn, "publics", "Ados")
    b = programme.creer_entree(conn, "publics", "Adultes")
    e = programme.creer_element(conn, "X", publics=[a, b, 999])
    programme.archiver_entree(conn, "publics", b)
    assert [p["id_public"] for p in programme.publics_element(conn, e)] == [a, b]
    programme.definir_publics(conn, e, [b])
    assert [p["nom"] for p in programme.publics_element(conn, e)] == ["Adultes"]


def test_lister_publics_ordre_et_usage(conn):
    a = programme.creer_entree(conn, "publics", "Ados")
    b = programme.creer_entree(conn, "publics", "Adultes")
    programme.creer_element(conn, "X", publics=[b])
    programme.reordonner_liste(conn, "publics", b, "haut")
    publics = programme.lister_publics(conn)
    assert [p["id_public"] for p in publics] == [b, a]
    assert [p["usage_count"] for p in publics] == [1, 0]


def test_grille_et_liste_filtrent_par_public(conn):
    jour = datetime.now(timezone.utc).date()
    ados = programme.creer_entree(conn, "publics", "Ados")
    familles = programme.creer_entree(conn, "publics", "Familles")
    a = programme.creer_element(conn, "A", publics=[ados, familles],
                                date_heure=f"{jour.isoformat()}T10:00:00+00:00")
    b = programme.creer_element(conn, "B", publics=[familles],
                                date_heure=f"{jour.isoformat()}T11:00:00+00:00")
    programme.changer_etat(conn, a, "publie")
    programme.changer_etat(conn, b, "publie")

    blocs = programme.grille(conn, [jour], id_public=ados)[0]["blocs"]
    assert [x["intitule"] for x in blocs] == ["A"]
    assert blocs[0]["publics"] == "Ados, Familles"
    assert {e["intitule"] for e in programme.lister_elements(conn, id_public=familles)} == {"A", "B"}


def test_saisie_des_publics_par_cases(client):
    ados, familles = _id_public("Ados"), _id_public("Familles")
    formulaire = client.get("/programme/nouveau").text
    assert 'name="publics"' in formulaire and "Enfants moins de 8 ans" in formulaire

    client.post("/programme/nouveau", data={"intitule": "Atelier", "publics": [str(ados), str(familles)]})
    from app.tournoi import db as tdb
    conn = tdb.get_connection()
    try:
        id_e = _id_par_intitule(conn, "Atelier")
    finally:
        conn.close()
    edition = client.get(f"/programme/{id_e}/editer").text
    assert f'value="{ados}" checked' in edition

    client.post(f"/programme/{id_e}/editer", data={"intitule": "Atelier", "publics": [str(familles)]})
    conn = tdb.get_connection()
    try:
        assert [p["nom"] for p in programme.publics_element(conn, id_e)] == ["Familles"]
    finally:
        conn.close()

    # Filtre de la liste de gestion.
    r = client.get("/programme/gestion", params={"public": str(ados)})
    assert "Aucun élément ne correspond" in r.text
    r = client.get("/programme/gestion", params={"public": str(familles)})
    assert "Atelier" in r.text


def test_filtre_public_sur_la_page_publique(client):
    _regler_date_evenement(client, "2026-08-01")
    ados, familles = _id_public("Ados"), _id_public("Familles")
    for intitule, publics, heure in (("Pour ados", [ados], "10:00"), ("Pour familles", [familles], "11:00")):
        client.post("/programme/nouveau", data={
            "intitule": intitule, "publics": [str(p) for p in publics],
            "date_heure": f"2026-08-01T{heure}", "heure_fin": f"2026-08-01T{heure[:2]}:45",
        })
    from app.tournoi import db as tdb
    conn = tdb.get_connection()
    try:
        for id_e in _ids_elements(conn):
            programme.changer_etat(conn, id_e, "publie")
    finally:
        conn.close()

    page = client.get("/programme").text
    assert 'name="public"' in page and "Pour ados" in page and "Pour familles" in page
    page = client.get("/programme", params={"public": str(ados)}).text
    assert "Pour ados" in page and "Pour familles" not in page
    assert 'class="chip-filtre"' in page and "Ados" in page


def test_admin_publics_exige_le_mot_de_passe_et_gere_la_liste(client):
    r = client.get("/admin/programme-publics", follow_redirects=False)
    assert r.status_code in (302, 303)
    _connecter_admin(client)
    page = client.get("/admin/programme-publics").text
    from app.admin_menu import ENTREES
    assert ENTREES["publics"].libelle in page and "Enfants 8 ans et plus" in page
    assert 'name="icone"' not in page  # pas d'icône pour un public
    r = client.post("/admin/programme-publics", data={"nom": "Débutants"}, follow_redirects=False)
    assert "Public%20ajout" in r.headers["location"]
    assert "Débutants" in client.get("/admin/programme-publics").text
    # Les types gardent leur écran, icône comprise.
    assert 'name="icone"' in client.get("/admin/programme-types").text


# ===========================================================================
# Jeux liés — références vers la base de PRÊT, sans clé étrangère
# ===========================================================================
def test_lier_delier_jeu_et_duplication(conn):
    e = programme.creer_element(conn, "Initiation ambiance")
    assert programme.lier_jeu(conn, e, "DIXIT") is True
    assert programme.lier_jeu(conn, e, "DIXIT") is False  # déjà lié
    assert programme.lier_jeu(conn, e, "  ") is False
    assert programme.lier_jeu(conn, 9999, "DIXIT") is False
    programme.lier_jeu(conn, e, "CODENAMES")
    assert programme.jeux_element(conn, e) == ["DIXIT", "CODENAMES"]

    copie = programme.dupliquer_element(conn, e)
    assert programme.jeux_element(conn, copie) == ["DIXIT", "CODENAMES"]

    assert programme.delier_jeu(conn, e, "DIXIT") is True
    assert programme.delier_jeu(conn, e, "DIXIT") is False
    programme.supprimer_element(conn, e)
    assert programme.jeux_par_element(conn) == {copie: ["DIXIT", "CODENAMES"]}


def _creer_jeu_catalogue(nom):
    from app import db, services
    c = db.get_connection()
    try:
        return services.creer_jeu(c, nom)["reference_titre"]
    finally:
        c.close()


def test_lier_des_jeux_par_la_recherche_et_fiche_publique(client, monkeypatch):
    lignes = []
    from app import journal
    monkeypatch.setattr(journal, "journaliser", lambda *a, **k: lignes.append((a[2], k.get("objet"))))
    azul = _creer_jeu_catalogue("Azul")
    pavillon = _creer_jeu_catalogue("Azul Pavillon d'été")
    _creer_jeu_catalogue("Dixit")
    e = _creer_par_route(client, "Initiation Azul")
    client.post(f"/programme/{e}/etat", data={"etat": "publie"})

    page = client.get(f"/programme/{e}/jeux", params={"q": "azul"}).text
    assert "Azul Pavillon" in page and "Dixit" not in page
    assert "Aucun jeu lié" in page

    r = client.post(f"/programme/{e}/jeux/lier",
                    data={"reference_titre": azul, "q": "azul"}, follow_redirects=False)
    assert r.status_code == 303 and "q=azul" in r.headers["location"]
    page = client.get(r.headers["location"]).text
    assert "« Azul » lié." in page
    client.post(f"/programme/{e}/jeux/lier", data={"reference_titre": pavillon})
    assert ("programme_modifie", "Initiation Azul : jeu lié, Azul") in lignes

    fiche = client.get(f"/programme/{e}").text
    assert 'href="/catalogue?q=Azul"' in fiche
    assert "Jeux" in fiche and "Azul Pavillon" in fiche

    # Une référence inventée n'est jamais liée.
    r = client.post(f"/programme/{e}/jeux/lier", data={"reference_titre": "INEXISTANT"})
    assert "plus au catalogue" in r.text
    from app.tournoi import db as tdb
    c = tdb.get_connection()
    try:
        assert programme.jeux_element(c, e) == [azul, pavillon]
    finally:
        c.close()


def test_jeu_disparu_masque_en_public_et_signale_en_gestion(client):
    dixit = _creer_jeu_catalogue("Dixit")
    e = _creer_par_route(client, "Soirée ambiance")
    client.post(f"/programme/{e}/etat", data={"etat": "publie"})
    client.post(f"/programme/{e}/jeux/lier", data={"reference_titre": dixit})
    from app.tournoi import db as tdb
    c = tdb.get_connection()
    try:
        programme.lier_jeu(c, e, "JEU-SUPPRIME")  # titre disparu du catalogue
    finally:
        c.close()

    fiche = client.get(f"/programme/{e}")
    assert fiche.status_code == 200
    assert "Dixit" in fiche.text and "JEU-SUPPRIME" not in fiche.text
    assert "<dt>Jeu</dt>" in fiche.text  # un seul jeu visible : singulier

    gestion = client.get("/programme/gestion").text
    assert "1 jeu introuvable" in gestion

    page = client.get(f"/programme/{e}/jeux").text
    assert "Jeu introuvable" in page
    client.post(f"/programme/{e}/jeux/delier", data={"reference_titre": "JEU-SUPPRIME"})
    assert "jeu introuvable" not in client.get("/programme/gestion").text


def test_jeux_lies_exigent_le_jeton(client, monkeypatch):
    e = _creer_par_route(client, "X")
    monkeypatch.setenv("PRET_TOKEN", "jeton-programme-secret")
    assert client.get(f"/programme/{e}/jeux").status_code == 403
    assert client.post(f"/programme/{e}/jeux/lier", data={"reference_titre": "A"}).status_code == 403
    assert client.post(f"/programme/{e}/jeux/delier", data={"reference_titre": "A"}).status_code == 403


def test_formulaire_d_edition_mene_aux_jeux_lies(client):
    e = _creer_par_route(client, "X")
    page = client.get(f"/programme/{e}/editer", params={"retour": "lieu=Bar"}).text
    assert f'/programme/{e}/jeux?retour=lieu%3DBar' in page
    assert "Jeux liés : aucun" in page
