"""
LES JEUX D'UN RENDEZ-VOUS (série soirees, lot 3 ; app/jeux_rendez_vous.py).

Ce fichier vérifie :

1. le modèle : deux tables neuves, idempotentes, clés étrangères (cascade
   depuis le rendez-vous, aucune depuis la boîte ni l'emplacement), libération
   d'un QR éphémère qui suit la boîte ;
2. les emplacements d'un rendez-vous : celui du lieu (lu à chaque fois, donc
   un lieu relié après coup suit), les ajouts, un emplacement archivé, un lieu
   sans emplacement ;
3. noter au scan : « Joué ce soir » présent (admin, rendez-vous en cours) et
   absent (jeton seul, aucun rendez-vous, rendez-vous annulé), deux
   rendez-vous en cours, double scan, jeu hors emplacements et son issue,
   annulation, retour au scanner ;
4. la liste de fin : ajout, retrait, jeux hors emplacements, boîte retirée,
   rendez-vous futur refusé, une note faite au scan pendant qu'on remplit la
   liste n'est pas décochée ;
5. le mode rangement pendant un rendez-vous : contexte effectif, cookie
   incohérent dans les deux sens, menu, lectures de `rangement_contexte`
   inchangées hors mode rangement ;
6. le bilan des jeux, la vue commune, la suppression, le journal, la
   formation, la clôture, `/stats` identique, et le prêt inchangé pour le
   bénévole.

Lieux FICTIFS seulement : « Le Bar du Coin », « La Médiathèque ».
"""

from __future__ import annotations

import io
import json
import re
import sqlite3
from datetime import date, datetime, time, timedelta

import pytest

from app import frequentation, jeux_rendez_vous as jeux, rendez_vous, services
from app.services import FUSEAU_LOCAL
from tests.test_rendez_vous import (  # noqa: F401 — fixtures partagées
    MOT_DE_PASSE, _client, _lieu, admin, bases, conn)

LUNDI = date(2026, 11, 30)
JETON = "jeton-benevole-de-test-assez-long-pour-passer-1234"


def _a(jour: date, h: int, m: int = 0) -> datetime:
    return datetime.combine(jour, time(h, m), FUSEAU_LOCAL)


def _lu(reponse) -> str:
    import html
    return html.unescape(" ".join(reponse.text.split()))


@pytest.fixture
def maintenant_fixe(monkeypatch):
    """« Maintenant » : le lundi 30 novembre 2026, 21 h."""
    instant = _a(LUNDI, 21)
    monkeypatch.setattr(frequentation, "maintenant", lambda: instant)
    monkeypatch.setattr(rendez_vous, "aujourd_hui", lambda: LUNDI)
    return instant


def _emplacement(conn, nom) -> int:
    return services.creer_emplacement_rangement(conn, nom)


def _jeu(conn, nom, id_emplacement=None) -> str:
    ident = services.creer_jeu(conn, nom, type_jeu="Jeu")["id_exemplaire"]
    if id_emplacement:
        services.affecter_emplacement(conn, ident, "local", id_emplacement)
    return ident


def _ponctuel(conn, jour=LUNDI, *, debut="20:00", fin="23:00", id_lieu=None,
              intitule="Soirée jeux") -> int:
    id_lieu = id_lieu or _lieu(conn)
    return rendez_vous.ajouter(conn, {
        "date": jour.isoformat(), "heure_debut": debut, "heure_fin": fin,
        "id_lieu": str(id_lieu), "type": "soiree", "intitule": intitule,
        "annonce_publique": "1"})


@pytest.fixture
def soiree(conn):
    """Le Bar du Coin, relié à « Armoire du bar » qui porte Catan et Azul ;
    une valise à part porte Dixit ; Carcassonne n'est rangé nulle part."""
    armoire = _emplacement(conn, "Armoire du bar")
    valise = _emplacement(conn, "Valise 1")
    lieu = _lieu(conn, id_emplacement=str(armoire))
    ident = _ponctuel(conn, id_lieu=lieu)
    return {"rdv": ident, "lieu": lieu, "armoire": armoire, "valise": valise,
            "catan": _jeu(conn, "Catan", armoire), "azul": _jeu(conn, "Azul", armoire),
            "dixit": _jeu(conn, "Dixit", valise), "carcassonne": _jeu(conn, "Carcassonne")}


def _notes(conn, ident):
    return sorted(l[0] for l in conn.execute(
        "SELECT id_exemplaire FROM rendez_vous_jeux_joues WHERE id_rendez_vous = ?", (ident,)))


@pytest.fixture
def benevole(bases, monkeypatch):
    monkeypatch.setenv("PRET_TOKEN", JETON)
    c = _client()
    c.cookies.set("jeton_pret", JETON)
    return c


# ---------------------------------------------------------------------------
# 1. Le modèle
# ---------------------------------------------------------------------------
def test_init_db_cree_les_deux_tables_et_reste_idempotent(conn, soiree):
    from app import db
    tables = {l[0] for l in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"rendez_vous_emplacements", "rendez_vous_jeux_joues"} <= tables
    jeux.ajouter_emplacement(conn, soiree["rdv"], soiree["valise"])
    jeux.noter(conn, soiree["rdv"], soiree["catan"], instant=_a(LUNDI, 21))
    db.init_db(conn)
    db.init_db(conn)
    assert _notes(conn, soiree["rdv"]) == [soiree["catan"]]
    assert jeux.ids_emplacements(conn, soiree["rdv"]) == [soiree["armoire"], soiree["valise"]]


def test_cles_etrangeres_cascade_depuis_le_rendez_vous_seulement(conn):
    def fk(table):
        return {(l["table"], l["on_delete"]) for l in conn.execute(
            f"PRAGMA foreign_key_list({table})")}
    assert fk("rendez_vous_jeux_joues") == {("rendez_vous", "CASCADE"),
                                            ("exemplaires", "NO ACTION")}
    assert fk("rendez_vous_emplacements") == {("rendez_vous", "CASCADE"),
                                              ("emplacements_rangement", "NO ACTION")}


def test_aucune_colonne_ne_designe_une_personne_ni_texte_libre(conn):
    for table in ("rendez_vous_emplacements", "rendez_vous_jeux_joues"):
        colonnes = {l[1] for l in conn.execute(f"PRAGMA table_info({table})")}
        assert colonnes <= {"id_rendez_vous", "id_emplacement", "id_exemplaire", "note_le"}


def test_la_liberation_d_un_qr_ephemere_emporte_ses_notes(conn, soiree):
    assert "rendez_vous_jeux_joues" in services.TABLES_CODE_DE_BOITE


def test_supprimer_un_emplacement_porte_par_un_rendez_vous_est_refuse_sans_erreur(conn, soiree):
    vide = _emplacement(conn, "Carton vide")
    jeux.ajouter_emplacement(conn, soiree["rdv"], vide)
    assert services.supprimer_emplacement_rangement(conn, vide) is False
    lieu_seul = _emplacement(conn, "Étagère du lieu")
    _lieu(conn, "La Médiathèque", id_emplacement=str(lieu_seul))
    assert services.supprimer_emplacement_rangement(conn, lieu_seul) is False
    libre = _emplacement(conn, "Libre")
    assert services.supprimer_emplacement_rangement(conn, libre) is True


# ---------------------------------------------------------------------------
# 2. Les emplacements d'un rendez-vous
# ---------------------------------------------------------------------------
def test_les_emplacements_sont_celui_du_lieu_puis_les_ajouts(conn, soiree):
    assert [e["nom"] for e in jeux.emplacements(conn, soiree["rdv"])] == ["Armoire du bar"]
    assert jeux.ajouter_emplacement(conn, soiree["rdv"], soiree["valise"]) == "ajoute"
    assert jeux.ajouter_emplacement(conn, soiree["rdv"], soiree["valise"]) == "deja"
    assert jeux.ajouter_emplacement(conn, soiree["rdv"], soiree["armoire"]) == "deja"
    assert jeux.ajouter_emplacement(conn, soiree["rdv"], "abc") == "inconnu"
    assert jeux.ajouter_emplacement(conn, 999, soiree["valise"]) == "disparu"
    liste = jeux.emplacements(conn, soiree["rdv"])
    assert [(e["nom"], e["du_lieu"]) for e in liste] == [("Armoire du bar", True),
                                                       ("Valise 1", False)]
    assert jeux.retirer_emplacement(conn, soiree["rdv"], soiree["armoire"]) == "rien"
    assert jeux.retirer_emplacement(conn, soiree["rdv"], soiree["valise"]) == "retire"


def test_un_lieu_sans_emplacement(conn):
    ident = _ponctuel(conn, id_lieu=_lieu(conn, "La Médiathèque"))
    assert jeux.emplacements(conn, ident) == []
    assert jeux.liste_de_fin(conn, ident)["groupes"] == []


def test_un_emplacement_archive_reste_affiche_et_ne_s_ajoute_plus(conn, soiree):
    jeux.ajouter_emplacement(conn, soiree["rdv"], soiree["valise"])
    services.archiver_emplacement_rangement(conn, soiree["valise"])
    liste = jeux.emplacements(conn, soiree["rdv"])
    assert ("Valise 1", 0) in [(e["nom"], e["actif"]) for e in liste]
    autre = _ponctuel(conn, LUNDI + timedelta(days=7), id_lieu=soiree["lieu"])
    assert jeux.ajouter_emplacement(conn, autre, soiree["valise"]) == "inconnu"


def test_relier_le_lieu_a_un_autre_emplacement_suit_pour_ses_rendez_vous(conn, soiree):
    nouveau = _emplacement(conn, "Armoire neuve")
    rendez_vous.modifier_lieu(conn, soiree["lieu"], "Le Bar du Coin", None, str(nouveau))
    assert [e["nom"] for e in jeux.emplacements(conn, soiree["rdv"])] == ["Armoire neuve"]


def test_un_ajout_devenu_celui_du_lieu_n_apparait_qu_une_fois(conn, soiree):
    jeux.ajouter_emplacement(conn, soiree["rdv"], soiree["valise"])
    rendez_vous.modifier_lieu(conn, soiree["lieu"], "Le Bar du Coin", None,
                              str(soiree["valise"]))
    liste = jeux.emplacements(conn, soiree["rdv"])
    assert [(e["nom"], e["du_lieu"]) for e in liste] == [("Valise 1", True)]


def test_ecrans_ajouter_et_retirer_un_emplacement(admin, conn, soiree, maintenant_fixe):
    r = admin.post(f"/admin/rendez-vous/{soiree['rdv']}/emplacements",
                   data={"id_emplacement": str(soiree["valise"])})
    assert r.status_code == 200 and "Emplacement ajouté" in _lu(r)
    page = _lu(admin.get(f"/admin/rendez-vous/{soiree['rdv']}"))
    assert "Jeux disponibles" in page and "Valise 1" in page and "Dixit" in page
    r = admin.post(f"/admin/rendez-vous/{soiree['rdv']}/emplacements/{soiree['valise']}/retirer")
    assert "Emplacement retiré" in _lu(r)
    assert jeux.ids_emplacements(conn, soiree["rdv"]) == [soiree["armoire"]]


def test_fiche_d_un_rendez_vous_dont_le_lieu_n_a_pas_d_emplacement(admin, conn, maintenant_fixe):
    ident = _ponctuel(conn, id_lieu=_lieu(conn, "La Médiathèque"))
    page = _lu(admin.get(f"/admin/rendez-vous/{ident}"))
    assert "Ce lieu n'est relié à aucun emplacement" in page
    assert 'href="/admin/rendez-vous/lieux"' in admin.get(f"/admin/rendez-vous/{ident}").text


# ---------------------------------------------------------------------------
# 3. Noter au scan
# ---------------------------------------------------------------------------
def test_joue_ce_soir_sur_l_ecran_du_jeu_pour_l_admin_pendant_un_rendez_vous(
        admin, conn, soiree, maintenant_fixe):
    r = admin.get(f"/pret/{soiree['catan']}")
    t = _lu(r)
    assert r.status_code == 200 and "Joué ce soir" in t
    assert f'action="/admin/rendez-vous/{soiree["rdv"]}/joue"' in r.text
    # À la place des actions de prêt, qui restent à un lien.
    assert f'action="/pret/{soiree["catan"]}/preter"' not in r.text
    assert f'href="/pret/{soiree["catan"]}?pret=1"' in r.text
    habituel = admin.get(f"/pret/{soiree['catan']}?pret=1")
    assert f'action="/pret/{soiree["catan"]}/preter"' in habituel.text
    assert "Joué ce soir" not in habituel.text
    assert r.text.count("<h1") == 1


def test_joue_aujourd_hui_pour_un_rendez_vous_de_jour(admin, conn, monkeypatch):
    monkeypatch.setattr(frequentation, "maintenant", lambda: _a(LUNDI, 15))
    monkeypatch.setattr(rendez_vous, "aujourd_hui", lambda: LUNDI)
    ident = _ponctuel(conn, debut="14:00", fin="17:00")
    boite = _jeu(conn, "Catan")
    t = _lu(admin.get(f"/pret/{boite}"))
    assert "Joué aujourd'hui" in t and "Joué ce soir" not in t
    assert jeux.libelle_joue(rendez_vous.lire(conn, ident)) == jeux.LIBELLE_JOUE_JOUR


def test_rien_de_neuf_pour_le_benevole_avec_le_seul_jeton(benevole, conn, soiree,
                                                          maintenant_fixe):
    r = benevole.get(f"/pret/{soiree['catan']}")
    assert r.status_code == 200
    assert "Joué ce soir" not in r.text and "/joue" not in r.text
    assert f'action="/pret/{soiree["catan"]}/preter"' in r.text
    assert "Joué ce soir" not in benevole.get(f"/jeu/{soiree['catan']}").text
    # Et le geste lui-même lui est refusé : la garde unique veut la session admin.
    p = benevole.post(f"/admin/rendez-vous/{soiree['rdv']}/joue",
                      data={"id_exemplaire": soiree["catan"]}, follow_redirects=False)
    assert p.status_code == 303 and p.headers["location"].startswith("/admin?suite=")
    assert _notes(conn, soiree["rdv"]) == []


def test_rien_hors_rendez_vous_en_cours(admin, conn, soiree, monkeypatch):
    monkeypatch.setattr(frequentation, "maintenant", lambda: _a(LUNDI, 10))
    t = admin.get(f"/pret/{soiree['catan']}").text
    assert "Joué ce soir" not in t and f'action="/pret/{soiree["catan"]}/preter"' in t


def test_rien_pour_un_rendez_vous_annule(admin, conn, soiree, maintenant_fixe):
    rendez_vous.annuler(conn, soiree["rdv"], "")
    assert "Joué ce soir" not in admin.get(f"/pret/{soiree['catan']}").text
    assert jeux.noter(conn, soiree["rdv"], soiree["catan"]) == "annule"


def test_deux_rendez_vous_en_cours_l_ecran_demande_lequel(admin, conn, soiree, maintenant_fixe):
    autre = _ponctuel(conn, id_lieu=_lieu(conn, "La Médiathèque"), intitule="Après-midi")
    r = admin.get(f"/pret/{soiree['catan']}")
    assert "Deux rendez-vous sont en cours" in _lu(r)
    assert f"/admin/rendez-vous/{soiree['rdv']}/joue" in r.text
    assert f"/admin/rendez-vous/{autre}/joue" in r.text
    admin.post(f"/admin/rendez-vous/{autre}/joue", data={"id_exemplaire": soiree["catan"]})
    assert _notes(conn, autre) == [soiree["catan"]] and _notes(conn, soiree["rdv"]) == []


def test_noter_retourne_au_scanner_avec_la_confirmation(admin, conn, soiree, maintenant_fixe):
    r = admin.post(f"/admin/rendez-vous/{soiree['rdv']}/joue",
                   data={"id_exemplaire": soiree["catan"]}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/scanner?")
    page = admin.get(r.headers["location"])
    t = _lu(page)
    assert "« Catan » noté comme joué ce soir." in t
    assert 'role="status"' in page.text and 'id="video"' in page.text
    assert "n'est pas rangé à ce lieu" not in t
    assert "Annuler cette note" in t
    assert _notes(conn, soiree["rdv"]) == [soiree["catan"]]


def test_double_scan_ne_compte_qu_une_fois(admin, conn, soiree, maintenant_fixe):
    for _ in range(2):
        r = admin.post(f"/admin/rendez-vous/{soiree['rdv']}/joue",
                       data={"id_exemplaire": soiree["catan"]})
    assert "était déjà noté comme joué ce soir" in _lu(r)
    assert _notes(conn, soiree["rdv"]) == [soiree["catan"]]
    assert "Déjà noté comme joué ce soir" in _lu(admin.get(f"/pret/{soiree['catan']}"))


def test_un_jeu_hors_emplacements_est_accepte_et_peut_y_etre_range(admin, conn, soiree,
                                                                   maintenant_fixe):
    r = admin.post(f"/admin/rendez-vous/{soiree['rdv']}/joue",
                   data={"id_exemplaire": soiree["carcassonne"]})
    t = _lu(r)
    assert "« Carcassonne » noté comme joué ce soir." in t
    assert "Ce jeu n'est pas rangé à ce lieu" in t
    assert "Le ranger à « Armoire du bar »" in t
    assert _notes(conn, soiree["rdv"]) == [soiree["carcassonne"]]
    r = admin.post(f"/admin/rendez-vous/{soiree['rdv']}/ranger",
                   data={"id_exemplaire": soiree["carcassonne"]})
    assert "« Carcassonne » rangé en Armoire du bar." in _lu(r)
    (ident,) = conn.execute("SELECT emplacement_local_id FROM exemplaires "
                            "WHERE id_exemplaire = ?", (soiree["carcassonne"],)).fetchone()
    assert ident == soiree["armoire"]


def test_annuler_une_note_depuis_la_confirmation(admin, conn, soiree, maintenant_fixe):
    admin.post(f"/admin/rendez-vous/{soiree['rdv']}/joue", data={"id_exemplaire": soiree["azul"]})
    r = admin.post(f"/admin/rendez-vous/{soiree['rdv']}/joue/annuler",
                   data={"id_exemplaire": soiree["azul"], "retour": "scanner"})
    assert "« Azul » n'est plus noté comme joué." in _lu(r)
    assert _notes(conn, soiree["rdv"]) == []
    assert jeux.annuler_note(conn, soiree["rdv"], soiree["azul"]) == "rien"


def test_noter_une_boite_retiree_ou_inconnue_ne_bloque_pas(admin, conn, soiree, maintenant_fixe):
    services.retirer_exemplaire(conn, soiree["azul"], "perdue")
    assert jeux.noter(conn, soiree["rdv"], soiree["azul"]) == "retiree"
    assert jeux.noter(conn, soiree["rdv"], "ZZZ") == "inconnu"
    r = admin.post(f"/admin/rendez-vous/{soiree['rdv']}/joue", data={"id_exemplaire": "ZZZ"})
    assert r.status_code == 200 and 'role="alert"' in r.text


def test_la_fiche_publique_propose_le_meme_bouton_a_l_admin_seulement(admin, conn, soiree,
                                                                     maintenant_fixe):
    r = admin.get(f"/jeu/{soiree['catan']}")
    assert "Joué ce soir" in r.text
    public = _client().get(f"/jeu/{soiree['catan']}")
    assert "Joué ce soir" not in public.text and "/joue" not in public.text


# ---------------------------------------------------------------------------
# 4. La liste de fin
# ---------------------------------------------------------------------------
def test_liste_de_fin_groupee_par_emplacement(admin, conn, soiree, maintenant_fixe):
    jeux.ajouter_emplacement(conn, soiree["rdv"], soiree["valise"])
    jeux.noter(conn, soiree["rdv"], soiree["catan"])
    jeux.noter(conn, soiree["rdv"], soiree["carcassonne"])
    page = admin.get(f"/admin/rendez-vous/{soiree['rdv']}")
    t = page.text
    assert t.count("<fieldset") == 3          # armoire, valise, hors emplacements
    assert "<legend" in t and f'for="jeu-{soiree["catan"]}"' in t
    assert re.search(rf'id="jeu-{soiree["catan"]}"[^>]*checked', t)
    assert not re.search(rf'id="jeu-{soiree["azul"]}"[^>]*checked', t)
    assert jeux.LIBELLE_HORS in _lu(page)


def test_cocher_ajoute_decocher_retire(admin, conn, soiree, maintenant_fixe):
    jeux.noter(conn, soiree["rdv"], soiree["catan"])
    r = admin.post(f"/admin/rendez-vous/{soiree['rdv']}/jeux",
                   data={"joue": [soiree["azul"]], "avant": [soiree["catan"]]})
    assert "Liste enregistrée : 1 jeu ajouté, 1 jeu retiré." in _lu(r)
    assert _notes(conn, soiree["rdv"]) == [soiree["azul"]]


def test_une_note_faite_au_scan_pendant_la_liste_n_est_pas_decochee(conn, soiree,
                                                                    maintenant_fixe):
    # La liste a été affichée sans Catan ; Catan est noté au scan entre-temps.
    jeux.noter(conn, soiree["rdv"], soiree["catan"])
    b = jeux.enregistrer_liste(conn, soiree["rdv"], [soiree["azul"]], [])
    assert b == {"code": "enregistre", "ajoutes": 1, "retires": 0}
    assert _notes(conn, soiree["rdv"]) == sorted([soiree["catan"], soiree["azul"]])


def test_boite_retiree_hors_de_la_liste_ses_notes_restent(conn, soiree, maintenant_fixe):
    jeux.noter(conn, soiree["rdv"], soiree["azul"])
    services.retirer_exemplaire(conn, soiree["azul"], "perdue")
    liste = jeux.liste_de_fin(conn, soiree["rdv"])
    ids = [j["id_exemplaire"] for g in liste["groupes"] for j in g["jeux"]] + \
          [j["id_exemplaire"] for j in liste["hors"]]
    assert soiree["azul"] not in ids
    jeux.enregistrer_liste(conn, soiree["rdv"], [], [])
    assert _notes(conn, soiree["rdv"]) == [soiree["azul"]]


def test_la_liste_se_remplit_le_lendemain_pas_pour_un_futur(conn, soiree, monkeypatch):
    monkeypatch.setattr(frequentation, "maintenant", lambda: _a(LUNDI + timedelta(days=1), 10))
    assert jeux.enregistrer_liste(conn, soiree["rdv"], [soiree["catan"]], [])["code"] == \
        "enregistre"
    futur = _ponctuel(conn, LUNDI + timedelta(days=20), id_lieu=soiree["lieu"])
    assert jeux.enregistrer_liste(conn, futur, [soiree["catan"]], [])["code"] == "futur"
    assert _notes(conn, futur) == []


def test_fiche_d_un_rendez_vous_futur_sans_liste(admin, conn, soiree, maintenant_fixe):
    futur = _ponctuel(conn, LUNDI + timedelta(days=20), id_lieu=soiree["lieu"])
    page = _lu(admin.get(f"/admin/rendez-vous/{futur}"))
    assert "La liste s'ouvre le jour du rendez-vous" in page
    r = admin.post(f"/admin/rendez-vous/{futur}/jeux", data={"joue": [soiree["catan"]]})
    assert 'role="alert"' in r.text and _notes(conn, futur) == []


def test_cases_toute_la_ligne_cliquable(admin, conn, soiree, maintenant_fixe):
    t = admin.get(f"/admin/rendez-vous/{soiree['rdv']}").text
    assert re.search(rf'<label class="rdv-jeu-case" for="jeu-{soiree["catan"]}">', t)


# ---------------------------------------------------------------------------
# 5. Le mode rangement pendant un rendez-vous
# ---------------------------------------------------------------------------
class _Requete:
    def __init__(self, cookie=None):
        self.cookies = {services.COOKIE_RANGEMENT: cookie} if cookie is not None else {}


@pytest.mark.parametrize("bascule", ["evenement", "local"])
def test_contexte_effectif_local_pendant_un_rendez_vous(conn, soiree, bascule):
    services.ecrire_rangement_contexte(conn, bascule)
    assert services.rangement_contexte_effectif(conn, _a(LUNDI, 21)) == "local"
    assert services.rangement_contexte_effectif(conn, _a(LUNDI, 10)) == bascule
    # Les autres lectures suivent la bascule, rendez-vous ou non.
    assert services.rangement_contexte(conn) == bascule


def test_cookie_texte_libre_lu_pendant_un_rendez_vous_est_en_pause(conn, soiree,
                                                                   maintenant_fixe):
    etat = services.etat_rangement(conn, _Requete("evenement:Étagère 2"))
    assert etat["actif"] is False and etat["incoherent"] is True
    assert etat["contexte"] == "local" and etat["pendant_rendez_vous"]
    # Un cookie d'avant ce lot (sans préfixe), bascule sur « événement » : idem.
    assert services.etat_rangement(conn, _Requete("12"))["actif"] is False


def test_cookie_local_lu_apres_le_rendez_vous_n_affecte_pas_un_texte(conn, soiree, monkeypatch):
    monkeypatch.setattr(frequentation, "maintenant", lambda: _a(LUNDI + timedelta(days=1), 10))
    etat = services.etat_rangement(conn, _Requete(f"local:{soiree['armoire']}"))
    assert etat["actif"] is False and etat["incoherent"] is True
    assert etat["contexte"] == "evenement"


def test_cookie_coherent_reste_actif(conn, soiree, maintenant_fixe):
    etat = services.etat_rangement(conn, _Requete(f"local:{soiree['armoire']}"))
    assert etat["actif"] and etat["label"] == "Armoire du bar"


def test_activer_pendant_un_rendez_vous_propose_le_local_ce_rendez_vous_d_abord(
        admin, conn, soiree, maintenant_fixe):
    services.ecrire_rangement_contexte(conn, "evenement")
    jeux.ajouter_emplacement(conn, soiree["rdv"], soiree["valise"])
    _emplacement(conn, "AAA premier de la liste")
    page = admin.get("/scanner").text
    assert 'name="emplacement_id"' in page and 'name="emplacement_texte"' not in page
    assert page.index("Armoire du bar") < page.index("AAA premier de la liste")
    assert '<optgroup label="Ce rendez-vous">' in page
    admin.post("/scanner/rangement/activer", data={"emplacement_id": str(soiree["armoire"])})
    r = admin.get("/scanner/ranger", params={"code": soiree["carcassonne"]})
    assert "rangé en Armoire du bar" in _lu(r)
    ligne = conn.execute("SELECT emplacement_local_id, emplacement_evenement FROM exemplaires "
                         "WHERE id_exemplaire = ?", (soiree["carcassonne"],)).fetchone()
    assert tuple(ligne) == (soiree["armoire"], None)


def test_mode_rangement_en_pause_le_dit_et_ne_range_pas(admin, conn, soiree, maintenant_fixe):
    services.ecrire_rangement_contexte(conn, "evenement")
    admin.cookies.set(services.COOKIE_RANGEMENT, "evenement:Etagere 2")
    page = admin.get("/scanner")
    assert 'data-rangement="1"' not in page.text
    assert "Mode rangement en pause" in _lu(page)
    assert 'name="emplacement_id"' in page.text
    r = admin.get("/scanner/ranger", params={"code": soiree["catan"]})
    ligne = conn.execute("SELECT emplacement_evenement FROM exemplaires WHERE id_exemplaire = ?",
                         (soiree["catan"],)).fetchone()
    assert ligne[0] is None and r.status_code == 200


def test_hors_rendez_vous_le_mode_rangement_suit_la_bascule(admin, conn, soiree, monkeypatch):
    monkeypatch.setattr(frequentation, "maintenant", lambda: _a(LUNDI, 10))
    services.ecrire_rangement_contexte(conn, "evenement")
    page = admin.get("/scanner").text
    assert 'name="emplacement_texte"' in page
    admin.post("/scanner/rangement/activer", data={"emplacement_texte": "Étagère 2"})
    admin.get("/scanner/ranger", params={"code": soiree["catan"]})
    ligne = conn.execute("SELECT emplacement_evenement FROM exemplaires WHERE id_exemplaire = ?",
                         (soiree["catan"],)).fetchone()
    assert ligne[0] == "Étagère 2"


def test_les_lectures_hors_mode_rangement_suivent_la_bascule_pendant_un_rendez_vous(
        conn, soiree, maintenant_fixe):
    services.ecrire_rangement_contexte(conn, "evenement")
    services.affecter_emplacement(conn, soiree["catan"], "evenement", "Étagère 2")
    # L'emplacement affiché au retour, les boîtes non rangées : la bascule.
    assert services.emplacement_actuel(conn, soiree["catan"]) == "Étagère 2"
    total = conn.execute("SELECT COUNT(*) FROM exemplaires").fetchone()[0]
    assert services.compter_exemplaires_sans_emplacement(conn) == total - 1


def test_inventaire_des_lectures_de_rangement_contexte():
    """Le compte rendu classe chaque lecture : une lecture neuve doit y passer."""
    from pathlib import Path
    lectures = {}
    for chemin in Path("app").rglob("*.py"):
        n = chemin.read_text(encoding="utf-8").count("rangement_contexte(conn)")
        if n:
            lectures[str(chemin)] = n
    assert lectures == {"app/services.py": 4, "app/routes/admin.py": 3}


# ---------------------------------------------------------------------------
# 6. Bilan, vue commune, suppression, journal, formation, clôture, /stats
# ---------------------------------------------------------------------------
def test_bilan_des_jeux(conn, soiree, maintenant_fixe):
    deuxieme = _ponctuel(conn, LUNDI - timedelta(days=7), id_lieu=soiree["lieu"])
    sans_note = _ponctuel(conn, LUNDI - timedelta(days=14), id_lieu=soiree["lieu"])
    annule = _ponctuel(conn, LUNDI - timedelta(days=21), id_lieu=soiree["lieu"])
    jeux.noter(conn, soiree["rdv"], soiree["catan"])
    jeux.noter(conn, deuxieme, soiree["catan"], instant=_a(LUNDI - timedelta(days=7), 21))
    jeux.noter(conn, annule, soiree["azul"], instant=_a(LUNDI - timedelta(days=21), 21))
    rendez_vous.annuler(conn, annule, "")
    b = jeux.bilan(conn, LUNDI - timedelta(days=30), LUNDI)
    assert b["rendez_vous_notes"] == 2 and b["rendez_vous_tenus"] == 3
    assert [(j["nom"], j["rendez_vous"]) for j in b["plus_joues"]] == [("Catan", 2)]
    (armoire,) = [g for g in b["jamais_joues"] if g["emplacement"]["nom"] == "Armoire du bar"]
    assert [j["nom"] for j in armoire["jeux"]] == ["Azul"] and armoire["nb_jeux"] == 2
    assert sans_note


def test_bilan_un_emplacement_vide_ne_se_dit_pas_tout_joue(admin, conn, soiree,
                                                         maintenant_fixe):
    """Vu à l'essai réel : une valise vide s'affichait « Tous ses jeux ont été
    joués au moins une fois »."""
    vide = _emplacement(conn, "Valise vide")
    jeux.ajouter_emplacement(conn, soiree["rdv"], vide)
    jeux.noter(conn, soiree["rdv"], soiree["catan"])
    t = _lu(admin.get("/admin/rendez-vous/bilan?raccourci=12-mois"))
    assert "Aucune boîte n'y est rangée aujourd'hui." in t
    assert "Tous ses jeux ont été joués" not in t
    assert "30 novembre 2026" in t


def test_bilan_des_jeux_a_l_ecran_et_en_excel(admin, conn, soiree, maintenant_fixe):
    jeux.noter(conn, soiree["rdv"], soiree["catan"])
    page = admin.get("/admin/rendez-vous/bilan?raccourci=12-mois")
    t = _lu(page)
    assert "Les plus joués" in t and "Jamais joués" in t and "Catan" in t
    assert "ne dit pas qu'aucun jeu n'a servi" in t
    assert page.text.count("<h1") == 1
    from openpyxl import load_workbook

    from app import exports
    wb = load_workbook(io.BytesIO(admin.get(
        "/admin/rendez-vous/bilan/export.xlsx?raccourci=12-mois").content))
    assert tuple(wb.sheetnames) == (exports.FEUILLES_FREQUENTATION + exports.FEUILLES_JEUX
                                    + (exports.FEUILLE_VALISES,))
    assert wb[exports.FEUILLES_JEUX[0]]["A5"].value == "Catan"


def test_vue_commune_sur_la_fiche_du_jeu(admin, conn, soiree, maintenant_fixe):
    services.preter(conn, soiree["catan"])
    services.rendre(conn, soiree["catan"])
    jeux.noter(conn, soiree["rdv"], soiree["catan"])
    ref = services.info_exemplaire(conn, soiree["catan"])["reference_titre"]
    vue = jeux.vue_commune(conn, ref)
    assert vue["rendez_vous"] == 1 and vue["dernier"] == LUNDI.isoformat()
    t = _lu(admin.get(f"/admin/jeu/{ref}"))
    assert "Prêts et rendez-vous" in t and "Joué à 1 rendez-vous" in t


def test_supprimer_un_rendez_vous_emporte_ses_notes_et_ses_ajouts(admin, conn, soiree,
                                                                   maintenant_fixe):
    jeux.ajouter_emplacement(conn, soiree["rdv"], soiree["valise"])
    jeux.noter(conn, soiree["rdv"], soiree["catan"])
    page = _lu(admin.get(f"/admin/rendez-vous/{soiree['rdv']}"))
    assert "1 jeu noté comme joué" in page
    admin.post(f"/admin/rendez-vous/{soiree['rdv']}/supprimer", data={"confirmation": "oui"})
    assert conn.execute("SELECT COUNT(*) FROM rendez_vous_jeux_joues").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM rendez_vous_emplacements").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM exemplaires").fetchone()[0] == 4


def test_journal_les_emplacements_et_la_liste_jamais_joue_ce_soir(admin, conn, soiree,
                                                                  maintenant_fixe,
                                                                  _journal_isole):
    ident = soiree["rdv"]
    admin.post(f"/admin/rendez-vous/{ident}/emplacements",
               data={"id_emplacement": str(soiree["valise"])})
    admin.post(f"/admin/rendez-vous/{ident}/emplacements/{soiree['valise']}/retirer")
    admin.post(f"/admin/rendez-vous/{ident}/joue", data={"id_exemplaire": soiree["catan"]})
    admin.post(f"/admin/rendez-vous/{ident}/joue/annuler",
               data={"id_exemplaire": soiree["catan"]})
    admin.post(f"/admin/rendez-vous/{ident}/jeux", data={"joue": [soiree["azul"]]})
    lignes = [json.loads(l) for l in _journal_isole.read_text(encoding="utf-8").splitlines()
              if l.strip()]
    actions = [(l["action"], l.get("ref"), l.get("objet")) for l in lignes
               if l["module"] == "rendez_vous"]
    assert actions == [
        ("rendez_vous_emplacement_ajoute", str(ident), str(soiree["valise"])),
        ("rendez_vous_emplacement_retire", str(ident), str(soiree["valise"])),
        ("jeux_joues_enregistres", str(ident), "1 ajouté, 0 retiré"),
    ]


def test_formation_vide_les_jeux_joues_et_garde_les_emplacements(conn, soiree, maintenant_fixe):
    from app import formation
    jeux.ajouter_emplacement(conn, soiree["rdv"], soiree["valise"])
    jeux.noter(conn, soiree["rdv"], soiree["catan"])
    formation._vider_base_pret(conn)
    assert conn.execute("SELECT COUNT(*) FROM rendez_vous_jeux_joues").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM rendez_vous_emplacements").fetchone()[0] == 1


def test_cloture_ne_touche_a_rien(conn, soiree, maintenant_fixe):
    jeux.ajouter_emplacement(conn, soiree["rdv"], soiree["valise"])
    jeux.noter(conn, soiree["rdv"], soiree["catan"])

    def photo():
        return ([tuple(l) for l in conn.execute("SELECT * FROM rendez_vous_jeux_joues")],
                [tuple(l) for l in conn.execute("SELECT * FROM rendez_vous_emplacements")])
    avant = photo()
    services.cloturer_evenement(conn)
    assert photo() == avant


def test_un_jeu_joue_n_est_jamais_un_pret_et_stats_identique(bases, conn, soiree,
                                                             maintenant_fixe):
    from openpyxl import load_workbook

    from app.modules import ecrire_etat_module
    ecrire_etat_module(conn, "stats", "tous")
    c = _client()

    def capture():
        page = c.get("/stats")
        wb = load_workbook(io.BytesIO(c.get("/stats/export.xlsx").content))
        return page.text, {f.title: [[x.value for x in l] for l in f.iter_rows()]
                           for f in wb.worksheets}
    avant = capture()
    jeux.noter(conn, soiree["rdv"], soiree["catan"])
    jeux.enregistrer_liste(conn, soiree["rdv"], [soiree["azul"]], [])
    assert capture() == avant
    assert conn.execute("SELECT COUNT(*) FROM prets").fetchone()[0] == 0
    assert not services.est_sorti(conn, soiree["catan"])


def test_aucun_import_d_une_autre_base():
    from pathlib import Path
    source = Path("app/jeux_rendez_vous.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from|import) app\.(tournoi|planning)", source, re.M)


def test_le_pret_ne_change_pas_pour_le_benevole_rendu_compare(benevole, conn, soiree,
                                                              monkeypatch):
    """Rendu des écrans de prêt du bénévole avec et sans rendez-vous en cours :
    le même, au caractère près. Le scanner n'y est pas : pendant un rendez-vous,
    son formulaire du mode rangement vise le local pour tout le monde (voulu,
    section 5) ; hors rendez-vous, il a été comparé à l'écran d'avant ce lot
    (compte rendu du lot soirees-3)."""
    def capture():
        pages = {}
        for chemin in (f"/pret/{soiree['catan']}", f"/pret/{soiree['carcassonne']}?saisi=1",
                       f"/jeu/{soiree['catan']}"):
            r = benevole.get(chemin)
            assert r.status_code == 200, chemin
            pages[chemin] = r.text
        return pages
    monkeypatch.setattr(frequentation, "maintenant", lambda: _a(LUNDI, 10))
    hors_rendez_vous = capture()
    monkeypatch.setattr(frequentation, "maintenant", lambda: _a(LUNDI, 21))
    assert frequentation.rendez_vous_en_cours(conn)
    assert capture() == hors_rendez_vous
