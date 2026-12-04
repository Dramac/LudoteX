"""
Le gagnant d'un tournoi, le palmarès et sa purge (lot creneaux-6b, arbitrage 10).

Donnée personnelle PUBLIQUE : l'effacement se prouve sur les octets du fichier et du
journal d'écriture, une autre connexion tenant la base ouverte, avec contre-épreuves.
Visiteur et bénévole sont de vrais clients, un jeton est en vigueur. Chaque refus a son
témoin : le même envoi écrit quand la condition tombe.
"""

from __future__ import annotations

import html
import io
import logging
import re
import sqlite3
import threading
import zipfile
from datetime import date, datetime, timedelta
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from app import formation, journal, modules, sauvegarde
from app import services as pret
from app.services import FUSEAU_LOCAL, local_vers_utc_iso, transaction
from app.tournoi import creneaux, fiche, gagnant, models, programme, services, trame, vues
from app.tournoi import db as tdb
from tests.test_import_programme import (  # noqa: F401 (fixtures réutilisées)
    MOT_DE_PASSE, _confirmer, _deposer, _regler, _xlsx, anonyme, client, conn)
from tests.test_tournoi_annule import JETON, _dans, _tournoi, benevole, visiteur  # noqa: F401

NOM = "Zebulon-Le-Discret"          # premier inscrit des tournois de `_tournoi`
LIBRE = "Gagnante-Sur-Papier-QX7"
ETATS_OUVERTS = ("annonce", "inscriptions", "lance", "termine")
REF = date(2026, 11, 14)


@pytest.fixture
def bureau(visiteur):
    from app.main import app
    c = TestClient(app)
    assert c.post("/admin/login", data={"mot_de_passe": MOT_DE_PASSE}).status_code == 200
    return c


def _inscrits(conn, t):
    return [i["id_inscription"] for i in services.lister_inscriptions(conn, t)]


def _colonnes(conn, t):
    return tuple(conn.execute("SELECT gagnant, id_inscription_gagnante FROM creneaux "
                              "WHERE id_creneau = ?", (t,)).fetchone())


def _etat(conn, t):
    return services.get_tournoi(conn, t)["etat"]


def _amener(conn, t, etat):
    """`annule` ou `brouillon` depuis un tournoi annoncé."""
    assert services.annuler_tournoi(conn, t) if etat == "annule" else \
        services.changer_etat(conn, t, "brouillon")


def _octets(conn) -> bytes:
    """Fichier et journal d'écriture TELS QUELS, la connexion du test ouverte."""
    chemin = tdb.get_database_path()
    wal = chemin.with_name(chemin.name + "-wal")
    return chemin.read_bytes() + (wal.read_bytes() if wal.exists() else b"")


def _connexion():
    return tdb.get_connection()


# ===========================================================================
# Modèle
# ===========================================================================
def test_lie_puis_libre_puis_lie_une_seule_colonne(conn):
    t = _tournoi(conn)
    i = _inscrits(conn, t)[0]
    assert gagnant.enregistrer(conn, t, id_inscription=i)["fait"] == "enregistre"
    assert _colonnes(conn, t) == (None, i)          # le pseudo n'est pas recopié
    assert gagnant.lire(conn, t) == {"nom": NOM, "id_inscription": i}
    gagnant.enregistrer(conn, t, nom=f"  {LIBRE}\n ")
    assert _colonnes(conn, t) == (LIBRE, None)
    assert LIBRE.encode() in _octets(conn)          # témoin de la mesure
    gagnant.enregistrer(conn, t, id_inscription=i)
    assert _colonnes(conn, t) == (None, i)
    assert LIBRE.encode() not in _octets(conn)


@pytest.mark.parametrize("base", ["neuve", "sans_colonne"])
def test_cle_etrangere_set_null(conn, base):
    if base == "sans_colonne":
        conn.execute("ALTER TABLE creneaux DROP COLUMN id_inscription_gagnante")
        tdb.init_db(conn)
        tdb.init_db(conn)                           # idempotent
    cle = [tuple(r)[2:] for r in conn.execute("PRAGMA foreign_key_list(creneaux)")
           if r["from"] == "id_inscription_gagnante"]
    assert cle == [("inscriptions", "id_inscription_gagnante", "id_inscription",
                    "NO ACTION", "SET NULL", "NONE")]
    t = _tournoi(conn)
    gagnant.enregistrer(conn, t, id_inscription=_inscrits(conn, t)[0])
    services.supprimer_participant(conn, _inscrits(conn, t)[0])
    assert _colonnes(conn, t) == (None, None)
    # La clé elle-même, pas le service : une référence inventée est refusée.
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE creneaux SET id_inscription_gagnante = 999999")


def test_base_d_avant_les_creneaux_migree_garde_une_cle_saine(tmp_path, monkeypatch):
    from tests.test_migration_creneaux import creer_base_d_avant, peupler_d_avant
    chemin = tmp_path / "avant.db"
    c = creer_base_d_avant(chemin)
    peupler_d_avant(c)
    c.close()
    monkeypatch.setattr(tdb, "get_database_path", lambda: chemin)
    assert tdb.init_db()["faite"]
    c = _connexion()
    try:
        sql = c.execute("SELECT sql FROM sqlite_master WHERE name = 'creneaux'").fetchone()[0]
        assert "avant_creneaux" not in sql
        t, i = c.execute("SELECT id_creneau, MIN(id_inscription) FROM inscriptions "
                         "GROUP BY id_creneau").fetchone()
        c.execute("UPDATE creneaux SET id_inscription_gagnante = ? WHERE id_creneau = ?", (i, t))
        c.commit()
        services.supprimer_participant(c, i)
        assert _colonnes(c, t) == (None, None)
        assert c.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        c.close()


def test_le_gagnant_est_du_meme_tournoi(conn):
    t, autre = _tournoi(conn), _tournoi(conn)
    i = _inscrits(conn, autre)[0]
    assert gagnant.enregistrer(conn, t, id_inscription=i) == {"ok": False,
                                                              "raison": "inscrit_absent"}
    assert _colonnes(conn, t) == (None, None)
    assert gagnant.enregistrer(conn, autre, id_inscription=i)["ok"]         # témoin
    # Base retouchée à la main : le nom de l'autre tournoi ne s'affiche nulle part.
    conn.execute("UPDATE creneaux SET id_inscription_gagnante = ? WHERE id_creneau = ?", (i, t))
    conn.commit()
    assert gagnant.lire(conn, t) is None
    assert [x["id_tournoi"] for j in gagnant.palmares(conn, REF) for x in j["tournois"]] == [autre]


def test_meme_pseudo_deux_fois(conn):
    t = _tournoi(conn, inscrits=0)
    a, b = (services.ajouter_participant(conn, t, "Jumeau") for _ in "ab")
    gagnant.enregistrer(conn, t, id_inscription=a["id_inscription"])
    assert services.desinscrire(conn, b["code"])["ok"]
    assert gagnant.lire(conn, t)["nom"] == "Jumeau"
    assert services.desinscrire(conn, a["code"])["ok"]
    assert gagnant.lire(conn, t) is None


def test_un_gagnant_libre_survit_aux_desinscriptions(conn):
    """La limite dite par le guide : aucun code n'efface un nom écrit à la main."""
    t = _tournoi(conn, inscrits=0)
    a = services.ajouter_participant(conn, t, LIBRE)
    gagnant.enregistrer(conn, t, nom=LIBRE)
    services.desinscrire(conn, a["code"])
    assert gagnant.lire(conn, t)["nom"] == LIBRE


def test_inscriptions_melees(conn):
    """Arbitrage 22 : une équipe sans membres, un individuel qui en a."""
    t = _tournoi(conn, inscrits=0, par_equipes=True)
    sans = services.ajouter_participant(conn, t, "Equipe-Sans-Membre")
    avec = services.ajouter_participant(conn, t, "Equipe-Avec", ["Membre-Secret-WQ1"])
    for nature in (1, 0):
        conn.execute("UPDATE creneaux SET par_equipes = ?", (nature,))
        conn.commit()
        for p in (sans, avec):
            assert gagnant.enregistrer(conn, t, id_inscription=p["id_inscription"])["ok"]
            assert gagnant.lire(conn, t)["nom"] == p["pseudo"]


def test_autres_modules_n_ecrivent_pas_le_gagnant(conn):
    t = _tournoi(conn)
    gagnant.enregistrer(conn, t, nom=LIBRE)
    for copie in (services.dupliquer_tournoi(conn, t), fiche.dupliquer(conn, t, None)):
        assert _colonnes(conn, copie) == (None, None)
    gagnant.enregistrer(conn, t, id_inscription=_inscrits(conn, t)[0])
    assert _colonnes(conn, fiche.dupliquer(conn, t, None)) == (None, None)


# ===========================================================================
# Octets : fichier et journal d'écriture
# ===========================================================================
def _lie(conn):
    t = services.creer_tournoi(conn, "T", date_heure=_dans(30))
    services.changer_etat(conn, t, "inscriptions")
    ins = services.inscrire(conn, t, NOM)
    services.changer_etat(conn, t, "annonce")
    gagnant.enregistrer(conn, t, id_inscription=ins["id_inscription"])
    return t, ins


def _libre(conn):
    t = services.creer_tournoi(conn, "T", date_heure=_dans(30))
    services.changer_etat(conn, t, "annonce")
    gagnant.enregistrer(conn, t, nom=LIBRE)
    return t, None


EFFACEMENTS = {
    "desinscription": (_lie, NOM, lambda c, t, i: services.desinscrire(c, i["code"])),
    "retrait": (_lie, NOM, lambda c, t, i: services.supprimer_participant(c, i["id_inscription"])),
    "suppression_lie": (_lie, NOM, lambda c, t, i: services.supprimer_tournoi(c, t)),
    "suppression_libre": (_libre, LIBRE, lambda c, t, i: services.supprimer_tournoi(c, t)),
    "effacer": (_libre, LIBRE, lambda c, t, i: gagnant.effacer(c, t)),
    "corriger": (_libre, LIBRE, lambda c, t, i: gagnant.enregistrer(c, t, nom="Autre")),
    "vider": (_libre, LIBRE, lambda c, t, i: gagnant.enregistrer(c, t)),
    "purge": (_libre, LIBRE, lambda c, t, i: gagnant.purger(c, "toutes", REF)),
    "formation": (_libre, LIBRE, lambda c, t, i: formation._vider_base_tournoi(c)),
}


@pytest.mark.parametrize("geste", EFFACEMENTS)
def test_efface_sur_les_octets_base_ouverte(conn, geste):
    """`conn` reste ouverte : le journal d'écriture ne disparaît pas de lui-même."""
    preparer, nom, effacer = EFFACEMENTS[geste]
    t, ins = preparer(conn)
    assert nom.encode() in _octets(conn)
    autre = _connexion()
    try:
        effacer(autre, t, ins)
        assert nom.encode() not in _octets(conn)
    finally:
        autre.close()


@pytest.mark.parametrize("geste", EFFACEMENTS)
def test_contre_epreuve_le_journal_d_ecriture(conn, geste, monkeypatch):
    """Sans la troncature, le nom effacé reste lisible dans le journal : la mesure le voit."""
    for module in (services, gagnant, formation):
        monkeypatch.setattr(module, "vider_le_journal_d_ecriture", lambda c: True)
    preparer, nom, effacer = EFFACEMENTS[geste]
    t, ins = preparer(conn)
    effacer(conn, t, ins)
    assert nom.encode() in _octets(conn)


def _remanier(c, t):
    """Le travail ordinaire entre la saisie et l'effacement : des lignes modifiées, déplacées."""
    for n in range(40):
        services.modifier_tournoi(c, t, nom="Tournoi " + "x" * (n * 53 % 900))
        services.creer_tournoi(c, "y" * (n * 37 % 700))


@pytest.mark.parametrize("secure", [True, False])
def test_les_copies_laissees_par_une_modification(conn, secure):
    """
    `secure_delete` au SEUL moment d'effacer ne suffit pas : chaque modification de la
    ligne laisse une copie du nom dans l'espace libre. D'où le réglage sur toute
    connexion (`models.PRAGMAS`) ; sans lui (contre-épreuve), une copie survit.
    """
    c = _connexion()
    try:
        assert c.execute("PRAGMA secure_delete").fetchone()[0] == 1
        if not secure:
            c.execute("PRAGMA secure_delete = OFF")
        t, _ = _libre(c)
        _remanier(c, t)
        c.execute("PRAGMA secure_delete = ON")
        assert gagnant.purger(c, "toutes", REF) == 1
        assert (LIBRE.encode() in _octets(conn)) is not secure
    finally:
        c.close()


def test_un_lecteur_en_cours_ne_bloque_pas_l_effacement(conn):
    t, ins = _lie(conn)
    lecteur = _connexion()
    try:
        lecteur.execute("BEGIN")
        lecteur.execute("SELECT * FROM creneaux").fetchall()
        debut = datetime.now()
        services.desinscrire(conn, ins["code"])
        assert datetime.now() - debut < timedelta(seconds=5)
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 15000
        lecteur.rollback()
    finally:
        lecteur.close()
    assert gagnant.lire(conn, t) is None
    # Le geste suivant vide le journal (ou la fermeture de la dernière connexion).
    assert creneaux.vider_le_journal_d_ecriture(conn)
    assert NOM.encode() not in _octets(conn)


def test_empeche_par_un_lecteur_la_fermeture_vide_le_journal(conn):
    """Ce que dit le guide : la trace part quand plus rien ne tient la base ouverte."""
    t, ins = _lie(conn)
    lecteur = _connexion()
    lecteur.execute("BEGIN")
    lecteur.execute("SELECT * FROM creneaux").fetchall()
    services.desinscrire(conn, ins["code"])
    assert NOM.encode() in _octets(conn)                     # témoin : le lecteur gênait
    lecteur.close()
    conn.close()
    assert NOM.encode() not in _octets(conn)


def _bases_de_l_archive(zip_octets) -> bytes:
    with zipfile.ZipFile(io.BytesIO(zip_octets)) as z:
        return z.read("tournoi.db")


def test_sauvegarde_avant_et_apres_et_restauration(conn, tmp_path):
    t, _ = _libre(conn)
    avant = sauvegarde.creer_zip_sauvegarde()
    assert LIBRE.encode() in _bases_de_l_archive(avant)
    assert gagnant.purger(conn, "toutes", REF) == 1
    assert LIBRE.encode() not in _bases_de_l_archive(sauvegarde.creer_zip_sauvegarde())
    conn.close()
    fichier = tmp_path / "avant.zip"
    fichier.write_bytes(avant)
    sauvegarde.restaurer_zip_sauvegarde(fichier)
    c = _connexion()
    try:
        assert gagnant.lire(c, t)["nom"] == LIBRE       # le guide le dit
    finally:
        c.close()


# ===========================================================================
# Saisir
# ===========================================================================
@pytest.mark.parametrize("etat", ETATS_OUVERTS)
@pytest.mark.parametrize("lie", [True, False])
@pytest.mark.parametrize("terminer", [True, False])
def test_saisir_dans_chaque_etat(benevole, visiteur, conn, etat, lie, terminer):
    t = _tournoi(conn, etat)
    corps = {"inscrit": str(_inscrits(conn, t)[0]), "nom": ""} if lie else {"nom": LIBRE}
    if terminer:
        corps["terminer"] = "1"
    r = benevole.post(f"/tournoi/{t}/gagnant", data=corps, follow_redirects=False)
    assert r.status_code == 303
    fini = terminer and etat != "termine"
    assert r.headers["location"] == (
        f"/tournoi/{t}/gerer?gagnant=enregistre{'_termine' if fini else ''}#gagnant")
    assert _etat(conn, t) == ("termine" if terminer else etat)
    page = benevole.get(r.headers["location"]).text
    assert "Gagnant enregistré" in page and ("tournoi terminé" in page) == fini
    publique = visiteur.get(f"/tournoi/{t}").text
    assert (NOM if lie else LIBRE) in publique
    # Terminer un tournoi annoncé ne publie pas sa liste : le gagnant seul.
    if etat == "annonce" and terminer:
        assert "Yolande-La-Discrete" not in publique


def test_le_jeton_est_exige(visiteur, conn):
    t = _tournoi(conn)
    assert visiteur.post(f"/tournoi/{t}/gagnant", data={"nom": LIBRE}).status_code == 403
    assert _colonnes(conn, t) == (None, None)
    gagnant.enregistrer(conn, t, nom=LIBRE)
    assert visiteur.post(f"/tournoi/{t}/gagnant/effacer").status_code == 403
    assert gagnant.lire(conn, t)["nom"] == LIBRE
    for chemin in ("/admin/palmares", "/admin/palmares/purger?grain=toutes"):
        assert visiteur.get(chemin, follow_redirects=False).status_code in (302, 303)
    visiteur.post("/admin/palmares/purger", data={"grain": "toutes", "confirmation": "oui"})
    assert gagnant.lire(conn, t)["nom"] == LIBRE


def test_un_jeton_benevole_ne_purge_pas(benevole, conn):
    t = _tournoi(conn)
    gagnant.enregistrer(conn, t, nom=LIBRE)
    r = benevole.post("/admin/palmares/purger", data={"grain": "toutes", "confirmation": "oui"},
                      follow_redirects=False)
    assert r.status_code in (302, 303) and gagnant.lire(conn, t)


def _formulaires(page):
    """[(action, {champ: valeur})] des formulaires, cases cochées et options choisies."""
    trouves = []
    for action, corps in re.findall(r'<form method="post" action="([^"]+)"[^>]*>(.*?)</form>',
                                    page, re.S):
        champs = {}
        for balise in re.findall(r"<input[^>]*>", corps):
            a = dict(re.findall(r'(\w+)="([^"]*)"', balise))
            if a.get("type") != "checkbox" or " checked" in balise:
                champs[a["name"]] = html.unescape(a.get("value", ""))
        for nom, options in re.findall(r'<select[^>]*name="(\w+)".*?>(.*?)</select>', corps, re.S):
            choisi = re.search(r'<option value="([^"]*)" selected', options)
            champs[nom] = choisi.group(1) if choisi else ""
        trouves.append((action, champs))
    return trouves


def _du_gagnant(page, t):
    return [c for a, c in _formulaires(page) if a == f"/tournoi/{t}/gagnant"]


@pytest.mark.parametrize("etat", ["annule", "brouillon"])
@pytest.mark.parametrize("lie", [True, False])
def test_refus_d_etat_et_sortie_en_un_tap(benevole, conn, etat, lie):
    t = _tournoi(conn)
    _amener(conn, t, etat)
    corps = {"inscrit": str(_inscrits(conn, t)[0])} if lie else {"nom": LIBRE}
    corps["terminer"] = "1"
    r = benevole.post(f"/tournoi/{t}/gagnant", data=corps)
    assert r.status_code == 409
    assert _colonnes(conn, t) == (None, None) and _etat(conn, t) == etat
    assert html.escape(gagnant.REFUS[etat], quote=False) in r.text.replace("&#39;", "'")
    (renvoi,) = _du_gagnant(r.text, t)
    assert renvoi["publier"] == "1" and (NOM if lie else LIBRE) in r.text
    # En un tap : le bouton renvoie la saisie, le tournoi redevient public, tout s'écrit.
    r = benevole.post(f"/tournoi/{t}/gagnant", data=renvoi, follow_redirects=False)
    assert r.status_code == 303 and _etat(conn, t) == "termine"
    assert gagnant.lire(conn, t)["nom"] == (NOM if lie else LIBRE)


def test_sortie_d_un_lance_annule_retrouve_son_deroule(benevole, conn):
    t = _tournoi(conn, "lance")
    services.annuler_tournoi(conn, t)
    r = benevole.post(f"/tournoi/{t}/gagnant", data={"nom": LIBRE})
    assert "Rétablir le tournoi et enregistrer" in r.text
    benevole.post(f"/tournoi/{t}/gagnant", data=_du_gagnant(r.text, t)[0])
    assert _etat(conn, t) == "lance" and gagnant.lire(conn, t)["nom"] == LIBRE


def test_sortie_d_un_brouillon_annule_par_import(benevole, visiteur, conn):
    t = _tournoi(conn, "brouillon")
    conn.execute("UPDATE creneaux SET etat = 'annule', jamais_public = 1")
    conn.commit()
    r = benevole.post(f"/tournoi/{t}/gagnant", data={"nom": LIBRE})
    assert r.status_code == 409 and "Annoncer au public et enregistrer" in r.text
    assert visiteur.get(f"/tournoi/{t}").status_code == 404
    benevole.post(f"/tournoi/{t}/gagnant", data=_du_gagnant(r.text, t)[0])
    assert _etat(conn, t) == "annonce" and LIBRE in visiteur.get("/palmares").text


def test_une_saisie_fausse_ne_change_aucun_etat(conn):
    """« Rétablir et enregistrer » avec une saisie refusée : le tournoi reste annulé."""
    t = _tournoi(conn)
    services.annuler_tournoi(conn, t)
    for saisie in ({"nom": "x" * 41}, {"id_inscription": 999}, {"nom": "a", "id_inscription": 1}):
        assert not gagnant.enregistrer(conn, t, publier=True, terminer=True, **saisie)["ok"]
        assert _etat(conn, t) == "annule"
    assert gagnant.enregistrer(conn, t, publier=True, nom="a")["ok"]         # témoin


@pytest.mark.parametrize("etat", ["brouillon", "annule"])
def test_les_pages_des_etats_fermes_ne_proposent_pas_la_saisie(benevole, conn, etat):
    t = _tournoi(conn)
    _amener(conn, t, etat)
    page = benevole.get(f"/tournoi/{t}/gerer").text
    assert _du_gagnant(page, t) == [] and "Le gagnant se saisit une fois le tournoi" in page


@pytest.mark.parametrize("raison, corps, temoin", [
    ("long", {"nom": "é" * 41}, {"nom": "é" * 40}),
    ("inscrit_absent", {"inscrit": "999999"}, None),
    ("inscrit_absent", {"inscrit": "abc"}, None),
    ("inscrit_absent", {"inscrit": "9" * 400}, None),
])
def test_refus_de_saisie(benevole, conn, raison, corps, temoin):
    t = _tournoi(conn)
    gagnant.enregistrer(conn, t, nom=LIBRE)
    corps = {**corps, "avec_gagnant": "1", "terminer": "1"}
    r = benevole.post(f"/tournoi/{t}/gagnant", data=corps)
    assert r.status_code == 400 and 'id="gagnant-erreur"' in r.text
    assert 'aria-invalid="true" autofocus' in r.text and "gagnant-erreur" in r.text
    assert _colonnes(conn, t) == (LIBRE, None) and _etat(conn, t) == "annonce"
    if raison == "long":                              # la saisie refusée est gardée
        assert _du_gagnant(r.text, t)[0]["nom"] == corps["nom"]
    bon = temoin or {"inscrit": str(_inscrits(conn, t)[0])}
    benevole.post(f"/tournoi/{t}/gagnant", data={**corps, **bon})
    assert _colonnes(conn, t) != (LIBRE, None)


def test_deux_reponses_a_la_fois_et_le_choix_en_un_tap(benevole, conn):
    t = _tournoi(conn)
    i = str(_inscrits(conn, t)[0])
    r = benevole.post(f"/tournoi/{t}/gagnant", data={"inscrit": i, "nom": LIBRE, "terminer": "1"})
    assert r.status_code == 400 and _colonnes(conn, t) == (None, None)
    lie, libre = _du_gagnant(r.text, t)
    assert (lie["inscrit"], lie["nom"]) == (i, "") and (libre["inscrit"], libre["nom"]) == ("", LIBRE)
    benevole.post(f"/tournoi/{t}/gagnant", data=libre)
    assert _colonnes(conn, t) == (LIBRE, None)
    benevole.post(f"/tournoi/{t}/gagnant", data=lie)
    assert _colonnes(conn, t) == (None, int(i))


def test_deux_reponses_dont_un_inscrit_inconnu_garde_le_formulaire(benevole, conn):
    t = _tournoi(conn)
    r = benevole.post(f"/tournoi/{t}/gagnant", data={"inscrit": "999", "nom": LIBRE})
    assert r.status_code == 400 and _colonnes(conn, t) == (None, None)
    assert any(f.get("nom") == LIBRE for f in _du_gagnant(r.text, t))


def test_vide_efface_seulement_si_la_page_montrait_un_gagnant(benevole, conn):
    t = _tournoi(conn)
    page_ancienne = _du_gagnant(benevole.get(f"/tournoi/{t}/gerer").text, t)[0]
    assert "avec_gagnant" not in page_ancienne
    gagnant.enregistrer(conn, t, nom=LIBRE)                  # un collègue, entre-temps
    r = benevole.post(f"/tournoi/{t}/gagnant", data=page_ancienne, follow_redirects=False)
    assert r.headers["location"].endswith("?gagnant=rien#gagnant")
    assert gagnant.lire(conn, t)["nom"] == LIBRE and _etat(conn, t) == "annonce"
    page = benevole.get(f"/tournoi/{t}/gerer").text
    assert "Enregistrer sans nom ni inscrit choisi efface le gagnant." in page
    renvoi = {**_du_gagnant(page, t)[0], "nom": "   "}
    r = benevole.post(f"/tournoi/{t}/gagnant", data=renvoi, follow_redirects=False)
    assert r.headers["location"].endswith("?gagnant=efface#gagnant")
    assert _colonnes(conn, t) == (None, None)
    assert _etat(conn, t) == "annonce"                       # effacer ne termine pas


@pytest.mark.parametrize("etat", [*ETATS_OUVERTS, "annule", "brouillon"])
def test_effacer_dans_tout_etat(benevole, conn, etat):
    t = _tournoi(conn, etat if etat in ETATS_OUVERTS else "annonce")
    gagnant.enregistrer(conn, t, nom=LIBRE)
    if etat not in ETATS_OUVERTS:
        _amener(conn, t, etat)
    assert f'action="/tournoi/{t}/gagnant/effacer"' in benevole.get(f"/tournoi/{t}/gerer").text
    benevole.post(f"/tournoi/{t}/gagnant/effacer")
    assert _colonnes(conn, t) == (None, None) and _etat(conn, t) == etat


def test_consigne_et_champ_relies(benevole, conn):
    t = _tournoi(conn)
    page = benevole.get(f"/tournoi/{t}/gerer").text.replace("&#39;", "'")
    assert f'id="gagnant-consigne">{gagnant.CONSIGNE}</p>' in page
    champ = re.search(r'<input type="text" id="gagnant-nom".*?>', page, re.S).group(0)
    assert 'aria-describedby="gagnant-consigne"' in champ and 'maxlength="40"' in champ
    assert 'name="terminer" value="1" checked' in page


def test_nettoyage():
    assert gagnant.nettoyer("  A\t\n B\x00‮C ") == "A B C"
    assert gagnant.nettoyer("Été 👩‍👧 ✨") == "Été 👩‍👧 ✨"
    assert gagnant.nettoyer(None) == ""


def test_inconnu_ou_pas_un_tournoi(benevole, conn):
    e = programme.creer_element(conn, "Atelier")
    for i in (e, 9999):
        for suite in ("", "/effacer"):
            r = benevole.post(f"/tournoi/{i}/gagnant{suite}", data={"nom": LIBRE},
                              follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"] == "/tournois"
    assert _colonnes(conn, e) == (None, None)


# ===========================================================================
# Course entre désinscription et saisie
# ===========================================================================
def test_desinscription_juste_avant_la_saisie(benevole, conn):
    t, ins = _lie(conn)
    gagnant.effacer(conn, t)
    page = _du_gagnant(benevole.get(f"/tournoi/{t}/gerer").text, t)[0]
    services.desinscrire(conn, ins["code"])
    r = benevole.post(f"/tournoi/{t}/gagnant",
                      data={**page, "inscrit": str(ins["id_inscription"])})
    assert r.status_code == 400 and NOM not in r.text
    assert _colonnes(conn, t) == (None, None)


@pytest.mark.parametrize("rang", range(6))
def test_course_desinscription_et_saisie(conn, rang):
    t, ins = _lie(conn)
    gagnant.effacer(conn, t)
    depart, erreurs = threading.Barrier(2), []

    def jouer(geste):
        c = _connexion()
        try:
            depart.wait()
            geste(c)
        except Exception as e:              # noqa: BLE001 — toute erreur est un échec
            erreurs.append(e)
        finally:
            c.close()
    fils = [threading.Thread(target=jouer, args=(g,)) for g in (
        lambda c: services.desinscrire(c, ins["code"]),
        lambda c: gagnant.enregistrer(c, t, id_inscription=ins["id_inscription"]))]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    assert erreurs == [] and _colonnes(conn, t) == (None, None)
    creneaux.vider_le_journal_d_ecriture(conn)
    assert NOM.encode() not in _octets(conn)


def test_l_etat_se_relit_sous_le_verrou(conn, monkeypatch):
    """Une annulation glissée entre la lecture et l'écriture n'est plus possible."""
    t = _tournoi(conn)
    vrai, vus = services.get_tournoi, []

    def lire(c, i):
        vus.append(c.in_transaction)
        return vrai(c, i)
    monkeypatch.setattr(services, "get_tournoi", lire)
    gagnant.enregistrer(conn, t, nom=LIBRE)
    assert vus and all(vus)


# ===========================================================================
# Scoring : proposer, signaler
# ===========================================================================
def _jouer(conn, mode, n=4, ex_aequo=False):
    t = services.creer_tournoi(conn, "T " + mode, date_heure=_dans(30))
    for i in range(n):
        services.ajouter_participant(conn, t, f"J{i}")
    services.changer_etat(conn, t, "annonce")
    assert services.lancer_tournoi(conn, t, mode, 1)["ok"]
    ids = _inscrits(conn, t)
    if mode == "high_score":
        services.enregistrer_scores_high_score(
            conn, t, {p: (10 if i == 1 or (ex_aequo and i == 2) else i) for i, p in enumerate(ids)})
        return t, ids[1]
    while True:
        r = services.ronde_courante(conn, t)
        for m in services.rencontres_de_ronde(conn, t, r):
            res = "a" if m["participant_a"] == ids[0] or m["participant_b"] != ids[0] else "b"
            services.enregistrer_resultats_suisse(
                conn, t, r, {m["id_rencontre"]: "nul" if ex_aequo else res})
        if mode == "round_robin":
            for k in range(1, r):
                for m in services.rencontres_de_ronde(conn, t, k):
                    res = "b" if m["participant_b"] == ids[0] else "a"
                    services.enregistrer_resultats_suisse(
                        conn, t, k, {m["id_rencontre"]: "nul" if ex_aequo else res})
            break
        if mode != "elimination" or not services.generer_tour_suivant(conn, t)["ok"]:
            break
    return t, ids[0]


@pytest.mark.parametrize("mode", list(services.MODES_SCORING))
def test_le_premier_est_propose_jamais_enregistre(benevole, conn, mode):
    t, premier = _jouer(conn, mode, n=2 if mode == "ronde_suisse" else 4)
    page = benevole.get(f"/tournoi/{t}/gerer").text
    assert _du_gagnant(page, t)[0]["inscrit"] == str(premier)
    assert "Premier du classement, proposé" in page
    assert _colonnes(conn, t) == (None, None)
    services.changer_etat(conn, t, "termine")                # terminer n'enregistre rien
    assert _colonnes(conn, t) == (None, None)
    assert gagnant.contexte(conn, services.get_tournoi(conn, t))["propose"] == premier


@pytest.mark.parametrize("mode", ["high_score", "ronde_suisse", "round_robin"])
def test_ex_aequo_rien_de_preselectionne(benevole, conn, mode):
    t, _ = _jouer(conn, mode, ex_aequo=True)
    page = benevole.get(f"/tournoi/{t}/gerer").text
    assert _du_gagnant(page, t)[0]["inscrit"] == "" and "ex aequo au classement" in page


@pytest.mark.parametrize("mode", ["ronde_suisse", "round_robin", "elimination"])
def test_un_meneur_provisoire_n_est_pas_propose(conn, mode):
    t = _tournoi(conn, "lance", inscrits=4, mode=mode)
    m = services.rencontres_de_ronde(conn, t, 1)[0]
    services.enregistrer_resultats_suisse(conn, t, 1, {m["id_rencontre"]: "a"})
    assert gagnant.premiers(conn, services.get_tournoi(conn, t)) == []


def test_annonce_et_high_score_sans_score_ne_proposent_rien(conn):
    for etat in ("annonce", "inscriptions", "lance"):
        t = _tournoi(conn, etat)
        assert gagnant.premiers(conn, services.get_tournoi(conn, t)) == []


@pytest.mark.parametrize("lie", [True, False])
def test_corriger_un_score_ne_change_pas_le_gagnant_mais_le_signale(benevole, conn, lie):
    t, premier = _jouer(conn, "high_score")
    gagnant.enregistrer(conn, t, **({"id_inscription": premier} if lie else {"nom": "j1"}))
    avant = _colonnes(conn, t)
    phrase = "Le classement donne un autre premier"
    assert phrase not in benevole.get(f"/tournoi/{t}/gerer").text
    benevole.post(f"/tournoi/{t}/scores", data={f"score_{_inscrits(conn, t)[3]}": "99"})
    assert _colonnes(conn, t) == avant
    assert phrase in benevole.get(f"/tournoi/{t}/gerer").text


# ===========================================================================
# Montrer : chaque état, chaque écran
# ===========================================================================
# Lot creneaux-6d : l'écran de salle n'en est plus, il projette le gagnant du jour ; ses
# règles ont leurs tests (`test_ecran_salle_creneaux.py`).
ECRANS_MUETS = ("/", "/grille", "/programme", "/tournois")


@pytest.mark.parametrize("etat", [*ETATS_OUVERTS, "annule", "brouillon"])
@pytest.mark.parametrize("lie", [True, False])
def test_chaque_etat_chaque_ecran(visiteur, conn, etat, lie):
    t = _tournoi(conn, etat if etat in ETATS_OUVERTS else "annonce")
    gagnant.enregistrer(conn, t, **({"id_inscription": _inscrits(conn, t)[0]} if lie
                                    else {"nom": LIBRE}))
    if etat not in ETATS_OUVERTS:
        _amener(conn, t, etat)
    nom, montre = NOM if lie else LIBRE, etat in ETATS_OUVERTS
    r = visiteur.get(f"/tournoi/{t}")
    assert ("Gagnant :" in r.text) == montre
    if not montre:
        assert nom not in r.text
    assert (r.headers.get("x-robots-tag") == "noindex") == montre
    r = visiteur.get("/palmares")
    assert r.status_code == 200 and (nom in r.text) == montre
    assert ("Aucun gagnant pour le moment." in r.text) == (not montre)
    for ecran in ECRANS_MUETS + (f"/tournoi/{t}/agenda.ics",):
        assert nom not in visiteur.get(ecran).text, ecran


def test_les_ecrans_muets_le_sont_aussi_pour_un_benevole(benevole, client, conn):
    t = _tournoi(conn)
    gagnant.enregistrer(conn, t, nom=LIBRE)
    for ecran in (*ECRANS_MUETS, "/programme/gestion", "/creneaux/publier", "/stats",
                  f"/creneaux/{t}/modifier", "/tombola"):
        assert LIBRE not in benevole.get(ecran).text, ecran
    assert LIBRE not in str(vues.seances(conn, modules={"tournois", "programme"}, benevole=True))
    assert LIBRE not in str(services.bilan_periode(conn)) + str(services.get_tournoi(conn, t))
    r = client.get("/admin/creneaux/trame.xlsx")
    assert r.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert LIBRE.encode() not in b"".join(z.read(n) for n in z.namelist())


def test_palmares_ordre_nuit_jeu_titre(visiteur, conn):
    def creer(nom, local, jeu=None):
        t = services.creer_tournoi(conn, nom, jeu=jeu,
                                   date_heure=local_vers_utc_iso(local) if local else None)
        services.changer_etat(conn, t, "annonce")
        gagnant.enregistrer(conn, t, nom="G " + nom)
        return t
    creer("Nuit", "2026-11-15T00:30")
    creer("Soir", "2026-11-14T22:00", jeu="Jeu-Du-Soir")
    creer("Matin", "2026-11-15T10:00")
    creer("Sans", None)
    avant = creer("Illisible", None)
    conn.execute("UPDATE creneaux SET date_heure = 'demain' WHERE id_creneau = ?", (avant,))
    conn.commit()
    jours = gagnant.palmares(conn, REF)
    assert [(j["label"], [t["titre"] for t in j["tournois"]]) for j in jours] == [
        ("Samedi 14 novembre", ["Soir", "Nuit"]), ("Dimanche 15 novembre", ["Matin"]),
        ("Sans date", ["Illisible", "Sans"])]
    c = __import__("app.db", fromlist=["x"]).get_connection()
    pret.ecrire_parametre(c, "evenement_date", "2026-11-14")
    c.commit()
    c.close()
    page = visiteur.get("/palmares").text
    assert "00:30" in page and "22:00 · Jeu-Du-Soir" in page


def test_nuit_du_changement_d_heure(conn):
    """2 h 30 existe deux fois : c'est l'instant qui ordonne."""
    for nom, utc in (("Seconde", "2026-10-25T01:30:00+00:00"),
                     ("Premiere", "2026-10-25T00:30:00+00:00")):
        t = services.creer_tournoi(conn, nom, date_heure=utc)
        services.changer_etat(conn, t, "annonce")
        gagnant.enregistrer(conn, t, nom="G")
    (jour,) = gagnant.palmares(conn, date(2026, 10, 24))
    assert [t["titre"] for t in jour["tournois"]] == ["Premiere", "Seconde"]
    assert [t["heure"] for t in jour["tournois"]] == ["02:30", "02:30"]


def _a_la_date(conn, jour, nom):
    t = services.creer_tournoi(conn, "Coupe",
                               date_heure=local_vers_utc_iso(f"{jour.isoformat()}T15:00"))
    services.changer_etat(conn, t, "annonce")
    gagnant.enregistrer(conn, t, nom=nom)
    return t


@pytest.mark.parametrize("ecart, dedans", [(-31, False), (-30, True), (0, True), (400, True)])
def test_edition_en_cours(conn, ecart, dedans):
    _a_la_date(conn, REF + timedelta(days=ecart), LIBRE)
    assert bool(gagnant.palmares(conn, REF)) == dedans
    assert gagnant.compter(conn, REF) == {"passees": int(not dedans), "en_cours": int(dedans),
                                          "toutes": 1}


def test_edition_passee_hors_du_palmares_mais_sur_sa_page(visiteur, conn):
    """Ce que disent le guide et la page du bureau."""
    t = _a_la_date(conn, datetime.now(FUSEAU_LOCAL).date() - timedelta(days=300), LIBRE)
    assert LIBRE not in visiteur.get("/palmares").text
    assert LIBRE in visiteur.get(f"/tournoi/{t}").text


def test_sans_date_d_evenement_les_anciens_ne_sont_pas_publics(visiteur, conn):
    c = __import__("app.db", fromlist=["x"]).get_connection()
    c.execute("DELETE FROM parametres WHERE cle = 'evenement_date'")
    c.commit()
    c.close()
    aujourd_hui = datetime.now(FUSEAU_LOCAL).date()
    _a_la_date(conn, aujourd_hui - timedelta(days=300), "Gagnant-D-Avant")
    _a_la_date(conn, aujourd_hui - timedelta(days=2), "Gagnant-D-Ici")
    page = visiteur.get("/palmares").text
    assert "Gagnant-D-Avant" not in page and "Gagnant-D-Ici" in page
    # Témoin : c'est bien la borne qui masque, pas la donnée qui manque.
    assert len(gagnant.palmares(conn, aujourd_hui - timedelta(days=300))) == 2


@pytest.mark.parametrize("etat, code_visiteur", [("tous", 200), ("discret", 200),
                                                 ("benevoles", 403), ("desactive", 404)])
def test_palmares_suit_le_module_tournois(visiteur, benevole, conn, etat, code_visiteur):
    t = _tournoi(conn)
    gagnant.enregistrer(conn, t, nom=LIBRE)
    _regler("programme", "desactive")
    _regler("tournois", etat)
    r = visiteur.get("/palmares")
    assert r.status_code == code_visiteur and (LIBRE in r.text) == (code_visiteur == 200)
    assert benevole.get("/palmares").status_code == (404 if etat == "desactive" else 200)
    r = benevole.post(f"/tournoi/{t}/gagnant", data={"nom": "Autre"}, follow_redirects=False)
    assert (r.status_code == 303) == (etat != "desactive")


def test_liens_et_entetes(visiteur, benevole, conn):
    assert 'href="/palmares"' in visiteur.get("/tournois").text
    # Pas de lien dans le contenu de l'accueil ; le menu, lui, porte
    # « Palmarès » sous la visibilité des tournois (série menu, lot 1).
    accueil = visiteur.get("/").text.split('id="contenu"')[1].split("<footer")[0]
    assert 'href="/palmares"' not in accueil
    r = visiteur.get("/palmares")
    assert r.headers["x-robots-tag"] == "noindex" and r.headers["cache-control"] == "no-store"


HOSTILE = "<script>alert(1)</script>\"'"


def test_titre_et_pseudo_hostiles(visiteur, benevole, bureau, conn):
    t = services.creer_tournoi(conn, HOSTILE, date_heure=_dans(30))
    services.changer_etat(conn, t, "annonce")
    p = services.ajouter_participant(conn, t, HOSTILE)
    for corps in ({"nom": HOSTILE}, {"inscrit": str(p["id_inscription"])}):
        benevole.post(f"/tournoi/{t}/gagnant", data=corps)
        for page in (visiteur.get("/palmares"), visiteur.get(f"/tournoi/{t}"),
                     benevole.get(f"/tournoi/{t}/gerer"), bureau.get("/admin/palmares"),
                     benevole.post(f"/tournoi/{t}/gagnant", data={"nom": HOSTILE, **corps})):
            assert page.status_code in (200, 400) and "<script>alert(1)" not in page.text
        assert html.escape(HOSTILE, quote=False)[:20] in visiteur.get("/palmares").text


# ===========================================================================
# Journal, adresses, logs, messages d'erreur
# ===========================================================================
def test_nom_absent_du_journal_des_adresses_et_des_logs(benevole, bureau, conn, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    t = _tournoi(conn)
    i = str(_inscrits(conn, t)[0])
    adresses = []

    def post(chemin, **corps):
        r = benevole.post(chemin, data=corps, follow_redirects=False)
        adresses.extend([str(r.request.url), r.headers.get("location", "")])
        return r
    post(f"/tournoi/{t}/gagnant", nom=LIBRE)
    post(f"/tournoi/{t}/gagnant", inscrit=i)
    post(f"/tournoi/{t}/gagnant", nom=LIBRE, inscrit=i)
    post(f"/tournoi/{t}/gagnant", nom=LIBRE * 5)
    post(f"/tournoi/{t}/gagnant", inscrit=LIBRE)
    services.annuler_tournoi(conn, t)
    post(f"/tournoi/{t}/gagnant", nom=LIBRE)
    post(f"/tournoi/{t}/gagnant", nom=LIBRE, publier="1", terminer="1")
    post(f"/tournoi/{t}/gagnant/effacer")
    post(f"/tournoi/{t}/gagnant", nom=LIBRE)
    bureau.post("/admin/palmares/purger", data={"grain": "toutes", "confirmation": "oui"})
    lignes = [l for l in journal.lire(limite=200)] if hasattr(journal, "lire") else []
    import os
    from pathlib import Path
    brut = "".join(p.read_text() for p in Path(os.environ["JOURNAL_PATH"]).parent.glob("journal*"))
    for action in ("tournoi_gagnant_enregistre", "tournoi_gagnant_efface", "gagnants_purges",
                   "annule", "long", "deux", "inscrit_absent"):
        assert action in brut, action
    err = capfd.readouterr()
    for source in (brut, str(lignes), unquote(" ".join(adresses)), caplog.text, err.out, err.err,
                   " ".join(gagnant.REFUS.values())):
        assert LIBRE not in source and NOM not in source


# ===========================================================================
# Purge par le bureau, clôture
# ===========================================================================
@pytest.fixture
def trois(conn):
    """Un gagnant d'une édition passée, deux de l'édition en cours dont un annulé."""
    jour = datetime.now(FUSEAU_LOCAL).date()
    passee = _a_la_date(conn, jour - timedelta(days=365), "Gagnant-Passe")
    ici = _a_la_date(conn, jour, "Gagnant-Ici")
    annule = _a_la_date(conn, jour, "Gagnant-Annule")
    services.annuler_tournoi(conn, annule)
    return passee, ici, annule


@pytest.mark.parametrize("grain, restent", [("passees", (1, 2)), ("en_cours", (0,)),
                                            ("toutes", ())])
def test_purge_par_grain(bureau, conn, trois, grain, restent):
    lie = _tournoi(conn, "lance")
    services.enregistrer_scores_high_score(conn, lie, {_inscrits(conn, lie)[0]: 7})
    gagnant.enregistrer(conn, lie, id_inscription=_inscrits(conn, lie)[0])
    def contenu():
        return [tuple(r) for table in ("inscriptions", "rencontres")
                for r in conn.execute(f"SELECT * FROM {table} ORDER BY 1")]
    avant, etats = contenu(), [_etat(conn, t) for t in trois]
    nombre = {"passees": 1, "en_cours": 3, "toutes": 4}[grain]
    page = bureau.get(f"/admin/palmares/purger?grain={grain}").text
    assert f"<strong>{nombre} gagnant" in page and "les inscriptions et les" in page
    assert not any(n in page for n in ("Gagnant-Passe", "Gagnant-Ici", "Gagnant-Annule", NOM))
    # Sans la case : rien, la confirmation revient.
    r = bureau.post("/admin/palmares/purger", data={"grain": grain})
    assert r.status_code == 400 and gagnant.compter(conn, REF)["toutes"] == 4
    r = bureau.post("/admin/palmares/purger", data={"grain": grain, "confirmation": "oui"})
    assert f"{nombre} gagnant" in r.text
    for rang, t in enumerate(trois):
        assert (_colonnes(conn, t) != (None, None)) == (rang in restent)
    assert (_colonnes(conn, lie) == (None, None)) == (grain != "passees")
    assert contenu() == avant and [_etat(conn, t) for t in trois] == etats
    if grain == "toutes":
        assert b"Gagnant-" not in _octets(conn)


def test_purge_grain_inconnu(bureau, conn, trois):
    for grain in ("", "tout", "passees OR 1"):
        r = bureau.post("/admin/palmares/purger", data={"grain": grain, "confirmation": "oui"},
                        follow_redirects=False)
        assert r.status_code == 303
        assert bureau.get("/admin/palmares/purger", params={"grain": grain},
                          follow_redirects=False).status_code == 303
        assert gagnant.purger(conn, grain, REF) == 0
    assert gagnant.compter(conn, REF)["toutes"] == 3


def test_purge_atteint_ce_qui_n_est_pas_montre(conn):
    """Même sur une ligne qui n'est plus un tournoi (base retouchée)."""
    t = _tournoi(conn)
    gagnant.enregistrer(conn, t, nom=LIBRE)
    conn.execute("UPDATE creneaux SET est_tournoi = 0, etat_tournoi = NULL")
    conn.commit()
    assert gagnant.purger(conn, "toutes", REF) == 1 and _colonnes(conn, t) == (None, None)


def test_page_du_bureau_et_module_desactive(bureau, conn, trois):
    _regler("tournois", "desactive")
    page = bureau.get("/admin/palmares").text
    assert "1 gagnant, sortis" in page and "pas effacés" in page
    assert "Purger les éditions passées (1)" in page and "Tout purger (3)" in page
    assert "Gagnant-" not in page
    assert 'href="/admin/palmares"' in bureau.get("/admin").text
    bureau.post("/admin/palmares/purger", data={"grain": "toutes", "confirmation": "oui"})
    page = bureau.post("/admin/palmares/purger", data={"grain": "toutes", "confirmation": "oui"}).text
    assert "aucun gagnant à effacer" in page and "/admin/palmares/purger" not in page


def test_la_cloture_rappelle_sans_effacer(bureau, conn, trois):
    r = bureau.post("/admin/cloturer-prets", data={"confirmation": "oui"})
    assert "3 gagnants de tournoi restent en base" in r.text and "Gagnant-Ici" not in r.text
    assert gagnant.compter(conn, REF)["toutes"] == 3
    gagnant.purger(conn, "toutes", REF)
    page = bureau.post("/admin/cloturer-prets", data={"confirmation": "oui"}).text
    # Le message de clôture seul (première carte), sans les tuiles du tableau
    # de bord, où « Gagnants des tournois » est une entrée (lot admin-1).
    assert "gagnant" not in page.split("<main")[1].split('id="adm-gerer"')[0].lower()


def test_la_cloture_ne_depend_pas_de_la_base_des_tournois(bureau, monkeypatch):
    from app.routes import admin
    def panne(*a):
        raise sqlite3.OperationalError("base illisible")
    monkeypatch.setattr(admin.gagnant, "compter", panne)
    assert bureau.post("/admin/cloturer-prets", data={"confirmation": "oui"}).status_code == 200


# ===========================================================================
# Genre, import, formation
# ===========================================================================
@pytest.mark.parametrize("lie", [True, False])
def test_decocher_tournoi_avec_un_gagnant(benevole, conn, lie):
    t = _tournoi(conn, inscrits=1 if lie else 0)
    gagnant.enregistrer(conn, t, **({"id_inscription": _inscrits(conn, t)[0]} if lie
                                    else {"nom": LIBRE}))
    c = fiche.lire_creneau(conn, t)
    s = fiche.saisie_depuis_creneau(conn, c)
    s.est_tournoi = False
    assert "est_tournoi" in fiche.enregistrer(conn, t, s).erreurs
    assert fiche.lire_creneau(conn, t)["est_tournoi"] == 1 and gagnant.lire(conn, t)
    if not lie:
        r = benevole.post(f"/creneaux/{t}/modifier", data={"titre": "X"})
        assert r.status_code == 400 and LIBRE not in r.text
        assert "a un gagnant enregistré" in r.text
        gagnant.effacer(conn, t)                              # témoin
        assert fiche.enregistrer(conn, t, s).devenu_element


def test_decocher_se_verifie_sous_le_verrou(conn, monkeypatch):
    t = _tournoi(conn, inscrits=0)
    vrai, vus = fiche.verifier, []
    monkeypatch.setattr(fiche, "verifier",
                        lambda c, *a, **k: (vus.append(c.in_transaction), vrai(c, *a, **k))[1])
    fiche.enregistrer(conn, t, fiche.saisie_depuis_creneau(conn, fiche.lire_creneau(conn, t)))
    assert vus == [True]


def test_un_reimport_ne_touche_pas_au_gagnant(client, conn):
    t = _tournoi(conn, inscrits=0, date_heure=local_vers_utc_iso("2026-11-14T14:00"))
    gagnant.enregistrer(conn, t, nom=LIBRE)
    page = _deposer(client, _xlsx([f"C{t}", "oui", "Nouveau titre", "samedi 14/11/2026", "15:00", "16:00"],
                                  entetes=("Réf", "Tournoi", "Titre", "Jour", "Début", "Fin"))).text
    assert LIBRE not in page
    r = _confirmer(client, page)
    assert fiche.lire_creneau(conn, t)["intitule"] == "Nouveau titre", r.text[:500]
    assert _colonnes(conn, t) == (LIBRE, None)


def test_formation_gagnants_fictifs(conn):
    t, _ = _libre(conn)
    formation.peupler_tournoi(conn)
    assert LIBRE.encode() not in _octets(conn)
    jours = gagnant.palmares(conn, datetime.now(FUSEAU_LOCAL).date())
    noms = {x["gagnant"] for j in jours for x in j["tournois"]}
    assert len(noms) == 2
    assert noms <= set(formation._PSEUDOS) | {e for e, _ in formation._EQUIPES}
    deux = [_colonnes(conn, r[0]) for r in conn.execute(
        "SELECT id_creneau FROM creneaux WHERE gagnant IS NOT NULL "
        "OR id_inscription_gagnante IS NOT NULL")]
    assert sorted(a is None for a, _ in deux) == [False, True]


def test_le_nom_ne_se_lit_et_ne_s_ecrit_que_dans_son_module():
    """Ni la grille, ni les exports, ni les statistiques ne nomment la colonne."""
    from tests.test_branchement_creneaux import RACINE, _chaines_de_code
    permis = {"app/tournoi/gagnant.py", "app/tournoi/models.py", "app/tournoi/fiche.py"}
    fautifs = []
    for fichier in (RACINE / "app").rglob("*.py"):
        chemin = str(fichier.relative_to(RACINE))
        for texte in _chaines_de_code(fichier):
            if re.search(r"\b(SELECT|INSERT|UPDATE|DELETE)\b", texte) \
                    and re.search(r"\b(gagnant|id_inscription_gagnante)\b", texte) \
                    and chemin not in permis:
                fautifs.append((chemin, texte[:60]))
    assert fautifs == []
