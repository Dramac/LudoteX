"""
Préparer la sortie des boîtes d'une séance (lot creneaux-8, arbitrages 6 et 8 de
la série creneaux ; docs/conception-creneaux.md § 8.4).

Avant un tournoi de quatre tables, un bénévole doit aller chercher quatre boîtes
du jeu et les sortir « pour un tournoi » sans en oublier. LudoteX le PROPOSE, au
scanner, pendant les `FENETRE_PREPARER_MIN` minutes qui précèdent le début ; on
peut l'ignorer (« Pas besoin », cookie d'appareil, rien en base).

Ce module ne lit QUE la base des tournois (invariant des trois bases) : la
séance, son nombre de boîtes (`creneaux.boites`, arbitrage 6 : boîtes = tables)
et ses jeux liés (`creneaux_jeux`, par `reference_titre`). Les boîtes, leur
disponibilité et leur rangement vivent dans la base de prêt : c'est la ROUTE
(`app/routes/scanner.py`) qui lit les deux et fait le pont (arbitrage 8).

Rien n'est écrit ici : la séance ne garde aucune trace de sa préparation. Le
compteur « 2 / 4 » se calcule dans la base de prêt (`services.etat_preparation`)
à partir des sorties sans pochette du jour de la séance : le prêt garde son
modèle, et deux bénévoles qui préparent la même séance lisent le même compteur.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from app.services import FUSEAU_LOCAL, FUSEAU_UTC
from app.tournoi.creneaux import LIEU_SQL, MASQUE_SQL
from app.tournoi.grille import FIN_DE_NUIT, jour_de_programme

# La proposition paraît deux heures avant le début, comme la fenêtre « à venir »
# de l'écran de salle (`routes/live.FENETRE_A_VENIR_MIN`) et au-delà du plus long
# délai par défaut de l'alerte « rapportez les exemplaires » (90 min) : on prépare
# AVANT que l'écran ne réclame les boîtes. Constante, pas un réglage du bureau.
FENETRE_PREPARER_MIN = 120

# Le motif de la sortie selon le genre de la séance (choisi au lot creneaux-8) :
# un tournoi sort « pour un tournoi », une animation « pour une démo » — la seule
# autre sortie sans pochette, déjà hors statistiques. Les valeurs sont celles de
# `app.services.SORTIES_SANS_POCHETTE` ; la route les vérifie.
MOTIF_TOURNOI = "tournoi"
MOTIF_ANIMATION = "demo"

# Pourquoi une séance ne se prépare pas (vocabulaire fermé, lu par les gabarits).
REFUS = {
    "introuvable": "Cette séance n'existe plus.",
    "annule": "Cette séance est annulée : rien à sortir.",
    "termine": "Ce tournoi est terminé : rien à sortir.",
    "sans_boites": "Le nombre de boîtes de cette séance n'est pas renseigné.",
    "sans_jeu": "Aucun jeu du catalogue n'est lié à cette séance.",
}

_COLONNES = f"""
    c.id_creneau, c.intitule, c.jeu, c.date_heure, c.duree_min, c.boites,
    c.est_tournoi, c.etat, c.etat_tournoi, {LIEU_SQL} AS lieu, {MASQUE_SQL} AS masque
"""
_JOINTURE = "FROM creneaux c LEFT JOIN lieux_creneaux l ON l.id_lieu = c.id_lieu"


def _refs(conn: sqlite3.Connection, id_creneau: int) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT reference_titre FROM creneaux_jeux WHERE id_creneau = ? ORDER BY rowid",
        (id_creneau,))]


def _seance(conn: sqlite3.Connection, ligne) -> dict:
    s = dict(ligne)
    s["refs"] = _refs(conn, s["id_creneau"])
    s["est_tournoi"] = bool(s["est_tournoi"])
    s["motif"] = MOTIF_TOURNOI if s["est_tournoi"] else MOTIF_ANIMATION
    return s


def seance(conn: sqlite3.Connection, id_creneau) -> dict | None:
    """
    La séance `id_creneau` telle que la préparation la lit, ou None (identifiant
    inconnu ou illisible : jamais une erreur). Clés : `id_creneau`, `intitule`,
    `jeu`, `date_heure`, `duree_min`, `boites`, `est_tournoi`, `etat`,
    `etat_tournoi`, `lieu`, `refs` (références liées, dans l'ordre), `motif`.
    """
    try:
        ident = int(id_creneau)
    except (TypeError, ValueError):
        return None
    ligne = conn.execute(f"SELECT {_COLONNES} {_JOINTURE} WHERE c.id_creneau = ?",
                         (ident,)).fetchone()
    return _seance(conn, ligne) if ligne else None


def refus(s: dict | None) -> str | None:
    """
    Le code (clé de `REFUS`) qui empêche de préparer la séance, ou None si on peut.

    Préparer n'exige ni la fenêtre ni la publication : depuis la page de gestion, un
    bénévole prépare quand il veut. Seuls comptent une séance qui existe, ni annulée
    ni terminée, avec un nombre de boîtes et au moins un jeu lié.
    """
    if s is None:
        return "introuvable"
    if s["etat"] == "annule":
        return "annule"
    if s["est_tournoi"] and s["etat_tournoi"] == "termine":
        return "termine"
    if not s["boites"] or s["boites"] < 1:
        return "sans_boites"
    if not s["refs"]:
        return "sans_jeu"
    return None


def _a_venir(s: dict) -> bool:
    """Pas encore commencée (la requête de `a_proposer` ne lit que les publiées)."""
    if s["est_tournoi"]:
        # Annoncé ou inscriptions ouvertes : ni lancé ni terminé. Un déroulé
        # illisible se présente en brouillon (`creneaux.ETAT_TOURNOI_SQL`) : pas proposé.
        return s["etat_tournoi"] in ("prevu", "inscriptions")
    return True


def a_proposer(conn: sqlite3.Connection, instant: datetime | None = None) -> list[dict]:
    """
    Les séances à proposer au scanner, la plus proche d'abord : publiques, ni
    annulées ni lancées, qui commencent dans les `FENETRE_PREPARER_MIN` minutes
    (début compris entre maintenant et maintenant + la fenêtre), avec un nombre de
    boîtes et au moins un jeu lié. Une séance sans date n'est jamais proposée.
    """
    maintenant_dt = instant or datetime.now(FUSEAU_UTC)
    limite = maintenant_dt + timedelta(minutes=FENETRE_PREPARER_MIN)
    lignes = conn.execute(
        f"SELECT {_COLONNES} {_JOINTURE} WHERE c.etat = 'publie' AND c.boites >= 1"
        " AND c.date_heure IS NOT NULL"
        " AND EXISTS (SELECT 1 FROM creneaux_jeux j WHERE j.id_creneau = c.id_creneau)"
    ).fetchall()
    trouves = []
    for ligne in lignes:
        s = _seance(conn, ligne)
        try:
            debut = datetime.fromisoformat(s["date_heure"])
        except (TypeError, ValueError):
            continue
        if debut.tzinfo is None:
            debut = debut.replace(tzinfo=FUSEAU_UTC)
        if not (maintenant_dt <= debut <= limite) or not _a_venir(s) or refus(s):
            continue
        s["debut"] = debut
        trouves.append(s)
    return sorted(trouves, key=lambda s: (s["debut"], s["id_creneau"]))


def debut_du_jour(date_heure_iso: str | None, instant: datetime | None = None) -> str:
    """
    Depuis quand une sortie compte pour la séance : 6 h (heure locale) du jour de
    programme de son début (`grille.jour_de_programme`, règle de la nuit), en UTC,
    au format de `app.services.maintenant`. Sans date lisible : le jour de
    programme de maintenant.

    Une boîte sortie « pour un tournoi » la veille et jamais rendue ne compte donc
    pas pour la séance du lendemain ; deux séances du même jeu le même jour se
    partagent le compte (dit au compte rendu du lot creneaux-8).
    """
    try:
        debut = datetime.fromisoformat(date_heure_iso)
        if debut.tzinfo is None:
            debut = debut.replace(tzinfo=FUSEAU_UTC)
    except (TypeError, ValueError):
        debut = instant or datetime.now(FUSEAU_UTC)
    jour = jour_de_programme(debut.astimezone(FUSEAU_LOCAL))
    six_heures = datetime.combine(jour, FIN_DE_NUIT, tzinfo=FUSEAU_LOCAL)
    return six_heures.astimezone(FUSEAU_UTC).isoformat(timespec="seconds")
