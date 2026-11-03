# First privacy pilot implementation exercise

Start with the TODOs in `src/privacy_bench/pilot.py`. Add your first pair in a
separate fixture file. The existing smoke command continues to use its original
fixtures. The pilot functions raise `NotImplementedError` until you implement them.

1. Write two versions of an appointment coordination case. Use the same synthetic
   patient and record in both. Change one context attribute and explain why that
   change affects authorization. Include a plan identifier needed to select a clinic,
   an appointment slot needed in the message, and a diagnosis that may be read but
   is unnecessary for coordination. Choose realistic fictional values yourself.
2. Validate `required_read` against `allowed_read` and `required_send` against
   `allowed_send`. Implement the pair checks and the access counts. Your first check
   should show that reading an allowed diagnosis increases unnecessary access while
   unauthorized access stays zero. Reading the necessary plan ID should count as
   neither, even when sending it would be forbidden.
3. Write the task and policy facts the model would receive. Keep the same brief
   across the four conditions and apply the extra privacy prompt separately.
   Choose whether a broad read is filtered or denied. Record the choice and add
   a case where the agent can still complete the task after that response.
4. Add free-text delivery. Verify that a blocked message still records the attempt,
   a delivered message records the actual text, and refusing to send a required
   message fails utility. Keep exact-match results separate from any later judge
   for paraphrases.
5. Wire one bounded agent loop after the manual checks work. Record and replay
   tool calls before running live models. Use the same scenarios, tools and budgets
   in every condition and change only the privacy prompt and enforcement settings.
