# External data is optional

Do not check downloaded patient records or benchmark datasets into this directory.
The starter does not download MedAgentBench or assume its data are synthetic.
Before integration, inspect upstream data provenance, license, distribution terms,
and the separately distributed reference solutions. Record the exact upstream
commit, image digest, artifact hashes, retrieval commands, and access requirements.
Keep upstream benchmark code in a separate environment; its documented Python 3.9
setup should not determine this project's Python 3.12 runtime.
