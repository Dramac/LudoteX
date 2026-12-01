"""
Inscrire, corriger, retirer un joueur AU COMPTOIR (lot creneaux-6c, arbitrages 11, 22).

Un bénévole, debout, un téléphone, le wifi de la salle, trente noms d'affilée. L'écran
est `tournoi_inscrits.html`, les routes `routes_inscrits.py`. L'inscription PUBLIQUE
(`services.inscrire`) ne passe pas par ici et ne change pas.

RIEN NE BLOQUE SANS LE DIRE. Un refus est un code (`REFUS`) ; la saisie reste à l'écran.
Deux refus n'en sont pas vraiment : « complet » et « déjà inscrit » sont des questions,
et « Inscrire quand même » y répond.

UN ENVOI REJOUÉ NE DOUBLE PERSONNE EN SILENCE (second appui sans JavaScript, wifi lent,
page rechargée). Deux gardes :
- le JETON D'ENVOI, tiré à l'affichage du formulaire et gardé sur l'inscription : le même
  envoi rend la même inscription. Avec un AUTRE nom (retour en arrière, pseudo corrigé
  entre-temps), il n'écrit rien et demande ;
- le NOMBRE D'HOMONYMES vu par le bénévole : « Inscrire quand même » vaut pour celui qu'il
  a lu, pas pour l'inscription que son premier envoi vient d'ajouter.

Tout se relit SOUS le verrou (`transaction`) : état, places, homonymes, appartenance de
l'inscription au tournoi.

Aucune journalisation ici, et aucun nom dans un code de refus. Corriger et retirer
effacent l'ancien nom sur les OCTETS : `secure_delete` est posé sur toute connexion
(`models.PRAGMAS`), et le journal d'écriture est vidé après chaque geste.
"""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
import unicodedata

from app.services import transaction
from app.tournoi import gagnant, services
from app.tournoi.creneaux import vider_le_journal_d_ecriture
from app.tournoi.gagnant import nettoyer

NOM_MAX = services.PSEUDO_MAX

# La consigne sous le champ, citée mot pour mot par le wiki.
CONSIGNE = "Un pseudo, pas de nom complet."
CONSIGNE_EQUIPE = "Un nom d'équipe, pas de nom complet."

# Liste FERMÉE : un code voyage (journal, gabarit), jamais une saisie. `{…}` : rempli
# par le gabarit avec des nombres, jamais par un nom.
REFUS = {
    "vide": "Aucun nom n'est écrit : rien n'est enregistré.",
    "long": f"Le nom est trop long ({NOM_MAX} caractères au plus) : raccourcissez-le. "
            "Rien n'est enregistré.",
    "membre_long": f"Le nom d'un membre est trop long ({NOM_MAX} caractères au plus) : "
                   "raccourcissez-le. Rien n'est enregistré.",
    "annule": "Ce tournoi est annulé : rien n'est enregistré, votre saisie est gardée.",
    "termine": "Ce tournoi est terminé : on ne peut plus y inscrire personne.",
    "elimination": "L'arbre de ce tournoi est déjà tiré : une personne ajoutée maintenant "
                   "ne jouerait aucune rencontre. Elle n'est pas inscrite.",
    "round_robin": "Toutes les rencontres de ce tournoi sont déjà tirées : une personne "
                   "ajoutée maintenant n'en jouerait aucune. Elle n'est pas inscrite.",
    "rondes_finies": "La dernière ronde de ce tournoi est déjà tirée : une personne ajoutée "
                     "maintenant ne jouerait aucune rencontre. Elle n'est pas inscrite.",
    "formulaire_servi": "Ce formulaire a déjà servi à inscrire quelqu'un, sous un autre nom. "
                        "Est-ce bien une autre personne ?",
    "complet": "Ce tournoi est complet.",
    "deja_inscrit": "Ce nom est déjà inscrit.",
    "inconnue": "Cette inscription n'existe plus : rien n'a changé.",
    "introuvable": "Ce tournoi n'existe plus.",
}

# Refus qui tiennent à l'état : aucun nom, si bien écrit soit-il, ne passerait.
REFUS_ETAT = ("annule", "termine", "elimination", "round_robin", "rondes_finies")

_JETON = re.compile(r"[A-Za-z0-9_-]{8,64}")


def nouveau_jeton() -> str:
    """Jeton d'un formulaire d'inscription, tiré à chaque affichage."""
    return secrets.token_urlsafe(12)


def cle(nom: str | None) -> str:
    """Ce qui fait que deux noms sont « le même » : ni la casse, ni les espaces, ni l'invisible."""
    return "".join(c for c in unicodedata.normalize("NFKC", nom or "").casefold()
                   if not c.isspace() and unicodedata.category(c) not in ("Cf", "Cc"))


def _raison_nom(nom: str) -> str | None:
    if not cle(nom):                    # vide, ou fait de seuls caractères invisibles
        return "vide"
    return "long" if len(nom) > NOM_MAX else None


def _membres_nets(membres) -> list[str]:
    return [m for m in (nettoyer(x) for x in membres or []) if cle(m)]


def _homonymes(conn: sqlite3.Connection, id_tournoi: int, nom: str) -> int:
    voulu = cle(nom)
    return sum(cle(l["pseudo"]) == voulu for l in conn.execute(
        "SELECT pseudo FROM inscriptions WHERE id_creneau = ?", (id_tournoi,)))


def lire(conn: sqlite3.Connection, id_tournoi: int, id_inscription: int) -> dict | None:
    """L'inscription, seulement si elle est de CE tournoi."""
    l = conn.execute(
        f"SELECT {services._COLONNES_INSCRIPTION} FROM inscriptions "
        "WHERE id_inscription = ? AND id_creneau = ?", (id_inscription, id_tournoi)).fetchone()
    return None if l is None else {**dict(l), "membres_liste": services.parse_membres(l["membres"])}


# ===========================================================================
# Inscrire
# ===========================================================================
def refus_etat(conn: sqlite3.Connection, t: dict, etat: str | None = None) -> str | None:
    """
    Ce qui empêche d'inscrire, d'après l'état : un code de `REFUS_ETAT`, ou None.
    `etat` : l'état à considérer, pour savoir si rétablir un annulé servirait à quelque chose.

    LANCÉ, selon le mode : une personne qui ne jouerait jamais ne doit pas croire qu'elle
    joue. High score : sa ligne de score se crée à l'affichage. Ronde suisse : la ronde
    suivante apparie tous les inscrits, tant qu'il en reste une à tirer. Élimination et
    round robin : tout est tiré au lancement.
    """
    if etat is None:
        if t["annule"]:
            return "annule"
        etat = t["etat"]
    if etat == "termine":
        return "termine"
    if etat != "lance":
        return None
    if t["mode_scoring"] in ("elimination", "round_robin"):
        return t["mode_scoring"]
    if t["mode_scoring"] == "ronde_suisse" and (
            services.ronde_courante(conn, t["id_tournoi"]) >= (t["nb_rondes"] or 0)):
        return "rondes_finies"
    return None


def inscrire(conn: sqlite3.Connection, id_tournoi: int, pseudo: str, membres=None, *,
             jeton: str = "", complet_vu: bool = False, homonymes_vus: int = 0,
             retablir: bool = False) -> dict:
    """
    Inscrit un joueur ou une équipe. Les membres sont facultatifs, et ignorés hors équipes.

    Args:
        jeton: jeton d'envoi du formulaire (vide : ancien formulaire, aucun rejeu reconnu).
        complet_vu, homonymes_vus: ce que « Inscrire quand même » confirme.
        retablir: « Rétablir le tournoi et inscrire », seulement si l'inscription aboutit.

    Returns:
        `{"ok": True, "id_inscription", "deja": rejeu reconnu, "retabli": état ou None}` ou
        `{"ok": False, "raisons": [codes de REFUS], "homonymes": n}`.
    """
    pseudo, membres = nettoyer(pseudo), _membres_nets(membres)
    jeton = jeton if _JETON.fullmatch(jeton or "") else ""
    with transaction(conn):
        t = services.get_tournoi(conn, id_tournoi)
        if t is None:
            return {"ok": False, "raisons": ["introuvable"], "homonymes": 0}
        # Le rejeu d'abord : il a réussi la première fois, quoi qu'il se soit passé depuis.
        servi = conn.execute(
            "SELECT id_inscription, pseudo FROM inscriptions WHERE id_creneau = ? "
            "AND jeton_envoi = ?", (id_tournoi, jeton)).fetchone() if jeton else None
        if servi and cle(servi["pseudo"]) == cle(pseudo):
            return {"ok": True, "id_inscription": servi["id_inscription"], "deja": True,
                    "retabli": None}
        raisons, homonymes = [], 0
        raison = _raison_nom(pseudo)
        if raison:
            raisons.append(raison)
        if t["par_equipes"] and any(len(m) > NOM_MAX for m in membres):
            raisons.append("membre_long")
        if raisons:
            return {"ok": False, "raisons": raisons, "homonymes": 0}
        raison = refus_etat(conn, t)
        if raison == "annule" and retablir:
            raison = refus_etat(conn, t, services.etat_retabli(conn, id_tournoi))
        if raison:
            return {"ok": False, "raisons": [raison], "homonymes": 0}
        if servi:
            raisons.append("formulaire_servi")
        if not complet_vu and services.places_restantes(conn, t) == 0:
            raisons.append("complet")
        homonymes = _homonymes(conn, id_tournoi, pseudo)
        if homonymes > homonymes_vus:
            raisons.append("deja_inscrit")
        if raisons:
            return {"ok": False, "raisons": raisons, "homonymes": homonymes}
        retabli = services.retablir_tournoi(conn, id_tournoi) if t["annule"] else None
        res = services._inserer_inscription(
            conn, id_tournoi, pseudo, membres if t["par_equipes"] else None)
        conn.execute("UPDATE inscriptions SET jeton_envoi = ? WHERE id_inscription = ?",
                     (jeton or None, res["id_inscription"]))
    return {"ok": True, "id_inscription": res["id_inscription"], "deja": False,
            "retabli": retabli}


# ===========================================================================
# Corriger, vider les membres
# ===========================================================================
def corriger(conn: sqlite3.Connection, id_tournoi: int, id_inscription: int, pseudo: str,
             membres: list | None = None, *, homonymes_vus: int = 0) -> dict:
    """
    Corrige le nom (et les membres, si `membres` n'est pas None) sans retirer ni réinscrire :
    code de désinscription, rencontres et gagnant lié restent. Permis dans TOUT état, comme
    retirer : corriger, c'est aussi effacer un vrai nom tapé par erreur.

    Returns:
        `{"ok": True, "fait": "corrige"|"rien"}` ou `{"ok": False, "raisons", "homonymes"}`.
    """
    pseudo = nettoyer(pseudo)
    with transaction(conn):
        avant = lire(conn, id_tournoi, id_inscription)
        if avant is None:
            return {"ok": False, "raisons": ["inconnue"], "homonymes": 0}
        nets = avant["membres_liste"] if membres is None else _membres_nets(membres)
        raisons = [r for r in [_raison_nom(pseudo)] if r]
        if membres is not None and any(len(m) > NOM_MAX for m in nets):
            raisons.append("membre_long")
        homonymes = 0
        # La casse seule corrigée (« ada » en « Ada ») ne crée aucun homonyme.
        if not raisons and cle(pseudo) != cle(avant["pseudo"]):
            homonymes = _homonymes(conn, id_tournoi, pseudo)
            if homonymes > homonymes_vus:
                raisons.append("deja_inscrit")
        if raisons:
            return {"ok": False, "raisons": raisons, "homonymes": homonymes}
        fait = pseudo != avant["pseudo"] or nets != avant["membres_liste"]
        if fait:
            conn.execute(
                "UPDATE inscriptions SET pseudo = ?, membres = ? WHERE id_inscription = ?",
                (pseudo, json.dumps(nets, ensure_ascii=False) if nets else None, id_inscription))
    vider_le_journal_d_ecriture(conn)
    return {"ok": True, "fait": "corrige" if fait else "rien"}


def vider_membres(conn: sqlite3.Connection, id_tournoi: int, id_inscription: int) -> bool:
    """Efface les membres, pas l'inscription (un tournoi redevenu individuel, arbitrage 22)."""
    with transaction(conn):
        fait = conn.execute(
            "UPDATE inscriptions SET membres = NULL WHERE id_inscription = ? AND id_creneau = ? "
            "AND membres IS NOT NULL", (id_inscription, id_tournoi)).rowcount > 0
    vider_le_journal_d_ecriture(conn)
    return fait


# ===========================================================================
# Retirer
# ===========================================================================
def consequences(conn: sqlite3.Connection, t: dict, id_inscription: int) -> dict:
    """
    Ce que « Retirer » emporte, dit AVANT : `{gagnant, rencontres, jouees, score}`. Les
    rencontres ne disparaissent pas : la place se vide (`ON DELETE SET NULL`), et une
    place vide en second se lit comme un exempt, donc une victoire de l'adversaire.
    """
    n, jouees, score = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(resultat IS NOT NULL AND participant_b IS NOT NULL), 0), "
        "MAX(score_a) FROM rencontres WHERE id_creneau = ? AND (participant_a = ? OR participant_b = ?)",
        (t["id_tournoi"], id_inscription, id_inscription)).fetchone()
    rencontres = t["mode_scoring"] in ("ronde_suisse", "round_robin", "elimination")
    actuel = gagnant.lire(conn, t["id_tournoi"])
    return {"gagnant": bool(actuel) and actuel["id_inscription"] == id_inscription,
            "rencontres": n if rencontres else 0,
            "jouees": jouees if rencontres else 0,
            "score": t["mode_scoring"] == "high_score" and score is not None}
