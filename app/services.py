"""
Logique métier du prêt — état des exemplaires, numéros de pochette, prêt/retour,
catalogue et statistiques.

POURQUOI CE MODULE EXISTE
-------------------------
On isole ici TOUTE la logique métier, séparée des routes HTTP (app/routes/*).
Avantages : ces fonctions sont testables sans serveur (voir tests/test_services.py)
et réutilisables (un futur module « prêts longue durée » pourra s'appuyer dessus).
Les routes se contentent d'appeler ces fonctions et de rendre des pages.

CONVENTIONS (valables dans tout le projet)
------------------------------------------
- Le code, les noms de variables, de fonctions et de colonnes sont en FRANÇAIS.
- `conn` : une connexion SQLite déjà ouverte (`sqlite3.Connection`). Chaque
  fonction la reçoit en paramètre plutôt que de l'ouvrir elle-même → testabilité
  et maîtrise de la transaction par l'appelant.
- Les fonctions de LECTURE ne committent pas ; les fonctions d'ÉCRITURE
  (`preter`, `rendre`, `repreter`) committent elles-mêmes.
- Les écritures qui touchent aux POCHETTES s'entourent de `transaction(conn)`
  (voir sa docstring) : le numéro doit être lu et réservé d'un seul bloc, sans
  quoi deux bénévoles simultanés repartent avec la même pochette.
- Une « ligne » SQLite est un `sqlite3.Row` (accès par nom de colonne) ; on la
  convertit en `dict` avant de la renvoyer, pour découpler l'appelant de sqlite3.
- Vocabulaire métier :
    * exemplaire  = une boîte physique unique (clé `id_exemplaire`, TEXT).
    * titre       = un jeu, regroupant ses exemplaires (clé `reference_titre`).
    * pochette    = emplacement numéroté où l'on dépose la pièce d'identité.
    * prêt        = une ligne de la table `prets` (sortie + éventuel retour).

RÈGLES MÉTIER NON NÉGOCIABLES (voir docs/specification.md §3, §5, §6)
--------------------------------------------------------------------
- L'état d'un exemplaire est DÉDUIT, jamais stocké : il est SORTI s'il existe un
  prêt avec `date_retour IS NULL`, DISPONIBLE sinon.
- Numéro de pochette : à partir de 1, on attribue toujours le PLUS PETIT numéro
  libre, recyclé au retour, et SANS PLAFOND (on ne refuse jamais un prêt).
- L'historique des prêts n'est jamais purgé : il alimente les statistiques.
"""

from __future__ import annotations

import contextlib
import hashlib
import re
import secrets
import sqlite3
import unicodedata
from collections import Counter
from collections.abc import Sequence
from typing import NamedTuple
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from app.db import vider_le_journal_d_ecriture
from app import bgg, categories_jeu, classement

# Fuseau de l'événement (saisies « 20h », « 2h du matin » = heure locale FR).
# Les horodatages sont STOCKÉS en UTC ; on convertit aux frontières (filtre,
# affichage). Comme tout est en ISO 8601 UTC à offset fixe « +00:00 », la
# comparaison de bornes peut se faire par simple comparaison de chaînes.
FUSEAU_LOCAL = ZoneInfo("Europe/Paris")
FUSEAU_UTC = ZoneInfo("UTC")


def local_vers_utc_iso(saisie: str | None) -> str | None:
    """
    Convertit une saisie locale `datetime-local` ('AAAA-MM-JJTHH:MM') en chaîne
    ISO 8601 UTC ('...+00:00'), pour filtrer la colonne date_sortie.

    Returns:
        La chaîne UTC, ou None si la saisie est vide/invalide.
    """
    if not saisie:
        return None
    try:
        dt = datetime.fromisoformat(saisie)          # naïf (heure locale)
    except ValueError:
        return None
    return dt.replace(tzinfo=FUSEAU_LOCAL).astimezone(FUSEAU_UTC).isoformat(timespec="seconds")


def format_local(iso_utc: str | None) -> str:
    """
    Un horodatage UTC ('...+00:00') à montrer, en heure locale :
    « 15/12/2026 19h17 » (heure écrite par `format_heure`, lot agenda-7b).
    Une valeur illisible est rendue telle quelle. Pour une cellule de
    tableur ou le journal, voir `format_local_brut`.
    """
    if not iso_utc:
        return ""
    try:
        dt = datetime.fromisoformat(iso_utc)
    except ValueError:
        return iso_utc
    local = dt.astimezone(FUSEAU_LOCAL)
    return f"{local:%d/%m/%Y} {format_heure(local)}"


def format_local_brut(iso_utc: str | None) -> str:
    """
    Le même horodatage, BRUT : « 15/12/2026 19:17 ». Pour une cellule
    d'export `.xlsx`/CSV (un tableur trie et calcule sur « HH:MM ») et pour
    le journal d'activité ; hors de la règle d'écriture des heures, qui vise
    ce qu'on montre (spécification § 5).
    """
    if not iso_utc:
        return ""
    try:
        dt = datetime.fromisoformat(iso_utc)
    except ValueError:
        return iso_utc
    return dt.astimezone(FUSEAU_LOCAL).strftime("%d/%m/%Y %H:%M")


def _instant_local(iso_utc: str | None) -> datetime | None:
    """Un horodatage UTC ISO en heure locale ; None s'il est absent ou illisible
    (sans fuseau, il est tenu pour UTC, comme tout ce que l'on stocke)."""
    try:
        dt = datetime.fromisoformat(iso_utc)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(FUSEAU_LOCAL)


def heure_locale(iso_utc: str | None) -> str:
    """
    L'heure locale d'un horodatage UTC ISO, à montrer : « 19h17 », « 8h » ;
    chaîne vide si l'horodatage est absent ou illisible.
    """
    local = _instant_local(iso_utc)
    return format_heure(local) if local else ""


def plage_locale(debut_iso: str | None, fin_iso: str | None) -> str:
    """Deux horodatages UTC ISO -> « 18h – 20h » en heure locale ; une seule
    heure si l'autre est illisible."""
    debut, fin = _instant_local(debut_iso), _instant_local(fin_iso)
    if debut and fin:
        return format_plage(debut, fin)
    return heure_locale(debut_iso) or heure_locale(fin_iso)


# ÉCRITURE DES HEURES (lot agenda-7, `docs/specification.md` § 5) : sans
# espace autour du « h », jamais de zéro devant l'heure, deux chiffres de
# minutes, rien après le « h » pour une heure pile — « 20h », « 8h05 »,
# « 20h30 ». Domicile UNIQUE de cette écriture : tout texte d'heure montré
# aux gens passe par `format_heure` (heure d'horloge) ou `format_duree`
# (durée). Les formats destinés aux machines (`.ics`, ISO, valeurs des
# champs, colonnes `HH:MM` des exports) ne passent pas par ici. Garde-fou :
# `tests/test_heures_compactes.py`.
def format_heure(valeur: "datetime | time | str | int", minute: int = 0) -> str:
    """
    Une heure d'horloge à montrer : « 20h », « 20h30 », « 8h05 », « 0h05 ».

    Args:
        valeur: un `datetime` ou un `time` (déjà en heure locale), une chaîne
            « HH:MM » (heure murale en base, champ d'un formulaire), ou un
            nombre d'heures entier (étiquette d'une colonne d'heure).
        minute: les minutes, quand `valeur` est un entier.
    """
    if isinstance(valeur, str):
        hh, mm = valeur.split(":")[:2]
        heure, minute = int(hh), int(mm)
    elif isinstance(valeur, int):
        heure = valeur
    else:
        heure, minute = valeur.hour, valeur.minute
    return f"{heure}h{minute:02d}" if minute else f"{heure}h"


def format_plage(debut: "datetime | time | str", fin: "datetime | time | str") -> str:
    """
    Un intervalle d'heures à montrer : « 18h32 – 19h32 », « 20h – 23h30 »
    (tiret demi-cadratin entouré d'espaces). Accepte ce qu'accepte
    `format_heure` ; l'appelant ajoute le jour ou « (le lendemain) ».
    """
    return f"{format_heure(debut)} – {format_heure(fin)}"


def format_duree(secondes: float | None) -> str:
    """
    Met en forme une durée en secondes : « 45 min », « 2h05 », « 1h »,
    « 3 j 4h », « 1 j » (même écriture que `format_heure`).

    Returns:
        Chaîne lisible, ou « — » si la durée est inconnue (None).
    """
    if secondes is None:
        return "—"
    secondes = int(secondes)
    jours, reste = divmod(secondes, 86400)
    heures, reste = divmod(reste, 3600)
    minutes = reste // 60
    if jours:
        return f"{jours} j {heures}h" if heures else f"{jours} j"
    if heures:
        return format_heure(heures, minutes)
    return f"{minutes} min"


def format_taille(octets: int) -> str:
    """Taille lisible : « 512 o », « 84 Ko », « 3,2 Mo », « 16,4 Go »."""
    if octets < 1024:
        return f"{octets} o"
    if octets < 1024 ** 2:
        return f"{octets / 1024:.0f} Ko"
    if octets < 1024 ** 3:
        return f"{octets / 1024 ** 2:.1f} Mo".replace(".", ",")
    return f"{octets / 1024 ** 3:.1f} Go".replace(".", ",")


def pluriel(n: int, singulier: str, pluriel: str) -> str:
    """
    Accord au singulier ou au pluriel selon `n` (grammaire FR : -1/0/1 =
    singulier, |n| >= 2 = pluriel). Enregistrée comme global Jinja
    (`app/templating.py`) et utilisable dans TOUS les gabarits sans import :
    `{{ n }} {{ pluriel(n, 'jeu', 'jeux') }}` — remplace les pluriels
    parenthésés type « jeu(x) », « prêt(s) ».

    Args:
        n: la quantité qui détermine l'accord.
        singulier: forme au singulier (ex. « jeu »).
        pluriel: forme au pluriel (ex. « jeux » — jamais déduite
            automatiquement, les pluriels irréguliers sont fréquents en FR).
    """
    return singulier if -1 <= n <= 1 else pluriel


# Un jeu rendu moins de SEUIL_ERREUR_PRET_S après sa sortie n'a pas été prêté :
# mauvaise boîte scannée, ou visiteur qui se ravise au comptoir. La ligne est
# alors requalifiée en `motif = 'erreur'` et sort des statistiques (voir
# `_marquer_erreur_si_immediat`). Seuil volontairement bas : au-delà d'une
# minute, un retour rapide reste un vrai prêt (un jeu essayé sur place).
SEUIL_ERREUR_PRET_S = 60

# Un jeu prêté au public et dehors depuis SEUIL_LONGUE_SORTIE_S ou plus porte
# le repère « longue sortie » sur la page bénévole « Jeux sortis » (lot
# bilan-1). Borne INCLUSIVE : à 3 h pile, le repère s'allume. Ce n'est pas une
# alerte, c'est une piste pour le comptoir : une boîte oubliée sur une table,
# un retour qui n'a pas été scanné. Les sorties « tournoi » n'ont jamais ce
# repère : un tournoi long est normal, et le bureau sait où il se joue.
SEUIL_LONGUE_SORTIE_S = 3 * 3600

# Un prêt jamais scanné en retour, clos plus tard par un re-prêt ou par
# l'escalade du transfert, prend `motif = 'oubli'` (voir `_clore_pret_oublie`).
# Ce n'est PAS une erreur : la boîte est bien sortie chez un visiteur, le prêt
# compte donc dans les totaux, les palmarès et les prêts heure par heure. Seule sa DURÉE
# est fausse — elle court jusqu'au moment où quelqu'un s'aperçoit de l'oubli,
# parfois des heures plus tard —, d'où son exclusion de la durée moyenne et un
# « durée inconnue » dans la liste détaillée.
MOTIF_OUBLI = "oubli"
# Motifs des prêts AU PUBLIC, ceux que les statistiques comptent. `tournoi`,
# `demo` et `erreur` n'en font pas partie ; la durée moyenne, elle, ne lit
# que `pret`.
MOTIFS_COMPTES = ("pret", MOTIF_OUBLI)
_SQL_MOTIFS_COMPTES = "IN (" + ", ".join(f"'{m}'" for m in MOTIFS_COMPTES) + ")"

# SORTIES SANS POCHETTE (lot comptoir-3). Une boîte sort du prêt sans pièce
# d'identité ni pochette, hors statistiques : pour un tournoi, ou pour la
# montrer à une table (démonstration, animation). UNE SEULE RÈGLE pour tous
# ses lecteurs — écran de prêt, `/sortis`, fiche, écran de salle, journal,
# organisation, achats : ils demandent « ce motif est-il une sortie sans
# pochette, et comment la dire ? » ici, au lieu de tester `== "tournoi"`. Un
# motif ajouté plus tard l'est en une ligne, et nulle part à moitié.
#
# L'ordre du dictionnaire est celui des boutons de l'écran « Disponible » et
# des sections de `/sortis`. `url` est le dernier segment de la route
# d'écriture (`POST /pret/<id>/<url>`). Les mots servent tels quels : « Sorti
# {pour} », « {en} depuis… », « {retour} », « Cette sortie est
# {cette_sortie} ». `action_journal` appartient au vocabulaire fermé du
# journal (`app/journal.py`).
MOTIF_TOURNOI = "tournoi"
MOTIF_DEMO = "demo"
SORTIES_SANS_POCHETTE = {
    MOTIF_TOURNOI: {"url": "tournoi", "nom": "tournoi", "pour": "pour un tournoi",
                    "en": "en tournoi", "section": "En tournoi",
                    "retour": "retour de tournoi",
                    "cette_sortie": "un prêt de tournoi",
                    "action_journal": "sortie_tournoi"},
    MOTIF_DEMO: {"url": "demo", "nom": "démo", "pour": "pour une démo",
                 "en": "en démo", "section": "En démo",
                 "retour": "retour de démo",
                 "cette_sortie": "une démo",
                 "action_journal": "sortie_demo"},
}


def sortie_sans_pochette(motif: str | None, defaut: str | None = None) -> dict | None:
    """Les mots d'une sortie sans pochette (voir `SORTIES_SANS_POCHETTE`),
    ou None quand `motif` n'en est pas une (prêt au public, erreur, oubli,
    boîte disponible). `defaut` : le motif dont prendre les mots quand
    `motif` n'en est pas une — un refus d'avant le lot comptoir-3, qui ne
    portait pas son motif, parlait toujours de tournoi. Exposée aux
    gabarits."""
    return SORTIES_SANS_POCHETTE.get(motif) or SORTIES_SANS_POCHETTE.get(defaut)


def _duree_secondes(sortie_iso: str, retour_iso: str | None) -> float:
    """Durée d'un prêt en secondes (jusqu'à `retour_iso`, ou jusqu'à maintenant)."""
    debut = datetime.fromisoformat(sortie_iso)
    fin = datetime.fromisoformat(retour_iso) if retour_iso else datetime.now(timezone.utc)
    return (fin - debut).total_seconds()


def _filtre_periode(colonne: str, debut: str | None, fin: str | None) -> tuple[str, list]:
    """
    Construit un fragment SQL « AND <colonne> >= ? AND <colonne> < ? » selon les
    bornes fournies (UTC ISO). Retourne (fragment, params) — fragment vide si
    aucune borne. Borne de fin EXCLUSIVE.
    """
    fragment, params = "", []
    if debut:
        fragment += f" AND {colonne} >= ?"
        params.append(debut)
    if fin:
        fragment += f" AND {colonne} < ?"
        params.append(fin)
    return fragment, params


# ---------------------------------------------------------------------------
# AU PARC — la boîte retirée (série comptoir, lot 6)
#
# Une boîte retirée n'est jamais supprimée : ses prêts la référencent. Deux
# questions, deux fonctions, et AUCUNE condition recopiée à la main dans une
# requête :
# - « est-elle au parc aujourd'hui ? » — catalogue, disponibilité, compteurs,
#   étiquettes, rangement : `condition_au_parc` ;
# - « était-elle au parc pendant cette période ? » — toute statistique qui
#   compte des boîtes ou des jeux du catalogue : `condition_au_parc_pendant`.
#   Une boîte retirée après le début de la période y compte encore, une boîte
#   retirée avant n'y compte plus : un bilan déjà publié ne bouge pas quand
#   on retire une boîte l'année suivante. Symétriquement (lot comptoir-8b),
#   une boîte ENTRÉE au parc après la fin de la période n'y compte pas :
#   un jeu de passage nommé en 2026 n'entre pas dans le bilan de 2025.
# Les PRÊTS, eux, ne se filtrent jamais : une boîte ne sort plus après son
# retrait, tous ses prêts datent d'avant, et ils restent comptés.
# ---------------------------------------------------------------------------
def condition_au_parc(alias: str = "e") -> str:
    """Fragment SQL : la boîte `alias` est au parc aujourd'hui (non retirée)."""
    return f"{alias}.retiree_le IS NULL"


def condition_au_parc_pendant(debut: str | None, fin: str | None,
                              alias: str = "e") -> tuple[str, list]:
    """
    Fragment SQL et paramètres : la boîte `alias` était au parc pendant la
    période [`debut`, `fin`[ (UTC ISO, le format de `maintenant()` ; fin
    EXCLUSIVE, comme `_filtre_periode`).

    Au parc pendant la période =
    - jamais retirée, ou retirée APRÈS son début (`retiree_le`) ;
    - ET entrée au parc avant sa fin (`entree_le`), ou depuis toujours
      (`entree_le` NULL : toute boîte du tableur, de l'administration, et
      toute boîte d'une base d'avant le lot comptoir-8b).
    Une borne absente ne filtre rien de son côté : « toutes périodes » (ni
    début ni fin) compte toutes les boîtes, et une période sans fin
    (l'édition en cours) n'écarte aucune boîte selon son entrée.

    À RÉUTILISER par tout nouveau lecteur qui compte des boîtes ou des jeux
    dans une statistique (docs/guide-developpeur.md).
    """
    conditions, params = [], []
    if debut:
        conditions.append(f"({alias}.retiree_le IS NULL OR {alias}.retiree_le > ?)")
        params.append(debut)
    if fin:
        conditions.append(f"({alias}.entree_le IS NULL OR {alias}.entree_le < ?)")
        params.append(fin)
    if not conditions:
        return "1 = 1", []
    return " AND ".join(conditions), params


def maintenant() -> str:
    """
    Horodatage courant au format ISO 8601, en UTC, à la seconde.

    On stocke toujours en UTC (ex. ``2026-06-16T14:01:18+00:00``) pour éviter
    toute ambiguïté de fuseau ou d'heure d'été ; la conversion en heure locale,
    si besoin, se fait à l'affichage.

    Returns:
        La date/heure courante UTC sous forme de chaîne ISO 8601.
    """
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ===========================================================================
# LECTURE / ÉTAT
# ===========================================================================
def info_exemplaire(conn: sqlite3.Connection, id_exemplaire: str) -> dict | None:
    """
    Renvoie les informations d'un exemplaire et de son titre.

    Jointure `exemplaires` → `titres` : on récupère en une fois l'identité de la
    boîte et toutes les caractéristiques du jeu (utile pour la fiche publique).

    Args:
        conn: connexion SQLite ouverte.
        id_exemplaire: identifiant de la boîte (TEXT, ex. "00472").

    Returns:
        Un dict des colonnes (id_exemplaire, reference_titre, nom, categorie,
        nb_joueurs_min/max, duree_min, age_min, editeur, auteur, annee_edition,
        descriptif, les trois lettres du code de classement — l'étiquette
        de réimpression en dépend — et l'identifiant BoardGameGeek, pour le
        lien public quand l'instance l'a choisi), `retiree_le` et
        `motif_retrait` (None tant que la boîte est au parc), ou ``None`` si
        l'exemplaire est inconnu. Une boîte RETIRÉE est trouvée : c'est
        l'écran qui dit « boîte retirée », jamais un 404.
    """
    row = conn.execute(
        """
        SELECT e.id_exemplaire, t.reference_titre, t.nom, t.type_jeu, t.categorie,
               t.nb_joueurs_min, t.nb_joueurs_max, t.duree_min, t.age_min,
               t.editeur, t.auteur, t.annee_edition, t.descriptif,
               t.lettre_public, t.lettre_jeu, t.lettre_materiel, t.bgg_id,
               e.retiree_le, e.motif_retrait
        FROM exemplaires e
        JOIN titres t ON t.reference_titre = e.reference_titre
        WHERE e.id_exemplaire = ?
        """,
        (id_exemplaire,),
    ).fetchone()
    return dict(row) if row else None


# ---------------------------------------------------------------------------
# SAISIE AU CLAVIER DU CODE DE LA BOÎTE
#
# Le secours clavier (« QR illisible ? tapez le code ») est le SEUL chemin où
# le code n'arrive pas d'un QR : il est recopié à l'oeil, depuis une étiquette
# collée sur une boîte, par quelqu'un qui en scanne des centaines dans la
# journée. Trois écarts de frappe sont donc attendus — un zéro de tête oublié
# (« 42 » pour « 042 »), une minuscule (« e001 »), un espace collé — et aucun
# ne doit renvoyer « Aucune boîte ne porte le code ».
#
# CE RÉSOLVEUR NE SERT QUE LÀ. Il n'a rien à faire dans `info_exemplaire`, que
# vingt appelants utilisent pour la fiche publique /jeu/<id>, l'administration
# et toutes les routes de prêt : ces valeurs-là viennent d'un QR ou d'une URL,
# elles sont EXACTES par construction. Les rendre floues ferait répondre
# /jeu/42 pour la boîte 042 — une seconde URL pour une même boîte, que rien ne
# demande et que les moteurs de recherche indexeraient deux fois.
# ---------------------------------------------------------------------------

# Zéros de tête du premier nombre du code, quel que soit ce qui le précède :
# « 001 » -> « 1 », « E001 » -> « E1 », « A0001 » -> « A1 ». Le lookahead
# garde le dernier chiffre, donc « 000 » -> « 0 » et « 0 » ne bouge pas.
_ZEROS_DE_TETE = re.compile(r"^([^0-9]*)0+(?=[0-9])")

# Au-delà, la liste des codes proches cesse d'aider et devient un mur de texte
# sur un écran de téléphone. Le plafond est posé à L'AFFICHAGE et non dans le
# résolveur : celui-ci rend tout ce qu'il a trouvé, à charge de l'écran d'en
# montrer ce qui tient.
MAX_CODES_PROCHES = 5


def cle_saisie(code: str) -> str:
    """
    Clé de RAPPROCHEMENT d'un code tapé au clavier — espaces retirés, casse
    ignorée, zéros de tête ignorés.

    Sert uniquement à retrouver une boîte. Ce qui est stocké en base et affiché
    à l'écran reste la chaîne d'origine : `id_exemplaire` est du TEXT, jamais
    réinterprété comme un entier (docs/specification.md §3.1).

    Args:
        code: ce que le bénévole a tapé, ou un code du catalogue.

    Returns:
        La clé normalisée, éventuellement vide si `code` ne portait que des
        espaces.
    """
    return _ZEROS_DE_TETE.sub(r"\1", "".join(code.split()).upper())


def resoudre_code_saisi(
    conn: sqlite3.Connection, code: str
) -> tuple[str | None, list[str]]:
    """
    Retrouve l'`id_exemplaire` EXACT d'une boîte à partir d'un code tapé au
    clavier. Essai exact d'abord, repli normalisé ensuite.

    Le repli n'est accepté que s'il ramène UNE SEULE boîte : deux
    correspondances, on ne devine pas, on redemande. Sur notre catalogue les
    704 codes donnent 704 clés distinctes, donc cette garde n'y sert jamais —
    elle est là pour un catalogue où « 042 » et « 42 » coexisteraient, et c'est
    précisément pour celui-là qu'elle ne doit pas sauter.

    Le parcours du catalogue se fait en Python et non en SQL : la
    normalisation n'aurait alors plus un seul domicile, et elle vivrait en
    double dans deux langages qui divergeraient. Le coût est négligeable — ce
    chemin ne s'emprunte qu'à la frappe d'un humain, quelques fois par jour.

    Args:
        conn: connexion SQLite ouverte.
        code: ce que le bénévole a tapé (espaces de bord tolérés).

    Returns:
        Un couple `(id_exemplaire, codes_proches)`. `id_exemplaire` est
        l'identifiant exact tel qu'il est écrit en base, ou ``None`` si rien
        n'a pu être retrouvé SANS DEVINER. `codes_proches` ne porte quelque
        chose que dans ce dernier cas et seulement s'il y avait PLUSIEURS
        candidats — de quoi nommer l'ambiguïté à l'écran plutôt que d'annoncer
        à tort que la boîte n'existe pas.
    """
    code = (code or "").strip()
    if not code:
        return None, []

    # 1) Essai exact — toujours prioritaire : un code réellement présent au
    #    catalogue ne doit jamais être arbitré par la normalisation.
    row = conn.execute(
        "SELECT id_exemplaire FROM exemplaires WHERE id_exemplaire = ?", (code,)
    ).fetchone()
    if row:
        return row[0], []

    # 2) Repli normalisé.
    cle = cle_saisie(code)
    if not cle:
        return None, []
    proches = [
        ligne[0]
        for ligne in conn.execute("SELECT id_exemplaire FROM exemplaires")
        if cle_saisie(ligne[0]) == cle
    ]
    if len(proches) == 1:
        return proches[0], []
    return None, sorted(proches)


def message_code_introuvable(code: str, codes_proches: list[str] | None = None) -> str:
    """
    Le message rendu quand un code saisi ne mène à aucune boîte — UN SEUL
    DOMICILE pour les quatre écrans qui l'affichent.

    Jamais bloquant (docs/specification.md §2) : il nomme le code
    refusé, que le champ garde prérempli, et dit quoi faire. Quand plusieurs
    boîtes se ressemblent, il les liste au lieu de prétendre qu'aucune
    n'existe — ce qui ferait retaper la même chose.

    Args:
        code: le code tel que tapé, restitué à l'identique.
        codes_proches: les candidats d'une saisie ambiguë (`resoudre_code_saisi`).

    Returns:
        La phrase à afficher.
    """
    if codes_proches:
        liste = ", ".join(f"« {c} »" for c in codes_proches[:MAX_CODES_PROCHES])
        return (f"Plusieurs boîtes ressemblent à « {code} » : {liste}. "
                "Tapez le code exact, zéros compris.")
    return f"Aucune boîte ne porte le code « {code} ». Vérifiez et réessayez."


def message_boite_retiree(info: dict) -> str:
    """
    La phrase d'une boîte RETIRÉE trouvée par un code (lot comptoir-6) — un
    seul domicile pour les écrans du scanner qui la rencontrent sans ouvrir
    sa page de prêt (mode rangement).
    """
    return (f"La boîte « {info['id_exemplaire']} » ({info['nom']}) a été retirée "
            "du catalogue : elle n'a plus de place à recevoir. Scannez la "
            "boîte suivante.")


def drapeau_url_actif(valeur: str) -> bool:
    """
    Un drapeau passé en paramètre d'URL est-il allumé ?

    DOMICILE UNIQUE de la règle, née avec le `?debug=1` du scanner : SEULE la
    valeur « 1 » allume un mode. Un « ?lettres=0 » ou un « ?saisi=oui » collé
    dans une barre d'adresse retombe sur le comportement par défaut au lieu de
    l'allumer à moitié.

    Les lecteurs NOMMÉS ci-dessous délèguent ici : ce n'est pas la comparaison
    qui mérite un domicile commun, c'est le motif de ce choix — le dupliquer,
    c'est le voir diverger au premier drapeau qui accepterait « true ».
    """
    return valeur == "1"


def clavier_lettres_demande(valeur: str) -> bool:
    """
    Le clavier complet est-il demandé ? (`?lettres=1` de la saisie manuelle)

    Une valeur inattendue retombe sur le pavé numérique, qui convient à 97 %
    du catalogue.
    """
    return drapeau_url_actif(valeur)


def arrivee_par_saisie(valeur: str) -> bool:
    """
    Est-on arrivé sur la fiche de prêt en TAPANT un code ? (`?saisi=1`)

    Posé par `/scanner/saisie` sur sa redirection, lu par l'écran de prêt pour
    y afficher le bandeau qui NOMME la boîte avant toute action. La saisie
    manuelle est le seul chemin qui puisse atterrir sur une mauvaise boîte
    EXISTANTE : un scan ne se trompe pas de code, une frappe si, et taper
    « 042 » au lieu de « 043 » ouvre un écran parfaitement valide.

    Le drapeau ne dit QUE le chemin d'arrivée, jamais ce qui a été tapé : le
    bandeau nomme le code canonique — celui qui est imprimé sur la boîte qu'on
    tient — et le nom du jeu. C'est cette confrontation-là qui fait repérer une
    faute de frappe, pas la répétition des touches qu'on vient d'appuyer.
    """
    return drapeau_url_actif(valeur)


def lien_bascule_clavier(request) -> str:
    """
    URL de l'écran COURANT, clavier de la saisie manuelle BASCULÉ — cible du
    lien du fragment `_saisie_manuelle.html`.

    Reconstruite depuis la requête plutôt qu'écrite en dur dans chaque
    gabarit : cet écran se réaffiche depuis cinq routes différentes selon
    qu'on l'ouvre, qu'on s'y trompe de code ou qu'on y range une boîte, et la
    bascule doit rendre exactement le même écran, code saisi et message
    d'erreur compris. Écrire « /scanner?lettres=1 » en dur ferait perdre au
    bénévole ce qu'il vient de taper à l'instant précis où il découvre qu'il
    lui faut des lettres.

    La bascule va DANS LES DEUX SENS. Le pavé numérique reste le bon outil
    pour 97 % du catalogue : y renvoyer une porte, c'est éviter qu'une seule
    boîte d'extension condamne au clavier complet tout le reste d'une séance
    de rangement, l'écran se réaffichant depuis sa propre URL après chaque
    code accepté.

    Args:
        request: la requête en cours de rendu.

    Returns:
        Le chemin courant, ses autres paramètres conservés, `lettres` posé ou
        retiré selon l'état présent.
    """
    parametres = dict(request.query_params)
    if clavier_lettres_demande(parametres.get("lettres", "")):
        parametres.pop("lettres")
    else:
        parametres["lettres"] = "1"
    return f"{request.url.path}?{urlencode(parametres)}"


def pret_en_cours(conn: sqlite3.Connection, id_exemplaire: str) -> dict | None:
    """
    Renvoie le prêt NON CLOS d'un exemplaire (celui dont `date_retour IS NULL`).

    C'est la brique qui matérialise l'état « sorti » : s'il existe une telle
    ligne, l'exemplaire est dehors. On trie par `id_pret` décroissant et on
    limite à 1 par sécurité (il ne devrait jamais y en avoir plus d'un ouvert).

    Args:
        conn: connexion SQLite ouverte.
        id_exemplaire: identifiant de la boîte.

    Returns:
        Un dict {id_pret, numero_pochette, date_sortie} si l'exemplaire est
        sorti, sinon ``None``.
    """
    row = conn.execute(
        """
        SELECT id_pret, numero_pochette, date_sortie, motif
        FROM prets
        WHERE id_exemplaire = ? AND date_retour IS NULL
        ORDER BY id_pret DESC
        LIMIT 1
        """,
        (id_exemplaire,),
    ).fetchone()
    return dict(row) if row else None


def est_sorti(conn: sqlite3.Connection, id_exemplaire: str) -> bool:
    """Raccourci booléen : True si l'exemplaire a un prêt non clos."""
    return pret_en_cours(conn, id_exemplaire) is not None


# ===========================================================================
# CATÉGORIES DE JEU — la liste, sa liaison et la copie (série « categories »)
#
# Un titre porte une LISTE de catégories (`titres_categories`, vocabulaire
# `categories_jeu`, voir `app/models.py`). Découpage d'une case et clé de
# rapprochement : `app/categories_jeu.py`, pur. Ici, les écritures.
#
# `titres.categorie` est une COPIE DÉRIVÉE de la liaison (« Cartes, Ambiance »)
# que les lecteurs d'avant lisent sans changement. UN SEUL CHEMIN L'ÉCRIT :
# `ecrire_categories_titre`, qui écrit la liaison et la copie ensemble. L'import,
# « Créer un jeu », l'éditeur de fiche et la migration y passent tous.
# ===========================================================================
def lire_vocabulaire_categories(conn: sqlite3.Connection) -> dict[str, str]:
    """Les catégories de jeu en base : clé de rapprochement -> graphie."""
    return {r["cle"]: r["nom"] for r in conn.execute(
        "SELECT cle, nom FROM categories_jeu")}


def forme_canonique_categories(conn: sqlite3.Connection,
                               case: str | None) -> str | None:
    """
    La copie qu'écrirait `ecrire_categories_titre` pour `case`, sans rien
    écrire : les graphies en base pour les catégories connues, celle de la
    saisie pour les autres. Sert à comparer une saisie à la base
    (« cartes, ambiance » face à « Cartes, Ambiance » : rien à changer).
    """
    return categories_jeu.canoniser(case, lire_vocabulaire_categories(conn))


def purger_categories_orphelines(conn: sqlite3.Connection) -> int:
    """
    Supprime les catégories que plus aucun titre ne porte ; leur nombre. Ne
    committe pas : l'appelant est dans sa transaction.
    """
    return conn.execute(
        "DELETE FROM categories_jeu WHERE NOT EXISTS ("
        "SELECT 1 FROM titres_categories tc "
        "WHERE tc.id_categorie_jeu = categories_jeu.id_categorie_jeu)").rowcount


def lister_categories_jeu(conn: sqlite3.Connection) -> list[dict]:
    """
    Le vocabulaire des catégories de jeu, pour les cases du catalogue et de
    l'éditeur et les menus d'administration : [{cle, nom}], en ordre
    alphabétique de la CLÉ (sans casse ni accents : « Énigmes » avant
    « Enquête », pas après « Stratégie »), puis de la graphie.

    Une catégorie n'existe que portée par au moins un titre (purge des
    orphelines) : la liste ne propose jamais une case vide de sens.
    """
    return [dict(r) for r in conn.execute(
        "SELECT cle, nom FROM categories_jeu ORDER BY cle, nom")]


def categories_du_titre(conn: sqlite3.Connection,
                        reference_titre: str) -> list[dict]:
    """Les catégories d'un titre, dans leur ordre : [{cle, nom}]."""
    return [dict(r) for r in conn.execute(
        "SELECT c.cle, c.nom FROM titres_categories tc "
        "JOIN categories_jeu c ON c.id_categorie_jeu = tc.id_categorie_jeu "
        "WHERE tc.reference_titre = ? ORDER BY tc.rang", (reference_titre,))]


# Condition SQL « le titre `t` porte la catégorie de clé ? » — DOMICILE UNIQUE
# du filtre par catégorie : le catalogue public, « Ranger les jeux » (qui
# réutilise `lister_catalogue`) et les étiquettes en lot la partagent. Une
# condition par clé, jointes en ET.
CONDITION_PORTE_CATEGORIE = (
    "EXISTS (SELECT 1 FROM titres_categories tc "
    "JOIN categories_jeu c ON c.id_categorie_jeu = tc.id_categorie_jeu "
    "WHERE tc.reference_titre = t.reference_titre AND c.cle = ?)")


def ecrire_categories_titre(conn: sqlite3.Connection, reference_titre: str,
                            case: str | None, purger: bool = True) -> list[str]:
    """
    Écrit les catégories d'un titre depuis une case brute (« cartes,Ambiance »)
    — SEUL CHEMIN D'ÉCRITURE de `titres_categories` et de `titres.categorie`.

    Dans une transaction (`transaction`, greffée sur celle de l'appelant s'il
    en a une ouverte) :
    1. la case est découpée (`categories_jeu.decouper`) ; chaque catégorie est
       retrouvée par sa clé, sous sa graphie en base, ou CRÉÉE sous la graphie
       de la saisie — jamais de refus ;
    2. la liaison est réécrite dans l'ordre de la case, si elle a changé ;
    3. la copie `titres.categorie` reçoit la jointure des graphies, si elle a
       changé ;
    4. les catégories devenues orphelines sont supprimées, sauf `purger=False`
       (l'import et la migration purgent une seule fois, à la fin : une
       catégorie que le fichier retire d'un jeu et donne à un autre ne doit pas
       disparaître puis renaître entre deux lignes).

    Ne touche jamais `modifie_le` : c'est à l'éditeur de la poser, la
    migration et l'import ne le font pas. Une case vide retire toutes les
    catégories du titre. Un titre inconnu : rien n'est écrit.

    Returns:
        Les graphies des catégories CRÉÉES par cet appel, dans l'ordre.
    """
    crees: list[str] = []
    with transaction(conn):
        titre = conn.execute("SELECT categorie FROM titres WHERE reference_titre = ?",
                             (reference_titre,)).fetchone()
        if titre is None:
            return crees
        ids: list[int] = []
        graphies: list[str] = []
        for nom in categories_jeu.decouper(case):
            cle = categories_jeu.cle(nom)
            ligne = conn.execute(
                "SELECT id_categorie_jeu, nom FROM categories_jeu WHERE cle = ?",
                (cle,)).fetchone()
            if ligne is None:
                ids.append(conn.execute(
                    "INSERT INTO categories_jeu (nom, cle) VALUES (?, ?)",
                    (nom, cle)).lastrowid)
                graphies.append(nom)
                crees.append(nom)
            else:
                ids.append(ligne["id_categorie_jeu"])
                graphies.append(ligne["nom"])
        actuels = [r[0] for r in conn.execute(
            "SELECT id_categorie_jeu FROM titres_categories "
            "WHERE reference_titre = ? ORDER BY rang", (reference_titre,))]
        if actuels != ids:
            conn.execute("DELETE FROM titres_categories WHERE reference_titre = ?",
                         (reference_titre,))
            conn.executemany(
                "INSERT INTO titres_categories (reference_titre, id_categorie_jeu, "
                "rang) VALUES (?, ?, ?)",
                [(reference_titre, id_cat, rang) for rang, id_cat in enumerate(ids)])
        copie = categories_jeu.joindre(graphies)
        if titre["categorie"] != copie:
            conn.execute("UPDATE titres SET categorie = ? WHERE reference_titre = ?",
                         (copie, reference_titre))
        if purger:
            purger_categories_orphelines(conn)
    return crees


def ages_disponibles(conn: sqlite3.Connection) -> list[int]:
    """
    Liste les âges minimum distincts présents (pour le menu « âge » du filtre).

    Returns:
        Liste d'entiers (âges min), triée croissant.
    """
    rows = conn.execute(
        "SELECT DISTINCT age_min FROM titres WHERE age_min IS NOT NULL ORDER BY age_min"
    ).fetchall()
    return [r[0] for r in rows]


def max_joueurs(conn: sqlite3.Connection) -> int:
    """
    Plus grand `nb_joueurs_max` du catalogue (borne haute du menu « joueurs »).

    Returns:
        Un entier (0 si aucune donnée de joueurs n'est renseignée).
    """
    val = conn.execute("SELECT MAX(nb_joueurs_max) FROM titres").fetchone()[0]
    return val or 0


def lister_catalogue(conn: sqlite3.Connection, categories: Sequence[str] = (),
                     q: str | None = None, age: int | None = None,
                     joueurs: int | None = None,
                     dispo_seulement: bool = False,
                     sans_bgg: bool = False,
                     pas_sur_bgg: bool = False,
                     avec_tout_retires: bool = False,
                     id_emplacement: int | None = None) -> list[dict]:
    """
    Construit le catalogue AU NIVEAU TITRE, avec disponibilité et filtres.

    Pour chaque titre, on calcule en une requête : un exemplaire représentatif
    (le plus petit id, pour le lien vers la fiche), le nombre total
    d'exemplaires, et combien sont disponibles.

    Astuce SQL : le LEFT JOIN sur `prets` est restreint aux prêts NON CLOS
    (`date_retour IS NULL`). Pour un exemplaire disponible, aucune ligne de prêt
    ne se joint → `p.id_pret` est NULL → on le compte comme disponible via
    `SUM(CASE WHEN p.id_pret IS NULL THEN 1 ELSE 0 END)`.

    Filtres combinables (tous optionnels, ajoutés dynamiquement au WHERE) :
        categories: des CLÉS de catégorie (`categories_jeu.cle`), en ET : le
                    titre doit les porter toutes. Vide : pas de filtre. Une
                    clé inconnue ne trouve rien ; c'est à la route de
                    l'écarter (`categories_jeu.cles_du_filtre`) ou de refuser.
        q         : sous-chaîne dans le nom (LIKE, insensible à la casse ASCII).
        age       : jeux accessibles dès cet âge (`age_min <= age`).
        joueurs   : jeux jouables à ce nombre EXACT (`min <= joueurs <= max`).
        sans_bgg  : la liste des jeux À RELIER à BoardGameGeek — sans fiche
                    (`bgg_id IS NULL`) et non marqués « pas sur BGG »
                    (`bgg_absent = 0`, lot fiche-3). Administration
                    seulement : le catalogue public ne parle jamais de BGG.
        pas_sur_bgg : les jeux marqués « pas sur BGG », pour revenir sur
                    une marque posée par erreur.
    Les jeux dont l'information filtrée est absente (âge/joueurs NULL) sont
    naturellement exclus quand le filtre correspondant est actif (comparaison
    avec NULL = faux).

    `dispo_seulement` filtre sur un AGRÉGAT (`disponible`), pas une colonne de
    `titres` : il ne peut donc pas rejoindre les autres conditions dans le
    `WHERE` (évalué avant le `GROUP BY`) et va dans un `HAVING`, appliqué après
    agrégation.

    Args:
        conn: connexion SQLite ouverte.
        categories, q, age, joueurs: filtres optionnels (voir ci-dessus).
        dispo_seulement: si True, ne garde que les titres ayant au moins un
            exemplaire disponible.
        sans_bgg: si True, ne garde que les titres à relier à BoardGameGeek.
        pas_sur_bgg: si True, ne garde que les titres marqués « pas sur BGG ».

    `id_emplacement` (lot agenda-1, filtre « lieu » du catalogue) : seules
    comptent les boîtes rangées à cet emplacement LOCAL
    (`e.emplacement_local_id`), quel que soit le contexte de rangement actif
    — c'est l'emplacement local qui dit où vit la boîte hors événement
    (docs/conception-rangement.md §2). La condition est posée dans la
    JOINTURE, pas en `EXISTS` : `total`, `disponible` et `id_repr` se
    rapportent alors aux seules boîtes de cet emplacement (« 1 / 1 dispo » =
    une boîte ici, disponible ; le lien mène à une boîte d'ici), et un titre
    sans boîte ici disparaît de lui-même. Le service ne connaît pas les lieux
    de rendez-vous : la route traduit lieu → emplacement. La disponibilité
    se lit toujours dans `prets` ; « Joué ce soir » d'un rendez-vous n'y
    écrit pas et ne la change donc pas.

    Seules les boîtes AU PARC comptent (`condition_au_parc`) : un jeu dont
    toutes les boîtes sont retirées n'y figure plus. `avec_tout_retires=True`
    (la liste « Rechercher un jeu » de l'administration, et elle seule) le
    garde, avec `total` = 0 et `id_repr` = None, pour que sa fiche reste
    trouvable : les comptes, eux, ne portent toujours que sur le parc.

    Returns:
        Liste de dicts {reference_titre, nom, categorie, id_repr, total,
        disponible}, triée par nom (insensible à la casse).
    """
    au_parc = condition_au_parc("e")
    sql = f"""
        SELECT t.reference_titre, t.nom, t.categorie,
               MIN(CASE WHEN {au_parc} THEN e.id_exemplaire END) AS id_repr,
               SUM(CASE WHEN {au_parc} THEN 1 ELSE 0 END) AS total,
               SUM(CASE WHEN {au_parc} AND p.id_pret IS NULL THEN 1 ELSE 0 END)
                   AS disponible
        FROM titres t
        JOIN exemplaires e ON e.reference_titre = t.reference_titre
                          {"" if avec_tout_retires else "AND " + au_parc}
                          {"" if id_emplacement is None else "AND e.emplacement_local_id = ?"}
        LEFT JOIN prets p
               ON p.id_exemplaire = e.id_exemplaire AND p.date_retour IS NULL
    """
    # On accumule les conditions et leurs paramètres pour un WHERE paramétré
    # (jamais de concaténation de valeurs → pas d'injection SQL). Le
    # paramètre de la jointure vient en premier : il précède le WHERE.
    conditions: list[str] = []
    params: list = [] if id_emplacement is None else [id_emplacement]
    for cle_categorie in categories:
        conditions.append(CONDITION_PORTE_CATEGORIE)
        params.append(cle_categorie)
    if q:
        conditions.append("t.nom LIKE ? COLLATE NOCASE")
        params.append(f"%{q}%")
    if age is not None:
        conditions.append("t.age_min IS NOT NULL AND t.age_min <= ?")
        params.append(age)
    if joueurs is not None:
        conditions.append("t.nb_joueurs_min <= ? AND t.nb_joueurs_max >= ?")
        params.extend([joueurs, joueurs])
    if sans_bgg:
        conditions.append("t.bgg_id IS NULL AND t.bgg_absent = 0")
    if pas_sur_bgg:
        conditions.append("t.bgg_absent = 1")
    if conditions:
        sql += " WHERE " + " AND ".join(conditions)
    sql += " GROUP BY t.reference_titre, t.nom, t.categorie"
    if dispo_seulement:
        sql += (f" HAVING SUM(CASE WHEN {au_parc} AND p.id_pret IS NULL "
                "THEN 1 ELSE 0 END) > 0")
    sql += " ORDER BY t.nom COLLATE NOCASE"
    return [dict(r) for r in conn.execute(sql, params)]


# ===========================================================================
# STATISTIQUES (post-événement) — fondées sur l'historique complet des prêts
# ===========================================================================
# La définition de la durée moyenne, mot pour mot sur la page (infobulle de
# la case), dans le PDF et dans l'Excel (lot bilan-7b).
DEF_DUREE_MOYENNE = (
    "Durée moyenne : sur les prêts rendus au comptoir. Les retours non "
    "scannés et les jeux rendus à la clôture de fin d'événement n'y entrent "
    "pas : leur durée n'est pas celle d'une partie.")


def stats_globales(conn: sqlite3.Connection, debut: str | None = None,
                   fin: str | None = None,
                   instants_cloture=frozenset()) -> dict:
    """
    Indicateurs de synthèse, éventuellement restreints à une période.

    Args:
        conn: connexion SQLite ouverte.
        debut, fin: bornes UTC ISO optionnelles (fin exclusive) sur date_sortie.
        instants_cloture: les `date_retour` posées par une clôture de fin
            d'événement (`comptoir.instants_de_cloture`), écartées de la
            durée moyenne (lot bilan-7b) : un prêt fermé par la clôture n'a
            pas été rendu, sa « durée » court jusqu'au soir ou au lendemain.
            Il reste un vrai prêt : le total ne bouge pas. Vide par défaut
            (appel sans le comptoir) : la moyenne d'avant ce lot.

    Returns:
        dict avec total_prets, en_cours, titres_pretes, nb_titres,
        duree_moyenne, erreurs, oublis.
    """
    # Les sorties « tournoi » et les erreurs de prêt (retour immédiat, voir
    # `_marquer_erreur_si_immediat`) sont exclues de toutes les statistiques :
    # le filtre `motif IN MOTIFS_COMPTES` ci-dessous s'en charge partout. Les
    # prêts dont le retour n'a pas été scanné (`oubli`) y entrent : ce sont de
    # vrais prêts, seule leur durée est inconnue (voir `MOTIF_OUBLI`).
    f, params = _filtre_periode("date_sortie", debut, fin)
    total_prets = conn.execute(
        f"SELECT COUNT(*) FROM prets WHERE motif {_SQL_MOTIFS_COMPTES}{f}", params
    ).fetchone()[0]
    en_cours = conn.execute(
        f"SELECT COUNT(*) FROM prets WHERE date_retour IS NULL "
        f"AND motif {_SQL_MOTIFS_COMPTES}{f}",
        params,
    ).fetchone()[0]
    titres_pretes = conn.execute(
        f"""
        SELECT COUNT(DISTINCT e.reference_titre)
        FROM prets p JOIN exemplaires e ON e.id_exemplaire = p.id_exemplaire
        WHERE p.motif {_SQL_MOTIFS_COMPTES}{f}
        """,
        params,
    ).fetchone()[0]
    # Jeux du catalogue de la période : un jeu dont TOUTES les boîtes ont été
    # retirées avant son début n'en est plus (`condition_au_parc_pendant`). Un
    # titre sans aucune boîte reste compté, comme avant ce lot : une base
    # d'avant donne le même chiffre.
    au_parc, params_parc = condition_au_parc_pendant(debut, fin, "e")
    nb_titres = conn.execute(
        f"""
        SELECT COUNT(*) FROM titres t
        WHERE NOT EXISTS (SELECT 1 FROM exemplaires e
                          WHERE e.reference_titre = t.reference_titre)
           OR EXISTS (SELECT 1 FROM exemplaires e
                      WHERE e.reference_titre = t.reference_titre AND {au_parc})
        """,
        params_parc,
    ).fetchone()[0]
    # Erreurs de prêt : comptées à part, jamais mêlées aux chiffres ci-dessus.
    erreurs = conn.execute(
        f"SELECT COUNT(*) FROM prets WHERE motif = 'erreur'{f}", params
    ).fetchone()[0]
    # Retours non scannés : comptés dans les prêts ci-dessus, mais affichés à
    # part pour dire pourquoi la durée moyenne les ignore.
    oublis = conn.execute(
        f"SELECT COUNT(*) FROM prets WHERE motif = '{MOTIF_OUBLI}'{f}", params
    ).fetchone()[0]
    # Durée moyenne, sur les prêts TERMINÉS uniquement (hors tournoi, période
    # incluse). `motif = 'pret'` et non `MOTIFS_COMPTES` : la durée d'un
    # `oubli` court jusqu'à la découverte de l'oubli, elle fausserait tout.
    # Les fermetures par la clôture en sont écartées (lot bilan-7b), comme
    # des médianes de « Ce qui plaît » : même reconnaissance, celle du
    # comptoir. Sur l'extraction 2026, elles portaient la moyenne de
    # l'édition de 51 à 55 min.
    clotures = sorted(instants_cloture)
    sans_cloture = (f" AND date_retour NOT IN ({', '.join('?' * len(clotures))})"
                    if clotures else "")
    moyenne = conn.execute(
        f"""
        SELECT AVG((julianday(date_retour) - julianday(date_sortie)) * 86400)
        FROM prets
        WHERE motif = 'pret' AND date_retour IS NOT NULL{f}{sans_cloture}
        """,
        [*params, *clotures],
    ).fetchone()[0]
    return {
        "total_prets": total_prets,
        "en_cours": en_cours,
        "titres_pretes": titres_pretes,
        "nb_titres": nb_titres,
        "duree_moyenne": format_duree(moyenne) if moyenne is not None else "—",
        "erreurs": erreurs,
        "oublis": oublis,
    }


def palmares(conn: sqlite3.Connection, sens: str = "desc",
             metrique: str = "total", limite: int = 15,
             debut: str | None = None, fin: str | None = None) -> list[dict]:
    """
    Palmarès des titres, agrégé sur tous leurs exemplaires.

    « Catalogue d'abord » : on part de TOUS les titres (JOIN sur exemplaires) et
    on rattache les prêts par LEFT JOIN. Ainsi un titre jamais prêté apparaît
    avec `nb_prets = 0`. Le sens « asc » (moins prêtés) n'a plus d'appelant
    dans les statistiques : la page l'a quitté au lot bilan-5, le PDF au lot
    bilan-7b, et les jamais sortis le remplacent (`app/achats.py`).
    `collecter_stats` écarte d'ailleurs les zéros du palmarès des plus prêtés.

    IMPORTANT : le filtre de période est placé dans la condition du LEFT JOIN
    (et non dans un WHERE), pour conserver les titres à zéro prêt sur la période.

    Args:
        conn: connexion SQLite ouverte.
        sens: "desc" (plus prêtés) ou "asc" (moins prêtés).
        metrique: "total" (nombre brut) ou "exemplaire" (rapporté au nombre
            d'exemplaires).
        limite: nombre de lignes renvoyées.
        debut, fin: bornes UTC ISO optionnelles (fin exclusive) sur date_sortie.

    Returns:
        Liste de dicts {reference_titre, nom, nb_exemplaires, nb_prets,
        par_exemplaire}.

    Sécurité : `metrique`/`sens` sont normalisés en amont (route) à des valeurs
    connues ; seuls les paramètres liés (bornes, limite) viennent de l'extérieur.
    """
    cle = ("CAST(COUNT(p.id_pret) AS REAL) / COUNT(DISTINCT e.id_exemplaire)"
           if metrique == "exemplaire" else "COUNT(p.id_pret)")
    direction = "ASC" if sens == "asc" else "DESC"
    f, params = _filtre_periode("p.date_sortie", debut, fin)
    # Les boîtes au parc PENDANT la période : une boîte retirée avant son
    # début ne compte ni dans le nombre de boîtes ni dans « par boîte ».
    au_parc, params_parc = condition_au_parc_pendant(debut, fin, "e")
    rows = conn.execute(
        f"""
        SELECT t.reference_titre, t.nom,
               COUNT(DISTINCT e.id_exemplaire) AS nb_exemplaires,
               COUNT(p.id_pret) AS nb_prets,
               CAST(COUNT(p.id_pret) AS REAL) / COUNT(DISTINCT e.id_exemplaire)
                   AS par_exemplaire
        FROM titres t
        JOIN exemplaires e ON e.reference_titre = t.reference_titre
                          AND {au_parc}
        LEFT JOIN prets p ON p.id_exemplaire = e.id_exemplaire
                          AND p.motif {_SQL_MOTIFS_COMPTES}{f}
        GROUP BY t.reference_titre, t.nom
        ORDER BY {cle} {direction}, t.nom COLLATE NOCASE
        LIMIT ?
        """,
        params_parc + params + [limite],
    ).fetchall()
    return [dict(r) for r in rows]


# Libellés de la liste détaillée pour un prêt `oubli` — écran ET exports.
RETOUR_NON_SCANNE = "non scanné"
DUREE_INCONNUE = "inconnue"


def lister_prets_periode(conn: sqlite3.Connection, debut: str | None = None,
                         fin: str | None = None, limite: int | None = None) -> list[dict]:
    """
    Liste détaillée des prêts (un par ligne), éventuellement restreinte à une
    période, triée par date de sortie décroissante.

    Args:
        conn: connexion SQLite ouverte.
        debut, fin: bornes UTC ISO optionnelles (fin exclusive) sur date_sortie.
        limite: nombre maximal de lignes (None = toutes — utile pour l'export).

    Un prêt dont le retour n'a pas été scanné (`MOTIF_OUBLI`) figure dans la
    liste — c'est un vrai prêt —, mais sa date de retour est celle où l'oubli
    a été découvert : elle est remplacée par « non scanné », et sa durée par
    « inconnue ». Les exports lisent ces mêmes champs.

    Returns:
        Liste de dicts {date_sortie, date_retour, numero_pochette,
        id_exemplaire, nom, motif, sortie_locale, retour_local, duree_txt,
        sortie_brute, retour_brut}. Les champs *_local(e) sont écrits en
        heure locale pour l'affichage et le PDF (« 15/12/2026 19h17 ») ; les
        champs *_tableur, pour les cellules de l'export `.xlsx` (« HH:MM »).
    """
    f, params = _filtre_periode("p.date_sortie", debut, fin)
    sql = (
        f"""
        SELECT p.date_sortie, p.date_retour, p.numero_pochette, p.motif,
               e.id_exemplaire, t.nom
        FROM prets p
        JOIN exemplaires e ON e.id_exemplaire = p.id_exemplaire
        JOIN titres t ON t.reference_titre = e.reference_titre
        WHERE p.motif {_SQL_MOTIFS_COMPTES}{f}
        ORDER BY p.date_sortie DESC
        """
    )
    if limite is not None:
        sql += " LIMIT ?"
        params = params + [limite]
    out = []
    for r in conn.execute(sql, params):
        d = dict(r)
        d["sortie_locale"] = format_local(d["date_sortie"])
        d["sortie_brute"] = format_local_brut(d["date_sortie"])
        if d["motif"] == MOTIF_OUBLI:
            d["retour_local"] = d["retour_brut"] = RETOUR_NON_SCANNE
            d["duree_txt"] = DUREE_INCONNUE
            out.append(d)
            continue
        d["retour_local"] = format_local(d["date_retour"]) if d["date_retour"] else ""
        d["retour_brut"] = format_local_brut(d["date_retour"])
        try:
            secs = _duree_secondes(d["date_sortie"], d["date_retour"])
        except (ValueError, TypeError):
            # Date illisible, ou sans fuseau : la ligne reste listée, sa durée
            # devient inconnue — la page ne tombe jamais (lot bilan-4, qui l'a
            # trouvée en 500 ; même règle que `lister_prets_en_cours`).
            d["duree_txt"] = DUREE_INCONNUE
            out.append(d)
            continue
        # Prêt clos : durée fixe ; prêt en cours : « depuis X ».
        d["duree_txt"] = (format_duree(secs) if d["date_retour"]
                          else "depuis " + format_duree(secs))
        out.append(d)
    return out


def lister_prets_en_cours(conn: sqlite3.Connection,
                          instant: datetime | None = None) -> dict:
    """
    Jeux actuellement sortis (prêt non clos), séparés par motif, les PLUS
    ANCIENNES sorties en tête.

    Sert la page bénévole « Jeux sortis » (`/sortis`, lot bilan-1) : elle
    INCLUT les sorties sans pochette (tournoi, démo : le comptoir doit les
    voir), chacune dans un bloc distinct des prêts au public. L'ordre est celui du comptoir : la boîte
    dehors depuis le plus longtemps est celle qu'on cherche d'abord. Le tri
    est fait ici, dans la requête, et pas à l'appel : la page est l'unique
    consommateur qui regarde l'ordre, et un seul domicile évite qu'un second
    appelant hérite d'un ordre différent sans le savoir.

    Une date de sortie illisible ne fait jamais tomber la page (même règle
    que le comptoir heure par heure) : la ligne reste listée, sa durée devient
    inconnue et elle ne porte pas le repère de longue sortie.

    Args:
        conn: connexion SQLite ouverte.
        instant: « maintenant » en UTC, pour les tests ; l'heure courante
            par défaut.

    Returns:
        dict {"pret": [...], "tournoi": [...], "demo": [...]} — une clé par
        sortie sans pochette (`SORTIES_SANS_POCHETTE`) ; chaque élément est un dict
        {id_exemplaire, nom, numero_pochette, motif, date_sortie,
        sortie_locale, sortie_txt, duree_txt, longue}. `sortie_txt` se lit
        après « sortie » : « à 14h05 » si la sortie date du jour (heure
        locale), « le 15/11 à 14h05 » sinon ; `longue` vaut True pour un prêt au public dehors
        depuis `SEUIL_LONGUE_SORTIE_S` ou plus, jamais pour une sortie sans
        pochette (tournoi, démo).
    """
    instant = instant or datetime.now(timezone.utc)
    aujourd_hui = instant.astimezone(FUSEAU_LOCAL).date()
    rows = conn.execute(
        """
        SELECT p.date_sortie, p.numero_pochette, p.motif, e.id_exemplaire, t.nom
        FROM prets p
        JOIN exemplaires e ON e.id_exemplaire = p.id_exemplaire
        JOIN titres t ON t.reference_titre = e.reference_titre
        WHERE p.date_retour IS NULL
        ORDER BY p.date_sortie ASC, e.id_exemplaire ASC
        """
    ).fetchall()
    # Un groupe par sortie sans pochette, même vide : la page affiche
    # chacune de ses sections (« Aucun. »), dans l'ordre de la règle.
    groupes: dict = {"pret": [], **{m: [] for m in SORTIES_SANS_POCHETTE}}
    for r in rows:
        d = dict(r)
        d["sortie_locale"] = format_local(d["date_sortie"])
        try:
            sortie = datetime.fromisoformat(d["date_sortie"])
            secondes = (instant - sortie).total_seconds()
            local = sortie.astimezone(FUSEAU_LOCAL)
        except (ValueError, TypeError):
            # Illisible, ou sans fuseau (soustraction impossible) : on garde
            # la ligne, sans durée ni repère.
            d["sortie_txt"] = "à une heure inconnue"
            d["duree_txt"] = "durée " + DUREE_INCONNUE
            d["longue"] = False
        else:
            d["sortie_txt"] = (f"à {format_heure(local)}" if local.date() == aujourd_hui
                               else f"le {local:%d/%m} à {format_heure(local)}")
            d["duree_txt"] = "depuis " + format_duree(max(secondes, 0))
            d["longue"] = d["motif"] == "pret" and secondes >= SEUIL_LONGUE_SORTIE_S
        groupes.setdefault(d["motif"], []).append(d)
    return groupes


def filtrer_sortis(en_cours: dict, recherche: str | None) -> dict:
    """
    Restreint la page « Jeux sortis » (`lister_prets_en_cours`)
    aux lignes dont le NOM du jeu ou le CODE de la boîte contient la
    recherche — ni la casse ni les accents ne comptent (« ecl » trouve
    « Éclipse »). Recherche vide : tout, inchangé. Filtrage en Python et pas
    en SQL : la liste est celle des boîtes dehors à l'instant, quelques
    centaines au plus, et `LIKE` de SQLite ne plie pas les accents.

    Le pliage est celui des catégories (`categories_jeu.cle`), réutilisé
    plutôt que réécrit : même besoin, « comparer comme un humain lit ».
    """
    from app.categories_jeu import cle

    aiguille = cle(recherche)
    if not aiguille:
        return en_cours
    return {motif: [d for d in lignes
                    if aiguille in cle(d["nom"]) or aiguille in cle(d["id_exemplaire"])]
            for motif, lignes in en_cours.items()}


# Le palmarès des plus prêtés (lot bilan-5) : jusqu'à LIMITE_PALMARES jeux,
# dont LIMITE_PALMARES_VISIBLE montrés d'emblée sur la page, la suite dans un
# volet replié. Un seul appel au service, à la limite haute.
LIMITE_PALMARES = 50
LIMITE_PALMARES_VISIBLE = 10


def classer(jeux: list[dict], metrique: str) -> list[dict]:
    """
    Ajoute à chaque jeu du palmarès son `rang`, ex aequo compris : deux jeux
    à égalité sur la métrique affichée portent le même rang, le suivant prend
    le rang de sa place (1, 2, 2, 4). L'ordre reste celui du service (la
    métrique, puis le nom du jeu) : à égalité, l'ordre alphabétique ne dit
    rien du classement. `ex_aequo` vaut True pour chaque jeu qui partage son
    rang.
    """
    cle = (lambda j: round(j["par_exemplaire"], 9)) if metrique == "exemplaire" \
        else (lambda j: j["nb_prets"])
    precedent, rang = None, 0
    for place, jeu in enumerate(jeux, start=1):
        valeur = cle(jeu)
        if valeur != precedent:
            rang, precedent = place, valeur
        jeu["rang"] = rang
    comptes = Counter(j["rang"] for j in jeux)
    for jeu in jeux:
        jeu["ex_aequo"] = comptes[jeu["rang"]] > 1
    return jeux


def collecter_stats(conn: sqlite3.Connection, metrique: str = "total",
                    debut: str | None = None, fin: str | None = None,
                    limite_palmares: int = LIMITE_PALMARES,
                    limite_prets: int | None = None) -> dict:
    """
    Rassemble toutes les données de la page statistiques en une fois.

    Mutualisé entre l'affichage (/stats) et les exports (Excel/PDF) pour garantir
    qu'ils montrent exactement les mêmes chiffres, avec le même filtre de période.

    Args:
        conn: connexion SQLite ouverte.
        metrique: "total" ou "exemplaire" (pour les palmarès).
        debut, fin: bornes UTC ISO optionnelles (fin exclusive).
        limite_palmares: taille du palmarès des plus prêtés.
        limite_prets: limite de la liste détaillée (None = toutes, pour l'export).

    Returns:
        dict {globales, plus, comptoir, achats, gouts, prets, metrique}.
        `comptoir` est le comptoir heure par heure (lot bilan-4,
        `app/comptoir.py`), `achats` la section « Pour les achats » (lot
        bilan-5, `app/achats.py`), calculée sur les heures d'ouverture du
        comptoir, `gouts` la section « Ce qui plaît » (lot bilan-6,
        `app/gouts.py`). `plus` porte le `rang` de chaque jeu (`classer`). Le
        palmarès des moins prêtés a quitté la page (lot bilan-5) puis le PDF
        (lot bilan-7b) : les jamais sortis le remplacent (`achats`).
        La durée moyenne de `globales` écarte les fermetures par la clôture
        que le comptoir reconnaît (lot bilan-7b).
    """
    # Différés : app.comptoir, app.achats et app.gouts importent ce module.
    from app import achats, comptoir, gouts

    donnees_comptoir = comptoir.heure_par_heure(conn, debut, fin)
    return {
        "globales": stats_globales(conn, debut, fin,
                                   donnees_comptoir["instants_cloture"]),
        # Un jeu sans aucun prêt n'est pas « plus prêté » : il est parmi les
        # jamais sortis (`achats`). Sur une petite période, le bas des 50
        # n'aurait sinon été fait que de zéros.
        "plus": classer([j for j in palmares(conn, "desc", metrique,
                                             limite_palmares, debut, fin)
                         if j["nb_prets"] > 0], metrique),
        "comptoir": donnees_comptoir,
        "achats": achats.pour_les_achats(conn, debut, fin, donnees_comptoir),
        "gouts": gouts.ce_qui_plait(conn, debut, fin,
                                    donnees_comptoir["instants_cloture"]),
        "prets": lister_prets_periode(conn, debut, fin, limite_prets),
        "metrique": metrique,
    }


def compter_exemplaires_disponibles(conn: sqlite3.Connection) -> tuple[int, int]:
    """
    Disponibilité globale du fonds (utilisée par la page d'accueil).

    Returns:
        Un tuple (total_exemplaires, exemplaires_disponibles), où « disponible »
        signifie : aucun prêt en cours (date_retour IS NULL), tous motifs
        confondus (prêt public ou sortie tournoi).
    """
    # Le parc d'aujourd'hui : une boîte retirée n'est ni au total ni dispo.
    total = conn.execute(
        f"SELECT COUNT(*) FROM exemplaires e WHERE {condition_au_parc('e')}"
    ).fetchone()[0]
    sortis = conn.execute(
        """
        SELECT COUNT(*) FROM exemplaires e
        WHERE EXISTS (SELECT 1 FROM prets p
                      WHERE p.id_exemplaire = e.id_exemplaire
                        AND p.date_retour IS NULL)
        """
    ).fetchone()[0]
    return total, total - sortis


def derniers_mouvements(conn: sqlite3.Connection, limite: int = 10) -> list[dict]:
    """
    Flux des derniers mouvements (prêts ET retours), du plus récent au plus ancien.

    Pour le tableau de bord temps réel `/live` : on fusionne les sorties
    (`date_sortie`) et les retours (`date_retour` non NULL) en un seul flux trié
    par instant décroissant. Chaque retour et chaque sortie est un événement
    distinct, même s'ils proviennent du même prêt. À instant égal (même seconde),
    un retour est affiché avant un prêt (tri secondaire sur `type`).

    Args:
        conn: connexion SQLite ouverte.
        limite: nombre maximal d'événements renvoyés.

    Le numéro de pochette n'est JAMAIS exposé ici : ce flux alimente l'écran
    public `/live`, et le numéro de pochette est rattaché à une pièce d'identité
    (donnée à protéger). Seuls le type d'événement, le titre, l'instant et la
    boîte sortent.

    `id_exemplaire` sert au poste de comptoir (`/scanner`, série grand écran,
    lot 5), qui renvoie chaque ligne vers l'écran de prêt de la boîte. `/live`
    ne le publie pas : `routes/live.py` choisit ses champs un à un.

    Returns:
        Liste de dicts {type ('pret'|'retour'), nom, motif, instant (UTC ISO),
        id_exemplaire, heure_locale (« 19h17 »)}, triée par instant décroissant.
    """
    rows = conn.execute(
        """
        SELECT type, instant, motif, nom, id_exemplaire FROM (
            SELECT 'pret' AS type, p.date_sortie AS instant, p.motif, t.nom,
                   e.id_exemplaire
            FROM prets p
            JOIN exemplaires e ON e.id_exemplaire = p.id_exemplaire
            JOIN titres t ON t.reference_titre = e.reference_titre
            UNION ALL
            SELECT 'retour' AS type, p.date_retour AS instant, p.motif, t.nom,
                   e.id_exemplaire
            FROM prets p
            JOIN exemplaires e ON e.id_exemplaire = p.id_exemplaire
            JOIN titres t ON t.reference_titre = e.reference_titre
            WHERE p.date_retour IS NOT NULL
        )
        ORDER BY instant DESC, type DESC
        LIMIT ?
        """,
        (limite,),
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["heure_locale"] = heure_locale(d["instant"])
        out.append(d)
    return out


def _date_fr(iso: str | None) -> str:
    """Formate une date ISO 'AAAA-MM-JJ' en 'JJ/MM/AAAA' (ou '' si vide/invalide)."""
    try:
        a, m, j = iso.split("-")
        return f"{j}/{m}/{a}"
    except (ValueError, AttributeError):
        return iso or ""


# En-têtes de l'export catalogue — choisis pour être RÉ-IMPORTABLES (mêmes
# intitulés que ceux reconnus par scripts/import_csv.COLONNES).
# Les deux colonnes de rangement (§4.b) sont PAR EXEMPLAIRE : on exporte un
# libellé LISIBLE (le nom de l'emplacement local, pas son id).
# « Lettres classement » (app/classement.py), ajoutée en fin pour ne décaler
# aucune colonne d'un tableur existant : les trois lettres d'un titre, remplie
# seulement quand elles sont imprimables — l'export dit ce que l'étiquette dit.
# « Fiche BoardGameGeek » (app/bgg.py), même règle : en fin, le numéro seul,
# ou la valeur réservée « pas sur BGG » (`bgg.PAS_SUR_BGG`, lot fiche-3) pour un
# jeu marqué — l'import la relit, la marque survit à l'aller-retour.
# Une colonne nouvelle s'ajoute TOUJOURS en fin de liste.
EN_TETES_CATALOGUE = [
    "Code jeu", "Nom jeu", "Type", "Type jeu", "Nb joueurs", "Age joueurs",
    "Temps jeu", "Marque", "Auteur", "Année édition", "Date achat", "Descriptif",
    "Emplacement événement", "Emplacement local", "Lettres classement",
    "Fiche BoardGameGeek",
]


def lignes_export_catalogue(conn: sqlite3.Connection, *,
                            avec_retirees: bool = False) -> tuple[list[str], list[dict]]:
    """
    Prépare l'export du catalogue (une ligne par exemplaire), au format
    ré-importable par `scripts/import_csv.py`.

    Les valeurs normalisées en base sont re-sérialisées dans un format que les
    parseurs de l'import savent relire : joueurs « 2 - 4 », âge « 10 », durée
    « 30 », date d'achat « JJ/MM/AAAA ».

    Les boîtes RETIRÉES n'y sont pas (arbitrage du lot comptoir-6) : l'export
    est le parc d'aujourd'hui, celui que le bureau recopie dans son tableur.
    Ré-importé, il ne fait donc rien dire à l'import sur elles, alors qu'un
    vieux tableur qui les porte encore le dit (`scripts/import_csv.py`).
    Les boîtes ÉPHÉMÈRES (lot comptoir-8a) n'y sont pas non plus, ni donc le
    titre qui n'a qu'elles : le tableur du bureau est le parc PERMANENT, et
    l'import met de côté toute ligne au code éphémère.
    `avec_retirees=True` : toutes les boîtes, éphémères comprises, pour qui a
    besoin de décrire une boîte hors du parc permanent (les jamais sortis
    d'une période passée, `app/achats.py`).

    Returns:
        (en-têtes, lignes) où chaque ligne est un dict clé=en-tête.
    """
    def joueurs(a, b):
        if a and b and b != a:
            return f"{a} - {b}"
        return str(a) if a else ""

    rows = conn.execute(
        f"""
        SELECT e.id_exemplaire, e.emplacement_evenement,
               er.nom AS emplacement_local_nom,
               t.nom, t.type_jeu, t.categorie,
               t.nb_joueurs_min, t.nb_joueurs_max, t.duree_min, t.age_min,
               t.editeur, t.auteur, t.annee_edition, t.descriptif, t.date_achat,
               t.lettre_public, t.lettre_jeu, t.lettre_materiel, t.bgg_id,
               t.bgg_absent
        FROM exemplaires e
        JOIN titres t ON t.reference_titre = e.reference_titre
        LEFT JOIN emplacements_rangement er ON er.id_emplacement = e.emplacement_local_id
        WHERE {"1 = 1" if avec_retirees
               else condition_au_parc("e") + " AND " + condition_non_ephemere("e")}
        ORDER BY t.nom COLLATE NOCASE, e.id_exemplaire
        """
    ).fetchall()
    lignes = []
    for r in rows:
        lignes.append({
            "Code jeu": r["id_exemplaire"],
            "Nom jeu": r["nom"],
            "Type": r["type_jeu"] or "",
            "Type jeu": r["categorie"] or "",
            "Nb joueurs": joueurs(r["nb_joueurs_min"], r["nb_joueurs_max"]),
            "Age joueurs": str(r["age_min"]) if r["age_min"] is not None else "",
            "Temps jeu": str(r["duree_min"]) if r["duree_min"] is not None else "",
            "Marque": r["editeur"] or "",
            "Auteur": r["auteur"] or "",
            "Année édition": str(r["annee_edition"]) if r["annee_edition"] is not None else "",
            "Date achat": _date_fr(r["date_achat"]),
            "Descriptif": r["descriptif"] or "",
            "Emplacement événement": r["emplacement_evenement"] or "",
            "Emplacement local": r["emplacement_local_nom"] or "",
            "Lettres classement": classement.lettres_imprimables(dict(r)),
            "Fiche BoardGameGeek": (str(r["bgg_id"]) if r["bgg_id"] is not None
                                    else bgg.PAS_SUR_BGG if r["bgg_absent"] else ""),
        })
    return EN_TETES_CATALOGUE, lignes


def derniers_achats(conn: sqlite3.Connection, n: int = 10) -> list[dict]:
    """
    Les `n` jeux les plus récemment achetés (d'après `titres.date_achat`).

    Au niveau titre : un jeu = une ligne, date = la plus récente de ses
    exemplaires (calculée à l'import). Les titres sans date d'achat sont ignorés.

    Returns:
        Liste de dicts {reference_titre, nom, date_achat, date_achat_txt,
        id_repr} triée du plus récent au plus ancien.
    """
    rows = conn.execute(
        f"""
        SELECT t.reference_titre, t.nom, t.date_achat,
               MIN(e.id_exemplaire) AS id_repr
        FROM titres t
        JOIN exemplaires e ON e.reference_titre = t.reference_titre
                          AND {condition_au_parc("e")}
        WHERE t.date_achat IS NOT NULL AND t.date_achat <> ''
        GROUP BY t.reference_titre, t.nom, t.date_achat
        ORDER BY t.date_achat DESC, t.nom COLLATE NOCASE
        LIMIT ?
        """,
        (n,),
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["date_achat_txt"] = _date_fr(d["date_achat"])
        out.append(d)
    return out


def exemplaires_du_titre(conn: sqlite3.Connection, reference_titre: str) -> list[dict]:
    """
    Chaque boîte d'un titre et son état, pour la fiche vue par un BÉNÉVOLE
    (retour terrain, 1.34 : « depuis combien de temps chaque exemplaire est
    sorti »). La route ne l'appelle que derrière le jeton.

    Jamais le numéro de pochette : la fiche est la page publique ouverte par
    le QR, un écran qu'on montre volontiers au visiteur.

    Returns:
        Liste triée par code de boîte, de dicts {id_exemplaire, motif,
        heure_sortie, duree_txt} ; `motif` vaut None pour une boîte
        disponible (les deux autres clés sont alors vides), sinon le motif du
        prêt en cours (« pret », « tournoi », « demo »).
    """
    rows = conn.execute(
        f"""
        SELECT e.id_exemplaire, p.motif, p.date_sortie
        FROM exemplaires e
        LEFT JOIN prets p ON p.id_exemplaire = e.id_exemplaire
                         AND p.date_retour IS NULL
        WHERE e.reference_titre = ? AND {condition_au_parc("e")}
        ORDER BY e.id_exemplaire
        """,
        (reference_titre,),
    ).fetchall()
    resultat = []
    for r in rows:
        d = {"id_exemplaire": r["id_exemplaire"], "motif": r["motif"],
             "heure_sortie": "", "duree_txt": ""}
        if r["date_sortie"]:
            d["heure_sortie"] = heure_locale(r["date_sortie"])
            d["duree_txt"] = format_duree(_duree_secondes(r["date_sortie"], None))
        resultat.append(d)
    return resultat


def dispo_par_titre(conn: sqlite3.Connection, reference_titre: str) -> tuple[int, int]:
    """
    Disponibilité d'un titre donné (utilisé par la fiche d'un exemplaire).

    Args:
        conn: connexion SQLite ouverte.
        reference_titre: clé du titre.

    Returns:
        Un tuple (total_exemplaires, exemplaires_disponibles).
    """
    # Les boîtes au parc : une boîte retirée n'est ni au total ni disponible.
    total = conn.execute(
        f"SELECT COUNT(*) FROM exemplaires e "
        f"WHERE e.reference_titre = ? AND {condition_au_parc('e')}",
        (reference_titre,),
    ).fetchone()[0]
    # « sortis » = exemplaires ayant AU MOINS un prêt non clos.
    sortis = conn.execute(
        """
        SELECT COUNT(*) FROM exemplaires e
        WHERE e.reference_titre = ?
          AND EXISTS (SELECT 1 FROM prets p
                      WHERE p.id_exemplaire = e.id_exemplaire
                        AND p.date_retour IS NULL)
        """,
        (reference_titre,),
    ).fetchone()[0]
    return total, total - sortis


# ===========================================================================
# TRANSACTIONS — rendre « lire puis écrire » indivisible
# ===========================================================================
@contextlib.contextmanager
def transaction(conn: sqlite3.Connection):
    """
    Ouvre une transaction en ÉCRITURE, et la committe à la sortie du bloc.

    POURQUOI (test de charge du 30 juillet 2026, docs/protocole-stress-test.md §2)
    -----------------------------------------------------------------------------
    Toutes les écritures de ce module procèdent en deux temps : on lit un état
    (« quel est le plus petit numéro libre ? », « cette boîte est-elle sortie ? »)
    puis on agit dessus. Or, en mode « legacy » du module `sqlite3`, un SELECT
    n'ouvre AUCUNE transaction : le verrou d'écriture n'est pris qu'au premier
    UPDATE/INSERT. Entre la lecture et l'écriture, n'importe quelle autre
    requête peut donc lire le même état. Huit prêts simultanés sont ainsi
    repartis avec la pochette n°12 — soit huit pièces d'identité pour un seul
    casier, sans le moindre message d'erreur.

    `BEGIN IMMEDIATE` prend le verrou d'écriture DÈS L'OUVERTURE, donc AVANT la
    lecture : les écritures concurrentes attendent leur tour au lieu de lire un
    état périmé. En WAL, les LECTURES (catalogue, fiches, écran de salle) ne
    sont pas gênées : elles continuent de voir l'état d'avant le commit.

    RÉENTRANCE — le point délicat
    ------------------------------
    `repreter()` écrit (clôture de l'ancien prêt) PUIS appelle `preter()`. Un
    `BEGIN IMMEDIATE` posé naïvement dans `preter()` lèverait alors « cannot
    start a transaction within a transaction ». D'où le test `in_transaction` :
    si une transaction est déjà ouverte, on s'y greffe sans rien ouvrir ni
    committer — c'est le bloc extérieur qui décide.

    Se greffer n'est jamais un pari : en mode legacy, une transaction ne
    s'ouvre implicitement QUE sur une écriture (un SELECT seul laisse
    `in_transaction` à False). Donc `in_transaction == True` implique qu'une
    écriture a déjà eu lieu, donc que le verrou d'écriture est DÉJÀ tenu.

    Ce mécanisme est volontairement préféré à `conn.isolation_level = None` :
    en mode autocommit, tous les `conn.commit()` de ce module deviendraient des
    non-opérations et le contrat « ne committe pas, c'est l'appelant qui
    committe » de `plus_petit_numero_libre`/`liberer_numero`/`_effacer_pochette`
    tomberait silencieusement.

    Raises:
        sqlite3.OperationalError: « database is locked » si le verrou n'est pas
            obtenu dans le délai de `db.get_connection()`. Les routes de prêt
            rattrapent ce cas et affichent un message de reprise en un tap
            (jamais d'erreur brute — règle « ne jamais bloquer »).
    """
    if conn.in_transaction:
        # Une écriture a déjà eu lieu sur cette connexion : le verrou est tenu,
        # et c'est l'appelant extérieur qui committera.
        yield
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except Exception:
        conn.rollback()
        raise
    else:
        conn.commit()


# ===========================================================================
# POCHETTES — attribution / libération des numéros
# ===========================================================================
def plus_petit_numero_libre(conn: sqlite3.Connection) -> int:
    """
    Attribue le PLUS PETIT numéro de pochette libre, et le marque occupé.

    Deux cas :
    1. Il existe une pochette libérée (occupe = 0) → on réutilise la plus petite
       (recyclage), pour garder des numéros bas et tassés.
    2. Aucune libre → on en crée une nouvelle (max + 1, ou 1 si table vide).
       AUCUN PLAFOND : on ne refuse jamais un prêt (spec §6).

    Effet de bord : modifie la table `pochettes` (mais ne committe pas ; c'est
    `preter()` qui committe l'ensemble de l'opération).

    ⚠️ À N'APPELER QUE SOUS `transaction(conn)`. La lecture du plus petit numéro
    libre et sa réservation doivent former un bloc indivisible : sans le verrou
    d'écriture pris au préalable, deux appels concurrents lisent le même numéro
    et le renvoient tous les deux (cas n°1 du § 2 du protocole de test de
    charge). La branche « aucune libre » ci-dessous est plus brutale encore :
    deux INSERT du même `MAX + 1` violent la clé primaire, donc une erreur 500.

    Returns:
        Le numéro de pochette attribué (entier ≥ 1).
    """
    # Les numéros ÉCARTÉS (voir changer_pochette) ne sont plus proposés
    # jusqu'à la clôture ; s'ils étaient les seuls libres, on crée MAX + 1.
    libre = conn.execute(
        "SELECT MIN(numero_pochette) FROM pochettes WHERE occupe = 0 AND ecartee = 0"
    ).fetchone()[0]
    if libre is not None:
        conn.execute(
            "UPDATE pochettes SET occupe = 1 WHERE numero_pochette = ?", (libre,)
        )
        return libre
    nouveau = conn.execute(
        "SELECT COALESCE(MAX(numero_pochette), 0) + 1 FROM pochettes"
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO pochettes (numero_pochette, occupe) VALUES (?, 1)", (nouveau,)
    )
    return nouveau


def liberer_numero(conn: sqlite3.Connection, numero_pochette: int) -> None:
    """Marque une pochette comme libre (occupe = 0) ; ne committe pas."""
    conn.execute(
        "UPDATE pochettes SET occupe = 0 WHERE numero_pochette = ?", (numero_pochette,)
    )


# ===========================================================================
# OPÉRATIONS DE PRÊT / RETOUR
# ===========================================================================
def preter(conn: sqlite3.Connection, id_exemplaire: str) -> int:
    """
    Ouvre un prêt sur un exemplaire DISPONIBLE.

    Attribue le plus petit numéro de pochette libre, enregistre la sortie
    (date_sortie = maintenant, date_retour = NULL) et committe.

    Attribution et écriture se font sous `transaction(conn)` : c'est ce qui
    empêche deux prêts simultanés de repartir avec la même pochette. Appelée
    depuis un bloc déjà ouvert (cas de `repreter`), elle s'y greffe et laisse
    l'appelant committer.

    Cette fonction ne CONTRÔLE PAS que l'exemplaire est disponible. Elle ne
    refuse qu'une chose : une boîte RETIRÉE du parc (`BoiteRetiree`, rien
    d'écrit). Pour un contrôle atomique du type
    « déjà sortie ? », voir `preter_si_disponible`, que les routes utilisent.

    Args:
        conn: connexion SQLite ouverte.
        id_exemplaire: identifiant de la boîte à prêter.

    Returns:
        Le numéro de pochette attribué (à afficher au bénévole).
    """
    with transaction(conn):
        # Une boîte retirée ne se prête plus (lot comptoir-6) : le refus vit
        # ICI, pas seulement à l'écran — tout chemin de prêt passe par là.
        _refuser_si_retiree(conn, id_exemplaire)
        numero = plus_petit_numero_libre(conn)
        conn.execute(
            """
            INSERT INTO prets (id_exemplaire, numero_pochette, date_sortie, motif)
            VALUES (?, ?, ?, 'pret')
            """,
            (id_exemplaire, numero, maintenant()),
        )
    return numero


def preter_si_disponible(conn: sqlite3.Connection, id_exemplaire: str) -> dict:
    """
    Prête un exemplaire APRÈS avoir vérifié, de façon atomique, qu'il est bien
    disponible. C'est la porte d'entrée des routes.

    POURQUOI CETTE FONCTION EXISTE
    ------------------------------
    La route faisait « `pret_en_cours()` puis `preter()` » : deux appuis
    simultanés sur la même boîte — deux téléphones, ou un double-appui sur un
    wifi lent — passaient le contrôle tous les deux et ouvraient deux prêts
    (cas n°3 du § 2 de docs/protocole-stress-test.md ; le test de charge en a
    ouvert huit d'un coup). Le contrôle et l'action sont ici DANS la même
    transaction en écriture : le second appui lit forcément l'état déjà à jour
    et repart avec « déjà sortie ».

    Ce n'est PAS un refus au sens « ne jamais bloquer » : le bénévole obtient un
    message et l'écran garde ses boutons d'action.

    Returns:
        {"numero": n} si le prêt vient d'être ouvert, ou
        {"deja_sorti": True, "numero": n} si la boîte était déjà sortie —
        `numero` est alors celui du prêt EN COURS (0 pour une sortie tournoi).
    """
    with transaction(conn):
        courant = pret_en_cours(conn, id_exemplaire)
        if courant is not None:
            return {"deja_sorti": True, "numero": courant["numero_pochette"]}
        return {"numero": preter(conn, id_exemplaire)}


def changer_pochette(conn: sqlite3.Connection, id_exemplaire: str,
                     numero_voulu: int) -> dict:
    """
    Remplace le numéro de pochette du prêt EN COURS par celui que le bénévole
    a choisi (retour terrain : la pochette proposée est introuvable, abîmée,
    ou le bénévole en tient déjà une autre en main).

    Le prêt n'est ni clos ni rouvert : seule sa pochette change. L'ancien
    numéro redevient libre, le nouveau est marqué occupé.

    Refus, toujours sans rien écrire :
    - le numéro est déjà détenu par un AUTRE prêt ouvert → `occupee`, avec le
      nom du jeu qui la tient. On ne libère jamais ce prêt-là d'office : deux
      pièces d'identité dans une même pochette, c'est précisément ce que la
      règle anti-vol interdit ;
    - la boîte n'est plus sortie, ou c'est une sortie tournoi (pas de
      pochette) → `rien_a_changer`.

    Le numéro QUITTÉ est ÉCARTÉ (`pochettes.ecartee`, 1.35) : il n'est plus
    proposé par `plus_petit_numero_libre` jusqu'à la clôture de fin
    d'événement. Si le bénévole renonce à une pochette proposée, c'est le plus
    souvent qu'elle manque ou qu'elle est abîmée — la reproposer au prêt
    suivant ferait refaire le même détour. Le numéro CHOISI, lui, est remis en
    service s'il était écarté. Un numéro écarté à tort (le bénévole a pris le
    jeton du dessus de la pile, le proposé y est resté) se remet aussi en
    service sans le reprendre, par `remettre_pochette_en_service` (lot
    comptoir-10) : bouton du bandeau qui annonce l'écart, et bloc « Pochettes
    écartées » de la page Jeux sortis.

    Un numéro au-delà du plus grand jamais créé est accepté (aucun plafond) :
    les numéros intermédiaires sont créés LIBRES, sinon `plus_petit_numero_libre`
    — qui crée `MAX + 1` quand aucun n'est libre — les sauterait pour toujours.

    Contrôle et écriture sous `transaction(conn)`, comme le prêt : deux
    bénévoles qui visent le même numéro au même instant ne peuvent pas
    l'obtenir tous les deux.

    Args:
        numero_voulu: entier ≥ 1, validé par la route.

    Returns:
        {"statut": "change", "ancien": a, "numero": n}
        {"statut": "inchange", "numero": n}
        {"statut": "occupee", "numero": n, "nom": "<jeu qui la tient>"}
        {"statut": "rien_a_changer"}
    """
    with transaction(conn):
        courant = pret_en_cours(conn, id_exemplaire)
        if courant is None or courant["motif"] != "pret":
            return {"statut": "rien_a_changer"}
        ancien = courant["numero_pochette"]
        if ancien == numero_voulu:
            return {"statut": "inchange", "numero": numero_voulu}
        occupant = conn.execute(
            """
            SELECT t.nom FROM prets p
            JOIN exemplaires e ON e.id_exemplaire = p.id_exemplaire
            JOIN titres t ON t.reference_titre = e.reference_titre
            WHERE p.numero_pochette = ? AND p.date_retour IS NULL
            LIMIT 1
            """,
            (numero_voulu,),
        ).fetchone()
        if occupant is not None:
            return {"statut": "occupee", "numero": numero_voulu,
                    "nom": occupant[0]}
        plus_grand = conn.execute(
            "SELECT COALESCE(MAX(numero_pochette), 0) FROM pochettes"
        ).fetchone()[0]
        conn.executemany(
            "INSERT INTO pochettes (numero_pochette, occupe) VALUES (?, 0)",
            [(n,) for n in range(plus_grand + 1, numero_voulu + 1)],
        )
        conn.execute(
            "UPDATE pochettes SET occupe = 1, ecartee = 0 WHERE numero_pochette = ?",
            (numero_voulu,),
        )
        conn.execute(
            "UPDATE pochettes SET occupe = 0, ecartee = 1 WHERE numero_pochette = ?",
            (ancien,),
        )
        conn.execute(
            "UPDATE prets SET numero_pochette = ? WHERE id_pret = ?",
            (numero_voulu, courant["id_pret"]),
        )
    return {"statut": "change", "ancien": ancien, "numero": numero_voulu}


def pochettes_ecartees(conn: sqlite3.Connection) -> list[int]:
    """Les numéros écartés par `changer_pochette`, du plus petit au plus grand
    (lot comptoir-10 : bloc « Pochettes écartées » de la page Jeux sortis)."""
    return [r[0] for r in conn.execute(
        "SELECT numero_pochette FROM pochettes WHERE ecartee = 1 "
        "ORDER BY numero_pochette")]


def remettre_pochette_en_service(conn: sqlite3.Connection, numero: int) -> str:
    """
    Remet en service un numéro ÉCARTÉ par `changer_pochette` (lot
    comptoir-10) : il redevient proposable par `plus_petit_numero_libre`.
    Le cas visé : le bénévole a pris le jeton du dessus de la pile, et le
    numéro proposé, en bon état, y est resté — l'écarter était un tort.

    `occupe` n'est PAS touché : un numéro écarté est libre (le reprendre à la
    main lève déjà l'écart, voir `changer_pochette`), il redevient simplement
    proposable.

    Idempotente, jamais d'erreur : un numéro déjà en service ou inconnu ne
    change rien et le statut le dit (double tap sur un wifi lent, page
    ouverte avant la clôture, adresse forgée).

    Returns:
        "remise"           — le numéro était écarté, il ne l'est plus ;
        "deja_en_service"  — il existe et n'était pas écarté, rien d'écrit ;
        "inconnu"          — aucune pochette de ce numéro, rien d'écrit.
    """
    with transaction(conn):
        ligne = conn.execute(
            "SELECT ecartee FROM pochettes WHERE numero_pochette = ?", (numero,)
        ).fetchone()
        if ligne is None:
            return "inconnu"
        if not ligne[0]:
            return "deja_en_service"
        conn.execute(
            "UPDATE pochettes SET ecartee = 0 WHERE numero_pochette = ?", (numero,)
        )
    return "remise"


# Numéro de pochette « factice » des sorties SANS POCHETTE (tournoi, démo :
# `SORTIES_SANS_POCHETTE`). Pas un casier : un marqueur « sans emplacement ».
# Le nom est d'avant le lot comptoir-3, gardé pour ses appelants (scripts de
# stress compris) ; le marqueur vaut pour toutes les sorties sans pochette.
NUMERO_TOURNOI = 0


def sortir_sans_pochette(conn: sqlite3.Connection, id_exemplaire: str,
                         motif: str) -> None:
    """
    Sort un exemplaire SANS PIÈCE D'IDENTITÉ ni pochette — pour un tournoi ou
    une démo (`SORTIES_SANS_POCHETTE`, lot comptoir-3).

    Crée une ligne de prêt `motif=<motif>` avec `numero_pochette = 0`
    (marqueur « sans emplacement »). L'exemplaire devient « sorti »
    (date_retour NULL) donc indisponible, mais ces sorties sont EXCLUES des
    statistiques (filtre `MOTIFS_COMPTES`). La table `pochettes` n'est pas
    touchée. L'appelant garantit que l'exemplaire est disponible.

    Lève `BoiteRetiree` pour une boîte retirée du parc (lot comptoir-6), et
    `ValueError` pour un motif qui n'est pas une sortie sans pochette : un
    `prets.motif` n'est contraint par aucun CHECK, le garde-fou est ici.
    """
    if motif not in SORTIES_SANS_POCHETTE:
        raise ValueError(f"motif de sortie sans pochette inconnu : {motif!r}")
    with transaction(conn):
        _refuser_si_retiree(conn, id_exemplaire)   # lot comptoir-6, comme `preter`
        conn.execute(
            """
            INSERT INTO prets (id_exemplaire, numero_pochette, date_sortie, motif)
            VALUES (?, ?, ?, ?)
            """,
            (id_exemplaire, NUMERO_TOURNOI, maintenant(), motif),
        )


def sortir_sans_pochette_si_disponible(conn: sqlite3.Connection,
                                       id_exemplaire: str, motif: str) -> dict:
    """
    Sortie sans pochette APRÈS contrôle atomique de la disponibilité —
    pendant de `preter_si_disponible`, même motif et même remède (deux
    bénévoles qui sortent la même boîte au même instant : un seul l'obtient).

    Returns:
        {"sorti": True} si la sortie vient d'être enregistrée, ou
        {"deja_sorti": True, "numero": n} si la boîte était déjà sortie.
    """
    with transaction(conn):
        courant = pret_en_cours(conn, id_exemplaire)
        if courant is not None:
            return {"deja_sorti": True, "numero": courant["numero_pochette"]}
        sortir_sans_pochette(conn, id_exemplaire, motif)
        return {"sorti": True}


def sortir_tournoi(conn: sqlite3.Connection, id_exemplaire: str) -> None:
    """Sortie pour un TOURNOI : `sortir_sans_pochette(..., MOTIF_TOURNOI)`.
    Nom gardé pour ses appelants d'avant le lot comptoir-3 (tests)."""
    sortir_sans_pochette(conn, id_exemplaire, MOTIF_TOURNOI)


def sortir_tournoi_si_disponible(conn: sqlite3.Connection,
                                 id_exemplaire: str) -> dict:
    """`sortir_sans_pochette_si_disponible(..., MOTIF_TOURNOI)`, nom gardé
    pour ses appelants d'avant le lot comptoir-3."""
    return sortir_sans_pochette_si_disponible(conn, id_exemplaire, MOTIF_TOURNOI)


# ---------------------------------------------------------------------------
# PRÉPARER LA SORTIE DES BOÎTES D'UNE SÉANCE (lot creneaux-8, arbitrage 8)
#
# La séance (nombre de boîtes, jeux liés) vit dans la base des TOURNOIS ; ces
# fonctions n'en reçoivent que des valeurs — références, motif, borne de temps,
# nombre — transmises par la route (`routes/scanner.py`), qui fait le pont. Rien
# ne relie une sortie à sa séance en base : le prêt garde son modèle, et le
# compteur se CALCULE (sorties sans pochette ouvertes des titres liés, du motif de
# la séance, depuis 6 h le jour de la séance : `tournoi.sorties.debut_du_jour`).
# ---------------------------------------------------------------------------
def _compter_sorties_preparees(conn: sqlite3.Connection, refs, motif: str,
                               depuis: str) -> int:
    refs = list(dict.fromkeys(r for r in refs if r))
    if not refs:
        return 0
    marques = ", ".join("?" * len(refs))
    return conn.execute(
        f"""
        SELECT COUNT(*) FROM prets p
        JOIN exemplaires e ON e.id_exemplaire = p.id_exemplaire
        WHERE e.reference_titre IN ({marques}) AND p.date_retour IS NULL
          AND p.motif = ? AND p.date_sortie >= ?
        """, (*refs, motif, depuis),
    ).fetchone()[0]


def etat_preparation(conn: sqlite3.Connection, refs, motif: str, depuis: str) -> dict:
    """
    Où en est la préparation d'une séance, lu dans la base de PRÊT.

    Returns:
        {"sorties": boîtes des titres liés sorties pour la séance (voir plus haut),
         "disponibles": boîtes au parc et pas sorties, tous titres liés,
         "titres": [{"reference_titre", "nom" (None si le titre n'existe plus),
                     "au_parc" (boîtes non retirées), "disponibles",
                     "emplacements": [(libellé ou None, nombre)], par nombre décroissant}]}
        Un titre introuvable ou sans boîte est rendu tel quel : l'écran le DIT.
    """
    refs = list(dict.fromkeys(r for r in refs if r))
    noms = noms_titres(conn, refs)
    titres, total = [], 0
    for ref in refs:
        boites = conn.execute(
            f"""
            SELECT e.id_exemplaire,
                   EXISTS (SELECT 1 FROM prets p WHERE p.id_exemplaire = e.id_exemplaire
                           AND p.date_retour IS NULL) AS sortie
            FROM exemplaires e
            WHERE e.reference_titre = ? AND {condition_au_parc("e")}
            ORDER BY e.id_exemplaire
            """, (ref,),
        ).fetchall()
        libres = [b["id_exemplaire"] for b in boites if not b["sortie"]]
        par_lieu: dict = {}
        for ident in libres:
            lieu = emplacement_actuel(conn, ident)
            par_lieu[lieu] = par_lieu.get(lieu, 0) + 1
        total += len(libres)
        titres.append({
            "reference_titre": ref, "nom": noms.get(ref), "au_parc": len(boites),
            "disponibles": len(libres),
            "emplacements": sorted(par_lieu.items(),
                                   key=lambda x: (-x[1], x[0] is None, x[0] or "")),
        })
    return {"sorties": _compter_sorties_preparees(conn, refs, motif, depuis),
            "disponibles": total, "titres": titres}


def sortir_pour_seance(conn: sqlite3.Connection, id_exemplaire: str, *, motif: str,
                       refs, depuis: str, boites: int, forcer: bool = False) -> dict:
    """
    Sort une boîte scannée pour la séance en préparation, SOUS UNE SEULE
    transaction : contrôle et écriture sont indivisibles. Deux bénévoles qui
    préparent la même séance n'obtiennent jamais la même boîte, et le compteur
    lu après l'écriture est celui de la base, pas celui de l'écran.

    Règle de la sortie : celle de `sortir_sans_pochette` (pochette 0, hors
    statistiques, retour inchangé). `forcer` (« La sortir quand même ») lève les
    deux refus de la séance — autre titre, compte déjà atteint — jamais ceux de la
    boîte (inconnue, retirée, déjà sortie).

    Returns:
        {"issue": …, "info": info_exemplaire ou None, "sorties": compteur après} ;
        `issue` ∈ {"inconnue", "retiree", "deja_sortie", "autre_titre", "de_trop",
        "sortie"}. Pour « deja_sortie », `motif_en_cours` dit le motif du prêt ouvert.
    """
    if motif not in SORTIES_SANS_POCHETTE:
        raise ValueError(f"motif de sortie sans pochette inconnu : {motif!r}")
    refs = list(dict.fromkeys(r for r in refs if r))
    with transaction(conn):
        info = info_exemplaire(conn, id_exemplaire)
        compte = _compter_sorties_preparees(conn, refs, motif, depuis)
        resultat = {"info": info, "sorties": compte}
        if info is None:
            return {**resultat, "issue": "inconnue"}
        if info["retiree_le"]:
            return {**resultat, "issue": "retiree"}
        courant = pret_en_cours(conn, id_exemplaire)
        if courant is not None:
            return {**resultat, "issue": "deja_sortie", "motif_en_cours": courant["motif"]}
        if not forcer and info["reference_titre"] not in refs:
            return {**resultat, "issue": "autre_titre"}
        if not forcer and compte >= boites:
            return {**resultat, "issue": "de_trop"}
        sortir_sans_pochette(conn, id_exemplaire, motif)
        return {**resultat, "issue": "sortie",
                "sorties": _compter_sorties_preparees(conn, refs, motif, depuis)}


def _effacer_pochette(conn: sqlite3.Connection, id_pret: int) -> None:
    """
    Efface le numéro de pochette d'une ligne de prêt CLOSE ; ne committe pas.

    Le numéro désigne le casier où se trouve une pièce d'identité : il n'a
    d'utilité que pendant le prêt (décision Simon du 2026-07-18, voir
    docs/specification.md §3.2 et le commentaire de models.SCHEMA_PRETS). Une
    fois la pochette rendue et recyclée, le conserver ne renseignerait plus sur
    rien d'utile mais l'exposerait dans tous les exports et toutes les
    sauvegardes.

    La LIGNE, elle, n'est jamais supprimée : dates et motif restent, donc
    l'historique et les statistiques sont intacts.

    ⚠️ À appeler APRÈS avoir lu le numéro quand il doit être affiché au
    bénévole (cas de `rendre`).
    """
    conn.execute(
        "UPDATE prets SET numero_pochette = NULL WHERE id_pret = ?", (id_pret,)
    )


def _marquer_erreur_si_immediat(conn: sqlite3.Connection, courant: dict | sqlite3.Row,
                                instant_retour: str) -> bool:
    """
    Requalifie en « erreur de prêt » un prêt rendu moins d'une minute après sa
    sortie ; ne committe pas. À appeler DANS la transaction qui clôt le prêt.

    Un jeu qui revient au comptoir en moins d'une minute n'a pas été prêté : le
    bénévole s'est trompé de boîte, ou le visiteur a changé d'avis pendant qu'on
    lui prenait sa pièce d'identité. Le compter comme un prêt fausse deux fois
    les statistiques — un prêt de plus au palmarès du titre, et une durée
    ridicule dans la moyenne.

    La ligne n'est PAS supprimée : elle passe de `motif = 'pret'` à
    `motif = 'erreur'`. Toutes les requêtes de statistiques filtrant déjà
    `motif = 'pret'`, l'exclusion est acquise sans toucher une seule d'entre
    elles, et le fait reste consultable (compteur dédié sur /stats).

    Les sorties sans pochette (`motif = 'tournoi'` ou `'demo'`,
    `SORTIES_SANS_POCHETTE`) ne sont jamais requalifiées : elles sont déjà
    hors statistiques, et leur motif porte une information que « erreur »
    effacerait.

    Args:
        conn: connexion SQLite ouverte, déjà en transaction.
        courant: ligne du prêt qu'on vient de clore (`pret_en_cours`).
        instant_retour: horodatage UTC ISO posé en `date_retour`.

    Returns:
        True si la ligne a été requalifiée.
    """
    if courant["motif"] != "pret":
        return False
    try:
        ecart = _duree_secondes(courant["date_sortie"], instant_retour)
    except (TypeError, ValueError):
        # Horodatage illisible : on ne requalifie rien plutôt que de deviner.
        return False
    if ecart >= SEUIL_ERREUR_PRET_S:
        return False
    conn.execute(
        "UPDATE prets SET motif = 'erreur' WHERE id_pret = ?", (courant["id_pret"],)
    )
    return True


def rendre(conn: sqlite3.Connection, id_exemplaire: str) -> dict:
    """
    Enregistre le retour d'un exemplaire : clôt le prêt/sortie en cours et, s'il
    s'agissait d'un prêt au public, libère sa pochette.

    Args:
        conn: connexion SQLite ouverte.
        id_exemplaire: identifiant de la boîte rendue.

    Le numéro de pochette est EFFACÉ de la ligne close (voir `_effacer_pochette`)
    — mais seulement après avoir été lu : il est renvoyé à l'appelant, qui doit
    l'afficher au bénévole pour qu'il retrouve la pièce d'identité à restituer.
    C'est le geste central de l'application.

    Un retour immédiat (moins de `SEUIL_ERREUR_PRET_S`) est requalifié en erreur
    de prêt — voir `_marquer_erreur_si_immediat`. Cela ne change RIEN à ce que
    voit le bénévole (il doit toujours rendre la pièce d'identité, au même
    endroit), hormis une ligne d'information : seules les statistiques changent.

    Returns:
        {"numero_libere": n, "motif": "pret", "erreur": bool} pour un prêt au
        public, {"motif": <motif>} pour le retour d'une sortie sans pochette
        (« tournoi », « demo » : pas d'emplacement), ou
        {"deja_disponible": True} si rien à clore (cas non bloquant).
    """
    with transaction(conn):
        # Lecture SOUS le verrou d'écriture : deux retours simultanés sur la
        # même boîte libéreraient sinon deux fois la même pochette, qui serait
        # alors réattribuée alors qu'une pièce d'identité s'y trouve encore.
        courant = pret_en_cours(conn, id_exemplaire)
        if courant is None:
            return {"deja_disponible": True}
        numero = courant["numero_pochette"]          # lu AVANT effacement
        instant = maintenant()
        conn.execute(
            "UPDATE prets SET date_retour = ? WHERE id_pret = ?",
            (instant, courant["id_pret"]),
        )
        _effacer_pochette(conn, courant["id_pret"])
        if courant["motif"] in SORTIES_SANS_POCHETTE:
            return {"motif": courant["motif"]}
        erreur = _marquer_erreur_si_immediat(conn, courant, instant)
        # Prêt au public : on libère le numéro d'emplacement.
        liberer_numero(conn, numero)
    return {"numero_libere": numero, "motif": "pret", "erreur": erreur}


class Cloture(NamedTuple):
    """Ce que la clôture de fin d'événement a fermé."""
    prets: int            # prêts et sorties tournoi clôturés
    non_reclames: int     # numéros de la tombola passés en « non réclamé »


def cloturer_tous_les_prets(conn: sqlite3.Connection) -> int:
    """
    Clôture de fin d'événement, réduite au nombre de prêts/sorties clôturés.
    Tout le détail est dans `cloturer_evenement`, qui fait le travail.
    """
    return cloturer_evenement(conn).prets


def cloturer_evenement(conn: sqlite3.Connection) -> Cloture:
    """
    Clôture TOUS les prêts/sorties en cours et libère toutes les pochettes.

    Usage : remise à blanc en fin d'événement. On NE supprime PAS l'historique
    (les statistiques restent) : on se contente de poser `date_retour = maintenant`
    sur tout ce qui était encore ouvert, et de libérer toutes les pochettes. Cela
    couvre aussi les sorties tournoi encore ouvertes.

    Les numéros de pochette des lignes ainsi closes sont effacés dans la MÊME
    requête (voir `_effacer_pochette` pour le pourquoi) : à la fin d'un
    événement, plus aucun numéro ne subsiste en base.

    TOUTES LES ANNONCES DE L'ÉCRAN DE SALLE sont effacées dans la même
    transaction : ce sont des textes libres servis au public (voir « Annonces
    de l'écran de salle »), et
    la fin de l'événement est le moment où plus rien ne doit en rester. Les
    panneaux de l'écran, eux, sont des réglages durables : ils ne bougent pas.

    C'est aussi le moment naturel pour purger les vieilles lignes du REGISTRE
    DES APPAREILS (docs/conception-journal.md §8.1) : ce registre est
    persistant ET sauvegardé, donc il ne se vide jamais de lui-même,
    contrairement au journal dont les rotations disparaissent. La purge est
    silencieuse et ne touche que ce qui date de plus d'un an — l'appareil d'un
    bénévole qui revient d'une édition sur l'autre garde donc son libellé.

    LA TOMBOLA EST TERMINÉE dans la même transaction (série tombola, lot 1,
    décision 6) : l'édition ouverte est close et ses numéros encore affichés
    passent en « non réclamé » (`tombola.terminer_edition`). TOUJOURS, même
    module désactivé : une édition restée ouverte se rouvrirait l'année
    suivante avec les numéros de l'an passé. Sans effet sur une base qui n'a
    jamais tiré.

    Returns:
        `Cloture(prets, non_reclames)` : les prêts/sorties clôturés et les
        numéros de tombola non réclamés (le registre, lui, n'intéresse pas
        l'écran de fin d'événement : il n'a rien à voir avec les prêts).
    """
    from app import tombola  # différé : app.tombola importe ce module

    with transaction(conn):
        cur = conn.execute(
            "UPDATE prets SET date_retour = ?, numero_pochette = NULL "
            "WHERE date_retour IS NULL",
            (maintenant(),),
        )
        nb = cur.rowcount
        # Les numéros écartés (changer_pochette) reviennent en service : la
        # liste ne vaut que pour l'événement qui se termine.
        conn.execute("UPDATE pochettes SET occupe = 0, ecartee = 0")
        effacer_toutes_les_annonces(conn)
        purger_appareils_anciens(conn)
        non_reclames = tombola.terminer_edition(conn)
    return Cloture(nb, non_reclames)


def reste_a_cloturer(conn: sqlite3.Connection) -> bool:
    """
    Vrai si `cloturer_evenement` changerait quelque chose de visible : un
    prêt ou une sortie encore ouvert, un numéro de pochette occupé ou écarté,
    une annonce d'écran de salle, une édition de tombola ouverte.

    Le tableau de bord masque le bouton de clôture quand c'est faux : il n'y
    a alors rien à clôturer. Les prêts seuls ne suffisent pas à le décider —
    une tombola restée ouverte se rouvrirait l'année suivante avec les
    numéros de l'an passé, et seule la clôture la termine. La purge des
    vieux appareils, silencieuse, n'est pas une raison d'afficher le bouton.
    Lecture seule ; la route `/admin/cloturer-prets` reste ouverte quoi
    qu'il arrive (ne jamais bloquer).
    """
    return conn.execute(
        "SELECT EXISTS (SELECT 1 FROM prets WHERE date_retour IS NULL)"
        " OR EXISTS (SELECT 1 FROM pochettes WHERE occupe = 1 OR ecartee = 1)"
        " OR EXISTS (SELECT 1 FROM annonces_ecran)"
        " OR EXISTS (SELECT 1 FROM tombola_editions WHERE close_le IS NULL)"
    ).fetchone()[0] == 1


def derniere_operation_pret(conn: sqlite3.Connection) -> str | None:
    """
    Horodatage ISO UTC de la dernière écriture dans `prets` — une sortie ou un
    retour, le plus récent des deux —, ou None si la table est vide.

    Lecture seule. Sert à la supervision pour vérifier que le journal
    d'activité suit bien les prêts (voir `supervision.etat_journal`) : chaque
    route qui écrit ici journalise juste après.
    """
    ligne = conn.execute(
        "SELECT MAX(d) FROM ("
        " SELECT MAX(date_sortie) AS d FROM prets"
        " UNION ALL SELECT MAX(date_retour) FROM prets)"
    ).fetchone()
    return ligne[0] if ligne else None


def _clore_pret_oublie(conn: sqlite3.Connection, oublie: dict | sqlite3.Row) -> int | None:
    """
    Clôt un prêt qu'on n'a jamais scanné en retour, et libère son numéro de
    pochette s'il en avait un ; ne committe pas. À appeler DANS la transaction
    qui enchaîne sur l'écriture suivante.

    Le cas : une boîte est notée sortie alors qu'elle est physiquement revenue
    (retour non scanné, ou sortie tournoi jamais rentrée). Tant que ce prêt
    fantôme reste ouvert, la boîte est inempruntable — c'est l'impasse que
    l'escalade du transfert lève (voir `transferer_pochette`).

    DEUX APPELANTS, UNE SEULE CLÔTURE : l'escalade du transfert
    (`transferer_pochette`) et le re-prêt (`repreter`). C'est ici, et nulle
    part ailleurs, que la ligne prend `motif = MOTIF_OUBLI` : sa durée est
    fausse (elle court jusqu'au moment où quelqu'un s'en aperçoit), et un motif
    posé d'un seul côté rendrait les deux gestes incomparables dans les
    statistiques (fiche ouverte au lot agora-1, close au lot 13 de la série
    pré-production). Les sorties tournoi et démo gardent leur motif, déjà hors
    statistiques et porteur d'une information qu'« oubli » effacerait — même
    règle que `_marquer_erreur_si_immediat`, qui n'est pas appelée : un prêt
    oublié n'est pas un prêt d'une minute.

    Args:
        conn: connexion SQLite ouverte, déjà en transaction.
        oublie: la ligne du prêt à clore (`pret_en_cours`).

    Returns:
        Le numéro de pochette libéré, ou None quand il n'y en avait pas à
        libérer — sortie tournoi ou démo (`motif != 'pret'`, numéro 0) ou ligne sans
        numéro. Ne JAMAIS libérer dans ce cas : le numéro 0 est un marqueur
        « sans emplacement », pas un casier.
    """
    numero = oublie["numero_pochette"]               # lu AVANT effacement
    conn.execute(
        "UPDATE prets SET date_retour = ?, "
        "motif = CASE motif WHEN 'pret' THEN ? ELSE motif END "
        "WHERE id_pret = ?",
        (maintenant(), MOTIF_OUBLI, oublie["id_pret"]),
    )
    _effacer_pochette(conn, oublie["id_pret"])
    if oublie["motif"] != "pret" or not numero:
        return None
    liberer_numero(conn, numero)
    return numero


def repreter(conn: sqlite3.Connection, id_exemplaire: str) -> dict:
    """
    Re-prêt après oubli de scan (spec §5.1).

    Scénario : un exemplaire est noté « sorti » en base mais revient physiquement
    et repart aussitôt sans qu'on ait scanné le retour. On considère donc
    l'ancien prêt comme rentré (date_retour = maintenant, ancien numéro libéré),
    puis on ouvre immédiatement un nouveau prêt (nouveau numéro).

    Args:
        conn: connexion SQLite ouverte.
        id_exemplaire: identifiant de la boîte.

    L'ancien prêt est clos par `_clore_pret_oublie`, comme celui que lève
    l'escalade du transfert : il prend donc `motif = MOTIF_OUBLI`.

    Returns:
        {"ancien_numero": a, "nouveau_numero": n} dans le cas nominal ; ou
        {"nouveau_numero": n, "etait_disponible": True} si l'exemplaire était en
        réalité déjà disponible (on se contente alors d'un prêt simple).
    """
    # Tout le re-prêt tient dans UNE transaction : la clôture de l'ancien prêt
    # et l'ouverture du nouveau ne doivent jamais être vues séparément, et la
    # lecture d'état ci-dessous doit se faire sous le verrou d'écriture.
    # `preter()` appelée plus bas s'y greffe sans rien committer (c'est la
    # réentrance de `transaction`, voir sa docstring).
    with transaction(conn):
        courant = pret_en_cours(conn, id_exemplaire)
        if courant is None:
            # Incohérence bénigne : rien à clore, on ouvre simplement un prêt.
            return {"nouveau_numero": preter(conn, id_exemplaire),
                    "etait_disponible": True}
        # Clôture de l'ancien prêt — motif `oubli`, numéro effacé et libéré —
        # par la MÊME fonction que l'escalade du transfert : les deux gestes
        # ne peuvent plus diverger. Le NOUVEAU prêt ouvert juste après garde
        # son numéro, évidemment (c'est lui qui est en cours).
        ancien = courant["numero_pochette"]          # lu AVANT effacement
        _clore_pret_oublie(conn, courant)
        # ... puis ouverture d'un nouveau prêt.
        nouveau = preter(conn, id_exemplaire)
    return {"ancien_numero": ancien, "nouveau_numero": nouveau}


def transferer_pochette(conn: sqlite3.Connection, id_rendu: str,
                        id_nouveau: str, *, clore_oubli: bool = False) -> dict:
    """
    Rend une boîte et en prête une autre SANS déplacer la pochette
    (docs/conception-transfert-pochette.md).

    Le visiteur rapporte un jeu et repart aussitôt avec un autre. Enchaîner
    « Rendre » puis « Prêter » ferait sortir sa pièce d'identité du casier n°7
    pour l'y remettre dix secondes plus tard — le plus petit numéro libre étant
    justement, la plupart du temps, celui qu'on vient de libérer. Ici la pièce
    d'identité ne bouge pas : c'est le JEU rattaché au n°7 qui change.

    ⚠️ EXCEPTION ASSUMÉE À LA RÈGLE DU PLUS PETIT NUMÉRO LIBRE
    -----------------------------------------------------------
    Le nouveau prêt réutilise le numéro du prêt clos, MÊME SI un numéro plus
    petit est libre — c'est le seul point du code qui déroge à la règle de la
    spécification §6, et `plus_petit_numero_libre()` n'est donc pas appelée.
    Ce n'est pas un contournement mais une lecture plus juste de la règle : la
    pochette n'est jamais devenue libre, puisque la pièce d'identité n'a pas
    quitté son casier. Voir §3 de la note de conception ; un test verrouille le
    fait qu'un numéro plus petit disponible n'est PAS pris.

    ORDRE IMPOSÉ À L'INTÉRIEUR DE LA TRANSACTION
    ---------------------------------------------
    L'index UNIQUE partiel `idx_pochettes_un_seul_pret` interdit à deux prêts
    OUVERTS de porter le même numéro. La clôture de l'ancien prêt doit donc
    précéder l'insertion du nouveau : la ligne close sort du prédicat partiel
    (`date_retour IS NULL`) avant que la nouvelle n'y entre. Inverser les deux
    ferait échouer l'écriture. Le tout dans une SEULE transaction (`BEGIN
    IMMEDIATE`) : l'état est lu sous le verrou d'écriture, comme dans `rendre`
    et `repreter`, et personne ne peut voir la pochette n°7 sans détenteur.

    La table `pochettes` n'est pas libérée : le n°7 reste occupé du début à la
    fin. Le `UPDATE` de réaffirmation ci-dessous ne sert qu'en base déjà
    incohérente (numéro détenu mais marqué libre) — sans lui, ce numéro
    resterait attribuable à un autre prêt.

    Cette fonction ne suppose pas que les deux boîtes existent : la route le
    vérifie avant d'appeler (patron des autres actions de prêt).

    L'ESCALADE `clore_oubli` — clore un prêt oublié pour débloquer la boîte
    ------------------------------------------------------------------------
    Sans elle, une boîte notée sortie alors qu'elle est physiquement là (retour
    non scanné) ne peut PAS être transférée : le refus `nouveau_sorti` est une
    fin de course, contraire à la règle « ne jamais bloquer » (série agora,
    lot 1 ; §6 de la note de conception, mis à jour en conséquence).

    Avec `clore_oubli=True`, la même transaction clôt DEUX prêts avant
    d'insérer le nouveau :
      1. celui, oublié, de `id_nouveau` — dont le numéro est LIBÉRÉ, la pièce
         d'identité étant censée avoir quitté son casier (voir
         `_clore_pret_oublie`, qui ne libère rien pour une sortie tournoi) ;
      2. celui de `id_rendu` — dont le numéro n'est PAS libéré, c'est tout
         l'objet du transfert.
    L'ordre est imposé par `idx_pochettes_un_seul_pret` : les deux clôtures
    d'abord, l'unique INSERT ensuite.

    Le drapeau ne fait que LEVER un refus : si la boîte est revenue entre
    l'affichage de l'écran et l'appui (l'écran n'est qu'un instantané), le
    transfert est ordinaire et `oubli_clos` est faux. Il ne concerne jamais le
    cas `meme_boite`, où `id_nouveau` est justement la boîte rendue.

    Args:
        conn: connexion SQLite ouverte.
        id_rendu: boîte que le visiteur rapporte (doit être sortie).
        id_nouveau: boîte qu'il emporte. Peut être la MÊME que `id_rendu` (il
            se ravise) : le prêt est alors clos puis rouvert sur le même
            numéro, ce qui vaut mieux que `repreter` qui, lui, en change.
        clore_oubli: lever le refus `nouveau_sorti` en clôturant le prêt oublié
            de `id_nouveau` (voir ci-dessus). Le bénévole a alors la boîte en
            main et a vérifié le casier concerné.

    Returns:
        {"transfere": True, "numero": n, "meme_boite": bool,
         "oubli_clos": bool, "numero_libere": n|None} en cas de succès —
        `numero_libere` est le numéro rendu au pot par la clôture du prêt
        oublié, None quand il n'y en avait pas (sortie tournoi) ou quand
        aucune escalade n'a eu lieu ;
        {"nouveau_retire": True} si `id_nouveau` est retirée du parc (lot
        comptoir-6) : rien n'est écrit ;
        {"rien_a_rendre": True} si `id_rendu` n'a aucun prêt en cours (un autre
        bénévole a pu l'enregistrer entre-temps) ;
        {"sans_pochette": True, "motif": m} si le prêt en cours est une sortie
        sans pochette (tournoi, démo), qui n'a pas de pièce d'identité à
        transférer ;
        {"nouveau_sorti": True, "numero": n, "motif": m} si `id_nouveau` est
        déjà sortie et que `clore_oubli` est faux.
        Dans les trois cas de refus, RIEN n'est écrit : l'écran garde ses
        boutons et le retour classique reste à un tap (« ne jamais bloquer »).
    """
    with transaction(conn):
        courant = pret_en_cours(conn, id_rendu)
        if courant is None:
            return {"rien_a_rendre": True}
        numero = courant["numero_pochette"]
        # Sortie sans pochette (tournoi, démo : numéro 0) ou ligne sans
        # numéro : rien à transférer. Le motif accompagne le refus, pour que
        # l'écran dise « tournoi » ou « démo » (lot comptoir-3).
        if courant["motif"] != "pret" or not numero:
            return {"sans_pochette": True, "motif": courant["motif"]}
        meme_boite = id_nouveau == id_rendu
        # La boîte à emporter est retirée du parc : rien n'est écrit, la
        # pochette reste sur la boîte rendue (lot comptoir-6).
        if not meme_boite and est_retiree(conn, id_nouveau):
            return {"nouveau_retire": True}
        oubli_clos = False
        numero_libere = None
        if not meme_boite:
            autre = pret_en_cours(conn, id_nouveau)
            if autre is not None:
                if not clore_oubli:
                    return {"nouveau_sorti": True,
                            "numero": autre["numero_pochette"],
                            "motif": autre["motif"]}
                # ESCALADE : la nouvelle boîte est devant le bénévole, mais un
                # prêt jamais scanné en retour la tient encore. On le clôt
                # AVANT d'insérer quoi que ce soit — les DEUX clôtures doivent
                # précéder l'unique INSERT, sans quoi
                # `idx_pochettes_un_seul_pret` refuse l'écriture.
                #
                # Les deux numéros ne peuvent pas être égaux : ce même index
                # interdit que deux prêts ouverts portent le même numéro, et
                # ces deux prêts-là sont ouverts en même temps. Aucun code
                # défensif ici, qui laisserait croire le contraire.
                numero_libere = _clore_pret_oublie(conn, autre)
                oubli_clos = True
        # 1. Clôture de l'ancien prêt, dont le numéro est effacé — mais
        #    la pochette n'est PAS libérée : la pièce d'identité y est encore.
        instant = maintenant()
        conn.execute(
            "UPDATE prets SET date_retour = ? WHERE id_pret = ?",
            (instant, courant["id_pret"]),
        )
        _effacer_pochette(conn, courant["id_pret"])
        # Un transfert est un retour : si la boîte rendue n'est sortie que
        # depuis quelques secondes, c'est la mauvaise boîte qu'on avait
        # scannée, et le transfert est précisément le rattrapage. La ligne
        # close sort donc des statistiques comme n'importe quel retour
        # immédiat. Le NOUVEAU prêt, lui, n'est pas concerné : il commence.
        _marquer_erreur_si_immediat(conn, courant, instant)
        # 2. Nouveau prêt sur LE MÊME numéro (voir l'exception ci-dessus).
        conn.execute(
            """
            INSERT INTO prets (id_exemplaire, numero_pochette, date_sortie, motif)
            VALUES (?, ?, ?, 'pret')
            """,
            (id_nouveau, numero, maintenant()),
        )
        conn.execute(
            "UPDATE pochettes SET occupe = 1 WHERE numero_pochette = ?", (numero,)
        )
    return {"transfere": True, "numero": numero, "meme_boite": meme_boite,
            "oubli_clos": oubli_clos, "numero_libere": numero_libere}


# ===========================================================================
# ADMINISTRATION — création/édition du catalogue depuis l'application
# ===========================================================================
# Préfixe des id_exemplaire créés via l'appli (≠ codes numériques du CSV, des
# codes « E… » existants et des codes éphémères « X… », voir
# `PREFIXE_EPHEMERE`), pour garantir l'absence de collision.
PREFIXE_ID_ADMIN = "A"


def slug_titre(nom: str) -> str:
    """
    Construit la clé de regroupement `reference_titre` à partir d'un nom.

    Normalisation : majuscules, sans accents, ponctuation → underscore. Deux noms
    identiques à la casse/aux accents près produisent le même slug → ils sont
    regroupés sous le même titre. Ex. 'Mr Jack' → 'MR_JACK'.

    Cette fonction est PARTAGÉE avec scripts/import_csv.py pour que l'import en
    lot et la création via l'admin produisent exactement les mêmes références.

    Args:
        nom: nom d'affichage du jeu.

    Returns:
        Le slug (clé `reference_titre`).
    """
    base = unicodedata.normalize("NFKD", nom)
    base = base.encode("ascii", "ignore").decode("ascii")  # retire les accents
    base = base.upper()
    base = re.sub(r"[^A-Z0-9]+", "_", base)                # ponctuation -> _
    return base.strip("_")


def nettoyer_nom(valeur: str | None) -> str:
    """
    Nom d'un jeu sans espaces superflus (bords et intérieur) ; le reste tel quel.

    PARTAGÉE avec scripts/import_csv.py, comme `slug_titre` : l'import nettoie
    ainsi chaque nom du fichier, l'éditeur de la fiche ainsi chaque nom saisi.
    Les deux doivent produire la même chaîne, sans quoi un nom corrigé à
    l'écran ne se reconnaîtrait plus dans l'export qui le porte.
    """
    return re.sub(r"\s+", " ", (valeur or "").strip())


def prochain_id_exemplaire(conn: sqlite3.Connection,
                           prefixe: str = PREFIXE_ID_ADMIN) -> str:
    """
    Calcule le prochain id_exemplaire libre pour un préfixe donné (id AUTO).

    On parcourt les ids existants commençant par `prefixe` et suivis de chiffres,
    et on renvoie le suivant, formaté sur 4 chiffres (ex. 'A0001', 'A0002'…).
    Le préfixe évite toute collision avec les codes du CSV.

    Returns:
        Le nouvel identifiant (TEXT), garanti unique au moment de l'appel.
    """
    rows = conn.execute(
        "SELECT id_exemplaire FROM exemplaires WHERE id_exemplaire LIKE ?",
        (prefixe + "%",),
    ).fetchall()
    maxn = 0
    for (idex,) in rows:
        suffixe = idex[len(prefixe):]
        if suffixe.isdigit():
            maxn = max(maxn, int(suffixe))
    return f"{prefixe}{maxn + 1:04d}"


def get_titre(conn: sqlite3.Connection, reference_titre: str) -> dict | None:
    """Renvoie la ligne du titre (dict), ou None s'il n'existe pas."""
    row = conn.execute(
        "SELECT * FROM titres WHERE reference_titre = ?", (reference_titre,)
    ).fetchone()
    return dict(row) if row else None


def noms_titres(conn: sqlite3.Connection, references) -> dict[str, str]:
    """
    {reference_titre: nom} des titres qui existent parmi `references` ; les
    références inconnues sont simplement absentes du résultat. Sert aux jeux
    liés du programme : la base des tournois ne porte que la référence, c'est
    la route qui lit les noms ici et les transmet.
    """
    refs = list(dict.fromkeys(r for r in references if r))
    if not refs:
        return {}
    marques = ", ".join("?" * len(refs))
    return {
        r["reference_titre"]: r["nom"]
        for r in conn.execute(
            f"SELECT reference_titre, nom FROM titres WHERE reference_titre IN ({marques})", refs
        )
    }


def creer_jeu(conn: sqlite3.Connection, nom: str, **champs) -> dict:
    """
    Crée (ou complète) un titre et lui ajoute un premier exemplaire (id AUTO).

    Le `reference_titre` est dérivé du nom (slug). Si un titre de même slug
    existe déjà, ses champs sont mis à jour (UPSERT) et un exemplaire de plus lui
    est rattaché — cohérent avec la règle « même nom = même titre ».

    Args:
        conn: connexion SQLite ouverte.
        nom: nom du jeu (obligatoire).
        **champs: colonnes optionnelles de `titres` (categorie, nb_joueurs_min,
            nb_joueurs_max, duree_min, age_min, editeur, auteur, annee_edition,
            descriptif). Les clés inconnues sont ignorées.

    Returns:
        dict {reference_titre, id_exemplaire} de l'élément créé.

    Raises:
        ValueError: si le nom est vide.
    """
    nom = (nom or "").strip()
    if not nom:
        raise ValueError("Le nom du jeu est obligatoire.")
    ref = slug_titre(nom)

    # La catégorie n'est pas dans l'INSERT : elle passe par le seul chemin
    # d'écriture de la liaison et de sa copie, `ecrire_categories_titre`.
    colonnes_ok = ("type_jeu", "nb_joueurs_min", "nb_joueurs_max",
                   "duree_min", "age_min", "editeur", "auteur", "annee_edition",
                   "descriptif")
    valeurs = {c: champs.get(c) for c in colonnes_ok}

    conn.execute(
        """
        INSERT INTO titres (reference_titre, nom, type_jeu,
            nb_joueurs_min, nb_joueurs_max, duree_min, age_min, editeur, auteur,
            annee_edition, descriptif)
        VALUES (:ref, :nom, :type_jeu, :nb_joueurs_min,
            :nb_joueurs_max, :duree_min, :age_min, :editeur, :auteur,
            :annee_edition, :descriptif)
        ON CONFLICT(reference_titre) DO UPDATE SET
            nom=excluded.nom, type_jeu=excluded.type_jeu,
            nb_joueurs_min=excluded.nb_joueurs_min,
            nb_joueurs_max=excluded.nb_joueurs_max, duree_min=excluded.duree_min,
            age_min=excluded.age_min, editeur=excluded.editeur,
            auteur=excluded.auteur, annee_edition=excluded.annee_edition,
            descriptif=excluded.descriptif
        """,
        {"ref": ref, "nom": nom, **valeurs},
    )
    # Même règle qu'avant pour un titre de même slug : sa catégorie est
    # remplacée par celle de la saisie, vide comprise.
    ecrire_categories_titre(conn, ref, champs.get("categorie"))
    id_ex = prochain_id_exemplaire(conn)
    conn.execute(
        "INSERT INTO exemplaires (id_exemplaire, reference_titre) VALUES (?, ?)",
        (id_ex, ref),
    )
    conn.commit()
    return {"reference_titre": ref, "id_exemplaire": id_ex}


def ajouter_exemplaire(conn: sqlite3.Connection, reference_titre: str) -> str:
    """
    Ajoute un exemplaire (id AUTO) à un titre existant.

    Args:
        conn: connexion SQLite ouverte.
        reference_titre: titre auquel rattacher la nouvelle boîte.

    Returns:
        L'id_exemplaire créé.

    Raises:
        ValueError: si le titre n'existe pas.
    """
    if get_titre(conn, reference_titre) is None:
        raise ValueError(f"Titre inconnu : {reference_titre}")
    id_ex = prochain_id_exemplaire(conn)
    conn.execute(
        "INSERT INTO exemplaires (id_exemplaire, reference_titre) VALUES (?, ?)",
        (id_ex, reference_titre),
    )
    conn.commit()
    return id_ex


# ===========================================================================
# JEUX ÉPHÉMÈRES (série comptoir, lot 8a) — docs/conception-jeux-ephemeres.md
#
# Une feuille de QR imprimée d'avance, sans nom de jeu. Le jour J, on colle un
# QR vierge sur une boîte arrivée sans étiquette (jeu apporté, jeu trop récent),
# et le PREMIER SCAN propose de nommer le jeu ; ensuite la boîte se prête comme
# les autres.
#
# Un code éphémère n'existe en base qu'une fois NOMMÉ : l'impression ne crée
# rien, la feuille est du papier. Un code « vierge » est un code de la forme
# éphémère SANS boîte en base. Aucune colonne, aucune table : la forme du code
# suffit à le reconnaître. Tout ce qui doit le reconnaître appelle les
# fonctions de cette section, jamais une expression recopiée.
# ===========================================================================
# « X » : le seul préfixe libre parmi les formes connues (chiffres seuls au
# tableur, « E » des extensions du tableur, « A » de l'administration). Deux
# chiffres : 99 codes suffisent à une édition, et un code de trois signes se
# tape vite quand le QR ne se lit pas.
PREFIXE_EPHEMERE = "X"
EPHEMERE_MIN, EPHEMERE_MAX = 1, 99
_FORME_EPHEMERE = re.compile(rf"{PREFIXE_EPHEMERE}([0-9]{{2}})")
# Forme RAPPROCHÉE par la saisie au clavier (`cle_saisie` : majuscules, zéros
# de tête ôtés) : « x1 », « X01 », « X001 » donnent tous « X1 ».
_CLE_EPHEMERE = re.compile(rf"{PREFIXE_EPHEMERE}([1-9][0-9]*)")

# Borne du nom saisi au comptoir. Le plus long nom du catalogue de 2026 fait
# une soixantaine de caractères ; au-delà, c'est autre chose qu'un nom de jeu.
LONGUEUR_MAX_NOM_EPHEMERE = 80

MESSAGES_NOM_EPHEMERE = {
    "vide": "Écrivez le nom du jeu avant d'enregistrer.",
    "long": (f"Ce nom est trop long : {LONGUEUR_MAX_NOM_EPHEMERE} caractères "
             "au plus. Gardez le nom du jeu seulement."),
}


def est_code_ephemere(code: str | None) -> bool:
    """
    Vrai si `code` est EXACTEMENT un code éphémère imprimé : « X » majuscule
    suivi de deux chiffres, de X01 à X99.

    INVARIANT (préparé pour le lot comptoir-8b) : seule la forme exacte du
    code IMPRIMÉ est éphémère. Ni « X1 », ni « x01 », ni un code renommé en
    fin d'événement (« X01-… ») ne le sont. Le renommage de fin d'événement
    donnera à la boîte un code de forme différente : elle cessera alors
    d'être éphémère, et le code imprimé redeviendra vierge. Une forme
    approchée tapée au clavier se ramène au code exact par
    `code_ephemere_saisi`, jamais par cette fonction.
    """
    m = _FORME_EPHEMERE.fullmatch(code or "")
    return bool(m) and EPHEMERE_MIN <= int(m.group(1)) <= EPHEMERE_MAX


def code_ephemere(numero: int) -> str:
    """Le code imprimé du numéro `numero` (1 → « X01 ») ; ValueError hors bornes."""
    if not EPHEMERE_MIN <= numero <= EPHEMERE_MAX:
        raise ValueError(f"Numéro éphémère hors bornes : {numero}")
    return f"{PREFIXE_EPHEMERE}{numero:02d}"


def code_ephemere_saisi(code: str | None) -> str | None:
    """
    Le code éphémère EXACT que désigne une saisie au clavier, ou None.

    Même rapprochement que pour toute boîte (`cle_saisie`) : « x1 », « X 01 »
    et « X001 » désignent X01. Sert à la saisie manuelle (code encore
    vierge, que `resoudre_code_saisi` ne trouve pas en base) et à l'import,
    qui met de côté toute ligne dont le code SE LIT comme un code éphémère.
    Aucun code du catalogue ne peut s'y rapprocher : chiffres seuls, « A… »
    et « E… » ne commencent pas par « X » une fois normalisés.
    """
    m = _CLE_EPHEMERE.fullmatch(cle_saisie(code or ""))
    if not m or not EPHEMERE_MIN <= int(m.group(1)) <= EPHEMERE_MAX:
        return None
    return code_ephemere(int(m.group(1)))


def condition_non_ephemere(alias: str = "e") -> str:
    """
    Fragment SQL : la boîte `alias` n'est PAS éphémère. Même forme que
    `est_code_ephemere` (GLOB est sensible à la casse) ; un test vérifie
    qu'ils s'accordent. Sert à l'export du catalogue et aux étiquettes en
    lot, qui décrivent le parc permanent.
    """
    return (f"NOT ({alias}.id_exemplaire GLOB '{PREFIXE_EPHEMERE}[0-9][0-9]' "
            f"AND {alias}.id_exemplaire <> '{PREFIXE_EPHEMERE}00')")


class NomEphemereRefuse(ValueError):
    """Nom refusé au comptoir ; `raison` est une clé de `MESSAGES_NOM_EPHEMERE`."""

    def __init__(self, raison: str):
        super().__init__(MESSAGES_NOM_EPHEMERE[raison])
        self.raison = raison


def valider_nom_ephemere(nom: str | None) -> str:
    """
    Le nom nettoyé (`nettoyer_nom`), ou `NomEphemereRefuse`. Un nom sans
    lettre ni chiffre (« ??? ») n'a pas de référence (`slug_titre` vide) :
    refusé comme un nom vide.
    """
    nom = nettoyer_nom(nom)
    if not nom or not slug_titre(nom):
        raise NomEphemereRefuse("vide")
    if len(nom) > LONGUEUR_MAX_NOM_EPHEMERE:
        raise NomEphemereRefuse("long")
    return nom


def noms_pour_suggestions(conn: sqlite3.Connection) -> list[str]:
    """
    Les noms du catalogue proposés sous le champ « Nom du jeu » (`datalist`),
    dans l'ordre alphabétique, sans doublon. Choisir une suggestion donne la
    référence du titre existant (`slug_titre`), donc la boîte le rejoint.
    """
    return list(dict.fromkeys(
        r[0] for r in conn.execute("SELECT nom FROM titres ORDER BY nom COLLATE NOCASE")))


def _titre_ou_creer(conn: sqlite3.Connection, nom: str) -> tuple[dict, bool]:
    """
    Le titre de référence `slug_titre(nom)`, créé s'il n'existe pas — NOM
    SEUL, sans catégorie ni autre champ. Un titre existant n'est JAMAIS
    modifié (à la différence de `creer_jeu`, qui fait un UPSERT : le comptoir
    ne doit pas pouvoir réécrire une fiche du catalogue).

    Returns:
        (titre, créé ?)
    """
    ref = slug_titre(nom)
    titre = get_titre(conn, ref)
    if titre is not None:
        return titre, False
    conn.execute("INSERT INTO titres (reference_titre, nom) VALUES (?, ?)", (ref, nom))
    return get_titre(conn, ref), True


def nommer_code_ephemere(conn: sqlite3.Connection, code: str, nom: str) -> dict:
    """
    Nomme un QR éphémère vierge : crée la boîte `code` dans le titre du nom
    donné (existant, ou créé nom seul), en UNE transaction.

    Ne jamais bloquer : si la boîte existe déjà (un autre bénévole l'a nommée
    une fraction de seconde plus tôt, ou le formulaire est parti deux fois),
    rien n'est écrit et le résultat le dit (`deja_nomme`), avec le nom en
    base ; la route mène alors à la page de prêt de la boîte.

    Raises:
        ValueError: `code` n'est pas un code éphémère (URL forgée).
        NomEphemereRefuse: nom vide ou trop long (rien n'est écrit).

    Returns:
        {"deja_nomme", "titre_nouveau", "reference_titre", "nom"}.
    """
    if not est_code_ephemere(code):
        raise ValueError(f"Pas un code éphémère : {code}")
    nom = valider_nom_ephemere(nom)
    with transaction(conn):
        existante = conn.execute(
            "SELECT t.reference_titre, t.nom FROM exemplaires e "
            "JOIN titres t ON t.reference_titre = e.reference_titre "
            "WHERE e.id_exemplaire = ?", (code,)).fetchone()
        if existante is not None:
            return {"deja_nomme": True, "titre_nouveau": False,
                    "reference_titre": existante["reference_titre"],
                    "nom": existante["nom"],
                    "meme_titre": existante["reference_titre"] == slug_titre(nom)}
        titre, cree = _titre_ou_creer(conn, nom)
        # `entree_le` (lot comptoir-8b) : la boîte n'était pas au parc avant
        # ce jour ; une période passée ne la comptera pas.
        conn.execute(
            "INSERT INTO exemplaires (id_exemplaire, reference_titre, entree_le) "
            "VALUES (?, ?, ?)",
            (code, titre["reference_titre"], maintenant()))
    return {"deja_nomme": False, "titre_nouveau": cree,
            "reference_titre": titre["reference_titre"], "nom": titre["nom"],
            "meme_titre": True}


def nom_ephemere_corrigeable(conn: sqlite3.Connection, code: str, *,
                             par_le_bureau: bool = False) -> bool:
    """
    Le nom d'une boîte éphémère non retirée se corrige AU COMPTOIR tant
    qu'elle n'a jamais été sortie (aucun prêt, quel qu'en soit le motif) ;
    au-delà, par le BUREAU seulement (bureau ou administrateur connecté :
    `par_le_bureau` reçoit `admin_auth.bureau_ou_admin`), au même écran. Pourquoi pas le rattachement de la fiche d'administration :
    `rattacher_exemplaires` y déplace TOUTES les boîtes d'un jeu, et une
    boîte éphémère rattachée par erreur à un jeu du catalogue n'en sortirait
    qu'avec les boîtes de ce jeu.
    """
    if not est_code_ephemere(code):
        return False
    ligne = conn.execute(
        "SELECT retiree_le, EXISTS (SELECT 1 FROM prets p WHERE p.id_exemplaire = e.id_exemplaire) "
        "FROM exemplaires e WHERE e.id_exemplaire = ?", (code,)).fetchone()
    return (ligne is not None and ligne[0] is None
            and (par_le_bureau or not ligne[1]))


def corriger_nom_ephemere(conn: sqlite3.Connection, code: str, nom: str, *,
                          par_le_bureau: bool = False) -> dict:
    """
    Corrige le nom d'une boîte éphémère, en UNE transaction — jamais sortie,
    ou à toute heure par le bureau (`nom_ephemere_corrigeable`). Ses prêts la
    suivent dans son nouveau jeu, comme dans un rattachement.

    - nouveau nom d'un AUTRE titre (existant, ou créé nom seul) : la boîte le
      rejoint ; le titre quitté, s'il n'a plus aucune boîte, est supprimé
      (comme le jeu vidé d'un rattachement), et les catégories orphelines
      purgées ;
    - même référence (« catane » → « Catane ») : le nom du titre est réécrit
      seulement si cette boîte est sa SEULE boîte — un titre du catalogue
      n'est jamais renommé depuis le comptoir.

    Ne jamais bloquer : une boîte devenue non corrigeable entre l'affichage
    et l'envoi (prêtée entre-temps) n'est pas modifiée ; `refus` le dit.

    Raises:
        NomEphemereRefuse: nom vide ou trop long (rien n'est écrit).

    Returns:
        {"refus": None|"non_corrigeable", "ancien_nom", "nom",
         "titre_nouveau", "titre_supprime", "change"}.
    """
    nom = valider_nom_ephemere(nom)
    with transaction(conn):
        ancien = conn.execute(
            "SELECT t.reference_titre, t.nom FROM exemplaires e "
            "JOIN titres t ON t.reference_titre = e.reference_titre "
            "WHERE e.id_exemplaire = ?", (code,)).fetchone()
        if ancien is None or not nom_ephemere_corrigeable(
                conn, code, par_le_bureau=par_le_bureau):
            return {"refus": "non_corrigeable",
                    "ancien_nom": ancien["nom"] if ancien else None,
                    "nom": ancien["nom"] if ancien else None,
                    "titre_nouveau": False, "titre_supprime": False, "change": False}
        ancienne_ref = ancien["reference_titre"]
        seule_boite = conn.execute(
            "SELECT COUNT(*) FROM exemplaires WHERE reference_titre = ?",
            (ancienne_ref,)).fetchone()[0] == 1
        resultat = {"refus": None, "ancien_nom": ancien["nom"], "nom": ancien["nom"],
                    "titre_nouveau": False, "titre_supprime": False, "change": False}
        if slug_titre(nom) == ancienne_ref:
            if seule_boite and nom != ancien["nom"]:
                conn.execute("UPDATE titres SET nom = ? WHERE reference_titre = ?",
                             (nom, ancienne_ref))
                resultat.update(nom=nom, change=True)
            return resultat
        titre, cree = _titre_ou_creer(conn, nom)
        conn.execute("UPDATE exemplaires SET reference_titre = ? WHERE id_exemplaire = ?",
                     (titre["reference_titre"], code))
        if seule_boite:
            conn.execute("DELETE FROM titres WHERE reference_titre = ?", (ancienne_ref,))
            purger_categories_orphelines(conn)
        resultat.update(nom=titre["nom"], titre_nouveau=cree,
                        titre_supprime=seule_boite, change=True)
    return resultat


def codes_ephemeres_nommes(conn: sqlite3.Connection) -> list[str]:
    """Les codes éphémères qui portent une boîte en base, dans l'ordre."""
    return sorted(r[0] for r in conn.execute(
        "SELECT id_exemplaire FROM exemplaires WHERE id_exemplaire LIKE ?",
        (PREFIXE_EPHEMERE + "%",)) if est_code_ephemere(r[0]))


def lister_exemplaires_du_titre(conn: sqlite3.Connection,
                                reference_titre: str) -> list[dict]:
    """
    Liste les exemplaires d'un titre avec leur état (pour la fiche admin).

    Inclut les deux colonnes de rangement BRUTES (docs/conception-rangement.md
    §4.c) : `emplacement_evenement` (texte, tel quel) et `emplacement_local_id`
    + son nom résolu `emplacement_local_nom` (via jointure, qui fonctionne même
    si l'emplacement a été archivé depuis — la fiche admin doit continuer à
    l'afficher, §5). `emplacement_local_actif` distingue ce cas.

    Les boîtes RETIRÉES y sont, marquées (lot comptoir-6) : `retiree_le`
    (None au parc), `retiree_le_txt` (« JJ/MM/AAAA », heure locale) et
    `motif_retrait_txt` (libellé de `MOTIFS_RETRAIT`, vide sans motif).

    Returns:
        Liste de dicts {id_exemplaire, sorti(bool), emplacement_evenement,
        emplacement_local_id, emplacement_local_nom, emplacement_local_actif,
        retiree_le, retiree_le_txt, motif_retrait_txt}, triée par id.
    """
    rows = conn.execute(
        "SELECT x.id_exemplaire, x.emplacement_evenement, x.emplacement_local_id, "
        "       er.nom AS emplacement_local_nom, er.actif AS emplacement_local_actif, "
        "       x.retiree_le, x.motif_retrait "
        "FROM exemplaires x "
        "LEFT JOIN emplacements_rangement er ON er.id_emplacement = x.emplacement_local_id "
        "WHERE x.reference_titre = ? "
        "ORDER BY x.id_exemplaire",
        (reference_titre,),
    ).fetchall()
    return [
        {
            "id_exemplaire": r["id_exemplaire"],
            "sorti": est_sorti(conn, r["id_exemplaire"]),
            "emplacement_evenement": r["emplacement_evenement"],
            "emplacement_local_id": r["emplacement_local_id"],
            "emplacement_local_nom": r["emplacement_local_nom"],
            "emplacement_local_actif": (
                bool(r["emplacement_local_actif"])
                if r["emplacement_local_actif"] is not None else None
            ),
            "retiree_le": r["retiree_le"],
            "retiree_le_txt": date_retrait_txt(r["retiree_le"]),
            "motif_retrait_txt": MOTIFS_RETRAIT.get(r["motif_retrait"] or "", ""),
        }
        for r in rows
    ]


# ===========================================================================
# RETIRER UNE BOÎTE DU PARC (série comptoir, lot 6)
#
# Retirer, JAMAIS supprimer : une boîte a un historique, ses prêts, qui la
# référencent par une clé étrangère sans cascade. La supprimer effacerait des
# prêts déjà comptés dans un bilan publié. Retirée, elle disparaît du
# catalogue, du rangement et des étiquettes, ne peut plus être prêtée ni
# sortie pour un tournoi ou une démo (`preter`, `sortir_sans_pochette` et le
# transfert le refusent, pas seulement l'écran), et son QR dit « boîte retirée ». Son code
# reste pris : c'est la clé de ses prêts.
#
# Rien de personnel : une date, et un motif choisi dans une liste FERMÉE —
# jamais de texte libre (décision de Simon, 2026-11-18).
# ===========================================================================

# Motifs d'un retrait : code stocké -> libellé affiché. Ajouter un motif ne
# demande aucune migration (pas de CHECK en base, voir app/db.py).
#
# `passage` (lot comptoir-8b) n'est posé QUE par la libération des QR
# éphémères (`liberer_code_ephemere`) : il dit « jeu de passage, reparti ».
# Il n'est pas proposé au retrait ordinaire (`MOTIFS_RETRAIT_PROPOSES`), où il
# n'aurait aucun sens pour une boîte du parc permanent ; il s'affiche, lui,
# partout où un motif se lit (fiche d'administration, journal).
MOTIF_PASSAGE = "passage"
MOTIFS_RETRAIT = {
    "perdue": "Perdue",
    "abimee": "Abîmée",
    "donnee": "Donnée ou vendue",
    "autre": "Autre",
    MOTIF_PASSAGE: "Jeu de passage, reparti",
}
# Ceux que propose le formulaire « Retirer » et qu'accepte `retirer_exemplaire`.
MOTIFS_RETRAIT_PROPOSES = {code: libelle for code, libelle in MOTIFS_RETRAIT.items()
                           if code != MOTIF_PASSAGE}


class BoiteRetiree(Exception):
    """
    Une écriture de prêt vise une boîte retirée du parc. Levée SOUS la
    transaction, qui revient donc en arrière : rien n'est écrit. Les routes de
    prêt la traduisent en message (`routes/pret.py::_sans_conflit`), jamais
    en erreur brute.
    """

    def __init__(self, id_exemplaire: str):
        super().__init__(id_exemplaire)
        self.id_exemplaire = id_exemplaire


def date_retrait_txt(retiree_le: str | None) -> str:
    """« JJ/MM/AAAA » (heure locale) d'un retrait, ou « » au parc."""
    return format_local(retiree_le)[:10] if retiree_le else ""


def est_retiree(conn: sqlite3.Connection, id_exemplaire: str) -> bool:
    """Vrai si la boîte existe et est retirée du parc."""
    row = conn.execute(
        "SELECT retiree_le FROM exemplaires WHERE id_exemplaire = ?",
        (id_exemplaire,)).fetchone()
    return bool(row and row[0])


def _refuser_si_retiree(conn: sqlite3.Connection, id_exemplaire: str) -> None:
    """Lève `BoiteRetiree` si la boîte est retirée. À appeler sous transaction."""
    if est_retiree(conn, id_exemplaire):
        raise BoiteRetiree(id_exemplaire)


def retirer_exemplaire(conn: sqlite3.Connection, id_exemplaire: str,
                       motif: str | None = None) -> dict:
    """
    Retire une boîte du parc, sous `transaction` (lecture de l'état et
    écriture indivisibles : un prêt ne peut pas s'intercaler).

    Refus, sans rien écrire :
    - `inconnue` : aucun exemplaire ne porte ce code ;
    - `sortie` : un prêt (ou une sortie tournoi) est en cours. La boîte est
      dehors : on la rend d'abord, ou on attend la clôture. On ne clôt jamais
      un prêt en silence depuis l'administration.
    Une boîte DÉJÀ retirée (double envoi de la confirmation) n'est pas un
    refus : `deja_retiree`, rien ne change, la date du premier retrait reste.

    Un motif inconnu (formulaire forgé) est enregistré comme « sans motif »
    plutôt que refusé : le geste n'est jamais bloqué pour un détail. Le motif
    `passage`, réservé à la libération des QR éphémères, est traité de même.

    Returns:
        {"statut": "retiree" | "deja_retiree" | "sortie" | "inconnue",
         "reference_titre": str | None, "motif": code | None,
         "retiree_le": iso | None}
    """
    code_motif = motif if motif in MOTIFS_RETRAIT_PROPOSES else None
    with transaction(conn):
        row = conn.execute(
            "SELECT reference_titre, retiree_le, motif_retrait FROM exemplaires "
            "WHERE id_exemplaire = ?", (id_exemplaire,)).fetchone()
        if row is None:
            return {"statut": "inconnue", "reference_titre": None,
                    "motif": None, "retiree_le": None}
        ref = row["reference_titre"]
        if row["retiree_le"]:
            return {"statut": "deja_retiree", "reference_titre": ref,
                    "motif": row["motif_retrait"], "retiree_le": row["retiree_le"]}
        if pret_en_cours(conn, id_exemplaire) is not None:
            return {"statut": "sortie", "reference_titre": ref,
                    "motif": None, "retiree_le": None}
        instant = maintenant()
        conn.execute(
            "UPDATE exemplaires SET retiree_le = ?, motif_retrait = ? "
            "WHERE id_exemplaire = ?", (instant, code_motif, id_exemplaire))
    return {"statut": "retiree", "reference_titre": ref, "motif": code_motif,
            "retiree_le": instant}


def remettre_en_service(conn: sqlite3.Connection, id_exemplaire: str) -> dict:
    """
    Annule le retrait d'une boîte : elle revient au parc, au catalogue, et se
    prête de nouveau. La date et le motif du retrait sont effacés : la
    colonne ne garde que le DERNIER retrait (une boîte retirée puis remise en
    service compte donc dans toutes les périodes, comme si elle n'était
    jamais partie — limite assumée, écrite au compte rendu du lot).

    Returns:
        {"statut": "remise" | "deja_au_parc" | "inconnue",
         "reference_titre": str | None}
    """
    with transaction(conn):
        row = conn.execute(
            "SELECT reference_titre, retiree_le FROM exemplaires "
            "WHERE id_exemplaire = ?", (id_exemplaire,)).fetchone()
        if row is None:
            return {"statut": "inconnue", "reference_titre": None}
        if not row["retiree_le"]:
            return {"statut": "deja_au_parc", "reference_titre": row["reference_titre"]}
        conn.execute(
            "UPDATE exemplaires SET retiree_le = NULL, motif_retrait = NULL "
            "WHERE id_exemplaire = ?", (id_exemplaire,))
    return {"statut": "remise", "reference_titre": row["reference_titre"]}


# ===========================================================================
# LIBÉRER LES QR ÉPHÉMÈRES (série comptoir, lot 8b) — docs/conception-jeux-ephemeres.md §7
#
# En fin d'événement, le jeu de passage repart et la feuille de QR doit
# resservir. La boîte nommée PREND UN AUTRE CODE (`code_libere` : « X01 » →
# « X01-2026 »), garde ses prêts et ses signalements, et est RETIRÉE du parc
# (motif `passage`) ; le code imprimé redevient vierge.
#
# EXCEPTION ASSUMÉE à « un code de boîte ne change jamais »
# (docs/specification.md §3.1), limitée aux codes de forme éphémère : leur QR
# n'a jamais désigné un objet durable. `liberer_code_ephemere` refuse tout
# autre code.
#
# Les clés étrangères de `prets` et `signalements` n'ont pas de cascade
# (`ON UPDATE NO ACTION`, `foreign_keys = ON`) : la boîte est recopiée sous
# son nouveau code, ses lignes repointées, puis l'ancienne supprimée, en UNE
# transaction. Aucune autre table, dans aucune des trois bases, ne porte un
# code de boîte (relevé par `PRAGMA foreign_key_list` et `table_info`, CR 8a
# et 8b). Le journal, lui, garde ses lignes : un code réemployé y désigne deux
# boîtes successives, on ne le réécrit pas.
# ===========================================================================
def annee_locale() -> int:
    """L'année en cours, à l'heure de l'événement (`FUSEAU_LOCAL`)."""
    return datetime.now(FUSEAU_LOCAL).year


def code_libere(conn: sqlite3.Connection, code: str, annee: int) -> str:
    """
    Le code que prend la boîte du QR éphémère `code` quand on le libère :
    « X01-2026 » ; « X01-2026-2 », « -3 »… si la clé de saisie est déjà prise
    (deux libérations du même QR la même année). SEUL DOMICILE de ce code.

    Pourquoi cette forme : le bureau la lit (« c'était le X01 de 2026 ») ; elle
    n'est jamais éphémère (`est_code_ephemere` : forme exacte `X` + deux
    chiffres) et ne s'y rapproche pas à la saisie (`cle_saisie` donne
    « X1-2026 », que `code_ephemere_saisi` ne lit pas) ; `prochain_id_exemplaire`
    ne fabrique que des « A… ». La collision se teste sur la CLÉ DE SAISIE et
    non sur le code exact : deux codes de même clé rendraient la saisie au
    clavier ambiguë (`resoudre_code_saisi`).
    """
    pris = {cle_saisie(r[0]) for r in conn.execute("SELECT id_exemplaire FROM exemplaires")}
    candidat, n = f"{code}-{annee}", 1
    while cle_saisie(candidat) in pris:
        n += 1
        candidat = f"{code}-{annee}-{n}"
    return candidat


def liberer_code_ephemere(conn: sqlite3.Connection, code: str, *,
                          annee: int | None = None) -> dict:
    """
    Libère UN QR éphémère, en UNE transaction (`transaction`) : la boîte
    prend son code libéré (`code_libere`), ses prêts et ses signalements la
    suivent, elle est retirée du parc (motif `passage`), et `code` redevient
    vierge.

    1. relire la boîte ; ne rien écrire si `code` n'a pas la forme
       éphémère, s'il est vierge, ou si la boîte est sortie (`pret_en_cours`) ;
    2. recopier la ligne sous le nouveau code, TOUTES colonnes (lues sur le
       schéma par `PRAGMA table_info`, jamais énumérées à la main) ;
    3. repointer `prets` et `signalements` ;
    4. supprimer l'ancienne ligne ;
    5. retirer la nouvelle : maintenant, motif `passage`. Une boîte déjà
       retirée (perdue pendant l'événement…) garde sa date et son motif.
    Une erreur à n'importe quelle étape annule tout : aucune ligne n'a bougé.

    Ne jamais bloquer : un code vierge (formulaire envoyé deux fois, wifi
    lent) n'est pas une erreur, rien n'est à faire (`vierge`).

    Returns:
        {"statut": "liberee" | "vierge" | "sortie" | "non_ephemere",
         "code", "nouveau_code" (None sauf « liberee »),
         "reference_titre", "nom" (None si vierge ou non éphémère)}
    """
    resultat = {"statut": "non_ephemere", "code": code, "nouveau_code": None,
                "reference_titre": None, "nom": None}
    if not est_code_ephemere(code):
        return resultat
    annee = annee or annee_locale()
    with transaction(conn):
        boite = conn.execute(
            "SELECT e.reference_titre, e.retiree_le, t.nom FROM exemplaires e "
            "JOIN titres t ON t.reference_titre = e.reference_titre "
            "WHERE e.id_exemplaire = ?", (code,)).fetchone()
        if boite is None:
            return {**resultat, "statut": "vierge"}
        resultat.update(reference_titre=boite["reference_titre"], nom=boite["nom"])
        if pret_en_cours(conn, code) is not None:
            return {**resultat, "statut": "sortie"}
        nouveau = code_libere(conn, code, annee)
        colonnes = [r[1] for r in conn.execute("PRAGMA table_info(exemplaires)")]
        lues = ", ".join("?" if c == "id_exemplaire" else c for c in colonnes)
        conn.execute(
            f"INSERT INTO exemplaires ({', '.join(colonnes)}) "
            f"SELECT {lues} FROM exemplaires WHERE id_exemplaire = ?", (nouveau, code))
        for table in TABLES_CODE_DE_BOITE:
            conn.execute(f"UPDATE {table} SET id_exemplaire = ? WHERE id_exemplaire = ?",
                         (nouveau, code))
        conn.execute("DELETE FROM exemplaires WHERE id_exemplaire = ?", (code,))
        if not boite["retiree_le"]:
            conn.execute(
                "UPDATE exemplaires SET retiree_le = ?, motif_retrait = ? "
                "WHERE id_exemplaire = ?", (maintenant(), MOTIF_PASSAGE, nouveau))
    return {**resultat, "statut": "liberee", "nouveau_code": nouveau}


# Les tables qui référencent `exemplaires.id_exemplaire` (sans cascade). Un
# test compare cette liste à `PRAGMA foreign_key_list` de toutes les tables :
# une table nouvelle qui pointe une boîte fera échouer la libération en test,
# pas en production.
TABLES_CODE_DE_BOITE = ("prets", "signalements", "rendez_vous_jeux_joues",
                        "sorties_valise_contenu")


def apercu_liberation(conn: sqlite3.Connection, *,
                      annee: int | None = None) -> list[dict]:
    """
    L'écran de confirmation : chaque QR éphémère nommé, dans l'ordre, avec ce
    que la libération en ferait. Une LECTURE.

    Returns:
        [{"code", "nom", "nouveau_code", "sortie" (bool), "retiree_le_txt"}]
    """
    annee = annee or annee_locale()
    lignes = []
    for code in codes_ephemeres_nommes(conn):
        boite = conn.execute(
            "SELECT t.nom, e.retiree_le FROM exemplaires e "
            "JOIN titres t ON t.reference_titre = e.reference_titre "
            "WHERE e.id_exemplaire = ?", (code,)).fetchone()
        lignes.append({"code": code, "nom": boite["nom"],
                       "nouveau_code": code_libere(conn, code, annee),
                       "sortie": est_sorti(conn, code),
                       "retiree_le_txt": date_retrait_txt(boite["retiree_le"])})
    return lignes


def premiere_boite_au_parc(conn: sqlite3.Connection, reference_titre: str) -> str | None:
    """Le plus petit code des boîtes au parc d'un jeu, ou None s'il n'en a plus."""
    row = conn.execute(
        f"SELECT MIN(e.id_exemplaire) FROM exemplaires e "
        f"WHERE e.reference_titre = ? AND {condition_au_parc('e')}",
        (reference_titre,)).fetchone()
    return row[0] if row else None


# ===========================================================================
# FICHE D'UN JEU — correction à l'écran (série « fiche », lot 1)
#
# La fiche d'administration (/admin/jeu/<référence>) corrige les champs d'un
# titre existant. Trois règles tiennent tout le reste :
#
# - LE NOM CHANGE, LA RÉFÉRENCE JAMAIS. `reference_titre` est une clé stable :
#   elle n'est ni recalculée, ni modifiable. Le ré-import qui suit retrouve le
#   titre par la règle de `scripts/import_csv.py::resoudre_reference`.
# - UNE CASE VIDÉE EFFACE LA VALEUR. C'est le seul moyen de retirer une donnée
#   fausse ; une saisie illisible, elle, est REFUSÉE et jamais transformée en
#   vide sans le dire.
# - UN ENREGISTREMENT SANS CHANGEMENT N'ÉCRIT RIEN.
# ===========================================================================
# Les colonnes de `titres` que l'éditeur corrige ET que l'import écrase, avec
# leur libellé (celui de l'écran, repris dans le message d'import qui signale
# une correction défaite). La date d'achat n'y est pas : elle s'agrège depuis
# les exemplaires à l'import, l'écran ne la corrige pas.
CHAMPS_FICHE: dict[str, str] = {
    "nom": "Nom du jeu",
    "type_jeu": "Type",
    "categorie": "Catégorie",
    "nb_joueurs_min": "Joueurs minimum",
    "nb_joueurs_max": "Joueurs maximum",
    "duree_min": "Durée (minutes)",
    "age_min": "Âge minimum",
    "editeur": "Éditeur",
    "auteur": "Auteur",
    "annee_edition": "Année d'édition",
    "descriptif": "Descriptif",
}

# Les deux types que proposent les écrans. La base peut en porter un autre,
# venu du tableur : il reste alors proposé et sélectionné (voir
# `lire_saisie_fiche`), jamais écrasé par un simple enregistrement.
TYPES_JEU = ("Jeu", "Extension")

# Bornes des champs numériques, (min, max). Celles de l'année sont celles que
# l'import sait relire (`scripts/import_csv.py::parse_annee` ne reconnaît que
# 19xx et 20xx) : une année acceptée ici et perdue au ré-import suivant ferait
# mentir l'aller-retour export → import. Zéro joueur ou zéro minute ne disent
# rien : la case vide est là pour « je ne sais pas ». Un âge de 0, lui, a un
# sens (« dès la naissance ») et l'écran de création l'accepte déjà.
BORNES_FICHE: dict[str, tuple[int, int]] = {
    "nb_joueurs_min": (1, 999),
    "nb_joueurs_max": (1, 999),
    "duree_min": (1, 9999),
    "age_min": (0, 99),
    "annee_edition": (1900, 2099),
}

# Longueurs maximales. Le plus long descriptif du catalogue réel fait
# 1 759 caractères (mesuré au lot fiche-1) : 5 000 laissent de la marge, et
# arrêtent un collage accidentel de toute une page.
LONGUEUR_NOM_JEU = 200
LONGUEUR_TEXTE_FICHE = 200
LONGUEUR_DESCRIPTIF = 5000


def _lire_entier_fiche(saisie: str, champ: str) -> tuple[int | None, str | None]:
    """(valeur, None) pour une saisie lisible ou vide, (None, message) sinon."""
    valeur = (saisie or "").strip()
    if not valeur:
        return None, None
    bas, haut = BORNES_FICHE[champ]
    if not re.fullmatch(r"-?[0-9]+", valeur):
        return None, (f"« {valeur[:40]} » n'est pas un nombre : tapez seulement "
                      "des chiffres, ou videz la case pour effacer la valeur.")
    nombre = int(valeur)
    if not bas <= nombre <= haut:
        return None, (f"Tapez un nombre entre {bas} et {haut}, ou videz la case "
                      "si vous ne savez pas.")
    return nombre, None


def _lire_texte_fiche(saisie: str, longueur: int) -> tuple[str | None, str | None]:
    valeur = (saisie or "").strip()
    if len(valeur) > longueur:
        return None, (f"Ce texte fait {len(valeur)} caractères : {longueur} au "
                      "plus.")
    return (valeur or None), None


def lire_saisie_fiche(saisie: dict, type_actuel: str | None = None
                      ) -> tuple[dict, dict[str, str]]:
    """
    Lit le formulaire de la fiche d'un jeu.

    Args:
        saisie: les champs du formulaire, tels que reçus (chaînes) — les clés
            de `CHAMPS_FICHE` (`categorie` déjà composée par la route), plus
            `bgg` (numéro ou adresse BoardGameGeek, ou la valeur réservée
            « pas sur BGG ») et `categorie_ajout` (le champ « Ajouter une
            catégorie », seulement borné ici).
        type_actuel: le type en base, accepté même hors de `TYPES_JEU`.

    Returns:
        (valeurs, erreurs). `valeurs` porte une valeur par colonne de
        `CHAMPS_FICHE`, plus `bgg_id` et `bgg_absent` (0 ou 1) ; une case
        vide vaut None. `erreurs`
        associe à chaque champ refusé un message à afficher sous le champ ;
        vide si tout est lisible. Dès qu'il y a une erreur, l'appelant
        n'écrit RIEN et réaffiche la saisie telle quelle.
    """
    def champ(nom):
        return saisie.get(nom) or ""

    valeurs: dict = {}
    erreurs: dict[str, str] = {}

    nom = nettoyer_nom(champ("nom"))
    if not nom:
        erreurs["nom"] = "Le nom est obligatoire."
    elif len(nom) > LONGUEUR_NOM_JEU:
        erreurs["nom"] = f"Ce nom fait {len(nom)} caractères : {LONGUEUR_NOM_JEU} au plus."
    valeurs["nom"] = nom

    type_jeu = champ("type_jeu").strip()
    if type_jeu and type_jeu not in TYPES_JEU and type_jeu != type_actuel:
        erreurs["type_jeu"] = "Choisissez un type dans la liste."
    valeurs["type_jeu"] = type_jeu or None

    for nom_champ in ("editeur", "auteur"):
        valeurs[nom_champ], erreur = _lire_texte_fiche(champ(nom_champ),
                                                       LONGUEUR_TEXTE_FICHE)
        if erreur:
            erreurs[nom_champ] = erreur

    # Catégories (lot categories-2) : `categorie` est la case que la route a
    # COMPOSÉE des cases cochées et du champ « Ajouter une catégorie »
    # (`categories_jeu.composer`). La borne de 200 caractères ne porte plus
    # que sur ce que le bureau TAPE, le champ « Ajouter » : cocher toutes les
    # cases ne doit pas produire un refus, et chaque catégorie est déjà
    # bornée par le découpage (`categories_jeu.LONGUEUR_CATEGORIE`).
    valeurs["categorie"] = champ("categorie").strip() or None
    _, erreur = _lire_texte_fiche(champ("categorie_ajout"), LONGUEUR_TEXTE_FICHE)
    if erreur:
        erreurs["categorie_ajout"] = erreur

    # Un descriptif tapé dans un navigateur arrive en fins de ligne Windows
    # (\r\n) : normalisées, pour que le ré-import du fichier exporté relise
    # exactement la même chaîne.
    descriptif = champ("descriptif").replace("\r\n", "\n").replace("\r", "\n")
    valeurs["descriptif"], erreur = _lire_texte_fiche(descriptif, LONGUEUR_DESCRIPTIF)
    if erreur:
        erreurs["descriptif"] = erreur

    for nom_champ in BORNES_FICHE:
        valeurs[nom_champ], erreur = _lire_entier_fiche(champ(nom_champ), nom_champ)
        if erreur:
            erreurs[nom_champ] = erreur

    # Les deux bornes de joueurs voyagent ensemble. Une borne seule ne
    # survivrait pas à l'aller-retour export → import (l'export écrit « 2 »,
    # l'import relit « 2 joueurs exactement ») : on demande l'autre.
    jmin, jmax = valeurs["nb_joueurs_min"], valeurs["nb_joueurs_max"]
    if "nb_joueurs_min" not in erreurs and "nb_joueurs_max" not in erreurs:
        if jmin is not None and jmax is not None and jmin > jmax:
            erreurs["nb_joueurs_max"] = (
                f"Le maximum ({jmax}) est plus petit que le minimum ({jmin}).")
        elif jmin is not None and jmax is None:
            erreurs["nb_joueurs_max"] = (
                "Indiquez aussi le maximum : le même nombre si le jeu se joue "
                "à un nombre fixe de joueurs, ou videz les deux cases.")
        elif jmax is not None and jmin is None:
            erreurs["nb_joueurs_min"] = (
                "Indiquez aussi le minimum : le même nombre si le jeu se joue "
                "à un nombre fixe de joueurs, ou videz les deux cases.")

    bgg_saisie = champ("bgg").strip()
    # « pas sur BGG » : la marque, sans identifiant (même règle qu'à l'import).
    valeurs["bgg_absent"] = 1 if bgg.est_pas_sur_bgg(bgg_saisie) else 0
    valeurs["bgg_id"] = (bgg.lire_identifiant(bgg_saisie)
                         if bgg_saisie and not valeurs["bgg_absent"] else None)
    if bgg_saisie and not valeurs["bgg_absent"] and valeurs["bgg_id"] is None:
        erreurs["bgg"] = ("Collez le numéro de la fiche, ou l'adresse de sa page "
                          "(boardgamegeek.com/boardgame/…), ou écrivez "
                          f"« {bgg.PAS_SUR_BGG} ».")

    return valeurs, erreurs


def modifier_titre(conn: sqlite3.Connection, reference_titre: str,
                   valeurs: dict) -> dict | None:
    """
    Écrit les corrections de la fiche d'un jeu — seulement ce qui a changé.

    SEUL CHEMIN D'ÉCRITURE de l'identifiant BGG et de la marque « pas sur
    BGG » : l'éditeur, « C'est ce jeu » et « Ce jeu n'est pas sur BGG » y
    passent tous (lot fiche-3), avec la même règle — un jeu relié ne garde
    jamais la marque (la contrainte de `titres.bgg_absent` le refuserait).

    `reference_titre` ne bouge jamais, même quand le nom change. `modifie_le`
    est posé quand une colonne de `CHAMPS_FICHE` a réellement changé : ce sont
    celles que l'import écrase, et la date sert à dire qu'un fichier plus ancien
    les défait. Un identifiant BGG ou une marque seuls ne la posent pas :
    l'import ne les efface jamais (`COALESCE`), il n'y a rien à protéger, et la
    poser ferait signaler à tort, au ré-import suivant, des écarts que l'écran
    n'a pas créés.

    Args:
        valeurs: lues par `lire_saisie_fiche`, sans erreur — ou seulement les
            colonnes à changer (`{"bgg_id": 13}`) : une colonne absente de
            `valeurs` n'est pas touchée.

    Returns:
        None si le titre est inconnu ; sinon {"changes": colonnes modifiées
        (liste vide si rien n'a changé — rien n'est alors écrit), "avant": le
        titre avant, "apres": le titre après}.
    """
    colonnes = (*CHAMPS_FICHE, "bgg_id", "bgg_absent")
    with transaction(conn):
        avant = get_titre(conn, reference_titre)
        if avant is None:
            return None
        nouvelles = {c: valeurs[c] for c in colonnes if c in valeurs}
        # La catégorie se compare sous sa forme CANONIQUE, ici et pas dans
        # `lire_saisie_fiche` : elle dépend du vocabulaire en base (« bluff »
        # tapé sur un parc qui porte « Bluff » s'écrit « Bluff »), lu dans la
        # même transaction que l'écriture. « cartes, ambiance » sur une fiche
        # « Cartes, Ambiance » ne change donc rien et n'écrit rien.
        if "categorie" in nouvelles:
            nouvelles["categorie"] = forme_canonique_categories(
                conn, nouvelles["categorie"])
        # Relié, donc pas « pas sur BGG » — y compris quand c'est l'identifiant
        # déjà en base qui empêche de poser la marque.
        if nouvelles.get("bgg_id", avant.get("bgg_id")) is not None:
            nouvelles["bgg_absent"] = 0
        changes = [c for c in nouvelles if avant.get(c) != nouvelles[c]]
        if changes:
            # Noms de colonnes tirés de `colonnes`, jamais de la requête. La
            # catégorie n'y est pas : `ecrire_categories_titre` l'écrit, avec
            # sa liaison.
            affectations = [f"{c} = :{c}" for c in changes if c != "categorie"]
            parametres = {c: nouvelles[c] for c in changes if c != "categorie"}
            if any(c in CHAMPS_FICHE for c in changes):
                affectations.append("modifie_le = :modifie_le")
                parametres["modifie_le"] = maintenant()
            conn.execute(
                f"UPDATE titres SET {', '.join(affectations)} "
                "WHERE reference_titre = :reference_titre",
                {**parametres, "reference_titre": reference_titre},
            )
            if "categorie" in changes:
                ecrire_categories_titre(conn, reference_titre,
                                        nouvelles["categorie"])
    apres = dict(avant, **{c: nouvelles[c] for c in changes})
    return {"changes": changes, "avant": avant, "apres": apres}


def effacer_lettres(conn: sqlite3.Connection, reference_titre: str) -> dict | None:
    """
    Efface les TROIS lettres de classement d'un titre, d'un coup.

    Jamais une seule : la règle « jamais de lettres partielles »
    (app/classement.py) vaut en base comme à l'impression. Aucune saisie de
    lettre n'existe à l'écran — elles viendront de la classification.

    Les lettres ne sont pas une colonne que l'import écrase : `modifie_le`
    n'est donc pas posé.

    Returns:
        None si le titre est inconnu ; sinon {"efface": bool (False si le
        titre n'en portait aucune — rien n'est alors écrit), "avant": le
        titre avant, "apres": le titre après}.
    """
    with transaction(conn):
        avant = get_titre(conn, reference_titre)
        if avant is None:
            return None
        efface = any(avant.get(c) is not None for c in classement.COLONNES_LETTRES)
        if efface:
            conn.execute(
                "UPDATE titres SET lettre_public = NULL, lettre_jeu = NULL, "
                "lettre_materiel = NULL WHERE reference_titre = ?",
                (reference_titre,))
    apres = dict(avant, **{c: None for c in classement.COLONNES_LETTRES})
    return {"efface": efface, "avant": avant, "apres": apres if efface else avant}


# ===========================================================================
# RATTACHER LES BOÎTES D'UN JEU À UN AUTRE JEU (série « fiche », lot 5)
#
# Un jeu saisi sous un nom fautif (« time line ») et renommé à l'écran garde sa
# référence (`TIME_LINE`) : ses boîtes ne rejoignent pas le « Timelines » déjà
# présent. Le geste qui répare : déplacer les boîtes d'un titre SOURCE vers un
# titre CIBLE existant. Seule `exemplaires.reference_titre` bouge ;
# `id_exemplaire` (le QR imprimé) jamais. Ce qui est attaché à la BOÎTE la
# suit sans rien réécrire : prêts (en cours compris), signalements, les deux
# emplacements de rangement. Ce qui est attaché au JEU reste au jeu.
#
# Le jeu vidé est SUPPRIMÉ (arbitrage de Simon, 2026-10-28) : le garder
# fabriquerait un jeu fantôme vers lequel un ancien fichier d'import renverrait
# les boîtes. Avant la suppression, ses valeurs complètent les cases VIDES de
# la cible — la cible garde toujours les siennes.
#
# `modifie_le` est posé sur la cible : un fichier d'import antérieur, qui
# rendrait les boîtes à leur ancien nom, est alors signalé par
# `scripts/import_csv.py::corrections_defaites` (une boîte quitte une fiche
# corrigée), sans changer la règle de l'import.
# ===========================================================================
# Ce que le jeu supprimé peut apporter à la cible, par code, avec son libellé
# (celui de l'écran). Les codes voyagent dans l'adresse de la fiche cible
# (`?repris=…`) : liste FERMÉE, un code inconnu est ignoré. Le nom n'y est
# pas : la cible garde le sien, toujours rempli.
CHAMPS_REPRIS_RATTACHEMENT: dict[str, str] = {
    **{c: l for c, l in CHAMPS_FICHE.items() if c != "nom"},
    "date_achat": "Date d'achat",
    "lettres": "Lettres de classement",
    "bgg_id": "Fiche BoardGameGeek",
}

# Les refus, par code. Le message est à la route (`MESSAGES_RATTACHEMENT`).
REFUS_RATTACHEMENT = ("source_inconnue", "cible_inconnue", "meme_jeu",
                      "sans_boite", "boite_etrangere")


def homonymes(conn: sqlite3.Connection, reference_titre: str) -> list[dict]:
    """
    Les AUTRES titres dont le nom a le même slug que celui de `reference_titre`
    (« Timelines », « timelines », « Timelinés ») : deux jeux pour le bureau,
    dont les boîtes sont comptées à part. Calculé à l'affichage de la fiche,
    en Python (le slug ne s'écrit pas en SQL) : quelques centaines de noms.

    Returns:
        [{reference_titre, nom, boites}], par nom puis référence ; [] pour un
        titre inconnu.
    """
    titre = get_titre(conn, reference_titre)
    if titre is None:
        return []
    cle = slug_titre(titre["nom"] or "")
    return [dict(r) for r in conn.execute(
        "SELECT t.reference_titre, t.nom, "
        "(SELECT COUNT(*) FROM exemplaires e "
        " WHERE e.reference_titre = t.reference_titre) AS boites "
        "FROM titres t WHERE t.reference_titre <> ? "
        "ORDER BY t.nom COLLATE NOCASE, t.reference_titre", (reference_titre,))
        if slug_titre(r["nom"] or "") == cle]


def _vide(valeur) -> bool:
    return valeur is None or valeur == ""


def preparer_rattachement(conn: sqlite3.Connection, source_ref: str,
                          cible_ref: str,
                          ids: Sequence[str] | None = None) -> dict:
    """
    Ce que ferait `rattacher_exemplaires`, SANS RIEN ÉCRIRE : sert l'écran de
    confirmation, et le service lui-même (dans sa transaction), pour que
    l'écran annonce exactement ce qui sera fait.

    `ids` : les boîtes à déplacer, toutes celles de la source si None. L'écran
    de ce lot ne propose que « toutes » ; la liste sert à un lot suivant.

    La complétion (cases vides de la cible) ne se calcule que si la source se
    vide, puisqu'elle précède sa suppression :
    - chaque colonne de la fiche, la date d'achat : reprise si la cible est
      vide et la source remplie ;
    - les joueurs minimum et maximum : chacun comme ci-dessus, mais aucun des
      deux n'est repris si le couple obtenu se contredisait (minimum au-dessus
      du maximum) ;
    - les catégories : celles de la source, si la cible n'en a aucune ;
    - les lettres de classement : les trois ensemble, si la cible n'en a
      aucune (jamais de lettres partielles, `app/classement.py`) ;
    - la fiche BGG : si la cible n'en a pas ET n'est pas marquée « pas sur
      BGG » (la contrainte de `titres.bgg_absent` refuserait les deux).
      La marque « pas sur BGG » de la source, elle, n'est jamais reprise :
      posée sur un nom fautif, elle dit seulement que BGG ne connaissait pas
      la faute.

    Returns:
        {"refus": code de `REFUS_RATTACHEMENT`} ; ou {"refus": None,
        "source", "cible" (les titres), "boites" (ids, triés), "sorties"
        (combien sont prêtées), "supprime" (la source se vide),
        "reprises" ({code: valeur}), "perdues" ([(libellé, valeur de la
        source)]) — ce que la source porte et que la cible ne recevra pas}.
    """
    source = get_titre(conn, source_ref)
    if source is None:
        return {"refus": "source_inconnue"}
    cible = get_titre(conn, cible_ref)
    if cible is None:
        return {"refus": "cible_inconnue"}
    if source_ref == cible_ref:
        return {"refus": "meme_jeu"}
    toutes = [r[0] for r in conn.execute(
        "SELECT id_exemplaire FROM exemplaires WHERE reference_titre = ? "
        "ORDER BY id_exemplaire", (source_ref,))]
    if not toutes:
        return {"refus": "sans_boite"}
    if ids is None:
        boites = toutes
    else:
        boites = sorted(set(ids))
        if not boites:
            return {"refus": "sans_boite"}
        if not set(boites) <= set(toutes):
            return {"refus": "boite_etrangere"}
    supprime = len(boites) == len(toutes)
    sorties = sum(1 for b in boites if est_sorti(conn, b))

    reprises: dict = {}
    perdues: list[tuple[str, str]] = []
    if supprime:
        for code in (*(c for c in CHAMPS_FICHE if c not in ("nom", "categorie")),
                     "date_achat"):
            if _vide(source.get(code)):
                continue
            if _vide(cible.get(code)):
                reprises[code] = source[code]
            elif source[code] != cible[code]:
                perdues.append((CHAMPS_REPRIS_RATTACHEMENT[code],
                                _date_fr(source[code]) if code == "date_achat"
                                else str(source[code])))
        mini = reprises.get("nb_joueurs_min", cible["nb_joueurs_min"])
        maxi = reprises.get("nb_joueurs_max", cible["nb_joueurs_max"])
        if mini is not None and maxi is not None and mini > maxi:
            for code in ("nb_joueurs_min", "nb_joueurs_max"):
                if code in reprises:
                    perdues.append((CHAMPS_REPRIS_RATTACHEMENT[code],
                                    str(reprises.pop(code))))
        if not _vide(source["categorie"]):
            if _vide(cible["categorie"]):
                reprises["categorie"] = source["categorie"]
            elif source["categorie"] != cible["categorie"]:
                perdues.append((CHAMPS_FICHE["categorie"], source["categorie"]))
        lettres_source = [source[c] for c in classement.COLONNES_LETTRES]
        if any(v is not None for v in lettres_source):
            if all(cible[c] is None for c in classement.COLONNES_LETTRES):
                reprises["lettres"] = lettres_source
            elif lettres_source != [cible[c] for c in classement.COLONNES_LETTRES]:
                perdues.append((CHAMPS_REPRIS_RATTACHEMENT["lettres"],
                                " ".join(v or "–" for v in lettres_source)))
        if source["bgg_id"] is not None:
            if cible["bgg_id"] is None and not cible["bgg_absent"]:
                reprises["bgg_id"] = source["bgg_id"]
            elif source["bgg_id"] != cible["bgg_id"]:
                perdues.append((CHAMPS_REPRIS_RATTACHEMENT["bgg_id"],
                                f"fiche n° {source['bgg_id']}"))
        if source["bgg_absent"] and not cible["bgg_absent"]:
            perdues.append((CHAMPS_REPRIS_RATTACHEMENT["bgg_id"], bgg.PAS_SUR_BGG))
    return {"refus": None, "source": source, "cible": cible, "boites": boites,
            "sorties": sorties, "supprime": supprime, "reprises": reprises,
            "perdues": perdues}


def rattacher_exemplaires(conn: sqlite3.Connection, source_ref: str,
                          cible_ref: str,
                          ids: Sequence[str] | None = None) -> dict:
    """
    Déplace des boîtes du titre `source_ref` vers le titre EXISTANT
    `cible_ref` — toutes si `ids` est None — en UNE transaction
    (`transaction`) : tout est écrit, ou rien.

    1. `exemplaires.reference_titre` des boîtes passe à la cible. Une boîte
       sortie se rattache comme une autre : son prêt la suit.
    2. Si la source n'a plus de boîte : ses valeurs complètent les cases
       vides de la cible (règles : `preparer_rattachement`), puis elle est
       supprimée (sa liaison aux catégories part par la cascade), et les
       catégories devenues orphelines sont purgées.
    3. `modifie_le` est posé sur la cible (voir l'en-tête de la section).

    Jamais de référence créée à la volée : une cible inconnue est refusée.
    Le ménage des images de boîte (fichiers, `app/vignettes.py`) est à la
    route, après la transaction.

    Returns:
        Le dict de `preparer_rattachement` (refus compris, alors rien n'est
        écrit), plus, en cas de succès, "avant" et "apres" : la cible avant
        et après.
    """
    with transaction(conn):
        plan = preparer_rattachement(conn, source_ref, cible_ref, ids)
        if plan["refus"]:
            return plan
        marques = ", ".join("?" for _ in plan["boites"])
        conn.execute(
            f"UPDATE exemplaires SET reference_titre = ? "
            f"WHERE id_exemplaire IN ({marques})", (cible_ref, *plan["boites"]))
        reprises = dict(plan["reprises"])
        categorie = reprises.pop("categorie", None)
        lettres = reprises.pop("lettres", None)
        if lettres is not None:
            reprises.update(zip(classement.COLONNES_LETTRES, lettres))
        # Noms de colonnes tirés de `preparer_rattachement` (liste fermée),
        # jamais d'une saisie.
        affectations = [f"{c} = :{c}" for c in reprises] + ["modifie_le = :modifie_le"]
        conn.execute(
            f"UPDATE titres SET {', '.join(affectations)} "
            "WHERE reference_titre = :reference_titre",
            {**reprises, "modifie_le": maintenant(), "reference_titre": cible_ref})
        if categorie is not None:
            ecrire_categories_titre(conn, cible_ref, categorie, purger=False)
        if plan["supprime"]:
            conn.execute("DELETE FROM titres WHERE reference_titre = ?", (source_ref,))
            purger_categories_orphelines(conn)
        apres = get_titre(conn, cible_ref)
    return {**plan, "avant": plan["cible"], "apres": apres}


# ===========================================================================
# COPIE DES FICHES BOARDGAMEGEEK (série « fiche », lot 2)
#
# Ce que BGG dit d'une fiche est récupéré SUR DEMANDE par `app/bgg_api.py`
# (seul module réseau), puis gardé ici, daté, dans `fiches_bgg`. Aucune
# fonction de cette section ne parle au réseau : la route appelle le client,
# puis transmet le résultat. Afficher la fiche d'un jeu ne lit que la copie.
#
# La copie ne remplace JAMAIS nos valeurs : la boîte en main fait foi (une
# réédition peut différer de BGG). Elle s'affiche à côté (« BGG : 3 ») et peut
# être reprise dans le formulaire, qui n'est enregistré que par le chemin
# habituel (`modifier_titre`).
# ===========================================================================
# Nos champs que la copie BGG éclaire, et la colonne de `fiches_bgg` qui leur
# répond. Ni le nom (anglais chez BGG), ni l'année (BGG donne la première
# parution, nous l'année de notre édition), ni le descriptif (anglais, parfois
# sous licence Wikipédia), ni l'éditeur : BGG liste tous les éditeurs et
# distributeurs du monde (médiane 3, jusqu'à 277 par fiche), le nôtre est celui
# de notre boîte. L'auteur, lui, est le même partout.
CHAMPS_BGG: dict[str, str] = {
    "nb_joueurs_min": "nb_joueurs_min",
    "nb_joueurs_max": "nb_joueurs_max",
    "duree_min": "duree_min",
    "age_min": "age_min",
    "auteur": "auteurs",
}

_COLONNES_FICHE_BGG = ("type", "nom", "nb_joueurs_min", "nb_joueurs_max",
                       "age_min", "duree_min", "duree_max", "auteurs", "annee",
                       "vignette")


def lire_fiche_bgg(conn: sqlite3.Connection, bgg_id: int | None) -> dict | None:
    """
    La copie de la fiche BGG `bgg_id`, ou None s'il n'y en a pas.

    L'adresse de la vignette repasse par `bgg.lire_vignette` : elle a été
    contrôlée à la lecture de la réponse, mais une base restaurée d'une
    archive, ou un hôte retiré depuis de `bgg.HOTES_VIGNETTE`, ne doit rien
    faire entrer d'autre dans une page. Une copie « jamais lue » (NULL) le
    reste.
    """
    if not bgg_id:
        return None
    row = conn.execute("SELECT * FROM fiches_bgg WHERE bgg_id = ?",
                       (bgg_id,)).fetchone()
    if not row:
        return None
    copie = dict(row)
    if copie.get("vignette") is not None:
        copie["vignette"] = bgg.lire_vignette(copie["vignette"])
    return copie


def enregistrer_fiches_bgg(conn: sqlite3.Connection,
                           fiches: dict[int, dict | None]) -> tuple[int, int]:
    """
    Écrit (ou remplace) la copie de chaque fiche, datée de maintenant.

    Args:
        fiches: {identifiant: fiche lue par `bgg_api`, ou None quand BGG ne
            connaît pas cet identifiant — la copie le note alors (`trouve` = 0).

    Returns:
        (fiches trouvées, identifiants inconnus de BGG).
    """
    quand = maintenant()
    trouvees = inconnues = 0
    with transaction(conn):
        for bgg_id, fiche in fiches.items():
            valeurs = {c: (fiche or {}).get(c) for c in _COLONNES_FICHE_BGG}
            conn.execute(
                "INSERT INTO fiches_bgg (bgg_id, trouve, recupere_le, "
                f"{', '.join(_COLONNES_FICHE_BGG)}) VALUES (:bgg_id, :trouve, "
                f":recupere_le, {', '.join(':' + c for c in _COLONNES_FICHE_BGG)}) "
                "ON CONFLICT(bgg_id) DO UPDATE SET trouve = excluded.trouve, "
                "recupere_le = excluded.recupere_le, "
                + ", ".join(f"{c} = excluded.{c}" for c in _COLONNES_FICHE_BGG),
                {**valeurs, "bgg_id": int(bgg_id), "trouve": 1 if fiche else 0,
                 "recupere_le": quand},
            )
            if fiche:
                trouvees += 1
            else:
                inconnues += 1
    return trouvees, inconnues


def ids_bgg_a_recuperer(conn: sqlite3.Connection) -> list[int]:
    """
    Les identifiants BGG portés par un titre et dont la copie manque, ou reste
    à compléter — ceux que « Récupérer les données BGG manquantes » demande.

    Deux cas, les fiches sans AUCUNE copie d'abord :
    - aucune copie ;
    - une copie trouvée dont la vignette n'a jamais été lue (NULL : copie
      d'avant le lot 4, `models.SCHEMA_FICHES_BGG`).

    Une copie lue SANS image ('') n'est pas redemandée, ni une fiche inconnue
    de BGG (`trouve` = 0) : le compte peut tomber à zéro.
    """
    return [r[0] for r in conn.execute(
        "SELECT t.bgg_id FROM titres t "
        "LEFT JOIN fiches_bgg f ON f.bgg_id = t.bgg_id "
        "WHERE t.bgg_id IS NOT NULL "
        "AND (f.bgg_id IS NULL OR (f.trouve = 1 AND f.vignette IS NULL)) "
        "GROUP BY t.bgg_id ORDER BY MAX(f.bgg_id IS NOT NULL), t.bgg_id")]


def vignettes_bgg_attendues(conn: sqlite3.Connection) -> dict[int, str]:
    """
    {bgg_id: adresse de la vignette} pour chaque fiche BGG trouvée, portée par
    au moins un titre, dont l'adresse passe `bgg.lire_vignette` — les images
    dont une copie doit exister sur notre serveur (`app/vignettes.py`, série
    « images »). Les candidats d'une recherche, que rien ne porte, n'y sont
    pas : leur image reste chargée chez BGG, en administration seulement.
    """
    attendues: dict[int, str] = {}
    for bgg_id, adresse in conn.execute(
            "SELECT DISTINCT f.bgg_id, f.vignette FROM fiches_bgg f "
            "JOIN titres t ON t.bgg_id = f.bgg_id "
            "WHERE f.trouve = 1 AND f.vignette IS NOT NULL AND f.vignette <> ''"):
        adresse = bgg.lire_vignette(adresse)
        if adresse:
            attendues[int(bgg_id)] = adresse
    return attendues


def copies_bgg_presentes(conn: sqlite3.Connection) -> bool:
    """True si au moins une copie de fiche BGG est en base."""
    return conn.execute("SELECT 1 FROM fiches_bgg LIMIT 1").fetchone() is not None


def texte_bgg(champ: str, copie: dict) -> str | None:
    """Ce que dit BGG pour notre `champ`, prêt à afficher, ou None s'il se tait."""
    if champ == "duree_min":
        bas, haut = copie.get("duree_min"), copie.get("duree_max")
        if bas and haut and haut != bas:
            return f"{bas} à {haut}"
        return str(bas or haut) if (bas or haut) else None
    valeur = copie.get(CHAMPS_BGG[champ])
    return None if valeur in (None, "") else str(valeur)


def valeur_bgg(champ: str, copie: dict) -> str | None:
    """
    La valeur BGG que « Copier les valeurs BGG dans les cases » mettrait dans la case.

    Pour la durée, notre `duree_min` est la BORNE BASSE d'une plage
    (`models.SCHEMA_TITRES`) : on reprend la durée minimale de BGG, déjà
    repliée sur sa durée moyenne quand la plage manque (`bgg_api.lire_fiche`).
    """
    valeur = copie.get(CHAMPS_BGG[champ])
    return None if valeur in (None, "") else str(valeur)


def comparer_avec_bgg(valeurs: dict, copie: dict | None,
                      repris: frozenset | set = frozenset()) -> dict[str, dict]:
    """
    Les indications « BGG : … » à afficher sous les cases de l'éditeur.

    Args:
        valeurs: le formulaire tel qu'affiché (chaînes).
        copie: la copie de la fiche BGG, ou None.
        repris: les champs que la reprise vient de remplir.

    Returns:
        {champ: {"texte": "3" ou "30 à 45", "etat": "identique" | "different"
        | "vide" | "repris"}} — seulement pour les champs où BGG dit quelque
        chose. L'état se lit en toutes lettres à l'écran, pas seulement en
        couleur.
    """
    if not copie or not copie.get("trouve"):
        return {}
    indications = {}
    for champ in CHAMPS_BGG:
        texte = texte_bgg(champ, copie)
        if texte is None:
            continue
        nous = (valeurs.get(champ) or "").strip()
        if champ in repris:
            etat = "repris"
        elif not nous:
            etat = "vide"
        elif nous.casefold() == (valeur_bgg(champ, copie) or "").casefold():
            etat = "identique"
        else:
            etat = "different"
        indications[champ] = {"texte": texte, "etat": etat}
    return indications


def reprendre_valeurs_bgg(valeurs: dict, copie: dict | None, *,
                          seulement_vides: bool = False) -> tuple[dict, set]:
    """
    Le formulaire avec les valeurs BGG À LA PLACE des nôtres, sans rien écrire.

    Seuls les champs de `CHAMPS_BGG` changent. Une valeur BGG absente ne vide
    JAMAIS notre case. `seulement_vides` : les cases déjà remplies gardent
    notre valeur — c'est le pré-remplissage qui suit une liaison, où une
    valeur corrigée par l'expérience ne doit pas tomber sur un enregistrement
    trop rapide ; « Copier les valeurs BGG dans les cases », geste volontaire, remplace
    tout. Returns: (formulaire, champs effectivement changés).
    """
    nouvelles = dict(valeurs)
    repris: set[str] = set()
    if not copie or not copie.get("trouve"):
        return nouvelles, repris
    for champ in CHAMPS_BGG:
        valeur = valeur_bgg(champ, copie)
        nous = (valeurs.get(champ) or "").strip()
        if valeur is None or nous == valeur or (seulement_vides and nous):
            continue
        nouvelles[champ] = valeur
        repris.add(champ)
    return nouvelles, repris


# ---------------------------------------------------------------------------
# Relier les jeux un par un (série « fiche », lot 3)
#
# La liste de travail : les jeux SANS fiche BGG, NON marqués « pas sur BGG »,
# qui ont au moins une boîte — exactement ceux que montre la case « Seulement
# les jeux sans fiche BoardGameGeek » de la liste des jeux (`lister_catalogue`
# joint les exemplaires). Le compteur, le jeu suivant et la liste disent donc
# le même nombre. Un titre sans boîte (né d'un import qui a fait passer ses
# boîtes sous un autre nom) n'a rien à relier.
# ---------------------------------------------------------------------------
# Une boîte AU PARC (lot comptoir-6), comme `lister_catalogue` : un jeu dont
# toutes les boîtes sont retirées n'est plus à relier.
_SQL_A_RELIER = ("t.bgg_id IS NULL AND t.bgg_absent = 0 AND EXISTS "
                 "(SELECT 1 FROM exemplaires e WHERE e.reference_titre = t.reference_titre"
                 f" AND {condition_au_parc('e')})")


def compter_a_relier(conn: sqlite3.Connection) -> int:
    """Le nombre de jeux qui restent à relier à BoardGameGeek."""
    return conn.execute(f"SELECT COUNT(*) FROM titres t WHERE {_SQL_A_RELIER}").fetchone()[0]


def compter_pas_sur_bgg(conn: sqlite3.Connection) -> int:
    """Le nombre de jeux marqués « pas sur BGG »."""
    return conn.execute("SELECT COUNT(*) FROM titres WHERE bgg_absent = 1").fetchone()[0]


def jeu_suivant_a_relier(conn: sqlite3.Connection,
                         reference_titre: str | None = None) -> dict | None:
    """
    Le prochain jeu à relier APRÈS `reference_titre`, en une requête.

    Ordre de la liste des jeux (nom sans égard à la casse), départagé par la
    référence : deux jeux de même nom à la casse près passent l'un après
    l'autre, sans boucler. Arrivé au bout, on reprend au début. Le jeu courant
    n'est jamais rendu : s'il est le seul restant, la réponse est None, et
    c'est à l'appelant de dire qu'il est le dernier. Sans référence (ou avec
    une référence inconnue) : le premier jeu de la liste.

    Returns:
        {"reference_titre", "nom"}, ou None s'il n'y en a pas d'autre.
    """
    ligne = conn.execute(
        f"""
        WITH courant(nom) AS (SELECT nom FROM titres WHERE reference_titre = :ref)
        SELECT t.reference_titre, t.nom FROM titres t
        WHERE {_SQL_A_RELIER} AND t.reference_titre IS NOT :ref
        ORDER BY CASE
                   WHEN t.nom COLLATE NOCASE > (SELECT nom FROM courant) THEN 0
                   WHEN t.nom COLLATE NOCASE = (SELECT nom FROM courant)
                        AND t.reference_titre > :ref THEN 0
                   ELSE 1 END,
                 t.nom COLLATE NOCASE, t.reference_titre
        LIMIT 1
        """, {"ref": reference_titre}).fetchone()
    return dict(ligne) if ligne else None


def titres_relies_a(conn: sqlite3.Connection, ids: list[int],
                    sauf: str | None = None) -> dict[int, list[str]]:
    """
    Pour chaque identifiant BGG de `ids`, les noms de NOS titres qui y sont
    déjà reliés (hors `sauf`). C'est ainsi que la première passe a fabriqué
    ses doublons : un candidat déjà pris le dit, sans être refusé — deux
    éditions d'un même jeu existent.
    """
    if not ids:
        return {}
    marques = ", ".join("?" for _ in ids)
    relies: dict[int, list[str]] = {}
    for ligne in conn.execute(
            f"SELECT bgg_id, nom FROM titres WHERE bgg_id IN ({marques}) "
            "AND reference_titre IS NOT ? ORDER BY nom COLLATE NOCASE",
            (*ids, sauf)):
        relies.setdefault(ligne["bgg_id"], []).append(ligne["nom"])
    return relies


# ---------------------------------------------------------------------------
# Le lien BGG sur les fiches PUBLIQUES — réglage d'instance (/admin/identite)
# ---------------------------------------------------------------------------
# Défaut : ABSENT, donc décoché. Une instance qui n'a rien demandé ne publie
# aucun lien vers BGG, et une base d'avant se comporte comme avant. LudoteX
# n'est pas lié à BGG : chaque instance choisit.
CLE_BGG_LIEN_PUBLIC = "bgg_lien_public"


def lire_bgg_lien_public(conn: sqlite3.Connection) -> bool:
    return lire_parametre(conn, CLE_BGG_LIEN_PUBLIC) == "1"


def ecrire_bgg_lien_public(conn: sqlite3.Connection, afficher: bool) -> None:
    ecrire_parametre(conn, CLE_BGG_LIEN_PUBLIC, "1" if afficher else None)


# L'image de la boîte sur les fiches PUBLIQUES (série « images », lot 2) —
# même réglage d'instance, même défaut : absent, donc décoché, donc aucune
# migration. Décochée, la copie locale reste réservée à l'administration
# (`app/routes/images.py::image_vignette_bgg`) et aucune page publique ne
# porte de balise d'image de jeu.
CLE_BGG_IMAGES_PUBLIQUES = "bgg_images_publiques"


def lire_bgg_images_publiques(conn: sqlite3.Connection) -> bool:
    return lire_parametre(conn, CLE_BGG_IMAGES_PUBLIQUES) == "1"


def ecrire_bgg_images_publiques(conn: sqlite3.Connection, afficher: bool) -> None:
    ecrire_parametre(conn, CLE_BGG_IMAGES_PUBLIQUES, "1" if afficher else None)


def titres_pour_etiquettes(conn: sqlite3.Connection,
                           categorie: str | None = None) -> list[dict]:
    """
    Liste les titres (avec leur nombre d'exemplaires) pour l'écran de sélection
    d'impression d'étiquettes en lot. Filtrable par catégorie : `categorie`
    est une CLÉ, et le filtre garde les titres qui la PORTENT (parmi
    d'autres), par la même condition que le catalogue.

    Returns:
        Liste de dicts {reference_titre, nom, categorie, nb_exemplaires}, triée
        par nom.
    """
    sql = f"""
        SELECT t.reference_titre, t.nom, t.categorie,
               COUNT(e.id_exemplaire) AS nb_exemplaires
        FROM titres t
        JOIN exemplaires e ON e.reference_titre = t.reference_titre
                          AND {condition_au_parc("e")}
                          AND {condition_non_ephemere("e")}
    """
    params: list = []
    if categorie:
        sql += " WHERE " + CONDITION_PORTE_CATEGORIE
        params.append(categorie)
    sql += (" GROUP BY t.reference_titre, t.nom, t.categorie "
            "ORDER BY t.nom COLLATE NOCASE")
    return [dict(r) for r in conn.execute(sql, params)]


def exemplaires_pour_etiquettes(conn: sqlite3.Connection,
                                references: list[str] | None) -> list[dict]:
    """
    Renvoie les exemplaires (avec les champs utiles à l'étiquette) des titres
    demandés, pour générer une planche d'étiquettes.

    Args:
        conn: connexion SQLite ouverte.
        references: liste de `reference_titre` à inclure ; None/[] = tout le
            catalogue.

    Returns:
        Liste de dicts {id_exemplaire, nom, categorie, age_min, nb_joueurs_min,
        nb_joueurs_max, duree_min, lettre_public, lettre_jeu, lettre_materiel},
        triée par nom puis id (étiquettes d'un même jeu groupées).
    """
    # Une boîte retirée n'a plus d'étiquette à recevoir ; une boîte éphémère
    # a la sienne, vierge, imprimée par la feuille de QR éphémères.
    sql = f"""
        SELECT e.id_exemplaire, t.nom, t.categorie, t.age_min,
               t.nb_joueurs_min, t.nb_joueurs_max, t.duree_min,
               t.lettre_public, t.lettre_jeu, t.lettre_materiel
        FROM exemplaires e
        JOIN titres t ON t.reference_titre = e.reference_titre
        WHERE {condition_au_parc("e")} AND {condition_non_ephemere("e")}
    """
    params: list = []
    if references:
        marques = ",".join("?" * len(references))
        sql += f" AND e.reference_titre IN ({marques})"
        params = list(references)
    sql += " ORDER BY t.nom COLLATE NOCASE, e.id_exemplaire"
    return [dict(r) for r in conn.execute(sql, params)]


# ===========================================================================
# Paramètres applicatifs génériques (table parametres, clé/valeur)
# ===========================================================================
def lire_parametre(conn: sqlite3.Connection, cle: str,
                   defaut: str | None = None) -> str | None:
    """Lit un réglage de la table `parametres` (ou `defaut` s'il est absent/vide)."""
    row = conn.execute(
        "SELECT valeur FROM parametres WHERE cle = ?", (cle,)
    ).fetchone()
    return row[0] if row and row[0] else defaut


def ecrire_parametre(conn: sqlite3.Connection, cle: str, valeur: str | None) -> None:
    """Écrit (ou remplace) un réglage dans la table `parametres`."""
    conn.execute(
        "INSERT INTO parametres (cle, valeur) VALUES (?, ?) "
        "ON CONFLICT(cle) DO UPDATE SET valeur = excluded.valeur",
        (cle, valeur),
    )
    conn.commit()


# ===========================================================================
# Annonces de l'écran de salle — textes libres, donc éphémères par construction
# ===========================================================================
# Les annonces sont les seuls textes de l'application de prêt tapés par le
# bureau (et, s'il l'a permis, par les bénévoles) et SERVIS AU PUBLIC sans
# authentification (/live, /live/data). Depuis la série annonce, lot 2, il peut
# y en avoir PLUSIEURS à la fois : elles défilent l'une après l'autre dans la
# bande unique de l'écran (table `annonces_ecran`, voir `app/models.py`).
# L'usage le plus naturel d'une annonce est un appel nominatif (« le petit …
# attend ses parents ») : c'est une porte d'entrée à donnée personnelle, et
# elle est refermée par quatre gestes (constat RGPD-01 de l'audit de
# pré-production), qui valent pour CHAQUE annonce :
#
# 1. une DURÉE D'AFFICHAGE OBLIGATOIRE et bornée (`duree_annonce`), propre à
#    chaque annonce : aucune n'est affichée sans échéance, et une échéance
#    illisible n'est jamais affichée (`annonce_affichable`) ;
# 2. une consigne sous le champ (fragment `_consigne_annonce.html`) ;
# 3. le texte n'est JAMAIS journalisé (routes/live.py, `enregistrer_annonce`
#    et `retirer_annonce`, partagées par le bureau et les bénévoles) ;
# 4. le texte est EFFACÉ, pas seulement masqué, sous `secure_delete` : une
#    annonce expirée n'est plus « rappelable ». Voir `purger_annonces_expirees`
#    pour les moments où l'effacement a lieu, et
#    `sauvegarde.creer_zip_sauvegarde` pour les archives, qui ne contiennent
#    jamais aucune annonce.
#
# La table et les règles vivent ICI, pas dans `routes/live.py` : la clôture de
# fin d'événement, la réinitialisation de la formation, les migrations et la
# sauvegarde en ont besoin, et aucun d'eux ne doit importer une route.
#
# Les deux clés de `parametres` qui portaient l'annonce UNIQUE jusqu'à la
# 1.31.x ne sont plus jamais écrites. Elles restent nommées ici pour deux
# lecteurs seulement : la migration qui les reprend
# (`db._migrer_annonce_vers_table`) et le retrait des archives
# (`sauvegarde._retirer_annonce`), puisqu'une base restaurée depuis une vieille
# archive peut encore les porter.
CLES_ANNONCE_HISTORIQUES = ("live_annonce", "live_annonce_expire")
LONGUEUR_ANNONCE = 200
# 30 minutes par défaut : l'usage type est un appel urgent, réglé en quelques
# minutes. Si le bureau oublie d'effacer, la phrase disparaît d'elle-même
# avant la fin du créneau suivant ; allonger est un geste (un bouton), oublier
# ne l'est pas.
DUREE_ANNONCE_DEFAUT_MIN = 30
# 12 heures au plus : une annonce légitime peut tenir une journée entière
# d'ouverture (« Tombola à 15 h », affichée dès le matin), jamais la nuit et le
# lendemain. Au-delà, c'est une erreur d'unité ou un « pour toujours » déguisé.
DUREE_ANNONCE_MAX_MIN = 720
# GARDE-FOU TECHNIQUE, pas une limite d'usage : il n'existe aucun plafond
# fonctionnel au nombre d'annonces (décision de la série annonce, lot 2). Ce
# chiffre n'est jamais atteint en usage normal — à 8 s par annonce, 50
# annonces font un tour d'écran de près de 7 minutes. Il borne une boucle
# folle ou un jeton qui a circulé. Seules les annonces AFFICHABLES comptent.
ANNONCES_MAX_ACTIVES = 50


def duree_annonce(saisie: str | None) -> tuple[int, str | None]:
    """
    Durée d'affichage RETENUE pour une saisie du formulaire, et la phrase qui
    le dit quand la saisie a été corrigée (None si elle est prise telle quelle).

    Ne refuse JAMAIS : une annonce est un geste d'urgence, la réafficher pour
    une durée mal tapée ferait perdre la minute qui compte. Mais ne tombe
    jamais non plus sur « sans limite » en silence :
    - vide, nulle, négative ou illisible → la durée par défaut, et on le dit ;
    - au-delà du maximum → le maximum, et on le dit.
    """
    texte = (saisie or "").strip()
    if not texte:
        return DUREE_ANNONCE_DEFAUT_MIN, (
            f"Aucune durée indiquée : affichage limité à "
            f"{DUREE_ANNONCE_DEFAUT_MIN} minutes.")
    try:
        minutes = int(texte)
    except ValueError:
        return DUREE_ANNONCE_DEFAUT_MIN, (
            f"Durée « {texte[:20]} » illisible : affichage limité à "
            f"{DUREE_ANNONCE_DEFAUT_MIN} minutes.")
    if minutes <= 0:
        return DUREE_ANNONCE_DEFAUT_MIN, (
            f"Une annonce a toujours une durée : affichage limité à "
            f"{DUREE_ANNONCE_DEFAUT_MIN} minutes.")
    if minutes > DUREE_ANNONCE_MAX_MIN:
        return DUREE_ANNONCE_MAX_MIN, (
            f"Durée ramenée à {DUREE_ANNONCE_MAX_MIN // 60} heures, le maximum "
            f"pour une annonce.")
    return minutes, None


def annonce_affichable(expire_iso: str | None,
                       instant: datetime | None = None) -> bool:
    """
    Vrai si une annonce d'échéance `expire_iso` peut encore être affichée.

    Faux sans échéance ou pour une échéance illisible : dans le doute, on
    MASQUE. Les deux ne plantent pas, mais seul le masquage ne publie pas
    indéfiniment un texte libre. Lecture seule.
    """
    if not expire_iso:
        return False
    try:
        echeance = datetime.fromisoformat(expire_iso)
    except (TypeError, ValueError):
        return False
    if echeance.tzinfo is None:
        echeance = echeance.replace(tzinfo=timezone.utc)
    return (instant or datetime.now(timezone.utc)) <= echeance


def lister_annonces_actives(conn: sqlite3.Connection,
                            instant: datetime | None = None) -> list[dict]:
    """
    Les annonces AFFICHABLES, dans l'ORDRE DE POSE (identifiant croissant :
    `AUTOINCREMENT` le garantit), chacune `{id, texte, posee_le, expire_le}`.

    LECTURE SEULE, et ça doit le rester : /live/data l'appelle toutes les
    10 s et la supervision à chaque visite du tableau de bord. Un texte expiré
    n'est jamais servi, mais il n'est pas effacé ici : il l'est aux moments
    d'écriture énumérés dans `purger_annonces_expirees`.

    Le filtre se fait en Python, par `annonce_affichable`, et non en SQL : une
    échéance illisible doit être MASQUÉE, ce qu'une comparaison de chaînes ne
    garantit pas.
    """
    lignes = conn.execute(
        "SELECT id, texte, posee_le, expire_le FROM annonces_ecran ORDER BY id"
    ).fetchall()
    return [dict(ligne) for ligne in lignes
            if ligne["texte"] and annonce_affichable(ligne["expire_le"], instant)]


def _effacer_expirees(conn: sqlite3.Connection) -> int:
    """
    Supprime les lignes qui ne sont plus affichables ; renvoie leur nombre.
    NE COMMITTE PAS et n'ouvre rien : l'appelant tient la transaction et a
    posé `secure_delete` (un seul domicile pour le tri, deux appelants).
    """
    perimees = [(ligne["id"],) for ligne in conn.execute(
        "SELECT id, texte, expire_le FROM annonces_ecran").fetchall()
        if not (ligne["texte"] and annonce_affichable(ligne["expire_le"]))]
    conn.executemany("DELETE FROM annonces_ecran WHERE id = ?", perimees)
    return len(perimees)


class AnnoncePosee(NamedTuple):
    """Ce qu'une pose a écrit, SANS le texte : l'identifiant et l'échéance."""
    id: int
    expire_le: str


def poser_annonce(conn: sqlite3.Connection, texte: str,
                  minutes: int) -> AnnoncePosee | None:
    """
    AJOUTE l'annonce `texte` pour `minutes` minutes. Renvoie son identifiant
    et son échéance (UTC ISO), ou None si le garde-fou
    `ANNONCES_MAX_ACTIVES` est atteint — auquel cas aucune annonce n'est
    écrite. `minutes` vient de `duree_annonce` : aucune annonce n'est jamais
    écrite sans échéance.

    Le compte et l'insertion se font dans la MÊME transaction
    (`transaction`, soit `BEGIN IMMEDIATE`) : deux poses simultanées à 49
    annonces ne peuvent pas passer toutes les deux. C'est le patron du
    numéro de pochette (docs/protocole-stress-test.md).

    Poser efface au passage les annonces expirées (moment d'écriture, voir
    `purger_annonces_expirees`) — y compris quand le garde-fou refuse la
    pose : ce ménage n'enlève rien de ce qui est à l'écran.
    """
    maintenant_utc = datetime.now(timezone.utc)
    expire_iso = (maintenant_utc + timedelta(minutes=minutes)).isoformat(
        timespec="seconds")
    conn.execute("PRAGMA secure_delete = ON")
    with transaction(conn):
        _effacer_expirees(conn)
        (nb,) = conn.execute("SELECT COUNT(*) FROM annonces_ecran").fetchone()
        if nb >= ANNONCES_MAX_ACTIVES:
            return None
        cur = conn.execute(
            "INSERT INTO annonces_ecran (texte, posee_le, expire_le) "
            "VALUES (?, ?, ?)",
            (texte, maintenant_utc.isoformat(timespec="seconds"), expire_iso),
        )
        identifiant = cur.lastrowid
    return AnnoncePosee(identifiant, expire_iso)


def effacer_annonce(conn: sqlite3.Connection, identifiant: int) -> dict | None:
    """
    Efface l'annonce `identifiant` et renvoie ce qui était AFFICHÉ
    (`{id, texte, posee_le, expire_le}`), ou None si elle ne l'était plus :
    identifiant inconnu (effacée par quelqu'un d'autre, formulaire périmé,
    valeur forgée) ou annonce déjà expirée. Une annonce expirée trouvée sous
    cet identifiant est effacée quand même, en silence : personne ne l'a
    retirée de l'écran, elle n'y était plus.

    `secure_delete` fait écraser par des zéros l'emplacement libéré dans le
    fichier de la base : sans lui, le texte supprimé resterait lisible octet
    par octet dans les pages libres, jusqu'à ce qu'elles soient réutilisées.
    """
    conn.execute("PRAGMA secure_delete = ON")
    with transaction(conn):
        ligne = conn.execute(
            "SELECT id, texte, posee_le, expire_le FROM annonces_ecran WHERE id = ?",
            (identifiant,),
        ).fetchone()
        if ligne is None:
            return None
        conn.execute("DELETE FROM annonces_ecran WHERE id = ?", (identifiant,))
    vider_le_journal_d_ecriture(conn)
    if ligne["texte"] and annonce_affichable(ligne["expire_le"]):
        return dict(ligne)
    return None


def effacer_toutes_les_annonces(conn: sqlite3.Connection) -> int:
    """
    Efface TOUTES les annonces, affichées ou non ; renvoie leur nombre.
    Se greffe sur une transaction en cours (clôture de fin d'événement) ;
    sinon ouvre et committe la sienne. Sous `secure_delete`, comme toute
    suppression d'annonce.
    """
    conn.execute("PRAGMA secure_delete = ON")
    with transaction(conn):
        cur = conn.execute("DELETE FROM annonces_ecran")
    vider_le_journal_d_ecriture(conn)
    return cur.rowcount


def purger_annonces_expirees(conn: sqlite3.Connection) -> int:
    """
    Efface les annonces qui ne sont plus affichables (expirées, ou à
    l'échéance illisible) ; renvoie le nombre de textes effacés.

    Jamais appelée sur un chemin de LECTURE (`/live`, `/live/data`, la
    supervision lisent par `lister_annonces_actives`, sans écrire). Le ménage
    a lieu aux moments où l'on écrit de toute façon :
    - au démarrage de l'application (`db.init_db`), donc à chaque mise à jour,
      après la reprise de l'annonce unique d'avant la 1.32
      (`db._migrer_annonce_vers_table`) ;
    - à chaque passage de la sauvegarde (`sauvegarde.ecrire_archive`, 3 h et
      15 h) : sur une instance que le minuteur sauvegarde, un texte expiré ne
      survit donc jamais plus de 12 heures en base. L'instance de formation
      n'a pas de minuteur : chez elle, c'est le redémarrage de chaque
      `update.sh` et sa réinitialisation qui font le ménage ;
    - à chaque POSE d'une annonce (`poser_annonce`), dans la même
      transaction ;
    - l'effacement d'une annonce par son bouton, la clôture de fin
      d'événement et la réinitialisation de la formation effacent par leurs
      propres moyens (`effacer_annonce`, `effacer_toutes_les_annonces`).
    """
    conn.execute("PRAGMA secure_delete = ON")
    with transaction(conn):
        return _effacer_expirees(conn)


# L'annonce ouverte aux BÉNÉVOLES (série annonce, lot 1) : un interrupteur du
# bureau, réglé sur /admin/ecran-salle, qui ouvre la page /live/annonce et son
# lien dans le menu bénévole. FERMÉ PAR DÉFAUT, dans le code, sans ligne écrite
# au démarrage (patron des panneaux de l'écran de salle) : une base d'avant se
# comporte exactement comme avant. Seule la valeur « 1 » l'ouvre — une valeur
# absente, vide ou corrompue le laisse fermé, puisque c'est la sûre.
#
# Ce n'est PAS une donnée des annonces : la clé n'est ni effacée avec elles
# (elle vit dans `parametres`, pas dans `annonces_ecran`), ni retirée des
# archives (`sauvegarde._retirer_annonce` vise deux clés NOMMÉES,
# `CLES_ANNONCE_HISTORIQUES`, pas un préfixe). Une restauration ramène donc le
# réglage du bureau, jamais un texte.
CLE_ANNONCE_BENEVOLES = "live_annonce_benevoles"


def lire_annonce_benevoles(conn: sqlite3.Connection) -> bool:
    """True si le bureau a permis aux bénévoles d'afficher une annonce."""
    return lire_parametre(conn, CLE_ANNONCE_BENEVOLES, "0") == "1"


def ecrire_annonce_benevoles(conn: sqlite3.Connection, ouverte: bool) -> None:
    """Ouvre (True) ou ferme (False) l'annonce aux bénévoles."""
    ecrire_parametre(conn, CLE_ANNONCE_BENEVOLES, "1" if ouverte else "0")


def annonce_benevoles_ouverte() -> bool:
    """
    Même valeur que `lire_annonce_benevoles`, pour le global Jinja du menu
    bénévole (un gabarit ne dispose que de la requête). Même exception à la
    convention `conn` en paramètre que `nom_evenement`, et même parade.

    Ne lève JAMAIS : le menu est rendu sur toutes les pages, y compris la page
    d'erreur 500, où la base peut précisément être en cause. Dans le doute, le
    lien est masqué (fermé est l'état sûr).
    """
    from app.db import get_connection

    try:
        conn = get_connection()
        try:
            return lire_annonce_benevoles(conn)
        finally:
            conn.close()
    except Exception:  # ne jamais faire tomber le rendu d'une page
        return False


# ===========================================================================
# Étiquettes imprimées — affichage du CODE DE LA BOÎTE
# ===========================================================================
# Le code de la boîte (`id_exemplaire`, celui que le QR encode) s'imprime
# désormais sur l'étiquette : c'est lui que réclame la saisie manuelle de
# secours quand le QR ne se lit pas, et il n'était jusque-là écrit nulle part
# où un bénévole puisse le lire.
#
# ⚠️ LE RÉGLAGE EST STOCKÉ, PAS PORTÉ PAR LE FORMULAIRE D'EXPORT. Trois
# producteurs doivent rendre EXACTEMENT la même étiquette — la planche en lot
# (POST /admin/etiquettes/pdf), la réimpression d'une étiquette abîmée
# (GET /admin/etiquette/<id>.png) et `scripts/generate_qr.py` — et les deux
# derniers n'ont pas de formulaire. Une case portée par le seul export ferait
# sortir les réimpressions sans code, six mois plus tard, en silence.
#
# Défaut : le code EST imprimé, y compris sur une base qui n'a jamais vu la
# clé. C'est un écart ASSUMÉ avec la règle « une base d'avant se comporte
# exactement comme avant » : il est cosmétique (il ne change rien à ce que le
# QR encode, ni à aucune donnée), et l'inverse aurait livré la fonctionnalité
# éteinte à tout le monde.
CLE_ETIQUETTE_CODE = "etiquette_code"


def lire_etiquette_code(conn: sqlite3.Connection) -> bool:
    """
    True si le code de la boîte doit être imprimé sur les étiquettes.

    Même patron booléen que les panneaux de l'écran de salle : seule la valeur
    « 0 » éteint le réglage, tout le reste (y compris une clé absente) laisse
    le code affiché.
    """
    return lire_parametre(conn, CLE_ETIQUETTE_CODE, "1") != "0"


def ecrire_etiquette_code(conn: sqlite3.Connection, afficher: bool) -> None:
    """Enregistre le réglage d'affichage du code de la boîte."""
    ecrire_parametre(conn, CLE_ETIQUETTE_CODE, "1" if afficher else "0")


# Format du CODE DE CLASSEMENT imprimé à côté du code de la boîte : dense
# (`8-2-4-30`) ou lisible (`8+ · 2-4j · 30min`). Stocké pour la même raison
# que le réglage ci-dessus, et lu par les MÊMES trois producteurs : une
# réimpression doit ressembler au reste du parc. Les valeurs possibles et le
# défaut (lisible, y compris sur une base qui n'a jamais vu la clé) sont des
# constantes d'`app/classement.py`, domicile du code de classement.
CLE_ETIQUETTE_FORMAT = "etiquette_format"


def lire_etiquette_format(conn: sqlite3.Connection) -> str:
    """Le format du code de classement ; une valeur inconnue vaut le défaut."""
    return classement.format_connu(lire_parametre(conn, CLE_ETIQUETTE_FORMAT, None))


def ecrire_etiquette_format(conn: sqlite3.Connection, format_code: str) -> None:
    """Enregistre le format du code de classement (normalisé : jamais d'inconnu)."""
    ecrire_parametre(conn, CLE_ETIQUETTE_FORMAT, classement.format_connu(format_code))


# ===========================================================================
# Identité de l'ASSOCIATION, réglée depuis /admin/identite
# ===========================================================================
# Le nom de l'association (bandeau, pied de page, « À propos », exports, .ics,
# message de partage du jeton…) était une constante de `app/config.py` lue dans
# la variable d'environnement NOM_ASSOCIATION, donc figée au démarrage. Pour un
# bureau non technicien, corriger une faute de frappe supposait d'éditer un
# fichier sur le serveur et de redémarrer le service. C'est une donnée
# ÉDITORIALE : elle vit désormais en base, comme le nom de l'événement, et se
# règle depuis un écran d'administration.
#
# Même domicile et même patron de lecture que l'identité de l'événement
# ci-dessous : le couple `lire_nom_association(conn)` / `nom_association()`.
# Le projet a déjà payé le motif « lire_parametre recopié partout » ailleurs
# (double domicile des index uniques, duplication de la logique d'expiration
# d'annonce).
#
# DEUX DIFFÉRENCES avec le nom de l'événement, et elles sont structurantes :
#
# 1. `nom_association()` ne renvoie JAMAIS None. Le nom apparaît dans le
#    <title> de toutes les pages : il faut toujours quelque chose à afficher.
#    D'où la cascade base -> NOM_ASSOCIATION (.env, repli de second rang, pour
#    les déploiements qui l'ont déjà réglé là) -> "LudoteX".
# 2. `nom_association()` ne LÈVE JAMAIS. Elle est appelée à chaque rendu de
#    page, y compris celui de la page d'erreur 500 (`erreur.html` est un
#    gabarit comme les autres) : une exception ici transformerait une panne en
#    boucle d'erreur. Toute lecture qui échoue (base absente, verrouillée,
#    schéma pas encore créé) retombe silencieusement sur le repli.
CLE_ASSOCIATION_NOM = "asso_nom"

# Longueur maximale du nom. Même borne que le nom de l'événement : c'est un
# titre, il doit tenir sur une ligne dans un bandeau et dans un onglet.
LONGUEUR_NOM_ASSOCIATION = 80

# Le dernier repli de la cascade (« LudoteX ») n'est PAS redéfini ici : c'est la
# valeur par défaut de `NOM_ASSOCIATION` dans app/config.py, et elle n'a qu'un
# domicile. Le `from app.config import NOM_ASSOCIATION` est fait DANS les deux
# fonctions ci-dessous plutôt qu'en tête de module : la valeur est ainsi relue à
# chaque appel, et aucun cycle d'import ne peut naître de ce sens de dépendance.


def lire_nom_association(conn: sqlite3.Connection) -> str:
    """
    Nom de l'association, pour les appelants qui ont déjà une connexion de PRÊT.

    Cascade : valeur en base -> variable d'environnement NOM_ASSOCIATION ->
    "LudoteX". Ne renvoie jamais None ni une chaîne vide.
    """
    from app.config import NOM_ASSOCIATION

    return lire_parametre(conn, CLE_ASSOCIATION_NOM) or NOM_ASSOCIATION


def nom_association() -> str:
    """
    Même valeur que `lire_nom_association`, pour les appelants qui n'ont PAS de
    connexion de prêt en main : le context processor des gabarits (voir
    app/templating.py), les exports, et les routes des modules tournois /
    programme / planning, qui travaillent sur une autre base.

    Même exception délibérée à la convention `conn` en paramètre que
    `nom_evenement` — et même mise en garde : ne PAS l'appeler depuis un service
    qui reçoit déjà une connexion, ni depuis un service d'un autre module
    (l'indépendance des trois bases est un invariant du projet ; c'est la ROUTE
    qui lit la valeur et la transmet en paramètre).

    NE LÈVE JAMAIS : appelée à chaque rendu de page, y compris celui de la page
    d'erreur 500. Toute erreur de lecture retombe sur le repli.
    """
    from app.config import NOM_ASSOCIATION

    try:
        from app.db import get_connection

        conn = get_connection()
        try:
            return lire_nom_association(conn)
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - repli volontairement total, voir docstring
        return NOM_ASSOCIATION


# ---------------------------------------------------------------------------
# Les trois autres réglages d'identité : présentation, contact, URL du dépôt
# ---------------------------------------------------------------------------
# Mêmes clés, même domicile et même patron de lecture que le nom ci-dessus.
# Ils ne servent qu'à la page « À propos » (route `/apropos`), qui les lit sur
# UNE connexion : ils n'ont donc pas de variante sans `conn`, et surtout ils ne
# passent PAS par le context processor d'app/templating.py — tout ce qui y
# passe est injecté dans le rendu de TOUTES les pages, page d'erreur 500
# comprise, pour trois valeurs utiles à une seule.
#
# TROIS COMPORTEMENTS DIFFÉRENTS EN L'ABSENCE DE VALEUR, et c'est délibéré :
#
# - `presentation` et `contact` peuvent valoir None, comme `nom_evenement` et
#   non comme `nom_association` : rien à afficher signifie qu'on n'affiche
#   rien, section et titre compris (règle « ne jamais afficher une valeur
#   absente », déjà appliquée au rangement et à l'annonce de l'écran de salle).
#   Aucun repli n'aurait de sens : la mission d'une association et son adresse
#   de contact ne se devinent pas.
# - `depot_url` ne vaut JAMAIS None. La GPL veut qu'un utilisateur puisse
#   atteindre la source de la version qu'il fait tourner : ce lien doit
#   toujours mener quelque part. Cascade base -> DEPOT_URL (.env) -> littéral
#   d'app/config.py, seul domicile de ce dernier repli.
CLE_ASSOCIATION_PRESENTATION = "asso_presentation"
CLE_ASSOCIATION_CONTACT = "asso_contact"
CLE_ASSOCIATION_DEPOT = "asso_depot_url"

# Bornes de saisie. La présentation est un paragraphe de présentation, pas une
# page : de quoi écrire une quinzaine de lignes. Le contact est une adresse
# e-mail (255 caractères au maximum selon la RFC, mais une adresse réelle
# d'association en fait bien moins). L'URL d'un dépôt tient très largement en
# 200 caractères.
LONGUEUR_PRESENTATION_ASSOCIATION = 1500
LONGUEUR_CONTACT_ASSOCIATION = 120
LONGUEUR_DEPOT_ASSOCIATION = 200


def lire_presentation_association(conn: sqlite3.Connection) -> str | None:
    """
    Texte de présentation de l'association, ou None s'il n'a jamais été saisi.

    None (et non un texte de repli) : la page « À propos » masque alors la
    section entière, titre compris.
    """
    return lire_parametre(conn, CLE_ASSOCIATION_PRESENTATION)


def lire_contact_association(conn: sqlite3.Connection) -> str | None:
    """
    Adresse de contact de l'association, ou None si elle n'a jamais été saisie.

    Même règle que la présentation : absente, la section « Contact » de la page
    « À propos » disparaît en entier.
    """
    return lire_parametre(conn, CLE_ASSOCIATION_CONTACT)


def lire_depot_url(conn: sqlite3.Connection) -> str:
    """
    URL du dépôt du code source. Ne renvoie jamais None ni une chaîne vide.

    Cascade : valeur en base -> variable d'environnement DEPOT_URL -> l'URL du
    dépôt d'origine (`app.config.DEPOT_URL`, seul domicile de ce littéral).

    Import fait DANS la fonction, comme pour `lire_nom_association` : la valeur
    est relue à chaque appel (un test qui la remplace est donc pris en compte)
    et aucun cycle d'import ne peut naître de ce sens de dépendance.
    """
    from app.config import DEPOT_URL

    return lire_parametre(conn, CLE_ASSOCIATION_DEPOT) or DEPOT_URL


def paragraphes(texte: str | None) -> list[str]:
    """
    Découpe un texte saisi en administration en blocs de paragraphes.

    Le gabarit émet un `<p>` par bloc et Jinja en ÉCHAPPE le contenu : c'est ce
    qui permet d'offrir un texte multi-ligne sans jamais accepter de HTML. Pas
    de `|safe`, pas de markdown, aucune balise interprétée — un `<b>` saisi ici
    s'affiche tel quel, comme du texte.

    Séparateur : la ligne vide, convention universelle du texte brut. Les sauts
    de ligne simples sont conservés à l'intérieur d'un bloc (le gabarit ne les
    rend pas visibles, mais ils ne cassent rien) ; les blocs vides sont ignorés,
    si bien que trois lignes vides d'affilée ne produisent pas de paragraphe
    fantôme. Texte absent ou entièrement blanc -> liste vide, ce que l'appelant
    interprète comme « rien à afficher ».
    """
    if not texte:
        return []
    blocs = re.split(r"\n\s*\n", texte.replace("\r\n", "\n").replace("\r", "\n"))
    return [bloc.strip() for bloc in blocs if bloc.strip()]


def normaliser_contact_association(saisie: str) -> str | None:
    """
    Normalise une adresse de contact, ou None si elle ne ressemble pas à une
    adresse e-mail.

    POURQUOI UN CONTRÔLE ICI. Cette valeur atterrit dans un `mailto:` de la
    page « À propos ». On ne cherche pas à valider une adresse au sens de la
    RFC 5322 — c'est un puits sans fond, et une adresse syntaxiquement parfaite
    peut très bien ne pas exister : on refuse ce qui ne PEUT PAS être une
    adresse, pour qu'un bureau qui se trompe de champ le voie tout de suite
    plutôt que de publier un lien mort.

    Normalisation : espaces de bord retirés, et refus s'il reste un espace ou un
    saut de ligne À L'INTÉRIEUR (une adresse n'en contient pas, et un blanc dans
    un attribut d'URL est exactement ce qui sert à en sortir). Exigences :
    exactement un `@`, quelque chose de part et d'autre, et un point dans la
    partie domaine. La casse est laissée telle quelle : la partie locale d'une
    adresse est, formellement, sensible à la casse.

    Renvoie None pour une saisie vide comme pour une saisie invalide : c'est
    l'APPELANT qui distingue les deux (une saisie vide veut dire « efface »,
    voir la route POST /admin/identite).
    """
    valeur = saisie.strip()
    if not valeur:
        return None
    if any(c.isspace() for c in valeur):
        return None
    if valeur.count("@") != 1:
        return None
    locale, _, domaine = valeur.partition("@")
    if not locale or not domaine or "." not in domaine:
        return None
    if domaine.startswith(".") or domaine.endswith("."):
        return None
    return valeur[:LONGUEUR_CONTACT_ASSOCIATION]


def normaliser_depot_url(saisie: str) -> str | None:
    """
    Normalise l'URL du dépôt, ou None si son schéma n'est pas `http://` ou
    `https://`.

    POURQUOI CE CONTRÔLE EST UNE MESURE DE SÉCURITÉ, et pas une coquetterie :
    cette valeur atterrit telle quelle dans un `href`. Sans ce filtre, un
    `javascript:...` saisi depuis l'administration deviendrait un script
    exécuté chez chaque visiteur de la page « À propos » — Jinja échappe le
    CONTENU d'un attribut, il ne juge pas du schéma d'une URL. Les autres
    schémas dangereux (`data:`, `vbscript:`) tombent par la même règle : on
    n'énumère pas ce qui est interdit, on n'autorise que deux schémas.

    Renvoie None pour une saisie vide comme pour un schéma refusé : c'est
    l'APPELANT qui distingue les deux (une saisie vide veut dire « efface,
    reprends le repli »).
    """
    valeur = saisie.strip()
    if not valeur:
        return None
    if any(c.isspace() for c in valeur):
        return None
    if not re.match(r"^https?://\S", valeur, re.IGNORECASE):
        return None
    return valeur[:LONGUEUR_DEPOT_ASSOCIATION]


def lien_journal_versions(depot_url: str) -> str | None:
    """
    Lien vers le CHANGELOG du dépôt, ou None si l'URL n'est pas un dépôt GitHub.

    `<dépôt>/blob/main/CHANGELOG.md` est une forme d'URL propre à GitHub. Tant
    que l'adresse du dépôt était en dur, la construire était sans risque ; elle
    est désormais réglable et peut désigner une autre forge (GitLab utilise
    `/-/blob/`, Gitea `/src/branch/`, un dépôt auto-hébergé fait ce qu'il veut),
    où ce lien mènerait à une page d'erreur SANS que personne s'en aperçoive.

    Retenu : n'afficher ce lien que si l'on sait le construire, c'est-à-dire
    sur github.com, et l'omettre sinon. Le lien vers le dépôt lui-même, lui,
    reste toujours affiché — c'est celui qu'exige la GPL, et le journal des
    versions se trouve depuis la page d'accueil du dépôt. Les alternatives
    écartées sont discutées dans interne/comptes-rendus/lot2-apropos.md.
    """
    from urllib.parse import urlparse

    try:
        hote = (urlparse(depot_url).hostname or "").lower()
    except ValueError:  # URL non analysable (IPv6 malformée, port illégal…)
        return None
    if hote not in ("github.com", "www.github.com"):
        return None
    return f"{depot_url.rstrip('/')}/blob/main/CHANGELOG.md"


# ---------------------------------------------------------------------------
# La couleur de thème
# ---------------------------------------------------------------------------
# Même domicile et même patron que les réglages ci-dessus, avec une différence
# de nature : ce n'est pas un texte que l'on affiche, c'est une valeur qui
# entre dans la FEUILLE DE STYLE de toutes les pages. Trois conséquences, qui
# expliquent la forme de ce qui suit.
#
# 1. UNE SEULE VALEUR EST SAISIE, LES SIX AUTRES SONT CALCULÉES. Le thème
#    compte sept variables CSS (voir le `:root` d'app/static/css/style.css).
#    Demander sept couleurs à un bureau non technicien produirait tôt ou tard
#    un bandeau illisible. La dérivation passe par la teinte et la saturation
#    (HSL), CONSERVÉES, et impose la seule luminosité : c'est ce qui garde la
#    couleur choisie reconnaissable dans ses nuances. Le mélange naïf vers le
#    blanc, lui, est à proscrire — il vire au gris et perd la teinte.
# 2. LA COULEUR DU TEXTE N'EST JAMAIS UN CHOIX. Noir ou blanc, selon celui qui
#    contraste le mieux avec la couleur choisie au sens WCAG. C'est ce qui
#    garantit qu'AUCUNE saisie ne peut rendre le bandeau illisible : le pire
#    cas possible de cette règle est 4,58:1, au-dessus du minimum de 4,5:1.
#    Son pendant, pour la couleur employée COMME texte ou comme contour sur
#    un fond clair, est `couleur_lisible_sur_clair` : la couleur choisie si
#    elle s'y lit, une version assombrie sinon (lot-12-pré-production, ACC-02).
# 3. LE CALCUL EST FAIT ICI, EN PYTHON, PAS EN CSS. `color-mix()` et les
#    fonctions de couleur récentes feraient le même travail en une ligne, mais
#    seulement sur un navigateur récent : sur le téléphone d'un bénévole qui ne
#    l'est pas, le bandeau perdrait ses nuances sans que personne le sache. Le
#    serveur envoie sept valeurs hexadécimales, comprises partout.
CLE_ASSOCIATION_COULEUR = "asso_couleur"

# Le thème par défaut. SEUL DOMICILE de ce littéral côté Python — la valeur est
# aussi écrite dans le `:root` d'app/static/css/style.css, qui fait foi tant
# qu'aucune couleur n'est réglée (rien n'est alors injecté, et le fichier reste
# en cache). Cette duplication est inévitable — une feuille de style statique ne
# peut pas lire la base — et elle est VERROUILLÉE PAR UN TEST
# (tests/test_theme.py) qui compare les deux valeurs.
COULEUR_ASSOCIATION_DEFAUT = "#2a2724"

# Forme acceptée : exactement `#rrggbb`. Volontairement stricte — ni `#rgb`, ni
# `rgb(...)`, ni un nom de couleur CSS : cette valeur est écrite dans un
# `<style>` en ligne, et une forme libre y serait une porte d'entrée. Le refus
# est visible (message clair, rien d'enregistré), jamais silencieux.
_MOTIF_COULEUR = re.compile(r"^#[0-9a-fA-F]{6}$")


def normaliser_couleur_association(saisie: str) -> str | None:
    """
    Normalise une couleur saisie, ou None si ce n'est pas un `#rrggbb`.

    Renvoie None pour une saisie vide comme pour une saisie refusée : c'est
    l'APPELANT qui distingue les deux (une saisie vide veut dire « efface,
    reprends le thème par défaut »), exactement comme pour le contact et l'URL
    du dépôt ci-dessus.

    La casse est ramenée en minuscules : `#AABBCC` et `#aabbcc` sont la même
    couleur, et deux écritures d'une même valeur produiraient sinon une ligne
    de journal annonçant une modification qui n'en est pas une.
    """
    valeur = saisie.strip()
    if not valeur or not _MOTIF_COULEUR.match(valeur):
        return None
    return valeur.lower()


def lire_couleur_association(conn: sqlite3.Connection) -> str | None:
    """
    Couleur de thème réglée, ou None si aucune ne l'est.

    None, et non `COULEUR_ASSOCIATION_DEFAUT` : « aucune couleur réglée » doit
    rester distinguable de « la couleur par défaut a été saisie », parce que
    c'est ce qui décide si l'on injecte quelque chose dans les pages ou non.

    La valeur relue en base repasse par `normaliser_couleur_association`. Ce
    n'est pas de la méfiance envers la route qui l'a écrite : c'est le point de
    passage obligé vers un `<style>`, et il ne doit y avoir AUCUN chemin — une
    restauration de sauvegarde, un import, une écriture directe dans le
    fichier SQLite — par lequel autre chose qu'un `#rrggbb` en ressorte.
    """
    return normaliser_couleur_association(
        lire_parametre(conn, CLE_ASSOCIATION_COULEUR) or "")


def _luminance_relative(couleur: str) -> float:
    """Luminance relative WCAG d'un `#rrggbb` (0 = noir, 1 = blanc)."""
    canaux = [int(couleur[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lineaires = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
                 for c in canaux]
    return (0.2126 * lineaires[0] + 0.7152 * lineaires[1] + 0.0722 * lineaires[2])


def contraste(couleur_a: str, couleur_b: str) -> float:
    """
    Rapport de contraste WCAG entre deux `#rrggbb` (de 1:1 à 21:1).

    Sert à choisir la couleur du texte du bandeau, et à le VÉRIFIER dans les
    tests : le seuil de 4,5:1 est une promesse faite au guide administrateur
    (« aucune couleur choisie ne peut rendre le bandeau illisible »), elle doit
    être contrôlable ailleurs que dans un commentaire.
    """
    a, b = _luminance_relative(couleur_a), _luminance_relative(couleur_b)
    clair, sombre = max(a, b), min(a, b)
    return (clair + 0.05) / (sombre + 0.05)


def couleur_texte_sur(fond: str) -> str:
    """
    Noir ou blanc, celui des deux qui contraste le mieux avec `fond`.

    JAMAIS un choix de l'utilisateur : c'est la seule façon de garantir que le
    bandeau reste lisible quelle que soit la couleur réglée. Le pire cas de
    cette règle est le point où les deux contrastes s'égalent (luminance
    relative ≈ 0,179), et il vaut encore 4,58:1 — au-dessus du minimum WCAG AA
    de 4,5:1. Autrement dit : aucune saisie ne peut faire descendre le bandeau
    sous le seuil.
    """
    if contraste(fond, "#ffffff") >= contraste(fond, "#000000"):
        return "#ffffff"
    return "#000000"


# Seuil WCAG AA d'un texte de taille courante. Les puces de filtre et l'aide
# en ligne sont en petits caractères : on vise donc 4,5:1 partout, sans faire
# de cas particulier pour le numéro de pochette (5 rem, qui se contenterait de
# 3:1) — une seule règle, et le contour de focus (3:1 exigé) en profite.
CONTRASTE_TEXTE_MIN = 4.5

# Les fonds clairs FIXES sur lesquels `--primaire-lisible` est posée : le
# blanc des cartes, le gris de la page (`body` d'app/static/css/style.css) et
# le vert pâle du résultat de prêt (`--vert-clair`, fond du numéro de pochette
# du transfert). Les deux autres, `--primaire-fond` et `--primaire-fond-leger`,
# dépendent de la couleur choisie et sont ajoutés au calcul. Duplication de
# littéraux inévitable (une feuille statique ne lit pas Python), VERROUILLÉE
# par tests/test_contrastes.py, qui relit style.css.
FONDS_CLAIRS_FIXES = ("#ffffff", "#f1f3f4", "#e6f4ea")


def couleur_lisible_sur_clair(couleur: str, fonds: tuple[str, ...]) -> str:
    """
    `couleur` si elle atteint `CONTRASTE_TEXTE_MIN` sur CHACUN des `fonds`,
    sinon la même teinte et la même saturation, assombrie juste assez.

    Pendant de `couleur_texte_sur`, qu'elle complète sans le remplacer : celle-
    là garantit le texte posé SUR la couleur choisie (le bandeau), celle-ci la
    couleur choisie posée COMME texte ou comme contour sur un fond clair (le
    numéro du transfert, les chiffres, les puces, le contour de focus). Sans
    elle, un jaune pâle réglé par le bureau tombait à 1,2:1 sur blanc.

    Une couleur qui se lit déjà n'est PAS modifiée : c'est la couleur de la
    charte, on n'y touche que si elle ne se lit pas. La recherche descend la
    luminosité HSL par pas de 0,5 point ; elle s'arrête toujours, puisque le
    noir atteint au moins 18:1 sur le plus sombre des fonds clairs du site.
    """
    import colorsys

    def suffit(valeur: str) -> bool:
        return min(contraste(valeur, fond) for fond in fonds) >= CONTRASTE_TEXTE_MIN

    if suffit(couleur):
        return couleur
    rouge, vert, bleu = (int(couleur[i:i + 2], 16) / 255 for i in (1, 3, 5))
    teinte, lum, sat = colorsys.rgb_to_hls(rouge, vert, bleu)
    while lum > 0:
        lum = max(0.0, lum - 0.005)
        r, v, b = colorsys.hls_to_rgb(teinte, lum, sat)
        candidate = "#%02x%02x%02x" % (round(r * 255), round(v * 255), round(b * 255))
        if suffit(candidate):
            return candidate
    return "#000000"


def nuances_theme(couleur: str) -> dict[str, str]:
    """
    Les sept valeurs du thème, dérivées de la seule couleur saisie.

    Teinte et saturation CONSERVÉES, luminosité imposée (voir l'en-tête de
    section) :

    - `survol`     : luminosité + 12 points, ou − 12 points si la couleur est
      déjà claire (au-dessus de 50 %). L'écart compte plus que son sens : le
      bouton primaire s'ÉCLAIRCIT au survol, ce qui se voit sur une couleur
      sombre là où un assombrissement ne se verrait pas — mais sur une couleur
      très claire, ajouter 12 points donnerait du blanc pur, et le bouton
      disparaîtrait au survol sur une page blanche. Le sens s'inverse alors.
      Et il s'inverse AUSSI quand le sens habituel ferait passer le texte du
      bouton (`texte`, inchangé au survol) sous 4,5:1 : un bleu moyen sous
      texte blanc tombait à 4,2:1 en s'éclaircissant, un gris moyen sous texte
      noir à 3,4:1 en s'assombrissant (lot-12-pré-production). Le sens opposé
      ÉLOIGNE toujours la nuance de la couleur du texte, il ne peut donc pas
      échouer ;
    - `clair`      : luminosité 62 %, saturation + 10 — usage DÉCORATIF
      seulement (bordure de survol d'une carte) : à
      cette luminosité, le contraste sur blanc tourne autour de 2,5:1, en
      dessous des 3:1 d'un élément porteur d'information ;
    - `fond`       : luminosité 94 %, saturation + 25 — aplats teintés (puces
      de filtre) ;
    - `fond_leger` : luminosité 97 %, même saturation — aplats les plus pâles ;
    - `lisible`    : la couleur employée comme TEXTE ou CONTOUR sur fond clair,
      voir `couleur_lisible_sur_clair` — elle-même dès qu'elle s'y lit.

    Le supplément de saturation des trois dernières n'est pas une coquetterie :
    sans lui, une couleur très désaturée donne des aplats parfaitement gris,
    et le thème ne se voit plus nulle part ailleurs que sur le bandeau.
    """
    import colorsys

    rouge, vert, bleu = (int(couleur[i:i + 2], 16) / 255 for i in (1, 3, 5))
    teinte, lum, sat = colorsys.rgb_to_hls(rouge, vert, bleu)

    def compose(luminosite: float, supplement_sat: float = 0.0) -> str:
        r, v, b = colorsys.hls_to_rgb(
            teinte, max(0.0, min(1.0, luminosite)), min(1.0, sat + supplement_sat))
        return "#%02x%02x%02x" % (round(r * 255), round(v * 255), round(b * 255))

    texte = couleur_texte_sur(couleur)
    survol = compose(lum + 0.12 if lum <= 0.5 else lum - 0.12)
    if contraste(survol, texte) < CONTRASTE_TEXTE_MIN:
        survol = compose(lum - 0.12 if lum <= 0.5 else lum + 0.12)
    fond, fond_leger = compose(0.94, 0.25), compose(0.97, 0.25)

    return {
        "primaire": couleur,
        "survol": survol,
        "clair": compose(0.62, 0.10),
        "fond": fond,
        "fond_leger": fond_leger,
        "texte": texte,
        "lisible": couleur_lisible_sur_clair(
            couleur, FONDS_CLAIRS_FIXES + (fond, fond_leger)),
    }


def theme_association() -> dict:
    """
    Ce qu'il faut au gabarit de base pour habiller TOUTES les pages :

    - `couleur` : la couleur effective, toujours un `#rrggbb` — celle qui part
      dans le `<meta name="theme-color">`, qui ne peut pas porter une variable
      CSS et a donc besoin d'une valeur ;
    - `style`   : le contenu du `<style>` en ligne qui redéfinit les sept
      variables sur `:root`, ou **None** si aucune couleur n'est réglée. None
      et non le thème par défaut : dans ce cas le `:root` d'app/static/css/
      style.css fait foi, et n'injecter RIEN évite d'alourdir chaque page d'une
      redéfinition qui ne changerait rien.

    Sans connexion en paramètre, comme `nom_association` et pour la même raison
    (seule la requête est disponible au rendu d'un gabarit), et avec la même
    mise en garde : ne PAS l'appeler depuis un service qui reçoit déjà une
    connexion, ni depuis un service d'un autre module.

    NE LÈVE JAMAIS : elle est appelée à chaque rendu de page, y compris celui
    de la page d'erreur 500, où la base peut précisément être en cause. Toute
    lecture qui échoue retombe sur le thème par défaut, donc sur « rien à
    injecter » — une page sans couleur d'association vaut mieux qu'une page
    d'erreur qui ne s'affiche pas.
    """
    couleur = None
    try:
        from app.db import get_connection

        conn = get_connection()
        try:
            couleur = lire_couleur_association(conn)
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - repli volontairement total, voir docstring
        couleur = None

    if couleur is None:
        return {"couleur": COULEUR_ASSOCIATION_DEFAUT, "style": None}

    n = nuances_theme(couleur)
    return {
        "couleur": couleur,
        "style": (
            ":root{"
            f"--primaire:{n['primaire']};"
            f"--primaire-survol:{n['survol']};"
            f"--primaire-clair:{n['clair']};"
            f"--primaire-fond:{n['fond']};"
            f"--primaire-fond-leger:{n['fond_leger']};"
            f"--primaire-texte:{n['texte']};"
            f"--primaire-lisible:{n['lisible']}"
            "}"
        ),
    }


# ===========================================================================
# Identité de l'événement (nom + date), réglée depuis /admin/evenement
# ===========================================================================
# Deux réglages, deux clés voisines dans `parametres` (base de PRÊT) :
# - `evenement_date` : premier jour, borne de la frise et de la grille du
#   programme (lue directement par ses appelants historiques) ;
# - `evenement_nom`  : le nom de l'édition (« Festival du Jeu 2026 »), rappelé
#   sur les surfaces publiques.
#
# UN SEUL DOMICILE POUR LA LECTURE DU NOM. Il est lu depuis les gabarits (global
# Jinja), depuis l'écran de salle, depuis le module programme et depuis les deux
# routes `.ics` : quatre appelants, dont deux n'ont pas de connexion de prêt en
# main. D'où le couple ci-dessous plutôt qu'un `lire_parametre(conn,
# "evenement_nom")` recopié partout — le projet a déjà payé ce motif ailleurs
# (double domicile des index uniques, duplication de la logique d'expiration
# d'annonce).
#
# ⚠️ Si le nom de l'édition devait un jour vivre ailleurs que dans cette clé
# (dans une table d'éditions, par exemple), c'est ce couple de fonctions
# qu'il faudra faire pointer ailleurs, pas une dizaine d'appels dispersés.
CLE_EVENEMENT_NOM = "evenement_nom"

# Longueur maximale du nom. C'est aussi le titre affiché sur l'écran de salle
# (voir `live.titre_ecran`) : il doit rester lisible de loin sur une seule ligne.
LONGUEUR_NOM_EVENEMENT = 80


def lire_nom_evenement(conn: sqlite3.Connection) -> str | None:
    """
    Nom de l'événement, ou None s'il n'a jamais été renseigné.

    None (et non une chaîne vide ou un libellé de repli) : les appelants doivent
    pouvoir ne RIEN afficher du tout, conformément à la règle « ne jamais
    afficher une valeur absente » déjà appliquée au rangement et à l'annonce de
    l'écran de salle. Une base où la clé n'a jamais été écrite se comporte donc
    exactement comme avant l'introduction du réglage.
    """
    return lire_parametre(conn, CLE_EVENEMENT_NOM)


def nom_evenement() -> str | None:
    """
    Même valeur que `lire_nom_evenement`, pour les appelants qui n'ont PAS de
    connexion de prêt en main : le global Jinja (les gabarits ne disposent que
    de la requête) et les routes des modules tournois/programme, qui travaillent
    sur une autre base.

    Même exception délibérée à la convention `conn` en paramètre que
    `rangement_visible`/`rangement_actif`, et même parade : une connexion ouverte
    puis refermée ici. Ne PAS appeler depuis un service qui reçoit déjà une
    connexion — utiliser `lire_nom_evenement` (les services ne traversent jamais
    les bases : l'indépendance des trois bases est un invariant du projet).
    """
    from app.db import get_connection

    conn = get_connection()
    try:
        return lire_nom_evenement(conn)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Qui peut inscrire à un tournoi (réglé depuis /admin/evenement)
# ---------------------------------------------------------------------------
# Troisième réglage de l'identité de l'événement, même domicile et même patron
# de lecture que le nom ci-dessus. Deux valeurs seulement :
#   absent / "visiteurs"  — n'importe qui s'inscrit en ligne (comportement
#                           historique, donc défaut : une base où la clé n'a
#                           jamais été écrite se comporte exactement comme
#                           avant) ;
#   "benevoles"           — l'inscription passe par un bénévole. La page d'un
#                           tournoi reste PUBLIQUE et complète (horaire, lieu,
#                           places, classement, ajout à l'agenda) : seul le
#                           bouton « S'inscrire » disparaît pour un visiteur.
#
# Le réglage est GLOBAL, et se combine avec la case « Inscription en ligne » de
# chaque tournoi : la case ferme les inscriptions d'un tournoi précis, ce
# réglage-ci décide de qui peut les prendre quand elles sont ouvertes.
#
# ⚠️ La valeur vit dans la base de PRÊT alors que les tournois ont la leur.
# C'est la ROUTE qui lit ce réglage et le transmet ; aucun service du module
# tournois n'ouvre la base de prêt (l'indépendance des trois bases est un
# invariant du projet, déjà tenue pour le nom d'événement dans les `.ics`).
CLE_INSCRIPTION_TOURNOI = "tournoi_inscription"
INSCRIPTION_TOURNOI_VALEURS = ("visiteurs", "benevoles")


def lire_inscription_tournoi(conn: sqlite3.Connection) -> str:
    """
    Qui peut s'inscrire en ligne à un tournoi : « visiteurs » ou « benevoles ».

    Toute valeur absente ou inattendue retombe sur « visiteurs » — le réglage
    ne doit jamais fermer les inscriptions par accident, et une base d'avant
    son introduction n'en porte aucune trace.
    """
    valeur = lire_parametre(conn, CLE_INSCRIPTION_TOURNOI)
    return valeur if valeur in INSCRIPTION_TOURNOI_VALEURS else "visiteurs"


def inscription_tournoi_reservee() -> bool:
    """
    True si les inscriptions aux tournois sont réservées aux bénévoles.

    Pendant de `nom_evenement` : ouvre et referme sa propre connexion, pour les
    appelants qui n'ont pas de connexion de PRÊT en main — ici les routes du
    module tournois. Même mise en garde : ne pas l'appeler depuis un service
    qui reçoit déjà une connexion.
    """
    from app.db import get_connection

    conn = get_connection()
    try:
        return lire_inscription_tournoi(conn) == "benevoles"
    finally:
        conn.close()


# ===========================================================================
# Rangement des boîtes (voir docs/conception-rangement.md)
# ===========================================================================
# Deux contextes (§2) : "evenement" (texte libre, colonne exemplaires.
# emplacement_evenement) et "local" (liste gérée ici, FK exemplaires.
# emplacement_local_id -> emplacements_rangement). Un seul réglage global
# ("rangement_contexte") détermine lequel les écrans lisent/écrivent.
# Sans effet sur la logique de prêt/pochettes : ces fonctions ne touchent
# jamais aux tables prets/pochettes.
RANGEMENT_CONTEXTES = ("evenement", "local")
RANGEMENT_CONTEXTE_DEFAUT = "evenement"

# Visibilité de l'emplacement sur le catalogue / la fiche publique (§7).
# L'écran de retour bénévole (derrière le jeton) n'est JAMAIS concerné par ce
# réglage : il affiche toujours l'emplacement.
RANGEMENT_VISIBILITES = ("tous", "benevoles", "admin")
RANGEMENT_VISIBILITE_DEFAUT = "benevoles"


def rangement_contexte(conn: sqlite3.Connection) -> str:
    """Contexte de rangement actif : "evenement" (défaut) ou "local"."""
    return lire_parametre(conn, "rangement_contexte", RANGEMENT_CONTEXTE_DEFAUT)


def rangement_contexte_effectif(conn: sqlite3.Connection, instant=None) -> str:
    """
    Le contexte du MODE RANGEMENT AU SCANNER, et de lui seul (série soirees,
    lot 3) : « local » pendant un rendez-vous hors événement EN COURS
    (`frequentation.rendez_vous_en_cours`, réutilisée), sinon la bascule
    `rangement_contexte`. Au lieu, on range au local : les jeux y vivent
    entre deux soirées, quelle que soit la bascule laissée sur « événement ».

    Les autres lectures de la bascule (emplacement affiché au retour d'un
    prêt, boîtes non rangées, écrans du bureau) ne passent PAS par ici :
    inventaire classé au compte rendu du lot soirees-3, figé par un test.
    """
    return _rendez_vous_et_contexte(conn, instant)[1]


def _rendez_vous_et_contexte(conn: sqlite3.Connection, instant=None) -> tuple[list, str]:
    """(rendez-vous en cours, contexte effectif du mode rangement)."""
    from app import frequentation  # import local : frequentation importe services

    en_cours = frequentation.rendez_vous_en_cours(conn, instant)
    return en_cours, ("local" if en_cours else rangement_contexte(conn))


def ecrire_rangement_contexte(conn: sqlite3.Connection, contexte: str) -> None:
    if contexte not in RANGEMENT_CONTEXTES:
        raise ValueError(f"Contexte de rangement invalide : {contexte!r}")
    ecrire_parametre(conn, "rangement_contexte", contexte)


def rangement_visibilite(conn: sqlite3.Connection) -> str:
    """Visibilité publique de l'emplacement : "tous"/"benevoles" (défaut)/"admin"."""
    return lire_parametre(conn, "rangement_visibilite", RANGEMENT_VISIBILITE_DEFAUT)


def ecrire_rangement_visibilite(conn: sqlite3.Connection, visibilite: str) -> None:
    if visibilite not in RANGEMENT_VISIBILITES:
        raise ValueError(f"Visibilité de rangement invalide : {visibilite!r}")
    ecrire_parametre(conn, "rangement_visibilite", visibilite)


def lister_emplacements_rangement(conn: sqlite3.Connection) -> list[dict]:
    """
    Liste complète (actifs + archivés) des emplacements locaux, triée par
    ordre d'affichage puis nom, avec le nombre de boîtes qui pointent vers
    chacun (`usage_count`) — sert à décider si la suppression dure est
    proposée (§5).
    """
    rows = conn.execute(
        """
        SELECT e.id_emplacement, e.nom, e.actif, e.ordre,
               COUNT(x.id_exemplaire) AS usage_count
        FROM emplacements_rangement e
        LEFT JOIN exemplaires x ON x.emplacement_local_id = e.id_emplacement
        GROUP BY e.id_emplacement
        ORDER BY e.ordre, e.nom COLLATE NOCASE
        """
    ).fetchall()
    return [dict(r) for r in rows]


def emplacements_actifs(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """
    Emplacements locaux ACTIFS, triés pour l'affichage dans un menu déroulant
    (mode rangement au scanner, fiche admin, page des manques — étapes
    suivantes). Les archivés en sont exclus (mais restent affichés là où ils
    sont déjà pointés, voir §5).
    """
    return conn.execute(
        "SELECT id_emplacement, nom FROM emplacements_rangement "
        "WHERE actif = 1 ORDER BY ordre, nom COLLATE NOCASE"
    ).fetchall()


def get_emplacement_rangement(conn: sqlite3.Connection, id_emplacement: int) -> sqlite3.Row | None:
    """Une ligne de `emplacements_rangement` (actif ou archivé), ou None."""
    return conn.execute(
        "SELECT * FROM emplacements_rangement WHERE id_emplacement = ?",
        (id_emplacement,),
    ).fetchone()


def creer_emplacement_rangement(conn: sqlite3.Connection, nom: str) -> int | None:
    """Ajoute un emplacement en fin de liste (ordre = max + 1). None si nom vide."""
    nom_normalise = " ".join(nom.split())
    if not nom_normalise:
        return None
    (max_ordre,) = conn.execute(
        "SELECT COALESCE(MAX(ordre), -1) FROM emplacements_rangement"
    ).fetchone()
    curseur = conn.execute(
        "INSERT INTO emplacements_rangement (nom, actif, ordre) VALUES (?, 1, ?)",
        (nom_normalise, max_ordre + 1),
    )
    conn.commit()
    return curseur.lastrowid


def obtenir_ou_creer_emplacement_rangement(
    conn: sqlite3.Connection, nom: str
) -> tuple[int, bool] | None:
    """
    Trouve un emplacement existant par nom (comparaison insensible à la
    casse/aux espaces, actif OU archivé) ou le crée. `(id, cree)` — `cree`
    indique si une nouvelle ligne a été ajoutée. None si `nom` est vide.

    Utilisé par l'écran admin (bouton « Ajouter », évite les doublons si on
    retape un nom déjà présent) et par l'import CSV (étape 7, §4.b : création
    tolérante d'un emplacement local inconnu, signalée dans le compte-rendu).
    """
    nom_normalise = " ".join(nom.split())
    if not nom_normalise:
        return None
    existant = conn.execute(
        "SELECT id_emplacement FROM emplacements_rangement "
        "WHERE TRIM(nom) = ? COLLATE NOCASE",
        (nom_normalise,),
    ).fetchone()
    if existant:
        return existant["id_emplacement"], False
    return creer_emplacement_rangement(conn, nom_normalise), True


def renommer_emplacement_rangement(conn: sqlite3.Connection, id_emplacement: int, nom: str) -> bool:
    """
    Renomme (répercuté automatiquement partout via la FK, §5). False si `nom`
    est vide (rien n'est modifié).
    """
    nom_normalise = " ".join(nom.split())
    if not nom_normalise:
        return False
    conn.execute(
        "UPDATE emplacements_rangement SET nom = ? WHERE id_emplacement = ?",
        (nom_normalise, id_emplacement),
    )
    conn.commit()
    return True


def archiver_emplacement_rangement(conn: sqlite3.Connection, id_emplacement: int) -> None:
    """
    Retrait doux (§5) : disparaît des menus de saisie, mais les boîtes qui le
    pointent gardent leur référence (affichée « archivé » côté admin).
    """
    conn.execute(
        "UPDATE emplacements_rangement SET actif = 0 WHERE id_emplacement = ?",
        (id_emplacement,),
    )
    conn.commit()


def reactiver_emplacement_rangement(conn: sqlite3.Connection, id_emplacement: int) -> None:
    """Annule un archivage : redevient proposé dans les menus de saisie."""
    conn.execute(
        "UPDATE emplacements_rangement SET actif = 1 WHERE id_emplacement = ?",
        (id_emplacement,),
    )
    conn.commit()


def compteur_usage_emplacement_rangement(conn: sqlite3.Connection, id_emplacement: int) -> int:
    """Nombre de boîtes qui pointent actuellement vers cet emplacement local."""
    (n,) = conn.execute(
        "SELECT COUNT(*) FROM exemplaires WHERE emplacement_local_id = ?",
        (id_emplacement,),
    ).fetchone()
    return n


def supprimer_emplacement_rangement(conn: sqlite3.Connection, id_emplacement: int) -> bool:
    """
    Suppression DURE (§5) : refusée (False, rien n'est modifié) si au moins
    une boîte, un lieu, un rendez-vous ou une sortie de valise pointe encore
    vers cet emplacement — jamais de FK orpheline.
    """
    if compteur_usage_emplacement_rangement(conn, id_emplacement) > 0:
        return False
    # Un lieu, un rendez-vous ou une sortie de valise qui le porte (série
    # soirees) : refusé aussi, sans quoi la clé étrangère levait une erreur
    # brute.
    if conn.execute(
        "SELECT 1 FROM lieux_rendez_vous WHERE id_emplacement = ? "
        "UNION ALL SELECT 1 FROM rendez_vous_emplacements WHERE id_emplacement = ? "
        # Une valise qui a des sorties (lot soirees-4) : leur historique la porte.
        "UNION ALL SELECT 1 FROM sorties_valise WHERE id_emplacement = ?",
        (id_emplacement, id_emplacement, id_emplacement),
    ).fetchone():
        return False
    conn.execute(
        "DELETE FROM emplacements_rangement WHERE id_emplacement = ?",
        (id_emplacement,),
    )
    conn.commit()
    return True


def deplacer_emplacement_rangement(conn: sqlite3.Connection, id_emplacement: int, sens: str) -> None:
    """
    Échange la position d'un emplacement avec son voisin immédiat dans la
    liste triée (`sens` = "haut" ou "bas"). Sans effet s'il est déjà en bout
    de liste ou si `id_emplacement` est inconnu. Travaille sur la POSITION
    dans la liste triée (pas la valeur brute d'`ordre`) : robuste même si deux
    lignes partagent le même `ordre`.
    """
    lignes = conn.execute(
        "SELECT id_emplacement, ordre FROM emplacements_rangement "
        "ORDER BY ordre, nom COLLATE NOCASE"
    ).fetchall()
    ids = [r["id_emplacement"] for r in lignes]
    if id_emplacement not in ids:
        return
    idx = ids.index(id_emplacement)
    voisin = idx - 1 if sens == "haut" else idx + 1
    if voisin < 0 or voisin >= len(ids):
        return
    a, b = lignes[idx], lignes[voisin]
    conn.execute(
        "UPDATE emplacements_rangement SET ordre = ? WHERE id_emplacement = ?",
        (b["ordre"], a["id_emplacement"]),
    )
    conn.execute(
        "UPDATE emplacements_rangement SET ordre = ? WHERE id_emplacement = ?",
        (a["ordre"], b["id_emplacement"]),
    )
    conn.commit()


def affecter_emplacement(
    conn: sqlite3.Connection, id_exemplaire: str, contexte: str, valeur
) -> dict | None:
    """
    Affecte l'emplacement ACTIF à une boîte — cœur du mode rangement au
    scanner (§4.a). `valeur` est le texte libre (contexte "evenement") ou
    l'`id_emplacement` (contexte "local", int).

    Permis quel que soit l'état de prêt de la boîte (une boîte sortie garde
    son étagère d'origine) : ne touche JAMAIS aux tables prets/pochettes.

    Une boîte RETIRÉE (lot comptoir-6) n'est pas touchée : elle n'a plus de
    place à recevoir. Ses infos sont rendues quand même, `retiree_le` posé,
    pour que l'écran le dise (`message_boite_retiree`) au lieu de confirmer.

    Returns:
        Les infos de la boîte (`info_exemplaire`, dont le nom du jeu — utile
        pour le message de confirmation), ou None si `id_exemplaire` est
        inconnu (rien n'est modifié, jamais bloquant).
    """
    info = info_exemplaire(conn, id_exemplaire)
    if info is None or info["retiree_le"]:
        return info
    colonne = "emplacement_local_id" if contexte == "local" else "emplacement_evenement"
    conn.execute(
        f"UPDATE exemplaires SET {colonne} = ? WHERE id_exemplaire = ?",
        (valeur, id_exemplaire),
    )
    conn.commit()
    return info


# Cookie d'appareil portant l'emplacement actif du mode rangement (§4.a de
# docs/conception-rangement.md). Défini ici plutôt que dans routes/scanner.py
# depuis que `base.html` doit lui aussi savoir si le mode est actif : le nom
# du cookie et sa résolution n'ont qu'un seul domicile.
COOKIE_RANGEMENT = "rangement_actif"


def valeur_cookie_rangement(contexte: str, valeur) -> str:
    """
    La valeur du cookie : le CONTEXTE, deux-points, puis le texte libre ou
    l'`id_emplacement` (« local:3 », « evenement:Étagère 2 »). Le contexte y
    est écrit depuis le lot soirees-3 : un cookie posé pendant un rendez-vous
    (local) et lu le lendemain (bascule sur « événement ») aurait sinon rangé
    les boîtes à un emplacement d'événement nommé « 3 », et inversement un
    texte « 12 » aurait désigné l'emplacement local n° 12.
    """
    return f"{contexte}:{valeur}"


def _lire_cookie_rangement(brut: str, bascule: str) -> tuple[str, str]:
    """
    (contexte, valeur) d'un cookie. Un cookie d'avant le lot soirees-3, sans
    préfixe, valait pour la bascule de l'époque : on le lit pour elle.
    """
    contexte, sep, reste = brut.partition(":")
    if sep and contexte in RANGEMENT_CONTEXTES:
        return contexte, reste
    return bascule, brut


def etat_rangement(conn: sqlite3.Connection, request) -> dict:
    """
    Résout le cookie `rangement_actif` par rapport au contexte EFFECTIF du
    mode rangement (`rangement_contexte_effectif` : le local pendant un
    rendez-vous en cours, sinon la bascule).

    Toujours résilient : une valeur devenue invalide (emplacement archivé ou
    supprimé entre-temps) est traitée comme « mode inactif », jamais comme
    une erreur. Un cookie posé pour l'AUTRE contexte (un texte libre posé
    avant un rendez-vous et lu pendant, un emplacement local posé pendant et
    lu après) n'affecte jamais rien : mode inactif, `incoherent` vrai, et
    l'écran demande de choisir un emplacement du bon contexte.

    Args:
        conn: connexion SQLite ouverte.
        request: requête (pour lire le cookie).

    Returns:
        dict avec :
        - "actif": bool — un emplacement est-il sélectionné pour ce contexte ?
        - "contexte": "evenement" ou "local" (le contexte effectif).
        - "label": libellé à afficher (nom d'emplacement ou texte libre), ou None.
        - "valeur": valeur à passer à `affecter_emplacement`, ou None.
        - "incoherent": bool — un cookie est là, mais pour l'autre contexte.
        - "pendant_rendez_vous": bool — un rendez-vous est en cours.
        - "rendez_vous": les identifiants des rendez-vous en cours.
    """
    en_cours, contexte = _rendez_vous_et_contexte(conn)
    brut = request.cookies.get(COOKIE_RANGEMENT)
    inactif = {"actif": False, "contexte": contexte, "label": None, "valeur": None,
               "incoherent": False, "pendant_rendez_vous": bool(en_cours),
               "rendez_vous": [r["id_rendez_vous"] for r in en_cours]}
    if not brut:
        return inactif
    contexte_cookie, valeur = _lire_cookie_rangement(brut, rangement_contexte(conn))
    if contexte_cookie != contexte:
        return {**inactif, "incoherent": True}
    if not valeur:
        return inactif

    if contexte == "local":
        try:
            id_emplacement = int(valeur)
        except ValueError:
            return inactif
        emplacement = get_emplacement_rangement(conn, id_emplacement)
        if emplacement is None:
            return inactif
        return {**inactif, "actif": True, "label": emplacement["nom"],
                "valeur": id_emplacement}

    # Contexte "evenement" : texte libre, la valeur du cookie EST le libellé.
    return {**inactif, "actif": True, "label": valeur, "valeur": valeur}


def rangement_actif(request) -> dict:
    """
    État du mode rangement pour l'appareil courant, à l'usage de `base.html`
    (bandeau global).

    Le mode rangement est mémorisé dans un cookie de 12 h et change la
    signification du geste central : tant qu'il est posé, scanner un QR RANGE
    la boîte au lieu d'ouvrir l'écran de prêt. Il n'était visible que sur
    `/scanner` ; un bénévole qui rangeait le matin et revenait à l'ouverture
    pouvait croire qu'il prêtait. D'où ce bandeau sur toutes les pages.

    Même exception à la convention `conn` en paramètre que `rangement_visible`
    (global Jinja : seule la requête est disponible), et même parade — une
    connexion ouverte puis refermée ici.

    Returns:
        Le dict de `etat_rangement` ; "actif" est False pour un visiteur non
        bénévole, quel que soit son cookie (le mode n'a de sens que derrière
        le jeton, qui protège /scanner).
    """
    from app import auth
    from app.db import get_connection

    if not auth.peut_ecrire(request):
        return {"actif": False, "contexte": None, "label": None, "valeur": None,
                "incoherent": False, "pendant_rendez_vous": False, "rendez_vous": []}
    conn = get_connection()
    try:
        return etat_rangement(conn, request)
    finally:
        conn.close()


def rangement_visible(request) -> bool:
    """
    Le catalogue / la fiche publique doivent-ils afficher l'emplacement pour
    CE visiteur ? Trois niveaux (§7 de docs/conception-rangement.md), lus
    depuis `rangement_visibilite` : "tous", "benevoles" (défaut), "admin".

    Exception délibérée à la convention `conn` en paramètre (voir en-tête du
    module) : cette fonction est un GLOBAL JINJA (enregistré dans
    app/templating.py, appelé depuis les gabarits comme
    `rangement_visible(request)`) — seule la requête y est disponible, comme
    pour `auth.peut_ecrire`/`modules.module_visible`, qui ouvrent chacun leur
    propre connexion pour la même raison. Peut aussi être appelée directement
    depuis une route (voir routes/catalogue.py::fiche).

    L'écran de retour bénévole (/pret/<id>) n'est PAS concerné par ce réglage
    (voir `emplacement_actuel`) : déjà derrière le jeton, il affiche toujours
    l'emplacement.
    """
    from app import admin_auth, auth
    from app.db import get_connection

    conn = get_connection()
    try:
        niveau = rangement_visibilite(conn)
    finally:
        conn.close()
    if niveau == "tous":
        return True
    if niveau == "admin":
        # Niveau « Bureau et administrateur » à l'écran (lot bureau-2) : la
        # valeur stockée reste "admin", une base d'avant garde son réglage.
        return admin_auth.bureau_ou_admin(request)
    return auth.peut_ecrire(request)  # "benevoles" (défaut)


def emplacement_actuel(conn: sqlite3.Connection, id_exemplaire: str) -> str | None:
    """
    Libellé d'affichage de l'emplacement de rangement ACTUEL d'une boîte,
    selon le contexte actif (§6/§9 de docs/conception-rangement.md) : texte
    libre en contexte "evenement", nom de l'emplacement local (même archivé —
    la boîte garde sa référence, §5) en contexte "local".

    Utilisé par l'écran de retour bénévole (/pret/<id>, résultats "rendu" et
    "rendu_sans_pochette") : None si rien n'est renseigné -> le gabarit n'affiche
    rien (jamais de "non renseigné" anxiogène, §6). Volontairement séparée de
    `info_exemplaire` (qui reste inchangée) pour ne pas faire fuiter les deux
    colonnes d'emplacement dans les gabarits publics qui réutilisent `info`.
    """
    contexte = rangement_contexte(conn)
    if contexte == "local":
        row = conn.execute(
            "SELECT er.nom FROM exemplaires x "
            "LEFT JOIN emplacements_rangement er ON er.id_emplacement = x.emplacement_local_id "
            "WHERE x.id_exemplaire = ?",
            (id_exemplaire,),
        ).fetchone()
        return row["nom"] if row and row["nom"] else None
    row = conn.execute(
        "SELECT emplacement_evenement FROM exemplaires WHERE id_exemplaire = ?",
        (id_exemplaire,),
    ).fetchone()
    return row["emplacement_evenement"] if row and row["emplacement_evenement"] else None


# ---------------------------------------------------------------------------
# Comptage des exemplaires SANS emplacement dans le contexte actif — sert au
# compteur de /admin/rangement, au message post-import de /admin/donnees, et
# (via `_clause_sans_emplacement`) à l'option « ne pas écraser » de
# l'affectation en lot (§13.4). La liste détaillée équivalente (grain
# exemplaire, ex-page des manques) a été remplacée par la vue « Ranger les
# jeux » au grain titre (§13, `rangement_par_titre` + la route
# /admin/rangement/ranger).
# ---------------------------------------------------------------------------
def _clause_sans_emplacement(contexte: str) -> str:
    """Fragment SQL (préfixe `x.`) : l'exemplaire n'a PAS d'emplacement dans ce contexte."""
    if contexte == "local":
        return "x.emplacement_local_id IS NULL"
    return "(x.emplacement_evenement IS NULL OR x.emplacement_evenement = '')"


def _filtre_manques(conn: sqlite3.Connection, q: str | None):
    """
    Construit (clause WHERE, params) du compteur des manques.

    Plus de filtre par catégorie (lot categories-2) : aucun appelant n'en
    passait depuis que « Ranger les jeux » a remplacé la page des manques.
    """
    contexte = rangement_contexte(conn)
    # Une boîte retirée n'a plus de place à recevoir (lot comptoir-6).
    conditions = [_clause_sans_emplacement(contexte), condition_au_parc("x")]
    params: list = []
    if q:
        conditions.append("t.nom LIKE ? COLLATE NOCASE")
        params.append(f"%{q}%")
    return " AND ".join(conditions), params


def compter_exemplaires_sans_emplacement(
    conn: sqlite3.Connection, q: str | None = None
) -> int:
    """Nombre d'exemplaires sans emplacement dans le contexte actif (filtre optionnel)."""
    where, params = _filtre_manques(conn, q)
    (n,) = conn.execute(
        f"SELECT COUNT(*) FROM exemplaires x "
        f"JOIN titres t ON t.reference_titre = x.reference_titre WHERE {where}",
        params,
    ).fetchone()
    return n


# ===========================================================================
# Affectation en lot par jeu (§13 de docs/conception-rangement.md, addendum
# post-phase 1) : la vue « Ranger les jeux » travaille au grain TITRE plutôt
# qu'exemplaire, pour équiper d'un coup toutes les boîtes d'un même jeu.
# ===========================================================================
def _resume_emplacement_titres(
    conn: sqlite3.Connection, reference_titres: list[str], contexte: str
) -> dict[str, dict]:
    """
    Pour chaque titre de `reference_titres`, résume l'état de ses boîtes dans
    le CONTEXTE donné : combien ont une valeur (`nb_avec`), combien de valeurs
    DISTINCTES parmi elles (`nb_distinct`), et la valeur elle-même si elle est
    unique (`valeur`, sinon None — non pertinente si `nb_distinct` != 1).

    En contexte "local", `valeur` est un `id_emplacement` ; ce helper résout
    aussi son libellé d'affichage (`libelle`, nom de l'emplacement même
    archivé, comme `emplacement_actuel`). En contexte "evenement", `valeur`
    EST déjà le libellé (texte libre).

    Returns:
        dict {reference_titre: {"nb_avec", "nb_distinct", "libelle"}}. Un
        titre absent du résultat (aucune boîte) est à traiter par l'appelant
        comme nb_avec=0.
    """
    if not reference_titres:
        return {}
    local = contexte == "local"
    valeur_expr = "x.emplacement_local_id" if local else "NULLIF(TRIM(x.emplacement_evenement), '')"
    placeholders = ",".join("?" * len(reference_titres))
    rows = conn.execute(
        f"""
        SELECT x.reference_titre,
               COUNT({valeur_expr}) AS nb_avec,
               COUNT(DISTINCT {valeur_expr}) AS nb_distinct,
               MIN({valeur_expr}) AS valeur
        FROM exemplaires x
        WHERE x.reference_titre IN ({placeholders}) AND {condition_au_parc("x")}
        GROUP BY x.reference_titre
        """,
        reference_titres,
    ).fetchall()
    noms_locaux: dict[int, str] = {}
    if local:
        ids = {r["valeur"] for r in rows if r["nb_distinct"] == 1 and r["valeur"] is not None}
        if ids:
            id_placeholders = ",".join("?" * len(ids))
            noms_locaux = {
                r2["id_emplacement"]: r2["nom"]
                for r2 in conn.execute(
                    f"SELECT id_emplacement, nom FROM emplacements_rangement "
                    f"WHERE id_emplacement IN ({id_placeholders})",
                    list(ids),
                )
            }
    resultat = {}
    for r in rows:
        libelle = None
        if r["nb_distinct"] == 1 and r["valeur"] is not None:
            libelle = noms_locaux.get(r["valeur"]) if local else r["valeur"]
        resultat[r["reference_titre"]] = {
            "nb_avec": r["nb_avec"], "nb_distinct": r["nb_distinct"], "libelle": libelle,
        }
    return resultat


def rangement_par_titre(conn: sqlite3.Connection, jeux: list[dict], contexte: str) -> list[dict]:
    """
    Enrichit une liste de jeux issue de `lister_catalogue()` (chaque dict a au
    moins `reference_titre` et `total`) avec le statut de rangement dans le
    CONTEXTE actif :

    - `rangement_affichage` : le libellé si toutes les boîtes du titre ont le
      MÊME emplacement non vide ; `"mixte"` si elles ont des valeurs mais pas
      toutes identiques (ou seulement certaines) ; `"—"` si aucune n'a de
      valeur.
    - `rangement_complet` (bool) : True SEULEMENT dans le premier cas (toutes
      identiques, non vide) — c'est le sens de « jeu déjà rangé » utilisé par
      la vue « Ranger les jeux » pour le filtre « à ranger seulement » (§13.5).
      Un jeu partiellement affecté ou aux copies divergentes reste « à
      ranger », même si chaque boîte a individuellement une valeur : il reste
      du travail (compléter ou harmoniser) dessus.

    Ne modifie pas les dicts d'entrée ; retourne une nouvelle liste.
    """
    reference_titres = [j["reference_titre"] for j in jeux]
    resume = _resume_emplacement_titres(conn, reference_titres, contexte)
    resultat = []
    for j in jeux:
        r = resume.get(j["reference_titre"], {"nb_avec": 0, "nb_distinct": 0, "libelle": None})
        if r["nb_avec"] == 0:
            affichage, complet = "—", False
        elif r["nb_distinct"] == 1 and r["nb_avec"] == j["total"]:
            affichage, complet = r["libelle"], True
        else:
            affichage, complet = "mixte", False
        resultat.append({**j, "rangement_affichage": affichage, "rangement_complet": complet})
    return resultat


def affecter_emplacement_lot(
    conn: sqlite3.Connection, reference_titres: list[str], contexte: str, valeur,
    ecraser: bool = True,
) -> dict:
    """
    Affectation en lot (§13.1/13.4) : écrit `valeur` sur TOUTES les boîtes des
    titres visés, dans le CONTEXTE donné — équivalent d'une boucle appelant
    `affecter_emplacement` sur chaque exemplaire, mais en une seule requête
    (adapté à ~700 boîtes).

    Si `ecraser` est False, seules les boîtes SANS emplacement dans ce
    contexte sont modifiées (ne comble que les trous, §13.4) — réutilise
    `_clause_sans_emplacement`, la même clause que la page des manques.

    `valeur` vide (texte vide/None) n'est PAS filtrée ici : le refus d'un lot
    vide (§13.4, pas de wipe de masse) est la responsabilité de l'APPELANT
    (route), qui ne doit pas appeler cette fonction dans ce cas.

    Returns:
        {"titres": nb de titres distincts effectivement modifiés,
         "boites": nb d'exemplaires effectivement modifiés}. {0, 0} si
        `reference_titres` est vide ou si aucune boîte ne correspond (rien à
        écraser et `ecraser=False`).
    """
    if not reference_titres:
        return {"titres": 0, "boites": 0}
    colonne = "emplacement_local_id" if contexte == "local" else "emplacement_evenement"
    placeholders = ",".join("?" * len(reference_titres))
    # Les boîtes au parc seulement : une boîte retirée ne se range plus.
    where = f"reference_titre IN ({placeholders}) AND {condition_au_parc('exemplaires')}"
    params: list = list(reference_titres)
    if not ecraser:
        where += " AND " + _clause_sans_emplacement(contexte).replace("x.", "")
    lignes = conn.execute(
        f"SELECT id_exemplaire, reference_titre FROM exemplaires WHERE {where}", params
    ).fetchall()
    if not lignes:
        return {"titres": 0, "boites": 0}
    ids = [r["id_exemplaire"] for r in lignes]
    titres_touches = {r["reference_titre"] for r in lignes}
    id_placeholders = ",".join("?" * len(ids))
    conn.execute(
        f"UPDATE exemplaires SET {colonne} = ? WHERE id_exemplaire IN ({id_placeholders})",
        (valeur, *ids),
    )
    conn.commit()
    return {"titres": len(titres_touches), "boites": len(ids)}


# ===========================================================================
# REGISTRE DES APPAREILS (docs/conception-journal.md §4)
# ===========================================================================
# Un identifiant tiré au hasard, posé dans un cookie aux deux seuls endroits
# qui ouvrent un accès en ÉCRITURE (activation bénévole, connexion admin), et
# consigné dans la table `appareils`. Il répond à une question simple qu'aucun
# écran ne savait poser jusqu'ici : combien de téléphones ont réellement activé
# l'accès, et depuis quand ?
#
# CE QU'IL DIT ET NE DIT PAS — voir le commentaire de models.SCHEMA_APPAREILS.
# En résumé : « c'est le même téléphone », jamais « c'est le téléphone de
# Marie ». Aucun cookie n'est posé pour le PUBLIC : un visiteur qui consulte le
# catalogue ou s'inscrit à un tournoi ne reçoit rien.

# Nom du cookie d'appareil. Même famille que COOKIE_RANGEMENT (cookie
# d'appareil, résolu ici et pas dans une route) : un seul domicile pour le nom
# et pour sa lecture, car plusieurs surfaces en ont besoin.
COOKIE_APPAREIL = "appareil"

# Longueur de l'empreinte de génération conservée (caractères de sha256).
# Assez pour distinguer deux générations de jeton, trop peu pour reconstituer
# quoi que ce soit — et de toute façon un hash n'est pas réversible.
_LONGUEUR_EMPREINTE = 8

# Au-delà de ce délai, une ligne d'appareil périmée est supprimée à la clôture
# de fin d'événement (§8.1 : le registre est persistant ET sauvegardé, donc il
# survit à la rotation du journal — il lui faut sa propre purge).
RETENTION_APPAREILS_JOURS = 365


def nouvel_appareil() -> str:
    """
    Tire un identifiant d'appareil : 6 caractères hexadécimaux majuscules.

    Six et non quatre : avec quatre (65 536 valeurs) et une trentaine
    d'appareils, la probabilité qu'au moins deux se retrouvent avec le même
    identifiant avoisine 0,7 % — assez rare pour ne jamais être testée, assez
    fréquente pour induire en erreur le jour où elle survient. Six rendent la
    collision négligeable et restent lisibles à voix haute au téléphone
    (« moi c'est 3F1A9C »).
    """
    return secrets.token_hex(3).upper()


def appareil_de(request) -> str | None:
    """Identifiant d'appareil porté par la requête, ou None si le cookie est absent."""
    return request.cookies.get(COOKIE_APPAREIL) or None


def empreinte_jeton(jeton: str | None) -> str | None:
    """
    Empreinte TRONQUÉE du jeton bénévole, pour reconnaître sa génération.

    JAMAIS le jeton lui-même (docs/conception-journal.md §8) : on n'en garde
    que les 8 premiers caractères de son sha256. Cette valeur sert uniquement à
    comparer deux générations entre elles — « ce téléphone a-t-il été activé
    avec le jeton en vigueur, ou avec le précédent ? ».

    Returns:
        L'empreinte, ou None si aucun jeton n'est configuré (mode ouvert).
    """
    if not jeton:
        return None
    return hashlib.sha256(jeton.encode()).hexdigest()[:_LONGUEUR_EMPREINTE]


def enregistrer_appareil(
    conn: sqlite3.Connection,
    appareil: str,
    role: str,
    expire_le: str | None = None,
    generation: str | None = None,
) -> None:
    """
    Consigne une activation dans le registre (une écriture, à l'activation).

    Un appareil DÉJÀ connu voit sa ligne mise à jour plutôt que dupliquée : le
    cas est réel et sans lui la liste mentirait. Deux situations :

    - **Rotation du jeton.** Après une réinitialisation, tous les bénévoles
      rouvrent le lien d'activation sur le même téléphone. Le cookie
      d'appareil, lui, n'est pas réécrit (il n'est posé que s'il est absent) :
      sans mise à jour de `generation`, l'appareil resterait affiché « périmé »
      alors qu'il vient de se réactiver, et le compteur annoncerait 0 appareil
      pendant que douze téléphones fonctionnent.
    - **Changement de rôle.** Le téléphone d'un membre du bureau active
      d'abord le jeton bénévole, puis se connecte en administration. La clé
      primaire étant l'identifiant, un appareil n'a qu'un rôle AFFICHÉ : c'est
      celui de la DERNIÈRE activation, décision prise avec Simon (le suivi par
      rôle importe moins que le fait de ne pas inventer deux lignes pour un
      seul téléphone). En revanche l'appareil peut porter les DEUX FACETTES à
      la fois (bénévole ET administration) — voir `_appareil_actif` — donc
      cette activation ne doit JAMAIS effacer ce qu'une activation précédente,
      d'un autre rôle, avait posé sur cette même ligne (correctif lot E,
      défaut constaté au contrôle post-livraison : une connexion admin
      écrasait `expire_le`/`generation` avec NULL, faisant mentir la liste dès
      le redémarrage suivant du service, alors que le cookie de jeton du
      téléphone restait valide).

    D'où `COALESCE(excluded.x, appareils.x)` sur `expire_le` et `generation` —
    **exactement le motif déjà employé par l'import CSV du catalogue** (« une
    case laissée vide n'efface jamais une valeur déjà en base ») : une
    connexion admin n'apporte ni l'un ni l'autre (elle passe `None`), elle ne
    doit donc pas effacer ceux d'une facette bénévole déjà enregistrée. Une
    RÉACTIVATION bénévole, elle, apporte toujours de vraies valeurs (jamais
    `None`) et les remplace normalement.

    `active_le` n'est PAS réécrit : la date qu'on veut lire est celle de la
    première activation de cet appareil, pas celle de sa dernière rotation.

    Cette fonction n'est appelée QUE depuis /acces et POST /admin/login (rôle
    « admin » ou « bureau »), jamais depuis un chemin chaud (voir le
    commentaire de models.SCHEMA_APPAREILS).
    """
    conn.execute(
        "INSERT INTO appareils (appareil, role, active_le, expire_le, generation) "
        "VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(appareil) DO UPDATE SET "
        "    role = excluded.role, "
        "    expire_le = COALESCE(excluded.expire_le, appareils.expire_le), "
        "    generation = COALESCE(excluded.generation, appareils.generation)",
        (appareil, role, maintenant(), expire_le, generation),
    )
    conn.commit()


def aligner_echeance_appareils(conn: sqlite3.Connection, generation: str | None,
                               expire_iso: str) -> int:
    """
    Reporte une nouvelle échéance du jeton sur les appareils de SA génération.

    Appelée par la prolongation du jeton (`POST /admin/jeton/prolonger`), jamais
    sur un chemin de requête bénévole. Sans elle, `expire_le` garderait
    l'ancienne échéance et la liste afficherait « Validité dépassée » pour des
    téléphones qui écrivent toujours — le cookie ne meurt plus avec le jeton
    (`auth.DUREE_COOKIE_JETON`).

    Les appareils d'une AUTRE génération (activés avec un jeton depuis
    réinitialisé) ne sont pas touchés : ils restent « jeton renouvelé ». Ceux
    sans génération (postes d'administration purs) non plus.

    Ne committe pas : la route l'appelle dans la transaction qui écrit
    l'échéance.

    Returns:
        Le nombre de lignes réalignées.
    """
    if generation is None:
        return 0
    cur = conn.execute(
        "UPDATE appareils SET expire_le = ? WHERE generation = ?",
        (expire_iso, generation),
    )
    return cur.rowcount


def renommer_appareil(conn: sqlite3.Connection, appareil: str, libelle: str) -> None:
    """
    Pose (ou efface) le libellé libre d'un appareil.

    Le libellé désigne un POSTE (« comptoir 2 », « accueil »), jamais une
    personne — c'est une porte d'entrée à donnée personnelle (liste dans
    CLAUDE.md, « Règles métier »), la consigne est donc affichée sous le champ lui-même
    (docs/conception-journal.md, arbitrage 7). L'application ne déduit jamais
    rien de cette valeur : elle l'affiche, et c'est tout.

    Une saisie vide efface le libellé (NULL) — jamais une chaîne vide, pour que
    le gabarit n'ait qu'un seul cas d'absence à traiter.
    """
    propre = " ".join((libelle or "").split())[:40] or None
    conn.execute(
        "UPDATE appareils SET libelle = ? WHERE appareil = ?", (propre, appareil)
    )
    conn.commit()


def _motif_facette_benevole(ligne: dict, generation_courante: str | None,
                            instant: str) -> str | None:
    """
    Motif pour lequel la FACETTE BÉNÉVOLE de cet appareil n'est plus active,
    ou None si elle l'est encore.

    Ne s'applique que si l'appareil a UN JOUR activé le jeton bénévole
    (`generation` renseignée) — piège central du correctif lot E : un poste
    d'administration pur (jamais de facette bénévole) a `generation = NULL`,
    et une comparaison naïve à `generation_courante` le déclarerait à tort
    « jeton renouvelé ». Un appareil non concerné par cette facette n'est ni
    actif ni périmé de ce côté : la question ne se pose pas pour lui.
    """
    if ligne["generation"] is None:
        return None
    if ligne["generation"] != generation_courante:
        return "jeton_renouvele"
    if ligne["expire_le"] and ligne["expire_le"] < instant:
        return "echeance"
    return None


def _appareil_actif(ligne: dict, generation_courante: str | None,
                    admins_ouverts: set[str], instant: str,
                    bureaux_ouverts: set[str] | None = None) -> str | None:
    """
    Motif pour lequel cet appareil N'EST PLUS actif, ou None s'il l'est encore.

    « Actif » n'a pas le même sens pour les deux rôles (§4.5), et depuis le
    correctif du lot E, **un même appareil peut porter les deux facettes à la
    fois** (le téléphone du bureau : bénévole ET administration) — la décision
    « un appareil n'a qu'un rôle » ne portait que sur le nombre de LIGNES en
    base, jamais sur le nombre de facettes qu'une ligne peut représenter.
    L'appareil est actif si **l'une des deux** facettes l'est :

    - **Bénévole** — voir `_motif_facette_benevole`. Ne s'applique que si
      l'appareil a un jour activé le jeton (`generation` renseignée).
    - **Administration** — les sessions vivent dans un dictionnaire EN MÉMOIRE
      du process : un redémarrage les ferme toutes, et aucune colonne de base
      ne peut le savoir. La vérité est donc lue en mémoire (`admins_ouverts`).
    - **Bureau** (série bureau, lot 1) — actif si une session bureau non
      expirée porte cet appareil (`bureaux_ouverts`, lu en base par
      `admin_auth.appareils_bureau_ouverts`, une requête pour toute la liste).
      Sans session : « session fermée », comme l'admin.

    Quand aucune des deux facettes n'est active, le motif renvoyé est le plus
    parlant pour cette ligne : celui de la facette bénévole si elle est
    concernée (« jeton renouvelé » / « validité dépassée » — l'info la plus
    utile, une session fermée étant l'état par défaut au repos), sinon
    « session fermée » (poste d'administration pur, ou appareil jamais activé
    en bénévole).

    AUCUNE ÉCRITURE : tout se calcule à la lecture, comme l'expiration de
    l'affichage de l'annonce d'écran de salle (`annonce_affichable`). Rien n'est
    jamais purgé ici — la purge a lieu à la clôture de fin d'événement, et
    seulement au-delà d'un an.
    """
    admin_actif = ligne["appareil"] in admins_ouverts
    bureau_actif = ligne["appareil"] in (bureaux_ouverts or set())
    motif_benevole = _motif_facette_benevole(ligne, generation_courante, instant)
    benevole_actif = ligne["generation"] is not None and motif_benevole is None
    if admin_actif or bureau_actif or benevole_actif:
        return None
    return motif_benevole if ligne["generation"] is not None else "session_fermee"


def lister_appareils(
    conn: sqlite3.Connection,
    generation_courante: str | None,
    admins_ouverts: set[str] | None = None,
    bureaux_ouverts: set[str] | None = None,
) -> dict:
    """
    Registre des appareils, trié par activation décroissante, séparé en deux.

    Args:
        conn: connexion SQLite ouverte.
        generation_courante: empreinte du jeton EN VIGUEUR (`empreinte_jeton`).
        admins_ouverts: identifiants des appareils dont une session admin est
            encore ouverte (`admin_auth.appareils_admin_ouverts()`).
        bureaux_ouverts: identifiants des appareils dont une session bureau
            est encore ouverte (`admin_auth.appareils_bureau_ouverts(conn)`).

    Returns:
        {"actifs": [...], "perimes": [...], "nb_benevoles_actifs": int}. Chaque
        entrée est un dict portant en plus `motif` (None si actif, sinon
        "echeance" / "jeton_renouvele" / "session_fermee"), ainsi que
        `benevole_actif`/`admin_actif`/`bureau_actif` (bool, une facette chacun — au gabarit
        de les afficher, ex. deux badges pour un appareil qui porte les deux)
        — le service ne fabrique pas de phrase.
    """
    admins_ouverts = admins_ouverts or set()
    bureaux_ouverts = bureaux_ouverts or set()
    instant = maintenant()
    actifs, perimes = [], []
    lignes = conn.execute(
        "SELECT appareil, role, active_le, expire_le, generation, libelle "
        "FROM appareils ORDER BY active_le DESC"
    ).fetchall()
    for row in lignes:
        ligne = dict(row)
        ligne["admin_actif"] = ligne["appareil"] in admins_ouverts
        ligne["bureau_actif"] = ligne["appareil"] in bureaux_ouverts
        ligne["benevole_actif"] = (
            ligne["generation"] is not None
            and _motif_facette_benevole(ligne, generation_courante, instant) is None
        )
        ligne["motif"] = _appareil_actif(
            ligne, generation_courante, admins_ouverts, instant, bureaux_ouverts
        )
        (actifs if ligne["motif"] is None else perimes).append(ligne)
    return {
        "actifs": actifs,
        "perimes": perimes,
        # Compte la FACETTE bénévole active, pas le `role` affiché (dernière
        # activation) : un appareil du bureau, admin en dernier, dont le
        # cookie de jeton est toujours valide, doit rester compté.
        "nb_benevoles_actifs": sum(1 for a in actifs if a["benevole_actif"]),
    }


def purger_appareils_anciens(conn: sqlite3.Connection,
                             jours: int = RETENTION_APPAREILS_JOURS) -> int:
    """
    Supprime les lignes d'appareils dont la dernière activation remonte à plus
    de `jours` (§8.1 : garde-fou RGPD du registre, qui est persistant ET
    sauvegardé, donc il ne disparaît pas de lui-même comme les rotations du
    journal).

    On mesure sur `COALESCE(expire_le, active_le)` : `expire_le` est NULL pour
    un appareil d'administration ou du bureau, où la session fait foi — c'est
    alors la date d'activation qui sert de repère.

    Ne committe pas : appelée depuis `cloturer_tous_les_prets`, à l'intérieur
    de sa transaction.

    Returns:
        Le nombre de lignes supprimées.
    """
    limite = (datetime.now(timezone.utc)
              - timedelta(days=jours)).isoformat(timespec="seconds")
    cur = conn.execute(
        "DELETE FROM appareils WHERE COALESCE(expire_le, active_le) < ?", (limite,)
    )
    return cur.rowcount


# ===========================================================================
# CARNET DE MAINTENANCE — catégories de signalement
# (docs/conception-signalements.md §2/§4). Liste configurable en admin, patron
# ligne à ligne de `*_emplacement_rangement` : archivage doux (`actif`),
# jamais de suppression sous un signalement déjà rattaché.
# ===========================================================================
def lister_categories_signalement(conn: sqlite3.Connection) -> list[dict]:
    """
    Liste complète (actives + archivées) des catégories de signalement, triée
    par ordre d'affichage puis nom, avec le nombre de signalements qui s'y
    rattachent (`usage_count`) — sert à décider si la suppression dure est
    proposée.
    """
    rows = conn.execute(
        """
        SELECT c.id_categorie, c.nom, c.actif, c.ordre,
               COUNT(s.id_signalement) AS usage_count
        FROM categories_signalement c
        LEFT JOIN signalements s ON s.id_categorie = c.id_categorie
        GROUP BY c.id_categorie
        ORDER BY c.ordre, c.nom COLLATE NOCASE
        """
    ).fetchall()
    return [dict(r) for r in rows]


def categories_signalement_actives(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """
    Catégories ACTIVES, triées pour l'affichage dans le formulaire bénévole
    (boutons radio, §5 de la note). Les archivées en sont exclues (mais
    restent affichées là où elles sont déjà pointées, côté admin).
    """
    return conn.execute(
        "SELECT id_categorie, nom FROM categories_signalement "
        "WHERE actif = 1 ORDER BY ordre, nom COLLATE NOCASE"
    ).fetchall()


def creer_categorie_signalement(conn: sqlite3.Connection, nom: str) -> int | None:
    """Ajoute une catégorie en fin de liste (ordre = max + 1). None si nom vide."""
    nom_normalise = " ".join(nom.split())
    if not nom_normalise:
        return None
    (max_ordre,) = conn.execute(
        "SELECT COALESCE(MAX(ordre), -1) FROM categories_signalement"
    ).fetchone()
    curseur = conn.execute(
        "INSERT INTO categories_signalement (nom, actif, ordre) VALUES (?, 1, ?)",
        (nom_normalise, max_ordre + 1),
    )
    conn.commit()
    return curseur.lastrowid


def renommer_categorie_signalement(conn: sqlite3.Connection, id_categorie: int, nom: str) -> bool:
    """
    Renomme (répercuté automatiquement sur l'historique via la FK, §4). False
    si `nom` est vide (rien n'est modifié).
    """
    nom_normalise = " ".join(nom.split())
    if not nom_normalise:
        return False
    conn.execute(
        "UPDATE categories_signalement SET nom = ? WHERE id_categorie = ?",
        (nom_normalise, id_categorie),
    )
    conn.commit()
    return True


def archiver_categorie_signalement(conn: sqlite3.Connection, id_categorie: int) -> None:
    """
    Retrait doux (§2) : disparaît du formulaire bénévole, mais les
    signalements qui la portent gardent leur référence.
    """
    conn.execute(
        "UPDATE categories_signalement SET actif = 0 WHERE id_categorie = ?",
        (id_categorie,),
    )
    conn.commit()


def reactiver_categorie_signalement(conn: sqlite3.Connection, id_categorie: int) -> None:
    """Annule un archivage : redevient proposée dans le formulaire bénévole."""
    conn.execute(
        "UPDATE categories_signalement SET actif = 1 WHERE id_categorie = ?",
        (id_categorie,),
    )
    conn.commit()


def compteur_usage_categorie_signalement(conn: sqlite3.Connection, id_categorie: int) -> int:
    """Nombre de signalements qui pointent actuellement vers cette catégorie."""
    (n,) = conn.execute(
        "SELECT COUNT(*) FROM signalements WHERE id_categorie = ?",
        (id_categorie,),
    ).fetchone()
    return n


def supprimer_categorie_signalement(conn: sqlite3.Connection, id_categorie: int) -> bool:
    """
    Suppression DURE : refusée (False, rien n'est modifié) si au moins un
    signalement pointe encore vers cette catégorie — jamais de FK orpheline.
    """
    if compteur_usage_categorie_signalement(conn, id_categorie) > 0:
        return False
    conn.execute(
        "DELETE FROM categories_signalement WHERE id_categorie = ?",
        (id_categorie,),
    )
    conn.commit()
    return True


def deplacer_categorie_signalement(conn: sqlite3.Connection, id_categorie: int, sens: str) -> None:
    """
    Échange la position d'une catégorie avec sa voisine immédiate dans la
    liste triée (`sens` = "haut" ou "bas"). Sans effet si elle est déjà en
    bout de liste ou si `id_categorie` est inconnu. Travaille sur la POSITION
    dans la liste triée (pas la valeur brute d'`ordre`), robuste même si deux
    lignes partagent le même `ordre`.
    """
    lignes = conn.execute(
        "SELECT id_categorie, ordre FROM categories_signalement "
        "ORDER BY ordre, nom COLLATE NOCASE"
    ).fetchall()
    ids = [r["id_categorie"] for r in lignes]
    if id_categorie not in ids:
        return
    idx = ids.index(id_categorie)
    voisin = idx - 1 if sens == "haut" else idx + 1
    if voisin < 0 or voisin >= len(ids):
        return
    a, b = lignes[idx], lignes[voisin]
    conn.execute(
        "UPDATE categories_signalement SET ordre = ? WHERE id_categorie = ?",
        (b["ordre"], a["id_categorie"]),
    )
    conn.execute(
        "UPDATE categories_signalement SET ordre = ? WHERE id_categorie = ?",
        (a["ordre"], b["id_categorie"]),
    )
    conn.commit()


# ===========================================================================
# CARNET DE MAINTENANCE — signalements (docs/conception-signalements.md §3/§4).
#
# Pas de `services.transaction` ici : un signalement est un INSERT autonome
# (ni lecture-puis-écriture, ni ressource à attribuer, contrairement au prêt),
# et le passage à « traité » est un UPDATE idempotent — rien à protéger par un
# `BEGIN IMMEDIATE` (§4 de la note, piège 1 du lot 1).
#
# Volontairement séparé d'`info_exemplaire` (même raison qu'`emplacement_actuel`) :
# `info` est réutilisée par les gabarits PUBLICS, et le carnet de maintenance
# n'est jamais public (bénévoles et admin seulement, §2).
# ===========================================================================

# Bornage du détail libre à l'enregistrement, sans jamais refuser la saisie
# (patron de l'annonce d'écran de salle, routes/live.py).
LONGUEUR_MAX_TEXTE_SIGNALEMENT = 300


def creer_signalement(
    conn: sqlite3.Connection,
    id_exemplaire: str,
    id_categorie: int | None,
    texte: str | None = None,
) -> int:
    """
    Enregistre un signalement sur une boîte. `texte` est facultatif (la
    catégorie seule suffit, §3) et borné à `LONGUEUR_MAX_TEXTE_SIGNALEMENT`
    caractères plutôt que refusé.

    Ne valide PAS `id_categorie` (existence, catégorie active) : c'est la
    responsabilité de l'appelant (route), qui doit relire la liste des
    catégories actives et ne jamais faire confiance au formulaire (§8).

    Appelée DANS une transaction déjà ouverte (`transaction`, par exemple le
    signalement d'un manquant de valise, `app/valises.py`), elle s'y greffe
    sans committer : c'est le bloc extérieur qui décide, même règle de
    réentrance que `transaction`. Hors transaction, elle committe comme
    toujours.

    Returns:
        L'identifiant du signalement créé.
    """
    greffee = conn.in_transaction
    texte_normalise = texte.strip()[:LONGUEUR_MAX_TEXTE_SIGNALEMENT] if texte else None
    texte_normalise = texte_normalise or None  # chaîne vide après strip -> None
    curseur = conn.execute(
        "INSERT INTO signalements (id_exemplaire, id_categorie, texte, cree_le) "
        "VALUES (?, ?, ?, ?)",
        (id_exemplaire, id_categorie, texte_normalise, maintenant()),
    )
    if not greffee:
        conn.commit()
    return curseur.lastrowid


# ---------------------------------------------------------------------------
# Signalement « pochette pas vide » — le SEUL signalement que l'application
# rédige elle-même (lot 13 de la série pré-production, constat UX-02).
#
# Le cas : un prêt oublié (retour jamais scanné) est sur le point d'être clos
# par l'escalade du transfert, ou vient de l'être par un re-prêt, et la
# bénévole trouve ENCORE une pièce d'identité dans la pochette annoncée vide.
# Elle le dit d'un tap ; le bureau le lit dans le carnet et sur la fiche.
#
# AUCUNE DONNÉE PERSONNELLE, PAR CONSTRUCTION. Le texte est une constante
# choisie par le geste, jamais une saisie : la bénévole ne tape rien, donc
# rien ne peut décrire la personne. La boîte est la ligne elle-même
# (`id_exemplaire`). Le NUMÉRO DE POCHETTE n'y est délibérément pas écrit,
# contrairement à ce que demandait le prompt du lot : un signalement n'est
# jamais purgé, alors que ce numéro est effacé de toute ligne close parce
# qu'il désigne le casier d'une pièce d'identité. Il n'y servirait d'ailleurs
# à rien — au transfert, le prêt reste ouvert et « Rendre » l'affiche ; au
# re-prêt, la pièce quitte la pochette pour le bureau.
#
# AUCUNE CATÉGORIE (`id_categorie` NULL). Les catégories sont administrables :
# celle qu'on viserait peut être renommée, archivée ou supprimée, et un nom
# recherché en base casserait au premier renommage. NULL est prévu par le
# schéma, et chaque écran qui liste les signalements sait l'afficher
# (« Signalement », colonne vide). Le signalement ne dépend donc d'aucun réglage
# et ne peut jamais être refusé.
# ---------------------------------------------------------------------------
GESTE_TRANSFERT = "transfert"
GESTE_REPRET = "repret"
TEXTES_POCHETTE_NON_VIDE = {
    GESTE_TRANSFERT: (
        "Pochette pas vide : la boîte est revenue sans que son retour soit "
        "scanné, mais une pièce d'identité est encore dans la pochette de ce "
        "prêt. Elle y reste : « Rendre » sur cette boîte indique la pochette "
        "où la récupérer."
    ),
    GESTE_REPRET: (
        "Pochette pas vide : au re-prêt de cette boîte, une pièce d'identité "
        "était encore dans la pochette de l'ancien prêt. Elle doit être remise "
        "au bureau."
    ),
}
# Ce que le journal d'activité porte en guise de catégorie (`objet`).
LIBELLE_POCHETTE_NON_VIDE = "pièce d'identité trouvée"


def signaler_pochette_non_vide(conn: sqlite3.Connection, id_exemplaire: str,
                               geste: str) -> bool:
    """
    Enregistre le signalement « pochette pas vide » sur une boîte (voir le
    bloc ci-dessus). N'écrit RIEN dans `prets` ni dans `pochettes`.

    Au TRANSFERT, le signalement n'a de sens que si la boîte est toujours
    tenue par un prêt au public : revenue entre-temps (un autre bénévole a
    fait « Rendre », et donc vidé la pochette) ou sortie tournoi (pas de
    pochette), il n'y a plus rien à signaler. Contrôle et écriture tiennent
    dans une seule transaction, patron des écritures de prêt. Au RE-PRÊT,
    l'ancien prêt est déjà clos : rien à contrôler.

    Args:
        conn: connexion SQLite ouverte.
        id_exemplaire: la boîte du prêt oublié (celle qu'on veut emporter au
            transfert, celle qu'on vient de re-prêter).
        geste: `GESTE_TRANSFERT` ou `GESTE_REPRET` ; choisit le texte.

    Returns:
        True si le signalement a été créé.
    """
    texte = TEXTES_POCHETTE_NON_VIDE[geste]
    with transaction(conn):
        if geste == GESTE_TRANSFERT:
            courant = pret_en_cours(conn, id_exemplaire)
            if (courant is None or courant["motif"] != "pret"
                    or not courant["numero_pochette"]):
                return False
        conn.execute(
            "INSERT INTO signalements (id_exemplaire, id_categorie, texte, cree_le) "
            "VALUES (?, NULL, ?, ?)",
            (id_exemplaire, texte, maintenant()),
        )
    return True


def signalements_ouverts(conn: sqlite3.Connection, id_exemplaire: str) -> list[dict]:
    """
    Signalements OUVERTS (`traite_le IS NULL`) d'une boîte, du plus ancien au
    plus récent — sert au bandeau d'alerte de /pret/<id> (§6, « prévenir »).
    """
    rows = conn.execute(
        """
        SELECT s.id_signalement, s.texte, s.cree_le,
               c.nom AS categorie_nom
        FROM signalements s
        LEFT JOIN categories_signalement c ON c.id_categorie = s.id_categorie
        WHERE s.id_exemplaire = ? AND s.traite_le IS NULL
        ORDER BY s.cree_le
        """,
        (id_exemplaire,),
    ).fetchall()
    return [dict(r) for r in rows]


def lister_signalements(
    conn: sqlite3.Connection,
    etat: str = "ouverts",
    id_categorie: int | None = None,
) -> list[dict]:
    """
    Liste des signalements pour l'écran d'administration (§7), triée du plus
    récent au plus ancien. `etat` : "ouverts" (défaut) / "traites" / "tous".

    Ramène les DEUX emplacements — événement ET local — par jointure dans
    cette même requête (piège 3 du lot 1) : ne PAS appeler
    `emplacement_actuel`, qui choisit selon le contexte réglé en
    administration et ne convient pas ici (§7 de la note — cette liste se
    consulte souvent après l'événement, quand le contexte a changé).
    """
    conditions = []
    params: list = []
    if etat == "ouverts":
        conditions.append("s.traite_le IS NULL")
    elif etat == "traites":
        conditions.append("s.traite_le IS NOT NULL")
    if id_categorie is not None:
        conditions.append("s.id_categorie = ?")
        params.append(id_categorie)
    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    rows = conn.execute(
        f"""
        SELECT s.id_signalement, s.id_exemplaire, s.texte, s.cree_le, s.traite_le,
               t.nom AS jeu_nom,
               c.nom AS categorie_nom,
               x.emplacement_evenement,
               el.nom AS emplacement_local_nom
        FROM signalements s
        JOIN exemplaires x ON x.id_exemplaire = s.id_exemplaire
        JOIN titres t ON t.reference_titre = x.reference_titre
        LEFT JOIN categories_signalement c ON c.id_categorie = s.id_categorie
        LEFT JOIN emplacements_rangement el ON el.id_emplacement = x.emplacement_local_id
        {where}
        ORDER BY s.cree_le DESC
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def get_signalement(conn: sqlite3.Connection, id_signalement: int) -> dict | None:
    """
    Un signalement et son contexte lisible, ou None s'il est inconnu.

    Existe pour la LIGNE DE JOURNAL du « Marquer traité », que l'administrateur
    ET le bénévole depuis la fiche peuvent déclencher (§6 bis) : elle doit
    nommer le jeu, que la table `signalements` ne porte pas (même besoin que
    `info_exemplaire` pour les quatre actions de prêt), et son `traite_le`
    permet à la route de ne rien écrire quand un second appui ne change
    rien — `traiter_signalement` étant idempotent, journaliser sans regarder
    produirait des lignes qui affirment un fait qui n'a pas eu lieu (même
    précaution que « annonce effacée », qui n'est écrite que s'il y avait
    bien une annonce).

    `texte` n'est délibérément PAS ramené : aucun appelant n'en a besoin, et
    c'est une porte d'entrée à donnée personnelle
    (docs/conception-signalements.md §3).
    """
    row = conn.execute(
        """
        SELECT s.id_signalement, s.id_exemplaire, s.cree_le, s.traite_le,
               t.nom AS jeu_nom, t.reference_titre,
               c.nom AS categorie_nom
        FROM signalements s
        JOIN exemplaires x ON x.id_exemplaire = s.id_exemplaire
        JOIN titres t ON t.reference_titre = x.reference_titre
        LEFT JOIN categories_signalement c ON c.id_categorie = s.id_categorie
        WHERE s.id_signalement = ?
        """,
        (id_signalement,),
    ).fetchone()
    return dict(row) if row else None


def traiter_signalement(conn: sqlite3.Connection, id_signalement: int) -> None:
    """
    Referme un signalement — depuis le lot agora-4, l'administrateur ET le
    bénévole depuis la fiche de la boîte (§2 et §6 bis, la note réservait ce
    geste à l'administrateur seul avant ce lot). `UPDATE ... WHERE traite_le
    IS NULL` : IDEMPOTENT, un second appel ne change rien et ne lève aucune
    erreur (piège 2 du lot 1).
    """
    conn.execute(
        "UPDATE signalements SET traite_le = ? "
        "WHERE id_signalement = ? AND traite_le IS NULL",
        (maintenant(), id_signalement),
    )
    conn.commit()


def fermer_signalement(conn: sqlite3.Connection, id_signalement: int,
                       id_exemplaire: str | None = None) -> dict | None:
    """
    Lit puis referme un signalement. Domicile UNIQUE de ce raisonnement,
    partagé par les TROIS écrans qui portent le bouton « traité » : la fiche
    de la boîte (`routes/pret.py`), le carnet bénévole (`routes/maintenance.py`)
    et le carnet d'administration (`routes/admin.py`).

    Écrite au lot agora-4 dans `routes/pret.py`, PROMUE ICI au lot agora-5 :
    à deux appelants un import différé entre modules de routes se défendait,
    à trois il fallait un domicile qui ne soit pas un module de routes.
    La décision de journalisation, elle, reste hors des services (règle du §5.2
    de docs/conception-journal.md) : voir `app.carnet.journaliser_traite`.

    Relit le signalement AVANT l'écriture (`get_signalement`) : la ligne de
    journal doit nommer le jeu, que la table `signalements` ne porte pas, et
    son `traite_le` dit si ce clic change réellement quelque chose.

    `id_exemplaire`, fourni par la route de la fiche (jamais par les deux
    carnets, qui agissent sans boîte de référence) : contrôle qu'une URL
    forgée ne referme pas le signalement d'une autre boîte. Incohérent ->
    None, RIEN n'est écrit, exactement comme un identifiant inconnu — c'est à
    l'appelant de traduire ça en message, jamais en erreur brute (règle « ne
    jamais bloquer »).

    Returns:
        Le signalement tel qu'AVANT l'écriture, ou None s'il est inconnu ou ne
        correspond pas à `id_exemplaire`.
    """
    avant = get_signalement(conn, id_signalement)
    if avant is None:
        return None
    if id_exemplaire is not None and avant["id_exemplaire"] != id_exemplaire:
        return None
    traiter_signalement(conn, id_signalement)
    return avant


def compter_signalements_ouverts(conn: sqlite3.Connection) -> int:
    """Nombre total de signalements ouverts, tous jeux confondus (compteur §7)."""
    (n,) = conn.execute(
        "SELECT COUNT(*) FROM signalements WHERE traite_le IS NULL"
    ).fetchone()
    return n
