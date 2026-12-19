# Conception — Module « rendez-vous » (hors événement)

Série « soirees », lots 1 à 4. Ce document décrit **ce qui est livré** ; les
lots suivants de la série sont résumés en fin de document (« À venir »). Les
exemples sont **fictifs** (« Le Bar du Coin », « La Médiathèque ») : les vrais
lieux d'une association sont des données saisies en base, jamais du code, des
tests, de la documentation ni des captures.

Code : `app/rendez_vous.py` (services), `app/frequentation.py` (compter et
bilan), `app/jeux_rendez_vous.py` (jeux), `app/valises.py` (sorties de
valise), `app/routes/rendez_vous.py` (routes), tables dans `app/models.py`.
Tests : `tests/test_rendez_vous.py`, `tests/test_frequentation.py`,
`tests/test_jeux_rendez_vous.py`, `tests/test_valises.py`.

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
  rangés les jeux de ce lieu** (servi au lot 3, § 10).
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
- **`rendez_vous_emplacements`** et **`rendez_vous_jeux_joues`** — les
  jeux (§ 10).
- **`sorties_valise`**, **`sorties_valise_rendez_vous`** et
  **`sorties_valise_contenu`** — les sorties de valise (§ 11).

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

**Pas depuis l'accueil `/`** (lot accueil-2) : la page la plus vue du site
n'écrit rien. Son bloc « Prochains rendez-vous » lit ce qui existe
(`lister(..., limite=3)`). Il ne manque un rendez-vous que si personne n'a
ouvert la page publique, l'abonnement, le calendrier du bureau, les valises
ni le kit depuis un moment : la marque couvre alors moins loin que les trois
prochains (un mois sans visite peut suffire à priver l'accueil du troisième
rendez-vous d'un régulier mensuel ; il faut près de trois mois pour le
vider). Un agenda abonné, qui relit l'abonnement de lui-même, suffit à
l'éviter.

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
le réactiver les recrée — les dates, pas les emplacements ajoutés à ces
rendez-vous ni leurs liens aux sorties de valise, partis avec eux
(`ON DELETE CASCADE`). D'où une page de confirmation qui en dit le nombre
et un bouton rouge (série admin, lot 9).

**Supprimer** n'est proposé que pour un ponctuel, ou pour une occurrence
**à venir** d'un régulier, après une case à cocher. Une occurrence supprimée
n'est pas recréée par `preparer` (sa date est déjà couverte) ; elle peut
l'être si la règle du régulier change ensuite. Pour prévenir le public, on
**annule** plutôt : le rendez-vous reste affiché, barré.

## 5. Les écrans du bureau

Tableau de bord de l'administration, groupe **« Rendez-vous »** (« Hors
événement » jusqu'au lot menu-admin-1, qui l'a remonté en deuxième place,
sous « Jeux et boîtes » : le bureau l'ouvre toute l'année), **deux
entrées** depuis le lot agenda-4 (arbitrage 3 de la série agenda) :
**Calendrier des rendez-vous** (`/admin/rendez-vous`, consulter) puis
**Créer des rendez-vous** (`/admin/rendez-vous/creer`, créer), avant
**Valises** et **Bilan des rendez-vous**. Proposées même module désactivé :
le bureau prépare, puis l'administrateur ouvre la page au public. Le titre de chaque page est
le libellé de son entrée (`admin_menu.ENTREES`).

- **Calendrier des rendez-vous** : **En ce moment** (le compteur du
  rendez-vous en cours) en tête, quelle que soit la période ; puis les
  filtres **Période :** (**À venir**, par défaut, ou **Passés** — l'ancienne
  page `/admin/rendez-vous/passes` y redirige), **Lieu :** et **Type :**
  (une ligne à partir de deux valeurs dans la période, composant
  `_liens_filtre.html`), la recherche **Rechercher un rendez-vous** (titre
  affiché ou nom du lieu, sans casse ni accents, filtrée en Python : la
  saisie n'atteint pas le SQL, n'est ni conservée ni journalisée) ; puis un
  repli par lieu (`<details>`, nom du lieu en `<h2>`, nombre de rendez-vous
  et prochain — dernier pour les passés), **fermé dès deux lieux**, ouvert
  d'office pour un seul lieu, un filtre de lieu ou une recherche ; dans
  chaque lieu, les rendez-vous par mois (`<h3>`) avec le pavé de date
  d'agenda-2, leurs étiquettes (Annulé, Non annoncé, Déplacé, Ponctuel ; la
  fréquentation pour les passés) et **Gérer**. « À venir » montre TOUS les
  rendez-vous à venir (un ponctuel au-delà des trois mois des réguliers
  compris). Un paramètre illisible est ignoré ; une combinaison qui ne
  laisse rien dit quels filtres sont posés, avec **Retirer le filtre …**
  pour chacun. Coût fixe : une lecture des rendez-vous de la période, une
  des lieux, regroupement en Python (61 instructions SQL pour 20
  rendez-vous sur trois lieux, mesuré au lot).
- **Créer des rendez-vous** : **Rendez-vous réguliers**, le bouton **Créer
  un rendez-vous régulier** EN TÊTE puis leur liste (**Modifier** ; sous
  **Autres actions**, **Archiver…**, qui mène à une page de confirmation ;
  **Réactiver** pour un régulier archivé) ; **Ajouter un rendez-vous**
  (ponctuel) ; **Gérer les lieux**. Tout geste sur un régulier (créer,
  modifier, archiver, réactiver, régulier disparu) revient ici avec sa
  phrase ; un geste sur un rendez-vous daté (supprimer, rendez-vous
  disparu) et le compteur reviennent au calendrier. Les formulaires d'un
  régulier, d'un ponctuel et la page des lieux relèvent de cette entrée
  (`aussi`), la fiche d'un rendez-vous relève du calendrier.
- **Lieux** : nom, adresse, emplacement des jeux sur place (menu des
  emplacements actifs, ou « Aucun ») ; ▲ ▼ pour l'ordre ; sous
  **Modifier**, **Enregistrer** puis **Archiver** ou **Réactiver**
  (immédiats) ; **Ajouter le lieu**.
- **Un rendez-vous** (« Gérer ») : **Déplacer ou modifier** (date, heures,
  lieu, type, intitulé pour un ponctuel, annonce publique), **Annuler le
  rendez-vous** (motif court, publié, facultatif) ou **Rétablir le
  rendez-vous**, **Supprimer le rendez-vous** (case de confirmation, en
  dernier dans « Actions définitives »). Ordre de la fiche : fréquentation et
  jeux d'abord (les gestes du soir), puis emplacements, valises, publication,
  « Déplacer ou modifier », « Annuler », et le définitif.
- **Ajouter un rendez-vous** : le même formulaire, pour un ponctuel.
- **Heures au quart d'heure** (lot agenda-4) : dans ces deux formulaires,
  **Heure de début** et **Heure de fin** sont des listes des 96 quarts
  d'heure (`_rdv_heure.html`, `rendez_vous.heures_proposees`), pas
  `<input type="time" step="900">`, que Safari sur iPhone ignore. Même nom
  de champ, même valeur `HH:MM` : `lire_heure` accepte toujours toute heure
  valide. Une heure en base hors quart d'heure (20:10) est ajoutée à sa
  place dans la liste, choisie, et s'enregistre telle quelle. Valeurs
  proposées d'office inchangées : 20:00 – 23:00 pour un régulier, 14:00 –
  17:00 pour un ponctuel. Le formulaire des séances de l'événement
  (`creneau_fiche.html`) reste à la minute.
- **Valises**, **Communication** (« Programme du mois » jusqu'au lot
  menu-admin-1 : l'outil change de nom, pas ce qu'il produit) et **Bilan des
  rendez-vous** sont trois entrées du même groupe (§ 11, § 12 et § 9.3) ;
  le programme du mois s'atteint
  aussi depuis le calendrier et la fiche d'un rendez-vous (entrée ajoutée le
  2026-12-16, à la demande de Simon : il n'était atteint que par ces liens).
  Ces trois pages, et la fiche d'un rendez-vous, gardent un lien
  **← Calendrier des rendez-vous** (une fois chacune) ; la page des lieux et
  le formulaire d'ajout, **← Créer des rendez-vous** : le fil mène à
  l'administration et le bandeau latéral n'existe que sur un grand écran
  (série admin, lot 10). Libellé et adresse lus dans `entrees_admin`
  (globale des gabarits), jamais recopiés.

**Ne jamais bloquer.** Date illisible, heure vide ou impossible, lieu archivé
entre-temps, régulier sans lieu actif : une phrase par champ (`role="alert"`)
et le formulaire revient **rempli**. Un lieu archivé reste affiché, marqué,
sur les rendez-vous qui le portent, et reste choisissable pour eux. Un
rendez-vous disparu entre-temps ramène au calendrier avec une phrase ; un
régulier disparu, à la page de création.

## 6. Accès : la garde unique

Tout ce qui écrit, et tout l'écran du bureau, appelle **une seule garde**,
`app/routes/rendez_vous.py::_garde`. Elle accepte la **session admin** et,
depuis le lot bureau-2, la **session bureau** (`admin_auth.bureau_ou_admin`) :
tout le module est dans le périmètre du bureau, et c'est bien cette fonction
qui a changé, pas les routes. Le jour d'un rôle « bénévole permanent »
(chantier à part, non ouvert), on la changera de même.

Forme : celle de `routes/admin.py::_garde` (une redirection vers la
connexion, appelée en tête de fonction), et non une dépendance FastAPI : un
bureau non technicien doit tomber sur la connexion, pas sur une erreur 403 ;
une dépendance ne protégerait rien de plus (le corps d'un formulaire est lu
avant les dépendances) ; et `tests/test_gardes_routes.py`, où elle est
enregistrée, sait la reconnaître.

**Retour après connexion.** La session admin dure 8 h, en mémoire, et se perd
à chaque redémarrage (la session bureau, elle, dure et ne passe pas par ce
retour : la connexion du bureau mène toujours au tableau de bord). La garde
transmet la page demandée (`/admin?suite=…`) ;
après une lecture, la connexion y ramène ; après un envoi de formulaire, elle
ramène à l'accueil du module. `admin_auth.suite_sure` n'accepte qu'un chemin
**local** de l'administration (`/admin` ou `/admin/…`) : jamais une URL
absolue, `//`, une barre inverse, `..` ni un caractère de contrôle
(redirection ouverte, injection d'en-tête). Les autres routes
d'administration gardent leur `_garde` (administrateur seul) ou
`_garde_bureau`, qui ramènent à l'écran de connexion sans page de retour.

## 7. La page publique et le calendrier

- **`/rendez-vous`** : les rendez-vous à venir **annoncés publiquement**,
  regroupés par mois ; type, titre (intitulé, sinon nom du régulier, sinon le
  type), date et heures, lieu et adresse. Un rendez-vous **annulé** reste
  affiché jusqu'à sa date : la mention « **Annulé** » et son motif en toutes
  lettres, le reste barré **sans être pâli** (le public venu pour rien est le
  pire cas). Un rendez-vous déplacé dit sa date d'origine.
- **Calendrier-liste** (lot agenda-2) : page élargie, une carte par mois et
  les rendez-vous en grille de cartes (une colonne au téléphone), chacun avec
  un **pavé de date** (« jeu. 17 déc. ») masqué aux lecteurs d'écran, qui
  lisent la date en toutes lettres. Lot agenda-6 : la date n'est plus
  répétée à l'œil (type et heures seuls, la date en `sr-only`) ; l'adresse
  du lieu, en petit, est un lien vers la carte (`rendez_vous.url_carte`,
  recherche Google Maps « nom, adresse » ; le serveur n'appelle rien, c'est
  le visiteur qui suit le lien) ; l'abonnement est en **bas** de page, un
  lien discret y mène depuis l'en-tête.
- **Accueil `/`** (lot accueil-2) : bloc « Prochains rendez-vous », les
  trois premiers rendez-vous de la page publique (annulés compris), avec la
  même carte (`_rdv_carte.html`) mais sans ses jeux, et un lien « Voir tous
  les rendez-vous ». Même visibilité que la page pour ce visiteur (rien en
  « discret » pour le public) ; masqué les jours de l'événement. Lu dans la
  connexion que la route ouvre déjà : aucune ouverture de plus.
- **Filtres** `?lieu=<id_lieu>` et `?type=<type>` : les valeurs présentes
  parmi les rendez-vous affichables (un lieu archivé qui porte encore un
  rendez-vous à venir compris) ; une ligne n'existe, et un paramètre ne
  s'applique, qu'à partir de **deux** valeurs, et commence alors par
  « Tous » (pastilles, lot agenda-6). Paramètre illisible ou inconnu :
  ignoré. Une combinaison qui ne laisse rien le dit et offre de retirer
  chaque filtre. Les `.ics` ignorent ces filtres.
- **Les jeux d'un rendez-vous** (`jeux_rendez_vous.jeux_publics`, trois
  requêtes quel que soit le nombre de rendez-vous) : des **titres** au parc,
  rangés à ses emplacements, séparés entre ceux du **lieu** et ceux
  **apportés** (emplacements ajoutés). Pour un rendez-vous non annulé qui en
  a : le lien **« Voir les jeux »** vers `url_catalogue_lieu` (domicile dans
  `routes/catalogue.py`) quand le catalogue appliquera ce filtre (lieu actif
  relié à un emplacement qui porte au moins un jeu, module visible pour ce
  visiteur) ; la phrase « plus N jeux apportés pour ce rendez-vous » quand
  des jeux apportés n'y sont pas ; la liste repliée « Les N jeux sur place »
  (tous, apportés compris) jusqu'à `SEUIL_JEUX_REPLIES` (20) titres ; sans
  lien ni liste, le nombre seul. Module en **« discret »** : un visiteur n'a
  pas le lien (le catalogue ignorerait `?lieu=` pour lui, arbitrage
  d'agenda-1) mais garde la liste. Jamais le nom d'un emplacement, ni « Joué
  ce soir », ni la fréquentation.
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

`/admin/rendez-vous/bilan`, titre **Bilan des rendez-vous** (celui de son
entrée de menu), **séparé de `/stats`** (qui reste celui de l'événement et
ne change pas). Page d'ordinateur, lisible sans casse au téléphone : ses
tableaux et son graphique défilent dans leur cadre, la page ne déborde pas. Période : deux dates, ou un raccourci —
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

## 10. Les jeux d'un rendez-vous (lot 3)

On n'y prête jamais : les jeux rangés sur place sont joués sur place. Le
bureau veut savoir **quels jeux sont disponibles** à un rendez-vous et
**lesquels y ont servi**. Code : `app/jeux_rendez_vous.py`.

### 10.1 Le modèle

- **`rendez_vous_emplacements`** `(id_rendez_vous, id_emplacement)`, clé
  primaire sur le couple : les emplacements **ajoutés** (une valise, une
  armoire de plus). Celui du **lieu n'y est pas recopié** : il se lit à
  chaque fois sur `lieux_rendez_vous.id_emplacement`. Relier un lieu à un
  autre emplacement suit donc pour tous ses rendez-vous, et la table ne
  porte que les ajouts. Recopier à la création aurait figé la liste : un
  lieu relié après coup n'aurait rien changé à ses rendez-vous déjà créés
  (trois mois d'avance). Une seule fonction dit « les emplacements de ce
  rendez-vous » (`emplacements`) : celui du lieu d'abord, puis les ajouts ;
  un emplacement archivé y reste affiché.
- **`rendez_vous_jeux_joues`** `(id_rendez_vous, id_exemplaire, note_le)`,
  clé primaire sur le couple : on veut savoir **quels** jeux servent, pas
  compter les parties ; un double scan ne compte pas deux fois. Ni état ni
  pochette : **jamais la table `prets`**, aucune statistique de l'événement
  ne bouge (`/stats` identique, testé).
- Clés étrangères : `ON DELETE CASCADE` depuis `rendez_vous` (supprimer un
  rendez-vous emporte ses ajouts et ses notes ; la confirmation le dit) ;
  sans cascade vers `exemplaires` et `emplacements_rangement` (une boîte se
  retire, un emplacement s'archive ; supprimer définitivement un emplacement
  porté par un lieu ou un rendez-vous est refusé avec une phrase).

Les jeux **disponibles** sont les boîtes au parc rangées (contexte local) à
l'un de ces emplacements.

### 10.2 Noter un jeu joué

- **Au scan.** Le bureau scanne une boîte avec le scanner de LudoteX et
  arrive sur `/pret/{id}`. Pour une **session admin** pendant un
  **rendez-vous en cours** (§ 9.2, `frequentation.rendez_vous_en_cours`,
  réutilisée), l'écran propose **« Joué ce soir »** en action principale, à
  la place des actions de prêt ; **« Prêt et retour »** (lien secondaire,
  `?pret=1`) redonne l'écran habituel. Le libellé dit **« Joué
  aujourd'hui »** quand le rendez-vous commence avant 17 h : il se règle sur
  l'**heure**, pas sur le type (une intervention qui commence à 20 h se dit
  « ce soir »). Deux rendez-vous en cours : un bouton chacun, l'écran
  demande lequel. Le jeton seul ne voit rien de neuf, et le geste
  (`POST /admin/rendez-vous/{id}/joue`) est derrière la garde unique.
- Après le geste, **retour au scanner**, caméra prête, avec la phrase
  `role="status"` (« « Catan » noté comme joué ce soir. »). Entre deux
  boîtes : un scan, un appui, deux écrans. Déjà noté : la phrase le dit,
  rien ne change. **Annuler cette note**, en un geste, depuis la
  confirmation. Un jeu rangé dans aucun emplacement du rendez-vous est
  **accepté** ; la phrase ajoute « Ce jeu n'est pas rangé à ce lieu. » et
  propose **« Le ranger à « … » »** (l'emplacement du lieu), un bouton
  direct plutôt qu'un détour par le mode rangement.
- **Le QR ouvert par l'appareil photo** mène à `/jeu/{id}` : le même bouton
  y paraît, pour la même session admin, au-dessus de « Prêter / rendre ce
  jeu » ; le public ne voit jamais rien de plus.
- **En fin de rendez-vous**, sur sa fiche, **Jeux joués** : les jeux de ses
  emplacements, un `<fieldset>` par emplacement, une case par boîte (cochée
  si déjà notée), puis les boîtes **notées hors de ses emplacements** ; et
  **Enregistrer**. Formulaire sans JS : cocher ajoute, décocher retire. Seule
  la **différence** avec l'affichage s'écrit (le formulaire porte les cases
  cochées à l'affichage) : une boîte notée au scan par un autre téléphone
  pendant qu'on remplit la liste n'est pas décochée. La liste se remplit le
  jour même et après ; pas pour un rendez-vous futur ni annulé. Une boîte
  retirée du parc n'y paraît plus, ses notes passées restent.
- **Jeux disponibles**, sur la fiche : l'emplacement du lieu (rappelé, il se
  change sur l'écran des lieux), les emplacements ajoutés (**Retirer**), et
  **Ajouter un emplacement** (les actifs). Un lieu sans emplacement : la
  phrase le dit et renvoie à l'écran des lieux.

### 10.3 Le mode rangement pendant un rendez-vous

Il range au **local**, quelle que soit la bascule `rangement_contexte` :
`docs/conception-rangement.md` § 4.a. Ordre du scan inchangé : mode
rangement actif → le scan affecte ; sinon `/pret/{id}`, où paraît « Joué ce
soir ».

### 10.4 Le bilan des jeux et la vue commune

- Bilan des rendez-vous, section **Jeux**, même période : **les plus joués**
  (nombre de rendez-vous où le jeu l'a été, date du dernier ; vingt à
  l'écran, tous dans l'Excel) et, par emplacement de ces rendez-vous, les
  jeux **jamais joués**. Seulement les rendez-vous non annulés où au moins
  un jeu a été noté : un rendez-vous où personne n'a rien noté ne dit pas
  qu'aucun jeu n'a servi, et la page le dit. Excel : deux feuilles, « Jeux
  les plus joués » et « Jeux jamais joués ». **Le PDF n'en dit rien** : c'est
  la pièce d'un dossier de fréquentation, d'une page.
- **Vue commune** sur la fiche d'un jeu côté bureau (`/admin/jeu/…`, bloc
  « Prêts et rendez-vous ») : ses prêts à l'événement (toutes éditions, ni
  tournoi, ni démo, ni erreur de prêt : la règle des statistiques) et le
  nombre de rendez-vous où il a été joué, avec la date du dernier. Sans
  graphique.

### 10.5 Journal, formation, clôture

- Journal : ajout et retrait d'un emplacement (`objet` = son identifiant),
  enregistrement de la liste (`objet` = les deux nombres). Pas « Joué ce
  soir », ni son annulation : gestes répétés, comme le compteur.
- Formation : les jeux joués sont des données, vidés ; les emplacements
  ajoutés sont un réglage du bureau, gardés. Clôture : rien ne bouge.

## 11. Les sorties de valise (lot 4)

Code : `app/valises.py` ; routes dans `app/routes/rendez_vous.py`, sous la
garde unique ; écrans `/admin/rendez-vous/valises…`. Une valise part avec
ses jeux pour une intervention ou un événement extérieur ; ce sont les seuls
jeux qui quittent le local hors événement. **Jamais la table `prets`** :
une boîte partie en valise n'est pas « sortie » au sens du comptoir, l'écran
de prêt et `/stats` l'ignorent.

### 11.1 Le modèle

Trois tables de la base de prêt, `CREATE TABLE IF NOT EXISTS` :

- `sorties_valise` : `id_emplacement` (la valise), `depart_le` et
  `retour_le` en **jours locaux** — la valise part la veille ou couvre
  plusieurs jours, ses dates ne sont pas celles d'un rendez-vous ;
  `retour_le` reste NULL tant que le contrôle n'est pas terminé. Index
  unique partiel : **une seule sortie en cours par valise**.
- `sorties_valise_rendez_vous` : une sortie couvre **un ou plusieurs**
  rendez-vous. Supprimer un rendez-vous retire la liaison (CASCADE), jamais
  la sortie, qui peut en couvrir d'autres et dont le contrôle a de la valeur
  seul ; une sortie sans rendez-vous reste affichée.
- `sorties_valise_contenu` : le contenu **figé** au départ, une ligne par
  boîte, avec `etat_retour` (NULL = pas encore revenu, `revenu`,
  `manquant`, `retrouve`), `etat_le` et `id_signalement` (le signalement
  créé au carnet pour ce manquant). Cascade depuis la sortie ; aucune vers
  `exemplaires`, `emplacements_rangement` ni `signalements`.
  `services.TABLES_CODE_DE_BOITE` la porte (libération d'un QR éphémère).

**Quels emplacements peuvent partir : tous.** Aucune marque « valise » dans
`emplacements_rangement` : ce serait un réglage de plus, et une étagère ne
part jamais d'elle-même. Le menu propose les emplacements actifs qui ne sont
pas déjà partis, avec leur nombre de jeux (« vide » sinon). Un emplacement
qui a des sorties ne se supprime plus (il s'archive), comme celui qu'un lieu
ou un rendez-vous porte ; la phrase du refus le dit.

**Lien avec les jeux d'un rendez-vous.** Rattacher une sortie à un
rendez-vous **ajoute** la valise à ses emplacements par
`jeux_rendez_vous.ajouter_emplacement`, réutilisée ; `emplacements` (la
seule fonction qui dit les emplacements d'un rendez-vous, § 10.1) n'a pas
changé. Détacher ne retire pas l'emplacement : le bureau le retire sur la
fiche du rendez-vous s'il le veut.

### 11.2 Le départ

« Faire partir une valise » : la valise, la date de départ (aujourd'hui par
défaut), les rendez-vous concernés parmi ceux du jour et à venir (non
annulés, trois mois), pré-cochés depuis la fiche d'un rendez-vous. Le
contenu est figé : les boîtes **au parc** dont l'emplacement local est la
valise. La confirmation dit combien de jeux partent et propose **Imprimer la
liste**.

- **Valise vide** : aucune sortie n'est créée (elle n'aurait rien à
  contrôler) ; la phrase le dit et renvoie au rangement.
- **Valise déjà partie** : pas de seconde sortie ; la phrase mène à la
  sortie en cours.
- **Boîte au prêt ouvert** (oubli au comptoir) : elle part quand même ; la
  phrase le signale. `prets` est seulement lue, pour le dire.
- **Corriger** : la date et les rendez-vous. **Jamais de « refigeage »** du
  contenu : s'il faut le reprendre, **Annuler la sortie** (permis tant
  qu'aucun jeu n'a été contrôlé) et la refaire. C'est une **suppression**
  (la sortie, son contenu figé et ses rattachements partent, CASCADE) :
  en dernier sur la fiche, dans « Actions définitives », case dans le
  formulaire et bouton rouge ; sans case, la fiche revient avec le message
  sous la case, rien n'est supprimé ni journalisé ; une sortie déjà
  contrôlée dit son refus dans la même zone (série admin, lot 10).
  Ordre de la fiche : en-tête, Manquants, Contenu au départ, Corriger,
  Rouvrir le contrôle, Actions définitives.

La **liste imprimable** (`exports.valise_pdf`, sur le patron de
`signalements_pdf`) : valise, dates, rendez-vous, puis une ligne par jeu
avec une case à cocher, triée par nom de jeu puis code (l'ordre où on lit
les boîtes en vidant la valise). Une page A4 pour une valise ordinaire (une
vingtaine de jeux, testé). Nom de l'association et couleur lus par la
route ; aucun logo.

### 11.3 Le contrôle du retour

Un **écran de contrôle avec son propre scanner** (`admin_valise_retour.html`,
patron de `transfert_scan.html`) : il pose
`data-scan-cible="/admin/rendez-vous/valises/<id>/retour/"`, prioritaire
sur le mode rangement. Chaque scan ouvre `GET …/retour/<code>`, qui marque
la boîte **revenue** et réaffiche l'écran, caméra prête, avec l'avancée
(« 6 sur 8 revenus », `role="status"`) et la liste de ce qui reste.
**Écriture par GET, idempotente**, comme `/scanner/ranger` : rejouer
l'adresse ne change rien de plus. Le mode rangement n'est pas le bon outil
(il réaffecte l'emplacement, qui l'est déjà, et ne connaît pas la sortie) ;
l'écran dédié ne laisse rien d'actif derrière lui.

- **Sans caméra** : la saisie du code (résolue comme au scanner, puis la
  même adresse que le scan), et une case par jeu avec **Enregistrer** —
  seule la différence avec l'affichage s'écrit, comme la liste de fin du
  § 10.2.
- **Boîte en trop** (hors de la liste figée) : jamais refusée ; la phrase le
  dit et propose **La ranger dans la valise** en un geste (la liste figée ne
  change pas). Boîte inconnue : phrase, rien d'écrit. **Déjà revenue** :
  la phrase le dit, rien ne change.
- **Terminer le retour** : ce qui n'a pas été scanné passe en
  **manquant**, `retour_le` est posé (jamais avant le départ). Avant, une
  phrase le rappelle (« 2 jeux pas encore revenus : ils seront notés
  manquants »).
- **Rouvrir le contrôle** : les manquants redeviennent « pas encore
  revenus », les retrouvés « revenus ». Refusé dès qu'un manquant a été
  signalé au carnet, ou si la valise est repartie depuis.
- Une boîte **retirée du parc** pendant la sortie reste dans la liste
  figée ; son retour se contrôle quand même.

### 11.4 Les manquants

Sur la fiche de la sortie, chaque manquant a ses issues :

- **Retrouvé** : `retrouve`, avec la date ; possible des jours après. Un
  manquant scanné à l'écran de contrôle après le retour terminé est aussi
  retrouvé.
- **Toujours manquant** : **rien n'est écrit** ; c'est l'état d'un manquant
  tant qu'on n'a rien fait, il reste affiché ici et au bilan. Un « vu le … »
  ne servirait à aucune décision.
- **Signaler** : un signalement au carnet par `services.creer_signalement`
  (qui se greffe sur la transaction ouverte). **Catégorie** choisie parmi
  les actives et validée par la route ; s'il n'y en a aucune, le
  signalement part sans catégorie (patron « pochette pas vide »), jamais
  refusé. **Texte généré**, jamais saisi : « Manquant au retour de « valise
  2 », sortie du 29 novembre 2026. » — il ne désigne personne. Une boîte
  déjà signalée pour cette sortie ne l'est pas deux fois.

Un manquant scanné **plus tard** au comptoir ou au scanner n'est pas
intercepté : l'écran de prêt reste inchangé.

### 11.5 Bilan, journal, formation, clôture

- Bilan des rendez-vous, section **Valises**, sur la même période (jour de
  départ) : sorties, jeux partis, revenus, manquants, retrouvés, et la liste
  des manquants non retrouvés. Une feuille Excel (`FEUILLE_VALISES`). Le PDF
  n'en dit rien : c'est la pièce d'un dossier de fréquentation.
- Journal : `valise_partie` (`objet` = l'identifiant de la valise),
  `valise_sortie_modifiee`, `valise_sortie_annulee`, `valise_retour_termine`
  (`objet` = le nombre de manquants), `valise_retour_rouvert`,
  `valise_manquant_retrouve` et `valise_manquant_signale` (`objet` =
  l'identifiant de la boîte) ; `ref` = l'identifiant de la sortie. Jamais le
  nom d'une valise ni le texte d'un signalement. **Pas chaque boîte scannée
  au retour**, ni les cases : gestes répétés.
- Formation : les sorties sont des données, vidées (avant `signalements` et
  `exemplaires`). Clôture : rien ne bouge.

## 12. Le kit de publication (lot 5)

`app/kit_publication.py` (dessin et textes, sans connexion), routes dans
`app/routes/rendez_vous.py`, gabarits `_kit_publication.html` (macros),
`_kit_script.html` (script) et `admin_rendez_vous_publier.html`.

Le bureau annonce ses rendez-vous sur un réseau social et dans sa lettre
d'information. **Le kit prépare, le bureau publie** : aucune API de réseau
social, aucun jeton tiers, aucun envoi d'e-mail. Une API de réseau social
demanderait une application validée par la plateforme et un jeton par
association : incompatible avec un outil que d'autres associations
reprennent.

### 12.1 Ce qu'il propose

- Sur la **fiche d'un rendez-vous**, section « Publier » : les trois gestes
  dans l'ordre (copier le texte, partager l'image, coller le texte), le
  texte de l'annonce, le choix du format, l'aperçu du visuel, « Partager
  l'image » (ou « Télécharger l'image »), le texte alternatif.
- **Programme du mois**, sur la page **Communication**
  (`/admin/rendez-vous/publier?mois=AAAA-MM&format=`) :
  mois courant et suivant proposés (tout mois jusqu'à l'horizon de trois
  mois est accepté ; au-delà, retour au mois courant avec une phrase). Les
  rendez-vous publics **non annulés**, à partir d'aujourd'hui ; la page dit
  combien sont écartés (annulés, non annoncés).
- **Pour la lettre** : le programme avec ses deux liens (page publique,
  abonnement `.ics`), et chaque lien seul, copiables.

Selon l'état du rendez-vous (`kit_publication.etat_kit`, dans cet ordre) :
**passé**, une phrase ; **non annoncé**, une phrase et **Annoncer
publiquement** (le formulaire de modification existant, pré-rempli, en un
geste) ; **annulé**, un texte « Annulé » à copier, **sans visuel** (une
affiche se partage et se lit comme une annonce) ; sinon le kit entier. Le
rendez-vous du jour s'annonce encore.

### 12.2 Les visuels

PNG dessinés par Pillow **à la demande et en mémoire** (`Visuel.png`, un
`BytesIO`) : rien n'est écrit sur disque, testé. Deux formats : **carré
1080 × 1080** (publication, affichée entière dans le fil) et **vertical
1080 × 1920** (story). Servis derrière `_garde`, `Cache-Control: private,
max-age=300` : l'aperçu et le bouton de partage, qui récupère la même
adresse, ne la dessinent qu'une fois.

- **Couleurs** : toutes dérivées de la couleur de thème (`Palette`) —
  bandeau à la couleur choisie, nom de l'association en
  `couleur_texte_sur`, corps en `fond_leger`, texte en noir ou blanc
  calculé, dates et type en `lisible`. Un bandeau qui se confond avec le
  corps (thème blanc ou très pâle, moins de 1,5:1) reçoit un filet à la
  couleur d'accent. Contrastes mesurés sur six thèmes limites (blanc, noir,
  jaune pâle, très sombre, rouge vif, défaut) : 4,5:1 au moins partout.
- **Mise en page** : retour à la ligne aux espaces (un mot trop long est
  coupé au caractère), puis réduction **bornée** de toute l'image (de 100 %
  à 60 %, par pas de 5 %), puis points de suspension. Les boîtes
  englobantes de chaque ligne posée sont vérifiées par les tests.
- **Police** : `app/polices/DejaVuSans.ttf`, la seule versionnée, sans gras :
  la hiérarchie se fait par la taille. Un caractère qu'elle ne dessine pas
  (la plupart des émojis) est **retiré** du texte de l'image, jamais un
  carré vide (`texte_dessinable` compare son dessin à celui d'un point de
  code non attribué). Le texte à copier, lui, le garde.
- **Logo** : celui que l'administrateur a déposé (`logo.logo_regle()`), réduit
  dans un cadre fixe en gardant ses proportions. **Sans logo déposé, aucun
  logo** : le meeple de LudoteX laisserait croire que le logiciel organise
  le rendez-vous ; le nom de l'association, en tête, signe l'image.
- **Programme** : pour chaque rendez-vous, le jour et les heures sur une
  ligne, puis le type, le lieu et l'intitulé sur deux lignes au plus — le
  lieu avant l'intitulé, pour qu'un intitulé long ne l'efface pas ; points
  de suspension au besoin. Au-delà de quatre
  rendez-vous en carré et de sept en vertical (`PAR_IMAGE`), le programme se
  découpe en plusieurs images : une image de 1080 px s'affiche sur environ
  400 px dans un fil de téléphone, rapetisser le texte le rendrait
  illisible. Mois vide : pas d'image, une phrase.
- **Coût** : de 50 à 300 ms par image selon le format et la longueur des
  textes, sur un poste de développement ; pas de cache.

### 12.3 Les textes et le partage

Textes générés (annonce, annulation, programme, lettre, texte alternatif),
sans mot-dièse ni émoji imposé. Affichés dans des zones **modifiables qui
n'appartiennent à aucun formulaire** et n'ont pas d'attribut `name` : rien
ne revient au serveur, ce n'est donc pas une porte.

Script inline, sans dépendance (`_kit_script.html`) ; la page fonctionne
sans lui (lien de téléchargement, texte à sélectionner à la main) :

- **Copier** : `navigator.clipboard.writeText` ; refusé, le texte se
  sélectionne et une phrase dit d'appuyer longuement (`role="alert"`) ;
  succès « Texte copié. » en `role="status"`.
- **Partager** : l'image est récupérée **dès l'affichage** (`fetch`, même
  origine, permis par `connect-src 'self'`), parce que `navigator.share`
  doit être appelé dans le geste même sur iPhone. Si
  `navigator.canShare({files})` l'accepte, le lien « Télécharger l'image »
  devient « Partager l'image ». Partage annulé : rien. Refusé : le lien
  redevient « Télécharger l'image », avec une phrase. Le texte ne part pas
  avec l'image (un réseau social ignore le texte prérempli d'un partage),
  d'où le bouton de copie et l'ordre des trois gestes.
- Aucun changement de nginx : la CSP de production permet `fetch` et les
  scripts inline, et aucun `Permissions-Policy` ne bride le partage.

### 12.4 Journal, bases

Rien n'est journalisé : des lectures. La route lit la couleur de thème, le
nom de l'association, le logo et `BASE_URL`, et les transmet au module, qui
n'ouvre aucune base (testé).

## 13. Ce que le module ne fait pas

- Aucun prêt, aucune pochette.
- Aucune liste nominative, aucune donnée personnelle : la fréquentation est
  un total par rendez-vous, jamais une personne.
- Aucun envoi d'e-mail, aucune publication automatique sur un réseau social :
  le kit de publication (§ 12) prépare, le bureau publie.
