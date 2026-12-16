"""
Schéma de la base SQLite SÉPARÉE des tournois (`data/tournoi.db`).

Comme `app/models.py` pour la base de prêt, ce module ne contient QUE du DDL
(les `CREATE TABLE`/index) sous forme de chaînes SQL ; c'est `app/tournoi/db.py`
qui les exécute. La séparation des deux bases est VOLONTAIRE (voir
docs/conception-tournois.md §2) : aucune clé étrangère ne traverse les bases.

MODÈLE DE DONNÉES (docs/conception-tournois.md §4) — trois tables :

    tournois       un enregistrement par tournoi (infos + état + options).
    inscriptions   participants : pseudo + code de désinscription (PAS d'e-mail).
    rencontres     parties/matchs (alimentées par les modes de scoring, étape
                   suivante ; la table est créée dès maintenant pour stabiliser
                   le schéma).

ÉTATS D'UN TOURNOI (machine à états, §5) :
    brouillon -> annonce -> inscriptions -> lance -> termine
Le mode de scoring (`mode_scoring`) est choisi AU LANCEMENT, pas à la création.

MODULE « PROGRAMME DU WEEK-END » (docs/conception-programme.md §4) — deux tables
supplémentaires, DANS CETTE MÊME BASE (`data/tournoi.db`, aucune FK vers la base
de prêt) : le sous-paquet s'appelle `tournoi` mais héberge aussi ce module,
documenté ici plutôt que renommé.

    types_programme   liste configurable des types d'éléments (animation,
                      atelier, initiation…), gérée en admin. Patron identique à
                      `emplacements_rangement` (app/models.py) : archivage doux,
                      jamais de suppression sous un élément déjà saisi.
    programme         les éléments eux-mêmes (animations/ateliers/temps forts),
                      `id_type` nullable et SANS cascade : un type archivé ou
                      supprimé n'efface jamais un élément déjà saisi.

ÉTATS D'UN ÉLÉMENT DE PROGRAMME (§4.2) : brouillon | publie | annule.

SÉRIE « CRÉNEAUX » (docs/conception-creneaux.md) — tournois et programme réunis
en un seul objet, le créneau. Une table créée dès maintenant :

    lieux_creneaux    liste fermée des zones de la salle (« Scène »…), avec un
                      nombre de tables facultatif. Même patron que
                      `types_programme` (archivage doux, ordre), mais AUCUN
                      premier remplissage : les lieux sont propres à chaque
                      salle, donc à chaque instance.

Depuis le lot creneaux-2, les créneaux eux-mêmes (`creneaux`,
`creneaux_jeux`, `creneaux_publics`, et les nouvelles `inscriptions` /
`rencontres` sur `id_creneau`) sont LE domicile des tournois et du programme :
`app/tournoi/db.py` les crée au démarrage (`SCHEMA_CRENEAUX_TABLES`,
`INDEX_CRENEAUX`), après avoir migré une base d'avant
(`app/tournoi/migration_creneaux.py`).

LES ANCIENNES TABLES (`tournois`, `inscriptions` et `rencontres` sur
`id_tournoi`, `programme`, `programme_publics`, `programme_jeux`) gardent
leur schéma ici, dans `SCHEMA_ANCIENNES_TABLES`, pour la seule migration :
une base NEUVE ne les crée plus ; une base d'avant les garde (sauf les
anciennes inscriptions et rencontres, supprimées après recopie), non lues,
pour qu'un retour de version retrouve le programme. Les descriptions
ci-dessous (tournois, programme…) décrivent donc des tables d'avant ; leurs
colonnes vivent aujourd'hui dans `creneaux` (docs/conception-creneaux.md §3).
"""

# Réglages de connexion (identiques à la base de prêt) : intégrité des FK +
# meilleure concurrence d'écriture. Réutilisés par app/tournoi/db.py.
PRAGMAS = (
    "PRAGMA foreign_keys = ON;",
    "PRAGMA journal_mode = WAL;",
    # Sur TOUTE connexion, pas seulement au moment d'effacer : une ligne qu'on modifie
    # ou qu'une page déplace laisse derrière elle une COPIE du pseudo, que l'effacement
    # suivant n'atteint plus (mesuré : lot creneaux-6b).
    "PRAGMA secure_delete = ON;",
)

# Valeurs autorisées pour `etat` (machine à états). Exposées pour les services
# et les tests, afin d'éviter les chaînes « magiques » disséminées.
# `annonce` (lot creneaux-4c) : visible du public, inscriptions pas ouvertes.
# `annule` (lot creneaux-6a) : le déroulé d'avant est gardé, et se rétablit.
ETATS = ("brouillon", "annonce", "inscriptions", "lance", "termine", "annule")
# Leur nom à l'écran : `organisation.LIBELLES_ETATS_TOURNOI`.
# Les quatre états que l'ancienne table `tournois` pouvait porter (migration).
ETATS_ANCIENNE_TABLE = ("brouillon", "inscriptions", "lance", "termine")

# États d'un élément de programme (docs/conception-programme.md §4.2) — machine
# à états distincte de celle des tournois (pas d'inscriptions à gérer).
ETATS_PROGRAMME = ("brouillon", "publie", "annule")

# --- Série créneaux (docs/conception-creneaux.md §3) -------------------------
# Publication d'un créneau : les trois états du programme, repris tels quels.
ETATS_CRENEAU = ETATS_PROGRAMME

# Déroulé d'un créneau TOURNOI (`etat_tournoi`, NULL hors tournoi). `prevu` est
# le défaut : publié mais pas encore ouvert aux inscriptions.
ETATS_TOURNOI_CRENEAU = ("prevu", "inscriptions", "lance", "termine")
ETAT_TOURNOI_DEFAUT = "prevu"

# Formats d'un créneau (§3.3) : liste FERMÉE en code, pas en base, pour pouvoir
# en déduire des comportements. NULL = format non précisé.
FORMATS = ("un_contre_un", "equipes", "chacun_pour_soi", "initiation")

# Libellés à l'écran des formats (fiche courte, lot creneaux-3), dans l'ordre de
# FORMATS. Un seul domicile : la fiche et, plus tard, la trame les lisent ici.
LIBELLES_FORMATS = {
    "un_contre_un": "1 contre 1",
    "equipes": "Équipes",
    "chacun_pour_soi": "Chacun pour soi",
    "initiation": "Initiation",
}

# ---------------------------------------------------------------------------
# tournois — un enregistrement par tournoi.
# ---------------------------------------------------------------------------
SCHEMA_TOURNOIS = """
CREATE TABLE IF NOT EXISTS tournois (
    id_tournoi            INTEGER PRIMARY KEY AUTOINCREMENT,
    nom                   TEXT NOT NULL,                 -- intitulé du tournoi
    jeu                   TEXT,                          -- jeu concerné (texte libre)
    age                   TEXT,                          -- âge conseillé (texte libre, ex. « 10+ »)
    date_heure            TEXT,                          -- début prévu (ISO 8601 UTC), nullable
    duree_min             INTEGER,                       -- durée approximative (minutes)
    nb_places             INTEGER,                       -- nombre de places (NULL = illimité)
    emplacement           TEXT,                          -- lieu/table
    inscription_en_ligne  INTEGER NOT NULL DEFAULT 1,    -- 0/1 : inscription publique en ligne
    etat                  TEXT NOT NULL DEFAULT 'brouillon', -- brouillon/inscriptions/lance/termine
    mode_scoring          TEXT,                          -- NULL jusqu'au lancement (étape scoring)
    nb_rondes             INTEGER,                       -- nombre de rondes (ronde suisse) ; NULL sinon
    bo3                   INTEGER NOT NULL DEFAULT 0,    -- 0/1 : best of 3 par rencontre
    par_equipes           INTEGER NOT NULL DEFAULT 0,    -- 0/1 : inscription par ÉQUIPE (nom + membres)
    taille_equipe         INTEGER,                       -- nb de membres attendus par équipe (si par_equipes)
    restriction_nombre    INTEGER,                       -- plafond éventuel (arbre)
    date_creation         TEXT NOT NULL                  -- horodatage de création (ISO 8601 UTC)
);
"""

# ---------------------------------------------------------------------------
# inscriptions — participants. RGPD MINIMAL : pseudo + code, JAMAIS l'e-mail.
# ---------------------------------------------------------------------------
# ON DELETE CASCADE : supprimer un tournoi supprime ses inscriptions (et, via la
# table rencontres, ses parties). foreign_keys = ON rend la cascade effective.
SCHEMA_INSCRIPTIONS = """
CREATE TABLE IF NOT EXISTS inscriptions (
    id_inscription        INTEGER PRIMARY KEY AUTOINCREMENT,
    id_tournoi            INTEGER NOT NULL,              -- FK -> tournois.id_tournoi
    pseudo                TEXT NOT NULL,                 -- pseudo OU nom d'équipe (si tournoi par équipes)
    membres               TEXT,                          -- liste JSON des pseudos membres (tournoi par équipes) ; NULL sinon
    code_desinscription   TEXT NOT NULL,                -- jeton aléatoire (pas d'e-mail !)
    date_inscription      TEXT NOT NULL,                 -- horodatage (ISO 8601 UTC)
    FOREIGN KEY (id_tournoi) REFERENCES tournois (id_tournoi) ON DELETE CASCADE
);
"""

# ---------------------------------------------------------------------------
# rencontres — parties/matchs (créée dès maintenant ; remplie par les modes de
# scoring à l'étape suivante).
# ---------------------------------------------------------------------------
# participant_b NULL = « bye » (exempt) ou joueur retiré (`services.issue`). ON DELETE SET NULL sur les participants
# pour ne pas casser l'historique si une inscription est retirée en cours de
# tournoi (cas limite ; les modes de scoring décideront du traitement).
SCHEMA_RENCONTRES = """
CREATE TABLE IF NOT EXISTS rencontres (
    id_rencontre          INTEGER PRIMARY KEY AUTOINCREMENT,
    id_tournoi            INTEGER NOT NULL,              -- FK -> tournois.id_tournoi
    ronde                 INTEGER,                       -- n° de ronde (NULL en high score)
    participant_a         INTEGER,                       -- FK -> inscriptions.id_inscription
    participant_b         INTEGER,                       -- FK -> inscriptions ; NULL = bye
    score_a               INTEGER,                       -- score (ou manches gagnées si BO3)
    score_b               INTEGER,
    resultat              TEXT,                          -- 'a' / 'b' / 'nul' (gagnant), nullable
    FOREIGN KEY (id_tournoi)    REFERENCES tournois (id_tournoi)        ON DELETE CASCADE,
    FOREIGN KEY (participant_a) REFERENCES inscriptions (id_inscription) ON DELETE SET NULL,
    FOREIGN KEY (participant_b) REFERENCES inscriptions (id_inscription) ON DELETE SET NULL
);
"""

# ---------------------------------------------------------------------------
# types_programme — liste configurable des types d'éléments de programme
# (docs/conception-programme.md §4.1). Patron identique à
# `emplacements_rangement` (app/models.py) : archivage doux (`actif`), jamais de
# suppression sous un élément déjà rattaché. Créée avant `programme` et
# `creneaux` (SCHEMA_LISTES) : elles la référencent en FK (nullable, sans cascade).
# ---------------------------------------------------------------------------
SCHEMA_TYPES_PROGRAMME = """
CREATE TABLE IF NOT EXISTS types_programme (
    id_type    INTEGER PRIMARY KEY AUTOINCREMENT,
    nom        TEXT NOT NULL,               -- « Atelier », « Initiation », « Temps fort »…
    icone      TEXT,                        -- emoji facultatif, affiché sur /live et /programme
    actif      INTEGER NOT NULL DEFAULT 1,  -- 0 = archivé (retrait doux)
    ordre      INTEGER NOT NULL DEFAULT 0
);
"""

# ---------------------------------------------------------------------------
# programme — éléments de programme hors tournoi (animation, atelier,
# initiation, temps fort, intervention partenaire — docs/conception-programme.md
# §4.2). `id_type` NULLABLE et SANS cascade : un type archivé/supprimé ne doit
# jamais faire disparaître un élément déjà saisi. Zéro donnée personnelle
# (`jauge` est un nombre indicatif, pas une liste d'inscrits).
# ---------------------------------------------------------------------------
SCHEMA_PROGRAMME = """
CREATE TABLE IF NOT EXISTS programme (
    id_element     INTEGER PRIMARY KEY AUTOINCREMENT,
    intitule       TEXT NOT NULL,              -- ce qui s'affiche en grand
    description    TEXT,                       -- description courte (facultative)
    id_type        INTEGER,                    -- FK -> types_programme, nullable
    date_heure     TEXT,                       -- début, ISO 8601 UTC ; nullable
    duree_min      INTEGER,                    -- durée en minutes (déduite de l'heure de fin saisie)
    lieu           TEXT,                       -- zone ou table dans la salle
    public_vise    TEXT,                       -- ANCIEN texte libre, plus lu ni écrit : repris
                                               -- dans programme_publics (tournoi/db.py), gardé
                                               -- pour qu'un retour de version retrouve ses données
    jauge          INTEGER,                    -- purement informative, aucune réservation
    etat           TEXT NOT NULL DEFAULT 'brouillon',   -- 'brouillon' | 'publie' | 'annule'
    date_creation  TEXT NOT NULL,              -- horodatage de création (ISO 8601 UTC)
    FOREIGN KEY (id_type) REFERENCES types_programme (id_type)
);
"""

# ---------------------------------------------------------------------------
# publics_programme — liste configurable des PUBLICS visés (« Enfants moins de
# 8 ans », « Familles »…), même patron que `types_programme` (archivage doux,
# ordre, suppression refusée tant qu'un élément y est rattaché). Remplace le
# texte libre `programme.public_vise`, qu'on ne pouvait pas filtrer.
#
# programme_publics — liaison PLUSIEURS-À-PLUSIEURS : les publics se
# recouvrent (un atelier tout public convient aux familles comme aux ados), le
# bureau coche donc tous ceux qui conviennent et le filtre public reste un
# simple « porte ce public ». Cascade à la suppression d'un ÉLÉMENT ; aucune
# cascade côté public (la suppression d'un public rattaché est refusée).
# ---------------------------------------------------------------------------
SCHEMA_PUBLICS_PROGRAMME = """
CREATE TABLE IF NOT EXISTS publics_programme (
    id_public  INTEGER PRIMARY KEY AUTOINCREMENT,
    nom        TEXT NOT NULL,               -- « Enfants moins de 8 ans », « Familles »…
    actif      INTEGER NOT NULL DEFAULT 1,  -- 0 = archivé (retrait doux)
    ordre      INTEGER NOT NULL DEFAULT 0
);
"""

SCHEMA_PROGRAMME_PUBLICS = """
CREATE TABLE IF NOT EXISTS programme_publics (
    id_element  INTEGER NOT NULL,
    id_public   INTEGER NOT NULL,
    PRIMARY KEY (id_element, id_public),
    FOREIGN KEY (id_element) REFERENCES programme (id_element) ON DELETE CASCADE,
    FOREIGN KEY (id_public) REFERENCES publics_programme (id_public)
);
"""

# ---------------------------------------------------------------------------
# programme_jeux — jeux du catalogue présentés par un élément (une initiation
# « jeux d'ambiance » en montre souvent trois ou quatre). `reference_titre` est
# la clé STABLE du titre dans la base de PRÊT (figée au renommage) : AUCUNE FK,
# l'autre base est hors de portée (invariant des trois bases). C'est la ROUTE
# qui lit les noms dans la base de prêt et les transmet ; une référence dont le
# titre a disparu (jeu vidé par un rattachement puis supprimé) est masquée en
# public et signalée en gestion, jamais une erreur.
# ---------------------------------------------------------------------------
SCHEMA_PROGRAMME_JEUX = """
CREATE TABLE IF NOT EXISTS programme_jeux (
    id_element       INTEGER NOT NULL,
    reference_titre  TEXT NOT NULL,     -- titres.reference_titre de la base de prêt (sans FK)
    PRIMARY KEY (id_element, reference_titre),
    FOREIGN KEY (id_element) REFERENCES programme (id_element) ON DELETE CASCADE
);
"""

# ---------------------------------------------------------------------------
# lieux_creneaux — zones de la salle où se tiennent les créneaux (« Scène »,
# « Loges »…), docs/conception-creneaux.md §3.1. `tables` dit combien de jeux
# peuvent s'y jouer en même temps : entier >= 1, ou NULL quand on ne sait pas
# (aucune alerte de capacité ne sera calculée). Même patron que
# `types_programme` : archivage doux, ordre, jamais supprimé sous un créneau.
# AUCUN premier remplissage : les lieux sont ceux d'une salle, donc d'une
# association (rien de propre à une instance dans le code).
# ---------------------------------------------------------------------------
SCHEMA_LIEUX_CRENEAUX = """
CREATE TABLE IF NOT EXISTS lieux_creneaux (
    id_lieu    INTEGER PRIMARY KEY AUTOINCREMENT,
    nom        TEXT NOT NULL,               -- « Scène », « Loges »…
    tables     INTEGER,                     -- capacité ; NULL = inconnue, pas d'alerte
    actif      INTEGER NOT NULL DEFAULT 1,  -- 0 = archivé (retrait doux)
    ordre      INTEGER NOT NULL DEFAULT 0   -- ordre d'affichage (et des lignes du Gantt)
);
"""

# ---------------------------------------------------------------------------
# Tables créées à CHAQUE démarrage, AVANT la migration : les trois listes
# administrables, qu'aucune migration ne touche. Les index des anciennes tables
# (`idx_inscriptions_tournoi`, `idx_rencontres_tournoi`, `idx_programme_*`) ne
# sont plus posés : ceux d'`inscriptions` et `rencontres` sont partis avec
# les anciennes tables à la migration, ceux de `programme` restent sur une
# table qui n'est plus lue (sans effet).
# ---------------------------------------------------------------------------
SCHEMA_LISTES = (
    SCHEMA_TYPES_PROGRAMME,
    SCHEMA_PUBLICS_PROGRAMME,
    SCHEMA_LIEUX_CRENEAUX,
)

# Les anciennes tables, pour la seule migration (`migration_creneaux.
# completer_base_d_avant`, qui ne les crée que sur une base d'avant qui en
# manquerait). Ordre imposé par les FK : tournois avant inscriptions et
# rencontres, programme avant ses liaisons.
SCHEMA_ANCIENNES_TABLES = (
    SCHEMA_TOURNOIS,
    SCHEMA_INSCRIPTIONS,
    SCHEMA_RENCONTRES,
    SCHEMA_PROGRAMME,
    SCHEMA_PROGRAMME_PUBLICS,
    SCHEMA_PROGRAMME_JEUX,
)


# ===========================================================================
# SCHÉMA DES CRÉNEAUX — créé au démarrage par `db.init_db`, APRÈS la migration
# d'une base d'avant (sur une base d'avant, `inscriptions` existe déjà sur
# `id_tournoi` : la créer plus tôt ne ferait rien, et l'index sur
# `inscriptions (id_creneau)` échouerait).
#
# Une instruction par chaîne : la migration les exécute une à une DANS sa
# transaction (`executescript` committerait ce qui précède).
#
# PIÈGE DES NOMS D'INDEX : `idx_inscriptions_tournoi` et
# `idx_rencontres_tournoi` restaient attachés à l'ancienne table tant qu'elle
# existait ; un `CREATE INDEX IF NOT EXISTS` du même nom sur la nouvelle table
# n'aurait RIEN fait, sans erreur. Les index des nouvelles tables portent donc
# des noms neufs, et les anciennes instructions ont quitté le démarrage.
# ===========================================================================

# creneaux — une table large (docs/conception-creneaux.md §3.2) : le tournoi
# n'ajoute que des colonnes nullables. Deux états : `etat` (publication, voir
# ETATS_CRENEAU) et `etat_tournoi` (déroulé, NULL hors tournoi, voir
# ETATS_TOURNOI_CRENEAU ; le défaut `prevu` est posé par le code, un DEFAULT
# SQL ne peut pas dépendre d'`est_tournoi`). Pas de CHECK, comme pour
# `tournois.etat` : les valeurs permises sont des constantes Python.
#
# PORTES (docs/conception-creneaux.md §9) : `responsables`, `consigne_interne`
# et `gagnant` sont des textes libres où quelqu'un finira par taper un nom.
# `gagnant` est ouverte (lot creneaux-6b) et ne s'écrit que dans `gagnant.py`.
# `responsables` et `consigne_interne` sont ouvertes au lot creneaux-7 : lues et
# écrites par la fiche, la trame et l'import, lues par les seuls écrans bénévoles,
# purgées par l'administrateur, jamais recopiées par la duplication ; leur seul domicile est
# `interne.py` (un test interdit tout autre module de les nommer).
SCHEMA_CRENEAUX = """
CREATE TABLE IF NOT EXISTS creneaux (
    id_creneau            INTEGER PRIMARY KEY AUTOINCREMENT,
    ref                   TEXT UNIQUE,                   -- INUTILISÉE : la Réf de la trame se déduit de l'identifiant (« C123 »)
    intitule              TEXT NOT NULL,                 -- ce qui s'affiche en grand
    jeu                   TEXT,                          -- jeu concerné (texte libre)
    description           TEXT,
    id_type               INTEGER,                       -- FK -> types_programme, nullable, sans cascade
    format                TEXT,                          -- NULL ou une valeur de FORMATS
    date_heure            TEXT,                          -- début, ISO 8601 UTC ; nullable
    duree_min             INTEGER,
    id_lieu               INTEGER,                       -- FK -> lieux_creneaux, nullable, sans cascade
    lieu_libre            TEXT,                          -- ancien texte de lieu non rattaché à un lieu
    boites                INTEGER,                       -- exemplaires nécessaires = tables occupées
    joueurs_max           INTEGER,                       -- NULL = sans limite
    age                   TEXT,                          -- âge conseillé (texte libre, ex. « 10+ »)
    consigne_interne      TEXT,                          -- PORTE (§9, interne.py) : bénévoles seulement, jamais public ni journalisé
    responsables          TEXT,                          -- PORTE (§9, interne.py) : bénévoles seulement, jamais public ni journalisé
    etat                  TEXT NOT NULL DEFAULT 'brouillon', -- brouillon | publie | annule
    jamais_public         INTEGER NOT NULL DEFAULT 0,    -- 0/1, lu seulement si `etat` = annule (creneaux.MASQUE_SQL)
    est_tournoi           INTEGER NOT NULL DEFAULT 0,    -- 0/1 : la case « Tournoi »
    inscription_en_ligne  INTEGER NOT NULL DEFAULT 0,    -- 0/1 (tournoi seulement)
    par_equipes           INTEGER NOT NULL DEFAULT 0,    -- 0/1 (tournoi seulement)
    taille_equipe         INTEGER,
    etat_tournoi          TEXT,                          -- NULL hors tournoi ; prevu | inscriptions | lance | termine
    mode_scoring          TEXT,
    nb_rondes             INTEGER,
    bo3                   INTEGER NOT NULL DEFAULT 0,
    restriction_nombre    INTEGER,
    gagnant               TEXT,                          -- PORTE (§9) : texte libre, public (exclusif de id_inscription_gagnante)
    date_gagnant          TEXT,                          -- instant de SAISIE du gagnant (UTC ISO), rien de personnel ; NULL = jamais annoncé
    ancien_id_tournoi     INTEGER,                       -- origine (redirections) ; unique quand renseigné
    ancien_id_element     INTEGER,                       -- origine (redirections) ; unique quand renseigné
    date_creation         TEXT NOT NULL,
    date_modification     TEXT,
    FOREIGN KEY (id_type) REFERENCES types_programme (id_type),
    FOREIGN KEY (id_lieu) REFERENCES lieux_creneaux (id_lieu)
);
"""

# creneaux_jeux — pendant de `programme_jeux` : `reference_titre` de la base de
# PRÊT, sans FK (invariant des trois bases).
SCHEMA_CRENEAUX_JEUX = """
CREATE TABLE IF NOT EXISTS creneaux_jeux (
    id_creneau       INTEGER NOT NULL,
    reference_titre  TEXT NOT NULL,     -- titres.reference_titre de la base de prêt (sans FK)
    PRIMARY KEY (id_creneau, reference_titre),
    FOREIGN KEY (id_creneau) REFERENCES creneaux (id_creneau) ON DELETE CASCADE
);
"""

# creneaux_publics — pendant de `programme_publics`.
SCHEMA_CRENEAUX_PUBLICS = """
CREATE TABLE IF NOT EXISTS creneaux_publics (
    id_creneau  INTEGER NOT NULL,
    id_public   INTEGER NOT NULL,
    PRIMARY KEY (id_creneau, id_public),
    FOREIGN KEY (id_creneau) REFERENCES creneaux (id_creneau) ON DELETE CASCADE,
    FOREIGN KEY (id_public) REFERENCES publics_programme (id_public)
);
"""

# inscriptions (nouvelle) — mêmes colonnes et même RGPD minimal que
# `SCHEMA_INSCRIPTIONS`, rattachées au créneau. Cascade : supprimer un créneau
# supprime ses inscriptions.
SCHEMA_INSCRIPTIONS_CRENEAUX = """
CREATE TABLE IF NOT EXISTS inscriptions (
    id_inscription        INTEGER PRIMARY KEY AUTOINCREMENT,
    id_creneau            INTEGER NOT NULL,              -- FK -> creneaux.id_creneau
    pseudo                TEXT NOT NULL,                 -- pseudo OU nom d'équipe
    membres               TEXT,                          -- liste JSON des pseudos membres (équipes) ; NULL sinon
    code_desinscription   TEXT NOT NULL,                 -- jeton aléatoire (pas d'e-mail !)
    date_inscription      TEXT NOT NULL,                 -- horodatage (ISO 8601 UTC)
    jeton_envoi           TEXT,                          -- jeton du formulaire (inscrits.py), rien de personnel
    FOREIGN KEY (id_creneau) REFERENCES creneaux (id_creneau) ON DELETE CASCADE
);
"""

# rencontres (nouvelle) — mêmes colonnes et cascades que `SCHEMA_RENCONTRES`.
SCHEMA_RENCONTRES_CRENEAUX = """
CREATE TABLE IF NOT EXISTS rencontres (
    id_rencontre          INTEGER PRIMARY KEY AUTOINCREMENT,
    id_creneau            INTEGER NOT NULL,              -- FK -> creneaux.id_creneau
    ronde                 INTEGER,
    participant_a         INTEGER,                       -- FK -> inscriptions.id_inscription
    participant_b         INTEGER,                       -- FK -> inscriptions ; NULL = bye
    score_a               INTEGER,
    score_b               INTEGER,
    resultat              TEXT,                          -- 'a' / 'b' / 'nul', nullable
    FOREIGN KEY (id_creneau)    REFERENCES creneaux (id_creneau)          ON DELETE CASCADE,
    FOREIGN KEY (participant_a) REFERENCES inscriptions (id_inscription) ON DELETE SET NULL,
    FOREIGN KEY (participant_b) REFERENCES inscriptions (id_inscription) ON DELETE SET NULL
);
"""

# Index des créneaux, un par chaîne. Noms NEUFS pour les nouvelles
# `inscriptions` et `rencontres` (piège ci-dessus).
INDEX_CRENEAUX = (
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_creneaux_ancien_tournoi "
    "ON creneaux (ancien_id_tournoi) WHERE ancien_id_tournoi IS NOT NULL;",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_creneaux_ancien_element "
    "ON creneaux (ancien_id_element) WHERE ancien_id_element IS NOT NULL;",
    "CREATE INDEX IF NOT EXISTS idx_creneaux_date_heure ON creneaux (date_heure);",
    "CREATE INDEX IF NOT EXISTS idx_creneaux_etat ON creneaux (etat);",
    "CREATE INDEX IF NOT EXISTS idx_creneaux_lieu ON creneaux (id_lieu);",
    "CREATE INDEX IF NOT EXISTS idx_creneaux_publics_public ON creneaux_publics (id_public);",
    "CREATE INDEX IF NOT EXISTS idx_inscriptions_creneau ON inscriptions (id_creneau);",
    "CREATE INDEX IF NOT EXISTS idx_inscriptions_creneau_code "
    "ON inscriptions (code_desinscription);",
    "CREATE INDEX IF NOT EXISTS idx_rencontres_creneau ON rencontres (id_creneau);",
)

# Tables des créneaux, dans l'ordre imposé par les FK (lieux_creneaux, déjà
# dans SCHEMA_LISTES, et types/publics avant creneaux ; creneaux avant ses
# liaisons ; inscriptions avant rencontres).
SCHEMA_CRENEAUX_TABLES = (
    SCHEMA_CRENEAUX,
    SCHEMA_CRENEAUX_JEUX,
    SCHEMA_CRENEAUX_PUBLICS,
    SCHEMA_INSCRIPTIONS_CRENEAUX,
    SCHEMA_RENCONTRES_CRENEAUX,
)

# Le gagnant quand c'est un INSCRIT (lot creneaux-6b) : son nom se lit dans
# l'inscription, et disparaît avec elle. Ajoutée par ALTER TABLE, sur une base neuve
# comme sur une autre, et surtout PAS dans `SCHEMA_CRENEAUX` : la migration crée
# `creneaux` avant de renommer l'ancienne `inscriptions`, et SQLite réécrirait la
# référence vers la table renommée, puis supprimée.
COLONNE_GAGNANT_LIE = (
    "id_inscription_gagnante",
    "INTEGER REFERENCES inscriptions (id_inscription) ON DELETE SET NULL",
)

# Le jeton d'envoi d'une inscription au comptoir (lot creneaux-6c) : un envoi rejoué
# retrouve son inscription au lieu de la doubler. Dans le schéma d'une base neuve ou
# migrée, et ajoutée à une base qui a déjà ses créneaux.
COLONNE_JETON_ENVOI = ("jeton_envoi", "TEXT")

# L'instant où le gagnant a été saisi (lot creneaux-6d) : `date_modification` bouge pour
# autre chose. Un gagnant d'avant reste à NULL, l'écran de salle ne l'annonce jamais.
COLONNE_DATE_GAGNANT = ("date_gagnant", "TEXT")

# SCHÉMA COMPLET D'UNE BASE NEUVE, dans l'ordre imposé par les FK : les listes,
# puis les créneaux et leurs index. Exécutable tel quel sur une base vide (les
# tests le font sur une base en mémoire). `db.init_db` ne l'exécute PAS d'un
# bloc : sur une base d'avant, il glisse la migration entre les listes et les
# créneaux (voir sa docstring).
SCHEMA_STATEMENTS = SCHEMA_LISTES + SCHEMA_CRENEAUX_TABLES + INDEX_CRENEAUX + (
    f"ALTER TABLE creneaux ADD COLUMN {' '.join(COLONNE_GAGNANT_LIE)};",)
