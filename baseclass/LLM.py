import json
import os
import sys
import threading
from copy import deepcopy
from pathlib import Path

from openai import AzureOpenAI, OpenAI

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def _load_dotenv():
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(_ROOT / ".env")


_load_dotenv()


def _env_flag(name, default=False):
    value = os.getenv(name)
    if value is None:
        return default
    return value.lower() in ("1", "true", "yes", "on")


def _default_model():
    return os.getenv("OPENAI_MODEL", "gpt-4o")


def _api_key():
    return os.getenv("ARK_API_KEY") or os.getenv("OPENAI_API_KEY")


_token_local = threading.local()


def _empty_token_ledger():
    return {
        "total_tokens": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "api_calls": 0,
    }


def _get_token_ledger():
    ledger = getattr(_token_local, "ledger", None)
    if ledger is None:
        ledger = _empty_token_ledger()
        _token_local.ledger = ledger
    return ledger


def reset_token_ledger():
    _token_local.ledger = _empty_token_ledger()


def get_token_ledger():
    return deepcopy(_get_token_ledger())


def _record_token_usage(usage):
    if not usage:
        return 0

    ledger = _get_token_ledger()
    prompt_tokens = getattr(usage, "prompt_tokens", 0) or 0
    completion_tokens = getattr(usage, "completion_tokens", 0) or 0
    total_tokens = getattr(usage, "total_tokens", 0) or (prompt_tokens + completion_tokens)

    ledger["api_calls"] += 1
    ledger["prompt_tokens"] += prompt_tokens
    ledger["completion_tokens"] += completion_tokens
    ledger["total_tokens"] += total_tokens
    return total_tokens


class LLM():
    def __init__(self, system_prompt="You are a helpful assistant", use_azure=None):
        if use_azure is None:
            use_azure = _env_flag("USE_AZURE", False)

        self.use_azure = use_azure
        self.default_model = _default_model()

        if self.use_azure:
            self.client = AzureOpenAI(
                api_key=os.getenv("AZURE_OPENAI_API_KEY"),
                azure_endpoint=os.getenv("AZURE_OPENAI_API_BASE"),
                api_version=os.getenv("API_VERSION"),
            )
        else:
            client_kwargs = {"api_key": _api_key()}
            base_url = os.getenv("OPENAI_API_BASE")
            if base_url:
                client_kwargs["base_url"] = base_url
            self.client = OpenAI(**client_kwargs)

        self.messages = [{"role": "system", "content": system_prompt}]
        self.system_prompt = system_prompt
        self.token_cost = 0

    def chat(self, message, temperature=0.2, model=None):
        model = model or self.default_model
        self.messages.append({"role": "user", "content": message})

        try:
            response = self.client.chat.completions.create(
                model=model,
                messages=self.messages,
                temperature=temperature,
            )
        except Exception as e:
            print(self.messages[-1])
            print(e)
            response = self.client.chat.completions.create(
                model=model,
                messages=self.messages,
                temperature=temperature,
            )

        rsp = response.choices[0].message.content
        self.messages.append({"role": "assistant", "content": rsp})
        if response.usage:
            self.token_cost += _record_token_usage(response.usage)
        return rsp

    def add_message(self, message):
        self.messages.append({"role": "user", "content": message})

    def add_tool_message(self, message):
        self.messages.append({"role": "user", "content": "[INFO] This is a tool message:\n" + message})

    def get_whole_message(self):
        return self.messages

    def get_token_cost(self):
        return self.token_cost

    def recount_token(self):
        self.token_cost = 0
