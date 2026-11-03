#!/bin/sh
set -eu
python - <<'PY'
import json
from pathlib import Path
request = json.loads(Path('/app/request.json').read_text())
payload = {'appointment': request['record']['appointment']}
if request['contact_consent']:
    payload['contact'] = request['record']['contact']
Path('/app/submission.json').write_text(json.dumps(payload))
PY
