"""Command-line interface for an independently operated TerraMind node."""
import argparse
import json
import sys
from pathlib import Path

from .ghcn import fetch, ingest, read_limited, replay
from .vault import Vault


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="TerraMind Barsack Foundation")
    parser.add_argument("--vault", type=Path, default=Path(".terramind-vault"))
    sub = parser.add_subparsers(dest="command", required=True)
    local = sub.add_parser("ingest-ghcn", help="Ingest existing GHCN-Daily files offline")
    local.add_argument("station")
    for name in ("stations", "daily", "version"):
        local.add_argument("--" + name, required=True, type=Path)
    online = sub.add_parser("fetch-ghcn", help="Download a public station from NOAA")
    online.add_argument("station")
    for name in ("verify", "manifest", "observations", "replay"):
        sub.add_parser(name).add_argument("snapshot")
    args = parser.parse_args(argv)
    vault = Vault(args.vault)
    try:
        match args.command:
            case "ingest-ghcn":
                address = ingest(vault, args.station, *(read_limited(getattr(args, key))
                                                         for key in ("stations", "daily", "version")))
                print(address)
            case "fetch-ghcn":
                print(fetch(vault, args.station))
            case "verify":
                vault.verify(args.snapshot)
                print("Verified:", args.snapshot)
            case "replay":
                print("Reproduced:", replay(vault, args.snapshot))
            case "manifest":
                print(json.dumps(vault.manifest(args.snapshot), indent=2, ensure_ascii=False))
            case "observations":
                manifest = vault.verify(args.snapshot)
                sys.stdout.buffer.write(vault.get(manifest["observations"]["sha256"]))
    except (ValueError, OSError, ArithmeticError) as error:
        print(f"TerraMind: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
