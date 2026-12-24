# Lazy Mixtape Maker 7.3

Every song in the mix now really plays at the same volume, from start to finish. Your projects work as before, and get this the next time you play or export them. There's no need to make the mix again.

## A level mix
The volume is now worked out the way LUFS Lab does it:
- **A proper measurement.** Songs were measured in mono, which makes wide, reverby music seem quieter than it is, so it was turned up too far. They're now measured in full stereo, on just the part that plays, and set to -14 LUFS.
- **Level inside songs too.** A song with a very quiet intro and a loud ending can't be fixed with one volume setting. The volume is now ridden slowly along the way: long quiet stretches come up, loud ones come down a little. It looks at several seconds at a time, so beats and drops keep their punch, and fades still fade.

Tested on 37 songs of a real 227-song mix: they went from 3.8 dB apart to 1.5 dB apart, and the mix stays within 3 dB of its usual level 96% of the time (it was 84%).

## Settings
In **Project settings** and **Generate mix**:
- **Even out the volume:** Gentle, Medium (the default), Strong, or only the same volume for every song.
- **Loudness:** how loud every song is, -14 LUFS unless you change it.

On the command line: `lmm mix --leveling strong --lufs -14`.

The first time you play or export a project, its songs are measured, which takes a second or so each. It's remembered after that.

## Downloads
- **Windows, macOS, Linux:** the standard app.
- **-Stems** versions: the same, plus the stem engine (stem transitions, Mashup Studio, deep analysis) built in.
