"""
Lecture des rendus du menu de navigation dans une page (série menu, lot 1).

Le menu a trois rendus (app/templates/_menu.html) : `large` (bandeau,
>= 1024 px : entrées à plat et tuiles de son « Plus » déroulant), `barre`
(cases de la barre du bas) et `plus` (tuiles du panneau « Plus » de la barre).
Un lien du bandeau porte `replie` : vrai s'il est dans son « Plus ». La carte « Aller aux modules » du tableau de bord admin a disparu
au lot admin-1.
`menu(html)` les lit avec l'analyseur HTML de la bibliothèque standard, plutôt
qu'en découpant des chaînes : un attribut ajouté ne casse pas les tests.

Mise en place partagée (lot agenda-3) : le menu du VISITEUR ne montre
« Programme » et « Grille par lieu » que s'il reste une séance publique à
venir, et « Nos rendez-vous » que si un rendez-vous annoncé est à venir.
`seance_a_venir()` et `rendez_vous_annonce()` posent le cas ordinaire ;
`regler_date_evenement`, `poser_seance` et `poser_rendez_vous` les cas
limites. À appeler sous les fixtures `bases` (bases jetables).
"""

from datetime import date, datetime, timedelta
from html.parser import HTMLParser

VIDES = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
         "meta", "source", "track", "wbr"}


def _rendu(pile):
    """Le rendu auquel appartient l'élément courant, d'après ses ancêtres."""
    classes = [c for _, cl, _ in pile for c in cl]
    if "plus-panneau" in classes:
        return "plus"
    if "barre" in classes:
        return "barre"
    if "menu-large" in classes:
        return "large"
    return None


class _Lecteur(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pile = []          # (balise, classes, aria-hidden)
        self.liens = {r: [] for r in ("large", "barre", "plus")}
        self.groupes = {r: [] for r in ("large", "plus")}
        self.summary = None     # texte et classes du <summary> « Plus »
        self.summary_large = None   # idem, pour le « Plus » du bandeau
        self._lien = None
        self._titre = None
        self._summary = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        cache = a.get("aria-hidden") == "true" or any(h for _, _, h in self.pile)
        rendu = _rendu(self.pile + [(tag, classes, cache)])
        if tag == "a" and rendu:
            replie = any("plus-large-panneau" in cl for _, cl, _ in self.pile)
            self._lien = {"href": a.get("href"), "texte": "", "replie": replie,
                          "courant": a.get("aria-current") == "page", "rendu": rendu}
        if "menu-groupe-titre" in classes and rendu in self.groupes:
            self._titre = [rendu, ""]
        if tag == "summary" and rendu in ("barre", "large"):
            self._summary = {"classes": classes, "texte": "", "rendu": rendu}
        if tag not in VIDES:
            self.pile.append((tag, classes, cache))

    def handle_endtag(self, tag):
        if tag == "a" and self._lien:
            self._lien["texte"] = " ".join(self._lien["texte"].split())
            self.liens[self._lien["rendu"]].append(self._lien)
            self._lien = None
        if self._titre and tag in ("p", "span"):
            self.groupes[self._titre[0]].append(" ".join(self._titre[1].split()))
            self._titre = None
        if tag == "summary" and self._summary:
            if self._summary.pop("rendu") == "large":
                self.summary_large = self._summary
            else:
                self.summary = self._summary
            self._summary = None
        for i in range(len(self.pile) - 1, -1, -1):
            if self.pile[i][0] == tag:
                del self.pile[i:]
                break

    def handle_data(self, data):
        cache = any(h for _, _, h in self.pile)
        if self._lien is not None and not cache:
            self._lien["texte"] += data
        if self._titre is not None:
            self._titre[1] += data
        if self._summary is not None and not cache:
            self._summary["texte"] += data


class Rendus:
    """Les liens de chaque rendu : `r.liens["plus"]` → [{href, texte, courant}]."""

    def __init__(self, html):
        lecteur = _Lecteur()
        lecteur.feed(html)
        self.liens = lecteur.liens
        self.groupes = lecteur.groupes
        self.summary = lecteur.summary
        self.summary_large = lecteur.summary_large

    def hrefs(self, rendu):
        return [lien["href"] for lien in self.liens[rendu]]

    def textes(self, rendu):
        return [lien["texte"] for lien in self.liens[rendu]]

    def courants(self, rendu):
        return [lien["href"] for lien in self.liens[rendu] if lien["courant"]]

    def a_plat(self):
        """Les entrées à plat du bandeau, hors de son « Plus »."""
        return [lien["href"] for lien in self.liens["large"] if not lien["replie"]]

    def mobile(self):
        """Ce que voit un téléphone : la barre, puis le panneau « Plus »."""
        return self.hrefs("barre") + self.hrefs("plus")


def menu(html):
    return Rendus(html)


# ---------------------------------------------------------------------------
# Mise en place partagée (lot agenda-3)
# ---------------------------------------------------------------------------
def regler_date_evenement(jour: date | None) -> None:
    from app import db, services
    conn = db.get_connection()
    try:
        services.ecrire_parametre(conn, "evenement_date", jour.isoformat() if jour else None)
        conn.commit()
    finally:
        conn.close()


def utc_local(jour: date, heure: int, minute: int = 0) -> str:
    """L'heure locale `jour` `heure`:`minute`, en ISO UTC comme en base."""
    from app.services import FUSEAU_LOCAL, FUSEAU_UTC
    local = datetime(jour.year, jour.month, jour.day, heure, minute, tzinfo=FUSEAU_LOCAL)
    return local.astimezone(FUSEAU_UTC).isoformat(timespec="seconds")


def poser_seance(date_heure: str | None, *, duree: int | None = 60, tournoi: bool = False,
                 etat: str = "publie", **champs) -> int:
    """Une séance (créneau) dans la base des tournois ; tournoi « prévu » par défaut."""
    from app.tournoi import db as tdb
    valeurs = {"intitule": "Séance", "date_heure": date_heure, "duree_min": duree,
               "est_tournoi": int(tournoi), "etat": etat,
               "etat_tournoi": "prevu" if tournoi else None,
               "date_creation": "2026-11-01T10:00:00+00:00", **champs}
    conn = tdb.get_connection()
    try:
        cur = conn.execute(f"INSERT INTO creneaux ({', '.join(valeurs)}) "
                           f"VALUES ({', '.join('?' * len(valeurs))})", list(valeurs.values()))
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def seance_a_venir() -> date:
    """
    Une édition qui approche : la date d'événement est le PROCHAIN jour de
    programme ; une animation publiée y commence à 14 h et un tournoi annoncé
    à 16 h (chacun des deux modules a donc quelque chose à venir). Vrai
    quelle que soit l'heure du passage (règle de la nuit comprise). Rend la
    date.
    """
    from app.services import FUSEAU_LOCAL
    from app.tournoi.grille import jour_de_programme
    jour = jour_de_programme(datetime.now(FUSEAU_LOCAL).replace(tzinfo=None)) + timedelta(days=1)
    regler_date_evenement(jour)
    poser_seance(utc_local(jour, 14))
    poser_seance(utc_local(jour, 16), tournoi=True)
    return jour


def poser_rendez_vous(jour: date, *, annonce: int = 1, annule: int = 0) -> int:
    """Un rendez-vous ponctuel à `jour`, dans un lieu créé au besoin."""
    from app import db
    conn = db.get_connection()
    try:
        ligne = conn.execute("SELECT id_lieu FROM lieux_rendez_vous ORDER BY id_lieu").fetchone()
        id_lieu = ligne[0] if ligne else conn.execute(
            "INSERT INTO lieux_rendez_vous (nom) VALUES ('Lieu fictif')").lastrowid
        cur = conn.execute(
            "INSERT INTO rendez_vous (date, heure_debut, heure_fin, id_lieu, type, "
            "annonce_publique, annule) VALUES (?, '20:00', '23:00', ?, 'soiree', ?, ?)",
            (jour.isoformat(), id_lieu, annonce, annule))
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def rendez_vous_annonce() -> date:
    """Un rendez-vous annoncé publiquement dans une semaine. Rend sa date."""
    from app import rendez_vous
    jour = rendez_vous.aujourd_hui() + timedelta(days=7)
    poser_rendez_vous(jour)
    return jour
