import unittest

from youtube_helper.features.registry import get_feature_manifests


class FeatureRegistryTests(unittest.TestCase):
    def test_comment_analysis_manifest_present(self) -> None:
        manifests = get_feature_manifests()
        names = {manifest["name"] for manifest in manifests}
        self.assertIn("comment_analysis", names)
        self.assertIn("youtube_uploader", names)


if __name__ == "__main__":
    unittest.main()

