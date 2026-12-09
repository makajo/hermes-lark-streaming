"""v2.0.36 — 页脚用量字段（tokens/context/cache/api_calls）数据通道。

覆盖：
1. ``composer.usage``：入站基线差分（本回合真实用量）、absent 基线（新 agent）、
   agent 被换回退 ``_last_turn_usage``、无 agent / 取数异常返回空、上下文钳制。
2. 渲染层：两行页脚配置（含 show_label）产出 README 同款行
   ``↑ 276.2K ↓ 112 · 上下文 138.2K/1.0M (13%) · 缓存 140.3K/276.2K (50%)``。
3. 定稿链路：``_seal_footer(usage=...)`` 把用量并入页脚数据（duration/model 不被覆盖）。
4. composer：``usage_resolver`` 注入/异常/未注入三种语义。
"""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from hermes_lark_streaming.composer.usage import (
    resolve_footer_usage,
    resident_agent,
    snapshot,
    take_baseline,
)


class FakeAgent:
    """agent 计数器子集（字段名/语义对齐 agent/agent_init.py + turn_usage.py）。"""

    def __init__(
        self,
        *,
        prompt: int = 0,
        output: int = 0,
        cache_read: int = 0,
        cache_write: int = 0,
        reasoning: int = 0,
        api_calls: int = 0,
        last_prompt: int = 0,
        context_length: int = 0,
        last_turn_usage: dict | None = None,
    ) -> None:
        self.session_prompt_tokens = prompt
        self.session_input_tokens = max(0, prompt - cache_read - cache_write)
        self.session_output_tokens = output
        self.session_cache_read_tokens = cache_read
        self.session_cache_write_tokens = cache_write
        self.session_reasoning_tokens = reasoning
        self.session_api_calls = api_calls
        self.context_compressor = SimpleNamespace(
            last_prompt_tokens=last_prompt, context_length=context_length,
        )
        self._last_turn_usage = last_turn_usage


class FakeRunner:
    def __init__(self, agent):
        self.agent = agent

    def _resident_agent_for(self, session_key):
        return self.agent


class _BoomRunner:
    def _resident_agent_for(self, session_key):
        raise RuntimeError("gateway internals unavailable")


# ── 1. 数据通道 ──────────────────────────────────────────────────────────


class TestResolveFooterUsage:
    def test_baseline_delta_is_per_turn(self) -> None:
        agent = FakeAgent(
            prompt=100_300, output=12, cache_read=50_000, reasoning=0, api_calls=1,
            last_prompt=100_300, context_length=1_000_000,
        )
        baseline = take_baseline(agent)
        # 本回合再跑 2 次 API 调用（含 cache read）
        agent.session_prompt_tokens = 376_200
        agent.session_output_tokens = 112
        agent.session_cache_read_tokens = 140_300
        agent.session_reasoning_tokens = 0
        agent.session_api_calls = 3
        agent.context_compressor.last_prompt_tokens = 138_200

        data = resolve_footer_usage(FakeRunner(agent), "feishu:sk:1", baseline)

        assert data["input_tokens"] == 376_200 - 100_300
        assert data["output_tokens"] == 100
        assert data["cache_read_tokens"] == 140_300 - 50_000
        assert data["api_calls"] == 2
        assert data["context_used"] == 138_200
        assert data["context_max"] == 1_000_000

    def test_absent_baseline_counts_cumulative(self) -> None:
        """入站时无 agent（本回合新建）→ 累计值即本回合用量."""
        agent = FakeAgent(
            prompt=5_000, output=90, cache_read=2_000, api_calls=2,
            last_prompt=5_000, context_length=262_144,
        )
        data = resolve_footer_usage(FakeRunner(agent), "feishu:sk:2", take_baseline(None))

        assert data["input_tokens"] == 5_000
        assert data["output_tokens"] == 90
        assert data["cache_read_tokens"] == 2_000
        assert data["api_calls"] == 2

    def test_swapped_agent_uses_cumulative(self) -> None:
        """agent 被换（缓存淘汰/签名变化）→ 新 agent 计数器从 0 起算 = 本回合.

        生产实证（2026-11-14 18:53）：网关回合内重建 agent，若回落「最后一次
        调用」，13 次调用的回合只报 266.9K（实际 1.4M+）——必须用累计值。
        """
        old = FakeAgent(prompt=10_000, output=10, cache_read=4_000, api_calls=1)
        baseline = take_baseline(old)
        replacement = FakeAgent(
            prompt=3_200, output=44, cache_read=1_600, api_calls=5,
            last_prompt=3_200, context_length=200_000,
            last_turn_usage={
                "prompt_tokens": 3_200, "output_tokens": 44,
                "cache_read_tokens": 1_600, "reasoning_tokens": 0,
            },
        )
        data = resolve_footer_usage(FakeRunner(replacement), "feishu:sk:3", baseline)

        assert data["input_tokens"] == 3_200
        assert data["output_tokens"] == 44
        assert data["cache_read_tokens"] == 1_600
        assert data["api_calls"] == 5
        assert data["context_used"] == 3_200

    def test_no_baseline_uses_last_call(self) -> None:
        """无入站基线（非本适配器入站路径）→ 最后一次 API 调用兜底，宁少算不多算."""
        agent = FakeAgent(
            prompt=99_000, output=500, cache_read=90_000, api_calls=9,
            last_prompt=4_000, context_length=100_000,
            last_turn_usage={"prompt_tokens": 4_000, "output_tokens": 30,
                             "cache_read_tokens": 2_000, "reasoning_tokens": 0},
        )
        data = resolve_footer_usage(FakeRunner(agent), "feishu:sk:3b", None)

        assert data["input_tokens"] == 4_000
        assert data["output_tokens"] == 30
        assert "api_calls" not in data

    def test_no_agent_returns_empty(self) -> None:
        assert resolve_footer_usage(FakeRunner(None), "feishu:sk:4", None) == {}

    def test_gateway_error_never_raises(self) -> None:
        assert resolve_footer_usage(_BoomRunner(), "feishu:sk:5", None) == {}

    def test_context_requires_both_figures(self) -> None:
        agent = FakeAgent(prompt=100, output=5, last_prompt=0, context_length=1_000_000)
        data = resolve_footer_usage(FakeRunner(agent), "feishu:sk:6", take_baseline(None))
        assert "context_used" not in data and "context_max" not in data

        agent2 = FakeAgent(prompt=100, output=5, last_prompt=800, context_length=0)
        data2 = resolve_footer_usage(FakeRunner(agent2), "feishu:sk:7", take_baseline(None))
        assert "context_used" not in data2

    def test_context_clamped_to_window(self) -> None:
        agent = FakeAgent(
            prompt=100, output=5, last_prompt=300_000, context_length=262_144,
        )
        data = resolve_footer_usage(FakeRunner(agent), "feishu:sk:8", take_baseline(None))
        assert data["context_used"] == 262_144

    def test_snapshot_tolerates_missing_attrs(self) -> None:
        assert snapshot(SimpleNamespace())["prompt"] == 0

    def test_running_agents_fallback(self) -> None:
        """老版本网关无 _resident_agent_for 时回落 _running_agents 表."""
        agent = FakeAgent(prompt=1, output=1)
        legacy_runner = SimpleNamespace(_running_agents={"feishu:sk:9": agent})
        assert resident_agent(legacy_runner, "feishu:sk:9") is agent


# ── 2. 渲染层 ────────────────────────────────────────────────────────────


class TestFooterRendering:
    def _render(self, data: dict, fields: list[list[str]], show_label: bool):
        from hermes_lark_streaming.cardkit.elements import _build_footer_elements

        return _build_footer_elements(data, fields=fields, show_label=show_label)

    def test_readme_style_two_row_footer(self) -> None:
        data = {
            "duration": 7.8, "model": "deepseek-v4-pro",
            "input_tokens": 276_200, "output_tokens": 112,
            "context_used": 138_200, "context_max": 1_000_000,
            "cache_read_tokens": 140_300, "api_calls": 2,
        }
        elements = self._render(
            data,
            [["status", "elapsed", "model", "api_calls"], ["tokens", "context", "cache"]],
            show_label=True,
        )
        content = elements[-1]["content"]
        zh = elements[-1]["i18n_content"]["zh_cn"]
        assert "↑ 276.2K ↓ 112" in content
        assert "Context 138.2K/1.0M (13%)" in content
        assert "Cache 140.3K/276.2K (50%)" in content
        assert "上下文 138.2K/1.0M (13%)" in zh
        assert "缓存 140.3K/276.2K (50%)" in zh

    def test_usage_fields_absent_skip_cleanly(self) -> None:
        """无用量数据时含缺失字段的行只渲染有值部分（不显示占位符）."""
        elements = self._render(
            {"duration": 4.1, "model": "m"},
            [["status", "elapsed", "model"], ["tokens", "context", "cache"]],
            show_label=True,
        )
        assert len(elements) == 2  # hr + 一行 markdown（第二行无值不产生空行）
        assert "↑" not in elements[-1]["content"]


# ── 3. 定稿链路 ──────────────────────────────────────────────────────────


class _CaptureClient:
    def __init__(self) -> None:
        self.batch_calls: list[tuple] = []

    async def cardkit_batch_update(self, card_id, elements, sequence=None):
        self.batch_calls.append((card_id, elements, sequence))
        return None


class TestSealFooter:
    async def test_usage_merged_into_footer_data(self) -> None:
        from hermes_lark_streaming.composer.finalize import _seal_footer

        client = _CaptureClient()
        state = SimpleNamespace(card_id="card-1", seq=1, created_at=time.monotonic())
        await _seal_footer(
            client, state,
            footer_fields=[["status", "elapsed", "model"], ["tokens", "cache"]],
            show_label=True,
            model_name="deepseek-flash",
            usage={
                "input_tokens": 12_345, "output_tokens": 67,
                "cache_read_tokens": 6_000,
                "duration": 999, "model": "MUST-NOT-WIN",
            },
        )
        footer_element = client.batch_calls[0][1][0]["params"]["elements"][-1]
        content = footer_element["content"]
        assert "↑ 12.3K ↓ 67" in content
        assert "6.0K/12.3K (48%)" in content
        # duration/model 是页脚主字段，用量 dict 不得覆盖
        assert "999" not in content
        assert "MUST-NOT-WIN" not in content
        assert "deepseek-flash" in content

    async def test_without_usage_keeps_plain_footer(self) -> None:
        from hermes_lark_streaming.composer.finalize import _seal_footer

        client = _CaptureClient()
        state = SimpleNamespace(card_id="card-2", seq=1, created_at=time.monotonic())
        await _seal_footer(
            client, state,
            footer_fields=[["status", "elapsed", "model"]],
            show_label=False,
            model_name="m",
        )
        content = client.batch_calls[0][1][0]["params"]["elements"][-1]["content"]
        assert "↑" not in content and "缓存" not in content


# ── 4. composer resolver 注入 ────────────────────────────────────────────


class TestComposerResolver:
    def _composer(self, resolver):
        from hermes_lark_streaming.composer.engine import FrameComposer

        return FrameComposer(
            get_client=lambda: None,
            build_card=lambda **kw: {},
            build_final_card=lambda **kw: {},
            usage_resolver=resolver,
        )

    def test_resolver_value_passthrough(self) -> None:
        composer = self._composer(lambda chat_id: {"input_tokens": 5})
        assert composer._resolve_footer_usage("c1") == {"input_tokens": 5}

    def test_resolver_exception_swallowed(self) -> None:
        def boom(chat_id):
            raise RuntimeError("no gateway")

        assert self._composer(boom)._resolve_footer_usage("c1") is None

    def test_no_resolver(self) -> None:
        assert self._composer(None)._resolve_footer_usage("c1") is None


# ── 5. 定稿接线 ──────────────────────────────────────────────────────────


class TestFinalizeWiring:
    async def test_finalize_passes_usage_into_footer(self, monkeypatch) -> None:
        """``FrameComposer._finalize`` 必须把用量 dict 传给 finalize_card."""
        import hermes_lark_streaming.composer.finalize as fin
        from hermes_lark_streaming.composer.engine import CardTurnState, FrameComposer

        captured: dict = {}

        async def fake_finalize(client, state, **kwargs):
            captured.update(kwargs)

        monkeypatch.setattr(fin, "finalize_card", fake_finalize)

        usage = {"input_tokens": 1_234, "output_tokens": 5,
                 "context_used": 500, "context_max": 1_000}
        composer = FrameComposer(
            get_client=lambda: object(),
            build_card=lambda **kw: {},
            build_final_card=lambda **kw: {},
            usage_resolver=lambda chat_id: usage if chat_id == "c1" else None,
        )
        st = CardTurnState(chat_id="c1", card_id="card-1", card_message_id="om_1")
        composer._states["c1"] = st

        await composer._finalize(st, "answer")

        assert captured["footer_usage"] == usage


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__]))
