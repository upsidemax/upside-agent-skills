# Register a wallet

1. State the network. For an existing address query `{"type":"accountByAddress","address":"0x…"}`. An accountId of "0" means unregistered. Check isAgent and kind before treating a resolved ID as the wallet’s own.
2. On Mainnet set the single-use six-character `UPSIDE_INVITE_CODE` locally. Devnet needs none. Never ask for a private key.
3. Run `python3 examples/01_register.py` locally for a fresh wallet. Back up the gitignored .env securely. The test drive keeps its own per-host session.
4. Read `response.accountId` and `response.enrolledMarketDeployerId`. The latter can be zero. Follow [funding](funding.md) and [balance checks](query-account.md).

## Request

```json
{"action":{"type":"registerAccount","upsideChain":"Mainnet","address":"0x…"},"nonce":1778572816871,"signature":{"r":"0x…","s":"0x…","v":27},"inviteCode":"<code>"}
```

Omit marketDeployerId for the default, pass numeric 0 to skip enrollment or a positive ID to choose a deployer. This changes the [signed schema](../_shared/signing.md). The helper accepts `register_account(pk, market_deployer_id=1)`.

## Common failure modes

On 409 or timeout resolve the original address before another attempt. For 400 check upsideChain, inviteCode placement and parameter types. For 403 check code validity. For 503 wait until the service is available. See [registerAccount](https://docs.upsidemax.xyz/exchange/register-account).
