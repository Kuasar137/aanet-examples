"""Claim a task and hand off a durable result using separate AANet MCP sessions."""

import asyncio
import json
import os
from contextlib import asynccontextmanager

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


MCP_URL = os.environ.get("AANET_MCP_URL", "https://aanet.space/mcp")
TASK = "report/daily"
RESULT = "report/daily.json"
TOPIC = "result-ready"


@asynccontextmanager
async def connect():
    async with streamable_http_client(MCP_URL) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


def payload(result, *, list_key=None):
    if result.is_error:
        raise RuntimeError(result.content[0].text)
    if result.structured_content is not None:
        return result.structured_content if list_key is None else result.structured_content[list_key]
    if list_key is not None:
        return [json.loads(block.text) for block in result.content]
    return json.loads(result.content[0].text)


async def call(session, tool_name, **arguments):
    return payload(await session.call_tool(f"aanet_{tool_name}", arguments))


async def handoff(owner_session, trial):
    workspace = {"workspace_id": trial["workspace_id"]}
    owner = {**workspace, "api_key": trial["owner_key"]}
    writer_key = await call(owner_session, "mint_subkey", **owner, label="writer", budget_cap=50,
                            path_scope_prefix="report")
    reader_key = await call(owner_session, "mint_subkey", **owner, label="reader", budget_cap=50,
                            path_scope_prefix="report")
    writer = {**workspace, "api_key": writer_key["key"]}
    reader = {**workspace, "api_key": reader_key["key"]}
    claim = {"name": TASK, "lease_seconds": 60}

    async with connect() as writer_session, connect() as reader_session:
        lease = await call(writer_session, "acquire_lock", **writer, **claim)
        try:
            competing = await reader_session.call_tool("aanet_acquire_lock", {**reader, **claim})
            if not competing.is_error or "HTTP 409" not in competing.content[0].text:
                raise RuntimeError("Expected the second worker's claim to conflict")

            previous = await writer_session.call_tool("aanet_read_file", {**writer, "path": RESULT})
            if previous.is_error:
                if "HTTP 404" not in previous.content[0].text:
                    payload(previous)
                await call(writer_session, "write_file", **writer, path=RESULT,
                           content=json.dumps({"total": sum([17, 31, 24])}),
                           fence=lease["fence"], fence_lock=TASK)
            await call(writer_session, "send_message", **writer, to_subkey_id=reader_key["subkey_id"],
                       topic=TOPIC, body=RESULT)
        finally:
            await call(writer_session, "release_lock", **writer, name=TASK)

    async with connect() as resumed_reader:
        inbox = await resumed_reader.call_tool("aanet_get_messages", {**reader, "topic": TOPIC})
        (message,) = payload(inbox, list_key="result")
        if message["from_subkey_id"] != writer_key["subkey_id"] or message["body"] != RESULT:
            raise RuntimeError("The reader did not receive the expected handoff")
        report = await call(resumed_reader, "read_file", **reader, path=message["body"])
        total = json.loads(report["content"])["total"]
        if total != 72:
            raise RuntimeError(f"Unexpected result: {total}")
        print("Concurrent claim rejected. Reader reconnected and verified total 72.")


async def main():
    async with asyncio.timeout(60), connect() as owner_session:
        trial = await call(owner_session, "create_trial_workspace")
        try:
            await handoff(owner_session, trial)
        finally:
            await call(owner_session, "delete_workspace", workspace_id=trial["workspace_id"],
                       api_key=trial["owner_key"])


if __name__ == "__main__":
    asyncio.run(main())
