"""
Préparer la sortie des boîtes d'une séance — le PONT entre les deux bases (lot
creneaux-8, arbitrage 8 de la série creneaux ; docs/conception-creneaux.md § 8.4).

Ce module n'a pas de route : il sert les routes qui montrent ou font la
préparation (`routes/scanner.py`, la gestion d'un tournoi, la page des jeux liés).
C'est lui qui lit la séance dans la base des TOURNOIS (`tournoi.sorties`) et les
boîtes dans la base de PRÊT (`services.etat_preparation`), et transmet les valeurs
de l'une à l'autre : aucun service ne traverse (invariant des trois bases).

DEUX COOKIES D'APPAREIL, RIEN EN BASE
-------------------------------------
- `COOKIE_PREPARER` : la séance en cours de préparation sur CET appareil (son
  identifiant). Patron du mode rangement : une valeur illisible, une séance
  supprimée, annulée ou devenue impréparable valent « mode inactif », jamais une
  erreur. Chaque bénévole a le sien : deux personnes préparent ensemble, le
  compteur, lu en base de prêt, reste le même pour les deux.
- `COOKIE_PAS_BESOIN` : les séances que cet appareil ne veut plus se voir
  proposer (« Pas besoin »). Liste d'identifiants séparés par des virgules,
  bornée ; tout ce qui n'est pas un entier est ignoré. « Les montrer à nouveau »
  l'efface.
"""

from __future__ import annotations

from datetime import datetime

from app import modules, services
from app.services import FUSEAU_LOCAL, FUSEAU_UTC
from app.tournoi import db as tournoi_db
from app.tournoi import sorties

COOKIE_PREPARER = "preparer_seance"
COOKIE_PAS_BESOIN = "preparer_pas_besoin"
# Une préparation tient le temps d'aller chercher les boîtes ; six heures couvrent
# une séance préparée tôt. « Pas besoin » vaut pour la journée.
DUREE_COOKIE_PREPARER = 6 * 3600
DUREE_COOKIE_PAS_BESOIN = 24 * 3600
MAX_PAS_BESOIN = 30

# Le module de visibilité qui règle chaque genre (arbitrage 14) : une séance dont
# le module est désactivé n'est ni proposée ni préparée.
_MODULE_DU_GENRE = {True: "tournois", False: "programme"}


def cookie(reponse, request, nom: str, valeur: str, duree: int) -> None:
    reponse.set_cookie(nom, valeur, max_age=duree, httponly=True, samesite="lax",
                       secure=(request.url.scheme == "https"))


def ids_pas_besoin(request) -> list[int]:
    """Les séances masquées par « Pas besoin » sur cet appareil (valeurs invalides ignorées)."""
    ids = []
    for morceau in (request.cookies.get(COOKIE_PAS_BESOIN) or "").split(","):
        morceau = morceau.strip()
        if morceau.isdigit() and int(morceau) not in ids:
            ids.append(int(morceau))
    return ids[-MAX_PAS_BESOIN:]


def valeur_pas_besoin(ids: list[int]) -> str:
    return ",".join(str(i) for i in ids[-MAX_PAS_BESOIN:])


def heure(date_heure_iso: str | None) -> str | None:
    """« 14 h 30 » en heure locale, ou None sans date lisible."""
    try:
        debut = datetime.fromisoformat(date_heure_iso)
    except (TypeError, ValueError):
        return None
    if debut.tzinfo is None:
        debut = debut.replace(tzinfo=FUSEAU_UTC)
    local = debut.astimezone(FUSEAU_LOCAL)
    return f"{local.hour} h {local.minute:02d}"


def _module_ouvert(conn_pret, s: dict) -> bool:
    return modules.lire_etat_module(conn_pret, _MODULE_DU_GENRE[s["est_tournoi"]]) != "desactive"


def _completer(conn_pret, s: dict) -> dict:
    """La séance, plus ce que la base de prêt en dit (compteur, boîtes, rangement)."""
    s = dict(s)
    s["heure"] = heure(s["date_heure"])
    s["depuis"] = sorties.debut_du_jour(s["date_heure"])
    etat = services.etat_preparation(conn_pret, s["refs"], s["motif"], s["depuis"])
    s.update(etat)
    s["nom_jeu"] = " / ".join(t["nom"] for t in etat["titres"] if t["nom"]) or s["intitule"]
    s["fini"] = etat["sorties"] >= (s["boites"] or 0)
    s["mots"] = services.SORTIES_SANS_POCHETTE[s["motif"]]
    return s


def lire(conn_pret, id_creneau) -> tuple[dict | None, str | None]:
    """
    `(séance complétée, None)` si elle se prépare, sinon `(séance ou None, code de
    refus)` — codes de `sorties.REFUS`, plus « module » (genre désactivé).
    """
    conn_t = tournoi_db.get_connection()
    try:
        s = sorties.seance(conn_t, id_creneau)
    finally:
        conn_t.close()
    if s is not None and not _module_ouvert(conn_pret, s):
        return None, "introuvable"
    code = sorties.refus(s)
    if code:
        return s, code
    return _completer(conn_pret, s), None


def active(conn_pret, request) -> tuple[dict | None, str | None]:
    """
    La préparation de CET appareil : `(séance, None)` si le cookie désigne une
    séance qui se prépare, `(None, code)` s'il en désigne une qui ne se prépare
    plus (le mode s'arrête, l'écran le dit), `(None, None)` sans cookie lisible.
    """
    brut = (request.cookies.get(COOKIE_PREPARER) or "").strip()
    if not brut.isdigit():
        return None, None
    s, code = lire(conn_pret, brut)
    return (None, code) if code else (s, None)


def propositions(conn_pret, request, instant: datetime | None = None) -> tuple[list, int]:
    """
    `(séances à proposer, nombre masquées par « Pas besoin »)` : celles de
    `sorties.a_proposer`, dont le module est ouvert et qui ne sont pas déjà
    entièrement sorties.
    """
    conn_t = tournoi_db.get_connection()
    try:
        candidates = sorties.a_proposer(conn_t, instant)
    finally:
        conn_t.close()
    masquees = set(ids_pas_besoin(request))
    montrees, nb_masquees = [], 0
    for s in candidates:
        if not _module_ouvert(conn_pret, s):
            continue
        s = _completer(conn_pret, s)
        if s["fini"]:
            continue
        if s["id_creneau"] in masquees:
            nb_masquees += 1
            continue
        montrees.append(s)
    return montrees, nb_masquees


def bloc_gestion(id_creneau: int) -> dict:
    """
    Ce que la page de gestion d'une séance montre de la préparation :
    `{"seance": séance complétée ou None, "refus": code ou None, "texte": phrase}`.
    """
    from app.db import get_connection

    conn_pret = get_connection()
    try:
        s, code = lire(conn_pret, id_creneau)
    finally:
        conn_pret.close()
    return {"seance": s if not code else None, "refus": code,
            "texte": sorties.REFUS.get(code) if code else None}
