# Music Arranger

A Python script that tidies your MP3 folders: it cleans up tags and filenames, sets track numbers, moves likely duplicates aside and adds cover art.

It runs once over your folders and then exits. Run it again after adding new music.

## Features

- **Clean names:** renames new tracks to `Artist - Title.mp3`, dropping extras such as `(Official Video)` when it reads details from the filename
- **Tag repair:** fills in artist and title, and removes `NA` values and `... Collection` album names
- **Track numbers:** numbers each folder's tracks in filename order (in the ID3 tag, not the filename)
- **Duplicate handling:** moves likely duplicates to a `_duplicates` subfolder instead of deleting them
- **Cover art:** searches iTunes, Deezer, TheAudioDB and MusicBrainz (Cover Art Archive), in that order, for tracks that have none. No API keys needed
- **Logging:** prints each action and saves it to `Music/watcher.log`

## Requirements

- Python 3
- [Mutagen](https://mutagen.readthedocs.io/)
- An internet connection (for cover art only)

## Installation

```bash
git clone https://github.com/Faibaman/music-arranger.git
cd music-arranger
pip install -r requirements.txt
```

## Folder setup

By default the script processes these two folders inside your home directory:

```text
Music/
├── song/
├── Swahili (vibe)/
└── watcher.log
```

To use other folders, edit `music_root` and `folders` at the top of `src/music_watcher.py`:

```python
music_root = Path.home() / "Music"
folders = [
    music_root / "song",
    music_root / "Swahili (vibe)",
]
```

Only MP3 files directly inside each folder are processed. Subfolders are not scanned.

## Usage

Preview first. This shows what would be renamed or moved, and changes nothing:

```bash
python src/music_watcher.py --dry-run
```

Then run it:

```bash
python src/music_watcher.py
```

To process other folders without editing the script, list them:

```bash
python src/music_watcher.py "path/to/folder" "path/to/another"
```

## Tests

```bash
python -m unittest discover tests
```

## How it works

A track with a track number is treated as already in your library. A track without one is treated as new:

1. Artist and title come from its tags, or from the filename (`Artist - Title`) if they are missing.
2. It is checked against the other tracks in the same folder.
3. If it is not a duplicate, its tags are updated and it is renamed.

Then every MP3 in the folder is renumbered, and missing covers are fetched.

A new track counts as a duplicate if any of these is true:

- It is byte-for-byte identical to a track already there.
- The artist and title match another track, and their lengths differ by less than 15 seconds (or a length can't be read). A missing artist matches any artist.

Bracketed words such as `Remix`, `Live` or `Acoustic` are kept, so those versions are not treated as the original. If two different tracks end up with the same name, the second gets a number such as `(2)`.

## Before you run it

> **Back up your music first.** The script changes tags and filenames in place and has no undo. Use `--dry-run` to preview renames and duplicates.

- **Check `_duplicates` before deleting anything.** Matching by name and length can still be wrong.
- **Check the cover art.** A cover is added only when artist and title match, but it may come from a compilation or another release.
- **Track numbers can change** whenever you add music, because the whole folder is renumbered.
- **Privacy:** artist and title names are sent to the cover art services above.

## License

[MIT](LICENSE)
