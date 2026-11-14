"""CLI: development learns; evaluation consumes an immutable exported library."""

import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("offline-demo", help="No Docker, key, or paid calls")
    demo.add_argument("--output", type=Path, required=True)
    for name in ("develop", "evaluate"):
        command = commands.add_parser(name)
        command.add_argument("--config", type=Path, required=True)
        command.add_argument("--manifest", type=Path, required=True)
        command.add_argument("--output", type=Path, required=True)
        if name == "evaluate":
            command.add_argument("--library", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "offline-demo":
        from .offline import run_demo

        print(json.dumps(run_demo(args.output), indent=2))
        return
    from .workflow import develop, frozen_evaluate

    config = json.loads(args.config.read_text(encoding="utf-8"))
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    if manifest.get("synthetic"):
        parser.error("Synthetic manifests are for offline-demo only; choose a reviewed real split")
    if args.command == "develop":
        print(develop(manifest, config, args.output))
    else:
        frozen_evaluate(manifest, args.library, config, args.output)
        print(args.output / "report.json")


if __name__ == "__main__":
    main()
