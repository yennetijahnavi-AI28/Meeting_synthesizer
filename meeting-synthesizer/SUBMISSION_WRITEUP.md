# Submission Write-Up: Meeting Synthesizer Agent

## Problem Statement
In modern corporate environments, a massive amount of productive time is lost compiling meeting minutes, summarizing decisions, and manually inputting action items into task management tools. Furthermore, sharing meeting transcripts with public LLMs introduces critical risks of leakages of Personally Identifiable Information (PII) or prompt injections targeting sensitive enterprise systems.

The **Meeting Synthesizer** solves this problem by providing a secure, automated, multi-agent workflow that processes transcripts locally, scrubs sensitive information, validates prompt inputs, and extracts structured summaries and task details before executing MCP integrations (e.g. task creation, calendaring) with Human-in-the-Loop oversight.

## Solution Architecture

```mermaid
graph TD
    START[User Transcript Input] --> SC[Security Checkpoint Node]
    SC -->|SECURITY_EVENT| SF[Security Failure Node]
    SC -->|safe| OA[Orchestrator Agent Node]
    
    subgraph Multi-Agent Collaboration (via AgentTool)
        OA -->|AgentTool| SA[Summarizer Sub-Agent]
        OA -->|AgentTool| TA[Task Extractor Sub-Agent]
        OA -->|MCPToolset| MCP[MCP Server Tools]
        TA -->|MCPToolset| MCP
    end

    OA --> AP[Approval Node: HITL RequestInput]
    AP -->|approved| ES[Execute Synthesis Node]
    AP -->|rejected| RN[Rejection Node]
```

## Concepts Used
1. **ADK Workflow (Graph API)**: Orchestrates the execution sequence of checking security, coordinating agents, collecting human review, and executing tools. Implemented in [agent.py](app/agent.py#L199-L215).
2. **LlmAgent**: Used for specialized sub-agents with dedicated roles (summary and task extraction) and output schemas. Implemented in [agent.py](app/agent.py#L48-L88).
3. **AgentTool**: Declared inside the orchestrator agent tools list to allow dynamic, model-driven delegation to sub-agents. Implemented in [agent.py](app/agent.py#L85).
4. **MCP Server**: Implements a Model Context Protocol server exposing three tools (`create_task`, `email_summary`, `calendar_schedule`) via stdio transport. Implemented in [mcp_server.py](app/mcp_server.py).
5. **Security Checkpoint**: Functions as a workflow gate to clean PII and block injection before LLM processing. Implemented in [agent.py](app/agent.py#L94-L146).
6. **Agents CLI**: Project scaffolded with `agents-cli scaffold create --adk`, with tests and config systems in place.

## Security Design
* **PII Scrubbing**: Built-in regex guards replace email addresses and phone numbers with redaction placeholders.
* **Prompt Injection Defense**: Scans input for standard injection vectors and halts execution before passing inputs to downstream LLM agents.
* **Audit Logging**: Emits JSON logs to trace security decisions and flag potential violations for enterprise admins.
* **Domain-Specific Governance**: Prevents disclosure/leakage of confidential projects or code names (e.g., "Project X acquisition").

## MCP Server Design
Exposes three tools:
1. `create_task`: Registers task title, assignee, and timeline inside project dashboards.
2. `email_summary`: Communicates meeting outputs automatically to attendees.
3. `calendar_schedule`: Arranges follow-up sessions or syncs.

## HITL Flow
Human-in-the-Loop validation sits at the transition between analysis and execution. The workflow pauses and generates a `RequestInput` asking the user to review the extracted tasks and summary. The tools are only executed once the user replies with confirmation (`yes`), preventing incorrect tasks or duplicate entries.

## Demo Walkthrough
Refer to the three test cases in [README.md](README.md#sample-test-cases):
1. **Case 1**: Submits a normal transcript, showing PII removal and the HITL approval prompt.
2. **Case 2**: Demonstrates an injection attempt successfully blocked at the security gate.
3. **Case 3**: Demonstrates the confidential project rule blocking execution.

## Impact / Value Statement
This agent minimizes the operational overhead of administrative meeting tasks, ensuring that action items are captured accurately and entered immediately into task trackers. By integrating robust client-side security and human oversight, enterprises can confidently automate transcript processing without compromising internal compliance standards or data privacy.
