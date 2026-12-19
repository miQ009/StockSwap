"""The AI layer without any network: key detection, config, and the tool loops with fake clients."""
import json
import os
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import llm


def fake_secrets(values: dict):
    """Patch secrets.toml and the environment so only `values` exist (no real key leaks into tests)."""
    env = {k: v for k, v in os.environ.items() if k not in llm.KEY_NAMES + ("AI_MODEL", "AI_BASE_URL")}
    return (mock.patch.object(llm, "_read_secret", side_effect=values.get),
            mock.patch.dict(os.environ, env, clear=True))


class ConfigTests(unittest.TestCase):
    def config(self, values: dict):
        secrets, environ = fake_secrets(values)
        with secrets, environ:
            return llm.get_config(), llm.status()

    def test_provider_is_detected_from_the_key(self):
        self.assertEqual(llm.detect_provider("sk-ant-api03-abc"), "anthropic")
        self.assertEqual(llm.detect_provider("AIzaSyAbc"), "gemini")
        self.assertEqual(llm.detect_provider("AQ.Ab8Rxyz"), "gemini")
        self.assertEqual(llm.detect_provider("sk-proj-abc"), "openai")
        self.assertIsNone(llm.detect_provider("something-else"))
        self.assertEqual(llm.detect_provider("something-else", "openai"), "openai")

    def test_any_key_name_works(self):
        cfg, status = self.config({"AI_API_KEY": "AQ.test"})
        self.assertEqual((cfg.provider, status), ("gemini", {"ready": True, "provider": "Gemini"}))
        cfg, _ = self.config({"OPENAI_API_KEY": "sk-test"})
        self.assertEqual(cfg.provider, "openai")
        # A key that does not reveal its provider uses the secret's name as the hint
        cfg, _ = self.config({"ANTHROPIC_API_KEY": "plain-key"})
        self.assertEqual(cfg.provider, "anthropic")
        # The older [anthropic] section
        cfg, _ = self.config({"anthropic": {"api_key": "sk-ant-old"}})
        self.assertEqual(cfg.provider, "anthropic")

    def test_no_key_or_placeholder_means_rules(self):
        for values in ({}, {"AI_API_KEY": "replace-with-your-api-key"}, {"AI_API_KEY": "unknown-format"}):
            cfg, status = self.config(values)
            self.assertIsNone(cfg)
            self.assertEqual(status, {"ready": False, "provider": None})
        secrets, environ = fake_secrets({})
        with secrets, environ, self.assertRaises(llm.AIError):
            llm.generate_json("s", "p", {"type": "object"})

    def test_status_never_names_the_model(self):
        _, status = self.config({"AI_API_KEY": "AQ.test", "AI_MODEL": "gemini-x"})
        self.assertEqual(set(status), {"ready", "provider"})

    def test_compatible_service_needs_a_model(self):
        secrets, environ = fake_secrets({"AI_API_KEY": "abc", "AI_BASE_URL": "http://localhost:1234/v1"})
        with secrets, environ:
            self.assertEqual(llm.get_config().provider, "compatible")
            with self.assertRaises(llm.AIError):
                llm._require_config()

    def test_strict_schema_and_fences(self):
        strict = llm._strict({"type": "object", "properties": {
            "a": {"type": "string"},
            "b": {"type": "object", "properties": {"c": {"type": "integer"}}}}, "required": ["a"]})
        self.assertEqual(strict["required"], ["a", "b"])
        self.assertFalse(strict["additionalProperties"])
        self.assertEqual(strict["properties"]["b"]["required"], ["c"])
        self.assertEqual(llm._strip_fences('```json\n{"x": 1}\n```'), '{"x": 1}')


# ---------- fake SDK clients ----------
class FakeError(Exception):
    status_code = 500


FAKE_SDK = NS(AuthenticationError=FakeError, PermissionDeniedError=FakeError, NotFoundError=FakeError,
              RateLimitError=FakeError, APIStatusError=FakeError, APIConnectionError=FakeError)


class ScriptedClaude:
    """Answers messages.create with prepared responses and records each request."""

    def __init__(self, responses):
        self.responses, self.requests = list(responses), []
        self.messages = NS(create=self.create)

    def create(self, **kwargs):
        # Copy the messages: the loop keeps appending to the same list.
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.responses.pop(0)


def claude_response(*blocks, stop="end_turn"):
    return NS(content=list(blocks), stop_reason=stop)


class ToolLoopTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.tool = llm.Tool("lookup", "Look something up", {"type": "object", "properties": {}},
                             lambda args: self.calls.append(args) or {"found": 3},
                             label=lambda a: f"Looking up {a.get('q')}")

    def test_claude_loop_runs_tools_and_returns_text(self):
        fake = ScriptedClaude([
            claude_response(NS(type="thinking", thinking=""),
                            NS(type="tool_use", id="tu_1", name="lookup", input={"q": "juice"}),
                            NS(type="tool_use", id="tu_2", name="missing", input={}), stop="tool_use"),
            claude_response(NS(type="text", text="Found 3 listings.")),
        ])
        steps = []
        cfg = llm.Config(provider="anthropic", key="sk-ant-test")
        with mock.patch.object(llm, "_require_config", return_value=cfg), \
                mock.patch.object(llm, "_claude_client", return_value=(FAKE_SDK, fake)):
            text = llm.run_agent("system", [{"role": "user", "content": "find juice"}], [self.tool], steps.append)

        self.assertEqual(text, "Found 3 listings.")
        self.assertEqual(self.calls, [{"q": "juice"}])
        self.assertEqual(steps, ["Looking up juice"])
        self.assertEqual(cfg.calls, 2)
        first, second = fake.requests
        self.assertEqual(first["model"], llm.CLAUDE_MODEL)
        self.assertEqual(first["output_config"], {"effort": "low"})
        # Full assistant content (thinking included) goes back, then every result in ONE user message
        self.assertEqual(len(second["messages"][1]["content"]), 3)
        results = second["messages"][2]["content"]
        self.assertEqual([r["tool_use_id"] for r in results], ["tu_1", "tu_2"])
        self.assertEqual([r["is_error"] for r in results], [False, True])
        self.assertEqual(json.loads(results[0]["content"]), {"found": 3})

    def test_claude_refusal_is_an_ai_error(self):
        fake = ScriptedClaude([claude_response(stop="refusal")])
        cfg = llm.Config(provider="anthropic", key="sk-ant-test")
        with mock.patch.object(llm, "_require_config", return_value=cfg), \
                mock.patch.object(llm, "_claude_client", return_value=(FAKE_SDK, fake)), \
                self.assertRaises(llm.AIError):
            llm.run_agent("system", [{"role": "user", "content": "hi"}], [self.tool])

    def test_openai_loop_sends_tool_results(self):
        call = NS(id="call_1", function=NS(name="lookup", arguments='{"q": "oil"}'),
                  model_dump=lambda **_: {"id": "call_1", "type": "function"})
        replies = [NS(content=None, tool_calls=[call]), NS(content="Done.", tool_calls=None)]
        requests = []

        def create(**kwargs):
            requests.append(list(kwargs["messages"]))
            return NS(choices=[NS(message=replies.pop(0))])

        client = NS(chat=NS(completions=NS(create=create)))
        cfg = llm.Config(provider="openai", key="sk-test", model="gpt-test-nano")
        with mock.patch.object(llm, "_require_config", return_value=cfg), \
                mock.patch.object(llm, "_openai_client", return_value=(FAKE_SDK, client)):
            text = llm.run_agent("system", [{"role": "user", "content": "find oil"}], [self.tool])

        self.assertEqual(text, "Done.")
        self.assertEqual(self.calls, [{"q": "oil"}])
        tool_message = requests[1][-1]
        self.assertEqual((tool_message["role"], tool_message["tool_call_id"]), ("tool", "call_1"))

    def test_loop_stops_after_max_turns(self):
        endless = [claude_response(NS(type="tool_use", id=f"t{i}", name="lookup", input={}), stop="tool_use")
                   for i in range(3)]
        cfg = llm.Config(provider="anthropic", key="sk-ant-test")
        with mock.patch.object(llm, "_require_config", return_value=cfg), \
                mock.patch.object(llm, "_claude_client", return_value=(FAKE_SDK, ScriptedClaude(endless))):
            text = llm.run_agent("system", [{"role": "user", "content": "go"}], [self.tool], max_turns=3)
        self.assertEqual(text, llm.STOPPED)


if __name__ == "__main__":
    unittest.main()
