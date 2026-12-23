"""SPDX 2.3 SBOM of a stack, generated from the pins and the manifest."""
from __future__ import annotations

import re


def _spdx_id(name: str) -> str:
    return "SPDXRef-" + re.sub(r"[^A-Za-z0-9.-]", "-", name)


def make_sbom(pins: dict, manifest: dict, created: str) -> dict:
    """`created` is an RFC 3339 UTC time (the tag commit's time, so the file is reproducible)."""
    from .pins import shipped_sources
    stack = manifest["stack"]
    groups_of: dict[str, set[str]] = {}
    for platform, info in manifest["platforms"].items():
        for group, asset in info["assets"].items():
            for entry in asset.get("packages", []):
                groups_of.setdefault(entry.split(" ")[0].lower(), set()).add(f"{platform}/{group}")
    packages = []
    relationships = []
    shipped = {g for info in manifest["platforms"].values() for g in info["assets"]}
    for s in shipped_sources(pins, shipped):
        if s["kind"] == "build-input":
            continue
        entry = {
            "SPDXID": _spdx_id(s["name"]),
            "name": s["name"],
            "versionInfo": s["version"],
            "downloadLocation": s["url"],
            "filesAnalyzed": False,
            "licenseConcluded": pins["licenses"].get(s["name"], "NOASSERTION"),
            "licenseDeclared": pins["licenses"].get(s["name"], "NOASSERTION"),
            "copyrightText": "NOASSERTION",
        }
        if s["alg"] in ("sha256", "sha512"):
            entry["checksums"] = [{"algorithm": s["alg"].upper(), "checksumValue": s["hash"].lower()}]
        else:
            entry["sourceInfo"] = f"git commit {s['hash']}"
        if s["name"] in groups_of:
            entry["comment"] = "groups: " + ", ".join(sorted(groups_of[s["name"]]))
        packages.append(entry)
        relationships.append({"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES",
                              "relatedSpdxElement": entry["SPDXID"]})
    return {
        "spdxVersion": "SPDX-2.3",
        "dataLicense": "CC0-1.0",
        "SPDXID": "SPDXRef-DOCUMENT",
        "name": f"prism-rt-deps-{stack}",
        "documentNamespace": f"https://github.com/{pins['repository']}/releases/{stack}/sbom",
        "creationInfo": {"created": created, "creators": ["Tool: prism-rt-deps package.py"]},
        "packages": packages,
        "relationships": relationships,
    }
