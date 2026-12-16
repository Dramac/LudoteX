"""
Journal d'activité — socle d'écriture (lot B, étape 3 de
docs/conception-journal.md).

Ce module ne connaît AUCUN point d'appel métier : c'est le lot C qui posera
les appels depuis les routes (§5.2 — jamais depuis les services). Ici :
- le vocabulaire FERMÉ des actions (§3.2) ;
- la fonction unique `journaliser()` qui construit une ligne et l'émet ;
- la configuration du logger dédié `ludotex.journal` (fichier tournant +
  console optionnelle) ;
- la lecture des dernières lignes d'un fichier sans jamais le charger en
  entier, réutilisée à la fois par l'écran `/admin/journal` et par
  `scripts/journal.py`.

IMPÉRATIF ABSOLU (§5.1) : `journaliser()` NE LÈVE JAMAIS. Disque plein,
permissions refusées, fichier verrouillé : tout est avalé. Un journal qui
empêche un prêt est pire que pas de journal du tout.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
from datetime import datetime
from pathlib import Path

from app import admin_auth, auth, services
from app.config import JOURNAL_CONSOLE
from app.db import get_connection
from app.services import FUSEAU_LOCAL

LOGGER_NAME = "ludotex.journal"

# Nom sur lequel les avertissements internes (fichier illisible, action hors
# vocabulaire…) sont émis — le logger standard d'uvicorn, déjà surveillé en
# production (voir app/main.py, qui l'utilise pour le filet 500 et l'alerte
# jeton absent).
_LOGGER_AVERTISSEMENTS = "uvicorn.error"

# ---------------------------------------------------------------------------
# Vocabulaire fermé (§3). Une seule liste de constantes : toute valeur qui
# n'y figure pas est REFUSÉE par `journaliser()` (rien n'est écrit), pas
# ignorée en silence côté avertissement — sans quoi on se retrouve avec
# `retour`, `rendu` et `rendre` dans le même fichier six mois plus tard.
#
# Construite dès cette étape à partir des tables §2.1/§2.2/§2.3 de la
# conception, alors même qu'aucun appel n'existe encore (lot C) : le test de
# vocabulaire fermé n'a de sens que si la liste est déjà celle qui sera
# utilisée en vrai, pas un sous-ensemble provisoire.
# ---------------------------------------------------------------------------
MODULES = {
    "pret", "catalogue", "tournois", "programme", "planning",
    "rangement", "live", "stats", "admin",
    # Tombola (série tombola, lot 1) : tirages et remises des lots.
    "tombola",
    # Rendez-vous hors événement (série soirees, lot 1).
    "rendez_vous",
}

ACTIONS = {
    # --- Priorité 1 — configuration et administration (§2.1) --------------
    "jeton_reinitialise",
    "jeton_prolonge",
    "motdepasse_change",
    # Mot de passe du bureau (série bureau, lot 1), posé ou retiré par
    # l'admin : même règle que `motdepasse_change` — ni mot de passe ni
    # empreinte, seul le motif d'un refus en `detail`.
    "motdepasse_bureau_change",
    "motdepasse_bureau_retire",
    "connexion_reussie",
    "connexion_echouee",
    "import_csv",
    "sauvegarde_restauree",
    # Une archive sortie du serveur : le téléchargement direct de la
    # sauvegarde complète ET celui d'une archive du serveur. Une archive
    # contient la base du planning, donc les noms et contacts des bénévoles :
    # savoir qu'elle est sortie, et quand, est la seule trace possible une fois
    # le fichier parti. `objet` porte la nature (« Sauvegarde complète »,
    # « Sauvegarde de routine »…), `ref` le nom de l'archive du serveur —
    # jamais un chemin, jamais le contenu.
    "sauvegarde_telechargee",
    "cloture_prets",
    "module_modifie",
    "rangement_contexte_modifie",
    "rangement_visibilite_modifiee",
    "rangement_lot_applique",
    # Annonce libre de l'écran de salle : `objet` porte la DURÉE à la pose,
    # rien à l'effacement — jamais le texte, servi au public et susceptible de
    # nommer quelqu'un (RGPD-01, verrouillé par tests/test_journal_interdits.py).
    "annonce_posee",
    "annonce_effacee",
    # Interrupteur du bureau qui ouvre l'annonce aux bénévoles
    # (/admin/ecran-salle, série annonce) : `objet` porte l'état retenu
    # (« ouverte » / « fermée »). Écrit au changement seulement, comme la
    # visibilité d'un module : c'est un réglage d'ACCÈS, pas d'affichage.
    "annonce_benevoles_modifiee",
    # Alerte « rapportez les exemplaires » avant un tournoi
    # (docs/conception-alerte-tournoi.md, D11) : seul l'ENREGISTREMENT du
    # modèle de message est journalisé — son affichage en salle est un calcul
    # de lecture, pas un événement, et les deux délais sont des entiers sans
    # texte à relire. Deux actions plutôt qu'une, comme l'annonce libre
    # ci-dessus ; mais ici « éteinte » dit quel message a été retiré, car ce
    # modèle ne nomme personne — l'annonce, elle, ne journalise jamais son
    # texte (RGPD-01).
    "alerte_posee",
    "alerte_effacee",
    "evenement_date_modifiee",
    "evenement_nom_modifie",
    # Éditions de l'événement (série bilan, lot 3 ; app/editions.py) : `objet`
    # porte le nom de l'édition et ses jours — un texte publié par le bureau,
    # comme le nom de l'événement, pas une donnée personnelle ; `ref` son
    # identifiant. Écrit au changement réel seulement ; un refus (dates
    # invalides, chevauchement) n'écrit rien.
    "edition_creee",
    "edition_modifiee",
    "edition_supprimee",
    # Réglage d'impression des étiquettes (/admin/etiquettes) : le code de la
    # boîte y figure ou non. `objet` porte l'état retenu (« affiché » /
    # « masqué ») — un réglage d'affichage, aucune donnée personnelle.
    "etiquette_code_modifie",
    # Même écran, même formulaire : le format du code de classement imprimé à
    # côté. `objet` porte le format retenu (« dense » / « lisible ») — un
    # réglage d'affichage, aucune donnée personnelle. Écrit au changement
    # seulement, comme la ligne ci-dessus.
    "etiquette_format_modifie",
    # Identité de l'association (/admin/identite) : le nom du déploiement,
    # distinct du nom de l'ÉDITION ci-dessus, et les trois réglages qui
    # alimentent la page « À propos ».
    #
    # `objet` NE PORTE PAS la valeur pour la présentation et le contact, à la
    # différence des noms ci-dessus : une adresse e-mail est une donnée
    # PERSONNELLE dès qu'elle désigne quelqu'un, et le journal est conçu pour
    # n'en contenir aucune (voir docs/conception-journal.md). Ces deux lignes
    # ne disent donc que « renseigné » ou « effacé ». L'URL d'un dépôt public
    # n'est pas une donnée personnelle : elle part telle quelle.
    "association_nom_modifie",
    "association_presentation_modifiee",
    "association_contact_modifie",
    "association_depot_modifie",
    # Logo déposé ou retiré depuis /admin/identite. `objet` ne porte JAMAIS le
    # nom du fichier téléversé — il vient du poste de la personne qui dépose et
    # peut contenir un prénom, un nom de client, un chemin — mais seulement
    # « déposé » ou « retiré ». Un refus, lui, part en `ok=False` avec le motif
    # dans `detail` (voir app/logo.py::LogoRefuse).
    "association_logo_modifie",
    # Couleur de thème réglée depuis /admin/identite. `objet` porte la valeur
    # (« #2a2724 » ou « effacée ») : un code hexadécimal ne désigne personne.
    "association_couleur_modifiee",
    "inscription_tournoi_modifiee",
    "planning_purge",
    "formation_reinitialisee",
    "jeu_cree",
    "exemplaire_ajoute",
    # Fiche d'un jeu corrigée à l'écran (série « fiche », lot 1) : `objet` =
    # le nom du jeu, `ref` = sa référence. Écrit seulement si une valeur a
    # réellement changé. Jamais les valeurs elles-mêmes : un descriptif n'a
    # rien à faire dans le journal.
    "jeu_modifie",
    # Les trois lettres de classement d'un titre effacées d'un coup. Même
    # `objet` et `ref` que ci-dessus.
    "lettres_effacees",
    # Les boîtes d'un jeu rattachées à un autre jeu (série « fiche », lot 5).
    # `objet` = le nom du jeu CIBLE, suivi du nombre de boîtes et de la
    # RÉFÉRENCE du jeu d'origine (« Timelines ← 3 boîtes de TIME_LINE ») :
    # `detail` ne s'écrit qu'en échec, et le jeu d'origine, supprimé, n'a plus
    # de nom à lire. `ref` = la référence cible. JAMAIS le texte tapé dans la
    # recherche qui a mené au jeu cible : un champ libre ne s'écrit nulle part.
    "exemplaires_rattaches",
    # Une boîte retirée du parc, puis remise en service (série comptoir,
    # lot 6). `ref` = le CODE de la boîte, `objet` = le LIBELLÉ du motif,
    # choisi dans une liste fermée (`services.MOTIFS_RETRAIT`) — vide sans
    # motif, et jamais rien d'autre : le retrait n'a pas de champ libre.
    "exemplaire_retire",
    "exemplaire_remis_en_service",
    # Un QR éphémère nommé au comptoir, puis son nom corrigé tant que la
    # boîte n'est jamais sortie (série comptoir, lot 8a). `ref` = le CODE
    # (« X03 »), `objet` = le NOM DU JEU en base — un nom d'objet, comme celui
    # que portent toutes les actions de prêt. Un refus (nom vide, trop long,
    # QR nommé autrement entre-temps) part en `ok=False`, la raison en
    # `detail`, et JAMAIS le texte refusé : le champ est une porte.
    "ephemere_nomme",
    "ephemere_nom_corrige",
    # Un QR éphémère libéré en fin d'événement (série comptoir, lot 8b) : sa
    # boîte prend un autre code et quitte le parc, le code imprimé redevient
    # vierge. `ref` = « ANCIEN → NOUVEAU » (« X03 → X03-2026 ») : les deux
    # codes s'y retrouvent par une recherche ; `objet` = le NOM DU JEU en
    # base, comme `ephemere_nomme`. UNE ligne par boîte : le retrait qui
    # l'accompagne (motif `passage`) n'écrit pas `exemplaire_retire`, il
    # fait partie du même geste. Rien n'est écrit pour une boîte sortie ou
    # un QR déjà vierge.
    "ephemere_libere",
    # Jeux demandés au comptoir (série comptoir, lot 11 ; app/jeux_demandes.py).
    # Le NOM d'un jeu demandé est un texte libre, une porte : il n'entre
    # JAMAIS ici, ni en `objet`, ni en `ref`, ni en `detail`. Une demande
    # notée n'a pas d'objet (un refus porte sa raison fermée, `vide` ou
    # `long`, en `detail`) ; les gestes du bureau portent un NOMBRE en `objet`
    # (« 3 demandes », « 12 jeux » pour l'export). Contrôle statique :
    # tests/test_jeux_demandes.py. Un double envoi n'écrit rien.
    "jeu_demande_notee",
    "jeux_demandes_fusionnes",
    "jeux_demandes_supprimes",
    "jeux_demandes_purges",
    "jeux_demandes_exportes",
    # Un import a défait des corrections faites à l'écran. `objet` porte le
    # NOMBRE de fiches concernées, jamais les valeurs : le détail est dans le
    # message affiché au bureau, pas ici.
    "import_corrections_defaites",
    # Copie d'une fiche BoardGameGeek récupérée (série « fiche », lot 2), par
    # le bouton de la fiche ou dans la foulée d'un identifiant enregistré.
    # `objet` = le nom du jeu, `ref` = sa référence. Un échec part en
    # `ok=False`, avec en `detail` le CODE fermé de l'issue
    # (`bgg_api.MESSAGES_ECHEC`) — jamais le jeton, jamais la réponse de BGG.
    "bgg_fiche_recuperee",
    # Un lot de copies BGG récupéré depuis la liste des jeux. `objet` porte
    # les NOMBRES (« 100 récupérées, 85 images copiées, 242 restantes »), rien
    # d'autre — jamais l'adresse d'une image. Un arrêt sur échec part en
    # `ok=False` avec le code de l'issue en `detail` : celui de l'API
    # (`bgg_api.MESSAGES_ECHEC`), ou, pour la copie des images de boîte,
    # `image_` suivi du code d'arrêt de `vignettes.copier_lot` (« image_panne »,
    # « image_bloque », « image_attendre », « image_disque »).
    "bgg_lot_recupere",
    # Réglage « lien BoardGameGeek sur les fiches publiques » de
    # /admin/identite. `objet` = « affiché » ou « masqué ». Écrit au
    # changement seulement.
    "bgg_lien_public_modifie",
    # Réglage « image de la boîte sur les fiches publiques » de
    # /admin/identite (série « images », lot 2). `objet` = « affichées » ou
    # « masquées ». Écrit au changement seulement ; jamais l'adresse d'une image.
    "bgg_images_publiques_modifie",
    # « Chercher sur BGG » depuis la fiche d'un jeu (série « fiche », lot 3).
    # `objet` = le nom de NOTRE jeu, `ref` = sa référence — JAMAIS le texte
    # cherché, que le bureau a pu retaper (« Chercher un autre nom ») : un
    # champ libre ne s'écrit nulle part. Un échec part en `ok=False`, avec le
    # code de l'issue en `detail`. Ligne écrite parce que la recherche garde
    # en base les copies des fiches candidates, et pour suivre les refus de BGG.
    "bgg_recherche",
    # « C'est ce jeu » : le jeu est relié à la fiche BGG choisie parmi les
    # candidats. Même `objet` et `ref`. Une liaison par la case de l'éditeur,
    # elle, reste un `jeu_modifie`.
    "bgg_relie",
    # « Ce jeu n'est pas sur BGG » posé, puis retiré (« Annuler : ce jeu est
    # peut-être sur BGG »). Même `objet` et `ref`. Écrit au changement
    # seulement.
    "bgg_absent_marque",
    "bgg_absent_retire",
    # --- Priorité 2 — tournois, programme, planning (§2.2) -----------------
    "tournoi_cree",
    "tournoi_modifie",
    "tournoi_supprime",
    "tournoi_etat_change",
    "tournoi_lance",
    "tournoi_resultats_saisis",
    "tournoi_ronde_generee",
    # Gagnant d'un tournoi (lot creneaux-6b) : l'objet est le TOURNOI, jamais le nom du
    # gagnant, refus compris (`detail` : un code fermé). La purge de l'administrateur
    # ne porte qu'un nombre et le grain.
    "tournoi_gagnant_enregistre",
    "tournoi_gagnant_efface",
    "gagnants_purges",
    # Responsables et consignes internes des séances (lot creneaux-7) : jamais un texte,
    # ni à l'écriture (fiche, import : `tournoi_modifie`, `programme_import`), ni à la
    # purge de l'administrateur, qui ne porte qu'un nombre de séances et le grain.
    "internes_purges",
    "participant_ajoute",
    "participant_supprime",
    # Inscrit corrigé, ou ses membres effacés (lot creneaux-6c) : l'objet est le
    # TOURNOI, jamais l'ancien nom ni le nouveau.
    "participant_corrige",
    "tournois_jour_ouverts",
    "programme_cree",
    "programme_modifie",
    "programme_supprime",
    "programme_etat_change",
    "programme_type_cree",
    "programme_type_modifie",
    "programme_type_supprime",
    # Liste des publics visés du programme : mêmes trois verbes que les types.
    "programme_public_cree",
    "programme_public_modifie",
    "programme_public_supprime",
    # Liste des lieux du programme (série créneaux) : mêmes trois verbes ;
    # l'objet est le nom du lieu, jamais son nombre de tables.
    "programme_lieu_cree",
    "programme_lieu_modifie",
    "programme_lieu_supprime",
    # Import du programme depuis un tableur (lot creneaux-4). `objet` = des
    # NOMBRES (créés, modifiés, annulés, lieux, types) ; jamais un titre, un
    # lieu ni le nom du fichier. Un refus part en `ok=False`, motif en `detail`.
    "programme_import",
    "planning_questionnaire_ferme",
    "planning_genere",
    "planning_publie",
    "planning_case_modifiee",
    # --- Priorité 3 — prêts, malgré la redondance (§2.3) -------------------
    "pret",
    "retour",
    "re_pret",
    "sortie_tournoi",
    # Sortie pour une démo (lot comptoir-3) : comme le tournoi, sans pochette
    # ni pièce d'identité — et donc jamais de numéro dans la ligne.
    "sortie_demo",
    # Transfert de pochette (docs/conception-transfert-pochette.md §9) :
    # rendre une boîte et en prêter une autre sans déplacer la pochette.
    "transfert",
    # Même geste, mais précédé de la clôture d'un prêt jamais scanné en retour
    # sur la boîte emportée (§6 de la même note). C'est la SEULE écriture de
    # l'application qui ferme deux prêts d'un coup : elle porte un nom distinct
    # pour être relisible sans ambiguïté dans /admin/journal, où le nom brut
    # s'affiche (il n'existe pas de table de libellés).
    "transfert_avec_cloture",
    # Le bénévole remplace le numéro proposé par un autre, juste après le
    # prêt (services.changer_pochette). Le numéro lui-même n'est JAMAIS
    # journalisé, comme pour toutes les actions de prêt.
    "pochette_changee",
    # Un numéro écarté par ce changement est remis en service (lot
    # comptoir-10), depuis le bandeau qui suit le changement ou depuis la page
    # Jeux sortis. Sans le numéro, ici non plus ; un tap sans effet (double
    # tap, déjà en service) n'écrit rien.
    "pochette_remise_en_service",
    # --- Carnet de maintenance (docs/conception-signalements.md §10) --------
    # Le geste bénévole et sa clôture par le bureau. Le CRUD des catégories
    # relève, lui, de la configuration : mêmes trois verbes que les types de
    # programme, et comme eux l'archivage, la réactivation et le
    # réordonnancement restent HORS journal — ce sont des ajustements de
    # présentation, pas des faits qu'on cherche après coup.
    "signalement_cree",
    "signalement_traite",
    "categorie_signalement_creee",
    "categorie_signalement_modifiee",
    "categorie_signalement_supprimee",
    # --- Tombola (docs/conception-tombola.md) -------------------------------
    # LES NUMÉROS FIGURENT AU JOURNAL, et ce n'est pas une faille : un numéro
    # de tombola ne désigne personne. L'application ne sait pas qui détient
    # quel billet — aucun nom n'est jamais noté, nulle part —, et le numéro est
    # de toute façon affiché en public. Rien d'autre n'est écrit : il n'existe
    # aucun champ de texte libre dans ce module.
    #
    # Un tirage : `objet` = le mode (« manuel » ou « aleatoire »), `ref` = les
    # numéros affichés, séparés par des espaces. Un formulaire envoyé deux fois
    # (même jeton) ne produit qu'une ligne : le second envoi n'écrit rien.
    "tombola_tirage",
    # Un lot remis, une remise annulée (dans la minute), un numéro retiré pour
    # erreur de saisie (dans les cinq minutes) : `objet` = le numéro. Un geste
    # sans effet (double remise, annulation tardive) n'écrit rien.
    "tombola_lot_remis",
    "tombola_remise_annulee",
    "tombola_erreur_saisie",
    # Faute de frappe corrigée dans le tirage d'origine (lot 2) : `objet` =
    # « ancien → nouveau » (« 87 → 78 »), lisible d'un coup d'œil sur
    # /admin/journal ; `ref` = le numéro affiché. Action PROPRE plutôt qu'un
    # `tombola_tirage` de plus : ce n'est pas un tirage, et la compter comme
    # tel fausserait toute lecture du journal par tirage. Un second envoi du
    # même formulaire n'écrit rien.
    "tombola_numero_remplace",
    # --- Rendez-vous hors événement (série soirees, lot 1 ;
    # docs/conception-rendez-vous.md) ----------------------------------------
    # Écrits par le bureau seul. `ref` porte l'identifiant (lieu, régulier ou
    # rendez-vous) ; `objet`, au plus un NOMBRE de rendez-vous créés ou
    # retirés. JAMAIS un nom de lieu, un intitulé ni un motif d'annulation :
    # ils sont publiés sur la page, le journal n'a pas à les recopier.
    # La création automatique (trois mois glissants) n'est pas un geste :
    # elle n'écrit rien ici.
    "lieu_cree",
    "lieu_modifie",
    "lieu_archive",
    "lieu_reactive",
    "regulier_cree",
    "regulier_modifie",
    "regulier_archive",
    "regulier_reactive",
    "rendez_vous_ajoute",
    "rendez_vous_deplace",
    "rendez_vous_modifie",
    "rendez_vous_annule",
    "rendez_vous_retabli",
    "rendez_vous_supprime",
    # Fréquentation (série soirees, lot 2 ; app/frequentation.py). Le
    # compteur « + » / « − » n'est PAS journalisé : un geste répété des
    # dizaines de fois par soirée noierait la supervision, et chaque appui
    # ne dit rien de plus que le total. Le sont : la saisie directe d'un
    # total et sa remise à « pas encore compté » (`ref` = l'identifiant du
    # rendez-vous, rien d'autre), et chaque export du bilan (`objet` = le
    # format, « xlsx » ou « pdf »). Des totaux, jamais une personne.
    "frequentation_saisie",
    "frequentation_effacee",
    "frequentation_exportee",
    # Les jeux d'un rendez-vous (série soirees, lot 3 ; app/jeux_rendez_vous.py).
    # Journalisés : l'ajout et le retrait d'un emplacement (`ref` = le
    # rendez-vous, `objet` = l'identifiant de l'emplacement, jamais son nom)
    # et l'enregistrement de la liste de fin (`objet` = « 3 ajoutés, 1
    # retiré »). PAS « Joué ce soir », ni son annulation, ni « Le ranger à… » :
    # gestes répétés boîte après boîte, même motif que le compteur ci-dessus.
    "rendez_vous_emplacement_ajoute",
    "rendez_vous_emplacement_retire",
    "jeux_joues_enregistres",
    # Les sorties de valise (série soirees, lot 4 ; app/valises.py). `ref` =
    # l'identifiant de la sortie ; `objet`, au plus un identifiant (la valise
    # au départ, la boîte d'un manquant) ou le nombre de manquants. JAMAIS le
    # nom d'une valise ni le texte d'un signalement. PAS chaque boîte scannée
    # au retour ni les cases du contrôle sans caméra : gestes répétés, même
    # motif que le compteur et « Joué ce soir ».
    "valise_partie",
    "valise_sortie_modifiee",
    "valise_sortie_annulee",
    "valise_retour_termine",
    "valise_retour_rouvert",
    "valise_manquant_retrouve",
    "valise_manquant_signale",
}

# Longueurs de troncature (§3.3) : assainissement obligatoire, pas défensif.
_LONGUEUR_OBJET = 120
_LONGUEUR_DETAIL = 120
_LONGUEUR_REF = 60


def _assainir(texte: str, longueur: int) -> str:
    """Retours à la ligne -> espaces, puis troncature. `json.dumps` fait le reste."""
    return texte.replace("\r", " ").replace("\n", " ")[:longueur]


def _avertir(message: str, *args) -> None:
    """Émet un avertissement sur le logger d'uvicorn, sans jamais lever."""
    try:
        logging.getLogger(_LOGGER_AVERTISSEMENTS).warning(message, *args)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Détermination de « qui » (§5.3)
# ---------------------------------------------------------------------------
def _qui(request) -> str:
    """
    admin_auth.admin_connecte(request)  -> "admin"
    admin_auth.bureau_connecte(request) -> "bureau"
    (mode ouvert : aucun jeton configuré) -> "indetermine"
    auth.acces_valide(request)          -> "benevole"
    sinon                               -> "visiteur"

    L'ORDRE COMPTE : un administrateur ou un membre du bureau connecté a
    aussi accès aux écrans bénévole (voir `auth.peut_ecrire`) ; tester le
    jeton en premier étiquetterait leur activité comme bénévole. Le bureau
    passe AVANT « indéterminé » : en mode ouvert, une session bureau reste
    « bureau ». Il passe APRÈS l'admin : un poste qui porte les deux sessions
    agit en administrateur.

    Le mode ouvert doit être détecté explicitement (pas via `acces_valide`,
    qui renvoie vrai pour tout le monde dans ce cas) : sinon tout le trafic
    d'une installation de développement serait étiqueté « bénévole ».
    """
    if admin_auth.admin_connecte(request):
        return "admin"
    if admin_auth.bureau_connecte(request):
        return "bureau"
    conn = get_connection()
    try:
        jeton_configure = auth.jeton_actuel(conn) is not None
    finally:
        conn.close()
    if not jeton_configure:
        return "indetermine"
    if auth.acces_valide(request):
        return "benevole"
    return "visiteur"


# ---------------------------------------------------------------------------
# Écriture
# ---------------------------------------------------------------------------
def journaliser(
    request,
    module: str,
    action: str,
    *,
    objet: str | None = None,
    ref: str | None = None,
    ok: bool = True,
    detail: str | None = None,
    qui: str | None = None,
    appareil: str | None = None,
) -> None:
    """
    Construit une ligne JSON et l'émet sur le logger `ludotex.journal`.

    Args:
        request: la requête FastAPI (ou tout objet portant `.cookies`,
            suffisant pour tout ce que cette fonction interroge — c'est ce
            que les tests utilisent).
        module, action: vocabulaire FERMÉ (voir MODULES / ACTIONS). Une
            valeur inconnue -> rien n'est écrit, un avertissement est émis.
        objet: libellé lisible de ce sur quoi on a agi (assaini, tronqué).
        ref: clé technique stable (reference_titre, id_tournoi…).
        ok: True si l'action a abouti.
        detail: texte court, utile seulement quand ok est False.
        qui, appareil: ÉCHAPPATOIRE, réservée à `POST /admin/login`
            (« admin » ou « bureau », selon le mot de passe saisi).

    Ne lève JAMAIS : toute exception est avalée, au pire un avertissement est
    émis sur `uvicorn.error`.

    À PROPOS DE `qui` ET `appareil`
    -------------------------------
    Ces deux paramètres sont là pour UN SEUL appelant, la route de connexion
    administrateur (`app/routes/admin.py::login`), et ne doivent pas être
    réutilisés ailleurs : partout ailleurs, laisser cette fonction déduire
    seule est ce qui garantit qu'aucune route ne puisse s'auto-déclarer
    autre chose que ce qu'elle est.

    La connexion admin est le seul cas où la déduction ne PEUT pas être
    juste : la session et le cookie d'appareil sont créés dans la RÉPONSE,
    donc sur la requête entrante `admin_connecte()` est encore faux et, lors
    d'une première connexion, le cookie d'appareil n'existe pas encore. Sans
    ces paramètres, la ligne « connexion réussie » porterait `qui: visiteur`
    et aucun appareil — un filtre « qui = admin » raterait précisément les
    connexions, et le premier accès d'un poste ne serait rattachable à rien.
    """
    try:
        if module not in MODULES:
            _avertir(
                "Journal d'activité : module hors vocabulaire ignoré (%r) — "
                "ajouter la constante dans app/journal.py avant de journaliser.",
                module,
            )
            return
        if action not in ACTIONS:
            _avertir(
                "Journal d'activité : action hors vocabulaire ignorée (%r) — "
                "ajouter la constante dans app/journal.py avant de journaliser.",
                action,
            )
            return

        qui = qui or _qui(request)
        if appareil is None:
            appareil = services.appareil_de(request) if qui != "visiteur" else None

        ligne: dict = {
            "t": datetime.now(FUSEAU_LOCAL).isoformat(timespec="seconds"),
            "qui": qui,
        }
        if appareil:
            ligne["appareil"] = appareil
        ligne["module"] = module
        ligne["action"] = action
        if objet:
            ligne["objet"] = _assainir(str(objet), _LONGUEUR_OBJET)
        if ref:
            ligne["ref"] = _assainir(str(ref), _LONGUEUR_REF)
        ligne["ok"] = bool(ok)
        if not ok and detail:
            ligne["detail"] = _assainir(str(detail), _LONGUEUR_DETAIL)

        logging.getLogger(LOGGER_NAME).info(
            json.dumps(ligne, ensure_ascii=False, separators=(",", ":"))
        )
    except Exception as exc:  # ne jamais lever — cf. docstring du module
        _avertir("Journal d'activité : écriture impossible (%s)", exc)


# ---------------------------------------------------------------------------
# Sortie formatée pour l'œil (§5.5) — PAS du JSON, réutilisée par le
# StreamHandler console ET par scripts/journal.py, pour n'avoir qu'un seul
# endroit qui décide de la mise en forme humaine.
# ---------------------------------------------------------------------------
def formater_console(ligne: dict) -> str:
    """
    '12:37:02  benevole 3F1A9C  pret       retour            7 Wonders Duel'

    Colonnes à largeur fixe, sans couleur (le terminal de destination est un
    SSH sur VPS, pas forcément un terminal riche). Échec marqué en clair.
    """
    t = ligne.get("t") or ""
    heure = t[11:19] if len(t) >= 19 else t
    qui = (ligne.get("qui") or "")[:10]
    appareil = (ligne.get("appareil") or "")[:8]
    module = (ligne.get("module") or "")[:10]
    action = (ligne.get("action") or "")[:18]
    objet = ligne.get("objet") or ""
    base = f"{heure}  {qui:<10}{appareil:<8}{module:<10} {action:<18}{objet}"
    if ligne.get("ok") is False:
        detail = ligne.get("detail")
        base += f"  [ÉCHEC{' — ' + detail if detail else ''}]"
    return base


class _FormateurConsole(logging.Formatter):
    """Reçoit la ligne JSON déjà sérialisée (le message du record) et la
    restitue au format humain. Une ligne illisible retombe sur le message brut
    plutôt que de faire planter la sortie console."""

    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        try:
            ligne = json.loads(message)
        except (ValueError, TypeError):
            return message
        return formater_console(ligne)


def chemin_journal() -> Path:
    """
    Chemin du fichier journal, LU EN DIRECT dans l'environnement (comme
    `_base_url` dans routes/admin.py lit `BASE_URL`) plutôt que via la
    constante `JOURNAL_PATH` importée de `app.config` (figée à l'import du
    process) — c'est ce qui permet à la fixture de test de rediriger le
    fichier sans avoir à recharger le module.
    """
    return Path(os.getenv("JOURNAL_PATH", "data/journal.log"))


# ---------------------------------------------------------------------------
# Configuration du logger (§5.4/§5.5)
# ---------------------------------------------------------------------------
def configurer(journal_path: str | Path | None = None, console: bool | None = None) -> None:
    """
    (Re)configure le logger `ludotex.journal`. Appelée une fois au démarrage
    de l'application (app/main.py, à côté des `init_db()`), et par la fixture
    de test qui redirige `JOURNAL_PATH` vers un `tmp_path` avant chaque test —
    d'où le nettoyage des anciens handlers à chaque appel (idempotent).

    N'importe quel souci d'ouverture du fichier (dossier illisible, chemin
    invalide…) est avalé : le logger reste alors sans handler de fichier, donc
    silencieux, mais `journaliser()` continue de ne jamais lever pour autant.
    """
    chemin = Path(journal_path) if journal_path is not None else chemin_journal()
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False  # sans quoi chaque ligne serait recopiée dans les logs uvicorn

    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

    try:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        fichier = logging.handlers.RotatingFileHandler(
            chemin, maxBytes=5_000_000, backupCount=5, encoding="utf-8"
        )
        fichier.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(fichier)
    except OSError as exc:
        _avertir(
            "Journal d'activité : impossible d'ouvrir %s (%s) — le journal "
            "restera silencieux.", chemin, exc,
        )

    console_actif = JOURNAL_CONSOLE if console is None else console
    if console_actif:
        flux = logging.StreamHandler()
        flux.setFormatter(_FormateurConsole())
        logger.addHandler(flux)


# ---------------------------------------------------------------------------
# Lecture des dernières lignes, par blocs depuis la fin (§6.1/§7)
# ---------------------------------------------------------------------------
def lire_dernieres_lignes(
    chemin: str | Path, limite: int = 200, taille_bloc: int = 8192
) -> list[str]:
    """
    Renvoie au plus `limite` dernières lignes non vides d'un fichier, dans
    l'ordre CHRONOLOGIQUE (la plus ancienne d'abord), sans jamais charger le
    fichier entier en mémoire — on remonte depuis la fin par blocs de
    `taille_bloc` octets.

    Fichier absent ou vide -> liste vide (pas une erreur).
    """
    chemin = Path(chemin)
    try:
        taille = chemin.stat().st_size
    except OSError:
        return []
    if taille == 0:
        return []

    morceaux: list[bytes] = []
    lignes_comptees = 0
    with open(chemin, "rb") as fh:
        reste = b""
        position = taille
        while position > 0 and lignes_comptees <= limite:
            lire = min(taille_bloc, position)
            position -= lire
            fh.seek(position)
            bloc = fh.read(lire) + reste
            parties = bloc.split(b"\n")
            reste = parties[0]
            nouvelles = parties[1:]
            morceaux[0:0] = nouvelles
            lignes_comptees += len(nouvelles)
        if position == 0 and reste:
            morceaux.insert(0, reste)

    texte = [m.decode("utf-8", errors="ignore") for m in morceaux]
    texte = [l for l in texte if l.strip()]
    return texte[-limite:]


def derniere_activite_par_appareil(
    chemin: str | Path, limite: int = 500
) -> dict[str, str]:
    """
    Horodatage de la DERNIÈRE ligne écrite par chaque appareil, dans la
    fenêtre des `limite` dernières lignes du journal.

    Sert la colonne « Dernière activité » de la liste des appareils
    (docs/conception-journal.md §6.2). Trois propriétés voulues :

    - **aucune écriture, aucune colonne de base.** L'information se déduit du
      journal, qui était de toute façon déjà lu par `/admin/journal` ; ajouter
      un `UPDATE` sur le chemin des requêtes est précisément ce que §4.4
      interdit (le projet vient de payer cher les écrivains SQLite sur les
      chemins chauds).
    - **une fenêtre, pas tout l'historique.** On ne remonte que la fin du
      fichier : un appareil silencieux depuis assez longtemps pour en être
      sorti n'apparaît simplement pas dans le résultat.
    - **absent ≠ jamais.** Cette fonction ne renvoie RIEN pour un tel
      appareil ; c'est au gabarit d'afficher « — », surtout pas « jamais »,
      qui serait une affirmation fausse.

    Une ligne illisible (rotation en cours d'écriture) est ignorée en
    silence, comme partout ailleurs à la lecture du journal.

    Returns:
        {identifiant d'appareil: horodatage ISO local}, les lignes sans
        appareil étant ignorées.
    """
    dernieres: dict[str, str] = {}
    for texte in lire_dernieres_lignes(chemin, limite):
        try:
            ligne = json.loads(texte)
        except ValueError:
            continue
        appareil, instant = ligne.get("appareil"), ligne.get("t")
        if not appareil or not instant:
            continue
        # Le fichier est chronologique : la dernière vue gagne. On compare
        # quand même les valeurs plutôt que d'écraser aveuglément, pour rester
        # juste si un jour des lignes arrivaient dans le désordre.
        if instant >= dernieres.get(appareil, ""):
            dernieres[appareil] = instant
    return dernieres


# ---------------------------------------------------------------------------
# Purge des rotations anciennes (§8.1, étape 8 du §11)
# ---------------------------------------------------------------------------
def purger_rotations_anciennes(jours: int = 365) -> int:
    """
    Supprime les fichiers de rotation (`journal.log.1` … `journal.log.5`) dont
    la dernière modification date de plus de `jours` jours.

    Les rotations au-delà de `backupCount=5` disparaissent déjà d'elles-mêmes
    (RotatingFileHandler) : ceci couvre le cas résiduel où une rotation reste
    en place plus d'un an faute de trafic suffisant pour la faire tourner
    (§8.1). Ne touche jamais le fichier COURANT (`journal.log`), seulement ses
    rotations numérotées. Ne lève jamais — même impératif que `journaliser()` :
    une purge qui échoue ne doit rien bloquer.

    Returns:
        Le nombre de fichiers supprimés (0 si rien à purger ou en cas de souci).
    """
    import time

    chemin = chemin_journal()
    limite = time.time() - jours * 86400
    supprimes = 0
    try:
        for rotation in chemin.parent.glob(f"{chemin.name}.*"):
            try:
                if rotation.is_file() and rotation.stat().st_mtime < limite:
                    rotation.unlink()
                    supprimes += 1
            except OSError:
                continue
    except OSError as exc:
        _avertir("Journal d'activité : purge des rotations impossible (%s)", exc)
    return supprimes
