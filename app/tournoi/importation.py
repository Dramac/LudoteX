"""
IMPORT du programme depuis un tableur (lot creneaux-4,
docs/conception-creneaux.md § 5.2) : l'aperçu, qui n'écrit rien, et l'écriture,
qui revérifie tout.

AUCUN ÉTAT CÔTÉ SERVEUR entre les deux. L'aperçu est un formulaire qui porte
toutes les lignes lues, en textes ; la confirmation les relit, rebâtit le MÊME
plan (`planifier`) et n'écrit que si :

- rien n'a changé en base depuis l'aperçu (`empreinte`) ;
- aucune ligne n'est à corriger (sinon elle est corrigée ou mise de côté) ;
- aucun lieu ni type inconnu n'attend une réponse que la personne n'a pas vue.

UNE SAISIE EST JUSTE SI LA FICHE LE DIT (`fiche.verifier`). Ce module n'ajoute
que ce que la fiche n'a pas à lire : un jour, une heure, un format, un oui/non
tapés en texte. Une ligne qui correspond à un créneau n'écrit que les champs
qui DIFFÈRENT (`fiche.Saisie.fournis`) : ce que la trame ne sait pas dire (un
lieu archivé, une durée de plus d'un jour, des membres par équipe) reste tel
quel tant qu'on n'y touche pas.

Jamais de suppression. Les jeux liés ne sont jamais touchés. Des PORTES, seules
`responsables` et `consigne_interne` (lot creneaux-7) sont lues et écrites, par la
fiche, comme les autres colonnes : une cellule vide efface, une colonne absente garde.
L'aperçu dit qu'une porte change (ajoutée, modifiée, effacée), JAMAIS son texte ; un
refus dit la borne, jamais le texte. `gagnant` n'est ni lue ni écrite. Ce module ne lit QUE la base tournois : le
premier jour de l'événement et l'état des modules lui sont transmis.

L'ÉDITION EN COURS (`trame.en_cours`) borne tout : une séance d'une édition
passée n'est jamais modifiée, annulée ni proposée à l'annulation, et un import
ne crée ni ne déplace de séance dans une édition passée. La portée se recalcule à
chaque `planifier`, depuis la date transmise par la route : rien de ce qu'elle
décide n'est lu dans le formulaire.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import date

from app.services import format_heure, maintenant, transaction
from app.tournoi import capacite, fiche, interne, models, programme, services, trame
from app.tournoi.creneaux import cle_nom_lieu, lieux_actifs

# Champ de la fiche -> colonne de la trame qui porte son message.
_COLONNE_DU_CHAMP = {
    "est_tournoi": "tournoi", "id_type": "type", "date_heure": "debut",
    "taille_equipe": "format",
}
# Champs COMPARÉS (un créneau et sa ligne), dans l'ordre de l'aperçu. Le jour et
# le début ne font qu'un : c'est le moment réel qu'on compare et qu'on montre.
_COMPARES = (
    ("tournoi", "Tournoi"), ("jeu", "Jeu"), ("titre", "Titre"), ("type", "Type"),
    ("format", "Format"), ("moment", "Début"), ("fin", "Fin"), ("lieu", "Lieu"),
    ("joueurs_max", "Joueurs max"), ("boites", "Boîtes"),
    ("inscription_en_ligne", "Inscription en ligne"), ("age", "Âge"),
    ("publics", "Publics"), ("description", "Description"),
    *((c, interne.LIBELLES[c]) for c in interne.COLONNES),
)
# Colonnes de la trame -> champ comparé dont elles relèvent.
_CHAMP_DE_COLONNE = {"jour": "moment", "debut": "moment"}

MESSAGE_TOURNOIS_DESACTIVES = (
    "Le module Tournois est désactivé : mettez « non » pour en faire un élément du "
    "programme, ou laissez cette ligne de côté."
)
MESSAGE_PROGRAMME_DESACTIVE = (
    "Le module Programme est désactivé : mettez « oui » pour en faire un tournoi, ou "
    "laissez cette ligne de côté."
)
AVERTISSEMENT_REF_INCONNUE = (
    "Réf inconnue, la ligne sera créée comme une séance nouvelle."
)
AVERTISSEMENT_REF_DOUBLE = (
    "Réf déjà utilisée plus haut (ligne {n}) : cette ligne sera créée comme une séance "
    "nouvelle."
)
AVERTISSEMENT_DOUBLON = (
    "Une séance du même nom existe déjà à cette heure ({ref}) : vérifiez que ce n'est "
    "pas la même."
)
AVERTISSEMENT_ANNULE = "Cette séance est annulée, et le restera."
AVERTISSEMENT_REF_PASSEE = (
    "Réf d'une édition passée : la séance sera créée, l'ancienne reste intacte."
)
AVERTISSEMENT_DEPLACEE = (
    "Cette séance est déplacée de plus de {jours} jours. "
    "Pour en créer une nouvelle sans toucher à celle-ci, effacez sa Réf dans le fichier."
)
# Une séance qui porte des inscrits ou des scores ne se déplace pas aussi loin par
# un import : c'est presque toujours un vieux fichier redaté.
ERREUR_DEPLACEE = (
    "Cette séance a des inscrits ou des rencontres, et le fichier la déplace de plus "
    "de {jours} jours. Pour en créer une nouvelle, effacez cette Réf ; sinon, corrigez "
    "le Jour. Si le déplacement est voulu, changez la date depuis sa fiche."
)
ERREUR_SANS_DATE = (
    "Cette séance a des inscrits ou des rencontres, et le fichier lui retire sa date. "
    "Remettez le Jour et le Début, ou laissez la ligne de côté."
)
ERREUR_JOUR_PASSE = (
    "Ce jour est avant l'édition en cours, qui commence le {debut} : vérifiez l'année."
)
ABSENT_INSCRITS = "Elle a des inscrits ou des rencontres : elle reste telle quelle."
# Ajoutée à la phrase précédente quand le geste est vraiment offert.
ABSENT_GESTE = (
    "Pour l'annuler : dans la liste des tournois, « Gérer », puis « Annuler le tournoi »."
)
ABSENT_ANNULE = "Déjà annulé."
ABSENT_MODULE = "Son module est désactivé : rien à faire ici."


@dataclass
class Contexte:
    """Ce que la route lit hors de la base tournois et transmet."""
    premier_jour: date | None
    aujourd_hui: date
    programme_actif: bool = True
    tournois_actif: bool = True


@dataclass
class Choix:
    """Ce que la personne a coché dans l'aperçu ; vide pour un premier aperçu."""
    mis_de_cote: set[int] = field(default_factory=set)       # rangs de lignes
    vus: set[str] = field(default_factory=set)               # propositions déjà montrées
    acceptes: set[str] = field(default_factory=set)          # propositions cochées
    annuler: set[int] = field(default_factory=set)           # créneaux absents à annuler

    def accepte(self, cle: str) -> bool:
        """Une proposition jamais montrée est cochée d'avance."""
        return cle in self.acceptes or cle not in self.vus


@dataclass
class Proposition:
    """Un lieu ou un type inconnu, à créer (ou à reprendre s'il est archivé)."""
    cle: str                  # « lieu:buvette », valeur de la case
    liste: str                # « lieux » ou « types »
    nom: str
    id_archive: int | None
    coche: bool


@dataclass
class Examen:
    """Une ligne du fichier, examinée."""
    rang: int
    numero: int                              # n° de ligne dans le fichier
    textes: dict[str, str]
    statut: str = "nouveau"                  # nouveau | modifie | inchange | corriger | ecarte | passe
    id_creneau: int | None = None
    intitule: str = ""
    moment: str = ""                         # « samedi 14 novembre à 14:00 »
    est_tournoi: bool = False
    ref_double: bool = False
    erreurs: dict[str, str] = field(default_factory=dict)        # colonne -> message
    a_editer: list[str] = field(default_factory=list)            # colonnes montrées
    differences: list[tuple[str, str, str]] = field(default_factory=list)
    # Portes qui changent : (libellé, « ajouté » | « modifié » | « effacé »), sans texte.
    portes: list[tuple[str, str]] = field(default_factory=list)
    avertissements: list[str] = field(default_factory=list)
    saisie: fiche.Saisie | None = None
    verif: fiche.Verification | None = None
    cle_type: str | None = None              # proposition dont dépend le type


@dataclass
class Absent:
    id_creneau: int
    ref: str
    intitule: str
    moment: str
    motif: str = ""                          # pourquoi cette séance n'a pas de case
    annulable: bool = False                  # une case
    coche: bool = False


@dataclass
class Plan:
    examens: list[Examen]
    absents: list[Absent]
    propositions: list[Proposition]
    publics_inconnus: list[str]
    sans_colonne_ref: bool
    depassements: list[str]
    empreinte: str
    en_cours: set[int]                       # créneaux de l'édition en cours
    annulation_possible: bool                # faux sans date d'événement

    def de(self, *statuts: str) -> list[Examen]:
        return [e for e in self.examens if e.statut in statuts]

    @property
    def a_corriger(self) -> list[Examen]:
        return self.de("corriger")

    @property
    def nouveaux(self) -> list[Examen]:
        return [e for e in self.de("nouveau") if not e.ref_double]

    @property
    def doublons(self) -> list[Examen]:
        return [e for e in self.de("nouveau") if e.ref_double]


# ---------------------------------------------------------------------------
# Empreinte : a-t-on touché au programme depuis l'aperçu ?
# ---------------------------------------------------------------------------
# GRAIN : tous les créneaux (colonnes que l'import lit ou écrit, publication,
# publics, et le seul FAIT d'avoir des inscrits ou des rencontres), les trois
# listes et les jours de l'événement. Pas seulement les créneaux que l'import
# modifie : une ligne « inchangée » à l'aperçu écraserait une retouche faite
# entre-temps, un absent peut avoir reçu un inscrit, un créneau neuf peut remplir
# un lieu. Le NOMBRE d'inscrits n'y entre pas : les inscriptions publiques d'un
# tournoi ouvert ne doivent pas faire recommencer l'aperçu à chaque joueur.
_COLONNES_EMPREINTE = (
    "id_creneau", "intitule", "jeu", "description", "id_type", "format", "date_heure",
    "duree_min", "id_lieu", "lieu_libre", "boites", "joueurs_max", "age", "etat",
    "est_tournoi", "inscription_en_ligne", "par_equipes", "taille_equipe",
    # Une porte retouchée sur la fiche entre l'aperçu et l'import serait écrasée.
    *interne.COLONNES,
)


def empreinte(conn: sqlite3.Connection, contexte: Contexte) -> str:
    """Empreinte de l'état que l'aperçu montre (voir le grain ci-dessus)."""
    def lignes(sql: str) -> list:
        return [tuple(r) for r in conn.execute(sql)]
    etat = [
        lignes(f"SELECT {', '.join(_COLONNES_EMPREINTE)} FROM creneaux ORDER BY id_creneau"),
        lignes("SELECT id_creneau, id_public FROM creneaux_publics ORDER BY 1, 2"),
        sorted(_engages(conn)),
        lignes("SELECT id_type, nom, actif FROM types_programme ORDER BY 1"),
        lignes("SELECT id_public, nom, actif FROM publics_programme ORDER BY 1"),
        lignes("SELECT id_lieu, nom, tables, actif FROM lieux_creneaux ORDER BY 1"),
        str(contexte.premier_jour), contexte.programme_actif, contexte.tournois_actif,
    ]
    return hashlib.sha256(json.dumps(etat).encode()).hexdigest()


def _engages(conn: sqlite3.Connection) -> set[int]:
    """Les créneaux qui ont des inscrits ou des rencontres."""
    return {r[0] for r in conn.execute(
        "SELECT id_creneau FROM inscriptions UNION SELECT id_creneau FROM rencontres")}


# ---------------------------------------------------------------------------
# Lire les textes d'une ligne
# ---------------------------------------------------------------------------
class _Listes:
    """Les listes de l'instance, lues une fois pour tout un plan."""

    def __init__(self, conn: sqlite3.Connection, contexte: Contexte):
        self.lieux = programme.lister_liste(conn, "lieux", actifs_seulement=False)
        self.types = programme.lister_liste(conn, "types", actifs_seulement=False)
        publics = programme.lister_liste(conn, "publics", actifs_seulement=False)
        self.lieux_actifs = lieux_actifs(conn)
        # À nom égal, l'entrée active l'emporte sur l'archivée.
        self.publics: dict[str, int] = {}
        for p in sorted(publics, key=lambda p: not p["actif"]):
            self.publics.setdefault(cle_nom_lieu(trame.net(p["nom"])), p["id_public"])
        self.types_actifs: dict[str, int] = {}
        for t in self.types:
            if t["actif"]:
                self.types_actifs.setdefault(_cle(t["nom"]), t["id_type"])
        self.jours = trame.jours_proposes(conn, contexte.premier_jour)
        self.reference = contexte.premier_jour or contexte.aujourd_hui

    def archive(self, liste: str, cle: str) -> int | None:
        entrees = self.lieux if liste == "lieux" else self.types
        identifiant = programme.cle_liste(liste)
        return next((e[identifiant] for e in entrees
                     if not e["actif"] and _cle(e["nom"]) == cle), None)


def _cle(texte: str | None) -> str:
    """Même clé que les lieux (espaces réduits, casse ignorée), sur un texte nettoyé."""
    return cle_nom_lieu(trame.net(texte))


def lire_publics(texte: str, connus: dict[str, int]) -> tuple[list[int], list[str]]:
    """
    `(identifiants, noms inconnus)` d'une liste séparée par des virgules. Un nom
    de public peut contenir une virgule : on essaie d'abord le plus long.
    """
    morceaux = [m.strip() for m in (texte or "").replace(";", ",").replace("\n", ",").split(",")]
    ids, inconnus, i = [], [], 0
    while i < len(morceaux):
        for j in range(min(len(morceaux), i + 5), i, -1):
            cle = cle_nom_lieu(", ".join(morceaux[i:j]))
            if cle in connus:
                ids.append(connus[cle])
                i = j
                break
        else:
            if morceaux[i]:
                inconnus.append(morceaux[i])
            i += 1
    return ids, inconnus


@dataclass
class _Lu:
    """Les textes d'une ligne, interprétés."""
    canon: dict = field(default_factory=dict)        # champ comparé -> valeur comparable
    erreurs: dict[str, str] = field(default_factory=dict)   # colonne -> message
    est_tournoi: bool = False
    format: str = ""
    taille: int | None = None
    jour: date | None = None                         # jour de la trame
    date_heure: str = ""                             # valeur `datetime-local`
    fin: str = ""
    inscription: bool = True
    publics: list[int] = field(default_factory=list)
    publics_inconnus: list[str] = field(default_factory=list)


def _lire(textes: dict[str, str], listes: _Listes, taille_actuelle: int | None) -> _Lu:
    """Interprète une ligne. Une valeur illisible devient une erreur de sa colonne."""
    lu = _Lu()

    def t(colonne: str) -> str:
        return textes.get(colonne, "")

    try:
        format_lu, taille = trame.lire_format(t("format"))
        lu.format = format_lu or ""
        lu.taille = taille if taille is not None else (
            taille_actuelle if format_lu == "equipes" else None)
        lu.canon["format"] = (format_lu, lu.taille)
    except ValueError as refus:
        lu.erreurs["format"] = str(refus)
        lu.canon["format"] = ("?", t("format"))

    try:
        dit = trame.lire_oui_non(t("tournoi"))
        # Vide : déduit du format (arbitrage 17). Initiation n'en est pas un.
        lu.est_tournoi = dit if dit is not None else lu.format in (
            "un_contre_un", "equipes", "chacun_pour_soi")
        lu.canon["tournoi"] = lu.est_tournoi
    except ValueError:
        lu.erreurs["tournoi"] = trame.MESSAGE_OUI_NON
        lu.canon["tournoi"] = ("?", t("tournoi"))

    try:
        dit = trame.lire_oui_non(t("inscription_en_ligne"))
        lu.inscription = True if dit is None else dit       # vide = oui pour un tournoi
        lu.canon["inscription_en_ligne"] = lu.inscription if lu.est_tournoi else None
    except ValueError:
        lu.canon["inscription_en_ligne"] = None
        if lu.est_tournoi:                                  # sans effet hors tournoi
            lu.erreurs["inscription_en_ligne"] = trame.MESSAGE_OUI_NON
            lu.canon["inscription_en_ligne"] = ("?", t("inscription_en_ligne"))

    jour = heure = None
    if t("jour"):
        try:
            jour = trame.lire_jour(t("jour"), listes.jours, listes.reference)
        except ValueError as refus:
            lu.erreurs["jour"] = str(refus)
    elif t("debut"):
        lu.erreurs["jour"] = trame.MESSAGE_JOUR_MANQUE
    if t("debut"):
        try:
            heure = trame.lire_heure(t("debut"))
        except ValueError:
            lu.erreurs["debut"] = trame.MESSAGE_DEBUT
    elif t("jour"):
        lu.erreurs["debut"] = trame.MESSAGE_DEBUT_MANQUE
    lu.jour = jour
    if jour and heure:
        lu.date_heure = trame.debut_local(jour, heure).strftime("%Y-%m-%dT%H:%M")
    lu.canon["moment"] = lu.date_heure or (
        ("?", t("jour"), t("debut")) if t("jour") or t("debut") else "")

    lu.fin = trame.normaliser_fin(t("fin")) if t("fin") else ""
    lu.canon["fin"] = lu.fin

    lu.publics, lu.publics_inconnus = lire_publics(t("publics"), listes.publics)
    lu.canon["publics"] = sorted(set(lu.publics))
    for colonne in ("jeu", "titre", "age", "description", "joueurs_max", "boites",
                    *interne.COLONNES):
        lu.canon[colonne] = t(colonne).split()     # les blancs ne font pas une différence
    lu.canon["type"] = _cle(t("type"))
    lu.canon["lieu"] = _cle(t("lieu"))
    return lu


def _affiche(champ: str, textes: dict[str, str], lu: _Lu, reference: date) -> str:
    """La valeur d'un champ comparé, telle qu'on la montre dans l'aperçu."""
    if champ == "moment":
        if lu.date_heure:
            debut = fiche.lire_debut(lu.date_heure)
            return f"{fiche.label_jour(debut.date(), reference)} à {format_heure(debut)}"
        return " ".join(x for x in (textes.get("jour"), textes.get("debut")) if x)
    if champ == "format":
        libelle = models.LIBELLES_FORMATS.get(lu.format, textes.get("format", ""))
        return f"{libelle} ({lu.taille} par équipe)" if lu.taille and lu.format == "equipes" \
            else libelle
    if champ == "tournoi":
        return "oui" if lu.est_tournoi else "non"
    if champ == "inscription_en_ligne":
        return ("oui" if lu.inscription else "non") if lu.est_tournoi else ""
    return textes.get(champ, "")


# ---------------------------------------------------------------------------
# Le plan : ce que l'import ferait
# ---------------------------------------------------------------------------
def planifier(conn: sqlite3.Connection, lignes: list[tuple[int, dict[str, str]]],
              contexte: Contexte, choix: Choix | None = None) -> Plan:
    """
    Examine toutes les lignes contre la base, SANS RIEN ÉCRIRE. Appelée pour
    l'aperçu et, dans la transaction, pour la confirmation : c'est le même calcul.
    """
    choix = choix or Choix()
    listes = _Listes(conn, contexte)
    toutes = {c["id_creneau"]: (c, textes) for c, textes in trame.lignes_existantes(conn)}
    existantes = {i: e for i, e in toutes.items()
                  if trame.en_cours(e[0]["date_heure"], contexte.premier_jour)}
    engages = _engages(conn)
    propositions: dict[str, Proposition] = {}
    publics_inconnus: list[str] = []
    premiere_ligne: dict[int, int] = {}      # id du créneau -> n° de sa première ligne
    examens: list[Examen] = []

    def proposer(liste: str, nom: str) -> str:
        cle = f"{'lieu' if liste == 'lieux' else 'type'}:{_cle(nom)}"
        if cle not in propositions:
            propositions[cle] = Proposition(
                cle, liste, " ".join(nom.split()), listes.archive(liste, _cle(nom)),
                choix.accepte(cle))
        return cle

    for rang, (numero, textes) in enumerate(lignes):
        e = Examen(rang, numero, dict(textes))
        examens.append(e)
        actuel, ref_passee = None, False
        id_lu = trame.lire_ref(textes.get("ref"))
        if id_lu in existantes:
            if id_lu in premiere_ligne:
                e.ref_double = True
                e.avertissements.append(
                    AVERTISSEMENT_REF_DOUBLE.format(n=premiere_ligne[id_lu]))
            else:
                # Une ligne mise de côté garde sa Réf : le créneau n'est ni
                # absent, ni disponible pour la ligne recopiée.
                premiere_ligne[id_lu] = numero
                e.id_creneau = id_lu
                actuel = existantes[id_lu]
        elif id_lu in toutes:
            ref_passee = True        # une séance d'une édition passée : intouchable
        elif textes.get("ref"):
            e.avertissements.append(AVERTISSEMENT_REF_INCONNUE)

        # Une colonne absente du fichier garde la valeur enregistrée.
        complets = {**(actuel[1] if actuel else {}), **textes}
        lu = _lire(complets, listes, actuel[0]["taille_equipe"] if actuel else None)
        e.est_tournoi = lu.est_tournoi
        e.intitule = complets.get("titre") or complets.get("jeu") or "(sans nom)"
        e.moment = _affiche("moment", complets, lu, listes.reference)
        if rang in choix.mis_de_cote:
            e.statut = "ecarte"
            continue
        jour_passe = not trame.jour_en_cours(lu.jour, contexte.premier_jour)
        if ref_passee and jour_passe:
            e.statut = "passe"       # une ligne d'un vieux fichier : jamais écrite
            continue
        if ref_passee:
            e.avertissements.append(AVERTISSEMENT_REF_PASSEE)

        if actuel:
            avant = _lire(actuel[1], listes, actuel[0]["taille_equipe"])
            changes = {champ for champ, _ in _COMPARES if lu.canon[champ] != avant.canon[champ]}
        else:
            avant, changes = None, {champ for champ, _ in _COMPARES}
        # Un public inconnu est ignoré, et le dit (même sur une ligne inchangée).
        for nom in lu.publics_inconnus:
            if nom not in publics_inconnus and complets.get("publics") != (
                    actuel[1]["publics"] if actuel else None):
                publics_inconnus.append(nom)
        if not changes:
            e.statut = "inchange"
            continue

        # --- Lieux et types inconnus : proposés, seulement là où ils changent ---
        if "lieu" in changes and _cle(complets.get("lieu")) \
                and _cle(complets["lieu"]) not in listes.lieux_actifs:
            proposer("lieux", complets["lieu"])
        id_type = ""
        if "type" in changes and _cle(complets.get("type")):
            connu = listes.types_actifs.get(_cle(complets["type"]))
            if connu is None:
                e.cle_type = proposer("types", complets["type"])
            else:
                id_type = str(connu)

        e.saisie = _saisie(complets, lu, changes, actuel[0] if actuel else None, id_type,
                           type_refuse=bool(e.cle_type)
                           and not propositions[e.cle_type].coche)
        e.verif = fiche.verifier(conn, e.id_creneau, e.saisie)
        for champ, message in e.verif.erreurs.items():
            e.erreurs[_COLONNE_DU_CHAMP.get(champ, champ)] = message
        # Les lectures de ce module, plus précises, l'emportent ; une erreur sur
        # un champ que la ligne ne change pas n'en est pas une.
        for colonne, message in lu.erreurs.items():
            if _CHAMP_DE_COLONNE.get(colonne, colonne) in changes:
                e.erreurs[colonne] = message
        # Une faute d'année ne crée ni ne déplace rien dans une édition passée.
        if jour_passe and "moment" in changes:
            e.erreurs["jour"] = ERREUR_JOUR_PASSE.format(
                debut=libelle_date(trame.debut_edition(contexte.premier_jour)))
        if {"jour", "debut"} & set(lu.erreurs):
            e.erreurs.pop("fin", None)       # « indiquez d'abord le début » : déjà dit
        if "tournoi" not in e.erreurs:
            if lu.est_tournoi and not contexte.tournois_actif:
                e.erreurs["tournoi"] = MESSAGE_TOURNOIS_DESACTIVES
            elif not lu.est_tournoi and not contexte.programme_actif:
                e.erreurs["tournoi"] = MESSAGE_PROGRAMME_DESACTIVE

        if actuel:
            if "moment" in changes and lu.jour and avant.jour \
                    and abs(lu.jour - avant.jour) > trame.MARGE_EDITION and not jour_passe:
                jours = trame.MARGE_EDITION.days
                if e.id_creneau in engages:
                    e.erreurs["ref"] = ERREUR_DEPLACEE.format(jours=jours)
                else:
                    e.avertissements.append(AVERTISSEMENT_DEPLACEE.format(jours=jours))
            if "moment" in changes and avant.date_heure and not lu.date_heure \
                    and e.id_creneau in engages:
                e.erreurs.setdefault("jour", ERREUR_SANS_DATE)
            e.differences = [(libelle, _affiche(champ, actuel[1], avant, listes.reference),
                              _affiche(champ, complets, lu, listes.reference))
                             for champ, libelle in _COMPARES
                             if champ in changes and champ not in interne.COLONNES]
            if actuel[0]["etat"] == "annule":
                e.avertissements.append(AVERTISSEMENT_ANNULE)
        e.portes = [(interne.LIBELLES[c], interne.CHANGEMENTS[quoi]) for c in interne.COLONNES
                    if c in changes and (quoi := interne.changement(
                        actuel[1].get(c) if actuel else None, complets.get(c)))]
        if e.erreurs:
            e.statut = "corriger"
            e.a_editer = _colonnes_a_editer(e.erreurs)
        elif actuel:
            e.statut = "modifie"
        else:
            e.avertissements += _doublons(e, existantes)

    absents = _absents(existantes, set(premiere_ligne), engages, contexte, choix,
                       listes.reference)
    return Plan(
        examens=examens, absents=absents, propositions=list(propositions.values()),
        publics_inconnus=publics_inconnus,
        sans_colonne_ref=bool(existantes) and all("ref" not in t for _, t in lignes),
        depassements=_depassements(existantes, examens, absents, propositions, listes),
        empreinte=empreinte(conn, contexte),
        en_cours=set(existantes), annulation_possible=contexte.premier_jour is not None,
    )


def libelle_date(jour: date) -> str:
    """« jeudi 15 octobre 2026 »."""
    return f"{fiche.label_jour(jour)} {jour.year}"


def _saisie(textes: dict, lu: _Lu, changes: set[str], actuel: dict | None, id_type: str,
            *, type_refuse: bool) -> fiche.Saisie:
    """La `Saisie` de la fiche ; pour un créneau existant, ses seuls champs changés."""
    def t(colonne: str) -> str:
        return textes.get(colonne, "")

    saisie = fiche.Saisie(
        jeu=t("jeu"), titre=t("titre"), id_type=id_type, format=lu.format,
        description=t("description"), date_heure=lu.date_heure, fin=lu.fin, lieu=t("lieu"),
        joueurs_max=t("joueurs_max"), boites=t("boites"), age=t("age"),
        **{c: t(c) for c in interne.COLONNES},
        publics=[str(p) for p in lu.publics], est_tournoi=lu.est_tournoi,
        inscription_en_ligne=lu.inscription,
        taille_equipe=str(lu.taille) if lu.taille and lu.format == "equipes" else "",
    )
    if actuel is None:
        return saisie
    fournis: set[str] = set()
    if {"jeu", "titre"} & changes:
        fournis |= {"jeu", "titre"}
    if {"moment", "fin"} & changes:
        fournis |= {"date_heure", "fin"}
    fournis |= changes & {"lieu", "joueurs_max", "boites", "age", "publics", "description",
                          *interne.COLONNES}
    # Un type inconnu qu'on refuse de créer ne retire pas celui d'avant.
    if "type" in changes and not type_refuse:
        fournis.add("id_type")
    if "format" in changes:
        fournis |= {"format", "taille_equipe"}
    if "inscription_en_ligne" in changes:
        fournis.add("inscription_en_ligne")
    if "tournoi" in changes:
        fournis.add("est_tournoi")
        if lu.est_tournoi:      # devenir tournoi demande toutes ses options
            fournis |= {"format", "taille_equipe", "inscription_en_ligne"}
    saisie.fournis = frozenset(fournis)
    return saisie


def _colonnes_a_editer(erreurs: dict[str, str]) -> list[str]:
    """Les champs à montrer : les fautifs, et les trois heures ensemble.

    Une Réf fautive (`ERREUR_DEPLACEE`) se corrige par elle ou par le Jour.
    """
    colonnes = set(erreurs)
    if colonnes & {"ref", "jour", "debut", "fin"}:
        colonnes |= {"jour", "debut", "fin"}
    return [cle for cle, _ in trame.COLONNES if cle in colonnes]


def _doublons(e: Examen, existantes: dict) -> list[str]:
    for c, _ in existantes.values():
        if c["date_heure"] and c["date_heure"] == e.verif.maj.get("date_heure") \
                and _cle(c["intitule"]) == _cle(e.verif.maj.get("intitule")):
            return [AVERTISSEMENT_DOUBLON.format(ref=trame.ref(c["id_creneau"]))]
    return []


def _absents(existantes: dict, presents: set[int], engages: set[int], contexte: Contexte,
             choix: Choix, reference: date) -> list[Absent]:
    """
    Les séances de l'édition en cours qui ne sont pas dans le fichier. Sans date
    d'événement, on ne sait pas laquelle est en cours : aucune n'est annulable.
    """
    absents = []
    for id_creneau, (c, _) in existantes.items():
        if id_creneau in presents:
            continue
        actif = contexte.tournois_actif if c["est_tournoi"] else contexte.programme_actif
        motif = (ABSENT_ANNULE if c["etat"] == "annule"
                 else ABSENT_INSCRITS if id_creneau in engages
                 else "" if actif else ABSENT_MODULE)
        if motif == ABSENT_INSCRITS and actif and services.est_annulable(c):
            motif = f"{ABSENT_INSCRITS} {ABSENT_GESTE}"
        annulable = not motif and contexte.premier_jour is not None
        absents.append(Absent(id_creneau, trame.ref(id_creneau), c["intitule"],
                              fiche.libelle_moment(c["date_heure"], reference), motif,
                              annulable, annulable and id_creneau in choix.annuler))
    return absents


def _depassements(existantes: dict, examens: list[Examen], absents: list[Absent],
                  propositions: dict[str, Proposition], listes: _Listes) -> list[str]:
    """Les lieux trop pleins, l'import supposé fait."""
    apres = {i: dict(c) for i, (c, _) in existantes.items()}
    for a in absents:
        if a.coche:
            apres[a.id_creneau]["etat"] = "annule"
    nouveaux = []
    for e in examens:
        if e.statut not in ("nouveau", "modifie"):
            continue
        maj = dict(e.verif.maj)
        # Un lieu archivé qu'on reprend garde son nombre de tables ; un lieu
        # qu'on crée n'en a pas encore, il n'entre donc pas dans le calcul.
        p = propositions.get(f"lieu:{_cle(maj.get('lieu_libre'))}")
        if p and p.coche and p.id_archive is not None:
            maj["id_lieu"] = p.id_archive
        if e.id_creneau is not None:
            apres[e.id_creneau].update(maj)
        else:
            nouveaux.append({"id_lieu": None, "date_heure": None, "duree_min": None,
                             "boites": None, **maj, "etat": "brouillon"})
    return [capacite.phrase(d, listes.reference) for d in capacite.depassements(
        list(apres.values()) + nouveaux, listes.lieux)]


# ---------------------------------------------------------------------------
# Écrire
# ---------------------------------------------------------------------------
@dataclass
class Bilan:
    """Ce qu'un import a écrit : des nombres seulement (journal, bandeau)."""
    crees: int = 0
    modifies: int = 0
    annules: int = 0
    lieux: int = 0
    types: int = 0
    tournois: int = 0        # tournois parmi les créés


# Pourquoi une confirmation n'a rien écrit.
REFUS_CHANGE = ("Le programme a changé depuis l'aperçu : rien n'est importé. Voici "
                "l'aperçu à jour, vérifiez-le puis importez.")
REFUS_A_CORRIGER = ("Rien n'est importé : des lignes restent à corriger. Corrigez-les, ou "
                    "laissez-les de côté.")
REFUS_PROPOSITION = ("Rien n'est encore importé : un lieu ou un type nouveau est apparu "
                     "avec vos corrections. Vérifiez-le ci-dessous, puis importez.")
REFUS_RIEN = "Il n'y a rien à importer : aucune séance nouvelle, modifiée ni à annuler."


def importer(conn: sqlite3.Connection, lignes: list[tuple[int, dict[str, str]]],
             contexte: Contexte, choix: Choix, empreinte_vue: str, *,
             sans_les_fautives: bool = False) -> tuple[Plan, Bilan | None, str]:
    """
    Revérifie TOUT et écrit, en une transaction : lieux et types, créneaux
    nouveaux et modifiés, annulations. Le verrou d'écriture est pris avant la
    relecture : rien ne peut bouger entre la vérification et l'écriture.

    Returns:
        `(plan, bilan, refus)` : `bilan` None quand rien n'est écrit, `refus` dit
        alors pourquoi. Une erreur au milieu lève, et tout est annulé.
    """
    with transaction(conn):
        plan = planifier(conn, lignes, contexte, choix)
        if plan.empreinte != empreinte_vue:
            return plan, None, REFUS_CHANGE
        if plan.a_corriger:
            if not sans_les_fautives:
                return plan, None, REFUS_A_CORRIGER
            choix.mis_de_cote |= {e.rang for e in plan.a_corriger}
            plan = planifier(conn, lignes, contexte, choix)
        if any(p.cle not in choix.vus for p in plan.propositions):
            return plan, None, REFUS_PROPOSITION
        a_annuler = [a.id_creneau for a in plan.absents if a.coche]
        if not plan.de("nouveau", "modifie") and not a_annuler:
            return plan, None, REFUS_RIEN

        bilan = Bilan()
        types: dict[str, int] = {}
        for p in plan.propositions:
            if not p.coche:
                continue
            if p.id_archive is None:
                identifiant = programme.inserer_entree(conn, p.liste, p.nom,
                                                       creneaux=plan.en_cours)
            else:
                identifiant = p.id_archive
                table, cle = (("lieux_creneaux", "id_lieu") if p.liste == "lieux"
                              else ("types_programme", "id_type"))
                conn.execute(f"UPDATE {table} SET actif = 1 WHERE {cle} = ?", (identifiant,))
                if p.liste == "lieux":
                    programme.rattacher_textes_libres(conn, identifiant, p.nom,
                                                      plan.en_cours)
            if p.liste == "lieux":
                bilan.lieux += 1
            else:
                bilan.types += 1
                types[p.cle] = identifiant

        for e in plan.de("nouveau", "modifie"):
            if e.cle_type in types:
                e.saisie.id_type = str(types[e.cle_type])
            # Vérifié une dernière fois, lieux créés : le texte s'y rattache.
            verif = fiche.verifier(conn, e.id_creneau, e.saisie)
            if not verif.ok:
                raise RuntimeError("une ligne vérifiée ne l'est plus à l'écriture")
            fait = fiche.ecrire(conn, verif)
            if fait.cree:
                bilan.crees += 1
                bilan.tournois += fait.est_tournoi
            else:
                bilan.modifies += 1
        for id_creneau in a_annuler:
            conn.execute("UPDATE creneaux SET jamais_public = (etat = 'brouillon'), "
                         "etat = 'annule', date_modification = ? "
                         "WHERE id_creneau = ?", (maintenant(), id_creneau))
            bilan.annules += 1
        return plan, bilan, ""
