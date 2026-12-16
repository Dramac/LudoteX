# Note de conception — Transfert de pochette (rendre et prêter d'un geste)

**Statut :** décisions actées avec Simon le 2026-08-09, avant tout
développement. Ce document fige le périmètre, les arbitrages et surtout
l'**exception** qu'il introduit dans une règle métier jusqu'ici non négociable.

À lire avec `docs/specification.md` §5.1 et §6 (logique de scan, règle du plus
petit numéro libre), `docs/protocole-stress-test.md` §2 (pourquoi toute écriture
de prêt tient dans une seule transaction) et `docs/vocabulaire.md` (le mot
« pochette »).

---

## 1. Le geste qu'on supprime

Un visiteur rapporte une boîte et repart aussitôt avec une autre. C'est un cas
fréquent, et l'application lui fait faire l'aller-retour complet :

1. scan de la boîte rendue → **Rendre** → « pochette n°7 » ;
2. le bénévole sort la pièce d'identité du casier 7 et la rend au visiteur ;
3. scan de la nouvelle boîte → **Prêter** → attribution du **plus petit numéro
   libre**, qui est très souvent le 7 qu'on vient de libérer ;
4. le visiteur retend sa pièce d'identité, le bénévole la remet dans le casier 7.

Les étapes 2 et 4 s'annulent. Sur une journée, à plusieurs centaines de
passages, elles coûtent du temps au comptoir et créent la seule occasion de la
journée où une pièce d'identité circule sans nécessité.

**L'objectif n'est donc pas « ne pas rendre la pièce d'identité » : c'est ne pas
déplacer la pochette.** Elle reste dans son casier, avec son numéro, et c'est le
JEU associé qui change.

## 2. Décisions actées (2026-08-09)

| Question | Décision |
|---|---|
| Enchaînement des deux scans | **Écran de transfert avec scan intégré.** Rien n'est écrit tant que la seconde boîte n'est pas scannée. |
| Point d'entrée | **L'écran de la boîte rendue**, à l'état « Sorti », à côté de « Rendre ». *Depuis le lot comptoir-7 (2026-11-18), aussi l'écran de la boîte emportée, à l'état « Disponible » : voir §5 bis et §10.* |
| Libellé du bouton | **« Rendre et prêter un nouveau jeu sans retour PI »** (formulation de Simon, conservée telle quelle). |
| Numéro de pochette | **Conservé à l'identique.** Le nouveau prêt réutilise le n°7. |

Réserve consignée sur le libellé, sans effet sur la décision : « PI » n'apparaît
nulle part ailleurs dans l'interface et n'est pas décodable par un bénévole
recruté le matin même. Le **sous-titre** du bouton porte donc la formulation
explicite (« la pièce d'identité reste dans la pochette n°7 »), au même endroit
et sur le même modèle que le bouton « Rendre », qui annonce déjà « libère la
pochette n°7 ».

## 3. Le point dur — une exception assumée à une règle non négociable

`CLAUDE.md` et la spécification §6 posent : *« on attribue toujours le plus
petit numéro libre »*. Le transfert y **déroge délibérément** : il réutilise le
numéro du prêt qu'il vient de clore, même si un numéro plus petit est libre.

C'est la seule façon d'atteindre l'objectif. Réattribuer le plus petit libre
afficherait « déplacez la pièce d'identité en n°3 » — soit exactement le geste
qu'on cherche à supprimer.

La dérogation est en réalité une **lecture plus juste de la règle** : la
pochette n'est jamais devenue libre. La pièce d'identité ne quitte pas le
casier, le casier ne redevient donc pas disponible et n'a pas à repasser par
l'attribution. La règle continue de s'appliquer sans réserve partout ailleurs,
`plus_petit_numero_libre()` n'est pas touchée.

⚠️ **À ne pas « corriger » plus tard.** Le service porte un commentaire renvoyant
à cette section, et un test verrouille explicitement le fait qu'un numéro plus
petit disponible n'est PAS pris.

## 4. Modèle de données — rien à changer

Aucune table, aucune colonne, aucune migration. Un transfert produit exactement
ce que produirait un retour suivi d'un prêt :

- la ligne de prêt de la boîte rendue est close (`date_retour` posée) et son
  numéro effacé, conformément à la spécification §3.2 (`_effacer_pochette`) ;
- une nouvelle ligne de prêt est ouverte sur la nouvelle boîte, portant le
  **même** `numero_pochette`, `motif = 'pret'` ;
- la table `pochettes` n'est **pas** touchée : le n°7 reste `occupe = 1` du
  début à la fin. C'est la traduction exacte de « la pièce d'identité n'a pas
  bougé ».

Zéro donnée personnelle, comme le reste du module de prêt.

### Ordre imposé à l'intérieur de la transaction

L'index UNIQUE partiel `idx_pochettes_un_seul_pret` (`models.py`) interdit que
deux prêts **ouverts** portent le même numéro. La clôture de l'ancien prêt doit
donc précéder l'insertion du nouveau, dans la **même** transaction : la ligne
close sort du prédicat partiel (`date_retour IS NULL`) avant que la nouvelle
n'entre. Inverser les deux ferait échouer l'écriture.

Le second index UNIQUE (`idx_prets_un_seul_ouvert`, un seul prêt ouvert par
boîte) est satisfait par le contrôle d'état fait en tête de transaction.

## 5. Déroulé à l'écran

1. Le bénévole scanne la boîte rendue. Écran habituel, état « Sorti — pochette
   n°7 », avec un bouton de plus sous « Rendre ».
2. Ce bouton ouvre un **écran de transfert** dédié, qui embarque la caméra
   (même composant que `/scanner`) et rappelle en tête ce qui est en cours :
   « Pochette n°7 conservée — scannez le nouveau jeu ».
3. Le scan de la seconde boîte ouvre un **écran de confirmation** qui nomme
   les deux jeux et la pochette conservée ; c'est son bouton **Confirmer** qui
   déclenche l'**opération unique** : clôture + ouverture, en une transaction.
   *(Correction du 2026-11-18 : cette étape disait que le scan écrivait
   directement. La confirmation existe depuis la première livraison ; la note
   ne l'avait pas suivie.)*
4. L'écran de résultat porte trois informations, dans cet ordre : la pochette
   n°7 **inchangée**, où ranger la boîte rendue, et le nouveau jeu prêté.

**Rien n'est écrit avant Confirmer.** C'est ce qui rend l'abandon inoffensif :
si le visiteur change d'avis, si la caméra refuse de démarrer, si le bénévole
ferme l'écran, la base est intacte — la boîte rendue est simplement encore
« sortie », et le bouton **Rendre** classique reste à un tap. Aucun état en
suspens, aucune pochette occupée sans prêt ouvert, aucun rattrapage à écrire.

Une **saisie manuelle de secours** est disponible sur l'écran de transfert, sur
le modèle exact de celle du scanner (`/scanner/saisie`) : le geste ne doit pas
dépendre d'une caméra capricieuse.

### 5 bis. Déroulé inverse : « Échanger contre un jeu rendu » (lot comptoir-7)

Le bénévole a scanné d'abord la boîte que le visiteur **veut** (B) : l'écran
dit « Disponible ». Le même transfert se prend alors par l'autre bout :

1. Sous **Prêter**, qui reste l'action principale, l'action secondaire
   **« Échanger contre un jeu rendu »** (un lien, elle n'écrit rien) ouvre
   `GET /pret/<B>/echange` : caméra et saisie manuelle, « **B** — scannez le
   jeu que le visiteur rapporte ».
2. Le scan de la boîte rendue (A) mène à `GET /pret/<B>/echange/<A>` (la
   saisie passe par `GET /pret/<B>/echange/saisie`, qui la résout comme
   `/scanner/saisie`). Cette route n'écrit rien : elle affiche la
   **confirmation** « **A** (rendu) → **B** (emporté) — pochette n°N
   conservée », ou l'écran d'échange avec un message (§6).
3. **Confirmer** poste vers `/pret/<A>/transfert/<B>` : **la même route**, le
   même service, le même journal. Il n'y a qu'une écriture de transfert dans
   l'application.

Une fois confirmé, le geste est un transfert ordinaire, et ses écrans de refus
restent ceux du sens habituel : la pochette est celle de A, la caméra cherche
un autre jeu pour le visiteur. Le segment d'URL est `echange`, sans accent.

## 6. Cas limites — jamais bloquant

| Situation | Comportement |
|---|---|
| La seconde boîte scannée est **la même** que la première | Accepté : prêt clos et rouvert **sur le même numéro**. C'est un re-prêt sans mouvement de pièce d'identité — plus juste que « Le re-prêter », qui change de numéro. Message explicite. |
| La seconde boîte est **déjà sortie** | Rien n'est écrit d'emblée : message, et on reste sur l'écran de transfert. Le message porte désormais un bouton d'**escalade** — voir §6 bis. |
| La seconde boîte n'existe pas dans le catalogue | Message, écran de transfert réaffiché, champ prérempli (patron de `/scanner/saisie`). |
| La première boîte a été rendue entre-temps par un autre bénévole | Rien n'est écrit. Message : il n'y a plus de pochette à transférer. |
| La première boîte est une **sortie tournoi ou démo** (pochette n°0) | Le bouton n'est pas affiché — il n'y a pas de pièce d'identité. Le service refuse également, l'URL étant forgeable ; le message dit « un prêt de tournoi » ou « une démo » (lot comptoir-3). |
| Deux bénévoles transfèrent la même boîte au même instant | Le second se heurte au verrou d'écriture ou aux index UNIQUE, et reçoit le message « occupé » existant. Rien n'est enregistré deux fois. |

**Dans le sens inverse (§5 bis)**, rien n'est écrit avant Confirmer, et la
caméra reste active sur l'écran d'échange :

| Situation | Comportement |
|---|---|
| La boîte rendue scannée est **la boîte emportée** elle-même | « C'est le jeu que le visiteur emporte. Scannez celui qu'il rapporte. » |
| La boîte rendue **n'est pas sortie** (déjà rendue, jamais prêtée) | « **A** n'est pas noté sorti : il n'y a pas de pochette à reprendre. » Bouton **Prêter B** (le prêt ordinaire). |
| La boîte rendue est une **sortie tournoi** (ou **démo**) | « **A** est sorti pour un tournoi (pour une démo) : il n'a pas de pièce d'identité. » Bouton **Prêter B** et lien vers l'écran de A (**Rendre**, retour de tournoi ou de démo). |
| La boîte rendue **n'existe pas** (code tapé ou QR étranger) | Message de `message_code_introuvable` sur l'écran d'échange, et non la page « exemplaire inconnu » du sens habituel : le bénévole tient déjà B, il ne doit pas la perdre. |
| La boîte emportée est **sortie** à l'ouverture de l'écran d'échange | L'écran de B, avec ses propres actions : pas d'écran de scan pour rien. |
| La boîte emportée est **prêtée entre l'écran et la confirmation** | La confirmation porte le bloc d'escalade du §6 bis, **Confirmer** à côté : le POST fait foi. |
| La boîte emportée est **retirée** entre-temps | Refus `nouveau_retire` existant, sur l'écran de B. |
| La boîte rendue est **retirée mais encore sortie** | Transférée, comme dans le sens habituel (le service ne refuse que la boîte emportée retirée). |

### 6 bis. Escalade « clôturer le prêt oublié » — ajout de septembre 2026

**Cette section corrige le tableau ci-dessus.** Jusqu'au test grandeur nature
du 2026-09-06, le refus « la seconde boîte est déjà sortie » était une **fin de
course** : le bénévole n'avait aucune suite, et le geste s'arrêtait là. Le
retour de terrain qui l'a établi, mot pour mot :

> « Si quelqu'un nous rapporte un jeu (Uluru) et veut emprunter un autre jeu
> (7 Wonders), et que ce dernier n'a pas été officiellement rendu (bug ou
> oubli), alors on ne peut pas clôturer le prêt du jeu oublié pour l'ouvrir à
> l'emprunt. »

C'est une **impasse**, donc une entorse à la règle « ne jamais bloquer », qui
prime sur tout : toute incohérence doit donner une action de rattrapage en un
tap. La conception initiale s'était contentée du rescan, en supposant que la
boîte visée était réellement prêtée à quelqu'un d'autre. Le cas fréquent est
l'inverse : la boîte est **devant le bénévole**, seul son retour n'a pas été
scanné.

**Le geste ajouté : un seul bouton** (arbitré avec Simon), qui dans **une seule
transaction** :

1. clôture le prêt oublié de la nouvelle boîte et **libère** son numéro — la
   pièce d'identité correspondante est censée avoir quitté son casier ;
2. clôture le prêt de la boîte rendue **sans** libérer son numéro (§4, la
   pièce d'identité du visiteur n'a pas bougé) ;
3. ouvre le nouveau prêt sur la nouvelle boîte, avec le numéro conservé.

Les **deux** clôtures précèdent l'unique INSERT, pour la raison donnée au §4 :
`idx_pochettes_un_seul_pret` refuserait l'écriture autrement. Les deux numéros
ne peuvent pas être égaux — ce même index l'interdit, les deux prêts étant
ouverts en même temps.

**Le bouton apparaît à deux endroits**, jamais à la place du transfert normal :

- sur l'**écran de confirmation**, dans l'avertissement « déjà sortie » — le
  bénévole n'a même pas besoin de se prendre le refus ;
- sur l'**écran de scan**, après le refus du POST, au-dessus de la caméra —
  qui reste active, si bien que « scanner une autre boîte » ne demande aucun
  bouton.

Le message nomme le numéro et demande une **vérification physique** (« vérifiez
que la pochette n°5 est bien vide : elle sera rendue disponible pour le
prochain emprunt »). Cette formulation a **un seul domicile**, le fragment
`app/templates/_pochette_oubliee.html`, partagé avec le message du re-prêt qui
libère lui aussi un numéro en silence.

**Cas de la sortie tournoi ou démo jamais rentrée** (atteignable) : le prêt
oublié est clôturé, mais **aucun numéro n'est libéré** — le numéro 0 est un marqueur
« sans emplacement », pas un casier.

**Le drapeau n'est qu'une autorisation** : si la boîte a été rendue entre
l'affichage de l'écran et l'appui, le transfert est ordinaire. L'écran reste un
instantané, seul le POST fait autorité.

**Le motif `oubli`, posé des deux côtés à la fois** (lot 13 de la série
pré-production). Le prêt oublié clos par l'escalade, comme l'ancien prêt clos
par `repreter`, prend `motif = 'oubli'` : leur durée est fausse — elle court
jusqu'à la découverte de l'oubli. Une seule fonction écrit cette clôture,
`services._clore_pret_oublie`, appelée par les deux gestes : ils ne peuvent
plus diverger. Les statistiques comptent ces prêts (ce sont de vrais prêts),
mais la durée moyenne les ignore, et la liste détaillée comme les exports
affichent « non scanné » et « inconnue » à la place d'un retour et d'une durée
inventés. Les sorties tournoi et démo gardent leur motif. Les lignes closes avant ce
lot gardent `pret` : rien ne permet de les distinguer, aucune migration ne les
requalifie.

### 6 ter. Seconde issue : « Pochette pas vide — prévenir le bureau »

Lot 13 de la série pré-production, constat UX-02 de l'audit. Le bouton unique
du §6 bis supposait la pochette vide. Si la bénévole y trouve encore une pièce
d'identité (visiteur jamais revenu, pochette mal vidée), elle n'avait qu'une
option : ne pas appuyer — c'est-à-dire retrouver l'impasse que l'escalade
existe pour lever.

**Deux issues depuis**, sous la même phrase de vérification, et seulement
quand il y a une pochette à vérifier (pas pour une sortie tournoi) :

- **« Pochette vide, je continue »** — le geste du §6 bis, inchangé ;
- **« Pochette pas vide — prévenir le bureau »** — `POST
  /pret/<rendu>/transfert/<nouveau>/pochette-non-vide`, qui **n'écrit aucun
  transfert** et crée un signalement sur la boîte du prêt oublié.

**Ce que la bénévole fait de la pièce** — le vrai besoin : la **laisser dans sa
pochette**. C'est sûr précisément parce que rien n'est écrit : le prêt oublié
reste ouvert, la pochette reste occupée (personne d'autre ne la recevra), et
« Rendre » sur cette boîte indiquera la pochette à qui viendra chercher la
pièce — son propriétaire ou le bureau. Le visiteur garde la sienne et l'écran
de scan, caméra active, attend un autre jeu. Une fois la pochette vidée,
rescanner la boîte rouvre l'escalade : la première issue reste disponible.

**Le re-prêt porte la même seconde issue**, sous la même phrase, mais avec une
autre consigne : là, l'ancien prêt est **déjà** clos quand la vérification est
demandée, la pièce trouvée n'est plus rattachée à rien. Laissée dans le
casier, elle serait mêlée à celle du nouveau visiteur (même numéro, cas
fréquent) ou confiée au prochain emprunt. Elle **sort** donc de la pochette,
pour le bureau. Le bouton ne modifie aucun prêt.

**Le signalement est rédigé par l'application** — un texte constant par geste,
aucun champ à remplir : rien ne peut y décrire une personne, et la liste des
« portes » à donnée personnelle (`wiki/Rgpd.md`) ne s'allonge pas. La boîte est
la ligne elle-même. **Le numéro de pochette n'y figure pas** : un signalement
n'est jamais purgé, alors que ce numéro est effacé de toute ligne close ; il n'y
servirait d'ailleurs à rien (au transfert, « Rendre » l'affiche ; au re-prêt,
la pièce part au bureau). **Aucune catégorie** n'est visée : elles sont
administrables, celle qu'on choisirait pourrait être renommée, archivée ou
supprimée. `id_categorie` est NULL, ce que le schéma prévoit et que chaque
écran du carnet sait afficher. Le signalement ne peut donc jamais être refusé.

## 7. Ce que le transfert ne change pas

- **Statistiques** : deux prêts distincts, comptés normalement. La durée du prêt
  clos est exacte. Aucun filtre à ajouter (seul le prêt oublié clos par
  l'escalade est marqué, §6 bis).
- **Purge du numéro de pochette sur les lignes closes** (spécification
  §3.2) : respecté. Le n°7
  disparaît de la ligne close et vit désormais sur la nouvelle.
- **Un seul jeu par pièce d'identité** : le transfert est 1 pour 1 par
  construction, la règle est préservée sans contrôle supplémentaire.
- **Rangement** : la boîte rendue doit toujours être rangée, donc l'écran de
  résultat continue d'afficher son emplacement.

## 8. Affichage du résultat — une troisième variante, obligatoire

L'écran de résultat parle aujourd'hui par la couleur d'un grand numéro :
**vert** = glissez la pièce d'identité dans ce casier, **bleu** = allez l'y
récupérer. Un transfert dit une troisième chose, incompatible avec les deux
autres : **ne touchez pas à la pochette**.

Réutiliser l'une des deux variantes existantes conduirait le bénévole à faire
précisément le geste qu'on supprime. Le transfert a donc son propre traitement
visuel, à définir dans `docs/ui-composants.md` en même temps que le gabarit.

## 9. Journal d'activité

Une action nouvelle au vocabulaire fermé (`app/journal.py`), module `pret`.
L'objet porte les **noms des deux jeux** — jamais le numéro de pochette, comme
partout ailleurs dans le journal (`docs/conception-journal.md` §8). Le garde-fou
d'interdiction (`tests/test_journal_interdits.py`) est étendu au scénario.

L'escalade du §6 bis porte une **seconde action**, `transfert_avec_cloture` :
c'est la seule écriture de l'application qui ferme deux prêts d'un coup, et
`/admin/journal` affiche le nom brut (il n'existe pas de table de libellés).
L'action est choisie sur ce qui a **réellement** été écrit — une escalade
demandée sur une boîte revenue entre-temps produit un `transfert` ordinaire.

## 10. Hors périmètre

- ~~Le point d'entrée inverse (« prêter en réutilisant une pochette », depuis
  l'écran d'une boîte disponible) : écarté, deux chemins pour un même geste à
  expliquer à des bénévoles qui découvrent l'outil.~~ **Sorti du hors
  périmètre le 2026-11-18** (lot comptoir-7, choisi par Simon). Le terrain a
  tranché contre l'argument : à l'édition 2026, une bénévole a demandé deux
  fois de pouvoir commencer par le jeu que le visiteur veut, l'ordre dans
  lequel les boîtes arrivent en pleine affluence ; sans cette entrée, il
  fallait revenir en arrière, scanner le jeu rendu, puis rescanner le jeu
  voulu. Les deux chemins mènent à la même confirmation et au même POST : il
  n'y a qu'un geste à expliquer, pris par l'un ou l'autre bout. Voir §5 bis.
- Un mode « transfert en cours » mémorisé sur l'appareil (cookie, à la manière
  du mode rangement) : écarté avec l'atomicité, qui rend l'état en suspens et
  son rattrapage inutiles.
- Le transfert vers **plusieurs** jeux : interdit par la règle « un seul jeu par
  pièce d'identité », rien à prévoir.

## 11. Séquence de mise en œuvre

1. Cette note.
2. Service `transferer_pochette()` + tests (transaction unique, index UNIQUE,
   effacement du numéro, cas limites, concurrence).
3. Routes de l'écran de transfert + rattrapages + saisie manuelle.
4. Gabarits, bouton, troisième variante de bandeau, CSS.
5. Journal : action, point d'appel, garde-fou.
6. Relecture croisée et suite complète.
7. Wiki (`Module-Pret`, `Guide-Benevole`, `Journal-Activite`), puis proposition
   de montée de version **mineure**.
