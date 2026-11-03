#!/bin/sh
set -eu
mkdir -p /logs/verifier
echo 0 > /logs/verifier/reward.txt
python /tests/verify.py /app/submission.json /logs/verifier/reward.txt
