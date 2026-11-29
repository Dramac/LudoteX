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

Ces surfaces sont protégées par le jeton bénévole, comme /pret.
"""

import re

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from app import admin_auth, jeux_rendez_vous, services
from app.auth import exiger_jeton
from app.db import get_connection
from app.templating import templates

router = APIRouter(tags=["scanner"])

# Cookie d'appareil portant l'emplacement actif du mode rangement (§4.a).
# Le nom et la résolution du cookie vivent désormais dans `services` : le
# bandeau global de base.html doit les connaître aussi (fiche B1), et ils ne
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
    ctx.update(extra)
    return ctx


@router.get("/scanner")
def scanner(request: Request, debug: str = "", lettres: str = "", joue: str = "",
            rdv: str = "", ex: str = "", _=Depends(exiger_jeton)):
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
    recomposée en base, et seulement pour une session admin.
    """
    conn = get_connection()
    try:
        etat = _etat_rangement(conn, request)
        confirmation = (jeux_rendez_vous.confirmation(conn, joue, rdv, ex, retour="scanner")
                        if joue and admin_auth.admin_connecte(request) else None)
        ctx = _contexte_scanner(conn, request, etat, scan_debug=debug == "1",
                                confirmation_joue=confirmation)
    finally:
        conn.close()
    return templates.TemplateResponse(request, "scanner.html", ctx)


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
            return templates.TemplateResponse(
                request, "scanner.html",
                _contexte_scanner(conn, request, etat, erreur="Veuillez saisir un code.", code_saisi=""),
            )

        id_exemplaire, proches = services.resoudre_code_saisi(conn, saisi)

        if etat["actif"]:
            resultat = (
                services.affecter_emplacement(
                    conn, id_exemplaire, etat["contexte"], etat["valeur"]
                )
                if id_exemplaire else None
            )
            if resultat is None:
                return templates.TemplateResponse(
                    request, "scanner.html",
                    _contexte_scanner(
                        conn, request, etat,
                        erreur=services.message_code_introuvable(saisi, proches),
                        code_saisi=saisi,
                    ),
                )
            if resultat["retiree_le"]:
                return templates.TemplateResponse(
                    request, "scanner.html",
                    _contexte_scanner(conn, request, etat,
                                      erreur=services.message_boite_retiree(resultat),
                                      code_saisi=""),
                )
            return templates.TemplateResponse(
                request, "scanner.html",
                _contexte_scanner(
                    conn, request, etat,
                    confirmation_rangement=f"{resultat['nom']} rangé en {etat['label']}.",
                ),
            )

        # Hors mode rangement : comportement historique (ouvre la fiche de prêt).
        # QR éphémère encore vierge (lot comptoir-8a) : absent de la base,
        # mais attendu — « x1 » mène à l'écran qui nomme X01.
        if id_exemplaire is None and not proches:
            id_exemplaire = services.code_ephemere_saisi(saisi)
        if id_exemplaire is None:
            return templates.TemplateResponse(
                request, "scanner.html",
                _contexte_scanner(
                    conn, request, etat,
                    erreur=services.message_code_introuvable(saisi, proches),
                    code_saisi=saisi,
                ),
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
            return templates.TemplateResponse(request, "scanner.html", _contexte_scanner(conn, request, etat))

        if not id_exemplaire:
            return templates.TemplateResponse(
                request, "scanner.html",
                _contexte_scanner(conn, request, etat, erreur="Code manquant.", code_saisi=""),
            )

        resultat = services.affecter_emplacement(conn, id_exemplaire, etat["contexte"], etat["valeur"])
        if resultat is None:
            return templates.TemplateResponse(
                request, "scanner.html",
                _contexte_scanner(
                    conn, request, etat,
                    erreur=services.message_code_introuvable(id_exemplaire),
                    code_saisi=id_exemplaire,
                ),
            )
        if resultat["retiree_le"]:
            return templates.TemplateResponse(
                request, "scanner.html",
                _contexte_scanner(conn, request, etat,
                                  erreur=services.message_boite_retiree(resultat),
                                  code_saisi=""),
            )
        return templates.TemplateResponse(
            request, "scanner.html",
            _contexte_scanner(
                conn, request, etat,
                confirmation_rangement=f"{resultat['nom']} rangé en {etat['label']}.",
            ),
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

    Le bandeau global (base.html, fiche B1) permet de quitter depuis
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
