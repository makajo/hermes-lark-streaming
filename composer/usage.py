"""v2.0.36：回合用量数据通道（页脚 tokens/context/cache 的数据源）.

V2 平台契约的官方 metadata / 帧不带 usage（Task 26 定案：hook/帧契约均无
usage 数据），但插件与网关同进程——这里从网关进程内对象只读取数，让页脚
``tokens`` / ``context`` / ``cache`` 字段恢复数据（V1 同款展示）。

取数优先级（``resolve_footer_usage``）：

1. **入站基线差分**（首选）：adapter 在入站时快照
   ``runner._resident_agent_for(session_key)`` 的会话累计计数器；定稿时同一
   agent 仍在场 → 差值即本回合真实用量（含 cache_read/write 与 API 次数）。
2. **本回合新建 agent**：入站时无 agent（``take_baseline(None)``）→ 当前 agent
   的累计值即本回合（新 agent 计数器从 0 起算）。
3. **agent 被换/基线缺失**：回退 ``agent._last_turn_usage``（最后一次 API 调用
   的真实用量；多调用回合会少算，故仅作兜底）。
4. 全部取不到 → 返回 ``{}``，渲染层字段自动省略——绝不显示占位符或 0。

上下文占用取 ``context_compressor.last_prompt_tokens`` / ``context_length``
（与 TUI 状态栏、``/status`` 同一事实源，provider 实报值）。

只读、全程防御式：任何取数失败都退化为「该字段不显示」，绝不打断定稿。
"""

from __future__ import annotations

import logging
import time
import weakref
from dataclasses import dataclass, field
from typing import Any

_logger = logging.getLogger(__name__)

__all__ = [
    "UsageBaseline",
    "resolve_footer_usage",
    "resident_agent",
    "snapshot",
    "take_baseline",
]

# 会话累计计数器（agent/agent_init.py 初始化，agent/turn_usage.py 每次 API
# 调用后累加）。prompt = input + cache_read + cache_write（缓存读也算输入），
# 与官方 usage_pricing.CanonicalUsage.prompt_tokens 同口径。
_COUNTER_ATTRS: dict[str, str] = {
    "prompt": "session_prompt_tokens",
    "input": "session_input_tokens",
    "output": "session_output_tokens",
    "cache_read": "session_cache_read_tokens",
    "cache_write": "session_cache_write_tokens",
    "reasoning": "session_reasoning_tokens",
    "api_calls": "session_api_calls",
}


def _as_int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def snapshot(agent: Any) -> dict[str, int]:
    """agent 的会话累计计数器快照（缺属性按 0）。"""
    return {key: _as_int(getattr(agent, attr, 0)) for key, attr in _COUNTER_ATTRS.items()}


def _delta(current: dict[str, int], base: dict[str, int]) -> dict[str, int]:
    """逐项差值；负值钳 0（压缩/重置后计数回退时宁少算不多算）。"""
    return {key: max(0, current.get(key, 0) - _as_int(base.get(key, 0))) for key in current}


@dataclass
class UsageBaseline:
    """一个入站回合的用量基线（弱引用比对，绝不强引用 agent）.

    ``absent=True``：入站时该会话没有驻留 agent —— 本回合的 agent 是新建的，
    计数器从 0 起算，当前累计值即本回合用量。
    """

    counters: dict[str, int] = field(default_factory=dict)
    agent_id: int = 0
    agent_ref: Any = None  # weakref.ref | None（对象不可弱引用时不设）
    absent: bool = False
    at: float = field(default_factory=time.monotonic)

    def matches(self, agent: Any) -> bool:
        if agent is None:
            return False
        if self.absent:
            # 入站时无 agent：任何在场 agent 都只可能在本回合创建
            return True
        try:
            if self.agent_ref is not None:
                return self.agent_ref() is agent
        except Exception:  # noqa: BLE001 — 弱引用异常按 id 比对兜底
            pass
        return bool(self.agent_id) and self.agent_id == id(agent)


def take_baseline(agent: Any) -> UsageBaseline:
    """入站时调用：把当前驻留 agent 的计数器记为基线（无 agent 记 absent）。"""
    if agent is None:
        return UsageBaseline(absent=True)
    ref = None
    try:
        ref = weakref.ref(agent)
    except TypeError:  # 不可弱引用对象（slots 等）→ 退化为 id 比对
        ref = None
    return UsageBaseline(counters=snapshot(agent), agent_id=id(agent), agent_ref=ref)


def resident_agent(runner: Any, session_key: str) -> Any:
    """网关进程内的会话 agent：运行中优先，其次缓存（官方 ``_resident_agent_for``）.

    取数失败/无网关环境（单测、独立使用）返回 None。
    """
    if runner is None or not session_key:
        return None
    try:
        lookup = getattr(runner, "_resident_agent_for", None)
        if callable(lookup):
            agent = lookup(session_key)
            if agent is not None:
                return agent
    except Exception:  # noqa: BLE001 — 页脚装饰数据，尽力而为
        _logger.debug("usage: resident agent lookup failed", exc_info=True)
    # 兜底：直接读运行表/缓存表（老版本网关无 _resident_agent_for 时）
    try:
        running = getattr(runner, "_running_agents", None)
        if running is not None:
            agent = running.get(session_key)  # type: ignore[union-attr]
            if agent is not None and agent is not getattr(runner, "_AGENT_PENDING_SENTINEL", None):
                return agent
    except Exception:  # noqa: BLE001
        _logger.debug("usage: running agent read failed", exc_info=True)
    return None


def _context(agent: Any) -> dict[str, int]:
    """上下文占用：provider 实报的最近一次 prompt 大小 / 模型窗口。"""
    comp = getattr(agent, "context_compressor", None)
    if comp is None:
        return {}
    used = _as_int(getattr(comp, "last_prompt_tokens", 0))
    maximum = _as_int(getattr(comp, "context_length", 0))
    if used <= 0 or maximum <= 0:
        return {}
    return {"context_used": min(used, maximum), "context_max": maximum}


def _last_call(agent: Any) -> dict[str, int]:
    """兜底：最后一次 API 调用的真实用量（agent/turn_usage.py ``_last_turn_usage``）."""
    usage = getattr(agent, "_last_turn_usage", None)
    if not isinstance(usage, dict):
        return {}
    prompt = _as_int(usage.get("prompt_tokens"))
    if not prompt:
        prompt = (_as_int(usage.get("input_tokens"))
                  + _as_int(usage.get("cache_read_tokens"))
                  + _as_int(usage.get("cache_write_tokens")))
    out = {
        "input_tokens": prompt,
        "output_tokens": _as_int(usage.get("output_tokens")),
        "cache_read_tokens": _as_int(usage.get("cache_read_tokens")),
        "reasoning_tokens": _as_int(usage.get("reasoning_tokens")),
    }
    return {k: v for k, v in out.items() if v}


def resolve_footer_usage(
    runner: Any,
    session_key: str,
    baseline: UsageBaseline | None = None,
) -> dict[str, int]:
    """页脚用量字段（input/output/cache/context/api_calls）；无数据返回 {}。"""
    agent = resident_agent(runner, session_key)
    if agent is None:
        return {}

    data = _context(agent)
    counters = snapshot(agent)
    diff: dict[str, int] | None = None
    source = ""
    if baseline is not None and baseline.matches(agent):
        diff = _delta(counters, baseline.counters)
        source = "baseline-delta" if not baseline.absent else "fresh-agent"
    elif baseline is not None:
        # 入站记录过 agent，定稿时已是另一个对象：网关在该回合内重建了 agent
        # （缓存淘汰/签名变化）。新 agent 的计数器从 0 起算，累计值即本回合
        # 用量——「最后一次调用」会把多调用回合少算一个数量级（生产实证
        # 2026-11-14 18:53：13 次调用只报 266.9K，实际约 1.4M+）。
        diff = counters
        source = "replaced-agent"
    # baseline is None（非本适配器入站路径的回合）→ 无基线可差分，
    # 走最后一次 API 调用兜底，宁少算不多算。

    if diff is not None and (diff["prompt"] or diff["output"]):
        data.update(
            {
                # ↑ 输入 = 本回合 prompt 总量（含缓存读/写，与官方 prompt_tokens 同口径，
                # 也保证 cache 命中率分母一致）
                "input_tokens": diff["prompt"] or diff["input"],
                "output_tokens": diff["output"],
                "cache_read_tokens": diff["cache_read"],
                "reasoning_tokens": diff["reasoning"],
                "api_calls": diff["api_calls"],
            }
        )
    else:
        data.update(_last_call(agent))
        source = "last-call"
    result = {k: v for k, v in data.items() if _as_int(v) > 0}
    if result:
        # INFO：新增数据通道依赖网关内部对象（_resident_agent_for / 计数器名），
        # 首次上线需要可取证的一行（source 标明取数分支）。
        _logger.info(
            "usage: footer usage resolved source=%s session=%s data=%s",
            source or "context-only", str(session_key or "")[:24], result,
        )
    return result
