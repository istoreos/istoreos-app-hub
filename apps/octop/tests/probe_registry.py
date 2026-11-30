#!/usr/bin/env python3
"""Resolve and verify Octop release manifests without printing registry tokens."""

import argparse
import hashlib
import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


REPOSITORY = "tencentcloud/octop"
ACCEPT = ", ".join((
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="1.0.3b8")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with urllib.request.urlopen(
        "https://ghcr.io/token?service=ghcr.io&scope=repository:"
        + REPOSITORY + ":pull", timeout=30,
    ) as response:
        token = json.load(response)["token"]

    def get(kind, reference, expected=None):
        request = urllib.request.Request(
            f"https://ghcr.io/v2/{REPOSITORY}/{kind}/{reference}",
            headers={"Authorization": "Bearer " + token, "Accept": ACCEPT},
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read()
            digest = "sha256:" + hashlib.sha256(raw).hexdigest()
            advertised = response.headers.get("Docker-Content-Digest")
            if expected and digest != expected:
                raise ValueError("Content differs from requested digest")
            if advertised and advertised != digest:
                raise ValueError("Registry digest differs from content")
            return json.loads(raw), digest

    result = {
        "schema_version": 1,
        "version": args.version,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "repository": "ghcr.io/" + REPOSITORY,
        "profiles": {},
    }
    for profile, suffix in (("lite", ""), ("full", "-full")):
        tag = args.version + suffix
        index, index_digest = get("manifests", tag)
        entry = {"tag": tag, "index_digest": index_digest, "platforms": {}}
        for architecture in ("amd64", "arm64"):
            matches = [m for m in index["manifests"]
                       if m.get("platform", {}).get("os") == "linux"
                       and m["platform"].get("architecture") == architecture]
            if len(matches) != 1:
                raise ValueError(f"Missing or ambiguous linux/{architecture}")
            manifest, digest = get("manifests", matches[0]["digest"], matches[0]["digest"])
            config, config_digest = get("blobs", manifest["config"]["digest"], manifest["config"]["digest"])
            if config["architecture"] != architecture or config["os"] != "linux":
                raise ValueError("Image configuration platform mismatch")
            image = config.get("config", {})
            entry["platforms"][architecture] = {
                "digest": digest,
                "reference": result["repository"] + ":" + tag + "@" + digest,
                "config_digest": config_digest,
                "compressed_layer_bytes": sum(layer["size"] for layer in manifest["layers"]),
                "user": image.get("User", ""),
                "entrypoint": image.get("Entrypoint"),
                "cmd": image.get("Cmd"),
                "labels": image.get("Labels", {}),
                "created": config.get("created"),
            }
        result["profiles"][profile] = entry
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print("Verified lite/full manifests, configurations and both platforms: " + str(args.output))


if __name__ == "__main__":
    main()
