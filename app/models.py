"""
Schéma de la base SQLite — définition des tables et index (le « modèle »).

Ce module ne contient QUE du DDL (Data Definition Language) sous forme de
chaînes SQL, plus quelques constantes. Il n'ouvre aucune connexion : c'est
``app/db.py`` qui exécute ces instructions. Cette séparation permet de relire le
schéma d'un coup d'œil, sans logique parasite.

MODÈLE DE DONNÉES (voir docs/specification.md §3) — quatre tables de cœur, plus
`emplacements_rangement` (suivi du rangement, voir docs/conception-rangement.md)
et les deux tables du carnet de maintenance (voir
docs/conception-signalements.md) :

    titres                  catalogue, niveau « référence » : un enregistrement par JEU.
    categories_jeu          vocabulaire des catégories de jeu (« Cartes », « Ambiance »…).
    titres_categories       liaison titre -> catégories de jeu, dans l'ordre du tableur.
    emplacements_rangement  liste gérée en admin des emplacements de rangement LOCAL.
    categories_signalement  liste gérée en admin des catégories de signalement.
    exemplaires             boîtes physiques, niveau « unité prêtable » : un par QR.
    signalements            carnet de maintenance : problèmes signalés sur une boîte.
    prets                   historique complet de tous les prêts (jamais purgé).
    pochettes               occupation du moment des numéros de pochette (recyclés).
    parametres              réglages persistants (clé/valeur).
    appareils               registre des appareils ayant activé un accès en écriture.
    fiches_bgg              copie datée des fiches BoardGameGeek reliées aux titres.
    annonces_ecran          annonces de l'écran de salle (texte libre, éphémère).
    tombola_editions        éditions de la tombola (une ouverte à la fois).
    tombola_tirages         tirages d'une édition (saisie manuelle ou par l'application).
    tombola_numeros         numéros gagnants tirés, de l'affichage à la remise du lot.
    editions_evenement      éditions de l'événement, datées par le bureau (statistiques).
    jeux_demandes           jeux demandés au comptoir, notés par les bénévoles (texte libre).
    lieux_rendez_vous       lieux des rendez-vous hors événement, tenus par le bureau.
    rendez_vous_reguliers   rendez-vous réguliers : lieu par défaut, horaire, règle de date.
    rendez_vous             rendez-vous datés, créés à l'avance ou ajoutés à la main.
    rendez_vous_emplacements  emplacements AJOUTÉS à un rendez-vous (une valise…).
    rendez_vous_jeux_joues  jeux notés comme joués à un rendez-vous.
    sorties_valise          sorties d'une valise (un emplacement) : départ, retour.
    sorties_valise_rendez_vous  rendez-vous couverts par une sortie de valise.
    sorties_valise_contenu  contenu FIGÉ au départ, et l'état de chaque boîte au retour.

LES DEUX CLÉS NON NÉGOCIABLES (stables même si le CSV évolue, voir spec §3.1) :

    id_exemplaire    identifiant unique d'une boîte physique. C'est ce que le QR
                     encode (URL /jeu/<id_exemplaire>). Stocké en TEXT pour
                     préserver un éventuel formatage (zéros de tête, ex. "00472")
                     et ne jamais le réinterpréter comme un entier.
    reference_titre  clé de regroupement des exemplaires d'un même jeu
                     (ex. "CATAN"), socle des statistiques par titre.

COMMENT FAIRE ÉVOLUER LE SCHÉMA
-------------------------------
- Ajouter une colonne optionnelle à `titres` : l'ajouter ici (nullable) ET dans
  l'INSERT de scripts/import_csv.py. Les `CREATE TABLE` étant en IF NOT EXISTS,
  pensez à une migration (ALTER TABLE) pour les bases déjà créées.
- Ne jamais renommer/retyper `id_exemplaire` ni `reference_titre`.
"""

# ---------------------------------------------------------------------------
# PRAGMA appliqués à CHAQUE connexion (depuis app/db.get_connection)
# ---------------------------------------------------------------------------
# SQLite ne vérifie pas les clés étrangères par défaut et utilise un journal de
# transactions classique. On corrige les deux :
#   - foreign_keys = ON  : refuse d'insérer un exemplaire/prêt orphelin.
#   - journal_mode = WAL : "Write-Ahead Logging", meilleure concurrence
#     lecture/écriture (plusieurs bénévoles écrivent quasi simultanément).
PRAGMAS = (
    "PRAGMA foreign_keys = ON;",
    "PRAGMA journal_mode = WAL;",
    # Sur TOUTE connexion, comme la base tournois : une ligne modifiée ou une page
    # déplacée laisse une COPIE du nom, que l'effacement suivant n'atteint plus. Déjà
    # le défaut du SQLite de Debian ; posé ici, il ne dépend plus de la machine.
    "PRAGMA secure_delete = ON;",
)

# ---------------------------------------------------------------------------
# titres — le catalogue, niveau « référence » (un par jeu).
# ---------------------------------------------------------------------------
# Colonnes de cœur : reference_titre (PK), nom, categorie.
# Colonnes optionnelles : toutes NULLABLES ; l'import CSV remplit ce qu'il
# trouve, et le schéma peut s'enrichir sans toucher aux deux clés stables.
SCHEMA_TITRES = """
CREATE TABLE IF NOT EXISTS titres (
    reference_titre  TEXT PRIMARY KEY,            -- clé de regroupement (slug du nom, ex. "CATAN")
    nom              TEXT NOT NULL,               -- nom d'affichage du jeu
    type_jeu         TEXT,                        -- "Jeu" ou "Extension" (CSV "Type")
    categorie        TEXT,                        -- COPIE DÉRIVÉE de titres_categories (« Cartes, Ambiance »), voir SCHEMA_CATEGORIES_JEU

    -- Colonnes optionnelles (nullables). NULL = information absente du CSV.
    nb_joueurs_min   INTEGER,                     -- ex. "2 - 4" -> 2
    nb_joueurs_max   INTEGER,                     -- ex. "2 - 4" -> 4
    duree_min        INTEGER,                     -- durée en minutes (borne basse si plage)
    age_min          INTEGER,                     -- âge minimum conseillé (ex. "10 +" -> 10)
    editeur          TEXT,                        -- CSV "Marque"
    auteur           TEXT,                        -- CSV "Auteur"
    annee_edition    INTEGER,                     -- CSV "Année édition"
    descriptif       TEXT,                        -- CSV "Descriptif" (affiché sur la fiche)
    date_achat       TEXT,                        -- CSV "Date achat", ISO AAAA-MM-JJ (la + récente des exemplaires)

    -- Lettres du code de classement (app/classement.py) : une colonne par
    -- position, une lettre majuscule tirée d'une liste FERMÉE du code, ou NULL.
    -- Imprimées seulement si les trois sont valides. Remplies par la future
    -- classification automatique, jamais effacées par un import (COALESCE).
    lettre_public    TEXT,                        -- 1 : public (E, T, I, X — catégories de l'As d'Or)
    lettre_jeu       TEXT,                        -- 2 : façon de jouer (liste non arrêtée)
    lettre_materiel  TEXT,                        -- 3 : matériel dominant (liste non arrêtée)

    -- Fiche BoardGameGeek (app/bgg.py) : l'identifiant seul, entier > 0, ou
    -- NULL. Saisi sur la fiche d'administration ou dans la colonne CSV
    -- « Fiche BoardGameGeek » ; comme les lettres, jamais effacé par un
    -- import (COALESCE) : il ne vient pas du tableur du bureau.
    bgg_id           INTEGER,
    -- Date ISO de la dernière correction faite À L'ÉCRAN (fiche
    -- d'administration) sur une colonne que l'import écrase, ou NULL. Sert à
    -- dire, à l'import, qu'un fichier plus ancien défait une correction.
    -- Remise à NULL quand un import a effectivement écrasé la correction.
    modifie_le       TEXT,
    -- « Ce jeu n'est pas sur BGG » (série « fiche », lot 3) : 1 si le bureau a
    -- cherché et constaté que BGG ne connaît pas ce jeu ; il sort alors de la
    -- liste des jeux à relier. Réversible. Un jeu relié (`bgg_id`) ne peut
    -- pas porter la marque : la contrainte le refuse en base, et le code
    -- retire la marque en reliant (`services.modifier_titre`). Même
    -- définition pour une base d'avant : `app/db.py::_MIGRATIONS_COLONNES`.
    bgg_absent       INTEGER NOT NULL DEFAULT 0
                     CHECK (bgg_absent IN (0, 1) AND (bgg_absent = 0 OR bgg_id IS NULL))
);
"""

# ---------------------------------------------------------------------------
# categories_jeu et titres_categories — les catégories de jeu en LISTE (série
# « categories », lot 1). Le nom dit « jeu » : `categories_signalement` (carnet
# de maintenance) est une tout autre chose.
# ---------------------------------------------------------------------------
# Un titre porte zéro, une ou plusieurs catégories, dans l'ordre de la case du
# tableur (« Type jeu » : « Cartes, Ambiance »). Découpage et rapprochement :
# `app/categories_jeu.py`.
#
# `categories_jeu.cle` est la forme rapprochée (`app/categories_jeu.py::cle`, sans
# casse ni accents), UNIQUE : « bluff » et « Bluff » sont une seule ligne. Le
# rapprochement ne peut pas se faire en SQL (`COLLATE NOCASE` ne replie que
# l'ASCII). `nom` est la graphie affichée, en NFC. Le vocabulaire n'est pas une
# liste fixée par le bureau : il est fait des valeurs présentes, une catégorie
# inconnue est créée à l'import, et une catégorie que plus aucun jeu ne porte
# disparaît (`services.purger_categories_orphelines`).
#
# `titres.categorie` RESTE, comme COPIE DÉRIVÉE : la jointure des graphies de
# la liaison, dans l'ordre de `rang`, séparées par « , ». Elle n'est écrite que
# par `services.ecrire_categories_titre`, avec la liaison, et un test verrouille
# l'égalité (tests/test_categories_jeu.py). Les lecteurs d'avant la liaison
# (menu du catalogue, fiche publique, export…) la lisent sans changement.
#
# CLÉS ÉTRANGÈRES, deux règles différentes et voulues :
#   - vers `titres`, ON DELETE CASCADE : supprimer un titre (deux cas : la
#     remise à zéro du mode formation, `formation._vider_base_pret`, et le jeu
#     vidé par un rattachement, `services.rattacher_exemplaires`) emporte sa
#     liaison, rien d'autre ne la référence ;
#   - vers `categories_jeu`, sans cascade : une catégorie qu'un titre porte ne
#     peut pas être supprimée (la base refuse). La copie du titre deviendrait
#     sinon fausse en silence. La purge ne supprime que les orphelines.
#
# Tables neuves : `CREATE TABLE IF NOT EXISTS` met une base existante à niveau,
# et `db._migrer_categories_jeu` remplit la liaison depuis les copies.
SCHEMA_CATEGORIES_JEU = """
CREATE TABLE IF NOT EXISTS categories_jeu (
    id_categorie_jeu  INTEGER PRIMARY KEY AUTOINCREMENT,
    nom               TEXT NOT NULL,          -- graphie affichée (NFC), ex. "Stratégie"
    cle               TEXT NOT NULL UNIQUE    -- forme rapprochée, ex. "strategie" (app/categories_jeu.py::cle)
);

CREATE TABLE IF NOT EXISTS titres_categories (
    reference_titre   TEXT NOT NULL,          -- FK -> titres, cascade
    id_categorie_jeu  INTEGER NOT NULL,       -- FK -> categories_jeu, SANS cascade
    rang              INTEGER NOT NULL,       -- ordre dans la case du tableur, à partir de 0
    PRIMARY KEY (reference_titre, id_categorie_jeu),
    FOREIGN KEY (reference_titre) REFERENCES titres (reference_titre) ON DELETE CASCADE,
    FOREIGN KEY (id_categorie_jeu) REFERENCES categories_jeu (id_categorie_jeu)
);

-- Filtre du catalogue par catégorie (lot 2) et purge des orphelines.
CREATE INDEX IF NOT EXISTS idx_titres_categories_categorie
    ON titres_categories (id_categorie_jeu);
"""

# ---------------------------------------------------------------------------
# emplacements_rangement — liste gérée en admin des emplacements de RANGEMENT
# LOCAL (contexte hors événement, cf. docs/conception-rangement.md §3/§5).
# Doit précéder exemplaires dans SCHEMA_STATEMENTS : celle-ci la référence en FK.
# ---------------------------------------------------------------------------
SCHEMA_EMPLACEMENTS_RANGEMENT = """
CREATE TABLE IF NOT EXISTS emplacements_rangement (
    id_emplacement   INTEGER PRIMARY KEY AUTOINCREMENT,
    nom              TEXT NOT NULL,               -- libellé affiché (ex. "Armoire", "valise 1")
    actif            INTEGER NOT NULL DEFAULT 1,  -- 1 = proposé dans les menus, 0 = archivé (retrait doux)
    ordre            INTEGER NOT NULL DEFAULT 0   -- tri d'affichage
);
"""

# ---------------------------------------------------------------------------
# categories_signalement — liste gérée en admin des catégories du carnet de
# maintenance (docs/conception-signalements.md §2/§4). Patron identique à
# `emplacements_rangement` : archivage doux (`actif`), jamais de suppression
# sous un signalement déjà rattaché. Doit précéder `signalements` dans
# SCHEMA_STATEMENTS : celle-ci la référence en FK (nullable, sans cascade).
# ---------------------------------------------------------------------------
SCHEMA_CATEGORIES_SIGNALEMENT = """
CREATE TABLE IF NOT EXISTS categories_signalement (
    id_categorie  INTEGER PRIMARY KEY AUTOINCREMENT,
    nom           TEXT NOT NULL,               -- libellé affiché (ex. "Pièce manquante")
    actif         INTEGER NOT NULL DEFAULT 1,  -- 1 = proposé au comptoir, 0 = archivée (retrait doux)
    ordre         INTEGER NOT NULL DEFAULT 0   -- tri d'affichage au comptoir
);
"""

# ---------------------------------------------------------------------------
# exemplaires — les boîtes physiques, niveau « unité prêtable » (un par QR).
# ---------------------------------------------------------------------------
# emplacement_evenement / emplacement_local_id : suivi du rangement (voir
# docs/conception-rangement.md). Deux contextes nullables, sans effet sur la
# logique de prêt : événement = texte libre (salle qui change chaque année),
# local = FK vers emplacements_rangement (liste stable, gérée en admin).
#
# retiree_le / motif_retrait (série comptoir, lot 6) : une boîte perdue,
# abîmée, donnée ou vendue est RETIRÉE, jamais supprimée — ses prêts et ses
# signalements la référencent (clés étrangères sans cascade) et restent
# comptés dans les périodes où elle était au parc. Retirée = disparue du
# catalogue, du rangement et des étiquettes, impossible à prêter ; son QR dit
# « boîte retirée ». Les lecteurs passent par `services.condition_au_parc`
# (aujourd'hui) ou `services.condition_au_parc_pendant` (statistiques).
#
# entree_le (série comptoir, lot 8b) : l'entrée au parc d'une boîte qui n'y
# était pas depuis toujours — aujourd'hui, la boîte d'un QR éphémère, posée
# quand on la nomme. NULL = au parc depuis toujours (tableur, administration,
# toute base d'avant) : une période qui finit avant l'entrée ne compte pas la
# boîte (`services.condition_au_parc_pendant`).
SCHEMA_EXEMPLAIRES = """
CREATE TABLE IF NOT EXISTS exemplaires (
    id_exemplaire         TEXT PRIMARY KEY,            -- encodé dans le QR ; TEXT (zéros de tête)
    reference_titre       TEXT NOT NULL,               -- FK -> titres.reference_titre
    emplacement_evenement TEXT,                        -- libellé libre, contexte événement
    emplacement_local_id  INTEGER,                     -- FK -> emplacements_rangement, contexte local
    retiree_le            TEXT,                        -- retrait du parc, UTC ISO ; NULL = au parc
    motif_retrait         TEXT,                        -- code de services.MOTIFS_RETRAIT, ou NULL
    entree_le             TEXT,                        -- entrée au parc, UTC ISO ; NULL = depuis toujours
    FOREIGN KEY (reference_titre) REFERENCES titres (reference_titre),
    FOREIGN KEY (emplacement_local_id) REFERENCES emplacements_rangement (id_emplacement)
);
"""

# ---------------------------------------------------------------------------
# signalements — carnet de maintenance du parc (docs/conception-signalements.md
# §3/§4) : un bénévole constate qu'il manque une pièce, un livret abîmé, etc.
#
# `id_categorie` est NULLABLE et SANS cascade, comme `programme.id_type` :
# archiver ou supprimer une catégorie ne doit jamais effacer un signalement
# déjà saisi (référence, pas libellé recopié — renommer une catégorie se
# répercute donc sur tout l'historique).
#
# `texte` est une PORTE D'ENTRÉE à donnée personnelle (champ libre,
# facultatif) — une parmi d'autres, dont la liste tient dans CLAUDE.md
# (« Règles métier ») et wiki/Rgpd.md ; §3 de la note de conception : jamais
# public, jamais dans le journal d'activité.
#
# État déduit, pas stocké : ouvert = `traite_le IS NULL`, même principe que
# l'état d'un exemplaire (prêt avec `date_retour IS NULL`).
#
# Aucun index UNIQUE : deux signalements ouverts identiques sur la même boîte
# sont légitimes (deux bénévoles, deux moments) et sans conséquence.
# ---------------------------------------------------------------------------
SCHEMA_SIGNALEMENTS = """
CREATE TABLE IF NOT EXISTS signalements (
    id_signalement  INTEGER PRIMARY KEY AUTOINCREMENT,
    id_exemplaire   TEXT NOT NULL,            -- FK -> exemplaires
    id_categorie    INTEGER,                  -- FK -> categories_signalement, nullable, SANS cascade
    texte           TEXT,                     -- détail libre, facultatif, borné
    cree_le         TEXT NOT NULL,            -- horodatage ISO (UTC)
    traite_le       TEXT,                     -- NULL tant que le signalement est ouvert
    FOREIGN KEY (id_exemplaire) REFERENCES exemplaires (id_exemplaire),
    FOREIGN KEY (id_categorie) REFERENCES categories_signalement (id_categorie)
);
"""

# ---------------------------------------------------------------------------
# prets — l'historique complet de tous les prêts (jamais purgé).
# ---------------------------------------------------------------------------
# Un exemplaire est SORTI s'il possède une ligne avec date_retour NULL,
# DISPONIBLE sinon (état déduit, pas stocké).
#
# motif — cinq valeurs. 'pret' est un prêt au public ; 'tournoi' et 'demo'
# (lot comptoir-3) marquent une SORTIE SANS POCHETTE — pour un tournoi, ou
# pour montrer le jeu à une table —, sans pièce d'identité, au numéro de
# pochette 0 et hors statistiques (services.SORTIES_SANS_POCHETTE, la règle
# que lisent tous les écrans) ; 'erreur' marque un prêt rendu
# en moins d'une minute, donc une mauvaise boîte scannée ou un visiteur qui se
# ravise (services._marquer_erreur_si_immediat) ; 'oubli' un prêt au public
# jamais scanné en retour, clos plus tard par un re-prêt ou par l'escalade du
# transfert (services._clore_pret_oublie, seul point d'écriture).
# Les statistiques comptent 'pret' et 'oubli' (services.MOTIFS_COMPTES), mais
# la durée moyenne ne lit que 'pret' : la durée d'un 'oubli' court jusqu'à la
# découverte de l'oubli. 'erreur' et 'oubli' sont posés À LA CLÔTURE, jamais à
# la création. Aucune migration n'a été nécessaire pour eux, ni pour 'demo' —
# la colonne existait déjà et son domaine n'est pas contraint en base ; les
# lignes closes avant leur apparition gardent 'pret'.
#
# numero_pochette — DÉCISION Simon du 2026-07-18 (révoque le choix initial,
# qui le conservait après retour comme trace historique) : ce numéro désigne
# le casier où se trouve une PIÈCE D'IDENTITÉ. Il n'est donc jamais montré à
# un visiteur, et il n'a d'utilité que PENDANT le prêt. Une fois date_retour
# posée, la pochette est libérée et recyclée : le numéro ne renseigne plus sur
# rien d'utile mais resterait exposé dans les exports et les sauvegardes.
#
# COMPORTEMENT EFFECTIF (fiche D5, docs/audit-ux-2026-07-18.md ; spécification :
# docs/specification.md §3.2) :
#   - la colonne est NULLABLE : NULL = prêt clos, numéro effacé ;
#   - le numéro est effacé aux TROIS points de clôture (services.rendre,
#     services.repreter pour l'ancien prêt seulement, et
#     services.cloturer_tous_les_prets) ;
#   - les bases antérieures sont rattrapées par db._migrer_pochette_nullable
#     (reconstruction de table — SQLite ne sait pas retirer un NOT NULL par
#     ALTER TABLE), qui purge aussi rétroactivement l'historique déjà
#     constitué.
# La LIGNE de prêt n'est jamais supprimée : historique et statistiques restent
# intacts (aucune requête n'agrège ni ne filtre sur ce champ). Les prêts EN
# COURS conservent leur numéro, donc les sauvegardes prises pendant
# l'événement permettent toujours la reprise après incident.
#
# ⚠️ Si une colonne est ajoutée ici, la mettre AUSSI à jour dans
# db._migrer_pochette_nullable (qui recopie les lignes une à une) — la
# migration refuse de tourner si les deux listes divergent.
SCHEMA_PRETS = """
CREATE TABLE IF NOT EXISTS prets (
    id_pret          INTEGER PRIMARY KEY AUTOINCREMENT,
    id_exemplaire    TEXT NOT NULL,               -- FK -> exemplaires.id_exemplaire
    numero_pochette  INTEGER,                     -- numéro attribué ; NULL = prêt clos (effacé), 0 = sortie tournoi en cours
    date_sortie      TEXT NOT NULL,               -- horodatage ISO 8601 (UTC)
    date_retour      TEXT,                        -- NULL tant que l'exemplaire est sorti
    motif            TEXT NOT NULL DEFAULT 'pret', -- 'pret' (au public), 'tournoi' ou 'demo' (sorties sans pochette), 'erreur' (retour immédiat, hors statistiques) ou 'oubli' (retour non scanné, durée inconnue)
    FOREIGN KEY (id_exemplaire) REFERENCES exemplaires (id_exemplaire)
);
"""

# ---------------------------------------------------------------------------
# pochettes — occupation DU MOMENT des numéros (recyclés, sans plafond).
# ---------------------------------------------------------------------------
# Une ligne est créée à la première attribution d'un numéro, puis réutilisée :
# `occupe` bascule 1 (prêt) / 0 (retour). On attribue toujours le plus petit
# numéro libre (voir services.plus_petit_numero_libre).
#
# `ecartee` (1.35) : le bénévole a remplacé ce numéro, proposé par
# l'application, par une autre pochette (services.changer_pochette) — souvent
# parce qu'elle manque ou qu'elle est abîmée. Il n'est plus PROPOSÉ jusqu'à la
# clôture de fin d'événement, qui remet tout à 0. Il revient en service
# (`ecartee` = 0, `occupe` inchangé) si on le choisit à la main lors d'un
# changement, ou par services.remettre_pochette_en_service (lot comptoir-10 :
# bouton du bandeau qui suit le changement, bloc « Pochettes écartées » de la
# page Jeux sortis).
SCHEMA_POCHETTES = """
CREATE TABLE IF NOT EXISTS pochettes (
    numero_pochette  INTEGER PRIMARY KEY,         -- numéro (recyclé)
    occupe           INTEGER NOT NULL DEFAULT 0,  -- 0 = libre, 1 = occupé
    ecartee          INTEGER NOT NULL DEFAULT 0   -- 1 = plus proposé jusqu'à la clôture
);
"""

# ---------------------------------------------------------------------------
# parametres — réglages applicatifs (clé/valeur), ex. hash du mot de passe admin.
# ---------------------------------------------------------------------------
# Table générique pour stocker des réglages persistants modifiables depuis
# l'application (sans toucher au .env ni au code). Ex. : "admin_hash",
# "bureau_hash" (mot de passe du bureau, série bureau).
SCHEMA_PARAMETRES = """
CREATE TABLE IF NOT EXISTS parametres (
    cle     TEXT PRIMARY KEY,   -- ex. "admin_hash"
    valeur  TEXT                -- valeur associée (ex. hash pbkdf2 du mot de passe)
);
"""

# ---------------------------------------------------------------------------
# appareils — registre des téléphones/ordinateurs qui ont activé un accès
# d'ÉCRITURE (voir docs/conception-journal.md §4).
# ---------------------------------------------------------------------------
# POURQUOI CETTE TABLE
# L'identifiant d'appareil ne vit que dans un cookie : le serveur ignore quels
# appareils existent tant qu'il ne les enregistre pas. Cette table est ce
# registre — elle répond à « combien de téléphones ont réellement activé
# l'accès ? », question posée le jour de l'événement.
#
# CE QU'ELLE N'EST PAS : un moyen d'identifier une personne. L'identifiant est
# tiré au hasard (secrets.token_hex(3)) et n'est rattaché à rien. Il dit « c'est
# le même téléphone », jamais « c'est le téléphone de Marie » — c'est ce qui
# permet à la brique de prêt de conserver sa propriété « zéro donnée
# personnelle » (§8.1). Dans cette table, la seule colonne où une donnée
# personnelle pourrait entrer est `libelle`, saisi à la main en
# administration — une des portes recensées dans CLAUDE.md (« Règles
# métier ») : la consigne « désigner un POSTE, jamais une personne » est
# affichée sous le champ.
#
# ÉCRITURE : une seule fois par activation, aux deux endroits qui posent le
# cookie (/acces et POST /admin/login). AUCUN UPDATE sur le chemin des
# requêtes : cette table ne participe pas au trafic et n'ajoute aucun écrivain
# SQLite aux chemins chauds — point sur lequel le projet a déjà payé cher (voir
# les courses de pochettes, services.transaction).
#
# `generation` — la colonne qui rend la liste HONNÊTE. Un cookie de jeton cesse
# d'être valide pour DEUX raisons : l'échéance du jeton passe, ou le jeton est
# réinitialisé (ce qui invalide instantanément TOUS les cookies). Une liste qui
# ne regarderait que `expire_le` afficherait comme actifs des appareils morts
# depuis la dernière rotation. On stocke donc une EMPREINTE TRONQUÉE du jeton en
# vigueur au moment de l'activation — 8 caractères de sha256, JAMAIS le jeton
# lui-même (§8) : elle sert uniquement à comparer deux générations entre elles
# et ne permet pas de reconstituer la valeur d'origine. Après une rotation, tous
# les anciens appareils basculent seuls en « périmé », SANS AUCUNE ÉCRITURE :
# le calcul se fait à la lecture (services.lister_appareils).
#
# Table neuve, donc `CREATE TABLE IF NOT EXISTS` suffit à mettre à niveau une
# base existante — aucune migration de colonne. Elle vit dans la base de PRÊT,
# comme `parametres` et le jeton, donc elle est INCLUSE DANS LES SAUVEGARDES
# (contrairement au journal d'activité) et recréée après restauration d'une
# archive antérieure par sauvegarde._migrer_bases_restaurees.
SCHEMA_APPAREILS = """
CREATE TABLE IF NOT EXISTS appareils (
    appareil    TEXT PRIMARY KEY,   -- les 6 caractères hexadécimaux du cookie
    role        TEXT NOT NULL,      -- 'benevole' | 'admin' | 'bureau' (dernière activation)
    active_le   TEXT NOT NULL,      -- UTC ISO, instant de la pose du cookie
    expire_le   TEXT,               -- UTC ISO, échéance du jeton pour cet appareil (reportée par une prolongation) ; NULL pour un admin ou un bureau (la session fait foi) ou un jeton sans échéance
    generation  TEXT,               -- empreinte tronquée du jeton en vigueur ; NULL en mode ouvert et pour un admin ou un bureau
    libelle     TEXT                -- libellé libre saisi en admin : un POSTE (« comptoir 2 »), jamais une personne
);
"""

# ---------------------------------------------------------------------------
# sessions_bureau — sessions DURABLES du niveau « bureau » (série bureau, lot 1).
# ---------------------------------------------------------------------------
# POURQUOI EN BASE. La session admin vit en mémoire et meurt à chaque
# redémarrage (`admin_auth._sessions`) ; celle du bureau doit durer
# (`admin_auth.DUREE_SESSION_BUREAU`, échéance glissante), donc survivre à un
# `update.sh`.
#
# CE QU'ELLE GARDE. L'EMPREINTE SHA-256 de l'identifiant de session, JAMAIS
# l'identifiant : il ne vit que dans le cookie `bureau_session`, et une copie
# de la base ou d'une sauvegarde ne donne pas de session valide. AUCUNE donnée
# personnelle ni texte libre : `appareil` est l'identifiant tiré au hasard du
# cookie d'appareil (voir `appareils`), qui dit « le même poste », jamais qui.
#
# ÉCRITURES : à la connexion bureau (avec balayage des sessions expirées), au
# glissement de l'échéance (au plus une fois par jour et par session), à la
# déconnexion, et quand l'admin change ou retire le mot de passe du bureau
# (toutes les lignes, révocation). Seuls `admin_auth` et `services` la lisent.
#
# Table neuve : `CREATE TABLE IF NOT EXISTS` met une base d'avant à niveau au
# démarrage, sans migration de colonne.
SCHEMA_SESSIONS_BUREAU = """
CREATE TABLE IF NOT EXISTS sessions_bureau (
    empreinte  TEXT PRIMARY KEY,  -- SHA-256 hex de l'identifiant de session, JAMAIS l'identifiant
    expire_le  TEXT NOT NULL,     -- UTC ISO, échéance glissante
    appareil   TEXT               -- identifiant d'appareil (cookie `appareil`), s'il est connu
);
"""

# ---------------------------------------------------------------------------
# Index — accélèrent les requêtes les plus fréquentes.
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# fiches_bgg — copie datée de ce que BoardGameGeek dit d'une fiche (série
# « fiche », lot 2). Récupérée SUR DEMANDE (app/bgg_api.py), jamais à
# l'affichage : ouvrir une page ne provoque aucun appel réseau.
# ---------------------------------------------------------------------------
# CLÉ : l'identifiant BGG, PAS `reference_titre`. Deux titres peuvent partager
# une fiche BGG (Dobble et Dobble Kids, première passe d'association), et
# changer l'identifiant d'un titre ne doit rien détruire : la copie de l'ancien
# reste là, inoffensive, et resservira s'il revient.
#
# C'est une COPIE, pas une donnée du bureau : elle n'entre pas dans l'export
# CSV du catalogue, et l'import ne la touche pas. Elle vit dans la base de
# prêt, donc part dans les sauvegardes ; une archive d'avant, qui ne l'a pas,
# la gagne vide à la restauration (`init_db` rejoué).
#
# DONNÉES PERSONNELLES : `auteurs` nomme les auteurs d'un jeu édité, imprimés
# sur la boîte — exactement ce que porte déjà `titres.auteur`. Ce n'est pas une
# porte nouvelle : rien de ce que tape le bureau n'y entre, et aucune autre
# donnée de BGG n'est gardée en base (ni éditeurs, ni descriptif, ni image).
# `vignette` (lot 4) est l'ADRESSE d'une photo de boîte chez BGG, jamais
# l'image. Depuis la série « images », le serveur en garde une COPIE en
# fichier, hors de la base et de la sauvegarde (`app/vignettes.py`).
#
# `vignette` a TROIS ÉTATS, que la récupération par lots distingue
# (`services.ids_bgg_a_recuperer`) :
#   NULL      jamais lue — copie d'avant le lot 4, ou fiche inconnue de BGG
#             (`trouve` = 0, rien à lire). Une copie trouvée dans cet état est
#             redemandée par « Récupérer les données BGG manquantes ».
#   ''        lue, sans image : BGG n'en donne pas, ou son adresse a été
#             refusée (`bgg.lire_vignette`). Jamais redemandée.
#   adresse   lue, avec image : `https://` sur un hôte de `bgg.HOTES_VIGNETTE`.
#
# `trouve` vaut 0 quand BGG a répondu sans connaître cet identifiant : la
# récupération par lots ne le redemande pas à chaque clic, et la fiche le dit.
# Les autres colonnes sont alors NULL. Une valeur que BGG note 0 (« non
# renseigné ») est stockée NULL.
SCHEMA_FICHES_BGG = """
CREATE TABLE IF NOT EXISTS fiches_bgg (
    bgg_id          INTEGER PRIMARY KEY,         -- identifiant de la fiche chez BGG
    trouve          INTEGER NOT NULL DEFAULT 1,  -- 0 : BGG ne connaît pas cet identifiant
    type            TEXT,                        -- "boardgame" ou "boardgameexpansion"
    nom             TEXT,                        -- nom principal chez BGG (souvent anglais)
    nb_joueurs_min  INTEGER,
    nb_joueurs_max  INTEGER,
    age_min         INTEGER,
    duree_min       INTEGER,                     -- minplaytime, repli sur playingtime
    duree_max       INTEGER,                     -- maxplaytime, repli sur playingtime
    auteurs         TEXT,                        -- auteurs joints par des virgules
    annee           INTEGER,                     -- première parution chez BGG (lot 3)
    vignette        TEXT,                        -- adresse de l'image de la boîte (lot 4) : NULL, '' ou adresse
    recupere_le     TEXT NOT NULL                -- UTC ISO, date de la copie
);
"""

SCHEMA_INDEXES = """
-- État d'un exemplaire : retrouver vite son éventuel prêt non clos.
-- idx_prets_retour_null porte la même expression que idx_prets_un_seul_ouvert
-- (voir SCHEMA_INDEXES_UNIQUES) et lui est donc redondant quand celui-ci
-- existe. Il est CONSERVÉ à dessein : il reste l'index de requête dans le seul
-- cas où l'index UNIQUE n'a pas pu être créé (base déjà incohérente). Son coût
-- sur une table de quelques centaines de lignes par soirée est négligeable.
CREATE INDEX IF NOT EXISTS idx_prets_exemplaire        ON prets (id_exemplaire);
CREATE INDEX IF NOT EXISTS idx_prets_retour_null
    ON prets (id_exemplaire) WHERE date_retour IS NULL;

-- Statistiques et catalogue : regrouper les exemplaires par titre.
CREATE INDEX IF NOT EXISTS idx_exemplaires_titre       ON exemplaires (reference_titre);

-- Recherche du plus petit numéro de pochette libre.
CREATE INDEX IF NOT EXISTS idx_pochettes_occupe        ON pochettes (occupe);

-- Bandeau d'alerte de /pret/<id> : signalements ouverts d'une boîte, requête
-- jouée à chaque ouverture de l'écran (docs/conception-signalements.md §4).
CREATE INDEX IF NOT EXISTS idx_signalements_ouverts
    ON signalements (id_exemplaire) WHERE traite_le IS NULL;
"""

# ---------------------------------------------------------------------------
# Index UNIQUE partiels — le FILET de sécurité sur les prêts EN COURS, et sur
# les numéros de la tombola (les deux derniers, commentés à part).
# ---------------------------------------------------------------------------
# Ils ne corrigent rien par eux-mêmes : la correction est dans
# services.transaction (BEGIN IMMEDIATE), qui rend « lire puis écrire »
# indivisible. Ces index sont là pour que, si un chemin d'écriture nous
# échappait un jour, le défaut devienne une ERREUR VISIBLE plutôt qu'un
# silence — ce qui vaut infiniment mieux qu'une pièce d'identité rendue à la
# mauvaise personne (voir docs/protocole-stress-test.md § 2 et § 6.1).
#
# LES DEUX CLAUSES D'EXCLUSION DU SECOND INDEX, à ne pas retirer :
#   - `numero_pochette IS NOT NULL` : depuis la décision D5, un prêt CLOS a son
#     numéro effacé. La clause `date_retour IS NULL` l'écarte déjà, celle-ci
#     rend l'intention lisible et protège d'une évolution du filtre.
#   - `numero_pochette <> 0` : 0 est le marqueur des SORTIES SANS POCHETTE,
#     tournoi et démo (services.NUMERO_TOURNOI), forcément partagé par plusieurs sorties
#     simultanées. Sans cette clause, l'index refuserait une situation
#     parfaitement légitime.
#
# ⚠️ Ces index NE SONT PAS dans SCHEMA_STATEMENTS, et volontairement pas non
# plus dans la liste que db._migrer_pochette_nullable recrée après avoir
# reconstruit la table. Ils sont créés en UN SEUL endroit,
# db._creer_index_uniques, parce que leur création peut ÉCHOUER sur une base
# déjà incohérente : il faut alors avertir sans empêcher l'application de
# démarrer ni casser une restauration de sauvegarde. Voir cette fonction.
SCHEMA_INDEXES_UNIQUES = (
    # Une boîte ne peut avoir qu'un seul prêt ouvert à la fois.
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_prets_un_seul_ouvert
        ON prets (id_exemplaire) WHERE date_retour IS NULL
    """,
    # Une pochette ne peut être détenue que par un seul prêt à la fois.
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_pochettes_un_seul_pret
        ON prets (numero_pochette)
     WHERE date_retour IS NULL
       AND numero_pochette IS NOT NULL
       AND numero_pochette <> 0
    """,
    # Tombola (série tombola, lot 1) : un numéro ne sort qu'UNE fois par
    # édition, sauf s'il a été retiré pour erreur de saisie — il peut alors
    # être ressaisi correctement. Même principe que les deux filets
    # ci-dessus : la vraie protection est la transaction du tirage
    # (`tombola._enregistrer_tirage`, sous `BEGIN IMMEDIATE`), qui lit les
    # numéros déjà sortis avant d'écrire ; l'index rend un chemin qui nous
    # échapperait visible au lieu de silencieux. La création ne peut échouer
    # que sur une base déjà incohérente — avertir et continuer, comme pour
    # les prêts.
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_tombola_numero_unique
        ON tombola_numeros (edition_id, numero)
     WHERE motif IS NULL OR motif <> 'erreur_saisie'
    """,
    # Un numéro retiré pour erreur de saisie n'est REMPLACÉ qu'une fois
    # (série tombola, lot 2, `tombola.remplacer_numero`). C'est la protection
    # contre le double appui sur « Remplacer » — et contre deux bénévoles qui
    # corrigent la même faute en même temps : le second envoi trouve la
    # correction déjà faite. Une donnée, pas un jeton de formulaire : elle
    # dit aussi, après coup, quel numéro a corrigé lequel.
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_tombola_un_remplacement
        ON tombola_numeros (remplace_id)
     WHERE remplace_id IS NOT NULL
    """,
    # Une seule édition OUVERTE à la fois. L'expression indexée vaut 1 pour
    # toute ligne sans `close_le` : deux éditions ouvertes la répéteraient.
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_tombola_une_edition_ouverte
        ON tombola_editions ((close_le IS NULL))
     WHERE close_le IS NULL
    """,
)

# Ordre d'exécution imposé par les clés étrangères : les tables référencées
# (titres, emplacements_rangement, categories_signalement, exemplaires) AVANT
# celles qui les référencent (titres_categories a besoin de titres,
# signalements des deux dernières), puis les index.
# annonces_ecran — les annonces de l'écran de salle (/live), série annonce,
# lot 2 : plusieurs à la fois, qui défilent dans la bande unique. Remplace les
# deux clés `live_annonce` / `live_annonce_expire` de `parametres`, reprises
# par `db._migrer_annonce_vers_table`.
#
# TEXTE LIBRE SERVI AU PUBLIC : une porte à donnée personnelle, refermée par
# les règles de `services` (section « Annonce de l'écran de salle ») — durée
# obligatoire, jamais au journal, effacée sous `secure_delete`, absente de
# toute archive. Aucune colonne d'origine (bureau ou bénévole) : rien ne dit
# QUI a posé l'annonce, le journal porte l'appareil.
#
# `AUTOINCREMENT` n'est PAS décoratif. Sans lui, SQLite réattribue le plus
# grand identifiant supprimé : le bouton « Effacer » d'une page restée
# ouverte, qui porte l'identifiant en champ caché, pourrait alors retirer une
# AUTRE annonce posée entre-temps sous le même numéro. Avec lui, un numéro
# n'est jamais réutilisé, et l'ordre des identifiants est l'ordre de pose.
SCHEMA_ANNONCES_ECRAN = """
CREATE TABLE IF NOT EXISTS annonces_ecran (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    texte      TEXT NOT NULL,   -- saisie libre, 200 caractères au plus (services.LONGUEUR_ANNONCE)
    posee_le   TEXT NOT NULL,   -- UTC ISO, heure de pose
    expire_le  TEXT NOT NULL    -- UTC ISO, échéance (12 h au plus après la pose)
);
"""

# ---------------------------------------------------------------------------
# Tombola (série tombola, lot 1 ; docs/conception-tombola.md)
# ---------------------------------------------------------------------------
# Trois tables, dans l'ordre des clés étrangères : une ÉDITION contient des
# TIRAGES, un tirage des NUMÉROS. AUCUNE DONNÉE PERSONNELLE et AUCUN TEXTE
# LIBRE : des numéros, des heures, des codes fermés. On ne note jamais le nom
# d'un gagnant ni la nature d'un lot — un champ « remarque » serait une porte
# (CLAUDE.md, « Règles métier »).
#
# `AUTOINCREMENT` sur les trois, pour la raison des annonces : un bouton
# resté ouvert (« Lot remis », « Annuler », « Erreur de saisie ») porte
# l'identifiant d'une ligne, qui ne doit jamais désigner une autre ligne
# après une réinitialisation.
#
# Une édition est OUVERTE tant que `close_le` est NULL ; la clôture de fin
# d'événement la ferme (`tombola.terminer_edition`), et le premier tirage
# suivant en ouvre une nouvelle. Une seule ouverte à la fois : voir
# `SCHEMA_INDEXES_UNIQUES`.
SCHEMA_TOMBOLA_EDITIONS = """
CREATE TABLE IF NOT EXISTS tombola_editions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ouverte_le  TEXT NOT NULL,   -- UTC ISO, heure du premier tirage
    close_le    TEXT             -- UTC ISO, clôture de fin d'événement ; NULL = ouverte
);
"""

# Un tirage = un envoi de formulaire. `jeton_formulaire` est la valeur
# aléatoire du champ caché, renouvelée à chaque affichage de la page : UNIQUE,
# elle fait d'un double appui (deux envois du même formulaire) un seul tirage.
# Leçon de la 1.32, où deux envois simultanés avaient produit deux annonces ;
# ici, un double appui en mode aléatoire tirerait dix numéros au lieu de cinq.
# `numero_max` n'est rempli qu'en mode `aleatoire` : il dit parmi combien de
# numéros on a tiré (statistiques du lot 2).
SCHEMA_TOMBOLA_TIRAGES = """
CREATE TABLE IF NOT EXISTS tombola_tirages (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    edition_id        INTEGER NOT NULL REFERENCES tombola_editions (id),
    tire_le           TEXT NOT NULL,   -- UTC ISO
    mode              TEXT NOT NULL CHECK (mode IN ('manuel', 'aleatoire')),
    numero_max        INTEGER,         -- mode aléatoire seulement, sinon NULL
    jeton_formulaire  TEXT NOT NULL UNIQUE
);
"""

# Un numéro gagnant, de son affichage à sa sortie de l'affichage.
# - `motif IS NULL` : affiché, lot en attente ;
# - `remis` : lot remis ; `sorti_le - affiche_le` est le DÉLAI DE REMISE ;
# - `erreur_saisie` : retiré parce que mal tapé ; hors statistiques, et hors
#   de l'unicité (`idx_tombola_numero_unique`), pour pouvoir être ressaisi ;
# - `non_reclame` : encore affiché à la clôture de fin d'événement.
#   `sorti_le` y est l'heure de la clôture : ce n'est PAS un délai de remise,
#   et les statistiques ne lisent le délai que sur les `remis`.
# `edition_id` est recopié du tirage : c'est ce qui permet l'index unique par
# édition (un index ne traverse pas une jointure).
SCHEMA_TOMBOLA_NUMEROS = """
CREATE TABLE IF NOT EXISTS tombola_numeros (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tirage_id   INTEGER NOT NULL REFERENCES tombola_tirages (id),
    edition_id  INTEGER NOT NULL REFERENCES tombola_editions (id),
    numero      INTEGER NOT NULL CHECK (numero BETWEEN 1 AND 9999),
    affiche_le  TEXT NOT NULL,   -- UTC ISO
    sorti_le    TEXT,            -- UTC ISO ; NULL tant que le numéro est affiché
    motif       TEXT CHECK (motif IN ('remis', 'erreur_saisie', 'non_reclame')),
    -- Correction d'une faute de frappe (série tombola, lot 2) : la ligne
    -- `erreur_saisie` que ce numéro REMPLACE dans le même tirage, sinon NULL.
    -- Au plus un remplacement par ligne retirée (`idx_tombola_un_remplacement`).
    remplace_id INTEGER REFERENCES tombola_numeros (id)
);
CREATE INDEX IF NOT EXISTS idx_tombola_numeros_affiches
    ON tombola_numeros (edition_id) WHERE motif IS NULL;
"""

# ---------------------------------------------------------------------------
# Éditions de l'événement (série bilan, lot 3 ; app/editions.py)
# ---------------------------------------------------------------------------
# Une ligne par édition, DATÉE PAR LE BUREAU depuis « Gestion de l'événement »
# (décision du 2026-11-16 : pas déduite de la clôture). Elle ne sert qu'à
# nommer une période des statistiques : aucune clé étrangère, aucun prêt n'y
# est rattaché — supprimer une édition ne supprime rien d'autre.
#
# Le nom `editions_evenement`, et non `editions` : `tombola_editions` existe
# déjà et désigne autre chose (une session de tirages, ouverte au premier
# tirage et fermée par la clôture). Les deux tables ne se lisent jamais l'une
# l'autre.
#
# Des JOURS locaux 'AAAA-MM-JJ', tous deux INCLUS, pas des heures : un bureau
# pense « samedi et dimanche », et une soirée qui passe minuit reste dans la
# période jusqu'au minuit qui suit le dernier jour. La conversion en bornes
# UTC est faite à la lecture (`editions.periode_locale`), heure d'été comprise.
#
# Le nom n'est PAS une porte à donnée personnelle (CLAUDE.md) : c'est un texte
# que publie le bureau, borné comme `evenement_nom`. Aucune donnée personnelle.
# `AUTOINCREMENT` pour la raison des annonces : le lien « Supprimer » d'une
# page restée ouverte ne doit jamais désigner une autre édition.
SCHEMA_EDITIONS_EVENEMENT = """
CREATE TABLE IF NOT EXISTS editions_evenement (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    nom           TEXT NOT NULL,   -- 80 caractères au plus (services.LONGUEUR_NOM_EVENEMENT)
    premier_jour  TEXT NOT NULL,   -- 'AAAA-MM-JJ', jour local, inclus
    dernier_jour  TEXT NOT NULL,   -- 'AAAA-MM-JJ', jour local, inclus
    CHECK (dernier_jour >= premier_jour)
);
"""

# ---------------------------------------------------------------------------
# Jeux demandés (série comptoir, lot 11 ; docs/conception-jeux-demandes.md)
# ---------------------------------------------------------------------------
# Une ligne par DEMANDE d'un visiteur au comptoir (« vous n'auriez pas
# Catan ? »), notée par un bénévole pour les achats du bureau. Une ligne par
# demande, et non un compteur par jeu : les dates permettent de filtrer par
# édition, et fusionner deux graphies revient à réécrire `cle`.
#
# TEXTE LIBRE TAPÉ PAR TOUT BÉNÉVOLE : une porte à donnée personnelle
# (CLAUDE.md). Ses conditions vivent dans `app/jeux_demandes.py` : champ
# court avec consigne, bénévoles et bureau seulement, jamais au journal,
# suppression sous `secure_delete`. AUCUNE colonne d'origine (ni appareil, ni
# bénévole) et aucun champ « pour qui ».
#
# `jeton_formulaire` : la valeur aléatoire du champ caché, renouvelée à chaque
# affichage du formulaire. UNIQUE, elle fait d'un double appui (wifi lent) une
# seule demande — patron de `tombola_tirages`. Elle ne désigne personne : elle
# n'est écrite nulle part ailleurs.
#
# `AUTOINCREMENT` pour la raison des annonces : un numéro n'est jamais
# réattribué après une purge.
SCHEMA_JEUX_DEMANDES = """
CREATE TABLE IF NOT EXISTS jeux_demandes (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    nom               TEXT NOT NULL,   -- tel que tapé, nettoyé ; 80 caractères au plus
    cle               TEXT NOT NULL,   -- regroupement : services.slug_titre(nom), réécrit par une fusion
    demandee_le       TEXT NOT NULL,   -- UTC ISO
    jeton_formulaire  TEXT UNIQUE
);
CREATE INDEX IF NOT EXISTS idx_jeux_demandes_cle ON jeux_demandes (cle);
"""

# ---------------------------------------------------------------------------
# Rendez-vous hors événement (série soirees, lot 1 ; docs/conception-rendez-vous.md)
# ---------------------------------------------------------------------------
# Trois tables, dans l'ordre des clés étrangères. Tout est écrit par le BUREAU
# (session admin) et ce qu'il écrit est PUBLIÉ : nom et adresse d'un lieu,
# nom d'un rendez-vous régulier, intitulé d'un rendez-vous ponctuel, motif
# d'annulation. Ce ne sont pas des portes à donnée personnelle (CLAUDE.md :
# « les textes que le bureau publie ne sont pas des portes ») ; aucun champ
# n'est ouvert aux bénévoles, aucune colonne ne désigne une personne.
#
# `AUTOINCREMENT` partout, pour la raison des annonces : un bouton resté
# ouvert ne doit jamais désigner une autre ligne.
#
# LIEUX — patron d'`emplacements_rangement` (archivage doux, ordre), sans
# suppression : un lieu archivé reste affiché sur les rendez-vous qui le
# portent. `id_emplacement` dit où sont rangés les jeux de ce lieu ; ce lot
# l'enregistre et l'affiche, le lot soirees-3 s'en servira.
SCHEMA_LIEUX_RENDEZ_VOUS = """
CREATE TABLE IF NOT EXISTS lieux_rendez_vous (
    id_lieu         INTEGER PRIMARY KEY AUTOINCREMENT,
    nom             TEXT NOT NULL,               -- publié ; 80 caractères au plus
    adresse         TEXT,                        -- publiée, facultative ; 200 caractères au plus
    actif           INTEGER NOT NULL DEFAULT 1,  -- 1 = proposé dans les menus, 0 = archivé
    ordre           INTEGER NOT NULL DEFAULT 0,  -- tri d'affichage
    id_emplacement  INTEGER REFERENCES emplacements_rangement (id_emplacement)  -- jeux sur place, ou NULL
);
"""

# RENDEZ-VOUS RÉGULIERS — une IDENTITÉ, dont la règle ne fait que proposer
# des dates. Heures LOCALES 'HH:MM' (comme les jours des éditions) : 20 h
# reste 20 h au passage à l'heure d'été, seul le `.ics` convertit en UTC.
# Une fin antérieure au début veut dire le lendemain ; le rendez-vous reste
# rattaché à son jour de début. `jour_semaine` : 0 = lundi … 6 = dimanche
# (`date.weekday()`). `rang` : 1 à 4, ou -1 pour « dernier », règle
# `nieme_du_mois` seulement — « 5e jeudi » n'existe pas tous les mois et
# n'est donc pas proposé.
SCHEMA_RENDEZ_VOUS_REGULIERS = """
CREATE TABLE IF NOT EXISTS rendez_vous_reguliers (
    id_regulier       INTEGER PRIMARY KEY AUTOINCREMENT,
    nom               TEXT NOT NULL,     -- publié ; 80 caractères au plus
    id_lieu           INTEGER NOT NULL REFERENCES lieux_rendez_vous (id_lieu),
    type              TEXT NOT NULL CHECK (type IN ('soiree', 'intervention', 'evenement_exterieur')),
    heure_debut       TEXT NOT NULL,     -- 'HH:MM' local
    heure_fin         TEXT NOT NULL,     -- 'HH:MM' local ; < début = le lendemain
    regle             TEXT NOT NULL CHECK (regle IN ('chaque_semaine', 'nieme_du_mois')),
    jour_semaine      INTEGER NOT NULL CHECK (jour_semaine BETWEEN 0 AND 6),
    rang              INTEGER CHECK (rang IN (1, 2, 3, 4, -1)),  -- nieme_du_mois seulement
    annonce_publique  INTEGER NOT NULL DEFAULT 1,  -- valeur donnée aux rendez-vous créés
    actif             INTEGER NOT NULL DEFAULT 1   -- 0 = archivé : plus rien n'est créé
);
"""

# RENDEZ-VOUS — une occurrence datée. Créée à l'avance par
# `rendez_vous.preparer` (trois mois glissants) ou ajoutée à la main (un
# PONCTUEL : `id_regulier` et `date_prevue` NULL).
#
# LA CLÉ D'IDEMPOTENCE EST (id_regulier, date_prevue), PAS LA DATE RÉELLE.
# Un rendez-vous du 1er jeudi déplacé au 2e jeudi garde `date_prevue` au 1er
# jeudi : le générateur qui repasse trouve la ligne et ne recrée rien à la
# date d'origine. S'il cherchait la date réelle, il recréerait l'original à
# chaque passage. D'où l'index UNIQUE ci-dessous, sur les seules lignes nées
# d'une règle (deux NULL ne se heurtent pas, la clause le rend lisible).
#
# `retouche` : posé dès que le bureau change date, heures, lieu, type,
# intitulé ou annonce, ou annule. Un changement de règle ne touche plus
# jamais une ligne retouchée. `version` : incrémentée à chaque retouche,
# c'est le SEQUENCE du `.ics` (un agenda qui a déjà importé le rendez-vous
# reconnaît la mise à jour à son UID, qui ne change pas, et à ce numéro).
SCHEMA_RENDEZ_VOUS = """
CREATE TABLE IF NOT EXISTS rendez_vous (
    id_rendez_vous    INTEGER PRIMARY KEY AUTOINCREMENT,
    date              TEXT NOT NULL,     -- 'AAAA-MM-JJ', jour LOCAL de début
    heure_debut       TEXT NOT NULL,     -- 'HH:MM' local
    heure_fin         TEXT NOT NULL,     -- 'HH:MM' local ; < début = le lendemain
    id_lieu           INTEGER NOT NULL REFERENCES lieux_rendez_vous (id_lieu),
    type              TEXT NOT NULL CHECK (type IN ('soiree', 'intervention', 'evenement_exterieur')),
    intitule          TEXT,              -- publié, facultatif ; sinon le nom du régulier, ou le type
    id_regulier       INTEGER REFERENCES rendez_vous_reguliers (id_regulier),
    date_prevue       TEXT,              -- 'AAAA-MM-JJ' proposée par la règle ; NULL = ponctuel
    retouche          INTEGER NOT NULL DEFAULT 0,
    annule            INTEGER NOT NULL DEFAULT 0,
    motif_annulation  TEXT,              -- publié, facultatif ; 120 caractères au plus
    annonce_publique  INTEGER NOT NULL DEFAULT 1,
    version           INTEGER NOT NULL DEFAULT 0,
    -- Fréquentation (série soirees, lot 2) : deux TOTAUX, jamais une personne.
    -- NULL = « pas encore compté », qui n'est PAS 0 : un bilan qui confondrait
    -- les deux mentirait au dossier de subvention. Les deux sont NULL ensemble
    -- ou renseignés ensemble (`frequentation.py`). Compter ne touche ni
    -- `retouche` ni `version` : le `.ics` public n'en dit rien.
    presents          INTEGER CHECK (presents IS NULL OR presents >= 0),
    premieres_venues  INTEGER CHECK (premieres_venues IS NULL
                                     OR (premieres_venues >= 0 AND premieres_venues <= presents)),
    CHECK ((id_regulier IS NULL) = (date_prevue IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_rendez_vous_prevu
    ON rendez_vous (id_regulier, date_prevue) WHERE id_regulier IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_rendez_vous_date ON rendez_vous (date);
"""

# LES JEUX D'UN RENDEZ-VOUS (série soirees, lot 3 ; app/jeux_rendez_vous.py).
# On n'y prête jamais : rien ici ne touche `prets` ni `pochettes`.
#
# EMPLACEMENTS D'UN RENDEZ-VOUS — les seuls AJOUTS (une valise, une armoire de
# plus). Celui du LIEU n'y est pas recopié : il se lit à chaque fois sur
# `lieux_rendez_vous.id_emplacement`, si bien que relier un lieu à un autre
# emplacement suit pour tous ses rendez-vous.
#
# JEUX JOUÉS — une ligne par (rendez-vous, boîte) : on veut savoir QUELS jeux
# servent, pas compter les parties ; un double scan ne compte pas deux fois.
# Ni état ni pochette : un jeu joué n'est jamais « sorti ». `note_le` (UTC
# ISO) : quand la note a été faite, rien de plus.
#
# Supprimer un rendez-vous emporte ses ajouts et ses notes (CASCADE) ; une
# boîte et un emplacement, eux, ne partent jamais sous une note (sans
# cascade : une boîte se retire, un emplacement s'archive). Aucune donnée
# personnelle, aucun texte libre.
SCHEMA_JEUX_RENDEZ_VOUS = """
CREATE TABLE IF NOT EXISTS rendez_vous_emplacements (
    id_rendez_vous  INTEGER NOT NULL REFERENCES rendez_vous (id_rendez_vous) ON DELETE CASCADE,
    id_emplacement  INTEGER NOT NULL REFERENCES emplacements_rangement (id_emplacement),
    PRIMARY KEY (id_rendez_vous, id_emplacement)
);
CREATE TABLE IF NOT EXISTS rendez_vous_jeux_joues (
    id_rendez_vous  INTEGER NOT NULL REFERENCES rendez_vous (id_rendez_vous) ON DELETE CASCADE,
    id_exemplaire   TEXT NOT NULL REFERENCES exemplaires (id_exemplaire),
    note_le         TEXT NOT NULL,   -- UTC ISO
    PRIMARY KEY (id_rendez_vous, id_exemplaire)
);
CREATE INDEX IF NOT EXISTS idx_jeux_joues_exemplaire ON rendez_vous_jeux_joues (id_exemplaire);
"""

# LES SORTIES DE VALISE (série soirees, lot 4 ; app/valises.py,
# docs/conception-rendez-vous.md § 11). Une valise est un emplacement de
# rangement comme un autre : AUCUNE marque « valise » dans
# `emplacements_rangement`, tout emplacement actif peut partir. Ce ne sont
# pas des prêts : rien ici ne touche `prets` ni `pochettes`, une boîte partie
# en valise n'est pas « sortie » au sens du comptoir.
#
# SORTIE — ses PROPRES dates, en jours LOCAUX (comme `rendez_vous.date`) :
# la valise part la veille, ou couvre plusieurs jours. `retour_le` reste NULL
# tant que le contrôle du retour n'est pas terminé. Une seule sortie en cours
# par valise (index unique partiel). `cree_le` (UTC ISO) : quand le contenu a
# été figé, rien de plus.
#
# RENDEZ-VOUS COUVERTS — une sortie se rattache à un ou plusieurs
# rendez-vous. Supprimer un rendez-vous retire la LIAISON (CASCADE), jamais
# la sortie : elle peut en couvrir d'autres, et son contrôle a de la valeur
# seul.
#
# CONTENU FIGÉ — les boîtes au parc rangées dans la valise au départ. Le
# contenu de la valise change au fil des mois ; celui-ci ne bouge plus.
# `etat_retour` : NULL (pas encore revenu), « revenu », « manquant » (posé en
# terminant le retour), « retrouve » (un manquant revenu après coup).
# `etat_le` (UTC ISO) : le dernier changement d'état. `id_signalement` : le
# signalement créé au carnet pour ce manquant (un seul par boîte et par
# sortie). Annuler une sortie (avant tout contrôle) emporte son contenu et ses
# liaisons (CASCADE) ; une boîte, un emplacement et un signalement ne partent
# jamais sous une sortie (sans cascade). Aucune donnée personnelle, aucun
# texte libre.
SCHEMA_SORTIES_VALISE = """
CREATE TABLE IF NOT EXISTS sorties_valise (
    id_sortie       INTEGER PRIMARY KEY AUTOINCREMENT,
    id_emplacement  INTEGER NOT NULL REFERENCES emplacements_rangement (id_emplacement),
    depart_le       TEXT NOT NULL,   -- 'AAAA-MM-JJ', jour LOCAL
    retour_le       TEXT,            -- 'AAAA-MM-JJ', jour LOCAL ; NULL = contrôle pas terminé
    cree_le         TEXT NOT NULL    -- UTC ISO : le contenu a été figé à cet instant
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_sorties_valise_en_cours
    ON sorties_valise (id_emplacement) WHERE retour_le IS NULL;
CREATE TABLE IF NOT EXISTS sorties_valise_rendez_vous (
    id_sortie       INTEGER NOT NULL REFERENCES sorties_valise (id_sortie) ON DELETE CASCADE,
    id_rendez_vous  INTEGER NOT NULL REFERENCES rendez_vous (id_rendez_vous) ON DELETE CASCADE,
    PRIMARY KEY (id_sortie, id_rendez_vous)
);
CREATE TABLE IF NOT EXISTS sorties_valise_contenu (
    id_sortie       INTEGER NOT NULL REFERENCES sorties_valise (id_sortie) ON DELETE CASCADE,
    id_exemplaire   TEXT NOT NULL REFERENCES exemplaires (id_exemplaire),
    etat_retour     TEXT CHECK (etat_retour IS NULL
                                OR etat_retour IN ('revenu', 'manquant', 'retrouve')),
    etat_le         TEXT,            -- UTC ISO du dernier changement d'état
    id_signalement  INTEGER REFERENCES signalements (id_signalement),
    PRIMARY KEY (id_sortie, id_exemplaire)
);
CREATE INDEX IF NOT EXISTS idx_sorties_valise_contenu_exemplaire
    ON sorties_valise_contenu (id_exemplaire);
"""

SCHEMA_STATEMENTS = (
    SCHEMA_TITRES,
    SCHEMA_CATEGORIES_JEU,
    SCHEMA_EMPLACEMENTS_RANGEMENT,
    SCHEMA_CATEGORIES_SIGNALEMENT,
    SCHEMA_EXEMPLAIRES,
    SCHEMA_SIGNALEMENTS,
    SCHEMA_PRETS,
    SCHEMA_POCHETTES,
    SCHEMA_PARAMETRES,
    SCHEMA_APPAREILS,
    SCHEMA_SESSIONS_BUREAU,
    SCHEMA_FICHES_BGG,
    SCHEMA_ANNONCES_ECRAN,
    SCHEMA_TOMBOLA_EDITIONS,
    SCHEMA_TOMBOLA_TIRAGES,
    SCHEMA_TOMBOLA_NUMEROS,
    SCHEMA_EDITIONS_EVENEMENT,
    SCHEMA_JEUX_DEMANDES,
    SCHEMA_LIEUX_RENDEZ_VOUS,
    SCHEMA_RENDEZ_VOUS_REGULIERS,
    SCHEMA_RENDEZ_VOUS,
    SCHEMA_JEUX_RENDEZ_VOUS,
    SCHEMA_SORTIES_VALISE,
    SCHEMA_INDEXES,
)
