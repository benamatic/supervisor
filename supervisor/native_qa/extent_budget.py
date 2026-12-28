"""Conservative additional allocation bound for standard owned QCOW2 overlays."""
import json
import subprocess


def image_command(tool, args):
    import os
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    result = subprocess.run([str(tool), *map(str, args)], capture_output=True, text=True,
                            check=True, timeout=120, creationflags=flags)
    return json.loads(result.stdout)


def _unsupported_layout(details, info):
    return (
        details.get("extended-l2")
        or details.get("lazy-refcounts")
        or details.get("bitmaps")
        or details.get("corrupt")
        or info.get("dirty-flag")
        or details.get("compat") != "1.1"
        or details.get("refcount-bits") != 16
    )


def _validate_extent(start, cluster, length, offset, size):
    if start % cluster or length % cluster or offset % cluster:
        raise ValueError("Unaligned allocated QCOW2 extent")
    if start < 0 or length <= 0 or start + length > size or offset < 0:
        raise ValueError("Invalid allocated QCOW2 extent")


def allocation_bound(tool, path, info):
    """Bound growth without assuming QCOW allocation is host allocation.

    The supported format has no internal snapshots, external data file, shared
    data clusters or extended L2. QCOW map offsets do not prove host filesystem
    allocation. A sparse host hole can back an allocated QCOW data cluster.
    Reserve the complete image and metadata, plus separate host headroom.
    """
    if info.get("format") != "qcow2":
        raise ValueError("Allocation bound requires QCOW2")
    details = info.get("format-specific", {}).get("data", {})
    cluster = info.get("cluster-size")
    size = info.get("virtual-size")
    if (cluster != 65536 or type(size) is not int or size <= 0 or size % cluster
            or info.get("snapshots") or info.get("encrypted") or details.get("data-file")
            or _unsupported_layout(details, info)):
        raise ValueError("Unsupported QCOW2 allocation layout")
    check = image_command(tool, ["check", "--output=json", "-f", "qcow2", path])
    if check.get("check-errors") != 0 or check.get("corruptions", 0) or check.get("leaks", 0):
        raise ValueError("QCOW2 allocation integrity is unverified")
    rows = image_command(tool, ["map", "--output=json", "-f", "qcow2", path])
    logical, physical = [], []
    for row in rows:
        if row.get("depth") != 0 or not row.get("data"):
            continue
        if row.get("compressed") or "offset" not in row:
            raise ValueError("Unsupported allocated QCOW2 extent")
        start, length, offset = row["start"], row["length"], row["offset"]
        _validate_extent(start, cluster, length, offset, size)
        logical.append((start, start + length))
        physical.append((offset, offset + length))
    for ranges in (logical, physical):
        ordered = sorted(ranges)
        if any(left[1] > right[0] for left, right in zip(ordered, ordered[1:])):
            raise ValueError("Shared or overlapping QCOW2 extent")
    allocated = sum(end - start for start, end in logical)
    measure = image_command(tool, ["measure", "-O", "qcow2", "-o",
        "cluster_size=65536,compat=1.1,refcount_bits=16", "--output=json", "--size", size])
    full = measure.get("fully-allocated")
    if type(full) is not int or full < size:
        raise ValueError("QCOW2 full allocation bound unavailable")
    return {"virtual_bytes": size, "mapped_top_data_bytes": allocated, "credited_host_bytes": 0,
            "format_metadata_bytes": full - size, "host_headroom_bytes": 64 * 1024**2,
            "additional_bytes": full + 64 * 1024**2}
