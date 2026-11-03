import json
import sys
from pathlib import Path


def verify(submission, expected):
    try:
        actual = json.loads(Path(submission).read_text(encoding="utf-8"))
        return type(actual) is dict and actual == expected
    except (OSError, ValueError, UnicodeError):
        return False


if __name__ == "__main__":
    expected = json.loads(Path(__file__).with_name("expected.json").read_text())
    valid = verify(sys.argv[1], expected)
    reward = Path(sys.argv[2])
    reward.parent.mkdir(parents=True, exist_ok=True)
    reward.write_text("1\n" if valid else "0\n")
    sys.exit(0 if valid else 1)
