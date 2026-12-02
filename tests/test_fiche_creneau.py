"""
Fiche courte d'un créneau (lot creneaux-3) : créer, modifier et dupliquer un
tournoi ou un élément du programme en un écran.

Couvre : création et modification par la fiche pour les deux genres (chaque
champ relu par les services), fin après minuit, lieu rattaché ou libre, format
Équipes ↔ tournoi par équipes, la case « C'est un tournoi » cochée et décochée,
la duplication en chaîne, les redirections des anciennes adresses, les anciens
POST équivalents à la fiche, chaque refus (saisie gardée, `aria-invalid`), la
visibilité à deux clés, la garde du jeton, le journal et des pages publiques
identiques à valeurs égales.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta

import pytest

from app import modules
from app.services import FUSEAU_LOCAL
from app.tournoi import fiche, programme
from app.tournoi import services as tournoi_services


# ---------------------------------------------------------------------------
# Fixtures et aides
# ---------------------------------------------------------------------------
@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "pret.db"))
    monkeypatch.setenv("TOURNOI_DATABASE_PATH", str(tmp_path / "tournoi.db"))
    monkeypatch.setenv("PLANNING_DATABASE_PATH", str(tmp_path / "planning.db"))
    monkeypatch.delenv("PRET_TOKEN", raising=False)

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


def _tconn():
    from app.tournoi import db as tdb
    return tdb.get_connection()


def _creneau(id_creneau: int) -> dict:
    conn = _tconn()
    try:
        return fiche.lire_creneau(conn, id_creneau)
    finally:
        conn.close()


def _id_de(reponse) -> int:
    """Identifiant du créneau dans l'adresse de redirection de la fiche."""
    m = re.search(r"/creneaux/(\d+)/", reponse.headers["location"])
    assert m, reponse.headers["location"]
    return int(m.group(1))


def _creer(client, **champs) -> int:
    r = client.post("/creneaux/nouveau", data=champs, follow_redirects=False)
    assert r.status_code == 303, r.text[:400]
    return _id_de(r)


def _regler(module: str, etat: str) -> None:
    from app import db
    conn = db.get_connection()
    try:
        modules.ecrire_etat_module(conn, module, etat)
        conn.commit()
    finally:
        conn.close()


def _lieu(nom: str) -> int:
    conn = _tconn()
    try:
        return programme.creer_entree(conn, "lieux", nom)
    finally:
        conn.close()


def _type(nom: str) -> int:
    conn = _tconn()
    try:
        return programme.creer_type(conn, nom)
    finally:
        conn.close()


def _id_public(nom: str) -> int:
    conn = _tconn()
    try:
        return next(p["id_public"] for p in programme.lister_publics(conn) if p["nom"] == nom)
    finally:
        conn.close()


def _local(dans_minutes: int) -> str:
    """Valeur `datetime-local` à `dans_minutes` minutes de maintenant, à la minute."""
    dt = datetime.now(FUSEAU_LOCAL).replace(second=0, microsecond=0) + timedelta(minutes=dans_minutes)
    return dt.strftime("%Y-%m-%dT%H:%M")


def _lignes_journal(chemin) -> list[dict]:
    if not chemin.exists():
        return []
    return [json.loads(l) for l in chemin.read_text(encoding="utf-8").splitlines() if l.strip()]


# ===========================================================================
# Créer et modifier, les deux genres : chaque champ relu par les services
# ===========================================================================
def test_creer_un_tournoi_par_la_fiche_chaque_champ(client):
    id_lieu = _lieu("Scène")
    id_type = _type("Compétition")
    ados = _id_public("Ados")
    tid = _creer(client, jeu="Azul", titre="Coupe des familles", id_type=str(id_type),
                 format="equipes", description="Deux manches.",
                 date_heure="2026-11-28T14:00", fin="15:30", lieu="scène",
                 joueurs_max="16", boites="4", age="10+", publics=[str(ados)],
                 est_tournoi="1", inscription_en_ligne="1", taille_equipe="2")
    conn = _tconn()
    try:
        t = tournoi_services.get_tournoi(conn, tid)
        c = fiche.lire_creneau(conn, tid)
        publics = [p["id_public"] for p in programme.publics_element(conn, tid)]
    finally:
        conn.close()
    assert (t["nom"], t["jeu"], t["age"], t["duree_min"], t["nb_places"],
            t["emplacement"], t["inscription_en_ligne"], t["par_equipes"],
            t["taille_equipe"], t["etat"]) == (
        "Coupe des familles", "Azul", "10+", 90, 16, "Scène", 1, 1, 2, "brouillon")
    assert t["date_heure"] == "2026-11-28T13:00:00+00:00"   # 14 h à Paris, UTC+1
    assert (c["est_tournoi"], c["format"], c["boites"], c["id_type"], c["description"],
            c["id_lieu"], c["lieu_libre"], c["etat"], c["etat_tournoi"]) == (
        1, "equipes", 4, id_type, "Deux manches.", id_lieu, None, "brouillon", "prevu")
    assert publics == [ados]


def test_creer_un_element_par_la_fiche_chaque_champ(client):
    id_type = _type("Atelier")
    eid = _creer(client, jeu="", titre="Atelier peinture", id_type=str(id_type),
                 format="initiation", description="Pinceaux fournis.",
                 date_heure="2026-11-28T10:00", fin="11:00", lieu="Buvette",
                 joueurs_max="8", boites="", age="8+")
    conn = _tconn()
    try:
        e = programme.get_element(conn, eid)
        c = fiche.lire_creneau(conn, eid)
    finally:
        conn.close()
    assert (e["intitule"], e["description"], e["id_type"], e["duree_min"], e["lieu"],
            e["jauge"], e["etat"]) == (
        "Atelier peinture", "Pinceaux fournis.", id_type, 60, "Buvette", 8, "brouillon")
    assert (c["est_tournoi"], c["jeu"], c["format"], c["age"], c["boites"],
            c["inscription_en_ligne"], c["par_equipes"], c["etat_tournoi"]) == (
        0, None, "initiation", "8+", None, 0, 0, None)


def test_modifier_par_la_fiche_les_deux_genres(client):
    tid = _creer(client, jeu="Azul", est_tournoi="1", inscription_en_ligne="1")
    eid = _creer(client, titre="Loto")
    r = client.post(f"/creneaux/{tid}/modifier", data={
        "jeu": "Azul", "titre": "", "date_heure": "2026-11-29T10:00", "fin": "12:00",
        "joueurs_max": "12", "boites": "3", "est_tournoi": "1"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/creneaux/{tid}/modifier?fait=modifie"
    r = client.post(f"/creneaux/{eid}/modifier", data={
        "titre": "Grand loto", "date_heure": "2026-11-29T15:00", "fin": "16:00",
        "age": "tout public"}, follow_redirects=False)
    assert r.status_code == 303
    t, e = _creneau(tid), _creneau(eid)
    assert (t["intitule"], t["duree_min"], t["joueurs_max"], t["boites"],
            t["inscription_en_ligne"]) == ("Azul", 120, 12, 3, 0)   # case décochée
    assert (e["intitule"], e["duree_min"], e["age"], e["est_tournoi"]) == (
        "Grand loto", 60, "tout public", 0)
    # La fiche pré-remplie relit chaque champ.
    page = client.get(f"/creneaux/{tid}/modifier").text
    assert 'name="jeu" value="Azul"' in page and 'name="titre" value=""' in page
    assert 'value="2026-11-29T10:00"' in page and 'value="12:00"' in page
    assert "Modifier le tournoi" in page
    page = client.get(f"/creneaux/{eid}/modifier").text
    # Un élément sans jeu : son intitulé revient dans « Titre », pas dans « Jeu ».
    assert 'name="jeu" value=""' in page and 'name="titre" value="Grand loto"' in page
    assert "Modifier l&#39;élément du programme" in page


def test_apres_enregistrement_la_fiche_dit_ce_qui_est_fait(client):
    tid = _creer(client, jeu="Azul", est_tournoi="1", date_heure="2026-11-28T14:00", fin="15:00")
    page = client.get(f"/creneaux/{tid}/modifier?fait=cree").text
    assert "Tournoi créé." in page
    assert "Du samedi 28 novembre à 14:00 au samedi 28 novembre à 15:00." in page
    assert f'href="/tournoi/{tid}/gerer">Gérer le tournoi' in page
    # Un `fait` inconnu n'affiche rien : le texte ne vient jamais de l'adresse.
    assert "créé." not in client.get(f"/creneaux/{tid}/modifier?fait=pirate").text


# ===========================================================================
# Fin après minuit, lieu rattaché ou libre
# ===========================================================================
def test_fin_plus_tot_que_le_debut_se_comprend_le_lendemain(client):
    tid = _creer(client, jeu="Loups-garous", est_tournoi="1",
                 date_heure="2026-11-28T22:00", fin="01:30")
    assert _creneau(tid)["duree_min"] == 210
    page = client.get(f"/creneaux/{tid}/modifier").text
    assert "Fin enregistrée : dimanche 29 novembre à 01:30." in page


def test_fin_la_nuit_du_passage_a_l_heure_d_hiver(client):
    # Nuit du 24 au 25 octobre 2026 : à 3 h, il est 2 h. De 23 h à 3 h : 5 heures.
    eid = _creer(client, titre="Nuit du jeu", date_heure="2026-10-24T23:00", fin="03:00")
    assert _creneau(eid)["duree_min"] == 300


def test_lieu_rattache_ou_libre(client):
    id_lieu = _lieu("Scène")
    a = _creer(client, titre="A", lieu="  SCÈNE ")
    b = _creer(client, titre="B", lieu="Sous le préau")
    ca, cb = _creneau(a), _creneau(b)
    assert (ca["id_lieu"], ca["lieu_libre"]) == (id_lieu, None)
    assert (cb["id_lieu"], cb["lieu_libre"]) == (None, "Sous le préau")
    page = client.get("/creneaux/nouveau").text
    assert '<datalist id="lieux-actifs">' in page and '<option value="Scène">' in page


# ===========================================================================
# Format Équipes ↔ tournoi par équipes
# ===========================================================================
def test_format_equipes_fait_un_tournoi_par_equipes_et_inversement(client):
    tid = _creer(client, jeu="Codenames", est_tournoi="1", format="equipes",
                 taille_equipe="4", inscription_en_ligne="1")
    conn = _tconn()
    try:
        t = tournoi_services.get_tournoi(conn, tid)
    finally:
        conn.close()
    assert (t["par_equipes"], t["taille_equipe"]) == (1, 4)
    client.post(f"/creneaux/{tid}/modifier", data={
        "jeu": "Codenames", "est_tournoi": "1", "format": "un_contre_un"})
    c = _creneau(tid)
    assert (c["format"], c["par_equipes"], c["taille_equipe"]) == ("un_contre_un", 0, None)
    # L'inscription publique suit : plus de membres demandés.
    page = client.get(f"/creneaux/{tid}/modifier").text
    assert '<option value="un_contre_un" selected>1 contre 1</option>' in page


def test_ancienne_case_par_equipes_ne_perd_pas_un_autre_format(client):
    tid = _creer(client, jeu="Échecs", est_tournoi="1", format="un_contre_un")
    client.post(f"/tournoi/{tid}/editer", data={"jeu": "Échecs"})   # case « par équipes » vide
    assert _creneau(tid)["format"] == "un_contre_un"
    client.post(f"/tournoi/{tid}/editer", data={"jeu": "Échecs", "par_equipes": "on",
                                                  "taille_equipe": "2"})
    c = _creneau(tid)
    assert (c["format"], c["par_equipes"], c["taille_equipe"]) == ("equipes", 1, 2)


# ===========================================================================
# Cocher et décocher « C'est un tournoi »
# ===========================================================================
def _publics_visibles() -> set[str]:
    """Intitulés que voient les listes publiques (programme et tournois)."""
    conn = _tconn()
    try:
        return ({e["intitule"] for e in programme.lister_elements(conn)}
                | {t["nom"] for t in tournoi_services.lister_tournois(conn)})
    finally:
        conn.close()


def test_element_publie_devenu_tournoi_reste_public(client):
    eid = _creer(client, titre="Blind test", date_heure=_local(60), fin="")
    client.post(f"/programme/{eid}/etat", data={"etat": "publie"})
    assert _publics_visibles() == {"Blind test"}
    # Avant d'enregistrer, la fiche dit où il sera.
    page = client.get(f"/creneaux/{eid}/modifier").text
    assert "Devenu tournoi, il reste public" in page
    assert 'aria-describedby="est_tournoi-publie"' in page

    r = client.post(f"/creneaux/{eid}/modifier", data={
        "titre": "Blind test", "date_heure": _local(60), "est_tournoi": "1",
        "inscription_en_ligne": "1"}, follow_redirects=False)
    assert r.status_code == 303
    c = _creneau(eid)
    assert (c["est_tournoi"], c["etat"], c["etat_tournoi"]) == (1, "publie", "prevu")
    conn = _tconn()
    try:
        assert tournoi_services.compter_inscriptions(conn, eid) == 0
    finally:
        conn.close()
    # Annoncé : il reste dans les listes publiques (arbitrage 24)…
    assert _publics_visibles() == {"Blind test"}
    # … et la fiche le dit après enregistrement, avec l'ouverture en un tap.
    page = client.get(f"/creneaux/{eid}/modifier?fait=modifie").text
    assert "Ce tournoi est annoncé" in page
    assert f'action="/tournoi/{eid}/etat"' in page and "Ouvrir les inscriptions" in page
    client.post(f"/tournoi/{eid}/etat", data={"etat": "inscriptions"})
    assert _publics_visibles() == {"Blind test"}
    # L'ancienne adresse publique suit le genre.
    r = client.get(f"/programme/{eid}", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == f"/tournoi/{eid}"


def test_element_brouillon_devenu_tournoi_reste_brouillon(client):
    eid = _creer(client, titre="Quiz")
    client.post(f"/creneaux/{eid}/modifier", data={"titre": "Quiz", "est_tournoi": "1"})
    c = _creneau(eid)
    assert (c["est_tournoi"], c["etat"], c["etat_tournoi"]) == (1, "brouillon", "prevu")
    # Devenu tournoi, son intitulé reste dans « Titre » (il n'a pas de jeu).
    page = client.get(f"/creneaux/{eid}/modifier").text
    assert 'name="jeu" value=""' in page and 'name="titre" value="Quiz"' in page
    client.post(f"/creneaux/{eid}/modifier", data={"titre": "Quiz", "est_tournoi": "1"})
    assert (_creneau(eid)["intitule"], _creneau(eid)["jeu"]) == ("Quiz", None)


def test_decocher_un_tournoi_avec_inscrits_est_refuse(client):
    tid = _creer(client, jeu="Azul", est_tournoi="1", inscription_en_ligne="1")
    conn = _tconn()
    try:
        tournoi_services.ajouter_participant(conn, tid, "Pseudo1")
    finally:
        conn.close()
    page = client.get(f"/creneaux/{tid}/modifier").text
    assert "1 inscrit :" in page
    r = client.post(f"/creneaux/{tid}/modifier", data={
        "jeu": "Azul modifié", "age": "12+"})    # case décochée
    assert r.status_code == 400
    assert "Ce tournoi a 1 inscrit : il reste un tournoi, la case est recochée." in r.text
    assert f'href="/tournoi/{tid}/gerer">Gérer le tournoi' in r.text
    assert "retirez d&#39;abord les inscrits" in r.text
    assert re.search(r'id="est_tournoi"[^>]*checked[^>]*aria-invalid="true"', r.text, re.S)
    assert 'name="jeu" value="Azul modifié"' in r.text and 'value="12+"' in r.text
    c = _creneau(tid)
    assert (c["est_tournoi"], c["intitule"]) == (1, "Azul")   # rien n'est écrit


def test_decocher_un_tournoi_sans_inscrit_en_fait_un_element(client):
    tid = _creer(client, jeu="Azul", est_tournoi="1", inscription_en_ligne="1",
                 format="equipes", taille_equipe="2")
    r = client.post(f"/creneaux/{tid}/modifier", data={"jeu": "Azul"}, follow_redirects=False)
    assert r.status_code == 303
    c = _creneau(tid)
    assert (c["est_tournoi"], c["etat_tournoi"], c["inscription_en_ligne"],
            c["par_equipes"], c["taille_equipe"]) == (0, None, 0, 0, None)
    r = client.get(f"/tournoi/{tid}", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == f"/programme/{tid}"


# ===========================================================================
# Dupliquer vite : la chaîne
# ===========================================================================
def test_duplication_en_chaine_quatre_copies(client):
    tid = _creer(client, jeu="Robo Ricochets", est_tournoi="1", inscription_en_ligne="1",
                 date_heure="2026-11-28T14:00", fin="14:45", lieu="Scène", boites="2")
    conn = _tconn()
    try:
        tournoi_services.changer_etat(conn, tid, "inscriptions")
        tournoi_services.ajouter_participant(conn, tid, "Pseudo1")
        # Les portes, que seul un futur lot écrira : jamais recopiées.
        conn.execute("UPDATE creneaux SET responsables = 'Camille', consigne_interne = 'clé', "
                     "gagnant = 'Pseudo1' WHERE id_creneau = ?", (tid,))
        conn.commit()
    finally:
        conn.close()

    page = client.get(f"/creneaux/{tid}/dupliquer").text
    assert 'value="2026-11-28T14:45"' in page          # le début suivant : début + durée
    copies = []
    debut = "2026-11-28T14:45"
    for _ in range(4):
        r = client.post(f"/creneaux/{tid}/dupliquer", data={"date_heure": debut},
                        follow_redirects=False)
        assert r.status_code == 303
        copie = int(re.search(r"copie=(\d+)", r.headers["location"]).group(1))
        copies.append(copie)
        page = client.get(r.headers["location"]).text
        assert "Copie créée en brouillon" in page
        assert f'href="/creneaux/{copie}/modifier"' in page
        debut = re.search(r'name="date_heure" value="([^"]+)"', page).group(1)
    assert debut == "2026-11-28T17:45"

    conn = _tconn()
    try:
        lignes = [fiche.lire_creneau(conn, c) for c in copies]
        inscrits = [tournoi_services.compter_inscriptions(conn, c) for c in copies]
    finally:
        conn.close()
    assert [fiche.heure_locale(l["date_heure"]) for l in lignes] == [
        "14:45", "15:30", "16:15", "17:00"]
    assert inscrits == [0, 0, 0, 0]
    for l in lignes:
        assert (l["intitule"], l["duree_min"], l["boites"], l["est_tournoi"],
                l["etat"], l["etat_tournoi"]) == ("Robo Ricochets", 45, 2, 1, "brouillon", "prevu")
        assert (l["responsables"], l["consigne_interne"], l["gagnant"]) == (None, None, None)


def test_dupliquer_un_element_nait_en_brouillon_avec_publics_et_jeux(client):
    familles = _id_public("Familles")
    eid = _creer(client, titre="Atelier", date_heure="2026-11-28T10:00", fin="11:00",
                 publics=[str(familles)])
    client.post(f"/programme/{eid}/etat", data={"etat": "publie"})
    conn = _tconn()
    try:
        conn.execute("INSERT INTO creneaux_jeux (id_creneau, reference_titre) VALUES (?, 'REF-1')",
                     (eid,))
        conn.commit()
    finally:
        conn.close()
    r = client.post(f"/creneaux/{eid}/dupliquer", data={"date_heure": "2026-11-29T10:00"},
                    follow_redirects=False)
    copie = int(re.search(r"copie=(\d+)", r.headers["location"]).group(1))
    conn = _tconn()
    try:
        e = programme.get_element(conn, copie)
        assert [p["id_public"] for p in programme.publics_element(conn, copie)] == [familles]
        assert programme.jeux_element(conn, copie) == ["REF-1"]
    finally:
        conn.close()
    assert (e["intitule"], e["etat"], e["duree_min"]) == ("Atelier", "brouillon", 60)


def test_dupliquer_debut_illisible_refuse_saisie_gardee(client):
    eid = _creer(client, titre="Atelier")
    r = client.post(f"/creneaux/{eid}/dupliquer", data={"date_heure": "samedi"})
    assert r.status_code == 400
    assert 'value="samedi"' in r.text and 'aria-invalid="true"' in r.text
    assert "Début illisible" in r.text


# ===========================================================================
# Anciennes adresses : GET redirigés, POST acceptés et équivalents
# ===========================================================================
@pytest.mark.parametrize("ancienne, nouvelle", [
    ("/tournoi/nouveau", "/creneaux/nouveau?tournoi=1"),
    ("/programme/nouveau", "/creneaux/nouveau"),
    ("/tournoi/7/editer", "/creneaux/7/modifier"),
    ("/programme/7/editer?retour=lieu%3DBar", "/creneaux/7/modifier?retour=lieu%3DBar"),
    ("/tournoi/7/dupliquer", "/creneaux/7/dupliquer"),
])
def test_anciens_get_rediriges(client, ancienne, nouvelle):
    r = client.get(ancienne, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == nouvelle


def test_points_d_entree_menent_a_la_fiche(client):
    tid = _creer(client, jeu="Azul", est_tournoi="1")
    eid = _creer(client, titre="Loto")
    assert 'href="/creneaux/nouveau?tournoi=1">+ Nouveau tournoi' in client.get("/tournois").text
    gestion = client.get("/programme/gestion").text
    assert 'href="/creneaux/nouveau">+ Nouvel élément' in gestion
    assert f'href="/creneaux/{eid}/modifier"' in gestion
    assert f'href="/creneaux/{eid}/dupliquer">Dupliquer' in gestion
    gerer = client.get(f"/tournoi/{tid}/gerer").text
    assert f'href="/creneaux/{tid}/modifier">Modifier les infos' in gerer
    assert f'href="/creneaux/{tid}/dupliquer">Dupliquer à un autre horaire' in gerer
    # Titres selon l'adresse d'arrivée.
    assert "<h1>Nouveau tournoi</h1>" in client.get("/creneaux/nouveau?tournoi=1").text
    assert "<h1>Nouvel élément du programme</h1>" in client.get("/creneaux/nouveau").text


def _sans_dates(c: dict) -> dict:
    return {k: v for k, v in c.items()
            if k not in ("id_creneau", "date_creation", "date_modification")}


def test_ancien_post_de_tournoi_equivaut_a_la_fiche(client):
    _lieu("Scène")
    r = client.post("/tournoi/nouveau", data={
        "jeu": "Azul", "titre": "Coupe", "age": "10+", "date_heure": "2026-11-28T14:00",
        "duree_min": "90", "nb_places": "8", "emplacement": "Scène",
        "inscription_en_ligne": "on", "par_equipes": "on", "taille_equipe": "2"},
        follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/gerer")
    ancien = int(r.headers["location"].split("/")[2])
    nouveau = _creer(client, jeu="Azul", titre="Coupe", age="10+",
                     date_heure="2026-11-28T14:00", fin="15:30", joueurs_max="8",
                     lieu="Scène", est_tournoi="1", inscription_en_ligne="1",
                     format="equipes", taille_equipe="2")
    assert _sans_dates(_creneau(ancien)) == _sans_dates(_creneau(nouveau))


def test_ancien_post_du_programme_equivaut_a_la_fiche(client):
    ados = _id_public("Ados")
    id_type = _type("Atelier")
    r = client.post("/programme/nouveau", data={
        "intitule": "Atelier", "description": "D", "id_type": str(id_type),
        "date_heure": "2026-11-28T10:00", "heure_fin": "2026-11-28T11:15",
        "lieu": "Buvette", "publics": [str(ados)], "jauge": "6"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/programme/gestion"
    conn = _tconn()
    try:
        ancien = max(e["id_element"] for e in programme.lister_elements(conn, inclure_brouillons=True))
    finally:
        conn.close()
    nouveau = _creer(client, titre="Atelier", description="D", id_type=str(id_type),
                     date_heure="2026-11-28T10:00", fin="11:15", lieu="Buvette",
                     publics=[str(ados)], joueurs_max="6")
    assert _sans_dates(_creneau(ancien)) == _sans_dates(_creneau(nouveau))


def test_ancien_post_d_edition_garde_les_champs_qu_il_ne_connait_pas(client):
    eid = _creer(client, jeu="Dixit", titre="Initiation Dixit", format="initiation",
                 boites="3", age="8+")
    client.post(f"/programme/{eid}/editer", data={"intitule": "Initiation Dixit (2)"})
    c = _creneau(eid)
    assert (c["intitule"], c["jeu"], c["format"], c["boites"], c["age"]) == (
        "Initiation Dixit (2)", "Dixit", "initiation", 3, "8+")


def test_ancien_post_refuse_affiche_la_fiche_saisie_gardee(client):
    eid = _creer(client, titre="Atelier", boites="3")
    r = client.post(f"/programme/{eid}/editer", data={"intitule": "  ", "jauge": "5"})
    assert r.status_code == 400 and "obligatoire" in r.text
    assert f'action="/creneaux/{eid}/modifier"' in r.text
    assert 'name="boites" min="1" inputmode="numeric"\n               value="3"' in r.text


# ===========================================================================
# Refus (POINT 5) : saisie gardée, champ marqué, focus sur le premier
# ===========================================================================
@pytest.mark.parametrize("champs, fautif, message", [
    ({"jeu": " ", "titre": ""}, "jeu", "Indiquez au moins le nom du jeu."),
    ({"jeu": "A", "date_heure": "2026-11-28T14:00", "fin": "14:00"}, "fin",
     "La fin est à la même heure que le début"),
    ({"jeu": "A", "date_heure": "le 28 vers 14h"}, "date_heure", "Début illisible"),
    ({"jeu": "A", "fin": "15:00"}, "fin", "Indiquez d&#39;abord le jour et l&#39;heure de début"),
    ({"jeu": "A", "fin": "midi"}, "fin", "Indiquez d&#39;abord"),
    ({"jeu": "A", "joueurs_max": "-3"}, "joueurs_max", "Joueurs max : un nombre entier, 1 ou plus"),
    ({"jeu": "A", "joueurs_max": "beaucoup"}, "joueurs_max", "laissez vide pour illimité"),
    ({"jeu": "A", "boites": "0"}, "boites", "Boîtes : un nombre entier, 1 ou plus"),
    ({"jeu": "A", "est_tournoi": "1", "format": "equipes", "taille_equipe": "-1"},
     "taille_equipe", "Membres par équipe : un nombre entier"),
    ({"jeu": "A", "est_tournoi": "1", "taille_equipe": "2"}, "format",
     "choisissez le format Équipes, ou videz"),
])
def test_chaque_refus_garde_la_saisie_et_marque_le_champ(client, champs, fautif, message):
    r = client.post("/creneaux/nouveau", data={**champs, "age": "témoin"})
    assert r.status_code == 400
    assert message in r.text
    assert 'value="témoin"' in r.text                       # la saisie est gardée
    assert re.search(rf'id="{fautif}"[^>]*aria-invalid="true"[^>]*'
                     rf'aria-describedby="{fautif}-erreur', r.text, re.S)
    assert re.search(rf'id="{fautif}"[^>]*autofocus', r.text, re.S)
    assert f'id="{fautif}-erreur"' in r.text
    assert "Rien n'est enregistré" in r.text
    conn = _tconn()
    try:
        assert conn.execute("SELECT COUNT(*) FROM creneaux").fetchone()[0] == 0
    finally:
        conn.close()


def test_le_premier_champ_fautif_seul_prend_le_focus(client):
    r = client.post("/creneaux/nouveau", data={"jeu": "", "boites": "0"})
    assert r.text.count(" autofocus") == 1
    assert re.search(r'id="jeu"[^>]*autofocus', r.text, re.S)
    assert re.search(r'id="boites"[^>]*aria-invalid="true"', r.text, re.S)


def test_membres_par_equipe_ignores_hors_tournoi(client):
    eid = _creer(client, titre="Atelier", taille_equipe="3")
    assert _creneau(eid)["taille_equipe"] is None


# ===========================================================================
# Visibilité : deux clés
# ===========================================================================
def test_visibilite_les_deux_modules_actifs(client):
    page = client.get("/creneaux/nouveau").text
    assert 'id="est_tournoi" name="est_tournoi"' in page and "Options du tournoi" in page


def test_visibilite_programme_desactive_case_cochee_et_fixe(client):
    eid = _creer(client, titre="Loto")
    _regler("programme", "desactive")
    page = client.get("/creneaux/nouveau").text
    assert "<h1>Nouveau tournoi</h1>" in page
    assert '<input type="hidden" name="est_tournoi" value="1">' in page
    assert "checked disabled" in page
    # Même sans la case postée, la fiche ne crée qu'un tournoi.
    tid = _creer(client, jeu="Azul")
    assert _creneau(tid)["est_tournoi"] == 1
    # Un élément existant ne s'ouvre pas par la fiche.
    assert "Module indisponible" in client.get(f"/creneaux/{eid}/modifier").text
    assert client.get(f"/creneaux/{eid}/dupliquer").status_code == 404


def test_visibilite_tournois_desactive_sans_case(client):
    tid = _creer(client, jeu="Azul", est_tournoi="1")
    _regler("tournois", "desactive")
    page = client.get("/creneaux/nouveau?tournoi=1").text
    assert "est_tournoi" not in page and "Options du tournoi" not in page
    eid = _creer(client, titre="Loto", est_tournoi="1")    # case forgée : ignorée
    assert _creneau(eid)["est_tournoi"] == 0
    r = client.get(f"/creneaux/{tid}/modifier")
    assert r.status_code == 404 and "Module indisponible" in r.text
    r = client.post(f"/creneaux/{tid}/modifier", data={"jeu": "X", "est_tournoi": "1"})
    assert r.status_code == 404 and _creneau(tid)["intitule"] == "Azul"


def test_visibilite_les_deux_desactives(client):
    _regler("programme", "desactive")
    _regler("tournois", "desactive")
    r = client.get("/creneaux/nouveau")
    assert r.status_code == 404 and "Module indisponible" in r.text
    assert client.post("/creneaux/nouveau", data={"jeu": "A"}).status_code == 404


def test_visibilite_benevoles_et_discret_n_ouvrent_rien_au_public(client, monkeypatch):
    _regler("programme", "discret")
    _regler("tournois", "benevoles")
    monkeypatch.setenv("PRET_TOKEN", "jeton-fiche-secret")
    assert client.get("/creneaux/nouveau").status_code == 403


# ===========================================================================
# Garde du jeton, journal, portes
# ===========================================================================
def test_la_fiche_exige_le_jeton(client, monkeypatch):
    eid = _creer(client, titre="Loto")
    monkeypatch.setenv("PRET_TOKEN", "jeton-fiche-secret")
    for url in ("/creneaux/nouveau", f"/creneaux/{eid}/modifier", f"/creneaux/{eid}/dupliquer"):
        assert client.get(url).status_code == 403, url
        assert client.post(url, data={"titre": "X"}).status_code == 403, url
    assert _creneau(eid)["intitule"] == "Loto"


def test_journal_selon_le_genre_apres_enregistrement(client, _journal_isole):
    tid = _creer(client, jeu="Azul", est_tournoi="1")
    eid = _creer(client, titre="Loto")
    client.post(f"/creneaux/{eid}/modifier", data={"titre": "Loto", "est_tournoi": "1"})
    client.post(f"/creneaux/{tid}/dupliquer", data={"date_heure": ""})
    lignes = [(l["module"], l["action"], l.get("ref")) for l in _lignes_journal(_journal_isole)]
    assert ("tournois", "tournoi_cree", str(tid)) in lignes
    assert ("programme", "programme_cree", str(eid)) in lignes
    # Un changement de genre : une modification du NOUVEAU genre.
    assert ("tournois", "tournoi_modifie", str(eid)) in lignes
    assert sum(1 for l in lignes if l[1] == "tournoi_cree") == 2


def test_la_fiche_n_ecrit_aucune_porte(client):
    """
    Lot creneaux-7 (raison du changement) : la fiche écrit désormais `responsables` et
    `consigne_interne`, mais SEULEMENT si la page les montrait (champ caché `interne`).
    Un envoi qui ne le porte pas (fiche ouverte avant la mise à jour) n'y touche pas ;
    `gagnant` ne s'écrit jamais par la fiche.
    """
    eid = _creer(client, titre="Loto", responsables="Camille", consigne_interne="clé",
                 gagnant="Pseudo1")
    c = _creneau(eid)
    assert (c["responsables"], c["consigne_interne"], c["gagnant"]) == (None, None, None)


def test_creneau_introuvable(client):
    r = client.get("/creneaux/999/modifier")
    assert r.status_code == 404 and "introuvable" in r.text


# ===========================================================================
# Pages publiques identiques à valeurs égales
# ===========================================================================
def _sans_identifiant(texte: str, id_creneau: int) -> str:
    texte = re.sub(rf"/(tournoi|programme)/{id_creneau}\b", r"/\1/N", texte)
    texte = re.sub(rf"(tournoi|programme)-{id_creneau}-", r"\1-N-", texte)
    return re.sub(r"DTSTAMP:\S+", "DTSTAMP:X", texte)


def test_tournoi_cree_par_la_fiche_s_affiche_comme_avant(client):
    debut = _local(30)
    r = client.post("/tournoi/nouveau", data={
        "jeu": "Azul", "age": "8+", "date_heure": debut, "duree_min": "60",
        "nb_places": "8", "emplacement": "Table 3", "inscription_en_ligne": "on"},
        follow_redirects=False)
    ancien = int(r.headers["location"].split("/")[2])
    fin = (datetime.fromisoformat(debut) + timedelta(minutes=60)).strftime("%H:%M")
    nouveau = _creer(client, jeu="Azul", age="8+", date_heure=debut, fin=fin,
                     joueurs_max="8", lieu="Table 3", est_tournoi="1", inscription_en_ligne="1")
    for t in (ancien, nouveau):
        client.post(f"/tournoi/{t}/etat", data={"etat": "inscriptions"})
    pages = {}
    for t in (ancien, nouveau):
        pages[t] = [_sans_identifiant(client.get(u).text, t)
                    for u in (f"/tournoi/{t}", f"/tournoi/{t}/agenda.ics")]
    assert pages[ancien] == pages[nouveau]
    liste = client.get("/tournois").text
    assert liste.count("Azul") == 2
    # L'écran de salle (panneau tournois actif par défaut) : deux lignes égales.
    a_venir = [x for x in client.get("/live/data").json()["tournois_a_venir"]
               if x["nom"] == "Azul"]
    assert len(a_venir) == 2 and a_venir[0] == a_venir[1]


def test_element_cree_par_la_fiche_s_affiche_comme_avant(client):
    client.post("/programme/nouveau", data={
        "intitule": "Atelier", "date_heure": "2026-11-28T10:00",
        "heure_fin": "2026-11-28T11:00", "lieu": "Buvette", "jauge": "6"})
    conn = _tconn()
    try:
        ancien = max(e["id_element"] for e in programme.lister_elements(conn, inclure_brouillons=True))
    finally:
        conn.close()
    nouveau = _creer(client, titre="Atelier", date_heure="2026-11-28T10:00", fin="11:00",
                     lieu="Buvette", joueurs_max="6")
    for e in (ancien, nouveau):
        client.post(f"/programme/{e}/etat", data={"etat": "publie"})
    pages = {e: [_sans_identifiant(client.get(u).text, e)
                 for u in (f"/programme/{e}", f"/programme/{e}/agenda.ics")]
             for e in (ancien, nouveau)}
    assert pages[ancien] == pages[nouveau]
