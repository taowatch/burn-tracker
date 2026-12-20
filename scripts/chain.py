import json
import os
import pathlib
import sys
import time

from substrateinterface import SubstrateInterface

ARCHIVE_RPCS = (
    "wss://archive.chain.opentensor.ai:443",
    "wss://bittensor-finney.api.onfinality.io/public-ws",
)
P = "0x658faa385070e074c85bf6b568cf0555"
PLAIN = dict(
    burn=P + "4c64018ba8475248d0e12a4c69d89bac",
    rec=P + "5ebed771c1b5aa7118785d812b018b98",
    iss=P + "57c875e4cff74148e4628f264b974c80",
    bps=P + "4df25233a2007b4979f87ea9f5743bd7",
    mode=P + "c85fdcb5bca625dcbfbc4618b50fd8cd",
    now="0xf0c365c3cf59d671eb72da0e7a4113c49f1f0515f462cdcf84e0f1d6045dfcbb",
)
SUBNET_TAO = P + "7a57dce016211512d1700561066b85a3"
SUBNET_ALPHA_IN = P + "2ce12f7007574647d692ac7edf8b7a53"
START_BLOCK = 9737441
TAX_START_BLOCK = 9737501
BLOCKS_PER_YEAR = 2628000
BLOCKS_PER_DAY = 7200
MIN_POOL = 1_000_000
MODE_BURN = 0
ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "daily.json"


def le(v):
    return int.from_bytes(bytes.fromhex(v[2:]), "little") if v else 0


def netuid_of(key):
    return int.from_bytes(bytes.fromhex(key[-4:]), "little")


def tax_rate(bps):
    return 1 - (1 - bps / 10000) ** (1 / BLOCKS_PER_YEAR)


def write_atomic(path, text):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def load_data():
    if not DATA.exists():
        return {"days": [], "subnetTax": {"block": None, "tax": {}}}
    data = json.loads(DATA.read_text())
    if isinstance(data, list):
        legacy = ROOT / "subnet_tax.json"
        state = json.loads(legacy.read_text()) if legacy.exists() else {"block": None, "tax": {}}
        data = {"days": data, "subnetTax": state}
    return data


class Chain:
    def __init__(self, urls=ARCHIVE_RPCS, attempts=8):
        self.urls = list(urls)
        self.attempts = attempts
        self.i = 0
        self.s = None
        self._hash = {}

    @property
    def url(self):
        return self.urls[self.i % len(self.urls)]

    def retry(self, fn):
        last = None
        for i in range(self.attempts):
            try:
                if self.s is None:
                    self.s = SubstrateInterface(url=self.url)
                return fn()
            except Exception as e:
                last = e
                print(f"rpc error on {self.url}: {e}", file=sys.stderr, flush=True)
                self.s = None
                self.i += 1
                time.sleep(min(30, 2 ** (i // len(self.urls))))
        raise last

    def rpc(self, method, params):
        def call():
            r = self.s.rpc_request(method, params)
            if "error" in r:
                raise RuntimeError(f"{method}: {r['error']}")
            return r["result"]
        return self.retry(call)

    def head(self):
        h = self.rpc("chain_getFinalizedHead", [])
        return int(self.rpc("chain_getHeader", [h])["number"], 16)

    def hash(self, block):
        if block not in self._hash:
            self._hash[block] = self.rpc("chain_getBlockHash", [block])
        return self._hash[block]

    def keys(self, prefix, h):
        out, start = [], prefix
        while True:
            r = self.rpc("state_getKeysPaged", [prefix, 1000, start, h])
            out += r
            if len(r) < 1000:
                return out
            start = r[-1]

    def query(self, keys, h):
        if not keys:
            return {}
        return dict(self.rpc("state_queryStorageAt", [keys, h])[0]["changes"])

    def plain(self, block):
        d = self.query(list(PLAIN.values()), self.hash(block))
        return {n: le(d.get(k)) for n, k in PLAIN.items()}

    def point(self, block):
        p = self.plain(block)
        return dict(block=block, ts=p["now"], burned=p["burn"], issuance=p["iss"])

    def timestamp(self, block):
        return le(self.rpc("state_getStorage", [PLAIN["now"], self.hash(block)]))

    def netuid_map(self, prefix, block):
        h = self.hash(block)
        return {netuid_of(k): le(v) for k, v in self.query(self.keys(prefix, h), h).items()}

    def pools(self, block):
        return self.netuid_map(SUBNET_TAO, block)

    def query_map(self, module, item, block):
        h = self.hash(block)
        return self.retry(lambda: [(k.value, v.value) for k, v in self.s.query_map(module, item, block_hash=h)])

    def first_block_at_or_after(self, ts_ms, lo, hi):
        while lo < hi:
            mid = (lo + hi) // 2
            if self.timestamp(mid) >= ts_ms:
                hi = mid
            else:
                lo = mid + 1
        return lo


def pool_tax(chain, start, end, step=600):
    start = max(start, TAX_START_BLOCK)
    if end <= start:
        return {}
    points = list(range(start, end, step)) + [end]
    samples = []
    for b in points:
        p = chain.plain(b)
        samples.append((b, chain.pools(b), p["bps"], p["mode"]))
    tax = {}
    for (b0, p0, bps, mode), (b1, p1, _, _) in zip(samples, samples[1:]):
        if mode != MODE_BURN:
            continue
        r, n = tax_rate(bps), b1 - b0
        for k in set(p0) | set(p1):
            if k == 0:
                continue
            a, c = p0.get(k, 0), p1.get(k, 0)
            a, c = (a if a > MIN_POOL else 0), (c if c > MIN_POOL else 0)
            tax[k] = tax.get(k, 0) + (a + c) / 2 * r * n
    return tax
