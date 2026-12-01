"""
Socle commun des CRÉNEAUX (docs/conception-creneaux.md) : ce que les tournois
(`services.py`), le programme (`programme.py`) et la migration
(`migration_creneaux.py`) partagent pour lire et écrire la table `creneaux`.

L'ADAPTATEUR DU LOT CRENEAUX-2
------------------------------
Depuis le lot creneaux-2, tournois et éléments de programme vivent dans une
seule table, `creneaux`. Les fonctions publiques de `services.py` et
`programme.py` gardent pourtant leurs signatures et la FORME de ce qu'elles
renvoient (`t.id_tournoi`, `t.nom`, `t.emplacement`, `e.id_element`,
`e.lieu`, `e.jauge`…) : les routes, les gabarits et les modules hors du
sous-paquet n'ont pas bougé. Ce module porte la traduction, en un seul
domicile :

- `TOURNOIS_SQL` et `ELEMENTS_SQL` : deux tables dérivées qui présentent les
  créneaux sous les colonnes d'avant (`FROM {TOURNOIS_SQL} t`) ;
- `ETATS_TOURNOI_VERS_CRENEAU` : l'ancien état d'un tournoi vers le couple
  (`etat`, `etat_tournoi`), dans le sens de l'écriture ; `ETAT_TOURNOI_SQL`
  dans le sens de la lecture ;
- la règle du LIEU : un texte saisi est rattaché au lieu actif de même nom,
  sinon il va dans `lieu_libre` (la migration suit la même règle) ;
- les adresses : un créneau-tournoi s'affiche par `/tournoi/<id>`, un autre
  par `/programme/<id>` ; une ancienne adresse d'élément de programme est
  retrouvée par `ancien_id_element` ;
- la règle de l'INTITULÉ et du JEU (lot creneaux-3, fiche courte) : ce que
  les champs « Jeu » et « Titre » écrivent, et comment ils se pré-remplissent.

Ce module ne lit QUE la base tournois (invariant des trois bases) et n'importe
rien des autres modules du sous-paquet : `services.py`, `programme.py` et
`migration_creneaux.py` l'importent, jamais l'inverse.
"""

from __future__ import annotations

import sqlite3

from app.db import TIMEOUT_ECRITURE_S
from app.tournoi import models

# ---------------------------------------------------------------------------
# États d'un tournoi
# ---------------------------------------------------------------------------
# ÉCRITURE : ancien `tournois.etat` -> (`etat`, `etat_tournoi`) du créneau.
# Établie au lot creneaux-1 (docs/conception-creneaux.md §4.3) : le public ne
# voit jamais un brouillon dans les listes, tout autre état y apparaît.
# `annonce` (lot creneaux-4c, arbitrage 24) : publié, inscriptions pas ouvertes.
# `annule` (lot creneaux-6a, arbitrage 27) n'écrit QUE `etat` : le déroulé reste en
# base (`DEROULE_GARDE`), et le rétablissement s'en sert.
# Cette table est le SEUL domicile de la correspondance : la lecture en découle.
DEROULE_GARDE = None
ETATS_TOURNOI_VERS_CRENEAU = {
    "brouillon": ("brouillon", models.ETAT_TOURNOI_DEFAUT),
    "annonce": ("publie", models.ETAT_TOURNOI_DEFAUT),
    "inscriptions": ("publie", "inscriptions"),
    "lance": ("publie", "lance"),
    "termine": ("publie", "termine"),
    "annule": ("annule", DEROULE_GARDE),
}

# LECTURE : la même table, lue à l'envers. Seul un créneau PUBLIÉ ou ANNULÉ dont
# le déroulé est connu reprend l'état correspondant ; tout le reste se présente
# comme un BROUILLON, masqué du public : `brouillon` avec un déroulé entamé,
# `etat_tournoi` NULL ou inconnu (base retouchée à la main). Masquer plutôt
# qu'exposer.
# REFUSER une écriture ne se décide PAS sur cet état mais sur la colonne `annule`
# de `TOURNOIS_SQL` : un annulé au déroulé illisible se présente en brouillon, et
# ne s'ouvre ni ne se lance pas davantage.
_SQL_DEROULES = ", ".join(f"'{d}'" for d in models.ETATS_TOURNOI_CRENEAU)
ETAT_TOURNOI_SQL = "CASE " + " ".join(
    f"WHEN c.etat = '{etat}' AND c.etat_tournoi IN "
    f"({_SQL_DEROULES if deroule is DEROULE_GARDE else repr(deroule)}) THEN '{avant}'"
    for avant, (etat, deroule) in ETATS_TOURNOI_VERS_CRENEAU.items() if etat != "brouillon"
) + " ELSE 'brouillon' END"

# ---------------------------------------------------------------------------
# Lieu : le nom du lieu rattaché, sinon l'ancien texte libre
# ---------------------------------------------------------------------------
LIEU_SQL = "COALESCE(l.nom, c.lieu_libre)"
_JOINTURE_LIEU = "LEFT JOIN lieux_creneaux l ON l.id_lieu = c.id_lieu"

# ---------------------------------------------------------------------------
# Les créneaux sous les colonnes d'avant
# ---------------------------------------------------------------------------
# Mêmes noms et même ordre que l'ancienne table `tournois` : `nom` lit
# `intitule`, `nb_places` lit `joueurs_max`, `emplacement` le lieu.
#
# Un ANNULÉ QUE LE PUBLIC N'A JAMAIS VU : un import peut annuler un brouillon. Les
# deux colonnes d'état ne le distinguent plus d'un annoncé annulé, d'où
# `jamais_public`, posée (à 0 ou 1) par CHAQUE écriture qui annule, et lue ici
# seulement si le créneau est annulé. Masqué du public, il se rétablit en brouillon.
MASQUE_SQL = "(c.etat = 'annule' AND c.jamais_public = 1)"

TOURNOIS_SQL = f"""(
    SELECT c.id_creneau AS id_tournoi, c.intitule AS nom, c.jeu, c.age,
           c.date_heure, c.duree_min, c.joueurs_max AS nb_places,
           {LIEU_SQL} AS emplacement, c.inscription_en_ligne,
           {ETAT_TOURNOI_SQL} AS etat, c.etat = 'annule' AS annule, {MASQUE_SQL} AS masque, c.mode_scoring, c.nb_rondes, c.bo3,
           c.par_equipes, c.taille_equipe, c.restriction_nombre, c.date_creation
    FROM creneaux c {_JOINTURE_LIEU}
    WHERE c.est_tournoi = 1
)"""

# Mêmes noms que l'ancienne table `programme` : `lieu` lit le lieu, `jauge`
# lit `joueurs_max`. `public_vise`, ancien texte libre que rien ne lisait plus
# depuis la liste des publics, n'est pas repris.
ELEMENTS_SQL = f"""(
    SELECT c.id_creneau AS id_element, c.intitule, c.description, c.id_type,
           c.date_heure, c.duree_min, {LIEU_SQL} AS lieu,
           c.joueurs_max AS jauge, c.etat, {MASQUE_SQL} AS masque, c.date_creation
    FROM creneaux c {_JOINTURE_LIEU}
    WHERE c.est_tournoi = 0
)"""


# ---------------------------------------------------------------------------
# Ce que les LISTES publiques montrent (frises, « ça commence bientôt », vues)
# ---------------------------------------------------------------------------
# Un seul domicile (lot creneaux-5) : sur TOURNOIS_SQL sous l'alias `t`, sur
# ELEMENTS_SQL sous l'alias `p`. Un créneau annulé n'est dans aucune des deux : il
# reste lisible à son adresse, et barré sur l'écran de salle.
ETATS_TOURNOI_NON_LISTES = ("brouillon", "annule")
TOURNOI_PUBLIC_SQL = f"t.etat NOT IN {ETATS_TOURNOI_NON_LISTES!r}"
ELEMENT_PUBLIC_SQL = "p.etat = 'publie'"


def filtre_type_public(colonne_id: str, id_type: int | None,
                       id_public: int | None) -> tuple[str, list[int]]:
    """Conditions SQL et paramètres d'un filtre par type et par public (`colonne_id` : code)."""
    sql, params = "", []
    if id_type is not None:
        sql += (" AND EXISTS (SELECT 1 FROM creneaux f"
                f" WHERE f.id_creneau = {colonne_id} AND f.id_type = ?)")
        params.append(id_type)
    if id_public is not None:
        sql += (" AND EXISTS (SELECT 1 FROM creneaux_publics f"
                f" WHERE f.id_creneau = {colonne_id} AND f.id_public = ?)")
        params.append(id_public)
    return sql, params


# ---------------------------------------------------------------------------
# Règle du lieu : rattacher un texte au lieu de même nom
# ---------------------------------------------------------------------------
def cle_nom_lieu(texte: str | None) -> str:
    """
    Clé de comparaison d'un nom de lieu : espaces réduits, casse ignorée
    (« Scène » et « scène  » donnent la même clé). Chaîne vide si rien.
    Un seul domicile pour la règle : les suggestions de la page des lieux, la
    migration vers les créneaux et l'écriture d'un tournoi ou d'un élément
    rapprochent un texte d'un lieu avec elle.
    """
    return " ".join((texte or "").split()).casefold()


def lieux_actifs(conn: sqlite3.Connection) -> dict[str, int]:
    """Clé de nom -> id_lieu des lieux ACTIFS ; à nom égal, le premier dans l'ordre."""
    lieux: dict[str, int] = {}
    for r in conn.execute(
        "SELECT id_lieu, nom FROM lieux_creneaux WHERE actif = 1 ORDER BY ordre, id_lieu"
    ):
        lieux.setdefault(cle_nom_lieu(r[1]), r[0])
    return lieux


def rattacher_lieu(texte: str | None, lieux: dict[str, int]) -> tuple[int | None, str | None]:
    """
    `(id_lieu, lieu_libre)` pour un texte de lieu : le lieu ACTIF de même nom
    (voir `cle_nom_lieu`), sinon le texte, espaces réduits, dans `lieu_libre`.
    `(None, None)` si le texte est vide. Un lieu archivé n'est pas proposé à
    la saisie : un texte égal à son nom reste libre (même règle qu'à la
    migration, CR creneaux-1 § 4.7).
    """
    cle = cle_nom_lieu(texte)
    if not cle:
        return None, None
    if cle in lieux:
        return lieux[cle], None
    return None, " ".join(texte.split())


def lieu_saisi(conn: sqlite3.Connection, texte: str | None) -> tuple[int | None, str | None]:
    """`rattacher_lieu` contre les lieux actifs du moment (écriture d'un créneau)."""
    return rattacher_lieu(texte, lieux_actifs(conn))


# ---------------------------------------------------------------------------
# Intitulé et jeu : ce qu'on lit en grand (lot creneaux-3, fiche courte)
# ---------------------------------------------------------------------------
# La fiche courte a deux champs, « Jeu » et « Titre (facultatif) » ; le
# créneau garde deux colonnes, `intitule` (ce que TOUTES les listes publiques
# affichent en grand : `t.nom` d'un tournoi, `e.intitule` d'un élément) et
# `jeu` (texte, montré en plus seulement s'il diffère de l'intitulé).
#
# ÉCRITURE : `intitule` = le titre s'il est saisi, sinon le jeu ; `jeu` = le
# jeu saisi, ou NULL. C'est exactement ce que faisait l'ancien formulaire
# de tournoi (jeu + titre spécifique), et l'ancien élément de programme n'avait
# que son intitulé, sans jeu : saisi dans « Titre », il donne le même
# `intitule` et le même `jeu` NULL. Les listes publiques affichent donc, à
# valeurs égales, exactement ce qu'elles affichaient.
#
# LECTURE pour pré-remplir la fiche : un jeu renseigné va dans « Jeu », et le
# titre n'est rempli que s'il diffère du jeu. Sans jeu (élément d'avant la
# fiche, tournoi d'avant le champ « Nom du jeu », animation sans jeu),
# l'intitulé va dans « Titre », quel que soit le genre : réenregistrer sans
# rien toucher redonne le même `intitule` et le même `jeu` NULL, et cocher ou
# décocher « C'est un tournoi » ne déplace pas le texte d'un champ à l'autre.
def intitule_et_jeu(jeu: str | None, titre: str | None) -> tuple[str, str | None]:
    """`(intitule, jeu)` à écrire depuis les champs « Jeu » et « Titre » (voir plus haut)."""
    jeu_net = (jeu or "").strip()
    return (titre or "").strip() or jeu_net, jeu_net or None


def champs_jeu_et_titre(intitule: str | None, jeu: str | None) -> tuple[str, str]:
    """`(Jeu, Titre)` pour pré-remplir la fiche d'un créneau enregistré (voir plus haut)."""
    jeu_net = (jeu or "").strip()
    intitule_net = (intitule or "").strip()
    if not jeu_net:
        return "", intitule_net
    return jeu_net, ("" if intitule_net == jeu_net else intitule_net)


# ---------------------------------------------------------------------------
# Effacer un nom : le journal d'écriture aussi
# ---------------------------------------------------------------------------
# Au plus une demi-seconde : un lecteur en cours ne doit pas bloquer le geste.
_ATTENTE_JOURNAL_MS = 500


def vider_le_journal_d_ecriture(conn: sqlite3.Connection) -> bool:
    """
    Verse le journal d'écriture (WAL) dans la base et le tronque : sans cela, un nom
    effacé y reste lisible tant qu'une autre connexion tient la base ouverte. À appeler
    APRÈS le commit. Ne lève jamais et n'attend pas longtemps : faux si un lecteur en
    cours l'a empêché (la fermeture de la dernière connexion s'en chargera).
    """
    try:
        conn.execute(f"PRAGMA busy_timeout = {_ATTENTE_JOURNAL_MS}")
        occupe = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
    except sqlite3.OperationalError:
        occupe = 1
    finally:
        conn.execute(f"PRAGMA busy_timeout = {int(TIMEOUT_ECRITURE_S * 1000)}")
    return not occupe


# ---------------------------------------------------------------------------
# Adresses : quel genre de créneau, et les anciennes adresses du programme
# ---------------------------------------------------------------------------
def genre(conn: sqlite3.Connection, id_creneau: int) -> str | None:
    """`"tournoi"`, `"programme"`, ou None si aucun créneau ne porte cet identifiant."""
    ligne = conn.execute(
        "SELECT est_tournoi FROM creneaux WHERE id_creneau = ?", (id_creneau,)
    ).fetchone()
    if ligne is None:
        return None
    return "tournoi" if ligne[0] else "programme"


def depuis_ancien_element(conn: sqlite3.Connection, ancien_id: int) -> int | None:
    """
    Identifiant du créneau issu de l'ancien élément de programme `ancien_id`,
    ou None. La migration porte la séquence des créneaux au-delà de tout
    ancien identifiant : un créneau créé depuis n'a jamais l'identifiant d'un
    ancien élément, et une ancienne adresse `/programme/<n>` désigne donc sans
    ambiguïté l'ancien élément `n`.
    """
    ligne = conn.execute(
        "SELECT id_creneau FROM creneaux WHERE ancien_id_element = ?", (ancien_id,)
    ).fetchone()
    return ligne[0] if ligne else None


def id_uid(conn: sqlite3.Connection, id_creneau: int) -> int:
    """
    Identifiant à mettre dans l'`UID` d'un `.ics` : l'ancien identifiant
    (tournoi ou élément) quand le créneau en a un, sinon le sien. Un abonné
    à l'agenda d'avant la migration ne voit pas l'événement en double.
    """
    ligne = conn.execute(
        "SELECT COALESCE(ancien_id_tournoi, ancien_id_element, id_creneau) "
        "FROM creneaux WHERE id_creneau = ?", (id_creneau,)
    ).fetchone()
    return ligne[0] if ligne else id_creneau


def redirection(conn: sqlite3.Connection, demande: str, id_demande: int,
                suffixe: str = "") -> str | None:
    """
    L'adresse vers laquelle rediriger (301) une adresse publique qui ne
    désigne pas le bon genre de créneau, ou None s'il n'y a rien à faire
    (bonne adresse, ou identifiant inconnu : la route répond alors comme
    avant).

    Args:
        demande: `"tournoi"` pour `/tournoi/<n>…`, `"programme"` pour
            `/programme/<n>…`.
        suffixe: la fin de l'adresse à garder (`"/agenda.ics"`).

    Règles (lot creneaux-2) :
    - `/programme/<n>` : si `n` est l'ancien identifiant d'un élément de
      programme, vers l'adresse de son créneau ; sinon le créneau `n` ;
    - un créneau-tournoi s'affiche par `/tournoi/<id>`, un autre par
      `/programme/<id>` : une adresse de l'autre genre y renvoie.
    """
    cible = id_demande
    if demande == "programme":
        ancien = depuis_ancien_element(conn, id_demande)
        if ancien is not None:
            cible = ancien
    vrai_genre = genre(conn, cible)
    if vrai_genre is None or (vrai_genre == demande and cible == id_demande):
        return None
    return f"/{vrai_genre}/{cible}{suffixe}"
