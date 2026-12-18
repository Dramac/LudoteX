"""
Lot agenda-4 — l'administration des rendez-vous : deux pages, deux entrées.

1. Deux entrées du groupe « Rendez-vous » (« Hors événement » avant le lot
   menu-admin-1) : « Calendrier des rendez-vous » et
   « Créer des rendez-vous », deux pages dont le titre est l'entrée, garde
   unique sur la page neuve (connexion, puis retour par `?suite=`).
2. Page de création : le bouton des réguliers AVANT leur liste, puis l'ajout
   ponctuel, puis les lieux.
3. Chaque redirection après un geste : la bonne page, et son message y est
   affiché. L'ancienne page des passés redirige vers la période « Passés ».
4. Le calendrier : « En ce moment » en tête, un repli par lieu (fermé dès
   deux lieux, ouvert d'office pour un lieu, un filtre de lieu ou une
   recherche), lieu archivé marqué, filtres période / lieu / type, recherche
   sans casse ni accents, paramètres illisibles ignorés, résultat vide qui
   dit quel filtre retirer. Nombre de requêtes SQL borné.
5. Heures au quart d'heure : 96 valeurs, une heure ancienne hors quart
   d'heure gardée et choisie, enregistrement inchangé, soirée qui passe
   minuit.

Dates : sous `maintenant_fixe` (lundi 30 novembre 2026, 21h), jamais
comparées en dur à l'horloge réelle.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import timedelta

import pytest

from app import admin_menu, rendez_vous
from app.routes import rendez_vous as routes_rdv
from app.routes.rendez_vous import ACCUEIL, CREER, PERIODE_PASSES
from tests.test_jeux_rendez_vous import LUNDI, maintenant_fixe  # noqa: F401
from tests.test_rendez_vous import (  # noqa: F401 — fixtures partagées
    _client, _lieu, _regulier, admin, bases, conn)

CALENDRIER = admin_menu.ENTREES["rdv"].libelle
CREATION = admin_menu.ENTREES["rdv_creer"].libelle


def _main(html: str) -> str:
    return html[html.index("<main"):html.index("</main>")]


def _ponctuel(conn, jour, id_lieu, *, intitule="Fête du quartier", type_="intervention",
              debut="14:00", fin="17:00", annonce=True) -> int:
    return rendez_vous.ajouter(conn, {
        "date": jour.isoformat(), "heure_debut": debut, "heure_fin": fin,
        "id_lieu": str(id_lieu), "type": type_, "intitule": intitule,
        "annonce_publique": "1" if annonce else ""})


def _replis(page: str) -> list[str]:
    """Les balises ouvrantes des replis de lieu, dans l'ordre."""
    return re.findall(r'<details class="rdv-lieu"[^>]*>', page)


@pytest.fixture
def trois_lieux(conn, maintenant_fixe):
    """Bar (régulier du mardi), Médiathèque (ponctuel), Salle (ponctuel, lieu archivé)."""
    bar = _lieu(conn, "Le Bar du Coin")
    media = _lieu(conn, "La Médiathèque")
    salle = _lieu(conn, "Salle des fêtes")
    _regulier(conn, bar, jour=LUNDI, jour_semaine=1)
    _ponctuel(conn, LUNDI + timedelta(days=3), media, intitule="Après-midi Énigmes")
    _ponctuel(conn, LUNDI + timedelta(days=5), salle, intitule="Fête de l'école",
              type_="evenement_exterieur")
    rendez_vous.changer_actif_lieu(conn, salle, False)
    return {"bar": bar, "media": media, "salle": salle}


# ---------------------------------------------------------------------------
# 1. Deux entrées, deux pages
# ---------------------------------------------------------------------------
def test_deux_entrees_dans_le_groupe_rendez_vous():
    # Groupe « Hors événement » jusqu'au lot menu-admin-1, « Rendez-vous » depuis.
    groupe = dict(admin_menu.GROUPES)["Rendez-vous"]
    assert groupe == ["rdv", "rdv_creer", "valises", "publier", "bilan"]
    assert CALENDRIER == "Calendrier des rendez-vous"
    assert CREATION == "Créer des rendez-vous"
    assert admin_menu.ENTREES["rdv"].url == ACCUEIL
    assert admin_menu.ENTREES["rdv_creer"].url == CREER


@pytest.mark.parametrize("chemin,attendu", [
    ("/admin/rendez-vous", "rdv"),
    ("/admin/rendez-vous/12", "rdv"),                      # fiche d'un rendez-vous daté
    ("/admin/rendez-vous/passes", "rdv"),
    ("/admin/rendez-vous/creer", "rdv_creer"),
    ("/admin/rendez-vous/reguliers/nouveau", "rdv_creer"),
    ("/admin/rendez-vous/reguliers/3/archiver", "rdv_creer"),
    ("/admin/rendez-vous/nouveau", "rdv_creer"),
    ("/admin/rendez-vous/lieux", "rdv_creer"),
    ("/admin/rendez-vous/valises", "valises"),
])
def test_rattachement_des_pages_du_module(chemin, attendu):
    assert admin_menu.entree_de(chemin) == attendu


def test_titres_egaux_aux_entrees(admin, conn, maintenant_fixe):
    for url, titre in ((ACCUEIL, CALENDRIER), (CREER, CREATION)):
        page = admin.get(url).text
        assert f"<title>{titre} — Administration" in page, url
        assert f"<h1>{titre}</h1>" in page, url
        assert _main(page).count("<h1") == 1, url


def test_page_de_creation_gardee(bases):
    r = _client().get(CREER, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/admin?suite=/admin/rendez-vous/creer"


# ---------------------------------------------------------------------------
# 2. Page de création
# ---------------------------------------------------------------------------
def test_creation_bouton_des_reguliers_avant_leur_liste(admin, conn, trois_lieux):
    page = _main(admin.get(CREER).text)
    assert page.index("<h2>Rendez-vous réguliers</h2>") \
        < page.index("Créer un rendez-vous régulier</a>") \
        < page.index("Soirées au Bar du Coin") \
        < page.index("<h2>Ajouter un rendez-vous</h2>") \
        < page.index('href="/admin/rendez-vous/nouveau"') \
        < page.index('href="/admin/rendez-vous/lieux"')
    # Le calendrier ne porte plus les réguliers ni leur bouton.
    calendrier = _main(admin.get(ACCUEIL).text)
    assert "Rendez-vous réguliers" not in calendrier
    assert "Créer un rendez-vous régulier" not in calendrier
    assert f'href="{CREER}"' in calendrier


def test_creation_sans_lieu_le_dit_sans_bouton(admin, maintenant_fixe):
    page = _main(admin.get(CREER).text)
    assert "Ajoutez d&#39;abord un lieu" in page or "Ajoutez d'abord un lieu" in page
    assert "Créer un rendez-vous régulier</a>" not in page


# ---------------------------------------------------------------------------
# 3. Redirections après un geste
# ---------------------------------------------------------------------------
def _saisie_regulier(lieu, **kw):
    base = {"nom": "Soirées au Bar du Coin", "id_lieu": str(lieu), "type": "soiree",
            "heure_debut": "20:00", "heure_fin": "23:00", "regle": "chaque_semaine",
            "jour_semaine": "1", "rang": "", "annonce_publique": "1"}
    return {**base, **kw}


def _suivre(admin, r, attendu_chemin, phrase):
    assert r.status_code == 303, r.text[:200]
    lieu = r.headers["location"]
    assert lieu.split("?")[0].split("#")[0] == attendu_chemin, lieu
    page = admin.get(lieu).text
    assert phrase in page.replace("&#39;", "'"), (lieu, phrase)
    assert 'role="status"' in page


def test_gestes_sur_un_regulier_reviennent_a_la_creation(admin, conn, maintenant_fixe):
    lieu = _lieu(conn)
    r = admin.post("/admin/rendez-vous/reguliers/nouveau", data=_saisie_regulier(lieu),
                   follow_redirects=False)
    _suivre(admin, r, CREER, routes_rdv.MESSAGES["regulier_cree"])
    ident = rendez_vous.lister_reguliers(conn)[0]["id_regulier"]
    url = f"/admin/rendez-vous/reguliers/{ident}"
    r = admin.post(url, data=_saisie_regulier(lieu), follow_redirects=False)
    _suivre(admin, r, CREER, routes_rdv.MESSAGES["rien"])
    r = admin.post(url, data=_saisie_regulier(lieu, nom="Soirées du mardi"),
                   follow_redirects=False)
    _suivre(admin, r, CREER, routes_rdv.MESSAGES["regulier_modifie"])
    r = admin.post(url, data=_saisie_regulier(lieu, heure_debut="20:30"),
                   follow_redirects=False)
    _suivre(admin, r, CREER, routes_rdv.MESSAGES["regulier_recree"])
    r = admin.post(f"{url}/archiver", data={"confirmation": "oui"}, follow_redirects=False)
    _suivre(admin, r, CREER, routes_rdv.MESSAGES["regulier_archive"])
    r = admin.get(f"{url}/archiver", follow_redirects=False)            # déjà archivé
    _suivre(admin, r, CREER, routes_rdv.MESSAGES["rien"])
    r = admin.post(f"{url}/reactiver", follow_redirects=False)
    _suivre(admin, r, CREER, routes_rdv.MESSAGES["regulier_reactive"])


def test_regulier_disparu_revient_a_la_creation(admin, conn, maintenant_fixe):
    lieu = _lieu(conn)
    for methode, chemin, data in (
            ("GET", "/admin/rendez-vous/reguliers/999", None),
            ("POST", "/admin/rendez-vous/reguliers/999", _saisie_regulier(lieu)),
            ("GET", "/admin/rendez-vous/reguliers/999/archiver", None),
            ("POST", "/admin/rendez-vous/reguliers/999/archiver", {})):
        r = admin.request(methode, chemin, data=data, follow_redirects=False)
        _suivre(admin, r, CREER, routes_rdv.MESSAGES["disparu"])
    r = admin.post("/admin/rendez-vous/reguliers/999/reactiver", follow_redirects=False)
    _suivre(admin, r, CREER, routes_rdv.MESSAGES["rien"])


def test_gestes_sur_un_rendez_vous_date_reviennent_au_calendrier(admin, conn, maintenant_fixe):
    lieu = _lieu(conn)
    ident = _ponctuel(conn, LUNDI + timedelta(days=7), lieu)
    r = admin.post(f"/admin/rendez-vous/{ident}/supprimer", data={"confirmation": "oui"},
                   follow_redirects=False)
    _suivre(admin, r, ACCUEIL, routes_rdv.MESSAGES["supprime"])
    r = admin.get(f"/admin/rendez-vous/{ident}", follow_redirects=False)
    _suivre(admin, r, ACCUEIL, routes_rdv.MESSAGES["disparu"])
    # Ajouter un ponctuel mène à sa fiche, comme avant le lot.
    r = admin.post("/admin/rendez-vous/nouveau", data={
        "date": (LUNDI + timedelta(days=9)).isoformat(), "heure_debut": "14:00",
        "heure_fin": "17:00", "id_lieu": str(lieu), "type": "intervention"},
        follow_redirects=False)
    assert re.fullmatch(r"/admin/rendez-vous/\d+\?ok=ajoute", r.headers["location"])


def test_compteur_revient_au_calendrier(admin, conn, maintenant_fixe):
    ident = _ponctuel(conn, LUNDI, _lieu(conn), debut="20:00", fin="23:00")
    r = admin.post(f"/admin/rendez-vous/{ident}/compter",
                   data={"geste": "plus", "retour": "accueil"}, follow_redirects=False)
    assert r.headers["location"].startswith(f"{ACCUEIL}?compte=plus&rdv={ident}")


def test_ancienne_page_des_passes_redirige_vers_la_periode(admin, maintenant_fixe):
    r = admin.get("/admin/rendez-vous/passes", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == f"{ACCUEIL}?periode={PERIODE_PASSES}"
    assert admin.get("/admin/rendez-vous/passes").status_code == 200


def test_liens_de_retour_vers_la_bonne_page(admin, conn, trois_lieux):
    ident = rendez_vous.lister(conn, depuis=LUNDI)[0]["id_rendez_vous"]
    fiche = _main(admin.get(f"/admin/rendez-vous/{ident}").text)
    assert f'href="{ACCUEIL}">← {CALENDRIER}</a>' in fiche
    ajout = _main(admin.get("/admin/rendez-vous/nouveau").text)
    assert f'href="{CREER}">← {CREATION}</a>' in ajout
    lieux = _main(admin.get("/admin/rendez-vous/lieux").text)
    assert f'href="{CREER}">← {CREATION}</a>' in lieux
    regulier = _main(admin.get("/admin/rendez-vous/reguliers/nouveau").text)
    assert f'href="{CREER}">Annuler</a>' in regulier
    g = rendez_vous.lister_reguliers(conn)[0]["id_regulier"]
    archiver = _main(admin.get(f"/admin/rendez-vous/reguliers/{g}/archiver").text)
    assert f'href="{CREER}">Annuler</a>' in archiver


# ---------------------------------------------------------------------------
# 4. Le calendrier
# ---------------------------------------------------------------------------
def test_en_ce_moment_en_tete_quelle_que_soit_la_periode(admin, conn, trois_lieux):
    ident = _ponctuel(conn, LUNDI, trois_lieux["media"], debut="20:00", fin="23:30")
    for url in (ACCUEIL, f"{ACCUEIL}?periode={PERIODE_PASSES}", f"{ACCUEIL}?q=zzz"):
        page = _main(admin.get(url).text)
        assert f'id="compteur-{ident}"' in page, url
        assert page.index("En ce moment") < page.index("rdv-filtres"), url


def test_un_repli_par_lieu_ferme_des_deux_lieux(admin, conn, trois_lieux):
    page = _main(admin.get(ACCUEIL).text)
    replis = _replis(page)
    assert len(replis) == 3 and all(" open" not in d for d in replis)
    # Ordre du bureau ; résumé : nom en h2, nombre, prochain ; h3 par mois.
    assert page.index(">Le Bar du Coin</h2>") < page.index(">La Médiathèque</h2>") \
        < page.index(">Salle des fêtes</h2>")
    bloc = page[page.index(">La Médiathèque</h2>"):]
    assert "1 rendez-vous" in bloc[:300] and "prochain : jeudi 3 décembre" in bloc[:300]
    assert "<h3>Décembre 2026</h3>" in page
    # Lieu archivé : affiché, marqué.
    salle = page[page.index(">Salle des fêtes</h2>"):]
    assert "Lieu archivé" in salle[:200]
    # Pavé de date d'agenda-2, masqué aux lecteurs d'écran.
    assert '<div class="rdv-pave" aria-hidden="true">' in page


def test_un_seul_lieu_ouvert_d_office(admin, conn, maintenant_fixe):
    _regulier(conn, _lieu(conn), jour=LUNDI, jour_semaine=1)
    replis = _replis(_main(admin.get(ACCUEIL).text))
    assert len(replis) == 1 and " open" in replis[0]


def test_filtre_de_lieu_ouvre_et_restreint(admin, conn, trois_lieux):
    page = _main(admin.get(f"{ACCUEIL}?lieu={trois_lieux['media']}").text)
    replis = _replis(page)
    assert len(replis) == 1 and " open" in replis[0]
    assert "Après-midi Énigmes" in page and "Soirées au Bar du Coin" not in page
    # Lot agenda-6 : la pastille du lieu est cochée, « Tous » ne l'est pas ;
    # aucune puce « Filtres actifs » (la recherche seule en a une).
    assert re.search(r'aria-current="true"><span class="liens-filtre-coche" aria-hidden="true">'
                     r"✓</span>La Médiathèque", page)
    assert 'class="chip-filtre"' not in page
    # Le lieu archivé est proposé (il porte un rendez-vous à venir), marqué.
    assert "Salle des fêtes (archivé)</a>" in page


def test_filtre_de_type(admin, conn, trois_lieux):
    page = _main(admin.get(f"{ACCUEIL}?type=evenement_exterieur").text)
    assert "Fête de l&#39;école" in page or "Fête de l'école" in page
    assert "Après-midi Énigmes" not in page and "Soirées au Bar du Coin" not in page


def test_periode_passes(admin, conn, trois_lieux):
    passe = _ponctuel(conn, LUNDI - timedelta(days=10), trois_lieux["media"],
                      intitule="Soirée d'automne")
    page = _main(admin.get(f"{ACCUEIL}?periode={PERIODE_PASSES}").text)
    assert "Soirée d&#39;automne" in page or "Soirée d'automne" in page
    assert "Après-midi Énigmes" not in page
    assert "Pas encore compté" in page and "dernier :" in page
    assert f'href="/admin/rendez-vous/{passe}"' in page
    a_venir = _main(admin.get(ACCUEIL).text)
    assert "automne" not in a_venir


@pytest.mark.parametrize("q", ["énigmes", "ENIGMES", "enig", "  Énigmes  "])
def test_recherche_sans_casse_ni_accents_dans_le_titre(admin, conn, trois_lieux, q):
    page = _main(admin.get(ACCUEIL, params={"q": q}).text)
    assert "Après-midi Énigmes" in page and "Soirées au Bar du Coin" not in page
    replis = _replis(page)
    assert len(replis) == 1 and " open" in replis[0]


def test_recherche_dans_le_nom_du_lieu(admin, conn, trois_lieux):
    page = _main(admin.get(ACCUEIL, params={"q": "mediatheque"}).text)
    assert "Après-midi Énigmes" in page and "Soirées au Bar du Coin" not in page


def test_recherche_vide_dit_le_filtre_et_le_retire(admin, conn, trois_lieux):
    page = _main(admin.get(ACCUEIL, params={"q": "introuvable", "lieu": trois_lieux["bar"]}).text)
    texte = " ".join(page.replace("&#39;", "'").split())
    assert "Aucun rendez-vous à venir ne correspond à ces filtres" in texte
    assert "« introuvable »" in texte
    assert _replis(page) == []
    retraits = page[page.index('class="rdv-retraits"'):]
    assert f'href="{ACCUEIL}?lieu={trois_lieux["bar"]}">Retirer le filtre « introuvable »' in retraits
    assert f'href="{ACCUEIL}?q=introuvable">Retirer le filtre Le Bar du Coin' in retraits


@pytest.mark.parametrize("requete", [
    "lieu=abc", "lieu=-1", "lieu=1.5", "lieu=", "lieu=999999", "type=inconnu", "type=",
    "periode=demain", "periode=", "q=", "q=%20%20",
])
def test_parametres_illisibles_ignores(admin, conn, trois_lieux, requete):
    r = admin.get(f"{ACCUEIL}?{requete}")
    assert r.status_code == 200
    page = _main(r.text)
    assert len(_replis(page)) == 3 and 'class="chip-filtre"' not in page


def test_recherche_ni_journalisee_ni_ecrite(admin, conn, trois_lieux, _journal_isole):
    admin.get(ACCUEIL, params={"q": "témoin-de-recherche"})
    contenu = _journal_isole.read_text(encoding="utf-8") if _journal_isole.exists() else ""
    assert "témoin-de-recherche" not in contenu


def test_rien_dans_la_periode(admin, conn, maintenant_fixe):
    _lieu(conn)
    page = _main(admin.get(ACCUEIL).text).replace("&#39;", "'")
    assert "Aucun rendez-vous à venir." in page and f'href="{CREER}"' in page
    page = _main(admin.get(f"{ACCUEIL}?periode={PERIODE_PASSES}").text)
    assert "Aucun rendez-vous passé." in page


def test_nombre_de_requetes_borne(admin, conn, trois_lieux, monkeypatch):
    """Ni une requête par lieu, ni une par rendez-vous : même compte pour 3 et 30."""
    from app import db

    def compter():
        instructions = []
        vraie = db.get_connection

        def tracee():
            c = vraie()
            c.set_trace_callback(instructions.append)
            return c
        monkeypatch.setattr(db, "get_connection", tracee)
        monkeypatch.setattr(routes_rdv, "get_connection", tracee)
        admin.get(ACCUEIL)
        monkeypatch.setattr(db, "get_connection", vraie)
        monkeypatch.setattr(routes_rdv, "get_connection", vraie)
        return len([s for s in instructions if s.lstrip().upper().startswith("SELECT")])

    admin.get(ACCUEIL)
    avant = compter()
    autre = _lieu(conn, "La Ludothèque")
    for k in range(25):
        _ponctuel(conn, LUNDI + timedelta(days=2 + k), autre, intitule=f"Partie {k}")
    assert compter() == avant
    assert avant <= 25


# ---------------------------------------------------------------------------
# 5. Heures au quart d'heure
# ---------------------------------------------------------------------------
def _options(page: str, ident: str) -> list[tuple[str, bool]]:
    bloc = page[page.index(f'<select id="{ident}"'):]
    bloc = bloc[:bloc.index("</select>")]
    return [(v, bool(s)) for v, s in re.findall(r'<option value="([^"]*)"( selected)?>', bloc)]


def test_heures_proposees_quarts_d_heure():
    heures = rendez_vous.heures_proposees("20:00")
    assert len(heures) == 96
    assert heures[0] == {"valeur": "00:00", "choisie": False}
    assert heures[-1]["valeur"] == "23:45"
    assert [h["valeur"] for h in heures if h["choisie"]] == ["20:00"]
    assert all(h["valeur"][3:] in ("00", "15", "30", "45") for h in heures)


def test_heure_hors_quart_d_heure_gardee_a_sa_place():
    heures = rendez_vous.heures_proposees("20h10")
    valeurs = [h["valeur"] for h in heures]
    assert len(heures) == 97 and valeurs == sorted(valeurs)
    assert valeurs.index("20:10") == valeurs.index("20:00") + 1
    assert [h["valeur"] for h in heures if h["choisie"]] == ["20:10"]
    assert not any(h["choisie"] for h in rendez_vous.heures_proposees("pas une heure"))
    assert len(rendez_vous.heures_proposees(None)) == 96


@pytest.mark.parametrize("chemin", ["/admin/rendez-vous/nouveau",
                                    "/admin/rendez-vous/reguliers/nouveau"])
def test_formulaires_en_listes_de_quarts_d_heure(admin, conn, maintenant_fixe, chemin):
    _lieu(conn)
    page = _main(admin.get(chemin).text)
    assert 'type="time"' not in page
    for ident in ("heure_debut", "heure_fin"):
        assert f'<label for="{ident}">' in page
        options = _options(page, ident)
        assert len(options) == 96 and sum(s for _, s in options) == 1
    # Valeurs proposées d'office : celles d'avant le lot.
    choisies = [v for ident in ("heure_debut", "heure_fin")
                for v, s in _options(page, ident) if s]
    assert choisies == (["20:00", "23:00"] if "reguliers" in chemin else ["14:00", "17:00"])
    assert 'aria-describedby="heure_fin-aide"' in page


def test_heure_ancienne_gardee_choisie_et_enregistree_telle_quelle(admin, conn,
                                                                    maintenant_fixe):
    lieu = _lieu(conn)
    ident = _ponctuel(conn, LUNDI + timedelta(days=7), lieu, debut="20:10", fin="23:05")
    page = _main(admin.get(f"/admin/rendez-vous/{ident}").text)
    assert ("20:10", True) in _options(page, "heure_debut")
    assert ("23:05", True) in _options(page, "heure_fin")
    rdv = rendez_vous.lire(conn, ident)
    saisie = {c: rdv[c] for c in routes_rdv.CHAMPS_RDV}
    saisie["intitule"] = "Fête du quartier, nouvelle"
    saisie["annonce_publique"] = "1"
    r = admin.post(f"/admin/rendez-vous/{ident}/modifier",
                   data={k: ("" if v is None else str(v)) for k, v in saisie.items()},
                   follow_redirects=False)
    assert r.status_code == 303
    relu = rendez_vous.lire(conn, ident)
    assert (relu["heure_debut"], relu["heure_fin"]) == ("20:10", "23:05")
    # Régulier : même règle.
    g, _ = _regulier(conn, lieu, jour=LUNDI, debut="19:50", fin="22:40")
    page = _main(admin.get(f"/admin/rendez-vous/reguliers/{g}").text)
    assert ("19:50", True) in _options(page, "heure_debut")
    assert ("22:40", True) in _options(page, "heure_fin")


def test_le_serveur_accepte_toujours_une_heure_a_la_minute(admin, conn, maintenant_fixe):
    lieu = _lieu(conn)
    r = admin.post("/admin/rendez-vous/nouveau", data={
        "date": (LUNDI + timedelta(days=3)).isoformat(), "heure_debut": "21:07",
        "heure_fin": "00:52", "id_lieu": str(lieu), "type": "soiree"}, follow_redirects=False)
    assert r.status_code == 303
    rdv = rendez_vous.lister(conn, depuis=LUNDI)[0]
    assert (rdv["heure_debut"], rdv["heure_fin"]) == ("21:07", "00:52")


def test_soiree_qui_passe_minuit(admin, conn, maintenant_fixe):
    lieu = _lieu(conn)
    r = admin.post("/admin/rendez-vous/reguliers/nouveau",
                   data=_saisie_regulier(lieu, heure_debut="21:00", heure_fin="01:30"),
                   follow_redirects=False)
    assert r.status_code == 303
    g = rendez_vous.lister_reguliers(conn)[0]
    assert g["heures_txt"] == "21h – 1h30 (le lendemain)"
    page = _main(admin.get(f"/admin/rendez-vous/reguliers/{g['id_regulier']}").text)
    assert ("01:30", True) in _options(page, "heure_fin")
    assert "Plus tôt que le début : le lendemain" in page


def test_heure_refusee_garde_l_erreur_liee(admin, conn, maintenant_fixe):
    lieu = _lieu(conn)
    r = admin.post("/admin/rendez-vous/nouveau", data={
        "date": (LUNDI + timedelta(days=3)).isoformat(), "heure_debut": "20:00",
        "heure_fin": "", "id_lieu": str(lieu), "type": "soiree"})
    assert r.status_code == 400
    page = _main(r.text)
    options = _options(page, "heure_fin")
    assert options[0] == ("", True) and len(options) == 97
    assert 'aria-describedby="heure_fin-aide heure_fin-erreur"' in page
    assert 'aria-invalid="true"' in page and 'id="heure_fin-erreur"' in page
