"""One detector pair and an optional neutral reply. No retries, delivery or generated text in output."""
import argparse
import asyncio
import json

from evals.live import BudgetExceeded, LiveRefused, reserve as reserve_batch


def reserve(max_requests, max_usd, *, include_persona=False):
    from app.config import Settings
    return reserve_batch(1, Settings(), max_requests, max_usd, include_persona=include_persona)


async def probe(max_requests, max_usd, *, include_persona=False):
    from evals.verification import verify
    return await verify(max_requests, max_usd, smoke=True, include_persona=include_persona)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--include-persona", action="store_true", help="Reserve one gpt-oss-120b persona turn")
    parser.add_argument("--max-requests", type=int)
    parser.add_argument("--max-usd", type=float)
    args = parser.parse_args()
    if not args.live:
        if args.include_persona:
            print("Dry run. One flag, one Decisions request and one persona turn. 3 requests, USD 0.49 reserved "
                  "for the live run. No calls made.")
        else:
            print("Dry run. One synthetic flag and one Decisions request planned. No calls made.")
        return
    try:
        result = asyncio.run(probe(args.max_requests, args.max_usd, include_persona=args.include_persona))
    except (LiveRefused, BudgetExceeded) as exc:
        parser.error(str(exc))
    except Exception as exc:
        parser.error(f"Verification interrupted ({type(exc).__name__}). Check usage before retrying.")
    print(json.dumps(result))
    if not result["complete"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
