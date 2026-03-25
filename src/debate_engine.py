# src/debate_engine.py
from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from typing import Callable, Dict, List, Tuple, Optional

from dotenv import load_dotenv
from azure.identity import AzureCliCredential, DefaultAzureCredential

# Microsoft Agent Framework (Python, preview)
# pip packages:
#   agent-framework-core==1.0.0rc5
#   agent-framework-azure-ai==1.0.0rc5
from agent_framework.azure import AzureOpenAIResponsesClient

load_dotenv()

# ---------- Paths & prompt loading ----------
_THIS_FILE = Path(__file__).resolve()
_PROJECT_ROOT = _THIS_FILE.parents[1]
_PROMPTS_DIR = _PROJECT_ROOT / "prompts"

def _load_prompt(name: str) -> str:
    p = _PROMPTS_DIR / name
    if not p.exists():
        raise FileNotFoundError(f"Prompt not found: {p}")
    return p.read_text(encoding="utf-8")

AGENT1_PROMPT = _load_prompt("agent1.md")
AGENT2_PROMPT = _load_prompt("agent2.md")

# ---------- Helpers ----------
_TAG_RE_CACHE: Dict[str, re.Pattern] = {}

def extract(tag: str, text: str) -> str:
    """Extract XML-like <tag>...</tag> content (first match, DOTALL, case-insensitive)."""
    if tag not in _TAG_RE_CACHE:
        _TAG_RE_CACHE[tag] = re.compile(fr"<{tag}>([\s\S]*?)</{tag}>", re.IGNORECASE)
    m = _TAG_RE_CACHE[tag].search(text or "")
    return (m.group(1).strip() if m else "")

def _build_client() -> AzureOpenAIResponsesClient:
    """
    Create the Agent Framework 'Responses' client.
    - Supports Azure AI Foundry Projects (project_endpoint) or direct Azure OpenAI endpoint.
    - Auth via Azure CLI if available, otherwise DefaultAzureCredential.
    """
    # Try CLI first (developer-friendly); fall back to Default creds
    try:
        cred = AzureCliCredential()
        # Probe
        cred.get_token("https://cognitiveservices.azure.com/.default")
    except Exception:
        cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)

    # Prefer Foundry project endpoint if provided
    proj = os.getenv("AZURE_AI_PROJECT_ENDPOINT")
    dep  = os.getenv("AZURE_OPENAI_RESPONSES_DEPLOYMENT_NAME")
    if proj:
        if not dep:
            raise RuntimeError("AZURE_OPENAI_RESPONSES_DEPLOYMENT_NAME is required with AZURE_AI_PROJECT_ENDPOINT")
        return AzureOpenAIResponsesClient(
            project_endpoint=proj,
            deployment_name=dep,
            credential=cred,
        )

    # Fallback: direct Azure OpenAI endpoint (key or AAD)
    endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
    if not endpoint or not dep:
        raise RuntimeError(
            "Set either (AZURE_AI_PROJECT_ENDPOINT + AZURE_OPENAI_RESPONSES_DEPLOYMENT_NAME) "
            "or (AZURE_OPENAI_ENDPOINT + AZURE_OPENAI_RESPONSES_DEPLOYMENT_NAME)."
        )
    api_key = os.getenv("AZURE_OPENAI_API_KEY")
    return AzureOpenAIResponsesClient(
        endpoint=endpoint,
        deployment_name=dep,
        api_key=api_key,
        credential=None if api_key else cred,
    )

# ---------- Core debate engine ----------
Event = Dict[str, str]  # {'round': int, 'agent': 'ProAgent'|'ConAgent', 'text': str}
TranscriptRow = Dict[str, str]

async def debate_async(
    stored_proc_text: str,
    rounds: int = 6,
    on_event: Optional[Callable[[Event], None]] = None,
) -> Tuple[List[TranscriptRow], str]:
    """
    Run the two-agent debate and return (transcript, final_stored_proc_text).

    - stored_proc_text: The initial T-SQL procedure text.
    - rounds: Total number of rounds (R1 is Zubair, then Asha/Zubair alternate).
    - on_event: Optional callback fired after each agent turn with:
          {'round': int, 'agent': 'Zubair'|'Asha', 'text': str}
    """
    client = _build_client()
    agent1 = client.as_agent(name="Zubair", instructions=AGENT1_PROMPT)
    agent2 = client.as_agent(name="Asha", instructions=AGENT2_PROMPT)

    s1 = agent1.create_session()
    s2 = agent2.create_session()

    transcript: List[TranscriptRow] = []

    # Round 1 — ProAgent
    a1_input = (
        "<context>\n"
        f"<spcontent>{stored_proc_text}</spcontent>\n"
        "<agent2argument></agent2argument>\n"
        "</context>"
    )
    a1_resp = await agent1.run(a1_input, session=s1)
    a1_text = str(a1_resp)

    latest_proc = extract("modified_stored_procedure_content", a1_text) or stored_proc_text
    latest_a1_arg = extract("myargument", a1_text)

    transcript.append({"round": "1", "agent": "Zubair", "argument": latest_a1_arg})
    if on_event:
        on_event({"round": "1", "agent": "Zubair", "text": latest_a1_arg})

    # Loop R2..N
    current_round = 2
    while current_round <= rounds:
        # ConAgent
        a2_input = (
            "<context>\n"
            f"<spcontent>{latest_proc}</spcontent>\n"
            f"<agent1argument>{latest_a1_arg}</agent1argument>\n"
            "</context>"
        )
        a2_resp = await agent2.run(a2_input, session=s2)
        a2_text = str(a2_resp)

        a2_counter = extract("counterargument", a2_text)
        a2_changes = extract("proposed_changes", a2_text)

        transcript.append({
            "round": str(current_round),
            "agent": "Asha",
            "counterargument": a2_counter
        })
        if on_event:
            on_event({"round": str(current_round), "agent": "Asha", "text": a2_counter})

        current_round += 1
        if current_round > rounds:
            break

        # ProAgent
        a1_loop_input = (
            "<context>\n"
            f"<spcontent>{latest_proc}</spcontent>\n"
            f"<agent2argument>{a2_counter} {a2_changes}</agent2argument>\n"
            "</context>"
        )
        a1_loop_resp = await agent1.run(a1_loop_input, session=s1)
        a1_loop_text = str(a1_loop_resp)

        latest_proc = extract("modified_stored_procedure_content", a1_loop_text) or latest_proc
        latest_a1_arg = extract("myargument", a1_loop_text)

        transcript.append({
            "round": str(current_round),
            "agent": "Zubair",
            "argument": latest_a1_arg
        })
        if on_event:
            on_event({"round": str(current_round), "agent": "Zubair", "text": latest_a1_arg})

        current_round += 1

    return transcript, latest_proc


def debate(
    stored_proc_text: str,
    rounds: int = 6,
    on_event: Optional[Callable[[Event], None]] = None
) -> Tuple[List[TranscriptRow], str]:
    """Synchronous wrapper for convenience (e.g., tests or scripts)."""
    return asyncio.run(debate_async(stored_proc_text, rounds=rounds, on_event=on_event))


__all__ = ["debate_async", "debate"]