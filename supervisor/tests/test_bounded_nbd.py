from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from native_qa.bounded_nbd import permitted,CLUSTER

class BoundedNBDTests(unittest.TestCase):
    def test_only_complete_approved_ranges(self):
        self.assertTrue(permitted(CLUSTER,512,4*CLUSTER,{1}))
        self.assertFalse(permitted(0,512,4*CLUSTER,{1}))
        self.assertFalse(permitted(CLUSTER,2*CLUSTER,4*CLUSTER,{1}))
        self.assertFalse(permitted(CLUSTER+1,512,4*CLUSTER,{1}))
        self.assertFalse(permitted(4*CLUSTER,512,4*CLUSTER,{4}))

if __name__ == "__main__":
    unittest.main()
