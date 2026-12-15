# Sub-accounts and vaults

Check the network, owner, target address and Market Deployer. Use the [request index](api-index.md) for wire examples. Before any write show the signing account, target, amount in raw and display units, and resulting permissions or lockup. Follow [confirmation](../../upside-onboarding/_shared/confirming-response.md).

## Sub-accounts

1. Resolve the master with `accountByAddress`. Read `subAccounts` and check [creation eligibility](https://docs.upsidemax.xyz/guide/sub-accounts). From the third sub-account the volume check combines the master and its sub-accounts.
2. The master signs `createSubAccount`. Save the chain-assigned address. A sub-account has no private key. Use `transferMasterToSub` or `transferSubToMaster` with `subAddress`, `marketDeployerId`, `coinId` and raw string `amount`. Both ends use the same Market Deployer. Return funds to the master before withdrawal.
3. For trading, verify ownership and put the target in **action.vaultAddress** before signing with the master. Use one target per batch. Never fall back to the master on a routing error. Agents cannot sign for sub-accounts.

Supported routes include order, modify, cancel, cancelByCloid, cancelAll, tpSl, cancelTpSl, cancelConditional, updateLeverage, updateIsolatedMargin, updateMarginMode, setMarginShareType and updateSlippageSetting. Read positions and orders with the target's own accountId.

## Vaults

- Discover the pool with `ulpVaultInfo` and `vaultDetails`. Read `userVaultEquities` and `userVaults` before and after changes. Check current NAV, lockup and daily redemption limits.
- `vaultDeposit` takes an amount. `vaultRedeem` takes shares. Both sign the vault address as a business field. Never substitute a sub-account address.
- For LP/MM workflows verify the role, application ID, principal, rate and risk ratios against `vaultApplications` and [vault rules](https://docs.upsidemax.xyz/guide/vaults). A withdrawal may require review. Reconcile LP/MM operations through REST. Only ULP activity streams on `userVaultUpdates`.
