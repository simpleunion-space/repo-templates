"""Check the template contract and the generated Ansible directory layout."""

from pathlib import Path

from verify_template import verify

if __name__ == "__main__":
    verify()
    for name in ("src/playbooks", "src/roles", "src/inventories"):
        if not Path(name).is_dir():
            raise SystemExit(f"Required Ansible directory is missing: {name}")
    for name in ("tests/.gitkeep", ".ansible-lint"):
        if not Path(name).is_file():
            raise SystemExit(f"Required Ansible file is missing: {name}")
