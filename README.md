# Spy Hunter Studio

A modding tool for **Spy Hunter** (PlayStation 2, USA, SLUS-20056). Open your own copy of the game's ISO, edit levels, models, textures, sounds, text and game values, and build a modded ISO to play in PCSX2 or on hardware.

The Studio only reads your original ISO. Your edits are kept as separate modded files and written into a new ISO when you build.

## Download

Get `Spy-Hunter-Studio-1.0.0.zip` from [Releases](../../releases), unzip it anywhere and run `Spy Hunter Studio.exe` (Windows 10/11, 64-bit). On first start, point it at your Spy Hunter (USA) ISO in Build & Play. No game files are included.

## What it does

| Page | What you can edit |
|---|---|
| **Levels: Map** | Top-down map of every mission. Drag enemies, traffic, targets, weapons and mines, waypoint gates, effects and their trigger points; edit any field; add, duplicate and delete objects; multi-select (Ctrl/Shift). Story and 2-player versions, the random-traffic list and the effect budgets. Every vehicle type in the game can be used in every level: one a level doesn't ship is copied in when you save. |
| **Levels: 3D** | The real level with textures, sky, water, props and vehicle/target models. Click picks: Objects, Surfaces (move/rotate/scale/delete/duplicate/copy-paste geometry between levels, change texture and collision type), Props, Water (paint water cells), or All. Collision view, collision shapes, OBJ export/import for Blender. |
| **Resize level** | Make a whole level bigger or smaller (for example x2). Road, collision, water, props, every object (spawns, triggers, gates), the AI driving lines and the level-intro camera move together, so everything stays in its place. Sizes are measured against the original, and Revert level puts it back. |
| **Levels: Library** | Every model from every level. Place any of them as a prop or bake it into the scenery with collision; textures come along. |
| **Models & Animations** | Every model in a 3D viewer with textures and wheels, with the animations that drive it (spy car to boat/bike, guns, rockets, weapons-van ramp...). |
| **Textures** | Browse every texture, export PNG (one or all), replace from PNG (one or a folder). |
| **Audio** | All 359 sounds: music, voice and effects. Play, export WAV, replace from any WAV (converted to the sound's own format). |
| **Screens** | The 9 full-screen pictures (loading, title and legal screens): export PNG, replace from any picture. |
| **Mission Text** | Titles, briefings and objectives of the 14 missions in all 5 languages, plus a search of the other texts in the program. |
| **Hit Points** | Hit points of all 69 vehicle and character types, targets and planes. |
| **Weapon Damage** | The enemy-class x weapon damage table. |
| **Target Types** | Model, destructibility, explosion, animation and sound of every target. |
| **Build & Play** | Writes the modded ISO and starts it in PCSX2. |

## Running from source

Needs Python 3.14 on Windows.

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

## Format notes

- **Disc**: plain ISO9660. The game opens files by name, so a file that grows is moved to the end of the image and its directory record updated.
- **Levels**: one folder per mission: PG = Proving Grounds, GE = Germany, VE = Venice, KW = Key West, FR = France, PAN = Panama, EN2 = England, MID = Mideast.
- **OBJECTS.TXT**: blocks `Kind N { Key value ... }` (AI, Target, Weapon, Plane, Waypoint, SatCom, VanDrop, Pfx, Sound, Reverb, Voice, Splash, StartPos). `XYZ` = position, Z up; `HPR` in degrees.
- **.PCK / .VKI / .WTR**: Paradigm "vk" object streams. `XX.PCK`: world textures, vkTrack (geometry + collision), water copy, sky dome. `XXD.PCK`: models, animations, `*_ext` prop placements.
- **vkTrack** (`trackfile.py`): header, top kd-tree over groups, materials (first flag word = collision surface), groups of triangle-strip meshes, each with its own kd-tree (one leaf per triangle). Fully rewritable; the Studio rebuilds the trees after every edit.
- **.AI**: track graph. `lineSplineNode` = f32 length, u16 point count, 28-byte points (position, direction, distance to next), then road edges in centimetres. The same names also appear as references inside the track nodes. Some lines hold one point per unit of length. The file ends with the level-intro camera: two blocks of u16 count, two frame times, (seconds, distance along the following line) keys, then that line.
- **.WTR**: one vkWaterGeom per water body: width, height, colour, 4x4 matrix, a mask of 16-unit cells.
- **Prop placements**: an `*_ext.vk` model's root holds vkModelRef children (model name, flags, 4x4 matrix).
- **AUDIO.MPK**: `MPAK` archive of VAG sound effects and MC3-coded music and voice.
- **Program (SLUS_200.56)**: mission text in .rodata (compiled 12 times); the vehicle table (69 records, hit points at +0x2c); the Proving Grounds levels place their targets and barrels at positions in the code, which a resize scales too.
