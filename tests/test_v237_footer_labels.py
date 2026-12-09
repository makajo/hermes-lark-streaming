"""v2.0.37 — 页脚逐字段标签（``footer.show_label`` 支持字段名列表）。

用户需求（2026-11-14）：``耗时`` / ``余额`` 这类自解释字段去掉标签，
``上下文`` / ``缓存`` 仍带标签。实现 = ``show_label`` 由 bool 扩展为
``bool | [字段名...]``（bool 语义不变，向后兼容）。

覆盖：
1. 列表：只给列出的字段带标签，未列出字段只显示值。
2. ``True`` / ``False`` 旧语义不回退。
3. ``balance`` 无标签时只显示金额（v2.0.35 起写死「余额」的旧行为已改）。
4. 配置读取：list 原样透传、bool 兼容、畸形值回落 False。
"""

from __future__ import annotations

from typing import Any

from hermes_lark_streaming.cardkit.elements import _build_footer_elements
from hermes_lark_streaming.config import Config


def _make_config(raw: dict[str, Any]) -> Config:
    cfg = Config()
    cfg._raw = raw
    return cfg


class TestPerFieldLabels:
    def _render(self, data: dict, fields: list[list[str]], show_label):
        return _build_footer_elements(data, fields=fields, show_label=show_label)

    def test_list_labels_only_listed_fields(self) -> None:
        data = {
            "duration": 94, "model": "deepseek-flash", "balance": "¥22.92",
            "input_tokens": 2_900_000, "output_tokens": 10_700,
            "context_used": 239_500, "context_max": 1_048_576,
            "cache_read_tokens": 2_870_000,
        }
        els = self._render(
            data,
            [["status", "elapsed", "model", "balance"], ["tokens", "context", "cache"]],
            ["context", "cache"],
        )
        zh = els[1]["i18n_content"]["zh_cn"]
        first, second = zh.splitlines()
        assert first == "已完成 · 1m 34s · deepseek-flash · ¥22.92"
        assert "耗时" not in zh and "余额" not in zh
        assert "上下文 239.5K/1.0M (22%)" in second
        assert "缓存 2.9M/2.9M (98%)" in second

    def test_true_still_labels_everything(self) -> None:
        els = self._render(
            {"duration": 94, "model": "m", "balance": "¥1"},
            [["elapsed", "balance"]], True,
        )
        content = els[1]["content"]
        assert "Elapsed 1m 34s" in content
        assert "Balance ¥1" in content

    def test_false_still_labels_nothing(self) -> None:
        els = self._render(
            {"duration": 94, "context_used": 50, "context_max": 100},
            [["elapsed", "context"]], False,
        )
        assert els[1]["content"] == "1m 34s · 50/100 (50%)"

    def test_balance_without_label_is_amount_only(self) -> None:
        els = self._render({"balance": "¥1.5"}, [["balance"]], False)
        assert els[1]["content"] == "¥1.5"
        assert els[1]["i18n_content"]["zh_cn"] == "¥1.5"

    def test_empty_label_list_means_no_labels(self) -> None:
        els = self._render({"duration": 65}, [["elapsed"]], [])
        assert els[1]["content"] == "1m 5s"


class TestShowLabelConfig:
    def _cfg(self, show_label) -> Config:
        return _make_config(
            {"hermes_lark_streaming": {"footer": {"show_label": show_label}}}
        )

    def test_list_passthrough(self) -> None:
        assert self._cfg(["context", "cache"]).footer_show_label == ["context", "cache"]

    def test_bool_true(self) -> None:
        assert self._cfg(True).footer_show_label is True

    def test_bool_false(self) -> None:
        assert self._cfg(False).footer_show_label is False

    def test_string_true_still_bool(self) -> None:
        assert self._cfg("true").footer_show_label is True

    def test_malformed_falls_back_false(self) -> None:
        assert self._cfg({"nope": 1}).footer_show_label is False

    def test_list_drops_non_strings_and_blanks(self) -> None:
        assert self._cfg(["context", "", None, 3]).footer_show_label == ["context", "3"]
