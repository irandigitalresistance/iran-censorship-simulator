"""Example offline analysis. Consume aggregate data only."""
import collections
import json
import sys

summary = json.load(sys.stdin)
counts = collections.Counter(c["outcome"] for c in summary["cells"])
print(json.dumps(dict(cells=counts, valid=summary["valid"], planned=summary["planned"])))
