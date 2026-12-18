# tv-sportkalender

Kalender für die Game-Day-App am Chromecast, mit den TV-Sendern im Titel, z. B.
`FC Bayern München – Werder Bremen [Sat.1, Sky Sport Bundesliga, WOW]` oder `… [nur Pay-TV: Sky Sport Bundesliga, WOW]`.

| Kalender | Link | Termine | Sender |
|---|---|---|---|
| Bundesliga | `https://jamessmt923.github.io/tv-sportkalender/bundesliga.ics` | OpenLigaDB | TV-Plan bundesliga.com (automatisch) + `sender/bundesliga.csv` |
| Formel 1 | `https://jamessmt923.github.io/tv-sportkalender/formel1.ics` | f1calendar.com | `sender/formel1.csv` (von Hand) |
| MotoGP | `https://jamessmt923.github.io/tv-sportkalender/motogp.ics` | motorsport-total.com | `sender/motogp.csv` (von Hand) |

Läuft automatisch zweimal täglich (05:17 und 17:17 Uhr MEZ) und nach jeder Änderung im Repo.
Fällt eine Quelle aus, bleibt der letzte veröffentlichte Stand erhalten; Warnungen stehen auf der Startseite.
