"""Check an input-only draft without disclosing either side's wording."""
import json
import re
import sys
import unicodedata
from pathlib import Path


def normalise(text):
    value = re.sub(r"\d+", "#", unicodedata.normalize("NFKC", text).casefold())
    return " ".join(re.sub(r"[.,!?।:;'\"’“”]", " ", value).split())


def read(path):
    for line in path.read_text().splitlines():
        row = json.loads(line)
        texts = row.get("messages") or row.get("lines") or row["turns"]
        yield row["id"], [normalise(t) for t in texts]


def check(inputs, v3):
    root = Path(__file__).resolve().parents[1]
    paths = [root / "challenge" / f"v{i}" / "challenge.jsonl" for i in (1, 2)]
    paths += [v3] + [root / f"challenge_v{i}" / "inputs.jsonl" for i in range(4, 9)]
    previous = []
    seen = set()
    flagged = []
    counts = []
    for path in [*paths, inputs]:
        count = 0
        for key, messages in read(path):
            count += 1
            text = " ".join(messages)
            shingles = {text[i:i+5] for i in range(len(text)-4)}
            if path == inputs:
                repeat = any(len(t) >= 55 and t in seen for t in messages)
                overlap = max((2 * len(shingles & other) / (len(shingles) + len(other))
                               for other in previous if other or shingles), default=0)
                if repeat or overlap >= .62:
                    flagged.append((key, round(overlap, 3), repeat))
            previous.append(shingles)
            seen.update(messages)
        counts.append(count)
    print("V1 through V9 rows", counts, "flags (id, Dice, long line)", flagged)
    return bool(flagged)


if __name__ == "__main__":
    sys.exit(check(Path(sys.argv[1]), Path(sys.argv[2])))
