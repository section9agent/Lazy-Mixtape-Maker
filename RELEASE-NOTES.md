# Lazy Mixtape Maker 6.9

## Stems: no more splitting songs twice
- **Split songs into stems** now tells you how many songs are already split (found in the stems folder) and only splits the new ones.
- Fixed: with **Settings > Split into 6 stems** on, every song already split into 4 stems was split again. Those songs are now kept as they are (they work for everything except the guitar swap); redoing them in 6 stems is a separate button you have to choose.

## Visuals can see the song coming
- For shader writers: `iSongBpm` (the song's own, steady tempo), `iFirstBeat` (its first downbeat) and `iDropTimes[8]` (all its drops, in advance), so a visual can place things on the road ahead that arrive exactly on the beat or the drop. `LAZY_MIXTAPE_MAKER` is defined, so the same code can also run on shadertoy.com.

## Downloads
- **Windows, macOS, Linux:** the standard app.
- **-Stems** versions: the same, plus the stem engine (stem transitions, Mashup Studio, deep analysis) built in.
