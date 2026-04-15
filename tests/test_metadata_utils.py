import unittest

from yt_uploader.utils.metadata_utils import sanitize_youtube_tags


class MetadataUtilsTests(unittest.TestCase):
    def test_sanitize_youtube_tags_normalizes_hashes_commas_and_duplicates(self) -> None:
        result = sanitize_youtube_tags(
            [
                "#python",
                " ai tools ",
                "tips, tricks",
                "",
                "#Python",
                "#content\nstrategy",
                " , creators , ",
            ]
        )

        self.assertEqual(
            result,
            ["python", "ai tools", "tips", "tricks", "content strategy", "creators"],
        )


if __name__ == "__main__":
    unittest.main()
