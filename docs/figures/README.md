# Figures

This directory holds the architecture diagrams as SVG and 2x PNG, in light and
dark variants, in the Stanford Identity Guide palette. They are generated; do
not edit them by hand. After changing the pipeline, regenerate them:

```sh
uv run --locked python scripts/build_figures.py
```

`paper/` holds vector PDF versions laid out for the ICLR 2025
single-column format (5.5 inch text width, 7 to 9 pt text, embedded TrueType
fonts). Regenerate them with `node scripts/export_figure_pdfs.js` after
installing Playwright and its Chromium (`npm install playwright && npx
playwright install chromium`). Include one with the caption below the figure,
as the style file requires:

```latex
\begin{figure}[t]
  \centering
  \includegraphics[width=\textwidth]{figures/agent-loop.pdf}
  \caption{The adapted MedAgentBench agent. Each model turn yields one action;
  a malformed reply makes the harness request a resend without running a tool,
  FHIR writes are acknowledged only after the local server creates the resource,
  and every trial leaves an ATIF trajectory.}
  \label{fig:agent-loop}
\end{figure}
```
