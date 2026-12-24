import unittest
from casher_existing_recovery_review import parse_rows,review
G='11111111-1111-1111-1111-111111111111'
F='22222222-2222-2222-2222-222222222222'
def row(i,kind,age,start,end,fork=F,checks='1',media='1'):
 return '|'.join(map(str,[i,kind,age,start,end,G,fork,fork,checks,'0','1','1',media]))
class ExistingReview(unittest.TestCase):
 def test_existing_full_and_contiguous_log_candidate_not_verified(self):
  rows=parse_rows('\n'.join([row(1,'D',36000,10,20),row(2,'L',7200,18,30),row(3,'L',300,29,40)]))
  r=review(rows,'FULL')
  self.assertEqual(r['continuousLogCount'],2);self.assertEqual(r['coverageAgeMinutesCeil'],5);self.assertTrue(r['coverageCandidateWithin30Minutes']);self.assertFalse(r['restoreVerified']);self.assertFalse(r['backupCreated'])
  self.assertNotIn('first',r);self.assertNotIn('path',r)
 def test_gap_fork_unverified_or_striped_media_do_not_claim_recent(self):
  for log in [row(2,'L',30,21,30),row(2,'L',30,19,30,G),row(2,'L',30,19,30,checks='0'),row(2,'L',30,19,30,media='2')]:
   r=review(parse_rows(row(1,'D',36000,10,20)+'\n'+log),'FULL')
   self.assertFalse(r['coverageCandidateWithin30Minutes']);self.assertEqual(r['status'],'STALE_RECOVERY_POINT')
 def test_no_verified_full_and_bad_rows_fail(self):
  self.assertEqual(review(parse_rows(row(1,'D',3600,10,20,checks='0')),'FULL')['status'],'NO_ELIGIBLE_EXISTING_FULL_BACKUP')
  for raw in ['bad','\n'.join(row(i,'D',10,10,20) for i in range(1,202)),row(1,'D',-1,10,20)]:
   with self.assertRaises(ValueError):parse_rows(raw)
if __name__=='__main__':unittest.main()
