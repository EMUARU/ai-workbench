"""Private and general conversations, on top of OpenClaw's own memory.

Two OpenClaw agents, each with its own workspace and memory index:

- ``general`` (the everyday window) sees only general memory;
- ``private`` sees its own memory **and** general memory (read-only, through
  ``memory.search.extraPaths``); what it learns is written to private memory only.

Nothing here reimplements memory. This package renders the OpenClaw settings,
audits a live configuration for every known leak path, flags sensitive notes that
landed in general memory, and moves them to private memory. See docs/private-general.md.
"""
