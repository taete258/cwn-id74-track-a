"""CPU-only contract tests for SiteGate serving."""
import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


class ServerContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.config = Path(cls.tmp.name) / "train-config.json"
        cls.config.write_text(json.dumps({"conf_threshold": 0.25, "image_size": 640}))
        cls.env = patch.dict(os.environ, {"TRAIN_CONFIG": str(cls.config), "API_KEY": "test-key",
                                          "FAKE_MODE": "1", "MODE": "micro", "MAX_BATCH": "4"})
        cls.env.start()
        import server
        cls.server = importlib.reload(server)
        cls.client = TestClient(cls.server.app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        cls.env.stop()
        cls.tmp.cleanup()

    def test_health_and_key(self):
        self.assertEqual(self.client.get("/health").status_code, 200)
        bad = self.client.post("/v1/detect", files={"file": ("a.png", b"invalid", "image/png")})
        self.assertEqual(bad.status_code, 401)

    def test_rejects_invalid_image_and_oversize(self):
        headers = {"Authorization": "Bearer test-key"}
        invalid = self.client.post("/v1/detect", headers=headers,
                                   files={"file": ("bad.png", b"not an image", "image/png")})
        self.assertEqual(invalid.status_code, 400)
        too_large = self.client.post("/v1/detect", headers=headers,
                                     files={"file": ("large.png", b"x" * (5 * 1024 * 1024 + 1), "image/png")})
        self.assertEqual(too_large.status_code, 413)

    def test_response_shape_with_valid_image(self):
        import cv2
        import numpy as np
        ok, encoded = cv2.imencode(".png", np.zeros((12, 12, 3), dtype=np.uint8))
        self.assertTrue(ok)
        response = self.client.post("/v1/detect", headers={"Authorization": "Bearer test-key"},
                                    files={"file": ("image.png", encoded.tobytes(), "image/png")})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["raw"], {"boxes": [], "conf_threshold": 0.25, "imgsz": 640})
        self.assertEqual(body["answer"], {"P": 0, "NH": 0, "NM": 0, "NV": 0})

    def test_answer_uses_unrounded_confidence_and_class_names(self):
        import cv2
        import numpy as np
        ok, encoded = cv2.imencode(".png", np.zeros((12, 12, 3), dtype=np.uint8))
        self.assertTrue(ok)
        boxes = [
            {"cls": "Person", "conf": 0.25, "xyxy": [1, 2, 3, 4], "_conf_exact": 0.24996},
            {"cls": "NO-Hardhat", "conf": 0.25, "xyxy": [1, 2, 3, 4], "_conf_exact": 0.25004},
            {"cls": "NO-Mask", "conf": 0.8, "xyxy": [1, 2, 3, 4], "_conf_exact": 0.8},
        ]
        with patch.object(self.server.worker, "_infer", return_value=[boxes]):
            response = self.client.post("/v1/detect", headers={"Authorization": "Bearer test-key"},
                                        files={"file": ("image.png", encoded.tobytes(), "image/png")})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["answer"], {"P": 0, "NH": 1, "NM": 1, "NV": 0})
        self.assertTrue(all(set(box) == {"cls", "conf", "xyxy"} for box in body["raw"]["boxes"]))


if __name__ == "__main__":
    unittest.main()
