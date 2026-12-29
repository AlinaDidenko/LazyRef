"""One-time Openverse registration and status check for this Windows account."""

import argparse
import os
from pathlib import Path
import sys
from threading import Event
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lazyref.access import SourceBlocked
from lazyref.network import Network
from lazyref import openverse_credentials as vault


def register(network, email):
    if os.name != "nt":
        raise OSError("Windows Credential Manager is required")
    if vault.load_client() is not None:
        raise FileExistsError("Openverse client already configured")
    if not email or "@" not in email or len(email) > 254:
        raise ValueError("Invalid email")
    data = network.post_json("https://api.openverse.org/v1/auth_tokens/register/", {
        "name": f"LazyRef Desktop {uuid4().hex[:12]}",
        "description": ("Personal installation of LazyRef, a desktop photo reference finder for artists. "
                        "A user-initiated search requests one page of photographs. The app screens "
                        "thumbnails for visual relevance and saves selected references with their "
                        "original links, creators and license details."),
        "email": email,
    })
    if not isinstance(data, dict):
        raise ValueError("Invalid Openverse response")
    vault.save_client(vault.Client(data.get("client_id"), data.get("client_secret")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--register", action="store_true", help="Create a new client and email a verification link")
    args = parser.parse_args()
    network = Network(Event())
    try:
        if args.register:
            if vault.load_client() is not None:
                print("Already configured. No new registration was made.")
                return 1
            email = input("Email for Openverse verification: ").strip()
            register(network, email)
            print("Saved in Windows Credential Manager. Verify the email, then run this tool without --register.")
            return 0
        from lazyref.openverse_auth import check_access
        info = check_access(network)
        if not info:
            print("No Openverse client found. Run with --register to set one up.")
            return 1
        print("Openverse email verified:", info["verified"])
        print("Rate limit tier:", info["rate_limit_model"])
        return 0 if info["verified"] else 1
    except SourceBlocked as exc:
        print("Openverse blocked this request:", exc.reason)
        return 1
    except (OSError, ValueError, RuntimeError) as exc:
        # Never log registration or token responses.
        print("Openverse setup failed:", type(exc).__name__)
        return 1
    finally:
        network.close()


if __name__ == "__main__":
    raise SystemExit(main())
