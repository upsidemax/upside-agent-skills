"""
EIP-712 signing for the UpsideMAX `/exchange` endpoint.

Digest is standard EIP-712 (domain name="Exchange" / version="1" / chainId /
verifyingContract=0x0). The chainId depends on the environment — 9788 on Mainnet,
9767 on Devnet — and both signing paths use it. Two auto-routed paths, selected by
``action["type"]``:

* **Agent path** (trading / programmatic, most actions): the whole canonical action
  is folded into one ``actionHash`` carried by ``Agent(string source, bytes32 actionHash)``.
* **Typed path** (fund / permission actions): a per-action field-level EIP-712 struct.
  Includes registerAccount / approveAgent / revokeAgent / lockCollateral /
  unlockCollateral / transferBetweenDeployers.

Field encoding: string -> keccak256(utf8); address -> 20 bytes left-padded to 32;
uintN -> 32-byte big-endian.
"""

import json
from urllib.parse import urlsplit

from eth_utils import keccak

# ── domain (must match the server of the environment you send to) ──
MAINNET_CHAIN_ID = 9788   # https://api.upsidemax.xyz
DEVNET_CHAIN_ID = 9767    # https://api-dev.upsidemax.xyz
_CHAIN_IDS_BY_HOST = {
    "api.upsidemax.xyz": MAINNET_CHAIN_ID,
    "upsidemax.xyz": MAINNET_CHAIN_ID,  # Legacy Mainnet configurations.
    "api-dev.upsidemax.xyz": DEVNET_CHAIN_ID,
    "dev.upsidemax.xyz": DEVNET_CHAIN_ID,  # Legacy Devnet configurations.
}
NAME = "Exchange"
VERSION = "1"
SOURCE = "b"  # Agent-path environment tag

_AGENT_TYPE = b"Agent(string source,bytes32 actionHash)"


def _uint(v) -> bytes:
    """Encode uint. Missing (None) defaults to 0 — matches server treatment of
    optional numeric fields like `validUntil` (0 = permanent)."""
    if v is None:
        v = 0
    return int(v).to_bytes(32, "big")


def _addr(s) -> bytes:
    if s is None:
        raise ValueError("EIP-712 address field is missing")
    h = s[2:] if s[:2] in ("0x", "0X") else s
    if len(h) != 40:
        raise ValueError(f"EIP-712 bad address: {s!r}")
    return b"\x00" * 12 + bytes.fromhex(h)


def _str(s) -> bytes:
    """Encode string. Missing (None) defaults to empty — matches server
    treatment of optional string fields like `agentName` (empty = anon slot)."""
    if s is None:
        s = ""
    return keccak(str(s).encode())


# Field order and widths are part of the EIP-712 type hash.
_TYPED = {
    "registerAccount": "RegisterAccount(string upsideChain,address address,uint64 nonce)",
    "approveAgent": "ApproveAgent(string upsideChain,address agentAddress,string agentName,uint64 validUntil,uint64 nonce)",
    "revokeAgent": "RevokeAgent(string upsideChain,address agentAddress,uint64 nonce)",
    "lockCollateral": "LockCollateral(string upsideChain,uint32 marketDeployerId,uint32 coinId,string amount,uint64 nonce)",
    "unlockCollateral": "UnlockCollateral(string upsideChain,uint32 marketDeployerId,uint32 coinId,string amount,uint64 nonce)",
    "transferBetweenDeployers": "TransferBetweenDeployers(string upsideChain,uint32 fromMarketDeployerId,uint32 toMarketDeployerId,uint32 coinId,string amount,uint64 nonce)",
    "createSubAccount": "CreateSubAccount(string upsideChain,uint64 nonce)",
    "transferMasterToSub": "TransferMasterToSub(string upsideChain,address subAddress,uint32 marketDeployerId,uint32 coinId,string amount,uint64 nonce)",
    "transferSubToMaster": "TransferSubToMaster(string upsideChain,address subAddress,uint32 marketDeployerId,uint32 coinId,string amount,uint64 nonce)",
    "createVaultSubAccount": "CreateVaultSubAccount(string upsideChain,address vaultAddress,uint64 nonce)",
    "transferVaultToSub": "TransferVaultToSub(string upsideChain,address vaultAddress,address subAddress,uint32 marketDeployerId,uint32 coinId,string amount,uint64 nonce)",
    "transferSubToVault": "TransferSubToVault(string upsideChain,address vaultAddress,address subAddress,uint32 marketDeployerId,uint32 coinId,string amount,uint64 nonce)",
    "lpDeposit": "LpDeposit(string upsideChain,address vaultAddress,string amount,uint64 nonce)",
    "lpWithdraw": "LpWithdraw(string upsideChain,address vaultAddress,string amount,uint64 nonce)",
    "lpRefinance": "LpRefinance(string upsideChain,address vaultAddress,address mmAddress,string principal,uint32 rateBps,string firstLoss,uint32 marginCallRatioBps,uint32 liquidationRatioBps,string expectedPrincipal,uint64 nonce)",
    "approveMmApplication": "ApproveMmApplication(string upsideChain,address vaultAddress,address mmAddress,string applicationId,uint64 nonce)",
    "rejectMmApplication": "RejectMmApplication(string upsideChain,address vaultAddress,address mmAddress,string applicationId,uint64 nonce)",
    "mmDeposit": "MmDeposit(string upsideChain,address vaultAddress,string amount,uint64 nonce)",
    "mmWithdraw": "MmWithdraw(string upsideChain,address vaultAddress,string amount,string principalAmount,uint64 nonce)",
    "mmTransferToLp": "MmTransferToLp(string upsideChain,address vaultAddress,string amount,uint64 nonce)",
    "vaultDeposit": "VaultDeposit(string upsideChain,address vaultAddress,string amount,uint64 nonce)",
    "vaultRedeem": "VaultRedeem(string upsideChain,address vaultAddress,string shares,uint64 nonce)",
}


def _typed_hash(action, nonce, chain_id):
    network = {MAINNET_CHAIN_ID: "Mainnet", DEVNET_CHAIN_ID: "Testnet"}.get(chain_id)
    if not network or action.setdefault("upsideChain", network) != network:
        raise ValueError("upsideChain must match the signing environment")
    kind = action["type"]
    schema = _TYPED[kind]
    if kind == "registerAccount" and "marketDeployerId" in action:
        schema = "RegisterAccount(string upsideChain,address address,uint32 marketDeployerId,uint64 nonce)"
    if kind == "createVaultSubAccount" and ("name" in action or "description" in action):
        schema = "CreateVaultSubAccount(string upsideChain,address vaultAddress,string name,string description,uint64 nonce)"
        action.setdefault("name", "")
        action.setdefault("description", "")
    if kind == "approveAgent":
        action.setdefault("agentName", "")
        action.setdefault("validUntil", 0)

    words = [keccak(schema.encode())]
    for field in schema.split("(")[1][:-1].split(","):
        typ, key = field.split()
        value = nonce if key == "nonce" else action[key]
        if typ.startswith("uint"):
            if type(value) is not int or not 0 <= value < 2 ** int(typ[4:]):
                raise ValueError(f"{key} must be a {typ} integer")
            words.append(_uint(value))
        elif not isinstance(value, str):
            raise ValueError(f"{key} must be a string")
        else:
            words.append(_addr(value) if typ == "address" else _str(value))
    return keccak(b"".join(words))


def chain_id_for(base_url: str) -> int:
    """Chain id of the environment ``base_url`` points at.

    Mainnet (api.upsidemax.xyz) → 9788, Devnet (api-dev.upsidemax.xyz) → 9767; the
    web-app hosts (upsidemax.xyz, dev.upsidemax.xyz) map the same way. Any other
    host is refused: pass the chain id explicitly (UPSIDE_CHAIN_ID) instead of
    guessing, because a signature over the wrong chain id is rejected (401).
    """
    host = urlsplit(base_url if "://" in base_url else "//" + base_url).hostname
    if host not in _CHAIN_IDS_BY_HOST:
        raise ValueError(f"unknown environment {base_url!r}: set UPSIDE_CHAIN_ID "
                         f"({MAINNET_CHAIN_ID} = Mainnet, {DEVNET_CHAIN_ID} = Devnet)")
    return _CHAIN_IDS_BY_HOST[host]


def _domain_separator(chain_id: int) -> bytes:
    dom_type = (b"EIP712Domain(string name,string version,"
                b"uint256 chainId,address verifyingContract)")
    return keccak(
        keccak(dom_type)
        + keccak(NAME.encode())
        + keccak(VERSION.encode())
        + _uint(chain_id)
        + b"\x00" * 32  # verifyingContract = 0x0
    )


def eip712_digest(action: dict, nonce: int, chain_id: int) -> bytes:
    """Compute the 32-byte EIP-712 digest for ``action`` + ``nonce``.

    ``chain_id`` is the environment's chain id (see :func:`chain_id_for`); the
    Agent path and the typed path both sign over it.

    Routes by ``action["type"]`` to the Agent or typed path. For typed actions,
    mutates ``action`` in-place to inject default values for optional fields
    (e.g. approveAgent's ``agentName`` / ``validUntil``) so that the wire JSON
    matches what we signed. Raises on a typed action with a missing REQUIRED
    field (e.g. approveAgent without agentAddress).
    """
    action_type = action.get("type")
    if action_type in _TYPED:
        struct_hash = _typed_hash(action, nonce, chain_id)
    elif "upsideChain" in action:
        raise ValueError("Agent actions must omit upsideChain")
    else:
        canonical = json.dumps(action, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        action_hash = keccak(canonical + int(nonce).to_bytes(8, "big"))
        struct_hash = keccak(keccak(_AGENT_TYPE) + keccak(SOURCE.encode()) + action_hash)
    return keccak(b"\x19\x01" + _domain_separator(chain_id) + struct_hash)


def sign_signature(private_key, action: dict, nonce: int, chain_id: int) -> dict:
    """Sign ``action`` + ``nonce`` and return the envelope ``signature`` dict."""
    from eth_account import Account

    digest = eip712_digest(action, nonce, chain_id)
    sig = Account._sign_hash(digest, private_key)
    return {
        "r": "0x" + sig.r.to_bytes(32, "big").hex(),
        "s": "0x" + sig.s.to_bytes(32, "big").hex(),
        "v": sig.v if sig.v >= 27 else sig.v + 27,
    }
