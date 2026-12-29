"""Command-line interface for an independently operated TerraMind node."""
import argparse
import json
import sys
from pathlib import Path

from .ghcn import fetch, ingest, ingest_native, read_limited, replay
from .vault import Vault
from .native import fetch_native


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="TerraMind Barsack Foundation")
    parser.add_argument("--vault", type=Path, default=Path(".terramind-vault"))
    sub = parser.add_subparsers(dest="command", required=True)
    local = sub.add_parser("ingest-ghcn", help="Ingest existing GHCN-Daily files offline")
    local.add_argument("station")
    for name in ("stations", "daily", "version"):
        local.add_argument("--" + name, required=True, type=Path)
    fetch_cpp = sub.add_parser("fetch-ghcn-native", help="Fetch station(s) through the C++ Harvester")
    fetch_cpp.add_argument("stations", nargs="+")
    fetch_cpp.add_argument("--harvester", type=Path, default=Path("harvester/build/terramind_harvester"))
    fetch_cpp.add_argument("--quota-bytes", type=int, default=1024**3)
    fetch_cpp.add_argument("--concurrency", type=int, default=4)
    native = sub.add_parser("ingest-ghcn-harvest", help="Decode verified native NOAA acquisitions")
    native.add_argument("station")
    for name in ("stations", "daily", "version", "version-after"):
        native.add_argument("--" + name, required=True)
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
            case "fetch-ghcn-native":
                for station, address in fetch_native(vault, args.stations, args.harvester,
                                                     args.quota_bytes, args.concurrency):
                    print(station, address)
            case "ingest-ghcn-harvest":
                refs = {name: getattr(args, name) for name in
                        ("stations", "daily", "version", "version_after")}
                print(ingest_native(vault, args.station, refs))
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
                if manifest["schema"] != "terramind.snapshot.v1":
                    raise ValueError("Native acquisition is not a decoded observation snapshot")
                sys.stdout.buffer.write(vault.get(manifest["observations"]["sha256"]))
    except (ValueError, OSError, ArithmeticError) as error:
        print(f"TerraMind: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
