#!/usr/bin/env python3
"""Download the pinned bun binary for this Linux machine, verified, using only the stdlib."""

from __future__ import annotations

import base64
import glob
import hashlib
import io
import os
from pathlib import Path
import platform
import sys
import tarfile
import urllib.request


VERSION = "1.4.5"
REGISTRY = "https://registry.npmjs.org"
# (machine, musl) → npm package and its published sha512 integrity. x86-64 uses the
# baseline builds, which run on CPUs without AVX2.
BUILDS = {
    ("x86_64", False): ("bun-linux-x64-baseline", "s8yMwYcFnnrA178gji0gZbkE2WVDej/Ti1x770oPfihxyRxSMNhGhiAQNXV53aDeraZxksdvKV/RAdQBCd0qPA=="),
    ("x86_64", True): ("bun-linux-x64-musl-baseline", "cWJhU8h0+MiUgpSt99sQhjxLIIosKEcKYdtKddohokUvAuN6jKOy7g7+QDTZTXtwHxz93wL3BX+L6wXVPDUH3A=="),
    ("aarch64", False): ("bun-linux-aarch64", "4BXmsSKnjOrlGWqZV4x/oWa7AVoR+B6lCXddMzOAXBIm3t50eslg9wb66gmtW1AamEQ1l1CDvmmruysEhqOWMg=="),
    ("aarch64", True): ("bun-linux-aarch64-musl", "XCNc+WvvMAdNNb+OWTogpy+N9wm62fkVeEVLb6how0RZhW5LPi6c7BlkeVCuWps7XjEl2saFpHFa20/1E+PAHg=="),
}


def select(machine: str, musl: bool) -> tuple[str, str]:
    machine = {"amd64": "x86_64", "arm64": "aarch64"}.get(machine.lower(), machine.lower())
    try:
        return BUILDS[machine, musl]
    except KeyError:
        raise ValueError(f"no pinned bun build for {machine}") from None


def extract(archive: bytes, integrity: str, destination: Path) -> None:
    if base64.b64encode(hashlib.sha512(archive).digest()).decode() != integrity:
        raise ValueError("downloaded bun does not match its pinned sha512")
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as package:
        content = package.extractfile("package/bin/bun").read()
    destination.write_bytes(content)
    destination.chmod(0o755)


def main() -> None:
    destination = Path(sys.argv[1])
    try:
        name, integrity = select(platform.machine(), bool(glob.glob("/lib/ld-musl-*")))
        url = f"{os.environ.get('CHRONICLE_NPM_REGISTRY', REGISTRY).rstrip('/')}/@oven/{name}/-/{name}-{VERSION}.tgz"
        print(f"podman-install: no bun in the container; downloading a temporary {name} {VERSION}.", file=sys.stderr)
        with urllib.request.urlopen(url, timeout=120) as response:
            extract(response.read(), integrity, destination)
    except (ValueError, OSError, KeyError, tarfile.TarError) as error:
        sys.exit(f"podman-install: could not fetch bun: {error}; install bun in the container or pass --bun.")


if __name__ == "__main__":
    main()
