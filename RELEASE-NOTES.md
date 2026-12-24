# Lazy Mixtape Maker 7.3.1

Fixes video export for mixes with Korean, Japanese or Chinese titles. It also has everything from 7.2 and 7.3, so you can go straight to this one. Your projects work as before.

## Fixed: "expected string or bytes-like object, got 'NoneType'"
On Windows, exporting a video (or audio + video) stopped with this error when one of the video files had certain letters in its name or info: Korean, Japanese, Chinese, emoji, or even a curly ” quote. Any letters work now.

## Korean, Japanese and Chinese titles in the video
The card with the cover, title and artist showed empty boxes instead of these letters. Each letter is now drawn with a font that has it: Korean, Japanese, Chinese (simplified and traditional), and symbols like ★ and ♪. The fonts are the ones already on your computer. An emoji that no font there can draw is left out.

## A level mix (from 7.3)
Every song now really plays at the same volume, from start to finish, worked out the way LUFS Lab does it:
- **A proper measurement.** Songs are measured in full stereo, on just the part that plays, and set to -14 LUFS.
- **Level inside songs too.** Long quiet stretches come up and loud ones come down a little. Beats and drops keep their punch, and fades still fade.
- **Your choice.** **Project settings** and **Generate mix** have **Even out the volume** (Gentle, Medium, Strong, or only the same volume for every song) and **Loudness**.

You don't have to make the mix again: a project gets this the next time you play or export it. The first time, its songs are measured, which takes a second or so each.

## Find info online (from 7.2)
**Song info…** can search Apple Music's and Deezer's catalogues for the artist, title and cover. Pick the right match and press **Use this**. Only the artist and title in the boxes are sent, and only when you press the button.

## Video songs show their own video (from 7.2)
A song that is a video file shows its own picture by default. To change that, use the song's **Visual** tab, or the switch **Video songs show their own video** in the **Visuals** tab.

## Downloads
- **Windows, macOS, Linux:** the standard app.
- **-Stems** versions: the same, plus the stem engine (stem transitions, Mashup Studio, deep analysis) built in.
