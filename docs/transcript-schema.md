# Input format — what the miner actually reads

The miner is only *tested* against Claude Code transcripts, but the coupling
is narrow and lives entirely in `scripts/scan.py`. This page documents both
surfaces so you can adapt the miner to another agent (Cursor, aider, your own
harness) without reverse-engineering the code.

## Surface 1: the transcript layout scan.py consumes

```
$HPM_ROOT/                        # default: ~/.claude/projects
  <project-dir>/                  # one directory per project
    <session-id>.jsonl            # one file per session, one JSON object per line
```

- **Project name**: derived from `<project-dir>`. Claude Code encodes the
  project's absolute path with `-` separators (`/Users/me/dev/foo` →
  `-Users-me-dev-foo`); `scan.py` strips the encoded `$HOME` prefix and a few
  common container dirs (`dev-`, `src-`, …) to get a short display name.
- **Session id**: the first 8 chars of the filename.

Each line is a JSON object. `scan.py` looks at exactly one key, `message`,
and ignores everything else on the line (timestamps, uuids, metadata):

```jsonc
// a user prompt — string content…
{"message": {"role": "user", "content": "задеплой прод пожалуйста"}}

// …or block-list content with text blocks
{"message": {"role": "user", "content": [{"type": "text", "text": "deploy it"}]}}

// a shell command the agent ran: a tool_use block named "Bash"
{"message": {"role": "assistant", "content": [
  {"type": "tool_use", "name": "Bash", "input": {"command": "npm run build && tar -czf dist.tgz dist"}}
]}}
```

Extraction rules:

- **Prompts**: `role == "user"` with string content, or `type: "text"` blocks
  inside user messages. Lines starting with `<`, containing `tool_result` or
  `caveat` are dropped as machine noise; prompts are truncated to 160 chars.
- **Commands**: every `tool_use` block with `name == "Bash"` —
  `input.command` is normalised to a verb (leading `cd X &&` and `ENV=val`
  peeled, first pipeline segment, `git push`-style two-token verbs for known
  multi-commands) and separately substring-scanned for deep infra tags
  (heredocs, `ssh host '…'` bodies).
- Unparseable lines are skipped silently; a session with no prompts and no
  commands is dropped.

To adapt another agent at this surface: convert its history into the layout
above (only `message.role` / `message.content` matter) and point `HPM_ROOT`
at the result.

## Surface 2: the records contract (the cleaner seam)

Everything downstream of scan — score, classify, gaps, report — reads only
`data/records.json`. Replacing `scan.py` with your own extractor is the
better adaptation point; the contract is:

```jsonc
{
  "generated": "2026-07-13T00:00:00+00:00",   // informational
  "root": "/path/that/was/scanned",           // informational
  "projects": 7,                              // informational
  "sessions": [
    {
      "project": "alpha",                     // short project name
      "session": "a1b2c3d4",                  // short session id
      "verbs": ["npm run", "tar", "ssh"],     // ORDERED normalised commands
      "prompts": ["задеплой прод"],           // user prompts, cleaned
      "deep_tags": ["pkg-install", "systemd"] // infra tags found inside
                                              // command bodies (may be empty)
    }
  ]
}
```

`verbs` must be in execution order (the sequence miner depends on it);
`deep_tags` is a sorted set per session. Emit this shape from any source and
the whole pipeline — including the assisted ask-step run — works unchanged.
