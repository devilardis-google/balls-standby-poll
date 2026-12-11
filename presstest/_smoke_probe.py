"""桩端到端:假 Transport 模拟「前100全200、100-150封禁、150后恢复」,验证 ramp→decay。"""
import json, os, sys, io
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import probe
from sites import get_site

calls = {"n": 0}

class FakeResp:
    status_code = 200
class FakeBlocked:
    status_code = 403

class FakeTransport:
    def __init__(self, *a, **k):
        pass
    def get(self, url, timeout=15):
        calls["n"] += 1
        if 100 <= calls["n"] < 150:
            return FakeBlocked()
        return FakeResp()

probe.time.sleep = lambda s: None   # 加速:不真睡

site = get_site("jihai_dc")
t = FakeTransport()
budget = probe.Budget(max_requests=500, max_seconds=1e9)

class Args:
    phase = "auto"; start_rate = 0.5; step_rate = 0.5; step_mins = 10.0
    max_rate = 3.0; probe_interval = 1.0; recover_n = 3; safe_factor = 0.4
    rate = 1.0; duration = 3600

out = io.StringIO()
segs = probe.phase_auto(t, site, {}, [], Args, out, budget)
print(json.dumps(segs, ensure_ascii=False, indent=2))
ramp = [s for s in segs if s["label"].startswith("ramp")]
decay = [s for s in segs if s["label"] == "decay"][0]
assert ramp and ramp[0]["ok"] + ramp[0]["block"] == 100, "第100个请求403后ramp应立即停"
assert decay.get("boundary_rate") == 0.5, "边界=首触档0.5"
assert decay.get("safe_rate_suggested") == 0.2, "建议基准率=max(0.5,0.0)*0.4"
assert decay.get("recovered") is True, "150次后恢复,decay 应判恢复"
assert decay["ok"] + decay["block"] < 200, "恢复后应提前收工,不空探满额"
print("桩端到端通过: ramp首403即停 → 边界0.5 → decay恢复即收工; 总请求", calls["n"])
