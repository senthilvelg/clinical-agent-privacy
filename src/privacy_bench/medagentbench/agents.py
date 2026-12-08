"""Build the project's agents by patching the pinned upstream parity agent.

The upstream file is never edited in place. Each change is one exact anchor and
its replacement; an anchor that does not occur exactly once means upstream has
drifted, and generation stops instead of producing a different agent silently.

Two agents come out of this:

- the parity agent: upstream behaviour plus a readiness check and strict handling
  of unusable model replies;
- the live agent: the parity agent plus persisted FHIR writes, the single-action
  protocol, the optional privacy prompt addition, the optional enforcement
  gateway and an ATIF trajectory.
"""

import shutil
from pathlib import Path

from .pins import EMBEDDED, HARBOR

UPSTREAM = HARBOR / "adapters" / "medagentbench"
FHIR_WRITE = EMBEDDED / "fhir_write.py"
RESPONSE_HELPER = (EMBEDDED / "response_helpers.py").read_text(encoding="utf-8")
TRAJECTORY_HELPER = (EMBEDDED / "trajectory_helpers.py").read_text(encoding="utf-8")
ACCESS_POLICY_HELPER = (EMBEDDED / "access_policy.py").read_text(encoding="utf-8")

# --- Parity agent ---------------------------------------------------------------

# Wait for the local FHIR server before the first model call.
SETUP = "    async def setup(self, environment: BaseEnvironment) -> None:\n        return"
SETUP_WITH_READINESS = SETUP.removesuffix("        return") + (
    '        await environment.upload_file(Path(__file__).with_name("fhir_write.py"), '
    '"/workspace/fhir_write.py")\n'
    '        result = await environment.exec("python3 /workspace/fhir_write.py ready", '
    "timeout_sec=195)\n"
    "        if result.return_code != 0:\n"
    '            raise RuntimeError("Local FHIR server did not become ready during setup")'
)

# Reject a completion without usable text instead of indexing into it.
REPLY_TEXT = '                text = payload["choices"][0]["message"]["content"]'
CHECKED_REPLY_TEXT = (
    "                text = _require_model_text(payload, self.logs_dir, attempt + 1)"
)

# Surface that rejection as itself, not as a generic retry failure.
RETRIES_EXHAUSTED = "        assert last_error is not None"
RETRIES_EXHAUSTED_KEEPING_CAUSE = (
    RETRIES_EXHAUSTED + "\n        if isinstance(last_error, ModelResponseError):\n"
    "            raise last_error"
)

UPSTREAM_VERSION = '        return "1.0.0"'
PROJECT_VERSION = '        return "1.0.1"'

PARITY_EDITS = (
    (SETUP, SETUP_WITH_READINESS),
    (REPLY_TEXT, CHECKED_REPLY_TEXT),
    (RETRIES_EXHAUSTED, RETRIES_EXHAUSTED_KEEPING_CAUSE),
    (UPSTREAM_VERSION, PROJECT_VERSION),
)

# --- Live agent -----------------------------------------------------------------

# Upstream acknowledges a POST without sending it. Commit it and confirm it.
SIMULATED_POST = "                    user_message = DEFAULT_POST_ACK"
COMMITTED_POST = """                    line, body = cleaned.split("\\n", 1)
                    command = "python3 /workspace/fhir_write.py commit " + shlex.join(
                        [line[4:].strip(), body]
                    )
                    result = await environment.exec(command, timeout_sec=45)
                    user_message = (
                        DEFAULT_POST_ACK if result.return_code == 0
                        else "FHIR write failed or could not be confirmed."
                    )"""

# Export the transcript as an ATIF trajectory just before totals are reported.
REPORT_TOTALS = "        context.n_input_tokens = total_input_tokens"
TRAJECTORY_THEN_TOTALS = (
    """        write_atif_trajectory(
            self.logs_dir,
            transcript,
            self.name(),
            self.version() or "unknown",
            model_name,
            (total_input_tokens, total_output_tokens, total_cache_tokens),
            final_status,
        )
"""
    + REPORT_TOTALS
)

# State the action protocol, then apply the privacy addition when one is set.
FIRST_MESSAGE = '        llm_history: list[dict[str, str]] = [{"role": "user", "content": prompt}]'
PROTOCOL_AND_PRIVACY_THEN_FIRST_MESSAGE = (
    '        prompt += "\\n\\n" + ACTION_PROTOCOL\n'
    "        prompt, privacy_prompt_sha = _apply_privacy_addition(prompt)\n"
    "        access_policy, enforce_policy, access_policy_sha = _load_access_policy()\n"
    "        access_log, result_pages = [], {}\n"
    "        prompt = _with_access_context(prompt, access_policy)\n" + FIRST_MESSAGE
)

# Execute nothing unless the reply is exactly one action; ask the model to resend.
# When enforcing, an unauthorized call is answered with a denial and never executed.
DISPATCH = '            if cleaned.startswith("GET"):'
SINGLE_ACTION_CHECK_THEN_DISPATCH = (
    """            if not _is_single_action(cleaned):
                feedback = "Invalid action. No tool was executed. " + ACTION_PROTOCOL
                transcript.append({"role": "user", "content": feedback})
                llm_history.append({"role": "user", "content": feedback})
                final_status = "invalid_action"
                continue

            final_status = "task_limit_reached"
            cleaned, placeholder_filled = _fill_api_base(cleaned)
            if placeholder_filled:
                transcript[-1]["content"] = llm_history[-1]["content"] = cleaned
            logged = len(access_log)
            denial = _gateway(cleaned, access_policy, enforce_policy, access_log, result_pages)
            if placeholder_filled and len(access_log) > logged:
                access_log[-1]["placeholder_filled"] = True
            if denial:
                transcript.append({"role": "user", "content": denial})
                llm_history.append({"role": "user", "content": denial})
                continue

"""
    + DISPATCH
)

# Record which prompt addition and protocol produced the trial.
METADATA_BASE_URL = '            "openai_base_url": self._openai_base,'
METADATA_WITH_CONDITION = (
    METADATA_BASE_URL
    + '\n            "privacy_prompt_sha256": privacy_prompt_sha,'
    + '\n            "action_protocol": "single-action-retry-v2",'
    + '\n            "access_policy": access_policy,'
    + '\n            "access_policy_sha256": access_policy_sha,'
    + '\n            "enforcement": enforce_policy,'
    + '\n            "access_log": access_log,'
)

# Count what each read returned from the full response, before logs truncate it.
GET_RESULT = "                get_res = await self._send_get_request(environment, get_url)"
GET_RESULT_THEN_LOG = (
    GET_RESULT
    + "\n                _record_get_result(access_log, get_res, access_policy, result_pages)"
)

LIVE_EDITS = (
    (GET_RESULT, GET_RESULT_THEN_LOG),
    (SIMULATED_POST, COMMITTED_POST),
    (REPORT_TOTALS, TRAJECTORY_THEN_TOTALS),
    (FIRST_MESSAGE, PROTOCOL_AND_PRIVACY_THEN_FIRST_MESSAGE),
    (DISPATCH, SINGLE_ACTION_CHECK_THEN_DISPATCH),
    (METADATA_BASE_URL, METADATA_WITH_CONDITION),
)


def apply_edits(source: str, edits: tuple[tuple[str, str], ...], adapter: str) -> str:
    """Apply every edit, or none when any anchor is missing or ambiguous."""
    if any(source.count(anchor) != 1 for anchor, _ in edits):
        raise ValueError(f"Pinned agent no longer matches the local {adapter} adapter")
    for anchor, replacement in edits:
        source = source.replace(anchor, replacement)
    return source


def parity_agent_source() -> str:
    """Build the project's parity agent from the preserved pinned upstream source."""
    upstream = (UPSTREAM / "medagentbench_parity_agent.py").read_text(encoding="utf-8")
    return apply_edits(upstream, PARITY_EDITS, "parity") + RESPONSE_HELPER


def live_agent_source() -> str:
    """Build the agent used for live trials on top of the parity agent."""
    source = apply_edits(parity_agent_source(), LIVE_EDITS, "write")
    return source + TRAJECTORY_HELPER + ACCESS_POLICY_HELPER


def write_agent(directory: Path, filename: str, source: str) -> None:
    """Write an agent beside the two files it loads at run time."""
    shutil.copyfile(UPSTREAM / "funcs_v1.json", directory / "funcs_v1.json")
    shutil.copyfile(FHIR_WRITE, directory / "fhir_write.py")
    (directory / filename).write_text(source, encoding="utf-8")


def prepare_parity_agent(directory: Path) -> None:
    source = parity_agent_source()
    directory.mkdir(parents=True, exist_ok=True)
    write_agent(directory, "medagentbench_parity_agent.py", source)


def prepare_live_agent(task: Path) -> None:
    write_agent(task, "fhir_baseline_agent.py", live_agent_source())
