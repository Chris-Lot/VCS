#!/usr/bin/env python3
"""Regelwerk des Aktien-Agenten (nur Long, Swing bis ca. 2 Monate).

Alle Zahlen im Report stammen aus diesem Skript, nicht aus dem Sprachmodell:

  screen  Stufe 1: Watchlist nach Lage in der 52-Wochen-Spanne vorsortieren
  plan    Stufe 2: Einstieg, Stop, Ziel, CRV, Punktzahl und Positionsgroesse
  review  Journal gegen den echten Kursverlauf pruefen und Statistik ausgeben

Nur Standardbibliothek. Eingaben sind JSON-Dateien, die der Agent aus den
Twelve-Data-Abrufen fuellt (Formate siehe .claude/skills/aktien-report/SKILL.md).
"""
import argparse
import csv
import json
import math
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "agent" / "config.json"
JOURNAL = ROOT / "journal" / "vorschlaege.csv"
FIELDS = [
    "id", "datum", "symbol", "setup", "einstieg", "stop", "ziel", "crv",
    "punkte", "status", "einstieg_datum", "exit_datum", "exit_kurs",
    "ergebnis_r", "notiz",
]
OFFEN = ("vorgeschlagen", "aktiv")


def load_config():
    return json.loads(CONFIG.read_text())


def load_json(path):
    return json.load(sys.stdin) if path == "-" else json.loads(Path(path).read_text())


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


# ---------------------------------------------------------------- screen

def cmd_screen(args):
    cfg = load_config()
    rows = []
    for q in load_json(args.quotes):
        span = q["hoch52"] - q["tief52"]
        if span <= 0:
            continue
        lage = (q["kurs"] - q["tief52"]) / span
        rows.append({"symbol": q["symbol"], "kurs": q["kurs"], "lage_52w": round(lage, 3)})
    rows.sort(key=lambda r: r["lage_52w"], reverse=True)
    keep = [r for r in rows if r["lage_52w"] >= cfg["min_lage_52w"]][: cfg["finalisten"]]
    print(json.dumps({"finalisten": keep, "alle": rows}, indent=1))


# ---------------------------------------------------------------- levels

def levels(c, cfg):
    """Setup, Stop-Abstand, Ziel und CRV aus kurs, atr14, tief20, hoch60."""
    kurs, atr = c["kurs"], c["atr14"]
    abstand = clamp(kurs - (c["tief20"] - 0.25 * atr),
                    cfg["stop_atr_min"] * atr, cfg["stop_atr_max"] * atr)
    if kurs >= c["hoch60"] - atr:
        setup = "Ausbruch"
        ziel = kurs + cfg["ziel_atr_ausbruch"] * atr
    else:
        setup = "Pullback"
        ziel = min(c["hoch60"], kurs + cfg["ziel_atr_deckel"] * atr)
    return setup, abstand, ziel, (ziel - kurs) / abstand


def cmd_vorpruefung(args):
    """Stufe 2a: sortiert Titel aus, deren CRV den Mindestwert verfehlt."""
    cfg = load_config()
    weiter, raus = [], []
    for c in load_json(args.kandidaten):
        setup, _abstand, _ziel, crv = levels(c, cfg)
        row = {"symbol": c["symbol"], "setup": setup, "crv": round(crv, 2)}
        (weiter if crv >= cfg["min_crv"] else raus).append(row)
    print(json.dumps({"weiter": weiter, "crv_zu_niedrig": raus}, indent=1))


# ------------------------------------------------------------------ plan

def plan_one(c, cfg, markt_ok, eurusd):
    """Gibt (vorschlag | None, liste der ablehnungsgruende) zurueck."""
    kurs, atr = c["kurs"], c["atr14"]
    sma50, sma200, rsi = c["sma50"], c["sma200"], c["rsi14"]
    gruende = []

    if kurs <= sma200:
        gruende.append("Kurs unter SMA200 (kein Aufwaertstrend)")
    if kurs > sma50 + cfg["ueberdehnt_atr"] * atr:
        gruende.append("ueberdehnt: mehr als %.0f ATR ueber SMA50" % cfg["ueberdehnt_atr"])
    if rsi > 75:
        gruende.append("RSI %.0f ueberhitzt" % rsi)
    tage = c.get("earnings_in_tagen")
    if tage is not None and 0 <= tage <= cfg["earnings_sperre_tage"]:
        gruende.append("Quartalszahlen in %d Tagen" % tage)
    if c.get("news") == "ausschluss":
        gruende.append("News-Ausschluss: " + c.get("news_grund", "ohne Angabe"))

    einstieg = kurs
    zone_unten = kurs - 0.5 * atr
    setup, abstand, ziel, crv = levels(c, cfg)
    stop = einstieg - abstand
    if crv < cfg["min_crv"]:
        gruende.append("CRV %.2f unter Mindestwert %.1f" % (crv, cfg["min_crv"]))

    # Punktzahl: Regel-Score, keine Trefferwahrscheinlichkeit.
    p = 0
    p += 15 if kurs > sma200 else 0
    p += 10 if sma50 > sma200 else 0
    p += 5 if kurs > sma50 else 0
    p += 10 if kurs >= 0.85 * c["hoch52"] else 0
    if 40 <= rsi <= 60:
        p += 30
    elif 60 < rsi <= 70:
        p += 20
    elif 70 < rsi <= 75:
        p += 8
    else:
        p += 5
    p += 20 if crv >= 3 else 15 if crv >= 2.5 else 10 if crv >= 2 else 0
    p += 10 if markt_ok else 0
    if c.get("news") == "risiko":
        p -= 10
    konfidenz = "hoch" if p >= 75 else "mittel" if p >= 60 else "niedrig"

    risiko_eur = cfg["konto_eur"] * cfg["risiko_pro_trade_pct"] / 100
    stueck = math.floor(risiko_eur * eurusd / abstand)
    max_stueck = math.floor(cfg["konto_eur"] * cfg["max_position_pct"] / 100 * eurusd / einstieg)
    gedeckelt = stueck > max_stueck
    stueck = min(stueck, max_stueck)

    v = {
        "symbol": c["symbol"], "setup": setup,
        "einstieg": round(einstieg, 2), "einstiegszone": [round(zone_unten, 2), round(einstieg, 2)],
        "stop": round(stop, 2), "ziel": round(ziel, 2), "crv": round(crv, 2),
        "stop_pct": round(-abstand / einstieg * 100, 1),
        "ziel_pct": round((ziel - einstieg) / einstieg * 100, 1),
        "punkte": p, "konfidenz": konfidenz,
        "stueck": stueck, "position_eur": round(stueck * einstieg / eurusd),
        "risiko_eur": round(stueck * abstand / eurusd),
        "position_gedeckelt": gedeckelt,
        "news": c.get("news", "ungeprueft"), "news_grund": c.get("news_grund", ""),
        "earnings_in_tagen": tage,
    }
    return v, gruende


def read_journal():
    if not JOURNAL.exists():
        return []
    with JOURNAL.open(newline="") as f:
        return list(csv.DictReader(f))


def write_journal(rows):
    JOURNAL.parent.mkdir(exist_ok=True)
    with JOURNAL.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def cmd_plan(args):
    cfg = load_config()
    data = load_json(args.kandidaten)
    m = data["markt"]
    markt_ok = m["kurs"] > m["sma200"]
    eurusd = data["eurusd"]
    ok, abgelehnt = [], []
    for c in data["kandidaten"]:
        v, gruende = plan_one(c, cfg, markt_ok, eurusd)
        if gruende:
            abgelehnt.append({"symbol": c["symbol"], "gruende": gruende})
        else:
            ok.append(v)
    ok.sort(key=lambda v: (v["punkte"], v["crv"]), reverse=True)
    ok = ok[: cfg["max_vorschlaege"]]

    if args.log:
        rows = read_journal()
        offen = {r["symbol"] for r in rows if r["status"] in OFFEN}
        heute = args.datum or date.today().isoformat()
        for v in ok:
            if v["symbol"] in offen:
                v["journal"] = "bereits offen, nicht erneut eingetragen"
                continue
            rows.append({
                "id": "%s-%s" % (heute, v["symbol"]), "datum": heute, "symbol": v["symbol"],
                "setup": v["setup"], "einstieg": v["einstieg"], "stop": v["stop"],
                "ziel": v["ziel"], "crv": v["crv"], "punkte": v["punkte"],
                "status": "vorgeschlagen", "einstieg_datum": "", "exit_datum": "",
                "exit_kurs": "", "ergebnis_r": "", "notiz": "",
            })
        write_journal(rows)

    print(json.dumps({
        "markt": {"symbol": cfg["markt_proxy"], "ueber_sma200": markt_ok},
        "eurusd": eurusd, "konto_eur": cfg["konto_eur"],
        "vorschlaege": ok, "abgelehnt": abgelehnt,
    }, indent=1, ensure_ascii=False))


# ---------------------------------------------------------------- review

def read_bars(path):
    """Twelve-Data-Format: datetime;open;high;low;close;volume (Reihenfolge egal)."""
    bars = []
    with path.open(newline="") as f:
        for r in csv.DictReader(f, delimiter=";"):
            bars.append({"d": r["datetime"][:10], "o": float(r["open"]), "h": float(r["high"]),
                         "l": float(r["low"]), "c": float(r["close"])})
    bars.sort(key=lambda b: b["d"])
    return bars


def review_one(r, bars, cfg):
    e, stop, ziel = float(r["einstieg"]), float(r["stop"]), float(r["ziel"])
    risiko = e - stop
    bars = [b for b in bars if b["d"] > r["datum"]]
    if not bars:
        return
    start = None
    if r["status"] == "aktiv":
        start = next((i for i, b in enumerate(bars) if b["d"] >= r["einstieg_datum"]), None)
    else:
        for i, b in enumerate(bars[: cfg["einstieg_gueltig_handelstage"]]):
            if b["l"] <= e:          # Kurs erreicht den Einstieg (Limit) oder eroeffnet darunter
                if b["o"] < e:
                    e = b["o"]       # realistischer Fill bei Eroeffnung unter dem Limit
                start = i
                r["status"], r["einstieg_datum"] = "aktiv", b["d"]
                r["notiz"] = "Fill %.2f" % e
                break
        if start is None:
            if len(bars) >= cfg["einstieg_gueltig_handelstage"]:
                r["status"], r["notiz"] = "nicht_ausgeloest", "Einstieg nicht erreicht"
            return
    if start is None:
        return
    if r["notiz"].startswith("Fill "):
        e = float(r["notiz"][5:])

    def close(status, b, kurs):
        r["status"], r["exit_datum"], r["exit_kurs"] = status, b["d"], round(kurs, 2)
        r["ergebnis_r"] = round((kurs - e) / risiko, 2)

    for n, b in enumerate(bars[start:], start=1):
        if b["l"] <= stop:           # Stop und Ziel am selben Tag zaehlen als Stop (vorsichtig)
            return close("stop", b, min(stop, b["o"]))
        if b["h"] >= ziel:
            return close("ziel", b, ziel)
        if n >= cfg["max_haltedauer_handelstage"]:
            return close("zeit", b, b["c"])


def cmd_review(args):
    cfg = load_config()
    rows = read_journal()
    fehlend = []
    for r in rows:
        if r["status"] not in OFFEN:
            continue
        p = Path(args.bars_dir) / (r["symbol"] + ".csv")
        if not p.exists():
            fehlend.append(r["symbol"])
            continue
        review_one(r, read_bars(p), cfg)
    write_journal(rows)

    fertig = [r for r in rows if r["status"] in ("stop", "ziel", "zeit")]
    rs = [float(r["ergebnis_r"]) for r in fertig]
    stat = {
        "abgeschlossen": len(fertig),
        "gewinner": sum(1 for x in rs if x > 0),
        "trefferquote_pct": round(100 * sum(1 for x in rs if x > 0) / len(rs), 1) if rs else None,
        "durchschnitt_r": round(sum(rs) / len(rs), 2) if rs else None,
        "summe_r": round(sum(rs), 2),
        "nicht_ausgeloest": sum(1 for r in rows if r["status"] == "nicht_ausgeloest"),
        "offen": [{k: r[k] for k in ("symbol", "datum", "status", "einstieg", "stop", "ziel")}
                  for r in rows if r["status"] in OFFEN],
        "kursdaten_fehlen": fehlend,
    }
    print(json.dumps(stat, indent=1, ensure_ascii=False))


def cmd_offen(_args):
    print(json.dumps([{"symbol": r["symbol"], "seit": r["datum"]}
                      for r in read_journal() if r["status"] in OFFEN]))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("screen")
    s.add_argument("quotes")
    s.set_defaults(fn=cmd_screen)
    s = sub.add_parser("vorpruefung")
    s.add_argument("kandidaten")
    s.set_defaults(fn=cmd_vorpruefung)
    s = sub.add_parser("plan")
    s.add_argument("kandidaten")
    s.add_argument("--log", action="store_true", help="Vorschlaege ins Journal schreiben")
    s.add_argument("--datum", help="Berichtsdatum JJJJ-MM-TT (Standard: heute)")
    s.set_defaults(fn=cmd_plan)
    s = sub.add_parser("review")
    s.add_argument("bars_dir")
    s.set_defaults(fn=cmd_review)
    s = sub.add_parser("offen")
    s.set_defaults(fn=cmd_offen)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
