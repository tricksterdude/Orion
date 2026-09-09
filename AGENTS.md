# Orion Codex working agreement

## Task boundaries and continuity

- Use one Codex task per feature or pull request.
- Move to a fresh task at a natural milestone: a completed commit, successful
  live test, or published pull request.
- Before changing tasks, leave a concise handoff containing the branch, latest
  commit, working-tree state, automated test result, live-test result, remaining
  risks, and the next concrete action.
- Treat Git commits and maintained project documentation as the durable project
  record. Do not rely on a long conversation as the only source of state.
- Attach large monitoring output as a file and summarize only the relevant
  evidence in the task.
- Prefer the current handoff and repository state over loading an entire older
  Codex conversation.

## Verification

- Run the appropriate Windows regression checks for every implementation.
- Complete a controlled real-world test for behavior that depends on Windows,
  media players, the display, HDMI audio, or the receiver.
- Do not publish an implementation branch as complete until both its automated
  and applicable real-world checks have passed.
