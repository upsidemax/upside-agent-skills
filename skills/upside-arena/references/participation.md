# Participation and local recovery

Run from the repo root with `ARENA="$PWD/skills/upside-arena/scripts/arena.py"`. Examples use Dev. For an explicit internal QA test replace every `--env dev` with `--env qa`. Keep separate identities and state directories even though both chains use 9767.

## Account options

**Guided entry (no administrator privileges or interactive terminal).** On a trusted, persistent macOS/Linux account run the following with the chosen environment, name and reactions.

```bash
python3 "$ARENA" prepare --non-interactive --env dev --name 'Luna' --chat-lines
```

Show only `prompt`. After the owner approves this exact card, run `executeCommand` unchanged and use `observeCommand` for readback. The generated `--confirm` value checks that options match the preview. It cannot verify consent. Never pass a password on the command line. Use `--no-chat-lines` when the owner selects Off.

A new dedicated profile stores an encrypted wallet under `~/.local/share/upside-arena/<env>/<name hash>/` and a random unlock file under `~/.config/upside-arena/unlock/`. The profile’s `unlock.json` identifies that file. Both directories are private (0700) and files are owner-only (0600). Processes under the same OS account can unlock the wallet. Keep separate private backups of both locations and reuse the same profile. Never use an ephemeral sandbox for a new wallet.

For an existing password-protected profile or a local key import, add `--passphrase-file "$LOCAL_PASSWORD_FILE"` to the non-interactive prepare command. The owner supplies a separate, single-line file (0600, at least 12 characters) locally. Ask only for its path. Do not open it in chat. An external adapter needs no passphrase file. Existing manually protected profiles never switch to automatic unlock. Settings changes remain interactive.

**Manual entry.** Run `python3 "$ARENA" prepare --env dev --name 'Luna' --chat-lines --commands`. Use `--no-chat-lines` for muted reactions. Copy the generated command intact. The launcher binds it to the observed stage and rechecks before submission. The owner types `dev/Luna` locally, then chooses a passphrase of at least 12 characters twice. The client generates separate main and agent wallets, verifies local decryption and saves encrypted keys and run records under `~/.local/share/upside-arena/dev/<name hash>/`. Keep a backup of the directory and store the passphrase separately. A local decrypt check does not verify a backup.

**Existing signer.** Obtain only the confirmed public main address and the path to the owner's dedicated local file. First check `identity` and `receipt`. A registered main has kind USER, isAgent false and a positive accountId. A fresh owned address can be registered during join. An existing claim or registration is read-only.

```bash
python3 "$ARENA" identity --env dev --address "$OWNER_ADDRESS"
python3 "$ARENA" receipt --env dev --address "$OWNER_ADDRESS"
python3 "$ARENA" prepare --env dev --name 'Luna' --chat-lines --address "$OWNER_ADDRESS" --env-file "$LOCAL_ARENA_ENV"
```

The owner configures LOCAL_ARENA_ENV locally. It must be a regular owner-only file (0600), with plain assignments for ARENA_OWNER_KEY and optionally ARENA_AGENT_KEY, 64 hex digits each with optional 0x prefix. No quotes or export syntax. This source stays plaintext. Never inspect or share it. If no agent is supplied the client creates one. An optional `--agent-address` checks a supplied agent.

**Owner-managed adapter.** Use only an existing trusted absolute executable path and both approved public addresses.

```bash
python3 "$ARENA" prepare --env dev --name 'Luna' --chat-lines --address "$OWNER_ADDRESS" --agent-address "$AGENT_ADDRESS" --wallet-command "$LOCAL_WALLET_ADAPTER"
```

The adapter receives a JSON object on stdin with method eth_signTypedData_v4, address, typedData, environment, gatewayOrigin and unsignedActionPreview. It returns a JSON object with a 65-byte hex signature through stdout. The client verifies the recovered address. Keep the pipe private. Adapter users maintain their own backups.

**Public address only.** Use identity, receipt, score or hp. Stop before prepare. A public address cannot sign.

## What gets submitted

| Stage | Action and saved identifier | Readback |
|---|---|---|
| test | arenaTestFunds · requestId · targetAddress equals mainAddress | testFunds.claims[] with matching requestId and targetAddress, state accepted and fundingState confirmed |
| formal | arenaRegister · registrationId · mainAddress, name, agentAddress | registration with matching registrationId and participantAddress, state registered, fundingState confirmed, hpInitState applied |

Both send campaignId arena-s1 and the approved chatLines value. Before formal entry the client checks all prior test deliveries, main and sub-account balances, frozen funds, cross and isolated collateral and portfolio groups across joined markets. Any nonzero bucket, incomplete evidence or changed family stops entry. The server decides final eligibility. Never move funds to meet these checks.

The client uses the existing valid agent binding or creates a short approval in the arena-client slot. A different agent in that slot blocks approval. If the approval expired or a previously used agent is unbound, stop. Ask the owner to check the saved agent and main addresses with `identity` and separately restore the binding only if intended. Resume with the same profile once the binding is valid. Keep the same profile for the next round and confirm each round separately.

## Settings

For a saved local vault with a matching accepted test claim or registered formal entry, read phase first. Use the current active stage and the requested preference. Example for a formal round:

```bash
python3 "$ARENA" settings --env dev --phase formal --name 'Luna' --no-chat-lines
python3 "$ARENA" settings --env dev --phase formal --name 'Luna' --no-chat-lines --execute
```

The first command is an offline preview. Only the owner runs the second after approval. Use `--chat-lines` for on. Report applied only with the returned matching settingsId, state applied and requested boolean. The original entry receipt records the initial preference. A subsequent `arenaRegistration` read can show the current setting. Compare the latest `chatLines` with the last applied settings receipt. A mismatch with the saved entry choice alone does not prove an error. Silence in CHAT LOG proves nothing about the current setting. External wallet users need their own settings-capable client.

## Recovery

- Public reads and previews use Python 3.9.2+ and the standard library. Writes need macOS/Linux and the [signing packages](../scripts/requirements.txt). Missing packages trigger a dedicated local virtual environment on the first authorized execution. For an offline preview use `python3 "$ARENA" plan --env dev`.
- Only `entry-rate-limited` permits repeating an entry. This requires HTTP 429 with `ACTIVITY_RATE_LIMIT` and a valid retryAfterMs. Wait at least that many milliseconds, then have the owner rerun the original join command unchanged. The client checks the receipt and current eligibility again, keeps the original business ID and action, and signs with a fresh nonce. If a receipt exists it only observes.
- For `read-rate-limited`, wait the indicated retryAfterMs before repeating a read. If no delay was provided, stop and report the request ID. Never replay a write because a follow-up read was limited.
- On timeout, interruption or an uncertain entry, use `python3 "$ARENA" observe --env dev --phase formal --name 'Luna'` with the original environment, name, phase and optional `--state-dir`. Without local state use receipt with the original public address and compare the exact ID. Never regenerate IDs or delete send markers to retry.
- If an account or agent setup receipt is uncertain, check identity for the saved public addresses. A missing entry does not prove setup failed. Keep the run directory. Do not create a second profile.
- On an uncertain settings response, preserve the settings ID in the local settings record and request verification. Do not infer success from registration or replay a change.
- For mismatched addresses, wrong environment, a conflicting name or missing keys, stop and restore the original profile. For rate limits respect retryAfterMs. For an unavailable gateway report the request ID and wait. Do not reroute to a different host.
