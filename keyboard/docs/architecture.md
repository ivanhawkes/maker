# Proposed Architecture

This document records a direction for investigation, not a finalized design. Confirm hardware, component specifications, firmware version, and user choices before implementation.

```text
Left half                     Desk controller                     Right half
MX switches + RGB             BLE central                        MX switches + RGB
MCU + rechargeable battery  -- BLE -->  MCU  <-- BLE --  MCU + rechargeable battery
                                      |
                                  USB keyboard
                                      |
                                      PC
```

Each half scans its own switches and controls its lighting. The desk controller receives events from both halves, applies the keymap, and exposes a USB HID keyboard to the PC. This is a proposed logical topology; the precise hardware and wireless pairing behavior must be verified.

## Firmware Research

[ZMK](https://zmk.dev/) is a strong open-source candidate: its [split keyboard documentation](https://zmk.dev/docs/features/split-keyboards) describes a BLE central connected to multiple peripherals, and its [dongle guide](https://zmk.dev/docs/hardware-integration/dongle) describes a USB-connected central with both halves as peripherals. The guide calls for matching physical layouts and matrix transforms across parts and a mock key scanner on a keyless central. Follow the documentation for the chosen, pinned version; do not assume development documentation exactly matches a release.

ZMK's [lighting documentation](https://zmk.dev/docs/features/lighting) says its RGB underglow feature can also drive per-key addressable LEDs. This does not by itself establish support for arbitrary per-key effects or the desired LED, voltage, and controller combination. Verify the desired controls and power behavior with the selected parts. The halves cannot operate as independent host keyboards in the described ZMK peripheral configuration without changing the architecture or firmware.

### Controller

**Decided 2026-11-22:** the nice!nano (nRF52840) is used for both halves and the desk controller; see [concept.md](concept.md). It is on the [ZMK hardware list](https://zmk.dev/docs/hardware) and provides BLE, USB device support and on-board LiPo charging. The pinned ZMK release is not yet selected. The GPIO budget, charging behaviour and electrical integration still need checking against the published pinout and schematic. (Earlier ESP32-S3 research is in git history before this change; those boards and the in-stock Pico boards are not part of the build.)

Before a PCB commitment, use the ordered nice!nanos to test both halves connected at once to a USB HID central (the dongle build), reconnect and bonding persistence, key events, and representative active, connected-idle, and sleep current. Compare against an agreed runtime target. Distinguish a compile-only result from real measurements. Consult the owner before flashing boards or undertaking physical testing.

### Firmware And Pin Research (2026-11-22)

This is desk research from published sources and the ZMK repository. Nothing has been built,
flashed or measured.

**ZMK version.** From the GitHub API and repository files on 2026-11-22:

| Ref | Date | Zephyr | Dongle docs | `ZMK_RGB_UNDERGLOW_AUTO_OFF_IDLE`, `_EXT_POWER`, `ZMK_IDLE_TIMEOUT` | nice!nano board |
| --- | --- | --- | --- | --- | --- |
| `v0.3.0` (latest release) | 2025-08-01 | `v3.5.0+zmk-fixes` | Yes (`docs/development/hardware-integration/dongle.mdx`) | All present | `nice_nano_v2` (Zephyr hardware model v1) |
| `main` (active; last commit 2026-11-14) | rolling | `v4.1.0+zmk-fixes` | Yes (`docs/hardware-integration/dongle.mdx`) | All present | `nice_nano` with revision `2.0.0` (hardware model v2) |

- **Tradeoff:** v0.3.0 is the only stable release, but it is 15 months old and uses
  Zephyr 3.5. `main` uses Zephyr 4.1 and is where development happens, but it would have
  to be pinned to a specific commit. The board names and some configuration differ between
  them.
- **Toolchain risk:** the devenv shell provides GCC 15 (`gcc-arm-embedded` 15.3) rather
  than the Zephyr SDK, and building Zephyr 3.5 with GCC 15 is unverified. ZMK's standard
  GitHub Actions build, which uses a pinned container image, is the fallback.
  **Resolved for the pinned `main` commit, 2026-11-23:** all images build with GCC 15.3.1 on
  Zephyr 4.1 ([firmware/README.md](../firmware/README.md)). Compile only.
- **Gradual fade:** neither ref has a built-in fade-to-black. `AUTO_OFF_IDLE` switches the
  lighting off when the keyboard goes idle. **Written 2026-11-24** as a led strip driver in
  this project's firmware module, with no change to ZMK
  ([firmware/README.md](../firmware/README.md#lighting)). Compile only.
- **Settings precedence, found 2026-11-24:** ZMK merges `config/<shield>.conf` after the
  shield's own `.conf`, so a user setting overrides the shield's. A limit the board depends
  on (the 20 % LED cap) therefore needs a build-time check, which the fade driver has.
- **Module name, found 2026-11-24:** a ZMK module with a `CMakeLists.txt` needs `name:` in
  its `zephyr/module.yml` when it is passed as `workspace/..`: Zephyr otherwise names it
  `..` and the build directories collide.

**Dongle display.** [englmaxi/zmk-dongle-display](https://github.com/englmaxi/zmk-dongle-display)
(MIT; last push 2026-02-21) replaces the status screen on a ZMK dongle.

- **Displays:** 128 × 64 I²C OLEDs, either the 0.96" SSD1306 or the 1.3" SH1106. 128 × 32
  works with some widgets removed.
- **Shows:** active modifiers, layer name, output status and the halves' battery levels.
- **Versions:** it tracks ZMK `main`, and its README says to use its `v0.3` branch with ZMK
  v0.3. For a nice!nano, use `pro_micro_i2c`.

**nice!nano.** Sources: ZMK board files at both refs, and
[nicekeyboards.com docs](https://nicekeyboards.com/docs/nice-nano/).

| | v1 | v2 |
| --- | --- | --- |
| VCC switch (P0.13) | `GPIO_ACTIVE_LOW`: high turns VCC off. The docs' "set it to high" note is the v1 behaviour | `GPIO_ACTIVE_HIGH` (ZMK definition) |
| Battery sense | Voltage divider on P0.04/AIN2, which uses that pin | Internal VDDH monitor (`zmk,battery-nrf-vddh`); no pin |

- **Check on arrival:** the board revision, because firmware differs. Bench-check the VCC
  switch polarity.
- **GPIO:** 18 on the Pro Micro edge, plus 3 on the underside (21 in total, per the docs).
  The edge pins map to P0.08, P0.06, P0.17, P0.20, P0.22, P0.24, P1.00, P0.11, P1.04, P1.06,
  P0.09, P0.10, P1.11, P1.13, P1.15, P0.02, P0.29 and P0.31.
- **Pin use:** P0.09 and P0.10 are the nRF52840's NFC pins. Which pins Nordic limits to
  low-frequency I/O must be checked in the nRF52840 Product Specification before the LED data
  pin is chosen. The current SPI encoding sends LED symbols at 500 kbit/s.
- **Power:** VCC is "3.3V", with the regulator's current limit not stated. The board charges
  a "3.7v" LiPo from USB-C at about 100 mA, or about 500 mA with the "boost" jumper; the docs
  suggest 100–500 mAh cells at the default rate and up to 2000 mAh. The docs warn LEDs "can eat
  1mA each even when off".
- **Assembly:** do not socket B+ or B−.

**Pin budget per half, rev. 0.2** ([pin assignments](../pcb/pins.yaml))

| Function | Pins | Notes |
| --- | --- | --- |
| 4 × 7 matrix with diodes | 11 | Matrix scanning is low-frequency |
| LED data | 1 | P0.11 drives U2 A. U2 BY drives LED24 through R4 |
| LED power | 1 | P0.31 drives Q2. P0.13 controls VCC for U2 VCCA |
| Translator OE | 1 | P0.29 enables U2 after startup |
| Battery sense | 0 | v2 internal monitor |
| **Total** | **14 of 18** | Two spare GPIOs and two NFC pins to avoid. |

**LED supply.** The owner chose option B on 2026-11-23. The [rev. 0.1 review](pcb.md#rgb-power-and-data-review-2026-12-19)
found two open issues with the SK6812MINI-E. It needs 3.7–5.5 V at the LED, and its data
input can feed the chain while the supply is off. The [rev. 0.2 translator](pcb.md#rev-02-led-data-translator)
addresses the data interface. Low-voltage operation still needs a decision.

| Option | Approach | Tradeoffs |
| --- | --- | --- |
| A | SK6812MINI-E on the 3.3 V switched VCC | Common hobby practice, but out of specification; colour and brightness may suffer. Simplest. Bench test before relying on it |
| B | LEDs on the battery through a GPIO-controlled load switch | Avoids converter losses. Needs a low-voltage lighting cutoff allowing for voltage drop under load. |
| C | 5 V boost with true shutdown plus a level shifter | Supports lighting over more of the discharge. Adds parts, board area and losses, and increases battery current at low voltage. |
| D | A reverse-mount addressable LED rated for 3.3 V | None found in this search; needs more research |

- **Current:** whichever option is chosen, lighting needs a brightness cap. 28 LEDs at full
  white draw far more than a small LiPo or the 3.3 V regulator is known to supply.
- **Owner context:** lighting is expected to be used lightly, if at all.

## Mechanical And Layout

Inspect the FreeCAD model and exported files to establish units, geometry, switch locations and orientations, plate thickness, and reference planes. Confirm which existing file is authoritative for each feature. Preserve the accepted left-hand geometry; derive the right-hand geometry by mirroring and verify it, including thumb positions and switch/keycap clearance. Keep a documented editable layout reference so small later moves can be propagated to every affected artifact.

Design around the selected switches and keycaps, battery enclosure and retention, controller and antenna clearance, charging access, fasteners, and optional tenting. Investigate flat use, stable tenting, hand clearance, accessible connectors, repairability, and manufacturing tolerances. Mirroring the case does not automatically make component footprints, connectors, or an assembled PCB electrically interchangeable.

The owner intends to print the cases on a Bambu Labs X2D. Confirm the exact model and build volume, available materials and nozzle, and slicer with the owner before setting constraints. Plan print orientation, support strategy, layer strength, tolerances, fit coupons, fastener retention, and any needed part splitting. Record the chosen material, slicer version, settings, and measured fit; do not assume a material is safe near the battery or charger without checking actual temperatures and specifications.

### Tenting

The owner approved interchangeable printed wedges: removable supports beneath each half at different fixed angles. Aim for a broad base, non-slip feet, and a repeatable attachment or locating feature once the case geometry is known. Changing angles requires swapping parts. Approximately 5, 10, and 15 degrees are suggested trial angles, not final specifications.

Raise the inner edges to tent the halves, preserve a flat configuration, and test comfortable angles before choosing final geometry. Avoid interference with the battery, PCB, charging port, and antenna. Verify actual printability, fit, strength, and resistance to sliding and tipping.

## Electrical And Power

The owner intends to have custom PCBs made by PCBWay or JLCPCB; compare bare-board and assembly options, available parts, design rules, and outputs before selecting a service. Determine matrix dimensions and diode orientation from the actual layout and controller pins. Select the RGB LEDs and driver based on switch geometry, supply and logic voltage compatibility, controller support, brightness, and actual electrical specifications. The switch matrix, BLE, and charging must work when no LEDs are populated; specify optional LED-related components and firmware configuration independently of required keyboard circuits. If LEDs are populated, account for the selected LED chain topology and document supported population patterns rather than assuming partially populated chains work.

Each half needs a suitable rechargeable cell and a validated charging and protection design. Battery specification and design are deferred for Claude. When undertaken, assess charge current and thermal limits against the exact cell and charger specifications; provide insulation, strain relief, safe battery retention, power control, and safe charging access. Check operation while charging and USB/battery power-path behavior instead of assuming they are supported. Document power-off behavior, sleep, LED idle current and whether the LED supply needs switching. Verify radio antenna clearance and avoid placing conductive parts or batteries where the controller vendor prohibits them.

Estimate battery life only after choosing the cell, LED count, brightness, and controller: compare usable capacity with measured or defensibly estimated average current for typing, idle, sleep, and lighting states. Confirm with real measurements; do not treat theoretical estimates as runtime guarantees.

## Power Budget (2026-11-24)

An estimate from published figures, for each half. **Nothing is measured**: it is here to give
"weeks per charge" a number to agree and a current to measure against, not to promise a
runtime. The dongle runs from USB and has no budget.

**These figures are for a genuine nice!nano v2.** The board bought is a clone
([controller.md](controller.md)), reported to draw anything from 4 µA to 700 µA more
depending on its batch. Its measured currents decide whether it meets the target.

**Inputs.** ZMK's power profiler data at the pinned commit
(`firmware/workspace/zmk/docs/src/data/power.js` and `components/power-estimate.js`), which
ZMK says were measured on nice!nanos with a Nordic Power Profiler Kit, to ±20 %:

| Item | Current | When |
| --- | --- | --- |
| nice!nano v2: regulator 15 µA, other 3 µA | 18 µA | Always, deep sleep included |
| Cell self-discharge, 5 % a month | 28 µA for 400 mAh | Always |
| Split peripheral, connected and idle | 20 µA | Awake |
| A key held down: 365 µA, for 2 % of the time (ZMK's assumption) | 7 µA | Awake |
| The lighting feature's SPI, "while underglow is turned on" | 60 µA | Awake. Counted here even with the lighting off, since it is not clear the SPI rests then: the cautious reading |

- "Awake" is any time within 15 minutes of a key press on that half; after that the half is
  in deep sleep (`CONFIG_ZMK_IDLE_SLEEP_TIMEOUT=900000`, as built) and only the first two rows
  apply.
- As built, the matrix is scanned on interrupts, not polled, which is what ZMK's idle figure
  assumes, and nrfx's workaround for the nRF52840's SPIM3 current fault (anomaly 195) is
  compiled in.
- Usable capacity is taken as 85 % of the label (ZMK's figure); the worst case is 80 % and
  20 % more current.
- Not included, all small or unknown: the cell's protection circuit (a few µA, typically),
  leakage through the LED supply switch, and battery-level reports.

**Lighting off.** Average current is 46 µA plus 87 µA for the share of the day the half is
awake (400 mAh cell):

| Awake each day | Average current | Per charge | Worst case |
| --- | --- | --- | --- |
| 4 h | 60 µA | 34 weeks | 26 weeks |
| 8 h | 75 µA | 27 weeks | 21 weeks |
| 12 h | 89 µA | 23 weeks | 18 weeks |
| 24 h (never asleep) | 133 µA | 15 weeks | 12 weeks |

At 8 h a day, other cells: 120 mAh gives 11 weeks (worst 9), 600 mAh 34 weeks, 1100 mAh
45 weeks. Self-discharge is over a third of the 400 mAh figure, so a larger cell gains less
than its capacity suggests. Without the 60 µA for the SPI the 400 mAh figure is 37 weeks.

**Lighting on.** The LEDs at the cap draw about three thousand times the rest. From the
[electrical review](pcb.md#electrical-review-2026-11-23): 0.23 A with all 28 at white at the
20 % cap, and 28 mA powered but dark. A 400 mAh cell gives about 1.5 hours of white at the
cap, or 12 hours of dark-but-powered. So "weeks per charge" holds only with the lighting off,
as the requirement says, and the rule that the LED supply goes off when idle is what keeps a
lit keyboard from emptying itself in half a day.

**Target and test** ([decisions](decisions.md)). The target is the owner's (2026-11-24): at
least 8 weeks per charge with no LED lighting. The conditions and the test are Claude's
proposal:

- **At least 8 weeks per charge for each half, lighting off, 8 hours awake a day, on the
  400 mAh cell.** That allows an average of 253 µA; the estimate is 75 µA, so there is a
  factor of three in hand for what is not counted and for the figures being wrong.
- **Test:** measure the current into the battery connector at about 3.8 V in three states,
  lighting off: deep sleep (18 µA expected, plus the protection circuit), connected and idle
  (about 40 to 100 µA), and a key held (about 380 µA more). Weight them as above. Pass if the
  average is 253 µA or less. A multimeter's burden voltage upsets readings this small: use a
  power profiler or a µCurrent-style adapter.

**What it means for the cell.** Runtime does not decide the cell's size: even 120 mAh meets
"weeks". The 400 mAh cell the case is built round is kept as the recommendation; it gives
about six months, and three times the lit time of the small one. Daily use takes about
2 mAh, so a top-up is minutes, and the charger's safety timer
([charger check](pcb.md#charger-check-against-the-datasheet-2026-11-24)) only matters for a
charge from flat.

## References

- [ZMK dongle integration](https://zmk.dev/docs/hardware-integration/dongle)
- [ZMK split keyboards](https://zmk.dev/docs/features/split-keyboards)
- [ZMK lighting](https://zmk.dev/docs/features/lighting) and [RGB hardware integration](https://zmk.dev/docs/hardware-integration/lighting/underglow)
- [ZMK power profiler](https://zmk.dev/power-profiler)
- [Claude Code project instructions](https://code.claude.com/docs/en/memory)