# Kabelführung

Ein geschlossener Kabelkanal mit Deckel (oben flache Bahn, seitlich 45°-Fase + Rundung, kopfüber stützenfrei druckbar) in drei Größen (S, M, L), dazu der Schalterhalter für den Inline-Wippschalter.

## Ordner

```
kabelfuehrung/
├── README.md
├── kanal/
│   ├── kanal_oval.py        Kanal S/M/L: Geraden 250 mm, Bögen 90°/45°, Endkappen, Prüfungen, Druckplatten
│   └── kanal_geo.py         Helfer (Profil-Polygone, Schrauben-/Nagel-Bohrwerkzeug, Messfunktionen)
├── schalterhalter/
│   └── schalterhalter.py    Halter für den Schalter 64 x 15.5 x 13 + Knickschutz-Kegel 21 mm (14 -> 6)
├── exports/
│   ├── *.tcv                Viewer-Modelle (cadview verlangt sie flach in exports/)
│   ├── kanal/S|M|L/         STEP/STL je Teil + 3MF-Druckplatten je Größe
│   └── schalterhalter/      schalterhalter.step/.stl/.3mf
└── renders/
    ├── kanal/               PNG-Ansichten des Kanals
    └── schalterhalter/      PNG-Ansichten des Schalterhalters
```

Erneut erzeugen (aus dem Repo-Root, nacheinander):

```bash
.venv/Scripts/python.exe projects/kabelfuehrung/kanal/kanal_oval.py
.venv/Scripts/python.exe projects/kabelfuehrung/schalterhalter/schalterhalter.py
```

Im Viewer: `http://127.0.0.1:8765/?model=kabelfuehrung/kanal_uebersicht` (Modellnamen `kanal_<S|M|L>_…` und `schalterhalter…`).

## Größen

Alle Maße in mm.

| Größe | außen B × H | innen B × H | Wand / Deckel / Boden | Wulst | Bogen R (Mitte / innen / außen) | passt |
|---|---|---|---|---|---|---|
| S | 22.6 × 10.3 | 15.0 × 5.4 | 1.6 / 1.6 / 2.2 | 0.4 | 30 / 22.5 / 41.3 | 3 × Ø4.5 |
| M | 33.9 × 14.8 | 24.5 × 9.2 | 2.0 / 2.0 / 2.4 | 0.5 | 45 / 32.8 / 62.0 | 3 × Ø7.5 oder 6 × Ø4.5 |
| L | 51.2 × 24.8 | 40.0 × 19.6 | 2.4 / 2.4 / 2.8 | 0.6 | 65 / 45.0 / 90.6 | Ø10 + 3 × Ø7.5 oder 13 × Ø4.5 |

- **Geraden:** 250 mm lang, die Zungen stehen 8 mm vor.
  - Schrauben (Ø4.3, Senkung Ø8.5) sitzen 25 mm von den Enden, in der Mitte und bei M/L dazwischen. Nagellöcher (Ø1.8) liegen jeweils dazwischen.
  - S hat eine Lochreihe in der Mitte. M und L haben zwei versetzte Reihen nahe den Wänden.
- **Bögen:** 90° und 45°, mit je 12 mm geraden Stummeln für die Steckverbindung.
  - Die Bogenradien liegen bei etwa dem 6-fachen Durchmesser des dicksten Kabels.
  - Schrauben sitzen in der Bogenmitte (je Reihe), Nägel davor und dahinter.
  - Ein 90°-Bogen reicht vom Eckpunkt R + 12 mm weit in jede Richtung (S 42, M 57, L 77).
- **Links/rechts:** Den Unterteil gibt es als Links- und als Rechtsbogen (Spiegelbilder), weil Schlitz und Zunge die Flussrichtung vorgeben. Der Deckel ist für beide Richtungen dasselbe Teil.
- **Steckverbindung:** Jedes Teil hat am Anfang (−X) die Schlitze und am Ende die Zungen. Die Zungen sind flach im Boden an beiden Wänden.
- **Endkappen:** Es gibt eine Buchse (auf ein Zungen-Ende) und eine Zunge (in ein Schlitz-Ende). Den Kappendeckel gibt es zu oder mit Kabelaustritt. Der Austritt ist ein breiter Schlitz, der dem Innenbogen folgt.

## Druckplatten (Bett 256 × 256)

| Datei | Inhalt |
|---|---|
| `kanal/S/kanal_S_geraden.3mf`, `kanal/M/kanal_M_geraden.3mf` | Unterteil + Deckel diagonal, die vier Kappenteile in den Ecken |
| `kanal/L/kanal_L_geraden_unterteil.3mf`, `kanal/L/kanal_L_geraden_deckel.3mf` | L ist für Unterteil und Deckel zusammen zu breit, daher zwei Platten |
| `kanal/<S\|M>/kanal_<S\|M>_boegen.3mf`, `kanal/L/kanal_L_boegen_1.3mf` + `_2.3mf` | Bögen 90° und 45°, je links und rechts, jeweils mit Deckel |

## Drucken

- Unterteile liegen flach.
- **Deckel kopfüber drucken** (so liegen sie in den 3MF): die flache Bahn oben (S 12, M 18, L 27 mm breit) liegt auf dem Bett, die Schenkel mit den Rasthaken zeigen nach oben. Gilt für Geraden, Bögen und Kappendeckel.
- **Keine Stützen, kein Brim nötig.** Die Außenseite steigt von der Bahn mit einer 45°-Fase und einer Rundung (S R3.5, M R5, L R7) zu den Seitenwänden an, nirgends mehr als 45° Überhang. Die Innenseite zeigt beim Drucken nach oben. Die Rasthaken-Fläche hängt waagrecht 0.5 (S) / 0.6 (M) / 0.7 mm (L) über, das druckt ohne Stütze.
- Wände und Deckel sind 4 Linien dick (S 1.6, M 2.0, L 2.4 mm). Empfohlen: 0.2 mm Schichten, 4 Wände.
- Die Kappendeckel haben an der Stirnseite eine Fase statt einer Rundung (kopfüber kein Überhang an der Bettkante).
- Die Rastung ist nur beim Schalterhalter mit dem kleinen Profil getestet. Bei S/M/L skaliert der Wulst mit der Größe (Überdeckung 0.3 / 0.4 / 0.5), ist aber nicht gedruckt.

## Schalterhalter (S-Kanal)

`schalterhalter/schalterhalter.py` erzeugt den Halter für den Inline-Wippschalter (Körper 64 × 15.5 × 13, Knickschutz-Kegel 21 mm, 14 → 6). Er wird zwischen zwei S-Teile gesteckt.

- **Maße:** 137.6 × 22.6 × 15.0 mm. Die Stirnseiten haben die Außenkontur des S-Kanals (22.6 × 10.3).
- **Tasche und Rastnasen:** unverändert aus der getesteten Version. Der Schalter liegt oben offen, damit man die Wippe drücken kann.
- **Rampen:** Davor und dahinter liegt je ein 22 mm langer Block. Darin läuft das Kabel in einem oben offenen Schlitz (5.0 breit, für Kabel bis Ø4.5) von der Schaltermitte auf die Kabelhöhe des Kanals.
- **Steckverbindung:** wie bei den Kanalteilen. Bei −X sind Bodenschlitze, bei +X Bodenzungen, Spiel 0.2. Davor und danach passen Geraden, Bögen und Endkappen der Größe S. Die Kanaldeckel enden an den Stirnseiten.
- **Befestigung:** im Taschenboden unter dem Schalter.
  - 2 Schrauben (Ø4.3, Senkung Ø8.5, Kopf 0.25 unter dem Boden) und 2 Nägel (Ø1.8).
  - Erst festschrauben, dann den Schalter einrasten.
- **Drucken:** `exports/schalterhalter/schalterhalter.3mf`, flach, ohne Stützen.
- **Renders:** `renders/schalterhalter/` (iso, mit Schalter, Schnitt, im Kanal).
