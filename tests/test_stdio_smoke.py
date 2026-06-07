from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters, stdio_client, types
from mcp.shared.context import RequestContext


@pytest.mark.asyncio
async def test_stdio_server_initializes_and_lists_core_surfaces(tmp_path: Path) -> None:
    env = {
        **os.environ,
        "KSEF_NIP": "1234567890",
        "KSEF_TEST_NIP": "9999999999",
        "KSEF_TOKEN": "test-token",
        "KSEF_LEDGER_DB_PATH": str(tmp_path / "state.sqlite3"),
        "MCP_TRANSPORT": "stdio",
        "UV_CACHE_DIR": "/tmp/uv-cache",
    }
    server = StdioServerParameters(
        command=sys.executable,
        args=["-c", "from ksef_mcp.server import main; main()"],
        env=env,
        cwd=Path.cwd(),
    )

    async with stdio_client(server) as streams, ClientSession(*streams) as session:
        result = await session.initialize()
        tools = await session.list_tools()
        resources = await session.list_resources()
        prompts = await session.list_prompts()
        status = await session.call_tool("ksef_session_status")

    assert result.serverInfo.name == "ksef-mcp"
    assert {tool.name for tool in tools.tools} >= {
        "ksef_session_status",
        "ksef_start_invoice_draft",
        "ksef_prepare_invoice",
        "ksef_submit_invoice",
    }
    assert {str(resource.uri) for resource in resources.resources} >= {
        "ksef://fa3-schema",
        "ksef://invoice-field-checklist",
    }
    assert {prompt.name for prompt in prompts.prompts} >= {"issue-invoice", "monthly-review"}
    assert status.structuredContent is not None
    assert status.structuredContent["env"] == "test"
    assert status.structuredContent["nip"] == "1234567890"


@pytest.mark.asyncio
async def test_stdio_draft_start_supports_form_elicitation(tmp_path: Path) -> None:
    env = {
        **os.environ,
        "KSEF_NIP": "1234567890",
        "KSEF_TEST_NIP": "9999999999",
        "KSEF_TOKEN": "test-token",
        "KSEF_LEDGER_DB_PATH": str(tmp_path / "state.sqlite3"),
        "MCP_TRANSPORT": "stdio",
        "UV_CACHE_DIR": "/tmp/uv-cache",
    }
    server = StdioServerParameters(
        command=sys.executable,
        args=["-c", "from ksef_mcp.server import main; main()"],
        env=env,
        cwd=Path.cwd(),
    )
    elicitations: list[types.ElicitRequestFormParams] = []

    async def elicitation_callback(
        context: RequestContext[ClientSession, object],
        params: types.ElicitRequestParams,
    ) -> types.ElicitResult:
        assert context.session is not None
        assert isinstance(params, types.ElicitRequestFormParams)
        assert params.mode == "form"
        schema = params.requestedSchema
        assert schema["type"] == "object"
        assert "properties" in schema
        assert "seller_name" in schema["properties"]
        assert all("properties" not in prop for prop in schema["properties"].values())
        elicitations.append(params)
        return types.ElicitResult(
            action="accept",
            content={
                "seller_name": "Seller Sp. z o.o.",
                "seller_nip": "5260250274",
                "seller_country_code": "PL",
                "seller_address_line_1": "ul. Prosta 1",
                "seller_address_line_2": "00-001 Warszawa",
                "buyer_name": "Consumer Buyer",
                "buyer_identifier_type": "None",
                "buyer_country_code": "PL",
                "buyer_address_line_1": "ul. Kupujaca 2",
                "buyer_address_line_2": "00-002 Warszawa",
                "invoice_number": "FV/1/2026",
                "issue_date": "2026-06-07",
                "sale_date": "2026-06-07",
                "currency": "PLN",
                "payment_method": "transfer",
                "payment_due_date": "2026-06-21",
                "line_name": "Consulting service",
                "line_unit": "szt.",
                "line_quantity": 1,
                "line_unit_net_price": 100,
                "line_vat_rate": 23,
            },
        )

    async with stdio_client(server) as streams, ClientSession(
        *streams,
        elicitation_callback=elicitation_callback,
    ) as session:
        await session.initialize()
        tools = await session.list_tools()
        start_tool = next(
            tool for tool in tools.tools if tool.name == "ksef_start_invoice_draft"
        )
        assert "ctx" not in start_tool.inputSchema["properties"]

        started = await session.call_tool("ksef_start_invoice_draft", {})
        assert started.structuredContent is not None
        draft_id = started.structuredContent["draft_id"]
        validated = await session.call_tool(
            "ksef_validate_invoice_draft",
            {"draft_id": draft_id},
        )

    assert len(elicitations) == 1
    assert started.structuredContent["elicitation_supported"] is True
    assert started.structuredContent["elicitation_action"] == "accept"
    assert started.structuredContent["elicitation_applied"] is True
    assert started.structuredContent["missing_fields"] == []
    assert validated.structuredContent is not None
    assert validated.structuredContent["ready_for_prepare"] is True
    assert validated.structuredContent["missing_fields"] == []
