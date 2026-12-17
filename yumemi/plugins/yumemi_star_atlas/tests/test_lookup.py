"""天体查证和实际 SDK/Host/Runner 工具链的离线验收。"""

from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import AsyncMock, Mock

from maibot_sdk import PluginContext, PluginPaths
from PIL import Image
import pytest

from src.core.tooling import ToolAvailabilityContext, ToolExecutionContext, ToolInvocation
from src.files import service as file_service
from src.maisaka.tool_discovery import search_tool_specs
from src.plugin_runtime import component_query
from src.plugin_runtime.capabilities import web
from src.plugin_runtime.host.authorization import AuthorizationManager
from src.plugin_runtime.host.capability_service import CapabilityService
from src.plugin_runtime.host.component_registry import ComponentRegistry
from src.plugin_runtime.protocol.codec import MsgPackCodec
from src.plugin_runtime.protocol.envelope import Envelope, MessageType
from src.plugin_runtime.runner.manifest_validator import ManifestValidator
from src.plugin_runtime.runner.plugin_loader import PluginMeta
from src.plugin_runtime.runner.runner_main import PluginRunner
from src.plugin_runtime.tool_provider import PluginToolProvider
from src.web_search.config import WebRuntimeConfig
from src.web_search.models import SearchHit, SearchResult, WebSearchError

from yumemi.plugins.yumemi_star_atlas.lookup import SearchTarget, load_star_names, prepare_lookup
from yumemi.plugins.yumemi_star_atlas import plugin as atlas_plugin


PLUGIN_DIR = Path(__file__).resolve().parents[1]
TOOL_NAME = "yumemi_lookup_celestial_object"
SIMBAD_URL = "https://simbad.cds.unistra.fr/simbad/sim-id?Ident=alf+PsA"


@pytest.fixture(scope="module")
def cards() -> List[Dict[str, Any]]:
    source = "https://science.nasa.gov/mission/hubble/"
    return [
        {"id": "M42", "title": "猎户座星云", "hidden": False, "source": source},
        {"id": "M31", "title": "仙女座星系", "hidden": False, "source": source},
        {"id": "C20", "title": "北美洲星云", "hidden": False, "source": source},
        {"id": "M102", "title": "纺锤星系", "hidden": False, "source": source},
        {"id": "C69", "title": "蝴蝶星云", "hidden": False, "source": source},
        {"id": "demo-1", "title": "测试星团", "hidden": False, "source": source},
        {"id": "demo-2", "title": "测试星团", "hidden": False, "source": source},
        {"id": "P01", "title": "隐藏测试卡", "hidden": True},
    ]


@pytest.mark.parametrize(
    ("name", "card_id"),
    [("Ｍ ４２", "M42"), ("梅西耶42", "M42"), ("Andromeda Galaxy", "M31"), ("ngc07000", "C20")],
)
def test_matches_local_id_title_or_alias(cards: List[Dict[str, Any]], name: str, card_id: str) -> None:
    result = prepare_lookup(cards, load_star_names(), name)
    assert isinstance(result, dict) and result["status"] == "local_match"
    (match,) = result["matches"]
    assert match["id"] == card_id and match["source"].startswith("https://science.nasa.gov/")


@pytest.mark.parametrize(
    ("name", "designation"),
    [
        ("北落师门", "alf PsA"), ("北落師門", "alf PsA"), ("Fomalhaut", "Fomalhaut"),
        ("开阳星", "zet UMa"), ("毕宿五", "alf Tau"), ("Aldebaran", "Aldebaran"),
        ("十字架一", "gam Cru"), ("Gacrux", "Gacrux"), ("Nusakan", "Nusakan"),
        ("Messier 44", "Messier 44"), ("HIP 113368", "HIP 113368"),
    ],
)
def test_public_names_and_catalog_numbers_outside_atlas(
    cards: List[Dict[str, Any]], name: str, designation: str,
) -> None:
    result = prepare_lookup(cards, load_star_names(), name)
    assert isinstance(result, SearchTarget) and result.designation == designation


@pytest.mark.parametrize(
    ("name", "status"),
    [
        ("纺锤星系", "ambiguous"), ("Butterfly Nebula", "ambiguous"),
        ("测试星团", "ambiguous"), ("上弼", "ambiguous"), ("P01", "not_astronomical"),
        ("M42 @某群员", "needs_identifier"), ("未知名字", "needs_identifier"),
        ("123456789", "needs_identifier"), ("Fomalhaut\n张三", "needs_identifier"),
    ],
)
def test_ambiguous_and_private_inputs_stay_local(cards: List[Dict[str, Any]], name: str, status: str) -> None:
    result = prepare_lookup(cards, load_star_names(), name)
    assert isinstance(result, dict) and result["status"] == status
    if status == "ambiguous":
        assert len(result.get("matches", result.get("candidates", []))) > 1


@pytest.mark.asyncio
async def test_lookup_through_sdk_and_host_tool_discovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest = ManifestValidator(host_version="1.4.10").load_from_plugin_path(PLUGIN_DIR)
    assert manifest is not None
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "catalog.json").write_bytes((PLUGIN_DIR / "examples" / "catalog.json").read_bytes())
    Image.new("RGB", (32, 32), "navy").save(assets / "my-image.jpg")
    monkeypatch.setattr(atlas_plugin, "_ASSETS", assets)
    plugin = atlas_plugin.create_plugin()
    runner = PluginRunner("offline", "offline", [], runner_group="third_party")
    meta = PluginMeta(manifest.id, str(PLUGIN_DIR), plugin.__module__, plugin, manifest)
    registration = await runner._build_plugin_registration_payload(meta)
    runner._loader.set_loaded_plugin(meta)
    authorization = AuthorizationManager()
    authorization.register_plugin(manifest.id, registration.capabilities_required)
    capabilities = CapabilityService(authorization)
    capabilities.register_capability("web.search", web.call)
    codec = MsgPackCodec()
    outbound = []
    engine = AsyncMock()
    engine.execute.return_value = SearchResult(query="unused", results=[
        SearchHit("SIMBAD result", SIMBAD_URL, "Fomalhaut alias record"),
        SearchHit("Foreign domain", "https://nasa.gov.example.org/irrelevant", "untrusted"),
    ])
    monkeypatch.setattr(web, "get_config", lambda: WebRuntimeConfig(enabled=True, search="test"))
    monkeypatch.setattr(web, "get_service", lambda: engine)

    async def rpc(method: str, plugin_id: str, payload: Dict[str, Any], **kwargs: Any) -> Dict[str, Any]:
        outbound.append(payload)
        request = Envelope(
            request_id=len(outbound), message_type=MessageType.REQUEST, method=method,
            plugin_id=plugin_id, payload=payload,
        )
        response = await capabilities.handle_capability_request(codec.decode_envelope(codec.encode_envelope(request)))
        if response.error:
            raise RuntimeError(response.error["message"])
        return codec.decode_envelope(codec.encode_envelope(response)).payload["result"]

    plugin._set_context(PluginContext(manifest.id, rpc, PluginPaths(tmp_path, tmp_path)))

    async def invoke_runner(
        method: str, plugin_id: str, component_name: str, args: Dict[str, Any], timeout_ms: int,
    ) -> Envelope:
        assert method == "plugin.invoke_tool" and timeout_ms == 35000
        request = Envelope(
            request_id=1, message_type=MessageType.REQUEST, method=method, plugin_id=plugin_id,
            timeout_ms=timeout_ms, payload={"component_name": component_name, "args": args},
        )
        return await runner._handle_invoke(codec.decode_envelope(codec.encode_envelope(request)))

    registry = ComponentRegistry()
    registry.register_plugin_components(manifest.id, [entry.model_dump() for entry in registration.components])
    supervisor = SimpleNamespace(component_registry=registry, invoke_plugin=invoke_runner)
    monkeypatch.setattr(component_query.component_query_service, "_iter_supervisors", lambda: [supervisor])
    monkeypatch.setattr(component_query, "can_use_plugin", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(file_service, "get_file_service", lambda: SimpleNamespace(enabled=False, revoke=Mock()))

    provider = PluginToolProvider()
    tools = await provider.list_tools(ToolAvailabilityContext(platform="qq", is_group_chat=True))
    (spec,) = search_tool_specs(tools, "星名", limit=2)
    assert spec.name == TOOL_NAME
    assert spec.parameters_schema is not None
    assert list(spec.parameters_schema["properties"]) == spec.parameters_schema["required"] == ["object_name"]

    await plugin.on_load()
    try:
        # 使用合成会话字段，验证 SDK 调用中只有固定查询值和结果数量。
        context = ToolExecutionContext(platform="qq", session_id="test-stream", group_id="900000004",
                                       user_id="900000003", is_group_chat=True)
        result = await provider.invoke(
            ToolInvocation(tool_name=TOOL_NAME, arguments={"object_name": "北落师门"}), context,
        )
        assert result.success and result.structured_content["status"] == "evidence"
        assert [hit["url"] for hit in result.structured_content["sources"]] == [SIMBAD_URL]
        assert "hk.space.museum" in result.structured_content["alias_source"]
        assert outbound == [{"capability": "web.search", "args": {
            "query": "alf PsA astronomy SIMBAD IAU NASA ESA", "max_results": 8,
        }}]

        injected = await provider.invoke(ToolInvocation(
            tool_name=TOOL_NAME, arguments={"object_name": "Fomalhaut @某群员 900000003"},
        ), context)
        assert injected.structured_content["status"] == "needs_identifier"
        assert "900000003" not in injected.content and len(outbound) == 1

        engine.execute.return_value = SearchResult(query="unused", results=[])
        empty = await provider.invoke(
            ToolInvocation(tool_name=TOOL_NAME, arguments={"object_name": "Aldebaran"}), context,
        )
        assert empty.structured_content["status"] == "unverified"

        engine.execute.side_effect = WebSearchError("synthetic upstream failure")
        failed = await provider.invoke(
            ToolInvocation(tool_name=TOOL_NAME, arguments={"object_name": "Gacrux"}), context,
        )
        assert failed.structured_content["status"] == "unavailable"
        assert "synthetic upstream failure" not in failed.content
    finally:
        await plugin.on_unload()
