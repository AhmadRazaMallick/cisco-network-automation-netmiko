"""Collect Cisco IOS NOC health metrics and export a daily CSV report."""

from __future__ import annotations

import argparse
import csv
import io
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

import yaml

from common import (LOGGER, CommandError, Credentials, Device,
                    add_common_arguments, atomic_write, device_session,
                    interface_key, now, prepare_run, print_table, safe_error,
                    show)

FIELDS = [
    "timestamp", "mode", "device", "ip", "role", "site", "status",
    "cpu_5sec_pct", "cpu_1min_pct", "cpu_5min_pct", "processor_memory_pct",
    "interfaces_up", "interfaces_down", "interfaces_admin_down",
    "monitored_interfaces_failed", "ospf_full_count", "ospf_status",
    "hsrp_group_count", "hsrp_status", "issues",
]


def parse_cpu(output: str) -> tuple[int, int, int]:
    match = re.search(r"CPU utilization for five seconds:\s*(\d+)%"
                      r"(?:/\d+%)?;\s*one minute:\s*(\d+)%"
                      r";\s*five minutes:\s*(\d+)%", output, re.I)
    if not match:
        raise ValueError("CPU summary not recognized")
    values = tuple(map(int, match.groups()))
    if any(value > 100 for value in values):
        raise ValueError("Invalid CPU percentages")
    return values


def parse_memory(output: str) -> float:
    """Calculate used/total for IOS processor pool, not whole-system RAM."""
    match = re.search(r"^\s*Processor\s+\S+\s+(\d+)\s+(\d+)\s+(\d+)",
                      output, re.M | re.I)
    if not match:
        raise ValueError("Processor memory pool not recognized")
    total, used, free = map(int, match.groups())
    if total <= 0 or used > total or free > total:
        raise ValueError("Invalid processor memory counters")
    return round(100 * used / total, 1)


def parse_interfaces(output: str) -> dict[str, tuple[str, str]]:
    """Return name -> (administrative/operational status, line protocol)."""
    if not re.search(r"^\s*Interface\s+IP-Address\s+OK\?", output, re.M):
        raise ValueError("Interface table header not recognized")
    interfaces = {}
    for line in output.splitlines():
        if not line.strip() or re.match(r"\s*Interface\s+IP-Address", line):
            continue
        match = re.fullmatch(r"\s*(\S+)\s+\S+\s+(?:YES|NO)\s+\S+\s+"
                             r"(.+?)\s+(\S+)\s*", line, re.I)
        if not match:
            raise ValueError("Interface table row not recognized")
        name, status, protocol = match.groups()
        interfaces[interface_key(name)] = (status.lower(), protocol.lower())
    if not interfaces:
        raise ValueError("No interfaces returned")
    return interfaces


def parse_ospf(output: str) -> dict[str, list[str]]:
    """Return states by router ID; keep all adjacencies for duplicate IDs."""
    if not output.strip() or re.search(
            r"OSPF (?:is )?not (?:enabled|running|configured)", output, re.I):
        return {}
    neighbors = {}
    for line in output.splitlines():
        if not line.strip() or re.match(r"\s*Neighbor ID\s+Pri\s+State", line):
            continue
        match = re.match(r"\s*(\d+\.\d+\.\d+\.\d+)\s+\d+\s+"
                         r"([A-Z0-9-]+)(?:/\s*\S+)?\s+", line, re.I)
        if not match:
            raise ValueError("OSPF neighbor row not recognized")
        router_id, state = match.groups()
        neighbors.setdefault(router_id, []).append(state.upper())
    return neighbors


def parse_hsrp(output: str) -> dict[tuple[str, int], tuple[str, str, str]]:
    """Accept optional P (preempt) column in IOS standby brief rows."""
    if not output.strip() or re.search(
            r"HSRP (?:is )?not (?:enabled|running|configured)", output, re.I):
        return {}
    groups = {}
    for line in output.splitlines():
        if (not line.strip() or re.match(r"\s*P\s+indicates", line, re.I)
                or re.match(r"\s*Interface\s+Grp\s+Pri", line, re.I)):
            continue
        match = re.fullmatch(r"\s*(\S+)\s+(\d+)\s+\d+\s+(?:P\s+)?"
                             r"(\S+)\s+(\S+)\s+(\S+)\s+\S+\s*", line)
        if not match:
            raise ValueError("HSRP group row not recognized")
        name, group, state, active, standby = match.groups()
        groups[(interface_key(name), int(group))] = (
            state.lower(), active.lower(), standby.lower())
    return groups


def new_row(device: Device, timestamp: str, mode: str) -> dict:
    row = dict.fromkeys(FIELDS, "")
    row.update(timestamp=timestamp, mode=mode, device=device.name,
               ip=device.ip, role=device.role, site=device.site, status="OK",
               ospf_status="UNKNOWN", hsrp_status="UNKNOWN")
    return row


def audit_device(device: Device, credentials: Credentials | None,
                 args: argparse.Namespace, timestamp: str, mode: str) -> dict:
    """Keep partial measurements and mark unavailable checks UNKNOWN."""
    row = new_row(device, timestamp, mode)
    issues = []
    severity = {"OK": 0, "WARN": 1, "UNKNOWN": 2, "ERROR": 3}

    def flag(level: str, message: str) -> None:
        if severity[level] > severity[row["status"]]:
            row["status"] = level
        issues.append(message)

    def collect(connection, command, parser, optional=False):
        try:
            return parser(show(connection, command, allow_empty=optional or
                               command in ("show ip ospf neighbor",
                                           "show standby brief")))
        except CommandError as exc:
            if optional and exc.reason == "unsupported command":
                return {}
            flag("UNKNOWN", str(exc))
        except ValueError as exc:
            flag("UNKNOWN", f"{command}: {exc}")
        # Transport exceptions propagate to device_session for classification.
        return None

    try:
        with device_session(device, credentials, args.known_hosts,
                            args.demo) as connection:
            cpu = collect(connection, "show processes cpu sorted", parse_cpu)
            if cpu is not None:
                (row["cpu_5sec_pct"], row["cpu_1min_pct"],
                 row["cpu_5min_pct"]) = cpu
                if cpu[2] >= args.cpu_threshold:
                    flag("WARN", f"CPU 5-min {cpu[2]}% >= "
                         f"{args.cpu_threshold}%")

            memory = collect(connection, "show memory statistics",
                             parse_memory)
            if memory is not None:
                row["processor_memory_pct"] = memory
                if memory >= args.memory_threshold:
                    flag("WARN", f"Processor memory {memory}% >= "
                         f"{args.memory_threshold}%")

            interfaces = collect(connection, "show ip interface brief",
                                 parse_interfaces)
            if interfaces is not None:
                row["interfaces_up"] = sum(v == ("up", "up")
                                           for v in interfaces.values())
                row["interfaces_admin_down"] = sum(
                    v[0] == "administratively down"
                    for v in interfaces.values())
                row["interfaces_down"] = (
                    len(interfaces) - row["interfaces_up"]
                    - row["interfaces_admin_down"])
                failed = []
                for name in device.monitored_interfaces:
                    state = interfaces.get(interface_key(name))
                    if state != ("up", "up"):
                        failed.append(name)
                        flag("UNKNOWN" if state is None else "WARN",
                             f"Required interface {name}: " +
                             ("not found" if state is None
                              else "/".join(state)))
                row["monitored_interfaces_failed"] = "; ".join(failed)

            ospf = collect(connection, "show ip ospf neighbor", parse_ospf,
                           optional=not device.ospf_full_neighbors)
            if ospf is not None:
                row["ospf_full_count"] = sum(state == "FULL" for states in
                                             ospf.values() for state in states)
                problems = []
                for router_id in device.ospf_full_neighbors:
                    if "FULL" not in ospf.get(router_id, []):
                        problems.append(
                            f"Expected OSPF neighbor {router_id} not FULL")
                for router_id, states in ospf.items():
                    for state in states:
                        if state not in {"FULL", "2WAY", "2-WAY"}:
                            problems.append(
                                f"OSPF neighbor {router_id}: {state}")
                for problem in dict.fromkeys(problems):
                    flag("WARN", problem)
                row["ospf_status"] = (
                    "WARN" if problems else "OK" if
                    ospf or device.ospf_full_neighbors else "N/A")

            hsrp = collect(connection, "show standby brief", parse_hsrp,
                           optional=not device.hsrp_groups)
            if hsrp is not None:
                row["hsrp_group_count"] = len(hsrp)
                problems = []
                expected = {(interface_key(name), group) for name, group in
                            device.hsrp_groups}
                for key in sorted(expected - hsrp.keys()):
                    problems.append(
                        f"Expected HSRP {key[0]} group {key[1]} missing")
                for key, (state, active, standby) in hsrp.items():
                    if state not in {"active", "standby"}:
                        problems.append(
                            f"HSRP {key[0]} group {key[1]}: {state}")
                    elif key in expected and (
                            active == "unknown" or standby == "unknown"
                            or (state == "active" and active != "local")
                            or (state == "standby" and standby != "local")):
                        problems.append(
                            f"HSRP {key[0]} group {key[1]}: "
                            "peer/state mismatch")
                for problem in problems:
                    flag("WARN", problem)
                row["hsrp_status"] = ("WARN" if problems else "OK" if
                                      hsrp or expected else "N/A")
    except Exception as exc:
        flag("ERROR", safe_error(exc))
    row["issues"] = " | ".join(issues)
    log = LOGGER.info if row["status"] == "OK" else LOGGER.warning
    if row["status"] == "ERROR":
        log = LOGGER.error
    log("%s %s: %s %s", mode, device.name, row["status"], row["issues"])
    return row


def percentage(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "Enter a whole number from 1 to 100") from exc
    if not 1 <= number <= 100:
        raise argparse.ArgumentTypeError("Enter a whole number from 1 to 100")
    return number


def csv_cell(value):
    """Prevent inventory-derived formula injection in spreadsheet software."""
    if isinstance(value, str) and value.lstrip().startswith(
            ("=", "+", "-", "@")):
        return "'" + value
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_arguments(parser)
    parser.add_argument("--cpu-threshold", type=percentage, default=80)
    parser.add_argument("--memory-threshold", type=percentage, default=80)
    args = parser.parse_args(argv)
    try:
        devices, credentials = prepare_run(args)
    except (ValueError, OSError, yaml.YAMLError) as exc:
        detail = str(exc) if isinstance(exc, ValueError) else safe_error(exc)
        print(f"Setup error: {detail}")
        return 2
    started = now()
    timestamp = started.isoformat(timespec="seconds")
    mode = "DEMO" if args.demo else "LIVE"
    report = args.output_dir / "reports" / f"noc_health_{started:%Y-%m-%d}.csv"
    # A demo run must not silently replace a live report (or vice versa).
    if report.exists():
        try:
            with report.open(encoding="utf-8", newline="") as handle:
                old_modes = {row.get("mode") for row in csv.DictReader(handle)}
            if old_modes != {mode}:
                print("Report mode differs or is unreadable; use --output-dir "
                      "to keep demo and live reports separate.")
                return 2
        except (OSError, csv.Error, UnicodeError):
            print("Cannot inspect existing report; "
                  "use a separate --output-dir.")
            return 2
    print(f"{mode} | NOC health check | {len(devices)} devices")
    rows = {}
    workers = min(args.workers, len(devices))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(audit_device, device, credentials, args,
                               timestamp, mode) for device in devices]
        for future in as_completed(futures):
            row = future.result()
            rows[row["device"]] = row
    ordered = [rows[device.name] for device in devices]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows({key: csv_cell(value) for key, value in row.items()}
                     for row in ordered)
    try:
        atomic_write(report, buffer.getvalue())
    except OSError:
        LOGGER.error("%s: CSV report write failed", mode)
        print("ERROR: Could not write the CSV report.")
        return 2
    def pct(value):
        return f"{value}%" if value != "" else "-"

    print_table(["Device", "Status", "CPU 5m", "Memory", "OSPF", "HSRP"],
                [[row["device"], row["status"], pct(row["cpu_5min_pct"]),
                  pct(row["processor_memory_pct"]), row["ospf_status"],
                  row["hsrp_status"]] for row in ordered], 1)
    for row in ordered:
        if row["issues"]:
            print(f'{row["device"]}: {row["issues"]}')
    counts = " | ".join(
        f"{status}: {sum(r['status'] == status for r in ordered)}"
        for status in ("OK", "WARN", "UNKNOWN", "ERROR"))
    print(counts)
    print(f"Report: {report}")
    print(f"Log: {args.output_dir / 'logs' / 'automation.log'}")
    return 0 if all(row["status"] == "OK" for row in ordered) else 1


if __name__ == "__main__":
    raise SystemExit(main())
