import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

from scripts import generate_og as og


class ArtworkTest(unittest.TestCase):
    def test_missing_and_broken_fonts_produce_valid_images(self):
        with TemporaryDirectory(dir=og.REPO_ROOT) as folder:
            target = Path(folder) / "card.png"
            for path in (None, str(Path(folder) / "broken.ttc")):
                with self.subTest(font=path), patch.object(og, "_find_font", return_value=path):
                    for lang in ("zh", "en", "default"):
                        if lang == "default":
                            og.render_default(target)
                        else:
                            og.render_og(lang=lang, date="2027-01-01", tagline=None,
                                         topics=["中文主题"], out_path=target)
                        with Image.open(target) as image:
                            self.assertEqual(image.size, og.CANVAS)
                            image.verify()
                        target.unlink()
