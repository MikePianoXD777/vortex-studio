# Changelog

[Español](CHANGELOG.md) · **English**

Everything that changes in Vortex Studio, newest first.

Versions follow [semantic versioning](https://semver.org/): `MAJOR.MINOR.PATCH`.
Since `1.0`, only a major version may break compatibility: whatever you save
in a `.vortex` file opens in every `1.x`.

## [Unreleased]

Nothing yet.

## [2.1.1] — 2026-11-27

Same as 2.1.0, now with its downloads. 2.1.0 was published without
executables: a performance test failed on GitHub's servers (35 ms against a
30 ms limit) and stopped the build. That test now has headroom there. If
you're downloading, use this one.

## [2.1.0] — 2026-11-27

**Made Premiere Pro.** If you come from Premiere, open Vortex Studio and edit
by muscle memory: the same keys, the same tools and the same panels. Your
`.vortex` projects open the same and the old shortcuts are one click away.

### Editing

- **Premiere's tools:** ripple (`B`), rolling (`N`), rate stretch (`R`),
  slide (`U`), track select forward (`A`), hand (`H`) and zoom (`Z`), plus
  selection, razor and slip.
- **Premiere trims:** `Q` and `W` ripple trim to the playhead, `E` extends the
  edit, lift (`;`) and extract (`'`) remove what's between the marks, with or
  without a gap. Track targets and sync lock are respected, and linked clips
  are edited together.
- **Source monitor:** double-click a media item to open it with its own marks;
  `,` inserts and `.` overwrites into the sequence. `F` finds the matching
  frame and `Shift+R` does the reverse.
- **J/K/L with sound:** each `J` or `L` goes faster (1×, 2×, 4×), `Shift`
  makes it slow motion, and the audio plays at that speed, backwards too.
- **Tracks like Premiere's:** add, delete and rename tracks, change their
  height (`Ctrl+=`/`Ctrl+-` for video, `Alt++`/`Alt+-` for audio), minimize
  or expand them all, and see thumbnails on clips. Right-click a gap →
  Ripple delete closes it.
- **Playback resolution** for the monitor (Full, 1/2, 1/4, 1/8): it renders
  smaller while playing so it stays smooth, and shows the full frame when
  paused. Export is always at full resolution.
- **Paste insert** (`Ctrl+Shift+V`) makes room instead of overwriting.
- **Premiere's shortcuts by default.** Where Premiere uses `Ctrl+Alt` or
  `Alt+Shift`, which many keyboards never deliver, the closest key is used.
  The shortcuts dialog has
  **Layout → Vortex classic** to go back to the old ones.

### Design: motion graphics like After Effects

- **Design mode** (Design menu → Open Design): compositions made of Vortex
  Photo layers —text, shapes, photos— animated on a layer timeline with
  stopwatch, keyframes and a curve editor. Layer parenting, anchor point and
  subpixel motion.
- **One-click animations** for in and out, staggered by letter, word or line,
  a number counter and a text animator. "Convert to keyframes" makes them
  editable by hand.
- **15 built-in templates** (titles, lower thirds, captions…) and "My
  templates" to save your own.
- **Essential Graphics** in the video editor: the composition is a timeline
  clip, its text, colors, font and size are edited from the panel without leaving the
  edit, and double-click opens it in Design. Changes show up in the
  sequence right away.
- Large photos are stored downscaled inside the project: a `.vortex` with a
  3000×2000 photo went from 33 MB to 2 MB.

### Workspaces and project

- **Workspaces like Premiere's:** Editing, Color, Audio, Effects, Graphics
  and Assembly, with `Alt+1` to `6` or from the top bar. Arrange the
  panels your way and save them to the workspace, or as a new one; "Restore
  the defaults" brings them back as they came.
- **Folders in the Project panel** (`Ctrl+B`), with instant search and
  "Move to". Smooth even with hundreds of media, and undo goes one step at a
  time.

### Effects and color

- **Effect Controls** like Premiere's: every property with its stopwatch and
  a mini keyframe timeline next to it.
- **Volume and opacity bands** on timeline clips: drag them to change the
  level, and `Ctrl`+click adds or removes a keyframe.
- **Freeform masks with the pen** (`P`): bezier paths on the monitor, with
  feather, expansion, invert, several masks with a mode, and animated paths.
- **Lumetri Color:** basic correction, creative, point curves, color wheels,
  secondary HSL, eyedropper and Auto.
- **Transition library:** push, slide, wipe, iris, zoom, blur, spin, clock,
  film and flash, in the Effects panel. There's a default transition for
  video and one for audio (`Ctrl+D`, `Ctrl+Shift+D`, `Shift+D`).

### Audio

- **Track mixer** with pan, level and Master.
- **Audio gain** (`G`) and **Essential Sound**: dialogue, music, effects and
  ambience with ready-made settings.

### Text

- **Local speech to text** (no internet): the Text panel transcribes, lets you
  edit the video by deleting words, and creates subtitles.

### Export

- **Export like Media Encoder** (`Ctrl+M`): Premiere's presets, NVIDIA
  hardware encoding (NVENC) with a software fallback, and two-pass GIF with
  better color.

### Fixes

- Cross dissolves no longer dim halfway through.
- Transitions use the file's extra footage in the overlap and have a
  minimum and maximum duration.
- The audio meter follows playback at any speed.
- **The window fits a 1920 screen** in every workspace: the inspector no
  longer spills over and the Export button no longer disappears. With little
  room, the timeline and playback bars become compact.
- The status bar says which tool is active.
- "Import a video to start" only shows on an empty project; a gap in the
  sequence shows black.
- Undoing Lift or Extract brings back the in and out marks.
- Design's "Add to sequence" no longer overwrites the previous graphic: it
  uses a free track or creates one.
- The Design window closes with `Esc` or `Ctrl+W`.
- Import (`Ctrl+I`) lets you pick several files, and Qt's dialogs are in
  Spanish when the system is.

## [2.0.0] — 2026-11-08

**Vortex Photo: you can now edit photos too.** The **Photos** card on the start
screen now works. A layered canvas, as easy as a design tool, with the tools of
a professional one within reach. The video editor doesn't change and your
`.vortex` projects open as before.

### Added

- **Design on a canvas:** ready-made sizes for social media, video and print,
  or your own. Add photos (also by dragging or with Ctrl+V), text and shapes.
- **Move, scale and rotate** with handles and guides that snap on their own.
  Corners scale a photo and sides crop it. Text is edited right on the canvas.
- **Edit photo:** 22 filters previewed on your own photo, one-click enhance and
  light, color, detail and effect adjustments.
- **Layer effects:** shadow, outline and glow.
- **Layers:** opacity, 16 blend modes, locking and ordering.
- **Under "More options":** curve, per-color HSL, masks, magic wand, background
  removal, clone stamp and adjustment layers.
- **Brush and eraser**, and **before and after** with the `\` key.
- **Save** your design as `.vphoto` and **export** to PNG, JPG or WEBP. Many
  photos can also be edited in a batch.

- **Claude edits with you in the video editor.** An MCP server
  (`vortex-studio --mcp`) lets Claude cut, move, trim, remove silences, add
  titles and subtitles, color, volume and transitions, look at the frame and
  export, in the open editor and live. Everything undoes with Ctrl+Z, and the
  status bar says "Claude está editando" while it's connected.
  `vortex-studio --video` opens the video editor directly.

### Changed

- Vortex Studio is now video and photos, in the same download.

### Fixed

- **Long text no longer runs off the frame.** If it doesn't fit across, it
  wraps onto more lines; if a single word doesn't fit either, the letters get
  smaller. It always keeps a 5 % safe margin on each side, and looks the same
  in the preview and in the exported video. Also, placing text on an edge
  ("Abajo izquierda", "Arriba derecha"…) from Claude now aligns it toward that
  edge, as the text panel already did.

## [1.0.1] — 2026-10-21

**Fixes fonts in the Linux package on recent distros.** The editor itself
doesn't change; only what ships in the `.tar.gz`.

### Fixed

- **The Linux package shipped its own `fontconfig`**, version 2.13 from
  Ubuntu 22.04, which doesn't understand the font configuration of newer
  distros. On CachyOS, with 2.18, the editor started with about 45
  "Fontconfig error" warnings and skipped the generic family rules
  (sans-serif, monospace, emoji), so some fonts could resolve wrong. Now
  `libfontconfig`, `libfreetype` and `libexpat` no longer ship in the
  package: the system's own are used, and every desktop has them. The
  automated build fails if any of them sneaks back in.

## [1.0.0] — 2026-10-19

**1.0.** Everything that felt broken on the to-do list is closed, the
interface gets a polish, and three bugs that only showed up with the newest
library versions are fixed. The `.vortex` format doesn't change: `0.1`
projects open as before.

### New

- **Audio follows transitions.** A video transition no longer leaves the
  sound cutting hard: in a cross dissolve both clips' audio overlap with
  constant-power curves, and a dip to black or white dips the sound too.
- **Limiter on the mix.** Summing tracks no longer clips: the output goes
  through a −0.3 dBFS peak limiter that adds no delay. Below the ceiling it
  doesn't touch anything.
- **Audio meter** to the right of the timeline, in dB, with peak hold and a
  **LIM** light that tells you when the limiter had to step in.
- **The timeline scrolls sideways**: scroll bar, mouse wheel, Ctrl + wheel
  zoom that keeps what's under the cursor in place, − / + / fit buttons, and
  `=` and `-` shortcuts. During playback the view pages along by itself.
- **Marquee selection**: dragging on an empty part of the timeline selects
  everything it touches; with Ctrl, it adds to the selection.
- **Quit when done**: closing the editor while exports are running no longer
  forces you to cancel them; you can let them finish and the editor closes
  by itself.

### Improved

- The audio waveform is drawn in decibels and below the clip name: a normal
  voice no longer looks like a dotted line.
- The equalizer, compressor and ducking show real units ("+3.5 dB", "4.0:1",
  "10 ms") instead of numbers multiplied by ten.
- An empty timeline tells you what to do.
- The timeline ruler no longer leaves labels cut off at the edge.

### Fixed

- **Undoing "Nest"** (or a multicam) left the new sequence in the project,
  orphaned, and it got saved with it. Now it goes away with the edit and
  comes back on redo, with whatever was edited inside.
- **MP4 audio was off by up to 23 ms** when a clip started mid-file: AAC
  starts with padding and the seek landed after the requested point. It
  showed when crossfading two pieces of the same file, which cancelled out.
- In files whose timestamps don't start at zero, the audio didn't count from
  the same point as the picture.
- **With PyAV 19, vertical phone video showed sideways again**: the library
  changed how it hands over the rotation tag.
- **With Qt 6.12, slider values showed as "⋮"**: the number field was one
  pixel wide.
- A silence of exactly half a second wasn't cut by "Remove silences".
- In files whose audio starts after the picture, the waveform, "Remove
  silences" and multicam sync counted from a different point than what you
  hear.
- "Fit" (`Shift+Z`) fits hours-long sequences again.
- The test suite opened real windows on Wayland desktops.

## [0.1.1] — 2026-09-18

**Fixes the `0.1.0` build**, which ended up with no executables. The editor
itself doesn't change: both fixes are in the test suite as it runs on the
build machine.

### Fixed

- The rotated test footage was generated with an ffmpeg option that only
  exists from version 6 on; the build machine ships 4.4. It now tries the
  older form too, and skips those tests if neither works instead of failing.
- A masked-preview test measured pixels without waiting for the frame: on a
  slow machine it read the empty viewer.

## [0.1.0] — 2026-09-15

**Out of beta.** Before calling it stable, the whole editor was reviewed
—model, media, window, panels and packaging— and the test suite got
real-world footage, the kind that doesn't behave: vertical phone video,
29.97 fps with keyframes seconds apart, HEVC, 44.1 kHz, variable frame rate,
odd resolutions and files whose timeline doesn't start at zero. Everything
below came out of that. It passes 1305 automated tests, and the full suite
ran three times in a row before publishing.

### No more lost work

- **Cancelling an export deleted the file already at the destination.**
  Exporting over yesterday's delivery and changing your mind took the old one
  with it. It now writes alongside and moves at the end.
- **Exporting over the project's own footage** destroyed the original and
  produced a damaged export. It now warns and refuses.
- **Restoring a saved version, or merging with another copy**, replaced the
  project without asking and without undo. It asks now, like Open does.
- **Duplicate (Ctrl+D)** ate the next clip. It now ripples.
- **Freeze frame** ate the rest of the clip; it keeps it now.
- **File › Import** dropped the video's audio on top of whatever was on the
  first track; it now finds a free one or adds another.
- **Dropping footage on a locked track** put it on a different track and split
  what was there. It now warns and touches nothing.
- **A failed "Save as"** left the project pointing at the impossible path.
- **A name with dots** ("Interview v1.2") was saved to a different file, and
  two different names could end up in the same one.
- **Declining recovery** deleted the autosave for good; it now stays until you
  save.
- **The track lock** didn't protect against the panels on the right or the
  delete-text button.

### It looks and sounds right

- **Vertical phone video** showed up sideways. The file's rotation flag is now
  read —in proxies too— and the frame comes out upright.
- **Phone photos** came in sideways; their orientation is applied now.
- **Files whose timeline doesn't start at zero** (camera footage, `.ts`,
  capture cards) showed frozen on their first frame.
- **In slow motion the audio ran ahead of the picture** by up to 101 ms; it's
  now within 7 ms.
- **Exporting at 29.97** was already fixed in 0.1.0b3; now the render cache is
  too — it drifted a frame every 33 seconds.
- **Trimming a linked clip** left its audio overlapping the next clip and out
  of sync.
- **Snapping** stuck to the clip's own linked audio, making trims ratchet.
- **A nested sequence's audio** ignored the nested clip's speed.

### Controls that do what they say

- **Typing the speed or the transition length** in its box did nothing: only
  dragging the handle worked.
- **The keyframe editor** ran away while dragging a point: the scale
  recalculated itself and the value escaped the cursor.
- **The Look combo** kept the previous clip's look, and picking that same look
  again did nothing.
- **The media panel's Add button** was enabled with nothing selected.
- **Deleting the selection** left the panels editing a clip that no longer
  existed.
- **In and out marks** survived switching sequences or projects, and exporting
  produced black.
- **Each sequence keeps its own undo**: switching used to wipe it.
- **Removing a keyframe** took its neighbours with it at 60 fps.
- **Paste attributes › Speed** on a time-remapped clip shortened it without
  changing its speed.
- **Removing time remapping, freezing and changing speed** no longer leave
  zero-length clips.
- **Stretching a clip's head** past the first frame of its footage shifted all
  of its content.
- **The EDL timecode** didn't match the editor's at 29.97.
- **Normalize, multicam and proxies** now behave as advertised (from 0.1.0b3).

### Startup, install and build

- **If something breaks before the window shows**, it's written to
  `~/.cache/vortex-studio/error.log` and a notice appears. On Windows it used
  to be a double click and nothing.
- **The Windows installer** now removes the previous install before copying:
  mixing libraries from two versions kept the editor from opening.
- **The Linux installer** no longer deletes itself when run from the
  destination folder, and the menu entry survives a `%` in the path.
- **The automated build** publishes nothing until the tag matches the version
  in the code and the full suite passes.
- **The packaged editor's thorough check** now fails if the build came out
  without OCIO or AAF, instead of reporting all clear.
- A hand-edited project with impossible data is rejected with a clear notice
  instead of a raw error.


## [0.1.0b3] — 2026-09-13

**The hands-on QA patch.** `0.1.0b2` was tested on Linux against a
359-row sheet, one row per editor feature: the first areas by hand, and the
rest automatically against the same code. It turned up 23 failures, and the
ones that got in the way of editing are fixed here. It passes 1225
automated tests, and the full suite ran three times in a row before
publishing.

### Fixed

- **Playback stuttered**, especially with phone footage or clips from sites
  like Pexels, which have keyframes several seconds apart. Three things
  added up: the decoder went back to the keyframe on almost every clock
  tick, at 29.97 fps it repeated some frames and skipped others, and the
  clock checked at the same rate as the frames. With a vertical 1080p clip
  at 29.97 it went from 82 seeks in 6 seconds to none, and frames now arrive
  evenly.
- **Between two frames, the next one was shown.** In slow motion with
  "Nearest frame" the picture ran one frame ahead; frame blending and
  optical flow blended the wrong neighbours, in the rendered zone too; and
  in the viewer, stabilization corrected one frame late.
- **Exporting at 29.97** wrote the video at 30 fps, so the picture drifted
  ahead of the audio by 67 ms per minute. It now comes out at 30000/1001, and
  the same goes for 23.976 and 59.94.
- **Markers** added with `M` or `Alt+Shift+M` were saved with the name
  `False`, and their dialog crashed when editing or double-clicking them.
  Projects that already have them open fine.
- **Save version…** always crashed, before asking for the name.
- **Freeze frame** ate the rest of the clip and left its audio playing with
  no picture. It now inserts 2 frozen seconds and ripples what follows, audio
  included.
- **Remove time remapping** left the clip at the curve's average speed —say
  1.67×— instead of putting it back to 1×.
- **Keep pitch and Mute**, in the Clip tab, didn't reach the linked audio
  when the video was selected.
- **A nested sequence could be pasted inside itself** with copy and paste.
- **Match first clip** took the size but not the frame rate.
- **Fit timeline** left the end of the sequence out of view.
- **Volume** started at 100% even though the slider said 80.
- **Text at the edges**: the left and right positions cut the text off. It
  now aligns toward its edge.
- **Fill the frame** with a landscape image in a vertical sequence covered a
  third of it. It now covers it completely.
- **Proxies**: a video imported with proxies on didn't use its own until
  proxies were turned off and on again.
- **Multicam** clips were drawn on the timeline like regular video; they now
  get the nested-sequence colour.
- **Normalize** said it had reached the target loudness even when the
  material was too quiet to get there.

### Added

- **Drop files from your file manager** —Dolphin, Nautilus, Windows
  Explorer— straight onto the timeline.
- **Missing files**: opening a project whose media was moved shows a notice
  with the list and an option to look for it by name in another folder. Its
  clips are striped red on the timeline and labelled "Falta" (missing).
- **Broken custom effects** are reported in the Effects tab instead of
  vanishing without explanation.
- **Incomplete files**: a video whose download was cut short says it looks
  incomplete, instead of "moov atom not found".

## [0.1.0b2] — 2026-09-13

**An executables patch.** The `0.1.0b1` binaries were tested for bugs as
packaged builds, and one turned up that kept the editor from opening on Linux
under X11. It passes 1152 automated tests, and the full suite ran three
times in a row before publishing.

### Fixed

- **Linux: the editor didn't open in X11 sessions** —Ubuntu 22.04 with an
  NVIDIA card, Linux Mint, XFCE or any desktop without Wayland— when the
  system lacked `libxcb-cursor0` and other X11 libraries Qt 6 needs. It
  crashed with "could not load the Qt platform plugin xcb" before showing
  anything. Those libraries now ship inside the package. Wayland wasn't
  affected.

### Added

- **`vortex-studio --self-check`**, a thorough check of the packaged editor.
  It makes its own footage and uses it the way a person would: imports, plays
  back, finds scenes and silences, adds subtitles, exports, renders in
  parallel, writes EDL, XML and AAF, converts HDR and OCIO, stabilizes, saves
  and reopens. It reports how each step went. Everything it writes goes to a
  temporary folder.
- Every release build runs that check on Windows and Linux before
  publishing. On Linux it also removes the X11 libraries from the system and
  opens the editor on a virtual X server, to prove they really ship in the
  package.
- The binaries can be test-built on GitHub Actions without touching any
  release.

## [0.1.0b1] — 2026-09-13

**The beta: a new design and executables.** Vortex Studio leaves pre-alpha.
The window was redesigned from top to bottom so it looks like an editor
instead of a player, and for the first time there's a ready-made download:
an installer for Windows and a Linux package that adds itself to the
applications menu. It passes 1121 automated tests, and the full suite
ran three times in a row before publishing.

### Numbering starts over

The beta restarts the count at `0.1`. The pre-alphas went from `0.1.0a1` to
`0.6.0a1`; this `0.1.0b1` carries everything from them. If you installed
from source with `pip install .` (without `-e`), pip thinks `0.6.0a1` is
newer: reinstall with `pip install --force-reinstall .`.

The `.vortex` file format is still version 6: every pre-alpha project opens
the same.

### New design

- **Near-black background with every area in its own rounded card**: media,
  monitor, timeline and properties. The accent is white; red is left for the
  playhead only.
- **Top bar** with the menus, the project name, size and frame rate, and
  **Export** in plain sight.
- **Minimal transport** under the monitor: timecode, start, play, end, frame
  by frame, loop, speed and volume on a single line. The monitor frame has
  rounded corners.
- **Tools above the timeline**: Selection, Cut, Split and Slip, plus
  **Snap** and **Link**, which can now be turned off. Next to them, how many
  items the sequence has.
- **Timeline** with a `00:04` ruler, minimal track headers, clips colored by
  type —amber text, blue video, green audio— and the waveform as bars.
- **Media** with Media, Audio and Text tabs, cards showing the duration and
  an import card. The Text tab adds a text at the bottom, center or top, or
  imports subtitles.
- **Properties** with all eight tabs as pills. Values read as what they are
  (`1.2` seconds, `1.50×`) and can be typed. "Keep pitch" and "Mute audio"
  are switches.
- **Detachable panels** with a thin bar to drag, detach or close them.
- **Drawn icons**, identical on Windows and Linux, instead of characters that
  depended on the system fonts.
- The start screen and the splash, in the same colors.
- **An application icon** for the window, the taskbar and the menu.

### Executables

- **Windows**: an installer (`…-windows-x64-instalador.exe`) that adds Vortex
  Studio to the Start menu without asking for admin rights, or a portable
  `.zip`.
- **Linux**: `…-linux-x86_64.tar.gz` with `instalar.sh`, which puts it in your
  home folder, adds it to the applications menu and leaves a `vortex-studio`
  command. `desinstalar.sh` removes it without touching your projects. It
  needs a distribution with glibc 2.35 or newer (Ubuntu 22.04 onward).
- The executables **are not signed**. Windows may warn through SmartScreen:
  "More info → Run anyway".
- They're built automatically on GitHub Actions for every release. Before
  uploading, each one is opened with `--smoke-test`, which builds the whole
  editor without a screen; an executable missing a library doesn't get
  published.

## [0.6.0a1] — 2026-09-13

**Level 4 of the roadmap: the professional editor features.** Time
remapping, in-between frames with optical flow, 3D perspective and corner
pin, motion tracking, silence removal and scene cuts, multicam, effects as
plugins, versions with three-way merge, parallel rendering, HDR and OCIO
footage, and export to EDL, XML and AAF. Before all that, edge cases were
hunted on purpose and real bugs turned up; those are fixed too. Still
pre-alpha: it passes 1000 automated tests — 258 more than
0.5.0a1 —, every feature with at least three tests of its own, and the full
suite ran three times in a row before release.

The level-4 items that need artificial intelligence — transcription,
text-based editing and speech subtitles — wait until an LLM is integrated.

**The file format moved to version 6.** Projects from 0.1 through 0.5 open
fine. Not the other way around.

**Still no executables.** Binaries come when pre-alpha ends.

### Edge cases fixed

- A project with an extra field, a zero or null fps, malformed keyframes or
  impossible numbers now opens: what isn't understood is ignored or
  corrected, and anything that isn't a project at all is rejected with a
  message saying what's wrong (and on which line the JSON breaks).
- **Saving is atomic**: it writes to a temporary file and swaps it in one go.
  A full disk mid-write used to leave the project truncated. A read-only
  project is no longer overwritten.
- A broken LUT or a mistyped key color no longer turns the clip black.
- A clip longer than its file holds the last frame instead of going black,
  and short files no longer crash with end-of-file when read forward.
- Windows-1252 SRT files keep their accents.
- Inserting video, audio, images or text, and the fade, transition, freeze
  and keyframe menus, **respect locked tracks**.
- Opening a project reports which files are missing.
- Trimming a clip's head **shifts its keyframes**: the animation stays glued
  to the picture, as in Premiere.

### Time

- **Time remapping** (Clip → Time remapping): from the playhead on, the clip
  runs at 0.25×, 0.5×, normal, 2× or 4×, in reverse or frozen. They're time
  keyframes, so they show up and can be tweaked in the keyframe editor.
  Linked audio goes silent while remapped.
- **In-between frames in slow motion**: repeat the frame, blend the two
  neighbours, or **optical flow** with `minterpolate`, which invents the
  middle one by following the motion. Optical flow takes over a second per
  720p frame, so its zone is flagged red for rendering.

### Picture

- **3D perspective**: tilt the layer back or sideways, animatable.
- **Corner pin**: move each corner on its own to stick a video onto a screen.
  Both live in Transform → 3D and corners.
- **Motion tracking** (Clip → Detect and track): put a mask over the object
  and the mask, or a title, follows it. The result is keyframes: the frame
  where it lost track can be fixed by hand.
- **Effects as plugins**: sharpen, blur, grain, pixelate, chromatic
  aberration, vibrance, lens distortion, mirror, negative and edges, in the
  Effects tab. Anyone can add one by dropping a `.json` into the config
  `plugins` folder; only per-frame, file-free filters are allowed, with
  validated options.
- **HDR and OCIO footage**: Rec.2020 PQ or HLG video is detected on import
  and converted to Rec.709 with tone mapping. With `opencolorio` installed,
  any OCIO color space can be the input. The conversion is baked into a 3D
  LUT, because `zscale` doesn't ship with PyAV.

### Editing

- **Remove silences** from a clip in one click, with linked audio and video,
  closing the gaps.
- **Scene changes**: split the clip at each cut, or add a marker. A fast pan
  doesn't count as a cut.
- **Multicam** (Sequence → Create multicam): several cameras synced by their
  audio or their timecode, cut live between them with `1` to `4`. The cuts
  are hold keyframes.

### Working with others

- **Saved versions** next to the project, to go back to how it was.
- **Merge with another copy**: if two people edited copies of the same
  version, they're merged three-way per item. When both changed the same
  thing, yours wins and it's reported.
- **Lock**: if someone else has the project open in a shared folder, you're
  warned when opening it.
- **Export the edit** to Final Cut 7 XML (Premiere and Resolve import it),
  CMX 3600 EDL and AAF for Avid, the last one through `pyaaf2`.

### Export

- **Parallel rendering**: the video is split into segments exported at the
  same time on several cores and joined without re-encoding.

### Optional dependencies

- `opencolorio` and `pyaaf2`: `pip install -e ".[pro]"`. Without them the
  editor starts the same; OCIO and AAF just don't show up.

## [0.5.0a1] — 2026-09-12

**Level 3 of the roadmap, complete: serious production.** Keyframes on any
parameter with a curve editor, lift/gamma/gain color and LUTs, scopes, chroma
key, stabilization, adjustment layers, audio effects with LUFS normalization
and ducking, nested sequences, SRT/VTT subtitles, custom presets, export by
markers and a zone render cache. Still pre-alpha: it passes 742 automated
tests — 134 more than 0.4.0a1 —, every feature with at least three tests of
its own, but nobody has used it on their own footage yet.

**The file format moved to version 5.** Projects from 0.1 through 0.4 open
fine, and their keyframes move the same way. Not the other way around.

**Still no executables.** Binaries come when pre-alpha ends.

### Keyframes

- **Linear, ease, hold and bezier** interpolation per segment, with draggable
  bezier handles. Old keyframes with no interpolation written use the
  previous one.
- **Any number can be animated**: color, mask, volume, chroma key, images and
  text. Once a value is animated, moving its slider sets a keyframe at the
  playhead; the panels didn't have to learn anything about keyframes for it.
- **Keyframe editor** (`Shift+K`) with the parameter's curve, dragging in time
  and value, and double-click to add one.
- Animated masks come from this: all six mask values can be animated.

### Color

- **Exposure** and **tint**, and per-channel **lift, gamma and gain**. They
  live in the same `lutrgb` table as before, so they cost nothing extra per
  frame.
- **`.cube` LUTs** with intensity: `lut3d` and, below 100 %, `split` + `mix`.
  A broken LUT warns when loaded; a missing one doesn't turn the clip black.
  It's stored relative to the project, like footage.
- **Scopes**: histogram, waveform and vectorscope with NumPy on the downscaled
  composited frame, without waiting on the decoder.

### Effects

- **Chroma key** with `colorkey` and `despill`. Transparency is split off
  before color correction and merged back at the end: several color filters
  don't know about alpha and were eating it.
- **Stabilization** by phase correlation: analyzed once, the trajectory is
  stored and each frame is corrected with a little zoom. `deshake` wasn't
  used because it depends on previous frames: the preview after a jump and
  the export in order wouldn't match.
- **Adjustment layer**: corrects what's below it with the same color
  processor clips use, with opacity, blend and mask.

### Audio

- Per-clip **three-band EQ** and **compressor**.
- **LUFS normalization** per BS.1770-4: K-weighting with `biquad` and the
  standard's coefficients, 400 ms blocks and both gates. A reference tone
  measures exactly.
- **Ducking**: a Voice track dips the Music track on its own, sample by
  sample and with no steps between blocks.

### Sequences, subtitles and export

- **Nested sequences**: nest the selection, insert a sequence, double-click to
  open. Cycles are detected and the menu doesn't even offer them. They show
  in the preview — composited on the decoder thread —, play and export.
- **SRT and VTT subtitles**, both ways, with the details that break a naive
  importer: comma versus dot, omitted hours, VTT settings, tags, BOM and
  Windows line endings.
- **Custom presets** with size, quality and frame rate, stored in
  `presets.json`. Built-in ones can't be overwritten.
- **Export by markers**: one file per range, all to the queue.

### Zone render cache

- The timeline is split into zones, each with a level and a **signature**: a
  hash of everything living in it and the files it uses. The bar under the
  ruler shows red, yellow or green. `Enter` renders the red ones and the
  preview plays them back from the file. If the signature changes, the zone
  turns red again on its own.

### Fixed

- The EQ boosted half of what it said: a shelf gives half its gain at its
  corner frequency, and the corners sat where the full band should be.

## [0.4.0a1] — 2026-09-12

**Level 2 of the roadmap, complete: usable day to day.** The everyday editing
that was missing: framing to turn horizontal into vertical, dips to color,
audio that respects clip speed, linked video and audio, a clipboard, track
switches, a media bin, proxies and exporting without stopping the edit.
Still pre-alpha: it passes 608 automated tests — 115 more than 0.3.0a1 —
but nobody has used it on their own footage yet.

**The file format moved to version 4.** Projects from 0.1 through 0.3 open
fine. Not the other way around.

**A change you'll notice in older projects:** footage in a different aspect
ratio than the sequence used to be **stretched** to fill the frame. That was
a bug and it's gone: clips now come in as Fit, with bars. If you wanted the
frame filled, use Sequence → Fill the frame with every clip.

**Still no executables.** Binaries come when pre-alpha ends.

### Audio at other speeds

- **Fixed:** audio of a clip with speed other than 1× was read at normal
  speed. A 2× clip sounded twice as long as its picture, and everything after
  it on the track drifted. It was also read from the wrong point of the file
  when playback started mid-clip.
- Each clip picks what its sound does: **Keep pitch** (`atempo`, what
  Premiere does), **Shift pitch** (`asetrate`, like tape) or **Mute**. The
  audio lasts exactly as long as the picture, down to the sample.
- The speed range is 0.25× to 4×.

### Framing, crop and anchor point

- Three modes per clip: **Fit**, **Fill** and **Stretch**. Fill is how a
  vertical is made from a horizontal, and one command applies it to every
  clip at once.
- Per-edge crop, like Premiere's Crop effect: the cropped part turns
  transparent and the picture stays where it was.
- Anchor point, with nine presets: the clip scales and rotates from there
  without shifting.
- Nothing is painted outside the frame in the preview, even when a clip is
  filled or scaled up.

### Transitions

- **Dip to black** and **to white**, besides the cross dissolve. In the first
  half the outgoing clip is covered with the color, in the second the
  incoming one is uncovered, without blending the two.

### Titles

- Font, outline color and width, and a drop shadow with color, distance, blur
  and opacity. The blurred shadow uses the same trick as masks — shrink and
  scale back up — which runs in C++.

### Linking, clipboard and paste attributes

- Video and its audio come in **linked**: they move, trim, cut, slip, change
  speed and delete together. `Alt`+click grabs one side; `Ctrl+L` links or
  unlinks. If they drift apart, the clip shows how many frames in red.
- Multi-selection with `Ctrl`+click, and the selection drags together.
- `Ctrl+C`, `Ctrl+X` and `Ctrl+V` for clips: paste lands at the playhead, each
  item on its own track, overwriting what's underneath, and the playhead
  moves to the end so you can paste again right after. While typing in a
  text box, those keys belong to the text box.
- `Ctrl+Shift+V` pastes attributes: transform, color, mask and blend, speed,
  volume and fades, picking which.

### Tracks

- Buttons on every header: show and lock on video and text; mute, solo and
  lock on audio. A hidden track isn't painted or exported; a locked one won't
  let you select, move, cut or delete what's on it. Solo leads and mute wins,
  in playback and in the file alike.

### Markers

- Name, **note** and **color**, in a dialog opened with `Shift+M` or by
  double-clicking the marker. The note shows on hover.
- **Markers inside clips** (`Alt+Shift+M`), which travel with the clip and
  are split between halves when it's divided.
- **Fixed:** the ruler marker's name was covered by the first track and never
  showed.

### Media bin and proxies

- **Media bin** on the left: everything imported, with thumbnails, an
  accent- and case-insensitive search and a filter by kind. Drag onto any
  track or double-click to add. Thumbnails are extracted on another thread
  and kept in the cache.
- **540p proxies** with a global switch, remembered between sessions. They're
  built in the background with a keyframe every 15 frames — seeking is
  cheap — and keep the original's timestamps. The preview uses them; export
  and the PNG frame always read the original.

### Render queue

- Exporting no longer stops the edit: each export goes to a queue, with its
  own frozen copy of the sequence, its progress bar and its cancel button.
  One job at a time. A failure is reported without taking the queue down.

### Changed

- With an audio clip selected, the Transform tab is disabled. It used to stay
  enabled with sliders that did nothing.

## [0.3.0a1] — 2026-09-12

**Level 1 of the roadmap, complete.** Everything an editor needs to be an
editor: decoding off the UI thread, media probing, slip, configurable
shortcuts, cached audio waveforms, export presets and autosave. Still
pre-alpha: it passes 493 automated tests — 205 more than 0.2.0a1 — but
nobody has used it on their own footage yet.

**The file format moved to version 3.** Projects from 0.1 and 0.2 open
without trouble, because every format change now has its migration. Not
the other way around: 0.2.0a1 refuses to open a project from this one.

**Still no executables.** Binaries come when pre-alpha ends.

### Decoding off the UI thread

- Before, every playhead move decoded inside the window itself, and the UI
  froze meanwhile. Measured jumping to 25 random positions, with the
  decoder already open:

  | Footage | Before | Now |
  |---|---|---|
  | 1080p | 26 ms per jump (worst: 41) | 0.45 ms (worst: 0.8) |
  | 4K | 111 ms per jump (worst: 176) | 0.57 ms (worst: 1.1) |

- A frame server decodes on its own thread. The newest request wins:
  dragging the playhead doesn't decode every position it passed, only where
  it was released.
- While the new frame arrives, the previous one for that clip stays on
  screen instead of black. During playback 8 frames are read ahead, and if
  the thread falls behind frames are dropped: the clock leads.
- A frame that fails is remembered, so it isn't requested again on every
  repaint.
- Export still decodes in order on the UI thread. Moving it off is the
  render queue, from level 2.

### Import and media probing

- Probing reads duration, resolution, fps, codecs, channels and sample rate,
  and tells video, audio and image apart by content, not by extension. An
  MP3 with cover art is recognised as audio.
- It's stored in the project with the file's size and date: while those
  don't change, the container isn't opened again.
- MP3, WAV, FLAC, M4A, AAC, OGG and Opus can be imported. They land on the
  first audio track that's free for that span.

### Waveforms and audio with NumPy

- The waveform stores min and max per bucket, so it's drawn with its real
  shape. It's computed at import and saved as .npy in the system cache:
  reopening the project doesn't decode again, and zooming never recomputes
  it.
- Fades and gain are applied per sample. Before, the level was computed
  once per second, and a three-second fade was three steps.

### Configurable shortcuts

- Every action has a key and its shortcut comes from a map, stored in
  atajos.json in the config folder. Edit → Keyboard shortcuts opens an
  editor with search.
- It's validated on load: nothing with Ctrl+Alt, which is AltGr on Latin
  American keyboards; never two actions on the same key; a damaged file
  doesn't stop the editor from opening.
- Arrows, Home and End went from being hard-coded to configurable actions.
  They're disabled while typing even with Ctrl, because Ctrl+← jumps a word
  inside a subtitle.

### Split, slip and command layer

- S splits at the playhead.
- Slip tool (Y): changes which part of the file is shown without moving or
  stretching the clip. Alt+, and Alt+. slip one frame.
- Every edit is a named command on top of the snapshot history, which stays
  as it was. It's what the scripting console and the AI agent will use
  later.
- Snapping also sticks to markers.

### Export presets

- Sequence size, H.264 1080p, H.264 4K and audio only in AAC. "1080p" is
  the short side: a vertical video comes out at 1080 × 1920.
- Frames are composed directly at the output size, so text stays sharp.
- "Exported" moved from a modal dialog to the status bar.

### Autosave

- Every 30 seconds, if there are changes, a copy in the system data folder,
  never on top of the project. It's deleted on save or on a normal close; if
  the program crashes, it stays and is offered at startup.
- A copy older than its saved project isn't offered.

### Fixed

- **The last second of audio was lost.** A clip that reached the end of its
  file lost up to a second of its ending, in playback and export: the FIFO
  only released full blocks.
- **Gain or fades sounded like noise in playback.** The volume filter
  returned floats even though playback asks for 16-bit integers.
- **Recolouring while paused advanced a frame.** The decoder compared only
  four colour settings; moving temperature, vignette or the curve decoded
  the next frame.
- **Cutting with nothing selected only cut one track**: the video was split
  and its audio wasn't.
- **Splitting a clip** ignored speed, broke keyframe animation, duplicated
  fades and inherited the cross dissolve.
- The export dialog said audio doesn't play while editing, and it has for
  two versions.
- The PyInstaller .spec excluded NumPy: the executable would have crashed.

### Under the hood

- **Hybrid stack.** From the roadmap's base stack, what truly improves
  things and works on this machine was adopted: threaded decoding with PyAV
  and NumPy for audio. The QPainter timeline, the compositor and Qt audio
  stayed, because they already work and rewriting them adds no features.
  moderngl has no build for Python 3.14, and QOpenGLWidget doesn't paint
  without a display, which would leave the preview untested; the GPU waits
  until there's a way to test it.
- **Undo still uses snapshots**, with the command layer on top.
- NumPy becomes a dependency.
- 493 tests in 43 seconds. Each new piece ran its tests three times in a
  row; the threading ones, thirteen.
- The test bench isolates cache, config and data in throwaway folders, so it
  never touches the user's.

## [0.2.0a1] — 2026-09-12

**Still pre-alpha.** It passes 288 automated tests — 121 more than the
previous release — but nobody has used it on their own footage yet.

**The file format moved to version 2.** Projects from `0.1.0a1` open without
trouble and their new fields are filled with neutral values. Not the other
way around: `0.1.0a1` refuses to open a project from this one, with a clear
message instead of opening it halfway and losing the settings on save.

**Still no executables.** There is no `.exe` and no Linux binary.

### Audio mixing — the costliest bug of this release

- **Two overlapping audio clips are both audible now.** They weren't before.
  The renderer moved forward and never went back, so by the time the second
  clip came up the cursor was already past it and that clip was lost
  entirely, with no warning: music and voice overlapping sounded like music
  alone.
- Clips are split into non-overlapping **lanes**, each lane is rendered
  separately, and the lanes are summed with FFmpeg's `amix`. The lanes
  deliberately aren't the timeline's tracks: that also solves two
  overlapping clips on the same track, which a per-track mix would still
  lose.
- With a single lane no filter is built at all. The common case — one voice,
  one music bed, no overlap — pays nothing for the mixer existing.
- `amix` runs with `normalize=0`. By default it divides by the number of
  inputs, so adding a silent track would have halved the volume of the rest.
- The sum can go past full scale and clip, same as Premiere. It's allowed to
  clip rather than adding a limiter: a limiter needs to look ahead, and that
  lookahead would push the sound out of sync with the picture.

### Stacked video tracks

- **V1 and V2 are both visible.** Before, only the highest track with
  footage was painted, so putting something on V2 made V1 disappear
  entirely: there was no way to build a picture in picture, and a blend mode
  would have had nothing to blend with.
- `Ctrl+Shift+P` sets up picture in picture in one click, and "Fill the
  frame" undoes it.
- Lower tracks stop being looked at as soon as one above covers them
  completely — opaque, no mask, no blend, no partial fade, not scaled down.
  Without that check, having two tracks would cost twice the decoding even
  when the lower one is invisible.

### Masks

- Four shapes: rectangle, ellipse, straight cut and none. With position,
  size, rotation, edge softness and invert.
- The mask is measured against the **output frame**, like CapCut, not
  against the layer like After Effects: you place it looking at the preview,
  and if the clip is animated the mask stays where you put it.
- The soft edge is produced by scaling the alpha map down and back up. It
  sounds like a hack but it is exactly a box blur, Qt does it in C++ and it
  costs nothing. FFmpeg's `boxblur`, the other option, isn't in the PyAV
  wheels.
- The shape is drawn on an oversized canvas and then cropped. Without that
  margin the blur also softened the edges of the frame, and a linear mask
  covering half the screen came out with all four borders washed instead of
  just the cut line.
- Inverting doesn't flip pixels: it's the other composition mode
  (`DestinationOut` instead of `DestinationIn`). Flipping a premultiplied
  image gives garbage.
- Alpha maps are cached by size and values. Without that it would be one
  blur per frame.

### Blend modes

- Thirteen: multiply, darken, color burn, screen, lighten, color dodge,
  plus, overlay, hard light, soft light, difference, exclusion and normal.
- They map onto Qt composition modes, which Qt ships natively: a blend mode
  costs no more than a plain draw.
- A mode this version doesn't know is painted normally. Better that the layer
  shows up too plainly than that it disappears.

### Color curve and vignette

- A five-point curve — blacks, shadows, midtones, highlights, whites — with
  its graph next to it. The same capability as a DaVinci curve, without
  points to drag.
- Ready-made curves: S-curve contrast, Washed blacks, Open shadows, Pull
  highlights and Flat film.
- The graph draws exactly what goes to FFmpeg. That works by sending the
  curve already sampled at seventeen points: with the five bare anchors the
  `curves` filter would interpolate differently and the graph would lie a
  little.
- Interpolation is monotone Hermite (Fritsch–Carlson) rather than a natural
  spline: the natural one overshoots between two widely spaced anchors, and
  that shows up as a brightness bounce where the user put nothing.
- A 0-to-100 vignette, through the `vignette` filter.
- The Cinema, Night, Vivid, Soft and Black-and-white looks now ship with a
  curve — and the first two with a vignette too. With only brightness and
  contrast the look stopped halfway.
- **The vignette costs:** around 12 ms per frame at 1080p, against half a
  millisecond for the curve. It's per-pixel math, not a lookup table. With it
  on, the preview drops from roughly 270 frames per second to roughly 47:
  still plenty for 30 fps, but it's the most expensive adjustment there is.

### Text animations

- Ten in and nine out: appear, rise, typewriter, zoom in, zoom out, and
  slide from each of the four sides. You pick from a list and set how long
  it takes.
- "Zoom in" overshoots slightly and settles back. That overshoot is what
  makes it look hand-made; without it the text just grows and looks cheap.
- The typewriter measures its width against the complete text, not the part
  already typed: measured against the visible part, centered text would
  shuffle letter by letter and read as a jitter.
- The out list doesn't offer the typewriter. Un-typing reads as a bug, not
  as an effect.
- If the in and out animations together don't fit the item, they're scaled
  down proportionally. Overlapping, the text would never come to rest.
- The project stores the animation's name and duration, not the keyframes it
  generates. That way, tuning a curve improves projects that already exist
  instead of breaking them.
- Images over the video accept them too.

### Interface

- A new **Mask** tab, with the blend mode on top and the mask below: they're
  used together, and CapCut keeps them in the same place for the same
  reason.
- The color curve lives in a group that starts collapsed. With it in plain
  sight the Color panel was eleven sliders, and there went "easy to use".
  The group opens on its own if the clip already had a curve, so a cinema
  look doesn't hide what it's doing to the picture.
- Controls that don't apply to the chosen mask shape are disabled. An
  enabled control that does nothing looks like a broken program.
- The text duration field is now labelled "Duración del texto": the same
  panel holds another duration, the animation's, and two fields with the
  same name side by side can't be told apart.

### Fixed

- `amix` returned whatever format suited it for summing: asked for `s16`, it
  gave back packed `flt`. Read as 16-bit integers that sounds like white
  noise at full volume, and only on playback — the export looked perfect. A
  test caught it before it shipped.
- Serialization didn't rebuild nested dataclasses: `clip.color` came back as
  a `dict` and anything asking it for an attribute blew up, but several
  steps later.
- Selecting an audio clip left the Mask tab enabled with an empty panel.

### Under the hood

- 288 automated tests that run in 27 seconds without opening windows.
- The model is still plain Python: text animations, the curve and the mask
  are tested without Qt. The translation to Qt — composition modes and alpha
  maps — lives entirely in the compositor.
- One compositor for the preview and the export, now for masks and blending
  too. There are tests checking that the mask comes out burned into the
  final file.

## [0.1.0a1] — 2026-09-12

**Pre-alpha.** First version with everything working end to end: it cuts,
animates, plays sound and exports. It passes 167 automated tests, but nobody
has used it on their own footage yet, so expect things to break. The
`.vortex` file format may change before a real 0.1.0.

**No executables.** There is no `.exe` and no Linux binary: you have to build
it with `./correr.sh` or `construir.bat`. Binaries will come once it's more
stable.

### Player

- Playback driven by a real clock: the position is computed against elapsed
  time, so a slow frame gets skipped instead of accumulating lag.
- Speeds from 0.25× to 4×, looping, in and out marks, 1 and 10 second jumps,
  fullscreen.
- Sound while editing, with volume and mute. The playhead follows what has
  actually left the sound card, not the UI clock.

### Editing

- Select, drag and move clips between tracks, snapping to neighbouring cuts
  and to the playhead.
- Trimming by the edges. On a file clip, trimming the start advances the in
  point instead of stretching the picture.
- Razor, cut at the playhead, duplicate, delete with and without closing the
  gap.
- What you drop on top trims what was there — no silent overlaps.
- Undo and redo by snapshots, with the name of the action.
- Six tracks: T1 for text, V2 and V1 for video, A1 to A3 for audio.
- Named markers, navigable with `Shift`+arrows.

### Text and images

- Titles and subtitles with preset positions, size relative to the frame,
  color, alignment, outline and caption box.
- Images over the video, with position, size, opacity and duration.

### Color

- Brightness, contrast, saturation, gamma and temperature per clip.
- One-click looks: Warm, Cool, Cinema, Vivid, Soft, Black and white, Night.
  They write into the same controls, so you can keep adjusting afterwards.

### Animation

- Position, scale, rotation and opacity per clip, all four animatable by
  keyframes, with eased interpolation.
- Keyframes are stored relative to the clip, so moving the clip takes its
  animation along.

### Transitions

- Fade in and out on clips, images and text.
- Cross dissolve between adjacent clips, split around the cut.

### Timing

- Clip speed from 0.1× to 10×, adjusting the duration so no footage is lost.
- Freeze frame.

### Audio

- The audio of an imported video lands as its own clip on A1.
- Waveforms on the audio tracks, computed from peaks.
- Volume and fades per clip.

### Project and export

- Save and open `.vortex`, with relative paths: the folder can be moved,
  sent to another machine or carried from Linux to Windows and still opens.
- Export MP4 H.264 with everything burned in, with audio, with progress and
  cancellable. Cancelling deletes the partial file.
- Export the current frame to PNG.
- Sequence formats: vertical 9:16, square, 4:5, cinematic 21:9.

### Interface

- Loading splash that covers the real loading, not a fake delay.
- Launcher to choose between Video and Photos (Photos not enabled yet).
- Properties panel with five tabs, which switches itself based on the
  selection but respects the one you picked by hand.
- Status bar with resolution, fps, duration, item count and active tool.

### Fixed

- Fifteen single-key shortcuts were eating what you typed: `c` triggered the
  razor and `Del` deleted the selected clip.
- No shortcut uses `Ctrl+Alt`, which is `AltGr` on a Latin American keyboard.
- Clips compared by value, so deleting the audio took the video with it.
- One decoder per file collapsed to seconds per frame during a transition
  between two halves of the same video.
- The audio waveform was computed inside the repaint and froze the window.
- The splash wasn't visible under Wayland.
- `Export frame` ignored the sequence format.
- Three notices appeared as modal dialogs that interrupted for no reason.

### Under the hood

- 167 automated tests that run in 14 seconds without opening windows.
- The model is plain Python: it's tested without Qt.
- A single compositor for the preview and the export, so the final file
  looks like what you saw while editing.
- Color correction and volume through FFmpeg filters, not Python loops.
