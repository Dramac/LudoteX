"""
Les sorties de valise — du départ au retour (série soirees, lot 4 ;
conception : `docs/conception-rendez-vous.md` § 11).

UNE VALISE EST UN EMPLACEMENT
-----------------------------
Une valise est un emplacement de rangement comme un autre
(`emplacements_rangement`, « valise 2 ») : les boîtes y sont affectées par
le rangement. Aucune marque « valise » : TOUT emplacement actif peut partir
(une étagère ne part jamais d'elle-même, et une marque serait un réglage de
plus que personne ne pense à poser). Le menu propose les emplacements actifs
qui ne sont pas déjà partis.

CE NE SONT PAS DES PRÊTS
------------------------
Rien ici n'écrit dans `prets` ni `pochettes` : une boîte partie en valise
n'est pas « sortie » au sens du comptoir, l'écran de prêt l'ignore. La table
`prets` n'est LUE qu'une fois, au départ, pour dire qu'une boîte de la
valise a un prêt jamais clos (elle part quand même).

LE PARCOURS
-----------
1. `faire_partir` : la sortie a ses propres dates (départ la veille,
   plusieurs jours) et se rattache à un ou plusieurs rendez-vous. Le contenu
   est FIGÉ : les boîtes au parc rangées dans la valise à cet instant. Chaque
   rendez-vous rattaché reçoit la valise dans ses emplacements, par
   `jeux_rendez_vous.ajouter_emplacement` (réutilisée) : ses jeux sont
   disponibles à ce rendez-vous. Détacher un rendez-vous ne retire pas
   l'emplacement (le bureau le fait sur la fiche du rendez-vous s'il le veut).
2. Le contrôle du retour : `scanner_retour` (une boîte scannée = revenue,
   écriture IDEMPOTENTE, appelée par un GET au scan comme `/scanner/ranger`)
   et `enregistrer_cases` (la même chose sans caméra).
3. `terminer` : ce qui n'est pas revenu passe en « manquant ». `rouvrir` le
   défait tant qu'aucun manquant n'a été signalé au carnet.
4. Chaque manquant : `retrouver`, ou `signaler` (une entrée au carnet de
   maintenance, texte GÉNÉRÉ, jamais saisi). « Toujours manquant » n'écrit
   rien : c'est l'état d'un manquant tant qu'on n'a rien fait.

INVARIANTS
----------
- Tout vit dans la base de PRÊT ; rien n'importe `app.tournoi` ni
  `app.planning`.
- Aucune donnée personnelle, aucun texte libre : des identifiants, des
  dates, un état. Le texte d'un signalement créé ici est une phrase fixe
  (`texte_signalement`) qui ne désigne personne.
- Aucune journalisation ici : seules les routes journalisent.
- Rien ne lève brutalement : chaque geste rend un CODE, que la route
  traduit en phrase.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from app import jeux_rendez_vous, rendez_vous, services
from app.services import pluriel

# ---------------------------------------------------------------------------
# Vocabulaire (le wiki cite ces libellés mot pour mot)
# ---------------------------------------------------------------------------
TITRE = "Valises"
LIBELLE_PARTIR = "Faire partir une valise"
LIBELLE_IMPRIMER = "Imprimer la liste"
LIBELLE_CONTROLER = "Contrôler le retour"
LIBELLE_TERMINER = "Terminer le retour"
LIBELLE_ROUVRIR = "Rouvrir le contrôle"
LIBELLE_RETROUVE = "Retrouvé"
LIBELLE_SIGNALER = "Signaler"
LIBELLE_TOUJOURS = "Toujours manquant"
LIBELLE_RANGER = "La ranger dans la valise"
LIBELLE_ANNULER = "Annuler la sortie"

REVENU, MANQUANT, RETROUVE = "revenu", "manquant", "retrouve"
# L'état DIT EN MOTS (jamais seulement une couleur) ; None = pas encore revenu.
LIBELLES_ETAT = {None: "Pas encore revenu", REVENU: "Revenu", MANQUANT: "Manquant",
                 RETROUVE: "Retrouvé"}


def libelle_jour(iso: str | None) -> str:
    """'2026-03-12' → « jeudi 12 mars 2026 » ; '' pour None."""
    return rendez_vous.libelle_date(iso) if iso else ""


def jour_court(iso: str) -> str:
    """'2026-03-12' → « 12 mars 2026 » (phrases et PDF)."""
    d = date.fromisoformat(iso)
    return f"{'1er' if d.day == 1 else d.day} {rendez_vous.MOIS[d.month]} {d.year}"


# ---------------------------------------------------------------------------
# Lecture
# ---------------------------------------------------------------------------
_SELECT_SORTIE = (
    "SELECT s.id_sortie, s.id_emplacement, s.depart_le, s.retour_le, s.cree_le, "
    "e.nom AS valise, e.actif AS valise_active FROM sorties_valise s "
    "JOIN emplacements_rangement e ON e.id_emplacement = s.id_emplacement ")


def _enrichir(conn: sqlite3.Connection, ligne) -> dict:
    s = dict(ligne)
    comptes = dict.fromkeys((None, REVENU, MANQUANT, RETROUVE), 0)
    for etat, n in conn.execute(
            "SELECT etat_retour, COUNT(*) FROM sorties_valise_contenu WHERE id_sortie = ? "
            "GROUP BY etat_retour", (s["id_sortie"],)):
        comptes[etat] = n
    s["nb_jeux"] = sum(comptes.values())
    s["nb_revenus"] = comptes[REVENU]
    s["nb_manquants"] = comptes[MANQUANT]
    s["nb_retrouves"] = comptes[RETROUVE]
    s["nb_restants"] = comptes[None]
    s["en_cours"] = s["retour_le"] is None
    s["depart_txt"] = libelle_jour(s["depart_le"])
    s["retour_txt"] = libelle_jour(s["retour_le"])
    s["rendez_vous"] = [rendez_vous.lire(conn, l[0]) for l in conn.execute(
        "SELECT l.id_rendez_vous FROM sorties_valise_rendez_vous l "
        "JOIN rendez_vous v ON v.id_rendez_vous = l.id_rendez_vous "
        "WHERE l.id_sortie = ? ORDER BY v.date, v.heure_debut, v.id_rendez_vous",
        (s["id_sortie"],))]
    s["controle_commence"] = s["nb_revenus"] + s["nb_manquants"] + s["nb_retrouves"] > 0
    (s["nb_signales"],) = conn.execute(
        "SELECT COUNT(*) FROM sorties_valise_contenu WHERE id_sortie = ? "
        "AND id_signalement IS NOT NULL", (s["id_sortie"],)).fetchone()
    return s


def lire(conn: sqlite3.Connection, id_sortie: int) -> dict | None:
    ligne = conn.execute(_SELECT_SORTIE + "WHERE s.id_sortie = ?", (id_sortie,)).fetchone()
    return _enrichir(conn, ligne) if ligne else None


def lister(conn: sqlite3.Connection) -> dict:
    """{"en_cours": [...] (du plus ancien départ), "passees": [...] (du plus récent)}."""
    en_cours = [_enrichir(conn, l) for l in conn.execute(
        _SELECT_SORTIE + "WHERE s.retour_le IS NULL ORDER BY s.depart_le, s.id_sortie")]
    passees = [_enrichir(conn, l) for l in conn.execute(
        _SELECT_SORTIE + "WHERE s.retour_le IS NOT NULL "
        "ORDER BY s.depart_le DESC, s.id_sortie DESC")]
    return {"en_cours": en_cours, "passees": passees}


def sortie_en_cours(conn: sqlite3.Connection, id_emplacement: int) -> int | None:
    """L'identifiant de la sortie en cours de cette valise, ou None."""
    ligne = conn.execute("SELECT id_sortie FROM sorties_valise WHERE id_emplacement = ? "
                         "AND retour_le IS NULL", (id_emplacement,)).fetchone()
    return ligne[0] if ligne else None


def sorties_du_rendez_vous(conn: sqlite3.Connection, id_rendez_vous: int) -> list[dict]:
    """Les sorties rattachées à un rendez-vous (sa fiche les rappelle)."""
    return [lire(conn, l[0]) for l in conn.execute(
        "SELECT l.id_sortie FROM sorties_valise_rendez_vous l "
        "JOIN sorties_valise s ON s.id_sortie = l.id_sortie "
        "WHERE l.id_rendez_vous = ? ORDER BY s.depart_le, s.id_sortie", (id_rendez_vous,))]


def valises_a_partir(conn: sqlite3.Connection) -> list[dict]:
    """
    Le menu « Valise » : les emplacements ACTIFS qui ne sont pas déjà partis,
    chacun avec le nombre de boîtes au parc qu'il porte (une valise vide est
    dite au menu : « vide »).
    """
    return [dict(l) for l in conn.execute(
        "SELECT e.id_emplacement, e.nom, "
        f"(SELECT COUNT(*) FROM exemplaires x WHERE x.emplacement_local_id = e.id_emplacement "
        f" AND {services.condition_au_parc('x')}) AS nb_jeux "
        "FROM emplacements_rangement e WHERE e.actif = 1 AND NOT EXISTS ("
        " SELECT 1 FROM sorties_valise s WHERE s.id_emplacement = e.id_emplacement "
        " AND s.retour_le IS NULL) ORDER BY e.ordre, e.nom COLLATE NOCASE")]


def rendez_vous_proposes(conn: sqlite3.Connection, jour: date, *,
                         garder: tuple[int, ...] = ()) -> list[dict]:
    """
    Les rendez-vous qu'une sortie peut couvrir : NON ANNULÉS, du jour et à
    venir (trois mois, l'horizon du module) ; plus ceux que la sortie porte
    déjà (`garder`), même passés ou annulés, pour qu'une correction ne les
    perde pas en silence.
    """
    liste = [r for r in rendez_vous.lister(conn, depuis=jour,
                                            jusqu_au=rendez_vous.horizon(jour))
             if not r["annule"]]
    deja = {r["id_rendez_vous"] for r in liste}
    for ident in garder:
        if ident not in deja and (r := rendez_vous.lire(conn, ident)) is not None:
            liste.append(r)
    liste.sort(key=lambda r: (r["date"], r["heure_debut"], r["id_rendez_vous"]))
    return liste


def contenu(conn: sqlite3.Connection, id_sortie: int) -> list[dict]:
    """
    Le contenu FIGÉ, trié par nom de jeu puis code de boîte (l'ordre où on
    lit les boîtes en les sortant de la valise ; celui du PDF aussi). Une
    boîte retirée du parc depuis y reste (`retiree`) : son retour se contrôle.

    Returns:
        [{"id_exemplaire", "nom", "etat", "etat_txt", "etat_le",
          "id_signalement", "retiree", "rangee_ailleurs"}]
    """
    lignes = conn.execute(
        "SELECT c.id_exemplaire, c.etat_retour, c.etat_le, c.id_signalement, t.nom, "
        "x.retiree_le, x.emplacement_local_id, s.id_emplacement "
        "FROM sorties_valise_contenu c JOIN sorties_valise s ON s.id_sortie = c.id_sortie "
        "JOIN exemplaires x ON x.id_exemplaire = c.id_exemplaire "
        "JOIN titres t ON t.reference_titre = x.reference_titre "
        "WHERE c.id_sortie = ? ORDER BY t.nom COLLATE NOCASE, c.id_exemplaire",
        (id_sortie,)).fetchall()
    return [{"id_exemplaire": l["id_exemplaire"], "nom": l["nom"], "etat": l["etat_retour"],
             "etat_txt": LIBELLES_ETAT[l["etat_retour"]], "etat_le": l["etat_le"],
             "id_signalement": l["id_signalement"], "retiree": bool(l["retiree_le"]),
             "rangee_ailleurs": l["emplacement_local_id"] != l["id_emplacement"]}
            for l in lignes]


# ---------------------------------------------------------------------------
# Le départ
# ---------------------------------------------------------------------------
def _lire_ids(valeurs) -> list[int]:
    ids = []
    for v in valeurs or ():
        v = str(v).strip()
        if v.isdigit() and int(v) not in ids:
            ids.append(int(v))
    return ids


def _rattacher(conn: sqlite3.Connection, id_sortie: int, id_emplacement: int,
               ids_rdv: list[int]) -> list[int]:
    """
    Rattache les rendez-vous qui existent encore, et ajoute la valise à leurs
    emplacements (`jeux_rendez_vous.ajouter_emplacement`). Hors transaction :
    `ajouter_emplacement` ouvre la sienne. Rend les identifiants rattachés.
    """
    rattaches = []
    for ident in ids_rdv:
        if conn.execute("SELECT 1 FROM rendez_vous WHERE id_rendez_vous = ?",
                        (ident,)).fetchone() is None:
            continue
        with services.transaction(conn):
            conn.execute("INSERT OR IGNORE INTO sorties_valise_rendez_vous "
                         "(id_sortie, id_rendez_vous) VALUES (?, ?)", (id_sortie, ident))
        jeux_rendez_vous.ajouter_emplacement(conn, ident, id_emplacement)
        rattaches.append(ident)
    return rattaches


def faire_partir(conn: sqlite3.Connection, id_emplacement, depart_le, ids_rendez_vous=(),
                 ) -> dict:
    """
    Fait partir une valise : crée la sortie et FIGE son contenu.

    Returns:
        {"code": « partie », ou sans rien écrire : « inconnue » (valise vide
         de choix, illisible, archivée ou disparue), « date » (date
         illisible), « vide » (aucune boîte au parc dans la valise : une
         sortie vide n'aurait rien à contrôler), « deja_partie » (une sortie
         est déjà en cours, `id_sortie` la désigne) ;
         "id_sortie", "nb_jeux", "en_pret": [ids de boîtes à prêt ouvert],
         "valise": nom}
    """
    resultat = {"code": "inconnue", "id_sortie": None, "nb_jeux": 0, "en_pret": [],
                "valise": None}
    v = str(id_emplacement or "").strip()
    if not v.isdigit():
        return resultat
    ident = int(v)
    jour = rendez_vous.lire_date(depart_le)
    with services.transaction(conn):
        valise = services.get_emplacement_rangement(conn, ident)
        if valise is None or not valise["actif"]:
            return resultat
        resultat["valise"] = valise["nom"]
        deja = sortie_en_cours(conn, ident)
        if deja is not None:
            return {**resultat, "code": "deja_partie", "id_sortie": deja}
        if jour is None:
            return {**resultat, "code": "date"}
        boites = [l[0] for l in conn.execute(
            "SELECT x.id_exemplaire FROM exemplaires x WHERE x.emplacement_local_id = ? "
            f"AND {services.condition_au_parc('x')} ORDER BY x.id_exemplaire", (ident,))]
        if not boites:
            return {**resultat, "code": "vide"}
        cur = conn.execute("INSERT INTO sorties_valise (id_emplacement, depart_le, cree_le) "
                           "VALUES (?, ?, ?)", (ident, jour, services.maintenant()))
        id_sortie = cur.lastrowid
        conn.executemany("INSERT INTO sorties_valise_contenu (id_sortie, id_exemplaire) "
                         "VALUES (?, ?)", [(id_sortie, b) for b in boites])
        # Une boîte au prêt jamais clos (oubli au comptoir) part quand même :
        # la table `prets` n'est que LUE, pour le dire.
        en_pret = [b for b in boites if services.pret_en_cours(conn, b) is not None]
    _rattacher(conn, id_sortie, ident, _lire_ids(ids_rendez_vous))
    return {**resultat, "code": "partie", "id_sortie": id_sortie, "nb_jeux": len(boites),
            "en_pret": en_pret}


def modifier(conn: sqlite3.Connection, id_sortie: int, depart_le, ids_rendez_vous=()) -> dict:
    """
    Corrige la date de départ et les rendez-vous rattachés. Le contenu n'est
    JAMAIS refigé : s'il faut le reprendre, annuler la sortie (avant tout
    contrôle) et la refaire.

    Un rendez-vous ajouté reçoit la valise dans ses emplacements ; un
    rendez-vous détaché la garde (le bureau la retire sur sa fiche s'il veut).

    Returns:
        {"code": « modifiee », « rien », « date », « disparue »,
         "ajoutes": [ids], "retires": [ids]}
    """
    jour = rendez_vous.lire_date(depart_le)
    voulus = _lire_ids(ids_rendez_vous)
    s = lire(conn, id_sortie)
    if s is None:
        return {"code": "disparue", "ajoutes": [], "retires": []}
    if jour is None:
        return {"code": "date", "ajoutes": [], "retires": []}
    actuels = [r["id_rendez_vous"] for r in s["rendez_vous"]]
    retires = [i for i in actuels if i not in voulus]
    with services.transaction(conn):
        if jour != s["depart_le"]:
            conn.execute("UPDATE sorties_valise SET depart_le = ? WHERE id_sortie = ?",
                         (jour, id_sortie))
        for i in retires:
            conn.execute("DELETE FROM sorties_valise_rendez_vous WHERE id_sortie = ? "
                         "AND id_rendez_vous = ?", (id_sortie, i))
    ajoutes = _rattacher(conn, id_sortie, s["id_emplacement"],
                         [i for i in voulus if i not in actuels])
    change = jour != s["depart_le"] or retires or ajoutes
    return {"code": "modifiee" if change else "rien", "ajoutes": ajoutes, "retires": retires}


def annuler(conn: sqlite3.Connection, id_sortie: int) -> str:
    """
    Annule une sortie faite par erreur : elle disparaît avec son contenu et
    ses rattachements (CASCADE). Permis seulement AVANT tout contrôle (aucune
    boîte revenue, retour pas terminé) : un contrôle commencé a de la valeur.
    Les emplacements ajoutés aux rendez-vous restent (un réglage du bureau).

    Returns:
        « annulee », « controle » (contrôle commencé ou terminé : refus),
        « disparue ».
    """
    with services.transaction(conn):
        s = conn.execute("SELECT retour_le FROM sorties_valise WHERE id_sortie = ?",
                         (id_sortie,)).fetchone()
        if s is None:
            return "disparue"
        if s["retour_le"] is not None or conn.execute(
                "SELECT 1 FROM sorties_valise_contenu WHERE id_sortie = ? "
                "AND etat_retour IS NOT NULL", (id_sortie,)).fetchone():
            return "controle"
        conn.execute("DELETE FROM sorties_valise WHERE id_sortie = ?", (id_sortie,))
    return "annulee"


# ---------------------------------------------------------------------------
# Le contrôle du retour
# ---------------------------------------------------------------------------
def scanner_retour(conn: sqlite3.Connection, id_sortie: int, id_exemplaire: str) -> dict:
    """
    Une boîte scannée à l'écran de contrôle : la marque REVENUE.

    Écriture IDEMPOTENTE, appelée par un GET au scan (précédent
    `/scanner/ranger`) : rejouer l'adresse — retour arrière, rechargement,
    double décodage — ne change rien de plus. Après un retour terminé, un
    MANQUANT scanné est retrouvé (une boîte en main est revenue, quel que
    soit l'écran resté ouvert).

    Returns:
        {"code": « revenu », « deja » (déjà revenu ou retrouvé), « retrouve »
         (manquant scanné après le retour terminé), « en_trop » (boîte connue
         hors de la liste figée : rien d'écrit), « inconnu » (aucune boîte ne
         porte ce code : rien d'écrit), « termine » (retour terminé, boîte
         pas manquante : rien d'écrit), « disparue » ;
         "nom": nom du jeu ou None, "id_exemplaire"}
    """
    ident = (id_exemplaire or "").strip()
    info = services.info_exemplaire(conn, ident) if ident else None
    res = {"code": "inconnu", "nom": info["nom"] if info else None, "id_exemplaire": ident}
    with services.transaction(conn):
        s = conn.execute("SELECT retour_le FROM sorties_valise WHERE id_sortie = ?",
                         (id_sortie,)).fetchone()
        if s is None:
            return {**res, "code": "disparue"}
        if info is None:
            return res
        ligne = conn.execute("SELECT etat_retour FROM sorties_valise_contenu "
                             "WHERE id_sortie = ? AND id_exemplaire = ?",
                             (id_sortie, ident)).fetchone()
        if ligne is None:
            return {**res, "code": "en_trop"}
        etat = ligne["etat_retour"]
        if etat in (REVENU, RETROUVE):
            return {**res, "code": "deja"}
        if s["retour_le"] is not None:
            if etat != MANQUANT:
                return {**res, "code": "termine"}
            nouvel = RETROUVE
        else:
            nouvel = REVENU
        conn.execute("UPDATE sorties_valise_contenu SET etat_retour = ?, etat_le = ? "
                     "WHERE id_sortie = ? AND id_exemplaire = ?",
                     (nouvel, services.maintenant(), id_sortie, ident))
    return {**res, "code": "revenu" if nouvel == REVENU else "retrouve"}


def enregistrer_cases(conn: sqlite3.Connection, id_sortie: int, coches, avant) -> dict:
    """
    Le contrôle sans caméra : une case par jeu. Seule la DIFFÉRENCE avec
    l'affichage s'écrit (`avant` : les cases cochées à l'affichage), comme la
    liste de fin du lot 3 : une boîte scannée par un autre téléphone pendant
    qu'on coche n'est pas décochée. Décocher remet « pas encore revenu ».

    Returns:
        {"code": « enregistre », « rien », « termine » (retour terminé :
         rien d'écrit), « disparue », "revenus": n, "retires": n}
    """
    coches, avant = set(coches or ()), set(avant or ())
    a_marquer, a_retirer = coches - avant, avant - coches
    with services.transaction(conn):
        s = conn.execute("SELECT retour_le FROM sorties_valise WHERE id_sortie = ?",
                         (id_sortie,)).fetchone()
        if s is None:
            return {"code": "disparue", "revenus": 0, "retires": 0}
        if s["retour_le"] is not None:
            return {"code": "termine", "revenus": 0, "retires": 0}
        maintenant = services.maintenant()
        revenus = sum(conn.execute(
            "UPDATE sorties_valise_contenu SET etat_retour = ?, etat_le = ? "
            "WHERE id_sortie = ? AND id_exemplaire = ? AND etat_retour IS NULL",
            (REVENU, maintenant, id_sortie, i)).rowcount for i in sorted(a_marquer))
        retires = sum(conn.execute(
            "UPDATE sorties_valise_contenu SET etat_retour = NULL, etat_le = ? "
            "WHERE id_sortie = ? AND id_exemplaire = ? AND etat_retour = ?",
            (maintenant, id_sortie, i, REVENU)).rowcount for i in sorted(a_retirer))
    return {"code": "enregistre" if revenus or retires else "rien",
            "revenus": revenus, "retires": retires}


def ranger_dans_la_valise(conn: sqlite3.Connection, id_sortie: int, id_exemplaire: str) -> str:
    """
    « La ranger dans la valise » : une boîte EN TROP (pas dans la liste
    figée) est rangée dans la valise (contexte local), par
    `services.affecter_emplacement`. La liste figée, elle, ne change pas.

    Returns:
        « range », « inconnu », « retiree », « disparue ».
    """
    s = conn.execute("SELECT id_emplacement FROM sorties_valise WHERE id_sortie = ?",
                     (id_sortie,)).fetchone()
    if s is None:
        return "disparue"
    info = services.affecter_emplacement(conn, (id_exemplaire or "").strip(), "local",
                                         s["id_emplacement"])
    if info is None:
        return "inconnu"
    return "retiree" if info["retiree_le"] else "range"


def terminer(conn: sqlite3.Connection, id_sortie: int, jour: date) -> dict:
    """
    Termine le retour : ce qui n'est pas revenu passe en « manquant »,
    `retour_le` est posé (jamais avant le départ).

    Returns:
        {"code": « termine », « deja » (déjà terminé), « disparue »,
         "manquants": n}
    """
    with services.transaction(conn):
        s = conn.execute("SELECT depart_le, retour_le FROM sorties_valise WHERE id_sortie = ?",
                         (id_sortie,)).fetchone()
        if s is None:
            return {"code": "disparue", "manquants": 0}
        if s["retour_le"] is not None:
            return {"code": "deja", "manquants": 0}
        manquants = conn.execute(
            "UPDATE sorties_valise_contenu SET etat_retour = ?, etat_le = ? "
            "WHERE id_sortie = ? AND etat_retour IS NULL",
            (MANQUANT, services.maintenant(), id_sortie)).rowcount
        conn.execute("UPDATE sorties_valise SET retour_le = ? WHERE id_sortie = ?",
                     (max(jour.isoformat(), s["depart_le"]), id_sortie))
    return {"code": "termine", "manquants": manquants}


def rouvrir(conn: sqlite3.Connection, id_sortie: int) -> str:
    """
    Rouvre un contrôle terminé par erreur : les manquants redeviennent « pas
    encore revenus », les retrouvés « revenus », `retour_le` repasse à NULL.

    Refusé si un manquant a déjà été signalé au carnet (le signalement
    resterait sans manquant), ou si la valise est repartie depuis (une seule
    sortie en cours par valise).

    Returns:
        « rouverte », « signale », « repartie », « en_cours » (pas terminé),
        « disparue ».
    """
    with services.transaction(conn):
        s = conn.execute("SELECT id_emplacement, retour_le FROM sorties_valise "
                         "WHERE id_sortie = ?", (id_sortie,)).fetchone()
        if s is None:
            return "disparue"
        if s["retour_le"] is None:
            return "en_cours"
        if conn.execute("SELECT 1 FROM sorties_valise_contenu WHERE id_sortie = ? "
                        "AND id_signalement IS NOT NULL", (id_sortie,)).fetchone():
            return "signale"
        if sortie_en_cours(conn, s["id_emplacement"]) is not None:
            return "repartie"
        maintenant = services.maintenant()
        conn.execute("UPDATE sorties_valise_contenu SET etat_retour = NULL, etat_le = ? "
                     "WHERE id_sortie = ? AND etat_retour = ?", (maintenant, id_sortie, MANQUANT))
        conn.execute("UPDATE sorties_valise_contenu SET etat_retour = ?, etat_le = ? "
                     "WHERE id_sortie = ? AND etat_retour = ?",
                     (REVENU, maintenant, id_sortie, RETROUVE))
        conn.execute("UPDATE sorties_valise SET retour_le = NULL WHERE id_sortie = ?",
                     (id_sortie,))
    return "rouverte"


# ---------------------------------------------------------------------------
# Les manquants
# ---------------------------------------------------------------------------
def retrouver(conn: sqlite3.Connection, id_sortie: int, id_exemplaire: str) -> str:
    """
    « Retrouvé » : un manquant revenu après coup, des jours après s'il le faut.

    Returns:
        « retrouve », « deja » (déjà retrouvé), « pas_manquant », « disparue ».
    """
    with services.transaction(conn):
        ligne = conn.execute("SELECT etat_retour FROM sorties_valise_contenu "
                             "WHERE id_sortie = ? AND id_exemplaire = ?",
                             (id_sortie, id_exemplaire)).fetchone()
        if ligne is None:
            return "disparue"
        if ligne["etat_retour"] == RETROUVE:
            return "deja"
        if ligne["etat_retour"] != MANQUANT:
            return "pas_manquant"
        conn.execute("UPDATE sorties_valise_contenu SET etat_retour = ?, etat_le = ? "
                     "WHERE id_sortie = ? AND id_exemplaire = ?",
                     (RETROUVE, services.maintenant(), id_sortie, id_exemplaire))
    return "retrouve"


def texte_signalement(valise: str, depart_le: str) -> str:
    """
    LE texte d'un signalement né d'un retour de valise : une phrase FIXE,
    générée, qui ne désigne personne. Jamais de champ libre ici (le carnet a
    le sien, avec sa consigne).
    """
    return f"Manquant au retour de « {valise} », sortie du {jour_court(depart_le)}."


def signaler(conn: sqlite3.Connection, id_sortie: int, id_exemplaire: str,
             id_categorie: int | None) -> dict:
    """
    « Signaler » : crée un signalement au carnet par `services.
    creer_signalement`, avec le texte généré. La CATÉGORIE est validée par la
    ROUTE (parmi les actives) : ici, on la reçoit déjà contrôlée. Une boîte
    déjà signalée pour cette sortie ne l'est pas deux fois.

    Returns:
        {"code": « signale », « deja », « pas_manquant » (revenue ou
         retrouvée, ou contrôle pas terminé), « disparue »,
         "id_signalement"}
    """
    with services.transaction(conn):
        ligne = conn.execute(
            "SELECT c.etat_retour, c.id_signalement, s.depart_le, e.nom "
            "FROM sorties_valise_contenu c JOIN sorties_valise s ON s.id_sortie = c.id_sortie "
            "JOIN emplacements_rangement e ON e.id_emplacement = s.id_emplacement "
            "WHERE c.id_sortie = ? AND c.id_exemplaire = ?",
            (id_sortie, id_exemplaire)).fetchone()
        if ligne is None:
            return {"code": "disparue", "id_signalement": None}
        if ligne["id_signalement"] is not None:
            return {"code": "deja", "id_signalement": ligne["id_signalement"]}
        if ligne["etat_retour"] != MANQUANT:
            return {"code": "pas_manquant", "id_signalement": None}
        # `creer_signalement` se greffe sur la transaction ouverte ci-dessus :
        # le signalement et sa trace dans le contenu s'écrivent ensemble, et
        # un double appui ne crée pas deux signalements.
        id_signalement = services.creer_signalement(
            conn, id_exemplaire, id_categorie,
            texte_signalement(ligne["nom"], ligne["depart_le"]))
        conn.execute("UPDATE sorties_valise_contenu SET id_signalement = ? "
                     "WHERE id_sortie = ? AND id_exemplaire = ?",
                     (id_signalement, id_sortie, id_exemplaire))
    return {"code": "signale", "id_signalement": id_signalement}


# ---------------------------------------------------------------------------
# Phrases
# ---------------------------------------------------------------------------
def phrase_avancee(s: dict) -> str:
    """« 12 sur 18 revenus » — annoncée en `role="status"` après chaque scan."""
    revenus = s["nb_revenus"] + s["nb_retrouves"]
    return f"{revenus} sur {s['nb_jeux']} {pluriel(revenus, 'revenu', 'revenus')}"


def phrase_depart(nb_jeux: int, valise: str) -> str:
    """« 18 jeux partent dans « valise 2 ». »"""
    return f"{nb_jeux} {pluriel(nb_jeux, 'jeu part', 'jeux partent')} dans « {valise} »."


def phrase_terminer(nb_restants: int) -> str | None:
    """Le rappel avant « Terminer le retour » ; None si tout est revenu."""
    if not nb_restants:
        return None
    return (f"{nb_restants} {pluriel(nb_restants, 'jeu pas encore revenu', 'jeux pas encore revenus')}"
            f" : {pluriel(nb_restants, 'il sera noté manquant', 'ils seront notés manquants')}.")


def phrase_termine(manquants: int) -> str:
    if not manquants:
        return "Retour terminé : tout est revenu."
    return (f"Retour terminé : {manquants} "
            f"{pluriel(manquants, 'jeu noté manquant', 'jeux notés manquants')}.")


# ---------------------------------------------------------------------------
# Le bilan (section « Valises » du bilan des rendez-vous)
# ---------------------------------------------------------------------------
def bilan(conn: sqlite3.Connection, du: date, au: date) -> dict:
    """
    Les sorties PARTIES dans la période `du`–`au` (inclus, jour de départ).

    Returns:
        {"sorties": n, "en_cours": n (retour pas terminé), "jeux": n (partis),
         "revenus": n, "manquants": n (toujours manquants), "retrouves": n,
         "manquants_liste": [{"nom", "id_exemplaire", "valise", "depart_le",
             "depart_txt", "id_sortie", "signale"}] — les manquants non
             retrouvés, du départ le plus récent}
    """
    params = (du.isoformat(), au.isoformat())
    ligne = conn.execute(
        "SELECT COUNT(*) AS sorties, SUM(retour_le IS NULL) AS en_cours FROM sorties_valise "
        "WHERE depart_le BETWEEN ? AND ?", params).fetchone()
    comptes = dict.fromkeys((None, REVENU, MANQUANT, RETROUVE), 0)
    for etat, n in conn.execute(
            "SELECT c.etat_retour, COUNT(*) FROM sorties_valise_contenu c "
            "JOIN sorties_valise s ON s.id_sortie = c.id_sortie "
            "WHERE s.depart_le BETWEEN ? AND ? GROUP BY c.etat_retour", params):
        comptes[etat] = n
    manquants = [
        {"nom": l["nom"], "id_exemplaire": l["id_exemplaire"], "valise": l["valise"],
         "depart_le": l["depart_le"], "depart_txt": jour_court(l["depart_le"]),
         "id_sortie": l["id_sortie"], "signale": l["id_signalement"] is not None}
        for l in conn.execute(
            "SELECT t.nom, c.id_exemplaire, c.id_signalement, e.nom AS valise, s.depart_le, "
            "s.id_sortie FROM sorties_valise_contenu c "
            "JOIN sorties_valise s ON s.id_sortie = c.id_sortie "
            "JOIN emplacements_rangement e ON e.id_emplacement = s.id_emplacement "
            "JOIN exemplaires x ON x.id_exemplaire = c.id_exemplaire "
            "JOIN titres t ON t.reference_titre = x.reference_titre "
            "WHERE s.depart_le BETWEEN ? AND ? AND c.etat_retour = ? "
            "ORDER BY s.depart_le DESC, s.id_sortie DESC, t.nom COLLATE NOCASE",
            (*params, MANQUANT))]
    return {"sorties": ligne["sorties"], "en_cours": ligne["en_cours"] or 0,
            "jeux": sum(comptes.values()), "revenus": comptes[REVENU],
            "manquants": comptes[MANQUANT], "retrouves": comptes[RETROUVE],
            "manquants_liste": manquants}


def phrase_bilan(b: dict) -> str:
    if not b["sorties"]:
        return "Aucune valise n'est partie sur la période."
    n = b["sorties"]
    phrase = (f"{n} {pluriel(n, 'sortie de valise', 'sorties de valise')}, "
              f"{b['jeux']} {pluriel(b['jeux'], 'jeu parti', 'jeux partis')}.")
    if b["en_cours"]:
        phrase += (f" {b['en_cours']} {pluriel(b['en_cours'], 'retour', 'retours')} pas "
                   f"encore {pluriel(b['en_cours'], 'terminé', 'terminés')} : "
                   "leurs jeux ne sont ni revenus ni manquants pour l'instant.")
    return phrase
