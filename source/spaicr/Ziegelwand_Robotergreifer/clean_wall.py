"""Replace the weathered (noise-displaced) wall of the SPAICR scene with clean, geometric parts.

Each part is fitted to the object as it is in the Rhino file (so edits made in Rhino are kept):
- bricks (Ziegel_*): sharp 235 x 113 x 70 mm boxes on the brick's own axes
- bed joints (Moertel_Lagerfuge_*): clean curved strips (circle fitted to the plan)
- head joints (Moertel_Stossfuge_*): straight trapezoid blocks
- mortar spots (layer Moertelreste): removed
Everything else (robot, views, layers) is kept. Only objects that are still in the model are rebuilt.

usage: python clean_wall.py Ziegelwand_Robotergreifer_reduced.3dm Ziegelwand_Robotergreifer_clean.3dm
"""
import math, re, sys
import numpy as np
import rhino3dm as r

R = 820
TH0 = .06
STEP = 247 / R
ANGLES = [TH0 + i * STEP for i in range(-3, 4)]
DIMS = (235, 113, 70)


def arc(th, z=0, rad=R): return (rad * math.sin(th), R - rad * math.cos(th), z)


def transform(p, center, ang):
    x, y, z = p; c = math.cos(ang); s = math.sin(ang)
    return (center[0] + c * x - s * y, center[1] + s * x + c * y, center[2] + z)


def row_angles(row): return [a + (STEP / 2 if row % 2 == 0 else 0) for a in ANGLES]


def box_mesh(corners):
    """corners: 8 points, bottom 0-3 then top 4-7 (same order). Flat-shaded, outward faces."""
    m = r.Mesh()
    faces = [[0, 3, 2, 1], [4, 5, 6, 7], [0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7]]
    cen = np.mean(corners, 0)
    for f in faces:
        pts = [np.array(corners[k], float) for k in f]
        n = np.cross(pts[1] - pts[0], pts[2] - pts[0])
        if np.dot(n, np.mean(pts, 0) - cen) < 0: pts.reverse()
        b = len(m.Vertices)
        for p in pts: m.Vertices.Add(*p)
        m.Faces.AddFace(b, b + 1, b + 2, b + 3)
    m.Normals.ComputeNormals(); m.Compact()
    return m


def brick_corners(center, ang, tilt_deg=0.0):
    hx, hy, hz = (d / 2 for d in DIMS)
    t = math.radians(tilt_deg); ct, st = math.cos(t), math.sin(t)
    out = []
    for z in (-hz, hz):
        for x, y in ((-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)):
            # tilt about local Y (Blender Matrix.Rotation(t,3,'Y'))
            xx, zz = ct * x + st * z, -st * x + ct * z
            out.append(transform((xx, y, zz), center, ang))
    return out


def bed_joint(row, nu=180):
    aa = row_angles(row)
    lo, hi = aa[0] - STEP * .51, aa[-1] + STEP * .51
    z0, z1 = row * 82 - 13, row * 82
    ths = [lo + (hi - lo) * i / nu for i in range(nu + 1)]
    m = r.Mesh()

    def quad(a, b, c, d):
        k = len(m.Vertices)
        for p in (a, b, c, d): m.Vertices.Add(*p)
        m.Faces.AddFace(k, k + 1, k + 2, k + 3)
    for i in range(nu):
        a, b = ths[i], ths[i + 1]
        quad(arc(a, z1, R - 54), arc(a, z1, R + 54), arc(b, z1, R + 54), arc(b, z1, R - 54))   # top
        quad(arc(a, z0, R - 54), arc(b, z0, R - 54), arc(b, z0, R + 54), arc(a, z0, R + 54))   # bottom
        quad(arc(a, z0, R + 54), arc(b, z0, R + 54), arc(b, z1, R + 54), arc(a, z1, R + 54))   # outer
        quad(arc(a, z0, R - 54), arc(a, z1, R - 54), arc(b, z1, R - 54), arc(b, z0, R - 54))   # inner
    for th in (lo, hi):
        quad(arc(th, z0, R - 54), arc(th, z0, R + 54), arc(th, z1, R + 54), arc(th, z1, R - 54))
    m.Normals.ComputeNormals(); m.Compact()
    return m


def head_joint(row, i):
    aa = row_angles(row); a, b = aa[i - 1], aa[i]
    corners = []
    for z in (row * 82 - 1, row * 82 + 71):
        for th, x, y in ((a, 118, -54), (b, -118, -54), (b, -118, 54), (a, 118, 54)):
            corners.append(transform((x, y, z), arc(th), th))
    return box_mesh(corners)


def fit_brick(V):
    """Oriented box from the weathered brick: PCA axes, mid of the extents, nominal brick size."""
    c = V.mean(0); _, _, Vt = np.linalg.svd(V - c, full_matrices=False)
    ax = Vt                                   # rows: main axes, longest first
    proj = (V - c) @ ax.T
    mid = c + ((proj.min(0) + proj.max(0)) / 2) @ ax
    dims = sorted(DIMS, reverse=True)
    corners = []
    for sz in (-1, 1):
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            corners.append(mid + ax[0] * sx * dims[0] / 2 + ax[1] * sy * dims[1] / 2 + ax[2] * sz * dims[2] / 2)
    # keep "bottom" = lower z for a tidy box (box_mesh fixes the winding anyway)
    return box_mesh(corners)


def fit_head_joint(V):
    """Straight trapezoid prism: 4-corner outline of the footprint, flat bottom and top."""
    import cv2
    z0, z1 = np.percentile(V[:, 2], 1), np.percentile(V[:, 2], 99)
    xy = V[:, :2].astype(np.float32)
    hull = cv2.convexHull(xy)
    peri = cv2.arcLength(hull, True); eps = 0.01 * peri
    quad = cv2.approxPolyDP(hull, eps, True)
    lo, hi = 0.0, 0.2 * peri
    for _ in range(60):                       # bisect the tolerance until the outline has exactly 4 corners
        quad = cv2.approxPolyDP(hull, eps, True)
        if len(quad) == 4: break
        if len(quad) > 4: lo = eps
        else: hi = eps
        eps = (lo + hi) / 2
    q = quad.reshape(-1, 2) if len(quad) == 4 else cv2.boxPoints(cv2.minAreaRect(hull))
    corners = [(x, y, z0) for x, y in q] + [(x, y, z1) for x, y in q]
    return box_mesh(corners)


def fit_bed_joint(V, nu=180):
    """Clean curved strip: circle fitted to the plan, radii/angles/heights from the mesh."""
    x, y = V[:, 0], V[:, 1]
    A = np.c_[2 * x, 2 * y, np.ones_like(x)]; sol = np.linalg.lstsq(A, x * x + y * y, rcond=None)[0]
    cx, cy = sol[0], sol[1]
    rad = np.hypot(x - cx, y - cy); th = np.unwrap(np.arctan2(y - cy, x - cx))
    r0, r1 = np.percentile(rad, 0.5), np.percentile(rad, 99.5)
    t0, t1 = th.min(), th.max()
    z0, z1 = np.percentile(V[:, 2], 1), np.percentile(V[:, 2], 99)
    P = lambda t, rr, z: (cx + rr * math.cos(t), cy + rr * math.sin(t), z)
    ths = [t0 + (t1 - t0) * i / nu for i in range(nu + 1)]
    m = r.Mesh()

    def quad(*pts):
        k = len(m.Vertices)
        for p in pts: m.Vertices.Add(*p)
        m.Faces.AddFace(k, k + 1, k + 2, k + 3)
    for i in range(nu):
        a, b = ths[i], ths[i + 1]
        quad(P(a, r0, z1), P(b, r0, z1), P(b, r1, z1), P(a, r1, z1))
        quad(P(a, r0, z0), P(a, r1, z0), P(b, r1, z0), P(b, r0, z0))
        quad(P(a, r1, z0), P(a, r1, z1), P(b, r1, z1), P(b, r1, z0))
        quad(P(a, r0, z0), P(b, r0, z0), P(b, r0, z1), P(a, r0, z1))
    for t in (t0, t1):
        quad(P(t, r0, z0), P(t, r1, z0), P(t, r1, z1), P(t, r0, z1))
    m.Normals.ComputeNormals(); m.Compact()
    return m


def rebuild(name, V):
    if name.startswith("Ziegel"): return fit_brick(V)
    if name.startswith("Moertel_Lagerfuge"): return fit_bed_joint(V)
    if name.startswith("Moertel_Stossfuge"): return fit_head_joint(V)
    return None


def bbox(mesh):
    V = np.array([[v.X, v.Y, v.Z] for v in mesh.Vertices]); return V.min(0), V.max(0)


def main(src, dst):
    model = r.File3dm.Read(src)
    layers = list(model.Layers)
    todo = []
    for o in model.Objects:
        path = layers[o.Attributes.LayerIndex].FullPath
        if path == "01_Wand::Moertelreste": todo.append((o, None, "remove")); continue
        if path.startswith("01_Wand"):
            V = np.array([[v.X, v.Y, v.Z] for v in o.Geometry.Vertices])
            new = rebuild(o.Attributes.Name, V)
            if new is None: print("left as is:", o.Attributes.Name); continue
            (a0, a1), (b0, b1) = bbox(o.Geometry), bbox(new)
            dev = max(np.abs(a0 - b0).max(), np.abs(a1 - b1).max())
            if dev > 8: print(f"check {o.Attributes.Name}: bounding box moved {dev:.1f} mm")
            todo.append((o, new, "replace"))
    n_rep = n_rem = 0
    for o, new, what in todo:
        attr = o.Attributes.Duplicate() if hasattr(o.Attributes, "Duplicate") else o.Attributes
        oid = o.Attributes.Id
        if what == "replace":
            model.Objects.AddMesh(new, attr); n_rep += 1
        else:
            n_rem += 1
        model.Objects.Delete(oid)
    model.Write(dst, 8)
    print(f"rebuilt {n_rep} wall parts, removed {n_rem} mortar spots -> {dst}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
