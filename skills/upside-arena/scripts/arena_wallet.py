"""Local profile storage and owner-controlled signing for Arena."""

from contextlib import contextmanager
import fcntl
import hashlib
from itertools import chain
import json
import os
from pathlib import Path
import re
import secrets
import selectors
import signal
import stat
import subprocess
import time

# Observation never imports a signing dependency or unlocks the vault.
import arena_protocol as protocol

from arena_api import CAMPAIGN, CHAIN, ENVIRONMENTS, Rejected, canonical, check_agent_action, need, profile_root


def private_read(path, limit=65536):
    path = Path(path)
    s = path.lstat()
    need(
        stat.S_ISREG(s.st_mode)
        and s.st_uid == os.getuid()
        and s.st_nlink == 1
        and stat.S_IMODE(s.st_mode) == 0o600,
        "unsafe-local-file",
    )
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as f:
        t = os.fstat(f.fileno())
        need((s.st_dev, s.st_ino) == (t.st_dev, t.st_ino) and t.st_size <= limit, "local-file-changed")
        data = f.read(limit + 1)
        need(len(data) <= limit, "local-file-too-large")
        return data


@contextmanager
def local_publication():
    """Defer the CLI alarm only while committing or removing a local file."""
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)


class Vault:
    def __init__(self, path, *, create=True):
        self.path = Path(path).expanduser()
        if create and not self.path.exists():
            self.path.mkdir(mode=0o700, parents=True, exist_ok=True)
        s = self.path.lstat()
        need(
            stat.S_ISDIR(s.st_mode)
            and not stat.S_ISLNK(s.st_mode)
            and s.st_uid == os.getuid()
            and stat.S_IMODE(s.st_mode) == 0o700,
            "unsafe-state-directory",
        )

    def load(self, name):
        return json.loads(private_read(self.path / name), object_pairs_hook=protocol._no_duplicate_keys)

    def has(self, name):
        return (self.path / name).exists()

    def save(self, name, value, *, replace_entry=False):
        # Only the locked enrollment path can transition an entry marker.
        if replace_entry:
            need(name in ("sent-entry-formal.json", "sent-entry-test.json"), "invalid-entry-marker")
        self._save(name, value, replace_entry)

    def reserve_nonce(self, address, timestamp):
        """Lock order: profile, then local environment/chain/signer."""
        env = self.load("scope.json")["environment"]
        self.scope(env, readonly=True)
        address = protocol._address(address)
        root = Vault(profile_root(env) / f".nonces-{CHAIN}")
        shared = Vault(root.path / address)
        profile = hashlib.sha256(os.fsencode(self.path.resolve())).hexdigest()
        imported = f"imported-{profile}.json"
        with shared.lock():
            migrate = not shared.has(imported)
            if shared.has("watermark.json"):
                previous = shared.load("watermark.json")["nonce"]
            else:
                need(migrate, "missing-nonce-watermark")
                previous = 0
            need(type(previous) is int and 0 <= previous < protocol.I64_MAX, "invalid-nonce-watermark")
            # Each profile can bring older independent state, even if another
            # profile already initialized this signer. Legacy sends lack signer IDs.
            if migrate:
                legacy = f"nonce-{address}.json"
                for path in chain(self.path.glob(legacy), self.path.glob("sent-*.json")):
                    value = self.load(path.name)["nonce"]
                    need(type(value) is int and 0 <= value < protocol.I64_MAX, "invalid-nonce-watermark")
                    previous = max(previous, value)
            nonce = max(timestamp, previous + 1)
            shared._save("watermark.json", {"nonce": nonce}, True)
            if migrate:
                # A deadline between these writes only repeats the max scan.
                shared.save(imported, {"nonce": nonce})
            return nonce

    @local_publication()
    def consume_preview(self, name):
        (self.path / name).unlink()
        self.sync_directory()

    def sync_directory(self):
        fd = os.open(self.path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    @local_publication()
    def _save(self, name, value, replace):
        temp = self.path / (".new-" + secrets.token_hex(8))
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(canonical(value))
                f.flush()
                os.fsync(f.fileno())
            if replace:
                os.replace(temp, self.path / name)
            else:
                os.link(temp, self.path / name, follow_symlinks=False)
        finally:
            temp.unlink(missing_ok=True)
            self.sync_directory()

    @contextmanager
    def lock(self):
        p = self.path / "run.lock"
        fd = os.open(p, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            s = os.fstat(fd)
            need(
                stat.S_ISREG(s.st_mode)
                and s.st_uid == os.getuid()
                and s.st_nlink == 1
                and stat.S_IMODE(s.st_mode) == 0o600,
                "unsafe-lock",
            )
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Rejected("another-operation-running") from None
            yield
        finally:
            os.close(fd)

    def scope(self, env, readonly=False):
        expected = {
            "environment": env,
            "gatewayOrigin": "https://" + ENVIRONMENTS[env],
            "chainId": CHAIN,
            "campaignId": CAMPAIGN,
        }
        if self.has("scope.json"):
            saved = self.load("scope.json")
            # Accept the previous Dev origin only for an otherwise identical scope.
            # The saved value never selects the network destination.
            legacy_dev = env == "dev" and saved == dict(expected, gatewayOrigin="https://dev.upsidemax.xyz")
            need(saved == expected or legacy_dev, "state-environment-conflict")
        else:
            # A legacy/partially initialized vault has no provable environment. No inference.
            need(
                not readonly and not any(p.name != "run.lock" for p in self.path.iterdir()),
                "unscoped-state-review-required",
            )
            self.save("scope.json", expected)

    def local_password(self, *, create=False):
        """A dedicated test wallet may opt into same-user unlock on a persistent host."""
        root = Path.home() / ".config/upside-arena/unlock"
        if not self.has("unlock.json"):
            need(create and not self.has("vault.json"), "owner-passphrase-file-required")
            store = Vault(root)
            name = secrets.token_hex(16) + ".json"
            store.save(name, {"password": secrets.token_urlsafe(32)})
            self.save("unlock.json", {"file": name})
        name = self.load("unlock.json").get("file")
        need(
            isinstance(name, str) and re.fullmatch(r"[0-9a-f]{32}\.json", name), "invalid-unlock-reference"
        )
        need((root / name).is_file(), "restore-original-unlock-file")
        return Vault(root).load(name)["password"]

    def encrypt(self, secret, password):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

        need(len(password) >= 12, "passphrase-at-least-12-characters")
        salt = secrets.token_bytes(16)
        nonce = secrets.token_bytes(12)
        key = Scrypt(salt=salt, length=32, n=16384, r=8, p=1).derive(password.encode())
        cipher = AESGCM(key).encrypt(nonce, canonical(secret), b"upside-arena-v1")
        self.save(
            "vault.json",
            {"version": 1, "salt": salt.hex(), "nonce": nonce.hex(), "ciphertext": cipher.hex()},
        )

    def decrypt(self, password):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

        x = self.load("vault.json")
        need(x.get("version") == 1, "unsupported-vault")
        try:
            key = Scrypt(salt=bytes.fromhex(x["salt"]), length=32, n=16384, r=8, p=1).derive(
                password.encode()
            )
            raw = AESGCM(key).decrypt(
                bytes.fromhex(x["nonce"]), bytes.fromhex(x["ciphertext"]), b"upside-arena-v1"
            )
            return json.loads(raw)
        except Exception:
            raise Rejected("vault-unlock-failed") from None


def local_env(path):
    # Not shell syntax: never source/eval/expand this file. No inherited env secrets.
    out = {}
    for line in private_read(path, 16384).decode().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        k, sep, v = line.partition("=")
        need(sep and k in {"ARENA_OWNER_KEY", "ARENA_AGENT_KEY"} and k not in out, "invalid-env-file")
        need(re.fullmatch(r"(0x)?[0-9a-fA-F]{64}", v) is not None, "invalid-env-key")
        out[k] = v.removeprefix("0x")
    need("ARENA_OWNER_KEY" in out, "owner-key-required")
    return out


class Signer:
    def __init__(self, secret=None, address=None, command=None, env=None):
        from eth_keys import keys

        self.key = keys.PrivateKey(bytes.fromhex(secret)) if secret else None
        self.address = self.key.public_key.to_address() if self.key else protocol._address(address)
        self.command = command
        self.env = env

    def sign(self, typed, digest, action=None, *, end=None):
        from eth_keys import keys

        if self.key:
            s = self.key.sign_msg_hash(digest)
        else:
            # External local wallet adapter receives only typed public intent; never a key.
            request = canonical(
                {
                    "method": "eth_signTypedData_v4",
                    "address": self.address,
                    "typedData": typed,
                    "environment": self.env,
                    "gatewayOrigin": "https://" + ENVIRONMENTS[self.env] if self.env else None,
                    "unsignedActionPreview": action,
                }
            )
            # Adapter argv contains no secrets; cap output and reap its entire process group.
            end = min(end if end is not None else float("inf"), time.monotonic() + 30)
            need(end > time.monotonic(), "wallet-signing-timeout")
            p = subprocess.Popen(
                [self.command],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                bufsize=0,
            )
            output = bytearray()
            try:
                os.set_blocking(p.stdin.fileno(), False)
                pending = memoryview(request)
                with selectors.DefaultSelector() as sel:
                    sel.register(p.stdin, selectors.EVENT_WRITE)
                    sel.register(p.stdout, selectors.EVENT_READ)
                    while sel.get_map():
                        left = end - time.monotonic()
                        need(left > 0, "wallet-signing-timeout")
                        events = sel.select(left)
                        need(events, "wallet-signing-timeout")
                        for key, _ in events:
                            if key.fileobj is p.stdin:
                                try:
                                    pending = pending[os.write(key.fd, pending):]
                                except BlockingIOError:
                                    continue
                                if not pending:
                                    sel.unregister(p.stdin)
                                    p.stdin.close()
                            else:
                                chunk = os.read(key.fd, 4097 - len(output))
                                if not chunk:
                                    sel.unregister(p.stdout)
                                output.extend(chunk)
                                need(len(output) <= 4096, "wallet-output-too-large")
                status = p.wait(timeout=max(0, end - time.monotonic()))
                need(status == 0, "wallet-signing-failed")
            except subprocess.TimeoutExpired:
                raise Rejected("wallet-signing-timeout") from None
            finally:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                if p.stdin and not p.stdin.closed:
                    p.stdin.close()
                p.stdout.close()
                p.wait()
            row = json.loads(output, object_pairs_hook=protocol._no_duplicate_keys)
            raw = bytes.fromhex(row["signature"].removeprefix("0x"))
            need(len(raw) == 65, "wallet-signature-shape")
            v = raw[64]
            s = keys.Signature(raw[:64] + bytes([v - 27 if v in (27, 28) else v]))
        need(
            s.recover_public_key_from_msg_hash(digest).to_address() == self.address,
            "wallet-signer-mismatch",
        )
        return {"r": f"0x{s.r:064x}", "s": f"0x{s.s:064x}", "v": s.v + 27}


def envelope(signer, action, nonce, *, delegated=False, end=None):
    from eth_utils import keccak

    domain = {"name": "Exchange", "version": "1", "chainId": CHAIN, "verifyingContract": "0x" + "0" * 40}
    dt = [
        {"name": n, "type": t}
        for n, t in [
            ("name", "string"),
            ("version", "string"),
            ("chainId", "uint256"),
            ("verifyingContract", "address"),
        ]
    ]
    dh = keccak(
        keccak(text=protocol.DOMAIN_TYPE)
        + keccak(text="Exchange")
        + keccak(text="1")
        + protocol._word(CHAIN)
        + bytes(32)
    )
    if delegated:
        check_agent_action(action)
    kind = action["type"]
    if kind == "registerAccount":
        fields = [
            ("upsideChain", "string"),
            ("address", "address"),
            ("marketDeployerId", "uint32"),
            ("nonce", "uint64"),
        ]
        primary = "RegisterAccount"
        message = dict(action)
        message.pop("type")
        message["nonce"] = nonce
        sh = keccak(
            keccak(
                text="RegisterAccount(string upsideChain,address address,uint32 marketDeployerId,uint64 nonce)"
            )
            + keccak(text="Testnet")
            + protocol._word(int(signer.address, 16))
            + protocol._word(1)
            + protocol._word(nonce)
        )
    elif kind == "approveAgent":
        fields = [
            ("upsideChain", "string"),
            ("agentAddress", "address"),
            ("agentName", "string"),
            ("validUntil", "uint64"),
            ("nonce", "uint64"),
        ]
        primary = "ApproveAgent"
        message = dict(action)
        message.pop("type")
        message["nonce"] = nonce
        sh = keccak(
            keccak(text=protocol.APPROVE_TYPE)
            + keccak(text="Testnet")
            + protocol._word(int(action["agentAddress"], 16))
            + keccak(text=action["agentName"])
            + protocol._word(action["validUntil"])
            + protocol._word(nonce)
        )
    else:
        need(
            kind in {"enrollUserToMarketDeployer", "arenaRegister", "arenaTestFunds", "arenaSettings"}
            or delegated,
            "unsigned-operation",
        )
        primary = "Agent"
        fields = [("source", "string"), ("actionHash", "bytes32")]
        ah = keccak(canonical(action) + nonce.to_bytes(8, "big"))
        message = {"source": "b", "actionHash": "0x" + ah.hex()}
        sh = keccak(keccak(text="Agent(string source,bytes32 actionHash)") + keccak(text="b") + ah)
    typed = {
        "types": {"EIP712Domain": dt, primary: [{"name": n, "type": t} for n, t in fields]},
        "primaryType": primary,
        "domain": domain,
        "message": message,
    }
    return {
        "action": action,
        "nonce": nonce,
        "signature": signer.sign(typed, keccak(b"\x19\x01" + dh + sh), action, end=end),
    }
