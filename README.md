# Source2 Tools for Maya

Deadlock (Source 2) modding from Maya 2023 – 2027, made for artists coming from the League of Legends
Maya plugins (lol_maya / RitoShark-Maya). Import a hero, swap in your own model, re-weight it to the
hero skeleton, then build and install the mod, all inside Maya.

| Maya | Python | Qt | Status |
|------|--------|----|--------|
| 2023 / 2024 | 3.9 / 3.10 | PySide2 | supported (code + tests verified on Python 3.9) |
| 2025 / 2026 / 2027 | 3.11 / 3.13 | PySide6 | supported (tested on 2027) |

## What it does
* **Import**: Deadlock heroes (decompiled automatically with Source2Viewer), `.dmx` (Source 2 / Source 1),
  `.smd`, and compiled Source 1 / Garry's Mod `.mdl` models with their `.vtf` textures.
* **Model swap wizard**: auto-fit (facing, uniform scale, position, with no reshaping), match T-pose → hero A-pose,
  and retarget the artist's skin weights onto the hero skeleton through a bone map (ValveBiped → Deadlock preset included).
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

## Install (LoL-style drag & drop)
1. Copy the `source2_tools` folder somewhere permanent.
2. Drag `source2_tools/install/drag_and_drop_install.mel` into the Maya viewport.
3. A **Source2** menu appears (the plugin auto-loads on the next start).

## Model swap in 5 steps (Source2 → Model Swap panel)
1. **Pick a hero** (e.g. *Graves (necro)*) → **Import hero**. This decompiles once and caches.
2. **Import file (.mdl / .smd / .dmx)…** with *Auto-fit to hero* on, or select your own skinned meshes →
   **Use selected meshes**. (Unskinned meshes get weights copied from the hero body.)
3. Choose a **Bone map** → **Match pose & retarget weights**.
4. **Validate** and fix anything red.
5. Enter a **Mod name**, tick the hero meshes to replace (weapons stay unchecked), tick *Install to Deadlock*,
   then **Build mod**. Launch Deadlock and pick the hero.

Tips
* The swap keeps the hero skeleton unchanged. Never move or rename hero bones.
* Max 4 influences per vertex (the wizard prunes and normalizes).
* Your model is fitted rigidly: proportions are never changed, so joints sit where the hero's are. Check elbows
  and knees with a quick pose test before building.
* Every Maya shader becomes one Deadlock material. Use a file texture on Color, optionally a bump2d/normal map.
  Alpha test is set automatically when transparency is connected (or force it with the `s2_alpha_test` attribute on the shader).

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
