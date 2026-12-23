# Lazy Mixtape Maker 7.0

This version is about speed and memory. Your sessions and settings work as before, and your mixes sound the same, apart from the fixes below.

## Much lighter on memory
- **Exporting**: the mix is saved as it's made, a few seconds at a time. An hour of mix used to need about 5 GB of memory; now a mix of any length needs about 0.3 GB, takes about half as long, and needs no disk space besides the file itself. If you cancel, the export you had before is still there.
- **Playing**: a mix of several hours plays with the same small amount of memory as a short one.
- **Adding songs**: each song is analysed about 4 times faster with less than half the memory, and two or three songs at the same time on most computers. Files of an hour or more can be added too.
- **Mashup Studio**: only the stems a mashup uses are kept in memory. **Visualization Studio**: the sound is read from the disk as it's needed, so files of any length work.

## Smoother
- Drawing a heavy visual no longer holds up the window or the sound.
- Big mixes open, scroll, select and edit much faster.
- The app starts faster. Thumbnails are drawn once and then kept.
- Live previews stop while the window is minimised.

## Fixed
- Play could fail or run out of memory on a mix of several hours.
- A stutter, reverse, backspin or tape stop could go silent for a moment while playing, and echoes could be cut short. (Exports were fine.)
- Songs in 48 kHz files (the sound of most videos, and many downloads) were out of tune and out of time when they were moved to another key.
- Songs moved to another key could drift by a few thousandths of a second.
- "Couldn't read the video" was listed again for every frame of a video.
- The Shader library didn't show the visuals that came with a session you opened.

## Also new since 6.8
- **Split songs into stems** tells you how many songs are already split and only splits the new ones. With **Split into 6 stems** on, songs that already have 4 stems are kept as they are, unless you choose to redo them.
- For shader writers: `iSongBpm` (the song's own, steady tempo), `iFirstBeat` (its first downbeat) and `iDropTimes[8]` (all its drops, in advance). `LAZY_MIXTAPE_MAKER` is defined, so the same code can also run on shadertoy.com.

## Downloads
- **Windows, macOS, Linux:** the standard app.
- **-Stems** versions: the same, plus the stem engine (stem transitions, Mashup Studio, deep analysis) built in.
