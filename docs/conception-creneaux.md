# Conception — Créneaux : tournois et programme réunis

**Statut (lot creneaux-3) :**

- **Livré au lot creneaux-1** : la liste des **lieux** (table
  `lieux_creneaux`, page d'administration « Lieux du programme », nombre de
  tables, suggestions de reprise des anciens textes de lieu) ; le **schéma**
  des créneaux ; la **migration** `migrer_vers_creneaux`
  (`app/tournoi/migration_creneaux.py`).
- **Livré au lot creneaux-2** : la migration **branchée au démarrage**
  (`init_db`, ordre au § 4.6) ; les **identifiants** des tournois gardés et
  ceux du programme portés au-delà de tout ancien identifiant (§ 4.1) ;
  **tout ce qui lisait ou écrivait** les tournois et le programme passe par
  les créneaux, au travers d'un adaptateur qui garde signatures et clés
  (§ 4.5) ; les **anciennes adresses** redirigées et les `UID` des `.ics`
  stables (§ 4.4) ; le **refus de démarrer** si la migration refuse (§ 4.6) ;
  le **compte d'usage des lieux** réel (§ 3.1) ; l'**effacement sur les
  octets** des inscriptions (§ 9).
- **Livré au lot creneaux-3** : la **fiche courte** (§ 5.3) : un seul écran
  pour créer, modifier et dupliquer un tournoi ou un élément du programme,
  la case « C'est un tournoi », la duplication en chaîne ; les anciens
  formulaires redirigent vers elle.
- **Pas encore livré** : l'import d'un tableur, les vues,
  le gagnant, les responsables internes et la préparation des sorties de
  boîtes (lots suivants). Pour le public, rien ne change, sinon l'adresse
  des éléments du programme (l'ancienne redirige) et le nom d'un lieu tapé à
  la main, affiché sous le nom du lieu de la liste quand il y a été
  rattaché.

Les exemples sont génériques (« Scène », « Loges ») : les vrais lieux et le
vrai programme d'une instance sont des données en base.

---

## 1. Objet

LudoteX a deux objets pour une même réalité : le **tournoi** (`tournois`,
quatre états, inscriptions, scoring) et l'**élément de programme**
(`programme`, publié ou non). Une association, elle, planifie des **créneaux**
— une activité datée dans un lieu — souvent dans un tableur, une ligne par
séance, sans distinguer tournoi et initiation, puis annonce le tout par le
programme.

La série creneaux :

1. réunit les deux objets en un seul, le **créneau** : un tournoi est un
   créneau qui a en plus des inscriptions, un gagnant et, s'il le faut, un
   scoring ;
2. fait d'un tableur la porte d'entrée normale (trame générée par LudoteX,
   import avec aperçu, réimport qui met à jour) ;
3. donne plusieurs vues du week-end sur les mêmes données ;
4. ajoute des lieux à capacité, les boîtes à sortir, des responsables
   internes, le gagnant, l'inscription tenue par un bénévole.

## 2. Vocabulaire

| Mot à l'écran | Sens |
| --- | --- |
| **Créneau** | Une activité datée dans un lieu : tournoi, initiation, animation, temps fort. Mot de l'administration ; le public voit « Programme ». |
| **Type** | Liste existante `types_programme` (Atelier, Initiation…) : une étiquette d'affichage. Ce qui fait un tournoi, c'est la case **Tournoi** (`est_tournoi`), indépendante du type. |
| **Lieu** | Zone de la salle (Scène, Loges…) avec un **nombre de tables**. C'est le lieu d'un tournoi ou d'un élément du programme, devenu une liste ; à ne pas confondre avec le lieu d'un rendez-vous (base de prêt). Voir `docs/vocabulaire.md`, règle 4. |
| **Nombre de tables** | Combien de jeux peuvent se jouer en même temps dans un lieu. Vide = on ne sait pas. |
| **Boîtes** | Nombre d'exemplaires du jeu nécessaires ; vaut aussi le nombre de tables occupées. |
| **Format** | 1 contre 1, Équipes, Chacun pour soi, Initiation (liste fermée, § 3.4). |
| **Gagnant** | Pseudo ou nom d'équipe, un seul par créneau. |
| **Réf** | Identifiant d'une ligne de la trame, rempli par LudoteX. |

## 3. Modèle de données — base tournois

Tout reste dans la base tournois : aucune table de la base de prêt n'est lue
par le module ; le lien avec les jeux se fait par `reference_titre`, sans clé
étrangère (patron de `programme_jeux`).

### 3.1 `lieux_creneaux` — livrée

| Colonne | Type | Rôle |
| --- | --- | --- |
| `id_lieu` | INTEGER PK AUTOINCREMENT | |
| `nom` | TEXT NOT NULL | « Scène » |
| `tables` | INTEGER, nullable | capacité ; entier ≥ 1, NULL = inconnue (aucune alerte) |
| `actif` | INTEGER NOT NULL DEFAULT 1 | archivage doux |
| `ordre` | INTEGER NOT NULL DEFAULT 0 | ordre d'affichage |

Créée au démarrage (`SCHEMA_LISTES`), **sans premier remplissage** : les
lieux sont ceux d'une salle, donc d'une association. Même patron que
`types_programme` (troisième liste de `programme._LISTES`, même gabarit
d'administration) : renommer, archiver, réactiver, réordonner ; la
suppression n'est refusée que sous un créneau rattaché. Le compte d'usage
compte les créneaux (tournois et éléments) qui portent la clé du lieu
(`creneaux.id_lieu`), affiché dans la colonne « Utilisé par » ; un texte
resté dans `lieu_libre` n'est rattaché à rien et ne compte pas.

Un nombre de tables de 0, négatif ou non numérique est refusé avec un
message, la saisie gardée dans le formulaire ; il n'entre jamais dans le
journal (le nom suffit, actions `programme_lieu_cree`, `_modifie`,
`_supprime`).

**Suggestions de reprise.** La page des lieux liste les textes distincts
restés libres (`creneaux.lieu_libre`, espaces réduits, casse ignorée) qui ne
correspondent encore à aucun lieu de la liste, actif ou archivé, chacun avec
un bouton « Ajouter comme lieu ». La règle de rapprochement
(`creneaux.cle_nom_lieu`) est celle de la migration (§ 4) et de l'écriture
(§ 4.5). **Créer un lieu, ou renommer un lieu actif, rattache les créneaux
dont le texte libre porte ce nom** : « Ajouter comme lieu » relie les
créneaux qui ont fait naître la suggestion, au lieu de la faire disparaître
sur des créneaux toujours détachés (arbitrage du lot creneaux-2).

### 3.2 `creneaux` — créée au démarrage depuis le lot creneaux-2

Une table large plutôt qu'une table de base et une extension « tournoi » : le
tournoi n'ajoute que quelques colonnes, toutes nullables, et une seule table
garde les lectures (vues, écran de salle, statistiques) simples.

| Groupe | Colonnes |
| --- | --- |
| Identité | `id_creneau` PK, `ref` TEXT UNIQUE nullable (la « Réf » de la trame), `intitule`, `jeu` (texte), `description`, `id_type` → `types_programme` (sans cascade), `format` |
| Quand, où | `date_heure` (ISO UTC), `duree_min`, `id_lieu` → `lieux_creneaux` (nullable, sans cascade), `lieu_libre` (ancien texte non rattaché) |
| Logistique | `boites`, `joueurs_max`, `age` |
| Interne (portes, § 9) | `consigne_interne`, `responsables` |
| Publication | `etat` : `brouillon` · `publie` · `annule` |
| Tournoi | `est_tournoi` 0/1 NOT NULL DEFAULT 0, `inscription_en_ligne`, `par_equipes`, `taille_equipe`, `etat_tournoi`, `mode_scoring`, `nb_rondes`, `bo3`, `restriction_nombre` |
| Résultat | `gagnant` (porte, § 9) |
| Origine | `ancien_id_tournoi`, `ancien_id_element` (chacun unique quand renseigné, index unique partiel), `date_creation`, `date_modification` |

**Deux états au lieu d'un.** La publication (`etat`) dit si le public voit le
créneau. Le déroulé (`etat_tournoi`) ne concerne que les tournois, NULL
sinon :

| `etat_tournoi` | Sens |
| --- | --- |
| `prevu` (défaut) | publié, mais pas encore ouvert aux inscriptions |
| `inscriptions` | inscriptions ouvertes |
| `lance` | en cours |
| `termine` | terminé |

Un tournoi importé est donc publié sans être « ouvert aux inscriptions ». Le
défaut `prevu` est posé par le code (`models.ETAT_TOURNOI_DEFAUT`) : un
DEFAULT SQL ne peut pas dépendre d'`est_tournoi`. Comme pour `tournois.etat`,
aucune contrainte CHECK : les valeurs permises sont des constantes Python
(`ETATS_CRENEAU`, `ETATS_TOURNOI_CRENEAU`, `FORMATS`).

### 3.3 Liaisons

- `creneaux_jeux` (pendant de `programme_jeux`) et `creneaux_publics`
  (pendant de `programme_publics`), en cascade à la suppression du créneau.
- **Nouvelles** `inscriptions` et `rencontres`, sur `id_creneau` au lieu
  d'`id_tournoi`, mêmes colonnes et mêmes cascades qu'aujourd'hui
  (supprimer un créneau supprime ses inscriptions et ses rencontres ; retirer
  une inscription remet à vide le participant d'une rencontre).

**Noms d'index neufs.** `idx_inscriptions_tournoi` et
`idx_rencontres_tournoi` restent attachés à une table renommée ; un
`CREATE INDEX IF NOT EXISTS` du même nom sur la nouvelle table ne ferait rien,
sans erreur. Les nouvelles tables ont donc leurs propres noms
(`idx_inscriptions_creneau`, `idx_inscriptions_creneau_code`,
`idx_rencontres_creneau`), et les anciennes instructions d'index sur
`id_tournoi` ont quitté le schéma de démarrage au lot creneaux-2.

### 3.4 Format

Liste fermée en code (`models.FORMATS`), pas en base, pour pouvoir en déduire
des comportements :

| Format | Effet |
| --- | --- |
| `un_contre_un` | tournoi ; scoring proposé : élimination ou ronde suisse |
| `equipes` | tournoi par équipes ; taille d'équipe lue dans « 2v2 », « 4v4v4… » |
| `chacun_pour_soi` | tournoi ; scoring proposé : high score, ou gagnant seul |
| `initiation` | pas un tournoi : ni inscription ni gagnant par défaut |

NULL = format non précisé.

## 4. Migration

`migrer_vers_creneaux(conn)` (`app/tournoi/migration_creneaux.py`), sur une
base au schéma d'avant les créneaux :

1. crée les tables du § 3 ;
2. copie chaque tournoi en créneau, **sous son ancien identifiant**
   (`id_creneau = id_tournoi`) : `nom` → `intitule`, `nb_places` →
   `joueurs_max`, les autres champs à l'identique (`jeu`, `age`,
   `date_heure`, `duree_min`, `inscription_en_ligne`, `par_equipes`,
   `taille_equipe`, `mode_scoring`, `nb_rondes`, `bo3`,
   `restriction_nombre`, `date_creation`) ; `est_tournoi = 1` ;
   `format = 'equipes'` si `par_equipes`, sinon NULL ; `ancien_id_tournoi` ;
3. porte la séquence de `creneaux` au plus grand ancien identifiant
   (§ 4.1), puis copie chaque élément de programme : `jauge` → `joueurs_max`, les autres à
   l'identique (`intitule`, `description`, `id_type`, `date_heure`,
   `duree_min`, `etat`, `date_creation`) ; `est_tournoi = 0` ;
   `ancien_id_element` ; liaisons jeux et publics recopiées ;
4. **lieu** : un ancien texte qui correspond à un lieu **actif** (espaces
   réduits, casse ignorée) donne `id_lieu` ; sinon le texte, espaces réduits,
   va dans `lieu_libre`. À nom égal, le premier lieu dans l'ordre de la liste
   l'emporte ;
5. **états** des anciens tournois, tableau ci-dessous ;
6. recrée `inscriptions` et `rencontres` sur `id_creneau` en gardant les
   **mêmes identifiants** (les rencontres pointent les inscriptions, les codes
   de désinscription restent valides) et le même compteur d'identifiants (un
   identifiant supprimé n'est pas redonné). Une ligne dont le tournoi
   n'existe plus n'est pas recopiée ; un participant qui pointe une
   inscription disparue est remis à vide (ce que promettait la clé) ;
7. **supprime** les anciennes `inscriptions` et `rencontres` (§ 9) ;
8. renvoie un résumé chiffré : créneaux issus de tournois et du programme,
   inscriptions et rencontres recopiées ou ignorées, créneaux rattachés à un
   lieu, créneaux dont le texte est resté libre.

### 4.1 Identifiants

- Un créneau issu d'un tournoi garde **`id_creneau = ancien id_tournoi`** :
  `/tournoi/<n>`, les liens de désinscription et tout lien déjà partagé
  restent justes.
- **Avant** de recopier le programme, la séquence de `creneaux` est portée
  au plus grand ancien identifiant, tournoi ou élément, existant ou déjà
  donné puis supprimé (`sqlite_sequence`) : tout créneau créé ensuite
  (élément recopié ou créneau neuf) a un identifiant **supérieur à tout
  ancien identifiant**. Un ancien tournoi 7 et un ancien élément 7
  coexistent : le premier devient le créneau 7, le second un créneau au-delà.
- Une ancienne adresse `/programme/<n>` désigne donc sans ambiguïté
  l'ancien élément `n` (§ 4.4).

### 4.2 Procédure

`PRAGMA foreign_keys` est sans effet à l'intérieur d'une transaction : il est
coupé **avant** de l'ouvrir, tout se fait sous une seule
`services.transaction(conn)`, `PRAGMA foreign_key_check` porte sur les
tables écrites avant de valider (une seule ligne = tout est annulé), puis la
clé est rétablie dans un `finally`. Une anomalie ancienne dans une table
gardée et plus lue ne bloque pas à elle seule ; sa recopie dans un créneau,
si. La fonction refuse une connexion qui a déjà une transaction ouverte.

**Idempotence.** La migration est faite quand `inscriptions` a une colonne
`id_creneau` ; ce critère est relu sous le verrou d'écriture. La transaction
unique rend tout état intermédiaire impossible : une panne au milieu laisse
la base exactement comme avant (prouvé par un test qui provoque l'erreur
après la recopie). « La table `creneaux` existe » ne conviendrait pas : au
branchement, le schéma de démarrage la créera, vide, avant l'appel.

### 4.3 États d'un ancien tournoi

Établis dans le code : le public ne voit jamais un brouillon dans les listes
(`/tournois`, frise et « ça commence » de l'accueil, écran de salle, alerte
« rapportez les exemplaires ») ; tout autre état y apparaît ; la fiche
`/tournoi/<id>` et son `.ics` répondent quel que soit l'état.

| Ancien `etat` | `etat` du créneau | `etat_tournoi` |
| --- | --- | --- |
| `brouillon` | `brouillon` | `prevu` |
| `inscriptions` | `publie` | `inscriptions` |
| `lance` | `publie` | `lance` |
| `termine` | `publie` | `termine` |

Chaque ancien tournoi reste ainsi visible exactement là où il l'était :
l'adaptateur (§ 4.5) recalcule l'état d'avant à partir des deux colonnes.
Un état inconnu (base retouchée à la main) est traité comme un brouillon :
masqué plutôt qu'exposé.

### 4.4 Ce qui reste, ce qui part

- `tournois`, `programme`, `programme_jeux` et `programme_publics`
  **restent**, non lus (rien de personnel) : un retour de version retrouve le
  programme. Ce qui est créé après la migration ne leur revient pas.
- Les anciennes `inscriptions` et `rencontres` **partent** (§ 9) : un retour
  de version **perd les inscriptions**. Écrit dans
  `docs/notes-de-deploiement.md`, avec le moyen de revenir proprement
  (restaurer la sauvegarde prise par `update.sh` avant la mise à jour).
- Une base **neuve** ne crée plus les anciennes tables : elles ne servent
  qu'à la migration et au retour de version d'une base d'avant. Leur schéma
  reste dans `models.py` (`SCHEMA_ANCIENNES_TABLES`), pour la seule migration.
- **Anciennes adresses** : `/tournoi/<n>` est inchangée (même identifiant).
  `/programme/<n>`, si `n` est l'ancien identifiant d'un élément, redirige
  (301) vers l'adresse de son créneau ; sinon elle désigne le créneau `n`.
  Un créneau-tournoi s'affiche par `/tournoi/<id>`, un autre par
  `/programme/<id>` : une adresse de l'autre genre redirige vers la bonne
  plutôt que de répondre « introuvable » (fiches publiques et `.ics` ;
  `creneaux.redirection`). Les écrans bénévoles, eux, répondent
  « introuvable » à un identifiant de l'autre genre, comme avant à un
  identifiant inconnu.
- **`UID` des `.ics`** : `tournoi-<id>-…` et `programme-<id>-…` portent
  l'ancien identifiant quand le créneau en a un (`creneaux.id_uid`), et la
  partie horodatée ne dépend que du début : un abonné ne voit pas
  l'événement en double.

### 4.5 Lire et écrire : l'adaptateur (lot creneaux-2)

Les fonctions publiques de `tournoi/services.py` et `tournoi/programme.py`
gardent leurs signatures et la forme de ce qu'elles renvoient
(`t.id_tournoi`, `t.nom`, `t.emplacement`, `e.id_element`, `e.lieu`,
`e.jauge`…) : routes, gabarits et modules hors du sous-paquet n'ont pas
bougé. La traduction vit dans `app/tournoi/creneaux.py`, un seul domicile :

- `TOURNOIS_SQL` et `ELEMENTS_SQL`, deux tables dérivées qui présentent les
  créneaux `est_tournoi = 1` et `0` sous les colonnes d'avant ; toute écriture
  vise aussi le bon genre (`… AND est_tournoi = 1`) ;
- **états** : écriture par `ETATS_TOURNOI_VERS_CRENEAU` (§ 4.3), lecture par
  `ETAT_TOURNOI_SQL`. Un créneau publié dont le déroulé est `inscriptions`,
  `lance` ou `termine` reprend ce déroulé ; tout le reste se présente comme
  un brouillon. La combinaison **`publie` + `prevu`**, qu'aucun écran ne fait
  encore naître, se présente donc en brouillon (masquée des listes, fiche
  joignable, ouvrable par « Ouvrir les inscriptions ») ; un tournoi
  `annule` aussi, et « ouvrir les tournois du jour » ne le rouvre pas ;
- **lieu** : lu comme le nom du lieu rattaché, sinon `lieu_libre` ; écrit en
  rattachant le texte saisi au lieu actif de même nom, sinon dans
  `lieu_libre` (même règle qu'à la migration) ;
- **jauge, places** : `nb_places` et `jauge` lisent et écrivent
  `joueurs_max` ;
- **fiche d'un brouillon** : celle d'un tournoi répond, celle d'un élément
  répond « introuvable », comme avant ;
- **duplication** : recopie ce qu'elle recopiait (le lieu tel quel, rattaché
  ou libre) ; les colonnes portes (`responsables`, `consigne_interne`,
  `gagnant`) ne sont jamais recopiées, ni écrites par aucun chemin.

Plus rien ne lit les anciennes tables hors de `migration_creneaux.py` et des
schémas (un test le vérifie dans `app/` et `scripts/`).

### 4.6 Au démarrage : l'ordre de `init_db`, et le refus

`init_db` est appelé à l'import d'`app/main.py`, par `python -m
app.tournoi.db` (étape 4 de `deploy/update.sh`), par `app/formation.py` et
après une restauration. Même ordre pour une base neuve, une base d'avant et
une sauvegarde d'avant restaurée :

1. les trois listes (`SCHEMA_LISTES`), qu'aucune migration ne touche ;
2. base d'avant seulement : les anciennes tables qui lui manqueraient et les
   colonnes ajoutées au fil des versions, que la migration lit ;
3. premiers remplissages des types et des publics (avec, sur une base
   d'avant, la reprise de l'ancien texte libre `public_vise`) ;
4. base d'avant seulement : la migration, tout ou rien ;
5. les tables et index des créneaux.

**Si la migration refuse**, la base reste exactement comme avant et
LudoteX **refuse de démarrer**, avec un message en français sur la sortie
d'erreur (donc dans le journal du service et dans la sortie d'`update.sh`)
qui dit ce qui bloque et renvoie à la sauvegarde `avant-mise-a-jour-…` de
l'étape 1 d'`update.sh`. Démarrer quand même afficherait un programme vide
et des tournois disparus, sans un mot, à des bénévoles qui ne peuvent rien
y faire ; un service arrêté se voit tout de suite, et sa base est intacte.
La conduite à tenir est dans `docs/deploiement.md`, § 9. Une **restauration**
essaie d'abord la migration sur la copie extraite de l'archive : une
sauvegarde que la migration refuserait est refusée avant de toucher quoi que
ce soit.

## 5. Préparer le week-end

Les § 5.1 et 5.2 (trame et import) décrivent un lot non livré, comme les § 6
à 8 (capacité d'un lieu, vues, jour J) : ils rejoindront ce document avec les
lots qui les livrent.

### 5.3 La fiche courte (lot creneaux-3)

Le bureau a jugé la préparation d'un tournoi « peu intuitive » et sa
modification « peu pratique ». Réponse : **une seule fiche, courte**, pour
n'importe quel créneau ; le tournoi n'y est qu'une case.

**Adresses** (jeton bénévole en propre, arbitrage 4) : `/creneaux/nouveau`
(`?tournoi=1` coche la case), `/creneaux/<id>/modifier`,
`/creneaux/<id>/dupliquer` (`app/tournoi/routes_creneaux.py`). Tout le chemin
d'enregistrement vit dans `app/tournoi/fiche.py`, qui écrit dans `creneaux`
directement.

**Visibilité, deux clés** (arbitrage 14). La fiche répond si au moins un des
modules `programme` et `tournois` n'est pas désactivé
(`modules.garde_un_des_modules`, posé sur le routeur). La case « C'est un
tournoi » n'apparaît que si `tournois` n'est pas désactivé ; si seul
`tournois` est actif, elle est cochée et fixe. Un créneau dont le module est
désactivé ne s'ouvre pas par la fiche (tournoi sans `tournois`, élément sans
`programme`) : page « module indisponible ».

**Titre de la page.** Sans JavaScript, le titre ne peut pas suivre la case :
il suit l'adresse d'arrivée pour une fiche neuve (« Nouveau tournoi » par
« + Nouveau tournoi », « Nouvel élément du programme » par « + Nouvel
élément ») et le genre enregistré en modification (« Modifier le tournoi »,
« Modifier l'élément du programme »). Le mot « créneau » ne s'affiche pas :
c'est celui de l'administration et des adresses (`docs/vocabulaire.md`).

**Champs**, en quatre groupes (`<fieldset>`), dans l'ordre d'un téléphone :

| Groupe | Champs |
| --- | --- |
| Quoi | Jeu, Titre (facultatif), Type, Format (§ 3.4, « — » = non précisé), Description |
| Quand, où | Jour et heure de début (`datetime-local`), Fin (`time`), Lieu (texte + liste des lieux actifs) |
| Pour qui, combien | Joueurs max (vide = illimité ; limite des inscriptions d'un tournoi), Boîtes, Âge, Publics |
| Tournoi | C'est un tournoi ; repliées dessous : Inscription en ligne, Membres par équipe |

- **Jeu et titre.** `intitule` = le titre s'il est saisi, sinon le jeu ;
  `jeu` = le jeu, ou NULL (`creneaux.intitule_et_jeu`). C'est la règle de
  l'ancien formulaire de tournoi ; un créneau sans jeu (élément d'avant,
  animation, tournoi d'avant le champ « Nom du jeu ») se pré-remplit avec
  son intitulé dans « Titre », quel que soit son genre : cocher la case ne
  déplace rien. À valeurs égales, les
  listes publiques affichent exactement ce qu'elles affichaient.
- **Fin** : une heure. Plus tôt que le début, c'est le lendemain (même règle
  que la trame, arbitrage 7) ; égale au début, refusée. La durée se calcule
  en UTC (une nuit de changement d'heure compte pour ce qu'elle dure). Après
  enregistrement, la fiche affiche la date réelle de fin.
- **Lieu** : rattaché au lieu actif de même nom, sinon texte libre
  (`creneaux.lieu_saisi`, arbitrage 21).
- **Format Équipes = tournoi par équipes.** La case « par équipes » de
  l'ancien formulaire disparaît : le format Équipes l'allume, tout autre
  format l'éteint. Des membres par équipe sans le format Équipes sont
  **refusés** (choisir Équipes ou vider le champ), pour ne pas créer en
  silence un tournoi individuel dont l'inscription ne demanderait pas
  d'équipe.
- **Pas dans la fiche** : `responsables`, `consigne_interne`, `gagnant`
  (portes, lots 6 et 7), les états (pages de gestion), les jeux liés (page
  existante, lien depuis la fiche d'un élément en modification).

**Cocher, décocher « C'est un tournoi ».**

- Un élément devient tournoi : inscriptions à zéro, publication gardée,
  déroulé `prevu`. Un élément **publié** devient donc `publie` + `prevu`, qui
  se présente en brouillon (§ 4.5) et **quitte le programme public** jusqu'à
  l'ouverture des inscriptions. Arbitrage du lot : la fiche le dit **avant**
  d'enregistrer (aide reliée à la case) et **après** (bandeau avec le bouton
  **Ouvrir les inscriptions**, un tap). Rendre `publie` + `prevu` visible
  aurait demandé un nouvel état d'avant (`models.ETATS`, `TRANSITIONS`,
  `phase`) et une décision dans chacun de ses lecteurs (`lister_tournois`
  pour `/tournois` et `/live`, `tournois_imminents`, `planning` pour la frise
  de l'accueil, `tournoi_a_annoncer` pour l'alerte, `ouvrir_tournois_du_jour`,
  libellés d'état des gabarits) : écarté.
- Un tournoi redevient élément s'il n'a **ni inscription ni rencontre** ;
  sinon refus, saisie gardée, avec le geste à faire (retirer les inscrits
  depuis « Gérer le tournoi »). Ses colonnes de tournoi sont remises à zéro.
- L'adresse publique suit le genre ; l'ancienne redirige (§ 4.4).

**Dupliquer** : une page qui ne demande que le nouveau début (pré-rempli avec
le début suivant : début + durée). La copie recopie tout ce qui décrit le
créneau, publics et jeux liés compris, le lieu tel quel ; elle naît en
brouillon, sans inscription ni rencontre, sans scoring, jamais avec les
portes. Après chaque copie, la page se rouvre avec le début suivant et un
lien vers la copie : quatre séances, quatre taps.

**Refus.** Jeu et titre vides, début ou fin illisibles, fin égale au début,
fin sans début, nombre négatif, nul ou illisible (joueurs, boîtes, membres),
membres sans le format Équipes, case décochée avec des inscrits : rien n'est
écrit, la saisie est gardée, chaque champ fautif porte `aria-invalid` et son
message (`aria-describedby`), le premier reprend le focus.

**Anciennes adresses.** Les `GET` de `/tournoi/nouveau`, `/tournoi/<id>/editer`,
`/tournoi/<id>/dupliquer`, `/programme/nouveau` et `/programme/<id>/editer`
redirigent (303) vers la fiche, paramètres compris. Les `POST` restent
acceptés, par le même `fiche.enregistrer` avec leurs seuls champs (un champ
qu'ils ne connaissent pas n'est jamais effacé) et leurs réponses d'avant ; à
retirer dans une version ultérieure.

**Journal** : vocabulaire existant, selon le genre après enregistrement
(`tournoi_cree` / `programme_cree`, `tournoi_modifie` / `programme_modifie`) ;
un changement de genre est une modification du nouveau genre.

## 9. Données personnelles

| Champ | Qui l'écrit | Qui le lit | Effacement |
| --- | --- | --- | --- |
| `responsables` | bureau (trame), bénévoles (fiche) | bénévoles, bureau ; **jamais public, jamais journalisé, jamais sur l'écran de salle ni dans les `.ics`** | purge par le bureau ; vidé à la duplication d'édition |
| `consigne_interne` | idem | idem | idem |
| `gagnant` | bénévoles | **public** : écran de salle (annonce à la saisie), palmarès de l'édition | purge par le bureau (édition entière) |
| inscriptions | public ou bénévole | existant | désinscription, suppression du créneau |

`responsables`, `consigne_interne` et `gagnant` sont des **portes** (un texte
libre où quelqu'un finira par taper un nom). Elles existent dans le schéma
défini par le lot creneaux-1, que rien ne crée encore, et **aucun écran ne les
écrit** : chacune sera ouverte par son lot, avec sa consigne sous le champ
(« prénoms seulement, pour l'organisation » ; « pseudo, pas de nom
complet »), sa purge et sa ligne dans le guide RGPD.

**Les anciennes inscriptions ne sont pas gardées.** Garder les anciennes
`inscriptions` dans une table renommée casserait deux promesses faites aux
inscrits : la désinscription et la suppression du tournoi effacent le
pseudo ; une copie survivrait. Après recopie, la migration les supprime
(`DROP TABLE`) sous `PRAGMA secure_delete = ON`, qui écrase de zéros les
pages libérées, puis vide le journal d'écriture (`wal_checkpoint(TRUNCATE)`).
Un test le vérifie sur les **octets** du fichier, sans `VACUUM` : après
migration, chaque pseudo n'y figure qu'une fois (la nouvelle table) ; après
suppression de l'inscription, ou du créneau, sous `secure_delete`, plus du
tout.

**Effacer une inscription se fait sous `secure_delete`** depuis le lot
creneaux-2 (arbitrage 19, écart relevé au lot creneaux-1) : désinscription,
retrait d'un participant par un bénévole, suppression d'un tournoi ou d'un
élément (la cascade emporte ses inscriptions), réinitialisation de la
formation. Prouvé sur les octets du fichier, journal d'écriture compris,
avec une contre-épreuve sans `secure_delete` où le pseudo reste lisible.
