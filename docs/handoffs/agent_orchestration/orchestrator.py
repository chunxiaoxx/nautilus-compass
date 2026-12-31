#!/usr/bin/env python3
"""Validate agent task registries and render executable Codex handoff prompts.

This is an offline coordination utility. It never calls another agent or model.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path

REQUIRED = {
    "id", "title", "status", "owner_seat", "goal", "allowed_paths",
    "forbidden_actions", "primary_endpoints", "deliverables", "done_when",
    "external_actions_allowed", "independent_clearance_allowed",
}
REQUIRED_SEATS = {"kimi_integrator", "codex_implementation", "independent_reviewer", "cloud_replayer", "user_gate"}
ALLOWED_STATUS = {
    "planned", "ready_for_codex", "in_progress", "implemented", "tested",
    "independently_replicated", "blocked_pending_t2", "blocked",
    "negative_result", "rejected",
}


def load_registry(path: Path):
    data = json.loads(path.read_text())
    validate_registry(data)
    return data


def validate_registry(data):
    assert set(data["seats"]) == REQUIRED_SEATS, "seat registry mismatch"
    ids = set()
    for task in data["tasks"]:
        missing = REQUIRED - set(task)
        assert not missing, f"{task.get('id', '<unknown>')}: missing {sorted(missing)}"
        assert task["id"] not in ids, f"duplicate task id: {task['id']}"
        ids.add(task["id"])
        assert task["status"] in ALLOWED_STATUS, f"{task['id']}: invalid status"
        assert task["owner_seat"] in data["seats"], f"{task['id']}: unknown owner seat"
        assert task["external_actions_allowed"] is False, f"{task['id']}: external action not gated"
        assert task["independent_clearance_allowed"] is False, f"{task['id']}: self-clearance not allowed"
        for path in task["deliverables"]:
            assert any(path.startswith(prefix) for prefix in task["allowed_paths"]), (
                f"{task['id']}: deliverable outside allowed paths: {path}"
            )
        for action in task["forbidden_actions"]:
            assert isinstance(action, str) and action.strip(), f"{task['id']}: invalid forbidden action"
        for seat_key in ("integrator_seat", "independent_review_seat", "user_gate_seat"):
            assert task[seat_key] in data["seats"], f"{task['id']}: unknown {seat_key}"


def registry_hash(data):
    canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def render_prompt(task, registry):
    inputs = "\n".join(f"- `{item['path']}` — {item['identity']}" for item in task.get("inputs", [])) or "- See registry dependencies and current task status."
    tests = "\n".join(f"- [ ] {item}" for item in task.get("required_tests", []))
    endpoints = "\n".join(f"- {item}" for item in task["primary_endpoints"])
    deliverables = "\n".join(f"- `{item}`" for item in task["deliverables"])
    done = "\n".join(f"- {item}" for item in task["done_when"])
    forbidden = "\n".join(f"- {item}" for item in task["forbidden_actions"])
    dependencies = "\n".join(f"- {item}" for item in task.get("dependencies", [])) or "- None."
    failure = "\n".join(f"- {item}" for item in task.get("failure_actions", []))
    returned = "\n".join(f"- {item}" for item in task.get("return_to_integrator", [])) or "- Commit hash, tests, blockers and manifest."
    budget = json.dumps(task.get("budget", {}), ensure_ascii=False, indent=2)
    return f"""# Codex 执行合同：{task['title']}

任务 ID：`{task['id']}`
状态：`{task['status']}`
注册表哈希：`{registry_hash(registry)}`

## 目标

{task['goal']}

## 允许修改的路径

{chr(10).join(f'- `{p}`' for p in task['allowed_paths'])}

不得修改其他文件；如需扩大范围，先停止并提交变更请求，不得自行扩大。

## 输入与身份

{inputs}

## 预算与资源

```json
{budget}
```

## 依赖

{dependencies}

## 禁止事项

{forbidden}

## 必须通过的检查

{tests}

## 主要终点

{endpoints}

## 必须交付

{deliverables}

## 完成判定

{done}

## 失败处理

{failure}

## 返回给整合席

{returned}

## 硬约束

- 不将 `implemented` 写成 `independently_replicated`；
- 不把预检、负结果或未执行项包装成成功；
- 不发布、不投稿、不清偿、不改凭据、不付费；
- 结果无论正负都保留原始日志；
- 本合同不授予对外表达权。
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--registry", type=Path, default=Path("agent_tasks.json"))
    parser.add_argument("--validate", action="store_true")
    parser.add_argument("--render", type=str)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    registry = load_registry(args.registry)
    if args.validate:
        print(json.dumps({"valid": True, "registry_sha256": registry_hash(registry), "tasks": [t["id"] for t in registry["tasks"]]}, ensure_ascii=False, indent=2))
    if args.render:
        task = next((t for t in registry["tasks"] if t["id"] == args.render), None)
        if task is None:
            raise SystemExit(f"unknown task id: {args.render}")
        prompt = render_prompt(task, registry)
        if args.output:
            args.output.write_text(prompt)
            print(args.output)
        else:
            print(prompt)


if __name__ == "__main__":
    main()
