"""
LE KIT DE PUBLICATION des rendez-vous (série soirees, lot 5 ;
app/kit_publication.py).

Ce fichier vérifie :

1. les visuels : PNG aux bonnes dimensions dans les deux formats ; un
   intitulé, un lieu et une adresse aux longueurs maximales TIENNENT dans
   l'image (boîtes englobantes calculées, pas l'œil) ; caractère absent de la
   police retiré ; logo très large ou très haut dans son cadre ; sans logo ;
   programme vide (aucune image) et chargé (plusieurs images, texte à sa
   taille) ;
2. les couleurs : contrastes MESURÉS sur six thèmes limites, et le dessin
   qui emploie bien les couleurs de la palette ;
3. les textes : date en toutes lettres, heures, lieu, adresse publique tirée
   de `BASE_URL`, annulation, programme et lettre, textes alternatifs ;
4. les écrans : rendez-vous à annoncer, non annoncé (« Annoncer
   publiquement » en un geste), annulé (texte sans visuel), passé ; programme
   du mois ; script de partage et son repli (lien de téléchargement) ;
5. les gardes, l'absence de tout fichier écrit et de toute ligne de journal.

Lieux et identité FICTIFS seulement : « Le Bar du Coin », « La
Médiathèque », « Ludothèque des Essais ».
"""

from __future__ import annotations

import io
import json
from datetime import timedelta

import pytest
from PIL import Image

from app import kit_publication as kit
from app import rendez_vous, services
from tests.test_jeux_rendez_vous import LUNDI, _lu, _ponctuel, maintenant_fixe  # noqa: F401
from tests.test_rendez_vous import _lieu, admin, bases, conn  # noqa: F401

ASSO = "Ludothèque des Essais"
BASE = "https://ludotex.example"
R = "/admin/rendez-vous"

# Les six thèmes limites du prompt : blanc, noir, très clair (jaune pâle),
# très sombre, rouge vif, et la couleur par défaut.
THEMES = ("#ffffff", "#000000", "#fff6b0", "#0b0b1a", "#ff0000",
          services.COULEUR_ASSOCIATION_DEFAUT)

TITRE_LONG = ("Grande fête du jeu de société du quartier avec tournois, démos, "
              "goûter et surprises")[:rendez_vous.LONGUEUR_NOM]
LIEU_LONG = ("La Médiathèque, salle des conférences du deuxième étage, aile nord, "
             "après l'accueil")[:rendez_vous.LONGUEUR_NOM]
ADRESSE_LONGUE = ("12 avenue des Très Longues Adresses Fictives, bâtiment C, escalier 4, "
                  "porte au fond du couloir à gauche, 99999 Ville-des-Essais-sur-Mer, "
                  "France métropolitaine, troisième sonnette")[:rendez_vous.LONGUEUR_ADRESSE]


def _rdv(**kw) -> dict:
    """Un rendez-vous tel que `rendez_vous.lire` le rend (sans base)."""
    d = {"id_rendez_vous": 1, "date": "2026-12-01", "heure_debut": "20:00", "heure_fin": "23:00",
         "type": "soiree", "intitule": "Soirée jeux", "regulier_nom": None,
         "lieu_nom": "Le Bar du Coin", "lieu_adresse": "1 rue des Essais",
         "annonce_publique": 1, "annule": 0, "motif_annulation": None}
    d.update(kw)
    d["type_txt"] = rendez_vous.TYPES[d["type"]]
    d["titre"] = d["intitule"] or d["regulier_nom"] or d["type_txt"]
    d["date_txt"] = rendez_vous.libelle_date(d["date"])
    d["heures_txt"] = rendez_vous.libelle_heures(d["heure_debut"], d["heure_fin"])
    return d


def _dans_l_image(visuel: kit.Visuel, format_: str):
    """Chaque ligne posée tient dans les marges, sans chevaucher ni sa voisine ni le logo."""
    largeur, hauteur = kit.FORMATS[format_]["largeur"], kit.FORMATS[format_]["hauteur"]
    assert visuel.image.size == (largeur, hauteur)
    boites = sorted((b for _, b in visuel.boites), key=lambda b: b[1])
    for x0, y0, x1, y1 in boites:
        # Quelques pixels de jambage (un « J » déborde à gauche de son point
        # d'origine) restent dans la marge, loin du bord.
        assert x0 >= kit.MARGE - 6 and x1 <= largeur - kit.MARGE + 6, (x0, x1)
        assert y0 >= 0 and y1 <= hauteur - kit.MARGE // 2, (y0, y1)
        if visuel.logo:
            lx0, ly0, lx1, ly1 = visuel.logo
            assert x1 <= lx0 or x0 >= lx1 or y1 <= ly0 or y0 >= ly1, "texte sur le logo"
    for (_, _, _, bas), (_, haut, _, _) in zip(boites, boites[1:]):
        assert bas <= haut + 2, "deux lignes se chevauchent"


@pytest.fixture
def logo_depose(bases):
    """Dépose un logo dans le `data/` de la base de test ; rend une fonction (l, h)."""
    from app import logo

    def deposer(largeur, hauteur):
        Image.new("RGBA", (largeur, hauteur), (10, 20, 30, 255)).save(
            logo.chemin_regle(logo.NOM_LOGO))
        return logo.chemin_regle(logo.NOM_LOGO)
    return deposer


# ---------------------------------------------------------------------------
# 1. Les visuels
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("format_", list(kit.FORMATS))
def test_le_visuel_d_un_rendez_vous_est_un_png_aux_bonnes_dimensions(format_):
    png = kit.visuel_rendez_vous(_rdv(), format_=format_, couleur=None,
                                 nom_association=ASSO).png()
    image = Image.open(io.BytesIO(png))
    assert image.format == "PNG"
    assert image.size == (kit.FORMATS[format_]["largeur"], kit.FORMATS[format_]["hauteur"])


@pytest.mark.parametrize("format_", list(kit.FORMATS))
def test_intitule_lieu_et_adresse_aux_longueurs_maximales_tiennent(format_, bases, logo_depose):
    visuel = kit.visuel_rendez_vous(
        _rdv(intitule=TITRE_LONG, lieu_nom=LIEU_LONG, lieu_adresse=ADRESSE_LONGUE,
             type="evenement_exterieur", heure_debut="18:30", heure_fin="01:30"),
        format_=format_, couleur="#ff0000", nom_association="Ludothèque des Essais " * 4,
        chemin_logo=logo_depose(400, 400),
        adresse_publique="un-tres-long-sous-domaine-fictif.ludotex.example/rendez-vous")
    _dans_l_image(visuel, format_)
    assert visuel.echelle >= kit.ECHELLE_MIN
    poses = " ".join(t for t, _ in visuel.boites)
    assert "1 h 30 (le lendemain)" in poses
    assert "Grande fête" in poses and "Médiathèque" in poses and "12 avenue" in poses


def test_un_intitule_ordinaire_garde_sa_taille_sans_points_de_suspension():
    visuel = kit.visuel_rendez_vous(_rdv(), format_="carre", couleur=None, nom_association=ASSO)
    assert visuel.echelle == 1.0
    assert not any(kit.ELLIPSE in t for t, _ in visuel.boites)


def test_un_mot_plus_large_que_l_image_est_coupe_jamais_deborde():
    visuel = kit.visuel_rendez_vous(_rdv(intitule="Ludo" * 30), format_="carre", couleur=None,
                                    nom_association=ASSO)
    _dans_l_image(visuel, "carre")


def test_accents_apostrophes_et_guillemets_sont_dessines():
    assert kit.texte_dessinable("L’été « Ça joue » — fête… À l'œil") == \
        "L’été « Ça joue » — fête… À l'œil"


def test_un_caractere_absent_de_la_police_est_retire_jamais_un_carre_vide():
    assert kit.texte_dessinable("Soirée 🎲 jeux") == "Soirée jeux"
    assert kit.texte_dessinable("Jeux‍\x07 du\nsoir") == "Jeux du soir"
    visuel = kit.visuel_rendez_vous(_rdv(intitule="Soirée 🎲 jeux 🧩"), format_="carre",
                                    couleur=None, nom_association=ASSO)
    poses = "".join(t for t, _ in visuel.boites)
    assert "🎲" not in poses and "🧩" not in poses and "Soirée jeux" in poses
    for texte, _ in visuel.boites:
        assert all(kit._dans_la_police(c) or c.isspace() for c in texte)


def test_sans_logo_depose_aucun_logo_et_la_mise_en_page_tient(bases):
    from app import logo
    assert not logo.logo_regle()
    visuel = kit.visuel_rendez_vous(_rdv(), format_="carre", couleur=None, nom_association=ASSO,
                                    chemin_logo=None, adresse_publique="ludotex.example/rendez-vous")
    assert visuel.logo is None
    _dans_l_image(visuel, "carre")


@pytest.mark.parametrize("dims", [(2000, 100), (100, 2000), (40, 40)])
@pytest.mark.parametrize("format_", list(kit.FORMATS))
def test_un_logo_tres_large_ou_tres_haut_entre_dans_son_cadre(format_, dims, logo_depose):
    visuel = kit.visuel_rendez_vous(_rdv(), format_=format_, couleur=None, nom_association=ASSO,
                                    chemin_logo=logo_depose(*dims),
                                    adresse_publique="ludotex.example/rendez-vous")
    x0, y0, x1, y1 = visuel.logo
    cote = 150 if format_ == "carre" else 220
    assert x1 - x0 <= cote and y1 - y0 <= cote
    assert abs((x1 - x0) / (y1 - y0) - dims[0] / dims[1]) < 0.1 * dims[0] / dims[1] + 0.05
    _dans_l_image(visuel, format_)


def test_un_logo_illisible_vaut_pas_de_logo(tmp_path):
    faux = tmp_path / "logo.png"
    faux.write_bytes(b"pas une image")
    visuel = kit.visuel_rendez_vous(_rdv(), format_="carre", couleur=None, nom_association=ASSO,
                                    chemin_logo=faux)
    assert visuel.logo is None


def _mois_charge(n, long=False):
    """`n` rendez-vous ; `long` : intitulés et lieux aux longueurs maximales."""
    if long:
        return [_rdv(id_rendez_vous=i, date=f"2026-12-{i:02d}", intitule=TITRE_LONG,
                     lieu_nom=LIEU_LONG, type="evenement_exterieur",
                     heure_debut="18:30", heure_fin="01:30")
                for i in range(1, n + 1)]
    return [_rdv(id_rendez_vous=i, date=f"2026-12-{i:02d}",
                 intitule="Soirée jeux coopératifs" if i % 2 else "",
                 lieu_nom="La Médiathèque" if i % 3 else "Le Bar du Coin",
                 type="intervention" if i % 2 else "soiree")
            for i in range(1, n + 1)]


def test_programme_charge_se_decoupe_et_garde_sa_taille():
    rdvs = _mois_charge(12)
    for format_, n_pages in (("carre", 3), ("story", 2)):
        pages = kit.pages_programme(rdvs, format_)
        assert len(pages) == n_pages
        assert sum(len(p) for p in pages) == 12
        for i, page in enumerate(pages, start=1):
            visuel = kit.visuel_programme(page, "Décembre 2026", format_=format_, couleur=None,
                                          nom_association=ASSO, page=i, nb_pages=n_pages,
                                          adresse_publique="ludotex.example/rendez-vous")
            _dans_l_image(visuel, format_)
            assert visuel.echelle == 1.0, (format_, i)
            assert f"NOS RENDEZ-VOUS — {i}/{n_pages}" in " ".join(t for t, _ in visuel.boites)


def test_programme_au_pire_reste_dans_l_image(logo_depose):
    """Nom d'association sur deux lignes, logo, une page pleine de longues lignes."""
    for format_ in kit.FORMATS:
        page = kit.pages_programme(_mois_charge(20, long=True), format_)[0]
        visuel = kit.visuel_programme(page, "Septembre 2026", format_=format_, couleur="#000000",
                                      nom_association="Ludothèque des Essais " * 4,
                                      chemin_logo=logo_depose(300, 300), page=1, nb_pages=3,
                                      adresse_publique="un-tres-long-sous-domaine-fictif."
                                                       "ludotex.example/rendez-vous")
        _dans_l_image(visuel, format_)
        assert visuel.echelle >= kit.ECHELLE_MIN


def test_programme_vide_aucune_page():
    assert kit.pages_programme([], "carre") == []


# ---------------------------------------------------------------------------
# 2. Les couleurs, mesurées
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("theme", THEMES)
def test_contrastes_mesures_sur_les_six_themes(theme):
    p = kit.Palette.du_theme(theme)
    # Nom de l'association sur le bandeau : 48 px et plus, mais on exige le
    # seuil du texte courant (4,5:1), plus strict que celui des grands titres.
    assert services.contraste(p.sur_bandeau, p.bandeau) >= 4.5
    assert services.contraste(p.texte, p.fond) >= 4.5
    assert services.contraste(p.accent, p.fond) >= 4.5      # type, dates (dès 34 px)
    if p.filet:
        # Le filet qui sépare un bandeau confondu avec le corps est un élément
        # graphique : 3:1 au moins sur le fond.
        assert services.contraste(p.accent, p.fond) >= 3


@pytest.mark.parametrize("theme", THEMES)
def test_le_dessin_emploie_les_couleurs_de_la_palette(theme):
    p = kit.Palette.du_theme(theme)
    image = kit.visuel_rendez_vous(_rdv(), format_="carre", couleur=theme,
                                   nom_association=ASSO).image
    hexa = "#%02x%02x%02x"
    assert hexa % image.getpixel((2, 2)) == p.bandeau
    assert hexa % image.getpixel((2, image.height - 2)) == p.fond
    couleurs = {hexa % c for _, c in image.getcolors(maxcolors=1 << 16)}
    assert {p.texte, p.accent, p.sur_bandeau} <= couleurs


def test_palette_sans_couleur_reglee_prend_le_theme_par_defaut():
    assert kit.Palette.du_theme(None) == kit.Palette.du_theme(services.COULEUR_ASSOCIATION_DEFAUT)


def test_bandeau_blanc_separe_du_corps_par_un_filet():
    assert kit.Palette.du_theme("#ffffff").filet
    assert not kit.Palette.du_theme("#ff0000").filet


# ---------------------------------------------------------------------------
# 3. Les textes
# ---------------------------------------------------------------------------
def test_texte_de_l_annonce():
    texte = kit.texte_annonce(_rdv(heure_fin="23:30"), BASE + "/rendez-vous")
    assert texte.splitlines() == [
        "Soirée : Soirée jeux",
        "Mardi 1er décembre 2026, de 20 h à 23 h 30",
        "Lieu : Le Bar du Coin, 1 rue des Essais",
        "",
        "Tous nos rendez-vous : https://ludotex.example/rendez-vous"]


def test_texte_sans_intitule_ne_redit_pas_le_type_et_sans_adresse():
    texte = kit.texte_annonce(_rdv(intitule="", lieu_adresse=None, heure_debut="22:00",
                                   heure_fin="01:00"), BASE)
    assert texte.splitlines()[:3] == ["Soirée", "Mardi 1er décembre 2026, de 22 h à 1 h (le lendemain)",
                                      "Lieu : Le Bar du Coin"]


def test_texte_d_annulation():
    texte = kit.texte_annulation(_rdv(annule=1, motif_annulation="Le bar est fermé"),
                                 BASE + "/rendez-vous")
    assert texte.startswith("Annulé : Soirée : Soirée jeux, prévu le mardi 1er décembre 2026, "
                            "de 20 h à 23 h.")
    assert "Le bar est fermé." in texte


def test_textes_alternatifs():
    alt = kit.alt_rendez_vous(_rdv(), ASSO)
    assert alt == ("Affiche de Ludothèque des Essais : Soirée : Soirée jeux, le mardi 1er "
                   "décembre 2026, de 20 h à 23 h, Le Bar du Coin, 1 rue des Essais.")
    alt = kit.alt_programme([_rdv(), _rdv(date="2026-12-08", intitule="")], "Décembre 2026", ASSO)
    assert alt.startswith("Programme de Ludothèque des Essais, décembre 2026 : Mardi 1er, 20 h – 23 h")
    assert "Mardi 8" in alt


def test_programme_et_lettre():
    rdvs = [_rdv(), _rdv(date="2026-12-08", intitule="", lieu_adresse=None)]
    texte = kit.texte_programme(rdvs, "Décembre 2026", BASE + "/rendez-vous")
    assert texte.splitlines()[0] == "Nos rendez-vous de décembre 2026"
    assert "- Mardi 1er décembre, de 20 h à 23 h : Soirée : Soirée jeux — Le Bar du Coin, " \
           "1 rue des Essais" in texte
    assert "- Mardi 8 décembre, de 20 h à 23 h : Soirée — Le Bar du Coin" in texte
    lettre = kit.texte_lettre(rdvs, "Décembre 2026", BASE + "/rendez-vous",
                              BASE + "/rendez-vous/agenda.ics")
    assert lettre.endswith("Ajouter tous nos rendez-vous à votre agenda : "
                           "https://ludotex.example/rendez-vous/agenda.ics")


def test_etat_du_kit():
    jour = LUNDI
    assert kit.etat_kit(_rdv(date="2026-11-29"), jour) == "passe"
    assert kit.etat_kit(_rdv(date=jour.isoformat()), jour) == "pret"
    assert kit.etat_kit(_rdv(annonce_publique=0, annule=1), jour) == "non_annonce"
    assert kit.etat_kit(_rdv(annule=1), jour) == "annule"


# ---------------------------------------------------------------------------
# 4. Les écrans
# ---------------------------------------------------------------------------
@pytest.fixture
def base_url(monkeypatch):
    monkeypatch.setenv("BASE_URL", BASE)


def test_fiche_d_un_rendez_vous_a_annoncer(admin, conn, maintenant_fixe, base_url):
    ident = _ponctuel(conn, LUNDI + timedelta(days=1), intitule="Soirée jeux")
    r = admin.get(f"{R}/{ident}")
    assert r.status_code == 200
    page = _lu(r)
    assert "Publier" in page and "Copier le texte" in page
    assert "Mardi 1er décembre 2026, de 20 h à 23 h" in page
    assert "https://ludotex.example/rendez-vous" in page
    # Le visuel, son texte alternatif en `alt`, et le repli sans script.
    assert f'src="{R}/{ident}/visuel.png?format=carre"' in r.text
    assert f'href="{R}/{ident}/visuel.png?format=carre" download="rendez-vous-2026-12-01-carre.png"' in r.text
    assert 'alt="Affiche de ' in r.text
    assert "Télécharger l&#39;image" in r.text or "Télécharger l'image" in r.text
    assert "navigator.share" in r.text and "navigator.canShare" in r.text
    assert "navigator.clipboard.writeText" in r.text
    # Les zones de texte n'appartiennent à aucun formulaire : rien ne revient au serveur.
    assert 'name="texte' not in r.text and 'name="alt' not in r.text
    story = admin.get(f"{R}/{ident}?format=story")
    assert f"{R}/{ident}/visuel.png?format=story" in story.text
    assert 'aria-current="true">Vertical (story)' in story.text


def test_fiche_d_un_rendez_vous_non_annonce_propose_de_l_annoncer(admin, conn, maintenant_fixe):
    ident = _ponctuel(conn, LUNDI + timedelta(days=1))
    conn.execute("UPDATE rendez_vous SET annonce_publique = 0 WHERE id_rendez_vous = ?", (ident,))
    conn.commit()
    r = admin.get(f"{R}/{ident}")
    assert "visuel.png" not in r.text and "Copier le texte" not in r.text
    assert "pas annoncé publiquement" in _lu(r)
    assert admin.get(f"{R}/{ident}/visuel.png").status_code == 404
    # « Annoncer publiquement » : un geste, le formulaire existant pré-rempli.
    debut = r.text.index('id="publier"')
    formulaire = r.text[debut:r.text.index("</form>", debut)]
    donnees = dict(__import__("re").findall(r'name="(\w+)" value="([^"]*)"', formulaire))
    retour = admin.post(f"{R}/{ident}/modifier", data=donnees, follow_redirects=False)
    assert retour.status_code == 303
    rdv = rendez_vous.lire(conn, ident)
    assert rdv["annonce_publique"] == 1 and rdv["intitule"] == "Soirée jeux"
    assert rdv["date"] == (LUNDI + timedelta(days=1)).isoformat()


def test_fiche_d_un_rendez_vous_annule_un_texte_sans_visuel(admin, conn, maintenant_fixe):
    ident = _ponctuel(conn, LUNDI + timedelta(days=1))
    rendez_vous.annuler(conn, ident, "Le bar est fermé")
    r = admin.get(f"{R}/{ident}")
    page = _lu(r)
    assert "Texte de l'annulation" in page and "Annulé : Soirée : Soirée jeux" in page
    assert "visuel.png" not in r.text
    assert admin.get(f"{R}/{ident}/visuel.png").status_code == 404


def test_fiche_d_un_rendez_vous_passe_pas_de_kit(admin, conn, maintenant_fixe):
    ident = _ponctuel(conn, LUNDI - timedelta(days=1))
    r = admin.get(f"{R}/{ident}")
    assert "il n'y a plus rien à annoncer" in _lu(r)
    assert "visuel.png" not in r.text and "navigator.share" not in r.text
    assert admin.get(f"{R}/{ident}/visuel.png").status_code == 404


def test_rendez_vous_du_jour_s_annonce_encore(admin, conn, maintenant_fixe):
    ident = _ponctuel(conn, LUNDI)
    r = admin.get(f"{R}/{ident}/visuel.png?format=story")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert Image.open(io.BytesIO(r.content)).size == (1080, 1920)
    assert 'filename="rendez-vous-2026-11-30-story.png"' in r.headers["content-disposition"]
    assert "private" in r.headers["cache-control"]


def test_programme_du_mois(admin, conn, maintenant_fixe, base_url):
    """Cinq rendez-vous dont un annulé et un non annoncé : trois au programme."""
    lieu = _lieu(conn, "La Médiathèque")
    ids = [_ponctuel(conn, LUNDI + timedelta(days=n), id_lieu=lieu, intitule=f"Soirée {n}")
           for n in (1, 3, 5, 7, 9)]
    rendez_vous.annuler(conn, ids[1], None)
    conn.execute("UPDATE rendez_vous SET annonce_publique = 0 WHERE id_rendez_vous = ?", (ids[2],))
    conn.commit()
    r = admin.get(f"{R}/publier?mois=2026-12")
    assert r.status_code == 200
    page = _lu(r)
    assert "Décembre 2026" in page and "Novembre 2026" in page        # mois courant et suivant
    assert "3 rendez-vous annoncés ; pas dans le programme : 1 annulé, 1 non annoncé." in page
    assert "Soirée 1" in page and "Soirée 7" in page and "Soirée 9" in page
    assert "Soirée 3" not in page and "Soirée 5" not in page
    assert "Pour la lettre" in page
    assert 'value="https://ludotex.example/rendez-vous"' in r.text
    assert 'value="https://ludotex.example/rendez-vous/agenda.ics"' in r.text
    assert f'{R}/publier/programme.png?mois=2026-12&amp;format=carre&amp;page=1' in r.text
    png = admin.get(f"{R}/publier/programme.png?mois=2026-12&format=story&page=1")
    assert png.status_code == 200
    assert Image.open(io.BytesIO(png.content)).size == (1080, 1920)
    assert admin.get(f"{R}/publier/programme.png?mois=2026-12&page=2").status_code == 404


def test_programme_charge_plusieurs_images(admin, conn, maintenant_fixe):
    lieu = _lieu(conn)
    for n in range(1, 8):
        _ponctuel(conn, LUNDI + timedelta(days=n), id_lieu=lieu)
    r = admin.get(f"{R}/publier?mois=2026-12")
    assert "Image 2 sur 2" in _lu(r)
    assert admin.get(f"{R}/publier/programme.png?mois=2026-12&page=2").status_code == 200


def test_programme_vide_une_phrase_et_aucune_image(admin, conn, maintenant_fixe):
    r = admin.get(f"{R}/publier")
    assert "rien à publier" in _lu(r)
    assert "programme.png" not in r.text
    assert "Pour la lettre" in _lu(r)          # les deux liens restent copiables
    assert admin.get(f"{R}/publier/programme.png").status_code == 404


def test_mois_hors_bornes_revient_au_mois_courant(admin, conn, maintenant_fixe):
    for mois in ("2025-01", "n'importe", "2031-12"):
        r = admin.get(f"{R}/publier?mois={mois}")
        assert r.status_code == 200
        assert "Ce mois n'est pas proposé" in _lu(r)
        assert "<h2>Novembre 2026</h2>" in r.text


# ---------------------------------------------------------------------------
# 5. Gardes, aucun fichier, aucun journal
# ---------------------------------------------------------------------------
ROUTES_NEUVES = (f"{R}/publier", f"{R}/publier?mois=2026-12",
                 f"{R}/publier/programme.png?mois=2026-12", f"{R}/1/visuel.png")


@pytest.mark.parametrize("chemin", ROUTES_NEUVES)
def test_routes_neuves_refusees_sans_session_admin(bases, conn, chemin):
    from tests.test_rendez_vous import _client
    _ponctuel(conn, LUNDI + timedelta(days=1))
    r = _client().get(chemin, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"].startswith("/admin?suite=")


def test_aucun_fichier_ecrit_aucune_ligne_de_journal(admin, conn, maintenant_fixe, bases,
                                                    monkeypatch):
    ident = _ponctuel(conn, LUNDI + timedelta(days=1))
    destinations = []
    origine = Image.Image.save

    def save(self, fp, *a, **kw):
        destinations.append(type(fp))
        return origine(self, fp, *a, **kw)
    monkeypatch.setattr(Image.Image, "save", save)
    avant = sorted(p.name for p in bases.rglob("*"))
    import os
    journal = os.environ["JOURNAL_PATH"]
    lignes_avant = open(journal, encoding="utf-8").read() if os.path.exists(journal) else ""
    for chemin in (f"{R}/{ident}", f"{R}/{ident}/visuel.png", f"{R}/{ident}/visuel.png?format=story",
                   f"{R}/publier?mois=2026-12", f"{R}/publier/programme.png?mois=2026-12"):
        assert admin.get(chemin).status_code == 200
    assert destinations and all(d is io.BytesIO for d in destinations)
    apres = sorted(p.name for p in bases.rglob("*"))
    assert [n for n in apres if n not in avant and not n.endswith(("-wal", "-shm"))] == []
    lignes_apres = open(journal, encoding="utf-8").read() if os.path.exists(journal) else ""
    neuves = [json.loads(l) for l in lignes_apres[len(lignes_avant):].splitlines() if l.strip()]
    assert [l for l in neuves if l.get("module") == "rendez_vous"] == []


def test_le_module_ne_lit_aucune_base():
    import ast
    import inspect
    arbre = ast.parse(inspect.getsource(kit))
    importes = {a.name for n in ast.walk(arbre) if isinstance(n, (ast.Import, ast.ImportFrom))
                for a in n.names} | {n.module for n in ast.walk(arbre)
                                     if isinstance(n, ast.ImportFrom) and n.module}
    assert not {"get_connection", "app.db", "app.tournoi", "app.planning", "sqlite3"} & importes
