# Import an existing page-authorized Arena agent

Registration, test-fund claims, API Wallet creation and agent authorization or renewal are completed on the [Dev Arena page](https://dev.upsidemax.xyz/arena). If the user asks for any of these actions, link the page and stop. This guide only imports an agent that the page has already authorized; import does not create or change that authorization.

Never ask for a private key or passphrase in chat, inspect or log their contents, or put them in command arguments. Ask only for approved local file paths. Do not use generic registration, test-fund or delegation scripts for Arena.

## Local import

On a trusted POSIX host, the user privately saves the page-issued agent key and a separate strong passphrase in regular files outside the repository, each owned by their OS user with mode `0600`. The key file contains exactly one `ARENA_AGENT_KEY=0x<64 hexadecimal digits>` line. Keep the passphrase separate from the profile and back it up privately. Run from the repository root only after the user approves access to these paths. `Luna` is a local profile name; omitting `--name` selects `default`.

```bash
ARENA="$PWD/skills/upside-arena/scripts/arena.py"
python3 "$ARENA" import-agent --name Luna --env-file "$HOME/.private/arena.env" --passphrase-file "$HOME/.private/arena.pass"
python3 "$ARENA" binding --name Luna
python3 "$ARENA" receipt --name Luna
python3 "$ARENA" hp --name Luna
```

The launcher checks the agent, resolves its master account and verifies identity and Arena registration. The registration must already be complete, with confirmed funding and HP initialization. If state is incomplete, stop and direct the user to the page. Reauthorize an expired agent on the page, then import it under a fresh local profile name. Stop on unsupported reads, mismatched identities or unknown status.

The profile stores public metadata and an encrypted agent key. Import sends no exchange action and leaves the source files unchanged. After the user verifies the profile and their private recovery backup, they can remove the plaintext key file themselves. Supply the same passphrase-file path on each [trade preview](orders.md#launcher-commands). Read-only queries use the saved owner address without unlocking the agent.

## External agent adapter

For a page-authorized agent held by a trusted local signer, import only its public address:

```bash
ARENA="$PWD/skills/upside-arena/scripts/arena.py"
python3 "$ARENA" import-agent --name Luna --agent-address "$AGENT_ADDRESS"
```

Pass `--wallet-command /absolute/path/to/adapter` on each trade preview. The executable receives public intent and typed data on stdin and returns a JSON object with a 65-byte hexadecimal signature in `signature`. The recovered signer must be the saved agent. Never configure a main-wallet adapter.

## Legacy profiles

A legacy profile may contain owner and agent keys. The launcher refuses to unlock, overwrite or delete it. The user should privately back up the whole profile under `~/.local/share/upside-arena/dev/<profile-id>/` (or its selected `--state-dir`) and the corresponding unlock file under `~/.config/upside-arena/unlock/` if present, or their separate passphrase. Verify recovery before manually removing only that old profile and its dedicated unlock file. Preserve shared nonce directories. Import an already page-authorized agent under a fresh name. Never export an old owner key into the agent file.
