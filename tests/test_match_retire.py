"""
Retirer un joueur d'un tournoi lancé ne change pas un match joué.

Une place vidée (retrait, désinscription par code) n'est pas un exempt : un résultat saisi
reste ; un match pas encore joué est gagné par forfait, pour que la ronde ne se bloque pas.
"""

from __future__ import annotations

import pytest

from app.tournoi import gagnant, services
from tests.test_import_programme import _regler, anonyme, client, conn  # noqa: F401
from tests.test_tournoi_annule import _tournoi, benevole, visiteur  # noqa: F401

MODES = ["ronde_suisse", "round_robin", "elimination"]


def _retirer(conn, via, i):
    if via == "retrait":
        assert services.supprimer_participant(conn, i)
    else:
        (code,) = conn.execute("SELECT code_desinscription FROM inscriptions "
                               "WHERE id_inscription = ?", (i,)).fetchone()
        assert services.desinscrire(conn, code)["ok"]


def _match(conn, t, ronde=1, rang=0):
    return [m for m in services.rencontres_de_ronde(conn, t, ronde)
            if m["participant_a"] and m["participant_b"]][rang]


def _jouer(conn, t, m, res, ronde=1):
    services.enregistrer_resultats_suisse(conn, t, ronde, {m["id_rencontre"]: res})


def _rang(conn, t, m):
    """Le match `m`, relu."""
    return next(x for x in services.rencontres_de_ronde(conn, t, 1)
                if x["id_rencontre"] == m["id_rencontre"])


# place retirée, résultat saisi -> points de celui qui reste
POINTS = [(place, res, 0.5 if res == "nul" else float(res is None or res != place))
          for place in "ab" for res in ("a", "b", "nul", None)]


@pytest.mark.parametrize("via", ["retrait", "code"])
@pytest.mark.parametrize("mode", ["ronde_suisse", "round_robin"])
@pytest.mark.parametrize("place,res,points", POINTS)
def test_points_de_celui_qui_reste(conn, via, mode, place, res, points):
    t = _tournoi(conn, "lance", inscrits=4, mode=mode)
    m = _match(conn, t)
    _jouer(conn, t, m, res)
    reste = m["participant_b" if place == "a" else "participant_a"]
    avant = services.points_suisse(conn, t)[reste]
    _retirer(conn, via, m[f"participant_{place}"])
    apres = services.points_suisse(conn, t)
    assert apres[reste] == points
    if res is not None:
        assert apres[reste] == avant


@pytest.mark.parametrize("place,res", [(p, r) for p in "ab" for r in ("a", "b", None)])
def test_elimination_qui_passe_au_tour_suivant(conn, place, res):
    t = _tournoi(conn, "lance", inscrits=4, mode="elimination")
    m = _match(conn, t)
    _jouer(conn, t, m, res)
    reste = m["participant_b" if place == "a" else "participant_a"]
    _retirer(conn, "retrait", m[f"participant_{place}"])
    passe = services._gagnants_du_tour(conn, t, 1)[0]
    assert passe == (reste if res is None or res != place else None)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("place", ["a", "b"])
def test_un_match_pas_joue_ne_bloque_pas_la_ronde(conn, mode, place):
    t = _tournoi(conn, "lance", inscrits=4, mode=mode)
    m, autre = _match(conn, t), _match(conn, t, rang=1)
    _jouer(conn, t, autre, "a")
    assert not services.ronde_complete(conn, t, 1)          # témoin
    _retirer(conn, "retrait", m[f"participant_{place}"])
    assert services.ronde_complete(conn, t, 1)


@pytest.mark.parametrize("mode", MODES)
def test_les_deux_joueurs_retires(conn, mode):
    t = _tournoi(conn, "lance", inscrits=4, mode=mode)
    m, autre = _match(conn, t), _match(conn, t, rang=1)
    _jouer(conn, t, autre, "a")
    for c in "ab":
        _retirer(conn, "retrait", m[f"participant_{c}"])
    assert services.ronde_complete(conn, t, 1)
    if mode == "elimination":
        assert services._gagnants_du_tour(conn, t, 1)[0] is None
    else:
        assert set(services.points_suisse(conn, t)) == {autre["participant_a"],
                                                        autre["participant_b"]}


def test_elimination_jusqu_au_bout_sans_le_vainqueur_retire(conn):
    """Le vainqueur d'une demi-finale s'en va : le perdant n'y revient pas, l'autre gagne."""
    t = _tournoi(conn, "lance", inscrits=4, mode="elimination")
    m, autre = _match(conn, t), _match(conn, t, rang=1)
    _jouer(conn, t, m, "b")
    _jouer(conn, t, autre, "a")
    _retirer(conn, "retrait", m["participant_b"])
    assert services.generer_tour_suivant(conn, t)["ok"]
    assert services.vainqueur(conn, t) == autre["pseudo_a"]
    assert gagnant.premiers(conn, services.get_tournoi(conn, t)) == [autre["participant_a"]]


@pytest.mark.parametrize("perdant", ["a", "b"])
def test_finale_jouee_puis_vainqueur_retire(conn, perdant):
    t = _tournoi(conn, "lance", inscrits=2, mode="elimination")
    m = _match(conn, t)
    gagne = "b" if perdant == "a" else "a"
    _jouer(conn, t, m, gagne)
    _retirer(conn, "retrait", m[f"participant_{gagne}"])
    assert services.vainqueur(conn, t) is None
    assert gagnant.premiers(conn, services.get_tournoi(conn, t)) == []


def test_un_vrai_exempt_compte_toujours(conn):
    t = _tournoi(conn, "lance", inscrits=3, mode="ronde_suisse")
    (bye,) = [m for m in services.rencontres_de_ronde(conn, t, 1) if m["bye"]]
    assert services.points_suisse(conn, t)[bye["participant_a"]] == 1
    assert services._ont_eu_un_bye(conn, t) == {bye["participant_a"]}


@pytest.mark.parametrize("place,res,exempte", [
    ("b", "b", False), ("b", "nul", False), ("b", None, True), ("a", None, True),
    ("a", "a", False), ("a", "nul", False)])
def test_un_match_joue_n_est_pas_un_exempt(conn, place, res, exempte):
    """Qui a vraiment joué garde son droit à un exempt ; un forfait en tient lieu."""
    t = _tournoi(conn, "lance", inscrits=4, mode="ronde_suisse")
    m = _match(conn, t)
    _jouer(conn, t, m, res)
    reste = m["participant_b" if place == "a" else "participant_a"]
    _retirer(conn, "retrait", m[f"participant_{place}"])
    assert (reste in services._ont_eu_un_bye(conn, t)) is exempte


@pytest.mark.parametrize("bo3", [False, True])
@pytest.mark.parametrize("place", ["a", "b"])
def test_un_formulaire_perime_ne_change_rien(conn, bo3, place):
    """La page de saisie ouverte avant le retrait, envoyée après."""
    t = _tournoi(conn, "lance", inscrits=4, mode="ronde_suisse")
    m = _match(conn, t)
    _jouer(conn, t, m, place)                        # le futur retiré a gagné
    reste = m["participant_b" if place == "a" else "participant_a"]
    _retirer(conn, "retrait", m[f"participant_{place}"])
    if bo3:
        services.enregistrer_manches(conn, t, 1, {m["id_rencontre"]: (None, None)}, True)
    else:
        _jouer(conn, t, m, None)
    assert services.points_suisse(conn, t)[reste] == 0


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("place,res,texte", [
    ("b", "b", "{} a perdu"), ("a", "a", "{} a perdu"),
    ("b", None, "{} gagne par forfait"), ("a", None, "{} gagne par forfait"),
    ("a", "b", "victoire de {}")])
def test_les_ecrans_disent_la_place_vide(conn, benevole, visiteur, mode, place, res, texte):
    t = _tournoi(conn, "lance", inscrits=4, mode=mode)
    m = _match(conn, t)
    _jouer(conn, t, m, res)
    reste = m["pseudo_b" if place == "a" else "pseudo_a"]
    _retirer(conn, "retrait", m[f"participant_{place}"])
    saisie = "arbre" if mode == "elimination" else "rondes"
    for client_, url in ((benevole, f"/tournoi/{t}/{saisie}"), (visiteur, f"/tournoi/{t}")):
        page = " ".join(client_.get(url).text.split())
        assert texte.format(reste) in page, url
        assert "(retiré)" in page and " None" not in page
        assert f'name="res_{m["id_rencontre"]}"' not in page


def test_bo3_un_match_gagne_puis_adversaire_retire_n_est_pas_dit_exempt(conn):
    t = _tournoi(conn, "lance", inscrits=4, mode="ronde_suisse")
    m = _match(conn, t)
    services.enregistrer_manches(conn, t, 1, {m["id_rencontre"]: (2, 1)}, True)
    _retirer(conn, "retrait", m["participant_b"])
    assert not _rang(conn, t, m)["bye"]


def test_la_confirmation_de_retrait_dit_la_regle(conn, benevole):
    t = _tournoi(conn, "lance", inscrits=4, mode="ronde_suisse")
    m = _match(conn, t)
    page = " ".join(benevole.get(f"/tournoi/{t}/inscrits/{m['participant_a']}/retirer").text.split())
    assert "même s'il avait perdu" not in page
    assert "Un résultat déjà saisi ne change pas" in page and "par forfait" in page


@pytest.mark.parametrize("retires,res,texte", [("b", "nul", "match nul"), ("ab", "a", "sans joueur"),
                                               ("ab", None, "sans joueur")])
def test_match_nul_et_rencontre_sans_joueur(conn, benevole, visiteur, retires, res, texte):
    t = _tournoi(conn, "lance", inscrits=4, mode="ronde_suisse")
    m = _match(conn, t)
    _jouer(conn, t, m, res)
    for c in retires:
        _retirer(conn, "retrait", m[f"participant_{c}"])
    for client_, url in ((benevole, f"/tournoi/{t}/rondes"), (visiteur, f"/tournoi/{t}")):
        assert f"<em>{texte}</em>" in client_.get(url).text
