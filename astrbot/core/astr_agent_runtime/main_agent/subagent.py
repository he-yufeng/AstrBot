"""Native main-agent integration for asynchronous subagent workers."""

from __future__ import annotations

import json
from html import escape
from typing import TYPE_CHECKING

from astrbot.core.agent.tool import ToolSet
from astrbot.core.astr_agent_runtime.subagents.caller import AgentCaller
from astrbot.core.astr_agent_runtime.subagents.context import SubAgentContext
from astrbot.core.astr_agent_runtime.subagents.service import SubAgentService
from astrbot.core.astr_agent_runtime.subagents.store import AgentScope
from astrbot.core.astr_agent_runtime.tools.subagent import (
    SUBAGENT_TOOL_NAMES,
    CancelAgentTool,
    GetAgentResultTool,
    ListAgentsTool,
    SendAgentMessageTool,
    SpawnAgentTool,
    WaitAgentTool,
)
from astrbot.core.utils.active_event_registry import active_event_registry

if TYPE_CHECKING:
    from astrbot.core.agent.run_context import ContextWrapper
    from astrbot.core.astr_agent_runtime.context import AstrAgentContext
    from astrbot.core.astr_agent_runtime.runtime import AstrAgentRuntime
    from astrbot.core.platform.astr_message_event import AstrMessageEvent
    from astrbot.core.provider.entities import ProviderRequest
    from astrbot.core.star.context import Context


async def apply_subagents(
    req: ProviderRequest,
    context: Context,
    event: AstrMessageEvent,
    *,
    runtime: AstrAgentRuntime | None = None,
) -> bool:
    """Validate worker wakeups and add native delegation tools to main.

    Args:
        req: Main request after persona and capability selection.
        context: Application services supplying profile configuration and plugin tools.
        event: Incoming message or programmatic wakeup.
        runtime: Native owner supplying configuration storage and delegation services.

    Returns:
        Whether main-agent construction may continue.
    """
    service = runtime.subagents if runtime is not None else None
    config = (
        context.get_config(umo=event.unified_msg_origin)
        .get("agent", {})
        .get("config", {})
        .get("subagents", {})
    )
    enabled = config.get("enabled", False)
    wakeup = event.get_extra("_subagent_wakeup")
    if wakeup is not None:
        if req.conversation is None:
            event.stop_event()
            return False
        scope = AgentScope(
            event.unified_msg_origin,
            req.conversation.cid,
        )
        from astrbot.core.platform.agent_wakeup_event import AgentWakeupEvent

        if not isinstance(event, AgentWakeupEvent) or event.agent_session is None:
            event.stop_event()
            return False
        parent = event.agent_session
        if (
            list(wakeup) != [scope.umo, scope.conversation_id]
            or not isinstance(service, SubAgentService)
            or not enabled
            or active_event_registry.get_background_stop_signal(event).is_set()
            or req.conversation.cid != parent.session_id
        ):
            event.stop_event()
            return False
        if not await service.delivery.consume_wakeup(
            scope, parent, json.dumps(req.contexts, ensure_ascii=False)
        ):
            event.stop_event()
            return False
    if req.func_tool is None:
        req.func_tool = ToolSet()
    for name in SUBAGENT_TOOL_NAMES:
        req.func_tool.remove_tool(name)
    if not enabled or req.conversation is None or runtime is None:
        return True
    for tool_type in (
        SpawnAgentTool,
        ListAgentsTool,
        WaitAgentTool,
        GetAgentResultTool,
        SendAgentMessageTool,
        CancelAgentTool,
    ):
        tool = tool_type()
        if tool.active:
            req.func_tool.add_tool(tool)

    spawn_tool = req.func_tool.get_tool("spawn_agent")
    if spawn_tool is not None:
        available = await runtime.available_subagent_configs(config)
        configurations = [
            {
                "config_id": agent_config.config_id,
                "name": agent_config.name,
                "description": agent_config.description,
                "runtime": agent_config.runtime,
            }
            for agent_config in available
        ]
        allow_generic = config.get("allow_generic", True)
        if allow_generic:
            choice = (
                "Choose a config_id from the catalog, or omit config_id for a "
                "generic native worker."
            )
        elif not configurations:
            choice = (
                "Generic workers are disabled by this profile and no specialized "
                "agent is available. Do not call spawn_agent; tell the user that "
                "no agent is available for delegation."
            )
            spawn_tool.description = (
                "Delegation is unavailable because generic workers are disabled "
                "and no specialized agent is available."
            )
        elif len(set(config.get("config_ids", []))) == 1:
            choice = (
                "Generic workers are disabled by this profile. Choose a config_id "
                "from the catalog; if config_id is omitted, the only configured "
                "specialized agent is selected."
            )
            spawn_tool.description = (
                "Open the configured specialized agent session and return agent_id "
                "while the task runs asynchronously. Provide a self-contained task "
                "and explicit attachments in messages. Omit config_id to use the "
                "only configured specialized agent. Use wait_agent for results, "
                "send_message for follow-ups, and cancel_agent to stop work."
            )
            spawn_tool.parameters["properties"]["config_id"]["description"] = (
                "Optional reusable agent spec ID from the system catalog; "
                "defaults to the only configured specialized agent."
            )
        else:
            choice = (
                "Generic workers are disabled by this profile. Choose a config_id "
                "from the catalog; config_id is required when more than one "
                "specialized agent is configured."
            )
            spawn_tool.description = (
                "Open a configured specialized agent session and return agent_id "
                "while the task runs asynchronously. Provide a self-contained task "
                "and explicit attachments in messages. Pass config_id from the "
                "system catalog. Use wait_agent for results, send_message for "
                "follow-ups, and cancel_agent to stop work."
            )
            spawn_tool.parameters["properties"]["config_id"]["description"] = (
                "Required reusable agent spec ID from the system catalog when "
                "generic workers are disabled."
            )
        req.system_prompt += (
            "\n<subagent_instructions>\n"
            "Delegate self-contained tasks with spawn_agent. Workers do not inherit "
            f"your chat history. {choice} Each agent configuration selects its own "
            "runtime and configuration.\n"
            f"<agent_configs>\n{escape(json.dumps(configurations, ensure_ascii=False), quote=False)}\n"
            "</agent_configs>\n</subagent_instructions>\n"
        )

    return True


async def begin_main_agent(
    run_context: ContextWrapper[AstrAgentContext],
    *,
    conversation_id: str | None,
    tools: ToolSet | None,
) -> None:
    """Bind main's conversation ownership without constructing a worker or runner.

    Args:
        run_context: Main execution before its first model step.
        conversation_id: Parent conversation ID from the prepared request.
        tools: Parent tools available at the start of execution.
    """
    original = run_context.context
    if isinstance(original, SubAgentContext) and original.is_subagent:
        return
    from astrbot.core.astr_agent_runtime.runtime import AstrAgentRuntime

    runtime = original._runtime
    if not isinstance(runtime, AstrAgentRuntime):
        return
    service = runtime.subagents
    if not isinstance(service, SubAgentService):
        return
    if (
        not original.context.get_config(umo=original.event.unified_msg_origin)
        .get("agent", {})
        .get("config", {})
        .get("subagents", {})
        .get("enabled", False)
    ):
        return
    if conversation_id is None or original.agent_session is None:
        return
    scope = AgentScope(original.event.unified_msg_origin, conversation_id)
    parent = SubAgentContext(
        context=original.context,
        event=original.event,
        extra=original.extra,
        permissions=original.permissions,
        plugin_tools=original.plugin_tools,
        plugin_skills=original.plugin_skills,
        agent_session=original.agent_session,
        _runtime=runtime,
        subagent_scope=scope,
        send_to_user=original.send_to_user,
        _output_turn=original._output_turn,
        delegable_tools=ToolSet(
            tools=[tool for tool in tools.tools if tool.name not in SUBAGENT_TOOL_NAMES]
        )
        if tools
        else ToolSet(),
    )
    run_context.context = parent
    caller = AgentCaller(
        parent.context,
        parent.event,
        scope,
        parent.delegable_tools,
        parent,
        limits=original.context.get_config(umo=scope.umo)
        .get("agent", {})
        .get("config", {})
        .get("subagents", {}),
    )
    service.delivery.callers[scope] = caller
