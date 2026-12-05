"""
Logique métier du module « Tournois » (socle de la phase 1).

ISOLE toute la logique (état, inscriptions, participants) hors des routes, comme
`app/services.py` pour le prêt. Chaque fonction reçoit une connexion à la base
des tournois (`app/tournoi/db.py`) et ne s'occupe que des données.

PÉRIMÈTRE (socle) : CRUD tournois, machine à états brouillon↔inscriptions(+
terminé), inscription publique (pseudo + code de désinscription), gestion
manuelle des participants par le bénévole. Les modes de scoring (génération des
rencontres, classements) viendront ensuite et s'appuieront sur la table
`rencontres`.

DATES : on réutilise les helpers de `app/services.py` (stockage UTC ISO,
affichage/saisie en heure locale Europe/Paris) pour ne pas dupliquer la logique
de fuseau.

RGPD : aucune adresse e-mail n'est jamais stockée. Le code de désinscription est
le seul jeton conservé (et affiché à l'écran à l'inscription). Effacer une
inscription (désinscription, retrait par un bénévole, suppression du tournoi)
se fait sous `PRAGMA secure_delete = ON` : le pseudo ne survit pas dans les
pages libérées du fichier (arbitrage 19 de la série creneaux), ni dans le journal
d'écriture (lot creneaux-6b).

CRÉNEAUX (lot creneaux-2) : un tournoi est un créneau `est_tournoi = 1` de la
table `creneaux`, et ses inscriptions et rencontres pointent `id_creneau`. Les
fonctions de ce module gardent leurs signatures et la forme de ce qu'elles
renvoient (`id_tournoi`, `nom`, `etat`, `emplacement`, `nb_places`…) : la
traduction vit dans `app/tournoi/creneaux.py` (`TOURNOIS_SQL`, états, lieu).
L'identifiant d'un tournoi EST celui de son créneau (un tournoi migré garde
son ancien identifiant).
"""

from __future__ import annotations

import json
import math
import secrets
import sqlite3
from datetime import date, datetime, time, timedelta

# Repli du nom de l'association quand la route ne le transmet pas (voir la
# docstring d'`ical_tournoi`). La valeur qui fait foi est réglée en
# administration et vit dans la base de PRÊT, que ce module ne connaît pas.
from app.config import DOMAINE_UID_ICS, NOM_ASSOCIATION
from app.services import (  # helpers partagés avec le module de prêt
    FUSEAU_LOCAL,
    FUSEAU_UTC,
    maintenant,
    transaction,
)
from app.tournoi.creneaux import (
    DEROULE_GARDE,
    ETATS_TOURNOI_NON_LISTES,
    ETATS_TOURNOI_VERS_CRENEAU,
    TOURNOI_PUBLIC_SQL,
    TOURNOIS_SQL,
    filtre_type_public,
    id_uid,
    lieu_saisi,
    vider_le_journal_d_ecriture,
)
from app.tournoi.models import ETATS, ETATS_TOURNOI_CRENEAU

# Bornes de saisie.
PSEUDO_MAX = 40           # longueur maximale d'un pseudo
CODE_OCTETS = 8           # entropie du code de désinscription (token_urlsafe)

# Transitions d'état autorisées (machine à états, conception §5). Le lancement
# (passage à 'lance') se fait par `lancer_tournoi`. Un tournoi ANNONCÉ se lance et
# se termine sans passer par l'ouverture des inscriptions : le bureau inscrit sur
# papier, un bénévole reporte les inscrits ou le tournoi se joue sans LudoteX.
# Aucune transition ne touche aux inscrits.
# ANNULER et RÉTABLIR n'y figurent pas : deux gestes à part (`annuler_tournoi`,
# `retablir_tournoi`), l'un derrière une confirmation. Rien d'autre n'entre dans
# l'état annulé ni n'en sort.
TRANSITIONS = {
    "brouillon": {"annonce", "inscriptions"},
    "annonce": {"brouillon", "inscriptions", "lance", "termine"},
    "inscriptions": {"annonce", "brouillon", "lance", "termine"},
    "lance": {"termine"},
    "termine": set(),
    "annule": set(),
}

# D'où un tournoi s'annule (lot creneaux-6a). Pas d'un brouillon : le public ne le
# voit pas, rien à lui dire. Pas d'un terminé : il a eu lieu.
ANNULABLES = ("annonce", "inscriptions", "lance")

# Modes de scoring disponibles (conception §6). Implémentés un par un. Les
# libellés servent à l'affichage et aux menus.
MODES_SCORING = {
    "high_score": "High score (points cumulés)",
    "ronde_suisse": "Ronde suisse",
    "round_robin": "Round robin (championnat)",
    "elimination": "Élimination directe",
}

# Messages affichés sur la page de gestion quand un lancement est refusé.
# Clé : la raison de `lancer_tournoi`, suffixée du mode pour « pas_assez »
# (le seuil dépend du mode). La route ne transmet qu'un code de cette liste
# fermée : jamais de texte libre dans l'URL.
MESSAGES_REFUS_LANCEMENT = {
    "mode_inconnu": "Choisissez un mode de scoring dans la liste, puis pressez "
                    "Lancer.",
    "etat": "Ce tournoi ne peut pas être lancé dans son état actuel : il l'est "
            "peut-être déjà, ou il est encore en brouillon. "
            "Vérifiez son état en haut de la page.",
    "sans_participant": "Aucun participant : ajoutez-en au moins un avant de "
                        "lancer le tournoi.",
    "pas_assez:ronde_suisse": "Une ronde suisse demande au moins 2 participants : "
                              "ajoutez-en, ou choisissez un autre mode.",
    "pas_assez:elimination": "Une élimination directe demande au moins 2 "
                             "participants : ajoutez-en, ou choisissez un autre "
                             "mode.",
    "pas_assez:round_robin": "Un round robin demande au moins 3 participants : "
                             "ajoutez-en, ou choisissez un autre mode.",
    "nb_rondes": "Une ronde suisse demande un nombre de rondes d'au moins 1 : "
                 "renseignez-le, puis pressez Lancer.",
    # Vaut pour TOUTE écriture de déroulé sur un annulé, pas seulement le lancement.
    "annule": "Ce tournoi est annulé : rien n'a été enregistré. Touchez « Rétablir "
              "le tournoi » pour le reprendre.",
    # Scores, ronde ou arbre envoyés à un tournoi qui ne se joue pas ainsi.
    "autre_mode": "Ce tournoi ne se joue pas avec cet écran de résultats : rien "
                  "ne change. Utilisez les boutons de cette page.",
    "annuler_impossible": "Seul un tournoi annoncé, ouvert aux inscriptions ou en cours "
                          "s'annule. Celui-ci est en brouillon (le public ne le voit "
                          "pas) ou déjà terminé.",
}


def code_refus_lancement(raison: str | None, mode: str) -> str | None:
    """Code (clé de `MESSAGES_REFUS_LANCEMENT`) d'un refus, ou None s'il n'a pas de message."""
    code = f"pas_assez:{mode}" if raison == "pas_assez" else raison
    return code if code in MESSAGES_REFUS_LANCEMENT else None


# Points attribués par résultat en ronde suisse (barème type échecs/jeux).
POINTS_VICTOIRE = 1.0
POINTS_NUL = 0.5
POINTS_DEFAITE = 0.0
POINTS_BYE = 1.0   # un bye (exempt) vaut une victoire


# ===========================================================================
# Helpers
# ===========================================================================
def _generer_code() -> str:
    """Code de désinscription aléatoire (URL-safe, ~11 caractères)."""
    return secrets.token_urlsafe(CODE_OCTETS)


def _nettoyer_pseudo(pseudo: str) -> str:
    """Nettoie un pseudo : espaces normalisés, tronqué à PSEUDO_MAX."""
    return " ".join((pseudo or "").split())[:PSEUDO_MAX]


def _nettoyer_membres(membres) -> list[str]:
    """Nettoie une liste de pseudos membres (vide -> ignoré), tronqués."""
    if not membres:
        return []
    return [m for m in (_nettoyer_pseudo(x) for x in membres) if m]


def parse_membres(valeur: str | None) -> list[str]:
    """Décode la liste JSON des membres stockée en base (ou [] si vide/invalide)."""
    if not valeur:
        return []
    try:
        data = json.loads(valeur)
        return [str(x) for x in data] if isinstance(data, list) else []
    except (ValueError, TypeError):
        return []


def _row(r: sqlite3.Row | None) -> dict | None:
    """Convertit une ligne SQLite en dict (ou None)."""
    return dict(r) if r is not None else None


def iso_utc_vers_datetime_local(iso_utc: str | None) -> str:
    """
    Convertit un horodatage UTC ISO en valeur d'input HTML `datetime-local`
    ('AAAA-MM-JJTHH:MM' en heure locale), pour pré-remplir un formulaire d'édition.
    Renvoie '' si l'entrée est vide/invalide.
    """
    if not iso_utc:
        return ""
    try:
        dt = datetime.fromisoformat(iso_utc)
    except ValueError:
        return ""
    return dt.astimezone(FUSEAU_LOCAL).strftime("%Y-%m-%dT%H:%M")


# ===========================================================================
# CRUD tournois
# ===========================================================================
def creer_tournoi(
    conn: sqlite3.Connection,
    nom: str,
    *,
    jeu: str | None = None,
    age: str | None = None,
    date_heure: str | None = None,
    duree_min: int | None = None,
    nb_places: int | None = None,
    emplacement: str | None = None,
    inscription_en_ligne: bool = True,
    bo3: bool = False,
    par_equipes: bool = False,
    taille_equipe: int | None = None,
    restriction_nombre: int | None = None,
) -> int:
    """
    Crée un tournoi à l'état 'brouillon' et renvoie son id.

    `age` est une indication libre (ex. « 10+ », « tout public »).
    `par_equipes` : inscription par équipe (nom d'équipe + membres) ; `taille_equipe`
    fixe alors le nombre de membres attendus par équipe.
    `date_heure` est attendu en UTC ISO (la route convertit la saisie locale).
    """
    return _inserer_tournoi(
        conn, nom.strip(), jeu=(jeu or "").strip() or None,
        age=(age or "").strip() or None, date_heure=date_heure,
        duree_min=duree_min, nb_places=nb_places,
        lieu=lieu_saisi(conn, emplacement),
        inscription_en_ligne=inscription_en_ligne, bo3=bo3,
        par_equipes=par_equipes, taille_equipe=taille_equipe,
        restriction_nombre=restriction_nombre,
    )


def _inserer_tournoi(conn: sqlite3.Connection, nom: str, *, jeu, age, date_heure,
                     duree_min, nb_places, lieu: tuple[int | None, str | None],
                     inscription_en_ligne: bool, bo3: bool, par_equipes: bool,
                     taille_equipe, restriction_nombre) -> int:
    """
    Écrit un créneau-tournoi en brouillon. `lieu` est le couple
    `(id_lieu, lieu_libre)` déjà résolu (`creneaux.lieu_saisi`, ou recopié tel
    quel par la duplication). Les colonnes PORTES (`responsables`,
    `consigne_interne`, `gagnant`) ne sont jamais écrites ici.
    """
    etat, etat_tournoi = ETATS_TOURNOI_VERS_CRENEAU["brouillon"]
    cur = conn.execute(
        """
        INSERT INTO creneaux
            (intitule, jeu, age, date_heure, duree_min, joueurs_max, id_lieu,
             lieu_libre, inscription_en_ligne, etat, etat_tournoi, est_tournoi,
             format, bo3, par_equipes, taille_equipe, restriction_nombre,
             date_creation)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?)
        """,
        (nom, jeu, age, date_heure, duree_min, nb_places, lieu[0], lieu[1],
         1 if inscription_en_ligne else 0, etat, etat_tournoi,
         "equipes" if par_equipes else None, 1 if bo3 else 0,
         1 if par_equipes else 0, taille_equipe if par_equipes else None,
         restriction_nombre, maintenant()),
    )
    conn.commit()
    return int(cur.lastrowid)


def get_tournoi(conn: sqlite3.Connection, id_tournoi: int) -> dict | None:
    """Retourne le tournoi (dict) ou None s'il n'existe pas."""
    return _row(
        conn.execute(
            f"SELECT * FROM {TOURNOIS_SQL} t WHERE t.id_tournoi = ?", (id_tournoi,)
        ).fetchone()
    )


def dupliquer_tournoi(conn: sqlite3.Connection, id_tournoi: int,
                      date_heure: str | None = None) -> int | None:
    """
    Crée une COPIE d'un tournoi pour la programmer à un autre horaire.

    Recopie les caractéristiques (nom, jeu, durée, places, emplacement,
    inscription en ligne) et repart « propre » : état brouillon, AUCUN inscrit,
    mode de scoring / BO3 / nombre de rondes non définis (ils se choisissent au
    lancement de chaque créneau). Seule la date change.

    Args:
        date_heure: nouvel horaire (UTC ISO) ; None autorisé (à régler ensuite).

    Returns:
        L'id du nouveau tournoi, ou None si la source est introuvable.
    """
    t = get_tournoi(conn, id_tournoi)
    if t is None:
        return None
    # Le lieu est recopié tel quel (lieu rattaché, ou texte libre) : un lieu
    # archivé depuis reste celui de la copie, comme le texte d'avant suivait.
    lieu = conn.execute(
        "SELECT id_lieu, lieu_libre FROM creneaux WHERE id_creneau = ?", (id_tournoi,)
    ).fetchone()
    return _inserer_tournoi(
        conn, t["nom"],
        jeu=t["jeu"],
        age=t["age"],
        date_heure=date_heure,
        duree_min=t["duree_min"],
        nb_places=t["nb_places"],
        lieu=(lieu[0], lieu[1]),
        inscription_en_ligne=bool(t["inscription_en_ligne"]),
        bo3=False,
        par_equipes=bool(t["par_equipes"]),
        taille_equipe=t["taille_equipe"],
        restriction_nombre=None,
    )


def modifier_tournoi(conn: sqlite3.Connection, id_tournoi: int, **champs) -> None:
    """
    Met à jour les champs fournis d'un tournoi (édition bénévole).

    Seules les colonnes connues sont prises en compte ; les autres sont ignorées.
    """
    # Nom d'avant -> colonne du créneau. `emplacement` est traité à part : le
    # texte saisi devient un lieu rattaché ou un texte libre.
    colonnes = {
        "nom": "intitule", "jeu": "jeu", "age": "age", "date_heure": "date_heure",
        "duree_min": "duree_min", "nb_places": "joueurs_max",
        "inscription_en_ligne": "inscription_en_ligne", "bo3": "bo3",
        "par_equipes": "par_equipes", "taille_equipe": "taille_equipe",
        "restriction_nombre": "restriction_nombre",
    }
    maj = {colonnes[c]: v for c, v in champs.items() if c in colonnes}
    if "emplacement" in champs:
        maj["id_lieu"], maj["lieu_libre"] = lieu_saisi(conn, champs["emplacement"])
    if "par_equipes" in champs:
        maj["format"] = "equipes" if champs["par_equipes"] else None
    if not maj:
        return
    maj["date_modification"] = maintenant()
    assignations = ", ".join(f"{c} = ?" for c in maj)
    conn.execute(
        f"UPDATE creneaux SET {assignations} WHERE id_creneau = ? AND est_tournoi = 1",
        (*maj.values(), id_tournoi),
    )
    conn.commit()


def supprimer_tournoi(conn: sqlite3.Connection, id_tournoi: int) -> None:
    """
    Supprime un tournoi et, par cascade (FK ON DELETE CASCADE), ses inscriptions
    et rencontres. Action irréversible (la route impose une double confirmation).

    Sous `secure_delete` : les pseudos des inscriptions emportées par la
    cascade sont écrasés de zéros dans le fichier, pas seulement détachés.
    """
    conn.execute("PRAGMA secure_delete = ON")
    conn.execute(
        "DELETE FROM creneaux WHERE id_creneau = ? AND est_tournoi = 1", (id_tournoi,)
    )
    conn.commit()
    vider_le_journal_d_ecriture(conn)


def changer_etat(conn: sqlite3.Connection, id_tournoi: int, nouvel_etat: str) -> bool:
    """
    Change l'état d'un tournoi si la transition est autorisée (machine à états).

    Returns:
        True si la transition a eu lieu, False sinon (état inconnu, tournoi
        absent ou transition non permise).
    """
    if nouvel_etat not in ETATS:
        return False
    with transaction(conn):
        t = get_tournoi(conn, id_tournoi)
        if t is None or t["annule"]:
            return False
        if nouvel_etat not in TRANSITIONS.get(t["etat"], set()):
            return False
        _ecrire_etat(conn, id_tournoi, nouvel_etat)
    return True


def _ecrire_etat(conn: sqlite3.Connection, id_tournoi: int, etat_avant: str) -> None:
    """Écrit un état d'avant (`ETATS`) dans les deux colonnes du créneau. Ne committe pas."""
    etat, etat_tournoi = ETATS_TOURNOI_VERS_CRENEAU[etat_avant]
    conn.execute(
        "UPDATE creneaux SET etat = ?, jamais_public = 0, "
        f"etat_tournoi = {'etat_tournoi' if etat_tournoi is DEROULE_GARDE else '?'} "
        "WHERE id_creneau = ? AND est_tournoi = 1",
        tuple(v for v in (etat, etat_tournoi, id_tournoi) if v is not DEROULE_GARDE),
    )


# ---------------------------------------------------------------------------
# Annuler, rétablir (lot creneaux-6a, arbitrage 27)
# ---------------------------------------------------------------------------
# RÈGLE pour toute fonction qui écrit le déroulé (état, inscrits, scores, rondes,
# tours) : relire `annule` SOUS le verrou (`transaction`) et ne rien écrire s'il est
# vrai. Sans le verrou, une annulation peut se glisser entre la lecture et l'écriture.
def est_annule(conn: sqlite3.Connection, id_tournoi: int) -> bool:
    """Le tournoi est-il annulé (quel que soit son déroulé) ? Inconnu : non."""
    t = get_tournoi(conn, id_tournoi)
    return t is not None and bool(t["annule"])


def est_annulable(creneau: dict) -> bool:
    """Une ligne de `creneaux` s'annule-t-elle par le geste (même règle que lui) ?"""
    return bool(creneau["est_tournoi"]) and any(
        ETATS_TOURNOI_VERS_CRENEAU[e] == (creneau["etat"], creneau["etat_tournoi"])
        for e in ANNULABLES)


def annuler_tournoi(conn: sqlite3.Connection, id_tournoi: int) -> bool:
    """
    Annule un tournoi (`ANNULABLES`). N'écrit que sa publication : déroulé, mode de
    scoring, inscrits, scores et rondes restent, et `retablir_tournoi` les retrouve.
    """
    with transaction(conn):
        t = get_tournoi(conn, id_tournoi)
        if t is None or t["etat"] not in ANNULABLES:
            return False
        _ecrire_etat(conn, id_tournoi, "annule")
        conn.execute("UPDATE creneaux SET date_modification = ? WHERE id_creneau = ?",
                     (maintenant(), id_tournoi))
    return True


def etat_retabli(conn: sqlite3.Connection, id_tournoi: int) -> str | None:
    """
    L'état que « Rétablir » rendra, ou None si le tournoi n'est pas annulé.

    - Pas encore lancé : « Annoncé », jamais « Inscriptions ouvertes », qui
      remettrait des pseudos en public sans qu'on l'ait demandé.
    - Lancé ou terminé : l'état d'avant, même sans un seul score. Ses rencontres
      existent depuis le lancement ; le rendre à « Annoncé » permettrait de le
      lancer une seconde fois par-dessus.
    - Brouillon annulé par un import (`jamais_public`) : brouillon, le public ne
      l'a jamais vu.
    - Déroulé illisible (base retouchée à la main) : brouillon.
    """
    ligne = conn.execute("SELECT etat, etat_tournoi, jamais_public FROM creneaux "
                         "WHERE id_creneau = ? AND est_tournoi = 1", (id_tournoi,)).fetchone()
    if ligne is None or ligne["etat"] != "annule":
        return None
    if ligne["jamais_public"] or ligne["etat_tournoi"] not in ETATS_TOURNOI_CRENEAU:
        return "brouillon"
    return ligne["etat_tournoi"] if ligne["etat_tournoi"] in ("lance", "termine") else "annonce"


def retablir_tournoi(conn: sqlite3.Connection, id_tournoi: int, *,
                     en_brouillon: bool = False) -> str | None:
    """
    Défait l'annulation ; renvoie l'état rendu (`etat_retabli`), None s'il n'était
    pas annulé. `en_brouillon` : pour un tournoi jamais lancé, le rendre au
    brouillon plutôt qu'à « Annoncé » (un import a pu annuler un brouillon, que
    rétablir ne doit pas forcément publier) ; sans effet sur un tournoi lancé.
    """
    with transaction(conn):
        etat = etat_retabli(conn, id_tournoi)
        if etat is None:
            return None
        if en_brouillon and etat == "annonce":
            etat = "brouillon"
        _ecrire_etat(conn, id_tournoi, etat)
        conn.execute("UPDATE creneaux SET date_modification = ? WHERE id_creneau = ?",
                     (maintenant(), id_tournoi))
    return etat


def tournois_a_ouvrir_du_jour(conn: sqlite3.Connection, jour: date) -> list[dict]:
    """
    Les tournois qu'ouvrirait « Ouvrir tous les tournois du jour » : EN BROUILLON
    ou ANNONCÉS, jamais annulés, dont la date tombe le `jour` donné au sens du
    programme (règle de la nuit : dimanche 0 h 30 est de samedi). Lecture seule
    (série admin, lot 13 : la page de confirmation les montre avant d'ouvrir).

    Returns:
        Une liste de {id_tournoi, nom, date_heure, etat}, dans l'ordre des heures.
    """
    lignes = []
    # Jamais un annulé, même au déroulé illisible (il se présente en brouillon).
    for r in conn.execute(
        f"SELECT t.id_tournoi, t.nom, t.date_heure, t.etat FROM {TOURNOIS_SQL} t "
        "WHERE t.etat IN ('brouillon', 'annonce') AND NOT t.annule "
        "AND t.date_heure IS NOT NULL ORDER BY t.date_heure, t.id_tournoi"
    ).fetchall():
        try:
            if jour_de_programme(_local_naive(r["date_heure"])) == jour:
                lignes.append(dict(r))
        except (ValueError, TypeError):
            continue
    return lignes


def ouvrir_tournois_du_jour(conn: sqlite3.Connection, jour: date,
                            ids: list[int] | None = None) -> int:
    """
    Ouvre les inscriptions de tous les tournois EN BROUILLON ou ANNONCÉS dont la
    date tombe le `jour` donné, au sens du programme (règle de la nuit : dimanche
    0 h 30 est de samedi). Gain de temps le jour de l'événement.

    Ne touche pas aux tournois déjà ouverts/lancés/terminés ni à ceux d'un autre
    jour ou sans date. `ids` (série admin, lot 13) restreint aux tournois MONTRÉS
    sur la page de confirmation : un tournoi ajouté entre-temps n'est pas ouvert,
    un tournoi montré mais devenu inéligible non plus (relu sous le verrou).
    Renvoie le nombre de tournois ouverts.
    """
    with transaction(conn):
        a_ouvrir = [t["id_tournoi"] for t in tournois_a_ouvrir_du_jour(conn, jour)]
        if ids is not None:
            montres = set(ids)
            a_ouvrir = [tid for tid in a_ouvrir if tid in montres]
        for tid in a_ouvrir:
            _ecrire_etat(conn, tid, "inscriptions")
    return len(a_ouvrir)


def phase(etat: str) -> str:
    """
    Range un état dans une phase d'affichage : 'a_venir', 'en_cours', 'termine' ou
    'annule' (bénévoles seuls). L'annoncé est 'a_venir' ; le brouillon aussi (mais masqué au public).
    """
    if etat == "termine":
        return "termine"
    if etat == "annule":
        return "annule"
    if etat == "lance":
        return "en_cours"
    return "a_venir"


def noms_publics(tournoi: dict) -> bool:
    """
    La page publique du tournoi montre-t-elle les pseudos des inscrits ? Jamais
    en brouillon ni annoncé : la liste papier qu'un bénévole reporte ne se lit
    pas avant l'heure, et retirer l'annonce ne la découvre pas non plus. Un
    tournoi terminé sans avoir été lancé (aucun mode de scoring) ne la publie
    pas davantage, et un tournoi annulé non plus : le motif de les montrer a disparu.
    Le NOMBRE d'inscrits, lui, est toujours dit.
    """
    return tournoi["etat"] in ("inscriptions", "lance") or (
        tournoi["etat"] == "termine" and bool(tournoi["mode_scoring"]))


def lister_tournois(
    conn: sqlite3.Connection, *, inclure_brouillons: bool = False
) -> list[dict]:
    """
    Liste les tournois (récents d'abord), enrichis du nombre d'inscrits.

    Args:
        inclure_brouillons: True pour la vue bénévole (brouillons et annulés
            compris), False pour le public (ni les uns ni les autres).
    """
    lignes = conn.execute(
        f"""
        SELECT t.*, (
            SELECT COUNT(*) FROM inscriptions i WHERE i.id_creneau = t.id_tournoi
        ) AS nb_inscrits
        FROM {TOURNOIS_SQL} t
        ORDER BY COALESCE(t.date_heure, t.date_creation) DESC
        """
    ).fetchall()
    tournois = []
    for r in lignes:
        d = dict(r)
        if not inclure_brouillons and d["etat"] in ETATS_TOURNOI_NON_LISTES:
            continue
        d["phase"] = phase(d["etat"])
        d["places_restantes"] = (
            None if d["nb_places"] is None
            else max(0, d["nb_places"] - d["nb_inscrits"])
        )
        tournois.append(d)
    return tournois


def tournois_imminents(
    conn: sqlite3.Connection, fenetre_minutes: int = 60, *, inclure_annules: bool = False,
    instant: datetime | None = None,
) -> list[dict]:
    """
    Tournois publics dont le début est PROCHE : compris entre maintenant et
    maintenant + `fenetre_minutes` (1 h par défaut). Sert à la page d'accueil.

    Les brouillons sont exclus (jamais publics) ainsi que les tournois sans date
    ou déjà commencés/passés. Triés par heure de début croissante.

    `inclure_annules` : l'écran de salle montre, barré, un tournoi annulé pendant sa
    fenêtre, comme une animation annulée. `instant` : l'heure qu'il est (défaut :
    celle de la machine).
    """
    maintenant_dt = instant or datetime.now(FUSEAU_UTC)
    limite = maintenant_dt + timedelta(minutes=fenetre_minutes)
    lignes = conn.execute(
        f"""
        SELECT t.*, (
            SELECT COUNT(*) FROM inscriptions i WHERE i.id_creneau = t.id_tournoi
        ) AS nb_inscrits
        FROM {TOURNOIS_SQL} t
        WHERE ({TOURNOI_PUBLIC_SQL} OR (? AND t.etat = 'annule' AND NOT t.masque)) AND t.date_heure IS NOT NULL
        ORDER BY t.date_heure ASC
        """, (inclure_annules,)
    ).fetchall()
    imminents = []
    for r in lignes:
        d = dict(r)
        try:
            dt = datetime.fromisoformat(d["date_heure"])
        except (ValueError, TypeError):
            continue
        if maintenant_dt <= dt <= limite:
            d["phase"] = phase(d["etat"])
            d["places_restantes"] = (
                None if d["nb_places"] is None
                else max(0, d["nb_places"] - d["nb_inscrits"])
            )
            imminents.append(d)
    return imminents


def tournoi_a_annoncer(
    conn: sqlite3.Connection, delai_mini: int, delai_maxi: int
) -> tuple[dict, int] | None:
    """
    Le tournoi à annoncer sur /live (« rapportez les exemplaires », voir
    docs/conception-alerte-tournoi.md), ou None si aucun ne qualifie.

    S'appuie sur `tournois_imminents(conn, delai_maxi)` — la fenêtre la plus
    large possible — plutôt que de réécrire une requête, PUIS filtre par phase :
    `tournois_imminents` n'exclut que les brouillons et les tournois sans date,
    pas les tournois déjà lancés ou terminés (piège identifié dans la note).
    Seule la phase `a_venir` alerte (D7) : un tournoi lancé n'a plus besoin
    qu'on lui rapporte des boîtes.

    Pour chaque candidat, le délai de rapatriement propre vaut
    `max(delai_mini, min(2 * duree_min, delai_maxi))`, ou `delai_mini` si
    `duree_min` est absent ou nul (D3/D4). Reste défensif si `delai_maxi` <
    `delai_mini` (retombe sur `delai_mini` plutôt que de planter — la
    validation stricte se fait à l'enregistrement, en administration).

    Un seul tournoi annoncé à la fois : le plus proche parmi ceux dont les
    minutes restantes (arrondi supérieur, jamais négatif) sont <= son délai
    propre (D6).

    Returns:
        `(tournoi, minutes)` — le tournoi (dict) et les minutes restantes avant
        son début — ou None si aucun tournoi ne qualifie.
    """
    if delai_maxi < delai_mini:
        delai_maxi = delai_mini
    maintenant_dt = datetime.now(FUSEAU_UTC)
    meilleur: tuple[dict, int] | None = None
    for t in tournois_imminents(conn, delai_maxi):
        if phase(t["etat"]) != "a_venir":
            continue
        try:
            dt = datetime.fromisoformat(t["date_heure"])
        except (ValueError, TypeError):
            continue
        reste = dt - maintenant_dt
        minutes = max(0, -(-int(reste.total_seconds()) // 60))  # arrondi sup.
        duree = t["duree_min"] or 0
        delai = max(delai_mini, min(2 * duree, delai_maxi)) if duree else delai_mini
        if minutes > delai:
            continue
        if meilleur is None or minutes < meilleur[1]:
            meilleur = (t, minutes)
    return meilleur


# ===========================================================================
# Inscriptions / participants
# ===========================================================================
# Colonnes d'une inscription sous leurs noms d'avant (`id_tournoi`).
_COLONNES_INSCRIPTION = ("id_inscription, id_creneau AS id_tournoi, pseudo, membres, "
                         "code_desinscription, date_inscription")


def lister_inscriptions(conn: sqlite3.Connection, id_tournoi: int) -> list[dict]:
    """
    Liste les participants d'un tournoi (ordre d'inscription). Pour un tournoi par
    équipes, `membres_liste` contient les pseudos des membres (liste Python).
    """
    lignes = []
    for r in conn.execute(
        f"SELECT {_COLONNES_INSCRIPTION} FROM inscriptions "
        "WHERE id_creneau = ? ORDER BY id_inscription",
        (id_tournoi,),
    ):
        d = dict(r)
        d["membres_liste"] = parse_membres(d.get("membres"))
        lignes.append(d)
    return lignes


def compter_inscriptions(conn: sqlite3.Connection, id_tournoi: int) -> int:
    """Nombre de participants inscrits à un tournoi."""
    return conn.execute(
        "SELECT COUNT(*) FROM inscriptions WHERE id_creneau = ?", (id_tournoi,)
    ).fetchone()[0]


def places_restantes(conn: sqlite3.Connection, tournoi: dict) -> int | None:
    """Places restantes (None si pas de plafond)."""
    if tournoi["nb_places"] is None:
        return None
    return max(0, tournoi["nb_places"] - compter_inscriptions(conn, tournoi["id_tournoi"]))


def inscription_ouverte(conn: sqlite3.Connection, tournoi: dict) -> bool:
    """
    True si l'inscription publique en ligne est possible : état 'inscriptions',
    option en ligne activée et au moins une place libre.
    """
    if tournoi["etat"] != "inscriptions" or not tournoi["inscription_en_ligne"]:
        return False
    restantes = places_restantes(conn, tournoi)
    return restantes is None or restantes > 0


def _inserer_inscription(conn: sqlite3.Connection, id_tournoi: int,
                         pseudo: str, membres: list[str] | None = None) -> dict:
    """
    Insère une inscription (pseudo/nom d'équipe + code, et membres JSON si équipe)
    et renvoie {id, code, pseudo}.

    NE COMMITTE PAS : ce sont les deux fonctions publiques appelantes
    (`inscrire`, `ajouter_participant`) qui délimitent la transaction, sur le
    modèle des helpers de pochette du module de prêt. C'est ce qui permet à
    `inscrire` de compter les places et d'insérer d'un seul bloc.
    """
    code = _generer_code()
    membres_json = json.dumps(membres, ensure_ascii=False) if membres else None
    cur = conn.execute(
        """
        INSERT INTO inscriptions (id_creneau, pseudo, membres, code_desinscription, date_inscription)
        VALUES (?, ?, ?, ?, ?)
        """,
        (id_tournoi, pseudo, membres_json, code, maintenant()),
    )
    return {"id_inscription": int(cur.lastrowid), "code": code, "pseudo": pseudo}


def inscrire(conn: sqlite3.Connection, id_tournoi: int, pseudo: str,
             membres: list[str] | None = None) -> dict:
    """
    Inscription PUBLIQUE en ligne. Ne stocke jamais d'e-mail.

    Pour un tournoi PAR ÉQUIPES : `pseudo` est le nom d'équipe et `membres` la
    liste des pseudos membres ; si `taille_equipe` est fixée, on exige EXACTEMENT
    ce nombre de membres non vides.

    LE COMPTAGE DES PLACES ET L'INSERTION SONT INDIVISIBLES. Sans cela, deux
    personnes qui valident le formulaire au même instant comptent toutes les
    deux « il reste une place » et s'inscrivent toutes les deux — le tournoi
    part avec une chaise de trop. Même motif que la course d'attribution des
    numéros de pochette (voir services.transaction et
    docs/protocole-stress-test.md § 2), avec une conséquence sans commune
    mesure : ici on ne perd pas une pièce d'identité, on installe une table de
    plus. Le remède est le même, et il ne coûte rien.

    Un index UNIQUE ne peut PAS servir de filet ici, contrairement au module de
    prêt : un plafond de places est un COMPTAGE, pas une unicité — aucune
    contrainte de schéma ne l'exprime. La transaction est donc le seul garde-fou.

    Returns:
        {"ok": True, "code": …, "pseudo": …} en cas de succès ; sinon
        {"ok": False, "raison": "introuvable"|"annule"|"fermee"|"complet"|"pseudo_vide"|
        "equipe_incomplete"}.
    """
    with transaction(conn):
        t = get_tournoi(conn, id_tournoi)
        if t is None:
            return {"ok": False, "raison": "introuvable"}
        if t["annule"]:
            return {"ok": False, "raison": "annule"}
        pseudo = _nettoyer_pseudo(pseudo)
        if not pseudo:
            return {"ok": False, "raison": "pseudo_vide"}
        if t["etat"] != "inscriptions" or not t["inscription_en_ligne"]:
            return {"ok": False, "raison": "fermee"}
        restantes = places_restantes(conn, t)
        if restantes is not None and restantes <= 0:
            return {"ok": False, "raison": "complet"}

        membres_nets = None
        if t["par_equipes"]:
            membres_nets = _nettoyer_membres(membres)
            attendu = t["taille_equipe"]
            if attendu and len(membres_nets) != attendu:
                return {"ok": False, "raison": "equipe_incomplete"}

        res = _inserer_inscription(conn, id_tournoi, pseudo, membres_nets)
    return {"ok": True, **res}


def ajouter_participant(conn: sqlite3.Connection, id_tournoi: int,
                        pseudo: str, membres: list[str] | None = None) -> dict:
    """
    Ajout MANUEL d'un participant/équipe par un bénévole (jeton). Plus permissif
    que l'inscription publique : ignore l'option « en ligne », le plafond de
    places ET la taille d'équipe exacte (le bénévole décide). Refuse seulement un
    tournoi inexistant ou annulé, ou un nom vide.

    La transaction protège la lecture de `annule` (aucun plafond n'est contrôlé),
    et committe pour `_inserer_inscription`, qui ne le fait pas.

    Returns:
        {"ok": True, "code": …, "pseudo": …} ou {"ok": False, "raison": …}.
    """
    with transaction(conn):
        t = get_tournoi(conn, id_tournoi)
        if t is None:
            return {"ok": False, "raison": "introuvable"}
        if t["annule"]:
            return {"ok": False, "raison": "annule"}
        pseudo = _nettoyer_pseudo(pseudo)
        if not pseudo:
            return {"ok": False, "raison": "pseudo_vide"}
        membres_nets = _nettoyer_membres(membres) if t["par_equipes"] else None
        res = _inserer_inscription(conn, id_tournoi, pseudo, membres_nets)
    return {"ok": True, **res}


def supprimer_participant(conn: sqlite3.Connection, id_inscription: int,
                          id_tournoi: int | None = None) -> bool:
    """
    Retire un participant (suppression d'inscription) — action bénévole. Sous
    `secure_delete`, comme la désinscription. `id_tournoi` : celui de l'adresse ; une
    inscription d'un AUTRE tournoi n'est pas touchée. Faux si rien n'a été retiré.
    """
    conn.execute("PRAGMA secure_delete = ON")
    fait = conn.execute(
        "DELETE FROM inscriptions WHERE id_inscription = ? AND (? IS NULL OR id_creneau = ?)",
        (id_inscription, id_tournoi, id_tournoi),
    ).rowcount > 0
    conn.commit()
    vider_le_journal_d_ecriture(conn)
    return fait


def desinscrire(conn: sqlite3.Connection, code: str) -> dict:
    """
    Désinscription publique via le code de désinscription.

    Returns:
        {"ok": True, "pseudo": …, "id_tournoi": …} si une inscription a été
        supprimée ; {"ok": False} si le code est vide ou inconnu.
    """
    code = (code or "").strip()
    if not code:
        return {"ok": False}
    row = conn.execute(
        "SELECT id_inscription, id_creneau AS id_tournoi, pseudo FROM inscriptions "
        "WHERE code_desinscription = ?",
        (code,),
    ).fetchone()
    if row is None:
        return {"ok": False}
    # Le pseudo est écrasé de zéros dans le fichier, pas seulement détaché
    # (promesse de wiki/Rgpd.md, vérifiée sur les octets).
    conn.execute("PRAGMA secure_delete = ON")
    conn.execute(
        "DELETE FROM inscriptions WHERE id_inscription = ?", (row["id_inscription"],)
    )
    conn.commit()
    vider_le_journal_d_ecriture(conn)
    return {"ok": True, "pseudo": row["pseudo"], "id_tournoi": row["id_tournoi"]}


# ===========================================================================
# Lancement + modes de scoring
# ===========================================================================
def lancer_tournoi(conn: sqlite3.Connection, id_tournoi: int,
                   mode_scoring: str, nb_rondes: int | None = None,
                   bo3: bool = False) -> dict:
    """
    Lance un tournoi annoncé ou ouvert aux inscriptions : passe à 'lance' et fixe le mode de
    scoring (et l'option BO3), puis initialise les structures propres au mode.

    Args:
        nb_rondes: requis pour 'ronde_suisse' (>= 1) ; ignoré pour 'high_score'.
        bo3: best of 3 — la saisie se fait alors en MANCHES gagnées (vainqueur
            déduit). N'a de sens que pour les modes à base de matchs (ronde
            suisse, élimination) ; ignoré en high score. Choisi AU LANCEMENT.

    Returns:
        {"ok": True} en cas de succès ; sinon {"ok": False, "raison":
        "introuvable"|"annule"|"mode_inconnu"|"etat"|"sans_participant"|"pas_assez"|"nb_rondes"}.
    """
    with transaction(conn):
        t = get_tournoi(conn, id_tournoi)
        if t is None:
            return {"ok": False, "raison": "introuvable"}
        if t["annule"]:
            return {"ok": False, "raison": "annule"}
        if mode_scoring not in MODES_SCORING:
            return {"ok": False, "raison": "mode_inconnu"}
        if "lance" not in TRANSITIONS.get(t["etat"], set()):
            return {"ok": False, "raison": "etat"}
        nb_inscrits = compter_inscriptions(conn, id_tournoi)
        if nb_inscrits == 0:
            return {"ok": False, "raison": "sans_participant"}

        if mode_scoring == "ronde_suisse":
            if nb_inscrits < 2:
                return {"ok": False, "raison": "pas_assez"}
            if not nb_rondes or nb_rondes < 1:
                return {"ok": False, "raison": "nb_rondes"}
        elif mode_scoring == "elimination":
            if nb_inscrits < 2:
                return {"ok": False, "raison": "pas_assez"}
        elif mode_scoring == "round_robin":
            if nb_inscrits < 3:
                return {"ok": False, "raison": "pas_assez"}

        # nb_rondes stocke : pour le suisse, le nombre choisi ; pour l'élimination,
        # le nombre de tours de l'arbre ; pour le round robin, le nombre de rondes du
        # championnat (n-1 si effectif pair, n si impair — méthode des cercles).
        if mode_scoring == "ronde_suisse":
            nb_rondes_stocke = nb_rondes
        elif mode_scoring == "elimination":
            nb_rondes_stocke = _nb_tours_elimination(nb_inscrits)
        elif mode_scoring == "round_robin":
            nb_rondes_stocke = nb_inscrits - 1 if nb_inscrits % 2 == 0 else nb_inscrits
        else:
            nb_rondes_stocke = None

        # Le BO3 n'a de sens que pour les modes à base de matchs.
        bo3_stocke = 1 if (bo3 and mode_scoring in
                           ("ronde_suisse", "round_robin", "elimination")) else 0

        _ecrire_etat(conn, id_tournoi, "lance")
        conn.execute(
            "UPDATE creneaux SET mode_scoring = ?, nb_rondes = ?, bo3 = ? "
            "WHERE id_creneau = ? AND est_tournoi = 1",
            (mode_scoring, nb_rondes_stocke, bo3_stocke, id_tournoi),
        )
        if mode_scoring == "high_score":
            _init_high_score(conn, id_tournoi)
        elif mode_scoring == "ronde_suisse":
            _generer_ronde_suisse(conn, id_tournoi, 1)
        elif mode_scoring == "round_robin":
            _generer_round_robin(conn, id_tournoi)
        elif mode_scoring == "elimination":
            _generer_premier_tour_elimination(conn, id_tournoi)
        return {"ok": True}


# --- High score ------------------------------------------------------------
# Représentation : UNE ligne `rencontres` par participant (participant_a = le
# joueur, participant_b NULL, score_a = ses points, ronde NULL). Simple, et
# réutilise la table déjà prévue. Le classement = tri par score_a décroissant.
def _init_high_score(conn: sqlite3.Connection, id_tournoi: int) -> None:
    """Crée une ligne de score (score_a NULL) pour chaque participant sans ligne."""
    manquants = conn.execute(
        """
        SELECT i.id_inscription
        FROM inscriptions i
        WHERE i.id_creneau = ?
          AND NOT EXISTS (
            SELECT 1 FROM rencontres r
            WHERE r.id_creneau = i.id_creneau AND r.participant_a = i.id_inscription
          )
        """,
        (id_tournoi,),
    ).fetchall()
    conn.executemany(
        "INSERT INTO rencontres (id_creneau, participant_a) VALUES (?, ?)",
        [(id_tournoi, r["id_inscription"]) for r in manquants],
    )


def lignes_high_score(conn: sqlite3.Connection, id_tournoi: int) -> list[dict]:
    """
    Lignes de saisie des scores (un par participant), triées par pseudo.

    Chaque dict : {id_inscription, pseudo, score} (score = None si pas encore saisi).
    """
    # On s'assure d'abord qu'aucun participant ajouté après le lancement n'est
    # oublié (création paresseuse de sa ligne).
    with transaction(conn):
        if not est_annule(conn, id_tournoi):
            _init_high_score(conn, id_tournoi)
    return [
        {"id_inscription": r["id_inscription"], "pseudo": r["pseudo"],
         "score": r["score_a"]}
        for r in conn.execute(
            """
            SELECT i.id_inscription, i.pseudo, r.score_a
            FROM inscriptions i
            LEFT JOIN rencontres r
              ON r.id_creneau = i.id_creneau AND r.participant_a = i.id_inscription
            WHERE i.id_creneau = ?
            ORDER BY i.pseudo COLLATE NOCASE
            """,
            (id_tournoi,),
        )
    ]


def enregistrer_scores_high_score(conn: sqlite3.Connection, id_tournoi: int,
                                  scores: dict[int, int | None]) -> bool:
    """
    Enregistre les scores saisis. `scores` mappe id_inscription -> points (ou
    None pour effacer). Crée la ligne si besoin avant la mise à jour. False, sans
    rien écrire, si le tournoi est annulé.
    """
    with transaction(conn):
        if est_annule(conn, id_tournoi):
            return False
        _init_high_score(conn, id_tournoi)
        for id_inscription, points in scores.items():
            conn.execute(
                "UPDATE rencontres SET score_a = ? "
                "WHERE id_creneau = ? AND participant_a = ?",
                (points, id_tournoi, id_inscription),
            )
    return True


def classement_high_score(conn: sqlite3.Connection, id_tournoi: int) -> list[dict]:
    """
    Classement par points décroissants. Les participants sans score saisi sont
    placés en fin de liste, sans rang.

    Chaque dict : {rang, pseudo, score}. Rang en « ranking sportif » : les ex
    æquo partagent le même rang, le suivant saute d'autant (1, 2, 2, 4…). Rang
    None pour les participants sans score.
    """
    lignes = conn.execute(
        """
        SELECT i.pseudo, r.score_a
        FROM inscriptions i
        LEFT JOIN rencontres r
          ON r.id_creneau = i.id_creneau AND r.participant_a = i.id_inscription
        WHERE i.id_creneau = ?
        ORDER BY (r.score_a IS NULL), r.score_a DESC, i.pseudo COLLATE NOCASE
        """,
        (id_tournoi,),
    ).fetchall()

    classement, position, precedent = [], 0, object()
    for r in lignes:
        score = r["score_a"]
        if score is None:
            classement.append({"rang": None, "pseudo": r["pseudo"], "score": None})
            continue
        position += 1
        rang = position if score != precedent else classement[-1]["rang"]
        precedent = score
        classement.append({"rang": rang, "pseudo": r["pseudo"], "score": score})
    return classement


# --- Ronde suisse ----------------------------------------------------------
# Représentation : une ligne `rencontres` par match, avec `ronde` = n° de ronde,
# `participant_a`/`participant_b` (B NULL = bye), `resultat` ∈ {'a','b','nul'}.
# Le classement agrège les points (victoire/nul/bye) sur toutes les rondes.
RESULTATS = {"a", "b", "nul"}

# Ce qui s'affiche à la place d'un joueur retiré d'une rencontre.
PLACE_VIDE = "(retiré)"


def format_points(points: float) -> str:
    """Affiche un total de points sans .0 superflu : 3.0 -> « 3 », 2.5 -> « 2,5 »."""
    if points == int(points):
        return str(int(points))
    return f"{points:.1f}".replace(".", ",")


def _participants(conn: sqlite3.Connection, id_tournoi: int) -> dict[int, str]:
    """{id_inscription: pseudo} des participants du tournoi."""
    return {
        r["id_inscription"]: r["pseudo"]
        for r in conn.execute(
            "SELECT id_inscription, pseudo FROM inscriptions WHERE id_creneau = ? "
            "ORDER BY id_inscription",
            (id_tournoi,),
        )
    }


def issue(participant_a: int | None, participant_b: int | None,
          resultat: str | None) -> str | None:
    """
    Qui l'emporte ('a', 'b', 'nul'), ou None. SEUL DOMICILE de la lecture d'une place vide.

    Une place se vide quand son joueur est retiré ou se désinscrit (`ON DELETE SET NULL`).
    Un résultat saisi reste, quel que soit celui qui part. Pas encore joué, l'autre gagne
    par forfait, pour que la ronde ne se bloque pas. Un vrai exempt porte `resultat = 'a'`
    dès sa création : il n'est pas un cas à part.
    """
    if resultat is not None:
        return resultat
    if (participant_a is None) != (participant_b is None):
        return "a" if participant_b is None else "b"
    return None


def points_suisse(conn: sqlite3.Connection, id_tournoi: int) -> dict[int, float]:
    """Points cumulés par participant (victoire 1, nul 0,5, bye 1)."""
    pts: dict[int, float] = {pid: 0.0 for pid in _participants(conn, id_tournoi)}
    for r in conn.execute(
        "SELECT participant_a, participant_b, resultat FROM rencontres WHERE id_creneau = ?",
        (id_tournoi,),
    ):
        a, b, res = r["participant_a"], r["participant_b"], r["resultat"]
        res = issue(a, b, res)
        if res == "a":                     # place B vide : exempt ou forfait
            if a in pts: pts[a] += POINTS_BYE if b is None else POINTS_VICTOIRE
        elif res == "b":
            if b in pts: pts[b] += POINTS_VICTOIRE
        elif res == "nul":
            if a in pts: pts[a] += POINTS_NUL
            if b in pts: pts[b] += POINTS_NUL
    return pts


def _adversaires_passes(conn: sqlite3.Connection, id_tournoi: int) -> dict[int, set]:
    """{id_inscription: {adversaires déjà rencontrés}} (byes exclus)."""
    adv: dict[int, set] = {pid: set() for pid in _participants(conn, id_tournoi)}
    for r in conn.execute(
        "SELECT participant_a, participant_b FROM rencontres "
        "WHERE id_creneau = ? AND participant_b IS NOT NULL",
        (id_tournoi,),
    ):
        a, b = r["participant_a"], r["participant_b"]
        if a in adv and b is not None:
            adv[a].add(b)
        if b in adv and a is not None:
            adv[b].add(a)
    return adv


def _ont_eu_un_bye(conn: sqlite3.Connection, id_tournoi: int) -> set:
    """
    Ensemble des participants ayant déjà bénéficié d'un bye, ou d'un forfait. Une victoire
    de A dont l'adversaire est parti ENSUITE ne se distingue pas d'un bye (même ligne) :
    elle compte ici pour un bye, ce qui ne retire aucun point.
    """
    return {
        pid for r in conn.execute(
            "SELECT participant_a, participant_b FROM rencontres WHERE id_creneau = ? "
            "AND ((participant_b IS NULL AND (resultat IS NULL OR resultat = 'a')) "
            "  OR (participant_a IS NULL AND resultat IS NULL))",
            (id_tournoi,),
        )
        for pid in (r["participant_a"], r["participant_b"]) if pid is not None
    }


def ronde_courante(conn: sqlite3.Connection, id_tournoi: int) -> int:
    """Numéro de la dernière ronde générée (0 si aucune)."""
    row = conn.execute(
        "SELECT MAX(ronde) FROM rencontres WHERE id_creneau = ?", (id_tournoi,)
    ).fetchone()
    return row[0] or 0


def ronde_complete(conn: sqlite3.Connection, id_tournoi: int, ronde: int) -> bool:
    """True si chaque rencontre de la ronde a un résultat ; une place vide n'en attend pas."""
    n = conn.execute(
        "SELECT COUNT(*) FROM rencontres "
        "WHERE id_creneau = ? AND ronde = ? AND participant_a IS NOT NULL "
        "AND participant_b IS NOT NULL AND resultat IS NULL",
        (id_tournoi, ronde),
    ).fetchone()[0]
    return n == 0


def _apparier(ordre: list[int], adversaires: dict[int, set]) -> list[tuple[int, int]]:
    """
    Apparie une liste ORDONNÉE (par classement) en évitant les revanches.

    Algorithme glouton : pour chaque joueur encore libre, on cherche le suivant
    libre qu'il n'a pas déjà affronté ; à défaut (tous déjà joués), on accepte
    une revanche avec le suivant libre (repli). Suppose un effectif pair.
    """
    paires, utilises = [], set()
    for i, p in enumerate(ordre):
        if p in utilises:
            continue
        partenaire = None
        for q in ordre[i + 1:]:
            if q not in utilises and q not in adversaires.get(p, set()):
                partenaire = q
                break
        if partenaire is None:  # repli : revanche autorisée faute de mieux
            for q in ordre[i + 1:]:
                if q not in utilises:
                    partenaire = q
                    break
        if partenaire is not None:
            utilises.add(p)
            utilises.add(partenaire)
            paires.append((p, partenaire))
    return paires


def _generer_ronde_suisse(conn: sqlite3.Connection, id_tournoi: int, ronde: int) -> int:
    """
    Génère les rencontres d'une ronde : tri par points décroissants, bye au
    joueur le moins bien classé n'en ayant pas encore eu, puis appariement.
    Renvoie le nombre de rencontres créées (byes inclus).
    """
    participants = _participants(conn, id_tournoi)
    pts = points_suisse(conn, id_tournoi)
    # Ordre : points décroissants, puis id croissant (déterministe ; en ronde 1
    # tous les points valent 0 -> ordre d'inscription).
    ordre = sorted(participants, key=lambda pid: (-pts.get(pid, 0.0), pid))

    bye_player = None
    if len(ordre) % 2 == 1:
        deja_bye = _ont_eu_un_bye(conn, id_tournoi)
        # Le moins bien classé sans bye antérieur (sinon, le tout dernier).
        for pid in reversed(ordre):
            if pid not in deja_bye:
                bye_player = pid
                break
        if bye_player is None:
            bye_player = ordre[-1]
        ordre = [pid for pid in ordre if pid != bye_player]

    paires = _apparier(ordre, _adversaires_passes(conn, id_tournoi))

    cree = 0
    for a, b in paires:
        conn.execute(
            "INSERT INTO rencontres (id_creneau, ronde, participant_a, participant_b) "
            "VALUES (?, ?, ?, ?)",
            (id_tournoi, ronde, a, b),
        )
        cree += 1
    if bye_player is not None:
        # Bye = victoire automatique : resultat 'a', participant_b NULL.
        conn.execute(
            "INSERT INTO rencontres (id_creneau, ronde, participant_a, participant_b, resultat) "
            "VALUES (?, ?, ?, NULL, 'a')",
            (id_tournoi, ronde, bye_player),
        )
        cree += 1
    return cree


def rencontres_de_ronde(conn: sqlite3.Connection, id_tournoi: int,
                        ronde: int) -> list[dict]:
    """
    Rencontres d'une ronde, pseudos résolus. `bye` : un exempt. `place_vide` : un joueur a
    été retiré ; plus rien à saisir, `_tournoi_place_vide.html` en dit l'issue.
    """
    noms = _participants(conn, id_tournoi)
    lignes = []
    for r in conn.execute(
        "SELECT * FROM rencontres WHERE id_creneau = ? AND ronde = ? "
        "ORDER BY id_rencontre",
        (id_tournoi, ronde),
    ):
        a, b = r["participant_a"], r["participant_b"]
        # En BO3, des manches saisies prouvent un match joué : pas un exempt.
        bye = (b is None and a is not None and r["resultat"] == "a"
               and r["score_a"] is None)
        vide = not bye and (a is None or b is None)
        qui_reste = "a" if a is not None else "b"
        lignes.append({
            "id_rencontre": r["id_rencontre"],
            "participant_a": r["participant_a"],
            "participant_b": r["participant_b"],
            "pseudo_a": noms.get(a, "?") if a else PLACE_VIDE,
            "pseudo_b": noms.get(b) if b else (None if bye else PLACE_VIDE),
            "resultat": r["resultat"],
            "score_a": r["score_a"],
            "score_b": r["score_b"],
            "bye": bye,
            "place_vide": vide,
            "reste": noms.get(a or b) if vide else None,
            "forfait": vide and r["resultat"] is None,
            "resultat_saisi": r["resultat"],     # `resultat` peut être une saisie refusée
            "reste_gagne": vide and issue(a, b, r["resultat"]) == qui_reste,
        })
    return lignes


def _resultat_depuis_manches(a: int | None, b: int | None,
                             autoriser_nul: bool) -> str | None:
    """
    Déduit le résultat ('a'/'b'/'nul'/None) d'un nombre de manches gagnées.

    Égalité : 'nul' si autorisé (ronde suisse), sinon None — pas de vainqueur
    désigné (élimination : la rencontre reste « à jouer »).
    """
    if a is None or b is None:
        return None
    if a > b:
        return "a"
    if b > a:
        return "b"
    return "nul" if autoriser_nul else None


def enregistrer_manches(conn: sqlite3.Connection, id_tournoi: int, ronde: int,
                        manches: dict[int, tuple[int | None, int | None]],
                        autoriser_nul: bool) -> bool:
    """
    Enregistre les manches gagnées (mode BO3) d'une ronde/tour et en déduit le
    résultat. `manches` mappe id_rencontre -> (manches_a, manches_b). Les byes ne
    sont pas modifiables. False, sans rien écrire, si le tournoi est annulé.
    """
    with transaction(conn):
        if est_annule(conn, id_tournoi):
            return False
        for id_rencontre, (a, b) in manches.items():
            resultat = _resultat_depuis_manches(a, b, autoriser_nul)
            conn.execute(
                "UPDATE rencontres SET score_a = ?, score_b = ?, resultat = ? "
                "WHERE id_rencontre = ? AND id_creneau = ? AND ronde = ? "
                "AND participant_a IS NOT NULL AND participant_b IS NOT NULL",
                (a, b, resultat, id_rencontre, id_tournoi, ronde),
            )
    return True


def toutes_les_rondes(conn: sqlite3.Connection, id_tournoi: int) -> list[dict]:
    """Liste [{ronde, rencontres, complete}] pour toutes les rondes générées."""
    return [
        {"ronde": n,
         "rencontres": rencontres_de_ronde(conn, id_tournoi, n),
         "complete": ronde_complete(conn, id_tournoi, n)}
        for n in range(1, ronde_courante(conn, id_tournoi) + 1)
    ]


def enregistrer_resultats_suisse(conn: sqlite3.Connection, id_tournoi: int,
                                 ronde: int, resultats: dict[int, str | None]) -> bool:
    """
    Enregistre les résultats d'une ronde. `resultats` mappe id_rencontre ->
    'a'/'b'/'nul' (ou None pour effacer). Les byes ne sont pas modifiables. False,
    sans rien écrire, si le tournoi est annulé.
    """
    with transaction(conn):
        if est_annule(conn, id_tournoi):
            return False
        for id_rencontre, res in resultats.items():
            valeur = res if res in RESULTATS else None
            conn.execute(
                "UPDATE rencontres SET resultat = ? "
                "WHERE id_rencontre = ? AND id_creneau = ? AND ronde = ? "
                "AND participant_a IS NOT NULL AND participant_b IS NOT NULL",
                (valeur, id_rencontre, id_tournoi, ronde),
            )
    return True


def generer_ronde_suivante(conn: sqlite3.Connection, id_tournoi: int) -> dict:
    """
    Génère la ronde suivante si la ronde courante est complète et que le nombre
    de rondes prévu n'est pas atteint.

    Returns:
        {"ok": True, "ronde": n} ; sinon {"ok": False, "raison":
        "annule"|"mode"|"incomplete"|"terminee"}.
    """
    with transaction(conn):
        t = get_tournoi(conn, id_tournoi)
        if t is not None and t["annule"]:
            return {"ok": False, "raison": "annule"}
        if t is None or t["mode_scoring"] != "ronde_suisse":
            return {"ok": False, "raison": "mode"}
        courante = ronde_courante(conn, id_tournoi)
        if courante and not ronde_complete(conn, id_tournoi, courante):
            return {"ok": False, "raison": "incomplete"}
        if t["nb_rondes"] and courante >= t["nb_rondes"]:
            return {"ok": False, "raison": "terminee"}
        suivante = courante + 1
        _generer_ronde_suisse(conn, id_tournoi, suivante)
        return {"ok": True, "ronde": suivante}


def classement_suisse(conn: sqlite3.Connection, id_tournoi: int) -> list[dict]:
    """
    Classement par points décroissants (ranking sportif pour les ex æquo).

    Chaque dict : {rang, pseudo, points, points_txt}.
    """
    noms = _participants(conn, id_tournoi)
    pts = points_suisse(conn, id_tournoi)
    ordonne = sorted(noms, key=lambda pid: (-pts.get(pid, 0.0),
                                            noms[pid].lower()))
    classement, position, precedent = [], 0, None
    for pid in ordonne:
        p = pts.get(pid, 0.0)
        position += 1
        rang = position if p != precedent else classement[-1]["rang"]
        precedent = p
        classement.append({
            "rang": rang, "pseudo": noms[pid],
            "points": p, "points_txt": format_points(p),
        })
    return classement


# --- Round robin (championnat toutes rondes) -------------------------------
# Chaque participant affronte tous les autres exactement une fois. Toutes les
# rondes sont générées d'emblée au lancement par la MÉTHODE DES CERCLES : un
# joueur reste fixe, les autres tournent d'un cran à chaque ronde. Si l'effectif
# est impair, un joueur « fantôme » (None) tourne aussi et distribue les repos
# (byes) de façon parfaitement équilibrée (un par joueur). Barème et classement
# identiques à la ronde suisse (victoire 1, nul 0,5, défaite 0).
def _generer_round_robin(conn: sqlite3.Connection, id_tournoi: int) -> int:
    """Génère toutes les rencontres du championnat. Renvoie le nombre de rondes."""
    joueurs = list(_participants(conn, id_tournoi))          # ids, ordre d'inscription
    if len(joueurs) % 2 == 1:
        joueurs.append(None)                                 # fantôme -> repos (bye)
    m = len(joueurs)
    nb_rondes = m - 1
    arr = joueurs[:]
    for ronde in range(1, nb_rondes + 1):
        for i in range(m // 2):
            a, b = arr[i], arr[m - 1 - i]
            if a is None or b is None:                       # repos : victoire auto
                reel = a if a is not None else b
                conn.execute(
                    "INSERT INTO rencontres (id_creneau, ronde, participant_a, participant_b, resultat) "
                    "VALUES (?, ?, ?, NULL, 'a')",
                    (id_tournoi, ronde, reel),
                )
            else:
                conn.execute(
                    "INSERT INTO rencontres (id_creneau, ronde, participant_a, participant_b) "
                    "VALUES (?, ?, ?, ?)",
                    (id_tournoi, ronde, a, b),
                )
        # Rotation : le premier reste fixe, les autres tournent d'un cran.
        arr = [arr[0], arr[-1]] + arr[1:-1]
    return nb_rondes


def classement_round_robin(conn: sqlite3.Connection, id_tournoi: int) -> list[dict]:
    """Classement du round robin — barème et ranking sportif identiques au suisse."""
    return classement_suisse(conn, id_tournoi)


def table_confrontations(conn: sqlite3.Connection, id_tournoi: int) -> dict:
    """
    Tableau croisé « qui a joué qui » (round robin). Joueurs ordonnés par
    classement. Chaque cellule donne le résultat du joueur de la LIGNE face à
    celui de la COLONNE : « V » / « N » / « D », ou le score « 2–1 » en BO3, ou
    « · » si pas encore joué. La diagonale est neutre.

    Returns:
        {"entetes": [pseudos...], "lignes": [{"pseudo": .., "cellules": [
            {"self": bool, "txt": str, "classe": str}, ...]}, ...]}.
    """
    noms = _participants(conn, id_tournoi)
    pts = points_suisse(conn, id_tournoi)
    ordre = sorted(noms, key=lambda pid: (-pts.get(pid, 0.0), noms[pid].lower()))

    # Résultats deux à deux (du point de vue de chaque joueur).
    res: dict[tuple[int, int], dict] = {}
    for r in conn.execute(
        "SELECT participant_a, participant_b, resultat, score_a, score_b "
        "FROM rencontres WHERE id_creneau = ? AND participant_b IS NOT NULL",
        (id_tournoi,),
    ):
        a, b, resu, sa, sb = (r["participant_a"], r["participant_b"],
                              r["resultat"], r["score_a"], r["score_b"])
        if a is None or b is None:
            continue
        if sa is not None and sb is not None:                # BO3 : score en manches
            res[(a, b)] = {"txt": f"{sa}–{sb}", "classe": _classe_res(resu, "a")}
            res[(b, a)] = {"txt": f"{sb}–{sa}", "classe": _classe_res(resu, "b")}
        elif resu == "a":
            res[(a, b)] = {"txt": "V", "classe": "rr-v"}
            res[(b, a)] = {"txt": "D", "classe": "rr-d"}
        elif resu == "b":
            res[(a, b)] = {"txt": "D", "classe": "rr-d"}
            res[(b, a)] = {"txt": "V", "classe": "rr-v"}
        elif resu == "nul":
            res[(a, b)] = res[(b, a)] = {"txt": "N", "classe": "rr-n"}

    lignes = []
    for i in ordre:
        cellules = []
        for j in ordre:
            if i == j:
                cellules.append({"self": True, "txt": "", "classe": "rr-self"})
            else:
                c = res.get((i, j))
                cellules.append({"self": False,
                                 "txt": c["txt"] if c else "·",
                                 "classe": c["classe"] if c else "rr-vide"})
        lignes.append({"pseudo": noms[i], "cellules": cellules})
    return {"entetes": [noms[j] for j in ordre], "lignes": lignes}


def _classe_res(resultat: str | None, cote: str) -> str:
    """Classe CSS d'une cellule BO3 selon le vainqueur, du point de vue de `cote`."""
    if resultat == "nul":
        return "rr-n"
    if resultat == cote:
        return "rr-v"
    if resultat in ("a", "b"):
        return "rr-d"
    return "rr-vide"


# --- Élimination directe ---------------------------------------------------
# Arbre à élimination simple. Représentation dans `rencontres` : `ronde` = n° de
# tour (1 = premier tour … T = finale), `participant_a`/`participant_b` les deux
# joueurs (B NULL = bye, resultat 'a' automatique). Le vainqueur de chaque
# rencontre (resultat 'a'/'b') accède au tour suivant.
def _puissance_de_deux_sup(n: int) -> int:
    """Plus petite puissance de 2 >= n (n >= 1)."""
    b = 1
    while b < n:
        b *= 2
    return b


def _nb_tours_elimination(nb_inscrits: int) -> int:
    """Nombre de tours de l'arbre (ex. 5–8 joueurs -> 3 tours)."""
    tours, taille = 0, _puissance_de_deux_sup(max(nb_inscrits, 1))
    while taille > 1:
        taille //= 2
        tours += 1
    return tours


def _ordre_places(taille: int) -> list[int]:
    """
    Ordre des têtes de série (« seeds ») dans un arbre de `taille` (puissance de
    2). Renvoie la liste des numéros de seed dans l'ordre des positions, de sorte
    que les seeds opposés (1 contre le dernier, etc.) soient bien répartis et ne
    se rencontrent que le plus tard possible.
    """
    places = [1, 2]
    while len(places) < taille:
        n = len(places) * 2 + 1
        nouveau = []
        for p in places:
            nouveau.append(p)
            nouveau.append(n - p)
        places = nouveau
    return places


def _generer_premier_tour_elimination(conn: sqlite3.Connection, id_tournoi: int) -> None:
    """
    Crée les rencontres du premier tour à partir des participants (têtes de série
    = ordre d'inscription). Les byes (si l'effectif n'est pas une puissance de 2)
    vont aux mieux classés et sont répartis dans l'arbre.
    """
    joueurs = list(_participants(conn, id_tournoi))  # ids, ordre d'inscription
    n = len(joueurs)
    taille = _puissance_de_deux_sup(n)
    ordre = _ordre_places(taille)

    def joueur(seed: int):
        return joueurs[seed - 1] if seed <= n else None

    for i in range(0, taille, 2):
        a, b = joueur(ordre[i]), joueur(ordre[i + 1])
        present = a if a is not None else b
        autre = b if a is not None else a
        if present is not None and autre is not None:
            conn.execute(
                "INSERT INTO rencontres (id_creneau, ronde, participant_a, participant_b) "
                "VALUES (?, 1, ?, ?)",
                (id_tournoi, present, autre),
            )
        elif present is not None:           # bye : victoire automatique
            conn.execute(
                "INSERT INTO rencontres (id_creneau, ronde, participant_a, participant_b, resultat) "
                "VALUES (?, 1, ?, NULL, 'a')",
                (id_tournoi, present),
            )


def _gagnants_du_tour(conn: sqlite3.Connection, id_tournoi: int, tour: int) -> list[int]:
    """Vainqueurs d'un tour, dans l'ordre des rencontres (None : non joué, ou retiré)."""
    gagnants = []
    for r in conn.execute(
        "SELECT participant_a, participant_b, resultat FROM rencontres "
        "WHERE id_creneau = ? AND ronde = ? ORDER BY id_rencontre",
        (id_tournoi, tour),
    ):
        gagne = issue(r["participant_a"], r["participant_b"], r["resultat"])
        gagnants.append(r[f"participant_{gagne}"] if gagne in ("a", "b") else None)
    return gagnants


def generer_tour_suivant(conn: sqlite3.Connection, id_tournoi: int) -> dict:
    """
    Génère le tour suivant de l'arbre en appariant les vainqueurs du tour courant.

    Returns:
        {"ok": True, "ronde": n} ; sinon {"ok": False, "raison":
        "annule"|"mode"|"incomplete"|"terminee"}.
    """
    with transaction(conn):
        t = get_tournoi(conn, id_tournoi)
        if t is not None and t["annule"]:
            return {"ok": False, "raison": "annule"}
        if t is None or t["mode_scoring"] != "elimination":
            return {"ok": False, "raison": "mode"}
        courant = ronde_courante(conn, id_tournoi)
        if courant and not ronde_complete(conn, id_tournoi, courant):
            return {"ok": False, "raison": "incomplete"}
        if t["nb_rondes"] and courant >= t["nb_rondes"]:
            return {"ok": False, "raison": "terminee"}

        gagnants = _gagnants_du_tour(conn, id_tournoi, courant)
        suivant = courant + 1
        for i in range(0, len(gagnants) - 1, 2):
            a, b = gagnants[i], gagnants[i + 1]
            conn.execute(
                "INSERT INTO rencontres (id_creneau, ronde, participant_a, participant_b) "
                "VALUES (?, ?, ?, ?)",
                (id_tournoi, suivant, a, b),
            )
        return {"ok": True, "ronde": suivant}


def nom_tour(tour: int, total: int) -> str:
    """Nom lisible d'un tour selon sa distance à la finale."""
    reste = total - tour
    return {0: "Finale", 1: "Demi-finales", 2: "Quarts de finale",
            3: "Huitièmes de finale"}.get(reste, f"Tour {tour}")


def arbre(conn: sqlite3.Connection, id_tournoi: int) -> list[dict]:
    """Liste [{tour, nom, rencontres, complete}] des tours générés."""
    total = get_tournoi(conn, id_tournoi)["nb_rondes"] or 0
    return [
        {"tour": n, "nom": nom_tour(n, total),
         "rencontres": rencontres_de_ronde(conn, id_tournoi, n),
         "complete": ronde_complete(conn, id_tournoi, n)}
        for n in range(1, ronde_courante(conn, id_tournoi) + 1)
    ]


def vainqueur(conn: sqlite3.Connection, id_tournoi: int) -> str | None:
    """Pseudo du vainqueur si la finale est jouée, sinon None."""
    t = get_tournoi(conn, id_tournoi)
    if t is None or t["mode_scoring"] != "elimination" or not t["nb_rondes"]:
        return None
    total = t["nb_rondes"]
    if ronde_courante(conn, id_tournoi) < total or not ronde_complete(conn, id_tournoi, total):
        return None
    gagnants = _gagnants_du_tour(conn, id_tournoi, total)
    if len(gagnants) == 1 and gagnants[0] is not None:
        return _participants(conn, id_tournoi).get(gagnants[0])
    return None


# ===========================================================================
# Planning de l'événement (vue 2 jours, tournois en parallèle)
# ===========================================================================
# SLOT_MIN, DUREE_DEFAUT_MIN, label_jour, _local_naive, _calculer_couloirs sont
# désormais définis dans app/tournoi/grille.py (partagés avec le module
# Programme, voir docs/conception-programme.md §3/§5) et réimportés ici SANS
# changement de signature : aucun test existant n'a à être modifié, ils
# continuent d'appeler `services.label_jour`/`services.planning` comme avant.
from app.tournoi.grille import (  # noqa: E402
    DUREE_DEFAUT_MIN,
    SLOT_MIN,
    _calculer_couloirs,
    _local_naive,
    assembler_jours,
    bornes_bloc,
    heures_bloc,
    jour_de_programme,
    label_jour,
)


def planning(conn: sqlite3.Connection, jours: list[date], *, id_type: int | None = None,
             id_public: int | None = None) -> list[dict]:
    """
    Construit le planning des `jours` donnés (heure locale).

    Pour chaque jour : la liste des tournois (non-brouillon, avec date) triés par
    début, répartis en couloirs pour les chevauchements, et toutes les
    coordonnées de grille (lignes/colonnes en pas de SLOT_MIN) + les étiquettes
    d'heures. Les tournois sans durée occupent DUREE_DEFAUT_MIN.

    Un jour est un jour de PROGRAMME (règle de la nuit, `grille.jour_de_programme`).
    Filtrable par type et par public (page /programme).

    Renvoie une liste de dicts par jour (même ordre que `jours`).
    """
    filtre, params = filtre_type_public("t.id_tournoi", id_type, id_public)
    lignes = conn.execute(
        f"""
        SELECT t.*, (
            SELECT COUNT(*) FROM inscriptions i WHERE i.id_creneau = t.id_tournoi
        ) AS nb_inscrits
        FROM {TOURNOIS_SQL} t
        WHERE {TOURNOI_PUBLIC_SQL} AND t.date_heure IS NOT NULL{filtre}
        ORDER BY t.date_heure ASC
        """, params
    ).fetchall()

    par_jour: dict[date, list] = {j: [] for j in jours}
    for r in lignes:
        bornes = bornes_bloc(r["date_heure"], r["duree_min"])
        if bornes is None:
            continue
        debut, fin = bornes
        j = jour_de_programme(debut)
        if j not in par_jour:
            continue
        nb_places = r["nb_places"]
        par_jour[j].append({
            "id_tournoi": r["id_tournoi"], "nom": r["nom"], "jeu": r["jeu"],
            "emplacement": r["emplacement"], "etat": r["etat"],
            "nb_inscrits": r["nb_inscrits"], "nb_places": nb_places,
            "places_restantes": (None if nb_places is None
                                 else max(0, nb_places - r["nb_inscrits"])),
            "debut_dt": debut, "fin_dt": fin,
            "heure_txt": heures_bloc(r["date_heure"], r["duree_min"]),
        })

    return assembler_jours(par_jour, jours, cle_tri="nom")


# ===========================================================================
# Export iCalendar (.ics) — « Ajouter à mon agenda »
# ===========================================================================
def _ics_echappe(texte: str | None) -> str:
    """Échappe un texte pour un champ iCalendar (RFC 5545)."""
    return (
        (texte or "")
        .replace("\\", "\\\\").replace(";", "\\;")
        .replace(",", "\\,").replace("\n", "\\n")
    )


def _ics_horodatage(dt: datetime) -> str:
    """Formate un datetime aware en horodatage UTC iCalendar (AAAAMMJJTHHMMSSZ)."""
    return dt.astimezone(FUSEAU_UTC).strftime("%Y%m%dT%H%M%SZ")


def ical_tournoi(conn: sqlite3.Connection, id_tournoi: int,
                 nom_evenement: str | None = None,
                 nom_association: str | None = None) -> str | None:
    """
    Construit le contenu iCalendar (.ics) d'un tournoi pour « Ajouter à mon
    agenda ». Aucune donnée personnelle. Renvoie None si le tournoi est
    introuvable ou n'a pas de date (pas d'événement à planifier).

    `nom_evenement` (« Festival du Jeu 2026 ») apparaît dans la DESCRIPTION :
    dans l'agenda de quelqu'un, à deux mois de là, « Catan » seul ne dit pas de
    quel week-end il s'agit.

    Il arrive en PARAMÈTRE, renseigné par la route, et n'est pas lu ici : ce
    réglage vit dans la base de PRÊT et cette fonction n'a en main que celle des
    TOURNOIS. Lui faire ouvrir une seconde base romprait l'indépendance des
    trois bases, qui est un invariant du projet. Absent (défaut), la description
    est exactement ce qu'elle était.

    `nom_association` arrive lui aussi en paramètre, et pour la MÊME raison :
    il se règle depuis /admin/identite et vit dans la base de PRÊT. Absent, on
    retombe sur le repli de `app/config.py` — un `.ics` reste ainsi valide même
    appelé hors requête.
    """
    t = get_tournoi(conn, id_tournoi)
    if t is None or t["masque"] or not t["date_heure"]:
        return None
    try:
        debut = datetime.fromisoformat(t["date_heure"])
    except (ValueError, TypeError):
        return None
    fin = debut + timedelta(minutes=t["duree_min"] or DUREE_DEFAUT_MIN)

    description = []
    # Sans titre spécifique, l'intitulé EST le nom du jeu (déjà en SUMMARY).
    if t["jeu"] and t["jeu"] != t["nom"]:
        description.append(f"Jeu : {t['jeu']}")
    if nom_evenement:
        description.append(nom_evenement)
    asso = nom_association or NOM_ASSOCIATION
    description.append(f"Tournoi — {asso}")

    lignes = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:-//{asso}//Tournois//FR",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        # L'ancien identifiant quand il existe (`creneaux.id_uid`) : un
        # abonné d'avant la migration ne voit pas l'événement en double.
        f"UID:tournoi-{id_uid(conn, id_tournoi)}-{_ics_horodatage(debut)}@{DOMAINE_UID_ICS}",
        f"DTSTAMP:{_ics_horodatage(datetime.now(FUSEAU_UTC))}",
        f"DTSTART:{_ics_horodatage(debut)}",
        f"DTEND:{_ics_horodatage(fin)}",
        f"SUMMARY:{_ics_echappe(t['nom'])}",
        f"DESCRIPTION:{_ics_echappe(' — '.join(description))}",
    ]
    if t["emplacement"]:
        lignes.append(f"LOCATION:{_ics_echappe(t['emplacement'])}")
    lignes += ["END:VEVENT", "END:VCALENDAR"]
    # iCalendar impose des fins de ligne CRLF.
    return "\r\n".join(lignes) + "\r\n"


# ===========================================================================
# BILAN D'UNE PÉRIODE (lot bilan-7a) — des comptes, jamais un pseudo
# ===========================================================================
def _dans_periode(iso: str | None, debut: datetime | None,
                  fin: datetime | None) -> bool | None:
    """
    L'instant `iso` tombe-t-il dans [debut, fin[ ? None si l'instant est
    absent ou illisible : l'appelant le compte à part, jamais d'erreur. La
    comparaison se fait sur des instants, pas sur des chaînes : une date
    saisie avant une évolution de format reste comparée juste.
    """
    try:
        instant = datetime.fromisoformat(iso) if iso else None
    except ValueError:
        instant = None
    if instant is None:
        return None
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=FUSEAU_UTC)
    return (debut is None or instant >= debut) and (fin is None or instant < fin)


def bilan_periode(conn: sqlite3.Connection, debut: str | None = None,
                  fin: str | None = None) -> dict:
    """
    Les tournois d'une période, pour la section « Organisation » de `/stats`.

    Lu par la ROUTE des statistiques, qui transmet le résultat : le service
    des statistiques ne traverse jamais la base des tournois (invariant des
    trois bases). Un tournoi appartient à la période de son `date_heure` ; un
    tournoi sans date (ou à la date illisible) n'est dans aucune période, et
    son nombre est rendu à part pour que la page le dise.

    DONNÉES PERSONNELLES : la requête ne lit ni `pseudo` ni `membres`. Elle
    COMPTE les lignes d'`inscriptions`, rien d'autre : un compte n'est pas une
    donnée personnelle, une liste de pseudos le serait.

    Args:
        debut, fin: bornes UTC ISO facultatives (fin exclusive), celles de
            `/stats`.

    Returns:
        {"par_etat": {etat: nombre} pour chaque état (`ETATS`, zéros
         compris), "total", "sans_date", "inscrits" (inscriptions aux
         tournois individuels), "equipes" (inscriptions aux tournois par
         équipes)}.
    """
    b = datetime.fromisoformat(debut) if debut else None
    f = datetime.fromisoformat(fin) if fin else None
    resultat = {"par_etat": {e: 0 for e in ETATS}, "total": 0, "sans_date": 0,
                "inscrits": 0, "equipes": 0}
    lignes = conn.execute(
        f"""
        SELECT t.etat, t.date_heure, t.par_equipes,
               (SELECT COUNT(*) FROM inscriptions i
                WHERE i.id_creneau = t.id_tournoi) AS nb_inscriptions
        FROM {TOURNOIS_SQL} t
        """
    ).fetchall()
    for l in lignes:
        dedans = _dans_periode(l["date_heure"], b, f)
        if dedans is None:
            resultat["sans_date"] += 1
            continue
        if not dedans:
            continue
        resultat["total"] += 1
        if l["etat"] in resultat["par_etat"]:
            resultat["par_etat"][l["etat"]] += 1
        resultat["equipes" if l["par_equipes"] else "inscrits"] += l["nb_inscriptions"]
    return resultat
