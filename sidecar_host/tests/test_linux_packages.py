import os
import re
import runpy
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGES = runpy.run_path(str(ROOT / "linux/otter/packages.py"))


class LinuxPackagesTest(unittest.TestCase):
    def test_install_hint_is_one_pasteable_apt_command(self):
        command = PACKAGES["INSTALL_COMMAND"]
        self.assertTrue(command.startswith("sudo apt install "))
        names = command.removeprefix("sudo apt install ").split(" ")
        self.assertEqual(tuple(names), PACKAGES["RUNTIME_PACKAGES"])
        for name in names:
            # Debian package names: no slashes or commas, so apt takes each one as written.
            self.assertRegex(name, r"^[a-z0-9][a-z0-9.+-]+$")

    @unittest.skipIf(os.name == "nt", "package-deb.sh runs under a POSIX shell")
    def test_deb_depends_come_from_the_same_list(self):
        script = (ROOT / "linux/scripts/package-deb.sh").read_text()
        self.assertIn("Depends: $depends", script)
        line = re.search(r"^depends=.*$", script, re.M)[0]
        depends = subprocess.run(
            ["bash", "-c", f'linux_dir="{ROOT}/linux"; {line}; printf %s "$depends"'],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        self.assertEqual(depends, ", ".join(PACKAGES["RUNTIME_PACKAGES"]))


if __name__ == "__main__":
    unittest.main()
