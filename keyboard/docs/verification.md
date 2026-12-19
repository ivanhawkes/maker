# Verification Plan

The [digital results](#digital-results-so-far) record completed checks. Physical bring-up
remains pending. Record the date, revision, equipment, method, result, pass criteria and
remaining limitations for each test.

## Digital And Design Review

- Inspect the original FreeCAD model and exports; record units, bounding geometry, switch coordinates and orientations, plate cutouts, and any discrepancies. Verify the right-hand mirror against the left and verify keycap and switch clearances.
- For every layout change, compare CAD, plate, electrical design, and firmware physical/matrix mappings; verify left/right orientation and key position correspondence.
- Review component data sheets, pin allocations, LED logic and supply voltages, current limits, charging and protection, antenna keep-outs, connectors, and enclosure fit.
- Run CAD validity and interference checks. For a PCB, run schematic electrical-rule and PCB design-rule checks and review manufacturing outputs against the source. For hand wiring, review and check the wiring diagram instead.
- Check the sliced parts against the verified printer build volume. Record material, nozzle, orientation, support strategy, slicer version and settings; test fit coupons, fastener retention, and print strength before a full case.
- Build all three firmware targets using recorded pinned versions; verify the keymap and build artifacts correspond to the correct controller roles. Document how to flash and recover each device.

## Physical Bring-Up

- Before connecting a cell, inspect polarity and assembly, check for shorts, and use appropriately limited power for initial checks. Verify supply rails, power switching, charging, and protection against the selected component specifications; measure charging and operating temperatures under defined conditions. Stop for unexpected current, heating, damage, or swelling.
- Verify every key and diode, simultaneous presses and releases, correct left/right mapping, and absence of stuck keys. Test USB enumeration and typing on the intended PC operating systems.
- Test initial bonding and recovery procedures, both halves reconnecting after power cycling, one half missing or reconnecting, and central USB disconnect/reconnect. Document limitations and recovery steps.
- Measure each half's active, connected-idle, and sleep current, including wake and reconnect behavior. Record measurement supply voltage, board and firmware versions, enabled peripherals, and LED state; distinguish whole-board measurements from battery-side current and avoid extrapolating from unmeasured sleep behavior.
- Verify normal keyboard operation with no LEDs populated. In an RGB-populated build, check every LED, color, brightness, available effects, and off/sleep behavior on both halves. Measure representative current and runtime with lighting on and off; record battery capacity, brightness, use pattern, and test conditions.
- Test charging and use while connected only if the selected power path supports it. Inspect cell retention, insulation, connectors, battery access, and cable strain relief.
- Verify flat and tented stability, clearances throughout the chosen adjustment range, switch fit, fasteners, and the owner's hand comfort. Check charging and USB cable access in normal use.

## Checks The Design Work Has Asked For

**First: the controller's acceptance tests** in [controller.md](controller.md#tests-to-pass).
The board bought is a clone, and two of its tests come before any cell is connected.

Specific checks that the design work to date has left for the bench. Each links to where the
question arose. None is done.

- **Charge time against the charger's safety timer (genuine nice!nano v2 only).** Charge the chosen cell from its
  protection cut-off on the nice!nano, LEDs off, and time it. Note whether the orange LED goes
  out (done) or flashes at about 2 Hz (timer fault), and whether replugging USB restarts the
  charge. Expected from the datasheet: about 5 h for a 400 mAh cell, at the timer's limit
  ([pcb.md](pcb.md#charger-check-against-the-datasheet-2026-11-24)).
- **The power budget's three currents**, lighting off: deep sleep, connected and idle, and a
  key held, into the battery connector with a power profiler
  ([architecture.md](architecture.md#power-budget-2026-11-24)). In particular whether the
  lighting feature's SPI draws its 60 µA with the lighting off.
- **Charging with the lighting on.** Identify the fitted charger and verify that its power
  path supports operation while charging. If supported, compare charge current and
  termination with VLED off and with the LEDs powered but dark. The nice!nano's BQ24075
  analysis does not apply to the [Tenstar](controller.md#what-it-changes-in-this-design).
- **LED switching, current and logic levels** are covered in [RGB power and data](#rgb-power-and-data).
- **The lighting's fades** ([firmware/README.md](../firmware/README.md#lighting)): lit for 60 s
  after the last key press, black 5 s later, supply off within a second of that; 50 ms to
  light up; a key during the fade-out brings it back. Judge whether the straight-line
  fade-out looks even, and how visible its steps are near black.
- **The moulded keycaps against the published models:** measure a 1u and a 1.5u cap, and the
  gap between T2 and T3 on the plate (0.56 mm from the models;
  [layout/README.md](../layout/README.md#keycap-outlines-in-the-check-2026-11-24)).
- **The bought parts against the 1:1 prints** in `pcb/print/`, one real LED's pinout with a
  meter, the antenna's extent on the module and a socket's seated height
  ([pcb.md](pcb.md#open-items)).
- **Before an order:** `tools/pcb_check.py`, `tools/fab_generate.py` and its `--check`, then
  each zip in the board house's own viewer
  ([pcb.md](pcb.md#fabrication-outputs-2026-11-24)).

### RGB Power And Data

**Pending on both halves.** First verify RAW/B+ continuity, USB isolation and the USB-only
RAW voltage on the [Tenstar module](controller.md#tests-to-pass) before connecting a cell.
Use a current-limited bench supply for the initial sweep. Record the board, firmware,
LED part and fitted R3–R6, C2, C10 and C11 values with the traces. See the
[rev. 0.2 circuit](pcb.md#rev-02-led-data-translator).

1. **Startup and shutdown.** Scope VBAT, VLED, LED_EN and DIN at LED24 pin 4. Capture
   first boot, boot with saved settings, reset, wake, manual on/off, rapid toggling,
   idle and sleep. Record VLED rise and decay, peak inrush and VBAT sag. Check for resets.
   Verify DIN stays low through rail transitions and while off, and stays within
   −0.5 V to local VLED + 0.5 V throughout. Capture U2 pins 1, 5 and 6.
   Check that VCCA tracks the GPIO rail and OE stays low until both rails are valid,
   including when startup is cancelled. Check the 50 ms wait on a cold start.
   Confirm the last frame and reset finish before OE falls and LED_EN follows.
2. **Powered operation.** Measure the controller logic supply and DIN high/low levels
   and pulse widths at full charge. Check against the selected LED's guaranteed limits
   at the actual supply. Record any gaps in the manufacturer's specifications. With
   28 LEDs at 20 % white, measure voltage at the first and most distant LEDs under load.
   There is no firmware low-voltage cutoff yet. Stop the test before the lowest LED
   falls below 3.7 V. Establish cutoff margin under load and hysteresis before
   relying on battery-powered RGB through discharge.
3. **Current.** Measure average and peak current through SW_PWR1 on battery power,
   including PWM pulses. Compare with the switch, wiring and cell limits. The estimated
   0.23 A average LED draw alone cannot establish compliance with the 0.3 A switch rating.
4. **Full power-off.** Enable lighting from the other half while this half is idle.
   Check for a dark but powered chain here and after first boot. After each shutdown,
   record residual VLED and compare settled current with the LED branch disconnected
   under the same controller conditions. Investigate any sustained feed through DIN.
   Include the measured off-state draw in the [whole-half runtime test](architecture.md#power-budget-2026-11-24).

## Digital Results So Far

Computer checks only, each repeatable with the command given in the linked document.

| Date | Check | Result |
| --- | --- | --- |
| 2026-12-19 | [Rev. 0.2 boards](pcb.md#rev-02-led-data-translator), KiCad 10.0.8 | Zero DRC errors, opens, parity differences and ERC violations. Both 28-key matrices, both LED chains, shifter connections, switch and fabrication sets passed. See linked warning counts. |
| 2026-12-19 | [Reference renders](scenes.md#making-them), Blender 5.2.3 | Both scene files rebuilt. Checked 44 PNGs, 22 each at 1920 × 1080 and 3840 × 2160, including both U2 close-ups. |
| 2026-12-19 | [BOM and purchasing checks](pcb.md#provisional-parts-list-2026-11-23) | Both BOMs have 107 placements in 18 rows. The 15 distinct LCSC codes include one already ordered line. Of the other 14, ten exact matches and two alternatives had stock. The proposed quantities totalled US$36.93 before shipping and tax. |
| 2026-12-19 | [Firmware checks](../firmware/README.md#checks) | Left, right, dongle and reset compiled. Generated shield, built GPIO and timing checks, native fade test and simulated power sequence passed. |
| 2026-12-19 | [Layout](../layout/README.md), [case](case.md) and [retro](case-retro.md), FreeCAD 1.1.4 | `python3 tools/layout.py check` and `check-cad` passed. The case reports cover 140 part envelopes per half. The 5°, 10° and 15° wedges passed the fit checks. |
| 2026-12-19 | [RGB power and data review](pcb.md#rgb-power-and-data-review-2026-12-19), KiCad 10.0.8, rev. 0.1 | Both schematics had zero ERC violations and a complete 28-LED chain. The generated shield matched its sources. The old design left data isolation, voltage margin, supply range and sequencing unresolved. |
| 2026-11-24 | `tools/layout.py check`, with the keycaps' real outlines | 0 failures; tightest caps T2–T3, 0.56 mm ([layout/README.md](../layout/README.md#keycap-outlines-in-the-check-2026-11-24)) |
| 2026-11-24 | `tools/pcb_check.py` | Both boards: 0 unconnected, 0 errors, parity and ERC clean ([pcb.md](pcb.md#fabrication-outputs-2026-11-24)) |
| 2026-11-24 | `tools/fab_generate.py`, and gerbonara reading the zips | Both boards pass every check ([pcb.md](pcb.md#fabrication-outputs-2026-11-24)) |
| 2026-11-24 | Firmware: four images built, `tools/zmk_generate.py --check-build`, the fade's test | All pass; compile only ([firmware/README.md](../firmware/README.md#checks)) |
| 2026-11-24 | Charger against TI's datasheet | On paper ([pcb.md](pcb.md#charger-check-against-the-datasheet-2026-11-24)) |

## Acceptance Record

No results recorded yet. The future implementation should add a dated test report with actual results and outstanding issues, and obtain the owner's comfort and usability approval before calling the design complete.
