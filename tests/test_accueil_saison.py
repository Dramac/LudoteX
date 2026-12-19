"""
L'ACCUEIL QUI SERT TOUTE L'ANNÉE (série accueil, lot 2).

Ce fichier vérifie :

1. le programme : la frise « Programme du week-end » et le bouton
   « Programme » de la carte d'accueil ne paraissent que s'il reste une
   séance publique à venir (règle du menu, `vues.seance_publique_a_venir`),
   pour le visiteur comme pour le bénévole ; un événement passé n'en montre
   plus rien ;
2. les prochains rendez-vous : `NB_RENDEZ_VOUS_ACCUEIL` au plus (importée),
   annulés compris (barrés, « Annulé »), non annoncés et passés exclus ;
   rien si le module est masqué pour ce visiteur ou si la liste est vide ;
   masqués les jours de l'événement, affichés en préparation ;
3. le coût : un GET de `/` n'écrit rien (pas même la préparation des
   rendez-vous réguliers), la base de prêt n'est pas ouverte une fois de
   plus quand le bloc est visible, la règle « à venir » n'est lue qu'une
   fois par requête ;
4. une seule carte de rendez-vous : la même sur l'accueil et sur
   `/rendez-vous` (fragment `_rdv_carte.html`), pavé de date masqué aux
   lecteurs d'écran, titres h1 > h2 > h3 ;
5. la mise en page : deux colonnes à partir de 1 024 px seulement, la page
   d'avant (540 px) en dessous, une seule colonne quand rien n'est daté.

Lieux et rendez-vous FICTIFS seulement. Les dates sont relatives à
aujourd'hui : aucune ne tombera dans le passé.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import rendez_vous, services
from app.routes.catalogue import NB_RENDEZ_VOUS_ACCUEIL
from tests.test_catalogue_lieu import JETON, benevole  # noqa: F401 — fixture
from tests.test_rendez_vous import (  # noqa: F401 — fixtures partagées
    _activer_module, _client, _lieu, bases, conn)
from tests.test_rendez_vous_public import _rdv

FRISE = "Programme du week-end"
BLOC_RDV = "Prochains rendez-vous"
VOIR_TOUS = "Voir tous les rendez-vous"
STYLE = Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "style.css"
SEUIL = "1024px"


@pytest.fixture
def visiteur(bases, monkeypatch):
    """Un visiteur sans jeton. Le jeton doit être réglé : sans lui, tout
    appareil peut écrire et serait servi en bénévole."""
    monkeypatch.setenv("PRET_TOKEN", JETON)
    return _client()


def _client_de(request, niveau):
    return request.getfixturevalue(niveau)


def _regler_evenement(conn, decalage_jours: int | None):
    """Date d'événement à aujourd'hui + `decalage_jours` (None : aucune)."""
    if decalage_jours is None:
        conn.execute("DELETE FROM parametres WHERE cle = 'evenement_date'")
        conn.commit()
        return None
    jour = rendez_vous.aujourd_hui() + timedelta(days=decalage_jours)
    services.ecrire_parametre(conn, "evenement_date", jour.isoformat())
    conn.commit()
    return jour


def _tournoi_le(jour, nom="Tournoi Fictif de Zorglub", heure_utc=13):
    """Un tournoi PUBLIC (inscriptions ouvertes) le jour donné."""
    from app.tournoi import db as tdb
    from app.tournoi import services as ts
    ct = tdb.get_connection()
    try:
        dh = datetime(jour.year, jour.month, jour.day, heure_utc, 0, tzinfo=timezone.utc)
        ident = ts.creer_tournoi(ct, nom, date_heure=dh.isoformat())
        ts.changer_etat(ct, ident, "inscriptions")
        ct.commit()
    finally:
        ct.close()
    return ident


def _outils(page: str) -> str:
    """Les boutons de la carte d'accueil (le menu porte aussi « Programme »)."""
    m = re.search(r'<nav class="accueil-outils">.*?</nav>', page, re.S)
    assert m, "carte d'accueil sans ses boutons"
    return m.group(0)


def _bloc_rdv(page: str) -> str:
    m = re.search(r'<section class="carte accueil-rdv">.*?</section>', page, re.S)
    return m.group(0) if m else ""


def _cartes(fragment: str) -> list[str]:
    return re.findall(r'<li class="rdv[ "].*?\n    </li>', fragment, re.S)


def _main(page: str) -> str:
    return re.search(r'<main class="([^"]*)"', page).group(1)


# ===========================================================================
# 1. Le programme disparaît une fois l'événement passé
# ===========================================================================
@pytest.mark.parametrize("niveau", ["visiteur", "benevole"])
def test_evenement_passe_ni_frise_ni_bouton(niveau, request, conn):
    jour = _regler_evenement(conn, -35)
    _tournoi_le(jour)
    page = _client_de(request, niveau).get("/").text
    assert FRISE not in page
    assert "Tournoi Fictif de Zorglub" not in page
    assert 'href="/grille"' not in _outils(page)


@pytest.mark.parametrize("niveau", ["visiteur", "benevole"])
def test_seance_a_venir_frise_et_bouton(niveau, request, conn):
    jour = _regler_evenement(conn, 10)
    _tournoi_le(jour)
    page = _client_de(request, niveau).get("/").text
    assert FRISE in page and "Tournoi Fictif de Zorglub" in page
    assert 'href="/grille"' in _outils(page)


@pytest.mark.parametrize("niveau", ["visiteur", "benevole"])
def test_sans_date_ni_frise_ni_bouton(niveau, request, conn):
    _regler_evenement(conn, None)
    page = _client_de(request, niveau).get("/").text
    assert FRISE not in page
    assert 'href="/grille"' not in _outils(page)


def test_bouton_tournois_inchange_evenement_passe(visiteur, conn):
    _regler_evenement(conn, -35)
    assert 'href="/tournois"' in _outils(visiteur.get("/").text)


def test_regle_a_venir_lue_une_fois(visiteur, benevole, conn, monkeypatch):  # noqa: F811
    """Visiteur : le menu l'a calculée, la route la reprend (arbitrage A) ;
    bénévole : le menu ne la lit pas, la route la pose dans sa connexion."""
    from app.tournoi import vues
    jour = _regler_evenement(conn, 10)
    _tournoi_le(jour)
    appels = []
    vraie = vues.seance_publique_a_venir
    monkeypatch.setattr(vues, "seance_publique_a_venir",
                        lambda *a, **k: appels.append(1) or vraie(*a, **k))
    for client in (visiteur, benevole):
        appels.clear()
        assert FRISE in client.get("/").text
        assert len(appels) == 1


# ===========================================================================
# 2. Les prochains rendez-vous
# ===========================================================================
def test_rdv_module_desactive_rien(visiteur, conn):
    _rdv(conn, _lieu(conn), 3, "Soirée Fictive")
    _activer_module("desactive")
    page = visiteur.get("/").text
    assert BLOC_RDV not in page and "Soirée Fictive" not in page


def test_rdv_liste_vide_rien(visiteur, conn):
    _activer_module("tous")
    _rdv(conn, _lieu(conn), -2, "Soirée Passée")
    _rdv(conn, _lieu(conn, "Lieu Caché"), 3, "Soirée Privée", public=False)
    page = visiteur.get("/").text
    assert BLOC_RDV not in page
    assert "Soirée Passée" not in page and "Soirée Privée" not in page


def test_rdv_les_prochains_seulement(visiteur, conn):
    _activer_module("tous")
    lieu = _lieu(conn)
    titres = [f"Soirée Fictive n{i}" for i in range(NB_RENDEZ_VOUS_ACCUEIL + 1)]
    for i, t in enumerate(reversed(titres)):
        _rdv(conn, lieu, 3 + 7 * (len(titres) - 1 - i), t)
    bloc = _bloc_rdv(visiteur.get("/").text)
    assert BLOC_RDV in bloc
    cartes = _cartes(bloc)
    assert len(cartes) == NB_RENDEZ_VOUS_ACCUEIL
    for t, carte in zip(titres, cartes):
        assert t in carte
    assert titres[-1] not in bloc
    assert f'<a class="lien" href="/rendez-vous">{VOIR_TOUS}</a>' in bloc


def test_rdv_annule_barre_et_dit(visiteur, conn):
    _activer_module("tous")
    ident = _rdv(conn, _lieu(conn), 3, "Soirée Annulée Fictive")
    rendez_vous.annuler(conn, ident, "Salle indisponible")
    (carte,) = _cartes(_bloc_rdv(visiteur.get("/").text))
    assert "rdv-annule" in carte
    assert "<s>Soirée Annulée Fictive</s>" in carte
    assert "<strong>Annulé</strong> : Salle indisponible" in carte


def test_rdv_masque_les_jours_de_l_evenement(visiteur, conn):
    _activer_module("tous")
    _rdv(conn, _lieu(conn), 3, "Soirée Fictive")
    for decalage, attendu in ((0, False), (-1, False), (10, True), (-2, True)):
        _regler_evenement(conn, decalage)
        assert (BLOC_RDV in visiteur.get("/").text) is attendu, decalage


def test_rdv_discret_visiteur_rien_benevole_voit(visiteur, benevole, conn):  # noqa: F811
    _activer_module("discret")
    _rdv(conn, _lieu(conn), 3, "Soirée Fictive")
    assert BLOC_RDV not in visiteur.get("/").text
    assert BLOC_RDV in benevole.get("/").text


# ===========================================================================
# 3. Le coût : rien d'écrit, pas d'ouverture de plus
# ===========================================================================
def _espionner(monkeypatch):
    compte = {"pret": 0, "ecritures": []}
    vraie = sqlite3.connect

    def espion(*a, **k):
        chemin = str(a[0] if a else k.get("database", ""))
        if chemin.endswith("test.db"):
            compte["pret"] += 1
        c = vraie(*a, **k)
        c.set_trace_callback(
            lambda s: compte["ecritures"].append(s) if s.lstrip().upper().startswith(
                ("INSERT", "UPDATE", "DELETE", "REPLACE", "CREATE", "ALTER", "DROP")) else None)
        return c
    monkeypatch.setattr(sqlite3, "connect", espion)
    return compte


def test_get_accueil_n_ecrit_rien(visiteur, conn, bases, monkeypatch):
    """Arbitrage D : l'accueil ne prépare pas les rendez-vous réguliers, même
    quand la marque d'horizon est en retard (la page publique, elle, écrirait)."""
    from tests.test_rendez_vous import _regulier
    _activer_module("tous")
    _regulier(conn, _lieu(conn), jour=rendez_vous.aujourd_hui())
    services.ecrire_parametre(conn, rendez_vous.CLE_HORIZON,
                              rendez_vous.aujourd_hui().isoformat())
    conn.commit()
    _regler_evenement(conn, 10)
    visiteur.get("/")                      # premier passage : migrations, caches
    fichier = Path(bases) / "test.db"
    avant = (fichier.stat().st_size, fichier.stat().st_mtime_ns)
    compte = _espionner(monkeypatch)
    page = visiteur.get("/").text
    assert BLOC_RDV in page
    assert compte["ecritures"] == []
    assert (fichier.stat().st_size, fichier.stat().st_mtime_ns) == avant
    assert services.lire_parametre(conn, rendez_vous.CLE_HORIZON) == \
        rendez_vous.aujourd_hui().isoformat()


@pytest.mark.parametrize("niveau", ["visiteur", "benevole"])
def test_bloc_rdv_sans_ouverture_de_plus(niveau, request, conn, monkeypatch):
    """Le bloc se lit dans la connexion que la route ouvre déjà. Module
    visible des deux côtés (le menu lit donc la même chose) : le bloc masqué
    un jour de l'événement, puis affiché la veille ; autant d'ouvertures de
    la base de prêt, une instruction de plus au plus."""
    client = _client_de(request, niveau)
    _activer_module("tous")
    _rdv(conn, _lieu(conn), 3, "Soirée Fictive")
    compte = _espionner(monkeypatch)
    mesures = {}
    for decalage, attendu in ((0, False), (1, True)):
        _regler_evenement(conn, decalage)
        client.get("/")
        compte["pret"] = 0
        page = client.get("/").text
        assert (BLOC_RDV in page) is attendu
        mesures[attendu] = compte["pret"]
    assert mesures[True] == mesures[False]


# ===========================================================================
# 4. Une seule carte de rendez-vous
# ===========================================================================
def test_meme_carte_sur_l_accueil_et_la_page_publique(visiteur, conn):
    _activer_module("tous")
    lieu = _lieu(conn, "La Médiathèque Imaginaire", adresse="3 place Fictive")
    _rdv(conn, lieu, 3, "Soirée Fictive")
    ident = _rdv(conn, lieu, 10, "Soirée Annulée Fictive")
    rendez_vous.annuler(conn, ident, "Pluie")
    accueil = _cartes(_bloc_rdv(visiteur.get("/").text))
    page = _cartes(visiteur.get("/rendez-vous").text)
    assert len(accueil) == 2 and accueil == page


def test_le_fragment_ne_produit_que_la_carte(visiteur, conn):
    """Entre l'ouverture de la liste et la première carte, des blancs
    seulement, sur les deux pages : le commentaire de tête du fragment ne
    fuit pas dans le HTML (il l'a fait, pendant le lot)."""
    _activer_module("tous")
    _rdv(conn, _lieu(conn), 3, "Soirée Fictive")
    for url, ouverture in (("/", '<ul class="rdv-liste rdv-grille accueil-rdv-liste">'),
                           ("/rendez-vous", '<ul class="rdv-liste rdv-grille">')):
        page = visiteur.get(url).text
        entre = page.split(ouverture, 1)[1].split("<li", 1)[0]
        assert entre.strip() == "", (url, entre)


def test_carte_accessible(visiteur, conn):
    _activer_module("tous")
    _rdv(conn, _lieu(conn), 3, "Soirée Fictive")
    page = visiteur.get("/").text
    (carte,) = _cartes(_bloc_rdv(page))
    assert '<div class="rdv-pave" aria-hidden="true">' in carte
    date_txt = rendez_vous.libelle_date((rendez_vous.aujourd_hui() + timedelta(days=3)).isoformat())
    assert f'<span class="sr-only">{date_txt.capitalize()}, </span>' in carte
    titres = re.findall(r"<(h[1-3])[^>]*>\s*(.*?)\s*</\1>", page.split('id="contenu"')[1], re.S)
    assert [n for n, _ in titres].count("h1") == 1
    assert any(n == "h2" and BLOC_RDV in t for n, t in titres)
    assert '<h3 class="rdv-titre">' in carte


# ===========================================================================
# 5. Mise en page
# ===========================================================================
def test_une_colonne_quand_rien_n_est_date(visiteur, conn):
    _regler_evenement(conn, None)
    classes = _main(visiteur.get("/").text).split()
    assert "page-accueil" in classes and "contenu-large" not in classes


def test_deux_colonnes_quand_un_bloc_est_date(visiteur, conn):
    _activer_module("tous")
    _rdv(conn, _lieu(conn), 3, "Soirée Fictive")
    page = visiteur.get("/").text
    assert {"page-accueil", "contenu-large"} <= set(_main(page).split())
    # Ordre du DOM = ordre de lecture : la carte d'accueil d'abord.
    assert page.index('class="carte accueil"') < page.index(BLOC_RDV)


def _blocs_media(css: str, entete: str) -> list[str]:
    """Le contenu de chaque `@media <entete> { … }` (accolades équilibrées)."""
    blocs, i = [], 0
    while (i := css.find(entete, i)) != -1:
        j = css.index("{", i) + 1
        prof, k = 1, j
        while prof:
            prof += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        blocs.append(css[j:k - 1])
        i = k
    return blocs


def test_seuil_de_la_grille_1024():
    css = STYLE.read_text(encoding="utf-8")
    dans = _blocs_media(css, f"@media (min-width: {SEUIL})")
    assert any(".accueil-grille" in b and "display: grid" in b for b in dans)
    # La grille ne vit nulle part ailleurs.
    hors = css
    for b in dans:
        hors = hors.replace(b, "")
    assert ".accueil-grille" not in hors
    # Sous le seuil : la largeur de .contenu, recopiée (test d'égalité).
    sous = _blocs_media(css, f"@media not all and (min-width: {SEUIL})")
    contenu = re.search(r"\n\.contenu \{[^}]*max-width: (\d+px)", css).group(1)
    assert any(f".page-accueil.contenu-large {{ max-width: {contenu}; }}" in b for b in sous)
    assert all("order:" not in b for b in dans if ".accueil" in b)
