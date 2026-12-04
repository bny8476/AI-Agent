# Security

## Workspace & Path Protection (`PathValidator`)
- Rejects directory traversal (`../`) and absolute paths outside the workspace root.
- Validates directory symlinks (`validate_directory`) before recursing.
- Blocks sensitive files (`.env`, `.env.*`, `id_rsa`, `id_ed25519`, `id_ecdsa`, `id_dsa`, `.pem`, `.key`, `.p12`, `.pfx`).
- Rejects files larger than 5 MB (`validate_file`) and restricted system directories (`C:\Windows`, `C:\Program Files`, `/etc`, `/usr`, `/bin`, `/sbin`, `/System`).
- `ProjectManager` supports `allowed_roots` to restrict project registration to approved directories.

## Safe Command Execution (`command_runner.py`)
- Executes commands only inside a validated workspace `cwd` with `shell=False` and restricted `env`.
- Blocks destructive commands (`rm`, `del`, `rmdir`, `format`, `shutdown`, `mkfs`, `dd`).
- Requires explicit `approved=True` for any command outside the allowlist (`pytest`, `python`, `git`, `ls`, `dir`, `npm`).
