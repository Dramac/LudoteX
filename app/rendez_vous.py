"""
Rendez-vous hors événement — lieux, rendez-vous réguliers, rendez-vous datés
(série soirees, lot 1 ; conception : `docs/conception-rendez-vous.md`).

Hors de l'événement annuel, l'association tient des rendez-vous réguliers
dans quelques lieux fixes (« Le Bar du Coin » chaque mardi, « La
Médiathèque » le 2e vendredi du mois…), en déplace parfois un, en annule, et
intervient ponctuellement à l'extérieur. Aucun jeu n'y est prêté.

TROIS OBJETS (tables dans `app/models.py`)
------------------------------------------
- le **lieu** : liste tenue par le bureau, reliée à un emplacement de
  rangement (où sont les jeux sur place) ;
- le **rendez-vous régulier** : une identité (nom, lieu, horaire, type) dont
  la règle — chaque semaine, ou n-ième jour du mois — PROPOSE des dates ;
- le **rendez-vous** : une occurrence datée, créée à l'avance ou ajoutée à la
  main, que le bureau retouche une à une (déplacer, annuler, rétablir).

CRÉER À L'AVANCE (`preparer`)
-----------------------------
Trois mois glissants, sans geste du bureau : `preparer` est appelée à
l'affichage de la page publique et des écrans du bureau. Elle ne lit qu'un
réglage (`CLE_HORIZON`) quand l'horizon est déjà couvert, et n'écrit sinon
que les jours qui manquent, sous `services.transaction`. Pas de minuteur
systemd : ce serait un geste serveur de plus qu'`update.sh`, donc une version
MAJEURE, pour un besoin qu'un appel paresseux couvre.

La clé d'idempotence est `(id_regulier, date_prevue)`, jamais la date réelle
(voir `models.SCHEMA_RENDEZ_VOUS`) : un rendez-vous déplacé ne revient pas à
sa date d'origine.

Changer la règle d'un régulier, ou l'archiver, retire ses rendez-vous
FUTURS (à partir de demain) qui ne sont pas retouchés, puis recrée ce que la
nouvelle règle propose. Les rendez-vous passés, celui du jour et les
retouchés ne bougent jamais.

INVARIANTS
----------
- Tout vit dans la base de PRÊT ; rien ici n'importe `app.tournoi` ni
  `app.planning`, ni ne lit une autre base.
- Aucune journalisation ici : seules les routes journalisent.
- Rien ne refuse brutalement : une saisie refusée lève `SaisieRefusee`, qui
  porte une phrase par champ ; la route réaffiche le formulaire rempli.
- Aucune donnée personnelle : tout ce qui s'écrit ici est publié par le bureau.
"""

from __future__ import annotations

import calendar
import re
import sqlite3
from datetime import date, datetime, time, timedelta
from urllib.parse import quote_plus

from app import services
from app.config import DOMAINE_UID_ICS, NOM_ASSOCIATION
from app.services import FUSEAU_LOCAL, FUSEAU_UTC

# ---------------------------------------------------------------------------
# Vocabulaire (docs/vocabulaire.md)
# ---------------------------------------------------------------------------
TYPES = {
    "soiree": "Soirée",
    "intervention": "Intervention",
    "evenement_exterieur": "Événement extérieur",
}
TYPE_DEFAUT = "soiree"

REGLES = {
    "chaque_semaine": "Chaque semaine",
    "nieme_du_mois": "Un jour du mois",
}

# Les jours, du lundi (0) au dimanche (6), comme `date.weekday()`. Recopiés et
# non importés de `app.tournoi.grille` : ce module ne doit rien importer
# d'une autre base, même une simple liste.
JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
MOIS = ("", "janvier", "février", "mars", "avril", "mai", "juin", "juillet",
        "août", "septembre", "octobre", "novembre", "décembre")
# Abréviations du pavé de date de la page publique (lot agenda-2), d'après
# l'usage typographique français. Le pavé est masqué aux lecteurs d'écran :
# la date y est déjà dite en toutes lettres (`libelle_date`).
JOURS_ABREGES = ("lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim.")
MOIS_ABREGES = ("", "janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.",
                "août", "sept.", "oct.", "nov.", "déc.")

# Rang dans le mois. « 5e » n'existe pas tous les mois : seul « dernier » est
# proposé au-delà du 4e.
RANG_DERNIER = -1
RANGS = {1: "1er", 2: "2e", 3: "3e", 4: "4e", RANG_DERNIER: "dernier"}

# Horizon de création : trois mois glissants (arbitrage 15 de Simon).
HORIZON_MOIS = 3
# Réglage de `parametres` : le dernier jour déjà couvert par `preparer`.
CLE_HORIZON = "rendez_vous_prepare_jusqu_au"

LONGUEUR_NOM = 80
LONGUEUR_ADRESSE = 200
LONGUEUR_MOTIF = 120


class SaisieRefusee(ValueError):
    """Une saisie du bureau refusée : `erreurs` = {champ: phrase}."""

    def __init__(self, erreurs: dict[str, str]):
        self.erreurs = erreurs
        super().__init__("; ".join(erreurs.values()))


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------
def aujourd_hui() -> date:
    """Le jour LOCAL courant (Europe/Paris), pas le jour UTC."""
    return datetime.now(FUSEAU_LOCAL).date()


def ajouter_mois(jour: date, n: int) -> date:
    """`jour` + n mois, ramené au dernier jour du mois si besoin (31/01 + 1 → 28 ou 29/02)."""
    mois0 = jour.month - 1 + n
    annee, mois = jour.year + mois0 // 12, mois0 % 12 + 1
    return date(annee, mois, min(jour.day, calendar.monthrange(annee, mois)[1]))


def horizon(depuis: date) -> date:
    """Le dernier jour créé à l'avance quand on est le jour `depuis`."""
    return ajouter_mois(depuis, HORIZON_MOIS)


def nieme_du_mois(annee: int, mois: int, rang: int, jour_semaine: int) -> date:
    """
    Le `rang`-ième `jour_semaine` du mois (rang 1 à 4), ou le dernier
    (`RANG_DERNIER`). Les rangs 1 à 4 existent toujours : le 4e tombe au plus
    tard le 28.
    """
    if rang == RANG_DERNIER:
        dernier = date(annee, mois, calendar.monthrange(annee, mois)[1])
        return dernier - timedelta(days=(dernier.weekday() - jour_semaine) % 7)
    premier = date(annee, mois, 1)
    return premier + timedelta(days=(jour_semaine - premier.weekday()) % 7 + 7 * (rang - 1))


def dates_proposees(regulier, debut: date, fin: date) -> list[date]:
    """Les dates que la règle d'un régulier propose entre `debut` et `fin`, inclus."""
    if fin < debut:
        return []
    js = regulier["jour_semaine"]
    if regulier["regle"] == "chaque_semaine":
        jour = debut + timedelta(days=(js - debut.weekday()) % 7)
        dates = []
        while jour <= fin:
            dates.append(jour)
            jour += timedelta(days=7)
        return dates
    dates = []
    annee, mois = debut.year, debut.month
    while (annee, mois) <= (fin.year, fin.month):
        jour = nieme_du_mois(annee, mois, regulier["rang"], js)
        if debut <= jour <= fin:
            dates.append(jour)
        annee, mois = (annee + 1, 1) if mois == 12 else (annee, mois + 1)
    return dates


def libelle_regle(regulier) -> str:
    """« Chaque mardi », « Le 1er jeudi du mois », « Le dernier vendredi du mois »."""
    jour = JOURS[regulier["jour_semaine"]]
    if regulier["regle"] == "chaque_semaine":
        return f"Chaque {jour}"
    return f"Le {RANGS.get(regulier['rang'], '?')} {jour} du mois"


def libelle_date(iso: str) -> str:
    """'2026-12-01' → « mardi 1er décembre 2026 »."""
    d = date.fromisoformat(iso)
    jour = "1er" if d.day == 1 else str(d.day)
    return f"{JOURS[d.weekday()]} {jour} {MOIS[d.month]} {d.year}"


def pave_date(iso: str) -> dict:
    """'2026-12-15' → {"jour": "mar.", "numero": "15", "mois": "déc."} (pavé de date)."""
    d = date.fromisoformat(iso)
    return {"jour": JOURS_ABREGES[d.weekday()], "numero": str(d.day),
            "mois": MOIS_ABREGES[d.month]}


def libelle_mois(iso: str) -> str:
    """'2026-12-01' → « Décembre 2026 »."""
    d = date.fromisoformat(iso)
    return f"{MOIS[d.month].capitalize()} {d.year}"


# Lien de l'adresse d'un lieu vers la carte (lot agenda-6, choix de Simon :
# Google Maps). Une URL de recherche documentée, sans clé ni appel du
# serveur : c'est le VISITEUR qui suit le lien, s'il le veut ; sur téléphone,
# il ouvre l'application de carte.
URL_CARTE = "https://www.google.com/maps/search/?api=1&query="


def url_carte(nom: str | None, adresse: str | None) -> str | None:
    """
    L'adresse de la carte d'un lieu : `URL_CARTE` + « <nom>, <adresse> »,
    encodé par `quote_plus` (accents, apostrophe, `&`, espaces). None sans
    adresse : le nom seul ne situe pas assez un lieu pour une recherche, la
    page affiche alors le nom sans lien. Domicile UNIQUE : le gabarit ne
    concatène jamais l'URL lui-même.
    """
    adresse = " ".join((adresse or "").split())
    if not adresse:
        return None
    nom = " ".join((nom or "").split())
    return URL_CARTE + quote_plus(f"{nom}, {adresse}" if nom else adresse)


def libelle_heures(debut: str, fin: str) -> str:
    """« 20h – 23h30 », et « (le lendemain) » quand la fin passe minuit."""
    suite = " (le lendemain)" if fin <= debut else ""
    return f"{services.format_plage(debut, fin)}{suite}"


def libelle_frequentation(presents: int | None, premieres: int | None) -> str:
    """
    « 7 présents, dont 2 premières venues » ; « Pas encore compté » quand
    `presents` est NULL — jamais « 0 présent » pour un rendez-vous qu'on n'a
    pas compté (série soirees, lot 2 ; `app/frequentation.py`).
    """
    if presents is None:
        return "Pas encore compté"
    premieres = premieres or 0
    return (f"{presents} {services.pluriel(presents, 'présent', 'présents')}, dont "
            f"{premieres} {services.pluriel(premieres, 'première venue', 'premières venues')}")


def instants(rdv) -> tuple[datetime, datetime]:
    """
    Début et fin, en datetimes AWARE (heure locale) : la fin passe au
    lendemain quand elle n'est pas après le début. Le passage à l'heure
    d'été est porté par `FUSEAU_LOCAL` : 20 h reste 20 h, l'UTC change.
    """
    jour = date.fromisoformat(rdv["date"])
    debut = datetime.combine(jour, time.fromisoformat(rdv["heure_debut"]), FUSEAU_LOCAL)
    fin = datetime.combine(jour, time.fromisoformat(rdv["heure_fin"]), FUSEAU_LOCAL)
    if fin <= debut:
        fin += timedelta(days=1)
    return debut, fin


# ---------------------------------------------------------------------------
# Validation des saisies (une phrase par champ, jamais d'erreur brute)
# ---------------------------------------------------------------------------
_HEURE = re.compile(r"^\d{1,2}[:h]\d{2}$")


def _texte(valeur: str | None, longueur: int) -> str:
    return " ".join((valeur or "").split())[:longueur]


def lire_heure(valeur: str | None) -> str | None:
    """'20:00', '20h00', '9:30' → 'HH:MM' ; None si illisible."""
    v = (valeur or "").strip().lower()
    if not _HEURE.match(v):
        return None
    hh, mm = re.split(r"[:h]", v)
    if int(hh) > 23 or int(mm) > 59:
        return None
    return f"{int(hh):02d}:{mm}"


# Le choix d'une heure des formulaires du bureau (lot agenda-4) : un quart
# d'heure. Safari sur iPhone ignore `step` dans son sélecteur d'heure : seule
# une liste de quarts d'heure (`_rdv_heure.html`) fait gagner du temps au
# téléphone. Le SERVEUR, lui, accepte toujours toute heure valide
# (`lire_heure`) : une heure d'avant le lot reste lisible et enregistrable.
PAS_HEURE_MINUTES = 15


def heures_proposees(valeur: str | None) -> list[dict]:
    """
    Les heures d'une liste de choix : les 96 quarts d'heure de 00:00 à 23:45,
    [{"valeur": "20:30", "choisie": bool}]. `valeur` (la saisie, ou la valeur
    en base) est choisie ; si elle n'est pas un quart d'heure (20:10, saisie
    avant le lot), elle est AJOUTÉE à sa place et choisie : elle reste
    proposée et s'enregistre telle quelle (ne jamais bloquer). Valeur vide
    ou illisible : aucune n'est choisie (le gabarit ouvre alors sur « — »).
    """
    choisie = lire_heure(valeur)
    heures = [f"{m // 60:02d}:{m % 60:02d}" for m in range(0, 24 * 60, PAS_HEURE_MINUTES)]
    if choisie and choisie not in heures:
        heures = sorted([*heures, choisie])
    return [{"valeur": h, "choisie": h == choisie} for h in heures]


def lire_date(valeur: str | None) -> str | None:
    """'AAAA-MM-JJ' (champ `type=date`) → la même chaîne ; None si illisible."""
    try:
        return date.fromisoformat((valeur or "").strip()).isoformat()
    except ValueError:
        return None


def _valider_horaire(erreurs: dict, heure_debut, heure_fin) -> tuple[str | None, str | None]:
    debut, fin = lire_heure(heure_debut), lire_heure(heure_fin)
    if debut is None:
        erreurs["heure_debut"] = "Indiquez l'heure de début (par exemple 20h)."
    if fin is None:
        erreurs["heure_fin"] = "Indiquez l'heure de fin (par exemple 23h)."
    if debut and fin and debut == fin:
        erreurs["heure_fin"] = ("L'heure de fin doit différer de l'heure de début. "
                                "Une fin plus tôt que le début veut dire le lendemain.")
    return debut, fin


def _valider_lieu(conn, erreurs: dict, id_lieu, *, garder: int | None = None) -> int | None:
    """
    Un lieu ACTIF, ou celui que la ligne porte déjà (`garder`) même archivé :
    un lieu archivé entre-temps ne bloque pas la modification des heures.
    """
    try:
        ident = int(id_lieu)
    except (TypeError, ValueError):
        ident = None
    lieu = lire_lieu(conn, ident) if ident else None
    if lieu is None or (not lieu["actif"] and ident != garder):
        erreurs["id_lieu"] = ("Ce lieu n'est plus proposé (il a été archivé ou "
                              "supprimé entre-temps) : choisissez-en un autre."
                              if ident else "Choisissez un lieu.")
        return None
    return ident


def _valider_type(erreurs: dict, type_) -> str | None:
    if type_ not in TYPES:
        erreurs["type"] = "Choisissez un type."
        return None
    return type_


# ---------------------------------------------------------------------------
# Lieux
# ---------------------------------------------------------------------------
def lister_lieux(conn: sqlite3.Connection, *, actifs_seulement: bool = False) -> list[dict]:
    """Les lieux triés, avec le nom de leur emplacement de rangement (actif ou archivé)."""
    lignes = conn.execute(
        "SELECT l.*, e.nom AS emplacement_nom, e.actif AS emplacement_actif "
        "FROM lieux_rendez_vous l "
        "LEFT JOIN emplacements_rangement e ON e.id_emplacement = l.id_emplacement "
        + ("WHERE l.actif = 1 " if actifs_seulement else "")
        + "ORDER BY l.ordre, l.nom COLLATE NOCASE").fetchall()
    return [dict(l) for l in lignes]


def lire_lieu(conn: sqlite3.Connection, id_lieu: int | None):
    if id_lieu is None:
        return None
    return conn.execute("SELECT * FROM lieux_rendez_vous WHERE id_lieu = ?",
                        (id_lieu,)).fetchone()


def _valider_emplacement(conn, erreurs: dict, id_emplacement, garder=None) -> int | None:
    """'' = aucun ; un emplacement ACTIF, ou celui déjà relié même archivé."""
    v = (str(id_emplacement or "")).strip()
    if not v:
        return None
    ligne = services.get_emplacement_rangement(conn, int(v)) if v.isdigit() else None
    if ligne is None or (not ligne["actif"] and int(v) != garder):
        erreurs["id_emplacement"] = ("Cet emplacement n'est plus proposé : choisissez-en "
                                     "un autre, ou « Aucun ».")
        return None
    return int(v)


def creer_lieu(conn: sqlite3.Connection, nom, adresse=None, id_emplacement=None) -> int:
    """Ajoute un lieu en fin de liste. Lève `SaisieRefusee` (nom vide, emplacement disparu)."""
    erreurs: dict[str, str] = {}
    nom = _texte(nom, LONGUEUR_NOM)
    if not nom:
        erreurs["nom"] = "Indiquez le nom du lieu."
    emplacement = _valider_emplacement(conn, erreurs, id_emplacement)
    if erreurs:
        raise SaisieRefusee(erreurs)
    with services.transaction(conn):
        (ordre,) = conn.execute(
            "SELECT COALESCE(MAX(ordre), -1) + 1 FROM lieux_rendez_vous").fetchone()
        cur = conn.execute(
            "INSERT INTO lieux_rendez_vous (nom, adresse, ordre, id_emplacement) "
            "VALUES (?, ?, ?, ?)",
            (nom, _texte(adresse, LONGUEUR_ADRESSE) or None, ordre, emplacement))
    return cur.lastrowid


def modifier_lieu(conn: sqlite3.Connection, id_lieu: int, nom, adresse, id_emplacement) -> bool:
    """Nom, adresse, emplacement. False si le lieu n'existe plus. Lève `SaisieRefusee`."""
    lieu = lire_lieu(conn, id_lieu)
    if lieu is None:
        return False
    erreurs: dict[str, str] = {}
    nom = _texte(nom, LONGUEUR_NOM)
    if not nom:
        erreurs["nom"] = "Indiquez le nom du lieu."
    emplacement = _valider_emplacement(conn, erreurs, id_emplacement,
                                       garder=lieu["id_emplacement"])
    if erreurs:
        raise SaisieRefusee(erreurs)
    with services.transaction(conn):
        conn.execute(
            "UPDATE lieux_rendez_vous SET nom = ?, adresse = ?, id_emplacement = ? "
            "WHERE id_lieu = ?",
            (nom, _texte(adresse, LONGUEUR_ADRESSE) or None, emplacement, id_lieu))
    return True


def changer_actif_lieu(conn: sqlite3.Connection, id_lieu: int, actif: bool) -> bool:
    """Archiver (retrait doux) ou réactiver. False si rien n'a changé."""
    with services.transaction(conn):
        cur = conn.execute(
            "UPDATE lieux_rendez_vous SET actif = ? WHERE id_lieu = ? AND actif <> ?",
            (int(actif), id_lieu, int(actif)))
    return cur.rowcount > 0


def deplacer_lieu(conn: sqlite3.Connection, id_lieu: int, sens: str) -> None:
    """Échange avec le voisin dans la liste triée (patron des emplacements)."""
    with services.transaction(conn):
        lignes = conn.execute(
            "SELECT id_lieu, ordre FROM lieux_rendez_vous "
            "ORDER BY ordre, nom COLLATE NOCASE").fetchall()
        ids = [l["id_lieu"] for l in lignes]
        if id_lieu not in ids:
            return
        i = ids.index(id_lieu)
        j = i - 1 if sens == "haut" else i + 1
        if not 0 <= j < len(ids):
            return
        # Positions réécrites 0..n : robuste même si deux lignes partagent un ordre.
        ids[i], ids[j] = ids[j], ids[i]
        for rang, ident in enumerate(ids):
            conn.execute("UPDATE lieux_rendez_vous SET ordre = ? WHERE id_lieu = ?",
                         (rang, ident))


# ---------------------------------------------------------------------------
# Rendez-vous réguliers
# ---------------------------------------------------------------------------
def lister_reguliers(conn: sqlite3.Connection) -> list[dict]:
    lignes = conn.execute(
        "SELECT r.*, l.nom AS lieu_nom, l.actif AS lieu_actif "
        "FROM rendez_vous_reguliers r JOIN lieux_rendez_vous l ON l.id_lieu = r.id_lieu "
        "ORDER BY r.actif DESC, r.nom COLLATE NOCASE").fetchall()
    return [dict(l, regle_txt=libelle_regle(l), type_txt=TYPES[l["type"]],
                 heures_txt=libelle_heures(l["heure_debut"], l["heure_fin"]))
            for l in lignes]


def lire_regulier(conn: sqlite3.Connection, id_regulier: int):
    return conn.execute("SELECT * FROM rendez_vous_reguliers WHERE id_regulier = ?",
                        (id_regulier,)).fetchone()


def valider_regulier(conn, saisie: dict, *, garder_lieu: int | None = None) -> dict:
    """
    Contrôle un formulaire de régulier et renvoie les colonnes à écrire.
    Lève `SaisieRefusee`. `saisie` porte les champs du formulaire, en texte.
    """
    erreurs: dict[str, str] = {}
    nom = _texte(saisie.get("nom"), LONGUEUR_NOM)
    if not nom:
        erreurs["nom"] = "Indiquez le nom du rendez-vous régulier."
    id_lieu = _valider_lieu(conn, erreurs, saisie.get("id_lieu"), garder=garder_lieu)
    type_ = _valider_type(erreurs, saisie.get("type"))
    debut, fin = _valider_horaire(erreurs, saisie.get("heure_debut"), saisie.get("heure_fin"))
    regle = saisie.get("regle")
    if regle not in REGLES:
        erreurs["regle"] = "Choisissez « Chaque semaine » ou « Un jour du mois »."
    js = saisie.get("jour_semaine")
    js = int(js) if str(js).isdigit() and int(js) <= 6 else None
    if js is None:
        erreurs["jour_semaine"] = "Choisissez le jour de la semaine."
    rang = None
    if regle == "nieme_du_mois":
        try:
            rang = int(saisie.get("rang"))
        except (TypeError, ValueError):
            rang = None
        if rang not in RANGS:
            erreurs["rang"] = "Choisissez lequel dans le mois (1er, 2e, 3e, 4e ou dernier)."
            rang = None
    if erreurs:
        raise SaisieRefusee(erreurs)
    return {"nom": nom, "id_lieu": id_lieu, "type": type_, "heure_debut": debut,
            "heure_fin": fin, "regle": regle, "jour_semaine": js, "rang": rang,
            "annonce_publique": 1 if saisie.get("annonce_publique") else 0}


_COLONNES_REGULIER = ("nom", "id_lieu", "type", "heure_debut", "heure_fin", "regle",
                      "jour_semaine", "rang", "annonce_publique")
# Ce qui change les rendez-vous à venir : un renommage n'en fait pas partie
# (le nom n'est pas copié dans les rendez-vous, il est lu à l'affichage).
_COLONNES_QUI_RECREENT = ("id_lieu", "type", "heure_debut", "heure_fin", "regle",
                          "jour_semaine", "rang", "annonce_publique")


def creer_regulier(conn: sqlite3.Connection, saisie: dict, *,
                   jour: date | None = None) -> tuple[int, int]:
    """Crée le régulier et ses rendez-vous jusqu'à l'horizon. `(id, nombre créé)`."""
    valeurs = valider_regulier(conn, saisie)
    jour = jour or aujourd_hui()
    with services.transaction(conn):
        fin = _completer(conn, jour)        # les autres d'abord, puis celui-ci
        cur = conn.execute(
            f"INSERT INTO rendez_vous_reguliers ({', '.join(_COLONNES_REGULIER)}) "
            f"VALUES ({', '.join('?' * len(_COLONNES_REGULIER))})",
            tuple(valeurs[c] for c in _COLONNES_REGULIER))
        ident = cur.lastrowid
        crees = _creer_occurrences(conn, lire_regulier(conn, ident), jour, fin)
    return ident, crees


def modifier_regulier(conn: sqlite3.Connection, id_regulier: int, saisie: dict, *,
                      jour: date | None = None) -> dict | None:
    """
    Modifie un régulier. Si la règle, l'horaire, le lieu, le type ou l'annonce
    changent, ses rendez-vous FUTURS non retouchés sont recréés. None si le
    régulier n'existe plus ; sinon `{"change": bool, "retires": n, "crees": n}`.
    """
    actuel = lire_regulier(conn, id_regulier)
    if actuel is None:
        return None
    valeurs = valider_regulier(conn, saisie, garder_lieu=actuel["id_lieu"])
    change = any(valeurs[c] != actuel[c] for c in _COLONNES_REGULIER)
    recreer = any(valeurs[c] != actuel[c] for c in _COLONNES_QUI_RECREENT)
    bilan = {"change": change, "retires": 0, "crees": 0}
    if not change:
        return bilan
    jour = jour or aujourd_hui()
    with services.transaction(conn):
        fin = _completer(conn, jour)        # avec l'ancienne règle : le retrait suit
        conn.execute(
            f"UPDATE rendez_vous_reguliers SET {', '.join(c + ' = ?' for c in _COLONNES_REGULIER)} "
            "WHERE id_regulier = ?",
            tuple(valeurs[c] for c in _COLONNES_REGULIER) + (id_regulier,))
        if recreer and actuel["actif"]:
            bilan["retires"] = _retirer_futurs(conn, id_regulier, jour)
            bilan["crees"] = _creer_occurrences(conn, lire_regulier(conn, id_regulier),
                                                jour, fin)
    return bilan


def changer_actif_regulier(conn: sqlite3.Connection, id_regulier: int, actif: bool, *,
                           jour: date | None = None) -> int | None:
    """
    Archiver : ses rendez-vous futurs non retouchés sont retirés, plus rien
    n'est créé. Réactiver : ils sont recréés jusqu'à l'horizon. Renvoie le
    nombre de rendez-vous retirés ou créés, None si rien n'a changé.
    """
    jour = jour or aujourd_hui()
    with services.transaction(conn):
        fin = _completer(conn, jour)        # avant le changement : il compte juste
        cur = conn.execute(
            "UPDATE rendez_vous_reguliers SET actif = ? WHERE id_regulier = ? AND actif <> ?",
            (int(actif), id_regulier, int(actif)))
        if cur.rowcount == 0:
            return None
        if not actif:
            return _retirer_futurs(conn, id_regulier, jour)
        return _creer_occurrences(conn, lire_regulier(conn, id_regulier), jour, fin)


def bilan_archivage(conn: sqlite3.Connection, id_regulier: int, *,
                    jour: date | None = None) -> dict:
    """
    Ce qu'archiver ce régulier retirerait, pour sa page de confirmation (série
    admin, lot 9). Lecture seule. `retires` : ses rendez-vous après `jour` non
    retouchés (ceux de `_retirer_futurs`) ; `gardes` : ses rendez-vous à venir
    retouchés, qui restent ; `avec_ajouts` : parmi les retirés, ceux qui ont
    un emplacement ajouté ou une sortie de valise — « Réactiver » recrée les
    dates, jamais ces ajouts (CASCADE à la suppression).
    """
    jour = (jour or aujourd_hui()).isoformat()
    retires, gardes = conn.execute(
        "SELECT COALESCE(SUM(retouche = 0), 0), COALESCE(SUM(retouche = 1), 0) "
        "FROM rendez_vous WHERE id_regulier = ? AND date > ?",
        (id_regulier, jour)).fetchone()
    (avec_ajouts,) = conn.execute(
        "SELECT COUNT(*) FROM rendez_vous r WHERE r.id_regulier = ? AND r.retouche = 0 "
        "AND r.date > ? AND (EXISTS (SELECT 1 FROM rendez_vous_emplacements e "
        "WHERE e.id_rendez_vous = r.id_rendez_vous) OR EXISTS (SELECT 1 FROM "
        "sorties_valise_rendez_vous s WHERE s.id_rendez_vous = r.id_rendez_vous))",
        (id_regulier, jour)).fetchone()
    return {"retires": retires, "gardes": gardes, "avec_ajouts": avec_ajouts}


# ---------------------------------------------------------------------------
# Le générateur
# ---------------------------------------------------------------------------
def _completer(conn, jour: date) -> date:
    """
    Le cœur de `preparer`, À APPELER DANS une transaction : crée les
    rendez-vous de TOUS les réguliers actifs pour les jours qui suivent la
    marque, jusqu'à `horizon(jour)`, puis avance la marque. Renvoie le dernier
    jour couvert (la marque, qui peut dépasser l'horizon du jour si l'horloge
    a reculé). Les gestes sur un régulier l'appellent AVANT de créer ses
    propres rendez-vous : sans quoi un régulier créé avant le premier
    affichage de la page fixerait une couverture que les autres n'ont pas.
    """
    fin = horizon(jour)
    marque = services.lire_parametre(conn, CLE_HORIZON)
    marque = date.fromisoformat(marque) if marque and lire_date(marque) else None
    if marque is not None and marque >= fin:
        return marque
    debut = jour if marque is None else max(jour, marque + timedelta(days=1))
    for regulier in conn.execute(
            "SELECT * FROM rendez_vous_reguliers WHERE actif = 1").fetchall():
        _creer_occurrences(conn, regulier, debut, fin)
    conn.execute(
        "INSERT INTO parametres (cle, valeur) VALUES (?, ?) "
        "ON CONFLICT(cle) DO UPDATE SET valeur = excluded.valeur",
        (CLE_HORIZON, fin.isoformat()))
    return fin


def _creer_occurrences(conn, regulier, debut: date, fin: date) -> int:
    """
    INSERT OR IGNORE des dates proposées entre `debut` et `fin` : la clé
    `(id_regulier, date_prevue)` rend le geste idempotent, et un rendez-vous
    déplacé — dont `date_prevue` reste la date d'origine — n'est jamais recréé.
    À appeler DANS une transaction.
    """
    if regulier is None or not regulier["actif"]:
        return 0
    crees = 0
    for jour in dates_proposees(regulier, debut, fin):
        cur = conn.execute(
            "INSERT OR IGNORE INTO rendez_vous (date, heure_debut, heure_fin, id_lieu, type, "
            "id_regulier, date_prevue, annonce_publique) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (jour.isoformat(), regulier["heure_debut"], regulier["heure_fin"],
             regulier["id_lieu"], regulier["type"], regulier["id_regulier"],
             jour.isoformat(), regulier["annonce_publique"]))
        crees += cur.rowcount
    return crees


def _retirer_futurs(conn, id_regulier: int, jour: date) -> int:
    """
    Retire les rendez-vous de ce régulier datés APRÈS `jour` et non
    retouchés. Celui du jour reste : il peut être en cours. À appeler DANS
    une transaction.
    """
    cur = conn.execute(
        "DELETE FROM rendez_vous WHERE id_regulier = ? AND retouche = 0 AND date > ?",
        (id_regulier, jour.isoformat()))
    return cur.rowcount


def preparer(conn: sqlite3.Connection, jour: date | None = None) -> int:
    """
    Crée les rendez-vous des réguliers actifs jusqu'à `horizon(jour)`.
    Idempotente, appelée à l'affichage. Renvoie le nombre de rendez-vous créés.

    Quand l'horizon est déjà couvert (`CLE_HORIZON`), UNE lecture et rien
    d'autre. Sinon, seuls les jours qui suivent la marque sont remplis : un
    rendez-vous supprimé à la main dans la période déjà couverte n'est donc
    pas recréé au passage suivant. La marque est relue sous le verrou
    d'écriture : deux pages ouvertes au même instant ne font le travail
    qu'une fois (et l'index unique rattraperait l'autre).
    """
    jour = jour or aujourd_hui()
    marque = services.lire_parametre(conn, CLE_HORIZON)
    if marque and marque >= horizon(jour).isoformat():
        return 0
    with services.transaction(conn):
        (avant,) = conn.execute("SELECT COUNT(*) FROM rendez_vous").fetchone()
        _completer(conn, jour)
        (apres,) = conn.execute("SELECT COUNT(*) FROM rendez_vous").fetchone()
    return apres - avant


# ---------------------------------------------------------------------------
# Rendez-vous (occurrences)
# ---------------------------------------------------------------------------
_SELECT_RDV = (
    "SELECT v.*, l.nom AS lieu_nom, l.adresse AS lieu_adresse, l.actif AS lieu_actif, "
    "r.nom AS regulier_nom "
    "FROM rendez_vous v JOIN lieux_rendez_vous l ON l.id_lieu = v.id_lieu "
    "LEFT JOIN rendez_vous_reguliers r ON r.id_regulier = v.id_regulier ")


def _enrichir(ligne) -> dict:
    d = dict(ligne)
    d["type_txt"] = TYPES[d["type"]]
    d["titre"] = d["intitule"] or d["regulier_nom"] or d["type_txt"]
    d["date_txt"] = libelle_date(d["date"])
    d["pave"] = pave_date(d["date"])
    d["heures_txt"] = libelle_heures(d["heure_debut"], d["heure_fin"])
    d["lieu_carte"] = url_carte(d["lieu_nom"], d["lieu_adresse"])
    d["deplace"] = bool(d["date_prevue"] and d["date_prevue"] != d["date"])
    d["date_prevue_txt"] = libelle_date(d["date_prevue"]) if d["deplace"] else None
    d["compte"] = d["presents"] is not None
    d["frequentation_txt"] = libelle_frequentation(d["presents"], d["premieres_venues"])
    return d


def lire(conn: sqlite3.Connection, id_rendez_vous: int) -> dict | None:
    ligne = conn.execute(_SELECT_RDV + "WHERE v.id_rendez_vous = ?",
                         (id_rendez_vous,)).fetchone()
    return _enrichir(ligne) if ligne else None


def lister(conn: sqlite3.Connection, *, depuis: date | None = None,
           jusqu_au: date | None = None, avant: date | None = None,
           publics_seulement: bool = False, limite: int | None = None) -> list[dict]:
    """
    Les rendez-vous triés par date et heure. `depuis`/`jusqu_au` inclus ;
    `avant` exclu, triés du plus récent (les passés). `publics_seulement` :
    annoncés publiquement (les annulés y restent : la page les barre).
    `limite` : les N premiers seulement (l'accueil, lot accueil-2).
    """
    conditions, params = [], []
    if depuis:
        conditions.append("v.date >= ?")
        params.append(depuis.isoformat())
    if jusqu_au:
        conditions.append("v.date <= ?")
        params.append(jusqu_au.isoformat())
    if avant:
        conditions.append("v.date < ?")
        params.append(avant.isoformat())
    if publics_seulement:
        conditions.append("v.annonce_publique = 1")
    ordre = "DESC" if avant else "ASC"
    sql = (_SELECT_RDV + ("WHERE " + " AND ".join(conditions) + " " if conditions else "")
           + f"ORDER BY v.date {ordre}, v.heure_debut {ordre}, v.id_rendez_vous {ordre}")
    if limite is not None:
        sql += " LIMIT ?"
        params.append(int(limite))
    return [_enrichir(l) for l in conn.execute(sql, params).fetchall()]


def par_mois(rendez_vous: list[dict]) -> list[tuple[str, list[dict]]]:
    """[(« Décembre 2026 », [rdv…]), …] dans l'ordre reçu."""
    groupes: list[tuple[str, list[dict]]] = []
    for rdv in rendez_vous:
        mois = libelle_mois(rdv["date"])
        if not groupes or groupes[-1][0] != mois:
            groupes.append((mois, []))
        groupes[-1][1].append(rdv)
    return groupes


def valider_occurrence(conn, saisie: dict, *, garder_lieu: int | None = None,
                       ponctuel: bool = True) -> dict:
    """Contrôle le formulaire d'un rendez-vous. Lève `SaisieRefusee`."""
    erreurs: dict[str, str] = {}
    jour = lire_date(saisie.get("date"))
    if jour is None:
        erreurs["date"] = ("Indiquez la date (le champ attend un jour, par exemple "
                           "2026-12-01)." if (saisie.get("date") or "").strip()
                           else "Indiquez la date.")
    debut, fin = _valider_horaire(erreurs, saisie.get("heure_debut"), saisie.get("heure_fin"))
    id_lieu = _valider_lieu(conn, erreurs, saisie.get("id_lieu"), garder=garder_lieu)
    type_ = _valider_type(erreurs, saisie.get("type"))
    if erreurs:
        raise SaisieRefusee(erreurs)
    return {"date": jour, "heure_debut": debut, "heure_fin": fin, "id_lieu": id_lieu,
            "type": type_,
            "intitule": (_texte(saisie.get("intitule"), LONGUEUR_NOM) or None) if ponctuel
            else None,
            "annonce_publique": 1 if saisie.get("annonce_publique") else 0}


_COLONNES_OCCURRENCE = ("date", "heure_debut", "heure_fin", "id_lieu", "type",
                        "intitule", "annonce_publique")


def ajouter(conn: sqlite3.Connection, saisie: dict) -> int:
    """Ajoute un rendez-vous ponctuel (hors régulier). Lève `SaisieRefusee`."""
    valeurs = valider_occurrence(conn, saisie)
    with services.transaction(conn):
        cur = conn.execute(
            f"INSERT INTO rendez_vous ({', '.join(_COLONNES_OCCURRENCE)}) "
            f"VALUES ({', '.join('?' * len(_COLONNES_OCCURRENCE))})",
            tuple(valeurs[c] for c in _COLONNES_OCCURRENCE))
    return cur.lastrowid


def modifier(conn: sqlite3.Connection, id_rendez_vous: int, saisie: dict) -> dict | None:
    """
    Déplace ou modifie un rendez-vous ; le marque retouché s'il a changé.
    None s'il n'existe plus ; sinon `{"change": bool, "deplace": bool}`
    (déplacé = date, heures ou lieu). Lève `SaisieRefusee`.

    Déplacer à la date d'une autre occurrence du même régulier est accepté :
    deux lignes, deux `date_prevue` distinctes, rien ne se heurte.
    """
    actuel = lire(conn, id_rendez_vous)
    if actuel is None:
        return None
    ponctuel = actuel["id_regulier"] is None
    valeurs = valider_occurrence(conn, saisie, garder_lieu=actuel["id_lieu"],
                                 ponctuel=ponctuel)
    if not ponctuel:
        valeurs["intitule"] = actuel["intitule"]
    change = any(valeurs[c] != actuel[c] for c in _COLONNES_OCCURRENCE)
    deplace = any(valeurs[c] != actuel[c] for c in ("date", "heure_debut", "heure_fin", "id_lieu"))
    if change:
        with services.transaction(conn):
            conn.execute(
                f"UPDATE rendez_vous SET {', '.join(c + ' = ?' for c in _COLONNES_OCCURRENCE)}, "
                "retouche = 1, version = version + 1 WHERE id_rendez_vous = ?",
                tuple(valeurs[c] for c in _COLONNES_OCCURRENCE) + (id_rendez_vous,))
    return {"change": change, "deplace": deplace}


def annuler(conn: sqlite3.Connection, id_rendez_vous: int, motif: str | None) -> bool:
    """Annule (reste affiché, barré, avec son motif). False si inconnu ou déjà annulé."""
    with services.transaction(conn):
        cur = conn.execute(
            "UPDATE rendez_vous SET annule = 1, motif_annulation = ?, retouche = 1, "
            "version = version + 1 WHERE id_rendez_vous = ? AND annule = 0",
            (_texte(motif, LONGUEUR_MOTIF) or None, id_rendez_vous))
    return cur.rowcount > 0


def retablir(conn: sqlite3.Connection, id_rendez_vous: int) -> bool:
    """Rétablit un rendez-vous annulé ; il reste retouché. False si rien n'a changé."""
    with services.transaction(conn):
        cur = conn.execute(
            "UPDATE rendez_vous SET annule = 0, motif_annulation = NULL, retouche = 1, "
            "version = version + 1 WHERE id_rendez_vous = ? AND annule = 1",
            (id_rendez_vous,))
    return cur.rowcount > 0


def peut_supprimer(rdv: dict, jour: date | None = None) -> bool:
    """Un ponctuel, toujours ; une occurrence d'un régulier, seulement à venir."""
    jour = jour or aujourd_hui()
    return rdv["id_regulier"] is None or rdv["date"] > jour.isoformat()


def supprimer(conn: sqlite3.Connection, id_rendez_vous: int, *,
              jour: date | None = None) -> bool:
    """
    Supprime si `peut_supprimer`. Une occurrence d'un régulier supprimée
    n'est pas recréée par `preparer` (sa date est déjà couverte) ; elle peut
    l'être si la règle du régulier change ensuite, comme toute occurrence
    future non retouchée.
    """
    rdv = lire(conn, id_rendez_vous)
    if rdv is None or not peut_supprimer(rdv, jour):
        return False
    with services.transaction(conn):
        conn.execute("DELETE FROM rendez_vous WHERE id_rendez_vous = ?", (id_rendez_vous,))
    return True


# ---------------------------------------------------------------------------
# Export iCalendar (.ics)
#
# Troisième copie des deux helpers de `tournoi/services.py` et
# `planning/services.py`, pour la même raison qu'eux : les trois bases sont
# indépendantes et ce module de la base de prêt n'importe ni `tournoi` ni
# `planning`. Un domicile commun hors des trois modules (`app/ics.py`, sans
# connexion) est proposé au compte rendu du lot soirees-1.
# ---------------------------------------------------------------------------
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


def _vevent(rdv: dict, asso: str, dtstamp: str) -> list[str]:
    """
    Un VEVENT. L'UID ne dépend que de l'identifiant : il ne change pas quand
    on déplace le rendez-vous, et `SEQUENCE` (la `version`) dit à l'agenda
    que c'est une mise à jour. Annulé : `STATUS:CANCELLED`, pour qu'un agenda
    abonné le retire.
    """
    debut, fin = instants(rdv)
    lieu = rdv["lieu_nom"] + (f", {rdv['lieu_adresse']}" if rdv["lieu_adresse"] else "")
    description = f"{rdv['type_txt']} — {asso}"
    if rdv["annule"] and rdv["motif_annulation"]:
        description = f"Annulé : {rdv['motif_annulation']} — {description}"
    lignes = [
        "BEGIN:VEVENT",
        f"UID:rendez-vous-{rdv['id_rendez_vous']}@{DOMAINE_UID_ICS}",
        f"SEQUENCE:{rdv['version']}",
        f"DTSTAMP:{dtstamp}",
        f"DTSTART:{_ics_horodatage(debut)}",
        f"DTEND:{_ics_horodatage(fin)}",
        f"SUMMARY:{_ics_echappe(rdv['titre'])}",
        f"DESCRIPTION:{_ics_echappe(description)}",
        f"LOCATION:{_ics_echappe(lieu)}",
        f"STATUS:{'CANCELLED' if rdv['annule'] else 'CONFIRMED'}",
        "END:VEVENT",
    ]
    return lignes


def ical(rendez_vous: list[dict], nom_association: str | None = None, *,
         abonnement: bool = False) -> str:
    """
    Le contenu `.ics` d'une liste de rendez-vous (un seul pour « Ajouter à
    mon agenda », tous les publics à venir pour l'abonnement). Aucune donnée
    personnelle. `nom_association` arrive de la ROUTE (identité de
    l'événement, `services.nom_association`) ; absent, le repli de
    `app/config.py`.
    """
    asso = nom_association or NOM_ASSOCIATION
    dtstamp = _ics_horodatage(datetime.now(FUSEAU_UTC))
    lignes = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:-//{_ics_echappe(asso)}//Rendez-vous//FR",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    if abonnement:
        lignes += [f"X-WR-CALNAME:{_ics_echappe('Rendez-vous — ' + asso)}",
                   "X-PUBLISHED-TTL:PT12H"]
    for rdv in rendez_vous:
        lignes += _vevent(rdv, asso, dtstamp)
    lignes.append("END:VCALENDAR")
    # iCalendar impose des fins de ligne CRLF, et des lignes de 75 octets au
    # plus (RFC 5545 § 3.1) : une adresse accentuée les dépasse vite, et un
    # agenda ABONNÉ relit le fichier sans qu'on le voie échouer.
    return "\r\n".join(_plier(l) for l in lignes) + "\r\n"


def _plier(ligne: str, limite: int = 75) -> str:
    """Plie une ligne trop longue (suite précédée d'une espace), sans couper un caractère."""
    morceaux, courant, taille = [], "", 0
    for car in ligne:
        n = len(car.encode("utf-8"))
        if taille + n > limite:
            morceaux.append(courant)
            courant, taille = " ", 1
        courant += car
        taille += n
    morceaux.append(courant)
    return "\r\n".join(morceaux)
