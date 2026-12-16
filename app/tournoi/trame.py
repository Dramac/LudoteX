"""
La TRAME du programme (lot creneaux-4, docs/conception-creneaux.md § 5.1) : le
classeur `.xlsx` que LudoteX génère, et la lecture de ce que le bureau en
renvoie (fichier déposé ou lignes collées).

Ce module ne juge pas une saisie (c'est `fiche.verifier`) et n'écrit rien en
base : il traduit un classeur en lignes de TEXTE (colonne -> texte), et ces
textes en valeurs (jour, heure, format, oui/non). Tout le reste de l'import
(aperçu, confirmation) travaille sur ces textes, qui traversent un formulaire.

« RÉF » : dérivée de l'identifiant du créneau (« C123 »). Générer la trame
n'écrit donc rien, et un identifiant supprimé n'est jamais réattribué
(AUTOINCREMENT). La colonne `creneaux.ref` reste inutilisée.

Deux PORTES en fin de trame (lot creneaux-7, conception § 9) : Responsable(s) et
Consigne interne. Libellés, bornes et nettoyage : `interne`. ⚠️ Le fichier téléchargé
emporte ces textes : la purge de l'administrateur ne l'atteint pas (dit sur l'écran, dans la
feuille « Mode d'emploi » et dans wiki/Rgpd.md). Une cellule vide efface, comme la
Description ; une colonne absente garde ce qui est enregistré. Jamais de colonne Gagnant.
"""

from __future__ import annotations

import math
import re
import sqlite3
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from io import BytesIO

from app.exports import ecrire_cellule
from app.services import FUSEAU_LOCAL
from app.tournoi import fiche, interne, models
from app.tournoi.creneaux import champs_jeu_et_titre
from app.tournoi.grille import _JOURS_FR, _MOIS_FR, FIN_DE_NUIT, jour_de_programme

# ---------------------------------------------------------------------------
# Les colonnes : un seul domicile, pour l'écriture et pour la lecture
# ---------------------------------------------------------------------------
COLONNES = (
    ("ref", "Réf"),
    ("tournoi", "Tournoi"),
    ("jeu", "Jeu"),
    ("titre", "Titre"),
    ("type", "Type"),
    ("format", "Format"),
    ("jour", "Jour"),
    ("debut", "Début"),
    ("fin", "Fin"),
    ("lieu", "Lieu"),
    ("joueurs_max", "Joueurs max"),
    ("boites", "Boîtes"),
    ("inscription_en_ligne", "Inscription en ligne"),
    ("age", "Âge"),
    ("publics", "Publics"),
    ("description", "Description"),
    # Portes, en dernier : loin des colonnes qu'on remplit pour le public.
    *((c, interne.LIBELLES[c]) for c in interne.COLONNES),
)
LIBELLES = dict(COLONNES)
_LARGEURS = {"ref": 8, "tournoi": 9, "jeu": 26, "titre": 26, "type": 18, "format": 18,
             "jour": 21, "debut": 8, "fin": 8, "lieu": 18, "joueurs_max": 12, "boites": 8,
             "inscription_en_ligne": 18, "age": 10, "publics": 28, "description": 50,
             **dict(zip(interne.COLONNES, (24, 40)))}

# ---------------------------------------------------------------------------
# L'édition en cours : le SEUL endroit qui dit si une séance en fait partie
# ---------------------------------------------------------------------------
# Une séance en fait partie si son jour de trame (règle de la nuit) est au plus
# tôt MARGE_EDITION avant le premier jour de l'événement ; pas de borne de fin.
# Une séance sans date en fait partie. Sans date d'événement, tout en fait partie.
#
# TRENTE JOURS : l'événement est annuel, l'édition précédente est donc onze mois
# avant. Assez large pour un montage, une avant-première, un événement décalé
# d'une ou deux semaines après coup (une séance qui sortirait de l'édition serait
# recréée en double au réimport) ; assez étroit pour ne jamais mordre sur
# l'édition d'avant.
MARGE_EDITION = timedelta(days=30)


def debut_edition(premier_jour: date | None) -> date | None:
    """Le premier jour de trame de l'édition en cours, ou None sans date d'événement."""
    return premier_jour - MARGE_EDITION if premier_jour else None


def jour_en_cours(jour: date | None, premier_jour: date | None) -> bool:
    """Ce jour de trame est-il dans l'édition en cours ?"""
    debut = debut_edition(premier_jour)
    return debut is None or jour is None or jour >= debut


def en_cours(date_heure: str | None, premier_jour: date | None) -> bool:
    """Un créneau de ce début (UTC, ou NULL) est-il dans l'édition en cours ?"""
    moment = jour_et_debut(date_heure)
    return jour_en_cours(moment[0] if moment else None, premier_jour)


def date_passee(premier_jour: date | None, aujourd_hui: date) -> bool:
    """La date réglée est peut-être celle de l'édition précédente."""
    return premier_jour is not None and aujourd_hui > premier_jour + MARGE_EDITION


def reference_publication(premier_jour: date | None, aujourd_hui: date) -> date:
    """
    Le premier jour qui borne la PUBLICATION groupée. Sans date d'événement, ou
    quand elle est peut-être celle de l'édition précédente, c'est aujourd'hui :
    une séance d'une édition passée n'est jamais republiée, date réglée ou non.
    """
    if premier_jour is None or date_passee(premier_jour, aujourd_hui):
        return aujourd_hui
    return premier_jour


# ---------------------------------------------------------------------------
# Bornes
# ---------------------------------------------------------------------------
# 2 Mo reçus : une trame de 28 séances pèse une quinzaine de Ko. Très au-dessus,
# c'est le mauvais fichier (ou un classeur plein d'images).
TAILLE_MAX_TRAME = 2 * 1024 * 1024
# 10 Mo une fois décompressés, tous les membres de l'archive ensemble, contrôlés
# AVANT d'ouvrir (même motif que `sauvegarde.TAILLE_MAX_BASES_DECOMPRESSEES`) :
# openpyxl charge en mémoire tous les textes du classeur, de l'ordre de dix fois
# leur taille. La taille déclarée ne ment pas à la baisse : `zipfile` s'y arrête.
TAILLE_MAX_DECOMPRESSEE = 10 * 1024 * 1024
MAX_MEMBRES = 300
# 1000 séances : trente-cinq fois le plus gros week-end connu (sans date
# d'événement, la trame porte aussi les éditions passées).
MAX_LIGNES = 1000
# Lignes du classeur PARCOURUES, vides comprises : une feuille peut déclarer un
# million de lignes vides.
MAX_LIGNES_PARCOURUES = 5000
MAX_COLONNES = 100
# Texte total lu, en caractères : l'aperçu le porte en entier dans la page.
MAX_TEXTE = 600_000
# Collage : le texte collé, en octets UTF-8 encodés dans le formulaire.
TAILLE_MAX_COLLAGE = 4 * 1024 * 1024
# Liste déroulante des jours : pas plus d'un mois, même si un créneau traîne loin.
MAX_JOURS = 31
# Formulaire de l'aperçu : toutes les lignes, encodées (un accent y pèse six
# octets). Sous les 20 Mo de nginx ; champs : une ligne en porte dix-huit.
TAILLE_MAX_APERCU = 8 * 1024 * 1024
MAX_CHAMPS = MAX_LIGNES * 20 + 2000
# Lignes vierges préparées (listes déroulantes, formats de date et d'heure).
LIGNES_PREPAREES = 200

FEUILLE = "Programme"
FEUILLE_AIDE = "Mode d'emploi"
FEUILLE_LISTES = "Listes"

# « samedi 14/11/2026 », en français partout. L'année est écrite : un fichier de
# l'an dernier doit se voir, et des lignes recopiées puis collées la gardent.
_FORMAT_JOUR = "[$-40C]dddd dd/mm/yyyy"
_FORMAT_HEURE = "hh:mm"

MESSAGE_FICHIER_ILLISIBLE = (
    "Ce fichier n'est pas un classeur Excel lisible (.xlsx). Ouvrez-le dans votre "
    "tableur et enregistrez-le au format Excel (.xlsx), ou copiez les lignes et "
    "collez-les ci-dessous."
)
MESSAGE_FICHIER_VIDE = "Fichier vide ou absent : choisissez la trame remplie, puis recommencez."
MESSAGE_TROP_GROS = (
    "Ce classeur contient trop de choses pour être une trame du programme. Vérifiez "
    "qu'il s'agit du bon fichier, ou copiez les lignes et collez-les ci-dessous."
)
MESSAGE_TROP_DE_LIGNES = (
    f"Plus de {MAX_LIGNES} séances : vérifiez qu'il s'agit du bon fichier, ou importez "
    "le programme en plusieurs fois."
)
MESSAGE_RIEN = "Aucune séance à lire : remplissez au moins une ligne sous les en-têtes."
MESSAGE_COLLAGE_TROP_LONG = (
    "Trop de texte collé d'un coup : collez moins de lignes, ou déposez le fichier."
)
MESSAGE_JOUR = ("Jour illisible : indiquez une date, par exemple 14/11/2026 ou "
                "samedi 14/11.")
MESSAGE_JOUR_INCOHERENT = "Le {date} est un {vrai}, pas un {dit} : corrigez le jour."
MESSAGE_JOUR_MANQUE = "Indiquez le jour de cette séance."
MESSAGE_DEBUT = "Début illisible : indiquez une heure, par exemple 14:00."
MESSAGE_DEBUT_MANQUE = "Indiquez l'heure de début de cette séance."
MESSAGE_FORMAT = ("Format inconnu : choisissez " +
                  ", ".join(models.LIBELLES_FORMATS[f] for f in models.FORMATS) +
                  ", ou laissez vide.")
MESSAGE_OUI_NON = "Répondez oui ou non, ou laissez vide."


class FichierIllisible(Exception):
    """Le fichier ou le collage entier est refusé. `str()` dit quoi faire."""


# ---------------------------------------------------------------------------
# Textes
# ---------------------------------------------------------------------------
# Caractères qu'un classeur ne sait pas contenir (openpyxl lève en les voyant).
_INTERDITS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_LONGUEUR_CELLULE = 32767      # Excel (et openpyxl) coupe au-delà


def net(texte: str | None) -> str:
    """Un texte tel qu'un aller-retour par un classeur le rend."""
    return _INTERDITS.sub("", texte or "").replace("\r\n", "\n").replace("\r", "\n")[
        :_LONGUEUR_CELLULE].strip()


def cle_texte(texte: str | None) -> str:
    """Comparaison souple : sans casse, accents, espaces ni ponctuation."""
    decompose = unicodedata.normalize("NFKD", texte or "")
    return "".join(c for c in decompose.casefold() if c.isalnum())


def ref(id_creneau: int) -> str:
    return f"C{id_creneau}"


def lire_ref(texte: str | None) -> int | None:
    """L'identifiant que porte une Réf (« C123 »), ou None."""
    m = re.fullmatch(r"\s*[cC]\s*([0-9]{1,15})\s*", texte or "")
    return int(m.group(1)) if m else None


def texte_jour(j: date) -> str:
    """« samedi 14/11/2026 » : le jour en texte, relu sans ambiguïté."""
    return f"{_JOURS_FR[j.weekday()]} {j:%d/%m/%Y}"


# ---------------------------------------------------------------------------
# Un créneau -> les textes de sa ligne
# ---------------------------------------------------------------------------
def jour_et_debut(date_heure: str | None) -> tuple[date, time] | None:
    """Jour de la trame et heure de début locale (règle de la nuit), ou None."""
    try:
        local = datetime.fromisoformat(date_heure).astimezone(FUSEAU_LOCAL)
    except (TypeError, ValueError):
        return None
    return jour_de_programme(local), local.time().replace(second=0, microsecond=0)


def debut_local(jour: date, heure: time) -> datetime:
    """L'inverse : le début réel (heure locale) d'un jour et d'une heure de trame."""
    if heure < FIN_DE_NUIT:
        jour += timedelta(days=1)
    return datetime.combine(jour, heure)


def valeurs_creneau(c: dict, types: dict[int, str], lieux: dict[int, str],
                    publics: list[dict]) -> dict[str, str]:
    """Les textes d'un créneau enregistré, colonne par colonne."""
    jeu, titre = champs_jeu_et_titre(c["intitule"], c["jeu"])
    moment = jour_et_debut(c["date_heure"])
    lieu = lieux.get(c["id_lieu"]) if c["id_lieu"] is not None else c["lieu_libre"]
    return {cle: net(texte) for cle, texte in {
        "ref": ref(c["id_creneau"]),
        "tournoi": "oui" if c["est_tournoi"] else "non",
        "jeu": jeu, "titre": titre,
        "type": types.get(c["id_type"], ""),
        "format": models.LIBELLES_FORMATS.get(c["format"], ""),
        "jour": texte_jour(moment[0]) if moment else "",
        "debut": moment[1].strftime("%H:%M") if moment else "",
        "fin": fiche.heure_locale(fiche.fin_iso(c["date_heure"], c["duree_min"])),
        "lieu": lieu,
        "joueurs_max": str(c["joueurs_max"] or ""),
        "boites": str(c["boites"] or ""),
        # Hors tournoi, la case ne veut rien dire : vide plutôt que « non ».
        "inscription_en_ligne": ("oui" if c["inscription_en_ligne"] else "non")
                                if c["est_tournoi"] else "",
        "age": c["age"],
        "publics": ", ".join(p["nom"] for p in publics),
        "description": c["description"],
        **{col: c[col] for col in interne.COLONNES},
    }.items()}


def lignes_existantes(conn: sqlite3.Connection) -> list[tuple[dict, dict[str, str]]]:
    """Tous les créneaux, annulés compris, triés par début : (ligne en base, textes)."""
    from app.tournoi.programme import publics_par_element
    types = {r[0]: r[1] for r in conn.execute("SELECT id_type, nom FROM types_programme")}
    lieux = {r[0]: r[1] for r in conn.execute("SELECT id_lieu, nom FROM lieux_creneaux")}
    publics = publics_par_element(conn)
    return [(dict(c), valeurs_creneau(dict(c), types, lieux, publics.get(c["id_creneau"], [])))
            for c in conn.execute(
                "SELECT * FROM creneaux ORDER BY date_heure IS NULL, date_heure, id_creneau")]


def jours_proposes(conn: sqlite3.Connection, premier: date | None) -> list[date]:
    """
    Les jours de la liste déroulante : du premier jour de l'événement (transmis
    par la route) au dernier jour où un créneau de l'édition en cours existe,
    deux jours au moins, un mois au plus. Sans date d'événement, on part du premier jour où un créneau
    existe ; sans créneau non plus, aucune liste : le jour se tape.
    """
    jours = sorted(m[0] for (d,) in conn.execute(
        "SELECT date_heure FROM creneaux WHERE date_heure IS NOT NULL")
        if (m := jour_et_debut(d)) and jour_en_cours(m[0], premier))
    if premier is None:
        if not jours:
            return []
        premier = jours[0]
    dernier = max([premier + timedelta(days=1), *jours])
    nombre = min((dernier - premier).days + 1, MAX_JOURS)
    return [premier + timedelta(days=i) for i in range(nombre)]


# ---------------------------------------------------------------------------
# Écrire le classeur
# ---------------------------------------------------------------------------
MODE_D_EMPLOI = (
    "Remplir le programme dans ce fichier",
    "",
    "Dans la feuille « Programme », écrivez une ligne par séance. Deux séances du même "
    "jeu font deux lignes.",
    "Ne touchez pas à la colonne Réf (en gris) : c'est elle qui permet à LudoteX de "
    "reconnaître une séance déjà enregistrée et de la mettre à jour.",
    "Pour une séance nouvelle, laissez la Réf vide. Si vous recopiez une ligne entière, "
    "effacez la Réf de la copie.",
    "Indiquez au moins un Jeu ou un Titre. Le Titre sert pour une animation sans jeu, ou "
    "pour un tournoi à thème.",
    "Ce fichier ne porte que les séances de l'édition en cours. Pour réutiliser celui de "
    "l'an dernier, réglez d'abord la date du nouvel événement dans LudoteX, puis changez "
    "les jours ici : chaque ligne devient une séance nouvelle, celles de l'an dernier "
    "restent intactes. Une fois l'import fait, téléchargez la trame à jour.",
    "Le Jour est celui où la soirée commence : une séance qui débute après minuit et avant "
    "6 heures se note sous le jour qui précède. « samedi » et « 00:30 », c'est dans la "
    "nuit de samedi à dimanche.",
    "La Fin est une heure. Plus tôt que le Début, elle se comprend le lendemain.",
    "Tournoi : oui ou non. Si vous laissez la case vide, les formats 1 contre 1, Équipes "
    "et Chacun pour soi en font un tournoi ; Initiation n'en fait pas un.",
    "Format : choisissez dans la liste. « 2v2 » ou « 4v4v4 » sont compris aussi, ce sont "
    "des équipes de 2 ou de 4.",
    "Inscription en ligne : pour un tournoi, une case vide veut dire oui.",
    "Publics : séparez-les par des virgules, avec les noms de la liste de LudoteX.",
    "Responsable(s) et Consigne interne : pour les bénévoles, jamais montrés au public. "
    "Prénoms seulement, pas de nom complet ni de numéro de téléphone. Une case vidée "
    "efface ce qui était enregistré. Ce fichier les contient : ne le faites pas circuler "
    "et supprimez-le une fois l'import fait. Effacer ces textes dans LudoteX n'efface "
    "pas ce fichier.",
    "Enlever une ligne ne supprime rien dans LudoteX : à l'import, il vous propose "
    "d'annuler les séances de l'édition en cours absentes du fichier, sauf celles qui ont "
    "des inscrits ou des rencontres.",
    "Quand c'est prêt, enregistrez le fichier au format .xlsx et déposez-le sur LudoteX, "
    "dans l'administration, page « Importer le programme ». Vous verrez tout ce qui va "
    "changer avant d'importer.",
)

CONSIGNE_PUBLICS = "Séparez les publics par des virgules. Publics proposés : {noms}."


def _valeur_cellule(cle: str, texte: str, c: dict):
    """La valeur typée d'une cellule : une date, une heure, un nombre, sinon du texte."""
    if cle in ("jour", "debut"):
        moment = jour_et_debut(c["date_heure"])
        return moment[0 if cle == "jour" else 1] if moment else None
    if cle == "fin":
        return time.fromisoformat(texte) if texte else None
    if cle in ("joueurs_max", "boites"):
        return int(texte) if texte else None
    return texte or None


def classeur(conn: sqlite3.Connection, premier_jour: date | None) -> bytes:
    """
    La trame de l'édition en cours, générée à la volée : rien n'est écrit en base
    ni sur le disque.
    """
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    from app.tournoi.programme import lister_liste

    gras = Font(bold=True)
    # Même gris neutre que la grille du planning (`planning/exports.py`).
    grise = PatternFill("solid", fgColor="D9D9D9")
    existantes = [(c, textes) for c, textes in lignes_existantes(conn)
                  if en_cours(c["date_heure"], premier_jour)]
    listes = {
        "type": [net(t["nom"]) for t in lister_liste(conn, "types")],
        "format": [models.LIBELLES_FORMATS[f] for f in models.FORMATS],
        "jour": jours_proposes(conn, premier_jour),
        "lieu": [net(l["nom"]) for l in lister_liste(conn, "lieux")],
        "tournoi": ["oui", "non"],
        "inscription_en_ligne": ["oui", "non"],
    }
    noms_publics = [net(p["nom"]) for p in lister_liste(conn, "publics")]

    wb = Workbook()
    ws = wb.active
    ws.title = FEUILLE
    lettres = {cle: get_column_letter(i) for i, (cle, _) in enumerate(COLONNES, start=1)}
    derniere = len(existantes) + 1 + LIGNES_PREPAREES
    for i, (cle, libelle) in enumerate(COLONNES, start=1):
        cellule = ecrire_cellule(ws, 1, i, libelle)
        cellule.font = gras
        ws.column_dimensions[lettres[cle]].width = _LARGEURS[cle]
    if noms_publics:
        consigne = Comment(CONSIGNE_PUBLICS.format(noms=", ".join(noms_publics)), "LudoteX")
        consigne.width, consigne.height = 320, 120
        ws[f"{lettres['publics']}1"].comment = consigne
    for ligne in range(2, derniere + 1):
        existante = existantes[ligne - 2] if ligne - 2 < len(existantes) else None
        for i, (cle, _) in enumerate(COLONNES, start=1):
            if existante is None and cle not in ("ref", "jour", "debut", "fin"):
                continue
            valeur = _valeur_cellule(cle, existante[1][cle], existante[0]) if existante else None
            cellule = ecrire_cellule(ws, ligne, i, valeur)
            if cle == "jour":
                cellule.number_format = _FORMAT_JOUR
            elif cle in ("debut", "fin"):
                cellule.number_format = _FORMAT_HEURE
            elif cle == "description" or cle in interne.COLONNES:
                cellule.alignment = Alignment(wrap_text=True, vertical="top")
            elif cle == "ref":
                cellule.fill = grise
    ws["A1"].fill = grise
    ws.freeze_panes = "B2"

    aide = wb.create_sheet(FEUILLE_AIDE)
    aide.column_dimensions["A"].width = 100
    for i, phrase in enumerate(MODE_D_EMPLOI, start=1):
        cellule = ecrire_cellule(aide, i, 1, phrase)
        cellule.alignment = Alignment(wrap_text=True, vertical="top")
    aide["A1"].font = gras

    # Les listes déroulantes lisent une feuille masquée : une liste écrite dans
    # la validation elle-même ne dépasse pas 255 caractères et se coupe aux virgules.
    feuille = wb.create_sheet(FEUILLE_LISTES)
    feuille.sheet_state = "hidden"
    for i, (cle, valeurs) in enumerate(listes.items(), start=1):
        if not valeurs:
            continue
        ecrire_cellule(feuille, 1, i, LIBELLES[cle]).font = gras
        for ligne, valeur in enumerate(valeurs, start=2):
            cellule = ecrire_cellule(feuille, ligne, i, valeur)
            if cle == "jour":
                cellule.number_format = _FORMAT_JOUR
        lettre = get_column_letter(i)
        validation = DataValidation(
            type="list", allow_blank=True, showErrorMessage=False,
            formula1=f"{FEUILLE_LISTES}!${lettre}$2:${lettre}${len(valeurs) + 1}")
        validation.add(f"{lettres[cle]}2:{lettres[cle]}{derniere}")
        ws.add_data_validation(validation)

    sortie = BytesIO()
    wb.save(sortie)
    return sortie.getvalue()


def nom_fichier(premier_jour: date | None) -> str:
    """« programme-2026-11-14.xlsx », sans nom d'association ni d'événement."""
    return f"programme-{premier_jour.isoformat()}.xlsx" if premier_jour else "programme.xlsx"


# ---------------------------------------------------------------------------
# Lire : un classeur ou un collage -> des lignes de textes
# ---------------------------------------------------------------------------
@dataclass
class Lecture:
    lignes: list[tuple[int, dict[str, str]]] = field(default_factory=list)   # (n° de ligne, textes)
    inconnues: list[str] = field(default_factory=list)     # en-têtes ignorés


def _texte_heure(valeur) -> str:
    """Une cellule d'heure, quel que soit le type où le tableur l'a rangée."""
    if isinstance(valeur, datetime):           # dont 1900-01-01 00:30, « après minuit »
        valeur = valeur.time()
    if isinstance(valeur, timedelta):
        valeur = valeur.total_seconds() / 86400
    elif isinstance(valeur, int) or (isinstance(valeur, float) and valeur.is_integer()
                                     and valeur != 0):
        return str(int(valeur))                # « 14 » tapé comme un nombre : 14 h
    if isinstance(valeur, float):              # fraction de jour
        minutes = round((valeur % 1) * 1440) % 1440
        valeur = time(minutes // 60, minutes % 60)
    if isinstance(valeur, time):
        return valeur.strftime("%H:%M")
    return str(valeur)


def texte_cellule(cle: str, valeur) -> str:
    """Le texte d'une cellule, selon sa colonne."""
    if valeur is None:
        return ""
    if isinstance(valeur, bool):
        return "oui" if valeur else "non"
    if isinstance(valeur, float) and not math.isfinite(valeur):
        return ""
    if cle in ("debut", "fin") and not isinstance(valeur, str):
        return _texte_heure(valeur)
    if cle == "jour" and isinstance(valeur, (int, float)) and 20000 < valeur < 80000:
        from openpyxl.utils.datetime import from_excel
        valeur = from_excel(valeur)
    if isinstance(valeur, datetime):
        valeur = valeur.date()
    if isinstance(valeur, date):
        return texte_jour(valeur) if cle == "jour" else valeur.strftime("%d/%m/%Y")
    if isinstance(valeur, float) and valeur.is_integer():
        return str(int(valeur))
    return net(str(valeur))


def _lire_tableau(rangees) -> Lecture:
    """Le lecteur commun : `rangees` donne (n° de ligne, cellules), en-têtes d'abord."""
    lecture = Lecture()
    colonnes: dict[int, str] | None = None
    connus = {cle_texte(libelle): cle for cle, libelle in COLONNES}
    total = 0
    for numero, cellules in rangees:
        if numero > MAX_LIGNES_PARCOURUES:
            break
        if not any(str(c).strip() for c in cellules if c is not None):
            continue
        if colonnes is None:
            colonnes = {}
            for i, c in enumerate(cellules):
                entete = net("" if c is None else str(c))
                cle = connus.get(cle_texte(entete))
                if cle and cle not in colonnes.values():
                    colonnes[i] = cle
                elif entete:
                    lecture.inconnues.append(entete[:60])
            presentes = set(colonnes.values())
            manquantes = [] if presentes & {"jeu", "titre"} else ["Jeu (ou Titre)"]
            manquantes += [LIBELLES[c] for c in ("jour", "debut") if c not in presentes]
            if manquantes:
                raise FichierIllisible(
                    "La première ligne doit porter les en-têtes de la trame. Il manque : "
                    + ", ".join(manquantes) + ". Partez de la trame téléchargée, ou "
                    "copiez aussi la ligne d'en-têtes.")
            continue
        textes = {cle: texte_cellule(cle, cellules[i] if i < len(cellules) else None)
                  for i, cle in colonnes.items()}
        if not any(textes.values()):
            continue
        # La seule Réf d'une ligne vidée n'est pas une séance à créer ni à modifier.
        if not any(t for cle, t in textes.items() if cle != "ref"):
            continue
        total += sum(len(t) for t in textes.values())
        if len(lecture.lignes) >= MAX_LIGNES:
            raise FichierIllisible(MESSAGE_TROP_DE_LIGNES)
        if total > MAX_TEXTE:
            raise FichierIllisible(MESSAGE_TROP_GROS)
        lecture.lignes.append((numero, textes))
    if not lecture.lignes:
        raise FichierIllisible(MESSAGE_RIEN)
    return lecture


def _verifier_archive(contenu: bytes) -> None:
    """Refuse avant d'ouvrir ce qui n'est pas un classeur ou se décompresse trop."""
    try:
        archive = zipfile.ZipFile(BytesIO(contenu))
    except zipfile.BadZipFile:
        raise FichierIllisible(MESSAGE_FICHIER_ILLISIBLE) from None
    with archive:
        membres = archive.infolist()
        if (len(membres) > MAX_MEMBRES
                or sum(m.file_size for m in membres) > TAILLE_MAX_DECOMPRESSEE):
            raise FichierIllisible(MESSAGE_TROP_GROS)
        if "xl/workbook.xml" not in archive.namelist():        # .ods, .docx, zip quelconque
            raise FichierIllisible(MESSAGE_FICHIER_ILLISIBLE)
        # Un classeur n'a jamais de DTD : une définition d'entités (textes
        # démultipliés à l'analyse) ne peut être qu'une malveillance.
        for m in membres:
            if m.filename.endswith((".xml", ".rels")) and b"<!DOCTYPE" in archive.read(m):
                raise FichierIllisible(MESSAGE_FICHIER_ILLISIBLE)


def lire_classeur(contenu: bytes) -> Lecture:
    """Lit un `.xlsx` reçu (déjà borné en octets). Lève `FichierIllisible`, rien d'autre."""
    import warnings

    from openpyxl import load_workbook

    if not contenu:
        raise FichierIllisible(MESSAGE_FICHIER_VIDE)
    classeur_lu = None
    try:
        _verifier_archive(contenu)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")    # extensions inconnues, dates hors bornes
            classeur_lu = load_workbook(BytesIO(contenu), read_only=True, data_only=True)
            feuilles = classeur_lu.worksheets
            feuille = next((f for f in feuilles if cle_texte(f.title) == cle_texte(FEUILLE)),
                           feuilles[0])
            # La dimension que déclare la feuille n'est pas fiable : on lit, borné.
            feuille.reset_dimensions()
            return _lire_tableau(enumerate(
                feuille.iter_rows(max_row=MAX_LIGNES_PARCOURUES + 1, max_col=MAX_COLONNES,
                                  values_only=True), start=1))
    except FichierIllisible:
        raise
    except Exception:
        # Classeur abîmé, chiffré, XML invalide… : openpyxl lève de tout. Le
        # message dit quoi faire, la cause technique n'aiderait personne.
        raise FichierIllisible(MESSAGE_FICHIER_ILLISIBLE) from None
    finally:
        if classeur_lu is not None:
            classeur_lu.close()


# Une cellule entre guillemets, telle que les tableurs copient un texte sur
# plusieurs lignes. Un guillemet de tête non refermé est du texte ordinaire.
_CELLULE_CITEE = re.compile(r'"((?:[^"]|""){0,33000})"(?=\t|\r?\n|\Z)')


def _rangees_collees(texte: str):
    texte = texte.replace("\r\n", "\n").replace("\r", "\n")
    i, n, rangee, numero = 0, len(texte), [], 1
    while i <= n:
        citee = _CELLULE_CITEE.match(texte, i) if i < n and texte[i] == '"' else None
        if citee and ("\n" in citee.group(1) or "\t" in citee.group(1)):
            rangee.append(citee.group(1).replace('""', '"'))
            i = citee.end()
        else:
            j = i
            while j < n and texte[j] not in "\t\n":
                j += 1
            rangee.append(texte[i:j])
            i = j
        if i >= n or texte[i] == "\n":
            yield numero, rangee
            rangee, numero = [], numero + 1
        i += 1


def lire_collage(texte: str) -> Lecture:
    """Lit des lignes collées depuis un tableur (cellules séparées par des tabulations)."""
    if not texte.strip():
        raise FichierIllisible(
            "Rien n'est collé : copiez les lignes dans votre tableur, en-têtes comprises, "
            "puis collez-les dans la zone de texte.")
    if len(texte) > 2 * MAX_TEXTE:
        raise FichierIllisible(MESSAGE_COLLAGE_TROP_LONG)
    return _lire_tableau(_rangees_collees(texte))


# ---------------------------------------------------------------------------
# Des textes aux valeurs : oui/non, heure, jour, format
# ---------------------------------------------------------------------------
_OUI = {"oui", "o", "x", "1", "vrai", "true", "yes", "y"}
_NON = {"non", "n", "0", "faux", "false", "no"}


def lire_oui_non(texte: str) -> bool | None:
    """True, False, ou None si vide. Lève ValueError sinon."""
    cle = cle_texte(texte)
    if not cle:
        # « - » ou « — » : une case qu'on a voulu laisser vide ; « ✓ » n'en est pas une.
        if (texte or "").strip() in ("", "-", "–", "—"):
            return None
        if (texte or "").strip() in ("✓", "✔", "☑"):
            return True
        raise ValueError(texte)
    if cle in _OUI:
        return True
    if cle in _NON:
        return False
    raise ValueError(texte)


_HEURE = re.compile(r"(\d{1,2})\s*(?:[:h]\s*(\d{2})?)?(?::\d{2}(?:\.\d+)?)?")


def lire_heure(texte: str) -> time:
    """
    « 14:00 », « 9:30 », « 14h », « 14 h 30 », « 14 », « 00:30:00 »,
    « 1900-01-01 00:30 » ; « 24:30 » et « 25:00 » disent la nuit, comme sur
    certaines grilles. Lève ValueError si illisible.
    """
    net_ = " ".join((texte or "").lower().split())
    net_ = re.sub(r"^(?:\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4})[ t]", "", net_)
    m = _HEURE.fullmatch(net_)
    if not m:
        raise ValueError(texte)
    heures, minutes = int(m.group(1)), int(m.group(2) or 0)
    if heures > 29 or (heures >= 24 and heures - 24 >= FIN_DE_NUIT.hour):
        raise ValueError(texte)
    return time(heures % 24, minutes)


def normaliser_fin(texte: str) -> str:
    """La fin en « HH:MM » si elle se lit, sinon telle quelle : la fiche la refusera."""
    try:
        return lire_heure(texte).strftime("%H:%M")
    except ValueError:
        return texte


_MOIS = {cle_texte(m): i for i, m in enumerate(_MOIS_FR) if m}


def lire_jour(texte: str, jours: list[date], reference: date) -> date:
    """
    Le jour d'une cellule : « samedi 14/11 », « 14/11/2026 », « 2026-11-14 »,
    « samedi 14 novembre », « samedi ». Sans année, celle d'un jour proposé
    (`jours`), sinon l'année qui met la date au plus près de `reference` ; un nom
    de jour seul doit désigner un seul jour proposé. Lève ValueError, dont le
    texte est un message prêt à afficher.
    """
    s = " ".join((texte or "").lower().replace(",", " ").split())
    s = re.sub(r"[ t]\d{1,2}:\d{2}(:\d{2})?$", "", s)          # une heure collée à la date
    semaine = None
    premier, _, reste = s.partition(" ")
    cle = cle_texte(premier)
    for i, nom in enumerate(_JOURS_FR):
        if cle == nom or (len(cle) == 3 and nom.startswith(cle)):
            semaine, s = i, reste
            break
    if semaine is not None and not s:
        candidats = [j for j in jours if j.weekday() == semaine]
        if len(candidats) == 1:
            return candidats[0]
        raise ValueError(MESSAGE_JOUR)
    annee = None
    if m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s):
        annee, mois, jour = (int(g) for g in m.groups())
    elif m := re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{4}|\d{2}))?", s):
        jour, mois = int(m.group(1)), int(m.group(2))
        if m.group(3):
            annee = int(m.group(3)) + (2000 if len(m.group(3)) == 2 else 0)
    elif (m := re.fullmatch(r"(\d{1,2})(?:er)? ([^\W\d]+)\.?(?: (\d{4}))?", s)) \
            and cle_texte(m.group(2)) in _MOIS:
        jour, mois = int(m.group(1)), _MOIS[cle_texte(m.group(2))]
        annee = int(m.group(3)) if m.group(3) else None
    else:
        raise ValueError(MESSAGE_JOUR)
    if annee is not None:
        if not 2000 <= annee <= 2100:
            raise ValueError(MESSAGE_JOUR)
        annees = [annee]
    else:
        annees = [j.year for j in jours if (j.month, j.day) == (mois, jour)][:1] or sorted(
            range(reference.year - 1, reference.year + 2),
            key=lambda a: abs((a - reference.year) * 365
                              + (mois - reference.month) * 30 + jour - reference.day))
    for a in annees:
        try:
            trouve = date(a, mois, jour)
        except ValueError:
            continue
        if semaine is not None and trouve.weekday() != semaine:
            raise ValueError(MESSAGE_JOUR_INCOHERENT.format(
                date=trouve.strftime("%d/%m/%Y"), vrai=_JOURS_FR[trouve.weekday()],
                dit=_JOURS_FR[semaine]))
        return trouve
    raise ValueError(MESSAGE_JOUR)


_CLES_FORMATS = {
    **{cle_texte(f): f for f in models.FORMATS},
    **{cle_texte(l): f for f, l in models.LIBELLES_FORMATS.items()},
    "ffa": "chacun_pour_soi", "equipe": "equipes", "parequipes": "equipes",
}
# « 1v1 », « 2 vs 2 », « 4v4v4v4v4v4 » : les formes que le bureau tape.
_VERSUS = re.compile(r"([1-9][0-9]?)(?:vs?[1-9][0-9]?)+")


def lire_format(texte: str) -> tuple[str | None, int | None]:
    """`(format, taille d'équipe lue)` ; `(None, None)` si vide. Lève ValueError si inconnu."""
    cle = cle_texte(texte)
    if not cle:
        return None, None
    if cle in _CLES_FORMATS:
        return _CLES_FORMATS[cle], None
    if m := _VERSUS.fullmatch(cle):
        taille = int(m.group(1))
        if taille > 1:
            return "equipes", taille
        return ("un_contre_un" if re.fullmatch(r"1vs?1", cle) else "chacun_pour_soi"), None
    raise ValueError(MESSAGE_FORMAT)
