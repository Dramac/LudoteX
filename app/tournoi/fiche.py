"""
Fiche courte d'un CRÉNEAU (lot creneaux-3, docs/conception-creneaux.md § 5.3).

Un seul écran pour créer, modifier et dupliquer n'importe quel créneau, où le
tournoi n'est qu'une case (« C'est un tournoi », arbitrage 17). Ce module
porte TOUT le chemin d'enregistrement :

- `Saisie` : ce que la personne a tapé, en chaînes, gardé tel quel pour
  réafficher la fiche après un refus ;
- `verifier` : contrôle la saisie SANS RIEN ÉCRIRE et rend les erreurs par
  champ et les valeurs prêtes à écrire ; `ecrire` : crée ou modifie le créneau
  vérifié, change son genre (élément du programme <-> tournoi) si la case a
  bougé ; `enregistrer` : l'un puis l'autre (la fiche). L'import du programme
  (`importation.py`, lot creneaux-4) appelle les deux séparément : l'aperçu
  vérifie, la confirmation écrit, et il n'a pas sa propre idée d'une saisie
  juste ;
- `dupliquer` : la copie d'un créneau à un autre début.

Les anciens formulaires (`/tournoi/nouveau`, `/tournoi/<id>/editer`,
`/programme/nouveau`, `/programme/<id>/editer`) passent par ce même
`enregistrer`, avec la seule liste des champs qu'ils envoient
(`Saisie.fournis`) : un champ qu'un ancien formulaire ne connaît pas (type,
format, boîtes…) n'est jamais effacé par lui.

Ce module écrit dans `creneaux` directement (les lots 3 à 8 le font, voir
docs/conception-creneaux.md § 4.5) ; les fonctions de `services.py` et
`programme.py` gardent leur sens. Il ne lit QUE la base tournois.

PORTES (conception § 9). `gagnant` n'est ni écrite ni recopiée ici : elle a son module
(`gagnant.py`). `responsables` et `consigne_interne` (lot creneaux-7) s'écrivent par la
fiche et par l'import, avec ce que rend `interne.lire_saisie` (seul domicile de leurs
bornes et de leur nettoyage) ; vides, elles sont effacées. Elles ne sont JAMAIS recopiées
par la duplication, et un texte effacé ou remplacé quitte aussi le journal d'écriture.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from app.services import FUSEAU_LOCAL, FUSEAU_UTC, format_heure, maintenant, transaction
from app.tournoi import interne, models
from app.tournoi.creneaux import (
    ETATS_TOURNOI_VERS_CRENEAU,
    champs_jeu_et_titre,
    intitule_et_jeu,
    lieu_saisi,
    vider_le_journal_d_ecriture,
)
from app.tournoi.grille import label_jour
from app.tournoi.programme import definir_publics, publics_element

# Ordre des champs à l'écran : le PREMIER champ fautif dans cet ordre reprend
# le focus. Un seul domicile, lu par le gabarit.
ORDRE_CHAMPS = (
    "jeu", "titre", "id_type", "format", "description",
    "date_heure", "fin", "lieu",
    "joueurs_max", "boites", "age", "publics",
    "est_tournoi", "inscription_en_ligne", "taille_equipe",
    *interne.COLONNES,
)

# Messages de refus (POINT 5). Chacun dit quoi faire ; la saisie est gardée.
MESSAGE_NOM_VIDE = (
    "Indiquez au moins le nom du jeu. Pour une animation sans jeu, "
    "un titre est obligatoire."
)
MESSAGE_DEBUT_ILLISIBLE = (
    "Début illisible : choisissez le jour et l'heure dans le calendrier "
    "(par exemple 30/11/2026 14:00)."
)
MESSAGE_FIN_ILLISIBLE = "Fin illisible : indiquez une heure, par exemple 15:30."
MESSAGE_FIN_SANS_DEBUT = "Indiquez d'abord le jour et l'heure de début, puis la fin."
MESSAGE_FIN_EGALE = (
    "La fin est à la même heure que le début : indiquez l'heure de fin, "
    "ou videz ce champ."
)
MESSAGE_FIN_AVANT = "La fin tombe avant le début : corrigez la date ou l'heure de fin."
MESSAGE_ENTIER = "{libelle} : un nombre entier, 1 ou plus ; laissez vide {vide}."
MESSAGE_EQUIPES_SANS_FORMAT = (
    "Des membres par équipe sont indiqués, mais le format n'est pas Équipes : "
    "choisissez le format Équipes, ou videz « Membres par équipe »."
)
MESSAGE_DECOCHER_AVEC_INSCRITS = (
    "Ce tournoi a {n} {inscrits} : il reste un tournoi, la case est recochée. "
    "Pour en faire un élément du programme, retirez d'abord les inscrits "
    "depuis « Gérer le tournoi », puis décochez la case."
)
MESSAGE_DECOCHER_AVEC_GAGNANT = (
    "Ce tournoi a un gagnant enregistré : il reste un tournoi, la case est recochée. "
    "Pour en faire un élément du programme, effacez d'abord le gagnant depuis "
    "« Gérer le tournoi », puis décochez la case."
)

# Libellés des nombres, pour les messages.
_NOMBRES = {
    "joueurs_max": ("Joueurs max", "pour illimité"),
    "boites": ("Boîtes", "si vous ne savez pas"),
    "taille_equipe": ("Membres par équipe", "si vous ne savez pas"),
    "duree_min": ("Durée", "si vous ne savez pas"),
}


@dataclass
class Saisie:
    """
    La fiche telle que tapée, en chaînes (pour la réafficher à l'identique).

    `fournis` : les champs que le formulaire envoie ; None = tous (la fiche).
    Un ancien formulaire ne donne que les siens, et un champ absent garde sa
    valeur en base. `duree_min` n'existe que pour l'ancien formulaire de
    tournoi (durée en minutes au lieu d'une fin) ; `par_equipes` aussi (case
    remplacée par le format Équipes).
    """
    jeu: str = ""
    titre: str = ""
    id_type: str = ""
    format: str = ""
    description: str = ""
    date_heure: str = ""
    fin: str = ""
    lieu: str = ""
    joueurs_max: str = ""
    boites: str = ""
    age: str = ""
    publics: list[str] = field(default_factory=list)
    est_tournoi: bool = False
    inscription_en_ligne: bool = True
    taille_equipe: str = ""
    # Portes (lot creneaux-7) : bornes et nettoyage dans `interne`.
    responsables: str = ""
    consigne_interne: str = ""
    duree_min: str | None = None
    par_equipes: bool | None = None
    fournis: frozenset[str] | None = None

    def donne(self, champ: str) -> bool:
        """True si le formulaire a envoyé ce champ."""
        return self.fournis is None or champ in self.fournis


@dataclass
class Resultat:
    """Ce que rend `enregistrer`."""
    id_creneau: int | None = None
    erreurs: dict[str, str] = field(default_factory=dict)
    introuvable: bool = False
    cree: bool = False
    est_tournoi: bool = False
    intitule: str = ""
    devenu_tournoi: bool = False      # un élément du programme vient de devenir tournoi
    devenu_element: bool = False      # un tournoi vient de redevenir élément

    @property
    def ok(self) -> bool:
        return not self.erreurs and not self.introuvable and self.id_creneau is not None


# ---------------------------------------------------------------------------
# Lecture de la saisie
# ---------------------------------------------------------------------------
def lire_debut(saisie: str) -> datetime | None:
    """
    Début saisi en heure locale (naïf). Accepte la valeur d'un champ
    `datetime-local` (« 2026-11-30T14:00 ») et, pour un navigateur qui n'a
    pas ce champ, « 30/11/2026 14:00 ». Lève ValueError si illisible.
    """
    texte = " ".join((saisie or "").split())
    try:
        return datetime.fromisoformat(texte)
    except ValueError:
        pass
    for motif in ("%d/%m/%Y %H:%M", "%d/%m/%Y %Hh%M", "%d/%m/%Y %Hh"):
        try:
            return datetime.strptime(texte, motif)
        except ValueError:
            continue
    raise ValueError(texte)


def lire_heure(saisie: str) -> time:
    """Heure saisie (« 15:30 », « 15h30 », « 15h »). Lève ValueError si illisible."""
    texte = (saisie or "").strip().lower().replace("h", ":")
    if texte.endswith(":"):
        texte += "00"
    return time.fromisoformat(texte)


def _vers_utc(local_naif: datetime) -> datetime:
    return local_naif.replace(tzinfo=FUSEAU_LOCAL).astimezone(FUSEAU_UTC)


def _iso(dt_utc: datetime) -> str:
    return dt_utc.isoformat(timespec="seconds")


def _entier(texte: str, champ: str, erreurs: dict[str, str]) -> int | None:
    """Entier ≥ 1, ou None si vide ; refus avec message sinon."""
    texte = (texte or "").strip()
    if not texte:
        return None
    # ASCII et borné : « ² » est un chiffre pour `isdigit` mais pas pour `int`,
    # et un nombre démesuré ne tient pas dans une colonne SQLite.
    if texte.isascii() and texte.isdigit() and len(texte) <= 9 and int(texte) >= 1:
        return int(texte)
    libelle, vide = _NOMBRES[champ]
    erreurs[champ] = MESSAGE_ENTIER.format(libelle=libelle, vide=vide)
    return None


def debut_et_duree(saisie: Saisie, erreurs: dict[str, str]) -> tuple[str | None, int | None]:
    """
    `(date_heure en UTC ISO, duree_min)` depuis le début et la fin saisis.

    La fin est une HEURE (champ `time` de la fiche) : plus tôt que le début,
    elle se comprend le lendemain (arbitrage 7 de la série, même règle que la
    trame) ; égale au début, elle est refusée. L'ancien formulaire du
    programme envoie une fin complète (jour et heure) : elle doit tomber après
    le début. L'ancien formulaire de tournoi envoie une durée en minutes.
    La durée se calcule en UTC : un passage à l'heure d'hiver dans la nuit
    compte pour ce qu'il dure vraiment.
    """
    debut_local = None
    if (saisie.date_heure or "").strip():
        try:
            debut_local = lire_debut(saisie.date_heure)
        except ValueError:
            erreurs["date_heure"] = MESSAGE_DEBUT_ILLISIBLE
            return None, None
    debut_utc = _vers_utc(debut_local) if debut_local else None

    if saisie.duree_min is not None:                 # ancien formulaire de tournoi
        duree = _entier(saisie.duree_min, "duree_min", erreurs)
        if "duree_min" in erreurs:                   # rattaché au début, seul champ d'heure
            erreurs["date_heure"] = erreurs.pop("duree_min")
        return (_iso(debut_utc) if debut_utc else None), duree

    fin_texte = (saisie.fin or "").strip()
    if not fin_texte:
        return (_iso(debut_utc) if debut_utc else None), None
    if debut_local is None:
        erreurs["fin"] = MESSAGE_FIN_SANS_DEBUT
        return None, None
    if "-" in fin_texte:                              # jour et heure (ancien formulaire)
        try:
            fin_local = lire_debut(fin_texte)
        except ValueError:
            erreurs["fin"] = MESSAGE_FIN_ILLISIBLE
            return _iso(debut_utc), None
        if fin_local <= debut_local:
            erreurs["fin"] = MESSAGE_FIN_EGALE if fin_local == debut_local else MESSAGE_FIN_AVANT
            return _iso(debut_utc), None
    else:
        try:
            heure = lire_heure(fin_texte)
        except ValueError:
            erreurs["fin"] = MESSAGE_FIN_ILLISIBLE
            return _iso(debut_utc), None
        fin_local = datetime.combine(debut_local.date(), heure.replace(second=0, microsecond=0))
        if fin_local.time() == debut_local.time().replace(second=0, microsecond=0):
            erreurs["fin"] = MESSAGE_FIN_EGALE
            return _iso(debut_utc), None
        if fin_local < debut_local:
            fin_local += timedelta(days=1)            # le lendemain
    duree = int((_vers_utc(fin_local) - debut_utc).total_seconds() // 60)
    return _iso(debut_utc), duree


# ---------------------------------------------------------------------------
# Pré-remplir la fiche depuis un créneau enregistré
# ---------------------------------------------------------------------------
def lire_creneau(conn: sqlite3.Connection, id_creneau: int) -> dict | None:
    """La ligne du créneau (toutes colonnes), ou None."""
    r = conn.execute("SELECT * FROM creneaux WHERE id_creneau = ?", (id_creneau,)).fetchone()
    return dict(r) if r is not None else None


def heure_locale(iso_utc: str | None) -> str:
    """`HH:MM` en heure locale d'un horodatage UTC ISO, ou ''. Format MACHINE :
    valeur du champ « Fin » de la fiche et colonne de la trame, jamais montré
    tel quel (pour l'affichage : `services.heure_locale`)."""
    try:
        return datetime.fromisoformat(iso_utc).astimezone(FUSEAU_LOCAL).strftime("%H:%M")
    except (TypeError, ValueError):
        return ""


def datetime_local(iso_utc: str | None) -> str:
    """Valeur d'un champ `datetime-local` (heure locale), ou ''."""
    try:
        return datetime.fromisoformat(iso_utc).astimezone(FUSEAU_LOCAL).strftime("%Y-%m-%dT%H:%M")
    except (TypeError, ValueError):
        return ""


def fin_iso(date_heure: str | None, duree_min: int | None) -> str | None:
    """Fin réelle (UTC ISO) d'un début et d'une durée, ou None."""
    if not date_heure or not duree_min:
        return None
    try:
        return _iso(datetime.fromisoformat(date_heure) + timedelta(minutes=duree_min))
    except (TypeError, ValueError):
        return None


def libelle_moment(iso_utc: str | None, reference: date | None = None) -> str:
    """« dimanche 30 novembre à 1h30 » (heure locale), ou ''. `reference` : voir `label_jour`."""
    try:
        local = datetime.fromisoformat(iso_utc).astimezone(FUSEAU_LOCAL)
    except (TypeError, ValueError):
        return ""
    return f"{label_jour(local.date(), reference)} à {format_heure(local)}"


def saisie_depuis_creneau(conn: sqlite3.Connection, c: dict) -> Saisie:
    """La fiche pré-remplie d'un créneau enregistré (règle du jeu et du titre : `creneaux`)."""
    jeu, titre = champs_jeu_et_titre(c["intitule"], c["jeu"])
    lieu = c["lieu_libre"] or ""
    if c["id_lieu"] is not None:
        r = conn.execute("SELECT nom FROM lieux_creneaux WHERE id_lieu = ?",
                         (c["id_lieu"],)).fetchone()
        lieu = r[0] if r else lieu
    return Saisie(
        jeu=jeu, titre=titre,
        id_type=str(c["id_type"] or ""),
        format=c["format"] or "",
        description=c["description"] or "",
        date_heure=datetime_local(c["date_heure"]),
        fin=heure_locale(fin_iso(c["date_heure"], c["duree_min"])),
        lieu=lieu,
        joueurs_max=str(c["joueurs_max"] or ""),
        boites=str(c["boites"] or ""),
        age=c["age"] or "",
        publics=[str(p["id_public"]) for p in publics_element(conn, c["id_creneau"])],
        est_tournoi=bool(c["est_tournoi"]),
        # Un élément du programme n'a pas d'inscription en ligne ; la case
        # garde le défaut d'un tournoi neuf (cochée), pour le jour où il en
        # devient un. Elle n'est écrite que pour un tournoi.
        inscription_en_ligne=bool(c["inscription_en_ligne"]) if c["est_tournoi"] else True,
        taille_equipe=str(c["taille_equipe"] or ""),
        **{col: c[col] or "" for col in interne.COLONNES},
    )


def compter_inscrits_et_rencontres(conn: sqlite3.Connection, id_creneau: int) -> int:
    """Inscriptions + rencontres d'un créneau : ce qui l'empêche de redevenir élément."""
    return conn.execute(
        "SELECT (SELECT COUNT(*) FROM inscriptions WHERE id_creneau = ?) "
        "     + (SELECT COUNT(*) FROM rencontres WHERE id_creneau = ?)",
        (id_creneau, id_creneau),
    ).fetchone()[0]


def nombre_inscrits(conn: sqlite3.Connection, id_creneau: int) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM inscriptions WHERE id_creneau = ?", (id_creneau,)
    ).fetchone()[0]


# ---------------------------------------------------------------------------
# Enregistrer = vérifier (sans rien écrire), puis écrire
# ---------------------------------------------------------------------------
@dataclass
class Verification:
    """Ce que rend `verifier` ; `ecrire` n'accepte qu'une vérification sans erreur."""
    id_creneau: int | None = None
    actuel: dict | None = None           # la ligne en base, None pour une création
    maj: dict = field(default_factory=dict)          # colonne -> valeur à écrire
    publics: list[int] | None = None     # None : le formulaire ne les envoie pas
    est_tournoi: bool = False
    erreurs: dict[str, str] = field(default_factory=dict)
    introuvable: bool = False

    @property
    def ok(self) -> bool:
        return not self.erreurs and not self.introuvable


def enregistrer(conn: sqlite3.Connection, id_creneau: int | None, saisie: Saisie, *,
                genre_attendu: bool | None = None) -> Resultat:
    """
    Crée (`id_creneau` None) ou modifie un créneau depuis une saisie.

    Args:
        genre_attendu: pour un ancien formulaire, `True` (tournoi) ou `False`
            (élément) : un créneau de l'autre genre n'est pas modifié et le
            résultat dit `introuvable` (même règle qu'au lot creneaux-2 : un
            formulaire resté ouvert pendant la mise à jour ne modifie pas le
            créneau d'un autre genre). None pour la fiche, qui sert les deux.

    Returns:
        `Resultat` : `erreurs` (champ -> message) quand la saisie est refusée,
        rien n'est alors écrit.
    """
    # Un seul verrou : ni inscrit ni gagnant ne peut s'ajouter entre la vérification
    # et l'écriture (un élément du programme porterait un nom que plus rien ne montre).
    with transaction(conn):
        v = verifier(conn, id_creneau, saisie, genre_attendu=genre_attendu)
        if v.introuvable:
            return Resultat(id_creneau=id_creneau, introuvable=True)
        if v.erreurs:
            return Resultat(id_creneau=id_creneau, erreurs=v.erreurs, est_tournoi=v.est_tournoi)
        res = ecrire(conn, v)
    if retire_une_porte(v):
        vider_le_journal_d_ecriture(conn)
    return res


def retire_une_porte(v: Verification) -> bool:
    """
    Cette écriture efface-t-elle ou remplace-t-elle un texte de porte ? L'ancien texte doit
    alors quitter aussi le journal d'écriture, une fois la transaction close.
    """
    return v.actuel is not None and any(
        c in v.maj and v.actuel[c] is not None and v.maj[c] != v.actuel[c]
        for c in interne.COLONNES)


def verifier(conn: sqlite3.Connection, id_creneau: int | None, saisie: Saisie, *,
             genre_attendu: bool | None = None) -> Verification:
    """
    Contrôle une saisie sans rien écrire (mêmes paramètres qu'`enregistrer`) :
    les erreurs par champ, ou les valeurs prêtes pour `ecrire`.
    """
    actuel = None
    if id_creneau is not None:
        actuel = lire_creneau(conn, id_creneau)
        if actuel is None or (genre_attendu is not None
                              and bool(actuel["est_tournoi"]) != genre_attendu):
            return Verification(id_creneau=id_creneau, introuvable=True)

    erreurs: dict[str, str] = {}
    maj: dict = {}

    # --- Genre -------------------------------------------------------------
    avant_tournoi = bool(actuel["est_tournoi"]) if actuel else None
    if saisie.donne("est_tournoi"):
        est_tournoi = bool(saisie.est_tournoi)
    else:
        est_tournoi = bool(avant_tournoi) if actuel else bool(genre_attendu)
    if actuel and avant_tournoi and not est_tournoi:
        n = compter_inscrits_et_rencontres(conn, id_creneau)
        if n:
            inscrits = nombre_inscrits(conn, id_creneau)
            erreurs["est_tournoi"] = MESSAGE_DECOCHER_AVEC_INSCRITS.format(
                n=inscrits or n,
                inscrits=("inscrit" if inscrits == 1 else "inscrits") if inscrits
                else ("rencontre" if n == 1 else "rencontres"))
        elif actuel["gagnant"] is not None or actuel["id_inscription_gagnante"] is not None:
            erreurs["est_tournoi"] = MESSAGE_DECOCHER_AVEC_GAGNANT

    # --- Quoi --------------------------------------------------------------
    if saisie.donne("jeu") or saisie.donne("titre"):
        jeu = saisie.jeu if saisie.donne("jeu") else (actuel["jeu"] if actuel else "")
        titre = saisie.titre if saisie.donne("titre") else ""
        intitule, jeu_net = intitule_et_jeu(jeu, titre)
        if not intitule:
            erreurs["jeu"] = MESSAGE_NOM_VIDE
        maj["intitule"] = intitule
        if saisie.donne("jeu"):
            maj["jeu"] = jeu_net
    if saisie.donne("id_type"):
        v = (saisie.id_type or "").strip()
        maj["id_type"] = int(v) if v.isdigit() else None
    if saisie.donne("format"):
        maj["format"] = saisie.format if saisie.format in models.FORMATS else None
    elif saisie.par_equipes is not None:              # ancienne case « par équipes »
        format_avant = actuel["format"] if actuel else None
        maj["format"] = "equipes" if saisie.par_equipes else (
            format_avant if format_avant != "equipes" else None)
    if saisie.donne("description"):
        maj["description"] = (saisie.description or "").strip() or None

    # --- Quand, où ---------------------------------------------------------
    if saisie.donne("date_heure"):
        date_heure, duree = debut_et_duree(saisie, erreurs)
        maj["date_heure"] = date_heure
        # Ni début ni fin en modification : la durée enregistrée reste (un
        # tournoi d'avant sans date garde la sienne, que la fiche ne montre pas).
        vide = not (saisie.date_heure or "").strip() and not (saisie.fin or "").strip() \
            and saisie.duree_min is None
        if not (vide and actuel):
            maj["duree_min"] = duree
    if saisie.donne("lieu"):
        maj["id_lieu"], maj["lieu_libre"] = lieu_saisi(conn, saisie.lieu)

    # --- Pour qui, combien -------------------------------------------------
    if saisie.donne("joueurs_max"):
        maj["joueurs_max"] = _entier(saisie.joueurs_max, "joueurs_max", erreurs)
    if saisie.donne("boites"):
        maj["boites"] = _entier(saisie.boites, "boites", erreurs)
    if saisie.donne("age"):
        maj["age"] = (saisie.age or "").strip() or None

    # --- Tournoi -----------------------------------------------------------
    format_final = maj.get("format", actuel["format"] if actuel else None)
    par_equipes = format_final == "equipes"
    if est_tournoi:
        if saisie.donne("inscription_en_ligne"):
            maj["inscription_en_ligne"] = 1 if saisie.inscription_en_ligne else 0
        if saisie.donne("format") or saisie.par_equipes is not None:
            maj["par_equipes"] = 1 if par_equipes else 0
        if saisie.donne("taille_equipe"):
            taille = _entier(saisie.taille_equipe, "taille_equipe", erreurs)
            if taille is not None and not par_equipes:
                if saisie.donne("format"):
                    # La fiche refuse : choisir Équipes ou vider le champ.
                    erreurs.setdefault("format", MESSAGE_EQUIPES_SANS_FORMAT)
                taille = None   # l'ancienne case « par équipes » l'ignorait
            maj["taille_equipe"] = taille if par_equipes else None
    else:
        # Un élément du programme n'a ni inscription ni équipes.
        maj.update(inscription_en_ligne=0, par_equipes=0, taille_equipe=None)

    # --- Organisation interne (portes, lot creneaux-7) ----------------------
    maj.update(interne.lire_saisie(
        {c: getattr(saisie, c) for c in interne.COLONNES if saisie.donne(c)}, erreurs))

    publics = [int(p) for p in saisie.publics if str(p).strip().isdigit()]
    return Verification(
        id_creneau=id_creneau, actuel=actuel, maj=maj, erreurs=erreurs,
        est_tournoi=est_tournoi, publics=publics if saisie.donne("publics") else None,
    )


def ecrire(conn: sqlite3.Connection, v: Verification) -> Resultat:
    """
    Écrit un créneau vérifié, en une transaction (créneau et publics). Appelé
    dans une transaction déjà ouverte (l'import), il s'y greffe : c'est elle
    qui committe ou annule tout.
    """
    if not v.ok:
        raise ValueError("ecrire attend une vérification sans erreur")
    id_creneau, actuel, est_tournoi = v.id_creneau, v.actuel, v.est_tournoi
    with transaction(conn):
        if actuel is None:
            nouvel_id = _inserer(conn, v.maj, est_tournoi)
            if v.publics:
                definir_publics(conn, nouvel_id, v.publics)
            return Resultat(id_creneau=nouvel_id, cree=True, est_tournoi=est_tournoi,
                            intitule=v.maj.get("intitule", ""))

        maj = dict(v.maj)
        avant_tournoi = bool(actuel["est_tournoi"])
        if est_tournoi and not avant_tournoi:
            # Un élément devient tournoi : inscriptions à zéro (il n'en a pas),
            # publication GARDÉE, déroulé `prevu` (un élément publié devenu
            # tournoi est donc ANNONCÉ : il reste public, voir
            # `creneaux.ETATS_TOURNOI_VERS_CRENEAU`).
            maj.update(est_tournoi=1, etat_tournoi=models.ETAT_TOURNOI_DEFAUT,
                       mode_scoring=None, nb_rondes=None, bo3=0, restriction_nombre=None)
        elif avant_tournoi and not est_tournoi:
            # Un tournoi sans inscrit ni rencontre redevient élément.
            maj.update(est_tournoi=0, etat_tournoi=None, mode_scoring=None,
                       nb_rondes=None, bo3=0, restriction_nombre=None)
        maj["date_modification"] = maintenant()
        assignations = ", ".join(f"{c} = ?" for c in maj)
        conn.execute(f"UPDATE creneaux SET {assignations} WHERE id_creneau = ?",
                     (*maj.values(), id_creneau))
        if v.publics is not None:
            definir_publics(conn, id_creneau, v.publics)
    return Resultat(
        id_creneau=id_creneau, est_tournoi=est_tournoi,
        intitule=maj.get("intitule", actuel["intitule"]),
        devenu_tournoi=est_tournoi and not avant_tournoi,
        devenu_element=avant_tournoi and not est_tournoi,
    )


# Colonnes qu'une création écrit, dans l'ordre de l'INSERT. Mêmes valeurs par
# défaut que `services._inserer_tournoi` et `programme._inserer_element` : un
# créneau créé par la fiche est, à valeurs égales, la même ligne qu'avant.
_COLONNES_CREATION = (
    "intitule", "jeu", "description", "id_type", "format", "date_heure",
    "duree_min", "id_lieu", "lieu_libre", "boites", "joueurs_max", "age",
    "inscription_en_ligne", "par_equipes", "taille_equipe",
    *interne.COLONNES,
)


def _inserer(conn: sqlite3.Connection, valeurs: dict, est_tournoi: bool) -> int:
    """Écrit un créneau neuf en brouillon (déroulé `prevu` pour un tournoi). Ne committe pas."""
    if est_tournoi:
        etat, etat_tournoi = ETATS_TOURNOI_VERS_CRENEAU["brouillon"]
    else:
        etat, etat_tournoi = "brouillon", None
    ligne = {c: valeurs.get(c) for c in _COLONNES_CREATION}
    ligne["inscription_en_ligne"] = ligne["inscription_en_ligne"] or 0
    ligne["par_equipes"] = ligne["par_equipes"] or 0
    colonnes = ", ".join(ligne)
    marques = ", ".join("?" for _ in ligne)
    cur = conn.execute(
        f"INSERT INTO creneaux ({colonnes}, etat, etat_tournoi, est_tournoi, bo3, "
        f"date_creation) VALUES ({marques}, ?, ?, ?, 0, ?)",
        (*ligne.values(), etat, etat_tournoi, 1 if est_tournoi else 0, maintenant()),
    )
    return int(cur.lastrowid)


# ---------------------------------------------------------------------------
# Dupliquer
# ---------------------------------------------------------------------------
# Colonnes recopiées par la duplication : tout ce qui décrit le créneau. Ne
# sont PAS recopiés : l'état (la copie naît en brouillon), le déroulé et le
# scoring d'un tournoi (ils se choisissent au lancement de chaque séance),
# la « Réf » de la trame, l'origine (anciens identifiants), les inscriptions
# et rencontres, et JAMAIS les colonnes portes (`gagnant`, ni les deux de `interne` :
# l'organisation d'une séance ne vaut pas pour la suivante, et une copie qu'on n'a pas
# vue naître serait un nom de plus à purger). Le lieu est recopié tel quel
# (`id_lieu`, `lieu_libre`), comme au lot creneaux-2 (arbitrage 10).
_COLONNES_RECOPIEES = (
    "intitule", "jeu", "description", "id_type", "format", "duree_min",
    "id_lieu", "lieu_libre", "boites", "joueurs_max", "age", "est_tournoi",
    "inscription_en_ligne", "par_equipes", "taille_equipe",
)


def dupliquer(conn: sqlite3.Connection, id_creneau: int,
              date_heure: str | None) -> int | None:
    """
    Copie d'un créneau au début `date_heure` (UTC ISO, ou None), en brouillon,
    sans inscrit ; publics et jeux liés suivent. None si la source n'existe pas.
    La fin suit : la durée est recopiée.
    """
    c = lire_creneau(conn, id_creneau)
    if c is None:
        return None
    if c["est_tournoi"]:
        etat, etat_tournoi = ETATS_TOURNOI_VERS_CRENEAU["brouillon"]
    else:
        etat, etat_tournoi = "brouillon", None
    colonnes = ", ".join(_COLONNES_RECOPIEES)
    cur = conn.execute(
        f"INSERT INTO creneaux ({colonnes}, date_heure, etat, etat_tournoi, bo3, "
        f"date_creation) SELECT {colonnes}, ?, ?, ?, 0, ? FROM creneaux "
        "WHERE id_creneau = ?",
        (date_heure, etat, etat_tournoi, maintenant(), id_creneau),
    )
    nouveau = int(cur.lastrowid)
    # Jeux liés recopiés dans leur ordre (`programme.lier_jeu` ne vise que les
    # éléments du programme ; une copie de tournoi garde aussi les siens).
    conn.execute(
        "INSERT OR IGNORE INTO creneaux_jeux (id_creneau, reference_titre) "
        "SELECT ?, reference_titre FROM creneaux_jeux WHERE id_creneau = ? ORDER BY rowid",
        (nouveau, id_creneau),
    )
    conn.commit()
    definir_publics(conn, nouveau, [p["id_public"] for p in publics_element(conn, id_creneau)])
    return nouveau
