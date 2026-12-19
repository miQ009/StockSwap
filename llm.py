"""One small AI interface for StockSwap that works with Claude, Gemini or OpenAI keys.

Put any one key in `.streamlit/secrets.toml` (or Streamlit Cloud -> Settings -> Secrets):

    AI_API_KEY = "..."

The provider is worked out from the key itself:

    sk-ant-...          Anthropic Claude   -> claude-haiku-5-5 (Claude's lowest-cost model)
    AIza... or AQ....   Google Gemini      -> gemini-flash-lite-latest (free tier friendly)
    sk-...              OpenAI             -> the newest "nano" / "mini" model on the account

The model is chosen here, never in the UI. Optional backend-only overrides: `AI_MODEL`, and
`AI_BASE_URL` for any other OpenAI-compatible service (Groq, OpenRouter, a local server...).
Provider-named secrets (GEMINI_API_KEY, ANTHROPIC_API_KEY, OPENAI_API_KEY) also work.

Two entry points:
    generate_json(system, prompt, schema) -> dict           one call, JSON matching schema
    run_agent(system, history, tools, on_step) -> str       tool-calling loop, returns final text
Both raise AIError with a message that is safe to show; callers fall back to rules.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

KEY_NAMES = ("AI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY")
NAME_HINT = {"GEMINI_API_KEY": "gemini", "GOOGLE_API_KEY": "gemini",
             "ANTHROPIC_API_KEY": "anthropic", "OPENAI_API_KEY": "openai"}
PROVIDER_LABEL = {"anthropic": "Claude", "gemini": "Gemini", "openai": "OpenAI", "compatible": "AI"}

CLAUDE_MODEL = "claude-haiku-5-5"
GEMINI_MODELS = ["gemini-flash-lite-latest"]  # more are found from the account's model list if needed
GEMINI_API_VERSION = "v1beta"                  # the "-latest" aliases live here
MAX_TOKENS = 8000
DEFAULT_MAX_TURNS = 8


class AIError(Exception):
    """Something went wrong talking to the AI service. The message is safe to show to users."""


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict  # JSON schema of the arguments (type: object)
    run: Callable[[dict], Any]
    label: Callable[[dict], str] | None = None  # short progress text for the UI

    def step_text(self, args: dict) -> str:
        try:
            return self.label(args) if self.label else self.name.replace("_", " ").capitalize()
        except Exception:
            return self.name


@dataclass
class Config:
    provider: str
    key: str
    model: str | None = None
    base_url: str | None = None
    calls: int = field(default=0)  # model requests made in the current run (for logs/tests)


# ---------- configuration ----------
def _read_secret(name: str):
    """A value from .streamlit/secrets.toml (or Streamlit Cloud secrets), else None."""
    try:
        import streamlit as st

        return st.secrets.get(name)
    except Exception:  # no secrets file, or not running under Streamlit
        return None


def _secret(name: str) -> str | None:
    value = _read_secret(name) or os.environ.get(name)
    return str(value).strip() if value else None


def detect_provider(key: str, hint: str | None = None) -> str | None:
    key = (key or "").strip()
    if key.startswith("sk-ant-"):
        return "anthropic"
    if key.startswith(("AIza", "AQ.")):
        return "gemini"
    if key.startswith("sk-"):
        return "openai"
    return hint


def get_config() -> Config | None:
    """The configured provider, or None when no usable key is set."""
    key, hint = None, None
    for name in KEY_NAMES:
        key = _secret(name)
        if key:
            hint = NAME_HINT.get(name)
            break
    if not key:  # older secrets layout: [anthropic] api_key = "..."
        section = _read_secret("anthropic")
        key = str(section.get("api_key") or "").strip() if hasattr(section, "get") else None
        hint = "anthropic"
    if not key or key.startswith("replace-with"):
        return None
    base_url = _secret("AI_BASE_URL")
    provider = "compatible" if base_url else detect_provider(key, hint)
    if provider is None:
        return None
    return Config(provider=provider, key=key, model=_secret("AI_MODEL"), base_url=base_url)


def status() -> dict:
    """For the UI: whether AI is on and which service it uses (never the model)."""
    cfg = get_config()
    if cfg is None:
        return {"ready": False, "provider": None}
    return {"ready": True, "provider": PROVIDER_LABEL[cfg.provider]}


def _require_config() -> Config:
    cfg = get_config()
    if cfg is None:
        raise AIError("No AI key is set up.")
    if cfg.provider == "compatible" and not cfg.model:
        raise AIError("AI_BASE_URL is set, so AI_MODEL must be set too.")
    return cfg


# ---------- tools ----------
def _run_tool(tools: dict[str, Tool], name: str, args: dict, on_step) -> tuple[str, bool]:
    """Run one tool. Returns (JSON text, is_error). Errors go back to the model so it can fix them."""
    tool = tools.get(name)
    if tool is None:
        return json.dumps({"error": f"Unknown tool {name}."}), True
    if on_step:
        on_step(tool.step_text(args or {}))
    try:
        return json.dumps(tool.run(args or {}), default=str), False
    except (ValueError, PermissionError, KeyError, TypeError) as exc:
        return json.dumps({"error": str(exc)}), True


# ---------- public API ----------
def generate_json(system: str, prompt: str, schema: dict) -> dict:
    cfg = _require_config()
    if cfg.provider == "anthropic":
        text = _claude_json(cfg, system, prompt, schema)
    elif cfg.provider == "gemini":
        text = _gemini_json(cfg, system, prompt, schema)
    else:
        text = _openai_json(cfg, system, prompt, schema)
    try:
        data = json.loads(_strip_fences(text))
    except json.JSONDecodeError as exc:
        raise AIError("The AI reply was not valid JSON.") from exc
    if not isinstance(data, dict):
        raise AIError("The AI reply was not a JSON object.")
    return data


def run_agent(system: str, history: list[dict], tools: list[Tool],
              on_step: Callable[[str], None] | None = None, max_turns: int = DEFAULT_MAX_TURNS) -> str:
    """Let the model call tools until it answers. history = [{"role": "user"|"assistant", "content": str}]."""
    cfg = _require_config()
    by_name = {t.name: t for t in tools}
    runner = {"anthropic": _claude_agent, "gemini": _gemini_agent}.get(cfg.provider, _openai_agent)
    return runner(cfg, system, history, by_name, on_step, max_turns)


def _strip_fences(text: str) -> str:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    return re.sub(r"\s*```$", "", text)


STOPPED = "I stopped after several steps. Here is what I have so far."


# ---------- Anthropic Claude ----------
def _claude_client(cfg: Config):
    try:
        import anthropic
    except ImportError as exc:
        raise AIError("The anthropic package is not installed.") from exc
    return anthropic, anthropic.Anthropic(api_key=cfg.key)


def _claude_create(anthropic, client, cfg: Config, **kwargs):
    cfg.calls += 1
    try:
        response = client.messages.create(model=cfg.model or CLAUDE_MODEL, max_tokens=MAX_TOKENS, **kwargs)
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
        raise AIError("The Claude API key was rejected.") from exc
    except anthropic.NotFoundError as exc:
        raise AIError("The Claude model is not available for this key.") from exc
    except anthropic.RateLimitError as exc:
        raise AIError("The AI service is busy or out of free quota. Try again in a minute.") from exc
    except anthropic.APIStatusError as exc:
        raise AIError(f"The Claude API returned an error ({exc.status_code}).") from exc
    except anthropic.APIConnectionError as exc:
        raise AIError("Could not reach the Claude API. Check the internet connection.") from exc
    if response.stop_reason == "refusal":
        raise AIError("The AI declined this request.")
    return response


def _claude_json(cfg, system, prompt, schema) -> str:
    anthropic, client = _claude_client(cfg)
    response = _claude_create(
        anthropic, client, cfg, system=system,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": _strict(schema)}},
    )
    return next((b.text for b in response.content if b.type == "text"), "")


def _claude_agent(cfg, system, history, tools, on_step, max_turns) -> str:
    anthropic, client = _claude_client(cfg)
    specs = [{"name": t.name, "description": t.description, "input_schema": t.parameters} for t in tools.values()]
    messages: list[dict] = [{"role": m["role"], "content": m["content"]} for m in history]
    for _ in range(max_turns):
        response = _claude_create(anthropic, client, cfg, system=system, tools=specs, messages=messages,
                                  output_config={"effort": "low"})
        # Keep the full content (thinking blocks included): the API needs it on the next request.
        messages.append({"role": "assistant", "content": response.content})
        uses = [b for b in response.content if b.type == "tool_use"]
        if not uses:
            return "".join(b.text for b in response.content if b.type == "text").strip()
        results = []
        for block in uses:  # all results go back in one user message
            output, is_error = _run_tool(tools, block.name, dict(block.input or {}), on_step)
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": output, "is_error": is_error})
        messages.append({"role": "user", "content": results})
    return STOPPED


def _strict(schema: dict) -> dict:
    """Structured outputs need additionalProperties: false and every property required."""
    if schema.get("type") != "object":
        return schema
    props = {k: _strict(v) for k, v in schema.get("properties", {}).items()}
    return {**schema, "properties": props, "required": list(props), "additionalProperties": False}


# ---------- Google Gemini ----------
_gemini_model_cache: dict[str, list[str]] = {}


def _gemini_client(cfg: Config):
    try:
        from google import genai
        from google.genai import errors, types
    except ImportError as exc:
        raise AIError("The google-genai package is not installed.") from exc
    client = genai.Client(api_key=cfg.key, http_options=types.HttpOptions(api_version=GEMINI_API_VERSION))
    return client, types, errors


def _gemini_fallback_models(client, cfg: Config) -> list[str]:
    """Cheap models to try when the default is busy or gone: the newest Flash-Lite versions."""
    if cfg.key in _gemini_model_cache:
        return _gemini_model_cache[cfg.key]
    try:
        names = [m.name.removeprefix("models/") for m in client.models.list()
                 if "generateContent" in (m.supported_actions or [])]
    except Exception:
        names = []

    def version(name: str) -> float:
        match = re.fullmatch(r"gemini-(\d+(?:\.\d+)?)-flash-lite", name)
        return float(match.group(1)) if match else -1.0

    lite = sorted((n for n in names if version(n) > 0), key=version, reverse=True)
    extra = [n for n in lite[:2] if n not in GEMINI_MODELS]
    if "gemini-flash-latest" in names:
        extra.append("gemini-flash-latest")
    _gemini_model_cache[cfg.key] = extra
    return extra


def _network_errors() -> tuple:
    try:
        import httpx

        return (httpx.HTTPError, OSError)
    except ImportError:
        return (OSError,)


def _gemini_generate(client, errors, cfg: Config, contents, config, state: dict):
    """One request. Only the first request of a run may move to another model when the default
    is busy or missing; later ones stay on it (Gemini's tool-call signatures are tied to the model)."""
    pinned = state.get("model") or cfg.model
    candidates = [pinned] if pinned else list(GEMINI_MODELS)
    i, retried, extended = 0, False, False
    while True:
        model = candidates[i]
        cfg.calls += 1
        try:
            response = client.models.generate_content(model=model, contents=contents, config=config)
        except errors.APIError as exc:
            code = getattr(exc, "code", None) or 0
            text = str(exc)
            if code in (401, 403) or "API_KEY_INVALID" in text or "API key not valid" in text:
                raise AIError("The Gemini API key was rejected.") from exc
            busy = code in (429, 500, 503, 504)
            if not (busy or code == 404):
                raise AIError(f"The Gemini API returned an error ({code}).") from exc
            if not pinned:
                if i == len(candidates) - 1 and not extended:
                    extended = True
                    candidates += [m for m in _gemini_fallback_models(client, cfg) if m not in candidates]
                if i < len(candidates) - 1:
                    i += 1
                    continue
            elif busy and not retried:
                retried = True
                time.sleep(2)
                continue
            if code == 429:
                raise AIError("The free Gemini quota is used up for now. Try again in a minute.") from exc
            if busy:
                raise AIError("Gemini is busy right now. Try again in a minute.") from exc
            raise AIError("The Gemini model is not available for this key.") from exc
        except _network_errors() as exc:
            raise AIError("Could not reach the Gemini API. Check the internet connection.") from exc
        state["model"] = model
        if not response.candidates or response.candidates[0].content is None:
            raise AIError("Gemini returned an empty reply. Try again.")
        return response


def _gemini_json(cfg, system, prompt, schema) -> str:
    client, types, errors = _gemini_client(cfg)
    config = types.GenerateContentConfig(system_instruction=system, response_mime_type="application/json",
                                         response_json_schema=schema)
    response = _gemini_generate(client, errors, cfg, prompt, config, {})
    return response.text or ""


def _gemini_agent(cfg, system, history, tools, on_step, max_turns) -> str:
    client, types, errors = _gemini_client(cfg)
    declarations = [types.FunctionDeclaration(name=t.name, description=t.description,
                                              parameters_json_schema=t.parameters) for t in tools.values()]
    config = types.GenerateContentConfig(
        system_instruction=system,
        tools=[types.Tool(function_declarations=declarations)],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    contents = [types.Content(role="user" if m["role"] == "user" else "model",
                              parts=[types.Part.from_text(text=m["content"])]) for m in history]
    state: dict = {}
    for _ in range(max_turns):
        response = _gemini_generate(client, errors, cfg, contents, config, state)
        calls = response.function_calls or []
        if not calls:
            return (response.text or "").strip()
        contents.append(response.candidates[0].content)  # keeps the tool-call signatures intact
        parts = []
        for call in calls:
            output, is_error = _run_tool(tools, call.name, dict(call.args or {}), on_step)
            payload = json.loads(output)
            parts.append(types.Part.from_function_response(
                name=call.name, id=call.id, response=payload if is_error else {"result": payload}))
        contents.append(types.Content(role="user", parts=parts))
    return STOPPED


# ---------- OpenAI (and OpenAI-compatible services) ----------
_openai_model_cache: dict[str, str] = {}


def _openai_client(cfg: Config):
    try:
        import openai
    except ImportError as exc:
        raise AIError("The openai package is not installed.") from exc
    return openai, openai.OpenAI(api_key=cfg.key, base_url=cfg.base_url)


def _openai_model(client, cfg: Config) -> str:
    """The account's lowest-cost current model: newest gpt-*-nano, else gpt-*-mini."""
    if cfg.model:
        return cfg.model
    if cfg.key not in _openai_model_cache:
        try:
            models = list(client.models.list())
        except Exception:
            models = []
        chosen = "gpt-4o-mini"
        for size in ("nano", "mini"):
            pattern = re.compile(rf"gpt-[\d.]+o?-{size}")
            matches = sorted((m for m in models if pattern.fullmatch(m.id)), key=lambda m: m.created, reverse=True)
            if matches:
                chosen = matches[0].id
                break
        _openai_model_cache[cfg.key] = chosen
    return _openai_model_cache[cfg.key]


def _openai_create(openai, client, cfg: Config, **kwargs):
    cfg.calls += 1
    label = PROVIDER_LABEL[cfg.provider]
    try:
        return client.chat.completions.create(model=_openai_model(client, cfg), **kwargs)
    except (openai.AuthenticationError, openai.PermissionDeniedError) as exc:
        raise AIError(f"The {label} API key was rejected.") from exc
    except openai.NotFoundError as exc:
        raise AIError(f"The {label} model is not available for this key.") from exc
    except openai.RateLimitError as exc:
        raise AIError("The AI service is busy or out of free quota. Try again in a minute.") from exc
    except openai.APIStatusError as exc:
        raise AIError(f"The {label} API returned an error ({exc.status_code}).") from exc
    except openai.APIConnectionError as exc:
        raise AIError(f"Could not reach the {label} API. Check the internet connection.") from exc


def _openai_json(cfg, system, prompt, schema) -> str:
    openai, client = _openai_client(cfg)
    response = _openai_create(
        openai, client, cfg,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        response_format={"type": "json_schema", "json_schema": {"name": "result", "schema": schema}},
    )
    return response.choices[0].message.content or ""


def _openai_agent(cfg, system, history, tools, on_step, max_turns) -> str:
    openai, client = _openai_client(cfg)
    specs = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                               "parameters": t.parameters}} for t in tools.values()]
    messages: list[dict] = [{"role": "system", "content": system}]
    messages += [{"role": m["role"], "content": m["content"]} for m in history]
    for _ in range(max_turns):
        message = _openai_create(openai, client, cfg, messages=messages, tools=specs).choices[0].message
        calls = message.tool_calls or []
        if not calls:
            return (message.content or "").strip()
        # model_dump keeps provider extras (e.g. Gemini's thought signature) on each tool call
        messages.append({"role": "assistant", "content": message.content,
                         "tool_calls": [c.model_dump(exclude_none=True) for c in calls]})
        for call in calls:
            try:
                args = json.loads(call.function.arguments or "{}")
            except json.JSONDecodeError:
                output = json.dumps({"error": "Arguments were not valid JSON."})
            else:
                output, _ = _run_tool(tools, call.function.name, args, on_step)
            messages.append({"role": "tool", "tool_call_id": call.id, "content": output})
    return STOPPED
