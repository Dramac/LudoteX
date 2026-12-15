"""
Écriture des heures (lot agenda-7, `docs/specification.md` § 5) : « 20h30 »,
« 8h », « 20h – 23h30 », « 2h05 », sans espace autour du « h ».

Deux choses :

1. les fonctions du domicile (`services.format_heure`, `services.format_duree`)
   sur les cas de la règle ;
2. un GARDE-FOU : aucun producteur ne réintroduit « 20 h 30 ». Il parcourt
   les littéraux de chaîne de `app/**/*.py` et `scripts/**/*.py` (hors
   docstrings et commentaires, qui ne s'affichent pas), le texte des gabarits
   `app/templates/**` (hors `{# … #}`) et `app/static/js/**` (hors jsQR,
   bibliothèque tierce), et refuse un chiffre ou une `}` suivi d'une espace,
   d'un « h », puis d'une fin de mot ou d'un chiffre.

Ce qui n'est PAS vérifié ici, à dessein : ce que les gens tapent (annonces,
consignes, titres) reste tel qu'ils l'ont écrit, et les saisies acceptent
toujours « 20 h 30 » là où elles l'acceptaient (`tournoi/trame.lire_heure`).
"""
import io
import re
import tokenize
from datetime import datetime, time
from pathlib import Path

import pytest

from app.services import format_duree, format_heure

RACINE = Path(__file__).resolve().parent.parent

# Un chiffre ou une accolade fermante (« {{ n }} h », f"{n} h"), une espace,
# « h », puis une fin de mot (pas « 3 hôtes », « 2 heures ») ou un chiffre.
MOTIF_HEURE_ESPACEE = re.compile(r"(?:\d|\})\x20h(?=$|[^\wÀ-ÿ]|\d)")

# Faux positifs ASSUMÉS, par fichier : (fichier relatif, extrait qui contient
# le motif). Chaque entrée dit pourquoi elle ne s'affiche à personne.
LISTE_BLANCHE = {
    # Commentaire SQL dans le texte du schéma de la table des annonces
    # (« 12 h au plus après la pose ») : lu par un développeur dans
    # `sqlite_master`, jamais affiché. Le changer réécrirait le schéma des
    # bases neuves pour rien.
    ("app/models.py", "12 h au plus"),
}


def test_format_heure_cas_de_la_regle():
    assert format_heure("20:00") == "20h"
    assert format_heure("20:30") == "20h30"
    assert format_heure("08:05") == "8h05"           # jamais de zéro devant l'heure
    assert format_heure("00:05") == "0h05"
    assert format_heure("23:59") == "23h59"
    assert format_heure("00:00") == "0h"             # « minuit » : à l'appelant
    assert format_heure(8) == "8h"
    assert format_heure(8, 5) == "8h05"
    assert format_heure(time(14, 30)) == "14h30"
    assert format_heure(datetime(2026, 12, 15, 9, 0)) == "9h"


def test_format_duree_cas_de_la_regle():
    assert format_duree(None) == "—"
    assert format_duree(0) == "0 min"
    assert format_duree(59 * 60) == "59 min"         # les minutes seules ne changent pas
    assert format_duree(3600) == "1h"
    assert format_duree(2 * 3600 + 5 * 60) == "2h05"
    assert format_duree(12 * 3600) == "12h"
    assert format_duree(25 * 3600) == "1 j 1h"
    assert format_duree(24 * 3600) == "1 j"
    assert format_duree(3 * 86400 + 4 * 3600 + 59) == "3 j 4h"


def test_etiquettes_de_la_frise_sans_zero_devant():
    """La frise (`grille.assembler_jours`) écrivait « 08h » : « 8h » désormais."""
    from datetime import date

    from app.tournoi.grille import assembler_jours
    j = date(2026, 11, 14)
    bloc = {"debut_dt": datetime(2026, 11, 14, 8, 30), "fin_dt": datetime(2026, 11, 14, 10, 15),
            "nom": "Essai"}
    jour, = assembler_jours({j: [bloc]}, [j])
    assert [h["label"] for h in jour["heures"]] == ["8h", "9h", "10h"]


def test_heure_de_la_preparation_des_sorties():
    """`/preparer` écrivait « 14 h 00 » pour une heure pile : « 14h »."""
    from app.routes.preparer import heure
    assert heure("2026-11-14T13:00:00+00:00") == "14h"       # heure d'hiver : UTC+1
    assert heure("2026-11-14T13:30:00+00:00") == "14h30"
    assert heure(None) is None


@pytest.mark.parametrize("texte,attendu", [
    ("20 h", True), ("20 h 30", True), ("à 8 h, au stand", True),
    ("{{ n }} h)", True), ('f"{x} h"', True), ("(1 h)", True),
    ("20h30", False), ("3 hôtes", False), ("2 heures", False),
    ("12 hab.", False), ("8h", False),
])
def test_motif_du_garde_fou(texte, attendu):
    assert bool(MOTIF_HEURE_ESPACEE.search(texte)) is attendu


def _litteraux_python(source: str):
    """(ligne, texte) de chaque littéral de chaîne, docstrings exclues ; un
    f-string est rendu en entier (« {x} h » garde son accolade)."""
    jetons = list(tokenize.generate_tokens(io.StringIO(source).readline))
    lignes = source.splitlines(keepends=True)

    def extrait(debut, fin):
        (l1, c1), (l2, c2) = debut, fin
        if l1 == l2:
            return lignes[l1 - 1][c1:c2]
        return lignes[l1 - 1][c1:] + "".join(lignes[l1:l2 - 1]) + lignes[l2 - 1][:c2]

    debut_fstring = getattr(tokenize, "FSTRING_START", None)
    fin_fstring = getattr(tokenize, "FSTRING_END", None)
    precedent, i = None, 0
    while i < len(jetons):
        j = jetons[i]
        if debut_fstring is not None and j.type == debut_fstring:
            profondeur, k = 1, i + 1
            while profondeur:
                if jetons[k].type == debut_fstring:
                    profondeur += 1
                elif jetons[k].type == fin_fstring:
                    profondeur -= 1
                k += 1
            yield j.start[0], extrait(j.start, jetons[k - 1].end)
            precedent, i = jetons[k - 1], k
            continue
        if j.type == tokenize.STRING:
            docstring = ((precedent is None or precedent.type in (
                tokenize.INDENT, tokenize.DEDENT, tokenize.NEWLINE))
                and jetons[i + 1].type in (tokenize.NEWLINE, tokenize.ENDMARKER))
            if not docstring:
                yield j.start[0], j.string
        if j.type not in (tokenize.COMMENT, tokenize.NL):
            precedent = j
        i += 1


def _ecarts(fichier: Path, textes):
    rel = fichier.relative_to(RACINE).as_posix()
    trouves = []
    for ligne, texte in textes:
        for m in MOTIF_HEURE_ESPACEE.finditer(texte):
            contexte = texte[max(0, m.start() - 30):m.end() + 30]
            if any(f == rel and extrait in contexte for f, extrait in LISTE_BLANCHE):
                continue
            trouves.append(f"{rel}:{ligne} : …{contexte.strip()}…")
    return trouves


def _fichiers_python():
    return sorted([*(RACINE / "app").rglob("*.py"), *(RACINE / "scripts").rglob("*.py")])


def _texte_gabarit(source: str) -> str:
    # Les commentaires Jinja ne s'affichent pas ; on garde les sauts de ligne
    # pour que les numéros restent justes.
    return re.sub(r"\{#.*?#\}", lambda m: "\n" * m.group().count("\n"), source, flags=re.S)


def _ecarts_tous():
    trouves = []
    for f in _fichiers_python():
        trouves += _ecarts(f, _litteraux_python(f.read_text(encoding="utf-8")))
    for f in sorted((RACINE / "app" / "templates").rglob("*.html")):
        texte = _texte_gabarit(f.read_text(encoding="utf-8"))
        trouves += _ecarts(f, enumerate(texte.splitlines(), 1))
    for f in sorted((RACINE / "app" / "static" / "js").rglob("*.js")):
        if f.name.lower().startswith("jsqr"):
            continue                          # bibliothèque tierce, versionnée telle quelle
        trouves += _ecarts(f, enumerate(f.read_text(encoding="utf-8").splitlines(), 1))
    return trouves


def test_aucune_heure_ecrite_avec_espaces():
    """« 20 h 30 » ne revient pas : passer par `services.format_heure` ou
    `services.format_duree`, ou écrire « 20h30 » dans un texte fixe."""
    assert _ecarts_tous() == []


def test_le_garde_fou_voit_un_fstring_et_un_gabarit(tmp_path, monkeypatch):
    """Le garde-fou n'est pas aveugle : il lit dans un f-string comme dans un
    gabarit (hors commentaire Jinja)."""
    source = 'X = 1\ny = f"{X} h"\n"""Docstring : 20 h."""\n# commentaire 20 h\n'
    assert [t for _, t in _litteraux_python(source)
            if MOTIF_HEURE_ESPACEE.search(t)] == ['f"{X} h"']
    gabarit = "{# 12 h #}\n<p>à 15 h</p>"
    assert MOTIF_HEURE_ESPACEE.findall(_texte_gabarit(gabarit)) == ["5 h"]


def test_la_liste_blanche_sert_encore():
    """Une entrée de liste blanche devenue inutile se retire."""
    for rel, extrait in LISTE_BLANCHE:
        assert extrait in (RACINE / rel).read_text(encoding="utf-8"), (rel, extrait)
