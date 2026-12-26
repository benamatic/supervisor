"""Project check effort from current summaries without charging retained work."""
from pathlib import Path


def summarize(documents):
    fresh, retained, batches = {}, {}, {}
    unknown = 0
    for document in documents:
        group_reused = bool(document.get("reused_from"))
        for row in document.get("results", []):
            identity = row.get("worker_record_sha256") or row.get("worker_record")
            if not identity:
                # Older summaries cannot establish a unique worker identity.
                unknown += 1
                continue
            reused = group_reused or bool(row.get("reused_from"))
            (retained if reused else fresh)[identity] = row.get("seconds")
            if not reused and "host_batch_seconds" in row:
                stem = row.get("host_stem")
                worker = row.get("worker_record")
                batch = row.get("host_batch_id")
                if not batch and worker and stem:
                    batch = (str(Path(worker).parent), stem)
                if batch:
                    batches[batch] = row["host_batch_seconds"]
                else:
                    unknown += 1
    # A receipt observed both freshly and through a retained summary is charged once.
    retained = {key: value for key, value in retained.items() if key not in fresh}
    seconds = lambda values: sum(v for v in values if type(v) in (int, float))
    return {"check_seconds": seconds(fresh.values()), "host_batch_seconds": seconds(batches.values()),
            "retained_check_seconds": seconds(retained.values()), "fresh_check_receipts": len(fresh),
            "retained_check_receipts": len(retained), "fresh_host_batches": len(batches),
            "unknown_check_measurements": unknown}
