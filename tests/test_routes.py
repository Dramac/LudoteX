"""Tests d'intégration des routes (fiche + prêt/retour) via une base temporaire."""

import os
import re
from tests.conftest import CONFIRMER_ENVOI

import pytest

from app import admin_menu


@pytest.fixture
def client(tmp_path, monkeypatch):
    # Bases SQLite temporaires isolées par test (prêt + tournois, séparées).
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("TOURNOI_DATABASE_PATH", str(tmp_path / "tournoi.db"))
    monkeypatch.setenv("PLANNING_DATABASE_PATH", str(tmp_path / "planning.db"))
    from app import db
    from app.tournoi import db as tdb
    from app.planning import db as pdb

    monkeypatch.setattr(db, "get_database_path", lambda: tmp_path / "test.db")
    monkeypatch.setattr(tdb, "get_database_path", lambda: tmp_path / "tournoi.db")
    monkeypatch.setattr(pdb, "get_database_path", lambda: tmp_path / "planning.db")
    tdb.init_db()
    pdb.init_db()
    conn = db.get_connection()
    db.init_db(conn)
    conn.execute("INSERT INTO titres (reference_titre, nom) VALUES ('CATAN', 'Catan')")
    conn.execute("INSERT INTO exemplaires (id_exemplaire, reference_titre) VALUES ('001', 'CATAN')")
    conn.commit()
    conn.close()

    from fastapi.testclient import TestClient
    from app.main import app

    return TestClient(app)


def test_page_erreur_500(client, monkeypatch):
    # On force une erreur inattendue dans une route et on vérifie que l'app
    # renvoie la page 500 conviviale (et ne « plante » pas).
    from fastapi.testclient import TestClient

    from app import services
    from app.main import app

    def boum(*a, **k):
        raise RuntimeError("erreur simulée")

    monkeypatch.setattr(services, "lister_catalogue", boum)
    c = TestClient(app, raise_server_exceptions=False)
    r = c.get("/catalogue")
    assert r.status_code == 500
    assert "une erreur est survenue" in r.text.lower()


def test_aide_page(client):
    # Fiche B2 : la page s'intitule désormais « Aide » et sert de hub — le
    # titre « Mode d'emploi (bénévoles) » a disparu EN CONNAISSANCE DE CAUSE
    # (il promettait moins que ce que le site contient). L'assertion porte
    # donc sur le contenu, qui lui n'a pas bougé, plutôt que sur le titre.
    r = client.get("/aide")
    assert r.status_code == 200
    assert "<h1>Aide</h1>" in r.text
    for geste in ("Prêter un jeu", "Rendre un jeu", "Le re-prêter"):
        assert geste in r.text


def test_aide_hub_renvoie_vers_les_autres_pages_daide(client):
    # Fiche B2 point 1 : le hub doit mener aux autres pages d'aide.
    r = client.get("/aide")
    assert r.status_code == 200
    for cible in ("/tournoi/aide", "/planning/aide", "/rangement/aide"):
        assert f'href="{cible}"' in r.text, cible
    # L'ancre du contenu « prêt », conservée sur place (pas de sur-découpage
    # en /aide/pret : le volume ne le justifie pas).
    assert 'id="pret"' in r.text and 'href="#pret"' in r.text
    # Un visiteur ne se voit pas proposer l'aide d'administration.
    assert "/admin/aide" not in r.text


def test_convention_des_libelles_de_liens_daide():
    """
    Fiche B2 point 3 (convention gravée dans docs/ui-composants.md §12).

    Garde-fou sur la SOURCE des gabarits : un lien vers une page d'aide porte
    soit « ❓ Aide » (navigation), soit « Voir l'aide complète — <sujet> »
    (sortie d'un bloc .aide-inline).

    Trois familles sont exclues, volontairement et non par oubli :
    - le fragment du menu (`_menu.html`), dont les libellés viennent
      d'app/menu.py (« Aide », avec son icône rendue à part, muette) : le menu
      a sa propre convention, une icône et un mot par entrée ;
    - `aide.html`, le hub lui-même, dont les liens sont volontairement
      descriptifs (« Organiser un tournoi », « Ranger les boîtes ») — c'est ce
      que la fiche demande : dire ce qu'on trouve derrière, pas répéter
      « Aide » huit fois ;
    - `apropos.html`, où les libellés sont des mots au fil d'une phrase, pas
      des liens de navigation.
    """
    import pathlib
    import re

    dossier = pathlib.Path(__file__).resolve().parent.parent / "app" / "templates"
    exclus = {"aide.html", "apropos.html", "_menu.html"}
    # Capture le libellé d'un <a ...href="…/aide[#ancre]"…>LIBELLÉ</a>.
    motif = re.compile(r'<a[^>]*href="[^"]*/aide(?:#[^"]*)?"[^>]*>(.*?)</a>', re.S)

    fautifs = []
    for fichier in sorted(dossier.glob("*.html")):
        if fichier.name in exclus:
            continue
        for libelle in motif.findall(fichier.read_text(encoding="utf-8")):
            # Le libellé peut contenir du balisage (l'icône du tableau de bord
            # est dans un <span class="admin-icone">) : on compare le TEXTE.
            texte = " ".join(re.sub(r"<[^>]+>", " ", libelle).split())
            if texte == "❓ Aide" or texte.startswith("Voir l'aide complète — "):
                continue
            fautifs.append(f"{fichier.name}: {texte!r}")
    assert fautifs == []


def test_ecrans_larges_declarent_contenu_large():
    """
    GARDE-FOU de largeur (docs/ui-composants.md §17). `.contenu` est plafonné
    à 540 px pour toute l'application : sans `conteneur_extra`, ces écrans se
    retrouvent en colonne étroite sur un ordinateur — le même diagnostic a
    déjà été posé sept fois sur des pages différentes.

    Le test lit la SOURCE des gabarits plutôt que les pages rendues : deux de
    ces écrans demandent une session admin et un troisième un tournoi
    existant, alors que la propriété vérifiée est purement statique.
    """
    import pathlib

    dossier = pathlib.Path(__file__).resolve().parent.parent / "app" / "templates"
    attendus = [
        "tournoi_gerer.html",    # écran de gestion d'un tournoi
        "tournoi_liste.html",    # liste de travail des tournois
        "admin_jeton.html",      # tableau des appareils
        "admin_evenement.html",  # exception assumée (formulaire court)
        "aide.html",             # exception assumée (page de lecture)
        "rendez_vous.html",      # calendrier-liste public, grille de cartes (agenda-2)
        "catalogue.html",        # liste des jeux en grille sur ordinateur (grand-ecran-1)
    ]
    # Une page peut ajouter une classe à côté (`page-cibles`, série admin).
    manquants = [
        nom for nom in attendus
        if not re.search(r"\{% block conteneur_extra %\}[^{]*\bcontenu-large\b[^{]*\{% endblock %\}",
                         (dossier / nom).read_text(encoding="utf-8"))
    ]
    assert manquants == []


def test_menu_visiteur_contient_un_lien_aide(client):
    # Fiche B2 point 2 : un visiteur (sans cookie bénévole) doit pouvoir
    # atteindre l'aide depuis le menu, sur téléphone (panneau « Plus ») comme
    # sur ordinateur (menu à plat).
    from tests.outils_menu import menu
    r = client.get("/catalogue")
    assert r.status_code == 200
    m = menu(r.text)
    assert "/aide" in m.hrefs("plus")
    assert "/aide" in m.hrefs("large")


def test_aide_hub_montre_ladministration_a_un_admin(client, monkeypatch):
    # …mais un administrateur connecté, lui, y a accès depuis le hub.
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    r = client.get("/aide")
    assert r.status_code == 200
    assert 'href="/admin/aide"' in r.text


def test_apropos_page(client):
    r = client.get("/apropos")
    assert r.status_code == 200
    assert "À propos" in r.text
    assert "GPLv3" in r.text
    # L'adresse de contact et le texte de présentation sont désormais des
    # RÉGLAGES d'administration : sans valeur enregistrée, leurs sections
    # n'apparaissent pas du tout. Le mécanisme est testé dans
    # tests/test_apropos_reglages.py — jamais une adresse en dur ici.
    assert "mailto:" not in r.text
    # Topo des accès par niveau (visiteur / bénévole / admin).
    assert "Visiteur" in r.text
    assert "Bénévole" in r.text
    assert "Administrateur" in r.text
    from app.version import APP_VERSION
    assert APP_VERSION in r.text


def test_pied_de_page_affiche_la_version(client):
    # Le numéro de version est rappelé dans le pied de page de TOUTES les pages
    # (à côté de la licence), pour qu'un dépannage n'ait pas à passer par
    # /apropos ou /admin/supervision. Il vient d'`app/version.py`, le porteur
    # canonique — jamais recopié en dur dans un gabarit.
    from app.version import APP_VERSION

    for url in ("/", "/catalogue", "/aide"):
        r = client.get(url)
        assert r.status_code == 200, url
        assert "GPLv3" in r.text, url
        assert f"v{APP_VERSION}" in r.text, url


def test_apropos_mentionne_le_journal_dactivite(client):
    # docs/conception-journal.md §10 arbitrage 6 : une phrase disant qu'un
    # journal technique existe, sans donnée personnelle.
    r = client.get("/apropos")
    assert r.status_code == 200
    assert "journal d'activité" in r.text
    assert "identifiants d'appareil anonymes" in r.text


def test_apropos_nouveautes_version(client):
    # La page « À propos » affiche les nouveautés de la version courante,
    # lues depuis CHANGELOG.md (puces de la première section), + un lien vers
    # le journal complet.
    r = client.get("/apropos")
    assert r.status_code == 200
    assert "Nouveautés de cette version" in r.text
    assert "journal des versions" in r.text
    from app.version import nouveautes_recentes
    puces = nouveautes_recentes()
    assert puces, "le changelog devrait fournir au moins une puce"
    # La première puce de la version courante apparaît bien à l'écran, MISE EN
    # FORME (correctif 1.25.1) : texte échappé (apostrophes -> &#39;, &, < >…)
    # puis gras, italique et code rendus. On compare donc au rendu de
    # `puce_en_html`, jamais au texte brut du changelog — l'ancienne
    # comparaison au texte seulement échappé verrouillait les « ** » à l'écran.
    from app.version import puce_en_html
    assert str(puce_en_html(puces[0])) in r.text


def test_nouveautes_recentes_parsing(tmp_path, monkeypatch):
    # Ne lit que la PREMIÈRE section de version, sans le tiret, et s'arrête à
    # la suivante. Fichier absent -> liste vide (jamais d'erreur).
    from app import version
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(
        "# Journal\n\n## 2.0.0 — 2026-12-01\n\n- Nouveau A\n- Nouveau B\n\n"
        "## 1.0.0 — 2026-07-23\n\n- Ancien C\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(version, "_FICHIER_CHANGELOG", changelog)
    assert version.nouveautes_recentes() == ["Nouveau A", "Nouveau B"]
    monkeypatch.setattr(version, "_FICHIER_CHANGELOG", tmp_path / "absent.md")
    assert version.nouveautes_recentes() == []


def test_anti_double_soumission_script_present(client):
    # M3 : le script anti double-appui (base.html) est chargé sur TOUTES les
    # pages, pas seulement /pret -- couvre tous les formulaires du site.
    r = client.get("/catalogue")
    assert r.status_code == 200
    assert 'addEventListener("submit"' in r.text
    assert 'addEventListener("pageshow"' in r.text
    assert "Un instant…" in r.text
    # Ne désactive rien si un confirm() existant a refusé l'envoi.
    assert "e.defaultPrevented" in r.text


def test_anti_double_soumission_garde_la_valeur_du_bouton(client):
    # Désactiver un bouton PENDANT `submit` retire son name/value de l'envoi :
    # « Appliquer aux jeux cochés » s'appliquait alors à tout le filtre. La
    # désactivation est donc dans le setTimeout, la garde du second appui avant.
    script = client.get("/catalogue").text.split('addEventListener("submit"', 1)[1]
    script = script.split('addEventListener("pageshow"', 1)[0]
    avant, differe = script.split("setTimeout(", 1)
    assert ".disabled" not in avant
    assert "b.disabled = true" in differe
    assert "if (f.dataset.envoi) { e.preventDefault(); return; }" in avant


def test_accueil(client):
    # La racine sert la page d'accueil (plus de redirection vers /catalogue).
    r = client.get("/")
    assert r.status_code == 200
    # 1 exemplaire de test (Catan), disponible.
    assert "disponible" in r.text.lower()
    assert "/catalogue" in r.text and "/tournois" in r.text


def test_accueil_pluriel_jeux(client):
    # Avec plusieurs exemplaires disponibles, le pluriel de "jeu" est "jeux"
    # (pas "jeus" — faute corrigée, voir docs/idees-ux.md Q1).
    from app import db

    conn = db.get_connection()
    try:
        conn.execute(
            "INSERT INTO exemplaires (id_exemplaire, reference_titre) VALUES ('002', 'CATAN')"
        )
        conn.commit()
    finally:
        conn.close()
    r = client.get("/")
    assert "jeux" in r.text and "disponibles" in r.text
    assert "jeus" not in r.text.lower()


def test_accueil_tournoi_imminent(client):
    # Un tournoi publié commençant dans 30 min apparaît ; un autre dans 3 h non.
    from datetime import datetime, timedelta, timezone

    from app.tournoi import db as tdb
    from app.tournoi import services as ts

    conn = tdb.get_connection()
    try:
        proche = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat(timespec="seconds")
        loin = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat(timespec="seconds")
        idp = ts.creer_tournoi(conn, "Tournoi proche", date_heure=proche)
        ts.creer_tournoi(conn, "Tournoi lointain", date_heure=loin)
        ts.changer_etat(conn, idp, "inscriptions")
        conn.commit()
    finally:
        conn.close()
    r = client.get("/")
    assert "Tournoi proche" in r.text
    assert "Tournoi lointain" not in r.text


def test_accueil_bouton_tournois_garde_par_module(client):
    """
    Fiche A3 : le bouton « Tournois » de l'accueil doit disparaître si le
    module est désactivé — comme le fait déjà le pied de page/menu. Sans quoi
    la promesse de /admin/fonctionnalites n'est pas tenue sur la page la plus
    visible du site.
    """
    from app import db, modules

    conn = db.get_connection()
    modules.ecrire_etat_module(conn, "tournois", "desactive")
    conn.close()

    r = client.get("/")
    assert r.status_code == 200
    assert "/tournois" not in r.text
    assert "/tournoi/" not in r.text


def test_accueil_bouton_tournois_present_module_actif(client):
    # Non-régression : module à l'état par défaut ("tous"), le bouton reste.
    r = client.get("/")
    assert 'href="/tournois"' in r.text


def test_accueil_planning_non_calcule_si_module_tournois_desactive(client):
    """
    Fiche A3 : le vrai risque n'est pas seulement le bouton — c'est que
    l'accueil calculait ET affichait le planning/les tournois imminents même
    module désactivé, ce qui aurait proposé un planning cliquable vers une
    rubrique masquée.
    """
    from datetime import datetime, timedelta, timezone

    from app import db, modules
    from app.tournoi import db as tdb
    from app.tournoi import services as ts

    conn_t = tdb.get_connection()
    try:
        proche = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat(timespec="seconds")
        idp = ts.creer_tournoi(conn_t, "Tournoi masqué", date_heure=proche)
        ts.changer_etat(conn_t, idp, "inscriptions")
        conn_t.commit()
    finally:
        conn_t.close()

    conn = db.get_connection()
    modules.ecrire_etat_module(conn, "tournois", "desactive")
    conn.close()

    r = client.get("/")
    assert r.status_code == 200
    assert "Tournoi masqué" not in r.text
    assert "Ça commence bientôt" not in r.text
    assert "Planning des tournois" not in r.text


def test_menu_benevole_conditionnel(client, monkeypatch):
    from tests.outils_menu import menu
    monkeypatch.setenv("PRET_TOKEN", "jeton-menu-xyz")
    # Visiteur non activé : le menu PUBLIC est affiché (Catalogue, pas de Scanner).
    html_visiteur = client.get("/catalogue").text
    assert "/catalogue" in menu(html_visiteur).hrefs("barre")
    assert '/scanner' not in html_visiteur
    # Après activation du jeton bénévole : le menu BÉNÉVOLE prend le relais.
    client.get("/acces", params={"jeton": "jeton-menu-xyz"})
    html_benevole = client.get("/catalogue").text
    assert "/scanner" in menu(html_benevole).hrefs("barre")


def test_menu_deux_rendus_barre_et_large(client, monkeypatch):
    # Retour iPhone 13 mini (le menu prenait 3 lignes au-dessus du contenu),
    # puis série menu, lot 1 : sous 640 px, une barre fixe en bas dont la case
    # « Plus » est un <details> natif (sans JS) ; au-delà, le menu à plat. DEUX
    # rendus distincts, basculés en CSS — un seul <details> « forcé ouvert »
    # s'est révélé peu fiable sur ordinateur.
    monkeypatch.setenv("PRET_TOKEN", "jeton-menu-details")
    r = client.get("/catalogue")
    assert '<nav class="menu-large" aria-label="Menu principal">' in r.text
    assert '<nav class="barre" aria-label="Menu principal">' in r.text
    assert '<details class="plus">' in r.text
    # Les tuiles sont À L'INTÉRIEUR du <details>, après son <summary>.
    assert r.text.index('<details class="plus">') < r.text.index('class="plus-panneau"')
    # Ordre de lecture : titre, menu (large puis barre), contenu.
    assert (r.text.index('class="bandeau-titre"') < r.text.index('class="menu-large"')
            < r.text.index('class="barre"') < r.text.index('<main'))
    client.get("/acces", params={"jeton": "jeton-menu-details"})
    r2 = client.get("/catalogue")
    assert '<details class="plus">' in r2.text
    assert r2.text.count('href="/scanner"') == 2      # barre + menu large


def test_menu_lien_administration_si_connecte(client, monkeypatch):
    # Un administrateur connecté doit pouvoir revenir à /admin depuis le menu,
    # sur n'importe quelle page (pas seulement via le tableau de bord).
    from tests.outils_menu import menu
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    # Pas de session admin : aucun lien.
    r = client.get("/catalogue")
    assert "Administration" not in r.text
    # Session admin ouverte : le lien apparaît, dans les DEUX rendus du bandeau.
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    m = menu(client.get("/catalogue").text)
    assert "/admin" in m.hrefs("plus") and "/admin" in m.hrefs("large")
    # Après déconnexion, le lien disparaît de nouveau.
    client.get("/admin/logout")
    r3 = client.get("/catalogue")
    assert "Administration" not in r3.text


def test_catalogue_derniers_achats(client):
    from app import db
    conn = db.get_connection()
    conn.execute("UPDATE titres SET date_achat = '2021-03-04' WHERE reference_titre = 'CATAN'")
    conn.commit()
    conn.close()
    r = client.get("/catalogue")
    assert r.status_code == 200
    assert "Dernières acquisitions" in r.text and "04/03/2021" in r.text


def test_catalogue(client):
    r = client.get("/catalogue")
    assert r.status_code == 200
    assert "Catalogue" in r.text and "Catan" in r.text
    assert "1 / 1 dispo" in r.text or "1 jeu" in r.text


def test_catalogue_bouton_remonter(client):
    # M7 (docs/idees-ux.md) : bouton flottant qui ramène au panneau de
    # recherche (ancre pure CSS, pas de JS) -- 600 titres, un seul long
    # défilement sinon.
    r = client.get("/catalogue")
    assert 'id="haut"' in r.text
    assert '<a href="#haut" class="bouton-filtrer bouton-haut">↑ Recherche</a>' in r.text


def test_catalogue_pluriel_jeux(client):
    # Q2 : vrai pluriel (macro/global `pluriel`), pas de « jeu(x) » parenthésé.
    r = client.get("/catalogue")
    assert "1 jeu</p>" in r.text or "1 jeu<" in r.text
    assert "jeu(x)" not in r.text

    from app import db
    conn = db.get_connection()
    conn.execute("INSERT INTO titres (reference_titre, nom) VALUES ('7WONDERS', '7 Wonders')")
    conn.execute("INSERT INTO exemplaires (id_exemplaire, reference_titre) VALUES ('002', '7WONDERS')")
    conn.commit()
    conn.close()
    r2 = client.get("/catalogue")
    assert "2 jeux" in r2.text
    assert "jeu(x)" not in r2.text


def test_catalogue_recherche_par_nom(client):
    r = client.get("/catalogue", params={"q": "cat"})
    assert r.status_code == 200
    assert "Catan" in r.text


def test_catalogue_filtre_joueurs_exclut_hors_bornes(client):
    # Catan (jeu de test) n'a pas de bornes joueurs -> exclu si filtre joueurs actif
    r = client.get("/catalogue", params={"joueurs": "3"})
    assert r.status_code == 200
    assert "Catan" not in r.text


def test_catalogue_dispo_seulement_masque_titre_tout_sorti(client):
    # A4 : la case « disponibles seulement » masque un titre entièrement sorti.
    from app import db
    conn = db.get_connection()
    conn.execute("INSERT INTO titres (reference_titre, nom) VALUES ('7WONDERS', '7 Wonders')")
    conn.execute("INSERT INTO exemplaires (id_exemplaire, reference_titre) VALUES ('010', '7WONDERS')")
    conn.commit()
    conn.close()
    client.post("/pret/010/preter")

    r_sans = client.get("/catalogue")
    assert "7 Wonders" in r_sans.text

    r_avec = client.get("/catalogue", params={"dispo": "1"})
    assert r_avec.status_code == 200
    assert "7 Wonders" not in r_avec.text
    assert "Catan" in r_avec.text


def test_catalogue_dispo_seulement_puce_retrait_conserve_les_autres_filtres(client):
    # A4 : la puce de retrait du filtre dispo doit ramener à la liste
    # complète (ou conserver les autres filtres posés en même temps).
    from app import db
    from app import categories_jeu, services
    conn = db.get_connection()
    services.ecrire_categories_titre(conn, "CATAN", "Familial")
    conn.commit()
    conn.close()

    r = client.get("/catalogue", params={"categorie": "Familial", "dispo": "1"})
    assert r.status_code == 200
    assert "disponibles seulement" in r.text
    # puce dispo -> conserve la catégorie, sous sa CLÉ
    assert f"/catalogue?categorie={categories_jeu.cle('Familial')}" in r.text

    r_sans_dispo = client.get("/catalogue", params={"categorie": "Familial"})
    assert "Catan" in r_sans_dispo.text
    assert "disponibles seulement" not in r_sans_dispo.text


def test_catalogue_sans_parametre_dispo_non_regression(client):
    # A4 : sans le paramètre, le catalogue est identique à avant la fiche.
    r = client.get("/catalogue")
    assert r.status_code == 200
    assert "Catan" in r.text
    assert "disponibles seulement" not in r.text


def test_racine_sert_accueil(client):
    # La racine sert désormais la page d'accueil directement (plus de redirection).
    # Le nom affiché est celui du REPLI (`app.config.NOM_ASSOCIATION`) : la
    # fixture n'écrit pas la clé `asso_nom`, réglée depuis /admin/identite.
    from app.config import NOM_ASSOCIATION

    r = client.get("/", follow_redirects=False)
    assert r.status_code == 200
    assert NOM_ASSOCIATION in r.text


def test_stats_page(client, vieillir_prets):
    # Q9 : aucun prêt terminé -> « — » avec une info-bulle, pas « 0 min ».
    # Depuis le lot bilan-7b, l'infobulle porte aussi la définition de la
    # durée moyenne (`services.DEF_DUREE_MOYENNE`).
    r0 = client.get("/stats")
    assert 'title="Aucun prêt terminé sur la période. ' in r0.text
    assert "0 min" not in r0.text

    client.post("/pret/001/preter")          # un prêt pour alimenter les stats
    r = client.get("/stats")
    assert r.status_code == 200
    assert "Statistiques" in r.text
    assert "Catan" in r.text                 # apparaît dans le palmarès
    r2 = client.get("/stats", params={"tri": "exemplaire"})
    assert r2.status_code == 200
    assert "par exemplaire" in r2.text

    # Un prêt TERMINÉ : la durée moyenne est affichée sans info-bulle.
    # Le prêt est reculé d'une heure : rendu dans la foulée, il serait
    # requalifié en erreur de prêt et ne compterait plus.
    from app import db

    conn = db.get_connection()
    try:
        vieillir_prets(conn)
    finally:
        conn.close()
    client.post("/pret/001/rendre")
    from markupsafe import escape

    from app import services

    r3 = client.get("/stats")
    assert "Aucun prêt terminé sur la période" not in r3.text
    assert f'title="{escape(services.DEF_DUREE_MOYENNE)}"' in r3.text


def test_stats_alias_redirige(client):
    for chemin in ("/stat", "/statistique", "/statistiques"):
        r = client.get(chemin, follow_redirects=False)
        assert r.status_code == 307
        assert r.headers["location"].startswith("/stats")


def test_stats_filtre_periode(client):
    client.post("/pret/001/preter")
    # Période lointaine dans le passé -> aucun prêt.
    r = client.get("/stats", params={"debut": "2000-01-01T00:00",
                                     "fin": "2000-01-02T00:00"})
    assert r.status_code == 200
    assert "Aucun prêt sur la période." in r.text


def test_stats_exports(client):
    client.post("/pret/001/preter")
    x = client.get("/stats/export.xlsx")
    assert x.status_code == 200
    assert "spreadsheetml" in x.headers["content-type"]
    assert x.content[:2] == b"PK"            # un .xlsx est une archive ZIP
    p = client.get("/stats/export.pdf")
    assert p.status_code == 200
    assert p.headers["content-type"] == "application/pdf"
    assert p.content[:4] == b"%PDF"


def test_stats_pochette_cloisonnee(client, tmp_path, monkeypatch):
    """
    D5 volet 1 : le numéro de pochette (rattaché à une pièce d'identité,
    voir CLAUDE.md) ne doit apparaître sur /stats pour personne. Depuis le
    lot bilan-2, /stats est réservée aux bénévoles par défaut : un visiteur
    y est refusé. On la règle sur « tous » — état où elle est PUBLIQUE et où
    la règle compte le plus. Depuis le lot bilan-1, la liste des jeux sortis, seule à le
    montrer, est sur sa propre page bénévole (/sortis) : /stats ne porte plus
    de colonne « Pochette », même pour un bénévole activé. Sans jeton
    configuré, l'accès est en mode ouvert (tout le monde est "bénévole") :
    on configure un jeton pour sortir de ce mode.
    """
    monkeypatch.setenv("PRET_TOKEN", "jeton-stats-pochette-xyz")
    _set_module(tmp_path, "stats", "tous")
    # Le prêt est créé côté bénévole (activation requise pour POST /pret/*).
    client.get("/acces", params={"jeton": "jeton-stats-pochette-xyz"})
    client.post("/pret/001/preter")  # prêt en cours -> numero_pochette = 1

    # Visiteur non activé (on retire le cookie posé ci-dessus) : rien ne fuit.
    jeton_cookie = client.cookies.get("jeton_pret")
    client.cookies.delete("jeton_pret")
    r = client.get("/stats")
    assert r.status_code == 200
    # Ni l'en-tête de colonne...
    assert "Pochette" not in r.text
    # ...ni la valeur. Hors du comptoir heure par heure (lot bilan-4), de
    # « Pour les achats » (lot bilan-5) et de « Ce qui plaît » (lot bilan-6),
    # dont les tableaux portent des COMPTES (« 1 » prêt, « 1 » boîte, « 1 »
    # jeu) et jamais de numéro.
    hors_comptoir = re.sub(r'<section class="carte" id="(comptoir|achats|gouts)">.*?</section>',
                           "", r.text, flags=re.S)
    assert "<td>1</td>" not in hors_comptoir
    # Non-régression : le reste de la page (totaux, palmarès, tableau) est
    # inchangé.
    assert "Catan" in r.text
    # La section est partie, et le lien vers /sortis n'est pas rendu pour un
    # visiteur : il le mènerait à « accès réservé ».
    assert "Jeux actuellement sortis" not in r.text
    assert 'href="/sortis"' not in r.text

    # Bénévole activé : toujours aucune colonne sur /stats ; le numéro est
    # sur /sortis, avec le lien qui y mène.
    client.cookies.set("jeton_pret", jeton_cookie)
    r2 = client.get("/stats")
    hors_comptoir = re.sub(r'<section class="carte" id="(comptoir|achats|gouts)">.*?</section>',
                           "", r2.text, flags=re.S)
    assert "Pochette" not in r2.text and "<td>1</td>" not in hors_comptoir
    assert 'href="/sortis"' in r2.text
    assert "pochette <strong>1</strong>" in client.get("/sortis").text


def test_stats_detail_sans_colonne_emplacement(client, monkeypatch):
    """
    D5 volet 2 : la liste détaillée des prêts porte sur une PÉRIODE, donc
    essentiellement sur des prêts clos — dont le numéro est effacé à la
    clôture. La colonne a été retirée : une colonne toujours vide est pire
    que pas de colonne. Vrai même pour un bénévole activé.
    """
    monkeypatch.setenv("PRET_TOKEN", "jeton-detail-empl-xyz")
    client.get("/acces", params={"jeton": "jeton-detail-empl-xyz"})
    client.post("/pret/001/preter")
    client.post("/pret/001/rendre")          # prêt clos : numéro effacé

    r = client.get("/stats")
    assert r.status_code == 200
    detail = r.text.split('<details class="org-volet" id="detail">', 1)[1]
    assert "Pochette" not in detail
    # La section elle-même est bien rendue (non-régression). Le prêt rendu
    # dans la minute est une erreur de prêt, hors liste : jusqu'au lot
    # bilan-5, « Catan » n'était trouvé ici que par le palmarès des moins
    # prêtés, rendu plus bas que l'étiquette du PDF.
    assert "Aucun prêt sur la période." in detail


def test_stats_export_xlsx_sans_colonne_emplacement(client, tmp_path, monkeypatch):
    """
    D5 volet 2 : la colonne disparaît de la feuille « Détail », pour tout le
    monde — y compris un bénévole activé. Elle n'est plus cloisonnée par rôle
    (volet 1) : la donnée n'existe tout simplement plus sur des prêts clos.
    """
    from io import BytesIO

    from openpyxl import load_workbook

    monkeypatch.setenv("PRET_TOKEN", "jeton-export-xlsx-pochette-xyz")
    client.get("/acces", params={"jeton": "jeton-export-xlsx-pochette-xyz"})
    client.post("/pret/001/preter")

    def entetes_detail():
        x = client.get("/stats/export.xlsx")
        assert x.status_code == 200
        return [c.value for c in load_workbook(BytesIO(x.content))["Détail"][1]]

    # Bénévole activé...
    assert "N° emplacement" not in entetes_detail()
    assert "Durée" in entetes_detail()          # les autres colonnes restent
    # ...et visiteur, sur des statistiques rendues publiques (bilan-2 : sinon
    # il est refusé) : depuis le lot bilan-7b, il n'a plus de feuille
    # « Détail » du tout (réservée aux bénévoles, comme sur la page).
    _set_module(tmp_path, "stats", "tous")
    client.cookies.delete("jeton_pret")
    x = client.get("/stats/export.xlsx")
    assert x.status_code == 200
    assert "Détail" not in load_workbook(BytesIO(x.content)).sheetnames


def test_stats_export_pdf_sans_colonne_emplacement(client, tmp_path, monkeypatch):
    """
    D5 volet 2 : idem sur l'export PDF. Le texte du PDF est lu par
    `tests/outils_pdf.py` (lot bilan-7b) : ses flux sont compressés.
    """
    from tests.outils_pdf import texte_pdf

    monkeypatch.setenv("PRET_TOKEN", "jeton-export-pdf-pochette-xyz")
    client.get("/acces", params={"jeton": "jeton-export-pdf-pochette-xyz"})
    client.post("/pret/001/preter")

    # Bénévole activé : plus de colonne emplacement, mais le tableau est bien là.
    r = client.get("/stats/export.pdf", params=[("sections", "detail")])
    assert r.status_code == 200
    texte = texte_pdf(r.content)
    assert "Détail des prêts (1)" in texte and "Jeu Ex. Sortie Retour Durée" in texte
    assert "Empl." not in texte

    # Visiteur, statistiques rendues publiques (bilan-2) : depuis le lot
    # bilan-7b, le détail ne sort pas du tout, même demandé dans l'URL ; il
    # reçoit le bilan public.
    _set_module(tmp_path, "stats", "tous")
    client.cookies.delete("jeton_pret")
    r2 = client.get("/stats/export.pdf", params=[("sections", "detail")])
    assert r2.status_code == 200
    texte2 = texte_pdf(r2.content)
    assert "Détail des prêts" not in texte2 and "Synthèse" in texte2


def test_url_inconnue_page_conviviale(client):
    """
    A2 : une adresse ne correspondant à aucune route renvoyait
    `{"detail": "Not Found"}` en JSON brut — seul endroit du site où
    l'utilisateur voyait sortir de la technique, et cul-de-sac total.
    """
    r = client.get("/url-qui-nexiste-pas")
    assert r.status_code == 404
    assert "text/html" in r.headers["content-type"]
    # Plus de charge JSON brute (le mot « detail » seul ne suffit pas comme
    # test : le menu du bandeau contient un <details>).
    assert '{"detail"' not in r.text
    assert "introuvable" in r.text.lower()
    assert 'href="/catalogue"' in r.text   # de quoi repartir


def test_url_inconnue_non_regression_404_metier(client):
    """
    Les 404 MÉTIER gardent leur message spécifique : elles retournent leur
    gabarit avec status 404 au lieu de lever une HTTPException, donc ne
    passent pas par le nouveau gestionnaire.
    """
    r = client.get("/jeu/inconnu")
    assert r.status_code == 404
    assert "Exemplaire inconnu" in r.text
    assert "Page introuvable" not in r.text


def test_url_inconnue_non_regression_module_desactive(client):
    """Un module désactivé garde sa propre page, pas la 404 générique."""
    from app import db, modules

    conn = db.get_connection()
    modules.ecrire_etat_module(conn, "stats", "desactive")
    conn.close()

    r = client.get("/stats")
    assert r.status_code == 404
    assert "Page introuvable" not in r.text


def test_methode_non_autorisee_page_conviviale(client):
    """
    ROB-04 : tout code HORS 403/404 retombait sur le gestionnaire par défaut
    de FastAPI, donc sortait en `{"detail": …}`. Le cas atteignable est le 405
    — un favori posé sur l'URL d'une ACTION (ici « rendre »), qui n'accepte
    que POST. Le contrôle de méthode a lieu au ROUTAGE, avant les dépendances :
    inutile d'activer le jeton bénévole pour l'atteindre.
    """
    r = client.get("/pret/001/rendre")
    assert r.status_code == 405                     # sémantique inchangée
    assert "text/html" in r.headers["content-type"]
    assert '{"detail"' not in r.text
    # Une explication qui parle du geste, pas « Method Not Allowed ».
    assert "ne s" in r.text and "ouvre pas directement" in r.text
    assert 'href="/catalogue"' in r.text            # de quoi repartir


def test_code_http_sans_gabarit_dedie_reste_du_html(client):
    """
    Le repli est GÉNÉRIQUE, pas une liste de codes à tenir à jour : un code
    sans entrée dans `_MESSAGES_HTTP` doit quand même sortir en HTML. Sans ce
    test, restreindre le gestionnaire au seul 405 passerait inaperçu.

    Aucune route de l'application ne lève ce genre de code (les seules
    `HTTPException` du dépôt sont des 403) : on le provoque donc directement
    sur le gestionnaire.
    """
    from starlette.exceptions import HTTPException as StarletteHTTPException
    from starlette.routing import Route

    from app.main import app as application

    async def _lever(request):
        raise StarletteHTTPException(status_code=418)

    application.router.routes.append(Route("/_test-418", _lever, methods=["GET"]))
    try:
        r = client.get("/_test-418")
    finally:
        application.router.routes.pop()

    assert r.status_code == 418
    assert "text/html" in r.headers["content-type"]
    assert '{"detail"' not in r.text


def test_fiche_sorties_de_page_visiteur(client, monkeypatch):
    """
    A1 : la fiche est la cible des 703 QR et était un cul-de-sac. Un visiteur
    doit pouvoir repartir (catalogue, catégorie) — et ne jamais voir de lien
    vers l'écran de prêt.
    """
    monkeypatch.setenv("PRET_TOKEN", "jeton-fiche-a1-xyz")   # sortir du mode ouvert
    from app import db

    from app import categories_jeu, services
    from urllib.parse import quote_plus

    conn = db.get_connection()
    services.ecrire_categories_titre(conn, "CATAN", "Jeu de plateau")
    conn.commit()
    conn.close()

    r = client.get("/jeu/001")
    assert r.status_code == 200
    assert 'href="/catalogue"' in r.text
    assert f"/catalogue?categorie={quote_plus(categories_jeu.cle('Jeu de plateau'))}" in r.text
    assert "/pret/" not in r.text


def test_fiche_bouton_pret_pour_le_benevole(client, monkeypatch):
    """
    A1, le correctif critique : quand la caméra embarquée refuse de démarrer,
    le bénévole scanne avec l'appareil photo natif et atterrit sur /jeu/<id>.
    Il doit atteindre l'écran de prêt en un tap, sans repasser par /scanner.
    """
    monkeypatch.setenv("PRET_TOKEN", "jeton-fiche-a1-benevole-xyz")
    client.get("/acces", params={"jeton": "jeton-fiche-a1-benevole-xyz"})

    r = client.get("/jeu/001")
    assert r.status_code == 200
    assert 'href="/pret/001"' in r.text
    # Les sorties de page restent présentes pour lui aussi.
    assert 'href="/catalogue"' in r.text


def test_fiche_sans_categorie_pas_de_lien_vide(client, monkeypatch):
    """Sans catégorie renseignée, pas de lien de filtre vide (jamais de « None »)."""
    monkeypatch.setenv("PRET_TOKEN", "jeton-fiche-a1-sans-cat-xyz")
    r = client.get("/jeu/001")          # la fixture ne pose pas de catégorie
    assert r.status_code == 200
    assert "categorie=" not in r.text
    assert 'href="/catalogue"' in r.text


def test_fiche_jeu_tout_sorti_propose_le_lien_disponibles(client):
    """
    A1 point 3 (débloqué par A4) : un jeu totalement sorti renvoie vers les
    jeux DISPONIBLES de sa catégorie plutôt que vers « les autres jeux »
    (qui pourraient être tout aussi sortis) — un seul lien de catégorie,
    jamais les deux en doublon.
    """
    from app import db
    from app import categories_jeu, services
    conn = db.get_connection()
    services.ecrire_categories_titre(conn, "CATAN", "Familial")
    conn.commit()
    conn.close()
    client.post("/pret/001/preter")   # seul exemplaire du titre -> tout sorti

    r = client.get("/jeu/001")
    assert r.status_code == 200
    assert f"/catalogue?categorie={categories_jeu.cle('Familial')}&amp;dispo=1" in r.text
    assert "Voir les jeux disponibles" in r.text
    assert "Voir les autres jeux" not in r.text


def test_fiche_jeu_disponible_garde_le_lien_categorie_sans_filtre(client):
    """Non-régression : un jeu encore disponible garde le lien de catégorie
    d'origine (sans filtre dispo)."""
    from app import db
    from app import categories_jeu, services
    conn = db.get_connection()
    services.ecrire_categories_titre(conn, "CATAN", "Familial")
    conn.commit()
    conn.close()

    r = client.get("/jeu/001")
    assert r.status_code == 200
    assert f"/catalogue?categorie={categories_jeu.cle('Familial')}" in r.text
    assert "dispo=1" not in r.text
    assert "Voir les autres jeux" in r.text


def test_fiche_publique(client):
    r = client.get("/jeu/001")
    assert r.status_code == 200
    assert "Catan" in r.text
    assert "Disponible" in r.text
    # Q5 : titre d'onglet cohérent avec les autres pages (« <jeu> — asso »).
    from app.config import NOM_ASSOCIATION

    assert f"<title>Catan — {NOM_ASSOCIATION}</title>" in r.text


def test_fiche_inconnue(client):
    r = client.get("/jeu/999")
    assert r.status_code == 404
    assert "inconnu" in r.text.lower()


def test_auth_protege_pret_et_scanner(client, monkeypatch):
    monkeypatch.setenv("PRET_TOKEN", "jeton-test-secret-32-caracteres")

    # Sans cookie : écrans bénévole refusés (403), mais public accessible.
    assert client.get("/pret/001").status_code == 403
    assert client.get("/scanner").status_code == 403
    assert client.get("/catalogue").status_code == 200
    assert client.get("/jeu/001").status_code == 200

    # Lien d'activation invalide : pas d'accès.
    assert client.get("/acces", params={"jeton": "mauvais"}).status_code == 403

    # Activation correcte : pose le cookie, puis accès autorisé.
    r = client.get("/acces", params={"jeton": "jeton-test-secret-32-caracteres"},
                   follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/scanner"
    assert client.get("/scanner").status_code == 200
    assert client.get("/pret/001").status_code == 200


def test_admin_login_autofocus(client, monkeypatch):
    # Q10 : le champ mot de passe reçoit le focus automatiquement.
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    r = client.get("/admin")
    # Forme relâchée depuis lot-12-pré-production : la balise porte désormais,
    # après un refus, le lien vers le message (voir tests/test_accessibilite.py).
    assert re.search(r'<input type="password" id="mot_de_passe" name="mot_de_passe" autofocus\b',
                     r.text)


def test_favicon_carre(client):
    # Q11 : favicons PNG carrés référencés (plus le JPEG d'origine, mal cadré
    # en petit) et effectivement servis.
    #
    # Les icônes ne sont plus servies par le montage /static mais par la route
    # /image/* (app/routes/images.py) : une association peut déposer les
    # siennes depuis /admin/identite, et elles vivent alors dans data/, hors du
    # dépôt. Le paramètre `?v=` change quand l'image change. Ce qui est
    # RÉELLEMENT servi par cette route (fichier déposé ou de repli) est couvert
    # par tests/test_logo.py ; ici on ne vérifie que le référencement.
    r = client.get("/catalogue")
    entete = r.text.split("<body", 1)[0]
    assert 'href="/image/favicon-192.png?v=' in entete
    assert 'href="/image/favicon-512.png?v=' in entete
    assert ".jpg" not in entete and ".jpeg" not in entete  # plus aucune icône JPEG dans <head>
    for nom in ("favicon-192.png", "favicon-512.png"):
        rf = client.get(f"/image/{nom}")
        assert rf.status_code == 200
        assert rf.headers["content-type"] == "image/png"


def test_admin_login_et_creation_jeu(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")

    # Sans session : accès admin redirige vers la connexion.
    r = client.get("/admin/jeu-nouveau", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin"

    # Mauvais mot de passe -> refus.
    assert client.post("/admin/login", data={"mot_de_passe": "faux"}).status_code == 403

    # Bon mot de passe -> session ouverte (cookie conservé par le client).
    r2 = client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"},
                     follow_redirects=False)
    assert r2.status_code == 303

    # Création d'un jeu -> redirige vers sa fiche admin (id auto, préfixe A).
    r3 = client.post("/admin/jeu-nouveau", data={"nom": "Jeu Test Admin",
                     "type_jeu": "Extension", "categorie": "Cartes",
                     "nb_joueurs_min": "2", "nb_joueurs_max": "5",
                     "age_min": "8", "duree_min": "20"},
                     follow_redirects=False)
    assert r3.status_code == 303
    ref = r3.headers["location"].rsplit("/", 1)[-1]
    assert ref == "JEU_TEST_ADMIN"

    # La fiche admin affiche un exemplaire à id auto (A0001), le type, l'étiquette.
    fiche = client.get("/admin/jeu/" + ref)
    assert fiche.status_code == 200 and "A0001" in fiche.text
    assert "Extension" in fiche.text
    # La fiche publique affiche aussi le type.
    assert "Extension" in client.get("/jeu/A0001").text
    png = client.get("/admin/etiquette/A0001.png")
    assert png.status_code == 200 and png.headers["content-type"] == "image/png"


def test_admin_cloture_prets(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/pret/001/preter")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    r = client.post("/admin/cloturer-prets", data={"confirmation": "oui"})
    assert r.status_code == 200 and "clôturé" in r.text
    # L'exemplaire est de nouveau disponible.
    assert "Disponible" in client.get("/pret/001").text


def test_admin_accede_au_pret(client, monkeypatch):
    monkeypatch.setenv("PRET_TOKEN", "jeton-benevole-xyz")
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    # Sans jeton ni session admin : écrans bénévole refusés.
    assert client.get("/scanner").status_code == 403
    assert client.get("/pret/001").status_code == 403
    # Connexion admin -> accès direct au scanner et au prêt (sans activer le jeton).
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    assert client.get("/scanner").status_code == 200
    assert client.get("/pret/001").status_code == 200


def test_admin_donnees_import_export(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})

    # Page + export CSV / Excel.
    assert client.get("/admin/donnees").status_code == 200
    csv = client.get("/admin/donnees/export.csv")
    assert csv.status_code == 200 and "text/csv" in csv.headers["content-type"]
    assert "Code jeu" in csv.text and "Catan" in csv.text
    xlsx = client.get("/admin/donnees/export.xlsx")
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK"

    # Import d'un CSV téléversé -> nouveau jeu créé.
    contenu = "Code jeu;Nom jeu;Type\n900;Jeu Importé;Jeu\n".encode("utf-8")
    r = client.post("/admin/donnees/import",
                    data=CONFIRMER_ENVOI,
                    files={"fichier": ("cat.csv", contenu, "text/csv")})
    assert r.status_code == 200 and "Import réussi" in r.text
    assert client.get("/jeu/900").status_code == 200

    # M9 (docs/idees-ux.md), puis lot admin-8 : la confirmation de
    # restauration n'est plus un confirm() mais une case du formulaire, qui
    # dit l'action et sa porte de sortie (le filet mis de côté).
    page = client.get("/admin/donnees").text
    assert "Je remplace toutes les données par cette sauvegarde" in page
    assert "mis de côté sur le serveur" in page


def test_confirmations_reformulees_m9(client, monkeypatch):
    # M9 (docs/idees-ux.md) : quelques confirm() trop techniques réécrits sur
    # le patron « Action ? + conséquence principale + porte de sortie », sans
    # détails techniques énumérés (états internes, listes de tables...).
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    # Lot admin-1 : le confirm() de la clôture devient une page de
    # confirmation, qui reprend chaque phrase de l'ancien texte.
    dashboard = client.get("/admin").text
    assert "return confirm(" not in dashboard.split("<main")[1].split("</main>")[0]
    page = " ".join(client.get("/admin/cloturer-prets").text.split())
    assert ("Tous les prêts et sorties en cours seront clôturés : tout redeviendra "
            "disponible, <strong>sans rien perdre de l'historique</strong>.") in page
    assert "Les annonces de l'écran de salle seront effacées." in page
    # L'ancienne formulation technique (parenthèse) a bien disparu.
    assert "L'historique et les statistiques sont conservés." not in page


def test_admin_etiquettes_lot(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})

    page = client.get("/admin/etiquettes")
    # Lot admin-6 : le titre est l'entrée du menu, lue à son domicile.
    from app import admin_menu
    assert page.status_code == 200 and f"<h1>{admin_menu.ENTREES['etiquettes'].libelle}</h1>" in page.text
    # Lot 3c : sans logo déposé, un rappel explicite (le cadre « LOGO » a
    # disparu des étiquettes elles-mêmes — voir app/etiquettes.py::charger_logo).
    assert "meeple LudoteX" in page.text
    assert 'href="/admin/identite"' in page.text

    # Sélection vide -> message, jamais d'erreur.
    vide = client.post("/admin/etiquettes/pdf", data={})
    assert vide.status_code == 200 and "au moins un jeu" in vide.text

    # Génération PDF couleur pour un jeu (toutes ses boîtes).
    pdf = client.post("/admin/etiquettes/pdf",
                      data={"references": "CATAN", "colonnes": "2", "lignes": "8"})
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content[:4] == b"%PDF"

    # Marges absurdes (> largeur A4) -> message clair (pas d'erreur 500).
    big = client.post("/admin/etiquettes/pdf",
                      data={"references": "CATAN", "marge_gauche": "300"})
    assert big.status_code == 200 and "marges" in big.text.lower()


def test_admin_etiquettes_alerte_disparait_avec_un_logo_depose(client, monkeypatch):
    """
    Suite de test_admin_etiquettes_lot : le rappel n'a de sens QUE tant que
    rien n'est déposé (`app.logo.logo_regle`, même fonction que sur
    /admin/identite).
    """
    import io

    from PIL import Image

    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})

    tampon = io.BytesIO()
    Image.new("RGB", (100, 100), (10, 20, 30)).save(tampon, format="PNG")
    client.post(
        "/admin/identite",
        data={"nom_association": "", "presentation": "", "contact": "",
              "depot_url": "", "couleur": ""},
        files={"logo_fichier": ("logo.png", tampon.getvalue(), "image/png")},
    )

    page = client.get("/admin/etiquettes")
    assert page.status_code == 200
    assert "meeple LudoteX" not in page.text


def test_admin_supervision(client, monkeypatch):
    # Sans session : redirection vers la connexion (page en lecture seule aussi protégée).
    r = client.get("/admin/supervision", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin"

    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    r2 = client.get("/admin/supervision")
    assert r2.status_code == 200
    # Les 5 sections attendues.
    assert "Bases de données" in r2.text
    assert "Espace disque" in r2.text
    assert "Sauvegarde" in r2.text
    assert "Jeton bénévole" in r2.text
    assert "Version déployée" in r2.text
    # Les 3 bases sont bien listées (chemins de test isolés).
    assert "Prêt de jeux" in r2.text
    assert "Tournois" in r2.text
    assert "Planning bénévole" in r2.text
    # Retour terrain : pastille d'état compacte (badge, même famille que les
    # badges dispo/sorti du catalogue), pas la grande bannière .resultat
    # (disproportionnée dans une cellule de tableau).
    assert '<span class="badge badge-ok">Ok</span>' in r2.text
    assert "Présente" not in r2.text


def test_admin_table_css_responsive(client):
    # Retour terrain : le tableau "Bases de données" de /admin/supervision
    # débordait à droite sur iPhone (.admin-table n'avait aucune règle CSS,
    # largeur au contenu du navigateur). Vérifie que la règle existe bien.
    # Depuis S1 (docs/ui-composants.md §9), .detail et .admin-table partagent
    # les mêmes règles (même composant, deux noms) : la sélection couvre
    # les deux classes plutôt que .admin-table isolée.
    r = client.get("/static/css/style.css")
    assert r.status_code == 200
    assert ".admin-table { width: 100%;" in r.text or ".detail, .admin-table { width: 100%;" in r.text
    assert "vertical-align: top; word-break: break-word;" in r.text


def test_pas_de_bouton_sans_variante(client):
    # S1 (docs/ui-composants.md) : .bouton seul n'a pas de couleur de fond
    # (seules .bouton-principal/.bouton-secondaire en définissent une) — un
    # bouton avec la seule classe "bouton" s'affiche donc avec un texte blanc
    # sur le gris par défaut du navigateur, peu ou pas lisible. Garde-fou
    # contre la réintroduction de ce défaut (trouvé et corrigé sur 7 boutons
    # du module planning + module_desactive.html + admin_fonctionnalites.html).
    import pathlib

    templates = pathlib.Path(__file__).resolve().parent.parent / "app" / "templates"
    fautifs = []
    for fichier in templates.glob("*.html"):
        if 'class="bouton"' in fichier.read_text(encoding="utf-8"):
            fautifs.append(fichier.name)
    assert fautifs == []


def test_confirmations_definitives_en_rouge(client):
    # Tranché par Simon le 2026-12-04 (série admin) : le bouton qui exécute un
    # geste définitif, sur sa page de confirmation, est rouge (§ 2 quinquies de
    # docs/ui-composants.md). La fusion de jeux demandés, qui n'efface rien,
    # reste verte : son gabarit choisit selon le geste.
    import pathlib

    templates = pathlib.Path(__file__).resolve().parent.parent / "app" / "templates"
    for nom in ("admin_cloturer.html", "admin_edition_supprimer.html",
                "admin_supprimer_entree.html", "admin_palmares_purger.html",
                "admin_interne_purger.html", "programme_supprimer.html",
                "tournoi_supprimer.html", "admin_jeux_demandes_confirmer.html",
                # Lot admin-5 : le rattachement supprime le jeu vidé ;
                # l'effacement des lettres ne se défait qu'en reclassant.
                "admin_rattacher.html", "admin_lettres_effacer.html",
                # Lot admin-9 : « Réactiver » recrée les dates d'un régulier,
                # pas les emplacements ajoutés ni les valises de ces soirs.
                "admin_rendez_vous_regulier_archiver.html"):
        texte = (templates / nom).read_text(encoding="utf-8")
        assert "bouton-danger" in texte, nom
    assert "else 'bouton-danger'" in (templates / "admin_jeux_demandes_confirmer.html").read_text(encoding="utf-8")
    css = client.get("/static/css/style.css").text
    assert ".bouton-danger { background: var(--rouge); }" in css


def test_bouton_disabled_css(client):
    # Composant générique ajouté avec le correctif ci-dessus (voir
    # docs/ui-composants.md §10) : un bouton désactivé doit être grisé sans
    # recourir à un style inline propre à chaque gabarit.
    r = client.get("/static/css/style.css")
    assert r.status_code == 200
    assert ".bouton:disabled" in r.text


def test_admin_dashboard_supervision_embarquee(client, monkeypatch):
    # Le tableau de bord résume l'état du serveur (lot admin-1 : un résumé
    # lisible sur téléphone, à la place de la colonne masquée sous 900 px) et
    # renvoie à la page de supervision pour le détail.
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    r = client.get("/admin")
    assert r.status_code == 200
    assert "État du serveur" in r.text
    assert 'href="/admin/supervision"' in r.text
    for ligne in ("Sauvegarde", "Disque", "Bases", "Accès bénévole", "Version"):
        assert f"<span>{ligne}</span>" in r.text
    # Les tuiles par thème (app/admin_menu.py) : « Jeux et boîtes » en tête.
    assert admin_menu.GROUPES[0][0] in r.text.replace("&#39;", "'")
    assert 'href="/admin/etiquettes"' in r.text
    # Le résumé reste après la clôture des prêts (rendu via le même helper
    # que la connexion).
    r2 = client.post("/admin/cloturer-prets", data={"confirmation": "oui"})
    assert r2.status_code == 200 and "État du serveur" in r2.text
    # La page de supervision garde le détail.
    assert "Bases de données" in client.get("/admin/supervision").text


def test_admin_aide_exige_la_session_admin(client):
    # Fiche C1 : comme TOUTES les routes admin, l'accès non authentifié
    # REDIRIGE vers la page de connexion (motif `_garde`), et ne renvoie pas
    # un 403 comme le font les écrans bénévole protégés par le jeton.
    r = client.get("/admin/aide", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/admin"


def test_admin_aide_contient_les_quatre_sections(client, monkeypatch):
    # Fiche C1 : plan arbitré = 4 sections par moment de la vie de
    # l'événement, dans cet ordre, sans index alphabétique des écrans.
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})

    r = client.get("/admin/aide")
    assert r.status_code == 200
    for ancre, titre in (
        ("avant", "Avant l'événement"),
        ("pendant", "Pendant l'événement"),
        ("apres", "Après l'événement"),
        ("probleme", "En cas de problème"),
    ):
        assert f'id="{ancre}"' in r.text
        assert titre in r.text
    # Ordre des sections (le parcours structure la page, pas l'inventaire).
    positions = [r.text.index(f'id="{a}"') for a in ("avant", "pendant", "apres", "probleme")]
    assert positions == sorted(positions)

    # Aucune exploitation serveur ici : elle reste dans docs/deploiement.md.
    for interdit in ("systemctl", "nginx", "certbot", "sudo ", "journalctl", "ssh "):
        assert interdit not in r.text.lower()


def test_admin_dashboard_lien_vers_aide(client, monkeypatch):
    # Fiche C1 point 2 : entrée « ❓ Aide » dans le groupe Configuration du
    # tableau de bord (convention de libellé de la fiche B2).
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    r = client.get("/admin")
    assert r.status_code == 200
    assert 'href="/admin/aide"' in r.text
    assert "❓" in r.text


def test_ecrans_a_risque_portent_un_bloc_aide_inline(client, monkeypatch):
    # Fiche C1 point 3 : les 4 écrans dont une action est irréversible ou
    # lourde de conséquences portent un bloc .aide-inline renvoyant vers
    # l'ancre correspondante de /admin/aide.
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})

    aide = client.get("/admin/aide")
    assert aide.status_code == 200
    # Lot admin-3 : l'aide de /admin/jeton vit dans la zone « Actions
    # définitives », qui n'existe que s'il y a un jeton à réinitialiser.
    client.post("/admin/jeton/reinitialiser", data={"confirmation": "oui"})

    ecrans = {
        "/admin/donnees": "probleme-restauration",
        "/admin/jeton": "probleme-jeton",
        "/admin/fonctionnalites": "probleme-module",
        "/planning/admin": "avant-planning",
    }
    for url, ancre in ecrans.items():
        r = client.get(url)
        assert r.status_code == 200, url
        assert 'class="aide-inline"' in r.text, url
        assert f'href="/admin/aide#{ancre}"' in r.text, url
        # L'ancre visée doit EXISTER dans la page d'aide : garde-fou contre un
        # lien mort si les titres de /admin/aide sont réorganisés plus tard.
        assert f'id="{ancre}"' in aide.text, ancre


def test_formation_mode_inactif_par_defaut(client, monkeypatch):
    # Sans MODE_FORMATION : aucun bandeau, aucun filigrane, aucun bouton reset,
    # aucun lien (FORMATION_URL absente), route de reset fermée (404).
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})

    r_public = client.get("/catalogue")
    assert "SITE DE FORMATION" not in r_public.text
    assert "mode-formation" not in r_public.text

    r_admin = client.get("/admin")
    assert "SITE DE FORMATION" not in r_admin.text
    assert "Réinitialiser les données de formation" not in r_admin.text
    # Le LIEN vers le site de formation, pas la simple présence des mots : le
    # bloc de supervision du tableau de bord affiche le résumé du fichier
    # VERSION, qui parle librement de ce qu'apporte la version déployée et a
    # déjà contenu « Site de formation » (v1.8.0).
    assert 'title="Ouvrir le site de formation"' not in r_admin.text

    assert client.post("/admin/formation/reinitialiser", data={"confirmation": "oui"}).status_code == 404


def test_formation_mode_actif(client, monkeypatch):
    # Bandeau + filigrane injectés via les globals Jinja (comme app.config au
    # démarrage réel) ; MODE_FORMATION revérifié côté route admin.
    from app.routes import admin as admin_routes
    from app.templating import templates

    monkeypatch.setattr(admin_routes, "MODE_FORMATION", True)
    monkeypatch.setitem(templates.env.globals, "mode_formation", True)

    # Page publique.
    r_public = client.get("/catalogue")
    assert "SITE DE FORMATION" in r_public.text
    assert "mode-formation" in r_public.text

    # Page bénévole (mode ouvert par défaut dans la fixture : pas de jeton requis).
    r_scanner = client.get("/scanner")
    assert "SITE DE FORMATION" in r_scanner.text

    # Page admin : bandeau + bouton de réinitialisation visible.
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    r_admin = client.get("/admin")
    assert "SITE DE FORMATION" in r_admin.text
    assert 'href="/admin/formation/reinitialiser"' in r_admin.text
    assert "return confirm(" not in r_admin.text.split("<main")[1].split("</main>")[0]
    # M9 (docs/idees-ux.md), puis lot admin-1 : la confirmation est une page,
    # qui garde la phrase sur ce qui sera perdu.
    confirmation = client.get("/admin/formation/reinitialiser").text
    assert "Tout ce qui a été modifié pendant cette session sera perdu." in confirmation
    assert "(jeux, prêts, tournoi)" not in confirmation

    # Bouton fonctionnel : vide + repeuple les bases de l'instance courante.
    # On force le repli sur la liste de noms intégrée (source catalogue absente)
    # pour un test déterministe, sans lire le vrai catalogue du dépôt.
    monkeypatch.setenv("FORMATION_SOURCE_DB", "/formation-source-inexistante.db")
    r_reset = client.post("/admin/formation/reinitialiser", data={"confirmation": "oui"})
    assert r_reset.status_code == 200
    assert "réinitialisées" in r_reset.text
    # Compteurs annoncés dans le message (jeux + tournois multiples + planning).
    assert "60 jeux" in r_reset.text
    assert "10 tournois" in r_reset.text
    catalogue = client.get("/catalogue")
    assert catalogue.status_code == 200
    # L'exemplaire de la fixture (Catan, id 001) a bien été effacé : les jeux de
    # formation reçoivent des id AUTO préfixés « A », jamais « 001 ».
    assert "/jeu/001" not in catalogue.text


def test_formation_lien_admin_production(client, monkeypatch):
    # Instance de PRODUCTION (MODE_FORMATION inactif) : le lien admin
    # n'apparaît que si FORMATION_URL est définie.
    from app.templating import templates

    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})

    monkeypatch.setitem(templates.env.globals, "formation_url", "https://formation.example.fr")
    r = client.get("/admin")
    assert 'href="https://formation.example.fr"' in r.text
    assert "Site de formation" in r.text


def test_admin_changement_mdp(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "initial-123")
    client.post("/admin/login", data={"mot_de_passe": "initial-123"})
    # Mauvaise confirmation -> pas de changement.
    r = client.post("/admin/motdepasse", data={"ancien": "initial-123",
                    "nouveau": "nouveau-456", "confirmation": "xxx"})
    assert "ne correspond pas" in r.text
    # Changement correct.
    r2 = client.post("/admin/motdepasse", data={"ancien": "initial-123",
                     "nouveau": "nouveau-456", "confirmation": "nouveau-456"})
    assert "modifié" in r2.text


def test_admin_jeton_reinitialisation(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    # Réinitialisation (sans date) -> jeton posé + lien + validité par défaut affichée.
    r = client.post("/admin/jeton/reinitialiser",
                    data={"expire": "", "confirmation": "oui"}, follow_redirects=False)
    assert r.status_code == 303
    page = client.get("/admin/jeton")
    assert page.status_code == 200 and "/acces?jeton=" in page.text
    assert "Valable jusqu'au" in page.text


def test_jeton_expire_ferme_acces(client, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from app import auth

    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    # Réinitialisation sans date (7 jours), puis l'horloge passe l'échéance —
    # une date déjà passée est refusée depuis le lot 14, on ne la saisit plus.
    client.post("/admin/jeton/reinitialiser", data={"expire": "", "confirmation": "oui"})
    monkeypatch.setattr(auth, "_maintenant", lambda: datetime.now(timezone.utc)
                        + timedelta(days=auth.DUREE_DEFAUT_JOURS + 1))
    # On déconnecte l'admin (sinon la session admin ouvrirait l'accès) : côté
    # bénévole, le jeton expiré ferme bien l'accès.
    client.get("/admin/logout")
    assert client.get("/scanner").status_code == 403


def test_export_pdf_sections(client):
    client.post("/pret/001/preter")
    r = client.get("/stats/export.pdf", params=[("sections", "synthese")])
    assert r.status_code == 200 and r.content[:4] == b"%PDF"


def test_pret_tournoi_route(client):
    r = client.post("/pret/001/tournoi")
    assert r.status_code == 200 and "tournoi" in r.text.lower()
    # L'écran indique « Sorti — tournoi » (pas d'emplacement).
    assert "Sorti — tournoi" in client.get("/pret/001").text
    # Hors statistiques : aucun prêt comptabilisé.
    stats = client.get("/stats").text
    assert '<span class="chiffre-val">0<' in stats
    # Mais visible sur la page « Jeux sortis » (bloc tournoi, lot bilan-1).
    sortis = client.get("/sortis").text
    assert "En tournoi <small>(1)</small>" in sortis
    assert "Boîte 001" in sortis


def test_repret_sur_le_meme_numero_ne_se_contredit_plus(client):
    """
    Série agora, lot 1, point 2. `repreter` libère l'ancien numéro puis
    `preter()` reprend le plus petit libre : c'est presque toujours le MÊME.
    Le gabarit annonçait alors « ancien prêt (pochette n°1) clôturé, glissez
    la pièce d'identité dans la pochette n°1 » — deux phrases contradictoires.
    """
    client.post("/pret/001/preter")

    r = client.post("/pret/001/repreter")

    assert r.status_code == 200
    assert "Ancien prêt (pochette n°1) clôturé" not in r.text
    assert "repart sur la même pochette" in r.text
    # La consigne reste ACTIONNABLE : le précédent emprunteur peut n'être
    # jamais revenu, sa pièce d'identité être encore dans le casier.
    assert "Vérifiez que la pochette n°1 est bien vide" in r.text


def test_repret_sur_un_autre_numero_rend_la_consigne_actionnable(client):
    """
    Second cas : l'ancien numéro n'est PAS repris, parce qu'un plus petit est
    libre. Le message ne peut plus se contenter d'un « ancien prêt clôturé »
    informatif — personne n'allait regarder le casier qu'on vient de remettre
    dans le pot, où la pièce d'identité du précédent emprunteur peut dormir.
    """
    from app import db

    conn = db.get_connection()
    try:
        conn.execute(
            "INSERT INTO exemplaires (id_exemplaire, reference_titre) "
            "VALUES ('002', 'CATAN')"
        )
        conn.commit()
    finally:
        conn.close()

    client.post("/pret/002/preter")     # 002 prend la n°1
    client.post("/pret/001/preter")     # 001 prend la n°2
    client.post("/pret/002/rendre")     # la n°1 redevient libre

    # Le re-prêt de 001 clôt la n°2 et se voit attribuer la n°1, plus petite.
    r = client.post("/pret/001/repreter")

    assert r.status_code == 200
    assert "la pochette n°2 est rendue" in r.text
    assert "Vérifiez que la pochette n°2 est bien vide" in r.text
    assert "Glissez la pièce d'identité dans la pochette n°1" in r.text


# ---------------------------------------------------------------------------
# Re-prêt : seconde issue « pochette pas vide » (lot 13 pré-production, UX-02)
# ---------------------------------------------------------------------------
def _signalements():
    from app import db
    conn = db.get_connection()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT id_exemplaire, id_categorie, texte FROM signalements"
        )]
    finally:
        conn.close()


def test_repret_propose_la_seconde_issue_sous_la_verification(client):
    client.post("/pret/001/preter")

    r = client.post("/pret/001/repreter")

    assert "Vérifiez que la pochette n°1 est bien vide" in r.text
    assert "Pochette pas vide — prévenir le bureau" in r.text
    assert 'action="/pret/001/repreter/pochette-non-vide"' in r.text


def test_repret_pochette_pas_vide_previent_le_bureau_sans_toucher_au_pret(client):
    """
    Le re-prêt est déjà écrit : la seconde issue n'y change rien. Elle crée le
    signalement rédigé par l'application, et dit quoi faire de la pièce
    trouvée — la SORTIR de la pochette, puisque celle-ci porte désormais le
    nouveau prêt.
    """
    from app import db, services

    client.post("/pret/001/preter")
    client.post("/pret/001/repreter")
    conn = db.get_connection()
    try:
        avant = [dict(r) for r in conn.execute("SELECT * FROM prets ORDER BY id_pret")]
    finally:
        conn.close()

    r = client.post("/pret/001/repreter/pochette-non-vide", data={"numero": "1"})

    assert r.status_code == 200
    assert "Le bureau est prévenu" in r.text
    assert "Sortez la pièce d'identité que vous avez trouvée" in r.text
    assert "dans la pochette n°1" in r.text
    assert "Glissez ensuite dans cette pochette" in r.text
    conn = db.get_connection()
    try:
        apres = [dict(r) for r in conn.execute("SELECT * FROM prets ORDER BY id_pret")]
    finally:
        conn.close()
    assert apres == avant
    assert _signalements() == [{
        "id_exemplaire": "001", "id_categorie": None,
        "texte": services.TEXTES_POCHETTE_NON_VIDE[services.GESTE_REPRET],
    }]


def test_repret_pochette_pas_vide_numero_illisible_n_empeche_rien(client):
    """Le numéro ne sert qu'à l'affichage : forgé, il disparaît de la phrase,
    et le signalement est quand même créé."""
    client.post("/pret/001/preter")
    client.post("/pret/001/repreter")

    r = client.post("/pret/001/repreter/pochette-non-vide", data={"numero": "abc"})

    assert r.status_code == 200
    assert "Le bureau est prévenu" in r.text
    assert "pochette n°abc" not in r.text
    assert len(_signalements()) == 1


def test_repret_pochette_pas_vide_exige_le_jeton(client, monkeypatch):
    monkeypatch.setenv("PRET_TOKEN", "jeton-test-secret-32-caracteres")
    r = client.post("/pret/001/repreter/pochette-non-vide", data={"numero": "1"})
    assert r.status_code == 403
    assert _signalements() == []


def test_repret_d_une_sortie_tournoi_n_offre_pas_la_seconde_issue(client):
    """Pas de pochette, donc rien à vérifier : le bouton n'a pas de sens."""
    client.post("/pret/001/tournoi")

    r = client.post("/pret/001/repreter")

    assert "Pochette pas vide" not in r.text


def test_retour_confirme_en_vert(client):
    # M8 : un retour (prêt ou tournoi) est un SUCCÈS, affiché en vert
    # (resultat-ok) comme un prêt -- pas en bleu (resultat-info, réservé aux
    # informations neutres comme tournoi_sorti).
    client.post("/pret/001/preter")
    r = client.post("/pret/001/rendre")
    assert 'class="resultat resultat-ok"' in r.text
    assert "Récupérer la pièce d'identité" in r.text

    # Sortie pour un tournoi : information neutre, reste en bleu.
    sortie = client.post("/pret/001/tournoi")
    assert 'class="resultat resultat-info"' in sortie.text

    # Retour de ce tournoi : succès, désormais en vert (comme un retour normal).
    rt = client.post("/pret/001/rendre")
    assert 'class="resultat resultat-ok"' in rt.text
    assert "Retour de tournoi enregistré" in rt.text


def test_stats_jeux_sortis(client):
    """Lot bilan-1 : la vue a quitté /stats pour la page bénévole /sortis."""
    client.post("/pret/001/preter")
    assert "Jeux actuellement sortis" not in client.get("/stats").text
    sortis = client.get("/sortis").text
    assert "Prêtés au public <small>(1)</small>" in sortis


def test_scanner_page(client):
    r = client.get("/scanner")
    assert r.status_code == 200
    assert "<video" in r.text
    assert "/static/js/scanner.js" in r.text
    assert "/static/js/jsQR.js" in r.text   # jsQR hébergé en local
    assert "jsdelivr" not in r.text.lower() and "cdn.jsdelivr" not in r.text.lower()
    # Q7 : texte clair, sans jargon technique (« session »).
    assert "ne demandera l'autorisation caméra" in r.text
    assert "qu'une seule fois" in r.text
    assert "par session" not in r.text
    # Q8 : le statut du scanner est annoncé aux lecteurs d'écran.
    assert 'id="statut" aria-live="polite"' in r.text


def test_scanner_saisie_manuelle_lien(client):
    # Le formulaire de secours est présent sur la page du scanner.
    r = client.get("/scanner")
    assert '/scanner/saisie' in r.text
    assert 'Saisie manuelle' in r.text


def test_saisie_manuelle_code_valide_redirige(client):
    # Code existant (avec espaces autour, à tolérer) -> redirection vers /pret/<id>.
    # `?saisi=1` marque l'arrivée par le clavier (bandeau d'identité).
    r = client.get("/scanner/saisie", params={"code": "  001 "},
                   follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/pret/001?saisi=1"


def test_saisie_manuelle_code_inconnu_message(client):
    # Code inconnu -> pas d'erreur brute : retour au scanner avec un message.
    r = client.get("/scanner/saisie", params={"code": "ZZZ999"})
    assert r.status_code == 200
    assert "Aucune boîte" in r.text
    assert "ZZZ999" in r.text          # champ prérempli, prêt à corriger
    assert '/scanner/saisie' in r.text


def test_saisie_manuelle_protegee_par_jeton(client, monkeypatch):
    monkeypatch.setenv("PRET_TOKEN", "jeton-saisie-secret-32-caracteres")
    # Sans jeton : la saisie manuelle est refusée comme le reste du scanner.
    assert client.get("/scanner/saisie", params={"code": "001"}).status_code == 403


def test_cycle_preter_puis_rendre(client):
    r = client.post("/pret/001/preter")
    assert r.status_code == 200
    assert "Pochette n°" in r.text and ">1<" in r.text.replace(" ", "")

    # Re-prêter alors que déjà sorti -> message, pas d'erreur
    r2 = client.get("/pret/001")
    assert "Sorti" in r2.text

    r3 = client.post("/pret/001/rendre")
    assert r3.status_code == 200
    # Numéro de pochette en grand au retour (Q3), même gabarit qu'au prêt.
    assert "Récupérer la pièce d'identité dans la pochette" in r3.text
    assert '<p class="pochette-num pochette-num--retour">1</p>' in r3.text

    # Après retour : de nouveau disponible
    r4 = client.get("/pret/001")
    assert "Disponible" in r4.text


def test_bouton_scanner_apres_action(client):
    # Q4 : après une action (résultat affiché), un vrai bouton pleine largeur
    # propose d'enchaîner sur le scan suivant.
    bouton = '<a class="bouton bouton-secondaire" href="/scanner">📷 Scanner le jeu suivant</a>'
    r = client.post("/pret/001/preter")
    assert bouton in r.text

    # Simple consultation (pas de résultat) : pas de bouton, le petit lien reste.
    r2 = client.get("/pret/001")
    assert bouton not in r2.text
    assert '<a class="lien" href="/scanner">Scanner le jeu suivant</a>' in r2.text


def test_live_page(client):
    # La page du tableau de bord salle répond et contient ses sections clés.
    r = client.get("/live")
    assert r.status_code == 200
    assert "Tableau de bord" in r.text
    # Lot creneaux-6d : trois colonnes ; le compteur « tournois en cours » a disparu.
    assert "Aujourd'hui" in r.text and "Prêts &amp; retours" in r.text
    assert "Derniers gagnants" in r.text and "Tournois en cours" not in r.text
    assert "/live/data" in r.text          # le polling JS pointe bien vers l'endpoint
    # Mise en page en trois colonnes, sous la bande (lot creneaux-6d).
    for colonne in ("col-jour", "col-centre", "col-flux"):
        assert f'id="{colonne}"' in r.text
    # Le bouton « Menu de l'application » a été retiré à la refonte 16:9 :
    # personne ne clique sur un téléviseur, et il coûtait une bande de hauteur
    # sur toute la largeur.
    assert "Menu de l'application" not in r.text
    # Sécurité : aucune mention de pochette sur l'écran public.
    assert "pochette" not in r.text.lower()


def test_live_data(client):
    # Sans aucun prêt : tout est disponible, aucun mouvement.
    d0 = client.get("/live/data").json()
    assert d0["jeux"]["total"] == 1
    assert d0["jeux"]["sortis"] == 0
    assert d0["mouvements"] == []
    # Sécurité : le numéro de pochette n'est jamais exposé dans les données.
    assert "pochette" not in client.get("/live/data").text.lower()

    # On prête l'exemplaire de test : un jeu sort, un mouvement « prêt » apparaît.
    client.post("/pret/001/preter")
    d1 = client.get("/live/data").json()
    assert d1["jeux"]["sortis"] == 1
    assert d1["jeux"]["disponibles"] == 0
    assert len(d1["mouvements"]) == 1
    assert d1["mouvements"][0]["type"] == "pret"
    assert d1["mouvements"][0]["nom"] == "Catan"
    assert "numero_pochette" not in d1["mouvements"][0]

    # Après retour : deux mouvements (prêt + retour), le plus récent en tête.
    client.post("/pret/001/rendre")
    d2 = client.get("/live/data").json()
    assert d2["jeux"]["sortis"] == 0
    assert len(d2["mouvements"]) == 2
    assert d2["mouvements"][0]["type"] == "retour"


def test_live_tournois_a_venir_minutes_avant(client):
    # Point E : chaque tournoi à venir porte un délai en minutes (entier >= 0),
    # calculé côté serveur pour mettre en avant le plus proche sur l'écran.
    from datetime import datetime, timedelta, timezone

    from app.tournoi import db as tdb
    from app.tournoi import services as ts

    conn = tdb.get_connection()
    try:
        proche = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat(timespec="seconds")
        idp = ts.creer_tournoi(conn, "Tournoi imminent", date_heure=proche)
        ts.changer_etat(conn, idp, "inscriptions")
        conn.commit()
    finally:
        conn.close()

    d = client.get("/live/data").json()
    a_venir = d["tournois_a_venir"]
    assert len(a_venir) == 1
    assert isinstance(a_venir[0]["minutes_avant"], int)
    assert a_venir[0]["minutes_avant"] >= 0
    # Marge large (25-35 min) : évite un test fragile lié à la seconde près.
    assert 25 <= a_venir[0]["minutes_avant"] <= 35
    # Sécurité : toujours aucun numéro de pochette dans la réponse.
    assert "pochette" not in client.get("/live/data").text.lower()


def test_live_horodatage_sans_secondes(client):
    # L'heure est au format HH:MM (pas de secondes).
    import re
    h = client.get("/live/data").json()["horodatage"]
    assert re.fullmatch(r"\d{2}:\d{2}", h), h


def test_live_titre_configurable(client):
    """
    Le titre de /live suit le NOM DE L'ÉVÉNEMENT, à défaut le nom de
    l'association.

    Adapté EN CONNAISSANCE DE CAUSE : ce test écrivait auparavant la clé
    `live_titre`, réglage propre à l'écran de salle. Elle n'existe plus — deux
    réglages sur deux pages disaient presque toujours la même chose, et le
    premier rendait le second sans effet (voir `live.titre_ecran`). La
    propriété testée, elle, n'a pas changé : le titre projeté est
    configurable et se répercute sur la page comme sur les données.
    """
    # Titre par défaut quand rien n'est réglé : le nom de l'association, lui
    # aussi réduit à son repli tant que /admin/identite n'a rien enregistré.
    from app.config import NOM_ASSOCIATION

    assert client.get("/live/data").json()["titre"] == NOM_ASSOCIATION
    from app import db, services

    conn = db.get_connection()
    try:
        services.ecrire_parametre(conn, services.CLE_EVENEMENT_NOM,
                                  "Festival du Jeu 2026")
    finally:
        conn.close()
    assert client.get("/live/data").json()["titre"] == "Festival du Jeu 2026"


# ---------------------------------------------------------------------------
# Annonces libres sur l'écran de salle (idée 5.2)
# ---------------------------------------------------------------------------

def test_live_annonce_absente_par_defaut(client):
    # Aucun champ "annonce" quand rien n'est configuré (jamais de valeur
    # absente affichée) ; le bandeau reste dans le HTML mais masqué en CSS.
    assert "annonce" not in client.get("/live/data").json()
    r = client.get("/live")
    assert "bandeau-annonce" in r.text
    assert '"annonce"' not in r.text  # rien dans le JSON embarqué non plus


def test_admin_ecran_salle_garde(client, monkeypatch):
    # Les deux routes (GET/POST) sont protégées par la garde admin existante.
    r = client.get("/admin/ecran-salle", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin"
    r2 = client.post("/admin/ecran-salle", data={"titre": "x"}, follow_redirects=False)
    assert r2.status_code == 303 and r2.headers["location"] == "/admin"


EFFACER_ANNONCE = 'action="/admin/ecran-salle/annonce/effacer"'


def _id_annonce(texte):
    from app import db as pret_db

    conn = pret_db.get_connection()
    try:
        (identifiant,) = conn.execute(
            "SELECT id FROM annonces_ecran WHERE texte = ?", (texte,)).fetchone()
    finally:
        conn.close()
    return str(identifiant)


def test_admin_ecran_salle_annonce_configurable(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})

    # Rien au départ : aucune annonce, donc aucun bouton d'effacement.
    page = client.get("/admin/ecran-salle").text
    assert EFFACER_ANNONCE not in page
    assert "Aucune annonce n'est affichée." in page

    # Ajout sans durée -> jamais illimité (RGPD-01) : la durée par défaut
    # s'applique, et le message le dit. Répercuté sur /live.
    r = client.post("/admin/ecran-salle/annonce",
                    data={"annonce": "Tombola à 15 h", "annonce_duree": ""})
    assert EFFACER_ANNONCE in r.text
    assert "Aucune durée indiquée : affichage limité à 30 minutes." in r.text
    assert "sans limite de durée" not in r.text
    assert client.get("/live/data").json()["annonces"][0]["texte"] == "Tombola à 15 h"

    # Le bouton « Effacer » de l'annonce la retire, et le message la nomme.
    r2 = client.post("/admin/ecran-salle/annonce/effacer",
                     data={"annonce_id": _id_annonce("Tombola à 15 h")})
    assert "Annonce retirée de l&#39;écran : « Tombola à 15 h »." in r2.text
    assert "annonces" not in client.get("/live/data").json()
    assert EFFACER_ANNONCE not in r2.text


def test_admin_ecran_salle_ancien_formulaire_reste_compatible(client, monkeypatch):
    """
    Une page d'administration chargée AVANT la mise à jour envoie encore
    l'annonce avec les panneaux, sur l'ancien POST : le texte tapé est ajouté
    (pas perdu), et un texte vide n'efface plus rien. Compatibilité d'une
    version, à retirer avec les deux champs.
    """
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    r = client.post("/admin/ecran-salle",
                    data={"titre": "", "annonce": "À garder", "annonce_duree": "",
                          "panneau_chiffres": "1"})
    assert "Panneaux enregistrés. Annonce ajoutée" in r.text
    client.post("/admin/ecran-salle", data={"titre": "", "annonce": "", "annonce_duree": "",
                                            "panneau_chiffres": "1"})
    assert [a["texte"] for a in client.get("/live/data").json()["annonces"]] == ["À garder"]


def test_admin_ecran_salle_annonce_longueur_bornee(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    client.post("/admin/ecran-salle/annonce", data={"annonce": "x" * 300, "annonce_duree": ""})
    assert len(client.get("/live/data").json()["annonces"][0]["texte"]) == 200


def test_admin_ecran_salle_duree_auto_masquage(client, monkeypatch):
    # Une durée dépassée masque l'annonce sur /live. Depuis RGPD-01, elle n'est
    # plus « rappelable » : l'écran d'administration ne la liste plus, et
    # n'offre plus de bouton d'effacement (il n'y a plus rien d'affiché).
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    client.post("/admin/ecran-salle/annonce",
                data={"annonce": "Encore un peu de temps", "annonce_duree": "30"})
    assert client.get("/live/data").json()["annonces"][0]["texte"] == "Encore un peu de temps"

    # On simule l'écoulement du délai en réécrivant directement l'échéance.
    from datetime import datetime, timedelta, timezone
    from app import db as pret_db

    conn = pret_db.get_connection()
    try:
        passee = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(timespec="seconds")
        conn.execute("UPDATE annonces_ecran SET expire_le = ?", (passee,))
        conn.commit()
    finally:
        conn.close()

    assert "annonces" not in client.get("/live/data").json()
    r = client.get("/admin/ecran-salle")
    assert "Encore un peu de temps" not in r.text
    assert EFFACER_ANNONCE not in r.text
    assert "Aucune annonce n'est affichée." in r.text


def test_admin_supervision_rappel_annonce(client, monkeypatch):
    # Rappel (idée 5.2, décision 5) : la carte Supervision signale les
    # annonces actives, texte compris, et seulement dans ce cas.
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})

    assert "affichée en salle" not in client.get("/admin/supervision").text
    assert "affichées en salle" not in client.get("/admin").text

    client.post("/admin/ecran-salle/annonce",
                data={"annonce": "Portefeuille trouvé", "annonce_duree": ""})
    page = client.get("/admin/supervision").text
    assert "Annonce affichée en salle jusqu" in page
    assert "« Portefeuille trouvé »" in page
    # Le tableau de bord en donne le nombre (résumé, lot admin-1) ; le texte
    # est sur la page de supervision.
    assert "1 annonce affichée" in client.get("/admin").text

    client.post("/admin/ecran-salle/annonce",
                data={"annonce": "Vestiaire fermé à 18 h", "annonce_duree": "120"})
    page = " ".join(client.get("/admin/supervision").text.split())
    assert "2 annonces affichées en salle, la dernière jusqu" in page
    assert "« Portefeuille trouvé »" in page and "« Vestiaire fermé à 18 h »" in page


# ---------------------------------------------------------------------------
# Panneaux activables de l'écran de salle (réglés depuis /admin/ecran-salle)
# ---------------------------------------------------------------------------

def test_live_panneaux_tous_actifs_par_defaut(client):
    # Aucune clé écrite en base : tout est affiché, exactement comme avant
    # l'introduction du réglage (non-régression des installations existantes).
    d = client.get("/live/data").json()
    assert d["panneaux"] == {"chiffres": True, "tournois": True,
                             "programme": True, "mouvements": True,
                             # Module désactivé par défaut : il l'emporte.
                             "tombola": False,
                             # Sixième panneau, lot creneaux-6d.
                             "gagnants": True}
    assert "jeux" in d and "mouvements" in d
    assert "tournois_en_cours" in d and "nb_tournois_en_cours" in d
    assert d["animations"] == []          # panneau actif, rien à annoncer


def test_admin_ecran_salle_desactive_un_panneau(client, monkeypatch):
    # Un panneau décoché n'est plus affiché ET n'est plus collecté : son champ
    # disparaît des données (jamais de champ vide, cf. rangement/annonce).
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    client.post("/admin/ecran-salle",
                data={"titre": "", "annonce": "", "annonce_duree": "",
                      "panneau_chiffres": "1", "panneau_mouvements": "1"})

    d = client.get("/live/data").json()
    assert d["panneaux"]["tournois"] is False
    assert "tournois_en_cours" not in d and "tournois_a_venir" not in d
    assert "jeux" in d and "mouvements" in d
    # Le compteur « Tournois en cours » vit dans la barre de chiffres : il
    # suit le réglage des chiffres, pas celui du panneau.
    assert "nb_tournois_en_cours" in d
    assert client.get("/live").status_code == 200


def test_admin_ecran_salle_tous_panneaux_eteints(client, monkeypatch):
    # Écran d'annonces seules : possible, mais annoncé clairement (jamais
    # bloquant, jamais silencieux).
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    # Le formulaire d'aujourd'hui porte le marqueur de version : sans lui, la
    # case Tombola absente garderait sa valeur (série tombola, lot 2).
    from app.routes.live import CHAMP_VERSION_PANNEAUX, VERSION_PANNEAUX
    r = client.post("/admin/ecran-salle",
                    data={"titre": "", "annonce": "", "annonce_duree": "",
                          CHAMP_VERSION_PANNEAUX: VERSION_PANNEAUX})
    assert "aucun panneau" in r.text.lower()

    d = client.get("/live/data").json()
    assert d["panneaux"] == {"chiffres": False, "tournois": False,
                             "programme": False, "mouvements": False,
                             "tombola": False, "gagnants": False}
    for absent in ("jeux", "mouvements", "tournois_en_cours",
                   "nb_tournois_en_cours", "animations"):
        assert absent not in d
    assert client.get("/live").status_code == 200


def test_live_module_tournois_desactive_masque_le_panneau(client, tmp_path):
    # Correctif d'un défaut préexistant : /live interrogeait la base des
    # tournois sans regarder l'état du module, alors que l'accueil, lui,
    # saute ce calcul (fiche A3). Le module l'emporte sur le réglage d'écran.
    _set_module(tmp_path, "tournois", "desactive")
    d = client.get("/live/data").json()
    assert d["panneaux"]["tournois"] is False
    assert "tournois_en_cours" not in d
    assert "nb_tournois_en_cours" not in d      # pas de compteur trompeur à 0
    assert client.get("/live").status_code == 200


def test_live_panneau_animations(client):
    # Troisième colonne : les éléments de programme PUBLIÉS à venir y
    # apparaissent ; les brouillons jamais.
    from datetime import datetime, timedelta, timezone
    from app.tournoi.db import get_connection as get_tournoi_connection
    from app.tournoi import programme

    debut = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat(timespec="seconds")
    conn = get_tournoi_connection()
    try:
        publie = programme.creer_element(conn, intitule="Initiation Catan",
                                         date_heure=debut, lieu="Espace famille")
        programme.changer_etat(conn, publie, "publie")
        programme.creer_element(conn, intitule="Atelier secret", date_heure=debut)
    finally:
        conn.close()

    animations = client.get("/live/data").json()["animations"]
    assert [a["nom"] for a in animations] == ["Initiation Catan"]
    assert animations[0]["lieu"] == "Espace famille"
    assert animations[0]["annule"] is False
    assert animations[0]["minutes_avant"] <= 30
    # Aucune donnée personnelle, aucune pochette sur cet écran public.
    assert "pochette" not in client.get("/live/data").text.lower()


def test_live_animation_annulee_reste_affichee_barree(client):
    # Une animation annulée reste annoncée pendant son créneau (des gens
    # l'attendent) mais porte un drapeau pour l'afficher barrée.
    from datetime import datetime, timedelta, timezone
    from app.tournoi.db import get_connection as get_tournoi_connection
    from app.tournoi import programme

    debut = (datetime.now(timezone.utc) + timedelta(minutes=20)).isoformat(timespec="seconds")
    conn = get_tournoi_connection()
    try:
        annule = programme.creer_element(conn, intitule="Atelier annulé", date_heure=debut)
        programme.changer_etat(conn, annule, "publie")
        programme.changer_etat(conn, annule, "annule")
    finally:
        conn.close()

    animations = client.get("/live/data").json()["animations"]
    assert len(animations) == 1
    assert animations[0]["annule"] is True
    # Le gabarit prévoit bien le rendu barré et l'étiquette correspondante.
    # (La « puce » d'origine est devenue une étiquette discrète à la refonte
    # 16:9 — même intention, moins de poids visuel face au titre.)
    page = client.get("/live").text
    assert ".ligne.annule" in page          # style barré + estompé
    assert "etiquette-annule" in page and "annulé" in page


def test_live_tournoi_a_venir_places_et_lieu(client):
    # Refonte 16:9 : la jauge « 4 places libres / 12 » a besoin du total, et
    # le lieu (« où ça se passe ») accompagne désormais les tournois comme il
    # accompagnait déjà les animations.
    from datetime import datetime, timedelta, timezone

    from app.tournoi import db as tdb
    from app.tournoi import services as ts

    proche = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat(timespec="seconds")
    conn = tdb.get_connection()
    try:
        avec = ts.creer_tournoi(conn, "Avec jauge", date_heure=proche,
                                nb_places=12, emplacement="Salle bleue")
        ts.changer_etat(conn, avec, "inscriptions")
        ts.ajouter_participant(conn, avec, "Alice")
        sans = ts.creer_tournoi(conn, "Sans plafond", date_heure=proche)
        ts.changer_etat(conn, sans, "inscriptions")
        conn.commit()
    finally:
        conn.close()

    par_nom = {t["nom"]: t for t in client.get("/live/data").json()["tournois_a_venir"]}
    assert par_nom["Avec jauge"]["nb_places"] == 12
    assert par_nom["Avec jauge"]["places_restantes"] == 11
    assert par_nom["Avec jauge"]["lieu"] == "Salle bleue"
    # Sans plafond : rien n'est inventé, la page dira « inscriptions ouvertes ».
    assert par_nom["Sans plafond"]["nb_places"] is None
    assert par_nom["Sans plafond"]["places_restantes"] is None
    assert par_nom["Sans plafond"]["lieu"] is None


def test_live_tournoi_en_cours_sans_mode_de_scoring(client):
    # Le mode de scoring n'est plus transmis : sur un écran lu de loin,
    # « Ronde suisse » n'aide personne et concurrençait le titre. Le nombre de
    # joueurs le remplace.
    from app.tournoi import db as tdb
    from app.tournoi import services as ts

    conn = tdb.get_connection()
    try:
        tid = ts.creer_tournoi(conn, "En plein jeu", emplacement="Table 4")
        ts.changer_etat(conn, tid, "inscriptions")
        ts.ajouter_participant(conn, tid, "Alice")
        ts.ajouter_participant(conn, tid, "Bob")
        ts.lancer_tournoi(conn, tid, "high_score")
        conn.commit()
    finally:
        conn.close()

    en_cours = client.get("/live/data").json()["tournois_en_cours"]
    assert len(en_cours) == 1
    assert en_cours[0]["nb_inscrits"] == 2
    assert en_cours[0]["lieu"] == "Table 4"
    assert "mode" not in en_cours[0]
    # Aucun pseudo de participant ne remonte sur cet écran public.
    assert "Alice" not in client.get("/live/data").text


def test_live_gabarit_jauge_et_troncature(client):
    # Les trois formulations de la jauge et le garde-fou de débordement
    # (« et N autres… » plutôt qu'une liste coupée en silence) sont bien dans
    # le gabarit — la logique elle-même est en JS, non exécutée sous pytest.
    page = client.get("/live").text
    # Lot creneaux-6d : « 4 places », le mot « libres » ne tient plus à droite du titre.
    for formulation in ('place${s.places > 1 ? "s" : ""}', "complet", "annoncé",
                        "inscriptions ouvertes"):
        assert formulation in page
    assert "data-ligne" in page and "function tronquer" in page
    assert "autre${caches > 1" in page


def test_live_module_programme_desactive_masque_les_animations(client, tmp_path):
    # Même précédence que pour les tournois : le module l'emporte sur le
    # réglage de l'écran de salle.
    _set_module(tmp_path, "programme", "desactive")
    d = client.get("/live/data").json()
    assert d["panneaux"]["programme"] is False
    assert "animations" not in d
    assert client.get("/live").status_code == 200


def test_admin_effacer_annonce_ne_reinitialise_pas_les_panneaux(client, monkeypatch):
    # Piège des cases à cocher : une case décochée n'est pas transmise.
    # Depuis la série annonce, lot 2, les annonces ont leurs propres
    # formulaires : effacer une annonce n'envoie plus aucune case, et ne
    # touche donc plus aux panneaux — sans champs cachés à rejouer.
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    client.post("/admin/ecran-salle",
                data={"panneau_chiffres": "1", "panneau_mouvements": "1"})
    r = client.post("/admin/ecran-salle/annonce",
                    data={"annonce": "Tombola à 15 h", "annonce_duree": ""})
    assert '<input type="hidden" name="panneau_' not in r.text

    client.post("/admin/ecran-salle/annonce/effacer",
                data={"annonce_id": _id_annonce("Tombola à 15 h")})
    d = client.get("/live/data").json()
    assert "annonces" not in d
    assert d["panneaux"] == {"chiffres": True, "tournois": False,
                             "programme": False, "mouvements": True,
                             # Module désactivé par défaut : il l'emporte.
                             "tombola": False,
                             # Page sans la case (lot creneaux-6d) : valeur gardée.
                             "gagnants": True}


# ---------------------------------------------------------------------------
# Tests du système de fonctionnalités (activation / désactivation des modules)
# ---------------------------------------------------------------------------

def _set_module(tmp_path, nom: str, etat: str):
    """Helper : écrit l'état d'un module directement en base."""
    from app import db, services
    conn = db.get_connection()
    try:
        services.ecrire_parametre(conn, f"module_{nom}", etat)
    finally:
        conn.close()


def test_fonctionnalites_admin_page(client, monkeypatch):
    """La page /admin/fonctionnalites est accessible quand on est connecté."""
    import app.admin_auth as aa
    monkeypatch.setattr(aa, "admin_connecte", lambda r: True)
    r = client.get("/admin/fonctionnalites")
    assert r.status_code == 200
    assert "Tournois" in r.text
    assert "Statistiques" in r.text
    assert "Écran de salle" in r.text
    # S4 (docs/idees-ux.md) : la légende des états était affichée en
    # permanence en haut de page -- repliée dans une aide contextuelle.
    assert 'class="aide-inline"' in r.text
    assert "Que signifient ces états ?" in r.text


def test_module_desactive_bloque_route(client, tmp_path):
    """Un module désactivé renvoie 404 sur sa route principale."""
    _set_module(tmp_path, "stats", "desactive")
    r = client.get("/stats")
    assert r.status_code == 404
    assert "désactivé" in r.text.lower() or "indisponible" in r.text.lower()


def test_module_benevoles_bloque_visiteur(client, tmp_path, monkeypatch):
    """Un module 'benevoles' est inaccessible sans jeton (→ 403).
    On définit PRET_TOKEN pour sortir du mode ouvert (sans jeton tout le monde
    est considéré bénévole, ce qui rendrait le test sans signification).
    """
    monkeypatch.setenv("PRET_TOKEN", "jeton-module-test")
    _set_module(tmp_path, "stats", "benevoles")
    # Client sans cookie → visiteur non authentifié.
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app, cookies={})
    r = c.get("/stats")
    assert r.status_code == 403


def test_module_benevoles_accessible_avec_jeton(client, tmp_path, monkeypatch):
    """Un module 'benevoles' reste accessible avec le jeton bénévole."""
    monkeypatch.setenv("PRET_TOKEN", "jeton-module-test")
    _set_module(tmp_path, "stats", "benevoles")
    # Active le cookie bénévole dans le client existant.
    client.get("/acces", params={"jeton": "jeton-module-test"})
    r = client.get("/stats")
    assert r.status_code == 200


def test_module_tous_accessible_a_tous(client, tmp_path):
    """Un module 'tous' reste accessible sans jeton (comportement par défaut)."""
    _set_module(tmp_path, "stats", "tous")
    r = client.get("/stats")
    assert r.status_code == 200


def test_fonctionnalites_enregistrer(client, tmp_path, monkeypatch):
    """POST /admin/fonctionnalites enregistre les états et redirige."""
    import app.admin_auth as aa
    monkeypatch.setattr(aa, "admin_connecte", lambda r: True)
    r = client.post(
        "/admin/fonctionnalites",
        data={"module_stats": "benevoles", "module_tournois": "desactive"},
    )
    # POST-Redirect-GET : redirection vers la page de confirmation.
    assert r.status_code in (200, 303)
    # Vérification en base.
    from app import db, services
    conn = db.get_connection()
    try:
        assert services.lire_parametre(conn, "module_stats") == "benevoles"
        assert services.lire_parametre(conn, "module_tournois") == "desactive"
    finally:
        conn.close()


def test_d2_aucun_pluriel_inline_ne_subsiste():
    """
    Fiche D2 : la fiche Q2 avait introduit le global Jinja `pluriel()` et
    corrigé 15 occurrences de pluriels parenthésés ("jeu(x)", "prêt(s)"),
    mais 6 occurrences de la forme `{{ 's' if n > 1 else '' }}` (ou son
    équivalent `'x' if …`) subsistaient. Garde-fou sur la SOURCE des
    gabarits : plus aucune de ces deux formes ne doit y apparaître.

    Exclusion volontaire, non par oubli : `admin_etiquettes.html` construit
    son compteur ("N étiquette(s) sélectionnée(s)…") en JavaScript côté
    client, qui ne peut pas appeler le global Jinja `pluriel()` — décision
    déjà prise lors de la fiche Q2 (docs/idees-ux.md). Ce fichier utilise de
    toute façon la forme parenthésée "(s)", pas le ternaire visé ici ; il est
    exclu explicitement pour que la règle reste vraie même si son JS évolue.
    """
    import pathlib
    import re

    dossier = pathlib.Path(__file__).resolve().parent.parent / "app" / "templates"
    exclus = {"admin_etiquettes.html"}
    motif = re.compile(r"'[sx]' if .*? else ''")

    fautifs = []
    for fichier in sorted(dossier.glob("*.html")):
        if fichier.name in exclus:
            continue
        if motif.search(fichier.read_text(encoding="utf-8")):
            fautifs.append(fichier.name)
    assert fautifs == []


def test_d2_pluriels_accueil_dispo(client):
    # Non-régression : "1 jeu disponible" / "2 jeux disponibles" (deux mots
    # s'accordent dans la même phrase — attention relevée par la fiche D2).
    from app import db

    conn = db.get_connection()
    try:
        conn.execute("DELETE FROM prets")
        conn.commit()
    finally:
        conn.close()
    r = client.get("/")
    assert "<strong>1</strong> jeu" in r.text and "disponible " in r.text
    assert "jeus" not in r.text.lower()

    conn = db.get_connection()
    try:
        conn.execute(
            "INSERT INTO exemplaires (id_exemplaire, reference_titre) VALUES ('D2X', 'CATAN')"
        )
        conn.commit()
    finally:
        conn.close()
    r = client.get("/")
    assert "jeux" in r.text and "disponibles" in r.text


def test_d2_pluriel_joueurs_menu_filtre(client):
    # catalogue.html et admin_rangement_ranger.html partagent le même menu
    # "N joueur(s)" — vérifié ici côté catalogue public. La fixture ne pose
    # aucun nb_joueurs_max par défaut (menu vide) : on en renseigne un pour
    # obtenir un menu de 1 à 4.
    from app import db

    conn = db.get_connection()
    try:
        conn.execute("UPDATE titres SET nb_joueurs_max = 4 WHERE reference_titre = 'CATAN'")
        conn.commit()
    finally:
        conn.close()

    r = client.get("/catalogue")
    assert r.status_code == 200
    assert "1 joueur<" in r.text
    assert "joueurs<" in r.text


def test_e1_lien_devitement_present(client, monkeypatch):
    """
    Fiche E1 : lien d'évitement clavier — premier élément focusable du
    document, avant même le(s) bandeau(x) — sur une page de chaque famille
    (public, bénévole, admin ; toutes étendent base.html).
    """
    urls = ["/catalogue", "/scanner"]  # public, puis bénévole (mode ouvert)

    monkeypatch.setenv("ADMIN_PASSWORD", "secret-admin-123")
    client.post("/admin/login", data={"mot_de_passe": "secret-admin-123"})
    urls.append("/admin")

    for url in urls:
        r = client.get(url)
        assert r.status_code == 200, url
        assert '<a class="saut-contenu" href="#contenu">Aller au contenu</a>' in r.text
        assert 'id="contenu"' in r.text
        # Le lien précède le bandeau (donc tout menu/bandeau formation ou
        # rangement) : c'est le tout premier élément focusable de la page.
        pos_lien = r.text.index('class="saut-contenu"')
        pos_bandeau = r.text.index('class="bandeau-groupe"')
        assert pos_lien < pos_bandeau, url


def test_e1_lien_devitement_masque_impression(client):
    r = client.get("/static/css/style.css")
    assert r.status_code == 200
    assert ".saut-contenu { display: none; }" in r.text


@pytest.mark.parametrize("url", [
    "/",
    "/catalogue",
    "/apropos",
    "/aide",
    "/stats",
    "/scanner",
    "/tournois",
    "/tournoi/aide",
    "/planning",
    "/planning/aide",
    "/rangement/aide",
    "/live",
    "/admin",          # non connecté : page de connexion.
])
def test_d1_titre_onglet_se_termine_par_nom_association(client, url):
    """
    Fiche D1 : convention unique de titre d'onglet
    "<Sujet spécifique> — <Module> — {{ nom_association }}", module omis
    quand il n'apporte rien. Garde-fou paramétré sur les routes principales,
    par famille (public, bénévole, tournois, planning, admin). live.html
    n'étend pas base.html (page autonome, décision de la fiche) et n'est PAS
    dans cette liste pour cette raison — son titre reste géré indépendamment
    (voir commit D1) ; /live lui-même est bien testé, mais uniquement pour
    vérifier que la page répond (le contenu du <title> de live.html étant
    hors périmètre du garde-fou).
    """
    r = client.get(url)
    assert r.status_code == 200, url
    if url == "/live":
        return
    assert "<title>" in r.text, url
    debut = r.text.index("<title>") + len("<title>")
    fin = r.text.index("</title>")
    titre = r.text[debut:fin]
    from app.config import NOM_ASSOCIATION

    assert titre.endswith(NOM_ASSOCIATION), f"{url}: {titre!r}"


def test_d1_titre_onglet_tournoi_et_planning_avec_objet(client):
    # Familles nécessitant un objet existant (tournoi, planning) : couvertes
    # séparément, la fixture de base n'en crée aucun.
    from app.config import NOM_ASSOCIATION

    r = client.post("/tournoi/nouveau", data={"jeu": "T-D1"}, follow_redirects=False)
    tid = r.headers["location"].split("/")[2]
    for url in (f"/tournoi/{tid}", f"/tournoi/{tid}/gerer"):
        page = client.get(url)
        assert page.status_code == 200, url
        titre = page.text[page.text.index("<title>") + 7:page.text.index("</title>")]
        assert titre.endswith(NOM_ASSOCIATION), f"{url}: {titre!r}"
        assert "Tournois" in titre, f"{url}: {titre!r}"

    from app.planning.db import get_connection as get_planning_connection
    from app.planning import services as planning_services
    conn_p = get_planning_connection()
    try:
        idev = planning_services.creer_evenement(conn_p, "Événement D1")
    finally:
        conn_p.close()
    page = client.get(f"/planning/collecte/{idev}")
    assert page.status_code == 200
    titre = page.text[page.text.index("<title>") + 7:page.text.index("</title>")]
    assert titre.endswith(NOM_ASSOCIATION)
    assert "Planning" in titre
