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
| Lieu où se tient un tournoi ou un élément du programme ; en administration, une zone de la salle de la liste « Lieux du programme », avec son nombre de tables | **lieu** (« Lieu / table ») | partout |
| Endroit où se tient un rendez-vous hors événement (un bar, une médiathèque, une école) | **lieu** | module Rendez-vous |
| Occurrence datée, quel que soit son type ; menus « Nos rendez-vous » | **rendez-vous** | module Rendez-vous |
| Les trois types d'un rendez-vous | **Soirée**, **Intervention**, **Événement extérieur** | module Rendez-vous |
| Récurrence identifiée (lieu par défaut, règle de date, horaire) | **rendez-vous régulier** | module Rendez-vous |
| Jeu qui a servi à un rendez-vous, noté au scan ou sur la liste de fin ; jamais un prêt | **jeu joué** (« Joué ce soir », « Joué aujourd'hui ») | module Rendez-vous |
| Départ d'une valise (un emplacement) avec ses jeux, pour un ou plusieurs rendez-vous, jusqu'à son retour contrôlé ; jamais un prêt | **sortie de valise**, à l'écran « Valises » ; un jeu y est **revenu**, **manquant** ou **retrouvé** | module Rendez-vous |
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
     route exige le jeton, et `/stats`, qu'un bureau peut rendre publique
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

5. **« Sortie » d'une valise n'est jamais « sorti » du comptoir** (série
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
