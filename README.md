# Aktien-Agent

Erstellt auf Abruf einen Report mit Long-Vorschlaegen fuer Swing-Trades (Haltezeit bis etwa 2 Monate):
Einstiegszone, Stop, Ziel, Chance-Risiko-Verhaeltnis, Positionsgroesse und Nachrichtenpruefung.
Der Agent gibt nur Vorschlaege und fuehrt keine Orders aus.

## Benutzen

In Claude Code in diesem Repo `/aktien-report` eingeben (oder "Aktien-Report aktualisieren").
Voraussetzung: der Twelve-Data-Connector ist verbunden. Ein Lauf dauert rund 15 Minuten.

Ergebnis: `reports/JJJJ-MM-TT.md`. Jeder Vorschlag landet in `journal/vorschlaege.csv` und wird beim
naechsten Lauf gegen den echten Kursverlauf geprueft (Stop, Ziel, Zeitablauf, Ergebnis in R).

## Aufbau

| Datei | Zweck |
|---|---|
| `.claude/skills/aktien-report/SKILL.md` | Ablauf, den der Agent abarbeitet |
| `agent/levels.py` | Regelwerk: alle Level, Punkte, Positionsgroessen, Statistik |
| `agent/config.json` | Kontogroesse, Risiko pro Trade, Mindest-CRV, Haltedauer |
| `agent/watchlist.csv` | Die geprueften Titel |

## Anpassen

- **Kontogroesse:** `konto_eur` in `agent/config.json` (Platzhalter 10.000 EUR).
- **Titel:** Zeilen in `agent/watchlist.csv` ergaenzen oder loeschen. Im Twelve-Data-Basistarif gehen nur
  US-Notierungen; jeder weitere Titel kostet einen Abruf und verlaengert den Lauf.

## Regeln in Kurzform

1. Vorauswahl: die 16 Titel mit der hoechsten Lage in ihrer 52-Wochen-Spanne (mindestens obere Haelfte).
2. Stop: unter dem 20-Tage-Tief, mindestens 1,5 und hoechstens 3 ATR vom Einstieg.
3. Ziel: das 60-Tage-Hoch (Pullback) oder 4 ATR (Ausbruch nahe am Hoch).
4. Nur Titel mit CRV ab 2,0, ueber dem 200-Tage-Durchschnitt, nicht ueberhitzt, ohne Ausschluss-Nachricht.
5. Risiko pro Trade 1 % des Kontos, Position hoechstens 20 % des Kontos.

## Grenzen

- Das Regelwerk ist nicht rueckgetestet. Belastbar wird es erst durch das Journal.
- Twelve-Data-Basistarif: 8 Abrufe pro Minute, 800 pro Tag, keine Quartalstermine, keine
  Fundamentaldaten, keine Boersen ausserhalb der USA.
- Keine Anlageberatung.
