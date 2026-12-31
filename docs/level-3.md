# Level 3: MCP tools and a team of agents

Step 1 (MCP server) is done. Steps 2 (agent team with LangGraph) and 3 (comparison) follow.

## Step 1: MCP

Before USB, every device needed its own plug. AI tools had the same problem: each app needed its own code for each tool. **MCP (Model Context Protocol)** is the common plug. A server offers tools, and any app that speaks MCP can use them.

| USB | MCP | RootSage |
|---|---|---|
| Device | Server | `rootsage/mcp_server.py` |
| Computer | Host or client | `rootsage/mcp_client.py`, or another AI app |
| Plug and cable | Transport | stdio: the two programs talk through text input and output |
| "I am a keyboard" | Tool list | `list_pods`, `get_error_logs`, ... |

What happens when you run `try-mcp`:

1. The client starts the server as a separate program.
2. The client asks which tools exist. The server answers with names, descriptions and inputs.
3. The client calls a tool. The server replies with the result and its evidence id.

```bash
python -m rootsage try-mcp trainticket/runtime/84
python -m rootsage try-mcp trainticket/runtime/84 --tool get_error_logs --service ts-gateway-service
```

Design choices:

- **The tools were not rewritten.** The server is a thin layer over `tools.py`, so our agent and other apps get the same data.
- **Every tool is read-only** and marked as such. An AI cannot change the cluster through this server.
- **The verifier is a tool too** (`check_diagnosis`), so other apps can check their proof.
- **The server never holds the answer.** It loads the incident, not the ground truth.

## Questions an interviewer may ask

1. **What is MCP?** An open protocol that lets AI apps discover and call tools in a standard way.
2. **How is it different from function calling?** Function calling is how a model asks for a tool. MCP is how an app finds and reaches tools that live in another program. They work together.
3. **Why not call the Python functions directly?** Inside one program that is simpler, and our own agent does it. MCP pays off when other apps or languages need the same tools.
4. **What is stdio transport?** The client starts the server and they exchange messages through standard input and output. The server must not print anything else there, because it would break the messages.
5. **What are the security risks?** A tool can do harm, and its output can contain hidden instructions. Our tools are read-only, and the agent treats tool output as data, not as commands.
