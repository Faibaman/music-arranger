# Music Arranger

A Python script that tidies your MP3 folders: it cleans up tags and filenames, sets track numbers, moves likely duplicates aside and adds cover art.

It runs once over your folders and then exits. Run it again after adding new music.

## Features

- **Clean names:** renames new tracks to `Artist - Title.mp3`, dropping bracketed text such as `(Official Video)` when it reads details from the filename
- **Tag repair:** fills in artist and title, and removes `NA` values and `... Collection` album names
- **Track numbers:** numbers each folder's tracks in filename order (in the ID3 tag, not the filename)
- **Duplicate handling:** moves likely duplicates to a `_duplicates` subfolder instead of deleting them
- **Cover art:** embeds artwork from the iTunes Search API in tracks that have none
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

```bash
python src/music_watcher.py
```

## How it works

A track with a track number is treated as already in your library. A track without one is treated as new:

1. Artist and title come from its tags, or from the filename (`Artist - Title`) if they are missing.
2. It is checked against the other tracks in the same folder.
3. If it is not a duplicate, its tags are updated and it is renamed.

Then every MP3 in the folder is renumbered, and missing covers are fetched.

A new track counts as a duplicate if any of these is true:

- It is byte-for-byte identical to a track already there.
- Its simplified title matches another track and their lengths differ by less than 15 seconds (or a length can't be read).
- A file with its new name already exists.

## Before you run it

> **Back up your music first.** The script changes tags and filenames in place and has no undo or preview mode.

- **Check `_duplicates` before deleting anything.** Title matching ignores the artist and bracketed text, so a remix or another artist's song with the same title can be moved there.
- **Check the cover art.** If there is no close match, the first search result is used, which may be wrong.
- **Track numbers can change** whenever you add music, because the whole folder is renumbered.
- **Privacy:** artist and title names are sent to Apple's iTunes Search API when looking up covers.

## License

[MIT](LICENSE)

