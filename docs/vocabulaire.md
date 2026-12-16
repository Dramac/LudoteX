# Vocabulaire de l'interface — les mots officiels

Ce document fige le nom de chaque objet **tel qu'il apparaît à l'écran**. Il
est né de la fiche **D3** de `docs/audit-ux-2026-07-18.md` : le mot
« emplacement » désignait alors **trois objets différents**, sur des écrans
que le même bénévole enchaîne en trente secondes.

Le cas qui a déclenché l'arbitrage : au retour d'une boîte rangée, l'écran
affichait « Récupérer la pièce d'identité à l'**emplacement** n° 7 » en très
gros, puis, juste dessous, « Où ranger le jeu : **emplacement** Étagère 3 ».
Deux endroits physiques différents, à dix centimètres l'un de l'autre, sous
le même mot.

## Les trois objets et leur nom officiel

| Objet | Nom à l'écran | Où |
|---|---|---|
| Casier numéroté où est déposée la pièce d'identité pendant un prêt | **pochette** | écrans bénévole (`/pret`, `/scanner`, `/sortis`) et page d'aide |
| Lieu où se tient un tournoi ou un élément du programme ; en administration, une zone de la salle de la liste « Lieux du programme », avec son nombre de tables | **lieu** (champ « Lieu » de la fiche) | partout |
| Activité datée dans un lieu, tournoi ou non (table `creneaux`) | **créneau** dans l'administration et les adresses (`/creneaux/…`) ; à l'écran des bénévoles, **tournoi** ou **élément du programme** | fiche courte, gestion des tournois et du programme |
| Tournoi visible du public dont les inscriptions ne sont pas ouvertes ; le geste | **Annoncé** ; **Annoncer au public**, **Retirer de l'annonce** (un élément du programme, lui, se **publie**) | gestion des tournois, pages publiques |
| Tournoi qui ne se tiendra pas, lisible à son adresse, inscrits gardés ; le geste et son inverse | **Annulé** ; **Annuler le tournoi**, **Rétablir le tournoi** (ou **Rétablir en brouillon**). « Retirer » et « supprimer » sont d'autres gestes | gestion des tournois, pages publiques, écran de salle |
| Personne ou équipe inscrite à un tournoi ; les gestes d'un bénévole | **inscrit**, **équipe inscrite** ; **Inscrire**, **Inscrire quand même**, **Corriger** (le nom, sans réinscrire), **Retirer**, **Effacer les membres**. « Participant » reste le mot des classements | écran des inscrits, gestion des tournois |
| Qui a remporté un tournoi : un pseudo ou un nom d'équipe, un seul ; la page publique | **Gagnant** (jamais « vainqueur » pour ce qu'un bénévole enregistre : l'arbre, lui, désigne le vainqueur d'une rencontre) ; **Palmarès**. **Effacer** le gagnant (un bénévole), **Purger** les gagnants (l'administrateur) | gestion et page d'un tournoi, `/palmares`, écran de salle (**Derniers gagnants**), administration |
| Vue du week-end, une ligne par lieu (`/grille`) | **Grille par lieu** (jamais « Gantt ») | pages publiques, gestion |
| Ce qui a lieu à l'instant ; ce qui commence dans les deux heures | **En ce moment** ; **Ensuite** | page Programme |
| Endroit où se tient un rendez-vous hors événement (un bar, une médiathèque, une école) | **lieu** | module Rendez-vous |
| Occurrence datée, quel que soit son type ; menus « Nos rendez-vous » | **rendez-vous** | module Rendez-vous |
| Les trois types d'un rendez-vous | **Soirée**, **Intervention**, **Événement extérieur** | module Rendez-vous |
| Récurrence identifiée (lieu par défaut, règle de date, horaire) | **rendez-vous régulier** | module Rendez-vous |
| Jeu qui a servi à un rendez-vous, noté au scan ou sur la liste de fin ; jamais un prêt | **jeu joué** (« Joué ce soir », « Joué aujourd'hui ») | module Rendez-vous |
| Départ d'une valise (un emplacement) avec ses jeux, pour un ou plusieurs rendez-vous, jusqu'à son retour contrôlé ; jamais un prêt | **sortie de valise**, à l'écran « Valises » ; un jeu y est **revenu**, **manquant** ou **retrouvé** | module Rendez-vous |
| Aller chercher les boîtes d'une séance et les sortir avant son début ; les gestes | **Préparer** (au scanner), **Préparer la sortie des boîtes** (gestion), **Pas besoin**, **Les montrer à nouveau**, **Arrêter**, **La sortir quand même**, **Ne rien faire, scanner la suivante**. Une boîte y est **sortie pour un tournoi** ou **pour une démo**, comme au comptoir | scanner, gestion d'un tournoi, jeux liés |
| Titre du catalogue rattaché à un tournoi ou un élément du programme | **jeu lié** ; **Choisir les jeux liés**, **Lier**, **Retirer** | gestion des tournois et du programme |
| Place d'une boîte de jeu, à l'événement ou au local | **rangement**, et **emplacement** pour une place nommée de la liste | module Rangement |

## Règles

1. **« Emplacement » est réservé au module Rangement.** Il n'y désigne plus
   qu'une seule chose — la place d'une boîte — donc il n'y a plus
   d'ambiguïté à lever. Ne pas le réintroduire pour parler d'une pochette ou
   du lieu d'un tournoi.
2. **« Pochette » ne s'écrit jamais à côté d'un NUMÉRO sur un écran public.**
   C'est la contrainte de sécurité d'origine, et elle reste entière : un
   numéro de pochette dit où se trouve une pièce d'identité. Concrètement :
   - `/live` (projeté en salle) n'affiche aucun numéro, et un test le
     vérifie, mot compris ;
   - la liste des jeux sortis, seule à montrer les numéros en dehors de
     `/pret`, est une page bénévole à part (`/sortis`, lot bilan-1) : la
     route exige le jeton, et `/stats`, que l'administrateur peut rendre publique
     (lot bilan-2), n'en porte plus aucun ;
   - le numéro est de toute façon **effacé à la clôture du prêt** (fiche D5,
     `docs/specification.md` §3.2).

   Le **mot** seul, lui, n'est pas sensible : le wiki public et la
   spécification l'emploient depuis toujours. C'est pourquoi la page d'aide
   `/aide`, bien que publique, dit « pochette » — elle décrit le geste du
   bénévole et doit employer les mots de l'écran qu'elle explique
   (arbitrage Simon, 2026-07-18).
3. **Ne renommer que des chaînes AFFICHÉES.** Aucun nom de colonne
   (`prets.numero_pochette`, `tournois.emplacement`), de champ de formulaire
   (`name="emplacement"`), de clé de dictionnaire, d'en-tête CSV ou de champ
   `.ics` ne doit suivre : le gain serait nul et le risque de régression réel
   (imports, exports, tests, sauvegardes restaurées).

   À noter : le renommage **rapproche** l'interface du code, où
   `numero_pochette` et la table `pochettes` sont les noms d'origine. C'est
   l'euphémisme d'affichage qui disparaît, pas une abstraction qui s'ajoute.

4. **« Lieu » a deux portées, le même sens** (série soirees, 2026-11-27) :
   l'endroit d'un tournoi (base des tournois, « Lieu / table ») et celui
   d'un rendez-vous hors événement (base de prêt, `lieux_rendez_vous`). Le
   mot est gardé : il dit la même chose, et les deux ne se croisent sur
   aucun écran. La liste « Lieux du programme » (série creneaux, base des
   tournois, `lieux_creneaux`) n'ouvre pas une troisième portée : c'est le
   lieu d'un tournoi ou d'un élément du programme, devenu une zone nommée de
   la salle avec un **nombre de tables** (combien de jeux peuvent s'y jouer
   en même temps), là où l'on tapait jusqu'ici un texte libre. « Événement » reste réservé à l'événement annuel : un
   rendez-vous du type « Événement extérieur » est l'événement d'une AUTRE
   structure, et le mot ne s'emploie qu'avec cet adjectif.

5. **La fiche courte ne dit pas « créneau »** (série creneaux, lot 3). Les
   bénévoles arrivent par « + Nouveau tournoi » ou « + Nouvel élément » : la
   page s'intitule **Nouveau tournoi** ou **Nouvel élément du programme**
   selon l'adresse d'arrivée, et en modification **Modifier le tournoi** ou
   **Modifier l'élément du programme** selon ce qui est enregistré. Ce qui
   fait un tournoi est la case **C'est un tournoi**, pas le type. « Créneau »
   reste le mot de l'administration et des adresses ; le public voit
   « Programme » et « Tournois ».

6. **« Sortie » d'une valise n'est jamais « sorti » du comptoir** (série
   soirees, lot 4). Au comptoir, un jeu **sorti** a un prêt en cours et une
   pochette ; une boîte partie en valise n'a ni l'un ni l'autre, et l'écran
   de prêt l'ignore. Le nom complet est **sortie de valise** (ou, sur les
   écrans du module, « Valises », « la sortie ») ; ses jeux sont **partis**
   puis **revenus**, **manquants** ou **retrouvés** — jamais « sortis » ni
   « rendus », réservés au comptoir.

## Garde-fous en place

- `tests/test_rangement.py::test_d3_mot_emplacement_absent_des_ecrans_de_pret`
  — le mot ne doit pas revenir sur `/pret` ni `/aide`. Le test porte sur le
  HTML **rendu**, donc il ignore les noms de variables et de champs, qui eux
  ne bougent pas.
- `tests/test_rangement.py::test_d3_retour_dune_boite_rangee_deux_noms_distincts`
  — le scénario qui a motivé la fiche.
- `tests/test_routes.py::test_live_page` / `test_live_data` — absence du mot
  **et** du numéro sur l'écran de salle.
