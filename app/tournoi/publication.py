"""
Publier le programme d'un coup (lot creneaux-4c) : les éléments passent à
« publié », les tournois à « annoncé », en une transaction.

Le geste groupé est plus étroit que les transitions une à une : il ne prend que
des BROUILLONS de l'édition en cours. Jamais un annulé, jamais un tournoi dont le
déroulé a commencé (même incohérent, base retouchée à la main), jamais une séance
d'une édition passée (`trame.en_cours`).

Ce module ne lit que la base tournois : la route transmet la date de référence et
l'état des deux modules.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from app.services import maintenant, transaction
from app.tournoi import trame
from app.tournoi.creneaux import ETATS_TOURNOI_VERS_CRENEAU


def publiables(conn: sqlite3.Connection, reference: date, *, programme_actif: bool = True,
               tournois_actif: bool = True) -> list[dict]:
    """
    Les séances à publier, dans l'ordre du week-end (sans date en dernier). Un
    tournoi n'en est que s'il porte EXACTEMENT le couple d'un brouillon.
    """
    brouillon, prevu = ETATS_TOURNOI_VERS_CRENEAU["brouillon"]
    lignes = conn.execute(
        "SELECT id_creneau, intitule, date_heure, est_tournoi FROM creneaux "
        "WHERE etat = ? AND ((est_tournoi = 1 AND etat_tournoi = ? AND ?) "
        "OR (est_tournoi = 0 AND ?)) ORDER BY date_heure IS NULL, date_heure, id_creneau",
        (brouillon, prevu, tournois_actif, programme_actif))
    return [dict(l) for l in lignes if trame.en_cours(l["date_heure"], reference)]


def publier(conn: sqlite3.Connection, ids: list[int], reference: date, *,
            programme_actif: bool, tournois_actif: bool) -> list[dict] | None:
    """
    Publie exactement les séances `ids`, celles que la page a montrées. Tout ou
    rien : si une seule n'est plus publiable (annulée, publiée, déplacée,
    supprimée entre-temps, identifiant ajouté à la main), rien n'est écrit et la
    réponse est None. Relu sous le verrou d'écriture.

    Returns:
        Les séances publiées (telles qu'avant), dans l'ordre d'affichage.
    """
    voulus = set(ids)
    publie, prevu = ETATS_TOURNOI_VERS_CRENEAU["annonce"]
    with transaction(conn):
        seances = [s for s in publiables(conn, reference, programme_actif=programme_actif,
                                         tournois_actif=tournois_actif)
                   if s["id_creneau"] in voulus]
        if not voulus or len(seances) != len(voulus):
            return None
        for s in seances:
            conn.execute(
                "UPDATE creneaux SET etat = ?, etat_tournoi = ?, date_modification = ? "
                "WHERE id_creneau = ?",
                (publie, prevu if s["est_tournoi"] else None, maintenant(), s["id_creneau"]))
    return seances
