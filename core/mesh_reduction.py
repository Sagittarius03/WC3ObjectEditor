"""Optional conservative simplification of interior triangle fans."""

from collections import defaultdict

import numpy as np


def simplify(streams, indices, percent):
    """Collapse disjoint one-rings, stopping at the requested upper bound.

    Never cross a boundary, hard edge, UV seam or bone group. Only accept a
    collapse if remaining faces stay oriented, nearly planar and UV-continuous.
    """
    triangles = np.asarray(indices, dtype=np.int32).reshape(-1, 3)
    budget = len(triangles) * percent // 200  # each collapse removes two faces
    if not budget:
        return indices
    positions = np.frombuffer(streams[0][0], "<f4").reshape(-1, 3).astype(float)
    normals = np.frombuffer(streams[1][0], "<f4").reshape(-1, 3)
    bones = np.frombuffer(streams[2][0], np.uint8)
    uv_sets = [np.frombuffer(buf, "<f4").reshape(-1, 2) for buf, _ in streams[3:]]
    if not all(np.isfinite(x).all() for x in [positions, normals, *uv_sets]):
        raise ValueError("MDX: некорректные координаты")
    links = defaultdict(list)
    for i, (a, b, c) in enumerate(triangles.tolist()):
        for v, x, y in ((a, b, c), (b, c, a), (c, a, b)):
            links[v].append((x, y, i))
    # Coincident split vertices often represent a seam or a moving component.
    active = list(links)
    _, inverse, counts = np.unique(positions[active], axis=0, return_inverse=True, return_counts=True)
    locked = {v for v, n in zip(active, counts[inverse.ravel()]) if n > 1}
    removed = set()
    for v, fan in links.items():
        if v in locked or not 4 <= len(fan) <= 12:
            continue
        ring = {a: b for a, b, _ in fan}
        if (len(ring) != len(fan) or ring.keys() != set(ring.values())
                or v in ring or not locked.isdisjoint(ring)):
            continue
        # Reject bow-ties and repeated faces.
        order = [next(iter(ring))]
        while ring[order[-1]] != order[0]:
            order.append(ring[order[-1]])
        if len(order) != len(ring) or any(bones[n] != bones[v] for n in order):
            continue
        if np.max(np.linalg.norm(normals[order] - normals[v], axis=1)) > 0.12:
            continue
        local = positions[order] - positions[v]
        face = np.cross(local, np.roll(local, -1, axis=0))
        axis = face.sum(axis=0)
        scale = np.linalg.norm(axis)
        if scale < 1e-10:
            continue
        axis /= scale
        if np.any(face @ axis <= 0.999 * np.linalg.norm(face, axis=1)):
            continue
        # Check that every UV channel is approximately affine on this plane.
        basis = local - np.outer(local @ axis, axis)

        def continuous(uv):
            delta = uv[order] - uv[v]
            try:
                fit = np.linalg.lstsq(basis, delta, rcond=1e-6)[0]
            except np.linalg.LinAlgError:
                return False
            return np.max(np.abs(basis @ fit - delta)) <= 0.0005

        if not all(continuous(uv) for uv in uv_sets):
            continue
        for j in np.argsort(np.linalg.norm(local, axis=1)):
            target = order[j]
            # No diagonal may already exist outside the fan.
            adjacent = {a for a, b, _ in links[target]} | {b for a, b, _ in links[target]}
            if adjacent.intersection(order) != {order[j-1], order[(j+1) % len(order)]}:
                continue
            remaining = [i for i in range(len(order)) if i != j and (i+1) % len(order) != j]
            shifted = local - local[j]
            new = np.cross(shifted, np.roll(shifted, -1, axis=0))[remaining]
            if np.any(new @ axis < np.maximum(1e-10, 0.999 * np.linalg.norm(new, axis=1))):
                continue
            for a, b, i in fan:
                if target in (a, b):
                    removed.add(i)
                else:
                    triangles[i] = target, a, b
            locked.update(order)
            locked.add(v)
            budget -= 1
            break
        if budget == 0:
            break
    if not removed:
        return indices
    return np.delete(triangles, sorted(removed), axis=0).ravel().tolist()
