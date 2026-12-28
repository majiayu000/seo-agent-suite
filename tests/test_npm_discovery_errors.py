"""Directory enumeration failures are collection errors, not empty package inventories."""
import errno
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from seo_agent_suite import cli


class NpmDiscoveryErrorTests(unittest.TestCase):
    def test_scan_error_is_distinct_from_an_empty_or_excluded_directory(self):
        repo = cli.load_script("repo_seo_baseline.py")
        root = Path("fixture")
        denied = PermissionError(errno.EACCES, "test fixture denied", str(root))
        with patch.object(os, "scandir", side_effect=denied) as scan, \
                patch.object(Path, "exists", return_value=False):
            manifests = repo.collect_manifests(root)
            self.assertEqual(manifests["npm"], [])
            err, = manifests["errors"]
            self.assertEqual((err["path"], err["status"], err["reason_code"]),
                             (".", "error", "manifest_discovery_error"))
            scan.assert_called_once()
            scan.reset_mock()
            self.assertEqual(repo.collect_manifests(root / "node_modules")["errors"], [])
            scan.assert_not_called()
