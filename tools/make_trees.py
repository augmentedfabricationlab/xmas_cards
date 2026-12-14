"""Build animated AR trees for the SPAICR and TerraHabita cards.

Both trees share the TES tree's frame (Z up, base at z~0.008, same height),
so the A-Frame pages can keep scale="50 50 50" and position="0 0 -0.1".

Each part carries a baked glTF animation (one clip, "build_loop", 12.5 s):
finished tree -> pieces lift off one by one -> pieces drop in one by one -> hold -> short pause, looping seamlessly.
Play it in A-Frame with aframe-extras: animation-mixer="clip: build_loop; loop: repeat".

usage: python make_trees.py <tree_tes_2.gltf> <out_dir>
"""
import base64, json, math, sys, os
import numpy as np

T_LOOP = 12.5
# loop starts with the finished tree: hold, lift off one by one (top first), rebuild one by one (bottom up), hold
D0, D1 = 1.5, 4.7        # pieces lift off one after another (last placed first)
A0, A1 = 5.5, 10.2       # pieces drop in one after another (bottom up)
DROP, DUR_IN, DUR_OUT = 0.010, 0.45, 0.45


def simple_track(c, q, rank, n):
    """Fall straight down from above (gravity), later lift straight up and vanish."""
    c = np.asarray(c, float); q = tuple(q)
    t_in = A0 + (A1 - A0 - DUR_IN) * rank / max(1, n - 1)
    t_out = D0 + (D1 - D0 - DUR_OUT) * (1 - rank / max(1, n - 1))

    def pose_in(e):
        return (tuple(c + [0, 0, DROP * (1 - e * e)]), q, max(TINY, min(1.0, e * 4)))

    def pose_out(e):
        sc = 1.0 if e < 0.6 else max(TINY, 1 - smooth((e - 0.6) / 0.4))
        return (tuple(c + [0, 0, DROP * e * e]), q, sc)
    return build_track(t_in, DUR_IN, t_out, DUR_OUT, pose_in, (tuple(c), q, 1.0), pose_out)


def add_root(w, tracks, z_base):
    """Parent everything under one root pivoting at the tree base."""
    kids = list(w.g['scenes'][0]['nodes'])
    for k in kids: w.g['nodes'][k]['translation'][2] -= z_base
    for tr in tracks: tr[2][:, 2] -= z_base
    w.g['nodes'].append({'name': 'tree', 'translation': [0, 0, z_base], 'children': kids})
    root = len(w.g['nodes']) - 1; w.g['scenes'][0]['nodes'] = [root]
NS = 10  # samples per eased move


# ---------------------------------------------------------------- glTF reading
CT = {5126: np.float32, 5123: np.uint16, 5125: np.uint32, 5121: np.uint8}
NC = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4}


def load(path):
    g = json.load(open(path))
    bufs = [base64.b64decode(b['uri'].split(',', 1)[1]) for b in g['buffers']]

    def acc(i):
        a = g['accessors'][i]; bv = g['bufferViews'][a['bufferView']]
        off = bv.get('byteOffset', 0) + a.get('byteOffset', 0); n = NC[a['type']]
        arr = np.frombuffer(bufs[bv['buffer']], dtype=CT[a['componentType']], count=a['count'] * n, offset=off)
        return arr.reshape(-1, n) if n > 1 else arr

    def bv_bytes(i):
        bv = g['bufferViews'][i]; o = bv.get('byteOffset', 0)
        return bufs[bv['buffer']][o:o + bv['byteLength']]
    return g, acc, bv_bytes


# ---------------------------------------------------------------- glTF writing
class Writer:
    def __init__(self):
        self.bin = bytearray(); self.g = {
            'asset': {'version': '2.0', 'generator': 'xmas_cards make_trees.py'},
            'scene': 0, 'scenes': [{'nodes': []}], 'nodes': [], 'meshes': [], 'materials': [],
            'accessors': [], 'bufferViews': [], 'buffers': []}

    def view(self, data, target=None):
        while len(self.bin) % 4: self.bin += b'\0'
        bv = {'buffer': 0, 'byteOffset': len(self.bin), 'byteLength': len(data)}
        if target: bv['target'] = target
        self.bin += data; self.g['bufferViews'].append(bv); return len(self.g['bufferViews']) - 1

    def accessor(self, arr, minmax=False, target=None):
        arr = np.ascontiguousarray(arr)
        if arr.dtype == np.float64: arr = arr.astype(np.float32)
        ct = {np.dtype(np.float32): 5126, np.dtype(np.uint32): 5125, np.dtype(np.uint16): 5123}[arr.dtype]
        typ = {1: 'SCALAR', 2: 'VEC2', 3: 'VEC3', 4: 'VEC4'}[1 if arr.ndim == 1 else arr.shape[1]]
        a = {'bufferView': self.view(arr.tobytes(), target), 'componentType': ct, 'count': len(arr), 'type': typ}
        if minmax:
            a['min'] = np.atleast_1d(arr.min(0)).tolist(); a['max'] = np.atleast_1d(arr.max(0)).tolist()
        self.g['accessors'].append(a); return len(self.g['accessors']) - 1

    def mesh(self, pos, nrm, idx, mat, uv=None, name=None):
        at = {'POSITION': self.accessor(pos.astype(np.float32), True, 34962),
              'NORMAL': self.accessor(nrm.astype(np.float32), target=34962)}
        if uv is not None: at['TEXCOORD_0'] = self.accessor(uv.astype(np.float32), target=34962)
        idx = idx.astype(np.uint16 if pos.shape[0] < 65535 else np.uint32)
        m = {'primitives': [{'attributes': at, 'indices': self.accessor(idx, target=34963), 'material': mat}]}
        if name: m['name'] = name
        self.g['meshes'].append(m); return len(self.g['meshes']) - 1

    def node(self, mesh, t, r, s=1.0, name=None):
        n = {'mesh': mesh, 'translation': [float(x) for x in t], 'rotation': [float(x) for x in r]}
        if s != 1.0: n['scale'] = [s, s, s]
        if name: n['name'] = name
        self.g['nodes'].append(n); self.g['scenes'][0]['nodes'].append(len(self.g['nodes']) - 1)
        return len(self.g['nodes']) - 1

    def animation(self, tracks, name='build_loop'):
        """tracks: list of (node, times, T(n,3), R(n,4), S(n,3)); shared time accessors reused."""
        anim = {'name': name, 'samplers': [], 'channels': []}
        tcache = {}
        for node, times, T, R, S in tracks:
            key = times.tobytes()
            if key not in tcache: tcache[key] = self.accessor(times.astype(np.float32), True)
            ti = tcache[key]
            for path, data in (('translation', T), ('rotation', R), ('scale', S)):
                anim['samplers'].append({'input': ti, 'output': self.accessor(data.astype(np.float32)), 'interpolation': 'LINEAR'})
                anim['channels'].append({'sampler': len(anim['samplers']) - 1, 'target': {'node': node, 'path': path}})
        self.g.setdefault('animations', []).append(anim)

    def save(self, path):
        self.g['buffers'] = [{'byteLength': len(self.bin),
                              'uri': 'data:application/octet-stream;base64,' + base64.b64encode(bytes(self.bin)).decode()}]
        with open(path, 'w') as f: json.dump(self.g, f, separators=(',', ':'))


# ---------------------------------------------------------------- math helpers
def q_axis(axis, ang):
    axis = np.asarray(axis, float); axis = axis / np.linalg.norm(axis)
    s = math.sin(ang / 2); return np.array([axis[0] * s, axis[1] * s, axis[2] * s, math.cos(ang / 2)])


def q_mul(a, b):  # a*b, xyzw
    ax, ay, az, aw = a; bx, by, bz, bw = b
    return np.array([aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz])


def ease_out_cubic(x): return 1 - (1 - x) ** 3
def ease_in_cubic(x): return x ** 3
def ease_out_back(x, k=1.4): return 1 + (k + 1) * (x - 1) ** 3 + k * (x - 1) ** 2
def smooth(x): return x * x * (3 - 2 * x)


TINY = 1e-4


def build_track(t_in, d_in, t_out, d_out, pose_in, pose_rest, pose_out):
    """Clip starts with the part in place: rest -> lift off at t_out -> hidden -> drop in at t_in -> rest.
    pose_in(e)/pose_out(e) -> (pos, quat, scale) for e in [0,1]. Returns times,T,R,S."""
    times, T, R, S = [], [], [], []

    def add(t, p):
        if times and t <= times[-1]: t = times[-1] + 1e-4
        times.append(t); T.append(p[0]); R.append(p[1]); S.append([p[2]] * 3)
    add(0.0, pose_rest)
    add(t_out, pose_rest)
    for k in range(1, NS + 1): add(t_out + d_out * k / NS, pose_out(k / NS))
    p0 = pose_in(0.0)
    add(t_in - 1e-3, (p0[0], p0[1], TINY))
    for k in range(NS + 1): add(t_in + d_in * k / NS, pose_in(k / NS))
    add(T_LOOP, pose_rest)
    R = np.array(R)
    for i in range(1, len(R)):
        if np.dot(R[i], R[i - 1]) < 0: R[i] = -R[i]
    return np.array(times), np.array(T), R, np.array(S)


# ---------------------------------------------------------------- brick geometry
def box(lx, ly, lz):
    hx, hy, hz = lx / 2, ly / 2, lz / 2
    P, N, I = [], [], []
    for ax in range(3):
        for sgn in (1, -1):
            n = np.zeros(3); n[ax] = sgn
            u = np.zeros(3); u[(ax + 1) % 3] = 1
            v = np.cross(n, u)
            h = np.array([hx, hy, hz])
            c = n * h; uu = u * h; vv = v * h
            b = len(P)
            P += [c - uu - vv, c + uu - vv, c + uu + vv, c - uu + vv]; N += [n] * 4
            I += [b, b + 1, b + 2, b, b + 2, b + 3]
    return np.array(P), np.array(N), np.array(I)


def spaicr(tes_path, out_path):
    rng = np.random.default_rng(24)
    w = Writer()
    # SPAICR card palette: RED E34B4B, DARK A72F2F, PINK DE9395 / F6C9CB, WHITE F5F0F0
    def mat(name, hexc, rough=0.85):
        c = [int(hexc[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        c = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]  # sRGB->linear
        w.g['materials'].append({'name': name, 'pbrMetallicRoughness': {'baseColorFactor': c + [1.0], 'metallicFactor': 0.0, 'roughnessFactor': rough}})
        return len(w.g['materials']) - 1
    mats = [mat('ziegel', 'A9533A'), mat('ziegel_hell', 'C06B4A'), mat('ziegel_dunkel', '8A3F2B')]
    m_star = mat('stern', 'F5F0F0', 0.5)

    L, W, H, J = 0.00140, 0.00066, 0.00042, 0.00008   # brick (NF-ish ratio) + joint
    P, N, I = box(L, W, H)
    brick_meshes = [w.mesh(P, N, I, m, name='ziegel_%d' % k) for k, m in enumerate(mats)]

    z0, pitch = 0.00825, H + J
    bricks = []  # (x, y, z, yaw, course)

    def ring(z, r, course, offset):
        rc = r - W / 2
        n = max(3, int(round(2 * math.pi * rc / (L + J))))
        for i in range(n):
            a = 2 * math.pi * (i + offset) / n
            bricks.append((rc * math.cos(a), rc * math.sin(a), z, a + math.pi / 2, course))

    def fill(z, r, course):  # solid corbel course: concentric rings inside r
        rr, k = r, 0
        while rr - W / 2 > L * 0.45:
            ring(z, rr, course, 0.5 * (k % 2)); rr -= W + J; k += 1
        bricks.append((0, 0, z, course * math.pi / 2, course))

    course = 0
    # trunk: pinwheel bond, 17 courses
    for c in range(17):
        z = z0 + c * pitch + H / 2
        sx = W / 2 if c % 2 else -W / 2           # mirror the pinwheel every course
        for k in range(4):
            a = k * math.pi / 2; ca, sa = math.cos(a), math.sin(a)
            px, py = sx * 1.08, -L / 2 * 1.08        # small joint
            bricks.append((px * ca - py * sa, px * sa + py * ca, z, a, course))
        course += 1
    # crown: 4 sawtooth tiers like the TES silhouette
    tiers = [(10, 0.0060, 0.0030), (9, 0.0050, 0.0024), (8, 0.0040, 0.0017), (7, 0.0030, 0.0011)]
    for nc, r_bot, r_top in tiers:
        for c in range(nc):
            z = z0 + course * pitch + H / 2
            r = r_bot + (r_top - r_bot) * c / (nc - 1)
            if c == 0: fill(z, r, course)
            else: ring(z, r, course, 0.5 * (c % 2))
            course += 1
    # tip: two crossed bricks
    for k in range(2):
        z = z0 + course * pitch + H / 2
        bricks.append((0, 0, z, k * math.pi / 2, course)); course += 1
    z_top = z0 + course * pitch

    # star from the TES tree (5 pieces, material 0), lifted onto the brick tip
    g, acc, _ = load(tes_path)
    star_parts = []
    for n in g['nodes']:
        m = g['meshes'][n['mesh']]
        if m['primitives'][0].get('material') == 0:
            Ps = [acc(p['attributes']['POSITION']) for p in m['primitives']]
            Ns = [acc(p['attributes']['NORMAL']) for p in m['primitives']]
            Is, off = [], 0
            for p, pp in zip(m['primitives'], Ps):
                Is.append(acc(p['indices']).astype(np.int64) + off); off += len(pp)
            star_parts.append((np.vstack(Ps).astype(np.float64), np.vstack(Ns), np.concatenate(Is)))
    star_min = min(p[0][:, 2].min() for p in star_parts)
    dz = z_top - star_min + 0.0002

    tracks = []
    nb = len(bricks)
    # ---- brick animation
    order = sorted(range(nb), key=lambda i: (bricks[i][4], math.atan2(bricks[i][1], bricks[i][0])))
    rank = {i: k for k, i in enumerate(order)}
    for i, (x, y, z, yaw, c) in enumerate(bricks):
        mesh = brick_meshes[int(rng.integers(0, 3))]
        q_rest = q_axis((0, 0, 1), yaw)
        nd = w.node(mesh, (x, y, z), q_rest, name='ziegel_%03d' % i)
        tracks.append((nd,) + simple_track((x, y, z), q_rest, rank[i], nb + 1))

    # ---- star: drops in last with a spin, leaves first by shooting up
    for k, (sp, sn, si) in enumerate(star_parts):
        sp = sp.copy(); sp[:, 2] += dz
        c = (sp.min(0) + sp.max(0)) / 2
        mesh = w.mesh(sp - c, sn, si, m_star, name='stern_%d' % k)
        nd = w.node(mesh, c, (0, 0, 0, 1), name='stern_%d' % k)
        tracks.append((nd,) + simple_track(c, (0, 0, 0, 1), nb, nb + 1))

    add_root(w, tracks, z0)
    w.animation(tracks)
    w.save(out_path)
    return nb


# ---------------------------------------------------------------- TerraHabita: TES timber, new motion
def terrahabita(tes_path, out_path):
    rng = np.random.default_rng(7)
    g, acc, bv_bytes = load(tes_path)
    w = Writer()
    w.g['materials'] = json.loads(json.dumps(g['materials']))
    w.g['extensionsUsed'] = list(g.get('extensionsUsed', []))
    img = bv_bytes(g['images'][0]['bufferView'])
    w.g['images'] = [{'mimeType': g['images'][0]['mimeType'], 'bufferView': w.view(img)}]
    w.g['textures'] = g['textures']; w.g['samplers'] = g['samplers']

    parts = []
    for ni, n in enumerate(g['nodes']):
        m = g['meshes'][n['mesh']]; prims = m['primitives']
        P = [acc(p['attributes']['POSITION']).astype(np.float64) for p in prims]
        Nn = [acc(p['attributes']['NORMAL']) for p in prims]
        has_uv = all('TEXCOORD_0' in p['attributes'] for p in prims)
        UV = [acc(p['attributes']['TEXCOORD_0']) for p in prims] if has_uv else None
        I, off = [], 0
        for p, pp in zip(prims, P): I.append(acc(p['indices']).astype(np.int64) + off); off += len(pp)
        P = np.vstack(P); c = (P.min(0) + P.max(0)) / 2; ext = P.max(0) - P.min(0)
        mesh = w.mesh(P - c, np.vstack(Nn), np.concatenate(I), prims[0]['material'],
                      np.vstack(UV) if has_uv else None)
        parts.append(dict(mesh=mesh, c=c, ext=ext, star=prims[0]['material'] == 0))

    sticks = [k for k, p in enumerate(parts) if not p['star']]
    order = sorted(sticks, key=lambda k: (round(parts[k]['c'][2], 5), parts[k]['c'][0] + parts[k]['c'][1]))
    order += [k for k, p in enumerate(parts) if p['star']]
    rank = {k: i for i, k in enumerate(order)}; n = len(order)
    tracks = []
    for k, p in enumerate(parts):
        nd = w.node(p['mesh'], p['c'], (0, 0, 0, 1))
        tracks.append((nd,) + simple_track(p['c'], (0, 0, 0, 1), rank[k], n))
    add_root(w, tracks, min(p['c'][2] - p['ext'][2] / 2 for p in parts))
    w.animation(tracks)
    w.save(out_path)
    return len(parts)


if __name__ == '__main__':
    tes, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    print('spaicr bricks', spaicr(tes, os.path.join(out, 'tree_spaicr.gltf')))
    print('terrahabita parts', terrahabita(tes, os.path.join(out, 'tree_terrahabita.gltf')))
