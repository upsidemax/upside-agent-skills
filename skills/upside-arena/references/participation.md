# Use a page-authorized Arena agent

## Registration and test funds

Send the user to the [Dev Arena page](https://dev.upsidemax.xyz/arena). They complete registration, claim any applicable test funds and authorize their agent wallet there. The user obtains the agent private key directly from the page. The Arena skill never generates private keys, signs as the owner, enrolls users, claims funds or changes delegation. For voice preferences use the page.

**Never paste private keys or passphrases into chat.** Never ask for their contents, read them with a tool, put them in command arguments, export them to the environment, or log them. Use the bundled launcher with paths only. Do not substitute generic onboarding or demo scripts.

## Local import

On a trusted persistent POSIX host, have the user privately save two separate regular files outside the repository, owned by their OS user and mode 0600 from creation. No links, including symlinks in parent directories. Use the physical absolute path. The agent file contains exactly one line in the form `ARENA_AGENT_KEY=0x<64 hexadecimal digits>`. No quotes, comments, extra keys, shell syntax or owner key. The passphrase file contains a strong unique passphrase on one line (at least 12 characters). Keep the passphrase separate from the profile and back it up privately.

Run from the repository root after the user approves access to these paths. Luna is a local profile label. Omitting `--name` at import selects `default`.

```bash
ARENA="$PWD/skills/upside-arena/scripts/arena.py"
python3 "$ARENA" import-agent --name Luna --env-file "$HOME/.private/arena.env" --passphrase-file "$HOME/.private/arena.pass"
python3 "$ARENA" binding --name Luna
python3 "$ARENA" receipt --name Luna
python3 "$ARENA" hp --name Luna
```

The launcher checks the agent with `accountByAddress`, resolves its master ID with `addressByAccount`, verifies both addresses and reads `arenaRegistration` for the current phase. The launcher compares `stage`, `dataPhase` and `stageVersion` on the phase reads before and after the receipt check. Each view can advance its own display revision independently. Only a registered participant with confirmed funding and applied HP initialization can import. For incomplete state, finish the process on the page and wait for funding and HP. An expired agent can appear unbound. Reauthorize on the page and import the authorized agent under a fresh name. Stop on unsupported reads, mismatched identities or unknown status.

The profile stores public metadata including the owner address and an agent secret encrypted with scrypt and AES-GCM. Import sends no exchange action. The launcher leaves the source files untouched. Once the profile and recovery backup are verified, the user can remove their plaintext key file themselves. Supply the same `--passphrase-file` path on each [trade preview](orders.md#launcher-commands). Read-only queries use the saved owner without unlocking the agent.

## External agent adapter

For a page-authorized agent already held by a trusted local signer, use `import-agent --name Luna --agent-address "$AGENT_ADDRESS"` instead. This saves public metadata only. Pass `--wallet-command /absolute/path/to/adapter` on each trade preview. The executable receives public intent and typed data on stdin and returns a JSON object with a 65-byte hex signature in `signature`. The recovered signer must be the saved agent. Never configure a main wallet adapter.

## Legacy profiles

A legacy profile may contain owner and agent keys. The launcher refuses to unlock, overwrite or delete it. The user should privately back up the whole profile under `~/.local/share/upside-arena/dev/<profile-id>/` (or the selected `--state-dir`) and the corresponding unlock file under `~/.config/upside-arena/unlock/` if present, or their separate passphrase. The profile ID is the first 24 lowercase hex digits of SHA-256 of the UTF-8 profile name. Verify recovery before manually removing only that old profile and its dedicated unlock file. Preserve shared nonce directories. Complete registration on the page and use a fresh profile name for import. Never export an old owner key into the agent file.
