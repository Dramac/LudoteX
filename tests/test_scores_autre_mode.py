"""
Un envoi de scores, de ronde ou d'arbre vers un tournoi d'un AUTRE mode (ou pas
encore lancé) est refusé sans rien écrire, avec un message : jamais une erreur
brute, ni un « enregistré » mensonger.
"""

import pytest

from app.tournoi import db as tdb
from app.tournoi import services
from tests.test_tournoi import client  # noqa: F401  (fixture)

ENVOIS = {
    "scores": ("high_score",),
    "rondes/1/resultats": ("ronde_suisse", "round_robin"),
    "rondes/suivante": ("ronde_suisse", "round_robin"),
    "arbre/1/resultats": ("elimination",),
    "arbre/suivant": ("elimination",),
}
MAUVAIS = [(e, m) for e, bons in ENVOIS.items() for m in (None, *services.MODES_SCORING)
           if m not in bons]


def _tournoi(conn, mode, bo3=False):
    i = services.creer_tournoi(conn, "T")
    for n in range(4):
        services.ajouter_participant(conn, i, f"P{n}")
    services.changer_etat(conn, i, "inscriptions")
    if mode:
        assert services.lancer_tournoi(conn, i, mode, 2, bo3=bo3)["ok"]
    return i


def _base(conn):
    return [[tuple(l) for l in conn.execute(f"SELECT * FROM {t} ORDER BY 1")]
            for t in ("creneaux", "inscriptions", "rencontres")]


def _saisie(conn, i):
    """Les vrais champs des trois écrans, pour toutes les rencontres du tournoi."""
    champs = {f"score_{p['id_inscription']}": "99" for p in services.lister_inscriptions(conn, i)}
    for (r,) in conn.execute("SELECT id_rencontre FROM rencontres WHERE id_creneau = ?", (i,)):
        champs |= {f"res_{r}": "b", f"ma_{r}": "0", f"mb_{r}": "2"}
    return champs


@pytest.fixture
def conn(client):  # noqa: F811
    c = tdb.get_connection()
    yield c
    c.close()


@pytest.mark.parametrize("bo3", [False, True])
@pytest.mark.parametrize("envoi, mode", MAUVAIS)
def test_envoi_d_un_autre_mode_refuse_sans_rien_ecrire(client, conn, envoi, mode, bo3):  # noqa: F811
    i = _tournoi(conn, mode, bo3)
    avant = _base(conn)
    r = client.post(f"/tournoi/{i}/{envoi}", data=_saisie(conn, i), follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == f"/tournoi/{i}/gerer?refus=autre_mode"
    assert services.MESSAGES_REFUS_LANCEMENT["autre_mode"] in client.get(r.headers["location"]).text
    assert _base(conn) == avant


@pytest.mark.parametrize("envoi, mode", [(e, m) for e, ms in ENVOIS.items() for m in ms
                                         if not (m == "round_robin" and e.endswith("suivante"))])
def test_temoin_le_bon_mode_ecrit(client, conn, envoi, mode):  # noqa: F811
    """Sans ce témoin, un champ mal nommé ferait passer le test des refus."""
    i = _tournoi(conn, mode)
    if envoi.endswith(("suivante", "suivant")):
        prefixe = "rondes" if "rondes" in envoi else "arbre"
        client.post(f"/tournoi/{i}/{prefixe}/1/resultats", data=_saisie(conn, i))
    avant = _base(conn)
    assert client.post(f"/tournoi/{i}/{envoi}", data=_saisie(conn, i)).status_code == 200
    assert _base(conn) != avant


@pytest.mark.parametrize("envoi, mode", [(e, m) for e, m in MAUVAIS if m])
@pytest.mark.parametrize("retablir", [{}, {"retablir": "1"}])
def test_annule_et_autre_mode_rien_ne_bouge(client, conn, envoi, mode, retablir):  # noqa: F811
    """« Rétablir et enregistrer » ne rétablit pas quand il n'y a rien à enregistrer ici."""
    i = _tournoi(conn, mode)
    services.annuler_tournoi(conn, i)
    avant = _base(conn)
    r = client.post(f"/tournoi/{i}/{envoi}", data=_saisie(conn, i) | retablir,
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("refus=annule")
    assert _base(conn) == avant


@pytest.mark.parametrize("mode", services.MODES_SCORING)
@pytest.mark.parametrize("bo3", [False, True])
def test_annule_le_bon_envoi_n_ecrit_rien(client, conn, mode, bo3):  # noqa: F811
    """Avec les vrais noms de champs (ce qu'un essai du 2026-11-30 n'exerçait pas)."""
    i = _tournoi(conn, mode, bo3)
    services.annuler_tournoi(conn, i)
    avant = _base(conn)
    for envoi, modes in ENVOIS.items():
        if mode in modes:
            assert client.post(f"/tournoi/{i}/{envoi}", data=_saisie(conn, i),
                               follow_redirects=False).status_code in (303, 409)
    client.post(f"/tournoi/{i}/lancer", data={"mode_scoring": mode, "nb_rondes": "2"})
    assert _base(conn) == avant
