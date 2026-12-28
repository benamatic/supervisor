"""Bounded independent loopback provider fixtures through the existing guest job."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import re
import secrets

from . import contracts, guest_jobs


def specification(value):
    if not isinstance(value,dict) or set(value)!={"port","duration","responses"}:
        raise ValueError("Provider fixture requires port, duration and typed responses")
    if type(value["port"]) is not int or not 1024<=value["port"]<=65535:
        raise ValueError("Invalid guest loopback port")
    if type(value["duration"]) is not int or not 5<=value["duration"]<=180:
        raise ValueError("Invalid fixture interval")
    responses=value["responses"]
    if not isinstance(responses,list) or not 1<=len(responses)<=32:
        raise ValueError("Invalid bounded responses")
    identities=set()
    for item in responses:
        if (not isinstance(item,dict) or set(item)!={"method","path","sequence","status","body","delay_ms"}
                or item["method"] not in ("GET","POST") or not isinstance(item["path"],str)
                or not re.fullmatch(r"/[A-Za-z0-9/_-]{1,160}",item["path"])
                or item["path"].startswith("/__supervisor_") or type(item["sequence"]) is not int
                or not -1<=item["sequence"]<=31 or type(item["status"]) is not int
                or not 200<=item["status"]<=599 or type(item["delay_ms"]) is not int
                or not 0<=item["delay_ms"]<=15000 or len(json.dumps(item["body"]))>16384):
            raise ValueError("Invalid provider response")
        identity=(item["method"],item["path"],item["sequence"])
        if identity in identities:
            raise ValueError("Duplicate provider response")
        identities.add(identity)
    return value


class ProviderFixture:
    """The protected observer holds the fixture while the host drives the guest."""
    def __init__(self,node,lease,config):
        self.node,self.lease=node,lease
        self.config=dict(specification(config),nonce=secrets.token_hex(16))
        worker=Path(__file__).with_name("provider_fixture_worker.py")
        self.job=guest_jobs.validate({"mode":"background","timeout":self.config["duration"]+5,
            "files":[{"path":"provider_fixture.py","content":worker.read_text(encoding="utf8")},
                     {"path":"fixture.json","content":json.dumps(self.config)}],
            "argv":["{python}","{job}/provider_fixture.py","{job}/fixture.json"],
            "observation":{"stream":"stdout","operator":"contains","expected":self.config["nonce"]}})
        self.executor=None
        self.future=None

    def start(self):
        if self.executor:
            raise ValueError("Provider fixture already started")
        self.executor=ThreadPoolExecutor(max_workers=1)
        self.future=self.executor.submit(self.node.execute_job,self.lease,self.job,purpose="diagnostic")
        return self.config["nonce"]

    def result(self):
        if self.future is None:
            raise ValueError("Provider fixture not started")
        try:
            receipt=self.future.result(timeout=self.job["timeout"]+60)
        finally:
            self.executor.shutdown(wait=False,cancel_futures=True)
        if (receipt.get("observer_isolation")!="diagnostic_only" or receipt.get("completed") is not True
                or receipt.get("exit_code")!=0 or receipt.get("job_sha256")!=contracts.digest(self.job)
                or receipt.get("lease")!=self.lease["id"] or receipt.get("candidate")!=json.loads(self.lease["candidate"])):
            raise ValueError("Guest fixture observer receipt differs")
        trace=json.loads(receipt["stdout"])
        if trace.get("nonce")!=self.config["nonce"] or trace.get("complete") is not True:
            raise ValueError("Fixture observation interval incomplete")
        for index,event in enumerate(trace["events"]):
            if (event["sequence"]!=index or not trace["started_ns"]<=event["at_ns"]<=event["finished_ns"]<=trace["finished_ns"]):
                raise ValueError("Fixture event order differs")
        return {"config":self.config,"job_sha256":contracts.digest(self.job),"receipt":receipt,"trace":trace}
