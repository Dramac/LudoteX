"""
L'ORGANISATION INTERNE d'une séance (lot creneaux-7, arbitrage 9) : qui s'en occupe
(`responsables`) et ce qu'il faut savoir (`consigne_interne`).

⚠️ DEUX PORTES, donc des données personnelles (docs/conception-creneaux.md § 9,
wiki/Rgpd.md). `responsables` attend des prénoms de bénévoles ; `consigne_interne`, une
consigne (« rallonge dans la réserve »), où quelqu'un finira par taper un nom. Acceptées
par Simon le 2026-11-29, reconfirmées le 2026-11-30 en connaissant les limites : lisibles
par toute personne qui a le lien bénévole, présentes dans la trame téléchargée et dans
les sauvegardes, que la purge n'atteint pas.

SEUL DOMICILE de ce que ces deux colonnes veulent dire : noms, libellés, consignes sous
le champ, bornes, nettoyage, lecture pour les écrans bénévoles, purge de l'administrateur. La fiche
(`fiche.verifier` / `fiche.ecrire`) et l'import (par la fiche) les écrivent avec ce que
`lire_saisie` rend ; la trame les exporte (`trame.COLONNES`). AUCUN autre module ne les
nomme (un test le vérifie) : ni vues, ni grille, ni programme public, ni écran de salle,
ni `.ics`, ni palmarès, ni statistiques, ni journal.

JAMAIS : sur une page publique, dans `/live/data`, un `.ics`, une adresse, le journal
d'activité, ni le texte d'un refus (un refus dit la borne, jamais le texte). Aucune liste
de bénévoles proposée, aucun lien avec le planning (base séparée).

EFFACER SUR LES OCTETS : `secure_delete` est posé sur toute connexion (`models.PRAGMAS`) ;
après chaque geste qui efface ou remplace un texte, le journal d'écriture est tronqué
(`vider_le_journal_d_ecriture`). Une archive déjà faite garde le texte jusqu'à sa
rotation ; une copie téléchargée, sans limite.

Ce module ne lit que la base tournois : la route transmet la date de l'événement.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from app.services import maintenant, transaction
from app.tournoi.creneaux import vider_le_journal_d_ecriture

# `gagnant` et `trame` s'importent DANS les fonctions : `fiche` et `trame` importent ce
# module, et `gagnant` importe `trame` (cycle à l'import, selon l'ordre de chargement).

# Les deux colonnes, dans l'ordre de la fiche et de la trame.
COLONNES = ("responsables", "consigne_interne")

LIBELLES = {"responsables": "Responsable(s)", "consigne_interne": "Consigne interne"}

# Sous chaque champ, mot pour mot (le wiki les cite). Dites AVANT de taper.
CONSIGNES = {
    "responsables": "Prénoms seulement, pour l'organisation. Lu par les bénévoles, "
                    "jamais affiché au public.",
    "consigne_interne": "Lue par les bénévoles, jamais par le public : pas de nom "
                        "complet, pas de numéro de téléphone.",
}

# BORNES. Trois ou quatre prénoms tiennent en 60 caractères ; 200 laissent de la marge
# sans faire de ce champ une liste de bénévoles. Une consigne tient en deux phrases :
# 500 caractères, la longueur d'un SMS long, au-delà c'est un document qui n'a rien à
# faire dans une case. Refusé au-delà, jamais tronqué en silence.
MAX = {"responsables": 200, "consigne_interne": 500}

MESSAGE_TROP_LONG = ("{libelle} : {max} caractères au plus, raccourcissez. "
                     "Rien n'est enregistré, votre saisie est gardée.")

# Ce que l'aperçu d'un import dit d'une porte qui change : jamais le texte.
CHANGEMENTS = {"ajoute": "ajouté", "modifie": "modifié", "efface": "effacé"}

_UNE_PORTE_SQL = "(responsables IS NOT NULL OR consigne_interne IS NOT NULL)"


# ===========================================================================
# Saisie
# ===========================================================================
def net(texte: str | None) -> str | None:
    """Espaces réduits (retours à la ligne compris), contrôles retirés ; vide -> None."""
    from app.tournoi import gagnant
    return gagnant.nettoyer(texte) or None


def lire_saisie(valeurs: dict[str, str], erreurs: dict[str, str]) -> dict[str, str | None]:
    """
    `{colonne: texte nettoyé ou None}` pour les colonnes présentes dans `valeurs`. Un
    texte trop long ajoute son erreur (la borne, jamais le texte) et n'est pas rendu.
    """
    maj = {}
    for colonne in COLONNES:
        if colonne not in valeurs:
            continue
        texte = net(valeurs[colonne])
        if texte is not None and len(texte) > MAX[colonne]:
            erreurs[colonne] = MESSAGE_TROP_LONG.format(libelle=LIBELLES[colonne],
                                                        max=MAX[colonne])
            continue
        maj[colonne] = texte
    return maj


def changement(avant: str | None, apres: str | None) -> str | None:
    """`ajoute`, `modifie`, `efface`, ou None si rien ne change (après nettoyage)."""
    avant, apres = net(avant), net(apres)
    if avant == apres:
        return None
    return "ajoute" if avant is None else "efface" if apres is None else "modifie"


# ===========================================================================
# Lire, pour les écrans bénévoles seulement
# ===========================================================================
def lire(conn: sqlite3.Connection, id_creneau: int) -> dict[str, str | None]:
    """Les deux textes d'une séance (None : vide). ⚠️ Écrans bénévoles seulement."""
    l = conn.execute("SELECT responsables, consigne_interne FROM creneaux "
                     "WHERE id_creneau = ?", (id_creneau,)).fetchone()
    return {c: (l[c] if l else None) for c in COLONNES}


def lire_plusieurs(conn: sqlite3.Connection, ids: list[int]) -> dict[int, dict]:
    """`{id_creneau: {colonne: texte}}` des séances qui en ont. ⚠️ Écrans bénévoles."""
    if not ids:
        return {}
    marques = ", ".join("?" for _ in ids)
    return {l["id_creneau"]: {c: l[c] for c in COLONNES} for l in conn.execute(
        f"SELECT id_creneau, responsables, consigne_interne FROM creneaux "
        f"WHERE id_creneau IN ({marques}) AND {_UNE_PORTE_SQL}", list(ids))}


def ecrire(conn: sqlite3.Connection, id_creneau: int, **textes: str | None) -> bool:
    """
    Écrit les textes donnés (nettoyés, bornés par la fiche en amont) d'une séance, hors
    fiche : les données d'essai de la formation. La fiche et l'import passent par
    `fiche.ecrire`.
    """
    valeurs = {c: net(textes[c]) for c in COLONNES if c in textes}
    if not valeurs:
        return False
    assignations = ", ".join(f"{c} = ?" for c in valeurs)
    with transaction(conn):
        fait = conn.execute(f"UPDATE creneaux SET {assignations} WHERE id_creneau = ?",
                            (*valeurs.values(), id_creneau)).rowcount > 0
    vider_le_journal_d_ecriture(conn)
    return fait


# ===========================================================================
# Purge par l'administrateur (même grain que le palmarès)
# ===========================================================================
def _ids(conn: sqlite3.Connection, grain: str, ref: date) -> list[int]:
    from app.tournoi import trame
    # Sans condition d'état ni de genre : une séance annulée ou en brouillon se purge aussi.
    return [l["id_creneau"] for l in conn.execute(
                f"SELECT id_creneau, date_heure FROM creneaux WHERE {_UNE_PORTE_SQL}")
            if grain == "toutes" or trame.en_cours(l["date_heure"], ref) == (grain == "en_cours")]


def compter(conn: sqlite3.Connection, ref: date) -> dict[str, int]:
    """Nombre de séances qui portent un responsable ou une consigne, par grain (`gagnant.GRAINS`)."""
    from app.tournoi import gagnant
    return {grain: len(_ids(conn, grain, ref)) for grain in gagnant.GRAINS}


def purger(conn: sqlite3.Connection, grain: str, ref: date) -> int:
    """
    Vide les deux colonnes des séances du `grain`, et rien d'autre ; rend leur nombre.
    Les archives déjà écrites gardent les textes jusqu'à leur rotation.
    """
    from app.tournoi import gagnant
    if grain not in gagnant.GRAINS:
        return 0
    with transaction(conn):
        ids = _ids(conn, grain, ref)
        instant = maintenant()
        for i in ids:
            conn.execute("UPDATE creneaux SET responsables = NULL, consigne_interne = NULL, "
                         "date_modification = ? WHERE id_creneau = ?", (instant, i))
    vider_le_journal_d_ecriture(conn)
    return len(ids)
