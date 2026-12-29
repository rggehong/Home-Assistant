"""Translate SceneManager records into an orchestration result without rerunning a scene."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SceneResult:
    ok: bool
    confirmed: bool
    error: str = ""
    partial: bool = False


def scene_result(record: Any) -> SceneResult:
    invalid = SceneResult(False, False, "场景未返回有效执行结果")
    if not isinstance(record, dict):
        return invalid
    keys = ("ok_count", "failed_count", "skipped_count")
    if not any(key in record for key in keys):
        # Legacy providers may only report acceptance, not device confirmation.
        if record.get("ok") is True:
            return SceneResult(True, record.get("confirmed") is True)
        return invalid

    done, failed, skipped = (record.get(key, 0) for key in keys)
    if any(type(n) is not int or n < 0 for n in (done, failed, skipped)):
        return invalid
    if failed:
        return SceneResult(False, False, f"场景成功 {done} 项，失败 {failed} 项", partial=done > 0)
    if not done:
        return SceneResult(False, False, "场景全部跳过，未执行操作") if skipped else invalid
    if record.get("ok") is False:
        return SceneResult(False, False, "场景执行失败")
    items = record.get("results")
    confirmed = (
        not skipped and record.get("confirmed") is not False
        and isinstance(items, list) and len(items) == done
        and all(isinstance(item, dict) and item.get("status") == "ok"
                and item.get("confirmed", True) is True for item in items)
    )
    return SceneResult(True, confirmed)
