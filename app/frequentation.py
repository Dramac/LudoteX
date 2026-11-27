"""
Fréquentation des rendez-vous hors événement — compter et faire le bilan
(série soirees, lot 2 ; conception : `docs/conception-rendez-vous.md` § 9).

DES TOTAUX, JAMAIS UNE PERSONNE
-------------------------------
Deux colonnes de `rendez_vous` (`models.SCHEMA_RENDEZ_VOUS`) : `presents` et
`premieres_venues`. Aucune liste nominative, aucune carte de fidélité, même
« anonyme » : suivre les venues d'une personne la rend identifiable
(arbitrage 1 de la série). « Dont première venue » donne une idée de la
fidélisation sans rien savoir de personne.

`NULL` VEUT DIRE « PAS ENCORE COMPTÉ », QUI N'EST PAS 0. Les deux colonnes
sont NULL ensemble ou renseignées ensemble. Un rendez-vous pas encore compté
n'entre dans aucune somme ni aucune moyenne : le bilan dit combien il en
manque, et les liste pour qu'on les complète.

DEUX FAÇONS DE COMPTER, UN SEUL CHIFFRE STOCKÉ (arbitrage 14)
-------------------------------------------------------------
- au fil de l'eau, `compter` : « + 1 présent », « + 1 première venue » (une
  première venue est aussi un présent) et leurs « − 1 », chacun défaisant
  le « + » de sa ligne. Incrément ATOMIQUE en SQL sous
  `services.transaction` : deux membres du bureau qui comptent sur deux
  téléphones ne s'écrasent jamais ;
- le total saisi directement, `saisir` : en fin de rendez-vous, le
  lendemain, ou pour corriger. Deux champs vidés remettent à « pas encore
  compté » : c'est le seul moyen d'effacer un comptage fait par erreur.

Compter ne change ni `retouche` ni `version` : le `.ics` public n'en dit rien.

QUAND COMPTER
-------------
- Pas un rendez-vous annulé (la route propose « Rétablir » en un geste).
- Pas un rendez-vous FUTUR : après aujourd'hui et pas encore « en cours ».
  Ainsi `rendez_vous._retirer_futurs`, qui ne retire que des rendez-vous
  datés après aujourd'hui et non retouchés, ne peut jamais effacer un
  comptage.
- « En cours » se déduit de l'horaire, jamais d'une bascule à oublier
  ouverte (arbitrage 8) : de `MARGE_AVANT` avant le début à `MARGE_APRES`
  après la fin.

INVARIANTS
----------
- Tout vit dans la base de PRÊT ; rien n'importe `app.tournoi` ni
  `app.planning`.
- Aucune journalisation ici : seules les routes journalisent.
- Rien ne lève brutalement : un geste refusé rend un CODE (que la route
  traduit en phrase), une saisie refusée lève `rendez_vous.SaisieRefusee`.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta

from app import comptoir, rendez_vous, services
from app.rendez_vous import MOIS, SaisieRefusee, TYPES, libelle_frequentation
from app.services import FUSEAU_LOCAL, pluriel

# ---------------------------------------------------------------------------
# Vocabulaire (le wiki cite ces libellés mot pour mot)
# ---------------------------------------------------------------------------
LIBELLE_PRESENTS = "Présents"
LIBELLE_PREMIERES = "Dont première venue"
SERIE_DEJA_VENUS = "Déjà venus"
SERIE_PREMIERES = "Premières venues"

# Au-delà, c'est une faute de frappe (« 120 » tapé « 1200 »…). Assez haut
# pour un événement extérieur (une fête de quartier, un forum) qui dépasse
# le millier ; le compteur s'arrête aussi là.
BORNE = 5000

# Le rendez-vous « en cours » : d'une heure avant le début (on installe, les
# premiers arrivent) à trois heures après la fin (on compte en rangeant, ou
# en rentrant). Au-delà, on le retrouve sur sa fiche, qui compte toujours.
MARGE_AVANT = timedelta(hours=1)
MARGE_APRES = timedelta(hours=3)

GESTES = ("plus", "moins", "plus_premiere", "moins_premiere")

# Le graphique du bilan : au-delà de ce nombre de mois, la phrase et le
# tableau, pas de graphique (patron de `comptoir.MAX_JOURS`).
MAX_MOIS_GRAPHIQUE = 36


# ---------------------------------------------------------------------------
# Quand compter
# ---------------------------------------------------------------------------
def maintenant() -> datetime:
    """L'instant LOCAL courant (Europe/Paris), aware."""
    return datetime.now(FUSEAU_LOCAL)


def en_cours(rdv, instant: datetime) -> bool:
    """Non annulé, et `instant` entre début − `MARGE_AVANT` et fin + `MARGE_APRES`, inclus."""
    if rdv["annule"]:
        return False
    debut, fin = rendez_vous.instants(rdv)
    return debut - MARGE_AVANT <= instant <= fin + MARGE_APRES


def rendez_vous_en_cours(conn: sqlite3.Connection, instant: datetime | None = None) -> list[dict]:
    """
    Les rendez-vous en cours à `instant`, du plus tôt. Cherchés de la veille
    (un rendez-vous qui passe minuit, plus la marge) au lendemain (un
    rendez-vous qui commence juste après minuit, moins la marge).
    """
    instant = instant or maintenant()
    jour = instant.date()
    candidats = rendez_vous.lister(conn, depuis=jour - timedelta(days=1),
                                   jusqu_au=jour + timedelta(days=1))
    return [r for r in candidats if en_cours(r, instant)]


def refus_comptage(rdv, instant: datetime | None = None) -> str | None:
    """
    None si on peut compter ce rendez-vous ; sinon le code du refus :
    « annule », ou « futur » (après aujourd'hui et pas encore en cours).
    """
    instant = instant or maintenant()
    if rdv["annule"]:
        return "annule"
    if rdv["date"] > instant.date().isoformat() and not en_cours(rdv, instant):
        return "futur"
    return None


# ---------------------------------------------------------------------------
# Compter au fil de l'eau
# ---------------------------------------------------------------------------
def compter(conn: sqlite3.Connection, id_rendez_vous: int, geste: str, *,
            instant: datetime | None = None) -> str:
    """
    Un geste du compteur, ATOMIQUE : la lecture et l'écriture se font sous le
    verrou d'écriture (`services.transaction`, `BEGIN IMMEDIATE`), et
    l'écriture elle-même est un incrément SQL (`COALESCE(presents, 0) + 1`),
    jamais une valeur calculée en Python et réécrite.

    Chaque « − » défait le « + » de sa ligne :
    - « plus » : un présent de plus (les premières venues passent de
      « pas encore compté » à 0) ;
    - « plus_premiere » : une première venue de plus, donc un présent de plus ;
    - « moins » : un présent de moins ; si tous les présents étaient des
      premières venues, les deux baissent (les premières venues font partie
      des présents) ;
    - « moins_premiere » : une première venue de moins, donc un présent de moins.

    Returns:
        Le code du résultat, que la route traduit en phrase (`PHRASES`) :
        « plus », « plus_premiere », « moins », « moins_aussi_premiere »,
        « moins_premiere » quand le geste a compté ; « rien_a_retirer »,
        « aucune_premiere », « borne », « annule », « futur », « disparu »,
        « geste_inconnu » quand rien n'a changé.
    """
    if geste not in GESTES:
        return "geste_inconnu"
    with services.transaction(conn):
        rdv = conn.execute(
            "SELECT date, heure_debut, heure_fin, annule, presents, premieres_venues "
            "FROM rendez_vous WHERE id_rendez_vous = ?", (id_rendez_vous,)).fetchone()
        if rdv is None:
            return "disparu"
        refus = refus_comptage(rdv, instant)
        if refus:
            return refus
        presents = rdv["presents"] or 0
        premieres = rdv["premieres_venues"] or 0
        if geste in ("plus", "plus_premiere") and presents >= BORNE:
            return "borne"
        if geste == "plus":
            sql = ("presents = COALESCE(presents, 0) + 1, "
                   "premieres_venues = COALESCE(premieres_venues, 0)")
            code = "plus"
        elif geste == "plus_premiere":
            sql = ("presents = COALESCE(presents, 0) + 1, "
                   "premieres_venues = COALESCE(premieres_venues, 0) + 1")
            code = "plus_premiere"
        elif geste == "moins":
            if presents == 0:
                return "rien_a_retirer"
            # MIN : si tous étaient des premières venues, les deux baissent.
            sql = ("presents = presents - 1, "
                   "premieres_venues = MIN(premieres_venues, presents - 1)")
            code = "moins_aussi_premiere" if premieres >= presents else "moins"
        else:
            if premieres == 0:
                return "aucune_premiere"
            sql = "presents = presents - 1, premieres_venues = premieres_venues - 1"
            code = "moins_premiere"
        conn.execute(f"UPDATE rendez_vous SET {sql} WHERE id_rendez_vous = ?",
                     (id_rendez_vous,))
    return code


# ---------------------------------------------------------------------------
# Le total saisi directement
# ---------------------------------------------------------------------------
def _lire_nombre(valeur: str | None) -> tuple[int | None, str | None]:
    """'12' → (12, None) ; '' → (None, None) ; illisible → (None, phrase)."""
    v = (valeur or "").strip()
    if not v:
        return None, None
    if not v.isdigit():
        return None, "Indiquez un nombre entier, 0 ou plus (sans virgule ni signe)."
    n = int(v)
    if n > BORNE:
        return None, (f"Au-delà de {BORNE}, c'est sans doute une faute de frappe : "
                      "vérifiez le nombre.")
    return n, None


def saisir(conn: sqlite3.Connection, id_rendez_vous: int, presents: str | None,
           premieres_venues: str | None, *, instant: datetime | None = None) -> str:
    """
    Enregistre le total d'un rendez-vous, saisi tel quel (il remplace ce que
    le compteur avait atteint).

    - les deux champs vides : retour à « pas encore compté » (NULL) ;
    - présents renseignés, premières venues vides : 0 première venue ;
    - premières venues sans présents, plus de premières venues que de
      présents, un nombre illisible, négatif ou au-delà de `BORNE` :
      `SaisieRefusee`, une phrase par champ, rien n'est écrit.

    Returns:
        « saisi », « efface », « rien » (aucun changement), ou le code d'un
        refus qui ne tient pas au formulaire : « annule », « futur »,
        « disparu ».
    """
    erreurs: dict[str, str] = {}
    p, phrase_p = _lire_nombre(presents)
    v, phrase_v = _lire_nombre(premieres_venues)
    if phrase_p:
        erreurs["presents"] = phrase_p
    if phrase_v:
        erreurs["premieres_venues"] = phrase_v
    if not erreurs:
        if p is None and v is not None:
            erreurs["presents"] = ("Indiquez aussi le nombre de présents, ou videz les "
                                   "deux champs pour revenir à « pas encore compté ».")
        elif p is not None and v is not None and v > p:
            erreurs["premieres_venues"] = (
                f"Les premières venues font partie des présents : {p} au plus.")
    if erreurs:
        raise SaisieRefusee(erreurs)
    if p is not None and v is None:
        v = 0
    with services.transaction(conn):
        rdv = conn.execute(
            "SELECT date, heure_debut, heure_fin, annule, presents, premieres_venues "
            "FROM rendez_vous WHERE id_rendez_vous = ?", (id_rendez_vous,)).fetchone()
        if rdv is None:
            return "disparu"
        refus = refus_comptage(rdv, instant)
        if refus:
            return refus
        if (rdv["presents"], rdv["premieres_venues"]) == (p, v):
            return "rien"
        conn.execute("UPDATE rendez_vous SET presents = ?, premieres_venues = ? "
                     "WHERE id_rendez_vous = ?", (p, v, id_rendez_vous))
    return "efface" if p is None else "saisi"


# ---------------------------------------------------------------------------
# La période du bilan
# ---------------------------------------------------------------------------
# Une saison va de septembre à août (le rythme d'une association). Le mois
# de départ n'est pas réglable : à confirmer avec le bureau (compte rendu du
# lot soirees-2).
MOIS_DEBUT_SAISON = 9


def _premier_du_mois(jour: date) -> date:
    return jour.replace(day=1)


def _dernier_du_mois(jour: date) -> date:
    return rendez_vous.ajouter_mois(_premier_du_mois(jour), 1) - timedelta(days=1)


def raccourcis(jour: date) -> list[dict]:
    """
    Les raccourcis de période, dans l'ordre de l'écran : les 12 derniers mois
    (le mois en cours et les onze d'avant, entiers), l'année civile en cours
    et la précédente, la saison en cours et la précédente.
    """
    debut_saison = jour.year if jour.month >= MOIS_DEBUT_SAISON else jour.year - 1
    liste = [{"code": "12-mois", "libelle": "12 derniers mois",
              "du": rendez_vous.ajouter_mois(_premier_du_mois(jour), -11),
              "au": _dernier_du_mois(jour)}]
    for annee in (jour.year, jour.year - 1):
        liste.append({"code": f"annee-{annee}", "libelle": f"Année {annee}",
                      "du": date(annee, 1, 1), "au": date(annee, 12, 31)})
    for annee in (debut_saison, debut_saison - 1):
        liste.append({"code": f"saison-{annee}", "libelle": f"Saison {annee}-{annee + 1}",
                      "du": date(annee, MOIS_DEBUT_SAISON, 1),
                      "au": date(annee + 1, MOIS_DEBUT_SAISON, 1) - timedelta(days=1)})
    return liste


RACCOURCI_DEFAUT = "12-mois"


def choisir_periode(raccourci: str | None, du: str | None, au: str | None,
                    jour: date) -> dict:
    """
    La période demandée, jamais une erreur : un raccourci connu l'emporte ;
    sinon les deux dates ; une date illisible ou absente ramène au
    raccourci par défaut, des dates inversées sont remises dans l'ordre —
    avec une phrase qui le dit (`note`).

    Returns:
        {"du": date, "au": date, "raccourci": code ou None, "libelle": texte,
         "note": phrase ou None}
    """
    liste = raccourcis(jour)
    par_code = {r["code"]: r for r in liste}
    note = None
    if raccourci in par_code:
        r = par_code[raccourci]
        return {"du": r["du"], "au": r["au"], "raccourci": r["code"],
                "libelle": f"{r['libelle']} ({_libelle_dates(r['du'], r['au'])})",
                "note": None}
    d, a = rendez_vous.lire_date(du), rendez_vous.lire_date(au)
    if (du or au) and (d is None or a is None):
        note = ("Les dates n'ont pas pu être lues : voici les 12 derniers mois. "
                "Choisissez deux dates, ou un raccourci.")
    if d is None or a is None:
        r = par_code[RACCOURCI_DEFAUT]
        return {"du": r["du"], "au": r["au"], "raccourci": r["code"],
                "libelle": f"{r['libelle']} ({_libelle_dates(r['du'], r['au'])})",
                "note": note}
    d, a = date.fromisoformat(d), date.fromisoformat(a)
    if d > a:
        d, a = a, d
        note = "Les deux dates étaient inversées : elles ont été remises dans l'ordre."
    return {"du": d, "au": a, "raccourci": None, "libelle": _libelle_dates(d, a),
            "note": note}


def _libelle_dates(du: date, au: date) -> str:
    return f"du {_jour_court(du)} au {_jour_court(au)}"


def _jour_court(d: date) -> str:
    return f"{'1er' if d.day == 1 else d.day} {MOIS[d.month]} {d.year}"


# ---------------------------------------------------------------------------
# Le bilan
# ---------------------------------------------------------------------------
LIBELLE_PONCTUELS = "Rendez-vous ponctuels"
ETAT_COMPTE, ETAT_A_COMPLETER, ETAT_A_VENIR, ETAT_ANNULE = (
    "compte", "a_completer", "a_venir", "annule")
LIBELLES_ETATS = {ETAT_COMPTE: "Compté", ETAT_A_COMPLETER: "Pas encore compté",
                  ETAT_A_VENIR: "À venir", ETAT_ANNULE: "Annulé"}


def etat(rdv: dict, jour: date) -> str:
    """Annulé, compté, à venir (après `jour`), sinon pas encore compté."""
    if rdv["annule"]:
        return ETAT_ANNULE
    if rdv["presents"] is not None:
        return ETAT_COMPTE
    if rdv["date"] > jour.isoformat():
        return ETAT_A_VENIR
    return ETAT_A_COMPLETER


def _ligne(libelle: str, rdvs: list[dict]) -> dict:
    """
    Les chiffres d'un groupe de rendez-vous NON ANNULÉS : seuls les comptés
    entrent dans les sommes et la moyenne ; les autres sont dénombrés à part.
    `moyenne` et `part` sont None quand rien n'est compté (jamais 0).
    """
    comptes = [r for r in rdvs if r["etat"] == ETAT_COMPTE]
    presents = sum(r["presents"] for r in comptes)
    premieres = sum(r["premieres_venues"] for r in comptes)
    return {
        "libelle": libelle,
        "comptes": len(comptes),
        "a_completer": sum(1 for r in rdvs if r["etat"] == ETAT_A_COMPLETER),
        "a_venir": sum(1 for r in rdvs if r["etat"] == ETAT_A_VENIR),
        "presents": presents if comptes else None,
        "premieres": premieres if comptes else None,
        "deja_venus": presents - premieres if comptes else None,
        "moyenne": presents / len(comptes) if comptes else None,
        "part": premieres / presents if comptes and presents else None,
    }


def _mois_de(du: date, au: date) -> list[date]:
    """Le premier jour de chaque mois de la période, dans l'ordre."""
    mois, courant = [], _premier_du_mois(du)
    while courant <= au:
        mois.append(courant)
        courant = rendez_vous.ajouter_mois(courant, 1)
    return mois


def bilan(conn: sqlite3.Connection, du: date, au: date, jour: date | None = None) -> dict:
    """
    Les chiffres de la période `du`–`au` (inclus), sur les rendez-vous NON
    ANNULÉS ; les annulés sont dénombrés et listés à part, même comptés
    avant leur annulation.

    Returns:
        {"synthese": ligne, "par_mois", "par_lieu", "par_regulier", "par_type":
         [ligne…], "a_completer": [rdv…], "annules": [rdv…],
         "rendez_vous": [rdv…] (tous, avec leur `etat`)}
        Une ligne : voir `_ligne`. Un mois sans rendez-vous a sa ligne (la
        tendance), à zéro rendez-vous, chiffres None.
    """
    jour = jour or rendez_vous.aujourd_hui()
    tous = rendez_vous.lister(conn, depuis=du, jusqu_au=au)
    for r in tous:
        r["etat"] = etat(r, jour)
        r["etat_txt"] = LIBELLES_ETATS[r["etat"]]
    tenus = [r for r in tous if r["etat"] != ETAT_ANNULE]

    def grouper(cle, libelle, ordre=None) -> list[dict]:
        groupes: dict = {}
        for r in tenus:
            groupes.setdefault(cle(r), []).append(r)
        cles = ordre if ordre is not None else sorted(
            groupes, key=lambda k: (k is None, libelle(k, groupes[k]).casefold()))
        return [_ligne(libelle(k, groupes[k]), groupes[k]) for k in cles if k in groupes]

    par_mois = []
    for premier in _mois_de(du, au):
        cle = premier.isoformat()[:7]
        ligne = _ligne(rendez_vous.libelle_mois(premier.isoformat()),
                       [r for r in tenus if r["date"][:7] == cle])
        ligne["mois"] = premier
        par_mois.append(ligne)

    return {
        "du": du, "au": au,
        "synthese": _ligne("Total", tenus),
        "par_mois": par_mois,
        "par_lieu": grouper(lambda r: r["id_lieu"], lambda k, g: g[0]["lieu_nom"]),
        "par_regulier": grouper(lambda r: r["id_regulier"],
                                lambda k, g: g[0]["regulier_nom"] if k else LIBELLE_PONCTUELS),
        "par_type": grouper(lambda r: r["type"], lambda k, g: TYPES[k], ordre=list(TYPES)),
        "a_completer": [r for r in tenus if r["etat"] == ETAT_A_COMPLETER],
        "annules": [r for r in tous if r["etat"] == ETAT_ANNULE],
        "rendez_vous": tous,
    }


def nombre(valeur, decimales: int = 0) -> str:
    """12.25 → « 12,3 » ; None → « — » (rien de compté : jamais 0)."""
    if valeur is None:
        return "—"
    if decimales == 0:
        return str(round(valeur))
    return f"{valeur:.{decimales}f}".replace(".", ",")


def pourcentage(valeur) -> str:
    """0.183 → « 18 % » (espace insécable) ; None → « — »."""
    return "—" if valeur is None else f"{round(valeur * 100)} %"


def phrase_synthese(s: dict) -> str:
    """La phrase de tête du bilan, celle d'un dossier de subvention."""
    if not s["comptes"]:
        return "Aucun rendez-vous compté sur la période."
    return (f"{s['presents']} {pluriel(s['presents'], 'présent', 'présents')} sur "
            f"{s['comptes']} {pluriel(s['comptes'], 'rendez-vous compté', 'rendez-vous comptés')}"
            f", soit {nombre(s['moyenne'], 1)} en moyenne ; dont {s['premieres']} "
            f"{pluriel(s['premieres'], 'première venue', 'premières venues')} "
            f"({pourcentage(s['part'])}).")


def phrase_manquants(s: dict) -> str | None:
    """Combien de rendez-vous passés ne sont pas encore comptés, ou None."""
    n = s["a_completer"]
    if not n:
        return None
    if n == 1:
        return ("1 rendez-vous passé n'est pas encore compté : il n'entre dans "
                "aucun total ni aucune moyenne.")
    return (f"{n} rendez-vous passés ne sont pas encore comptés : ils n'entrent "
            "dans aucun total ni aucune moyenne.")


# ---------------------------------------------------------------------------
# Le graphique de la tendance (docs/ui-composants.md § 20)
# ---------------------------------------------------------------------------
TITRE_GRAPHIQUE = "Présents par mois"
TITRE_TABLEAU_MOIS = "Les chiffres par mois"
LARGEUR_BARRE = 28
PAS_MOIS = 48
MARGE_GAUCHE = 40
MARGE_DROITE = 16
MARGE_HAUT = 24
MARGE_BAS = 40
HAUTEUR = 160
MOIS_COURTS = ("", "janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août",
               "sept.", "oct.", "nov.", "déc.")


def _r(valeur: float) -> float:
    return round(valeur, 1)


def titre_mois(ligne: dict) -> str:
    """La bulle d'un mois : « Novembre 2026 : 34 présents, dont 6 premières venues (3 rendez-vous comptés) »."""
    if not ligne["comptes"]:
        return f"{ligne['libelle']} : aucun rendez-vous compté"
    return (f"{ligne['libelle']} : "
            f"{libelle_frequentation(ligne['presents'], ligne['premieres'])} "
            f"({ligne['comptes']} {pluriel(ligne['comptes'], 'rendez-vous compté', 'rendez-vous comptés')})")


def geometrie(par_mois: list[dict]) -> dict | None:
    """
    Les positions du graphique, calculées ici pour être testées : le gabarit
    et le PDF ne font que les poser. Barres EMPILÉES par mois — déjà venus
    (plein) en bas, premières venues (hachuré) dessus : ensemble, les
    présents. Un seul axe, depuis 0 (`comptoir.graduations`).

    None quand il n'y a rien à dessiner : aucun rendez-vous compté, ou plus
    de `MAX_MOIS_GRAPHIQUE` mois (le tableau reste).
    """
    if not par_mois or len(par_mois) > MAX_MOIS_GRAPHIQUE \
            or not any(m["comptes"] for m in par_mois):
        return None
    maximum = max(m["presents"] or 0 for m in par_mois)
    ticks = comptoir.graduations(maximum)
    haut = ticks[-1]
    base = MARGE_HAUT + HAUTEUR
    largeur = MARGE_GAUCHE + PAS_MOIS * len(par_mois) + MARGE_DROITE
    barres, mois, annees, survols = [], [], [], []
    pic = None
    for i, m in enumerate(par_mois):
        x = MARGE_GAUCHE + (PAS_MOIS - LARGEUR_BARRE) / 2 + i * PAS_MOIS
        centre = _r(x + LARGEUR_BARRE / 2)
        titre = titre_mois(m)
        if m["comptes"]:
            h_deja = HAUTEUR * m["deja_venus"] / haut
            h_prem = HAUTEUR * m["premieres"] / haut
            barres.append({"x": _r(x), "y": _r(base - h_deja), "largeur": LARGEUR_BARRE,
                           "hauteur": _r(h_deja), "serie": "plein"})
            barres.append({"x": _r(x), "y": _r(base - h_deja - h_prem),
                           "largeur": LARGEUR_BARRE, "hauteur": _r(h_prem),
                           "serie": "hachuree"})
            if m["presents"] and (pic is None or m["presents"] > pic["presents"]):
                pic = {"x": centre, "y": _r(base - h_deja - h_prem - 5),
                       "presents": m["presents"]}
        mois.append({"x": centre, "texte": MOIS_COURTS[m["mois"].month]})
        if i == 0 or m["mois"].month == 1:
            annees.append({"x": centre, "texte": str(m["mois"].year)})
        survols.append({"x": _r(MARGE_GAUCHE + i * PAS_MOIS), "y": MARGE_HAUT,
                        "largeur": PAS_MOIS, "hauteur": HAUTEUR, "titre": titre})
    return {
        "largeur": largeur, "hauteur": MARGE_HAUT + HAUTEUR + MARGE_BAS,
        "gauche": MARGE_GAUCHE, "droite": largeur - MARGE_DROITE,
        "base": base, "haut_trace": MARGE_HAUT,
        "y_mois": base + 16, "y_annees": base + 31,
        "graduations": [{"valeur": t, "y": _r(base - HAUTEUR * t / haut)} for t in ticks],
        "barres": barres, "mois": mois, "annees": annees, "survols": survols,
        "etiquettes": ([{"x": pic["x"], "y": pic["y"], "texte": str(pic["presents"])}]
                       if pic else []),
    }
