import boto3
import os
import json
import streamlit as st
from dotenv import load_dotenv
import base64
import time
import random
import re

# Load environment variables
load_dotenv()

def get_bedrock_client(service_name="bedrock-runtime"):
    """
    Initialize and return a Bedrock client.
    
    Args:
        service_name (str): The AWS service name to connect to
                           ("bedrock-runtime" or "bedrock-agent-runtime")
    
    Returns:
        boto3.client: The initialized Bedrock client
    """
    try:
        session = boto3.Session(
            region_name=os.getenv("AWS_REGION", "us-east-1")
        )
        client = session.client(service_name=service_name)
        return client
    except Exception as e:
        st.error(f"Error initializing {service_name} client: {str(e)}")
        return None

def get_secret():
    """
    Retrieve agent configuration from AWS Secrets Manager.
    
    Returns:
        dict: The secret containing agent configurations
    """
    secret_name = os.getenv("AWS_SECRET_NAME")
    region_name = os.getenv("AWS_REGION", "us-east-1")
    
    if not secret_name:
        return None
    
    try:
        # Create a Secrets Manager client
        session = boto3.session.Session()
        client = session.client(
            service_name='secretsmanager',
            region_name=region_name
        )
        
        # Get the secret value
        response = client.get_secret_value(SecretId=secret_name)
        
        # Decode the secret if it's binary
        if 'SecretString' in response:
            secret = response['SecretString']
            secret_data = json.loads(secret)
            return secret_data
        else:
            decoded_binary_secret = base64.b64decode(response['SecretBinary'])
            secret_data = json.loads(decoded_binary_secret)
            return secret_data
            
    except Exception as e:
        print(f"Error retrieving secret: {str(e)}")
        return None

def _normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower()) if value else ""


def load_agent_config():
    """
    Load the Create Loan agent configuration from environment variables or AWS Secrets Manager.

    Returns:
        list: A single-entry list describing the Create Loan agent
    """
    preferred_names = {
        "createloan",
        "createloanagent",
        "createloancustomerassistant",
        "autoloanassistant",
    }

    env_agent_id = os.getenv("CREATE_LOAN_AGENT_ID")
    env_alias_id = os.getenv("CREATE_LOAN_AGENT_ALIAS")
    env_agent_name = os.getenv("CREATE_LOAN_AGENT_NAME", "Create Loan")

    if env_agent_id and env_alias_id:
        return [{"id": env_agent_id, "alias_id": env_alias_id, "name": env_agent_name}]

    secret = get_secret()
    candidate_agents = []

    def add_candidate(agent_id, alias_id, name):
        if agent_id and alias_id:
            candidate_agents.append(
                {
                    "id": agent_id,
                    "alias_id": alias_id,
                    "name": name or "Create Loan",
                }
            )

    if secret:
        if isinstance(secret.get("agents"), list):
            for agent in secret["agents"]:
                add_candidate(agent.get("id"), agent.get("alias_id"), agent.get("name"))

        for key, value in secret.items():
            if key.endswith("_id"):
                base = key[:-3]
                alias_key = f"{base}_alias"
                if alias_key in secret:
                    friendly_name = secret.get(f"{base}_name") or base.replace("_", " ").title()
                    add_candidate(value, secret[alias_key], friendly_name)

    for agent in candidate_agents:
        normalized_tokens = {
            _normalize(agent.get("name", "")),
            _normalize(agent.get("id", "")),
        }
        if preferred_names.intersection(normalized_tokens):
            agent["name"] = agent.get("name") or "Create Loan"
            return [agent]

    if candidate_agents:
        fallback = candidate_agents[0]
        fallback["name"] = fallback.get("name") or "Create Loan"
        return [fallback]

    return [
        {
            "id": env_agent_id or "create_loan_agent",
            "alias_id": env_alias_id or "TSTALIASID",
            "name": env_agent_name,
        }
    ]

def list_bedrock_agents():
    """
    List all available Bedrock agents in the account.
    
    Returns:
        list: List of agent information
    """
    try:
        client = boto3.client('bedrock-agent', region_name=os.getenv("AWS_REGION", "us-east-1"))
        response = client.list_agents()
        
        agents = []
        for agent in response.get('agents', []):
            # Get aliases for this agent
            alias_response = client.list_agent_aliases(
                agentId=agent['agentId']
            )
            
            agent_info = {
                'id': agent['agentId'],
                'name': agent['agentName'],
                'aliases': [{'id': alias['agentAliasId'], 'name': alias['agentAliasName']} 
                           for alias in alias_response.get('agentAliases', [])]
            }
            agents.append(agent_info)
            
        return agents
    except Exception as e:
        # Don't show error in UI since this is optional functionality
        # Just log to console for debugging
        print(f"Error listing agents: {str(e)}")
        return []

def invoke_bedrock_agent(agent_id, agent_alias_id, prompt, session_id=None, enable_trace=True):
    """
    Invoke a Bedrock agent with the given prompt.
    
    Args:
        agent_id (str): The ID of the Bedrock agent
        agent_alias_id (str): The alias ID of the Bedrock agent
        prompt (str): The user prompt to send to the agent
        session_id (str, optional): Session ID for conversation context
        enable_trace (bool, optional): Whether to enable trace information
    
    Returns:
        dict: Contains the agent's response and trace information if enabled
    """
    max_retries = 3
    retry_count = 0
    base_delay = 2  # Base delay in seconds
    
    client = get_bedrock_client("bedrock-agent-runtime")
    if not client:
        return {"completion": "Error: Could not initialize Bedrock client"}

    if not session_id:
        session_id = f"streamlit-session-{hash(prompt)}"
    
    while retry_count <= max_retries:
        try:
            with st.spinner("Waiting for agent response..."):
                invoke_params = {
                    "agentId": agent_id,
                    "agentAliasId": agent_alias_id,
                    "sessionId": session_id,
                    "inputText": prompt,
                }
                if enable_trace:
                    invoke_params["enableTrace"] = True

                print(f"DEBUG - Invoking agent with params: {json.dumps(invoke_params, default=str)}")
                response = client.invoke_agent(**invoke_params)

            completion_text = ""
            trace_events = []

            event_stream = response.get("completion")
            if event_stream:
                for event in event_stream:
                    event_keys = list(event.keys()) if isinstance(event, dict) else []
                    print(f"DEBUG - Event keys: {event_keys}")

                    chunk = event.get("chunk") if isinstance(event, dict) else None
                    if chunk and "bytes" in chunk:
                        completion_text += chunk["bytes"].decode("utf-8")

                    trace = event.get("trace") if isinstance(event, dict) else None
                    if trace:
                        trace_events.append(trace)
            else:
                completion_text = response.get("output", {}).get("text", "")

            result = {"completion": completion_text or "No response from agent"}
            if trace_events:
                result["trace"] = {"events": trace_events, "sessionId": response.get("sessionId")}

            print(f"DEBUG - Completed invocation with {len(trace_events)} trace events")
            return result

        except Exception as exc:
            should_retry = "throttlingexception" in str(exc).lower() and retry_count < max_retries
            print(f"DEBUG - Exception during agent invocation: {exc}")
            if should_retry:
                retry_count += 1
                delay = (base_delay * (2 ** retry_count)) + random.random()
                time.sleep(delay)
                continue

            error_msg = f"Error invoking agent: {exc}"
            st.error(error_msg)
            return {"completion": error_msg}

    return {"completion": "Error: Maximum retries exceeded due to rate limiting"}
