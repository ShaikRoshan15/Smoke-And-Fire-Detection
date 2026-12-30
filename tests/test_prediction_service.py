import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from services.prediction_service import Predictor


class FireSmokeFallbackTests(unittest.TestCase):
    def analyze(self, probabilities, fire_score, smoke_score):
        predictor = Predictor.__new__(Predictor)
        predictor.classes = ["fire", "smoke", "non fire"]
        predictor.fire_idx = 0
        predictor.smoke_idx = 1
        predictor.probabilities = lambda _image: np.asarray(probabilities)
        mask = np.zeros((4, 4), dtype=np.uint8)
        analysis = {
            "fire_score": fire_score,
            "smoke_score": smoke_score,
            "fire_mask": mask,
            "smoke_mask": mask,
        }
        with patch("services.prediction_service.colour_analysis", return_value=analysis):
            return predictor.analyse(Image.new("RGB", (4, 4)))

    def test_fire_without_smoke_gets_low_smoke_fallback(self):
        result = self.analyze([0.8, 0.1, 0.1], fire_score=0.01, smoke_score=0.0)

        self.assertEqual(result["fire_idx"], 1)
        self.assertEqual(result["smoke_idx"], 1)
        self.assertTrue(result["smoke_fallback"])

    def test_no_fire_and_no_smoke_stays_unclassified(self):
        result = self.analyze([0.1, 0.1, 0.8], fire_score=0.0, smoke_score=0.0)

        self.assertEqual(result["fire_idx"], 0)
        self.assertEqual(result["smoke_idx"], 0)
        self.assertFalse(result["smoke_fallback"])

    def test_independently_detected_smoke_keeps_its_estimated_level(self):
        result = self.analyze([0.8, 0.5, 0.1], fire_score=0.01, smoke_score=0.1)

        self.assertEqual(result["smoke_idx"], 2)
        self.assertFalse(result["smoke_fallback"])


if __name__ == "__main__":
    unittest.main()
