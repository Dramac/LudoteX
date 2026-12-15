"""
Les responsables d'une séance et sa consigne interne (lot creneaux-7, arbitrage 9).

Deux PORTES : des prénoms de bénévoles, lus par les bénévoles et le bureau, jamais par le
public, jamais journalisés, purgés par le bureau et effacés sur les octets. Visiteur et
bénévole sont de vrais clients, un JETON EST EN VIGUEUR (sans jeton, tout le monde est
bénévole et un test de « jamais public » ne prouverait rien). Chaque refus a son témoin :
le même envoi écrit quand la condition tombe.
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from datetime import datetime, time, timedelta, timezone
from html import unescape

import pytest
from openpyxl import load_workbook

from app import formation, sauvegarde
from app.services import FUSEAU_LOCAL
from app.tournoi import creneaux, fiche, gagnant, importation, interne, programme, services
from app.tournoi import db as tdb
from tests.test_import_programme import (  # noqa: F401 (fixtures réutilisées)
    _confirmer, _deposer, _xlsx, anonyme, client, conn)
from tests.test_tournoi_annule import benevole, visiteur  # noqa: F401 (fixtures)

RESP = "Responsable-Plante-QX7"
CONS = "Consigne-Plantee-QX7"
HOSTILE = "<script>alert('Resp')</script>"
AUJOURD_HUI = datetime.now(FUSEAU_LOCAL).date()


# ---------------------------------------------------------------------------
# Aides
# ---------------------------------------------------------------------------
def _dans(jours: float = 0, heures: float = 1) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=jours, hours=heures)).isoformat()


def _local(iso: str) -> str:
    return fiche.datetime_local(iso)


def _edition_du_jour() -> None:
    """
    Règle la date d'événement à AUJOURD'HUI, dans la base de prêt du test.

    Les séances de ces tests sont placées par rapport à l'horloge réelle
    (`_dans`), alors que la fixture partagée `anonyme` fige la date
    d'événement au 2026-11-14. L'édition en cours commence 30 jours avant
    elle (`trame.MARGE_EDITION`) : passé la mi-décembre 2026, une séance
    « d'il y a 60 jours » y tombait, et les comptes « en cours / passées »
    changeaient sans qu'aucun code n'ait bougé. Date et séances suivent ici la
    même horloge.
    """
    from app import db
    from app import services as pret

    c = db.get_connection()
    pret.ecrire_parametre(c, "evenement_date", datetime.now(FUSEAU_LOCAL).date().isoformat())
    c.commit()
    c.close()


def _seance(conn, titre="Initiation", tournoi=False, quand=None, publier=True, **portes) -> int:
    """Une séance publiée (un tournoi est annoncé), avec ses portes écrites par la fiche."""
    res = fiche.enregistrer(conn, None, fiche.Saisie(
        titre=titre, date_heure=_local(quand or _dans()), fin="", est_tournoi=tournoi,
        **{"responsables": RESP, "consigne_interne": CONS, **portes}))
    assert res.ok, res.erreurs
    if publier:
        if tournoi:
            services.changer_etat(conn, res.id_creneau, "annonce")
        else:
            programme.changer_etat(conn, res.id_creneau, "publie")
    return res.id_creneau


def _portes(conn, i):
    return tuple(conn.execute("SELECT responsables, consigne_interne FROM creneaux "
                              "WHERE id_creneau = ?", (i,)).fetchone())


def _octets(conn) -> bytes:
    chemin = tdb.get_database_path()
    wal = chemin.with_name(chemin.name + "-wal")
    return chemin.read_bytes() + (wal.read_bytes() if wal.exists() else b"")


def _fiche(c, i, **champs):
    """Envoie la fiche courte d'une séance enregistrée, champs remplacés."""
    with tdb.get_connection() as k:
        s = fiche.saisie_depuis_creneau(k, fiche.lire_creneau(k, i))
    donnees = {"jeu": s.jeu, "titre": s.titre, "date_heure": s.date_heure, "fin": s.fin,
               "est_tournoi": "1" if s.est_tournoi else "", "inscription_en_ligne": "1",
               "responsables": s.responsables, "consigne_interne": s.consigne_interne,
               "interne": "1", **champs}
    return c.post(f"/creneaux/{i}/modifier", data={k: v for k, v in donnees.items()
                                                   if v is not None}, follow_redirects=False)


def _dans_le_corps(r) -> str:
    """Le texte d'une réponse ; un classeur ou une archive : le texte de ses membres."""
    if r.content[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            return "".join(z.read(m).decode("utf-8", "replace") for m in z.namelist())
    return unescape(r.text)


# ===========================================================================
# 1. Écrire : la fiche courte
# ===========================================================================
def test_la_fiche_ecrit_nettoie_et_efface(benevole, conn):
    i = _seance(conn)
    assert _portes(conn, i) == (RESP, CONS)
    r = _fiche(benevole, i, responsables="  Alex\n et\tSam  ", consigne_interne="Clés\r\nau bar\x07")
    assert r.status_code == 303
    assert _portes(conn, i) == ("Alex et Sam", "Clés au bar")
    # Vide (ou blanc) = effacé.
    assert _fiche(benevole, i, responsables="   ", consigne_interne="").status_code == 303
    assert _portes(conn, i) == (None, None)


def test_une_creation_par_la_fiche_ecrit_les_portes(benevole, conn):
    r = benevole.post("/creneaux/nouveau", data={
        "titre": "Atelier", "date_heure": _local(_dans()), "interne": "1",
        "responsables": RESP, "consigne_interne": CONS}, follow_redirects=False)
    assert r.status_code == 303
    i = int(re.search(r"/creneaux/(\d+)/", r.headers["location"]).group(1))
    assert _portes(conn, i) == (RESP, CONS)


@pytest.mark.parametrize("colonne", interne.COLONNES)
def test_trop_long_refuse_saisie_gardee_temoin_a_la_borne(benevole, conn, colonne):
    i = _seance(conn)
    borne = interne.MAX[colonne]
    trop = "Q" * (borne + 1)
    r = _fiche(benevole, i, titre="Titre-Change", **{colonne: trop})
    assert r.status_code == 400
    page = r.text
    assert f'aria-invalid="true" aria-describedby="{colonne}-erreur {colonne}-aide"' in page
    assert f"{borne} caractères au plus" in page
    assert trop in page                                  # la saisie est gardée, dans le champ
    message = re.search(rf'id="{colonne}-erreur">([^<]*)<', page).group(1)
    assert "Q" * 20 not in message                       # le refus ne cite pas le texte
    assert "<details class=\"recherche fiche-options\" open>" in page
    assert fiche.lire_creneau(conn, i)["intitule"] == "Initiation"   # RIEN n'est écrit
    assert _portes(conn, i) == (RESP, CONS)
    # Témoin : à la borne, c'est écrit.
    assert _fiche(benevole, i, **{colonne: "Q" * borne}).status_code == 303
    assert interne.lire(conn, i)[colonne] == "Q" * borne


def test_une_fiche_sans_les_champs_ne_les_efface_pas(benevole, conn):
    """Une fiche ouverte avant la mise à jour n'a ni les champs ni le marqueur."""
    i = _seance(conn)
    assert _fiche(benevole, i, interne=None, responsables=None,
                  consigne_interne=None, titre="Autre").status_code == 303
    assert _portes(conn, i) == (RESP, CONS)
    assert fiche.lire_creneau(conn, i)["intitule"] == "Autre"
    # Témoin : avec le marqueur, des champs vides effacent.
    _fiche(benevole, i, responsables="", consigne_interne="")
    assert _portes(conn, i) == (None, None)


def test_les_anciens_formulaires_n_y_touchent_pas(benevole, conn):
    t = _seance(conn, tournoi=True)
    e = _seance(conn, titre="Café")
    benevole.post(f"/tournoi/{t}/editer", data={"titre": "Nouveau nom", "date_heure": "",
                                               "duree_min": ""})
    benevole.post(f"/programme/{e}/editer", data={"intitule": "Thé"})
    assert fiche.lire_creneau(conn, t)["intitule"] == "Nouveau nom"     # témoin : écrit
    assert fiche.lire_creneau(conn, e)["intitule"] == "Thé"
    assert _portes(conn, t) == _portes(conn, e) == (RESP, CONS)


def test_la_fiche_montre_repliee_avec_la_consigne_reliee(benevole, conn):
    i = _seance(conn)
    r = benevole.get(f"/creneaux/{i}/modifier")
    assert r.headers.get("cache-control") == "no-store"
    page = r.text
    assert "<summary>Responsables et consigne (renseignés)</summary>" in page
    assert '<details class="recherche fiche-options">' in page.split("Organisation interne")[1]
    for colonne in interne.COLONNES:
        assert f'aria-describedby="{colonne}-aide"' in page
        assert f'id="{colonne}-aide">{interne.CONSIGNES[colonne].replace(chr(39), "&#39;")}' in page
    assert "datalist" not in page.split("Organisation interne")[1]
    assert RESP in page and CONS in page
    # Une séance sans porte : rien à cacher, pas d'en-tête.
    j = _seance(conn, responsables="", consigne_interne="")
    r = benevole.get(f"/creneaux/{j}/modifier")
    assert "cache-control" not in r.headers and "(renseignés)" not in r.text


def test_nom_hostile_echappe_partout_ou_il_se_lit(benevole, conn):
    t = _seance(conn, tournoi=True, responsables=HOSTILE, consigne_interne=HOSTILE)
    e = _seance(conn, responsables=HOSTILE, consigne_interne=HOSTILE)
    for url in (f"/creneaux/{t}/modifier", f"/tournoi/{t}/gerer", "/programme/gestion",
                f"/creneaux/{e}/modifier"):
        page = benevole.get(url).text
        assert HOSTILE not in page, url
        assert "&lt;script&gt;alert(&#39;Resp&#39;)&lt;/script&gt;" in page, url


# ===========================================================================
# 2. Lire : où, pour qui
# ===========================================================================
def test_gestion_du_tournoi_et_du_programme_pour_les_benevoles(benevole, visiteur, conn):
    t = _seance(conn, tournoi=True)
    e = _seance(conn, titre="Café")
    r = benevole.get(f"/tournoi/{t}/gerer")
    assert RESP in r.text and CONS in r.text and r.headers["cache-control"] == "no-store"
    assert "Responsable(s) <small>(interne)</small>" in r.text
    r = benevole.get("/programme/gestion")
    assert RESP in r.text and r.headers["cache-control"] == "no-store"
    # Le visiteur n'y entre pas.
    for url in (f"/tournoi/{t}/gerer", "/programme/gestion", f"/creneaux/{e}/modifier"):
        assert visiteur.get(url).status_code == 403
    # Sans porte, la gestion ne change pas d'en-tête.
    interne.ecrire(conn, t, responsables=None, consigne_interne=None)
    assert "cache-control" not in benevole.get(f"/tournoi/{t}/gerer").headers


def _toutes_les_seances(conn) -> dict[str, int]:
    """Un tournoi et un élément dans chaque état public, plus un d'une édition passée."""
    ids = {"tournoi": _seance(conn, tournoi=True), "element": _seance(conn, titre="Café")}
    for etat in ("inscriptions", "lance"):
        t = _seance(conn, tournoi=True, titre=f"T-{etat}")
        services.changer_etat(conn, t, "inscriptions")
        services.ajouter_participant(conn, t, "Pseudo-Un")
        services.ajouter_participant(conn, t, "Pseudo-Deux")
        if etat == "lance":
            assert services.lancer_tournoi(conn, t, "high_score", 3, bo3=False)["ok"]
        ids[etat] = t
    ids["gagne"] = _seance(conn, tournoi=True, titre="T-gagne")
    gagnant.enregistrer(conn, ids["gagne"], nom="Gagnant-Public")
    ids["annule"] = _seance(conn, tournoi=True, titre="T-annule")
    services.annuler_tournoi(conn, ids["annule"])
    ids["passe"] = _seance(conn, titre="Vieux", quand=_dans(jours=-60))
    return ids


def _urls(ids: dict[str, int]) -> list[str]:
    """Toutes les adresses GET de l'application, paramètres remplis."""
    from app.main import app
    urls = []
    for route in app.routes:
        if "GET" not in (getattr(route, "methods", None) or ()):
            continue
        chemin = route.path
        if chemin in ("/admin/logout", "/openapi.json", "/docs", "/redoc",
                      "/docs/oauth2-redirect"):
            continue
        params = re.findall(r"{(\w+)(?::\w+)?}", chemin)
        valeurs = [ids.values()] if params and any(
            p in ("id_tournoi", "id_element", "id_creneau") for p in params) else [[1]]
        for v in valeurs[0]:
            url = re.sub(r"{(\w+)(?::\w+)?}", lambda m: str(v) if m.group(1) in (
                "id_tournoi", "id_element", "id_creneau") else "1", chemin)
            urls.append(url)
    return sorted(set(urls))


# Les seules pages qui les montrent, et à qui.
def _permises(ids) -> set[str]:
    seances = [ids["tournoi"], ids["element"], *(ids[k] for k in ("inscriptions", "lance",
                                                                 "gagne", "annule", "passe"))]
    return ({f"/creneaux/{i}/modifier" for i in seances}
            | {f"/tournoi/{i}/gerer" for i in seances} | {"/programme/gestion"})


@pytest.mark.parametrize("qui", ["visiteur", "benevole", "bureau"])
def test_aucune_autre_route_ne_les_montre(request, conn, qui, caplog):
    """
    Balaye TOUTES les routes GET (pas une liste écrite à la main), avec les identifiants
    des séances qui portent les noms. Les seules exceptions : la fiche, la gestion du
    tournoi et celle du programme, pour un bénévole ou le bureau ; et, pour le bureau, la
    trame et la sauvegarde (le guide le dit).
    """
    visiteur = request.getfixturevalue("visiteur")     # jeton en vigueur
    c = {"visiteur": visiteur, "benevole": request.getfixturevalue("benevole"),
         "bureau": request.getfixturevalue("client")}[qui]
    ids = _toutes_les_seances(conn)
    permises = set() if qui == "visiteur" else _permises(ids)
    if qui == "bureau":
        permises |= {"/admin/creneaux/trame.xlsx", "/admin/sauvegarde/export"}
    vues, montrent = 0, set()
    with caplog.at_level(logging.DEBUG):
        for url in _urls(ids):
            r = c.get(url, follow_redirects=False)
            corps = _dans_le_corps(r)
            vues += 1
            if url in permises:
                if RESP in corps:
                    montrent.add(url)
                continue
            assert RESP not in corps and CONS not in corps, (qui, url, r.status_code)
            assert RESP not in str(r.headers) and CONS not in str(r.headers), url
    assert vues > 150
    # Témoin : les pages permises les montrent bien (le balayage voit ce qu'il cherche) :
    # la fiche de chaque séance, la gestion de chaque TOURNOI, celle du programme.
    attendues = set() if qui == "visiteur" else (
        {f"/creneaux/{i}/modifier" for i in ids.values()}
        | {f"/tournoi/{ids[k]}/gerer" for k in ("tournoi", "inscriptions", "lance", "gagne",
                                                "annule")}
        | {"/programme/gestion"})
    if qui == "bureau":       # le fichier téléchargé les emporte : le guide le dit
        attendues |= {"/admin/creneaux/trame.xlsx", "/admin/sauvegarde/export"}
    assert montrent == attendues
    assert RESP not in caplog.text and CONS not in caplog.text


def test_grille_et_ecran_de_salle_meme_pour_un_benevole(benevole, conn):
    """Arbitrage : pas sur `/grille` (elle se projette et s'imprime), ni sur `/live`."""
    _toutes_les_seances(conn)
    for url in ("/grille", "/live", "/live/data", "/programme", "/tournois", "/palmares", "/"):
        r = benevole.get(url)
        assert r.status_code == 200, url
        assert RESP not in r.text and CONS not in r.text, url


# ===========================================================================
# 3. La trame et l'import
# ===========================================================================
def _trame(c):
    r = c.get("/admin/creneaux/trame.xlsx")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    ws = load_workbook(io.BytesIO(r.content))["Programme"]
    entetes = [x.value for x in ws[1]]
    return r.content, entetes, [[x.value for x in l] for l in ws.iter_rows(min_row=2)
                                if l[0].value]


def test_la_trame_porte_les_deux_colonnes_en_dernier(client, conn):
    i = _seance(conn)
    _, entetes, lignes = _trame(client)
    assert entetes[-2:] == ["Responsable(s)", "Consigne interne"]
    assert lignes[0][0] == f"C{i}" and lignes[0][-2:] == [RESP, CONS]
    page = client.get("/admin/creneaux/importer").text
    assert "le fichier téléchargé les\n    contient" in page


def _reimporter(client, contenu: bytes):
    r = _deposer(client, contenu)
    assert r.status_code == 200
    return r


def test_aller_retour_inchange(client, conn):
    i = _seance(conn)
    contenu, _, _ = _trame(client)
    r = _reimporter(client, contenu)
    assert "Il n'y a rien à importer" in unescape(_confirmer(client, r.text).text)
    assert _portes(conn, i) == (RESP, CONS)


def _modifier_trame(contenu: bytes, **cellules) -> bytes:
    wb = load_workbook(io.BytesIO(contenu))
    ws = wb["Programme"]
    col = {x.value: x.column for x in ws[1]}
    for libelle, valeur in cellules.items():
        # `cell(..., value=None)` ne vide pas une cellule : on affecte.
        ws.cell(row=2, column=col[libelle.replace("_", " ")]).value = valeur
    sortie = io.BytesIO()
    wb.save(sortie)
    return sortie.getvalue()


def test_cellule_videe_efface_comme_la_description(client, conn):
    """
    Arbitrage du lot : une cellule vide EFFACE, comme toute colonne présente (la
    Description en est le témoin : c'est la règle d'avant ce lot) ; une colonne ABSENTE
    garde ce qui est enregistré.
    """
    i = _seance(conn, description="Une description")
    conn.execute("UPDATE creneaux SET description = 'Une description' WHERE id_creneau = ?", (i,))
    conn.commit()
    contenu, _, _ = _trame(client)
    r = _reimporter(client, _modifier_trame(contenu, Description=None, **{
        "Responsable(s)": None}))
    visible = re.sub(r'value="[^"]*"', "", r.text)
    assert "Responsable(s) : effacé" in visible and CONS not in visible
    _confirmer(client, r.text)
    c = fiche.lire_creneau(conn, i)
    assert c["description"] is None                       # la règle d'avant
    assert _portes(conn, i) == (None, CONS)


def test_colonne_absente_garde_et_aperçu_sans_texte(client, conn):
    i = _seance(conn)
    r = _deposer(client, _xlsx([f"C{i}", "Autre titre", AUJOURD_HUI, time(23, 0), ""]))
    visible = re.sub(r'value="[^"]*"', "", r.text)
    assert "Responsable(s)" not in visible
    _confirmer(client, r.text)
    assert fiche.lire_creneau(conn, i)["intitule"] == "Autre titre"
    assert _portes(conn, i) == (RESP, CONS)


def test_ajoute_modifie_dans_l_apercu_jamais_le_texte(client, conn):
    i = _seance(conn, responsables="", consigne_interne="")
    contenu, _, _ = _trame(client)
    r = _reimporter(client, _modifier_trame(contenu, **{"Responsable(s)": "Nouveau-Prenom-Z",
                                                        "Consigne interne": CONS}))
    visible = re.sub(r'value="[^"]*"', "", r.text)
    assert "Responsable(s) : ajouté" in visible and "Consigne interne : ajouté" in visible
    assert "Nouveau-Prenom-Z" not in visible and CONS not in visible
    _confirmer(client, r.text)
    assert _portes(conn, i) == ("Nouveau-Prenom-Z", CONS)
    contenu, _, _ = _trame(client)
    r = _reimporter(client, _modifier_trame(contenu, **{"Responsable(s)": "Autre-Prenom"}))
    assert "Responsable(s) : modifié" in r.text and "Consigne interne :" not in r.text


def test_une_ligne_nouvelle_les_porte(client, conn):
    entetes = ("Réf", "Titre", "Jour", "Début", "Responsable(s)", "Consigne interne")
    r = _deposer(client, _xlsx(["", "Neuf", AUJOURD_HUI, time(23, 0), RESP, CONS],
                               entetes=entetes))
    assert "Responsable(s) : ajouté" in r.text
    _confirmer(client, r.text)
    i = conn.execute("SELECT id_creneau FROM creneaux").fetchone()[0]
    assert _portes(conn, i) == (RESP, CONS)


def test_trop_long_a_l_import_ligne_a_corriger_sans_le_texte(client, conn):
    i = _seance(conn)
    contenu, _, _ = _trame(client)
    trop = "Z" * (interne.MAX["responsables"] + 1)
    r = _reimporter(client, _modifier_trame(contenu, **{"Responsable(s)": trop}))
    assert "Lignes à corriger" in r.text
    message = re.search(r'id="l0-responsables-erreur">([^<]*)<', r.text).group(1)
    assert "200 caractères au plus" in message and "Z" * 10 not in message
    r = _confirmer(client, r.text)
    assert r.status_code == 409 and _portes(conn, i) == (RESP, CONS)
    # Témoin : corrigée sur place, la ligne passe.
    r = _confirmer(client, r.text, remplacer={"l0-responsables": "Court"})
    assert _portes(conn, i) == ("Court", CONS)


def test_une_porte_retouchee_entre_apercu_et_import_fait_recommencer(client, conn):
    i = _seance(conn)
    contenu, _, _ = _trame(client)
    r = _reimporter(client, _modifier_trame(contenu, **{"Responsable(s)": "Du-Fichier"}))
    interne.ecrire(conn, i, responsables="Retouche-Fiche")
    r = _confirmer(client, r.text)
    assert r.status_code == 409 and _portes(conn, i)[0] == "Retouche-Fiche"


# ===========================================================================
# 4. Duplication : jamais recopiées
# ===========================================================================
def test_la_duplication_ne_les_recopie_pas(benevole, conn):
    for tournoi in (True, False):
        i = _seance(conn, tournoi=tournoi)
        r = benevole.post(f"/creneaux/{i}/dupliquer", data={"date_heure": ""},
                          follow_redirects=False)
        copie = int(re.search(r"copie=(\d+)", r.headers["location"]).group(1))
        assert _portes(conn, copie) == (None, None)
        assert _portes(conn, i) == (RESP, CONS)           # la source les garde
        assert RESP not in benevole.get(r.headers["location"]).text


# ===========================================================================
# 5. La purge du bureau
# ===========================================================================
@pytest.mark.parametrize("grain, restent", [("passees", {"en_cours", "sans_date"}),
                                            ("en_cours", {"passee"}),
                                            ("toutes", set())])
def test_purge_par_grain_rien_d_autre(client, conn, grain, restent):
    _edition_du_jour()
    ids = {"en_cours": _seance(conn, tournoi=True),
           "passee": _seance(conn, quand=_dans(jours=-60), titre="Vieux"),
           "sans_date": _seance(conn, publier=False, titre="Sans date")}
    conn.execute("UPDATE creneaux SET date_heure = NULL WHERE id_creneau = ?",
                 (ids["sans_date"],))
    conn.execute("UPDATE creneaux SET description = 'Desc' ")
    conn.commit()
    gagnant.enregistrer(conn, ids["en_cours"], nom="Gagnant-Garde")
    page = client.get("/admin/organisation-interne").text
    assert "<strong>Édition en cours</strong> : 2 séances" in page
    assert "<strong>Éditions passées</strong> : 1 séance" in page
    r = client.get(f"/admin/organisation-interne/purger?grain={grain}")
    nombre = 3 - len(restent)
    assert f"<strong>{nombre} séance" in r.text and RESP not in r.text
    # Sans la case : rien.
    r = client.post("/admin/organisation-interne/purger", data={"grain": grain})
    assert r.status_code == 400 and all(_portes(conn, i) == (RESP, CONS) for i in ids.values())
    r = client.post("/admin/organisation-interne/purger",
                    data={"grain": grain, "confirmation": "oui"})
    assert f"de {nombre} séance" in r.text
    for nom, i in ids.items():
        assert _portes(conn, i) == ((RESP, CONS) if nom in restent else (None, None)), nom
        assert fiche.lire_creneau(conn, i)["description"] == "Desc"
    assert gagnant.lire(conn, ids["en_cours"])["nom"] == "Gagnant-Garde"


def test_purge_refusee_au_benevole_et_au_visiteur(benevole, visiteur, conn):
    i = _seance(conn)
    for c in (benevole, visiteur):
        r = c.post("/admin/organisation-interne/purger",
                   data={"grain": "toutes", "confirmation": "oui"}, follow_redirects=False)
        assert r.status_code in (303, 302, 401, 403)
        assert RESP not in c.get("/admin/organisation-interne").text
    assert _portes(conn, i) == (RESP, CONS)


def test_grain_inconnu_et_rien_a_purger(client, conn):
    assert client.get("/admin/organisation-interne/purger?grain=x",
                      follow_redirects=False).status_code == 303
    r = client.post("/admin/organisation-interne/purger",
                    data={"grain": "toutes", "confirmation": "oui"})
    assert "Il n'y avait rien à effacer." in unescape(r.text)


def test_journal_un_nombre_jamais_un_texte(client, benevole, conn, _journal_isole):
    i = _seance(conn, tournoi=True)
    _fiche(benevole, i, responsables="Autre-Prenom-J")
    contenu, _, _ = _trame(client)
    r = _reimporter(client, _modifier_trame(contenu, **{"Responsable(s)": "Encore-Un-J"}))
    _confirmer(client, r.text)
    client.post("/admin/organisation-interne/purger", data={"grain": "toutes",
                                                            "confirmation": "oui"})
    texte = _journal_isole.read_text(encoding="utf-8")
    assert "internes_purges" in texte and "1 séance (toutes)" in texte
    for nom in (RESP, CONS, "Autre-Prenom-J", "Encore-Un-J"):
        assert nom not in texte


def test_la_cloture_le_rappelle(client, conn):
    _seance(conn)
    r = client.post("/admin/cloturer-prets", data={"confirmation": "oui"})
    assert "1 séance garde des responsables ou une consigne interne" in r.text
    assert RESP not in r.text


# ===========================================================================
# 6. Sur les octets
# ===========================================================================
def _par_fiche(c, i, **champs):
    s = fiche.saisie_depuis_creneau(c, fiche.lire_creneau(c, i))
    for k, v in champs.items():
        setattr(s, k, v)
    assert fiche.enregistrer(c, i, s).ok


def _par_import(c, i):
    lignes = [(2, {"ref": f"C{i}", "titre": "Initiation", "jour": "", "debut": "",
                   "responsables": "", "consigne_interne": ""})]
    ctx = importation.Contexte(None, AUJOURD_HUI)
    plan = importation.planifier(c, lignes, ctx)
    _, bilan, refus = importation.importer(c, lignes, ctx, importation.Choix(), plan.empreinte)
    assert bilan is not None, refus
    creneaux.vider_le_journal_d_ecriture(c)    # ce que fait la route


EFFACEMENTS = {
    "fiche_vide": lambda c, i: _par_fiche(c, i, responsables="", consigne_interne=""),
    "fiche_corrige": lambda c, i: _par_fiche(c, i, responsables="Alex", consigne_interne="Clés"),
    "purge": lambda c, i: interne.purger(c, "toutes", AUJOURD_HUI),
    "suppression_element": lambda c, i: programme.supprimer_element(c, i),
    "import": _par_import,
    "formation": lambda c, i: formation._vider_base_tournoi(c),
}


@pytest.mark.parametrize("geste", EFFACEMENTS)
def test_efface_sur_les_octets_base_ouverte(conn, geste):
    i = _seance(conn, titre="Initiation")
    assert RESP.encode() in _octets(conn) and CONS.encode() in _octets(conn)
    autre = tdb.get_connection()
    try:
        EFFACEMENTS[geste](autre, i)
        assert RESP.encode() not in _octets(conn), geste
        assert CONS.encode() not in _octets(conn), geste
    finally:
        autre.close()


def test_suppression_d_un_tournoi_sur_les_octets(conn):
    t = _seance(conn, tournoi=True)
    autre = tdb.get_connection()
    try:
        services.supprimer_tournoi(autre, t)
        assert RESP.encode() not in _octets(conn)
    finally:
        autre.close()


@pytest.mark.parametrize("geste", EFFACEMENTS)
def test_contre_epreuve_le_journal_d_ecriture(conn, geste, monkeypatch):
    """Sans la troncature, le texte effacé reste lisible : la mesure le voit."""
    from app.tournoi import routes_import
    for module in (fiche, interne, programme, formation, creneaux, routes_import):
        monkeypatch.setattr(module, "vider_le_journal_d_ecriture", lambda c: True)
    i = _seance(conn, titre="Initiation")
    EFFACEMENTS[geste](conn, i)
    assert RESP.encode() in _octets(conn)


def test_base_d_avant_les_creneaux(tmp_path, monkeypatch):
    from tests.test_migration_creneaux import creer_base_d_avant, peupler_d_avant
    chemin = tmp_path / "avant.db"
    c = creer_base_d_avant(chemin)
    peupler_d_avant(c)
    c.close()
    monkeypatch.setattr(tdb, "get_database_path", lambda: chemin)
    assert tdb.init_db()["faite"]
    c = tdb.get_connection()
    try:
        ids = [r[0] for r in c.execute("SELECT id_creneau FROM creneaux")]
        assert ids and all(_portes(c, i) == (None, None) for i in ids)
        assert interne.compter(c, AUJOURD_HUI)["toutes"] == 0
        _par_fiche(c, ids[0], responsables=RESP)
        assert _portes(c, ids[0])[0] == RESP
    finally:
        c.close()


def _base_de_l_archive(zip_octets) -> bytes:
    with zipfile.ZipFile(io.BytesIO(zip_octets)) as z:
        return z.read("tournoi.db")


def test_archive_apres_la_purge_n_a_plus_le_texte(conn):
    _seance(conn)
    avant = sauvegarde.creer_zip_sauvegarde()
    assert RESP.encode() in _base_de_l_archive(avant)              # le guide le dit
    assert interne.purger(conn, "toutes", AUJOURD_HUI) == 1
    apres = _base_de_l_archive(sauvegarde.creer_zip_sauvegarde())
    assert RESP.encode() not in apres and CONS.encode() not in apres


# ===========================================================================
# 7. Formation : données fictives, et la réinitialisation efface
# ===========================================================================
def test_formation_fictive_et_reinitialisation(conn):
    _seance(conn)
    formation.peupler_tournoi(conn)
    formation.peupler_programme(conn, [])
    textes = {t for i in [r[0] for r in conn.execute("SELECT id_creneau FROM creneaux")]
              for t in _portes(conn, i) if t}
    assert formation.FORMATION_RESPONSABLES in textes
    assert RESP.encode() not in _octets(conn) and CONS.encode() not in _octets(conn)
    assert interne.compter(conn, AUJOURD_HUI)["toutes"] == 2
