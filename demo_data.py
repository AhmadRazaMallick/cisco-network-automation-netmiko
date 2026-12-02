"""Deterministic, synthetic IOS responses; never opens a network socket."""

from common import DeviceError

# Fixture data represents a lab topology, not a real customer network.
# An intentionally degraded branch provides evidence of alert detection.
DATA = {
    "SW-CORE-L3": {
        "model": "WS-C3560-24PS", "ios": "15.0(2)SE11", "cpu": (12, 10, 9),
        "memory": 48, "router_id": "10.255.0.10",
        "interfaces": [
            ("Vlan10", "10.10.10.2", "up", "up"),
            ("Vlan99", "192.0.2.10", "up", "up"),
            ("Vlan100", "10.0.100.1", "up", "up"),
            ("GigabitEthernet0/1", "unassigned", "up", "up"),
            ("GigabitEthernet0/2", "unassigned", "up", "up"),
            ("FastEthernet0/1", "unassigned", "down", "down"),
        ],
        "ospf": [("10.255.0.1", "FULL/ -", "10.0.100.2", "Vlan100")],
        "hsrp": ["Vl10  10  110 P Active  local  10.10.10.3  10.10.10.1"],
        "config": """ip routing
vlan 10
 name STAFF
vlan 99
 name MANAGEMENT
vlan 100
 name ROUTED_TRANSIT
interface GigabitEthernet0/1
 description ACCESS_SWITCH_TRUNK
 switchport trunk encapsulation dot1q
 switchport mode trunk
 switchport trunk allowed vlan 10,99
interface GigabitEthernet0/2
 description EDGE_ROUTER_TRUNK
 switchport trunk encapsulation dot1q
 switchport mode trunk
 switchport trunk allowed vlan 10,100
interface Vlan10
 ip address 10.10.10.2 255.255.255.0
 standby 10 ip 10.10.10.1
 standby 10 priority 110
 standby 10 preempt
interface Vlan99
 ip address 192.0.2.10 255.255.255.0
interface Vlan100
 ip address 10.0.100.1 255.255.255.252
 ip ospf network point-to-point
 ip ospf 1 area 0
router ospf 1
 router-id 10.255.0.10
 passive-interface default
 no passive-interface Vlan100
 network 10.10.10.0 0.0.0.255 area 0
 network 192.0.2.0 0.0.0.255 area 0""",
    },
    "SW-ACCESS-1": {
        "model": "WS-C2960-24TT-L", "ios": "15.0(2)SE11", "cpu": (8, 6, 5),
        "memory": 41,
        "interfaces": [
            ("Vlan99", "192.0.2.11", "up", "up"),
            ("GigabitEthernet0/1", "unassigned", "up", "up"),
            ("FastEthernet0/1", "unassigned", "up", "up"),
            ("FastEthernet0/2", "unassigned", "down", "down"),
            ("FastEthernet0/3", "unassigned", "administratively down", "down"),
        ],
        "ospf": None, "hsrp": None,
        "config": """vlan 10
 name STAFF
vlan 99
 name MANAGEMENT
interface GigabitEthernet0/1
 description CORE_TRUNK
 switchport mode trunk
 switchport trunk allowed vlan 10,99
interface FastEthernet0/1
 switchport mode access
 switchport access vlan 10
 spanning-tree portfast
 spanning-tree bpduguard enable
interface FastEthernet0/3
 shutdown
interface Vlan99
 ip address 192.0.2.11 255.255.255.0
ip default-gateway 192.0.2.10""",
    },
    "R1-EDGE": {
        "model": "CISCO1941/K9", "ios": "15.4(3)M3", "cpu": (19, 17, 15),
        "memory": 57, "router_id": "10.255.0.1",
        "interfaces": [
            ("Loopback0", "192.0.2.21", "up", "up"),
            ("GigabitEthernet0/0", "unassigned", "up", "up"),
            ("GigabitEthernet0/0.10", "10.10.10.3", "up", "up"),
            ("GigabitEthernet0/0.100", "10.0.100.2", "up", "up"),
            ("GigabitEthernet0/1", "198.51.100.1", "up", "up"),
        ],
        "ospf": [("10.255.0.10", "FULL/ -", "10.0.100.1", "Gi0/0.100"),
                 ("10.255.0.2", "EXSTART/ -", "198.51.100.2", "Gi0/1")],
        "hsrp": ["Gi0/0.10 10 100 P Standby 10.10.10.2 local 10.10.10.1"],
        "config": """interface Loopback0
 ip address 192.0.2.21 255.255.255.255
 ip ospf 1 area 0
interface GigabitEthernet0/0
 no ip address
interface GigabitEthernet0/0.10
 encapsulation dot1Q 10
 ip address 10.10.10.3 255.255.255.0
 standby 10 ip 10.10.10.1
 standby 10 preempt
interface GigabitEthernet0/0.100
 encapsulation dot1Q 100
 ip address 10.0.100.2 255.255.255.252
 ip ospf network point-to-point
 ip ospf 1 area 0
interface GigabitEthernet0/1
 description BRANCH_WAN
 ip address 198.51.100.1 255.255.255.252
 ip ospf network point-to-point
 ip ospf 1 area 0
router ospf 1
 router-id 10.255.0.1
 passive-interface Loopback0""",
    },
    "R2-BRANCH": {
        "model": "CISCO1941/K9", "ios": "15.4(3)M3", "cpu": (88, 85, 83),
        "memory": 86, "router_id": "10.255.0.2",
        "interfaces": [
            ("Loopback0", "192.0.2.22", "up", "up"),
            ("GigabitEthernet0/0", "10.20.20.1", "up", "down"),
            ("GigabitEthernet0/1", "198.51.100.2", "up", "up"),
        ],
        "ospf": [("10.255.0.1", "EXSTART/ -", "198.51.100.1", "Gi0/1")],
        "hsrp": [],
        "config": """interface Loopback0
 ip address 192.0.2.22 255.255.255.255
 ip ospf 1 area 0
interface GigabitEthernet0/0
 description BRANCH_LAN
 ip address 10.20.20.1 255.255.255.0
interface GigabitEthernet0/1
 description HQ_WAN
 ip address 198.51.100.2 255.255.255.252
 ip ospf network point-to-point
 ip ospf 1 area 0
router ospf 1
 router-id 10.255.0.2
 passive-interface Loopback0""",
    },
}


class DemoConnection:
    """Match the send_command interface used by the real SSH session."""

    def __init__(self, name: str):
        if name not in DATA:
            raise DeviceError("No demo fixture for this device name")
        self.name = name
        self.data = DATA[name]

    def send_command(self, command: str, **kwargs) -> str:
        data = self.data
        if command == "show running-config":
            # No login secret, cryptographic key or real inventory in fixtures.
            return (f"! Synthetic demo configuration - NOT deployable\n"
                    f"hostname {self.name}\n!\nno ip http server\n"
                    f"ip ssh version 2\n!\n{data['config']}\n!\n"
                    "line vty 0 4\n transport input ssh\n!\nend")
        if command == "show version":
            return (f"Cisco IOS Software, Version {data['ios']}\n"
                    f"{self.name} uptime is 14 days, 3 hours, 21 minutes\n"
                    f"Cisco {data['model']} processor\n"
                    "Configuration register is 0x2102\n"
                    "Synthetic demo output; no real serial numbers.")
        if command == "show processes cpu sorted":
            a, b, c = data["cpu"]
            return (f"CPU utilization for five seconds: {a}%/2%; "
                    f"one minute: {b}%; five minutes: {c}%\n"
                    " PID Runtime(ms) Invoked uSecs 5Sec 1Min "
                    "5Min TTY Process\n"
                    "  72       1840    1240  1483 2.0% "
                    "1.0% 1.0%   0 IP Input")
        if command == "show memory statistics":
            total = 100_000_000
            used = total * data["memory"] // 100
            free = total - used
            return ("                Head    Total(b)    Used(b)    Free(b) "
                    "Lowest(b) Largest(b)\n"
                    f"Processor   4150AB00   {total}   {used}   {free} "
                    f"{free - 1000} {free - 2000}\n"
                    "I/O          E000000    8000000    2000000    6000000 "
                    "5800000  5700000")
        if command == "show ip interface brief":
            lines = ["Interface              IP-Address      OK? Method "
                     "Status                Protocol"]
            for name, ip, status, protocol in data["interfaces"]:
                lines.append(f"{name:<23}{ip:<16}YES manual "
                             f"{status:<22}{protocol}")
            return "\n".join(lines)
        if command == "show ip ospf neighbor":
            if data["ospf"] is None:
                return "% Invalid input detected at '^' marker."
            lines = ["Neighbor ID     Pri   State           Dead Time   "
                     "Address         Interface"]
            for router_id, state, address, interface in data["ospf"]:
                lines.append(f"{router_id:<16}  0   {state:<15} 00:00:35    "
                             f"{address:<16}{interface}")
            return "\n".join(lines)
        if command == "show standby brief":
            if data["hsrp"] is None:
                return "% Invalid input detected at '^' marker."
            return "\n".join(["P indicates configured to preempt.",
                              "Interface Grp Pri P State Active "
                              "Standby Virtual IP",
                              *data["hsrp"]])
        raise DeviceError("Unsupported demo command")
