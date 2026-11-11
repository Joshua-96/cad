# Kabelkassette (Ringkassette mit Twist-Release-Rastdeckel)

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
