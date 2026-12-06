#!/usr/bin/env python3
"""Fetch the exact D37AP dyld shared cache using remote APFS byte ranges.

The full IPSW and full filesystem DMG are not downloaded. The extractor reads
only the matching dyld cache files from the selected APFS image.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import urllib.request
from pathlib import Path
from typing import Any

PRODUCT_TYPE = "iPhone15,4"
BOARD_CONFIG = "D37AP"
TARGET_VERSION = "27.2.1"
TARGET_BUILD = "24B156"
FIRMWARE_API = f"https://api.ipsw.me/v4/device/{PRODUCT_TYPE}?type=ipsw"
CACHE_PATTERN = (
    r"^/System/Library/Caches/com\.apple\.dyld/"
    r"dyld_shared_cache_arm64e(\.[0-9]+|\.symbols)?$"
)
SYMBOL = "+[SBFCARenderer shouldUseXPCServiceForRendering]"
ARTIFACTS = Path("artifacts")
REPORT_PATH = ARTIFACTS / "d37ap-springboardfoundation-cache-audit.json"


def get_target_firmware() -> dict[str, Any]:
    request = urllib.request.Request(
        FIRMWARE_API,
        headers={"User-Agent": "Supernova-A16-SpringBoardFoundation-audit/1.0"},
    )
    with urllib.request.urlopen(request, timeout=45) as response:
        payload = json.load(response)

    matches = [
        item for item in payload.get("firmwares", [])
        if item.get("version") == TARGET_VERSION
        and item.get("buildid") == TARGET_BUILD
    ]
    if not matches:
        raise RuntimeError(
            f"{PRODUCT_TYPE} firmware {TARGET_VERSION} ({TARGET_BUILD}) "
            "was not listed by ipsw.me; refusing to substitute another build."
        )
    matches.sort(key=lambda item: bool(item.get("signed")), reverse=True)
    firmware = matches[0]
    url = firmware.get("url", "")
    if not url.startswith("https://"):
        raise RuntimeError("The exact target firmware entry did not provide an HTTPS URL.")
    return firmware


def run_command(args: list[str], log_path: Path) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(args, text=True, capture_output=True, check=False)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(
        "$ " + " ".join(args) + "\n\nSTDOUT:\n" + result.stdout
        + "\nSTDERR:\n" + result.stderr,
        encoding="utf-8",
    )
    return result


def locate_main_cache(output_dir: Path) -> Path | None:
    for candidate in output_dir.rglob("dyld_shared_cache_arm64e"):
        parts = candidate.parts
        suffix = ("System", "Library", "Caches", "com.apple.dyld", "dyld_shared_cache_arm64e")
        if len(parts) >= len(suffix) and tuple(parts[-len(suffix):]) == suffix:
            if candidate.is_file() and candidate.stat().st_size >= 1024 * 1024:
                return candidate
    return None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    firmware = get_target_firmware()
    url = str(firmware["url"])
    print(
        f"Target locked to {PRODUCT_TYPE} / {BOARD_CONFIG}, "
        f"iOS {TARGET_VERSION} ({TARGET_BUILD})."
    )
    print("Using remote APFS range extraction; the full IPSW is not downloaded.")

    attempts: list[dict[str, Any]] = []
    selected_cache: Path | None = None
    selected_root: Path | None = None
    selected_image: str | None = None

    # iPhone restore images can expose the system files through different
    # manifest-selected image classes. Try the normal filesystem first, then
    # the SystemOS image. Only accept the exact expected cache path.
    for image_kind in ("fs", "sys"):
        output_dir = ARTIFACTS / f"d37ap-dyld-cache-{image_kind}"
        output_dir.mkdir(parents=True, exist_ok=True)
        log_path = ARTIFACTS / f"extract-dyld-cache-{image_kind}.log"
        command = [
            "ipsw", "extract", "--remote", "--files", "--ranged",
            "--ranged-dmg", image_kind,
            "--device", PRODUCT_TYPE,
            "--pattern", CACHE_PATTERN,
            "--output", str(output_dir),
            url,
        ]
        result = run_command(command, log_path)
        cache = locate_main_cache(output_dir)
        attempt = {
            "image_kind": image_kind,
            "exit_code": result.returncode,
            "main_cache_found": cache is not None,
            "log": str(log_path),
        }
        attempts.append(attempt)
        if cache is not None:
            selected_cache = cache
            selected_root = cache.parents[4]
            selected_image = image_kind
            break

    if selected_cache is None or selected_root is None or selected_image is None:
        report = {
            "device": PRODUCT_TYPE,
            "board_config": BOARD_CONFIG,
            "ios_version": TARGET_VERSION,
            "build": TARGET_BUILD,
            "firmware_url": url,
            "status": "dyld_shared_cache_not_extracted",
            "attempts": attempts,
            "reason": (
                "Neither remote APFS image attempt produced the expected physical "
                "file /System/Library/Caches/com.apple.dyld/dyld_shared_cache_arm64e. "
                "Inspect the extraction logs; this can indicate an unsupported image "
                "layout, missing decryption material, or a different cache placement."
            ),
        }
        REPORT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        raise SystemExit(json.dumps(report, indent=2))

    with selected_cache.open("rb") as stream:
        magic = stream.read(16).decode("ascii", errors="replace")
    if not magic.startswith("dyld_v1") or "arm64e" not in magic:
        raise RuntimeError(
            f"Extracted file does not have the expected arm64e dyld cache magic: {magic!r}"
        )

    cache_dir = selected_cache.parent
    companion_files = sorted(
        path.name for path in cache_dir.iterdir()
        if path.is_file() and path.name.startswith("dyld_shared_cache_arm64e.")
    )
    cache_info = run_command(
        ["ipsw", "dyld", "info", "-l", "-s", str(selected_cache)],
        ARTIFACTS / "d37ap-dyld-cache-info.log",
    )

    patcher = os.environ.get("FSPATCHER_BINARY")
    if not patcher or not Path(patcher).is_file():
        raise RuntimeError("FSPATCHER_BINARY does not point to a built inferno-fs-patcher binary.")

    patcher_result = run_command(
        [
            patcher,
            "--cache-root", str(selected_root),
            "--audit-springboardfoundation",
        ],
        ARTIFACTS / "d37ap-springboardfoundation-patcher-audit.log",
    )

    report = {
        "device": PRODUCT_TYPE,
        "board_config": BOARD_CONFIG,
        "ios_version": TARGET_VERSION,
        "build": TARGET_BUILD,
        "firmware_url": url,
        "selected_image": selected_image,
        "cache_root": str(selected_root),
        "main_cache": str(selected_cache),
        "main_cache_size": selected_cache.stat().st_size,
        "main_cache_sha256": sha256_file(selected_cache),
        "cache_magic": magic,
        "expected_symbol": SYMBOL,
        "companion_cache_files": companion_files,
        "dyld_info_exit_code": cache_info.returncode,
        "patcher_audit_exit_code": patcher_result.returncode,
        "patcher_audit_status": "passed" if patcher_result.returncode == 0 else "not_resolved",
        "patcher_audit_log": "artifacts/d37ap-springboardfoundation-patcher-audit.log",
        "attempts": attempts,
        "interpretation": (
            "A passed patcher audit means the patcher's own CacheAnalyser found "
            "SpringBoardFoundation and resolved its required symbol in this cache. "
            "A nonzero audit is diagnostic evidence, not proof by itself that the "
            "framework or symbol is absent; inspect the full log. Neither outcome "
            "proves SpringBoard runtime boot."
        ),
    }
    REPORT_PATH.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))

    # Extraction succeeded, so preserve the artifact even if the symbol audit
    # returned nonzero. The report and log carry that result for diagnosis.


if __name__ == "__main__":
    main()
