from pathlib import Path
import json,sys,tempfile,unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import agency
import qa_oversight as qa


@unittest.skip("Historical asynchronous audit scheduler test; execute with pinned Supervisor v0.3.x")
class AuditReconcileTests(unittest.TestCase):
    def test_completed_audit_applied_without_scheduling_and_tamper_rejected(self):
        for tamper in (False, True):
            with self.subTest(tamper=tamper), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp).resolve()
                cycle=root/"runs/cycle-000000-12345678"
                (cycle/"evidence").mkdir(parents=True)
                (cycle/"task-contract.json").write_text("{}")
                cp={"source_id":"a","tree_id":"a","candidate_id":"a"}
                current=dict(cp,files={"file.py":"hash"})
                cfg={"mode":"fixture","workflow":"routed","independent_qa":{"mode":"asynchronous"}}
                state={"decisions":[],"checkpoint":cp,"active":None,"reconciliation_required":True}
                q=qa.initialize(state,current)
                q["active"]={"directory":str(cycle),"cycle_id":cycle.name,"checkpoint":cp,
                    "files":current["files"],"checkpoint_count":0,"active_seconds":0,
                    "reasons":["active_time"],"gate":qa.review_gate(cfg),
                    "binding":qa.completion_binding(cfg,{},cp),"attempt_key":"key"}
                ctx=cycle/"evidence/oversight-context.json"
                ctx.write_text(json.dumps({"target":cp,"definitions":{}}))
                raw={"status":"pass","findings":[]}
                result={"status":"completed","context_sha256":agency.sha_file(ctx),
                    "result":dict(raw,context_sha256=agency.sha_file(ctx)),"seconds":1}
                result["result_sha256"]=agency.gov.digest(result["result"])
                if tamper: result["result_sha256"]="0"*64
                (cycle/"evidence/oversight-result.json").write_text(json.dumps(result))
                with patch.object(agency,"snapshot",return_value=current), \
                     patch.object(agency,"pending_worker_records",return_value=[]), \
                     patch("concurrent_engineers.recover"), \
                     patch.object(agency,"record_interrupted_policy"), \
                     patch.object(agency.gov,"attempt_events",return_value=[]), \
                     patch.object(agency.gov,"attempt_state",return_value="executing"), \
                     patch.object(agency.gov,"transition"), patch.object(agency.gov,"finish") as finish, \
                     patch.object(qa,"_worker") as worker:
                    if tamper:
                        with self.assertRaisesRegex(ValueError,"not bound"):
                            agency.reconcile(cfg,root,state)
                        self.assertIsNotNone(q["active"])
                        self.assertTrue(state["reconciliation_required"])
                        finish.assert_not_called()
                    else:
                        agency.reconcile(cfg,root,state)
                        self.assertIsNone(q["active"])
                        self.assertEqual(len(q["reviews"]),1)
                        self.assertEqual(q["last"]["result_sha256"],agency.sha_file(cycle/"evidence/oversight-result.json"))
                        self.assertFalse(state["reconciliation_required"])
                        finish.assert_called_once()
                    worker.assert_not_called()
