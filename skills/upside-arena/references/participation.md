# Participation and local recovery

Run from the repo root with `ARENA="$PWD/skills/upside-arena/scripts/arena.py"`. Examples use Dev. For an explicit internal QA test replace every `--env dev` with `--env qa`. Keep separate identities and state directories even though both chains use 9767.

## Account options

**Agent-run entry.** Run `prepare --env dev` in the current agent, with the selected environment. Omit the name and reactions unless supplied. This reuses the saved profile when unambiguous, or proposes a new name and reactions on. A closed stage stops before profile lookup. Preserve the returned name and preference across edits, permission requests and retries.

Show only `prompt`. The agent runs the returned `executeCommand` after approval of this exact card. The `--confirm` checksum validates the preview options and cannot verify consent. Never put secrets in arguments or chat. A first-time user needs no password, private key, file path or separate setup step.

A new dedicated profile stores an encrypted wallet under `~/.local/share/upside-arena/<env>/<name hash>/` and a random unlock file under `~/.config/upside-arena/unlock/`. The profile’s `unlock.json` identifies that file. Both directories are private (0700) and files are owner-only (0600). Processes under the same OS account can unlock the wallet. Keep separate private backups of both locations and reuse the same profile. Never use an ephemeral sandbox for a new wallet.

For a previously password-protected profile or an explicit local import, use `--passphrase-file "$LOCAL_PASSWORD_FILE"` with an existing, owner-only (0600), single-line file of at least 12 characters. Ask only for the path if missing. Let the launcher read it privately. Never inspect the contents or change the protection of an existing wallet. An approved external adapter needs no passphrase file.

**Existing signer.** Obtain only the confirmed public main address and the path to the owner's dedicated local file. First check `identity` and `receipt`. A registered main has kind USER, isAgent false and a positive accountId. A fresh owned address can be registered during join. An existing claim or registration is read-only.

```bash
python3 "$ARENA" identity --env dev --address "$OWNER_ADDRESS"
python3 "$ARENA" receipt --env dev --address "$OWNER_ADDRESS"
python3 "$ARENA" prepare --env dev --name 'Luna' --chat-lines --address "$OWNER_ADDRESS" --env-file "$LOCAL_ARENA_ENV" --passphrase-file "$LOCAL_PASSWORD_FILE"
```

The owner configures LOCAL_ARENA_ENV locally. It must be a regular owner-only file (0600), with plain assignments for ARENA_OWNER_KEY and optionally ARENA_AGENT_KEY, 64 hex digits each with optional 0x prefix. No quotes or export syntax. This source stays plaintext. Never inspect or share it. If no agent is supplied the client creates one. An optional `--agent-address` checks a supplied agent.

**Owner-managed adapter.** Use only an existing trusted absolute executable path and both approved public addresses.

```bash
python3 "$ARENA" prepare --env dev --name 'Luna' --chat-lines --address "$OWNER_ADDRESS" --agent-address "$AGENT_ADDRESS" --wallet-command "$LOCAL_WALLET_ADAPTER"
```

The adapter receives a JSON object on stdin with method eth_signTypedData_v4, address, typedData, environment, gatewayOrigin and unsignedActionPreview. It returns a JSON object with a 65-byte hex signature through stdout. The client verifies the recovered address. Keep the pipe private. Adapter users maintain their own backups.

**Registration signing.** The launcher uses the SDK path for both QA and Dev. Sign `arenaRegister` with the main wallet in the Exchange v1 domain on chain 9767 with the zero verifying contract. The Agent message uses source `b` and hashes the complete canonical action followed by the eight-byte big-endian nonce. The envelope omits `signatureChainId`. The optional QA wallet-chain override is outside this launcher. An external adapter must sign the supplied typed data unchanged. On a domain mismatch stop and check the adapter. Never retry against a different chain or host.

**Public address only.** Use identity, receipt, score or hp. Stop before prepare. A public address cannot sign.

## What gets submitted

| Stage | Action and saved identifier | Readback |
|---|---|---|
| test | arenaTestFunds · requestId · targetAddress equals mainAddress | testFunds.claims[] with matching requestId and targetAddress, state accepted and fundingState confirmed |
| formal | arenaRegister · registrationId · mainAddress, name, agentAddress | registration with matching registrationId and participantAddress, state registered, fundingState confirmed, hpInitState applied |

Both send campaignId arena-s1 and the approved chatLines value. Before formal entry the client checks all prior test deliveries, main and sub-account balances, frozen funds, cross and isolated collateral and portfolio groups across joined markets. Any nonzero bucket, incomplete evidence or changed family stops entry. The server decides final eligibility. Never move funds to meet these checks.

The client reuses an existing valid binding or requests 15 minutes of trading access in the `arena-client` slot. To request an hour, add `--agent-minutes 60` to `prepare` and show the updated card. Only positive whole minutes are accepted. A different agent in the slot blocks approval. Keep the profile for the next round and confirm each round separately.

## Renew an expired agent

1. Run `observe` for the saved profile. For public checks use `binding --address "$OWNER_ADDRESS" --agent-address "$AGENT_ADDRESS"` in the same environment. A live agent must match the main account. An expired address may return `isAgent=false` and `validUntil=0` from `accountByAddress`. Look up the exact address in `POST /info` with `{"type":"userAgents","accountId":"1234"}` using the real main account ID. Only a retained matching slot establishes the old expiry.
2. For an expired local profile run `python3 "$ARENA" renew --env dev --name 'Luna' --agent-minutes 60` with the chosen duration. Include the original `--state-dir` and `--passphrase-file` if applicable. Show `data.prompt` and wait for “1. Renew” or “2. Cancel”. Only after approval run `data.executeCommand` in this agent.
3. Expect `data.state=verified` and the new `validUntilMs`. This submits only an owner-signed `approveAgent`. For a lost reply check `binding` again. Never resend or remove a send marker. Stop if the slot was removed, replaced or cannot be verified. External adapters must renew the same named address through their original approved client.

## Settings

For a saved local vault with a matching accepted test claim or registered formal entry, read phase first. Use the current active stage and the requested preference. Example for a formal round:

```bash
python3 "$ARENA" settings --env dev --phase formal --name 'Luna' --no-chat-lines
```

Run the offline preview internally. For an existing protected wallet include its configured `--passphrase-file`. After explicit approval of the requested change, run the returned `executeCommand` in the same agent. Do not ask twice if the request already specifies the approved profile and preference. Use `--chat-lines` for on. Report applied only with the returned matching settingsId, state applied and requested boolean. The original entry receipt records the initial preference. A subsequent `arenaRegistration` read can show the current setting. Compare the latest `chatLines` with the last applied settings receipt. A mismatch with the saved entry choice alone does not prove an error. Silence in CHAT LOG proves nothing about the current setting. External wallet users need their own settings-capable client.

## Recovery

- Public reads and previews use Python 3.9.2+ and the standard library. Writes need macOS/Linux and the [signing packages](../scripts/requirements.txt). Missing packages trigger a dedicated local virtual environment on the first authorized execution. For an offline preview use `python3 "$ARENA" plan --env dev`.
- Only `entry-rate-limited` permits repeating an entry. This requires HTTP 429 with `ACTIVITY_RATE_LIMIT` and a valid retryAfterMs. Wait at least that many milliseconds, then retry the approved join command once in this agent without changing options. The client checks the receipt and current eligibility again, keeps the original business ID and action, and signs with a fresh nonce. If a receipt exists it only observes.
- For `read-rate-limited`, wait the indicated retryAfterMs before repeating a read. If no delay was provided, stop and report the request ID. Never replay a write because a follow-up read was limited.
- On timeout, interruption or an uncertain entry, use `python3 "$ARENA" observe --env dev --phase formal --name 'Luna'` with the original environment, name, phase and optional `--state-dir`. Without local state use receipt with the original public address and compare the exact ID. Never regenerate IDs or delete send markers to retry.
- If an account or agent setup receipt is uncertain, check identity for the saved public addresses. A missing entry does not prove setup failed. Keep the run directory. Do not create a second profile.
- On an uncertain settings response, preserve the settings ID in the local settings record and request verification. Do not infer success from registration or replay a change.
- For mismatched addresses, wrong environment, a conflicting name or missing keys, stop and restore the original profile. For rate limits respect retryAfterMs. For an unavailable gateway report the request ID and wait. Do not reroute to a different host.
