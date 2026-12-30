import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import music_watcher as mw  # noqa: E402


class MusicWatcherTest(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        self.folder = root / "song"
        self.folder.mkdir()
        mw.log_file = root / "watcher.log"
        mw.dry_run = False
        self.addCleanup(setattr, mw, "dry_run", False)
        original = mw.fetch_track_artwork
        mw.fetch_track_artwork = lambda artist, title: None  # no network in tests
        self.addCleanup(setattr, mw, "fetch_track_artwork", original)

    def make(self, name, seconds=10, fill=0):
        frame = b"\xff\xfb\x90\x64" + bytes([fill]) * 413
        (self.folder / name).write_bytes(frame * (seconds * 38))

    def names(self, sub="."):
        return sorted(p.name for p in (self.folder / sub).glob("*") if p.is_file())

    def test_versions_and_artists_are_not_duplicates(self):
        self.make("A - Song.mp3")
        mw.process_folder(self.folder)
        self.make("A - Song (Remix).mp3", fill=1)
        self.make("B - Song.mp3", fill=2)
        self.make("A - Song (Official Video).mp3", fill=3)
        mw.process_folder(self.folder)
        self.assertEqual(self.names(), ["A - Song (Remix).mp3", "A - Song.mp3", "B - Song.mp3"])
        self.assertEqual(self.names("_duplicates"), ["A - Song (Official Video).mp3"])

    def test_dry_run_changes_nothing(self):
        self.make("A - Song (Official Video).mp3")
        self.make("A - Song.mp3", fill=1)
        before = {p.name: p.read_bytes() for p in self.folder.iterdir()}
        mw.main(["--dry-run", str(self.folder)])
        self.assertEqual({p.name: p.read_bytes() for p in self.folder.iterdir()}, before)
        self.assertFalse(mw.log_file.exists())

    def test_clean_name_is_the_copy_kept(self):
        self.make("A - Song (Official Video).mp3")
        self.make("A - Song.mp3", fill=1)
        mw.process_folder(self.folder)
        self.assertEqual(self.names(), ["A - Song.mp3"])

    def test_uppercase_extension_is_processed(self):
        self.make("A - Song.MP3")
        mw.process_folder(self.folder)
        self.assertEqual(self.names(), ["A - Song.mp3"])

    def test_long_name_is_shortened(self):
        name = mw.safe_filename("A", "x" * 500)
        self.assertLessEqual(len(name.encode()), 255)

    def test_cover_match_needs_the_same_title(self):
        self.assertFalse(mw.is_match("A", "Go", "A", "Go Crazy"))
        self.assertTrue(mw.is_match("A", "Go", "A", "Go (feat. B)"))
        self.assertTrue(mw.is_match("A", "Go", "A", "Go feat. B"))

    def test_dash_in_title_is_kept_in_duplicate_key(self):
        self.assertNotEqual(mw.norm_key("Hello - Goodbye"), mw.norm_key("Goodbye"))


if __name__ == "__main__":
    unittest.main()
