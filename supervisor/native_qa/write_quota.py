"""Durable conservative quota for writes to an owned system overlay."""
import os
from pathlib import Path

CLUSTER = 65536
MAX_BYTES = 2 * 1024**3


class WriteQuota:
    def __init__(self, path, size, quota):
        if size <= 0 or size % CLUSTER or quota <= 0 or quota > MAX_BYTES or quota % CLUSTER:
            raise ValueError("Invalid owned write quota")
        self.path = Path(path)
        self.limit = quota // CLUSTER
        self.bits = bytearray((size // CLUSTER + 7) // 8)
        self.count = 0
        self.exceeded = False
        # A new service never reuses an old ledger. Its receipt binds this file.
        self.stream = self.path.open("xb+")
        self.stream.write(b"\0" + self.bits)
        self.stream.flush()
        os.fsync(self.stream.fileno())

    def reserve(self, offset, length):
        if self.exceeded:
            return False
        indexes = range(offset // CLUSTER, (offset + length - 1) // CLUSTER + 1)
        fresh = [i for i in indexes if not self.bits[i // 8] & (1 << (i % 8))]
        if self.count + len(fresh) > self.limit:
            self.exceeded = True
            self.stream.seek(0)
            self.stream.write(b"\1")
            self.stream.flush()
            os.fsync(self.stream.fileno())
            return False
        if fresh:
            for i in fresh:
                self.bits[i // 8] |= 1 << (i % 8)
            first, last = fresh[0] // 8, fresh[-1] // 8 + 1
            self.stream.seek(1 + first)
            self.stream.write(self.bits[first:last])
            self.stream.flush()
            os.fsync(self.stream.fileno())
            self.count += len(fresh)
        return True

    def close(self):
        self.stream.close()
