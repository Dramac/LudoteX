"""
Fixtures PARTAGÉES par toute la suite de tests.

`_aucun_reseau` (autouse) : aucun test ne parle au réseau, et le jeton
BoardGameGeek d'un `.env` local n'atteint aucun test (voir la fixture).

`_cadence_bgg_simulee` (autouse) : la cadence des appels BoardGameGeek (API
et images) tourne sur une horloge simulée — aucun test n'attend les 3 s entre
deux appels.

`fausses_images` (sur demande) : un faux serveur d'images BoardGameGeek à la
place de `bgg_api._ouvrir_image` (série « images ») ; sans lui, une copie
d'image tentée par un test tombe sur `_aucun_reseau`.

`_reinitialiser_limite_debit` (autouse) : `app.auth._tentatives` est un
dictionnaire GLOBAL au process (fenêtre glissante de limitation de débit par
IP, voir app/auth.py::trop_de_tentatives) — volontairement en mémoire, pensé
pour la durée de vie réelle du serveur, pas pour des tests qui s'exécutent en
quelques secondes. Sans remise à zéro, les très nombreux appels à
`/admin/login` et `/acces` cumulés sur TOUTE la suite (des dizaines de
fichiers, TestClient utilisant toujours la même IP factice) finissent par
dépasser la limite par défaut (60/60s) et font échouer des tests plus tard
dans la suite, dans un ORDRE qui n'a rien à voir avec leur propre logique
(constaté : ajouter des tests dans un fichier fait échouer des assertions
dans un autre, sans lien fonctionnel). Chaque test doit démarrer avec un
compteur de tentatives vierge, comme s'il tournait seul.

`_journal_isole` (autouse) : le logger `ludotex.journal` (app/journal.py) est
configuré une fois au démarrage de l'application (app/main.py), donc dès le
premier import du module pendant la collecte des tests — sans cette fixture,
toute la suite écrirait dans le vrai `data/journal.log` du dépôt. Chaque test
repart avec un fichier neuf dans un `tmp_path` dédié, JOURNAL_PATH aligné en
environnement (au cas où du code lirait la variable directement) et le logger
reconfiguré vers ce chemin.

`_donnees_du_depot_intouchables` (autouse) : aucun test n'ouvre une base du
dossier `data/` du dépôt ; `FORMATION_SOURCE_DB` vise un fichier absent et un
crochet d'audit fait échouer le test fautif (voir la fixture).

`vieillir_prets` (sur demande) : dans un test, un prêt et son retour sont
séparés de quelques microsecondes — ce qu'un bénévole ne peut pas faire. Un tel
retour est désormais requalifié en ERREUR DE PRÊT (moins d'une minute, voir
services.SEUIL_ERREUR_PRET_S) et sort donc des statistiques. Les tests qui
portent sur un prêt ORDINAIRE doivent donc reculer la date de sortie pour
décrire une situation réelle. On ne neutralise volontairement pas le seuil
(par exemple en le mettant à zéro pour toute la suite) : cela masquerait une
régression sur le comportement lui-même.
"""

import io
import ipaddress
import os
import socket
import sqlite3
import sys
import urllib.error
import urllib.request
import tempfile
from datetime import datetime, timedelta

import pytest

# Chemins de l'instance pendant la COLLECTE, posés avant tout import de `app`.
# Constat du 2026-12-09 : `test_envois_bornes.py` importe `app.main` au niveau
# du module (pour paramétrer ses tests), donc avant toute fixture. Cet import
# lance `init_db` : sans ce bloc, il migrait les vraies bases de `data/`, et le
# journal s'ouvrait sur `data/journal.log`. `setdefault` laisse gagner une
# suite redirigée par l'appelant ; le `.env` de la racine, chargé ensuite par
# `app.environnement`, n'écrase jamais une variable déjà posée. Pendant les
# tests, `_donnees_du_depot_intouchables` et `_journal_isole` prennent le relais
# avec un dossier par test.
_DOSSIER_COLLECTE = tempfile.mkdtemp(prefix="ludotex-tests-")
for _variable, _fichier in (("DATABASE_PATH", "pret.db"),
                            ("TOURNOI_DATABASE_PATH", "tournoi.db"),
                            ("PLANNING_DATABASE_PATH", "planning.db"),
                            ("JOURNAL_PATH", "journal.log")):
    os.environ.setdefault(_variable, os.path.join(_DOSSIER_COLLECTE, _fichier))

from app import auth  # noqa: E402  (après les chemins ci-dessus, à dessein)


class ConnexionReseauInterdite(RuntimeError):
    """Un test a tenté une vraie connexion réseau (voir `_aucun_reseau`)."""


@pytest.fixture(autouse=True)
def _aucun_reseau(monkeypatch):
    """
    AUCUN TEST NE TOUCHE LE RÉSEAU (lot fiche-2, client BoardGameGeek).

    - `BGG_TOKEN` est retiré de l'environnement : le `.env` local d'un
      développeur le porte, et chaque test qui ouvrirait une fiche reliée
      appellerait BGG pour de vrai (constaté en écrivant le lot). Un test qui
      veut un jeton le pose lui-même, factice.
    - Toute connexion IP vers une autre machine LÈVE
      `ConnexionReseauInterdite`, qui n'est pas une `OSError` : le client BGG
      ne la rattrape pas en « panne », le test échoue bruyamment. La boucle
      locale reste permise (les tests du lanceur interrogent un serveur
      qu'ils démarrent sur 127.0.0.1), comme les sockets non IP.
    """
    monkeypatch.delenv("BGG_TOKEN", raising=False)
    connecter = socket.socket.connect
    connecter_ex = socket.socket.connect_ex

    def _locale(adresse) -> bool:
        hote = adresse[0] if isinstance(adresse, tuple) and adresse else ""
        if hote == "localhost":
            return True
        try:
            return ipaddress.ip_address(hote).is_loopback
        except ValueError:
            return False

    def _filtre(origine):
        def connexion(self, adresse, *args, **kwargs):
            if (self.family in (socket.AF_INET, socket.AF_INET6)
                    and not _locale(adresse)):
                raise ConnexionReseauInterdite(f"connexion vers {adresse!r} refusée en test")
            return origine(self, adresse, *args, **kwargs)
        return connexion

    monkeypatch.setattr(socket.socket, "connect", _filtre(connecter))
    monkeypatch.setattr(socket.socket, "connect_ex", _filtre(connecter_ex))


class HorlogeSimulee:
    """Une horloge qu'on avance à la main ; `dormir` l'avance sans attendre."""

    def __init__(self, depart: float = 1000.0):
        self.t = depart
        self.sommes: list[float] = []

    def __call__(self) -> float:
        return self.t

    def dormir(self, secondes: float) -> None:
        self.sommes.append(secondes)
        self.t += secondes


@pytest.fixture(autouse=True)
def _cadence_bgg_simulee(monkeypatch):
    """
    La cadence des appels BGG (`app.bgg_api.CADENCE`, lot fiche-3) sur une
    horloge SIMULÉE : elle espace les appels de 3 s, et aucun test ne doit
    attendre pour de vrai. Neuve à chaque test, comme si le processus venait
    de démarrer. Rendue au test qui veut lire ou avancer l'heure.
    """
    from app import bgg_api

    horloge = HorlogeSimulee()
    cadence = bgg_api.Cadence(bgg_api.INTERVALLE_APPELS_S, horloge, horloge.dormir)
    monkeypatch.setattr(bgg_api, "CADENCE", cadence)
    # La cadence des images (série « images ») sur la MÊME horloge : un lot
    # qui enchaîne fiches et images se mesure d'un seul temps.
    monkeypatch.setattr(bgg_api, "CADENCE_IMAGES", bgg_api.Cadence(
        bgg_api.INTERVALLE_IMAGES_S, horloge, horloge.dormir))
    return horloge


class FausseReponseImage:
    def __init__(self, corps: bytes, status: int = 200, annonce: str | None = None):
        self._corps = io.BytesIO(corps)
        self.status = status
        self.headers = {} if annonce is None else {"Content-Length": annonce}
        self.lectures = 0

    def read(self, n=-1):
        self.lectures += 1
        return self._corps.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FauxServeurImages:
    """
    Double de `bgg_api._ouvrir_image`. Réponse par adresse (`reponses`), sinon
    `defaut` : des octets (200), un entier (statut en HTTPError), une
    exception, ou une `FausseReponseImage`. Chaque appel avance l'horloge
    simulée de `duree`.
    """

    def __init__(self, horloge, reponses, defaut, duree):
        self.horloge = horloge
        self.reponses = dict(reponses)
        self.defaut = defaut
        self.duree = duree
        self.requetes: list[urllib.request.Request] = []
        self.instants: list[float] = []
        self.delais: list[float] = []

    def __call__(self, requete, delai):
        self.requetes.append(requete)
        self.instants.append(self.horloge())
        self.delais.append(delai)
        self.horloge.t += self.duree
        reponse = self.reponses.get(requete.full_url, self.defaut)
        if isinstance(reponse, BaseException):
            raise reponse
        if isinstance(reponse, int):
            raise urllib.error.HTTPError(requete.full_url, reponse, "refus", {},
                                         io.BytesIO(b""))
        if hasattr(reponse, "read"):          # une FausseReponseImage toute faite
            return reponse
        return FausseReponseImage(reponse)

    def adresses(self):
        return [r.full_url for r in self.requetes]


def _jpeg_minimal() -> bytes:
    from PIL import Image
    sortie = io.BytesIO()
    Image.new("RGB", (150, 150), (200, 40, 40)).save(sortie, format="JPEG")
    return sortie.getvalue()


@pytest.fixture
def fausses_images(monkeypatch, _cadence_bgg_simulee):
    """
    Faux serveur d'images BGG (série « images ») : remplace
    `bgg_api._ouvrir_image`. `fausses_images(reponses={adresse: …},
    defaut=<un JPEG 150 × 150>, duree=0.2)`.
    """
    def installer(reponses=None, defaut=None, duree=0.2):
        if defaut is None:
            defaut = _jpeg_minimal()
        from app import bgg_api
        faux = FauxServeurImages(_cadence_bgg_simulee, reponses or {}, defaut, duree)
        monkeypatch.setattr(bgg_api, "_ouvrir_image", faux)
        return faux
    return installer


@pytest.fixture(autouse=True)
def _reinitialiser_limite_debit(monkeypatch):
    monkeypatch.setattr(auth, "_tentatives", {})


@pytest.fixture(autouse=True)
def _journal_isole(tmp_path, monkeypatch):
    from app import journal

    chemin = tmp_path / "journal-test.log"
    monkeypatch.setenv("JOURNAL_PATH", str(chemin))
    journal.configurer(chemin, console=False)
    yield chemin


# ---------------------------------------------------------------------------
# Les bases du dossier `data/` du dépôt sont intouchables
# ---------------------------------------------------------------------------
# Constat du 2026-12-05 : pendant une suite redirigée (les quatre chemins de
# base vers un dossier temporaire), la date de `data/pret-jeux.db-shm` changeait.
# En cause, `test_gagnant.py::test_formation_gagnants_fictifs` : le peuplement de
# formation tire des noms de jeux du VRAI catalogue (`FORMATION_SOURCE_DB`, à
# défaut `data/pret-jeux.db`, chemin relatif au dossier courant, voir
# app/formation.py::_chemin_catalogue_source). Lecture seule, mais une base en
# WAL écrit son `-shm` même pour lire — et le test dépendait du contenu du
# catalogue local. Chaque fichier de tests posait la variable de son côté ;
# celui-là l'avait oubliée. Le défaut est désormais posé ici pour tous.
DONNEES_DU_DEPOT = os.path.realpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "data"))
_acces_donnees_du_depot: list[str] = []


def _surveiller_sqlite(evenement: str, arguments: tuple) -> None:
    """Crochet d'audit : note toute ouverture SQLite d'un fichier sous `data/`."""
    if evenement != "sqlite3.connect" or not arguments:
        return
    chemin = arguments[0]
    if isinstance(chemin, bytes):
        chemin = chemin.decode(errors="replace")
    chemin = str(chemin)
    if chemin.startswith("file:"):
        chemin = chemin[len("file:"):].split("?", 1)[0]
    if not chemin or chemin == ":memory:":
        return
    reel = os.path.realpath(chemin)
    if reel == DONNEES_DU_DEPOT or reel.startswith(DONNEES_DU_DEPOT + os.sep):
        _acces_donnees_du_depot.append(chemin)


# Un crochet d'audit ne se retire pas : posé une fois pour tout le processus,
# il ne fait que noter (lever ici serait avalé par les `except` de l'appelant).
sys.addaudithook(_surveiller_sqlite)


@pytest.fixture(autouse=True)
def _donnees_du_depot_intouchables(tmp_path, monkeypatch):
    """
    Aucun test n'ouvre une base du dossier `data/` du dépôt (voir ci-dessus).

    - `FORMATION_SOURCE_DB` vise un fichier absent : le peuplement de formation
      retombe sur ses noms de secours. Un test qui veut une source la pose
      lui-même (son `setenv` passe après celui-ci).
    - Les trois chemins de base visent par défaut des fichiers du dossier
      temporaire du test. Constat du 2026-12-09 : une douzaine de tests
      d'export et d'import ne préparent aucune base, mais l'export lit le nom
      de l'association (`services.nom_association`). Sous une suite redirigée
      par l'environnement, ils lisaient la base redirigée ; sous un simple
      `pytest -q`, le vrai `data/pret-jeux.db`, et le crochet ci-dessous les
      arrêtait. Un test qui prépare sa base la pose lui-même, après ceci.
    - Le crochet d'audit fait échouer le test qui ouvrirait malgré tout une
      base sous `data/`, dans ce processus (un sous-processus lancé par un test
      lui échappe : à lui de recevoir des chemins redirigés).
    """
    monkeypatch.setenv("FORMATION_SOURCE_DB", str(tmp_path / "catalogue-source-absent.db"))
    for variable, fichier in (("DATABASE_PATH", "defaut-pret.db"),
                              ("TOURNOI_DATABASE_PATH", "defaut-tournoi.db"),
                              ("PLANNING_DATABASE_PATH", "defaut-planning.db")):
        monkeypatch.setenv(variable, str(tmp_path / fichier))
    _acces_donnees_du_depot.clear()
    yield
    if _acces_donnees_du_depot:
        ouverts = sorted(set(_acces_donnees_du_depot))
        _acces_donnees_du_depot.clear()
        pytest.fail(f"Base du dossier data/ du dépôt ouverte par ce test : {ouverts}")


@pytest.fixture
def vieillir_prets():
    """
    Recule la `date_sortie` des prêts EN COURS, pour qu'un retour enregistré
    dans la foulée reste un prêt ordinaire et non une erreur de prêt.

    Le décalage se calcule en Python et non en SQL : `datetime()` de SQLite
    rend une chaîne sans « T » ni décalage horaire (« 2026-08-10 11:00:00 »),
    que `datetime.fromisoformat` relit en horodatage NAÏF — le comparer à un
    horodatage aware lèverait plus loin, dans le calcul des durées.

    Returns:
        Une fonction `(conn, secondes=3600) -> None` à appeler entre le prêt
        et le retour.
    """
    def _vieillir(conn: sqlite3.Connection, secondes: int = 3600) -> None:
        lignes = conn.execute(
            "SELECT id_pret, date_sortie FROM prets WHERE date_retour IS NULL"
        ).fetchall()
        for id_pret, date_sortie in [(l[0], l[1]) for l in lignes]:
            recule = (datetime.fromisoformat(date_sortie)
                      - timedelta(seconds=secondes)).isoformat(timespec="seconds")
            conn.execute(
                "UPDATE prets SET date_sortie = ? WHERE id_pret = ?", (recule, id_pret)
            )
        conn.commit()

    return _vieillir


# Les deux envois de fichier de « Catalogue et sauvegardes » (import du
# catalogue, restauration) exigent leur case de confirmation depuis le lot
# admin-8 : sans elle, la route refuse avant de lire le fichier. Les tests qui
# éprouvent autre chose (bornes, journal, contenu) la portent tous, par cette
# constante, pour garder leur sens.
CONFIRMER_ENVOI = {"confirmation": "oui"}


# « Ouvrir tous les tournois du jour » passe par une page de confirmation qui
# liste les tournois concernés (série admin, lot 13, à la place du confirm()) :
# l'envoi direct n'ouvre plus rien. Les tests qui éprouvent autre chose (la
# nuit, les annulés, le journal) font le geste en deux temps par cette aide,
# comme un bénévole. None si la page ne propose rien à ouvrir.
def ouvrir_tournois_du_jour(client):
    import re as _re
    page = client.get("/tournoi/ouvrir-aujourdhui").text
    ids = _re.findall(r'name="ids" value="(\d+)"', page)
    if not ids:
        return None
    return client.post("/tournoi/ouvrir-aujourdhui", data={"ids": ids})
