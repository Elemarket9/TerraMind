"""Drive the C++ Harvester; Python coordinates, native code transfers bytes."""

from pathlib import Path
import subprocess

from .ghcn import BASE, MAX_INPUT, ingest_native, validate_station
from .vault import Vault


def acquire_ghcn(
    vault: Vault, stations: list[str], harvester: Path, quota_bytes: int, concurrency: int
) -> list[tuple[str, dict[str, str]]]:
    """Archive full provider-native inputs before performing any decoding."""
    if not 1 <= len(stations) <= 64 or len(stations) != len(set(stations)):
        raise ValueError("Choose 1 to 64 distinct station IDs")
    for station in stations:
        validate_station(station)
    if not 1 <= concurrency <= 16 or not 1 <= quota_bytes <= 2**63 - 1:
        raise ValueError("Invalid concurrency or quota")
    command = [
        str(harvester.resolve()),
        "--vault",
        str(vault.root.resolve()),
        "--provider",
        "NOAA-GHCN-Daily",
        "--version",
        "unknown",
        "--format",
        "ghcn-native-text",
        "--rights",
        "source-terms-review-required",
        "--level",
        "provider-native-dataset-file",
        "--max-bytes",
        str(MAX_INPUT),
        "--quota-bytes",
        str(quota_bytes),
        "--concurrency",
        str(concurrency),
    ]

    def acquire(urls: list[str]) -> dict[str, str]:
        args = command + [arg for url in urls for arg in ("--url", url)]
        proc = subprocess.run(args, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise ValueError(f"Native acquisition incomplete: {proc.stderr.strip()}")
        found = {}
        for address in proc.stdout.splitlines():
            record = vault.verify(address)
            if (
                record.get("schema") != "terramind.acquisition.v1"
                or record["source_uri"] not in urls
                or record["source_uri"] in found
            ):
                raise ValueError("Unexpected native acquisition record")
            found[record["source_uri"]] = address
        if found.keys() != set(urls):
            raise ValueError("Native acquisition did not return every requested source")
        return found

    version_url = BASE + "ghcnd-version.txt"
    station_url = BASE + "ghcnd-stations.txt"
    before = acquire([version_url])[version_url]
    daily_urls = {station: BASE + "all/" + station + ".dly" for station in stations}
    sources = acquire([station_url, *daily_urls.values()])
    after = acquire([version_url])[version_url]
    # Validate version consistency even if the requested station list changes later.
    if vault.manifest(before)["sha256"] != vault.manifest(after)["sha256"]:
        raise ValueError("Provider version changed during acquisition; retry")
    return [
        (
            station,
            {
                "version": before,
                "version_after": after,
                "stations": sources[station_url],
                "daily": sources[daily_urls[station]],
            },
        )
        for station in stations
    ]


def fetch_native(
    vault: Vault, stations: list[str], harvester: Path, quota_bytes: int, concurrency: int
) -> list[tuple[str, str]]:
    return [
        (station, ingest_native(vault, station, acquisitions))
        for station, acquisitions in acquire_ghcn(
            vault, stations, harvester, quota_bytes, concurrency
        )
    ]
