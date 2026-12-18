"""
LA PAGE PUBLIQUE « NOS RENDEZ-VOUS » (série agenda, lot 2).

Ce fichier vérifie :

1. le calendrier-liste : page élargie, ordre, regroupement par mois, pavé de
   date (jour, numéro, mois, masqué aux lecteurs d'écran), annulé barré et
   dit, déplacé, passé absent ;
2. les filtres « Lieu » et « Type » : valeurs proposées (celles des
   rendez-vous à venir, deux au moins), filtre appliqué, puce de retrait,
   paramètre illisible ou inconnu ignoré sans puce, combinaison vide →
   message propre et liens de retrait ;
3. les jeux d'un rendez-vous : lien « Voir les jeux » construit par
   `url_catalogue_lieu` (importée), liste repliée jusqu'à
   `SEUIL_JEUX_REPLIES` titres (importé), titres dédoublonnés, boîte retirée
   absente, rien sans jeux ni pour un annulé ;
4. arbitrage 1 : les jeux APPORTÉS (emplacement ajouté, une valise) sont
   dans la liste, pas dans le catalogue filtré, et le lien le dit ;
5. arbitrage 2 : module « discret », visiteur → pas de lien (le catalogue
   ignorerait le filtre), la liste repliée reste ;
6. le nom d'un emplacement n'atteint jamais la page d'un visiteur ;
7. les `.ics` ignorent les filtres ; module désactivé → page fermée ;
8. le coût : les jeux de N rendez-vous se lisent en un nombre FIXE de
   requêtes.

Lieux, emplacements et jeux FICTIFS seulement.
"""

from __future__ import annotations

import html
import re
from datetime import date, timedelta

import pytest

from app import jeux_rendez_vous, rendez_vous, services
from app.routes.catalogue import url_catalogue_lieu
from app.routes.rendez_vous import (LIBELLE_FILTRE_LIEU, LIBELLE_FILTRE_TYPE,
                                    LIBELLE_VOIR_JEUX, SEUIL_JEUX_REPLIES)
from app.templating import LIBELLE_FILTRE_TOUS
from tests.test_catalogue_lieu import _boite, _jeu, benevole  # noqa: F401 — fixture
from tests.test_rendez_vous import (  # noqa: F401 — fixtures partagées
    _activer_module, _client, _lieu, _regulier, _saisie_rdv, bases, conn)

# Noms DISTINCTIFS, cherchés tels quels dans le HTML.
ARMOIRE = "Armoire Zorglubienne"
VALISE = "Valise Quintessor"
VIDE_ANNONCE = "Aucun rendez-vous n'est annoncé"
VIDE_FILTRES = "Aucun rendez-vous à venir ne correspond à ces filtres."


def _lu(reponse) -> str:
    """Le texte de la page, balises ôtées : ce qu'un lecteur d'écran lit."""
    return html.unescape(" ".join(re.sub(r"<[^>]+>", "", reponse.text).split()))


def _jour(n: int) -> str:
    return (rendez_vous.aujourd_hui() + timedelta(days=n)).isoformat()


def _rdv(conn, id_lieu, jours: int, intitule: str, type_="soiree", debut="20:00",
         public=True) -> int:
    return rendez_vous.ajouter(conn, {
        "date": _jour(jours), "heure_debut": debut, "heure_fin": "23:00",
        "id_lieu": str(id_lieu), "type": type_, "intitule": intitule,
        "annonce_publique": "1" if public else ""})


def _carte(reponse, intitule: str) -> str:
    """Le `<li>` du rendez-vous dont le titre est `intitule`."""
    for bloc in reponse.text.split('<li class="rdv')[1:]:
        if intitule in bloc.split("</h3>")[0]:
            return bloc.split("\n    </li>")[0]
    raise AssertionError(f"carte introuvable : {intitule}")


def _titres(reponse) -> list[str]:
    return [" ".join(re.sub(r"<[^>]+>", "", t).split())
            for t in re.findall(r'<h3 class="rdv-titre">(.*?)</h3>', reponse.text, re.S)]


def _ligne(reponse, ident: str) -> str:
    m = re.search(rf'<nav class="liens-filtre" aria-labelledby="{ident}">.*?</nav>',
                  reponse.text, re.S)
    return m.group(0) if m else ""


@pytest.fixture
def salle(conn):
    """
    « Le Bar Fictif » relié à l'armoire (Catan, Azul, deux boîtes de Dixit,
    Pandémie retirée) ; « La Médiathèque Imaginaire » sans emplacement ;
    « Le Lieu Vide » relié à une étagère vide. Une valise porte Mysterium.
    """
    armoire = services.creer_emplacement_rangement(conn, ARMOIRE)
    etagere = services.creer_emplacement_rangement(conn, "Étagère Vide Plimpf")
    valise = services.creer_emplacement_rangement(conn, VALISE)
    bar = _lieu(conn, "Le Bar Fictif", id_emplacement=str(armoire))
    media = _lieu(conn, "La Médiathèque Imaginaire")
    vide = _lieu(conn, "Le Lieu Vide", id_emplacement=str(etagere))
    catan = _jeu(conn, "Catan", armoire)
    _jeu(conn, "Azul", armoire)
    dixit = _jeu(conn, "Dixit", armoire)
    _boite(conn, dixit, armoire)
    services.retirer_exemplaire(conn, _jeu(conn, "Pandémie", armoire))
    _jeu(conn, "Mysterium", valise)
    _jeu(conn, "Carcassonne")
    return {"armoire": armoire, "etagere": etagere, "valise": valise, "bar": bar,
            "media": media, "vide": vide, "catan": catan}


# ---------------------------------------------------------------------------
# 1. Calendrier-liste
# ---------------------------------------------------------------------------
def test_calendrier_liste_ordre_mois_et_pave(conn, salle):
    _rdv(conn, salle["bar"], 45, "Soirée lointaine")
    _rdv(conn, salle["bar"], 1, "Soirée de demain")
    _rdv(conn, salle["bar"], -3, "Soirée d'avant-hier")
    _activer_module()
    r = _client().get("/rendez-vous")
    assert r.status_code == 200
    assert 'class="contenu contenu-large"' in r.text
    assert _titres(r) == ["Soirée de demain", "Soirée lointaine"]
    mois = re.findall(r"<h2>([^<]+)</h2>", r.text)
    assert mois == [rendez_vous.libelle_mois(_jour(1)), rendez_vous.libelle_mois(_jour(45))]
    pave = rendez_vous.pave_date(_jour(1))
    carte = _carte(r, "Soirée de demain")
    bloc = re.search(r'<div class="rdv-pave" aria-hidden="true">(.*?)</div>', carte, re.S)
    assert bloc, "le pavé de date est masqué aux lecteurs d'écran"
    assert [s.strip() for s in re.findall(r"<span[^>]*>([^<]+)</span>", bloc.group(1))] == [
        pave["jour"], pave["numero"], pave["mois"]]
    # La date reste dite UNE fois, en toutes lettres, hors du pavé.
    assert rendez_vous.libelle_date(_jour(1)).capitalize() in carte


def test_pave_date_abreviations():
    assert rendez_vous.pave_date("2026-12-15") == {"jour": "mar.", "numero": "15",
                                                   "mois": "déc."}
    assert rendez_vous.pave_date("2027-02-01") == {"jour": "lun.", "numero": "1",
                                                   "mois": "févr."}


def test_annule_barre_et_dit_deplace_dit(conn, salle):
    annule = _rdv(conn, salle["bar"], 2, "Soirée annulée")
    rendez_vous.annuler(conn, annule, "Travaux Brzykt")
    # Un rendez-vous régulier déplacé d'un jour (seul un régulier a une date prévue).
    _regulier(conn, salle["media"], jour=rendez_vous.aujourd_hui(),
              jour_semaine=(rendez_vous.aujourd_hui().weekday() + 3) % 7)
    prevu = next(v for v in rendez_vous.lister(conn, depuis=rendez_vous.aujourd_hui())
                 if v["id_regulier"] is not None)
    nouvelle = (date.fromisoformat(prevu["date"]) + timedelta(days=1)).isoformat()
    assert rendez_vous.modifier(conn, prevu["id_rendez_vous"], _saisie_rdv(
        prevu, date=nouvelle))["deplace"]
    _activer_module()
    r = _client().get("/rendez-vous")
    carte = _carte(r, "Soirée annulée")
    assert "<strong>Annulé</strong> : Travaux Brzykt" in carte and "<s>" in carte
    assert LIBELLE_VOIR_JEUX not in carte and "<details" not in carte
    assert (f"Déplacé : il était prévu le {rendez_vous.libelle_date(prevu['date'])}."
            in _carte(r, prevu["titre"]))


# ---------------------------------------------------------------------------
# 2. Filtres
# ---------------------------------------------------------------------------
def test_filtre_lieu_propose_les_lieux_qui_ont_un_rendez_vous(conn, salle):
    _rdv(conn, salle["bar"], 1, "Soirée au bar")
    _rdv(conn, salle["media"], 2, "Après-midi médiathèque")
    _rdv(conn, salle["vide"], 3, "Soirée cachée", public=False)
    _activer_module()
    r = _client().get("/rendez-vous")
    ligne = _ligne(r, "rdv-filtre-lieu")
    assert LIBELLE_FILTRE_LIEU in ligne
    assert "Le Bar Fictif" in ligne and "La Médiathèque Imaginaire" in ligne
    assert "Le Lieu Vide" not in ligne
    assert f'href="/rendez-vous?lieu={salle["bar"]}"' in ligne
    # Un seul type présent : pas de ligne « Type ».
    assert _ligne(r, "rdv-filtre-type") == ""
    assert "Filtres actifs" not in r.text


def test_filtre_lieu_applique_pastille_cochee_et_tous_pour_retirer(conn, salle):
    _rdv(conn, salle["bar"], 1, "Soirée au bar")
    _rdv(conn, salle["media"], 2, "Après-midi médiathèque")
    _activer_module()
    r = _client().get(f"/rendez-vous?lieu={salle['media']}")
    assert _titres(r) == ["Après-midi médiathèque"]
    ligne = _ligne(r, "rdv-filtre-lieu")
    assert re.search(r'aria-current="true"><span class="liens-filtre-coche" aria-hidden="true">'
                     r"✓</span>La Médiathèque Imaginaire", ligne)
    # Lot agenda-6 : plus de « Filtres actifs » en tête ; « Tous » retire le
    # filtre d'un tap.
    assert "Filtres actifs" not in r.text and 'class="chip-filtre"' not in r.text
    assert re.search(rf'<a class="liens-filtre-pastille" href="/rendez-vous">'
                     rf'<span class="sr-only">{LIBELLE_FILTRE_LIEU} </span>{LIBELLE_FILTRE_TOUS}</a>',
                     ligne)


@pytest.mark.parametrize("valeur", ["abc", "999999", "", "-1", "1.5"])
def test_parametre_illisible_ou_inconnu_ignore_sans_puce(conn, salle, valeur):
    _rdv(conn, salle["bar"], 1, "Soirée au bar")
    _rdv(conn, salle["media"], 2, "Après-midi médiathèque")
    _activer_module()
    c = _client()
    sans = c.get("/rendez-vous")
    r = c.get("/rendez-vous", params={"lieu": valeur, "type": "nimporte"})
    assert r.status_code == 200
    assert r.text == sans.text


def test_un_seul_lieu_pas_de_filtre_et_parametre_ignore(conn, salle):
    _rdv(conn, salle["bar"], 1, "Soirée au bar")
    _activer_module()
    c = _client()
    r = c.get(f"/rendez-vous?lieu={salle['bar']}")
    assert _ligne(r, "rdv-filtre-lieu") == ""
    assert r.text == c.get("/rendez-vous").text


def test_lieu_archive_avec_rendez_vous_a_venir_reste_filtrable(conn, salle):
    _rdv(conn, salle["bar"], 1, "Soirée au bar")
    _rdv(conn, salle["media"], 2, "Après-midi médiathèque")
    rendez_vous.changer_actif_lieu(conn, salle["media"], False)
    _activer_module()
    r = _client().get(f"/rendez-vous?lieu={salle['media']}")
    assert "La Médiathèque Imaginaire" in _ligne(r, "rdv-filtre-lieu")
    assert _titres(r) == ["Après-midi médiathèque"]


def test_filtre_type_seulement_avec_deux_types_et_combinaison_vide(conn, salle):
    _rdv(conn, salle["bar"], 1, "Soirée au bar")
    _rdv(conn, salle["media"], 2, "Atelier médiathèque", type_="intervention", debut="14:00")
    _activer_module()
    c = _client()
    r = c.get("/rendez-vous?type=intervention")
    ligne = _ligne(r, "rdv-filtre-type")
    assert LIBELLE_FILTRE_TYPE in ligne and "Soirée" in ligne and "Intervention" in ligne
    assert "Événement extérieur" not in ligne   # absent des rendez-vous : pas proposé
    assert _titres(r) == ["Atelier médiathèque"]
    # Les liens de lieu gardent le type choisi.
    assert (f'href="/rendez-vous?lieu={salle["bar"]}&amp;type=intervention"'
            in _ligne(r, "rdv-filtre-lieu"))
    # Lieu + type qui ne laissent rien : message propre, un lien par filtre.
    vide = c.get(f"/rendez-vous?lieu={salle['bar']}&type=intervention")
    assert vide.status_code == 200
    assert VIDE_FILTRES in vide.text and VIDE_ANNONCE not in vide.text
    lu = _lu(vide)
    assert "Retirer le filtre Le Bar Fictif" in lu and "Retirer le filtre Intervention" in lu
    assert f'href="/rendez-vous?lieu={salle["bar"]}">Retirer le filtre Intervention' in vide.text


def test_rien_d_annonce_message_inchange(bases):
    _activer_module()
    r = _client().get("/rendez-vous?lieu=1")
    assert VIDE_ANNONCE in r.text and VIDE_FILTRES not in r.text


# ---------------------------------------------------------------------------
# 3. Jeux d'un rendez-vous
# ---------------------------------------------------------------------------
def test_voir_les_jeux_et_liste_repliee_dedoublonnee(conn, salle):
    _rdv(conn, salle["bar"], 1, "Soirée au bar")
    _activer_module()
    r = _client().get("/rendez-vous")
    carte = _carte(r, "Soirée au bar")
    assert f'href="{url_catalogue_lieu(salle["bar"])}"' in carte
    assert (f'aria-label="{LIBELLE_VOIR_JEUX} : Soirée au bar, '
            f'{rendez_vous.libelle_date(_jour(1))}">{LIBELLE_VOIR_JEUX}</a>') in carte
    liste = re.search(r'<details class="rdv-jeux-liste">(.*?)</details>', carte, re.S).group(1)
    assert "<summary>Les 3 jeux sur place</summary>" in liste
    noms = re.findall(r'<a class="lien" href="/jeu/[^"]+">([^<]+)</a>', liste)
    assert noms == ["Azul", "Catan", "Dixit"]          # Dixit une fois, Pandémie retirée
    assert f'href="/jeu/{salle["catan"]}"' in liste
    assert "Joué" not in carte


def test_liste_au_seuil_exact_puis_lien_seul_au_dela(conn, bases):
    armoire = services.creer_emplacement_rangement(conn, ARMOIRE)
    bar = _lieu(conn, "Le Bar Fictif", id_emplacement=str(armoire))
    for i in range(SEUIL_JEUX_REPLIES):
        _jeu(conn, f"Jeu fictif {i:02d}", armoire)
    _rdv(conn, bar, 1, "Soirée pleine")
    _activer_module()
    c = _client()
    carte = _carte(c.get("/rendez-vous"), "Soirée pleine")
    assert f"<summary>Les {SEUIL_JEUX_REPLIES} jeux sur place</summary>" in carte
    _jeu(conn, "Jeu fictif de trop", armoire)
    carte = _carte(c.get("/rendez-vous"), "Soirée pleine")
    assert "<details" not in carte
    assert f'href="{url_catalogue_lieu(bar)}"' in carte


def test_sans_jeux_ni_lien_ni_liste(conn, salle):
    _rdv(conn, salle["media"], 1, "Sans emplacement")
    _rdv(conn, salle["vide"], 2, "Emplacement vide")
    _activer_module()
    r = _client().get("/rendez-vous")
    for titre in ("Sans emplacement", "Emplacement vide"):
        carte = _carte(r, titre)
        assert 'class="rdv-jeux"' not in carte and "/catalogue" not in carte


def test_emplacement_archive_du_lieu_garde_le_lien(conn, salle):
    _rdv(conn, salle["bar"], 1, "Soirée au bar")
    services.archiver_emplacement_rangement(conn, salle["armoire"])
    _activer_module()
    carte = _carte(_client().get("/rendez-vous"), "Soirée au bar")
    assert f'href="{url_catalogue_lieu(salle["bar"])}"' in carte
    assert "<summary>Les 3 jeux sur place</summary>" in carte


# ---------------------------------------------------------------------------
# 4. Arbitrage 1 — les jeux apportés (emplacement ajouté)
# ---------------------------------------------------------------------------
def test_valise_ajoutee_dans_la_liste_et_dite_a_cote_du_lien(conn, salle):
    ident = _rdv(conn, salle["bar"], 1, "Soirée avec valise")
    assert jeux_rendez_vous.ajouter_emplacement(conn, ident, salle["valise"]) == "ajoute"
    _activer_module()
    c = _client()
    carte = _carte(c.get("/rendez-vous"), "Soirée avec valise")
    assert f'href="{url_catalogue_lieu(salle["bar"])}"' in carte
    assert "(plus 1 jeu apporté pour ce rendez-vous)" in carte
    assert "<summary>Les 4 jeux sur place</summary>" in carte and ">Mysterium</a>" in carte
    # Le catalogue filtré sur le lieu ne les montre pas : la phrase le disait.
    assert "Mysterium" not in c.get(url_catalogue_lieu(salle["bar"])).text


def test_valise_a_un_lieu_sans_emplacement_liste_sans_lien(conn, salle):
    ident = _rdv(conn, salle["media"], 1, "Médiathèque avec valise")
    jeux_rendez_vous.ajouter_emplacement(conn, ident, salle["valise"])
    _activer_module()
    carte = _carte(_client().get("/rendez-vous"), "Médiathèque avec valise")
    assert "/catalogue" not in carte and "apporté" not in carte
    assert "<summary>Le jeu sur place</summary>" in carte and ">Mysterium</a>" in carte


# ---------------------------------------------------------------------------
# 5. Arbitrage 2 — module « discret »
# ---------------------------------------------------------------------------
def test_discret_visiteur_sans_lien_liste_gardee_benevole_avec_lien(conn, salle, benevole):
    _rdv(conn, salle["bar"], 1, "Soirée au bar")
    _activer_module("discret")
    visiteur = _client().get("/rendez-vous")
    assert visiteur.status_code == 200
    carte = _carte(visiteur, "Soirée au bar")
    assert "/catalogue" not in carte and LIBELLE_VOIR_JEUX not in carte
    assert "<summary>Les 3 jeux sur place</summary>" in carte
    assert f'href="{url_catalogue_lieu(salle["bar"])}"' in _carte(
        benevole.get("/rendez-vous"), "Soirée au bar")


def test_discret_au_dela_du_seuil_le_nombre_seul(conn, bases, benevole):
    armoire = services.creer_emplacement_rangement(conn, ARMOIRE)
    bar = _lieu(conn, "Le Bar Fictif", id_emplacement=str(armoire))
    for i in range(SEUIL_JEUX_REPLIES + 1):
        _jeu(conn, f"Jeu fictif {i:02d}", armoire)
    _rdv(conn, bar, 1, "Soirée pleine")
    _activer_module("discret")
    carte = _carte(_client().get("/rendez-vous"), "Soirée pleine")
    assert "/catalogue" not in carte and "<details" not in carte
    assert f"{SEUIL_JEUX_REPLIES + 1} jeux sur place." in carte


# ---------------------------------------------------------------------------
# 6. Le nom d'un emplacement n'atteint jamais le visiteur
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("etat", ["tous", "discret"])
def test_nom_d_emplacement_absent(conn, salle, etat):
    ident = _rdv(conn, salle["bar"], 1, "Soirée au bar")
    jeux_rendez_vous.ajouter_emplacement(conn, ident, salle["valise"])
    _rdv(conn, salle["vide"], 2, "Emplacement vide")
    _activer_module(etat)
    c = _client()
    for url in ("/rendez-vous", f"/rendez-vous?lieu={salle['bar']}"):
        texte = html.unescape(c.get(url).text)
        assert ARMOIRE not in texte and VALISE not in texte and "Plimpf" not in texte


# ---------------------------------------------------------------------------
# 7. `.ics` et module désactivé
# ---------------------------------------------------------------------------
def test_ics_ignorent_les_filtres(conn, salle):
    ident = _rdv(conn, salle["bar"], 1, "Soirée au bar")
    _rdv(conn, salle["media"], 2, "Après-midi médiathèque", type_="intervention",
         debut="14:00")
    _activer_module()
    c = _client()

    def sans_horodatage(texte):
        return re.sub(r"DTSTAMP:\S+", "", texte)

    complet = sans_horodatage(c.get("/rendez-vous/agenda.ics").text)
    assert "Après-midi médiathèque" in complet and "Soirée au bar" in complet
    filtre = c.get(f"/rendez-vous/agenda.ics?lieu={salle['bar']}&type=soiree").text
    assert sans_horodatage(filtre) == complet
    un = f"/rendez-vous/{ident}/agenda.ics"
    assert sans_horodatage(c.get(un + f"?lieu={salle['media']}").text) == \
        sans_horodatage(c.get(un).text)


def test_module_desactive_page_fermee_meme_filtree(conn, salle):
    _rdv(conn, salle["bar"], 1, "Soirée au bar")
    c = _client()
    assert c.get(f"/rendez-vous?lieu={salle['bar']}").status_code == 404


# ---------------------------------------------------------------------------
# 8. Coût : un nombre fixe de requêtes, quel que soit le nombre de rendez-vous
# ---------------------------------------------------------------------------
def _requetes_jeux_publics(conn, ids) -> int:
    lues = []
    conn.set_trace_callback(lambda sql: lues.append(sql) if sql.lstrip().upper()
                            .startswith("SELECT") else None)
    try:
        jeux_rendez_vous.jeux_publics(conn, ids)
    finally:
        conn.set_trace_callback(None)
    return len(lues)


def test_jeux_publics_nombre_de_requetes_constant(conn, salle):
    deux = [_rdv(conn, salle["bar"], i, f"Soirée {i}") for i in (1, 2)]
    dix = deux + [_rdv(conn, salle["bar"], i, f"Soirée {i}") for i in range(3, 11)]
    jeux_rendez_vous.ajouter_emplacement(conn, dix[-1], salle["valise"])
    assert _requetes_jeux_publics(conn, deux) == _requetes_jeux_publics(conn, dix) == 3
    resultat = jeux_rendez_vous.jeux_publics(conn, dix)
    assert [t["nom"] for t in resultat[dix[-1]]["apportes"]] == ["Mysterium"]
    assert [t["nom"] for t in resultat[dix[0]]["du_lieu"]] == ["Azul", "Catan", "Dixit"]


def test_emplacements_un_seul_egale_le_groupe(conn, salle):
    ident = _rdv(conn, salle["bar"], 1, "Soirée au bar")
    jeux_rendez_vous.ajouter_emplacement(conn, ident, salle["valise"])
    attendu = [(salle["armoire"], True), (salle["valise"], False)]
    assert [(e["id_emplacement"], e["du_lieu"])
            for e in jeux_rendez_vous.emplacements(conn, ident)] == attendu
    assert jeux_rendez_vous.emplacements_de(conn, [ident])[ident] == \
        jeux_rendez_vous.emplacements(conn, ident)
    assert jeux_rendez_vous.emplacements_de(conn, []) == {}


# ---------------------------------------------------------------------------
# Correctif après la 2.5.1 — les deux liens d'une carte sur une ligne
# ---------------------------------------------------------------------------
def test_agenda_et_jeux_dans_un_seul_paragraphe(conn, salle):
    """« Ajouter à mon agenda » et « Voir les jeux » partagent `.rdv-liens` :
    deux paragraphes de 44 px empilés laissaient la moitié de la carte vide
    au téléphone (mesuré : 253 → 225 px pour une carte avec des jeux)."""
    _rdv(conn, salle["bar"], 1, "Soirée au bar")
    _rdv(conn, salle["media"], 2, "Soirée sans jeux")
    _activer_module()
    r = _client().get("/rendez-vous")
    carte = _carte(r, "Soirée au bar")
    (liens,) = re.findall(r'<p class="rdv-liens">(.*?)</p>', carte, re.S)
    assert "agenda.ics" in liens and f">{LIBELLE_VOIR_JEUX}</a>" in liens
    seule = _carte(r, "Soirée sans jeux")
    (liens,) = re.findall(r'<p class="rdv-liens">(.*?)</p>', seule, re.S)
    assert "agenda.ics" in liens and LIBELLE_VOIR_JEUX not in liens


def test_liens_de_carte_a_24_px_au_moins():
    """WCAG 2.5.8 : 24 px au moins, comme l'adresse de la carte."""
    from pathlib import Path
    css = (Path(__file__).resolve().parent.parent / "app" / "static" / "css"
           / "style.css").read_text(encoding="utf-8")
    assert ".rdv-liens .rdv-cible { min-height: 24px; padding-block: 2px; }" in css
