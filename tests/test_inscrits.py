"""
Inscrire, corriger, retirer au comptoir (lot creneaux-6c, arbitrages 11 et 22).

Visiteur et bénévole sont de vrais clients, un jeton est en vigueur, aucune session admin.
Chaque refus a son témoin : le même envoi écrit quand la condition tombe. L'effacement se
prouve sur les octets du fichier et du journal d'écriture, une connexion tenue ouverte.
"""

from __future__ import annotations

import html
import io
import json
import logging
import re
import threading
import time

import pytest

from app import journal
from app.tournoi import creneaux, gagnant, inscrits, models, services
from app.tournoi import db as tdb
from tests.test_gagnant import _octets
from tests.test_import_programme import _regler, anonyme, client, conn  # noqa: F401
from tests.test_tournoi_annule import JETON, _tournoi, benevole, visiteur  # noqa: F401

NOM = "Zebulon-Le-Comptoir-QX7"
AUTRE = "Yolande-Du-Comptoir-WK3"
MEMBRE = "Membre-Discret-VB9"
HOSTILES = ["</title><script>alert(1)</script>", "'><img src=x onerror=alert(1)>", "{{ 7*7 }}",
            "x');alert(1);//", "L'Équipe « A » & Cie", "&#39;+alert(1)", "../../etc", "a%20b?c=d&e"]
ETATS = [e for e in models.ETATS]


@pytest.fixture
def carnet(anonyme, _journal_isole):
    """Le journal sur disque, reposé APRÈS le premier import de l'application, qui le configure."""
    journal.configurer(_journal_isole, console=False)
    return _journal_isole


def _noms(conn, t):
    return [i["pseudo"] for i in services.lister_inscriptions(conn, t)]


def _page(client, t, suite=""):
    r = client.get(f"/tournoi/{t}/inscrits{suite}")
    return " ".join(html.unescape(r.text).split())


def _jeton(page):
    return re.search(r'name="jeton" value="([^"]+)"', page)[1]


def _poste(client, t, pseudo=NOM, **corps):
    return client.post(f"/tournoi/{t}/inscrits", data={"pseudo": pseudo, **corps},
                       follow_redirects=False)


def _formulaires(page):
    """[(action, {champ: valeur}, boutons)] : ce qu'un navigateur SANS JavaScript enverrait."""
    trouves = []
    for m in re.finditer(r'<form method="post" action="([^"]+)"[^>]*>(.*?)</form>', page, re.S):
        champs = {n: html.unescape(v) for balise in re.findall(r"<input[^>]*>", m[2], re.S)
                  for n, v in [(re.search(r'name="([^"]+)"', balise)[1],
                                (re.search(r'value="([^"]*)"', balise) or ["", ""])[1])]}
        boutons = " ".join(html.unescape(re.sub(r"<[^>]+>", "", b)).strip()
                           for b in re.findall(r"<button[^>]*>(.*?)</button>", m[2], re.S))
        trouves.append((html.unescape(m[1]), champs, boutons))
    return trouves


def _tap(client, page, bouton):
    action, champs, _ = next(f for f in _formulaires(page) if f[2] == bouton)
    return client.post(action, data=champs, follow_redirects=False)


def _amener(conn, etat, mode="high_score", equipes=False, inscrits_=4):
    # Les quatre inscrits de `_tournoi` sont lancés ensemble : deux rondes suisses sur trois restent.
    t = _tournoi(conn, "annonce" if etat == "annule" else etat, inscrits_, mode,
                 **({"par_equipes": True, "taille_equipe": 2} if equipes else {}))
    if etat == "annule":
        assert services.annuler_tournoi(conn, t)
    return t


def _connexion():
    return tdb.get_connection()


# ===========================================================================
# Inscrire : chaque état, chaque mode, chaque format
# ===========================================================================
ATTENDU = {"brouillon": None, "annonce": None, "inscriptions": None, "annule": "annule",
           "termine": "termine"}
LANCE = {"high_score": None, "ronde_suisse": None, "round_robin": "round_robin",
         "elimination": "elimination"}


@pytest.mark.parametrize("equipes", [False, True])
@pytest.mark.parametrize("mode", services.MODES_SCORING)
@pytest.mark.parametrize("etat", ETATS)
def test_chaque_etat_mode_format(conn, benevole, etat, mode, equipes):
    t = _amener(conn, etat, mode, equipes)
    attendu = LANCE[mode] if etat == "lance" else ATTENDU[etat]
    avant = _noms(conn, t)
    page = _page(benevole, t)
    assert ('id="inscrit-pseudo"' in page) is (attendu is None)
    r = _poste(benevole, t, membre_1=MEMBRE)
    if attendu is None:
        assert r.status_code == 303 and _noms(conn, t) == [*avant, NOM]
        i = services.lister_inscriptions(conn, t)[-1]
        assert i["membres_liste"] == ([MEMBRE] if equipes else [])
    else:
        assert r.status_code == 409 and _noms(conn, t) == avant
        corps = html.unescape(r.text)
        assert inscrits.REFUS[attendu] in corps and NOM in corps         # saisie gardée
        assert "Inscrire quand même" not in corps
        # Témoin : le même envoi, sans l'état qui l'empêche.
        conn.execute("UPDATE creneaux SET etat = 'publie', etat_tournoi = 'inscriptions'")
        conn.commit()
        assert _poste(benevole, t).status_code == 303 and NOM in _noms(conn, t)


def test_lance_la_personne_ajoutee_joue_vraiment(conn, benevole):
    """High score : une ligne de score. Suisse : appariée dès la ronde suivante."""
    t = _amener(conn, "lance", "high_score")
    _poste(benevole, t)
    assert NOM in [l["pseudo"] for l in services.lignes_high_score(conn, t)]
    t = _amener(conn, "lance", "ronde_suisse")
    assert "à partir de la ronde 2, avec 0 point" in _page(benevole, t)
    _poste(benevole, t)
    for n in (1, 2):
        services.enregistrer_resultats_suisse(conn, t, n, {
            r["id_rencontre"]: "a" for r in services.rencontres_de_ronde(conn, t, n)})
        services.generer_ronde_suivante(conn, t)
    joue = [(m["pseudo_a"], m["pseudo_b"]) for m in services.rencontres_de_ronde(conn, t, 2)]
    assert sum(NOM in paire for paire in joue) == 1


def test_derniere_ronde_suisse_tiree(conn, benevole):
    t = _amener(conn, "lance", "ronde_suisse")
    conn.execute("UPDATE creneaux SET nb_rondes = 1")
    conn.commit()
    r = _poste(benevole, t)
    assert r.status_code == 409 and NOM not in _noms(conn, t)
    assert inscrits.REFUS["rondes_finies"] in html.unescape(r.text)
    conn.execute("UPDATE creneaux SET nb_rondes = 2")                   # témoin
    conn.commit()
    assert _poste(benevole, t).status_code == 303


def test_termine_sans_avoir_ete_lance(conn, benevole):
    t = _amener(conn, "annonce")
    services.changer_etat(conn, t, "termine")
    assert _poste(benevole, t).status_code == 409 and NOM not in _noms(conn, t)


# ===========================================================================
# L'écran
# ===========================================================================
def test_ecran_tete_places_et_ordre(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=2)
    conn.execute("UPDATE creneaux SET joueurs_max = 5, lieu_libre = 'Mezzanine'")
    conn.commit()
    page = _page(benevole, t)
    assert "3 places restantes" in page and "2 inscrits pour 5 places" in page
    assert "Mezzanine" in page and "Carcassonne" in page
    _poste(benevole, t)
    page = _page(benevole, t)
    assert "2 places restantes" in page
    liste = re.findall(r'class="inscrits-nom">([^<]+)<', page)
    assert liste == _noms(conn, t)[::-1] and liste[0] == NOM
    # Le champ vient avant la liste, et le focus y est.
    assert re.search(r'id="inscrit-pseudo"[^>]*autofocus', page)
    assert page.index('id="inscrit-pseudo"') < page.index('class="inscrits-liste"')
    conn.execute("UPDATE creneaux SET joueurs_max = NULL")
    conn.commit()
    assert "Sans limite" in _page(benevole, t)


def test_apres_envoi_le_message_nomme_et_se_relie_au_champ(conn, benevole):
    t = _amener(conn, "annonce")
    r = benevole.post(f"/tournoi/{t}/inscrits", data={"pseudo": NOM})
    page = " ".join(html.unescape(r.text).split())
    assert f'role="status" id="inscrit-fait"> <p>Inscription enregistrée : <strong>{NOM}</strong>' in page
    assert re.search(r'id="inscrit-pseudo"[^>]*autofocus[^>]*value=""[^>]*'
                     r'aria-describedby="inscrit-fait inscrit-consigne inscrit-public"', page)
    assert r.headers["cache-control"] == "no-store" and "noindex" in r.headers["x-robots-tag"]


def test_atteint_en_un_tap(conn, benevole, visiteur):
    t = _amener(conn, "inscriptions")
    lien = f'href="/tournoi/{t}/inscrits"'
    for adresse in ("/tournois", f"/tournoi/{t}/gerer"):
        assert lien in benevole.get(adresse).text
    for adresse in ("/tournois", f"/tournoi/{t}", "/", "/programme"):
        assert "/inscrits" not in visiteur.get(adresse).text
    # Un seul endroit : la gestion n'a plus ni champ d'ajout, ni retrait.
    gestion = benevole.get(f"/tournoi/{t}/gerer").text
    assert "/participant" not in gestion and "/retirer" not in gestion


def test_equipe_incomplete_est_dite(conn, benevole):
    t = _amener(conn, "annonce", equipes=True, inscrits_=0)
    page = _page(benevole, t)
    assert "Nom de l'équipe" in page and "Membres (facultatif)" in page
    assert re.search(r'<details class="recherche fiche-options">', page)       # replié
    r = benevole.post(f"/tournoi/{t}/inscrits", data={"pseudo": NOM, "membre_1": MEMBRE})
    page = " ".join(html.unescape(r.text).split())
    assert page.count("Équipe incomplète : 1 membre noté sur 2") == 2          # message, liste
    benevole.post(f"/tournoi/{t}/inscrits", data={"pseudo": AUTRE, "membre_1": "A", "membre_2": "B"})
    assert _page(benevole, t).count("incomplète") == 1                         # celle-ci est complète


CONSIGNES = {
    "brouillon": "Ces noms ne sont pas publics : le tournoi est en brouillon.",
    "annonce": "Ces noms ne sont pas publics. Ils le seront dès l'ouverture",
    "inscriptions": "Ces noms sont publics, sur la page du tournoi.",
    "lance": "Ces noms sont publics, sur la page du tournoi."}


@pytest.mark.parametrize("etat", CONSIGNES)
def test_ce_que_voit_le_public_est_dit_et_vrai(conn, benevole, visiteur, etat):
    t = _amener(conn, etat)
    page = _page(benevole, t)
    assert CONSIGNES[etat] in page
    assert page.index(CONSIGNES[etat]) < page.index('id="inscrit-pseudo"')      # avant de taper
    assert sum(c in page for c in set(CONSIGNES.values())) == 1
    assert inscrits.CONSIGNE in page
    _poste(benevole, t)
    assert (NOM in visiteur.get(f"/tournoi/{t}").text) is ("sont publics, " in page)


def test_aucun_autre_champ_libre(conn, benevole):
    t = _amener(conn, "annonce", equipes=True)
    page = benevole.get(f"/tournoi/{t}/inscrits").text
    noms = {n for n in re.findall(r'<(?:input|textarea)[^>]*name="([^"]+)"', page.split("<main")[1])}
    assert noms == {"jeton", "pseudo", "membre_1", "membre_2"}


def test_un_refus_se_retrouve_par_le_retour_en_arriere(conn, benevole):
    """`no-store` sur la réponse à un POST : le navigateur rend une erreur brute (essayé)."""
    t = _amener(conn, "annonce", inscrits_=1)
    i = services.lister_inscriptions(conn, t)[0]["id_inscription"]
    for chemin in ("", f"/{i}/corriger"):
        assert benevole.get(f"/tournoi/{t}/inscrits{chemin}").headers["cache-control"] == "no-store"
        r = benevole.post(f"/tournoi/{t}/inscrits{chemin}", data={"pseudo": ""})
        assert r.status_code == 400 and r.headers["cache-control"] == "private"
        assert r.headers["x-robots-tag"] == "noindex"


# ===========================================================================
# Vide, trop long, complet, déjà inscrit
# ===========================================================================
@pytest.mark.parametrize("nom", ["", "   ", "\t\n", "​​", "‮", "⁦ ⁩", " "])
def test_vide(conn, benevole, nom):
    t = _amener(conn, "annonce", inscrits_=0)
    r = _poste(benevole, t, nom, membre_1="x")
    assert r.status_code == 400 and _noms(conn, t) == []
    corps = html.unescape(r.text)
    assert inscrits.REFUS["vide"] in corps
    assert re.search(r'id="inscrit-pseudo"[^>]*aria-describedby="inscrit-erreur [^>]*aria-invalid="true"', corps)
    assert _poste(benevole, t, nom + "a").status_code == 303                    # témoin


def test_trop_long(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=0, equipes=True)
    for corps, garde in (({"pseudo": "x" * 41}, "x" * 41),
                         ({"pseudo": "ok", "membre_1": "y" * 41}, "y" * 41)):
        r = benevole.post(f"/tournoi/{t}/inscrits", data=corps)
        assert r.status_code == 400 and _noms(conn, t) == [] and f'value="{garde}"' in r.text
    assert '<details class="recherche fiche-options" open>' in r.text           # le membre se voit
    assert _poste(benevole, t, "x" * 40, membre_1="y" * 40).status_code == 303
    assert len(benevole.post(f"/tournoi/{t}/inscrits", data={"pseudo": "z" * 900_000}).text) < 30_000


def test_complet_puis_quand_meme(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=2)
    conn.execute("UPDATE creneaux SET joueurs_max = 2")
    conn.commit()
    r = _poste(benevole, t)
    assert r.status_code == 409 and NOM not in _noms(conn, t)
    corps = html.unescape(r.text)
    assert inscrits.REFUS["complet"] in corps and f'value="{NOM}"' in corps
    r = _tap(benevole, r.text, "Inscrire quand même")
    assert r.status_code == 303 and _noms(conn, t)[-1] == NOM
    assert "3 inscrits pour 2 places" in _page(benevole, t)
    conn.execute("UPDATE creneaux SET joueurs_max = 4")                         # témoin
    conn.commit()
    assert _poste(benevole, t, AUTRE).status_code == 303


@pytest.mark.parametrize("variante", [NOM, NOM.upper(), f"  {NOM.lower()} ", NOM.replace("-", " - "),
                                      NOM + "​", "Ｚ" + NOM[1:]])
def test_deja_inscrit_puis_quand_meme(conn, benevole, variante):
    t = _amener(conn, "annonce", inscrits_=0)
    assert _poste(benevole, t).status_code == 303
    r = _poste(benevole, t, variante)
    assert r.status_code == 409
    assert len(_noms(conn, t)) == 1 and inscrits.REFUS["deja_inscrit"] in html.unescape(r.text)
    assert _tap(benevole, r.text, "Inscrire quand même").status_code == 303
    assert len(_noms(conn, t)) == 2


def test_un_homonyme_d_un_autre_tournoi_ne_compte_pas(conn, benevole):
    a, b = _amener(conn, "annonce", inscrits_=0), _amener(conn, "annonce", inscrits_=0)
    assert _poste(benevole, a).status_code == _poste(benevole, b).status_code == 303


def test_complet_et_deja_inscrit_une_seule_question(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=0)
    conn.execute("UPDATE creneaux SET joueurs_max = 1")
    conn.commit()
    _poste(benevole, t)
    r = _poste(benevole, t)
    corps = html.unescape(r.text)
    assert inscrits.REFUS["complet"] in corps and inscrits.REFUS["deja_inscrit"] in corps
    assert _tap(benevole, r.text, "Inscrire quand même").status_code == 303
    assert _noms(conn, t) == [NOM, NOM]


def test_quand_meme_ne_confirme_que_ce_qui_a_ete_lu(conn, benevole):
    """Question « déjà inscrit » ; le tournoi se remplit pendant qu'elle est à l'écran."""
    t = _amener(conn, "annonce", inscrits_=0)
    _poste(benevole, t)
    question = _poste(benevole, t).text
    conn.execute("UPDATE creneaux SET joueurs_max = 1")
    conn.commit()
    r = _tap(benevole, question, "Inscrire quand même")
    assert r.status_code == 409 and _noms(conn, t) == [NOM]
    assert inscrits.REFUS["complet"] in html.unescape(r.text)
    assert _tap(benevole, r.text, "Inscrire quand même").status_code == 303     # et pas deux questions de plus
    assert _noms(conn, t) == [NOM, NOM]
    # L'inverse : « complet » confirmé, l'homonyme arrive ensuite.
    question = _poste(benevole, t, AUTRE).text
    services.ajouter_participant(conn, t, AUTRE)
    r = _tap(benevole, question, "Inscrire quand même")
    assert r.status_code == 409 and _noms(conn, t).count(AUTRE) == 1
    assert _tap(benevole, r.text, "Inscrire quand même").status_code == 303


def test_membres_gardes_par_quand_meme(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=0, equipes=True)
    _poste(benevole, t)
    r = _poste(benevole, t, membre_1=MEMBRE, membre_2="Deux")
    _tap(benevole, r.text, "Inscrire quand même")
    assert services.lister_inscriptions(conn, t)[-1]["membres_liste"] == [MEMBRE, "Deux"]


# ===========================================================================
# Rétablir et inscrire
# ===========================================================================
@pytest.mark.parametrize("avant, apres", [("annonce", "annonce"), ("inscriptions", "annonce"),
                                          ("lance", "lance")])
def test_retablir_et_inscrire(conn, benevole, avant, apres):
    t = _tournoi(conn, avant)
    services.annuler_tournoi(conn, t)
    r = _poste(benevole, t)
    if avant == "lance":
        assert "redeviennent publics" in r.text              # dit AVANT le tap
    r = _tap(benevole, r.text, "Rétablir le tournoi et inscrire")
    assert r.status_code == 303 and NOM in _noms(conn, t)
    assert services.get_tournoi(conn, t)["etat"] == apres


@pytest.mark.parametrize("mode", ["elimination", "round_robin"])
def test_retablir_ne_sert_a_rien_rien_n_est_retabli(conn, benevole, mode):
    """Rétabli, ce tournoi refuserait encore : pas d'effet de bord public pour rien."""
    t = _tournoi(conn, "lance", 4, mode)
    services.annuler_tournoi(conn, t)
    assert "Rétablir le tournoi et inscrire" not in _poste(benevole, t).text
    r = _poste(benevole, t, retablir="1")
    assert r.status_code == 409 and services.est_annule(conn, t) and NOM not in _noms(conn, t)


def test_retablir_termine(conn, benevole):
    t = _tournoi(conn, "termine")
    conn.execute("UPDATE creneaux SET etat = 'annule'")
    conn.commit()
    assert _poste(benevole, t, retablir="1").status_code == 409 and services.est_annule(conn, t)


def test_retablir_puis_question_ne_retablit_qu_a_la_fin(conn, benevole):
    t = _tournoi(conn, "annonce", 0)
    services.ajouter_participant(conn, t, NOM)
    services.annuler_tournoi(conn, t)
    r = _tap(benevole, _poste(benevole, t).text, "Rétablir le tournoi et inscrire")
    assert r.status_code == 409 and services.est_annule(conn, t) and _noms(conn, t) == [NOM]
    r = _tap(benevole, r.text, "Rétablir le tournoi et inscrire quand même")
    assert r.status_code == 303 and not services.est_annule(conn, t) and len(_noms(conn, t)) == 2


def test_retablir_seul_revient_a_l_ecran(conn, benevole):
    t = _amener(conn, "annule")
    r = _tap(benevole, benevole.get(f"/tournoi/{t}/inscrits").text, "Rétablir le tournoi")
    assert r.headers["location"] == f"/tournoi/{t}/inscrits"
    for retour in ("", "//ailleurs.example", "gerer"):
        r = benevole.post(f"/tournoi/{t}/retablir", data={"retour": retour}, follow_redirects=False)
        assert r.headers["location"] == f"/tournoi/{t}/gerer"


# ===========================================================================
# Envoi rejoué, course
# ===========================================================================
def test_envoi_rejoue_rend_la_meme_inscription(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=0)
    j = _jeton(_page(benevole, t))
    a, b = _poste(benevole, t, jeton=j), _poste(benevole, t, jeton=j)
    assert a.status_code == b.status_code == 303 and a.headers["location"] == b.headers["location"]
    assert _noms(conn, t) == [NOM]
    # Témoin : un formulaire neuf, lui, pose la question, et peut inscrire.
    assert _poste(benevole, t, jeton=_jeton(_page(benevole, t))).status_code == 409
    assert _poste(benevole, t, AUTRE, jeton=_jeton(_page(benevole, t))).status_code == 303


def test_rejeu_reconnu_meme_apres_changement_d_etat(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=0)
    j = _jeton(_page(benevole, t))
    _poste(benevole, t, jeton=j)
    services.annuler_tournoi(conn, t)
    assert _poste(benevole, t, jeton=j).status_code == 303 and _noms(conn, t) == [NOM]


def test_rejeu_apres_correction_ne_double_pas_en_silence(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=0)
    j = _jeton(_page(benevole, t))
    _poste(benevole, t, "Zebulom", jeton=j)
    i = services.lister_inscriptions(conn, t)[0]["id_inscription"]
    inscrits.corriger(conn, t, i, NOM)
    r = _poste(benevole, t, "Zebulom", jeton=j)
    assert r.status_code == 409 and _noms(conn, t) == [NOM]
    assert inscrits.REFUS["formulaire_servi"] in html.unescape(r.text)


def test_retour_en_arriere_un_autre_nom_n_est_pas_perdu(conn, benevole):
    """Page gardée par le navigateur : même jeton, autre personne. Ni perdue, ni confondue."""
    t = _amener(conn, "annonce", inscrits_=0)
    j = _jeton(_page(benevole, t))
    _poste(benevole, t, jeton=j)
    r = _poste(benevole, t, AUTRE, jeton=j)
    assert r.status_code == 409 and AUTRE in r.text
    assert _jeton(r.text) != j
    assert _tap(benevole, r.text, "Inscrire quand même").status_code == 303
    assert _noms(conn, t) == [NOM, AUTRE]


def test_quand_meme_rejoue_ne_double_pas(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=0)
    _poste(benevole, t)
    question = _poste(benevole, t).text                       # sans jeton : en tire un
    assert _jeton(question)
    for _ in range(3):
        assert _tap(benevole, question, "Inscrire quand même").status_code == 303
    assert _noms(conn, t) == [NOM, NOM]


def test_ancien_formulaire_rejoue_n_a_pas_de_jeton_mais_demande(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=0)
    for attendu in (303, 409, 409):
        r = benevole.post(f"/tournoi/{t}/participant", data={"pseudo": NOM}, follow_redirects=False)
        assert r.status_code == attendu
    assert _noms(conn, t) == [NOM]
    # « Inscrire quand même » vaut pour l'homonyme lu, pas pour un de plus.
    assert _poste(benevole, t, homonymes="1").status_code == 303
    assert _poste(benevole, t, homonymes="1").status_code == 409


@pytest.mark.parametrize("jeton", ["", "court", "x" * 200, "a b c d e f g h", "<script>alert(1)"])
def test_jeton_illisible_ignore(conn, benevole, jeton):
    t = _amener(conn, "annonce", inscrits_=0)
    assert _poste(benevole, t, jeton=jeton).status_code == 303
    assert _poste(benevole, t, AUTRE, jeton=jeton).status_code == 303          # jamais « déjà servi »
    r = _poste(benevole, t, jeton=jeton)
    assert r.status_code == 409 and (not jeton or jeton not in html.unescape(r.text))


def test_le_jeton_est_par_tournoi(conn, benevole):
    a, b = _amener(conn, "annonce", inscrits_=0), _amener(conn, "annonce", inscrits_=0)
    j = _jeton(_page(benevole, a))
    _poste(benevole, a, jeton=j)
    _poste(benevole, b, jeton=j)
    assert _noms(conn, a) == _noms(conn, b) == [NOM]


def test_recharger_la_page_n_inscrit_rien(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=0)
    adresse = _poste(benevole, t).headers["location"]
    for _ in range(2):
        assert NOM in benevole.get(adresse).text
    assert _noms(conn, t) == [NOM]


def _en_parallele(n, geste):
    barriere, rendus = threading.Barrier(n), []

    def un(k):
        c = _connexion()
        barriere.wait()
        try:
            rendus.append(geste(c, k))
        finally:
            c.close()
    fils = [threading.Thread(target=un, args=(k,)) for k in range(n)]
    [f.start() for f in fils]
    [f.join() for f in fils]
    return rendus


@pytest.mark.parametrize("tour", range(5))
def test_course_places_justes(conn, tour):
    t = _amener(conn, "annonce", inscrits_=0)
    conn.execute("UPDATE creneaux SET joueurs_max = 3")
    conn.commit()
    r = _en_parallele(8, lambda c, k: inscrits.inscrire(c, t, f"Joueur {k}"))
    assert sum(x["ok"] for x in r) == 3 == len(_noms(conn, t))
    assert all(x["raisons"] == ["complet"] for x in r if not x["ok"])


@pytest.mark.parametrize("tour", range(5))
@pytest.mark.parametrize("jeton", ["jeton-partage-1", ""])
def test_course_meme_nom(conn, jeton, tour):
    """Le même envoi rejoué, ou deux bénévoles qui tapent le même nom au même instant."""
    t = _amener(conn, "annonce", inscrits_=0)
    r = _en_parallele(8, lambda c, k: inscrits.inscrire(c, t, NOM, jeton=jeton))
    assert _noms(conn, t) == [NOM]
    assert sum(x["ok"] for x in r) == (8 if jeton else 1)


@pytest.mark.parametrize("tour", range(5))
def test_course_rien_de_perdu(conn, tour):
    t = _amener(conn, "annonce", inscrits_=0)
    r = _en_parallele(8, lambda c, k: inscrits.inscrire(c, t, f"Joueur {k}", jeton=f"jeton-no-{k}"))
    assert all(x["ok"] for x in r) and len(set(_noms(conn, t))) == 8


@pytest.mark.parametrize("geste", ["inscrire", "corriger", "vider_membres"])
def test_tout_se_lit_sous_le_verrou(conn, geste):
    """Le geste attend l'écriture en cours, et décide sur ce qu'elle a laissé."""
    t = _amener(conn, "annonce", inscrits_=0, equipes=True)
    i = services.ajouter_participant(conn, t, "Avant", [MEMBRE])["id_inscription"]
    autre = _connexion()
    autre.execute("BEGIN IMMEDIATE")
    rendu = []

    def agir():
        c = _connexion()
        rendu.append({"inscrire": lambda: inscrits.inscrire(c, t, NOM),
                      "corriger": lambda: inscrits.corriger(c, t, i, NOM),
                      "vider_membres": lambda: inscrits.vider_membres(c, t, i)}[geste]())
        c.close()
    fil = threading.Thread(target=agir)
    fil.start()
    time.sleep(0.2)
    if geste == "inscrire":
        autre.execute("UPDATE creneaux SET etat = 'annule'")
    else:
        autre.execute("DELETE FROM inscriptions")
    autre.commit()
    autre.close()
    fil.join()
    assert rendu == {"inscrire": [{"ok": False, "raisons": ["annule"], "homonymes": 0}],
                     "corriger": [{"ok": False, "raisons": ["inconnue"], "homonymes": 0}],
                     "vider_membres": [False]}[geste]


# ===========================================================================
# Corriger
# ===========================================================================
@pytest.mark.parametrize("mode", services.MODES_SCORING)
@pytest.mark.parametrize("etat", ETATS)
def test_corriger_garde_tout_dans_tout_etat(conn, benevole, etat, mode):
    t = _amener(conn, etat, mode)
    p = services.lister_inscriptions(conn, t)[0]
    conn.execute("UPDATE creneaux SET id_inscription_gagnante = ?", (p["id_inscription"],))
    conn.commit()
    photo = lambda: ([tuple(r) for r in conn.execute("SELECT * FROM rencontres")],  # noqa: E731
                     [tuple(r) for r in conn.execute("SELECT * FROM creneaux")],
                     [(i["id_inscription"], i["code_desinscription"], i["date_inscription"])
                      for i in services.lister_inscriptions(conn, t)])
    avant = photo()
    r = benevole.post(f"/tournoi/{t}/inscrits/{p['id_inscription']}/corriger",
                      data={"pseudo": NOM}, follow_redirects=False)
    assert r.headers["location"] == f"/tournoi/{t}/inscrits?fait=corrige&i={p['id_inscription']}"
    assert photo() == avant and _noms(conn, t)[0] == NOM
    assert gagnant.lire(conn, t)["nom"] == NOM
    assert services.desinscrire(conn, p["code_desinscription"])["ok"]


def test_corriger_refus_et_temoins(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=0)
    i = services.ajouter_participant(conn, t, NOM)["id_inscription"]
    services.ajouter_participant(conn, t, AUTRE)
    adresse = f"/tournoi/{t}/inscrits/{i}/corriger"
    for nom, raison in (("", "vide"), ("​", "vide"), ("x" * 41, "long"), (AUTRE.upper(), "deja_inscrit")):
        r = benevole.post(adresse, data={"pseudo": nom})
        assert r.status_code == 400 and inscrits.REFUS[raison] in html.unescape(r.text)
        assert _noms(conn, t) == [NOM, AUTRE]
    r = _tap(benevole, r.text, "Enregistrer quand même")
    assert r.status_code == 303 and _noms(conn, t) == [AUTRE.upper(), AUTRE]
    for nom in ("x" * 40, AUTRE + "2", AUTRE.lower() + "2", AUTRE + "2"):       # témoins, et la casse seule
        assert benevole.post(adresse, data={"pseudo": nom}, follow_redirects=False).status_code == 303
    assert _noms(conn, t)[0] == AUTRE + "2"
    assert benevole.post(adresse, data={"pseudo": AUTRE + "2"},
                         follow_redirects=False).headers["location"].endswith(f"fait=rien&i={i}")


def test_corriger_la_casse_malgre_un_homonyme(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=0)
    i = [services.ajouter_participant(conn, t, NOM)["id_inscription"] for _ in "ab"][0]
    assert inscrits.corriger(conn, t, i, NOM.upper())["ok"]


def test_membres_vides_ignores(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=0, equipes=True)
    _poste(benevole, t, membre_1=" ", membre_2="\u200b")
    assert services.lister_inscriptions(conn, t)[0]["membres"] is None


def test_corriger_les_membres_d_une_equipe(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=0, equipes=True)
    i = services.ajouter_participant(conn, t, NOM, [MEMBRE])["id_inscription"]
    page = benevole.get(f"/tournoi/{t}/inscrits/{i}/corriger").text
    action, champs, _ = next(f for f in _formulaires(page) if f[2] == "Enregistrer")
    assert champs == {"pseudo": NOM, "avec_membres": "1", "membre_1": MEMBRE, "membre_2": ""}
    benevole.post(action, data={**champs, "membre_2": "Deux"})
    assert services.lister_inscriptions(conn, t)[0]["membres_liste"] == [MEMBRE, "Deux"]
    r = benevole.post(action, data={**champs, "membre_2": "z" * 41})
    assert r.status_code == 400 and "z" * 41 in r.text
    assert benevole.post(action, data={**champs, "membre_2": "z" * 40},
                         follow_redirects=False).status_code == 303
    # Sans `avec_membres` (individuel), corriger le nom ne touche pas aux membres.
    benevole.post(action, data={"pseudo": AUTRE, "membre_1": "Intrus"})
    p = services.lister_inscriptions(conn, t)[0]
    assert (p["pseudo"], p["membres_liste"]) == (AUTRE, [MEMBRE, "z" * 40])


def test_corriger_une_equipe_de_plus_de_membres_que_la_taille(conn, benevole):
    """Réduire la taille n'efface pas les membres en trop quand on corrige le nom."""
    t = _amener(conn, "annonce", inscrits_=0, equipes=True)
    i = services.ajouter_participant(conn, t, NOM, ["A", "B", "C", "D"])["id_inscription"]
    page = benevole.get(f"/tournoi/{t}/inscrits/{i}/corriger").text
    action, champs, _ = next(f for f in _formulaires(page) if f[2] == "Enregistrer")
    benevole.post(action, data={**champs, "pseudo": AUTRE})
    p = services.lister_inscriptions(conn, t)[0]
    assert (p["pseudo"], p["membres_liste"]) == (AUTRE, ["A", "B", "C", "D"])


# ===========================================================================
# Effacer sur les octets
# ===========================================================================
GESTES = {
    "corriger": lambda c, t, i: inscrits.corriger(c, t, i, "Corrige-Au-Comptoir")["ok"],
    "corriger_court": lambda c, t, i: inscrits.corriger(c, t, i, "Al")["ok"],
    "corriger_membres": lambda c, t, i: inscrits.corriger(c, t, i, "Al", [])["ok"],
    "vider_membres": lambda c, t, i: inscrits.vider_membres(c, t, i),
    "retirer": lambda c, t, i: services.supprimer_participant(c, i, t)}
EFFACE = {"corriger": NOM, "corriger_court": NOM, "corriger_membres": MEMBRE,
          "vider_membres": MEMBRE, "retirer": NOM}


def _a_effacer(conn, voisins=0):
    t = _amener(conn, "annonce", inscrits_=0, equipes=True)
    for k in range(voisins):
        services.ajouter_participant(conn, t, f"Voisin numero {k}", ["Un membre", "Un autre"])
    i = services.ajouter_participant(conn, t, NOM, [MEMBRE])["id_inscription"]
    for k in range(voisins):
        services.ajouter_participant(conn, t, f"Voisine numero {k}", ["Un membre", "Un autre"])
    return t, i


@pytest.mark.parametrize("voisins", [0, 60])
@pytest.mark.parametrize("geste", GESTES)
def test_efface_sur_les_octets(conn, geste, voisins):
    t, i = _a_effacer(conn, voisins)
    assert EFFACE[geste].encode() in _octets(conn)                      # témoin de la mesure
    autre = _connexion()
    autre.execute("SELECT COUNT(*) FROM inscriptions").fetchone()
    try:
        assert GESTES[geste](conn, t, i)
        assert EFFACE[geste].encode() not in _octets(conn)
    finally:
        autre.close()


@pytest.mark.parametrize("geste", ["corriger", "corriger_membres", "vider_membres", "retirer"])
def test_contre_epreuve_sans_vider_le_journal(conn, geste, monkeypatch):
    for module in (inscrits, services):
        monkeypatch.setattr(module, "vider_le_journal_d_ecriture", lambda c: False)
    t, i = _a_effacer(conn)
    autre = _connexion()
    assert GESTES[geste](conn, t, i)
    assert EFFACE[geste].encode() in _octets(conn)
    autre.close()


def test_corriger_sous_secure_delete(conn):
    """Posé sur TOUTE connexion (lot 6b) ; la correction en dépend."""
    assert conn.execute("PRAGMA secure_delete").fetchone()[0] == 1


# ===========================================================================
# Retirer
# ===========================================================================
def test_retirer_ne_parle_du_gagnant_que_si_c_est_lui(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=2)
    a, b = [p["id_inscription"] for p in services.lister_inscriptions(conn, t)]
    for c in (lambda: gagnant.enregistrer(conn, t, id_inscription=a),
              lambda: gagnant.enregistrer(conn, t, nom="Un nom libre")):
        c()
        assert "gagnant enregistré" not in benevole.get(f"/tournoi/{t}/inscrits/{b}/retirer").text
    r = benevole.get(f"/tournoi/{t}/inscrits/{a}/retirer")
    assert r.headers["cache-control"] == "no-store" and "gagnant enregistré" not in r.text


def test_retirer_se_confirme_sans_javascript(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=1)
    i = services.lister_inscriptions(conn, t)[0]["id_inscription"]
    page = benevole.get(f"/tournoi/{t}/inscrits").text
    assert f'href="/tournoi/{t}/inscrits/{i}/retirer"' in page and "return confirm(" not in page.split("<main")[1].split("</main>")[0]
    assert not [f for f in _formulaires(page) if "retirer" in f[0] or "supprimer" in f[0]]
    confirmation = benevole.get(f"/tournoi/{t}/inscrits/{i}/retirer").text
    assert len(_noms(conn, t)) == 1 and "ne se défait pas" in confirmation
    r = _tap(benevole, confirmation, "Oui, retirer")
    assert r.headers["location"] == f"/tournoi/{t}/inscrits?fait=retire" and _noms(conn, t) == []
    assert "Inscription retirée." in benevole.get(r.headers["location"]).text
    # Rejoué, ou déjà retirée par un autre.
    assert _tap(benevole, confirmation, "Oui, retirer").headers["location"].endswith("fait=inconnue")


@pytest.mark.parametrize("mode", services.MODES_SCORING)
def test_retirer_dit_les_consequences(conn, benevole, mode):
    t = _amener(conn, "lance", mode)
    i = services.lister_inscriptions(conn, t)[0]["id_inscription"]
    adresse = f"/tournoi/{t}/inscrits/{i}/retirer"
    page = " ".join(html.unescape(benevole.get(adresse).text).split())
    assert ("rencontre" in page.split("Oui, retirer")[0]) is (mode != "high_score")
    assert "gagnant enregistré" not in page and "Son score" not in page and "jouée" not in page
    if mode == "high_score":
        services.enregistrer_scores_high_score(conn, t, {i: 12})
    else:
        services.enregistrer_resultats_suisse(conn, t, 1, {
            r["id_rencontre"]: "a" for r in services.rencontres_de_ronde(conn, t, 1)})
    gagnant.enregistrer(conn, t, id_inscription=i)
    page = " ".join(html.unescape(benevole.get(adresse).text).split())
    assert "C'est le gagnant enregistré" in page
    assert ("Son score quitte le classement" if mode == "high_score" else "(1 jouée)") in page
    benevole.post(adresse)
    assert gagnant.lire(conn, t) is None
    for ecran in ("", "/gerer", "/inscrits", "/scores", "/rondes", "/arbre"):
        assert benevole.get(f"/tournoi/{t}{ecran}").status_code == 200


@pytest.mark.parametrize("etat", ETATS)
def test_retirer_permis_dans_tout_etat(conn, benevole, etat):
    t = _amener(conn, etat)
    i = services.lister_inscriptions(conn, t)[0]["id_inscription"]
    benevole.post(f"/tournoi/{t}/inscrits/{i}/retirer")
    assert i not in [p["id_inscription"] for p in services.lister_inscriptions(conn, t)]


GESTES_INSCRIT = [("inscrits/{i}/corriger", {"pseudo": AUTRE}), ("inscrits/{i}/membres", {}),
                  ("inscrits/{i}/retirer", {}), ("participant/{i}/supprimer", {})]


@pytest.mark.parametrize("chemin, corps", GESTES_INSCRIT)
def test_inscription_d_un_autre_tournoi(conn, benevole, chemin, corps):
    t, autre = (_amener(conn, "annonce", inscrits_=0, equipes=True) for _ in "ab")
    i = services.ajouter_participant(conn, t, NOM, [MEMBRE])["id_inscription"]
    avant = services.lister_inscriptions(conn, t)
    for cible in (autre, 999):
        r = benevole.post(f"/tournoi/{cible}/{chemin.format(i=i)}", data=corps, follow_redirects=False)
        assert r.status_code == 303 and NOM not in benevole.get(r.headers["location"]).text
        assert services.lister_inscriptions(conn, t) == avant
    benevole.post(f"/tournoi/{t}/{chemin.format(i=i)}", data=corps)             # témoin
    assert services.lister_inscriptions(conn, t) != avant


@pytest.mark.parametrize("page", ["corriger", "retirer"])
def test_page_d_une_inscription_d_un_autre_tournoi(conn, benevole, page):
    t, autre = _amener(conn, "annonce", inscrits_=1), _amener(conn, "annonce", inscrits_=0)
    i = services.lister_inscriptions(conn, t)[0]["id_inscription"]
    for adresse in (f"/tournoi/{autre}/inscrits/{i}/{page}", f"/tournoi/{autre}/inscrits/99999/{page}",
                    f"/tournoi/{autre}/inscrits?fait=inscrit&i={i}"):
        r = benevole.get(adresse)
        assert r.status_code == 200 and _noms(conn, t)[0] not in r.text
    assert _noms(conn, t)[0] in benevole.get(f"/tournoi/{t}/inscrits/{i}/{page}").text


# ===========================================================================
# Listes mêlées (arbitrage 22)
# ===========================================================================
def _melee(conn, etat="annonce", mode="high_score"):
    """Équipe avec membres, équipe sans, équipe incomplète, individuel : un seul tournoi."""
    t = services.creer_tournoi(conn, "Mêlé", par_equipes=True, taille_equipe=2, date_heure=None)
    services.changer_etat(conn, t, "inscriptions")
    for nom, membres in (("Equipe-Complete", [MEMBRE, "Second-Discret"]), ("Equipe-Vide", None),
                         ("Equipe-Incomplete", ["Tiers-Discret"]), ("Seul-En-Lice", None)):
        services.ajouter_participant(conn, t, nom, membres)
    if etat != "inscriptions":
        services.changer_etat(conn, t, "annonce")
    if etat in ("lance", "termine"):
        assert services.lancer_tournoi(conn, t, mode, 2)["ok"]
    if etat == "termine":
        services.changer_etat(conn, t, "termine")
    return t


@pytest.mark.parametrize("equipes", [1, 0])
@pytest.mark.parametrize("mode", services.MODES_SCORING)
@pytest.mark.parametrize("etat", ["annonce", "inscriptions", "lance", "termine"])
def test_listes_melees_sur_tous_les_ecrans(conn, benevole, visiteur, etat, mode, equipes):
    t = _melee(conn, etat, mode)
    ids = [p["id_inscription"] for p in services.lister_inscriptions(conn, t)]
    gagnant.enregistrer(conn, t, id_inscription=ids[2])
    conn.execute("UPDATE creneaux SET par_equipes = ?", (equipes,))
    conn.commit()
    page = _page(benevole, t)
    for texte in (MEMBRE, "Second-Discret", "Tiers-Discret", "Equipe-Vide", "Seul-En-Lice"):
        assert texte in page                                  # quel que soit le format
    assert ("Équipe incomplète" in page) is bool(equipes)
    assert ("Effacer les membres" in page) is not bool(equipes)
    ecrans = ["", "/gerer", "/inscrits", "/scores", "/rondes", "/arbre", "/inscription"]
    ecrans += [f"/inscrits/{i}/{p}" for i in ids for p in ("corriger", "retirer")]
    for ecran in ecrans:
        assert benevole.get(f"/tournoi/{t}{ecran}").status_code == 200
    # Les membres ne sont JAMAIS publics, ni l'inscription gérée au comptoir.
    code = services.lister_inscriptions(conn, t)[0]["code_desinscription"]
    publics = [f"/tournoi/{t}", f"/tournoi/{t}/inscription", f"/tournoi/{t}/agenda.ics", "/tournois",
               "/palmares", "/", "/programme", "/grille", "/live", "/live/data",
               f"/tournoi/desinscription?code={code}"]
    pages = [visiteur.get(a) for a in publics]
    pages.append(visiteur.post("/tournoi/desinscription", data={"code": code}))
    for r in pages:
        assert r.status_code in (200, 404)
        for m in (MEMBRE, "Second-Discret", "Tiers-Discret"):
            assert m not in r.text
    for ecran in ("", "/scores", "/rondes", "/arbre", "/gerer"):
        assert MEMBRE not in benevole.get(f"/tournoi/{t}{ecran}").text


def test_effacer_les_membres_d_un_individuel_en_un_tap(conn, benevole):
    t = _melee(conn)
    conn.execute("UPDATE creneaux SET par_equipes = 0")
    conn.commit()
    i = services.lister_inscriptions(conn, t)[0]["id_inscription"]
    page = benevole.get(f"/tournoi/{t}/inscrits").text
    action = next(f[0] for f in _formulaires(page) if f[0].endswith(f"/{i}/membres"))
    r = benevole.post(action, follow_redirects=False)
    assert r.headers["location"].endswith(f"fait=membres&i={i}")
    lignes = services.lister_inscriptions(conn, t)
    assert lignes[0]["pseudo"] == "Equipe-Complete" and lignes[0]["membres"] is None
    assert lignes[2]["membres_liste"] == ["Tiers-Discret"]                      # les autres, non
    assert MEMBRE.encode() not in _octets(conn)
    assert benevole.post(action, follow_redirects=False).headers["location"].endswith(f"fait=rien&i={i}")


@pytest.mark.parametrize("membres", ["pas du json", "{}", "[1, null]", "[]"])
def test_membres_illisibles_en_base(conn, benevole, membres):
    t = _melee(conn)
    conn.execute("UPDATE inscriptions SET membres = ?", (membres,))
    conn.commit()
    i = services.lister_inscriptions(conn, t)[0]["id_inscription"]
    for suite in ("", f"/{i}/corriger", f"/{i}/retirer"):
        assert benevole.get(f"/tournoi/{t}/inscrits{suite}").status_code == 200


# ===========================================================================
# Textes hostiles, adresses, journal, logs
# ===========================================================================
@pytest.mark.parametrize("texte", HOSTILES)
def test_textes_hostiles(conn, benevole, texte):
    t = _amener(conn, "annonce", inscrits_=0, equipes=True)
    pages = [benevole.post(f"/tournoi/{t}/inscrits", data={"pseudo": texte, "membre_1": texte})]
    i = services.lister_inscriptions(conn, t)[0]["id_inscription"]
    pages += [benevole.get(f"/tournoi/{t}/inscrits"), benevole.get(f"/tournoi/{t}/inscrits/{i}/corriger"),
              benevole.get(f"/tournoi/{t}/inscrits/{i}/retirer"),
              benevole.post(f"/tournoi/{t}/inscrits", data={"pseudo": texte, "membre_1": texte})]
    for r in pages:
        assert r.status_code in (200, 409) and texte in html.unescape(r.text)
        assert "<script>alert" not in r.text and "<img src=x" not in r.text
        assert r.text.count("<script") == 1 and " onerror" not in re.sub(r"&[^;]+;", "", r.text).split("<main")[0]
    assert _tap(benevole, pages[-1].text, "Inscrire quand même").status_code == 303
    assert _noms(conn, t) == [texte, texte]


def test_controle_et_sens_de_lecture_retires(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=0)
    _poste(benevole, t, " A‮b\x00c\n d⁩ ")
    assert _noms(conn, t) == ["Ab c d"]


ENVOIS = [("", {"pseudo": NOM, "membre_1": MEMBRE}), ("", {"pseudo": NOM, "membre_1": MEMBRE}),
          ("", {"pseudo": NOM * 3}), ("", {"pseudo": ""}),
          ("", {"pseudo": NOM, "homonymes": "1", "membre_1": MEMBRE}),
          ("/{i}/corriger", {"pseudo": AUTRE, "avec_membres": "1", "membre_1": MEMBRE}),
          ("/{i}/corriger", {"pseudo": AUTRE * 4}), ("/{i}/corriger", {"pseudo": ""}),
          ("/{i}/membres", {}), ("/{i}/retirer", {}), ("/{i}/retirer", {}), ("/{i}/corriger", {"pseudo": NOM})]


@pytest.mark.parametrize("etat", ["annonce", "termine", "annule", "lance"])
def test_aucun_nom_dans_les_adresses_le_journal_ni_les_logs(conn, benevole, carnet, etat):
    """Le vrai journal sur disque, TOUS les loggers au niveau DEBUG, et chaque adresse suivie."""
    from app.main import app
    t = _amener(conn, etat, equipes=True, inscrits_=2)
    i = services.ajouter_participant(conn, t, AUTRE, [MEMBRE]) if etat not in ("annule",) else \
        {"id_inscription": services.lister_inscriptions(conn, t)[0]["id_inscription"]}
    flux = io.StringIO()
    poignee = logging.StreamHandler(flux)
    racine = logging.getLogger()
    niveau = racine.level
    racine.addHandler(poignee)
    racine.setLevel(logging.DEBUG)
    adresses = []
    benevole.event_hooks["request"] = [lambda r: adresses.append(str(r.url))]
    try:
        for chemin, corps in ENVOIS:
            r = benevole.post(f"/tournoi/{t}/inscrits{chemin.format(**{'i': i['id_inscription']})}",
                              data=corps, follow_redirects=False)
            adresses.append(r.headers.get("location", ""))
            if "location" in r.headers:
                benevole.get(r.headers["location"])
    finally:
        racine.removeHandler(poignee)
        racine.setLevel(niveau)
    for h in logging.getLogger("ludotex.journal").handlers:
        h.flush()
    traces = " ".join(adresses) + flux.getvalue() + carnet.read_text(encoding="utf-8")
    assert "participant_ajoute" in traces                               # témoin : le journal est lu
    for nom in (NOM, AUTRE, MEMBRE, NOM[:12], AUTRE[:12]):
        assert nom not in traces
    assert app is not None


def test_journal_reussite_ou_echec(conn, benevole, carnet):
    def lignes():
        return [(d["action"], d["ok"], d.get("detail")) for d in map(
            json.loads, carnet.read_text(encoding="utf-8").splitlines())
            if d["action"].startswith("participant")]
    t = _amener(conn, "annonce", inscrits_=0)
    conn.execute("UPDATE creneaux SET joueurs_max = 1")
    conn.commit()
    _poste(benevole, t, "")
    _poste(benevole, t, "x" * 41)
    j = _jeton(_page(benevole, t))
    _poste(benevole, t, jeton=j)
    _poste(benevole, t, jeton=j)                                        # rejeu : pas une seconde ligne
    _poste(benevole, t, AUTRE)
    i = services.lister_inscriptions(conn, t)[0]["id_inscription"]
    base = f"/tournoi/{t}/inscrits/{i}"
    for chemin, corps in (("/corriger", {"pseudo": ""}), ("/corriger", {"pseudo": AUTRE}),
                          ("/corriger", {"pseudo": AUTRE}), ("/membres", {}), ("/retirer", {}),
                          ("/retirer", {}), ("/corriger", {"pseudo": NOM})):
        benevole.post(base + chemin, data=corps)
    assert lignes() == [
        ("participant_ajoute", False, "vide"), ("participant_ajoute", False, "long"),
        ("participant_ajoute", True, None), ("participant_ajoute", False, "complet"),
        ("participant_corrige", False, "vide"), ("participant_corrige", True, None),
        ("participant_corrige", False, "inconnue"),
        ("participant_supprime", True, None), ("participant_supprime", False, "inconnue"),
        ("participant_corrige", False, "inconnue")]
    assert "participant_corrige" in journal.ACTIONS
    services.ajouter_participant(conn, t, NOM)
    i = services.lister_inscriptions(conn, t)[0]["id_inscription"]
    conn.execute("UPDATE inscriptions SET membres = '[\"A\"]'")
    conn.commit()
    benevole.post(f"/tournoi/{t}/inscrits/{i}/membres")
    toutes = [json.loads(l) for l in carnet.read_text(encoding="utf-8").splitlines()]
    assert {d["objet"] for d in toutes if d["action"].startswith("participant")} == {"Carcassonne"}
    assert lignes()[-1] == ("participant_corrige", True, None)


def test_retablir_et_inscrire_se_journalise(conn, benevole, carnet):
    t = _amener(conn, "annule")
    _poste(benevole, t, retablir="1")
    texte = carnet.read_text(encoding="utf-8")
    assert "tournoi_etat_change" in texte and "Carcassonne → annonce" in texte


def test_les_codes_de_refus_ne_portent_aucune_saisie():
    assert not any("{" in texte for texte in inscrits.REFUS.values())


@pytest.mark.parametrize("suite", ["?fait=<script>", "?fait=inscrit&i=abc", "?fait=inscrit&i=-1",
                                   "?fait=inscrit&i=99999999999999999999999", "?fait=inscrit&i=²",
                                   "?fait=corrige", "?i=1"])
def test_adresse_retouchee(conn, benevole, suite):
    t = _amener(conn, "annonce")
    r = benevole.get(f"/tournoi/{t}/inscrits{suite}")
    assert r.status_code == 200 and 'id="inscrit-fait"' not in r.text and "&lt;script" not in r.text


# ===========================================================================
# Accès, module, identifiants
# ===========================================================================
PAGES = ["inscrits", "inscrits/{i}/corriger", "inscrits/{i}/retirer"]
POSTS = [("inscrits", {"pseudo": NOM}), ("participant", {"pseudo": NOM}), *GESTES_INSCRIT]


@pytest.mark.parametrize("adresse, corps", [(p, None) for p in PAGES] + POSTS)
def test_visiteur_et_module_ferme(conn, visiteur, benevole, adresse, corps):
    t = _amener(conn, "inscriptions", equipes=True, inscrits_=0)
    i = services.ajouter_participant(conn, t, AUTRE, [MEMBRE])["id_inscription"]
    url = f"/tournoi/{t}/{adresse.format(i=i)}"

    def essai(c):
        return c.get(url) if corps is None else c.post(url, data=corps, follow_redirects=False)
    avant = services.lister_inscriptions(conn, t)
    r = essai(visiteur)
    assert r.status_code == 403 and AUTRE not in r.text
    _regler("tournois", "desactive")
    r = essai(benevole)
    assert r.status_code == 404 and AUTRE not in r.text
    assert services.lister_inscriptions(conn, t) == avant
    for etat in ("benevoles", "discret"):                               # témoin : l'écran répond
        _regler("tournois", etat)
        assert benevole.get(f"/tournoi/{t}/inscrits").status_code == 200
    assert essai(benevole).status_code in (200, 303)


def test_inscription_publique_inchangee(conn, visiteur):
    """Ni question, ni jeton : le visiteur s'inscrit comme avant, homonyme compris."""
    t = _amener(conn, "inscriptions", inscrits_=0)
    for _ in range(2):
        assert visiteur.post(f"/tournoi/{t}/inscription", data={"pseudo": NOM}).status_code == 200
    assert _noms(conn, t) == [NOM, NOM]
    assert conn.execute("SELECT COUNT(*) FROM inscriptions WHERE jeton_envoi IS NULL").fetchone()[0] == 2


def test_tournoi_inconnu_ou_animation(conn, benevole):
    from app.tournoi import programme
    e = programme.creer_element(conn, "Animation")
    for cible in (e, 99999):
        assert benevole.get(f"/tournoi/{cible}/inscrits").status_code == 404
        assert _poste(benevole, cible).status_code == 404
    assert conn.execute("SELECT COUNT(*) FROM inscriptions").fetchone()[0] == 0


def test_anciens_post_toujours_acceptes(conn, benevole):
    t = _amener(conn, "annonce", inscrits_=0, equipes=True)
    r = benevole.post(f"/tournoi/{t}/participant", data={"pseudo": NOM, "membre_1": MEMBRE},
                      follow_redirects=False)
    p = services.lister_inscriptions(conn, t)[0]
    assert r.headers["location"] == f"/tournoi/{t}/inscrits?fait=inscrit&i={p['id_inscription']}"
    assert p["membres_liste"] == [MEMBRE]
    benevole.post(f"/tournoi/{t}/participant/{p['id_inscription']}/supprimer")
    assert _noms(conn, t) == []


# ===========================================================================
# Base, robustesse
# ===========================================================================
def test_base_deja_aux_creneaux_recoit_la_colonne(conn):
    t = _amener(conn, "annonce")
    avant = _noms(conn, t)
    conn.execute("ALTER TABLE inscriptions DROP COLUMN jeton_envoi")
    tdb.init_db(conn)
    tdb.init_db(conn)
    assert _noms(conn, t) == avant and inscrits.inscrire(conn, t, NOM)["ok"]


@pytest.mark.parametrize("n", [30, 200])
def test_requetes_et_poids_bornes(conn, benevole, monkeypatch, n):
    t = _amener(conn, "annonce", inscrits_=0)
    requetes = []
    import app.tournoi.routes_inscrits as ri

    def espionne():
        c = _connexion()
        c.set_trace_callback(requetes.append)
        return c
    monkeypatch.setattr(ri, "get_connection", espionne)
    benevole.get(f"/tournoi/{t}/inscrits")
    a_vide = len(requetes)
    for k in range(n):
        assert _poste(benevole, t, f"Joueuse numero {k}").status_code == 303
    requetes.clear()
    r = benevole.get(f"/tournoi/{t}/inscrits")
    assert len(requetes) == a_vide <= 8                                 # rien par inscrit
    assert len(r.content) < 12_000 + 700 * n
    assert r.text.index('id="inscrit-pseudo"') < r.text.index("inscrits-liste")
    requetes.clear()
    _poste(benevole, t, "Encore une")
    assert len(requetes) <= 14


def test_creneaux_exporte_le_vidage(conn):
    assert creneaux.vider_le_journal_d_ecriture is inscrits.vider_le_journal_d_ecriture
