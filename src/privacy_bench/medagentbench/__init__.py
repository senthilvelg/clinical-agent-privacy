"""Prepare and run pinned MedAgentBench tasks through Harbor.

Standard library only, so the core environment can import and test it. Harbor is
reached as an installed command, never imported here.

    pins        pinned revisions, image digest and local paths
    sources     host checks and pinned source checkouts
    agents      the project's agents, built by patching the pinned upstream agent
    tasks       task generation with persisted, re-read FHIR writes
    runner      one Harbor trial
    experiment  the prompt-only A/B plan and its launches
    cli         the command line
    embedded/   files copied or appended into generated tasks and agents
"""
