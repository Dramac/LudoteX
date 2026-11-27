"""
RENDEZ-VOUS HORS ÉVÉNEMENT (série soirees, lot 1).

Lieux, rendez-vous réguliers, rendez-vous créés trois mois à l'avance et
retouchés un à un, page publique et `.ics`, garde unique, retour après
connexion. Ce fichier vérifie :

1. le modèle : tables créées par `init_db`, idempotent ; clé `(régulier,
   date prévue)` unique ;
2. le générateur : chaque cas limite du prompt, un par test ;
3. les retouches : déplacer sans réapparition, règle modifiée qui ne touche
   ni le passé ni les retouchées, annuler, rétablir, ponctuel, supprimer ;
4. la page publique et les `.ics` ;
5. la garde : chaque route d'écriture refusée sans session admin, retour
   après connexion vers un chemin local seulement ;
6. le journal (jamais un nom de lieu ni un motif), la formation, la clôture.

Lieux FICTIFS seulement : « Le Bar du Coin », « La Médiathèque ».
"""

from __future__ import annotations

import re
import time
from datetime import date, datetime, timedelta

import pytest
from fastapi.routing import APIRoute

from app import rendez_vous, services

MOT_DE_PASSE = "mot-de-passe-de-test-rdv"
# Des valeurs reconnaissables, qu'on cherche ensuite dans le journal.
LIEU_TEMOIN = "Le Bar du Coin Zorbaq"
MOTIF_TEMOIN = "Fermeture exceptionnelle Quixotl"


# ---------------------------------------------------------------------------
# Fixtures — la base est redirigée AVANT toute connexion (incident du lot
# comptoir-11 § 8 : un test avait écrit dans data/pret-jeux.db).
# ---------------------------------------------------------------------------
@pytest.fixture
def bases(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", MOT_DE_PASSE)
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("TOURNOI_DATABASE_PATH", str(tmp_path / "tournoi.db"))
    monkeypatch.setenv("PLANNING_DATABASE_PATH", str(tmp_path / "planning.db"))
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
    conn.close()
    return tmp_path


@pytest.fixture
def conn(bases):
    from app import db
    c = db.get_connection()
    yield c
    c.close()


def _client():
    from fastapi.testclient import TestClient

    from app.main import app
    return TestClient(app)


@pytest.fixture
def admin(bases):
    c = _client()
    r = c.post("/admin/login", data={"mot_de_passe": MOT_DE_PASSE}, follow_redirects=False)
    assert r.status_code == 303
    return c


def _activer_module(etat="tous"):
    from app import db
    from app.modules import ecrire_etat_module
    c = db.get_connection()
    try:
        ecrire_etat_module(c, "rendez_vous", etat)
    finally:
        c.close()


def _lieu(conn, nom="Le Bar du Coin", **kw) -> int:
    return rendez_vous.creer_lieu(conn, nom, kw.get("adresse"), kw.get("id_emplacement"))


def _regulier(conn, id_lieu, *, jour, regle="chaque_semaine", jour_semaine=1, rang=None,
              debut="20:00", fin="23:00", annonce=True, nom="Soirées au Bar du Coin",
              type_="soiree"):
    saisie = {"nom": nom, "id_lieu": str(id_lieu), "type": type_, "heure_debut": debut,
              "heure_fin": fin, "regle": regle, "jour_semaine": str(jour_semaine),
              "rang": "" if rang is None else str(rang),
              "annonce_publique": "1" if annonce else ""}
    return rendez_vous.creer_regulier(conn, saisie, jour=jour)


def _dates(conn, id_regulier=None):
    sql = "SELECT date FROM rendez_vous"
    params = ()
    if id_regulier is not None:
        sql += " WHERE id_regulier = ?"
        params = (id_regulier,)
    return sorted(l[0] for l in conn.execute(sql, params).fetchall())


def _saisie_rdv(rdv, **changes):
    base = {c: rdv[c] for c in ("date", "heure_debut", "heure_fin", "id_lieu", "type",
                                "intitule")}
    base["id_lieu"] = str(base["id_lieu"])
    base["annonce_publique"] = "1" if rdv["annonce_publique"] else ""
    base.update(changes)
    return base


# Un mardi d'hiver fixe : les tests ne dépendent pas du jour où ils tournent.
LUNDI = date(2026, 11, 30)


# ---------------------------------------------------------------------------
# 1. Modèle
# ---------------------------------------------------------------------------
def test_init_db_cree_les_trois_tables_et_reste_idempotent(conn):
    from app import db
    tables = {l[0] for l in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"lieux_rendez_vous", "rendez_vous_reguliers", "rendez_vous"} <= tables
    lieu = _lieu(conn)
    _regulier(conn, lieu, jour=LUNDI)
    avant = _dates(conn)
    db.init_db(conn)          # le redémarrage d'update.sh
    db.init_db(conn)
    assert _dates(conn) == avant


def test_la_cle_regulier_date_prevue_est_unique(conn):
    import sqlite3
    lieu = _lieu(conn)
    ident, _ = _regulier(conn, lieu, jour=LUNDI)
    (d,) = conn.execute("SELECT date_prevue FROM rendez_vous LIMIT 1").fetchone()
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO rendez_vous (date, heure_debut, heure_fin, id_lieu, type, "
                     "id_regulier, date_prevue) VALUES ('2027-01-01', '20:00', '23:00', ?, "
                     "'soiree', ?, ?)", (lieu, ident, d))
    conn.rollback()


def test_aucune_colonne_ne_designe_une_personne(conn):
    for table in ("lieux_rendez_vous", "rendez_vous_reguliers", "rendez_vous"):
        colonnes = {l[1] for l in conn.execute(f"PRAGMA table_info({table})")}
        assert not colonnes & {"benevole", "auteur", "appareil", "personne", "contact",
                               "email", "telephone", "remarque"}, table


# ---------------------------------------------------------------------------
# 2. Générateur — un cas limite par test
# ---------------------------------------------------------------------------
def test_chaque_mardi_sur_trois_mois_a_partir_d_aujourd_hui(conn):
    lieu = _lieu(conn)
    ident, crees = _regulier(conn, lieu, jour=LUNDI, jour_semaine=1)
    dates = _dates(conn, ident)
    assert dates[0] == "2026-12-01" and dates[-1] <= "2027-02-28"
    assert all(date.fromisoformat(d).weekday() == 1 for d in dates)
    assert crees == len(dates) == 13


def test_cinquieme_jeudi_n_existe_pas_seul_dernier_est_propose(conn):
    lieu = _lieu(conn)
    with pytest.raises(rendez_vous.SaisieRefusee) as refus:
        _regulier(conn, lieu, jour=LUNDI, regle="nieme_du_mois", jour_semaine=3, rang=5)
    assert "rang" in refus.value.erreurs
    assert 5 not in rendez_vous.RANGS and rendez_vous.RANG_DERNIER in rendez_vous.RANGS


def test_un_mois_a_quatre_ou_cinq_jeudis(conn):
    # Décembre 2026 a 5 jeudis (3, 10, 17, 24, 31), février 2027 en a 4.
    regle = {"regle": "chaque_semaine", "jour_semaine": 3}
    assert len(rendez_vous.dates_proposees(regle, date(2026, 12, 1), date(2026, 12, 31))) == 5
    assert len(rendez_vous.dates_proposees(regle, date(2027, 2, 1), date(2027, 2, 28))) == 4
    dernier = {"regle": "nieme_du_mois", "jour_semaine": 3, "rang": -1}
    assert rendez_vous.dates_proposees(dernier, date(2026, 12, 1), date(2027, 2, 28)) == [
        date(2026, 12, 31), date(2027, 1, 28), date(2027, 2, 25)]
    quatrieme = {"regle": "nieme_du_mois", "jour_semaine": 3, "rang": 4}
    assert rendez_vous.dates_proposees(quatrieme, date(2026, 12, 1), date(2026, 12, 31)) == [
        date(2026, 12, 24)]


def test_dernier_vendredi_de_fevrier(conn):
    assert rendez_vous.nieme_du_mois(2027, 2, -1, 4) == date(2027, 2, 26)
    assert rendez_vous.nieme_du_mois(2028, 2, -1, 4) == date(2028, 2, 25)   # bissextile
    assert rendez_vous.nieme_du_mois(2026, 1, -1, 4) == date(2026, 1, 30)


def test_heure_d_ete_et_d_hiver_l_heure_locale_reste_20h(conn):
    hiver = {"date": "2027-03-23", "heure_debut": "20:00", "heure_fin": "23:00"}
    ete = {"date": "2027-03-30", "heure_debut": "20:00", "heure_fin": "23:00"}
    d_hiver, _ = rendez_vous.instants(hiver)
    d_ete, _ = rendez_vous.instants(ete)
    assert d_hiver.strftime("%H:%M") == d_ete.strftime("%H:%M") == "20:00"
    assert rendez_vous._ics_horodatage(d_hiver) == "20270323T190000Z"
    assert rendez_vous._ics_horodatage(d_ete) == "20270330T180000Z"


def test_un_rendez_vous_qui_finit_a_1h_reste_a_son_jour_de_debut(conn):
    lieu = _lieu(conn)
    ident, _ = _regulier(conn, lieu, jour=LUNDI, debut="21:00", fin="01:00")
    premier = rendez_vous.lister(conn, depuis=LUNDI)[0]
    assert premier["date"] == "2026-12-01"
    debut, fin = rendez_vous.instants(premier)
    assert fin.date() == date(2026, 12, 2) and fin - debut == timedelta(hours=4)
    assert "le lendemain" in premier["heures_txt"]


def test_regulier_cree_en_milieu_de_mois_rien_dans_le_passe(conn):
    lieu = _lieu(conn)
    milieu = date(2026, 12, 16)
    ident, _ = _regulier(conn, lieu, jour=milieu, regle="nieme_du_mois", jour_semaine=3, rang=1)
    assert _dates(conn, ident)[0] == "2027-01-07"      # le 1er jeudi de décembre est passé


def test_deux_passages_du_generateur_le_meme_jour_aucun_doublon(conn):
    lieu = _lieu(conn)
    ident, _ = _regulier(conn, lieu, jour=LUNDI)
    rendez_vous.preparer(conn, LUNDI)
    avant = _dates(conn)
    assert rendez_vous.preparer(conn, LUNDI) == 0
    assert rendez_vous.preparer(conn, LUNDI + timedelta(days=1)) in (0, 1)
    apres = _dates(conn)
    assert len(apres) == len(set((d) for d in apres))
    assert set(avant) <= set(apres)


def test_le_generateur_glisse_d_un_jour_a_l_autre(conn):
    lieu = _lieu(conn)
    ident, _ = _regulier(conn, lieu, jour=LUNDI)
    rendez_vous.preparer(conn, LUNDI)
    dernier = _dates(conn, ident)[-1]
    rendez_vous.preparer(conn, LUNDI + timedelta(days=14))
    assert _dates(conn, ident)[-1] > dernier
    assert _dates(conn, ident)[-1] <= rendez_vous.horizon(LUNDI + timedelta(days=14)).isoformat()


def test_preparer_ne_fait_rien_quand_l_horizon_est_couvert_et_coute_peu(conn):
    lieu = _lieu(conn)
    for i in range(4):
        _regulier(conn, lieu, jour=LUNDI, jour_semaine=i, nom=f"Régulier {i}")
    rendez_vous.preparer(conn, LUNDI)
    requetes = []
    conn.set_trace_callback(requetes.append)
    debut = time.perf_counter()
    for _ in range(200):
        assert rendez_vous.preparer(conn, LUNDI) == 0
    duree = (time.perf_counter() - debut) / 200
    conn.set_trace_callback(None)
    assert len(requetes) == 200                    # une lecture par appel, rien d'autre
    assert duree < 0.005


def test_rendez_vous_deplace_a_la_date_d_une_autre_occurrence_accepte(conn):
    lieu = _lieu(conn)
    ident, _ = _regulier(conn, lieu, jour=LUNDI)
    premier, second = rendez_vous.lister(conn, depuis=LUNDI)[:2]
    rendez_vous.modifier(conn, premier["id_rendez_vous"],
                         _saisie_rdv(premier, date=second["date"]))
    rendez_vous.preparer(conn, LUNDI + timedelta(days=1))
    assert _dates(conn, ident).count(second["date"]) == 2


# ---------------------------------------------------------------------------
# 3. Retouches
# ---------------------------------------------------------------------------
def test_deplacer_le_1er_jeudi_au_2e_rien_ne_revient_au_1er(conn):
    lieu = _lieu(conn)
    ident, _ = _regulier(conn, lieu, jour=LUNDI, regle="nieme_du_mois", jour_semaine=3,
                         rang=1)
    rdv = rendez_vous.lister(conn, depuis=LUNDI)[0]
    assert rdv["date"] == "2026-12-03"
    bilan = rendez_vous.modifier(conn, rdv["id_rendez_vous"],
                                 _saisie_rdv(rdv, date="2026-12-10"))
    assert bilan == {"change": True, "deplace": True}
    for jour in (LUNDI, LUNDI + timedelta(days=1), date(2026, 12, 2)):
        rendez_vous.preparer(conn, jour)
    conn.execute("DELETE FROM parametres WHERE cle = ?", (rendez_vous.CLE_HORIZON,))
    conn.commit()
    rendez_vous.preparer(conn, LUNDI)          # même un passage complet
    assert "2026-12-03" not in _dates(conn, ident)
    deplace = rendez_vous.lire(conn, rdv["id_rendez_vous"])
    assert deplace["date"] == "2026-12-10" and deplace["date_prevue"] == "2026-12-03"
    assert deplace["retouche"] == 1 and deplace["deplace"]


def test_regle_modifiee_ne_touche_ni_le_passe_ni_les_retouchees(conn):
    lieu = _lieu(conn)
    jour_creation = date(2026, 11, 2)
    ident, _ = _regulier(conn, lieu, jour=jour_creation, jour_semaine=1)   # chaque mardi
    tous = rendez_vous.lister(conn, depuis=jour_creation)
    passe = tous[0]                                          # 3 novembre
    retouche = next(r for r in tous if r["date"] == "2026-12-15")
    rendez_vous.modifier(conn, retouche["id_rendez_vous"],
                         _saisie_rdv(retouche, heure_debut="19:00"))
    du_jour = next(r for r in tous if r["date"] == "2026-12-01")
    # Le 1er décembre (un mardi), le bureau passe au mercredi.
    saisie = {"nom": "Soirées au Bar du Coin", "id_lieu": str(lieu), "type": "soiree",
              "heure_debut": "20:00", "heure_fin": "23:00", "regle": "chaque_semaine",
              "jour_semaine": "2", "rang": "", "annonce_publique": "1"}
    bilan = rendez_vous.modifier_regulier(conn, ident, saisie, jour=date(2026, 12, 1))
    assert bilan["retires"] > 0 and bilan["crees"] > 0
    dates = _dates(conn, ident)
    assert passe["date"] in dates                    # le passé ne bouge pas
    assert du_jour["date"] in dates                  # celui du jour non plus
    assert "2026-12-15" in dates                     # la retouchée reste
    assert rendez_vous.lire(conn, retouche["id_rendez_vous"])["heure_debut"] == "19:00"
    assert "2026-12-08" not in dates and "2026-12-02" in dates and "2026-12-09" in dates


def test_renommer_un_regulier_ne_recree_rien(conn):
    lieu = _lieu(conn)
    ident, _ = _regulier(conn, lieu, jour=LUNDI)
    ids = [r["id_rendez_vous"] for r in rendez_vous.lister(conn, depuis=LUNDI)]
    saisie = {"nom": "Nouveau nom", "id_lieu": str(lieu), "type": "soiree",
              "heure_debut": "20:00", "heure_fin": "23:00", "regle": "chaque_semaine",
              "jour_semaine": "1", "rang": "", "annonce_publique": "1"}
    bilan = rendez_vous.modifier_regulier(conn, ident, saisie, jour=LUNDI)
    assert bilan == {"change": True, "retires": 0, "crees": 0}
    assert [r["id_rendez_vous"] for r in rendez_vous.lister(conn, depuis=LUNDI)] == ids


def test_archiver_un_regulier_retire_l_avenir_non_retouche(conn):
    lieu = _lieu(conn)
    ident, _ = _regulier(conn, lieu, jour=LUNDI)
    garde = rendez_vous.lister(conn, depuis=LUNDI)[3]
    rendez_vous.annuler(conn, garde["id_rendez_vous"], "")
    retires = rendez_vous.changer_actif_regulier(conn, ident, False, jour=LUNDI)
    assert retires > 0 and _dates(conn, ident) == [garde["date"]]
    rendez_vous.preparer(conn, LUNDI + timedelta(days=30))
    assert _dates(conn, ident) == [garde["date"]]
    assert rendez_vous.changer_actif_regulier(conn, ident, True, jour=LUNDI) > 0
    assert len(_dates(conn, ident)) > 1


def test_annuler_puis_retablir(conn):
    lieu = _lieu(conn)
    _regulier(conn, lieu, jour=LUNDI)
    rdv = rendez_vous.lister(conn, depuis=LUNDI)[0]
    assert rendez_vous.annuler(conn, rdv["id_rendez_vous"], "  Lieu   fermé ")
    lu = rendez_vous.lire(conn, rdv["id_rendez_vous"])
    assert lu["annule"] == 1 and lu["motif_annulation"] == "Lieu fermé" and lu["retouche"] == 1
    assert not rendez_vous.annuler(conn, rdv["id_rendez_vous"], "encore")
    assert rendez_vous.retablir(conn, rdv["id_rendez_vous"])
    lu = rendez_vous.lire(conn, rdv["id_rendez_vous"])
    assert lu["annule"] == 0 and lu["motif_annulation"] is None and lu["retouche"] == 1
    assert lu["version"] == 2


def test_ponctuel_ajoute_puis_supprime(conn):
    lieu = _lieu(conn, "La Médiathèque")
    ident = rendez_vous.ajouter(conn, {"date": "2026-12-12", "heure_debut": "14:00",
                                       "heure_fin": "17:00", "id_lieu": str(lieu),
                                       "type": "intervention", "intitule": "",
                                       "annonce_publique": ""})
    rdv = rendez_vous.lire(conn, ident)
    assert rdv["id_regulier"] is None and rdv["date_prevue"] is None
    assert rdv["titre"] == "Intervention" and rdv["annonce_publique"] == 0
    assert rendez_vous.peut_supprimer(rdv, date(2027, 6, 1))     # un ponctuel, même passé
    assert rendez_vous.supprimer(conn, ident, jour=LUNDI)
    assert rendez_vous.lire(conn, ident) is None


def test_supprimer_une_occurrence_passee_d_un_regulier_est_refuse(conn):
    lieu = _lieu(conn)
    _regulier(conn, lieu, jour=LUNDI)
    rdv = rendez_vous.lister(conn, depuis=LUNDI)[0]
    assert not rendez_vous.supprimer(conn, rdv["id_rendez_vous"], jour=date(2026, 12, 1))
    assert rendez_vous.supprimer(conn, rdv["id_rendez_vous"], jour=LUNDI)
    rendez_vous.preparer(conn, LUNDI)
    assert rdv["date"] not in _dates(conn)              # pas recréé


@pytest.mark.parametrize("champ,valeur,cle", [
    ("date", "32/13/2026", "date"),
    ("heure_debut", "", "heure_debut"),
    ("heure_fin", "25:00", "heure_fin"),
    ("id_lieu", "999", "id_lieu"),
])
def test_saisie_illisible_une_phrase_jamais_une_erreur_brute(conn, champ, valeur, cle):
    lieu = _lieu(conn)
    saisie = {"date": "2026-12-12", "heure_debut": "14:00", "heure_fin": "17:00",
              "id_lieu": str(lieu), "type": "intervention"}
    saisie[champ] = valeur
    with pytest.raises(rendez_vous.SaisieRefusee) as refus:
        rendez_vous.ajouter(conn, saisie)
    assert refus.value.erreurs[cle].endswith(".")


def test_lieu_archive_entre_temps_refuse_pour_un_nouveau_garde_pour_l_existant(conn):
    lieu = _lieu(conn)
    autre = _lieu(conn, "La Médiathèque")
    ident, _ = _regulier(conn, lieu, jour=LUNDI)
    rendez_vous.changer_actif_lieu(conn, lieu, False)
    rdv = rendez_vous.lister(conn, depuis=LUNDI)[0]
    assert rdv["lieu_actif"] == 0 and rdv["lieu_nom"] == "Le Bar du Coin"
    rendez_vous.modifier(conn, rdv["id_rendez_vous"], _saisie_rdv(rdv, heure_fin="23:30"))
    with pytest.raises(rendez_vous.SaisieRefusee):
        rendez_vous.ajouter(conn, {"date": "2026-12-12", "heure_debut": "14:00",
                                   "heure_fin": "17:00", "id_lieu": str(lieu),
                                   "type": "soiree"})
    assert rendez_vous.ajouter(conn, {"date": "2026-12-12", "heure_debut": "14:00",
                                      "heure_fin": "17:00", "id_lieu": str(autre),
                                      "type": "soiree"})


def test_lieu_relie_a_un_emplacement(conn):
    emplacement = services.creer_emplacement_rangement(conn, "Armoire du bar")
    lieu = _lieu(conn, id_emplacement=str(emplacement))
    (l,) = [x for x in rendez_vous.lister_lieux(conn) if x["id_lieu"] == lieu]
    assert l["emplacement_nom"] == "Armoire du bar"
    services.archiver_emplacement_rangement(conn, emplacement)
    with pytest.raises(rendez_vous.SaisieRefusee):
        _lieu(conn, "Autre", id_emplacement=str(emplacement))
    # Le lieu déjà relié garde son emplacement archivé à l'enregistrement.
    assert rendez_vous.modifier_lieu(conn, lieu, "Le Bar du Coin", "", str(emplacement))


# ---------------------------------------------------------------------------
# 4. Page publique et .ics
# ---------------------------------------------------------------------------
def _scenario(conn, jour):
    lieu = _lieu(conn, "Le Bar du Coin", adresse="1 rue du Jeu")
    media = _lieu(conn, "La Médiathèque")
    _regulier(conn, lieu, jour=jour, jour_semaine=(jour.weekday() + 1) % 7)
    mardi = rendez_vous.lister(conn, depuis=jour)[0]
    rendez_vous.annuler(conn, mardi["id_rendez_vous"], MOTIF_TEMOIN)
    cachee = rendez_vous.ajouter(conn, {
        "date": (jour + timedelta(days=3)).isoformat(), "heure_debut": "14:00",
        "heure_fin": "17:00", "id_lieu": str(media), "type": "intervention",
        "intitule": "Atelier école Sansnom", "annonce_publique": ""})
    return mardi, cachee


def test_module_desactive_par_defaut_page_fermee(bases):
    c = _client()
    assert c.get("/rendez-vous").status_code == 404
    assert c.get("/rendez-vous/agenda.ics").status_code == 404
    assert "/rendez-vous" not in c.get("/catalogue").text


def test_page_publique_annonces_seulement_annule_barre_avec_motif(bases, conn):
    mardi, _cachee = _scenario(conn, rendez_vous.aujourd_hui())
    _activer_module()
    c = _client()
    page = c.get("/rendez-vous")
    assert page.status_code == 200
    assert "Atelier école Sansnom" not in page.text
    assert "Le Bar du Coin" in page.text and "1 rue du Jeu" in page.text
    bloc = page.text.split('class="rdv rdv-annule"')[1].split("</li>")[0]
    assert "<strong>Annulé</strong>" in bloc and MOTIF_TEMOIN in bloc and "<s>" in bloc
    assert 'href="/rendez-vous"' in c.get("/catalogue").text   # lien du menu visiteur


def test_page_publique_n_affiche_pas_le_passe(bases, conn):
    lieu = _lieu(conn)
    rendez_vous.ajouter(conn, {"date": "2020-01-07", "heure_debut": "20:00",
                               "heure_fin": "23:00", "id_lieu": str(lieu),
                               "type": "soiree", "intitule": "Soirée d'antan",
                               "annonce_publique": "1"})
    _activer_module()
    assert "Soirée d'antan" not in _client().get("/rendez-vous").text


def test_abonnement_ics_status_cancelled_et_annonces_seulement(bases, conn):
    mardi, cachee = _scenario(conn, rendez_vous.aujourd_hui())
    _activer_module()
    r = _client().get("/rendez-vous/agenda.ics")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/calendar")
    texte = r.text
    assert "\r\n" in texte and "Atelier école Sansnom" not in texte
    evenements = texte.split("BEGIN:VEVENT")[1:]
    annule = next(e for e in evenements if f"UID:rendez-vous-{mardi['id_rendez_vous']}@" in e)
    assert "STATUS:CANCELLED" in annule
    assert sum("STATUS:CONFIRMED" in e for e in evenements) == len(evenements) - 1
    assert _client().get(f"/rendez-vous/{cachee}/agenda.ics").status_code == 404


def test_ics_uid_stable_au_deplacement_et_sequence_qui_monte(bases, conn):
    lieu = _lieu(conn)
    _regulier(conn, lieu, jour=rendez_vous.aujourd_hui())
    rdv = rendez_vous.lister(conn, depuis=rendez_vous.aujourd_hui())[0]
    _activer_module()
    c = _client()
    avant = c.get(f"/rendez-vous/{rdv['id_rendez_vous']}/agenda.ics").text
    nouvelle = (date.fromisoformat(rdv["date"]) + timedelta(days=2)).isoformat()
    rendez_vous.modifier(conn, rdv["id_rendez_vous"], _saisie_rdv(rdv, date=nouvelle))
    apres = c.get(f"/rendez-vous/{rdv['id_rendez_vous']}/agenda.ics").text
    uid = re.compile(r"^UID:(.+)\r$", re.M)
    assert uid.findall(avant) == uid.findall(apres)
    assert "SEQUENCE:0" in avant and "SEQUENCE:1" in apres
    assert re.search(r"DTSTART:(\d{8})", avant).group(1) != re.search(r"DTSTART:(\d{8})", apres).group(1)


def test_ics_plie_les_lignes_longues_sans_couper_un_caractere():
    ligne = "LOCATION:" + "Médiathèque des Dés, " * 8
    pliee = rendez_vous._plier(ligne)
    assert all(len(l.encode("utf-8")) <= 75 for l in pliee.split("\r\n"))
    assert pliee.replace("\r\n ", "") == ligne


def test_ics_porte_le_nom_de_l_association_lu_par_la_route(bases, conn):
    services.ecrire_parametre(conn, services.CLE_ASSOCIATION_NOM, "Les Joueurs Fictifs")
    lieu = _lieu(conn)
    _regulier(conn, lieu, jour=rendez_vous.aujourd_hui())
    _activer_module()
    texte = _client().get("/rendez-vous/agenda.ics").text
    assert "Les Joueurs Fictifs" in texte


# ---------------------------------------------------------------------------
# 5. Garde et retour après connexion
# ---------------------------------------------------------------------------
def _routes_du_module():
    from app.main import app
    return [r for r in app.routes if isinstance(r, APIRoute)
            and r.path.startswith("/admin/rendez-vous")]


def test_toutes_les_routes_du_bureau_refusees_sans_session(bases, conn):
    lieu = _lieu(conn)
    _regulier(conn, lieu, jour=LUNDI)
    avant = conn.execute("SELECT COUNT(*) FROM rendez_vous").fetchone()[0]
    c = _client()
    routes = _routes_du_module()
    assert len(routes) >= 20
    for route in routes:
        chemin = re.sub(r"\{[^}]+\}", "1", route.path)
        for methode in route.methods:
            r = c.request(methode, chemin, data={"nom": "X", "confirmation": "oui"},
                          follow_redirects=False)
            assert r.status_code == 303, (methode, chemin)
            assert r.headers["location"].startswith("/admin?suite=%2Fadmin%2Frendez-vous") \
                or r.headers["location"].startswith("/admin?suite=/admin/rendez-vous"), r.headers
    assert conn.execute("SELECT COUNT(*) FROM rendez_vous").fetchone()[0] == avant
    assert conn.execute("SELECT nom FROM lieux_rendez_vous").fetchall()[0][0] == "Le Bar du Coin"


def test_les_routes_du_bureau_appellent_la_garde_unique(bases):
    # `bases` d'abord : importer `app.main` lance `init_db()` sur la base que
    # désigne l'environnement — sans la fixture, celle du `.env` local.
    from app.routes import rendez_vous as routes_rdv
    from tests.test_gardes_routes import _garde_dans_le_corps
    for route in _routes_du_module():
        assert route.endpoint.__globals__["_garde"] is routes_rdv._garde
        assert _garde_dans_le_corps(route), route.path


def test_retour_apres_connexion_vers_la_page_demandee(bases):
    c = _client()
    r = c.get("/admin/rendez-vous/lieux", follow_redirects=False)
    assert r.headers["location"] == "/admin?suite=/admin/rendez-vous/lieux"
    page = c.get(r.headers["location"]).text
    assert 'name="suite" value="/admin/rendez-vous/lieux"' in page
    r = c.post("/admin/login", data={"mot_de_passe": MOT_DE_PASSE,
                                     "suite": "/admin/rendez-vous/lieux"},
               follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin/rendez-vous/lieux"


def test_un_envoi_refuse_ramene_a_l_accueil_du_module(bases):
    r = _client().post("/admin/rendez-vous/1/annuler", data={"motif": MOTIF_TEMOIN},
                       follow_redirects=False)
    assert r.headers["location"] == "/admin?suite=/admin/rendez-vous"
    assert MOTIF_TEMOIN not in r.headers["location"]


@pytest.mark.parametrize("suite", [
    "https://exemple.org/admin", "//exemple.org/admin", "/\\exemple.org", "/catalogue",
    "/admin//exemple.org", "/admin/../acces", "/admin\r\nSet-Cookie: x=1", "javascript:1",
])
def test_retour_apres_connexion_jamais_hors_de_l_administration(bases, suite):
    c = _client()
    assert 'name="suite"' not in c.get("/admin", params={"suite": suite}).text
    r = c.post("/admin/login", data={"mot_de_passe": MOT_DE_PASSE, "suite": suite},
               follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin"


def test_mot_de_passe_faux_garde_la_page_demandee(bases):
    r = _client().post("/admin/login", data={"mot_de_passe": "faux",
                                             "suite": "/admin/rendez-vous"})
    assert r.status_code == 403 and 'value="/admin/rendez-vous"' in r.text


# ---------------------------------------------------------------------------
# Écrans du bureau, de bout en bout
# ---------------------------------------------------------------------------
def test_parcours_du_bureau(admin, conn):
    emplacement = services.creer_emplacement_rangement(conn, "Armoire du bar")
    assert admin.post("/admin/rendez-vous/lieux",
                      data={"nom": LIEU_TEMOIN, "adresse": "1 rue du Jeu",
                            "id_emplacement": str(emplacement)},
                      follow_redirects=False).status_code == 303
    page = admin.get("/admin/rendez-vous/lieux").text
    assert LIEU_TEMOIN in page and "Armoire du bar" in page
    (lieu,) = conn.execute("SELECT id_lieu FROM lieux_rendez_vous").fetchone()
    r = admin.post("/admin/rendez-vous/reguliers/nouveau", data={
        "nom": "Soirées au bar", "id_lieu": str(lieu), "type": "soiree",
        "heure_debut": "20:00", "heure_fin": "23:00", "regle": "nieme_du_mois",
        "jour_semaine": "3", "rang": "1", "annonce_publique": "1"}, follow_redirects=False)
    assert r.status_code == 303
    accueil = admin.get(r.headers["location"]).text
    assert "Rendez-vous régulier créé" in accueil and "Le 1er jeudi du mois" in accueil
    rdv = rendez_vous.lister(conn, depuis=rendez_vous.aujourd_hui())[0]
    fiche = admin.get(f"/admin/rendez-vous/{rdv['id_rendez_vous']}")
    assert fiche.status_code == 200 and "Déplacer ou modifier" in fiche.text
    nouvelle = (date.fromisoformat(rdv["date"]) + timedelta(days=7)).isoformat()
    r = admin.post(f"/admin/rendez-vous/{rdv['id_rendez_vous']}/modifier",
                   data={**_saisie_rdv(rdv, date=nouvelle)}, follow_redirects=True)
    assert "Rendez-vous déplacé." in r.text and 'role="status"' in r.text
    r = admin.post(f"/admin/rendez-vous/{rdv['id_rendez_vous']}/annuler",
                   data={"motif": MOTIF_TEMOIN}, follow_redirects=True)
    assert "Rétablir le rendez-vous" in r.text
    r = admin.post(f"/admin/rendez-vous/{rdv['id_rendez_vous']}/retablir", follow_redirects=True)
    assert "Annuler le rendez-vous" in r.text
    assert admin.get("/admin/rendez-vous/passes").status_code == 200
    assert admin.get(f"/admin/rendez-vous/reguliers/{rdv['id_regulier']}").status_code == 200


def test_formulaire_refuse_revient_rempli_avec_une_phrase(admin, conn):
    lieu = _lieu(conn)
    r = admin.post("/admin/rendez-vous/nouveau", data={
        "date": "pas une date", "heure_debut": "14:00", "heure_fin": "",
        "id_lieu": str(lieu), "type": "intervention", "intitule": "Fête du quartier"})
    assert r.status_code == 400
    assert 'role="alert"' in r.text and 'value="Fête du quartier"' in r.text
    assert "Indiquez l&#39;heure de fin" in r.text or "Indiquez l'heure de fin" in r.text


def test_regulier_sans_lieu_actif_une_phrase(admin, conn):
    page = admin.get("/admin/rendez-vous/reguliers/nouveau").text
    assert "ajoutez d&#39;abord un lieu" in page or "ajoutez d'abord un lieu" in page
    r = admin.post("/admin/rendez-vous/reguliers/nouveau", data={
        "nom": "X", "id_lieu": "", "type": "soiree", "heure_debut": "20:00",
        "heure_fin": "23:00", "regle": "chaque_semaine", "jour_semaine": "1"})
    assert r.status_code == 400 and "Choisissez un lieu." in r.text


def test_supprimer_demande_la_case(admin, conn):
    lieu = _lieu(conn)
    ident = rendez_vous.ajouter(conn, {"date": "2030-01-05", "heure_debut": "14:00",
                                       "heure_fin": "17:00", "id_lieu": str(lieu),
                                       "type": "intervention"})
    r = admin.post(f"/admin/rendez-vous/{ident}/supprimer", data={})
    assert r.status_code == 400 and "Cochez la case" in r.text
    assert rendez_vous.lire(conn, ident) is not None
    r = admin.post(f"/admin/rendez-vous/{ident}/supprimer", data={"confirmation": "oui"},
                   follow_redirects=False)
    assert r.status_code == 303 and rendez_vous.lire(conn, ident) is None


def test_ecran_du_bureau_ouvert_meme_module_desactive(admin):
    page = admin.get("/admin/rendez-vous")
    assert page.status_code == 200 and "La page publique est désactivée" in page.text
    assert "/admin/rendez-vous" in admin.get("/admin").text


# ---------------------------------------------------------------------------
# 6. Journal, formation, clôture
# ---------------------------------------------------------------------------
def test_journal_sans_nom_de_lieu_ni_motif(admin, conn, _journal_isole):
    import json
    test_parcours_du_bureau(admin, conn)
    contenu = _journal_isole.read_text(encoding="utf-8")
    lignes = [json.loads(l) for l in contenu.splitlines() if l.strip()]
    assert any(l["module"] == "rendez_vous" for l in lignes)
    for action in ("lieu_cree", "regulier_cree", "rendez_vous_deplace", "rendez_vous_annule",
                   "rendez_vous_retabli"):
        assert action in contenu, action
    assert LIEU_TEMOIN not in contenu and MOTIF_TEMOIN not in contenu


def test_le_module_journalise_un_identifiant_jamais_un_texte():
    # Lecture du SOURCE seulement : aucun import de `app.main`.
    """Contrôle statique : `objet=` n'est jamais un nom, un intitulé ni un motif."""
    from pathlib import Path
    source = Path("app/routes/rendez_vous.py").read_text(encoding="utf-8")
    appels = re.findall(r"journal\.journaliser\((.*?)\)\n", source, re.S)
    assert appels
    for appel in appels:
        for interdit in ("nom", "motif", "intitule", "adresse", "titre"):
            assert not re.search(rf"objet=[^,]*\b{interdit}\b", appel), appel


def test_formation_garde_tout_le_module(bases, conn):
    from app import formation
    lieu = _lieu(conn)
    _regulier(conn, lieu, jour=rendez_vous.aujourd_hui())
    avant = _dates(conn)
    formation._vider_base_pret(conn)
    assert _dates(conn) == avant
    assert conn.execute("SELECT COUNT(*) FROM lieux_rendez_vous").fetchone()[0] == 1


def test_cloture_de_fin_d_evenement_ne_touche_a_rien(bases, conn):
    lieu = _lieu(conn)
    _regulier(conn, lieu, jour=rendez_vous.aujourd_hui())
    rdv = rendez_vous.lister(conn, depuis=rendez_vous.aujourd_hui())[0]
    rendez_vous.annuler(conn, rdv["id_rendez_vous"], "motif")
    photo = [tuple(l) for l in conn.execute("SELECT * FROM rendez_vous ORDER BY 1")]
    services.cloturer_evenement(conn)
    assert [tuple(l) for l in conn.execute("SELECT * FROM rendez_vous ORDER BY 1")] == photo


def test_aucun_import_d_une_autre_base():
    from pathlib import Path
    for fichier in ("app/rendez_vous.py", "app/routes/rendez_vous.py"):
        source = Path(fichier).read_text(encoding="utf-8")
        assert not re.search(r"^\s*(from|import) app\.(tournoi|planning)", source, re.M), fichier
