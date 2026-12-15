# Public API request index

Use the section for the requested task. Open the linked page for required fields, limits, roles and response details. Examples show request shapes with illustrative IDs, prices and addresses. Replace every example value and check units. Confirm writes with the user before signing. For sub-account or vault operations read [account routing](accounts-vaults.md).

## info

POST these bodies to `/info` without signing.

- [`accountByAddress`](https://docs.upsidemax.xyz/info/account-by-address) `{"type":"accountByAddress","address":"0xabc...123"}`
- [`appHashVotes`](https://docs.upsidemax.xyz/info/app-hash-votes) `{"type":"appHashVotes"}`
- [`candleSnapshot`](https://docs.upsidemax.xyz/info/candle-snapshot) `{"type":"candleSnapshot","asset":"1","interval":"1m","startTime":1782205172447,"endTime":1782291572447}`
- [`configs`](https://docs.upsidemax.xyz/info/configs) `{"type":"configs","marketDeployerId":0}`
- [`l2Book`](https://docs.upsidemax.xyz/info/l2-book) `{"type":"l2Book","asset":"1"}`
- [`marketState`](https://docs.upsidemax.xyz/info/market-state) `{"type":"marketState","asset":"1"}`
- [`mdOperators`](https://docs.upsidemax.xyz/info/md-operators) `{"type":"mdOperators","marketDeployerId":1}`
- [`operatorGrants`](https://docs.upsidemax.xyz/info/operator-grants) `{"type":"operatorGrants","accountId":"1"}`
- [`orderHistory`](https://docs.upsidemax.xyz/info/order-history) `{"type":"orderHistory","accountId":"5"}`
- [`ordersByCloids`](https://docs.upsidemax.xyz/info/orders-by-cloids) `{"type":"ordersByCloids","accountId":"1002","marketDeployerId":1,"cloids":["1778844423064","1778844423078"]}`
- [`ordersByIds`](https://docs.upsidemax.xyz/info/orders-by-ids) `{"type":"ordersByIds","marketDeployerId":1,"orderIds":["8280","8281"]}`
- [`proposalStatus`](https://docs.upsidemax.xyz/info/proposal-status) `{"type":"proposalStatus","proposalId":17}`
- [`shareGroupState`](https://docs.upsidemax.xyz/info/share-group-state) `{"type":"shareGroupState","groupId":0}`
- [`subAccounts`](https://docs.upsidemax.xyz/info/sub-accounts) `{"type":"subAccounts","accountId":"5"}`
- [`ticker`](https://docs.upsidemax.xyz/info/ticker) `{"type":"ticker","asset":"1"}`
- [`ulpVaultInfo`](https://docs.upsidemax.xyz/info/ulp-vault-info) `{"type":"ulpVaultInfo"}`
- [`userAccount`](https://docs.upsidemax.xyz/info/user-account) `{"type":"userAccount","accountId":"5","marketDeployerId":1}`
- [`userAgents`](https://docs.upsidemax.xyz/info/user-agents) `{"type":"userAgents","accountId":"5"}`
- [`userFills`](https://docs.upsidemax.xyz/info/user-fills) `{"type":"userFills","accountId":"5","contractId":1}`
- [`userFundingFlows`](https://docs.upsidemax.xyz/info/user-funding-flows) `{"type":"userFundingFlows","accountId":"5"}`
- [`userMarketDeployers`](https://docs.upsidemax.xyz/info/user-market-deployers) `{"type":"userMarketDeployers","accountId":"5"}`
- [`userOrders`](https://docs.upsidemax.xyz/info/user-orders) `{"type":"userOrders","accountId":"5","marketDeployerId":1,"contractId":0}`
- [`userProposals`](https://docs.upsidemax.xyz/info/user-proposals) `{"type":"userProposals","accountId":"5"}`
- [`userVaultEquities`](https://docs.upsidemax.xyz/info/user-vault-equities) `{"type":"userVaultEquities","accountId":"5"}`
- [`userVaults`](https://docs.upsidemax.xyz/info/user-vaults) `{"type":"userVaults","accountId":"5"}`
- [`validators`](https://docs.upsidemax.xyz/info/validators) `{"type":"validators"}`
- [`vaultApplications`](https://docs.upsidemax.xyz/info/vault-applications) `{"type":"vaultApplications","vaultAddress":"0x5afe0000000000000000000000000000000000a1"}`
- [`vaultDepositors`](https://docs.upsidemax.xyz/info/vault-depositors) `{"type":"vaultDepositors","vaultAccountId":"2301","accountId":"5"}`
- [`vaultDetails`](https://docs.upsidemax.xyz/info/vault-details) `{"type":"vaultDetails","vaultAccountId":"2301","accountId":"5"}`

## exchange

These are actions only. Sign with [common.py](../../../examples/common.py) and POST the envelope to `/exchange`. [Signing rules](../../upside-onboarding/_shared/signing.md) cover inviteCode and sync.

- [`approveAgent`](https://docs.upsidemax.xyz/exchange/approve-agent) `{"type":"approveAgent","upsideChain":"Mainnet","agentAddress":"0xabc0000000000000000000000000000000000001","agentName":"bot1","validUntil":0}`
- [`approveMmApplication`](https://docs.upsidemax.xyz/exchange/approve-mm-application) `{"type":"approveMmApplication","upsideChain":"Mainnet","vaultAddress":"0x5afe0000000000000000000000000000000000a1","mmAddress":"0x5afe0000000000000000000000000000000000b2","applicationId":"17"}`
- [`cancelAll`](https://docs.upsidemax.xyz/exchange/cancel-all) `{"type":"cancelAll","a":1}`
- [`cancelByCloid`](https://docs.upsidemax.xyz/exchange/cancel-by-cloid) `{"type":"cancelByCloid","cancels":[{"a":1,"cloid":"1778763737044"}]}`
- [`cancelConditional`](https://docs.upsidemax.xyz/exchange/cancel-conditional) `{"type":"cancelConditional","oid":734796988633055604}`
- [`cancelTpSl`](https://docs.upsidemax.xyz/exchange/cancel-tp-sl) `{"type":"cancelTpSl","a":1,"positionSide":0}`
- [`cancel`](https://docs.upsidemax.xyz/exchange/cancel) `{"type":"cancel","cancels":[{"a":1,"o":3},{"a":1,"c":"1778763737044"}]}`
- [`createSubAccount`](https://docs.upsidemax.xyz/exchange/create-sub-account) `{"type":"createSubAccount","upsideChain":"Mainnet"}`
- [`enrollUserToMarketDeployer`](https://docs.upsidemax.xyz/exchange/enroll-user-to-market-deployer) `{"type":"enrollUserToMarketDeployer","marketDeployerId":2}`
- [`lockCollateral`](https://docs.upsidemax.xyz/exchange/lock-collateral) `{"type":"lockCollateral","upsideChain":"Mainnet","marketDeployerId":1,"coinId":1,"amount":"1000"}`
- [`lockIntoShareGroup`](https://docs.upsidemax.xyz/exchange/lock-into-share-group) `{"type":"lockIntoShareGroup","groupId":3,"coinId":1,"amount":"1000"}`
- [`lpDeposit`](https://docs.upsidemax.xyz/exchange/lp-deposit) `{"type":"lpDeposit","upsideChain":"Mainnet","vaultAddress":"0x5afe0000000000000000000000000000000000a1","amount":"1000000000"}`
- [`lpRefinance`](https://docs.upsidemax.xyz/exchange/lp-refinance) `{"type":"lpRefinance","upsideChain":"Mainnet","vaultAddress":"0x5afe0000000000000000000000000000000000a1","mmAddress":"0x5afe0000000000000000000000000000000000b2","principal":"2000000000","rateBps":1200,"firstLoss":"300000000","marginCallRatioBps":4000,"liquidationRatioBps":5000,"expectedPrincipal":"0"}`
- [`lpWithdraw`](https://docs.upsidemax.xyz/exchange/lp-withdraw) `{"type":"lpWithdraw","upsideChain":"Mainnet","vaultAddress":"0x5afe0000000000000000000000000000000000a1","amount":"1000000000"}`
- [`mmDeposit`](https://docs.upsidemax.xyz/exchange/mm-deposit) `{"type":"mmDeposit","upsideChain":"Mainnet","vaultAddress":"0x5afe0000000000000000000000000000000000b2","amount":"500000000"}`
- [`mmTransferToLp`](https://docs.upsidemax.xyz/exchange/mm-transfer-to-lp) `{"type":"mmTransferToLp","upsideChain":"Mainnet","vaultAddress":"0x5afe0000000000000000000000000000000000b2","amount":"50000000"}`
- [`mmWithdraw`](https://docs.upsidemax.xyz/exchange/mm-withdraw) `{"type":"mmWithdraw","upsideChain":"Mainnet","vaultAddress":"0x5afe0000000000000000000000000000000000b2","amount":"50000000","principalAmount":"30000000"}`
- [`modify`](https://docs.upsidemax.xyz/exchange/modify) `{"type":"modify","a":1,"oid":12345,"p":"150","s":"8"}`
- [`order`](https://docs.upsidemax.xyz/exchange/order) `{"type":"order","orders":[{"a":1,"b":true,"p":"100","s":"10","r":false,"t":{"limit":{"tif":"Gtc"}}}],"grouping":"na"}`
- [`registerAccount`](https://docs.upsidemax.xyz/exchange/register-account) `{"type":"registerAccount","upsideChain":"Mainnet","address":"0x7b94aeea275c43ab537a8cd55f7551688c6521ad"}`
- [`rejectMmApplication`](https://docs.upsidemax.xyz/exchange/reject-mm-application) `{"type":"rejectMmApplication","upsideChain":"Mainnet","vaultAddress":"0x5afe0000000000000000000000000000000000a1","mmAddress":"0x5afe0000000000000000000000000000000000b2","applicationId":"17"}`
- [`revokeAgent`](https://docs.upsidemax.xyz/exchange/revoke-agent) `{"type":"revokeAgent","upsideChain":"Mainnet","agentAddress":"0xabc0000000000000000000000000000000000001"}`
- [`setMarginShareType`](https://docs.upsidemax.xyz/exchange/set-margin-share-type) `{"type":"setMarginShareType","marginShareType":1}`
- [`tpSl`](https://docs.upsidemax.xyz/exchange/tp-sl) `{"type":"tpSl","a":1,"positionSide":0,"isPositionTpsl":true,"tpPrice":"90000","slPrice":"80000","tpLimitPrice":"90000","slLimitPrice":"80000","tpSize":"0","slSize":"0","tpTriggerType":0,"slTriggerType":0,"tpOrderType":1,"slOrderType":1}`
- [`transferBetweenDeployers`](https://docs.upsidemax.xyz/exchange/transfer-between-deployers) `{"type":"transferBetweenDeployers","upsideChain":"Mainnet","fromMarketDeployerId":1,"toMarketDeployerId":2,"coinId":1,"amount":"1000"}`
- [`transferMasterToSub`](https://docs.upsidemax.xyz/exchange/transfer-master-to-sub) `{"type":"transferMasterToSub","upsideChain":"Mainnet","subAddress":"0x3333000000000000000000000000000000004444","marketDeployerId":1,"coinId":1,"amount":"300"}`
- [`transferMdToShareGroup`](https://docs.upsidemax.xyz/exchange/transfer-md-to-share-group) `{"type":"transferMdToShareGroup","marketDeployerId":1,"groupId":3,"coinId":1,"amount":"1000"}`
- [`transferShareGroupToMd`](https://docs.upsidemax.xyz/exchange/transfer-share-group-to-md) `{"type":"transferShareGroupToMd","groupId":3,"marketDeployerId":1,"coinId":1,"amount":"1000"}`
- [`transferSubToMaster`](https://docs.upsidemax.xyz/exchange/transfer-sub-to-master) `{"type":"transferSubToMaster","upsideChain":"Mainnet","subAddress":"0x3333000000000000000000000000000000004444","marketDeployerId":1,"coinId":1,"amount":"300"}`
- [`unlockCollateral`](https://docs.upsidemax.xyz/exchange/unlock-collateral) `{"type":"unlockCollateral","upsideChain":"Mainnet","marketDeployerId":1,"coinId":1,"amount":"1000"}`
- [`unlockFromShareGroup`](https://docs.upsidemax.xyz/exchange/unlock-from-share-group) `{"type":"unlockFromShareGroup","groupId":3,"coinId":1,"amount":"1000"}`
- [`updateIsolatedMargin`](https://docs.upsidemax.xyz/exchange/update-isolated-margin) `{"type":"updateIsolatedMargin","asset":1,"isBuy":true,"ntli":5000}`
- [`updateLeverage`](https://docs.upsidemax.xyz/exchange/update-leverage) `{"type":"updateLeverage","a":1,"leverage":20}`
- [`updateMarginMode`](https://docs.upsidemax.xyz/exchange/update-margin-mode) `{"type":"updateMarginMode","asset":1,"isCross":false,"isHedge":false}`
- [`updateSlippageSetting`](https://docs.upsidemax.xyz/exchange/update-slippage-setting) `{"type":"updateSlippageSetting","marketDeployerId":1,"marketSlippageBps":500}`
- [`vaultDeposit`](https://docs.upsidemax.xyz/exchange/vault-deposit) `{"type":"vaultDeposit","upsideChain":"Mainnet","vaultAddress":"0x5afe0000000000000000000000000000000000c3","amount":"100000000"}`
- [`vaultRedeem`](https://docs.upsidemax.xyz/exchange/vault-redeem) `{"type":"vaultRedeem","upsideChain":"Mainnet","vaultAddress":"0x5afe0000000000000000000000000000000000c3","shares":"40000000"}`

## websocket

Wrap each subscription as described in [channels](../../upside-websocket/references/channels.md).

- [`allMarkets`](https://docs.upsidemax.xyz/websocket/all-markets) `{"type":"allMarkets"}`
- [`bbo`](https://docs.upsidemax.xyz/websocket/bbo) `{"type":"bbo","asset":"1"}`
- [`candle`](https://docs.upsidemax.xyz/websocket/candle) `{"type":"candle","asset":"1","interval":"1m"}`
- [`config`](https://docs.upsidemax.xyz/websocket/config) `{"type":"config"}`
- [`l2Book`](https://docs.upsidemax.xyz/websocket/l2-book) `{"type":"l2Book","asset":"1"}`
- [`openOrders`](https://docs.upsidemax.xyz/websocket/open-orders) `{"type":"openOrders","user":"0xabc...123"}`
- [`orderUpdates`](https://docs.upsidemax.xyz/websocket/order-updates) `{"type":"orderUpdates","user":"0xabc...123"}`
- [`ticker`](https://docs.upsidemax.xyz/websocket/ticker) `{"type":"ticker","asset":"1"}`
- [`trades`](https://docs.upsidemax.xyz/websocket/trades) `{"type":"trades","asset":"1"}`
- [`userAccount`](https://docs.upsidemax.xyz/websocket/user-account) `{"type":"userAccount","user":"0xabc...123","marketDeployerId":1}`
- [`userFills`](https://docs.upsidemax.xyz/websocket/user-fills) `{"type":"userFills","user":"0xabc...123"}`
- [`userVaultUpdates`](https://docs.upsidemax.xyz/websocket/user-vault-updates) `{"type":"userVaultUpdates","user":"0x7a1c000000000000000000000000000000000002"}`
