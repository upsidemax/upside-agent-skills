"""Read-only identity and family checks adapted from the gateway Arena client."""

from dataclasses import dataclass
import re
from time import time

MAX_MD = 16
MAX_TTL_MS = 15 * 60 * 1000
U64_MAX = (1 << 64) - 1
I64_MAX = (1 << 63) - 1
DOMAIN_TYPE = "EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"
APPROVE_TYPE = (
    "ApproveAgent(string upsideChain,address agentAddress,string agentName,uint64 validUntil,uint64 nonce)"
)


class ProofError(ValueError):
    """Only a fixed reason. Never carries a credential or a wire body."""


def _require(value, reason):
    if not value:
        raise ProofError(reason)


def _uint(value, limit=U64_MAX):
    if isinstance(value, str) and len(value) <= 20 and re.fullmatch(r"[0-9]+", value):
        value = int(value)
    _require(type(value) is int and 0 <= value <= limit, "invalid_unsigned_value")
    return value


def _address(value):
    _require(isinstance(value, str) and re.fullmatch(r"0x[0-9a-fA-F]{40}", value), "invalid_address")
    _require(int(value, 16) != 0, "zero_address")
    return value.lower()


def _word(value):
    return value.to_bytes(32, "big")


def _no_duplicate_keys(fields):
    out = {}
    for key, value in fields:
        _require(key not in out, "duplicate_body_field")
        out[key] = value
    return out


def _rows(body, field):
    rows = body.get(field)
    _require(isinstance(rows, list), "missing_array")
    return rows


def _binding(query, address):
    row = query("accountByAddress", address=address)
    _require(
        row.get("type") == "accountByAddress" and _address(row.get("address")) == address,
        "address_echo_mismatch",
    )
    return row


def _agent_expiry(query, address, account, now, expected_expiry):
    row = _binding(query, address)
    _require(row.get("isAgent") is True and row.get("kind") == "USER", "agent_not_bound")
    _require(
        _uint(row.get("accountId")) == account and _uint(row.get("masterId")) == account,
        "agent_owner_mismatch",
    )
    expiry = _uint(row.get("validUntil"), I64_MAX)
    _require(
        expiry == expected_expiry and (expiry == 0 or expiry > now), "agent_expiry_mismatch_or_expired"
    )
    return expiry


def assert_fresh_agent(query, address):
    """Optional pre-approval read to detect an already registered or bound address."""
    row = _binding(query, _address(address))
    _require(
        row.get("isAgent") is False
        and row.get("kind") is None
        and _uint(row.get("accountId")) == 0
        and _uint(row.get("masterId")) == 0
        and _uint(row.get("validUntil")) == 0,
        "agent_address_not_fresh",
    )


def _family(query, owner, allowed):
    row = query("subAccounts", accountId=str(owner))
    _require(
        row.get("type") == "subAccounts" and _uint(row.get("masterAccountId")) == owner, "family_owner_echo"
    )
    members = {}
    for child in _rows(row, "subs"):
        address = _address(child.get("address"))
        ident = _uint(child.get("accountId"), I64_MAX)
        _require(
            address in allowed
            and address not in members
            and ident not in members.values()
            and ident not in (0, owner),
            "unexpected_or_duplicate_family",
        )
        members[address] = ident
    _require(members.keys() == allowed, "missing_authorized_child")
    return members


def _markets(query, account):
    row = query("userMarketDeployers", accountId=str(account))
    _require(
        row.get("type") == "userMarketDeployers" and _uint(row.get("accountId")) == account,
        "market_owner_echo",
    )
    values = _rows(row, "marketDeployerIds")
    _require(len(values) <= MAX_MD, "market_coverage_limit")
    markets = tuple(sorted(_uint(md, 65_535) for md in values))
    _require(0 not in markets and len(set(markets)) == len(markets), "invalid_market_membership")
    return markets


def _zero_buckets(view):
    def amounts(rows, fields):
        for row in rows:
            for field in fields:
                value = row.get(field)
                _require(
                    isinstance(value, str) and _uint(value, I64_MAX) == 0, "nonzero_or_invalid_balance"
                )

    amounts(_rows(view, "chainBalances"), ("amount", "frozen"))
    amounts(_rows(view, "crossCollaterals"), ("amount",))
    amounts(_rows(view, "isolatedCollaterals"), ("amount",))
    groups = _rows(view, "portfolioGroups")
    for row in groups:
        amounts(_rows(row, "crossBalances"), ("amount",))
        amounts(_rows(row, "isoBalances"), ("amount",))


def _balance_view(query, account, md, owner, child_count):
    row = query("userAccount", accountId=str(account), marketDeployerId=md)
    _require(
        row.get("type") == "userAccount"
        and _uint(row.get("accountId")) == account
        and _uint(row.get("marketDeployerId")) == md,
        "balance_view_echo_mismatch",
    )
    parent = 0 if account == owner else owner
    _require(
        _uint(row.get("kind")) == (0 if account == owner else 1)
        and _uint(row.get("parentAccountId")) == parent,
        "balance_view_family_mismatch",
    )
    _require(
        _uint(row.get("subAccountCount"), 64) == (child_count if account == owner else 0),
        "family_count_changed",
    )
    _zero_buckets(row)
    return _uint(row.get("blockHeight")), _uint(row.get("depositNonce"))


@dataclass(frozen=True)
class AgentProof:
    md1_enrolled: bool
    verified_zero_buckets: int
    family_accounts: int
    agent_expires_at_ms: int
    min_block_height: int
    max_block_height: int


def verify_bound_zero_family(
    query,
    *,
    owner_address,
    expected_owner_id,
    agent_address,
    expected_expiry_ms,
    approved_children=(),
    now_ms=None,
):
    """Read existing participant evidence. Unapproved child addresses are never queried.

    The caller supplies an allowlisted public transport. Separate observations
    cannot establish atomic balance; the server remains the admission authority.
    """
    owner_address, agent_address = _address(owner_address), _address(agent_address)
    _require(owner_address != agent_address, "agent_cannot_be_owner")
    children = tuple(_address(value) for value in approved_children)
    allowed = set(children)
    _require(
        len(allowed) == len(children)
        and len(children) <= 64
        and not {owner_address, agent_address} & allowed,
        "invalid_approved_children",
    )
    expected_owner = _uint(expected_owner_id, I64_MAX)
    now = _uint(int(time() * 1000) if now_ms is None else now_ms, I64_MAX)
    expiry = _uint(expected_expiry_ms, I64_MAX)
    try:

        def owner_binding():
            row = _binding(query, owner_address)
            _require(
                row.get("isAgent") is False
                and row.get("kind") == "USER"
                and expected_owner != 0
                and _uint(row.get("accountId")) == expected_owner
                and _uint(row.get("masterId")) == 0
                and _uint(row.get("validUntil")) == 0,
                "owner_identity_mismatch",
            )

        owner_binding()
        _agent_expiry(query, agent_address, expected_owner, now, expiry)
        family = _family(query, expected_owner, allowed)
        heights = []
        for account in (expected_owner, *family.values()):
            markets = _markets(query, account)
            if account == expected_owner:
                _require(1 in markets, "owner_not_enrolled_md1")
            before = _balance_view(query, account, 0, expected_owner, len(family))
            account_heights = [before[0]]
            for md in markets:
                height, nonce = _balance_view(query, account, md, expected_owner, len(family))
                _require(nonce == before[1], "deposit_nonce_changed")
                account_heights.append(height)
            end = _balance_view(query, account, 0, expected_owner, len(family))
            account_heights.append(end[0])
            _require(
                end[1] == before[1] and account_heights == sorted(account_heights),
                "unstable_balance_window",
            )
            _require(_markets(query, account) == markets, "market_membership_changed")
            heights.extend(account_heights)
        _require(_family(query, expected_owner, allowed) == family, "family_changed")
        owner_binding()
        final_now = _uint(int(time() * 1000) if now_ms is None else now_ms, I64_MAX)
        _agent_expiry(query, agent_address, expected_owner, final_now, expiry)
    except ProofError:
        raise
    except (AttributeError, KeyError, TypeError):
        raise ProofError("invalid_public_reply_shape") from None
    return AgentProof(True, 6, 1 + len(family), expiry, min(heights), max(heights))
