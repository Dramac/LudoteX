"""
Les VUES du programme (lot creneaux-5, docs/conception-creneaux.md § 7) : la grille
par lieu (`/grille`) et « En ce moment / Ensuite » (`/programme`).

Une SEULE sélection, `seances` : ce qui se montre, à qui. Le public y voit exactement
ce que montrent les listes publiques (`creneaux.TOURNOI_PUBLIC_SQL` et
`ELEMENT_PUBLIC_SQL`, partagés avec elles) ; un bénévole, en plus, les brouillons et
les annulés, toujours dits. Aucune colonne privée n'est lue : ni notes internes du
bureau, ni résultat, ni inscription.

L'écran de salle en montre la journée (`aujourd_hui`, lot creneaux-6d).

Le reste est du calcul pur. Tout s'y fait en UTC : la nuit du changement d'heure
garde sa vraie longueur, et l'heure locale n'est qu'un texte.

Ce module ne lit que la base tournois : la route transmet la date de l'événement,
les modules montrés et la qualité de bénévole.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta

from app.services import FUSEAU_LOCAL, FUSEAU_UTC, format_heure, format_plage
from app.tournoi import capacite, programme, trame
from app.tournoi.creneaux import (
    ELEMENT_PUBLIC_SQL,
    ELEMENTS_SQL,
    TOURNOI_PUBLIC_SQL,
    TOURNOIS_SQL,
    cle_nom_lieu,
)
from app.tournoi.grille import (
    _JOURS_FR,
    DUREE_DEFAUT_MIN,
    FIN_DE_NUIT,
    jour_de_programme,
    label_jour,
)

# « Ensuite » : ce qui commence dans les deux heures, comme l'écran de salle.
FENETRE_ENSUITE = timedelta(hours=2)
# Un tournoi LANCÉ peut déborder de ce temps sur sa fin prévue ; au-delà, l'écran de
# salle le tient pour oublié : personne n'a pensé à le terminer.
DEBORDEMENT = timedelta(hours=1)
# Au-delà, une séance continue sur le jour de programme suivant (« suite ») au
# lieu d'étirer l'axe du premier.
DUREE_LONGUE = timedelta(hours=12)
# Durée la plus longue dessinée : une durée absurde ne doit rien casser.
DUREE_MAX_MIN = 14 * 24 * 60
# Largeur minimale d'un bloc, en minutes d'axe : là où une séance est plus courte,
# l'axe S'ÉLARGIT, dans toutes les lignes à la fois. Un bloc court reste lisible
# sans paraître en chevaucher un autre.
LARGEUR_MIN = 50

ICONE_DEFAUT = "🎲"
NATURE_TOURNOI = "Tournoi"
NATURE_DEFAUT = "Animation"
LIEU_A_PRECISER = "Lieu à préciser"


# ===========================================================================
# La sélection
# ===========================================================================
def seances(conn: sqlite3.Connection, *, modules: set[str], benevole: bool = False) -> list[dict]:
    """
    Les séances montrables à ce visiteur, triées par début (celles sans date en
    dernier). `modules` : ceux de « tournois » et « programme » qui lui sont montrés ;
    un module absent n'y verse rien.

    `boites` n'est renseigné que pour un bénévole.
    """
    lignes = []
    if "tournois" in modules:
        lignes += conn.execute(
            f"""
            SELECT t.id_tournoi AS id, 'tournoi' AS genre, t.nom AS titre, t.jeu,
                   t.date_heure, t.duree_min, t.emplacement AS lieu, t.etat AS deroule,
                   c.id_lieu, c.boites, c.etat, NULL AS type_nom, NULL AS type_icone,
                   ({TOURNOI_PUBLIC_SQL}) AS public
            FROM {TOURNOIS_SQL} t JOIN creneaux c ON c.id_creneau = t.id_tournoi
            WHERE ? OR {TOURNOI_PUBLIC_SQL}
            """, (benevole,)).fetchall()
    if "programme" in modules:
        lignes += conn.execute(
            f"""
            SELECT p.id_element AS id, 'programme' AS genre, p.intitule AS titre, c.jeu,
                   p.date_heure, p.duree_min, p.lieu, NULL AS deroule,
                   c.id_lieu, c.boites, c.etat, tp.nom AS type_nom, tp.icone AS type_icone,
                   ({ELEMENT_PUBLIC_SQL}) AS public
            FROM {ELEMENTS_SQL} p JOIN creneaux c ON c.id_creneau = p.id_element
            LEFT JOIN types_programme tp ON tp.id_type = p.id_type
            WHERE ? OR {ELEMENT_PUBLIC_SQL}
            """, (benevole,)).fetchall()
    resultat = [_seance(dict(l), benevole) for l in lignes]
    sans_date = datetime.max.replace(tzinfo=FUSEAU_UTC)
    return sorted(resultat, key=lambda s: (s["debut"] or sans_date, s["fin"] or sans_date,
                                           s["titre"].casefold(), s["id"]))


def _seance(l: dict, benevole: bool) -> dict:
    etat = "publie" if l["public"] else ("annule" if l["etat"] == "annule" else "brouillon")
    debut = _utc(l["date_heure"])
    duree = max(1, min(l["duree_min"] or DUREE_DEFAUT_MIN, DUREE_MAX_MIN))
    try:
        fin = debut + timedelta(minutes=duree) if debut else None
    except OverflowError:
        debut = fin = None
    tournoi = l["genre"] == "tournoi"
    # Une séance non publique n'a pas de page publique : le bénévole va à sa fiche.
    url = f"/{l['genre']}/{l['id']}" if etat == "publie" else f"/creneaux/{l['id']}/modifier"
    return {
        "id": l["id"], "genre": l["genre"], "titre": l["titre"] or "", "etat": etat,
        "nature": NATURE_TOURNOI if tournoi else (l["type_nom"] or NATURE_DEFAUT),
        "icone": "🏆" if tournoi else l["type_icone"],
        "jeu": l["jeu"] if l["jeu"] and l["jeu"] != l["titre"] else None,
        "lieu": l["lieu"], "id_lieu": l["id_lieu"], "deroule": l["deroule"],
        "debut": debut, "fin": fin, "heure_txt": _heures(debut, fin) if debut else "",
        "boites": l["boites"] if benevole else None, "url": url,
        # Pour `capacite` : le même début, à la minute, que celui qui est dessiné.
        "date_heure": debut.isoformat() if debut else None, "duree_min": duree,
    }


def _utc(date_heure: str | None) -> datetime | None:
    """Le début en UTC, à la minute ; None s'il manque ou ne se lit pas."""
    try:
        dt = datetime.fromisoformat(date_heure).astimezone(FUSEAU_UTC)
        dt.astimezone(FUSEAU_LOCAL)
        if not 2000 <= dt.year <= 2100:
            return None
    except (TypeError, ValueError, OverflowError):
        return None
    return dt.replace(second=0, microsecond=0)


def _heures(debut: datetime, fin: datetime) -> str:
    """« 14h – 15h30 », ou avec les jours quand la séance est longue."""
    d, f = debut.astimezone(FUSEAU_LOCAL), fin.astimezone(FUSEAU_LOCAL)
    if fin - debut > DUREE_LONGUE:
        return (f"{_JOURS_FR[d.weekday()]} {d.day} {format_heure(d)} – "
                f"{_JOURS_FR[f.weekday()]} {f.day} {format_heure(f)}")
    return format_plage(d, f)


# ===========================================================================
# Reste-t-il quelque chose à venir ? (lot agenda-3, menu du visiteur)
# ===========================================================================
# Fin d'une séance en SQL : la même règle que `_seance` (durée absente ou nulle =
# DUREE_DEFAUT_MIN, bornée à [1, DUREE_MAX_MIN]). `datetime()` de SQLite lit le
# suffixe « +00:00 » des dates enregistrées et rend l'UTC « AAAA-MM-JJ HH:MM:SS » ;
# une date illisible y donne NULL, et la séance ne compte pas (comme dans `_utc`).
_DEBUT_SQL = "datetime({a}.date_heure)"
_FIN_SQL = ("datetime({a}.date_heure, '+' || MAX(1, MIN(COALESCE(NULLIF({a}.duree_min, 0), "
            f"{DUREE_DEFAUT_MIN}), {DUREE_MAX_MIN})) || ' minutes')")
_FORMAT_SQL = "%Y-%m-%d %H:%M:%S"


def fenetre_edition(jours: list[date]) -> tuple[datetime, datetime]:
    """
    Les bornes UTC des jours de programme `jours` (non vide) : de 6 h le premier
    jour à 6 h le lendemain du dernier (règle de la nuit). Une séance appartient
    aux jours que montre `/programme` si son début tombe dedans.
    """
    return _six_heures(min(jours)), _six_heures(max(jours) + timedelta(days=1))


def seance_publique_a_venir(conn: sqlite3.Connection, jours: list[date], instant: datetime,
                            *, programme: bool, tournois: bool) -> bool:
    """
    Reste-t-il, dans les jours que montre `/programme`, une séance PUBLIQUE dont la
    fin n'est pas passée à `instant` (une séance commencée compte) ?

    « Publique » : exactement ce que listent `/programme` et sa frise
    (`ELEMENT_PUBLIC_SQL`, et `TOURNOI_PUBLIC_SQL` si `tournois` : le visiteur voit
    les tournois). Une séance sans date, annulée ou en brouillon ne compte pas ; un
    tournoi annoncé sans inscription en ligne compte. Sans jour (aucune date
    d'événement réglée) ou sans module, rien n'est à venir, sans requête.

    UNE instruction, deux `EXISTS` : le menu la pose à chaque page d'un visiteur,
    jamais `seances`, qui charge et enrichit tout le programme. Ne lit que la base
    tournois : la route (ou le menu) lit la date d'événement et transmet `jours`.
    """
    if not jours or not (programme or tournois):
        return False
    debut, fin = fenetre_edition(jours)
    bornes = (debut.strftime(_FORMAT_SQL), fin.strftime(_FORMAT_SQL),
              instant.astimezone(FUSEAU_UTC).strftime(_FORMAT_SQL))
    conditions, params = [], []
    for montre, table, alias, public in ((programme, ELEMENTS_SQL, "p", ELEMENT_PUBLIC_SQL),
                                         (tournois, TOURNOIS_SQL, "t", TOURNOI_PUBLIC_SQL)):
        if montre:
            conditions.append(
                f"EXISTS (SELECT 1 FROM {table} {alias} WHERE {public}"
                f" AND {_DEBUT_SQL.format(a=alias)} >= ? AND {_DEBUT_SQL.format(a=alias)} < ?"
                f" AND {_FIN_SQL.format(a=alias)} > ?)")
            params += bornes
    (reste,) = conn.execute("SELECT " + " OR ".join(conditions), params).fetchone()
    return bool(reste)


# ===========================================================================
# « En ce moment » / « Ensuite »
# ===========================================================================
def maintenant(liste: list[dict], instant: datetime) -> dict[str, list[dict]]:
    """
    Ce qui a lieu à `instant` et ce qui commence dans les deux heures. Un tournoi
    terminé n'est plus « en ce moment », même avant son heure de fin.
    """
    datees = [s for s in liste if s["debut"] and s["etat"] == "publie"
              and s["deroule"] != "termine"]
    return {
        "en_cours": [s for s in datees if s["debut"] <= instant < s["fin"]],
        "ensuite": [s for s in datees if instant < s["debut"] <= instant + FENETRE_ENSUITE],
    }


# ===========================================================================
# « Aujourd'hui » : l'écran de salle (lot creneaux-6d)
# ===========================================================================
def aujourd_hui(conn: sqlite3.Connection, *, modules: set[str], instant: datetime,
                joues: set[int] = frozenset()) -> list[dict]:
    """
    Ce que l'écran de salle montre du jour de programme d'`instant`, dans l'ordre
    d'affichage : ce qui a lieu, puis ce qui vient.

    Aucune règle de visibilité ici : les séances sont celles de `seances` ; les ANNULÉES
    et les places viennent de `programme.imminents`, avec sa fenêtre de deux heures et
    sa règle du « jamais public ».

    « En cours » : commencé d'après l'heure et pas fini (`maintenant`), OU lancé, même en
    avance, même sans date, et jusqu'à `DEBORDEMENT` après sa fin prévue : le bureau joue
    souvent sans lancer, et finit souvent en retard. Un tournoi terminé sort, passé ou non ;
    `joues` : ceux que l'appelant sait joués sans qu'on les ait terminés, qui sortent aussi.
    """
    jour = _jour(instant)
    liste = seances(conn, modules=modules)
    en_ce_moment = {s["id"] for s in maintenant(liste, instant)["en_cours"]}
    source = {"tournoi": "tournois", "programme": "programme"}
    proches = {e["id"]: e for e in programme.imminents(
                   conn, int(FENETRE_ENSUITE.total_seconds() // 60), inclure_annules=True,
                   instant=instant) if source[e["source"]] in modules}
    en_cours, suite = [], []
    for s in liste:
        if s["id"] in joues:
            continue
        du_jour = s["debut"] is not None and _jour(s["debut"]) == jour
        lance = s["deroule"] == "lance" and (
            s["debut"] is None or instant < s["fin"] + DEBORDEMENT)
        if s["id"] in en_ce_moment or lance:
            en_cours.append(_ligne(s, "en_cours", proches))
        elif du_jour and s["debut"] > instant and s["deroule"] != "termine":
            suite.append(_ligne(s, "a_venir", proches))
    for e in proches.values():
        debut = _utc(e["date_heure"])
        if e["etat"] == "annule" and debut and _jour(debut) == jour:
            suite.append(_ligne({
                "id": e["id"], "genre": e["source"], "titre": e["intitule"], "debut": debut,
                "nature": NATURE_TOURNOI if e["source"] == "tournoi" else NATURE_DEFAUT,
                "icone": "🏆" if e["source"] == "tournoi" else e["icone"],
                "lieu": e["lieu"]}, "annule", proches))
    suite.sort(key=lambda l: (l["debut"], l["titre"].casefold(), l["id"]))
    for ligne in suite:
        if ligne["detail"] and ligne["statut"] != "annule":
            ligne["prochaine"] = True
            break
    return en_cours + suite


def _ligne(s: dict, statut: str, proches: dict[int, dict]) -> dict:
    """
    Une séance telle que l'écran de salle la dessine. `detail` : ce qui a lieu ou
    commence dans les deux heures montre aussi lieu, places et délai.
    """
    e = proches.get(s["id"], {})
    return {
        "id": s["id"], "genre": s["genre"], "titre": s["titre"], "statut": statut,
        "nature": s["nature"], "icone": s["icone"] or ICONE_DEFAUT, "debut": s["debut"],
        "heure": format_heure(s["debut"].astimezone(FUSEAU_LOCAL)) if s["debut"] else "",
        "lieu": s["lieu"], "detail": bool(e) or statut == "en_cours", "prochaine": False,
        "minutes": e.get("minutes_avant", 0), "places": e.get("places_restantes"),
        "annonce": bool(e.get("annonce")),
    }


# ===========================================================================
# La grille par lieu
# ===========================================================================
def grille_par_lieu(liste: list[dict], lieux: list[dict], premier_jour: date,
                    *, benevole: bool = False, aujourd_hui: date | None = None) -> dict:
    """
    La grille, jour de programme par jour de programme.

    Args:
        liste: sortie de `seances`.
        lieux: la liste des lieux, archivés compris, dans son ordre.
        premier_jour: date de l'événement ; borne l'édition en cours (`trame.en_cours`)
            et fixe deux jours toujours présents, celui-ci et le lendemain.

    Returns:
        `{"jours": [...], "sans_date": [...]}` (`sans_date` vide hors bénévole).
    """
    datees = [s for s in liste
              if s["debut"] and trame.en_cours(s["date_heure"], premier_jour)]
    jours = sorted({_jour(s["debut"]) for s in datees}
                   | {premier_jour, premier_jour + timedelta(days=1)})
    depassements = capacite.depassements(datees, lieux) if benevole else []
    occupations = {l["id_lieu"]: capacite.occupation(datees, l["id_lieu"])
                   for l in lieux if l["tables"]} if benevole else {}
    resultat = []
    for j in jours:
        jour = _jour_grille(j, datees, lieux, occupations, benevole)
        jour["alertes"] = [capacite.phrase(d, premier_jour) for d in depassements
                           if _jour(d.debut) == j]
        jour["label"] = label_jour(j, premier_jour)
        jour["court"] = f"{_JOURS_FR[j.weekday()]} {j.day}"
        jour["ancre"] = f"jour-{j.isoformat()}"
        jour["aujourd_hui"] = j == aujourd_hui
        resultat.append(jour)
    return {"jours": resultat,
            "sans_date": [s for s in liste if not s["debut"]] if benevole else []}


def _jour(instant: datetime) -> date:
    return jour_de_programme(instant.astimezone(FUSEAU_LOCAL))


def _six_heures(j: date) -> datetime:
    """Le début, en UTC, du jour de programme `j`."""
    return datetime.combine(j, FIN_DE_NUIT, tzinfo=FUSEAU_LOCAL).astimezone(FUSEAU_UTC)


def _heure_pleine(instant: datetime, *, apres: bool = False) -> datetime:
    """L'heure locale pleine, avant ou après (la même si l'instant en est une)."""
    minutes = instant.astimezone(FUSEAU_LOCAL).minute
    if not minutes:
        return instant
    return instant + timedelta(minutes=(60 if apres else 0) - minutes)


def _jour_grille(j: date, datees: list[dict], lieux: list[dict], occupations: dict,
                 benevole: bool) -> dict:
    ouverture, cloture = _six_heures(j), _six_heures(j + timedelta(days=1))
    du_jour, suites = [], []
    for s in datees:
        longue = s["fin"] - s["debut"] > DUREE_LONGUE
        if _jour(s["debut"]) == j:
            du_jour.append(s)
        elif longue and s["debut"] < ouverture < s["fin"]:
            suites.append(s)
    jour = {"date": j, "nb": len(du_jour) + len(suites), "vide": not (du_jour or suites)}
    if jour["vide"]:
        return jour

    # L'axe : les séances du jour, sans s'étirer sur les nuits d'une longue séance.
    heure = timedelta(hours=1)
    debuts = [s["debut"] for s in du_jour]
    fins = []
    for s in du_jour + suites:
        deborde = s["fin"] - s["debut"] > DUREE_LONGUE and s["fin"] > cloture
        if not deborde:
            fins.append(s["fin"])
            if s["debut"] < ouverture:
                debuts.append(max(ouverture, s["fin"] - heure))
        else:
            fins.append(max(s["debut"], ouverture) + heure)
    h0 = _heure_pleine(min(debuts or [ouverture]))
    h1 = _heure_pleine(max([*fins, h0 + heure]), apres=True)

    blocs = [{**s, "a": max(s["debut"], h0), "b": min(s["fin"], h1),
              "suite": s["debut"] < h0, "continue": s["fin"] > h1}
             for s in sorted(suites + du_jour, key=lambda s: (s["debut"], s["fin"],
                                                             s["titre"].casefold(), s["id"]))]
    bandes = {i: [(max(a, h0), min(b, h1), n) for a, b, n in o if a < h1 and b > h0]
              for i, o in occupations.items()}
    heures = []
    h = h0
    while h < h1:
        heures.append(h)
        h += heure
    instants = sorted({h1, *heures, *(b[c] for b in blocs for c in "ab"),
                       *(x for o in bandes.values() for a, b, _ in o for x in (a, b))})
    rang = {t: i for i, t in enumerate(instants)}
    # Une colonne entre deux instants qui comptent : les positions sont EXACTES,
    # à la minute, sans arrondi qui ferait se toucher deux séances bout à bout.
    poids = [(b - a).total_seconds() / 60 for a, b in zip(instants, instants[1:])]
    for b in sorted(blocs, key=lambda b: b["b"] - b["a"]):
        i, k = rang[b["a"]], rang[b["b"]]
        largeur = sum(poids[i:k])
        if largeur < LARGEUR_MIN:
            poids[i:k] = [p * LARGEUR_MIN / largeur for p in poids[i:k]]

    def colonnes(a: datetime, b: datetime) -> str:
        # La colonne 1 porte le nom du lieu.
        return f"{rang[a] + 2} / {rang[b] + 2}"

    # Chaque lieu ouvre par une ligne de titre, vide sur grand écran (le nom y
    # est à gauche, sur toute la hauteur du lieu) : sur téléphone, le nom y
    # passe AU-DESSUS de ses séances, et la colonne des noms disparaît
    # (grille.html, style.css).
    ligne, lignes = 2, []
    for nom, lieu, dedans, libre in _par_lieu(blocs, lieux):
        ligne_titre, ligne = ligne, ligne + 1
        voies = _voies(dedans)
        for b in dedans:
            b["colonnes"] = colonnes(b["a"], b["b"])
            b["ligne"] = ligne + b["voie"]
        tables = lieu["tables"] if benevole and lieu else None
        occ = [{"colonnes": colonnes(a, b), "prises": n, "trop": n > tables,
                "heure_txt": _heures(a, b)}
               for a, b, n in bandes.get(lieu["id_lieu"], [])] if tables else []
        hauteur = voies + bool(occ)
        lignes.append({"nom": nom, "tables": tables, "blocs": dedans, "occupation": occ,
                       "ligne_titre": ligne_titre,
                       "libre": libre,   # tapé à la main, hors de la liste
                       "ligne": ligne, "hauteur": hauteur, "ligne_occ": ligne + voies})
        ligne += hauteur
    fins_heures = [*heures[1:], h1]
    jour.update(
        lignes=lignes, nb_lignes=ligne - 1,
        # Deux décimales suffisent au dessin ; un zéro ferait disparaître la colonne.
        poids=[max(round(p, 2), 0.01) for p in poids], total=round(sum(poids), 2),
        heures=[{"colonnes": colonnes(a, b), "label": _label_heure(a),
                 "minuit": a.astimezone(FUSEAU_LOCAL).hour == 0}
                for a, b in zip(heures, fins_heures)])
    return jour


def _label_heure(instant: datetime) -> str:
    local = instant.astimezone(FUSEAU_LOCAL)
    return "minuit" if local.hour == 0 else format_heure(local.hour)


def _par_lieu(blocs: list[dict], lieux: list[dict]):
    """
    `(nom, lieu ou None, blocs, libre)`, dans l'ordre des lignes : lieux actifs, lieux
    archivés encore utilisés, une ligne par lieu tapé à la main (hors de la
    liste), par ordre alphabétique, puis « Lieu à préciser ».

    Un lieu tapé à la main a SA ligne, à son nom : une ligne fourre-tout
    (« Autre lieu ») empilait des séances de lieux différents sur autant de
    sous-lignes, et son nom ne disait rien que chaque bloc ne répète. Deux
    textes de même clé (`cle_nom_lieu` : casse et espaces ignorés) partagent
    une ligne, au nom du premier rencontré.
    """
    par_id: dict[int | None, list] = {}
    for b in blocs:
        par_id.setdefault(b["id_lieu"], []).append(b)
    for l in lieux:
        if l["actif"]:
            yield l["nom"], l, par_id.get(l["id_lieu"], []), False
    for l in lieux:
        if not l["actif"] and l["id_lieu"] in par_id:
            yield f"{l['nom']} (archivé)", l, par_id[l["id_lieu"]], False
    libres: dict[str, tuple[str, list]] = {}
    a_preciser = []
    for b in par_id.get(None, []):
        cle = cle_nom_lieu(b["lieu"])
        if not cle:
            a_preciser.append(b)
            continue
        libres.setdefault(cle, (" ".join(b["lieu"].split()), []))[1].append(b)
    for cle in sorted(libres):
        yield libres[cle][0], None, libres[cle][1], True
    if a_preciser:
        yield LIEU_A_PRECISER, None, a_preciser, False


def _voies(blocs: list[dict]) -> int:
    """
    Pose `voie` sur chaque bloc (déjà triés par début) : la première sous-ligne
    libre. Renvoie le nombre de sous-lignes, au moins une.
    """
    fins: list[datetime] = []
    for b in blocs:
        libre = next((i for i, fin in enumerate(fins) if fin <= b["a"]), len(fins))
        fins[libre:libre + 1] = [b["b"]]
        b["voie"] = libre
    return max(len(fins), 1)
