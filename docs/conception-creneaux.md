# Conception — Créneaux : tournois et programme réunis

**Statut (lot creneaux-1) :**

- **Livré** : la liste des **lieux** (table `lieux_creneaux`, page
  d'administration « Lieux du programme », nombre de tables, suggestions de
  reprise des anciens textes de lieu) ; le **schéma** des créneaux, défini dans
  `app/tournoi/models.py` mais pas créé au démarrage ; la **migration**
  `migrer_vers_creneaux` (`app/tournoi/migration_creneaux.py`), écrite et
  éprouvée sur des bases de test, **non branchée** (un test le verrouille).
- **Pas encore livré** : l'appel de la migration au démarrage et le
  rebranchement des pages existantes sur les créneaux (lot creneaux-2) ; la
  fiche courte, l'import d'un tableur, les vues, le gagnant, les responsables
  internes et la préparation des sorties de boîtes (lots suivants). Rien de
  visible ne change pour le public ni pour les bénévoles.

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

Créée au démarrage (`SCHEMA_STATEMENTS`), **sans premier remplissage** : les
lieux sont ceux d'une salle, donc d'une association. Même patron que
`types_programme` (troisième liste de `programme._LISTES`, même gabarit
d'administration) : renommer, archiver, réactiver, réordonner ; la
suppression n'est refusée que sous un créneau rattaché. Tant qu'aucun créneau
n'existe, le compte d'usage vaut zéro (le lot creneaux-2 le branche sur
`creneaux.id_lieu`) : les anciens textes libres `tournois.emplacement` et
`programme.lieu` ne sont rattachés à rien et ne comptent pas.

Un nombre de tables de 0, négatif ou non numérique est refusé avec un
message, la saisie gardée dans le formulaire ; il n'entre jamais dans le
journal (le nom suffit, actions `programme_lieu_cree`, `_modifie`,
`_supprime`).

**Suggestions de reprise.** La page des lieux liste les textes distincts déjà
tapés dans `tournois.emplacement` et `programme.lieu` (espaces réduits, casse
ignorée) qui ne correspondent encore à aucun lieu de la liste, actif ou
archivé, chacun avec un bouton « Ajouter comme lieu ». La règle de
rapprochement (`programme.cle_nom_lieu`) est celle de la migration (§ 4) :
saisir les lieux avant la migration, c'est faire rattacher les anciens
textes.

### 3.2 `creneaux` — définie, pas encore créée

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

### 3.3 Liaisons — définies, pas encore créées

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
`idx_rencontres_creneau`). Au branchement, les anciennes instructions d'index
sur `id_tournoi` devront quitter le schéma de démarrage.

Ces instructions vivent hors de `SCHEMA_STATEMENTS` tant que les lecteurs
(`services.py`, `programme.py`) lisent l'ancien schéma : les créer, ou migrer
les données, les casserait. Le lot creneaux-2 les fait entrer dans le schéma
de démarrage en même temps qu'il rebranche les lecteurs.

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
2. copie chaque tournoi en créneau : `nom` → `intitule`, `nb_places` →
   `joueurs_max`, les autres champs à l'identique (`jeu`, `age`,
   `date_heure`, `duree_min`, `inscription_en_ligne`, `par_equipes`,
   `taille_equipe`, `mode_scoring`, `nb_rondes`, `bo3`,
   `restriction_nombre`, `date_creation`) ; `est_tournoi = 1` ;
   `format = 'equipes'` si `par_equipes`, sinon NULL ; `ancien_id_tournoi` ;
3. copie chaque élément de programme : `jauge` → `joueurs_max`, les autres à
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

### 4.1 Procédure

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

### 4.2 États d'un ancien tournoi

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

Chaque ancien tournoi reste ainsi visible exactement là où il l'était, à
condition que le lot creneaux-2 traduise les filtres : « pas brouillon »
devient « publié », « ouvrir les tournois du jour » passe de
`brouillon` à `publie` + `inscriptions`, et le bilan par état des
statistiques se recompose à partir des deux colonnes. Un état inconnu (base
retouchée à la main) est traité comme un brouillon : masqué plutôt
qu'exposé.

### 4.3 Ce qui reste, ce qui part

- `tournois`, `programme`, `programme_jeux` et `programme_publics`
  **restent**, non lus (rien de personnel) : un retour de version retrouve le
  programme. Ce qui est créé après la migration ne leur revient pas.
- Les anciennes `inscriptions` et `rencontres` **partent** (§ 9) : un retour
  de version **perd les inscriptions**. À écrire dans
  `docs/notes-de-deploiement.md` au lot qui branche la migration.
- **Anciennes adresses** (lot creneaux-2) : `/tournoi/<id>` et
  `/programme/<id>` retrouvent le créneau par `ancien_id_*` ; les `.ics` déjà
  abonnés gardent un `UID` stable.

Les § 5 à 8 (trame et import, capacité d'un lieu, vues, jour J) décrivent
des lots non livrés : ils rejoindront ce document avec les lots qui les
livrent.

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
tout. **Écart à traiter au rebranchement** : la désinscription et la
suppression d'un tournoi d'aujourd'hui (`tournoi/services.py`) ne posent pas
`secure_delete` ; le lot creneaux-2, qui réécrit ces requêtes, l'ajoute.
