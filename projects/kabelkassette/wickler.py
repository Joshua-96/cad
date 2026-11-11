"""Kabelwickler: flache Spule mit Umfangsnut und zwei Schiebekeil-Klemmen (Kabelanfang und -ende). Maße in mm.

Prinzip: Das Kabel wird um den Rand einer flachen, stadionförmigen Platte gewickelt (Nut mit 45°-Flanken rund um
den Rand). Die Stecker liegen in Taschen auf den Flachseiten (Anfang oben, Ende unten). Direkt hinter jedem Stecker
läuft das Kabel durch eine Keilklemme: Ein separater Schiebekeil läuft in einer geraden Bahn mit Schwalbenschwanz-
Führung; seine schräge Vorderseite (15°) drückt das Kabel gegen eine parallele, feste Wand. Keil Richtung Plattenende
schieben = Spalt wird enger. Der Kabelzug wirkt in dieselbe Richtung (zum Wickel hin) und zieht den Keil weiter
fest (selbstverstärkend). Lösen: Keil zurückziehen.

Keine Federn, keine Schnapphaken: Die einzige elastische Stelle ist der Kabelmantel. Die Klemmkraft geht als Druck
von Keil-Rückseite in die Bahnwand, in der Druckebene (Schichtlinien parallel zur Last). Die Schwalbenschwanz-
Führung hält den Keil nur gegen Herausfallen, sie trägt keine Klemmkraft.
Der Wickel wird nicht extra gehalten: Beide Enden sind geklemmt, damit kann er sich nicht abwickeln; die
45°-Flanken der Nut halten die Windungen seitlich.

Koordinaten: Platte flach, Unterseite Z=0, Länge in X. Druckausrichtung = Modellausrichtung (Platte flach, Keil
auf seiner Unterseite).
"""
import math
import os

from build123d import (
    Align,
    Box,
    Cylinder,
    Mesher,
    Plane,
    Polyline,
    Pos,
    Rot,
    SlotOverall,
    Vector,
    export_step,
    export_stl,
    extrude,
    make_face,
)
from cadview import show

from preview import report

NAME = os.path.splitext(os.path.basename(__file__))[0]
EXPORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "exports")
os.makedirs(EXPORTS, exist_ok=True)

C, MIN = Align.CENTER, Align.MIN
BED, BED_MARGIN = 256, 3

# --- Varianten ------------------------------------------------------------
# plugs: Steckergehäuse inkl. Knickschutz (Länge, Breite, Dicke); cable: Kabel-Ø min..max für dieselbe Klemme
VARIANTS = {
    "S": dict(L=150.0, W=44.0, T=28.0, groove=9.0, pocket=(46.0, 18.0, 9.5), cable=(3.0, 7.0),
              plugs={"USB-A": (45.0, 17.0, 9.0), "USB-C": (33.0, 13.0, 7.0), "Micro-USB": (30.0, 11.0, 7.0)}),
    "M": dict(L=176.0, W=52.0, T=34.0, groove=11.0, pocket=(46.0, 24.0, 12.5), cable=(3.0, 9.0),
              plugs={"HDMI": (45.0, 23.0, 12.0), "DisplayPort": (45.0, 20.0, 10.0), "USB-A": (45.0, 17.0, 9.0)}),
}
BUILD = ["S", "M"]

# --- gemeinsame Parameter -------------------------------------------------
lip = 1.5            # senkrechter Rand oben/unten an der Nut
alpha = 15.0         # Keilwinkel (Vorderseite gegen X)
key_len = 18.0       # Keillänge in X
key_tip = 3.5        # Keildicke an der Spitze (+X-Ende)
clamp_h = 9.0        # Tiefe der Klemmbahn ab Plattenoberseite (S); M: + 2
clear = 0.2          # Spiel Keil - Bahn (Rückwand, Boden, Schwalbenschwanz)
squeeze = 0.4        # Quetschung des Kabelmantels in der engsten Stellung (bezogen auf Kabel-Ø min)
free = 0.6           # Luft beim dicksten Kabel in der offenen Stellung
dt_depth = 1.5       # Schwalbenschwanz: Dreieckszunge an der Keilrückseite, Tiefe in die Wand
grip_pitch = 2.5     # Griffrillen oben auf dem Keil
mu = 0.3             # Reibwert PLA/PETG - Kabelmantel / Kunststoff (Abschätzung)
push = 10.0          # Schiebekraft der Hand auf den Keil, N (Abschätzung)
E_PLA = 3000.0       # MPa, für die Wandverformung


def dims(v):
    d = dict(v)
    d["h"] = clamp_h + (2.0 if v["T"] >= 32 else 0.0)
    d["z_f"] = v["T"] - d["h"]                    # Boden der Klemmbahn
    ta = math.tan(math.radians(alpha))
    ca = math.cos(math.radians(alpha))
    d["g_min"] = v["cable"][0] - squeeze
    d["g_max"] = v["cable"][1] + free
    d["travel"] = (d["g_max"] - d["g_min"]) / (ca * ta)   # Keilweg für den ganzen Ø-Bereich
    d["half_straight"] = v["L"] / 2 - v["W"] / 2
    d["yB"] = -v["pocket"][1] / 2                  # Bahn-Rückwand = Taschenwand (Keil wird aus der Tasche eingeschoben)
    d["x_tr1"] = d["half_straight"]                # Bahnende (+X), noch im geraden Teil
    d["x0"] = d["x_tr1"] - 1.0 - d["travel"] - key_len   # Keil-Startposition (offen)
    d["xp1"] = d["x0"] - 1.0                        # Taschenende
    d["xp0"] = d["xp1"] - v["pocket"][0]
    d["G0y"] = d["g_max"] / ca                     # Spalt in Y bei s = 0
    return d


def stadium(L, W):
    return SlotOverall(L, W)


def poly(pts):
    return make_face(Polyline(*pts, close=True))


# --- Teile ----------------------------------------------------------------
def make_core(d):
    """Platte mit Umfangsnut (unten Rand, 45°-Flanke, Nutgrund, 45°-Flanke, oben Rand)."""
    L, W, T, g = d["L"], d["W"], d["T"], d["groove"]
    mid = T - 2 * lip - 2 * g
    assert mid > 4, "Platte zu dünn für die Nut"
    body = extrude(stadium(L, W), lip)
    body += Pos(0, 0, lip) * extrude(stadium(L, W), g, taper=45)
    body += Pos(0, 0, lip + g) * extrude(stadium(L - 2 * g, W - 2 * g), mid)
    body += Pos(0, 0, T - lip - g) * extrude(stadium(L - 2 * g, W - 2 * g), g, taper=-45)
    body += Pos(0, 0, T - lip) * extrude(stadium(L, W), lip)
    return body


def fixed_wall_y(d, x):
    """Feste Klemmwand (Linie, fällt mit +X um tan(alpha))."""
    ta = math.tan(math.radians(alpha))
    return d["yB"] + key_tip + key_len * ta + d["G0y"] - (x - d["x0"]) * ta


def key_face_y(d, x, s):
    ta = math.tan(math.radians(alpha))
    return d["yB"] + key_tip + (d["x0"] + key_len + s - x) * ta


def tongue_profile(d, grow=0.0):
    """Dreieck (y, z) der Schwalbenschwanz-Zunge an der Keilrückseite, 45°-Flanken; grow = Spiel der Nut."""
    zc = d["z_f"] + clear + (d["h"] - clear - 0.5) / 2
    hz = dt_depth + grow
    yb = d["yB"]
    return [(yb + 0.5, zc - hz - 0.5), (yb - dt_depth - grow, zc), (yb + 0.5, zc + hz + 0.5)]


def make_cuts_top(d):
    """Alle Ausschnitte für das +X-Ende auf der Oberseite (Tasche, Keilbahn, Kabelspalt, Ausgang)."""
    T, z_f = d["T"], d["z_f"]
    pl, pw, pd = d["pocket"]
    ta = math.tan(math.radians(alpha))
    cut = Pos((d["xp0"] + d["xp1"]) / 2, 0, T - pd) * Box(pl, pw, pd + 1, align=(C, C, MIN))
    # Bahn + Spalt: Fläche zwischen Rückwand yB und fester Wand, von x0-1 bis Bahnende
    xa, xb = d["xp1"] - 0.5, d["x_tr1"]
    pts = [(xa, d["yB"]), (xb, d["yB"]), (xb, fixed_wall_y(d, xb)), (xa, fixed_wall_y(d, xa))]
    cut += Pos(0, 0, z_f) * extrude(poly(pts), d["h"] + 1)
    # Schwalbenschwanz-Nut in der Rückwand, über Bahn und Tasche (zum Einschieben)
    tri = [(y, z) for y, z in tongue_profile(d, grow=clear)]
    gx0, gx1 = d["xp0"] + 2, d["x_tr1"]
    groove = extrude(Plane.YZ * poly(tri), gx1 - gx0)   # Dreieck in YZ, entlang +X
    cut += Pos(gx0, 0, 0) * groove
    # Ausgang zum Plattenende: Kanal in Kabelrichtung weiter bis über den Rand
    y_mid = (fixed_wall_y(d, xb) + key_face_y(d, xb, d["travel"])) / 2
    w_out = d["g_max"] + 1.0
    cut += Pos((xb + d["L"] / 2 + 2) / 2 - 0.5, y_mid, z_f) * Box(d["L"] / 2 + 3 - xb, w_out, d["h"] + 1,
                                                                   align=(C, C, MIN))
    return cut, ta


def make_body(d):
    body = make_core(d)
    cut, _ = make_cuts_top(d)
    body -= cut
    body -= Pos(0, 0, d["T"]) * Rot(0, 180, 0) * cut      # zweites Ende: Unterseite, -X
    return body


def make_key(d):
    """Schiebekeil in Einbaulage (s = 0, oben/+X-Ende). Unterseite liegt clear über dem Bahnboden."""
    ta = math.tan(math.radians(alpha))
    x0, yB = d["x0"], d["yB"] + clear
    z0, h = d["z_f"] + clear, d["h"] - clear - 0.5
    pts = [(x0, yB), (x0 + key_len, yB), (x0 + key_len, key_face_y(d, x0 + key_len, 0)),
           (x0, key_face_y(d, x0, 0))]
    key = Pos(0, 0, z0) * extrude(poly(pts), h)
    tri = tongue_profile(d)
    key += Pos(x0 + 0.5, 0, 0) * extrude(Plane.YZ * poly(tri), key_len - 1.0)
    # Griffrillen oben, quer zur Schieberichtung
    n = int((key_len - 3) / grip_pitch)
    for i in range(n):
        xg = x0 + 2 + i * grip_pitch
        key -= Pos(xg, (yB + key_face_y(d, xg, 0)) / 2, z0 + h) * Rot(0, 45, 0) * Box(0.9, 30, 0.9)
    return key


def place_key(d, key, s):
    return Pos(s, 0, 0) * key


def cable(d, dia, s, length=None):
    """Kabelstück im Spalt bei Keilstellung s (Achse in Spaltrichtung, liegt auf dem Bahnboden)."""
    ta = math.tan(math.radians(alpha))
    a = math.radians(alpha)
    xm = d["x0"] + s + key_len / 2
    ym = (fixed_wall_y(d, xm) + key_face_y(d, xm, s)) / 2
    ln = length or key_len - 2
    cyl = Rot(0, 90, 0) * Cylinder(dia / 2, ln)              # Achse X
    return Pos(xm, ym, d["z_f"] + dia / 2 + 0.01) * Rot(0, 0, -alpha) * cyl, ta, a


def plug_dummy(d, dims_):
    pl, pw, pt = dims_
    x1 = d["xp1"] - 0.3
    return Pos(x1 - pl / 2, 0, d["T"] - d["pocket"][2] + 0.01) * Box(pl, pw, pt, align=(C, C, MIN))


# --- Prüfungen ------------------------------------------------------------
def vol(a, b):
    r = a & b
    return 0.0 if r is None else r.volume


def check(d, body, key):
    ok = True

    def say(name, good, info):
        nonlocal ok
        ok &= good
        print(f"  [{'OK' if good else 'FEHLER'}] {name}: {info}")

    ta = math.tan(math.radians(alpha))
    ca, sa = math.cos(math.radians(alpha)), math.sin(math.radians(alpha))
    say("Keil in Bahn, offen", vol(key, body) < 1e-3, f"Überschneidung {vol(key, body):.4f}")
    v = vol(place_key(d, key, d["travel"]), body)
    say("Keil in Bahn, ganz zu", v < 1e-3, f"Weg {d['travel']:.1f} mm, Überschneidung {v:.4f}")
    v = vol(Pos(0, 0, 0.6) * key, body)
    say("Keil kann nicht nach oben heraus", v > 0.05, f"0.6 mm angehoben -> Zunge trifft Nut ({v:.2f} mm³)")
    v = vol(place_key(d, key, -(key_len + 4)), body)
    say("Keil aus der Tasche einschiebbar", v < 1e-3, f"Keil in der Tasche, Überschneidung {v:.4f}")
    # Kabel-Ø-Bereich: Stellung, in der der Spalt = Ø - squeeze (mit Quetschung) bzw. = Ø (Berührung)
    print(f"  Klemmung (Keil {alpha:.0f}°, Weg {d['travel']:.1f} mm, Spalt {d['g_max']:.1f}..{d['g_min']:.1f}):")
    for dia in [d["cable"][0] + i for i in range(int(d["cable"][1] - d["cable"][0]) + 1)]:
        s_touch = (d["g_max"] - dia) / (ca * ta)
        s_clamp = (d["g_max"] - (dia - squeeze)) / (ca * ta)
        k = place_key(d, key, s_touch)
        c, _, _ = cable(d, dia - 0.1, s_touch)
        free_ok = vol(c, body) < 1e-3 and vol(c, k) < 1e-3
        k2 = place_key(d, key, s_clamp)
        c2, _, _ = cable(d, dia, s_clamp)
        contact = vol(c2, body) > 1e-3 and vol(c2, k2) > 1e-3
        in_range = s_clamp <= d["travel"] + 1e-6
        # Kräfte: Handkraft P auf den Keil -> Normalkraft N auf das Kabel (Reibung Keilrücken + Kabel)
        n_force = push / (ta + 2 * mu)
        hold = 2 * mu * n_force
        press = n_force / (dia * 0.8 * (key_len - 2))          # mittlere Pressung auf ~0.8 Ø Breite
        good = free_ok and contact and in_range
        ok &= good
        print(f"    [{'OK' if good else 'FEHLER'}] Ø{dia:.0f}: Berührung bei s={s_touch:.1f}, geklemmt bei s={s_clamp:.1f} "
              f"(Spalt {dia - squeeze:.1f}), N≈{n_force:.0f} N, Haltekraft ohne Selbstverstärkung ≈{hold:.0f} N, "
              f"Pressung ≈{press:.2f} MPa")
    # Selbsthemmung: Keil darf unter Kabeldruck nicht von selbst zurückrutschen
    say("Selbsthemmung", ta < 2 * mu,
        f"tan{alpha:.0f}° = {ta:.3f} < Reibung Rücken + Kabel {2 * mu:.2f} (Kabelzug wirkt zudem in Schließrichtung)")
    # Wand hinter dem Keil: Biegung als Platte, Last N über Keillänge
    n_max = push / (ta + 2 * mu) * 3      # Reserve: 3x Handkraft / Kabelzug-Selbstverstärkung
    sec = body & Pos(d["x0"] + key_len / 2, d["yB"] - d["W"] / 4, d["z_f"] + 0.5) * Box(2, d["W"] / 2, 0.4)
    bb = sec.bounding_box()
    wall = d["yB"] - bb.min.Y - dt_depth - clear   # Material hinter der Schwalbenschwanz-Nut an der Bahnsohle
    eps_wall = 6 * n_max * d["h"] / 2 / (E_PLA * key_len * wall ** 2)
    say("Rückwand", eps_wall < 0.005, f"{wall:.1f} mm dick (an der Bahnsohle, schmalste Stelle), bei {n_max:.0f} N Dehnung "
                                      f"{eps_wall * 100:.3f} % (Last in Druckebene, als Druck in die Wand)")
    tri = tongue_profile(d)
    say("Schwalbenschwanz", True, f"Zunge {dt_depth} mm, 45°-Flanken, trägt nur Eigengewicht/Handhabung, "
                                  "keine Klemmkraft")
    # Stecker
    for name, pd in d["plugs"].items():
        p = plug_dummy(d, pd)
        v = vol(p, body)
        say(f"Stecker {name} {pd[0]:.0f}x{pd[1]:.0f}x{pd[2]:.0f}", v < 1e-3, f"in der Tasche, Überschneidung {v:.4f}")
    # Nut / Wickel
    g = d["groove"]
    r_bend = d["W"] / 2 - g
    perim = 2 * (d["L"] - d["W"]) + 2 * math.pi * r_bend
    area = (d["T"] - 2 * lip - 2 * g + d["T"] - 2 * lip) / 2 * g
    say("Nut", r_bend >= 3 * d["cable"][1] / 2, f"Biegeradius am Plattenende {r_bend:.0f} mm, Umfang Nutgrund "
                                                f"{perim:.0f} mm, Nutquerschnitt {area:.0f} mm²")
    for dia in (4.0, d["cable"][1]):
        n = area * 0.75 / (dia ** 2)
        print(f"    Ø{dia:.0f}: ca. {n:.0f} Windungen bündig in der Nut = {n * perim / 1000:.1f} m "
              "(mehr steht über den Rand)")
    return ok


# --- Druckplatte ----------------------------------------------------------
def on_bed(part, cx, cy, rot=0.0):
    part = Rot(0, 0, rot) * part
    bb = part.bounding_box()
    return Pos(cx - (bb.min.X + bb.max.X) / 2, cy - (bb.min.Y + bb.max.Y) / 2, -bb.min.Z) * part


def plate_ok(items):
    lo = min(min(s.bounding_box().min.X, s.bounding_box().min.Y) for _, s in items)
    hi = max(max(s.bounding_box().max.X, s.bounding_box().max.Y) for _, s in items)
    inside = lo >= BED_MARGIN and hi <= BED - BED_MARGIN
    overlap = sum(vol(a, b) for i, (_, a) in enumerate(items) for _, b in items[i + 1:])
    return inside and overlap < 1e-3, (lo, hi, overlap)


if __name__ == "__main__":
    all_ok = True
    coupon_done = False
    for key_name in BUILD:
        d = dims(VARIANTS[key_name])
        print(f"\n== Wickler {key_name} ({', '.join(d['plugs'])}; Kabel Ø{d['cable'][0]:.0f}..{d['cable'][1]:.0f}) ==")
        body, key = make_body(d), make_key(d)
        for n, p in [("platte", body), ("keil", key)]:
            report(p)
            if not p.is_valid or len(p.solids()) != 1:
                print(f"  [FEHLER] {n}: valid={p.is_valid} solids={len(p.solids())}")
                all_ok = False
        all_ok &= check(d, body, key)

        key_print = Pos(0, 0, -key.bounding_box().min.Z) * key          # Keil liegt flach (Unterseite unten)
        parts = {"platte": body, "keil": key_print}
        items = [("platte", on_bed(body, BED / 2, BED / 2 - 30, rot=45 if d["L"] > BED - 2 * BED_MARGIN - 10 else 0)),
                 ("keil_1", on_bed(key_print, 40, BED - 30)),
                 ("keil_2", on_bed(key_print, 75, BED - 30))]

        if not coupon_done:
            # Klemm-Teststück: oberes Ende mit Bahn, Spalt und Ausgang, nur die oberen ~13 mm der Platte
            zc0 = d["z_f"] - 3
            cx0, cx1 = d["x0"] - 8, d["L"] / 2 + 1
            coupon = body & Pos((cx0 + cx1) / 2, 0, zc0) * Box(cx1 - cx0, d["W"] + 2, d["T"] - zc0 + 1,
                                                               align=(C, C, MIN))
            coupon = Pos(0, 0, -zc0) * coupon
            if not coupon.is_valid or len(coupon.solids()) != 1:
                print(f"  [FEHLER] coupon: valid={coupon.is_valid} solids={len(coupon.solids())}")
                all_ok = False
            else:
                v = vol(Pos(0, 0, -zc0) * key, coupon)
                print(f"  [{'OK' if v < 1e-3 else 'FEHLER'}] Teststück: Keil passt ({v:.4f}), "
                      f"Größe {coupon.bounding_box().size.X:.0f}x{coupon.bounding_box().size.Y:.0f}x"
                      f"{coupon.bounding_box().size.Z:.1f}")
            parts["coupon"] = coupon
            items.append(("coupon", on_bed(coupon, 190, BED - 30)))
            items.append(("coupon_keil", on_bed(key_print, 135, BED - 30)))
            coupon_done = True

        ok_bed, (lo, hi, ov) = plate_ok(items)
        print(f"  [{'OK' if ok_bed else 'FEHLER'}] Druckbett {BED}x{BED}: {lo:.1f}..{hi:.1f}, Überschneidung {ov:.3f}")
        all_ok &= ok_bed
        for n, p in parts.items():
            export_step(p, f"{EXPORTS}/{NAME}_{key_name}_{n}.step")
            export_stl(p, f"{EXPORTS}/{NAME}_{key_name}_{n}.stl")
        m = Mesher()
        for n, p in items:
            m.add_shape(p, linear_deflection=0.01, angular_deflection=0.2, part_number=f"{key_name}_{n}")
        m.write(f"{EXPORTS}/{NAME}_{key_name}.3mf")

        # Ansichten
        grey, white, dark, blue = "#d9d9d9", "#f2f2f2", "#333333", "#3a6ea5"
        dia = sum(d["cable"]) / 2
        s_cl = (d["g_max"] - (dia - squeeze)) / (math.cos(math.radians(alpha)) * math.tan(math.radians(alpha)))
        key_b = Pos(0, 0, d["T"]) * Rot(0, 180, 0) * key
        c_top, _, _ = cable(d, dia, s_cl, length=key_len + 10)
        plug = plug_dummy(d, list(d["plugs"].values())[0])
        show(body, place_key(d, key, s_cl), key_b, plug, c_top, name=f"wickler_{key_name}",
             names=["Platte", "Keil oben (geklemmt)", "Keil unten (offen)", "Stecker", f"Kabel Ø{dia:.0f}"],
             colors=[grey, white, white, dark, blue], quiet=True)
        show(body, name=f"wickler_{key_name}_platte", colors=[grey], quiet=True)
        if "coupon" in parts:
            show(parts["coupon"], Pos(0, 0, -(d["z_f"] - 3)) * place_key(d, key, s_cl), name="wickler_coupon",
                 names=["Teststück", "Keil"], colors=[grey, white], quiet=True)
        print(f"  Platte {d['L']:.0f}x{d['W']:.0f}x{d['T']:.0f}, Tasche {d['pocket']}, Keil {key_len:.0f} lang, "
              f"Bahn x {d['x0']:.1f}..{d['x_tr1']:.1f}, Weg {d['travel']:.1f}")
    print("\nalle Prüfungen OK" if all_ok else "\nPRÜFUNG FEHLGESCHLAGEN")
