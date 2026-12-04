"""
Importer le programme depuis un tableur (lot creneaux-4) : la trame générée, la
lecture d'un fichier ou d'un collage, l'aperçu, la confirmation, la capacité des
lieux.

Les classeurs sont construits ici par openpyxl (aucun binaire versionné) ; noms,
lieux et jeux sont fictifs. Le parcours se joue comme dans un navigateur : le
formulaire de l'aperçu est relu dans la page, puis renvoyé.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import date, datetime, time, timedelta
from html.parser import HTMLParser

import pytest
from openpyxl import Workbook, load_workbook

from app import modules, services
from app.services import FUSEAU_LOCAL
from app.tournoi import capacite, fiche, importation, programme, trame

MOT_DE_PASSE = "secret-admin-import"
SAMEDI = date(2026, 11, 14)
DIMANCHE = date(2026, 11, 15)
ACCUEIL = "/admin/creneaux/importer"
ENTETES = [libelle for _, libelle in trame.COLONNES]


# ---------------------------------------------------------------------------
# Fixtures et aides
# ---------------------------------------------------------------------------
@pytest.fixture
def anonyme(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "pret.db"))
    monkeypatch.setenv("TOURNOI_DATABASE_PATH", str(tmp_path / "tournoi.db"))
    monkeypatch.setenv("PLANNING_DATABASE_PATH", str(tmp_path / "planning.db"))
    monkeypatch.setenv("JOURNAL_PATH", str(tmp_path / "journal.log"))
    monkeypatch.setenv("ADMIN_PASSWORD", MOT_DE_PASSE)
    monkeypatch.delenv("PRET_TOKEN", raising=False)
    from app import admin_auth, db
    from app.planning import db as pdb
    from app.tournoi import db as tdb

    monkeypatch.setattr(db, "get_database_path", lambda: tmp_path / "pret.db")
    monkeypatch.setattr(tdb, "get_database_path", lambda: tmp_path / "tournoi.db")
    monkeypatch.setattr(pdb, "get_database_path", lambda: tmp_path / "planning.db")
    monkeypatch.setattr(admin_auth, "_sessions", {})
    monkeypatch.setattr(admin_auth, "_appareils", {})
    db.init_db()
    tdb.init_db()
    pdb.init_db()
    conn = db.get_connection()
    services.ecrire_parametre(conn, "evenement_date", SAMEDI.isoformat())
    conn.commit()
    conn.close()

    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app)


@pytest.fixture
def client(anonyme):
    r = anonyme.post("/admin/login", data={"mot_de_passe": MOT_DE_PASSE})
    assert r.status_code == 200
    return anonyme


@pytest.fixture
def conn(anonyme):
    from app.tournoi import db as tdb
    c = tdb.get_connection()
    yield c
    c.close()


@pytest.fixture
def journal_lu(monkeypatch):
    """Les lignes de journal émises par les routes de l'import."""
    from app.tournoi import routes_import
    lignes = []
    monkeypatch.setattr(routes_import.journal, "journaliser",
                        lambda request, module, action, **k: lignes.append((module, action, k)))
    return lignes


def _regler(module, etat):
    from app import db
    c = db.get_connection()
    modules.ecrire_etat_module(c, module, etat)
    c.commit()
    c.close()


def _creer(conn, **champs) -> int:
    defauts = {"titre": "Séance", "date_heure": "2026-11-14T14:00", "fin": "16:00"}
    res = fiche.enregistrer(conn, None, fiche.Saisie(**{**defauts, **champs}))
    assert res.ok, res.erreurs
    return res.id_creneau


def _lu(conn, id_creneau):
    return fiche.lire_creneau(conn, id_creneau)


def _tous(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM creneaux ORDER BY id_creneau")]


def _debut_local(c):
    return datetime.fromisoformat(c["date_heure"]).astimezone(FUSEAU_LOCAL).strftime("%d/%m %H:%M")


def _xlsx(*lignes, entetes=("Réf", "Titre", "Jour", "Début", "Fin"), titre="Programme") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = titre
    ws.append(list(entetes))
    for ligne in lignes:
        ws.append(list(ligne))
    sortie = io.BytesIO()
    wb.save(sortie)
    return sortie.getvalue()


def _deposer(client, contenu: bytes, nom="programme.xlsx"):
    return client.post(ACCUEIL, files={"fichier": (nom, contenu, "application/octet-stream")})


def _coller(client, *lignes):
    return client.post(ACCUEIL + "/coller",
                       data={"lignes": "\n".join("\t".join(l) for l in lignes)})


class _Formulaire(HTMLParser):
    """Les champs du formulaire de l'aperçu, comme un navigateur les renverrait."""

    def __init__(self):
        super().__init__()
        self.champs: list[list] = []      # [nom, valeur, type, coché]

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "input" and a.get("name"):
            self.champs.append([a["name"], a.get("value") or "", a.get("type", "text"),
                                "checked" in a])


def _champs(page: str) -> list[list]:
    f = _Formulaire()
    f.feed(page)
    return f.champs


def _confirmer(client, page: str, *, action="importer", remplacer=None, cocher=(),
               decocher=(), follow=True):
    """Renvoie l'aperçu : `remplacer` (nom -> valeur), `cocher` (noms=valeurs)."""
    from urllib.parse import urlencode
    remplacer = dict(remplacer or {})
    envoi = []
    for nom, valeur, type_, coche in _champs(page):
        if type_ == "checkbox":
            if (coche or (nom, valeur) in cocher) and (nom, valeur) not in decocher:
                envoi.append((nom, valeur))
        else:
            envoi.append((nom, remplacer.get(nom, valeur)))
    # Le bouton se reconnaît à son `formaction` : l'action vit dans l'adresse.
    cible = ACCUEIL + "/confirmer" + ("" if action == "verifier" else f"?action={action}")
    assert action == "verifier" or f'formaction="{cible}"' in page
    return client.post(cible, content=urlencode(envoi),
                       headers={"content-type": "application/x-www-form-urlencoded"},
                       follow_redirects=follow)


def _compte(page: str) -> dict:
    """Les nombres du résumé de l'aperçu (`role="status"`)."""
    texte = " ".join(re.sub(r"<[^>]+>", " ", page.split('role="status"')[1].split("</div>")[0]).split())
    m = re.search(r"(\d+) séances? nouvelles?, (\d+) modifiées?, (\d+) inchangées?, "
                  r"(\d+) absentes? du fichier, (\d+) lignes? à corriger", texte)
    assert m, texte
    return dict(zip(("nouveaux", "modifies", "inchanges", "absents", "corriger"),
                    map(int, m.groups())))


NUL = {"nouveaux": 0, "modifies": 0, "absents": 0, "corriger": 0}


def _programme_varie(conn) -> list[int]:
    scene = programme.creer_entree(conn, "lieux", "Scène", tables=2)
    vieux_lieu = programme.creer_entree(conn, "lieux", "Ancien bar")
    atelier = programme.creer_type(conn, "Atelier")
    vieux_type = programme.creer_type(conn, "Conférence")
    publics = [str(p["id_public"]) for p in programme.lister_publics(conn)][:2]
    ids = [
        _creer(conn, jeu="Duel", titre="", format="un_contre_un", est_tournoi=True, lieu="Scène",
               joueurs_max="8", boites="4"),
        _creer(conn, jeu="Équipiers", titre="Coupe", format="equipes", taille_equipe="3",
               est_tournoi=True, inscription_en_ligne=False),
        _creer(conn, jeu="Mêlée", titre="", format="chacun_pour_soi", est_tournoi=True, age="10+"),
        _creer(conn, jeu="1830", titre="", format="initiation", id_type=str(atelier)),
        _creer(conn, titre="Nuit du jeu", date_heure="2026-11-15T00:30", fin="05:45"),
        _creer(conn, titre="Café", lieu="Buvette", publics=publics,
               description="Première ligne\r\n\r\nSeconde \"ligne\"\tet la suite"),
        _creer(conn, titre="=1+1", description="+33"),
        _creer(conn, titre="Archives", lieu="Ancien bar", id_type=str(vieux_type)),
        _creer(conn, titre="Sans horaire", date_heure="", fin=""),
        _creer(conn, titre="Annulé"),
        _creer(conn, titre="Nuit blanche", date_heure="2026-11-14T22:00", fin="04:00"),
        _creer(conn, titre="Tournoi sans format", est_tournoi=True),
        _creer(conn, titre="Caractère \x01 bizarre"),
    ]
    conn.execute("UPDATE creneaux SET etat = 'annule' WHERE id_creneau = ?", (ids[9],))
    conn.execute("UPDATE creneaux SET duree_min = 2880 WHERE id_creneau = ?", (ids[10],))
    conn.commit()
    programme.archiver_entree(conn, "lieux", vieux_lieu)
    programme.archiver_entree(conn, "types", vieux_type)
    assert scene
    return ids


# ---------------------------------------------------------------------------
# La trame
# ---------------------------------------------------------------------------
def _trame(client):
    r = client.get("/admin/creneaux/trame.xlsx")
    assert r.status_code == 200
    return r


def test_aller_retour_de_la_trame(client, conn):
    ids = _programme_varie(conn)
    avant = _tous(conn)
    r = _deposer(client, _trame(client).content)
    assert r.status_code == 200
    assert _compte(r.text) == {**NUL, "inchanges": len(ids)}
    assert "Créer le" not in r.text and "Reprendre le" not in r.text
    r = _confirmer(client, r.text)
    assert "rien à importer" in r.text
    assert _tous(conn) == avant


def test_aller_retour_par_collage(client, conn):
    ids = _programme_varie(conn)
    textes = [t for _, t in trame.lignes_existantes(conn)]
    lignes = [ENTETES]
    for t in textes:
        # Comme un tableur copie : jour affiché « samedi 14/11 », cellule sur
        # plusieurs lignes (ou avec une tabulation) entre guillemets.
        t = {**t, "jour": t["jour"].rsplit("/", 1)[0]}
        lignes.append([f'"{v.replace(chr(34), chr(34) * 2)}"' if "\n" in v or "\t" in v else v
                       for v in t.values()])
    r = _coller(client, *lignes)
    assert _compte(r.text) == {**NUL, "inchanges": len(ids)}


def test_contenu_de_la_trame(client, conn):
    _programme_varie(conn)
    r = _trame(client)
    assert 'filename="programme-2026-11-14.xlsx"' in r.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Programme", "Mode d'emploi", "Listes"]
    assert wb["Listes"].sheet_state == "hidden"
    ws = wb["Programme"]
    assert [c.value for c in ws[1]] == ENTETES
    assert ws.freeze_panes == "B2"
    col = {libelle: i for i, libelle in enumerate(ENTETES)}
    lignes = {l[col["Titre"]].value or l[col["Jeu"]].value: l
              for l in ws.iter_rows(min_row=2) if l[0].value}
    # Dimanche 0 h 30 s'écrit « samedi » + « 00:30 ».
    nuit = lignes["Nuit du jeu"]
    assert nuit[col["Jour"]].value.date() == SAMEDI
    assert nuit[col["Début"]].value == time(0, 30)
    assert nuit[col["Fin"]].value == time(5, 45)
    assert "dddd dd/mm" in nuit[col["Jour"]].number_format
    assert lignes["Annulé"] and lignes["Duel"][col["Boîtes"]].value == 4
    # Formule neutralisée : du texte, jamais une formule.
    formule = lignes["=1+1"]
    assert formule[col["Titre"]].data_type == "s" and formule[col["Titre"]].quotePrefix
    assert formule[col["Description"]].data_type == "s"
    # Listes déroulantes, sans empêcher de taper autre chose.
    validations = {str(v.sqref).split(":")[0]: v for v in ws.data_validations.dataValidation}
    lettres = {cle: chr(ord("A") + i) for i, (cle, _) in enumerate(trame.COLONNES)}
    for cle in ("tournoi", "type", "format", "jour", "lieu", "inscription_en_ligne"):
        assert not validations[f"{lettres[cle]}2"].showErrorMessage
    listes = {c[0].value: [x.value for x in c[1:] if x.value is not None]
              for c in wb["Listes"].columns}
    assert listes["Type"].count("Conférence") == 0 and "Atelier" in listes["Type"]
    assert listes["Lieu"] == ["Scène"]
    assert [j.date() for j in listes["Jour"]] == [SAMEDI, DIMANCHE]
    assert listes["Format"] == ["1 contre 1", "Équipes", "Chacun pour soi", "Initiation"]
    assert "virgules" in ws[f"{lettres['publics']}1"].comment.text
    # Lot creneaux-7 : les deux portes internes en DERNIER (loin de ce qu'on remplit pour
    # le public), jamais le gagnant. Avant ce lot, aucune porte n'y était.
    assert ENTETES[-2:] == ["Responsable(s)", "Consigne interne"]
    assert "Gagnant" not in ENTETES


def test_la_trame_n_ecrit_rien(client, conn):
    _programme_varie(conn)
    avant = _tous(conn)
    _trame(client)
    assert _tous(conn) == avant
    assert all(c["ref"] is None for c in avant)


def test_jours_proposes(conn):
    assert trame.jours_proposes(conn, SAMEDI) == [SAMEDI, DIMANCHE]
    assert trame.jours_proposes(conn, None) == []
    _creer(conn, date_heure="2026-11-16T20:00", fin="")
    assert trame.jours_proposes(conn, SAMEDI)[-1] == date(2026, 11, 16)
    assert trame.jours_proposes(conn, None) == [date(2026, 11, 16), date(2026, 11, 17)]
    _creer(conn, date_heure="2028-01-01T20:00", fin="")
    assert len(trame.jours_proposes(conn, SAMEDI)) == trame.MAX_JOURS


def test_trame_sans_date_d_evenement(client, conn):
    from app import db
    c = db.get_connection()
    c.execute("DELETE FROM parametres WHERE cle = 'evenement_date'")
    c.commit()
    c.close()
    r = _trame(client)
    assert 'filename="programme.xlsx"' in r.headers["content-disposition"]
    assert "Régler la date" in client.get(ACCUEIL).text


# ---------------------------------------------------------------------------
# Lecture des cellules
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("saisie, attendu", [
    ("14:00", time(14)), ("9:30", time(9, 30)), ("14h", time(14)), ("14 h 30", time(14, 30)),
    ("14", time(14)), ("00:30:00", time(0, 30)), ("1900-01-01 00:30", time(0, 30)),
    ("24:30", time(0, 30)), ("25h", time(1)),
])
def test_heures(saisie, attendu):
    assert trame.lire_heure(saisie) == attendu


@pytest.mark.parametrize("saisie", ["", "midi", "14:75", "30:00", "14:0x", "-1", "²"])
def test_heures_refusees(saisie):
    with pytest.raises(ValueError):
        trame.lire_heure(saisie)


@pytest.mark.parametrize("cellule, attendu", [
    (time(14), "14:00"), (datetime(1900, 1, 1, 0, 30), "00:30"), (0.5, "12:00"),
    (1 + 30 / 1440, "00:30"), (timedelta(hours=24, minutes=30), "00:30"), (14, "14"),
    (14.0, "14"), (0.0, "00:00"), ("14h", "14h"), (None, ""), (float("inf"), ""),
])
def test_cellules_d_heure(cellule, attendu):
    assert trame.texte_cellule("debut", cellule) == attendu


JOURS = [SAMEDI, DIMANCHE]


@pytest.mark.parametrize("saisie, attendu", [
    ("samedi 14/11", SAMEDI), ("samedi", SAMEDI), ("Dim", DIMANCHE), ("14/11/2026", SAMEDI),
    ("14/11/26", SAMEDI), ("14/11", SAMEDI), ("2026-11-14", SAMEDI), ("14.11.2026", SAMEDI),
    ("samedi 14 novembre", SAMEDI), ("Samedi 14 novembre 2026", SAMEDI),
    ("14/11/2026 00:00", SAMEDI), ("sam. 14/11/2026", SAMEDI), ("3/1", date(2027, 1, 3)),
    ("1er décembre", date(2026, 12, 1)),
])
def test_jours(saisie, attendu):
    assert trame.lire_jour(saisie, JOURS, SAMEDI) == attendu


@pytest.mark.parametrize("saisie", ["lundi", "32/11/2026", "demain", "14/13", "14/11/0001",
                                    "14/11/9999", "29/02/2026"])
def test_jours_refuses(saisie):
    with pytest.raises(ValueError) as refus:
        trame.lire_jour(saisie, JOURS, SAMEDI)
    assert "Jour illisible" in str(refus.value)


def test_jour_incoherent():
    with pytest.raises(ValueError, match="Le 15/11/2026 est un dimanche, pas un samedi"):
        trame.lire_jour("samedi 15/11/2026", JOURS, SAMEDI)


@pytest.mark.parametrize("saisie, attendu", [
    ("1v1", ("un_contre_un", None)), ("2v2", ("equipes", 2)), ("3v3", ("equipes", 3)),
    ("4v4v4v4v4v4", ("equipes", 4)), ("2 vs 2", ("equipes", 2)), ("1v1v1", ("chacun_pour_soi", None)),
    ("FFA", ("chacun_pour_soi", None)), ("initiation", ("initiation", None)),
    ("Équipes", ("equipes", None)), ("EQUIPES", ("equipes", None)),
    ("chacun_pour_soi", ("chacun_pour_soi", None)), ("", (None, None)), ("1 contre 1", ("un_contre_un", None)),
])
def test_formats(saisie, attendu):
    assert trame.lire_format(saisie) == attendu


@pytest.mark.parametrize("saisie", ["5v", "vv", "coop", "0v0", "1000v1000"])
def test_formats_inconnus(saisie):
    with pytest.raises(ValueError):
        trame.lire_format(saisie)


def test_publics_dont_le_nom_contient_une_virgule():
    connus = {"enfants, 8 ans": 1, "familles": 2}
    assert importation.lire_publics("Familles, Enfants, 8 ans, Martiens", connus) == \
        ([2, 1], ["Martiens"])


def test_lecture_tolerante(client, conn):
    """Colonnes en désordre, en-têtes sans accents, colonne inconnue, lignes vides."""
    contenu = _xlsx(
        [],
        ["FFA", "Mêlée", datetime(1900, 1, 1, 0, 30), datetime(2026, 11, 14), "02:00", "x", None],
        [None] * 7,
        ["1v1", "Duel", 0.5, 46340, None, None, "non"],
        ["Initiation", "Découverte", "9:30", "15/11/2026", "10h", None, None],
        ["2v2", "Paires", time(6, 0), "samedi 14/11", "", "", "oui"],
        entetes=("FORMAT", "  jeu ", "debut", "JOUR", "fin", "Commentaire", "INSCRIPTION en ligne"),
        titre="Feuille 1")
    r = _deposer(client, contenu)
    assert _compte(r.text) == {**NUL, "nouveaux": 4, "inchanges": 0}
    assert "Colonne ignorée" in r.text and "Commentaire" in r.text
    r = _confirmer(client, r.text)
    assert "Programme importé" in r.text and "4 séances créées" in r.text
    melee, duel, decouverte, paires = _tous(conn)
    assert _debut_local(melee) == "15/11 00:30" and melee["duree_min"] == 90     # la nuit qui suit
    assert (melee["est_tournoi"], melee["inscription_en_ligne"]) == (1, 1)       # vide = oui
    assert _debut_local(duel) == "14/11 12:00" and duel["format"] == "un_contre_un"
    assert (duel["est_tournoi"], duel["inscription_en_ligne"]) == (1, 0)
    assert decouverte["est_tournoi"] == 0 and _debut_local(decouverte) == "15/11 09:30"
    assert decouverte["inscription_en_ligne"] == 0
    assert (paires["par_equipes"], paires["taille_equipe"]) == (1, 2)
    assert _debut_local(paires) == "14/11 06:00"          # six heures pile : le jour même
    assert {c["etat"] for c in _tous(conn)} == {"brouillon"}
    assert melee["etat_tournoi"] == "prevu" and decouverte["etat_tournoi"] is None


def test_collage_equivalent_au_fichier(client, conn):
    entetes = ["Titre", "Jour", "Début", "Fin", "Description"]
    r = _coller(client, entetes, ["Duel", "samedi 14/11", "14:00", "15:00",
                                  '"Deux\nlignes et un ""mot"""'],
                ["", "", "", "", ""], ['"Dune" en fête', "samedi", "9:30", "", ""])
    assert _compte(r.text)["nouveaux"] == 2
    assert "Réf n'est pas" not in r.text         # aucun créneau : rien à rapprocher
    _confirmer(client, r.text)
    a, b = _tous(conn)
    assert a["description"] == 'Deux\nlignes et un "mot"'
    assert b["intitule"] == '"Dune" en fête' and _debut_local(b) == "14/11 09:30"


@pytest.mark.parametrize("entetes, manque", [
    (["Jour", "Début"], "Jeu (ou Titre)"), (["Titre", "Début"], "Jour"), (["Jeu", "Jour"], "Début"),
])
def test_colonne_indispensable(client, entetes, manque):
    r = _coller(client, entetes, ["a", "b"])
    assert r.status_code == 400 and manque in r.text and 'role="alert"' in r.text
    assert "a\tb" in r.text                       # le texte collé est rendu


def test_une_ligne_videe_sauf_sa_ref_n_est_pas_lue(client, conn):
    i = _creer(conn)
    _creer(conn, titre="Autre")
    r = _deposer(client, _xlsx([f"C{i}", None, None, None, None], ["", "Neuf", SAMEDI, time(10), None]))
    assert _compte(r.text) == {**NUL, "nouveaux": 1, "absents": 2, "inchanges": 0}


# ---------------------------------------------------------------------------
# Aperçu
# ---------------------------------------------------------------------------
def test_apercu_modifie_champ_par_champ(client, conn):
    i = _creer(conn, titre="Café")
    r = _deposer(client, _xlsx([f"C{i}", "Café des jeux", SAMEDI, time(0, 30), time(16)]))
    assert _compte(r.text) == {**NUL, "modifies": 1, "inchanges": 0}
    texte = " ".join(re.sub(r"<[^>]+>", " ", r.text).split())
    assert "Titre : avant, Café → après, Café des jeux" in texte
    assert "Début : avant, samedi 14 novembre à 14:00 → après, dimanche 15 novembre à 00:30" in texte
    assert "Fin :" not in texte
    assert _lu(conn, i)["intitule"] == "Café"                 # rien n'est écrit
    r = _confirmer(client, r.text)
    assert "1 modifiée" in r.text
    c = _lu(conn, i)
    assert c["intitule"] == "Café des jeux" and _debut_local(c) == "15/11 00:30"
    assert c["duree_min"] == 15 * 60 + 30                     # fin gardée : 16:00


def test_seuls_les_champs_changes_s_ecrivent(client, conn):
    """Lieu archivé, type archivé, durée de deux jours, taille d'équipe : intacts."""
    ids = _programme_varie(conn)
    avant = {c["id_creneau"]: c for c in _tous(conn)}
    wb = load_workbook(io.BytesIO(_trame(client).content))
    for ligne in wb["Programme"].iter_rows(min_row=2):
        if ligne[0].value:
            ligne[ENTETES.index("Âge")].value = "12+"
    sortie = io.BytesIO()
    wb.save(sortie)
    r = _confirmer(client, _deposer(client, sortie.getvalue()).text)
    assert f"{len(ids)} modifiées" in r.text
    for c in _tous(conn):
        attendu = {**avant[c["id_creneau"]], "age": "12+",
                   "date_modification": c["date_modification"]}
        assert c == attendu


def test_colonne_absente_garde_la_valeur(client, conn):
    i = _creer(conn, titre="Café", lieu="Buvette", description="Texte", est_tournoi=True,
               format="equipes", taille_equipe="2", age="8+")
    avant = _lu(conn, i)
    r = _deposer(client, _xlsx([f"C{i}", "Thé", SAMEDI, time(14), time(16)]))
    _confirmer(client, r.text)
    c = _lu(conn, i)
    assert c["intitule"] == "Thé"
    assert {k: v for k, v in c.items() if k not in ("intitule", "date_modification")} == \
        {k: v for k, v in avant.items() if k not in ("intitule", "date_modification")}


def test_changement_de_format_vide_la_taille(client, conn):
    i = _creer(conn, titre="", jeu="Duo", est_tournoi=True, format="equipes", taille_equipe="2")
    entetes = ("Réf", "Jeu", "Jour", "Début", "Fin", "Format")
    r = _deposer(client, _xlsx([f"C{i}", "Duo", SAMEDI, time(14), time(16), "FFA"], entetes=entetes))
    _confirmer(client, r.text)
    c = _lu(conn, i)
    assert (c["format"], c["par_equipes"], c["taille_equipe"]) == ("chacun_pour_soi", 0, None)
    r = _deposer(client, _xlsx([f"C{i}", "Duo", SAMEDI, time(14), time(16), "3v3"], entetes=entetes))
    assert "Équipes (3 par équipe)" in r.text
    _confirmer(client, r.text)
    c = _lu(conn, i)
    assert (c["format"], c["par_equipes"], c["taille_equipe"]) == ("equipes", 1, 3)


def test_ref_inconnue(client, conn):
    r = _deposer(client, _xlsx(["C999", "Neuf", SAMEDI, time(14), None],
                               ["zzz", "Autre", SAMEDI, time(15), None]))
    assert _compte(r.text)["nouveaux"] == 2
    assert r.text.count("Réf inconnue, la ligne sera créée comme une séance nouvelle") == 2


def test_ref_en_double(client, conn):
    i = _creer(conn, titre="Café")
    r = _deposer(client, _xlsx([f"C{i}", "Café", SAMEDI, time(14), time(16)],
                               [f"C{i}", "Café", SAMEDI, time(18), time(20)]))
    assert "Réf en double (1)" in r.text and "Réf déjà utilisée plus haut (ligne 2)" in r.text
    assert _compte(r.text) == {**NUL, "nouveaux": 1, "inchanges": 1}
    _confirmer(client, r.text)
    assert [_debut_local(c) for c in _tous(conn)] == ["14/11 14:00", "14/11 18:00"]


def test_sans_colonne_ref_le_dit(client, conn):
    _creer(conn, titre="Café")
    r = _coller(client, ["Titre", "Jour", "Début"], ["Café", "14/11/2026", "14:00"])
    assert "la colonne Réf n'est pas" in " ".join(r.text.split())
    assert "Une séance du même nom existe déjà à cette heure (C1)" in r.text


def test_absents(client, conn):
    libre = _creer(conn, titre="Libre")
    inscrit = _creer(conn, titre="Inscrit", est_tournoi=True)
    annule = _creer(conn, titre="Déjà fini")
    conn.execute("INSERT INTO inscriptions (id_creneau, pseudo, code_desinscription, "
                 "date_inscription) VALUES (?, 'Joueur1', 'code', '2026-01-01')", (inscrit,))
    conn.execute("UPDATE creneaux SET etat = 'annule' WHERE id_creneau = ?", (annule,))
    conn.commit()
    r = _deposer(client, _xlsx(["", "Neuf", SAMEDI, time(14), None]))
    assert _compte(r.text)["absents"] == 3
    cases = [c for c in _champs(r.text) if c[0] == "annuler"]
    assert cases == [["annuler", str(libre), "checkbox", False]]
    assert importation.ABSENT_INSCRITS in r.text and importation.ABSENT_ANNULE in r.text
    # Décochée : rien ne change, rien n'est supprimé.
    _confirmer(client, r.text)
    assert _lu(conn, libre)["etat"] == "brouillon" and len(_tous(conn)) == 4
    # Cochée : annulé. Une case trafiquée vers un créneau inscrit n'a pas d'effet.
    r = _deposer(client, _xlsx(["", "Neuf 2", SAMEDI, time(15), None]))
    page = r.text.replace(f'name="annuler" value="{libre}"', f'name="annuler" value="{libre}" checked')
    page += f'<input type="hidden" name="annuler" value="{inscrit}">'
    r = _confirmer(client, page)
    assert "1 annulée" in r.text
    assert _lu(conn, libre)["etat"] == "annule" and _lu(conn, inscrit)["etat"] == "brouillon"
    assert len(_tous(conn)) == 5


LIEU = ("Réf", "Titre", "Jour", "Début", "Fin", "Lieu", "Type", "Publics")


def test_lieux_types_et_publics_inconnus(client, conn):
    familles = programme.lister_publics(conn)[0]["nom"]
    r = _deposer(client, _xlsx(
        ["", "A", SAMEDI, time(14), None, "Buvette", "Blind-test", f"{familles}, Martiens"],
        ["", "B", SAMEDI, time(15), None, " buvette ", "blind-test", ""],
        ["", "C", SAMEDI, time(16), None, "Terrasse", "", ""], entetes=LIEU))
    assert r.text.count("Créer le lieu « Buvette »") == 1
    assert "Créer le type « Blind-test »" in r.text and "Martiens" in r.text
    assert all(c[3] for c in _champs(r.text) if c[0] == "accepte")       # cochées d'avance
    r = _confirmer(client, r.text, decocher=[("accepte", "lieu:terrasse")])
    assert "1 lieu ajouté" in r.text and "1 type ajouté" in r.text
    a, b, c = _tous(conn)
    assert a["id_lieu"] and a["id_lieu"] == b["id_lieu"] and a["lieu_libre"] is None
    assert a["id_type"] and a["id_type"] == b["id_type"]
    assert (c["id_lieu"], c["lieu_libre"]) == (None, "Terrasse")
    assert [p["nom"] for p in programme.publics_element(conn, a["id_creneau"])] == [familles]


def test_type_refuse(client, conn):
    atelier = programme.creer_type(conn, "Atelier")
    i = _creer(conn, titre="A", id_type=str(atelier))
    r = _deposer(client, _xlsx([f"C{i}", "A", SAMEDI, time(14), time(16), "", "Blind-test", ""],
                               ["", "B", SAMEDI, time(14), None, "", "Blind-test", ""], entetes=LIEU))
    _confirmer(client, r.text, decocher=[("accepte", "type:blind-test")])
    a, b = _tous(conn)
    assert a["id_type"] == atelier and b["id_type"] is None


def test_lieu_et_type_archives_proposes_a_la_reprise(client, conn):
    lieu = programme.creer_entree(conn, "lieux", "Scène", tables=1)
    type_ = programme.creer_type(conn, "Conférence")
    programme.archiver_entree(conn, "lieux", lieu)
    programme.archiver_entree(conn, "types", type_)
    r = _deposer(client, _xlsx(
        ["", "A", SAMEDI, time(14), time(16), "scène", "CONFÉRENCE", ""],
        ["", "B", SAMEDI, time(15), time(16), "Scène", "", ""], entetes=LIEU))
    assert "Reprendre le lieu « scène » (archivé)" in r.text
    assert "15 h à 16 h : 2 tables occupées pour 1" in r.text    # son nombre de tables compte
    _confirmer(client, r.text)
    assert [c["id_lieu"] for c in _tous(conn)] == [lieu, lieu]
    assert _tous(conn)[0]["id_type"] == type_
    assert programme.get_type(conn, type_)["actif"] == 1


def test_ligne_a_corriger_sur_place(client, conn):
    r = _deposer(client, _xlsx(["", "Bon", SAMEDI, time(10), None],
                               ["", "Duel", "demain", time(14), time(14)],
                               ["", "Autre", SAMEDI, "midi", None]))
    assert _compte(r.text) == {**NUL, "nouveaux": 1, "inchanges": 0, "corriger": 2}
    assert 'id="l1-jour-erreur"' in r.text and trame.MESSAGE_JOUR in r.text
    assert re.search(r'id="l1-jour"[^>]*aria-invalid="true" aria-describedby="l1-jour-erreur"', r.text)
    assert r.text.count("autofocus") == 1
    assert 'for="l1-fin"' in r.text              # les trois heures ensemble
    # Importer tel quel : rien n'est écrit, l'aperçu se réaffiche, la saisie est gardée.
    r2 = _confirmer(client, r.text)
    assert r2.status_code == 409 and _tous(conn) == [] and "demain" in r2.text
    # Corriger le jour : la fiche voit alors la fin égale au début.
    r3 = _confirmer(client, r.text, remplacer={"l1-jour": "samedi", "l2-debut": "12h"},
                    action="verifier")
    assert _compte(r3.text) == {**NUL, "nouveaux": 2, "inchanges": 0, "corriger": 1}
    assert fiche.MESSAGE_FIN_EGALE.replace("'", "&#39;") in r3.text and _tous(conn) == []
    r4 = _confirmer(client, r3.text, remplacer={"l1-fin": "15:00"})
    assert "3 séances créées" in r4.text
    assert [c["intitule"] for c in _tous(conn)] == ["Bon", "Duel", "Autre"]


def test_ligne_mise_de_cote(client, conn):
    r = _deposer(client, _xlsx(["", "Bon", SAMEDI, time(10), None], ["", "Duel", "demain", None, None]))
    r2 = _confirmer(client, r.text, cocher=[("l1-ecarter", "1")], action="verifier")
    assert "Ne pas importer la ligne 3 : Duel" in r2.text
    r3 = _confirmer(client, r2.text)
    assert "1 séance créée" in r3.text and [c["intitule"] for c in _tous(conn)] == ["Bon"]


def test_importer_sans_les_lignes_a_corriger(client, conn):
    i = _creer(conn, titre="Café")
    r = _deposer(client, _xlsx([f"C{i}", "Café", "demain", time(10), None],
                               ["", "Bon", SAMEDI, time(10), None]))
    assert "Importer sans les lignes à corriger" in r.text
    r = _confirmer(client, r.text, action="importer_sans")
    assert "1 séance créée" in r.text and "0 annulée" in r.text
    assert _lu(conn, i)["etat"] == "brouillon" and len(_tous(conn)) == 2


def test_messages_de_la_fiche_dans_l_apercu(client, conn):
    entetes = ("Titre", "Jour", "Début", "Fin", "Joueurs max", "Boîtes", "Tournoi", "Format",
               "Inscription en ligne")
    r = _deposer(client, _xlsx(
        ["", SAMEDI, time(10), None, None, None, None, None, None],
        ["A", SAMEDI, time(10), "tard", None, None, None, None, None],
        ["B", SAMEDI, time(10), None, "beaucoup", None, None, None, None],
        ["C", SAMEDI, time(10), None, None, "²", None, None, None],
        ["D", SAMEDI, time(10), None, "99999999999999999999", None, None, None, None],
        ["E", SAMEDI, time(10), None, None, None, "peut-être", None, None],
        ["F", SAMEDI, time(10), None, None, None, None, "5v", None],
        ["G", SAMEDI, time(10), None, None, None, "oui", None, "bof"],
        ["H", None, time(10), None, None, None, None, None, None],
        ["I", SAMEDI, None, None, None, None, None, None, None],
        entetes=entetes))
    assert _compte(r.text)["corriger"] == 10
    for message in (fiche.MESSAGE_NOM_VIDE, fiche.MESSAGE_FIN_ILLISIBLE, trame.MESSAGE_FORMAT,
                    trame.MESSAGE_OUI_NON, trame.MESSAGE_JOUR_MANQUE, trame.MESSAGE_DEBUT_MANQUE,
                    "Joueurs max : un nombre entier", "Boîtes : un nombre entier"):
        assert message.replace("'", "&#39;") in r.text, message
    assert _tous(conn) == []
    # Le champ Jeu, absent du fichier, se corrige quand même sur place.
    r = _confirmer(client, r.text, remplacer={"l0-jeu": "Nouveau jeu"}, action="importer_sans")
    assert [c["jeu"] for c in _tous(conn)] == ["Nouveau jeu"]


# ---------------------------------------------------------------------------
# Changement de genre
# ---------------------------------------------------------------------------
GENRE = ("Réf", "Titre", "Jour", "Début", "Fin", "Tournoi")


def test_tournoi_avec_inscrits_ne_change_pas_de_genre(client, conn):
    i = _creer(conn, titre="Duel", est_tournoi=True)
    conn.execute("INSERT INTO inscriptions (id_creneau, pseudo, code_desinscription, "
                 "date_inscription) VALUES (?, 'Joueur1', 'code', '2026-01-01')", (i,))
    conn.commit()
    r = _deposer(client, _xlsx([f"C{i}", "Duel", SAMEDI, time(14), time(16), "non"], entetes=GENRE))
    assert _compte(r.text)["corriger"] == 1 and "Ce tournoi a 1 inscrit" in r.text
    assert 'id="l0-tournoi"' in r.text
    r = _confirmer(client, r.text, remplacer={"l0-tournoi": "oui"})
    assert "rien à importer" in r.text and _lu(conn, i)["est_tournoi"] == 1


def test_element_publie_devient_tournoi(client, conn):
    i = _creer(conn, titre="Duel", format="equipes")
    conn.execute("UPDATE creneaux SET etat = 'publie' WHERE id_creneau = ?", (i,))
    conn.commit()
    r = _deposer(client, _xlsx([f"C{i}", "Duel", SAMEDI, time(14), time(16), "oui"], entetes=GENRE))
    assert "quittera le programme public" not in " ".join(r.text.split())
    _confirmer(client, r.text)
    c = _lu(conn, i)
    assert (c["est_tournoi"], c["etat"], c["etat_tournoi"], c["par_equipes"],
            c["inscription_en_ligne"]) == (1, "publie", "prevu", 1, 1)


def test_tournoi_redevient_element(client, conn):
    i = _creer(conn, titre="Duel", est_tournoi=True, format="equipes", taille_equipe="2")
    r = _deposer(client, _xlsx([f"C{i}", "Duel", SAMEDI, time(14), time(16), "non"], entetes=GENRE))
    _confirmer(client, r.text)
    c = _lu(conn, i)
    assert (c["est_tournoi"], c["etat_tournoi"], c["par_equipes"], c["taille_equipe"],
            c["inscription_en_ligne"]) == (0, None, 0, None, 0)


# ---------------------------------------------------------------------------
# Confirmation : tout est revérifié
# ---------------------------------------------------------------------------
def test_ligne_cachee_trafiquee(client, conn):
    r = _deposer(client, _xlsx(["", "Bon", SAMEDI, time(10), None]))
    for champ, valeur in (("l0-jour", "demain"), ("l0-titre", ""), ("l0-fin", "99:99")):
        r2 = _confirmer(client, r.text, remplacer={champ: valeur})
        assert r2.status_code == 409 and "à corriger" in r2.text
    assert _tous(conn) == []


def test_empreinte_changee(client, conn):
    i = _creer(conn, titre="Café")
    r = _deposer(client, _xlsx([f"C{i}", "Thé", SAMEDI, time(14), time(16)]))
    assert fiche.enregistrer(conn, i, fiche.Saisie(
        titre="Chocolat", date_heure="2026-11-14T14:00", fin="16:00")).ok
    r2 = _confirmer(client, r.text)
    assert r2.status_code == 409 and "Le programme a changé depuis l&#39;aperçu" in r2.text
    assert _lu(conn, i)["intitule"] == "Chocolat" and "Chocolat" in r2.text
    r3 = _confirmer(client, r2.text)               # l'aperçu recalculé s'importe
    assert "Programme importé" in r3.text and _lu(conn, i)["intitule"] == "Thé"


def test_grain_de_l_empreinte(conn):
    ctx = importation.Contexte(SAMEDI, SAMEDI)
    i = _creer(conn, titre="T", est_tournoi=True)

    def inscrire(pseudo):
        conn.execute("INSERT INTO inscriptions (id_creneau, pseudo, code_desinscription, "
                     "date_inscription) VALUES (?, ?, ?, '2026-01-01')", (i, pseudo, pseudo))
        conn.commit()
    e0 = importation.empreinte(conn, ctx)
    inscrire("Joueur1")
    e1 = importation.empreinte(conn, ctx)
    assert e1 != e0                                # le premier inscrit change les absents
    inscrire("Joueur2")
    assert importation.empreinte(conn, ctx) == e1  # les suivants ne font pas recommencer
    programme.creer_entree(conn, "lieux", "Scène")
    e2 = importation.empreinte(conn, ctx)
    assert e2 != e1
    _creer(conn, titre="Autre")
    assert importation.empreinte(conn, ctx) != e2


def test_renvoyer_le_meme_formulaire_n_importe_pas_deux_fois(client, conn):
    page = _deposer(client, _xlsx(["", "Bon", SAMEDI, time(10), None])).text
    _confirmer(client, page)
    r = _confirmer(client, page)
    assert r.status_code == 409 and len(_tous(conn)) == 1
    assert "Une séance du même nom existe déjà" in r.text


def test_panne_au_milieu_rien_n_est_ecrit(client, conn, monkeypatch, caplog):
    i = _creer(conn, titre="Café")
    avant = _tous(conn)
    r = _deposer(client, _xlsx([f"C{i}", "Thé", SAMEDI, time(14), time(16), "Buvette", "Neuf", ""],
                               ["", "SecretUn", SAMEDI, time(14), None, "Buvette", "", ""],
                               ["", "SecretDeux", SAMEDI, time(15), None, "", "", ""], entetes=LIEU))
    vrai, appels = fiche.ecrire, []

    def panne(c, v):
        appels.append(1)
        if len(appels) == 3:
            raise RuntimeError("SecretDeux")
        return vrai(c, v)
    monkeypatch.setattr(fiche, "ecrire", panne)
    r = _confirmer(client, r.text)
    assert r.status_code == 500 and "rien n&#39;est importé" in r.text
    assert "SecretDeux" not in caplog.text and "Traceback" not in caplog.text
    assert _tous(conn) == avant
    assert programme.lister_liste(conn, "lieux", actifs_seulement=False) == []
    assert "Neuf" not in [t["nom"] for t in programme.lister_types(conn)]
    monkeypatch.setattr(fiche, "ecrire", vrai)
    assert "Programme importé" in _confirmer(client, r.text).text


def test_lieu_apparu_a_la_correction_est_d_abord_propose(client, conn):
    r = _deposer(client, _xlsx(["", "A", SAMEDI, "midi", None, "", "", ""], entetes=LIEU))
    r = _confirmer(client, r.text, remplacer={"l0-debut": "12:00", "l0-lieu": "Buvette"})
    assert r.status_code == 409 and "Créer le lieu « Buvette »" in r.text and _tous(conn) == []
    assert "Programme importé" in _confirmer(client, r.text).text


def test_jeux_lies_et_portes_intacts(client, conn):
    """
    Lot creneaux-7 : « Responsables » est désormais une colonne de la trame (avant, un
    en-tête inconnu, ignoré). Ce test garde ce qu'il prouvait encore : jeux liés et
    gagnant intacts, une colonne absente (la consigne) garde sa valeur, et l'aperçu ne
    MONTRE jamais le texte d'une porte (il ne voyage qu'en champ caché).
    """
    i = _creer(conn, titre="Café")
    programme.lier_jeu(conn, i, "REF-1")
    conn.execute("UPDATE creneaux SET responsables = 'X', consigne_interne = 'Y', gagnant = 'Z'")
    conn.commit()
    entetes = ("Réf", "Jeu", "Titre", "Jour", "Début", "Responsables", "Gagnant")
    r = _deposer(client, _xlsx([f"C{i}", "Autre jeu", "Thé", SAMEDI, time(14), "Camille", "Les As"],
                               ["", "Jeu", "Neuf", SAMEDI, time(14), "Camille", "Les As"],
                               entetes=entetes))
    assert "Camille" not in re.sub(r'value="[^"]*"', "", r.text)
    assert "Les As" not in r.text
    _confirmer(client, r.text)
    assert programme.jeux_element(conn, i) == ["REF-1"]
    a, b = _tous(conn)
    assert a["intitule"] == "Thé"
    assert (a["responsables"], a["consigne_interne"], a["gagnant"]) == ("Camille", "Y", "Z")
    assert (b["responsables"], b["consigne_interne"], b["gagnant"]) == ("Camille", None, None)


def test_un_modifie_garde_sa_publication(client, conn):
    i = _creer(conn, titre="Café")
    conn.execute("UPDATE creneaux SET etat = 'publie'")
    conn.commit()
    _confirmer(client, _deposer(client, _xlsx([f"C{i}", "Thé", SAMEDI, time(14), time(16)])).text)
    assert (_lu(conn, i)["intitule"], _lu(conn, i)["etat"]) == ("Thé", "publie")


# ---------------------------------------------------------------------------
# Capacité des lieux
# ---------------------------------------------------------------------------
def _c(debut, duree=60, boites=None, lieu=1, etat="publie"):
    return {"id_lieu": lieu, "date_heure": debut and f"2026-11-14T{debut}:00+00:00",
            "duree_min": duree, "boites": boites, "etat": etat}


DEUX = [{"id_lieu": 1, "nom": "Scène", "tables": 2}, {"id_lieu": 2, "nom": "Bar", "tables": None}]


def _resume(creneaux):
    return [(d.lieu, d.debut.strftime("%d %H:%M"), d.fin.strftime("%d %H:%M"), d.maximum)
            for d in capacite.depassements(creneaux, DEUX)]


def test_capacite():
    assert _resume([_c("14:00"), _c("14:00")]) == []
    assert _resume([_c("14:00"), _c("14:00"), _c("14:20", 20)]) == \
        [("Scène", "14 14:20", "14 14:40", 3)]
    # Bout à bout : pas de chevauchement.
    assert _resume([_c("14:00", boites=2), _c("15:00", boites=2)]) == []
    # Quatre boîtes pour deux tables : il dépasse seul.
    assert _resume([_c("14:00", boites=4)]) == [("Scène", "14 14:00", "14 15:00", 4)]
    # La nuit.
    assert _resume([_c("22:30", 120, 2), _c("23:30", 120, 1)]) == \
        [("Scène", "14 23:30", "15 00:30", 3)]
    # Deux dépassements qui se touchent n'en font qu'un, avec leur maximum.
    assert _resume([_c("14:00", boites=3), _c("15:00", boites=5)]) == \
        [("Scène", "14 14:00", "14 16:00", 5)]
    # Hors calcul : annulé, sans lieu, sans début, lieu sans nombre de tables.
    assert _resume([_c("14:00", boites=2), _c("14:00", boites=9, etat="annule"),
                    _c("14:00", boites=9, lieu=None), _c(None, boites=9),
                    _c("14:00", boites=9, lieu=2)]) == []
    # Sans durée : une heure, comme les grilles.
    assert _resume([_c("14:00", None, 3)]) == [("Scène", "14 14:00", "14 15:00", 3)]


def test_phrase_de_capacite():
    d = capacite.depassements([_c("16:00", 150, 3)], DEUX)[0]
    assert capacite.phrase(d) == ("Scène, samedi 14 novembre de 17 h à 19 h 30 : "
                                  "3 tables occupées pour 2")


CAPACITE = ("Réf", "Titre", "Jour", "Début", "Fin", "Lieu", "Boîtes")


def test_capacite_dans_l_apercu(client, conn):
    programme.creer_entree(conn, "lieux", "Scène", tables=2)
    i = _creer(conn, titre="A", lieu="Scène", boites="2")
    j = _creer(conn, titre="B", lieu="Scène", date_heure="2026-11-14T20:00", fin="22:00", boites="2")
    phrase = "Scène, samedi 14 novembre de 15 h à 16 h : 3 tables occupées pour 2"
    neuf = ["", "C", SAMEDI, time(15), time(18), "scène", 1]
    r = _deposer(client, _xlsx([f"C{i}", "A", SAMEDI, time(14), time(16), "Scène", 2], neuf,
                               entetes=CAPACITE))
    assert phrase in r.text and r.text.count("tables occupées") == 1
    # Le créneau modifié compte une fois, à sa nouvelle place.
    r = _deposer(client, _xlsx([f"C{i}", "A", SAMEDI, time(10), time(12), "Scène", 2], neuf,
                               entetes=CAPACITE))
    assert "Lieux trop pleins" not in r.text
    # Un absent compte tant qu'on ne l'annule pas.
    tard = ["", "D", SAMEDI, time(20), time(21), "Scène", 1]
    r = _deposer(client, _xlsx([f"C{i}", "A", SAMEDI, time(14), time(16), "Scène", 2], tard,
                               entetes=CAPACITE))
    assert "de 20 h à 21 h : 3 tables" in r.text
    r2 = _confirmer(client, r.text, cocher=[("annuler", str(j))], action="verifier")
    assert "Lieux trop pleins" not in r2.text and 'value="%d" checked' % j in r2.text
    assert "Programme importé" in _confirmer(client, r.text).text     # jamais bloquant


def test_capacite_dans_le_bandeau_de_la_fiche(client, conn):
    programme.creer_entree(conn, "lieux", "Scène", tables=1)
    programme.creer_entree(conn, "lieux", "Loges", tables=1)
    i = _creer(conn, titre="A", lieu="Scène")
    _creer(conn, titre="B", lieu="Loges")
    _creer(conn, titre="C", lieu="Loges")
    page = client.get(f"/creneaux/{i}/modifier?fait=cree").text
    assert "trop plein" not in page
    _creer(conn, titre="D", lieu="Scène", date_heure="2026-11-14T15:00", fin="17:00")
    page = client.get(f"/creneaux/{i}/modifier?fait=modifie").text
    assert "Scène, samedi 14 novembre de 15 h à 16 h : 2 tables occupées pour 1" in page
    assert "Loges, samedi" not in page
    assert "trop plein" not in client.get(f"/creneaux/{i}/modifier").text


# ---------------------------------------------------------------------------
# Sécurité
# ---------------------------------------------------------------------------
def test_fichier_trop_lourd(client, conn, journal_lu):
    r = _deposer(client, b"x" * (trame.TAILLE_MAX_TRAME + 1))
    assert r.status_code == 400 and "trop volumineux" in r.text
    assert journal_lu == [("programme", "programme_import",
                           {"ok": False, "detail": "fichier_trop_lourd"})]


def _zip(**membres) -> bytes:
    sortie = io.BytesIO()
    with zipfile.ZipFile(sortie, "w", zipfile.ZIP_DEFLATED) as zf:
        for nom, contenu in membres.items():
            zf.writestr(nom.replace("__", "/").replace("_xml", ".xml"), contenu)
    return sortie.getvalue()


def test_archive_bombe_refusee_avant_d_ouvrir(client, monkeypatch):
    import openpyxl
    monkeypatch.setattr(openpyxl, "load_workbook", lambda *a, **k: pytest.fail("ouvert"))
    bombe = _zip(xl__workbook_xml=b"<a/>", xl__gros_xml=bytes(trame.TAILLE_MAX_DECOMPRESSEE))
    assert len(bombe) < trame.TAILLE_MAX_TRAME
    r = _deposer(client, bombe)
    assert r.status_code == 400 and "contient trop de choses" in r.text
    entites = _zip(xl__workbook_xml=b'<!DOCTYPE x [<!ENTITY a "aaa">]><x/>')
    assert "pas un classeur Excel lisible" in _deposer(client, entites).text


@pytest.mark.parametrize("contenu", [
    b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(600),                  # .xls, ou .xlsx chiffré
    _zip(mimetype=b"application/vnd.oasis.opendocument.spreadsheet", content_xml=b"<a/>"),  # .ods
    "Titre;Jour;Début\nDuel;14/11/2026;14:00".encode(),                # CSV renommé
    _zip(xl__workbook_xml=b"pas du xml"),
    _xlsx(["", "x", SAMEDI, time(10), None])[:-200],                  # tronqué
])
def test_fichier_illisible_dit_quoi_faire(client, contenu):
    r = _deposer(client, contenu)
    assert r.status_code == 400
    assert "enregistrez-le au format Excel (.xlsx)" in r.text and "collez-les" in r.text
    assert "Traceback" not in r.text and "openpyxl" not in r.text


def test_fichier_vide_ou_absent(client):
    for r in (_deposer(client, b""), client.post(ACCUEIL, files={"autre": ("x", b"x")}),
              _deposer(client, _xlsx())):
        assert r.status_code == 400 and 'role="alert"' in r.text


def test_collage_vide_ou_trop_long(client):
    assert "Rien n&#39;est collé" in client.post(ACCUEIL + "/coller", data={"lignes": "  "}).text
    for texte in ("x" * (2 * trame.MAX_TEXTE + 1), "x" * (trame.TAILLE_MAX_COLLAGE + 1)):
        r = client.post(ACCUEIL + "/coller", data={"lignes": texte})
        assert r.status_code == 400 and "Trop de texte" in r.text


def test_trop_de_lignes(client):
    lignes = [["Titre", "Jour", "Début"]] + [["A", "samedi", "10:00"]] * (trame.MAX_LIGNES + 1)
    r = _coller(client, *lignes)
    assert r.status_code == 400 and "séances" in r.text


def test_apercu_trop_long(client):
    r = client.post(ACCUEIL + "/confirmer", data={"x": "x" * (trame.TAILLE_MAX_APERCU + 1)})
    assert r.status_code == 400 and "rien n&#39;est importé" in r.text
    r = client.post(ACCUEIL + "/confirmer", data={f"x{i}": "1" for i in range(trame.MAX_CHAMPS + 1)})
    assert r.status_code == 400
    r = client.post(ACCUEIL + "/confirmer?action=importer", data={"rien": "x"})
    assert r.status_code == 400 and trame.MESSAGE_RIEN in r.text


def test_le_plus_gros_import_tient_dans_les_bornes(client, conn):
    """Une trame au plafond de lignes passe l'aperçu ET la confirmation."""
    lignes = [["", f"Séance {i}", "samedi", "10:00", "11:00"] for i in range(trame.MAX_LIGNES)]
    r = _coller(client, ["Réf", "Titre", "Jour", "Début", "Fin"], *lignes)
    assert _compte(r.text)["nouveaux"] == trame.MAX_LIGNES
    assert "Programme importé" in _confirmer(client, r.text).text
    assert len(_tous(conn)) == trame.MAX_LIGNES


def test_multipart_ailleurs_toujours_refuse(client):
    for chemin in ("/coller", "/confirmer"):
        assert client.post(ACCUEIL + chemin, files={"f": ("x", b"x")}).status_code == 415


def test_sans_session_admin(anonyme, conn):
    page = {"follow_redirects": False}
    for r in (anonyme.get(ACCUEIL, **page), anonyme.get("/admin/creneaux/trame.xlsx", **page),
              anonyme.get(ACCUEIL + "/confirmer", **page),
              anonyme.post(ACCUEIL, files={"fichier": ("x", b"x")}, **page),
              anonyme.post(ACCUEIL + "/coller", data={"lignes": "x"}, **page),
              anonyme.post(ACCUEIL + "/confirmer", data={"l0-titre": "x"}, **page)):
        assert r.status_code == 303 and r.headers["location"] == "/admin"
    assert _tous(conn) == []


def test_rechargement_d_une_adresse_d_envoi(client):
    for chemin in ("/coller", "/confirmer"):
        r = client.get(ACCUEIL + chemin, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == ACCUEIL


def test_aucun_bouton_de_l_apercu_ne_porte_de_valeur(client):
    """L'action vit dans l'adresse, sans dépendre du script anti double-appui."""
    r = _deposer(client, _xlsx(["", "A", "demain", time(10), None]))
    formulaire = r.text.split("<form", 1)[1].split("</form>")[0]
    boutons = re.findall(r"<button[^>]*>", formulaire)
    assert len(boutons) == 3 and not any(" name=" in b for b in boutons)
    assert "formaction" not in boutons[0]         # Entrée vérifie, n'importe jamais


def test_textes_echappes_dans_l_apercu(client):
    attaque = '"><script>alert(1)</script>'
    r = _deposer(client, _xlsx(["", attaque, SAMEDI, time(10), None],
                               ["", attaque, attaque, time(10), None],
                               entetes=("Réf", "Titre", "Jour", "Début", attaque)))
    assert "<script>alert(1)" not in r.text and r.text.count("&lt;script&gt;alert") >= 3


def test_le_resume_ne_vient_que_de_nombres(client):
    r = client.get(ACCUEIL + "?fait=1&crees=<b>3&modifies=2&annules=99999999999999")
    assert "Programme importé" in r.text and "<b>3" not in r.text
    assert "2 modifiées" in r.text and "99999999999999" not in r.text


# ---------------------------------------------------------------------------
# Journal, visibilité, accès
# ---------------------------------------------------------------------------
def test_journal_nombres_seulement(client, conn, journal_lu):
    i = _creer(conn, titre="Café")
    j = _creer(conn, titre="Absent")
    r = _deposer(client, _xlsx([f"C{i}", "Thé", SAMEDI, time(14), time(16), "Buvette", "Secret", ""],
                               ["", "Neuf", SAMEDI, time(14), None, "", "", ""], entetes=LIEU))
    assert journal_lu == []                       # un aperçu n'est pas un fait
    _confirmer(client, r.text, cocher=[("annuler", str(j))])
    assert journal_lu == [("programme", "programme_import",
                           {"objet": "crees=1 modifies=1 annules=1 lieux=1 types=1"})]
    from app import journal
    assert "programme_import" in journal.ACTIONS
    assert not any(mot in json.dumps(journal_lu) for mot in ("Thé", "Buvette", "Secret", "Neuf"))


def test_tournois_desactives(client, conn):
    i = _creer(conn, titre="Vieux tournoi", est_tournoi=True)
    _regler("tournois", "desactive")
    r = _deposer(client, _xlsx([f"C{i}", "Vieux tournoi", SAMEDI, time(14), time(16), "oui"],
                               ["", "Duel", SAMEDI, time(14), None, "oui"],
                               ["", "Café", SAMEDI, time(14), None, "non"], entetes=GENRE))
    assert _compte(r.text) == {**NUL, "nouveaux": 1, "inchanges": 1, "corriger": 1}
    assert "Le module Tournois est désactivé" in r.text
    r = _confirmer(client, r.text, remplacer={"l1-tournoi": "non"})
    assert "2 séances créées" in r.text
    assert [c["est_tournoi"] for c in _tous(conn)] == [1, 0, 0]


def test_programme_desactive(client, conn):
    i = _creer(conn, titre="Vieil élément")
    _regler("programme", "desactive")
    r = _deposer(client, _xlsx(["", "Café", SAMEDI, time(14), None, "non"],
                               ["", "Duel", SAMEDI, time(14), None, "oui"], entetes=GENRE))
    assert _compte(r.text) == {**NUL, "nouveaux": 1, "inchanges": 0, "corriger": 1, "absents": 1}
    assert "Le module Programme est désactivé" in r.text
    assert importation.ABSENT_MODULE in r.text and not [
        c for c in _champs(r.text) if c == ["annuler", str(i), "checkbox", False]]


def test_deux_modules_desactives(client):
    _regler("tournois", "desactive")
    _regler("programme", "desactive")
    assert "Télécharger la trame" not in client.get(ACCUEIL).text
    assert client.get("/admin/creneaux/trame.xlsx").headers["content-type"].startswith("text/html")


def test_modules_reserves_aux_benevoles(client):
    _regler("tournois", "benevoles")
    _regler("programme", "benevoles")
    assert "Télécharger la trame" in client.get(ACCUEIL).text


def test_lien_du_tableau_de_bord(client):
    assert f'href="{ACCUEIL}"' in client.get("/admin").text
    # La page de gestion elle-même ne pointe pas vers l'import ; le bandeau
    # latéral de l'administration (hors <main>, lot admin-1) le porte.
    gestion = client.get("/programme/gestion").text
    assert "/admin/creneaux" not in gestion.split("<main", 1)[1].split("</main>", 1)[0]


def test_le_module_ne_lit_que_la_base_tournois():
    from pathlib import Path
    racine = Path(importation.__file__).parent
    for nom in ("trame.py", "importation.py", "capacite.py"):
        texte = (racine / nom).read_text()
        assert "app.db" not in texte and "lire_parametre" not in texte, nom


# ---------------------------------------------------------------------------
# L'édition en cours (lot creneaux-4b)
# ---------------------------------------------------------------------------
PASSE = date(2025, 11, 15)                  # le samedi de l'édition précédente


def _regler_date(valeur):
    from app import db
    c = db.get_connection()
    services.ecrire_parametre(c, "evenement_date", valeur)
    c.commit()
    c.close()


def _edition_passee(conn) -> list[int]:
    """Deux séances de l'édition précédente, dont un tournoi joué."""
    ids = [_creer(conn, titre="Duel", est_tournoi=True, lieu="Buvette",
                  date_heure="2025-11-15T14:00", fin="16:00"),
           _creer(conn, titre="Café", lieu="Buvette",
                  date_heure="2025-11-16T10:00", fin="11:00")]
    conn.executemany("INSERT INTO inscriptions (id_creneau, pseudo, code_desinscription, "
                     "date_inscription) VALUES (?, ?, ?, '2025-11-01')",
                     [(ids[0], "Joueur1", "c1"), (ids[0], "Joueur2", "c2")])
    conn.execute("INSERT INTO rencontres (id_creneau, ronde, participant_a, participant_b, "
                 "score_a, score_b, resultat) VALUES (?, 1, 1, 2, 3, 1, 'a')", (ids[0],))
    conn.commit()
    return ids


def _fige(conn, ids) -> list:
    """Tout ce qui est attaché à ces créneaux, colonne par colonne."""
    ou = f"WHERE id_creneau IN ({', '.join(map(str, ids))})"
    return [[tuple(l) for l in conn.execute(f"SELECT * FROM {table} {ou} ORDER BY 1, 2")]
            for table in ("creneaux", "inscriptions", "rencontres", "creneaux_publics",
                          "creneaux_jeux")]


def _texte(page: str) -> str:
    from html import unescape
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", page)).split())


def test_danger_les_seances_passees_ne_sont_pas_absentes(client, conn):
    ids = _edition_passee(conn)
    actuelle = _creer(conn, titre="De cette année")
    r = _deposer(client, _xlsx(["", "Neuf", SAMEDI, time(14), None]))
    assert _compte(r.text)["absents"] == 1
    assert [c[1] for c in _champs(r.text) if c[0] == "annuler"] == [str(actuelle)]
    # Un identifiant passé glissé dans le formulaire n'annule rien.
    avant = _fige(conn, ids)
    r = _confirmer(client, r.text + f'<input type="hidden" name="annuler" value="{ids[1]}">')
    assert "0 annulée" in r.text and _fige(conn, ids) == avant


def test_danger_le_fichier_de_l_an_dernier_redate(client, conn):
    ids = _edition_passee(conn)
    avant = _fige(conn, ids)
    r = _deposer(client, _xlsx([f"C{ids[0]}", "Duel", SAMEDI, time(14), time(16), "oui"],
                               [f"C{ids[1]}", "Café", DIMANCHE, time(10), time(11), "non"],
                               entetes=GENRE))
    assert _compte(r.text) == {**NUL, "nouveaux": 2, "inchanges": 0}
    assert _texte(r.text).count(importation.AVERTISSEMENT_REF_PASSEE) == 2
    r = _confirmer(client, r.text)
    assert "2 séances créées" in r.text and "0 modifiée" in r.text
    assert _fige(conn, ids) == avant
    neufs = _tous(conn)[2:]
    assert [_debut_local(c) for c in neufs] == ["14/11 14:00", "15/11 10:00"]
    assert [c["est_tournoi"] for c in neufs] == [1, 0]
    # Redéposé tel quel, le même fichier le signale.
    r = _deposer(client, _xlsx([f"C{ids[1]}", "Café", DIMANCHE, time(10), time(11), "non"],
                               entetes=GENRE))
    assert f"existe déjà à cette heure (C{neufs[1]['id_creneau']})" in r.text


def test_danger_creer_un_lieu_ne_reecrit_pas_les_seances_passees(client, conn):
    ids = _edition_passee(conn)
    actuelle = _creer(conn, titre="De cette année", lieu="Buvette")
    avant = _fige(conn, ids)
    r = _deposer(client, _xlsx(["", "Neuf", SAMEDI, time(14), None, "Buvette", "", ""],
                               entetes=LIEU))
    assert "1 lieu ajouté" in _confirmer(client, r.text).text
    assert _fige(conn, ids) == avant
    assert _lu(conn, actuelle)["id_lieu"] is not None      # celle de l'édition, oui


def test_danger_reprendre_un_lieu_ne_reecrit_pas_les_seances_passees(client, conn):
    ids = _edition_passee(conn)
    lieu = programme.creer_entree(conn, "lieux", "Terrasse")
    programme.archiver_entree(conn, "lieux", lieu)
    conn.execute("UPDATE creneaux SET lieu_libre = 'Terrasse', id_lieu = NULL")
    conn.commit()
    avant = _fige(conn, ids)
    r = _deposer(client, _xlsx(["", "Neuf", SAMEDI, time(14), None, "Terrasse", "", ""],
                               entetes=LIEU))
    assert "Reprendre le lieu" in r.text
    _confirmer(client, r.text)
    assert _fige(conn, ids) == avant


def _utc(local: str, fold=0) -> str:
    from datetime import timezone
    dt = datetime.fromisoformat(local).replace(tzinfo=FUSEAU_LOCAL, fold=fold)
    return dt.astimezone(timezone.utc).isoformat()


@pytest.mark.parametrize("local, attendu", [
    ("2026-10-15T14:00", True),        # jour égal à la borne
    ("2026-10-15T06:00", True),
    ("2026-10-14T23:30", False),       # la veille
    ("2026-10-15T00:30", False),       # nuit de la veille
    ("2026-10-15T05:59", False),
    ("2026-10-16T00:30", True),        # 0 h 30 le lendemain de la borne
    ("2030-01-01T10:00", True),        # pas de borne de fin
])
def test_portee(local, attendu):
    assert trame.debut_edition(SAMEDI) == date(2026, 10, 15)
    assert trame.en_cours(_utc(local), SAMEDI) is attendu
    assert trame.en_cours(_utc(local), None) is True


@pytest.mark.parametrize("valeur", [None, "", "illisible"])
def test_portee_sans_date(valeur):
    assert trame.en_cours(valeur, SAMEDI)


@pytest.mark.parametrize("premier, dedans, dehors", [
    # Borne le 25 octobre 2026, retour à l'heure d'hiver : 2 h 30 y existe deux fois.
    (date(2026, 11, 24), ["2026-10-25T06:00", "2026-10-26T02:30"],
     ["2026-10-25T02:30", "2026-10-25T05:59", "2026-10-24T23:59"]),
    # Borne le 29 mars 2026, passage à l'heure d'été : 2 h 30 n'existe pas.
    (date(2026, 4, 28), ["2026-03-29T06:00"], ["2026-03-29T01:30", "2026-03-29T03:30"]),
])
def test_portee_changement_d_heure(premier, dedans, dehors):
    for fold in (0, 1):
        assert all(trame.en_cours(_utc(l, fold), premier) for l in dedans)
        assert not any(trame.en_cours(_utc(l, fold), premier) for l in dehors)


@pytest.mark.parametrize("valeur", ["", "illisible", "0001-01-01", "9999-12-31"])
def test_date_d_evenement_vide_ou_illisible(client, conn, valeur):
    """Tout est dans l'édition en cours, et aucun écran ne tombe."""
    ids = _edition_passee(conn)
    _regler_date(valeur)
    page = _texte(client.get(ACCUEIL).text)
    assert "éditions passées comprises" in page and "Régler la date de l'événement" in page
    r = _deposer(client, _trame(client).content)
    assert _compte(r.text) == {**NUL, "inchanges": len(ids)}


def test_date_encore_reglee_sur_l_edition_precedente(client, conn):
    """Averti sur les deux écrans ; le tournoi joué, déplacé d'un an, est à corriger."""
    ids = _edition_passee(conn)
    _regler_date(PASSE.isoformat())
    assert "peut-être celle de l'édition précédente" in _texte(client.get(ACCUEIL).text)
    r = _deposer(client, _xlsx([f"C{ids[0]}", "Duel", SAMEDI, time(14), time(16), "oui"],
                               [f"C{ids[1]}", "Café", date(2025, 11, 16), time(9), time(11), "non"],
                               entetes=GENRE))
    page = _texte(r.text)
    assert "peut-être celle de l'édition précédente" in page
    assert page.count(importation.ERREUR_DEPLACEE.format(jours=trame.MARGE_EDITION.days)) == 1
    assert _compte(r.text) == {**NUL, "inchanges": 0, "modifies": 1, "corriger": 1}


def test_date_passee_borne(client):
    assert not trame.date_passee(None, SAMEDI)
    assert not trame.date_passee(SAMEDI, SAMEDI + trame.MARGE_EDITION)
    assert trame.date_passee(SAMEDI, SAMEDI + trame.MARGE_EDITION + timedelta(days=1))


def test_aller_retour_avec_deux_editions(client, conn):
    anciens = _edition_passee(conn)
    ids = _programme_varie(conn)
    montage = _creer(conn, titre="Montage", date_heure="2026-10-15T09:00", fin="10:00")
    avant = _tous(conn)
    contenu = _trame(client).content
    refs = [c.value for c in load_workbook(io.BytesIO(contenu))["Programme"]["A"][1:] if c.value]
    assert set(refs) == {f"C{i}" for i in [*ids, montage]} and not {
        f"C{i}" for i in anciens} & set(refs)
    r = _deposer(client, contenu)
    assert _compte(r.text) == {**NUL, "inchanges": len(ids) + 1}
    assert "rien à importer" in _confirmer(client, r.text).text
    assert _tous(conn) == avant


def test_trame_de_deux_editions_sans_date_dit_l_annee(client, conn):
    _edition_passee(conn)
    _creer(conn, titre="De cette année")
    _regler_date(None)
    ws = load_workbook(io.BytesIO(_trame(client).content))["Programme"]
    cellules = [c for c in ws["G"][1:] if c.value]
    assert {c.value.year for c in cellules} == {2025, 2026}
    assert all(c.number_format.endswith("dd/mm/yyyy") for c in cellules)


def test_jours_proposes_dans_l_edition(conn):
    _edition_passee(conn)
    assert trame.jours_proposes(conn, SAMEDI) == [SAMEDI, DIMANCHE]
    # Une séance d'avant l'événement n'allonge pas la liste.
    _creer(conn, date_heure="2026-11-01T10:00", fin="")
    assert trame.jours_proposes(conn, SAMEDI) == [SAMEDI, DIMANCHE]


def test_l_ecran_dit_ce_que_la_trame_contient(client):
    page = _texte(client.get(ACCUEIL).text)
    assert "à partir du jeudi 15 octobre 2026 (30 jours avant l'événement)" in page
    assert "Les éditions passées n'y sont pas" in page
    assert "Régler la date" not in page or trame.date_passee(SAMEDI, date.today())


def test_vieille_ligne_hors_edition_laissee_de_cote(client, conn):
    ids = _edition_passee(conn)
    avant = _fige(conn, ids)
    r = _deposer(client, _xlsx([f"C{ids[0]}", "Duel renommé", PASSE, time(15), time(17), "non"],
                               ["", "Neuf", SAMEDI, time(14), None, ""], entetes=GENRE))
    page = _texte(r.text)
    assert _compte(r.text) == {**NUL, "nouveaux": 1, "inchanges": 0}
    assert "1 ligne d'une édition passée, laissée de côté" in page
    assert f"Duel renommé, samedi 15 novembre 2025 à 15:00 (C{ids[0]}, ligne 2)" in page
    assert "1 séance créée" in _confirmer(client, r.text).text
    assert _fige(conn, ids) == avant
    # Rien que de vieilles lignes : rien à importer, et on le dit.
    r = _deposer(client, _xlsx([f"C{ids[1]}", "Café", PASSE, time(10), None]))
    assert "rien à importer" in _confirmer(client, r.text).text
    assert _fige(conn, ids) == avant


def test_vieille_ligne_au_jour_illisible(client, conn):
    ids = _edition_passee(conn)
    avant = _fige(conn, ids)
    r = _deposer(client, _xlsx([f"C{ids[0]}", "Duel", "demain", time(14), time(16)]))
    assert _compte(r.text)["corriger"] == 1
    dedans = _confirmer(client, r.text, remplacer={"l0-jour": "14/11/2026"}, action="verifier")
    assert _compte(dedans.text) == {**NUL, "nouveaux": 1, "inchanges": 0}
    dehors = _confirmer(client, r.text, remplacer={"l0-jour": "15/11/2025"}, action="verifier")
    assert "1 ligne d'une édition passée" in _texte(dehors.text)
    assert _compte(dehors.text) == {**NUL, "inchanges": 0}
    _confirmer(client, dedans.text)
    assert len(_tous(conn)) == 3 and _fige(conn, ids) == avant


def test_vieille_ref_trafiquee_dans_le_formulaire(client, conn):
    """Remplacer une Réf de l'édition par une passée, dans l'aperçu : l'ancienne reste intacte."""
    ids = _edition_passee(conn)
    i = _creer(conn, titre="De cette année")
    avant = _fige(conn, ids)
    page = _deposer(client, _xlsx([f"C{i}", "Changé", SAMEDI, time(14), time(16)])).text
    _confirmer(client, page, remplacer={"l0-ref": f"C{ids[0]}"})
    assert _fige(conn, ids) == avant


@pytest.mark.parametrize("ref", ["", "C999", "zzz"])
def test_faute_d_annee_a_corriger(client, conn, ref):
    r = _deposer(client, _xlsx([ref, "Neuf", PASSE, time(14), None]))
    message = importation.ERREUR_JOUR_PASSE.format(debut="jeudi 15 octobre 2026")
    assert _compte(r.text)["corriger"] == 1 and message in _texte(r.text)
    assert _confirmer(client, r.text).status_code == 409 and _tous(conn) == []
    assert "rien à importer" in _confirmer(client, r.text, action="importer_sans").text
    _confirmer(client, r.text, remplacer={"l0-jour": "14/11/2026"})
    assert [_debut_local(c) for c in _tous(conn)] == ["14/11 14:00"]


def test_seance_deplacee_hors_de_l_edition(client, conn):
    i, sans = _creer(conn, titre="Café"), _creer(conn, titre="Sans", date_heure="", fin="")
    avant = _tous(conn)
    r = _deposer(client, _xlsx([f"C{i}", "Café", date(2025, 11, 14), time(14), time(16)],
                               [f"C{sans}", "Sans", date(2025, 11, 14), time(14), None]))
    assert _compte(r.text)["corriger"] == 2 and "Absents du fichier" not in r.text
    _confirmer(client, r.text, action="importer_sans")
    assert _tous(conn) == avant
    # Dans la marge, la séance se déplace librement.
    r = _deposer(client, _xlsx([f"C{i}", "Café", date(2026, 10, 15), time(14), time(16)]))
    _confirmer(client, r.text)
    assert _debut_local(_lu(conn, i)) == "15/10 14:00"


def test_sans_date_d_evenement_aucune_annulation(client, conn):
    ids = _edition_passee(conn)
    _regler_date(None)
    r = _deposer(client, _xlsx(["", "Neuf", SAMEDI, time(14), None]))
    assert _compte(r.text)["absents"] == 2
    assert not [c for c in _champs(r.text) if c[0] == "annuler"]
    assert "aucune n'est proposée à l'annulation" in _texte(r.text)
    avant = _fige(conn, ids)
    _confirmer(client, r.text + f'<input type="hidden" name="annuler" value="{ids[1]}">')
    assert _fige(conn, ids) == avant and len(_tous(conn)) == 3


@pytest.mark.parametrize("nouvelle", [None, "2025-11-15"])
def test_date_d_evenement_changee_apres_l_apercu(client, conn, nouvelle):
    """La portée dépend de la date : l'empreinte la couvre, rien n'est écrit."""
    ids = _edition_passee(conn)
    r = _deposer(client, _xlsx([f"C{ids[0]}", "Duel", SAMEDI, time(14), time(16)]))
    avant = _tous(conn)
    _regler_date(nouvelle)
    r = _confirmer(client, r.text)
    assert r.status_code == 409 and importation.REFUS_CHANGE in _texte(r.text)
    assert _tous(conn) == avant


def test_capacite_et_doublons_dans_l_edition(client, conn):
    programme.creer_entree(conn, "lieux", "Scène", tables=1)
    for titre in ("A", "B"):
        _creer(conn, titre=titre, lieu="Scène", date_heure="2025-11-15T14:00", fin="16:00")
    neuf = _xlsx(["", "Neuf", SAMEDI, time(14), None])
    assert "Lieux trop pleins" not in _deposer(client, neuf).text
    # Sans date d'événement, tout compte, et l'année se lit.
    _regler_date(None)
    page = _deposer(client, neuf).text
    annee = "" if date.today().year == 2025 else " 2025"
    assert f"Scène, samedi 15 novembre{annee} de 14 h à 16 h : 2 tables" in page


def test_la_phrase_des_inscrits_ne_promet_aucun_ecran():
    assert "page" not in importation.ABSENT_INSCRITS
    assert not any("depuis sa page" in phrase for phrase in trame.MODE_D_EMPLOI)


def test_creer_un_lieu_a_la_main_rattache_toujours_tout(conn):
    """Arbitrage 21 inchangé hors import : la limite ne vaut que pour l'import."""
    ids = _edition_passee(conn)
    lieu = programme.creer_entree(conn, "lieux", "Buvette")
    assert [_lu(conn, i)["id_lieu"] for i in ids] == [lieu, lieu]


# ---------------------------------------------------------------------------
# Grand déplacement d'une séance qui a des inscrits ou des rencontres : à corriger
# ---------------------------------------------------------------------------
def _seance_engagee(conn, par: str) -> int:
    i = _creer(conn, titre="Vieux tournoi", est_tournoi=True)
    if par == "inscription":
        conn.execute("INSERT INTO inscriptions (id_creneau, pseudo, code_desinscription, "
                     "date_inscription) VALUES (?, 'Pseudo', 'code', '2026-11-01')", (i,))
    else:
        conn.execute("INSERT INTO rencontres (id_creneau, ronde) VALUES (?, 1)", (i,))
    conn.commit()
    return i


def _ligne_redatee(i, jour=date(2027, 11, 13)):
    return _xlsx([trame.ref(i), "Vieux tournoi", jour, time(14, 0), time(16, 0)])


ERREUR_REF = importation.ERREUR_DEPLACEE.split(",")[0]


@pytest.mark.parametrize("par", ["inscription", "rencontre"])
@pytest.mark.parametrize("sans_date", [False, True])
def test_grand_deplacement_d_une_seance_engagee_a_corriger(client, conn, par, sans_date):
    """La date de l'événement oubliée (ou absente) ne suffit plus à la déplacer."""
    if sans_date:
        _regler_date(None)
    i = _seance_engagee(conn, par)
    avant = _tous(conn)
    page = _deposer(client, _ligne_redatee(i)).text
    assert _compte(page) == {**NUL, "inchanges": 0, "corriger": 1}
    assert ERREUR_REF in page and 'name="l0-ref"' in page
    assert importation.AVERTISSEMENT_DEPLACEE.format(jours=30) not in page
    # « Importer sans les lignes à corriger » ou une confirmation forcée : rien.
    r = client.post(ACCUEIL + "/confirmer?action=importer",
                    data={n: v for n, v, t, _ in _champs(page) if t != "checkbox"})
    assert r.status_code == 409
    assert _tous(conn) == avant


def test_grand_deplacement_effacer_la_ref_cree_une_seance_nouvelle(client, conn):
    i = _seance_engagee(conn, "inscription")
    avant = _lu(conn, i)
    page = _deposer(client, _ligne_redatee(i)).text
    page = _confirmer(client, page, action="verifier", remplacer={"l0-ref": ""}).text
    assert _compte(page) == {**NUL, "inchanges": 0, "nouveaux": 1, "absents": 1}
    assert importation.ABSENT_INSCRITS in page
    _confirmer(client, page)
    assert _lu(conn, i) == avant
    assert [_debut_local(c) for c in _tous(conn)] == ["14/11 14:00", "13/11 14:00"]


def test_grand_deplacement_corriger_le_jour_suffit(client, conn):
    i = _seance_engagee(conn, "inscription")
    page = _deposer(client, _ligne_redatee(i)).text
    page = _confirmer(client, page, action="verifier", remplacer={"l0-jour": "15/11/2026"}).text
    assert _compte(page) == {**NUL, "inchanges": 0, "modifies": 1}


@pytest.mark.parametrize("ecart, a_corriger", [(30, 0), (31, 1)])
def test_grand_deplacement_borne(client, conn, ecart, a_corriger):
    i = _seance_engagee(conn, "inscription")
    page = _deposer(client, _ligne_redatee(i, SAMEDI + timedelta(days=ecart))).text
    assert _compte(page)["corriger"] == a_corriger


def test_grand_deplacement_sans_inscrit_reste_un_avertissement(client, conn):
    i = _creer(conn, titre="Vieux tournoi", est_tournoi=True)
    page = _deposer(client, _ligne_redatee(i)).text
    assert _compte(page) == {**NUL, "inchanges": 0, "modifies": 1}
    assert importation.AVERTISSEMENT_DEPLACEE.format(jours=30) in page and ERREUR_REF not in page
