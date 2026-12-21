# Showcase Scenes

**Rev. 0.2, 2026-12-19.** The new board views show the underside of the
[left half](../cad/scenes/renders/1080p/kb1-pcb-1-TXU0101.png) and
[right half](../cad/scenes/renders/1080p/retro-pcb-1-TXU0101.png).
U2 is the six-lead package at the centre. The tan components above it are C10 and C11,
with R5 above them. The two black resistors below U2 are R4 and R6.
These are design references. Fit and operation still need physical tests.

Two Blender files, `cad/scenes/kb1.blend` (keyboard 1, black) and `cad/scenes/retro.blend`
(keyboard 2, off-white with a burnt orange plate and stripe), are made by script from the
generated case files. Nothing in them is placed by hand, so a regenerated case is shown by
running the two scripts again. Do not edit the files: change `tools/scene_build.py`.

## What Is In Them

Each file has three scenes.

| Scene | Shows |
| --- | --- |
| `assembled` | Both halves on a desk, each turned 8° outwards. The retro one stands on its raked plinth |
| `exploded` | The left half taken apart along its assembly axis: screws, tray, battery, board, controller, plate, lid, switches, keycaps; and for the retro case its plinth and stripe ring |
| `pcb` | Underside close-up of U2 on the left PCB in kb1 and the right PCB in retro |

The first two scenes have five cameras each, bound to timeline markers at frames 1–5.
The PCB scene has one camera at frame 1.

| Frame | Assembled | Exploded |
| --- | --- | --- |
| 1 | Hero, three-quarter from the front left | Hero, three-quarter |
| 2 | Straight down | From the side |
| 3 | Low, from the front | From the front |
| 4 | Detail: the left half's thumb keys and lid | From above |
| 5 | The rear, showing the USB openings | Detail: switches and keycaps |

Each camera stands in a fixed direction and as near as keeps its subject in frame, so the
framing follows the model. Lighting is five area lights round the subject: cool, low and
rim-lit on a dark floor for the black keyboard; warm on a brown floor for the retro one.

**What is modelled and what is a stand-in.** The printed parts are the generated case files.
The keycaps are the KLP Lamé models and the switch is kiswitch's MX model, coloured as a
Kailh Speed Bronze from memory (clear top, bronze stem; the white base is a guess). The bare board, holes,
pads and selected RGB parts (U2, Q1–2, R1–6, C1–11) come from KiCad STEP exports.
Finishes and contact colours are illustrative. Tracks, silkscreen, solder, diodes,
hot-swap sockets, LEDs, connector and wiring are omitted. Controller, battery and
screws use the case generator's reference dimensions. Use the [PCB prints](../pcb/print/)
and KiCad files for orientation and assembly.

## Keycaps

Arranged as the owner's set is (owner, 2026-11-23), per half. The table the scenes are built
from is `keycaps` in [`layout/layout.yaml`](../layout/layout.yaml):

| Keys | Model | Count |
| --- | --- | --- |
| Number row and bottom row | Saddle Tilted, leaning towards the home row | 12 |
| The two middle rows | Saddle | 11 |
| Home row, index finger (C4R3) | Saddle Homing | 1 |
| The two inner thumb keys (T0, T1) | Thumb | 2 |
| The two outer thumb keys (T2, T3) | 1.5U Thumb V, lengthways | 2 |

A cap sits where the end of its stem hole meets the top of the switch's stem: its underside is
12.1 mm above the board and a Saddle's top 17.8 mm. Two things were my reading of the models:
the bottom row's tilted caps are turned round so they lean towards the home row, and the 1.5u
caps have their cut edge towards the user. The owner looked at the stills and said the keycaps
look right (2026-11-24). The caps themselves are still to be measured.

## Making Them

```sh
FreeCADCmd tools/scene_export.py                                 # meshes from KiCad 10.0.8 and FreeCAD 1.1.4
blender -b --python tools/scene_build.py                         # the two .blend files only
blender -b --python tools/scene_build.py -- --render             # and 22 stills at 1920 x 1080
blender -b --python tools/scene_build.py -- --render --size 2k   # 2560 x 1440
blender -b --python tools/scene_build.py -- --render --size 4k   # 3840 x 2160
blender -b --python-exit-code 1 --python tools/scene_build.py -- --render --size both  # 1080p and 4k
# a trial of filament colours on the retro case (body, accent; hex codes), hero views only:
blender -b --python tools/scene_build.py -- --render --colours darkbeige-orange=DBC8B6,FF671F --camera "1 hero"
```

`--only kb1` or `--only retro` does one keyboard. `--preview` renders small quick stills into
`cad/scenes/build/preview/` and leaves the kept files alone; use it to try a change.

Blender has no STEP import, so `tools/scene_export.py` converts the KiCad STEP exports, the case parts, the five
keycap models and the switch to STL in `cad/scenes/build/` (not kept in git), with a manifest
of positions. Run it after any case generator. Stills go to `cad/scenes/renders/<size>/`,
named `<keyboard>-<scene>-<camera>.png`.

**Rendering uses the graphics card.** Blender comes from the system NixOS config, not the devenv
shell (since 2026-12-21; before that the devenv built Blender 5.2.3 with CUDA and OptiX). It needs
CUDA support to use the cards. The script renders on every card that Blender finds,
together: here the RTX 5070 Ti and the RTX 5060 Ti (owner, 2026-11-24). With none it falls
back to the CPU. Measured here: the 20 stills at 4k took 10 minutes on the 5060 Ti alone and
8 minutes 35 seconds on both cards. The second card helps little. Keeping the scene
loaded between stills (`use_persistent_data`) was tried and made no difference: about 22
seconds a still either way. What the rest of that time goes on has not been measured. On the CPU (a Ryzen 9 3900X) the 1080p set took 24
minutes and one 4k still 4 minutes, about eight times slower. Those figures are for the earlier 20-camera set.
The new set has 22 views per size. The two kept sizes use 160 maximum samples,
adaptive threshold 0.015 and denoising. The 2k set is optional.

## Credit And Licence

The keycap models are **KLP Lamé by braindefender**
(<https://github.com/braindefender/KLP-Lame-Keycaps>), CC BY-SA 4.0. The scene files and keycap views are CC BY-SA 4.0 and must
carry that credit wherever they are shown. The PCB components use the
[KiCad library licence](../parts/3d/kicad/LICENSE.md). The switch model is from kiswitch (MIT / CC BY-SA
4.0). The same note is in a text block named `CREDITS` inside each `.blend` file.

## Limits

- The keycaps are the published models; the moulded set may differ. To check when measured.
- Since 2026-11-24 `tools/scene_build.py` reads which cap goes where from
  `layout/layout.yaml`. The table was compared with the script's old one for all 28 keys and
  is the same. The kept `.blend` files and stills are built from it.
- `--colours` writes its scene file and stills to `cad/scenes/build/` only, so a trial never
  replaces the kept files. A trial is lit for judging colour, not for mood: white lamps, a
  grey floor and no colour grading. It shows nominal hex codes, and one finish for every part.
- The retro case's body, plate and stripe are its filaments' nominal colours (Bambu PETG
  Basic Dark Beige #DBC8B6 and Orange #FF671F; owner, 2026-11-24), seen under the scene's warm
  lamps on a brown floor, which push them towards orange. A print will not match a hex code
  exactly. Every other colour is picked by eye, keyboard 1's black and the keycaps included.
- The prints are shown smooth, with a fine grain: no layer lines or bed texture.
- No power switch is shown, so its slot shows the controller's USB connector behind it as a
  bright shape.
- The retro plinth's rake and the halves' 8° turn are the only posing; no tenting wedges, no
  dongle, no cables.
- A black keyboard on a dark floor is lit for mood: detail in the shadows is lost by design.
