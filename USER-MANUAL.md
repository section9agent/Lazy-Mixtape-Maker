# Lazy Mixtape Maker: User Manual

Lazy Mixtape Maker turns a folder of your own songs into one seamless DJ-style mixtape. It works out each song's tempo, key and parts, puts the songs in a good order, matches their beats and keys, and blends them together. You can then fix anything you don't like, save your work, export the audio, and make a video with animated visuals, or a DVD or Blu-ray with a menu.

Everything happens on your computer. Nothing is uploaded, and no internet connection is needed. (A few optional features go online, only when you use them: downloading a visual from a Shadertoy link, **Find info online** for a song's artist, title and cover, and **Find a video on YouTube**. The app also checks for updates, which you can turn off.)

Works with **mp3, wav, flac and m4a** audio files, and with **video files** (mp4, mkv, mov, webm, avi, m4v), which are used for their sound and, in video exports, their picture.

---

## Contents

1. [Quick start](#1-quick-start)
2. [The main window](#2-the-main-window)
3. [Adding songs](#3-adding-songs)
4. [Generating a mix](#4-generating-a-mix)
5. [Playing the mix](#5-playing-the-mix)
6. [Editing the mix](#6-editing-the-mix)
7. [Effects](#7-effects)
8. [Saving, sharing and reopening](#8-saving-sharing-and-reopening)
9. [Exporting audio and the cue sheet](#9-exporting-audio-and-the-cue-sheet)
10. [Making a video, a DVD or a Blu-ray](#10-making-a-video)
11. [Shader library: managing visuals](#11-shader-library-managing-visuals)
12. [Visualization Studio: videos for a mixtape you already have](#12-visualization-studio)
13. [Settings](#13-settings)
14. [Keyboard shortcuts](#14-keyboard-shortcuts)
15. [Command line](#15-command-line)
16. [Tips and troubleshooting](#16-tips-and-troubleshooting)
17. [OpenGL troubleshooting (Linux and Steam Deck)](#troubleshooting-opengl-not-available-linux-and-steam-deck)
18. [About, donations and updates](#about-donations-and-updates)
19. [Stems and stem transitions](#stems-and-stem-transitions)
20. [Mashup Studio](#mashup-studio)
21. [MilkDrop visuals](#milkdrop-visuals)
22. [Jaguar CD VLM visuals](#jaguar-cd-vlm-visuals)

---

## 1. Quick start

### Installing

- **Windows:** run `LazyMixtapeMaker-Windows-Setup.exe` (or the one with `-Stems`, which has the stem engine built in). It installs for your user account, so no administrator is needed, and puts the app in the Start menu. The app isn't signed, so Windows may say "Windows protected your PC": press **More info**, then **Run anyway**.
- **macOS:** open the `.dmg` and drag the app onto **Applications**. The first time, macOS may refuse to open it, because it isn't signed by Apple: go to **System Settings → Privacy & Security** and press **Open Anyway**.
- **Linux and Steam Deck:** unpack the `.tar.gz` where you want to keep it and start `LazyMixtapeMaker`. It adds itself to the applications menu.
- **Without installing:** the `.zip` files are the same apps. Unzip one and start it from there.

**Coming from an older version** (or a copy that you unzipped)? Just install. Your settings, visuals, stem models and projects aren't in the app's folder, so the new version finds them by itself. After that you can delete the old folder. If you had saved any of your own files inside it, move them out first.

**Uninstalling** (Windows: Settings → Apps) takes away the app, its shortcuts and its file icons. It asks whether to delete your settings and visuals too; the answer is No unless you say otherwise. Saved projects, songs and exports are never deleted.

### Your first mix

1. Open the app.
2. Drag a folder of songs onto the window (or click **Add folder**). Each song is analysed once; this takes a few seconds per song. When you add a **folder**, the Generate mix options appear first so the first mix is made the way you want.
3. The first mix is made for you automatically. Press **Play**.
4. Don't like something? Drag songs around, change blends, add effects (see [Editing](#6-editing-the-mix)).
5. **File → Save session** to keep your work, **Export audio** for the finished mix, **Export video** for a visual version (a video file, a DVD or a Blu-ray).

---

## 2. The main window

| Area | What it does |
|---|---|
| **Toolbar** (top) | Add songs, Add folder, Generate mix, Play, Stop, Export audio, Export video, Export mix + video, Visualization Studio. The status bar shows the number of songs and the total mix length (HH:MM:SS). |
| **Songs in the mix** (top left) | The songs in play order, with key, tempo and start time. Drag to reorder. |
| **Inspector** (top right) | Tabs for the selected song: **Song**, **Transition**, **Effects**, **Visual**. |
| **Bottom tabs** | **Timeline**, **Cue sheet**, **Visuals** (video settings), **Shader library**. |
| **Status bar** (bottom) | Song count, tempo range and total length. |

Menus: **File**, **Edit**, **Mix**, **Tools** (Visualization Studio), **Settings**, **Help**.

---

## 3. Adding songs

- Drag music files or folders onto the window, or use **Add songs** / **Add folder** on the toolbar.
- Subfolders are included when you add a folder.
- **Playlists:** **Add playlist** (toolbar and File menu) or dropping a `.m3u`, `.m3u8`, `.pls` or `.xspf` file adds its songs **in the playlist's order, and the mix keeps that order**: the AI never reorders a playlist (it still beat-matches, blends and picks effects). Relative paths work, and songs the playlist lists that can't be found are reported and skipped. Songs you add afterwards go to the end. On the command line, a playlist given to `mix` is kept in order too.
- **Every song plays at the same loudness, and stays level.** This works the way **LUFS Lab** does it. Each song is measured in full stereo (LUFS, as streaming services measure it), on just the part that plays in the mix, and set to -14 LUFS. The volume is then ridden slowly inside the song, so long quiet intros and breaks come up and loud stretches come down a little. It looks at several seconds at a time, so beats and drops keep their punch. Fades still fade. Choose how strong it is under **Even out the volume** in **Project settings** or **Generate mix** (**Gentle**, **Medium**, **Strong**, or only the same volume for every song), and how loud everything is under **Loudness**. Your files are never changed. The master limiter catches any peaks. A song is measured once, in a second or so, and remembered on this computer; projects made with older versions are leveled the next time you play or export them.
- Each song is analysed for tempo (BPM), key, and its parts (intro, verse, chorus, bridge, outro). The result is saved in a small file next to the song (`Song.mp3.lmmanalysis`) and in the app's cache, so the same song is never analysed twice, even on another computer if you copy the file along. If the song changes, it is analysed again. A read-only music folder is fine. On a computer with processor cores to spare, two or three songs are analysed at the same time.
- The first batch of songs is mixed automatically. Songs added later are placed at the end of the mix; drag them where you want them.
- Songs that can't be read are listed in a message and skipped.

**Remove a song:** select it and press **Remove** (or Delete). Its neighbours are blended together again.

---

## 4. Generating a mix

Use **Generate mix** (Ctrl+G) to build, or rebuild, the mix. Rebuilding replaces anything you changed by hand, and the dialog warns you before it does. Songs you **locked** (Ctrl+L, see [Song tab](#song-tab)) are the exception: they stay exactly as they are, in their place, with their blends.

| Option | What it does |
|---|---|
| **Style** | **Whole songs** (the default) uses as much of every song as possible, like a DJ mixtape. **Short clips** plays a highlight of each song instead. |
| **Clip length** | For short clips: how long each highlight is (10–120 seconds). |
| **Longest blend** | The most bars two songs may overlap. The AI uses each song's whole outro and the next song's whole intro, up to this limit. If both songs are in full flow where they meet, it uses a shorter blend. |
| **Transitions** | **Let the AI choose**, **Bass-swap blends** (the bass changes hands, DJ style), **Crossfades**, or **Hard cuts with effects**. |
| **Tempo** | **Let the tempo glide** (best sound): each song plays at its own speed and only speeds up or slows down around a blend to meet its neighbour. **Hold one tempo** forces one tempo for the whole mix. |
| **Cue sheet marks** | Where the track break goes in the cue sheet: when the new song starts to come in, the middle of the blend, or when the old song has gone. |
| **Biggest tempo change** | How far a song may be sped up or slowed down to match its neighbour (default 12%). Pairs further apart than this get a cut with an effect instead of a beat-matched blend. |
| **Let the AI choose the song order** | Orders songs for the smoothest tempo and key flow. Untick to keep your order. |
| **Match keys** | Shifts a song by up to 2 semitones so it sounds good with the song before it. |
| **Let the AI add effects** | Lets the AI use echo, delay, reverb, filter sweeps, flanger, backspin, cut and stutter. |

**Transitions and effects to never use…** (a button in this window, or **Mix > Never use…**) lists every song transition, every effect and every video transition. Tick the ones the app must never pick (a backspin, say, or crossfades) and it picks something else instead, whenever it makes a mix (Generate, New mix, Refresh AI suggestions) or picks a random video transition. It applies to every mix, and you can still choose any of them yourself in the editors.

**Project settings…** (Mix menu, Ctrl+Shift+G) opens these same options at any time, without starting over. With **Rebuild the whole mix with these settings now** unticked (the default), the settings are applied to the mix as it is: tempos, blends, key matching and the AI's effects are refreshed, while your song order and your hand edits (trims, your own effects, your own transitions) stay. Tick the box to make the mix again from scratch. Changes can be undone.

**Refresh AI suggestions** (Mix menu) redoes everything you haven't changed by hand and keeps your own edits.

**New mix** (toolbar, Mix menu, Ctrl+Shift+N) makes a whole new mix from **every song you've added** - including songs you took out of the mix - with a different song order, different transitions and different effects each time. The order is still a smooth one: the AI picks among the good orders instead of always the same best one. Press it again for another mix; Undo brings the previous one back. If you had kept your own song order, New mix lets the AI order the songs.

---

## 5. Playing the mix

- **Play / Pause** (Space) plays the mix straight away. It's rendered **as it plays**, a few seconds at a time just ahead of what you hear, with every effect, blend and stem change in it, exactly as it will be exported. You never wait for a whole preview to be made first. While it catches up, the time shows *(rendering…)*.
- The last few minutes you've heard are kept in memory, so they play again instantly. After an edit, only the pieces the edit touched are rendered again; the rest of the mix is still there.
- Changes are heard the next time you press Play (or click the timeline); a piece that's already playing isn't changed under you.
- **Preview** (beside the time, above the timeline) chooses what Play plays:

| Preview | What plays | Good for |
|---|---|---|
| **1 transition (2 songs)** | The blend nearest the playhead, from about 10 seconds before it to 10 seconds after. | Checking a transition after you change it, again and again. |
| **4 songs** | The four songs around the playhead's nearest blend, from 10 seconds before the first of their three blends to 10 seconds after the last. | Hearing how a run of songs flows. |
| **Whole mix** | Everything, starting at the playhead. | Listening right through. |

- A short preview sounds exactly like that part of the finished mix. Its playhead moves along the mix's own timeline, so you can see where you are. Click inside it to jump around in it. Click outside it and the next Play makes a new preview there. If it was playing, that starts straight away.
- When a short preview ends, the playhead goes back to its start, so Play hears it again.
- **Nothing is rendered twice.** What you've heard is kept until you change something you'd hear (a song, a blend, an effect, the trim, the tempo, Remove vocals, stems being split), and even then only around that change. Renaming a song, markers, visuals and video settings, or selecting things don't count, and neither does an edit you've undone.
- **Stop** returns to the start (of the short preview, or of the mix).
- Click the ruler or empty timeline space to move the playhead.
- The app remembers your choice of Preview.

---

## 6. Editing the mix

**Small screens (Steam Deck).** The window fits a 1280×800 screen even with large text. When a panel has less room than it needs, it gets a scroll bar instead of squeezing its controls together. Drag the bar between the top and bottom halves of the window to give either half more room. The visual previews shrink to fit.

Everything you change by hand is remembered, and the AI will not overwrite it when it refreshes. **Undo** (Ctrl+Z) and **Redo** (Ctrl+Shift+Z) work for every edit, and a drag counts as one step.

### The timeline

Songs sit in two alternating rows, like two decks. Each song shows:

- a **dark waveform** (80% black) over its colour on every song,
- its **parts** (intro, verse, chorus…) in a coloured strip along the bottom,
- its **effects** as coloured markers underneath (see below).

**Transitions** are the coloured zones where two songs overlap, with solid edges and a coloured bar along the top of both songs. Each one has a **badge** in the row under the time ruler saying what it is and how many beats it lasts (for example *⟷ bass swap · 16*). The colour tells the kind at a glance:

| Colour | Transition |
|---|---|
| Blue | Bass-swap blend |
| Green | Crossfade |
| Orange | Cut with an effect |
| Red | Hard cut (a thin line, no overlap) |
| Purple | Any stem transition |

**Effects** sit under their song as labelled blocks (*echo*, *filter*… or a short code such as **ECH** or **FLT** when there isn't room). A thin line runs up into the song to show exactly where the effect starts. Even a very short effect is drawn big enough to grab. Effects that are switched off at their transition are grey and say *(off)*.

Point at a badge or an effect to see its details. Hovered and selected markers light up.

Zoom with **−**, **+**, **Fit**, or Ctrl + mouse wheel. Zooming keeps the playhead where it is on screen (or brings it to the middle if it was out of view), so you zoom in on the spot you're working on.

Big mixes (a couple of hundred songs, several hours) stay smooth: the timeline only draws the part you can see, tabs that aren't open wait until you open them, and playing or exporting takes the same small amount of memory however long the mix is.

| Drag… | To… |
|---|---|
| A transition's **badge** (or the edge of its zone, between the rows) | Make the blend longer (drag left) or shorter (drag right). A hard cut becomes a blend when you drag it longer. |
| The **middle** of a song | The same: make the blend with the previous song longer or shorter. |
| A song's **left edge** | Start the song later or earlier. The audio stays where it is in the mix; the blend with the previous song gets shorter or longer by the same amount. |
| A song's **right edge** | End the song earlier or later. |
| An **effect** | Move the effect in time. |
| An effect's **right end** (the two little lines) | Make the effect longer or shorter. |

While you drag, a small box next to the pointer shows the new value (beats and seconds). **Click** a transition's badge to open it in the **Transition** tab.

**Nudge with the arrow keys.** Click something in the timeline, then press **←** or **→**:

- **A song** moves by one beat (**Shift**: a bar, four beats) against the song before it. ← starts it earlier, so the blend gets longer; → starts it later, so the blend gets shorter. The songs after it move along. The first song starts the mix, so it stays where it is.
- **An effect** moves by a quarter beat (**Shift**: a whole beat).

You can hold the key down. One **Undo** takes the whole move back.

Movements snap to beats.

### Song tab
- **Edit song info (cover, artist, title)…** (also the **Song info…** button under the list, a double-click on a song, or Edit → Edit song info, Ctrl+Shift+E): change the song's cover art, artist and title. The window starts with what the song has now, which is what the audio file's own tags say until you change it. **Choose picture…**, **No cover** or **Use the file's cover** set the cover; **Reset everything to the file's own information** goes back to the tags. **Find info online** looks the song up in Apple Music's and Deezer's catalogues (no account needed; only the artist and title in the boxes are sent) and lists the closest matches with their covers, album, year and length. Pick the right one, press **Use this** (or double-click it), check it, then **OK**. If nothing fits, shorten the title or fix the artist and look again. The change shows in the list, the cue sheet and track list, the live preview and the exported video's card, is saved in the session (a chosen picture is kept inside the `.lmm`), and can be undone. The Visualization Studio has the same dialog.
- **Starts at / Ends at**: type exact times, or pick a part from the list and press **Start here** / **End here**.
- **Back to the AI's choice**: resets the trim.
- Shows the song's tempo, the speed it plays at, and its key (and any pitch shift). A song you've beat-mapped shows its tempo to two decimals and *(beat-mapped by you)*.
- **Beat mapper…**: set the song's beats by hand (see below).
- **Lock this song (keep it as it is in a new mix)** (also **Edit → Lock song**, Ctrl+L): a locked song is left exactly as it is when you press **New mix** or **Generate mix**, or change the **Mix settings**: it keeps its place in the order, its start and end, its tempo and speed, its key shift and loudness, its effects (yours and the AI's), its visual, and the blends into it and out of it (their style and length, and their effects). The songs around it are mixed again as usual, and the ones next to it change speed during the blend to meet the locked song's tempo. A locked song shows a 🔒 on the timeline and *locked* in the song list. You can still edit it by hand; untick the box to let the AI change it again. Locks are saved with the mix.
- **Remove vocals**: plays the whole song without its singer, an instrumental. It's a setting of the song itself, separate from its effects (they still apply, and the **Effects at this transition** switch doesn't touch it), and it holds everywhere the song plays, its blends included. It works from the song's stems: a song that's already been split just has its vocal stem turned off, straight away. One that hasn't been split is offered for splitting when you tick the box (or later with **Split this song into stems…**); until it's split, it plays with its vocals and the Song tab says why. Needs the **-Stems** download. The song list and timeline mark the song *no vocals*. **New mix** keeps it on for that song. It can be undone, and it's saved with the mix.

### Beat mapper: set a song's beats by hand
The AI finds every song's tempo and where its beats fall, but now and then it gets one wrong: a swung song, a live drummer, a long ambient intro. The beat mapper lets you show it, the way ACID did. Open it with the **Beat mapper…** button in the Song tab, **Mix → Beat mapper…** or **Ctrl+B**; it opens on the selected song.

The window shows the song's waveform with **four lines**, each with a tab at the top: **Downbeat**, **2**, **3** and **4**. They start where the AI thinks the beats of the first bar are.

1. **Find a clear bar.** Scroll along (drag the background, Shift + wheel, or click the overview strip of the whole song) and zoom in with the mouse wheel. A bar with a strong kick drum is easiest.
2. **Drag the Downbeat tab** onto the start of the bar's first beat. The other three lines move with it.
3. **Drag tabs 2, 3 and 4** onto the next three beats. The lines always stay in order.
4. **Snap to beats in the music** (on by default) pulls a line onto the nearest drum hit as you let go. Hold **Alt** while dragging to place it freely.
5. The readout shows the tempo (to two decimals) and where the downbeat is, worked out from all four lines together, so one slightly-off line doesn't throw it.
6. **For exact tempo over a whole song, add a check line.** Four beats are close together, so a tiny error grows over a long song. **Add a check line**, set **bars after the downbeat** (say 64), click **Show it** and drag it onto the beat there. Lines 2-4 then follow from the check line, and the tempo comes out exact over the whole stretch.
7. **▶ Play with clicks** plays the song with a click on every beat (louder on each downbeat) so you can hear whether it lines up.
8. **Use this beat map** saves it. **Back to automatic** throws your map away and returns to the AI's grid; **Cancel** leaves things as they were.

The map is used everywhere the beats matter: lining songs up in blends, stem transitions, effects that snap to beats, the Mashup Studio and the AI's choices. It's saved with the song (next to it, and in the project's songs folder), so it's kept when you re-analyse the song or run deep analysis, and in every mix that uses it. Undo and redo work for it like any other edit.

### Transition tab (the blend after the selected song)
- **Style**: bass-swap blend, crossfade, cut with an effect, hard cut, one of the blends below, or a stem transition (see [Stems and stem transitions](#stems-and-stem-transitions)).
  - **Filter fade**: this song closes down to its bass while the next opens up from its treble.
  - **Echo out**: this song drops away early, leaving its echoes ringing over the next one coming in.
  - **Drop swap**: the next song builds quietly underneath (just its top end), then takes over in one go on the middle beat.
  - **Power down**: this song slows to a stop like a switched-off turntable, and the next one starts.

  The AI uses these now and then among its bass swaps and crossfades.

  Every style in the menu has a picture: **blue** is this song, **pink** is the next one, and thicker is louder. Stem transitions have four rows, from top to bottom: singer, music (guitars in a guitar swap), drums and bass. The other styles have two: treble and bass. A line moves through the picture of the one you point at.
- **Blend length**: in beats (4 beats = 1 bar).
- **Effects at this transition**: untick to turn off every effect around this blend, both the AI's and yours. They are only muted, so ticking it again brings them back.
- **Back to the AI's choice**.

### Order
Drag songs in the **Songs in the mix** list, or use the bold **up / down arrow** buttons under the list.

### Visual tab
Pick the visual for the selected song (used in video export). See [Making a video](#10-making-a-video).

- A song that is a **video file** shows **▶ This song's own video** unless you pick something else. Pick **✦ Let the app choose a visual** to give it a visual instead.
- The list starts with **✦ Let the app choose** (showing what it picked). Anything else in the list is your choice for this song: **New mix** and **Generate mix** keep it on the song (as they do its video clip, **Video offset** and **Video shape**), and only the songs left to the app get new visuals. Pick **✦ Let the app choose** to hand a song back to the app.
- **Use a video clip…** shows a video file of yours while this song plays.
- **Find a video on YouTube…** searches for the song's music video and downloads the one you pick. See [Finding a music video on YouTube](#finding-a-music-video-on-youtube).
- The picture shows the visual, or a frame a second into a video clip (or into the song's own video).
- **▶ Live preview** plays it: the visual moving on its own (no transitions, at a small size), or the clip running. **❚❚ Stop preview** stops it; it also stops when you leave the tab.

---

### Preview the video live

**Preview video** (Ctrl+Shift+P, in the toolbar and the Tools menu) opens a window that shows the visuals in real time, using the same drawing code as the exporter, so the blends and the cover/artist/title card match the final video. It follows the timeline: press **Play** (in either window) and it plays; drag the playhead and it scrubs. Press Play once so the mix is rendered, and music-reactive visuals then react to your sound. Changing a song's visual, the visual mode or the overlay updates the picture straight away. It's drawn at a reduced size to stay smooth; the export is full quality.

## 7. Effects

Open the **Effects** tab for the selected song. Use **Add at start** or **Add at end**, then adjust the effect's timing and settings. Select an effect in the list or click its block on the timeline. **Remove effect** deletes it.

The menu shows a picture of each effect, made by running it on a real piece of music: the shaded part is where the effect works. The top half is the left ear and the bottom half the right ear. Pink is bass, turquoise is treble.

| Effect | What it does | Main settings |
|---|---|---|
| **Echo** | Repeating echoes that fade away. | beats, feedback, level, damp |
| **Delay (ping-pong)** | Echoes that bounce left and right. | beats, feedback, level, damp |
| **Reverb** | A sense of space. | decay, level, damp |
| **Filter sweep** | Sweeps a low-pass or high-pass filter. | mode, start Hz, end Hz, q |
| **Flanger** | A swirling, jet-like sound. | rate, depth, base |
| **Backspin** | Rewinds like a record being pulled back, then stops. | speed |
| **Cut (crossfader chop)** | Chops the sound in time, like a DJ working the crossfader. | mode, division, duty, floor |
| **Stutter (beat repeat)** | Repeats a slice of the music, and can speed up into a roll. | beats, roll, level |
| **Tape stop (power down)** | Slows to a stop, the pitch falling with it, like a turntable switched off; silence after. | curve |
| **Bitcrusher (lo-fi)** | Fewer bits and a lower sample rate: crunchy old-sampler sound. | bits, rate Hz, mix |
| **Phaser** | Swirling, sweeping notches. | rate, depth, feedback, stages |
| **Reverse** | Plays that stretch backwards. | level |
| **Telephone / radio** | As if from a small speaker: only the middle frequencies, a bit overdriven. | low Hz, high Hz, drive |
| **Auto-pan** | Swings the sound left and right in time with the beat. | beats, depth |
| **Noise riser (whoosh)** | A rising white-noise sweep added on top, building into the next part. | level, start Hz, end Hz |

**Cut modes:** *gate* closes the sound completely on every slice; *bass_kill* removes the lows on closed slices; *highs_kill* removes the highs. **division** is the slice length in beats, and **duty** is how much of each slice stays open.

The AI picks effects too (you can turn that off in Generate mix). Its choices are normal effects: edit, move or delete them. Effects marked as yours are never replaced.

---

## 8. Saving, sharing and reopening

- **Save session** (Ctrl+S) saves the mix as a **project folder** named after it, so everything the mix needs is in one place. Choosing *Music/Sunday.lmm* makes:

| In *Music/Sunday/* | What it is |
|---|---|
| `Sunday.lmm` | The session: the mix, every edit, the video settings and the visuals you added |
| `songs/` | Copies of the mix's songs, with their saved analysis (so nothing is analysed again) |
| `stems/` | The stems split for its songs, and their deep analysis |
| `clips/` | Music videos you downloaded with **Find a video on YouTube…** |
| `exports/` | Where **Export audio**, **Export video** (disc images too), the cue sheet and **Export audio + video** save by default |
| `mashups/` | Where the Mashup Studio saves and exports by default while this project is open |

  If you pick a spot inside the mix's own folder, it's saved there. **Open session** (Ctrl+O) brings it back with every edit, and it finds its songs and stems inside the folder. **Back up or move the whole folder** (another drive, another computer, a friend) and it opens complete, even if the original songs have since moved or been deleted.
- **Songs** are copied in when you save, with a progress bar (**Cancel** stops the save and changes nothing). Songs you add later are copied in at the next save. If two different songs share a file name, the second one gets " (2)" added. The original files are left alone. To keep the project small instead, switch off **Settings → Copy songs into the project folder**. The session then refers to the songs where they are, as before.
- **Before a mix is saved**, its stems go into a working folder inside the app's data folder. Saving moves them into the project folder and deletes the working folder. If you close an unsaved mix that has stems, the app asks whether to save it first, because choosing **Discard** deletes those stems. Working folders left behind by a crash are cleaned up after two weeks.
- **Save session as…** from a saved project copies its stems, and the downloaded videos it uses, into the new project folder, so the original project keeps its own.
- **Icons.** Project folders get a folder icon of their own the first time you save or open them, and the app's files have theirs. See [File icons](#file-icons-and-double-clicking).
- A session saved by an earlier version opens as before. The next time you save it, it becomes a project folder (the old `.lmm` file is left where it was). Stems that earlier versions kept in one shared folder are still used, and they're copied into the project when you save.
- **To share a mix with a friend:** give them the whole project folder. It has the songs and the stems, so they can open it and play it straight away. (The `.lmm` file on its own works too, with a folder of the same songs: they open it, point the app at their folder if it asks, and get exactly your mix. Songs are found by their content, so renamed or moved files are fine.)
- **Settings → Clear the old stem cache…** deletes the stems that earlier versions kept in one shared folder, and shows how much space that frees. Saved projects keep their own copies. An older session that hasn't been saved since will split its songs again if it needs stems.
- Visuals you imported travel inside the session file.
- If songs can't be found, use **File → Find missing songs…** and choose the folder that has them.

---

## 9. Exporting audio and the cue sheet

**Export audio** (Ctrl+E) first asks which format you'd like and how good it should be, and shows about how big the file will be. Then you choose where to save it. It remembers your last choice, and the quality you use for each format.

| Smaller files | Quality | Good for |
|---|---|---|
| **MP3** | 320, 256, 192 or 128 kbps, or V0 (about 245 kbps, more where the music needs it) | Everything: it plays anywhere |
| **M4A (AAC)** | 320, 256, 192 or 128 kbps | Phones, cars, Apple devices. Sounds better than an MP3 of the same size |
| **OGG Vorbis** | About 320, 256, 192 or 128 kbps | Games, Linux, open formats |
| **Opus** | 256, 192, 128 or 96 kbps | The best sound for a very small file. Older players and cars may not know it |

| Full quality | Quality | Good for |
|---|---|---|
| **WAV** | 24-bit, 16-bit or 32-bit float | Any music program, burning CDs (16-bit), more editing (32-bit float) |
| **FLAC** | 24-bit or 16-bit | The same sound as WAV in a smaller file |
| **Apple Lossless** | 24-bit or 16-bit | The same, for Apple Music and iPhone |
| **AIFF** | 24-bit or 16-bit | DJ gear and Mac music programs |

**Export mix + video** asks the same for its audio file. So does **Export** in the Mashup Studio.

Long mixes are fine: the mix is saved straight into its file as it's made, a few seconds at a time, so a mix of several hours needs no more memory than a short one, and no disk space besides the file itself.

While it's being made, the file is called `name.part.flac` (or whichever ending it has); it gets its real name when it's finished. So if you cancel, or something goes wrong, the export you made earlier under that name is still there. If that one happens to be open in a player when the new one is finished, the new one is saved beside it as `name (2)`.

A WAV longer than about 6¾ hours is too big for the ordinary WAV format (4 GB), so it's saved as **RF64**, the WAV format for big files, which current audio software reads. An AIFF can't be that long at all: the app says so, and you can choose another format. The others have no such limit.

Along with the audio, a **.cue** file and a plain-text **track list** are saved next to it, with a track break where each song comes in. Use **Cue sheet** (bottom tab) to see the list, **Copy track list** to paste it somewhere, or **Save cue sheet…** to save it on its own.

### Making a real mixtape
**Make a real mixtape** (Ctrl+Shift+T) gets your mix ready to record onto cassettes. Choose the tape you have:

- **60 minutes:** 30 minutes on each side
- **90 minutes:** 45 minutes on each side

The app fills each side with as many whole songs as fit. **Where a side ends there's no transition:** the last song plays to its own end, and the next side starts with the next song from its beginning. The other transitions stay as you made them. If the mix is longer than one tape, it carries on on another, and the sides are called A, B, C, D and so on. The window shows which songs land on which side, and what the card and labels look like. You can change the name that's printed.

Then choose the audio format and a folder. The app makes a folder there with:

- **An audio file for each side**, such as `Friday Night Drive - Side A.wav`. Untick **Save the audio for each side too** if you only want the card and labels.
- **A J-card for each tape** (PNG): the mix's name on the spine and the cover, the track list on the inside, and the tape's number if there's more than one.
- **A label for each side** (PNG), one picture per file. The hole for the cassette's window is see-through.
- **A track list** as plain text.

**Recording:** play a side's file on your computer with the cassette deck recording. Let the tape run about 5 seconds first: the clear strip at the start doesn't record.

**Printing:** print at 100% ("actual size"), not "fit to page". Everything is 300 dpi. The card is 6.61 × 3.99 inches: cut along the solid marks and fold at the dashed ones. A label is 3.7 × 1.77 inches.

Good to know:

- A song that's longer than a whole side is faded out when the side ends. The window warns you.
- In a mix of short clips, a song at the end of a side keeps the clip's length.
- If you cut the end off a song by hand and it lands at the end of a side, it plays to its real end there.

---

## 10. Making a video

**Export video** (Ctrl+Shift+E) asks what you'd like to make of your mix:

| Choice | What you get |
|---|---|
| **Video file** | An **MP4** (H.264 video + AAC audio) to watch anywhere or upload |
| **DVD** | A disc image with a menu and a chapter for every song: see [Making a DVD or a Blu-ray](#making-a-dvd-or-a-blu-ray) |
| **Blu-ray** | The same, in high definition |

In all three, visuals blend into each other exactly as the music does, and the current song's **cover art, artist and title** appear in the lower-left corner. Titles in any language work, Korean, Japanese and Chinese included; the letters come from the fonts on your computer.

**Export mix + video** (Ctrl+Alt+E) saves the audio (with its cue sheet) and an MP4 together. The mix is rendered only once.

Settings are in the **Visuals** tab at the bottom:

| Visual mode | What it does |
|---|---|
| **Let the app choose** | Picks visuals to suit each song: calm ones for quiet songs, intense ones for loud songs. |
| **Random visual for each song** | A different random visual per song. It draws from the whole library and avoids recent repeats, so every visual gets a turn. |
| **I choose per song** | You pick each song's visual in the **Visual** tab. |
| **One visual for the whole video** | One visual throughout. |

- **Pick different random visuals** reshuffles the random choices.
- **The app picks from**: **Shadertoy, MilkDrop and the Jaguar VLM** (the default), **Shadertoy only**, **MilkDrop only** or **Jaguar CD VLM only**. This decides what "Let the app choose" and "Random" draw from. You can still give any song any visual by hand. See [MilkDrop visuals](#milkdrop-visuals) and [Jaguar CD VLM visuals](#jaguar-cd-vlm-visuals).
- **Size**: 854×480, 1280×720, 1920×1080 or 1080×1080 (square). **Frame rate**: 24, 30 or 60 fps.
- **Show cover art, artist and title** turns the lower-left card on or off for this video. See also [Settings](#13-settings).

### The render window

While an export runs, a window shows how far it is: a bar, the percentage and what's being done.

- **Sound:** a cassette winds from one reel to the other along with the work. When it's done, a marker writes the mix's name on its label.
- **Video, DVD and Blu-ray:** a video tape does the same. When it's done, it's rewound and put in a sleeve with the mix's name on the cover.
- **Export mix + video:** both tapes, the cassette first.

Your file is already saved when the last bit plays. **Skip** (or Esc) goes straight to the message that says where it is. Until then, **Cancel** (or Esc) stops the export.

### Videos bigger than 4 GB

A video file is kept under 4 GB, because many drives, players and websites can't take bigger ones. Before it renders a long video, the app tries out a few places in it to see how big it'll be (this takes up to half a minute). If it'll be too big for one file, you're told how many parts to expect, and you can go on or cancel.

The parts are called `My Mix - Part 1.mp4`, `My Mix - Part 2.mp4` and so on. Each one begins where a new song comes in, as the cue sheet marks it. (Only a single song that's too much for a whole file is cut in the middle.) If you'd rather have one file, choose a smaller **Size** and export again. **Export mix + video** and the Visualization Studio do the same; in the Studio, parts begin at your markers.

### Making a DVD or a Blu-ray

Choose **DVD** or **Blu-ray** in **Export video**. There are two screens.

**1. The menu.** Pick one of **50 menu styles** on the left. They're sorted into five groups (the list at the top jumps to a group):

- **Neon and retro**: Synthwave Sunset, Vaporwave Plaza, Neon City, Night Drive, Dead Mall, City Pop, Disco Ball, Club Lasers, Neon Sign, Millennium, Homepage '98, Arcade, Pocket Game, Hyperspace.
- **Tapes, records and machines**: Mixtape, 8-Track, Reel to Reel, Record Player, Compact Disc, Boombox, Hi-Fi, Night Radio, Jukebox, VHS Tape, TV Wall, Oscilloscope, Mainframe.
- **Places and moods**: Liminal, Pool Rooms, Rainy Window, Winter Cabin, Haunted, Northern Lights, Aquarium, Industrial, Lava Lamp, Dream Haze, Liquid Light.
- **Signs and print**: Movie Marquee, Departures, Art Deco, Comic Book, Punk Zine, Blueprint, Seventies, Minimal Dark, Minimal Light.
- **From your mix, or your own**: **Cover Wall** (the covers of your songs drifting past), **From the Mix** (one of the visuals) and **My Own Background** (a picture or a video of yours).

The big picture shows the menu as it'll be, moving. Try it: point and click, or click it and use the arrow keys and Enter.

- **Title**: the project's name, unless you write something else.
- **Show the artists' names**: before the titles in the list of songs.
- **Menu music**: a part of the mix (the app picks the biggest chorus, or choose a song), a music file of yours, or none.
- For the last group you also choose the **Lettering** (20 kinds) and the **Colour** of the chosen song, and for your own background or a visual, how much to **Darken** it so the words stand out.

**2. The disc image.** Choose the folder (your project's `exports` folder, unless you change it), the name (the project's name) and the size of the disc, then click **Create Disc**. The screen tells you how good the picture will be and how full the disc:

| Disc | Very good picture up to about | Good | Fair (a little soft) |
|---|---|---|---|
| **DVD 4.7 GB** | 1½ hours | 2¼ hours | 4 hours |
| **DVD 8.5 GB** (dual layer) | 2½ hours | 4¼ hours | 7¼ hours |
| **Blu-ray 25 GB** | 3½ hours | 7 hours | 10 hours |
| **Blu-ray 50 GB** (dual layer) | 7 hours | 14 hours | 20 hours |

Longer mixes still fit (a 4.7 GB DVD holds up to 8 hours), with a softer picture, like a video tape.

- **TV system** (DVD): **NTSC** for the Americas and Japan, **PAL** for Europe, Australia and most of Asia and Africa.
- **Picture** (Blu-ray): Full HD at 30 or 24 pictures a second, or HD at 60, which is the smoothest.

**What's on the disc.** The main menu has **Play All** and **Song Select**. Song Select lists every song in the mix, on several pages if need be, and playing one starts the mix from there. Titles are always shown in full: when the artist and title don't fit side by side, the title goes on a line below the artist, and a longer one continues on as many lines as it needs, set in a little. The highlight covers all of a song's lines. (Only on a Blu-ray with many hundreds of songs are titles shortened, because players can't hold that many pictures; the app tells you when that happens.) The **chapters are the cue points of your cue sheet**, so the player's Next and Previous keys go from song to song. The menu key brings the menu back at any time.

**Burning it.** The app makes one `.iso` file. Burn it with any program that burns disc images: look for *Burn disc image* or *Write image*, not a data disc. On Windows, right-click the file and choose **Burn disc image**. To try it first, open the `.iso` in a player such as VLC. If you aren't sure about your player, burn a rewritable disc first: players differ in which blank discs they read.

Making a disc needs free space for the image and, while it's being made, for the mix's sound (about 1 GB an hour).

### Video files in a mix

Add video files (mp4, mkv, mov, webm, avi, m4v) like any song. Their sound is mixed and beat-matched as usual (and split into stems: the app takes the sound out for the stem engine), and **in the exported video the file's own picture is shown instead of a visual**, following the same tempo changes as the sound. Songs that are plain audio keep getting visuals, so you can mix both kinds. This is the default for every video file, whichever way the visuals of the other songs are chosen. In the **Visuals** tab, **Video songs show their own video** turns it off for the whole mix, and **Own video for every video song** (there when some of them show something else) switches them all back. In the **Visual** tab, the list of a video song starts with **▶ This song's own video**: pick any visual, or **✦ Let the app choose a visual**, to show that instead of the video, and pick **▶ This song's own video** to switch back (this also works for one song when it's off for the mix). A clip you chose with **Use a video clip…** is remembered the same way (**▶ Video clip: …**), so you can try a visual and go back. In the **Visual** tab, **Use a video clip…** shows any video file (looped) while a song plays. The clip plays at the song's speed in the mix and from the song's own place in time (a clip at 1:00 when the song is at 1:00), the way a video song's own picture does, so a music video of the song stays in sync with it even when the mix speeds it up or slows it down.

#### Finding a music video on YouTube

Select a song and press **Find a video on YouTube…** on its **Visual** tab.

1. The app searches for the song's **artist**, **title** and "music video". Change the words and press **Search** to look for something else, or paste the link of a video.
2. Each result shows its picture, title, channel, length and views. It also says when a video is as long as the song, which usually means that it has no extra intro. **Watch on YouTube** opens it in your web browser.
3. Press **Use this video** (or double-click it). It's downloaded in up to 1080p into the `clips` folder of the project, set as the song's visual, and lined up with the song by its sound.

**The first time**, press **Get the tools**. Searching needs two free programs, **yt-dlp** and **Deno** (about 65 MB). They come from their own GitHub pages, are checked against the checksums published there, and are kept in the app's data folder. When YouTube changes and a search or download stops working, the app looks for a newer yt-dlp by itself and tries again.

- A mix that hasn't been saved keeps its videos in its working folder. Saving moves them into the project.
- Some videos can't be downloaded: age-restricted, private or members-only ones, and ones that aren't available in your country.
- Now and then YouTube asks for proof that you're not a robot. The app can't answer that. It usually passes after a while.
- Music videos belong to their makers. Posting a mix that uses them online can get it blocked.

**Video offset: getting a clip in time.** Many music videos have an intro that the song file doesn't, so the picture runs late. When a song shows a clip, its **Visual** tab has:

- **Line up by sound**: compares the clip's sound with the song and sets the offset where they match. This also happens by itself when you pick a clip with **Use a video clip…**. If the sounds don't match (a silent clip, a live version, a VJ loop), the offset stays as it was.
- **Line up all clips**: the same for every clip in the mix that has no offset yet. Ones you've already set aren't touched.
- **Video offset**: when the clip starts, compared with the song, in seconds. **Minus** starts it earlier (skipping an intro); **plus** starts it later. Type a number, or use the **−1 s**, **−0.1**, **+0.1** and **+1 s** buttons. Keep **Preview video** open and playing while you do: the picture moves straight away.
- **Reset**: the clip starts together with the song again.

If the clip starts later than the song, or ends before it, it repeats to fill the gap. The offset is saved in the project, stays on the song through a new mix, and can be undone. Picking another clip starts from zero. A song that shows its **own** video has no offset: its picture and sound are always together.

**Videos of another shape.** A video file that isn't the shape of your video (a phone video filmed upright, a square one, an old 4:3 TV recording, an ultra-wide 21:9 film) can be shown two ways:

- **Blurred background** (the default): the whole video, in the middle of the picture, over a zoomed-in, blurred copy of itself that fills the rest of the frame, the way phones and TV news show them. An ultra-wide video gets the blurred copy above and below it.
- **Fill the frame**: zoomed in until it fills the picture, the parts that don't fit cut off.

Choose the default for the whole video under **Videos of another shape** in the Video settings (in the Visualization Studio too), and for one song in its **Visual tab** (**Video shape**, shown when the song has a clip or is a video) or, in the Studio, under the clip's settings (**Shape**). **Same as the whole video** follows the default. It applies to clips and video songs, in the Visual tab, the preview and the exported video. A video already the right shape just fills the picture either way, and a phone video stored on its side with a note to turn it is turned upright first.

### Video transitions

The **Video transitions** tab chooses how the picture changes at each song change. The menu shows a picture of each one, and it plays when you point at it. There are 20:

- **Classic (12):** crossfade, dip to black, dip to white, wipe, push / slide, circle iris, clock wipe, zoom through, noise dissolve, pixelate, blinds, swirl.
- **♪ Rhythm (8):** beat zoom, beat flash, beat shake + RGB split, glitch slices, bass ripple, beat strobe, beat mosaic, kick spin. These measure the kick and bass of your music at every frame and pulse with it.
- **🎲 Random** (all 20, classic only, or rhythm only) picks a different one at every change.

Every transition has the same controls (the ones that don't apply to the chosen transition are greyed out):

| Control | What it does |
|---|---|
| **Length** | Seconds the transition takes. *Automatic* follows the audio blend (mixes) or the *Visual blend* setting (studio). |
| **Angle** | Direction of wipes, pushes and blinds; start angle of the clock wipe. |
| **Softness** | How soft the edge of a wipe, iris, clock wipe or dissolve is. |
| **Intensity** | Strength: zoom amount, pixel size, swirl, shake, glitch, flash. |
| **Beat sensitivity** | How strongly the ♪ transitions react to the music (0 = ignore it). |
| **Easing** | Smooth, linear, ease in or ease out. |

The left side sets the **default for every song change**. Select a song and use the right side to give **its own transition** different settings (untick *Use the default transition*). Watch it live in **Preview video**.

Video export needs a graphics card or driver with **OpenGL 3.3**. Rendering takes longer than the length of the mix on slower computers, and you can cancel at any time.

---

## 11. Shader library: managing visuals

There are three kinds of visuals: *Shadertoy* shaders (small programs that draw animated pictures), *MilkDrop* presets (the classic music visualizer, see [MilkDrop visuals](#milkdrop-visuals)) and the *Jaguar CD VLM*'s 90 effects (see [Jaguar CD VLM visuals](#jaguar-cd-vlm-visuals)). MilkDrop presets are marked **◈ MilkDrop** and VLM effects **◆ Jaguar CD** in every visual list. Eight Shadertoy visuals are built in. You can add more from [shadertoy.com](https://www.shadertoy.com). They are saved on your computer and work offline afterwards. Music-reactive shaders react to your mix.

Open the **Shader library** tab (bottom of the main window, or inside the Visualization Studio).

- **List**: every visual with a thumbnail (drawn the first time it's seen, then kept). **Show** above it picks **All visuals**, only **Shadertoy**, only **MilkDrop** or only **Jaguar CD VLM**.
- **Add MilkDrop…** opens the MilkDrop browser (also in the **Visuals** tab).
- **Live preview**: the selected visual animates on the right. Use **Pause** and **Restart**.
- **Name**: rename your own visuals (built-ins can't be renamed).
- **Suits**: calm, medium or intense. "Let the app choose" uses this.
- **View/Edit Code**: see and change a saved shader: the code of every pass and what feeds each iChannel. **Save changes** checks that it compiles; if it doesn't, your old version is kept. Built-in visuals are view-only.
- **Import ZIP / files…** adds shaders from files, many at once (see *Importing shader files* below). You can also drop the files on the Shader library.
- **Back up all…** saves every visual you added (with their textures and clips) into one `.lmmshaders` file. **Import backup…** adds them back (ones you already have are skipped).
- **Export…**: save a visual as a file to back it up or share it.
- **Remove**: delete one of your own visuals. On a built-in visual it removes it from the library: it isn't listed or picked for mixes any more (a mix that already uses it keeps it).
- **Built-in ▾**: remove all the built-in Shadertoy-style visuals, all the built-in MilkDrop presets, all the Jaguar CD VLM effects, or every built-in visual at once; **Bring back the built-in visuals** restores everything you removed.
- **Use for the whole video**: sets the video to one visual.

### Shader Remix Studio: make a visual react to the music

Many Shadertoy visuals just animate and ignore your music. The list says **static** for those and **♪ reacts to music** for the ones that listen. Select any visual and click **♪ Remix…** (also in the studio's Shader library) to open the **Shader Remix Studio**.

- Two pictures play side by side: the **Original** and your **Remix**, both fed by a made-up beat loop (or silence, to compare).
- Tick the effects you want: **Beat zoom**, **Flash**, **Colour shift**, **Shake**, **RGB split**, **Wobble**, **Kaleidoscope**, **Time push** (the visual's own animation speeds up and jumps with the music) and **Contrast pump**. For each, set the **Amount** and which part of the music drives it: **Bass (kick)**, **Mids**, **Treble (hats)** or the **Whole sound**.
- **Start from a preset…** (Gentle, Club, Wild) sets a good starting point; **Strength** scales everything (turn it up for quiet music).
- **Save as new visual** adds the remix to your library (the original is untouched), **♪ reacts to music**, and it can be used anywhere a visual can. Open a remix again and use **Update this remix** to re-tune it. Remixing a remix starts again from the original code. Editing a remix's code by hand turns it into an ordinary visual.
- Remixes work with multi-pass shaders too (they use a free input for the music); if all four inputs of the Image pass are taken, it says so. They also travel with sessions and backups.

### Adding a visual: **Add from Shadertoy…**

Shadertoy has no download button, so there are three ways in:

**Paste code.** For a simple shader: open it on Shadertoy, copy the code from the editor, and paste it. (Shadertoy JSON also works.)

**Multi-pass.** For shaders with extra tabs (**Common**, **Buffer A**, **Buffer B**, **Buffer C**, **Buffer D**, **Image**):
1. Open the **Multi-pass** tab.
2. Paste each tab's code into the matching tab. Fill in only the tabs the shader has; **Image** is required.
3. For each Buffer and the Image, set what **iChannel0–3** read. Copy this from the small boxes under each tab on Shadertoy: **Music** for audio, **Buffer A–D** for buffers (a buffer reading its own name is a feedback loop), or **Nothing / noise**.
4. Click **Add visual**.

**From a link.** Paste the shader's web address (like `https://www.shadertoy.com/view/XXXXXX`). It's downloaded complete, with all of its passes. **No account or API key is needed.** An API key box is there only as a fallback. This needs internet just for the download. If a shader's author has blocked outside access, use the paste or multi-pass tabs instead.

### Importing shader files: **Import ZIP / files…**

Quicker than pasting, and good for many shaders at once. Click **Import ZIP / files…** in the Shader library (or drag the files onto it) and pick any number of:

- **ZIPs downloaded from Shadertoy.** Shadertoy itself has no download button, but the free **Shadertoy browser extension** (for Chrome and Firefox, by patuwwy) adds an **Export ZIP** button under every shader. Its ZIP holds the shader (as JSON, with all its passes) and a readme. Import it as it is: no need to unzip.
- **Any ZIP of shaders**: one that holds several Shadertoy `.json` files, `.milk` presets or `.glsl` code all comes in, in one go. **Textures and video clips inside the ZIP** are kept with the shader that uses them. Anything else (readmes, notes, Mac `__MACOSX` folders) is skipped.
- **Shadertoy JSON** (`.json`): one shader, or a whole profile (the extension can download all of a user's shaders as one file).
- **MilkDrop presets** (`.milk`) and **shader code** (`.glsl`, `.frag`).

Each shader is named as it is on Shadertoy, with its author and a link back to its page. A shader you already have isn't added twice. Textures it needs that weren't in the ZIP are downloaded as described below. Anything that can't be used (a broken file, a shader with no Image pass) is listed afterwards, and the rest still comes in.

**Shaders that need files.** When a Shadertoy shader uses textures or video clips, the app tries to download them straight away and saves them **with the shader**: such a shader gets its own folder, `shaders/<shader name>/`, holding its `.json` and its files (shaders that need nothing stay as single files in `shaders`). If a file can't be downloaded (no internet, or Shadertoy refused), the app tells you which files are missing, the link to get each one, and the folder to put it in. The same steps are saved in that folder as `HOW-TO-ADD-MISSING-FILES.txt`. Save the file there under the exact name shown, then click **Download missing files** (or just reopen the shader). **Open its folder** opens it for you.

Textures and video clips: a channel can be set to **Texture image…** or **Video clip…**, which opens a file browser. For shaders you download or import, the app finds the textures and clips the code uses and shows exactly those on the right channel; if a file isn't on your computer yet, it says so and the **…** button next to the channel lets you pick it. A shader's own *sound* tab is ignored: the video always uses your mix's audio. A shader's music input can be on any channel (iChannel0–3) and reacts to the mix.

**Shadertoy features the app runs, as the website does:**

- **Buffer A–D** tabs (they keep their pictures from frame to frame), the **Common** tab, and the **keyboard** and **mouse** (played for you, in time with the music: see below). In the editor's own export (and the browser extension's ZIP) a buffer read by another tab is listed as a picture called buffer00.png; the app knows it's the buffer and doesn't ask for that file. Shaders imported by earlier versions that asked for such files are put right automatically.
- **Volume** tabs (mainVolume: a 3D texture the other tabs read, 64 × 64 × 64) and **Cube** tabs (mainCubemap: a cubemap, 256 pixels a face).
- Shadertoy's **3D noise textures**, and **cubemap** textures (their six pictures, when you add them; until then a plain sky).
- Each input's **filter** (nearest, linear, mipmap), **wrap** (clamp, repeat) and **vflip**, as set on Shadertoy.
- Code the website's browser accepts but some graphics drivers trip on: a macro called with a negative number (Mesa, on Linux and the Steam Deck, read `x--1.0` as a decrement), a shader with its own version of a built-in function such as `mix()`, characters such as an em dash in a comment, and drivers that won't take the usual version line. The app smooths all of these out before compiling.
- Webcam input can't work offline and is replaced with noise.

### Visuals that follow the song

**Mouse and keyboard, played for you.** A visual made to be steered (a game, a racer, a camera you drag round) would stand still in a video, with nobody at the controls. So the app plays them, in time with the music:

- **The mouse**: the button is held down from the middle of the picture and the pointer glides round a figure of eight that takes four bars, wider when the music is louder, with a little kick on every beat and a bigger one at a drop. A new section turns the figure.
- **The keyboard** (the arrow keys and W A S D together, so either works): forward all the time, except in a break; left and right in turn on the beat (every other bar in quiet parts, every bar when it's loud); **space** on the first beat of every bar of a chorus and through a drop; **shift** in the loudest bars; back (down / S) at the end of each bar of the outro.

It's the same in the preview, the Visual tab and the video. **Settings → Play the mouse and keys for visuals that need them** turns it off (they then stay still, as on Shadertoy before you touch anything).

**The song, for shader writers.** Every Shadertoy visual can also read what the music is doing. Use these names in your code (no need to declare them; a visual only gets the ones it uses, so ordinary Shadertoy code is unaffected):

| Name | What it is |
|---|---|
| `float iBpm` | The tempo you hear now (the song's tempo times the speed it plays at in the mix) |
| `float iBeat` | Beats since the song's first downbeat. `fract(iBeat)` is where you are in the beat (0 on the beat) |
| `float iBar` | Bars since the first downbeat (4 beats a bar). `mod(iBeat, 4.0)` is the beat within the bar |
| `float iSongTime` | Seconds into the song (its own time, not the mix's) |
| `float iSongLength` | The song's length in seconds |
| `float iSongProgress` | 0 at the start of the song, 1 at its end |
| `int iSection` | 0 intro, 1 verse, 2 chorus, 3 bridge, 4 break, 5 outro |
| `float iSectionProgress` | 0 to 1 through the current section |
| `float iEnergy` | How loud and busy this bar is, 0 to 1 |
| `float iDrop` | 1 at a drop (a big chorus after something quieter), fading to 0 over four beats |
| `int iSongIndex` | Which song of the mix this is (0 = the first) |
| `float iSongBpm` | The song's own tempo. Unlike `iBpm` it stays the same all through the song, whatever speed the mix plays it at |
| `float iFirstBeat` | When the song's first downbeat is, in `iSongTime` seconds |
| `float iDropTimes[8]` | When the song's drops are, in `iSongTime` seconds, in order; -1 for unused places. For visuals that have to see a drop coming |

`LAZY_MIXTAPE_MAKER` is defined here and not on shadertoy.com, so with `#ifdef LAZY_MIXTAPE_MAKER` one piece of code can run in both places. For beats that have to line up over a whole song, use `iSongTime` with `iSongBpm` and `iFirstBeat`.

They follow the song under each visual: during a blend, the outgoing visual hears the outgoing song and the incoming one the incoming song; in **One visual for the whole video** they follow whichever song is playing. A beat-mapped song gives the exact beats. In the Visualization Studio, and for thumbnails, the visuals get a steady beat at the project's tempo. A small example that flashes on the beat and changes colour with the section:

```glsl
void mainImage(out vec4 c, in vec2 p) {
    vec3 cols[6] = vec3[6](vec3(.2,.3,.8), vec3(.2,.7,.9), vec3(1.,.3,.6),
                           vec3(.6,.3,1.), vec3(.1,.1,.2), vec3(.9,.6,.2));
    vec3 col = cols[clamp(iSection, 0, 5)] * (0.25 + 0.75 * iEnergy);
    col += pow(1.0 - fract(iBeat), 4.0) * 0.4 + iDrop * 0.4;
    c = vec4(col, 1.0);
}
```

---

## 12. Visualization Studio

Already have a mixtape (made in another program, or by a DJ)? The studio makes a video for any audio file. Open it from **Tools → Visualization Studio** (Ctrl+Shift+V) or the toolbar.

### Steps
1. **Open audio** (Ctrl+O): choose an mp3, wav, flac, m4a or a video file. The waveform appears, and the file's tags give the first marker. If a `.cue` file with the same name sits next to the audio, the app offers to use it.
2. **Mark where the songs change.** Choose any of:
   - **Import cue sheet** (Ctrl+I): a `.cue` file, or a plain text list with a time at the start of each line, such as `12:34  Artist - Title` or `[1:02:03] Artist – Title`. The track list this app writes works too.
   - **Add markers by hand:** double-click the waveform, right-click it, press **M** at the playhead, or use **Add marker here**.
3. **Edit the markers.** Click a marker (in the list or the timeline) to edit it under **Selected song**: start time, artist, title, cover image, and visual. **Edit song info (cover, artist, title)…** opens the same dialog as the mix window (the first song starts with the audio file's own tags and cover; **Reset** goes back to them). Drag a marker on the timeline to move it. Right-click a marker (or press Delete) to remove it.
4. **Choose the visuals** under **Video**:
   - **Let the app choose**: matched to how loud each song is.
   - **Random visual for each song**.
   - **I choose a visual for each song**: set it in each marker's **Visual** box.
   - **One visual for the whole video**.
5. **Preview**: press Play. The video preview follows the music live.
6. **Export video** (Ctrl+E): saves an MP4 with your original audio as the soundtrack.

### The timeline
Click to move the playhead. The red line is the playhead; coloured flags are the song markers. Zoom with **−**, **+**, **Fit**.

### Putting a video on the timeline
Instead of a visual, a song's section can show a video of your own. Select a marker, then under **Video on this song** click **Import video…**.
- **Line up by sound**: the app compares the video's sound with the music of that section and moves the video to its best-guess position. It works best when the clip was cut from the same music at normal speed. If the match is weak it says so; if the video has no sound it can't try. Click the button again any time.
- **Adjust by hand**: drag the video's bar in the **video lane** under the waveform, or type its start time. The **−1 s / −100 ms / −10 ms / −1 ms** and **+** buttons nudge it in milliseconds. Play to check it against the music.
- **Speed**: change the playback speed (0.25x to 4x, with nudge buttons and a reset to 1x).
- **This clip is a loop: repeat it for the whole song**: tick this for a clip made to loop (a short VJ loop, a spinning logo). It plays round and round, with no gap at the loop point, for as long as that song lasts, and keeps playing through the cross-fade into the next song and out of the previous one, so it mixes in and out like the visuals do. On the video lane its bar is marked **⟳** and reaches into the blends on either side. Untick it and the clip plays once and its last frame stays until the song ends. The same loop on several songs works too.
- The video's own sound is **never** used: it is muted, and the exported soundtrack is only your audio.
- **Visual or video:** the song's **Visual** list starts with **▶ Video: name** (and **▶ The file's own video** when you opened a video file). Pick any visual to show that instead; the video stays on the song (it isn't drawn on the video lane while a visual is chosen) and **▶ Video** switches back to it. **Remove** (under “Video on this song”) deletes it. Everything else (transitions, cards, undo/redo, saving in the `.lmv`) works as before.

### Video settings
**Project settings…** (Edit menu, toolbar, Ctrl+Shift+G) gathers them in one window: how the visuals are chosen, size, frame rate, quality, blend, the cover card, using the file's own video, and the default transition. They are also in the side panel.

- **Visual blend**: how many seconds the visuals take to blend at each song change (the *Length* of a transition set to Automatic).
- **Default transition between songs**: one of the 20 transitions with all its controls (see [Video transitions](#video-transitions)). Select a song to give *its* transition different settings under **Transition into this song**.
- **Video files**: if the file you opened is a video, its own picture is shown, in sync with its sound (**Use the file's own video as the picture** turns it off). Pick a visual for a song to replace it, or **Video clip…** to show another video file (looped) for that song.
- **The app picks from**: Shadertoy, MilkDrop and the Jaguar VLM, or just one of them.
- **Size**, **Frame rate**, **Pick different random visuals**.
- **Show cover art, artist and title** (lower left) can be turned off for this project. Each marker can have its own cover image; markers without one get a plain coloured tile with the song's initial.
- Before the first marker, the video shows the audio file's own title.

### Projects
**Save project** (Ctrl+S) writes a `.lmv` file that keeps your markers, visuals and settings (imported visuals travel inside). **Open project** (Ctrl+Shift+O) brings it back; if the audio moved, point the app at its folder. **Save cue sheet…** exports your markers as a `.cue` file. Undo/redo work for all edits.

Files of any length work: the sound is read from the disk as the video needs it, not loaded whole.

---

## 13. Settings

**Settings → Play the mouse and keys for visuals that need them**: on by default. See [Visuals that follow the song](#visuals-that-follow-the-song).

**Settings → Split into 6 stems (guitar and piano apart)**: songs are split into six stems instead of four. See [Stems and stem transitions](#stems-and-stem-transitions).

**Settings → App icons on its files and project folders**: on by default. See below.

#### File icons and double-clicking

The app's own files have their own icons, and double-clicking one opens it in the app:

| File | What it is | Double-clicking it |
|---|---|---|
| `.lmm` | A mix | Opens the mix |
| `.lmv` | A Visualization Studio project | Opens it in the studio |
| `.lmmash` | A mashup | Opens it in the Mashup Studio |
| `.lmmshaders` | A backup of your visuals | Adds the visuals in it to your library |
| `.lmmanalysis` | What the app worked out about a song | Adds the song beside it to the mix |

- If the app is open already, the file opens in that window (you're asked to save first if you have unsaved changes). If that window is busy rendering, a second one opens.
- The Windows installer sets this up. A copy that you unzipped does it when it starts, so if you move it to another folder, start it once from there. It's only done for your user account, and music, video and playlist files are left alone.
- On Linux this also puts the app in your applications menu.
- The folder icon is a small hidden file inside the project folder, so it stays when you move the project. Folders with the icon of version 7.7 or older get the new one when you open or save the project (on macOS they keep the old one). A folder that you gave an icon yourself keeps it.
- Switching the setting off takes the file icons back. Folders that have an icon keep it.
- If Windows still opens one of these files with another program, right-click it and choose **Open with → Choose another app → Lazy Mixtape Maker → Always**.

**Settings → Show cover art, artist and title on videos** is the master switch for the lower-left card.

- It is **on by default**.
- Turn it **off** and no video shows the card: not mix videos, not the studio, not the command line. Each video also has its own checkbox, which only matters while the master switch is on.

---

## 14. Keyboard shortcuts

**Main window**

| Keys | Action |
|---|---|
| Ctrl+N / Ctrl+O / Ctrl+S / Ctrl+Shift+S | New / Open / Save / Save as |
| Ctrl+I / Ctrl+Shift+I | Add songs / Add folder |
| Ctrl+Shift+E | Edit song info (cover, artist, title) |
| Ctrl+L | Lock / unlock the selected song |
| Ctrl+G | Generate mix |
| Ctrl+B | Beat mapper (for the selected song) |
| Ctrl+Shift+N | New mix (from every song you've added) |
| Ctrl+Shift+G | Project settings (mix window and Visualization Studio) |
| Space | Play / pause |
| Ctrl+E / Ctrl+Shift+E / Ctrl+Alt+E | Export audio / Export video / Export both |
| Ctrl+Shift+T | Make a real mixtape |
| Ctrl+Z / Ctrl+Shift+Z | Undo / Redo |
| Delete | Remove the selected song |
| Ctrl+Shift+V | Visualization Studio |
| Ctrl+Shift+M | Mashup Studio |
| Ctrl+Q | Quit |

**Visualization Studio**

| Keys | Action |
|---|---|
| Ctrl+O / Ctrl+Shift+O | Open audio / Open project |
| Ctrl+S / Ctrl+Shift+S | Save project / Save as |
| Ctrl+I | Import cue sheet |
| Ctrl+E | Export video |
| Space | Play / pause |
| M | Add a marker at the playhead |
| Delete | Remove the selected marker |
| Ctrl+Z / Ctrl+Shift+Z | Undo / Redo |
| Ctrl+W | Close the studio |

**Mashup Studio**

| Keys | Action |
|---|---|
| Ctrl+N / Ctrl+O / Ctrl+S | New / Open / Save mashup |
| Space | Play / pause |
| Ctrl+E | Export |
| Delete | Delete the selected clip |
| Shift while dragging | Don't snap |
| Ctrl + mouse wheel | Zoom |
| Ctrl+Z / Ctrl+Shift+Z | Undo / Redo |

---

## 15. Command line

The same program works from a terminal (`lmm` below stands for the app's program name):

```
lmm mix songs/ -o mix.flac --session mix.lmm       analyse, mix and write a cue sheet
lmm mix songs/ -o clips.mp3 --mode clips            short highlight clips
lmm mix songs/ -o mix.m4a --quality 192             any format: .wav .flac .aiff .mp3 .m4a .ogg .opus (--quality alac: lossless .m4a)
lmm show mix.lmm                                    print tracklist, transitions, effects
lmm render mix.lmm -o again.wav --library "D:/Music"
lmm tape mix.lmm -o tapes/ --minutes 60             the audio of each side of a real cassette, a J-card and labels
lmm video mix.lmm -o mix.mp4 --mode random          add --no-overlay to hide the card
lmm disc mix.lmm -o mix.iso --menu cassette          a DVD (add --kind bluray for a Blu-ray)
lmm disc --list-menus                               the menu styles
lmm studio mixtape.mp3 --cue mix.cue -o mix.mp4 --mode random
lmm config --overlay off                            turn the lower-left card off everywhere
```

Useful options: `--overlap-bars` (longest blend), `--tempo-mode`, `--no-effects`, `--keep-order`, `--visual NAME`, `--blend SECONDS`, `--save-project x.lmv`. Run any command with `--help` for the full list.

---

## 16. Tips and troubleshooting

**How good is the analysis?** It uses signal processing, not a neural network, so it works fully offline. It does best on beat-driven music with a steady tempo. Key detection on dense or atonal music, and the part labels, are best-effort guesses; you can always fix the result by hand.

**Two songs didn't blend smoothly.** Songs more than about 25% apart in tempo (after trying half and double time) can't be beat-matched, so the app uses a cut with an effect. You can raise **Biggest tempo change** in Generate mix, or choose a different order.

**A blend is too long or short.** Change **Blend length** in the Transition tab, drag the song, or lower **Longest blend** in Generate mix.

**I want fewer effects.** Untick **Let the AI add effects** in Generate mix, or untick **Effects at this transition** on one blend.

**"File not found" on a song.** Use **File → Find missing songs…** and choose the folder that has your copy.

**Video export says OpenGL isn't available.** Video needs OpenGL 3.3. Update your graphics drivers (on a virtual machine or remote desktop, it may not be available). Audio features work without it.

**My player doesn't show the disc.** Make sure it was burned as an image: the disc should hold a `VIDEO_TS` folder (DVD) or a `BDMV` folder (Blu-ray), not an `.iso` file. If VLC plays the `.iso` but your player doesn't like the disc, try another brand of blank disc, a slower burning speed, or for a DVD the other TV system.

**A visual looks different from Shadertoy.** Some shaders use inputs that can't work offline (webcam, cube maps, 3D textures). They are replaced with noise, and the app shows a warning on that visual. Shaders that use a texture or video need that file: open **View/Edit Code** and pick it.

**A video doesn't react to the music.** Open the shader in **View/Edit Code** and check that one iChannel is set to **Music (audio)**; shaders pasted as plain code use the music on iChannel0.

**No sound from Play.** The preview needs an audio output device. Exporting still works without one.

**Is something slowing the app down?** The heaviest thing it does is drawing visuals. Live previews stop when you can't see them (another tab, a minimised window), a heavy visual's preview runs at fewer frames per second so that everything else stays smooth, and a video export lets other programs go first. If previews misbehave with your graphics driver, start the app with the environment variable `LMM_GL_PLAIN=1`: it then uses the graphics card in the plainest way.

**Where is my data kept?** Imported visuals are saved in a folder called `shaders` inside the app's data folder (a shader that needs textures or clips gets its own sub-folder there, with its files) (an older `visuals` folder is renamed automatically). Preferences are stored in the app's data folder for your account on your computer. Sessions (`.lmm`) are saved in a project folder wherever you choose, with their stems. Visualization Studio projects (`.lmv`) are saved wherever you choose. An unsaved mix's stems sit in a working folder under `projects` in the app's data folder until it's saved.


## Troubleshooting: "OpenGL not available" (Linux and Steam Deck)

The visuals need OpenGL 3.3. The app tries the normal route, then EGL (also with the "surfaceless" and "gbm" platforms), X11, and finally Mesa's software renderer, which works almost anywhere but is slow. If none works, the message lists what each route said. To try one route first, start the app from a terminal with, for example, `LMM_GL_BACKEND=egl-surfaceless ./LazyMixtapeMaker` (other names: `egl`, `egl-gbm`, `x11`, `software`). On SteamOS use Desktop Mode. If it still fails, send the message shown so the right route can be added.

## About, donations and updates

**Help > About Lazy Mixtape Maker…** shows who made the program (*Coded by Claude & Emmanuel Hoachlander*), the open-source software it is built on with each one's licence, and a **Donate with PayPal** button. If you enjoy the program, please consider a donation; it goes to section9agent@hotmail.com. Lazy Mixtape Maker itself is free software under the GNU GPL v3.

**Updates.** The app can look at the project's GitHub releases and install the newest version for you:

- **Help > Check for updates…** checks right now.
- **Help > Check for updates automatically** (also a checkbox in the About window) is on by default. It looks a few seconds after the app starts, at most every six hours. **Untick it to turn updating off completely**: the app then never contacts GitHub on its own.
- When a newer version exists you are asked: **Install and restart** (downloads and unpacks the build for your system, closes the app, puts the new version in its place and starts it), **Later**, or **Skip this version**. You are asked to save first if you have unsaved changes. Your settings, saved visuals and sessions are not touched. On Windows a small window shows the progress; if something goes wrong there, your old version is kept.
- **Windows, version 7.5 and older:** the updater in those versions stops at a black window and never finishes. Close that window and install the new version once from the releases page; from 7.5.1 on it works
- Only releases that have been *published* count (drafts are invisible). Everything goes over HTTPS to github.com only.
- A copy run from source (`python -m lazy_mixtape_maker`) never checks on its own, and where the app folder isn't writable the button opens the download page instead.

In **Edit code** (Visuals tab or Shader Manager) the **Name** box at the top lets you rename a visual you added at the same time as you change its code; renaming alone saves instantly.


## Stems and stem transitions

The app can split a song into four **stems** (drums, bass, vocals and everything else) and use them for transitions that an ordinary blend can't do. With **Settings > Split into 6 stems** it splits songs into six instead: the guitar and the piano get stems of their own (needed for the guitar swap).

Each song's stems are in a folder of their own inside the project's **stems** folder, named after the song: **Artist - Title - Key - Tempo** (for example *Chrome Lagoon - Neon Arcade Hearts - A minor - 124 BPM*), with the stem files (drums.flac, bass.flac, vocals.flac, other.flac, and guitar.flac and piano.flac for 6 stems) inside. Folders from earlier versions, named by a code, are renamed the next time the mix is opened.

**Songs are only split once.** Before splitting, **Mix > Split songs into stems…** looks in the stems folder and uses every song already split there (it finds a song's folder by the song itself, so renaming or moving the song files doesn't matter). The window says how many songs are already split and how many are new, and only the new ones are split. With **Split into 6 stems** on, songs already split into 4 are kept: they work for everything except the guitar swap, and the window offers a second button, **Redo … in 6 stems**, if you want them done again.

### The stem transitions

Pick them in the **Transition** tab under *Style*, like any other transition:

- **Stems: true bass swap** - a DJ blend where the real bass lines swap in the middle (not just the low frequencies, which also carry kick drums).
- **Stems: bass and singers swap** - the same, and only one singer is ever heard: the old singer until the middle, the new one after it. Use this when two vocals would clash.
- **Stems: drums first** - the next song's beat slides in under this song first; then the bass swaps, the singers change over and the rest of the next song follows.
- **Stems: drums last** - this song's beat keeps going while the next song's music and singer arrive over it; the beat and bass change over at the very end.
- **Stems: instrumental bridge** - both singers step out, so the middle of the blend is music only, with the bass swapping halfway.
- **Stems: breakdown and drop** - this song drops its beat and bass, leaving the music and singer to build, then the next song drops in all at once three-quarters of the way through.
- **Stems: a cappella out** - this song's music falls away under its singer, who carries on alone; then the next song comes in underneath and its singer takes over.
- **Stems: mashup** - this song's singer carries on over the *next* song's music, and hands over to the new singer at the end of the blend.
- **Stems: next singer arrives** - the next song's singer comes in over this song's music, then the music changes underneath.
- **Stems: melody swap** - the melodies change over first: the next song's melody, synths and keys (the "everything else" stem, guitars included with 4 stems) come in while this song's go, over this song's beat; then the beat and bass swap, and the singers change over.
- **Stems: layer by layer** - the songs change over one layer at a time: the drums, then the bass, then the music, then the singer.
- **Stems: call and response** - the two singers trade lines, back and forth, while the music blends underneath.
- **Stems: double drop** - both songs' beats play together in the middle of the blend, and the basses swap.
- **Stems: strip down, build up** - this song strips away from the top (singer, music, drums, bass) and the next one builds up from its bass.
- **Stems: beat swap** - the drums switch over in an instant on the middle beat while everything else glides across.
- **Stems: guitar swap** - the guitars change over first, then the rest of the songs blend as a DJ would. It needs both songs split into **6 stems**; with 4 stems the guitars are mixed in with the rest of the music, so a melody swap plays instead and the status bar says so (switch on Settings > Split into 6 stems, then **Mix > Split songs into stems…** splits them again).

Longer blends (16 to 32 beats or more) suit these best. For mashups it helps when the two songs are in matching keys.

To have the AI use stem blends wherever a proper blend fits, choose **Stem blends, varied** as the transition style in the settings window (or in Mix > Project settings). The AI then picks among the bass swap, bass and singers swap, drums first, drums last, instrumental bridge, breakdown, melody swap, layer by layer, double drop, strip down / build up and beat swap; the a cappella, mashup and call-and-response styles depend on the singing, so they are left for you to choose.

### Splitting songs

A stem transition needs both of its songs split. The Transition tab tells you when they aren't and offers **Split these two songs into stems…**; **Mix > Split songs into stems…** does every song in the mix. Each song is split once and remembered, even if the file is later renamed or moved. Until its songs are split, a stem transition simply plays as a normal bass-swap blend, and the status bar says so.

Away from the blend the song is left exactly as it was: stems are only used inside the overlap.

### Deep analysis (All-In-One)

**Mix > Deep analysis (All-In-One)…** runs **All-In-One**, a neural network by Taejun Kim and Juhan Nam, on each song's stems. It finds the tempo, the beats and downbeats, and the song's parts (intro, verse, chorus, bridge, outro). It comes with the **-Stems** download.

The window lists the songs in your mix with both analyses side by side: tempo, the first downbeat and the song's parts. **Analyse the songs** splits songs into stems where needed and analyses each one (once per song; the result is kept). Then choose per song in **The mix uses**, or use one of the buttons for every song. The mix is worked out again straight away, so you can listen and compare. The app's own analysis is never thrown away: switch back any time, and Undo works too. Your choice is saved with the session.

How to judge: the better analysis is the one whose blends land on the beat and start and end at the right moments in the songs. On the command line, `LazyMixtapeMaker deep songs…` prints both analyses for each song.

### Getting the stem engine

The stem engine (the `audio-separator` package running Meta's Demucs model with PyTorch) is large, so there are **two downloads** of the app on the releases page:

- **LazyMixtapeMaker-Windows / -macOS / -Linux** - the normal app, without stems.
- **LazyMixtapeMaker-Windows-Stems / -macOS-Stems / -Linux-Stems** - the same app **with the stem engine and its model built in**. Nothing else to install, and it works offline. It is a much bigger download (several hundred MB).

Updates keep you on the kind of download you have. **Help > About** says "with stems" when the engine is built in.

Advanced: the normal download can also use the engine from a Python on your computer (`pip install "audio-separator[cpu]"`, then `LazyMixtapeMaker stems --python /path/to/python`, remembered from then on). You can split from the command line too: `LazyMixtapeMaker stems song.mp3 --out stems-folder` (`--best` for slightly cleaner stems at half the speed, `--force` to split again).

What to expect: without a graphics card, splitting takes about as long as the song plays on a small two-core computer and uses about 3 GB of memory. Each song is split once per project; its stems are kept in the project folder (about as much disk as the song as a WAV file). How clean the stems are depends on the music: the engine can leave a trace of a singer in the music or the other way round.

Note on licences: the engine's code is MIT, but the terms of the trained Demucs model are not clearly stated by its authors.

## Mashup Studio

**Mashup Studio** (toolbar button, Tools menu, Ctrl+Shift+M) takes two songs, splits them into stems and lets you build a mashup from them - by hand, by the AI, or the AI first and then by hand. It opens with the selected song of your mix and the one after it; the **Other file…** buttons take any song from your computer.

### The screen

- **Songs** - song A and song B, with their tempo and key (and what they become after matching). **Split into stems** splits whichever of the two isn't split yet (once per song).
- **Beat match** plays both songs at one tempo: song A's, song B's, or one you type in. Bars of the timeline then line up with bars of both songs.
- **Key match** shifts one song (at most 4 semitones) into a key that goes with the other; choose whose key is kept. The **Pitch** boxes override it with your own shift (*auto* = key matching decides).
- **Level vocals** runs the vocal stems through the voice leveler from **LUFS Lab**: it evens out quiet and loud lines (silence and breaths aren't boosted), then sets the vocals to the loudness you choose (default -18 LUFS; the music of a typical song is around -14 to -9 LUFS). *Gentle*, *Medium* and *Strong* set how hard it evens things out. Leave it *Off* to hear the vocals as they are.
- **Play both songs at the same loudness** (on by default) brings both songs to the same level, from each song's loudness measured when it was added. A quiet recording isn't drowned out by a loud one. Your clip gains still apply on top. Levelled vocals (above) are already set to their own loudness, so this leaves them alone.
- **The timeline** has eight lanes: vocals, drums, bass and other of song A, then of song B. Each coloured block is a **clip**: a stretch of one stem placed at a time, with that stem's own waveform drawn in it, so you can see where the singing, the beat or the bass is.

### Letting the AI do it

Pick a style and press **✨ Mash it up**. The AI replaces the clips there are; **Undo** brings them back.

- **Song B's vocals over song A's music** (or the other way round): the music song plays from its first downbeat and its intro runs alone. Then the other song's singer comes in on a downbeat, in whole 4-bar phrases, and the music plays out at the end.
- **Trade back and forth**: both songs run side by side, and every 16 bars the music swaps from one song to the other while the other song sings over it.
- **Let the AI choose**: the song that sings more lends its vocals.

### Editing clips

- **Drag** a clip to move it (it snaps to bars or beats - see *Snap to*; hold **Shift** to place it freely). Drag it up or down to another stem of the same song.
- **Drag its left or right edge** to trim it.
- **Double-click** an empty spot of a lane to add an 8-bar clip of that stem there; right-click an empty spot to add a stem or the whole song.
- **Right-click a clip** to split it at the playhead, duplicate, mute or delete it (or press **Delete**).
- The **Clip** panel sets exactly where it starts (in bars), where in the song it plays from, its length, volume, fade-in and fade-out (in beats), and mute.
- Click the ruler to move the playhead; **Ctrl + mouse wheel** or **＋ / －** zooms.

### Playing and saving

**Play** gets the mashup ready (the first time takes a moment while the songs are stretched and shifted) and plays from the playhead. **Save** keeps the mashup as a `.lmmash` file to come back to. **Export…** saves it as WAV, FLAC or MP3, and **Add to mix** saves it and adds it to your mixtape as a song.

---

## MilkDrop visuals

MilkDrop is the music visualizer that came with Winamp: swirling, pulsing, feedback-heavy pictures that move with the beat. Each look is a **preset**, a small `.milk` text file. The app draws them with **projectM**, the open-source MilkDrop engine, so they work offline on Windows, macOS and Linux (Steam Deck included).

MilkDrop presets are visuals like any other. The app can pick them for songs, you can give one to a song in the **Visual** tab or use one for the whole video, and they work in the Visualization Studio. They are kept apart from Shadertoy: the shader library can show just one kind, and **The app picks from** (Visuals tab, and the studio's Project settings) can limit the app's picks to **Shadertoy only** or **MilkDrop only**.

They always react to your music. In a video every frame is drawn with the exact music at that moment, so the beat lines up however long the export takes. Live previews before there's a mix use a made-up beat.

### What comes with the app
- **20 presets**, picked by hand: two from each category (Dancer, Drawing, Fractal, Geometric, Hypnotic, Particles, Reaction, Sparkle, Supernova and Waveform). They're in the library from the start, like the built-in Shadertoy visuals. (Up to version 7.9 there were 60. Mixes that use one of the others still work.)
- **Thousands more to download**, one at a time or all at once: the "Cream of the Crop" pack, compiled and sorted by Jason Fletcher (ISOSCELES). The pictures that many presets draw with come with the app.

### The MilkDrop browser
Open it with **Add MilkDrop…** (Shader library, or the Visuals tab). It shows the 9,791 presets of the "Cream of the Crop" pack as pictures. A preset is downloaded when you scroll to it, and kept, so this needs the internet.

- Pick a **category** on the left, or type in **Search** (it matches words in the preset's name, which includes its author).
- Click a preset to watch it move on the right.
- **Add to my visuals** adds the selected presets (Ctrl/Shift-click to pick several, **Ctrl+A** for all that are shown, or double-click one). How intense a preset is comes from its category: Supernova, Sparkle, Particles and Dancer are intense; Hypnotic, Waveform and Drawing are calm. Change it afterwards under **Suits**. What you've added is on your computer for good, no internet needed.
- **Download them all…** gets the whole pack at once (about 32 MB), so you can look through it without internet too. **Remove the download** takes it away again; what you've added stays.
- **Import .milk files…** adds presets from your computer (any MilkDrop 1 or 2 preset). Picture files the preset uses that sit next to it are kept with it.

### Add a repository
A repository is any other place with presets. Press **Add repository…** in the browser and paste a link, or press **Zip on this computer…** and pick a zip. The app makes a picture of every preset as you scroll to it, just like for the big pack, and you choose which ones to add to your visuals.

The link can be:

- a **GitHub** or **GitLab** project (for GitHub, also a link to one folder of it)
- an **archive.org** item
- a **web page or folder** that links to `.milk` or `.zip` files (the folders below it are looked through too)
- a link straight to a **.zip** or a **.milk** file

If a page has several zip files, the app asks which ones to download.

The list at the top of the browser switches between the big pack and your repositories. They're remembered, so you only add each one once.

- **Check for changes** looks at the link again and tells you how many presets are new.
- **Remove repository** takes it out of the list and frees its space. Presets you added to your visuals stay.

Good to know:

- Presets for **MilkDrop 3** (`.milk2` and `.milk3`) are left out, because the app can't draw them. It tells you how many there were.
- **RAR** and **7z** files can't be opened. Unpack them and make a `.zip`.
- Some sites hide their files behind buttons or a sign-in. Download the zip yourself and add it with **Zip on this computer…**.
- Only presets and pictures are taken out of a zip. Anything else in it is ignored.

You can also paste a preset's text into **Add from Shadertoy…** (the Paste code tab): the app recognises it and adds it as MilkDrop.

### Editing, sharing, backing up
- **View/Edit Preset** shows the preset's text. For your own presets you can rename it and change the text (**Save changes** checks it's still a preset). The ones that came with the app are view-only.
- **Remix** isn't offered for MilkDrop, because presets already react to the music.
- **Export…** saves a preset as a `.milk` file, with its own pictures beside it.
- Presets you added, and their pictures, travel inside saved sessions and in **Back up all…** like Shadertoy visuals.

### If a preset doesn't draw
A preset projectM can't read is replaced by a built-in visual, and the export tells you which one. If the browser says MilkDrop isn't available, the app couldn't load projectM. That only happens when running from source without it (see the README).

## Jaguar CD VLM visuals

The **Virtual Light Machine** (VLM) is the light synthesiser Jeff Minter wrote for the Atari Jaguar CD in 1995. It was built into the Jaguar CD's audio CD player: put on a music CD and it painted the screen with shapes, particles, plasma and video feedback, all driven by the music. The app has all of it as visuals: the 9 banks of 9 effects you could pick on the Jaguar, plus the 9 effects of a **hidden 10th bank** that the CD player only ever showed behind its start-up screen. That's 90 visuals, named like **VLM Bank 3 · Effect 7** and marked **◆ Jaguar CD**.

Nothing here is a copy or an imitation. The app runs Jeff Minter's original program inside an **emulated Atari Jaguar** (Virtual Jaguar) and feeds your mix into the Jaguar's audio input, where the CD drive's sound would arrive. The Jaguar's DSP analyses the music and its graphics chip draws every frame, exactly as on the real machine.

- **Using them**: like any visual. The app can pick them for songs, you can give one to a song in the **Visual** tab or use one for the whole video, and they work in the Visualization Studio, the video preview and video exports. **The app picks from** can limit the app's picks to **Jaguar CD VLM only**.
- **They react to your mix.** Each effect hears the stretch of the mix it's showing, so beats, bass and quiet parts all come through. Effects build up over a few seconds, so when an effect starts (or you jump around in a preview) the app runs it through the 2 seconds of music before that moment first, so it looks the way it would if it had been running all along.
- **Blends**: when two songs both use VLM effects, two Jaguars run side by side through the cross-fade, and an effect keeps running unbroken as it fades out.
- **Bank 9 is played for you.** On the Jaguar, bank 9's effects only came alive when you played them on the joypad (the manual: *hold down the B button to initiate a geometric effect and use the joypad to manipulate that effect*). The app plays them: it holds B and moves the stick to a new direction on each beat it hears.
- **Bank 10** was the background of the Jaguar CD player's start-up screen, so its effects include the big red **JAGUAR** logo, just as they did there.
- **Level**: the VLM was tuned for CDs of the mid-90s played at full volume, which were louder than the level the app brings songs to. So the Jaguar hears your mix a little hotter (6 dB, softly limited) than you do, which keeps its effects as bright and busy as they were meant to be. Your audio isn't changed.
- **The picture**: the Jaguar drew a 4:3 picture, so on a widescreen video the top and bottom are trimmed to fill the screen (nothing is stretched). It's upscaled smoothly from the Jaguar's own resolution, so it keeps its 1990s look.
- **Previews**: every effect has a thumbnail in the visual lists, and the Shader library's live preview runs the real thing.
- **Nothing to edit**: the effects are the original program, so there's no code to view, export or remix (Remix isn't offered: they already react to the music).
- **Speed**: each effect runs a whole Jaguar (60 frames a second, like the real one). Any recent computer, including the Steam Deck, keeps up with live previews. Exports simply take as long as they need.

If an effect can't be drawn (only when running from source without the emulator built, see the README), it's replaced by a built-in visual and the export tells you so.

