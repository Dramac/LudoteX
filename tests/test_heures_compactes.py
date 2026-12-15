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

Lot agenda-7b : « 18:32 » n'est plus une écriture d'affichage non plus
(« 18h32 », « 18h32 – 19h32 », « 15/12/2026 19h17 »). Le second garde-fou
refuse `%H:%M`, un f-string « {…:02d}:{…} » et la tranche `[11:16]` d'un ISO
dans `app/**/*.py` et `scripts/**/*.py` hors d'une LISTE BLANCHE commentée de
producteurs « machine » (champs, `.ics`, cellules d'export, trame, journal,
archive), `%H:%M` dans un gabarit hors d'un attribut `value=`, et
« ${…}:${…} » dans un script ; l'horloge JavaScript de `/live` est relue mot
pour mot.

Ce qui n'est PAS vérifié ici, à dessein : ce que les gens tapent (annonces,
consignes, titres) reste tel qu'ils l'ont écrit, et les saisies acceptent
toujours « 20 h 30 » et « 20:30 » là où elles l'acceptaient
(`tournoi/trame.lire_heure`, `tournoi/fiche.lire_heure`).
"""
import ast
import io
import re
import tokenize
from datetime import datetime, time, timezone
from pathlib import Path

import pytest

from app.services import (format_duree, format_heure, format_local, format_local_brut,
                          format_plage, heure_locale, plage_locale)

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


# ---------------------------------------------------------------------------
# Lot agenda-7b — « 18:32 » montré aux gens devient « 18h32 »
# ---------------------------------------------------------------------------
# Hiver : UTC+1 ; été : UTC+2 (FUSEAU_LOCAL).
HIVER = "2026-12-15T18:17:00+00:00"          # 19h17 locales
ETE = "2026-06-20T06:05:00+00:00"            # 8h05 locales


def test_horodatages_montres_et_bruts():
    assert format_local(HIVER) == "15/12/2026 19h17"
    assert format_local("2026-12-15T17:00:00+00:00") == "15/12/2026 18h"
    assert format_local_brut(HIVER) == "15/12/2026 19:17"      # cellule de tableur
    assert format_local(None) == format_local_brut(None) == ""
    assert format_local("illisible") == "illisible"            # jamais d'erreur brute
    assert heure_locale(ETE) == "8h05"
    assert heure_locale("2026-12-15T18:17:00") == "19h17"      # sans fuseau : UTC
    assert heure_locale(None) == heure_locale("n'importe quoi") == ""


def test_intervalle_tiret_espace():
    assert format_plage("18:32", "19:32") == "18h32 – 19h32"
    assert format_plage(time(20), time(23, 30)) == "20h – 23h30"
    assert plage_locale("2026-12-15T17:00:00+00:00", HIVER) == "18h – 19h17"
    assert plage_locale(None, HIVER) == "19h17"                # l'autre est illisible


def test_producteurs_des_seances():
    from app.tournoi import fiche, grille, vues
    debut = datetime(2026, 12, 15, 17, 32, tzinfo=timezone.utc)     # 18h32 locales
    assert vues._heures(debut, debut.replace(hour=18, minute=0)) == "18h32 – 19h"
    assert grille.heures_bloc("2026-12-15T22:30:00+00:00", 90) == "23h30 – 1h"
    assert fiche.libelle_moment(HIVER, reference=None).endswith(" à 19h17")
    # Valeur du champ « Fin » : reste « HH:MM » (format machine).
    assert fiche.heure_locale(HIVER) == "19:17"


def test_producteurs_du_comptoir_et_des_stats():
    from app import achats, tombola
    from app.routes import stats
    debut = datetime(2026, 12, 12, 14, 54, tzinfo=timezone.utc)     # sam. 15h54
    assert achats._quand(debut) == "sam. 15h54"
    assert achats._quand(debut.replace(hour=17, minute=25), debut) == "18h25"
    assert tombola.heure_locale(HIVER) == "19h17"
    assert stats._joli("2026-06-21T20:00") == "21/06/2026 20h"


def test_heure_de_fin_d_annonce_dans_l_adresse():
    """Le message « affichée jusqu'à 19h30 » se relit de l'adresse sous la
    nouvelle écriture, et sous l'ancienne (« 19:30 », page ouverte avant la
    mise à jour) réécrite ; une adresse forgée ne donne rien."""
    from app.routes import live
    for fin in ("19h30", "19:30"):
        niveau, texte = live._message_depuis_adresse("posee", fin, "")
        assert "19h30" in texte and "19:30" not in texte
    assert live._message_depuis_adresse("posee", "<script>", "") is None


# Producteurs « machine » qui gardent « HH:MM » : (fichier, fonction). Chaque
# entrée dit pourquoi elle ne s'affiche à personne ; `test_la_liste_blanche_
# machine_sert_encore` retire celles qui ne servent plus.
LISTE_BLANCHE_MACHINE = {
    # Cellules horaires d'un export `.xlsx` : un tableur trie dessus.
    ("app/exports.py", "_date_heure"),
    ("app/services.py", "format_local_brut"),       # cellules d'export, journal
    # Valeurs de champs `datetime-local` / `time` et ce qu'ils renvoient.
    ("app/templating.py", "_dt_input"),
    ("app/tournoi/services.py", "iso_utc_vers_datetime_local"),
    ("app/tournoi/fiche.py", "datetime_local"),
    ("app/tournoi/fiche.py", "heure_locale"),        # champ « Fin »
    ("app/tournoi/fiche.py", "lire_debut"),          # saisie acceptée
    ("app/tournoi/importation.py", "_lire"),         # même valeur qu'un champ
    ("app/formation.py", "_date_locale_dans"),       # calcul vers l'ISO
    # Heures murales en base et options des `<select>` (valeur, pas texte).
    ("app/rendez_vous.py", "lire_heure"),
    ("app/rendez_vous.py", "heures_proposees"),
    # Trame `.xlsx` des séances : colonnes relues à l'import.
    ("app/tournoi/trame.py", "valeurs_creneau"),
    ("app/tournoi/trame.py", "_texte_heure"),
    ("app/tournoi/trame.py", "normaliser_fin"),
    # Format SQL des bornes de requête.
    ("app/tournoi/vues.py", "<module>"),
    # Donnée brute de /live/data, jamais affichée (l'horloge tique en JS).
    ("app/routes/live.py", "_collecter_donnees"),
    # Fichier d'information de l'archive de sauvegarde, en UTC.
    ("app/sauvegarde.py", "creer_zip_sauvegarde"),
    # Journal d'activité : l'heure de chaque ligne, lue par `scripts/journal.py`.
    ("app/journal.py", "formater_console"),
}

# Gabarits qui coupent un ISO en « AAAA-MM-JJ HH:MM » ([:16]) à dessein.
LISTE_BLANCHE_GABARITS = {
    # La table du journal d'activité montre l'horodatage tel que le journal
    # l'écrit (ISO), comme les bornes de période qu'on y saisit.
    "app/templates/admin_journal.html",
}
MOTIF_TRANCHE_GABARIT = re.compile(r"\[(?:11)?:16\]")

# `%H:%M` (strftime ou spécification d'un f-string), ou « {…:02d}:{…} ».
MOTIF_HHMM_PYTHON = re.compile(r"%H:%M|:02d\}:\{")


def _producteurs_hhmm(fichier: Path):
    """(ligne, fonction englobante, extrait) de chaque écriture « HH:MM »
    d'un fichier Python : littéral (docstrings exclues) ou tranche [11:16]."""
    source = fichier.read_text(encoding="utf-8")
    arbre = ast.parse(source)
    portees = sorted(
        ((n.lineno, n.end_lineno, n.name) for n in ast.walk(arbre)
         if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))),
        key=lambda p: p[1] - p[0])

    def fonction(ligne):
        return next((nom for a, b, nom in portees if a <= ligne <= b), "<module>")

    for ligne, texte in _litteraux_python(source):
        if MOTIF_HHMM_PYTHON.search(texte):
            yield ligne, fonction(ligne), texte.strip()[:60]
    for n in ast.walk(arbre):
        if (isinstance(n, ast.Slice) and isinstance(n.lower, ast.Constant)
                and isinstance(n.upper, ast.Constant)
                and (n.lower.value, n.upper.value) in ((11, 16), (11, 19))):
            yield n.lineno, fonction(n.lineno), f"[{n.lower.value}:{n.upper.value}]"


def _ecarts_hhmm():
    trouves, vus = [], set()
    for f in _fichiers_python():
        rel = f.relative_to(RACINE).as_posix()
        for ligne, nom, extrait in _producteurs_hhmm(f):
            if (rel, nom) in LISTE_BLANCHE_MACHINE:
                vus.add((rel, nom))
                continue
            trouves.append(f"{rel}:{ligne} ({nom}) : {extrait}")
    for f in sorted((RACINE / "app" / "templates").rglob("*.html")):
        rel = f.relative_to(RACINE).as_posix()
        texte = _texte_gabarit(f.read_text(encoding="utf-8"))
        for n, ligne in enumerate(texte.splitlines(), 1):
            sans_valeurs = re.sub(r'value="[^"]*"', "", ligne)
            if MOTIF_TRANCHE_GABARIT.search(sans_valeurs) and rel in LISTE_BLANCHE_GABARITS:
                vus.add(rel)
            elif ("%H:%M" in sans_valeurs or MOTIF_HHMM_JS.search(sans_valeurs)
                    or MOTIF_TRANCHE_GABARIT.search(sans_valeurs)):
                trouves.append(f"{rel}:{n} : {ligne.strip()[:60]}")
    for f in sorted((RACINE / "app" / "static" / "js").rglob("*.js")):
        if f.name.lower().startswith("jsqr"):
            continue
        for n, ligne in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if MOTIF_HHMM_JS.search(ligne):
                trouves.append(f"{f.relative_to(RACINE).as_posix()}:{n} : {ligne.strip()[:60]}")
    return trouves, vus


# Un gabarit littéral de JavaScript qui colle deux nombres par « : ».
MOTIF_HHMM_JS = re.compile(r"\$\{[^}]*\}:\$\{")


def test_aucune_heure_montree_en_hh_mm():
    """« 18:32 » ne revient pas à l'affichage : passer par
    `services.format_heure` (ou `heure_locale`, `format_local`, `format_plage`),
    ou inscrire ici un producteur MACHINE en disant pourquoi."""
    trouves, _ = _ecarts_hhmm()
    assert trouves == []


def test_la_liste_blanche_machine_sert_encore():
    """Une entrée qui ne couvre plus aucune écriture « HH:MM » se retire."""
    _, vus = _ecarts_hhmm()
    assert (LISTE_BLANCHE_MACHINE | LISTE_BLANCHE_GABARITS) - vus == set()


def test_le_garde_fou_hh_mm_voit_strftime_fstring_et_tranche(tmp_path):
    f = tmp_path / "essai.py"
    f.write_text('def a(d):\n    return d.strftime("%H:%M")\n'
                 'def b(d):\n    return f"{d:%H:%M}"\n'
                 'def c(h, m):\n    return f"{h:02d}:{m:02d}"\n'
                 'def e(iso):\n    return iso[11:16]\n'
                 'def f():\n    """Docstring : %H:%M."""\n', encoding="utf-8")
    assert sorted(nom for _, nom, _ in _producteurs_hhmm(f)) == ["a", "b", "c", "e"]
    assert MOTIF_HHMM_JS.search("`${hh}:${mm}`")
    assert not MOTIF_HHMM_JS.search("`${h}h${mm}`")


# L'horloge de l'écran de salle tique en JavaScript : copie de `format_heure`,
# relue mot pour mot (aucun moteur JavaScript dans la suite de tests).
HORLOGE_JS = """    function formatHeure(h, m) {
      return m ? `${h}h${String(m).padStart(2, "0")}` : `${h}h`;
    }"""


@pytest.mark.parametrize("h,m", [(18, 32), (18, 0), (9, 5), (0, 5), (0, 0), (23, 59)])
def test_horloge_de_l_ecran_de_salle_ecrit_comme_format_heure(h, m):
    gabarit = (RACINE / "app" / "templates" / "live.html").read_text(encoding="utf-8")
    assert HORLOGE_JS in gabarit
    assert "formatHeure(d.getHours(), d.getMinutes())" in gabarit
    # Ce que dit la fonction JS, rejoué en Python : `m ? …padStart(2,"0") : …`.
    rendu_js = f"{h}h{str(m).rjust(2, '0')}" if m else f"{h}h"
    assert rendu_js == format_heure(h, m)


def test_horloge_de_l_ecran_de_salle_a_une_largeur_reservee():
    """La largeur de l'horloge ne change pas d'une minute à l'autre : place
    réservée par un gabarit « 00h00 » invisible, chiffres tabulaires."""
    gabarit = (RACINE / "app" / "templates" / "live.html").read_text(encoding="utf-8")
    assert '<span class="horloge-gabarit" aria-hidden="true">00h00</span>' in gabarit
    assert re.search(r"\.entete \.horloge \{[^}]*tabular-nums", gabarit)


def test_exports_cellules_brutes_documents_ecrits():
    """Un `.xlsx` garde « HH:MM » dans ses cellules horaires ; la page et le
    PDF lisent « 19h17 » ; la date d'un PDF aussi."""
    from app import exports
    t = {"par_tirage": [{"quand": "15/12/2026 19h17", "quand_brut": "15/12/2026 19:17",
                         "mode": "Au hasard", "tires": 5, "remis": 1, "delai_median": "—"}],
         "par_mode": [], "par_edition": []}
    (_, _, lignes), _ = exports.tableaux_tombola(t)
    assert lignes[0][0] == "15/12/2026 19h17"
    (_, _, lignes), _ = exports.tableaux_tombola(t, brut=True)
    assert lignes[0][0] == "15/12/2026 19:17"
    assert exports._etabli_le(datetime(2026, 12, 15, 8, 5)) == "15/12/2026 à 8h05"
    assert exports._date_heure(datetime(2026, 12, 15, 18, 17, tzinfo=timezone.utc)) \
        == "15/12/2026 19:17"


def test_planning_pdf_et_classeur_ecrivent_la_plage():
    from app.planning import exports as planning_exports
    assert planning_exports._plage({"debut": "2026-12-15T09:00:00+00:00",
                                    "fin": "2026-12-15T11:30:00+00:00"}) == "10h – 12h30"


def test_choix_d_heure_texte_ecrit_valeur_brute():
    """Les options du choix d'heure des rendez-vous : valeur « 20:30 » (ce que
    le formulaire renvoie), texte « 20h30 » (ce qu'on lit)."""
    from app.templating import templates
    gabarit = templates.env.from_string(
        '{% from "_rdv_heure.html" import choix_heure %}'
        '{{ choix_heure("heure_debut", "Début", options) }}')
    html = gabarit.render(options=[{"valeur": "20:30", "choisie": True},
                                   {"valeur": "21:00", "choisie": False}])
    assert '<option value="20:30" selected>20h30</option>' in html
    assert '<option value="21:00">21h</option>' in html


def test_horodatage_du_matin_ecrit_et_brut():
    from app import services
    assert services.format_local("2026-12-15T07:00:00+00:00") == "15/12/2026 8h"
    assert services.format_local_brut("2026-12-15T07:00:00+00:00") == "15/12/2026 08:00"
