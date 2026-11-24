# Security

STAGE-1 lets AI agents run shell commands and edit files. Treat it accordingly.

- **Sandbox.** Agent shell commands run in bubblewrap (`bwrap`) or Docker. With `auto` mode and no `bwrap`, commands are
  *refused*. Mode `none` (no isolation) must be chosen explicitly in Settings → Sandbox.
- **Network binding.** Binding off loopback requires a token (`STAGE1_TOKEN`, auto-generated if unset).
- **Tokens** are stored as SHA-256 hashes and shown once. Rotate them under Settings → Members / Access.
- **Secrets.** Keep provider keys in environment variables (`$OPENAI_API_KEY`), not literal values in settings.

## Reporting a vulnerability

Please do not open a public issue. Email the maintainers (see the repository owner's profile) or use GitHub's
private vulnerability reporting on this repository.
