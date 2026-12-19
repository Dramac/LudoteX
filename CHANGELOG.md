# Journal des versions

Toutes les évolutions notables de LudoteX, de la plus récente à la plus
ancienne. Les versions suivent le schéma `MAJEUR.MINEUR.CORRECTIF` (voir
`docs/versioning.md`). Les puces de la version la plus récente sont aussi
affichées sur la page « À propos » du site : les garder claires et tournées
vers l'utilisateur.

## 2.7.2 — 2026-12-19

- **Nos rendez-vous** : connecté comme bureau, le rendez-vous en cours et son compteur de fréquentation s'affichent en haut de la page, avec un lien **Gérer les rendez-vous**. Au téléphone, on compte en pleine soirée depuis le menu, sans passer par l'administration. Les visiteurs ne voient rien de changé.
- Un lien **Connexion du bureau**, en bas de chaque page, mène à la connexion du bureau et de l'administrateur, sur téléphone comme sur ordinateur. Il disparaît une fois connecté.

## 2.7.1 — 2026-12-19

- Le site reste réactif pour tout le monde pendant qu'un bénévole enregistre des scores, une inscription, un créneau, une valise ou un signalement : ces enregistrements ne font plus attendre le comptoir.
- La documentation technique automatique, inutile aux bénévoles comme au bureau, n'est plus publiée par le site.

## 2.7.0 — 2026-12-19

- **Sur ordinateur**, votre niveau d'accès (**Bénévole**, **Bureau** ou **Administrateur**) s'affiche en petit en haut à droite du bandeau.
- **Page d'accueil** : une fois l'événement passé, le programme du week-end et son bouton disparaissent d'eux-mêmes. Les trois prochains rendez-vous s'affichent à la place (annulés compris, barrés), avec un lien vers tous les rendez-vous ; ils s'effacent les jours de l'événement.
- **Page d'accueil sur ordinateur** : elle occupe l'écran, avec la présentation à gauche, le programme, ce qui commence bientôt et les rendez-vous à droite. Rien ne change sur téléphone.

## 2.6.1 — 2026-12-19

- **Fin d'événement** : le tableau de bord ne demande plus d'exporter les statistiques avant de clôturer. La clôture ne supprime aucun prêt : les statistiques de chaque édition restent consultables et exportables après, et le bilan y est complet.
- Le bouton **Clôturer tous les prêts…** n'apparaît que s'il reste quelque chose à clôturer : un jeu sorti, une annonce sur l'écran de salle ou une tombola en cours. Sinon, le tableau de bord indique « Rien à clôturer ».

## 2.6.0 — 2026-12-18

- **Administration** : le thème « Hors événement » s'appelle désormais **Rendez-vous** et vient juste après **Jeux et boîtes** ; **Programme du mois** devient **Communication**.
- **Administration** : **Jeux et boîtes** n'a plus qu'une entrée, **Catalogue et outils**. Sur téléphone, le bureau trouve ses outils (**Rechercher un jeu**, **Étiquettes**, **Rangement**…) en tuiles tout en bas du catalogue ; sur ordinateur, dans la colonne de gauche du catalogue.
- Les tuiles du tableau de bord sont un peu resserrées sur téléphone : plus aucun libellé ne déborde de sa tuile à partir de 360 px de large.
- **Nos rendez-vous** : **Ajouter à mon agenda** et **Voir les jeux** sont côte à côte quand la place le permet, et chaque carte perd l'espace vide qui les entourait.

## 2.5.1 — 2026-12-17

- Entre deux éditions, une fois la dernière séance passée, la barre du bas des bénévoles montre **Rendez-vous** à la place de **Programme**, qui reste accessible dans **Plus**.

## 2.5.0 — 2026-12-16

- **Catalogue sur ordinateur** : les jeux s'affichent sur plusieurs colonnes, à lire ligne par ligne, au lieu d'une seule bande au milieu de l'écran. **Rechercher un jeu**, dans l'administration, en montre trois au lieu de deux. Rien ne change sur téléphone.
- **Jeux et boîtes** : sur ordinateur, le catalogue a une colonne à gauche pour les bénévoles, avec **Jeux sortis**, **Carnet** et les autres outils du comptoir à portée de clic. Le bureau y retrouve ses outils (**Rechercher un jeu**, **Étiquettes**, **Rangement**…) et un lien vers l'administration ; le tableau de bord ne change pas.
- **Tournois et programme** : sur ordinateur, la liste des tournois a une colonne à gauche pour les bénévoles : nouveau tournoi, programme, publication, ouverture des tournois du jour, grille, palmarès et aides. Le bureau y retrouve l'import et les listes du programme ; le tableau de bord ne change pas. Les tournois en brouillon ont leur propre partie dans la liste.
- **Poste de comptoir** : sur ordinateur, l'écran du scanner montre les derniers prêts et retours à gauche, chacun à un clic de l'écran de prêt de sa boîte, et l'annonce en salle à droite quand le bureau l'a ouverte aux bénévoles. Pendant qu'on tape une annonce, la caméra n'ouvre aucune fiche. Rien ne change sur téléphone.
- Un membre du bureau connecté par mot de passe retrouve les tournois en brouillon dans la liste des tournois, sans activer le lien bénévole.
- **Programme du mois** a sa propre entrée dans l'administration, thème **Hors événement**.
- Ajouter une boîte depuis la fiche d'un jeu qui vient d'être effacé ou rattaché à un autre affiche « Jeu inconnu » au lieu d'une page d'erreur.

## 2.4.0 — 2026-12-16

- **Mot de passe du bureau** : le bureau peut avoir son propre mot de passe, distinct de celui de l'administrateur. L'administrateur le pose dans **Mot de passe** → **Mot de passe du bureau**. Le bureau se connecte sur le même écran ; son téléphone reste connecté d'un jour sur l'autre et ouvre les écrans bénévole sans le lien d'activation. Changer ce mot de passe, ou le retirer, déconnecte tous les appareils du bureau.
- **Le bureau a son espace d'administration** : un tableau de bord avec **À traiter** et les pages de la gestion courante (jeux et boîtes, événement et programme, écran de salle, planning bénévole, rendez-vous), ainsi que la prolongation de l'accès bénévole.
- Restent à l'administrateur : les mots de passe, le journal, la supervision, la liste des appareils et la réinitialisation de l'accès bénévole, l'identité et les fonctionnalités, le catalogue et les sauvegardes, la clôture des prêts, la suppression d'une édition et les purges. Le bureau qui ouvre une de ces pages revient à son tableau de bord avec « Cette page est réservée à l'administrateur. »
- À l'écran : la connexion demande **Mot de passe** ; l'entrée **Administration** du menu et les liens **Gérer cette boîte** apparaissent aussi pour le bureau ; dans **Rangement**, le troisième niveau de visibilité s'appelle **Bureau et administrateur** ; la liste des appareils d'**Accès bénévole** montre le rôle **Bureau**.
- Les textes qui disaient « le bureau » pour un geste réservé disent désormais « l'administrateur », par exemple pour l'effacement des réponses au planning. La page **À propos** précise que l'association peut choisir de montrer les statistiques à tous.

## 2.3.1 — 2026-12-15

- **Nos rendez-vous** : les filtres **Lieu :** et **Type :** deviennent des pastilles, avec **Tous** en tête ; le choix en cours est la pastille pleine et cochée. Même présentation pour **Jeux rangés à :** au catalogue et pour les filtres du **Calendrier des rendez-vous**.
- **Nos rendez-vous** : le haut de la page est raccourci, le premier rendez-vous se voit dès l'ouverture sur un petit téléphone ; le bouton **S'abonner à l'agenda** passe en bas de la page.
- **Nos rendez-vous** : chaque rendez-vous dit sa date une seule fois ; l'adresse du lieu, en petit, ouvre la carte d'un appui.
- **Partout** : les heures s'écrivent sans espace autour du « h » (« 20h30 », « 8h », « 20h – 23h30 », durées « 2h05 », « 12h »), y compris dans la grille du programme (« 8h » sans zéro devant) et là où elles s'écrivaient « 18:32 » : programme, grille par lieu, fiches de tournoi, palmarès, écran de salle et son horloge, tombola, jeux sortis, planning des bénévoles, statistiques et leurs PDF, visuels et textes du kit de publication, boutons de durée des annonces.
- **Exports Excel et CSV** : les colonnes de dates et d'heures gardent « JJ/MM/AAAA HH:MM », pour qu'un tableur puisse les trier.

## 2.3.0 — 2026-12-15

- Catalogue : une ligne **Jeux rangés à :** sous le titre propose un lien par lieu de rendez-vous, pour voir d'un tap les jeux rangés là où se tient la soirée ; la disponibilité ne compte alors que les boîtes de ce lieu, et un lieu sans jeu le dit (« Aucun jeu n'est rangé à ce lieu pour l'instant. »). Elle n'apparaît que si **Nos rendez-vous** est activé.
- **Nos rendez-vous** se lit comme un agenda : une carte par rendez-vous avec sa date d'un coup d'œil, côte à côte sur ordinateur, l'une sous l'autre sur téléphone. On choisit un **lieu** ou un **type** de rendez-vous en un tap, et l'adresse de la page filtrée se partage.
- Sous chaque rendez-vous qui a des jeux, **Voir les jeux** mène au catalogue des jeux rangés à ce lieu, et la liste des jeux sur place est repliée sous le rendez-vous quand il y en a 20 au plus (valise comprise).
- L'entrée **Programme** du menu ouvre la grille par lieu ; en tête de la grille, **Programme en liste** mène à la liste. L'entrée **Grille par lieu** disparaît du menu, et le bouton **Programme** de l'accueil mène lui aussi à la grille.
- Entre deux éditions, **Programme** quitte le menu du public quand plus rien n'est à venir ; la grille et la liste restent ouvertes et disent que l'édition est terminée, avec **Voir nos rendez-vous**.
- **Rendez-vous** est dans la barre du bas du public dès que **Nos rendez-vous** est visible, rendez-vous annoncés ou non (**Nos rendez-vous** sur ordinateur).
- Quand le menu **Plus** ne contiendrait qu'une entrée, cette entrée prend directement sa place.
- L'administration des rendez-vous a deux entrées : **Calendrier des rendez-vous**, pour retrouver un rendez-vous, et **Créer des rendez-vous**, pour les réguliers, les rendez-vous ponctuels et les lieux ; **Créer un rendez-vous régulier** est en tête de la liste des réguliers.
- Le calendrier range les rendez-vous par lieu, repliés quand il y en a plusieurs, avec des filtres par période, lieu et type et une recherche qui ignore majuscules et accents. Les rendez-vous passés s'y trouvent par **Période : Passés**.
- Les heures des rendez-vous se choisissent au quart d'heure dans une liste ; une heure déjà saisie à la minute reste proposée et conservée.

## 2.2.1 — 2026-12-09

- Sur ordinateur, le menu du haut montre les entrées les plus utiles (au comptoir : **Scanner**, **Catalogue**, **Jeux sortis**, **Carnet**, **Tournois**, **Annonce en salle** ; pour le public : **Catalogue**, **Programme**, **Tournois**, **Tombola**) et **Plus**, qui ouvre les autres rangées par thème, comme sur téléphone. Les intitulés de thème, qu'on prenait pour des liens, ne sont plus dans le bandeau.
- Grille par lieu : un lieu tapé à la main (« Scène », « Loges »…) a désormais sa propre ligne, à son nom, au lieu d'être rangé sous « Autre lieu ».
- Grille par lieu sur téléphone : le nom du lieu s'écrit au-dessus de ses séances, ce qui rend à la grille la largeur de la colonne des noms.

## 2.2.0 — 2026-12-06

- Administration : sur ordinateur, un bandeau à gauche rangé par thème ; sur téléphone, **← Administration** en tête de chaque page. Le menu du haut n'apparaît plus qu'à partir de 1024 px de large ; en dessous, la barre du bas.
- Tableau de bord refait : **À traiter** en tête, les outils par thème, l'état du serveur en résumé.
- Plus aucune fenêtre de confirmation du navigateur : supprimer, purger, restaurer une sauvegarde, réinitialiser le jeton, clôturer l'événement… passent par une page qui dit ce qui va partir, avec un bouton rouge. Ces gestes sont rangés tout en bas des pages, dans un cadre **Actions définitives**.
- Sur téléphone, les listes (types de séance, publics, lieux, catégories, appareils, programme…) s'affichent en cartes : un geste visible, les autres sous **Autres actions**.
- Boutons, champs et liens plus grands sur téléphone dans l'administration et sur les pages de gestion du programme, des tournois, du planning et de la tombola.
- Les pages portent le nom de leur entrée du menu (**Nom, date, éditions**, **Catalogue et sauvegardes**, **Gagnants des tournois**, **Bilan des rendez-vous**…) ; les pages faites pour un grand écran le disent sur téléphone.
- Fiche d'un jeu, fiche d'un rendez-vous, aide de l'administration et gestion du planning : un sommaire **Sur cette page** en tête.
- Écran de salle : les annonces en tête ; les réglages sont repliés sous **Réglages de l'écran**, chacun disant son état.
- Planning bénévole : sans la case cochée, rien n'est purgé ni supprimé, même sans JavaScript ; la grille défile de côté sur téléphone et un lecteur d'écran annonce l'état de chaque case.
- Programme et tournois : **Ouvrir tous les tournois du jour** montre d'abord la liste des tournois qui vont s'ouvrir ; **Annuler** un élément dit comment le rétablir.
- Tombola : la saisie des tirages a son entrée dans l'administration (thème « L'événement ») ; quand un module est désactivé, sa page propose à l'administrateur le lien **Fonctionnalités**.

## 2.1.0 — 2026-12-04

- Sur téléphone, le menu passe en bas de l'écran : les trois gestes les plus fréquents et **Plus**, qui ouvre les autres pages rangées par thème en grandes tuiles.
- Sur ordinateur, le menu est rangé par thème sous le titre.
- La page où vous êtes est signalée dans le menu.
- **Grille par lieu** et **Palmarès** entrent au menu ; la **Tombola** publique aussi, quand le bureau l'a ouverte.
- Le bas de page ne répète plus le menu : il garde le nom, **À propos** (qui quitte le menu), la licence et la version.
- « Écran salle » devient **Écran de salle**.
- Le tableau de bord de l'administration range ses liens vers les modules par thème.

## 2.0.0 — 2026-12-02

- **Tournois et programme sont réunis : chaque tournoi et chaque animation est désormais une séance du même programme, qui se prépare, se publie et s'affiche avec les autres.** Ce pan de LudoteX est refait, d'où la version 2 ; à la mise à jour, vos tournois, votre programme, leurs inscrits et leurs scores sont repris tels quels, rien n'est à ressaisir.
- **Une seule fiche, courte**, pour créer ou modifier un tournoi comme une animation : la case **C'est un tournoi** fait la différence. La fin se saisit en heure (plus tôt que le début, c'est le lendemain), format, boîtes à prévoir, âge et publics servent à toutes les séances, et le lieu se choisit dans la liste de la salle. **Dupliquer** ne demande plus que le nouveau début, déjà proposé, et se rouvre prêt pour la séance suivante.
- **Les lieux de la salle** : le bureau les enregistre dans **Lieux du programme**, avec leur nombre de tables ; les lieux déjà tapés à la main se reprennent d'un tap avec **Ajouter comme lieu**. Un lieu utilisé ne se supprime plus, il s'archive, et un lieu trop plein est signalé.
- **Préparer tout le week-end dans un tableur** : depuis **Importer le programme**, le bureau télécharge la trame, la remplit, la redépose ou colle ses lignes, puis lit un aperçu des séances nouvelles, modifiées et absentes avant d'importer. Une ligne fautive se corrige sur place ; redéposer la trame met à jour sans doublon, et un import ne supprime jamais rien.
- **L'import s'en tient à l'édition en cours** : la trame ne contient qu'elle, et réutiliser le fichier de l'an dernier crée des séances nouvelles sans toucher aux anciennes. Une séance qui a des inscrits n'est plus déplacée de plus d'un mois, ni privée de sa date, par un import : la ligne est à corriger.
- **Annoncer un tournoi sans ouvrir ses inscriptions** : sur sa gestion, **Annoncer au public** le rend visible, puis les joueurs de votre liste papier s'ajoutent le jour venu ; tant qu'il est annoncé, sa page donne leur nombre, jamais leurs noms.
- **Publier le programme d'un coup** : sur la liste des tournois, ou après un import, **Publier le programme** publie les animations et annonce les tournois de l'édition en cours, jamais une séance annulée. **Tout publier**, dans la gestion du programme, s'en tient lui aussi à l'édition en cours.
- **Inscrire les joueurs au comptoir, depuis un téléphone** : **Inscrits**, à côté de chaque tournoi, ouvre un écran où l'on tape un nom, touche **Inscrire**, puis passe au suivant. Un tournoi complet ou un nom déjà inscrit se signale, et **Inscrire quand même** passe outre ; un envoi parti deux fois n'inscrit qu'une fois ; **Corriger** répare un pseudo mal tapé, et **Retirer** se confirme en disant ce qui en dépend.
- **Sortir les boîtes avant une séance** : dans les deux heures qui précèdent un tournoi ou une animation dont le nombre de boîtes est renseigné et le jeu lié, le scanner propose **Préparer** ; chaque boîte scannée sort pour la séance, sans pochette, et un compteur dit combien il en reste. **Pas besoin** la masque sur ce téléphone. Un tournoi se relie aux jeux du catalogue comme une animation : LudoteX propose les jeux au nom proche, sans les lier tout seul.
- **Annuler un tournoi, et le rétablir** : sur sa gestion, **Annuler le tournoi**. Sa page le dit et n'affiche plus ses inscrits, et l'écran de salle le montre barré avant son début. Rien n'est perdu : inscrits et scores sont gardés, et **Rétablir le tournoi** le reprend.
- **Le gagnant d'un tournoi** s'enregistre en un écran, dans le bloc **Gagnant** de sa gestion : un inscrit, ou un nom de la liste papier, sans mode de score. Il est public : sur la page du tournoi, sur la nouvelle page **Palmarès** de l'édition (**Voir le palmarès**, sur la liste des tournois) et, le jour même, sur l'écran de salle.
- **Le programme montre les animations et les tournois**, avec « En ce moment » et « Ensuite », et la page d'un tournoi donne son type, son format, ses publics et sa description. Une séance de 0 h 30 se range sous la veille, **Ouvrir tous les tournois du jour** suit la même règle, et une séance courte n'en cache plus une autre.
- **Nouvelle page « Grille par lieu »** (**Voir la grille par lieu**, sur le programme, l'accueil et la liste des tournois) : le week-end d'un coup d'œil, une ligne par lieu, imprimable en A4 paysage. Les bénévoles y voient en plus les brouillons, les boîtes, les tables occupées et les lieux trop pleins.
- **L'écran de salle refait, en trois colonnes** : à gauche toute la journée de programme, ce qui a lieu en tête ; au milieu la tombola, aux numéros mieux séparés, puis les derniers gagnants, chacun annoncé quinze minutes par une bande verte ; à droite les chiffres et bien plus de prêts et retours. Un tournoi terminé, dont le gagnant est saisi, ou lancé et oublié une heure après sa fin prévue, quitte la liste.
- **Les gagnants en salle se règlent** : le bureau les retire de l'écran en décochant **Gagnants des tournois du jour**, dans ses panneaux, et aucun nom n'y est projeté quand les tournois sont réservés aux bénévoles ou désactivés.
- **Responsables et consigne interne** : chaque séance peut noter qui s'en occupe et ce qu'il faut savoir, lus par les seuls bénévoles, jamais par le public ni sur l'écran de salle ; la trame de l'import porte ces deux colonnes. Le bureau les efface depuis **Responsables et consignes**, et les gagnants depuis **Palmarès** ; la clôture le rappelle. Une trame déjà téléchargée et les sauvegardes antérieures en gardent une copie.
- **Plus discret** : un tournoi ou une animation en brouillon est introuvable pour un visiteur, agenda compris, même s'il a été annulé par un import. Un pseudo effacé, la purge du planning, celle des jeux réclamés au comptoir et l'effacement d'une annonce ne laissent plus de copie dans le fichier de la base, même quand le site est utilisé au même moment ; les sauvegardes antérieures en gardent une jusqu'à leur rotation.
- **Correctifs** : au rangement, **Appliquer aux jeux cochés** ne range plus que les jeux cochés (il pouvait écraser l'emplacement de tous les jeux du filtre) et la touche Entrée n'y range plus rien ; **Enregistrer et passer au jeu suivant** avance de nouveau ; retirer un joueur d'un tournoi en cours n'inverse plus un match déjà joué (une rencontre sans résultat est gagnée par forfait) ; un envoi de scores qui ne correspond pas au tournoi est refusé, sans erreur.

## 1.38.1 — 2026-12-01

- **Correctif de sécurité** : les messages de confirmation (retirer un inscrit, annuler un élément du programme, supprimer une entrée de liste) affichent désormais les noms comme du simple texte, quels que soient leurs caractères.
- **Un nom avec une apostrophe** n'empêche plus la confirmation de s'afficher avant de retirer ou de supprimer.

## 1.38.0 — 2026-11-29

- **Nouveau module « Nos rendez-vous », désactivé au départ : activez-le dans Fonctionnalités.** Il sert aux rendez-vous hors événement ; le bureau peut tout préparer avant, depuis l'administration, sous **Hors événement**.
- **Préparer le calendrier** : enregistrez vos lieux et vos rendez-vous réguliers (« chaque mardi », « le 1er jeudi du mois ») ; les rendez-vous des trois prochains mois se créent tout seuls. **Ajouter un rendez-vous** sert aux dates ponctuelles, annoncées au public ou non.
- **Déplacer, annuler ou rétablir un rendez-vous**, sans toucher aux autres : annoncé puis annulé, il reste sur la page publique, barré, avec son motif si vous en donnez un.
- **Une page publique « Nos rendez-vous »**, avec **Ajouter à mon agenda** pour une date et **S'abonner à l'agenda**, qui suit les déplacements et les annulations.
- **Compter qui vient, en nombres et jamais en noms** : le rendez-vous en cours s'affiche en tête de l'écran du bureau, sous **En ce moment**, avec **+ 1 présent** et **+ 1 première venue** ; le total se saisit aussi après coup.
- **Noter les jeux joués** : connecté à l'administration pendant un rendez-vous, scannez une boîte et appuyez sur **Joué ce soir** (**Joué aujourd'hui** s'il commence avant 17 h) ; **Prêt et retour** reste accessible. La liste **Jeux joués** du rendez-vous se complète ensuite à la main.
- **Ranger pendant un rendez-vous** : pour les bénévoles aussi, le mode rangement du scanner propose alors les emplacements du local, ceux du rendez-vous en tête.
- **Suivre une valise** : **Faire partir une valise** note son contenu, et **Imprimer la liste** donne la page qui l'accompagne. Au retour, **Contrôler le retour** a son propre scanner et montre ce qui manque ; un manquant se note **Retrouvé** ou se signale au carnet de maintenance. Ces jeux ne sont pas des prêts.
- **Un bilan des rendez-vous** : présents et premières venues par période, par mois, par lieu, par rendez-vous régulier et par type, en PDF et en Excel ; à l'écran et dans l'Excel, les jeux les plus joués ou jamais joués et le suivi des valises.
- **Annoncer un rendez-vous** : la section **Publier** prépare une image à vos couleurs et à votre logo, en carré ou en vertical, avec **Copier le texte**, un texte alternatif et **Partager l'image** (ou **Télécharger l'image**). LudoteX ne publie rien et n'envoie aucun e-mail. Pour un rendez-vous annulé, un texte permet de prévenir.
- **Programme du mois** : les rendez-vous annoncés réunis en une ou plusieurs images, et une section **Pour la lettre** avec le programme et les liens de la page et de l'agenda.
- **Retour à la bonne page** : quand le mot de passe de l'administration est à ressaisir sur une page des rendez-vous, vous revenez ensuite à cette page.

## 1.37.0 — 2026-11-25

- **Échanger depuis le jeu que le visiteur veut emporter** : sur un jeu disponible, appuyez sur **Échanger contre un jeu rendu**, scannez le jeu qu'il rapporte et confirmez ; sa pièce d'identité reste dans sa pochette. Si le jeu rapporté n'est pas noté sorti, ou revient d'un tournoi ou d'une démo, l'écran propose de prêter le jeu voulu en un tap ou de scanner un autre jeu.
- **Sortir un jeu pour une démo** : sur un jeu disponible, **Sortir pour une démo** le confie à une table sans pièce d'identité ni pochette ; au retour, **Rendre**. Les démos se voient dans la page **Jeux sortis** (section « En démo »), sur la fiche du jeu et sur l'écran de salle ; les statistiques les comptent à part, jamais parmi les prêts.
- **« Utiliser une autre pochette » se voit mieux** : sous le grand numéro, c'est désormais un bouton encadré, qui se déplie toujours d'un tap. Il est aussi proposé sous le numéro annoncé par **Le re-prêter**.
- **Remettre une pochette écartée en service** : après **Utiliser une autre pochette**, le bouton **Remettre le n°… en service** reprend aussitôt la pochette d'abord proposée, si elle était en fait dans la pile. La page **Jeux sortis** liste en bas les **Pochettes écartées**, chacune avec **Remettre en service**.
- **Les jeux arrivés sans étiquette se prêtent aussi** : au premier scan d'un QR éphémère, vous nommez le jeu (le catalogue fait des suggestions), puis vous le prêtez comme les autres ; un visiteur qui le scanne est invité à demander à un bénévole. Une faute de frappe se corrige au comptoir tant que la boîte n'a jamais été prêtée, ensuite par le bureau.
- **Noter les jeux que les visiteurs réclament** : quand la recherche du catalogue ne trouve pas le jeu, ou que toutes ses boîtes sont dehors, un lien sous les résultats ouvre la page où vous confirmez le nom du jeu ; les jeux déjà notés sont proposés pendant la frappe.
- **Les jeux réclamés, côté bureau** : l'administration les regroupe et les compte, fusionne les graphies d'un même jeu, les exporte pour préparer les achats et les purge après l'événement. Ils ne sont jamais publics, et leur nom n'entre jamais au journal d'activité.
- **Retirer une boîte du catalogue** : une boîte perdue, abîmée, donnée ou vendue se retire depuis la fiche du jeu, avec un motif. Ses prêts passés restent comptés dans les statistiques ; son QR affiche « Boîte retirée » et ne prête plus. **Remettre en service** annule un retrait par erreur, et l'import du catalogue ne remet jamais une boîte retirée en service.
- **Les QR éphémères, du début à la fin de l'événement** : le bureau imprime depuis les étiquettes une feuille de QR vierges (`X01`…), avec une ligne pour écrire le nom du jeu. En fin d'événement, **Libérer les QR éphémères** fait repartir les jeux de passage en gardant leurs prêts dans les statistiques, et la feuille resservira l'année suivante ; un jeu encore sorti n'est pas libéré, sans bloquer les autres.
- **Tombola : saisir un tirage depuis « Annonce en salle »**, dans un bloc **Tombola** sous les annonces, sans changer de page. La remise des lots et les corrections restent sur la page de la tombola.

## 1.36.0 — 2026-11-17

- **Les statistiques sont réservées aux bénévoles** par défaut ; le bureau peut les rouvrir à tous depuis **Fonctionnalités**.
- **Nouvelle page « Jeux sortis »**, réservée aux bénévoles : les jeux dehors en cartes, les plus anciens d'abord, avec un repère sur les longues sorties.
- **Les éditions de l'événement** : le bureau date chaque édition dans **Gestion de l'événement**, et les statistiques se lisent édition par édition.
- **Le comptoir heure par heure** : les prêts, les retours et les jeux dehors de chaque heure, pour savoir quand ouvrir une file des retours et combien de bénévoles placer au comptoir.
- **Pour les achats** : les jeux dont toutes les boîtes étaient prêtées en même temps, les 50 plus prêtés, et la liste des jeux jamais sortis dans l'Excel, avec l'emplacement de chaque boîte.
- **Ce qui plaît** : les genres de jeux les plus empruntés, par catégorie, par nombre de joueurs et par âge, et la durée écrite sur la boîte comparée à celle d'un prêt.
- **Une section Organisation**, réservée aux bénévoles : erreurs de prêt, retours non scannés, clôture oubliée, signalements du carnet, tombola, tournois et programme.
- **Le bilan de l'édition en PDF, en un clic**, à joindre à un compte rendu ou à une demande de subvention ; la durée moyenne ne compte plus les jeux rendus à la clôture.

## 1.35.0 — 2026-11-15

- **Une pochette ignorée n'est plus proposée** : quand vous choisissez une autre pochette que celle proposée, celle-ci n'est plus proposée jusqu'à la fin de l'événement. Pour la reprendre, il suffit de la choisir à la main.
- **La clôture de fin d'événement remet toutes les pochettes en service.**

## 1.34.0 — 2026-11-15

- **Choisir une autre pochette que celle proposée** : juste après **Prêter**, **Utiliser une autre pochette** permet de taper le numéro de la pochette que vous avez en main. Si un autre prêt l'occupe déjà, l'application le dit et ne change rien.
- **Sur un jeu sorti, « Rendre et prêter un nouveau jeu sans retour PI » passe en premier**, en vert ; **Rendre** vient ensuite, en orange.
- **La fiche d'un jeu montre aux bénévoles chacune de ses boîtes** : disponible, ou sortie depuis combien de temps.
- **Chercher un jeu sorti** : la liste des jeux actuellement sortis, dans les statistiques, se filtre par le nom du jeu ou le code de la boîte.

## 1.33.0 — 2026-11-14

- **Nouveau module Tombola**, désactivé au départ : les bénévoles saisissent les numéros gagnants tirés à la main (ou, en secours, tirés par l'application) et remettent les lots par le numéro présenté.
- **Les numéros à retirer s'affichent sur l'écran de salle**, un tirage à la fois ; un nouveau tirage passe devant, marqué « Nouveau ».
- **Une page de la tombola et un bloc sur l'accueil** montrent aux visiteurs les numéros en attente.
- **Une remise faite par erreur s'annule dans la minute**, et un numéro mal tapé se remplace par le bon, dans le même tirage.
- **La clôture de fin d'événement termine la tombola** : les numéros restants passent en « non réclamés ».
- **Les statistiques ont une section Tombola** (délai médian de remise, par tirage, par mode), reprise dans les exports Excel et PDF.

## 1.32.0 — 2026-11-13

- **L'écran de salle affiche plusieurs annonces à la fois** : elles défilent l'une après l'autre dans le bandeau, environ 8 secondes chacune, avec un repère « 2/4 ». Avec une seule annonce, rien ne change.
- **Chaque annonce a sa propre durée et son bouton Effacer** : depuis « Écran de salle » comme depuis « Annonce en salle », la liste **Affichées en salle** montre tout ce qui passe, et chacun peut retirer n'importe quelle annonce d'un appui.
- **Ajouter une annonce remplace « Remplacer l'annonce »** : une nouvelle annonce s'ajoute aux autres au lieu de les remplacer.
- **La supervision montre la liste des annonces affichées**, texte compris, pour qu'aucune ne passe inaperçue.
- **Une annonce très longue sans espace passe à la ligne** sur l'écran de salle au lieu d'être coupée.

## 1.31.1 — 2026-11-13

- **Site de formation : la réinitialisation remarche.** Si une boîte avait été signalée pendant une séance, **Réinitialiser les données de formation** affichait une erreur et ne vidait rien. Les signalements sont désormais effacés avec le reste ; les catégories de signalement réglées par le bureau sont conservées.

## 1.31.0 — 2026-11-10

- **Les bénévoles peuvent afficher l'annonce de l'écran de salle**, si le bureau l'a permis : cochez **Les bénévoles peuvent afficher une annonce** dans « Écran de salle ». La case est décochée par défaut : sans ce geste, rien ne change.
- **Une page pensée pour le téléphone** : les bénévoles trouvent **Annonce en salle** dans leur menu. Ils voient l'annonce en cours et son heure de fin, puis l'affichent, la remplacent ou l'effacent. La durée se choisit d'un tap : 15 min, 30 min, 1 h ou 2 h.
- **La dernière annonce posée l'emporte**, qu'elle vienne du bureau ou d'un bénévole. Décocher la case ne retire pas l'annonce en cours : **Effacer l'annonce** reste à portée de main.
- **Le journal d'activité indique quel appareil** a posé ou effacé l'annonce, jamais ce qu'elle disait. La même consigne figure sous le champ : décrire une situation, jamais une personne.

## 1.30.0 — 2026-11-10

- **Retrouver un élément du programme parmi des dizaines** : la liste de gestion du programme se filtre par **Type**, **Lieu**, **Public** et **État**. Les filtres restent en place quand vous publiez, modifiez ou dupliquez un élément.
- **Tout publier, tout dépublier** : deux boutons agissent sur les éléments affichés. Filtrez sur le type « Tournoi », touchez **Tout publier**, et tous vos tournois sont en ligne d'un coup. Une page de confirmation montre la liste avant de rien changer, et les éléments annulés ne sont jamais concernés.
- **Le public visé se coche** : enfants de moins de 8 ans, enfants de 8 ans et plus, ados, adultes, familles, joueurs confirmés. Cochez tous ceux qui conviennent. Le bureau gère la liste dans **Publics du programme**. Ce qui avait déjà été écrit à la main est repris automatiquement.
- **Les visiteurs filtrent le programme par public** : la page Programme propose un filtre **Public**, à côté du jour et du type.
- **Lier des jeux à un élément du programme** : depuis un élément, **Choisir les jeux liés** cherche dans le catalogue. Les jeux liés apparaissent sur la page de l'élément, chacun avec un lien vers ses boîtes au catalogue.

## 1.29.0 — 2026-10-29

- **Réunir un jeu saisi deux fois sous deux noms** : sur la fiche d'un jeu, dans l'administration, **Rattacher ces boîtes à un autre jeu** fait passer ses boîtes dans le bon jeu. Tapez une partie de son nom, choisissez-le, puis confirmez. Les boîtes gardent leur QR code, leurs prêts (même en cours), leurs signalements et leur rangement.
- **Rien ne se perd sans prévenir** : avant de rattacher, un écran dit ce qui sera repris et ce qui sera perdu. Le jeu vidé est ensuite supprimé ; ce qu'il portait remplit les cases vides du bon jeu, qui garde toujours ses propres valeurs.
- **Deux jeux qui portent le même nom sont signalés** : leur fiche l'annonce en haut, avec un bouton qui mène droit au rattachement.
- **Un ancien fichier de catalogue est signalé à l'import** : s'il remettait les boîtes dans leur ancien jeu, le message de fin d'import le dit. Exportez le catalogue après un rattachement.

## 1.28.0 — 2026-10-21

- **L'image de la boîte, copiée sur votre site** : pour les jeux reliés à BoardGameGeek, le site garde lui-même une copie de l'image de la boîte. La fiche d'un jeu, dans l'administration, l'affiche sans plus rien demander à BoardGameGeek.
- **Les images se récupèrent avec les données** : **Récupérer les données BGG manquantes** copie aussi les images qui manquent, une centaine par clic. Relier un jeu avec **C'est ce jeu** copie son image tout de suite.
- **L'image sur les fiches publiques, si vous le souhaitez** : cochez **Afficher l'image de la boîte sur les fiches publiques** dans « Identité de l'association ». La fiche publique montre alors l'image, avec la mention « Image : BoardGameGeek ». Les visiteurs ne contactent jamais BoardGameGeek : l'image vient de votre site. Décochée par défaut.

## 1.27.0 — 2026-10-21

- **Rechercher un jeu par catégories, dans l'administration** : l'écran **Rechercher un jeu** a maintenant les mêmes cases **Catégories** que le catalogue. Cochez-en une ou plusieurs : la liste garde les jeux qui les portent toutes. Les cases se combinent avec un début de nom et avec **Seulement les jeux sans fiche BoardGameGeek**.

## 1.26.1 — 2026-10-21

- **Ranger les jeux : un refus se voit comme un refus.** « Emplacement requis » ou une catégorie qui n'existe plus s'affichent maintenant en orange, comme un avertissement, et non plus en vert comme une réussite. Quand rien n'a été modifié, le message est en bleu.

## 1.26.0 — 2026-10-21

- **Le catalogue se filtre en cochant des catégories**, plusieurs à la fois : la liste ne garde que les jeux qui les portent **toutes**. Chaque catégorie cochée apparaît en pastille ; toucher la pastille la retire, sans toucher aux autres.
- **Aucun jeu ne porte toutes ces catégories ?** La page le dit et propose **Retirer les catégories**, en gardant vos autres filtres.
- **La fiche d'un jeu renvoie vers chacune de ses catégories** : « Voir les autres jeux : Cartes · Ambiance ». Quand le jeu est tout sorti, les liens ne montrent que les jeux disponibles.
- **Dans la fiche d'un jeu et dans « Créer un jeu »**, les catégories se cochent ; une catégorie absente de la liste se tape dans **Ajouter une catégorie**. L'ordre des catégories du jeu est gardé.
- **Étiquettes et « Ranger les jeux »** : le menu de catégorie trouve désormais tous les jeux qui portent cette catégorie, même parmi d'autres (« Cartes » trouve aussi « Cartes, Ambiance »).
- **« Ranger les jeux » ne range plus tout le catalogue par erreur** quand la catégorie du filtre a disparu entre-temps : rien n'est modifié, et le message le dit.

## 1.25.1 — 2026-10-21

- **Page « À propos » : les nouveautés se lisent enfin proprement.** Les mots mis en valeur s'affichent en gras, au lieu d'être entourés d'astérisques.

## 1.25.0 — 2026-10-21

- **Plusieurs catégories par jeu** : dans la colonne « Type jeu » du fichier, ou dans la case **Catégorie** d'une fiche, séparez-les par une virgule, par exemple « Cartes, Ambiance ».
- **Une catégorie connue est reconnue même écrite autrement** : « bluff », « BLUFF » et « Bluff » sont la même, « strategie » et « Stratégie » aussi. Elle garde l'écriture qu'elle a déjà dans le catalogue.
- **Les nouvelles catégories sont annoncées** : le message de fin d'import les nomme, par exemple « 1 nouvelle catégorie créée : Hasard. ». Une faute de frappe dans le fichier se voit tout de suite.
- **Une catégorie que plus aucun jeu ne porte disparaît** d'elle-même du catalogue.

## 1.24.0 — 2026-10-15

- **Après « C'est ce jeu », vous restez sur le jeu** : les cases vides de sa fiche se remplissent avec les valeurs de BoardGameGeek, marquées « repris de BGG ». Rien n'est enregistré : gardez-les ou corrigez-les. Une case déjà remplie garde votre valeur.
- **Enregistrer et passer au jeu suivant** : un seul bouton pour enregistrer la fiche et ouvrir le jeu suivant à relier. Vous avancez quand vous le décidez, y compris après « Ce jeu n'est pas sur BGG ».
- **Deux boutons qui ne se confondent plus** sur la fiche d'un jeu : **Interroger BoardGameGeek** met à jour les lignes « BGG : » sous les cases, **Copier les valeurs BGG dans les cases** les met dans le formulaire. Une phrase sous les boutons le rappelle.
- **La petite image de la boîte** s'affiche sur la fiche d'un jeu relié et sous chaque jeu proposé par **Chercher sur BGG** : le bon jeu se reconnaît d'un coup d'œil, la boîte en main. En administration seulement.

## 1.23.0 — 2026-10-14

- **Chercher un jeu sur BoardGameGeek depuis sa fiche** : **Chercher sur BGG** propose jusqu'à cinq jeux, le plus probable en premier, avec leurs joueurs, âge, durée et auteur comparés aux vôtres. **C'est ce jeu** relie le bon, sans copier de numéro.
- **Chercher un autre nom** quand BoardGameGeek ne connaît pas le nôtre : le nom anglais, le nom d'origine, ou le nom corrigé d'une faute de frappe.
- **Relier les jeux un par un**, depuis la liste des jeux : après chaque décision, le jeu suivant s'ouvre, avec un lien pour revenir au précédent. **Passer au jeu suivant** saute un jeu sans rien décider.
- **Ce jeu n'est pas sur BGG** sort un jeu de la liste à relier ; la marque s'annule depuis sa fiche, et le fichier exporté du catalogue la garde (« pas sur BGG »).
- Un jeu proposé qui est **déjà relié** à un autre de vos jeux le dit, pour éviter les doublons.

## 1.22.0 — 2026-10-14

- **La fiche d'un jeu montre les données BoardGameGeek à côté des siennes** : joueurs, âge, durée et auteur, avec « identique » ou « différent » sous chaque case. Le bouton **Récupérer les données BGG** les met à jour.
- **Reprendre les valeurs BGG** remplit le formulaire avec ces données sans rien enregistrer : vous relisez, puis **Enregistrer la fiche**.
- **Le lien vers BoardGameGeek se lit enfin** : « Ouvrir *nom du jeu* sur BoardGameGeek », juste sous la case.
- **Récupérer les données BGG manquantes**, sur la liste des jeux, remplit d'un coup les fiches déjà reliées, par paquets.
- **Les fiches publiques peuvent renvoyer à BoardGameGeek** : à cocher dans **Identité**. La page « À propos » cite alors BoardGameGeek comme source.

## 1.21.0 — 2026-10-14

- **Sur ordinateur, la fiche d'un jeu prend toute la largeur de l'écran** : les cases se rangent sur deux colonnes et les boîtes du jeu côte à côte. Sur téléphone, rien ne change.
- **La liste des jeux retrouve ceux qui n'ont pas encore de fiche BoardGameGeek** : sur l'écran « Rechercher un jeu », cocher **Seulement les jeux sans fiche BoardGameGeek**. Le compte dit combien il en reste.

## 1.20.1 — 2026-10-14

- **Les étiquettes impriment de nouveau leur texte à la bonne taille.** Sur certains serveurs, le nom du jeu, le code de la boîte et le code de classement sortaient en tout petits caractères. Les étiquettes concernées sont à réimprimer.

## 1.20.0 — 2026-10-14

- **La fiche d'un jeu se corrige directement à l'écran**, sans passer par le fichier du catalogue : Administration → Rechercher un jeu → **Modifier la fiche**. Vider une case retire l'information ; une saisie illisible est refusée avec un message sous la case, sans rien perdre de ce qui a été tapé.
- **Renommer un jeu ne change rien à ses étiquettes ni à ses statistiques**, et le catalogue exporté puis réimporté le reconnaît sous son nouveau nom.
- **Quand une correction change ce qui est imprimé** (nom, âge, joueurs, durée), la fiche le signale et propose de réimprimer les étiquettes du jeu en un geste.
- **Une fiche peut renvoyer à sa page BoardGameGeek** : coller le numéro ou l'adresse de la page, puis vérifier d'un clic que c'est le bon jeu. Le catalogue gagne la colonne « Fiche BoardGameGeek ».
- **Un fichier de catalogue plus ancien qu'une correction le dit à l'import** : quelles fiches, ce qui valait avant et ce que le fichier a mis à la place, avec un lien vers chaque fiche.
- **La fiche d'un jeu qui n'a plus aucune boîte s'ouvre normalement** (par exemple quand un import a fait passer toutes ses boîtes sous un autre nom) : elle le signale et propose d'ajouter un exemplaire. Elle affichait une erreur.
- **Les lettres de classement d'un jeu s'effacent depuis sa fiche**, toutes les trois d'un coup.

## 1.19.1 — 2026-10-13

- **Un catalogue enregistré au format CSV depuis Excel s'importe désormais tel quel, accents compris.** Il était refusé avec un message incompréhensible dès le premier accent. Le message de fin d'import signale ce cas et invite à vérifier qu'un nom accentué s'affiche correctement.
- **L'installation sur un serveur neuf va maintenant jusqu'au bout** : elle s'arrêtait au moment de configurer le site web.
- **Quand le certificat HTTPS n'est pas délivré, l'installation dit où chercher**, et la documentation annonce qu'il faut ouvrir l'accès web chez l'hébergeur avant de commencer.

## 1.19.0 — 2026-10-08

- **Choisir la couleur du site devient simple : l'écran « Identité » propose les couleurs de votre logo.** Une fois le logo déposé, jusqu'à cinq couleurs tirées du logo s'affichent sous le champ, chacune telle que le bandeau la porterait. Un tap reprend la couleur, et rien ne change avant d'avoir enregistré.

## 1.18.0 — 2026-10-08

- **Le code de classement imprimé sur les étiquettes ne commence plus par « XXX ».** Il résume le jeu — âge minimum, nombre de joueurs, durée — et se choisit sous deux formes dans Administration → Étiquettes : **lisible** (`8+ · 2-4j · 30min`, par défaut) ou **dense** (`8-2-4-30`). Le choix vaut aussi pour la réimpression d'une étiquette abîmée.
- **Un code de classement trop long s'imprime un peu plus petit, jamais coupé** : il ne déborde plus de sa case.
- **Le catalogue gagne une colonne « Lettres classement »**, à l'import comme à l'export. Elle restera vide tant que la classification automatique n'est pas en service, et une case vide n'efface jamais rien : les lettres de classement n'apparaissent donc pas encore sur les étiquettes.

## 1.17.1 — 2026-10-07

- **Un fichier beaucoup trop lourd reçoit maintenant une page qui explique** que rien n'a été enregistré et ce qu'il faut vérifier, au lieu d'une erreur brute du serveur.
- **Les envois de fichiers sont mieux gardés** : le site n'en accepte plus qu'aux trois endroits de l'administration prévus pour cela, et dit clairement que rien n'a été lu ailleurs.
- **L'écran d'annonce de l'écran de salle est mieux annoncé par les lecteurs d'écran** : les durées proposées forment un groupe nommé, et les boutons qui remplissent un champ disent ce qu'ils ont fait.

## 1.17.0 — 2026-10-05

- **Quand l'on annonce une pochette vide et qu'elle ne l'est pas, il y a maintenant deux issues, dont une qui prévient le bureau.** Le comptoir n'est plus coincé : la boîte est rendue ou transférée comme avant, et un signalement part au carnet de maintenance pour que quelqu'un aille voir la pochette. Il ne porte aucun numéro de pochette.
- **Les retours non scannés sont comptés comme des prêts, mais n'allongent plus la durée moyenne.** Un visiteur est bien reparti avec la boîte ; seule la durée, fausse, est écartée du calcul.
- **Une adresse mal tapée ou qui ne désigne rien donne une page qui explique et propose de revenir, et non plus du texte brut.**
- **Quand un tournoi refuse de se lancer, la page de gestion dit pourquoi et quoi faire** : pas assez de participants pour le mode choisi, aucun inscrit, nombre de rondes à revoir.
- **Une couleur d'identité très claire reste lisible là où elle sert de texte, et le focus clavier se voit sur le bandeau.** Le survol des boutons garde lui aussi un texte lisible, quelle que soit la couleur choisie.
- **Les fichiers exportés (statistiques, planning, catalogue, signalements) ne peuvent plus déclencher un calcul en s'ouvrant dans un tableur.**
- **Prolonger ou réinitialiser l'accès bénévole refuse une date passée ou illisible, avec un message clair,** au lieu de l'accepter en silence.
- **La documentation d'exploitation dit désormais que le serveur se met à jour seul et qu'aucune alerte n'existe**, et le lanceur local ne laisse plus un autre site de votre navigateur l'arrêter.

## 1.16.0 — 2026-09-28

- **L'annonce de l'écran de salle a désormais toujours une fin : 30 minutes proposées, 12 heures au plus.** La durée « illimitée » n'existe plus. Une durée oubliée ou mal tapée ne bloque jamais l'annonce : elle prend alors 30 minutes, et le message le dit.
- **Une annonce terminée est effacée, et non plus seulement masquée : il n'est plus possible de la rappeler, il faut la retaper.** La clôture de fin d'événement et la réinitialisation du site de formation l'effacent aussi. Une annonce posée avant cette version, sans durée, ne s'affiche plus et est effacée à la mise à jour.
- **Une consigne sous le champ rappelle que l'écran de salle est public : une annonce décrit une situation, jamais une personne.** Son texte n'est plus recopié dans le journal d'activité, et les sauvegardes faites à partir de cette version n'en gardent rien ; celles d'avant en sortent d'elles-mêmes au bout d'environ un mois.
- **La purge d'une édition du planning efface vraiment les noms et les contacts des bénévoles.** Ils restaient jusqu'ici lisibles dans les fichiers et repartaient dans chaque nouvelle sauvegarde. Les sauvegardes faites après une purge n'en gardent plus aucune trace ; celles d'avant, que le serveur conserve environ un mois, en gardent encore.
- **Le questionnaire du planning, l'écran de purge et les aides disent maintenant qui efface les réponses, quand, et combien de temps les sauvegardes du serveur les gardent encore.** Il n'existe toujours pas de bouton pour retirer un seul bénévole : seule la purge de l'édition entière efface.
- **Chaque téléchargement d'une sauvegarde — directe ou archive du serveur — apparaît désormais dans le journal d'activité**, et l'écran rappelle que la sauvegarde complète contient les noms et contacts des bénévoles.
- **Les envois de fichiers de l'administration sont vérifiés avant d'être lus, et bornés.** Un fichier trop volumineux, un catalogue de plus de 20 000 lignes ou une archive de sauvegarde démesurée une fois décompressée sont refusés avec un message qui dit quoi vérifier, sans rien modifier.
- **Quand l'application est arrêtée, une page dit aux bénévoles de prévenir le bureau et de continuer sur papier**, au lieu d'un message d'erreur brut. La procédure papier, avec la façon de tout rattraper au retour du site, est décrite dans le guide : « Si le site ne répond plus ». **Sur un serveur déjà en service, cette page demande un geste, que l'on peut différer** ; la personne qui s'occupe du serveur le trouvera dans la documentation de déploiement.

## 1.15.0 — 2026-09-25

- **La supervision ne se contente plus de trouver un fichier : elle vérifie que les bases sont saines, que la sauvegarde de la nuit a bien eu lieu, que le journal est à jour et qu'il reste de la place sur le disque.**
- **Les archives que le serveur garde — sauvegardes de nuit, copies faites avant une mise à jour ou une restauration — se téléchargent désormais depuis Données & sauvegarde.**
- **Quand l'accès bénévole arrive à sa date de fin, le bureau en est prévenu trois jours à l'avance et peut le prolonger sans changer le lien** : les téléphones déjà activés continuent sans rien refaire.
- **Une bénévole dont l'accès a expiré lit désormais que son lien n'est pas en cause et qu'il faut prévenir le bureau**, au lieu d'un message de « lien invalide ».
- **Un mot de passe administrateur oublié se remplace désormais par une commande dédiée**, sans redémarrer le site ; la personne qui gère le serveur la trouvera dans la documentation de déploiement.
- **Le mot de passe administrateur doit compter au moins 8 caractères**, et l'écran de changement dit clairement si c'est l'ancien mot de passe ou le nouveau qui pose problème.
- **La connexion à l'administration a désormais son propre compteur de tentatives** : les activations des bénévoles ne peuvent plus l'empêcher, et l'écran indique combien de temps attendre en cas d'erreur répétée.
- **Le serveur peut désormais faire deux sauvegardes par jour au lieu d'une, et en garder un mois.** Un geste est nécessaire sur un serveur déjà en service pour l'activer ; la personne qui s'occupe du serveur le trouvera dans la documentation de déploiement.

## 1.14.0 — 2026-09-13

- **La sauvegarde automatique de chaque nuit fonctionne désormais pour de bon.** Sur toute installation de LudoteX faite jusqu'ici, la tâche censée sauvegarder les trois bases chaque nuit échouait avant même de créer une archive, sans qu'aucun message ne le signale — un défaut resté invisible depuis l'installation. Il est corrigé dans cette version, qui explique aussi comment vérifier, chaque matin, qu'une sauvegarde a bien eu lieu. **Un geste est nécessaire sur un serveur déjà en service** pour que la sauvegarde se mette à fonctionner ; la personne qui s'occupe du serveur le trouvera dans la documentation de déploiement.
- **La fin d'une mise à jour de serveur indique maintenant la version qui répond**, pour chaque site actif, et signale ce qu'il reste à installer à la main pour que le serveur porte tout ce que porte le nouveau code.

## 1.13.0 — 2026-09-10

- **Le carnet des boîtes abîmées s'ouvre aux bénévoles.** Réservé jusqu'ici à l'administration, il a maintenant son propre écran : **Carnet**, dans le menu. On y retrouve la même liste, les mêmes filtres et le même bouton **Marquer traité** que le bureau. Sur un téléphone, chaque signalement se présente en carte plutôt qu'en tableau de sept colonnes, où le bouton d'action devenait illisible. Les exports et le réglage des catégories, eux, restent derrière le mot de passe de l'administration.
- **Les étiquettes portent désormais le code de la boîte**, dans le cadre en bas, à gauche du petit code de rangement : c'est ce code qu'on tape quand le QR refuse de se lire — étui qui reflète, étiquette froissée, lumière rasante. Jusqu'ici, rien sur la boîte ne disait quel code entrer. **Les étiquettes déjà collées ne changent pas** : seules les impressions suivantes portent le code. Le réglage vit dans Administration → **Étiquettes** ; il est actif sans rien avoir à faire.
- **Taper un code est devenu confortable.** Le clavier qui s'ouvre est un pavé numérique à grosses touches — la quasi-totalité des codes ne sont que des chiffres —, avec un lien vers le clavier complet pour les rares codes à lettre, et le chemin de retour. Surtout, il n'y a plus à recopier au caractère près : taper « 42 » trouve la boîte « 042 », et les majuscules comme les espaces sont pardonnés. Quand plusieurs boîtes se ressemblent, l'écran les liste au lieu d'annoncer que le code n'existe pas.
- **Après une saisie au clavier, l'écran nomme la boîte avant toute action** : « Code tapé au clavier — vérifiez la boîte que vous avez en main : 042 — Dixit », avec un lien **Ressaisir le code de la boîte** si ce n'est pas le bon jeu. Une touche à côté menait jusqu'ici à un écran parfaitement normal, portant le nom d'un autre jeu, sans rien pour le faire remarquer avant d'appuyer sur **Prêter**. Rien n'est bloqué pour autant, et aucun geste n'est ajouté : le bouton reste là où il a toujours été.

## 1.12.0 — 2026-09-09

- **Rendre un jeu et en emprunter un autre marche désormais même si le précédent n'a jamais été rendu.** Jusqu'ici, si le jeu que le visiteur voulait emporter était encore noté « sorti » — retour oublié, scan manqué —, le transfert s'arrêtait là et le bénévole n'avait aucune issue. Un bouton propose maintenant de clôturer ce prêt oublié et de continuer dans le même geste : la pièce d'identité du visiteur ne bouge pas de sa pochette, et l'écran rappelle de vérifier que le casier libéré est bien vide avant qu'il ne reparte au prochain emprunt.
- **Les bénévoles peuvent marquer un signalement comme traité eux-mêmes**, depuis la fiche du jeu, sans passer par l'administration. Quand on scanne une boîte réparée, l'alerte affichée en haut de l'écran porte un bouton qui la referme. Ce geste est définitif : en cas de fausse manœuvre, il faut ouvrir un nouveau signalement.
- **Le scan est nettement plus rapide.** L'image de la caméra est désormais analysée en taille réduite : là où l'écran semblait « chercher » longtemps avant de reconnaître une étiquette, la fiche s'ouvre presque aussitôt. La caméra s'éteint aussi dès qu'un jeu est reconnu, au lieu de continuer à tourner pendant le chargement de l'écran suivant.
- **Le site s'ouvre plus vite la première fois.** Ses fichiers sont maintenant compressés et conservés par le navigateur d'une visite à l'autre : sur le wifi d'une salle, c'est l'essentiel de l'attente du tout premier écran qui disparaît.
- **Le message affiché après « Le re-prêter » dit enfin quoi faire.** Il nomme la pochette qui vient d'être libérée et demande d'aller vérifier qu'elle est vide, au lieu de se contenter d'annoncer que l'ancien prêt est clos. Il ne se contredit plus non plus quand le nouveau prêt repart sur ce même numéro.
- **Les fichiers d'agenda (.ics) changent d'identifiant, une seule fois.** Un bénévole qui avait déjà importé un de ces fichiers dans son agenda et qui importe le nouveau y verra deux événements au lieu d'un. Pour l'éviter : supprimer l'ancien événement de son agenda avant d'importer le fichier retéléchargé depuis le site.

## 1.11.0 — 2026-09-06

- **À faire après la mise à jour : redéposer votre logo.** Il n'est plus livré avec l'application — il vous appartient, et il vit maintenant avec vos données. Tant qu'il n'est pas redéposé depuis Administration → **Identité**, c'est le logo du logiciel (un meeple jaune) qui s'affiche sur le site, dans l'onglet du navigateur et sur les étiquettes. C'est l'affaire d'une minute, et c'est le seul geste que demande cette version. À faire **avant** toute réimpression d'étiquettes.
- La **couleur par défaut** du site passe du violet à un **gris anthracite chaud**. Ce changement se voit sans rien faire ; si vous préférez une autre couleur, elle se règle désormais elle aussi depuis **Identité**.
- Le **nom de votre association** se règle depuis le site, dans Administration → **Identité**, au lieu d'un fichier sur le serveur. Il s'applique immédiatement, partout : bandeau, pied de page, titres d'onglet, en-tête des exports, fichiers d'agenda, message de partage de l'accès bénévole.
- La page **À propos** devient la vôtre : un texte de présentation de l'association, une adresse de contact et l'adresse du code source, tous trois réglables depuis **Identité**. Une rubrique laissée vide disparaît de la page plutôt que d'afficher un blanc.
- Votre **logo** se dépose depuis **Identité**, en PNG, JPEG ou WebP. Un seul dépôt suffit : la même image sert sur le site, dans l'onglet du navigateur, sur l'icône posée sur l'écran d'accueil d'un téléphone et sur les étiquettes des boîtes.
- La **couleur du site** se règle au même endroit, en reprenant exactement celle de votre charte. Vous n'en choisissez qu'une : les nuances et la couleur du texte du bandeau en sont déduites, de sorte qu'aucune couleur ne peut rendre le bandeau illisible. Les couleurs qui portent un sens — le vert du prêt, le bleu du retour, l'orange des avertissements — ne changent jamais.
- Les **exports PDF** (statistiques, carnet de maintenance, planning des bénévoles) reprennent votre couleur, en-tête compris. Les **étiquettes**, elles, restent en noir et blanc : sur plusieurs centaines d'impressions, c'est de l'encre en moins.
- Les **étiquettes** portent désormais un vrai dessin par défaut — un meeple noir — à la place du cadre « LOGO » vide affiché jusqu'ici quand aucun logo n'était déposé.
- Le **dépôt du code** s'adresse enfin à quelqu'un d'autre : mode d'emploi d'installation, page de personnalisation, catalogue d'exemple prêt à importer et règles de contribution. Sans effet sur le site, mais c'est ce qui permet à une autre association de reprendre l'application.

## 1.10.0 — 2026-08-14

- L'**écran de salle** prévient désormais tout seul avant chaque tournoi : « Le tournoi de Catan commence dans 42 minutes — merci de rapporter tous les exemplaires au stand de prêt. » Le nombre de minutes se recalcule en permanence, et le message s'efface de lui-même à l'heure de début : personne n'a rien à déclencher ni à retirer le jour J.
- Le message s'écrit **une fois pour toutes** avant l'événement, dans Administration → **Écran de salle**, avec un texte tout prêt à reprendre en un clic. Quatre mots y sont remplacés automatiquement au moment de l'affichage : le nom du jeu, les minutes restantes, l'heure de début et le lieu. Tant que le champ est vide, aucun rappel n'apparaît — c'est aussi comme cela qu'on l'éteint.
- Le moment d'apparition suit la **durée du tournoi** : deux fois la durée avant le début, encadré par deux bornes réglables (15 et 90 minutes sans y toucher). Un tournoi dont la durée n'est pas renseignée déclenche le rappel au dernier moment.
- Un seul rappel à la fois, celui du tournoi **le plus proche**, et seulement pour les tournois ouverts aux inscriptions : un écran lu de loin porte une consigne, pas deux.
- Pendant qu'un rappel est affiché, il **prend la place de l'annonce** du bureau. L'écran de réglage le dit noir sur blanc, avec l'heure à laquelle l'annonce reprendra : elle revient toute seule, il n'y a rien à refaire.
- Une faute de frappe dans le message est **refusée en nommant le mot fautif**, avec la liste des mots acceptés — et sans jamais perdre le texte déjà saisi.

## 1.9.0 — 2026-08-10

- Un jeu **rendu moins d'une minute après avoir été prêté** n'est plus compté comme un prêt : c'est presque toujours une mauvaise boîte scannée, ou un visiteur qui se ravise pendant qu'on lui prend sa pièce d'identité. Ces cas apparaissent désormais à part, sous le libellé **erreurs de prêt**, sur la page des statistiques.
- Ils sortent de **tous** les autres chiffres — total, palmarès du jeu concerné, durée moyenne qu'un prêt de dix secondes tirait vers le bas, histogramme, liste détaillée, exports Excel et PDF. Rien n'est effacé pour autant : le compteur dit combien de fois c'est arrivé.
- Au comptoir, **rien ne change** : le bénévole rend la pièce d'identité comme d'habitude, à la pochette indiquée. Une simple ligne sous le numéro le prévient que ce prêt ne sera pas compté.
- Nouveau réglage dans **Gestion de l'événement** : l'**inscription aux tournois** peut être réservée aux bénévoles. La page d'un tournoi reste alors publique et complète — horaire, lieu, places, classement, **📅 Ajouter à mon agenda** — mais le bouton **S'inscrire** cède la place à « Inscriptions auprès d'un bénévole, sur place. » Chacun peut toujours se désinscrire seul avec son code.
- Cinq écrans étaient bridés à une largeur de smartphone sur ordinateur : la **gestion d'un tournoi**, la **liste des tournois**, l'**accès bénévole**, la **gestion de l'événement** et l'**aide** occupent maintenant la place disponible.

## 1.8.0 — 2026-08-10

- Le **site de formation** peut désormais reprendre le **vrai catalogue** de l'association. Les étiquettes déjà collées sur les boîtes y fonctionnent alors : un bénévole s'entraîne avec de vraies boîtes en main, et rien de ce qu'il fait ne compte pour de bon. Jusqu'ici, scanner une vraie boîte sur le site de formation affichait « boîte inconnue », le site ne connaissant qu'une soixantaine de jeux inventés.
- La mise en place se fait en une fois, par la personne qui gère l'application : exporter le catalogue depuis **Données & sauvegarde**, déposer le fichier sur le serveur, réinitialiser les données de formation. C'est une **copie figée**, à rafraîchir quand on le décide — les deux sites restent totalement indépendants.
- Le message qui suit **Réinitialiser les données de formation** annonce maintenant d'où viennent les jeux — « copie du vrai catalogue » ou « jeux fictifs » —, de quoi vérifier d'un coup d'œil que la copie a bien été prise en compte.
- Pendant une session de formation, toujours scanner avec le **bouton Scanner de l'application**, jamais avec l'appareil photo du téléphone : celui-ci ouvre l'adresse inscrite dans le QR, c'est-à-dire le vrai site.

## 1.7.0 — 2026-08-10

- Quand une personne rend un jeu et en reprend un autre dans la foulée, un nouveau bouton **« Rendre et prêter un nouveau jeu sans retour PI »** évite de lui rendre sa pièce d'identité pour la reprendre aussitôt : elle **reste dans sa pochette**, et c'est le jeu qui lui est associé qui change. Scanner la nouvelle boîte, confirmer, c'est fait.
- Avant d'enregistrer quoi que ce soit, un écran de confirmation montre **les deux jeux** (« Catan → Dixit ») et le numéro de pochette conservé : c'est là qu'on rattrape un scan de la mauvaise boîte. Tant que l'on n'a pas confirmé, rien n'est enregistré — abandonner en cours de route ne casse rien, le bouton **Rendre** habituel reste à portée.
- Après un transfert, le numéro s'affiche dans une **troisième couleur**, avec la consigne « la pièce d'identité reste en place ». Impossible de le confondre avec un prêt (vert, on dépose la pièce d'identité) ou un retour (bleu, on va la récupérer). L'emplacement où ranger le jeu rendu s'affiche comme d'habitude.
- Le bouton n'apparaît **que sur un prêt au public** — jamais sur un jeu sorti pour un tournoi, qui n'a pas de pièce d'identité. Et si la personne se ravise et repart avec le même jeu, il suffit de le rescanner : elle garde sa pochette.
- **Écran de salle** : le titre projeté n'a plus qu'un seul réglage, le **nom de l'événement** (Administration → **Gestion de l'événement**). Le champ « Titre » disparaît de l'écran de salle, où il pouvait figer le nom de l'association et empêcher ensuite le nom de l'événement de s'afficher. Un titre déjà enregistré est repris automatiquement comme nom d'événement : rien à ressaisir.

## 1.6.0 — 2026-08-09

- L'application connaît désormais le **nom de l'événement** (« Festival du Jeu 2026 »), en plus de sa date. Il se règle dans **Administration → Gestion de l'événement**, l'ancien écran « Date de l'événement », qui rassemble maintenant les deux réglages et renvoie vers l'écran de salle, les types de programme et le planning bénévole.
- Le nom est rappelé sur la **page d'accueil**, sur le **programme du week-end**, sur la **liste des tournois** et sur la page d'un tournoi, ainsi que dans les fichiers **ajoutés à l'agenda**. Tant qu'aucun nom n'est saisi, rien ne change nulle part.
- Sur l'**écran de salle**, le titre affiché est le titre saisi s'il y en a un, sinon le nom de l'événement, sinon le nom de l'association. Le champ « titre » reste disponible pour donner un titre différent à l'écran projeté.
- Chaque **animation du programme a maintenant sa page**, comme les tournois : depuis le programme du week-end ou la page d'accueil, un clic ouvre le détail (type, horaire, durée, lieu, public visé, places, description) avec le bouton **« 📅 Ajouter à mon agenda »**.
- Une animation **annulée** garde sa page, avec un bandeau qui l'annonce clairement : quelqu'un qui a le lien ou l'a mise à son agenda apprend l'annulation au lieu de tomber sur une page introuvable.
- Le **numéro de version** est rappelé en bas de chaque page, à côté de la licence : plus besoin de chercher pour savoir quelle version tourne.

## 1.5.0 — 2026-08-06

- **Créer un tournoi** commence maintenant par le **nom du jeu**, seul champ obligatoire : c'est le cas de très loin le plus fréquent. Le titre du tournoi n'est plus à saisir séparément — il vaut le nom du jeu.
- Un champ facultatif **« Titre spécifique du tournoi »** reste disponible quand le tournoi porte un autre nom (« Coupe des familles », « Grand défi du dimanche ») ou mêle plusieurs jeux. Inutile d'y écrire « Tournoi » ou le mode de jeu : les écrans l'indiquent déjà.
- Le nom du jeu n'apparaît plus **deux fois** sur les pages d'un tournoi quand il sert aussi de titre — dans la liste, sur la page publique, sur l'écran de gestion, sur l'accueil et dans le fichier ajouté à l'agenda.
- Les tournois créés avant cette version s'ouvrent et se modifient sans rien ressaisir, et gardent leur titre tel quel.
- Sur le **site de formation**, les tournois d'exemple s'appellent désormais simplement « Catan » ou « Wingspan », au lieu de « Tournoi Catan — ronde suisse ».

## 1.4.0 — 2026-08-06

- L'**écran de salle** (`/live`) a été repensé pour un téléviseur : les tournois et les animations occupent désormais les deux tiers du bas de l'écran, tandis que les chiffres et le flux des prêts se partagent une bande en haut. Le flux des prêts prenait jusqu'ici un tiers de l'écran sur toute la hauteur, au détriment de ce qu'un visiteur vient chercher.
- Les **tournois à venir** et les **animations** se lisent comme un horaire : l'heure en gros à gauche, puis le nom, le lieu et les places — « 4 places libres / 12 », « complet », ou « inscriptions ouvertes » quand le nombre de places n'est pas fixé. Le prochain est mis en avant avec son délai (« dans 12 min »).
- Le **lieu des tournois** s'affiche enfin en salle, comme celui des animations. À l'inverse, le mode de jeu (« Ronde suisse ») n'y figure plus : il n'aidait aucun visiteur et prenait le pas sur le nom du tournoi, remplacé par le nombre de joueurs.
- Dans le flux des prêts, les mots « PRÊT » et « RETOUR » laissent la vedette au **nom du jeu** : une pastille de couleur porte l'information (orange pour une sortie, vert pour un retour).
- Une liste plus longue que la place disponible se termine maintenant par **« et 3 autres… »**. Auparavant, les éléments en trop disparaissaient sans que rien ne le signale.
- Marges élargies pour les téléviseurs qui rognent les bords, et taille de texte adaptée aussi bien au 16/9 qu'au 16/10.

## 1.3.2 — 2026-08-05

- Correctif : le téléphone d'un membre du bureau qui active l'accès bénévole puis se connecte en administration reste désormais compté et affiché comme actif sur les deux, y compris après un redémarrage du service. Jusqu'ici, la connexion administration effaçait par erreur son accès bénévole dans la liste des appareils (sans toucher à son fonctionnement réel), ce qui faussait le compteur d'« appareils bénévoles actifs ».

## 1.3.1 — 2026-08-05

- Le **journal d'activité** couvre désormais aussi les tournois, le programme du week-end, le planning bénévole et les prêts — pas seulement l'administration. Création, modification, suppression, changements d'état, lancement d'un tournoi, saisie de résultats, ajout/retrait d'un participant, modification manuelle d'une case du planning, chaque prêt et chaque retour : tout y laisse une ligne, avec le nom du jeu ou du tournoi concerné.
- Les **échecs de prêt** y apparaissent aussi (« déjà sorti », « déjà disponible », conflit d'accès simultané) : c'est un bénévole qui a vu un message inattendu, exactement ce qu'on cherche à comprendre après coup.
- Comme toujours : jamais un pseudo, un nom d'équipe, un nom de bénévole ou un numéro de pochette dans ces lignes.
- La supervision (`/admin/supervision` et le tableau de bord) affiche maintenant l'état du journal (taille, dernière écriture).

## 1.3.0 — 2026-08-04

- Nouveau **journal d'activité** en administration : un historique en lecture seule de qui a fait quoi et quand, à ouvrir quand quelque chose paraît anormal. Il enregistre les gestes d'administration et de configuration, ceux dont rien ne gardait trace jusqu'ici — connexions, réinitialisation de l'accès bénévole, imports de catalogue, sauvegardes restaurées, modules activés ou désactivés, annonces de l'écran de salle, clôture de fin d'événement. Filtrable par module, type de visiteur, action, appareil ou période, avec téléchargement du fichier complet.
- Les **tentatives de connexion ratées** à l'administration y apparaissent en orange. C'est le seul endroit où une tentative d'intrusion se voit : jusqu'ici, elle ne laissait aucune trace.
- Nouvelle **liste des appareils** sur la page « Accès bénévole » : combien de téléphones ont réellement activé l'accès, depuis quand, jusqu'à quand, et à quand remonte leur dernière action. Chaque appareil peut recevoir un libellé libre pour s'y retrouver (« comptoir 2 », « accueil »).
- Chaque bénévole peut lire l'identifiant de son propre appareil en bas de son écran « Scanner un jeu », pour pouvoir le dire au bureau en cas de dépannage.
- Le journal n'enregistre **jamais** de numéro de pochette, de pseudo de tournoi, de nom de bénévole, de code personnel, de mot de passe ni d'adresse internet. Les consultations (catalogue, fiches, tournois) n'y figurent pas non plus : ce n'est pas un compteur de visites.

## 1.2.1 — 2026-08-02

- Deux bénévoles qui appuient sur « Prêter » au même instant obtiennent désormais deux numéros de pochette différents. Ils pouvaient jusqu'ici recevoir le même numéro, sans aucun message : deux pièces d'identité se retrouvaient alors dans la même pochette, et la restitution du soir partait de travers.
- Une même boîte ne peut plus être prêtée deux fois en même temps, que le double appui vienne d'un seul téléphone ou de deux. Le second bénévole voit le message « déjà sorti » habituel.
- Plus d'erreur au tout début de la soirée : quand aucune pochette n'était encore attribuée, plusieurs prêts simultanés provoquaient une page d'erreur.
- Inscriptions aux tournois : deux personnes qui valident le formulaire au même instant sur la dernière place ne peuvent plus s'inscrire toutes les deux. Le tournoi ne part plus avec une chaise de trop.
- Nouveau message, très rare, si deux enregistrements se croisent malgré tout : « Un autre bénévole enregistrait une opération au même moment. Rien n'a été enregistré. » Il suffit de réappuyer sur le bouton, sans risque de doublon.

## 1.2.0 — 2026-07-26

- Nouveau module « Programme du week-end » : annoncer tout ce qui se passe en dehors des tournois (animations, ateliers, initiations, temps forts, interventions de partenaires), avec une page publique filtrable par jour et par type, et un ajout à l'agenda personnel (.ics).
- Types d'éléments de programme configurables en administration (renommer, archiver, réordonner), sans passer par le code.
- Page d'accueil : le bloc « Ça commence bientôt » et la frise du week-end réunissent désormais les tournois ET les animations, triés par heure — une seule information à consulter pour savoir ce qui commence.
- Écran de salle : nouvelle colonne « Animations » (un élément annulé reste annoncé, barré, pendant son créneau).
- Écran de salle : chaque panneau (chiffres, tournois, animations, prêts et retours) s'affiche ou se masque depuis « Écran de salle » en administration ; les colonnes restantes s'élargissent pour occuper la place.

## 1.1.0 — 2026-07-23

- Planning bénévole : à la création d'un nouveau planning, possibilité de reprendre la structure d'une édition existante (postes, créneaux et besoins), avec recalage automatique des dates sur le 1er jour de la nouvelle édition.

## 1.0.1 — 2026-07-23

- Écrans d'administration (Données et sauvegarde, Nouveau jeu, Jeux, Étiquettes, Rangement) mieux répartis en deux colonnes sur ordinateur — affichage mobile inchangé.

## 1.0.0 — 2026-07-23

Première version mise en production.

- Prêt et retour des jeux par scan du QR code, avec numéro de pochette pour la
  pièce d'identité (aucune donnée personnelle stockée).
- Catalogue public des jeux, avec recherche, filtres et fiche par jeu.
- Tournois : inscription en ligne, suivi et classements, avec quatre modes
  (high score, ronde suisse, élimination directe, championnat), option
  best-of-3, tournois par équipes et export agenda (.ics).
- Planning des bénévoles : collecte des disponibilités, préremplissage
  automatique, grille éditable, publication et export.
- Suivi de l'emplacement de rangement des boîtes (contexte événement ou local),
  avec affectation en lot par jeu.
- Écran de salle temps réel à projeter, avec annonces libres.
- Statistiques de prêt (palmarès, durées, histogramme) et exports Excel/PDF.
- Espace d'administration : gestion du catalogue, étiquettes QR, jeton
  bénévole, supervision, sauvegarde et restauration complète des trois bases.
- Site de formation optionnel (données fictives) pour l'entraînement des
  nouveaux bénévoles.

<!--
Modèle pour la prochaine version (copier-coller et adapter) :

## X.Y.Z — AAAA-MM-JJ

- Description d'une évolution, côté utilisateur.
- ...
-->
