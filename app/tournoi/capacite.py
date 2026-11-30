"""
Capacité des LIEUX du programme (lot creneaux-4, docs/conception-creneaux.md § 6).

Un créneau occupe `max(boites, 1)` tables de son lieu pendant sa durée
(arbitrage 6 de la série) ; un lieu qui a un nombre de tables est dépassé quand
la somme des créneaux qui se chevauchent le dépasse. JAMAIS bloquant : ce
module constate, les écrans alertent.

Un seul domicile, pour l'aperçu de l'import, le bandeau de la fiche et les
vues à venir (lot creneaux-5). Calcul pur : ni base ni requête.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app.services import FUSEAU_LOCAL, pluriel
from app.tournoi.grille import DUREE_DEFAUT_MIN, label_jour


@dataclass
class Depassement:
    """Un intervalle pendant lequel un lieu a plus de tables prises qu'il n'en a."""
    id_lieu: int
    lieu: str
    debut: datetime
    fin: datetime
    tables: int
    maximum: int         # le plus grand nombre de tables prises sur l'intervalle


def bornes(creneau: dict) -> tuple[datetime, datetime] | None:
    """
    Début et fin d'un créneau, ou None sans début lisible. Sans durée, la même
    durée par défaut que les grilles (`grille.DUREE_DEFAUT_MIN`).
    """
    try:
        debut = datetime.fromisoformat(creneau["date_heure"])
    except (TypeError, ValueError):
        return None
    return debut, debut + timedelta(minutes=creneau["duree_min"] or DUREE_DEFAUT_MIN)


def occupation(creneaux: list[dict], id_lieu: int) -> list[tuple[datetime, datetime, int]]:
    """
    Les intervalles `(début, fin, tables prises)` d'un lieu, dans l'ordre, sans ceux
    où rien n'est pris. Mêmes règles que `depassements`, qui en découle.
    """
    variations: dict[datetime, int] = {}
    for c in creneaux:
        if c["id_lieu"] != id_lieu or c["etat"] == "annule":
            continue
        b = bornes(c)
        if b is None:
            continue
        prises = max(c["boites"] or 1, 1)
        variations[b[0]] = variations.get(b[0], 0) + prises
        variations[b[1]] = variations.get(b[1], 0) - prises
    instants, prises, resultat = sorted(variations), 0, []
    for instant, suivant in zip(instants, instants[1:]):
        prises += variations[instant]
        if prises:
            resultat.append((instant, suivant, prises))
    return resultat


def depassements(creneaux: list[dict], lieux: list[dict]) -> list[Depassement]:
    """
    Les intervalles de dépassement, triés par début puis par lieu.

    Args:
        creneaux: dicts `id_lieu`, `date_heure` (UTC ISO), `duree_min`,
            `boites`, `etat`. Un créneau annulé, sans lieu, sans début ou dans
            un lieu sans nombre de tables n'entre pas dans le calcul.
        lieux: dicts `id_lieu`, `nom`, `tables`.

    Calcul exact, sur les bornes des créneaux : à chaque instant où un créneau
    commence ou finit, on sait combien de tables sont prises. Deux créneaux
    bout à bout ne se chevauchent pas. Deux dépassements qui se touchent n'en
    font qu'un, avec leur maximum.
    """
    resultat: list[Depassement] = []
    for lieu in lieux:
        if not lieu["tables"]:
            continue
        ouvert = None
        for debut, fin, prises in occupation(creneaux, lieu["id_lieu"]):
            if prises <= lieu["tables"]:
                ouvert = None
            elif ouvert is not None and ouvert.fin == debut:
                ouvert.fin, ouvert.maximum = fin, max(ouvert.maximum, prises)
            else:
                ouvert = Depassement(lieu["id_lieu"], lieu["nom"], debut, fin,
                                     lieu["tables"], prises)
                resultat.append(ouvert)
    return sorted(resultat, key=lambda d: (d.debut, d.lieu.casefold()))


def _heure(dt: datetime) -> str:
    """« 17 h », « 17 h 30 »."""
    return f"{dt.hour} h" + (f" {dt.minute:02d}" if dt.minute else "")


def phrase(d: Depassement, reference: date | None = None) -> str:
    """
    « Scène, samedi 14 novembre de 17 h à 19 h : 3 tables occupées pour 2 », avec
    l'année si elle diffère de celle de `reference`.
    """
    debut, fin = d.debut.astimezone(FUSEAU_LOCAL), d.fin.astimezone(FUSEAU_LOCAL)
    return (f"{d.lieu}, {label_jour(debut.date(), reference)} de {_heure(debut)} à {_heure(fin)} : "
            f"{d.maximum} {pluriel(d.maximum, 'table occupée', 'tables occupées')} "
            f"pour {d.tables}")
