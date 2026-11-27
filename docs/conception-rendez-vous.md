# Conception — Module « rendez-vous » (hors événement)

Série « soirees », lots 1 et 2. Ce document décrit **ce qui est livré** ; les
lots suivants de la série sont résumés en fin de document (« À venir »). Les
exemples sont **fictifs** (« Le Bar du Coin », « La Médiathèque ») : les vrais
lieux d'une association sont des données saisies en base, jamais du code, des
tests, de la documentation ni des captures.

Code : `app/rendez_vous.py` (services), `app/frequentation.py` (compter et
bilan), `app/routes/rendez_vous.py` (routes), tables dans `app/models.py`.
Tests : `tests/test_rendez_vous.py`, `tests/test_frequentation.py`.

---

## 1. Objet

Hors de l'événement annuel, une association tient des **rendez-vous
réguliers** dans quelques lieux fixes (un bar chaque mardi, une médiathèque le
2e vendredi du mois), en déplace parfois un quand le lieu n'est pas
disponible, en annule, et intervient ponctuellement à l'extérieur
(établissements scolaires, événements d'autres structures). **Aucun jeu n'y
est prêté** : les jeux rangés sur place sont joués sur place.

Le module permet au bureau de **préparer et d'annoncer** ces rendez-vous :
lieux, récurrences, déplacements, annulations, page publique et agenda
`.ics`.

## 2. Vocabulaire

Voir `docs/vocabulaire.md`.

| Mot à l'écran | Sens | Code |
| --- | --- | --- |
| **lieu** | endroit où se tient un rendez-vous | `lieux_rendez_vous` |
| **rendez-vous régulier** | une récurrence identifiée : nom, lieu par défaut, horaire, type, règle de date | `rendez_vous_reguliers` |
| **rendez-vous** | une occurrence datée, quel que soit son type ; menus « Nos rendez-vous » | `rendez_vous` |
| **Soirée**, **Intervention**, **Événement extérieur** | les trois types | `soiree`, `intervention`, `evenement_exterieur` |

Module de visibilité, module du journal : `rendez_vous`. URL publique :
`/rendez-vous` ; écrans du bureau : `/admin/rendez-vous`.

« Lieu » est aussi le mot du lieu d'un tournoi (base des tournois) : même
sens, autre module, jamais sur le même écran — le mot est gardé.

## 3. Modèle de données — base de prêt

Tout vit dans la **base de prêt**, parce que les lots suivants y relieront
exemplaires et emplacements. Aucun import de `app.tournoi` ni `app.planning`.
**Aucune donnée personnelle** ; aucun champ n'est ouvert aux bénévoles. Les
textes (nom et adresse d'un lieu, nom d'un régulier, intitulé d'un ponctuel,
motif d'annulation) sont écrits par le bureau **et publiés** : ce ne sont pas
des portes (règle du projet). Le motif porte sous son champ la consigne
« Jamais le nom d'une personne ».

- **`lieux_rendez_vous`** — `nom`, `adresse` (facultative), `actif`, `ordre`
  (patron d'`emplacements_rangement` : archivage doux, pas de suppression), et
  `id_emplacement` (clé nullable vers `emplacements_rangement`) : **où sont
  rangés les jeux de ce lieu**. Ce lot l'enregistre et l'affiche ; le lot 3 s'en
  servira.
- **`rendez_vous_reguliers`** — `nom`, `id_lieu`, `type`, `heure_debut`,
  `heure_fin`, `regle` (`chaque_semaine` ou `nieme_du_mois`), `jour_semaine`
  (0 = lundi), `rang` (1 à 4, ou −1 pour « dernier » ; règle mensuelle
  seulement), `annonce_publique` (valeur donnée aux rendez-vous créés),
  `actif`.
- **`rendez_vous`** — `date` (jour **local** de début), `heure_debut`,
  `heure_fin`, `id_lieu` (le lieu **réel**), `type`, `intitule` (ponctuel
  seulement, facultatif), `id_regulier` et `date_prevue` (tous deux NULL pour
  un ponctuel), `retouche`, `annule`, `motif_annulation`,
  `annonce_publique`, `version`, et la fréquentation (§ 9) : `presents`,
  `premieres_venues`.

Heures en **heure locale** `HH:MM` (Europe/Paris, comme les jours des
éditions) : 20 h reste 20 h au passage à l'heure d'été ; seul le `.ics`
convertit en UTC. Une heure de fin **antérieure** au début veut dire le
lendemain ; le rendez-vous reste rattaché à son jour de début.

### La clé d'idempotence : `(id_regulier, date_prevue)`

Index `UNIQUE` partiel `idx_rendez_vous_prevu`. C'est la **date proposée par
la règle**, jamais la date réelle. Exemple fictif : « Jeux à la
Médiathèque », chaque 1er jeudi, déplacé du jeudi 3 au jeudi 10 décembre. La
ligne garde `date_prevue = 3 décembre` : le générateur qui repasse la trouve et
ne recrée rien au 3. S'il cherchait la date réelle, il recréerait l'original à
chaque passage.

Déplacer un rendez-vous à la date d'une autre occurrence du même régulier est
accepté : deux lignes, deux `date_prevue`, rien ne se heurte.

## 4. Créer les rendez-vous à l'avance

**Trois mois glissants, sans geste du bureau.** `rendez_vous.preparer(conn)`
est appelée à l'affichage de la page publique, de l'abonnement `.ics` et de
l'accueil du bureau.

- Une marque dans `parametres` (`rendez_vous_prepare_jusqu_au`) dit jusqu'où
  c'est déjà fait. Couvert : **une seule lecture**, rien d'autre (mesuré
  autour de 5 µs sur une base de quelques réguliers). Sinon, seuls les jours
  qui suivent la marque sont remplis, sous `services.transaction`, puis la
  marque avance ; elle est relue sous le verrou d'écriture.
- Écarté : un minuteur systemd, qui serait un geste serveur de plus
  qu'`update.sh`, donc une version majeure (`docs/versioning.md`), pour un
  besoin qu'un appel paresseux couvre. Jamais de cron.
- La règle « n-ième du mois » ne propose que 1er à 4e et **dernier** : un
  « 5e jeudi » n'existe pas tous les mois.
- Un régulier créé en milieu de mois ne crée rien dans le passé : la
  génération part toujours d'aujourd'hui.

**Retouche.** Un rendez-vous est **retouché** dès que le bureau change sa
date, ses heures, son lieu, son type, son intitulé ou son annonce, ou
l'annule. Il ne bouge plus jamais sous l'effet d'une règle.

**Changer un régulier.** Modifier sa règle, son horaire, son lieu, son type
ou son annonce retire ses rendez-vous **à partir de demain** qui ne sont pas
retouchés, puis recrée ce que la nouvelle règle propose. Les passés, celui du
jour (il peut être en cours) et les retouchés ne bougent pas. Un simple
renommage ne recrée rien (le nom n'est pas recopié dans les rendez-vous).
Archiver un régulier retire de même ses rendez-vous à venir non retouchés ;
le réactiver les recrée.

**Supprimer** n'est proposé que pour un ponctuel, ou pour une occurrence
**à venir** d'un régulier, après une case à cocher. Une occurrence supprimée
n'est pas recréée par `preparer` (sa date est déjà couverte) ; elle peut
l'être si la règle du régulier change ensuite. Pour prévenir le public, on
**annule** plutôt : le rendez-vous reste affiché, barré.

## 5. Les écrans du bureau

Tableau de bord de l'administration, groupe « Hors événement », lien
**Nos rendez-vous** (`/admin/rendez-vous`). Proposé même module désactivé :
le bureau prépare, puis ouvre la page au public.

- **Nos rendez-vous** : les prochains rendez-vous (trois mois) par mois, avec
  leurs étiquettes (Annulé, Non annoncé, Déplacé, Ponctuel) et un lien
  **Gérer** ; la liste des rendez-vous réguliers (**Modifier**, **Archiver**,
  **Réactiver**) ; **Ajouter un rendez-vous**, **Lieux**, **Rendez-vous
  passés**, **Voir la page publique**.
- **Lieux** : nom, adresse, emplacement des jeux sur place (menu des
  emplacements actifs, ou « Aucun ») ; **Enregistrer**, **Archiver**,
  **Réactiver**, ▲ ▼ pour l'ordre ; **Ajouter le lieu**.
- **Un rendez-vous** (« Gérer ») : **Déplacer ou modifier** (date, heures,
  lieu, type, intitulé pour un ponctuel, annonce publique), **Annuler le
  rendez-vous** (motif court, publié, facultatif) ou **Rétablir le
  rendez-vous**, **Supprimer le rendez-vous** (case de confirmation).
- **Ajouter un rendez-vous** : le même formulaire, pour un ponctuel.

**Ne jamais bloquer.** Date illisible, heure vide ou impossible, lieu archivé
entre-temps, régulier sans lieu actif : une phrase par champ (`role="alert"`)
et le formulaire revient **rempli**. Un lieu archivé reste affiché, marqué,
sur les rendez-vous qui le portent, et reste choisissable pour eux. Un
rendez-vous disparu entre-temps ramène à l'accueil du module avec une phrase.

## 6. Accès : la garde unique

Tout ce qui écrit, et tout l'écran du bureau, appelle **une seule garde**,
`app/routes/rendez_vous.py::_garde`, qui n'accepte aujourd'hui que la
**session admin**. Le jour d'un rôle « bénévole permanent » (chantier à part,
non ouvert), on changera cette fonction, pas les routes.

Forme : celle de `routes/admin.py::_garde` (une redirection vers la
connexion, appelée en tête de fonction), et non une dépendance FastAPI : un
bureau non technicien doit tomber sur la connexion, pas sur une erreur 403 ;
une dépendance ne protégerait rien de plus (le corps d'un formulaire est lu
avant les dépendances) ; et `tests/test_gardes_routes.py`, où elle est
enregistrée, sait la reconnaître.

**Retour après connexion.** La session admin dure 8 h, en mémoire, et se perd
à chaque redémarrage. La garde transmet la page demandée (`/admin?suite=…`) ;
après une lecture, la connexion y ramène ; après un envoi de formulaire, elle
ramène à l'accueil du module. `admin_auth.suite_sure` n'accepte qu'un chemin
**local** de l'administration (`/admin` ou `/admin/…`) : jamais une URL
absolue, `//`, une barre inverse, `..` ni un caractère de contrôle
(redirection ouverte, injection d'en-tête). Les autres routes
d'administration gardent leur `_garde` d'avant, qui ramène au tableau de bord.

## 7. La page publique et le calendrier

- **`/rendez-vous`** : les rendez-vous à venir **annoncés publiquement**,
  regroupés par mois ; type, titre (intitulé, sinon nom du régulier, sinon le
  type), date et heures, lieu et adresse. Un rendez-vous **annulé** reste
  affiché jusqu'à sa date : la mention « **Annulé** » et son motif en toutes
  lettres, le reste barré **sans être pâli** (le public venu pour rien est le
  pire cas). Un rendez-vous déplacé dit sa date d'origine.
- **`/rendez-vous/agenda.ics`** : l'**abonnement** à tous les rendez-vous
  publics à venir. Les annulés y partent en `STATUS:CANCELLED`, pour qu'un
  agenda abonné les retire.
- **`/rendez-vous/{id}/agenda.ics`** : « Ajouter à mon agenda » ; 404 pour un
  rendez-vous non annoncé.
- `UID` = `rendez-vous-<id>@<DOMAINE_UID_ICS>` : il **ne change pas** quand
  on déplace le rendez-vous ; `SEQUENCE` = `version`, incrémentée à chaque
  retouche, dit à l'agenda que c'est une mise à jour. Lignes pliées à 75
  octets (RFC 5545).
- Les deux helpers `.ics` (échappement, horodatage UTC) sont une **troisième
  copie** de ceux des tournois et du planning, pour la même raison : un module
  de la base de prêt n'importe ni `tournoi` ni `planning`.
- Le nom de l'association (description du `.ics`) est lu par la **route**
  (`services.nom_association`) et transmis au service.

## 8. Visibilité, journal, formation, clôture, archives

- **Visibilité** : module `rendez_vous` d'`app/modules.py`, libellé « Nos
  rendez-vous », **désactivé par défaut** (patron de la tombola) : une
  association sans rendez-vous, et toute base existante, ne voient rien
  changer. Pas `jamais_public`. Elle ne règle que la page publique et ses
  `.ics` (et le lien « Nos rendez-vous » des menus) ; l'écran du bureau garde
  sa garde en propre.
- **Journal** : module `rendez_vous`, actions énumérées dans
  `docs/conception-journal.md`. Un identifiant en `ref`, au plus un nombre en
  `objet` ; jamais un nom de lieu, un intitulé ni un motif.
- **Formation** : tout est **gardé** à la réinitialisation
  (`formation._vider_base_pret`), comme les éditions : ce sont des réglages du
  bureau, sans donnée personnelle. Sauf la **fréquentation**, qui n'est pas un
  réglage mais ce qu'on a compté pendant l'exercice : remise à « pas encore
  compté ».
- **Clôture de fin d'événement** : ne touche à rien du module.
- **Archives** : les trois tables sont dans la base de prêt, copiée entière
  par les sauvegardes ; rien à faire.

## 9. La fréquentation (lot 2)

Le bureau veut un **total pour le bilan et les dossiers de subvention**, la
**tendance**, et une idée de la fidélisation **sans donnée personnelle**.
Code : `app/frequentation.py`.

### 9.1 Le modèle : deux totaux, NULL n'est pas 0

Deux colonnes **nullables** de `rendez_vous`, `presents` et
`premieres_venues`, ajoutées dans le `CREATE TABLE` **et** par
`_MIGRATIONS_COLONNES` (`app/db.py`) : la table existe déjà sur toute base
qui a fait tourner le lot 1. Une base d'avant reçoit NULL partout et se
comporte comme avant. Une table à part (une ligne par rendez-vous) n'aurait
rien apporté de plus.

**NULL veut dire « pas encore compté », qui n'est pas 0** : un bilan qui
confondrait les deux mentirait au dossier. Les deux colonnes sont NULL
ensemble ou renseignées ensemble ; des contraintes `CHECK` refusent un
nombre négatif et plus de premières venues que de présents. Aucun
horodatage par arrivée, aucune liste : des totaux. Compter ne touche ni
`retouche` ni `version` (le `.ics` public n'en dit rien).

### 9.2 Compter

Deux façons, un seul chiffre stocké (arbitrage 14 de la série) :

- **le compteur**, sur la fiche d'un rendez-vous (bloc « Fréquentation ») et,
  en tête de l'accueil du module, sur **le rendez-vous en cours** (« En ce
  moment ») : « + 1 présent », « − 1 présent », « + 1 première venue »,
  « − 1 première venue ». Une première venue compte aussi un présent ;
  chaque « − » défait le « + » de sa ligne ; « − 1 présent » quand tous
  sont des premières venues baisse les deux. Chaque appui est un envoi de
  formulaire, **incrément atomique** en SQL (`COALESCE(presents, 0) + 1`)
  sous `services.transaction` : deux téléphones ne s'écrasent jamais
  (testé sur deux connexions). Retour sur le même écran, ancré sur le
  compteur, le chiffre relu en base dans une phrase `role="status"` placée
  **sous** les boutons — au-dessus, sa hauteur variable déplaçait les
  boutons d'un appui à l'autre (vu à l'essai réel). Boutons de 56 px de
  haut, deux par ligne, le « + » à droite ;
- **le total saisi** (« Saisir le total » : Présents, Dont première venue,
  **Enregistrer**), à la fin, le lendemain ou pour corriger. Premières
  venues vides : 0. Les deux champs vidés : retour à « pas encore compté »,
  seul moyen d'effacer un comptage fait par erreur.

**Rendez-vous en cours** : non annulé, d'**une heure avant le début** (on
installe, les premiers arrivent) à **trois heures après la fin** (on compte
en rangeant), cherché de la veille au lendemain (minuit). Deux à la fois :
les deux. Déduit de l'horaire, jamais d'une bascule à oublier ouverte.

**Ne jamais bloquer** — une phrase et une issue, jamais une erreur brute :
« − » à 0 ne change rien et le dit ; borne de **5 000** (assez pour un
événement extérieur, au-delà c'est une faute de frappe) ; total refusé
(nombre illisible, négatif, au-delà de la borne, premières venues sans
présents ou plus nombreuses qu'eux) : formulaire rempli, phrase par champ,
`aria-invalid` ; rendez-vous **annulé** : on ne compte pas, la phrase
propose **Rétablir le rendez-vous** ; rendez-vous **futur** (après
aujourd'hui et pas encore en cours) : pas de compteur — ainsi
`_retirer_futurs` ne peut jamais effacer un comptage ; **supprimer** un
rendez-vous compté reste possible, la confirmation cite le chiffre qui part
avec lui.

### 9.3 Le bilan

`/admin/rendez-vous/bilan`, **séparé de `/stats`** (qui reste celui de
l'événement et ne change pas). Période : deux dates, ou un raccourci —
**12 derniers mois** (le mois en cours et les onze d'avant, entiers, par
défaut), **Année** en cours et précédente (les dossiers de subvention),
**Saison** en cours et précédente, de septembre à août. Une date illisible
ou des dates inversées : une phrase, jamais une erreur.

Sur les rendez-vous **non annulés** de la période : rendez-vous comptés,
pas encore comptés (listés, avec **Compter** vers leur fiche), à venir ;
total des présents, moyenne par rendez-vous **compté**, premières venues et
leur part. Les mêmes **par mois** (graphique en barres empilées,
`docs/ui-composants.md` § 20, tableau dessous), **par lieu réel** (un
rendez-vous déplacé compte pour son nouveau lieu), **par rendez-vous
régulier** (les ponctuels regroupés à part) et **par type**. Les annulés
sont dénombrés à part, même comptés avant leur annulation. Un groupe sans
rendez-vous compté affiche « — », jamais 0.

**Exports** : Excel (Synthèse, Par mois, Par lieu, Par rendez-vous
régulier, Par type, Rendez-vous) et PDF d'une page pour un dossier
(synthèse, graphique, par mois, par lieu). Le nom de l'association et la
couleur sont lus par la route.

### 9.4 Journal, formation, clôture

- Journal : la saisie d'un total et sa remise à « pas encore compté »
  (`ref` = l'identifiant), les exports (`objet` = le format). **Pas le
  compteur** : un geste répété des dizaines de fois par soirée noierait la
  supervision.
- Formation : les comptages reviennent à « pas encore compté », les
  rendez-vous restent. Clôture de fin d'événement : rien ne bouge.
- Accès : garde unique du module, admins seulement. Ni la page publique ni
  les `.ics` ne lisent ces chiffres.

## 10. Ce que le module ne fait pas

- Aucun prêt, aucune pochette.
- Aucune liste nominative, aucune donnée personnelle : la fréquentation est
  un total par rendez-vous, jamais une personne.
- Aucun envoi d'e-mail, aucune publication automatique sur un réseau social.

## 11. À venir (série soirees)

- **Lot 3 — Jeux joués** : les emplacements d'un rendez-vous (celui du lieu,
  plus les valises), « Joué ce soir » au scan et liste de fin de soirée,
  hors de la table des prêts.
- **Lot 4 — Valises** : sortie datée à part, contenu figé au départ, contrôle
  au retour, manquants vers le carnet de maintenance.
- **Lot 5 — Kit de publication** : visuel d'un rendez-vous et du programme du
  mois, texte à copier, partage natif ; aucune API tierce.
