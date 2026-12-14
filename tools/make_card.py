"""
Render a Rhino named view as a flat-colour card illustration (TES-card style).

Needs: pip install rhino3dm numpy numba opencv-python-headless pillow pymupdf shapely

Usage:
  python make_card.py model.3dm --view card --out out/xmas_card --width 3508 --aspect 1.414

Outputs <out>.png (print raster), <out>.svg and <out>.ai (CMYK, 148x105 mm, one compound path per
material/tone, PDF-compatible so Illustrator opens it as editable vectors).
Colours: edit the palette / MATERIALS below. Each material has 3 tones:
  [0] faces pointing along world Z (top/underside), [1] faces turned to the left, [2] faces turned to the right.
"""
import argparse, os, re
import numpy as np
import cv2
from PIL import Image
import rhino3dm
import pymupdf
from numba import njit
from shapely.geometry import Polygon
from shapely.ops import unary_union
from shapely import make_valid


@njit(cache=True)
def _grow_regions(Nn, area, adj_ptr, adj_idx, order, cos_max):
    T = Nn.shape[0]
    reg = np.full(T, -1, np.int64); out = np.zeros((T, 3)); stack = np.empty(T, np.int64); members = np.empty(T, np.int64)
    r = 0
    for s in order:
        if reg[s] >= 0: continue
        mx, my, mz = Nn[s, 0] * area[s], Nn[s, 1] * area[s], Nn[s, 2] * area[s]
        reg[s] = r; top = 0; stack[top] = s; top += 1; nm = 0
        while top > 0:
            top -= 1; t = stack[top]; members[nm] = t; nm += 1
            L = np.sqrt(mx * mx + my * my + mz * mz) + 1e-30
            for k in range(adj_ptr[t], adj_ptr[t + 1]):
                u = adj_idx[k]
                if reg[u] >= 0: continue
                if (Nn[u, 0] * mx + Nn[u, 1] * my + Nn[u, 2] * mz) / L >= cos_max:
                    reg[u] = r; stack[top] = u; top += 1
                    mx += Nn[u, 0] * area[u]; my += Nn[u, 1] * area[u]; mz += Nn[u, 2] * area[u]
        L = np.sqrt(mx * mx + my * my + mz * mz) + 1e-30
        for i in range(nm):
            t = members[i]; out[t, 0] = mx / L; out[t, 1] = my / L; out[t, 2] = mz / L
        r += 1
    return out


def face_normals(V, F, N, max_angle):
    """Merge each mesh's triangles into flat faces (neighbours within max_angle of the face's mean direction) and
    return the face's mean normal for every triangle - so rough or finely tessellated surfaces get one tone."""
    span = np.ptp(V, axis=0).max() or 1.0
    q = np.round(V / (span * 1e-7)).astype(np.int64)
    _, vid = np.unique(q, axis=0, return_inverse=True); vid = vid.ravel()
    Fw = vid[F]
    T = len(F)
    e = np.concatenate([Fw[:, [0, 1]], Fw[:, [1, 2]], Fw[:, [2, 0]]]); e.sort(axis=1)
    tri = np.tile(np.arange(T), 3)
    key = e[:, 0] * (vid.max() + 1) + e[:, 1]
    o = np.argsort(key, kind="stable"); key, tri = key[o], tri[o]
    same = np.nonzero(key[1:] == key[:-1])[0]
    a_, b_ = tri[same], tri[same + 1]
    a_, b_ = np.concatenate([a_, b_]), np.concatenate([b_, a_])
    o = np.argsort(a_, kind="stable"); a_, b_ = a_[o], b_[o]
    ptr = np.zeros(T + 1, np.int64); np.add.at(ptr, a_ + 1, 1); ptr = np.cumsum(ptr)
    A, B, C = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    area = np.linalg.norm(np.cross(B - A, C - A), axis=1)
    return _grow_regions(np.ascontiguousarray(N), area, ptr, b_.astype(np.int64), np.argsort(-area), np.cos(np.radians(max_angle)))


# ---- exact hidden-surface removal (see visible_pieces) ----


def _clip_halfplane(poly_pts, a, b, c):
    """Sutherland-Hodgman: keep the part of a convex/simple ring where a*x + b*y + c <= 0."""
    out = []
    n = len(poly_pts)
    for i in range(n):
        p, q = poly_pts[i], poly_pts[(i + 1) % n]
        fp, fq = a * p[0] + b * p[1] + c, a * q[0] + b * q[1] + c
        if fp <= 0: out.append(p)
        if (fp < 0 < fq) or (fq < 0 < fp):
            t = fp / (fp - fq); out.append((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])))
    return out


def _halfplane(bounds, a, b, c, pad=4.0):
    x0, y0, x1, y1 = bounds
    rect = [(x0 - pad, y0 - pad), (x1 + pad, y0 - pad), (x1 + pad, y1 + pad), (x0 - pad, y1 + pad)]
    pts = _clip_halfplane(rect, a, b, c)
    return Polygon(pts) if len(pts) >= 3 else None


def visible_pieces(P2, D, F, idb, tri_piece, near, far, min_area=0.02):
    """Return {piece id: shapely geometry} of exactly visible regions, in the pixel coordinates of P2."""
    T = len(F)
    X = P2[F]                                   # (T,3,2)
    M = np.concatenate([X, np.ones((T, 3, 1))], 2)
    det = np.linalg.det(M)
    ok = np.abs(det) > 1e-6                     # non-degenerate in projection
    coef = np.zeros((T, 3))
    coef[ok] = np.linalg.solve(M[ok], D[F][ok][..., None])[..., 0]
    H, W = idb.shape
    tri_poly = {}

    def poly(t):
        p = tri_poly.get(t)
        if p is None:
            p = Polygon(X[t]); tri_poly[t] = p
        return p

    vis = np.unique(idb[idb >= 0])
    per_piece = {}
    for t in vis:
        if not ok[t]: continue
        pt = poly(t)
        a, b, c = coef[t]
        # near / far clipping as half-planes of the triangle's own depth
        ring = list(X[t])
        ring = _clip_halfplane(ring, -a, -b, near - c)       # keep d >= near
        ring = _clip_halfplane(ring, a, b, c - far) if len(ring) >= 3 else ring   # keep d <= far
        if len(ring) < 3: continue
        pt = Polygon(ring)
        if pt.area < 1e-6: continue
        x0, y0, x1, y1 = pt.bounds
        xi0, yi0 = max(int(np.floor(x0)) - 2, 0), max(int(np.floor(y0)) - 2, 0)
        xi1, yi1 = min(int(np.ceil(x1)) + 3, W), min(int(np.ceil(y1)) + 3, H)
        cand = np.unique(idb[yi0:yi1, xi0:xi1]); cand = cand[(cand >= 0) & (cand != t)]
        occ = []
        for o in cand:
            if not ok[o]: continue
            po = poly(o)
            if not po.intersects(pt): continue
            inter = pt.intersection(po)
            if inter.is_empty or inter.area < 1e-6: continue
            da, db, dc = coef[o] - coef[t]         # o in front where (d_o - d_t) < 0
            bx = inter.bounds
            corners = [da * x + db * y + dc for x in (bx[0], bx[2]) for y in (bx[1], bx[3])]
            if max(abs(v) for v in corners) < 1e-7:  # coplanar: fixed, consistent tie-break
                if o < t: occ.append(inter)
                continue
            if max(corners) < 0: occ.append(inter); continue
            if min(corners) > 0: continue
            hp = _halfplane(bx, da, db, dc)
            if hp is not None:
                part = inter.intersection(hp)
                if not part.is_empty: occ.append(part)
        v = pt.difference(unary_union(occ)) if occ else pt
        if not v.is_empty and v.area > 1e-4:
            per_piece.setdefault(int(tri_piece[t]), []).append(v)
    out = {}
    for k, geoms in per_piece.items():
        g = make_valid(unary_union(geoms))
        polys = [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and p.area >= min_area]
        if polys:
            out[k] = unary_union(polys).simplify(0.02, preserve_topology=True)
    return out


def remove_slivers(geo, width=2.0, keep=()):
    """Merge every part of a piece that is thinner than `width` px into the neighbouring piece it shares the longest
    edge with (or drop it if it only borders empty background). Removes hairline slits and spikes where model parts
    touch or overlap by millimetres, without leaving holes."""
    from shapely.strtree import STRtree
    from shapely.geometry import JOIN_STYLE
    t = width / 2
    keep = set(keep)
    keys = [k for k in geo if k not in keep]
    def polys_only(g):
        ps = [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and not p.is_empty]
        return unary_union(ps) if ps else Polygon()
    opened = {k: polys_only(geo[k].buffer(-t, join_style=JOIN_STYLE.mitre, mitre_limit=8).buffer(t, join_style=JOIN_STYLE.mitre, mitre_limit=8).intersection(geo[k])) for k in keys}
    frags = []
    for k in keys:
        rest = geo[k].difference(opened[k])
        for p in getattr(rest, "geoms", [rest]):
            if p.geom_type == "Polygon" and p.area > 1e-6: frags.append((k, p))
    live = [k for k in keys if not opened[k].is_empty]
    tree = STRtree([opened[k] for k in live])
    add = {}
    for owner, f in frags:
        fb = f.buffer(0.05)
        best, best_len = None, 0.0
        for i in tree.query(fb):
            k = live[i]; L = opened[k].boundary.intersection(fb).length
            if k == owner: L *= 0.999          # ties go to the neighbour
            if L > best_len: best, best_len = k, L
        if best is not None: add.setdefault(best, []).append(f)
    out = {k: geo[k] for k in keep if k in geo}
    for k in keys:
        g = opened[k]
        if k in add: g = unary_union([g, *add[k]])
        g = make_valid(g)
        polys = [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and p.area > 0.05]
        if polys: out[k] = unary_union(polys).simplify(0.02, preserve_topology=True)
    return out


def to_path(geom, fmt="{:.2f}"):
    parts = []
    for p in getattr(geom, "geoms", [geom]):
        if p.geom_type != "Polygon": continue
        for ring in [p.exterior, *p.interiors]:
            cs = list(ring.coords)[:-1]
            if len(cs) < 3: continue
            parts.append("M" + "L".join(f"{fmt.format(x)},{fmt.format(y)}" for x, y in cs) + "Z")
    return "".join(parts)



@njit(cache=True)
def raster(P, D, F, W, H, near, far):
    zb = np.full((H, W), np.inf); idb = np.full((H, W), -1, np.int64)
    for t in range(F.shape[0]):
        a, b, c = F[t]
        x0, y0, x1, y1, x2, y2 = P[a,0], P[a,1], P[b,0], P[b,1], P[c,0], P[c,1]
        area = (x1-x0)*(y2-y0) - (x2-x0)*(y1-y0)
        if abs(area) < 1e-12: continue
        xmin = max(int(np.floor(min(x0,x1,x2))), 0); xmax = min(int(np.ceil(max(x0,x1,x2))), W-1)
        ymin = max(int(np.floor(min(y0,y1,y2))), 0); ymax = min(int(np.ceil(max(y0,y1,y2))), H-1)
        for y in range(ymin, ymax+1):
            py = y + 0.5
            for x in range(xmin, xmax+1):
                px = x + 0.5
                w0 = ((x1-px)*(y2-py) - (x2-px)*(y1-py)) / area
                w1 = ((x2-px)*(y0-py) - (x0-px)*(y2-py)) / area
                w2 = 1 - w0 - w1
                if w0 < -1e-9 or w1 < -1e-9 or w2 < -1e-9: continue
                z = w0*D[a] + w1*D[b] + w2*D[c]
                if z < near or z > far: continue
                if z < zb[y, x]:
                    zb[y, x] = z; idb[y, x] = t
    return zb, idb

# House palette, taken from the card sources (source/*/*.ai):
#   background #DE9293, white #F9F2F2, light pink #F8CCCC, red #E4494A, dark red #A7312F
BG, WHITE, PINK, RED, DARK = "#DE9293", "#F9F2F2", "#F8CCCC", "#E4494A", "#A7312F"
# exact CMYK swatches from Weihnachtskarte_TES_2.ai (Coated FOGRA39), used for the .ai output
CMYK = {BG: (0.113, 0.512, 0.336, 0.012), WHITE: (0.023, 0.063, 0.043, 0), PINK: (0.004, 0.27, 0.145, 0),
        RED: (0.031, 0.824, 0.656, 0), DARK: (0.238, 0.898, 0.785, 0.191)}
BACKGROUND = BG

# first matching regex (against the Rhino layer full path) wins
MATERIALS = [
    (r"TES::Element \d::Layer 0[1357]$", "tes_white", [WHITE, RED, DARK]),
    (r"TES::Element \d::Layer 0[246]$",  "tes_pink",  [PINK, RED, DARK]),
    (r"stahl",                           "steel",     [DARK, DARK, DARK]),
    (r"lehm",                            "clay",      [RED, DARK, DARK]),
    (r"Opferlatten",                     "battens",   [WHITE, RED, DARK]),
    (r"^TES",                            "tes_other", [PINK, RED, DARK]),
    (r"St.tzen|aufh.ngung",              "columns",   [PINK, PINK, DARK]),
    (r"dachsparren",                     "rafters",   [WHITE, PINK, BG]),
    (r"^dach",                           "roof",      [PINK, BG, DARK]),
    (r"fassade|W.nde",                   "facade",    [WHITE, PINK, BG]),
    (r"Fundament|boden",                 "ground",    [BG, RED, DARK]),
    (r".*",                              "other",     [WHITE, PINK, BG]),
]


def hex2rgb(h):
    h = h.lstrip("#"); return np.array([int(h[i:i+2], 16) for i in (0, 2, 4)], np.uint8)


def load(path, view_name, hide=()):
    m = rhino3dm.File3dm.Read(path)
    layers = list(m.Layers); by_id = {str(l.Id): l for l in layers}

    def visible(l):
        while l is not None:
            if not l.Visible: return False
            l = by_id.get(str(l.ParentLayerId))
        return True

    parts = []
    for oi, o in enumerate(m.Objects):
        a = o.Attributes; layer = layers[a.LayerIndex]
        if not a.Visible or not visible(layer): continue
        if any(re.search(h, layer.FullPath) for h in hide): continue
        g = o.Geometry; t = type(g).__name__
        if t == "Extrusion": meshes = [g.GetMesh(rhino3dm.MeshType.Any)]
        elif t == "Brep": meshes = [f.GetMesh(rhino3dm.MeshType.Any) for f in g.Faces]
        elif t == "Mesh": meshes = [g]
        else: continue
        for mm in meshes:
            if mm is None or len(mm.Faces) == 0: continue
            V = np.array([[v.X, v.Y, v.Z] for v in mm.Vertices], float)
            F = []
            for k in range(len(mm.Faces)):
                f = mm.Faces[k]; F.append((f[0], f[1], f[2]))
                if f[2] != f[3]: F.append((f[0], f[2], f[3]))
            parts.append((layer.FullPath, V, np.array(F, np.int64), oi))
    nv = [v for v in m.NamedViews if v.Name.lower() == view_name.lower()]
    if not nv: raise SystemExit(f"view '{view_name}' not found; have: {[v.Name for v in m.NamedViews]}")
    vp = nv[0].Viewport
    if not vp.IsParallelProjection: print("warning: view is perspective; rendering it as parallel")
    P = lambda p: np.array([p.X, p.Y, p.Z])
    load.guids = {oi: str(o.Attributes.Id).replace('-', '') for oi, o in enumerate(m.Objects)}
    return parts, dict(cam=P(vp.CameraLocation), dir=P(vp.CameraDirection), up=P(vp.CameraUp), fr=vp.GetFrustum())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model"); ap.add_argument("--view", default="card")
    ap.add_argument("--out", default="xmas_card"); ap.add_argument("--width", type=int, default=3508)
    ap.add_argument("--aspect", type=float, default=148/105, help="w/h; 0 = keep the Rhino view's own aspect")
    ap.add_argument("--zoom", type=float, default=1.0, help=">1 zooms in")
    ap.add_argument("--no-clip", action="store_true", help="ignore the view's near/far clipping")
    ap.add_argument("--gap-mode", choices=["move", "shrink"], default="move",
                    help="move: layers move apart (stack gets taller); shrink: layers stay, each board gets thinner from below by the gap")
    ap.add_argument("--keep-slot-walls", action="store_true",
                    help="keep the side walls of the short crossing boards (Layer 02/04/06) inside the slots between their ends; "
                         "by default they are left out because, cut by the board below, they read as triangle artefacts")
    ap.add_argument("--config", help="JSON file with this card's colours: {\"materials\": [[layer regex, name, [face, left, right]], ...], "
                    "\"hide\": [layer regex, ...], \"background\": colour}; colours as #hex or WHITE/PINK/BG/RED/DARK. "
                    "Default: the Terra Habita materials below")
    ap.add_argument("--face-angle", type=float, default=None,
                    help="merge neighbouring triangles into flat faces up to this angle (deg) before choosing tones; "
                         "use ~35 for rough or round meshes; 0 = off (default, or the config's face_angle)")
    ap.add_argument("--stable-ids", action=argparse.BooleanOptionalAction, default=None,
                    help="name pieces after the Rhino object id (survives reordering/edits in Rhino) instead of the object's "
                         "position; default: on with --config, off otherwise (keeps the Terra Habita editors' numbering)")
    ap.add_argument("--min-width", type=float, default=2.0,
                    help="pieces or parts thinner than this (px at --width) are merged into a neighbour; 0 keeps everything")
    ap.add_argument("--explode", type=float, default=0.0,
                    help="gap in model units (m) between the TES layers Layer 01..07: the top layer stays, each layer below "
                         "moves down one more gap, so a strip of each layer's underside shows (e.g. 0.015)")
    a = ap.parse_args()

    global MATERIALS, BACKGROUND
    hide, keep_small = [], []
    if a.config:
        import json
        cfg = json.load(open(a.config, encoding="utf-8"))
        named = {"WHITE": WHITE, "PINK": PINK, "BG": BG, "RED": RED, "DARK": DARK}
        cc = lambda c: named.get(c, c)
        MATERIALS = [(rx, name, [cc(c) for c in tones]) for rx, name, tones in cfg["materials"]]
        if not any(rx in (".*", "") for rx, _, _ in MATERIALS): MATERIALS.append((r".*", "other", [WHITE, PINK, BG]))
        BACKGROUND = cc(cfg.get("background", BACKGROUND)); hide = cfg.get("hide", [])
        if a.face_angle is None: a.face_angle = cfg.get("face_angle", 0)
        keep_small = cfg.get("keep_small", [])
    parts, view = load(a.model, a.view, hide)
    if a.stable_ids is None: a.stable_ids = bool(a.config)
    all_objects = np.array(sorted(set(p[3] for p in parts)))   # fixed numbering of pieces, whatever is dropped later
    moved_ids = set()
    if a.explode and a.gap_mode == "shrink":
        # each board of Layer 01..07 keeps its top and loses `explode` from its underside -> a gap under every layer
        moved, moved_ids = [], set()
        for path, V, F, oi in parts:
            if re.match(r"TES::Element \d+::Layer 0\d$", path):
                V = V.copy(); z0, z1 = V[:, 2].min(), V[:, 2].max(); h = z1 - z0
                if h > a.explode * 1.2:
                    V[:, 2] = z1 - (z1 - V[:, 2]) * (h - a.explode) / h; moved_ids.add(len(moved))
            moved.append((path, V, F, oi))
        parts = moved
    elif a.explode:
        # pull the TES stack apart: Layer 0n moves down (7-n) gaps; battens, clay and base one more (gap under Layer 01); steel with Layer 01
        moved, moved_ids = [], set()
        for path, V, F, oi in parts:
            m = re.match(r"TES::Element \d+::Layer 0(\d)$", path)
            n = int(m.group(1)) if m else (0 if re.match(r"^TES($|::Element \d+::(lehm|Opferlatten)$)", path)
                                             else 1 if re.match(r"^TES::Element \d+::Layer 02::stahl$", path) else None)
            if n is not None:
                V = V.copy(); V[:, 2] -= (7 - n) * a.explode; moved_ids.add(len(moved))
            moved.append((path, V, F, oi))
        parts = moved
    if not a.keep_slot_walls:
        view_dir = view["dir"] / np.linalg.norm(view["dir"])
        # drop the long side walls of the crossing boards (even layers) unless they lie on the outer face of the element
        ext = {}
        for path, V, F, oi in parts:
            m = re.match(r"(TES::Element \d+)::Layer 0[246]$", path)
            if m:
                e = ext.setdefault(m.group(1), [np.inf, -np.inf, np.inf, -np.inf])
                e[0] = min(e[0], V[:, 0].min()); e[1] = max(e[1], V[:, 0].max()); e[2] = min(e[2], V[:, 1].min()); e[3] = max(e[3], V[:, 1].max())
        culled, kept = 0, []
        for path, V, F, oi in parts:
            m = re.match(r"(TES::Element \d+)::Layer 0[246]$", path)
            if m and len(F):
                e = ext[m.group(1)]; sx, sy = np.ptp(V[:, 0]), np.ptp(V[:, 1])
                ax = 0 if sy > sx else 1                 # walls of a board running along y face +-x (and vice versa)
                A_, B_, C_ = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
                Nn = np.cross(B_ - A_, C_ - A_); Nn /= np.linalg.norm(Nn, axis=1, keepdims=True) + 1e-15
                pos = (A_[:, ax] + B_[:, ax] + C_[:, ax]) / 3
                lo, hi = (e[0], e[1]) if ax == 0 else (e[2], e[3])
                wall = (np.abs(Nn[:, ax]) > 0.9) & (pos > lo + 1e-3) & (pos < hi - 1e-3)
                # and the faces turned away from the camera (boards are closed boxes: outward = away from the centroid),
                # so where a wall is gone you look past the board instead of into it
                cen = V.mean(0); tc = (A_ + B_ + C_) / 3
                outward = np.where((((tc - cen) * Nn).sum(1) < 0)[:, None], -Nn, Nn)
                back = (outward @ view_dir) > 1e-6
                drop = wall | back
                culled += int(drop.sum()); F = F[~drop]
            kept.append((path, V, F, oi))
        parts = [p for p in kept if len(p[2])]
        print(f"slot walls / back faces of crossing boards left out: {culled} triangles")
    mats = []
    for path, V, F, _ in parts:
        for rx, name, tones in MATERIALS:
            if re.search(rx, path): mats.append(name); break
    mat_names = [m[1] for m in MATERIALS]; mat_tones = {m[1]: m[2] for m in MATERIALS}

    d = view["dir"] / np.linalg.norm(view["dir"])
    u = view["up"] - d * (view["up"] @ d); u /= np.linalg.norm(u)
    r = np.cross(d, u)
    fr = view["fr"]
    fw = (fr["right"] - fr["left"]) / a.zoom; fh = (fr["top"] - fr["bottom"]) / a.zoom
    if a.aspect:
        if fw / fh < a.aspect: fw = fh * a.aspect
        else: fh = fw / a.aspect
    W = a.width; H = int(round(W * fh / fw))
    cx = (fr["right"] + fr["left"]) / 2; cy = (fr["top"] + fr["bottom"]) / 2

    V = np.concatenate([p[1] for p in parts]); offs = np.cumsum([0] + [len(p[1]) for p in parts])
    F = np.concatenate([p[2] + offs[i] for i, p in enumerate(parts)])
    owner = np.concatenate([np.full(len(p[2]), i) for i, p in enumerate(parts)])
    rel = V - view["cam"]
    P2 = np.stack([((rel @ r) - cx) / fw * W + W / 2, H / 2 - ((rel @ u) - cy) / fh * H], 1)
    near, far = (-1e18, 1e18) if a.no_clip else (fr["near"], fr["far"])
    # moved (exploded) parts sit 0.1 mm further back, so faces they now share a plane with (e.g. columns) win instead of z-fighting
    bias = np.concatenate([np.full(len(p[1]), 1e-4 if i in moved_ids else 0.0) for i, p in enumerate(parts)])
    Dep = rel @ d + bias
    _, idb = raster(P2, Dep, F, W, H, near, far)

    # tone per triangle: 0 = normal along world Z, else left/right in screen space
    A, B, C = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    N = np.cross(B - A, C - A); N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-15
    N[(N @ d) > 0] *= -1
    if a.face_angle:
        import time as _t; _t0 = _t.time(); N = face_normals(V, F, N, a.face_angle); print(f"flat faces: {_t.time() - _t0:.1f}s")
    tone = np.where(np.abs(N[:, 2]) > 0.7, 0, np.where(N @ r < 0, 1, 2))
    tri_label = np.array([mat_names.index(mats[o]) for o in owner]) * 3 + tone
    label = np.where(idb >= 0, tri_label[np.maximum(idb, 0)], -1)
    # piece = one Rhino object seen from one side -> individually selectable in the SVG / editor
    obj_of_tri = np.array([p[3] for p in parts])[owner]
    obj_rank = np.searchsorted(all_objects, obj_of_tri)
    tri_piece = obj_rank * 3 + tone
    piece = np.where(idb >= 0, tri_piece[np.maximum(idb, 0)], -1)

    # raster PNG
    lut = np.array([hex2rgb(mat_tones[n][t]) for n in mat_names for t in range(3)])
    img = np.empty((H, W, 3), np.uint8); img[:] = hex2rgb(BACKGROUND)
    img[label >= 0] = lut[label[label >= 0]]
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    Image.fromarray(img).save(a.out + ".png", dpi=(W / (148 / 25.4),) * 2)

    # exact vector geometry per piece (no tracing): straight edges, neighbours share identical edges
    import time; t0 = time.time()
    geo = visible_pieces(P2, Dep, F, idb, tri_piece, near, far)
    if a.min_width > 0:
        small_ok = {mat_names.index(n) for n in keep_small if n in mat_names}
        keep = [int(p) for p, l in zip(tri_piece, tri_label) if l // 3 in small_ok]
        geo = remove_slivers(geo, a.min_width * W / 3508, keep)
    if os.environ.get('MC_DUMP'):
        import pickle; pickle.dump(dict(P2=P2, Dep=Dep, F=F, tri_piece=tri_piece, tri_label=tri_label, near=near, far=far, W=W, H=H, idb=idb, mat_names=mat_names, geo=geo, owner=owner, parts_paths=[p[0] for p in parts]), open(os.environ['MC_DUMP'], 'wb'))
    piece_label = {}
    for tp, tl in zip(tri_piece, tri_label): piece_label.setdefault(int(tp), int(tl))
    pieces = {}  # group -> list of (piece id, colour, d)
    by_label = {}
    for k in sorted(geo):
        lab = piece_label[k]; name, t = mat_names[lab // 3], lab % 3; col = mat_tones[name][t]
        pieces.setdefault(f"{name}_{['face', 'left', 'right'][t]}", []).append((k, col, to_path(geo[k])))
        by_label.setdefault(lab, []).append(geo[k])
    regions = []  # merged per material/side for the .ai: (group name, colour, [rings])
    for lab, gs in sorted(by_label.items()):
        name, t = mat_names[lab // 3], lab % 3; g = unary_union(gs)
        rings = [np.array(r.coords)[:-1] for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" for r in [p.exterior, *p.interiors]]
        regions.append((f"{name}_{['face', 'left', 'right'][t]}", mat_tones[name][t], rings))
    print(f"exact geometry: {len(geo)} pieces in {time.time() - t0:.1f}s")
    if a.stable_ids:
        short = {}
        for oi in all_objects:
            g = load.guids[int(oi)]; n = 8
            while g[:n] in short.values(): n += 2
            short[int(oi)] = g[:n]
        pid = lambda k: "o" + short[int(all_objects[k // 3])] + "flr"[k % 3]
    else:
        pid = lambda k: f"p{k}"
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="148mm" height="{round(148 * H / W)}mm">',
           f'<rect id="background" width="{W}" height="{H}" fill="{BACKGROUND}"/>']
    for gname in sorted(pieces):
        out.append(f'<g id="{gname}">')
        for k, col, d_ in pieces[gname]:
            out.append(f'<path id="{pid(k)}" fill="{col}" fill-rule="evenodd" d="{d_}"/>')
        out.append('</g>')
    out.append("</svg>")
    open(a.out + ".svg", "w").write("\n".join(out))
    print(sum(len(v) for v in pieces.values()), "pieces in svg")

    # .ai (PDF-compatible, CMYK): artboard 148 mm wide, height from aspect (105 mm for A6)
    pw = 148 / 25.4 * 72; ph = round(148 * H / W) / 25.4 * 72; s, sy = pw / W, ph / H
    doc = pymupdf.open(); page = doc.new_page(width=pw, height=ph)
    cmyk = lambda h: CMYK.get(h.upper()) or tuple(1 - c / 255 for c in hex2rgb(h)) + (0,)
    page.draw_rect(page.rect, color=None, fill=cmyk(BACKGROUND), oc=doc.add_ocg("background"))
    for gname, col, polys in regions:
        sh = page.new_shape()
        for c in polys:
            sh.draw_polyline([pymupdf.Point(x * s, y * sy) for x, y in c] + [pymupdf.Point(c[0][0] * s, c[0][1] * sy)])
        sh.finish(color=None, fill=cmyk(col), even_odd=True, closePath=True, oc=doc.add_ocg(gname))
        sh.commit()
    doc.set_metadata({"title": os.path.basename(a.out), "creator": "make_card.py"})
    doc.save(a.out + ".ai", garbage=3, deflate=True)

    used = sorted(set(mats)); print(f"{W}x{H}px  materials: {used}")


if __name__ == "__main__":
    main()
