"""Offline unit, integration and mocked live SSH regression tests."""

from __future__ import annotations

import argparse
import csv
import os
import subprocess
import sys
import tempfile
import types
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

from backup_configs import backup_device
from common import (CommandError, Credentials, DeviceError, ROOT,
                    device_session, load_inventory, read_credentials, show)
from demo_data import DemoConnection
from health_check import (audit_device, csv_cell, parse_cpu, parse_hsrp,
                          parse_interfaces, parse_memory, parse_ospf)

DEVICES = load_inventory(ROOT / "devices.yaml")


class ParserTests(unittest.TestCase):
    def test_cpu_with_interrupt_percentage(self):
        output = DemoConnection("SW-CORE-L3").send_command(
            "show processes cpu sorted")
        self.assertEqual(parse_cpu(output), (12, 10, 9))

    def test_unrecognized_cpu_is_not_zero(self):
        with self.assertRaises(ValueError):
            parse_cpu("unexpected data")

    def test_memory_uses_processor_pool(self):
        output = DemoConnection("R2-BRANCH").send_command(
            "show memory statistics")
        self.assertEqual(parse_memory(output), 86.0)

    def test_invalid_memory_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_memory("Processor ABCD 0 0 0")

    def test_interface_states_and_aliases(self):
        output = DemoConnection("SW-ACCESS-1").send_command(
            "show ip interface brief")
        interfaces = parse_interfaces(output)
        self.assertEqual(interfaces["gi0/1"], ("up", "up"))
        self.assertEqual(interfaces["fa0/2"], ("down", "down"))
        self.assertEqual(interfaces["fa0/3"],
                         ("administratively down", "down"))

    def test_ospf_full_and_exstart(self):
        output = DemoConnection("R1-EDGE").send_command(
            "show ip ospf neighbor")
        self.assertEqual(parse_ospf(output),
                         {"10.255.0.10": ["FULL"],
                          "10.255.0.2": ["EXSTART"]})

    def test_ospf_two_way_is_parsed(self):
        self.assertEqual(parse_ospf(
            "10.0.0.1 1 2WAY/DROTHER 00:00:30 10.0.1.1 Gi0/1"),
            {"10.0.0.1": ["2WAY"]})

    def test_hsrp_optional_preempt_column(self):
        output = ("Vl10 10 110 P Active local 10.10.10.3 10.10.10.1\n"
                  "Gi0/1 20 100 Standby 10.20.20.2 local 10.20.20.1")
        self.assertEqual(parse_hsrp(output), {
            ("vl10", 10): ("active", "local", "10.10.10.3"),
            ("gi0/1", 20): ("standby", "10.20.20.2", "local"),
        })

    def test_csv_formula_protection(self):
        self.assertEqual(csv_cell("=1+1"), "'=1+1")
        self.assertEqual(csv_cell(83), 83)


class SecurityTests(unittest.TestCase):
    def test_inventory_and_credentials(self):
        self.assertEqual(len(DEVICES), 4)
        with patch.dict(os.environ, {"NET_USERNAME": "lab-user",
                                     "NET_PASSWORD": "test-only",
                                     "NET_ENABLE_SECRET": ""}):
            creds = read_credentials()
        self.assertEqual(creds.username, "lab-user")
        self.assertNotIn("test-only", repr(creds))

    def test_inventory_rejects_extra_password_field(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "inventory.yaml"
            path.write_text((ROOT / "devices.yaml").read_text().replace(
                "role: core-switch", "role: core-switch\n    password: test"),
                encoding="utf-8")
            with self.assertRaises(ValueError):
                load_inventory(path)

    def test_show_blocks_non_show_commands(self):
        connection = MagicMock()
        with self.assertRaises(ValueError):
            show(connection, "configure terminal")
        connection.send_command.assert_not_called()

    def test_cli_error_classification(self):
        connection = MagicMock()
        connection.send_command.return_value = "% Authorization failed."
        with self.assertRaisesRegex(CommandError, "authorization denied"):
            show(connection, "show running-config")

    def test_backup_does_not_save_truncated_config(self):
        connection = MagicMock()
        connection.send_command.return_value = "hostname LAB\ninterface Gi0/1"

        @contextmanager
        def fake_session(*args):
            yield connection

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            args = argparse.Namespace(demo=True, known_hosts=path)
            with patch("backup_configs.device_session", fake_session):
                result = backup_device(DEVICES[0], None, args, path,
                                       "20260101", "DEMO")
            self.assertEqual(result.status, "ERROR")
            self.assertFalse(list(path.glob("*.cfg")))

    def test_unsupported_required_command_is_unknown(self):
        connection = DemoConnection("SW-CORE-L3")
        original = connection.send_command

        def output(command, **kwargs):
            if command == "show ip ospf neighbor":
                return "% Invalid input detected at '^' marker."
            return original(command, **kwargs)

        connection.send_command = output

        @contextmanager
        def fake_session(*args):
            yield connection

        args = argparse.Namespace(demo=True, known_hosts=Path("unused"),
                                  cpu_threshold=80, memory_threshold=80)
        with patch("health_check.device_session", fake_session):
            result = audit_device(DEVICES[0], None, args, "test", "DEMO")
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(result["ospf_status"], "UNKNOWN")

    def test_expected_hsrp_peer_unknown_warns(self):
        connection = DemoConnection("SW-CORE-L3")
        original = connection.send_command

        def output(command, **kwargs):
            if command == "show standby brief":
                return "Vl10 10 110 P Active local unknown 10.10.10.1"
            return original(command, **kwargs)

        connection.send_command = output

        @contextmanager
        def fake_session(*args):
            yield connection

        args = argparse.Namespace(demo=True, known_hosts=Path("unused"),
                                  cpu_threshold=80, memory_threshold=80)
        with patch("health_check.device_session", fake_session):
            result = audit_device(DEVICES[0], None, args, "test", "DEMO")
        self.assertEqual(result["status"], "WARN")
        self.assertEqual(result["hsrp_status"], "WARN")


class MockedSSHTests(unittest.TestCase):
    """Inject dependency doubles; these tests never use a real network."""

    def setUp(self):
        self.connection = MagicMock()
        self.connect = MagicMock(return_value=self.connection)
        self.creds = Credentials("test", "test-only", "test-enable")
        netmiko = types.ModuleType("netmiko")
        netmiko.ConnectHandler = self.connect
        exceptions = types.ModuleType("netmiko.exceptions")
        for name in ("NetmikoTimeoutException",
                     "NetmikoAuthenticationException", "ReadTimeout"):
            setattr(exceptions, name, type(name, (Exception,), {}))
        self.exceptions = exceptions
        paramiko = types.ModuleType("paramiko")
        ssh_exception = types.ModuleType("paramiko.ssh_exception")
        ssh_exception.SSHException = type("SSHException", (Exception,), {})
        ssh_exception.BadHostKeyException = type(
            "BadHostKeyException", (ssh_exception.SSHException,), {})
        self.patcher = patch.dict(sys.modules, {
            "netmiko": netmiko, "netmiko.exceptions": exceptions,
            "paramiko": paramiko, "paramiko.ssh_exception": ssh_exception,
        })
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def test_strict_host_keys_enable_and_disconnect(self):
        self.connection.check_enable_mode.side_effect = [False, True]
        with device_session(DEVICES[0], self.creds, Path("known_hosts"),
                            False) as connection:
            self.assertIs(connection, self.connection)
        options = self.connect.call_args.kwargs
        self.assertTrue(options["ssh_strict"])
        self.assertTrue(options["alt_host_keys"])
        self.connection.enable.assert_called_once()
        self.connection.disconnect.assert_called_once()

    def test_timeout_is_classified_without_raw_exception(self):
        self.connect.side_effect = self.exceptions.NetmikoTimeoutException(
            "test-only-secret")
        with self.assertRaisesRegex(DeviceError, "SSH connection timeout"):
            with device_session(DEVICES[0], self.creds, Path("keys"), False):
                self.fail("Connection should not succeed")

    def test_authentication_failure_is_classified(self):
        self.connect.side_effect = (
            self.exceptions.NetmikoAuthenticationException("test-only-secret"))
        with self.assertRaisesRegex(DeviceError, "SSH authentication failed"):
            with device_session(DEVICES[0], self.creds, Path("keys"), False):
                self.fail("Connection should not succeed")

    def test_disconnect_after_read_timeout(self):
        self.connection.check_enable_mode.return_value = True
        self.connection.send_command.side_effect = (
            self.exceptions.ReadTimeout())
        with self.assertRaisesRegex(DeviceError, "CLI command read timeout"):
            with device_session(DEVICES[0], self.creds, Path("keys"),
                                False) as connection:
                show(connection, "show version")
        self.connection.disconnect.assert_called_once()


class DemoIntegrationTests(unittest.TestCase):
    def run_demo(self, script, output_dir):
        env = {key: value for key, value in os.environ.items()
               if key not in {"NET_USERNAME", "NET_PASSWORD",
                              "NET_ENABLE_SECRET"}}
        return subprocess.run(
            [sys.executable, str(ROOT / script), "--demo", "--output-dir",
             str(output_dir)], capture_output=True, text=True, env=env,
            timeout=30, check=False)

    def test_backup_and_health_generate_expected_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            backup = self.run_demo("backup_configs.py", root)
            self.assertEqual(backup.returncode, 0, backup.stderr)
            self.assertIn("4/4 successful", backup.stdout)
            configs = list((root / "backups").glob("*/*.cfg"))
            versions = list((root / "backups").glob("*/*.version.txt"))
            self.assertEqual(len(configs), 4)
            self.assertEqual(len(versions), 4)
            self.assertTrue(all("NOT deployable" in path.read_text()
                                for path in configs))
            health = self.run_demo("health_check.py", root)
            self.assertEqual(health.returncode, 1, health.stderr)
            report = next((root / "reports").glob("*.csv"))
            with report.open(newline="", encoding="utf-8") as handle:
                rows = {row["device"]: row for row in csv.DictReader(handle)}
            self.assertEqual(len(rows), 4)
            self.assertEqual(rows["SW-CORE-L3"]["status"], "OK")
            self.assertEqual(rows["SW-ACCESS-1"]["ospf_status"], "N/A")
            self.assertEqual(rows["R1-EDGE"]["status"], "WARN")
            self.assertEqual(rows["R2-BRANCH"]["cpu_5min_pct"], "83")
            self.assertEqual(rows["R2-BRANCH"]["status"], "WARN")
            self.assertIn("GigabitEthernet0/0",
                          rows["R2-BRANCH"]["issues"])
            self.assertTrue(all(row["mode"] == "DEMO"
                                for row in rows.values()))
            self.assertTrue((root / "logs" / "automation.log").exists())

    def test_demo_cannot_replace_live_report(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = self.run_demo("health_check.py", root)
            self.assertEqual(first.returncode, 1)
            report = next((root / "reports").glob("*.csv"))
            content = report.read_text().replace(",DEMO,", ",LIVE,")
            report.write_text(content, encoding="utf-8")
            second = self.run_demo("health_check.py", root)
            self.assertEqual(second.returncode, 2)
            self.assertEqual(report.read_text(), content)


if __name__ == "__main__":
    unittest.main()
