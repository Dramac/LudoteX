"""
LISIBILITÉ DES RENDEZ-VOUS ET DES FILTRES SUR TÉLÉPHONE (série agenda, lot 6).

Ce fichier vérifie :

1. les pastilles de filtre (`_liens_filtre.html`) : « Tous » en tête des
   lignes FACULTATIVES (lieu, type, « Jeux rangés à : »), choisi sans filtre,
   son URL garde les autres filtres ; jamais sur « Période : » du bureau ;
   le titre de la ligne lu devant « Tous » par les lecteurs d'écran ;
2. « Filtres actifs » absent de l'en-tête public, mais « Retirer le filtre »
   présent quand rien ne correspond ; au bureau, la recherche seule garde sa
   puce ;
3. l'abonnement APRÈS la liste, y compris quand rien n'est annoncé ou qu'un
   filtre ne laisse rien ; un seul bouton plein ;
4. la carte d'un rendez-vous : date en toutes lettres pour les lecteurs
   d'écran seulement, type et heures visibles ; adresse en lien vers la
   carte (`rendez_vous.url_carte`, encodage), aucun lien sans adresse ;
5. les contrastes promis par la feuille de style, pour le thème par défaut
   et trois couleurs limites.

Lieux FICTIFS seulement.
"""

from __future__ import annotations

import re
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest

from app import rendez_vous, services
from app.routes.rendez_vous import ACCUEIL, LIBELLE_FILTRE_LIEU, LIBELLE_FILTRE_TYPE, PERIODE_PASSES
from app.templating import LIBELLE_FILTRE_TOUS
from tests.test_admin_rendez_vous_calendrier import _main, trois_lieux  # noqa: F401 — fixture
from tests.test_catalogue_lieu import parc  # noqa: F401 — fixture
from tests.test_jeux_rendez_vous import maintenant_fixe  # noqa: F401 — fixture
from tests.test_rendez_vous import (  # noqa: F401 — fixtures partagées
    _activer_module, _client, _lieu, admin, bases, conn)
from tests.test_rendez_vous_public import (VIDE_ANNONCE, VIDE_FILTRES, _carte, _ligne, _lu,
                                           _rdv, salle)  # noqa: F401 — fixture

ABONNEMENT = "S'abonner à l'agenda"
ICS = 'href="/rendez-vous/agenda.ics"'


def _pastilles(ligne: str) -> list[tuple[str, str, bool]]:
    """(texte lu, href, choisie) de chaque pastille d'une ligne de filtre."""
    return [(" ".join(re.sub(r"<[^>]+>", "", texte).split()).replace("&#39;", "'"),
             href.replace("&amp;", "&"), bool(courant))
            for href, courant, texte in re.findall(
                r'<a class="liens-filtre-pastille" href="([^"]*)"( aria-current="true")?>(.*?)</a>',
                ligne, re.S)]


def _tous(ligne: str):
    return next((p for p in _pastilles(ligne) if p[0].endswith(LIBELLE_FILTRE_TOUS)), None)


# ---------------------------------------------------------------------------
# 1. « Tous »
# ---------------------------------------------------------------------------
def test_public_tous_en_tete_choisi_sans_filtre(conn, salle):
    _rdv(conn, salle["bar"], 1, "Soirée au bar")
    _rdv(conn, salle["media"], 2, "Atelier médiathèque", type_="intervention")
    _activer_module()
    r = _client().get("/rendez-vous")
    for ident, titre in (("rdv-filtre-lieu", LIBELLE_FILTRE_LIEU),
                         ("rdv-filtre-type", LIBELLE_FILTRE_TYPE)):
        pastilles = _pastilles(_ligne(r, ident))
        # En tête, choisie, seule choisie ; lue « Lieu : Tous » (coche décorative).
        assert pastilles[0] == (f"✓{titre} {LIBELLE_FILTRE_TOUS}", "/rendez-vous", True)
        assert [p[2] for p in pastilles[1:]] == [False] * (len(pastilles) - 1)


def test_public_tous_garde_l_autre_filtre(conn, salle):
    _rdv(conn, salle["bar"], 1, "Soirée au bar")
    _rdv(conn, salle["media"], 2, "Atelier médiathèque", type_="intervention")
    _activer_module()
    r = _client().get(f"/rendez-vous?lieu={salle['media']}&type=intervention")
    tous_lieu = _tous(_ligne(r, "rdv-filtre-lieu"))
    assert tous_lieu == (f"{LIBELLE_FILTRE_LIEU} {LIBELLE_FILTRE_TOUS}",
                         "/rendez-vous?type=intervention", False)
    tous_type = _tous(_ligne(r, "rdv-filtre-type"))
    assert tous_type[1] == f"/rendez-vous?lieu={salle['media']}" and not tous_type[2]


def test_public_un_seul_lieu_ni_ligne_ni_tous(conn, salle):
    _rdv(conn, salle["bar"], 1, "Soirée au bar")
    _activer_module()
    r = _client().get("/rendez-vous")
    assert "liens-filtre" not in r.text and LIBELLE_FILTRE_TOUS not in _lu(r).split()


def test_bureau_tous_sur_lieu_et_type_jamais_sur_la_periode(admin, conn, trois_lieux):
    r = admin.get(ACCUEIL, params={"periode": PERIODE_PASSES})
    periode = _ligne(r, "rdv-filtre-periode")
    assert [p[0] for p in _pastilles(periode)] == ["À venir", "✓Passés"]
    assert _tous(periode) is None
    a_venir = _ligne(admin.get(ACCUEIL), "rdv-filtre-periode")
    assert [p[0] for p in _pastilles(a_venir)] == ["✓À venir", "Passés"]
    assert _tous(_ligne(admin.get(ACCUEIL), "rdv-filtre-lieu")) is not None


def test_bureau_tous_garde_periode_type_et_recherche(admin, conn, trois_lieux):
    r = admin.get(ACCUEIL, params={"lieu": trois_lieux["media"], "type": "intervention",
                                   "q": "Énigmes"})
    tous = _tous(_ligne(r, "rdv-filtre-lieu"))
    assert tous is not None and not tous[2]
    assert parse_qs(urlsplit(tous[1]).query) == {"type": ["intervention"], "q": ["Énigmes"]}
    sans = admin.get(ACCUEIL)
    assert _tous(_ligne(sans, "rdv-filtre-lieu"))[2] is True


def test_catalogue_tous_garde_les_autres_filtres(parc):
    _activer_module("tous")
    c = _client()
    r = c.get("/catalogue", params={"lieu": parc["bar"], "q": "a", "dispo": "1"})
    ligne = re.search(r'<nav class="liens-filtre".*?</nav>', r.text, re.S).group(0)
    tous = _tous(ligne)
    assert tous[0] == f"Jeux rangés à : {LIBELLE_FILTRE_TOUS}" and not tous[2]
    assert parse_qs(urlsplit(tous[1]).query) == {"q": ["a"], "dispo": ["1"]}
    sans = re.search(r'<nav class="liens-filtre".*?</nav>', c.get("/catalogue").text, re.S).group(0)
    assert _tous(sans) == (f"✓Jeux rangés à : {LIBELLE_FILTRE_TOUS}", "/catalogue", True)


# ---------------------------------------------------------------------------
# 2. « Filtres actifs »
# ---------------------------------------------------------------------------
def test_public_sans_filtres_actifs_mais_retraits_quand_rien_ne_correspond(conn, salle):
    _rdv(conn, salle["bar"], 1, "Soirée au bar")
    _rdv(conn, salle["media"], 2, "Atelier médiathèque", type_="intervention")
    _activer_module()
    vide = _client().get(f"/rendez-vous?lieu={salle['bar']}&type=intervention")
    assert VIDE_FILTRES in vide.text
    assert "Filtres actifs" not in vide.text
    lu = _lu(vide)
    assert "Retirer le filtre Le Bar Fictif" in lu and "Retirer le filtre Intervention" in lu


def test_bureau_seule_la_recherche_garde_sa_puce(admin, conn, trois_lieux):
    filtre = _main(admin.get(ACCUEIL, params={"lieu": trois_lieux["media"],
                                              "periode": PERIODE_PASSES}).text)
    assert "Filtres actifs" not in filtre
    cherche = _main(admin.get(ACCUEIL, params={"lieu": trois_lieux["media"], "q": "Énigmes"}).text)
    puces = re.findall(r'<a class="chip-filtre" href="([^"]*)"', cherche)
    assert len(puces) == 1
    assert puces[0].replace("&amp;", "&") == f"{ACCUEIL}?lieu={trois_lieux['media']}"


# ---------------------------------------------------------------------------
# 3. L'abonnement en bas
# ---------------------------------------------------------------------------
def test_abonnement_apres_la_liste_et_lien_discret_en_tete(conn, salle):
    _rdv(conn, salle["bar"], 1, "Soirée au bar")
    _activer_module()
    r = _client().get("/rendez-vous")
    texte = r.text
    assert texte.count(ICS) == 1                       # un seul bouton plein
    assert texte.count('class="bouton') == 1
    assert texte.index('<ul class="rdv-liste') < texte.index(ICS)
    bas = texte[texte.index('id="abonnement"'):]
    assert ICS in bas and "L'abonnement se met à jour tout seul" in bas.replace("&#39;", "'")
    assert re.search(r'<h2 id="abonnement-titre">Recevoir nos rendez-vous dans votre agenda</h2>', bas)
    # En tête : un lien vers l'ancre, avant les filtres et la liste.
    entete = texte[texte.index('class="carte rdv-entete"'):texte.index('<ul class="rdv-liste')]
    assert 'href="#abonnement"' in entete and ICS not in entete
    assert "S&#39;abonner à l&#39;agenda" in entete or ABONNEMENT in entete


def test_abonnement_present_quand_rien_n_est_annonce_ou_rien_ne_correspond(conn, salle):
    _activer_module()
    c = _client()
    rien = c.get("/rendez-vous")
    assert VIDE_ANNONCE in rien.text.replace("&#39;", "'")
    assert rien.text.index(VIDE_ANNONCE.split("'")[0]) < rien.text.index(ICS)
    _rdv(conn, salle["bar"], 1, "Soirée au bar")
    _rdv(conn, salle["media"], 2, "Atelier médiathèque", type_="intervention")
    vide = c.get(f"/rendez-vous?lieu={salle['bar']}&type=intervention")
    assert vide.text.index(VIDE_FILTRES) < vide.text.index(ICS)


# ---------------------------------------------------------------------------
# 4. La carte d'un rendez-vous
# ---------------------------------------------------------------------------
def _visible(bloc: str) -> str:
    """Le texte À L'ŒIL : `sr-only` et attributs ôtés."""
    sans = re.sub(r'<span class="sr-only">.*?</span>', "", bloc, flags=re.S)
    return " ".join(re.sub(r"<[^>]+>", " ", sans).split())


def test_date_dite_une_fois_a_l_oeil_et_en_toutes_lettres_aux_lecteurs(conn, salle):
    _rdv(conn, salle["bar"], 1, "Soirée au bar")
    _activer_module()
    r = _client().get("/rendez-vous")
    carte = _carte(r, "Soirée au bar")
    date_txt = rendez_vous.libelle_date((rendez_vous.aujourd_hui() + timedelta(days=1)).isoformat())
    quand = re.search(r'<p class="rdv-quand">(.*?)</p>', carte, re.S).group(1)
    assert f'<span class="sr-only">{date_txt.capitalize()}, </span>' in quand
    assert date_txt.capitalize() not in _visible(quand)
    assert _visible(quand) == "Soirée 20 h – 23 h"
    # Toujours lue en entier (le pavé est masqué).
    assert date_txt.capitalize() in _lu(r)


def test_annule_reste_barre_et_dit(conn, salle):
    id_rdv = _rdv(conn, salle["bar"], 1, "Soirée annulée")
    rendez_vous.annuler(conn, id_rdv, "travaux")
    _activer_module()
    carte = _carte(_client().get("/rendez-vous"), "Soirée annulée")
    quand = re.search(r'<p class="rdv-quand">(.*?)</p>', carte, re.S).group(1)
    assert quand.strip().startswith("<s>") and quand.strip().endswith("</s>")
    assert "<strong>Annulé</strong> : travaux" in carte


@pytest.mark.parametrize("nom, adresse, requete", [
    ("Le Bar Fictif", "12 rue des Lilas, 99000 Imaginville",
     "Le+Bar+Fictif%2C+12+rue+des+Lilas%2C+99000+Imaginville"),
    ("L'Étoile & Cie", "3 place de l'Église", "L%27%C3%89toile+%26+Cie%2C+3+place+de+l%27%C3%89glise"),
    ("Salle  des\nfêtes", "  1 chemin\n du Pré ", "Salle+des+f%C3%AAtes%2C+1+chemin+du+Pr%C3%A9"),
])
def test_url_carte_encodee(nom, adresse, requete):
    assert rendez_vous.url_carte(nom, adresse) == rendez_vous.URL_CARTE + requete
    assert parse_qs(urlsplit(rendez_vous.url_carte(nom, adresse)).query)["query"] == [
        " ".join(nom.split()) + ", " + " ".join(adresse.split())]


@pytest.mark.parametrize("adresse", [None, "", "   \n "])
def test_url_carte_absente_sans_adresse(adresse):
    assert rendez_vous.url_carte("Le Bar Fictif", adresse) is None


def test_carte_adresse_en_lien_et_lieu_sans_adresse_sans_lien(conn):
    avec = _lieu(conn, "L'Étoile & Cie", adresse="3 place de l'Église, 99000 Imaginville")
    sans = _lieu(conn, "La Médiathèque Imaginaire")
    _rdv(conn, avec, 1, "Soirée étoilée")
    _rdv(conn, sans, 2, "Après-midi médiathèque")
    _activer_module()
    r = _client().get("/rendez-vous")
    carte = _carte(r, "Soirée étoilée")
    lien = re.search(r'<p class="rdv-adresse"><a class="rdv-adresse-lien" href="([^"]+)">(.*?)</a></p>',
                     carte, re.S)
    assert lien, "l'adresse est un lien"
    assert lien.group(1).replace("&amp;", "&") == rendez_vous.url_carte(
        "L'Étoile & Cie", "3 place de l'Église, 99000 Imaginville")
    assert 'target=' not in lien.group(0)            # même onglet
    assert '<span class="rdv-epingle" aria-hidden="true">' in lien.group(2)
    assert '<span class="sr-only"> (ouvrir la carte)</span>' in lien.group(2)
    assert re.search(r'<p class="rdv-ou">L(&#39;|\')Étoile &amp; Cie</p>', carte)
    autre = _carte(r, "Après-midi médiathèque")
    assert '<p class="rdv-ou">La Médiathèque Imaginaire</p>' in autre
    assert "rdv-adresse" not in autre and "google" not in autre


# ---------------------------------------------------------------------------
# 5. Contrastes promis par la feuille de style (§ 29 de ui-composants.md)
# ---------------------------------------------------------------------------
def _variable(nom: str) -> str:
    from pathlib import Path
    css = (Path(__file__).resolve().parent.parent / "app/static/css/style.css").read_text()
    return re.search(rf"--{nom}:\s*(#[0-9a-fA-F]{{6}})", css).group(1)


@pytest.mark.parametrize("couleur", [None, "#f5d000", "#111111", "#e00070"])
def test_contrastes_des_pastilles(couleur):
    blanc = "#ffffff"
    texte, bord, gris = _variable("texte"), _variable("bord-champ"), _variable("gris")
    if couleur is None:
        n = {"primaire": _variable("primaire"), "texte": "#ffffff",
             "lisible": _variable("primaire-lisible"), "survol": _variable("primaire-survol"),
             "fond_leger": _variable("primaire-fond-leger")}
    else:
        n = services.nuances_theme(couleur)
    c = services.contraste
    assert c(texte, blanc) >= 4.5                       # pastille non choisie
    assert c(texte, n["fond_leger"]) >= 4.5              # … survolée
    assert c(bord, blanc) >= 3                           # son contour
    assert c(n["texte"], n["primaire"]) >= 4.5           # pastille choisie
    assert c(n["texte"], n["survol"]) >= 4.5             # … survolée
    assert c(n["lisible"], blanc) >= 4.5                 # contour choisi, focus sur la carte
    assert c(gris, blanc) >= 4.5                         # adresse en petit
