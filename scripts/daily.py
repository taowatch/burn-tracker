import datetime as dt
import json
import sys

from chain import BLOCKS_PER_DAY, DATA, START_BLOCK, Chain, load_data, pool_tax, write_atomic


def day_ms(d):
    return int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp() * 1000)


def to_date(ms):
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).date()


def boundary(chain, d, guess, head):
    target = day_ms(d)
    lo, hi = max(START_BLOCK, guess - 900), min(head, guess + 900)
    while lo > START_BLOCK and chain.timestamp(lo) >= target:
        lo = max(START_BLOCK, lo - 3600)
    while hi < head and chain.timestamp(hi) < target:
        hi = min(head, hi + 3600)
    return chain.first_block_at_or_after(target, lo, hi)


def main():
    data = load_data()
    days, state = data["days"], data["subnetTax"]
    chain = Chain()
    head = chain.head()
    today = to_date(chain.timestamp(head))
    if days:
        day, start = dt.date.fromisoformat(days[-1]["date"]) + dt.timedelta(days=1), days[-1]["endBlock"]
    else:
        day, start = to_date(chain.timestamp(START_BLOCK)), START_BLOCK
    if state["block"] not in (None, start):
        raise SystemExit(f"subnetTax.block {state['block']} does not match day start {start}")
    while day < today:
        end = boundary(chain, day + dt.timedelta(days=1), start + BLOCKS_PER_DAY, head)
        a, b = chain.plain(start), chain.plain(end)
        per_subnet = pool_tax(chain, start, end)
        for k, v in per_subnet.items():
            state["tax"][str(k)] = state["tax"].get(str(k), 0) + v
        state["block"] = end
        days.append(dict(
            date=day.isoformat(),
            startBlock=start,
            endBlock=end,
            partial=start == START_BLOCK,
            burned=b["burn"] - a["burn"],
            poolTax=round(sum(per_subnet.values())),
            recycled=b["rec"] - a["rec"],
            issued=b["iss"] - a["iss"],
            burnedAtEnd=b["burn"],
            issuanceAtEnd=b["iss"],
            endTs=b["now"],
        ))
        write_atomic(DATA, json.dumps(data, indent=1) + "\n")
        print(day, (b["burn"] - a["burn"]) / 1e9, file=sys.stderr, flush=True)
        day, start = day + dt.timedelta(days=1), end
    if not DATA.exists():
        write_atomic(DATA, json.dumps(data, indent=1) + "\n")


if __name__ == "__main__":
    main()
