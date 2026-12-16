# LudoteX — spécification

**Objet :** ce que fait LudoteX et pourquoi il est fait ainsi — règles métier,
invariants, périmètre. Le *comment* (architecture, conventions, recettes) est
dans `docs/guide-developpeur.md` ; le mode d'emploi, dans le wiki ; l'histoire
livrée, dans `CHANGELOG.md`.

**Ce qui fait foi.** Ce document fait foi sur les **intentions et les règles
métier**. Le code fait foi sur le comportement effectif. Une divergence entre
les deux est un **écart à signaler**, jamais une préséance à appliquer en
silence.

> **Numérotation figée.** Le code et d'autres documents citent ce fichier par
> numéro de section (« §3.2 », « §6 »…). Les numéros 1 à 12 sont donc
> conservés d'une version à l'autre ; une section neuve prend un numéro
> libre (sous-section ou fin de document) plutôt que d'en décaler une autre.
> `tests/test_renvois_specification.py` vérifie que chaque renvoi tombe sur
> une section qui existe et qui porte le sujet annoncé.

---

## 1. Contexte et objectif

LudoteX est né dans une association qui prête un parc d'environ 700 jeux de
société pendant son événement annuel, dans une salle des fêtes. Le prêt s'y
faisait contre dépôt d'une pièce d'identité (PI), consignée sur une feuille
papier unique au comptoir : un système fiable mais centralisé, un seul point
d'écriture et de recherche, donc un goulet d'étranglement aux heures de pointe.

**Objectif :** permettre à plusieurs bénévoles, chacun muni d'un smartphone,
d'enregistrer prêts et retours en parallèle, en scannant un QR code collé sur
chaque boîte, sur une base partagée.

Le logiciel est **réutilisable par toute association** qui prête des jeux
selon le même principe : le nom, le logo, la couleur et les textes de
présentation sont des réglages de l'instance (§10), pas des constantes du code.

Les utilisateurs sont des **bénévoles non techniciens sur smartphone**, en
conditions dégradées (wifi de salle lent, petit écran, geste répété des
centaines de fois dans la journée), et un **bureau** sans compétence
informatique. Le public, lui, consulte sans compte.

Autour du prêt, LudoteX outille aussi le reste de l'événement — catalogue
public, statistiques, tournois, programme, planning des bénévoles, écran de
salle, rangement, carnet de maintenance (§5.4).

---

## 2. Principes de conception

Ces principes guident toutes les décisions du document.

1. **Aucune donnée personnelle dans le modèle de données du prêt.**
   L'emprunteur n'est jamais identifié nominativement. Le seul lien prêt ↔
   personne est un **numéro de pochette** physique où est glissée la PI. Les
   champs de texte libre qui pourraient malgré tout recevoir un nom sont
   recensés dans `wiki/Rgpd.md` (voir §9).
2. **Ne jamais bloquer le bénévole.** Toute incohérence est signalée par un
   message clair, accompagné d'une action de rattrapage en un tap, jamais
   d'une erreur brute. Cette règle prime sur les autres.
3. **Simplicité maximale de l'interface de prêt.** Le bénévole confirme une
   action présélectionnée ; on ne lui demande un choix explicite que dans les
   cas réellement ambigus.
4. **Séparer la lecture de l'écriture.** La consultation est publique ; les
   actions de prêt et de retour sont réservées aux bénévoles (§8).
5. **Souplesse du catalogue.** Le CSV peut évoluer librement, à l'exception
   de deux clés non négociables (§3.1).
6. **Pas de sur-ingénierie.** SQLite plutôt qu'un serveur de base, pages
   rendues côté serveur plutôt qu'une application JavaScript, aucun compte
   individuel (§10). Un module neuf ne se fait que s'il ne compromet aucun des
   principes ci-dessus.

---

## 3. Modèle de données

### 3.1 Les deux clés non négociables

Quelles que soient les évolutions du CSV, deux champs existent et restent
stables :

- **`id_exemplaire`** — identifiant unique et stable d'une **boîte
  physique**. C'est ce que le QR code encode. Il ne change jamais une fois le
  QR imprimé et collé, même si l'on modifie l'éditeur, la catégorie, etc. Il
  est stocké en **texte**, jamais réinterprété comme un entier, pour préserver
  un éventuel zéro de tête (`00472`). Une boîte ajoutée depuis
  l'administration reçoit un identifiant généré (`A0001`…). Les **codes
  éphémères** (`X01` à `X99`) sont réservés aux jeux de passage (§4) : une
  boîte n'en porte un qu'une fois nommée au comptoir, et ni l'import ni
  l'administration n'en fabriquent. **Seule exception** à « ne change
  jamais » : en fin d'événement, le bureau **libère** ces codes — la boîte
  nommée prend un code d'une autre forme (`X01-2026`), garde ses prêts et
  quitte le parc, et le QR imprimé redevient vierge. Un QR éphémère n'a
  jamais désigné un objet durable.
- **`reference_titre`** — clé de regroupement commune à tous les exemplaires
  d'un **même jeu** : trois boîtes de Catan partagent la référence `CATAN`.
  Elle est dérivée du nom du jeu, par la même règle à l'import et dans
  l'administration. Elle sert à agréger les statistiques par titre (§7).
  Elle est **fixée à la création** : corriger le nom d'un jeu depuis sa fiche
  d'administration ne la change pas, et l'import retrouve ce jeu sous son
  nouveau nom plutôt que d'en créer un second. Donner à un jeu le nom d'un
  autre ne réunit donc pas leurs boîtes : la fiche d'administration le
  signale (« un autre jeu porte déjà ce nom », au slug près) et offre de
  **rattacher les boîtes d'un jeu à un autre jeu**. La boîte change de jeu,
  son `id_exemplaire` jamais ; ses prêts, signalements et emplacements la
  suivent. Le jeu vidé est **supprimé**, après avoir complété les cases vides
  du jeu qui reçoit les boîtes, lequel garde toujours ses propres valeurs.

À l'import, seuls le code d'exemplaire et le nom du jeu sont exigés ; les
autres colonnes reconnues sont facultatives, et leurs intitulés tolérés sont
listés dans `scripts/import_csv.py`. Les colonnes d'état d'un CSV (« prêt en
cours »…) sont ignorées : l'état se déduit des prêts (§3.3).

La colonne « Type jeu » porte une ou plusieurs **catégories**, séparées par
une virgule (« Cartes, Ambiance »). L'import les rapproche de celles déjà
connues sans tenir compte de la casse ni des accents (« bluff » rejoint
« Bluff », qui garde sa graphie), crée d'office une catégorie inconnue et la
nomme dans le compte rendu. Aucune case, si mauvaise soit-elle, ne fait
refuser la ligne. Une catégorie que plus aucun jeu ne porte disparaît.

### 3.2 Tables

**`titres`** — le catalogue, niveau « référence ».

| Champ | Description |
|---|---|
| `reference_titre` | clé primaire (ex. `CATAN`) |
| `nom` | nom affiché du jeu |
| `categorie` | les catégories du jeu, en une chaîne (« Cartes, Ambiance ») : **copie dérivée** de la liste ci-dessous, écrite seulement avec elle |
| *(champs facultatifs)* | joueurs, durée, âge, éditeur, auteur, descriptif… — tous nullables |
| `bgg_id` | numéro de la fiche du jeu sur BoardGameGeek, s'il est connu ; sert un lien de vérification, et désigne la copie des données BGG (`fiches_bgg`, ci-dessous) |
| `modifie_le` | date de la dernière correction faite à l'écran ; l'import s'en sert pour signaler qu'un fichier plus ancien la défait |
| `bgg_absent` | marque « ce jeu n'est pas sur BGG » (0 ou 1) : le jeu sort de la liste des jeux à relier. Réversible ; jamais posée sur un jeu relié (contrainte en base). Portée par la colonne « Fiche BoardGameGeek » de l'export, valeur réservée « pas sur BGG » |

**`exemplaires`** — les boîtes physiques, niveau « unité prêtable ».

| Champ | Description |
|---|---|
| `id_exemplaire` | clé primaire, encodée dans le QR |
| `reference_titre` | clé étrangère → `titres` |
| *(emplacements)* | où ranger la boîte, deux contextes (`docs/conception-rangement.md`) |
| `retiree_le` | date du **retrait** de la boîte du parc ; vide tant qu'elle y est (§3.3) |
| `motif_retrait` | pourquoi : perdue, abîmée, donnée ou vendue, autre — une **liste fermée**, jamais un texte libre ; facultatif |

**`prets`** — l'historique complet de tous les prêts (jamais purgé).

| Champ | Description |
|---|---|
| `id_pret` | clé primaire |
| `id_exemplaire` | clé étrangère → `exemplaires` |
| `numero_pochette` | numéro attribué pour ce prêt ; **effacé une fois le prêt clos** (voir ci-dessous) |
| `date_sortie` | horodatage de sortie |
| `date_retour` | horodatage de retour ; **vide tant que le jeu est sorti** |
| `motif` | `pret` (au public), `tournoi` ou `demo` (sorties sans pochette : pour un tournoi, pour une démo), `erreur` (rendu en moins d'une minute), `oubli` (retour jamais scanné, clos plus tard) — voir §7 |

> **Durée de vie du numéro de pochette — décision du 2026-07-18.**
> Le numéro de pochette est une donnée **sensible** : il désigne le casier où
> se trouve une pièce d'identité. Il n'est donc jamais montré à un visiteur
> (seuls bénévoles et administrateurs le voient), et il n'a d'utilité que
> **pendant** le prêt. Une fois `date_retour` posée, le numéro ne renseigne
> plus sur rien d'utile mais resterait exposé dans les exports et les
> sauvegardes : il est **effacé à la clôture du prêt** (retour, re-prêt,
> transfert, clôture de fin d'événement).
>
> La règle « historique jamais purgé » tient toujours : la **ligne** de prêt
> reste, avec ses dates et son motif — seul le numéro est effacé. Aucune
> statistique ne lit ce champ. Les prêts **en cours** gardent leur numéro, donc
> une sauvegarde prise pendant l'événement permet la reprise après incident.
> Mise en œuvre : fiche D5 de `docs/audit-ux-2026-07-18.md`.

**`pochettes`** — l'occupation du moment (quels numéros sont utilisés).

| Champ | Description |
|---|---|
| `numero_pochette` | numéro (recyclé, voir §6) |
| `occupe` | libre / occupé |

**`categories_jeu`** et **`titres_categories`** — les catégories de jeu en
liste. La première est le vocabulaire : une ligne par catégorie, avec sa
graphie affichée et sa **clé de rapprochement** (sans casse ni accents),
unique. La seconde rattache chaque titre à ses catégories, dans l'ordre de la
case du tableur. C'est elle qui fait foi, et que lisent les filtres ;
`titres.categorie` n'en est que la copie, gardée pour l'export et pour les
écrans qui l'affichent, et un test vérifie qu'elle ne s'en écarte jamais. Le vocabulaire n'est pas une liste fixée
par le bureau : il est fait des valeurs présentes dans le tableur.

La base de prêt porte aussi les réglages (`parametres`), le registre des
appareils autorisés à écrire (`appareils`), les emplacements de rangement et
le carnet de maintenance (`signalements`, `categories_signalement`), et la
copie datée des fiches BoardGameGeek (`fiches_bgg`, clé : le numéro BGG, pas
la référence du titre — deux jeux peuvent partager une fiche), et les
**éditions de l'événement** (`editions_evenement` : un nom, un premier et un
dernier jour, inclus), datées par le bureau pour nommer une période des
statistiques (§7) ; aucun prêt n'y est rattaché. Elle porte enfin les **jeux
demandés** au comptoir (`jeux_demandes` : une ligne par demande, le nom tel
que tapé, sa clé de regroupement et sa date ; ni appareil, ni bénévole), voir
§5.4. Cette copie
n'est jamais une donnée du bureau : elle ne remplace aucune valeur, ne part
pas dans l'export du catalogue, et n'est récupérée que sur demande. Elle garde
aussi l'**adresse** de la petite image de la boîte chez BGG (`vignette`).
Trois états : jamais lue (copie d'avant, complétée par la récupération des
données manquantes), lue sans image, lue avec image. Détail des colonnes :
`app/models.py`, commenté.

L'image elle-même n'est jamais en base : le serveur en garde une **copie**,
contrôlée et réencodée, dans un dossier à côté de la base (`app/vignettes.py`),
un fichier par fiche et par adresse. C'est le fichier qui dit qu'une copie
existe ; les copies sont un cache, hors de la sauvegarde, que la récupération
des données manquantes reconstruit. Une copie qu'aucun jeu ne porte plus est
supprimée.

### 3.3 Règles dérivées

- Un exemplaire est **disponible** s'il n'a aucun prêt avec `date_retour`
  vide ; il est **sorti** sinon. Cet état est **déduit, jamais stocké**.
- Le numéro de pochette n'est qu'une occupation du moment : libéré au retour,
  réutilisable, et effacé de la ligne de prêt à la clôture (§3.2).
- L'historique des prêts n'est jamais supprimé : il alimente les
  statistiques.
- **Cycle de vie d'une boîte : au parc, puis éventuellement retirée.** Une
  boîte perdue, abîmée, donnée ou vendue est **retirée**, jamais supprimée :
  ses prêts la référencent. Retirée, elle quitte le catalogue, la
  disponibilité, les étiquettes et le rangement ; elle ne peut plus être
  prêtée ni sortie pour un tournoi ou une démo (le refus est dans le service, pas
  seulement à l'écran), et son QR affiche « Boîte retirée », jamais une
  erreur. Une boîte sortie ne se retire pas : on la rend d'abord. Le retrait
  se fait en administration, avec une confirmation, et s'annule
  (« Remettre en service »). Le code reste pris : c'est la clé de ses
  prêts. Un jeu dont toutes les boîtes sont retirées disparaît du catalogue
  public ; sa fiche reste en administration. L'import du tableur ne remet
  jamais une boîte en service et n'en retire jamais : il signale les boîtes
  retirées qu'il porte encore. L'export du catalogue ne contient que les
  boîtes au parc. Une seule date est gardée : une boîte retirée puis remise
  en service compte comme si elle n'était jamais partie.

### 3.4 Trois bases indépendantes — invariant

LudoteX tient **trois bases SQLite séparées**, chacune avec son schéma, ses
migrations et son initialisation :

| Base | Contenu | Données personnelles |
|---|---|---|
| Prêt | catalogue, exemplaires, prêts, pochettes, réglages, rangement, carnet de maintenance | aucune dans le modèle (§9.1) |
| Tournois | tournois, inscriptions, rencontres, programme du week-end | pseudo des inscrits, gagnant d'un tournoi |
| Planning | événements, postes, créneaux, bénévoles, disponibilités, affectations | assumées (§9.2) |

**L'invariant : un service ne lit jamais une autre base que la sienne.**
Quand un module a besoin d'un réglage qui vit ailleurs (le nom de l'événement
dans un en-tête de calendrier, par exemple), c'est la route qui le lit et le
transmet. Ce cloisonnement est ce qui garantit l'absence de donnée personnelle
dans la base de prêt, et ce qui permet de purger le planning sans toucher au
reste. C'est aussi l'invariant le plus facile à rompre par commodité.

Le **journal d'activité** n'est pas une base : c'est un fichier à rotation, à
vocabulaire fermé (`docs/conception-journal.md`, et son §8 pour ce qui n'y
entre jamais).

---

## 4. QR codes

- **Un QR unique par exemplaire physique** (pas par titre). Deux boîtes du
  même jeu ont deux QR distincts.
- Le QR encode une **URL** de la forme `https://pret.example.fr/jeu/00472`.
  L'adresse du site est donc figée par les étiquettes imprimées : elle relève
  de l'infrastructure (§10), pas d'un réglage d'interface.
- **Un seul format, deux modes de lecture :**
  - le **scanner embarqué** dans l'application — mode principal au comptoir :
    le bénévole enchaîne les scans sans quitter la page ;
  - l'**appareil photo natif** du téléphone — filet de sécurité : le QR mène
    à la fiche publique, qui offre au bénévole un accès direct à l'écran de
    prêt.
- **Saisie de secours** : si l'étiquette est illisible ou la caméra
  capricieuse, le code de la boîte se tape sous le scanner. La saisie tolère
  la casse et les zéros de tête, et propose les codes proches plutôt que de
  répondre « introuvable ». L'étiquette imprimée peut afficher ce code en
  clair.
- **Code de classement** : à côté du code de la boîte, l'étiquette résume le
  jeu — âge minimum, nombre de joueurs, durée — sous une forme **dense**
  (`8-2-4-30`) ou **lisible** (`8+ · 2-4j · 30min`, par défaut), au choix du
  bureau. Trois lettres pourront le précéder (public, façon de jouer,
  matériel), tirées de listes **fermées et figées dans le code** : une lettre
  imprimée ne change pas de sens. Elles ne s'impriment que si les trois sont
  valides ; aucune ne l'est tant que les listes 2 et 3 sont vides. Ce code
  n'est **pas un identifiant** : il ne sert ni à chercher, ni à saisir.
- **QR éphémères** : pour un jeu arrivé sans étiquette (apporté pendant
  l'événement, trop récent), le bureau imprime d'avance une feuille de QR
  **vierges**, numérotés `X01` à `X99`, avec une ligne pour écrire le nom au
  crayon. Au premier scan, un bénévole **nomme le jeu** (un nom du catalogue
  rattache la boîte à ce jeu sans le modifier, un autre nom crée un jeu, nom
  seul) ; la boîte se prête ensuite comme les autres. Ces boîtes comptent
  dans les statistiques, mais pas dans l'export du catalogue ni dans les
  étiquettes en lot : le tableur du bureau reste le parc permanent, et
  l'import met de côté toute ligne au code éphémère. En fin d'événement,
  après la clôture, le bureau **libère** les QR éphémères depuis
  l'administration : chaque boîte prend un code d'une autre forme
  (`X01-2026`), garde ses prêts (les statistiques de l'édition ne bougent
  pas) et est retirée du parc (motif « Jeu de passage, reparti ») ; la
  feuille resservira. Une boîte encore sortie n'est pas libérée, sans
  empêcher les autres (`docs/conception-jeux-ephemeres.md`).
- Le QR ne comporte **aucun secret** : il donne le même accès que le catalogue
  public (lecture seule).

---

## 5. Écrans et interface

**Écriture des heures.** Partout où l'application montre une heure, le « h »
s'écrit sans espace autour : « 20h », « 20h30 », « 8h05 » — jamais de zéro
devant l'heure, toujours deux chiffres de minutes, rien après le « h » pour
une heure pile. Un intervalle prend un tiret demi-cadratin entouré
d'espaces (« 20h – 23h30 ») ; une durée suit la même écriture (« 2h05 »,
« 12h », « 3 j 4h »), les minutes seules restent « 45 min », et « minuit »
reste écrit en toutes lettres là où il l'est déjà. « 18:32 » n'est pas non
plus une écriture d'affichage : écrans, messages, PDF et libellés lisent
« 18h32 », « 18h32 – 19h32 », « 15/12/2026 19h17 », jusqu'à l'horloge de
l'écran de salle. La règle a un seul domicile, `services.format_heure` (et
`services.format_duree` pour les durées, `format_plage` pour les
intervalles). Restent en « HH:MM » les formats destinés aux machines, parce
qu'un programme les relit ou qu'un tableur trie et calcule dessus :
`.ics`, ISO et stockage, valeurs des champs, cellules horaires des exports
`.xlsx` et CSV, trame des séances, journal d'activité. Ce que les gens ont
tapé ne change pas, et les saisies qui acceptaient « 20 h 30 » ou « 20:30 »
l'acceptent toujours.

### 5.1 Écran de prêt / retour (bénévole)

Déclenché par un scan. Le système connaît l'état de l'exemplaire et
**présélectionne l'action la plus probable** :

**Cas — exemplaire DISPONIBLE** (pas d'ambiguïté)
→ Action principale : **Prêter**. Le système attribue le plus petit numéro de
pochette libre et l'affiche en grand. Un seul tap. Trois actions secondaires
suivent :
- **Échanger contre un jeu rendu** — le visiteur a tendu d'abord le jeu qu'il
  veut, et rapporte aussi une boîte : on scanne celle-ci, et c'est le
  **transfert** du cas SORTI, pris par l'autre bout (même confirmation, même
  écriture ; `docs/conception-transfert-pochette.md` §5).
- **Sortir pour un tournoi**, puis **Sortir pour une démo** (une boîte
  qu'un bénévole montre à une table) : sans pièce d'identité ni pochette,
  hors statistiques. Ce sont les deux **sorties sans pochette** ; une boîte
  ainsi sortie n'offre que **Rendre** (« retour de tournoi », « retour de
  démo »), jamais le transfert ni le re-prêt.

**Cas — exemplaire SORTI** (ambiguïté possible, choix explicite requis)
- **Rendre** *(action principale)* — clôt le prêt en cours et libère la
  pochette, dont le numéro est rappelé sur le bouton. Un retour en moins d'une
  minute est requalifié en **erreur de prêt** (mauvaise boîte scannée,
  visiteur qui se ravise) et sort des statistiques.
- **Transférer** (rendre et prêter un nouveau jeu) — le visiteur rapporte une boîte et repart avec une autre :
  la pièce d'identité reste dans sa pochette, c'est le jeu rattaché au numéro
  qui change (`docs/conception-transfert-pochette.md`).
- **Le re-prêter** *(cas d'oubli de scan)* — l'ancien prêt est clos
  (motif `oubli`, §7), puis un nouveau prêt s'ouvre, avec le plus petit numéro
  libre (§6) — souvent celui qu'on vient de libérer. Comme après un prêt, le
  numéro proposé peut être remplacé par celui de la pochette qu'on a en main.

Quand un geste rencontre un **retour jamais scanné** — la pochette libérée
peut encore contenir une pièce d'identité —, l'écran demande de vérifier que
la pochette est vide et offre, si elle ne l'est pas, de **prévenir le
bureau** : un signalement rédigé par l'application, sans champ à remplir (`docs/conception-transfert-pochette.md`
§6 bis et §6 ter).

**Cas — QR éphémère VIERGE** (code `X01`… sans boîte en base) → le bénévole
voit « Ce QR éphémère n'est rattaché à aucun jeu » et **Nommer ce jeu**,
puis l'écran de prêt de la boîte. Tant que la boîte n'a jamais été sortie,
**Corriger le nom** reste offert ; ensuite, au seul administrateur connecté. Un visiteur qui ouvre ce QR lit « Ce jeu n'est pas
encore enregistré. Demandez à un bénévole. ». Tout autre code inconnu garde
la page « Exemplaire inconnu ».

C'est le seul écran où un choix explicite est demandé, parce que la réalité
physique peut diverger de la base. Un conflit entre deux bénévoles sur la même
boîte donne un message, jamais une erreur (§2).

**Jeux sortis** (`/sortis`, bénévole) — la liste des boîtes dehors à
l'instant, pour retrouver un jeu et sa pochette au comptoir : prêts au public,
sorties tournoi et sorties démo en trois blocs, les plus anciennes sorties
en tête, une recherche par nom ou par code. Un prêt au public dehors depuis
3 heures ou plus porte la mention « Longue sortie » ; une sortie sans
pochette jamais, un tournoi ou une démo longs étant normaux. La page relève du prêt et non des statistiques :
elle reste ouverte aux bénévoles quel que soit le réglage de ce module.

### 5.2 Catalogue public (consultation)

- Accès en **lecture seule**, sans donnée personnelle, sans bouton d'action.
- Recherche, filtres (catégories, nombre de joueurs, âge…) et fiche par
  exemplaire. Les catégories se cochent, plusieurs à la fois : un jeu doit
  les porter **toutes** (ET). L'adresse porte leur clé de rapprochement, pas
  leur graphie, et une adresse d'avant, qui portait la case entière
  (« Cartes, Ambiance »), filtre de la même façon. La fiche renvoie vers
  chacune de ses catégories.
- Disponibilité affichée au niveau du titre (combien d'exemplaires
  disponibles).
- Image de la boîte sur la fiche, **si l'administrateur l'a choisi**
  (réglage d'instance, décoché par défaut) : la copie servie par le site, jamais une
  adresse de BoardGameGeek, avec la mention « Image : BoardGameGeek » en
  dessous. Placée après le bouton de prêt des bénévoles, qu'elle ne fait
  jamais descendre. Pas d'image sur les cartes du catalogue.
- Consultable **à l'année**, y compris en amont de l'événement.

### 5.3 Page de statistiques

Voir §7.

### 5.4 Modules autour du prêt

Chacun a sa note de conception quand elle existe ; on ne la recopie pas ici.

- **Tournois** — quatre modes de scoring (high score, ronde suisse, round
  robin, élimination directe), tournois par équipes, inscription publique par
  pseudo avec un code de désinscription (**l'e-mail n'est jamais demandé ni
  stocké**), inscription réservable aux bénévoles, export calendrier,
  gagnant enregistré par un bénévole et palmarès public de l'édition.
  `docs/conception-tournois.md`.
- **Programme du week-end** — animations et temps forts hors tournoi, grille
  publique, reprise sur l'écran de salle et l'accueil.
  `docs/conception-programme.md`.
- **Planning bénévoles** — questionnaire de disponibilités et de préférences,
  préremplissage automatique, ajustement à la main par le bureau, publication
  aux bénévoles. Base séparée (§3.4), données personnelles assumées (§9.2).
  `docs/conception-planning.md`.
- **Écran de salle** — tableau de bord projeté (programme du jour, tombola, gagnants du
  jour, chiffres du prêt, derniers mouvements), annonces limitées dans le temps — posées
  par le bureau et, s'il l'a permis, par les bénévoles ; plusieurs à la fois,
  elles défilent dans un même bandeau, et chacun peut effacer celles des
  autres —, alerte « rapportez
  les exemplaires » avant chaque tournoi. Aucun numéro de pochette n'y
  apparaît. `docs/conception-alerte-tournoi.md`.
- **Rangement** — où ranger chaque boîte, selon deux contextes
  interchangeables (l'événement, le local de l'association), affectation par
  scan ou en lot. Pendant un rendez-vous hors événement en cours, le mode
  rangement au scanner range au local, quelle que soit la bascule.
  `docs/conception-rangement.md`.
- **Carnet de maintenance** — signalements d'état des boîtes (pièce
  manquante, livret abîmé), rappelés au prêt suivant, consultables par les
  bénévoles et traités par le bureau ; jamais public.
  `docs/conception-signalements.md`.
- **Tombola** — désactivée par défaut. Les bénévoles saisissent les numéros
  tirés (à la main, ou tirés par l'application en secours, sans retour
  possible), remettent les lots par le numéro présenté et peuvent annuler une
  remise dans la minute ; la clôture de fin d'événement termine la tombola.
  Des numéros et des heures, ni nom ni texte libre. Les numéros à retirer
  s'affichent sur l'écran de salle, sur la page publique `/tombola` et sur
  l'accueil ; une faute de frappe se corrige dans le tirage d'origine ; les
  statistiques donnent le délai médian de remise. `docs/conception-tombola.md`.
- **Jeux demandés** — un visiteur demande un jeu absent, ou dont toutes les
  boîtes sont dehors : le bénévole le note (depuis une recherche sans
  résultat du catalogue, en un tap), les demandes déjà notées sont
  suggérées pour qu'une même demande se compte ; un jeu du catalogue est noté
  quand même. Le bureau relit la liste groupée, fusionne les graphies et
  exporte pour ses achats ; l'administrateur purge. Bénévoles et bureau seulement, jamais
  public ; le nom n'entre jamais au journal. `docs/conception-jeux-demandes.md`.
- **Rendez-vous hors événement** — désactivé par défaut. Le bureau tient ses
  lieux (chacun relié à l'emplacement de rangement de ses jeux sur place) et
  ses rendez-vous réguliers (chaque semaine, ou le n-ième jour du mois) ; les
  rendez-vous sont créés tout seuls trois mois à l'avance, puis retouchés un
  à un : déplacer, annuler (le rendez-vous reste affiché, barré, avec son
  motif), rétablir, ou en ajouter un ponctuel. Un rendez-vous déplacé ne
  revient jamais à sa date d'origine. Page publique `/rendez-vous`, « Ajouter
  à mon agenda » et abonnement `.ics`. La **fréquentation** se compte par
  rendez-vous : présents et « dont première venue », au compteur pendant le
  rendez-vous (en tête de l'écran du bureau) ou en total saisi après coup,
  toujours corrigeable ; un rendez-vous pas encore compté n'est jamais pris
  pour 0. Bilan du bureau par période, par mois, par lieu réel, par
  rendez-vous régulier et par type, exports Excel et PDF, séparé des
  statistiques de l'événement. Les **jeux** d'un rendez-vous sont ceux de ses
  emplacements (celui du lieu, plus une valise qu'on ajoute) ; le bureau
  note ceux qui ont servi en scannant la boîte (« Joué ce soir », à la place
  des actions de prêt, pour le bureau connecté pendant le rendez-vous) ou par
  une liste à cocher en fin de rendez-vous. Le bilan dit les jeux les plus
  joués et, par emplacement, ceux qui ne l'ont jamais été ; la fiche d'un jeu
  met côte à côte ses prêts à l'événement et ses rendez-vous. Une **valise**
  (tout emplacement de rangement) part pour un ou plusieurs rendez-vous, à
  ses propres dates : son contenu est figé au départ, une liste imprimable
  l'accompagne, et au retour un écran de contrôle avec son propre scanner
  dit ce qui manque ; chaque manquant est retrouvé ou signalé au carnet de
  maintenance (texte écrit par l'application). Une boîte partie en valise
  n'est pas « sortie » au comptoir. Pour annoncer ses rendez-vous, le
  bureau dispose d'un **kit de publication** : un visuel PNG aux couleurs et
  au logo de l'instance (un rendez-vous, ou le programme du mois), le texte
  de l'annonce à copier, son texte alternatif, « Partager l'image » par le
  partage du téléphone, et pour la lettre d'information le programme et les
  liens de la page et de l'agenda. LudoteX ne publie rien lui-même (§ 11).
  Aucun prêt,
  aucune donnée personnelle — des totaux et des boîtes, jamais une
  personne ; tout ce qui écrit, et la fréquentation, est réservé à
  l'administration. `docs/conception-rendez-vous.md`.
- **Journal d'activité** — qui a fait quoi, à quel appareil près, jamais à
  quelle personne. `docs/conception-journal.md`.
- **Administration** — mot de passe distinct du jeton bénévole : catalogue
  (création et correction de la fiche d'un jeu, lien vers sa fiche
  BoardGameGeek et copie de ses données, affichées à côté des nôtres avec
  l'image de la boîte copiée sur le serveur, et reprenables avant d'enregistrer ; recherche des jeux restants sur BGG,
  candidats comparés aux nôtres, cases vides pré-remplies après liaison,
  enchaînement d'un jeu au suivant à l'enregistrement et marque
  « pas sur BGG » ; import et export) et étiquettes, jeton et appareils, sauvegarde et restauration des trois bases,
  supervision, identité, visibilité des modules, gestion de l'événement
  (nom, premier jour, inscriptions aux tournois, et **éditions** : ajout,
  correction, suppression sans perte de prêt), clôture de fin d'événement.
- **Mode formation** — une seconde instance du même code, sur ses propres
  bases, pour s'entraîner sur de vraies boîtes sans rien inscrire pour de bon.
  `docs/mode-formation.md`.

Chaque module optionnel a quatre états de visibilité : *tous*, *bénévoles*,
*discret* (adresse ouverte, lien masqué), *désactivé*. Le carnet de
maintenance ne peut pas être rendu public. La visibilité règle l'affichage ;
la protection d'un écran d'écriture, elle, ne dépend jamais de ce réglage (§8).

---

## 6. Gestion des numéros de pochette

Le numéro identifie une **pochette numérotée** (ou un ticket agrafé à la PI),
pas un emplacement de meuble en nombre fixe. Le principe est donc **sans
plafond** : on ne refuse jamais un prêt.

- Numérotation **à partir de 1** ; à chaque nouveau prêt, attribution du
  **plus petit numéro libre**.
- La PI est glissée dans la pochette portant ce numéro ; les pochettes sont
  rangées dans l'ordre pour une récupération rapide au retour.
- Un numéro libéré au retour est immédiatement **recyclé**.
- **Aucune limite logicielle** : en cas d'affluence record, le système
  continue d'attribuer des numéros croissants. Le stock physique de pochettes
  est l'affaire de l'association.
- Le numéro doit rester **physiquement attaché à la PI**. Une PI rangée « en
  vrac » casserait le lien numéro → casier et réintroduirait la recherche
  manuelle au retour — précisément le goulet à supprimer.
- Le numéro identifie *la PI déposée*, pas la personne : **un seul jeu par PI
  et par numéro**.
- **Deux exceptions, assumées.** Le **transfert** (§5.1) réutilise le numéro
  du prêt qu'il clôt, même si un plus petit est libre — la pochette n'a jamais
  été vidée (`docs/conception-transfert-pochette.md` §3). Et juste après un
  prêt ou un re-prêt, le bénévole peut **remplacer le numéro proposé** par celui de la
  pochette qu'il a réellement en main (« Utiliser une autre pochette ») :
  refusé, sans rien écrire, si un autre prêt ouvert tient déjà ce numéro ;
  l'ancien numéro redevient libre mais est **écarté** : il n'est plus proposé
  jusqu'à la clôture de fin d'événement (la pochette manque ou est abîmée,
  le plus souvent). Trois chemins le remettent en service : le choisir à la main
  lors d'un changement, le bouton « Remettre le n°… en service » du
  bandeau qui annonce l'écart, et le bloc « Pochettes écartées » de la page
  Jeux sortis (bénévoles). Le numéro choisi peut dépasser le plus
  grand jamais attribué (les numéros intermédiaires sont créés libres) ; seul
  un garde-fou de frappe écarte les valeurs au-delà de 9999.
- Deux bénévoles qui prêtent au même instant ne peuvent pas recevoir le même
  numéro : l'attribution se fait dans une transaction exclusive
  (`docs/protocole-stress-test.md`).

---

## 7. Statistiques

Les statistiques s'appuient sur l'historique complet de la table `prets` et
ne contiennent aucune donnée personnelle.

Elles servent d'abord au bilan du bureau : la page et ses exports sont
**réservés aux bénévoles par défaut**. Faute de donnée personnelle,
l'administrateur peut les rouvrir au public depuis la visibilité des modules (§8).

Les **boîtes et les jeux du catalogue** d'une période sont ceux qui étaient
**au parc pendant la période** : une boîte jamais retirée, ou retirée après
le début de la période (§3.3). Une boîte retirée en 2027 compte donc toujours
dans le bilan de 2026, qui ne bouge pas ; une boîte retirée avant une période
n'y fausse ni le nombre de boîtes d'un jeu, ni « toutes dehors », ni les
jamais sortis, ni le nombre de jeux du catalogue. Sans début de période
(« Toute la période »), toutes les boîtes comptent. Les **prêts**, eux, ne
se filtrent jamais : une boîte ne sort plus après son retrait, tous ses
prêts restent comptés. La base ne garde pas la date d'**entrée** au parc :
une boîte ajoutée après une période y compte comme si elle y avait été.

Elles comptent les **prêts au public** : motif `pret`, et motif `oubli` — un
prêt dont le retour n'a pas été scanné, clos plus tard par un re-prêt ou un
transfert. Ce dernier est un vrai prêt, mais sa durée est inconnue : il est
exclu de la durée moyenne et affiché à part (« retours non scannés »). Un
prêt **fermé par la clôture** de fin d'événement reste un vrai prêt, compté
dans le total, mais sa « durée » court jusqu'à la clôture : il est lui aussi
exclu de la durée moyenne, reconnu comme le fait le comptoir (ci-dessous). Les
sorties sans pochette (tournoi, démo) et les erreurs de prêt sont hors
statistiques ; les sorties tournoi et démo sont seulement comptées à part,
dans l'organisation.

Indicateurs :

- **La tête de page** : quatre chiffres — les prêts, les jeux différents
  prêtés (sur le nombre de jeux du catalogue), le pic des jeux dehors et la
  durée moyenne —, puis un **sommaire** qui renvoie à chaque section
  présente, et à elle seule.
- **Nombre total de prêts**, durée moyenne, filtrables par période. La
  période se choisit dans un menu : chaque **édition** datée par le bureau
  (de la plus récente à la plus ancienne), « Toute la période », ou « Autre
  période… » (deux heures locales, fin exclusive). Une édition couvre ses
  jours **en entier**, de minuit au minuit qui suit son dernier jour, heure
  d'été comprise. Sans choix, la page montre la dernière édition commencée,
  et à défaut toute la période. Deux éditions ne se chevauchent pas. Les
  exports portent la même période, nommée.
- **Pour les achats** : de quoi décider quoi racheter, quoi mettre en avant
  et quoi retirer du catalogue. Trois blocs :
  - **les jeux dont toutes les boîtes étaient dehors** en même temps, avec
    la durée cumulée et la plus longue de ces périodes, en **deux listes** :
    les jeux à plusieurs boîtes (la saturation est le signal d'achat), et
    les jeux à une seule boîte prêtés au moins trois fois sur la période —
    pour eux, « toutes dehors » veut seulement dire « prêté », et c'est le
    nombre de prêts qui dit la demande (calibré sur l'édition 2026, où 163
    des 182 jeux concernés n'avaient qu'une boîte). Une boîte est
    dehors de son prêt au public à son retour ; une sortie tournoi ou démo
    ne la rend pas dehors (ce n'est pas le public qui choisit ces jeux,
    leur absence est voulue), une erreur de prêt non plus. Seules comptent les heures
    d'ouverture du comptoir heure par heure (par journée, de la première à
    la dernière heure active), et une sortie ne compte que dans la journée
    où elle a commencé : une boîte encore dehors le soir, presque toujours
    un retour non scanné, ne compte pas le lendemain. Un retour non scanné
    reste dehors jusqu'à ce qu'on s'en aperçoive (la durée peut être
    surestimée). Le nombre de boîtes est celui des boîtes **au parc pendant
    la période** (ci-dessous). Un jeu à moins d'un quart d'heure cumulé
    n'est pas montré, ni un jeu à une boîte prêté moins de trois fois ; le
    nombre de ces jeux est dit. La page montre les vingt premiers de chaque
    liste, l'Excel tous. Ces durées disent qu'aucune boîte n'était
    disponible, pas qu'un visiteur a attendu ;
  - le **palmarès des plus prêtés**, agrégé **par titre**
    (`reference_titre`), en deux vues : total brut, ou rapporté au nombre
    d'exemplaires (pour ne pas avantager mécaniquement les titres présents
    en plusieurs boîtes). Jusqu'à 50 jeux, les dix premiers visibles, la
    suite repliée ; deux jeux à égalité portent le même rang. Un jeu sans
    aucun prêt n'y figure pas ;
  - les **jeux jamais sortis** : les titres qui ont au moins une boîte et
    aucun prêt au public dans la période — on part de **tous les titres du
    catalogue** (« catalogue d'abord »), faute de quoi ils seraient
    invisibles. Un jeu sorti seulement en tournoi ou en démo en fait
    partie, signalé.
    La page en donne le nombre ; la liste est une feuille de l'Excel, avec
    de quoi retrouver chaque boîte (catégories, date d'achat, emplacements).
    Elle remplace le palmarès des moins prêtés, dont le bas n'était fait
    que de zéros.
- **Ce qui plaît** : le profil des jeux que le public emprunte, pour
  orienter les achats et choisir les jeux à mettre en avant. Quatre
  répartitions :
  - par **catégorie**, par **nombre de joueurs** et par **âge conseillé**,
    mesurées en **prêts par jeu** : les prêts au public de la période divisés
    par le nombre de jeux du groupe (les titres qui ont au moins une boîte,
    prêtés ou non). Un compte brut ne mesurerait que la taille du rayon
    (sur l'édition 2026 : « Cartes », 189 prêts pour 187 jeux ; « Réflexe »,
    24 pour 6). Les catégories viennent de la liste du jeu, pas de la copie
    du tableur ; un jeu à plusieurs catégories compte dans chacune. Une
    catégorie de moins de cinq jeux n'est pas classée (deux jeux font un
    chiffre au hasard) : la page montre les dix premières, puis « Autres
    catégories », qui réunit les suivantes et les petites ; l'Excel les
    donne toutes. « Non renseigné » n'est jamais classé : il est montré
    avec la part des prêts qui échappent ainsi au tableau, et l'Excel liste
    les jeux sans catégorie pour les compléter ;
  - les **groupes de joueurs se chevauchent** (se joue seul, à 2, à 2
    seulement, à 3 ou 4, à 5 et plus, 8 et plus) : une fourchette de 2 à 6
    entre dans trois groupes, et toute fourchette dans au moins un. « Se
    joue à N » est la règle du filtre du catalogue. Une borne absente prend
    la valeur de l'autre, des bornes inversées sont remises dans l'ordre,
    une borne inférieure à 1 est ignorée ;
  - les **tranches d'âge** ne se chevauchent pas (moins de 6 ans, 6 et 7,
    8 et 9, 10 et 11, 12 et 13, 14 et plus) ; un âge de 0 est dans la
    première. Une tranche de moins de cinq jeux garde sa ligne, sans barre ;
  - la **durée annoncée sur la boîte comparée à la durée du prêt**, par
    tranche de durée annoncée (15 min ou moins, 16 à 30, 31 à 60, plus de
    60), en **médianes** : quelques prêts de plusieurs heures ne les
    déplacent pas. Ne sont mesurés que les prêts rendus et scannés le jour
    de leur sortie (journée de 6h à 6h) : ni un retour non scanné, ni un
    prêt en cours, ni une fermeture par la clôture, ni un prêt rendu après
    la nuit — un jeu rendu le lendemain n'a pas été joué toute la nuit. Le
    nombre de prêts écartés est dit. La durée du prêt comprend
    l'explication des règles et les parties rejouées.

  Catégories, joueurs, âge et durée sont ceux du catalogue d'aujourd'hui :
  la base n'en garde pas l'historique.
- **Le comptoir heure par heure** : de quoi décider quand ouvrir une file
  réservée aux retours, et combien de bénévoles placer au comptoir à chaque
  créneau. Deux graphiques dessinés par le serveur (prêts et retours de
  chaque heure ; jeux dehors à la fin de chaque heure, avec son pic) et le
  tableau des mêmes chiffres. Définitions :
  - **prêts** : les sorties au public, à l'heure de sortie ;
  - **retours** : les prêts revenus et scannés, à l'heure du retour. Un
    retour non scanné n'en est pas un (l'heure où l'on s'en aperçoit n'est
    pas celle du retour), ni une **fermeture par la clôture** : la clôture
    de fin d'événement pose la même heure de retour sur tous les prêts
    encore ouverts, ce qui ferait un faux pic. Elle se reconnaît sans
    marque en base : une heure de retour partagée à la seconde par au
    moins deux lignes, à un instant où plus aucun autre prêt n'était
    ouvert. Le nombre de jeux ainsi écartés est dit sous le graphique ;
  - **jeux dehors** : les prêts au public sortis et pas encore revenus à la
    fin de l'heure, y compris ceux sortis avant la période. Un retour non
    scanné y reste jusqu'à ce qu'on s'en aperçoive (la courbe peut être
    surestimée), une fermeture par la clôture jusqu'à la clôture ;
  - **heures montrées** : par journée (de 6h à 6h le lendemain), de la
    première à la dernière heure de prêts ou de retours, les heures creuses
    du milieu à zéro, la nuit omise ; les deux « 2h » du passage à l'heure
    d'hiver restent distinctes. Au-delà d'une semaine d'activité, la page
    invite à choisir une édition plutôt que de dessiner ;
  - **pic** : la première heure où le plus de jeux sont dehors, repris en
    tête de page.
- **Organisation** : le travail au comptoir et l'état des boîtes, pour
  préparer l'édition suivante. Cette section n'est **montrée qu'aux
  bénévoles**, même quand l'administrateur a rouvert la page au public : elle parle
  du travail des bénévoles et des boîtes abîmées, et le carnet de
  maintenance n'est jamais public. Elle porte :
  - les **erreurs de prêt** et les **retours non scannés**, chacun avec sa
    définition en toutes lettres ;
  - les **prêts encore ouverts** parmi ceux de la période : une fois la
    période finie, un nombre non nul veut dire que la clôture de fin
    d'événement n'a pas été faite, et la page le dit. Elle renvoie un
    administrateur connecté à la clôture, et dit aux autres de la demander
    à l'administrateur ; aucun bouton d'action sur la page ;
  - les **sorties « démo »** du prêt, une phrase même à 0, toujours
    affichée : une démo ne dépend pas du module des tournois ;
  - les **signalements du carnet** ouverts pendant la période (date
    d'ouverture), traités depuis ou encore à traiter, par catégorie
    (« Non classé » pour ceux qui n'en ont pas) ;
  - repliés : la **tombola** (quand son module est visible et qu'elle a eu
    des tirages dans la période), les **tournois et le programme** (quand
    l'un des deux modules est visible : tournois par état et inscriptions,
    à la date du tournoi, un tournoi sans date n'étant pas compté ; sorties
    tournoi du prêt, module des tournois visible ; animations publiées), et la **liste détaillée** des
    prêts.

  La section ne montre **que des comptes** : jamais le texte d'un
  signalement, jamais le code de la boîte signalée, jamais un pseudo, un
  nom d'équipe ou un membre de tournoi. La base des tournois, séparée, est
  lue par la route, qui ne transmet que des nombres ; si elle est absente
  ou illisible, la page le dit et le reste s'affiche.

  La liste des jeux actuellement sortis n'est pas une statistique mais un
  outil de comptoir : elle a sa propre page, réservée aux bénévoles
  (§5.1).
- **Bilan et exports**, en fin de page, pour la période affichée :
  - le **bilan de l'édition** en PDF, en un clic : un document à joindre à
    un compte rendu ou à une demande de subvention. Il reprend les sections
    de la page, dans leur ordre et avec les mêmes chiffres : la synthèse,
    le comptoir (le pic, les deux plus fortes heures de retours, et le
    graphique des prêts et des retours, imprimable en noir et blanc — au-delà
    d'une semaine d'activité, la phrase de la page), les achats (les dix
    premiers jeux de chaque liste, les quinze plus prêtés, le **nombre** de
    jamais sortis avec un renvoi à l'Excel), ce qui plaît (les tableaux,
    sans les barres), puis, pour un bénévole, l'organisation (tournois et
    programme compris) et la tombola. Le palmarès des moins prêtés n'y est
    plus. Son titre nomme l'édition, ou la période quand ce n'en est pas
    une ;
  - « **PDF à la carte** » : une case par section qui existe pour ce
    visiteur, toutes cochées sauf la liste détaillée des prêts. Envoyé sans
    case cochée, il donne le bilan par défaut ;
  - « **Tout en Excel** » : les feuilles dans l'ordre de la page — synthèse,
    heure par heure, plus prêtés, tous sortis, jamais sortis, ce qui plaît,
    sans catégorie —, toutes les lignes, sans la coupe de la page.

  **La règle de visibilité de la page vaut pour les exports.** Ce qui relève
  de l'Organisation — ses chiffres, les signalements, les tournois et le
  programme, la tombola, la liste détaillée des prêts — n'entre ni dans le
  PDF ni dans l'Excel d'un visiteur, même quand l'administrateur a rouvert la page
  au public, et même demandé à la main dans l'adresse. Un bénévole a en plus
  les feuilles « Organisation » (des comptes seulement), « Tombola » et
  « Détail ». La liste publique des numéros gagnants de la tombola, elle,
  est la page de la tombola. Aucun export ne porte de numéro de pochette, de
  texte de signalement ni de pseudo.

---

## 8. Contrôle d'accès et sécurité

L'association fait confiance à ses bénévoles : **pas de comptes
individuels**. La distinction nécessaire n'est pas entre bénévoles, mais
entre quatre niveaux : **public (lecture)**, **bénévoles (écriture)**,
**bureau (gestion courante)** et **administrateur (l'instance)**. Le bureau
et l'administrateur ont chacun leur mot de passe et ouvrent aussi les écrans
des bénévoles sans le jeton.

Deux niveaux au-dessus du bénévole, et non un seul : la gestion courante
(jeux et boîtes, événement, programme, planning, rendez-vous) se délègue,
durablement, à plusieurs personnes du bureau, sans leur confier les gestes
irréversibles (purges, clôture, restauration) ni la sécurité de l'instance
(mots de passe, jeton, journal), qui restent à l'administrateur.

- **Jeton bénévole** — un secret aléatoire long, partagé, distribué par un
  lien d'activation. L'appareil le mémorise dans un cookie et peut ensuite
  écrire. Un tel jeton ne se devine pas par force brute, contrairement à un
  mot de passe court.
- **Échéance prolongeable** — le jeton porte une date de fin. Le bureau et
  l'administrateur sont avertis à l'approche, et l'un comme l'autre peut la
  repousser **sans changer le lien**. Passée
  l'échéance, l'accès en écriture se ferme pour tous les appareils (§12).
- **Rotation** — réinitialiser le jeton, geste de l'administrateur, invalide
  d'un coup tous les appareils activés ; c'est le seul geste de révocation.
- **Séparation lecture / écriture** — les fiches (`/jeu/...`) sont publiques
  et sans action ; les opérations de prêt passent par des adresses
  distinctes, chacune protégée par le jeton dans le code, indépendamment de la
  visibilité des modules.
- **Visibilité des modules** — un réglage d'affichage, sauf pour les pages
  que l'administrateur peut ouvrir au public sans risque, comme les statistiques
  (§7) : là, l'état « bénévoles » suffit à refuser le visiteur, et l'état
  « tous » les ouvre. Une page qui ne doit jamais être publique, comme le
  carnet de maintenance, exige le jeton dans le code, quel que soit l'état.
- **Bureau** — un mot de passe distinct de celui de l'administrateur, haché
  en base, posé, changé ou retiré par lui ; le changer ou le retirer ferme
  toutes les sessions du bureau, seul geste de révocation. Une session qui
  dure : 90 jours glissants, qui survit aux redémarrages, dont seule
  l'empreinte est en base. Un périmètre **fermé par défaut** : une page
  d'administration n'est ouverte au bureau que si elle figure dans une liste
  verrouillée par un test, et une page nouvelle reste à l'administrateur tant
  qu'elle n'y est pas inscrite. Le bureau qui ouvre une page réservée revient
  à son tableau de bord avec un message, jamais une erreur.
- **Administration** — un mot de passe distinct, haché en base, avec une
  session à durée limitée. L'administrateur a tout ce qu'a le bureau, plus ce
  qui engage l'instance : les mots de passe, le jeton (réinitialisation,
  appareils), le journal et la supervision, le catalogue et les sauvegardes,
  l'identité et la visibilité des modules, la clôture des prêts, la
  suppression d'une édition, et toutes les purges.
- **Limitation de débit** par adresse IP sur l'activation du jeton et sur la
  connexion d'administration.
- **Registre des appareils** — chaque appareil autorisé reçoit un
  identifiant tiré au hasard, qui dit « c'est le même téléphone », jamais
  « c'est le téléphone de quelqu'un ». L'administrateur peut lui donner un libellé.
- **Un seul site appelé, facultatif** — BoardGameGeek, et seulement si
  l'instance a reçu une clé d'accès (`BGG_TOKEN`, dans le fichier
  d'environnement, jamais en base ni à l'écran). Deux hôtes : l'API, et le
  serveur de ses images (`cf.geekdo-images.com`), d'où le serveur copie
  l'image de la boîte des jeux reliés — sans la clé, sans suivre aucune
  redirection, poids borné, image contrôlée et réencodée avant d'être
  écrite. L'appel part d'un bouton d'administration, jamais de l'affichage
  d'une page : une panne de BGG n'empêche d'ouvrir ni d'enregistrer quoi
  que ce soit. Partent des
  numéros de fiche et, pour « Chercher sur BGG », un nom de jeu — celui de la
  fiche, ou celui que le bureau retape —, en paramètre encodé vers l'adresse
  fixe de BGG ; ce nom n'est gardé nulle part, ni en base, ni au journal, ni
  dans une adresse de LudoteX. Les appels sont espacés pour tout le serveur et
  un clic est borné à 20 s ; la réponse est bornée en temps et en taille avant
  d'être lue. Sans clé, la fonction est
  absente et rien d'autre ne change. Le lien vers BGG sur les fiches publiques
  est un réglage d'instance, décoché par défaut ; l'image de la boîte sur
  les fiches publiques aussi. **Une seule ressource
  tierce, en administration seulement** : l'image de la boîte des
  **candidats** de « Chercher sur BGG », pas encore reliés, chargée par le
  navigateur directement chez BGG (sans adresse d'origine :
  `Referrer-Policy` et `referrerpolicy="no-referrer"`). L'image d'un jeu
  relié, elle, est la copie servie par notre serveur : à une session
  d'administration, et au public seulement quand l'administrateur a coché la case
  des images publiques. Aucune page publique ne charge quoi que ce soit
  d'ailleurs ; la CSP le garantit.

---

## 9. RGPD

### 9.1 Application de prêt — aucune donnée personnelle dans le modèle de données

Par conception, le modèle de données du prêt **ne prévoit aucune donnée
personnelle**. L'emprunteur est représenté par un numéro de pochette ; sa
pièce d'identité reste physiquement au comptoir et lui est rendue au retour du
jeu. Quelques champs de texte libre (détail d'un signalement, libellé d'un
appareil, annonces de l'écran de salle, nom d'un jeu éphémère saisi au
comptoir, nom d'un jeu demandé) pourraient recevoir un nom : ils portent
une consigne, et leur liste, avec ce que chacun garde, vit dans
`wiki/Rgpd.md`. La tombola n'en ouvre aucune : elle ne garde que des
numéros et des heures, ne note jamais le nom d'un gagnant et n'a aucun champ
de texte libre. La fréquentation des rendez-vous hors événement non plus :
deux totaux par rendez-vous (présents, dont première venue), jamais une
liste ni un suivi de personne. Cette propriété doit être préservée dans les évolutions
futures (§11) : **toute proposition qui ferait entrer une donnée personnelle
se signale comme telle avant d'être écrite**. Ce qu'elle implique pour les
obligations d'une association relève de son appréciation ; ce document ne
tranche pas.

### 9.2 Modules qui traitent des données personnelles

Deux modules s'écartent assumément du principe, chacun cloisonné dans une
autre base que celle du prêt (§3.4) :

- **Planning bénévoles** — noms, contact facultatif, disponibilités et
  affectations des bénévoles. Finalité unique (organiser l'événement), base
  séparée, purge par l'administrateur. Une suppression promise s'entend **sur les
  octets** de la base et de ses archives, pas seulement sur le résultat d'une
  requête.
- **Tournois** — le pseudo (ou nom d'équipe) des inscrits ; jamais d'e-mail. Le
  **gagnant** d'un tournoi, un seul, **public** (page du tournoi, `/palmares`, écran de salle
  le jour de la saisie, si le palmarès est public), tapé par
  un bénévole même pour un non-inscrit : une porte, purgée par l'administrateur
  (`docs/conception-creneaux.md` § 9).

### 9.3 Site vitrine et newsletter — hors de ce dépôt

Une association peut adjoindre à LudoteX un site vitrine avec newsletter. Ce
n'est **pas** une brique de ce dépôt. Une newsletter collecte des adresses
e-mail et impose les obligations habituelles (consentement explicite, lien de
désinscription, politique de confidentialité, finalité unique) ; garder les
deux briques séparées est ce qui préserve l'anonymat de l'application de prêt.

---

## 10. Architecture technique et hébergement

Le *comment* est dans `docs/guide-developpeur.md` et `docs/deploiement.md` ;
voici les choix et leur raison.

- **Application web**, pas d'application native : les bénévoles ouvrent une
  adresse. Le site s'ajoute à l'écran d'accueil du téléphone avec sa propre
  icône, sans store. **Ce n'est pas une PWA** : ni manifeste ni service
  worker, donc **aucun fonctionnement hors ligne** — chaque scan lit et écrit
  l'état courant sur le serveur.
- **Python + FastAPI**, pages **rendues côté serveur** (Jinja2), CSS sans
  framework ni étape de compilation. Le JavaScript reste marginal (scanner
  caméra, rafraîchissement de l'écran de salle) et ne dépend d'aucun CDN.
- **SQLite**, largement suffisant pour la charge réelle (quelques écritures
  par minute, une poignée de bénévoles). Les écritures concurrentes sur les
  pochettes sont sérialisées par transaction (§6).
- **Pas de temps réel complexe** (pas de websocket) : chaque scan lit l'état
  courant ; l'écran de salle interroge le serveur à intervalle régulier.
- **Un seul processus** applicatif : les sessions d'administration vivent en
  mémoire.
- **Hébergement : un VPS** Debian/Ubuntu, derrière nginx, servi par systemd,
  en HTTPS (Let's Encrypt), avec sauvegarde automatique deux fois par jour.
  Une instance de formation peut tourner à côté (§5.4). Un lanceur local
  permet aussi de la faire tourner sur un simple ordinateur, sans serveur
  distant.
- **Ce qui se règle où.** L'identité (nom de l'association, présentation,
  contact, logo, couleur) est une donnée **éditoriale**, en base, modifiable
  depuis l'administration sans redéploiement. Ce qui engage l'infrastructure
  ou la sécurité (adresse du site figée par les QR, chemins, secrets, mode
  formation) reste dans le fichier d'environnement de l'instance
  (`docs/personnaliser.md`).

---

## 11. Hors périmètre — ce que LudoteX ne fait pas

*Relu le 2026-10-06.* À ne pas développer sans décision, et à ne pas
compromettre :

- **Comptes individuels**, pour les bénévoles comme pour le public. Ils
  rouvriraient la question des données personnelles (§9.1) pour un gain que le
  jeton partagé couvre déjà.
- **Favoris du public** — non réalisés. S'ils l'étaient, d'abord **en local
  sur l'appareil du visiteur**, sans rien côté serveur.
- **Fonctionnement hors ligne** au comptoir (§10).
- **Envoi d'e-mails** par l'application (code de désinscription d'un tournoi,
  rappels du planning, lettre d'information) : le code s'affiche à l'écran,
  rien ne part. Le kit de publication des rendez-vous prépare le texte de la
  lettre ; c'est le bureau qui l'envoie, avec son propre outil.
- **Publication automatique sur un réseau social** : aucune API, aucun jeton
  tiers, aucune application à faire valider par un réseau social (chaque
  association reprenant LudoteX devrait obtenir la sienne). Le kit de
  publication prépare l'image et le texte ; le bureau publie lui-même.
- **Prêts longue durée aux adhérents** : ils exigeraient de savoir *qui* a
  emprunté, donc une donnée personnelle dans le prêt — contraire au §9.1.
- **Plusieurs associations sur une même instance** : une instance sert une
  association.

Les idées non retenues ou non instruites sont rassemblées, datées, dans
`docs/idees-evolutions.md`.

---

## 12. Points encore ouverts

*Relu le 2026-10-06.* Les points de la première version de ce document (colonnes du
CSV, double vue du palmarès, cas limites du scan) sont tranchés et intégrés
ci-dessus ; ceux qui ne relevaient que d'une association (budget, nom de
domaine, politique de confidentialité du site) sont sortis du document.

- [ ] **Échéance du jeton** (2026-09) : passée la date, l'accès en écriture
  se ferme pour tous les appareils. L'alternative — continuer d'écrire en
  avertissant — n'est pas tranchée ; c'est la fermeture qui s'applique.
  Le bureau ou l'administrateur la repousse ; seul l'administrateur
  réinitialise le jeton.
- [ ] **Planning, avant son premier usage réel** (2026-09) : la publication
  montre aux bénévoles les noms des autres bénévoles ; il n'existe pas encore
  de retrait individuel d'un bénévole, seulement la purge d'un événement
  entier. À trancher quand le module servira.
- [ ] **Conservation des signalements** (2026-09) : le détail d'un
  signalement n'est jamais purgé. Acceptable tant que le carnet reste peu
  rempli ; à rouvrir s'il accumule des textes libres.
