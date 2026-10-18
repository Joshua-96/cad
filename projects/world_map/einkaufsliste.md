# Einkaufsliste: Holzrahmen mit LED-Beleuchtung für die Relief-Weltkarte

Grundlage: `rahmen.py` (Stand Commit 2c3f1d9). Rahmen außen 1317 × 597 × 70 mm, Rückwand 1275 × 555 × 3 mm
(MDF oder HDF, nicht tragend), LED-Streifen 3,59 m (vier Seiten, an den Ecken getrennt), 14 Druckteile in PETG
(4 Eckwinkel, 7 Drehriegel, 2 Aufhänger, 1 Kabelhalter), Schrauben 20 × 4 × 40 und 8 × 4 × 20.

Preise recherchiert am 18.10.2026 auf den Produktseiten bzw. Suchergebnisseiten der Händler, inkl. MwSt.
toom-Preise gelten für den Markt München-Neuaubing, Bauhaus für München-Laim, Hornbach für München-Freiham.
Mit **(n. v.)** markierte Preise oder Angaben konnten nicht direkt verifiziert werden.

## Holz

Je Leiste wird eine lange (1317 mm) und eine kurze Seite (597 mm) geschnitten: 1317 + 597 + 2 × 3 mm Schnitt
= 1920 mm. Deshalb reichen von jedem Profil 2 Leisten à 2400 mm (bei OBI auch 2100 mm).

| Position | Menge | Produkt | Händler | Link | Preis ca. | Anmerkung |
|---|---|---|---|---|---|---|
| Seitenleiste 20 × 60 | 2 | Rechteckleiste Kiefer 2400 × 60 × 20 mm (Art. 7160075) | toom | [toom.de](https://toom.de/p/rechteckleiste-kiefer-2400-x-60-x-20-mm/7160075) | 2 × 12,99 € | Nur Abholung im Markt, kein Versand. OBI führt 20 × 60 nicht in Kiefer. |
| Blende 10 × 40 | 2 | Rechteckleiste Kiefer 2400 × 40 × 10 mm (Art. 7171425) | toom | [toom.de](https://toom.de/p/rechteckleiste-kiefer-2400-x-40-x-10-mm/7171425) | 2 × 5,99 € | Alternative: Döllken Kiefer 40 × 10 × 2100 mm, OBI, 4,99 € ([obi.de](https://www.obi.de/p/9057340/doellken-home-rechteckleiste-kiefer-40-mm-x-10-mm-laenge-2100-mm)). |
| Dreikantleiste 19 × 19 | 2 | Kosche Dreikantleiste Kiefer 240 × 1,9 × 1,9 cm (Art. 7171451) | toom | [toom.de](https://toom.de/p/dreikantleiste-kiefer-240-x-19-x-19-cm/7171451) | 2 × 5,19 € | **Nicht 22 × 22 nehmen:** `rahmen.py` prüft `DK <= BL_W - WALL_T` (= 20 mm), 22 mm stünde 2 mm unter der Blende vor. Alternative: Döllken 18 × 18 × 2400, OBI, 4,29 € ([obi.de](https://www.obi.de/p/1040369/doellken-home-dreikantleiste-kiefer-18-mm-x-18-mm-laenge-2400-mm)); dann `DK = 18` setzen. |
| Anschlagleiste 10 × 10 | 2 | Kosche Quadratleiste Kiefer 2400 × 10 × 10 mm (Art. 7160103) | toom | [toom.de](https://toom.de/p/quadratleiste-2400-x-10-x-10-mm/7160103) | 2 × 3,79 € | Alternative: Döllken Quadratleiste Kiefer 10 × 10 × 2400, OBI, 3,29 € ([obi.de](https://www.obi.de/p/1040161/doellken-home-quadratleiste-kiefer-10-mm-x-10-mm-laenge-2400-mm)). |
| Rückwand 1275 × 555 × 3 mm, Option A (Versand) | 1 | MDF Platten roh, 3 mm, Zuschnitt 127,5 × 55,5 cm (EGGER MDF E1) | Expresszuschnitt | [expresszuschnitt.de](https://expresszuschnitt.de/MDF-Platten) | 13,14 € + 13,90 € Versand | Preis im Konfigurator für genau dieses Maß ermittelt. Versand: DPD-Paket bis 10 kg 7,95 € plus Sperrgut-Aufschlag 5,95 € (Paket über 120 cm). Kabelbohrung Ø 8 mm lässt sich dort als „Bohrung“ mitbestellen oder selbst bohren. |
| Rückwand, Option A mit HDF | (statt MDF) | HDF beidseitig weiß grundiert, 3 mm (HOMANIT HOMADUR), gleiches Maß | Expresszuschnitt | [expresszuschnitt.de](https://expresszuschnitt.de/MDF-Platten-weiss) | 17,31 € + 13,90 € Versand | HDF: Dichte 800–1000 kg/m³, Toleranz ± 0,1 mm, formstabiler als 3-mm-MDF, weiß grundiert. **Empfehlung, wenn die Platte nicht lackiert wird.** |
| Rückwand, Option B (Markt, Zuschnitt vor Ort) | 1 | Hartfaserplatte nach Maß, weiß, 3 mm (Prod.-Nr. 14512109) | Bauhaus | [bauhaus.info](https://www.bauhaus.info/zuschnittplatten/hartfaserplatte-nach-mass/p/14512109) | 8,55 €/m², also ca. 6,05 € | Laut Seite „online nicht verfügbar, verfügbar in München-Laim“: Zuschnitt im Markt. Zuschnittgebühr **(n. v.)**. Bauhaus hat auch MDF natur 3 mm nach Maß für 5,05 €/m², also ca. 3,60 € ([bauhaus.info](https://www.bauhaus.info/zuschnittplatten/mdf-platte-nach-mass/p/14470973)). |

Weitere 3-mm-Optionen: **Hornbach** schneidet Dünn-MDF roh 2440 × 1220 × 3 mm zu (ganze Platte 12,15 €,
[hornbach.de](https://www.hornbach.de/conf/duenn-mdf-platte-roh-2440-x-1220-x-3-mm-zuschnitt-online-reservierbar/7731040/)).
Laut Hornbach weicht der Preis für einen mm-genauen Zuschnitt vom m²-Preis der ganzen Platte ab; der Zuschnittpreis
war ohne Konfigurator nicht abrufbar **(n. v.)**. Hornbach-HDF gibt es nur als Fixmaß 1200 × 600 mm, das ist zu klein.
**toom** hat 3 mm nur melaminbeschichtet (Dünn-MDF 2800 × 2070 mm, 9,99 €/m²) und keine HDF in dieser Größe.
**OBI** hat 3 mm MDF nur als „Zuschnitt to Go“ 1200 × 600 mm, das ist ebenfalls zu klein.

## LED/Elektrik

Alles ist 24 V, einfarbig, 2-polig und hat 5,5 × 2,1 mm. Der Streifen ist 8 mm breit, Clips und Verbinder sind
deshalb für **8 mm, 2-polig**. In `rahmen.py` ist `LED_W = 10`; ein 8-mm-Streifen passt auf die 45°-Fläche der
Dreikantleiste (26,9 mm breit) ebenso.

Leistung: 3,59 m × 9 W/m ≈ 32 W. Ein 60-W-Netzteil hat damit fast 50 % Reserve.

| Position | Menge | Produkt | Händler | Link | Preis ca. | Anmerkung |
|---|---|---|---|---|---|---|
| COB-Streifen | 1 Rolle 5 m | BTF-LIGHTING FCOB, 24 V, 480 LEDs/m, warmweiß 3000 K, CRI > 90, 8 mm, 9 W/m, IP30 (Modell WKB-FCOB5M24V8MM480LWWW30, ASIN B09TQZ1KKG) | Amazon.de | [amazon.de](https://www.amazon.de/dp/B09TQZ1KKG) | 20,99 € | Hat an beiden Enden 5,5 × 2,1-Stecker und 3M-Klebeband. Teilungsraster laut Seite nicht angegeben, bei 480 LEDs/m und 24 V meist 50 mm **(n. v.)**: Lang 1256 mm wird dann 1250 mm, kurz 536 mm wird 500 mm, an den kurzen Seiten bleiben je ca. 18 mm dunkel. 2700-K-Alternative: „FCOB“ 24 V, 480 LEDs/m, 2700 K, CRI 90+, 8 mm, 45 W/5 m, 19,99 € ([amazon.de](https://www.amazon.de/dp/B0D78ZX4GK)), No-Name-Marke. |
| Netzteil | 1 | MEAN WELL GST60A24-P1J, Tischnetzteil 24 V, 2,5 A, 60 W, Ausgang Hohlstecker 5,5/2,1 mm, Eingang C14 (Kaltgeräte) | Reichelt | [reichelt.de](https://www.reichelt.de/de/de/shop/produkt/tischnetzteil_60_w_24_v_2_5_a-171056) | 17,80 € | Geschlossenes Markennetzteil mit CE-Kennzeichnung. Kaltgerätekabel liegt nicht bei. |
| Kaltgerätekabel | 1 | GOOBAY Netzkabel Schuko auf C13, 1,8 m, schwarz | Reichelt | [reichelt.de](https://www.reichelt.de/de/de/shop/produkt/netzkabel_schutzkontaktstecker_1_8_m_schw_c13-321125) | 3,50 € | |
| Dimmer | 1 | PAUTIX RF-Ferndimmer, einfarbig, 12–24 V, Inline mit 5,5 × 2,1-Buchse/-Stecker, 13-Tasten-Funkfernbedienung, Timer | Amazon.de | [amazon.de](https://www.amazon.de/dp/B0DJXBFLF6) | 9,99 € | Wird einfach zwischen Netzteil und Zuleitung gesteckt. Max. Strom nicht angegeben **(n. v.)**, gebraucht werden nur ca. 1,4 A. Mit Wandhalter: siehe Optional. |
| Eckverbinder (lötfrei) | 1 Set | BTF-LIGHTING FCOB Connector Kit 8 mm, 2-polig: 14 Clips und 5 × 15 cm Litze 20 AWG | Amazon.de | [amazon.de](https://www.amazon.de/dp/B0B1Q6D98F) | 10,99 € | Passt nur zu 8 mm FCOB, 2-polig. Bedarf: 4 Ecken × 2 Clips + 1 Einspeisung = 9 Clips, 4–5 Brücken. Für 10-mm-Streifen gibt es die Variante „2pin 10mm“ (ASIN B0B1Q5P9GY). Klemm-Clips auf COB gelten als wackelanfällig; Löten ist dauerhafter (Lötzinn siehe Optional). |
| Litze 2-adrig | 1 | GOOBAY Lautsprecherkabel 2 × 0,75 mm², 10 m, rot/schwarz, Cu | Reichelt | [reichelt.de](https://www.reichelt.de/de/de/shop/produkt/lautsprecherkabel_2x0_75mm_10_m_rot_schwarz_cu-364161) | 7,05 € | Zuleitung durch die Ø-8-Bohrung und längere Eckbrücken. Das flache Kabel passt in den 6 × 3 mm Kanal des Kabelhalters. Rot/Schwarz zeigt die Polung. |
| DC-Buchse 5,5 × 2,1 | 1 | FREI DC-Adapter (Buchse) mit Schraubterminal, gerade | Reichelt | [reichelt.de](https://www.reichelt.de/de/de/shop/produkt/standard_adapter_fuer_hohlsteckerbuchsen_gerade-157366) | 0,95 € | An die Litze geschraubt; der Dimmer-Ausgang wird hier eingesteckt (Klemmen bis 0,75 mm²). Gegenstück (Stecker mit Schraubterminal, 1,00 €, [reichelt.de](https://www.reichelt.de/de/de/shop/produkt/standard_adapter_fuer_hohlstecker_gerade-157368)) nur bei Bedarf. |
| Schrumpfschlauch | 1 | DELOCK Schrumpfschlauch-Sortiment, 50-teilig, farbig | Reichelt | [reichelt.de](https://www.reichelt.de/de/de/shop/produkt/schrumpfschlauch_sortiment_-_50-teilig_farbig_tuete-167392) | 2,30 € | |
| Kabelbinder | 1 Btl. | Kabelbinder 100 × 2,5 mm, schwarz, 100 Stück | Reichelt | [reichelt.de](https://www.reichelt.de/de/de/shop/produkt/kabelbinder_100_x_2_5_mm_schwarz_im_beutel_a_100_stueck-361852) | 1,00 € | Für die Klebesockel (siehe Befestigung). |
| Versand Reichelt | | | Reichelt | | 5,95 € | Auf der Produktseite als Versandkosten angezeigt **(Endbetrag n. v.)**. |

So wird verkabelt: Netzteil → Dimmer → DC-Buchse mit Schraubterminal → Litze 2 × 0,75 durch die Bohrung in der
Platte → Streifenanfang unten rechts (Clip oder gelötet) → vier Streifenstücke, an den Ecken mit kurzen
Litzenbrücken verbunden. Die ab Werk angelöteten DC-Kabel des Streifens kann man abschneiden.

## Befestigung

| Position | Menge | Produkt | Händler | Link | Preis ca. | Anmerkung |
|---|---|---|---|---|---|---|
| Senkkopf-Holzschrauben 4 × 20, TX20 | 1 Pck. (20 Stück) | Spax Senkkopf Universalschraube T-Star plus 4 × 20 mm, 20 Stück | OBI | [obi.de](https://www.obi.de/p/9358086/spax-senkkopf-universalschraube-t-star-plus-antrieb-4-mm-x-20-mm-20-stueck) | 3,39 € | Deckt beides ab: 8 Stück für den Rahmen (7 Drehriegel, 1 Kabelhalter) und 4 für den Aufsatzhalter. Spax T-Star plus bei Ø 4 = T20. Größere Packung: 100 Stück für 5,59 € ([obi.de](https://www.obi.de/p/6776595/)). |
| Wandschrauben | 2 (Packung 10) | Spax Senkkopf Universalschraube PZ, 4,5 × 50 mm, 10 Stück | OBI | [obi.de](https://www.obi.de/p/1867647/spax-senkkopf-universalschraube-pz-antrieb-4-5-mm-x-50-mm-10-stueck) | 3,69 € | Senkkopf Ø 4,5 hat ca. 9 mm Kopf und ca. 2,5–3 mm Kopfhöhe **(Herstellermaß n. v.)**. Das passt knapp ins Kopfloch Ø 10 mit 3 mm Tasche, der Schaft ins 5-mm-Schlüsselloch. Schraube nicht ganz eindrehen, ca. 3 mm Kopfabstand zur Wand lassen. |
| Dübel 6 mm | 2 (Packung 40) | Fischer Universaldübel UX 6 × 35 R (mit Rand), 40 Stück | OBI | [obi.de](https://www.obi.de/p/1641273/fischer-universalduebel-ux-6-x-35-r-green-mit-rand-40-st-) | 5,29 € | Geht in Vollstein, Lochstein und Gipskarton. Kleinere Packung: Fischer SX 6 × 50, 10 Stück, 3,39 € ([obi.de](https://www.obi.de/p/1967793/)). |
| Klebesockel | 1 Pck. (20 Stück) | Klebesockel 2 × 2 cm, weiß, 20 Stück | OBI | [obi.de](https://www.obi.de/p/5391008/klebesockel-2-cm-x-2-cm-weiss-20-stueck) | 2,69 € | Litze innen an den Leisten bzw. die Zuleitung hinten führen. |
| Senkkopf-Holzschrauben 4 × 40 | 20 | | | | 0,00 € | **Vorhanden**, nicht kaufen. |

## Kleben/Oberfläche

| Position | Menge | Produkt | Händler | Link | Preis ca. | Anmerkung |
|---|---|---|---|---|---|---|
| Holzleim D3 | 1 | Ponal Holzleim Wasserfest (D3), 225 g, trocknet transparent | OBI | [obi.de](https://www.obi.de/p/2503472/ponal-holzleim-wasserfest-225-g-flasche-trocknet-transparent) | 8,89 € | Für 4 Profile × 2 m Leimfugen reichen 225 g. 120 g für 4,99 € wären knapp. |
| Klarlack | 1 | Aqua Clou Holzlack transparent seidenmatt, 250 ml (wasserbasiert) | OBI | [obi.de](https://www.obi.de/p/2685907/aqua-clou-holzlack-transparent-seidenmatt-250-ml) | 11,69 € | Ein geschlossener Lackfilm ist nötig, damit das 3M-Klebeband des LED-Streifens auf der Dreikantleiste hält. Rohes Kiefernholz oder eine offenporige Lasur sind schlechter. Mindestens 2 Schichten, vor dem Aufkleben vollständig durchtrocknen lassen und mit Isopropanol entfetten. Lösemittelbasierte Alternative: Clou Holz-Siegel EL seidenmatt, 250 ml, 13,89 € ([obi.de](https://www.obi.de/p/2111433/clou-holz-siegel-el-transparent-seidenmatt-250-ml)). |
| Schleifpapier | 1 Set | LUX-TOOLS Schleifpapier-Set fein, 10-teilig | OBI | [obi.de](https://www.obi.de/p/1159003/lux-tools-schleifpapier-set-fein-10-teilig) | 9,89 € | Körnungen im Set **(n. v.)**. Sinnvoll sind 120 vor dem Lack und 240 zwischen den Schichten. |

## Optional

| Position | Menge | Produkt | Händler | Link | Preis ca. | Anmerkung |
|---|---|---|---|---|---|---|
| Kleber Kartenteile auf Platte | 2 Tuben | UHU Poly Max Montagekleber Power, transparent, 115 g (MS-Polymer) | OBI | [obi.de](https://www.obi.de/p/2848976/uhu-poly-max-montagekleber-power-transparent-tube-115-g) | 2 × 7,99 € | In `projects/world_map` ist kein Kleber festgelegt. Ein MS-Polymer bleibt elastisch und gleicht die unterschiedliche Wärmedehnung von Kunststoff und Faserplatte auf 1,2 m aus. Er haftet auf PLA, PETG und MDF/HDF. Punktweise auftragen, etwa alle 5 cm. Die Menge ist geschätzt, die Kartenfläche beträgt ca. 0,58 m². **Hinweis:** `world_map_slice.py` druckt die Karte in **Bambu PLA Matte**, nicht in PETG. Für beide Materialien passt dieser Kleber. Alternative: tesa Powerbond Indoor, 5 m × 19 mm, 12,99 € ([obi.de](https://www.obi.de/p/9916396/)). Das Klebeband ist ca. 1 mm dick und hebt die Teile entsprechend an; bei nicht ganz ebenen Druckteilen ist es weniger tolerant. |
| Toleranzausgleich Platte/Anschlag | 2 Rollen (ca. 4 m) | Wagner Softfilzrolle EH0001, weiß, 2000 × 10 × 1 mm, selbstklebend | OBI | [obi.de](https://www.obi.de/p/2191122978327/wagner-softfilzrolle-eh0001-weiss-2-000-mm-x-10-mm-x-1-mm) | 2 × 3,49 € | 10 mm breit, passt also genau auf die Anschlagleiste 10 × 10. Umfang innen ca. 2 × (1275 + 555) = 3,7 m. Achtung: 1 mm Filz drückt die Platte um 1 mm nach hinten, die Halteteile liegen dann nicht mehr ganz plan auf. Bei Bedarf nur stellenweise kleben oder `MDF_T` anpassen. |
| PETG-Filament | 1 Spule (1 kg) | Bambu Lab PETG HF | Bambu Lab EU Store | [eu.store.bambulab.com](https://eu.store.bambulab.com/de/products/petg-hf) | 12,99 € (UVP 19,99 €) | Angebotspreis; ob mit oder ohne Spule (Refill), ist **n. v.** Bedarf für 14 Teile grob geschätzt 100–150 g. |
| Lötzinn | 1 | Weller WSW SCN M1, bleifrei, Ø 1,0 mm, 100 g | Amazon.de | [amazon.de](https://www.amazon.de/dp/B09HHJJD4X) | 19,75 € | Statt oder zusätzlich zu den Clips. Auf die Lötpads des COB-Streifens zuerst Zinn vorlegen, dann die Litze auflöten und Schrumpfschlauch darüber. Günstigere No-Name-Spulen mit 100 g gibt es ab ca. 9 € **(n. v.)**. |
| Dimmer mit Wandhalter (statt PAUTIX) | 1 | Zinueen 2,4-GHz-RF-Controller, 12/24 V, bis 12 A, Touch-Fernbedienung mit Magnet-Wandhalterung, einfarbig | Amazon.de | [amazon.de](https://www.amazon.de/dp/B0GD7FGR9P) | 21,99 € | Die Fernbedienung hängt wie ein Wandschalter an der Wand. Anschluss vermutlich über Schraubklemmen, dann zusätzlich DC-Buchse und -Stecker mit Schraubterminal einplanen **(n. v.)**. |

## Gesamtkosten (grob)

| Gruppe | Summe |
|---|---|
| Holz (toom) | 55,92 € |
| Rückwand MDF 3 mm, Expresszuschnitt inkl. Versand (mit HDF weiß: 31,21 €; Bauhaus im Markt: ca. 4–6 € plus Zuschnitt) | 27,04 € |
| LED/Elektrik inkl. Reichelt-Versand | 80,52 € |
| Befestigung | 15,06 € |
| Kleben/Oberfläche | 30,47 € |
| **Pflichtpositionen** | **ca. 209 €** |
| Optional: Kleber (2 Tuben), Filz (2 Rollen), PETG | + 35,95 € |
| Optional: Lötzinn, Dimmer mit Wandhalter | + 19,75 € / + 12,00 € Mehrpreis |
| **Mit Kleber, Filz und PETG** | **ca. 245 €** |

Mit der Rückwand von Bauhaus (Abholung) statt Versand sinkt die Summe um ca. 20 €. Amazon-Versand ist nicht
eingerechnet (bei 41,97 € Bestellwert meist kostenlos, **n. v.**). OBI-Artikel sind als Marktpreise gerechnet;
ähnliche Artikel (Leim, Lack, Schrauben) hat auch toom.

## Was schon vorhanden ist

- 20 × Senkkopf-Holzschrauben 4 × 40 (Teilgewinde) für Eckwinkel und Aufhänger
- Bambu Lab P2S für die 14 Druckteile (Filament nur optional oben)
- Die Packung 4 × 20 kauft der Nutzer ohnehin für den Aufsatzhalter (4 Stück); sie deckt die 8 Stück für den Rahmen mit ab.

## Hinweis: Gehrungsschnitt am 70 mm hohen Profil

Die Gehrung wird nach dem Verleimen am ganzen Profil gesägt (40 mm breit, 70 mm tief, längste Seite 1317 mm).
Eine besondere Säge braucht man nicht, die Schnitthöhe muss aber reichen:

- **Profil steht (Rückseite auf dem Sägetisch), 45° Gehrung über den Drehteller:** Die Säge braucht **≥ 70 mm
  Schnitthöhe bei 45° Gehrung**. Viele Kappsägen mit 216-mm-Blatt schaffen das nicht: Bosch PCM 8 S laut Bosch
  65 mm bei 0° und 40 mm bei 45°; Bosch GCM 216 laut OBI 60 mm. Kapp-Zugsägen wie die Bosch GCM 18V-216 schaffen
  laut Datenblatt 70 × 190 mm bei 45°, das ist knapp.
- **Profil liegt auf der Außenseite (70 mm flach), 45° Neigung:** Dann sind nur ca. 40 mm Schnitthöhe × 70 mm
  Breite nötig. Das schaffen viele 216-mm-Kappsägen mit Neigungsfunktion; die Kapazität der konkreten Säge prüfen.
- **Ohne Kappsäge:** Feinsäge oder Japansäge mit einer Gehrungslade, die ≥ 70 mm hohe Teile aufnimmt. Oder die
  Leisten einzeln auf Gehrung schneiden (Seitenleiste 60 mm hoch) und erst danach verleimen; dann kommt es beim
  Verleimen auf genaues Ausrichten an.
- Der Zuschnittservice im Baumarkt sägt in der Regel nur gerade Plattenschnitte, keine Gehrungen an Leisten **(n. v.)**.
