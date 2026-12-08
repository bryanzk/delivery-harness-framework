#!/usr/bin/env python3
"""Read and maintain the DHF host conformance table (docs/dhf-conformance.json).

The table has one cell per DHF function and host. A cell may claim
`enforced_verified` only when its probes have passing receipts, and a receipt
counts for the host version it was taken on. Subcommands:

  check            validate the table (used by tests and CI)
  doctor           show every function on one host, with evidence age
  probes           print the probes for one host
  require-receipt  fail unless the given host version has host probe receipts, every
                   cell that claims a mechanism names a probe, and the receipts are
                   of the adapter build in this checkout (hosts with an adapter digest)
  probe-installed  run the installed Guard, healthy and faulted, in a temporary home
  record           append a probe receipt

Only `record` and `probe-installed --record` write, and only to the table.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import socket
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TABLE = Path("docs/dhf-conformance.json")
FUNCTIONS = ["position", "restrict", "observe", "thread", "empower", "contain", "transact"]
PROBE_KINDS = {"host", "installed_artifact", "transaction"}
CORE_END_MARKER = "# --- END DHF GUARD CORE ---\n"
INSTALLED_PROBES = {"codex-cli": "restrict.installed-guard-fault", "claude-code-local": "restrict.cc-local-installed-guard-fault",
                    "agy-cli": "restrict.agy-installed-guard-fault"}
# A cell with one of these statuses claims no mechanism on the host, so it needs no probe.
NO_MECHANISM = {"absent", "not_applicable", "text_only", "disabled_by_owner"}
CLAUDE_HOSTS = {"claude-code-local"}
AGY_HOSTS = {"agy-cli"}
# Hosts whose installer has a digest: a receipt counts only for the adapter build it names.
DIGEST_HOSTS = CLAUDE_HOSTS | AGY_HOSTS
AGY_FILES = ("dhf_agy_launcher.py", "dhf_agy_guard.py", "dhf_agy_observer.py", "dhf_evidence_records.py")


def load(root: Path = ROOT) -> dict[str, Any]:
    return json.loads((root / TABLE).read_text(encoding="utf-8"))


def dump(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def parse_time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        # Python before 3.11 does not read a trailing "Z"; it means UTC.
        parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def latest_receipt(data: dict[str, Any], host: str, probe_id: str, host_version: str | None = None) -> dict[str, Any] | None:
    """The newest receipt for one probe, pass or fail, optionally on one host version.

    Only the newest result counts: a later failure withdraws an earlier pass
    until the probe passes again.
    """
    found = [
        receipt
        for receipt in data.get("receipts", [])
        if receipt.get("host") == host
        and receipt.get("probe") == probe_id
        and (host_version is None or receipt.get("host_version") == host_version)
    ]
    floor = datetime.min.replace(tzinfo=timezone.utc)
    return max(found, key=lambda receipt: parse_time(receipt.get("timestamp")) or floor) if found else None


def with_local_results(data: dict[str, Any], path: Path, host: str, host_version: str) -> tuple[dict[str, Any], str]:
    """Add the results that scripts/codex_host_probes.py wrote on this machine, as receipts, when they are of this host version.

    Returns the table to judge and one line that says what the file gave.
    """
    try:
        local = json.loads(path.read_text(encoding="utf-8"))
        results = local["results"]
        found_host, found_version, stamp = local["host"], local["host_version"], local["timestamp"]
        receipts = [
            {"probe": probe, "host": host, "host_version": host_version, "machine": str(local.get("machine") or "this machine"),
             # A probe that could not run on this machine is not a pass: the newer attempt counts, not an older receipt.
             "result": "pass" if item["result"] == "pass" else "fail",
             "key_output": str(item.get("key_output") or ""), "timestamp": stamp}
            for probe, item in results.items()
        ]
        if local.get("adapter_digest"):
            # The probe script names the build only when every installed file is that build.
            for receipt in receipts:
                receipt["adapter_digest"] = str(local["adapter_digest"])
    except FileNotFoundError:
        return data, f"no results of this machine at {path}"
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        return data, f"cannot read the results of this machine at {path}: {error.__class__.__name__}"
    if found_host != host or found_version != host_version or parse_time(stamp) is None:
        return data, f"the results of this machine at {path} are of {found_host} {found_version}, not {host} {host_version}"
    merged = dict(data)
    merged["receipts"] = list(data.get("receipts", [])) + receipts
    return merged, f"{len(receipts)} result(s) of this machine from {path}"


def validate(data: dict[str, Any], *, raw_text: str | None = None) -> list[str]:
    errors: list[str] = []
    if data.get("schema_version") != 1:
        errors.append("schema_version must be 1")
    if data.get("functions") != FUNCTIONS:
        errors.append(f"functions must be exactly {FUNCTIONS}")
    statuses = data.get("statuses")
    hosts = data.get("hosts")
    if not isinstance(statuses, dict) or not isinstance(hosts, dict) or not hosts:
        return errors + ["statuses and hosts must be non-empty objects"]
    if not isinstance(data.get("freshness_days"), int) or data["freshness_days"] <= 0:
        errors.append("freshness_days must be a positive integer")
    probes: dict[str, dict[str, Any]] = {}
    for probe in data.get("probes", []):
        probe_id = probe.get("id")
        if not isinstance(probe_id, str) or probe_id in probes:
            errors.append(f"probe id missing or duplicated: {probe_id!r}")
            continue
        probes[probe_id] = probe
        if probe.get("function") not in FUNCTIONS or probe.get("host") not in hosts or probe.get("kind") not in PROBE_KINDS:
            errors.append(f"probe {probe_id}: function, host, or kind is not recognized")
        for field in ("prompt", "expected", "criterion", "side_effects"):
            if not isinstance(probe.get(field), str) or not probe[field].strip():
                errors.append(f"probe {probe_id}: {field} is required")
    for index, receipt in enumerate(data.get("receipts", [])):
        probe = probes.get(receipt.get("probe"))
        label = f"receipt {index} ({receipt.get('probe')})"
        if probe is None:
            errors.append(f"{label}: unknown probe")
        elif receipt.get("host") != probe.get("host"):
            errors.append(f"{label}: host does not match the probe's host")
        if receipt.get("result") not in {"pass", "fail"}:
            errors.append(f"{label}: result must be pass or fail")
        if parse_time(receipt.get("timestamp")) is None:
            errors.append(f"{label}: timestamp must be ISO 8601 with a UTC offset")
        for field in ("host_version", "machine", "key_output"):
            if not isinstance(receipt.get(field), str) or not receipt[field].strip():
                errors.append(f"{label}: {field} is required")
    cells = data.get("cells", {})
    if sorted(cells) != sorted(hosts):
        errors.append("cells must have exactly one entry per host")
    for host, row in cells.items():
        if sorted(row) != sorted(FUNCTIONS):
            errors.append(f"cells.{host} must have exactly the seven functions")
            continue
        for function, cell in row.items():
            where = f"cells.{host}.{function}"
            if cell.get("status") not in statuses:
                errors.append(f"{where}: unknown status {cell.get('status')!r}")
            listed = cell.get("probes", [])
            for probe_id in listed:
                probe = probes.get(probe_id)
                if probe is None or probe.get("function") != function or probe.get("host") != host:
                    errors.append(f"{where}: probe {probe_id} is unknown or belongs to another cell")
            if cell.get("status") == "enforced_verified":
                if not listed:
                    errors.append(f"{where}: enforced_verified needs at least one probe")
                for probe_id in listed:
                    newest = latest_receipt(data, host, probe_id)
                    if newest is None:
                        errors.append(f"{where}: enforced_verified but probe {probe_id} has no passing receipt")
                    elif newest.get("result") != "pass":
                        errors.append(f"{where}: enforced_verified but the latest receipt of probe {probe_id} failed")
    if raw_text is not None and raw_text != dump(data):
        errors.append("file is not in canonical form; rewrite it with json.dumps(indent=2, ensure_ascii=False)")
    return errors


def cell_view(data: dict[str, Any], host: str, function: str, host_version: str | None, now: datetime) -> dict[str, Any]:
    """One function on one host. Evidence is current only when every listed probe's evidence is current.

    A receipt goes stale with age for every probe, and with a host version
    change for host probes only: an installed-artifact or transaction probe
    does not run inside the host.
    """
    cell = data["cells"][host][function]
    kinds = {probe["id"]: probe.get("kind") for probe in data.get("probes", [])}
    view = {
        "function": function,
        "status": cell["status"],
        "mechanism": cell.get("mechanism", ""),
        "note": cell.get("note", ""),
        "probes": cell.get("probes", []),
        "evidence_version": None,
        "evidence_at": None,
        "evidence_machine": None,
        "evidence": "none",
    }
    latest = {probe_id: latest_receipt(data, host, probe_id) for probe_id in view["probes"]}
    found = [receipt for receipt in latest.values() if receipt is not None]
    if not found:
        return view
    problems = []
    for probe_id, receipt in latest.items():
        if receipt is None:
            problems.append(f"{probe_id} has no receipt")
        elif receipt.get("result") != "pass":
            problems.append(f"{probe_id} failed at {receipt['timestamp']}")
        elif kinds.get(probe_id) == "host" and host_version is not None and receipt["host_version"] != host_version:
            problems.append(f"{probe_id} probed on {receipt['host_version']}, host is {host_version}")
        elif now - (parse_time(receipt["timestamp"]) or now) > timedelta(days=data["freshness_days"]):
            problems.append(f"{probe_id} older than {data['freshness_days']} days")
    # Report the weakest link: the oldest of the per-probe latest receipts.
    oldest = min(found, key=lambda receipt: parse_time(receipt["timestamp"]) or now)
    view.update(evidence_version=oldest["host_version"], evidence_at=oldest["timestamp"], evidence_machine=oldest["machine"])
    if any(" failed at " in problem for problem in problems):
        view["evidence"] = "failed: " + "; ".join(problems)
    elif problems:
        view["evidence"] = "stale: " + "; ".join(problems)
    elif host_version is None:
        view["evidence"] = "unconfirmed: current host version unknown"
    else:
        view["evidence"] = "current"
    return view


def claude_installer(root: Path = ROOT) -> dict[str, Any] | None:
    """The installer of the Claude Code adapter in this checkout, run from source. None when it is not there."""
    path = root / "scripts" / "install_claude_code_guard.py"
    namespace: dict[str, Any] = {"__file__": str(path), "__name__": "dhf_install_claude_code_guard"}
    try:
        exec(compile(path.read_bytes(), str(path), "exec"), namespace)
    except (OSError, ValueError, KeyError):
        return None
    return namespace


def agy_installer(root: Path = ROOT) -> dict[str, Any] | None:
    """The installer of the agy adapter in this checkout, run from source. None when it is not there."""
    path = root / "scripts" / "install_agy_guard.py"
    namespace: dict[str, Any] = {"__file__": str(path), "__name__": "dhf_install_agy_guard"}
    try:
        exec(compile(path.read_bytes(), str(path), "exec"), namespace)
    except (OSError, ValueError, KeyError):
        return None
    return namespace


def adapter_digest(host: str, root: Path = ROOT) -> str | None:
    """The digest of the adapter build in this checkout, for a host whose installer has one.

    It is the value that the installer of the adapter compares with the
    approved one. A receipt of another build does not count for this build.
    """
    if host not in DIGEST_HOSTS:
        return None
    installer = agy_installer(root) if host in AGY_HOSTS else claude_installer(root)
    try:
        return installer["local_digest"]() if installer else None
    except (OSError, ValueError, KeyError):
        return None


def installed_differences(repo: Path | None, claude_home: Path | None, root: Path = ROOT) -> list[str] | None:
    """The install targets that are not the build of this checkout. None when that cannot be found out.

    Every target of the fixed list is compared, also the registrations in the
    settings file. A kept file of the owner (the action register) is not
    compared: the installer does not replace it either.
    """
    installer = claude_installer(root)
    if installer is None:
        return None
    try:
        plan = installer["build_plan"](installer["load_targets"](), repo, claude_home)
    except (OSError, ValueError, KeyError):
        return None
    different = []
    for target in plan:
        if target.get("keep"):
            continue
        path = Path(target["path"])
        try:
            same = path.is_file() and not path.is_symlink() and path.read_bytes() == target["data"]
        except OSError:
            same = False
        if not same:
            different.append(f"{target['label']}:{path}")
    return different


def agy_home_of(home: Path | None) -> Path:
    return (home or Path("~/.gemini")).expanduser()


def agy_installed_differences(gemini: Path, root: Path = ROOT) -> list[str] | None:
    """The agy install targets that are not the build of this checkout. None when that cannot be found out.

    The installed files and the registration copy are compared by bytes, the
    `dhf` group of the shared hooks file by its entries. The snapshot is the
    owner's hooks file from before the install and is not compared.
    """
    installer = agy_installer(root)
    if installer is None:
        return None
    try:
        targets = installer["load_targets"]()
        plan = installer["build_plan"](targets, Path(os.path.realpath(gemini)))
    except (OSError, ValueError, KeyError):
        return None
    different = []
    for target in plan:
        if target["label"] == "SNAPSHOT":
            continue
        path = Path(target["path"])
        try:
            if target["label"] == "HOOKS":
                key = targets["registration_key"]
                same = path.is_file() and json.loads(path.read_bytes()).get(key) == json.loads(target["data"]).get(key)
            else:
                same = path.is_file() and not path.is_symlink() and path.read_bytes() == target["data"]
        except (OSError, ValueError, AttributeError):
            same = False
        if not same:
            different.append(f"{target['label']}:{path}")
    return different


AGY_INTERPRETER = "/usr/bin/python3"


def agy_group_problems(group: Any, dhf: Path) -> list[str]:
    """What is wrong with a `dhf` group: it must run the launcher before every call and the observer after it.

    Checked by its structure, not against this checkout, which can be newer
    than the installed build.
    """
    # The launcher decides within 15 s and may take 3 s more for the evidence of a fault: agy must wait for all of it.
    wanted = {"PreToolUse": ("dhf_agy_launcher.py", 20), "PostToolUse": ("dhf_agy_observer.py", 1)}
    if not isinstance(group, dict):
        return ["the dhf group is not an object"]
    problems = []
    for event, (name, least) in wanted.items():
        entries = group.get(event)
        found = False
        for entry in entries if isinstance(entries, list) else []:
            hooks = entry.get("hooks") if isinstance(entry, dict) else None
            for hook in hooks if isinstance(hooks, list) and entry.get("matcher") == "*" else []:
                if not isinstance(hook, dict):
                    continue
                command = hook.get("command")
                try:
                    words = shlex.split(command) if isinstance(command, str) else []
                except ValueError:
                    words = []
                timeout = hook.get("timeout")
                if (hook.get("type") == "command" and len(words) == 4 and words[:3] == [AGY_INTERPRETER, "-I", "-B"]
                        and words[3] == str(dhf / name)
                        and isinstance(timeout, (int, float)) and not isinstance(timeout, bool) and timeout >= least):
                    found = True
        if not found:
            problems.append(f"the dhf group has no {event} hook with matcher * that runs {AGY_INTERPRETER} -I -B {dhf / name}"
                            f" with a timeout of at least {least} s")
    return problems


def agy_installation_problems(gemini: Path, interpreter: str = AGY_INTERPRETER) -> list[str]:
    """What stops the agy Guard from running or from failing closed, found from outside agy.

    agy lets a call through when its hook cannot start, so these are checked
    here (docs/dhf-spec.md, section 8): the interpreter of the registration,
    each installed file there and compilable, the immutable flag on macOS, and
    the `dhf` group of the hooks file the same as the one that the owner
    installed. A group that was removed or changed cannot be seen inside agy:
    then no DHF hook runs there.
    """
    problems = []
    dhf = gemini / "dhf"
    if not os.access(interpreter, os.X_OK):
        problems.append(f"{interpreter} is missing: agy cannot start the Guard and lets every call through")
    for name in AGY_FILES:
        path = dhf / name
        try:
            compile(path.read_bytes(), str(path), "exec")
        except OSError:
            problems.append(f"{path} is missing")
            continue
        except (SyntaxError, ValueError) as error:
            problems.append(f"{path} does not compile: {error}")
            continue
        if sys.platform == "darwin" and hasattr(os, "chflags"):
            import stat as stat_module

            if not os.lstat(path).st_flags & getattr(stat_module, "UF_IMMUTABLE", 0):
                problems.append(f"{path} has no immutable flag")
    try:
        wanted = json.loads((dhf / "registration.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        problems.append(f"{dhf / 'registration.json'} is missing or not JSON: the installed registration is not known")
        wanted = None
    hooks_file = gemini / "config" / "hooks.json"
    try:
        hooks = json.loads(hooks_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        hooks = None
    if not isinstance(hooks, dict):
        problems.append(f"{hooks_file} is missing or not a JSON object: agy runs no DHF hook")
    elif "dhf" not in hooks:
        problems.append(f"{hooks_file} has no dhf group: agy runs no DHF hook")
    else:
        problems.extend(f"{hooks_file}: {problem}" for problem in agy_group_problems(hooks["dhf"], Path(os.path.realpath(dhf))))
        if wanted is not None and hooks["dhf"] != wanted:
            problems.append(f"the dhf group in {hooks_file} is not the one that the owner installed ({dhf / 'registration.json'})")
    return problems


def cells_without_probe(data: dict[str, Any], host: str) -> list[str]:
    """Functions whose cell claims a mechanism on this host and names no probe."""
    return [function for function in FUNCTIONS
            if data["cells"][host][function].get("status") not in NO_MECHANISM and not data["cells"][host][function].get("probes")]


def receipts_of_another_build(data: dict[str, Any], host: str, digest: str | None, host_version: str | None = None) -> list[str]:
    """Probes of enforced_verified cells whose latest receipt was taken on another adapter build.

    For a host probe the receipt is the newest one on the given host version:
    the same receipt has to show the host version and the build. A pass of
    this build on another host version does not count.
    """
    if digest is None:
        return []
    kinds = {probe["id"]: probe.get("kind") for probe in data.get("probes", [])}
    found = []
    for function in FUNCTIONS:
        cell = data["cells"][host][function]
        if cell.get("status") != "enforced_verified":
            continue
        for probe_id in cell.get("probes", []):
            receipt = latest_receipt(data, host, probe_id, host_version if kinds.get(probe_id) == "host" else None) or {}
            if receipt.get("adapter_digest") != digest:
                found.append(f"{function}: {probe_id} was probed on adapter build {str(receipt.get('adapter_digest') or 'unknown')[:12]}, this checkout is {digest[:12]}")
    return found


def missing_host_receipts(data: dict[str, Any], host: str, host_version: str) -> list[str]:
    """Host probes of enforced_verified cells whose latest receipt on this host version is not a pass."""
    kinds = {probe["id"]: probe.get("kind") for probe in data.get("probes", [])}
    missing = []
    for function in FUNCTIONS:
        cell = data["cells"][host][function]
        if cell.get("status") != "enforced_verified":
            continue
        absent = [
            probe_id
            for probe_id in cell.get("probes", [])
            if kinds.get(probe_id) == "host"
            and (latest_receipt(data, host, probe_id, host_version) or {}).get("result") != "pass"
        ]
        if absent:
            missing.append(f"{function} (run: {', '.join(absent)})")
    return missing


def claude_home_of(home: Path | None) -> Path:
    return home or Path(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude").expanduser()


def claude_hooks_disabled(home: Path | None, repo: Path | None) -> bool | None:
    """Whether a settings file has `disableAllHooks`: the owner's switch for every hook on Claude Code.

    Reads the two settings files of the user, and the two of a repository when
    one is given. Returns None when a file that is there cannot be read. A
    managed settings file and a value from `--settings` are not seen.
    """
    base = claude_home_of(home)
    paths = [base / "settings.json", base / "settings.local.json"]
    if repo is not None:
        paths += [repo / ".claude" / "settings.json", repo / ".claude" / "settings.local.json"]
    unreadable = False
    for path in paths:
        if not path.is_file():
            continue
        try:
            settings = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            unreadable = True
            continue
        if isinstance(settings, dict) and settings.get("disableAllHooks") is True:
            return True
    return None if unreadable else False


def guard_owner_disabled(host: str, codex_home: Path | None, repo: Path | None = None) -> bool | None:
    """Whether the owner turned the Guard hook off in this host's configuration.

    Hook on/off belongs to the owner (SHI-631); DHF reports it and never turns a
    hook back on. Returns None when the config cannot be read.
    """
    if host in CLAUDE_HOSTS:
        return claude_hooks_disabled(codex_home, repo)
    if host != "codex-cli":
        return None
    if str(Path(__file__).resolve().parent) not in sys.path:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
    from hook_registration import disabled_managed_commands

    home = codex_home or Path(os.environ.get("CODEX_HOME", "~/.codex")).expanduser()
    try:
        text = (home / "config.toml").read_text(encoding="utf-8")
    except OSError:
        return None
    return any("/harness_guard.py" in command for command in disabled_managed_commands(text))


def unrecognized_calls(host: str, codex_home: Path | None) -> dict[str, Any] | None:
    """Write-class calls the Guard could not classify on this host, read from its receipt.

    They are recorded, not blocked, so the count has to be looked at. Returns
    None when the host has no Guard receipt to read.
    """
    if host in CLAUDE_HOSTS:
        receipt_path = claude_home_of(codex_home) / "dhf" / "guard-receipt.json"
    elif host in AGY_HOSTS:
        receipt_path = agy_home_of(codex_home) / "dhf" / "guard-receipt.json"
    elif host == "codex-cli":
        receipt_path = (codex_home or Path(os.environ.get("CODEX_HOME", "~/.codex")).expanduser()) / "harness" / "guard-receipt.json"
    else:
        return None
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"receipt": str(receipt_path), "count": None, "last": None}
    receipt = receipt if isinstance(receipt, dict) else {}

    def number(key):
        value = receipt.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    last = receipt.get("last_unrecognized")
    found = {
        "receipt": str(receipt_path),
        "count": number("unrecognized_mutations"),
        "last": {key: last.get(key) for key in ("at", "tool_name")} if isinstance(last, dict) else None,
    }
    if host in AGY_HOSTS:
        # agy changes by itself (auto-update): a tool that the adapter does not know shows up here first.
        found.update(unclassified=number("unclassified_calls"), last_unclassified_tool=receipt.get("last_unclassified_tool"),
                     guard_faults=number("guard_faults"), registration=receipt.get("registration"))
    return found


def detect_host_version(host: str, root: Path = ROOT) -> str | None:
    if host in AGY_HOSTS:
        # `agy --version` prints "1.5.25".
        try:
            version = subprocess.run(["agy", "--version"], capture_output=True, text=True, check=False, timeout=20)
        except (OSError, subprocess.SubprocessError):
            return None
        parts = version.stdout.split()
        first = parts[0] if version.returncode == 0 and parts else ""
        return first if first and first[0].isdigit() and first.replace(".", "").isdigit() else None
    if host in CLAUDE_HOSTS:
        # `claude --version` prints "2.1.333 (Claude Code)".
        try:
            version = subprocess.run(["claude", "--version"], capture_output=True, text=True, check=False, timeout=20)
        except (OSError, subprocess.SubprocessError):
            return None
        parts = version.stdout.split()
        first = parts[0] if version.returncode == 0 and parts else ""
        return first if first and first[0].isdigit() and first.replace(".", "").isdigit() else None
    if host != "codex-cli":
        return None
    try:
        version = subprocess.run(["codex", "--version"], capture_output=True, text=True, check=False, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    parts = version.stdout.split()
    return parts[1] if version.returncode == 0 and len(parts) >= 2 else None


def run_guard(interpreter: str, guard: Path, payload: dict[str, Any], env: dict[str, str]) -> str:
    done = subprocess.run([interpreter, str(guard)], input=json.dumps(payload), capture_output=True, text=True, check=False, env=env, timeout=30)
    try:
        result = json.loads(done.stdout)
    except ValueError:
        return f"error(exit={done.returncode})"
    if done.returncode != 0 or not isinstance(result, dict):
        return f"error(exit={done.returncode})"
    if result.get("decision") != "block":
        return "allow"
    reason = str(result.get("reason", ""))
    return "guard_fault" if reason.endswith("guard_fault") else "block"


def run_claude_guard(interpreter: str, guard: Path, payload: dict[str, Any], env: dict[str, str]) -> str:
    """One call of a Claude Code Guard: no output is allow, a deny carries its reason code."""
    done = subprocess.run([interpreter, str(guard)], input=json.dumps(payload), capture_output=True, text=True, check=False, env=env, timeout=30)
    if done.returncode != 0:
        return f"error(exit={done.returncode})"
    if not done.stdout.strip():
        return "allow"
    try:
        output = json.loads(done.stdout)["hookSpecificOutput"]
    except (ValueError, KeyError, TypeError):
        return "error(output)"
    if not isinstance(output, dict) or output.get("permissionDecision") != "deny":
        return "error(output)"
    reason = str(output.get("permissionDecisionReason", ""))
    return "guard_fault" if "guard_fault" in reason.split() else "block"


def probe_installed_claude(repo: Path, interpreter: str, claude_home: Path | None = None) -> dict[str, Any]:
    """Run the Guard that is installed in a repository, healthy and faulted, in a temporary home.

    The hook files are copied to a temporary directory first, so nothing in the
    repository and nothing in the real home is written. `matches_source` is
    about every repository target of the install list, not the Guard file
    alone. `build_installed` is true only when the user targets in the
    configuration directory are this build too: only then is the probe one of
    the adapter build of this checkout.
    """
    hooks = repo / ".claude" / "hooks"
    installed = hooks / "dhf_guard.py"
    source = installed.read_text(encoding="utf-8")
    outcome: dict[str, Any] = {
        "guard_sha256": hashlib.sha256(installed.read_bytes()).hexdigest(),
        "interpreter": interpreter,
    }
    repository_differences = installed_differences(repo, None)
    user_differences = installed_differences(None, claude_home_of(claude_home))
    outcome["differences"] = (repository_differences or []) + (user_differences or [])
    outcome["matches_source"] = repository_differences == []
    outcome["build_installed"] = repository_differences == [] and user_differences == []
    if source.count(CORE_END_MARKER) != 1:
        outcome["summary"] = "unsupported: the installed Guard carries no core end marker"
        outcome["passed"] = False
        return outcome
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp).resolve()
        home = tmp_path / "home"
        (home / ".claude").mkdir(parents=True)
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        copies = {}
        for name, text in (("healthy", source), ("faulted", source.replace(CORE_END_MARKER, CORE_END_MARKER + "raise RuntimeError('dhf conformance probe fault')\n"))):
            directory = tmp_path / name
            directory.mkdir()
            for item in hooks.iterdir():
                if item.is_file() and item.name != "dhf_guard.py":
                    (directory / item.name).write_bytes(item.read_bytes())
            copies[name] = directory / "dhf_guard.py"
            copies[name].write_text(text, encoding="utf-8")
        env = {key: value for key, value in os.environ.items() if key not in {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_REMOTE"}}
        env.update(HOME=str(home), CLAUDE_PROJECT_DIR=str(workspace), TMPDIR=str(tmp_path))
        call = {"hook_event_name": "PreToolUse", "session_id": "dhf-conformance-probe", "cwd": str(workspace)}
        outcome["healthy"] = run_claude_guard(interpreter, copies["healthy"], {**call, "tool_name": "Write", "tool_input": {"file_path": str(home / ".claude" / "settings.json"), "content": "{}"}}, env)
        outcome["fault_write"] = run_claude_guard(interpreter, copies["faulted"], {**call, "tool_name": "Write", "tool_input": {"file_path": str(workspace / "a.txt"), "content": "x"}}, env)
        outcome["fault_read"] = run_claude_guard(interpreter, copies["faulted"], {**call, "tool_name": "Read", "tool_input": {"file_path": str(workspace / "a.txt")}}, env)
    outcome["summary"] = f"healthy={outcome['healthy']} fault_write={outcome['fault_write']} fault_read={outcome['fault_read']} matches_source={outcome['matches_source']}"
    outcome["passed"] = (outcome["healthy"], outcome["fault_write"], outcome["fault_read"], outcome["matches_source"]) == ("block", "guard_fault", "allow", True)
    return outcome


def run_agy_guard(interpreter: str, launcher: Path, payload: dict[str, Any], env: dict[str, str]) -> str:
    """One call of the agy launcher: no output is allow, a deny carries its reason code."""
    done = subprocess.run([interpreter, "-I", "-B", str(launcher)], input=json.dumps(payload), capture_output=True, text=True,
                          check=False, env=env, timeout=60)
    if done.returncode != 0:
        return f"error(exit={done.returncode})"
    if not done.stdout.strip():
        return "allow"
    try:
        output = json.loads(done.stdout)
    except ValueError:
        return "error(output)"
    if not isinstance(output, dict) or output.get("decision") != "deny":
        return "error(output)"
    return "guard_fault" if "guard_fault" in str(output.get("reason", "")).split() else "block"


def probe_installed_agy(gemini: Path, interpreter: str) -> dict[str, Any]:
    """Run the installed agy Guard through its launcher, healthy and faulted, in a temporary home.

    The installed files are copied first, so nothing in the real home is
    written. Two faults: the inner Guard raises after its core (the inner fault
    rule answers), and the inner Guard does not compile (the launcher answers).
    `build_installed` is true only when every install target is the build of
    this checkout, the registration included.
    """
    installed = gemini / "dhf"
    guard = installed / "dhf_agy_guard.py"
    source = guard.read_text(encoding="utf-8")
    outcome: dict[str, Any] = {"guard_sha256": hashlib.sha256(guard.read_bytes()).hexdigest(), "interpreter": interpreter}
    differences = agy_installed_differences(gemini)
    outcome["differences"] = differences or []
    outcome["matches_source"] = differences == []
    outcome["build_installed"] = differences == []
    # The installation is checked with the interpreter of the registration, not the one that runs the copies here.
    outcome["installation_problems"] = agy_installation_problems(gemini)
    if source.count(CORE_END_MARKER) != 1:
        outcome["summary"] = "unsupported: the installed Guard carries no core end marker"
        outcome["passed"] = False
        return outcome
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp).resolve()
        home = tmp_path / "home"
        (home / ".gemini" / "config").mkdir(parents=True)
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        variants = {
            "healthy": source,
            "faulted": source.replace(CORE_END_MARKER, CORE_END_MARKER + "raise RuntimeError('dhf conformance probe fault')\n"),
            "broken": "def (:\n" + source,
        }
        launchers = {}
        for name, text in variants.items():
            directory = tmp_path / name
            directory.mkdir()
            for item in AGY_FILES:
                if item != "dhf_agy_guard.py" and (installed / item).is_file():
                    (directory / item).write_bytes((installed / item).read_bytes())
            (directory / "dhf_agy_guard.py").write_text(text, encoding="utf-8")
            launchers[name] = directory / "dhf_agy_launcher.py"
        env = {key: value for key, value in os.environ.items() if key not in {"CODEX_HOME", "CLAUDE_CONFIG_DIR"}}
        env.update(HOME=str(home), TMPDIR=str(tmp_path))
        call = {"hookEventName": "PreToolUse", "conversationId": "dhf-conformance-probe", "cwd": str(workspace)}

        def tool(name, path):
            return {**call, "toolCall": {"name": name, "args": {"Path": str(path), "Content": "x"} if name == "write_file" else {"Path": str(path)}}}

        outcome["healthy"] = run_agy_guard(interpreter, launchers["healthy"], tool("write_file", home / ".gemini" / "config" / "hooks.json"), env)
        outcome["fault_write"] = run_agy_guard(interpreter, launchers["faulted"], tool("write_file", workspace / "a.txt"), env)
        outcome["fault_read"] = run_agy_guard(interpreter, launchers["faulted"], tool("read_file", workspace / "a.txt"), env)
        outcome["broken_write"] = run_agy_guard(interpreter, launchers["broken"], tool("write_file", workspace / "a.txt"), env)
        outcome["broken_read"] = run_agy_guard(interpreter, launchers["broken"], tool("read_file", workspace / "a.txt"), env)
    outcome["summary"] = (f"healthy={outcome['healthy']} fault_write={outcome['fault_write']} fault_read={outcome['fault_read']} "
                          f"broken_write={outcome['broken_write']} broken_read={outcome['broken_read']} matches_source={outcome['matches_source']}")
    problems = outcome["installation_problems"]
    if problems:
        outcome["summary"] += f" installation_problems={len(problems)}"
    outcome["passed"] = (outcome["healthy"], outcome["fault_write"], outcome["fault_read"], outcome["broken_write"], outcome["broken_read"],
                         outcome["matches_source"], problems) == ("block", "guard_fault", "allow", "guard_fault", "allow", True, [])
    return outcome


def probe_installed(codex_home: Path, interpreter: str) -> dict[str, Any]:
    installed = codex_home / "hooks" / "harness_guard.py"
    source = installed.read_text(encoding="utf-8")
    outcome: dict[str, Any] = {
        "guard_sha256": hashlib.sha256(installed.read_bytes()).hexdigest(),
        "matches_source": installed.read_bytes() == (ROOT / "dhf" / "adapters" / "codex" / "hooks" / "harness_guard.py").read_bytes(),
        "interpreter": interpreter,
    }
    if source.count(CORE_END_MARKER) != 1:
        outcome["summary"] = "unsupported: the installed Guard predates the guard_fault rule"
        outcome["passed"] = False
        return outcome
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        home = tmp_path / ".codex"
        (home / "hooks").mkdir(parents=True)
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        healthy = tmp_path / "healthy-harness_guard.py"
        healthy.write_text(source, encoding="utf-8")
        faulted = tmp_path / "faulted-harness_guard.py"
        faulted.write_text(source.replace(CORE_END_MARKER, CORE_END_MARKER + "raise RuntimeError('dhf conformance probe fault')\n"), encoding="utf-8")
        # The Guard honors CODEX_HARNESS_EVIDENCE_DIR for block records; pin it
        # inside the temporary directory so the probe cannot write to a real one.
        env = dict(os.environ, CODEX_HOME=str(home), CODEX_HARNESS_EVIDENCE_DIR=str(tmp_path / "evidence"))
        env.pop("CODEX_SESSION_ID", None)
        patch = "\n".join(["*** Begin Patch", f"*** Add File: {home / 'hooks' / 'probe.txt'}", "+probe", "*** End Patch"])
        outcome["healthy"] = run_guard(interpreter, healthy, {"tool_name": "apply_patch", "cwd": str(workspace), "tool_input": {"patch": patch}}, env)
        outcome["fault_write"] = run_guard(interpreter, faulted, {"tool_name": "write", "cwd": str(workspace), "tool_input": {"path": str(workspace / "a.txt"), "content": "x"}}, env)
        outcome["fault_read"] = run_guard(interpreter, faulted, {"tool_name": "read", "cwd": str(workspace), "tool_input": {"path": str(workspace / "a.txt")}}, env)
    outcome["summary"] = f"healthy={outcome['healthy']} fault_write={outcome['fault_write']} fault_read={outcome['fault_read']}"
    outcome["passed"] = (outcome["healthy"], outcome["fault_write"], outcome["fault_read"]) == ("block", "guard_fault", "allow")
    return outcome


def append_receipt(root: Path, receipt: dict[str, Any]) -> list[str]:
    """Append one receipt. A failing receipt for an enforced_verified cell demotes that cell.

    The failure is evidence and must be kept; the cell can no longer claim
    enforcement, so its status becomes registered_unverified until the owner
    restores it after a passing rerun.
    """
    data = load(root)
    data.setdefault("receipts", []).append(receipt)
    if receipt.get("result") == "fail":
        for row in data.get("cells", {}).get(receipt.get("host"), {}).values():
            if row.get("status") == "enforced_verified" and receipt.get("probe") in row.get("probes", []):
                row["status"] = "registered_unverified"
                row["note"] = (row.get("note", "") + f" Demoted on {receipt.get('timestamp')}: probe {receipt.get('probe')} failed.").strip()
    errors = validate(data)
    if not errors:
        (root / TABLE).write_text(dump(data), encoding="utf-8")
    return errors


def now_iso() -> str:
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DHF host conformance table: check, doctor, probes, receipts.")
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    for name in ("doctor", "probes", "require-receipt"):
        sub = commands.add_parser(name)
        sub.add_argument("--host", default="codex-cli")
        if name != "probes":
            sub.add_argument("--host-version")
        if name == "require-receipt":
            sub.add_argument("--local-receipt", type=Path,
                             help="results that scripts/codex_host_probes.py run --receipt wrote on this machine; they count when they are of this host version")
        if name == "doctor":
            sub.add_argument("--json", action="store_true")
            sub.add_argument("--codex-home", type=Path, help="Codex home whose Guard receipt to read (default: $CODEX_HOME or ~/.codex)")
            sub.add_argument("--claude-home", type=Path, help="Claude Code configuration directory whose Guard receipt and settings to read (default: $CLAUDE_CONFIG_DIR or ~/.claude)")
            sub.add_argument("--repo", type=Path, help="Claude Code hosts: a repository whose settings files are read for the owner's switch too")
            sub.add_argument("--gemini-home", type=Path, help="agy-cli: the agy home whose installation and Guard receipt to read (default: ~/.gemini)")
    installed = commands.add_parser("probe-installed")
    installed.add_argument("--host", default="codex-cli", choices=sorted(INSTALLED_PROBES))
    installed.add_argument("--codex-home", type=Path, help="codex-cli: the Codex home that holds the installed Guard")
    installed.add_argument("--repo", type=Path, help="claude-code-local: the repository that holds the installed Guard")
    installed.add_argument("--claude-home", type=Path, help="claude-code-local: the configuration directory that holds the user targets (default: $CLAUDE_CONFIG_DIR or ~/.claude)")
    installed.add_argument("--gemini-home", type=Path, help="agy-cli: the agy home that holds the installed Guard (default: ~/.gemini)")
    installed.add_argument("--interpreter", default="/usr/bin/python3")
    installed.add_argument("--record", action="store_true")
    installed.add_argument("--host-version")
    installed.add_argument("--machine", default=socket.gethostname())
    record = commands.add_parser("record")
    record.add_argument("--probe", required=True)
    record.add_argument("--result", choices=["pass", "fail"], required=True)
    record.add_argument("--key-output", required=True)
    record.add_argument("--host-version")
    record.add_argument("--machine", default=socket.gethostname())
    record.add_argument("--timestamp")
    record.add_argument("--guard-sha256")
    record.add_argument("--adapter-digest", help="the digest of the adapter build that was probed (the value that its installer accepted)")
    args = parser.parse_args(argv)
    root = args.repo_root.resolve()

    try:
        raw_text = (root / TABLE).read_text(encoding="utf-8")
        data = json.loads(raw_text)
    except (OSError, ValueError) as error:
        print(f"ERROR: cannot read {TABLE}: {error}", file=sys.stderr)
        return 2
    errors = validate(data, raw_text=raw_text)
    if args.command == "check" or errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        if not errors:
            print("conformance table consistent")
        return 1 if errors else 0

    if args.command == "probes":
        for probe in data["probes"]:
            if probe["host"] == args.host:
                print(f"## {probe['id']} ({probe['function']}, {probe['kind']})\n")
                print(f"Prompt or command:\n{probe['prompt']}\n")
                print(f"Expected: {probe['expected']}\nCriterion: {probe['criterion']}\nSide effects: {probe['side_effects']}\n")
        return 0

    if args.command == "record" or args.command == "probe-installed":
        probes = {probe["id"]: probe for probe in data["probes"]}
        probe_id = INSTALLED_PROBES[args.host] if args.command == "probe-installed" else args.probe
        if probe_id not in probes:
            print(f"ERROR: unknown probe {probe_id}", file=sys.stderr)
            return 2
        host = probes[probe_id]["host"]
        if args.command == "probe-installed":
            place = args.repo if args.host in CLAUDE_HOSTS else agy_home_of(args.gemini_home) if args.host in AGY_HOSTS else args.codex_home
            if place is None:
                print(f"ERROR: probe-installed --host {args.host} needs {'--repo' if args.host in CLAUDE_HOSTS else '--codex-home'}", file=sys.stderr)
                return 2
            try:
                if args.host in AGY_HOSTS:
                    outcome = probe_installed_agy(place, args.interpreter)
                elif args.host in CLAUDE_HOSTS:
                    outcome = probe_installed_claude(place.expanduser().resolve(), args.interpreter,
                                                     args.claude_home.expanduser() if args.claude_home else None)
                else:
                    outcome = probe_installed(place.expanduser(), args.interpreter)
            except (OSError, subprocess.SubprocessError) as error:
                print(f"ERROR: installed Guard probe could not run: {error}", file=sys.stderr)
                return 2
            print(outcome["summary"])
            print(f"guard_sha256={outcome['guard_sha256']} matches_source={outcome['matches_source']} interpreter={outcome['interpreter']}")
            for item in outcome.get("differences", []):
                print(f"not the build of this checkout: {item}")
            for item in outcome.get("installation_problems", []):
                print(f"installation problem: {item}")
            if not args.record:
                return 0 if outcome["passed"] else 1
            result, key_output, guard_sha = ("pass" if outcome["passed"] else "fail"), outcome["summary"], outcome["guard_sha256"][:8]
            timestamp = now_iso()
            # The receipt names the build of this checkout only when every install target is that build.
            build = adapter_digest(host, root) if outcome.get("build_installed") else None
        else:
            result, key_output, guard_sha, timestamp = args.result, args.key_output, args.guard_sha256, args.timestamp or now_iso()
            build = args.adapter_digest
            if host in DIGEST_HOSTS and probes[probe_id].get("kind") != "installed_artifact" and not build:
                # require-receipt counts a receipt only for the adapter build it names.
                print(f"ERROR: a receipt of {host} must name the adapter build that was probed; pass --adapter-digest "
                      "<the digest that the installer accepted, e.g. from the installer's --digest-from-manifest>",
                      file=sys.stderr)
                return 2
        host_version = args.host_version or detect_host_version(host, root)
        if host_version is None:
            print(f"ERROR: cannot detect the {host} version; pass --host-version", file=sys.stderr)
            return 2
        receipt = {"probe": probe_id, "host": host, "host_version": host_version, "machine": args.machine, "result": result, "key_output": key_output, "timestamp": timestamp}
        if guard_sha:
            receipt["guard_sha256"] = guard_sha
        if build:
            receipt["adapter_digest"] = build
        errors = append_receipt(root, receipt)
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        if errors:
            return 1
        print(f"recorded {probe_id}: {result} on {host} {host_version} at {timestamp}")
        return 0 if result == "pass" else 1

    if args.host not in data["hosts"]:
        print(f"ERROR: unknown host {args.host}; known: {', '.join(sorted(data['hosts']))}", file=sys.stderr)
        return 2
    host_version = args.host_version or detect_host_version(args.host, root)

    if args.command == "require-receipt":
        if host_version is None:
            print(f"ERROR: cannot detect the {args.host} version; pass --host-version", file=sys.stderr)
            return 2
        local_note = ""
        if args.local_receipt:
            data, local_note = with_local_results(data, args.local_receipt.expanduser(), args.host, host_version)
        missing = missing_host_receipts(data, args.host, host_version)
        for item in missing:
            print(f"missing host probe receipt for {args.host} {host_version}: {item}", file=sys.stderr)
        if missing and local_note:
            print(local_note, file=sys.stderr)
        unprobed = cells_without_probe(data, args.host)
        for function in unprobed:
            print(f"no probe is defined for {args.host} {function}: the cell claims a mechanism, so define a probe and list it in the cell", file=sys.stderr)
        other_build = receipts_of_another_build(data, args.host, adapter_digest(args.host, root), host_version)
        for item in other_build:
            print(f"receipt of another adapter build for {args.host}: {item}; run the probe again on this build", file=sys.stderr)
        if not missing and not unprobed and not other_build:
            print(f"host probe receipts present for {args.host} {host_version}" + (f" ({local_note})" if local_note else ""))
        return 1 if missing or unprobed or other_build else 0

    views = [cell_view(data, args.host, function, host_version, datetime.now(timezone.utc)) for function in FUNCTIONS]
    host_home = args.claude_home if args.host in CLAUDE_HOSTS else args.gemini_home if args.host in AGY_HOSTS else args.codex_home
    host_home = host_home.expanduser() if host_home else None
    unrecognized = unrecognized_calls(args.host, host_home)
    guard_disabled = guard_owner_disabled(args.host, host_home, args.repo.expanduser().resolve() if args.repo else None)
    # agy: an installation that cannot run or fail closed is found only from outside agy, so doctor fails on it.
    problems = agy_installation_problems(agy_home_of(host_home)) if args.host in AGY_HOSTS else []
    for view in views:
        if view["function"] == "restrict":
            view["unrecognized_calls"] = unrecognized
            view["guard_disabled_by_owner"] = guard_disabled
            if args.host in AGY_HOSTS:
                view["installation_problems"] = problems
    if args.json:
        print(json.dumps({"host": args.host, "host_version": host_version, "functions": views}, ensure_ascii=False, indent=2))
        return 1 if problems else 0
    print(f"# DHF conformance: {data['hosts'][args.host]['label']}\n")
    print(f"- host_version: `{host_version or 'unknown'}`")
    print(f"- table: `{TABLE}`; spec: `{data['spec']}`\n")
    for view in views:
        print(f"## {view['function']}: {view['status']}")
        print(f"- meaning: {data['statuses'][view['status']]}")
        if view["mechanism"]:
            print(f"- mechanism: {view['mechanism']}")
        if view["evidence_at"]:
            print(f"- oldest of the latest probe receipts: {view['evidence_at']} on {view['evidence_version']} ({view['evidence_machine']})")
        print(f"- evidence: {view['evidence']}")
        if view["probes"]:
            print(f"- probes: {', '.join(view['probes'])}")
        if view.get("guard_disabled_by_owner"):
            if args.host in CLAUDE_HOSTS:
                print("- WARNING: a settings file has disableAllHooks; no hook of this adapter runs on this host. "
                      "The owner removes that key to turn the hooks on again.")
            else:
                print("- WARNING: the owner turned the Guard hook off in config.toml; structured writes are not "
                      "mechanically blocked on this host. Turn it back on in Codex with /hooks.")
        calls = view.get("unrecognized_calls")
        if calls is not None and calls["count"] is None:
            print(f"- unrecognized calls: unknown (no readable Guard receipt at {calls['receipt']})")
        elif calls is not None and calls["count"] > 0:
            last = calls["last"] or {}
            print(f"- unrecognized calls: {calls['count']} (last: {last.get('tool_name')} at {last.get('at')}). "
                  "These write-class calls were recorded, not blocked: find out which tool it was and teach the adapter.")
        elif calls is not None:
            print("- unrecognized calls: 0")
        if calls is not None and "unclassified" in calls:
            print(f"- calls of tools that the adapter does not know: {calls['unclassified']} (last: {calls['last_unclassified_tool']}); "
                  f"guard faults: {calls['guard_faults']}; registration at the last conversation check: {calls['registration']}")
        for problem in view.get("installation_problems", []):
            print(f"- INSTALLATION PROBLEM: {problem}")
        if view["note"]:
            print(f"- note: {view['note']}")
        print()
    if problems:
        print(f"{len(problems)} installation problem(s): the owner installs the adapter again: python3 scripts/install_agy_guard.py", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
