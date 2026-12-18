"""
Règle de 44 px à portée de page, `.page-cibles` (série admin, lot 14).

La classe est née au lot admin-5 sous le nom `.adm-page-jeu` (fiche d'un
jeu) ; elle a fini par porter les cibles au doigt de presque toutes les
pages de la série, pages bénévoles comprises. Le lot admin-14 l'a renommée.
Ce fichier est son SEUL domicile de test : les autres fichiers ne vérifient
plus sa présence page par page.

Ce qu'il verrouille :

1. la LISTE des gabarits qui la posent sur `<main>` (bloc `conteneur_extra`) :
   une page qui la gagne ou la perd se voit ici ;
2. jamais sur une page publique ;
3. `base.html` rend bien le bloc dans la classe de `<main>` ;
4. la règle CSS et ses sélecteurs de cœur ;
5. plus aucune trace de l'ancien nom dans `app/` ni `docs/` ;
6. plus aucune couleur littérale dans les règles `.pl-*` du planning
   (reste de la série, `CLAUDE.md` « Aucune couleur en dur »).
"""

import re
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
GABARITS = RACINE / "app" / "templates"
CSS = (RACINE / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
CLASSE = "page-cibles"

# Les gabarits qui portent la règle, par lot de la série. Une page neuve qui
# veut des cibles au doigt s'ajoute ici.
GABARITS_PAGE_CIBLES = {
    # Jeux et boîtes (lots 5 à 7)
    "admin_fiche", "admin_retirer", "admin_rattacher", "admin_lettres_effacer",
    "admin_jeux", "admin_jeu_nouveau", "admin_etiquettes", "admin_rangement_ranger",
    "admin_signalements", "admin_jeux_demandes", "admin_jeux_demandes_confirmer",
    # Réglages et données (lot 8)
    "admin_evenement", "admin_identite", "admin_donnees", "admin_import_programme",
    "admin_import_apercu", "admin_aide",
    # Rendez-vous, groupe « Hors événement » à l'époque (lots 9 et 10)
    "admin_rendez_vous", "admin_rendez_vous_fiche", "admin_rendez_vous_regulier",
    "admin_rendez_vous_regulier_archiver", "admin_rendez_vous_lieux",
    "admin_rendez_vous_publier", "admin_rendez_vous_bilan", "admin_valises",
    "admin_valise", "admin_valise_retour",
    # Création des rendez-vous, page neuve (lot agenda-4)
    "admin_rendez_vous_creer",
    # Données et restes (lot 11)
    "admin_palmares", "admin_interne", "admin_liberer_ephemeres", "admin_login",
    # Planning bénévole côté bureau (lot 12)
    "planning_admin", "planning_gerer", "planning_case", "planning_creneau",
    # Programme et tournois, pages partagées avec les bénévoles (lot 13)
    "programme_gestion", "programme_en_lot", "programme_jeux", "programme_supprimer",
    "creneau_fiche", "creneau_dupliquer", "creneaux_publier", "tournoi_gerer",
    "tournoi_inscrits", "tournoi_inscrit_corriger", "tournoi_inscrit_retirer",
    "tournoi_annuler", "tournoi_supprimer", "tournoi_ouvrir_jour", "tournoi_rondes",
    "tournoi_scores",
    # Tombola, page bénévole (lot 14)
    "tombola_gestion",
}

# Pages publiques (ou servies au public) : jamais la règle de page. Elles
# gardent leurs composants à leur hauteur (catalogue, filtres).
PUBLIQUES = ["catalogue", "fiche", "tombola", "tournoi_liste", "tournoi_detail", "tournoi_arbre",
             "tournoi_inscription", "programme_public", "programme_detail",
             "planning_public", "palmares", "apropos", "accueil", "rendez_vous"]

_BLOC = re.compile(r"\{% block conteneur_extra %\}([^{]*)\{% endblock %\}")


def _classes_du_bloc(chemin: Path) -> list[str]:
    m = _BLOC.search(chemin.read_text(encoding="utf-8"))
    return m.group(1).split() if m else []


def test_liste_des_gabarits_qui_portent_la_regle():
    portent = {p.stem for p in GABARITS.rglob("*.html") if CLASSE in _classes_du_bloc(p)}
    assert portent == GABARITS_PAGE_CIBLES, (
        f"en trop : {sorted(portent - GABARITS_PAGE_CIBLES)} ; "
        f"manquants : {sorted(GABARITS_PAGE_CIBLES - portent)}")


def test_la_classe_n_est_posee_que_par_le_bloc_de_main():
    """Hors commentaires, `page-cibles` n'apparaît que dans `conteneur_extra`."""
    for p in GABARITS.rglob("*.html"):
        texte = re.sub(r"\{#.*?#\}", "", p.read_text(encoding="utf-8"), flags=re.S)
        texte = _BLOC.sub("", texte)
        assert CLASSE not in texte, p.name


@pytest.mark.parametrize("nom", PUBLIQUES)
def test_jamais_sur_une_page_publique(nom):
    chemin = GABARITS / f"{nom}.html"
    if not chemin.exists():
        pytest.skip(f"{nom}.html absent")
    assert CLASSE not in chemin.read_text(encoding="utf-8")


def test_base_rend_le_bloc_dans_la_classe_de_main():
    base = (GABARITS / "base.html").read_text(encoding="utf-8")
    assert re.search(r'<main class="contenu \{% block conteneur_extra %\}\{% endblock %\}"', base)


def test_regle_css_de_coeur():
    debut = CSS.index(f".{CLASSE} .bouton-filtrer,")
    regle = CSS[debut:CSS.index("}", debut)]
    assert "min-height: 44px" in regle
    for selecteur in (f".{CLASSE} .champ input", f".{CLASSE} .champ select",
                      f".{CLASSE} .grille-params input", f".{CLASSE} .champ-couleur input"):
        assert selecteur in regle, selecteur


@pytest.mark.parametrize("dossier", ["app", "docs"])
def test_plus_aucune_trace_de_l_ancien_nom(dossier):
    for p in (RACINE / dossier).rglob("*"):
        if p.is_file() and p.suffix in {".py", ".html", ".css", ".js", ".md"}:
            assert "adm-page-jeu" not in p.read_text(encoding="utf-8"), p


# ---------------------------------------------------------------------------
# 6. Couleurs du planning
# ---------------------------------------------------------------------------
# `transparent` n'est pas une couleur : l'absence de fond d'un bouton-lien.
_LITTERAL = re.compile(
    r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\("
    r"|(?<![-\w])(white|black|red|green|blue|gray|grey|orange|yellow|purple|navy|silver)(?![-\w])")


def _regles_pl():
    sans = re.sub(r"/\*.*?\*/", lambda m: " " * len(m.group()), CSS, flags=re.S)
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", sans):
        if ".pl-" in m.group(1):
            yield m.group(1).strip(), m.group(2)


def test_aucune_couleur_litterale_dans_les_regles_du_planning():
    regles = list(_regles_pl())
    assert len(regles) > 30
    fautes = [(sel, _LITTERAL.search(corps).group()) for sel, corps in regles
              if _LITTERAL.search(corps)]
    assert fautes == []


def test_le_detecteur_voit_une_couleur_litterale():
    """Le test ci-dessus n'est pas aveugle (et ne prend pas `var(--orange)`)."""
    assert _LITTERAL.search("background: #eef;")
    assert _LITTERAL.search("color: rgb(0, 0, 0);")
    assert _LITTERAL.search("border: 1px solid white;")
    assert not _LITTERAL.search("color: var(--orange); white-space: nowrap;")
