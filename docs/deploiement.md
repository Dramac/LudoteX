# Déploiement — application de prêt de jeux (étape 10)

Guide pour mettre l'application en ligne sur un VPS, en HTTPS, à l'usage de
quelqu'un qui n'est **pas développeur**. Un script (`deploy/install.sh`)
automatise la quasi-totalité des étapes ; ce guide explique quoi faire avant,
pendant et après son exécution.

> Ce guide part du principe que quelqu'un (le bureau, un prestataire...) a
> déjà souscrit un VPS et un nom de domaine. Le choix de l'hébergeur reste à
> la charge de l'association qui déploie l'application.

---

## 0. Ce qu'il faut avoir en main avant de commencer

- Un **VPS** Debian 12 ou Ubuntu 22.04 (ou plus récent), avec un accès **SSH**
  (identifiant, adresse IP, et soit un mot de passe soit une clé fournis par
  l'hébergeur).
- Un **nom de domaine** (ou sous-domaine) déjà réservé, par exemple
  `jeux.monasso.fr`, avec son enregistrement DNS **A** (et **AAAA** en IPv6 si
  disponible) pointant vers l'adresse IP du VPS. C'est l'hébergeur du domaine
  (souvent différent du VPS) qui permet de régler ça, dans une section
  généralement appelée « zone DNS » ou « gestion DNS ».
- Les **ports 80 et 443 ouverts chez l'hébergeur**, en plus du port SSH.
  Beaucoup d'hébergeurs placent devant le VPS un pare-feu qui leur est propre,
  réglé depuis leur interface web (« pare-feu réseau », « groupe de
  sécurité », « firewall »). Le script d'installation ouvre le pare-feu **de
  la machine** (`ufw`), mais il n'a aucune prise sur celui-là. Tant que le
  port 80 y est fermé, Let's Encrypt ne peut pas joindre le serveur et le
  certificat HTTPS n'est pas délivré.
- Une **adresse e-mail** valide (sert uniquement aux alertes de renouvellement
  du certificat HTTPS, envoyées par Let's Encrypt).
- Le **mot de passe** que l'on souhaite donner à l'espace d'administration du
  site (`/admin`) — à choisir dès maintenant, il sera demandé pendant
  l'installation.

Avant d'aller plus loin, vérifier que le domaine pointe déjà vers le VPS
(remplacer par le vrai domaine) :

```bash
dig +short jeux.monasso.fr
```

Le résultat doit être l'adresse IP du VPS. Si ce n'est pas encore le cas,
attendre la propagation DNS (de quelques minutes à quelques heures) avant
l'étape du certificat HTTPS — le reste de l'installation peut se faire entre
temps.

---

## 1. Se connecter au VPS

Depuis un ordinateur (Mac/Linux : Terminal ; Windows : PowerShell ou
[PuTTY](https://www.putty.org/)) :

```bash
ssh root@ADRESSE_IP_DU_VPS
```

(remplacer `ADRESSE_IP_DU_VPS` par l'IP fournie par l'hébergeur ; sur certains
hébergeurs le premier utilisateur n'est pas `root` mais `debian`/`ubuntu` — se
référer à l'e-mail de bienvenue de l'hébergeur). Accepter l'empreinte du
serveur si demandé, puis saisir le mot de passe (ou la clé sera utilisée
automatiquement).

Une fois connecté, toutes les commandes ci-dessous se tapent **dans ce
terminal SSH**, sur le serveur.

## 2. Récupérer le code de l'application

```bash
apt update && apt install -y git
git clone https://github.com/Dramac/LudoteX.git
cd LudoteX
```

## 3. Lancer le script d'installation

```bash
sudo ./deploy/install.sh
```

Le script est **interactif** : il pose des questions les unes après les
autres, avec une valeur par défaut entre crochets (appuyer sur **Entrée**
pour la garder). Dans l'ordre :

1. **Domaine** : le nom de domaine préparé à l'étape 0 (ex. `jeux.monasso.fr`).
2. **E-mail** : pour les alertes Let's Encrypt.
3. **Nom de l'association** : affiché dans le bandeau du site (obligatoire,
   pas de valeur par défaut).
4. **Mot de passe administrateur** (saisie masquée, demandée deux fois).
5. **Chemin d'installation** : où vivra le code sur le serveur (par défaut
   `/opt/ludotex` — garder la valeur par défaut sauf besoin particulier).
6. **Chemin des bases SQLite** : où seront stockées les données (par défaut
   `/var/lib/ludotex`).

Un récapitulatif s'affiche avant de continuer — vérifier puis valider.

Le script s'occupe ensuite, tout seul, de :

- installer les paquets système nécessaires (Python 3.11+, nginx, certbot,
  git, sqlite3...) ;
- déployer le code à l'emplacement choisi et générer le fichier `.env` ;
- créer l'environnement Python et installer les dépendances ;
- initialiser les trois bases SQLite (prêt, tournois, planning) et générer un
  jeton bénévole valable une semaine ;
- installer le service systemd (l'application démarre automatiquement, y
  compris après un redémarrage du serveur) ;
- configurer nginx et obtenir le certificat HTTPS Let's Encrypt (si le DNS est
  déjà propagé — sinon le script l'indique et donne la commande à relancer
  plus tard) ;
- proposer de programmer la sauvegarde automatique (à 3h et à 15h, chaque jour).

À la fin, le script affiche :

- l'adresse du site,
- le **lien d'activation bénévole** (`https://.../acces?jeton=...`) à
  partager aux bénévoles le jour de l'événement,
- les commandes pour importer le catalogue de jeux et imprimer les QR codes.

**Durée** : quelques minutes (selon la vitesse du VPS et du réseau).

> Le script peut être relancé sans risque si une étape a échoué : il ne
> réécrase pas un `.env` déjà en place sans redemander confirmation, et les
> autres étapes (paquets, service, nginx) sont sans effet si déjà en place.

## 4. Importer le catalogue de jeux

```bash
cd /opt/ludotex   # ou le chemin choisi à l'étape 3
sudo -u pretjeux .venv/bin/python -m scripts.import_csv chemin/vers/catalogue.csv
```

Le fichier CSV peut être envoyé sur le serveur avec `scp` depuis
l'ordinateur qui le possède :

```bash
scp catalogue.csv root@ADRESSE_IP_DU_VPS:/opt/ludotex/
```

L'import est **idempotent** (peut être relancé, met à jour sans dupliquer).

## 5. Vérifier que tout fonctionne

Depuis un navigateur, en remplaçant par le vrai domaine :

- `https://jeux.monasso.fr/sante` → doit afficher `{"statut":"ok","version":"…"}`,
  avec le numéro de la version installée.
- `https://jeux.monasso.fr/catalogue` → le catalogue s'affiche (vide tant que
  l'étape 4 n'est pas faite).
- `https://jeux.monasso.fr/admin` → se connecter avec le mot de passe défini
  pendant l'installation.
- **Déposer le logo de l'association** : `/admin/identite` → « Logo de
  l'association ». Il ne s'installe PAS par copie de fichier sur le serveur —
  le dossier `app/static/img/` est versionné, un fichier posé là serait écrasé
  au prochain `git pull`. Le dépôt écrit dans `data/`, à côté des bases, et
  fabrique du même coup l'icône d'onglet. Tant que rien n'est déposé, c'est le
  logo du logiciel (LudoteX) qui s'affiche. PNG, JPEG ou WebP ; **pas de SVG**
  (voir `app/logo.py` pour la raison).
- Ouvrir sur un smartphone le **lien d'activation bénévole** affiché à la fin
  du script (ou depuis `/admin` → Accès bénévole → partager le lien), puis
  tester un scan depuis `/scanner`.
- **En-têtes de sécurité** (durcissement nginx du 24/07/2026, SEC-01) —
  vérifier qu'ils sont bien présents une fois le certificat HTTPS obtenu :
  ```bash
  curl -sI https://jeux.monasso.fr/ | grep -iE 'strict-transport|frame-options|content-type-options|referrer-policy|content-security-policy'
  ```
  Les cinq lignes doivent apparaître. Elles apparaissent aussi sur une page
  d'administration (`curl -sI https://jeux.monasso.fr/admin/jeux`, qui répond
  par une redirection vers la connexion : les en-têtes y sont quand même),
  avec **une seule différence attendue** : la Content-Security-Policy y
  ajoute, dans `img-src`, l'hôte des images de BoardGameGeek (images des
  boîtes proposées par « Chercher sur BGG » ; celle d'un jeu déjà relié est
  une copie servie par le site lui-même). Ouvrir ensuite `/live`, `/scanner`,
  `/admin/jeton`, `/admin/etiquettes` et `/tournoi/<id>/gerer` dans un
  navigateur, console développeur ouverte (F12 → onglet Console) : aucune
  ligne « Refused to... » ni « … violates the following Content Security
  Policy directive » (formulation récente de Chrome) ne doit apparaître
  (signe que la Content-Security-Policy bloquerait quelque chose que
  l'application utilise réellement). En cas de souci, voir « En cas de problème » plus bas.
- **Secrets absents des logs nginx** (SEC-02) — après avoir ouvert le lien
  d'activation bénévole (`?jeton=...`), vérifier qu'il n'apparaît PAS en
  clair dans le journal d'accès du site (un fichier par site, voir « Journaux
  d'accès nginx » au § 8) :
  ```bash
  sudo grep "jeton=" /var/log/nginx/ludotex-access.log   # ne doit rien renvoyer
  sudo grep "code="  /var/log/nginx/ludotex-access.log   # idem, une fois le planning testé
  ```
  (site de formation : `/var/log/nginx/ludotex-formation-access.log`).
  Si une ligne ressort quand même, vérifier que `sudo nginx -T` affiche bien
  les deux `map`/`log_format` `ludotex_*` (ou `ludotexformation_*` sur le
  site de formation) — un fichier `sites-available` mal recopié ou un
  ancien lien symbolique dans `sites-enabled` peut faire tourner une
  configuration périmée malgré un `git pull` à jour.
- **Secrets absents de journald** (PROD-03) — l'application ne journalise pas
  les requêtes (`--no-access-log` dans les deux unités) : nginx le fait déjà,
  secrets retirés. Après avoir ouvert le lien d'activation, les deux comptes
  doivent valoir `0` :
  ```bash
  journalctl -u ludotex --since "15 min ago" --no-pager | grep -c "jeton="
  journalctl -u ludotex --since "15 min ago" --no-pager | grep -c "code="
  ```
  Un nombre non nul : l'unité installée n'a pas l'option. Comparer
  `/etc/systemd/system/ludotex.service` à `deploy/ludotex.service` (le
  contrôle de report de `update.sh` le signale aussi).

## 6. QR définitifs

**Une fois le domaine confirmé et le DNS/HTTPS actifs**, imprimer les
étiquettes définitives (le QR encode l'URL du domaine — ne pas imprimer
avant cette étape, sous peine de devoir tout réimprimer si le domaine change) :

```bash
cd /opt/ludotex
sudo -u pretjeux .venv/bin/python -m scripts.generate_qr --planche --grille 8x2
# le PDF qr/planche-qr.pdf encode https://jeux.monasso.fr/jeu/<id>
```

Ou depuis l'espace admin (`/admin/etiquettes`) pour une sélection de jeux à
la carte.

> **Déposer le logo AVANT ce tirage.** Sans logo déposé (étape 5), les
> étiquettes portent un cadre « LOGO » vide : c'est délibéré — on n'imprime pas
> le logo du logiciel sur les boîtes d'une association — mais cela se corrige
> mal une fois sept cents étiquettes collées.

## 7. Sauvegarde de la base

Si acceptée pendant l'installation, une sauvegarde automatique est programmée
**deux fois par jour, à 3h et à 15h** (heure du serveur), tous les jours de
l'année, par un minuteur systemd, `ludotex-sauvegarde.timer`. Deux passages
plutôt qu'un : pendant un événement de deux jours, une seule sauvegarde par
nuit exposait jusqu'à 24 heures de prêts à une panne du serveur.

### Vérifier qu'elle tourne — le résultat, pas la configuration

> **Ne pas se fier à la présence d'une tâche programmée.** De juillet à
> septembre 2026, `crontab -l` a affiché chaque jour une tâche de sauvegarde
> qui échouait chaque nuit sans le moindre message : pas une archive de nuit en
> sept semaines. Une tâche affichée ne prouve rien ; seule une archive récente
> le prouve.

**Le matin** (et l'après-midi d'un jour d'événement), deux commandes à copier
telles quelles.

**1. Le dernier passage du minuteur :**

```bash
systemctl status ludotex-sauvegarde.service --no-pager
```

*Si tout va bien*, on lit, entre autres :

```
     Active: inactive (dead) since Mon 2026-09-14 03:00:02 UTC; 5h ago
TriggeredBy: ● ludotex-sauvegarde.timer
    Process: 12345 ExecStart=/opt/ludotex/deploy/sauvegarde.sh /opt/ludotex (code=exited, status=0/SUCCESS)
```

« inactive (dead) » est **normal** : la sauvegarde dure quelques secondes, puis
s'arrête. Ce qui compte : l'heure, peu après le dernier passage prévu (03:00
ou 15:00), et `status=0/SUCCESS`.
Les dernières lignes reprennent ce que le script a écrit, dont
`Sauvegarde créée : …`.

*Si ce n'est pas le cas* :

- `Active: failed` ou un `status=` autre que `0/SUCCESS` : la sauvegarde a été
  lancée et a échoué. La raison est dans
  `sudo journalctl -u ludotex-sauvegarde --since yesterday --no-pager`.
- `Unit ludotex-sauvegarde.service could not be found.` : le minuteur n'est pas
  installé sur ce serveur. Voir `docs/notes-de-deploiement.md`, section de la
  version qui l'introduit.
- une date antérieure au dernier passage prévu : le minuteur n'a pas tourné.
  Vérifier `systemctl list-timers ludotex-sauvegarde.timer` : une ligne doit
  afficher la prochaine exécution (03:00 ou 15:00) et la dernière ;
  « 0 timers listed. » veut dire que le minuteur n'est pas actif.

**2. Une sauvegarde de routine de moins de 14 heures :**

```bash
sudo find /var/lib/ludotex/sauvegardes -name 'ludotex-backup-*.zip' -mmin -840
```

*Si tout va bien*, au moins une ligne, par exemple
`/var/lib/ludotex/sauvegardes/ludotex-backup-20260913-150001.zip` :
`20260913` est la date, `150001` l'heure, **15:00:01**. `-mmin -840` ne garde
que les archives modifiées depuis moins de 840 minutes, soit 14 heures : deux
passages sont espacés de 12 heures, plus deux heures de marge. C'est le même
critère que le bloc « Sauvegarde » de la supervision.

**Le nom dit la nature de l'archive.** `ludotex-backup-…` est réservé à la
sauvegarde de routine ; les deux autres archives que reçoit ce dossier portent
leur propre nom : `avant-mise-a-jour-…` (posée par `update.sh` avant chaque
mise à jour) et `avant-restauration-…` (posée par l'application avant chaque
restauration). Un dossier plein d'archives ne prouve donc pas que la sauvegarde
automatique tourne ; **une archive `ludotex-backup-…` de moins de 14 heures,
si.**

> Deux exceptions à connaître. Les mises à jour faites **avant** la version qui
> a introduit ces noms ont laissé leur archive sous le nom `ludotex-backup-…` :
> elles tournent avec les sauvegardes de routine et en sortent d'elles-mêmes.
> Et une sauvegarde lancée **à la main** sans troisième argument (commande de
> test plus bas) est une sauvegarde de routine.

*Si ce n'est pas le cas* : aucune ligne veut dire qu'au moins un passage n'a
rien produit — reprendre la commande 1. Si le serveur était éteint à l'heure
prévue, la sauvegarde manquée est lancée à son redémarrage, et l'archive porte
alors l'heure du démarrage : elle compte, son âge suffit.

**Sans accès au serveur**, l'administrateur lit la même information dans
`/admin/supervision`, bloc « Sauvegarde » : la date et l'âge de la dernière
sauvegarde de **routine** (les filets sont affichés à part), en « Attention »
au-delà de 14 heures (`SEUIL_AGE_SAUVEGARDE`, `app/supervision.py`). Toutes les
archives du dossier se téléchargent depuis `/admin/donnees`, section « Archives
du serveur ».

> L'heure est celle du serveur, souvent réglé en UTC : 03:00 et 15:00 UTC,
> c'est 5h et 17h à Paris en été, 4h et 16h en hiver (`timedatectl` affiche le
> fuseau).
>
> La rotation garde les **60** sauvegardes de routine les plus récentes : un
> mois, à deux par jour.

### Ce que contient une archive

Chaque sauvegarde est une archive `.zip` regroupant les **trois bases** (prêt,
tournois, planning) — directement restaurable depuis l'espace admin
(`/admin/donnees` → « Sauvegarde complète — restaurer », dans « Actions
définitives » : choisir le fichier, cocher la case « Je
remplace toutes les données par cette sauvegarde », puis **Restaurer**).

> **Dossier sensible (SEC-11)** : `deploy/install.sh` pose
> `$DATA_DIR/sauvegardes` en **0700, propriétaire du service** — ces
> archives contiennent les trois bases en clair, dont les noms et contacts
> du planning et les numéros de pochette des prêts en cours au moment de
> chaque sauvegarde. Ce même dossier reçoit aussi les **filets de sécurité
> automatiques** : `avant-mise-a-jour-*.zip` (posés par `update.sh`) et
> `avant-restauration-*.zip` (posés par l'application juste avant chaque
> restauration). À chaque passage, `deploy/sauvegarde.sh` garde les 30
> sauvegardes de routine les plus récentes et supprime les filets de plus de
> 30 jours ; les règles vivent dans `app/sauvegarde.py`
> (`purger_archives`). Vérifier les permissions :
> ```bash
> ls -ld /var/lib/ludotex/sauvegardes   # doit afficher drwx------ pretjeux pretjeux
> ```

Pour une copie **hors serveur** (recommandé, protège contre une panne du VPS
lui-même) : installer `rclone`, configurer une cible (Nextcloud, Google
Drive...), puis décommenter la ligne `rclone copy` dans
`deploy/sauvegarde.sh`. Test manuel d'une sauvegarde (elle compte comme une
sauvegarde de routine ; ajouter `avant-mise-a-jour` en troisième argument pour
un simple filet) :

```bash
sudo -u pretjeux /opt/ludotex/deploy/sauvegarde.sh /opt/ludotex /var/lib/ludotex/sauvegardes
```

Cette même commande sert à **mesurer la taille réelle** d'une archive
(utile pour ROB-03, ci-dessous) :

```bash
ls -lh /var/lib/ludotex/sauvegardes/ludotex-backup-*.zip | tail -1
```

> **Taille max d'un envoi (ROB-03)** : `client_max_body_size` vaut `20m`
> dans `deploy/nginx-ludotex.conf` (relevé depuis `5m` le 24/07/2026, qui ne
> laissait aucune marge pour la restauration d'un zip des 3 bases).
> L'application borne elle-même chaque envoi, **en dessous** de cette valeur :
> 15 Mo pour une archive (et 200 Mo une fois ses bases décompressées), 8 Mo
> et 20 000 lignes pour un catalogue, 2 Mo pour un logo. Un fichier trop gros
> reçoit donc la page de l'écran, avec un message, plutôt que l'erreur brute
> de nginx. Au-delà de 20 Mo, nginx refuse lui-même, mais avec une page
> statique qui dit quoi faire (`app/static/envoi-trop-volumineux.html`,
> `error_page 413` des deux fichiers nginx). Si la mesure ci-dessus approche durablement 15 Mo, remonter
> **ensemble** `client_max_body_size` (dans les deux fichiers nginx) et
> `TAILLE_MAX_ARCHIVE` (`app/sauvegarde.py`) ; `tests/test_envois_bornes.py`
> vérifie leur ordre.

### Ce que les archives ne contiennent pas : `.env`

Les archives portent les trois bases — le jeton bénévole et le mot de passe
administrateur y survivent, ils vivent en base. Elles ne portent **pas** le
fichier `.env`, et c'est voulu : il contient des secrets, et n'a rien à faire ni
dans git, ni dans une archive que l'administrateur peut télécharger.

Mais **`BASE_URL` est figée par les QR déjà imprimés**, et elle n'existe que dans
le `.env` de ce serveur. Si le serveur est perdu, il faut la redonner **au
caractère près**, `https://` et sous-domaine compris, sans quoi les
étiquettes collées sur les boîtes ne mènent plus nulle part.

**Consigne, à faire une fois puis à chaque modification du `.env`** : conserver
`BASE_URL` — idéalement **tout le `.env`** — **hors du serveur**, dans le
gestionnaire de mots de passe de l'association. Pour l'afficher :

```bash
sudo cat /opt/ludotex/.env
```

Le copier dans une note sécurisée du gestionnaire ; ne jamais l'envoyer par
courriel ni le déposer dans un dossier partagé. Même consigne pour
`/etc/ludotex-formation.env` si le site de formation est installé.

## 7bis. Site de formation (optionnel)

À la fin de son déroulement, `deploy/install.sh` propose d'installer aussi un
**site de formation** : une SECONDE INSTANCE de l'application (même code),
avec ses propres bases jetables, un bandeau et un filigrane bien visibles, et
un bouton pour réinitialiser ses données — pensé pour former les nouveaux
bénévoles sans risque de toucher aux vraies données. Détails et usage
quotidien : `docs/mode-formation.md`.

Si accepté, le script demande un **sous-domaine** dédié (défaut :
`formation.<domaine principal>` — ex. `formation.jeux.monasso.fr`, à
enregistrer en DNS comme le domaine principal), puis s'occupe de tout :
bases séparées (`<chemin des bases>-formation`), service systemd
`ludotex-formation` (port 8100, en parallèle du service `ludotex` existant),
bloc nginx + certificat HTTPS pour ce sous-domaine, peuplement des données de
démonstration, et ajout du lien correspondant au tableau de bord admin de la
production (`FORMATION_URL` dans le `.env` principal).

La configuration de cette instance tient dans **son propre fichier**,
`/etc/ludotex-formation.env`, et dans lui seul : son service le désigne à
l'application (`LUDOTEX_ENV_FILE`), et le `.env` de la production n'est jamais
lu, même s'il vit dans le même dossier de code. L'accès bénévole y est ouvert
(`PRET_TOKEN=` vide). Détails : `docs/mode-formation.md`, « Principe ».

Pour l'installer après coup (script déjà passé sans cette étape) : relancer
`sudo ./deploy/install.sh` en conservant le `.env` existant — l'étape « Site
de formation » est reproposée à chaque exécution. Le `.env` conservé, le script
ne redemande pas le chemin des bases : il le lit dans `DATABASE_PATH`, comme
`update.sh`, et les bases de formation vont à côté.

Relancé sur un serveur qui a **déjà** un site de formation, le script
**conserve** `/etc/ludotex-formation.env` par défaut (il demande s'il faut
l'écraser, réponse par défaut : non) : une ligne ajoutée à la main, comme
`FORMATION_CATALOGUE_CSV` décommentée (`docs/mode-formation.md`), n'est plus
perdue. Conservé, le fichier dit lui-même où sont les bases de formation et
quelle est l'adresse du site : le script les y relit et propose cette adresse
à la question du sous-domaine. Une réponse différente est signalée — le fichier
n'est pas modifié, `BASE_URL` est alors à corriger à la main.

## 8. Mises à jour ultérieures

Quand du nouveau code a été **poussé sur GitHub** (nouvelle fonctionnalité,
correctif), un script s'occupe de tout sur le serveur — sauvegarde préalable
des trois bases, récupération du code, dépendances, migrations, redémarrage et
vérification :

```bash
cd /opt/ludotex
sudo ./deploy/update.sh
```

Le script fait une **sauvegarde de sécurité avant toute modification** : en cas
de souci après la mise à jour, on peut restaurer cet état depuis
`/admin/donnees`. Le schéma des bases se met à jour tout seul (migrations
automatiques et sans perte de données).

**Avant de lancer le script**, lire `docs/notes-de-deploiement.md` : il porte,
version par version, les gestes que `update.sh` ne fait pas.

**À la fin, deux vérifications :**

- **étape 6** — chaque instance répond sur `/sante`, et avec **quelle
  version** : le numéro doit être celui du code récupéré, sinon le script le
  signale. Le port est lu dans l'unité systemd installée ;
- **étape 7, le contrôle de report** — `scripts/controle_report.py` compare le
  serveur au dépôt (unités systemd, fichiers nginx, clés de `.env`, tâche de
  sauvegarde, paquets, permissions) et nomme chaque écart. Il **ne modifie
  rien** et **ne peut pas faire échouer** la mise à jour : un écart se reporte
  à la main, après décision. Le détail de ce qu'il vérifie, et de ce qu'il ne
  vérifie pas, est dans `docs/notes-de-deploiement.md`.

> Équivalent manuel, si besoin de dépanner une étape précise (le `git pull` se
> fait sous l'utilisateur `pretjeux`, propriétaire du dossier — sinon git
> refuse pour « dubious ownership ») :
>
> ```bash
> cd /opt/ludotex
> sudo -u pretjeux deploy/sauvegarde.sh /opt/ludotex /var/lib/ludotex/sauvegardes
> sudo -u pretjeux git pull --ff-only
> sudo -u pretjeux .venv/bin/pip install -r requirements.txt
> sudo systemctl restart ludotex
> sudo systemctl status ludotex
> sudo -u pretjeux .venv/bin/python scripts/controle_report.py   # lecture seule
> ```

### Mettre à jour la configuration nginx

`update.sh` ne touche **jamais** à nginx : le fichier que nginx lit est une
copie posée dans `/etc/nginx/sites-available/` au moment de l'installation.
Une mise à jour qui modifie `deploy/nginx-*.conf` demande donc ce geste en
plus. Deux choses le rappellent : la section de la version dans
`docs/notes-de-deploiement.md`, et le contrôle de report de l'étape 7
d'`update.sh`, qui signale tout fichier nginx du dépôt différent de sa copie
installée — domaine et lignes de certbot mis de côté.

**Ne pas reporter les lignes à la main.** On réinstalle le fichier du dépôt,
puis on laisse `certbot --nginx` réinstaller ses propres lignes SSL par-dessus,
sans réémettre le certificat. C'est reproductible, et ça ne laisse rien
diverger.

Trois fichiers, trois noms installés — le contrôle de report associe
`deploy/nginx-<nom>.conf` à `/etc/nginx/sites-available/<nom>` :

| Fichier du dépôt | Installé sous | Valeurs à substituer |
|---|---|---|
| `deploy/nginx-ludotex.conf` | `ludotex` | domaine `pret.example.fr`, chemin `/opt/ludotex` |
| `deploy/nginx-ludotex-formation.conf` | `ludotex-formation` | domaine `formation.pret.example.fr`, chemin `/opt/ludotex` |
| `deploy/nginx-attrape-tout.conf` | `attrape-tout` | aucune |

**Le chemin d'installation est le même pour les deux sites** : la formation
tourne sur le code de la production. Ne jamais remplacer `ludotex` par
`ludotex-formation` dans un chemin : `/opt/ludotex-formation` n'existe pas.

**Les valeurs propres au serveur s'écrivent UNE fois, à l'étape 0**, dans
des variables que les commandes suivantes réutilisent. Aucune commande qui
écrit sur le serveur ne porte de valeur à remplacer à la main : un exemple
recopié tel quel (incident du 2026-10-14 : `server_name <domaine réel>;`
installé, lignes HTTPS perdues, révélé seulement au rechargement suivant) est
arrêté par `valeur_ok` avant d'écrire quoi que ce soit. Les variables ne
vivent que le temps de la session SSH : **après une reconnexion, refaire
l'étape 0** — sans elle, les commandes d'écriture refusent de partir.

**Production :**

```bash
# 0. les valeurs de CE serveur : l'adresse du site telle que le navigateur
#    l'affiche, sans https:// (remplacer ADRESSE-DU-SITE-A-REMPLACER), et le
#    dossier d'installation (/opt/ludotex, sauf installation particulière)
DOMAINE=ADRESSE-DU-SITE-A-REMPLACER
INSTALL=/opt/ludotex
valeur_ok() { case "$1" in ""|*" "*|*"<"*|*">"*|*/*|*:*|*example*|*REMPLACER*) echo "STOP : « $1 » n'est pas une adresse de site. Reprendre l'étape 0." >&2; return 1;; esac; }
valeur_ok "$DOMAINE" && [ -d "$INSTALL/deploy" ] && echo "OK : site $DOMAINE, code dans $INSTALL"
#    à voir : la ligne « OK : … » avec la bonne adresse. Sinon, ne pas continuer.

# 1. sauvegarder l'existant, HORS /etc/nginx, avant tout
sudo mkdir -p /root/sauvegarde-nginx
sudo cp -a /etc/nginx/sites-available/ludotex \
           /root/sauvegarde-nginx/ludotex.$(date +%Y%m%d-%H%M%S)

# 2. installer le fichier du dépôt, en substituant les deux valeurs
#    (mêmes `sed` que deploy/install.sh, étape 7)
sudo cp "$INSTALL/deploy/nginx-ludotex.conf" /etc/nginx/sites-available/ludotex
[ -d "$INSTALL/deploy" ] && sudo sed -i "s#/opt/ludotex#$INSTALL#g" /etc/nginx/sites-available/ludotex
valeur_ok "$DOMAINE" && sudo sed -i "s/pret\.example\.fr/$DOMAINE/g" /etc/nginx/sites-available/ludotex
sudo grep -n 'example\.fr' /etc/nginx/sites-available/ludotex   # ne doit RIEN afficher
sudo grep -n 'server_name' /etc/nginx/sites-available/ludotex   # une seule ligne
sudo grep -c "server_name $DOMAINE;" /etc/nginx/sites-available/ludotex   # doit afficher 1

# 3. tester — SANS recharger (voir l'avertissement ci-dessous)
sudo nginx -t

# 4. certbot réinstalle les lignes SSL et recharge lui-même.
#    Répondre 1 (« reinstall this existing certificate »), jamais 2.
valeur_ok "$DOMAINE" && sudo certbot --nginx -d "$DOMAINE" --redirect

# 5. confirmer
sudo nginx -t && sudo systemctl reload nginx
```

Si le `grep -c` de l'étape 2 n'affiche pas `1`, **ne pas aller plus loin** :
le site en service n'a encore rien vu (nginx n'a pas rechargé). Reprendre à
l'étape 0, ou remettre la sauvegarde de l'étape 1 (« En cas de problème »).

**Formation** — les mêmes étapes, écrites en entier parce que les deux
substitutions ne sont pas celles de la production. Le fichier de la formation
porte `formation.pret.example.fr` : lui appliquer le `sed` de la production
(`pret\.example\.fr`) produirait `formation.` suivi de l'adresse de
formation, un nom qui ne désigne rien, et le `grep 'example\.fr'` ne le
verrait pas. C'est le `grep -c` du `server_name` qui le voit.

```bash
# 0. les valeurs de CE serveur : l'adresse du site de FORMATION, en entier,
#    sans https:// (remplacer ADRESSE-FORMATION-A-REMPLACER) ; le dossier
#    d'installation est celui de la production (la formation n'a pas le sien)
DOMAINE_FORMATION=ADRESSE-FORMATION-A-REMPLACER
INSTALL=/opt/ludotex
valeur_ok() { case "$1" in ""|*" "*|*"<"*|*">"*|*/*|*:*|*example*|*REMPLACER*) echo "STOP : « $1 » n'est pas une adresse de site. Reprendre l'étape 0." >&2; return 1;; esac; }
valeur_ok "$DOMAINE_FORMATION" && [ -d "$INSTALL/deploy" ] && echo "OK : site $DOMAINE_FORMATION, code dans $INSTALL"

# 1. sauvegarder l'existant
sudo mkdir -p /root/sauvegarde-nginx
sudo cp -a /etc/nginx/sites-available/ludotex-formation \
           /root/sauvegarde-nginx/ludotex-formation.$(date +%Y%m%d-%H%M%S)

# 2. installer — motif `formation\.pret\.example\.fr`, comme deploy/install.sh
sudo cp "$INSTALL/deploy/nginx-ludotex-formation.conf" /etc/nginx/sites-available/ludotex-formation
[ -d "$INSTALL/deploy" ] && sudo sed -i "s#/opt/ludotex#$INSTALL#g" /etc/nginx/sites-available/ludotex-formation
valeur_ok "$DOMAINE_FORMATION" && sudo sed -i "s/formation\.pret\.example\.fr/$DOMAINE_FORMATION/g" /etc/nginx/sites-available/ludotex-formation
sudo grep -n 'example\.fr' /etc/nginx/sites-available/ludotex-formation   # ne doit RIEN afficher
sudo grep -n 'server_name' /etc/nginx/sites-available/ludotex-formation   # une seule ligne
sudo grep -c "server_name $DOMAINE_FORMATION;" /etc/nginx/sites-available/ludotex-formation   # doit afficher 1

# 3. tester — SANS recharger
sudo nginx -t

# 4. certbot — répondre 1
valeur_ok "$DOMAINE_FORMATION" && sudo certbot --nginx -d "$DOMAINE_FORMATION" --redirect

# 5. confirmer
sudo nginx -t && sudo systemctl reload nginx
```

Le dossier d'installation est le même dans les deux blocs (`/opt/ludotex`
par défaut : le `sed` du chemin ne change alors rien, il reste sans danger).

**Attrape-tout** — pas de domaine, pas de chemin, pas de certbot : il ne porte
aucune ligne SSL, et le recharger ne retire rien aux deux autres sites.

```bash
sudo cp -a /etc/nginx/sites-available/attrape-tout \
           /root/sauvegarde-nginx/attrape-tout.$(date +%Y%m%d-%H%M%S)
sudo cp /opt/ludotex/deploy/nginx-attrape-tout.conf /etc/nginx/sites-available/attrape-tout
sudo nginx -t && sudo systemctl reload nginx
```

Sa **première** installation — qui désactive aussi le site `default` de
Debian — est un geste à part, décrit dans `docs/notes-de-deploiement.md`
(version qui l'introduit).

> **Ne pas recharger nginx entre les étapes 2 et 4.** Le fichier du dépôt
> écoute en `80` et ne porte aucun bloc 443 (certbot les ajoute). Le recharger
> sans ses lignes SSL fait perdre au site son HTTPS : avec l'attrape-tout en
> place, les visiteurs HTTPS voient une **connexion refusée** ; sans lui, ils
> tombent sur **un autre site et son certificat** (celui de l'instance de
> formation, le cas échéant) — avertissement de sécurité, puis mauvais site.
> `nginx -t` ne fait que lire le fichier, il n'applique rien : entre les
> étapes 2 et 4 la configuration en service reste l'ancienne, intacte. Comme
> certbot recharge lui-même une fois les lignes 443 réécrites, l'opération se
> fait **sans aucune fenêtre de coupure**.

Sur une installation qui porte aussi le site de formation, faire les deux
fichiers **l'un après l'autre, la formation d'abord** : geste identique sur un
site dont l'indisponibilité ne coûte rien, ce qui valide la manœuvre avant de
toucher à la production.

### Journaux d'accès nginx

Chaque site écrit dans **son propre fichier** :
`/var/log/nginx/ludotex-access.log` pour la production,
`/var/log/nginx/ludotex-formation-access.log` pour la formation. Le
`logrotate` de Debian les tourne chaque jour et en garde 14, comme tout
fichier `/var/log/nginx/*.log`. `/var/log/nginx/access.log` ne reçoit plus
que les redirections HTTP → HTTPS ; l'attrape-tout ne journalise rien. Les
jetons d'activation et codes personnels n'y figurent jamais (SEC-02(a)) ;
les adresses IP des visiteurs, si : droits `640`, groupe `adm`.

### Quand l'application est arrêtée

nginx sert alors lui-même la page `app/static/indisponible.html`, avec le code
`502` : elle dit aux bénévoles de continuer sur papier (procédure complète dans
le wiki, « Si le site ne répond plus »). La page fait partie du code : une
mise à jour ordinaire la met à jour, sans geste nginx.

## 9. En cas de problème

- **Le site ne répond pas** : `sudo systemctl status ludotex` puis
  `sudo journalctl -u ludotex -e` (dernières lignes de log).
- **« LudoteX ne démarre pas : la base des tournois n'a pas pu passer aux
  créneaux »** (sortie de l'étape 4 d'`update.sh`, ou journal du service) :
  la migration de la base des tournois a refusé, et **n'a rien modifié**.
  LudoteX refuse de démarrer plutôt que d'afficher un programme vide.
  Si le message est apparu pendant `update.sh`, la mise à jour s'est arrêtée
  avant le redémarrage : l'ancien service tourne encore, mais le code sur le
  disque est déjà le nouveau, et un redémarrage (ou une panne) le ferait
  échouer. L'instance de formation migre sa propre base à son démarrage :
  le même message s'y lit par `sudo journalctl -u ludotex-formation -e`, et
  l'étape 6 d'`update.sh` signale qu'elle n'est pas active. Dans tous les
  cas :
  1. revenir au code de la version qui tournait (son numéro se lit sur
     `/apropos`, ou dans la sortie d'`update.sh`) et redémarrer :
     ```bash
     cd /opt/ludotex
     sudo -u pretjeux git checkout vX.Y.Z      # la version d'avant
     sudo systemctl restart ludotex
     ```
     *À voir :* `/sante` répond, avec l'ancienne version. La base, intacte,
     est relue telle qu'avant ;
  2. garder la sauvegarde `avant-mise-a-jour-….zip` prise à l'étape 1
     d'`update.sh` (dossier des sauvegardes) : elle n'est pas nécessaire
     puisque la base n'a pas changé, mais c'est le filet ;
  3. transmettre le message complet (la ligne « Cause : ») à la personne qui
     maintient LudoteX. Une fois le correctif publié, revenir sur la branche
     (`sudo -u pretjeux git checkout main`) puis relancer
     `sudo ./deploy/update.sh`.
- **Erreur nginx** : `sudo nginx -t` (vérifie la configuration) puis
  `sudo systemctl reload nginx`.
- **Certificat HTTPS manquant ou expiré** :
  `sudo certbot --nginx -d jeux.monasso.fr -m contact@monasso.fr`
  (le renouvellement est normalement automatique, `certbot` programme sa
  propre tâche).
- **Le certificat HTTPS n'est pas délivré** (certbot échoue, souvent sur un
  délai dépassé ou une connexion refusée) : Let's Encrypt n'arrive pas à
  joindre le serveur sur le **port 80**. Deux causes, dans cet ordre :
  1. le **DNS** ne pointe pas encore vers le VPS — `dig +short jeux.monasso.fr`
     doit renvoyer son adresse IP ;
  2. le port 80 est fermé **chez l'hébergeur** (§ 0). `sudo ufw status` ne
     montre que le pare-feu de la machine : il peut afficher « Nginx Full »
     autorisé alors que le pare-feu de l'hébergeur, en amont, bloque encore.
     La vérification se fait **depuis un autre appareil** que le serveur :
     ouvrir `http://jeux.monasso.fr/sante` dans un navigateur. Une page qui ne
     charge jamais désigne le pare-feu de l'hébergeur. Le serveur ne peut pas
     faire ce contrôle sur lui-même : une requête vers sa propre adresse ne
     ressort pas, elle aboutit même quand le port est fermé de l'extérieur.

  Une fois la cause levée, relancer la commande `certbot` ci-dessus, ou
  `install.sh` en entier.
- **Mot de passe admin oublié** : pas de récupération par e-mail (aucune
  donnée personnelle stockée). Le mot de passe vit **haché en base** ;
  `ADMIN_PASSWORD` n'est lue qu'une fois, quand la base n'en a encore aucun :
  la modifier dans `.env`, ou relancer `install.sh`, ne change **rien**. Le
  recours est un script, qui remplace le hash en base.

  1. **Sauvegarder d'abord** (« Catalogue et sauvegardes » si quelqu'un a encore
     accès à l'administration, sinon
     `sudo -u pretjeux /opt/ludotex/deploy/sauvegarde.sh /opt/ludotex /var/lib/ludotex/sauvegardes`,
     voir § 7).
  2. Lancer le script **depuis le dossier d'installation** :
     ```bash
     cd /opt/ludotex
     sudo -u pretjeux .venv/bin/python scripts/reinitialiser_mot_de_passe.py
     ```
     Pour l'**instance de formation**, dont le seul fichier d'environnement
     est `/etc/ludotex-formation.env` (jamais le `.env` du dossier) :
     ```bash
     cd /opt/ludotex
     sudo -u pretjeux .venv/bin/python scripts/reinitialiser_mot_de_passe.py --env /etc/ludotex-formation.env
     ```
  3. Le script affiche la **base qu'il va modifier** (`Base visée : …`) :
     vérifier que c'est la bonne (`/var/lib/ludotex/pret-jeux.db` pour la
     production) avant de répondre `o`. Il lit ensuite le nouveau mot de
     passe **au clavier, sans écho**, deux fois ; 8 caractères minimum.
  4. `Mot de passe admin remplacé.` : **aucun redémarrage** nécessaire, le
     nouveau mot de passe est accepté dès la connexion suivante, l'ancien
     refusé. Les sessions déjà ouvertes restent ouvertes jusqu'à leur
     échéance (8 h).

  Si le script répond `Cette base n'existe pas`, il n'a **rien créé** : le
  chemin affiché est faux (mauvais dossier courant, mauvais fichier
  `--env`). Il ne fabrique jamais de base vide à côté de la vraie.
- **« Trop de tentatives » sur la connexion admin** : 10 essais par minute et
  par adresse, sur un compteur **distinct** de celui des activations
  bénévoles (`RATE_LIMIT_PER_MINUTE`, qui ne s'applique pas à `/admin`).
  L'écran indique le délai. Le compteur est en mémoire : un redémarrage du
  service le remet à zéro — c'est un frein, pas un verrouillage.
- **Jeton bénévole expiré** : se reconnecter à `/admin` (le mot de passe
  admin reste valide) → « Accès bénévole » → **Prolonger sans changer le
  lien**. Les téléphones déjà activés reprennent sans rouvrir le lien. Ne
  réinitialiser qu'en cas de fuite du lien : il faudrait le rediffuser.
- **Une page semble cassée après une mise à jour de nginx (SEC-01/02/04/
  ROB-03)** : vérifier d'abord la console développeur (F12 → Console) pour
  une ligne « Refused to... » (ou « … violates the following Content
  Security Policy directive ») liée à la Content-Security-Policy. Pour
  revenir en arrière : **restaurer la sauvegarde horodatée** prise juste
  avant l'installation (§ « Mettre à jour la configuration nginx », qui
  impose de la prendre avant tout geste) —
  ```bash
  ls -l /root/sauvegarde-nginx/
  sudo cp -a /root/sauvegarde-nginx/ludotex.<horodatage> /etc/nginx/sites-available/ludotex
  sudo nginx -t && sudo systemctl reload nginx
  ```
  (adapter pour `ludotex-formation.<horodatage>` si c'est le site de
  formation qui est concerné). Cette sauvegarde porte les lignes ajoutées
  par certbot **et** les valeurs substituées à l'installation (domaine,
  chemin) : la restauration remet donc exactement l'état d'avant, HTTPS
  compris.

  > **Ne jamais récrire le fichier installé depuis l'historique git**
  > (`git show <commit>:deploy/nginx-ludotex.conf | sudo tee
  > /etc/nginx/sites-available/ludotex`, procédure décrite ici jusqu'au
  > 10/09/2026). Le fichier du dépôt ne porte ni les lignes `ssl_*` de
  > certbot, ni le vrai nom de domaine : ce `tee` ferait perdre au site son
  > HTTPS **et** son tri par nom de domaine, au moment précis où l'on
  > cherche à réparer.

  Si aucune sauvegarde n'a été prise, il n'y a pas de raccourci : il faut
  refaire l'installation complète du fichier (copie depuis le dépôt,
  substitution du domaine et du chemin, `nginx -t`, `certbot --nginx`) —
  voir « Mettre à jour la configuration nginx ».

  Dans tous les cas, si `sudo nginx -t` signale une erreur de syntaxe, la
  configuration n'est **jamais** appliquée par `nginx -t` seul : le site
  continue de tourner sur l'ancienne tant que `systemctl reload nginx` n'a
  pas été exécuté avec succès — pas de coupure pendant qu'on corrige.
- **429 (« Too Many Requests ») sur `/live/data` ou un export de `/stats`** :
  limite de débit posée le 24/07/2026 (SEC-04) — normale en cas d'usage
  automatisé/répété rapide, anormale en usage courant. Si l'écran de salle
  légitime déclenche ce code (plusieurs écrans partageant la même adresse
  IP publique, par exemple), augmenter `burst` de la zone `ludotex_live`
  (ou `ludotexformation_live` côté formation) dans le fichier nginx
  concerné — voir le commentaire de dimensionnement en tête de fichier —
  puis `sudo nginx -t && sudo systemctl reload nginx`.

## 10. Exploitation au quotidien

- **Rotation du jeton bénévole** : depuis `/admin` → Accès bénévole, sans
  avoir besoin de toucher au serveur.
- **Logs** : `sudo journalctl -u ludotex -f` (suivi en direct).
- **Référent technique** : prévoir une personne pour les mises à jour de
  sécurité du système (`sudo apt update && sudo apt upgrade`) et la
  surveillance des sauvegardes : de temps en temps, et chaque matin d'un
  événement, la vérification du § 7 (une sauvegarde de routine de moins de
  14 heures).
- **Mises à jour automatiques du système.** `unattended-upgrades` et
  `needrestart` (`/etc/apt/apt.conf.d/20auto-upgrades`) appliquent chaque jour
  les correctifs de sécurité et **redémarrent eux-mêmes** `ludotex`,
  `ludotex-formation` et nginx quand un composant partagé change — 42
  démarrages de `ludotex` entre juillet et le 3 octobre 2026 (journal systemd
  de la production), dont tous ne sont pas des mises à jour faites à la main :
  celui du 12 septembre à 06:58 était `apt-daily-upgrade`. Deux conséquences : une coupure de quelques secondes à tout
  moment ; et un `git pull` fait sur le serveur sans `deploy/update.sh` serait
  mis en service au redémarrage suivant, sans que personne l'ait décidé.
  **La veille d'un événement**, suspendre les minuteries, et les rétablir
  après :

  ```bash
  sudo systemctl stop  apt-daily-upgrade.timer apt-daily.timer   # veille
  sudo systemctl start apt-daily-upgrade.timer apt-daily.timer   # après
  systemctl is-active apt-daily-upgrade.timer apt-daily.timer    # inactive / active
  ```

  Le geste est écrit ici pour qu'on ne le « nettoie » pas : il ne change rien
  de permanent. Laisser les correctifs s'appliquer hors événement est le bon
  défaut.
- **Aucune alerte n'existe** (`EXP-01`). Si l'application tombe, personne
  n'est prévenu : systemd la relance (`Restart=on-failure`, `RestartSec=3`,
  jamais abandonnée), mais rien ne le signale. Pendant un événement, ouvrir
  `/sante` depuis un téléphone de temps en temps. Une sonde externe gratuite
  sur `/sante` (un `GET`, aucune donnée envoyée) est une piste ; c'est une
  dépendance extérieure, donc **une décision du bureau**, non installée.
- **Mémoire du serveur.** LudoteX tient à l'aise sur un petit VPS (1 vCPU,
  2 Go) : mesuré sur la production en décembre 2026, chaque instance
  (`ludotex`, `ludotex-formation`) occupe environ 85 Mo, et le pic d'un
  événement (environ 200 requêtes par minute) prend quelques pour cent du
  processeur. Deux réglages du système, à faire une fois, évitent les
  mauvaises surprises ; aucun n'est exigé par une version.

  *Plafonner les journaux de journald.* Sans plafond, journald garde jusqu'à
  10 % du disque et devient le plus gros processus du serveur (constaté :
  605 Mo de journaux, 87 Mo de mémoire). Le plafond supprime les plus
  anciens journaux du **système** (`journalctl`) ; il ne touche ni aux bases,
  ni aux sauvegardes, ni au journal d'activité de LudoteX, ni aux journaux
  nginx.

  ```bash
  sudo mkdir -p /etc/systemd/journald.conf.d
  printf '[Journal]\nSystemMaxUse=100M\n' | sudo tee /etc/systemd/journald.conf.d/ludotex.conf
  sudo systemctl restart systemd-journald
  journalctl --disk-usage          # à voir : 100M au plus, après quelques instants
  ```

  Pour revenir en arrière : `sudo rm /etc/systemd/journald.conf.d/ludotex.conf`
  puis `sudo systemctl restart systemd-journald`.

  *Ajouter un fichier d'échange (swap).* Sans swap, quand la mémoire manque
  (restauration d'une grosse archive, mise à jour du système pendant un
  export), le noyau tue un processus sans prévenir, peut-être l'application.
  Le swap ne sert presque jamais ; il est là pour ce jour-là. Vérifier
  d'abord qu'il n'y en a pas déjà un :

  ```bash
  swapon --show                    # rien affiché : pas de swap, continuer
  sudo fallocate -l 1G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
  printf 'vm.swappiness=10\n' | sudo tee /etc/sysctl.d/90-ludotex-swap.conf
  sudo sysctl --system > /dev/null
  free -m                          # à voir : une ligne Swap de 1023
  ```

  Pour revenir en arrière : `sudo swapoff /swapfile`, retirer la ligne
  `/swapfile` de `/etc/fstab`, puis `sudo rm /swapfile
  /etc/sysctl.d/90-ludotex-swap.conf`.

  *Le site de formation entre deux sessions (facultatif).* Il occupe autant
  de mémoire que la production, même quand personne ne s'en sert. Sur un VPS
  de 2 Go ce n'est pas nécessaire ; sur un serveur plus petit, l'arrêter
  hors des périodes de formation et le relancer avant :

  ```bash
  sudo systemctl stop ludotex-formation      # après la formation
  sudo systemctl start ludotex-formation     # avant la suivante
  ```

  Arrêté, le site de formation affiche la page d'indisponibilité de
  nginx ; la production n'est pas touchée. `stop` ne désactive pas le
  service : un redémarrage du serveur le relance, ce qui est le bon défaut.

---

## Annexe — étapes manuelles équivalentes

Cette section détaille ce que `deploy/install.sh` automatise, utile pour
dépanner une étape précise ou personnaliser au-delà de ce que le script
propose. Conventions utilisées ci-dessous (à adapter) : sous-domaine
`pret.example.fr`, dossier `/opt/ludotex`, utilisateur système `pretjeux`.

### A. Préparer le serveur

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3-venv python3-pip git nginx sqlite3 \
                    certbot python3-certbot-nginx ufw

sudo adduser --system --group pretjeux

sudo ufw allow OpenSSH
sudo ufw allow 'Nginx Full'
sudo ufw enable
```

### B. Récupérer le code

```bash
sudo mkdir -p /opt/ludotex
sudo chown pretjeux:pretjeux /opt/ludotex
sudo -u pretjeux git clone https://github.com/Dramac/LudoteX.git /opt/ludotex
```

### C. Environnement Python

```bash
cd /opt/ludotex
sudo -u pretjeux python3 -m venv .venv
sudo -u pretjeux .venv/bin/pip install -r requirements.txt
```

### D. Configuration (`.env`)

```bash
sudo -u pretjeux cp .env.example .env
sudo -u pretjeux nano .env
```

À renseigner (voir `.env.example` pour la liste complète et à jour) :
`PRET_TOKEN` (générer avec
`python3 -c "import secrets; print(secrets.token_urlsafe(32))"`),
`BASE_URL` (l'URL **définitive**, ex.
`https://pret.example.fr`), `NOM_ASSOCIATION`, `DATABASE_PATH`,
`TOURNOI_DATABASE_PATH`, `PLANNING_DATABASE_PATH`, `RATE_LIMIT_PER_MINUTE`,
`APP_ENV=production`.

**Pas d'`ADMIN_PASSWORD`** : le mot de passe administrateur se pose en base,
une fois les bases initialisées (étape E), et n'est écrit dans aucun fichier.

### E. Initialiser les bases

```bash
cd /opt/ludotex
sudo -u pretjeux .venv/bin/python -m app.db
sudo -u pretjeux .venv/bin/python -m app.tournoi.db
sudo -u pretjeux .venv/bin/python -m app.planning.db
```

Poser le mot de passe administrateur (lu au clavier, sans écho, 8 caractères
minimum — voir § 9, « Mot de passe admin oublié », c'est le même script) :

```bash
cd /opt/ludotex
sudo -u pretjeux .venv/bin/python scripts/reinitialiser_mot_de_passe.py
```

Puis générer le jeton bénévole définitif (expiration 1 semaine) :

```bash
cd /opt/ludotex
sudo -u pretjeux .venv/bin/python -c "
from app.db import get_connection
from app import auth
conn = get_connection()
print(auth.reinitialiser_jeton(conn))
conn.close()
"
```

### F. Service systemd (uvicorn)

```bash
sudo cp deploy/ludotex.service /etc/systemd/system/ludotex.service
# adapter User/WorkingDirectory/chemins dans le fichier si besoin
sudo systemctl daemon-reload
sudo systemctl enable --now ludotex
sudo systemctl status ludotex
```

### G. nginx (reverse proxy)

Deux valeurs sont à substituer, pas une : le domaine **et** le chemin
d'installation (le fichier du dépôt porte `/opt/ludotex` à deux endroits, dont
l'`alias` de `location /static/` — sans quoi le CSS et le scanner ne seraient
pas servis). Ce sont les deux mêmes `sed` que `deploy/install.sh`, étape 7 ; le
`grep` final est le garde-fou.

Les deux valeurs s'écrivent une fois, en tête, comme au § 8 (« Mettre à
jour la configuration nginx ») : `valeur_ok` arrête une adresse restée à
l'exemple avant toute écriture.

```bash
# 0. les valeurs de CE serveur (remplacer ADRESSE-DU-SITE-A-REMPLACER : l'adresse
# du site sans https:// ; INSTALL : le dossier où le code a été récupéré)
DOMAINE=ADRESSE-DU-SITE-A-REMPLACER
INSTALL=/opt/ludotex
valeur_ok() { case "$1" in ""|*" "*|*"<"*|*">"*|*/*|*:*|*example*|*REMPLACER*) echo "STOP : « $1 » n'est pas une adresse de site. Reprendre l'étape 0." >&2; return 1;; esac; }
valeur_ok "$DOMAINE" && [ -d "$INSTALL/deploy" ] && echo "OK : site $DOMAINE, code dans $INSTALL"
sudo cp deploy/nginx-ludotex.conf /etc/nginx/sites-available/ludotex
[ -d "$INSTALL/deploy" ] && sudo sed -i "s#/opt/ludotex#$INSTALL#g" /etc/nginx/sites-available/ludotex
valeur_ok "$DOMAINE" && sudo sed -i "s/pret\.example\.fr/$DOMAINE/g" /etc/nginx/sites-available/ludotex
sudo grep -n 'example\.fr' /etc/nginx/sites-available/ludotex   # ne doit RIEN afficher
sudo grep -n 'server_name' /etc/nginx/sites-available/ludotex   # une seule ligne
sudo grep -c "server_name $DOMAINE;" /etc/nginx/sites-available/ludotex   # doit afficher 1
sudo ln -s /etc/nginx/sites-available/ludotex /etc/nginx/sites-enabled/
# attrape-tout : remplace le site `default` de Debian (deux `default_server`
# sur le port 80 feraient échouer `nginx -t`) ; aucune valeur à substituer
sudo cp deploy/nginx-attrape-tout.conf /etc/nginx/sites-available/attrape-tout
sudo rm -f /etc/nginx/sites-enabled/default
sudo ln -s /etc/nginx/sites-available/attrape-tout /etc/nginx/sites-enabled/
# journal d'accès du site, créé avec les droits que logrotate lui donnera
# (sans le `[ -e … ] ||`, `install` viderait un journal déjà présent)
[ -e /var/log/nginx/ludotex-access.log ] || sudo install -o www-data -g adm -m 640 /dev/null /var/log/nginx/ludotex-access.log
sudo nginx -t && sudo systemctl reload nginx
```

(Ici le `reload` est sans risque : c'est une première installation, il n'y a
pas encore de bloc 443 à perdre. Pour une **mise à jour** d'un site déjà en
HTTPS, voir l'avertissement de « Mettre à jour la configuration nginx ».)

### H. HTTPS (Let's Encrypt)

Dans la même session que l'annexe G (sinon, refaire ses trois premières
lignes) :

```bash
valeur_ok "$DOMAINE" && sudo certbot --nginx -d "$DOMAINE"
```

### I. Sauvegarde de la base

```bash
# SEC-11 : dossier sensible (voir plus haut) — le créer en 0700 AVANT la
# première sauvegarde si on ne passe pas par deploy/install.sh.
sudo mkdir -p /var/lib/ludotex/sauvegardes
sudo chown pretjeux:pretjeux /var/lib/ludotex/sauvegardes
sudo chmod 700 /var/lib/ludotex/sauvegardes

chmod +x /opt/ludotex/deploy/sauvegarde.sh
sudo -u pretjeux /opt/ludotex/deploy/sauvegarde.sh /opt/ludotex /var/lib/ludotex/sauvegardes

# sauvegarde à 3h et à 15h : minuteur systemd (PAS de cron, voir le
# commentaire de deploy/ludotex-sauvegarde.service)
sudo cp /opt/ludotex/deploy/ludotex-sauvegarde.service /opt/ludotex/deploy/ludotex-sauvegarde.timer /etc/systemd/system/
# adapter /opt/ludotex dans les deux fichiers si l'installation est ailleurs
sudo systemctl daemon-reload
sudo systemctl enable --now ludotex-sauvegarde.timer
systemctl list-timers ludotex-sauvegarde.timer   # une ligne, prochaine exécution à 03:00 ou 15:00
```

Le lendemain matin, vérifier le résultat comme indiqué au § 7. Le dossier de
destination n'est pas écrit dans l'unité : `sauvegarde.sh`, lancé avec le seul
dossier d'installation, le déduit de `DATABASE_PATH` (`sauvegardes/` à côté de
la base de prêt).
