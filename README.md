# Source2 Tools for Maya

Make Deadlock model swaps without leaving Maya.

Bring in a hero, drop your own model next to it, fit the skeleton, sort out the weights, watch it run through the
hero's real animations, then hit **Build**. The mod lands straight in your Deadlock folder, ready to play.

<p align="center"><img src="images/ingame_close.jpg" width="440"> <img src="images/ingame_back.jpg" width="440"></p>
<p align="center"><i>A low-poly fan model swapped onto Rem, made with this plugin, running in game with all of Rem's animations and props.</i></p>

---

## What you need

- **Maya 2023 or newer** (tested up to 2027)
- **Deadlock** from Steam
- **Counter-Strike 2 Workshop Tools**. They're free: in Steam go to *Library → Tools*, find *Counter-Strike 2 Workshop Tools* and install it.
  Deadlock doesn't come with the tool that turns your model into game files, so we borrow the one from CS2.

That's it. Everything else is included in the download.

## Installing

1. Unzip the download somewhere it can stay (not your Downloads folder, since Maya loads it from there every time).
2. Open Maya and drag **`source2_tools/install/drag_and_drop_install.mel`** onto the viewport.
3. Click **Install shelf** when it asks.

You'll get a new **Source2** shelf tab and a **Source2** menu at the top of Maya. It loads by itself from now on.

To remove it later: **Source2 menu → Uninstall Source2 Tools…**, then restart Maya.

### Updates

The plugin keeps itself up to date. Once a day, when Maya starts, it quietly checks for a new version. If there is
one, it asks: **Update now**, read what's new, skip that version, or later. After updating, restart Maya.
Your settings, scenes and mods aren't touched, and the previous version is kept next to it
(`source2_tools.previous`) just in case.

Want to check yourself? **Source2 menu → Check for updates…**. To turn the daily check off, untick
*Check for updates when Maya starts* in **SET**.

---

## The shelf

![The Source2 shelf](images/shelf.png)

Every button is in the order you'll use it, left to right. The colours group them:

| Colour | Buttons | What they're for |
|---|---|---|
| Grey | SET, HUB | Settings and the optional all-in-one panel |
| Blue | HERO, MODEL, TEX | Bringing things in |
| Orange | FIT, SNAP, L>R, R>L, RESET, XRAY, HIDE | Fitting the skeleton |
| Green | BIND, REB, PAINT, MIR, SMTH, PRUN, HAM, COPY, PASTE | Weights |
| Yellow | VALID, UV, TEX | Checking your work and textures |
| Purple | ANIM, POSE | Previewing animations |
| Red | BUILD, MODS | Making and managing your mod |

Buttons with a little triangle in the corner have extra options: **right-click** them.
Everything on the shelf is also in the **Source2** menu, with the same names.

---

## Tutorial: your first model swap

We'll swap a little low-poly character onto Rem, but it works the same for every hero.

### 1. First time only: check your settings (SET)

<img src="images/settings_window.png" width="460">

Click **SET**, then **Auto-detect**. It finds Deadlock and the CS2 tools on its own. If something stays empty,
click the **…** button and point it at the folder yourself. Hit **Save** and you never have to do this again.

### 2. Bring in the hero (HERO)

<table><tr>
<td><img src="images/hero_picker.png" width="300"></td>
<td><img src="images/hero_imported.png" width="300"></td>
</tr></table>

Click **HERO**, type a name, double-click the hero. The first time takes a minute while it pulls the hero out of the
game files. After that it's instant.

Want to see the hero with their real colours? Click the blue **TEX** button.

The hero is here as a reference: their size, their pose and their skeleton. You won't change the hero itself.

### 3. Bring in your model (MODEL)

![Your model next to the hero](images/model_next_to_hero.png)

Click **MODEL** and pick your model. It takes **`.fbx`**, **`.obj`**, Maya files (`.ma` / `.mb`), Garry's Mod / Source
models (`.mdl`, with their textures), `.smd` and `.dmx`.

It sorts out the annoying stuff for you:

- **Any rig works.** Blender (`upper_arm.L`), Mixamo (`LeftArm`), Source (`ValveBiped`) or short names like `armu.l`: it
  figures out which bone is the hip, spine, arms, legs, head, ears and tail.
- **Missing textures get found.** Downloaded FBX files often point at someone else's computer. It looks for the
  texture next to the model instead.
- **Props come along.** Loose pieces like a staff or a hat get attached to the nearest bone so they move with the model.
- **Any size, any direction.** A model that's huge, tiny, below the floor or facing backwards gets fixed automatically.
  Even rigs with left and right mixed up in the bone names get spotted (it checks which way the shoes point).

Already have the model open in Maya? Select it and use **Source2 menu → Advanced → Use selected meshes as custom
model**.

By default your model gets turned to face the same way as the hero and scaled to the hero's height. Its shape
isn't touched here, only its overall size. If you'd rather keep its exact size, right-click **MODEL** and choose
*import as authored*. With no hero in the scene, the model is always imported as authored.

> **Why match the size?** In game, the joints move to wherever the hero's animations put them. If your model is
> much bigger or smaller than the hero, it stretches at the joints. Same size = clean animations.

### 4. Fit the skeleton (FIT)

<table><tr>
<td><img src="images/skeleton_fitted.png" width="360"></td>
<td><img src="images/rig_window.png" width="300"></td>
</tr></table>

Click **FIT**. A copy of the hero's skeleton gets placed inside your model: hips in the hips, elbows in the elbows,
and so on. Your model stays exactly as it is. The skeleton is what moves to fit it.

Then check the joints and nudge any that are off:

- **SNAP**: select some vertices (say, around the elbow), then shift-select a joint and click SNAP. The joint jumps to the middle of those vertices.
- **L>R / R>L**: fixed one arm? Copy it to the other side.
- **RESET**: put a joint back where FIT placed it.
- **XRAY**: see the joints through the model.
- **HIDE**: hides the extra helper joints so you only see the main ones.

> Move joints, but don't rename, delete or re-parent them. The game needs every joint, with the same names.
> **VALID** warns you if something's off.

### 5. Weights (BIND and friends)

![Weights of the head](images/weights_heatmap.png)

*Above: how much the head joint moves each part of the model (red = fully, blue = not at all).*

Click **BIND** to attach your model to the fitted skeleton. Right-click it to choose how:

- **Use the model's own weights** (default): if your model came with a skeleton, its weights are carried over. Usually the best start.
- **Copy from the hero**: borrows the weights from the hero's body.
- **Maya auto-weights**: let Maya guess from scratch.

**BIND also gives your model the hero's limb lengths** (right-click to turn it off). In Deadlock every joint sits
where the hero's own animations put it, so if your model's arms are longer than the hero's, the forearm would end up
floating away from the upper arm. BIND stretches or shortens each part along its bone so everything stays joined
(you can see it in the ANIM pictures below).

Your model will end up with the hero's proportions (a lanky model on a short hero gets shorter legs, for example).
That's the price of using the hero's animations.

**Your own weapon.** Got a staff, sword or wand? Select it after BIND, right-click **BIND** and pick
*Use selected meshes as the hero's weapon*. It goes where the hero's weapon goes (in their hand, with their weapon
effects), and Build replaces the hero's weapon with it. In the bind pose it sits at the hero's feet, that's normal:
the animations put it in the hand.

Then clean up:

| Button | Does |
|---|---|
| **REB** | Moved joints after binding? Rebind without losing your weights. |
| **PAINT** | Opens Maya's Paint Skin Weights tool. |
| **MIR** | Mirror weights from one side to the other. |
| **SMTH** | Smooth the weights on the selected vertices. |
| **PRUN** | Remove tiny leftover weights. The game allows max 4 joints per vertex, and this keeps you under that. |
| **HAM** | Fix weird vertices using their neighbours. |
| **COPY / PASTE** | Copy weights from one vertex and paste them onto others. |

### 6. Watch it move (ANIM)

<table><tr>
<td><img src="images/anim_window.png" width="300"></td>
<td><img src="images/anim_run.png" width="250"></td>
<td><img src="images/anim_ability.png" width="250"></td>
</tr></table>

This is the fun part. Click **ANIM**, search for a clip (`run`, `idle`, `melee`, `ability`…), click **Load selected
clip**, then **Play**. Every animation the hero has in the game is there, often 300 or more per hero.

- **Game-accurate** shows exactly what you'll see in Deadlock. Use this one to check your weights.
- **Rotation only** keeps your model's own proportions, which is handy for spotting weight problems in isolation.
- **Playblast preview** records a quick video you can share.

When you're done, click **POSE** to snap back to the starting pose.

### 7. Textures and UVs (yellow TEX)

<table><tr>
<td><img src="images/textures_window.png" width="420"></td>
<td><img src="images/model_textured.png" width="230"></td>
</tr></table>

Every material on your model gets listed with its textures. Each Maya material becomes one in-game material,
using the texture plugged into its **Color** (and a normal map if you have one).

For each material you can tweak how it looks in Deadlock: **transparency** (cut-outs for hair, lace, etc.),
**double-sided**, **shine**, **metal**, **outline colour**, **rim light** and **glow**. Transparency is switched on
automatically when a texture actually has see-through parts.

**UV tools** tab:

<img src="images/textures_uv_page.png" width="420">

- **Open UV Editor** on whatever you've selected.
- **Export UV snapshot**: saves the UV layout as a PNG to paint over in Photoshop or similar.
- **Checker preview**: puts a checker pattern on the model so stretched or squished UVs jump out. Click again to turn it off.

**Checks** tab:

<img src="images/textures_checks_page.png" width="420">

Click **Check all** for a list of UV and texture problems: faces with no UVs, squashed UVs, overlaps, missing
textures and so on. Pick a problem and click **Select flagged faces** to see exactly where it is.

> In the picture it flags "zero-area UV faces". That's on purpose for this model: it's coloured with a tiny palette
> texture, so every face points at a single colour. Warnings are things to look at, not always things to fix.

### 8. Check everything (VALID)

<img src="images/validate_window.png" width="420">

Click **VALID** before you build. It catches the stuff that would break the mod: missing or renamed joints,
too many joints on a vertex, missing UVs or materials, and so on. Click any line to select the problem
area in the scene. Red means fix it; info lines are just good to know.

### 9. Build and play (BUILD)

<img src="images/build_window.png" width="360">

Click **BUILD**:

1. Give your mod a name.
2. Tick which hero parts to replace: usually the body, clothes and heads. Leave ability props unticked
   (Rem's pillow and balloon, for example) so the hero keeps them. The weapon is ticked for you when you gave
   the model its own weapon, otherwise the hero keeps theirs.
3. Leave **Install into Deadlock** ticked.
4. Click **Build**.

It handles all the boring stuff: textures, materials, the model, and packing it into a mod file in your Deadlock
addons folder. The hero keeps all their animations, abilities, hitboxes and effects.

Start Deadlock, pick the hero, and there's your model.

**MODS** shows the mods installed in your Deadlock folder, and lets you remove the ones you made with this plugin.
It never touches or overwrites anyone else's mods.

> **First build, heads-up:** Deadlock needs a small setting to load mods. If you already use a mod manager it's
> done already. If not, the plugin offers to set it up for you (and keeps a backup).

---

## The Hub (optional)

Prefer one panel over a shelf? Click **HUB** to get every tool in a single dockable panel with tabs.
Same tools, different layout. Use whichever you like.

## Tips

- **Size matters.** Keep your model close to the hero's height (the default import does this for you).
- **Check elbows and knees first.** Most problems show up there. Play a run and a melee clip in **ANIM**.
- **Max 4 joints per vertex.** **PRUN** sorts it out, and **BIND** already does it for you.
- **Something went wrong?** Read the message that pops up. The full details are in Maya's Script Editor, so copy that when asking for help.

## Known limitations

- Some animations are "layers" that sit on top of others in game. In the preview they play on their own, so they can look a bit odd.
- Maya's auto-weights are only a starting point. Expect to paint a bit.
- Your model takes on the hero's limb lengths (see BIND). Pick a hero whose build is close to your model's for the
  best look.
- Tested on Windows.
