# Conception — Créneaux : tournois et programme réunis

**Statut (lot creneaux-8) :**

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
- **Livré au lot creneaux-4** : la **trame** `.xlsx` générée (§ 5.1),
  l'**import** par fichier ou par collage avec aperçu (§ 5.2), l'**alerte de
  capacité** des lieux (§ 6), dans l'aperçu et dans le bandeau de la fiche.
- **Livré au lot creneaux-5** : les **vues** (§ 7) : grille par lieu `/grille`,
  calendrier de `/programme` (tournois compris), « En ce moment / Ensuite », page
  publique d'un tournoi complétée, règle de la nuit sur les frises.
- **Livré au lot creneaux-6b** : le **gagnant** d'un tournoi, le **palmarès** `/palmares`
  et sa purge par l'administrateur (§ 9).
- **Livré au lot creneaux-6d** : l'**écran de salle** en trois colonnes, le programme du
  jour (§ 7), les gagnants du jour et leur annonce (§ 9).
- **Livré au lot creneaux-7** : les **responsables** et la **consigne interne** d'une
  séance (fiche, trame, import, gestion), et leur purge par l'administrateur (§ 9).
- **Livré au lot creneaux-8** : les **jeux liés d'un tournoi** et la **préparation de la
  sortie des boîtes** au début d'une séance (§ 8).
- Pour le public, rien ne change, sinon l'adresse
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
| Résultat | `gagnant` (porte, § 9) **ou** `id_inscription_gagnante` (lien vers une inscription) ; `date_gagnant`, l'instant de la saisie |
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

Un tournoi importé, en brouillon, se publie sans « ouvrir ses inscriptions ». Le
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
masqué plutôt qu'exposé. La migration ne crée donc **aucun** tournoi annoncé :
elle n'accepte que les quatre états de l'ancienne table.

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
  `ETAT_TOURNOI_SQL`, qui se construit à partir de la même table : un seul
  domicile. Un créneau publié reprend l'état de son déroulé, **`publie` +
  `prevu` étant « annoncé »** (§ 4.7) ; tout le reste se présente comme un
  brouillon, masqué. Un tournoi `annule` est « annulé » (§ 4.8) ;
- **lieu** : lu comme le nom du lieu rattaché, sinon `lieu_libre` ; écrit en
  rattachant le texte saisi au lieu actif de même nom, sinon dans
  `lieu_libre` (même règle qu'à la migration) ;
- **jauge, places** : `nb_places` et `jauge` lisent et écrivent
  `joueurs_max` ;
- **fiche d'un brouillon** : celle d'un tournoi répond, celle d'un élément
  répond « introuvable », comme avant ;
- **duplication** : recopie ce qu'elle recopiait (le lieu tel quel, rattaché
  ou libre) ; les colonnes portes (`responsables`, `consigne_interne`,
  `gagnant`) et `id_inscription_gagnante` ne sont jamais recopiées ; seul `gagnant.py`
  écrit le gagnant (§ 9), rien n'écrit encore les deux autres.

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

### 4.7 Le tournoi annoncé, et publier d'un coup (lot creneaux-4c)

Le bureau annonce ses tournois et inscrit sur une liste papier (arbitrage 24).
**`publie` + `prevu`** se présente donc sous l'état **`annonce`** (« Annoncé ») :
visible partout où l'est un tournoi ouvert (liste, page, accueil, `.ics`, écran de
salle, alerte « rapportez les exemplaires »), sans aucune inscription publique.

**Pseudos** (`services.noms_publics`) : la page publique ne montre aucun nom en
brouillon ni annoncé, ni après un tournoi terminé sans avoir été lancé. Retirer
l'annonce ou terminer ne publie donc pas la liste papier reportée par un bénévole.
Le nombre d'inscrits est dit. Les noms ne sont pas lus en base quand ils sont masqués.

**Publication groupée** (`publication.py`, `/creneaux/publier`, jeton bénévole) :
éléments brouillons vers publiés, tournois brouillons vers annoncés. Écran à part et
non « Tout publier » étendu : la gestion du programme est sous la garde du seul
module `programme`, et ses filtres ne décrivent pas un tournoi.

- Jamais un annulé, un tournoi ouvert, lancé ou terminé, ni un brouillon au déroulé
  incohérent ; jamais un module désactivé.
- Jamais une édition passée : `trame.en_cours`, à partir de la date de l'événement,
  ou d'aujourd'hui si elle manque ou date de plus de 30 jours
  (`trame.reference_publication`).
- **Liste affichée = liste écrite** : une séance affichée qui n'est plus publiable
  fait tout refuser, et la liste à jour revient. Une transaction, une ligne de
  journal par séance.

Il n'existe pas de dépublication groupée des tournois : « Tout dépublier » ne vise
que les éléments, et l'écran le dit.

### 4.8 Le tournoi annulé (lot creneaux-6a, arbitrage 27)

- **Stockage** : `etat = 'annule'`, seul. `etat_tournoi`, mode de scoring, inscrits,
  scores et rondes restent (`creneaux.DEROULE_GARDE`). Un import, qui n'écrit lui aussi
  qu'`etat`, donne donc le même état ; aucune migration.
- **Lecture** : déroulé connu, état `annule` ; déroulé NULL ou inconnu, brouillon
  (masquer plutôt qu'exposer). La colonne `annule` de `TOURNOIS_SQL` dit le fait brut :
  c'est **elle** que lisent les refus, pour qu'un annulé illisible ne s'ouvre pas.
- **Annuler** : depuis annoncé, inscriptions ouvertes, en cours. Pas depuis un
  brouillon (le public ne le voit pas) ni un terminé (il a eu lieu). Confirmation sans
  JS : le nombre d'inscrits, jamais leurs noms, et que LudoteX ne les prévient pas.
- **Rétablir** (`etat_retabli`) : lancé ou terminé, l'état d'avant ; sinon « Annoncé »,
  ou brouillon par un second bouton. Un **brouillon annulé par un import** (tournoi
  ou animation) reste masqué du public : page, `.ics`, `/live`. La colonne
  `jamais_public`, posée par chaque écriture qui annule et lue sur un annulé
  seulement (`creneaux.MASQUE_SQL`), le distingue ; il se rétablit en brouillon. Jamais
  « Inscriptions ouvertes » : des pseudos redeviendraient publics sans qu'on l'ait dit.
  Un tournoi lancé **sans score** revient aussi « En cours » : ses rencontres existent
  depuis le lancement, « Annoncé » permettrait un second tirage par-dessus.
- **Refus** de toute écriture de déroulé (état, lancement, scores, rondes, tours, ajout
  d'un inscrit, ouverture groupée), `annule` relu **sous le verrou**. La gestion
  s'ouvre avec « Rétablir le tournoi ». Une saisie de scores refusée reste à l'écran,
  avec « Rétablir le tournoi et enregistrer ». Retirer un inscrit, se désinscrire,
  modifier, dupliquer et supprimer restent possibles.
- **Public** : page lisible, bandeau, présentation entière, ni pseudo, ni classement, ni
  inscription ; `.ics` inchangé, comme celui d'une animation annulée. Absent de
  `/tournois`, de l'accueil, de `/programme` et de `/grille`. Sur `/live`, barré et dit
  pendant sa fenêtre, jamais « en cours », aucune alerte. Un bénévole le voit barré
  (« Annulés » sur `/tournois`, `/grille`).
- **Bilan** : une ligne « Annulé », seulement s'il y en a ; ses inscrits restent comptés.

### 4.9 Inscrire au comptoir (lot creneaux-6c, arbitrages 11 et 22)

`/tournoi/<id>/inscrits` (`inscrits.py`, `routes_inscrits.py`) est le **seul** endroit où un
bénévole inscrit, corrige et retire ; la gestion n'en garde que le nombre et un lien.
L'inscription publique (`services.inscrire`) ne passe pas par là.

- **Après un succès, redirection** : l'adresse porte l'identifiant de l'inscription, la page
  relit le nom. Recharger n'inscrit rien, et aucun nom n'est dans une adresse. **Après un
  refus**, page rendue au POST, saisie gardée, sans `no-store` : le navigateur ne saurait
  pas la redemander, et le retour en arrière donnerait son erreur brute.
- **Envoi rejoué** : un jeton par formulaire, gardé dans `inscriptions.jeton_envoi`. Même
  jeton, même nom : la même inscription. Même jeton, autre nom : une question. Et « Inscrire
  quand même » porte le nombre d'homonymes lus, si bien qu'il ne vaut pas pour un de plus.
- **Questions** (une seule réponse, « Inscrire quand même ») : complet, déjà inscrit (casse,
  espaces, formes Unicode et caractères invisibles ignorés). **Refus** : vide, trop long,
  annulé, terminé, et lancé selon le mode. High score et ronde suisse (s'il reste une ronde
  à tirer) prennent réellement la personne en compte ; élimination et round robin, non.
- **« Rétablir le tournoi et inscrire »** n'est proposé, et ne rétablit, que si
  l'inscription aboutit : pas de nom remis en public pour rien.
- **Corriger et retirer** dans tout état, sur la seule inscription de **ce** tournoi. Corriger
  garde code, rencontres et gagnant lié. Retirer se confirme sans JavaScript et dit ce qui en
  dépend : un résultat saisi reste, un match pas joué est gagné par forfait (`services.issue`,
  seul domicile de la lecture d'une place vide, retrait et désinscription par code compris).
- **Listes mêlées** : les membres se montrent quel que soit le format, aux bénévoles seuls.

## 5. Préparer le week-end

### 5.1 La trame (lot creneaux-4)

`GET /admin/creneaux/trame.xlsx` (session admin, arbitrage 4) génère un
classeur à la volée (`app/tournoi/trame.py`) ; rien n'est écrit, ni en base ni
sur le disque. Toute cellule passe par `exports.ecrire_cellule` (SEC-06).

- **L'édition en cours** (lot creneaux-4b). La trame et l'import ne
  connaissent qu'elle ; un seul domicile, `trame.en_cours`. Un créneau en fait
  partie si son jour **de trame** (règle de la nuit) est au plus tôt
  `MARGE_EDITION` (30 jours) avant le premier jour de l'événement ; pas de
  borne de fin ; **sans date**, il en fait partie ; **sans date d'événement**
  (vide, illisible, hors 2000-2100), tout en fait partie. Marge : l'événement
  est annuel ; trente jours gardent un montage, une avant-première ou une date
  décalée de deux semaines après coup (une séance qui sortirait de l'édition
  serait recréée en double au réimport), sans mordre sur l'édition d'avant. La
  date vient d'`evenement_date`, transmise par la route : aucun lien avec
  `editions_evenement`, qui sert les statistiques (`app/editions.py`).
- L'écran d'import dit à partir de quel jour. Il avertit, sans bloquer, quand la
  date n'est pas réglée, ou qu'elle est passée de plus de la marge (peut-être
  celle de l'an dernier) ; l'aperçu le redit.
- **Feuille « Programme »** : une ligne par créneau de l'édition en cours,
  **annulés compris** (un
  réimport ne les fait pas passer pour absents), triée par début. Colonnes :
  Réf · Tournoi · Jeu · Titre · Type · Format · Jour · Début · Fin · Lieu ·
  Joueurs max · Boîtes · Inscription en ligne · Âge · Publics · Description.
  Responsable(s) · Consigne interne (lot creneaux-7 : deux **portes**, § 9,
  en dernier, loin de ce qu'on remplit pour le public ; jamais de Gagnant).
  `trame.COLONNES` porte l'ordre et les libellés, pour l'écriture et la
  lecture. Le fichier téléchargé emporte ces deux textes : l'écran d'import et
  le mode d'emploi le disent, et la purge ne l'atteint pas.
- **Réf** = « C » suivi de l'identifiant du créneau. Générer la trame n'écrit
  donc rien, et un identifiant supprimé n'est jamais réattribué
  (`AUTOINCREMENT`) : une vieille Réf ne désigne jamais un autre créneau. La
  colonne `creneaux.ref` reste **inutilisée** (NULL partout).
- **Jour** : une vraie date, affichée « samedi 14/11/2026 » : l'année écrite
  distingue deux éditions, et suit des lignes recopiées puis collées. Liste déroulante du
  premier jour de l'événement (`evenement_date`, lu par la route) au dernier
  jour où un créneau de l'édition existe, deux jours au moins, un mois au plus. Sans date
  d'événement, elle part du premier jour où un créneau existe ; sans créneau
  non plus, pas de liste, et l'écran propose de régler la date.
- **La nuit** (arbitrage 7) : un début **avant 6 h** (`trame.FIN_DE_NUIT`)
  s'écrit et se lit sous le jour **qui précède** : dimanche 0 h 30 = « samedi »
  + « 00:30 ». 6 h pile est déjà le jour même. Une fin plus tôt que le début =
  le lendemain (règle de la fiche).
- **Listes déroulantes** (Tournoi, Type, Format, Jour, Lieu, Inscription en
  ligne), alimentées par une feuille masquée « Listes » : écrites dans la
  validation elle-même, elles se couperaient à 255 caractères et aux virgules.
  Elles proposent sans refuser.
- **Feuille « Mode d'emploi »**, courte. En-tête et Réf figés, Réf sur le gris
  neutre de la grille du planning.
- **Nom du fichier** : `programme-<premier jour>.xlsx`, ou `programme.xlsx` ;
  jamais le nom de l'association ni de l'événement.

### 5.2 L'import (lot creneaux-4)

`/admin/creneaux/importer` (session admin, `app/tournoi/routes_import.py`) :
déposer un fichier ou **coller** les lignes copiées depuis le tableur, voir
l'aperçu, corriger sur place, importer.

**Une saisie est juste si la fiche le dit.** `fiche.enregistrer` est coupé en
`fiche.verifier` (sans rien écrire) et `fiche.ecrire`. L'aperçu appelle le
premier, la confirmation les deux ; les messages de refus sont ceux de la
fiche. `importation.py` n'ajoute que ce que la fiche n'a pas à lire : un jour,
une heure, un format, un oui/non tapés en texte.

**Lecture tolérante** (`trame.py`) : colonnes reconnues par leur en-tête, dans
n'importe quel ordre, sans casse, accents ni espaces ; colonne inconnue ignorée
et nommée ; cellules en texte, nombre, date, heure, durée ou fraction de jour,
« 1900-01-01 00:30 » compris ; jours « samedi 14/11 », « 14/11/2026 »,
« samedi » ; formats « 1v1 », « 2v2 », « 4v4v4 », « FFA ». **Tournoi vide** :
déduit du format (arbitrage 17). **Inscription en ligne vide** : oui pour un
tournoi, comme la fiche. Seul un fichier illisible s'arrête, avec un message
qui dit quoi faire.

**Aucun état côté serveur** entre l'aperçu et la confirmation. L'aperçu est un
formulaire qui porte toutes les lignes, en textes ; la confirmation les relit
sans confiance, rebâtit le **même plan** (`importation.planifier`) sous le
verrou d'écriture, et n'écrit que si :

- l'**empreinte** de l'état n'a pas changé depuis l'aperçu. Grain : **tous**
  les créneaux (colonnes lues ou écrites, publication, publics, le seul FAIT
  d'avoir des inscrits ou des rencontres), les trois listes, les jours et les
  modules. Pas seulement les créneaux à modifier : une ligne « inchangée »
  écraserait une retouche faite entre-temps, un absent peut avoir reçu un
  inscrit, un créneau neuf peut remplir un lieu. Le **nombre** d'inscrits n'y
  entre pas : les inscriptions publiques feraient recommencer sans fin ;
- **aucune ligne n'est à corriger** (corrigée sur place, mise de côté par sa
  case, ou toutes d'un tap par **Importer sans les lignes à corriger**) ;
- aucun lieu ni type inconnu n'attend une réponse que la personne n'a pas vue
  (il peut apparaître avec une correction).

Sinon rien n'est écrit et l'aperçu se réaffiche, recalculé, avec le motif.
Tout s'écrit en une `services.transaction`.

**Les boutons de l'aperçu se distinguent par `formaction`**, jamais par
`name`/`value` : l'action vit dans l'adresse, sans dépendre du script anti
double-appui de `base.html` (un bouton désactivé pendant l'envoi ne transmet
pas sa valeur). Le
premier bouton du formulaire, celui de la touche Entrée, vérifie et n'importe
jamais.

**Règles de rapprochement.**

- Réf vide ou **inconnue** : séance nouvelle (en brouillon). Réf **recopiée** :
  la première ligne met à jour, les suivantes sont des séances nouvelles. Pas
  de colonne Réf : signalé, tout est nouveau. Une séance nouvelle du même nom à
  la même heure qu'une existante est signalée.
- **Une cellule vide efface**, dans toute colonne présente (Description, Âge, Lieu…
  comme les deux portes) ; une colonne **absente** garde la valeur enregistrée.
  Exceptions : Tournoi (vide = déduit du format) et Inscription en ligne (vide = oui).
  Pour les portes (lot creneaux-7), l'aperçu dit « ajouté », « modifié » ou « effacé »,
  **jamais le texte** ; un texte trop long met la ligne à corriger, avec la borne et
  sans le texte. Elles entrent dans l'empreinte : une retouche par la fiche entre
  l'aperçu et l'import fait recommencer.
- Un créneau modifié n'écrit que les champs **qui diffèrent**
  (`Saisie.fournis`) : ce que la trame ne sait pas dire (lieu ou type archivé,
  durée de plus d'un jour, membres par équipe) reste tel quel tant qu'on n'y
  touche pas. Une colonne absente du fichier garde la valeur enregistrée. Il
  garde aussi son état de publication ; un annulé le reste.
- **Absents** du fichier, dans l'édition en cours seulement : case **Annuler ce
  créneau**, décochée ; pas de case avec des inscrits ou des rencontres (l'aperçu
  renvoie alors au geste **Annuler le tournoi**, s'il est offert, § 4.8), ni sans date d'événement. **Jamais de
  suppression** (arbitrage 3).
- **Une séance d'une édition passée n'est jamais touchée**, ni ses
  inscriptions, ni ses rencontres. Sa Réf, dans un fichier de l'an dernier :
  Jour dans l'édition en cours, séance **nouvelle**, et la ligne le dit ; Jour
  d'une édition passée, ligne **laissée de côté**, comptée et nommée ; Jour
  illisible, ligne à corriger, puis l'une des deux règles. Créer ou reprendre
  un lieu pendant un import ne rattache que les textes libres de l'édition en
  cours (`programme.rattacher_textes_libres`, `creneaux`) ; à la main, la règle
  du § 3.1 ne change pas.
- **Jour avant l'édition en cours**, Réf vide, inconnue, ou d'une séance de
  l'édition que le fichier déplacerait : ligne **à corriger**. Une faute d'année
  ne crée ni ne déplace rien dans une édition passée.
- **Déplacement de plus de la marge** dans l'édition : ligne **à corriger** si la
  séance a des inscrits ou des rencontres (Réf et Jour modifiables sur place ;
  un déplacement voulu se fait depuis la fiche), **avertissement** sinon. C'est
  le seul garde-fou quand la date d'événement manque ou date de l'an dernier :
  les séances passées sont alors dans la portée, et une vieille Réf modifie
  celles qui n'ont ni inscrit ni rencontre.
- **La portée se recalcule** à chaque `planifier`, jamais lue du formulaire ; la
  date de l'événement entre dans l'empreinte. Capacité et doublons de nom se
  calculent dans l'édition. Les dates de l'aperçu portent leur année quand elle
  diffère de celle de l'événement.
- **Lieux et types inconnus** : création proposée, cochée, une case par nom ;
  une entrée **archivée** de même nom est proposée à la reprise plutôt que
  doublée. Arbitrage pour les types : même proposition que les lieux, cochée,
  parce que laisser vide perdrait ce que le bureau a tapé ; décochée, un
  créneau neuf n'a pas de type, un modifié garde le sien. Lieu décoché : texte
  libre. **Publics inconnus** : signalés, ignorés.
- **Changement de genre** : passe par la fiche (refusé avec des inscrits ;
  élément publié devenu tournoi : même avertissement).
- **Modules** : une ligne nouvelle ou modifiée dont le genre relève d'un module
  désactivé est à corriger ; une ligne inchangée ne l'est pas.
- **Jeux du catalogue** : arbitrage, le rapprochement avec un
  `reference_titre` attend le lot de la sortie des boîtes, qui en a besoin.
  L'import ne lit ni n'écrit `creneaux_jeux` : il ne délie donc jamais un jeu.
- **Côté bénévoles**, rien : un texte sur l'import dans la gestion du
  programme renverrait vers une page qui demande un mot de passe qu'ils n'ont
  pas.

**Bornes.** Fichier 2 Mo (`TAILLE_MAX_TRAME`, lu par `envois.lire_borne`) ;
10 Mo décompressés et 300 membres, contrôlés **avant** d'ouvrir l'archive ; une
DTD refusée (aucun classeur n'en a) ; 1000 lignes, 5000 parcourues, 100 colonnes, 600 000
caractères. Formulaires ordinaires lus par `envois.lire_formulaire_borne` :
collage 4 Mo, aperçu 8 Mo, sous les 20 Mo de nginx. Le fichier reste en
mémoire.

**Journal** : `programme_import`, des **nombres** seulement ; un refus écrit
son motif, jamais un titre, un lieu ni un nom de fichier.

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
- **Organisation interne** (lot creneaux-7), cinquième groupe, **replié** : Responsable(s)
  et Consigne interne, deux portes (§ 9), la consigne sous chaque champ. Un champ caché
  (`interne`) dit que la page les montrait : une fiche ouverte avant la mise à jour ne les
  efface pas. Les anciens formulaires n'y touchent pas.
- **Pas dans la fiche** : `gagnant` (porte, § 9, page de gestion), les états (pages de
  gestion), les jeux liés (page existante, lien depuis la fiche d'un élément en
  modification).

**Cocher, décocher « C'est un tournoi ».**

- Un élément devient tournoi : inscriptions à zéro, publication gardée,
  déroulé `prevu`. Un élément **publié** devient donc un tournoi **annoncé**
  (§ 4.7) : il reste public, sur la page Programme comme sur la page Tournois.
  La fiche le dit avant d'enregistrer. Dans l'autre sens, un tournoi annoncé
  redevient un élément publié.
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

## 6. Capacité d'un lieu (lot creneaux-4)

Un créneau occupe `max(boites, 1)` tables de son lieu pendant sa durée
(arbitrage 6). `capacite.depassements` (seul domicile, calcul pur) rend, pour
chaque lieu qui a un nombre de tables, les **intervalles** où la somme dépasse
ce nombre, avec le maximum atteint. Calcul exact sur les bornes : deux créneaux
bout à bout ne se chevauchent pas, deux dépassements qui se touchent n'en font
qu'un. Hors calcul : créneau annulé, sans lieu, sans début, lieu sans nombre de
tables. Sans durée, celle des grilles (`grille.DUREE_DEFAUT_MIN`).

Affiché, **jamais bloquant** : dans l'aperçu de l'import, l'import supposé fait
(« Scène, samedi 14 novembre de 17 h à 19 h : 3 tables occupées pour 2 » ; la
date est écrite, avec son année si elle diffère de celle de l'événement), pour
les seuls créneaux de l'édition en cours ; dans le bandeau
de la fiche après enregistrement, pour le seul lieu du créneau et pendant lui.

## 7. Les vues (lot creneaux-5)

| Vue | Adresse | Forme |
| --- | --- | --- |
| **Grille par lieu** | `/grille` | une ligne par lieu, l'axe des heures en colonnes ; CSS grid, **sans JS** ; imprimable, A4 paysage, un jour par page |
| **Calendrier** | `/programme` | la frise de l'accueil (`planning_fusionne`, `_frise_jour.html`), filtrable ; tournois compris si ce visiteur les voit |
| **« En ce moment » / « Ensuite »** | en tête de `/programme` | heure du serveur ; « Ensuite » = dans les deux heures ; rien hors événement ; les filtres ne s'y appliquent pas |

La vue par activité (la grille du bureau) n'est pas reproduite.

**Ce qui se montre, à qui** : `vues.seances`, une seule fonction. Le public voit ce
que montrent les listes publiques, par les mêmes conditions SQL
(`creneaux.TOURNOI_PUBLIC_SQL`, `ELEMENT_PUBLIC_SQL`). Un bénévole voit en plus les
brouillons et les annulés (barrés), **dits en toutes lettres**, les séances sans date,
les boîtes, les tables et les alertes de capacité. Un annulé n'est pas montré au
public : aucune liste publique ne le montre, sa fiche et `/live` le disent.
Jamais de porte (§ 9) ni de pseudo. Une séance non publique mène à sa fiche courte,
les autres à leur page publique.

**Modules** (`modules.modules_montres`) : un module désactivé ou fermé au visiteur n'y
verse rien, ni dans l'occupation. Un module **discret** non plus tant que l'autre est
visible (la page a alors des liens, qui l'exposeraient, règle de l'accueil) ; si aucun
ne l'est, la page n'a pas de lien et les discrets s'y lisent.

**Jours** : jours de programme (règle de la nuit, `grille.jour_de_programme`, seul
domicile) de l'édition en cours (`trame.en_cours`) qui ont une séance, plus les deux
jours de l'événement. Sans date d'événement, un message.

**L'axe.** Pas de pas fixe : une colonne entre deux instants qui comptent (début, fin,
heure pleine, changement d'occupation). Les positions sont exactes à la minute : deux
séances bout à bout partagent une sous-ligne et ne se touchent jamais par arrondi.
**Là où une séance est plus courte que 50 minutes d'axe, l'axe s'élargit**, dans toutes
les lignes à la fois : un bloc de dix minutes se lit sans survol et l'ordre reste vrai.
Contrepartie : les heures n'ont pas toutes la même largeur. Le calcul se fait en UTC
(nuit du changement d'heure). Une séance de plus de douze heures n'étire pas l'axe :
elle continue sur le jour suivant (« Suite : »).

**Ordre des lignes** : lieux actifs, lieux archivés encore utilisés ce jour-là,
une ligne par lieu tapé à la main (hors de la liste, par ordre alphabétique,
casse et espaces ignorés ; « hors de la liste des lieux » sous son nom, pour un
bénévole seulement), « Lieu à préciser ». Une ligne fourre-tout « Autre lieu »
empilait des lieux différents sur autant de sous-lignes, sous un nom qui ne
disait rien. **Chaque lieu ouvre par une ligne de titre** : vide sur grand
écran, où le nom tient la colonne de gauche sur toute la hauteur du lieu ; sous
640 px, la colonne des noms (un quart de l'écran) disparaît et le nom passe
dans cette ligne, au-dessus des séances, son texte collé à gauche au défilement. Arrivée sur un jour par ancre
(`#jour-AAAA-MM-JJ`). Entrée de menu « Grille par lieu » du lot menu-1 au lot agenda-3 ;
depuis le lot agenda-3b, c'est l'entrée « Programme » qui y mène (`app/menu.py`), et le
lien de tête de la grille vers la liste s'appelle « Programme en liste ». Liens aussi
depuis `/programme`, `/tournois`, l'accueil et la gestion.

**Frises** (accueil, `/programme`) : la nuit est rangée sous la veille, une séance n'est
plus coupée à minuit et l'heure dite est celle de sa vraie fin. Les couloirs se
calculent sur les lignes dessinées (pas de 30 minutes) : une séance courte n'en cache
plus une autre.

**Écran de salle** (`vues.aujourd_hui`, lot creneaux-6d) : le jour de programme, ce qui a
lieu puis ce qui vient. Aucune règle de visibilité propre : les séances sont celles de
`seances` ; les annulées et les places viennent de `programme.imminents`, avec sa fenêtre
de deux heures et sa règle du « jamais public ». Un module ne s'y tait que **désactivé**
(règle de projection), ou si le bureau a décoché sa case.

- **« En cours »** : commencé d'après l'heure et pas fini, **ou** lancé (même en avance, en
  retard ou sans date), parce que le bureau joue souvent sans lancer. Un tournoi terminé
  sort. Un tournoi lancé et jamais terminé sort tout seul **une heure après sa fin prévue**
  (`vues.DEBORDEMENT` ; décidé le 2026-12-01 : il ne reste pas jusqu'à 6 h). Lancé **sans
  date**, il n'a pas de fin : il reste jusqu'à ce qu'on le termine. Un tournoi **dont le gagnant est
  saisi** sort aussitôt, même non terminé (décidé par Simon le 2026-12-01) : la route passe ces
  identifiants (`joues`), `vues` ne lit aucune porte. Effacer le gagnant le fait revenir.
- **Pages** : découpées par la page d'après les hauteurs mesurées (`paginer`), jamais d'après
  un nombre de lignes. Ce qui a lieu est répété en tête de chaque page, sur la moitié de la
  place au plus ; le reste passe dans les pages. Aucune séance n'est absente de toutes.
- **Trois minuteries** (annonces 8 s, tombola 12 s, pages du jour 10 s), chacune son état,
  hors de `rendre()`. La page courante se repère par les identifiants de ses séances.
- **Compatibilité d'une version** : `/live/data` garde les clés d'avant pour un téléviseur
  resté sur l'ancienne page (à retirer après la 1.39.x).

**Page publique d'un tournoi** : type, format, publics et description quand ils sont
remplis, jamais les boîtes ; rien de plus sur la fiche d'un brouillon.

## 8. Le jour J

Inscrire au comptoir (§ 4.9), le gagnant (§ 9) et le scoring complet, inchangé, sont
décrits ailleurs. Ce paragraphe porte la **préparation des sorties de boîtes** (lot
creneaux-8, arbitrages 6 et 8).

### 8.1 Quel jeu : les jeux liés d'un tournoi

Un tournoi a ses **jeux liés** comme une animation : même table (`creneaux_jeux`, par
`reference_titre`, sans clé étrangère vers la base de prêt), même écran, à l'adresse
`/tournoi/<id>/jeux` (module `tournois`) ; `/programme/<id>/jeux` reste celle d'une
animation. La gestion du tournoi et la fiche y mènent. Sans jeu lié, la page propose les
titres du catalogue dont le nom contient le texte « Jeu » (sinon son mot le plus long,
quatre lettres au moins), **sans jamais lier d'office**. Un titre disparu du catalogue,
ou sans boîte au parc, est dit, jamais une erreur.

### 8.2 Quand et où c'est proposé

`app/tournoi/sorties.py` (base des tournois seule) :

- **Fenêtre** : `FENETRE_PREPARER_MIN = 120` minutes avant le début, jusqu'au début
  (fenêtre « à venir » de l'écran de salle, au-delà du plus long délai par défaut de
  l'alerte « rapportez les exemplaires »). Constante, pas un réglage.
- **Séance proposée** : publiée, ni annulée ni lancée (un tournoi annoncé ou aux
  inscriptions ouvertes, une animation publiée), avec une date, `boites` ≥ 1 et au moins
  un jeu lié, dont le module n'est pas désactivé, et pas déjà entièrement sortie.
- **Où** : un bloc en tête du **scanner**, une ligne par séance, la plus proche
  d'abord : « Azul, 14 h 30, Mezzanine : 4 boîtes à sortir — 3 disponibles », où elles
  sont rangées si le rangement le sait, et ce qui manque. Deux gestes : **Préparer** et
  **Pas besoin**. Jamais au public, jamais sur l'écran de salle.
- **Pas besoin** : cookie d'appareil `preparer_pas_besoin` (identifiants, 30 au plus,
  24 h), rien en base. Une valeur illisible est ignorée. « Les montrer à nouveau » efface
  le cookie.
- **Sur la gestion** (tournoi, page des jeux liés d'une animation) : le même décompte et
  **Préparer la sortie des boîtes**, à toute heure ; la préparation n'exige ni la
  fenêtre ni la publication, seulement une séance ni annulée ni terminée, avec des boîtes
  et un jeu lié (`sorties.refus`, vocabulaire fermé `REFUS`).

### 8.3 Sortir : un mode du scanner

Patron du mode rangement. **Préparer** pose le cookie d'appareil `preparer_seance`
(l'identifiant, 6 h) et efface celui du rangement (un seul mode à la fois ; activer le
rangement arrête la préparation). Le scanner pose alors `data-scan-cible="/scanner/sortir?code="` :
chaque QR sort la boîte pour la séance ; la **saisie de secours** fait de même sans
JavaScript. Un bandeau le dit sur toutes les autres pages, avec **Arrêter**.

- **Motif** : un tournoi sort `tournoi`, une animation `demo` (choisi au lot 8). Règle
  de `sortir_sans_pochette` : pochette 0, hors statistiques, `/sortis` et la clôture
  inchangés, retour par « Rendre » ou le retour de tournoi. Journal : `sortie_tournoi`
  ou `sortie_demo` (module `pret`), aucune action neuve.
- **Aucun lien en base** entre une sortie et sa séance : le prêt garde son modèle. Le
  **compteur** se calcule (`services.etat_preparation`) : boîtes des titres liés sorties
  sans pochette, du motif de la séance, pas rendues, depuis **6 h du jour de programme**
  de la séance (`sorties.debut_du_jour`, règle de la nuit). Limite assumée : deux séances
  du même jeu le même jour partagent le compte ; une boîte sortie la veille n'y est pas.
- **Une transaction par scan** (`services.sortir_pour_seance`) : boîte, titre, compte et
  écriture sont lus et écrits sous le même verrou. Deux bénévoles ne sortent jamais la
  même boîte, ni une de trop ; le compteur est celui de la base.
- **Refus, chacun avec sa sortie en un tap** : boîte d'un autre jeu ou compte atteint →
  **La sortir quand même** (une boîte d'un autre jeu ne compte pas) ou **Ne rien faire** ;
  déjà sortie → sa fiche de prêt ; retirée, inconnue → le message du scanner. Serveur
  occupé → rien n'est sorti, rescanner.
- **Fin automatique** au compte : le cookie s'efface, « préparation terminée ».
  **Arrêter** à tout moment ; reprendre repart du compte lu en base. Une séance annulée,
  supprimée ou dont le module est désactivé arrête la préparation au prochain écran,
  qui le dit.

### 8.4 Le pont entre les deux bases

`app/routes/preparer.py` (sans route) lit la séance par `tournoi.sorties` et les boîtes par
`services.etat_preparation` / `sortir_pour_seance`, et transmet références, motif, borne
et nombre de l'une à l'autre. Aucun service ne traverse.

## 9. Données personnelles

| Champ | Qui l'écrit | Qui le lit | Effacement |
| --- | --- | --- | --- |
| `responsables` | bureau (trame), bénévoles (fiche) | bénévoles (fiche, gestion du tournoi, gestion du programme), bureau (trame) ; **jamais public, jamais journalisé, jamais sur l'écran de salle, la grille ni dans les `.ics`** | un bénévole (vider le champ), un import (cellule vide), purge par l'administrateur, suppression de la séance, réinitialisation de la formation ; jamais recopié par la duplication |
| `consigne_interne` | idem | idem | idem |
| `gagnant` (texte libre) | bénévoles | **public** : page du tournoi, palmarès de l'édition ; écran de salle le jour de la saisie | un bénévole (corriger, effacer), purge par l'administrateur, suppression du créneau ; **aucun code de désinscription** |
| `id_inscription_gagnante` (lien) | bénévoles | idem, par le pseudo de l'inscription | idem, **et** désinscription ou retrait de l'inscrit |
| inscriptions | public ou bénévole | existant | désinscription, suppression du créneau |

`responsables`, `consigne_interne` et `gagnant` sont des **portes** (un texte
libre où quelqu'un finira par taper un nom). `gagnant` est ouverte depuis le lot
creneaux-6b, les deux autres depuis le lot creneaux-7.

**Responsables et consigne interne** (`app/tournoi/interne.py`, lot creneaux-7,
arbitrage 9). Des prénoms de bénévoles et une consigne d'organisation.

- **Seul domicile** : `interne.py` (noms, libellés, consignes sous le champ, bornes,
  nettoyage, lecture, purge). La fiche et l'import écrivent par `fiche.ecrire`, la
  trame exporte par `trame.COLONNES` ; aucun autre module ne nomme ces colonnes (un
  test l'interdit). `vues.py` ne les lit pas.
- **Saisie** : espaces réduits (retours à la ligne compris), caractères de contrôle et
  d'inversion du sens de lecture retirés ; vide = effacé. Bornes : 200 caractères pour
  les responsables (quelques prénoms, pas une liste de bénévoles), 500 pour la consigne
  (deux phrases). Au-delà, **refus** avec la borne, saisie gardée, jamais le texte dans
  le message ; pas de `maxlength`, qui couperait un collage sans un mot.
- **Consignes sous le champ** : « Prénoms seulement, pour l'organisation. Lu par les
  bénévoles, jamais affiché au public. » ; « Lue par les bénévoles, jamais par le
  public : pas de nom complet, pas de numéro de téléphone. » Ni autocomplétion, ni liste
  de bénévoles, aucun lien avec le planning.
- **Lire** : la fiche, la gestion d'un tournoi, la gestion du programme (bénévoles), la
  trame (bureau). Ces pages, lues en `GET` avec un texte, portent `Cache-Control:
  no-store`. **Pas** sur `/grille`, même pour un bénévole (elle se projette et
  s'imprime), ni sur `/live`, les pages publiques, les `.ics`, le palmarès, l'accueil,
  les statistiques, le journal, une adresse ou un message de refus.
- **Purger** (`/admin/organisation-interne`, « Responsables et consignes », page sœur de
  « Gagnants des tournois ») : même grain
  (éditions passées, en cours, toutes), au mot de passe, module désactivé compris ;
  confirmation sans JavaScript avec le **nombre** de séances. N'efface que ces deux
  colonnes. La clôture le rappelle. Journal : `internes_purges`, un nombre et le grain.
- **Ce que la purge n'atteint pas** : une trame déjà téléchargée, une sauvegarde
  téléchargée, les archives du serveur faites avant (jusqu'à leur rotation).

**Le gagnant** (`app/tournoi/gagnant.py`, lot creneaux-6b). Un seul, sans les membres.

- **Deux colonnes exclusives.** Un inscrit gagnant est un **lien**
  (`ON DELETE SET NULL`), jamais une copie de son nom : se désinscrire l'efface sans
  comparer des noms, que deux inscrits peuvent partager. La liste papier s'écrit en
  **texte**. La colonne du lien s'ajoute par `ALTER TABLE` sur toute base, neuve comprise :
  dans `SCHEMA_CRENEAUX`, le renommage de l'ancienne `inscriptions` par la migration
  aurait détourné sa clé étrangère.
- **Saisir** : annoncé, ouvert, en cours, terminé. Refus en brouillon et annulé, relu sous
  le verrou, avec la sortie en un tap (« Rétablir / Annoncer et enregistrer »). Une case,
  cochée, termine aussi le tournoi : ses inscrits n'en deviennent pas publics. **Effacer**
  reste possible dans tout état. Tout vide efface, seulement si la page montrait un gagnant.
- **Scoring** : le premier est proposé une fois le tournoi joué, jamais enregistré ; rien
  en cas d'ex aequo. Une divergence ultérieure se signale, sans rien changer.
- **Montrer** : page du tournoi, `/palmares` et écran de salle (ci-dessous), tant que le
  tournoi est public ; nulle part ailleurs. Ces pages portent `X-Robots-Tag: noindex` et `Cache-Control: no-store`.
  Édition en cours au sens de `trame.en_cours` ; sans date d'événement, la borne est
  aujourd'hui, pour que les éditions passées ne redeviennent pas publiques.
- **Écran de salle** (`gagnant.du_jour`, lot creneaux-6d) : les gagnants **saisis** pendant le
  jour de programme, de l'édition en cours ; une bande de 15 minutes (`DUREE_BANDE_S`). Le
  nom y est aussi ouvert que le palmarès, **jamais davantage** : module `tournois` en
  « bénévoles » ou « désactivé », aucun nom, ni au panneau, ni à la bande, ni dans
  `/live/data`. C'est plus strict que la règle de projection des autres panneaux, à dessein.
  20 noms envoyés au plus, le reste est compté. `/live` et `/live/data` en `no-store`.
- **`date_gagnant`** : posée à la saisie, effacée avec le nom, NULL pour un gagnant d'avant
  (jamais annoncé). **Corriger ne relance pas la bande** (`gagnant._meme_gagnant`) : même
  inscrit, ou texte remplacé par un texte, ou même nom d'un texte à un inscrit. Un autre
  inscrit la relance. Entre deux textes, rien ne distingue une faute corrigée d'une autre
  personne : effacer, puis saisir, relance.
- **Purger** (`/admin/palmares`, « Gagnants des tournois ») : éditions passées, en cours, ou toutes ; ni inscriptions,
  ni scores. La clôture le rappelle.
- **Décocher « C'est un tournoi »** avec un gagnant est refusé. `fiche.enregistrer` vérifie
  et écrit sous un seul verrou.
- **Jamais** un nom dans le journal, une adresse ou le texte d'un refus.

**Effacer sur les octets : deux pièges mesurés.** `secure_delete` au seul moment d'effacer
ne suffit pas : modifier une ligne ou déplacer une page laisse des copies du nom dans
l'espace libre, que l'effacement suivant n'atteint plus. Il est donc posé sur **toute**
connexion (`models.PRAGMAS`). Et le journal d'écriture garde le nom tant qu'une autre
connexion tient la base ouverte : chaque effacement le tronque
(`creneaux.vider_le_journal_d_ecriture`), une demi-seconde d'attente au plus.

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
