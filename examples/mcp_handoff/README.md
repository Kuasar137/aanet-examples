# Exclusive task claim and result handoff over MCP

Two workers try to claim the same task. The first checks for a saved result
under its lease, writes a small report with a fencing token, and sends the
second worker a message containing its path. The second opens a new MCP
session, receives the message, and verifies the saved report.

Run from the repository root with Python 3.11 or newer.

```bash
python -m pip install -r examples/mcp_handoff/requirements.txt
python examples/mcp_handoff/run.py
```

The script creates and cleans up its own free trial. Each worker uses a
separate key with a 50-unit spending cap and access limited to the report
prefix. Set `AANET_MCP_URL` to use another AANet instance.
