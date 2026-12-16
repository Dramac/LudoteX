"""
GARDE-FOU DE VOCABULAIRE — aucun texte visible d'un gabarit ne fait faire au
bureau un geste réservé à l'administrateur (série bureau, lot bureau-3).

Depuis la série bureau, « le bureau » est un niveau d'accès (gestion
courante) et « l'administrateur » un autre (l'instance, la sécurité, toutes
les purges). Avant elle, « le bureau » désignait l'administrateur partout :
une phrase écrite à l'ancienne (« le bureau les efface », « le bureau peut
les montrer à tous ») promettrait au bureau un geste que sa garde refuse.

MÉTHODE, sur le patron de `tests/test_neutralisation.py` : on cherche, dans
le texte des gabarits hors commentaires Jinja (`{# … #}`), « bureau » suivi
dans la même phrase d'un verbe de geste réservé (purger, réinitialiser,
restaurer, désactiver, clôturer, effacer des données, montrer à tous, cocher
la case des images publiques). Volontairement ÉTROIT : « prévenez le bureau »,
« le bureau est prévenu », « remettez-la au bureau » restent justes (le
bureau au sens de l'association, ou un geste qui lui est ouvert).

Un faux positif se corrige en reformulant la phrase, jamais en élargissant
une liste d'exceptions : la phrase qui le déclenche est presque toujours
ambiguë pour un lecteur aussi.
"""

import re
from pathlib import Path

GABARITS = Path(__file__).resolve().parent.parent / "app" / "templates"

COMMENTAIRE = re.compile(r"\{#.*?#\}", re.S)
BALISE = re.compile(r"<[^>]+>")

# « bureau », puis au plus 60 caractères sans fin de phrase, puis un geste
# réservé. Les blancs (sauts de ligne compris) sont réduits avant la recherche.
GESTE_RESERVE = re.compile(
    r"\bbureau\b[^.!?;:]{0,60}?"
    r"(\bpurg\w*|\bréinitialis\w*|\brestaur\w*|\bdésactiv\w*|\bclôtur\w*"
    r"|\b(?:les|l')\s*efface\w*|montrer à tous|rouvert\w* au public)",
    re.I)


def ecarts(textes: dict[str, str]) -> list[str]:
    """Les phrases fautives, « gabarit : extrait », pour {nom: contenu}."""
    trouves = []
    for nom, contenu in sorted(textes.items()):
        visible = BALISE.sub(" ", COMMENTAIRE.sub(" ", contenu))
        visible = re.sub(r"\s+", " ", visible.replace("&nbsp;", " "))
        for m in GESTE_RESERVE.finditer(visible):
            trouves.append(f"{nom} : « {m.group(0)} »")
    return trouves


def test_aucun_gabarit_ne_fait_faire_au_bureau_un_geste_reserve():
    textes = {p.name: p.read_text(encoding="utf-8") for p in GABARITS.glob("*.html")}
    assert len(textes) > 100                       # les gabarits sont bien lus
    assert ecarts(textes) == [], (
        "Geste réservé attribué au bureau : écrire « l'administrateur »")


def test_le_garde_fou_attrape_les_formes_d_avant_le_lot():
    """Témoin : les trois phrases corrigées au lot bureau-3, telles qu'elles
    étaient, sont attrapées ; les phrases justes ne le sont pas."""
    avant = {
        "collecte": "cet événement. Le bureau les efface une fois l'événement passé&nbsp;; les",
        "aide": "C'est le bureau\n    qui les <strong>efface</strong>, une fois",
        "apropos": "Le bureau\n peut aussi choisir de les montrer à tous les visiteurs.",
    }
    assert len(ecarts(avant)) == 3
    justes = {
        "a": "<strong>Prévenez le bureau</strong> : il peut prolonger l'accès.",
        "b": "<p><strong>Le bureau est prévenu.</strong> Rien n'a été transféré.</p>",
        "c": "Le bureau n'a pas ouvert l'annonce aux bénévoles : rien ne peut être affiché.",
        "d": "{# la purge est un geste du bureau #} Remettez-la au bureau.",
    }
    assert ecarts(justes) == []
