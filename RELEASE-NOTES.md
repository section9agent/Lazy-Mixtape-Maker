# Lazy Mixtape Maker 7.1

You can now put your mix on a DVD or a Blu-ray, with a menu. Your sessions and settings work as before.

## DVDs and Blu-rays
**Export video** now asks what you'd like to make: a video file, a **DVD** or a **Blu-ray**.
- **Pick a menu style.** There are 50, all moving: neon and synthwave, tapes, records and old machines, liminal places, signs and print. There's also a wall of your covers, one of the mix's own visuals, or **your own picture or video** as the background. A live preview shows the menu as it'll be, and you can click through it.
- **The menu has Play All and Song Select.** Song Select lists every song in the mix, and playing one starts the mix from there.
- **Chapters follow your cue sheet**, wherever you've set the cue points. The player's Next and Previous keys go from song to song.
- **Create Disc makes one `.iso` file** in your project's exports folder (or wherever you choose), named after your project. Burn it with any program that burns disc images, or open it in VLC to try it first.
- **Disc sizes**: 4.7 GB and 8.5 GB for DVD, 25 GB and 50 GB for Blu-ray. The app shows how good the picture will be on each one before you start.
- DVDs can be NTSC or PAL. Blu-rays can be Full HD at 30 or 24 pictures a second, or HD at 60.

The discs were tested in VLC and with the open-source player libraries (libdvdnav and libbluray), but not yet in a standalone player. So try the `.iso` in VLC first, or burn a rewritable disc, before you burn a stack.

## Videos bigger than 4 GB
A video file now stays under 4 GB. If an export is going to be bigger, the app tells you before it starts, and saves it in parts that each begin with a new song (`My Mix - Part 1.mp4`, `My Mix - Part 2.mp4`…). This goes for **Export mix + video** and the Visualization Studio too.

## Also
- **Colours in HD videos** are now stored the way HD players expect, so reds and greens look as they do in the preview.
- From the command line: `lmm disc mix.lmm -o mix.iso`, and `lmm disc --list-menus` to see the menu styles.

## Downloads
- **Windows, macOS, Linux:** the standard app.
- **-Stems** versions: the same, plus the stem engine (stem transitions, Mashup Studio, deep analysis) built in.
