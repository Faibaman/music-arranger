import hashlib
import json
import shutil
import time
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


def log(msg):
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | {msg}"
    print(line, flush=True)
    try:
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def strip_brackets(s):
    out, depth = [], 0
    for ch in s:
        if ch in "([{【":
            depth += 1
        elif ch in ")]}】" and depth > 0:
            depth -= 1
        elif depth == 0:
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


def norm_key(s):
    s = clean_stem(s).lower()
    for dash in (" - ", " – ", " — "):
        if dash in s:
            s = s.split(dash, 1)[1]
            break
    for noise in (
        "official music video", "official video", "official audio",
        "official visualizer", "lyric video", "lyrics", "video oficial",
        "clip officiel", "performance video", "audio", "hd", "4k",
        "feat.", "ft."
    ):
        s = s.replace(noise, " ")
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


def move_to_duplicates(f, folder, reason):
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


def fetch_track_artwork(artist_name, title_name):
    a_clean = primary_artist(artist_name or "")
    t_clean = (title_name or "").strip()
    cache_key = f"{a_clean.lower()}|{t_clean.lower()}"
    if not a_clean and not t_clean:
        return None
    if cache_key in art_cache:
        return art_cache[cache_key]

    img_bytes = None
    queries = []
    if a_clean and t_clean:
        queries.append((f"{a_clean} {t_clean}", "song"))
    if a_clean:
        queries.append((a_clean, "album"))

    for term, entity in queries:
        q = urllib.parse.quote(term)
        url = f"https://itunes.apple.com/search?term={q}&media=music&entity={entity}&limit=5"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                results = json.loads(resp.read().decode("utf-8")).get("results", [])
            chosen = None
            a_low = a_clean.lower()
            t_low = t_clean.lower()

            if entity == "song":
                for item in results:
                    if (
                        t_low in item.get("trackName", "").lower()
                        and (not a_low or a_low in item.get("artistName", "").lower())
                        and item.get("artworkUrl100")
                    ):
                        chosen = item["artworkUrl100"]
                        break
            else:
                for item in results:
                    if a_low in item.get("artistName", "").lower() and item.get("artworkUrl100"):
                        chosen = item["artworkUrl100"]
                        break

            if not chosen and results and results[0].get("artworkUrl100"):
                chosen = results[0]["artworkUrl100"]

            if chosen:
                hi_res = chosen.replace("100x100bb", "600x600bb")
                img_req = urllib.request.Request(hi_res, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(img_req, timeout=12) as img_resp:
                    img_bytes = img_resp.read()
                break
        except Exception:
            continue
        time.sleep(0.2)

    art_cache[cache_key] = img_bytes
    return img_bytes


def process_folder(folder):
    if not folder.exists():
        return

    known_hashes = {}
    known_titles = {}
    new_files = []
    repaired_na = 0

    for f in sorted(folder.glob("*.mp3"), key=lambda p: p.stat().st_mtime):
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
                    tags.save(f, v2_version=3)
                    repaired_na += 1
                    log(f"[{folder.name}] Fixed NA/fake tag on numbered file: {f.name}")
                except Exception:
                    pass

            h = get_hash(f)
            if h:
                known_hashes[h] = f.name
            title_str = cur_t if cur_t and cur_t.upper() != "NA" else f.stem
            known_titles[norm_key(title_str)] = (f.name, get_dur(f))
        else:
            new_files.append((f, tags))

    moved_dups = 0
    added_count = 0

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
            title = existing_title or parsed_title

        t_key = norm_key(title)

        # #1 FIX: Move suspected duplicates to _duplicates instead of deleting
        if h and h in known_hashes:
            move_to_duplicates(f, folder, f"hash match {known_hashes[h]}")
            moved_dups += 1
            continue

        if t_key and t_key in known_titles:
            match_name, match_dur = known_titles[t_key]
            if dur == -1 or match_dur == -1 or abs(dur - match_dur) < 15:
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
            tags.save(f, v2_version=3)
        except Exception:
            log(f"[{folder.name}] Skipped (in use): {f.name}")
            continue

        raw_name = f"{artist} - {title}.mp3" if artist else f"{title}.mp3"
        safe_name = "".join(c for c in raw_name if c not in '<>:"/\\|?*').strip()
        target = folder / safe_name

        if target != f:
            if target.exists():
                move_to_duplicates(f, folder, "target exists")
                moved_dups += 1
                continue
            f.rename(target)
            f = target

        if h:
            known_hashes[h] = f.name
        if t_key:
            known_titles[t_key] = (f.name, dur)
        added_count += 1
        log(f"[{folder.name}] Added: {f.name}")

    all_files = sorted(folder.glob("*.mp3"), key=lambda p: p.name.lower())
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
            img_bytes = fetch_track_artwork(raw_a, raw_t)
            if img_bytes:
                tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=img_bytes))
                art_embedded += 1
                changed = True
                log(f"[{folder.name}] [Art] {raw_a} - {raw_t} -> {f.name}")

        if changed:
            try:
                tags.save(f, v2_version=3)
            except Exception:
                pass

    log(f"[{folder.name}] Done: {len(all_files)} total | +{added_count} added | {repaired_na} NA/fake fixed | {moved_dups} moved to _duplicates | {art_embedded} covers")


if __name__ == "__main__":
    log("=== On-demand music arrange started ===")
    for target_folder in folders:
        process_folder(target_folder)
    log("=== All done ===")
