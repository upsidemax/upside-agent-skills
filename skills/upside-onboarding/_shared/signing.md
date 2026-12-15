# Signing /exchange

## Envelope shape

Use `examples/common.py` → `sign_envelope` or `send_exchange`. The envelope contains `action`, `nonce` (integer ms), and `signature` with hex r/s and v 27 or 28. Keep invitation codes, signatures and private keys out of logs.

- Mainnet uses chainId 9788 and label `Mainnet`. Devnet uses 9767 and **`Testnet`**.
- `inviteCode` belongs at the top level for Mainnet registration. Devnet registration omits it.
- Only order, cancel, cancelByCloid, cancelAll and modify support top-level boolean `sync`. Use `sync=True` for synchronous results. Omission uses the server default. Neither `sync` nor `inviteCode` enters the digest.

## Two signing paths

The EIP-712 domain is Exchange, version 1, environment chainId and zero verifyingContract. See [authentication](https://docs.upsidemax.xyz/guide/authentication) and [the exact schemas](../../../examples/eip712.py).

**Typed** actions include registration, agent grants/revocations, collateral, deployer transfers, sub-account creation/transfers and vault, LP and MM operations. Put `string upsideChain` first in the struct and the matching label in action JSON. Sign nonce last as uint64. The helper fills the label and required approval defaults before sending. Preserve numeric JSON types for uint fields and decimal strings for amounts.

```text
RegisterAccount(string upsideChain,address address,uint64 nonce)
RegisterAccount(string upsideChain,address address,uint32 marketDeployerId,uint64 nonce)
ApproveAgent(string upsideChain,address agentAddress,string agentName,uint64 validUntil,uint64 nonce)
```

Presence of marketDeployerId selects the second registration schema even for zero. For createVaultSubAccount with name or description, include both strings, using an empty string for the unused one.

**Agent** actions such as order, cancel, modify and tpSl omit upsideChain. The signing path is independent of whether the signer is a master or authorized API wallet. Canonicalize the entire action with `json.dumps(action, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")`. Preserve nulls. Hash these bytes followed by the eight-byte big-endian nonce with keccak256. Sign `Agent(string source,bytes32 actionHash)` with source `b`.

## Nonces

Use a distinct Unix millisecond nonce per signer, coordinated across processes. The time window extends two days back and one day forward. A recent nonce set also applies. For duplicate in-flight requests or 10014, reconcile before sending any new action. Check the clock for 10010 or 10022.
