from __future__ import annotations

import repomind
from repomind import worker_discovery, worker_preflight
from repomind.mcp import create_server
from repomind.parsers import ParserRegistry


def test_b15_version_and_languages() -> None:
    assert repomind.__version__ == "2.0.0b15"
    langs = set(ParserRegistry().supported_languages)
    assert {"python", "javascript", "typescript", "jsx", "tsx", "go", "kotlin", "java", "csharp"} <= langs


def test_b15_packaged_worker_modules_and_version_policy() -> None:
    assert {"2.0.0b14", "2.0.0b15"} == set(worker_discovery.APPROVED_ATLAS_VERSIONS)
    assert isinstance(worker_discovery.APPROVED_ATLAS_VERSIONS, frozenset)
    assert hasattr(worker_discovery, "MCPAtlas")
    assert hasattr(worker_discovery, "DiscoveryWorker")
    assert hasattr(worker_preflight, "preflight")


def test_b15_mcp_tool_counts_preserved() -> None:
    atlas_srv = create_server(atlas=True)
    legacy_srv = create_server(atlas=False)
    atlas_tools = [t.name for t in atlas_srv._tool_manager.list_tools()]
    legacy_tools = [t.name for t in legacy_srv._tool_manager.list_tools()]
    assert len(atlas_tools) == 12
    assert len(legacy_tools) == 12
    assert all(name.startswith("atlas_") for name in atlas_tools)
    assert all(name.startswith("repomind_") for name in legacy_tools)
