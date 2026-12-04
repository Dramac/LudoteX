"""
LES SORTIES DE VALISE (série soirees, lot 4 ; app/valises.py).

Ce fichier vérifie :

1. le modèle : trois tables neuves, idempotentes, clés étrangères (cascade
   depuis la sortie ; depuis le rendez-vous vers la seule liaison ; aucune
   vers la boîte, l'emplacement ni le signalement), une seule sortie en cours
   par valise, libération d'un QR éphémère, emplacement porté non supprimé ;
2. le départ : contenu figé (boîtes au parc de la valise), valise vide,
   valise déjà partie, boîte au prêt ouvert, boîte retirée, contenu qui ne
   bouge plus quand la valise change ; rattachement à deux rendez-vous et
   ajout de la valise à leurs emplacements ; suppression d'un rendez-vous qui
   garde la sortie ; correction et annulation ;
3. le retour : au scan (revenu, déjà revenu, en trop et son rangement,
   inconnu, idempotence du GET), sans caméra (cases), la saisie du code,
   terminer, rouvrir ;
4. les manquants : retrouvé, signalé une fois et pas deux, catégorie
   inactive refusée, sans catégorie active, entrée du carnet ;
5. le PDF, le bilan, les gardes, le journal, la formation, la clôture, le
   retrait d'une boîte, et le prêt et `/stats` inchangés.

Lieux et valises FICTIFS seulement : « Le Bar du Coin », « école des
Tilleuls », « Valise 2 ».
"""

from __future__ import annotations

import io
import json
import re
from datetime import date, timedelta

import pytest

from app import exports, rendez_vous, services, valises
from tests.test_jeux_rendez_vous import (  # noqa: F401 — fixtures partagées
    JETON, LUNDI, _a, _emplacement, _jeu, _lu, _ponctuel, benevole, maintenant_fixe)
from tests.test_rendez_vous import (  # noqa: F401 — fixtures partagées
    MOT_DE_PASSE, _client, _lieu, admin, bases, conn)

V = "/admin/rendez-vous/valises"


@pytest.fixture
def valise(conn):
    """« Valise 2 » porte Azul, Catan, Dixit, Pandemic ; Carcassonne est rangé
    ailleurs. Deux rendez-vous à l'école des Tilleuls : lundi et mardi."""
    v2 = _emplacement(conn, "Valise 2")
    etagere = _emplacement(conn, "Étagère A")
    lieu = _lieu(conn, "école des Tilleuls")
    return {"valise": v2, "etagere": etagere, "lieu": lieu,
            "rdv1": _ponctuel(conn, LUNDI, debut="14:00", fin="17:00", id_lieu=lieu,
                              intitule="Intervention CM1"),
            "rdv2": _ponctuel(conn, LUNDI + timedelta(days=1), debut="14:00", fin="17:00",
                              id_lieu=lieu, intitule="Intervention CM2"),
            "azul": _jeu(conn, "Azul", v2), "catan": _jeu(conn, "Catan", v2),
            "dixit": _jeu(conn, "Dixit", v2), "pandemic": _jeu(conn, "Pandemic", v2),
            "carcassonne": _jeu(conn, "Carcassonne", etagere)}


def _partir(conn, valise, rdv=()):
    r = valises.faire_partir(conn, str(valise["valise"]), (LUNDI - timedelta(days=1)).isoformat(),
                             [str(i) for i in rdv])
    assert r["code"] == "partie", r
    return r["id_sortie"]


def _etats(conn, id_sortie):
    return {l[0]: l[1] for l in conn.execute(
        "SELECT id_exemplaire, etat_retour FROM sorties_valise_contenu WHERE id_sortie = ?",
        (id_sortie,))}


def _journal(fichier):
    return [json.loads(l) for l in fichier.read_text(encoding="utf-8").splitlines() if l.strip()]


# ---------------------------------------------------------------------------
# 1. Le modèle
# ---------------------------------------------------------------------------
def test_init_db_cree_les_trois_tables_et_reste_idempotent(conn, valise):
    from app import db
    tables = {l[0] for l in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"sorties_valise", "sorties_valise_rendez_vous", "sorties_valise_contenu"} <= tables
    ident = _partir(conn, valise, [valise["rdv1"]])
    db.init_db(conn)
    db.init_db(conn)
    assert valises.lire(conn, ident)["nb_jeux"] == 4


def test_cles_etrangeres(conn):
    def fk(table):
        return {(l["table"], l["on_delete"]) for l in conn.execute(
            f"PRAGMA foreign_key_list({table})")}
    assert fk("sorties_valise") == {("emplacements_rangement", "NO ACTION")}
    assert fk("sorties_valise_rendez_vous") == {("sorties_valise", "CASCADE"),
                                                ("rendez_vous", "CASCADE")}
    assert fk("sorties_valise_contenu") == {("sorties_valise", "CASCADE"),
                                            ("exemplaires", "NO ACTION"),
                                            ("signalements", "NO ACTION")}


def test_aucune_colonne_ne_designe_une_personne_ni_texte_libre(conn):
    permises = {"id_sortie", "id_emplacement", "depart_le", "retour_le", "cree_le",
                "id_rendez_vous", "id_exemplaire", "etat_retour", "etat_le", "id_signalement"}
    for table in ("sorties_valise", "sorties_valise_rendez_vous", "sorties_valise_contenu"):
        assert {l[1] for l in conn.execute(f"PRAGMA table_info({table})")} <= permises


def test_une_seule_sortie_en_cours_par_valise_en_base(conn, valise):
    import sqlite3
    _partir(conn, valise)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO sorties_valise (id_emplacement, depart_le, cree_le) "
                     "VALUES (?, '2026-12-01', 'x')", (valise["valise"],))


def test_la_liberation_d_un_qr_ephemere_suit_le_contenu(conn):
    assert "sorties_valise_contenu" in services.TABLES_CODE_DE_BOITE


def test_supprimer_une_valise_qui_a_des_sorties_est_refuse(admin, conn, valise):
    ident = _partir(conn, valise)
    for code in ("azul", "catan", "dixit", "pandemic"):
        services.affecter_emplacement(conn, valise[code], "local", valise["etagere"])
    valises.annuler(conn, ident)       # annulée : plus rien ne la porte
    assert services.supprimer_emplacement_rangement(conn, valise["valise"]) is True
    v3 = _emplacement(conn, "Valise 3")
    j = _jeu(conn, "Dixit", v3)
    valises.faire_partir(conn, str(v3), LUNDI.isoformat())
    services.affecter_emplacement(conn, j, "local", valise["etagere"])
    assert services.supprimer_emplacement_rangement(conn, v3) is False
    r = admin.post(f"/admin/rangement/emplacements/{v3}/supprimer",
                   data={"confirmation": "oui"})
    assert "sortie de valise" in _lu(r)


# ---------------------------------------------------------------------------
# 2. Le départ
# ---------------------------------------------------------------------------
def test_le_depart_fige_les_boites_au_parc_de_la_valise(conn, valise):
    ident = _partir(conn, valise)
    s = valises.lire(conn, ident)
    assert s["nb_jeux"] == 4 and s["en_cours"] and s["retour_le"] is None
    assert [j["nom"] for j in valises.contenu(conn, ident)] == ["Azul", "Catan", "Dixit",
                                                                "Pandemic"]
    assert all(e is None for e in _etats(conn, ident).values())


def test_le_contenu_fige_ne_bouge_pas_quand_la_valise_change(conn, valise):
    ident = _partir(conn, valise)
    services.affecter_emplacement(conn, valise["azul"], "local", valise["etagere"])
    services.affecter_emplacement(conn, valise["carcassonne"], "local", valise["valise"])
    contenu = valises.contenu(conn, ident)
    assert [j["nom"] for j in contenu] == ["Azul", "Catan", "Dixit", "Pandemic"]
    assert contenu[0]["rangee_ailleurs"]


def test_valise_vide_rien_n_est_cree(admin, conn, valise, maintenant_fixe):
    vide = _emplacement(conn, "Valise 4")
    assert valises.faire_partir(conn, str(vide), LUNDI.isoformat())["code"] == "vide"
    r = admin.post(V, data={"id_emplacement": str(vide), "depart_le": LUNDI.isoformat()})
    page = _lu(r)
    assert "« Valise 4 » est vide" in page and "Rangez-y ses jeux d'abord" in page
    assert conn.execute("SELECT COUNT(*) FROM sorties_valise").fetchone()[0] == 0


def test_valise_deja_partie_mene_a_la_sortie_en_cours(admin, conn, valise, maintenant_fixe):
    ident = _partir(conn, valise)
    r = valises.faire_partir(conn, str(valise["valise"]), LUNDI.isoformat())
    assert r == {**r, "code": "deja_partie", "id_sortie": ident}
    rep = admin.post(V, data={"id_emplacement": str(valise["valise"]),
                              "depart_le": LUNDI.isoformat()}, follow_redirects=False)
    assert rep.headers["location"].startswith(f"{V}/{ident}?ok=deja_partie")
    page = _lu(admin.get(rep.headers["location"]))
    assert "est déjà partie : voici sa sortie en cours" in page
    assert conn.execute("SELECT COUNT(*) FROM sorties_valise").fetchone()[0] == 1
    # Et le menu ne la propose plus.
    assert valise["valise"] not in [e["id_emplacement"] for e in valises.valises_a_partir(conn)]


def test_une_boite_au_pret_ouvert_part_quand_meme_et_la_phrase_le_dit(admin, conn, valise,
                                                                     maintenant_fixe):
    services.preter(conn, valise["dixit"])
    r = admin.post(V, data={"id_emplacement": str(valise["valise"]),
                            "depart_le": LUNDI.isoformat()})
    page = _lu(r)
    assert "4 jeux partent dans « Valise 2 »." in page
    assert "1 jeu de la valise est noté sorti au comptoir" in page
    assert "il part quand même dans la liste" in page
    assert "Imprimer la liste" in page


def test_une_boite_retiree_ne_part_pas(conn, valise):
    services.retirer_exemplaire(conn, valise["pandemic"], "perdue")
    ident = _partir(conn, valise)
    assert valise["pandemic"] not in _etats(conn, ident)


def test_date_illisible_ou_valise_inconnue(conn, valise):
    assert valises.faire_partir(conn, str(valise["valise"]), "demain")["code"] == "date"
    assert valises.faire_partir(conn, "", LUNDI.isoformat())["code"] == "inconnue"
    services.archiver_emplacement_rangement(conn, valise["valise"])
    assert valises.faire_partir(conn, str(valise["valise"]), LUNDI.isoformat())["code"] == "inconnue"


def test_rattachee_a_deux_rendez_vous_la_valise_rejoint_leurs_emplacements(conn, valise):
    from app import jeux_rendez_vous
    ident = _partir(conn, valise, [valise["rdv1"], valise["rdv2"]])
    assert [r["id_rendez_vous"] for r in valises.lire(conn, ident)["rendez_vous"]] == [
        valise["rdv1"], valise["rdv2"]]
    for rdv in (valise["rdv1"], valise["rdv2"]):
        assert valise["valise"] in jeux_rendez_vous.ids_emplacements(conn, rdv)
    # Détacher ne retire pas l'emplacement.
    assert valises.modifier(conn, ident, (LUNDI - timedelta(days=1)).isoformat(),
                            [str(valise["rdv1"])])["retires"] == [valise["rdv2"]]
    assert valise["valise"] in jeux_rendez_vous.ids_emplacements(conn, valise["rdv2"])


def test_la_fiche_d_un_rendez_vous_montre_la_sortie_et_pre_coche(admin, conn, valise,
                                                                 maintenant_fixe):
    _partir(conn, valise, [valise["rdv1"]])
    page = _lu(admin.get(f"/admin/rendez-vous/{valise['rdv1']}"))
    assert "Valise 2" in page and "partie le dimanche 29 novembre 2026" in page
    r = admin.get(f"{V}?rdv={valise['rdv2']}")
    assert re.search(rf'id="rdv-{valise["rdv2"]}"[^>]*checked', r.text)
    assert not re.search(rf'id="rdv-{valise["rdv1"]}"[^>]*checked', r.text)


def test_supprimer_un_rendez_vous_garde_la_sortie(admin, conn, valise, maintenant_fixe):
    ident = _partir(conn, valise, [valise["rdv1"], valise["rdv2"]])
    admin.post(f"/admin/rendez-vous/{valise['rdv2']}/supprimer", data={"confirmation": "oui"})
    s = valises.lire(conn, ident)
    assert s is not None and s["nb_jeux"] == 4
    assert [r["id_rendez_vous"] for r in s["rendez_vous"]] == [valise["rdv1"]]
    admin.post(f"/admin/rendez-vous/{valise['rdv1']}/supprimer", data={"confirmation": "oui"})
    assert valises.lire(conn, ident)["rendez_vous"] == []
    assert "Rattachée à aucun rendez-vous" in _lu(admin.get(f"{V}/{ident}"))


def test_corriger_la_date_sans_refiger(admin, conn, valise, maintenant_fixe):
    ident = _partir(conn, valise)
    services.affecter_emplacement(conn, valise["carcassonne"], "local", valise["valise"])
    admin.post(f"{V}/{ident}/modifier", data={"depart_le": "2026-11-27"})
    s = valises.lire(conn, ident)
    assert s["depart_le"] == "2026-11-27" and s["nb_jeux"] == 4


def test_annuler_avant_le_controle_seulement(admin, conn, valise, maintenant_fixe):
    ident = _partir(conn, valise)
    r = admin.post(f"{V}/{ident}/annuler")
    assert "Cochez la case" in _lu(r)
    valises.scanner_retour(conn, ident, valise["azul"])
    assert valises.annuler(conn, ident) == "controle"
    autre = _emplacement(conn, "Valise 5")
    _jeu(conn, "Kingdomino", autre)
    ident2 = valises.faire_partir(conn, str(autre), LUNDI.isoformat())["id_sortie"]
    r = admin.post(f"{V}/{ident2}/annuler", data={"confirmation": "oui"})
    assert "Sortie annulée" in _lu(r)
    assert valises.lire(conn, ident2) is None
    assert conn.execute("SELECT COUNT(*) FROM sorties_valise_contenu WHERE id_sortie = ?",
                        (ident2,)).fetchone()[0] == 0


# ---------------------------------------------------------------------------
# 3. Le retour
# ---------------------------------------------------------------------------
def test_l_ecran_de_controle_pose_sa_cible_de_scan(admin, conn, valise, maintenant_fixe):
    ident = _partir(conn, valise)
    r = admin.get(f"{V}/{ident}/retour")
    assert f'data-scan-cible="{V}/{ident}/retour/"' in r.text
    assert "data-rangement" not in r.text
    assert r.text.count("<h1") == 1
    assert "0 sur 4 revenu" in _lu(r) and "/static/js/scanner.js" in r.text


def test_scan_revenu_deja_en_trop_inconnu(admin, conn, valise, maintenant_fixe):
    ident = _partir(conn, valise)
    r = admin.get(f"{V}/{ident}/retour/{valise['azul']}")
    page = _lu(r)
    assert f"« Azul » ({valise['azul']}) : revenu." in page and "1 sur 4 revenu" in page
    assert re.search(r'role="status"[^>]*>\s*<p>« Azul » \(', r.text)
    assert f"« Azul » ({valise['azul']}) était déjà noté revenu" in _lu(admin.get(f"{V}/{ident}/retour/{valise['azul']}"))
    r = admin.get(f"{V}/{ident}/retour/{valise['carcassonne']}")
    page = _lu(r)
    assert "n'était pas dans la valise au départ : rien n'a été noté" in page
    assert 'role="alert"' in r.text and "La ranger dans la valise" in page
    r = admin.get(f"{V}/{ident}/retour/ZZZ999")
    assert "Aucune boîte ne porte le code « ZZZ999 »" in _lu(r)
    assert _etats(conn, ident) == {valise["azul"]: "revenu", valise["catan"]: None,
                                   valise["dixit"]: None, valise["pandemic"]: None}


def test_le_get_de_scan_est_idempotent(admin, conn, valise, maintenant_fixe):
    ident = _partir(conn, valise)
    admin.get(f"{V}/{ident}/retour/{valise['catan']}")
    photo = [tuple(l) for l in conn.execute("SELECT * FROM sorties_valise_contenu ORDER BY 2")]
    for _ in range(3):
        admin.get(f"{V}/{ident}/retour/{valise['catan']}")
    assert [tuple(l) for l in conn.execute("SELECT * FROM sorties_valise_contenu ORDER BY 2")] == photo


def test_la_boite_en_trop_se_range_dans_la_valise_en_un_geste(admin, conn, valise,
                                                              maintenant_fixe):
    ident = _partir(conn, valise)
    r = admin.post(f"{V}/{ident}/retour/ranger", data={"id_exemplaire": valise["carcassonne"]})
    assert f"« Carcassonne » ({valise['carcassonne']}) est rangé dans la valise." in _lu(r)
    assert conn.execute("SELECT emplacement_local_id FROM exemplaires WHERE id_exemplaire = ?",
                        (valise["carcassonne"],)).fetchone()[0] == valise["valise"]
    assert valise["carcassonne"] not in _etats(conn, ident)   # la liste figée ne change pas


def test_la_saisie_du_code_passe_par_la_meme_adresse(admin, conn, valise, maintenant_fixe):
    ident = _partir(conn, valise)
    r = admin.get(f"{V}/{ident}/retour/saisie", params={"code": valise["dixit"]},
                  follow_redirects=False)
    assert r.headers["location"] == f"{V}/{ident}/retour/{valise['dixit']}"
    admin.get(r.headers["location"])
    assert _etats(conn, ident)[valise["dixit"]] == "revenu"
    r = admin.get(f"{V}/{ident}/retour/saisie", params={"code": "QQQ"})
    assert 'aria-invalid="true"' in r.text and 'role="alert"' in r.text


def test_sans_camera_les_cases_seule_la_difference_s_ecrit(admin, conn, valise,
                                                          maintenant_fixe):
    ident = _partir(conn, valise)
    page = admin.get(f"{V}/{ident}/retour").text
    assert re.search(r'<label class="rdv-jeu-case" for="revenu-[^"]+"><input type="checkbox"',
                     page)
    # Un autre téléphone scanne Catan pendant qu'on coche Azul et Dixit.
    valises.scanner_retour(conn, ident, valise["catan"])
    r = admin.post(f"{V}/{ident}/retour/cases",
                   data={"revenu": [valise["azul"], valise["dixit"]]})
    assert "Enregistré : 2 revenus de plus." in _lu(r)
    assert _etats(conn, ident)[valise["catan"]] == "revenu"
    # Décocher remet « pas encore revenu ».
    admin.post(f"{V}/{ident}/retour/cases",
               data={"revenu": [valise["dixit"]], "avant": [valise["azul"], valise["dixit"]]})
    assert _etats(conn, ident)[valise["azul"]] is None


def test_terminer_puis_rouvrir(admin, conn, valise, maintenant_fixe):
    ident = _partir(conn, valise)
    valises.scanner_retour(conn, ident, valise["azul"])
    page = _lu(admin.get(f"{V}/{ident}/retour"))
    assert "3 jeux pas encore revenus : ils seront notés manquants." in page
    r = admin.post(f"{V}/{ident}/terminer")
    assert "Retour terminé : 3 jeux notés manquants." in _lu(r)
    s = valises.lire(conn, ident)
    assert s["retour_le"] == LUNDI.isoformat() and s["nb_manquants"] == 3
    assert "Manquant" in _lu(r)
    # Le contrôle ne s'affiche plus : la fiche le dit.
    assert "était déjà terminé" in _lu(admin.get(f"{V}/{ident}/retour"))
    admin.post(f"{V}/{ident}/rouvrir")
    assert valises.lire(conn, ident)["retour_le"] is None
    assert _etats(conn, ident)[valise["catan"]] is None
    assert _etats(conn, ident)[valise["azul"]] == "revenu"


def test_un_manquant_scanne_apres_le_retour_est_retrouve(conn, valise):
    ident = _partir(conn, valise)
    valises.terminer(conn, ident, LUNDI)
    assert valises.scanner_retour(conn, ident, valise["catan"])["code"] == "retrouve"
    assert valises.scanner_retour(conn, ident, valise["catan"])["code"] == "deja"


def test_retour_jamais_avant_le_depart(conn, valise):
    ident = valises.faire_partir(conn, str(valise["valise"]), "2026-12-05")["id_sortie"]
    valises.terminer(conn, ident, LUNDI)
    assert valises.lire(conn, ident)["retour_le"] == "2026-12-05"


# ---------------------------------------------------------------------------
# 4. Les manquants
# ---------------------------------------------------------------------------
@pytest.fixture
def termine(conn, valise):
    ident = _partir(conn, valise)
    valises.scanner_retour(conn, ident, valise["azul"])
    valises.scanner_retour(conn, ident, valise["catan"])
    valises.terminer(conn, ident, LUNDI)
    return ident


def test_retrouve(admin, conn, valise, termine, maintenant_fixe):
    r = admin.post(f"{V}/{termine}/retrouve", data={"id_exemplaire": valise["dixit"]})
    assert "« Dixit » noté retrouvé." in _lu(r)
    assert _etats(conn, termine)[valise["dixit"]] == "retrouve"
    r = admin.post(f"{V}/{termine}/retrouve", data={"id_exemplaire": valise["dixit"]})
    assert "déjà noté retrouvé" in _lu(r)
    r = admin.post(f"{V}/{termine}/retrouve", data={"id_exemplaire": valise["azul"]})
    assert "n'est pas noté manquant" in _lu(r)


def test_signaler_une_fois_et_pas_deux(admin, conn, valise, termine, maintenant_fixe):
    cat = services.creer_categorie_signalement(conn, "Perdu")
    r = admin.post(f"{V}/{termine}/signaler",
                   data={"id_exemplaire": valise["dixit"], "id_categorie": str(cat)})
    assert "« Dixit » signalé au carnet de maintenance." in _lu(r)
    lignes = conn.execute("SELECT id_exemplaire, id_categorie, texte FROM signalements").fetchall()
    assert [tuple(l) for l in lignes] == [(
        valise["dixit"], cat,
        "Manquant au retour de « Valise 2 », sortie du 29 novembre 2026.")]
    r = admin.post(f"{V}/{termine}/signaler",
                   data={"id_exemplaire": valise["dixit"], "id_categorie": str(cat)})
    assert "déjà signalé au carnet" in _lu(r)
    assert conn.execute("SELECT COUNT(*) FROM signalements").fetchone()[0] == 1
    # L'entrée est au carnet du bureau.
    assert "Manquant au retour de « Valise 2 »" in _lu(admin.get("/admin/signalements"))
    # Et le contrôle ne se rouvre plus.
    r = admin.post(f"{V}/{termine}/rouvrir")
    assert "ne se rouvre plus" in _lu(r)
    assert valises.lire(conn, termine)["retour_le"] is not None


def test_categorie_inactive_ou_absente_refusee(admin, conn, valise, termine, maintenant_fixe):
    active = services.creer_categorie_signalement(conn, "Perdu")
    inactive = services.creer_categorie_signalement(conn, "Ancienne")
    conn.execute("UPDATE categories_signalement SET actif = 0 WHERE id_categorie = ?",
                 (inactive,))
    conn.commit()
    for valeur in (str(inactive), "", "abc"):
        r = admin.post(f"{V}/{termine}/signaler",
                       data={"id_exemplaire": valise["dixit"], "id_categorie": valeur})
        assert "Choisissez une catégorie" in _lu(r)
    assert conn.execute("SELECT COUNT(*) FROM signalements").fetchone()[0] == 0
    assert active


def test_sans_categorie_active_le_signalement_part_sans_categorie(admin, conn, valise, termine,
                                                                  maintenant_fixe):
    conn.execute("UPDATE categories_signalement SET actif = 0")   # le premier remplissage
    conn.commit()
    page = admin.get(f"{V}/{termine}").text
    assert 'name="id_categorie"' not in page
    admin.post(f"{V}/{termine}/signaler", data={"id_exemplaire": valise["pandemic"]})
    assert conn.execute("SELECT id_categorie FROM signalements").fetchone()[0] is None


def test_aucun_champ_libre_sur_les_ecrans_des_valises(admin, conn, valise, termine,
                                                      maintenant_fixe):
    for chemin in (V, f"{V}/{termine}"):
        page = admin.get(chemin).text
        assert "<textarea" not in page
        assert not re.search(r'<input type="text"', page), chemin


def test_les_etats_sont_dits_en_mots(admin, conn, valise, termine, maintenant_fixe):
    valises.retrouver(conn, termine, valise["dixit"])
    page = admin.get(f"{V}/{termine}").text
    for etat, mot in (("revenu", "Revenu"), ("manquant", "Manquant"), ("retrouve", "Retrouvé")):
        assert f'<span class="valise-etat valise-etat--{etat}">{mot}</span>' in page


# ---------------------------------------------------------------------------
# 5. PDF, bilan, gardes, journal, formation, clôture, prêt inchangé
# ---------------------------------------------------------------------------
def test_le_pdf_de_la_liste(admin, conn, valise, maintenant_fixe):
    ident = _partir(conn, valise, [valise["rdv1"]])
    r = admin.get(f"{V}/{ident}/liste.pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF") and r.content.rstrip().endswith(b"%%EOF")
    assert len(re.findall(rb"/Type /Page\b", r.content)) == 1


def test_le_pdf_tient_sur_une_page_pour_une_valise_ordinaire(conn, valise):
    for i in range(20):
        _jeu(conn, f"Jeu de la valise {i:02d}", valise["valise"])
    ident = _partir(conn, valise)
    s = valises.lire(conn, ident)
    contenu = exports.valise_pdf(s, valises.contenu(conn, ident), "Ludothèque des Essais")
    assert len(re.findall(rb"/Type /Page\b", contenu)) == 1


def test_bilan_section_valises_et_feuille_excel(admin, conn, valise, maintenant_fixe):
    from openpyxl import load_workbook
    ident = _partir(conn, valise)
    valises.scanner_retour(conn, ident, valise["azul"])
    valises.terminer(conn, ident, LUNDI)
    valises.retrouver(conn, ident, valise["catan"])
    b = valises.bilan(conn, date(2026, 11, 1), date(2026, 11, 30))
    assert (b["sorties"], b["jeux"], b["revenus"], b["manquants"], b["retrouves"]) == (1, 4, 1, 2, 1)
    assert [m["nom"] for m in b["manquants_liste"]] == ["Dixit", "Pandemic"]
    page = _lu(admin.get("/admin/rendez-vous/bilan", params={"du": "2026-11-01",
                                                             "au": "2026-11-30"}))
    assert "1 sortie de valise, 4 jeux partis." in page and "Manquants non retrouvés" in page
    wb = load_workbook(io.BytesIO(admin.get("/admin/rendez-vous/bilan/export.xlsx",
                                            params={"du": "2026-11-01", "au": "2026-11-30"}
                                            ).content))
    assert exports.FEUILLE_VALISES in wb.sheetnames
    valeurs = [c.value for l in wb[exports.FEUILLE_VALISES].iter_rows() for c in l]
    assert "Dixit" in valeurs and "Pandemic" in valeurs


def test_toutes_les_routes_neuves_refusees_sans_session_admin(bases, conn, valise,
                                                             maintenant_fixe, monkeypatch):
    ident = _partir(conn, valise)
    monkeypatch.setenv("PRET_TOKEN", JETON)
    c = _client()
    c.cookies.set("jeton_pret", JETON)    # même un bénévole à jeton
    gets = (V, f"{V}/{ident}", f"{V}/{ident}/liste.pdf", f"{V}/{ident}/retour",
            f"{V}/{ident}/retour/{valise['azul']}", f"{V}/{ident}/retour/saisie?code=1")
    for chemin in gets:
        r = c.get(chemin, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/admin?suite="), chemin
    posts = (V, f"{V}/{ident}/modifier", f"{V}/{ident}/annuler", f"{V}/{ident}/retour/cases",
             f"{V}/{ident}/retour/ranger", f"{V}/{ident}/terminer", f"{V}/{ident}/rouvrir",
             f"{V}/{ident}/retrouve", f"{V}/{ident}/signaler")
    for chemin in posts:
        r = c.post(chemin, data={"id_exemplaire": valise["azul"], "confirmation": "oui",
                                 "revenu": valise["azul"]}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/admin?suite="), chemin
    assert all(e is None for e in _etats(conn, ident).values())
    assert valises.lire(conn, ident)["en_cours"]


def test_les_routes_neuves_sont_vues_par_le_test_des_gardes(bases):
    from fastapi.routing import APIRoute

    from app.main import app
    from tests.test_gardes_routes import est_gardee
    neuves = [r for r in app.routes if isinstance(r, APIRoute) and r.path.startswith(V)]
    assert len(neuves) == 15
    assert all(est_gardee(r) for r in neuves)


def test_journal(admin, conn, valise, maintenant_fixe, _journal_isole):
    cat = services.creer_categorie_signalement(conn, "Perdu")
    admin.post(V, data={"id_emplacement": str(valise["valise"]), "depart_le": "2026-11-29",
                        "rendez_vous": [str(valise["rdv1"])]})
    ident = conn.execute("SELECT MAX(id_sortie) FROM sorties_valise").fetchone()[0]
    admin.post(f"{V}/{ident}/modifier", data={"depart_le": "2026-11-28"})
    admin.get(f"{V}/{ident}/retour/{valise['azul']}")
    admin.post(f"{V}/{ident}/retour/cases", data={"revenu": [valise["azul"], valise["catan"]],
                                                  "avant": [valise["azul"]]})
    admin.post(f"{V}/{ident}/terminer")
    admin.post(f"{V}/{ident}/rouvrir")
    admin.post(f"{V}/{ident}/terminer")
    admin.post(f"{V}/{ident}/retrouve", data={"id_exemplaire": valise["dixit"]})
    admin.post(f"{V}/{ident}/signaler", data={"id_exemplaire": valise["pandemic"],
                                               "id_categorie": str(cat)})
    actions = [(l["action"], l.get("ref"), l.get("objet")) for l in _journal(_journal_isole)
               if l["module"] == "rendez_vous"]
    assert actions == [
        ("valise_partie", str(ident), str(valise["valise"])),
        ("valise_sortie_modifiee", str(ident), None),
        ("valise_retour_termine", str(ident), "2 manquants"),
        ("valise_retour_rouvert", str(ident), None),
        ("valise_retour_termine", str(ident), "2 manquants"),
        ("valise_manquant_retrouve", str(ident), valise["dixit"]),
        ("valise_manquant_signale", str(ident), valise["pandemic"]),
    ]
    texte = _journal_isole.read_text(encoding="utf-8")
    assert "Valise 2" not in texte and "Manquant au retour" not in texte


def test_formation_vide_les_sorties(conn, valise):
    from app import formation
    ident = _partir(conn, valise, [valise["rdv1"]])
    valises.terminer(conn, ident, LUNDI)
    valises.signaler(conn, ident, valise["azul"], None)
    formation._vider_base_pret(conn)
    for table in ("sorties_valise", "sorties_valise_rendez_vous", "sorties_valise_contenu"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_cloture_ne_touche_a_rien(conn, valise):
    ident = _partir(conn, valise, [valise["rdv1"]])
    valises.scanner_retour(conn, ident, valise["azul"])

    def photo():
        return [[tuple(l) for l in conn.execute(f"SELECT * FROM {t}")]
                for t in ("sorties_valise", "sorties_valise_rendez_vous",
                          "sorties_valise_contenu")]
    avant = photo()
    services.cloturer_evenement(conn)
    assert photo() == avant


def test_une_boite_retiree_pendant_la_sortie_se_controle_quand_meme(admin, conn, valise,
                                                                    maintenant_fixe):
    ident = _partir(conn, valise)
    services.retirer_exemplaire(conn, valise["pandemic"], "abîmée")
    contenu = {j["id_exemplaire"]: j for j in valises.contenu(conn, ident)}
    assert contenu[valise["pandemic"]]["retiree"]
    admin.get(f"{V}/{ident}/retour/{valise['pandemic']}")
    assert _etats(conn, ident)[valise["pandemic"]] == "revenu"
    assert "retirée du parc depuis" in _lu(admin.get(f"{V}/{ident}"))


def test_jamais_la_table_prets_et_stats_identique(bases, conn, valise):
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
    ident = _partir(conn, valise)
    valises.scanner_retour(conn, ident, valise["azul"])
    valises.terminer(conn, ident, LUNDI)
    assert capture() == avant
    assert conn.execute("SELECT COUNT(*) FROM prets").fetchone()[0] == 0
    assert not services.est_sorti(conn, valise["catan"])


def test_le_pret_ne_change_pas_pour_le_benevole(benevole, conn, valise):
    """Une boîte partie en valise : l'écran de prêt, la fiche publique et le
    scanner du bénévole à jeton sont ceux d'avant, au caractère près."""
    chemins = (f"/pret/{valise['catan']}", f"/jeu/{valise['catan']}", "/scanner")

    def capture():
        pages = {}
        for chemin in chemins:
            r = benevole.get(chemin)
            assert r.status_code == 200, chemin
            # L'identifiant d'appareil du scanner est aléatoire.
            pages[chemin] = re.sub(r'data-appareil="[^"]*"', "", r.text)
        return pages
    avant = capture()
    ident = _partir(conn, valise)
    assert capture() == avant
    valises.scanner_retour(conn, ident, valise["catan"])
    assert capture() == avant


def test_aucun_import_d_une_autre_base():
    from pathlib import Path
    source = Path("app/valises.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from|import) app\.(tournoi|planning)", source, re.M)
    assert not re.search(r"(INSERT INTO|UPDATE|DELETE FROM)\s+prets\b", source)
