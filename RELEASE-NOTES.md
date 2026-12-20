# Lazy Mixtape Maker 6.6

## Play starts straight away
- Play no longer renders a whole preview before you hear anything. The mix is rendered **as it plays**, a few seconds ahead of you, with every effect, blend and stem change, exactly as it will be exported. The first sound comes in about a second.
- Whatever you've heard is kept, so it replays instantly; after an edit, only the pieces the edit touched are rendered again.
- Fixed: previewing back to back (or right after a change) could fail with "the preview file is in use" on Windows. Playback no longer uses files at all.
- The video preview's music-reactive visuals hear the mix as it plays.

## Long mixes export
- Fixed: exporting a very long mix (a 7½-hour, 227-song mix) ran out of memory (MemoryError) part-way. A long mix is now built on the disk, in the folder you save it to, and saved a piece at a time: any length works, as long as there's about 1.5 GB of free space per hour of mix while it's made.
- A WAV too big for the WAV format (over 4 GB, about 6¾ hours) is saved as RF64, the big-file version of WAV.

## Smoother with big mixes
- The timeline only draws what's on screen, and the playhead no longer redraws the whole timeline as it moves. Scrolling, editing and playing a 200-song mix is several times quicker.
- **Zoom keeps the playhead where it is** on screen (or brings it into the middle), so you zoom in on the spot you're working on.

## More transitions and effects
- **New blends:** Filter fade, Echo out, Drop swap, Power down.
- **New stem transitions:** Layer by layer, Call and response (the singers trade lines), Double drop, Strip down / build up, Beat swap, Melody swap (the melodies and synths change over first), and Guitar swap.
- **New effects:** Tape stop, Bitcrusher, Phaser, Reverse, Telephone / radio, Auto-pan, Noise riser.
- The AI uses the new ones now and then too.
- **Settings > Split into 6 stems:** guitar and piano get stems of their own (the guitar swap needs them; the Stems download now includes that model too).

## Your choices
- **Mix > Never use…** (also a button in the Generate window): tick transitions, effects and video transitions the app must never pick (no backspins, say). It picks something else instead. You can still use any of them yourself.
- **Built-in visuals can be removed**: one at a time with Remove, or whole families (Shadertoy-style, MilkDrop, Jaguar CD VLM) from the Shader library's **Built-in ▾** menu, which also brings them back. They're never picked for a mix once removed.

## Visuals
- **Visual tab:** a bigger picture; it shows a frame of a video clip (or the song's own video) too; and **▶ Live preview** plays the visual or clip on its own.
- **Portrait videos** (and square ones) are shown whole over a zoomed-in, blurred copy of themselves, in the preview and the exported video. Phone videos stored on their side are turned upright.
- **Shadertoy shaders run as they do on the website.** Fixed: shaders imported from the Shadertoy editor's export (and the extension's ZIP) only showed static or a grey gradient, and asked for files like buffer00.png that don't exist: those are their Buffer tabs, now read as buffers (shaders already in your library are put right). Added **Volume** and **Cube** tabs, 3D noise and cubemap textures, and each input's filter / wrap / flip settings. Fixed shaders that didn't compile on some graphics drivers: a macro with a negative number on Mesa (Linux, Steam Deck), a shader with its own version of mix(), non-English characters in comments, and drivers that reject the usual version line ("forced to be (110, compatibility)").

## Stems
- Each song's stems folder is named after it: **Artist - Title - Key - Tempo**, with its stem files inside. Older folders are renamed when the mix is opened.

## About
- YOU CAN'T REPLACE A REAL DJ.

## Downloads
- **Windows, macOS, Linux:** the standard app.
- **-Stems** versions: the same, plus the stem engine (stem transitions, Mashup Studio, deep analysis) built in.
