"""
Route de la GRILLE PAR LIEU (lot creneaux-5) : `/grille`, publique, sans JavaScript,
imprimable. Adresse courte (arbitrage 15), deux clés de visibilité
(`garde_un_des_modules`, posée dans main.py). Ce qui s'y montre, à qui :
`vues.seances` et `modules.modules_montres`.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Request

from app import auth
from app.modules import modules_montres
from app.services import FUSEAU_LOCAL, FUSEAU_UTC
from app.templating import templates
from app.tournoi import programme, vues
from app.tournoi.db import get_connection
from app.tournoi.grille import jour_de_programme
from app.tournoi.routes_programme import _jours_evenement, lien_rendez_vous, message_rien_a_venir

router = APIRouter(tags=["grille"])


@router.get("/grille")
def grille_par_lieu(request: Request):
    """
    Le week-end par lieu. Sans date d'événement, un message. C'est la cible de
    l'entrée « Programme » du menu (lot agenda-3b) : quand plus rien n'est à
    venir, elle porte le même message que `/programme` (fragment partagé).
    """
    benevole = auth.peut_ecrire(request)
    montres = modules_montres(request, "programme", "tournois")
    jours = _jours_evenement()
    donnees = None
    rien_a_venir = None
    if jours:
        conn = get_connection()
        try:
            liste = vues.seances(conn, modules=montres, benevole=benevole)
            lieux = programme.lister_liste(conn, "lieux", actifs_seulement=False)
            rien_a_venir = message_rien_a_venir(
                conn, jours, datetime.now(FUSEAU_UTC),
                programme="programme" in montres, tournois="tournois" in montres)
        finally:
            conn.close()
        donnees = vues.grille_par_lieu(
            liste, lieux, jours[0], benevole=benevole,
            aujourd_hui=jour_de_programme(datetime.now(FUSEAU_LOCAL)))
    return templates.TemplateResponse(
        request, "grille.html",
        {"donnees": donnees, "benevole": benevole, "montres": montres,
         "rien_a_venir": rien_a_venir,
         "lien_rendez_vous": lien_rendez_vous(request) if rien_a_venir else False})
