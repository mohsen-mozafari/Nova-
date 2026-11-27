"""One-command acquisition profile for the project's real research universe.

It deliberately fails fast per source but continues with the remaining assets,
then writes a manifest index. Run on a machine with outbound network access.

Importing this module has no side effects; the CLI runs only under __main__.
"""
from __future__ import annotations
import argparse
from pathlib import Path
from historical_data_engine import AcquisitionSpec, acquire, write_manifest_index


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Acquire the TradingBot core historical research universe")
    p.add_argument('--start', required=True)
    p.add_argument('--end', required=True)
    p.add_argument('--resolution', default='60')
    p.add_argument('--output-dir', default='data/historical')
    p.add_argument('--skip-tse', action='store_true')
    p.add_argument('--skip-global', action='store_true')
    return p


def build_specs(a) -> list:
    specs = [
        AcquisitionSpec('nobitex', 'BTCUSDT', a.start, a.end, a.resolution),
        AcquisitionSpec('nobitex', 'BTCIRT', a.start, a.end, a.resolution),
        AcquisitionSpec('nobitex', 'ETHUSDT', a.start, a.end, a.resolution),
        AcquisitionSpec('nobitex', 'ETHIRT', a.start, a.end, a.resolution),
        AcquisitionSpec('nobitex', 'USDTIRT', a.start, a.end, a.resolution),
    ]
    if not a.skip_global:
        specs += [
            AcquisitionSpec('yahoo', 'GC=F', a.start, a.end, '1d'),
            AcquisitionSpec('yahoo', 'SI=F', a.start, a.end, '1d'),
            AcquisitionSpec('yahoo', 'DX-Y.NYB', a.start, a.end, '1d'),
        ]
    if not a.skip_tse:
        specs += [
            AcquisitionSpec('tse', 'عیار', a.start, a.end, '1d'),
            AcquisitionSpec('commodity', 'سیلور', a.start, a.end, '1d'),
        ]
    return specs


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    specs = build_specs(a)
    manifests = []
    failures = []
    for spec in specs:
        try:
            _, manifest, path = acquire(spec, a.output_dir)
            manifests.append(manifest)
            print(f'[OK] {spec.provider}:{spec.symbol} rows={manifest.rows} file={path}')
        except Exception as exc:
            failures.append({"provider": spec.provider, "symbol": spec.symbol, "resolution": spec.resolution, "error": str(exc)})
            print(f'[FAILED] {spec.provider}:{spec.symbol}: {exc}')
    idx = write_manifest_index(manifests, Path(a.output_dir) / 'manifest_index.json')
    print(f'Manifest index: {idx}')
    print(f'Completed: {len(manifests)}/{len(specs)}; failures={len(failures)}')
    if failures:
        print('[BLOCKED] Acquisition incomplete; research must not proceed with a partial universe.')
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
