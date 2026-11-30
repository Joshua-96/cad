# Regal-Fuß / Gestell

```
regal_fuss/
├── regal_fuss.py   alte Version: Sanduhr-Füße 10/20 cm mit Zapfen durchs Brett + Bohrschablone
├── gestell.py      Gestell für den Bambu P2S: Stützen 100/200, Mock mit Platten, Rollen, Winkeln, Flachverbindern
├── exports/        STEP/STL, Viewer-Modelle (.tcv)
└── renders/        PNG-Ansichten
```

Erneut erzeugen (aus dem Repo-Root): `.venv/Scripts/python.exe projects/regal_fuss/gestell.py`
(druckt alle Prüfungen, am Ende „ALLE PRÜFUNGEN BESTANDEN“).
Im Viewer: `?model=regal_fuss/gestell` (komplett), `regal_fuss/gestell_ecke` (eine Ecke im Detail),
`regal_fuss/gestell_stuetze_100`, `regal_fuss/gestell_stuetze_200`.

## Gestell

Untergestell für den Drucker aus zwei Holzplatten 1200 × 600 × 15 und gedruckten Stützen 50 × 50
(einfache Quader ohne Fasen/Rundungen, nur Löcher). Pro Ecke von unten:

| Teil | Höhe (Oberkante) |
|---|---|
| Lenkrolle | 0 … 53 |
| Stütze 100 | 53 … 153 |
| Platte 1 (Ablage) | 153 … 168 |
| Stütze 200 | 168 … 368 |
| Platte 2 (Drucker) | 368 … 383 |

Die Stützen sitzen in den Plattenecken, ihre zwei Außenflächen bündig mit den Plattenkanten. Ein Teil je
Höhe passt an alle vier Ecken (um Z drehen: Außenflächen = die zwei Flächen mit dem Flachverbinder-Lochpaar).

Verbindungen:

- **Platte 2 → Stütze 200:** eine Senkkopf-Holzschraube 4 × 40 von oben mittig. Platte 2 an der Ecke
  (25/25 mm von den Kanten) Ø4.5 bohren und 90° senken (Ø8.5). In der Stütze Ø3.5 × 28 (25 Gewinde + 3 Reserve).
- **Stütze ↔ Platte 1:** auf jeder der zwei Innenflächen ein Stuhlwinkel NUTKIT 25 × 25 × 15
  (unter Platte 1 an der Stütze 100, auf Platte 1 an der Stütze 200). Die unteren Winkel sitzen 5 mm aus der
  Flächenmitte Richtung Außenkante, die oberen 5 mm Richtung Innen (Parameter `angle_shift`), sonst träfen
  sich die Plattenschrauben von oben und unten in der 15-mm-Platte. Stützenseite 3.5 × 14 Senkkopf (liegen
  den Winkeln bei) in Vorbohrung Ø2.8 × 15, Plattenseite 4 × 12 Flachkopf (10.5 mm im Holz, 4.5 mm Restholz).
- **Außenflächen:** je ein Flachverbinder DIOS24 100 × 15 × 2 senkrecht über Stütze 100 → Plattenkante →
  Stütze 200, mittig auf der Fläche, symmetrisch zur Plattenmitte (42.5 mm in jeder Stütze). Löcher in der
  Stütze 7.5 und 30.5 mm von der Plattenfläche, im Zickzack ±1.5 mm aus der Flächenmitte, Schrauben
  3.5 × 14 Senkkopf in Ø2.8 × 15. Passen die Löcher nicht, den Flachverbinder umdrehen (andere Seite außen).
- **Rolle → Stütze 100:** 4 Holzschrauben 4 × 15 (Flach-/Linsenkopf) in Vorbohrungen Ø3.2 × 15 im Lochbild
  35.7 × 26.9 (mittig).

Druck: stehend (Höhe in Z), 50 × 50 Grundfläche, passt aufs 256er Bett. Wandlinien/Infill großzügig
(z. B. 4 Wände, 25–40 % Infill), damit die Holzschrauben in den Wänden greifen.

### Stückliste

| Anzahl | Teil |
|---|---|
| 4 | Stütze 100 (`exports/gestell_stuetze_100.stl`) |
| 4 | Stütze 200 (`exports/gestell_stuetze_200.stl`) |
| 2 | Holzplatte 1200 × 600 × 15 |
| 4 | Lenkrolle (Platte 46 × 39.6, Lochbild 35.7 × 26.9, 53 hoch) |
| 16 | Stuhlwinkel NUTKIT 25 × 25 × 15 × 1.5, 4 Löcher Ø5 (Amazon B0G5YHW2B4) |
| 8 | Flachverbinder DIOS24 100 × 15 × 2, 4 Löcher Ø4 versetzt (Amazon B0B869SZV1) |
| 64 | Senkkopf-Holzschraube 3.5 × 14 (liegen den Winkeln bei; 32 Winkel→Stütze, 32 Flachverbinder→Stütze) |
| 32 | Flachkopf-Holzschraube 4 × 12 (PDKKFF; Winkel→Platte 1) |
| 4 | Senkkopf-Holzschraube 4 × 40 (Platte 2→Stütze 200) |
| 16 | Holzschraube 4 × 15 Flach-/Linsenkopf (Rollen) |

### Lochmaße (aus Produktfotos ausgemessen, ±1 mm – am echten Teil kurz prüfen)

- Stuhlwinkel NUTKIT: Lochmitten 8 und 18.5 mm von der Außenkante (`angle_holes`), mittig auf 15 mm Breite.
- Flachverbinder DIOS24: Lochmitten 12 / 35 / 65 / 88 mm vom Ende (`flat_holes`), abwechselnd ±1.5 mm
  quer versetzt (`flat_stagger`). Das Skript prüft, dass kein Loch in den Plattenbereich fällt.
- Rollen-Anschraubplatte 2 mm dick (`caster_plate`).

### Durchbiegung (Abschätzung)

Platte 2 als Balken auf zwei Stützenreihen, Spanplatte E ≈ 2500 MPa, 15 mm, Breite 600, Stützweite 1150:
20 kg Einzellast in der Mitte ≈ 15 mm, plus Eigengewicht ≈ 3 mm, zusammen ≈ 18 mm – kurzzeitig; Spanplatte
kriecht unter Dauerlast (langfristig etwa das Doppelte), und die Last wird beim Drucken dynamisch.
Das ist zu weich. Abhilfe: 6 Stützen (zusätzlich in der Mitte der Langseiten, Feld ≈ 525 mm → ≈ 1.4 mm),
den Drucker direkt über eine Stütze stellen, Leisten/Zarge unter Platte 2 oder eine steifere Platte
(Multiplex). Die Mittelstützen bräuchten eine eigene Variante (nur eine Außenfläche an der Kante).
