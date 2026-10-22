"""Verify the template structure and the local links in the Roadmap content."""

import subprocess
import sys

from verify_template import verify

if __name__ == "__main__":
    verify()
    raise SystemExit(
        subprocess.run([sys.executable, "tools/scripts/check-roadmap.py"], check=False).returncode
    )
