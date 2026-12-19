"""
FRÉQUENTATION DES RENDEZ-VOUS (série soirees, lot 2 ; app/frequentation.py).

Ce fichier vérifie :

1. le modèle : une base d'avant le lot reçoit les deux colonnes, NULL
   partout, et rien d'autre ne change ;
2. compter : « + », « − », première venue, incrément atomique sur deux
   connexions, chaque cas « ne jamais bloquer » (− à 0, − sous les
   premières venues, borne, annulé, futur) ;
3. le total saisi : refus avec une phrase par champ, remise à « pas encore
   compté », un rendez-vous futur n'a pas de compteur et
   `_retirer_futurs` ne touche jamais un compté ;
4. le rendez-vous en cours : bornes de la marge, minuit, deux à la fois ;
5. le bilan : « pas encore compté » jamais pris pour 0, annulés à part,
   chaque regroupement, raccourcis de période (année civile, saison à
   cheval sur deux années) ;
6. les écrans, les exports (le `.xlsx` s'ouvre, le PDF n'est pas vide), la
   garde unique sur chaque route neuve, rien de public, le journal, la
   formation, la clôture, `/stats` identique.

Lieux FICTIFS seulement : « Le Bar du Coin », « La Médiathèque ».
"""

from __future__ import annotations

import io
import json
import re
import sqlite3
import threading
from datetime import date, datetime, time, timedelta

import pytest

from app import frequentation, rendez_vous, services
from app.services import FUSEAU_LOCAL
from tests.test_rendez_vous import (  # noqa: F401 — fixtures partagées
    _client, _lieu, _regulier, admin, bases, conn)

LUNDI = date(2026, 11, 30)


def _ponctuel(conn, jour: date, *, debut="20:00", fin="23:00", id_lieu=None,
              type_="soiree", intitule="Soirée jeux") -> int:
    id_lieu = id_lieu or _lieu(conn)
    return rendez_vous.ajouter(conn, {
        "date": jour.isoformat(), "heure_debut": debut, "heure_fin": fin,
        "id_lieu": str(id_lieu), "type": type_, "intitule": intitule,
        "annonce_publique": "1"})


def _a(jour: date, h: int, m: int = 0) -> datetime:
    return datetime.combine(jour, time(h, m), FUSEAU_LOCAL)


def _lu(reponse) -> str:
    """Le texte de la page, entités décodées et blancs ramenés à une espace."""
    import html
    return html.unescape(" ".join(reponse.text.split()))


def _chiffres(conn, ident):
    ligne = conn.execute("SELECT presents, premieres_venues FROM rendez_vous "
                         "WHERE id_rendez_vous = ?", (ident,)).fetchone()
    return tuple(ligne)


# ---------------------------------------------------------------------------
# 1. Le modèle
# ---------------------------------------------------------------------------
def test_une_base_d_avant_recoit_les_colonnes_a_null_et_rien_d_autre_ne_change(tmp_path):
    """Une table `rendez_vous` créée au lot 1 (sans les colonnes) : la
    migration les ajoute, NULL sur chaque ligne, et les autres colonnes
    restent telles quelles."""
    from app import db, models

    chemin = tmp_path / "avant.db"
    ancien = re.sub(r"\s*-- Fréquentation.*?premieres_venues <= presents\)\),",
                    "", models.SCHEMA_RENDEZ_VOUS, flags=re.S)
    assert "presents" not in ancien
    c = sqlite3.connect(chemin)
    c.row_factory = sqlite3.Row
    c.executescript(models.SCHEMA_LIEUX_RENDEZ_VOUS + models.SCHEMA_RENDEZ_VOUS_REGULIERS
                    + ancien)
    c.execute("INSERT INTO lieux_rendez_vous (nom) VALUES ('Le Bar du Coin')")
    c.execute("INSERT INTO rendez_vous (date, heure_debut, heure_fin, id_lieu, type, "
              "intitule, annule, version) VALUES ('2026-11-03', '20:00', '23:00', 1, "
              "'soiree', 'Soirée', 1, 4)")
    c.commit()
    avant = dict(c.execute("SELECT * FROM rendez_vous").fetchone())
    db.init_db(c)
    db.init_db(c)                       # idempotent
    apres = dict(c.execute("SELECT * FROM rendez_vous").fetchone())
    c.close()
    assert apres.pop("presents") is None and apres.pop("premieres_venues") is None
    assert apres == avant


def test_les_contraintes_refusent_l_incoherent(conn):
    ident = _ponctuel(conn, LUNDI)
    for presents, premieres in ((-1, 0), (3, 4), (2, -1)):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE rendez_vous SET presents = ?, premieres_venues = ? "
                         "WHERE id_rendez_vous = ?", (presents, premieres, ident))
    conn.rollback()
    assert _chiffres(conn, ident) == (None, None)


def test_compter_ne_touche_ni_version_ni_retouche(conn):
    ident = _ponctuel(conn, LUNDI)
    avant = conn.execute("SELECT version, retouche FROM rendez_vous").fetchone()
    frequentation.compter(conn, ident, "plus", instant=_a(LUNDI, 21))
    frequentation.saisir(conn, ident, "12", "3", instant=_a(LUNDI, 23))
    assert tuple(conn.execute("SELECT version, retouche FROM rendez_vous").fetchone()) \
        == tuple(avant)


# ---------------------------------------------------------------------------
# 2. Compter
# ---------------------------------------------------------------------------
def test_plus_moins_et_premiere_venue(conn):
    ident = _ponctuel(conn, LUNDI)
    t = _a(LUNDI, 21)
    assert _chiffres(conn, ident) == (None, None)
    assert frequentation.compter(conn, ident, "plus", instant=t) == "plus"
    assert _chiffres(conn, ident) == (1, 0)
    assert frequentation.compter(conn, ident, "plus_premiere", instant=t) == "plus_premiere"
    assert _chiffres(conn, ident) == (2, 1)
    assert frequentation.compter(conn, ident, "moins", instant=t) == "moins"
    assert _chiffres(conn, ident) == (1, 1)
    assert frequentation.compter(conn, ident, "moins_premiere", instant=t) == "moins_premiere"
    assert _chiffres(conn, ident) == (0, 0)


def test_premiere_venue_d_emblee_compte_aussi_un_present(conn):
    ident = _ponctuel(conn, LUNDI)
    frequentation.compter(conn, ident, "plus_premiere", instant=_a(LUNDI, 21))
    assert _chiffres(conn, ident) == (1, 1)


def test_moins_a_zero_ne_change_rien_et_le_dit(conn):
    ident = _ponctuel(conn, LUNDI)
    t = _a(LUNDI, 21)
    assert frequentation.compter(conn, ident, "moins", instant=t) == "rien_a_retirer"
    assert _chiffres(conn, ident) == (None, None)      # toujours « pas encore compté »
    assert frequentation.compter(conn, ident, "moins_premiere", instant=t) == "aucune_premiere"
    frequentation.compter(conn, ident, "plus", instant=t)
    frequentation.compter(conn, ident, "moins", instant=t)
    assert frequentation.compter(conn, ident, "moins", instant=t) == "rien_a_retirer"
    assert _chiffres(conn, ident) == (0, 0)            # compté : zéro présent


def test_moins_sous_les_premieres_venues_baisse_les_deux(conn):
    ident = _ponctuel(conn, LUNDI)
    t = _a(LUNDI, 21)
    for _ in range(2):
        frequentation.compter(conn, ident, "plus_premiere", instant=t)
    assert frequentation.compter(conn, ident, "moins", instant=t) == "moins_aussi_premiere"
    assert _chiffres(conn, ident) == (1, 1)


def test_borne_le_compteur_s_arrete(conn):
    ident = _ponctuel(conn, LUNDI)
    frequentation.saisir(conn, ident, str(frequentation.BORNE), "0", instant=_a(LUNDI, 23))
    assert frequentation.compter(conn, ident, "plus", instant=_a(LUNDI, 23)) == "borne"
    assert _chiffres(conn, ident) == (frequentation.BORNE, 0)


def test_geste_inconnu_rien(conn):
    ident = _ponctuel(conn, LUNDI)
    assert frequentation.compter(conn, ident, "fois_deux", instant=_a(LUNDI, 21)) \
        == "geste_inconnu"
    assert frequentation.compter(conn, 9999, "plus", instant=_a(LUNDI, 21)) == "disparu"


def test_annule_on_ne_compte_pas(conn):
    ident = _ponctuel(conn, LUNDI)
    rendez_vous.annuler(conn, ident, None)
    assert frequentation.compter(conn, ident, "plus", instant=_a(LUNDI, 21)) == "annule"
    assert frequentation.saisir(conn, ident, "5", "", instant=_a(LUNDI, 21)) == "annule"
    assert _chiffres(conn, ident) == (None, None)


def test_futur_pas_de_compteur(conn):
    ident = _ponctuel(conn, LUNDI + timedelta(days=1))
    assert frequentation.compter(conn, ident, "plus", instant=_a(LUNDI, 12)) == "futur"
    assert frequentation.saisir(conn, ident, "5", "", instant=_a(LUNDI, 12)) == "futur"
    assert _chiffres(conn, ident) == (None, None)
    # Le jour même, même le matin : le compteur est ouvert.
    assert frequentation.compter(conn, ident, "plus",
                                 instant=_a(LUNDI + timedelta(days=1), 9)) == "plus"


def test_un_rendez_vous_apres_minuit_se_compte_des_la_marge(conn):
    """Commence à 0 h 30 demain : « en cours » dès 23 h 30 ce soir, donc compté."""
    ident = _ponctuel(conn, LUNDI + timedelta(days=1), debut="00:30", fin="03:00")
    assert frequentation.compter(conn, ident, "plus", instant=_a(LUNDI, 23, 29)) == "futur"
    assert frequentation.compter(conn, ident, "plus", instant=_a(LUNDI, 23, 30)) == "plus"


def test_increment_atomique_sur_deux_connexions(bases, conn):
    """Deux téléphones qui comptent en même temps : aucun appui perdu."""
    from app import db
    ident = _ponctuel(conn, LUNDI)
    n, erreurs = 40, []

    def compter():
        c = db.get_connection()
        try:
            for _ in range(n):
                assert frequentation.compter(c, ident, "plus", instant=_a(LUNDI, 21)) == "plus"
        except Exception as exc:          # remonté au fil principal
            erreurs.append(exc)
        finally:
            c.close()

    fils = [threading.Thread(target=compter) for _ in range(2)]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    assert not erreurs
    assert _chiffres(conn, ident) == (2 * n, 0)


def test_compter_est_un_increment_sql_pas_une_valeur_reecrite():
    """Contrôle du source : l'écriture du « + » est `COALESCE(presents, 0) + 1`."""
    from pathlib import Path
    source = Path("app/frequentation.py").read_text(encoding="utf-8")
    assert "presents = COALESCE(presents, 0) + 1" in source
    assert "with services.transaction(conn):" in source


# ---------------------------------------------------------------------------
# 3. Le total saisi
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("presents, premieres, champ", [
    ("", "3", "presents"),
    ("4", "5", "premieres_venues"),
    ("-2", "", "presents"),
    ("2,5", "", "presents"),
    ("douze", "", "presents"),
    (str(frequentation.BORNE + 1), "", "presents"),
    ("10", "-1", "premieres_venues"),
])
def test_saisie_refusee_une_phrase_par_champ(conn, presents, premieres, champ):
    ident = _ponctuel(conn, LUNDI)
    with pytest.raises(rendez_vous.SaisieRefusee) as refus:
        frequentation.saisir(conn, ident, presents, premieres, instant=_a(LUNDI, 23))
    assert champ in refus.value.erreurs and refus.value.erreurs[champ].endswith(".")
    assert _chiffres(conn, ident) == (None, None)


def test_saisie_puis_correction_puis_effacement(conn):
    ident = _ponctuel(conn, LUNDI)
    t = _a(LUNDI + timedelta(days=3), 10)          # trois jours après : toujours possible
    assert frequentation.saisir(conn, ident, " 12 ", "", instant=t) == "saisi"
    assert _chiffres(conn, ident) == (12, 0)       # premières venues vides : 0
    assert frequentation.saisir(conn, ident, "12", "0", instant=t) == "rien"
    assert frequentation.saisir(conn, ident, "14", "3", instant=t) == "saisi"
    assert _chiffres(conn, ident) == (14, 3)
    assert frequentation.saisir(conn, ident, "", "", instant=t) == "efface"
    assert _chiffres(conn, ident) == (None, None)


def test_retirer_futurs_ne_touche_jamais_un_compte(conn):
    """Le rendez-vous du jour, compté, survit au changement de règle de son
    régulier ; un futur ne peut pas être compté, donc rien de compté ne part."""
    lieu = _lieu(conn)
    ident_reg, _ = _regulier(conn, lieu, jour=LUNDI, jour_semaine=LUNDI.weekday())
    du_jour = conn.execute("SELECT id_rendez_vous FROM rendez_vous WHERE date = ?",
                           (LUNDI.isoformat(),)).fetchone()[0]
    frequentation.saisir(conn, du_jour, "9", "2", instant=_a(LUNDI, 23))
    futur = conn.execute("SELECT id_rendez_vous FROM rendez_vous WHERE date > ? "
                         "ORDER BY date LIMIT 1", (LUNDI.isoformat(),)).fetchone()[0]
    assert frequentation.compter(conn, futur, "plus", instant=_a(LUNDI, 23)) == "futur"
    with services.transaction(conn):
        rendez_vous._retirer_futurs(conn, ident_reg, LUNDI)
    assert _chiffres(conn, du_jour) == (9, 2)
    assert conn.execute("SELECT COUNT(*) FROM rendez_vous WHERE presents IS NOT NULL "
                        "AND date > ?", (LUNDI.isoformat(),)).fetchone()[0] == 0


# ---------------------------------------------------------------------------
# 4. Le rendez-vous en cours
# ---------------------------------------------------------------------------
def test_en_cours_bornes_de_la_marge(conn):
    _ponctuel(conn, LUNDI)                                   # 20 h – 23 h
    def ids(t):
        return [r["id_rendez_vous"] for r in frequentation.rendez_vous_en_cours(conn, t)]
    assert ids(_a(LUNDI, 18, 59)) == []
    assert len(ids(_a(LUNDI, 19))) == 1                      # 1 h avant
    assert len(ids(_a(LUNDI + timedelta(days=1), 2))) == 1   # 3 h après la fin, minuit passé
    assert ids(_a(LUNDI + timedelta(days=1), 2, 1)) == []


def test_en_cours_qui_passe_minuit_reste_a_son_jour(conn):
    ident = _ponctuel(conn, LUNDI, debut="21:00", fin="01:00")
    t = _a(LUNDI + timedelta(days=1), 0, 30)
    (r,) = frequentation.rendez_vous_en_cours(conn, t)
    assert r["id_rendez_vous"] == ident and r["date"] == LUNDI.isoformat()


def test_deux_rendez_vous_en_cours_en_meme_temps(conn):
    a = _ponctuel(conn, LUNDI, debut="18:00", fin="21:00")
    b = _ponctuel(conn, LUNDI, debut="20:00", fin="23:00",
                  id_lieu=rendez_vous.creer_lieu(conn, "La Médiathèque"))
    assert [r["id_rendez_vous"] for r in
            frequentation.rendez_vous_en_cours(conn, _a(LUNDI, 20, 30))] == [a, b]


def test_un_annule_n_est_jamais_en_cours(conn):
    ident = _ponctuel(conn, LUNDI)
    rendez_vous.annuler(conn, ident, None)
    assert frequentation.rendez_vous_en_cours(conn, _a(LUNDI, 21)) == []


# ---------------------------------------------------------------------------
# 5. Le bilan
# ---------------------------------------------------------------------------
def _jeu_de_bilan(conn):
    """Trois mois fictifs : deux lieux, un régulier, un ponctuel, un pas
    encore compté, un annulé (compté avant), un compté à zéro."""
    bar = _lieu(conn)
    media = rendez_vous.creer_lieu(conn, "La Médiathèque")
    debut = date(2026, 9, 1)
    ident_reg, _ = _regulier(conn, bar, jour=debut, jour_semaine=1)   # chaque mardi
    mardis = [r["id_rendez_vous"] for r in
              rendez_vous.lister(conn, depuis=date(2026, 9, 1), jusqu_au=date(2026, 9, 30))]
    assert len(mardis) == 5
    t = _a(date(2026, 10, 15), 12)
    frequentation.saisir(conn, mardis[0], "10", "4", instant=t)
    frequentation.saisir(conn, mardis[1], "20", "2", instant=t)
    frequentation.saisir(conn, mardis[2], "0", "0", instant=t)        # compté : personne
    # mardis[3] : pas encore compté
    frequentation.saisir(conn, mardis[4], "50", "5", instant=t)
    rendez_vous.annuler(conn, mardis[4], None)                       # annulé APRÈS comptage
    # Le régulier a aussi créé octobre et novembre : on ne garde que septembre.
    conn.execute("DELETE FROM rendez_vous WHERE id_regulier = ? AND date >= '2026-10-01'",
                 (ident_reg,))
    conn.commit()
    ponctuel = _ponctuel(conn, date(2026, 10, 3), id_lieu=media, type_="intervention",
                         intitule="Atelier")
    frequentation.saisir(conn, ponctuel, "30", "15", instant=t)
    return {"mardis": mardis, "ponctuel": ponctuel, "regulier": ident_reg,
            "bar": bar, "media": media}


def test_bilan_pas_encore_compte_jamais_pris_pour_zero(conn):
    _jeu_de_bilan(conn)
    b = frequentation.bilan(conn, date(2026, 9, 1), date(2026, 10, 31), jour=date(2026, 11, 1))
    s = b["synthese"]
    assert s["comptes"] == 4 and s["a_completer"] == 1
    assert s["presents"] == 60 and s["premieres"] == 21
    assert s["moyenne"] == 15            # 60 / 4 comptés, pas 60 / 5
    assert round(s["part"], 3) == 0.35
    assert len(b["a_completer"]) == 1 and len(b["annules"]) == 1
    assert "1 rendez-vous passé n'est pas encore compté" in frequentation.phrase_manquants(s)


def test_bilan_par_mois_par_lieu_par_regulier_par_type(conn):
    _jeu_de_bilan(conn)
    b = frequentation.bilan(conn, date(2026, 9, 1), date(2026, 11, 30), jour=date(2026, 11, 1))
    sept, octo, nov = b["par_mois"]
    assert (sept["libelle"], sept["comptes"], sept["presents"], sept["a_completer"]) \
        == ("Septembre 2026", 3, 30, 1)
    assert (octo["comptes"], octo["presents"], octo["premieres"]) == (1, 30, 15)
    assert nov["comptes"] == 0 and nov["presents"] is None and nov["moyenne"] is None
    lieux = {l["libelle"]: l["presents"] for l in b["par_lieu"]}
    assert lieux == {"La Médiathèque": 30, "Le Bar du Coin": 30}
    reg = {l["libelle"]: l["comptes"] for l in b["par_regulier"]}
    assert reg == {"Soirées au Bar du Coin": 3, frequentation.LIBELLE_PONCTUELS: 1}
    assert b["par_regulier"][-1]["libelle"] == frequentation.LIBELLE_PONCTUELS
    types = {l["libelle"]: l["presents"] for l in b["par_type"]}
    assert types == {"Soirée": 30, "Intervention": 30}


def test_bilan_un_deplace_compte_pour_son_lieu_reel_et_son_regulier(conn):
    ids = _jeu_de_bilan(conn)
    rdv = rendez_vous.lire(conn, ids["mardis"][0])
    rendez_vous.modifier(conn, rdv["id_rendez_vous"], {
        "date": rdv["date"], "heure_debut": "20:00", "heure_fin": "23:00",
        "id_lieu": str(ids["media"]), "type": "soiree", "annonce_publique": "1"})
    b = frequentation.bilan(conn, date(2026, 9, 1), date(2026, 10, 31), jour=date(2026, 11, 1))
    lieux = {l["libelle"]: l["presents"] for l in b["par_lieu"]}
    assert lieux == {"La Médiathèque": 40, "Le Bar du Coin": 20}
    reg = {l["libelle"]: l["presents"] for l in b["par_regulier"]}
    assert reg["Soirées au Bar du Coin"] == 30


def test_bilan_a_venir_n_est_pas_a_completer(conn):
    _ponctuel(conn, LUNDI + timedelta(days=10))
    b = frequentation.bilan(conn, LUNDI, LUNDI + timedelta(days=30), jour=LUNDI)
    assert b["synthese"]["a_venir"] == 1 and b["synthese"]["a_completer"] == 0


def test_bilan_vide_aucun_zero_invente(conn):
    b = frequentation.bilan(conn, LUNDI, LUNDI + timedelta(days=30), jour=LUNDI)
    s = b["synthese"]
    assert s["presents"] is None and s["moyenne"] is None and s["part"] is None
    assert frequentation.nombre(s["presents"]) == "—"
    assert frequentation.phrase_synthese(s) == "Aucun rendez-vous compté sur la période."
    assert frequentation.geometrie(b["par_mois"]) is None


def test_raccourcis_annee_civile_et_saison_a_cheval():
    r = {x["code"]: x for x in frequentation.raccourcis(date(2026, 11, 27))}
    assert (r["12-mois"]["du"], r["12-mois"]["au"]) == (date(2025, 12, 1), date(2026, 11, 30))
    assert (r["annee-2026"]["du"], r["annee-2026"]["au"]) == (date(2026, 1, 1), date(2026, 12, 31))
    assert "annee-2025" in r
    assert (r["saison-2026"]["du"], r["saison-2026"]["au"]) == (date(2026, 9, 1), date(2027, 8, 31))
    assert r["saison-2026"]["libelle"] == "Saison 2026-2027"
    assert (r["saison-2025"]["du"], r["saison-2025"]["au"]) == (date(2025, 9, 1), date(2026, 8, 31))
    # En août, la saison en cours a commencé l'année d'avant.
    r = {x["code"]: x for x in frequentation.raccourcis(date(2027, 8, 31))}
    assert r["saison-2026"]["au"] == date(2027, 8, 31) and "saison-2027" not in r


def test_choisir_periode_jamais_d_erreur():
    jour = date(2026, 11, 27)
    p = frequentation.choisir_periode(None, "2026-10-31", "2026-09-01", jour)
    assert (p["du"], p["au"]) == (date(2026, 9, 1), date(2026, 10, 31)) and p["note"]
    p = frequentation.choisir_periode(None, "pas une date", "", jour)
    assert p["raccourci"] == "12-mois" and p["note"]
    p = frequentation.choisir_periode("annee-1999", None, None, jour)
    assert p["raccourci"] == "12-mois" and p["note"] is None
    p = frequentation.choisir_periode("saison-2025", "2020-01-01", "2020-02-01", jour)
    assert p["du"] == date(2025, 9, 1)               # le raccourci l'emporte


def test_geometrie_empilee_un_axe_depuis_zero(conn):
    _jeu_de_bilan(conn)
    b = frequentation.bilan(conn, date(2026, 9, 1), date(2026, 11, 30), jour=date(2026, 11, 1))
    geo = frequentation.geometrie(b["par_mois"])
    assert geo["graduations"][0]["valeur"] == 0
    assert [g["valeur"] for g in geo["graduations"]] == [0, 10, 20, 30]
    plein, hachuree = geo["barres"][0], geo["barres"][1]
    assert (plein["serie"], hachuree["serie"]) == ("plein", "hachuree")
    # Empilées : la hachurée commence où finit la pleine, et ensemble = 30.
    assert hachuree["y"] + hachuree["hauteur"] == pytest.approx(plein["y"], abs=0.11)
    assert plein["hauteur"] + hachuree["hauteur"] == pytest.approx(
        frequentation.HAUTEUR, abs=0.2)
    assert len(geo["survols"]) == 3 and "aucun rendez-vous compté" in geo["survols"][2]["titre"]
    assert len(geo["etiquettes"]) == 1


def test_geometrie_au_dela_du_plafond_de_mois():
    lignes = [{"comptes": 1, "presents": 1, "premieres": 0, "deja_venus": 1,
               "libelle": "x", "mois": date(2020, 1, 1)}] * (frequentation.MAX_MOIS_GRAPHIQUE + 1)
    assert frequentation.geometrie(lignes) is None


# ---------------------------------------------------------------------------
# 6. Écrans, exports, garde, public, journal, formation, clôture, /stats
# ---------------------------------------------------------------------------
@pytest.fixture
def maintenant_fixe(monkeypatch):
    """Fige « maintenant » au lundi 30 novembre 2026, 21 h."""
    instant = _a(LUNDI, 21)
    monkeypatch.setattr(frequentation, "maintenant", lambda: instant)
    monkeypatch.setattr(rendez_vous, "aujourd_hui", lambda: LUNDI)
    return instant


def test_accueil_montre_le_rendez_vous_en_cours_et_compte(admin, conn, maintenant_fixe):
    ident = _ponctuel(conn, LUNDI)
    page = admin.get("/admin/rendez-vous").text
    assert "En ce moment" in page and f'id="compteur-{ident}"' in page
    # Lot agenda-4 : la page est devenue le calendrier, le compteur reste en tête.
    assert page.index("En ce moment") < page.index('<details class="rdv-lieu"')
    for _ in range(5):
        r = admin.post(f"/admin/rendez-vous/{ident}/compter",
                       data={"geste": "plus", "retour": "accueil"}, follow_redirects=False)
        assert r.status_code == 303
        assert r.headers["location"] == (f"/admin/rendez-vous?compte=plus&rdv={ident}"
                                         f"#compteur-{ident}")
    page = admin.get(r.headers["location"]).text
    assert 'role="status"' in page and "5 présents, dont 0 première venue" in page


def test_les_boutons_ne_bougent_pas_d_un_appui_a_l_autre(admin, conn, maintenant_fixe):
    """Vu à l'essai réel : une phrase de résultat AU-DESSUS des boutons, de
    deux à quatre lignes selon le geste, les déplaçait entre deux appuis, et
    le pouce tombait sur l'autre bouton. Les chiffres, puis les boutons, puis
    la phrase ; et l'envoi du total revient ancré sur son formulaire."""
    ident = _ponctuel(conn, LUNDI)
    admin.post(f"/admin/rendez-vous/{ident}/compter", data={"geste": "plus_premiere"})
    for page in (admin.get(f"/admin/rendez-vous?compte=plus_premiere&rdv={ident}").text,
                 admin.get(f"/admin/rendez-vous/{ident}?compte=plus_premiere&rdv={ident}").text):
        bloc = page[page.index(f'id="compteur-{ident}"'):]
        assert bloc.index("rdv-compteur-chiffres") < bloc.index("+ 1 présent") \
            < bloc.index("+ 1 première venue") < bloc.index('role="status"')
    fiche = admin.get(f"/admin/rendez-vous/{ident}").text
    assert f'action="/admin/rendez-vous/{ident}/frequentation#total"' in fiche


def test_fiche_compteur_et_total(admin, conn, maintenant_fixe):
    ident = _ponctuel(conn, LUNDI)
    r = admin.post(f"/admin/rendez-vous/{ident}/compter",
                   data={"geste": "plus_premiere", "retour": "fiche"}, follow_redirects=True)
    assert "Une première venue de plus" in r.text and "1 présent, dont 1 première venue" in r.text
    r = admin.post(f"/admin/rendez-vous/{ident}/frequentation",
                   data={"presents": "3", "premieres_venues": "7"})
    assert r.status_code == 400
    assert 'aria-invalid="true"' in r.text and 'role="alert"' in r.text
    assert 'value="7"' in r.text and 'value="3"' in r.text            # formulaire rempli
    r = admin.post(f"/admin/rendez-vous/{ident}/frequentation",
                   data={"presents": "12", "premieres_venues": "4"}, follow_redirects=True)
    assert "Fréquentation enregistrée." in r.text and "12 présents, dont 4" in r.text
    r = admin.post(f"/admin/rendez-vous/{ident}/frequentation",
                   data={"presents": "", "premieres_venues": ""}, follow_redirects=True)
    assert "Comptage effacé" in r.text
    assert _chiffres(conn, ident) == (None, None)


def test_fiche_d_un_annule_propose_retablir(admin, conn, maintenant_fixe):
    ident = _ponctuel(conn, LUNDI)
    rendez_vous.annuler(conn, ident, None)
    page = admin.get(f"/admin/rendez-vous/{ident}").text
    assert "on ne le compte pas" in page
    assert f'action="/admin/rendez-vous/{ident}/retablir"' in page
    assert f'/admin/rendez-vous/{ident}/compter' not in page
    r = admin.post(f"/admin/rendez-vous/{ident}/compter", data={"geste": "plus"},
                   follow_redirects=True)
    assert "est annulé" in r.text and 'role="alert"' in r.text


def test_fiche_d_un_futur_sans_compteur(admin, conn, maintenant_fixe):
    ident = _ponctuel(conn, LUNDI + timedelta(days=7))
    page = admin.get(f"/admin/rendez-vous/{ident}").text
    assert "Le compteur s'ouvre le jour du rendez-vous" in page
    assert f'/admin/rendez-vous/{ident}/compter' not in page


def test_supprimer_un_compte_cite_le_chiffre(admin, conn, maintenant_fixe):
    ident = _ponctuel(conn, LUNDI)
    frequentation.saisir(conn, ident, "8", "1", instant=maintenant_fixe)
    page = " ".join(admin.get(f"/admin/rendez-vous/{ident}").text.split())
    assert "8 présents, dont 1 première venue) : ces chiffres partent avec lui" in page
    assert "Je confirme la suppression de ce rendez-vous et de sa fréquentation" in page
    r = admin.post(f"/admin/rendez-vous/{ident}/supprimer", data={"confirmation": "oui"},
                   follow_redirects=False)
    assert r.status_code == 303


def test_passes_disent_compte_ou_pas_encore(admin, conn, maintenant_fixe):
    a = _ponctuel(conn, LUNDI - timedelta(days=7))
    _ponctuel(conn, LUNDI - timedelta(days=14), id_lieu=rendez_vous.creer_lieu(conn, "La Médiathèque"))
    frequentation.saisir(conn, a, "11", "2", instant=maintenant_fixe)
    page = admin.get("/admin/rendez-vous/passes").text
    assert "11 présents, dont 2 premières venues" in page and "Pas encore compté" in page


def test_bilan_page_et_exports(admin, conn, maintenant_fixe):
    _jeu_de_bilan(conn)
    page = admin.get("/admin/rendez-vous/bilan?du=2026-09-01&au=2026-10-31")
    assert page.status_code == 200
    t = _lu(page)
    assert "60 présents sur 4 rendez-vous comptés, soit 15,0 en moyenne" in t
    assert "1 rendez-vous passé n'est pas encore compté" in t
    assert "1 rendez-vous annulé, hors bilan" in t
    assert 'class="graph-hachuree"' in t and 'id="hachures-premieres"' in t
    assert t.count("<h1") == 1
    r = admin.get("/admin/rendez-vous/bilan/export.xlsx?du=2026-09-01&au=2026-10-31")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(r.content))
    from app import exports
    assert tuple(wb.sheetnames) == (exports.FEUILLES_FREQUENTATION + exports.FEUILLES_JEUX
                                    + (exports.FEUILLE_VALISES,))
    assert wb["Synthèse"]["B8"].value == 60
    assert wb["Par mois"]["D5"].value == 30
    r = admin.get("/admin/rendez-vous/bilan/export.pdf?raccourci=12-mois")
    assert r.status_code == 200 and r.content.startswith(b"%PDF") and len(r.content) > 2000
    from tests.outils_pdf import texte_pdf
    texte = texte_pdf(r.content)
    assert "60 présents sur 4 rendez-vous comptés" in texte


def test_bilan_saisie_illisible_jamais_d_erreur(admin, maintenant_fixe):
    r = admin.get("/admin/rendez-vous/bilan?du=hier&au=demain")
    assert r.status_code == 200 and "n'ont pas pu être lues" in _lu(r)
    r = admin.get("/admin/rendez-vous/bilan?raccourci=%3Cscript%3E")
    assert r.status_code == 200
    assert 'href="/admin/rendez-vous/bilan?raccourci=12-mois"\n             aria-current="true"' \
        in r.text


NOUVELLES_ROUTES = (("GET", "/admin/rendez-vous/bilan"),
                    ("GET", "/admin/rendez-vous/bilan/export.xlsx"),
                    ("GET", "/admin/rendez-vous/bilan/export.pdf"),
                    ("POST", "/admin/rendez-vous/1/compter"),
                    ("POST", "/admin/rendez-vous/1/frequentation"))


@pytest.mark.parametrize("methode, chemin", NOUVELLES_ROUTES)
def test_nouvelles_routes_refusees_sans_session(bases, conn, methode, chemin):
    ident = _ponctuel(conn, rendez_vous.aujourd_hui())
    assert ident == 1
    r = _client().request(methode, chemin, data={"geste": "plus", "presents": "9"},
                          follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/admin?suite=")
    assert _chiffres(conn, ident) == (None, None)


def test_rien_de_public(bases, conn, maintenant_fixe):
    from app.modules import ecrire_etat_module
    ecrire_etat_module(conn, "rendez_vous", "tous")
    ident = _ponctuel(conn, LUNDI)
    frequentation.saisir(conn, ident, "4321", "1234", instant=maintenant_fixe)
    c = _client()
    for chemin in ("/rendez-vous", "/rendez-vous/agenda.ics", f"/rendez-vous/{ident}/agenda.ics"):
        r = c.get(chemin)
        assert r.status_code == 200, chemin
        assert "4321" not in r.text and "1234" not in r.text
        assert "première venue" not in r.text and "Présents" not in r.text
        assert 'id="en-cours-titre"' not in r.text and "Gérer les rendez-vous" not in r.text


def test_le_bureau_compte_depuis_nos_rendez_vous(admin, conn, maintenant_fixe):
    """Le menu « Nos rendez-vous » mène le bureau au compteur : au téléphone,
    en pleine soirée, c'est le chemin qu'il prend. Le geste revient sur la
    page publique, ancré sur le compteur, le chiffre relu en base."""
    from app.modules import ecrire_etat_module
    ecrire_etat_module(conn, "rendez_vous", "tous")
    ident = _ponctuel(conn, LUNDI)
    page = admin.get("/rendez-vous").text
    assert "En ce moment" in page and f'id="compteur-{ident}"' in page
    assert 'name="retour" value="publique"' in page
    assert page.index("En ce moment") < page.index("Gérer les rendez-vous")
    for _ in range(3):
        r = admin.post(f"/admin/rendez-vous/{ident}/compter",
                       data={"geste": "plus", "retour": "publique"}, follow_redirects=False)
        assert r.status_code == 303
        assert r.headers["location"] == f"/rendez-vous?compte=plus&rdv={ident}#compteur-{ident}"
    page = _lu(admin.get(r.headers["location"]))
    assert 'role="status"' in page and "3 présents, dont 0 première venue" in page


def test_un_rendez_vous_non_annonce_se_compte_aussi_depuis_la_page_publique(
        admin, conn, maintenant_fixe):
    """La carte du bureau ne suit pas l'annonce publique : un rendez-vous
    réservé aux membres se compte aussi ; la liste publique, elle, ne le
    montre toujours pas."""
    from app.modules import ecrire_etat_module
    ecrire_etat_module(conn, "rendez_vous", "tous")
    id_lieu = _lieu(conn)
    ident = rendez_vous.ajouter(conn, {
        "date": LUNDI.isoformat(), "heure_debut": "20:00", "heure_fin": "23:00",
        "id_lieu": str(id_lieu), "type": "soiree", "intitule": "Soirée membres"})
    page = admin.get("/rendez-vous").text
    assert f'id="compteur-{ident}"' in page
    assert "Soirée membres" not in _client().get("/rendez-vous").text


def test_hors_rendez_vous_le_bureau_a_le_lien_de_gestion(admin, conn, maintenant_fixe):
    from app.modules import ecrire_etat_module
    ecrire_etat_module(conn, "rendez_vous", "tous")
    page = _lu(admin.get("/rendez-vous"))
    assert "Pour le bureau" in page and "Aucun rendez-vous en cours" in page
    assert 'href="/admin/rendez-vous"' in page and "rdv-compteur" not in page


def test_journal_saisie_effacement_exports_jamais_le_compteur(admin, conn, maintenant_fixe,
                                                              _journal_isole):
    ident = _ponctuel(conn, LUNDI)
    admin.post(f"/admin/rendez-vous/{ident}/compter", data={"geste": "plus"})
    admin.post(f"/admin/rendez-vous/{ident}/frequentation",
               data={"presents": "5", "premieres_venues": "1"})
    admin.post(f"/admin/rendez-vous/{ident}/frequentation",
               data={"presents": "", "premieres_venues": ""})
    admin.get("/admin/rendez-vous/bilan/export.xlsx")
    admin.get("/admin/rendez-vous/bilan/export.pdf")
    lignes = [json.loads(l) for l in _journal_isole.read_text(encoding="utf-8").splitlines()
              if l.strip()]
    actions = [(l["action"], l.get("ref"), l.get("objet")) for l in lignes
               if l["module"] == "rendez_vous"]
    assert ("frequentation_saisie", str(ident), None) in actions
    assert ("frequentation_effacee", str(ident), None) in actions
    assert ("frequentation_exportee", None, "xlsx") in actions
    assert ("frequentation_exportee", None, "pdf") in actions
    assert len([a for a in actions if a[0].startswith("frequentation")]) == 4


def test_formation_remet_les_comptages_a_pas_encore_compte(bases, conn):
    from app import formation
    ident = _ponctuel(conn, LUNDI)
    frequentation.saisir(conn, ident, "7", "2", instant=_a(LUNDI, 23))
    formation._vider_base_pret(conn)
    assert _chiffres(conn, ident) == (None, None)
    assert conn.execute("SELECT COUNT(*) FROM rendez_vous").fetchone()[0] == 1


def test_cloture_de_fin_d_evenement_ne_touche_pas_aux_comptages(bases, conn):
    ident = _ponctuel(conn, LUNDI)
    frequentation.saisir(conn, ident, "7", "2", instant=_a(LUNDI, 23))
    photo = [tuple(l) for l in conn.execute("SELECT * FROM rendez_vous ORDER BY 1")]
    services.cloturer_evenement(conn)
    assert [tuple(l) for l in conn.execute("SELECT * FROM rendez_vous ORDER BY 1")] == photo


def test_stats_identique_avec_ou_sans_frequentation(bases, conn):
    """/stats ne lit rien du module : la page et l'export Excel sont les mêmes
    avant et après avoir compté des rendez-vous (l'export comparé feuille à
    feuille, cellule à cellule : ses octets portent une date de création)."""
    from openpyxl import load_workbook

    from app.modules import ecrire_etat_module
    ecrire_etat_module(conn, "stats", "tous")
    c = _client()

    def capture():
        page = c.get("/stats")
        assert page.status_code == 200
        wb = load_workbook(io.BytesIO(c.get("/stats/export.xlsx").content))
        cellules = {f.title: [[x.value for x in ligne] for ligne in f.iter_rows()]
                    for f in wb.worksheets}
        return page.text, cellules

    avant = capture()
    ident = _ponctuel(conn, LUNDI)
    frequentation.saisir(conn, ident, "99", "9", instant=_a(LUNDI, 23))
    assert capture() == avant


def test_aucun_import_d_une_autre_base():
    from pathlib import Path
    source = Path("app/frequentation.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from|import) app\.(tournoi|planning)", source, re.M)
