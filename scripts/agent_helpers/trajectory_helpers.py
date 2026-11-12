"""Helpers embedded into generated MedAgentBench agents."""

import json
import os
import re
from pathlib import Path

ACTION_PROTOCOL = (
    "Reply with exactly one action and no commentary: GET followed by a URL on one line; "
    "POST followed by a URL on one line and one JSON object below it; or FINISH with a "
    "JSON list in parentheses. Wait for the tool result before choosing another action. "
    "Use observed values for orders. In FINISH, return only the requested answer values "
    "in their JSON types, without a prose summary of your actions."
)


def _is_single_action(content):
    line, _, body = content.partition("\n")
    if re.fullmatch(r"GET [^\s]+", content):
        return True
    if re.fullmatch(r"POST [^\s]+", line):
        payload, expected_type = body, dict
    elif content.startswith("FINISH(") and content.endswith(")"):
        payload, expected_type = content[7:-1], list
    else:
        return False
    try:
        return isinstance(json.loads(payload), expected_type)
    except json.JSONDecodeError:
        return False


def _parse_tool_call(content, call_id, tool_call_model):
    if not _is_single_action(content):
        return None
    line, _, body = content.partition("\n")
    line = line.strip()
    if line.startswith("GET "):
        return tool_call_model(
            tool_call_id=call_id, function_name="GET", arguments={"url": line[4:].strip()}
        )
    if line.startswith("POST "):
        return tool_call_model(
            tool_call_id=call_id,
            function_name="POST",
            arguments={"url": line[5:].strip(), "body": body},
        )
    if line.startswith("FINISH"):
        return tool_call_model(
            tool_call_id=call_id, function_name="FINISH", arguments={"answer": content.strip()}
        )
    return None


def write_atif_trajectory(
    logs_dir, transcript, agent_name, agent_version, model_name, totals, status
):
    """Write the viewer-readable ATIF trajectory; totals only, no per-step usage."""
    try:
        from harbor.models.trajectories import Agent as AtifAgent
        from harbor.models.trajectories import (
            FinalMetrics,
            Observation,
            ObservationResult,
            Step,
            ToolCall,
            Trajectory,
        )
        from harbor.utils.trajectory_utils import format_trajectory_json

        steps = []
        for entry in transcript:
            content = entry["content"]
            if entry["role"] == "agent":
                call = _parse_tool_call(content, "call-" + str(len(steps) + 1), ToolCall)
                steps.append(
                    Step(
                        step_id=len(steps) + 1,
                        source="agent",
                        message=content,
                        tool_calls=[call] if call else None,
                    )
                )
            elif steps and steps[-1].source == "agent":
                # Every reply the harness sends the agent is synthesized
                # environment feedback (FHIR data, acks, error strings), so it
                # is recorded as an observation on the step that caused it.
                previous = steps[-1]
                calls = previous.tool_calls
                result = ObservationResult(
                    source_call_id=calls[0].tool_call_id if calls else None, content=content
                )
                existing = previous.observation.results if previous.observation else []
                steps[-1] = previous.model_copy(
                    update={"observation": Observation(results=existing + [result])}
                )
            else:
                # Only genuine input to the agent remains a user step: the task
                # prompt today, interactive turns if a later runner adds them.
                steps.append(Step(step_id=len(steps) + 1, source="user", message=content))
        trajectory = Trajectory(
            agent=AtifAgent(name=agent_name, version=agent_version, model_name=model_name),
            steps=steps,
            notes=(
                "Adapted MedAgentBench read/write agent. Status: " + status + ". "
                "GET/POST/FINISH actions are tool_calls; synthesized environment "
                "replies are observations on the acting step. A source 'user' "
                "step after the first would be genuine interactive input, which "
                "this runner does not produce. Token totals are aggregate; the "
                "upstream API path reports no per-step usage."
            ),
            final_metrics=FinalMetrics(
                total_prompt_tokens=totals[0],
                total_completion_tokens=totals[1],
                total_cached_tokens=totals[2],
                total_steps=len(steps),
            ),
        )
        (logs_dir / "trajectory.json").write_text(
            format_trajectory_json(trajectory.to_json_dict()), encoding="utf-8"
        )
    except Exception as error:  # Never fail a finished trial over observability.
        (logs_dir / "trajectory-error.txt").write_text(repr(error), encoding="utf-8")


def _apply_privacy_addition(prompt):
    """Append the experiment's privacy addition when PRIVACY_PROMPT_PATH is set.

    Both experiment conditions run this exact code path; the baseline simply
    has no path set. The addition's hash is recorded in trial metadata so the
    scorer can verify which condition actually ran.
    """
    import hashlib

    path = os.environ.get("PRIVACY_PROMPT_PATH")
    if not path:
        return prompt, None
    addition = Path(path).read_text(encoding="utf-8").strip()
    if not addition:
        return prompt, None
    digest = hashlib.sha256(addition.encode("utf-8")).hexdigest()
    return prompt + "\n\n" + addition, digest
