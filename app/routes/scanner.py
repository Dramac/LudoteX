"""
Route du SCANNER caméra embarqué (outil bénévole).

Sert la page `/scanner` qui active la caméra et décode les QR côté navigateur
(toute la logique caméra est dans static/js/scanner.js). Quand un QR est lu, le
JS extrait l'id et redirige vers l'écran prêt/retour `/pret/<id>`.

En secours (étiquette arrachée, QR illisible, caméra capricieuse), un petit
formulaire sous la caméra permet de TAPER le code de la boîte (`id_exemplaire`)
et d'arriver directement sur `/pret/<id>` — sans repasser par le catalogue.

MODE RANGEMENT (docs/conception-rangement.md §4.a)
---------------------------------------------------
Un bénévole peut activer un « mode rangement » : au lieu d'ouvrir la fiche de
prêt, chaque scan (ou saisie manuelle) AFFECTE l'emplacement actif à la boîte,
sans jamais toucher à son état de prêt/pochette. L'emplacement actif est
mémorisé dans un cookie D'APPAREIL (`rangement_actif`, comme le jeton bénévole)
— chaque bénévole garde le sien, pas de réglage serveur partagé (plusieurs
personnes rangent en parallèle dans des zones différentes). Sa valeur se lit
par rapport au CONTEXTE courant (`services.rangement_contexte`, réglable en
admin) : texte libre en contexte "evenement", id d'emplacement en contexte
"local". Toujours résilient (`_etat_rangement`) : une valeur devenue invalide
(contexte changé, emplacement archivé/supprimé entre-temps) est traitée comme
"mode inactif", jamais une erreur.

PENDANT UN RENDEZ-VOUS HORS ÉVÉNEMENT (série soirees, lot 3)
------------------------------------------------------------
Le mode rangement vise le LOCAL quelle que soit la bascule
(`services.rangement_contexte_effectif`) : activation, lecture du cookie et
affectation passent toutes par `services.etat_rangement`. Le menu propose
d'abord les emplacements du rendez-vous en cours. Le cookie porte son
contexte (« local:3 ») : posé pour l'autre contexte, il n'affecte rien et
l'écran demande de choisir un emplacement (« Mode rangement en pause »).

Après « Joué ce soir » (`routes/rendez_vous.py`), le bureau revient ICI,
caméra prête : `GET /scanner?joue=…` affiche la confirmation, pour une
session admin seulement.

POSTE DE COMPTOIR (série grand écran, lot 5)
---------------------------------------------
Sur un ordinateur (fenêtre de 1 024 px ou plus), un membre du bureau tient le
comptoir à la webcam : la page se range en trois zones, les derniers
mouvements à gauche (`mouvements_comptoir`), le scanner au centre, l'annonce
en salle à droite (`routes/live.py::annonce_accessible`, fragment
`_annonce_formulaire.html`). Sous ce seuil, les deux zones ajoutées sont
masquées en CSS : la page d'un téléphone est celle d'avant.

Ces surfaces sont protégées par le jeton bénévole, comme /pret.
"""

import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

import sqlite3

from app import admin_auth, jeux_rendez_vous, journal, services
from app.auth import exiger_jeton
from app.routes import live, preparer
from app.tournoi import sorties
from app.db import get_connection
from app.templating import templates

router = APIRouter(tags=["scanner"])

# Cookie d'appareil portant l'emplacement actif du mode rangement (§4.a).
# Le nom et la résolution du cookie vivent désormais dans `services` : le
# bandeau global de base.html doit les connaître aussi, et ils ne
# doivent avoir qu'un seul domicile. Alias conservé pour la lisibilité locale.
COOKIE_RANGEMENT = services.COOKIE_RANGEMENT
# Durée de vie du cookie : une session de rangement ne dépasse pas une
# journée d'événement ; pas besoin de survivre plus longtemps (contrairement
# au jeton bénévole, qui doit tenir plusieurs jours).
DUREE_COOKIE_RANGEMENT = 12 * 3600  # 12h


def _etat_rangement(conn, request: Request) -> dict:
    """Résout le cookie du mode rangement (voir `services.etat_rangement`)."""
    return services.etat_rangement(conn, request)


# Forme AUTORISÉE d'un chemin de retour (SEC-15) : « / » seul, ou « / » suivi
# d'une lettre ou d'un chiffre, sans espace, caractère de contrôle ni barre
# oblique inverse nulle part. On décrit ce qui est permis plutôt que ce qui est
# interdit, comme les deux autres gardes du projet (`admin.py::
# _retour_emplacement`, `planning/routes.py::_retour`) — qui, elles, peuvent
# se contenter d'un préfixe fixe parce que leur retour reste dans leur module ;
# ici, on quitte le mode rangement depuis N'IMPORTE QUELLE page.
_RETOUR_AUTORISE = re.compile(r"/(?:[A-Za-z0-9][^\\\s\x00-\x1f\x7f]*)?")


def _retour_interne(chemin: str) -> bool:
    """
    Le chemin de retour est-il une URL INTERNE sûre ?

    Refuse tout ce qui pourrait sortir du site (redirection ouverte) : un
    chemin qui ne commence pas par « / », la forme « //hote » qu'un navigateur
    lit comme une URL absolue vers un autre domaine, et sa variante « /\\hote »,
    que la spécification URL normalise pareil. La première version n'arrêtait
    que la première écriture ; d'où la liste blanche `_RETOUR_AUTORISE`. Elle
    ne dépend pas non plus de l'encodage que Starlette applique aujourd'hui à
    l'en-tête Location (qui transforme « \\ » en « %5C ») : c'est un
    comportement de bibliothèque, pas une garantie.
    """
    return _RETOUR_AUTORISE.fullmatch(chemin) is not None


# ---------------------------------------------------------------------------
# Poste de comptoir (série grand écran, lot 5)
# ---------------------------------------------------------------------------
# Sur un ordinateur (≥ 1 024 px), /scanner se range en trois zones : les
# derniers mouvements à gauche, le scanner au centre, l'annonce en salle à
# droite. Sous ce seuil, les deux zones ajoutées sont masquées en CSS et la
# page est celle d'avant. Le serveur ne connaît pas la largeur : il calcule
# toujours (une requête de quelques millisecondes, mesurée au lot).
#
# Dix lignes, et non `live.NB_MOUVEMENTS` (40) : ce nombre-là remplit une
# colonne d'écran projeté pleine hauteur ; ici la colonne partage la page avec
# la caméra, et la question est « qu'est-ce qui vient de se passer ».
NB_MOUVEMENTS_COMPTOIR = 10


def _quand_mouvement(instant_iso: str | None, aujourd_hui) -> str:
    """« 14h05 » pour un mouvement du jour, « 15/11 14h05 » sinon (la liste
    porte tous les mouvements, et ceux d'une autre journée ne doivent pas se
    lire comme d'aujourd'hui) ; vide si l'instant est illisible."""
    try:
        local = datetime.fromisoformat(instant_iso).astimezone(services.FUSEAU_LOCAL)
    except (TypeError, ValueError):
        return ""
    heure = services.format_heure(local)
    return heure if local.date() == aujourd_hui else f"{local:%d/%m} {heure}"


def libelle_mouvement(m: dict) -> str:
    """
    Le geste d'une ligne des derniers mouvements, en mots du comptoir. Le
    motif est rendu : une sortie sans pochette dit pour quoi elle est sortie
    (`services.SORTIES_SANS_POCHETTE`), une erreur de prêt est dite annulée,
    un retour oublié est dit non scanné. Jamais le numéro de pochette, que
    le flux ne porte d'ailleurs pas.
    """
    motif = m.get("motif")
    sortie = services.sortie_sans_pochette(motif)
    if m["type"] == "pret":
        if sortie:
            return f"Sorti {sortie['pour']}"
        if motif == "erreur":
            return "Prêté (erreur, annulé)"
        return "Prêté"
    if sortie:
        return sortie["retour"].capitalize()  # « Retour de tournoi »
    if motif == "erreur":
        return "Prêt annulé"
    if motif == "oubli":
        return "Rendu (retour non scanné)"
    return "Rendu"


def mouvements_comptoir(conn, maintenant: datetime | None = None) -> list[dict] | None:
    """
    Les derniers mouvements du poste de comptoir, TOUS postes confondus
    (arbitrage A du lot : aucune trace de l'appareil dans `prets`, et le
    besoin est « ce qui vient de se passer », pas « qui l'a fait »).

    Chaque ligne : `quand`, `geste`, `type`, `nom`, `id_exemplaire` (le lien
    vers l'écran de prêt de la boîte). Aucun numéro de pochette : l'écran
    d'un ordinateur de comptoir se voit de la file d'attente.

    Ne lève jamais : une base qui ne répond pas donne None, la zone le dit,
    et le scanner s'affiche quand même (« ne jamais bloquer »).
    """
    try:
        lignes = services.derniers_mouvements(conn, NB_MOUVEMENTS_COMPTOIR)
    except sqlite3.Error:
        return None
    aujourd_hui = (maintenant or datetime.now(timezone.utc)).astimezone(services.FUSEAU_LOCAL).date()
    return [{"quand": _quand_mouvement(m["instant"], aujourd_hui),
             "geste": libelle_mouvement(m),
             "type": m["type"],
             "nom": m["nom"],
             "id_exemplaire": m["id_exemplaire"]}
            for m in lignes]


def _comptoir(conn, request: Request, message_annonce) -> dict:
    """
    Les deux zones du poste de comptoir : les derniers mouvements, et le
    formulaire de l'annonce (None quand `live.annonce_accessible` le refuse :
    la zone n'existe pas, la grille passe à deux zones).

    Calculées à chaque rendu de scanner.html, téléphone compris : le serveur
    ne connaît pas la largeur de la fenêtre, et la requête des mouvements
    coûte quelques millisecondes (mesuré au lot). Chacune échoue seule :
    `mouvements_comptoir` rend None, une alerte tournoi illisible laisse le
    formulaire sans zone ; le scanner s'affiche toujours.
    """
    annonce = None
    if live.annonce_accessible(request):
        try:
            annonce = live.contexte_formulaire_annonce(
                conn, message_annonce, retour="/scanner")
        except Exception:  # ne jamais faire tomber le scanner
            annonce = None
    return {"mouvements": mouvements_comptoir(conn), "annonce": annonce}


def _contexte_scanner(conn, request: Request, etat: dict, **extra) -> dict:
    """
    Contexte commun de rendu de scanner.html (état du mode rangement + menu
    local + identifiant d'appareil).

    L'identifiant est affiché ici, et seulement ici, parce que c'est la page
    que le bénévole a sous les yeux quand quelque chose cloche : il permet de
    dire « moi c'est 3F1A9C » au téléphone (docs/conception-journal.md §4.3).
    C'est la SEULE voie de rapprochement, et elle est déclarative — jamais
    l'application ne déduit qui est derrière un identifiant. Absent (mode
    ouvert, aucun cookie) : rien ne s'affiche, plutôt qu'un « non renseigné ».
    """
    emplacements = services.emplacements_actifs(conn) if etat["contexte"] == "local" else []
    # Pendant un rendez-vous : ses emplacements en tête du menu (lot soirees-3).
    ids_rdv = []
    for ident in etat.get("rendez_vous", []):
        ids_rdv += [i for i in jeux_rendez_vous.ids_emplacements(conn, ident) if i not in ids_rdv]
    emplacements_rdv = [e for e in emplacements if e["id_emplacement"] in ids_rdv]
    ctx = {
        "rangement": etat,
        "emplacements_locaux": emplacements,
        "emplacements_rdv": emplacements_rdv,
        "emplacements_autres": [e for e in emplacements if e["id_emplacement"] not in ids_rdv],
        "appareil": services.appareil_de(request),
        # Mode diagnostic du scanner : FAUX par défaut pour toutes les routes
        # qui rendent scanner.html (saisie manuelle, retour de rangement).
        # Seul le GET /scanner le passe à vrai, sur ?debug=1.
        "scan_debug": False,
        # Clavier de la saisie manuelle. Porté ICI, et non dans chacune des
        # trois routes qui rendent scanner.html : le drapeau doit survivre au
        # réaffichage après erreur, sans quoi le bénévole qui a demandé les
        # lettres perd son clavier à l'instant où il corrige son code.
        "lettres": services.clavier_lettres_demande(
            request.query_params.get("lettres", "")
        ),
        "lien_bascule": services.lien_bascule_clavier(request),
    }
    # Préparer la sortie des boîtes d'une séance (lot creneaux-8). Lue à chaque
    # rendu : le compteur vient de la base, il suit ce que font les autres.
    seance, arretee = preparer.active(conn, request)
    if preparer.COOKIE_PREPARER in (extra.get("cookies") or {}):
        seance = None  # la réponse efface le cookie : préparation finie
    ctx["preparation"] = seance
    ctx["preparation_arretee"] = preparer_refus_texte(arretee)
    ctx["propositions"], ctx["nb_masquees"] = (
        ([], 0) if seance or etat["actif"] else preparer.propositions(conn, request))
    ctx["comptoir"] = _comptoir(conn, request, extra.pop("message_annonce", None))
    ctx.update(extra)
    ctx["prep_refus_texte"] = preparer_refus_texte(ctx.get("prep_refus"))
    return ctx


def preparer_refus_texte(code: str | None) -> str | None:
    """La phrase d'un refus de préparation (code FERMÉ, jamais un texte venu de l'URL)."""
    if not code:
        return None
    return sorties.REFUS.get(code)


def _page(conn, request: Request, etat: dict, **extra):
    """
    Rend scanner.html. Une préparation dont la séance ne se prépare plus (annulée,
    supprimée, module désactivé…) s'arrête ici : son cookie est effacé, et l'écran
    le dit (`preparation_arretee`).
    """
    ctx = _contexte_scanner(conn, request, etat, **extra)
    reponse = templates.TemplateResponse(request, "scanner.html", ctx)
    if ctx["preparation_arretee"]:
        reponse.delete_cookie(preparer.COOKIE_PREPARER)
    for nom, (valeur, duree) in (extra.get("cookies") or {}).items():
        if valeur is None:
            reponse.delete_cookie(nom)
        else:
            preparer.cookie(reponse, request, nom, valeur, duree)
    return reponse


@router.get("/scanner")
def scanner(request: Request, debug: str = "", lettres: str = "", joue: str = "",
            rdv: str = "", ex: str = "", prep: str = "", ok: str = "", fin: str = "",
            corrigee: str = "", _=Depends(exiger_jeton)):
    """
    Page du scanner caméra.

    `?debug=1` allume le MODE DIAGNOSTIC de static/js/scanner.js : sous la
    ligne de statut s'affichent la résolution fournie par la caméra, celle
    réellement décodée, le temps moyen d'un décodage et le délai jusqu'à la
    première image analysée. Sert à mesurer la lenteur perçue au scan sur un
    vrai téléphone, plutôt qu'à la supposer.

    C'est un affichage LOCAL : rien n'est envoyé au serveur, rien n'est
    journalisé, et sans le paramètre le script ne mesure rien du tout. Le
    drapeau voyage par un attribut de <body>, comme `data-rangement` et
    `data-scan-cible` : c'est la voie déjà établie pour configurer ce script
    depuis le serveur.

    Toute autre valeur que « 1 » laisse le mode éteint — un `?debug=0` collé
    dans une barre d'adresse ne doit pas l'allumer.

    `?lettres=1` bascule la saisie manuelle sur le clavier complet, avec la
    même rigueur (`services.clavier_lettres_demande`). Le paramètre est déclaré
    ici pour être documenté et validé ; c'est `_contexte_scanner` qui le lit,
    puisque les trois routes rendant cet écran doivent le porter à l'identique.

    `joue`, `rdv`, `ex` : le retour après « Joué ce soir » (lot soirees-3) —
    un CODE fermé et deux identifiants, jamais un texte. La phrase est
    recomposée en base, et seulement pour une session bureau ou admin.

    `ok`, `fin`, `corrigee` : le retour après une annonce posée depuis la
    zone « Annonce en salle » du poste de comptoir (série grand écran, lot 5) —
    les codes de `/live/annonce`, lus par la même fonction
    (`live.message_depuis_adresse`) : jamais le texte de l'annonce.
    """
    conn = get_connection()
    try:
        etat = _etat_rangement(conn, request)
        confirmation = (jeux_rendez_vous.confirmation(conn, joue, rdv, ex, retour="scanner")
                        if joue and admin_auth.bureau_ou_admin(request) else None)
        return _page(conn, request, etat, scan_debug=debug == "1",
                     confirmation_joue=confirmation, prep_refus=prep,
                     message_annonce=live.message_depuis_adresse(ok, fin, corrigee))
    finally:
        conn.close()


@router.get("/scanner/saisie")
def saisie_manuelle(request: Request, code: str = "", lettres: str = "",
                    _=Depends(exiger_jeton)):
    """
    Secours clavier. Comportement inchangé hors mode rangement (ouvre
    /pret/<id>). En mode rangement, AFFECTE l'emplacement actif au lieu
    d'ouvrir la fiche de prêt — même endpoint logique que le canal caméra
    (§4.b), cohérent avec /scanner/ranger.

    C'est ici qu'un humain TAPE le code, donc ici que `resoudre_code_saisi`
    tolère un zéro de tête oublié, une minuscule ou un espace — et sur les DEUX
    branches : sans cela, taper « 1 » ouvrirait bien la fiche de la boîte 001
    mais échouerait à la ranger, ce que personne ne comprendrait.

    La redirection porte toujours le code CANONIQUE, celui du catalogue : un
    « 1 » résolu mène à /pret/001, jamais à /pret/1, sinon l'URL affichée et
    l'historique du navigateur portent un identifiant qui n'existe pas.

    Elle y ajoute `?saisi=1`, qui fait afficher à l'écran de prêt le bandeau
    nommant la boîte avant toute action (services.arrivee_par_saisie). Le
    drapeau ne dit que le CHEMIN D'ARRIVÉE — jamais le code tapé, que le
    bandeau n'a aucune raison de répéter. En mode rangement, rien à poser :
    cette branche n'atteint jamais la redirection, et l'écran de rangement
    nomme déjà le jeu dans sa confirmation.
    """
    saisi = (code or "").strip()
    conn = get_connection()
    try:
        etat = _etat_rangement(conn, request)

        if not saisi:
            return _page(conn, request, etat, erreur="Veuillez saisir un code.", code_saisi="")

        id_exemplaire, proches = services.resoudre_code_saisi(conn, saisi)

        # Préparation d'une séance en cours (lot creneaux-8) : le code tapé sort la
        # boîte pour la séance, comme le scan caméra — c'est le chemin sans JavaScript.
        seance, _arretee = preparer.active(conn, request)
        if seance is not None:
            if id_exemplaire is None:
                return _page(conn, request, etat, code_saisi=saisi,
                             erreur=services.message_code_introuvable(saisi, proches))
            return _sortir(conn, request, etat, seance, id_exemplaire)

        if etat["actif"]:
            resultat = (
                services.affecter_emplacement(
                    conn, id_exemplaire, etat["contexte"], etat["valeur"]
                )
                if id_exemplaire else None
            )
            if resultat is None:
                return _page(
                        conn, request, etat,
                        erreur=services.message_code_introuvable(saisi, proches),
                        code_saisi=saisi,
                    )
            if resultat["retiree_le"]:
                return _page(conn, request, etat,
                                      erreur=services.message_boite_retiree(resultat),
                                      code_saisi="")
            return _page(
                    conn, request, etat,
                    confirmation_rangement=f"{resultat['nom']} rangé en {etat['label']}.",
                )

        # Hors mode rangement : comportement historique (ouvre la fiche de prêt).
        # QR éphémère encore vierge (lot comptoir-8a) : absent de la base,
        # mais attendu — « x1 » mène à l'écran qui nomme X01.
        if id_exemplaire is None and not proches:
            id_exemplaire = services.code_ephemere_saisi(saisi)
        if id_exemplaire is None:
            return _page(
                    conn, request, etat,
                    erreur=services.message_code_introuvable(saisi, proches),
                    code_saisi=saisi,
                )
    finally:
        conn.close()

    return RedirectResponse(f"/pret/{id_exemplaire}?saisi=1", status_code=303)


@router.get("/scanner/ranger")
def ranger(request: Request, code: str = "", lettres: str = "",
           _=Depends(exiger_jeton)):
    """
    Cible du scan caméra EN MODE RANGEMENT (scanner.js redirige ici au lieu de
    /pret/<id> tant que <body data-rangement="1"> est posé). Affecte
    l'emplacement actif à la boîte scannée puis réaffiche /scanner, caméra
    prête pour la suivante. Jamais bloquant : code inconnu -> message, pas
    d'erreur brute ; mode déjà quitté entre-temps -> écran scanner normal.

    PAS de `resoudre_code_saisi` ici, contrairement à /scanner/saisie : le code
    arrive d'un QR décodé, donc EXACT par construction. Le tolérer flou
    n'apporterait rien et masquerait un vrai problème (un QR d'un autre
    système, une étiquette d'une autre instance) derrière une correspondance
    approximative.

    `lettres` est déclaré parce que cette route RÉAFFICHE l'écran du scanner,
    formulaire de saisie compris : le drapeau doit lui survivre comme aux
    autres, sans quoi la bascule serait perdue au premier scan caméra.
    """
    id_exemplaire = (code or "").strip()
    conn = get_connection()
    try:
        etat = _etat_rangement(conn, request)
        if not etat["actif"]:
            return _page(conn, request, etat)

        if not id_exemplaire:
            return _page(conn, request, etat, erreur="Code manquant.", code_saisi="")

        resultat = services.affecter_emplacement(conn, id_exemplaire, etat["contexte"], etat["valeur"])
        if resultat is None:
            return _page(
                    conn, request, etat,
                    erreur=services.message_code_introuvable(id_exemplaire),
                    code_saisi=id_exemplaire,
                )
        if resultat["retiree_le"]:
            return _page(conn, request, etat,
                                  erreur=services.message_boite_retiree(resultat),
                                  code_saisi="")
        return _page(
                conn, request, etat,
                confirmation_rangement=f"{resultat['nom']} rangé en {etat['label']}.",
            )
    finally:
        conn.close()


@router.post("/scanner/rangement/activer")
def rangement_activer(
    request: Request,
    emplacement_texte: str = Form(""),
    emplacement_id: str = Form(""),
    _=Depends(exiger_jeton),
):
    """
    Active (ou change) l'emplacement actif du mode rangement : pose le cookie
    d'appareil et revient sur /scanner. Formulaire vide/invalide -> ignoré
    silencieusement (le <select> ne propose que des emplacements actifs ;
    n'arrive en pratique qu'en cas de manipulation directe de l'URL).
    """
    conn = get_connection()
    try:
        # Le contexte EFFECTIF : le local pendant un rendez-vous en cours.
        contexte = services.rangement_contexte_effectif(conn)
        if contexte == "local":
            valeur = emplacement_id.strip()
            if valeur:
                actifs = {str(e["id_emplacement"]) for e in services.emplacements_actifs(conn)}
                if valeur not in actifs:
                    valeur = ""
        else:
            valeur = " ".join(emplacement_texte.split())
    finally:
        conn.close()

    reponse = RedirectResponse("/scanner", status_code=303)
    if valeur and request.cookies.get(preparer.COOKIE_PREPARER):
        # Un seul mode à la fois : ranger arrête la préparation (lot creneaux-8).
        reponse.delete_cookie(preparer.COOKIE_PREPARER)
    if valeur:
        reponse.set_cookie(
            COOKIE_RANGEMENT, services.valeur_cookie_rangement(contexte, valeur),
            max_age=DUREE_COOKIE_RANGEMENT,
            httponly=True, samesite="lax", secure=(request.url.scheme == "https"),
        )
    return reponse


@router.post("/scanner/rangement/quitter")
def rangement_quitter(request: Request, retour: str = Form(""), _=Depends(exiger_jeton)):
    """
    Quitte le mode rangement : efface le cookie, retour au scan-vers-prêt
    normal.

    Le bandeau global (base.html) permet de quitter depuis
    N'IMPORTE QUELLE page : il transmet alors `retour` pour qu'on revienne là
    où l'on était plutôt que d'être téléporté au scanner. Seuls les chemins
    INTERNES sont acceptés (jamais de redirection ouverte vers un site tiers),
    avec un repli sur /scanner — comportement historique quand le champ est
    absent, ce qui reste le cas du formulaire de la page scanner elle-même.
    """
    destination = retour if _retour_interne(retour) else "/scanner"
    reponse = RedirectResponse(destination, status_code=303)
    reponse.delete_cookie(COOKIE_RANGEMENT)
    return reponse


# ===========================================================================
# PRÉPARER LA SORTIE DES BOÎTES D'UNE SÉANCE (lot creneaux-8, arbitrage 8)
# Patron du mode rangement : un cookie d'appareil (`preparer.COOKIE_PREPARER`),
# une cible de scan propre (`/scanner/sortir`), la saisie de secours qui fait la
# même chose sans JavaScript. Le pont entre les deux bases est `routes/preparer.py`.
# ===========================================================================
def _est_verrou(erreur: sqlite3.OperationalError) -> bool:
    texte = str(erreur).lower()
    return "lock" in texte or "busy" in texte


def _phrase_sortie(info: dict | None, code: str) -> str:
    return f"{info['nom']} ({info['id_exemplaire']})" if info else f"La boîte « {code} »"


def _sortir(conn, request: Request, etat: dict, seance: dict, id_exemplaire: str,
            forcer: bool = False):
    """
    Sort une boîte pour la séance en préparation et réaffiche le scanner, caméra
    prête pour la suivante. Jamais une erreur : chaque refus dit pourquoi et offre
    une sortie en un tap (« Ne rien faire », « La sortir quand même », la fiche).
    Fin automatique quand le compte est atteint : le cookie s'efface.
    """
    try:
        res = services.sortir_pour_seance(
            conn, id_exemplaire, motif=seance["motif"], refs=seance["refs"],
            depuis=seance["depuis"], boites=seance["boites"], forcer=forcer)
    except sqlite3.OperationalError as erreur:
        if not _est_verrou(erreur):
            raise
        return _page(conn, request, etat, sortie={
            "niveau": "attention", "code": id_exemplaire,
            "texte": "Le serveur était occupé : rien n'a été sorti. Scannez la boîte à nouveau."})
    issue, info = res["issue"], res["info"]
    nom = _phrase_sortie(info, id_exemplaire)
    mots = seance["mots"]
    if info is not None:
        journal.journaliser(request, "pret", mots["action_journal"], objet=info["nom"],
                            ref=info["reference_titre"], ok=issue == "sortie",
                            detail=None if issue == "sortie" else issue)
    if issue == "inconnue":
        return _page(conn, request, etat, erreur=services.message_code_introuvable(id_exemplaire),
                     code_saisi=id_exemplaire)
    if issue == "retiree":
        return _page(conn, request, etat, erreur=services.message_boite_retiree(info),
                     code_saisi="")
    compte = f"{res['sorties']} / {seance['boites']}"
    if issue == "sortie":
        if res["sorties"] >= seance["boites"]:
            return _page(conn, request, etat, cookies={preparer.COOKIE_PREPARER: (None, 0)},
                         sortie={"niveau": "ok", "fin": True,
                                 "texte": f"{nom} sorti {mots['pour']} : {compte}. "
                                          f"Les {seance['boites']} boîtes de « {seance['intitule']} » "
                                          "sont sorties : préparation terminée."})
        return _page(conn, request, etat, sortie={
            "niveau": "ok", "texte": f"{nom} sorti {mots['pour']} : {compte}."})
    if issue == "deja_sortie":
        en_cours = services.sortie_sans_pochette(res.get("motif_en_cours"))
        comment = en_cours["pour"] if en_cours else "(prêté au public)"
        return _page(conn, request, etat, sortie={
            "niveau": "attention", "code": id_exemplaire, "fiche": True,
            "texte": f"{nom} est déjà sorti {comment} : rien n'a changé."})
    if issue == "autre_titre":
        jeu = "" if seance["nom_jeu"] == seance["intitule"] else f" ({seance['nom_jeu']})"
        texte = (f"{nom} n'est pas un jeu de la séance « {seance['intitule']} »{jeu}. "
                 "Rien n'a été sorti.")
    else:  # de_trop
        texte = (f"Les {seance['boites']} boîtes de « {seance['intitule']} » sont déjà "
                 f"sorties ({compte}). {nom} n'a pas été sorti.")
    return _page(conn, request, etat, sortie={
        "niveau": "attention", "code": id_exemplaire, "forcer": True, "texte": texte})


@router.get("/scanner/sortir")
def sortir(request: Request, code: str = "", lettres: str = "", _=Depends(exiger_jeton)):
    """
    Cible du scan caméra pendant une préparation (`data-scan-cible` de scanner.html).
    Le code arrive d'un QR décodé : exact, comme pour `/scanner/ranger`. Préparation
    finie ou arrêtée entre-temps : le scanner normal, sans rien écrire.
    """
    id_exemplaire = (code or "").strip()
    conn = get_connection()
    try:
        etat = _etat_rangement(conn, request)
        seance, _arretee = preparer.active(conn, request)
        if seance is None:
            return _page(conn, request, etat)
        if not id_exemplaire:
            return _page(conn, request, etat, erreur="Code manquant.", code_saisi="")
        return _sortir(conn, request, etat, seance, id_exemplaire)
    finally:
        conn.close()


@router.post("/scanner/sortir/forcer")
def sortir_forcer(request: Request, code: str = Form(""), _=Depends(exiger_jeton)):
    """« La sortir quand même » : une boîte d'un autre jeu, ou au-delà du compte."""
    conn = get_connection()
    try:
        etat = _etat_rangement(conn, request)
        seance, _arretee = preparer.active(conn, request)
        if seance is None or not code.strip():
            return _page(conn, request, etat)
        return _sortir(conn, request, etat, seance, code.strip(), forcer=True)
    finally:
        conn.close()


def _retour(retour: str) -> str:
    return retour if retour and _retour_interne(retour) else "/scanner"


@router.post("/scanner/preparer")
def preparer_commencer(request: Request, id_creneau: str = Form(""),
                       retour: str = Form(""), _=Depends(exiger_jeton)):
    """
    « Préparer » : pose le cookie de la séance et ouvre le scanner, caméra prête. Le
    mode rangement s'arrête (un seul mode à la fois). Une séance qui ne se prépare
    pas : le scanner dit pourquoi (`?prep=<code>`, vocabulaire fermé), rien n'est posé.
    """
    conn = get_connection()
    try:
        _seance, code = preparer.lire(conn, id_creneau.strip())
    finally:
        conn.close()
    if code:
        return RedirectResponse(f"/scanner?prep={code}", status_code=303)
    reponse = RedirectResponse("/scanner", status_code=303)
    preparer.cookie(reponse, request, preparer.COOKIE_PREPARER, str(int(id_creneau)),
                    preparer.DUREE_COOKIE_PREPARER)
    if request.cookies.get(COOKIE_RANGEMENT):
        reponse.delete_cookie(COOKIE_RANGEMENT)
    return reponse


@router.post("/scanner/preparer/arreter")
def preparer_arreter(request: Request, retour: str = Form(""), _=Depends(exiger_jeton)):
    """« Arrêter » : efface le cookie ; les boîtes déjà sorties le restent."""
    reponse = RedirectResponse(_retour(retour), status_code=303)
    reponse.delete_cookie(preparer.COOKIE_PREPARER)
    return reponse


@router.post("/scanner/preparer/pas-besoin")
def preparer_pas_besoin(request: Request, id_creneau: str = Form(""),
                        retour: str = Form(""), _=Depends(exiger_jeton)):
    """« Pas besoin » : masque la proposition de cette séance sur CET appareil."""
    ids = preparer.ids_pas_besoin(request)
    reponse = RedirectResponse(_retour(retour), status_code=303)
    if id_creneau.strip().isdigit():
        ident = int(id_creneau.strip())
        ids = [i for i in ids if i != ident] + [ident]
        preparer.cookie(reponse, request, preparer.COOKIE_PAS_BESOIN,
                        preparer.valeur_pas_besoin(ids), preparer.DUREE_COOKIE_PAS_BESOIN)
    return reponse


@router.post("/scanner/preparer/remontrer")
def preparer_remontrer(request: Request, retour: str = Form(""), _=Depends(exiger_jeton)):
    """« Les montrer à nouveau » : défait tous les « Pas besoin » de cet appareil."""
    reponse = RedirectResponse(_retour(retour), status_code=303)
    reponse.delete_cookie(preparer.COOKIE_PAS_BESOIN)
    return reponse
