# Source2 Tools for Maya

Source 2 tools for Maya 2023 – 2027, built for modding Deadlock. Import a hero, swap in your own model,
fit the hero skeleton and weight it, preview the hero's animations, then build and install the mod, all inside Maya.

| Maya | Python | Qt | Status |
|------|--------|----|--------|
| 2023 / 2024 | 3.9 / 3.10 | PySide2 | supported (code + tests verified on Python 3.9) |
| 2025 / 2026 / 2027 | 3.11 / 3.13 | PySide6 | supported (tested on 2027) |

## What it does
* **Import**: Deadlock heroes (decompiled automatically with Source2Viewer, with their real textures), `.dmx`
  (Source 2 / Source 1), `.smd`, and compiled Source 1 / Garry's Mod `.mdl` models with their `.vtf` textures.
  Also available under **File → Import / Export**.
* **Skeleton fitting**: the hero skeleton (same bones, names, hierarchy) is fitted *into* your model, so the mesh keeps
  its authored shape. Auto-fit through a bone map (ValveBiped → Deadlock preset included), then fine-tune: snap joint
  to selected components, mirror L↔R, reset joint, x-ray joints, hide helper bones.
* **Bind & weights**: bind by retargeting the model's own weights, by transferring from the hero mesh, or Maya auto-bind;
  Rebind (keep weights) after moving joints; paint / mirror / smooth / prune / hammer / copy-paste weights.
* **Animations**: browse all of the hero's in-game animation clips (Graves: 321) and play them on your fitted model,
  either *game-accurate* (bones exactly where Deadlock puts them) or *rotation-only*; playblast previews.
* **Textures & UVs**: per-material texture slots and Deadlock settings (alpha test, double sided, roughness, metalness,
  outline colour/strength, rim light, self-illum), hero reference textures, UV editor, UV snapshot export for painting,
  checker preview, and UV/texture checks that select the problem faces.
* **Validate**: unknown bones, >4 influences, unnormalized weights, missing UVs or materials, bind pose. Clicking an issue selects the problem components.
* **Build mod**: exports DMX, writes Deadlock hero materials (`pbr.vfx`, NPR toon lighting + outline) from your
  Maya shaders (color / normal / alpha), edits the hero `.vmdl` (keeping skeleton, animations, hitboxes,
  camera attachments), compiles with the CS2 Workshop Tools compiler, and packs a `pakNN_dir.vpk`.
* **Install / uninstall** into `Deadlock/game/citadel/addons`. It always picks a free pak slot and never overwrites
  or removes another mod's pak. Our paks carry a marker file.

## Requirements
1. **Deadlock** (Steam).
2. **Counter-Strike 2 + CS2 Workshop Tools** (Steam → Library → Tools → *Counter-Strike 2 Workshop Tools*).
   This provides `resourcecompiler.exe`; Deadlock doesn't ship one.
3. **Source2Viewer CLI** (free, open source): https://github.com/ValveResourceFormat/ValveResourceFormat/releases
   (`cli-windows-x64.zip`). Point the plugin's *Setup* tab at `Source2Viewer-CLI.exe`, or drop it in `source2_tools/bin/`.
4. `gameinfo.gi` must mount `citadel/addons`. Deadlock Mod Manager already does this, and the plugin offers to patch it (with a backup).

## Install (drag & drop)
1. Copy the `source2_tools` folder somewhere permanent.
2. Drag `source2_tools/install/drag_and_drop_install.mel` into the Maya viewport.
3. A **Source2** shelf tab and a **Source2** menu appear (the plugin auto-loads on the next start).

## The Source2 shelf
Buttons in workflow order (right-click a button with a corner mark for its options):

| Group | Buttons |
|---|---|
| Setup | **SET** settings (paths) · **HUB** optional docked panel with everything |
| Import | **HERO** import hero · **MDL** import model (.mdl/.smd/.dmx) · **TEX** hero reference textures |
| Rig | **FIT** fit skeleton · **SNAP** joint to selection · **L>R / R>L** mirror · **RESET** joint · **XRAY** joints · **HIDE** helper bones |
| Weights | **BIND** (retarget / hero transfer / auto) · **REB** rebind keep weights · **PAINT** · **MIR** mirror · **SMTH** · **PRUN** · **HAM** · **COPY / PASTE** |
| Check | **VALID** validate · **UV** snapshot · **TEX** textures & UVs window |
| Animate | **ANIM** animation browser · **POSE** back to bind pose |
| Build | **BUILD** build mod · **MODS** installed mods / uninstall |

## Model swap, step by step
1. **HERO** → pick a hero (e.g. *Graves (necro)*). It decompiles once and caches; **TEX** shows its real textures.
2. **MDL** → your model. Right-click: *fit to hero* (uniform scale + facing, recommended) or *import as authored*.
3. **FIT** → the hero skeleton is copied to `<hero>_fit` and fitted into your model. Check joints sit at elbows, knees,
   wrists; adjust with **SNAP** (select vertices, then the joint), **L>R**, **RESET**. **HIDE** removes helper-bone clutter.
4. **BIND** → weights onto the fitted skeleton (mesh never re-posed). After moving joints use **REB**.
   Paint and clean up with **PAINT**, **MIR**, **SMTH**, **PRUN**.
5. **ANIM** → play the hero's clips on your model to check deformation (game-accurate mode = what you'll see in game).
6. **VALID**, then **BUILD** → mod name, meshes to replace (weapons stay), *Install to Deadlock*. Launch Deadlock, pick the hero.

Tips
* Only move the joints of the fitted skeleton (`<hero>_fit`); never rename, delete or re-parent them (validation reports it).
* Max 4 influences per vertex (the wizard prunes and normalizes).
* Your model keeps its authored shape (only a uniform scale to hero proportions is applied). In game the joints follow the hero's
  animations, so scale roughly matches the hero. Check elbows and knees with a quick pose test of the fitted joints.
* Every Maya shader becomes one Deadlock material. Use a file texture on Color, optionally a bump2d/normal map.
  Alpha test is automatic when the colour texture really has transparency; override it per material in **Textures & UVs**.
* In game, bones land where the hero's animations put them (verified), so uniform-scaling your model to roughly the
  hero's size minimises stretching at joints. The animation browser's *game-accurate* mode shows exactly that.

## Worked example: Graves ← "Death Devil" (GMod model)
`examples/graves_deathdevil/` reproduces the reference mod headless:
```
mayapy examples/graves_deathdevil/step1_maya_swap.py     # import, fit, retarget, save .ma
mayapy examples/graves_deathdevil/step2_build_mod.py     # materials, vmdl, compile, VPK (add --install)
mayapy examples/graves_deathdevil/render_previews.py     # bind + stress-pose renders
```
Verified in game: the swapped model loads as Graves and animates with his animation graph, his weapon/hand
effects attach correctly, and the console log shows no new errors versus vanilla.

## Development
* Architecture & format notes: `docs/ARCHITECTURE.md`, research in `research/`.
* Tests: `python -m pytest tests -m "not slow"` (formats/pipeline), `mayapy tests/maya/run_tests.py` (Maya side),
  `python -m pytest tests -m slow` (real compiler). In-game harness: `python tools/ingame_test.py --vpk <pak> --label x`.
