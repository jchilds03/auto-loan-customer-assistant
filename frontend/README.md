# Auto Loan Customer Assistant

A Streamlit front end that routes every interaction to the Amazon Bedrock agent `create_loan_agent`. The UI lets loan officers collect narrative input, drag-and-drop supporting documents (PDF and common image types), and review the agent's answers with observability traces.

## Features
- Guided request composer with multiline text input, document uploader (pdf/png/jpg/jpeg/bmp/gif/tiff/webp/heic, up to 15 MB per file), and a submit button.
- Single agent selector that stays on **Create Loan** so the experience matches downstream Bedrock routing.
- Conversation timeline powered by Streamlit chat elements, including badges showing which files were attached.
- Trace viewer that exposes the Bedrock agent orchestration rationale when tracing is enabled.

## Prerequisites
- Python 3.9 or newer.
- AWS credentials with permission to call Amazon Bedrock Agents and (optionally) AWS Secrets Manager.
- The Create Loan Bedrock agent (`create_loan_agent`) along with at least one published alias.

## Local setup
1. Navigate to this folder:
   ```bash
   cd /Users/jordanchilds/auto-loan-customer-assistant/frontend
   ```
2. (Optional) create a virtual environment:
   ```bash
   python -m venv .venv
   source .venv/bin/activate  # Windows: .venv\Scripts\activate
   ```
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

## Configuration
The app reads values from environment variables or a `.env` file (loaded automatically):

| Variable | Required | Purpose |
| --- | --- | --- |
| `AWS_REGION` | ✅ | AWS Region that hosts Bedrock and the secret (default `us-east-1`). |
| `AWS_SECRET_NAME` | ✅ (when using Secrets Manager) | Name of the secret that stores agent IDs/aliases. |
| `CREATE_LOAN_AGENT_ID` | ✅ (if you do **not** use a secret) | Explicit agent ID for `create_loan_agent`. |
| `CREATE_LOAN_AGENT_ALIAS` | ✅ (if you do **not** use a secret) | Alias ID that should be invoked. |
| `CREATE_LOAN_AGENT_NAME` | Optional | Display name in the UI (defaults to `Create Loan`). |

Secrets Manager can either store an `agents` array with objects shaped like `{"id": "...", "alias_id": "...", "name": "..."}` or flat keys such as `create_loan_agent_id` / `create_loan_agent_alias`. The loader automatically filters down to the Create Loan entry.

## Running the app
```bash
streamlit run app.py
```
Streamlit serves the UI at http://localhost:8501 by default. Use the sidebar to reset the session if you need a fresh conversation.

## Docker (optional)
Build and run via Docker to keep dependencies isolated:
```bash
docker build -t auto-loan-customer-assistant .
docker run --rm -p 8501:8501 \
  -e AWS_REGION=us-east-1 \
  -e CREATE_LOAN_AGENT_ID=your-agent-id \
  -e CREATE_LOAN_AGENT_ALIAS=your-alias-id \
  auto-loan-customer-assistant
```

## Document handling
Uploaded documents stay in memory for the current session only. The first ~4 KB of each file is base64 encoded and appended to the agent prompt so you can prototype the experience. For production-grade flows, route the raw files through an object store or knowledge base and reference them from the agent.
