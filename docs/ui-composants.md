# Inventaire des composants d'interface — LudoteX

Ne remplace pas `docs/specification.md` ; c'est une référence de **classes CSS
canoniques**, pour que chaque nouveau gabarit choisisse la bonne variante au
lieu d'en réinventer une. Approche incrémentale : pas de refonte, pas de
renommage de masse — ce document fige ce qui existe déjà et sert de guide aux
prochaines retouches.

Toutes les classes vivent dans `app/static/css/style.css` (fichier unique,
pas de préprocesseur). Les couleurs passent par les variables `:root` :
d'un côté les couleurs de SENS (`--vert`, `--rouge`, `--orange`, `--bleu`,
`--gris`, `--bord`, `--bord-champ`, `--texte`), de l'autre les sept variables
de la couleur d'IDENTITÉ
(`--primaire` et ses nuances), réglable par l'association — voir le § 18, qui
dit lesquelles peuvent porter du texte et lesquelles sont décoratives.

## 1. Bouton principal — `.bouton.bouton-principal`

```html
<button type="submit" class="bouton bouton-principal">Enregistrer</button>
<a class="bouton bouton-principal" href="...">Continuer</a>
```

Grande cible tactile (padding 20px, texte 1.3rem), fond vert, pleine largeur.
**LA** action principale d'un écran : valider un formulaire, lancer/publier/
générer, confirmer une transition d'état. Un seul bouton principal par écran
en général (parfois deux side-by-side comme sur `pret.html`, `tournoi_detail.html`
quand deux actions ont un poids équivalent — voir « Rendre » / « Le re-prêter »).

Utilisé dans : prêt/retour, formulaires tournoi/planning, transitions d'état,
suppression confirmée (`tournoi_supprimer.html` — voir note dans le § 6 :
pas de variante « danger », le vert est réutilisé tel quel).

## 2. Bouton secondaire — `.bouton.bouton-secondaire`

```html
<button class="bouton bouton-secondaire">Annuler</button>
```

Même gabarit (pleine largeur, grande cible) mais fond blanc + bordure grise.
Action alternative de poids réel (« Le re-prêter » à côté de « Rendre »,
« Dupliquer » à côté de « Éditer »), jamais pour une simple navigation de
retour (voir `.lien` au § 5).

## 2 bis. Bouton orange — `.bouton.bouton-orange`

```html
<button type="submit" class="bouton bouton-orange">Rendre</button>
```

Même gabarit que le bouton principal, fond `--orange` (couleur sémantique,
non thématisée ; texte blanc à 5,9:1). Pour une **seconde action de poids
réel** placée sous le bouton vert, quand les deux doivent rester d'un seul
coup d'œil distinguables au comptoir. Seul emploi : `pret.html`, boîte
sortie — « Rendre et prêter un nouveau jeu » (vert) puis « Rendre » (orange),
ordre demandé par les bénévoles après usage en salle.

## 2 ter. Volet repliable en bouton — `<summary class="bouton bouton-secondaire">`

```html
<details class="pochette-forcer">
  <summary class="bouton bouton-secondaire">Utiliser une autre pochette</summary>
  <form>…</form>
</details>
```

Un `<summary>` qui porte le gabarit du bouton secondaire, pour un geste de
**correction** qu'on doit trouver sans le chercher mais qui ne doit rien
coûter au cas courant : il reste replié, et le formulaire ne s'ouvre qu'au
tap. Seul emploi : `pret.html`, sous le grand numéro de pochette (après
**Prêter**, après un changement, après un re-prêt ; ouvert d'office après
un refus). Lot comptoir-9 : souligné comme un lien, les bénévoles le
cherchaient.

Règles d'emploi :

- **Garder le `<summary>` natif** : pas de `role`, pas de `aria-expanded`
  ajouté à la main, pas de JS. Le lecteur d'écran annonce déjà « réduit /
  développé » ; le focus clavier reprend la règle globale de
  `summary:focus-visible`.
- **Resserré** (50 px de haut, texte 1.1rem) : un bouton secondaire plein
  gabarit (75 px) repousserait d'autant ce qui suit le bandeau.
- **Texte et contour de la couleur du bandeau** qui le contient (`--vert`,
  `--orange`), pas le gris du bouton secondaire : `--bord-champ` tombe sous
  3:1 sur les fonds pâles des bandeaux, et un second cadre gris se
  confondrait avec « Scanner le jeu suivant » posé juste dessous. Mesuré :
  texte 5,37:1 (vert) et 5,93:1 (orange) sur le blanc du bouton, contour
  4,73:1 et 5,44:1 contre le fond du bandeau. Un nouvel emploi dans un
  bandeau bleu (`.resultat-info`) ajouterait sa propre règle de couleur.
- Le marqueur natif est remplacé par un **chevron dessiné en CSS**
  (bordures, aucun texte) qui pivote à l'ouverture, sans transition.

## 2 quater. Deux boutons secondaires dans un bandeau (lot comptoir-10)

Après un changement de pochette, le bandeau vert porte deux gestes
secondaires : **Remettre le n°X en service** (`.pochette-remettre-bouton`,
`<button class="bouton bouton-secondaire pochette-remettre-bouton">`) et
**Utiliser une autre pochette** (§ 2 ter). Règle de hiérarchie :

- le geste **attaché à une phrase** se place juste sous elle, **compact**
  (largeur de son texte, centré, 44 px, texte 1rem, sans chevron) ; le geste
  **général** du bandeau reste en dernier, **pleine largeur** ;
- les deux prennent la couleur du bandeau pour texte et contour (mêmes
  mesures qu'au § 2 ter : 5,37:1 sur le blanc, 4,73:1 contre le vert pâle) ;
- un libellé de bouton compact tient sur **une ligne à 375 px** : s'il
  passe sur deux, il prend la largeur du geste d'en dessous et les deux se
  confondent (« Remettre la pochette n°1 en service » mesuré sur deux lignes,
  d'où « Remettre le n°1 en service » : la phrase juste au-dessus nomme la
  pochette).

## 2 quinquies. Bouton rouge — `.bouton.bouton-danger`

```html
<button type="submit" class="bouton bouton-danger">Supprimer définitivement</button>
```

Même gabarit que le bouton principal, fond `--rouge` (couleur sémantique,
non thématisée ; texte blanc à 6,54:1). Réservé au bouton qui **exécute** un
geste définitif, **sur sa page de confirmation** (case `confirmation=oui`) :
supprimer une entrée, une édition, une séance, un tournoi, des jeux demandés ;
purger les gagnants ou les consignes ; clôturer les prêts ; réinitialiser la
formation ; rattacher les boîtes d'un jeu à un autre (le jeu vidé est
supprimé) ; effacer les lettres de classement d'un jeu (lot admin-5) ;
archiver un rendez-vous régulier (lot admin-9 : « Réactiver » recrée les
dates, pas les emplacements ajoutés ni les valises de ces soirs). Et « Restaurer » une sauvegarde complète, qui se confirme par une case **dans son formulaire** d'envoi de fichier (§ 28, lot admin-8), ainsi que « Supprimer le rendez-vous », dont la case est dans son formulaire depuis la série soirees (lot admin-9). De même « Annuler la sortie » d'une valise, qui supprime la sortie et son contenu figé (lot admin-10), et, au planning bénévole, « Purger définitivement » une édition et « Supprimer définitivement » un poste ou un créneau (lot admin-12). Tranché par Simon le 2026-12-04 (série admin). Jamais ailleurs :
le geste qui **mène** à la confirmation est un lien (`.adm-bouton-danger`,
« Supprimer… » dans `.adm-plus`) — sauf « Supprimer… » d'un jeu demandé, un
bouton de formulaire de même habit (`.bouton-lien`), parce que la clé du
groupe ne doit jamais passer par une adresse (lot admin-7). La **fusion** de jeux demandés, qui n'efface
rien, garde le vert, comme « Ouvrir N tournois » (ouverture groupée des tournois du jour, lot admin-13). Une page qui ne fait qu'un geste réversible (retirer une
boîte, libérer des QR éphémères) garde le vert.

## 3. Bouton compact — `.bouton-filtrer`

```html
<button type="submit" class="bouton-filtrer">Filtrer</button>
```

Couleur d'identité (`--primaire`), compact (padding 10px 20px, texte 1rem,
pas pleine largeur). Le texte est `--primaire-texte`, calculé, jamais `#fff`
en dur — voir le § 18. Pour les
actions **denses/utilitaires** : filtres de recherche, actions d'un écran
admin (importer, créer un jeu, copier un lien/code), boutons
`type="button"` avec `onclick` (copier-coller). Ne sert jamais de CTA
principal d'un flux bénévole (prêt/retour/scanner) — c'est le rôle de
`.bouton.bouton-principal`.

**Règle de choix bouton principal vs bouton compact** : si l'écran est un
grand geste répété à l'événement (scanner, prêt, retour, inscription
publique) → `.bouton`/`.bouton-principal`. Si l'écran est un formulaire admin
dense ou une action secondaire dans une liste → `.bouton-filtrer`.

## 4. Champ de formulaire — `.champ`

```html
<div class="champ">
  <label for="nom">Nom du tournoi *</label>
  <input type="text" id="nom" name="nom">
</div>
<!-- forme alternative équivalente, label enveloppant : -->
<label class="champ">Jour <input type="text" name="libelle_jour"></label>
```

Les deux formes (`div` + `label for=`, ou `label` enveloppant direct) sont
**visuellement identiques** (le CSS cible `.champ input/select/textarea`, peu
importe si `.champ` est porté par un `div` ou un `label`) — aucune des deux
n'est à corriger, choisir celle qui simplifie le gabarit du moment.

Cases à cocher/radio isolées : `.case` (`<label class="case"><input
type="checkbox">Texte</label>`), pas `.champ`.

**Groupe de cases repliable** — `_cases_categories.html` (macro
`cases_categories`), pour les catégories de jeu : catalogue public, écran
« Rechercher un jeu » de l'administration, éditeur de fiche, « Créer un jeu ». Un `<details class="recherche bloc-categories">`
dont le résumé dit le nombre coché (« Catégories (2) », « cochées » ajouté
pour les lecteurs d'écran), un `<fieldset class="champ-groupe">` à légende
masquée, une grille `.cases-categories` de `.case.case-categorie` : deux
colonnes dès 375 px, une seule plutôt que de déborder, coupure des noms longs
en fin de syllabe, cible de 36 px de haut au moins (case et libellé
ensemble). Aucun JavaScript. Le paramètre `valeur` dit ce que la case envoie :
la clé au catalogue, le nom dans l'éditeur.

**Hors périmètre volontaire** : les champs insérés dans un tableau dense
(scores par ronde, marges d'impression d'étiquettes, saisie inline de
rangement) n'utilisent pas `.champ` — legitimate, ce ne sont pas des champs de
formulaire autonomes mais des cellules de données ; les styliser comme
`.champ` (colonne, label au-dessus) casserait la lecture en ligne du tableau.

## 5. Lien simple — `.lien`

```html
<a class="lien" href="/catalogue">Retour au catalogue</a>
```

Texte bleu, pas de cadre. Pour une navigation secondaire (retour, annuler,
lien vers l'aide) — jamais un `.bouton` plein cadre pour un simple retour en
arrière (voir correctif du § 6, `module_desactive.html`).

## 6. Carte — `.carte`

```html
<section class="carte">...</section>
```

Conteneur blanc, bord arrondi 12px, padding 20px. **Déjà le composant le plus
unifié du site** : quasiment chaque gabarit (prêt, catalogue, tournois,
planning, admin) enveloppe son contenu dans une ou plusieurs `.carte`. Rien à
changer ici.

## 7. Message de résultat — `.resultat` + variantes

```html
<div class="resultat resultat-ok">...</div>       <!-- succès (vert) -->
<div class="resultat resultat-info">...</div>     <!-- information (bleu) -->
<div class="resultat resultat-attention">...</div> <!-- avertissement (orange) -->
```

Autre composant déjà **totalement unifié** : utilisé dans la quasi-totalité
des gabarits (~30), du prêt à l'admin en passant par tournois/planning. À
préserver tel quel.

## 8. Pastille compacte — `.badge`

```html
<span class="badge badge-dispo">Disponible</span>
<span class="badge badge-ok">Ok</span>
```

Pour un état court dans un contexte dense (liste, cellule de tableau) où
`.resultat` serait disproportionné (padding 20px prévu pour un écran
prêt/retour). Distinction déjà tranchée lors du correctif « retour terrain
iPhone 13 mini » (voir CLAUDE.md) : `.resultat` = écran de résultat d'action,
`.badge` = état affiché en flux.

## 9. Tableau de données — `.detail` **et** `.admin-table`

Ces deux classes définissent en réalité **le même composant** (tableau dense,
100% de largeur, cellules avec bordure basse) — apparues à des moments
différents du projet (`.detail` pour les stats/tournois, `.admin-table`
ajouté plus tard pour l'admin, avec en prime le correctif anti-débordement
mobile `word-break`/`vertical-align` de la session « retour terrain iPhone 13
mini »). C'est exactement le cas de figure que cet inventaire combat : deux noms pour un
seul besoin, par juxtaposition de sessions. **Retouche appliquée cette
session** : les deux classes partagent maintenant les mêmes règles CSS
(y compris le correctif mobile, qui manquait à `.detail`) — voir
`app/static/css/style.css`. Pas de renommage des gabarits (`.detail` reste
utilisé tel quel dans stats/tournois, `.admin-table` en admin) : le nom
importe peu, le rendu et le comportement mobile sont désormais identiques.

### Variante en cartes — `.admin-table--cartes` (lot agora-5)

**Opt-in, jamais par défaut.** Sous 640 px, cette variante transforme chaque
ligne en **carte empilée** : la première cellule (`.cartes-titre`) porte le
titre, les suivantes s'empilent avec leur libellé, et la cellule d'action
(`.cartes-action`) pose son bouton **pleine largeur** en bas.

*Pourquoi une variante et pas une retouche du composant* : neuf gabarits
utilisent `.admin-table`, dont huit sont des écrans de bureau qui n'ont pas ce
besoin. Seul le **carnet de maintenance** est consulté au comptoir, sur un
téléphone — d'où la variante posée sur ses deux écrans (bénévole et admin) et
sur eux seuls.

*Pourquoi des cartes et pas un défilement horizontal* : « faire défiler pour
atteindre le bouton » est un mauvais geste sur un écran d'action répétée.
Précédent suivi dans le projet : `.planning-grille`, dont la règle
`@media (max-width: 640px)` transforme déjà une grille en agenda empilé.

Depuis la série admin (arbitrage 4 : cartes sous 640 px pour les listes
d'objets), la variante habille aussi les cinq listes réglables de
l'administration (§ 28). Ajout du lot admin-2, sans toucher aux règles
ci-dessous : au-delà de 640 px, les en-têtes et les badges d'état d'un
tableau en cartes ne se coupent plus en milieu de mot (`white-space:
nowrap`), un repli ouvert élargissant la colonne des actions.

⚠️ **Ne PAS retirer `word-break: break-word` des règles partagées** pour régler
une césure malheureuse : il a été ajouté exprès en correctif anti-débordement
(retour terrain iPhone 13 mini). C'est le symptôme qui l'a rendu visible sur le
carnet — colonne « Action » réduite à quelques dizaines de pixels, « Marquer
traité » coupé une lettre par ligne — pas la cause. La cause est la mise en
page ; une cellule pleine largeur n'a plus rien à couper.

**Accessibilité** : `display: block` sur les éléments de tableau efface la
sémantique de tableau, donc les en-têtes de colonnes ne sont plus annoncés.
Chaque valeur porte alors son libellé dans le document
(`<span class="cartes-libelle">`, masqué sur grand écran où le `<th>` fait le
travail) — et **pas** un `content:` de CSS, qu'un lecteur d'écran n'est pas
tenu de lire et qu'on ne peut pas sélectionner. Un bouton d'action répété d'une
carte à l'autre gagne un complément `.sr-only` qui dit sur quoi il agit.

`.sr-only` (contenu réservé aux lecteurs d'écran) est définie dans
`app/static/css/style.css`. ⚠️ Elle y a été **ajoutée au lot agora-5** : elle
était employée depuis longtemps par `admin_fonctionnalites.html` sans avoir
jamais été écrite, et les quatre libellés d'états s'affichaient donc en toutes
lettres à côté de chaque bouton radio. Depuis le lot admin-3, cet écran n'en
a plus besoin : ses libellés d'état sont visibles (§ 28).

### Tableau de chiffres — `.comptoir-tableau` et `.achats-tableau` (lots bilan-4 et bilan-5)

Deux tableaux de statistiques faits de **nombres et de mots courts** : le
comptoir heure par heure et les jeux dont toutes les boîtes étaient dehors.
Ils lèvent pour eux seuls le `word-break: break-word` des règles partagées,
qui coupait « Pr/êts » à 375 px : on passe à la ligne **entre** les mots,
jamais dedans, et les colonnes de chiffres sont alignées à droite sans
retour à la ligne. Le second tableau ajoute deux règles : le nom du jeu (en
`th scope="row"`) passe à la ligne entre ses mots, et la dernière cellule
pose ses morceaux dans des `span` insécables (« 2h31 », « sam. 15h54 »,
« → 18h25 »), qui passent à la ligne l'un sous l'autre. Mesuré à 375 px :
286 px de tableau dans une carte de 326, sans débordement. Un troisième
tableau du même genre s'ajoute au même sélecteur ; il ne retouche pas
`.detail`.

Le lien vers l'Excel des jamais sortis porte `.lien-cible` : un `.lien` en
`inline-flex` de 44 px de haut, la cible tactile minimale, pour un lien seul
dans sa phrase.

### Tableau à barres — `.gouts-tableau` (lot bilan-6)

Un tableau de chiffres (mêmes règles de coupe que ci-dessus) dont chaque
ligne porte, **sous** le nom du groupe (`th scope="row"`), une barre
proportionnelle à la valeur qui classe : `<span class="gouts-barre"
aria-hidden="true"><span style="width: 42%"></span></span>`. La largeur
vient du service (pourcentage de la plus longue barre du même tableau) ; le
gabarit ne calcule rien.

- **La barre est décorative** : la valeur est écrite dans sa cellule. Elle
  reste visible : `--primaire-lisible`, au moins 3:1 sur le blanc de la
  carte quel que soit le thème (14,85 ; 5,17 ; 18,88 ; 5,57 sur les quatre
  thèmes mesurés), jamais `--primaire-clair`. En couleurs forcées, elle
  prend `CanvasText` (`forced-color-adjust: none`, sinon le fond disparaît).
- **Sous le libellé, à toute largeur** : à 375 px, les trois colonnes de
  chiffres gardent leur place, et rien ne bascule d'une mise en page à
  l'autre.
- **Les lignes hors classement** (`.gouts-hors-classement` : un agrégat
  « Autres », « Non renseigné », un total) viennent en fin de tableau,
  sans barre, libellé en italique.
- Pas de SVG : pour une dizaine de lignes, un graphique à part n'apporte
  rien que le tableau ne dise. Au-delà, voir le § 20.

### Liste de cartes — `.sorties` (lot bilan-1)

Page bénévole « Jeux sortis » (`sortis.html`). Une `<ul class="sorties">` de
`<li class="sortie">`, **cartes sur tous les écrans** : une colonne sur
téléphone, une grille de cartes de 300 px au moins sur grand écran.

*Pourquoi pas `.admin-table--cartes`* : cette variante reste un tableau sur
grand écran, et sur téléphone elle empile des valeurs étiquetées
(« Exemplaire : 0019 »), chacune sur sa ligne. Ici, rien ne se compare en
colonnes, il n'y a pas de bouton d'action, et le **numéro de pochette** doit
sauter aux yeux dans chaque carte : il occupe une colonne à droite
(`.sortie-pochette`), à côté du nom, du code et de la durée. C'est aussi une
vraie liste, annoncée comme telle par un lecteur d'écran, au lieu d'un tableau
dont `display: block` efface la sémantique.

- `.sortie-nom` — nom du jeu, toute la largeur restante : il passe à la ligne
  entre deux mots, jamais au milieu (`overflow-wrap: break-word` ne coupe
  qu'un mot plus long que la carte).
- `.sortie-pochette` — « pochette » puis le numéro en gros (`--texte`, pas
  `--primaire` : § 16 réserve la couleur d'identité au numéro qui ne bouge
  pas). Variante `--tournoi` : le mot de la sortie sans pochette à la place,
  « tournoi » ou « démo » (lot comptoir-3) — c'est le texte qui distingue
  les deux, la classe est la même.
- `.sortie-detail` — code de la boîte, heure de sortie, durée.
- `.sortie--longue` + `.sortie-repere` — longue sortie : bord gauche épais en
  `--orange` **et** la mention « Longue sortie » en toutes lettres, jamais la
  couleur seule.

Tableau de la grille planning bénévole : `.pl-grille` (préfixe `pl-*`) reste
**volontairement séparé** — grille éditable avec cases colorées par état,
besoin réellement différent d'un tableau de lecture. Round robin :
`.detail.rr-table` (tableau `.detail` standard + classes `.rr-*` pour les
couleurs V/N/D) — déjà une bonne réutilisation, pas d'écart.

## 10. Écarts corrigés cette session

- **Boutons `.bouton` sans variante** (`planning_case.html`, `planning_admin.html`,
  `planning_collecte.html`, `planning_gerer.html` ×4, `planning_creneau.html`) :
  `.bouton` seul n'a pas de couleur de fond (seules `.bouton-principal`/
  `.bouton-secondaire` en définissent une) — ces boutons s'affichaient donc
  avec le gris par défaut du navigateur et un texte **blanc forcé par le CSS**,
  peu ou pas lisible selon le navigateur. Corrigé en ajoutant
  `bouton-principal` (ce sont toutes des actions principales de leur écran).
- **`module_desactive.html`** : lien de retour en `<a class="bouton">` (même
  défaut que ci-dessus) alors que les pages sœurs du même type
  (`acces_refuse.html`, `erreur.html`) utilisent `.lien` pour ce genre de
  navigation de secours. Aligné sur `.lien`.
- **`admin_fonctionnalites.html`** : le bouton « Enregistrer », désactivé tant
  qu'aucun changement n'est fait, utilisait un style inline
  (`style="background:#9e9e9e"`) + une classe ajoutée en JS à l'activation —
  solution ad hoc faute de règle générique pour un bouton désactivé. Ajout
  d'une règle `.bouton:disabled` générique (grisée, curseur `not-allowed`) ;
  le gabarit revient à `.bouton.bouton-principal` posé une fois pour toutes,
  le JS ne fait plus que lever l'attribut `disabled`.
  Depuis le lot admin-3, le bouton n'est plus désactivé du tout et le script
  a disparu : sans JavaScript, il restait inutilisable (§ 28, « Accès et
  état »).
- **`.detail`/`.admin-table`** : voir § 9 ci-dessus.

## 11. Écarts identifiés mais non traités (hors périmètre de cette session)

- ~~Pas de variante « danger »~~ : ajoutée (`.bouton-danger`, § 2 quinquies),
  tranché par Simon le 2026-12-04 pendant la série admin.
- **Aide contextuelle repliée** (`.aide-inline`) : périmètre distinct, non
  traité ici.

## 12. Liens d'aide — convention de libellé

Les liens vers les
pages d'aide n'avaient aucune convention : on relevait « ❓ Aide », « Aide »,
« aide », « Aide — comment organiser un tournoi », « Voir l'aide complète du
planning », « ❓ Aide — rangement des boîtes ». Chaque module avait inventé la
sienne au moment où il a été écrit.

**Deux formes, et deux seulement :**

```html
<!-- 1. NAVIGATION vers une page d'aide (pied de carte, barre de liens) -->
<a class="lien" href="/tournoi/aide">❓ Aide</a>

<!-- 2. SORTIE d'un bloc .aide-inline, vers l'aide complète du sujet -->
<a class="lien" href="/admin/aide#probleme-jeton">Voir l'aide complète — accès bénévole</a>
```

Le sujet de la seconde forme est **le domaine, pas la page** : « — tournois »,
« — planning bénévole », « — accès bénévole ». Il répond à « l'aide complète
de quoi ? », ce que « Voir l'aide complète » seul ne dit pas quand plusieurs
pages d'aide coexistent.

**Trois exceptions, par décision et non par oubli** (le test garde-fou
`tests/test_routes.py::test_convention_des_libelles_de_liens_daide` les
exclut explicitement, avec leur raison) :

- **Le menu de navigation** (`_menu.html`, entrées dans `app/menu.py`) :
  chaque entrée y est une icône muette et un mot (« 📷 Scanner »,
  « ❓ Aide »), rendus séparément ; le libellé vient de la structure Python,
  pas du gabarit. La cohérence interne du menu prime (§ 27).
- **`aide.html`**, le hub : ses liens sont volontairement descriptifs
  (« Organiser un tournoi », « Ranger les boîtes ») — le rôle d'un index est
  de dire ce qu'on trouve derrière chaque lien, pas de répéter « Aide ».
- **`apropos.html`** : les libellés y sont des mots au fil d'une phrase, pas
  des liens de navigation.

Le composant `.aide-inline` lui-même (accordéon `<details>` d'aide
contextuelle) n'est pas décrit dans ce document — voir
`app/static/css/style.css`. Cette
section ne porte que sur le **libellé des liens**.

## 13. Code personnel — `.code-personnel`

```html
<p class="code-personnel">{{ code }}</p>
```

Pour un code que
la personne doit noter ou recopier à la main (code de désinscription tournoi,
code de modification planning) : chasse fixe (`ui-monospace`) + espacement des
caractères, qui lève l'ambiguïté 0/O et 1/l — exactement ce que demande un
code recopié à la main. Remplace deux traitements qui n'avaient aucun rapport
pour un même besoin : `.pochette-num` était **détournée** côté tournoi (cette
classe désigne le numéro de pochette et lui seul,
voir `docs/vocabulaire.md` — un détournement qui aurait piégé quiconque
retoucherait un jour le style des numéros de pochette) ; `.pl-code`, plus
petite, faisait déjà l'essentiel du travail côté planning mais son préfixe
`pl-` la réservait au seul module planning. Structure commune des deux pages
qui l'utilisent : titre → code → bouton copier → phrase disant à quoi il sert
→ « et si je le perds ? » → liens d'action.

Composant distinct de `.pochette-num`, qui reste réservée à son objet
d'origine (numéro de pochette sur `/pret`) — et de `.rangement-valeur`, pensée
pour un texte parfois long (nom d'étagère) plutôt qu'un code court à chasse
fixe.

## 14. Titre d'onglet — convention unique

Trois conventions
coexistaient (`Sujet — {{ nom_association }}`, `Administration — Sujet` **et**
`Sujet — Administration` dans le même module, ou ni l'un ni l'autre) : 39
gabarits sur 55 ne portaient même pas `{{ nom_association }}`.

**Convention unique, du plus spécifique au plus général :**

```
{% block titre %}<Sujet spécifique> — <Module> — {{ nom_association }}{% endblock %}
```

Le `<Module>` est **omis** quand il n'apporte rien :

- la page EST le module (sa propre page d'accueil) : `Catalogue — LudoteX`,
  `Statistiques — LudoteX`, `Tournois — LudoteX`, `Planning — LudoteX` ;
- la page est un point d'entrée générique sans rapport avec un module
  particulier : `Aide — LudoteX`, `À propos — LudoteX`, l'accueil
  (`{{ nom_association }}` seul) ;
- le sujet contient déjà l'information (`Mon planning — LudoteX` : « planning »
  est déjà dans le sujet, ajouter « — Planning — » serait redondant).

Sinon, le module apparaît explicitement : `Scores — Coup de cœur — Tournois —
LudoteX`, `Mes disponibilités — Planning — LudoteX`, `Supervision —
Administration — LudoteX`. Le module utilise le nom court du bandeau/menu
(« Tournois », « Planning »), pas le nom long des libellés de titre `<h1>`
(« Planning bénévole ») — ce ne sont pas la même chose : le `<h1>` s'adresse
au lecteur de la page, le titre d'onglet sert à distinguer des onglets entre
eux.

**Exception assumée** : `live.html` n'étend pas `base.html` — c'est une page
autonome pensée pour un projecteur/TV, avec son propre `<title>{{ data.titre
}} — Tableau de bord</title>`. `data.titre` est réglable en admin
(`/admin/ecran-salle` ; à défaut, cascade sur le nom de l'événement puis sur
celui de l'association — voir `live.titre_defaut`) : lui ajouter
inconditionnellement `— {{ nom_association }}` doublonnerait le nom par
défaut et braderait la personnalisation admin. Laissé tel quel, décision
prise dans la fiche elle-même.

Garde-fou : `tests/test_routes.py::test_d1_titre_onglet_se_termine_par_nom_association`
(paramétré sur les routes principales de chaque famille) et
`test_d1_titre_onglet_tournoi_et_planning_avec_objet` (pages qui exigent un
tournoi/événement existant).

---

## 15. Rappel du nom de l'événement — `.rappel-evenement`

Le nom de l'édition en cours (« Festival du Jeu 2026 »), réglé depuis
`/admin/evenement`, est rappelé sur quatre surfaces publiques : la page
d'accueil, `/programme`, `/tournois` et la page publique d'un tournoi.

```html
{% set evenement = nom_evenement() %}
{% if evenement %}<p class="rappel-evenement">{{ evenement }}</p>{% endif %}
```

**Trois règles.**

1. **Toujours sous un `<h1>`, jamais à sa place.** C'est un rappel de contexte,
   pas le sujet de la page : le `<h1>` reste « Tournois », « Programme du
   week-end », le nom du tournoi. La classe est volontairement plus discrète
   qu'un titre et plus lisible que `.stats-note` (réservée aux notes
   explicatives de bas de champ).
2. **Toujours conditionné.** `nom_evenement()` vaut `None` tant que le réglage
   n'a pas été renseigné : sans le `{% if %}`, la page afficherait un rappel
   vide. Règle « ne jamais afficher une valeur absente », déjà appliquée au
   rangement et à l'annonce de l'écran de salle.
3. **Ne pas confondre avec `nom_association`.** Le nom de l'association vient
   du `.env` et ne change pas d'une édition à l'autre ; le nom de l'événement
   se règle en administration et change chaque année.

**Où il n'apparaît PAS**, et pourquoi : sur `/live`, il passe par la cascade du
titre (`live.titre_defaut`) et non par une ligne à lui — la refonte du 06/08 a
rendu cette hauteur au contenu utile. Sur les écrans bénévole et
d'administration, il n'apporte rien : les personnes qui les utilisent savent
quel événement elles préparent.

---

## 16. Trois variantes de `.pochette-num` — règle de choix

Le grand numéro de pochette affiché sur `/pret/<id>` parle par la couleur,
sans texte à lire de loin. Trois variantes, trois gestes différents :

```html
<p class="pochette-num">7</p>              <!-- vert  : DÉPOSEZ la PI ici -->
<p class="pochette-num pochette-num--retour">7</p>     <!-- bleu   : RÉCUPÉREZ la PI ici -->
<p class="pochette-num pochette-num--transfert">7</p>  <!-- identité : NE TOUCHEZ PAS à la pochette -->
```

Ajoutée par le **transfert de pochette**
(`docs/conception-transfert-pochette.md` §8) : rendre une boîte et en prêter
une autre sans faire ressortir la pièce d'identité de son casier. Réutiliser
le vert ou le bleu aurait fait faire au bénévole le geste exact que la
fonctionnalité supprime — d'où une troisième couleur, celle d'identité du site
(`--primaire`, déjà `.bouton-filtrer`, `theme-color`), qui ne porte par
ailleurs aucun sens de dépôt/retrait sur cet écran. Le numéro est écrit en
`--primaire-lisible` (§ 18) : la même couleur, assombrie si elle est trop pâle
pour se lire sur le vert pâle du résultat — un jaune y devient un olive.

⚠️ **Depuis que cette couleur est réglable** (§ 18), c'est la seule
signification portée par `--primaire`. Une association qui choisirait un vert
ou un bleu proches de ceux du prêt et du retour affaiblirait la distinction —
sans la supprimer, la phrase explicite ci-dessous restant affichée dans tous
les cas. Le jour où cela se produit, la réponse est de donner à cette variante
sa propre couleur de sens, pas de restreindre le réglage.

**Règle de choix** : le vert et le bleu se choisissent déjà tout seuls (prêt
vs retour). La couleur d'identité ne s'utilise QUE quand le numéro affiché correspond à
une pochette qui ne bouge pas — à ce jour, uniquement l'écran de résultat du
transfert (`pret.html`, `resultat.type == "transfert"`). Toujours accompagné
d'une phrase explicite (« La pièce d'identité reste en place — ne touchez pas
à la pochette. »), jamais de la seule couleur : un bénévole qui découvre
l'écran pour la première fois ne connaît pas encore le code couleur.

---

## 17. Largeur de page — `.contenu` (540 px) ou `.contenu-large`

`.contenu` est plafonné à **540 px** dans `style.css` : le site est
mobile-first, et une colonne de texte étroite se lit mieux. Ce plafond étant
GLOBAL, il s'applique aussi sur un écran d'ordinateur — c'est la cause qu'on
a déjà diagnostiquée six fois (grille du planning, `/stats`, arbre et rondes
de tournoi, tableau de bord admin, « Ranger les jeux »), toujours pour la
même raison et toujours avec le même remède :

```jinja
{% block conteneur_extra %}contenu-large{% endblock %}
```

**Règle de choix.** Poser `contenu-large` dès qu'une page contient l'une de
ces trois choses :

1. un **tableau de données** (`.detail` / `.admin-table`) de plus de trois
   colonnes ;
2. une **grille** ou une frise horaire (planning, programme, arbre de
   tournoi) ;
3. une **liste de travail dense** que l'on parcourt du regard plutôt qu'on ne
   lit — une ligne par objet, avec ses actions au bout.

Les autres restent étroites : fiche d'un jeu, écran de prêt, formulaires de
saisie courts, formulaire de collecte du planning.

**Le catalogue** (série grand écran, lot 1) passe en `contenu-large` pour sa
liste de jeux, rangée en **grille** sur ordinateur (critère 3) ; il porte
aussi `page-catalogue`, qui le ramène à la largeur de `.contenu` sous
900 px. Sans elle, `.contenu-large` (`min(1180px, 96vw)`, à toute largeur)
rétrécirait la page d'un téléphone (360 px au lieu de 375) et étalerait la
liste d'une tablette. Mesuré : à 375, 640, 768 et 899 px, la page est
identique au pixel près à celle d'avant. Au-dessus de 900 px, les champs du
panneau de recherche et les dernières acquisitions gardent 30 rem.

**Une seule grille de jeux** : la liste du catalogue et celle de « Rechercher
un jeu » (`/admin/jeux`) portent toutes deux `.catalogue-grille` à côté de
`.catalogue-liste` (section 3d de `style.css`). À partir de 900 px — le seuil
des grilles de mise en page (3a à 3e), et non celui du menu (1 024 px) —,
autant de colonnes de 20 rem au moins que la largeur en tient : le badge le
plus large (« 12 / 12 dispo ») et 9 noms sur 10 d'un catalogue réel tiennent
sur une ligne. L'ordre de lecture est celui du HTML, ligne par ligne ; la
liste vide couvre toute la ligne. `.catalogue-liste` seule reste une liste
simple (accueil, tournois, palmarès) : ne pas y poser la grille.

**Le scanner** (série grand écran, lot 5) suit le même remède avec
`page-comptoir`, à son propre seuil de 1 024 px : voir § 32. **L'accueil**
(lot accueil-2), avec `page-accueil`, au même seuil : voir § 33.

**Décision Simon du 2026-08-10** — cinq écrans passent en `contenu-large` :
`/tournoi/<id>/gerer` et `/tournois` (listes de travail, critère 3),
`/admin/jeton` (tableau des appareils, critère 1), `/admin/evenement` et
`/aide`. Ces deux derniers sont des **exceptions assumées** à la règle
ci-dessus : ce sont un formulaire court et une page de lecture, que le
critère de largeur n'aurait pas retenus. Ils ont été élargis sur demande, la
lecture à 540 px sur un grand écran ayant été jugée trop contrainte à
l'usage. Si d'autres pages de lecture suivent un jour, c'est le plafond
global qu'il faudra rediscuter, pas la liste des exceptions.

---

## 18. Couleur de thème — sept variables, une seule saisie

L'association qui déploie LudoteX règle **une** couleur depuis
`/admin/identite`. Les sept variables du `:root` en découlent :

| Variable | Rôle | Peut porter du texte ? |
|---|---|---|
| `--primaire` | **fond seulement** : bandeau, bouton compact | oui, avec `--primaire-texte` |
| `--primaire-survol` | survol du bouton compact | oui (même texte) |
| `--primaire-clair` | **décoratif seulement** : bordure de survol d'une carte (plus jamais les barres d'un graphique, § 20) | **non** |
| `--primaire-fond` | aplats teintés (puces de filtre) | oui, avec `--primaire-lisible` |
| `--primaire-fond-leger` | aplats les plus pâles (aide en ligne, cartes de chiffres) | oui, avec `--texte` ou `--gris` |
| `--primaire-texte` | texte posé sur `--primaire` — **noir ou blanc, calculé** ; contour de focus sur le bandeau | — |
| `--primaire-lisible` | la couleur **comme texte ou contour sur fond clair** : indicateurs de focus, chiffres, puces, aide en ligne, numéro de pochette du transfert — **calculée** | c'est elle, le texte |

**Règle de dérivation** (implémentée dans `app/services.py`, section « Identité
de l'ASSOCIATION » ; `nuances_theme`) : conversion en HSL, **teinte et
saturation conservées**, luminosité imposée.

| Nuance | Luminosité | Saturation |
|---|---|---|
| `survol` | ± 12 points (− au-dessus de 50 %, voir plus bas) | inchangée |
| `clair` | 62 % | + 10 points |
| `fond` | 94 % | + 25 points |
| `fond_leger` | 97 % | + 25 points |
| `lisible` | la couleur elle-même si elle atteint 4,5:1 sur tous les fonds clairs, sinon descendue par pas de 0,5 point jusqu'à les atteindre | inchangée |

Six décisions à ne pas défaire :

1. **Pas de mélange vers le blanc.** Il vire au gris et perd la teinte — sur
   l'anthracite `#2a2724`, le fond clair tombait sur `#efeeec` au lieu de
   `#f5f0eb`. Le supplément de saturation des aplats a la même raison d'être :
   sans lui, une couleur peu saturée ne se voit plus nulle part ailleurs que
   sur le bandeau.
2. **`--primaire-clair` ne porte jamais d'information.** À 62 % de luminosité,
   son contraste sur blanc tourne autour de 2,5:1, en dessous des 3:1 exigés
   d'un élément graphique porteur de sens (et loin des 4,5:1 d'un texte). C'est
   pour cela que les indicateurs de focus utilisent `--primaire-lisible`, et que les
   barres des graphiques ne la prennent jamais (§ 20).
3. **`--primaire-texte` n'est jamais un choix de l'utilisateur.** Noir ou
   blanc, celui des deux qui contraste le mieux au sens WCAG. Le pire cas de
   cette règle vaut 4,58:1 : aucune couleur saisie ne peut rendre le bandeau
   illisible. Ajouter un champ « couleur du texte » romprait cette garantie.
4. **Le survol s'inverse au-dessus de 50 % de luminosité.** Ajouter 12 points à
   une couleur déjà très claire donnerait du blanc pur, et le bouton
   disparaîtrait au survol sur une page blanche. C'est l'ÉCART qui compte, pas
   son sens. Le sens s'inverse aussi quand le sens habituel ferait passer le
   texte du bouton sous 4,5:1 (un bleu moyen sous texte blanc tombait à 4,2:1).
5. **`--primaire` nue ne sert jamais de texte ni de contour sur fond clair.**
   Pour un thème pâle, elle y tombait à 1,2:1 — numéro de pochette du
   transfert compris. Partout où elle serait un texte, c'est
   `--primaire-lisible` (`couleur_lisible_sur_clair`), qui complète
   `couleur_texte_sur` sans la remplacer. Un test refuse toute déclaration
   `color`, `border` ou `outline` en `var(--primaire)` (`tests/test_contrastes.py`).
6. **Sur une surface colorée, le contour de focus prend la couleur du texte de
   cette surface** (`--primaire-texte` sur le bandeau, blanc sur le bandeau du
   mode rangement). De la couleur même du fond, il était invisible.

**Le calcul est fait en Python, jamais en CSS.** Ni `color-mix()`, ni les
fonctions de couleur récentes : sur un téléphone qui ne les connaît pas, le
thème perdrait ses nuances sans que personne le sache. Le serveur envoie sept
valeurs hexadécimales dans un `<style>` en ligne de `base.html`, alimenté par
le context processor d'`app/templating.py`.

**Tant qu'aucune couleur n'est réglée, RIEN n'est injecté** : le `:root` de
`style.css` fait foi, et le fichier reste en cache. Le thème par défaut
(anthracite chaud `#2a2724`) est donc écrit à deux endroits — le `:root` et
`services.COULEUR_ASSOCIATION_DEFAUT`, dont le `<meta name="theme-color">` a
besoin puisqu'un attribut ne peut pas porter une variable CSS. Un test
(`tests/test_theme.py`) compare les deux valeurs : elles ne peuvent pas
diverger en silence.

**Ce qui ne suit PAS le thème, et ne doit pas le suivre** : le bleu des liens
(`--bleu`, `#1967d2` : 4,68:1 sur le bleu pâle de `.resultat-info`, là où
l'ancien `#1a73e8` n'atteignait que 3,93:1), le vert / rouge / orange
sémantiques, l'orange du mode formation,
le bleu du mode rangement et le violet des blocs « programme » du planning. Ce
sont des significations, pas une identité : elles doivent rester les mêmes
quelle que soit la couleur choisie.

**La dérivation vaut aussi pour les exports PDF (lot 3c).** `app/exports.py`
(statistiques, carnet de maintenance) et `app/planning/exports.py`
(planning bénévole) dessinaient leurs tableaux en violet `#4a148c` codé en
dur, dans SIX endroits au total, répartis dans ces deux fichiers — les mêmes
règles s'y appliquent désormais :

- deux couleurs suffisent : le fond d'en-tête (`couleur`, la couleur
  d'identité elle-même) et le fond des lignes alternées (sa nuance « fond »,
  `nuances_theme(couleur)["fond"]`) ;
- la couleur du texte d'en-tête suit la luminance (`couleur_texte_sur`),
  jamais `colors.white` en dur — sinon un en-tête devient illisible sur une
  couleur d'identité claire ;
- **aucune fonction d'export n'ouvre de connexion.** `construire_pdf` et
  `signalements_pdf` reçoivent la couleur en PARAMÈTRE (défaut explicite :
  l'anthracite), lue et transmise par la ROUTE — pour `app/planning/exports.py`
  ce n'est pas un confort mais un invariant : le module planning ne doit
  jamais ouvrir la base de prêt ;
- les exports **Excel** n'ont toujours AUCUNE couleur (seulement du gras) et
  n'en reçoivent pas : un classeur se retravaille, il n'a pas à porter une
  charte.

**Les étiquettes QR, elles, ne suivent JAMAIS la couleur** — elles restent en
noir et blanc, y compris le logo (voir `app.etiquettes.charger_logo`) :
imprimées à plusieurs centaines d'exemplaires, la couleur y coûte de l'encre
sans rien apporter, et le contraste du QR prime sur la décoration.

## 19. Composants employés mais longtemps absents de l'inventaire

Relevés au lot 15 (pré-production) en comparant les classes des `<a>`, `<button>`
et `<summary>` des gabarits à ce document : six composants réellement employés,
sans règle écrite. **Le nombre de composants n'est pas une constante de ce
projet** : ce document en compte désormais plus de dix, et `CLAUDE.md` ne cite
plus de chiffre. Avant d'inventer une puce, un lien-action ou un bloc, regarder
d'abord ici.

| Classe | Rôle | Où | Règle d'emploi |
| --- | --- | --- | --- |
| `.chip-filtre` | Puce d'un **filtre actif** : un clic **retire** le filtre. | `catalogue.html`, `_carnet_filtres.html`, `admin_journal.html`, `programme_public.html` | Un `<a>` (jamais un bouton de formulaire) dont l'URL est celle de la page **sans** ce filtre, avec `title="Retirer ce filtre"` et une croix `<span class="croix" aria-hidden="true">✕</span>`. Fond `--primaire-fond`, texte `--primaire-lisible` : elle suit la couleur d'identité. Rangées dans un `.filtres-actifs`. |
| `.chip` + `.chip-wa`, `.chip-mail`, `.chip-sms`, `.chip-discord` | Puces de **partage** du lien d'activation, une couleur par canal. | `admin_jeton.html` seul | Exception assumée à la règle « aucune couleur en dur » : ce sont des couleurs de **marque** (WhatsApp, Discord…), reconnues d'un coup d'œil, pas de la couleur d'identité. Ne pas les réutiliser pour autre chose que le partage. |
| `.lien-bouton` | Une **action locale sans envoi** (« Tout cocher », « Tout décocher »), qui s'écrit comme un lien. | `admin_etiquettes.html`, `admin_rangement_ranger.html` | Un `<button type="button">` (il ne soumet rien) rendu comme un `.lien`. À réserver aux gestes qui n'écrivent rien : un geste qui enregistre est un `.bouton-filtrer` ou un `.bouton`. |
| `.jeu-lien` | Le **lien d'une ligne de liste de jeux** (nom + catégorie). | `catalogue.html`, `accueil.html`, `admin_jeux.html`, `tournoi_liste.html` | Occupe la place disponible (`flex: 1`) à côté d'un `.badge` ; sans soulignement. Le `.jeu-nom` et la `.jeu-categorie` empilent les deux lignes. Dans `.catalogue-grille` (§ 17), un nom sans espace plus large que la carte passe à la ligne. |
| `.bouton-haut` | **Retour en haut** flottant, sur les longues listes. | `catalogue.html`, `programme_public.html` | Se pose **avec** `.bouton-filtrer` (`class="bouton-filtrer bouton-haut"`), vers l'ancre `#haut`. Fixé en bas à droite, au-dessus du contenu (`z-index: 20`). Un par page, et seulement quand la liste dépasse l'écran. |
| `.planning-bloc` (+ `--lance`, `--termine`, `--programme`) | Un **créneau d'agenda** : tournoi ou élément de programme sur la grille du jour. | `accueil.html`, `programme_public.html` | Cliquable quand il mène à une page de détail ; la variante `--programme` n'est **pas** cliquable (pas de page de détail), d'où l'absence de relief au survol. En dessous de 640 px, la grille devient une pile de cartes. |

Restent hors de ce tableau, parce qu'ils ne se réutilisent pas : les classes
propres à la grille d'ajustement du planning (`pl-horaire-lien`,
`pl-case-lien`, `.pl-affecte-geste` ; § 28, lot admin-12), le lien d'évitement `.saut-contenu`, le titre `.bandeau-titre`
et le bouton `.rangement-quitter` du bandeau.

## 20. Graphique dessiné par le serveur — `.graph-*` (lot bilan-4)

Premier graphique de LudoteX : le comptoir heure par heure de `/stats`. Les
lots suivants de la série « bilan » (achats, ce qui plaît) en reprennent les
règles et les classes ; seule la géométrie est propre à chaque graphique.

**Où vit quoi.** Les chiffres et **toutes les positions** se calculent en
Python (`app/comptoir.py` : `heure_par_heure`, puis `geometrie`) ; le
gabarit ne fait que poser les éléments, sans calcul. `comptoir.graduations`
donne des graduations rondes (1, 2 ou 5 × 10ⁿ) depuis 0, réutilisable telle
quelle.

**Forme** (décisions de Simon, maquette `stats-bilan`) :

- SVG en ligne, **sans JS, sans animation**, rendu à sa **taille naturelle**
  (`width` et `height` = le `viewBox`), dans un conteneur `.graph-defile`
  qui défile à l'horizontale. Jamais `width: 100 %` avec un `min-width` : la
  maquette a montré que cela déformait le rapport hauteur/largeur ;
- le conteneur prend le focus : `tabindex="0"`, `role="region"` et un
  `aria-label` qui le nomme — sans quoi on ne le fait pas défiler sans
  souris ;
- le SVG est une image (`role="img"`, `<title>` et `<desc>` reliés par
  `aria-labelledby`) dont la description **renvoie au tableau** des mêmes
  chiffres, replié dessous dans un `<details>` : c'est lui que lit un lecteur
  d'écran ;
- **un seul axe par graphique**, qui part de 0 ; deux grandeurs d'échelles
  différentes font deux graphiques ;
- une bulle par barre et par point : un `<title>` (« sam. 19h : 55
  retours ») ; la zone de survol d'un point est la colonne entière de son
  heure (`.graph-survol`) ;
- des étiquettes directes **seulement** là où elles servent (le pic, au plus
  deux pointes), jamais un nombre sur chaque barre ;
- une légende en texte (`.graph-legende`) dès qu'il y a deux séries, chaque
  série nommée **et** sa forme dite (« plein », « hachuré »).

**Couleurs** — variables du thème seulement, jamais une valeur en dur ;
contrastes mesurés par la formule WCAG dans la page sur quatre thèmes (défaut,
jaune pâle, presque noir, rouge vif : compte rendu du lot bilan-4) :

| Classe | Variable | Pourquoi |
| --- | --- | --- |
| `.graph-prets` (série pleine) | `--primaire-lisible` | garantie à 4,5:1 sur les fonds clairs quel que soit le thème |
| `.graph-retours` (série hachurée) | `--gris`, motif `<pattern>` + contour | fixe, 6,0:1 sur blanc ; la texture distingue les séries sans la couleur (niveaux de gris, impression, daltonisme) |
| `.graph-ligne`, `.graph-point`, `.graph-pic` | `--primaire-lisible`, ligne de 2 px | 3:1 au moins, sur blanc comme sur l'aire |
| `.graph-aire` | `--primaire-fond` | décorative |
| `.graph-axe`, `.graph-jour`, `.graph-etiquette` | `--gris`, `--texte` | du texte, jamais la couleur d'une série |
| `.graph-grille`, `.graph-separation` | `--bord`, `--bord-champ` | discrètes |

**`--primaire-clair` n'y entre jamais** (décoratif, 2,6:1 : § 18). Deux
séries ne se distinguent **jamais par la seule couleur** : sur le thème rouge
vif, prêts et retours sont à 1,09:1 l'un de l'autre, et seule la texture les
sépare. En **couleurs forcées** (`forced-colors: active`), les marques passent
en `CanvasText`, l'aire en `Canvas`, la grille en `GrayText`.

**Dans le bilan PDF** (lot bilan-7b, `exports.graphique_flux`) — le graphique
des prêts et des retours est redessiné avec `reportlab.graphics`, à partir de
la **même géométrie** que la page (`comptoir.geometrie`), mise à l'échelle :
aucun chiffre n'y est recalculé. Mêmes règles, avec ce que l'impression
impose :

- **une seule couleur** pour les deux séries, la nuance `lisible` du thème
  (`nuances_theme`, 4,5:1 sur le blanc pour les quatre thèmes) : prêts en
  barres **pleines**, retours en barres à **contour hachuré** ; ReportLab n'a
  pas de motif de remplissage, les hachures sont des traits à 45° coupés au
  bord de la barre (`_hachures`). En niveaux de gris, la forme seule sépare
  les séries ;
- la grille dans la nuance `clair`, décorative ; la ligne de base dans la
  nuance `lisible` ; le texte en noir par défaut, **jamais sous 8 pt** — une
  étiquette d'heure sur deux (ou sur trois) quand les heures sont trop
  serrées ;
- la légende est un petit dessin suivi du nom de chaque série et de sa forme
  (« Prêts (plein) », « Retours (hachuré) ») ;
- au-delà de `MAX_JOURS` journées, la phrase de la page, pas de graphique.

**Barres empilées — la fréquentation des rendez-vous** (lot soirees-2,
`app/frequentation.py` : `bilan`, puis `geometrie`). Second graphique, même
règles, une forme de plus : **une barre par mois, empilée**, les **déjà
venus** en bas (plein, `.graph-plein`, mêmes valeurs que `.graph-prets`) et
les **premières venues** dessus (hachuré, `.graph-hachuree`, la règle des
retours avec son propre motif `#hachures-premieres` — un id de motif par
graphique). Ensemble, elles font les présents : un seul axe, depuis 0,
graduations de `comptoir.graduations`, réutilisée sans copie. Mesuré : série
pleine 14,85:1 (défaut) et 5,19:1 (thème jaune pâle) sur la carte, hachures
6,05:1 ; entre elles, 2,45:1 puis 1,17:1 — **la texture seule les sépare**,
comme prêts et retours. Un mois sans rendez-vous compté n'a pas de barre (sa
bulle le dit) : jamais une barre à 0 pour « pas encore compté ». Au-delà de
`MAX_MOIS_GRAPHIQUE` mois, la phrase et le tableau. Le PDF
(`exports.graphique_frequentation`) le redessine depuis la même géométrie,
les premières venues en barres blanches à contour hachuré.

## 21. Texte à copier et image à partager — kit de publication (lot soirees-5)

Macros de `app/templates/_kit_publication.html`, script unique
`_kit_script.html` (inclus une fois par page, en bas). Premier emploi : la
section « Publier » d'une fiche de rendez-vous et l'écran « Programme du
mois ».

| Macro / classe | Rôle | Règle d'emploi |
| --- | --- | --- |
| `copiable(ident, libelle, valeur, aide, lignes, bouton)` — `.kit-copiable` | Un texte **modifiable à l'écran** et un bouton « Copier le texte » (ou « Copier le lien »). | La zone (`<textarea>`, ou `<input>` pour `lignes=1`) n'est dans **aucun formulaire** et n'a **pas de `name`** : rien ne revient au serveur. Le bouton est `hidden` sans script (le texte se sélectionne à la main). Succès dans `#<ident>-ok` (`role="status"`), refus dans `#<ident>-refus` (`role="alert"`, le texte est alors sélectionné). Le nom accessible du bouton porte le libellé du champ (`sr-only`). |
| `visuel(ident, url, nom_fichier, alt)` — `.kit-visuel`, `.kit-partager` | L'aperçu d'une image générée et son lien. | Le lien est un vrai `<a download>` (« Télécharger l'image ») ; le script le change en « Partager l'image » seulement si `navigator.canShare({files})` accepte le fichier déjà récupéré. L'`alt` de l'aperçu est le texte alternatif proposé. |
| `formats(...)` — `.kit-formats`, `.kit-format`, `.kit-format--actif` | Un choix exclusif par **liens** (format d'image, mois). | Pas de bouton radio ni de script : chaque choix est une adresse, le choix courant porte `aria-current="true"`, `--primaire-fond` et `--primaire-lisible` ; contour `--bord-champ` sinon. 44 px de haut. |
| `gestes()` — `.kit-gestes` | Les trois gestes dans l'ordre (copier, partager, coller). | Toujours au-dessus du texte : un réseau social ignore le texte d'un partage. |

## 22. Formulaire en groupes — `.fiche-groupe`, `.aide-champ` (lot creneaux-3)

Premier emploi : la fiche courte d'un créneau (`creneau_fiche.html`).

| Classe | Rôle | Règle d'emploi |
| --- | --- | --- |
| `<fieldset class="fiche-groupe">` + `<legend>` | Un groupe de champs d'un long formulaire (« Quoi », « Quand, où »…). | La légende se lit comme un intertitre (`--texte`, gras) ; un filet `--bord` sépare deux groupes, aucun sur le premier. Les `.champ` gardent leur forme. Un groupe de cases à l'intérieur reste un `fieldset.champ-groupe` (§ 4). |
| `<p class="aide-champ" id="<champ>-aide">` | L'aide permanente sous un champ. | Toujours reliée au champ (`aria-describedby`), `--gris` 0,85 rem (6,1:1 sur blanc). Pas `.stats-note`, réservée aux notes de bas de bloc. |
| `<p class="resultat resultat-attention champ-erreur" id="<champ>-erreur">` | Le message d'un champ refusé. | Le champ porte `aria-invalid="true"` et ajoute l'identifiant du message à son `aria-describedby` ; le premier champ fautif seul reçoit `autofocus` (patron de `_champs_jeu.html`). Un bandeau `role="alert"` en tête dit que rien n'est enregistré. |
| `.case-fiche` | Une case seule d'un formulaire (« C'est un tournoi »). | 44 px de haut, case de 1,25 rem. |
| `<details class="recherche fiche-options">` | Les options d'une case (« Options du tournoi »). | `<summary>` natif, sans JS, 44 px de haut ; ouvert à l'affichage quand la case est cochée ou qu'une option est refusée. |

## 23. Aperçu avant import — `.import-liste`, `.import-avertissement` (lot creneaux-4)

Premier emploi : l'aperçu de l'import du programme (`admin_import_apercu.html`).

| Classe | Rôle | Règle d'emploi |
| --- | --- | --- |
| `<ul class="import-liste">` | Les objets qu'un import va créer, modifier ou laisser. | Une liste plutôt qu'un tableau large : elle se lit à 375 px. Le statut est le titre de la section, en toutes lettres. |
| `<del>` / `<ins>` dans `.import-liste` | Ancienne et nouvelle valeur d'un champ. | « avant, » et « après, » en `.sr-only`, flèche `aria-hidden` ; une valeur vide s'écrit « vide ». |
| `<p class="import-avertissement">` | Un point à vérifier qui ne bloque pas. | Commence par **À vérifier :** ; `--orange` (5,9:1 sur blanc). Un refus, lui, est un `.champ-erreur` (§ 22). |
| `<form class="import-apercu">` | Le formulaire qui porte tout l'aperçu. | Le premier bouton (touche Entrée) vérifie, n'importe jamais. Plusieurs actions : `formaction`, jamais `name`/`value` sur un bouton (l'action reste dans l'adresse, sans dépendre du script anti double-appui de `base.html`). |

## 24. Grille par lieu — `.lieux-*`, frise d'un jour — `_frise_jour.html` (lot creneaux-5)

| Classe | Rôle | Règle d'emploi |
| --- | --- | --- |
| `.lieux-defile` | La région qui défile de côté. | `role="region"`, `tabindex="0"`, nommée ; la page ne déborde jamais. Largeur du lieu (`--lieu`) et d'une minute (`--minute`) réglées ici. |
| `.lieux-grille`, `.lieux-nom`, `.lieux-heures` | L'axe et la colonne des lieux (collante, `h3`). | Colonnes et lignes calculées par `app/tournoi/vues.py`, jamais dans le gabarit. |
| `.lieux-bloc--tournoi` / `--programme` / `--brouillon` / `--annule` | Un bloc-lien. | Nature et état en toutes lettres ; plein et trait continu, clair et tirets, pointillés. Jamais d'info-bulle. `.lieux-texte` suit le défilement. |
| `.lieux-occ`, `.lieux-trop` | Tables occupées. | Bénévoles seulement ; « ⚠ » et « trop plein » en plus de l'orange. |
| `.lieux-cible` | Un lien seul sur sa ligne. | 44 px de haut. |

`_frise_jour.html` est la frise verticale d'un jour (`.planning-*`), commune à l'accueil
et à `/programme`.

## 25. Saisie au comptoir — `.inscrits` (lot creneaux-6c)

| Classe | Rôle | Règle d'emploi |
| --- | --- | --- |
| `.inscrits` | Carte d'un écran de saisie répétée. | Le champ (48 px, `autofocus`, relié au message par `aria-describedby`) et son bouton principal (56 px) avant toute liste ; rien de collant. Bandeaux resserrés. |
| `.inscrits-places`, `.inscrits-compte` | Ce qui reste, en grand, puis le détail. | En toutes lettres, jamais par la couleur. |
| `.inscrits-liste`, `.inscrits-gestes` | La liste, un geste par lien de 44 px. | Le nom répété en `.sr-only` dans chaque lien. Un geste qui efface mène à une page de confirmation, sans `confirm()`. |
| `.jeu-tournoi` | Ligne de la liste des tournois. | Badge et liens passent à la ligne à 320 px. |

Une question (« Inscrire quand même ») est un **bouton secondaire** au-dessus du champ, qui garde
le focus et la saisie : la touche Entrée ne confirme jamais à la place du bénévole.

## 26. Préparer la sortie des boîtes — `.preparer-*` (lot creneaux-8)

| Classe | Rôle | Règle d'emploi |
| --- | --- | --- |
| `_preparer.html` | Macros `detail_boites`, `bouton_preparer`, `bloc_gestion`. | Seul domicile du décompte (« 4 boîtes à sortir — 3 disponibles », où, ce qui manque) : scanner et gestion l'importent. |
| `.preparer-encart` | Bloc de la préparation dans la carte du scanner, sous son `h1`. | Jamais une carte au-dessus du `h1` : ses titres de niveau 2 sauteraient un niveau (test d'accessibilité). |
| `.preparer-liste`, `.preparer-gestes` | Propositions du scanner, une ligne par séance. | **Préparer** (principal) et **Pas besoin** (secondaire) côte à côte, 48 px ; passent l'un sous l'autre à 320 px. Une liste courte, jamais un bandeau par séance. |
| `.preparer-compteur` | « 2 / 4 boîtes sorties » du mode en cours. | En chiffres et en mots, `aria-live="polite"`. |
| `.preparer-resultat` | Résultat d'un scan. | `role="status"` pour un succès, `role="alert"` pour un refus ; un refus offre toujours un geste en un tap (**La sortir quand même** en orange, **Ne rien faire** en secondaire). |
| `.preparer-manque` | Ce qui manque (jeu disparu, aucune boîte, pas assez de libres). | Orange sémantique, et le texte le dit : jamais la couleur seule. |
| `.preparer-quitter` | **Arrêter** du bandeau global. | Habit de `.rangement-quitter`, 44 px de haut. |

## 27. Menu de navigation — barre du bas, « Plus » en tuiles, bandeau (lot menu-1)

Un seul domicile pour les entrées : `app/menu.py` (`ENTREES`, `GROUPES` par
public, `BARRE`, `LARGE`). `menu_navigation(request)` calcule la liste visible **une
fois par requête** ; `_menu.html` n'a que des macros qui la parcourent. Pour
ajouter un module au menu : une entrée dans `ENTREES` (libellé, icône, adresse,
condition), sa clé dans le groupe de chaque public qui le voit ; rien à écrire
dans un gabarit. `module_visible` reste l'autorité sur la visibilité.

**Menu du visiteur selon les données (lot agenda-3).** « Programme » n'y
figure que s'il reste une séance publique à venir dans les jours de l'édition
(`vues.seance_publique_a_venir`). Condition spéciale nommée
(`CONDITIONS_SPECIALES`), lue une fois par requête, une ouverture de chaque
base au plus, jamais d'écriture.

**Barre du bénévole hors édition (correctif après la 2.5.0).** Rien à venir et
« Nos rendez-vous » visible : la case « Programme » de sa barre devient « Nos
rendez-vous » (`HORS_EDITION`), « Programme » passant dans « Plus ». Seule
exception à la règle « sans remplaçant », et bornée : elle ne joue que si
« Programme » est au menu ; un module désactivé laisse toujours sa case vide.
Mêmes lectures que pour le visiteur, seulement si « Nos rendez-vous » est
visible ; base en panne, « Programme » reste.

**Lot agenda-3b.** « Programme » mène à la grille par lieu (`/grille`, qui
reconnaît aussi `/programme` comme page courante) et suit la garde de sa
cible (programme OU tournois visible) ; il n'y a plus d'entrée « Grille par
lieu ». « Nos rendez-vous » est dans la barre du visiteur dès que le module
est visible, sous le **libellé court** « Rendez-vous » (`Entree.libelle_court`,
lu par la seule barre ; le bandeau et les tuiles gardent le libellé complet).
Un libellé court reste un mot du libellé complet et la case ne porte pas
d'`aria-label` : son nom accessible est son texte visible (WCAG 2.5.3). Un
« Plus » qui ne rangerait qu'**une** entrée est remplacé par elle, en
dernière case (`Menu.__post_init__`) : quatre cases au plus, `aria-current`
sur la case, plus de repère `.plus-courant`.

| Classe | Rôle | Règle d'emploi |
| --- | --- | --- |
| `.barre` (`<nav aria-label="Menu principal">`) | Barre fixe en bas, **sous 1024 px** (tablette et téléphone tenu en largeur compris). | Quatre cases au plus : trois gestes fréquents (`BARRE`) et « Plus ». Une entrée non visible laisse sa case disparaître **sans remplaçant**. Un « Plus » à une seule entrée laisse place à cette entrée (ce n'est pas un remplaçant : aucune autre case ne bouge). Dans le DOM avant `<main>` ; seul le CSS la pose en bas. Fond blanc, filet `--bord-champ` (3,05:1). Cases de 60 px de haut, hauteur **fixe** (deux lignes de libellé tiennent). Ne s'imprime pas ; s'efface quand un champ de `<main>` a le focus (clavier ouvert). |
| `.barre-case` | Une case : icône muette (`.menu-ico`, `aria-hidden`) puis un mot. | Page courante : `aria-current="page"`, trait de 3 px `--primaire-lisible` en haut **et** fond `--primaire-fond` — jamais la couleur seule. Focus : contour rentré (`outline-offset: -3px`), sans quoi il sort de l'écran. |
| `details.plus` | La case « Plus » : `<details>` natif, **aucun JavaScript**. | Le `<summary>` dit « Plus », puis « Fermer » une fois ouvert (CSS). Il porte `.plus-courant` quand la page courante est dans le panneau (repère visuel ; l'attribut est sur la tuile). Aucun `<button>` dans le menu : le script anti double-appui n'y touche pas. |
| `.plus-panneau` | Le panneau ouvert au-dessus de la barre. | Fond blanc, défile s'il dépasse (`max-height` = écran − barre − 52 px de bandeau). Ne répète pas les entrées de la barre ; un groupe vidé disparaît, intitulé compris. À partir de 640 px, ses tuiles passent en colonnes d'au moins 12 rem (trois à 800 px) : en paysage, deux fois moins de rangées à faire défiler. |
| `.tuiles`, `.tuile` | Les entrées en tuiles par thème (panneau « Plus » ; tuiles du tableau de bord de l'administration, § 28). | Deux colonnes `minmax(0, 1fr)`, ≥ 48 px de haut, contour `--bord-champ` sur **fond blanc** (sur `--primaire-fond` il tomberait à 2,7:1). Page courante : contour de 2 px `--primaire-lisible` **et** fond teinté. Sous 360 px, marges réduites ; un mot trop long se coupe (`hyphens: auto`). |
| `.menu-groupe-titre` | Intitulé d'un groupe (« Au comptoir », « L'événement »…). | **Pas un titre** `<h2>` : il précéderait le `<h1>` de la page dans la navigation par titres d'un lecteur d'écran. La liste qui suit le prend pour nom (`aria-labelledby`). `--gris` sur blanc (6,05:1). |
| `.menu-large` (`<nav aria-label="Menu principal">`) | Le bandeau, **à partir de 1024 px** : les entrées de `LARGE` à plat, puis « Plus ». | Hors du bloc collant : il défile avec la page ; seul le titre reste en haut. Plus d'entrées à plat que la barre (gestes du comptoir pour le bénévole, « Administration » au bureau connecté ; ce que cherche un visiteur en salle), même règle : une entrée non visible disparaît **sans remplaçant**. **Aucun intitulé de groupe à plat** : en petites capitales dans le bandeau, « Au comptoir », « L'événement »… se lisaient comme des liens sans en être. Liens de 36 px de haut, en `--primaire-texte`. Page courante : soulignement de 3 px. Focus en `--primaire-texte`. |
| `details.plus-large` | Le « Plus » du bandeau : même `<details>` natif que `details.plus`, chevron dessiné en bordure (`currentColor`), qui pivote. | Panneau `.plus-large-panneau` calé sur `.menu-large` (et non sur le « Plus ») : sur toute la largeur du bandeau, il ne déborde jamais de l'écran. Tuiles par thème (`.tuiles`, colonnes d'au moins 12 rem) ; les groupes et leurs intitulés ne vivent qu'ici. `.plus-courant` sur le `<summary>` quand la page courante est dedans (soulignement). Un clic ailleurs ou Échap le referment (script de `base.html`, Échap rend le focus au « Plus ») ; sans JavaScript, il se replie en recliquant sur « Plus ». |

Règle de la page courante (`menu._page_courante`) : l'adresse de l'entrée
égale le chemin, ou en est un début suivi de « / » ; l'entrée peut déclarer
d'autres débuts (`aussi` : `/tournoi/12` appartient à « Tournois ») ; le plus
long début l'emporte (`/live/annonce` → « Annonce en salle »). Une fiche de
jeu (`/jeu/…`) et l'accueil ne marquent rien.

`live.html` (écran projeté) n'étend pas `base.html` et n'a pas de menu.

**Seuil de 1024 px** (lot admin-1 ; 640 px auparavant) : de 640 à 1023 px, le
menu à plat s'étalait sur trois à cinq lignes, 172 px sur 375 en paysage
(46 % de l'écran). Le bloc `@media (min-width: 1024px)` qui bascule la barre
et le menu large **fait foi** ; le bandeau latéral du cadre de section (§ 28)
reprend la même valeur, et `tests/test_admin_menu.py` vérifie l'égalité.

Le pied de page (`.pied`, lot menu-2) **ne répète pas le menu** : nom, « À
propos » (sa seule entrée de navigation, en `.lien-cible`, absent si le module
n'est pas visible), licence et version. Sur une page à `.bouton-haut`, il
garde 68 px de marge basse pour ne pas finir sous le bouton.

---

## 28. Cadre de section — l'administration, « Jeux et boîtes », « Tournois et programme », bandeau latéral, fil, tableau de bord (lot admin-1, générique depuis le lot grand-ecran-2)

Une **section** est un ensemble de pages qui partagent une colonne gauche
sur ordinateur. Le mécanisme vit dans `app/sections.py` (`Section`,
`EntreeSection`, `Niveau`, `cadre`) ; chaque section est **déclarée** dans son
module et **inscrite** dans `sections.inscrites()`, seul registre. Une section
donne : son **nom** (obligatoire : `aria-label` du bandeau, distinct de tout
autre), son **accueil** (libellé, icône, adresse), ses entrées et ses groupes,
et, en paramètres, ce que son cadre a en plus : un **fil** et un **lien de
sortie** sous les groupes. Le fil est un libellé (« ← *fil* · *groupe* »
vers l'accueil) ou un `Fil(libellé, adresse, niveau, lieu, aussi)` : un fil
qui mène **hors** de la section nomme la section au lieu du groupe (ou
`lieu`, s'il est donné), et ne paraît que sur les pages des entrées du
niveau donné et au-dessus — plus, pour un visiteur de ce niveau seulement,
sur les pages des entrées listées dans `aussi`. Les gabarits ne
testent jamais le nom d'une section. Chaque entrée : libellé, icône,
adresse, débuts `aussi` (fiches et sous-pages), marque `ordinateur`,
**niveau**, et au besoin `renvoi` et `menu` (plus bas). `cadre_section(request)` calcule le cadre **une fois par requête** ;
`_admin_menu.html` n'a que des macros qui le parcourent.

L'**administration** est la première section : `app/admin_menu.py`
(`SECTION`, `ENTREES`, `GROUPES` en six thèmes, `ACCUEIL` pour le tableau de
bord), fil « Administration », sortie « Se déconnecter ». Ordre des groupes
depuis le lot menu-admin-1 : « Jeux et boîtes » (un seul renvoi,
« Catalogue et outils »), « Rendez-vous » (« Hors événement » avant ; le
groupe qu'ouvre le bureau toute l'année, entrée « Communication » pour le
kit de publication du mois), « L'événement », « Accès et sécurité »,
« Données », « Réglages ». Pour ajouter une
page d'administration : une entrée dans `ENTREES`, sa clé dans un groupe ;
rien à écrire dans son gabarit.

**« Jeux et boîtes »** est la deuxième (lot grand-ecran-3,
`app/section_jeux.py`) : accueil **« Catalogue »** (`/catalogue`), au niveau
**bénévole**. Le bénévole y a l'accueil et **« Au comptoir »** (« Jeux
sortis », « Carnet », « Noter un jeu demandé ») ; le bureau et
l'administrateur, en plus, **« Outils du bureau »** : les sept outils qui
formaient le groupe « Jeux et boîtes » de l'administration (« Rechercher un
jeu », « Créer un jeu », « Étiquettes » 💻, « Rangement », « Carnet de
maintenance », « Catégories de signalement », « Jeux demandés »), dont ce
module est le seul domicile, et le renvoi **« Administration »**. Le
visiteur garde le catalogue sans colonne. Fil `Fil("Administration",
"/admin", niveau=BUREAU)` : « ← Administration · Jeux et boîtes » sur les
outils du bureau seulement, comme avant leur déplacement (le bureau les
ouvre depuis le tableau de bord sur téléphone) ; aucun fil sur les pages du
comptoir ni sur le catalogue. **Sur téléphone** (lot menu-admin-1), la
colonne n'existant qu'à partir de 1024 px, le bas du catalogue montre au
bureau et à l'administrateur le groupe « Outils du bureau » en tuiles
(`.catalogue-outils`, plus bas) ; le bénévole et le visiteur n'y voient rien
de neuf. Pas de lien de sortie. N'y sont pas, à
dessein : les filtres du catalogue (lieu, recherche, « Dernières
acquisitions » sont des paramètres d'une même page ; la page courante se
décide par l'adresse), la fiche d'un exemplaire (`/jeu/…`, comptoir) et le
scanner.

**« Tournois et programme »** est la troisième (lot grand-ecran-4,
`app/section_tournois.py`) : accueil **« Tournois »** (`/tournois`, et
`/tournoi/…` : la fiche d'un tournoi et ses pages de gestion), au niveau
**bénévole**. Le bénévole y a l'accueil, **« Préparer »** (« Nouveau
tournoi », vers la fiche neuve `?tournoi=1` ; « Programme et tournois »,
`/programme/gestion`, et les fiches des séances `/creneaux/<id>/…` ;
« Publier le programme »), **« Pendant l'événement »** (« Ouvrir les tournois
du jour », « Grille par lieu », « Palmarès ») et **« Aide »** (« Aide des
tournois », « Aide du programme » : deux aides, deux libellés). Le bureau et
l'administrateur ont en plus **« Outils du bureau »** : « Importer le
programme » 💻, « Types de séance », « Publics », « Lieux et tables », et le
renvoi « Administration ». « Programme et tournois » et ces quatre réglages
vivaient dans le groupe « L'événement » de l'administration : ce module est
leur seul domicile, l'administration en garde les renvois. Le visiteur garde
ses pages publiques (liste, fiche d'un tournoi, grille, palmarès, aides) sans
colonne. Fil `Fil("Administration", "/admin", niveau=BUREAU,
lieu="L'événement", aussi=("programme",))` : « ← Administration ·
L'événement », le fil d'avant mot pour mot, sur les outils du bureau et,
pour le bureau seulement, sur « Programme et tournois » ; aucun fil pour le
bénévole. N'y sont pas, à dessein : les parties de la liste des tournois
(« En cours », « Brouillons »… : des sections de la page, pas des pages ;
la liste a sa section **« Brouillons (N) »**, à la suite d'« À venir »,
que le visiteur ne voit jamais), la liste publique du programme et la fiche
d'un élément (`/programme`, `/programme/<id>`), l'écran de salle, la tombola,
le planning, et les deux purges du groupe « Données » (« Gagnants des
tournois », « Responsables et consignes »).

**Renvois.** Une entrée `renvoi=True` mène à une page d'**une autre**
section sans la revendiquer : jamais page courante (`aria-current`), jamais
comptée parmi les débuts d'adresse, même onglet (ce n'est pas un lien
`externe`). `problemes()` vérifie qu'elle mène bien à une page d'une autre
section. L'administration garde un seul renvoi vers « Jeux et boîtes »,
« Catalogue et outils » vers son accueil (groupe « Jeux et boîtes », en
tête ; les sept outils en renvois jusqu'au lot menu-admin-1, qui les a
retirés d'un bandeau déjà long : la colonne du catalogue et ses tuiles du
bas de page les portent), et les cinq entrées de « Tournois et programme »
en renvois à leur place (groupe « L'événement ») : sur téléphone, les tuiles
du tableau de bord restent le chemin du bureau vers ces réglages. Un
renvoi de l'administration est au niveau bureau et ne suit jamais le menu,
même quand l'entrée qu'il copie est bénévole (« Programme et tournois »).
Dans l'autre sens, chaque section renvoie au tableau de bord
(« Administration »).

**Niveaux.** Trois, ordonnés : bénévole (jeton) ⊂ bureau ⊂ administrateur
(`Niveau`) ; un visiteur n'en a aucun et ne voit jamais de cadre. Une entrée
s'affiche à partir de son niveau ; **sans niveau précisé, elle reste à
l'administrateur** (refus par défaut, comme les gardes). Le niveau de
l'accueil est celui de la section : en dessous, pas de cadre ; aucune entrée
n'est plus basse que l'accueil. Un groupe sans entrée pour ce niveau est omis.
Le cadre suit les gardes, il ne les remplace pas : une entrée bénévole ne rend
aucune route accessible. Toutes les entrées de l'administration sont au
niveau bureau ou administrateur ; « Jeux et boîtes » et « Tournois et
programme » n'ont aucune entrée administrateur seul. `tests/test_acces_bureau.py` aligne les entrées de
**toutes** les sections sur les gardes : une entrée bénévole mène à une
route que le seul jeton ouvre, une entrée du bureau à une route de
`OUVERTES_AU_BUREAU` (ou à une page bénévole), une entrée administrateur à
une route qui n'y est pas.

**Une page, une section.** Le plus long début d'adresse l'emporte (règle de
la page courante du § 27, `menu._page_courante`, réutilisée telle quelle),
appliqué à **toutes les sections à la fois**. Pas de priorité entre
sections : deux sections qui revendiquent le même début d'adresse sont une
erreur, signalée par `sections.problemes()` et `tests/test_sections.py`.
Pour faire passer une page d'une section à une autre, on **déplace** son
entrée (`/programme/gestion`, de l'administration à « Tournois et
programme », au lot grand-ecran-4).

**Où vit le cadre.** `base.html` le pose de lui-même quand la page appartient
à une section **et** que le niveau du visiteur atteint celui de son accueil.
`/admin` étant le début le plus court, une page `/admin/…` sans entrée propre
se rattache au tableau de bord ; celles des outils de « Jeux et boîtes »
(`/admin/jeux`, `/admin/jeu/…`, `/admin/etiquettes`…) ont un début plus long
dans cette section, et en prennent la colonne ; de même les réglages du
programme (`/admin/creneaux/…`, `/admin/programme-…`) dans « Tournois et
programme ». Aucun gabarit ne le demande. Une page partagée de
l'administration (`/planning/admin`, `/tombola/gestion`) ne prend son cadre
que pour le bureau et l'administrateur ; un bénévole la voit comme avant.
`/programme/gestion` n'en est plus une : elle est dans « Tournois et
programme », colonne comprise pour le bénévole. La connexion n'en a pas.

**Coût.** Une page hors de toute section ne lit rien de plus. Une section
sans entrée bénévole lit le niveau dans les sessions (administrateur en
mémoire, bureau mémorisé par requête) : aucune lecture en base de plus. Le
jeton (base de prêt) n'est lu que sur les pages d'une section **bénévole**,
et seulement si le menu ne l'a pas déjà lu : le cadre reprend le public que
`menu_navigation` a calculé plus haut dans `base.html`. Vérifié par compteur
dans `tests/test_sections.py` (mêmes ouvertures et mêmes instructions SQL,
avec et sans cadre).

**Règles.** L'administration n'est **pas** filtrée par `module_visible` : le
bureau prépare un module avant de l'ouvrir. **Visibilité des entrées
bénévoles** (lot grand-ecran-3) : le cadre ne lit pas les modules ; une
entrée de niveau bénévole qui mène à un module réglable porte la clé de
l'entrée du menu dont elle suit la visibilité (`menu="carnet"`), dont sa
page doit être une page (son adresse ou un début `aussi` : « Aide des
tournois », `/tournoi/aide`, suit « Tournois », début `/tournoi/` ; lot
grand-ecran-4), et le cadre la masque quand le menu la masque — un bénévole ne reçoit pas de lien vers
une page qui lui répondrait 404. Le menu de la requête est déjà calculé et
mémorisé (`base.html` l'appelle avant le cadre) : aucune lecture de plus.
Une entrée du bureau ne suit **jamais** le menu (`problemes()`), même dans
« Jeux et boîtes » : « Carnet de maintenance » reste au bureau quand le
module du carnet est désactivé. Aucun compteur dans les libellés
(une requête sur chaque page) : le nombre de signalements ouverts ne figure que
dans « À traiter ». Aucune donnée saisie dans le cadre. Aucun JavaScript, aucun
`<button>` (le script anti double-appui n'y touche pas), aucune animation.

| Classe | Rôle | Règle d'emploi |
| --- | --- | --- |
| `.adm-cadre` | Enveloppe du bandeau latéral et de `<main>`, pour **toute section** (préfixe `adm-` gardé). | Sous 1024 px, un simple bloc : la page est celle d'avant. À partir de 1024 px, flex centré : bandeau de 15 rem puis le contenu, qui garde sa largeur (`.contenu` 540 px ou `.contenu-large`, § 17) ; mesuré sans débordement à 1024 et 1280 px. Ne s'imprime pas comme cadre (bloc simple à l'impression). |
| `.adm-lateral` (`<nav aria-label="…">`, nom de la section : « Administration », « Jeux et boîtes », « Tournois et programme ») | Bandeau latéral, **à partir de 1024 px** — même seuil que le menu (§ 27). | Avant `<main>` (« Aller au contenu » le saute). L'accueil en tête, les groupes, le lien de sortie de la section en dernier (administration : « Tableau de bord », six groupes, « Se déconnecter »). **Pas collant** : il défile avec la page (plus de 1 400 px de haut ; collé, il cachait quatre groupes sur six derrière un défilement interne sans barre visible). Fond blanc. Liens de 36 px ; page courante : `aria-current="page"`, fond `--primaire-fond` **et** filet vertical de 4 px `--primaire-lisible` (13,1:1 sur le thème par défaut, 4,53:1 au pire des trois thèmes extrêmes) ; survol `--primaire-fond-leger` souligné. Focus **rentré** (`outline-offset: -3px`) : dehors, il mordrait sur le titre de groupe voisin. Ne s'imprime pas. |
| `.adm-lateral-titre` | Intitulé d'un groupe du bandeau. | **Pas un titre** `<h2>` (même raison qu'au § 27) ; la liste le prend pour nom. Bandeau `--primaire` / `--primaire-texte` (4,5:1 garanti par le thème), 14 px entre groupes, souligné d'un filet horizontal `--primaire-lisible` qui le détache du blanc sur un thème très clair. Jamais confondu avec la page courante (filet vertical, fond clair). |
| `.adm-fil` | « ← *fil* · *groupe* » (« ← Administration · *groupe* »), en tête de `<main>` sur chaque page d'une section qui déclare un fil ; « ← Administration · Jeux et boîtes » sur les outils du bureau de « Jeux et boîtes » ; « ← Administration · L'événement » sur ceux de « Tournois et programme » et, pour le bureau, sur « Programme et tournois ». | Absent du tableau de bord (qui vide le bloc `fil_admin`), et des pages dont l'entrée est sous le niveau du fil (catalogue, pages du comptoir, liste et gestion des tournois), sauf `Fil.aussi` pour un visiteur du niveau du fil. Lien de 44 px de haut, `--bleu` sur le gris de la page (4,82:1). Remplace à terme les « ← Tableau de bord » propres à chaque page, retirés famille par famille. Ne s'imprime pas. |
| `.adm-ordinateur` | Bandeau « Écran fortement conseillé sur ordinateur », sur les pages marquées `ordinateur`. | **Sous 640 px seulement** ; on prévient, on ne bloque rien (arbitrage 5 de la série admin). Habit `.resultat-info`, une phrase sur ce qui reste faisable au téléphone. |
| `.adm-a-traiter` | « À traiter », en tête du tableau de bord : une ligne par sujet, chacune avec son geste (`.bouton-filtrer`, 44 px). | **Absent quand il n'y a rien à traiter.** Sujets : accès bénévole expiré ou bientôt expiré, signalements ouverts, QR éphémères encore nommés (après la clôture seulement : pendant l'événement, un QR nommé est normal). Habit de `.resultat-attention` : `--orange` sur `--orange-clair`, 5,44:1. |
| `.adm-tuiles-accueil` | Tuiles par thème du tableau de bord (`tuiles` de `_admin_menu.html`, classes `.tuiles`/`.tuile` du § 27) ; « Jeux et boîtes » en tête, une tuile « Catalogue et outils » (lot menu-admin-1). | Deux colonnes sur téléphone (carte et tuiles resserrées : les mots ne se coupent pas), colonnes de 12 rem au moins à partir de 640 px, **masquées à partir de 1024 px** (le bandeau latéral porte les mêmes entrées). Aucune page courante. |
| `.catalogue-outils` (avec `.adm-tuiles-accueil`) | Bas du catalogue, bureau et administrateur : le groupe « Outils du bureau » de « Jeux et boîtes » en tuiles (lot menu-admin-1). Même macro `tuiles`, limitée à ce groupe (`titres`, `id` préfixés `cat-outils-g`), titre de section `<h2>` masqué, légende 💻. | Rendu seulement quand le cadre porte ce groupe (niveau bureau au moins) : rien pour le bénévole ni le visiteur. **Masqué à partir de 1024 px** par la règle de `.adm-tuiles-accueil` (la colonne porte les mêmes entrées) ; le serveur ne connaît pas la largeur. Aucune lecture de plus (cadre déjà calculé). Aucune classe ni couleur neuve. |
| `.tuile-pc` | Marque 💻 en coin d'une tuile d'ordinateur. | L'émoji est muet ; le texte « (conseillé sur ordinateur) » est en `.sr-only`. Légende sous les tuiles. `--gris` sur blanc, 6,05:1. |
| `.adm-etat` | « État du serveur » du tableau de bord, en résumé. | Une ligne par bloc (sauvegarde, disque, bases, accès bénévole, annonces affichées s'il y en a, version), l'état **dit en texte** dans une `.badge`. Le détail reste sur `/admin/supervision` (`admin_supervision.html`, qui a absorbé l'ancien fragment au lot admin-3). |
| `.adm-sensible` | Zone des **actions définitives**, en bas du tableau de bord (et de l'accès bénévole, de la fiche d'un jeu, des jeux demandés, des gagnants des tournois, des responsables et consignes). | Cadre et titre `--rouge` (couleur sémantique, 6,54:1). Sélecteur `.carte.adm-sensible` : `.carte`, plus bas dans la feuille, reprenait la bordure grise (1,23:1) jusqu'au lot admin-5. Chaque geste est un lien `.adm-bouton-danger` dont le libellé finit par « … » et qui mène à une page de confirmation. |
| `.adm-bouton-danger` | Lien-bouton d'un geste définitif. | 44 px de haut, texte et contour `--rouge` sur blanc ; survol `--rouge-clair` (5,55:1). Jamais un `<button>` qui agirait sans confirmation. |

**Page de confirmation** (`admin_cloturer.html`, clôture de fin d'événement et
réinitialisation du site de formation) : même motif que les purges
(`admin_palmares_purger.html`) — ce qui va se passer, la case
`confirmation=oui` obligatoire, le bouton rouge (`.bouton-danger`, § 2 quinquies),
« Annuler » vers le tableau de bord. Le `POST` sans la case réaffiche la page avec un message
`role="alert"` : rien n'est fait, rien n'est journalisé. Afficher la page
n'écrit rien. Elle remplace les `confirm()` du tableau de bord.

### Listes réglables — `_liste_reglable.html` (lot admin-2)

Cinq listes de noms que le bureau ajoute, renomme, archive, réordonne et
supprime : types de séance, publics, lieux et tables (base des tournois),
catégories de signalement, emplacements du local (base de prêt). **Un seul
domicile du rendu**, le fragment `_liste_reglable.html`, trois macros :

- `formulaire_ajout(liste, saisie, erreur)` — carte « Ajouter … » **au-dessus**
  de la liste. Un `{% call %}` pose une consigne **sous le champ du nom**
  (reliée par `aria-describedby`) : celle des catégories (« Cette liste est
  lue au comptoir… ») reste à l'endroit exact où l'on ajoute.
- `carte_liste(liste, entrees, saisie, erreur)` — carte « *Intitulé* (N) » et
  son tableau ; une liste vide dit qu'elle l'est, sans tableau sans ligne.
- `tableau(liste, entrees, saisie, erreur)` — `admin-table admin-table--cartes`
  (la variante cartes existante, inchangée) : par ligne, le nom
  (`.cartes-titre`), le nombre de tables (lieux), l'état, l'usage (accord par
  `pluriel`), l'ordre, puis la cellule `.cartes-action`.

`liste` est un **réglage de même forme** pour les cinq (adresse des actions,
adresse de retour, clé, intitulé, libellés d'état accordés, libellés
d'usage, libellé du bouton de modification, colonnes icône et tables), fourni
par la route ; la macro ne teste jamais le nom de la liste. Le titre d'une
page de liste est lu dans le domicile de son entrée : `section_jeux.ENTREES`
pour les catégories de signalement (lot grand-ecran-3),
`section_tournois.ENTREES` pour les types de séance, les publics et les
lieux (lot grand-ecran-4) ; les emplacements du local n'ont pas de page à
eux (ils vivent dans « Rangement ») : le `<h1>` et le menu ne divergent
plus.

| Classe | Rôle | Règle d'emploi |
| --- | --- | --- |
| `.adm-actions` | Conteneur flex des actions d'une ligne. | Une seule action visible ; le reste dans `.adm-plus`. |
| `.adm-plus` (`<details>`) | Repli « Modifier », **natif, sans JS**. | `<summary>` de 44 px, contour `--bord-champ` (3,05:1), fond blanc, texte `--texte` (16,1:1) ; le nom de l'entrée suit en `.sr-only` (« Modifier « Pièce manquante » »). Contenu, dans l'ordre : le formulaire de modification (champs à libellé visible), « Archiver » ou « Réactiver », puis, séparé par un filet, le geste définitif. Sous 640 px, pleine largeur. **Une saisie refusée rend le repli de SA ligne ouvert** (`open`), le champ en `aria-invalid` + `autofocus`, le message `#saisie-erreur` sous le champ : fermé, le repli cacherait l'erreur. |
| `.bouton-lien` (dans `.adm-plus`) | Un geste replié, bouton de formulaire **ou** lien, sous la même forme. | Ligne blanche de 44 px, texte à gauche, contour `--bord-champ`. Dans `li.adm-plus-danger` : texte et contour `--rouge` (6,54:1), survol `--rouge-clair` ; c'est alors un **lien** « Supprimer… » vers la page de confirmation, présent **seulement si l'usage vaut 0** — sinon une phrase dit pourquoi et propose « Archiver ». |
| `.adm-ordre` | Boutons ▲ ▼ d'une ligne. | Cibles de 44 × 44 px, contour `--bord-champ`, **nom accessible porté par `aria-label`** avec le nom de l'entrée (« Monter « Pièce manquante » ») — le `title` seul ne nommait rien de lisible. |
| `.adm-ordre-vide` | Case vide à la place d'un bouton sans effet. | Le premier ne monte pas, le dernier ne descend pas : une case `aria-hidden` de même taille, plutôt qu'un bouton désactivé (annoncé, et réactivé par le script `pageshow` de `base.html`) ou un bouton retiré (les autres se décaleraient). |

Le script anti double-appui de `base.html` s'applique aux boutons d'un repli
ouvert comme ailleurs : le formulaire part, puis la page revient en entier
(redirection), le repli fermé.

**Page de confirmation de suppression** (`admin_supprimer_entree.html`,
**une seule pour les cinq listes**, paramétrée par le même réglage) : même
motif que la clôture et les purges — « Supprimer « *nom* » », ce qui
disparaît, « C'est définitif », rappel qu'« Archiver » suffit pour retirer
sans perdre, la case `confirmation=oui`, le bouton rouge « Supprimer
définitivement » (`.bouton-danger`), « Annuler » vers la liste. `GET …/{id}/supprimer` l'affiche
sans rien écrire ni journaliser ; le `POST` sans la case la réaffiche avec un
message `role="alert"` (rien n'est supprimé, rien n'est journalisé) ; une
entrée introuvable ramène à la liste avec un message ; une entrée devenue
utilisée entre-temps est refusée comme avant.

### Accès et état — défilement, modules à états, confirmation du jeton (lot admin-3)

Cinq pages : accès bénévole, supervision, journal d'activité,
fonctionnalités, mot de passe. Aucune couleur neuve.

| Classe | Rôle | Règle d'emploi |
| --- | --- | --- |
| `.defile-cadre` | Conteneur à défilement horizontal d'une **vraie grille** (arbitrage 4 de la série admin) : le tableau défile dans le cadre, la page ne déborde jamais. | Toujours avec `tabindex="0"`, `role="region"` et un `aria-label` qui dit ce qui défile : atteint au clavier, il défile aux flèches ; contour de focus de `[tabindex]:focus-visible` (`--primaire-lisible`, 3 px). Bord `--bord-champ` (3,05:1). Usages : le journal (`.journal-table`, 46 rem au moins, colonne « Heure » collante sur fond blanc opaque) et, depuis le lot admin-12, la gestion du planning (besoins, une grille par jour). Composant **unique** : `.graph-defile`, `.pl-scroll`, `.rr-scroll`, `.rdv-tableau-defile` et `.lieux-defile` font la même chose sous d'autres noms et pourront le rejoindre. |
| `.texte-coupe` | Texte d'un seul tenant (chemin de fichier) qui se coupe n'importe où. | `overflow-wrap: anywhere`. Sur la supervision, le chemin d'une base faisait déborder la page de 142 px à 375 px. |
| `.fonct-module` (`<fieldset>`) | Un module de `/admin/fonctionnalites` et ses états. | La `<legend>` (`.fonct-nom`) porte le nom du module et nomme le groupe de radios. Sous 640 px, une carte, les états empilés ; au-delà, une grille d'une ligne par module, les quatre états alignés en colonnes de 7 rem d'un module à l'autre (même gabarit pour toutes les lignes). La légende est **flottante** : elle n'est plus la « légende rendue » du cadre et devient une case de la grille ; un navigateur qui ne suivrait pas cette règle la poserait au-dessus de la ligne. Un seul HTML : la bascule est en CSS. |
| `.fonct-etat` | Un état : l'étiquette **entière** est la cible, 44 px au moins, libellé **visible**. | Contour `--bord-champ`, fond blanc ; coché (`:has(input:checked)`) : fond `--primaire-fond`, contour 2 px `--primaire-lisible`, texte gras. Radio de 1,25 rem, `accent-color: --primaire-lisible`. Les `id` (`mod_<module>_<état>`) et `name` ne changent pas : tests et scripts les lisent. |
| `.fonct-etat--refuse` | Un état que le module refuse (`jamais_public`). | Pas une radio : « Visible par tous : impossible » en texte `--gris` (6,05:1), « pour ce module » en `.sr-only`, contour pointillé. |

« Enregistrer » (`#btn-enregistrer`) est **toujours actif** : désactivé par
le HTML puis activé par un script, il restait inutilisable sans JavaScript.
Un enregistrement sans aucun changement n'écrit rien (les défauts des
modules continuent de jouer) et le dit.

**Accès bénévole.** Ordre : le lien d'activation et son partage (puces et
« Copier le lien » à 44 px), « Prolonger sans changer le lien », les
appareils (`.admin-table--cartes`, § 9 ; le formulaire du libellé reste
visible sur la carte, nommé par appareil, la consigne « un poste, jamais une
personne » sous les champs et reliée à chacun), puis la zone `.adm-sensible`
avec l'aide « Quand faut-il réinitialiser ? » et le lien « Réinitialiser le
jeton… » (`.adm-bouton-danger`). Sans jeton, la zone n'existe pas : un lien
vert « Créer le jeton… » en tête mène à la même page de confirmation.

**Page de confirmation du jeton** (`admin_jeton_reinitialiser.html`, `GET
/admin/jeton/reinitialiser`) : même motif que la clôture — ce qui va se
passer (nouveau lien, **tous** les téléphones déconnectés, à rediffuser),
la recommandation (dépanner une personne ou repousser la date : ne pas
réinitialiser), le champ de date facultatif, la case `confirmation=oui`, le
bouton rouge, « Annuler » vers `/admin/jeton`. Premier jeton : « Créer le
jeton », sans téléphones coupés, **bouton vert** (rien de définitif). Le
`POST` sans la case, ou avec une date illisible ou passée, réaffiche cette
page, la date gardée, le message `role="alert"` relié au champ fautif
(`aria-invalid`, focus) : rien n'est écrit, rien n'est journalisé. Le jeton
n'y figure jamais.

### Écran de salle — repli de réglage (lot admin-4)

Une page à actions : le geste du jour en tête, les réglages rarement touchés
le jour même repliés en dessous (décision 5 de la maquette). Sur
`/admin/ecran-salle` : une carte d'en-tête (titre, titre en vigueur, message,
aperçu de l'alerte), puis « Ajouter une annonce » et « Affichées en salle »
(`_liste_annonces.html`, partagé avec la page bénévole, inchangé), puis
« Réglages de l'écran » et ses trois replis. « Effacer » une annonce reste
**immédiat**, sans page de confirmation : c'est un geste urgent, et le
message qui suit nomme l'annonce retirée.

| Classe | Rôle | Règle d'emploi |
| --- | --- | --- |
| `.adm-reglage` (`<details>`) | Un réglage replié, son formulaire **tel quel** dedans (mêmes champs, même route). | Ligne pleine largeur séparée par un filet `--bord`. `<summary>` de 52 px : nom en gras à gauche, état à droite, marque ▾ / ▴ (celle de `.adm-plus`, décorative). **Pas de titre** dans le résumé : le nom n'est pas un `<h3>`, la hiérarchie reste `<h1>` puis `<h2>`. Un troisième habit de repli, distinct de `.adm-plus` (un bouton bordé dans une ligne de liste) et de `.aide-inline` (une aide) : ici, une rubrique de page. |
| `.adm-reglage-etat` | L'état du réglage, **en texte** : « 6 sur 6 », « oui » / « non », « éteinte » ou « 15 à 90 min ». | Lu dans les valeurs déjà fournies au gabarit, aucune requête. Précédé d'un « : » en `.sr-only` pour que le résumé se lise seul (« Alerte avant un tournoi : éteinte »). `--texte` sur blanc, 16,1:1. Dit ce qui est **enregistré**, même quand le formulaire réaffiche une saisie refusée. |

**Un repli ne cache jamais un problème.** Il est rendu ouvert (`open`)
quand son formulaire vient d'être envoyé, succès ou refus : la route le
nomme par le paramètre `ouvrir` de `_page_ecran_salle` (passé
explicitement, pas déduit du texte du message) ; une saisie d'alerte refusée
l'ouvre quoi qu'il arrive. Le repli des panneaux s'ouvre aussi de lui-même
quand un avertissement est en vigueur (case cochée d'un module désactivé,
gagnants masqués, six cases décochées). Rien ne dépend du JavaScript ;
ouvrir ou fermer un repli n'écrit rien.

**Durées rapides** (`.duree-rapide .bouton-filtrer`, employée par cette seule
page, « Utiliser ce texte » compris) : 44 px de haut, filet
`--primaire-lisible` qui détache le bouton de la carte quel que soit le
thème (5,11:1 au pire des thèmes extrêmes ; `--primaire` seule tombait à
1,28:1 sur `#f0e68c`). Un raccourci du champ, qui reste éditable et
envoyé sans JS. Les champs numériques de la page (`.annonce-ajout`,
`.adm-reglage`) font aussi 44 px.

### Fiche d'un jeu — sommaire, règle de page, actions définitives (lot admin-5)

Trois pages et une neuve : la fiche d'un jeu (`/admin/jeu/<référence>`,
`admin_fiche.html`), la confirmation du retrait d'une boîte
(`admin_retirer.html`), celle du rattachement (`admin_rattacher.html`) et
celle de l'effacement des lettres (`admin_lettres_effacer.html`).

**Ordre de la fiche** : l'en-tête (titre, référence, « ← Liste » et « Voir
la fiche publique », sommaire, messages d'après un geste, étiquette périmée,
homonymes) ; « Relier à BoardGameGeek » quand le jeu n'a pas de fiche BGG
(le travail un par un, qui arrive par `#relier-bgg`) ; « Boîtes » et
« ➕ Ajouter un exemplaire », puis une carte par boîte (`#boite-<code>`, où
mènent « Gérer cette boîte » et le retour du retrait) ; « Modifier la
fiche » ; « Prêts et rendez-vous » ; « Lettres de classement » ; la zone
« Actions définitives » **en dernier**. Les ancres venues d'ailleurs
(`#boite-<code>`, `#relier-bgg`, `#modifier`, `#rattacher`, `#vue-commune`,
`#homonymes`) ne changent pas. Le message d'une boîte reste dans sa carte.

| Classe | Rôle | Règle d'emploi |
| --- | --- | --- |
| `.adm-sommaire` (`<nav aria-label="Sur cette page">` et sa `<ul>`) | Sommaire d'une page longue : des liens d'ancre, sous le `<h1>`. | **Ne liste que les sections rendues** sur la page (un jeu relié à BGG n'a pas « BoardGameGeek », un jeu sans lettres pas « Lettres », un jeu sans boîte ni lettre pas « Actions définitives »). Pastilles de 44 px, texte `--texte` sur blanc (16,1:1), contour `--bord-champ` (3,05:1), survol `--primaire-fond-leger` souligné ; focus de la règle globale. Aucun JavaScript. |
| `.page-cibles` (sur `<main>`, par `conteneur_extra`) | **Règle de 44 px à portée de page** : boutons `.bouton-filtrer`, champs `.champ` (hors cases à cocher), champs et listes du rangement, résumé « Catégories » ; sur les étiquettes, champs de mise en page (`.grille-params`), liste du filtre et « Tout cocher » / « Tout décocher » (`.select-actions .lien-bouton`). | Posée sur `<main>` par chaque page d'administration de la série et par les pages bénévoles de gestion (programme, tournois, tombola), jamais par une page publique ; la liste des gabarits qui la portent est tenue par `tests/test_page_cibles.py`. Nom fixé au lot admin-14. Couvre aussi les résumés « Rechercher / filtrer » (`.recherche`) et « ❓ … » (`.aide-inline`), à 44 px par leur remplissage (`display: flex` ôterait le triangle natif). `.bouton-filtrer` et `.champ input` gardent leur hauteur ailleurs (catalogue, pages bénévoles) ; une page qui en veut autant prend la classe plutôt qu'une règle de plus par bloc. Donne aussi aux sections à ancre la marge de la barre collante (`scroll-margin-top: 9rem`). |

**Piège de `.lien-cible`** : un lien dont le texte visible **reprend après**
un nom masqué (`Ouvrir<span class="sr-only"> nom</span> sur
BoardGameGeek`) ne la prend pas — en `inline-flex`, l'espace qui ouvre
« sur » est avalé (« Ouvrirsur BoardGameGeek »). Il prend ses 44 px par son
remplissage (`.candidat-bgg .actions-bgg a`). Un nom masqué **en fin** de
lien (« Retirer… », « Ouvrir / imprimer l'étiquette ») ne pose pas ce
problème.

**Les boîtes.** Chaque carte (`.etiquette-bloc`) garde son ancre. Son
rangement : sur téléphone, l'étiquette (`<label for>`), puis le champ, puis
« Enregistrer » ; à partir de 640 px, le champ et son bouton côte à côte.
Chaque « Enregistrer » dit, en `.sr-only`, l'emplacement et la boîte qu'il
enregistre. « Ouvrir / imprimer l'étiquette » est une cible de 44 px
(`.lien-cible`). **« Retirer… » reste dans la carte de sa boîte** et ne va
pas dans la zone définitive : il vise une boîte précise et il est
réversible (écart voulu à la maquette, qui le plaçait en bas sans dire
quelle boîte). Son nom accessible porte la boîte (« Retirer la boîte 001
du catalogue… »), comme « Remettre en service la boîte 002 ».

**Zone « Actions définitives »** (`.adm-sensible`, même composant que le
tableau de bord) : « Rattacher ces boîtes à un autre jeu » (`#rattacher`,
s'il y a des boîtes ; sa recherche et ses « Choisir … » inchangés, menant à
la confirmation) et « Effacer les lettres de classement » (s'il y en a ;
lien `.adm-bouton-danger` « Effacer les trois lettres… »), chacun sous un
`<h3>`. Sans l'un ni l'autre, la zone n'existe pas. Les boutons
« Rattacher les boîtes de ce jeu à … » de l'encadré des homonymes restent en
tête : c'est l'avertissement qui les appelle, ils mènent à la même
confirmation.

**Confirmation des lettres** (`admin_lettres_effacer.html`, `GET
/admin/jeu/<référence>/lettres/effacer`) : même motif que la suppression
d'une entrée de liste — les lettres en place, ce qui se passe (les trois
disparaissent ensemble ; elles ne se saisissent pas sur la fiche et ne
reviennent qu'avec une prochaine classification ; l'étiquette collée à
réimprimer si ce qui s'imprime change), la case `confirmation=oui`, le
bouton rouge « Effacer les trois lettres », « Annuler » vers `#lettres`.
Afficher la page n'écrit rien et ne se journalise pas ; le `POST` sans la
case la réaffiche avec un message `role="alert"`, rien n'est effacé ni
journalisé ; un jeu sans lettres le dit, sans formulaire ; un jeu inconnu
donne la fiche « Jeu inconnu » (404).

**Rattachement et retrait.** Le bouton final du rattachement est rouge
(`.bouton-danger`) : le jeu vidé est supprimé. Celui du retrait reste vert :
le geste se défait par « Remettre en service ». Sur les deux pages, le retour
à la fiche est une cible de 44 px.

### Liste des jeux, création, étiquettes (lot admin-6)

Les trois pages prennent `.page-cibles` et leur titre dans
`admin_menu.ENTREES` (« Rechercher un jeu », « Créer un jeu »,
« Étiquettes » ; dans `section_jeux.ENTREES` depuis le lot grand-ecran-3) ; le champ de recherche s'intitule « Nom du jeu ». La liste
des jeux reste **entière** (composant du catalogue, une tuile par jeu) :
mesurée à 710 jeux, 85 écrans au téléphone, mais une lecture qu'on ne
parcourt pas, la recherche étant au premier écran. « Créer le jeu » et
« Enregistrer la fiche » sont des boutons principaux (`.bouton.bouton-principal`),
même habit pour les deux pages qui partagent `_champs_jeu.html`. Les étiquettes restent une **page
d'ordinateur** non réorganisée (arbitrage 5) : le filtre par catégorie a son
bouton « Filtrer » (le `onchange` n'est qu'un raccourci) ; `.grille-params`
a des colonnes `minmax(0, 1fr)` et des champs à `width: 100%` — une colonne
`1fr` ne descend pas sous la largeur propre d'un champ numérique et la page
débordait de 13 px à 375 px. « Tout cocher » / « Tout décocher » sont des
boutons JavaScript : sans lui, on coche case par case.

### Ranger les jeux, carnet de maintenance, jeux demandés (lot admin-7)

Les trois pages qui terminaient le groupe « Jeux et boîtes » de
l'administration (outils du bureau de la section « Jeux et boîtes » depuis
le lot grand-ecran-3) prennent
`.page-cibles` et perdent leurs liens de retour en doublon du fil
(« ← Tableau de bord », « ← Retour à l'administration »). « ← Retour au
rangement » reste sur « Ranger les jeux » (`.lien-cible`) : le fil mène à
`/admin`, pas à `/admin/rangement`.

| Classe | Rôle | Règle d'emploi |
| --- | --- | --- |
| `.ranger-table` (avec `.admin-table--cartes`) | La liste à cocher de « Ranger les jeux ». | **Chaque case est nommée par son jeu** : un `<label for>` sur le nom (aucune case n'avait de nom avant ce lot). Sur ordinateur, le tableau ; sous 640 px, une carte compacte par jeu — la case à gauche, le nom en première ligne, « Boîtes » et « Emplacement » côte à côte en seconde — dont **toute la surface est la cible de l'étiquette** (`label::after` étalé sur la carte, `position: relative`). Carte cochée : fond `--primaire-fond`, filet `--primaire-lisible` ; case au clavier : contour de 3 px `--primaire-lisible` sur **la carte** (la case seule est trop petite pour qu'on voie le sien). La garde « Entrée ne range rien » (premier bouton invisible du formulaire) ne change pas. |
| `.ranger-pages` | « ← Précédent » / « Suivant → » de « Ranger les jeux ». | Liens `.lien-cible` (44 px). |
| `.carnet-filtres` | Sur le repli « Filtrer » et sur les puces de filtres actifs du fragment **partagé** `_carnet_filtres.html`. | Pas de `.page-cibles` sur `/maintenance` : la règle de 44 px vit sur les classes du fragment et vaut **sur les deux pages** (le carnet est aussi un geste du jour J pour les bénévoles). Résumé à 44 px par le remplissage ; listes, « Filtrer » et puces (`.chip-filtre`, padding 0 14 px) à 44 px ; « Réinitialiser » et « Tout effacer » en `.lien-cible`. `.chip-filtre` du catalogue public n'est pas touchée. |
| `.carnet-liste` | Sur le tableau du fragment partagé `_carnet_liste.html`. | « Marquer traité » à 44 px sur les deux pages. Le geste reste **immédiat** : c'est le geste du jour ; il est sans retour (aucune route ne rouvre un signalement), la ligne reste lisible avec le filtre « déjà traités ». |
| `.carnet-exports` | Les deux exports du carnet du bureau. | **En bas de page**, sous un `<h2>` « Exporter », après la liste et l'aide repliée : ce sont des gestes d'après l'événement. Ordre de `/admin/signalements` : le compte et les filtres, la liste, l'aide, les exports. |

**Jeux demandés** : une seule colonne « Actions ». Par ligne, une action
visible, « Fusionner » (sa liste et son bouton ; la liste plafonnée à
16 rem sur ordinateur — un nom de 80 caractères faisait déborder la page de
173 px à 1024 px), puis « Autres actions » (`.adm-plus`) qui ne contient que
« Supprimer… », en rouge, en dernier. C'est un **bouton de formulaire**
(`POST`, sans case : la page de confirmation revient) et non un lien : un
lien porterait la clé du groupe dans l'adresse. Un seul chemin de
confirmation par geste. « Tout purger (N demandes)… » est un
`.adm-bouton-danger` dans la zone « Actions définitives » (`.adm-sensible`),
sous la liste.


### Réglages et données — case de confirmation d'un envoi de fichier, sommaire de l'aide (lot admin-8)

Cinq pages : « Nom, date, éditions », « Identité », « Catalogue et
sauvegardes », « Importer le programme » (et son aperçu), « Aide ». Toutes
prennent leur titre dans `admin_menu.ENTREES` (passé par la route en
`titre_page`, sauf « Importer le programme », déjà égal) et la règle de 44 px
à portée de page `.page-cibles` (une seule règle pour la série), qui couvre aussi le champ fichier (un `.champ input`) et le
sélecteur de couleur avec son champ texte (`.champ-couleur input`). Les liens
de retour en doublon du fil sont retirés. Les liens seuls sur leur ligne
(« Corriger », « Supprimer » d'une édition, téléchargements, « Annuler »)
sont des `.lien-cible`.

**Case de confirmation dans un envoi de fichier.** Un envoi de fichier ne
passe pas par une page de confirmation qui suivrait : il faudrait garder le
fichier sur le serveur entre deux requêtes, et une sauvegarde complète
contient le planning (données personnelles). Le formulaire porte donc
lui-même la case, sous le champ fichier (macro `case_confirmation` de
`admin_donnees.html`) :

```html
<label class="case" for="restauration-confirmation">
  <input type="checkbox" id="restauration-confirmation" name="confirmation" value="oui"
         aria-describedby="restauration-consigne">
  Je remplace toutes les données par cette sauvegarde
</label>
<small class="stats-note" id="restauration-consigne">Ce qui va se passer…</small>
```

| Règle | Pourquoi |
| --- | --- |
| Le libellé dit le geste à la première personne, la consigne dit ce qui va se passer (ce qui est écrasé, ce qui est mis de côté). | La case remplace le texte du `confirm()` ; elle doit se suffire. |
| La case n'est ni `disabled` ni `required`. | Ne jamais bloquer : sans elle, le serveur répond par un message, pas le navigateur par une bulle muette. |
| Sans `confirmation=oui`, la route refuse **avant de lire le fichier** : rien d'importé, remplacé, mis de côté ni journalisé ; réponse 400. | La garde `RouteEnvoiAdmin` passe toujours d'abord ; aucun fichier gardé, aucune ligne de journal pour un refus. |
| Le refus vient **sous son formulaire** (`role="alert"`), la case prend `aria-invalid` et `autofocus`, la page défile jusqu'à elle. Le message dit que le fichier est à rechoisir. | Un navigateur ne garde pas un fichier choisi d'une page à l'autre. |
| Bouton : rouge (`.bouton-danger`) pour un geste définitif (« Restaurer »), dans la zone « Actions définitives » ; principal pour un geste qui n'efface rien (« Importer » le catalogue). | § 2 quinquies : la case tient lieu de page de confirmation. |

**Ordre de « Catalogue et sauvegardes »** : l'en-tête (titre, aide repliée,
compte rendu du dernier geste), les exports du catalogue, la sauvegarde
complète à télécharger, les archives du serveur (`#archives`), l'import du
catalogue (`#importer-catalogue`), puis la zone « Actions définitives »
(`.carte.adm-sensible`, `#restaurer`) avec « Sauvegarde complète —
restaurer ». Plus aucun `confirm()` dans les pages de l'administration du
bureau depuis le lot admin-9 (rendez-vous) ; les pages partagées ont perdu
les leurs au lot admin-13.

**Sommaire de l'aide** : le `.adm-sommaire` de la fiche d'un jeu, sous le
`<h1>`, vers les quatre parties. Les parties restent **ouvertes** (aucun
repli) : une aide se parcourt et se cherche avec la recherche du
navigateur, et les ancres venues des autres écrans (`#probleme-restauration`,
`#apres-signalements`…) doivent tomber sur un texte visible.

**Identité** : « Revenir au logo LudoteX » reste un `POST` immédiat dans son
propre formulaire, après « Enregistrer » : réversible (on redépose un logo),
il n'est pas rouge.

### Rendez-vous — agenda, fiche d'un rendez-vous, réguliers, lieux (lot admin-9)

Les quatre écrans du groupe « Hors événement », « Rendez-vous » depuis le
lot menu-admin-1 (`admin_rendez_vous.html`,
`admin_rendez_vous_fiche.html`, `admin_rendez_vous_regulier.html`,
`admin_rendez_vous_lieux.html`) et la confirmation neuve
(`admin_rendez_vous_regulier_archiver.html`) prennent `.page-cibles`.
« ← Retour à l'administration » (agenda) est retiré ; « ← Nos rendez-vous »
reste sur la fiche et les lieux : le fil mène à `/admin`, et le bandeau
latéral n'existe qu'à partir de 1024 px (patron de « ← Liste »). Depuis le
lot agenda-4 (§ 31), ces liens portent le libellé de l'entrée dont relève
l'écran : « ← Calendrier des rendez-vous » (fiche), « ← Créer des
rendez-vous » (lieux, ajout d'un ponctuel) ; la liste des réguliers vit sur
la page de création.

**Ligne d'un régulier** : une action visible, « Modifier » (lien), puis
« Autres actions » (`.adm-plus`) qui ne contient que « Archiver… »
(`li.adm-plus-danger`, **lien** vers `GET …/reguliers/<id>/archiver`). Un
régulier archivé montre « Réactiver » (bouton, immédiat : il ne retire
rien), sans repli.

**Confirmation de l'archivage** : même motif que la suppression d'une
entrée — ce que le régulier cesse de faire, le **nombre** de rendez-vous à
venir retirés (`rendez_vous.bilan_archivage`, lecture seule), ceux qu'on
garde (retouchés, du jour, passés), ceux qui portent un emplacement ajouté
ou une valise prévue, ce que « Réactiver » ne rend pas, la case
`confirmation=oui`, le bouton rouge « Archiver le rendez-vous régulier »,
« Annuler ». Le `GET` et le `POST` sans case n'écrivent ni ne journalisent
rien (le `POST` revient en 400, message `role="alert"`, case en
`aria-invalid` et `autofocus`) ; un régulier disparu ou déjà archivé ramène
à l'agenda avec une phrase. C'était le dernier `confirm()` de
l'administration du bureau.

**Ordre de la fiche d'un rendez-vous** : l'en-tête (titre, quand et où,
étiquettes, « ← Nos rendez-vous », sommaire `.adm-sommaire`), puis les
gestes du soir — « Fréquentation » (`#frequentation`, compteur, `#total`),
la liste des jeux et les jeux joués (`#jeux`) —, ce qui se prépare avant —
les emplacements (`#disponibles`), « Valises » (`#valises`), « Publier »
(`#publier`) —, « Déplacer ou modifier » (`#modifier`, bouton principal),
« Annuler » ou « Rétablir » (`#annuler`), et la zone « Actions
définitives » (`.carte.adm-sensible`, `#actions-definitives`) en dernier.
Le sommaire ne liste que les sections rendues (la zone n'existe que si
« Supprimer » est proposé ou vient d'être refusé). Les ancres venues
d'ailleurs (`#compteur-<id>`, `#total`, `#frequentation`, `#jeux`,
`#disponibles`, `#publier`) ne changent pas.

| Geste | Où | Règle |
| --- | --- | --- |
| Compteur, « Joué ce soir », « Annuler cette note » | Fiche, agenda (« En ce moment »), scanner | **Un tap**, sans case ni page : ce sont les gestes du soir. Fragments `_rdv_compteur.html` et `_rdv_joue.html` inchangés. |
| « Annuler le rendez-vous » | Hors zone définitive | Public et réversible (« Rétablir ») ; motif publié, consigne « Jamais le nom d'une personne » sous le champ. |
| « Supprimer le rendez-vous » | Zone « Actions définitives », en dernier | Case **dans son formulaire** (`confirmation=oui`, `required`) gardée, bouton rouge `.bouton-danger` ; sans case, la fiche revient (400) avec le message sous la case, en `aria-invalid` et `autofocus`. |
| « Archiver » / « Réactiver » un lieu | Repli « Modifier » du lieu, en dernier | **Immédiat** : réversible, les rendez-vous gardent leur lieu. |

**Lieux des rendez-vous** : le même habit que les listes réglables (carte
par lieu, `.adm-ordre` à `aria-label` nommé et `.adm-ordre-vide` pour le
premier et le dernier, repli « Modifier » à libellés visibles, saisie
refusée qui rouvre le repli de **sa** ligne), mais **pas** la macro
`_liste_reglable.html` : un lieu a trois champs, dont un emplacement relié
(menu, emplacement archivé gardé), et ni suppression ni compteur d'usage.
Sous 640 px, le repli prend la largeur de la carte (`.rdv-admin .adm-plus`).

### Valises, programme du mois, bilan des rendez-vous (lot admin-10)

Les six gabarits de la fin du groupe « Hors événement » (« Rendez-vous »
depuis le lot menu-admin-1)
(`admin_valises.html`, `admin_valise.html`, `admin_valise_retour.html`,
`admin_rendez_vous_publier.html`, `admin_rendez_vous_bilan.html` avec
`contenu-large`) prennent `.page-cibles`. Titres : « Valises » et « Bilan
des rendez-vous » lus dans `admin_menu.ENTREES` (le bilan s'appelait
« Bilan de fréquentation » ; les liens de l'agenda et de la fiche suivent).
**« ← Nos rendez-vous » est gardé** (« ← Calendrier des rendez-vous »
depuis le lot agenda-4), une fois par page, sur la liste des
valises, le programme du mois et le bilan (son doublon de pied de page est
retiré) : il mène à une page sœur, pas à `/admin` où mène le fil, et le
bandeau latéral n'existe qu'à partir de 1024 px (même raisonnement
qu'admin-9).

| Geste | Où | Règle |
| --- | --- | --- |
| « Faire partir une valise », « Enregistrer » de « Corriger » | Liste, fiche d'une sortie | Bouton principal (`.bouton.bouton-principal`) : ils créent ou enregistrent l'objet de la page. |
| « Retrouvé », « Signaler », « Rouvrir le contrôle » | Fiche d'une sortie | `.bouton-filtrer` à 44 px, un tap, nommés par leur jeu (`.sr-only`). « Rouvrir » défait « Terminer » : réversible, hors zone, couleur ordinaire. |
| « Annuler la sortie » | Fiche, zone « Actions définitives » (`#actions-definitives`, `#annuler` gardée) en dernier | Une **suppression** : case `confirmation=oui` dans le formulaire (`required`), bouton rouge ; sans case, 400, message `role="alert"` sous la case, `aria-invalid` et `autofocus`. Une sortie déjà contrôlée (autre onglet) revient avec son refus dans la zone. |
| « Terminer le retour » | Écran de retour, après « Pas encore revenus » | Réversible (« Rouvrir ») : `.bouton-filtrer`, ni case ni rouge. La liste de ce qui reste le sépare de la saisie de secours. |
| Scan, « Noter revenu », « La ranger dans la valise » | Écran de retour | Un tap. Rien entre le titre, l'avancée (`role="status"`) et la caméra. Le lien « clavier complet » de la saisie de secours est à 44 px **par la règle de page** (`.page-cibles .saisie-clavier a`) : `_saisie_manuelle.html` et le scanner bénévole ne changent pas. |

**Bilan** : page d'ordinateur (arbitrage 5), non réorganisée. Ses tableaux
restent des tableaux dans `.rdv-tableau-defile` et le graphique dans
`.graph-defile`, tous deux `tabindex="0"`, `role="region"` et nommés : le
« débordement » que relève une mesure naïve (élément le plus à droite) est
celui des cadres ; la page, elle, tient (`innerWidth` = 375). Replis du
bilan (`.rdv-repli`) à 44 px par le remplissage.

### Gagnants, responsables et consignes, QR éphémères, connexion (lot admin-11)

Les quatre derniers gabarits que la série n'avait pas touchés
(`admin_palmares.html`, `admin_interne.html`,
`admin_liberer_ephemeres.html`, `admin_login.html`) prennent
`.page-cibles` ; plus aucun gabarit `admin*.html` n'est hors série.

| Page | Règle |
| --- | --- |
| « Gagnants des tournois », « Responsables et consignes » | Titre égal à l'entrée du menu (`ENTREES["palmares"]`, `ENTREES["interne"]`) ; « Palmarès » reste le nom de la page **publique** `/palmares`, citée par un lien. Plus de « ← Tableau de bord » (le fil y mène). Des **nombres**, jamais un pseudo, un nom ni un texte de consigne. Les trois purges sont des actions définitives : en **dernier**, dans une zone `.carte.adm-sensible` « Actions définitives » (`aria-labelledby` sur son `<h2>`), en liens `.adm-bouton-danger` du plus étroit au plus large (« Purger les éditions passées (N)… », « Purger l'édition en cours (N)… », « Tout purger (N)… » : le nombre **avant** les points de suspension, pour que le libellé finisse par « … »). Un lien n'apparaît que si son nombre n'est pas nul ; **sans rien d'enregistré, pas de zone**. Le message d'après purge (`role="status"`) reste en tête. |
| Pages de purge (`admin_palmares_purger.html`, `admin_interne_purger.html`) | Inchangées : case `confirmation=oui` dans le formulaire, bouton rouge « Purger », refus sous la case (`aria-invalid`, `autofocus`), « Annuler » vers la page de départ. Mesurées sans cible sous 44 px : la règle de page n'y est pas posée. |
| « Libérer les QR éphémères » | Bouton **vert** gardé (tranché le 2026-12-04 : le geste se rattrape en renommant le QR) ; « ← Revenir aux étiquettes » gardé (page sœur), à 44 px (`.lieux-cible`). |
| Connexion (`admin_login.html`) | Habillage seul : « Se connecter » en bouton principal (`.bouton.bouton-principal`), champ à 44 px par la règle de page. Servie **sans session** : ni fil, ni bandeau latéral, ni cadre. Route, limitation de débit, champ `suite` (filtré par `admin_auth.suite_sure`) et liaison du refus au champ (`aria-describedby`, `aria-invalid`, `autofocus`) inchangés. |

### Planning bénévole côté bureau — liste, gestion, case, créneau (lot admin-12)

Les quatre pages `/planning/admin*` (administrateur seul) prennent
`.page-cibles` ; la gestion garde `contenu-large`. La liste prend son titre
dans `admin_menu.ENTREES["planning"]` (« Planning bénévole ») et perd
« ← Retour à l'administration » ; « ← Tous les plannings » (gestion) et
« ← Retour à la grille » (case, créneau) restent : pages sœurs. Plus aucun
`confirm()` dans `planning_*.html` (garde de `test_admin_rendez_vous.py`).

**Ordre de la gestion** : l'en-tête (titre, état, nombre de réponses, liens,
message `role="status"`, le geste d'état principal selon l'état — « 🔒
Fermer le questionnaire », « 📢 Publier » ou « Dépublier » —, exports,
sommaire `.adm-sommaire`), puis `#trame`, `#besoins`, `#generer`, `#grille`,
`#reponses` et la zone `.carte.adm-sensible` `#actions-definitives` **en
dernier**. Le repli de la trame est ouvert tant qu'il manque des postes ou
des créneaux ; celui des besoins, tant que la trame existe sans aucun besoin.

| Geste | Règle |
| --- | --- |
| « Purger cet événement… » | Lien `.adm-bouton-danger` dans la zone définitive → page `planning_purger.html` (`GET …/purger`) : des **nombres** (réponses, souhaits, affectations, trame), jamais un nom ; la promesse sur les archives (`duree_archives_jours`) ; case `confirmation=oui`, bouton rouge « Purger définitivement », « Annuler ». Le `POST` sans case revient en 400 (`role="alert"`), rien d'effacé ni de journalisé ; une édition déjà partie ramène à la liste, hors journal. La purge elle-même (`secure_delete`, journal d'écriture vidé) ne change pas. |
| « Supprimer… » d'un poste, d'un créneau | Lien `.adm-bouton-danger` nommé par son objet (« Supprimer le poste « Bar »… » en `.sr-only`) dans la trame ; sur la page du créneau, « Supprimer ce créneau… » en zone définitive, en dernier. Une **page commune** `planning_supprimer.html` dit combien de cases à besoin, d'affectations et de souhaits partent (cascade). Même refus sans case ; un objet d'une autre édition ou disparu ramène à la gestion avec une phrase. |
| « ⚙️ Générer le planning » | Bouton **principal** (vert : il se refait et n'efface aucune donnée personnelle). **Immédiat** sans affectation non verrouillée ; sinon une case **dans le formulaire** (« Je recalcule les N affectations non verrouillées », patron d'admin-8, ni `required` ni `disabled`), le compte relu à l'envoi ; sans elle, la page revient en 400, refus sous la case (`aria-invalid`, `autofocus`), rien de recalculé ni de journalisé. |
| « 🔒 Fermer le questionnaire », démonstration | **Immédiats** : la fermeture se défait par « ↩ Rouvrir la collecte », que le message d'après (`role="status"`) cite ; la démonstration n'efface rien. |
| Remplacer, verrouiller, Retirer, Ajouter (case) | Un tap, sans JavaScript ; chaque geste nommé par le bénévole en `.sr-only` (le nom est déjà affiché ; jamais dans une adresse). « Retirer » n'efface pas le bénévole. Un bloc par affecté (`.pl-affectes`, `.pl-affecte-geste`), boutons de ligne à 44 px, qui passent à la ligne au téléphone. |

**Grille** : chaque table dans un `.defile-cadre` (`tabindex="0"`,
`role="region"`, `aria-label="Grille du <jour>"`) ; `<th scope>` sur les
en-têtes. Chaque lien de case **occupe sa cellule** (`.pl-grille-gestion` :
cellule sans remplissage, lien de 44 px, colonnes de 6,5 rem au moins) et
porte, en `.sr-only`, le poste, le jour, l'horaire et **l'état en mots**
(« en manque », « incomplet », « complet », « trop de monde » ; « Aucun
besoin » dans une case grisée), en plus de la couleur et du compte `n/requis`
visible. 🔒 est muet, « (verrouillé) » dit. Le lien d'horaire se lit
« Modifier le créneau du <jour> <horaire> ». Focus rentré (`outline-offset:
-3px`), mesuré à 4,34:1 au pire sur les cinq fonds (thème `#f0e68c`). La
colonne horaire n'est **pas** collante (elle ne l'était pas). **Piège** : les
cellules sont `position: relative` — sans cela, un `.sr-only` (position
absolue) d'une case lointaine prend la page pour bloc conteneur et l'élargit
malgré le cadre (814 px de large mesurés à 375 px).

Pages publiques du planning (`planning_public`, `planning_collecte`) : inchangées, elles gardent `.pl-scroll`.

### Programme et tournois — pages partagées avec les bénévoles (lot admin-13)

Pages derrière le **jeton bénévole**, utilisées le jour J sur téléphone : la
liste du programme (`programme_gestion.html`), la gestion d'un tournoi
(`tournoi_gerer.html`), la liste des tournois (gestes bénévoles en tête), la
confirmation neuve `tournoi_ouvrir_jour.html` et les pages voisines (fiche
courte, inscrits, rondes, scores, dupliquer, jeux liés, tout publier, publier
le programme, annuler, supprimer). Le cadre d'admin-1 ne s'y pose que pour un
administrateur connecté : chaque page **se suffit sans lui**, aucun lien de
retour n'est retiré. **Plus aucun `confirm()` dans `app/templates/`** (garde
`tests/test_admin_programme_tournois.py`, commentaires exclus ; le commentaire
de `base.html` qui cite `onsubmit="return confirm(...)"` décrit le script
anti double-appui et reste vrai).

**Composants `adm-` sur une page bénévole.** Ils sont réutilisés tels quels
(`.adm-actions`, `.adm-plus`, `.carte.adm-sensible`, `.adm-bouton-danger`) : un seul composant par rôle, quel que soit le public.
Le préfixe dit « composant de la série admin », pas « réservé à
l'administrateur ». `.page-cibles` (règle de 44 px à portée de page, sans
préfixe : elle n'est pas un composant d'administration) est posée sur les seize gabarits du lot ; jamais sur une page
publique (`tournoi_liste.html` est aussi la liste publique : ses gestes
bénévoles prennent `.lien-cible` un par un).

| Écran | Règle |
| --- | --- |
| Liste du programme | Titre lu dans `section_tournois.ENTREES["programme"]` (« Programme et tournois », lu dans l'administration jusqu'au lot grand-ecran-4) ; le lien « Gérer les tournois » (vers `/tournois`) rend le titre vrai. Liens d'en-tête en `.prog-liens` (cibles `.lien-cible`, sans « · »). Tableau `.admin-table--cartes` (`.prog-gestion`) : une carte par élément sous 640 px, intitulé en tête (`.cartes-titre`), type, quand, lieu, état avec `.cartes-libelle`. **Une action visible**, « Modifier » (même geste, même place, quel que soit l'état) ; « Autres actions » (`.adm-plus`, nommé par l'intitulé en `.sr-only`) : « Page publique » (absente d'un brouillon, 404 pour le public), « Publier » ou « Repasser en brouillon », « Dupliquer », « Annuler », puis « Supprimer… » (`li.adm-plus-danger`, lien vers la confirmation). Les responsables et la consigne interne restent sous l'intitulé (lot creneaux-7 : page derrière le jeton, `Cache-Control: no-store`), jamais dans un nom de geste, une adresse ni la page publique. |
| « Annuler » un élément | **Immédiat**, sans page : réversible (« Publier », « Repasser en brouillon »), sans motif. La liste revient avec `annule=<id>` et un message `role="status"` qui nomme l'élément et dit comment le rétablir. Journal inchangé (`programme_etat_change`). |
| « Ouvrir tous les tournois du jour » | Lien vers `GET /tournoi/ouvrir-aujourdhui`, page qui **liste** les tournois concernés (heure, « deviendra public » pour un brouillon) sans rien écrire ni journaliser ; bouton **vert** « Ouvrir N tournois » qui envoie leurs identifiants (ce qui s'ouvre est ce qui a été montré, patron de « Tout publier »). Un `POST` sans identifiant revient à la page. Sans tournoi à ouvrir : une phrase, pas de formulaire. |
| Gestion d'un tournoi | Liens d'en-tête à 44 px (`.prog-liens`). Gestes d'état : **un seul bouton principal** selon l'état (annoncé avec des inscrits : « Lancer » ; ouvert sans inscrit : aucun, le geste du moment est « Inscrire »). « Annuler le tournoi » reste un geste d'état, réversible, avec sa page. Zone `.carte.adm-sensible` « Actions définitives » (`#actions-definitives`, `aria-labelledby`) **en dernier** : lien `.adm-bouton-danger` « Supprimer ce tournoi… ». |
| Pages de suppression (élément, tournoi) | La page et sa case `required` suffisent : le `confirm()` du bouton (troisième confirmation) est retiré ; bouton rouge gardé. |
| Rondes, scores | Listes et champs numériques de saisie à 44 px (`.saisie-resultats`). Les tables tiennent à 375 px : pas de cadre qui défile. |


### Tombola, nom de la règle de page, couleurs du planning (lot admin-14)

**Tombola** (`/tombola/gestion`, page bénévole) : entrée « Tombola » du
groupe « L'événement » dans `admin_menu.ENTREES`, comme les deux autres pages
partagées ; cadre et fil pour le bureau et l'administrateur (`base.html`,
§ 28), jamais pour un bénévole ni sur la page publique `/tombola` (règle du plus long
début). Titre lu dans l'entrée. La garde du module reste seule juge : module
désactivé, l'entrée mène à « Module indisponible », qui donne à
l'administrateur (à lui seul) le lien « Fonctionnalités ». L'ordre de la page
ne change pas ; elle prend `.page-cibles` (champs à 44 px) et « Voir la page
publique » devient un `.lien-cible`. « Lot remis » reste un seul envoi, au
premier écran à 375 × 667.

| Geste | Règle |
| --- | --- |
| « Tirer 5 numéros » | Bouton **secondaire**, hors zone « Actions définitives », sans page : un tirage ne s'efface pas, mais ce n'est pas une suppression ; c'est le secours du tirage à la main, et le texte au-dessus le dit irréversible. |

**`.page-cibles`** : nom fixé à ce lot. La classe n'a pas de préfixe `adm-`
parce qu'elle sert aussi des pages bénévoles sans cadre ; la liste des
gabarits qui la portent vit dans `tests/test_page_cibles.py`.

**Couleurs du planning** : plus aucune couleur littérale dans les règles
`.pl-*` (test de garde). Colonne horaire et case sans besoin sur
`--primaire-fond-leger` / `--primaire-fond` (fonds pâles de l'identité,
L 97 % et 94 % quel que soit le thème) ; étiquette d'état `.pl-tag` en
`--primaire-lisible` sur `--primaire-fond` ; case « trop de monde » sur
`--bleu-clair` (variable sémantique neuve, `#e8f0fe`, la teinte de
`.resultat-info` : bleu des liens, jamais thématisé).

## 29. Pastilles de filtre — `.liens-filtre` (lots agenda-1, agenda-2 et agenda-6)

Un filtre en GET, **un tap par valeur**, hors de tout panneau replié et sans
JavaScript. Domicile unique : la macro `liens_filtre(ident, titre, liens)`
de `_liens_filtre.html`. Employée par le catalogue (« Jeux rangés à : »,
lot agenda-1 : n'existe que si le module « Nos rendez-vous » est visible pour
le visiteur, ne montre que les lieux actifs reliés à un emplacement, et
**jamais** le nom de l'emplacement) et par la page publique `/rendez-vous`
(« Lieu : » et « Type : », lot agenda-2 : une ligne n'existe que si elle
offre au moins deux valeurs), puis par le calendrier du bureau
`/admin/rendez-vous` (« Période : », « Lieu : », « Type : », lot agenda-4 ;
même règle des deux valeurs pour lieu et type, lieu archivé dit
« (archivé) »). Depuis le lot agenda-6, chaque valeur est une **pastille**,
pour ne plus ressembler à un lien de navigation. Les libellés sont cités par
le wiki.

| Classe | Rôle | Règle d'emploi |
| --- | --- | --- |
| `.liens-filtre` (`<nav aria-labelledby>`), `.liens-filtre-titre`, `.liens-filtre-liens` | La ligne : son titre, puis les pastilles côte à côte. | Écart de 6 px ; les pastilles passent à la ligne ensemble, le titre reste devant quand il y a la place (`flex: 1 1 12rem` sur la liste). Chaque lien garde les autres filtres de la page. `ident` est unique dans la page. |
| `.liens-filtre-pastille` | Une valeur. | 44 px de haut, contour 1 px `--bord-champ` (3,05:1 sur la carte blanche), texte `--texte` (16,1:1), coins de 22 px : un nom long passe à la ligne (`overflow-wrap: anywhere`) et la pastille reste lisible, la page ne déborde jamais à 375 px. Survol : aplat `--primaire-fond-leger`, contour `--primaire-lisible` ; texte et contour restent. Rien ne dépend du thème. |
| `[aria-current="true"]`, `.liens-filtre-coche` | La valeur choisie. | Pastille **pleine** : `--primaire` sous `--primaire-texte` (≥ 4,5:1, `couleur_texte_sur`), contour `--primaire-lisible` (≥ 4,5:1 sur blanc : elle se détache même d'un thème très clair), coche « ✓ » (`aria-hidden`), graisse 700 et `aria-current` : jamais la couleur seule. Survol : `--primaire-survol` (≥ 4,5:1 sous son texte, `nuances_theme`). |
| entrée « Tous » (`templating.lien_filtre_tous`, libellé `LIBELLE_FILTRE_TOUS`) | En tête de chaque ligne **facultative** (lieu, type, « Jeux rangés à : »), choisie quand le filtre n'est pas posé. | Son URL est la page sans ce filtre, les autres gardés. Le titre de la ligne la précède en `.sr-only` : nom accessible « Lieu : Tous », qui contient le mot affiché (WCAG 2.5.3). **Jamais** sur « Période : », toujours posée. |
| focus | Le contour global (`a:focus-visible`). | 3 px `--primaire-lisible`, décalé de 2 px : posé sur la carte blanche, ≥ 4,5:1 pour toute couleur de thème, autour d'une pastille choisie comme non choisie. |
| `.catalogue-lieux-form` | Catalogue, au-delà de `SEUIL_LIENS_LIEUX` (8, `routes/catalogue.py`). | Liste et « Afficher » (44 px), sans JavaScript ; les autres filtres voyagent en champs cachés ; la liste a son propre « Tous les lieux ». `/rendez-vous` n'a pas de bascule : une association y a deux ou trois lieux. |
| `.catalogue-lieu-champ` | La liste « Lieu » du panneau du catalogue. | Pour que « Filtrer » garde le lieu. `width: 100%` : un nom de 80 caractères n'élargit pas la grille du formulaire. |

**Puces « Filtres actifs » (`.chip-filtre`)** : avec « Tous », elles feraient
double emploi. Sur `/rendez-vous`, plus de ligne de puces en tête ; les liens
« Retirer le filtre … » du message « Aucun rendez-vous à venir ne correspond
à ces filtres » restent. Au calendrier du bureau, la **recherche** seule garde
sa puce (et « Tout effacer ») : période, lieu et type se lisent sur leurs
pastilles. Au catalogue, les puces couvrent d'autres filtres (recherche,
catégories, joueurs…) : elles restent toutes, celle du lieu comprise.

## 30. Calendrier-liste des rendez-vous — `.rdv-grille`, `.rdv-pave` (lot agenda-2)

La page publique `/rendez-vous`, élargie (`contenu-large`) : un `.carte
.rdv-mois` par mois (`<h2>`), les rendez-vous en grille de cartes
(`<h3>` chacun).

| Classe | Rôle | Règle d'emploi |
| --- | --- | --- |
| `.rdv-grille` | Les rendez-vous d'un mois. | `repeat(auto-fill, minmax(min(100%, 19rem), 1fr))` : trois colonnes à 1280 px, une au téléphone, sans requête média pour le nombre de colonnes. |
| `.rdv-pave` (`aria-hidden`), `.rdv-pave-jour`, `-numero`, `-mois` | Le pavé de date : « jeu. / 17 / déc. » (`rendez_vous.pave_date`). | Masqué aux lecteurs d'écran : la date est dite une fois, en toutes lettres, dans `.rdv-quand`. Contour 2 px `--primaire-lisible` sur `--primaire-fond` : il suit le thème, ≥ 3:1 contre la carte, numéro ≥ 4,5:1 (mesures du lot : 5,06:1 à 15,88:1 selon le thème). Un annulé a son pavé barré, et la mention « Annulé » en mots. |
| `.rdv-corps` | Titre, type et heures, lieu, adresse, liens. | `min-width: 0` : un titre ou un nom de lieu long passe à la ligne. Sous 480 px, marges resserrées (corps ≥ 218 px à 375 px). |
| `.rdv-quand` | Le type (`.rdv-type`) puis les heures. | La date n'est **pas** répétée à l'œil (lot agenda-6) : le pavé la donne ; en toutes lettres, en `.sr-only` en tête, pour les lecteurs d'écran qui ne lisent pas le pavé. Un annulé : la ligne entière barrée. |
| `.rdv-ou`, `.rdv-adresse`, `.rdv-adresse-lien`, `.rdv-epingle` | Le lieu, puis son adresse. | Nom en texte courant ; adresse dessous, `.875rem`, `--gris` (6,05:1), soulignée, **tout entière un lien** vers la carte (`rendez_vous.url_carte` : Google Maps, requête « nom, adresse » encodée en Python, même onglet), épingle `aria-hidden`, « (ouvrir la carte) » en `.sr-only`. Cible de 24 px au moins (geste rare du public, WCAG 2.5.8). Lieu sans adresse : le nom seul, aucun lien. |
| `.rdv-abonnement` (`#abonnement`) | L'abonnement à l'agenda. | Carte **après** la liste (`<h2>` comme les mois), présente aussi quand rien n'est annoncé : le seul bouton plein de la page, `max-width: 30rem`. En tête, un lien discret vers l'ancre à la fin de la phrase d'introduction (lien dans un texte), suivi de « (en bas de la page) » en `.sr-only`. |
| `.rdv-entete` | Titre, introduction, filtres. | Objectif mesuré (lot agenda-6) : à 375 × 630, le haut du premier rendez-vous visible sans défiler. Sous 480 px, l'en-tête et la carte du mois se resserrent, `<h2>` des mois et de l'abonnement à `1.25rem` sans marge haute. |
| `.rdv-jeux`, `.rdv-jeux-liste` | Les jeux d'un rendez-vous. | « Voir les jeux » (`url_catalogue_lieu`, nom accessible « Voir les jeux : <titre>, <date> ») ; `<details>` replié « Les N jeux sur place » jusqu'à `SEUIL_JEUX_REPLIES` (20, `routes/rendez_vous.py`) titres ; `<summary>` et liens de jeux de 44 px. Jamais un nom d'emplacement. |

## 31. Calendrier du bureau — `.rdv-lieu` ; choix d'heure — `_rdv_heure.html` (lot agenda-4)

`/admin/rendez-vous` (« Calendrier des rendez-vous », `contenu-large
page-cibles`) : « En ce moment » en tête, les filtres (§ 29) et la
recherche, puis **un repli par lieu**. Les rendez-vous d'un lieu reprennent
la grille et le pavé de date du § 30 (`.rdv-grille`, `.rdv-pave`).

| Classe | Rôle | Règle d'emploi |
| --- | --- | --- |
| `.rdv-lieu-carte` (`.carte`), `details.rdv-lieu` | Un lieu et ses rendez-vous. | Fermé dès deux lieux ; `open` d'office pour un seul lieu, un filtre de lieu ou une recherche. `<details>` natif, sans JavaScript : l'état ouvert / fermé est celui du navigateur. Sous 480 px, carte resserrée comme `.rdv-mois`. |
| `.rdv-lieu > summary`, `.rdv-lieu-nom` (`<h2>`), `.rdv-lieu-resume` | Le résumé : nom du lieu, « Lieu archivé » (`.rdv-etiquette`), « N rendez-vous · prochain : … ». | Nom en `<h2>` dans le résumé (patron `.org-volet`), puis `<h3>` par mois : hiérarchie sans saut. 44 px de haut au moins (75 px mesurés) ; marque ▾ / ▴ décorative de `.adm-reglage` en bout de première ligne (`order`). Texte `--texte` (16,1:1), résumé `--gris` (6,05:1). Un nom de 80 caractères passe à la ligne, la page ne déborde pas à 375 px. |
| `.rdv-recherche` | « Rechercher un rendez-vous », formulaire GET. | `role="search"`, champ `.champ` de 44 px (`.page-cibles`), aide « Ni la casse ni les accents ne comptent. » reliée par `aria-describedby` ; les autres filtres voyagent en champs cachés. Puce « « … » » et « Tout effacer » comme sur `/rendez-vous`. |
| `choix_heure(ident, libelle, options, erreur, aide)` (`_rdv_heure.html`), `.rdv-heure` | **Heure de début**, **Heure de fin** des formulaires des rendez-vous. | Un `<select>` des 96 quarts d'heure (`rendez_vous.heures_proposees`), jamais `type="time"` : Safari iOS ignore `step`. Une heure en base hors quart d'heure est ajoutée et choisie ; valeur vide ou illisible : « — » en tête. `<label>` lié ; aide puis erreur dans `aria-describedby`, `aria-invalid` en cas d'erreur. Largeur 10rem. |

## 32. Poste de comptoir — `.comptoir`, `_annonce_formulaire.html` (lot grand-ecran-5)

`/scanner` sur un ordinateur, tenu à la webcam : trois zones à partir de
**1 024 px** — les **derniers mouvements** à gauche, le **scanner** au
centre (caméra, puis saisie manuelle), l'**annonce en salle** à droite ;
deux zones quand l'annonce n'est pas ouverte à ce visiteur. Sous le seuil,
la page d'un téléphone ou d'une tablette est celle d'avant, au pixel près
(mesuré à 375, 640, 768 et 899 px).

**Pourquoi une grille à elle**, et non `.admin-duo` (§ 3b, deux colonnes
égales dès 900 px) ou `.catalogue-grille` (§ 17, colonnes répétées) : les
zones ont des largeurs différentes, une place fixe sans lien avec l'ordre du
DOM, et leur nombre dépend du visiteur.

| Classe | Rôle | Règle d'emploi |
| --- | --- | --- |
| `.page-comptoir` (sur `<main>`, à côté de `.contenu-large`) | La page du scanner. | Sous 1 024 px, ramène la page à la largeur de `.contenu` (540 px, recopiée, un test vérifie l'égalité) : `.contenu-large` vaut `min(1180px, 96vw)` à toute largeur (le piège du lot 1). |
| `.comptoir`, `.comptoir-sans-annonce` | Le conteneur des zones. | Dès 1 024 px, grille `minmax(12rem, 1fr) minmax(20rem, 1.6fr) minmax(12rem, 1fr)`, 16 px d'écart ; sans annonce, les deux premières colonnes. Sous le seuil, un simple bloc. |
| `.comptoir-scanner` | Le bandeau de rangement, la carte « Scanner un jeu », la saisie manuelle. | **Premier dans le DOM** (le geste, et l'ordre d'un lecteur d'écran et de la tabulation), placé au centre par `grid-column`, jamais par `order`. Largeur mesurée : 408 px à 1 024, 496 px à 1 280 et au-delà (vidéo de 366 et 454 px ; 301 px sur un téléphone de 375). Seul, avec les mouvements : 575 et 697 px. |
| `.comptoir-mouvements` (`.carte`, `<h2>`) | Les dix derniers prêts et retours, tous postes confondus. | Masquée sous le seuil. Une ligne = un lien `.comptoir-mouvement` vers l'écran de prêt de la boîte (`/pret/<code>`), 44 px au moins (60 mesurés), nom accessible complet (« 14h05 Rendu Azul ») : `.comptoir-quand` (`--gris`, 6,05:1 ; date « 15/11 » devant l'heure si ce n'est pas aujourd'hui), `.comptoir-geste` (gras, `--texte`), `.comptoir-nom` (`--bleu`, 5,37:1, passe à la ligne). **Jamais de numéro de pochette** : l'écran se voit de la file. Aucune mise à jour en JavaScript. |
| `.comptoir-annonce` (`.carte.annonce-benevole`, `<h2>`, `data-scan-garde`) | L'annonce en salle. | Absente (pas une carte vide) quand `routes/live.py::annonce_accessible` refuse ce visiteur. Masquée sous le seuil. `data-scan-garde` : `scanner.js` n'ouvre pas la fiche d'une boîte lue tant qu'un champ de la zone a le focus ou n'est pas vide, et le dit sur la ligne d'état. |

**Le formulaire de l'annonce a un seul domicile** : `_annonce_formulaire.html`
(zone de message `role="status"`, alerte tournoi, champ et sa consigne
`_consigne_annonce.html` liée par `aria-describedby`, durées en boutons,
bouton « Ajouter une annonce »), inclus par `live_annonce.html` et par le
scanner, contexte fourni par `live.contexte_formulaire_annonce`. Depuis le
scanner, il porte un champ caché `retour` à **valeur fermée**
(`live.RETOURS_ANNONCE`) : la route revient au scanner, message compris ;
toute autre valeur ramène à `/live/annonce`. Le formulaire du bureau
(`admin_live.html`) reste le sien (autre route, durée en minutes).

## 33. Accueil sur ordinateur — `.accueil-grille`, `_rdv_carte.html` (lot accueil-2)

`/` à partir de **1 024 px** (seuil du menu à plat et du poste de comptoir,
§ 27 et 32) : deux colonnes, la **carte d'accueil** à gauche (et la tombola
s'il y en a), **ce qui est daté** à droite — la frise « Programme du
week-end », « Ça commence bientôt », « Prochains rendez-vous ». Sous le
seuil, la page d'un téléphone ou d'une tablette est celle d'avant, au pixel
près, dans le même ordre de blocs.

| Classe | Rôle | Règle d'emploi |
| --- | --- | --- |
| `.page-accueil` (sur `<main>`) | La page d'accueil. | Avec `.contenu-large` seulement quand un bloc daté existe (`deux_colonnes`, calculé par la route). Sous 1 024 px, `.page-accueil.contenu-large` revient à 540 px (recopiés de `.contenu`, un test vérifie l'égalité). Sans rien de daté, une seule colonne centrée de **44 rem** à partir de 1 024 px : les trois boutons de la carte tiennent sur une ligne. |
| `.accueil-grille`, `.accueil-gauche`, `.accueil-droite` | La grille et ses deux colonnes. | Grille `minmax(0, 5fr) minmax(0, 7fr)`, 16 px d'écart, posée **seulement** dans `@media (min-width: 1024px)` et avec `.contenu-large`. Sous le seuil, de simples blocs sans style. L'ordre du DOM est l'ordre de lecture (gauche, puis droite) : ni `order` ni placement à rebours. |
| `.accueil-rdv`, `.accueil-rdv-liste`, `.accueil-rdv-lien` | Le bloc « Prochains rendez-vous ». | Les `NB_RENDEZ_VOUS_ACCUEIL` (3) premiers rendez-vous publics à venir, annulés compris ; une carte par ligne (`.rdv-grille` ramenée à une colonne) ; lien « Voir tous les rendez-vous ». Masqué les jours de l'événement. |

**La frise reste dans la colonne de droite** (arbitrage E du lot) : la mettre
sur toute la largeur, sous les deux colonnes, l'aurait placée après « Ça
commence bientôt » et les rendez-vous dans le DOM, donc changé l'ordre des
blocs d'un téléphone, ou désaccordé l'œil et la tabulation.

**La carte d'un rendez-vous a un seul domicile** : `_rdv_carte.html`, incluse
par `/rendez-vous` et par l'accueil. Ses jeux (`r.jeux`, `libelle_voir_jeux`)
sont facultatifs : l'accueil ne les fournit pas, la carte s'en passe. Le
fragment commence par `<li` (commentaire fermé par `-#}`) : la page publique
rend exactement le HTML d'avant l'extraction.
