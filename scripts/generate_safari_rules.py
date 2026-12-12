#!/usr/bin/env python3
"""Generate Safari Content Blocker rules from the original APK filter_15.txt.

Only exact AdGuard domain rules (||example.com^) are translated. All other
source lines remain untouched in the bundled original file and are counted
as unsupported here; notably, $network rules are not treated as DNS domains.
"""
import json
import re
from pathlib import Path

SOURCE = Path("Sources/AdGuardIOS/Resources/filter_15.txt")
OUTPUT = Path("Sources/SafariBlocker/BlockerRules.json")
DOMAIN_RULE = re.compile(r"^\|\|([A-Za-z0-9.-]+)\^$")

def main():
    if not SOURCE.is_file():
        raise SystemExit(f"Missing original APK filter: {SOURCE}")
    domains = set()
    unsupported = 0
    network_patterns = {}
    inventory = {"domain": 0, "exception": 0, "network": 0, "cosmetic": 0, "other": 0}
    for raw in SOURCE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("!") or (line.startswith("#") and not line.startswith(("##", "#@#", "#$#", "#?#"))):
            continue
        match = DOMAIN_RULE.fullmatch(line)
        if match:
            domain = match.group(1).lower().strip(".")
            labels = domain.split(".")
            if len(labels) >= 2 and all(
                label and len(label) <= 63 and label[0] != "-" and
                label[-1] != "-" and all(c.isalnum() or c == "-" for c in label)
                for label in labels
            ):
                inventory["domain"] += 1
                domains.add(domain)
                continue
        unsupported += 1
        if "$network" in line:
            inventory["network"] += 1
            pattern, _, modifiers = line.partition("$")
            kind = ("wildcard-port" if pattern.startswith("*:") else "other-network")
            key = kind + " $" + modifiers
            network_patterns[key] = network_patterns.get(key, 0) + 1
        elif line.startswith("@@"):
            inventory["exception"] += 1
        elif any(marker in line for marker in ("##", "#@#", "#$#", "#?#")):
            inventory["cosmetic"] += 1
        else:
            inventory["other"] += 1

    resource_types = ["image", "script", "style-sheet", "font", "media", "popup", "raw"]
    rules = []
    for domain in sorted(domains):
        escaped = re.escape(domain)
        # WebKit content blocker regex does not support alternation.
        # Separate exact hosts and subdomains; anchor to the URL authority.
        for pattern in (f"^https?://{escaped}[/:]", f"^https?://[^/@:]+\\.{escaped}[/:]"):
            rules.append({
                "trigger": {
                    "url-filter": pattern,
                    "resource-type": resource_types
                },
                "action": {"type": "block"}
            })
    print("Original APK network syntax inventory: " + json.dumps(network_patterns, sort_keys=True))
    print("Original APK rule inventory: " + json.dumps(inventory, sort_keys=True))
    print(f"Unique translated domains: {len(domains)}")
    OUTPUT.write_text(json.dumps(rules, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Generated {len(rules)} Safari rules directly from APK filter_15.txt; "
          f"left {unsupported} non-domain/unsupported source lines unchanged.")

if __name__ == "__main__":
    main()
