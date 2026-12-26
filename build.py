#!/usr/bin/env python3
"""Baut Sportkalender (.ics) mit Sendern im Titel fuer Game Day.

Quellen:
  Bundesliga  Spielplan: OpenLigaDB (api.openligadb.de)
              Sender:    offizieller TV-Plan bundesliga.com (immer ca. 1 Woche im Voraus)
              + eigene Eintraege in sender/bundesliga.csv (haben Vorrang)
  Formel 1    Termine:   f1calendar.com-Feed,  Sender: sender/formel1.csv
  MotoGP      Termine:   motorsport-total.com, Sender: sender/motogp.csv
  Biathlon    Termine:   IBU-Datendienst biathlonresults.com (Weltcup + WM), Sender: sender/biathlon.csv
Nur Python-Standardbibliothek. Ausgabe in den Ordner public/.
"""
import csv, datetime as dt, difflib, html.parser, json, os, re, sys, unicodedata, urllib.request
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")
UTC = dt.timezone.utc
OUT = "public"
UA = {"User-Agent": "tv-sportkalender/1.0 (+GitHub Actions)"}
SAISON = int(os.environ.get("SAISON", "0")) or (dt.date.today().year if dt.date.today().month >= 7 else dt.date.today().year - 1)

F1_URL = "https://files-f1.motorsportcalendars.com/f1-calendar_p1_p2_p3_qualifying_sprint_gp.ics"
MOTOGP_URL = "https://www.motorsport-total.com/motorsport-termine/termine_motogp.ics"
IBU_API = "https://biathlonresults.com/modules/sportapi/api/"
TVPLAN_URL = "https://www.bundesliga.com/de/bundesliga/info/tv-plan"

PAY_ANFANG = ("sky", "wow", "dazn", "prime", "amazon", "magentasport", "magenta sport", "paramount")

def ist_pay(sender):
    return sender.strip().lower().startswith(PAY_ANFANG)

warnungen = []

def warn(msg):
    warnungen.append(msg)
    print("WARNUNG:", msg, file=sys.stderr)

def holen(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")

# ---------- Hilfen ----------
def norm(name):
    s = unicodedata.normalize("NFKD", name.lower()).encode("ascii", "ignore").decode()
    s = re.sub(r"\b(1\.|fc|sv|vfl|vfb|tsg|sc|bv|bsc|fsv|rb|sport-club|borussia|eintracht|e\.v\.|1899|04|05|09|1846|1848)\b", " ", s)
    return re.sub(r"[^a-z]+", " ", s).strip()

def sender_text(liste):
    liste = [x.strip() for x in liste if x.strip()]
    if not liste:
        return ""
    if all(ist_pay(x) for x in liste):
        return " [nur Pay-TV: " + ", ".join(liste) + "]"
    return " [" + ", ".join(liste) + "]"

def ics_esc(s):
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")

def ics_schreiben(datei, kalname, events):
    z = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//tv-sportkalender//DE", "CALSCALE:GREGORIAN",
         "METHOD:PUBLISH", "X-WR-CALNAME:" + ics_esc(kalname), "X-WR-TIMEZONE:Europe/Berlin"]
    jetzt = dt.datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    for e in sorted(events, key=lambda e: e["start"]):
        z += ["BEGIN:VEVENT", "UID:" + e["uid"], "DTSTAMP:" + jetzt,
              "DTSTART:" + e["start"].astimezone(UTC).strftime("%Y%m%dT%H%M%SZ"),
              "DTEND:" + e["ende"].astimezone(UTC).strftime("%Y%m%dT%H%M%SZ"),
              "SUMMARY:" + ics_esc(e["titel"])]
        if e.get("beschreibung"):
            z.append("DESCRIPTION:" + ics_esc(e["beschreibung"]))
        z.append("END:VEVENT")
    z.append("END:VCALENDAR")
    gefaltet = []
    for zeile in z:  # RFC 5545: Zeilen max. 75 Bytes
        b = zeile.encode()
        while len(b) > 75:
            cut = 75
            while (b[cut] & 0xC0) == 0x80:
                cut -= 1
            gefaltet.append(b[:cut].decode()); b = b" " + b[cut:]
        gefaltet.append(b.decode())
    with open(os.path.join(OUT, datei), "w", encoding="utf-8", newline="") as f:
        f.write("\r\n".join(gefaltet) + "\r\n")
    print(f"{datei}: {len(events)} Termine")

def ics_lesen(text):
    text = re.sub(r"\r?\n[ \t]", "", text)
    events, cur = [], None
    for zeile in text.splitlines():
        if zeile == "BEGIN:VEVENT":
            cur = {}
        elif zeile == "END:VEVENT" and cur is not None:
            events.append(cur); cur = None
        elif cur is not None and ":" in zeile:
            k, v = zeile.split(":", 1)
            name, *params = k.split(";")
            cur[name] = (v, params)
    return events

def ics_zeit(wert):
    v, params = wert
    tz = next((p.split("=", 1)[1] for p in params if p.startswith("TZID=")), None)
    if re.fullmatch(r"\d{8}", v):
        return dt.datetime.strptime(v, "%Y%m%d").replace(tzinfo=BERLIN)
    d = dt.datetime.strptime(v.rstrip("Z")[:15], "%Y%m%dT%H%M%S")
    if v.endswith("Z"):
        return d.replace(tzinfo=UTC)
    try:
        return d.replace(tzinfo=ZoneInfo(tz)) if tz else d.replace(tzinfo=BERLIN)
    except Exception:
        return d.replace(tzinfo=BERLIN)

def unesc(s):
    return s.replace("\\n", " ").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")

def csv_lesen(pfad):
    """Zeilen: Datum;Sender[;Hinweis]  (Datum JJJJ-MM-TT, alle = Sender fuer jedes Wochenende, * = Text ohne Sender). # = Kommentar."""
    regeln, standard = {}, ""
    if not os.path.exists(pfad):
        return regeln, standard
    with open(pfad, encoding="utf-8") as f:
        for row in csv.reader((l for l in f if l.strip() and not l.lstrip().startswith("#")), delimiter=";"):
            if len(row) < 2:
                continue
            key = row[0].strip()
            rest = [r.strip() for r in row[1:]]
            if key == "*":
                standard = rest[0]
            else:
                regeln.setdefault(key, []).append(rest)
    return regeln, standard

# ---------- Bundesliga ----------
class Text(html.parser.HTMLParser):
    BLOCK = {"p", "div", "li", "br", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "td", "section", "article", "span"}
    def __init__(self):
        super().__init__(); self.teile = []; self.skip = 0
    def handle_starttag(self, tag, a):
        if tag in ("script", "style"): self.skip += 1
        if tag in self.BLOCK: self.teile.append("\n")
    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip: self.skip -= 1
        if tag in self.BLOCK: self.teile.append("\n")
    def handle_data(self, d):
        if not self.skip: self.teile.append(d)

MONATE = {m: i + 1 for i, m in enumerate(["januar", "februar", "märz", "april", "mai", "juni", "juli",
                                          "august", "september", "oktober", "november", "dezember"])}
RE_DATUM = re.compile(r"(?:Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag|Sonntag),\s*(\d{1,2})\.\s*([A-Za-zäÄ]+)\s+(\d{4})")
RE_SPIEL = re.compile(r"(\d{1,2}:\d{2})\s*(?:Uhr)?\s*,\s*([^,\n]{2,40}?)\s*,\s*(\d+)\.\s*Spieltag\s*:\s*(.+?)\s*[-–]\s+(.+?)\s*\(([^)]*)\)", re.S)

def tvplan_lesen():
    p = Text(); p.feed(holen(TVPLAN_URL))
    text = re.sub(r"[ \t\xa0]+", " ", "".join(p.teile))
    text = re.sub(r"\s*\n\s*", "\n", text)
    datum_pos = [(m.start(), dt.date(int(m.group(3)), MONATE.get(m.group(2).lower(), 0) or 1, int(m.group(1))))
                 for m in RE_DATUM.finditer(text) if m.group(2).lower() in MONATE]
    ergebnis = []
    for m in RE_SPIEL.finditer(text):
        wettbewerb = " ".join(m.group(2).split())
        if wettbewerb != "Bundesliga":
            continue
        tag = None
        for pos, d in datum_pos:
            if pos < m.start(): tag = d
        if not tag:
            continue
        hh, mm = map(int, m.group(1).split(":"))
        ergebnis.append({"start": dt.datetime(tag.year, tag.month, tag.day, hh, mm, tzinfo=BERLIN),
                         "heim": " ".join(m.group(4).split()), "gast": " ".join(m.group(5).split()),
                         "sender": [s.strip() for s in m.group(6).split(",") if s.strip()]})
    return ergebnis

def pages_url():
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" not in repo:
        return None
    owner, name = repo.split("/", 1)
    return f"https://{owner.lower()}.github.io/{name}/"

def alte_datei(datei):
    """Letzten veroeffentlichten Stand behalten, wenn eine Quelle heute ausfaellt."""
    url = pages_url()
    if not url:
        return False
    try:
        inhalt = holen(url + datei, 20)
    except Exception:
        return False
    with open(os.path.join(OUT, datei), "w", encoding="utf-8", newline="") as f:
        f.write(inhalt)
    warn(f"{datei}: alter Stand behalten")
    return True

def alte_sender():
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" not in repo:
        return {}
    owner, name = repo.split("/", 1)
    try:
        return json.loads(holen(f"https://{owner.lower()}.github.io/{name}/bundesliga-sender.json", 20))
    except Exception:
        return {}

def bundesliga():
    spiele = json.loads(holen(f"https://api.openligadb.de/getmatchdata/bl1/{SAISON}"))
    gemerkt = alte_sender()          # bleibt erhalten, auch wenn der TV-Plan die Woche schon entfernt hat
    try:
        plan = tvplan_lesen()
        print(f"TV-Plan: {len(plan)} Bundesliga-Spiele mit Sendern gelesen")
        if not plan:
            warn("TV-Plan gelesen, aber 0 Spiele erkannt (Seitenformat geändert?)")
    except Exception as ex:
        plan = []; warn(f"TV-Plan nicht abrufbar: {ex}")
    eigene, standard = csv_lesen("sender/bundesliga.csv")
    events = []
    for s in spiele:
        start = dt.datetime.fromisoformat(s["matchDateTimeUTC"].replace("Z", "+00:00"))
        heim, gast = s["team1"]["teamName"], s["team2"]["teamName"]
        uid = f"bl1-{s['matchID']}@tv-sportkalender"
        sender = None
        def guete(p):
            return (difflib.SequenceMatcher(None, norm(p["heim"]), norm(heim)).ratio()
                    + difflib.SequenceMatcher(None, norm(p["gast"]), norm(gast)).ratio())
        kandidaten = [p for p in plan if abs((p["start"] - start).total_seconds()) < 36 * 3600]
        if kandidaten:
            best = max(kandidaten, key=guete)
            if guete(best) > 1.2:
                sender = best["sender"]; best["zugeordnet"] = True
        if sender is None and uid in gemerkt:
            sender = gemerkt[uid]
        tag = start.astimezone(BERLIN).date().isoformat()
        for regel in eigene.get(tag, []):   # eigene Zeile: Datum;Sender;Teilname eines Teams
            teil = regel[1].lower() if len(regel) > 1 else ""
            if not teil or teil in heim.lower() or teil in gast.lower():
                sender = [x.strip() for x in regel[0].split(",")]
        if sender:
            gemerkt[uid] = sender
        titel = f"{heim} – {gast}" + sender_text(sender or [])
        events.append({"uid": uid, "start": start, "ende": start + dt.timedelta(hours=2), "titel": titel,
                       "beschreibung": ("Sender: " + ", ".join(sender)) if sender else (standard or "Sender noch nicht bekannt")})
    for p in plan:
        if not p.get("zugeordnet") and p["start"] > dt.datetime.now(BERLIN) - dt.timedelta(days=1):
            warn(f"TV-Plan-Spiel nicht zugeordnet: {p['start']:%d.%m. %H:%M} {p['heim']} - {p['gast']} ({', '.join(p['sender'])})")
    with open(os.path.join(OUT, "bundesliga-sender.json"), "w", encoding="utf-8") as f:
        json.dump(gemerkt, f, ensure_ascii=False, indent=0)
    ics_schreiben("bundesliga.ics", "Bundesliga", events)

# ---------- Motorsport ----------
def motorsport(url, datei, kalname, csvpfad, kurz):
    regeln, standard = csv_lesen(csvpfad)
    renntage = {dt.date.fromisoformat(k): v[0][0] for k, v in regeln.items() if re.fullmatch(r"\d{4}-\d{2}-\d{2}", k)}
    events = []
    for i, e in enumerate(ics_lesen(holen(url))):
        if "DTSTART" not in e:
            continue
        start = ics_zeit(e["DTSTART"])
        ende = ics_zeit(e["DTEND"]) if "DTEND" in e else start + dt.timedelta(hours=2)
        titel = unesc(e.get("SUMMARY", (kalname, []))[0])
        tag = start.astimezone(BERLIN).date()
        sender = next((s for d, s in renntage.items() if 0 <= (d - tag).days <= 3), None)  # gilt fuers ganze Wochenende
        if sender is None and "alle" in regeln:  # Zeile "alle;Sender" = Standard fuer jedes Wochenende
            sender = regeln["alle"][0][0]
        uid = unesc(e.get("UID", (f"{kurz}-{i}", []))[0])
        events.append({"uid": uid, "start": start, "ende": ende,
                       "titel": titel + sender_text(sender.split(",") if sender else []),
                       "beschreibung": ("Sender: " + sender) if sender else standard})
    ics_schreiben(datei, kalname, events)

# ---------- Biathlon ----------
BIATHLON_ART = {"SP": ("Sprint", 75), "PU": ("Verfolgung", 50), "IN": ("Einzel", 100), "SI": ("Kurzeinzel", 75),
                "MS": ("Massenstart", 50), "RL": ("Staffel", 90), "SR": ("Single-Mixed-Staffel", 45)}
BIATHLON_WER = {"SW": "Damen", "SM": "Herren", "MX": "Mixed"}

def ibu(pfad):
    req = urllib.request.Request(IBU_API + pfad, headers={**UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))

def biathlon_saison(heute=None):
    """IBU-Saison-Id: 2627 = Winter 2026/27 (ab Juli zaehlt die neue Saison)."""
    heute = heute or dt.date.today()
    j = heute.year if heute.month >= 7 else heute.year - 1
    return f"{j % 100:02d}{(j + 1) % 100:02d}"

def biathlon_titel(c, ort):
    art, _ = BIATHLON_ART.get(c.get("DisciplineId", ""), (None, 0))
    wer = BIATHLON_WER.get(c.get("catId", ""), "")
    km = (c.get("km") or "").replace(".", ",")
    if not art:  # unbekannte Disziplin: englischer Text der IBU
        return f"Biathlon {ort}: {c.get('ShortDescription', '').strip()}"
    if c.get("catId") == "MX":
        return f"Biathlon {ort}: {art}" + ("" if "Mixed" in art else " Mixed")
    return f"Biathlon {ort}: {art} {wer}" + (f" {km} km" if km and c.get("DisciplineId") != "RL" else "")

def biathlon(datei="biathlon.ics", csvpfad="sender/biathlon.csv"):
    regeln, standard = csv_lesen(csvpfad)
    wochen = {dt.date.fromisoformat(k): v[0][0] for k, v in regeln.items() if re.fullmatch(r"\d{4}-\d{2}-\d{2}", k)}
    events = []
    for ev in ibu(f"Events?SeasonId={biathlon_saison()}&Level=1"):
        ort = (ev.get("ShortDescription") or "").strip()
        for c in ibu("Competitions?EventId=" + ev["EventId"]):
            if not c.get("StartTime") or c.get("StatusText", "").lower().startswith("cancel"):
                continue
            start = dt.datetime.fromisoformat(c["StartTime"].replace("Z", "+00:00"))
            dauer = BIATHLON_ART.get(c.get("DisciplineId", ""), ("", 75))[1]
            tag = start.astimezone(BERLIN).date()
            # Datum in der CSV = Sonntag der Weltcup-Woche, gilt Montag bis Sonntag davor
            sender = next((s for d, s in wochen.items() if 0 <= (d - tag).days <= 6), None)
            if sender is None and "alle" in regeln:
                sender = regeln["alle"][0][0]
            events.append({"uid": c.get("RaceId", f"bt-{ev['EventId']}-{len(events)}") + "@tv-sportkalender",
                           "start": start, "ende": start + dt.timedelta(minutes=dauer),
                           "titel": biathlon_titel(c, ort) + sender_text(sender.split(",") if sender else []),
                           "beschreibung": ("Sender: " + sender) if sender else standard})
    if not events:
        raise RuntimeError("IBU lieferte keine Rennen")
    ics_schreiben(datei, "Biathlon", events)

# ---------- Start ----------
def main():
    os.makedirs(OUT, exist_ok=True)
    fehler = 0
    for name, datei, f in [("Bundesliga", "bundesliga.ics", bundesliga),
                    ("Formel 1", "formel1.ics", lambda: motorsport(F1_URL, "formel1.ics", "Formel 1", "sender/formel1.csv", "f1")),
                    ("MotoGP", "motogp.ics", lambda: motorsport(MOTOGP_URL, "motogp.ics", "MotoGP", "sender/motogp.csv", "motogp")),
                    ("Biathlon", "biathlon.ics", biathlon)]:
        try:
            f()
        except Exception as ex:
            fehler += 1; warn(f"{name} fehlgeschlagen: {ex}")
            alte_datei(datei)
    stand = dt.datetime.now(BERLIN).strftime("%d.%m.%Y %H:%M")
    with open(os.path.join(OUT, "index.html"), "w", encoding="utf-8") as f:
        f.write("<!doctype html><meta charset=utf-8><title>tv-sportkalender</title><h1>tv-sportkalender</h1>"
                f"<p>Stand {stand}</p><ul><li><a href=bundesliga.ics>bundesliga.ics</a><li><a href=formel1.ics>formel1.ics</a>"
                "<li><a href=motogp.ics>motogp.ics</a><li><a href=biathlon.ics>biathlon.ics</a></ul>"
                + ("<h2>Warnungen</h2><ul>" + "".join(f"<li>{w}" for w in warnungen) + "</ul>" if warnungen else ""))
    with open(os.path.join(OUT, ".nojekyll"), "w") as f:
        f.write("")
    sys.exit(1 if fehler == 4 else 0)

if __name__ == "__main__":
    main()
