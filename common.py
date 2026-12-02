"""Shared inventory, credentials, SSH, logging and output utilities."""

from __future__ import annotations

import argparse
import getpass
import ipaddress
import logging
import os
import re
import sys
import tempfile
import warnings
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
LOGGER = logging.getLogger("network_automation")


@dataclass(frozen=True)
class Device:
    """Validated inventory item; it intentionally contains no credentials."""

    name: str
    ip: str
    device_type: str
    role: str
    site: str
    monitored_interfaces: tuple[str, ...]
    ospf_full_neighbors: tuple[str, ...]
    hsrp_groups: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class Credentials:
    username: str = field(repr=False)
    password: str = field(repr=False)
    secret: str = field(repr=False)


class DeviceError(Exception):
    """Safe, credential-free failure description for logs and reports."""


class CommandError(DeviceError):
    def __init__(self, command: str, reason: str):
        self.reason = reason
        super().__init__(f"{command}: {reason}")


def interface_key(name: str) -> str:
    """Match common IOS long and abbreviated interface names."""
    aliases = {
        "gigabitethernet": "gi", "fastethernet": "fa",
        "tengigabitethernet": "te", "twentyfivegige": "twe",
        "port-channel": "po", "vlan": "vl", "loopback": "lo",
        "serial": "se", "tunnel": "tu", "ethernet": "et",
    }
    name = name.casefold()
    for full, short in aliases.items():
        if name.startswith(full):
            return short + name[len(full):]
    return name


def load_inventory(path: Path) -> list[Device]:
    """Load YAML safely and reject invalid or credential-bearing fields."""
    with path.open(encoding="utf-8") as handle:
        document = yaml.safe_load(handle)
    if not isinstance(document, dict) or not isinstance(
        document.get("devices"), list
    ) or not document["devices"]:
        raise ValueError("Inventory must contain a nonempty devices list.")
    required = {"name", "ip", "device_type", "role", "site"}
    optional = {"monitored_interfaces", "ospf_full_neighbors", "hsrp_groups"}
    devices = []
    names = set()
    addresses = set()
    for index, item in enumerate(document["devices"], 1):
        if not isinstance(item, dict) or not required <= item.keys():
            raise ValueError(
                f"Inventory item {index}: missing required fields.")
        if set(item) - required - optional:
            raise ValueError(f"Inventory item {index}: unsupported fields.")
        if any(not isinstance(item[key], str) or not item[key].strip()
               for key in required):
            raise ValueError(f"Inventory item {index}: invalid text field.")
        name = item["name"]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name):
            raise ValueError(f"Inventory item {index}: unsafe device name.")
        try:
            address = str(ipaddress.ip_address(item["ip"]))
        except ValueError as exc:
            raise ValueError(f"{name}: invalid management IP.") from exc
        if name.casefold() in names or address in addresses:
            raise ValueError(f"Inventory item {index}: duplicate name or IP.")
        if item["device_type"] != "cisco_ios":
            raise ValueError(f"{name}: only cisco_ios is supported.")
        names.add(name.casefold())
        addresses.add(address)

        def text_list(key: str) -> tuple[str, ...]:
            values = item.get(key, [])
            if not isinstance(values, list) or any(
                not isinstance(value, str) or not value.strip()
                for value in values
            ):
                raise ValueError(f"{name}: {key} must be a list of strings.")
            return tuple(values)

        monitored = text_list("monitored_interfaces")
        try:
            neighbors = tuple(str(ipaddress.IPv4Address(value)) for value in
                              text_list("ospf_full_neighbors"))
        except ValueError as exc:
            raise ValueError(f"{name}: invalid OSPF router ID list.") from exc
        groups = item.get("hsrp_groups", [])
        if not isinstance(groups, list):
            raise ValueError(f"{name}: hsrp_groups must be a list.")
        parsed_groups = []
        for group in groups:
            if (not isinstance(group, dict)
                    or set(group) != {"interface", "group"}
                    or not isinstance(group["interface"], str)
                    or not group["interface"].strip()
                    or type(group["group"]) is not int
                    or not 0 <= group["group"] <= 4095):
                raise ValueError(f"{name}: invalid HSRP group definition.")
            parsed_groups.append((group["interface"], group["group"]))
        devices.append(Device(name, address, item["device_type"], item["role"],
                              item["site"], monitored, neighbors,
                              tuple(parsed_groups)))
    return devices


def read_credentials() -> Credentials:
    """Read credentials once before spawning workers; never echo input."""
    def read(name: str, prompt: str) -> str:
        if name in os.environ:
            return os.environ[name]
        with warnings.catch_warnings():
            # Refuse insecure fallback if no real terminal is available.
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                return getpass.getpass(prompt)
            except (getpass.GetPassWarning, EOFError, OSError) as exc:
                raise ValueError("Use an interactive terminal or SSH "
                                 "environment variables.") from exc

    username = read("NET_USERNAME", "SSH username (hidden): ")
    password = read("NET_PASSWORD", "SSH password: ")
    secret = read("NET_ENABLE_SECRET", "Enable secret (Enter if not needed): ")
    if not username.strip() or not password:
        raise ValueError("SSH username and password must not be empty.")
    return Credentials(username, password, secret)


def add_common_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--demo", action="store_true",
                        help="No SSH or credentials.")
    parser.add_argument("--inventory", type=Path,
                        default=ROOT / "devices.yaml")
    parser.add_argument("--output-dir", type=Path, default=ROOT,
                        help="Root for backups, logs and reports.")
    parser.add_argument("--workers", type=int, default=4, choices=range(1, 17),
                        metavar="1-16",
                        help="Maximum concurrent SSH sessions.")
    parser.add_argument("--known-hosts", type=Path,
                        default=Path.home() / ".ssh" / "known_hosts",
                        help="Verified SSH host keys (live mode only).")


def setup_logging(root: Path) -> None:
    directory = root / "logs"
    directory.mkdir(parents=True, exist_ok=True)
    LOGGER.setLevel(logging.INFO)
    LOGGER.propagate = False
    for handler in LOGGER.handlers[:]:
        LOGGER.removeHandler(handler)
        handler.close()
    handler = RotatingFileHandler(directory / "automation.log",
                                  maxBytes=2_000_000, backupCount=3,
                                  encoding="utf-8")
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s [%(threadName)s] %(message)s"))
    LOGGER.addHandler(handler)


def prepare_run(
    args: argparse.Namespace,
) -> tuple[list[Device], Credentials | None]:
    setup_logging(args.output_dir)
    devices = load_inventory(args.inventory)
    if args.demo:
        return devices, None
    if not args.known_hosts.is_file():
        raise ValueError("Verified known_hosts file missing. See README.")
    return devices, read_credentials()


@contextmanager
def device_session(device: Device, credentials: Credentials | None,
                   known_hosts: Path, demo: bool):
    """Open one session per worker and classify SSH failures."""
    if demo:
        from demo_data import DemoConnection

        yield DemoConnection(device.name)
        return

    try:
        from netmiko import ConnectHandler
        from netmiko.exceptions import (NetmikoAuthenticationException,
                                        NetmikoTimeoutException, ReadTimeout)
        from paramiko.ssh_exception import BadHostKeyException, SSHException
    except ImportError as exc:
        raise DeviceError(
            "SSH dependencies missing; install requirements.txt") from exc

    connection = None
    try:
        if credentials is None:
            raise DeviceError("Live credentials missing")
        connection = ConnectHandler(
            device_type=device.device_type, host=device.ip,
            username=credentials.username, password=credentials.password,
            secret=credentials.secret, ssh_strict=True, system_host_keys=False,
            alt_host_keys=True, alt_key_file=str(known_hosts.resolve()),
            conn_timeout=10, auth_timeout=15, banner_timeout=15,
        )
        if not connection.check_enable_mode():
            if not credentials.secret:
                raise DeviceError(
                    "Privileged EXEC required; provide enable secret")
            try:
                connection.enable()
            except ValueError as exc:
                raise DeviceError("Unable to enter privileged EXEC") from exc
            if not connection.check_enable_mode():
                raise DeviceError("Unable to enter privileged EXEC")
        yield connection
    except NetmikoAuthenticationException as exc:
        raise DeviceError("SSH authentication failed") from exc
    except NetmikoTimeoutException as exc:
        raise DeviceError(
            "SSH connection timeout or connection failure") from exc
    except ReadTimeout as exc:
        raise DeviceError("CLI command read timeout") from exc
    except BadHostKeyException as exc:
        raise DeviceError("SSH host key mismatch") from exc
    except SSHException as exc:
        raise DeviceError(
            "SSH negotiation or host key verification failed") from exc
    finally:
        if connection is not None:
            try:
                connection.disconnect()
            except Exception:
                LOGGER.warning("%s: SSH disconnect failed", device.name)


def show(connection, command: str, *, allow_empty: bool = False) -> str:
    """Execute only an explicit show command and detect IOS CLI errors."""
    if not command.startswith("show ") or any(c in command for c in "\r\n"):
        raise ValueError("Only single-line show commands are allowed.")
    output = connection.send_command(command, read_timeout=30)
    if re.search(r"(?im)^\s*%\s*(invalid input|incomplete command|"
                 r"ambiguous command|unrecognized command|unknown command)",
                 output):
        raise CommandError(command, "unsupported command")
    if re.search(r"(?im)^\s*(?:%\s*)?(?:command )?authorization "
                 r"(?:failed|failure|denied)|^\s*%\s*access denied", output):
        raise CommandError(command, "authorization denied")
    if not output.strip() and not allow_empty:
        raise CommandError(command, "empty output")
    return output


def now() -> datetime:
    return datetime.now().astimezone()


def atomic_write(path: Path, content: str) -> None:
    """Avoid leaving a half-written config or report after a write failure."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="",
            dir=path.parent, delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(content)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def safe_error(exc: Exception) -> str:
    """Never print raw third-party exceptions or potentially secret text."""
    if isinstance(exc, DeviceError):
        return str(exc)
    if isinstance(exc, OSError):
        return "Local I/O or network error"
    return f"Unexpected error ({type(exc).__name__})"


def print_table(headers: list[str], rows: list[list[str]],
                status_column: int) -> None:
    """Align before adding ANSI color; keep redirected output plain."""
    try:
        from colorama import Fore, Style, just_fix_windows_console

        just_fix_windows_console()
        colors = {"OK": Fore.GREEN, "WARN": Fore.YELLOW,
                  "UNKNOWN": Fore.YELLOW, "ERROR": Fore.RED}
        reset = Style.RESET_ALL
    except ImportError:
        colors, reset = {}, ""
    if not sys.stdout.isatty() or "NO_COLOR" in os.environ:
        colors = {}
    widths = [max([len(header)] + [len(row[i]) for row in rows])
              for i, header in enumerate(headers)]
    pattern = "  ".join("{:<" + str(width) + "}" for width in widths)
    print(pattern.format(*headers))
    print("  ".join("-" * width for width in widths))
    for row in rows:
        cells = [value.ljust(width) for value, width in zip(row, widths)]
        color = colors.get(row[status_column], "")
        if color:
            cells[status_column] = color + cells[status_column] + reset
        print("  ".join(cells).rstrip())
