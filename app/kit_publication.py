"""
KIT DE PUBLICATION des rendez-vous (série soirees, lot 5 ;
`docs/conception-rendez-vous.md` § 12).

Le bureau annonce ses rendez-vous sur un réseau social et dans sa lettre
d'information. LudoteX lui PRÉPARE de quoi publier, sans rien publier à sa
place : aucune API de réseau social, aucun jeton tiers, aucun envoi d'e-mail
(`docs/specification.md` § 11). Ce module fournit :

- deux VISUELS PNG dessinés par Pillow (un rendez-vous ; le programme du
  mois), en deux formats (`FORMATS`), rendus EN MÉMOIRE et jamais écrits sur
  disque ;
- les TEXTES : l'annonce d'un rendez-vous, l'annonce de son annulation, le
  programme du mois, sa variante pour la lettre, et le texte alternatif de
  chaque visuel. Le bureau les retouche à l'écran avant de copier ; rien de
  ce qu'il y tape ne revient au serveur (voir le gabarit `_kit_publication`).

INVARIANTS
----------
- Aucune connexion ici, aucune lecture de base : la ROUTE lit le rendez-vous,
  la couleur de thème, le nom de l'association et l'adresse publique, et les
  transmet (même règle que l'identité dans `planning` et `tournoi`).
- AUCUNE COULEUR EN DUR : toutes les couleurs d'un visuel dérivent de la
  couleur de thème par `services.nuances_theme` et `services.couleur_texte_sur`
  (voir `Palette`). Les contrastes sont MESURÉS par `services.contraste` dans
  `tests/test_kit_publication.py`, sur six thèmes limites.
- Aucun chemin de logo en dur : la route passe `logo.chemin_regle(NOM_LOGO)`
  quand le bureau a déposé un logo (`logo.logo_regle()`), sinon rien — voir
  `_logo`.
- Jamais de texte hors de l'image : retour à la ligne, puis réduction de
  taille bornée, puis points de suspension (`_composer`). Jamais de carré
  vide : un caractère que la police ne dessine pas est retiré
  (`texte_dessinable`).
"""

from __future__ import annotations

import io
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from app import services

# ---------------------------------------------------------------------------
# Formats
# ---------------------------------------------------------------------------
# Deux formats, au choix du bureau (arbitrage du lot, POINT 1) : le CARRÉ est
# celui d'une publication (il s'affiche entier dans le fil, sans recadrage) ;
# le VERTICAL, celui d'une story (plein écran du téléphone). Pas de paysage :
# dans le fil d'un téléphone, il est le plus petit des trois.
FORMATS = {
    "carre": {"largeur": 1080, "hauteur": 1080, "libelle": "Carré (publication)"},
    "story": {"largeur": 1080, "hauteur": 1920, "libelle": "Vertical (story)"},
}
FORMAT_DEFAUT = "carre"

# Nombre de rendez-vous au plus sur UNE image du programme. Au-delà, le
# programme se découpe en plusieurs images (« 1/2 », « 2/2 ») plutôt que de
# rapetisser le texte : une image de 1080 px s'affiche sur environ 400 px
# dans le fil d'un téléphone, et huit rendez-vous dans un carré y tombaient
# à 7 px de haut (essai du lot). Bornes choisies pour que des rendez-vous
# ordinaires gardent leur taille prévue (testé : échelle 1) ; aux longueurs
# maximales de tous les champs, l'image descend à 90-95 %.
PAR_IMAGE = {"carre": 4, "story": 7}

# La police versionnée (même fichier que les étiquettes). Elle n'a pas de
# graisse grasse : la hiérarchie se fait par la TAILLE et l'espacement, jamais
# par un faux gras dessiné (un trait doublé bave et se lit mal).
POLICE = Path(__file__).resolve().parent / "polices" / "DejaVuSans.ttf"

ELLIPSE = "…"
MARGE = 72                  # px, sur les quatre bords
ECHELLE_MIN = 0.6           # réduction bornée : jamais sous 60 % de la taille prévue
INTERLIGNE = 1.05           # en plus de l'interligne propre à la police (≈ 1,2)


@lru_cache(maxsize=256)
def police(taille: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(POLICE), taille)


# ---------------------------------------------------------------------------
# Caractères que la police ne dessine pas
# ---------------------------------------------------------------------------
# DejaVu Sans ne porte ni la plupart des émojis ni certains symboles : Pillow
# dessinerait alors le glyphe « absent » (un carré vide). On compare le dessin
# de chaque caractère à celui d'un point de code jamais attribué : identiques,
# le caractère n'est pas dans la police, et il est RETIRÉ (puis les espaces
# doublées sont resserrées). Retirer plutôt que remplacer par « ? » : un émoji
# tapé dans un intitulé est une décoration, sa disparition ne change pas le
# sens ; un « ? » le changerait.
_SONDE = 40


@lru_cache(maxsize=1)
def _glyphe_absent() -> tuple:
    masque = police(_SONDE).getmask("\U0010FFFD")
    return masque.size, bytes(masque)


@lru_cache(maxsize=4096)
def _dans_la_police(car: str) -> bool:
    masque = police(_SONDE).getmask(car)
    return (masque.size, bytes(masque)) != _glyphe_absent()


def texte_dessinable(texte: str | None) -> str:
    """Le texte sans caractère de contrôle ni caractère absent de la police."""
    texte = unicodedata.normalize("NFC", texte or "")
    garde = []
    for car in texte:
        if car in "\n\r\t":
            garde.append(" ")
        elif unicodedata.category(car).startswith("C"):
            continue            # contrôle, format (liant d'émoji), privé, non attribué
        elif car.isspace() or _dans_la_police(car):
            garde.append(car)
    return " ".join("".join(garde).split())


# ---------------------------------------------------------------------------
# Couleurs : tout dérive de la couleur de thème
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Palette:
    """
    Les quatre couleurs d'un visuel, TOUTES calculées :

    - `bandeau` : la couleur de thème elle-même, en aplat (nom de
      l'association) ;
    - `sur_bandeau` : noir ou blanc, `couleur_texte_sur(bandeau)` — 4,58:1 au
      pire, quelle que soit la couleur ;
    - `fond` : `fond_leger` du thème (luminosité 97 %), le corps de l'image ;
    - `texte` : `couleur_texte_sur(fond)` — le noir, en pratique, ≥ 18:1 ;
    - `accent` : `lisible` du thème, calculée pour atteindre 4,5:1 sur
      `fond_leger` (dates, type) — la couleur choisie quand elle s'y lit.

    Sur un thème BLANC ou très pâle, le bandeau se confond avec le corps : un
    filet à la couleur d'accent les sépare (`filet`), pour que le nom de
    l'association garde sa place lisible.
    """
    bandeau: str
    sur_bandeau: str
    fond: str
    texte: str
    accent: str

    @classmethod
    def du_theme(cls, couleur: str | None) -> "Palette":
        couleur = couleur or services.COULEUR_ASSOCIATION_DEFAUT
        n = services.nuances_theme(couleur)
        return cls(bandeau=couleur, sur_bandeau=n["texte"], fond=n["fond_leger"],
                   texte=services.couleur_texte_sur(n["fond_leger"]), accent=n["lisible"])

    @property
    def filet(self) -> bool:
        """Vrai quand le bandeau ne se distingue pas du corps (moins de 1,5:1)."""
        return services.contraste(self.bandeau, self.fond) < 1.5


# ---------------------------------------------------------------------------
# Mise en page d'un bloc de texte
# ---------------------------------------------------------------------------
@dataclass
class Bloc:
    """Un bloc de texte à poser : taille prévue, lignes au plus, couleur."""
    texte: str
    taille: int
    lignes_max: int
    couleur: str
    espace_avant: int = 0
    # Vrai : les points de suspension sont admis à toute échelle (une ligne du
    # programme, qui ne prend jamais deux lignes) ; ils ne font pas rapetisser
    # le reste de l'image.
    abrege: bool = False


@dataclass
class Compose:
    lignes: list[str]
    police: ImageFont.FreeTypeFont
    hauteur_ligne: int
    tronque: bool

    @property
    def hauteur(self) -> int:
        return self.hauteur_ligne * len(self.lignes)


def _largeur(texte: str, pol) -> float:
    return pol.getlength(texte)


def _couper_mot(mot: str, pol, largeur: int) -> list[str]:
    """Un mot plus large que la ligne (une adresse sans espace) : coupé au caractère."""
    morceaux, courant = [], ""
    for car in mot:
        if courant and _largeur(courant + car, pol) > largeur:
            morceaux.append(courant)
            courant = car
        else:
            courant += car
    if courant:
        morceaux.append(courant)
    return morceaux


def _avec_ellipse(ligne: str, pol, largeur: int) -> str:
    """La ligne raccourcie jusqu'à ce que « … » tienne au bout."""
    while ligne and _largeur(ligne.rstrip() + ELLIPSE, pol) > largeur:
        ligne = ligne[:-1]
    return ligne.rstrip(" ,;:·–—-") + ELLIPSE


def _composer(texte: str, taille: int, lignes_max: int, largeur: int) -> Compose:
    """Retour à la ligne aux espaces ; au-delà de `lignes_max`, points de suspension."""
    pol = police(max(8, taille))
    lignes: list[str] = []
    courant = ""
    for mot in texte.split():
        for morceau in (_couper_mot(mot, pol, largeur) if _largeur(mot, pol) > largeur else [mot]):
            essai = f"{courant} {morceau}".strip()
            if not courant or _largeur(essai, pol) <= largeur:
                courant = essai
            else:
                lignes.append(courant)
                courant = morceau
    if courant:
        lignes.append(courant)
    tronque = len(lignes) > lignes_max
    if tronque:
        lignes = lignes[:lignes_max]
        lignes[-1] = _avec_ellipse(lignes[-1], pol, largeur)
    ascent, descent = pol.getmetrics()
    return Compose(lignes, pol, round((ascent + descent) * INTERLIGNE), tronque)


def _composer_tout(blocs: list[Bloc], largeur: int, hauteur: int
                   ) -> tuple[float, list[Compose], int]:
    """
    La plus grande échelle (de 1 à `ECHELLE_MIN`, par pas de 5 %) où TOUS les
    blocs tiennent dans `hauteur` sans points de suspension. À l'échelle
    minimale, on accepte les points de suspension ; les nombres de lignes au
    plus sont choisis pour que la hauteur y tienne toujours (testé sur les
    longueurs maximales des champs).
    """
    echelle = 1.0
    while True:
        composes = [_composer(b.texte, round(b.taille * echelle), b.lignes_max, largeur)
                    for b in blocs]
        total = sum(c.hauteur + round(b.espace_avant * echelle)
                    for b, c in zip(blocs, composes) if b.texte)
        tronque = any(c.tronque for b, c in zip(blocs, composes) if not b.abrege)
        if (total <= hauteur and not tronque) or echelle <= ECHELLE_MIN:
            return echelle, composes, total
        echelle = max(ECHELLE_MIN, round(echelle - 0.05, 2))


# ---------------------------------------------------------------------------
# Le visuel rendu
# ---------------------------------------------------------------------------
@dataclass
class Visuel:
    """L'image, et les boîtes englobantes de tout le texte posé (pour les tests)."""
    image: Image.Image
    boites: list[tuple[str, tuple[int, int, int, int]]] = field(default_factory=list)
    logo: tuple[int, int, int, int] | None = None
    echelle: float = 1.0

    def png(self) -> bytes:
        tampon = io.BytesIO()
        self.image.save(tampon, format="PNG", optimize=False)
        return tampon.getvalue()


def _poser(dessin: ImageDraw.ImageDraw, visuel: Visuel, compose: Compose, x: int, y: int,
           couleur: str) -> int:
    """Dessine les lignes à partir de (x, y) ; renvoie le y suivant."""
    for ligne in compose.lignes:
        dessin.text((x, y), ligne, font=compose.police, fill=couleur)
        visuel.boites.append((ligne, dessin.textbbox((x, y), ligne, font=compose.police)))
        y += compose.hauteur_ligne
    return y


def _logo(chemin: Path | None, cadre: tuple[int, int]) -> Image.Image | None:
    """
    Le logo de l'association réduit pour ENTRER dans `cadre` (proportions
    gardées : un logo très large ou très haut y tient), ou None.

    Sans logo déposé, AUCUN logo (arbitrage du lot) : le visuel est la
    communication de l'association, le meeple de LudoteX y laisserait croire
    que le logiciel organise le rendez-vous. Le nom de l'association, en tête,
    suffit à signer. Un fichier illisible vaut « pas de logo », jamais une
    erreur.
    """
    if chemin is None:
        return None
    try:
        with Image.open(chemin) as source:
            image = source.convert("RGBA")
    except (OSError, ValueError):
        return None
    image.thumbnail(cadre, Image.Resampling.LANCZOS)
    return image


def _canevas(format_: str, palette: Palette, nom_association: str
             ) -> tuple[Visuel, ImageDraw.ImageDraw, int, int, int]:
    """Fond, bandeau et nom de l'association. Renvoie (visuel, dessin, largeur utile, x, y)."""
    dim = FORMATS[format_]
    l, h = dim["largeur"], dim["hauteur"]
    image = Image.new("RGB", (l, h), palette.fond)
    dessin = ImageDraw.Draw(image)
    visuel = Visuel(image)
    utile = l - 2 * MARGE
    nom = _composer(texte_dessinable(nom_association), 48 if format_ == "carre" else 58, 2, utile)
    haut_bandeau = MARGE // 2 + nom.hauteur + MARGE // 2
    dessin.rectangle((0, 0, l, haut_bandeau), fill=palette.bandeau)
    if palette.filet:
        dessin.rectangle((0, haut_bandeau - 6, l, haut_bandeau), fill=palette.accent)
    _poser(dessin, visuel, nom, MARGE, MARGE // 2, palette.sur_bandeau)
    return visuel, dessin, utile, MARGE, haut_bandeau + 48


def _pied(visuel: Visuel, dessin: ImageDraw.ImageDraw, format_: str, palette: Palette,
          chemin_logo: Path | None, adresse_publique: str | None) -> int:
    """Logo (en bas à droite) et adresse de la page publique. Renvoie le haut du pied."""
    dim = FORMATS[format_]
    l, h = dim["largeur"], dim["hauteur"]
    cote = 150 if format_ == "carre" else 220
    logo = _logo(chemin_logo, (cote, cote))
    haut = h - MARGE - cote
    largeur_texte = l - 2 * MARGE
    if logo is not None:
        x = l - MARGE - logo.width
        y = h - MARGE - logo.height
        visuel.image.paste(logo, (x, y), logo)
        visuel.logo = (x, y, x + logo.width, y + logo.height)
        largeur_texte -= cote + 32
    if adresse_publique:
        texte = _composer(texte_dessinable(adresse_publique), 30 if format_ == "carre" else 36,
                          2, largeur_texte)
        _poser(dessin, visuel, texte, MARGE, h - MARGE - texte.hauteur, palette.texte)
        if logo is None:
            haut = h - MARGE - texte.hauteur
    elif logo is None:
        haut = h - MARGE
    return haut - 24


def adresse_sans_protocole(url: str) -> str:
    """« https://exemple.org/rendez-vous » → « exemple.org/rendez-vous » (pour l'image)."""
    for prefixe in ("https://", "http://"):
        if url.startswith(prefixe):
            return url[len(prefixe):]
    return url


def visuel_rendez_vous(rdv: dict, *, format_: str, couleur: str | None,
                       nom_association: str, chemin_logo: Path | None = None,
                       adresse_publique: str | None = None) -> Visuel:
    """
    L'affiche d'UN rendez-vous : type, intitulé (ou nom du régulier), date,
    heures, lieu, adresse ; nom de l'association en tête, logo et adresse de
    la page publique au pied.
    """
    format_ = format_ if format_ in FORMATS else FORMAT_DEFAUT
    palette = Palette.du_theme(couleur)
    visuel, dessin, utile, x, y = _canevas(format_, palette, nom_association)
    bas = _pied(visuel, dessin, format_, palette, chemin_logo, adresse_publique)
    story = format_ == "story"
    titre = texte_dessinable(rdv["titre"])
    type_txt = rdv["type_txt"] if titre != rdv["type_txt"] else ""
    blocs = [
        Bloc(texte_dessinable(type_txt).upper(), 40 if not story else 60, 1, palette.accent),
        Bloc(titre, 84 if not story else 124, 3 if not story else 5, palette.texte, 12),
        Bloc(texte_dessinable(rdv["date_txt"]).capitalize(), 56 if not story else 84, 2,
             palette.accent, 40 if not story else 90),
        Bloc(texte_dessinable(rdv["heures_txt"]), 56 if not story else 84, 1, palette.texte, 8),
        Bloc(texte_dessinable(rdv["lieu_nom"]), 46 if not story else 66, 2, palette.texte,
             40 if not story else 90),
        Bloc(texte_dessinable(rdv.get("lieu_adresse")), 34 if not story else 48, 2,
             palette.texte, 8),
    ]
    blocs = [b for b in blocs if b.texte]
    echelle, composes, total = _composer_tout(blocs, utile, bas - y)
    visuel.echelle = echelle
    if format_ == "story":
        # Le vertical a de la place : le texte se centre dans la hauteur libre,
        # plutôt que de laisser un grand vide sous l'adresse.
        y += max(0, (bas - y - total) // 2)
    for bloc, compose in zip(blocs, composes):
        y += round(bloc.espace_avant * echelle)
        y = _poser(dessin, visuel, compose, x, y, bloc.couleur)
    return visuel


def pages_programme(rendez_vous: list[dict], format_: str) -> list[list[dict]]:
    """Les rendez-vous découpés par image (`PAR_IMAGE`) ; [] si aucun."""
    n = PAR_IMAGE.get(format_, PAR_IMAGE[FORMAT_DEFAUT])
    return [rendez_vous[i:i + n] for i in range(0, len(rendez_vous), n)]


def ligne_date_programme(rdv: dict) -> str:
    """« Mardi 1er · 20 h – 23 h » (le mois est dans le titre de l'image)."""
    d = date.fromisoformat(rdv["date"])
    jour = "1er" if d.day == 1 else str(d.day)
    from app.rendez_vous import JOURS
    return f"{JOURS[d.weekday()].capitalize()} {jour} · {rdv['heures_txt']}"


def ligne_quoi_programme(rdv: dict) -> str:
    """
    « Soirée · Le Bar du Coin — Soirée de Noël » : le type, puis le LIEU, puis
    l'intitulé, sur deux lignes au plus, abrégées par la fin. Le lieu passe
    avant l'intitulé : un intitulé long l'effaçait, alors que c'est lui qu'on
    cherche en lisant un programme (essai du lot).
    """
    titre = rdv["titre"]
    debut = f"{rdv['type_txt']} · {rdv['lieu_nom']}"
    if titre in (rdv["type_txt"], rdv["lieu_nom"]):
        return debut
    return f"{debut} — {titre}"


def visuel_programme(rendez_vous: list[dict], mois_txt: str, *, format_: str,
                     couleur: str | None, nom_association: str,
                     chemin_logo: Path | None = None, adresse_publique: str | None = None,
                     page: int = 1, nb_pages: int = 1) -> Visuel:
    """
    Le programme d'un mois : un titre, puis pour chaque rendez-vous une ligne
    « quand » et une à deux lignes « quoi et où » (points de suspension au
    besoin).
    `rendez_vous` est UNE page de `pages_programme` (jamais vide : la route ne
    dessine rien pour un mois vide).
    """
    format_ = format_ if format_ in FORMATS else FORMAT_DEFAUT
    palette = Palette.du_theme(couleur)
    visuel, dessin, utile, x, y = _canevas(format_, palette, nom_association)
    bas = _pied(visuel, dessin, format_, palette, chemin_logo, adresse_publique)
    story = format_ == "story"
    # Le numéro d'image va dans la petite ligne : collé au mois, il le
    # faisait passer sur deux lignes en story.
    suite = f" — {page}/{nb_pages}" if nb_pages > 1 else ""
    blocs = [Bloc("NOS RENDEZ-VOUS" + suite, 38 if not story else 48, 1, palette.accent),
             Bloc(texte_dessinable(mois_txt), 72 if not story else 96, 1, palette.texte, 4)]
    for i, rdv in enumerate(rendez_vous):
        blocs.append(Bloc(texte_dessinable(ligne_date_programme(rdv)), 38 if not story else 48,
                          1, palette.accent, (30 if i == 0 else 18) if not story else (64 if i == 0 else 34),
                          abrege=True))
        blocs.append(Bloc(texte_dessinable(ligne_quoi_programme(rdv)), 38 if not story else 48,
                          2, palette.texte, 2, abrege=True))
    echelle, composes, total = _composer_tout(blocs, utile, bas - y)
    visuel.echelle = echelle
    if format_ == "story":
        # Le vertical a de la place : le texte se centre dans la hauteur libre,
        # plutôt que de laisser un grand vide sous l'adresse.
        y += max(0, (bas - y - total) // 2)
    for bloc, compose in zip(blocs, composes):
        y += round(bloc.espace_avant * echelle)
        y = _poser(dessin, visuel, compose, x, y, bloc.couleur)
    return visuel


def etat_kit(rdv: dict, jour: date) -> str:
    """
    Ce que le kit propose pour un rendez-vous, dans cet ordre :
    - « passe » : rien (il n'y a plus rien à annoncer) ;
    - « non_annonce » : rien, une phrase et le geste « Annoncer publiquement »
      (personne ne le connaît, un visuel l'annoncerait sans que la page
      publique le montre) ;
    - « annule » : un texte « Annulé » à copier, SANS visuel — une affiche
      d'annulation se partage et se lit comme une annonce ;
    - « pret » : le kit entier.
    Le rendez-vous du jour est « pret » : on annonce encore le matin même.
    """
    if rdv["date"] < jour.isoformat():
        return "passe"
    if not rdv["annonce_publique"]:
        return "non_annonce"
    if rdv["annule"]:
        return "annule"
    return "pret"


def nom_fichier_rendez_vous(rdv: dict, format_: str) -> str:
    return f"rendez-vous-{rdv['date']}-{format_}.png"


def nom_fichier_programme(mois_iso: str, format_: str, page: int = 1, nb_pages: int = 1) -> str:
    suite = f"-{page}" if nb_pages > 1 else ""
    return f"programme-{mois_iso[:7]}-{format_}{suite}.png"


# ---------------------------------------------------------------------------
# Les textes
# ---------------------------------------------------------------------------
# Générés en français soigné, sans mot-dièse ni émoji imposé : le bureau
# ajoute ce qu'il veut avant de copier. Aucun n'est enregistré.
def heures_phrase(debut: str, fin: str) -> str:
    """« de 20 h à 23 h 30 », « (le lendemain) » si la fin passe minuit."""
    def h(v):
        hh, mm = v.split(":")
        return f"{int(hh)} h" + (f" {mm}" if mm != "00" else "")
    suite = " (le lendemain)" if fin <= debut else ""
    return f"de {h(debut)} à {h(fin)}{suite}"


def _lieu_complet(rdv: dict) -> str:
    return rdv["lieu_nom"] + (f", {rdv['lieu_adresse']}" if rdv.get("lieu_adresse") else "")


def _premiere_ligne(rdv: dict) -> str:
    if rdv["titre"] == rdv["type_txt"]:
        return rdv["titre"]
    return f"{rdv['type_txt']} : {rdv['titre']}"


def texte_annonce(rdv: dict, url_page: str) -> str:
    """Le texte d'une publication pour un rendez-vous à venir."""
    return (f"{_premiere_ligne(rdv)}\n"
            f"{rdv['date_txt'].capitalize()}, {heures_phrase(rdv['heure_debut'], rdv['heure_fin'])}\n"
            f"Lieu : {_lieu_complet(rdv)}\n"
            f"\n"
            f"Tous nos rendez-vous : {url_page}")


def texte_annulation(rdv: dict, url_page: str) -> str:
    """Le texte qui prévient d'une annulation (sans visuel : arbitrage du lot)."""
    motif = f"\n{rdv['motif_annulation'].rstrip('.')}." if rdv.get("motif_annulation") else ""
    return (f"Annulé : {_premiere_ligne(rdv)}, prévu le {rdv['date_txt']}, "
            f"{heures_phrase(rdv['heure_debut'], rdv['heure_fin'])}.\n"
            f"Lieu : {_lieu_complet(rdv)}.{motif}\n"
            f"\n"
            f"Tous nos rendez-vous : {url_page}")


def alt_rendez_vous(rdv: dict, nom_association: str) -> str:
    """Le texte alternatif proposé pour le visuel d'un rendez-vous."""
    return (f"Affiche de {nom_association} : {_premiere_ligne(rdv)}, le {rdv['date_txt']}, "
            f"{heures_phrase(rdv['heure_debut'], rdv['heure_fin'])}, {_lieu_complet(rdv)}.")


def _ligne_programme(rdv: dict) -> str:
    d = date.fromisoformat(rdv["date"])
    from app.rendez_vous import JOURS, MOIS
    jour = "1er" if d.day == 1 else str(d.day)
    return (f"{JOURS[d.weekday()].capitalize()} {jour} {MOIS[d.month]}, "
            f"{heures_phrase(rdv['heure_debut'], rdv['heure_fin'])} : "
            f"{_premiere_ligne(rdv)} — {_lieu_complet(rdv)}")


def texte_programme(rendez_vous: list[dict], mois_txt: str, url_page: str) -> str:
    """Le programme du mois, pour une publication."""
    lignes = [f"Nos rendez-vous de {mois_txt[0].lower() + mois_txt[1:]}", ""]
    lignes += [f"- {_ligne_programme(r)}" for r in rendez_vous]
    lignes += ["", f"Tous nos rendez-vous : {url_page}"]
    return "\n".join(lignes)


def texte_lettre(rendez_vous: list[dict], mois_txt: str, url_page: str, url_agenda: str) -> str:
    """Le programme du mois pour la lettre d'information : les deux liens en plus."""
    return (texte_programme(rendez_vous, mois_txt, url_page)
            + f"\nAjouter tous nos rendez-vous à votre agenda : {url_agenda}")


def alt_programme(rendez_vous: list[dict], mois_txt: str, nom_association: str) -> str:
    """Le texte alternatif proposé pour une image du programme."""
    detail = " ; ".join(
        f"{ligne_date_programme(r).replace(' · ', ', ')}, {ligne_quoi_programme(r)}"
        for r in rendez_vous)
    return f"Programme de {nom_association}, {mois_txt.lower()} : {detail}."
