"""
Helpers de CRÉNEAU partagés par les modules du sous-paquet `tournoi`.

Extrait de `app/tournoi/services.py` à l'occasion du module « Programme du
week-end » (docs/conception-programme.md §3/§5) : la frise de la page
d'accueil (`tournoi.services.planning`) et la fusion `programme.imminents`
ont toutes deux besoin des mêmes notions de granularité de grille, de libellé
de jour et de répartition en couloirs. `tournoi.services` réimporte ces noms
tels quels (aucune signature publique ne change, aucun test existant n'a à
être modifié).
"""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta

from app.services import FUSEAU_LOCAL, FUSEAU_UTC, format_heure, format_plage

# Sert la frise de la page d'accueil. Granularité d'une « ligne » = SLOT_MIN ;
# un tournoi/élément de programme sans durée renseignée occupe DUREE_DEFAUT_MIN.
SLOT_MIN = 30
DUREE_DEFAUT_MIN = 60

_JOURS_FR = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
_MOIS_FR = ["", "janvier", "février", "mars", "avril", "mai", "juin", "juillet",
            "août", "septembre", "octobre", "novembre", "décembre"]


def label_jour(j: date, reference: date | None = None) -> str:
    """
    Libellé lisible d'une date, ex. « samedi 13 juin ». Avec une date de
    `reference`, l'année s'ajoute si elle en diffère (plusieurs éditions).
    """
    annee = f" {j.year}" if reference is not None and j.year != reference.year else ""
    return f"{_JOURS_FR[j.weekday()]} {j.day} {_MOIS_FR[j.month]}{annee}"


def _local_naive(iso_utc: str) -> datetime:
    """Horodatage UTC ISO -> datetime local NAÏF (sans tz, pour l'arithmétique de grille)."""
    return datetime.fromisoformat(iso_utc).astimezone(FUSEAU_LOCAL).replace(tzinfo=None)


# Règle de la nuit (arbitrage 7 de la série creneaux) : une heure AVANT six heures
# appartient à la nuit qui suit le jour qui précède. SEUL domicile : la trame,
# l'import, les frises et la grille par lieu la lisent ici.
FIN_DE_NUIT = time(6, 0)


def jour_de_programme(local: datetime) -> date:
    """Le jour du programme d'une heure locale : dimanche 0 h 30 est de samedi."""
    return local.date() - timedelta(days=1) if local.time() < FIN_DE_NUIT else local.date()


def jours_de_l_evenement(valeur: str | None) -> list[date]:
    """
    Les jours de programme d'une édition : la date d'événement réglée
    (`parametres.evenement_date` de la base de PRÊT, 'AAAA-MM-JJ') et son
    lendemain. Liste vide sans date ou si elle ne se lit pas (jamais bloquant).

    SEUL domicile de la règle « deux jours » : `/programme`, `/grille` et le
    menu (lot agenda-3) la lisent ici. La valeur est lue par l'appelant, qui
    seul ouvre la base de prêt.
    """
    if not valeur:
        return []
    try:
        jour1 = datetime.strptime(valeur, "%Y-%m-%d").date()
    except ValueError:
        return []
    return [jour1, jour1 + timedelta(days=1)]


def heures_bloc(date_heure_iso: str, duree_min: int | None) -> str:
    """« 23h30 – 1h » : début et fin RÉELS (durée écoulée, changement d'heure compris)."""
    debut = datetime.fromisoformat(date_heure_iso).astimezone(FUSEAU_UTC)
    fin = debut + timedelta(minutes=duree_min or DUREE_DEFAUT_MIN)
    return format_plage(debut.astimezone(FUSEAU_LOCAL), fin.astimezone(FUSEAU_LOCAL))


def bornes_bloc(date_heure_iso: str | None, duree_min: int | None):
    """
    Bornes locales (début, fin) d'un créneau, ou None si la date est
    absente/invalide (jamais bloquant : l'appelant ignore la ligne).

    Applique les deux règles communes à la frise des tournois et à celle du
    programme : une durée absente vaut DUREE_DEFAUT_MIN, et un bloc ne dépasse
    jamais la fin de son jour de programme (6 h le lendemain : la grille est
    journalière). Ce sont des bornes de DESSIN ; l'heure affichée est celle de
    `heures_bloc`, qui ne coupe rien.
    """
    if not date_heure_iso:
        return None
    try:
        debut = _local_naive(date_heure_iso)
    except (ValueError, TypeError):
        return None
    fin = debut + timedelta(minutes=duree_min or DUREE_DEFAUT_MIN)
    fin_du_jour = datetime.combine(jour_de_programme(debut) + timedelta(days=1), FIN_DE_NUIT)
    return debut, min(fin, fin_du_jour)


def assembler_jours(par_jour: dict, jours: list[date], *, cle_tri: str = "nom") -> list[dict]:
    """
    Transforme des blocs regroupés par jour en grille prête à afficher :
    tri, répartition en couloirs, coordonnées de grille (lignes/colonnes en
    pas de SLOT_MIN) et étiquettes d'heures.

    Chaque bloc doit porter `debut_dt`, `fin_dt` et la clé de tri secondaire
    (`cle_tri`, « nom » pour un tournoi, « intitulé » pour un élément de
    programme). Renvoie une liste de dicts, un par jour, dans l'ordre de
    `jours`.

    Extrait de `tournoi.services.planning` et de `programme.grille`, qui en
    portaient chacun une copie littérale : la frise fusionnée de l'accueil en
    a besoin une troisième fois. Le rendu CSS est identique pour les trois.
    """
    resultat = []
    for j in jours:
        blocs = sorted(par_jour[j], key=lambda b: (b["debut_dt"], b.get(cle_tri) or ""))
        jour = {"date": j, "label": label_jour(j), "blocs": blocs, "vide": not blocs}
        if blocs:
            h0 = min(b["debut_dt"] for b in blocs).replace(minute=0, second=0, microsecond=0)
            fin_max = max(b["fin_dt"] for b in blocs)
            if fin_max.minute or fin_max.second:      # arrondi à l'heure supérieure
                fin_max = fin_max.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
            jour["nb_slots"] = int((fin_max - h0).total_seconds() // 60 // SLOT_MIN)
            for b in blocs:
                debut_min = (b["debut_dt"] - h0).total_seconds() / 60
                duree_bloc = (b["fin_dt"] - b["debut_dt"]).total_seconds() / 60
                b["row_debut"] = int(debut_min // SLOT_MIN) + 1
                b["row_span"] = max(1, math.ceil(duree_bloc / SLOT_MIN))
            jour["nb_couloirs"] = _calculer_couloirs(blocs)
            for b in blocs:
                b["col"] = b["couloir"] + 2            # colonne 1 = gouttière des heures
            heures, h = [], h0
            while h < fin_max:
                heures.append({"row": int((h - h0).total_seconds() // 60 // SLOT_MIN) + 1,
                               "label": format_heure(h.hour)})
                h += timedelta(hours=1)
            jour["heures"] = heures
        resultat.append(jour)
    return resultat


def _calculer_couloirs(blocs: list[dict]) -> int:
    """
    Affecte un couloir (colonne) à chaque bloc pour gérer les chevauchements, par
    partition d'intervalles : chaque bloc prend le premier couloir libre (dont le
    dernier bloc est terminé). `blocs` doit être trié par début. Modifie chaque
    bloc (clé 'couloir') et renvoie le nombre de couloirs utilisés.

    Sur les lignes DESSINÉES (arrondies à SLOT_MIN), pas sur les heures : une séance
    de 14 h 10 à 14 h 20 et une de 14 h 20 à 14 h 50 occupent la même ligne, et la
    seconde recouvrait entièrement la première.
    """
    fins_couloirs: list[int] = []
    for b in blocs:
        place = False
        debut, fin_bloc = b["row_debut"], b["row_debut"] + b["row_span"]
        for i, fin in enumerate(fins_couloirs):
            if debut >= fin:        # ce couloir s'est libéré
                b["couloir"] = i
                fins_couloirs[i] = fin_bloc
                place = True
                break
        if not place:
            b["couloir"] = len(fins_couloirs)
            fins_couloirs.append(fin_bloc)
    return len(fins_couloirs)
