"""Prepare a separate assertion-only plan; compile after reviewing its SHA256."""
import argparse
import json
from pathlib import Path

PROGRAM = """import sys, asyncio
sys.path.insert(0, 'src')
from freefall.audio.incremental import IncrementalTranscriber

async def main():
    started=asyncio.Event(); gate=asyncio.Event(); cancelled=asyncio.Event()
    events=[]; calls=[]
    class S:
        async def transcribe(self, pcm, rate):
            calls.append(len(pcm)//2)
            started.set()
            try:
                await gate.wait()
            except asyncio.CancelledError:
                cancelled.set()
                return 'late'
            return 'normal'
    t=IncrementalTranscriber(S(),1000,events.append,minimum_s=.5,interval_s=.5)
    assert t.offer(500,lambda:bytes(1000))
    await asyncio.wait_for(started.wait(), .5)
    assert not t.offer(1000,lambda:bytes(2000))
    assert t._pending is not None
    t.close()
    try:
        await asyncio.wait_for(cancelled.wait(), .5)
        assert cancelled.is_set()
        assert t._pending is None
    finally:
        gate.set()
    await asyncio.wait_for(t._task, .5)
    assert calls == [500]
    assert events == []
    assert not t.offer(1500,lambda:bytes(3000))
    print('cancelled; pending discarded; late result suppressed; offers rejected')
asyncio.run(main())
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("original", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    plan = json.loads(args.original.read_text(encoding="utf-8-sig"))
    if args.destination.exists():
        raise SystemExit("Destination already exists")
    source = ("import unittest\nfrom supervisor_blackbox import check\n\n"
              "class CheckWFINC003(unittest.TestCase):\n"
              "    def test_behavior(self):\n"
              f"        r = check({['python.exe', '-B', '-c', PROGRAM]!r})\n"
              "        self.assertEqual(r.exit_code, 0)\n"
              "        self.assertEqual(r.output.strip(), 'cancelled; pending discarded; late result suppressed; offers rejected')\n")
    plan["checks"]["WF-INC-003"]["python"] = source
    args.destination.mkdir(parents=True)
    agency = args.destination / "agency"
    agency.mkdir()
    (agency / "plan.json").write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
