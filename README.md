# Satcom

<img src="app/icon.png" width="96" align="right" alt="">

Formerly **Spy Hunter Studio** (renamed in 1.16).

A modding tool for **Spy Hunter** (PlayStation 2, USA, SLUS-20056). Open your own copy of the game's ISO, edit levels, models, textures, sounds, text and game values, and build a modded ISO to play in PCSX2 or on hardware.

Satcom only reads your original ISO. Your edits are kept as separate modded files and written into a new ISO when you build.

## Download

From [Releases](../../releases):

- **Windows**: `Satcom-<version>.zip`. Unzip it anywhere and run `Satcom.exe` (Windows 10/11, 64-bit).
- **Linux**: `Satcom-<version>-x86_64.AppImage`. Make it executable (`chmod +x Satcom-*.AppImage`, or tick *Allow executing* in its file properties) and run it; nothing else to install. Your mods are kept in `~/.local/share/Spy Hunter Studio/workspace`.
  If the window does not appear, start it from a terminal to see why; `SHS_SOFTWARE=1 ./Satcom-*.AppImage` draws without the GPU, for graphics drivers that will not load.
- macOS: run it from source (see below).

On first start, point it at your Spy Hunter (USA) ISO on the Home page. No game files are included.

## What it does

| Page | What you can edit |
|---|---|
| **Levels: Map** | Top-down map of every mission. Drag enemies, traffic, targets, weapons and mines, waypoint gates, effects and their trigger points; edit any field; add, duplicate and delete objects (including waypoint gates, reverb gates, voice gates that play a chosen speech line by name, and water splashes); multi-select (Ctrl/Shift). Story and 2-player versions, the traffic list and the effect budgets. Every vehicle type in the game can be used in every level, as traffic or as an enemy: when you save, a vehicle the level doesn't ship is copied in (with every model it needs) and added to the level's traffic list, which is what lets it spawn. The Proving Grounds, which ship without a traffic list, get one. (16 vehicle types in the program's table were cut before release and have no model on the disc, so they can't be used.) The IES choppers work in every level: the turbo chopper's gate gives full turbo with its whoosh sound and the gate chopper's gate comes out at its Waypoint (Add its gate trigger adds it); driving through a gate chopper's gate gives a stealth charge (the car fades out, enemies lose you, with a countdown; its time can be set per gate); neither is solid (a small program patch built into the disc). |
| **Unused models and textures** | Level tab: Find unused lists the models, animations and textures Satcom copied into a level (for enemies, targets and props from other levels) that nothing uses any more; Purge takes them out so the memory goes down again. The game's own files are never taken out. |
| **Levels: 3D** | The real level with textures, sky, water, props and vehicle/target models. Click picks: Objects, Surfaces (move/rotate/scale/delete/duplicate/copy-paste geometry between levels, change texture and collision type), Props, Water (paint water cells; painting just outside an area grows it; each area's height can be changed), or All. Collision view, collision shapes, OBJ export/import for Blender. **Collision mesh** export/import as OBJ (one material per surface type): edit it in Blender and bring it back; Satcom asks before overwriting the level's collision and only adds what changed. Look around (L) turns the camera on the spot; Turn the camera with Left drag / Right drag picks which button turns the camera (the other moves it, here and in Models & Animations). Shift+click adds to the selection, Shift+drag box-selects objects and props (moved and turned together), Ctrl+click copies the one selected object or prop to the cursor, Ctrl while rotating snaps to 22.5°; objects rotate on all three axes. **Prefabs**: select several things, Shift+P, name it, and stamp copies into any level from Click picks: Prefabs. Trigger points show which AI line they land on (the game moves each trigger onto the nearest AI line and fires it when you drive along that line past it), with a warning and Snap triggers to AI line when one is far off. Water areas can be deleted (Water panel, Delete). Scrolling textures (waterfalls, fountains) move as in the game. AI lines the game needs can be deleted from the Objects list: their name goes to the nearest line that stays. Models are lit by the level's sun; Light scenery by the sun bakes the sun into the scenery (the game draws scenery with baked light). **Pre-mission camera**: the flyover before the level as shots (time, camera start/end/points to pass and what it looks at, set from the 3D view), previewed in the 3D view. **Export to Unity** (URP or HDRP): a folder for a Unity project's Assets that builds the level as a Unity scene (surfaces with collision, props, objects with models, prefabs, AI lines as Splines, Waypoints/triggers as trigger boxes, Sounds and Voices as Audio Sources, Pfx as Particle Systems, StartPos tagged). |
| **New level from a model** | Replace a level's road and scenery with your own `.obj` model (with its `.mtl` and textures; images packed in the `.blend` are read straight from it, no Blender needed - keep the .blend beside the .obj; Y-up or Z-up, any scale). Optionally a second `.obj` as the collision mesh (the model is then only drawn), and **Keep everything where it is** for a model built around the level's layout. **Reimport** builds the level again from the same files after you change them in Blender, without moving the start, spawns, water or props. Auto collision makes every face solid and guesses the surface (road, grass, dirt, metal...) from the material names; materials named `nocol` are drive-through. Optional auto slopes turn steps and low cliffs up to a set height into drivable ramps. Optionally clears the level's props, water, enemies and targets; the start moves onto your model. Largest texture: 256 (default) or 512 (one level, no smaller copies: the game draws no bigger texture). The model is lit by the level's sun. |
| **Custom levels** | **New level…** on the Levels page adds your own missions to the game (its unused test-level slot): a 15th card in the mission menu after Middle East, and as many more as fit: on that card **L1 / R1** (or Left / Right) flips between them (16, 17, ...), each with its own title, briefing and level files (folders `TEST`, `T001`, `T002`... on the disc). Earlier / Later sets their order; Delete this level moves its files to `Deleted levels` in the workspace. They share one save record, the objectives, draw distance and player car. Each new level starts as a blank mission (a start, an objective gate and the end gate) on a copy of Key West 1; give it your own road with New level from a model. A gate (Waypoint) with Objective 0-9 completes that objective (0 = the primary one, needed to pass), -1 ends the mission; gates must reach from below the road surface. It uses Key West 1's music, sky and weapons. |
| **Objectives per level** | The Level tab lists every objective of the game with a tick box and a number (1 = the primary objective, needed to pass; up to 7). Objectives from other levels count this level's objects that carry their Objective value (Target, AI, SatCom, Waypoint), with an editable value and count, plus two of your own text (destroy targets, reach a checkpoint). Objectives that run on a level's own script (slalom, jumps, escorts, timers) work only in their level. Any objective, the level's own too, can be renamed (English). The list shows on the briefing card and pause/review screens. An old save shows its old ticks against a new list: test with a new profile. |
| **Resize level** | Make a whole level bigger or smaller (0.2 to 10 times, for example x2). Road, collision, water, props, every object (spawns, triggers, gates), the AI driving lines and the level-intro camera move together, so everything stays in its place. Sizes are measured against the original, and Revert level puts it back. |
| **AI driving lines** | In the 3D view, Click picks: AI lines. The road graph enemies and traffic drive along (and the game tracks your progress on): click a line, drag its few handles along the ground and the line is rebuilt smooth and dropped onto the road; Ctrl+click adds a handle, split, reverse, link segments, set road width, kind (road / water / traffic jam) and traffic density. **Draw a road** adds a segment by clicking along the ground (it links to nearby ends); **Replace all** throws a custom level's old lines away for one road you draw, keeping the segment names the game program needs. **Export / Import lines OBJ** edits them as curves in Blender next to the exported level. Shift+click carries the selected line on from its nearer end. Any segment can be deleted: for the few the game program looks up by name in that level (start positions, scripted enemies), you click the segment that takes over the name. The Objects list shows every AI line and prop too (multi-select, delete several at once, Filter to show or hide kinds). |
| **Level settings** | Per level, on the Level tab: the **music** (any of the game's 21 tracks), the **sky** (any level's sky dome, or none), the **sun light** (colour, strength, direction, and the shade colour; it lights cars, props and targets - the road and buildings have baked lighting) and the **weapons** the player has (gun calibre, missiles, EMP, rail gun, oil, smoke, flamethrower, tracker, scanner, and lower ammo). A weapon the level never had brings its effects and HUD icons along. **View**: draw distance 1x to 5x and a sky turn (0-359°, shown in the 3D view) per level. |
| **Player vehicle** | Per level, on the level toolbar: the spy car (game default, the original G-6155 or the type-2 car) and what you drive at three stages - the start, after the 1st weapons van, after the 2nd (and any later) van. Each stage is the spy car or any vehicle in the game (up to two different vehicles per level), for example start in a Trabant-style disguise, get the spy car at the first van and a buggy at the second. |
| **Levels: Library** | Every model from every level. Place any of them as a prop or bake it into the scenery with collision; textures come along. |
| **Models & Animations** | Every model in a 3D viewer with textures and wheels, with the animations that drive it (spy car to boat/bike, guns, rockets, weapons-van ramp...); one level or all levels at once, Up/Down to step through the animations. **Export** a model with its textures and one or all of its animations as `.glb` (opens in Blender), or every animated model of every level at once. |
| **Textures** | Browse the textures of one archive or of the whole game, export PNG (one or all), replace from PNG (one or a folder). |
| **Audio** | All 359 sounds: music, voice and effects. Play, export WAV, replace from any WAV (converted to the sound's own format). |
| **Movies** | Every cutscene on the disc (logos, intro, mission briefings, ending, credits, extras) and the looping menu background: watch, export as MP4, replace from any video file (fitted to the PS2's 640x480 with black bars, 30 fps, 48 kHz stereo; the menu background as Sony's IPU format), revert. ffmpeg comes with Satcom. |
| **Screens** | The 9 full-screen pictures (loading, title and legal screens): export PNG, replace from any picture. |
| **Mission Text** | Titles, briefings and objectives of the 14 missions in all 5 languages, plus a search of the other texts in the program. |
| **Hit Points** | Hit points of all 69 vehicle and character types, targets and planes. |
| **Weapon Damage** | The enemy-class x weapon damage table. |
| **Target Types** | Model, destructibility, explosion, animation and sound of every target. |
| **Mod files** | Save the whole mod (every modded file and its settings) as one `.satmod` file to keep, share or switch between mods; loading one first backs up the current mod (last 5 kept). |
| **HUD** | The HUD page shows the game screen with the game's own HUD pictures: drag the health, defensive ammo, mission time, turbo, weapon ammo and speed pieces, a whole pod (its frame, or Shift+drag), the message bar, WRONG WAY or the rear-view mirror; arrow keys nudge, exact offsets on the side. Pieces and whole pods can also be scaled and turned (mouse wheel / Shift+wheel, or the Selected piece panel); text stays upright and the mirror can only move. Patched into the game program when the disc is built (1-player HUD; the message bar and WRONG WAY also move in 2-player). On wide screens each piece keeps its distance to the left edge, the right edge or the centre (Auto: the nearest; or choose per piece). |
| **Time limit, starting weapons, upgrade screen** | Level tab: the mission's time limit (the mission card and load screen show it), the offensive and defensive weapon selected at the start, and the caption and picture of the upgrade shown when the mission is completed. |
| **Widescreen** | Build & Play: screen shape 16:9, 21:9 or 32:9 (PCSX2 Aspect Ratio on Stretch). The 3D view widens (nothing cut off); the driving HUD is drawn narrower so it keeps its shape, with its pods at the screen edges. Menus and movies stay stretched. |
| **Memory** | The 3D view shows an estimate of the game memory the level uses (green / tight / over). **128 MB RAM** on Build & Play lifts the limit from about 24 MB to about 120 MB; that disc needs PCSX2 with "Enable 128MB RAM (Dev Console)" on. |
| **Check for updates** | Home, top right: looks on GitHub for a newer Satcom; Yes downloads it (checked against its published checksum), closes Satcom, puts the new version in place and opens it again. Your mods and settings are kept. (Windows app; the AppImage opens the download page.) |
| **Theme** | Every colour of the app (text, panels, buttons, the map and viewers), a wide headings font like the game's menus, capitals, glow and grid; presets Classic, Spy Hunter and Satcom; save your own themes by name or as `.satheme` files. |
| **Build & Play** | Writes the modded ISO and starts it in PCSX2. Optional **debug mod** in the built disc, on the d-pad in game: Up no-clip, Down free camera, Left freeze time (the world and mission clock stop, your car and camera keep going), Right freeze camera, R3 uncapped framerate, hold R3 + d-pad Up double draw distance (with the sky dome doubled to match); each toggle shows an alert at the top right. The last 5 modded ISOs are kept in an "ISO backups" folder beside the output, with Restore buttons. |

## Running from source

Needs Python 3.14 (Windows, Linux or macOS).

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app\SpyHunter_Studio.py
```

Build the app (runs `app\tests.py` first, which needs the game ISO):

```
cd app
..\.venv\Scripts\python build_app.py
```

The audio decoder `app\native\shaudio.dll` is included; `app\native\build.bat` rebuilds it with the Visual Studio 2022 Build Tools. It uses tables from [vgmstream](https://github.com/vgmstream/vgmstream) (license in `app\native\VGMSTREAM-COPYING.txt`).

The wide headings font of the themes is [Michroma](https://github.com/googlefonts/Michroma-font) (SIL Open Font License 1.1, `app/web/fonts/OFL.txt`).

### Linux and macOS (from source)

The Linux AppImage needs none of this; it is built by `scripts/build_appimage.sh` (GitHub Actions runs it for every release).

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app/SpyHunter_Studio.py
```

- pywebview needs a GUI backend: GTK (on Debian/Ubuntu `sudo apt install python3-gi gir1.2-webkit2-4.1`, then create the venv with `--system-site-packages`) or Qt (`.venv/bin/pip install "pywebview[qt]"`).
- Music and voice need the audio codec built for your system. With a C compiler installed (e.g. `gcc`) Satcom builds it by itself the first time, into `~/.cache/spy-hunter-studio`, or run `app/native/build.sh`.
- File dialogs accept upper- and lower-case names and always offer *All files*, so a PCSX2 AppImage or `pcsx2-qt` binary can be picked; if no dialog can open, install `zenity` or `kdialog`, or type the paths into the boxes on Home.

## Format notes

- **Disc**: plain ISO9660. The game opens files by name, so a file that grows is moved to the end of the image and its directory record updated.
- **Levels**: one folder per mission: PG = Proving Grounds, GE = Germany, VE = Venice, KW = Key West, FR = France, PAN = Panama, EN2 = England, MID = Mideast.
- **OBJECTS.TXT**: blocks `Kind N { Key value ... }` (AI, Target, Weapon, Plane, Waypoint, SatCom, VanDrop, Pfx, Sound, Reverb, Voice, Splash, StartPos). `XYZ` = position, Z up; `HPR` in degrees.
- **.PCK / .VKI / .WTR**: Paradigm "vk" object streams. `XX.PCK`: world textures, vkTrack (geometry + collision), water copy, sky dome. `XXD.PCK`: models, animations, `*_ext` prop placements.
- **vkTrack** (`trackfile.py`): header, top kd-tree over groups, materials (first flag word = collision surface), groups of triangle-strip meshes, each with its own kd-tree (one leaf per triangle). Fully rewritable; Satcom rebuilds the trees after every edit.
- **.AI**: track graph. `lineSplineNode` = f32 length, u16 point count, 28-byte points (position, direction, distance to next), then road edges in centimetres. The same names also appear as references inside the track nodes. Some lines hold one point per unit of length. The file ends with the level-intro camera: two blocks of u16 count, two frame times, (seconds, distance along the following line) keys, then that line.
- **.WTR**: one vkWaterGeom per water body: width, height, colour, 4x4 matrix, a mask of 16-unit cells.
- **Prop placements**: an `*_ext.vk` model's root holds vkModelRef children (model name, flags, 4x4 matrix).
- **AUDIO.MPK**: `MPAK` archive of VAG sound effects and MC3-coded music and voice.
- **Program (SLUS_200.56)**: mission text in .rodata (compiled 12 times); the vehicle table (69 records, hit points at +0x2c); the Proving Grounds levels place their targets and barrels at positions in the code, which a resize scales too.
