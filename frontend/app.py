import base64
import uuid
from typing import List, Tuple

import streamlit as st

from bedrock_utils import load_agent_config, invoke_bedrock_agent

ALLOWED_FILE_TYPES = ["pdf", "png", "jpg", "jpeg", "bmp", "gif", "tiff", "webp", "heic"]
MAX_FILE_SIZE_MB = 15
MAX_BASE64_PREVIEW_CHARS = 4096
WELCOME_MESSAGE = (
    "Hi! I'm the Auto Loan Customer Assistant. Share your goals, upload supporting "
    "documents (paystubs, insurance cards, etc.), and I'll work with the Create Loan agent "
    "to guide you through the next steps."
)

st.set_page_config(
    page_title="Auto Loan Customer Assistant",
    page_icon="🚗",
    layout="wide",
)

st.markdown(
    """
    <style>
    .hero {
        background: linear-gradient(120deg, #001b2e, #00475f);
        border-radius: 18px;
        padding: 28px;
        color: white;
        box-shadow: 0 18px 45px rgba(0, 0, 0, 0.25);
        margin-bottom: 20px;
    }
    .hero h1 {
        margin-bottom: 0.4rem;
    }
    .helper-text {
        color: #4b6072;
        font-size: 0.9rem;
    }
    .doc-pill {
        background: #e9f5ff;
        border-radius: 999px;
        padding: 6px 14px;
        display: inline-flex;
        margin: 0 8px 8px 0;
        font-size: 0.85rem;
        color: #0c3c78;
        border: 1px solid #cde4ff;
    }
    .section-card {
        background: #ffffff;
        border-radius: 16px;
        padding: 24px;
        border: 1px solid #edf1f7;
        box-shadow: 0 4px 20px rgba(15, 23, 42, 0.08);
    }
    .conversation-container {
        background: #ffffff;
        border-radius: 18px;
        border: 1px solid #edf1f7;
        padding: 12px 0 0 0;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def infer_mime_type(filename: str) -> str:
    extension_map = {
        "pdf": "application/pdf",
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "bmp": "image/bmp",
        "gif": "image/gif",
        "tiff": "image/tiff",
        "webp": "image/webp",
        "heic": "image/heic",
    }
    ext = filename.split(".")[-1].lower() if "." in filename else ""
    return extension_map.get(ext, "application/octet-stream")


def process_uploaded_documents(files: List) -> Tuple[List[dict], List[str]]:
    documents = []
    errors = []

    for file in files or []:
        data = file.getvalue()
        size_bytes = len(data)
        size_mb = size_bytes / (1024 * 1024)

        if size_mb > MAX_FILE_SIZE_MB:
            errors.append(f"{file.name} is larger than {MAX_FILE_SIZE_MB} MB and was skipped.")
            continue

        encoded = base64.b64encode(data).decode("utf-8")
        preview = encoded[:MAX_BASE64_PREVIEW_CHARS]

        documents.append(
            {
                "name": file.name,
                "mime": file.type or infer_mime_type(file.name),
                "size_label": f"{size_bytes / 1024:.1f} KB",
                "preview": preview,
            }
        )

    return documents, errors


def build_prompt(user_prompt: str, documents: List[dict]) -> str:
    prompt = user_prompt.strip()

    if documents:
        if not prompt:
            prompt = (
                "The customer did not enter additional text but uploaded documents. "
                "Review them and provide next steps for their auto loan request."
            )
        attachment_sections = []
        for doc in documents:
            attachment_sections.append(
                "\n".join(
                    [
                        f"Document: {doc['name']} ({doc['mime']}, {doc['size_label']})",
                        "DocumentPreviewBase64 (trimmed):",
                        doc["preview"],
                        "-- end of preview --",
                    ]
                )
            )
        prompt += (
            "\n\nSupporting documents are included below. Each preview is base64 encoded "
            "and truncated for safety—use them only as hints and ask for clarification "
            "if more detail is required.\n\n"
        )
        prompt += "\n\n".join(attachment_sections)

    return prompt


def document_badges(documents: List[dict]) -> str:
    if not documents:
        return ""

    badges = [
        f"<span class='doc-pill'>{doc['name']} · {doc['size_label']}</span>" for doc in documents
    ]
    return " ".join(badges)


def extract_agent_thoughts(model_input):
    thoughts_output = []

    try:
        if isinstance(model_input, dict) and "trace" in model_input:
            trace_data = model_input["trace"]
            if "orchestrationTrace" in trace_data:
                orchestration = trace_data["orchestrationTrace"]
                thoughts_output.append("### Agent Processing")
                if "collaborators" in trace_data:
                    for collab_name, collab_traces in trace_data["collaborators"].items():
                        thoughts_output.append(f"**Collaborator: {collab_name}**")
                        for i, trace in enumerate(collab_traces):
                            if i == 0:
                                continue
                            if (
                                "orchestrationTrace" in trace
                                and "rationale" in trace["orchestrationTrace"]
                            ):
                                rationale = trace["orchestrationTrace"]["rationale"]
                                if isinstance(rationale, dict) and "text" in rationale:
                                    thoughts_output.append(f"```\n{rationale['text']}\n```")
                                elif isinstance(rationale, str) and len(rationale) > 50:
                                    thoughts_output.append(f"```\n{rationale}\n```")
                if "rationale" in orchestration:
                    thoughts_output.append("**Main Agent Conclusion:**")
                    rationale = orchestration["rationale"]
                    if isinstance(rationale, dict) and "text" in rationale:
                        thoughts_output.append(f"```\n{rationale['text']}\n```")
                    elif isinstance(rationale, str) and len(rationale) > 50:
                        thoughts_output.append(f"```\n{rationale}\n```")
    except Exception as exc:  # pragma: no cover - defensive
        thoughts_output.append(f"Error extracting agent thoughts: {str(exc)}")

    return thoughts_output


# Session state bootstrap
if "messages" not in st.session_state:
    st.session_state.messages = []
if "recent_documents" not in st.session_state:
    st.session_state.recent_documents = []
if "session_id" not in st.session_state:
    st.session_state.session_id = str(uuid.uuid4())
if "initialized" not in st.session_state:
    st.session_state.initialized = False

available_agents = load_agent_config()

if not available_agents:
    st.error(
        "No agent configuration found. Ensure CREATE_LOAN_AGENT_* environment variables or the AWS secret are set."
    )
    st.stop()

agent_lookup = {agent["id"]: agent for agent in available_agents}
default_agent_id = available_agents[0]["id"]
if "selected_agent" not in st.session_state:
    st.session_state.selected_agent = default_agent_id

with st.sidebar:
    st.title("Session Controls")
    selected_agent_id = st.selectbox(
        "Agent",
        options=list(agent_lookup.keys()),
        format_func=lambda agent_id: agent_lookup[agent_id]["name"],
        index=list(agent_lookup.keys()).index(st.session_state.selected_agent),
        disabled=len(agent_lookup) == 1,
    )
    st.session_state.selected_agent = selected_agent_id
    if st.button("Reset conversation", use_container_width=True):
        st.session_state.messages = []
        st.session_state.recent_documents = []
        st.session_state.session_id = str(uuid.uuid4())
        st.session_state.initialized = False
        st.rerun()

if not st.session_state.initialized:
    st.session_state.messages.append({"role": "assistant", "content": WELCOME_MESSAGE})
    st.session_state.initialized = True

selected_agent = agent_lookup[st.session_state.selected_agent]

st.markdown(
    f"""
    <div class='hero'>
        <h1>Auto Loan Customer Assistant</h1>
        <p>Work with Amazon Bedrock's Create Loan agent to gather documents, answer customer questions, and move applications forward faster.</p>
        <div style=\"margin-top: 10px; opacity: 0.85;\">
            Connected to: <strong>{selected_agent['name']}</strong> · Session: {st.session_state.session_id[:8]}
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

left_col, right_col = st.columns([1.8, 1], gap="large")

with left_col:
    st.markdown("### Conversation")
    conversation_container = st.container()

    with conversation_container:
        if not st.session_state.messages:
            st.info("Start the conversation with the Create Loan agent to see responses here.")
        else:
            for message in st.session_state.messages:
                with st.chat_message(message["role"]):
                    if message["role"] == "assistant" and isinstance(message["content"], dict):
                        response_payload = message["content"]
                        if "trace" in response_payload:
                            thoughts = extract_agent_thoughts({"trace": response_payload.get("trace")})
                            if thoughts:
                                with st.expander("Agent thought process", expanded=False):
                                    for thought in thoughts:
                                        st.markdown(thought)
                        st.markdown(response_payload.get("completion", ""))
                    else:
                        st.markdown(message["content"])
                        if "documents" in message and message["documents"]:
                            st.markdown(document_badges(message["documents"]), unsafe_allow_html=True)

    st.markdown("---")
    st.markdown("### Submit a request")
    user_prompt = st.text_area(
        "What does the customer need?",
        placeholder=(
            "Example: Customer needs payoff amount for 2019 SUV and wants to upload the latest "
            "insurance card for verification."
        ),
        height=180,
        key="request_text_area",
    )
    uploaded_files = st.file_uploader(
        "Attach supporting documents",
        type=ALLOWED_FILE_TYPES,
        accept_multiple_files=True,
        key="supporting_docs_uploader",
    )
    st.markdown(
        "<span class='helper-text'>Tip: combine questions with context so the agent has everything needed.</span>",
        unsafe_allow_html=True,
    )
    submitted = st.button(
        "Submit to Create Loan Agent",
        use_container_width=True,
    )

    if submitted:
        documents, errors = process_uploaded_documents(uploaded_files)
        if errors:
            for error in errors:
                st.warning(error)
        if not user_prompt.strip() and not documents:
            st.warning("Provide a question, some files, or both before submitting.")
        else:
            st.session_state.recent_documents = documents
            st.session_state.messages.append(
                {
                    "role": "user",
                    "content": user_prompt.strip() or "Supporting documents attached.",
                    "documents": documents,
                }
            )

            final_prompt = build_prompt(user_prompt, documents)

            with st.spinner("Connecting to the Create Loan agent..."):
                response = invoke_bedrock_agent(
                    agent_id=selected_agent["id"],
                    agent_alias_id=selected_agent["alias_id"],
                    prompt=final_prompt,
                    session_id=st.session_state.session_id,
                    enable_trace=True,
                )

            completion_text = response.get("completion", "No response from agent")
            stored_response = {"completion": completion_text}
            if isinstance(response, dict) and "trace" in response:
                stored_response["trace"] = response["trace"]

            st.session_state.messages.append({"role": "assistant", "content": stored_response})
            st.success("Response received from the agent.")

with right_col:
    st.markdown("### Interaction summary")
    st.metric("Agent", selected_agent["name"], help="Currently routing all requests to the Create Loan agent")
    st.metric("Messages exchanged", len(st.session_state.messages))
    if st.session_state.recent_documents:
        st.markdown("#### Latest attachments")
        st.markdown(document_badges(st.session_state.recent_documents), unsafe_allow_html=True)
    else:
        st.info("No documents uploaded in this session yet.")
