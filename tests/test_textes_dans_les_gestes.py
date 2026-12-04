"""
Un texte saisi (pseudo, nom, titre) écrit dans un attribut `onclick`/`onsubmit` est
du CODE : l'échappement HTML n'y protège pas, le navigateur décode l'attribut avant
de lire le script. Seule forme admise : attribut entre apostrophes et `| tojson`,
qui écrit un littéral JavaScript.
"""

import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from app.templating import templates
from app.tournoi import db as tdb
from app.tournoi import services
from tests.test_tournoi import client  # noqa: F401  (fixture)

GABARITS = sorted(Path(__file__).parent.parent.glob("app/templates/**/*.html"))
HOSTILES = ["x'+(document.title='INJECTE')+'", "x');alert(1);//", 'x"+alert(1)+"',
            "&#39;+alert(1)+&#39;", "</script><script>alert(1)</script>", "'><img src=x onerror=alert(1)>",
            "fin\\", "a\nb c", "{{ 7*7 }}", "L'Équipe « A » & Cie"]


class _Gestes(HTMLParser):
    """Les attributs d'événement et les balises, tels qu'un navigateur les lit (décodés)."""

    def __init__(self):
        super().__init__()
        self.gestes, self.balises = [], []

    def handle_starttag(self, tag, attrs):
        self.balises.append(tag)
        self.gestes += [v for n, v in attrs if n.startswith("on")]


def _gestes(page):
    p = _Gestes()
    p.feed(page)
    return p


def test_aucun_texte_dans_un_geste_hors_tojson():
    fautifs, admis = [], 0
    for chemin in GABARITS:
        for m in re.finditer(r"""\son[a-z]+\s*=\s*("[^"]*"|'(?:\{\{.*?\}\}|[^'])*')""",
                             chemin.read_text(encoding="utf-8"), re.S):
            for expression in re.findall(r"\{\{.*?\}\}", m[1], re.S):
                if m[1][0] == "'" and re.search(r"\|\s*tojson\s*\}\}$", expression):
                    admis += 1
                else:
                    fautifs.append((chemin.name, m[1]))
    assert not fautifs
    # 4 depuis le lot creneaux-6c : « Retirer » un inscrit se confirme sur une page, sans script.
    # 1 depuis le lot admin-2 : les listes réglables confirment la suppression
    # sur une page (tests/test_listes_reglables.py lit leurs textes hostiles).
    assert admis == 1            # un motif que l'expression ne lirait plus se verrait ici


@pytest.mark.parametrize("texte", HOSTILES)
def test_retirer_un_inscrit_ne_lit_que_du_texte(client, texte):  # noqa: F811
    conn = tdb.get_connection()
    t = services.creer_tournoi(conn, "Coupe")
    services.changer_etat(conn, t, "inscriptions")
    conn.execute("INSERT INTO inscriptions (%s, pseudo, code_desinscription, date_inscription) "
                 "VALUES (?, ?, 'c', '2026-12-01')" % _colonne(conn), (t, texte))
    conn.commit()
    conn.close()
    # Lot creneaux-6c : ni l'écran des inscrits, ni ses deux pages, n'ont de geste.
    i = services.lister_inscriptions(tdb.get_connection(), t)[0]["id_inscription"]
    for adresse in ("inscrits", f"inscrits/{i}/corriger", f"inscrits/{i}/retirer", "gerer"):
        reponse = client.get(f"/tournoi/{t}/{adresse}")
        page = _gestes(reponse.text)
        assert reponse.status_code == 200 and not page.gestes and "img" not in page.balises
        assert page.balises.count("script") <= 2          # ceux de base.html et de la gestion
        if adresse != "gerer":
            assert texte in "".join(_texte(reponse.text))


def _texte(page):
    """Le texte et les valeurs de champ, tels qu'un navigateur les lit."""
    class Lecteur(HTMLParser):
        morceaux = []

        def handle_data(self, data):
            self.morceaux.append(data)

        def handle_starttag(self, tag, attrs):
            self.morceaux += [v for n, v in attrs if n == "value" and v]
    lecteur = Lecteur()
    lecteur.morceaux = []
    lecteur.feed(page)
    return lecteur.morceaux


def _colonne(conn):
    """`id_tournoi`, ou `id_creneau` depuis la série créneaux."""
    noms = [r[1] for r in conn.execute("PRAGMA table_info(inscriptions)")]
    return "id_creneau" if "id_creneau" in noms else "id_tournoi"


def _litteral(geste: str) -> str:
    """Le texte montré, si le geste est EXACTEMENT un confirm() d'un seul littéral."""
    m = re.fullmatch(r"return confirm\((\".*\")\);", geste, re.S)
    assert m, geste
    return json.loads(m[1])


@pytest.mark.parametrize("texte", HOSTILES)
@pytest.mark.parametrize("gabarit", ["programme_gestion.html"])
def test_chaque_geste_rendu_seul(gabarit, texte):
    """Le geste restant, extrait de son gabarit et rendu avec un texte hostile."""
    source = (Path(__file__).parent.parent / "app/templates" / gabarit).read_text(encoding="utf-8")
    attribut = next(a for a in re.findall(r"on(?:click|submit)='.*?\}\}\);'", source, re.S)
                    if "tojson" in a)
    nom = {"pseudo": texte, "nom": texte, "intitule": texte}
    rendu = templates.env.from_string(f"<form {attribut}></form>").render(
        p=nom, e=nom, c=nom, t=nom)
    page = _gestes(rendu)
    assert page.balises == ["form"] and len(page.gestes) == 1
    assert texte in _litteral(page.gestes[0])
