"""Check Pexafy access or save a new key in the current Windows user's vault."""

import argparse
from getpass import getpass
import os
from pathlib import Path
import sys
from threading import Event

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lazyref import pexafy_credentials as vault
from lazyref.network import Network


def check_usage(network, key):
    data = network.json("https://api.pexafy.com/api/v1/usage/by-key",
                        headers={"X-API-Key": key, "Accept": "application/json"})
    if not isinstance(data, dict) or data.get("success") is not True or not isinstance(data.get("data"), dict):
        raise ValueError("Invalid Pexafy status")
    keys = data["data"].get("keys")
    if not isinstance(keys, list) or not keys:
        raise ValueError("Missing usage information")
    counts = [item.get("requests_this_month") for item in keys if isinstance(item, dict)]
    if len(counts) != len(keys) or not all(type(count) is int and count >= 0 for count in counts):
        raise ValueError("Invalid usage counter")
    return sum(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true", help="Enter a new key at a hidden prompt")
    args = parser.parse_args()
    network = Network(Event())
    try:
        key = vault.load_key()
        if args.save:
            if key is not None:
                print("Already configured. The existing key was preserved.")
                return 1
            if os.name != "nt" or not sys.stdin.isatty():
                print("Use an interactive Windows terminal for secure key entry.")
                return 1
            key = vault.validate_key(getpass("Pexafy API key: ").strip())
        if not key:
            print("No Pexafy key found. Create one at https://pexafy.com/dashboard/api-keys/create/ and run with --save.")
            return 1
        count = check_usage(network, key)
        if args.save:
            vault.save_key(key)
            print("Saved in Windows Credential Manager.")
        print("Pexafy access verified. Requests this month across active keys:", count)
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print("Pexafy check failed:", type(exc).__name__)
        return 1
    finally:
        network.close()


if __name__ == "__main__":
    raise SystemExit(main())
