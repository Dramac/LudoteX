# Guide développeur — LudoteX

Point d'entrée pour toute personne (ou IA) qui reprend le code. Il donne la vue
d'ensemble, les conventions, le flux d'une requête et la marche à suivre pour
étendre le projet. La conception de référence reste `docs/specification.md` ;
l'état d'avancement vit dans `CLAUDE.md`.

## 1. Vue d'ensemble

Application web de prêt de jeux de société pour un événement associatif. Les
bénévoles scannent un QR par boîte pour enregistrer prêts et retours ; le public
consulte un catalogue. Anti-vol par **numéro de pochette** (pièce d'identité
déposée), donc **aucune donnée personnelle dans le modèle de données du prêt**.
Les champs de texte libre qui peuvent malgré tout en recevoir une sont
recensés dans `CLAUDE.md` (« Règles métier ») : en ajouter un, c'est ouvrir
une porte.

Stack : **Python + FastAPI**, **SQLite**, templates **Jinja2**, un peu de **JS**
pour le scanner caméra. Servi par **uvicorn**.

Le code est rangé en couches : une **route** reçoit la requête (URL + verbe),
contrôle l'accès et choisit la page ; un **service** applique la règle métier et
touche **sa** base ; un **gabarit** met en forme le HTML. Les trois bases sont
indépendantes : quand le module tournois ou planning a besoin de l'identité de
l'événement, c'est **sa route** qui la lit dans `app/services.py` et la
transmet, jamais son service.

```mermaid
flowchart TB
    U["Téléphone, navigateur, écran de salle"] -->|"URL + GET / POST"| M["app/main.py<br/>branche les routeurs,<br/>garde de visibilité des modules"]
    M --> RP["app/routes/<br/>catalogue, prêt, scanner, sortis, admin,<br/>stats, live, maintenance, tombola…"]
    M --> RT["app/tournoi/routes*.py"]
    M --> RPl["app/planning/routes.py"]
    RP --> SP["app/services.py<br/>(et modules voisins)"]
    RT --> ST["app/tournoi/services.py"]
    RPl --> SPl["app/planning/services.py"]
    SP --> BP[("Base prêt<br/>app/models.py")]
    ST --> BT[("Base tournois<br/>app/tournoi/models.py")]
    SPl --> BPl[("Base planning<br/>app/planning/models.py")]
    RT -. "lit l'identité" .-> SP
    RPl -. "lit l'identité" .-> SP
    RP & RT & RPl --> J["app/journal.py<br/>fichier à vocabulaire fermé"]
    RP & RT & RPl --> G["app/templates/ (Jinja2)"]
    G -->|"page HTML"| U
```

## 2. Conventions (respectées partout)

- **Langue : français** pour le code, les variables, fonctions, colonnes,
  commentaires et messages. (Quelques noms d'API FastAPI/SQLite restent en
  anglais : `request`, `router`, `conn`…).
- **Séparation des responsabilités** :
  - `app/models.py` : schéma SQL (aucune logique).
  - `app/db.py` : ouverture de connexion + initialisation.
  - `app/services.py` : **toute** la logique métier et les requêtes SQL.
  - `app/routes/*.py` : HTTP uniquement (lire les paramètres, appeler les
    services, rendre un gabarit). **Pas de SQL ni de logique métier ici.**
  - `app/templates/*.html` : présentation (Jinja2).
  - `app/static/` : CSS et JS.
- **Connexion SQLite** : les services reçoivent `conn` en paramètre (testables) ;
  les routes l'ouvrent via `get_connection()` et la ferment en `try/finally`.
- **Fonctions internes** : préfixe `_` (ex. `_rendu`, `_police`).
- **Docstrings** : chaque module et chaque fonction non triviale en possède une
  (rôle, Args, Returns, cas limites).

## 3. Les deux clés non négociables

- `id_exemplaire` (TEXT) : une boîte physique, encodée dans le QR
  (`/jeu/<id_exemplaire>`). Stockée en TEXT pour préserver les zéros de tête.
- `reference_titre` : regroupe les exemplaires d'un même jeu (stats). Générée
  comme slug normalisé du nom à la création ou au premier import, puis
  **figée** : un jeu renommé à l'écran la garde (voir § 10, ré-import).
  Seul `services.rattacher_exemplaires` change la référence d'une boîte dans
  l'application (§ 10, rattachement) ; l'import le fait aussi, par son UPSERT.

Ne jamais renommer/retyper ces deux colonnes : le reste du schéma peut évoluer.

## 4. Modèle de données de la base de prêt (voir `app/models.py`)

- `titres` (PK `reference_titre`) : catalogue + colonnes optionnelles nullables.
- `exemplaires` (PK `id_exemplaire`, FK → titres). `retiree_le` non nul :
  boîte **retirée** du parc, jamais supprimée (voir § 10, retrait). Un code
  de forme `X01`…`X99` est **éphémère** : il ne se reconnaît qu'à sa forme,
  par `services.est_code_ephemere` (jamais une expression recopiée ; en SQL,
  `services.condition_non_ephemere`), et n'existe en base qu'une fois nommé
  au comptoir (`docs/conception-jeux-ephemeres.md`). `entree_le` : entrée au
  parc d'une boîte qui n'y était pas depuis toujours (posée quand on nomme un
  QR éphémère) ; NULL = depuis toujours. Le seul code qui change est celui
  d'une boîte éphémère libérée (`services.liberer_code_ephemere`) : une table
  nouvelle qui référence `exemplaires` doit rejoindre
  `services.TABLES_CODE_DE_BOITE` (un test compare la liste au schéma).
- `prets` (historique complet, jamais purgé) : `date_retour IS NULL` ⇒ sorti.
- `pochettes` : occupation du moment des numéros (recyclés, sans plafond).
- Tables annexes de la même base, dont `fiches_bgg` : copie datée des fiches
  BoardGameGeek, clé `bgg_id` (jamais `reference_titre`), hors export CSV ;
  elle garde l'adresse de la vignette de la boîte, jamais l'image (sa copie
  est un fichier, `app/vignettes.py`, voir §10).
- `annonces_ecran` (PK `id` en `AUTOINCREMENT` : un identifiant n'est jamais
  réutilisé, le bouton « Effacer » d'une page restée ouverte ne peut pas viser
  une autre annonce) : les annonces de l'écran de salle, texte libre public,
  effacées sous `secure_delete` et retirées de toute archive. Règles dans
  `services`, section « Annonces de l'écran de salle ».
- `tombola_editions`, `tombola_tirages`, `tombola_numeros` (toutes en
  `AUTOINCREMENT`) : la tombola, des numéros et des heures sans aucun texte
  libre. Logique dans `app/tombola.py`, conception dans
  `docs/conception-tombola.md`. Ce que voit le public (écran de salle,
  `/tombola`, accueil) passe par une seule lecture,
  `tombola.numeros_affiches`, sans identifiant de ligne.
- `editions_evenement` (`AUTOINCREMENT`) : les éditions de l'événement,
  datées en jours locaux inclus par le bureau. Logique dans `app/editions.py`
  (conversion en bornes, libellés, refus du chevauchement) ; `/stats` résout
  `edition=<id>` en `debut` / `fin` **dans la route**, avant tout calcul.
  Sans rapport avec `tombola_editions` (des sessions de tirages).
- `jeux_demandes` (`AUTOINCREMENT`) : les jeux demandés au comptoir, une
  ligne par demande (nom tapé, `cle` = `services.slug_titre(nom)`, date UTC,
  `jeton_formulaire` UNIQUE contre le double envoi), sans colonne d'origine.
  Texte libre jamais public : logique et conditions de la porte dans
  `app/jeux_demandes.py`, toute suppression ou réécriture sous
  `secure_delete` (un test l'inventorie). **Règle d'archive** : les demandes
  partent dans les archives, comme le planning ; une purge les retire des
  archives suivantes (`VACUUM` des copies), les antérieures les gardent
  jusqu'à leur rotation. Clôture : gardées ; formation : effacées.
  `docs/conception-jeux-demandes.md`.
- `lieux_rendez_vous`, `rendez_vous_reguliers`, `rendez_vous` (toutes en
  `AUTOINCREMENT`) : les rendez-vous hors événement (série soirees). Un lieu
  renvoie à `emplacements_rangement` (ses jeux sur place) ; un rendez-vous
  régulier propose des dates ; un rendez-vous est une occurrence, avec la
  clé d'idempotence `(id_regulier, date_prevue)` (index unique) — jamais la
  date réelle, sans quoi un rendez-vous déplacé reviendrait. Heures locales
  `HH:MM`, converties en UTC pour le seul `.ics`. Création à l'avance par
  `rendez_vous.preparer`, appelée à l'affichage (une lecture quand c'est
  couvert, marque `rendez_vous_prepare_jusqu_au` dans `parametres`).
  Fréquentation (lot 2, `app/frequentation.py`) : deux colonnes nullables
  de `rendez_vous`, `presents` et `premieres_venues`, ajoutées aussi par
  `_MIGRATIONS_COLONNES` (la table existait déjà) ; **NULL = pas encore
  compté**, jamais 0, les deux NULL ou renseignées ensemble ; incrément
  atomique (`COALESCE(presents, 0) + 1` sous `services.transaction`).
  Clôture : intactes ; formation : rendez-vous gardés, comptages remis à
  NULL. `docs/conception-rendez-vous.md`.
- `rendez_vous_emplacements` et `rendez_vous_jeux_joues` (série soirees,
  lot 3, `app/jeux_rendez_vous.py`) : les emplacements **ajoutés** à un
  rendez-vous (celui du lieu n'y est pas recopié, il se lit sur
  `lieux_rendez_vous`) et les jeux notés joués, clé primaire sur
  `(id_rendez_vous, id_exemplaire)`. Cascade depuis `rendez_vous`, aucune
  depuis `exemplaires` ni `emplacements_rangement` : la seconde figure dans
  `services.TABLES_CODE_DE_BOITE` (libération d'un QR éphémère), et
  `formation._vider_base_pret` la vide **avant** `exemplaires`. Jamais la
  table `prets`. Le mode rangement au scanner lit
  `services.rangement_contexte_effectif` (le local pendant un rendez-vous en
  cours), toutes les autres lectures la bascule `rangement_contexte` ; son
  cookie porte le contexte (« local:3 »).
- `sorties_valise`, `sorties_valise_rendez_vous`, `sorties_valise_contenu`
  (série soirees, lot 4, `app/valises.py`) : une sortie de valise (un
  emplacement, des jours locaux de départ et de retour, une seule en cours
  par valise — index unique partiel), les rendez-vous qu'elle couvre, et son
  contenu **figé** au départ avec l'état de chaque boîte au retour. Cascade
  depuis la sortie ; la liaison part avec un rendez-vous supprimé, jamais la
  sortie. Le contenu figure dans `services.TABLES_CODE_DE_BOITE` ; la
  formation vide les trois tables avant `signalements` et `exemplaires`.
  L'écran de contrôle du retour pose sa propre `data-scan-cible` et écrit
  par un GET idempotent, comme `/scanner/ranger`. Jamais la table `prets`.
  Le kit de publication (lot 5, `app/kit_publication.py`) n'ajoute aucune
  table : il lit les rendez-vous et dessine en mémoire.
- `categories_jeu` (vocabulaire, `cle` UNIQUE) et `titres_categories`
  (liaison ordonnée par `rang`) : les catégories de jeu en liste. Découpage
  d'une case et clé de rapprochement dans `app/categories_jeu.py`, module pur ;
  écriture par `services.ecrire_categories_titre`, seule (voir § 10).

**État déduit, pas stocké** : un exemplaire est *sorti* s'il a un prêt non clos.

## 5. Flux d'une requête (exemple : prêter un jeu)

```mermaid
sequenceDiagram
    actor B as Bénévole
    participant S as scanner.js
    participant R as routes/pret.py
    participant A as auth.exiger_jeton
    participant V as services.py
    participant D as Base prêt
    participant J as journal.py
    B->>S: scanne le QR de la boîte
    S->>R: GET /pret/{id}
    R->>V: info_exemplaire, pret_en_cours
    V->>D: lecture
    R-->>B: pret.html (bouton « Prêter »)
    B->>R: POST /pret/{id}/preter
    R->>A: jeton bénévole ou session admin ?
    A-->>R: accordé (sinon 403, page « accès réservé »)
    R->>V: preter_si_disponible
    V->>D: BEGIN IMMEDIATE, plus petit numéro libre, INSERT du prêt
    V-->>R: numéro de pochette (ou deja_sorti)
    R->>J: une ligne « pret », jamais le numéro
    R-->>B: pret.html avec le numéro en grand
```

1. Le bénévole ouvre `/scanner` (protégé par jeton) → `static/js/scanner.js`
   décode le QR et redirige vers `/pret/<id>`.
2. `routes/pret.py` (`ecran`) appelle `services.info_exemplaire` /
   `pret_en_cours`, puis rend `templates/pret.html`.
3. Le bénévole tape « Prêter » → POST `/pret/<id>/preter`.
4. `routes/pret.py` (`action_preter`) appelle
   `services.preter_si_disponible`, qui contrôle l'état, attribue le plus petit
   numéro libre et insère le prêt dans une seule transaction.
5. La page est re-rendue avec un `resultat` affichant l'emplacement.

`app/main.py` assemble le tout : montage de `/static`, enregistrement des
routeurs, gestionnaire d'erreur 403 (page « accès réservé »).

## 6. Authentification (voir `app/auth.py`)

Pas de comptes : un **jeton** unique (`PRET_TOKEN`) protège `/pret/*` et
`/scanner`. Lien d'activation `/acces?jeton=…` → cookie de
400 jours (`auth.DUREE_COOKIE_JETON`), reposé à chaque requête autorisée ;
l'échéance du jeton, elle, est vérifiée par le serveur à chaque requête et se
prolonge sans changer le jeton (`auth.prolonger_jeton`). Sans jeton
configuré → **mode ouvert** (dev) avec avertissement au démarrage. Le reste
(catalogue, fiches, stats) est public.

## 7. Scripts hors-web (`scripts/`)

- `import_csv.py` : importe le catalogue (tolérant aux colonnes, idempotent).
  `python -m scripts.import_csv <fichier.csv>`.
- `generate_qr.py` : génère les étiquettes QR (PNG + planche PDF).
  `python -m scripts.generate_qr --planche`.
- `reinitialiser_mot_de_passe.py` : remplace le mot de passe admin en base
  (mot de passe oublié ; aussi appelé par `install.sh`). Mot de passe lu sans
  écho, jamais en argument ; refuse une base absente plutôt que d'en créer une
  vide ; `--env` vise une autre instance. Procédure : `docs/deploiement.md` § 9.
- `captures_wiki.py` : régénère les captures d'écran du wiki sur une instance
  jetable (voir § 8, « Régénérer les captures du wiki »). Poste de
  développement seulement : `pip install -r requirements-dev.txt`.

## 8. Lancer et tester en local

Pour tester le scanner caméra depuis un smartphone (tunnel HTTPS), voir
`docs/lancement-local.md`. En bref, pour lancer l'application :

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m app.db
python -m scripts.import_csv <catalogue.csv>
uvicorn app.main:app --reload
python -m pytest -q          # tests
```

Tests : `tests/test_services.py` (logique métier, base en mémoire) et
`tests/test_routes.py` (routes via `TestClient`, base temporaire par test).

### Régénérer les captures du wiki

Les images du wiki (`wiki/images/`) ne se prennent pas à la main : le script
`scripts/captures_wiki.py` les régénère toutes, à relancer à chaque version
qui change un écran illustré. Il prépare une instance jetable dans un dossier
temporaire (son propre fichier d'environnement, désigné par
`LUDOTEX_ENV_FILE` ; jamais `data/` ni le `.env` de la racine), la peuple
avec `app.formation` à graine fixe, pose une identité d'association
**fictive** par `/admin/identite`, prépare chaque état au clic, puis
photographie les pages avec Playwright. Il échoue si le navigateur contacte
autre chose que `127.0.0.1`.

```bash
pip install -r requirements-dev.txt          # une fois
python -m playwright install chromium        # une fois
python scripts/captures_wiki.py --liste      # la liste, sans rien lancer
python scripts/captures_wiki.py              # toutes (une demi-minute environ)
python scripts/captures_wiki.py --seulement guide-benevole-pret-disponible
```

Chaque capture se déclare dans la liste `CAPTURES` du script : nom
(`<page>-<sujet>.png`), page cible, format, profil, préparation, adresse,
cadrage et **texte alternatif**. Le texte alternatif vit dans le script ; la
page du wiki en porte une copie (`![texte](images/<nom>.png)`), et
`tests/test_captures_wiki.py` vérifie que les deux concordent, que chaque
image citée est déclarée et qu'aucune image n'est orpheline.

**Avant de committer le wiki, ouvrir chaque image régénérée** : une recherche
de texte ne trouve rien dans un PNG. Le bandeau doit porter le nom fictif,
aucun jeton ni chemin de la machine ne doit apparaître. Une image fausse se
corrige dans le script, jamais à la main. Les heures affichées (tirage,
durée d'une sortie, début d'un tournoi) suivent l'horloge : deux passes ne
donnent pas exactement les mêmes octets pour ces images-là.

## 9. Comment étendre — recettes

- **Ajouter une colonne au catalogue** : 1) l'ajouter (nullable) dans
  `SCHEMA_TITRES` de `models.py` ; 2) la mapper dans `COLONNES` + l'INSERT de
  `import_csv.py` ; 3) prévoir une migration `ALTER TABLE` pour les bases déjà
  créées ; 4) l'afficher dans le gabarit voulu.
- **Ajouter une table** : un `SCHEMA_…` en `CREATE TABLE IF NOT EXISTS` dans
  `models.py`, ajouté à `SCHEMA_STATEMENTS` ; `init_db` la crée au démarrage
  et à chaque restauration de sauvegarde, sans autre migration (exemple :
  `editions_evenement`). Une colonne ajoutée **plus tard** à une table
  existante, elle, demande son `ALTER TABLE` (`_MIGRATIONS_COLONNES`).
- **Ajouter une page** : créer `app/routes/xxx.py` exposant un `router`, l'inclure
  dans `app/main.py`, ajouter un gabarit. Mettre la logique dans `services.py`.
- **Mettre une page au menu** : une entrée dans `ENTREES` d'`app/menu.py`
  (libellé, icône, adresse, condition de visibilité — un module, un tuple de
  modules, ou `None`), puis sa clé dans le groupe de chaque public qui la
  voit (`GROUPES`). Aucun gabarit à toucher : la barre du bas, le panneau
  « Plus » et le menu large la rendent (`docs/ui-composants.md` § 27).
  `tests/test_menu.py` vérifie qu'elle a un groupe connu.
- **Mettre une page dans l'administration** : une entrée dans `ENTREES`
  d'`app/admin_menu.py` (libellé, icône, adresse, débuts `aussi` pour ses
  fiches et sous-pages, `ordinateur=True` si elle est faite pour un grand
  écran, `niveau=BUREAU` si le bureau y a accès — sans niveau, elle reste à
  l'administrateur), puis sa clé dans un groupe de `GROUPES`. `base.html` lui
  pose alors le cadre (bandeau latéral, fil « ← Administration · groupe »,
  bandeau d'ordinateur) dès qu'un administrateur, ou le bureau pour ses
  entrées, est connecté, et le tableau de bord ajoute sa tuile
  (`docs/ui-composants.md` § 28). `tests/test_admin_menu.py` vérifie qu'elle
  mène à une route `GET` et que chaque page d'administration rend le cadre ;
  `tests/test_acces_bureau.py`, qu'une entrée ouverte au bureau mène à une
  route de `OUVERTES_AU_BUREAU`, et l'inverse.
- **Déclarer une section** (un autre ensemble de pages avec sa colonne
  gauche, ouvert aussi aux bénévoles s'il le faut) : dans le module de la
  section, un `Section(nom, accueil, entrees, groupes, fil=…, sortie=…)`
  d'`app/sections.py`, avec des `EntreeSection` qui portent chacune leur
  `niveau` (`Niveau.BENEVOLE`, `BUREAU`, `ADMIN` par défaut) ; le niveau de
  l'accueil est celui de la section. Puis l'inscrire dans
  `sections.inscrites()`, seul registre. Le `nom` est obligatoire et
  distinct de « Administration » : c'est l'`aria-label` du bandeau. Une
  adresse appartient à une seule section : pour reprendre une page d'une
  autre section (`/programme/gestion`), retirer son entrée de l'une et la
  déclarer dans l'autre. `tests/test_sections.py` vérifie le registre
  (`sections.problemes()`) ; rien à écrire dans les gabarits
  (`docs/ui-composants.md` § 28). Exemples complets : `app/section_jeux.py`
  (lot grand-ecran-3) et `app/section_tournois.py` (lot grand-ecran-4, qui
  reprend aussi une page bénévole de l'administration). Ce qu'un déplacement entraîne : laisser à l'ancienne
  section un **renvoi** (`replace(entree, renvoi=True)`, pour garder son
  bandeau et ses tuiles), faire lire les titres de page dans le nouveau
  domicile, adapter les tests qui rattachaient la page à l'ancienne
  section ; une entrée bénévole vers un module réglable porte `menu=` (la
  clé de l'entrée du menu dont elle suit la visibilité, et dont sa page est
  une page : `/tournoi/aide` suit « tournois », début `/tournoi/`) ; le fil
  d'une section ouverte aux bénévoles se borne souvent aux pages du bureau
  (`Fil(libellé, adresse, niveau=BUREAU)`), avec au besoin le groupe d'avant
  (`lieu=`) et une page bénévole où le bureau le garde (`aussi=`). Un renvoi
  de l'administration vers une entrée bénévole se met au niveau bureau sans
  suivre le menu (`replace(e, renvoi=True, niveau=BUREAU, menu=None)`). `tests/test_acces_bureau.py::
  test_menu_et_gardes_alignes` parcourt toutes les sections inscrites.
- **Ajouter une liste réglable** (une liste de noms que le bureau ajoute,
  renomme, archive, réordonne et supprime, comme les types de séance ou les
  catégories de signalement) : un réglage de même forme que
  `_LISTE_CATEGORIES` dans `app/routes/admin.py` (forme décrite en tête de
  `app/templates/_liste_reglable.html`), les routes de sa base (ajout,
  renommer, archiver, réactiver, monter, descendre, et la suppression en deux
  temps : `GET …/{id}/supprimer` rend `admin_supprimer_entree.html`, le
  `POST` exige `confirmation=oui`), puis les macros `formulaire_ajout` et
  `carte_liste` dans le gabarit. Une liste de la base des tournois passe par
  la fabrique `_routes_liste_programme` ; une liste d'une autre base garde
  ses routes à elle (un service ne traverse jamais une autre base). Ajouter
  la liste à `LISTES` de `tests/test_listes_reglables.py`.
- **Lire les boîtes (`exemplaires`) dans un nouveau lecteur** : décider ce
  qu'il fait d'une boîte retirée, et passer par l'une des deux fonctions de
  `services`, jamais par une condition recopiée. Un écran du parc
  d'aujourd'hui (catalogue, disponibilité, étiquettes, rangement) :
  `condition_au_parc(alias)`. Une **statistique** qui compte des boîtes ou
  des jeux du catalogue : `condition_au_parc_pendant(debut, fin, alias)` —
  au parc pendant la période, c'est-à-dire jamais retirée ou retirée après
  son début, ET entrée au parc avant sa fin (`entree_le`) ou depuis
  toujours ; un bilan publié ne bouge pas quand on retire une boîte l'année
  suivante, ni quand un jeu de passage est nommé l'année suivante. Une
  borne absente ne filtre rien de son côté. Les prêts, eux, ne se filtrent pas. Un historique (prêts,
  signalements, sortis) ne change pas.
- **Ajouter un filtre catalogue** : étendre `services.lister_catalogue` (clause
  WHERE paramétrée) + le formulaire de `catalogue.html` + la normalisation dans
  `routes/catalogue.py`.
- **Protéger une nouvelle route bénévole** : ajouter
  `_=Depends(exiger_jeton)` à la signature. Une route d'administration
  commence par `if (garde := _garde(request)): return garde`.
  `tests/test_gardes_routes.py` parcourt toutes les routes et exige une garde
  sur toute méthode d'écriture et sous `/admin`, `/pret`, `/scanner`,
  `/sortis`, `/maintenance`, `/planning/admin`, `/tombola/gestion`. `garde_module` n'en est **pas** une (il
  règle la visibilité). Une route qui doit rester ouverte s'ajoute à
  `EXCEPTIONS`, **avec sa raison**.
- **Écrire une cellule de tableur** : passer par `exports.ecrire_cellule`
  (Excel) ou `exports.neutraliser_csv` (CSV), jamais `ws.cell(value=…)` sur
  une donnée saisie : une valeur commençant par `=`, `+`, `-`, `@`, une
  tabulation ou un retour chariot deviendrait une formule (SEC-06).
- **Paramètre de chemin numérique** : le déclarer avec son convertisseur,
  `/{id_x:int}`, et pas seulement par l'annotation `int`. Sans convertisseur,
  une valeur non entière est routée puis refusée en 422 ; avec, elle ne
  correspond à aucune route et tombe sur la 404 conviviale.
  `tests/test_validation_page.py` parcourt toutes les routes et le vérifie.
- **Module « prêts longue durée »** (comptes, e-mails) : chantier non encore
  spécifié publiquement (cloisonnement + RGPD à traiter comme pour le planning).

## 10. Pièges connus

- `templates.TemplateResponse` : signature **(request, nom, contexte, …)** —
  `request` en premier (version récente de Starlette).
- **Routes et dépendances en `def`, jamais en `async def`.** L'application
  tourne avec un seul worker. FastAPI fait tourner une fonction `def` dans un
  fil à part, une `async def` sur la boucle d'événements : si elle ouvre
  SQLite, chaque attente de verrou (`busy_timeout`) fige tout le site,
  comptoir compris. Pour lire des champs à nom variable (`score_<id>`,
  listes), prendre le formulaire en dépendance :
  `form: FormData = Depends(envois.formulaire)`. Seules exceptions, les deux
  routes de l'import du programme, qui lisent leur corps en flux borné et
  passent le reste par `run_in_threadpool` ; `tests/test_routes_synchrones.py`
  en tient la liste.
- **Code de classement : un seul domicile, `app/classement.py`.** Listes de
  lettres, validation, lecture de la colonne CSV et les deux formats y vivent ;
  `app/etiquettes.py` ne fait que dessiner. Les **trois producteurs**
  d'étiquettes (route PNG, planche PDF, `scripts/generate_qr.py`) lisent
  chacun les trois lettres par **leur propre requête SQL** : une colonne
  ajoutée au code de classement doit l'être aux trois, sans quoi un producteur
  imprime sans elle, en silence (`tests/test_classement.py` les espionne).
  Les listes se remplissent dans les tests par `monkeypatch.setattr` — d'où
  `classement._listes()`, qui les relit à chaque appel.
- **Un jeu renommé à l'écran garde sa référence ; l'import doit le
  retrouver.** `reference_titre` est le slug du nom *d'origine*. Si l'import
  recalculait le slug du nom du fichier, « Catane » corrigé en « Catan »,
  exporté puis ré-importé, créerait un titre `CATAN`, y déplacerait les
  boîtes et laisserait `CATANE` vide, avec sa fiche BoardGameGeek, ses lettres
  et sa correction. D'où `scripts/import_csv.py::resoudre_reference`, qui lit
  l'état de la base **avant** d'écrire (simulation comprise) : une boîte déjà
  connue dont le nom a le même slug que le nom actuel de son titre y reste ;
  un nouveau nom qui ne désigne qu'un titre existant le rejoint ; sinon, le
  slug comme avant. La propriété « exporter puis ré-importer ne change rien »
  est verrouillée par `tests/test_fiche_jeu.py` ; toute colonne ajoutée à
  `titres` doit la tenir (une valeur que l'export écrit, l'import doit la
  relire à l'identique — d'où les bornes de `services.BORNES_FICHE`).
- **Deux jeux de même nom ne se rejoignent pas : on les réunit par le
  rattachement.** Le renommage ne touchant pas la référence, « time line »
  corrigé en « Timelines » reste à part de `TIMELINES`. Le geste vit dans
  `services` (`homonymes`, `preparer_rattachement`, `rattacher_exemplaires`,
  section « Rattacher les boîtes ») et sur la fiche (`routes/admin.py`,
  `rattacher_confirmer` / `rattacher_appliquer`, gabarit
  `admin_rattacher.html`). Une seule fonction calcule ce qui est repris et
  perdu, pour l'écran de confirmation comme pour l'écriture : elle tourne
  de nouveau dans la transaction. Le jeu vidé est **supprimé** (seul
  `DELETE FROM titres` hors du mode formation) ; ses fichiers d'image sont
  nettoyés par la route, après la transaction (`_menage_vignettes`). Une
  colonne ajoutée à `titres` doit trouver sa règle de complétion dans
  `preparer_rattachement`, ou y être écrite comme perdue. `modifie_le` est
  posé sur la cible : un fichier d'import d'avant le rattachement le défait
  (la règle de `resoudre_reference` est inchangée), mais
  `corrections_defaites` le signale comme une boîte qui quitte une fiche
  corrigée.
- **Une sortie sans pochette ne se teste pas par `motif == "tournoi"`.**
  Tournoi et démo (lot comptoir-3) sont deux motifs d'une même règle,
  `services.SORTIES_SANS_POCHETTE` : sans pièce d'identité, numéro 0, hors
  statistiques. Un lecteur demande `services.sortie_sans_pochette(motif)`
  (aussi exposé aux gabarits), qui donne les mots à afficher ; le JS de
  `/live` reçoit le mot déjà calculé (`genre`). Un motif ajouté là l'est
  partout : écran de prêt, `/sortis`, fiche, écran de salle, journal,
  organisation, achats.
- **Une boîte se retire, elle ne se supprime pas.** `prets` et
  `signalements` la référencent sans cascade : la supprimer effacerait des
  prêts déjà comptés. `services.retirer_exemplaire` /
  `remettre_en_service` (section « Retirer une boîte du parc »), sous
  `transaction` ; une boîte sortie est refusée. `preter`, `sortir_sans_pochette`
  et `transferer_pochette` refusent une boîte retirée eux-mêmes
  (`BoiteRetiree`, que `routes/pret.py::_sans_conflit` traduit en message) :
  ne pas se fier au seul écran. Le code reste pris ; l'import met de côté
  toute ligne qui le porte (`import_csv.ecarter_retirees`) — sans quoi un
  autre nom ferait changer de jeu la boîte retirée, ses prêts avec. Une
  seule date est gardée : la remise en service l'efface.
- **`titres.categorie` est une copie verrouillée : ne jamais l'écrire à la
  main.** La liste des catégories d'un titre fait foi (`titres_categories`) ;
  la colonne en garde la jointure (« Cartes, Ambiance ») pour ce qui
  l'affiche tel quel (carte du catalogue, fiche publique, étiquettes, export).
  Les filtres, eux, lisent la liste (voir le point suivant). Un seul chemin
  écrit l'une et l'autre, ensemble : `services.ecrire_categories_titre`.
  L'import, « Créer un jeu », l'éditeur de fiche et la migration y passent ;
  un `UPDATE titres SET categorie` ailleurs ferait diverger la copie, et
  `tests/test_categories_jeu.py::_verrou` tombe (essai de mutation fait au
  lot categories-1). Comparer une saisie à la base se fait sous **forme
  canonique** (`services.forme_canonique_categories`) : « cartes, ambiance »
  face à « Cartes, Ambiance » n'est pas un changement.
- **Filtrer par catégorie : une condition, des clés.** Le catalogue public,
  « Ranger les jeux » (par `lister_catalogue`) et les étiquettes en lot
  partagent `services.CONDITION_PORTE_CATEGORIE`, un `EXISTS` par clé, joints
  en ET. L'adresse porte la **clé** (`?categorie=cartes&categorie=ambiance`),
  déclarée en liste dans la route (`str | None` ne garderait que la dernière
  valeur) et lue par `categories_jeu.cles_du_filtre` : découpage, clés
  inconnues ignorées, borne `FILTRE_CATEGORIES_MAX`. Une écriture de masse
  qui rejoue un filtre **refuse** une clé inconnue au lieu de l'ignorer.
- **L'éditeur ne réordonne jamais les catégories d'un jeu.** Les cases
  arrivent dans l'ordre de la page ; `categories_jeu.composer` garde d'abord
  celles du jeu dans leur ordre, puis les nouvelles, puis le champ
  « Ajouter une catégorie ». Recomposées dans l'ordre de la page, « Cartes,
  Ambiance » deviendrait « Ambiance, Cartes » au premier enregistrement sans
  changement : `modifie_le` posé, et un faux « correction défaite » au
  ré-import.
- **`COLLATE NOCASE` ne replie que l'ASCII.** « É » et « é » y restent
  différents, et les accents ne sont jamais ignorés. Tout rapprochement « sans
  casse ni accents » se fait en Python sur une clé calculée et stockée
  (`categories_jeu.cle`), jamais par un `COLLATE` (l'emplacement local,
  `obtenir_ou_creer_emplacement_rangement`, se contente encore de `NOCASE`).
- **Colonnes de `titres` que l'import n'écrase pas** : les trois lettres,
  `bgg_id` (`COALESCE`) et la marque `bgg_absent`, parce qu'elles ne viennent
  pas du tableur du bureau. La marque voyage dans la colonne « Fiche
  BoardGameGeek » sous la valeur réservée « pas sur BGG » (`bgg.PAS_SUR_BGG`) ;
  un identifiant, du fichier ou de la base, la retire.
  Toutes les autres sont écrasées, case vide comprise ; celles que l'écran
  corrige sont listées par `services.CHAMPS_FICHE`, et un import qui en défait
  une le dit (`import_csv.corrections_defaites`, colonne `modifie_le`).
- **Un seul module parle au réseau : `app/bgg_api.py`** (client de l'API de
  BoardGameGeek, et téléchargement des images de boîte depuis la série
  « images », voir plus bas). `app/bgg.py`, lui, ne fait que lire un identifiant : un test
  par AST verrouille l'un et l'autre. Trois règles tiennent le reste :
  **jamais d'appel à l'affichage** (la route lit la copie `fiches_bgg` ; seul
  un bouton d'administration appelle BGG), **jamais d'appel sous
  transaction** (la base est écrite après, en une transaction courte), et
  **le jeton lu au seul `bgg_api._jeton`**, à chaque appel, envoyé en en-tête
  et nulle part ailleurs — les erreurs de `urllib` sont remplacées par
  `EchecBGG` sans chaînage, pour qu'aucune trace ne transporte la requête.
  Un lot (`recuperer_lot`) ne lance un appel que s'il peut finir avant
  `BORNE_LOT_S` (40 s), sous les 60 s du `proxy_read_timeout` par défaut de
  nginx : en changeant le délai ou la pause, refaire ce calcul.
- **La cadence et le moteur de recherche BGG** (série « fiche », lot 3). Tous
  les appels du processus passent par `bgg_api._appeler`, qui réserve un
  créneau dans `bgg_api.CADENCE` : deux appels quelconques sont espacés d'au
  moins `INTERVALLE_APPELS_S` (3 s), qu'ils viennent du même clic, de deux
  clics ou de deux personnes. Le verrou est en mémoire : il suppose l'unique
  worker de `deploy/ludotex.service` (comme le limiteur de débit). Il ne
  couvre que la réservation, jamais l'appel réseau. Un lot de la liste des
  jeux garde sa pause de 5 s ; une recherche simultanée peut retarder d'un
  créneau (3 s) le dernier appel qu'il lance, soit 43 s au pire au lieu de
  40 — encore sous les 60 s de nginx (chaque contrôle de la borne compte le
  temps réellement écoulé, attentes comprises). Le moteur (`app/bgg_recherche.py`,
  qui n'importe aucune bibliothèque réseau : il appelle `bgg_api` par
  défaut, et les tests lui passent un double) essaie les variantes du nom et
  s'arrête à la première égalité, garde cinq candidats, lit leurs fiches en un
  appel `thing` avec `stats=1` (la popularité départage des homonymes), puis
  les classe. Un clic est borné à `BORNE_CLIC_S` (20 s) par une échéance
  passée à chaque appel : la cadence refuse un créneau trop tardif
  (`EchecBGG("trop_long")`) et le délai d'un appel est raccourci pour finir
  avant elle ; les variantes laissent toujours le temps de lire les fiches.
  **Le texte cherché est un champ libre** : il part en POST (nginx journalise
  la ligne de requête, pas le corps), n'entre dans l'adresse de BGG qu'encodé,
  et la redirection qui suit ne porte que les identifiants des candidats —
  la page ne lit que leur copie en base, la recharger ne relance rien. La
  fixture autouse `_cadence_bgg_simulee` de `tests/conftest.py` pose une
  horloge simulée : aucun test n'attend les 3 s pour de vrai.
- **Vignettes BGG : une liste d'hôtes, deux copies** (série « fiche », lot
  4). L'adresse de l'image d'une boîte (`<thumbnail>`) est gardée dans
  `fiches_bgg.vignette` après contrôle par `bgg.lire_vignette` (`https:`,
  hôte exactement dans `bgg.HOTES_VIGNETTE`, longueur bornée), et
  recontrôlée à la lecture (`services.lire_fiche_bgg`). Le navigateur la
  charge chez BGG : aucune image n'est téléchargée ni stockée. Pour qu'elle
  s'affiche en production, la CSP doit autoriser ces hôtes dans `img-src` :
  c'est la `location /admin/` de `deploy/nginx-ludotex.conf` qui le fait,
  **et elle seule** (pages publiques et tableau de bord gardent la CSP stricte
  du niveau `server` ; la formation n'a ni clé BGG ni copie). La liste vit
  donc à deux endroits qui ne partagent aucun fichier ;
  `tests/test_nginx_configuration.py` vérifie qu'ils disent la même chose.
  Ajouter un hôte = les deux fichiers, plus le geste nginx sur le serveur.
  La colonne a trois états (NULL jamais lue, '' lue sans image, adresse) :
  `services.ids_bgg_a_recuperer` redemande les seules copies jamais lues.
  Depuis la série « images » (lot 1), la `location /admin/` ne sert plus
  qu'aux **candidats** de « Chercher sur BGG » : la fiche d'un jeu relié
  affiche la copie locale (point suivant).
- **Le second hôte réseau : les images de boîte copiées** (série « images »,
  lot 1). `bgg_api.telecharger_vignette` télécharge chez
  `cf.geekdo-images.com` une adresse qui doit passer `bgg.lire_vignette`
  telle quelle. **Sans le jeton** (images publiques), **sans suivre aucune
  redirection** (`urlopen` en suit dix par défaut, vers n'importe quel hôte :
  un ouvreur à part, `_OUVREUR_IMAGES`, les refuse), poids borné
  (`TAILLE_MAX_IMAGE_OCTETS`, en-tête puis lecture), délai
  (`DELAI_IMAGE_S`), et sa propre cadence (`CADENCE_IMAGES`, 0,3 s) qui
  n'emprunte pas les créneaux de l'API. Échec typé `EchecImage`, codes
  fermés. `app/vignettes.py` (ni réseau, ni base) contrôle l'image, la
  réencode en WebP sans métadonnées, l'écrit de façon atomique dans
  `data/vignettes-bgg/` sous le nom `<bgg_id>-<empreinte de l'adresse>.webp`
  et la sert par `/image/bgg/<n>.webp?v=<empreinte>` (`app/routes/images.py`,
  session d'administration, **ou** case « Afficher l'image de la boîte sur
  les fiches publiques » cochée — lue en base par la route à chaque requête,
  `services.lire_bgg_images_publiques` ; 404 nu sinon ; `Cache-Control`
  `public` quand la case est cochée, `private` sinon). Un seul balisage pour
  l'administration et la fiche publique : la macro `vignette_bgg(copie,
  adresse, legende)` de `app/templates/_vignette_bgg.html` (avec légende, un
  `<figure>`). **Le fichier fait
  foi** : aucune colonne, les copies sont hors du zip de sauvegarde, et
  `vignettes.a_copier` croise `services.vignettes_bgg_attendues` avec le
  dossier. Une image refusée pour de bon laisse une marque vide
  `<bgg_id>-<empreinte>.refus`, sans quoi le compte ne tomberait jamais à
  zéro. Le lot de la liste des jeux copie les images **après** les fiches,
  dans le temps qui reste sous `BORNE_LOT_S` (une seule horloge : celle de
  `bgg_api.CADENCE`). Ménage (`vignettes.menage`) au lot et à chaque
  changement d'identifiant ; formation vidée par `vignettes.vider`. En test,
  la fixture `fausses_images` de `tests/conftest.py` remplace
  `bgg_api._ouvrir_image` ; sans elle, `_aucun_reseau` fait échouer le test.
- **Le contrôle d'une image venue d'ailleurs a un seul domicile :
  `app/controle_image.py`** (format réel par Pillow, SVG refusé, dimensions
  avant décodage, décodage complet), appelé par le logo et par les
  vignettes. Il lève `ImageRefusee` avec un motif fermé ; chaque appelant le
  traduit dans ses mots (le logo garde ses messages et ses `detail` de
  journal). Un nouveau format accepté se décide chez l'appelant, jamais ici.
- **Pillow est épinglé** dans `requirements.txt` (il arrivait par
  `qrcode[pil]`) : logo, vignettes, étiquettes et visuels du kit de
  publication en dépendent directement. **Une seule police versionnée**,
  `app/polices/DejaVuSans.ttf` (licence à côté), sans graisse grasse : on
  hiérarchise par la taille, jamais par un faux gras. Elle ne dessine pas la
  plupart des émojis ; un texte saisi qui part dans une image passe par
  `kit_publication.texte_dessinable`, qui retire ce qu'elle ne dessine pas
  (sinon Pillow pose un carré vide). Une image générée se rend en mémoire
  (`BytesIO`), jamais dans un fichier : `tests/test_kit_publication.py` le
  vérifie en espionnant `Image.save`.
- **`add_header` de nginx n'est pas cumulatif.** Une `location` qui déclare
  un seul `add_header` perd **tous** ceux du niveau `server` : HSTS,
  X-Frame-Options, nosniff, Referrer-Policy et CSP. C'est pourquoi
  `/static/` et les pages d'erreur n'en déclarent aucun, et pourquoi la
  `location /admin/` de la production, qui élargit `img-src`, **recopie les
  cinq**. Le test cité au point précédent refuse toute `location` qui pose
  des en-têtes sans les recopier tous, à la seule différence d'`img-src` :
  modifier un en-tête du niveau `server` sans le reporter dans `/admin/` le
  fait échouer.
- **Le `.env` local atteint les tests.** `app/environnement.py` charge le
  `.env` de la racine dès l'import : un `BGG_TOKEN` posé là pour un essai
  réel rendait les boutons BGG actifs dans les tests, et un test a appelé BGG
  pour de vrai pendant l'écriture du lot fiche-2. D'où la fixture autouse
  `_aucun_reseau` de `tests/conftest.py` : elle retire `BGG_TOKEN` et fait
  échouer toute connexion vers une autre machine que la boucle locale. Un
  test qui veut un jeton en pose un, factice (`tests/test_bgg_donnees.py`).
- Planche PDF : passer un **PNG** à reportlab (pas l'objet PIL) pour préserver la
  couleur sans dépendre du codec JPEG.
- QR : l'URL encodée est **définitive** — ne tirer les étiquettes qu'une fois le
  domaine figé.
- Horodatages **UTC** en base ; conversion en heure locale à l'affichage si
  besoin.
- Limiteur de débit **en mémoire** : valable pour un seul worker uvicorn.
- **Une erreur de validation n'est pas une `HTTPException`.** Un paramètre de
  requête ou de formulaire qui ne se convertit pas (`?page=abc`) lève
  `RequestValidationError` ; `app/main.py::gestion_validation` la rend en page
  générique (code 422 conservé), jamais en JSON. Le détail de l'erreur n'est
  ni affiché ni journalisé : il recopie la valeur envoyée.
- **Statistiques : `motif IN MOTIFS_COMPTES`, pas `motif = 'pret'`.** Un prêt
  au public clos sans retour scanné porte le motif `oubli` : il compte dans les
  totaux, pas dans la durée moyenne (`app/services.py`, `MOTIF_OUBLI`). Une
  nouvelle requête de statistiques qui filtrerait `= 'pret'` en perdrait.
- **Un `Depends` ne passe pas avant le corps d'un formulaire.** FastAPI lit
  et analyse un envoi multipart (`UploadFile = File(...)`) **avant** de
  résoudre la moindre dépendance : une garde en `Depends` ou en tête de
  fonction arrive après que le fichier a été reçu et mis sur disque. Une
  route d'administration qui reçoit un fichier se déclare donc par
  `_envoi_admin` (`app/routes/admin.py`), dont la classe de route
  `RouteEnvoiAdmin` garde avant la lecture. Elle lit ensuite le fichier par
  `app.envois.lire_borne`, avec la borne de son usage, jamais par
  `fichier.file.read()` sans borne. `tests/test_envois_bornes.py` en est le
  modèle.
- **Le multipart n'atteint que les routes d'envoi.** Le middleware ASGI
  `app.envois.MultipartHorsEnvois` refuse en `415`, sans lire le corps, tout
  envoi `multipart/*` adressé ailleurs qu'à un chemin de
  `admin.CHEMINS_ENVOI` — liste que `_envoi_admin` remplit à la déclaration.
  Sans lui, toute route à `Form(...)`, `/admin/login` compris, analysait un
  fichier qu'on lui postait. Un nouveau formulaire `enctype="multipart/form-data"`
  vise donc forcément une route déclarée par `_envoi_admin`, sans quoi il
  est refusé dès le premier essai ; un test relie gabarits et liste blanche.
  Au-delà de `client_max_body_size` (20 Mo), c'est nginx qui refuse, avec la
  page statique `app/static/envoi-trop-volumineux.html`.
- **Pas de file d'écritures hors ligne** (service worker qui garderait prêts et
  retours pour les rejouer plus tard) : le numéro de pochette est attribué par
  le serveur, deux téléphones déconnectés attribueraient le même. La
  continuité d'une coupure se fait sur papier (wiki, « Si le site ne répond
  plus ») ; quand seule l'application est arrêtée, nginx sert
  `app/static/indisponible.html` (`error_page` des deux fichiers
  `deploy/nginx-ludotex*.conf`). Une file rejouée plus tard ne sauverait
  rien : la pièce d'identité est rangée dans sa pochette au moment du
  geste, avant toute resynchronisation.
- **Fichier d'environnement : un seul domicile, `app/environnement.py`.**
  Aucun module n'appelle `load_dotenv()` lui-même
  (`tests/test_environnement.py` le refuse). Sans `LUDOTEX_ENV_FILE`, c'est le
  `.env` à la racine du code, quel que soit le dossier courant ; avec, ce
  fichier-là et lui seul (l'instance de formation). Laissé à python-dotenv, le
  choix dépendait de la façon de lancer Python — dossier du module pour `-m`,
  dossier **courant** pour `-c` — et la formation héritait des clés de la
  production. Un chemin **relatif** dans une valeur reste lu depuis le dossier
  courant.
