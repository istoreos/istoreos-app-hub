import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import probe_registry


class Response(io.BytesIO):
    def __init__(self, payload, digest=None):
        raw = json.dumps(payload).encode()
        super().__init__(raw)
        self.headers = {}
        if digest:
            self.headers["Docker-Content-Digest"] = digest


def digest(payload):
    return "sha256:" + hashlib.sha256(json.dumps(payload).encode()).hexdigest()


class RegistryIntegrity(unittest.TestCase):
    def fixture(self, missing_arch=False, corrupt_config=False, corrupt_header=False):
        payloads = {}
        descriptors = []
        for arch in ("amd64", "arm64"):
            config = {"architecture": arch, "os": "linux", "config": {"User": ""}}
            config_digest = digest(config)
            payloads["blobs/" + config_digest] = config
            manifest = {"config": {"digest": config_digest}, "layers": [{"size": 42}]}
            manifest_digest = digest(manifest)
            payloads["manifests/" + manifest_digest] = manifest
            descriptors.append({"digest": manifest_digest, "platform": {"os": "linux", "architecture": arch}})
            if corrupt_config and arch == "amd64":
                payloads["blobs/" + config_digest] = {**config, "config": {"User": "changed"}}
        index = {"manifests": descriptors[:1] if missing_arch else descriptors}
        for tag in ("1.0.3b8", "1.0.3b8-full"):
            payloads["manifests/" + tag] = index

        def urlopen(request, timeout):
            url = request if isinstance(request, str) else request.full_url
            if "/token?" in url:
                return Response({"token": "fixture-token"})
            key = url.split("/v2/tencentcloud/octop/", 1)[1]
            data = payloads[key]
            return Response(data, "sha256:" + "0" * 64 if corrupt_header else digest(data))
        return urlopen

    def execute(self, **kwargs):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "lock.json"
            with patch.object(sys, "argv", ["probe_registry", "--output", str(output)]), \
                 patch("probe_registry.urllib.request.urlopen", side_effect=self.fixture(**kwargs)):
                probe_registry.main()
            return json.loads(output.read_text())

    def test_records_both_profiles_and_platforms(self):
        result = self.execute()
        self.assertEqual(set(result["profiles"]), {"lite", "full"})
        for profile in result["profiles"].values():
            self.assertEqual(set(profile["platforms"]), {"amd64", "arm64"})
            self.assertEqual(profile["platforms"]["arm64"]["compressed_layer_bytes"], 42)

    def test_missing_architecture_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Missing or ambiguous"):
            self.execute(missing_arch=True)

    def test_config_digest_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Content differs"):
            self.execute(corrupt_config=True)

    def test_advertised_digest_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Registry digest differs"):
            self.execute(corrupt_header=True)


if __name__ == "__main__":
    unittest.main()
