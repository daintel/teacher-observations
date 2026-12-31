import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[1]


def load_sdk(environment):
    with patch.dict(os.environ, environment):
        spec = importlib.util.spec_from_file_location("sdk_config_test", PROJECT / "nca_sdk.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


class TrustConfigurationTests(unittest.TestCase):
    def test_container_sdk_uses_separate_public_trust_mount(self):
        module = load_sdk({"NCA_SDK_ROOT": "/sdk", "NCA_TRUST_ROOT": str(PROJECT / "nca-trust")})
        # Java and JAR installation is independently checked in the container.
        with tempfile.TemporaryDirectory() as directory:
            present = Path(directory) / "installed-dependency"
            present.touch()
            with patch.multiple(module, JAVA=present, PROVIDER=present, UTILITIES=present):
                self.assertTrue(module.production_sdk_available())
                self.assertEqual(module.PRODUCTION_TSA_ROOT.parent, PROJECT / "nca-trust")

    def test_missing_public_trust_mount_blocks_production_signing(self):
        with tempfile.TemporaryDirectory() as directory:
            module = load_sdk({"NCA_TRUST_ROOT": directory})
            self.assertFalse(module.production_sdk_available())

    def test_wrong_certificate_still_blocks_production_signing(self):
        module = load_sdk({"NCA_TRUST_ROOT": str(PROJECT / "nca-trust")})
        with tempfile.TemporaryDirectory() as directory:
            wrong = Path(directory) / "wrong.cer"
            wrong.write_bytes(b"not the pinned certificate")
            with patch.multiple(module, JAVA=wrong, PROVIDER=wrong, UTILITIES=wrong,
                                PRODUCTION_TSA_ROOT=wrong):
                self.assertFalse(module.production_sdk_available())


if __name__ == "__main__":
    unittest.main()
