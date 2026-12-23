#!/usr/bin/env python3
"""
resolve_and_patch.py
─────────────────────────────────────────────────────────────────────────────
Resolves the current IP of one or more Docker containers on a custom
network (via `docker inspect`) and rewrites any `url:` field in a given
YAML config so its host matches the resolved IP — matched by PORT NUMBER,
not by where the field lives in the file. This means it works unmodified
across upgradinatorr.yml, renameinatorr.yml, blocklist_cleaner.yml, and
asset_cleanup.yml, even though they each structure their config
differently (flat instance lists vs. nested radarr/sonarr/plex blocks).

For shared Queue Manager ports, the YAML instance names must match the
container names. The wrapper supplies PyYAML from its virtual environment.

No hardcoded IPs, ever. No port mapping/exposure required — this works
for containers on a custom Docker network reachable directly from the
Unraid host, which is your setup.

Usage:
    resolve_and_patch.py <config.yml> <container:port> [<container:port> ...]

Example:
    resolve_and_patch.py upgradinatorr.yml radarr:7878 sonarr:8989

This edits the file in place. Run it immediately before the target
script, every time — cheap, and always correct even if a container's
IP has changed since the last run.
"""

import re
import subprocess
import sys


def resolve_ip(container_name: str) -> str | None:
    """Returns the container's current IP on whichever network(s) it's
    attached to, or None if the container isn't running / doesn't exist."""
    try:
        result = subprocess.run(
            [
                "docker", "inspect", "-f",
                "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}",
                container_name,
            ],
            capture_output=True, text=True, timeout=10,
        )
    except FileNotFoundError:
        print("ERROR: 'docker' command not found on this host.", file=sys.stderr)
        return None

    if result.returncode != 0:
        print(f"ERROR: docker inspect failed for '{container_name}': "
              f"{result.stderr.strip()}", file=sys.stderr)
        return None

    ips = [ip for ip in result.stdout.strip().split() if ip]
    if not ips:
        print(f"ERROR: '{container_name}' has no IP (is it running? "
              f"is it on host network mode?)", file=sys.stderr)
        return None

    return ips[0]


def instance_urls(content, pattern):
    """Group Queue Manager URL nodes by port without re-serializing the YAML."""
    if not re.search(r"""(?:^|[,{])\s*['"]?instances['"]?\s*:""", content, re.M):
        return {}
    try:
        import yaml
        root = yaml.compose(content, Loader=yaml.SafeLoader)
    except ImportError:
        sys.exit("Run the resolver with Queue Manager's virtualenv for PyYAML.")
    except yaml.YAMLError:
        sys.exit("Invalid YAML. No addresses changed.")

    if not isinstance(root, yaml.MappingNode):
        return {}
    instances = {k.value: v for k, v in root.value}.get("instances")
    if not isinstance(instances, yaml.SequenceNode):
        return {}

    groups = {}
    for item in instances.value:
        if not isinstance(item, yaml.MappingNode):
            sys.exit("Invalid Queue Manager instance.")
        fields = {k.value: v for k, v in item.value}
        url = fields.get("url")
        if isinstance(url, yaml.ScalarNode) and (match := pattern.match(url.value)):
            start = url.start_mark.index + int(url.style in ("'", '"'))
            if not content.startswith(url.value, start):
                sys.exit("Expected a plain or quoted instance URL.")
            groups.setdefault(match[3], []).append((fields.get("name"), start))
    return groups


def resolve_hosts(by_port, groups):
    single, hosts = {}, {}
    for port, addresses in by_port.items():
        if len(addresses) == 1 and len(groups.get(port, [])) <= 1:
            single[port] = next(iter(addresses.values()))
            continue
        remaining = addresses.copy()
        for name, start in groups.get(port, []):
            ip = remaining.pop(name.value, None) if name else None
            if not ip or start in hosts:
                sys.exit(f"Port {port} requires a distinct URL and matching name per container.")
            hosts[start] = ip
        if remaining:
            sys.exit(f"Missing matching instance for port {port}. No addresses changed.")
    return single, hosts


def main():
    if len(sys.argv) < 3:
        print(f"Usage: {sys.argv[0]} <config.yml> <container:port> [<container:port> ...]",
              file=sys.stderr)
        sys.exit(1)

    config_path = sys.argv[1]
    pairs = sys.argv[2:]

    by_port = {}
    had_error = False

    for pair in pairs:
        if ":" not in pair:
            print(f"ERROR: '{pair}' is not in container:port form.", file=sys.stderr)
            had_error = True
            continue
        container, port = pair.rsplit(":", 1)
        ip = resolve_ip(container)
        if ip is None:
            had_error = True
            continue
        by_port.setdefault(port, {})[container] = ip
        print(f"Resolved {container} -> {ip}:{port}")

    if had_error:
        print("One or more containers could not be resolved; leaving config "
              "unpatched for those entries and aborting to avoid pointing "
              "the script at a stale/wrong address.", file=sys.stderr)
        sys.exit(1)

    with open(config_path, "r") as f:
        content = f.read()

    # Matches http(s)://HOST:PORT and rewrites HOST only, for any PORT we
    # were asked to resolve. Leaves everything else (indentation, quoting,
    # comments, unrelated urls like Discord webhooks) untouched.
    matched = False

    def replace(match):
        nonlocal matched
        scheme, _host, port, rest = match.group(1), match.group(2), match.group(3), match.group(4)
        ip = hosts.get(match.start(), single.get(port))
        if ip:
            matched = True
            return f"{scheme}{ip}:{port}{rest}"
        return match.group(0)

    pattern = re.compile(r'(https?://)([^:/\s"\']+):(\d+)([/\s"\',}\]]|$)')
    single, hosts = resolve_hosts(by_port, instance_urls(content, pattern))
    new_content = pattern.sub(replace, content)

    if new_content != content:
        with open(config_path, "w") as f:
            f.write(new_content)
        print(f"Patched {config_path}")
    elif matched:
        print(f"Addresses already current in {config_path}")
    else:
        print(f"No matching url: fields found for ports {list(by_port)} "
              f"in {config_path} — check the file already has the right "
              f"ports configured.")


if __name__ == "__main__":
    main()
