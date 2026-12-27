import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from planner.multistart import solve,replay
from run import main,read,EXAMPLES


class ProgressTests(unittest.TestCase):
    def test_interim_replays_and_is_detached(self):
        d=read(EXAMPLES/"T02_joint.json")
        events=[]
        def receive(value):
            self.assertTrue(value["verified"])
            self.assertTrue(replay(d,value)["ok"])
            events.append(value["rank"])
            value["rows"].clear()
        result=solve(d,on_best=receive)
        self.assertGreaterEqual(len(events),1)
        self.assertTrue(all(a>b for a,b in zip(events,events[1:])))
        self.assertTrue(replay(d,result)["ok"])

    def test_release_keeps_briefing_and_people(self):
        from planner.dispatch import dispatch
        d=dict(tick=30,min_segment=30,workers=[dict(id="W",company="A",trades={"焊":1},normal=[[480,960]])],
          events=[],plans=[dict(plan="P",plant="F",unit="U",begin=480,window=480,delivery=30,
          restart=30,allow_night=False,orders=[dict(id="O",priority="P0",standard="S",company="A",team="T",
          equipment="E",briefing=30,steps=[dict(id="x",start=1,end=2,minutes=30,earliest=810,crew={"焊":1})])])],
          rules=dict(max_work=600,rest=480,rolling=780,transfer=[15,30,60],handover=30,night=[]))
        self.assertEqual(dispatch(d)["briefings"][0]["begin"],510)
        q=dispatch(dict(d,briefing_strategy="release"))
        self.assertEqual((q["briefings"][0]["begin"],q["briefings"][0]["workers"]),(780,["W"]))
        self.assertEqual(q["rows"][0]["begin"],810)
        d["workers"][0]["unavailable"]=[[780,810]]
        z=dispatch(dict(d,briefing_strategy="release"))
        self.assertTrue(z["verified"])
        self.assertLess(z["briefings"][0]["begin"],780)
        with self.assertRaises(ValueError):
            dispatch(dict(d,briefing_strategy="omit"))

    def test_no_partial_or_unsafe_output(self):
        d=read(EXAMPLES/"T02_joint.json")
        d["workers"]=[]
        events=[]
        result=solve(d,on_best=events.append)
        self.assertFalse(result["verified"])
        self.assertEqual(events,[])

    def test_gzip_and_separate_progress(self):
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)
            p=dest/"demo.json.gz"
            p.write_bytes(gzip.compress((EXAMPLES/"T02_joint.json").read_bytes()))
            self.assertEqual(main([str(p),"--mode","multistart","--attempts","2","--out",tmp,"--progress"]),0)
            files=list(dest.glob("*/verified-*.json"))
            self.assertTrue(files)
            for name in files:
                self.assertTrue(replay(read(p),read(name))["ok"])
            self.assertFalse(list(dest.rglob("*.part")))
