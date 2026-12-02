# Cisco Network Configuration Backup & Health-Check Automation (Netmiko)

**Python | Netmiko | Cisco IOS | NOC Operations | Network Automation**

A portfolio project for L1/L2 Network Engineer and NOC roles. It automates
configuration backups and shift-handover health checks across four enterprise
Cisco devices using SSH. It also includes a deterministic offline demo that
runs without routers, switches, network access, or SSH credentials.

> **Validation:** Offline integration tests and mocked SSH tests are included.
> Live hardware SSH interoperability must be validated in an authorized lab.
> All committed IP addresses, configuration samples and health data are synthetic.

## 1. Project objectives

- Replace repetitive manual SSH sessions with reusable Python automation.
- Back up Cisco IOS running configurations and software version information.
- Check CPU, processor memory, interfaces, OSPF and HSRP before NOC handover.
- Produce actionable alerts, timestamped evidence and a structured CSV report.
- Demonstrate safe credential handling, failure isolation and concurrent SSH.

## 2. Architecture

The automation host uses a logical management network. The four devices are an
example enterprise inventory; the demo does not simulate packet forwarding.

```text
                +---------------------------------+
                | NOC Automation Workstation      |
                | Python / Netmiko / PyYAML       |
                +----------------+----------------+
                                 |
                +----------------v----------------+
                | devices.yaml: inventory/policy  |
                +----------------+----------------+
                                 |
                +----------------v----------------+
                | ThreadPoolExecutor (4 workers)  |
                +----------+-----------+----------+
                           |           |
                  +--------v----+ +----v-------------+
                  | LIVE mode   | | DEMO mode        |
                  | SSH TCP/22  | | Local fixtures   |
                  +--------+----+ +----+-------------+
                           |           |
                           +-----+-----+
                                 |
                     +-----------v-----------+
                     | IOS show command data |
                     +-----------+-----------+
                                 |
              +------------------+------------------+
              |                                     |
     +--------v----------+                +---------v---------+
     | backup_configs.py |                | health_check.py   |
     | Config + version  |                | Parse health data |
     +--------+----------+                +---------+---------+
              |                                     |
     +--------v----------+                +---------v---------+
     | backups/          |                | reports/          |
     | YYYY-MM-DD/       |                | noc_health_*.csv  |
     +--------+----------+                +---------+---------+
              |                                     |
              +------------------+------------------+
                                 |
                      +----------v----------+
                      | logs/automation.log |
                      +---------------------+

Live management network (four independent SSH sessions):

                    [Automation workstation]
                               |
                     [Management network]
                               |
       +------------+----------+---------+------------+
       |            |                    |            |
       v            v                    v            v
 [SW-CORE-L3] [SW-ACCESS-1]          [R1-EDGE]  [R2-BRANCH]
 [HQ .10]     [HQ .11]               [HQ .21]   [Branch .22]
```

### Example inventory

| Device | Management IP | Role | Site | Expected protocols |
|---|---|---|---|---|
| `SW-CORE-L3` | `192.0.2.10` | Layer 3 core switch | HQ | OSPF, HSRP |
| `SW-ACCESS-1` | `192.0.2.11` | Access switch | HQ | Neither required |
| `R1-EDGE` | `192.0.2.21` | Edge router | HQ | OSPF, HSRP |
| `R2-BRANCH` | `192.0.2.22` | Branch router | Branch | OSPF |

`192.0.2.0/24` is a documentation-only range. Replace these addresses with
actual authorized management addresses for live SSH. All inventory entries use
`device_type: cisco_ios`.

## 3. Features

| Capability | Implementation |
|---|---|
| Configuration backup | `show running-config`; verifies final `end` marker |
| Version evidence | `show version`; separate `.version.txt` file |
| Concurrent execution | `ThreadPoolExecutor`; one independent session per worker |
| Safe SSH | Verified host keys, timeouts, privileged EXEC verification |
| Credentials | `getpass` or environment variables; no passwords in YAML |
| Health reporting | Five IOS show commands, numeric metrics and policy checks |
| Error handling | Authentication failures, timeouts, command and parsing errors |
| Output integrity | Atomic individual file writes, daily report mode protection |
| Observability | Color-coded terminal status and rotating `automation.log` |
| Offline demo | Realistic synthetic IOS responses; same parsing and reporting path |
| Quality assurance | Standard-library `unittest` tests and optional GitHub Actions CI |

## 4. Repository structure

```text
cisco-network-automation/
|-- README.md
|-- requirements.txt
|-- devices.yaml
|-- .gitignore
|-- backup_configs.py
|-- health_check.py
|-- common.py                 # Shared SSH, inventory, logging, security
|-- demo_data.py              # Synthetic IOS command responses
|-- tests/
|   `-- test_automation.py
|-- examples/
|   |-- demo_terminal.txt     # Captured demo evidence
|   |-- demo_health.csv       # Synthetic sample report
|   `-- demo_config.txt       # Synthetic example configuration
|-- .github/
|   `-- workflows/
|       `-- ci.yml
|-- backups/                  # Generated locally; ignored by Git
|   `-- YYYY-MM-DD/
|       |-- DEVICE_TIMESTAMP_demo.cfg
|       `-- DEVICE_TIMESTAMP_demo.version.txt
|-- logs/                     # Generated locally; ignored by Git
|   `-- automation.log
`-- reports/                  # Generated locally; ignored by Git
    `-- noc_health_YYYY-MM-DD.csv
```

The last three directories are created automatically. Keep `common.py` and
`demo_data.py` next to both scripts; they are required project modules.

## 5. Installation (Windows PowerShell)

Requirements: Python 3.10 or later (3.12 recommended), a terminal, and internet
access for the initial dependency installation. The demo needs no network
connection after dependencies are installed.

1. Extract the ZIP or clone your GitHub repository, then open PowerShell in
   the project directory.
2. Create a virtual environment and install the required libraries:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If activation is blocked by Windows execution policy, do not weaken the system
policy. Use the virtual environment interpreter directly instead:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe backup_configs.py --demo
.\.venv\Scripts\python.exe health_check.py --demo
```

On Linux/macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 6. Offline demonstration (no physical devices)

Run the following commands without editing the default inventory:

```powershell
python backup_configs.py --demo
python health_check.py --demo
```

- Backup creates four `.cfg` files and four version sidecars.
- Health check creates a four-row daily CSV and displays a terminal summary.
- `R1-EDGE` and `R2-BRANCH` deliberately have an OSPF `EXSTART` condition.
- `R2-BRANCH` also has high CPU, high processor memory and an `up/down` interface.
- Demo mode never imports Netmiko to initiate a connection, reads SSH credentials
  or opens a network socket. It uses the same checks as live mode.
- The built-in fixtures are tied to the four sample device names. For new demo
  devices, extend `demo_data.py` as well as the inventory.

**The health command returns exit code `1` for detected warnings.** This is
expected during the demo and does not mean that the report generation crashed.

### Sample terminal output

The following is a representative excerpt of a successful offline run. Exact
timestamps and local paths differ. See `examples/demo_terminal.txt` for the
captured output and `examples/demo_health.csv` for the generated report.

```text
DEMO | Cisco configuration backup | 4 devices
Device       IP          Status  Backup / detail
-----------  ----------  ------  -------------------------------------------
SW-CORE-L3   192.0.2.10  OK      SW-CORE-L3_<timestamp>_demo.cfg
SW-ACCESS-1  192.0.2.11  OK      SW-ACCESS-1_<timestamp>_demo.cfg
R1-EDGE      192.0.2.21  OK      R1-EDGE_<timestamp>_demo.cfg
R2-BRANCH    192.0.2.22  OK      R2-BRANCH_<timestamp>_demo.cfg
Completed: 4/4 successful

DEMO | NOC health check | 4 devices
Device       Status  CPU 5m  Memory  OSPF  HSRP
-----------  ------  ------  ------  ----  ----
SW-CORE-L3   OK      9%      48.0%   OK    OK
SW-ACCESS-1  OK      5%      41.0%   N/A   N/A
R1-EDGE      WARN    15%     57.0%   WARN  OK
R2-BRANCH    WARN    83%     86.0%   WARN  N/A
OK: 2 | WARN: 2 | UNKNOWN: 0 | ERROR: 0
```

`OK` appears green, `WARN` and `UNKNOWN` yellow, and `ERROR` red when
Colorama is installed and the output is an interactive terminal. Redirected
output is plain text; set `NO_COLOR` to disable color manually.

## 7. Live SSH operation

Only connect to devices that you own or are explicitly authorized to manage.

### Prerequisites

- Cisco IOS devices reachable from the automation host on TCP port 22.
- SSH v2 enabled, appropriate user authentication and CLI authorization for
  the required show commands, including `show running-config`.
- A privileged EXEC session (`#` prompt), or an authorized enable secret.
- Verified host keys in an OpenSSH `known_hosts` file. For first connection,
  obtain the device fingerprint from a trusted administrator or lab console,
  compare it during a normal `ssh username@device_ip` login, and accept only
  if it matches. Never trust an unknown or changed key automatically.
- The sample inventory policies must match the actual network topology.

Copy the inventory to a private local file, then replace the IP addresses and
adjust interface, OSPF and HSRP expectations:

```powershell
Copy-Item devices.yaml devices.local.yaml
notepad devices.local.yaml
```

`devices.local.yaml` is already ignored by Git. Do not insert credentials in it.
The default key file is `~/.ssh/known_hosts` (your user's SSH directory on
Windows or Linux). Use `--known-hosts` for a different verified file.

```powershell
python backup_configs.py --inventory devices.local.yaml --output-dir live_results
python health_check.py --inventory devices.local.yaml --output-dir live_results
```

The scripts securely prompt for a username, SSH password and enable secret.
If the account already enters privileged EXEC, press Enter for the enable
secret. The prompts occur once per script, before worker threads start.

### Environment variables for unattended operation

| Variable | Purpose |
|---|---|
| `NET_USERNAME` | Authorized SSH account |
| `NET_PASSWORD` | SSH password |
| `NET_ENABLE_SECRET` | Enable secret; empty if not needed |

When a variable is present, it is used instead of its corresponding prompt.
Inject secrets from an approved secret manager or scheduler into the process
environment; do not paste real passwords in command history, scripts, or CI
logs. For a simple interactive session you may set just the nonsecret username:

```powershell
$env:NET_USERNAME = "your-lab-username"
python backup_configs.py --inventory devices.local.yaml --workers 2 --output-dir live_results
Remove-Item Env:NET_USERNAME
```

The remaining credentials are prompted securely. `.env` is ignored as a
precaution but is **not automatically loaded** by these scripts.

### CLI options

| Option | Meaning |
|---|---|
| `--demo` | Run locally with synthetic fixtures |
| `--inventory PATH` | Use a different YAML inventory |
| `--output-dir PATH` | Root directory for backups, reports and logs |
| `--workers 1-16` | Limit concurrent sessions; default 4 |
| `--known-hosts PATH` | Use a verified OpenSSH host-key file |
| `--cpu-threshold PERCENT` | Health check only; default 80 |
| `--memory-threshold PERCENT` | Health check only; default 80 |

```powershell
python health_check.py --demo --cpu-threshold 75 --memory-threshold 85
python backup_configs.py --help
python health_check.py --help
```

The default output directory is the repository root. Keep demo and live
outputs in separate roots; the health script refuses to overwrite a same-day
report whose mode differs. Repeated runs in the same mode replace the daily
CSV, while each backup has a unique timestamped name. Archive daily reports
separately if shift-by-shift history is required. Do not run overlapping jobs
against the same output directory.

## 8. NOC health-check logic

| IOS command | What the script checks | Alert behavior |
|---|---|---|
| `show processes cpu sorted` | 5-second, 1-minute, 5-minute CPU | WARN when 5-minute CPU >= threshold |
| `show memory statistics` | IOS Processor pool used / total | WARN when processor memory >= threshold |
| `show ip interface brief` | Up/up, nonadministrative down, administratively down | WARN when a monitored interface is not up/up; UNKNOWN if missing |
| `show ip ospf neighbor` | Router ID, adjacency state and FULL count | WARN for expected neighbor not FULL or unhealthy transitional state |
| `show standby brief` | HSRP interface, group, state and peer | WARN for missing expected group, unstable state or missing redundant peer |

The inventory policy is deliberately explicit. An unused access port being
`down/down` is normal, and a shutdown port is counted separately. Only required
interfaces in `monitored_interfaces` are alerted on. A `2WAY` OSPF adjacency can
be normal between DROTHER routers on a broadcast network; only router IDs in
`ospf_full_neighbors` are required to be FULL. Configure those IDs for links
where full adjacency is actually expected. Empty protocol expectations allow
unsupported or absent OSPF/HSRP to be classified as `N/A`, not a fault.

CPU and memory defaults are illustrative NOC thresholds, not universal Cisco
limits. Processor-pool memory is not the same as total system RAM on IOS XE.
A single snapshot does not prove a persistent fault; check trends and baseline
values before opening an incident. These parsers target common IOS CLI formats;
unsupported or unrecognized required command results become `UNKNOWN`, rather
than fabricated zero values. Transport failures become `ERROR` and any earlier
measurements are retained.

### Status and exit codes

| Status | Meaning | Operator action |
|---|---|---|
| `OK` | Collected checks passed | Record evidence |
| `WARN` | Threshold or policy violation | Investigate; correlate with monitoring |
| `UNKNOWN` | Required check unavailable or unparsable | Verify CLI support/authorization manually |
| `ERROR` | SSH or other execution failure | Check reachability, credentials, host key, permissions |
| `N/A` | Protocol not expected and absent/unsupported | No escalation for that check |

Exit codes: `0` = all device checks successful; `1` = one or more devices have
warnings/errors/unknown checks (CSV still exported when possible); `2` = setup
or report-write failure. Backup exit `1` means at least one backup failed.
Overall health severity is `ERROR > UNKNOWN > WARN > OK`.

### CSV report example (subset of columns)

| Device | Status | CPU 5m (%) | Processor memory (%) | OSPF | HSRP |
|---|---|---:|---:|---|---|
| SW-CORE-L3 | OK | 9 | 48.0 | OK | OK |
| SW-ACCESS-1 | OK | 5 | 41.0 | N/A | N/A |
| R1-EDGE | WARN | 15 | 57.0 | WARN | OK |
| R2-BRANCH | WARN | 83 | 86.0 | WARN | N/A |

The actual CSV includes 19 columns: timestamp (local time with UTC offset),
mode, device, IP, role, site, status, three CPU readings, processor memory,
interface counts, failed monitored interfaces, OSPF count/status, HSRP
count/status, and readable issue descriptions. Unavailable metrics are blank.
The report is readable in Excel or any CSV tool.

## 9. Security best practices

- Use an approved dedicated automation account with least privilege and AAA
  command authorization as appropriate. These scripts run show commands only;
  enable mode is used solely to obtain the required read access.
- Keep SSH host-key checking enabled. Verify new or changed fingerprints using
  a trusted channel; do not bypass host verification or downgrade to Telnet.
- Never store real passwords or enable secrets in `devices.yaml`, Python,
  screenshots, Git commits or logs. `.gitignore` excludes `.env`, local
  inventory, runtime backups, reports and logs.
- Running configurations can contain credential hashes, SNMP communities, VPN
  keys, internal IPs and other sensitive information. Treat raw `.cfg` files
  and version data as confidential. Restrict directory ACLs, encrypt storage,
  and apply organizational retention policies. Git ignore is not encryption.
- Do not expose SSH access to the public internet. Use a management network,
  approved jump host/network path where required, and change-controlled access.
- Never blindly restore a captured running-config: review the CLI headers and
  platform-specific configuration before any separately authorized restore.
- Commit only synthetic or explicitly sanitized examples. If a secret was ever
  committed, rotate it promptly and follow your organization's history cleanup
  procedure; adding `.gitignore` afterwards does not remove history.

## 10. Verification and automated tests

```powershell
python -m compileall -q .
python -m unittest discover -s tests -v
```

The 22 tests cover CPU/memory/interface/OSPF/HSRP parsing, CSV safety, inventory
validation, credential redaction, mocked SSH authentication failure and timeout,
strict host-key options, enable mode, disconnect cleanup, incomplete backups,
unknown CLI output, redundant peer detection, report protection, and offline
end-to-end file generation. GitHub Actions is configured to run offline tests
on Ubuntu and Windows with Python 3.10 and 3.12; workflow execution begins only
after uploading the repository to GitHub. No real network device is required
by the test suite.

### Troubleshooting guide

| Symptom | First checks |
|---|---|
| SSH timeout | Management route, port 22, device ACL, SSH service |
| Authentication failed | Authorized credentials, AAA policy, account status |
| Host-key verification failed | Compare trusted fingerprint and known_hosts entry |
| Unable to enter privileged EXEC | Privilege level and authorized enable secret |
| Unsupported/UNKNOWN check | Test the exact show command on the device CLI |
| No demo fixture | Restore the sample device names or add a synthetic fixture |
| Cannot write CSV | Close report in Excel; check folder permissions |
| Health exit code 1 | Open the report and inspect WARN/UNKNOWN/ERROR rows |

Cisco Packet Tracer can be used separately to practice IOS commands and
network topology. Its simulated devices may not expose externally reachable
SSH sessions to Windows or support every IOS command. Use offline mode for
portfolio evidence and an authorized SSH-reachable physical/virtual IOS lab
for a real integration test.

## 11. GitHub portfolio presentation

Suggested repository name: `cisco-network-automation-netmiko`.

Suggested topics: `python`, `netmiko`, `cisco-ios`, `network-automation`,
`noc`, `network-engineering`, `ssh`, `ospf`, `hsrp`.

1. Run both demo commands on your laptop.
2. Capture terminal screenshots showing four successful backups and the two
   expected NOC warnings. Label screenshots as offline simulation.
3. Include the committed synthetic examples in `examples/`. Do not upload
   real configuration backups, real device reports, or secrets.
4. Run the automated tests and capture the result for your portfolio.
5. Create a GitHub repository, inspect staged files, then push:

```bash
git init
git add .
git status --short
git diff --cached --name-only
git commit -m "Add Cisco IOS backup and NOC health automation"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/cisco-network-automation-netmiko.git
git push -u origin main
```

Replace `YOUR-USERNAME` with your own GitHub username. Review every staged
file before committing. Do not use `git add -f` to bypass security ignores.

### Resume bullet (use after running and understanding the project)

- Built a Python/Netmiko automation lab for four Cisco IOS devices, using
  concurrent SSH workflows, configuration backups, CPU/memory/interface and
  OSPF/HSRP health checks, CSV reporting, secure credential handling, and offline
  regression tests.

Do not claim live production deployment or measured time savings unless you
actually performed and documented those activities.

## 12. 60-second interview explanation

> I built a Python network automation project designed for NOC shift handovers
> and Cisco IOS configuration backups. It uses a YAML inventory and Netmiko
> to connect to devices through authorized SSH sessions. ThreadPoolExecutor
> allows independent devices to be processed concurrently, while timeout and
> authentication errors are isolated per device. The backup script captures
> running configurations and software version information. The health-check
> script parses CPU, processor memory, interface states, OSPF adjacencies and
> HSRP groups, then exports a CSV with clear operational warnings. Credentials
> are read from secure prompts or environment variables, and SSH host keys
> are verified. I included an offline demo with four synthetic enterprise
> devices and automated tests so I can demonstrate both successful backups
> and realistic fault detection without physical routers. Live SSH validation
> is the next step in an authorized Cisco IOS lab.

## 13. Scope and references

This is a portfolio-grade, read-only automation implementation, not a complete
production network management platform. It does not configure devices, restore
backups, collect historical telemetry, manage device-specific secrets or open
ITSM tickets automatically. Before production use, validate the CLI parsers on
all target IOS versions, host-key policy, AAA permissions, concurrency limits,
access controls, storage, retention and alert thresholds.

- [Netmiko API documentation](https://ktbyers.github.io/netmiko/docs/netmiko/index.html)
- [Netmiko connection options](https://ktbyers.github.io/netmiko/docs/netmiko/base_connection.html)
- [Cisco CPU and memory monitoring guide](https://www.cisco.com/c/en/us/support/docs/ios-nx-os-software/ios-software-releases-120-mainline/15102-showproc-cpu.html)
- [Python concurrent.futures](https://docs.python.org/3/library/concurrent.futures.html)
- [RFC 5737 documentation IPv4 addresses](https://www.rfc-editor.org/rfc/rfc5737)
