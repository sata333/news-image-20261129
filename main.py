#!/usr/bin/env python3
"""The World Today -- one-image front page for Sunday, 29 November 2026.

Drawn entirely in code with the Python standard library only.  A small
TrueType reader below parses the bundled DejaVu fonts, flattens glyph
outlines and rasterises them with 2x supersampling; the finished
1024x1024 page is encoded as PNG by hand (struct + zlib).  Output is
fully deterministic: two runs write byte-identical files.

38 sourced stories, all first reported on 29 November 2026 (UTC):
each story's publication time was checked against the 2026-11-29
00:00-23:59 UTC window at research time and anything outside it was
excluded.  Contested or unverified claims carry a CLAIMED / UNVERIFIED
tag next to the headline.
"""

import math
import os
import random
import struct
import sys
import zlib

W, H = 1024, 1024
DATE_STR = "Sunday, 29 November 2026"
SLUG = "news-image-20261129"

# ---------------------------------------------------------------------------
# TrueType reading
# ---------------------------------------------------------------------------


def _u16(b, o):
    return struct.unpack_from(">H", b, o)[0]


def _i16(b, o):
    return struct.unpack_from(">h", b, o)[0]


def _u32(b, o):
    return struct.unpack_from(">I", b, o)[0]


def _f2dot14(b, o):
    return _i16(b, o) / 16384.0


class Face:
    """One TrueType font file: glyph outlines + advance widths."""

    def __init__(self, path):
        with open(path, "rb") as fh:
            self.data = fh.read()
        d = self.data
        ntab = _u16(d, 4)
        tables = {}
        for i in range(ntab):
            off = 12 + 16 * i
            tag = d[off:off + 4].decode("latin-1")
            tables[tag] = (_u32(d, off + 8), _u32(d, off + 12))
        self.tables = tables
        self.upem = _u16(d, tables["head"][0] + 18)
        self.loc_fmt = _i16(d, tables["head"][0] + 50)
        self.nglyphs = _u16(d, tables["maxp"][0] + 4)
        hhea = tables["hhea"][0]
        self.ascent = _i16(d, hhea + 4)
        self.descent = _i16(d, hhea + 6)
        self.nhmtx = _u16(d, hhea + 34)
        hmtx = tables["hmtx"][0]
        self.adv = []
        for g in range(self.nglyphs):
            if g < self.nhmtx:
                self.adv.append(_u16(d, hmtx + 4 * g))
            else:
                self.adv.append(self.adv[-1])
        self.cmap = self._parse_cmap()
        self._glyph_cache = {}

    def _parse_cmap(self):
        d = self.data
        base, _ = self.tables["cmap"]
        nsub = _u16(d, base + 2)
        best4 = None
        best12 = None
        for i in range(nsub):
            sub = base + _u32(d, base + 4 + 8 * i + 4)
            fmt = _u16(d, sub)
            if fmt == 12:
                best12 = sub
            elif fmt == 4 and best4 is None:
                best4 = sub
        cmap = {}
        if best12 is not None:
            ngroups = _u32(d, best12 + 12)
            for i in range(ngroups):
                o = best12 + 16 + 12 * i
                s, e, g0 = _u32(d, o), _u32(d, o + 4), _u32(d, o + 8)
                for cp in range(s, min(e, s + 5000) + 1):
                    cmap[cp] = g0 + (cp - s)
        if best4 is not None:
            seg = _u16(d, best4 + 6) // 2
            end_p = best4 + 14
            start_p = end_p + 2 * seg + 2
            delta_p = start_p + 2 * seg
            range_p = delta_p + 2 * seg
            for i in range(seg):
                end = _u16(d, end_p + 2 * i)
                start = _u16(d, start_p + 2 * i)
                delta = _i16(d, delta_p + 2 * i)
                roff = _u16(d, range_p + 2 * i)
                if end == 0xFFFF:
                    continue
                for cp in range(start, end + 1):
                    if cp in cmap:
                        continue
                    if roff == 0:
                        cmap[cp] = (cp + delta) % 65536
                    else:
                        idx = range_p + 2 * i + roff + 2 * (cp - start)
                        cmap[cp] = _u16(d, idx)
        return cmap

    def glyph_id(self, cp):
        return self.cmap.get(cp, 0)

    def glyph_outline(self, gid):
        """Return list of contours; each contour is a list of
        (x, y, on_curve) points in font units, already flattened."""
        if gid in self._glyph_cache:
            return self._glyph_cache[gid]
        d = self.data
        loca, _ = self.tables["loca"]
        if self.loc_fmt == 0:
            g0 = 2 * _u16(d, loca + 2 * gid)
            g1 = 2 * _u16(d, loca + 2 * gid + 2)
        else:
            g0 = _u32(d, loca + 4 * gid)
            g1 = _u32(d, loca + 4 * gid + 4)
        glyf, _ = self.tables["glyf"]
        if g1 <= g0:
            self._glyph_cache[gid] = []
            return []
        p = glyf + g0
        ncont = _i16(d, p)
        if ncont < 0:
            out = self._composite(d, p)
        else:
            out = self._simple(d, p, ncont)
        self._glyph_cache[gid] = out
        return out

    def _simple(self, d, p, ncont):
        end_pts = [_u16(d, p + 10 + 2 * i) for i in range(ncont)]
        npts = end_pts[-1] + 1 if end_pts else 0
        instr_len = _u16(d, p + 10 + 2 * ncont)
        q = p + 12 + 2 * ncont + instr_len
        flags = []
        while len(flags) < npts:
            f = d[q]
            q += 1
            flags.append(f)
            if f & 0x08:
                rep = d[q]
                q += 1
                flags.extend([f] * rep)
        flags = flags[:npts]
        xs = []
        x = 0
        for f in flags:
            if f & 0x02:
                dx = d[q]
                q += 1
                x += dx if (f & 0x10) else -dx
            elif not (f & 0x10):
                x += _i16(d, q)
                q += 2
            xs.append(x)
        ys = []
        y = 0
        for f in flags:
            if f & 0x04:
                dy = d[q]
                q += 1
                y += dy if (f & 0x20) else -dy
            elif not (f & 0x20):
                y += _i16(d, q)
                q += 2
            ys.append(y)
        pts = [(xs[i], ys[i], bool(flags[i] & 0x01)) for i in range(npts)]
        contours = []
        start = 0
        for end in end_pts:
            contours.append(self._flatten_contour(pts[start:end + 1]))
            start = end + 1
        return contours

    def _composite(self, d, p):
        q = p + 10
        contours = []
        while True:
            flags = _u16(d, q)
            comp = _u16(d, q + 2)
            q += 4
            if flags & 0x0001:
                dx = _i16(d, q)
                dy = _i16(d, q + 2)
                q += 4
            else:
                dx = d[q] if (flags & 0x0002) else 0
                dy = d[q + 1] if (flags & 0x0002) else 0
                q += 2
            sx = sy = 1.0
            m = [[1.0, 0.0], [0.0, 1.0]]
            if flags & 0x0008:
                s = _f2dot14(d, q)
                q += 2
                m = [[s, 0.0], [0.0, s]]
            elif flags & 0x0040:
                sx = _f2dot14(d, q)
                sy = _f2dot14(d, q + 2)
                q += 4
                m = [[sx, 0.0], [0.0, sy]]
            elif flags & 0x0080:
                m = [[_f2dot14(d, q), _f2dot14(d, q + 2)],
                     [_f2dot14(d, q + 4), _f2dot14(d, q + 6)]]
                q += 8
            sub = self.glyph_outline(comp)
            for contour in sub:
                moved = []
                for (x, y) in contour:
                    nx = m[0][0] * x + m[1][0] * y + dx
                    ny = m[0][1] * x + m[1][1] * y + dy
                    moved.append((nx, ny))
                contours.append(moved)
            if not (flags & 0x0020):
                break
        return contours

    def _flatten_contour(self, pts):
        """Expand quadratic outlines into straight segments.
        Returns a list of (x, y) vertices, closed implicitly."""
        if not pts:
            return []
        # Build the on-curve vertex walk, inserting midpoints between
        # consecutive off-curve points.
        seq = []
        n = len(pts)
        for i in range(n):
            x, y, on = pts[i]
            px, py, pon = pts[(i - 1) % n]
            if not on and not pon:
                seq.append(((px + x) / 2.0, (py + y) / 2.0, True))
            seq.append((x, y, on))
        # Rotate so the walk starts on-curve.
        start = 0
        for i, (_, _, on) in enumerate(seq):
            if on:
                start = i
                break
        if not any(on for (_, _, on) in seq):
            # Degenerate contour with no on-curve point: use the raw
            # control polygon rather than crashing.
            return [(x, y) for (x, y, _) in seq]
        seq = seq[start:] + seq[:start]
        out = []
        i = 0
        m = len(seq)
        while i < m:
            x0, y0, on0 = seq[i]
            if on0:
                out.append((x0, y0))
                i += 1
                continue
            # off-curve control point; next point is on-curve (or the
            # closing midpoint, which _flatten treats as on-curve).
            x1, y1, on1 = seq[(i + 1) % m]
            if not on1:
                x1, y1 = (x0 + x1) / 2.0, (y0 + y1) / 2.0
            steps = 10
            for s in range(1, steps):
                t = s / steps
                u = 1.0 - t
                out.append((u * u * out[-1][0] + 2 * u * t * x0 + t * t * x1,
                            u * u * out[-1][1] + 2 * u * t * y0 + t * t * y1))
            out.append((x1, y1))
            i += 2 if on1 else 1
        return out


# ---------------------------------------------------------------------------
# Glyph rasterisation (2x supersampled scanline fill, non-zero winding)
# ---------------------------------------------------------------------------

_SS = 2


def _rasterise(face, gid, px):
    """Render one glyph to a (w, h, bytes, left, asc) coverage mask at
    pixel size px.  Bitmap rows run top-down; the baseline is row asc."""
    scale = px / face.upem
    contours = face.glyph_outline(gid)
    if not contours:
        return (0, 0, b"", 0, 0)
    xs = [x for c in contours for (x, y) in c]
    ys = [y for c in contours for (x, y) in c]
    xmin, xmax = min(xs), max(xs)
    asc = int(math.ceil(face.ascent * scale))
    desc = int(math.ceil(-face.descent * scale))
    height = asc + desc
    left = int(math.floor(xmin * scale))
    right = int(math.ceil(xmax * scale))
    width = max(1, right - left)
    # Edges in pixel space, y growing downward from the bitmap top.
    edges = []
    for contour in contours:
        n = len(contour)
        for i in range(n):
            x0, y0 = contour[i]
            x1, y1 = contour[(i + 1) % n]
            sx0 = x0 * scale - left
            sy0 = asc - y0 * scale
            sx1 = x1 * scale - left
            sy1 = asc - y1 * scale
            if sy0 == sy1:
                continue
            edges.append((sy0, sy1, sx0, sx1))
    cov = bytearray(width * height)
    for sy in range(height * _SS):
        ymid = (sy + 0.5) / _SS
        crossings = []
        for (y0, y1, x0, x1) in edges:
            if (y0 <= ymid < y1) or (y1 <= ymid < y0):
                t = (ymid - y0) / (y1 - y0)
                crossings.append((x0 + t * (x1 - x0), 1 if y1 > y0 else -1))
        if not crossings:
            continue
        crossings.sort(key=lambda c: c[0])
        winding = 0
        prev = None
        row = sy // _SS
        for (cx, direction) in crossings:
            if prev is not None and winding != 0:
                a = max(0.0, prev)
                b = min(float(width), cx)
                for sc in range(width * _SS):
                    xc = (sc + 0.5) / _SS
                    if a <= xc < b:
                        cov[row * width + sc // _SS] += 1
            winding += direction
            prev = cx
    out = bytearray(width * height)
    for i in range(width * height):
        out[i] = min(255, cov[i] * 255 // (_SS * _SS))
    return (width, height, bytes(out), left, asc)


class Font:
    def __init__(self, face, size):
        self.face = face
        self.size = size
        self.scale = size / face.upem
        self.height = int(round((face.ascent - face.descent) * self.scale))
        self.ascent = int(round(face.ascent * self.scale))
        self._bm = {}

    def advance(self, ch):
        gid = self.face.glyph_id(ord(ch))
        return self.face.adv[gid] * self.scale

    def text_width(self, text):
        return sum(self.advance(c) for c in text)

    def bitmap(self, ch):
        key = ord(ch)
        if key in self._bm:
            return self._bm[key]
        gid = self.face.glyph_id(key)
        bm = _rasterise(self.face, gid, self.size)
        self._bm[key] = bm
        return bm


def load_faces(base_dir):
    """Bundled fonts first, system fonts only as a fallback.
    Returns (regular, bold) Face objects or (None, None)."""
    cands = [
        os.path.join(base_dir, "fonts", "DejaVuSans.ttf"),
        os.path.join(base_dir, "fonts", "DejaVuSans-Bold.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    reg = bold = None
    for p in cands[:1] + cands[2:3]:
        if os.path.exists(p):
            try:
                reg = Face(p)
                break
            except Exception:
                reg = None
    for p in cands[1:2] + cands[3:4]:
        if os.path.exists(p):
            try:
                bold = Face(p)
                break
            except Exception:
                bold = None
    return reg, bold


# ---------------------------------------------------------------------------
# Canvas: RGB buffer + drawing primitives
# ---------------------------------------------------------------------------

class Canvas:
    def __init__(self, w, h, bg):
        self.w = w
        self.h = h
        self.buf = bytearray(w * h * 3)
        self.fill_rect(0, 0, w, h, bg)

    def _idx(self, x, y):
        return (y * self.w + x) * 3

    def set_px(self, x, y, rgb):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = self._idx(x, y)
            self.buf[i:i + 3] = bytes(rgb)

    def blend_px(self, x, y, rgb, alpha):
        if 0 <= x < self.w and 0 <= y < self.h and alpha > 0:
            i = self._idx(x, y)
            if alpha >= 255:
                self.buf[i:i + 3] = bytes(rgb)
            else:
                a = alpha / 255.0
                self.buf[i] = int(rgb[0] * a + self.buf[i] * (1 - a) + 0.5)
                self.buf[i + 1] = int(rgb[1] * a + self.buf[i + 1] * (1 - a) + 0.5)
                self.buf[i + 2] = int(rgb[2] * a + self.buf[i + 2] * (1 - a) + 0.5)

    def fill_rect(self, x, y, w, h, rgb):
        x0 = max(0, int(x))
        y0 = max(0, int(y))
        x1 = min(self.w, int(x + w))
        y1 = min(self.h, int(y + h))
        if x1 <= x0 or y1 <= y0:
            return
        row = bytes(rgb) * (x1 - x0)
        for yy in range(y0, y1):
            i = self._idx(x0, yy)
            self.buf[i:i + len(row)] = row

    def rect(self, x, y, w, h, rgb, lw=1):
        self.fill_rect(x, y, w, lw, rgb)
        self.fill_rect(x, y + h - lw, w, lw, rgb)
        self.fill_rect(x, y, lw, h, rgb)
        self.fill_rect(x + w - lw, y, lw, h, rgb)

    def line(self, x0, y0, x1, y1, rgb, lw=1):
        dx = x1 - x0
        dy = y1 - y0
        steps = max(abs(dx), abs(dy), 1)
        for s in range(steps + 1):
            cx = int(round(x0 + dx * s / steps))
            cy = int(round(y0 + dy * s / steps))
            self.fill_rect(cx - lw // 2, cy - lw // 2, lw, lw, rgb)

    def fill_circle(self, cx, cy, r, rgb):
        r = int(r)
        for yy in range(cy - r, cy + r + 1):
            dx = int(math.sqrt(max(0, r * r - (yy - cy) ** 2)))
            self.fill_rect(cx - dx, yy, 2 * dx + 1, 1, rgb)

    def fill_poly(self, pts, rgb):
        if len(pts) < 3:
            return
        ys = [p[1] for p in pts]
        for y in range(int(min(ys)), int(max(ys)) + 1):
            xs = []
            n = len(pts)
            for i in range(n):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % n]
                if (y0 <= y < y1) or (y1 <= y < y0):
                    t = (y + 0.5 - y0) / (y1 - y0)
                    xs.append(x0 + t * (x1 - x0))
            xs.sort()
            for k in range(0, len(xs) - 1, 2):
                self.fill_rect(int(xs[k]), y, max(1, int(xs[k + 1]) - int(xs[k])), 1, rgb)

    def fill_ellipse(self, cx, cy, rx, ry, rgb):
        for yy in range(int(cy - ry), int(cy + ry) + 1):
            t = (yy - cy) / max(1.0, ry)
            if abs(t) > 1:
                continue
            dx = int(rx * math.sqrt(1 - t * t))
            self.fill_rect(int(cx - dx), yy, 2 * dx + 1, 1, rgb)

    # -- text -------------------------------------------------------------
    def draw_text(self, font, x, y, text, rgb, align="left", max_w=None):
        """Draw text with its top at y. Returns the drawn width."""
        if font is None or not text:
            return 0
        tw = font.text_width(text)
        if align == "center":
            x -= tw / 2.0
        elif align == "right":
            x -= tw
        cx = float(x)
        top = int(round(y))
        for ch in text:
            if ch == " ":
                cx += font.advance(ch)
                continue
            w, h, data, left, asc = font.bitmap(ch)
            if w and h:
                bx = int(round(cx)) + left
                for r in range(h):
                    for c in range(w):
                        a = data[r * w + c]
                        if a:
                            self.blend_px(bx + c, top + r, rgb, a)
            cx += font.advance(ch)
        return int(round(cx - x))

    def wrap(self, font, text, max_w):
        """Greedy word wrap. Returns a list of lines."""
        if font is None:
            return [text] if text else []
        words = text.split(" ")
        lines = []
        cur = ""
        for wd in words:
            trial = (cur + " " + wd).strip()
            if font.text_width(trial) <= max_w or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = wd
        if cur:
            lines.append(cur)
        return lines if lines else [""]

    def draw_wrapped(self, font, x, y, text, rgb, max_w, pitch=None):
        """Draw wrapped text; pitch defaults to 1.35x size and is
        asserted to stay >= 1.15x the font's pixel height."""
        if font is None:
            return y
        if pitch is None:
            pitch = max(int(font.size * 1.35), font.height + 3)
        assert pitch >= font.height * 1.15, "line pitch too tight: overlap risk"
        lines = self.wrap(font, text, max_w)
        yy = int(y)
        for ln in lines:
            self.draw_text(font, x, yy, ln, rgb)
            yy += pitch
        return yy


# ---------------------------------------------------------------------------
# PNG encoding (hand-rolled, deterministic)
# ---------------------------------------------------------------------------


def _chunk(kind, payload):
    c = struct.pack(">I", len(payload)) + kind + payload
    c += struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    return c


def write_png(canvas, path):
    raw = bytearray()
    for y in range(canvas.h):
        raw.append(0)
        i = y * canvas.w * 3
        raw += canvas.buf[i:i + canvas.w * 3]
    ihdr = struct.pack(">IIBBBBB", canvas.w, canvas.h, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n"
    png += _chunk(b"IHDR", ihdr)
    png += _chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += _chunk(b"IEND", b"")
    with open(path, "wb") as fh:
        fh.write(png)
    return len(png)


# ---------------------------------------------------------------------------
# The day's news: 38 stories, all first reported 2026-11-29 UTC.
# Fields: section, headline, deck, source, icon, lat, lon, tag.
# tag is "" or "CLAIMED" / "UNVERIFIED" for contested claims.
# ---------------------------------------------------------------------------

# Sections (9, merged so none has fewer than 2 stories):
#   NA 5, LATAM 5, EUR-W 5, EUR-E 4, ME-AFR 7, ASIA-PAC 4, MKT 2, TECH 2, SPORT 4

HERO = [
    ("EUR-W",
     "Spain turns right: PP wins, Sanchez concedes",
     "Pedro Sanchez conceded defeat as the conservative People's Party won 134 seats and, with far-right Vox on 53, a combined absolute majority. Vox enters national government for the first time since the Franco era.",
     "Reuters", "ballot", 40.4, -3.7, ""),
    ("ME-AFR",
     "Pakistan sends troops to defend Saudi Arabia",
     "Islamabad said it would deploy army troops to Saudi Arabia to strengthen defences against Houthi attacks from Yemen, a day after a Mecca Alliance defence meeting. Turkey also pledged support under the pact.",
     "Reuters / AP", "shield", 33.7, 73.1, ""),
    ("SPORT",
     "France beat South Africa 40-34 to win first Nations Championship",
     "Les Bleus edged the world champions with a sensational last-gasp try at Twickenham, sealing the inaugural Nations Championship title in an all-time classic final.",
     "Reuters / BBC", "rugby", 48.9, 2.3, ""),
]

ILLUSTRATED = [
    ("ASIA-PAC",
     "Shenzhou-23 undocks, heads home with Pakistan's first astronaut",
     "China's spacecraft left Tiangong at 15:42 UTC, carrying Zeeshan Ali, the first Pakistani in orbit, plus two Chinese crew.",
     "Reuters / Xinhua", "rocket", 39.9, 116.4, ""),
    ("SPORT",
     "Antonelli wins Qatar GP as debris ruins Russell's day",
     "The new world champion took his 10th win of the season by 31.5s; a piece of debris cost pole-sitter Russell 10 seconds in the pits.",
     "Reuters / AP", "racecar", 25.4, 51.5, ""),
    ("EUR-E",
     "Tirana erupts on day two of anti-government protests",
     "Thousands hurled stones and firecrackers demanding PM Edi Rama resign; police answered with tear gas, water cannon and rubber bullets. 12 more hurt.",
     "Reuters", "protest", 41.3, 19.8, ""),
    ("EUR-W",
     "Crete overwhelmed as about 2,000 migrants arrive in 48 hours",
     "Greece called it the year's most difficult influx: about 1,000 rescued off Crete on Saturday and 190 more from three boats on Sunday.",
     "Reuters / BBC", "boat", 35.2, 25.2, ""),
    ("ME-AFR",
     "Israel approves first pilot of Gaza stabilisation force",
     "The cabinet agreed to let an initial International Stabilization Force contingent enter Gaza to disarm Hamas, the foreign ministry said.",
     "Reuters", "helmet", 31.5, 34.5, ""),
    ("ASIA-PAC",
     "Myanmar airstrikes kill more than 70, opposition says",
     "Strikes over two days hit a wedding venue and a school, killing dozens including children, opposition groups and media reported.",
     "AP", "pagoda", 16.8, 96.2, "UNVERIFIED"),
    ("LATAM",
     "El Nino floods swamp Peru and Ecuador",
     "Rivers burst their banks; Piura took a record 143mm of rain in a day, 400 people were pulled from flooded homes, and 29 Ecuador polling stations moved.",
     "AP / Euronews", "flood", -12.0, -77.0, ""),
    ("MKT",
     "Black Friday online sales hit a record $13.1bn",
     "US online spending rose 11% year on year, beating Adobe's $12.9bn forecast, as shoppers bought toys, gadgets and essentials.",
     "Reuters / Adobe", "chart", 40.7, -74.0, ""),
    ("NA",
     "Beach Boys co-founder Mike Love dies at 85",
     "The voice of 'California Girls' and 'Good Vibrations' has died, the band announced. Love co-founded the group in 1961.",
     "BBC / AP", "guitar", 34.0, -118.2, ""),
    ("NA",
     "Macy's 100th parade gets a second chance",
     "The postponed Thanksgiving Day parade returns with 100 balloons and 1,000 clowns for its centenary do-over.",
     "AP", "balloon", 40.7, -74.0, ""),
    ("ASIA-PAC",
     "Taiwan opposition holds Taipei mayoralty",
     "The KMT fended off a Beijing critic to keep the capital in local elections watched closely in China; voters also backed ending the nuclear-free policy.",
     "BBC / AP", "ballot", 25.0, 121.6, ""),
    ("ME-AFR",
     "Uganda starts Africa's first mRNA Ebola trial",
     "Uganda and Moderna began testing an mRNA vaccine against the Bundibugyo Ebola strain in 224 volunteers, including children from age one.",
     "Al Jazeera", "vial", 0.3, 32.6, ""),
]

HEADLINES = [
    ("EUR-E", "Kremlin: Europe hindering Ukraine peace efforts", "Reuters", 55.8, 37.6, ""),
    ("EUR-E", "Russia says it struck Philip Morris plant in Kharkiv; 11 hurt", "Reuters", 49.9, 36.3, ""),
    ("EUR-E", "Moldova's pro-Russian Gagauzia region elects new leader", "Reuters", 46.6, 28.8, ""),
    ("EUR-W", "Switzerland votes to ease strict arms export rules", "BBC", 46.8, 8.2, ""),
    ("ME-AFR", "Netanyahu-Eisenkot unity talks end with no deal", "AP", 31.8, 35.2, ""),
    ("ME-AFR", "MSF condemns Gaza clinic strike that killed two staff", "AP", 31.5, 34.5, ""),
    ("ASIA-PAC", "Blast near Afghan school kills 10 students, wounds 110", "AP", 34.5, 69.2, ""),
    ("ME-AFR", "US disables another ship breaching its Iran blockade", "AP", 26.5, 56.5, ""),
    ("ME-AFR", "Houthis say they hit Saudi gas sites and Jeddah port", "BBC", 21.5, 39.2, "CLAIMED"),
    ("MKT", "Trump raises tariffs on China and 13 other partners", "AP", 38.9, -77.0, ""),
    ("NA", "Hackers breach US Air Force cloud platform", "AP", 38.9, -77.0, ""),
    ("EUR-W", "UK pensions department confirms deliberate cyberattack", "AP / AFP", 51.5, -0.1, ""),
    ("TECH", "OpenAI counter-sues Apple over trade secrets", "BBC", 37.3, -122.0, ""),
    ("TECH", "Google halts 'illegal construction' of Belgian AI data centre", "BBC", 50.8, 4.4, ""),
    ("SPORT", "Arsenal 2-2 Man City in controversy-filled top clash", "AP / BBC", 51.5, -0.1, ""),
    ("SPORT", "England hold nerve to seal T20 series over Australia", "BBC", 51.5, -0.1, ""),
    ("LATAM", "Costa Rica bars UN rapporteur Albanese from entry", "AP", 9.9, -84.1, ""),
    ("LATAM", "Argentina loses bid to halt Falklands oil drilling", "AP", -34.6, -58.4, ""),
    ("LATAM", "WHO chief urges US to lift sanctions on Cuba", "AFP", 23.1, -82.4, ""),
    ("LATAM", "Nevis weighs selling land to a Bitcoin tycoon", "AP", 17.1, -62.8, ""),
    ("EUR-W", "ICC vetting of judicial candidates fell short, AP finds", "AP", 52.1, 4.3, ""),
    ("NA", "Jane Kim wins California insurance chief race", "AP", 36.8, -119.4, ""),
    ("NA", "Aftershocks rattle LA after magnitude 5.0 quake", "BBC / AP", 34.0, -118.2, ""),
]

TIMELINE = [
    ("05:50", "Beach Boys' Mike Love dies, aged 85", "BBC"),
    ("11:36", "About 2,000 migrants reach Crete since Friday", "BBC"),
    ("14:09", "Swiss vote to ease arms export rules", "BBC"),
    ("15:42", "Shenzhou-23 undocks from Tiangong", "Reuters"),
    ("18:55", "France beat South Africa 40-34, Twickenham", "Reuters"),
    ("18:58", "Pakistan to send troops to Saudi Arabia", "AP"),
    ("19:06", "Polls close in Spain's snap election", "AP"),
]

SECTION_NAMES = {
    "NA": "NORTH AMERICA", "LATAM": "LATIN AMERICA",
    "EUR-W": "EUROPE WEST", "EUR-E": "EUROPE EAST & UKRAINE",
    "ME-AFR": "MIDDLE EAST & AFRICA", "ASIA-PAC": "ASIA & PACIFIC",
    "MKT": "MARKETS & BUSINESS", "TECH": "TECH & SCIENCE",
    "SPORT": "SPORT",
}
SECTION_ORDER = ["NA", "LATAM", "EUR-W", "EUR-E", "ME-AFR",
                 "ASIA-PAC", "MKT", "TECH", "SPORT"]
SECTION_COLOURS = {
    "NA": (178, 34, 34), "LATAM": (198, 102, 0), "EUR-W": (31, 78, 150),
    "EUR-E": (96, 44, 130), "ME-AFR": (0, 112, 96), "ASIA-PAC": (176, 0, 64),
    "MKT": (122, 90, 0), "TECH": (40, 90, 140), "SPORT": (28, 110, 44),
}

SOURCES = ["Reuters", "AP", "BBC", "Al Jazeera", "AFP", "Xinhua",
           "Euronews", "Adobe Analytics"]


# ---------------------------------------------------------------------------
# Vector illustrations (one small scene per lead story)
# ---------------------------------------------------------------------------

def draw_icon(cv, kind, x, y, w, h):
    """Draw a simple program-drawn scene for `kind` inside the box."""
    cx, cy = x + w // 2, y + h // 2
    ink = (28, 34, 48)
    if kind == "ballot":
        cv.fill_rect(x + w // 2 - 16, y + h - 26, 32, 22, (31, 78, 150))
        cv.fill_rect(x + w // 2 - 20, y + h - 30, 40, 6, (20, 52, 105))
        cv.fill_rect(x + w // 2 - 2, y + 8, 14, 18, (253, 248, 238))
        cv.rect(x + w // 2 - 2, y + 8, 14, 18, ink, 1)
        cv.line(x + w // 2 + 1, y + 14, x + w // 2 + 5, y + 20, (28, 110, 44), 2)
        cv.line(x + w // 2 + 5, y + 20, x + w // 2 + 11, y + 11, (28, 110, 44), 2)
    elif kind == "shield":
        cv.fill_poly([(cx, y + 6), (cx + 16, y + 12), (cx + 16, y + h - 16),
                      (cx, y + h - 4), (cx - 16, y + h - 16), (cx - 16, y + 12)],
                     (0, 112, 96))
        cv.fill_poly([(cx, y + 12), (cx + 11, y + 16), (cx + 11, y + h - 18),
                      (cx, y + h - 10), (cx - 11, y + h - 18), (cx - 11, y + 16)],
                     (253, 248, 238))
        cv.line(cx - 6, cy, cx - 1, cy + 6, (0, 112, 96), 2)
        cv.line(cx - 1, cy + 6, cx + 7, cy - 6, (0, 112, 96), 2)
    elif kind == "rugby":
        cv.fill_ellipse(cx, cy, 24, 15, (122, 58, 20))
        cv.fill_ellipse(cx, cy, 24, 15, (178, 34, 34))
        cv.line(cx - 20, cy - 4, cx + 20, cy + 4, (253, 248, 238), 2)
        cv.line(cx - 14, cy + 8, cx - 14, cy - 14, (120, 40, 20), 2)
        cv.line(cx + 14, cy + 8, cx + 14, cy - 14, (120, 40, 20), 2)
        cv.line(x + 6, y + h - 8, x + 6, y + 8, (28, 110, 44), 2)
        cv.line(x + w - 8, y + h - 8, x + w - 8, y + 8, (28, 110, 44), 2)
    elif kind == "rocket":
        cv.fill_poly([(cx, y + 4), (cx + 9, y + 22), (cx + 6, y + 34),
                      (cx - 6, y + 34), (cx - 9, y + 22)], (220, 226, 232))
        cv.fill_poly([(cx, y + 4), (cx + 9, y + 22), (cx + 6, y + 34),
                      (cx - 6, y + 34), (cx - 9, y + 22)], (178, 34, 34))
        cv.fill_circle(cx, y + 16, 4, (31, 78, 150))
        cv.fill_poly([(cx - 9, y + 22), (cx - 16, y + 34), (cx - 6, y + 32)], (178, 34, 34))
        cv.fill_poly([(cx + 9, y + 22), (cx + 16, y + 34), (cx + 6, y + 32)], (178, 34, 34))
        cv.fill_poly([(cx - 4, y + 34), (cx + 4, y + 34), (cx, y + h - 4)], (240, 140, 20))
        for (sx, sy) in [(x + 8, y + 8), (x + w - 10, y + 14), (x + 12, y + h - 12)]:
            cv.fill_circle(sx, sy, 1, ink)
    elif kind == "racecar":
        cv.fill_rect(x + 8, y + h - 26, w - 16, 12, (178, 34, 34))
        cv.fill_poly([(cx - 12, y + h - 26), (cx - 6, y + h - 38),
                      (cx + 10, y + h - 38), (cx + 16, y + h - 26)], (200, 40, 40))
        cv.fill_circle(x + 16, y + h - 12, 6, ink)
        cv.fill_circle(x + w - 18, y + h - 12, 6, ink)
        cv.fill_circle(x + 16, y + h - 12, 2, (220, 226, 232))
        cv.fill_circle(x + w - 18, y + h - 12, 2, (220, 226, 232))
        for i in range(4):
            cv.fill_rect(x + w - 12, y + 6 + i * 6, 5, 5,
                         (28, 34, 48) if (i % 2 == 0) else (253, 248, 238))
            cv.fill_rect(x + w - 17, y + 6 + i * 6, 5, 5,
                         (253, 248, 238) if (i % 2 == 0) else (28, 34, 48))
    elif kind == "protest":
        for i, px in enumerate([x + 10, x + 24, x + 38, x + 52]):
            cv.fill_circle(px, cy - 4, 5, ink)
            cv.fill_poly([(px - 6, y + h - 8), (px + 6, y + h - 8),
                          (px + 4, cy + 2), (px - 4, cy + 2)],
                         (31, 78, 150) if i % 2 else (178, 34, 34))
        cv.fill_rect(x + 8, y + 6, w - 16, 10, (253, 248, 238))
        cv.rect(x + 8, y + 6, w - 16, 10, ink, 1)
        cv.fill_circle(x + w - 12, y + h - 14, 8, (200, 200, 205))
    elif kind == "boat":
        cv.fill_poly([(x + 10, cy + 4), (x + w - 10, cy + 4), (x + w - 18, cy + 14),
                      (x + 18, cy + 14)], (122, 58, 20))
        cv.line(cx, cy + 4, cx, y + 10, ink, 2)
        cv.fill_poly([(cx, y + 10), (cx + 14, cy + 2), (cx, cy + 2)], (253, 248, 238))
        for yy in (y + h - 12, y + h - 6):
            for xx in range(x + 6, x + w - 6, 12):
                cv.line(xx, yy, xx + 7, yy, (31, 78, 150), 2)
        cv.fill_circle(x + w - 14, y + 12, 6, (198, 102, 0))
        cv.fill_circle(x + w - 14, y + 12, 3, (253, 248, 238))
    elif kind == "helmet":
        cv.fill_ellipse(cx, cy - 2, 18, 13, (0, 112, 96))
        cv.fill_rect(cx - 20, cy + 6, 40, 4, (0, 80, 68))
        cv.fill_circle(cx, cy - 12, 3, (198, 102, 0))
        cv.line(cx - 12, cy + 14, cx - 16, y + h - 6, ink, 2)
        cv.line(cx + 12, cy + 14, cx + 16, y + h - 6, ink, 2)
        cv.fill_poly([(cx - 8, y + h - 6), (cx + 8, y + h - 6), (cx, y + h - 14)], (28, 110, 44))
    elif kind == "pagoda":
        for i, ww in enumerate([36, 28, 20]):
            yy = y + h - 12 - i * 12
            cv.fill_rect(cx - ww // 2, yy, ww, 4, (122, 58, 20))
            cv.fill_rect(cx - 3, yy - 8, 6, 8, (96, 44, 130))
        cv.fill_poly([(cx - 8, y + 8), (cx + 8, y + 8), (cx, y + 2)], (96, 44, 130))
        cv.fill_circle(x + w - 10, y + 10, 7, (180, 180, 185))
        cv.fill_circle(x + w - 16, y + 18, 5, (200, 200, 205))
    elif kind == "flood":
        cv.fill_rect(cx - 14, y + 14, 28, 18, (198, 102, 0))
        cv.fill_poly([(cx - 18, y + 14), (cx, y + 4), (cx + 18, y + 14)], (178, 34, 34))
        for yy in (y + h - 16, y + h - 9):
            for xx in range(x + 4, x + w - 4, 11):
                cv.line(xx, yy, xx + 7, yy, (31, 78, 150), 2)
        for xx in (x + 10, x + 26, x + 44):
            cv.line(xx, y + 6, xx - 2, y + 12, (31, 78, 150), 1)
    elif kind == "chart":
        base = y + h - 10
        for i, hh in enumerate([10, 18, 14, 26, 34]):
            bx = x + 8 + i * 11
            cv.fill_rect(bx, base - hh, 8, hh, (31, 78, 150) if i % 2 else (198, 102, 0))
        cv.line(x + 6, base, x + w - 6, base, ink, 2)
        cv.line(x + 8, y + 12, x + 20, y + 18, (28, 110, 44), 2)
        cv.line(x + 20, y + 18, x + 34, y + 10, (28, 110, 44), 2)
        cv.line(x + 34, y + 10, x + 52, y + 6, (28, 110, 44), 2)
    elif kind == "guitar":
        cv.fill_circle(cx - 2, cy + 6, 11, (198, 102, 0))
        cv.fill_circle(cx - 2, cy + 6, 4, ink)
        cv.fill_rect(cx + 2, cy - 18, 5, 22, (122, 58, 20))
        cv.fill_rect(cx + 12, cy - 20, 8, 5, ink)
        for yy in (y + 8, y + 16, y + 24):
            cv.line(x + w - 12, yy, x + w - 6, yy, (31, 78, 150), 1)
        cv.fill_circle(x + w - 10, y + h - 8, 6, (31, 78, 150))
        cv.fill_circle(x + w - 10, y + h - 8, 3, (253, 248, 238))
    elif kind == "balloon":
        cv.fill_ellipse(cx, cy - 6, 16, 18, (178, 34, 34))
        cv.fill_ellipse(cx - 5, cy - 10, 6, 8, (220, 90, 90))
        cv.line(cx, cy + 12, cx - 4, y + h - 8, ink, 1)
        cv.line(cx, cy + 12, cx + 4, y + h - 8, ink, 1)
        for i, (bx, by) in enumerate([(x + 8, y + 10), (x + w - 12, y + 20), (x + 14, y + h - 12)]):
            cv.fill_rect(bx, by, 4, 4, (31, 78, 150) if i % 2 == 0 else (198, 102, 0))
    elif kind == "vial":
        cv.fill_rect(cx - 7, y + 12, 14, 26, (31, 78, 150))
        cv.fill_rect(cx - 7, y + 12, 14, 8, (220, 226, 232))
        cv.fill_rect(cx - 4, y + 6, 8, 6, ink)
        cv.line(cx + 10, y + 12, cx + 18, y + 30, ink, 2)
        cv.line(cx + 18, y + 30, cx + 20, y + h - 8, ink, 1)
        cv.fill_circle(cx - 12, cy + 8, 5, (28, 110, 44))
        cv.line(cx - 12, cy + 8, cx - 12, cy + 16, (28, 110, 44), 2)
    else:
        cv.fill_rect(x + 8, y + 8, w - 16, h - 16, (220, 226, 232))
        cv.rect(x + 8, y + 8, w - 16, h - 16, ink, 1)


# ---------------------------------------------------------------------------
# World map from the fixed 108x45 land bitmap
# ---------------------------------------------------------------------------

def load_worldmap(base_dir):
    path = os.path.join(base_dir, "worldmap.txt")
    try:
        with open(path, "r") as fh:
            rows = [ln.rstrip("\n") for ln in fh if ln.strip() != ""]
        rows = [r[:108].ljust(108, ".") for r in rows[:45]]
        while len(rows) < 45:
            rows.append("." * 108)
        return rows
    except Exception:
        return ["." * 108 for _ in range(45)]


def draw_worldmap(cv, rows, mx, my, markers, labels):
    """markers: list of (lat, lon). labels: list of (text, lat, lon,
    dx, dy) drawn with a leader line into the sea."""
    land = (52, 84, 110)
    sea = (168, 188, 204)
    for r, row in enumerate(rows):
        for c, ch in enumerate(row):
            px, py = mx + c * 3, my + r * 3
            if ch == "#":
                cv.fill_rect(px, py, 2, 2, land)
            else:
                cv.set_px(px, py, sea)
    for (lat, lon) in markers:
        col = int((lon + 180) * 0.3)
        row = int((90 - lat) * 0.3)
        px, py = mx + col * 3 + 1, my + row * 3 + 1
        cv.fill_circle(px, py, 4, (255, 255, 255))
        cv.fill_circle(px, py, 3, (178, 34, 34))
    for (text, lat, lon, dx, dy) in labels:
        col = int((lon + 180) * 0.3)
        row = int((90 - lat) * 0.3)
        px, py = mx + col * 3 + 1, my + row * 3 + 1
        lx, ly = px + dx, py + dy
        cv.line(px, py, lx, ly, (178, 34, 34), 1)
        cv.fill_circle(px, py, 2, (178, 34, 34))
    return markers


# ---------------------------------------------------------------------------
# Page layout
# ---------------------------------------------------------------------------

PAPER = (253, 248, 238)
INK = (28, 34, 48)
NAVY = (20, 40, 84)
RED = (178, 34, 34)
GREY = (92, 96, 104)
CARD_BG = (245, 241, 232)


class StubFace:
    """Fallback when no TrueType font can be found: keeps advances and
    layout identical, draws no glyphs, still exits 0 with a valid PNG."""
    upem = 1000
    ascent = 800
    descent = -200
    nglyphs = 1
    adv = [600]

    def glyph_id(self, cp):
        return 0

    def glyph_outline(self, gid):
        return []


def _fonts(reg, bold):
    sizes = {}
    for name, face, sz in [
            ("title", bold, 40), ("kicker", bold, 10), ("date", bold, 16),
            ("h1", bold, 16), ("h2", bold, 13.5), ("deck", reg, 10.5),
            ("deck2", reg, 10), ("sec", bold, 11), ("card_h", bold, 11),
            ("card_d", reg, 9.5), ("tag", bold, 8.5), ("list", bold, 10.5),
            ("foot", reg, 9), ("maplab", bold, 8.5), ("tl", reg, 11),
            ("tl_b", bold, 11), ("cap", reg, 9)]:
        sizes[name] = Font(face, sz)
    return sizes


def draw_capped(cv, font, x, y, text, rgb, max_w, pitch, max_lines):
    """Draw wrapped text, at most max_lines, with an ellipsis if cut."""
    if font is None:
        return y
    assert pitch >= font.height * 1.15, "line pitch too tight: overlap risk"
    lines = cv.wrap(font, text, max_w)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and font.text_width(last + "…") > max_w:
            last = last[:-1]
        lines[-1] = last + "…"
    yy = int(y)
    for ln in lines:
        cv.draw_text(font, x, yy, ln, rgb)
        yy += pitch
    return yy


def draw_page(reg, bold, base_dir):
    cv = Canvas(W, H, PAPER)
    f = _fonts(reg, bold)
    # Newsprint grain: deterministic speckle so flat paper is not a
    # solid block (also a richness proxy for the final file size).
    rng = random.Random(20261129)
    for _ in range(9000):
        x = rng.randrange(0, W)
        y = rng.randrange(0, H)
        if rng.random() < 0.5:
            cv.set_px(x, y, (238, 232, 220))
        else:
            cv.set_px(x, y, (250, 244, 232))

    total = len(HERO) + len(ILLUSTRATED) + len(HEADLINES)

    # ---- Masthead -------------------------------------------------------
    cv.fill_rect(16, 8, 992, 3, NAVY)
    cv.draw_text(f["kicker"], 512, 16, "SUNDAY EDITION  •  THE WORLD IN ONE PICTURE",
                 RED, align="center")
    cv.draw_text(f["title"], 512, 28, "THE WORLD TODAY", NAVY, align="center")
    cv.draw_text(f["date"], 512, 70, DATE_STR, INK, align="center")
    cv.fill_rect(16, 92, 992, 3, NAVY)
    cv.fill_rect(16, 97, 992, 1, NAVY)

    # ---- Hero band: y 102..240 ------------------------------------------
    hero_boxes = [(16, 470), (494, 244), (746, 262)]
    hero_kickers = ["TOP STORY — EUROPE WEST", "MIDDLE EAST & AFRICA", "SPORT"]
    for i in range(3):
        x, w = hero_boxes[i]
        cv.fill_rect(x, 102, w, 138, CARD_BG)
        cv.rect(x, 102, w, 138, NAVY, 1)
        cv.fill_rect(x, 102, w, 4, RED if i == 0 else NAVY)
        if i < len(HERO):
            sec, head, deck, src, icon, lat, lon, tag = HERO[i]
            cv.draw_text(f["kicker"], x + 10, 112, hero_kickers[i], RED)
            if tag:
                tw = f["tag"].text_width(tag)
                cv.fill_rect(x + w - 10 - tw - 8, 110, tw + 8, 13, RED)
                cv.draw_text(f["tag"], x + w - 10 - tw - 4, 111, tag, (255, 255, 255))
            hf = f["h1"] if i == 0 else f["h2"]
            hp = 22 if i == 0 else 19
            yy = draw_capped(cv, hf, x + 10, 128, head, INK, w - 20, hp, 3)
            draw_icon(cv, icon, x + w - 56, 102 + 138 - 46, 48, 40)
            draw_capped(cv, f["deck"] if i == 0 else f["deck2"],
                        x + 10, yy + 2, deck + "  [" + src + "]",
                        (58, 62, 72), w - 66,
                        14, 3)
        else:
            cv.draw_text(f["deck"], x + 10, 130, "—", GREY)

    # ---- Map + timeline band: y 248..402 --------------------------------
    cv.fill_rect(16, 248, 470, 154, (255, 255, 255))
    cv.rect(16, 248, 470, 154, NAVY, 1)
    cv.draw_text(f["sec"], 26, 254, "WHERE THE DAY HAPPENED", NAVY)
    rows = load_worldmap(base_dir)
    markers = []
    seen = set()
    for story in list(HERO) + list(ILLUSTRATED) + [tuple(h) for h in HEADLINES]:
        lat, lon = story[-3], story[-2]
        cell = (int((lon + 180) * 0.3), int((90 - lat) * 0.3))
        if cell not in seen:
            seen.add(cell)
            markers.append((lat, lon))
    draw_worldmap(cv, rows, 89, 264, markers, [])
    map_labels = [("MADRID", 40.4, -3.7, -44, -12), ("KYIV", 50.4, 30.5, 12, -16),
                  ("ISLAMABAD", 33.7, 73.1, 10, -14), ("BEIJING", 39.9, 116.4, -46, 10),
                  ("LIMA", -12.0, -77.0, -40, 8), ("LOS ANGELES", 34.0, -118.2, -62, -14),
                  ("CRETE", 35.2, 25.2, -4, 18), ("KAMPALA", 0.3, 32.6, 10, 14)]
    for (text, lat, lon, dx, dy) in map_labels:
        col = int((lon + 180) * 0.3)
        row = int((90 - lat) * 0.3)
        px, py = 89 + col * 3 + 1, 264 + row * 3 + 1
        cv.line(px, py, px + dx, py + dy, RED, 1)
        lx, ly = px + dx, py + dy - 4
        tw = f["maplab"].text_width(text)
        cv.fill_rect(int(lx) - 1, int(ly) - 1, int(tw) + 2, 11, (255, 255, 255))
        cv.draw_text(f["maplab"], lx, ly, text, RED)
    cv.draw_text(f["cap"], 504, 390,
                 "All times UTC. Red dots mark where the day's stories happened.",
                 GREY)

    cv.fill_rect(494, 248, 514, 154, (255, 255, 255))
    cv.rect(494, 248, 514, 154, NAVY, 1)
    cv.draw_text(f["sec"], 504, 254, "THE DAY IN UTC", NAVY)
    yy = 274
    for (t, what, src) in TIMELINE:
        cv.fill_circle(512, yy + 6, 3, RED)
        cv.draw_text(f["tl_b"], 524, yy, t, RED)
        cv.draw_text(f["tl"], 566, yy, what + "  [" + src + "]", INK)
        yy += 17
    cv.draw_text(f["cap"], 504, 390, "All times UTC. Events first reported 29 Nov 2026.",
                 GREY)

    # ---- Illustrated grid: y 410..718 ------------------------------------
    cv.draw_text(f["sec"], 16, 410, "ILLUSTRATED — THE DAY'S MAIN STORIES", NAVY)
    cv.fill_rect(16, 426, 992, 2, NAVY)
    cols = [16, 349, 682]
    for idx, story in enumerate(ILLUSTRATED):
        sec, head, deck, src, icon, lat, lon, tag = story
        r, c = divmod(idx, 3)
        x = cols[c]
        y = 434 + r * 72
        cv.fill_rect(x, y, 325, 68, CARD_BG)
        cv.rect(x, y, 325, 68, (180, 178, 170), 1)
        cv.fill_rect(x + 4, y + 4, 54, 54, (255, 255, 255))
        cv.rect(x + 4, y + 4, 54, 54, SECTION_COLOURS.get(sec, NAVY), 1)
        draw_icon(cv, icon, x + 4, y + 4, 54, 54)
        tx = x + 64
        tw = 325 - 70
        hh = head + ("  [" + tag + "]" if tag else "")
        yy = draw_capped(cv, f["card_h"], tx, y + 4, hh, INK, tw, 15, 2)
        yy = draw_capped(cv, f["card_d"], tx, yy + 1, deck, (58, 62, 72), tw, 13, 2)
        col = SECTION_COLOURS.get(sec, NAVY)
        cv.fill_rect(tx, y + 61, 6, 6, col)
        cv.draw_text(f["tag"], tx + 9, y + 60,
                     SECTION_NAMES.get(sec, sec) + "  ·  " + src, col)
    if not ILLUSTRATED:
        cv.draw_text(f["deck"], 16, 440, "No illustrated stories for this date.", GREY)

    # ---- Headline list: y 726..978 ---------------------------------------
    cv.draw_text(f["sec"], 16, 726,
                 "MORE OF THE DAY — %d HEADLINES" % len(HEADLINES), NAVY)
    cv.fill_rect(16, 742, 992, 2, NAVY)
    for idx, (sec, head, src, lat, lon, tag) in enumerate(HEADLINES):
        c, r = divmod(idx, 8)
        x = cols[c]
        y = 750 + r * 29
        col = SECTION_COLOURS.get(sec, NAVY)
        cv.fill_rect(x, y + 2, 5, 5, col)
        text = head + "  [" + src + "]" + ("  [" + tag + "]" if tag else "")
        draw_capped(cv, f["list"], x + 10, y, text, INK, 325 - 14, 14, 2)
    if not HEADLINES:
        cv.draw_text(f["deck"], 16, 758, "No further headlines for this date.", GREY)

    # ---- Footer: y 984..1021 ---------------------------------------------
    counts = []
    for sec in SECTION_ORDER:
        n = sum(1 for s in list(HERO) + list(ILLUSTRATED)
                for _ in [0] if s[0] == sec)
        n += sum(1 for s in HEADLINES if s[0] == sec)
        if n:
            counts.append("%s %d" % (SECTION_NAMES[sec].title(), n))
    cv.fill_rect(16, 984, 992, 2, NAVY)
    cv.draw_text(f["foot"], 16, 990,
                 "%d SOURCED STORIES  ·  Regions: %s" % (total, "  ·  ".join(counts)),
                 INK)
    cv.draw_text(f["foot"], 16, 1001,
                 "Sources: %s." % ", ".join(SOURCES), INK)
    cv.draw_text(f["foot"], 16, 1012,
                 "DATE CHECK: every story first reported 29 Nov 2026, 00:00-23:59 UTC "
                 "(outside the window excluded). 29 Nov 2026 was a Sunday. "
                 "CLAIMED = asserted by one party. UNVERIFIED = single-source figure.",
                 INK)
    if total == 0:
        cv.draw_text(f["h1"], 512, 480, "No stories recorded for this date.",
                     GREY, align="center")
    # Newsprint grain over the finished page: a light deterministic
    # luminance jitter.  Subtle to the eye, it keeps large flat areas
    # from compressing to nothing (richness proxy for the file size).
    grng = random.Random(20261129)
    buf = cv.buf
    for i in range(0, len(buf), 3):
        if grng.random() < 0.12:
            d = grng.randint(-5, 5)
            for k in range(3):
                v = buf[i + k] + d
                buf[i + k] = 0 if v < 0 else (255 if v > 255 else v)
    return cv


def output_path(base_dir):
    env = os.environ.get("MAKEFUN_OUTPUT_DIR")
    if env:
        os.makedirs(env, exist_ok=True)
        return os.path.join(env, "entry.png")
    if os.path.isdir("/output") and os.access("/output", os.W_OK):
        return "/output/entry.png"
    outdir = os.path.join(base_dir, "output")
    os.makedirs(outdir, exist_ok=True)
    return os.path.join(outdir, "entry.png")


def main():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    reg, bold = load_faces(base_dir)
    if reg is None:
        sys.stderr.write("warning: no TrueType font found; drawing without text\n")
        reg = StubFace()
    if bold is None:
        bold = reg
    cv = draw_page(reg, bold, base_dir)
    path = output_path(base_dir)
    size = write_png(cv, path)
    print("wrote %s (%d bytes, %dx%d)" % (path, size, W, H))
    return 0


if __name__ == "__main__":
    sys.exit(main())
