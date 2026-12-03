# SPDX-License-Identifier: MIT
"""A build made in a fork keeps updating from that fork by default."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tab_companion import updates  # noqa: E402

TOOL = ROOT / "tools/write-app-build-metadata.py"


def write_metadata(root, **env):
    full = dict(os.environ, APP_BUILD_RUN_ID="7", APP_BUILD_RUN_NUMBER="3",
                APP_BUILD_HEAD_SHA="a" * 40, APP_BUILD_BRANCH="main", **env)
    if "APP_BUILD_REPOSITORY" not in env:
        full.pop("APP_BUILD_REPOSITORY", None)
    return subprocess.run([sys.executable, str(TOOL), str(root)], env=full,
                          capture_output=True, text=True)


class AppBuildRepositoryTests(unittest.TestCase):
    def test_metadata_records_the_building_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = write_metadata(tmp, APP_BUILD_REPOSITORY="https://github.com/someone/tab-companion")
            self.assertEqual(result.returncode, 0, result.stderr)
            record = json.loads((Path(tmp) / "usr/share/tab-companion/app-build.json").read_text())
            self.assertEqual(record["repository"], "https://github.com/someone/tab-companion")
            self.assertEqual(record["run_id"], 7)

    def test_metadata_without_repository_keeps_the_old_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(write_metadata(tmp).returncode, 0)
            record = json.loads((Path(tmp) / "usr/share/tab-companion/app-build.json").read_text())
            self.assertNotIn("repository", record)

    def test_metadata_rejects_another_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = write_metadata(tmp, APP_BUILD_REPOSITORY="https://github.com/someone/other")
            self.assertNotEqual(result.returncode, 0)

    def test_default_app_repo_follows_the_installed_build(self):
        fork = "https://github.com/someone/tab-companion"
        self.assertEqual(updates.default_app_repo({"repository": fork}), fork)
        self.assertEqual(updates.default_app_repo({"repository": fork + ".git"}), fork)
        for bad in ("https://github.com/someone/other", "https://evil.example/someone/tab-companion",
                    "not a url", 5, None):
            self.assertEqual(updates.default_app_repo({"repository": bad}), updates.APP_REPO, bad)
        self.assertEqual(updates.default_app_repo({}), updates.APP_REPO)

    def test_workflow_passes_the_repository_to_every_build(self):
        workflow = (ROOT / ".github/workflows/build-updates.yml").read_text()
        self.assertEqual(workflow.count(
            "APP_BUILD_REPOSITORY: ${{ github.server_url }}/${{ github.repository }}"), 3)
        self.assertIn('-e APP_BUILD_REPOSITORY="$APP_BUILD_REPOSITORY"', workflow)


if __name__ == "__main__":
    unittest.main()
