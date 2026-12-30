import argparse
import hashlib
import json
import re
import shutil
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from mutagen.mp3 import MP3
from mutagen.id3 import ID3, TIT2, TPE1, TPE2, TALB, TRCK, APIC, Encoding

music_root = Path.home() / "Music"
folders = [
    music_root / "song",
    music_root / "Swahili (vibe)",
]
log_file = music_root / "watcher.log"
art_cache = {}
source_failures = {}
dry_run = False
MAX_SOURCE_FAILURES = 5
USER_AGENT = "MusicArranger/1.0 (https://github.com/Faibaman/music-arranger)"


def log(msg):
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | {msg}"
    print(line, flush=True)
    if dry_run:
        return
    try:
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


# Bracketed text with these words marks a different version, so it is kept.
VERSION_WORDS = re.compile(
    r"\b(remix|live|acoustic|instrumental|cover|edit|mix|version|sped up|slowed|reprise|karaoke|part|pt)\b",
    re.IGNORECASE,
)


def strip_brackets(s):
    out, group, depth = [], [], 0
    for ch in s:
        if ch in "([{【":
            depth += 1
            group.append(ch)
        elif ch in ")]}】" and depth > 0:
            depth -= 1
            group.append(ch)
            if depth == 0:
                text = "".join(group)
                if VERSION_WORDS.search(text):
                    out.append(text)
                group = []
        elif depth:
            group.append(ch)
        else:
            out.append(ch)
    return "".join(out)


def clean_stem(s):
    s = s.strip()
    parts = s.split(" - ", 1)
    if parts[0].isdigit() and len(parts) > 1:
        s = parts[1].strip()
    s = strip_brackets(s)
    for sep in ("｜", "|"):
        if sep in s:
            s = s.split(sep, 1)[0]
    return " ".join(s.split()).strip()


NOISE = re.compile(
    r"\b(official music video|official video|official audio|official visualizer|"
    r"lyric video|video oficial|clip officiel|performance video|hd|4k)\b|\b(feat|ft)\."
)


def norm_key(title):
    s = NOISE.sub(" ", strip_brackets(title or "").lower())
    return " ".join("".join(c if c.isalnum() else " " for c in s).split())


def primary_artist(raw):
    s = raw.strip()
    low = s.lower()
    for sep in (" ft.", " ft ", " feat.", " feat ", " & ", ", ", " x ", " with "):
        idx = low.find(sep)
        if idx > 0:
            s = s[:idx].strip()
            low = s.lower()
    return s


def same_artist(a, b):
    a, b = match_text(primary_artist(a)), match_text(primary_artist(b))
    return not a or not b or a == b


def get_dur(p):
    try:
        return round(MP3(p).info.length)
    except Exception:
        return -1


def get_hash(p):
    try:
        return hashlib.md5(p.read_bytes()).hexdigest()
    except Exception:
        return ""


def is_file_ready(p):
    try:
        s1 = p.stat().st_size
        if s1 == 0:
            return False
        with open(p, "ab"):
            pass
        time.sleep(0.15)
        s2 = p.stat().st_size
        return s1 == s2
    except Exception:
        return False


def mp3_files(folder):
    return [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".mp3"]


def safe_filename(artist, title):
    name = f"{artist} - {title}" if artist else title
    name = "".join(c for c in name if c not in '<>:"/\\|?*' and c.isprintable())
    # Most filesystems allow 255 bytes; leave room for " (2).mp3".
    name = name.encode("utf-8")[:240].decode("utf-8", "ignore").strip(" .")
    return f"{name}.mp3" if name else ""


def free_path(folder, name, current):
    target = folder / name
    counter = 2
    # samefile allows a change of letter case on case-insensitive storage.
    while target.exists() and not target.samefile(current):
        target = folder / f"{Path(name).stem} ({counter}).mp3"
        counter += 1
    return target


def save_tags(tags, f):
    if not dry_run:
        tags.save(f, v2_version=3)


def move_to_duplicates(f, folder, reason):
    if dry_run:
        log(f"[{folder.name}] Would move to _duplicates ({reason}): {f.name}")
        return
    dup_dir = folder / "_duplicates"
    dup_dir.mkdir(exist_ok=True)
    dest = dup_dir / f.name
    counter = 1
    while dest.exists():
        dest = dup_dir / f"{f.stem} ({counter}){f.suffix}"
        counter += 1
    shutil.move(str(f), str(dest))
    log(f"[{folder.name}] Moved to _duplicates ({reason}): {f.name}")


def parse_from_filename(stem):
    cleaned = clean_stem(stem)
    for dash in (" - ", " – ", " — "):
        if dash in cleaned:
            a, t = [x.strip() for x in cleaned.split(dash, 1)]
            return a, t
    return "", cleaned


def match_text(s):
    s = unicodedata.normalize("NFKD", strip_brackets(s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join("".join(c if c.isalnum() else " " for c in s).split())


def title_text(s):
    return re.split(r" (?:feat|ft) ", match_text(s))[0]


def is_match(artist, title, found_artist, found_title):
    def has(haystack, needle):
        return f" {needle} " in f" {haystack} "

    t = title_text(title)
    if not t or t != title_text(found_title):
        return False
    a, fa = match_text(artist), match_text(found_artist)
    if not a:
        return True
    return bool(fa) and (has(fa, a) or has(a, fa))


def http_get(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=12) as resp:
        return resp.read()


def get_json(url, **params):
    return json.loads(http_get(f"{url}?{urllib.parse.urlencode(params)}").decode("utf-8"))


# Each search function yields image URLs for results that match the track.
def search_itunes(artist, title):
    data = get_json("https://itunes.apple.com/search", term=f"{artist} {title}".strip(),
                    media="music", entity="song", limit=10)
    for item in data.get("results", []):
        url = item.get("artworkUrl100")
        if url and is_match(artist, title, item.get("artistName"), item.get("trackName")):
            yield url.replace("100x100bb", "600x600bb")


def search_deezer(artist, title):
    data = get_json("https://api.deezer.com/search", q=f"{artist} {title}".strip(), limit=10)
    for item in data.get("data", []):
        url = item.get("album", {}).get("cover_xl")
        if url and is_match(artist, title, item.get("artist", {}).get("name"), item.get("title")):
            yield url


def search_audiodb(artist, title):
    if not artist:
        return
    data = get_json("https://www.theaudiodb.com/api/v1/json/123/searchtrack.php", s=artist, t=title)
    for item in data.get("track") or []:
        if not is_match(artist, title, item.get("strArtist"), item.get("strTrack")):
            continue
        if item.get("strTrackThumb"):
            yield item["strTrackThumb"]
        elif item.get("idAlbum"):
            albums = get_json("https://www.theaudiodb.com/api/v1/json/123/album.php", m=item["idAlbum"])
            for album in albums.get("album") or []:
                if album.get("strAlbumThumb"):
                    yield album["strAlbumThumb"]


def search_musicbrainz(artist, title):
    if not artist:
        return
    time.sleep(1.1)  # MusicBrainz allows about one request per second
    safe_a, safe_t = (x.replace("\\", " ").replace('"', " ") for x in (artist, title))
    data = get_json("https://musicbrainz.org/ws/2/recording",
                    query=f'recording:"{safe_t}" AND artist:"{safe_a}"', fmt="json", limit=5)
    for rec in data.get("recordings", []):
        found = " ".join(c.get("name", "") for c in rec.get("artist-credit", []))
        if is_match(artist, title, found, rec.get("title")):
            for release in rec.get("releases", [])[:3]:
                yield f"https://coverartarchive.org/release/{release['id']}/front-500"


ART_SOURCES = [
    ("iTunes", search_itunes),
    ("Deezer", search_deezer),
    ("TheAudioDB", search_audiodb),
    ("MusicBrainz", search_musicbrainz),
]


def image_mime(data):
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return ""


def fetch_track_artwork(artist_name, title_name):
    """Return (image bytes, mime type, source name), or None if nothing matches."""
    artist = primary_artist(artist_name or "")
    title = (title_name or "").strip()
    if not title:
        return None
    cache_key = f"{artist.lower()}|{title.lower()}"
    if cache_key in art_cache:
        return art_cache[cache_key]

    result = None
    for source, search in ART_SOURCES:
        if source_failures.get(source, 0) >= MAX_SOURCE_FAILURES:
            continue
        try:
            for url in search(artist, title):
                try:
                    data = http_get(url)
                except Exception:
                    continue
                if image_mime(data):
                    result = (data, image_mime(data), source)
                    break
            source_failures[source] = 0
        except Exception as e:
            log(f"[Art] {source} search failed: {e}")
            source_failures[source] = source_failures.get(source, 0) + 1
            if source_failures[source] == MAX_SOURCE_FAILURES:
                log(f"[Art] Skipping {source} for the rest of this run")
        if result:
            break

    art_cache[cache_key] = result
    return result


def process_folder(folder):
    if not folder.is_dir():
        log(f"Folder not found, skipped: {folder}")
        return

    known_hashes = {}
    known_titles = {}
    new_files = []
    repaired_na = 0

    for f in sorted(mp3_files(folder), key=lambda p: p.stat().st_mtime):
        if not is_file_ready(f):
            continue
        try:
            tags = ID3(f)
        except Exception:
            tags = ID3()

        trck = str(tags["TRCK"]).strip() if "TRCK" in tags else ""
        num_part = trck.split("/")[0].strip()

        if num_part.isdigit() and int(num_part) > 0:
            # #2 FIX: Clean "NA" and fake "Collection" tags even on already-numbered files
            cur_a = str(tags["TPE1"]).strip() if "TPE1" in tags else ""
            cur_t = str(tags["TIT2"]).strip() if "TIT2" in tags else ""
            cur_alb = str(tags["TALB"]).strip() if "TALB" in tags else ""
            cur_aa = str(tags["TPE2"]).strip() if "TPE2" in tags else ""

            bad_a = cur_a.upper() == "NA"
            bad_t = cur_t.upper() == "NA"
            bad_alb = cur_alb.upper() == "NA" or cur_alb.lower().endswith(" collection")
            bad_aa = cur_aa.upper() == "NA"

            if bad_a or bad_t or bad_alb or bad_aa:
                pa, pt = parse_from_filename(f.stem)
                if bad_a:
                    tags.delall("TPE1")
                    if pa:
                        tags.add(TPE1(encoding=Encoding.UTF16, text=pa))
                        cur_a = pa
                if bad_t:
                    tags.delall("TIT2")
                    if pt:
                        tags.add(TIT2(encoding=Encoding.UTF16, text=pt))
                        cur_t = pt
                if bad_alb:
                    tags.delall("TALB")
                if bad_aa:
                    tags.delall("TPE2")
                    new_aa = primary_artist(cur_a) if cur_a else ""
                    if new_aa:
                        tags.add(TPE2(encoding=Encoding.UTF16, text=new_aa))
                try:
                    save_tags(tags, f)
                    repaired_na += 1
                    log(f"[{folder.name}] Fixed NA/fake tag on numbered file: {f.name}")
                except Exception:
                    pass

            h = get_hash(f)
            if h:
                known_hashes[h] = f.name
            title_str = cur_t if cur_t and cur_t.upper() != "NA" else parse_from_filename(f.stem)[1]
            artist_str = cur_a if cur_a and cur_a.upper() != "NA" else parse_from_filename(f.stem)[0]
            known_titles.setdefault(norm_key(title_str), []).append((f.name, get_dur(f), artist_str))
        else:
            new_files.append((f, tags))

    moved_dups = 0
    added_count = 0

    # Handle already-clean names first, so the clean copy of a duplicate is the one kept.
    new_files.sort(key=lambda item: clean_stem(item[0].stem) != item[0].stem)

    for f, tags in new_files:
        if not f.exists() or not is_file_ready(f):
            continue

        h = get_hash(f)
        dur = get_dur(f)
        existing_artist = str(tags["TPE1"]).strip() if "TPE1" in tags else ""
        existing_title = str(tags["TIT2"]).strip() if "TIT2" in tags else ""

        if existing_artist.upper() == "NA":
            existing_artist = ""
        if existing_title.upper() == "NA":
            existing_title = ""

        if existing_artist and existing_title:
            artist, title = existing_artist, existing_title
        else:
            parsed_artist, parsed_title = parse_from_filename(f.stem)
            artist = existing_artist or parsed_artist
            title = existing_title or parsed_title or f.stem

        t_key = norm_key(title)

        # #1 FIX: Move suspected duplicates to _duplicates instead of deleting
        if h and h in known_hashes:
            move_to_duplicates(f, folder, f"hash match {known_hashes[h]}")
            moved_dups += 1
            continue

        match_name = next((
            name for name, known_dur, known_artist in known_titles.get(t_key, [])
            if same_artist(artist, known_artist)
            and (dur == -1 or known_dur == -1 or abs(dur - known_dur) < 15)
        ), None) if t_key else None
        if match_name:
            move_to_duplicates(f, folder, f"already have {match_name}")
            moved_dups += 1
            continue

        existing_album = str(tags["TALB"]).strip() if "TALB" in tags else ""
        if existing_album.lower().endswith(" collection") or existing_album.upper() == "NA":
            existing_album = ""

        album_artist = str(tags["TPE2"]).strip() if "TPE2" in tags else (primary_artist(artist) if artist else "")
        if album_artist.upper() == "NA":
            album_artist = primary_artist(artist) if artist else ""

        tags.delall("TIT2")
        tags.delall("TPE1")
        tags.delall("TALB")
        tags.delall("TPE2")

        if title:
            tags.add(TIT2(encoding=Encoding.UTF16, text=title))
        if artist:
            tags.add(TPE1(encoding=Encoding.UTF16, text=artist))
        if existing_album:
            tags.add(TALB(encoding=Encoding.UTF16, text=existing_album))
        if album_artist:
            tags.add(TPE2(encoding=Encoding.UTF16, text=album_artist))

        try:
            save_tags(tags, f)
            name = safe_filename(artist, title)
            if name:
                target = free_path(folder, name, f)
                if dry_run:
                    log(f"[{folder.name}] Would rename: {f.name} -> {target.name}")
                elif target.name != f.name:
                    f = f.rename(target)
        except Exception as e:
            log(f"[{folder.name}] Skipped {f.name}: {e}")
            continue

        if h:
            known_hashes[h] = f.name
        if t_key:
            known_titles.setdefault(t_key, []).append((f.name, dur, artist))
        added_count += 1
        if not dry_run:
            log(f"[{folder.name}] Added: {f.name}")

    if dry_run:
        log(f"[{folder.name}] Preview: {added_count} to add | {repaired_na} tags to fix | {moved_dups} duplicates")
        return

    all_files = sorted(mp3_files(folder), key=lambda p: p.name.lower())
    art_embedded = 0

    for idx, f in enumerate(all_files, 1):
        try:
            tags = ID3(f)
        except Exception:
            tags = ID3()

        changed = False
        current_trck = str(tags["TRCK"]).strip() if "TRCK" in tags else ""
        if current_trck != str(idx):
            tags.delall("TRCK")
            tags.add(TRCK(encoding=Encoding.UTF16, text=str(idx)))
            changed = True

        if not tags.getall("APIC"):
            raw_a = str(tags["TPE1"]).strip() if "TPE1" in tags else (
                f.stem.split(" - ", 1)[0] if " - " in f.stem else ""
            )
            raw_t = str(tags["TIT2"]).strip() if "TIT2" in tags else (
                f.stem.split(" - ", 1)[1] if " - " in f.stem else f.stem
            )
            art = fetch_track_artwork(raw_a, raw_t)
            if art:
                data, mime, source = art
                tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=data))
                art_embedded += 1
                changed = True
                log(f"[{folder.name}] [Art: {source}] {raw_a} - {raw_t} -> {f.name}")

        if changed:
            try:
                tags.save(f, v2_version=3)
            except Exception as e:
                log(f"[{folder.name}] Could not save {f.name}: {e}")

    log(f"[{folder.name}] Done: {len(all_files)} total | +{added_count} added | {repaired_na} NA/fake fixed | {moved_dups} moved to _duplicates | {art_embedded} covers")


def main(argv=None):
    global dry_run
    parser = argparse.ArgumentParser(description="Tidy folders of MP3 files.")
    parser.add_argument("folders", nargs="*", type=Path,
                        help="folders to process (default: the two set in this script)")
    parser.add_argument("--dry-run", action="store_true",
                        help="show what would be renamed or moved, without changing anything")
    args = parser.parse_args(argv)
    dry_run = args.dry_run

    log("=== On-demand music arrange started ===")
    for target_folder in args.folders or folders:
        process_folder(target_folder.expanduser().resolve())
    log("=== All done ===")


if __name__ == "__main__":
    main()
