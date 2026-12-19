"""
Cadre de l'administration (série admin, lot 1 ; app/admin_menu.py,
app/templates/_admin_menu.html, base.html).

Ce que ce fichier verrouille :

1. la STRUCTURE d'admin_menu : chaque entrée mène à une route GET
   enregistrée, chaque clé et chaque adresse est unique, chaque entrée est
   dans un groupe et un seul, les pages d'ordinateur sont celles de la
   maquette ;
2. le CADRE sur chaque page d'administration sans paramètre : bandeau
   latéral, une seule page courante (« Tableau de bord » sur le tableau de
   bord), fil avec le bon groupe, et le rattachement des pages paramétrées ;
3. ni cadre ni fil pour un visiteur ou un bénévole, ni sur la connexion ;
4. le bandeau « page d'ordinateur » sur les quatre pages marquées seulement,
   masqué en CSS à partir de 640 px ;
5. le SEUIL du menu égal à celui du bandeau latéral dans style.css ;
6. la CLÔTURE et la RÉINITIALISATION de la formation derrière une page de
   confirmation : sans la case, rien n'est fait ni journalisé ;
7. « À traiter » : absent quand il n'y a rien, une ligne par sujet sinon ;
8. plus aucun confirm() sur le tableau de bord.
"""

import re
from pathlib import Path

import pytest

from app import admin_menu, journal, sections, services, supervision
from tests.test_tombola import (  # noqa: F401 — fixtures partagées
    _conn, admin, bases, benevole, visiteur,
)

RACINE = Path(__file__).resolve().parents[1]
CSS = (RACINE / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")

# Routes GET d'administration qui ne rendent pas une page : fichiers et sortie.
NON_HTML = re.compile(r"(\.png|\.pdf|\.csv|\.xlsx|/telecharger|/logout|/sauvegarde/export)$")


def _routes_get():
    from starlette.routing import Route

    from app.main import app
    return [r.path for r in app.routes
            if isinstance(r, Route) and "GET" in (r.methods or set())]


def _pages_admin():
    """Les routes GET d'administration sans paramètre qui rendent une page."""
    return sorted(p for p in _routes_get()
                  if (p.startswith("/admin") or p in ("/programme/gestion", "/planning/admin"))
                  and "{" not in p and not NON_HTML.search(p))


def _lateral(html):
    m = re.search(r'<nav class="adm-lateral"[^>]*>(.*?)</nav>', html, re.S)
    return m.group(1) if m else None


def _courantes(nav):
    return re.findall(r'<a\b[^>]*href="([^"]*)"[^>]*aria-current="page"', nav)


def _fil(html):
    m = re.search(r'<p class="adm-fil">(.*?)</p>', html, re.S)
    return re.sub(r"<[^>]+>", "", m.group(1)).replace("&#39;", "'") if m else None


def _main(html):
    return html.split("<main")[1].split("</main>")[0]


# ---------------------------------------------------------------------------
# 1. Structure
# ---------------------------------------------------------------------------
def test_chaque_entree_mene_a_une_route_get():
    routes = set(_routes_get())
    for cle, e in admin_menu.ENTREES.items():
        if e.externe:
            continue
        assert e.url in routes, cle
    assert admin_menu.ACCUEIL.url in routes


def test_cles_adresses_et_libelles_uniques():
    internes = [e for e in admin_menu.ENTREES.values() if not e.externe]
    assert len({e.url for e in internes}) == len(internes)
    libelles = [e.libelle for e in admin_menu.ENTREES.values()]
    assert len(set(libelles)) == len(libelles)
    dans_groupes = [c for _, cles in admin_menu.GROUPES for c in cles]
    assert sorted(dans_groupes) == sorted(admin_menu.ENTREES)   # une fois chacune
    titres = [t for t, _ in admin_menu.GROUPES]
    # Lot menu-admin-1 : « Rendez-vous » (« Hors événement » avant) remonte
    # en deuxième place.
    assert titres == ["Jeux et boîtes", "Rendez-vous", "L'événement",
                      "Accès et sécurité", "Données", "Réglages"]


def test_pages_d_ordinateur_de_la_maquette():
    marquees = {c for c, e in admin_menu.ENTREES.items() if e.ordinateur}
    # « Étiquettes » a quitté l'administration avec son renvoi (lot
    # menu-admin-1) ; elle reste marquée dans sa section (test_section_jeux).
    assert marquees == {"importer", "bilan", "donnees"}


def test_aucun_compteur_dans_les_libelles():
    """Pas de « (3) » : un compteur coûterait une requête sur chaque page."""
    for e in admin_menu.ENTREES.values():
        assert not re.search(r"\d", e.libelle)


# Lot grand-ecran-3 : les outils de « Jeux et boîtes » relèvent d'une autre
# section (app/section_jeux.py) ; l'attendu est le couple (section, clé), lu
# par `sections.page_de`, et `admin_menu.entree_de` ne les rattache plus.
# Lot grand-ecran-4 : de même pour « Programme et tournois » et les quatre
# réglages du programme, dans « Tournois et programme ».
JEUX = "Jeux et boîtes"
TOURNOIS = "Tournois et programme"


@pytest.mark.parametrize("chemin,attendu", [
    ("/admin", "accueil"),
    ("/admin/jeu/KINGDOMINO", (JEUX, "jeux")),                # fiche d'un jeu
    ("/admin/jeu/KINGDOMINO/rattacher", (JEUX, "jeux")),
    ("/admin/jeu/K/exemplaire/001/retirer", (JEUX, "jeux")),
    ("/admin/jeu-nouveau", (JEUX, "jeu_nouveau")),            # pas « /admin/jeu/ »
    ("/admin/etiquettes/ephemeres/liberer", (JEUX, "etiquettes")),
    ("/admin/sauvegarde/archives/x.zip", "donnees"),
    ("/admin/evenement/editions/3/supprimer", "evenement"),
    ("/admin/rendez-vous/12", "rdv"),
    ("/admin/rendez-vous/valises/4/retour", "valises"),       # le plus long début
    ("/admin/rendez-vous/bilan", "bilan"),
    ("/admin/rendez-vous/publier", "publier"),                # programme du mois
    ("/admin/rendez-vous/publier/programme.png", "publier"),
    ("/admin/creneaux/importer/coller", (TOURNOIS, "importer")),
    ("/admin/jeux-demandes/purger", (JEUX, "demandes")),
    ("/admin/palmares/purger", "palmares"),
    ("/admin/organisation-interne/purger", "interne"),
    ("/admin/rangement/ranger", (JEUX, "rangement")),
    ("/programme/gestion/en-lot", (TOURNOIS, "programme")),
    ("/planning/admin/3/case/1/2", "planning"),
    ("/admin/cloturer-prets", "accueil"),                     # confirmation : tableau de bord
    ("/admin/formation/reinitialiser", "accueil"),
    ("/programme", None),                                     # hors administration
    ("/planning", None),
    ("/adminx", None),
])
def test_rattachement_des_pages(chemin, attendu):
    if isinstance(attendu, tuple):
        section, cle = sections.page_de(chemin)
        assert (section.nom, cle) == attendu
        assert admin_menu.entree_de(chemin) is None
    else:
        assert admin_menu.entree_de(chemin) == attendu


# ---------------------------------------------------------------------------
# 2. Le cadre sur chaque page d'administration
# ---------------------------------------------------------------------------
def test_chaque_page_d_administration_rend_le_cadre(admin):
    pages = _pages_admin()
    assert "/admin/jeux" in pages and "/programme/gestion" in pages
    vues = 0
    for chemin in pages:
        r = admin.get(chemin)
        if r.status_code == 404 and chemin == "/admin/formation/reinitialiser":
            continue                                          # hors mode formation
        assert r.status_code == 200, chemin
        # Une redirection mène ailleurs (confirmation sans paramètre) : on juge
        # la page servie.
        servi = r.url.path
        # Lot grand-ecran-3 : une page `/admin/…` relève de l'administration
        # OU de « Jeux et boîtes » (ses outils du bureau) ; chacune son cadre.
        # Lot grand-ecran-4 : ou de « Tournois et programme » (réglages du
        # programme, et `/programme/gestion`).
        section, cle = sections.page_de(servi)
        assert section.nom in ("Administration", JEUX, TOURNOIS), servi
        assert (admin_menu.entree_de(servi) is not None) == (section is admin_menu.SECTION)
        nav = _lateral(r.text)
        assert nav is not None, servi
        assert r.text.count('class="adm-lateral"') == 1, servi
        courantes = _courantes(nav)
        attendue = section.accueil if cle == "accueil" else section.entrees[cle]
        assert courantes == [attendue.url], (servi, courantes)
        fil = _fil(r.text)
        if cle == "accueil" and servi == "/admin":
            assert fil is None                                # pas de fil sur le tableau de bord
        else:
            # « ← Administration · groupe » ; sur un outil de « Jeux et
            # boîtes », « ← Administration · Jeux et boîtes » (arbitrage B du
            # lot 3) ; sur une page de « Tournois et programme », le groupe
            # d'avant, « L'événement » (`Fil.lieu`, lot grand-ecran-4).
            assert fil is not None and "Administration" in fil, servi
            if section is admin_menu.SECTION:
                groupe = next((t for t, cles in admin_menu.GROUPES if cle in cles), None)
            else:
                groupe = section.fil.lieu or section.nom
            if groupe:
                assert groupe in fil, (servi, fil)
        # Deux <nav> de noms distincts ; « Se déconnecter » en dernier dans
        # l'administration, le renvoi vers elle en dernier dans les autres.
        assert f'aria-label="{section.nom}"' in r.text.replace("&#39;", "'")
        assert 'aria-label="Menu principal"' in r.text
        if section is admin_menu.SECTION:
            assert nav.rstrip().endswith('<a href="/admin/logout">Se déconnecter</a></p>')
        else:
            assert re.findall(r'href="([^"]*)"', nav)[-1] == "/admin", servi
        vues += 1
    assert vues >= 30


def test_une_fiche_de_jeu_se_rattache_a_rechercher_un_jeu(admin):
    conn = _conn()
    try:
        jeu = services.creer_jeu(conn, "Kingdomino")
    finally:
        conn.close()
    ref = jeu["reference_titre"]
    html = admin.get(f"/admin/jeu/{ref}").text
    assert _courantes(_lateral(html)) == ["/admin/jeux"]
    assert "Jeux et boîtes" in _fil(html)


def test_le_bandeau_lateral_ne_lit_pas_les_modules(admin, monkeypatch):
    """L'administration montre toutes les entrées, module désactivé compris.
    Page de l'administration elle-même : `/admin/jeux` relève de « Jeux et
    boîtes » depuis le lot grand-ecran-3."""
    html = admin.get("/admin/evenement").text
    nav = _lateral(html)
    for e in admin_menu.ENTREES.values():
        if not e.externe:
            assert f'href="{e.url}"' in nav, e.url


def test_lien_du_site_de_formation_sous_sa_condition(admin, monkeypatch):
    from app.templating import templates
    # `/admin/evenement` : une page de l'administration (lot grand-ecran-3).
    assert "Site de formation" not in _lateral(admin.get("/admin/evenement").text)
    monkeypatch.setitem(templates.env.globals, "formation_url", "https://formation.example.fr")
    nav = _lateral(admin.get("/admin/evenement").text)
    assert 'href="https://formation.example.fr" target="_blank" rel="noopener"' in nav
    # Le lien de formation reste à l'administration : rien dans « Jeux et boîtes ».
    assert "Site de formation" not in _lateral(admin.get("/admin/jeux").text)
    monkeypatch.setitem(templates.env.globals, "mode_formation", True)
    assert "Site de formation" not in _lateral(admin.get("/admin/evenement").text)


# ---------------------------------------------------------------------------
# 3. Ni cadre ni fil hors session d'administration
# ---------------------------------------------------------------------------
# `/programme/gestion` a quitté cette liste au lot grand-ecran-4 : elle prend
# la colonne « Tournois et programme », bénévole compris (test suivant).
@pytest.mark.parametrize("chemin", ["/planning/admin"])
def test_page_partagee_sans_cadre_pour_le_benevole(benevole, visiteur, chemin):
    for client in (benevole, visiteur):
        html = client.get(chemin).text
        assert 'class="adm-lateral"' not in html
        assert 'class="adm-fil"' not in html
        assert 'class="adm-cadre"' not in html


def test_programme_et_tournois_colonne_pour_le_benevole_sans_fil(benevole, visiteur):
    """Lot grand-ecran-4 : la page passe à « Tournois et programme », au
    niveau bénévole. Le bénévole y a la colonne, sans fil (sa barre du bas
    suffit) ; le visiteur reste refusé, sans cadre."""
    html = benevole.get("/programme/gestion").text
    assert html.count('class="adm-lateral"') == 1
    assert 'aria-label="Tournois et programme"' in html
    assert 'class="adm-fil"' not in html
    html = visiteur.get("/programme/gestion").text
    assert 'class="adm-lateral"' not in html and 'class="adm-cadre"' not in html


def test_connexion_sans_cadre(visiteur):
    html = visiteur.get("/admin").text
    assert 'name="mot_de_passe"' in html
    assert 'class="adm-lateral"' not in html and 'class="adm-fil"' not in html


def test_page_hors_administration_sans_cadre(admin):
    for chemin in ("/programme", "/stats"):
        html = admin.get(chemin).text
        assert 'class="adm-lateral"' not in html and 'class="adm-fil"' not in html
    # Lot grand-ecran-3 : le catalogue est l'accueil de « Jeux et boîtes » ;
    # il porte le cadre de cette section, jamais celui de l'administration,
    # et pas de fil (accueil).
    html = admin.get("/catalogue").text
    assert 'aria-label="Administration"' not in html and 'class="adm-fil"' not in html
    assert html.count('class="adm-lateral"') == 1


# ---------------------------------------------------------------------------
# 4. Bandeau « page d'ordinateur »
# ---------------------------------------------------------------------------
def test_bandeau_ordinateur_sur_les_pages_marquees_seulement(admin):
    for chemin in _pages_admin():
        r = admin.get(chemin)
        if r.status_code != 200:
            continue
        section, cle = sections.page_de(r.url.path)          # lot grand-ecran-3
        attendu = cle != "accueil" and section.entrees[cle].ordinateur
        assert ('adm-ordinateur' in _main(r.text)) is attendu, r.url.path
        if attendu:
            assert "Écran fortement conseillé sur ordinateur" in r.text


def _blocs_media(css):
    """Les blocs @media de premier niveau : [(condition, corps)]."""
    blocs, i = [], 0
    while (i := css.find("@media", i)) != -1:
        ouverture = css.index("{", i)
        profondeur, j = 1, ouverture + 1
        while profondeur:
            profondeur += {"{": 1, "}": -1}.get(css[j], 0)
            j += 1
        blocs.append((css[i + 6:ouverture].strip(), css[ouverture + 1:j - 1]))
        i = j
    return blocs


def test_bandeau_ordinateur_masque_a_partir_de_640():
    blocs = [c for c, corps in _blocs_media(CSS)
             if re.search(r"\.adm-ordinateur\s*\{\s*display:\s*none;", corps)
             and c != "print"]
    assert blocs == ["(min-width: 640px)"]


# ---------------------------------------------------------------------------
# 5. Un seul seuil pour le menu et le bandeau latéral
# ---------------------------------------------------------------------------
def test_seuil_du_menu_egal_au_seuil_du_bandeau_lateral():
    menu = [c for c, corps in _blocs_media(CSS)
            if re.search(r"\.barre\s*\{\s*display:\s*none;", corps)]
    cadre = [c for c, corps in _blocs_media(CSS)
             if re.search(r"\.adm-lateral\s*\{\s*display:\s*block;", corps)]
    assert len(menu) == 1 and len(cadre) == 1
    assert menu == cadre == ["(min-width: 1024px)"]
    # La bascule du menu large est dans le même bloc que la barre.
    corps_menu = next(corps for c, corps in _blocs_media(CSS)
                      if re.search(r"\.barre\s*\{\s*display:\s*none;", corps))
    assert re.search(r"\.menu-large\s*\{\s*display:\s*block;", corps_menu)


def test_bandeau_lateral_defile_avec_la_page():
    # Plus haut que l'écran : collant, il cachait quatre groupes sur six
    # derrière un défilement interne sans barre visible (macOS).
    regles = re.findall(r"\.adm-lateral\s*\{([^}]*)\}", CSS)
    assert regles
    for corps in regles:
        assert not re.search(r"position:\s*sticky|overflow(-y)?:\s*(auto|scroll)", corps)


# ---------------------------------------------------------------------------
# 6. Clôture et réinitialisation : une page de confirmation
# ---------------------------------------------------------------------------
@pytest.fixture
def pret_ouvert(bases):
    conn = _conn()
    try:
        jeu = services.creer_jeu(conn, "Azul")
        id_ex = conn.execute("SELECT id_exemplaire FROM exemplaires WHERE reference_titre = ?",
                             (jeu["reference_titre"],)).fetchone()[0]
        services.preter(conn, id_ex)
    finally:
        conn.close()
    return id_ex


def _ouvert(id_ex):
    conn = _conn()
    try:
        return services.pret_en_cours(conn, id_ex) is not None
    finally:
        conn.close()


@pytest.fixture
def lignes_journal(monkeypatch):
    lignes = []
    vraie = journal.journaliser
    monkeypatch.setattr(journal, "journaliser",
                        lambda *a, **k: lignes.append(a[1:3]) or vraie(*a, **k))
    return lignes


def test_cloture_get_rend_la_confirmation(admin, pret_ouvert, lignes_journal):
    html = admin.get("/admin/cloturer-prets").text
    assert "<h1>Clôturer tous les prêts</h1>" in html
    assert 'name="confirmation" value="oui"' in html
    assert '<a class="lien lien-cible" href="/admin">Annuler</a>' in html
    assert _ouvert(pret_ouvert) and lignes_journal == []


def test_cloture_ne_presse_pas_d_exporter_les_statistiques(admin, pret_ouvert):
    # La clôture ne supprime aucun prêt et les statistiques écartent les
    # retours qu'elle crée : le rappel « exporter avant de clôturer » (hérité
    # d'avant les éditions) laissait croire à une perte. Ni le tableau de bord
    # ni la confirmation ne doivent le réintroduire.
    for url in ("/admin", "/admin/cloturer-prets"):
        html = " ".join(admin.get(url).text.split())
        assert "avant de clôturer" not in html
        assert "restent consultables et exportables après la clôture" in html


BOUTON_CLOTURE = 'href="/admin/cloturer-prets"'
RIEN_A_CLOTURER = "Rien à clôturer : aucun prêt ni sortie en cours."


def test_bouton_cloture_masque_sans_rien_a_cloturer(admin):
    html = admin.get("/admin").text
    assert BOUTON_CLOTURE not in html and RIEN_A_CLOTURER in html
    # L'adresse reste ouverte : ne jamais bloquer.
    assert admin.get("/admin/cloturer-prets").status_code == 200


def test_bouton_cloture_present_avec_un_pret_puis_masque_apres(admin, pret_ouvert):
    html = admin.get("/admin").text
    assert BOUTON_CLOTURE in html and RIEN_A_CLOTURER not in html
    apres = admin.post("/admin/cloturer-prets", data={"confirmation": "oui"}).text
    assert BOUTON_CLOTURE not in apres and RIEN_A_CLOTURER in apres


@pytest.mark.parametrize("requete", [
    "INSERT INTO annonces_ecran (texte, posee_le, expire_le) "
    "VALUES ('Tournoi à 15 h', '2026-01-01T10:00:00', '2026-01-01T12:00:00')",
    "INSERT INTO tombola_editions (ouverte_le) VALUES ('2026-01-01T10:00:00')",
    "INSERT OR REPLACE INTO pochettes (numero_pochette, occupe, ecartee) VALUES (1, 0, 1)",
])
def test_bouton_cloture_present_sans_pret_si_la_cloture_a_autre_chose_a_faire(
        admin, bases, requete):
    # Sans prêt en cours, la clôture efface encore les annonces, termine la
    # tombola et remet en service les pochettes écartées : le bouton reste.
    conn = _conn()
    try:
        conn.execute(requete)
        conn.commit()
    finally:
        conn.close()
    assert BOUTON_CLOTURE in admin.get("/admin").text


def test_cloture_sans_confirmation_ne_cloture_rien(admin, pret_ouvert, lignes_journal):
    r = admin.post("/admin/cloturer-prets")
    assert r.status_code == 200
    assert 'role="alert"' in r.text and "rien n'a été clôturé" in r.text.replace("&#39;", "'")
    assert 'aria-invalid="true"' in r.text
    assert _ouvert(pret_ouvert)
    assert lignes_journal == []


def test_cloture_avec_confirmation_cloture(admin, pret_ouvert, lignes_journal):
    r = admin.post("/admin/cloturer-prets", data={"confirmation": "oui"})
    assert r.status_code == 200 and "1 prêt(s)/sortie(s) clôturé(s)" in r.text
    assert not _ouvert(pret_ouvert)
    assert ("pret", "cloture_prets") in lignes_journal


def test_cloture_reservee_a_l_administrateur(benevole, pret_ouvert):
    assert benevole.get("/admin/cloturer-prets", follow_redirects=False).status_code == 303
    benevole.post("/admin/cloturer-prets", data={"confirmation": "oui"}, follow_redirects=False)
    assert _ouvert(pret_ouvert)


@pytest.mark.parametrize("etat,nommee", [
    ("tous", True), ("benevoles", True), ("discret", True), ("desactive", False),
])
def test_confirmation_nomme_la_tombola_selon_son_module(admin, etat, nommee):
    conn = _conn()
    try:
        services.ecrire_parametre(conn, "module_tombola", etat)
    finally:
        conn.close()
    html = admin.get("/admin/cloturer-prets").text
    assert ("La tombola sera terminée" in html) is nommee
    assert "Les annonces de l'écran de salle seront effacées." in html


@pytest.fixture
def formation_active(monkeypatch):
    from app import formation
    from app.routes import admin as admin_routes
    from app.templating import templates
    monkeypatch.setattr(admin_routes, "MODE_FORMATION", True)
    monkeypatch.setitem(templates.env.globals, "mode_formation", True)
    appels = []
    monkeypatch.setattr(formation, "peupler", lambda: appels.append(1) or {
        "jeux": 1, "catalogue": "fictif", "tournois": 1, "benevoles": 1})
    return appels


def test_formation_confirmation_puis_reinitialisation(admin, formation_active, lignes_journal):
    html = admin.get("/admin/formation/reinitialiser").text
    assert "<h1>Réinitialiser les données de formation</h1>" in html
    assert "Tout ce qui a été modifié pendant cette session sera perdu." in html
    assert formation_active == []
    r = admin.post("/admin/formation/reinitialiser")
    assert 'role="alert"' in r.text and formation_active == [] and lignes_journal == []
    r = admin.post("/admin/formation/reinitialiser", data={"confirmation": "oui"})
    assert "réinitialisées" in r.text and formation_active == [1]
    assert ("admin", "formation_reinitialisee") in lignes_journal


def test_formation_404_hors_mode_formation(admin):
    assert admin.get("/admin/formation/reinitialiser").status_code == 404
    assert admin.post("/admin/formation/reinitialiser",
                      data={"confirmation": "oui"}).status_code == 404
    assert 'href="/admin/formation/reinitialiser"' not in admin.get("/admin").text


# ---------------------------------------------------------------------------
# 7. « À traiter »
# ---------------------------------------------------------------------------
def _a_traiter(html):
    m = re.search(r'<ul class="adm-a-traiter">(.*?)</ul>', html, re.S)
    return m.group(1) if m else None


def test_a_traiter_absent_quand_rien_a_traiter(admin):
    html = admin.get("/admin").text
    assert "À traiter" not in html and _a_traiter(html) is None


def test_a_traiter_jeton_bientot_expire(admin, monkeypatch):
    monkeypatch.setattr(supervision, "etat_jeton", lambda conn: {
        "defini": True, "expire": False, "bientot": True,
        "expire_iso": "2026-12-07T22:59:00+00:00"})
    bloc = _a_traiter(admin.get("/admin").text)
    assert bloc.count("<li>") == 1
    assert "Accès bénévole" in bloc and "expire le" in bloc and 'href="/admin/jeton"' in bloc


def test_a_traiter_jeton_expire(admin, monkeypatch):
    monkeypatch.setattr(supervision, "etat_jeton", lambda conn: {
        "defini": True, "expire": True, "bientot": False,
        "expire_iso": "2026-12-01T22:59:00+00:00"})
    bloc = _a_traiter(admin.get("/admin").text)
    assert "expiré le" in bloc and 'href="/admin/jeton"' in bloc


def test_a_traiter_signalements(admin, monkeypatch):
    monkeypatch.setattr(services, "compter_signalements_ouverts", lambda conn: 3)
    bloc = _a_traiter(admin.get("/admin").text)
    assert bloc.count("<li>") == 1
    assert "3" in bloc and "signalements ouverts" in bloc and 'href="/admin/signalements"' in bloc


def test_a_traiter_qr_ephemeres_apres_la_cloture(admin, monkeypatch):
    monkeypatch.setattr(services, "codes_ephemeres_nommes", lambda conn: ["X01", "X02"])
    # Pendant l'événement : rien (un QR nommé y est normal).
    assert _a_traiter(admin.get("/admin").text) is None
    bloc = _a_traiter(admin.post("/admin/cloturer-prets", data={"confirmation": "oui"}).text)
    assert "QR éphémères" in bloc and "sont encore nommés" in bloc
    assert 'href="/admin/etiquettes/ephemeres/liberer"' in bloc


# ---------------------------------------------------------------------------
# 8. Plus de confirm() sur le tableau de bord
# ---------------------------------------------------------------------------
def test_aucun_confirm_dans_le_tableau_de_bord():
    gabarit = (RACINE / "app" / "templates" / "admin_dashboard.html").read_text(encoding="utf-8")
    assert 'onsubmit="return confirm(' not in gabarit and "onsubmit" not in gabarit
    assert 'type="submit"' not in gabarit           # deux liens vers une confirmation


def test_tuiles_du_tableau_de_bord(admin):
    html = admin.get("/admin").text
    tuiles = html.split('class="carte adm-tuiles-accueil"')[1].split("</section>")[0]
    for _, cles in admin_menu.GROUPES:
        for c in cles:
            e = admin_menu.ENTREES[c]
            if not e.externe:
                assert f'href="{e.url}"' in tuiles, e.url
    assert tuiles.count("(conseillé sur ordinateur)") == 3     # sans Étiquettes
    assert 'aria-current' not in tuiles


# ---------------------------------------------------------------------------
# 9. « Rendez-vous » et « Communication » (lot menu-admin-1)
# ---------------------------------------------------------------------------
def test_groupe_rendez_vous_inchange_sauf_son_nom():
    assert dict(admin_menu.GROUPES)["Rendez-vous"] == [
        "rdv", "rdv_creer", "valises", "publier", "bilan"]
    assert "Hors événement" not in dict(admin_menu.GROUPES)
    e = admin_menu.ENTREES["publier"]
    assert (e.libelle, e.url) == ("Communication", "/admin/rendez-vous/publier")


def test_communication_titre_fil_et_liens(admin):
    e = admin_menu.ENTREES["publier"]
    html = admin.get(e.url).text
    assert re.findall(r"<h1[^>]*>(.*?)</h1>", html) == [e.libelle]
    assert re.search(r"<title>\s*Communication — Administration", html)
    assert _fil(html).replace("&nbsp;", " ") == "← Administration·Rendez-vous"
    assert "Programme du mois" not in _lateral(html)
    # Le calendrier y mène sous ce nom.
    assert f'href="{e.url}">{e.libelle}</a>' in admin.get("/admin/rendez-vous").text


@pytest.mark.parametrize("cle", ["rdv", "rdv_creer", "valises", "publier", "bilan"])
def test_aucune_redite_dans_le_fil_des_rendez_vous(admin, cle):
    """« ← Administration · Rendez-vous » au-dessus de « Calendrier des
    rendez-vous » : jamais « Rendez-vous · Rendez-vous »."""
    e = admin_menu.ENTREES[cle]
    html = admin.get(e.url).text
    fil = _fil(html).replace("&nbsp;", " ")
    assert fil == "← Administration·Rendez-vous", (cle, fil)
    h1 = re.findall(r"<h1[^>]*>(.*?)</h1>", html)[0]
    assert h1 != "Rendez-vous" and not h1.startswith("Rendez-vous"), (cle, h1)
