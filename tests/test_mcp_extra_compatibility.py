"""Check the optional server's published SDK floor and real tool inventory."""

from __future__ import annotations

import asyncio
import sys
import tomllib
import unittest
from importlib.util import find_spec
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


class McpExtraCompatibilityTests(unittest.TestCase):
    @unittest.skipUnless(find_spec("packaging"), "optional PEP 508 parser not installed")
    def test_declared_floor_excludes_sdks_missing_server_instructions(self):
        from packaging.requirements import Requirement

        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        requirements = map(Requirement, project["project"]["optional-dependencies"]["mcp"])
        sdk, = (requirement for requirement in requirements if requirement.name == "mcp")
        for version in ("1.0.0", "1.1.0", "1.2.0", "1.2.1"):
            with self.subTest(version=version):
                self.assertNotIn(version, sdk.specifier)

    def test_real_server_instructions_and_tools(self):
        from seo_agent_suite.mcp_server import build_server

        try:
            from mcp.server.fastmcp import FastMCP
        except ModuleNotFoundError as exc:
            if exc.name == "mcp":
                self.skipTest("optional MCP SDK not installed")
            raise
        server = build_server()
        self.assertIsInstance(server, FastMCP)
        self.assertIn("Does not claim rankings", server.instructions)
        self.assertIn("findings[].confidence", server.instructions)
        for value in ("confirmed", "likely", "hypothesis"):
            with self.subTest(confidence=value):
                self.assertRegex(server.instructions, rf"\b{value}\b")
        tools = asyncio.run(server.list_tools())
        self.assertEqual({tool.name for tool in tools}, {"doctor", "repo_baseline", "site_meta"})


if __name__ == "__main__":
    unittest.main()
