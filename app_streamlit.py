
from __future__ import annotations

import asyncio
from html import escape as _esc
from typing import Any, Dict

import streamlit as st
from dotenv import load_dotenv

from src.debate_engine import debate_async

# --------------------------------------------------------------------------------------
# Page setup
# --------------------------------------------------------------------------------------
load_dotenv()

st.set_page_config(
    page_title="Asha vs Zubair — DBA Debate",
    page_icon="🤖",
    layout="centered",
)

st.markdown(
    """
    <style>
        .main .block-container {
            max-width: 980px;
            padding-top: 1.25rem;
            padding-bottom: 1.25rem;
        }
        .chat-row {
            display: flex;
            width: 100%;
            margin: 0.45rem 0;
        }
        .chat-row.left {
            justify-content: flex-start;
        }
        .chat-row.right {
            justify-content: flex-end;
        }
        .chat-bubble {
            width: min(82%, 760px);
            border: 1px solid rgba(120, 120, 120, 0.22);
            border-radius: 14px;
            background: rgba(255, 255, 255, 0.04);
            padding: 0.8rem 0.95rem;
            box-sizing: border-box;
        }
        .chat-bubble.asha {
            border-left: 4px solid #f97316;
            background: rgba(249, 115, 22, 0.04);
        }
        .chat-bubble.zubair {
            border-left: 4px solid #2563eb;
            background: rgba(37, 99, 235, 0.04);
        }
        .chat-meta {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 0.5rem;
            margin-bottom: 0.45rem;
            font-size: 0.88rem;
        }
        .chat-name {
            font-weight: 700;
        }
        .chat-role {
            font-size: 0.78rem;
            opacity: 0.72;
        }
        .chat-text {
            overflow-y: auto;
            white-space: pre-wrap;
            line-height: 1.42;
            word-break: break-word;
            padding-right: 0.2rem;
        }
        .chat-empty {
            height: 100%;
            display: flex;
            align-items: center;
            justify-content: center;
            text-align: center;
            opacity: 0.68;
            border: 1px dashed rgba(120, 120, 120, 0.35);
            border-radius: 12px;
            padding: 1rem;
            background: rgba(255, 255, 255, 0.03);
        }
        .toolbar-note {
            font-size: 0.86rem;
            opacity: 0.78;
            margin-top: -0.25rem;
            margin-bottom: 0.5rem;
        }
        .agent-legend {
            display: flex;
            gap: 0.75rem;
            margin: 0.35rem 0 0.75rem 0;
            flex-wrap: wrap;
        }
        .agent-pill {
            border-radius: 999px;
            padding: 0.3rem 0.75rem;
            font-size: 0.84rem;
            border: 1px solid rgba(120, 120, 120, 0.22);
        }
        .agent-pill.asha {
            background: rgba(249, 115, 22, 0.08);
        }
        .agent-pill.zubair {
            background: rgba(37, 99, 235, 0.08);
        }
    </style>
    """,
    unsafe_allow_html=True,
)

# --------------------------------------------------------------------------------------
# Session state
# --------------------------------------------------------------------------------------
if "messages" not in st.session_state:
    st.session_state.messages = []
if "final_proc" not in st.session_state:
    st.session_state.final_proc = ""
if "uploaded_text" not in st.session_state:
    st.session_state.uploaded_text = ""

# --------------------------------------------------------------------------------------
# Sidebar settings
# --------------------------------------------------------------------------------------
with st.sidebar:
    st.header("Settings")
    rounds = st.number_input("Debate rounds", min_value=1, max_value=50, value=6, step=1)
    chat_height = st.slider("Chat panel height (px)", min_value=360, max_value=1000, value=600, step=20)
    message_height = st.slider("Message box height (px)", min_value=80, max_value=320, value=150, step=10)
    st.caption("Each reply stays inside a fixed-height message card. Long replies scroll inside the card.")

# --------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------
def _normalize_agent(raw_agent: Any, current_count: int) -> Dict[str, str]:
    raw = str(raw_agent or "").strip()
    raw_l = raw.lower()

    if "asha" in raw_l or "conagent" in raw_l or raw_l == "con" or "critic" in raw_l:
        return {"display": "Asha", "role": raw or "ConAgent", "side": "left", "css": "asha"}

    if "zubair" in raw_l or "proagent" in raw_l or raw_l == "pro" or "defender" in raw_l:
        return {"display": "Zubair", "role": raw or "ProAgent", "side": "right", "css": "zubair"}

    # Fallback: alternate sides if the engine sends unexpected agent labels.
    if current_count % 2 == 0:
        return {"display": raw or "Asha", "role": raw or "ConAgent", "side": "left", "css": "asha"}

    return {"display": raw or "Zubair", "role": raw or "ProAgent", "side": "right", "css": "zubair"}


def _bubble_html(display_name: str, role: str, text: str, round_no: str | int | None, side: str, css_class: str, fixed_height: int) -> str:
    safe_text = _esc(text or "")
    safe_name = _esc(display_name)
    safe_role = _esc(role)
    round_label = f"Round {round_no}" if str(round_no or "").strip() else ""

    return f"""
        <div class="chat-row {side}">
            <div class="chat-bubble {css_class}">
                <div class="chat-meta">
                    <div>
                        <span class="chat-name">{safe_name}</span>
                        <span class="chat-role">({safe_role})</span>
                    </div>
                    <div class="chat-role">{_esc(round_label)}</div>
                </div>
                <div class="chat-text" style="height:{fixed_height}px;">{safe_text}</div>
            </div>
        </div>
    """


def _render_chat(target, height: int, fixed_height: int) -> None:
    with target.container(height=height, border=True):
        if not st.session_state.messages:
            st.markdown(
                """
                <div class="chat-empty">
                    Debate messages will appear here.<br/>
                    Start the debate to see a clean chat-style conversation.
                </div>
                """,
                unsafe_allow_html=True,
            )
        else:
            for msg in st.session_state.messages:
                st.markdown(
                    _bubble_html(
                        display_name=msg["display_name"],
                        role=msg["role"],
                        text=msg["text"],
                        round_no=msg.get("round", ""),
                        side=msg["side"],
                        css_class=msg["css_class"],
                        fixed_height=fixed_height,
                    ),
                    unsafe_allow_html=True,
                )


async def _run_debate(sp: str, total_rounds: int, chat_target, status_target, progress_target, fixed_height: int, chat_box_height: int):
    st.session_state.messages = []
    st.session_state.final_proc = ""
    _render_chat(chat_target, chat_box_height, fixed_height)

    def on_event(evt: Dict[str, Any]):
        meta = _normalize_agent(evt.get("agent", ""), len(st.session_state.messages))
        text = evt.get("text", "") or ""
        round_no = evt.get("round", "")

        st.session_state.messages.append(
            {
                "display_name": meta["display"],
                "role": meta["role"],
                "side": meta["side"],
                "css_class": meta["css"],
                "text": text,
                "round": round_no,
            }
        )
        _render_chat(chat_target, chat_box_height, fixed_height)

        try:
            r = int(str(round_no))
        except (TypeError, ValueError):
            r = 0

        if total_rounds > 0 and r > 0:
            progress_target.progress(min(1.0, r / total_rounds), text=f"Round {r}/{total_rounds}")
            status_target.info(f"{meta['display']} replied for round {r}.")

    transcript, final_proc = await debate_async(sp, rounds=total_rounds, on_event=on_event)
    st.session_state.final_proc = final_proc or ""
    progress_target.progress(1.0, text="Completed")
    status_target.success("Debate completed.")
    return transcript, final_proc


# --------------------------------------------------------------------------------------
# Header + input area
# --------------------------------------------------------------------------------------
st.title("Asha ↔ Zubair — Stored Procedure Debate")
st.markdown(
    "<div class='toolbar-note'>Cleaner chat UI with left/right agent separation and fixed-height response cards.</div>",
    unsafe_allow_html=True,
)
st.markdown(
    """
    <div class="agent-legend">
        <div class="agent-pill asha">⬅ Asha on the left</div>
        <div class="agent-pill zubair">Zubair on the right ➡</div>
    </div>
    """,
    unsafe_allow_html=True,
)

input_col, action_col = st.columns([5, 1.4], gap="medium")

with input_col:
    default_text = st.session_state.uploaded_text or "-- Paste your stored procedure here, or upload a .sql/.txt file"
    sp_text = st.text_area(
        "Stored procedure",
        value=default_text,
        height=160,
        label_visibility="collapsed",
        placeholder="Paste your stored procedure here...",
    )

with action_col:
    uploaded = st.file_uploader("Upload .sql/.txt", type=["sql", "txt"])
    if uploaded is not None:
        try:
            st.session_state.uploaded_text = uploaded.read().decode("utf-8", errors="ignore")
            sp_text = st.session_state.uploaded_text
            st.caption("File loaded into the text area.")
        except Exception:
            st.error("Could not read uploaded file as UTF-8.")
    go = st.button("▶ Run debate", type="primary", use_container_width=True)
    clear_chat = st.button("Clear chat", use_container_width=True)

if clear_chat:
    st.session_state.messages = []
    st.session_state.final_proc = ""

# --------------------------------------------------------------------------------------
# Main chat area + results area
# --------------------------------------------------------------------------------------
status_placeholder = st.empty()
progress_placeholder = st.empty()
chat_placeholder = st.empty()
_render_chat(chat_placeholder, chat_height, message_height)

if st.session_state.final_proc:
    with st.expander("Final Stored Procedure", expanded=True):
        st.code(st.session_state.final_proc, language="sql")

# --------------------------------------------------------------------------------------
# Run action
# --------------------------------------------------------------------------------------
if go:
    if not sp_text or sp_text.strip().startswith("-- Paste"):
        st.warning("Please paste or upload a stored procedure.")
        st.stop()

    progress_placeholder.progress(0, text="Starting debate...")
    status_placeholder.info("Debate in progress...")

    try:
        with st.spinner("Debate in progress..."):
            asyncio.run(
                _run_debate(
                    sp=sp_text,
                    total_rounds=int(rounds),
                    chat_target=chat_placeholder,
                    status_target=status_placeholder,
                    progress_target=progress_placeholder,
                    fixed_height=int(message_height),
                    chat_box_height=int(chat_height),
                )
            )
    except Exception as ex:
        status_placeholder.empty()
        progress_placeholder.empty()
        st.error(f"Debate failed: {ex}")
        st.stop()

    if st.session_state.final_proc:
        with st.expander("Final Stored Procedure", expanded=True):
            st.code(st.session_state.final_proc, language="sql")
