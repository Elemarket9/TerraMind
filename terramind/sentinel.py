"""Sentinel scientific catalogue, acquisition, decoding and evidence replay CLI."""

import argparse
import json
import os
from pathlib import Path

from . import sentinel_source as source
from .vault import Vault


def query_args(p):
    p.add_argument("--lane", choices=source.COLLECTIONS, required=True)
    p.add_argument("--start", required=True, help="UTC YYYY-MM-DDTHH:MM:SSZ")
    p.add_argument("--end", required=True, help="UTC YYYY-MM-DDTHH:MM:SSZ")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--family", help="Optional supported product family; see docs")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--vault", type=Path, required=True)
    sub = p.add_subparsers(dest="command", required=True)
    q = sub.add_parser("catalog")
    query_args(q)
    q.add_argument("--timeout", type=int, default=25)
    q = sub.add_parser("catalog-replay")
    query_args(q)
    q.add_argument("page")
    q = sub.add_parser("download")
    query_args(q)
    q.add_argument("page")
    q.add_argument("product")
    q.add_argument("--member")
    q.add_argument("--max-bytes", type=int, default=source.MAX_DOWNLOAD)
    q.add_argument("--max-total-bytes", type=int, default=2 * 1024**3)
    q.add_argument("--timeout", type=int, default=120)
    q.add_argument("--sha256")
    q = sub.add_parser("decode-raster")
    q.add_argument("acquisition")
    q.add_argument("--metadata", type=Path, required=True)
    q.add_argument("--quality-acquisition")
    q = sub.add_parser(
        "decode-earthsearch", help="Decode public Sentinel-2 COGs using archived STAC calibration"
    )
    q.add_argument("stac_acquisition")
    q.add_argument("item")
    q.add_argument("asset")
    q.add_argument("acquisition")
    q.add_argument("quality_acquisition")
    q.add_argument(
        "--window", type=int, nargs=4, required=True, metavar=("ROW", "COL", "HEIGHT", "WIDTH")
    )
    q = sub.add_parser("decode-netcdf")
    q.add_argument("acquisition")
    q.add_argument(
        "product", choices=("s3-slstr-sst", "s3-l2p-sla", "s5p-no2", "s6-l2p-sla", "s6-p4-l2-ssha")
    )
    q.add_argument("--member")
    q.add_argument("--start-row", type=int, default=0)
    q.add_argument("--count", type=int)
    q = sub.add_parser("decode-pod")
    q.add_argument("acquisition")
    q.add_argument("--member")
    q = sub.add_parser("analyze-raster")
    q.add_argument("target")
    q.add_argument("history", nargs="+")
    q.add_argument("--min-history", type=int, default=3)
    q.add_argument("--threshold", default="4")
    q = sub.add_parser("replay")
    q.add_argument("address")
    args = p.parse_args()
    v = Vault(args.vault)
    if args.command in ("catalog", "catalog-replay", "download"):
        query = source.Query(args.lane, args.start, args.end, args.limit, args.family)
        if args.command == "catalog":
            result = source.search(v, query, timeout=args.timeout)
        elif args.command == "catalog-replay":
            result = source.replay(v, query, args.page)
        else:
            result = source.retrieve(
                v,
                query,
                args.page,
                args.product,
                token=os.getenv("CDSE_ACCESS_TOKEN"),
                member=args.member,
                max_bytes=args.max_bytes,
                timeout=args.timeout,
                expected_sha256=args.sha256,
                max_total_bytes=args.max_total_bytes,
            )
    elif args.command == "decode-raster":
        from . import sentinel_raster

        if args.metadata.stat().st_size > 64 * 1024:
            p.error("metadata file too large")
        result = sentinel_raster.decode(
            v,
            args.acquisition,
            json.loads(args.metadata.read_bytes()),
            quality_acquisition=args.quality_acquisition,
        )
    elif args.command == "decode-earthsearch":
        from . import sentinel_raster

        metadata = sentinel_raster.earthsearch_metadata(
            v, args.stac_acquisition, args.item, args.asset, window=args.window
        )
        result = sentinel_raster.decode(v, args.acquisition, metadata, args.quality_acquisition)
    elif args.command == "decode-netcdf":
        from . import sentinel_netcdf

        result = sentinel_netcdf.decode(
            v,
            args.acquisition,
            args.product,
            member=args.member,
            start=args.start_row,
            count=args.count,
        )
    elif args.command == "decode-pod":
        from . import sentinel_pod

        result = sentinel_pod.decode(v, args.acquisition, member=args.member)
    elif args.command == "analyze-raster":
        from . import sentinel_raster

        result = sentinel_raster.analyze(
            v, args.target, args.history, min_history=args.min_history, threshold=args.threshold
        )
    else:
        manifest = v.verify(args.address)
        schema = manifest["schema"]
        if schema in ("terramind.sentinel-raster.v1", "terramind.sentinel-raster-analysis.v1"):
            from . import sentinel_raster

            result = sentinel_raster.replay(v, args.address)
        elif schema == "terramind.sentinel-netcdf.v1":
            from . import sentinel_netcdf

            result = sentinel_netcdf.replay(v, args.address)
        elif schema == "terramind.sentinel-pod.v1":
            from . import sentinel_pod

            result = sentinel_pod.replay(v, args.address)
        else:
            p.error("unsupported Sentinel science manifest")
    print(result if isinstance(result, str) else json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
