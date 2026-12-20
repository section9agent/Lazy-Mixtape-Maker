# Lazy Mixtape Maker 6.7

## Lock songs
- **Lock a song** (the Song tab's **Lock this song** box, **Edit → Lock song**, or Ctrl+L) and it stays exactly as it is when you press **New mix** or **Generate mix**, or change the **Mix settings**: its place in the order, start and end, tempo, key shift, loudness, effects, visual, and the blends into it and out of it (with their effects). Everything around it is mixed again as usual, and its neighbours meet its tempo in the blends.
- Locked songs show a 🔒 on the timeline and *locked* in the song list. They can still be edited by hand, and locks are saved with the mix.

## Visuals that follow the song
- **Mouse and keyboard played for you:** visuals made to be steered with the mouse or keyboard (games, racers, cameras you drag) no longer stand still. The app plays the controls in time with the music: the mouse glides round a beat-timed figure of eight that swings wider when the music is louder, and the keys drive forward, steer left and right on the beat, and hit space on choruses and drops. **Settings → Play the mouse and keys for visuals that need them** turns it off.
- **The song, for shader writers:** any Shadertoy visual can now read `iBpm`, `iBeat`, `iBar`, `iSection` (intro / verse / chorus / bridge / break / outro), `iSectionProgress`, `iEnergy`, `iDrop`, `iSongTime`, `iSongLength`, `iSongProgress` and `iSongIndex`. Each visual follows the song under it, through blends too. The manual has the full list and an example.

## Downloads
- **Windows, macOS, Linux:** the standard app.
- **-Stems** versions: the same, plus the stem engine (stem transitions, Mashup Studio, deep analysis) built in.
