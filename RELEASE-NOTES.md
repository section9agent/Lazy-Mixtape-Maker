# Lazy Mixtape Maker 6.4

## Remove vocals
- A new **Remove vocals** switch on every song (in the **Song** tab) plays it as an instrumental, all the way through, blends included.
- It's a setting of the song itself, independent of every effect and of the transition effects switch.
- A song that's already been split into stems just has its vocal stem turned off, instantly. One that hasn't offers to split it when you tick the box (or with **Split this song into stems…**); until then it keeps its vocals and the Song tab says why.
- Marked *no vocals* in the song list and on the timeline; saved with the mix, undoable, and kept through **New mix**.
- Needs the **-Stems** download (the stem engine).

## Play renders only when the sound changed
- Pressing Play with **4 songs** or **Whole mix** (and **1 transition**) reuses the preview already made unless something you'd hear changed. Renames, markers, visuals, video settings and selections no longer throw it away.
- Undo back to how it sounded and the earlier preview is good again, straight away.
- The last dozen short previews are kept, so going back to a part you've heard plays at once.

## Fixes
- Stems in stem transitions now follow the song's fades exactly, so a song with Remove vocals never lets a ghost of its singer through a blend.
- The video preview could crash when jumping back to a blend between two songs it had shown earlier (a song card was released while still on screen).
- The **Glitch slices**, **Dissolve** and other random-looking transitions now look exactly the same on every computer. On some Macs their random pattern came out differently from one run to the next (it relied on how precisely the graphics chip works out a sine), which also failed the macOS build's tests.
- The Shader library dated the Jaguar CD VLM 1994; it's 1995, like everywhere else.

## Downloads
- **Windows, macOS, Linux:** the standard app.
- **-Stems** versions: the same, plus the stem engine (stem transitions, Mashup Studio, deep analysis) built in.
