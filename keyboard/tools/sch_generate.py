#!/usr/bin/env python3
"""Generate each half's KiCad schematic from its generated board.

    python tools/sch_generate.py                    # write pcb/{left,right}/{left,right}.kicad_sch
    python tools/sch_generate.py --extract-symbols DIR   # rebuild parts/symbols/ from KiCad's libraries

Needs KiCad's pcbnew (docs/pcb.md, "Running the tools") and PyYAML. Run after
tools/pcb_generate.py, which calls it.

The schematic is drawn from the board: every footprint becomes a symbol and every pad's net a
label on the matching pin, or a wire. So it is not an independent design check; tools/pcb_review.py holds those. What it adds: KiCad's electrical rules check
(pin types, undriven supplies, unconnected pins), a drawing a person can read, with each
diode's and transistor's pins shown, and a project KiCad can open and compare ("schematic
parity" in DRC).

Layout: the key matrix on its rows and columns, the LED chain in data order, then the controller
and the power parts. All but the controller and the reset switch are drawn with wires and power
symbols, so the drawing can be wrong: sync_board() compares every net's pins with the board
and stops on a difference.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import uuid
from collections import Counter, defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SYMBOLS = ROOT / "parts" / "symbols" / "keyboard.kicad_sym"
LIB = "keyboard"  # the symbol library's nickname in each project's sym-lib-table
# Our symbol name -> (KiCad library file, symbol there). Copied flat into parts/symbols/.
STOCK = {
    "R": ("Device", "R"), "C": ("Device", "C"), "D": ("Device", "D"),
    "SW_Push": ("Switch", "SW_Push"), "SW_SPDT": ("Switch", "SW_SPDT"),
    "SK6812MINI-E": ("LED", "SK6812MINI-E"),
    "Q_PMOS_GSD": ("Transistor_FET", "Q_PMOS_GSD"), "Q_NMOS_GSD": ("Transistor_FET", "Q_NMOS_GSD"),
    "Conn_01x02": ("Connector_Generic", "Conn_01x02"), "PWR_FLAG": ("power", "PWR_FLAG"),
    "VCC": ("power", "VCC"), "GND": ("power", "GND"),
}
CONTROLLER = "nice_nano_v2"
# KiCad's SK6812MINI-E symbol and footprint number the part half a turn round from the Opsco
# datasheet (KiCad pin 1 is VSS, at the cut corner; the datasheet's pin 1 is VDD and the cut corner
# is pin 3). The board assigns its pads by the datasheet's numbers and marks the cut corner at
# pad 3 (tools/pcb_generate.py, load_led), so the symbol here is renumbered to the datasheet too.
LED_PINS = {"VDD": "1", "DOUT": "2", "VSS": "3", "DIN": "4"}
GRID = 1.27


# ----------------------------------------------------------------- s-expressions

class Q(str):
    """A quoted string, as opposed to a bare token."""


def parse(text: str):
    pos, n = 0, len(text)

    def node():
        nonlocal pos
        out = []
        while pos < n:
            c = text[pos]
            if c.isspace():
                pos += 1
            elif c == "(":
                pos += 1
                out.append(node())
            elif c == ")":
                pos += 1
                return out
            elif c == '"':
                end, buf = pos + 1, []
                while text[end] != '"':
                    if text[end] == "\\":
                        buf.append(text[end:end + 2])
                        end += 2
                    else:
                        buf.append(text[end])
                        end += 1
                out.append(Q("".join(buf)))  # escapes kept as written
                pos = end + 1
            else:
                end = pos
                while end < n and not text[end].isspace() and text[end] not in "()":
                    end += 1
                out.append(text[pos:end])
                pos = end
        return out

    return node()[0]


def dump(x, depth: int = 0) -> str:
    if not isinstance(x, list):
        if isinstance(x, float):
            return f"{x:.4f}".rstrip("0").rstrip(".")
        return f'"{x}"' if isinstance(x, Q) else str(x)
    flat = "(" + " ".join(dump(i) for i in x) + ")"
    if len(flat) <= 100 and not any(isinstance(i, list) and any(isinstance(j, list) for j in i) for i in x):
        return flat
    pad = "\t" * (depth + 1)
    head = [dump(i) for i in x if not isinstance(i, list)]
    body = [pad + dump(i, depth + 1) for i in x if isinstance(i, list)]
    return "(" + " ".join(head) + "\n" + "\n".join(body) + "\n" + "\t" * depth + ")"


def find(node: list, key: str) -> list | None:
    return next((i for i in node if isinstance(i, list) and i and i[0] == key), None)


# ------------------------------------------------------------------ symbol library

def extract_symbols(kicad_dir: Path) -> None:
    """Copy the stock symbols we use into parts/symbols/, with derived symbols made standalone."""
    pins = yaml.safe_load((ROOT / "pcb" / "pins.yaml").read_text())
    out = ["kicad_symbol_lib", ["version", "20251024"], ["generator", Q("sch_generate")], ["generator_version", Q("10.0")]]
    for name, (lib, stock) in STOCK.items():
        symbols = {s[1]: s for s in parse((kicad_dir / f"{lib}.kicad_sym").read_text()) if isinstance(s, list) and s[0] == "symbol"}
        sym = symbols[stock]
        parent = find(sym, "extends")
        units_name = stock
        if parent:  # the parent's drawing and pins, with this symbol's own properties on top
            base = symbols[parent[1]]
            assert not find(base, "extends"), f"{stock}: more than one level of extends"
            own = {p[1]: p for p in sym if isinstance(p, list) and p[0] == "property"}
            body = [own.pop(i[1], i) if isinstance(i, list) and i[0] == "property" else i for i in base[2:]]
            units = [b for b in body if isinstance(b, list) and b[0] == "symbol"]
            sym = ["symbol", Q(stock), *[b for b in body if b not in units], *own.values(), *units]
            units_name = parent[1]
        flat = ["symbol", Q(name)]
        for item in sym[2:]:
            if isinstance(item, list) and item[0] == "symbol":
                item = ["symbol", Q(name + item[1][len(units_name):]), *item[2:]]
                if name == "SK6812MINI-E":
                    for pin in (p for p in item if isinstance(p, list) and p[0] == "pin"):
                        find(pin, "number")[1] = Q(LED_PINS[find(pin, "name")[1]])
            flat.append(item)
        out.append(flat)
    out.append(controller_symbol(pins))
    out.append(translator_symbol())
    SYMBOLS.parent.mkdir(parents=True, exist_ok=True)
    SYMBOLS.write_text(dump(out) + "\n")
    (SYMBOLS.parent / "SOURCE.txt").write_text(
        "keyboard.kicad_sym: written by tools/sch_generate.py --extract-symbols.\n"
        f"Stock symbols copied from KiCad's symbol libraries ({kicad_dir}):\n"
        + "".join(f"  {name}: {lib}.kicad_sym, {stock}\n" for name, (lib, stock) in STOCK.items())
        + f"  {CONTROLLER}: generated from pcb/pins.yaml (not a KiCad symbol)\n"
        "  TXU0101: TI SCES940A, table 4-1, DBV (SOT-23-6)\n"
        "Licence: KiCad libraries, CC-BY-SA 4.0 with the KiCad exception (parts/footprints/kicad/LICENSE.md).\n")
    print(f"wrote {SYMBOLS.relative_to(ROOT)}: {len(out) - 4} symbols")


def text_effects(size: float = 1.27, hide: bool = False, justify: str | None = None) -> list:
    out = ["effects", ["font", ["size", size, size]]]
    if justify:
        out.append(["justify", justify])
    if hide:
        out.append(["hide", "yes"])
    return out


def controller_symbol(pins: dict) -> list:
    """The nice!nano as a box: pads 1-12 down the left side, 13-24 down the right, as on the module."""
    kinds = {"GND": "power_in", "RAW": "power_in", "VCC": "power_out", "RST": "input"}
    unit = ["symbol", Q(f"{CONTROLLER}_1_1"),
            ["rectangle", ["start", -12.7, 16.51], ["end", 12.7, -16.51], ["stroke", ["width", 0.254], ["type", "default"]],
             ["fill", ["type", "background"]]]]
    for pad, (name, _, gpio, _) in pins["controller"]["pads"].items():
        left = pad <= 12
        y = 13.97 - 2.54 * ((pad - 1) % 12)
        label = f"{name}/{gpio}" if gpio else {"RAW": "RAW/BAT+", "VCC": "VCC/3V3"}.get(name, name)
        unit.append(["pin", kinds.get(name, "bidirectional"), "line", ["at", -15.24 if left else 15.24, y, 0 if left else 180],
                     ["length", 2.54], ["name", Q(label), text_effects(1.0)], ["number", Q(str(pad)), text_effects(1.0)]])
    props = [("Reference", "U", (0, 19.05), False), ("Value", CONTROLLER, (0, -19.05), False), ("Footprint", "", (0, 0), True),
             ("Datasheet", "https://nicekeyboards.com/docs/nice-nano/pinout-schematic", (0, 0), True),
             ("Description", "nice!nano v2 (nRF52840), Pro Micro footprint; pins from pcb/pins.yaml", (0, 0), True)]
    return ["symbol", Q(CONTROLLER), ["pin_names", ["offset", 1.016]], ["exclude_from_sim", "no"], ["in_bom", "yes"], ["on_board", "yes"],
            *[["property", Q(k), Q(v), ["at", x, y, 0], text_effects(hide=hide)] for k, v, (x, y), hide in props], unit]


def translator_symbol() -> list:
    """TI TXU0101, DBV, top view per SCES940A table 4-1."""
    unit = ["symbol", Q("TXU0101_1_1"),
            ["rectangle", ["start", -8.89, 7.62], ["end", 8.89, -7.62],
             ["stroke", ["width", 0.254], ["type", "default"]], ["fill", ["type", "background"]]]]
    for number, name, kind, left, y in (
        (1, "VCCA", "power_in", True, 5.08), (2, "GND", "power_in", False, -5.08),
        (3, "A", "input", True, 0), (4, "BY", "output", False, 0),
        (5, "OE", "input", True, -5.08), (6, "VCCB", "power_in", False, 5.08),
    ):
        unit.append(["pin", kind, "line", ["at", -12.7 if left else 12.7, y, 0 if left else 180],
                     ["length", 3.81], ["name", Q(name), text_effects(1.0)],
                     ["number", Q(str(number)), text_effects(1.0)]])
    return ["symbol", Q("TXU0101"), ["pin_names", ["offset", 1.016]], ["exclude_from_sim", "no"],
            ["in_bom", "yes"], ["on_board", "yes"],
            ["property", Q("Reference"), Q("U"), ["at", 0, 10.16, 0], text_effects()],
            ["property", Q("Value"), Q("TXU0101"), ["at", 0, -10.16, 0], text_effects()],
            ["property", Q("Datasheet"), Q("https://www.ti.com/lit/ds/symlink/txu0101.pdf"),
             ["at", 0, 0, 0], text_effects(hide=True)], unit]


def load_symbols() -> dict[str, dict]:
    """name -> {"node": the library symbol, "pins": {number: (x, y, angle)}}, pin ends in symbol axes (y up)."""
    out = {}
    for sym in parse(SYMBOLS.read_text()):
        if isinstance(sym, list) and sym[0] == "symbol":
            pins = {}
            for unit in sym:
                if isinstance(unit, list) and unit[0] == "symbol":
                    for pin in unit:
                        if isinstance(pin, list) and pin[0] == "pin":
                            at = find(pin, "at")
                            pins[str(find(pin, "number")[1])] = (float(at[1]), float(at[2]), int(float(at[3])))
            out[sym[1]] = {"node": sym, "pins": pins}
    return out


# ------------------------------------------------------------------------ drawing

class Sheet:
    def __init__(self, side: str, symbols: dict):
        self.side, self.symbols = side, symbols
        self.uuid = self.uid("sheet")
        self.items: list = []
        self.used: set[str] = set()
        self.flags = self.powers = 0
        self.ends: Counter = Counter()  # wire and pin ends at each point: three or more need a junction

    def uid(self, *parts) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, "/".join(["keyboard", self.side, *map(str, parts)])))

    def place(self, name: str, ref: str, value: str, x: float, y: float, nets: dict[str, str], footprint: str = "",
              bom: bool = True, pos: bool = True, ref_at=(0.0, -5.08), value_at=(0.0, 5.08), no_connect=(), angles=None,
              justify: str | None = None, mirror: str | None = None):
        """Put a symbol at (x, y) with a label on each pin: nets maps pin number to net name.

        angles overrides a pin's label direction (degrees on the sheet), or drops its label with
        None, for a pin that is wired, or touches another symbol's pin and shares that one's label.
        mirror is KiCad's: "x" turns the symbol upside down, "y" swaps left and right. Label
        directions are not mirrored, so wire a mirrored symbol's pins.
        """
        assert abs(x / GRID - round(x / GRID)) < 1e-6 and abs(y / GRID - round(y / GRID)) < 1e-6, f"{ref} is off the grid"
        sym = self.symbols[name]
        self.used.add(name)

        def prop(key, text, at, hide=False, size=1.27):
            return ["property", Q(key), Q(text), ["at", round(x + at[0], 4), round(y + at[1], 4), 0],
                    text_effects(size, hide, None if hide else justify)]

        self.items.append(
            ["symbol", ["lib_id", Q(f"{LIB}:{name}")], ["at", x, y, 0], *([["mirror", mirror]] if mirror else []), ["unit", 1], ["exclude_from_sim", "no"],
             ["in_bom", "yes" if bom else "no"], ["on_board", "yes"], ["in_pos_files", "yes" if pos else "no"], ["dnp", "no"],
             ["uuid", Q(self.uid("symbol", ref))],
             prop("Reference", ref, ref_at, hide=ref.startswith("#")), prop("Value", value, value_at, size=1.0), prop("Footprint", footprint, (0, 0), hide=True),
             prop("Datasheet", "", (0, 0), hide=True), prop("Description", "", (0, 0), hide=True),
             *[["pin", Q(n), ["uuid", Q(self.uid("pin", ref, n))]] for n in sorted(sym["pins"], key=lambda s: (len(s), s))],
             ["instances", ["project", Q(self.side), ["path", Q(f"/{self.uuid}"), ["reference", Q(ref)], ["unit", 1]]]]])
        for number, (px, py, angle) in sym["pins"].items():
            px, py = -px if mirror == "y" else px, -py if mirror == "x" else py
            end = (round(x + px, 4), round(y - py, 4))  # the sheet's y axis points down
            self.ends[end] += 1
            if number in no_connect:
                self.items.append(["no_connect", ["at", *end], ["uuid", Q(self.uid("nc", ref, number))]])
            elif nets.get(number):
                # Away from the body. A pin's angle points from its end into the symbol.
                turn = (angles or {}).get(number, (angle + 180) % 360)
                if turn is not None:
                    self.label(nets[number], end, turn, (ref, number))

    def label(self, net: str, at: tuple[float, float], angle: int, key) -> None:
        self.items.append(["global_label", Q(net), ["shape", "passive"], ["at", at[0], at[1], angle],
                           text_effects(1.0, justify="right" if angle in (180, 270) else "left"),
                           ["uuid", Q(self.uid("label", *key))]])

    def wire(self, *points: tuple[float, float]) -> None:
        """A wire through the points. Every pin, branch and label on it must be one of them."""
        ends = [(round(x, 4), round(y, 4)) for x, y in points]
        for a, b in zip(ends, ends[1:]):
            assert a != b and (a[0] == b[0] or a[1] == b[1]), f"wire {a} to {b} is not orthogonal"
            self.ends.update((a, b))
            self.items.append(["wire", ["pts", ["xy", *a], ["xy", *b]], ["stroke", ["width", 0], ["type", "default"]],
                               ["uuid", Q(self.uid("wire", a, b))]])

    def power(self, net: str, x: float, y: float) -> None:
        """A power symbol. KiCad names its net by the Value, so a supply keeps the board's name for it."""
        self.powers += 1
        self.place("GND" if net == "GND" else "VCC", f"#PWR{self.powers:02d}", net, x, y, {}, value_at=(0, 3.81 if net == "GND" else -3.81))

    def flag(self, x: float, y: float) -> None:
        """A PWR_FLAG: tells the rules check the net wired to it is powered from outside the drawing."""
        self.flags += 1
        self.place("PWR_FLAG", f"#FLG{self.flags:02d}", "PWR_FLAG", x, y, {}, value_at=(0, -3.81))

    def text(self, body: str, x: float, y: float, size: float = 2.0) -> None:
        self.items.append(["text", Q(body), ["exclude_from_sim", "no"], ["at", x, y, 0], text_effects(size, justify="left"),
                           ["uuid", Q(self.uid("text", body))]])

    def render(self, title: str, revision: str) -> str:
        for at in sorted(p for p, n in self.ends.items() if n >= 3):
            self.items.append(["junction", ["at", *at], ["diameter", 0], ["color", 0, 0, 0, 0], ["uuid", Q(self.uid("junction", at))]])
        libs = [["symbol", Q(f"{LIB}:{name}"), *self.symbols[name]["node"][2:]] for name in sorted(self.used)]
        doc = ["kicad_sch", ["version", "20260306"], ["generator", Q("sch_generate")], ["generator_version", Q("10.0")],
               ["uuid", Q(self.uuid)], ["paper", Q("A2")],
               ["title_block", ["title", Q(title)], ["rev", Q(revision)], ["comment", 1, Q("Generated from the board by tools/sch_generate.py. Do not edit.")]],
               ["lib_symbols", *libs], *self.items, ["sheet_instances", ["path", Q("/"), ["page", Q("1")]]], ["embedded_fonts", "no"]]
        return dump(doc) + "\n"


def components(side: str) -> tuple[dict[str, dict], str]:
    """The board's parts, by reference, and its revision."""
    import pcbnew
    board = pcbnew.LoadBoard(str(ROOT / "pcb" / side / f"{side}.kicad_pcb"))
    out = {}
    for fp in board.GetFootprints():
        if fp.GetAttributes() & pcbnew.FP_BOARD_ONLY:   # mounting holes: not in the schematic
            continue
        nets: dict[str, str] = {}
        for p in fp.Pads():
            if p.GetNumber():
                assert nets.setdefault(p.GetNumber(), p.GetNetname()) == p.GetNetname(), f"{fp.GetReference()}.{p.GetNumber()}"
        out[fp.GetReference()] = {
            "value": fp.GetValue(), "footprint": fp.GetFPIDAsString(), "nets": nets,
            "bom": not fp.GetAttributes() & pcbnew.FP_EXCLUDE_FROM_BOM, "pos": not fp.GetAttributes() & pcbnew.FP_EXCLUDE_FROM_POS_FILES}
    return out, board.GetTitleBlock().GetRevision()


def draw(side: str) -> str:
    pins = yaml.safe_load((ROOT / "pcb" / "pins.yaml").read_text())
    comps, revision = components(side)
    sheet = Sheet(side, load_symbols())
    done: set[str] = set()

    def put(name, ref, x, y, **kw):
        c = comps[ref]
        # A pad the board leaves without a net is an unused pin: mark it, so the rules check knows.
        nc = [n for n in sheet.symbols[name]["pins"] if not c["nets"].get(n) or c["nets"][n].startswith("unconnected-")]
        sheet.place(name, ref, c["value"], x, y, c["nets"], c["footprint"], c["bom"], c["pos"], no_connect=nc, **kw)
        done.add(ref)

    # The wired circuits: no labels on these pins. A net that never leaves its circuit has no label;
    # KiCad names it after one of its pins, and sync_board() gives the board that name.
    wired = dict.fromkeys("1234")
    side_text = dict(ref_at=(3.81, -1.27), value_at=(3.81, 1.27), justify="left")

    # The key matrix: columns are vertical wires, rows horizontal ones. Where they cross they do not join.
    rows, cols = list(pins["rows"]), list(pins["columns"])
    keys = sorted((ref for ref in comps if ref.startswith("SW") and ref[2:].isdigit()), key=lambda r: int(r[2:]))
    sheet.text(f"Key matrix, {len(rows)} rows by {len(cols)} columns: column -> switch -> diode -> row (ZMK col2row).", 25.4, 20.32, 2.5)
    col_x = [round(62.23 + 50.8 * i, 4) for i in range(len(cols))]
    key_y = [round(48.26 + 30.48 * i, 4) for i in range(len(rows))]
    for ref in keys:
        n = ref[2:]
        x = col_x[cols.index(comps[ref]["nets"]["2"].removeprefix("COL_"))]
        y = key_y[rows.index(comps[f"D{n}"]["nets"]["1"].removeprefix("ROW_"))]
        # The diode's anode pin ends on the switch's pin 1.
        put("SW_Push", ref, round(x - 10.16, 4), y, ref_at=(0, -7.62), value_at=(0, -5.08), angles=wired)
        put("D", f"D{n}", round(x - 19.05, 4), y, ref_at=(0, -5.08), value_at=(0, -2.54), angles=wired)
        sheet.wire((x - 5.08, y), (x, y))
        sheet.wire((x - 22.86, y), (x - 22.86, y + 12.7))
    for name, x in zip(cols, col_x):
        sheet.label(f"COL_{name}", (x, 38.1), 90, ("net", name))
        sheet.wire((x, 38.1), *((x, y) for y in key_y))
    for name, y in zip(rows, key_y):
        y = round(y + 12.7, 4)
        sheet.label(f"ROW_{name}", (30.48, y), 180, ("net", name))
        sheet.wire((30.48, y), *((x - 22.86, y) for x in col_x))

    sheet.text("LEDs in data order. U2 drives LED24 through R4. R6 holds DIN low when U2 is disabled.", 25.4, 172.72, 2.5)
    by_din = {c["nets"]["4"]: ref for ref, c in comps.items() if ref.startswith("LED")}
    chain, net = [], comps["R4"]["nets"]["2"]
    while net in by_din:
        chain.append(by_din[net])
        net = comps[chain[-1]]["nets"]["2"]
    put("R", "R4", 25.4, 191.77, **side_text, angles=wired)
    sheet.label("LED_SHIFTED", (25.4, 187.96), 90, ("net", "LED_SHIFTED"))
    sheet.wire((25.4, 195.58), (45.72, 195.58))
    put("R", "R6", 25.4, 203.2, **side_text, angles=wired)
    sheet.wire((25.4, 195.58), (25.4, 199.39))
    sheet.power("GND", 25.4, 207.01)
    for i, ref in enumerate(chain):
        x, y = round(53.34 + 48.26 * (i % 7), 4), round(195.58 + 38.1 * (i // 7), 4)
        put("SK6812MINI-E", ref, x, y, ref_at=(5.08, -8.89), value_at=(5.08, -6.35), justify="left", angles=wired)
        sheet.power("VLED", x, round(y - 7.62, 4))
        sheet.power("GND", x, round(y + 7.62, 4))
        if i == len(chain) - 1:
            break
        if i % 7 < 6:
            sheet.wire((x + 7.62, y), (x + 40.64, y))
        else:  # back to the start of the next line
            sheet.wire((x + 7.62, y), (x + 12.7, y), (x + 12.7, y + 19.05), (40.64, y + 19.05), (40.64, y + 38.1), (45.72, y + 38.1))

    # Controller, battery path, LED supply switch.
    x0 = 406.4
    sheet.text("Controller (socketed nice!nano v2). Unused pins are marked.", x0, 20.32, 2.5)
    put(CONTROLLER, "U1", x0 + 50.8, 55.88, ref_at=(0, -19.05), value_at=(0, 19.05))
    put("SW_Push", "SW_RST1", x0 + 127.0, 43.18, ref_at=(0, -7.62), value_at=(0, -5.08))
    def at(x, y):
        return round(x0 + x, 4), y

    sheet.text("Battery, switch, then VBAT on the module's RAW pin. The charger is on the module.", x0, 99.06, 2.5)
    put("Conn_01x02", "J1", *at(20.32, 114.3), ref_at=(0, -5.08), value_at=(0, 7.62), angles=wired, mirror="y")
    put("SW_SPDT", "SW_PWR1", *at(76.2, 114.3), ref_at=(0, -7.62), value_at=(0, 7.62), angles=wired)
    sheet.wire(at(25.4, 114.3), at(48.26, 114.3), at(71.12, 114.3))
    # Labelled, though it goes nowhere else: the project's track width rule finds it by name.
    sheet.label("BAT_IN", at(48.26, 114.3), 90, ("net", "BAT_IN"))
    sheet.wire(at(25.4, 116.84), at(38.1, 116.84), at(38.1, 127.0), at(38.1, 129.54))
    sheet.wire(at(38.1, 127.0), at(50.8, 127.0))
    sheet.power("GND", *at(38.1, 129.54))
    sheet.flag(*at(50.8, 127.0))
    # The halves use opposite throws of the switch.
    vbat_y = 111.76 if comps["SW_PWR1"]["nets"]["1"] == "VBAT" else 116.84
    sheet.wire(at(81.28, vbat_y), at(91.44, vbat_y), at(104.14, vbat_y))
    sheet.power("VBAT", *at(91.44, vbat_y))
    sheet.flag(*at(104.14, vbat_y))

    sheet.text("LED supply: Q1 switches VBAT to VLED; Q2 drives its gate from LED_EN.", x0, 142.24, 2.5)
    sheet.text("R3 and C2 slow the turn-on. Q1's source (pin 2) is on VBAT.", x0, 147.32, 2.5)
    put("R", "R1", *at(58.42, 172.72), **side_text, angles=wired)
    put("C", "C2", *at(86.36, 172.72), **side_text, angles=wired)
    put("Q_PMOS_GSD", "Q1", *at(132.08, 180.34), ref_at=(6.35, -1.27), value_at=(6.35, 1.27), justify="left", angles=wired, mirror="x")
    put("R", "R3", *at(58.42, 187.96), **side_text, angles=wired)
    put("Q_NMOS_GSD", "Q2", *at(55.88, 200.66), ref_at=(6.35, -1.27), value_at=(6.35, 1.27), justify="left", angles=wired)
    put("R", "R2", *at(17.78, 207.01), **side_text, angles=wired)
    put("C", "C1", *at(134.62, 196.85), **side_text, angles=wired)
    # VBAT to R1, C2 and Q1's source.
    sheet.wire(at(58.42, 168.91), at(58.42, 165.1), at(86.36, 165.1), at(134.62, 165.1), at(134.62, 175.26))
    sheet.wire(at(86.36, 168.91), at(86.36, 165.1))
    sheet.power("VBAT", *at(58.42, 165.1))
    # Q1's gate, with R1, C2 and R3.
    sheet.wire(at(58.42, 176.53), at(58.42, 180.34), at(58.42, 184.15))
    sheet.wire(at(58.42, 180.34), at(86.36, 180.34), at(127.0, 180.34))
    sheet.wire(at(86.36, 176.53), at(86.36, 180.34))
    # R3 to Q2's drain; Q2's source to ground.
    sheet.wire(at(58.42, 191.77), at(58.42, 195.58))
    sheet.wire(at(58.42, 205.74), at(58.42, 213.36))
    sheet.power("GND", *at(58.42, 213.36))
    # LED_EN, from the controller, to Q2's gate and its pull-down.
    sheet.label("LED_EN", at(10.16, 200.66), 180, ("net", "LED_EN"))
    sheet.wire(at(10.16, 200.66), at(17.78, 200.66), at(50.8, 200.66))
    sheet.wire(at(17.78, 200.66), at(17.78, 203.2))
    sheet.wire(at(17.78, 210.82), at(17.78, 213.36))
    sheet.power("GND", *at(17.78, 213.36))
    # Q1's drain is VLED, with C1 to ground.
    sheet.wire(at(134.62, 185.42), at(134.62, 190.5), at(134.62, 193.04))
    sheet.wire(at(134.62, 190.5), at(149.86, 190.5), at(162.56, 190.5))
    sheet.power("VLED", *at(149.86, 190.5))
    sheet.flag(*at(162.56, 190.5))
    sheet.wire(at(134.62, 200.66), at(134.62, 213.36))
    sheet.power("GND", *at(134.62, 213.36))

    sheet.text("LED data translator. Enable OE only after both rails settle. Disable before power-off.", x0, 276.86, 2.5)
    put("TXU0101", "U2", *at(63.5, 302.26), ref_at=(0, -10.16), value_at=(0, 10.16),
        angles=dict.fromkeys("256"))
    sheet.power("VLED", *at(76.2, 297.18))
    sheet.power("GND", *at(76.2, 307.34))
    sheet.label("LED_OE", at(25.4, 307.34), 180, ("net", "LED_OE"))
    sheet.wire(at(25.4, 307.34), at(35.56, 307.34), at(50.8, 307.34))
    sheet.wire(at(35.56, 307.34), at(35.56, 312.42))
    put("R", "R5", *at(35.56, 316.23), **side_text, angles=wired)
    sheet.power("GND", *at(35.56, 320.04))
    put("C", "C10", *at(109.22, 302.26), **side_text, angles=wired)
    sheet.label("VCC_3V3_SW", at(109.22, 298.45), 90, ("net", "VCC_3V3_SW"))
    sheet.power("GND", *at(109.22, 306.07))
    put("C", "C11", *at(134.62, 302.26), **side_text, angles=wired)
    sheet.power("VLED", *at(134.62, 298.45))
    sheet.power("GND", *at(134.62, 306.07))

    # The bypass capacitors along the LEDs' supply: every capacitor from VLED to ground not drawn above.
    bypass = sorted((r for r, c in comps.items() if r not in done and c["nets"] == {"1": "VLED", "2": "GND"}), key=lambda r: int(r[1:]))
    sheet.text("VLED bypass: one where each column's branch leaves the trunk, and one by the thumbs.", x0, 231.14, 2.5)
    for i, ref in enumerate(bypass):
        x, y = at(17.78 + 20.32 * i, 251.46)
        put("C", ref, x, y, **side_text, angles=wired)
        sheet.power("VLED", x, round(y - 3.81, 4))
        sheet.power("GND", x, round(y + 3.81, 4))

    missing = set(comps) - done
    assert not missing, f"{side}: footprints with no symbol: {sorted(missing)}"
    bare = sorted(ref for ref in comps if not ref[-1].isdigit())
    assert not bare, f"{side}: KiCad calls a part unannotated unless its reference ends in a number: {bare}"
    return sheet.render(f"Split keyboard, {side} half", revision)


def sync_board(side: str) -> tuple[int, int]:
    """Check that the schematic joins the pins the board joins, then tie the board to the schematic.

    Each footprint gets the path of its symbol: KiCad's "Update PCB from Schematic" finds a symbol's
    footprint by it, and without one adds every part a second time.

    KiCad names a net with no label after one of its pins, "Net-(...)", and a pin marked unconnected
    "unconnected-(...)", and the parity check expects the board to carry the same names. They are read,
    like the paths, from KiCad's own netlist of the schematic, not rebuilt here. Returns the number of
    nets named and parts linked.
    """
    import pcbnew
    sch = ROOT / "pcb" / side / f"{side}.kicad_sch"
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "netlist.net"
        subprocess.run(["kicad-cli", "sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(out), str(sch)],
                       check=True, capture_output=True)
        netlist = parse(out.read_text())
    board = pcbnew.LoadBoard(str(sch.with_suffix(".kicad_pcb")))
    pads, joined = defaultdict(list), defaultdict(set)  # pin -> its pads; board net -> its pins
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            if pad.GetNumber():
                pads[fp.GetReference(), pad.GetNumber()].append(pad)
                joined[pad.GetNetname()].add((fp.GetReference(), pad.GetNumber()))
    todo = []
    for net in find(netlist, "nets")[1:]:
        name = find(net, "name")[1]
        pins = {(find(n, "ref")[1], find(n, "pin")[1]) for n in net if isinstance(n, list) and n[0] == "node"}
        was = {pad.GetNetname() for pin in pins for pad in pads[pin]}
        if name.startswith("unconnected-"):
            same = all(not w or w.startswith("unconnected-") for w in was)
        else:
            same = len(was) == 1 and joined[min(was)] == pins and (was == {name} or name.startswith("Net-("))
        if not same:
            raise SystemExit(f"{sch.name}: the drawing joins {sorted(pins)} as {name}; the board has {({w: sorted(joined[w]) for w in sorted(was)})}")
        if was != {name}:
            todo.append((name, pins, min(was)))
    for name, pins, old in todo:
        item = pcbnew.NETINFO_ITEM(board, name)
        board.Add(item)
        for pad in (p for pin in pins for p in pads[pin]):
            pad.SetNet(item)
        if name.startswith("Net-("):
            for track in board.GetTracks():
                if track.GetNetname() == old:
                    track.SetNet(item)
    linked = 0
    for comp in find(netlist, "components")[1:]:
        fp, path = board.FindFootprintByReference(find(comp, "ref")[1]), find(find(comp, "sheetpath"), "tstamps")[1] + find(comp, "tstamps")[1]
        if fp.GetPath().AsString() != path:
            fp.SetPath(pcbnew.KIID_PATH(path))
            linked += 1
    if todo or linked:
        pcbnew.SaveBoard(str(sch.with_suffix(".kicad_pcb")), board)
    return len(todo), linked


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--extract-symbols":
        extract_symbols(Path(sys.argv[2]))
        return 0
    if sys.argv[1:]:
        raise SystemExit(__doc__)
    for side in ("left", "right"):
        out = ROOT / "pcb" / side / f"{side}.kicad_sch"
        out.write_text(draw(side))
        (out.parent / "sym-lib-table").write_text(
            '(sym_lib_table\n  (version 7)\n  (lib (name "%s")(type "KiCad")(uri "${KIPRJMOD}/../../parts/symbols/keyboard.kicad_sym")'
            '(options "")(descr "The symbols this keyboard uses"))\n)\n' % LIB)
        print("wrote {}; on the board, named {} nets and linked {} parts".format(out.relative_to(ROOT), *sync_board(side)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
