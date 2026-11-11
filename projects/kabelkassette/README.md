# Kabelkassette

Zwei Ansätze in diesem Ordner:

- `wickler.py`: **Kabelwickler** (flache Spule, Kabel um den Rand gewickelt, Schiebekeil-Klemmen für beide
  Kabelenden). Größen S (USB) und M (HDMI/DP). Siehe Abschnitt „Kabelwickler“ unten.
- `kassette.py`: Ringkassette mit Twist-Release-Rastdeckel (erster Prototyp).

# Ringkassette mit Twist-Release-Rastdeckel

`kassette.py` baut die Variante S (USB-Familie) plus zwei Test-Coupons. L/XL (HDMI/DP) sind als Parametersätze
in `VARIANTS` angelegt; `BUILD = ["S", "L"]` baut sie mit.

## Teile (exports/)

| Datei | Teil | Material | Ausrichtung |
|---|---|---|---|
| `kassette_S_basis.step/.stl` | Boden mit Nabe, Außenwand, Rastnuten, Stapelring | PLA | wie modelliert, Öffnung oben |
| `kassette_S_deckel.step/.stl` | Deckelteller mit Ring, 2 Griffnocken, 3 Rastklingen | PETG | wie modelliert, flache Unterseite aufs Bett |
| `kassette_S_coupon_wand.step/.stl` | Wandsegment: ein Nutsektor + glatte Wand, auf Bodenstreifen | PLA (wie der Boden) | aufrecht |
| `kassette_S_coupon_deckel.step/.stl` | Deckelsegment mit einer Klinge + Haken | PETG | flach |
| `kassette_S.3mf` | alle vier Teile auf dem 256er Bett in Druckausrichtung | - | - |

Der Deckel hat alle Features (Ring, Griffe, Klingen, Haken) oben und eine flache Unterseite, deshalb wird er
mit der Unterseite auf dem Bett gedruckt (nicht kopfüber).

## Druckeinstellungen

- 0.2 mm Schichten, 0.4er Düse, keine Stützen, kein Brim (Boden: große Auflage; Deckel: flach).
- **Boden (PLA):** 3 Wände, 15-20 % Infill. Überhänge: Nutdecken 1.2 mm waagerecht (druckt sauber), sonst nichts.
  Unter dem Boden liegt eine 1.6 mm breite, 0.8 mm tiefe Rille (Stapelrille): die erste Schicht hat dort einen Spalt,
  die Schichten 5+ überbrücken 1.6 mm, unkritisch.
- **Deckel und Coupon-Deckel (PETG):** 4 Wände (die Klinge ist 1.5 mm dick und soll aus Vollmaterial bestehen),
  Infill egal (Teller 1.5 mm = Vollmaterial). Die Hakenfase ist ein 45°-Überhang von 1.2 mm, druckt ohne Stützen.
- **Coupon-Wand:** wie der Boden (PLA), damit die Paarung PLA-Nut / PETG-Haken dem echten Teil entspricht.
- Reihenfolge: erst die beiden Coupons (ca. 20 min), testen, dann Boden + Deckel (ca. 2.5 h + 40 min).

## Bedienung

Einlagern: Stecker 1 als Sehne in den Kanal legen (Innenkante an der Nabe), Kabel lose um die Nabe in den
Kanal legen (freies Ende hängen lassen, dann dreht sich die Torsion heraus), Stecker 2 obenauf. Deckel auflegen,
die drei Klingen müssen in einem Nutsektor stehen (Markierungen: die sechs Grübchen auf der Wandoberkante
= Sektormitten, die Haken des Deckels darauf ausrichten; im glatten Sektor sinkt der Deckel nur frei durch).
Mit der Handfläche drücken bis er auf dem Wickel sitzt; jede Stufe klickt (2 mm).
Entnehmen: beide Griffnocken fassen, Deckel 30° drehen (die Haken rutschen über die schrägen Nutenden in den
glatten Sektor), abheben, Wickel samt Steckern herausheben.

## Testablauf mit den Coupons

1. Deckelsegment ins Wandsegment setzen, Haken in den Nutsektor, nach unten drücken: es muss hörbar klicken,
   Stufe für Stufe (10 Nuten). Kraft je Klick gefühlt klein (rechnerisch ca. 1 N je Klinge).
2. Nach oben ziehen: muss in jeder Stufe sofort blocken (Haken unter der waagerechten Nutdecke). Mit ca. 20 N
   ziehen, nichts darf nachgeben oder über die Nut springen.
3. Seitlich um ca. 3 cm (30°) schieben: der Haken muss über das schräge Nutende nach innen gedrückt werden und
   das Segment im glatten Bereich frei nach oben gehen. Beide Richtungen prüfen.
4. 200 Zyklen (drücken, ziehen, drehen, abheben). Danach: Haken auf Abrieb/Weißbruch, Nutdecken auf Ausbrüche.
   Bei PETG-Weißbruch an der Klingenwurzel: `pawl_L` auf 24 oder `pawl_t` auf 1.2 setzen.
5. Maß prüfen: Haken muss 0.8 mm über die Wandfläche in die Nut greifen (Messschieber am Coupon-Deckel: Hakenspitze
   r 40.8 gegen Teller r 39.4 = 1.4 mm überstehend). Wenn der Haken beim Drehen nicht ausrastet: Nutende steiler
   machen (`slant` in `groove_mask`) oder `hook_eng` auf 0.7.

## Test mit der ganzen Kassette

- Dünnstes und dickstes USB-Kabel (Ø3 und Ø6) je 0.5 m und 2-3 m einlegen, Deckel bis zum Anschlag drücken:
  Stufe notieren (Tellerunterseite 6..24 mm über dem Boden, Stufen in 2 mm).
- Größten Stecker (USB-A mit Knickschutz, bis 45 x 17 x 9) als Sehne in den Kanal legen: muss ohne Zwang zwischen
  Nabe (r 15.3) und Wand (r 40) liegen.
- Schublade rütteln: Deckel darf keine Stufe springen.
- Zweite Kassette aufsetzen: Stapelring (0.6 hoch) muss in die Bodenrille (0.8 tief) fassen, Griffe des unteren
  Deckels bleiben 1.5 mm unter der Wandoberkante.

# Kabelwickler (`wickler.py`)

Flache, stadionförmige Platte. Das Kabel wird der Länge nach um den Rand gewickelt (Nut mit 45°-Flanken rundum).
Die Stecker liegen in Taschen: Kabelanfang oben (Ende +X), Kabelende unten (Ende -X). Direkt hinter jeder Tasche
klemmt eine **Schiebekeil-Klemme** das Kabel. Beide Enden sind fest, deshalb kann sich der Wickel nicht abwickeln.
Es gibt kein Band und keine Klammer.

## Klemme

- Ein separater Keil (18 mm lang, 15° schräge Vorderseite) läuft in einer geraden Bahn. Er wird durch eine
  Schwalbenschwanz-Nut (Dreieck, 45°) an der Rückwand gehalten.
- Keil Richtung Plattenende schieben: Der Spalt zur festen, ebenfalls 15° schrägen Gegenwand wird enger, das Kabel
  wird quer geklemmt. Der Spalt reicht von 7.6 bis 2.6 mm (S, Kabel Ø3–7) bzw. von 9.6 bis 2.6 mm (M, Ø3–9).
  Der Weg dafür ist 19 mm (S) bzw. 27 mm (M).
- Der Kabelzug vom Wickel wirkt in Schließrichtung und zieht den Keil also weiter fest.
- Die Klemmung ist selbsthemmend: tan 15° = 0.27 < 0.6 Reibung an Rücken und Kabel.
- Keine Federn, keine Schnapphaken, keine Filmscharniere. Die Klemmkraft geht als Druck vom Keilrücken in die
  Bahnwand, in der Druckebene. Die Schwalbenschwanz-Führung trägt nur das Eigengewicht.
- Die schmalste Stelle der Rückwand ist 4.5 mm (S) bzw. 3.5 mm (M) dick. Bei 35 N (3× Handkraft) ergibt die
  Rechnung 0.09 % bzw. 0.17 % Dehnung.
- Lösen: Keil an den Griffrillen zurückziehen. Ganz zurück rutscht er in die Steckertasche und lässt sich dort
  herausnehmen bzw. wieder einsetzen.

## Teile (exports/)

| Datei | Teil | Material |
|---|---|---|
| `wickler_S_platte`, `wickler_M_platte` (.step/.stl) | Platte | PLA oder PETG |
| `wickler_S_keil`, `wickler_M_keil` | Schiebekeil (2 Stück pro Wickler) | PETG |
| `wickler_S_coupon` | Teststück: oberes Ende mit Klemmbahn, Spalt und Ausgang, 68 × 44 × 12 | wie die Platte |
| `wickler_S.3mf`, `wickler_M.3mf` | Platte + 2 Keile (S zusätzlich Teststück + Keil) | – |

## Maße

| | S | M |
|---|---|---|
| Platte | 150 × 44 × 28 | 176 × 52 × 34 |
| Nut | 9 tief | 11 tief |
| Biegeradius am Plattenende | 13 | 15 |
| Steckertasche | 46 × 18 × 9.5 | 46 × 24 × 12.5 |
| Stecker | USB-A, USB-C, Micro-USB | HDMI, DisplayPort, USB-A |
| Kabel | Ø3–7 | Ø3–9 |
| Kabel bündig in der Nut (Ø4) | ca. 2 m | ca. 3.5 m |

Längere Kabel stehen über den Rand der Nut hinaus.

## Druck

- Flach, wie modelliert, keine Stützen.
- Die Taschen und die Klemmbahn auf der Unterseite sind zum Bett offen; ihre Decken werden überbrückt
  (max. 18 mm bei S, 24 mm bei M).
- Die Nutflanken haben 45°, die Dreiecke der Schwalbenschwanz-Führung ebenfalls.
- Keil: flach auf der Unterseite liegend drucken, PETG, 100 % Infill (er ist klein).
- Platte: 3 Wände, 15 % Infill.

## Test mit dem Teststück

1. Den Keil aus Richtung Tasche (offenes Ende) in die Bahn schieben. Er soll leicht laufen und nicht nach oben
   herauskommen.
2. Ein dünnes (Ø3) und ein dickes (Ø6–7) USB-Kabel nacheinander in den Spalt legen. Den Keil mit dem Daumen
   Richtung Plattenende schieben, bis er stramm sitzt.
3. Am Kabel Richtung Ausgang ziehen (ca. 20–30 N): Das Kabel darf nicht rutschen, der Keil soll eher nachziehen.
4. Gegen die Zugrichtung ziehen (Richtung Tasche) und rütteln: Der Keil darf sich nicht von selbst lösen.
5. Lösen durch Zurückziehen des Keils. 50 Zyklen, danach auf Abrieb an Keil und Wand achten.
6. Wenn der Keil sich zu leicht löst: `alpha` auf 12° (längerer Weg). Wenn er zu schwer festgeht oder klemmt:
   `clear` auf 0.25.
