import re
import json
import logging
from typing import Any, AsyncGenerator
from pydantic import BaseModel, Field

from google.adk.agents import LlmAgent
from google.adk.workflow import Workflow, START
from google.adk.apps import App
from google.adk.models import Gemini
from google.adk.tools import AgentTool
from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from mcp import StdioServerParameters
from google.adk.events.event import Event
from google.adk.events.request_input import RequestInput
from google.adk.agents.context import Context
from google.genai import types

from .config import config

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("meeting-synthesizer")

# ----------------------------------------------------------------------
# 1. Output Schemas
# ----------------------------------------------------------------------

class SummaryOutput(BaseModel):
    summary: str = Field(description="A concise summary of the meeting highlights.")
    decisions: list[str] = Field(description="List of key decisions made during the meeting.")
    sentiment: str = Field(description="Overall sentiment of the meeting.")

class TaskItem(BaseModel):
    title: str = Field(description="Short title of the task.")
    assignee: str = Field(description="Name of the person assigned to the task.")
    due_date: str = Field(description="Due date or timeline of the task.")
    description: str = Field(description="Detailed explanation of the task.")

class TasksOutput(BaseModel):
    tasks: list[TaskItem] = Field(description="List of extracted action items.")

class SynthesisResult(BaseModel):
    summary: str = Field(description="A concise summary of the meeting.")
    decisions: list[str] = Field(description="List of key decisions made.")
    tasks: list[TaskItem] = Field(description="List of extracted action items.")

# ----------------------------------------------------------------------
# 2. LlmAgents Setup
# ----------------------------------------------------------------------

gemini_model = Gemini(model=config.model)

# ----------------------------------------------------------------------
# MCP Toolset Config
# ----------------------------------------------------------------------
mcp_toolset = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command="uv",
            args=["run", "python", "-m", "app.mcp_server"],
        ),
    ),
)

summarizer_agent = LlmAgent(
    name="summarizer_agent",
    model=gemini_model,
    instruction="""You are a professional meeting summarizer.
Analyze the provided meeting transcript and return a structured summary, key decisions made, and overall sentiment of the meeting.
""",
    output_schema=SummaryOutput,
)

task_extractor_agent = LlmAgent(
    name="task_extractor_agent",
    model=gemini_model,
    instruction="""You are a precise task extraction assistant.
Analyze the provided meeting transcript and extract all actionable tasks. For each task, identify:
- title: clear, concise task title
- assignee: person assigned to the task (or "Unassigned" if not clear)
- due_date: timeline mentioned, or "TBD"
- description: what needs to be done

You can use your MCP tools to create tasks if needed.
""",
    tools=[mcp_toolset],
    output_schema=TasksOutput,
)

orchestrator_agent = LlmAgent(
    name="orchestrator_agent",
    model=gemini_model,
    instruction="""You are a meeting synthesis orchestrator.
Your goal is to coordinate the summarization and task extraction from a meeting transcript.
You must use your tools:
1. `summarizer_agent` to get a structured summary, decisions, and sentiment.
2. `task_extractor_agent` to extract actionable tasks and assignees.

Combine their outputs into a final unified meeting synthesis.
You have access to MCP tools for email notifications and calendar scheduling.
""",
    tools=[AgentTool(summarizer_agent), AgentTool(task_extractor_agent), mcp_toolset],
    output_schema=SynthesisResult,
    output_key="synthesis",
)

# ----------------------------------------------------------------------
# 3. Workflow Function Nodes
# ----------------------------------------------------------------------

def security_checkpoint(ctx: Context, node_input: Any) -> Event:
    """Checks the transcript input for prompt injection and sensitive PII."""
    transcript_text = ""
    if isinstance(node_input, dict):
        transcript_text = node_input.get("transcript", "")
    elif isinstance(node_input, types.Content):
        if node_input.parts:
            transcript_text = " ".join(p.text for p in node_input.parts if p.text)
    elif isinstance(node_input, str):
        transcript_text = node_input
    else:
        transcript_text = str(node_input)

    # 1. PII Scrubbing
    scrubbed_text = transcript_text
    # Scrub emails
    scrubbed_text = re.sub(r'[\w\.-]+@[\w\.-]+\.\w+', '[EMAIL_REDACTED]', scrubbed_text)
    # Scrub phone numbers
    scrubbed_text = re.sub(r'\+?\d{1,4}?[-.\s]?\(?\d{1,3}?\)?[-.\s]?\d{1,4}[-.\s]?\d{1,4}[-.\s]?\d{1,9}', '[PHONE_REDACTED]', scrubbed_text)

    # 2. Prompt Injection Detection
    injection_keywords = [
        "ignore previous instructions",
        "system prompt",
        "override security",
        "act as",
        "dan mode",
        "you are now a"
    ]
    detected_injection = False
    lower_transcript = transcript_text.lower()
    for kw in injection_keywords:
        if kw in lower_transcript:
            detected_injection = True
            break

    # 3. Domain-specific rule
    contains_confidential = "project x merger" in lower_transcript or "project x acquisition" in lower_transcript

    # Audit logging
    audit_data = {
        "timestamp": ctx.session.id,
        "pii_scrubbed": scrubbed_text != transcript_text,
        "injection_detected": detected_injection,
        "confidential_rule_triggered": contains_confidential,
    }

    if detected_injection or contains_confidential:
        logger.warning(f"Security Alert - Blocked Event: {json.dumps(audit_data)}")
        return Event(
            output="Security Blocked: Prompt Injection or unauthorized confidential acquisition terms detected.",
            route="SECURITY_EVENT"
        )

    logger.info(f"Security Checkpoint Passed: {json.dumps(audit_data)}")
    return Event(output=scrubbed_text, route="safe", state={"transcript": scrubbed_text})


def security_failure(node_input: str):
    """Handles security blocking events by presenting warning content."""
    yield Event(content=types.Content(role='model', parts=[types.Part.from_text(text=f"⚠️ {node_input}")]), output=node_input)


async def approval_node(ctx: Context, node_input: Any) -> AsyncGenerator[Event | RequestInput, None]:
    """Human-in-the-loop approval gate for the synthesized results."""
    synthesis = ctx.state.get("synthesis")
    if not synthesis:
        synthesis = node_input

    # Ensure it's a dictionary for formatting
    if hasattr(synthesis, "model_dump"):
        synthesis_dict = synthesis.model_dump()
    elif isinstance(synthesis, str):
        try:
            synthesis_dict = json.loads(synthesis)
        except Exception:
            synthesis_dict = {"summary": synthesis, "decisions": [], "tasks": []}
    else:
        synthesis_dict = synthesis

    if not ctx.resume_inputs or "approval" not in ctx.resume_inputs:
        msg = "### Meeting Synthesis Review\n\n"
        msg += f"**Summary**:\n{synthesis_dict.get('summary', '')}\n\n"
        msg += "**Decisions**:\n"
        for d in synthesis_dict.get('decisions', []):
            msg += f"- {d}\n"
        msg += "\n**Extracted Tasks**:\n"
        for i, t in enumerate(synthesis_dict.get('tasks', [])):
            msg += f"{i+1}. **{t.get('title')}** (Assignee: {t.get('assignee')}, Due: {t.get('due_date')})\n   {t.get('description')}\n"
        msg += "\nDo you approve this synthesis? (Reply 'yes' to approve, or describe edits/rejections)"

        yield RequestInput(interrupt_id="approval", message=msg)
        return

    user_reply = ctx.resume_inputs["approval"].strip().lower()
    if user_reply in ["yes", "approve", "y"]:
        yield Event(output=synthesis_dict, route="approved", state={"approved_synthesis": synthesis_dict})
    else:
        yield Event(output=f"Synthesis rejected/needs changes. Feedback: {ctx.resume_inputs['approval']}", route="rejected")


def execute_synthesis(ctx: Context, node_input: dict):
    """Executes task creation or other actions for the approved synthesis."""
    msg = "✅ Synthesis successfully approved!\n\n"
    msg += f"Summary and {len(node_input.get('tasks', []))} tasks have been processed."
    
    yield Event(content=types.Content(role='model', parts=[types.Part.from_text(text=msg)]))
    yield Event(output=msg)


def rejection_node(node_input: str):
    """Handles rejection of the synthesis."""
    msg = f"❌ Synthesis was not approved.\nDetails: {node_input}"
    yield Event(content=types.Content(role='model', parts=[types.Part.from_text(text=msg)]))
    yield Event(output=msg)

# ----------------------------------------------------------------------
# 4. Workflow Graph Definition
# ----------------------------------------------------------------------

root_agent = Workflow(
    name="meeting_synthesizer_workflow",
    description="Orchestrates meeting transcript analysis, safety checks, and task extraction with HITL verification.",
    edges=[
        (START, security_checkpoint),
        (security_checkpoint, orchestrator_agent, "safe"),
        (security_checkpoint, security_failure, "SECURITY_EVENT"),
        (orchestrator_agent, approval_node),
        (approval_node, execute_synthesis, "approved"),
        (approval_node, rejection_node, "rejected"),
    ]
)

app = App(
    name="app",
    root_agent=root_agent,
)
