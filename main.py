#!/usr/bin/env python3
"""Loaf Achieved - a flour-dusted robot's first sourdough.

Pure Python standard library illustration. No Pillow, no numpy, no
third-party modules, no network, no external fonts or assets.

The scene is rasterized by hand into an RGB buffer at 2x supersampling
(2048x2048), box-downscaled to exactly 1024x1024, and encoded as PNG
with zlib + struct.

Usage:
    python3 main.py [output_path] [thumb_path]
    output_path defaults to /output/entry.png
    thumb_path, if given, also receives a 128x128 thumbnail PNG.
"""
import math
import os
import random
import struct
import sys
import zlib

SS = 2                    # supersample factor
SIZE = 1024               # final image edge
N = SIZE * SS             # raster buffer edge (2048)
rng = random.Random(20261216)


# --------------------------------------------------------------------------
# Canvas: an RGB bytearray plus scanline raster primitives.
# All drawing coordinates are in final-image space (1024x1024) and are
# scaled by SS internally. Colors are (r, g, b) tuples, alpha is 0..255.
# A "clip" is a list with one entry per buffer row; each entry is a list
# of (x0, x1) half-open pixel spans in buffer coordinates, or None.
# --------------------------------------------------------------------------

_blend_tables = {}


def _blend_table(src, alpha):
    """Table mapping dst byte -> src composited over dst at alpha."""
    key = (src, alpha)
    tab = _blend_tables.get(key)
    if tab is None:
        inv = 255 - alpha
        tab = bytes((src * alpha + v * inv + 127) // 255 for v in range(256))
        _blend_tables[key] = tab
    return tab


class Canvas:
    def __init__(self):
        self.buf = bytearray(N * N * 3)

    # -- low level span fill ------------------------------------------------
    def _span(self, y, x0, x1, color, alpha):
        """Fill buffer row y, pixels [x0, x1), with color at alpha."""
        if x1 <= x0 or alpha <= 0:
            return
        if x0 < 0:
            x0 = 0
        if x1 > N:
            x1 = N
        if x1 <= x0:
            return
        base = (y * N + x0) * 3
        end = base + (x1 - x0) * 3
        buf = self.buf
        if alpha >= 255:
            buf[base:end] = bytes(color) * (x1 - x0)
            return
        seg = buf[base:end]
        seg[0::3] = seg[0::3].translate(_blend_table(color[0], alpha))
        seg[1::3] = seg[1::3].translate(_blend_table(color[1], alpha))
        seg[2::3] = seg[2::3].translate(_blend_table(color[2], alpha))
        buf[base:end] = seg

    def span(self, y, x0, x1, color, alpha=255, clip=None):
        if clip is None:
            self._span(y, x0, x1, color, alpha)
            return
        spans = clip[y]
        if not spans:
            return
        for cx0, cx1 in spans:
            a = x0 if x0 > cx0 else cx0
            b = x1 if x1 < cx1 else cx1
            if b > a:
                self._span(y, a, b, color, alpha)

    # -- shapes -------------------------------------------------------------
    def fill_rect(self, x0, y0, x1, y1, color, alpha=255, clip=None):
        ya, yb = int(round(y0 * SS)), int(round(y1 * SS))
        xa, xb = int(round(x0 * SS)), int(round(x1 * SS))
        for y in range(max(0, ya), min(N, yb)):
            self.span(y, xa, xb, color, alpha, clip)

    def polygon_rows(self, points):
        """Yield (y, [(x0, x1), ...]) scanline spans for a polygon."""
        pts = [(x * SS, y * SS) for x, y in points]
        edges = []
        count = len(pts)
        for i in range(count):
            x0, y0 = pts[i]
            x1, y1 = pts[(i + 1) % count]
            if y0 == y1:
                continue
            if y0 > y1:
                x0, y0, x1, y1 = x1, y1, x0, y0
            start = int(math.ceil(y0 - 0.5))
            stop = int(math.ceil(y1 - 0.5))      # exclusive
            if stop <= start:
                continue
            edges.append((start, stop, x0, y0, (x1 - x0) / (y1 - y0)))
        if not edges:
            return
        edges.sort(key=lambda e: e[0])
        active = []
        idx = 0
        y = edges[0][0]
        last = max(e[1] for e in edges)
        while y < last:
            while idx < len(edges) and edges[idx][0] <= y:
                active.append(edges[idx])
                idx += 1
            active = [e for e in active if e[1] > y]
            if active and 0 <= y < N:
                yc = y + 0.5
                xs = sorted(e[2] + (yc - e[3]) * e[4] for e in active)
                spans = []
                for i in range(0, len(xs) - 1, 2):
                    xa = int(math.ceil(xs[i] - 0.5))
                    xb = int(math.ceil(xs[i + 1] - 0.5))
                    if xb > xa:
                        spans.append((xa, xb))
                if spans:
                    yield y, spans
            y += 1

    def fill_polygon(self, points, color, alpha=255, clip=None):
        for y, spans in self.polygon_rows(points):
            for x0, x1 in spans:
                self.span(y, x0, x1, color, alpha, clip)

    def polygon_clip(self, points):
        clip = [None] * N
        for y, spans in self.polygon_rows(points):
            clip[y] = spans
        return clip

    def ellipse_rows(self, cx, cy, rx, ry):
        cx, cy, rx, ry = cx * SS, cy * SS, rx * SS, ry * SS
        ya = max(0, int(math.ceil(cy - ry - 0.5)))
        yb = min(N - 1, int(math.floor(cy + ry - 0.5)))
        for y in range(ya, yb + 1):
            dy = (y + 0.5 - cy) / ry
            if dy <= -1.0 or dy >= 1.0:
                continue
            dx = rx * math.sqrt(1.0 - dy * dy)
            xa = int(math.ceil(cx - dx - 0.5))
            xb = int(math.ceil(cx + dx - 0.5))
            if xb > xa:
                yield y, xa, xb

    def fill_ellipse(self, cx, cy, rx, ry, color, alpha=255, clip=None):
        for y, xa, xb in self.ellipse_rows(cx, cy, rx, ry):
            self.span(y, xa, xb, color, alpha, clip)

    def ellipse_clip(self, cx, cy, rx, ry):
        clip = [None] * N
        for y, xa, xb in self.ellipse_rows(cx, cy, rx, ry):
            clip[y] = [(xa, xb)]
        return clip

    def soft_ellipse(self, cx, cy, rx, ry, color, alpha, blur, clip=None):
        """Ellipse with a smoothstep alpha falloff of width ~2*blur.

        Drawn as nested bands from the faint rim inward; each band adds
        the incremental alpha needed to reach the profile value there.
        """
        if alpha <= 0:
            return
        # A heavily blurred small blob never reaches full alpha.
        peak = alpha * min(1.0, (min(rx, ry) + 0.6 * blur) / (min(rx, ry) + blur))
        b = blur / max(1.0, (rx + ry) * 0.5)     # falloff in normalized q
        q_out = 1.0 + b
        bands = 48 if max(rx, ry) > 200 else 32 if max(rx, ry) > 60 else 16 if max(rx, ry) > 25 else 9
        # Profile value (fraction of peak) at each band's mid-q, rim first.
        targets = []
        for i in range(bands):
            q_mid = q_out - (i + 0.5) * (q_out - max(0.0, 1.0 - b)) / bands
            t = (q_out - q_mid) / (2.0 * b) if b > 0 else 1.0
            t = min(1.0, max(0.0, t))
            targets.append(t * t * (3.0 - 2.0 * t))
        # Convert cumulative targets to per-band incremental alphas.
        increments = []
        covered = 0.0
        for t in targets:
            want = peak / 255.0 * t
            if want <= covered:
                increments.append(0)
            else:
                increments.append(int(round(255.0 * (want - covered) / (1.0 - covered))))
                covered = want
        # Rasterize rows; per row walk bands rim -> core.
        cxb, cyb = cx * SS, cy * SS
        rxb, ryb = rx * SS, ry * SS
        ya = max(0, int(math.ceil(cyb - ryb * q_out - 0.5)))
        yb = min(N - 1, int(math.floor(cyb + ryb * q_out - 0.5)))
        q_core = max(0.0, 1.0 - b)
        for y in range(ya, yb + 1):
            dy = (y + 0.5 - cyb) / ryb
            if abs(dy) >= q_out:
                continue
            for i in range(bands):
                a = increments[i]
                if a <= 0:
                    continue
                q = q_out - i * (q_out - q_core) / bands
                if abs(dy) >= q:
                    continue
                dx = rxb * math.sqrt(q * q - dy * dy)
                xa = int(math.ceil(cxb - dx - 0.5))
                xb = int(math.ceil(cxb + dx - 0.5))
                self.span(y, xa, xb, color, a, clip)

    def thick_line(self, points, width, color, alpha=255, clip=None):
        """Polyline with round joints and caps, via segment quads + discs."""
        r = width * 0.5
        for i in range(len(points) - 1):
            (x0, y0), (x1, y1) = points[i], points[i + 1]
            dx, dy = x1 - x0, y1 - y0
            length = math.hypot(dx, dy)
            if length < 1e-9:
                continue
            nx, ny = -dy / length * r, dx / length * r
            self.fill_polygon(
                [(x0 + nx, y0 + ny), (x1 + nx, y1 + ny),
                 (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)],
                color, alpha, clip)
        for x, y in points:
            self.fill_ellipse(x, y, r, r, color, alpha, clip)

    def capsule(self, a, b, width, color, alpha=255, clip=None):
        self.thick_line([a, b], width, color, alpha, clip)

    def arc(self, cx, cy, rx, ry, start, end, width, color, alpha=255, clip=None):
        """Arc in PIL convention: degrees, 0 at 3 o'clock, clockwise."""
        sweep = end - start
        steps = max(8, int(abs(sweep) / 4))
        pts = []
        for i in range(steps + 1):
            ang = math.radians(start + sweep * i / steps)
            pts.append((cx + rx * math.cos(ang), cy + ry * math.sin(ang)))
        self.thick_line(pts, width, color, alpha, clip)

    def ellipse_outline(self, cx, cy, rx, ry, width, color, alpha=255, clip=None):
        self.arc(cx, cy, rx, ry, 0, 360, width, color, alpha, clip)

    def rounded_rect(self, x0, y0, x1, y1, radius, color, alpha=255, clip=None):
        pts = []
        corners = [(x1 - radius, y0 + radius, -90), (x1 - radius, y1 - radius, 0),
                   (x0 + radius, y1 - radius, 90), (x0 + radius, y0 + radius, 180)]
        for ccx, ccy, start in corners:
            for i in range(9):
                ang = math.radians(start + 90 * i / 8)
                pts.append((ccx + radius * math.cos(ang), ccy + radius * math.sin(ang)))
        self.fill_polygon(pts, color, alpha, clip)
        return pts

    def rounded_rect_outline(self, x0, y0, x1, y1, radius, width, color,
                             alpha=255, clip=None):
        pts = []
        corners = [(x1 - radius, y0 + radius, -90), (x1 - radius, y1 - radius, 0),
                   (x0 + radius, y1 - radius, 90), (x0 + radius, y0 + radius, 180)]
        for ccx, ccy, start in corners:
            for i in range(9):
                ang = math.radians(start + 90 * i / 8)
                pts.append((ccx + radius * math.cos(ang), ccy + radius * math.sin(ang)))
        pts.append(pts[0])
        self.thick_line(pts, width, color, alpha, clip)


# --------------------------------------------------------------------------
# Curve helpers (final-image coordinates)
# --------------------------------------------------------------------------

def bez(p0, p1, p2, p3, n=36):
    out = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        out.append((
            u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
            u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1],
        ))
    return out


def curve_chain(segments):
    out = []
    for seg in segments:
        part = bez(*seg)
        out.extend(part[1:] if out else part)
    return out


# --------------------------------------------------------------------------
# Palette
# --------------------------------------------------------------------------
TEAL_D = (13, 92, 102)
TEAL = (20, 140, 148)
TEAL_L = (74, 196, 192)
CREAM = (255, 240, 214)
CREAM_SH = (244, 214, 172)
CRUST_D = (146, 78, 30)
CRUST = (196, 116, 44)
CRUST_L = (238, 172, 92)
DOUGH = (255, 231, 190)
RED = (214, 58, 62)
INK = (62, 36, 28)
FLOUR = (255, 250, 240)


# --------------------------------------------------------------------------
# Scene
# --------------------------------------------------------------------------

def background(cv):
    top, mid, bot = (104, 58, 58), (168, 98, 64), (116, 64, 44)
    for y in range(N):
        t = y / N
        if t < 0.62:
            k = t / 0.62
            c = tuple(int(top[i] + (mid[i] - top[i]) * k) for i in range(3))
        else:
            k = (t - 0.62) / 0.38
            c = tuple(int(mid[i] + (bot[i] - mid[i]) * k) for i in range(3))
        cv._span(y, 0, N, c, 255)

    # warm halo behind the hero
    cv.soft_ellipse(500, 470, 480, 440, (255, 204, 132), 150, 90)
    cv.soft_ellipse(500, 430, 330, 300, (255, 230, 172), 140, 70)

    # arched window, left, evening glow
    win = [(58, 470), (58, 190)] + bez((58, 190), (58, 92), (120, 58), (196, 58)) \
        + bez((196, 58), (272, 58), (334, 92), (334, 190)) + [(334, 470)]
    cv.fill_polygon(win, (66, 40, 44))
    inner = [(78, 452), (78, 196)] + bez((78, 196), (78, 112), (128, 80), (196, 80)) \
        + bez((196, 80), (264, 80), (314, 112), (314, 196)) + [(314, 452)]
    cv.fill_polygon(inner, (255, 216, 146))
    cv.soft_ellipse(196, 250, 120, 150, (255, 240, 200), 150, 40,
                    clip=cv.polygon_clip(inner))
    cv.fill_ellipse(162, 178, 50, 50, (255, 246, 214))          # moon-ish sun
    cv.thick_line([(196, 80), (196, 452)], 13, (66, 40, 44))
    cv.thick_line([(78, 300), (314, 300)], 13, (66, 40, 44))
    cv.rounded_rect(46, 452, 346, 484, 10, (84, 48, 42))
    # little plant on the sill
    cv.fill_polygon([(272, 452), (282, 418), (316, 418), (326, 452)], (176, 84, 58))
    for dx, dy, r in [(-16, -34, 17), (4, -46, 20), (24, -32, 16)]:
        cv.fill_ellipse(299 + dx, 418 + dy, r, r, (86, 150, 96))

    # floor
    cv.fill_rect(0, 872, 1024, 1024, (104, 58, 40))
    cv.soft_ellipse(500, 900, 520, 90, (255, 190, 120), 70, 50)
    cv.thick_line([(0, 872), (1024, 872)], 6, (70, 40, 34))
    for x in (60, 300, 540, 780, 980):
        cv.thick_line([(x, 872), (x - 70, 1024)], 5, (84, 46, 34))
    cv.thick_line([(0, 952), (1024, 952)], 4, (84, 46, 34), alpha=140)

    # floating flour motes
    for _ in range(48):
        x, y = rng.uniform(20, 1004), rng.uniform(30, 860)
        r = rng.uniform(2, 9)
        cv.soft_ellipse(x, y, r, r, (255, 236, 205), rng.randint(30, 95), 2)


def flour_sack(cv):
    cv.soft_ellipse(180, 970, 200, 34, (255, 246, 230), 225, 12)
    cv.soft_ellipse(330, 984, 110, 24, (255, 246, 230), 205, 8)
    body = curve_chain([
        ((66, 962), (52, 880), (66, 818), (104, 796)),
        ((104, 796), (150, 776), (212, 780), (238, 812)),
        ((238, 812), (262, 856), (258, 922), (240, 962)),
        ((240, 962), (180, 976), (104, 976), (66, 962)),
    ])
    cv.fill_polygon(body, (204, 164, 114))
    clip = cv.polygon_clip(body)
    cv.soft_ellipse(115, 850, 85, 90, (236, 204, 154), 150, 26, clip=clip)
    cv.soft_ellipse(225, 945, 75, 65, (150, 108, 68), 150, 24, clip=clip)
    cv.thick_line(body + [body[0]], 6, (140, 98, 60))
    # rolled cuff with flour heaped above the rim
    cv.fill_ellipse(170, 794, 82, 32, (176, 132, 86))
    cv.fill_ellipse(170, 794, 66, 22, (122, 86, 54))
    for cx, cy, r in [(170, 770, 42), (128, 788, 30), (212, 788, 30), (170, 748, 28)]:
        cv.fill_ellipse(cx, cy, r, r * 0.78, (255, 248, 234))
    cv.soft_ellipse(170, 776, 70, 34, (255, 250, 240), 130, 14)
    cv.soft_ellipse(226, 872, 28, 70, (255, 248, 238), 130, 18)
    # wheat stamp
    cx, cy = 150, 896
    cv.thick_line([(cx, cy - 40), (cx, cy + 44)], 6, (146, 104, 64))
    for i in range(3):
        yy = cy - 28 + i * 25
        cv.thick_line([(cx, yy + 15), (cx - 27, yy - 13)], 6, (146, 104, 64))
        cv.thick_line([(cx, yy + 15), (cx + 27, yy - 13)], 6, (146, 104, 64))


def robot_body(cv):
    cv.soft_ellipse(492, 972, 300, 40, (40, 20, 22), 150, 18)

    # round teal body
    cv.fill_ellipse(496, 806, 228, 166, TEAL)
    clip = cv.ellipse_clip(496, 806, 228, 166)
    cv.soft_ellipse(400, 750, 160, 150, TEAL_L, 130, 40, clip=clip)
    cv.soft_ellipse(650, 885, 130, 125, TEAL_D, 170, 36, clip=clip)
    cv.ellipse_outline(496, 806, 228, 166, 8, TEAL_D)
    cv.arc(496, 806, 222, 160, -58, 38, 16, (150, 240, 228), alpha=90)
    cv.arc(496, 806, 222, 160, -58, 38, 8, (150, 240, 228), alpha=150)

    # apron
    apron = curve_chain([
        ((392, 706), (388, 800), (372, 884), (352, 946)),
        ((352, 946), (430, 966), (566, 966), (642, 946)),
        ((642, 946), (622, 884), (606, 800), (602, 706)),
        ((602, 706), (540, 686), (454, 686), (392, 706)),
    ])
    cv.fill_polygon(apron, (255, 246, 228))
    aclip = cv.polygon_clip(apron)
    cv.soft_ellipse(585, 900, 115, 100, (238, 216, 184), 170, 30, clip=aclip)
    cv.capsule((408, 712), (428, 652), 26, (255, 246, 228))
    cv.capsule((586, 712), (566, 652), 26, (255, 246, 228))
    cv.rounded_rect_outline(472, 852, 572, 922, 14, 6, (222, 196, 160))
    cv.thick_line([(472, 878), (572, 878)], 5, (222, 196, 160))
    # flour handprint on the apron + smears
    hx, hy = 408, 842
    cv.fill_ellipse(hx, hy + 8, 24, 22, (255, 255, 250), alpha=235)
    for dx, dy in [(-30, -34), (-11, -46), (9, -48), (28, -38), (40, -8)]:
        cv.capsule((hx + dx * 0.55, hy - 8), (hx + dx, hy + dy + 12), 15,
                   (255, 255, 250), alpha=235)
    cv.soft_ellipse(566, 772, 52, 30, (255, 255, 250), 170, 10)
    cv.soft_ellipse(404, 916, 44, 22, (255, 255, 250), 170, 9)

    # red shoes, toes out
    for cx, flip in [(316, -1), (680, 1)]:
        shoe = curve_chain([
            ((cx - 62 * flip, 960), (cx - 68 * flip, 916), (cx - 28 * flip, 896), (cx + 8 * flip, 900)),
            ((cx + 8 * flip, 900), (cx + 64 * flip, 906), (cx + 98 * flip, 932), (cx + 92 * flip, 958)),
            ((cx + 88 * flip, 956), (cx + 40 * flip, 968), (cx - 40 * flip, 968), (cx - 66 * flip, 958)),
        ])
        cv.fill_polygon(shoe, RED)
        cv.fill_ellipse(cx + 18 * flip, 933, 30, 11, (244, 128, 124), alpha=200)
        cv.thick_line([(cx - 58 * flip, 958), (cx + 88 * flip, 958)], 7, (140, 32, 40))

    # red bow tie at the neck
    cv.fill_polygon([(496, 778), (436, 752), (436, 806)], RED)
    cv.fill_polygon([(496, 778), (556, 752), (556, 806)], (196, 44, 52))
    cv.fill_ellipse(496, 778, 15, 17, (232, 84, 84))


def arms(cv):
    for a, b, w in [((330, 740), (206, 580), 84), ((206, 580), (248, 404), 78),
                    ((664, 740), (792, 596), 84), ((792, 596), (676, 470), 78)]:
        cv.capsule(a, b, w, TEAL_D)
    cv.capsule((330, 740), (206, 580), 70, TEAL)
    cv.capsule((206, 580), (248, 404), 64, TEAL)
    cv.capsule((664, 740), (792, 596), 70, TEAL)
    cv.capsule((792, 596), (676, 470), 64, TEAL)
    cv.capsule((198, 552), (234, 424), 26, TEAL_L, alpha=80)
    cv.capsule((198, 552), (234, 424), 14, TEAL_L, alpha=110)
    cv.capsule((776, 570), (684, 486), 26, TEAL_L, alpha=80)
    cv.capsule((776, 570), (684, 486), 14, TEAL_L, alpha=110)
    cv.soft_ellipse(232, 486, 34, 52, FLOUR, 160, 12)
    cv.soft_ellipse(716, 532, 32, 48, FLOUR, 160, 12)


def hands_over_board(cv):
    for cx, cy in [(248, 386), (676, 462)]:
        cv.fill_ellipse(cx, cy + 28, 44, 34, TEAL)
        cv.fill_ellipse(cx, cy + 48, 30, 14, TEAL_D, alpha=110)
        for dx in (-30, 0, 30):
            cv.capsule((cx + dx, cy + 22), (cx + dx, cy - 12), 27, TEAL)
            cv.fill_ellipse(cx + dx, cy - 15, 13, 12, TEAL_L)
        cv.soft_ellipse(cx, cy - 14, 40, 15, FLOUR, 190, 7)


def head(cv):
    cx, cy, rx, ry = 496, 552, 238, 208
    for ex in (cx - rx - 6, cx + rx + 6):
        cv.fill_ellipse(ex, cy, 34, 44, TEAL_D)
        cv.fill_ellipse(ex, cy, 17, 24, TEAL_L)
    # helmet dome
    cv.fill_ellipse(cx, cy, rx, ry, TEAL)
    clip = cv.ellipse_clip(cx, cy, rx, ry)
    cv.soft_ellipse(cx - 88, cy - 70, 150, 140, TEAL_L, 150, 42, clip=clip)
    cv.soft_ellipse(cx + 135, cy + 110, 125, 135, TEAL_D, 160, 40, clip=clip)
    cv.arc(cx, cy, rx - 8, ry - 8, -96, -18, 18, (170, 245, 235), alpha=90)
    cv.arc(cx, cy, rx - 8, ry - 8, -96, -18, 9, (170, 245, 235), alpha=170)

    # cream face plate
    fx, fy, frx, fry = cx, cy + 46, 196, 152
    cv.fill_ellipse(fx, fy, frx, fry, CREAM)
    fclip = cv.ellipse_clip(fx, fy, frx, fry)
    cv.soft_ellipse(fx, fy + 105, frx, 95, CREAM_SH, 105, 34, clip=fclip)
    cv.soft_ellipse(fx - 65, fy - 90, 105, 80, (255, 252, 244), 170, 36, clip=fclip)
    cv.ellipse_outline(fx, fy, frx, fry, 7, (16, 96, 104))

    # big glowing left eye, pupil high (gazing up at the loaf)
    ex, ey = fx - 82, fy - 18
    cv.soft_ellipse(ex, ey, 62, 72, (255, 190, 90), 120, 18)
    cv.fill_ellipse(ex, ey, 46, 58, (255, 255, 252))
    cv.fill_ellipse(ex + 3, ey - 13, 37, 43, (244, 156, 44))
    cv.fill_ellipse(ex + 4, ey - 19, 24, 31, (120, 58, 22))
    cv.fill_ellipse(ex + 4, ey - 23, 16, 21, (46, 26, 20))
    cv.fill_ellipse(ex + 12, ey - 36, 10, 10, (255, 255, 255))
    cv.fill_ellipse(ex - 12, ey - 16, 6, 6, (255, 240, 210))
    cv.arc(ex, ey - 4, 48, 60, 185, 345, 11, INK)
    # proud squinting right eye
    ex2, ey2 = fx + 96, fy - 26
    cv.arc(ex2, ey2 + 16, 44, 40, 195, 345, 13, INK)
    cv.capsule((ex2 + 40, ey2 - 6), (ex2 + 56, ey2 - 20), 10, INK)
    # raised hopeful brows
    cv.arc(fx - 84, fy - 78, 52, 34, 200, 330, 12, (96, 54, 36))
    cv.arc(fx + 98, fy - 84, 48, 32, 210, 335, 12, (96, 54, 36))
    # tiny nose
    cv.fill_ellipse(fx + 11, fy + 34, 9, 8, (232, 164, 120))
    # small proud open smirk with tongue
    mouth = [(fx + 14, fy + 69)]
    for i in range(25):
        ang = math.radians(8 + (172 - 8) * i / 24)
        mouth.append((fx + 14 + 38 * math.cos(ang), fy + 69 + 35 * math.sin(ang)))
    cv.fill_polygon(mouth, (146, 60, 54))
    cv.fill_ellipse(fx + 15, fy + 87, 23, 13, (246, 134, 130))
    cv.arc(fx + 14, fy + 68, 40, 36, 8, 172, 10, INK)
    # blush
    cv.soft_ellipse(fx - 128, fy + 52, 42, 24, (250, 140, 130), 165, 14)
    cv.soft_ellipse(fx + 140, fy + 44, 42, 24, (250, 140, 130), 165, 14)

    # flour dusted over helmet and face
    for px, py, pr, pa in [(cx - 150, cy - 150, 52, 150), (cx - 40, cy - 186, 62, 165),
                           (cx + 90, cy - 160, 48, 145), (cx + 168, cy - 96, 38, 130)]:
        cv.soft_ellipse(px, py, pr, pr * 0.62, FLOUR, pa, 13)
    for px, py, pr in [(fx - 156, fy - 52, 26), (fx + 162, fy + 78, 24),
                       (fx - 30, fy + 124, 30)]:
        cv.soft_ellipse(px, py, pr, pr * 0.7, (255, 255, 252), 150, 10)
    cv.soft_ellipse(fx - 66, fy - 130, 70, 20, (255, 255, 252), 150, 7)
    cv.soft_ellipse(fx + 96, fy - 116, 44, 16, (255, 255, 252), 130, 7)


def board_and_loaf(cv):
    top = [(84, 330), (856, 448), (856, 476), (84, 358)]
    front = [(84, 358), (856, 476), (856, 524), (84, 406)]
    cv.soft_ellipse(470, 452, 380, 34, (46, 24, 26), 62, 24)
    cv.fill_polygon(front, (150, 96, 56))
    cv.fill_polygon(top, (196, 140, 84))
    for t in (0.25, 0.55, 0.85):
        y0 = 358 + (406 - 358) * t
        y1 = 476 + (524 - 476) * t
        cv.thick_line([(92, y0), (848, y1)], 4, (124, 76, 42), alpha=170)
    for gx in (220, 470, 700):
        gy = 378 + (gx - 84) * (118 / 772)
        cv.ellipse_outline(gx, gy, 16, 6, 4, (124, 76, 42), alpha=200)
    cv.thick_line([(84, 358), (856, 476)], 7, (238, 192, 128))

    # the loaf: one mass, right end melted over the board edge
    loaf = curve_chain([
        ((142, 344), (118, 252), (192, 166), (330, 130)),
        ((330, 130), (506, 84), (716, 98), (818, 172)),
        ((818, 172), (894, 228), (922, 330), (902, 436)),
        ((902, 436), (930, 516), (916, 616), (852, 672)),
        ((852, 672), (800, 714), (716, 700), (700, 624)),
        ((700, 624), (688, 552), (708, 496), (744, 462)),
        ((744, 462), (700, 442), (600, 424), (470, 406)),
        ((470, 406), (320, 388), (210, 368), (168, 360)),
        ((168, 360), (150, 356), (144, 352), (142, 344)),
    ])
    cv.soft_ellipse(460, 392, 320, 28, (90, 48, 24), 130, 14)
    cv.fill_polygon(loaf, CRUST)
    clip = cv.polygon_clip(loaf)
    cv.soft_ellipse(410, 185, 290, 145, CRUST_L, 165, 46, clip=clip)
    cv.soft_ellipse(630, 515, 330, 185, CRUST_D, 175, 44, clip=clip)
    cv.soft_ellipse(830, 575, 130, 145, (120, 60, 26), 150, 36, clip=clip)
    cv.soft_ellipse(445, 168, 195, 72, (255, 224, 168), 130, 30, clip=clip)
    # rim light along the dome
    rim = bez((196, 216), (330, 128), (560, 100), (740, 140))
    cv.thick_line(rim, 18, (255, 232, 180), alpha=55)
    cv.thick_line(rim, 9, (255, 232, 180), alpha=130)
    cv.thick_line(loaf + [loaf[0]], 7, (110, 56, 24))

    # scoring slashes: pale dough bursting through
    for (x0, y0, x1, y1, lift) in [(262, 262, 548, 192, 40), (322, 328, 632, 264, 36),
                                   (598, 208, 786, 258, 26)]:
        slash = curve_chain([
            ((x0, y0), ((x0 + x1) / 2, min(y0, y1) - lift), (x1 - 60, y1 - lift * 0.5), (x1, y1)),
            ((x1, y1), (x1 - 70, y1 + 18), ((x0 + x1) / 2, max(y0, y1) - lift * 0.42), (x0, y0)),
        ])
        cv.fill_polygon(slash, DOUGH)
        sclip = cv.polygon_clip(slash)
        cv.soft_ellipse((x0 + x1) / 2, min(y0, y1) - 40, (x1 - x0) / 2, 50,
                        (255, 248, 230), 200, 16, clip=sclip)
        cv.thick_line(bez((x0 + 14, y0 - 8), ((x0 + x1) / 2, min(y0, y1) - lift - 4),
                          (x1 - 70, y1 - lift * 0.5 - 6), (x1 - 8, y1 - 6)),
                      7, (122, 64, 28))

    cv.soft_ellipse(772, 520, 28, 76, (255, 222, 172), 54, 32, clip=clip)
    for px, py, pr in [(330, 168, 54), (520, 140, 62), (690, 176, 44), (220, 240, 36)]:
        cv.soft_ellipse(px, py, pr, pr * 0.5, (255, 248, 236), 105, 14, clip=clip)
    for _ in range(38):
        px, py = rng.uniform(180, 880), rng.uniform(120, 420)
        r = rng.uniform(2.5, 8)
        cv.soft_ellipse(px, py, r, r, (255, 240, 214), rng.randint(70, 170), 2,
                        clip=clip)

    # steam curls (layered strokes stand in for a blur)
    for sx, ph in [(330, 0), (500, 26), (660, -14)]:
        path = []
        for i in range(41):
            t = i / 40
            path.append((sx + math.sin(t * 5.2 + ph) * 20 * (0.4 + t), 118 - t * 96))
        cv.thick_line(path, 17, (255, 250, 242), alpha=30)
        cv.thick_line(path, 11, (255, 250, 242), alpha=52)
        cv.thick_line(path, 6, (255, 250, 242), alpha=105)

    # crumbs tumbling from the sagging tip
    for cx, cy, r in [(806, 738, 13), (766, 770, 10), (838, 782, 8),
                      (792, 818, 7), (748, 806, 6), (824, 846, 5)]:
        cv.fill_ellipse(cx, cy, r, r * 0.8, CRUST)
        cv.fill_ellipse(cx - r * 0.15, cy - r * 0.3, r * 0.35, r * 0.3, CRUST_L)
    cv.soft_ellipse(792, 710, 56, 30, (255, 248, 238), 130, 12)


def flour_clouds(cv):
    for cx, cy, scale, alpha in [(196, 700, 0.7, 190), (858, 912, 0.75, 195),
                                 (120, 540, 0.45, 150)]:
        for dx, dy, r in [(0, 0, 46), (-42, 14, 34), (42, 16, 36),
                          (-14, -26, 32), (20, -20, 28)]:
            cv.soft_ellipse(cx + dx * scale, cy + dy * scale,
                            r * scale, r * 0.78 * scale, (255, 248, 238), int(alpha * 0.78), 14)
        for dx, dy, r in [(0, 2, 30), (-30, 14, 21), (30, 16, 22)]:
            cv.fill_ellipse(cx + dx * scale, cy + dy * scale,
                            r * scale, r * 0.75 * scale, (255, 250, 242), alpha=38)


def vignette(cv):
    for cx, cy in [(0, 0), (1024, 0), (0, 1024), (1024, 1024)]:
        cv.soft_ellipse(cx, cy, 340, 340, (30, 14, 18), 40, 110)


# --------------------------------------------------------------------------
# Downscale + PNG encoding (stdlib only)
# --------------------------------------------------------------------------

def _expand(row):
    """Row bytes -> int with each byte in its own 16-bit field."""
    exp = bytearray(len(row) * 2)
    exp[1::2] = row
    return int.from_bytes(exp, "big")


def downscale2(rgb, width):
    """Exact rounded 2x2 box downscale of an RGB image (width x width).

    Uses big-integer arithmetic: each byte sits in a 16-bit field, so
    the four samples of a 2x2 block can be summed for the whole row at
    once with no carries between fields (max sum 4*255 + 2 < 65536).
    """
    rowlen = width * 3
    half = width // 2
    out = bytearray(half * half * 3)
    # rounding constant: 2 in every 16-bit field
    round_const = int.from_bytes(b"\x00\x02" * rowlen, "big")
    for oy in range(half):
        e0 = _expand(rgb[(2 * oy) * rowlen:(2 * oy + 1) * rowlen])
        e1 = _expand(rgb[(2 * oy + 1) * rowlen:(2 * oy + 2) * rowlen])
        # <<48 brings the right-hand pixel's channels onto the left pixel
        total = e0 + (e0 << 48) + e1 + (e1 << 48) + round_const
        mask = (1 << (rowlen * 16)) - 1
        summed = ((total >> 2) & mask).to_bytes(rowlen * 2, "big")
        seq = summed[1::2]                     # low byte of each field
        orow = bytearray(half * 3)
        for c in range(3):
            orow[c::3] = seq[c::6]            # even pixels only
        out[oy * half * 3:(oy + 1) * half * 3] = orow
    return bytes(out)


def _filter_row(kind, row, prev):
    """PNG filter (0=None, 1=Sub, 2=Up) via 16-bit field arithmetic."""
    if kind == 0:
        return bytes(row)
    e = _expand(row)
    bias = int.from_bytes(b"\x01\x00" * len(row), "big")   # 256 per field
    if kind == 1:
        diff = e + bias - (e >> 48)
    else:
        diff = e + bias - _expand(prev)
    return diff.to_bytes(len(row) * 2, "big")[1::2]


_ABS_TABLE = bytes(v if v < 128 else 256 - v for v in range(256))


def encode_png(rgb, width):
    rowlen = width * 3
    raw = bytearray()
    prev = bytes(rowlen)
    for y in range(width):
        row = rgb[y * rowlen:(y + 1) * rowlen]
        best_kind, best_data, best_score = 0, None, None
        for kind in (1, 2, 0):
            data = _filter_row(kind, row, prev)
            score = sum(data.translate(_ABS_TABLE))
            if best_score is None or score < best_score:
                best_kind, best_data, best_score = kind, data, score
        raw.append(best_kind)
        raw += best_data
        prev = row
    ihdr = struct.pack(">IIBBBBB", width, width, 8, 2, 0, 0, 0)

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def render_rgb():
    cv = Canvas()
    background(cv)
    flour_sack(cv)
    robot_body(cv)
    arms(cv)
    head(cv)
    board_and_loaf(cv)
    hands_over_board(cv)
    flour_clouds(cv)
    vignette(cv)
    # gentle brightness lift, channel-wise via translation tables
    lift = bytes(min(255, int(v * 1.03 + 0.5)) for v in range(256))
    for c in range(3):
        cv.buf[c::3] = cv.buf[c::3].translate(lift)
    return downscale2(bytes(cv.buf), N)


def main(argv):
    dest = argv[1] if len(argv) > 1 else "/output/entry.png"
    rgb = render_rgb()
    parent = os.path.dirname(os.path.abspath(dest))
    os.makedirs(parent, exist_ok=True)
    with open(dest, "wb") as fh:
        fh.write(encode_png(rgb, SIZE))
    print("wrote", dest)
    if len(argv) > 2:
        thumb = rgb
        width = SIZE
        while width > 128:
            thumb = downscale2(thumb, width)
            width //= 2
        tparent = os.path.dirname(os.path.abspath(argv[2]))
        os.makedirs(tparent, exist_ok=True)
        with open(argv[2], "wb") as fh:
            fh.write(encode_png(thumb, 128))
        print("wrote", argv[2])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
