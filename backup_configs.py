"""Concurrent Cisco IOS configuration and version backups."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

import yaml

from common import (LOGGER, Credentials, Device, DeviceError,
                    add_common_arguments, atomic_write, device_session, now,
                    prepare_run, print_table, safe_error, show)


@dataclass(frozen=True)
class BackupResult:
    name: str
    ip: str
    status: str
    detail: str


def backup_device(device: Device, credentials: Credentials | None,
                  args: argparse.Namespace, directory: Path,
                  stamp: str, mode: str) -> BackupResult:
    """Collect both commands before writing the backup and version sidecar."""
    try:
        with device_session(device, credentials, args.known_hosts,
                            args.demo) as connection:
            config = show(connection, "show running-config")
            if config.strip().splitlines()[-1].strip() != "end":
                raise DeviceError(
                    "Running-config incomplete (end marker missing)")
            version = show(connection, "show version")
        stem = f"{device.name}_{stamp}_{mode.lower()}"
        cfg_path = directory / f"{stem}.cfg"
        version_path = directory / f"{stem}.version.txt"
        # Keep show version separate so it is not mistaken for configuration.
        atomic_write(cfg_path, config.rstrip() + "\n")
        try:
            atomic_write(version_path, version.rstrip() + "\n")
        except OSError:
            # Do not report a complete backup if companion metadata failed.
            LOGGER.error("%s %s: configuration saved, version file failed",
                         mode, device.name)
            raise DeviceError(
                f"Partial backup: {cfg_path.name} saved") from None
        LOGGER.info("%s %s: backup complete", mode, device.name)
        return BackupResult(device.name, device.ip, "OK", cfg_path.name)
    except Exception as exc:
        detail = safe_error(exc)
        LOGGER.error("%s %s: %s", mode, device.name, detail)
        return BackupResult(device.name, device.ip, "ERROR", detail)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_arguments(parser)
    args = parser.parse_args(argv)
    try:
        devices, credentials = prepare_run(args)
    except (ValueError, OSError, yaml.YAMLError) as exc:
        # YAML errors may contain file content; avoid dumping the raw error.
        detail = str(exc) if isinstance(exc, ValueError) else safe_error(exc)
        print(f"Setup error: {detail}")
        return 2
    started = now()
    mode = "DEMO" if args.demo else "LIVE"
    directory = args.output_dir / "backups" / started.strftime("%Y-%m-%d")
    stamp = started.strftime("%Y%m%d_%H%M%S_%f")
    print(f"{mode} | Cisco configuration backup | {len(devices)} devices")
    results = {}
    workers = min(args.workers, len(devices))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(backup_device, device, credentials, args,
                               directory, stamp, mode) for device in devices]
        for future in as_completed(futures):
            result = future.result()
            results[result.name] = result
    ordered = [results[device.name] for device in devices]
    print_table(["Device", "IP", "Status", "Backup / detail"],
                [[r.name, r.ip, r.status, r.detail] for r in ordered], 2)
    successful = sum(result.status == "OK" for result in ordered)
    print(f"Completed: {successful}/{len(ordered)} successful")
    print(f"Backups: {directory}")
    print(f"Log: {args.output_dir / 'logs' / 'automation.log'}")
    return 0 if successful == len(ordered) else 1


if __name__ == "__main__":
    raise SystemExit(main())
