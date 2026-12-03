"""
Lecture des rendus du menu de navigation dans une page (série menu, lot 1).

Le menu a quatre rendus (app/templates/_menu.html) : `large` (à plat, groupé,
>= 640 px), `barre` (cases de la barre du bas), `plus` (tuiles du panneau
« Plus ») et `carte` (carte « Aller aux modules » du tableau de bord admin).
`menu(html)` les lit avec l'analyseur HTML de la bibliothèque standard, plutôt
qu'en découpant des chaînes : un attribut ajouté ne casse pas les tests.
"""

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
    if "menu-carte" in classes:
        return "carte"
    return None


class _Lecteur(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pile = []          # (balise, classes, aria-hidden)
        self.liens = {r: [] for r in ("large", "barre", "plus", "carte")}
        self.groupes = {r: [] for r in ("large", "plus", "carte")}
        self.summary = None     # texte et classes du <summary> « Plus »
        self._lien = None
        self._titre = None
        self._summary = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        cache = a.get("aria-hidden") == "true" or any(h for _, _, h in self.pile)
        rendu = _rendu(self.pile + [(tag, classes, cache)])
        if tag == "a" and rendu:
            self._lien = {"href": a.get("href"), "texte": "",
                          "courant": a.get("aria-current") == "page", "rendu": rendu}
        if "menu-groupe-titre" in classes and rendu in self.groupes:
            self._titre = [rendu, ""]
        if tag == "summary" and rendu == "barre":
            self._summary = {"classes": classes, "texte": ""}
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

    def hrefs(self, rendu):
        return [lien["href"] for lien in self.liens[rendu]]

    def textes(self, rendu):
        return [lien["texte"] for lien in self.liens[rendu]]

    def courants(self, rendu):
        return [lien["href"] for lien in self.liens[rendu] if lien["courant"]]

    def mobile(self):
        """Ce que voit un téléphone : la barre, puis le panneau « Plus »."""
        return self.hrefs("barre") + self.hrefs("plus")


def menu(html):
    return Rendus(html)
