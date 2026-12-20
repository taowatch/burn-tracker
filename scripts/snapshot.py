import json
import re
import sys

from chain import (BLOCKS_PER_DAY, MIN_POOL, MODE_BURN, ROOT, START_BLOCK,
                   SUBNET_ALPHA_IN, TAX_START_BLOCK, Chain, load_data, pool_tax, tax_rate,
                   write_atomic)

PAGE = ROOT / "index.html"
RECENT_DAYS = 2
RECENT_STEP = 600
WINDOWS = (1, 7, 30)


def main():
    data = load_data()
    days, state = data["days"], data["subnetTax"]
    chain = Chain()
    head = chain.head()
    first = max(START_BLOCK, head - RECENT_DAYS * BLOCKS_PER_DAY)
    series = [chain.point(b) for b in list(range(first, head, RECENT_STEP)) + [head]]
    anchors = {f"{d}d": chain.point(head - d * BLOCKS_PER_DAY)
               for d in WINDOWS if head - d * BLOCKS_PER_DAY >= START_BLOCK}
    cur = chain.plain(head)
    r = tax_rate(cur["bps"])
    tax = {int(k): v for k, v in state["tax"].items()}
    tax_at_daily = sum(tax.values())
    for k, v in pool_tax(chain, state["block"] or TAX_START_BLOCK, head).items():
        tax[k] = tax.get(k, 0) + v
    tao, ain = chain.pools(head), chain.netuid_map(SUBNET_ALPHA_IN, head)
    names = {k: (v or {}).get("subnet_name", "") for k, v in chain.query_map("SubtensorModule", "SubnetIdentitiesV3", head)}
    syms = dict(chain.query_map("SubtensorModule", "TokenSymbol", head))
    subnets = []
    for k in sorted(tao):
        if k == 0:
            continue
        t, a = tao[k], ain.get(k, 0)
        price = t / a if a else 0
        subnets.append(dict(
            netuid=k, name=names.get(k, ""), symbol=syms.get(k, ""), tao=t, alphaIn=a, price=price,
            taxPerDay=t * (1 - (1 - r) ** BLOCKS_PER_DAY) if t > MIN_POOL and cur["mode"] == MODE_BURN else 0,
            taxSince=round(tax.get(k, 0)),
        ))
    out = dict(head=head, ts=cur["now"], burned=cur["burn"], recycled=cur["rec"], issuance=cur["iss"],
               bps=cur["bps"], mode=cur["mode"], start=START_BLOCK, taxStart=TAX_START_BLOCK,
               startTs=chain.timestamp(START_BLOCK), series=series, anchors=anchors,
               subnets=subnets, daily=days, taxAtDaily=round(tax_at_daily))
    blob = json.dumps(out, ensure_ascii=False).replace("</", "<\\/")
    txt, n = re.subn(r'(<script type="application/json" id="snap">).*?(</script>)',
                     lambda m: m.group(1) + blob + m.group(2), PAGE.read_text(), count=1, flags=re.S)
    if n != 1:
        raise SystemExit("snapshot block not found in index.html")
    write_atomic(PAGE, txt)
    print("snapshot", head, cur["burn"] / 1e9, file=sys.stderr)


if __name__ == "__main__":
    main()
