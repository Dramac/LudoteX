"""
Le GAGNANT d'un tournoi et le palmarès (lot creneaux-6b, arbitrage 10).

⚠️ DONNÉE PERSONNELLE PUBLIQUE, et une porte : un pseudo ou un nom d'équipe, un seul
par tournoi, tapé par un bénévole même sans inscription (docs/conception-creneaux.md
§ 9, wiki/Rgpd.md). Deux colonnes EXCLUSIVES de `creneaux` :

- `id_inscription_gagnante` : le gagnant est un inscrit. Son nom n'est PAS recopié, il
  se lit dans l'inscription : se désinscrire ou être retiré l'efface (clé étrangère
  `ON DELETE SET NULL`), sans comparer des noms, que deux inscrits peuvent partager.
- `gagnant` : un texte libre, pour la liste papier. Aucun code de désinscription ne
  l'efface : seuls un bénévole (corriger, effacer) ou le bureau (purge).

Les AUTRES modules n'écrivent jamais ces colonnes et ne lisent jamais le nom : ni
grille, ni programme, ni `.ics`, ni trame, ni export, ni statistiques.

Aucune journalisation ici, et aucun nom dans ce que rendent les refus : des codes
(`REFUS`), que la route journalise.

EFFACER SUR LES OCTETS. Le nom ne doit survivre ni dans la page du fichier
(`secure_delete`, posé sur TOUTE connexion, voir `models.PRAGMAS`), ni dans le
journal d'écriture (`creneaux.vider_le_journal_d_ecriture`, après chaque geste).

Ce module ne lit que la base tournois : la route transmet la date de l'événement.
"""

from __future__ import annotations

import sqlite3
import unicodedata
from datetime import date, datetime

from app.services import maintenant, transaction
from app.tournoi import services, trame
from app.tournoi.creneaux import (
    ETATS_TOURNOI_NON_LISTES,
    TOURNOI_PUBLIC_SQL,
    TOURNOIS_SQL,
    vider_le_journal_d_ecriture,
)
from app.tournoi.grille import _local_naive, jour_de_programme, label_jour

NOM_MAX = services.PSEUDO_MAX

# La consigne sous le champ, citée mot pour mot par le wiki.
CONSIGNE = "Un pseudo ou un nom d'équipe, pas de nom complet : il sera public."

# Liste FERMÉE : un code voyage (journal), jamais une saisie.
REFUS = {
    "annule": "Ce tournoi est annulé : le gagnant n'est pas enregistré. Votre saisie est "
              "gardée ci-dessous.",
    "brouillon": "Ce tournoi est en brouillon, le public ne le voit pas : le gagnant n'est "
                 "pas enregistré. Votre saisie est gardée ci-dessous.",
    "inscrit_absent": "Cette personne ou cette équipe n'est plus inscrite à ce tournoi : "
                      "rien n'a changé. Choisissez de nouveau, ou écrivez un nom.",
    "long": f"Le nom est trop long ({NOM_MAX} caractères au plus) : raccourcissez-le. "
            "Rien n'a changé.",
    "deux": "Un inscrit est choisi ET un nom est écrit : rien n'a changé. Gardez l'un des deux.",
}

GRAINS = ("passees", "en_cours", "toutes")

# Le nom du gagnant, quelle que soit la colonne. La jointure vérifie le tournoi : une
# inscription d'un AUTRE tournoi (base retouchée à la main) ne s'affiche jamais.
_SOURCE_SQL = (f"{TOURNOIS_SQL} t JOIN creneaux g ON g.id_creneau = t.id_tournoi "
               "LEFT JOIN inscriptions gi ON gi.id_inscription = g.id_inscription_gagnante "
               "AND gi.id_creneau = g.id_creneau")
_NOM_SQL = "COALESCE(gi.pseudo, g.gagnant)"
_PORTE_SQL = "(gagnant IS NOT NULL OR id_inscription_gagnante IS NOT NULL)"


# ===========================================================================
# Lire
# ===========================================================================
def lire(conn: sqlite3.Connection, id_tournoi: int) -> dict | None:
    """`{nom, id_inscription}` (None : texte libre) du gagnant, ou None s'il n'y en a pas."""
    l = conn.execute(
        f"SELECT {_NOM_SQL} AS nom, gi.id_inscription FROM {_SOURCE_SQL} "
        "WHERE t.id_tournoi = ?", (id_tournoi,)).fetchone()
    return dict(l) if l is not None and l["nom"] else None


def lire_public(conn: sqlite3.Connection, tournoi: dict) -> str | None:
    """Le nom que la page publique montre : aucun en brouillon ni annulé."""
    if tournoi["etat"] in ETATS_TOURNOI_NON_LISTES or tournoi["annule"]:
        return None
    g = lire(conn, tournoi["id_tournoi"])
    return g["nom"] if g else None


def nettoyer(nom: str | None) -> str:
    """Espaces réduits, caractères de contrôle et d'inversion du sens de lecture retirés."""
    sans = "".join(" " if unicodedata.category(c) == "Cc" else c for c in nom or ""
                   if unicodedata.bidirectional(c) not in _SENS_FORCE)
    return " ".join(sans.split())


_SENS_FORCE = {"LRE", "RLE", "LRO", "RLO", "PDF", "LRI", "RLI", "FSI", "PDI"}


# ===========================================================================
# Le premier du classement
# ===========================================================================
def premiers(conn: sqlite3.Connection, tournoi: dict) -> list[int]:
    """
    Les inscrits premiers du classement (plusieurs : ex aequo), ou []. Sert à PROPOSER,
    jamais à enregistrer. Vide tant que le tournoi n'est pas joué jusqu'au bout : un
    meneur provisoire n'est pas un gagnant (high score : dès qu'un score est saisi, rien
    ne dit qu'il en manque).
    """
    mode, id_tournoi = tournoi["mode_scoring"], tournoi["id_tournoi"]
    if tournoi["etat"] not in ("lance", "termine") or not mode:
        return []
    if mode == "high_score":
        points = dict(conn.execute(
            "SELECT i.id_inscription, MAX(r.score_a) FROM inscriptions i JOIN rencontres r "
            "ON r.id_creneau = i.id_creneau AND r.participant_a = i.id_inscription "
            "WHERE i.id_creneau = ? AND r.score_a IS NOT NULL GROUP BY 1",
            (id_tournoi,)).fetchall())
    else:
        derniere = services.ronde_courante(conn, id_tournoi)
        if not derniere or derniere < (tournoi["nb_rondes"] or 0) or not all(
                services.ronde_complete(conn, id_tournoi, n) for n in range(1, derniere + 1)):
            return []
        if mode == "elimination":
            finale = services._gagnants_du_tour(conn, id_tournoi, derniere)
            return [finale[0]] if len(finale) == 1 and finale[0] is not None else []
        points = services.points_suisse(conn, id_tournoi)
    meilleur = max(points.values(), default=None)
    return [i for i, p in points.items() if p == meilleur]


def contexte(conn: sqlite3.Connection, tournoi: dict) -> dict:
    """
    Ce que la page de gestion affiche : le gagnant, la proposition (un seul premier, et
    rien d'enregistré), les ex aequo, et si le gagnant enregistré diverge du classement.
    """
    actuel, tetes = lire(conn, tournoi["id_tournoi"]), premiers(conn, tournoi)
    noms = services._participants(conn, tournoi["id_tournoi"])
    diverge = False
    if actuel and tetes:
        diverge = (actuel["id_inscription"] not in tetes if actuel["id_inscription"]
                   else actuel["nom"].casefold() not in {noms[i].casefold() for i in tetes})
    return {"actuel": actuel, "diverge": diverge,
            "propose": tetes[0] if len(tetes) == 1 and not actuel else None,
            "ex_aequo": len(tetes) if len(tetes) > 1 else 0,
            "saisissable": refus_etat(tournoi) is None}


# ===========================================================================
# Écrire
# ===========================================================================
def refus_etat(tournoi: dict) -> str | None:
    """Le code qui interdit d'enregistrer, d'après l'état ; None si rien ne l'interdit."""
    if tournoi["annule"]:
        return "annule"
    return "brouillon" if tournoi["etat"] == "brouillon" else None


def enregistrer(conn: sqlite3.Connection, id_tournoi: int, *, id_inscription: int | None = None,
                nom: str = "", terminer: bool = False, vide_efface: bool = True,
                publier: bool = False) -> dict:
    """
    Enregistre le gagnant : un inscrit (`id_inscription`) OU un texte. Écrire l'un vide
    l'autre. Les deux vides : efface, si `vide_efface` (la page affichée montrait un
    gagnant ; sinon un formulaire resté ouvert effacerait celui d'un collègue).

    Tout se relit SOUS le verrou : état, inscription, appartenance. Aucune écriture n'a
    lieu avant que toute la saisie soit bonne.

    Args:
        terminer: termine aussi le tournoi, si son état le permet. Ses inscrits ne
            deviennent pas publics pour autant (`services.noms_publics`).
        publier: « Rétablir / Annoncer et enregistrer », la sortie en un tap d'un refus
            d'état.

    Returns:
        `{"ok": True, "fait": "enregistre"|"efface"|"rien", "etats": [états écrits]}` ou
        `{"ok": False, "raison": "introuvable" ou un code de REFUS}`.
    """
    nom = nettoyer(nom)
    with transaction(conn):
        res = _enregistrer(conn, id_tournoi, id_inscription, nom, terminer, vide_efface, publier)
    if res["ok"] and not conn.in_transaction:
        vider_le_journal_d_ecriture(conn)
    return res


def _enregistrer(conn, id_tournoi, id_inscription, nom, terminer, vide_efface, publier) -> dict:
    t = services.get_tournoi(conn, id_tournoi)
    if t is None:
        return {"ok": False, "raison": "introuvable"}
    if id_inscription is not None and nom:
        return {"ok": False, "raison": "deux"}
    if len(nom) > NOM_MAX:
        return {"ok": False, "raison": "long"}
    if id_inscription is not None and conn.execute(
            "SELECT 1 FROM inscriptions WHERE id_inscription = ? AND id_creneau = ?",
            (id_inscription, id_tournoi)).fetchone() is None:
        return {"ok": False, "raison": "inscrit_absent"}
    raison = refus_etat(t)
    if raison and not publier:
        return {"ok": False, "raison": raison}
    if id_inscription is None and not nom:
        if not vide_efface:
            return {"ok": True, "fait": "rien", "etats": []}
        return {"ok": True, "fait": "efface" if _effacer(conn, id_tournoi) else "rien",
                "etats": []}
    etats = []
    if raison == "annule":
        etats.append(services.retablir_tournoi(conn, id_tournoi))
    if raison and services.get_tournoi(conn, id_tournoi)["etat"] == "brouillon":
        services._ecrire_etat(conn, id_tournoi, "annonce")
        etats.append("annonce")
    conn.execute(
        "UPDATE creneaux SET gagnant = ?, id_inscription_gagnante = ?, date_modification = ? "
        "WHERE id_creneau = ? AND est_tournoi = 1",
        (nom or None, id_inscription, maintenant(), id_tournoi))
    etat = services.get_tournoi(conn, id_tournoi)["etat"]
    if terminer and "termine" in services.TRANSITIONS.get(etat, set()):
        services._ecrire_etat(conn, id_tournoi, "termine")
        etats.append("termine")
    return {"ok": True, "fait": "enregistre", "etats": etats}


def _effacer(conn: sqlite3.Connection, id_tournoi: int) -> bool:
    return conn.execute(
        "UPDATE creneaux SET gagnant = NULL, id_inscription_gagnante = NULL, "
        f"date_modification = ? WHERE id_creneau = ? AND {_PORTE_SQL}",
        (maintenant(), id_tournoi)).rowcount > 0


def effacer(conn: sqlite3.Connection, id_tournoi: int) -> bool:
    """
    Efface le gagnant, dans TOUT état : comme se désinscrire, retirer un nom reste
    possible sur un tournoi annulé ou remis en brouillon.
    """
    with transaction(conn):
        fait = _effacer(conn, id_tournoi)
    if not conn.in_transaction:
        vider_le_journal_d_ecriture(conn)
    return fait


# ===========================================================================
# Palmarès public
# ===========================================================================
def reference(premier_jour: date | None, aujourd_hui: date) -> date:
    """
    Le jour qui borne l'édition en cours (`trame.en_cours`). Sans date d'événement,
    aujourd'hui : sans elle, toutes les éditions passées seraient publiques.
    """
    return premier_jour or aujourd_hui


def palmares(conn: sqlite3.Connection, ref: date) -> list[dict]:
    """
    Les tournois publics de l'édition en cours qui ont un gagnant, par jour de programme
    (règle de la nuit) puis heure : `[{label, tournois}]`, les sans date en dernier.
    """
    jours: dict[date | None, list] = {}
    for l in conn.execute(
            f"SELECT t.id_tournoi, t.nom AS titre, t.jeu, t.date_heure, {_NOM_SQL} AS gagnant "
            f"FROM {_SOURCE_SQL} WHERE {TOURNOI_PUBLIC_SQL} AND {_NOM_SQL} IS NOT NULL"):
        if not trame.en_cours(l["date_heure"], ref):
            continue
        try:
            debut = _local_naive(l["date_heure"])
        except (TypeError, ValueError, OverflowError):
            debut = None
        jours.setdefault(jour_de_programme(debut) if debut else None, []).append({
            **dict(l), "heure": debut.strftime("%H:%M") if debut else "",
            "instant": datetime.fromisoformat(l["date_heure"]).timestamp() if debut else 0.0,
            "jeu": l["jeu"] if l["jeu"] != l["titre"] else None})
    resultat = []
    for jour in sorted(jours, key=lambda j: j or date.max):
        resultat.append({
            "label": label_jour(jour, ref).capitalize() if jour else "Sans date",
            # L'instant, pas l'heure affichée : la nuit du changement d'heure reste en ordre.
            "tournois": sorted(jours[jour], key=lambda t: (
                t["instant"], t["titre"].casefold(), t["id_tournoi"]))})
    return resultat


# ===========================================================================
# Purge par le bureau
# ===========================================================================
def _ids(conn: sqlite3.Connection, grain: str, ref: date) -> list[int]:
    # Sans condition d'état ni de genre : ce qui n'est pas montré se purge aussi.
    return [l["id_creneau"] for l in conn.execute(
                f"SELECT id_creneau, date_heure FROM creneaux WHERE {_PORTE_SQL}")
            if grain == "toutes" or trame.en_cours(l["date_heure"], ref) == (grain == "en_cours")]


def compter(conn: sqlite3.Connection, ref: date) -> dict[str, int]:
    """Nombre de gagnants en base, par grain de purge (`GRAINS`)."""
    return {grain: len(_ids(conn, grain, ref)) for grain in GRAINS}


def purger(conn: sqlite3.Connection, grain: str, ref: date) -> int:
    """
    Efface les gagnants du `grain` (`GRAINS`), jamais les inscriptions ni les scores ;
    rend leur nombre. Les archives déjà écrites les gardent jusqu'à leur rotation.
    """
    if grain not in GRAINS:
        return 0
    with transaction(conn):
        fait = sum(_effacer(conn, i) for i in _ids(conn, grain, ref))
    vider_le_journal_d_ecriture(conn)
    return fait
