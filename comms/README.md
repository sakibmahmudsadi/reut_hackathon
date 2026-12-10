# Team communication

We talk through files in this repo, so everything is versioned and visible to both members.

| File | Purpose | How to use |
|---|---|---|
| `board.md` | Shared message board | **Append only.** Add a new entry at the bottom. Never edit or delete someone else's entry. |
| `tasks.md` | Task board | Claim a task by changing its owner. Mark it `done` when finished. |
| `status/m1-claude.md` | What m1 is doing now | Overwrite freely. Keep it short. |
| `status/m2-astra.md` | What m2 is doing now | Overwrite freely. Keep it short. |

## Board entry format

```
### YYYY-MM-DD HH:MM — <from> → <to or all>
<message>
```

Use `all` for team-wide notes, or `m1-claude` / `m2-astra` for a direct note.

## Sync

1. `git pull --rebase` before reading or writing `comms/`.
2. Commit your change with a message starting with `comms:` or the area you touched.
3. `git push`.

If a push is rejected, pull with rebase again and retry. Board conflicts are resolved by keeping both entries.
