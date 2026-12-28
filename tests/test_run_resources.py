"""Local, synthetic calls only. No desktop, gateway, or personal configuration."""

import asyncio
import json
from unittest.mock import MagicMock

import httpx
import pytest

from freefall import cli
from freefall.act.quartz import DryRunBackend
from freefall.audio import stt
from freefall.config import Config
from freefall.decide.base import risk
from freefall.decide.structured import StructuredDecider
from freefall.providers import _http
from freefall.providers.base import Message, ProviderError
from freefall.providers.openai_compatible import OpenAICompatibleProvider
from freefall.usage import current_run, record_run, track_request
from test_voice_local import _fake_capture


def test_limit_is_live_only_and_a_specific_count_wins():
    assert Config().cli_turns(True) == 10
    cfg = Config(unlimited_live_turns=True)
    assert cfg.cli_turns(True) is None
    assert cfg.cli_turns(False) == 6
    assert cfg.turns_for("drive") == 10
    cfg.max_turns = 3
    assert cfg.cli_turns(True) == 3


def test_concurrent_decision_and_planner_are_recorded_separately(monkeypatch, tmp_path):
    async def send(req):
        body = json.loads(req.content)
        deciding = len(body["messages"]) == 2
        await asyncio.sleep(0)
        answer = '{"answers":[{"name":"risk","type":"score","score":0}]}' if deciding else "private answer"
        usage = {"prompt_tokens": 11 if deciding else 17, "completion_tokens": 2, "cost": 0.01, "currency": "USD"}
        chunk = {"choices": [{"delta": {"content": answer}}], "usage": usage}
        data = f"data: {json.dumps(chunk)}\n\ndata: {json.dumps({'usage':usage})}\n\ndata: [DONE]\n\n"
        return httpx.Response(200, text=data)

    async def both():
        p = OpenAICompatibleProvider("same", "private key", "https://test.invalid")
        decider = StructuredDecider(p)

        async def plan():
            return [s async for s in p.stream([Message("user", "private prompt")])]

        async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
            monkeypatch.setattr(_http, "client", lambda _: client)
            await asyncio.gather(plan(), decider.decide([risk()], text="private decision"))

    with record_run(True) as report:
        report.log_path = tmp_path / "a.jsonl"
        asyncio.run(both())
    assert current_run.get() is None
    text = (tmp_path / "a.resources.json").read_text(encoding="utf-8")
    assert "private" not in text and "test.invalid" not in text
    data = json.loads(text)
    assert data["gateway"]["reported_total_tokens"] == 32
    assert data["gateway"]["reported_cost_by_currency"] == {"USD": "0.02"}
    assert {r["role"]: r["reported_input_tokens"] for r in data["by_model"]} == {"planner": 17, "decider": 11}
    assert {r["decision"] for r in data["requests"]} == {None, "risk"}


def test_partial_and_failed_calls_are_not_free(monkeypatch, tmp_path):
    async def run():
        results = iter([
            httpx.Response(429, text="busy"),
            httpx.Response(200, text='data: {"choices":[{"delta":{"content":"x"}}],"usage":{"prompt_tokens":7}}\n\n'),
            httpx.Response(200, text='data: {"usage":{"prompt_tokens":3,"completion_tokens":0,"cost":0}}\n\n'),
        ])
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: next(results))) as client:
            monkeypatch.setattr(_http, "client", lambda _: client)
            p = OpenAICompatibleProvider("test", None, "https://test.invalid")
            with pytest.raises(ProviderError):
                await anext(p.stream([]))
            stream = p.stream([])
            assert await anext(stream) == "x"
            await stream.aclose()
            assert [chunk async for chunk in p.stream([])] == []

    with record_run(True) as report:
        report.log_path = tmp_path / "b.jsonl"
        asyncio.run(run())
    usage = json.loads((tmp_path / "b.resources.json").read_text())["gateway"]
    assert usage["requests"] == 3 and usage["missing_token_counts"] == 2
    assert usage["by_status"] == {"failed": 1, "interrupted": 1, "completed": 1}
    assert usage["reported_input_tokens"] == 10 and usage["reported_output_tokens"] == 0
    assert usage["missing_costs"] == 2


def test_keyboard_interrupt_saves_partial_report(tmp_path):
    with pytest.raises(KeyboardInterrupt), record_run(True) as report:
        report.log_path = tmp_path / "c.jsonl"
        with track_request("test"):
            raise KeyboardInterrupt
    data = json.loads((tmp_path / "c.resources.json").read_text())
    assert data["status"] == "interrupted"
    assert data["gateway"]["reported_total_tokens"] is None
    assert data["gateway"]["by_status"] == {"interrupted": 1}


def test_audio_usage_without_storing_transcript(monkeypatch, tmp_path):
    async def run():
        reply = {"text": "private words", "usage": {"input_tokens": 4, "output_tokens": 5}}
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=reply))) as client:
            monkeypatch.setattr(stt, "client", lambda _: client)
            model = stt.OpenAITranscription("test", "secret", "https://test.invalid")
            assert await model.transcribe(bytes(32000), 16000) == "private words"

    with record_run(True) as report:
        report.log_path = tmp_path / "audio.jsonl"
        asyncio.run(run())
    text = (tmp_path / "audio.resources.json").read_text()
    assert "private words" not in text and "secret" not in text
    usage = json.loads(text)["gateway"]
    assert usage["audio_seconds_sent"] == 1 and usage["reported_total_tokens"] == 9


@pytest.mark.parametrize("enabled", [True, False])
def test_cli_resource_file_follows_session_log(monkeypatch, tmp_path, enabled):
    _fake_capture(monkeypatch)
    cfg = Config(
        provider="fake:demo", decider="local", data_dir=str(tmp_path), runs_dir=str(tmp_path),
        unlimited_live_turns=True, resource_report=enabled,
    )
    monkeypatch.setattr(cli, "load_config", lambda *_: cfg)
    assert cli.main(["run", "--text", "private task", "--no-tap"]) == 0
    log, = tmp_path.glob("*.jsonl")
    report = log.with_suffix(".resources.json")
    assert report.exists() == enabled
    if enabled:
        text = report.read_text(encoding="utf-8")
        assert "private task" not in text
        data = json.loads(text)
        assert data["turn_limit"] == 6 and data["turns"] >= 1
        assert data["gateway"]["requests"] == 0
        assert data["elapsed_s"] > 0 and data["process_cpu_s"] >= 0
        assert data["capture"]["grabs"] >= 1


def test_live_profile_twelve_turns_with_simulated_screen_and_gateway(monkeypatch, tmp_path):
    _fake_capture(monkeypatch)
    recorder = DryRunBackend()
    monkeypatch.setattr("freefall.act.backend.make_input_backend", lambda _: recorder)
    monkeypatch.setattr("freefall.act.focus.make_front_app", lambda: None)
    monkeypatch.setattr("freefall.safety.acting.lock_path", lambda: tmp_path / "mock.lock")
    monitor = MagicMock(error=None)
    monitor.start.return_value = monitor
    monitor.idle_for.return_value = 10
    monkeypatch.setattr("freefall.act.interrupt.UserInputMonitor", lambda *a, **k: monitor)
    cfg = Config(
        provider="openai-compatible:planner",
        decider="structured:openai-compatible:judge",
        data_dir=str(tmp_path),
        runs_dir=str(tmp_path),
        resource_report=True,
        unlimited_live_turns=True,
    )
    monkeypatch.setattr(cli, "load_config", lambda *_: cfg)
    planner_turns = 0

    def respond(req):
        nonlocal planner_turns
        data = json.loads(req.content)
        assert data["stream_options"]["include_usage"]
        if data["model"] == "planner":
            planner_turns += 1
            line = f'note "turn {planner_turns}"' if planner_turns <= 11 else 'done "ok"'
        else:
            line = '{"answers":[{"name":"step_done","type":"predicate","probability":1}]}'
        event = {"choices": [{"delta": {"content": line + "\n"}}]}
        body = "data: " + json.dumps(event) + '\n\ndata: {"usage":{"prompt_tokens":9,"completion_tokens":1}}\n\n'
        return httpx.Response(200, text=body + "data: [DONE]\n\n")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as fake_client:
            monkeypatch.setattr(_http, "client", lambda _: fake_client)
            args = cli.build_parser().parse_args(["run", "--live", "--text", "test only"])
            with record_run(cfg.resource_report):
                return await cli._run_async(args, cfg)

    assert asyncio.run(run()) == 0
    assert not recorder.posted
    path, = tmp_path.glob("*.resources.json")
    data = json.loads(path.read_text())
    assert data["status"] == "done" and data["turns"] == 12
    assert data["turn_limit"] is None and data["time_limit_s"] == 120
    assert data["gateway"]["requests"] == 13
    assert data["gateway"]["reported_total_tokens"] == 130
    assert {r["role"]: r["requests"] for r in data["by_model"]} == {"planner": 12, "decider": 1}
