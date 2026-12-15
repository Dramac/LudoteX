"""
LE FILTRE « LIEU » DU CATALOGUE (série agenda, lot 1).

Ce fichier vérifie :

1. le service : `lister_catalogue(id_emplacement=…)` ne compte que les boîtes
   rangées à cet emplacement LOCAL (condition dans la jointure) — un titre
   dont une boîte est ici et une autre ailleurs compte « 1 / 1 », son lien
   mène à la boîte d'ici ; une boîte retirée ne compte pas ; le contexte de
   rangement actif ne change rien ;
2. la page, module « Nos rendez-vous » à « tous » : ligne de liens, lieux
   actifs reliés seulement, filtre appliqué, puce au nom du LIEU, lien de
   retrait qui garde les autres filtres, combinaisons, message de liste vide ;
3. module désactivé (défaut), « bénévoles », « discret » : le filtre
   n'existe que pour qui voit le module ;
4. paramètres ignorés sans erreur ni puce (`abc`, inconnu, archivé, sans
   emplacement) ;
5. le nom de l'EMPLACEMENT n'atteint jamais la page d'un visiteur ;
6. l'adresse `url_catalogue_lieu` : aller retour adresse → page filtrée ;
7. la bascule en liste déroulante au-delà de `SEUIL_LIENS_LIEUX`.

Lieux et emplacements FICTIFS seulement.
"""

from __future__ import annotations

import html
import re

import pytest

from app import rendez_vous, services
from app.routes.catalogue import SEUIL_LIENS_LIEUX, url_catalogue_lieu
from app.templating import LIBELLE_FILTRE_TOUS
from tests.test_rendez_vous import (  # noqa: F401 — fixtures partagées
    _activer_module, _client, _lieu, bases, conn)

JETON = "jeton-benevole-de-test-assez-long-pour-passer-1234"
# Nom d'emplacement DISTINCTIF, cherché tel quel dans le HTML.
EMPLACEMENT_SECRET = "Armoire Zygomarque"
LIBELLE = "Jeux rangés à :"
MESSAGE_VIDE_LIEU = "Aucun jeu n'est rangé à ce lieu pour l'instant."


def _lu(reponse) -> str:
    """Le texte de la page, balises ôtées : ce qu'un lecteur d'écran lit."""
    return html.unescape(" ".join(re.sub(r"<[^>]+>", "", reponse.text).split()))


def _jeu(conn, nom, id_emplacement=None, categorie=None) -> str:
    champs = {"type_jeu": "Jeu"}
    if categorie:
        champs["categorie"] = categorie
    ident = services.creer_jeu(conn, nom, **champs)["id_exemplaire"]
    if id_emplacement:
        services.affecter_emplacement(conn, ident, "local", id_emplacement)
    return ident


def _boite(conn, ident_modele, id_emplacement=None) -> str:
    """Une boîte de plus du même titre, rangée ou non."""
    ref = services.info_exemplaire(conn, ident_modele)["reference_titre"]
    ident = services.ajouter_exemplaire(conn, ref)
    if id_emplacement:
        services.affecter_emplacement(conn, ident, "local", id_emplacement)
    return ident


@pytest.fixture
def parc(conn):
    """
    « Le Bar Fictif » relié à l'armoire (Catan, Azul, une boîte de Dixit,
    Pandémie retirée) ; « La Médiathèque Imaginaire » reliée à une étagère
    (Dixit, seconde boîte) ; « Le Lieu Sans Armoire » sans emplacement ;
    « Le Lieu Fermé » archivé, relié à l'armoire. Carcassonne n'est nulle part.
    """
    armoire = services.creer_emplacement_rangement(conn, EMPLACEMENT_SECRET)
    etagere = services.creer_emplacement_rangement(conn, "Étagère Quarkine")
    bar = _lieu(conn, "Le Bar Fictif", id_emplacement=str(armoire))
    media = _lieu(conn, "La Médiathèque Imaginaire", id_emplacement=str(etagere))
    sans = _lieu(conn, "Le Lieu Sans Armoire")
    ferme = _lieu(conn, "Le Lieu Fermé", id_emplacement=str(armoire))
    rendez_vous.changer_actif_lieu(conn, ferme, False)
    catan = _jeu(conn, "Catan", armoire, categorie="Stratégie")
    azul = _jeu(conn, "Azul", armoire)
    dixit_ailleurs = _jeu(conn, "Dixit", etagere)
    dixit_ici = _boite(conn, dixit_ailleurs, armoire)
    pandemie = _jeu(conn, "Pandémie", armoire)
    services.retirer_exemplaire(conn, pandemie)
    carcassonne = _jeu(conn, "Carcassonne")
    return {"armoire": armoire, "etagere": etagere, "bar": bar, "media": media,
            "sans": sans, "ferme": ferme, "catan": catan, "azul": azul,
            "dixit_ailleurs": dixit_ailleurs, "dixit_ici": dixit_ici,
            "pandemie": pandemie, "carcassonne": carcassonne}


@pytest.fixture
def benevole(bases, monkeypatch):
    monkeypatch.setenv("PRET_TOKEN", JETON)
    c = _client()
    c.cookies.set("jeton_pret", JETON)
    return c


def _noms(reponse) -> list[str]:
    return re.findall(r'<span class="jeu-nom">([^<]+)</span>', reponse.text)


def _ligne_lieux(reponse) -> str:
    m = re.search(r'<nav class="liens-filtre".*?</nav>', reponse.text, re.S)
    return m.group(0) if m else ""


def _choisies(ligne: str) -> list[str]:
    """Le texte (balises ôtées) des pastilles choisies (`aria-current`)."""
    return [" ".join(re.sub(r"<[^>]+>", "", t).split())
            for t in re.findall(r'<a[^>]*aria-current="true"[^>]*>(.*?)</a>', ligne, re.S)]


# ---------------------------------------------------------------------------
# 1. Le service
# ---------------------------------------------------------------------------
def test_service_ne_compte_que_les_boites_de_l_emplacement(conn, parc):
    jeux = {j["nom"]: j for j in services.lister_catalogue(conn, id_emplacement=parc["armoire"])}
    # Pandémie (retirée) et Carcassonne (nulle part) absents.
    assert sorted(jeux) == ["Azul", "Catan", "Dixit"]
    # Dixit : deux boîtes au parc, UNE ici → comptes de cette boîte seule.
    assert (jeux["Dixit"]["total"], jeux["Dixit"]["disponible"]) == (1, 1)
    assert jeux["Dixit"]["id_repr"] == parc["dixit_ici"]
    # Sans filtre : tout le parc, comme avant.
    tout = {j["nom"]: j for j in services.lister_catalogue(conn)}
    assert tout["Dixit"]["total"] == 2
    assert "Carcassonne" in tout


def test_service_id_repr_pointe_vers_une_boite_du_lieu(conn, parc):
    # La boîte d'ici a l'identifiant le plus GRAND : MIN global la manquerait.
    assert parc["dixit_ailleurs"] < parc["dixit_ici"]
    jeux = {j["nom"]: j for j in services.lister_catalogue(conn, id_emplacement=parc["etagere"])}
    assert list(jeux) == ["Dixit"]
    assert jeux["Dixit"]["id_repr"] == parc["dixit_ailleurs"]


def test_service_disponibilite_de_la_boite_du_lieu(conn, parc):
    services.preter(conn, parc["dixit_ici"])
    ici = {j["nom"]: j for j in services.lister_catalogue(conn, id_emplacement=parc["armoire"])}
    assert (ici["Dixit"]["total"], ici["Dixit"]["disponible"]) == (1, 0)
    ailleurs = {j["nom"]: j for j in services.lister_catalogue(conn, id_emplacement=parc["etagere"])}
    assert ailleurs["Dixit"]["disponible"] == 1
    # dispo_seulement se combine : Dixit sorti ici disparaît.
    noms = [j["nom"] for j in services.lister_catalogue(
        conn, dispo_seulement=True, id_emplacement=parc["armoire"])]
    assert noms == ["Azul", "Catan"]


@pytest.mark.parametrize("contexte", ["evenement", "local"])
def test_service_independant_du_contexte_de_rangement(conn, parc, contexte):
    services.ecrire_rangement_contexte(conn, contexte)
    noms = [j["nom"] for j in services.lister_catalogue(conn, id_emplacement=parc["armoire"])]
    assert noms == ["Azul", "Catan", "Dixit"]


def test_service_combine_avec_les_autres_filtres(conn, parc):
    noms = [j["nom"] for j in services.lister_catalogue(
        conn, q="a", id_emplacement=parc["armoire"])]
    assert noms == ["Azul", "Catan"]


# ---------------------------------------------------------------------------
# 2. La page, module « tous »
# ---------------------------------------------------------------------------
def test_page_ligne_de_liens_lieux_actifs_relies_seulement(parc):
    _activer_module("tous")
    r = _client().get("/catalogue")
    assert r.status_code == 200
    ligne = _ligne_lieux(r)
    assert LIBELLE in html.unescape(ligne)
    assert "Le Bar Fictif" in ligne
    assert "La Médiathèque Imaginaire" in html.unescape(ligne)
    assert "Le Lieu Sans Armoire" not in r.text
    assert "Le Lieu Fermé" not in html.unescape(r.text)
    # Ordre de lister_lieux.
    assert ligne.index("Le Bar Fictif") < html.unescape(ligne).index("La Médiathèque")
    # Aucun lieu choisi : « Tous » seul choisi (lot agenda-6), aucune puce.
    assert _choisies(ligne) == [f"✓{LIBELLE} {LIBELLE_FILTRE_TOUS}"]
    assert "filtres-actifs" not in r.text


def test_page_filtre_applique_puce_et_lieu_marque(parc):
    _activer_module("tous")
    r = _client().get(url_catalogue_lieu(parc["bar"]))
    assert r.status_code == 200
    assert _noms(r) == ["Azul", "Catan", "Dixit"]
    assert "1 / 1 dispo" in r.text
    assert f'href="/jeu/{parc["dixit_ici"]}"' in r.text
    # Puce au nom du lieu, qui retire ce seul filtre.
    texte = _lu(r)
    assert "Retirer le filtre Le Bar Fictif" in texte
    assert 'class="chip-filtre" href="/catalogue"' in r.text
    # Lieu choisi marqué pour le lecteur d'écran ET sans la couleur (coche).
    ligne = _ligne_lieux(r)
    choisi = re.search(r'<a[^>]*aria-current="true"[^>]*>(.*?)</a>', ligne, re.S)
    assert choisi and "Le Bar Fictif" in choisi.group(1)
    assert "✓" in choisi.group(1)
    assert ligne.count("aria-current") == 1
    # Panneau replié : le lieu a sa ligne, le panneau ne s'ouvre pas pour lui.
    assert '<details class="recherche" open>' not in r.text
    # « Filtrer » garde le lieu : la liste « Lieu » du panneau le sélectionne.
    assert re.search(rf'<option value="{parc["bar"]}"\s+selected>', r.text)


def test_page_liens_et_puce_gardent_les_autres_filtres(parc):
    _activer_module("tous")
    c = _client()
    r = c.get("/catalogue", params={"q": "a", "dispo": "1", "lieu": parc["bar"]})
    assert _noms(r) == ["Azul", "Catan"]
    # La puce du lieu garde q et dispo.
    assert 'href="/catalogue?q=a&amp;dispo=1"' in r.text
    # La puce de la recherche garde le lieu.
    assert f'href="/catalogue?dispo=1&amp;lieu={parc["bar"]}"' in r.text
    # Le lien d'un AUTRE lieu garde q et dispo et change le lieu.
    assert f'href="/catalogue?q=a&amp;dispo=1&amp;lieu={parc["media"]}"' in _ligne_lieux(r)


def test_page_combine_categorie(conn, parc):
    _activer_module("tous")
    vocab = {c["nom"]: c["cle"] for c in services.lister_categories_jeu(conn)}
    cle = vocab.get("Stratégie")
    assert cle, "la catégorie de Catan doit exister au vocabulaire"
    r = _client().get("/catalogue", params={"categorie": cle, "lieu": parc["bar"]})
    assert _noms(r) == ["Catan"]
    r = _client().get("/catalogue", params={"categorie": cle, "lieu": parc["media"]})
    assert _noms(r) == []
    # Catégorie ET lieu : on n'accuse pas la catégorie seule.
    texte = _lu(r)
    assert "Aucun jeu ne correspond à ces critères." in texte
    assert MESSAGE_VIDE_LIEU not in texte


def test_page_message_vide_propre_au_lieu(conn, parc):
    _activer_module("tous")
    vide = services.creer_emplacement_rangement(conn, "Caisse Vide Fictive")
    lieu_vide = _lieu(conn, "Le Kiosque Fictif", id_emplacement=str(vide))
    r = _client().get(url_catalogue_lieu(lieu_vide))
    texte = _lu(r)
    assert MESSAGE_VIDE_LIEU in texte
    assert "Aucun jeu ne correspond" not in texte
    # Avec une recherche en plus : message général.
    r = _client().get("/catalogue", params={"q": "zzz", "lieu": lieu_vide})
    assert "Aucun jeu ne correspond à ces critères." in _lu(r)


def test_page_jeux_demandes_masque_sous_filtre_lieu(parc, benevole):
    _activer_module("tous")
    # Sans lieu : Carcassonne introuvable sous « zzz » → le bénévole peut le noter.
    r = benevole.get("/catalogue", params={"q": "zzz"})
    assert "Noter ce jeu comme demandé" in r.text
    # Avec un lieu : la liste ne dit rien du parc entier, pas de proposition.
    r = benevole.get("/catalogue", params={"q": "Carcassonne", "lieu": parc["bar"]})
    assert _noms(r) == []
    assert "Noter ce jeu comme demandé" not in r.text


# ---------------------------------------------------------------------------
# 3. Visibilité du module
# ---------------------------------------------------------------------------
def test_module_desactive_par_defaut_rien_ne_change(parc):
    c = _client()
    sans = c.get("/catalogue")
    avec = c.get(f"/catalogue?lieu={parc['bar']}")
    assert avec.status_code == 200
    assert "liens-filtre" not in sans.text
    assert LIBELLE not in html.unescape(sans.text)
    assert 'name="lieu"' not in sans.text
    assert avec.text == sans.text


@pytest.mark.parametrize("etat", ["benevoles", "discret"])
def test_module_reserve_visiteur_ignore_benevole_applique(parc, benevole, etat):
    _activer_module(etat)
    visiteur = _client().get(f"/catalogue?lieu={parc['bar']}")
    assert "liens-filtre" not in visiteur.text
    assert "Carcassonne" in _noms(visiteur)
    r = benevole.get(f"/catalogue?lieu={parc['bar']}")
    assert _noms(r) == ["Azul", "Catan", "Dixit"]
    assert "Retirer le filtre Le Bar Fictif" in _lu(r)


# ---------------------------------------------------------------------------
# 4. Paramètres ignorés sans erreur
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("cle", ["abc", "999", "", "ferme", "sans"])
def test_parametre_ignore_sans_erreur_ni_puce(parc, cle):
    _activer_module("tous")
    valeur = str(parc[cle]) if cle in parc else cle
    r = _client().get("/catalogue", params={"lieu": valeur})
    assert r.status_code == 200
    assert "Carcassonne" in _noms(r)
    assert "filtres-actifs" not in r.text
    assert _choisies(_ligne_lieux(r)) == [f"✓{LIBELLE} {LIBELLE_FILTRE_TOUS}"]


# ---------------------------------------------------------------------------
# 5. Le nom de l'emplacement n'atteint jamais le visiteur
# ---------------------------------------------------------------------------
def test_nom_d_emplacement_jamais_affiche_au_visiteur(conn, parc):
    _activer_module("tous")
    from app.routes import catalogue as route
    assert services.rangement_visibilite(conn) == services.RANGEMENT_VISIBILITE_DEFAUT
    for adresse in ("/catalogue", url_catalogue_lieu(parc["bar"]),
                    url_catalogue_lieu(parc["media"])):
        r = _client().get(adresse)
        assert EMPLACEMENT_SECRET not in html.unescape(r.text)
        assert "Quarkine" not in r.text
    assert route.SEUIL_LIENS_LIEUX == SEUIL_LIENS_LIEUX


# ---------------------------------------------------------------------------
# 6. L'adresse, un seul domicile
# ---------------------------------------------------------------------------
def test_url_catalogue_lieu_aller_retour(parc):
    _activer_module("tous")
    adresse = url_catalogue_lieu(parc["media"])
    assert adresse == f"/catalogue?lieu={parc['media']}"
    r = _client().get(adresse)
    assert _noms(r) == ["Dixit"]
    assert "Retirer le filtre La Médiathèque Imaginaire" in _lu(r)


# ---------------------------------------------------------------------------
# 7. Au-delà du seuil : une liste déroulante, sans débordement
# ---------------------------------------------------------------------------
def test_au_dela_du_seuil_liste_deroulante(conn, parc):
    _activer_module("tous")
    # Deux lieux déjà reliés ; on en ajoute jusqu'à dépasser le seuil.
    for i in range(SEUIL_LIENS_LIEUX - 1):
        _lieu(conn, f"Lieu Fictif Numéro {i}", id_emplacement=str(parc["etagere"]))
    r = _client().get("/catalogue", params={"q": "a", "lieu": parc["bar"]})
    texte = r.text
    assert 'id="lieu-rapide"' in texte
    assert 'class="liens-filtre-liens"' not in texte
    # « Afficher » garde la recherche (champ caché) et sélectionne le lieu.
    bloc = re.search(r'<form[^>]*class="catalogue-lieux-form".*?</form>', texte, re.S).group(0)
    assert '<input type="hidden" name="q" value="a">' in bloc
    assert 'name="lieu"' in bloc
    assert re.search(rf'<option value="{parc["bar"]}"\s+selected>', bloc)


def test_au_seuil_encore_des_liens(conn, parc):
    _activer_module("tous")
    for i in range(SEUIL_LIENS_LIEUX - 2):
        _lieu(conn, f"Lieu Fictif Numéro {i}", id_emplacement=str(parc["etagere"]))
    r = _client().get("/catalogue")
    assert 'class="liens-filtre-liens"' in r.text
    assert 'id="lieu-rapide"' not in r.text
