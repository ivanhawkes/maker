"""Deterministic grid router for the few irregular connections of the keyboard PCBs.

The regular routing is scripted in pcb_generate.py. This routes what is left (the power nets
and the thumb column's run to the controller) with A* on a 0.1 mm grid over a window of the
board, in a fixed net order with fixed tie-breaking, so the result is the same on every run.

Obstacles are taken from the board as it stands: pads (as their bounding boxes), tracks, vias,
holes, rule areas (as bounding boxes) and the outline, each grown by the net's clearance plus
half its track width plus a grid margin, so anything it routes should pass DRC; DRC is still
the check. It is not a general autorouter: no rip-up, no push and shove.
"""

from __future__ import annotations

import heapq
import math

import pcbnew

RES = 0.1          # grid pitch, mm
MARGIN = 0.08      # grid slack added to every clearance, mm (a little over half a cell diagonal)
VIA_COST = 60.0    # in cells: prefer staying on a layer
BEVEL = 6          # in cells: how far along each leg a square corner is cut off, where there is room
LEAD = 8           # in cells: how far a branch runs square to the track it leaves
HOLE_GAP = 0.45    # mm between two drilled holes (the board's minimum, FAB_MIN in pcb_generate.py)
LAYERS = (pcbnew.F_Cu, pcbnew.B_Cu)


class Maze:
    def __init__(self, board: pcbnew.BOARD, window: tuple[float, float, float, float],
                 outline: list[tuple[float, float]], clearance: float, edge: float):
        """window is (x0, y0, x1, y1) and outline a polygon (notches allowed), both in board mm."""
        self.b = board
        self.x0, self.y0 = window[0], window[1]
        self.w = int(round((window[2] - window[0]) / RES)) + 1
        self.h = int(round((window[3] - window[1]) / RES)) + 1
        self.outline, self.clearance, self.edge = outline, clearance, edge
        self.shapes: list[tuple] = []   # (net name, layer index, kind, geometry)
        self.added: list[tuple] = []    # shapes routed here, to add to later nets' obstacles
        self.square: list[tuple] = []   # (net, x, y) of each corner left square or sharper, for the caller to report
        self.holes: list[tuple] = []    # (net name, x, y, radius) of every plated hole: a net's own vias keep clear of them
        self._collect()

    # ---- geometry ---------------------------------------------------------------------
    def _collect(self) -> None:
        mmv = pcbnew.ToMM
        for fp in self.b.GetFootprints():
            for p in fp.Pads():
                net, pos = p.GetNetname(), p.GetPosition()
                if p.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
                    for li in (0, 1):
                        self.shapes.append((None, li, "circle", (mmv(pos.x), mmv(pos.y), mmv(p.GetDrillSize().x) / 2)))
                    continue
                if p.GetDrillSize().x:
                    self.holes.append((net, mmv(pos.x), mmv(pos.y), mmv(max(p.GetDrillSize().x, p.GetDrillSize().y)) / 2))
                bb = p.GetBoundingBox()
                rect = (mmv(bb.GetLeft()), mmv(bb.GetTop()), mmv(bb.GetRight()), mmv(bb.GetBottom()))
                for li, layer in enumerate(LAYERS):
                    if p.IsOnLayer(layer):
                        self.shapes.append((net, li, "rect", rect))
        for t in self.b.GetTracks():
            net = t.GetNetname()
            if t.GetClass() == "PCB_VIA":
                pos = t.GetPosition()
                self.holes.append((net, mmv(pos.x), mmv(pos.y), mmv(t.GetDrillValue()) / 2))
                for li in (0, 1):
                    self.shapes.append((net, li, "circle", (mmv(pos.x), mmv(pos.y), mmv(t.GetWidth(pcbnew.F_Cu)) / 2)))
            else:
                s, e = t.GetStart(), t.GetEnd()
                li = LAYERS.index(t.GetLayer()) if t.GetLayer() in LAYERS else None
                if li is not None:
                    self.shapes.append((net, li, "capsule", (mmv(s.x), mmv(s.y), mmv(e.x), mmv(e.y), mmv(t.GetWidth()) / 2)))
        for z in self.b.Zones():
            if z.GetIsRuleArea() and z.GetDoNotAllowTracks():  # a fills-only area does not stop tracks
                bb = z.GetBoundingBox()
                rect = (mmv(bb.GetLeft()), mmv(bb.GetTop()), mmv(bb.GetRight()), mmv(bb.GetBottom()))
                for li in (0, 1):
                    self.shapes.append((None, li, "keepout", rect))

    def _stamp(self, grid: bytearray, kind: str, g: tuple, grow: float) -> None:
        """Mark the cells within grow of the shape."""
        if kind == "circle":
            x0, y0, x1, y1, r = g[0], g[1], g[0], g[1], g[2] + grow
        elif kind == "capsule":
            x0, y0, x1, y1, r = min(g[0], g[2]), min(g[1], g[3]), max(g[0], g[2]), max(g[1], g[3]), g[4] + grow
        else:
            x0, y0, x1, y1, r = g[0], g[1], g[2], g[3], grow
        i0 = max(0, int(math.floor((x0 - r - self.x0) / RES)))
        i1 = min(self.w - 1, int(math.ceil((x1 + r - self.x0) / RES)))
        j0 = max(0, int(math.floor((y0 - r - self.y0) / RES)))
        j1 = min(self.h - 1, int(math.ceil((y1 + r - self.y0) / RES)))
        r2 = r * r
        ax = ay = dx = dy = ll = 0.0
        if kind == "capsule":
            ax, ay = g[0], g[1]
            dx, dy = g[2] - ax, g[3] - ay
            ll = dx * dx + dy * dy
        for j in range(j0, j1 + 1):
            py = self.y0 + j * RES
            row = j * self.w
            for i in range(i0, i1 + 1):
                px = self.x0 + i * RES
                if kind == "circle":
                    d2 = (px - g[0]) ** 2 + (py - g[1]) ** 2
                elif kind == "capsule":
                    t = 0.0 if ll == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / ll))
                    d2 = (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2
                else:
                    ex = max(g[0] - px, 0.0, px - g[2])
                    ey = max(g[1] - py, 0.0, py - g[3])
                    d2 = ex * ex + ey * ey
                if d2 <= r2:
                    grid[row + i] = 1

    def _blocked(self, net: str, half_width: float) -> list[bytearray]:
        """Per layer, the cells a track centre of this net may not use."""
        grow = half_width + self.clearance + MARGIN
        grids = [bytearray(self.w * self.h), bytearray(self.w * self.h)]
        for snet, li, kind, g in self.shapes + self.added:
            if snet == net:
                continue
            # A rule area forbids copper inside it, not near it: grow by the track only.
            self._stamp(grids[li], kind, g, half_width + MARGIN if kind == "keepout" else grow)
        # Outside the outline, or within the edge clearance of it.
        pts = self.outline
        edge_grow = half_width + self.edge + MARGIN
        for li in (0, 1):
            for a, b in zip(pts, pts[1:] + pts[:1]):
                self._stamp(grids[li], "capsule", (a[0], a[1], b[0], b[1], 0.0), edge_grow)
        for j in range(self.h):
            py = self.y0 + j * RES
            xs = []
            for a, b in zip(pts, pts[1:] + pts[:1]):
                if (a[1] <= py < b[1]) or (b[1] <= py < a[1]):
                    xs.append(a[0] + (py - a[1]) * (b[0] - a[0]) / (b[1] - a[1]))
            # Even-odd: the row is inside the board between each pair of crossings, and blocked
            # elsewhere (the outline has notches, so a row can cross it more than twice).
            xs.sort()
            row = j * self.w
            start = 0   # first cell of the next blocked stretch
            for lo, hi in list(zip(xs[::2], xs[1::2])) + [(1e9, 1e9)]:
                end = max(start, min(self.w, int(math.ceil((lo - self.x0) / RES))))
                for li in (0, 1):
                    grids[li][row + start:row + end] = b"\x01" * (end - start)
                start = max(end, min(self.w, int(math.floor((hi - self.x0) / RES)) + 1))
        return grids

    def _cell(self, x: float, y: float) -> tuple[int, int]:
        return int(round((x - self.x0) / RES)), int(round((y - self.y0) / RES))

    # ---- routing ----------------------------------------------------------------------
    def route(self, net: pcbnew.NETINFO_ITEM, terminals: list[tuple[float, float, tuple[int, ...]]],
              width: float, via: tuple[float, float]) -> None:
        """Join the terminals (x, y, layer indices) of one net, adding locked tracks and vias."""
        name = net.GetNetname()
        hw = width / 2
        blocked = self._blocked(name, hw)
        w, h = self.w, self.h
        ring = max(1, int(math.ceil((via[0] / 2 - hw) / RES)))  # via is wider than the track by this many cells

        # No via of this net beside one of its own holes: other nets' holes are kept off by their copper.
        near_hole = bytearray(w * h)
        # A via on the same net as an SMD land passes copper clearance but
        # can wick solder. Keep the drill and annulus off those lands too.
        for snet, _, kind, shape in self.shapes:
            if snet == name and kind == "rect":
                self._stamp(near_hole, kind, shape, via[0] / 2 + MARGIN)
        for hnet, hx, hy, hr in self.holes:
            if hnet == name:
                self._stamp(near_hole, "circle", (hx, hy, hr), via[1] / 2 + HOLE_GAP + MARGIN)

        def via_ok(i: int, j: int) -> bool:
            if near_hole[j * w + i]:
                return False
            for li in (0, 1):
                g = blocked[li]
                for dj in (-ring, 0, ring):
                    for di in (-ring, 0, ring):
                        ii, jj = i + di, j + dj
                        if not (0 <= ii < w and 0 <= jj < h) or g[jj * w + ii]:
                            return False
            return True

        def cells_of(t) -> list[tuple[int, int, int]]:
            i, j = self._cell(t[0], t[1])
            return [(li, i, j) for li in t[2]]

        # A new track starts at a pad or via already joined, in any direction, or part-way along a
        # straight track laid here, which it leaves square for LEAD cells: no acute angle at the tee.
        tree: dict[tuple[int, int, int], None] = dict.fromkeys(cells_of(terminals[0]))
        runs: dict[tuple[int, int, int], tuple[int, int]] = {}   # a cell inside such a track -> the track's heading
        todo = list(terminals[1:])
        moves = ((1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
                 (1, 1, 1.4142), (1, -1, 1.4142), (-1, 1, 1.4142), (-1, -1, 1.4142))
        while todo:
            todo = [t for t in todo if not any(c in tree or c in runs for c in cells_of(t))]   # a track already passes through it
            if not todo:
                break
            targets = {c: t for t in todo for c in cells_of(t)}
            tpts = [self._cell(t[0], t[1]) for t in todo]

            def hfun(i: int, j: int) -> float:
                best = 1e18
                for ti, tj in tpts:
                    dx, dy = abs(i - ti), abs(j - tj)
                    best = min(best, max(dx, dy) + 0.4142 * min(dx, dy))
                return best

            # The cells inside a track cost nothing and are never entered, so no path loops back through one.
            dist = {c: 0.0 for c in (*tree, *runs)}
            prev: dict = {}
            heap = [(hfun(c[1], c[2]), 0.0, c) for c in sorted(tree)]
            for (li, i, j), (di, dj) in sorted(runs.items()):
                for ni, nj in ((-dj, di), (dj, -di)):
                    step, at = (1.4142 if ni and nj else 1.0), (li, i, j)
                    for k in range(1, LEAD + 1):
                        c = (li, i + k * ni, j + k * nj)
                        if (not (0 <= c[1] < w and 0 <= c[2] < h) or not self._clear(blocked[li], at[1:], c[1:])
                                or k * step >= dist.get(c, 1e18)):
                            break
                        dist[c], prev[c], at = k * step, at, c
                        if k >= LEAD // 2:   # it may turn or change layer from half way out: a fixed length overshoots
                            heap.append((k * step + hfun(*c[1:]), k * step, c))
            heapq.heapify(heap)
            found = None
            while heap:
                _, gc, c = heapq.heappop(heap)
                if gc > dist.get(c, 1e18):
                    continue
                if c in targets:
                    found = c
                    break
                li, i, j = c
                g = blocked[li]
                for di, dj, cost in moves:
                    ii, jj = i + di, j + dj
                    if not (0 <= ii < w and 0 <= jj < h) or g[jj * w + ii]:
                        continue
                    if di and dj and (g[j * w + ii] or g[jj * w + i]):
                        continue  # no cutting corners
                    n = (li, ii, jj)
                    ng = gc + cost
                    if ng < dist.get(n, 1e18):
                        dist[n] = ng
                        prev[n] = c
                        heapq.heappush(heap, (ng + hfun(ii, jj), ng, n))
                n = (1 - li, i, j)
                ng = gc + VIA_COST
                if ng < dist.get(n, 1e18) and via_ok(i, j):
                    dist[n] = ng
                    prev[n] = c
                    heapq.heappush(heap, (ng + hfun(i, j), ng, n))
            if found is None:
                raise SystemExit(f"maze: no route for {name} to {[(round(t[0], 2), round(t[1], 2)) for t in todo]}")
            path = [found]
            while path[-1] in prev:
                path.append(prev[path[-1]])
            path.reverse()
            lead = 0   # how many cells the path runs square to the track it leaves
            if path[0] in runs:
                d = (path[1][1] - path[0][1], path[1][2] - path[0][2])
                while (lead < min(LEAD, len(path) - 1) and path[lead + 1][0] == path[0][0]
                       and (path[lead + 1][1] - path[lead][1], path[lead + 1][2] - path[lead][2]) == d):
                    lead += 1
            laid, drilled = self._emit(net, path, width, via, terminals, targets[found], blocked, lead)
            for li, a, b in laid:
                n = max(abs(b[0] - a[0]), abs(b[1] - a[1]))
                for k in range(1, n):
                    runs[li, a[0] + k * (b[0] - a[0]) // n, a[1] + k * (b[1] - a[1]) // n] = ((b[0] - a[0]) // n, (b[1] - a[1]) // n)
            for i, j in drilled:
                tree.update(dict.fromkeys(((0, i, j), (1, i, j))))
                self._stamp(near_hole, "circle", (self.x0 + i * RES, self.y0 + j * RES, via[1] / 2), via[1] / 2 + HOLE_GAP + MARGIN)
            todo.remove(targets[found])
            tree.update(dict.fromkeys(cells_of(targets[found])))

    def _clear(self, grid: bytearray, a: tuple[int, int], b: tuple[int, int]) -> bool:
        """Every cell of the straight or diagonal line a..b is free, and a diagonal one cuts no corner."""
        n = max(abs(b[0] - a[0]), abs(b[1] - a[1]))
        di, dj = ((b[0] - a[0]) // n, (b[1] - a[1]) // n) if n else (0, 0)
        for k in range(1, n + 1):
            i, j = a[0] + k * di, a[1] + k * dj
            if grid[j * self.w + i] or (di and dj and (grid[(j - dj) * self.w + i] or grid[j * self.w + i - di])):
                return False
        return True

    def _straighten(self, cells: list[tuple[int, int]], grid: bytearray, keep: int) -> list[tuple[int, int]]:
        """The path with each stretch replaced by one diagonal and one straight leg wherever that is clear.

        A* on a grid draws a line that is neither straight nor diagonal as a staircase; this
        takes the steps out. From each point it reaches for the furthest point of the path it
        can join that way. The first keep cells are a branch's square start and stay as they are.
        """
        out, i = cells[:1] + cells[keep:keep + 1] * bool(keep), keep
        while i < len(cells) - 1:
            a = cells[i]
            for j in range(len(cells) - 1, i, -1):
                b = cells[j]
                dx, dy = b[0] - a[0], b[1] - a[1]
                m = min(abs(dx), abs(dy))
                si, sj = (dx > 0) - (dx < 0), (dy > 0) - (dy < 0)
                # The corner between the two legs: the diagonal leg first, or the straight one.
                mids = [None] if m in (0, max(abs(dx), abs(dy))) else [(a[0] + m * si, a[1] + m * sj), (b[0] - m * si, b[1] - m * sj)]
                ok = [q for q in mids if (self._clear(grid, a, q) and self._clear(grid, q, b) if q else self._clear(grid, a, b))]
                if ok or j == i + 1:
                    out += [ok[0], b] if ok and ok[0] else [b]
                    i = j
                    break
        return out

    def _bevel(self, name: str, cells: list[tuple[int, int]], grid: bytearray, keep: int) -> list[tuple[int, int]]:
        """The corners of a path on one layer, each square one cut to two 45 degree bends where the cut is clear."""
        w = self.w

        def heading(a, b):
            n = max(abs(b[0] - a[0]), abs(b[1] - a[1]))
            return (b[0] - a[0]) // n, (b[1] - a[1]) // n

        cells = self._straighten(cells, grid, min(keep, len(cells) - 1))
        corners = cells[:1] + [p for a, p, b in zip(cells, cells[1:], cells[2:]) if heading(a, p) != heading(p, b)] + cells[1:][-1:]
        out = corners[:1]
        for a, p, b in zip(corners, corners[1:], corners[2:]):
            na, nb = max(abs(p[0] - a[0]), abs(p[1] - a[1])), max(abs(b[0] - p[0]), abs(b[1] - p[1]))
            d0, d1 = ((p[0] - a[0]) // na, (p[1] - a[1]) // na), ((b[0] - p[0]) // nb, (b[1] - p[1]) // nb)
            dot = d0[0] * d1[0] + d0[1] * d1[1]
            if dot > 0:  # a 45 degree bend already
                out.append(p)
                continue
            # The cut runs along d0 + d1: one diagonal step per cell cut for a corner between two
            # straight legs, two straight steps for one between two diagonal legs.
            k = max(abs(d0[0] + d1[0]), abs(d0[1] + d1[1]))
            for c in range(min(BEVEL, na // 2, nb // 2) if dot == 0 else 0, 0, -1):
                line = [(p[0] - c * d0[0] + n * (d0[0] + d1[0]) // k, p[1] - c * d0[1] + n * (d0[1] + d1[1]) // k)
                        for n in range(c * k + 1)]
                if not any(grid[j * w + i] for i, j in line) and not any(
                        grid[j * w + i2] or grid[j2 * w + i] for (i, j), (i2, j2) in zip(line, line[1:])):
                    out += [line[0], line[-1]]
                    break
            else:
                out.append(p)
                self.square.append((name, round(self.x0 + p[0] * RES, 2), round(self.y0 + p[1] * RES, 2)))
        return out + corners[1:][-1:]

    def _emit(self, net, path, width, via, terminals, hit, blocked, branch) -> tuple[list, list]:
        """Turn a cell path into tracks and vias, with stubs to the exact terminal points.

        branch: how many cells at the path's start stay as they are: square to the track it leaves.
        Returns the straight tracks laid, as (layer index, from cell, to cell), and the cells given a via.
        """
        laid, drilled = [], []
        name = net.GetNetname()

        def xy(c):
            return self.x0 + c[1] * RES, self.y0 + c[2] * RES

        def add_track(a, b, li):
            if math.hypot(a[0] - b[0], a[1] - b[1]) < 1e-6:
                return
            t = pcbnew.PCB_TRACK(self.b)
            t.SetStart(pcbnew.VECTOR2I(pcbnew.FromMM(a[0]), pcbnew.FromMM(a[1])))
            t.SetEnd(pcbnew.VECTOR2I(pcbnew.FromMM(b[0]), pcbnew.FromMM(b[1])))
            t.SetWidth(pcbnew.FromMM(width))
            t.SetLayer(LAYERS[li])
            t.SetNet(net)
            t.SetLocked(True)
            self.b.Add(t)
            self.added.append((name, li, "capsule", (a[0], a[1], b[0], b[1], width / 2)))

        # Stubs from the grid to the exact terminal points at both ends (inside the pads).
        for end, cell in ((0, path[0]), (-1, path[-1])):
            cands = [t for t in terminals if self._cell(t[0], t[1]) == (cell[1], cell[2])] if end == 0 else [hit]
            if cands:
                add_track(xy(cell), (cands[0][0], cands[0][1]), cell[0])
        # One polyline for each stretch on a layer, and a via at each change of layer.
        run = [path[0]]
        for c in [*path[1:], None]:
            if c is not None and c[0] == run[-1][0]:
                run.append(c)
                continue
            li = run[0][0]
            pts = self._bevel(name, [(i, j) for _, i, j in run], blocked[li], 0 if laid or drilled else branch)
            for a, b in zip(pts, pts[1:]):
                laid.append((li, a, b))
                add_track((self.x0 + a[0] * RES, self.y0 + a[1] * RES), (self.x0 + b[0] * RES, self.y0 + b[1] * RES), li)
            if c is not None:
                v = pcbnew.PCB_VIA(self.b)
                x, y = xy(run[-1])
                v.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y)))
                v.SetWidth(pcbnew.FromMM(via[0]))
                v.SetDrill(pcbnew.FromMM(via[1]))
                v.SetNet(net)
                v.SetLocked(True)
                self.b.Add(v)
                for layer in (0, 1):
                    self.added.append((name, layer, "circle", (x, y, via[0] / 2)))
                drilled.append(run[-1][1:])
                run = [c]
        return laid, drilled
