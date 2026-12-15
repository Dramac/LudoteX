"""
Les jeux d'un rendez-vous hors événement — disponibles et joués
(série soirees, lot 3 ; conception : `docs/conception-rendez-vous.md` § 10).

ON N'Y PRÊTE JAMAIS DE JEU
--------------------------
Les jeux rangés sur place sont joués sur place. Rien ici ne lit ni n'écrit la
table `prets` (sauf `vue_commune`, qui la LIT pour le seul chiffre des prêts
à l'événement) : un jeu joué n'est jamais « sorti », n'a ni état ni
pochette, et n'entre dans aucune statistique de l'événement (`/stats`).

LES JEUX DISPONIBLES : CEUX DES EMPLACEMENTS DU RENDEZ-VOUS
-----------------------------------------------------------
Un lieu est relié à un emplacement de rangement (`lieux_rendez_vous.
id_emplacement`, lot 1). Les emplacements d'un rendez-vous sont celui de
SON LIEU, lu à chaque fois, plus ceux que le bureau AJOUTE (une valise) :
table `rendez_vous_emplacements`, qui ne porte que les ajouts. Relier un lieu
à un autre emplacement suit donc pour tous ses rendez-vous, passés compris.
Une seule fonction dit « les emplacements de ce rendez-vous » :
`emplacements_de` (pour plusieurs à la fois), dont `emplacements` est le cas
d'un seul ; tout le reste appelle l'une ou l'autre.

Les jeux disponibles sont les boîtes AU PARC rangées à l'un de ces
emplacements, dans le contexte local (`exemplaires.emplacement_local_id`).

LES JEUX JOUÉS : UNE LIGNE PAR (RENDEZ-VOUS, BOÎTE)
---------------------------------------------------
Table `rendez_vous_jeux_joues`, clé primaire sur le couple : on veut savoir
QUELS jeux servent, pas compter les parties ; un double scan ne compte pas
deux fois. Deux façons de noter, réservées à l'admin (garde unique de
`routes/rendez_vous.py`) : « Joué ce soir » au scan (`noter`), et la liste à
cocher en fin de rendez-vous (`enregistrer_liste`). Un jeu qui n'est dans
aucun emplacement du rendez-vous est ACCEPTÉ (ne jamais bloquer) : l'écran
le dit et propose de l'y ranger.

QUAND NOTER : les mêmes règles que la fréquentation
(`frequentation.refus_comptage`, réutilisée) — pas un rendez-vous annulé,
pas un rendez-vous futur. Le bouton « Joué ce soir » ne paraît que pendant
un rendez-vous EN COURS (`frequentation.rendez_vous_en_cours`, réutilisée).

INVARIANTS
----------
- Tout vit dans la base de PRÊT ; rien n'importe `app.tournoi` ni
  `app.planning`.
- Aucune donnée personnelle, aucun texte libre : des identifiants et une
  date de note.
- Aucune journalisation ici : seules les routes journalisent.
- Rien ne lève brutalement : chaque geste rend un CODE, que la route
  traduit en phrase.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from app import frequentation, rendez_vous, services
from app.services import pluriel

# ---------------------------------------------------------------------------
# Vocabulaire (le wiki cite ces libellés mot pour mot)
# ---------------------------------------------------------------------------
LIBELLE_JOUE_SOIR = "Joué ce soir"
LIBELLE_JOUE_JOUR = "Joué aujourd'hui"
# Le libellé se règle sur l'HEURE DE DÉBUT, pas sur le type : une
# intervention scolaire à 14 h se dit « aujourd'hui », une intervention ou un
# événement extérieur qui commence à 20 h, « ce soir ». Le type dit ce
# qu'est le rendez-vous, l'heure dit quand on y est.
HEURE_SOIR = "17:00"

TITRE_LISTE = "Jeux joués"
TITRE_EMPLACEMENTS = "Jeux disponibles"
LIBELLE_HORS = "Notés hors de ses emplacements"

# Le bilan : combien de jeux les plus joués la page montre (l'Excel les a tous).
NB_PLUS_JOUES_PAGE = 20


def libelle_joue(rdv) -> str:
    """« Joué ce soir » ou « Joué aujourd'hui », selon l'heure de début."""
    return LIBELLE_JOUE_SOIR if rdv["heure_debut"] >= HEURE_SOIR else LIBELLE_JOUE_JOUR


def moment(rdv) -> str:
    """« ce soir » ou « aujourd'hui » : la fin de phrase des confirmations."""
    return libelle_joue(rdv).removeprefix("Joué ")


# ---------------------------------------------------------------------------
# Les emplacements d'un rendez-vous
# ---------------------------------------------------------------------------
def emplacements(conn: sqlite3.Connection, id_rendez_vous: int) -> list[dict]:
    """
    LES emplacements de ce rendez-vous, dans l'ordre de l'écran : celui de
    son lieu d'abord (`du_lieu` vrai), puis les ajouts dans l'ordre de la
    liste des emplacements. Un emplacement archivé y reste (`actif` 0) : on
    n'efface pas ce qu'un rendez-vous a porté. Un ajout qui est aussi
    l'emplacement du lieu (le lieu y a été relié après coup) n'apparaît
    qu'une fois, comme celui du lieu.

    Returns:
        [{"id_emplacement", "nom", "actif", "du_lieu"}] ; [] si le
        rendez-vous n'existe pas, ou si son lieu n'a pas d'emplacement et
        qu'aucun n'a été ajouté.
    """
    return emplacements_de(conn, [id_rendez_vous]).get(id_rendez_vous, [])


def emplacements_de(conn: sqlite3.Connection, ids_rendez_vous) -> dict[int, list[dict]]:
    """
    `emplacements` pour PLUSIEURS rendez-vous, en deux requêtes quel que soit
    leur nombre (la page publique en liste trois mois, lot agenda-2). C'est
    ici que vit la règle ; `emplacements` n'en est que le cas d'un seul.

    Returns:
        {id_rendez_vous: [{"id_emplacement", "nom", "actif", "du_lieu"}]} ;
        un rendez-vous sans emplacement (ou inconnu) est absent du dict.
    """
    ids = sorted({int(i) for i in ids_rendez_vous})
    if not ids:
        return {}
    marques = ", ".join("?" * len(ids))
    resultat: dict[int, list[dict]] = {}
    for l in conn.execute(
            "SELECT v.id_rendez_vous, e.id_emplacement, e.nom, e.actif FROM rendez_vous v "
            "JOIN lieux_rendez_vous l ON l.id_lieu = v.id_lieu "
            "JOIN emplacements_rangement e ON e.id_emplacement = l.id_emplacement "
            f"WHERE v.id_rendez_vous IN ({marques})", ids):
        resultat[l["id_rendez_vous"]] = [
            {"id_emplacement": l["id_emplacement"], "nom": l["nom"], "actif": l["actif"],
             "du_lieu": True}]
    for a in conn.execute(
            "SELECT a.id_rendez_vous, e.id_emplacement, e.nom, e.actif "
            "FROM rendez_vous_emplacements a "
            "JOIN emplacements_rangement e ON e.id_emplacement = a.id_emplacement "
            f"WHERE a.id_rendez_vous IN ({marques}) "
            "ORDER BY a.id_rendez_vous, e.ordre, e.nom COLLATE NOCASE", ids):
        liste = resultat.setdefault(a["id_rendez_vous"], [])
        if any(e["id_emplacement"] == a["id_emplacement"] for e in liste):
            continue
        liste.append({"id_emplacement": a["id_emplacement"], "nom": a["nom"],
                      "actif": a["actif"], "du_lieu": False})
    return resultat


def ids_emplacements(conn: sqlite3.Connection, id_rendez_vous: int) -> list[int]:
    return [e["id_emplacement"] for e in emplacements(conn, id_rendez_vous)]


def emplacements_a_ajouter(conn: sqlite3.Connection, id_rendez_vous: int) -> list:
    """Le menu « Ajouter un emplacement » : les actifs qui n'y sont pas déjà."""
    deja = set(ids_emplacements(conn, id_rendez_vous))
    return [e for e in services.emplacements_actifs(conn) if e["id_emplacement"] not in deja]


def ajouter_emplacement(conn: sqlite3.Connection, id_rendez_vous: int,
                        id_emplacement) -> str:
    """
    Ajoute un emplacement (une valise, une armoire) à un rendez-vous.

    Returns:
        « ajoute » ; « deja » (déjà là, ou c'est celui du lieu) ; « inconnu »
        (vide, illisible, archivé ou disparu : le menu ne propose que des
        actifs) ; « disparu » (le rendez-vous n'existe plus).
    """
    v = str(id_emplacement or "").strip()
    if not v.isdigit():
        return "inconnu"
    ident = int(v)
    with services.transaction(conn):
        if conn.execute("SELECT 1 FROM rendez_vous WHERE id_rendez_vous = ?",
                        (id_rendez_vous,)).fetchone() is None:
            return "disparu"
        ligne = services.get_emplacement_rangement(conn, ident)
        if ligne is None or not ligne["actif"]:
            return "inconnu"
        if ident in ids_emplacements(conn, id_rendez_vous):
            return "deja"
        conn.execute("INSERT INTO rendez_vous_emplacements (id_rendez_vous, id_emplacement) "
                     "VALUES (?, ?)", (id_rendez_vous, ident))
    return "ajoute"


def retirer_emplacement(conn: sqlite3.Connection, id_rendez_vous: int,
                        id_emplacement: int) -> str:
    """
    Retire un emplacement AJOUTÉ. Celui du lieu ne se retire pas ici (il se
    change sur l'écran des lieux) ; les notes de jeux joués restent.

    Returns:
        « retire », ou « rien » (pas un ajout de ce rendez-vous).
    """
    with services.transaction(conn):
        cur = conn.execute("DELETE FROM rendez_vous_emplacements "
                           "WHERE id_rendez_vous = ? AND id_emplacement = ?",
                           (id_rendez_vous, id_emplacement))
    return "retire" if cur.rowcount else "rien"


def emplacement_du_lieu(conn: sqlite3.Connection, id_rendez_vous: int) -> dict | None:
    """L'emplacement du lieu de ce rendez-vous, ou None (lieu sans emplacement)."""
    for e in emplacements(conn, id_rendez_vous):
        if e["du_lieu"]:
            return e
    return None


# ---------------------------------------------------------------------------
# Noter un jeu joué (au scan) et annuler une note
# ---------------------------------------------------------------------------
def est_note(conn: sqlite3.Connection, id_rendez_vous: int, id_exemplaire: str) -> bool:
    return conn.execute("SELECT 1 FROM rendez_vous_jeux_joues WHERE id_rendez_vous = ? "
                        "AND id_exemplaire = ?", (id_rendez_vous, id_exemplaire)
                        ).fetchone() is not None


def dans_ses_emplacements(conn: sqlite3.Connection, id_rendez_vous: int,
                          id_exemplaire: str) -> bool:
    """La boîte est-elle rangée (contexte local) à l'un des emplacements du rendez-vous ?"""
    ids = ids_emplacements(conn, id_rendez_vous)
    if not ids:
        return False
    ligne = conn.execute("SELECT emplacement_local_id FROM exemplaires WHERE id_exemplaire = ?",
                         (id_exemplaire,)).fetchone()
    return ligne is not None and ligne["emplacement_local_id"] in ids


def noter(conn: sqlite3.Connection, id_rendez_vous: int, id_exemplaire: str, *,
          instant=None) -> str:
    """
    « Joué ce soir » : note la boîte comme jouée à ce rendez-vous. Un double
    scan ne change rien.

    Returns:
        « note », « deja » ; ou, sans rien écrire : « inconnu » (boîte
        inconnue), « retiree » (boîte retirée du parc), « annule », « futur »
        (`frequentation.refus_comptage`), « disparu » (rendez-vous supprimé).
    """
    with services.transaction(conn):
        rdv = conn.execute(
            "SELECT date, heure_debut, heure_fin, annule FROM rendez_vous "
            "WHERE id_rendez_vous = ?", (id_rendez_vous,)).fetchone()
        if rdv is None:
            return "disparu"
        refus = frequentation.refus_comptage(rdv, instant)
        if refus:
            return refus
        boite = conn.execute("SELECT retiree_le FROM exemplaires WHERE id_exemplaire = ?",
                             (id_exemplaire,)).fetchone()
        if boite is None:
            return "inconnu"
        if boite["retiree_le"]:
            return "retiree"
        cur = conn.execute(
            "INSERT OR IGNORE INTO rendez_vous_jeux_joues (id_rendez_vous, id_exemplaire, "
            "note_le) VALUES (?, ?, ?)", (id_rendez_vous, id_exemplaire, services.maintenant()))
    return "note" if cur.rowcount else "deja"


def annuler_note(conn: sqlite3.Connection, id_rendez_vous: int, id_exemplaire: str) -> str:
    """
    Défait une note faite par erreur. Permis même pour un rendez-vous annulé
    depuis : retirer une erreur n'ajoute rien.

    Returns:
        « annulee », ou « rien » (la boîte n'était pas notée).
    """
    with services.transaction(conn):
        cur = conn.execute("DELETE FROM rendez_vous_jeux_joues WHERE id_rendez_vous = ? "
                           "AND id_exemplaire = ?", (id_rendez_vous, id_exemplaire))
    return "annulee" if cur.rowcount else "rien"


def propositions(conn: sqlite3.Connection, id_exemplaire: str, *, instant=None) -> list[dict]:
    """
    Les boutons « Joué ce soir » de l'écran du jeu : un par rendez-vous EN
    COURS (`frequentation.rendez_vous_en_cours`). La ROUTE vérifie d'abord la
    session admin ; ici, seulement la boîte (inconnue ou retirée : rien).

    Returns:
        [{"id_rendez_vous", "titre", "lieu_nom", "libelle", "moment", "deja"}]
    """
    boite = conn.execute("SELECT retiree_le FROM exemplaires WHERE id_exemplaire = ?",
                         (id_exemplaire,)).fetchone()
    if boite is None or boite["retiree_le"]:
        return []
    return [{"id_rendez_vous": r["id_rendez_vous"], "titre": r["titre"],
             "lieu_nom": r["lieu_nom"], "libelle": libelle_joue(r), "moment": moment(r),
             "deja": est_note(conn, r["id_rendez_vous"], id_exemplaire)}
            for r in frequentation.rendez_vous_en_cours(conn, instant)]


# Le résultat d'un geste au scan → la phrase (un code voyage dans l'adresse,
# jamais un texte : la phrase est recomposée en base à l'affichage).
CODES_REFUS = {"inconnu", "retiree", "annule", "futur", "disparu"}
CODES_CONFIRMATION = {"note", "deja", "annulee", "rien", "range"} | CODES_REFUS


def confirmation(conn: sqlite3.Connection, code: str, id_rendez_vous, id_exemplaire, *,
                 retour: str = "scanner") -> dict | None:
    """
    La confirmation qui suit « Joué ce soir », son annulation ou « Le ranger
    à … » : une phrase, `alerte` pour un refus, et les gestes offerts en un
    tap (annuler la note ; ranger la boîte à l'emplacement du lieu quand elle
    n'est dans aucun emplacement du rendez-vous). None pour un code inconnu.
    """
    if code not in CODES_CONFIRMATION:
        return None
    try:
        ident = int(id_rendez_vous)
    except (TypeError, ValueError):
        return None
    rdv = rendez_vous.lire(conn, ident)
    info = services.info_exemplaire(conn, id_exemplaire or "")
    nom = f"« {info['nom']} »" if info else "Cette boîte"
    quand = moment(rdv) if rdv else "ce soir"
    c = {"id_rendez_vous": ident, "id_exemplaire": id_exemplaire, "retour": retour,
         "alerte": code in CODES_REFUS, "hors": None, "ranger": None, "annuler": False}
    phrases = {
        "note": f"{nom} noté comme joué {quand}.",
        "deja": f"{nom} était déjà noté comme joué {quand} : rien n'a changé.",
        "annulee": f"Note annulée : {nom} n'est plus noté comme joué.",
        "rien": f"{nom} n'était pas noté comme joué : rien n'a changé.",
        "inconnu": "Aucune boîte ne porte ce code : rien n'a été noté.",
        "retiree": (f"{nom} est une boîte retirée du parc : rien n'a été noté. "
                    "Remettez-la au bureau."),
        "annule": ("Ce rendez-vous est annulé : rien n'a été noté. S'il a eu lieu, "
                   "rétablissez-le depuis sa fiche."),
        "futur": "Ce rendez-vous n'a pas encore commencé : rien n'a été noté.",
        "disparu": "Ce rendez-vous n'existe plus : rien n'a été noté.",
    }
    if code == "range":
        lieu = emplacement_du_lieu(conn, ident) if rdv else None
        c["phrase"] = (f"{nom} rangé en {lieu['nom']}." if lieu else f"{nom} rangé.")
        c["annuler"] = bool(info and rdv and est_note(conn, ident, id_exemplaire))
        return c
    c["phrase"] = phrases[code]
    if code in ("note", "deja") and info and rdv:
        c["annuler"] = True
        if not dans_ses_emplacements(conn, ident, id_exemplaire):
            c["hors"] = "Ce jeu n'est pas rangé à ce lieu."
            lieu = emplacement_du_lieu(conn, ident)
            if lieu and lieu["actif"]:
                c["ranger"] = lieu
    return c


def ranger_au_lieu(conn: sqlite3.Connection, id_rendez_vous: int, id_exemplaire: str) -> str:
    """
    « Le ranger à … » : range la boîte (contexte local) à l'emplacement du
    lieu du rendez-vous, par `services.affecter_emplacement`.

    Returns:
        « range » ; « inconnu » / « retiree » (boîte) ; « disparu » (pas
        d'emplacement actif au lieu, ou rendez-vous supprimé).
    """
    lieu = emplacement_du_lieu(conn, id_rendez_vous)
    if lieu is None or not lieu["actif"]:
        return "disparu"
    info = services.affecter_emplacement(conn, id_exemplaire, "local", lieu["id_emplacement"])
    if info is None:
        return "inconnu"
    return "retiree" if info["retiree_le"] else "range"


# ---------------------------------------------------------------------------
# La liste à cocher de fin de rendez-vous
# ---------------------------------------------------------------------------
def liste_de_fin(conn: sqlite3.Connection, id_rendez_vous: int) -> dict:
    """
    Les boîtes AU PARC de chaque emplacement du rendez-vous, groupées par
    emplacement et triées par nom, chacune avec `joue` ; puis les boîtes
    notées HORS de ces emplacements (au parc aussi). Une boîte retirée du
    parc n'apparaît plus : ses notes passées restent en base, et
    `enregistrer_liste` ne les touche pas (seules les cases affichées
    comptent).

    Returns:
        {"groupes": [{"emplacement": {...}, "jeux": [{"id_exemplaire",
        "nom", "joue"}]}], "hors": [{...}], "nb_notes": n}
    """
    notes = {l[0] for l in conn.execute(
        "SELECT id_exemplaire FROM rendez_vous_jeux_joues WHERE id_rendez_vous = ?",
        (id_rendez_vous,))}
    groupes, vus = [], set()
    for e in emplacements(conn, id_rendez_vous):
        jeux = [
            {"id_exemplaire": l["id_exemplaire"], "nom": l["nom"],
             "joue": l["id_exemplaire"] in notes}
            for l in conn.execute(
                "SELECT x.id_exemplaire, t.nom FROM exemplaires x "
                "JOIN titres t ON t.reference_titre = x.reference_titre "
                f"WHERE x.emplacement_local_id = ? AND {services.condition_au_parc('x')} "
                "ORDER BY t.nom COLLATE NOCASE, x.id_exemplaire",
                (e["id_emplacement"],))]
        vus.update(j["id_exemplaire"] for j in jeux)
        groupes.append({"emplacement": e, "jeux": jeux})
    hors = [
        {"id_exemplaire": l["id_exemplaire"], "nom": l["nom"], "joue": True}
        for l in conn.execute(
            "SELECT x.id_exemplaire, t.nom FROM rendez_vous_jeux_joues j "
            "JOIN exemplaires x ON x.id_exemplaire = j.id_exemplaire "
            "JOIN titres t ON t.reference_titre = x.reference_titre "
            f"WHERE j.id_rendez_vous = ? AND {services.condition_au_parc('x')} "
            "ORDER BY t.nom COLLATE NOCASE, x.id_exemplaire", (id_rendez_vous,))
        if l["id_exemplaire"] not in vus]
    return {"groupes": groupes, "hors": hors, "nb_notes": len(notes)}


def jeux_publics(conn: sqlite3.Connection, ids_rendez_vous) -> dict[int, dict]:
    """
    Les jeux qu'un rendez-vous propose, pour la page PUBLIQUE `/rendez-vous`
    (lot agenda-2) : des TITRES (deux boîtes du même jeu font une ligne), au
    parc, rangés à l'un de ses emplacements (`emplacements_de`).

    Séparés en deux : ceux de l'emplacement du LIEU (ce que le catalogue
    filtré sur ce lieu montre, `routes/catalogue.py::url_catalogue_lieu`) et
    ceux APPORTÉS pour ce rendez-vous (emplacements ajoutés, une valise),
    sans ceux déjà rangés au lieu. Rien d'autre ne sort d'ici : ni le NOM
    d'un emplacement (réglage de rangement, `services.rangement_visible`),
    ni « Joué ce soir », ni la fréquentation.

    Coût : trois requêtes quel que soit le nombre de rendez-vous (deux pour
    les emplacements, une pour les boîtes de tous les emplacements à la
    fois) ; des rendez-vous au même lieu partagent la même lecture.

    Returns:
        {id_rendez_vous: {"du_lieu": [titre…], "apportes": [titre…]}}, chaque
        titre {"reference_titre", "nom", "id_exemplaire"} trié par nom ;
        `id_exemplaire` (la plus petite boîte, celle du lieu d'abord) mène à
        la fiche publique `/jeu/<id>`. Un rendez-vous sans emplacement est
        absent du dict.
    """
    par_rdv = emplacements_de(conn, ids_rendez_vous)
    ids_emp = sorted({e["id_emplacement"] for liste in par_rdv.values() for e in liste})
    titres_par_emp: dict[int, list[dict]] = {}
    if ids_emp:
        marques = ", ".join("?" * len(ids_emp))
        for l in conn.execute(
                "SELECT x.emplacement_local_id AS id_emplacement, x.reference_titre, t.nom, "
                "MIN(x.id_exemplaire) AS id_exemplaire FROM exemplaires x "
                "JOIN titres t ON t.reference_titre = x.reference_titre "
                f"WHERE x.emplacement_local_id IN ({marques}) "
                f"AND {services.condition_au_parc('x')} "
                "GROUP BY x.emplacement_local_id, x.reference_titre", ids_emp):
            titres_par_emp.setdefault(l["id_emplacement"], []).append(
                {"reference_titre": l["reference_titre"], "nom": l["nom"],
                 "id_exemplaire": l["id_exemplaire"]})

    def tri(titres):
        return sorted(titres, key=lambda t: (t["nom"].casefold(), t["reference_titre"]))

    resultat = {}
    for ident, liste in par_rdv.items():
        du_lieu, apportes, vus = [], [], set()
        for e in liste:   # celui du lieu d'abord (`emplacements_de`)
            for t in titres_par_emp.get(e["id_emplacement"], []):
                if t["reference_titre"] in vus:
                    continue
                vus.add(t["reference_titre"])
                (du_lieu if e["du_lieu"] else apportes).append(t)
        resultat[ident] = {"du_lieu": tri(du_lieu), "apportes": tri(apportes)}
    return resultat


def enregistrer_liste(conn: sqlite3.Connection, id_rendez_vous: int, coches, avant, *,
                      instant=None) -> dict:
    """
    Enregistre la liste à cocher : cocher ajoute, décocher retire.

    Le formulaire envoie les cases cochées (`coches`) et celles qui l'étaient
    à l'affichage (`avant`). Seule la DIFFÉRENCE s'écrit : une boîte notée au
    scan par un autre téléphone pendant qu'on remplissait la liste n'est pas
    décochée par elle. Une boîte inconnue ou retirée entre-temps est ignorée.

    Returns:
        {"code": « enregistre », « rien », « annule », « futur » ou
        « disparu », "ajoutes": n, "retires": n}
    """
    coches, avant = set(coches or ()), set(avant or ())
    a_ajouter, a_retirer = coches - avant, avant - coches
    with services.transaction(conn):
        rdv = conn.execute(
            "SELECT date, heure_debut, heure_fin, annule FROM rendez_vous "
            "WHERE id_rendez_vous = ?", (id_rendez_vous,)).fetchone()
        if rdv is None:
            return {"code": "disparu", "ajoutes": 0, "retires": 0}
        refus = frequentation.refus_comptage(rdv, instant)
        if refus:
            return {"code": refus, "ajoutes": 0, "retires": 0}
        ajoutes = retires = 0
        maintenant = services.maintenant()
        for ident in sorted(a_ajouter):
            boite = conn.execute("SELECT retiree_le FROM exemplaires WHERE id_exemplaire = ?",
                                 (ident,)).fetchone()
            if boite is None or boite["retiree_le"]:
                continue
            ajoutes += conn.execute(
                "INSERT OR IGNORE INTO rendez_vous_jeux_joues (id_rendez_vous, "
                "id_exemplaire, note_le) VALUES (?, ?, ?)",
                (id_rendez_vous, ident, maintenant)).rowcount
        for ident in sorted(a_retirer):
            retires += conn.execute(
                "DELETE FROM rendez_vous_jeux_joues WHERE id_rendez_vous = ? "
                "AND id_exemplaire = ?", (id_rendez_vous, ident)).rowcount
    return {"code": "enregistre" if ajoutes or retires else "rien",
            "ajoutes": ajoutes, "retires": retires}


def phrase_liste(ajoutes: int, retires: int) -> str:
    """« Liste enregistrée : 3 jeux ajoutés, 1 retiré. »"""
    morceaux = []
    if ajoutes:
        morceaux.append(f"{ajoutes} {pluriel(ajoutes, 'jeu ajouté', 'jeux ajoutés')}")
    if retires:
        morceaux.append(f"{retires} {pluriel(retires, 'jeu retiré', 'jeux retirés')}")
    if not morceaux:
        return "Rien n'a changé."
    return "Liste enregistrée : " + ", ".join(morceaux) + "."


def nombre_notes(conn: sqlite3.Connection, id_rendez_vous: int) -> int:
    (n,) = conn.execute("SELECT COUNT(*) FROM rendez_vous_jeux_joues WHERE id_rendez_vous = ?",
                        (id_rendez_vous,)).fetchone()
    return n


# ---------------------------------------------------------------------------
# Le bilan des jeux (section « Jeux » du bilan des rendez-vous)
# ---------------------------------------------------------------------------
def bilan(conn: sqlite3.Connection, du: date, au: date) -> dict:
    """
    Les jeux des rendez-vous de la période `du`–`au` (inclus), NON ANNULÉS,
    où AU MOINS UN jeu a été noté : un rendez-vous où personne n'a rien noté
    ne dit pas qu'aucun jeu n'a servi, il ne compte pas.

    Returns:
        {"rendez_vous_notes": n, "rendez_vous_tenus": n (non annulés, passés
         ou du jour, de la période),
         "plus_joues": [{"reference_titre", "nom", "rendez_vous", "dernier"}]
             du plus joué (nombre de rendez-vous où il l'a été),
         "jamais_joues": [{"emplacement": {...}, "nb_jeux": n, "jeux":
             [{"reference_titre", "nom"}]}] : par emplacement de ces
             rendez-vous, les jeux qui y sont rangés aujourd'hui (`nb_jeux`)
             et, parmi eux, ceux qu'aucun n'a notés}
    """
    params = (du.isoformat(), au.isoformat())
    retenus = [l[0] for l in conn.execute(
        "SELECT v.id_rendez_vous FROM rendez_vous v WHERE v.date BETWEEN ? AND ? "
        "AND v.annule = 0 AND EXISTS (SELECT 1 FROM rendez_vous_jeux_joues j "
        "WHERE j.id_rendez_vous = v.id_rendez_vous) ORDER BY v.date, v.id_rendez_vous",
        params)]
    jour = min(au, frequentation.maintenant().date())
    (tenus,) = conn.execute(
        "SELECT COUNT(*) FROM rendez_vous WHERE date BETWEEN ? AND ? AND annule = 0",
        (du.isoformat(), jour.isoformat())).fetchone()
    plus_joues = [dict(l) for l in conn.execute(
        "SELECT t.reference_titre, t.nom, COUNT(DISTINCT j.id_rendez_vous) AS rendez_vous, "
        "MAX(v.date) AS dernier FROM rendez_vous_jeux_joues j "
        "JOIN rendez_vous v ON v.id_rendez_vous = j.id_rendez_vous "
        "JOIN exemplaires x ON x.id_exemplaire = j.id_exemplaire "
        "JOIN titres t ON t.reference_titre = x.reference_titre "
        "WHERE v.date BETWEEN ? AND ? AND v.annule = 0 "
        "GROUP BY t.reference_titre ORDER BY rendez_vous DESC, t.nom COLLATE NOCASE",
        params)]
    for j in plus_joues:
        d = date.fromisoformat(j["dernier"])
        j["dernier_txt"] = f"{'1er' if d.day == 1 else d.day} {rendez_vous.MOIS[d.month]} {d.year}"
    joues = {j["reference_titre"] for j in plus_joues}
    vus_emplacements, jamais = set(), []
    for ident in retenus:
        for e in emplacements(conn, ident):
            if e["id_emplacement"] in vus_emplacements:
                continue
            vus_emplacements.add(e["id_emplacement"])
            ranges = [dict(l) for l in conn.execute(
                "SELECT DISTINCT t.reference_titre, t.nom FROM exemplaires x "
                "JOIN titres t ON t.reference_titre = x.reference_titre "
                f"WHERE x.emplacement_local_id = ? AND {services.condition_au_parc('x')} "
                "ORDER BY t.nom COLLATE NOCASE", (e["id_emplacement"],))]
            jamais.append({"emplacement": e, "nb_jeux": len(ranges),
                           "jeux": [j for j in ranges if j["reference_titre"] not in joues]})
    jamais.sort(key=lambda g: g["emplacement"]["nom"].casefold())
    return {"rendez_vous_notes": len(retenus), "rendez_vous_tenus": tenus,
            "plus_joues": plus_joues, "jamais_joues": jamais}


def phrase_bilan(b: dict) -> str:
    """Ce sur quoi porte la section, dit sans détour."""
    n, t = b["rendez_vous_notes"], b["rendez_vous_tenus"]
    if not n:
        return ("Aucun jeu noté sur la période. Un rendez-vous où rien n'a été noté "
                "ne dit pas qu'aucun jeu n'a servi : il n'entre pas dans cette section.")
    return (f"Sur {n} {pluriel(n, 'rendez-vous', 'rendez-vous')} où des jeux ont été notés"
            f" ({t} {pluriel(t, 'rendez-vous tenu', 'rendez-vous tenus')} sur la période). "
            "Un rendez-vous où rien n'a été noté n'y entre pas : il ne dit pas qu'aucun "
            "jeu n'a servi.")


# ---------------------------------------------------------------------------
# La vue commune, sur la fiche d'un jeu côté bureau
# ---------------------------------------------------------------------------
def vue_commune(conn: sqlite3.Connection, reference_titre: str) -> dict:
    """
    Prêts à l'événement et parties en rendez-vous, côte à côte, pour un jeu.

    - `prets` : tous les prêts de ses boîtes, toutes éditions, selon la règle
      des statistiques (`services.MOTIFS_COMPTES` : ni tournoi, ni démo, ni
      erreur de prêt). La fiche du bureau n'avait aucun chiffre de prêts :
      celui-ci est le premier.
    - `rendez_vous` : le nombre de rendez-vous NON ANNULÉS où l'une de ses
      boîtes a été notée jouée ; `dernier` : la date du dernier (« AAAA-MM-JJ »).
    """
    motifs = ", ".join("?" * len(services.MOTIFS_COMPTES))
    (prets,) = conn.execute(
        f"SELECT COUNT(*) FROM prets p JOIN exemplaires x ON x.id_exemplaire = p.id_exemplaire "
        f"WHERE x.reference_titre = ? AND p.motif IN ({motifs})",
        (reference_titre, *services.MOTIFS_COMPTES)).fetchone()
    ligne = conn.execute(
        "SELECT COUNT(DISTINCT j.id_rendez_vous) AS n, MAX(v.date) AS dernier "
        "FROM rendez_vous_jeux_joues j "
        "JOIN rendez_vous v ON v.id_rendez_vous = j.id_rendez_vous "
        "JOIN exemplaires x ON x.id_exemplaire = j.id_exemplaire "
        "WHERE x.reference_titre = ? AND v.annule = 0", (reference_titre,)).fetchone()
    return {"prets": prets, "rendez_vous": ligne["n"], "dernier": ligne["dernier"],
            "dernier_txt": rendez_vous.libelle_date(ligne["dernier"]) if ligne["dernier"] else None}
