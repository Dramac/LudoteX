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
from app.services import FUSEAU_LOCAL
from app.templating import templates
from app.tournoi import programme, vues
from app.tournoi.db import get_connection
from app.tournoi.grille import jour_de_programme
from app.tournoi.routes_programme import _jours_evenement

router = APIRouter(tags=["grille"])


@router.get("/grille")
def grille_par_lieu(request: Request):
    """Le week-end par lieu. Sans date d'événement, un message."""
    benevole = auth.peut_ecrire(request)
    montres = modules_montres(request, "programme", "tournois")
    jours = _jours_evenement()
    donnees = None
    if jours:
        conn = get_connection()
        try:
            liste = vues.seances(conn, modules=montres, benevole=benevole)
            lieux = programme.lister_liste(conn, "lieux", actifs_seulement=False)
        finally:
            conn.close()
        donnees = vues.grille_par_lieu(
            liste, lieux, jours[0], benevole=benevole,
            aujourd_hui=jour_de_programme(datetime.now(FUSEAU_LOCAL)))
    return templates.TemplateResponse(
        request, "grille.html", {"donnees": donnees, "benevole": benevole, "montres": montres})
