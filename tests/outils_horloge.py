"""
Horloge figée pour les tests qui dépendent de l'heure du passage.

Une séance placée à « maintenant + 30 min » ou « aujourd'hui » change de jour
de programme selon l'heure où la suite tourne (règle de la nuit,
`grille.jour_de_programme` : avant 6 h, c'est encore la veille). Lancés le
soir, ces tests échouaient sans qu'aucun code n'ait bougé.

`figer_horloge` reprend le mécanisme déjà employé par la suite
(`test_revue_2026_12.py`) : une sous-classe de `datetime` dont seul `now()`
est figé, posée par `monkeypatch`

- sur le module `datetime` lui-même, pour le code qui importe `datetime` au
  moment de l'appel (la route « Ouvrir les tournois du jour ») ;
- sur chaque module donné, pour le code qui l'a importé une fois pour toutes
  (`from datetime import datetime` en tête de module).

`HEURES_PIEGES` : midi, puis juste avant et juste après minuit — les deux côtés
de la frontière où ces tests tombaient.
"""

import datetime as module_datetime
from datetime import datetime

HEURES_PIEGES = [(12, 0), (23, 45), (0, 10)]
IDS_HEURES = ["12h00", "23h45", "00h10"]


def figer_horloge(monkeypatch, instant: datetime, *modules) -> None:
    """`datetime.now()` rend `instant` (converti dans le fuseau demandé)."""
    if instant.tzinfo is None:
        raise ValueError("instant doit porter un fuseau")

    class Fige(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz) if tz else instant.astimezone().replace(tzinfo=None)

    monkeypatch.setattr(module_datetime, "datetime", Fige)
    for module in modules:
        monkeypatch.setattr(module, "datetime", Fige)
