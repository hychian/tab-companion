# SPDX-License-Identifier: MIT
"""Stable/testing update channels for the X810 port and kernel feeds."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tab_companion import updates
from tab_companion import x810_kernel_update as kernel
from tab_companion.updates import UpdateConfig, UpdateError, fetch_latest_build

OWNER, REPO = "someone", "x810-fedroid"
API = f"https://api.github.com/repos/{OWNER}/{REPO}"
PREFIX = "x810-fedora-port-build"
TAG_RE = kernel.RELEASE_TAG


def release(run_id, published, *, pre=False, draft=False, tag=None):
    return {"tag_name": tag or f"{PREFIX}-{run_id}", "draft": draft, "prerelease": pre,
            "published_at": f"2026-{published}T00:00:00Z", "assets": []}


def run(run_id, *, event="push", branch="main", conclusion="success"):
    return {"id": run_id, "run_number": 5, "run_attempt": 1, "event": event,
            "status": "completed", "conclusion": conclusion, "head_branch": branch,
            "head_sha": "a" * 40, "path": ".github/workflows/x810-fedora.yml"}


def api(routes):
    def fake(url, *, label="GitHub API response"):
        if url in routes:
            value = routes[url]
            if isinstance(value, Exception):
                raise value
            return value
        raise AssertionError(f"unexpected API call {url}")
    return fake


class ChannelReleaseSelectionTests(unittest.TestCase):
    def test_stable_uses_releases_latest(self):
        routes = {f"{API}/releases/latest": release(7, "11-01")}
        with patch.object(updates, "_api_json", side_effect=api(routes)):
            chosen = updates.select_channel_release(OWNER, REPO, TAG_RE, "stable")
        self.assertEqual(chosen["tag_name"], f"{PREFIX}-7")

    def test_stable_404_says_switch_to_testing(self):
        routes = {f"{API}/releases/latest": UpdateError("Could not fetch: HTTP Error 404: Not Found")}
        with patch.object(updates, "_api_json", side_effect=api(routes)):
            with self.assertRaisesRegex(UpdateError, "switch the update channel to Testing"):
                updates.select_channel_release(OWNER, REPO, TAG_RE, "stable")

    def test_testing_picks_newest_by_published_at_including_prerelease(self):
        routes = {f"{API}/releases?per_page=30": [
            release(7, "11-01"), release(9, "11-03", pre=True), release(8, "11-02", pre=True)]}
        with patch.object(updates, "_api_json", side_effect=api(routes)):
            chosen = updates.select_channel_release(OWNER, REPO, TAG_RE, "testing")
        self.assertEqual(chosen["tag_name"], f"{PREFIX}-9")

    def test_testing_returns_stable_when_it_is_newest(self):
        routes = {f"{API}/releases?per_page=30": [
            release(8, "11-02", pre=True), release(7, "11-05")]}
        with patch.object(updates, "_api_json", side_effect=api(routes)):
            chosen = updates.select_channel_release(OWNER, REPO, TAG_RE, "testing")
        self.assertEqual(chosen["tag_name"], f"{PREFIX}-7")

    def test_testing_ignores_drafts_and_foreign_tags(self):
        routes = {f"{API}/releases?per_page=30": [
            release(7, "11-01", pre=True), release(9, "11-09", draft=True),
            release(0, "11-10", tag="x810-kernel-0123456789abcdef")]}
        with patch.object(updates, "_api_json", side_effect=api(routes)):
            chosen = updates.select_channel_release(OWNER, REPO, TAG_RE, "testing")
        self.assertEqual(chosen["tag_name"], f"{PREFIX}-7")

    def test_unknown_channel_is_rejected(self):
        with self.assertRaises(UpdateError):
            updates.select_channel_release(OWNER, REPO, TAG_RE, "beta")


class PortChannelTests(unittest.TestCase):
    def _fetch(self, routes, channel="stable"):
        captured = {}

        def stop(owner, repo, run_id, artifact_name, release_tag_prefix,
                 expected_project=None, allow_prerelease=False):
            captured.update(run_id=run_id, allow_prerelease=allow_prerelease)
            raise UpdateError("stop here")

        with patch.object(updates, "_api_json", side_effect=api(routes)), \
                patch.object(updates, "_release_asset_for_run", side_effect=stop):
            with self.assertRaisesRegex(UpdateError, "stop here"):
                fetch_latest_build(f"https://github.com/{OWNER}/{REPO}", expected_project="x810-fedora",
                                   target={}, workflow_file="x810-fedora.yml", artifact_name="update",
                                   public_release=True, release_tag_prefix=PREFIX, channel=channel)
        return captured

    def test_port_channel_resolves_run_from_release_tag(self):
        routes = {f"{API}/releases/latest": release(47047624356, "12-03"),
                  f"{API}/actions/runs/47047624356": run(47047624356)}
        captured = self._fetch(routes)
        self.assertEqual(captured, {"run_id": 47047624356, "allow_prerelease": False})

    def test_testing_port_channel_allows_prerelease(self):
        routes = {f"{API}/releases?per_page=30": [release(12, "12-04", pre=True)],
                  f"{API}/actions/runs/12": run(12)}
        self.assertEqual(self._fetch(routes, "testing"), {"run_id": 12, "allow_prerelease": True})

    def test_port_channel_rejects_run_that_is_not_a_successful_main_push(self):
        for bad in (run(5, event="workflow_dispatch"), run(5, branch="dev"), run(5, conclusion="failure")):
            routes = {f"{API}/releases/latest": release(5, "12-03"), f"{API}/actions/runs/5": bad}
            with patch.object(updates, "_api_json", side_effect=api(routes)):
                with self.assertRaisesRegex(UpdateError, "not a successful push build"):
                    fetch_latest_build(f"https://github.com/{OWNER}/{REPO}", expected_project="x810-fedora",
                                       target={}, workflow_file="x810-fedora.yml", artifact_name="update",
                                       public_release=True, release_tag_prefix=PREFIX, channel="stable")

    def test_release_asset_allows_prerelease_only_when_asked(self):
        record = {"tag_name": f"{PREFIX}-12", "draft": False, "prerelease": True, "assets": [{
            "name": "update.zip", "size": 10,
            "browser_download_url": f"https://github.com/{OWNER}/{REPO}/releases/download/{PREFIX}-12/update.zip"}]}
        routes = {f"{API}/releases/tags/{PREFIX}-12": record}
        with patch.object(updates, "_api_json", side_effect=api(routes)):
            with self.assertRaises(UpdateError):
                updates._release_asset_for_run(OWNER, REPO, 12, "update", PREFIX)
            url, size = updates._release_asset_for_run(OWNER, REPO, 12, "update", PREFIX,
                                                       allow_prerelease=True)
        self.assertEqual(size, 10)


class KernelChannelTests(unittest.TestCase):
    def test_kernel_testing_channel_uses_newest_release(self):
        routes = {f"{API}/releases?per_page=30": [release(9, "12-04", pre=True)]}
        with patch.object(kernel, "_api_json", side_effect=api(routes)):
            with self.assertRaisesRegex(UpdateError, "manifest.json"):
                kernel.fetch_latest_x810_release(f"https://github.com/{OWNER}/{REPO}", "testing")

    def test_kernel_stable_404_says_switch_to_testing(self):
        routes = {f"{API}/releases/latest": UpdateError("Could not fetch: HTTP Error 404: Not Found")}
        with patch.object(kernel, "_api_json", side_effect=api(routes)):
            with self.assertRaisesRegex(UpdateError, "switch the update channel to Testing"):
                kernel.fetch_latest_x810_release(f"https://github.com/{OWNER}/{REPO}")


class ChannelConfigTests(unittest.TestCase):
    def test_configured_channel_defaults_to_stable(self):
        with tempfile.TemporaryDirectory() as temp:
            config = UpdateConfig(Path(temp) / "updates.json")
            self.assertEqual(kernel.configured_channel(config), "stable")
            config.values["x810_channel"] = "beta"
            self.assertEqual(kernel.configured_channel(config), "stable")
            config.set_channel("testing")
            self.assertEqual(kernel.configured_channel(UpdateConfig(config.path)), "testing")
            self.assertEqual(json.loads(config.path.read_text())["x810_channel"], "testing")
            with self.assertRaises(UpdateError):
                config.set_channel("beta")
        self.assertEqual(kernel.CHANNELS, ("stable", "testing"))


class ChannelUiContractTests(unittest.TestCase):
    src = Path(__file__).resolve().parents[1] / "src/tab_companion"

    def test_updates_page_has_channel_selector(self):
        page = (self.src / "updates_page.py").read_text()
        for needle in ("Adw.ComboRow", '_("Update channel")', '_("Stable")', '_("Testing")',
                       "set_channel(", "configured_channel("):
            self.assertIn(needle, page)
        call = page[page.index("build = fetch_latest_build("):]
        self.assertIn("channel=", call[:call.index(")\n")])

    def test_kernel_page_and_tui_follow_the_channel(self):
        for name in ("x810_kernel_update_page.py", "tui.py"):
            text = (self.src / name).read_text()
            self.assertIn("fetch_latest_x810_release(configured_repository(), configured_channel())", text)


class ReviewFixContractTests(unittest.TestCase):
    src = Path(__file__).resolve().parents[1] / "src/tab_companion"

    def test_tui_port_follows_channel(self):
        tui = (self.src / "tui.py").read_text()
        call = tui[tui.index("build = fetch_latest_build("):]
        call = call[:call.index("\n    )")]
        self.assertIn('channel=configured_channel(config) if key == "port" and x810 else None', call)
        self.assertIn("x810 = backend.has_port_update(record) and backend.has_kernel_update(target, record)", tui)

    def test_rollback_is_explained_not_hidden(self):
        page = (self.src / "updates_page.py").read_text()
        self.assertIn('_("The installed support package is newer than this channel\'s build.")', page)
        self.assertIn("downgrade", page[page.index("newer than this channel"):][:600])
        tui = (self.src / "tui.py").read_text()
        self.assertIn("newer than this channel's build", tui)

    def test_channel_change_resets_kernel_section(self):
        page = (self.src / "updates_page.py").read_text()
        handler = page[page.index("def _channel_changed"):]
        self.assertIn("self.kernel_section.channel_changed()", handler[:handler.index("def _set_status")])
        kernel = (self.src / "x810_kernel_update_page.py").read_text()
        method = kernel[kernel.index("def channel_changed(self)"):]
        method = method[:method.index("\n    def ")]
        self.assertIn("self.release = None", method)
        self.assertIn("self._refresh_apply()", method)


if __name__ == "__main__":
    unittest.main()
