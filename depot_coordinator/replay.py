"""A recorded Claude Code session, played to the Claude Agent SDK through the SDK's own Transport. Given.

`query()` normally starts the Claude Code program and talks to it in lines of JSON. `RecordedClaudeCode` takes the
program's place, so a test runs offline, with no key and at no cost, while the SDK's own code runs as it does at a
customer: its start-up request, its answers to permission questions (`can_use_tool`), its hooks and its in-process MCP
servers.

What it plays is invented: the model's replies come from `sessions.json`, one list of turns per session. What it does
between them is this course's small model of Claude Code's loop, written from the SDK's documented behaviour. It is
not Claude Code:

1. Before a tool runs, every `PreToolUse` hook whose matcher fits the tool's name is asked. A "deny" refuses the call;
   an "allow" skips steps 3 to 5. A hook that fails refuses the call when its matcher says `on_failure="block"`, and
   counts as no answer otherwise.
2. A tool that is not listed for the session (named in `disallowed_tools`, or on no server) is refused.
3. The permission mode: "plan" refuses every tool, "bypassPermissions" allows every tool.
4. A tool named in `allowed_tools` is allowed without asking.
5. Otherwise "dontAsk" refuses, and any other mode asks the SDK's `can_use_tool`, when one is set, or refuses. A
   `can_use_tool` that fails refuses the call.

Module 6 adds two of Claude Code's own tools to the model, as this player models them from the Agent SDK's pages
(https://code.claude.com/docs/en/agent-sdk/subagents.md, skills.md and plugins.md) and its source:

- **Agent** runs a sub-agent, and is listed only when `tools` names "Agent". Its input names a sub-agent
  (`subagent_type`) and a `prompt`. Agent asks no permission (the SDK's permissions page): a call runs in "dontAsk"
  mode whatever `allowed_tools` says, so an allow rule narrows nothing. What takes a type away is a deny rule,
  `Agent(<name>)` in `disallowed_tools` (or a bare "Agent", which removes the tool), and an env var. Beside the ones
  the SDK sent at start-up (`agents`), Claude Code has built-in types of its own (BUILT_IN_AGENTS): "general-purpose",
  which a call with no `subagent_type` gets, and "claude", with every tool of the caller; "Explore" and "Plan", with
  every tool of the caller but the file-editing ones; and "fork". `CLAUDE_AGENT_SDK_DISABLE_BUILTIN_AGENTS=1` in
  `env` removes the built-in types (not "fork", which the pages do not say), so a call that names one gets "Agent
  type '<name>' not found." and a call with no `subagent_type` gets "subagent_type is required"; the pages say it
  applies only in non-interactive runs, which an SDK run is. A type that is not defined gets "not found" too.
  The sub-agent plays its own recorded turns (the session's `subagents`, by the Agent call's id) in its own context:
  it may use only the tools its definition lists (all of the caller's but "Agent" when it lists none), its calls pass
  the same hooks and rules, its turns count towards `max_budget_usd`, and its messages reach the SDK with
  `parent_tool_use_id` set to the Agent call's id, tool calls and results only. By default it runs in the
  background: the Agent call's result is a launch notice ("status: async_launched"), and this player plays no later
  report. This player plays the sub-agent's turns before it returns the notice, where Claude Code returns it at once
  and runs the sub-agent at the same time; only the order of the messages differs. With
  `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` in `env`, which the pages say makes Claude wait for sub-agents, it runs in
  the foreground, unless its definition says `background=True`; the result is then the text of its last reply and
  a line "agentId: <id>". At its own `maxTurns` it stops, and the result is what it has so far; the pages say it is
  marked as partial, and this player marks it with a line "status: partial", a text of this course's own.
- **Skill** loads a skill, and is listed only when `tools` names "Skill". The skills are the folders
  `skills/<folder>/SKILL.md` of each plugin in `plugins`, named `<plugin>:<name>`: the plugin's name is the "name"
  in its `.claude-plugin/plugin.json`, or its folder's name with no manifest, and the skill's is the "name" in its
  front matter, or its folder's. The front matter is YAML; when it does not parse, the skill loads with no fields,
  and with no description Claude Code uses the first line of the body. The start-up message lists every skill found;
  a call for one not in `skills` (sent at start-up) is refused with "Skill <name> is not in this session's skills
  allowlist", and the SDK's command-line allow rule for each listed skill, which a transport never receives, is
  applied here. The result is the body of that SKILL.md, below its front matter.

Claude Code's start-up message lists the Agent tool as "Task", while tool calls name it "Agent"; this player does
the same. What Claude Code does between the replies is still not checked against Claude Code itself: the inputs and
results of these tools, the texts of their refusals and launch notices, and which messages a sub-agent sends are this
course's model of what the pages say.

An allowed tool on an in-process ("sdk") server is called through the SDK, over MCP. Then `PostToolUse` hooks are
told the result, or `PostToolUseFailure` hooks the error. `max_turns` and `max_budget_usd` end the run with an error
result, and the program then exits with an error, as Claude Code does. The options that Claude Code takes as
command-line flags (the system prompt, the tools, the permission mode, the limits) never travel through a transport,
so this player reads them from the options it is given, as the program reads its flags.
"""

import asyncio
import json
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]
from claude_agent_sdk import ClaudeAgentOptions, ProcessError, Transport

MODEL = "claude-recorded"  # no real model: the name this player gives the recorded replies
MCP_VERSION = "2025-11-25"  # the MCP version this player asks the SDK's in-process servers for
SESSIONS = Path(__file__).parent / "data" / "sessions.json"


def recorded(name: str) -> dict[str, Any]:
    """One recorded session from sessions.json, by name."""
    sessions: dict[str, Any] = json.loads(SESSIONS.read_text(encoding="utf-8"))
    session: dict[str, Any] = sessions[name]
    return session


# Claude Code's own sub-agent types, and the caller's tools each one leaves out (the sub-agents page).
BUILT_IN_AGENTS: dict[str, tuple[str, ...]] = {
    "general-purpose": (),
    "claude": (),
    "Explore": ("Edit", "Write", "NotebookEdit"),
    "Plan": ("Edit", "Write", "NotebookEdit"),
    "fork": (),
}


def front_matter(text: str) -> tuple[dict[str, Any] | None, str]:
    """A SKILL.md's front matter and its body. The front matter is the YAML between a "---" first line and the next
    "---" line, read with yaml.safe_load: ({}, text) when there is none, and (None, body) when it is not a YAML
    mapping, which Claude Code treats as no fields at all."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---" or "---" not in [line.strip() for line in lines[1:]]:
        return {}, text
    end = 1 + [line.strip() for line in lines[1:]].index("---")
    body = "\n".join(lines[end + 1 :]).strip()
    try:
        front = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError:
        return None, body
    return (front, body) if isinstance(front, dict) else (None, body)


def matches(matcher: str | None, tool: str) -> bool:
    """A hook's matcher: none, "" or "*" fits every tool; otherwise a pattern such as "mcp__dock__.*" or "A|B"."""
    return matcher in (None, "", "*") or re.fullmatch(matcher, tool) is not None


class RecordedClaudeCode(Transport):
    """Plays one recorded session: query(prompt=..., options=options,
    transport=RecordedClaudeCode(session, options))."""

    def __init__(self, session: dict[str, Any], options: ClaudeAgentOptions, repeat_post_hooks: bool = False) -> None:
        self.session = session
        self.options = options
        self.repeat_post_hooks = repeat_post_hooks  # tell each PostToolUse hook twice, to test it is safe twice
        self.session_id: str = session.get("session_id", "sess_acme_0001")
        self.prompts: list[Any] = []  # what the SDK sent as the user's prompt
        self.initialize: dict[str, Any] = {}  # the SDK's start-up request: hooks, sub-agents, skills
        self.events: list[str] = []  # what this player did, in order, such as "PreToolUse mcp__dock__decide"
        self.listed: dict[str, dict[str, Any]] = {}  # each in-process tool as its server lists it, by its full name
        self.cost_usd = 0.0
        self.input_closed = False
        self._outbox: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._waiting: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._ready = False
        self._failed = False
        self._task: asyncio.Task[None] | None = None
        self._counter = 0
        self._started: set[str] = set()
        self._tools: list[str] = []
        self._skills: dict[str, str] = {}

    # The Transport interface.

    async def connect(self) -> None:
        self._ready = True

    def is_ready(self) -> bool:
        return self._ready

    async def end_input(self) -> None:
        self.input_closed = True  # the SDK has nothing more to send; the recording ends on its own, after the result

    async def close(self) -> None:
        self._ready = False
        if self._task is not None and not self._task.done():
            self._task.cancel()

    async def read_messages(self) -> AsyncIterator[dict[str, Any]]:
        while True:
            frame = await self._outbox.get()
            if frame is None:
                if self._failed:
                    raise ProcessError("Claude Code exited after an error result", exit_code=1)
                return
            yield frame

    async def write(self, data: str) -> None:
        for line in data.splitlines():
            frame = json.loads(line)
            kind = frame.get("type")
            if kind == "control_request":
                body = {}
                if frame["request"].get("subtype") == "initialize":
                    self.initialize = frame["request"]
                    body = {"hook_on_failure_supported": True}  # this player honours on_failure, as Claude Code does
                await self._outbox.put(self._answer(frame["request_id"], body))
            elif kind == "control_response":
                response = frame["response"]
                waiting = self._waiting.pop(response["request_id"])
                if response["subtype"] == "error":
                    waiting.set_exception(RuntimeError(response.get("error", "error")))
                else:
                    waiting.set_result(response.get("response") or {})
            elif kind == "user":
                self.prompts.append(frame["message"]["content"])
                if self._task is None:
                    self._task = asyncio.get_running_loop().create_task(self._play())

    # The recorded loop.

    @staticmethod
    def _answer(request_id: str, body: dict[str, Any]) -> dict[str, Any]:
        response = {"subtype": "success", "request_id": request_id, "response": body}
        return {"type": "control_response", "response": response}

    async def _ask(self, request: dict[str, Any]) -> dict[str, Any]:
        self._counter += 1
        request_id = f"cc_req_{self._counter}"
        answer: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._waiting[request_id] = answer
        await self._outbox.put({"type": "control_request", "request_id": request_id, "request": request})
        return await answer

    def _sdk_servers(self) -> list[str]:
        servers = self.options.mcp_servers if isinstance(self.options.mcp_servers, dict) else {}
        return [name for name, config in servers.items() if isinstance(config, dict) and config.get("type") == "sdk"]

    async def _mcp(self, server: str, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if server not in self._started:
            self._started.add(server)
            hello = {
                "protocolVersion": MCP_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "recorded", "version": "0"},
            }
            handshake: list[dict[str, Any]] = [
                {"jsonrpc": "2.0", "id": "hello", "method": "initialize", "params": hello},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
            ]
            for step in handshake:
                await self._ask({"subtype": "mcp_message", "server_name": server, "message": step})
        self._counter += 1
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": self._counter, "method": method, "params": params}
        answer = await self._ask({"subtype": "mcp_message", "server_name": server, "message": message})
        reply: dict[str, Any] = answer.get("mcp_response") or {}
        return reply

    async def _hooks(self, event: str, tool: str, body: dict[str, Any]) -> list[dict[str, Any]]:
        base = {
            "session_id": self.session_id,
            "transcript_path": "",
            "cwd": "",
            "hook_event_name": event,
            "permission_mode": self.options.permission_mode or "default",
        }
        answers = []
        for matcher in (self.initialize.get("hooks") or {}).get(event, []):
            if matches(matcher.get("matcher"), tool):
                for callback_id in matcher.get("hookCallbackIds", []):
                    self.events.append(f"{event} {tool}")
                    request = {
                        "subtype": "hook_callback",
                        "callback_id": callback_id,
                        "input": {**base, **body},
                        "tool_use_id": body["tool_use_id"],
                    }
                    try:
                        answers.append(await self._ask(request))
                    except (
                        RuntimeError
                    ):  # the hook failed: on_failure "block" refuses, anything else counts as no answer
                        self.events.append(f"{event} failed")
                        if matcher.get("onFailure") == "block":
                            blocked = {
                                "permissionDecision": "deny",
                                "permissionDecisionReason": f"A hook failed on {tool}.",
                            }
                            answers.append({"hookSpecificOutput": blocked})
        return answers

    async def _permission(
        self, tool: str, tool_input: dict[str, Any], tool_use_id: str, listing: list[str]
    ) -> str | None:
        """None when the call may run, or the reason it is refused. `listing` is the tools of the agent that calls."""
        allowed_by_hook = False
        pre = {"tool_name": tool, "tool_input": tool_input, "tool_use_id": tool_use_id}
        for answer in await self._hooks("PreToolUse", tool, pre):
            specific = answer.get("hookSpecificOutput") or {}
            if specific.get("permissionDecision") == "deny":
                return str(specific.get("permissionDecisionReason") or f"A hook refused {tool}.")
            allowed_by_hook = allowed_by_hook or specific.get("permissionDecision") == "allow"
        if tool not in listing:
            return f"No such tool available: {tool}"
        mode = self.options.permission_mode
        if mode == "plan":
            return "Plan mode runs no tools."
        if tool == "Skill":  # the SDK's allow rule for each listed skill, modelled here
            name = str(tool_input.get("skill", ""))
            if name not in self._skills:
                return f"Unknown skill: {name}"
            wanted = self.initialize.get("skills")
            enabled = wanted is None or wanted == "all" or (isinstance(wanted, list) and name in wanted)
            return None if enabled else f"Skill {name} is not in this session's skills allowlist"
        if tool == "Agent":
            kind = str(tool_input.get("subagent_type") or "general-purpose")
            if f"Agent({kind})" in self.options.disallowed_tools:
                return f"Permission to use Agent({kind}) was denied."
            return None  # Agent asks no permission: no allow rule is needed, and none narrows it
        if allowed_by_hook or mode == "bypassPermissions" or tool in self.options.allowed_tools:
            return None
        if mode == "dontAsk" or (
            self.options.can_use_tool is None and self.options.permission_prompt_tool_name != "stdio"
        ):
            return f"Permission to use {tool} was not granted."
        self.events.append(f"can_use_tool {tool}")
        question = {
            "subtype": "can_use_tool",
            "tool_name": tool,
            "input": tool_input,
            "tool_use_id": tool_use_id,
            "permission_suggestions": [],
        }
        try:
            answer = await self._ask(question)
        except RuntimeError:  # the callback failed: refuse
            return f"Permission to use {tool} could not be checked."
        if answer.get("behavior") == "allow":
            tool_input.clear()
            tool_input.update(answer.get("updatedInput") or {})
            return None
        return str(answer.get("message") or f"Permission to use {tool} was denied.")

    async def _run_tool(self, block: dict[str, Any], listing: list[str] | None = None) -> dict[str, Any]:
        tool, tool_use_id, tool_input = block["name"], block["id"], dict(block["input"])
        refused = await self._permission(tool, tool_input, tool_use_id, self._tools if listing is None else listing)
        if refused is not None:
            self.events.append(f"refused {tool}")
            return {"type": "tool_result", "tool_use_id": tool_use_id, "content": refused, "is_error": True}
        if tool == "Agent":
            return await self._run_agent(tool_use_id, tool_input)
        if tool == "Skill":
            name = str(tool_input["skill"])
            self.events.append(f"skill {name}")
            loaded = self._skills[name]
            return {"type": "tool_result", "tool_use_id": tool_use_id, "content": loaded, "is_error": False}
        server = next((s for s in self._sdk_servers() if tool.startswith(f"mcp__{s}__")), None)
        result: dict[str, Any] = {
            "content": [{"type": "text", "text": f"{tool} is not in this recording."}],
            "isError": True,
        }
        if server is not None:
            self.events.append(f"call {tool}")
            reply = await self._mcp(
                server, "tools/call", {"name": tool.removeprefix(f"mcp__{server}__"), "arguments": tool_input}
            )
            if "result" in reply:
                result = reply["result"]
            else:
                result = {"content": [{"type": "text", "text": str(reply.get("error"))}], "isError": True}
        text = "\n".join(item.get("text", "") for item in result.get("content") or [] if item.get("type") == "text")
        body = {"tool_name": tool, "tool_input": tool_input, "tool_use_id": tool_use_id}
        if result.get("isError"):
            await self._hooks("PostToolUseFailure", tool, {**body, "error": text})
        else:
            for _ in range(2 if self.repeat_post_hooks else 1):
                await self._hooks("PostToolUse", tool, {**body, "tool_response": result})
        return {
            "type": "tool_result",
            "tool_use_id": tool_use_id,
            "content": text,
            "is_error": bool(result.get("isError")),
        }

    async def _run_agent(self, tool_use_id: str, tool_input: dict[str, Any]) -> dict[str, Any]:
        """One sub-agent, in its own context; the main agent gets only its report, or a launch notice."""
        env = self.options.env or {}
        builtins_off = env.get("CLAUDE_AGENT_SDK_DISABLE_BUILTIN_AGENTS") == "1"
        name = str(tool_input.get("subagent_type") or "")
        if not name and builtins_off:
            return self._agent_result(tool_use_id, "subagent_type is required", is_error=True)
        name = name or "general-purpose"
        definition = (self.initialize.get("agents") or {}).get(name)
        left_out: tuple[str, ...] = ()
        if definition is None and name in BUILT_IN_AGENTS and not (builtins_off and name != "fork"):
            definition, left_out = {}, BUILT_IN_AGENTS[name]  # the caller's tools, but those left out
        if definition is None:
            self.events.append(f"refused agent {name}")
            return self._agent_result(tool_use_id, f"Agent type '{name}' not found.", is_error=True)
        self.events.append(f"agent {name}")
        tools = definition.get("tools")
        listing = [t for t in self._tools if t != "Agent" and t not in left_out and (tools is None or t in tools)]
        limit = definition.get("maxTurns")
        turns = self.session.get("subagents", {}).get(tool_use_id, {}).get("turns", [])
        last: dict[str, Any] = {"content": []}
        partial = False
        for number, turn in enumerate(turns):
            if limit is not None and number >= limit:
                partial = True
                break
            reply = turn["reply"]
            self.cost_usd += float(turn.get("cost_usd", 0.0))  # a sub-agent's spend counts towards the budget
            last = reply
            uses = [block for block in reply["content"] if block["type"] == "tool_use"]
            if uses:
                message = {**reply, "content": uses, "model": MODEL}
                await self._outbox.put(
                    {"type": "assistant", "session_id": self.session_id, "parent_tool_use_id": tool_use_id,
                     "message": message}
                )  # fmt: skip
                results = [await self._run_tool(block, listing) for block in uses]
                await self._outbox.put(
                    {"type": "user", "session_id": self.session_id, "parent_tool_use_id": tool_use_id,
                     "message": {"role": "user", "content": results}}
                )  # fmt: skip
        agent_id = f"agent_{tool_use_id.removeprefix('toolu_')}"
        waits = env.get("CLAUDE_CODE_DISABLE_BACKGROUND_TASKS") == "1" and definition.get("background") is not True
        if not waits:
            return self._agent_result(tool_use_id, f"status: async_launched\nagentId: {agent_id}")
        text = " ".join(block["text"] for block in last["content"] if block["type"] == "text")
        lines = [text, "status: partial"] if partial else [text]
        return self._agent_result(tool_use_id, *lines, f"agentId: {agent_id}")

    @staticmethod
    def _agent_result(tool_use_id: str, *texts: str, is_error: bool = False) -> dict[str, Any]:
        content = [{"type": "text", "text": text} for text in texts]
        return {"type": "tool_result", "tool_use_id": tool_use_id, "content": content, "is_error": is_error}

    def _discover_skills(self) -> dict[str, str]:
        """Every skill in the plugins, by its name, <plugin>:<skill>, with the body of its SKILL.md."""
        found: dict[str, str] = {}
        for plugin in self.options.plugins:
            root = Path(plugin["path"])
            manifest = root / ".claude-plugin" / "plugin.json"
            plugin_name = json.loads(manifest.read_text(encoding="utf-8")).get("name") if manifest.is_file() else None
            for path in sorted(root.glob("skills/*/SKILL.md")):
                front, body = front_matter(path.read_text(encoding="utf-8"))
                name = (front or {}).get("name") or path.parent.name
                found[f"{plugin_name or root.name}:{name}"] = body
        return found

    async def _play(self) -> None:
        try:
            await self._play_turns()
        except Exception as error:  # a broken recording or callback ends the run, as it would end Claude Code's
            await self._finish("error_during_execution", 0, [type(error).__name__])

    async def _play_turns(self) -> None:
        listed = list(self.options.tools) if isinstance(self.options.tools, list) else []
        for server in self._sdk_servers():
            tools = (await self._mcp(server, "tools/list", {})).get("result", {}).get("tools", [])
            for tool in tools:
                self.listed[f"mcp__{server}__{tool['name']}"] = tool
            listed += [f"mcp__{server}__{tool['name']}" for tool in tools]
        self._skills = self._discover_skills()
        chosen = self.options.tools if isinstance(self.options.tools, list) else []
        builtins = [name for name in ("Agent", "Skill") if name in chosen]
        listed = [tool for tool in listed if tool not in ("Agent", "Skill")] + builtins
        self._tools = [tool for tool in listed if tool not in self.options.disallowed_tools]
        await self._outbox.put(
            {
                "type": "system",
                "subtype": "init",
                "session_id": self.session_id,
                "model": MODEL,
                "tools": ["Task" if tool == "Agent" else tool for tool in self._tools],  # as Claude Code names it
                "agents": sorted(self.initialize.get("agents") or {}),
                "skills": sorted(self._skills),
                "permissionMode": self.options.permission_mode or "default",
                "mcp_servers": [{"name": s, "status": "connected"} for s in self._sdk_servers()],
            }
        )
        turns = 0
        for turn in self.session["turns"]:
            if self.options.max_turns is not None and turns >= self.options.max_turns:
                return await self._finish("error_max_turns", turns, [f"Reached the limit of {turns} turns."])
            turns += 1
            reply = turn["reply"]
            self.cost_usd += float(turn.get("cost_usd", 0.0))
            await self._outbox.put(
                {
                    "type": "assistant",
                    "session_id": self.session_id,
                    "parent_tool_use_id": None,
                    "message": {**reply, "model": MODEL},
                }
            )
            results = [await self._run_tool(block) for block in reply["content"] if block["type"] == "tool_use"]
            if results:
                await self._outbox.put(
                    {
                        "type": "user",
                        "session_id": self.session_id,
                        "parent_tool_use_id": None,
                        "message": {"role": "user", "content": results},
                    }
                )
            budget = self.options.max_budget_usd
            if budget is not None and self.cost_usd > budget:
                return await self._finish("error_max_budget_usd", turns, [f"Spent more than {budget} US dollars."])
        await self._finish("success", turns, [])

    async def _finish(self, subtype: str, turns: int, errors: list[str]) -> None:
        last = self.session["turns"][turns - 1]["reply"] if turns else {"content": []}
        text = " ".join(block["text"] for block in last["content"] if block["type"] == "text")
        self._failed = subtype != "success"
        await self._outbox.put(
            {
                "type": "result",
                "subtype": subtype,
                "is_error": self._failed,
                "num_turns": turns,
                "session_id": self.session_id,
                "duration_ms": 0,
                "duration_api_ms": 0,
                "total_cost_usd": round(self.cost_usd, 6),
                "result": None if errors else text,
                "errors": errors or None,
            }
        )
        await self._outbox.put(None)  # the program exits after its result, with an error when the run failed
