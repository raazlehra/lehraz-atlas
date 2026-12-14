"""Owner-review regressions: prioritize Git and invalidate untrusted MCP state."""
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.atlas_worker_discovery import Blocked, DiscoveryWorker, MCPAtlas, Request
from tests.test_worker_discovery import FakeAtlas
from tests.test_worker_discovery import checkout as shop_checkout


@pytest.fixture
def checkout(tmp_path):
    return shop_checkout.__wrapped__(tmp_path)


@pytest.mark.parametrize('budget',[600,2000])
def test_hybrid_retains_strong_git_flow_over_atlas_initializers(checkout,tmp_path,budget):
    class Enrichment(FakeAtlas):
        async def call(self,tool,arguments):
            if tool=='context':
                return {'context':{'relevant_files':[{'path':p} for p in
                    ('app/__init__.py','app/api/__init__.py','app/auth/__init__.py',
                     'app/billing/__init__.py','app/inventory/__init__.py','app/storage/__init__.py')]}}
            return await super().call(tool,arguments)
    root,commit=checkout
    async def scenario():
        req=Request(str(root),commit,'Trace checkout inventory reservation and order storage',
                    ('app/','tests/'),budget,60)
        baseline=await DiscoveryWorker().discover(req,route='git',evidence_dir=tmp_path/'git')
        hybrid=await DiscoveryWorker(Enrichment()).discover(req,route='hybrid',evidence_dir=tmp_path/'hybrid')
        return baseline,hybrid
    baseline,hybrid=asyncio.run(scenario())
    assert baseline['status']==hybrid['status']=='PASS'
    assert hybrid['sources']==baseline['sources']
    assert 'app/inventory/reserve.py' in {r['path'] for r in hybrid['sources']}
    assert not any(Path(r['path']).name=='__init__.py' for r in hybrid['sources'])
    assert len(hybrid['sources'])<=6


def install_clients(monkeypatch,plans):
    clients=[]
    class Client:
        def __init__(self,*args,**kwargs):
            self.plan=plans[len(clients)]
            self.server_info=SimpleNamespace(version=self.plan.get('version','2.0.0b14'))
            self.closed=False
            self.calls=0
            clients.append(self)
        async def __aenter__(self):
            if self.plan.get('enter_error'):
                self.closed=True  # SDK contract: failed enter unwinds its exit stack.
                raise RuntimeError('handshake failed')
            return self
        async def __aexit__(self,*exc):
            self.closed=True
        async def call_tool(self,*args):
            self.calls+=1
            if self.plan.get('timeout'):
                await asyncio.sleep(10)
            return SimpleNamespace(is_error=False,structured_content={'initialized':True})
    monkeypatch.setitem(sys.modules,'mcp',SimpleNamespace(Client=Client))
    monkeypatch.setitem(sys.modules,'mcp.client.stdio',SimpleNamespace(StdioServerParameters=lambda **kw:kw))
    return clients


def test_invalid_versions_close_and_cannot_be_reused(monkeypatch):
    clients=install_clients(monkeypatch,[{'version':'wrong'},{'version':'wrong'},{}])
    async def scenario():
        backend=MCPAtlas('/approved/atlas','a'*64)
        async with backend:
            for _ in range(2):
                with pytest.raises(Blocked,match='version'):
                    await backend.call('status',{})
                assert backend.client is None
            assert await backend.call('status',{})=={'initialized':True}
        assert backend.client is None
    asyncio.run(scenario())
    assert all(c.closed for c in clients)
    assert [c.calls for c in clients]==[0,0,1]


def test_failed_initialization_never_publishes_client(monkeypatch):
    clients=install_clients(monkeypatch,[{'enter_error':True},{}])
    async def scenario():
        backend=MCPAtlas('/approved/atlas','a'*64)
        async with backend:
            with pytest.raises(Blocked,match='initialization'):
                await backend.call('status',{})
            assert backend.client is None
            await backend.call('status',{})
    asyncio.run(scenario())
    assert all(c.closed for c in clients)


def test_timeout_invalidates_session_and_retry_rechecks_version(monkeypatch):
    clients=install_clients(monkeypatch,[{'timeout':True},{'version':'wrong'},{}])
    async def scenario():
        backend=MCPAtlas('/approved/atlas','a'*64)
        async with backend:
            with pytest.raises(TimeoutError):
                async with asyncio.timeout(.02):
                    await backend.call('status',{})
            assert backend.client is None and clients[0].closed
            with pytest.raises(Blocked,match='version'):
                await backend.call('status',{})
            await backend.call('status',{})
    asyncio.run(scenario())
    assert all(c.closed for c in clients)


def test_failed_mcp_initialization_keeps_git_fallback(checkout,tmp_path,monkeypatch):
    clients=install_clients(monkeypatch,[{'enter_error':True}])
    root,commit=checkout
    backend=MCPAtlas('/approved/atlas','a'*64)
    monkeypatch.setattr(backend,'verify',lambda root:None)
    async def scenario():
        async with backend:
            return await DiscoveryWorker(backend).discover(
                Request(str(root),commit,'Find login credentials session verification',('app/','tests/')),
                route='hybrid',evidence_dir=tmp_path/'raw')
    result=asyncio.run(scenario())
    assert result['status']=='FALLBACK'
    assert 'app/auth/login.py' in {r['path'] for r in result['sources']}
    assert clients[0].closed
