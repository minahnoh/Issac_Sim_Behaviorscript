from omni.kit.scripting import BehaviorScript
import carb, omni.usd
from pxr import UsdGeom, Gf
import time, logging, os

class AGVMover(BehaviorScript):
    VARIABLES_TO_EXPOSE = [
        {"attr_name": "agvName", "attr_type": "string", "default_value": "AGV_01"},
        {"attr_name": "speed", "attr_type": "float", "default_value": 100.0},
        {"attr_name": "tolerance", "attr_type": "float", "default_value": 1.0},
    ]

    def on_init(self):
        self._stage = omni.usd.get_context().get_stage()
        self._xf = UsdGeom.Xformable(self.prim)
        self._ops = self._xf.GetOrderedXformOps()
        if not self._ops:
            self._ops = [self._xf.AddTranslateOp()]
        self._t_op = self._ops[0]

        self._agv_name = "AGV"
        self._speed = 100.0
        self._tol = 1.0
        self._moving = False
        self._target_list = [
            ("/World/agv_target_pos/stacker01_pos", "stacker01"),
            ("/World/agv_target_pos/_Dprinter01_pos", "printer_01"),
            ("/World/agv_target_pos/stacker02_pos", "stacker02"),
            ("/World/agv_target_pos/agv_origin_pos", "origin pos"),
        ]
        self._current_target_index = 0
        self._target_prim = None
        self._target_name = ""
        self._start_time = None

        # ✅ 로그 파일 설정
        log_dir = os.path.join(os.getcwd(), "logs")
        os.makedirs(log_dir, exist_ok=True)
        log_file = os.path.join(log_dir, f"agv_log_{int(time.time())}.txt")

        self.logger = logging.getLogger(f"AGVMover_{id(self)}")
        self.logger.setLevel(logging.INFO)
        if not self.logger.handlers:
            fh = logging.FileHandler(log_file, mode="w", encoding="utf-8")
            fmt = logging.Formatter("%(message)s")
            fh.setFormatter(fmt)
            self.logger.addHandler(fh)

        carb.log_info(f"AGV log will be saved to: {log_file}")

    def _elapsed(self):
        if self._start_time is None:
            return "[00:00:00]"
        sec = int(time.time() - self._start_time)
        h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
        return f"[{h:02d}:{m:02d}:{s:02d}]"

    def _log(self, msg):
        line = f"{self._elapsed()} {msg}"
        carb.log_info(line)
        self.logger.info(line)

    def on_play(self):
        self._agv_name = self.prim.GetAttribute("user:agvName").Get() or "AGV"
        self._speed = float(self.prim.GetAttribute("user:speed").Get() or 100.0)
        self._tol = float(self.prim.GetAttribute("user:tolerance").Get() or 1.0)

        self._start_time = time.time()
        self._current_target_index = 0

        # ✅ AGV를 항상 origin 위치에서 시작
        origin_prim = self._stage.GetPrimAtPath("/World/agv_target_pos/agv_origin_pos")
        if origin_prim and origin_prim.IsValid():
            origin_pos = UsdGeom.Xformable(origin_prim).ComputeLocalToWorldTransform(0.0).ExtractTranslation()
            self._t_op.Set(origin_pos, 0.0)
            self._log(f"{self._agv_name} reset to origin")
        else:
            self._log("Origin prim not found, starting from current position")

        self._log("Simulation started")
        self._set_next_target()

    def _set_next_target(self):
        if self._current_target_index >= len(self._target_list):
            self._log("Simulation finished")
            self._moving = False
            return

        path, name = self._target_list[self._current_target_index]
        prim = self._stage.GetPrimAtPath(path)
        if not prim or not prim.IsValid():
            self._log(f"Target prim not found: {path}")
            self._moving = False
            return

        self._target_prim = prim
        self._target_name = name
        self._moving = True

    def on_update(self, current_time: float, delta_time: float):
        if not self._moving or not self._target_prim:
            return

        cur_mat = self._xf.ComputeLocalToWorldTransform(0.0)
        cur_pos = cur_mat.ExtractTranslation()

        tgt_mat = UsdGeom.Xformable(self._target_prim).ComputeLocalToWorldTransform(0.0)
        tgt_pos = tgt_mat.ExtractTranslation()

        delta = tgt_pos - cur_pos
        dist = float(delta.GetLength())

        if dist < self._tol:
            self._log(f"{self._agv_name} reached {self._target_name}")
            self._current_target_index += 1
            self._set_next_target()
            return

        step_len = self._speed * (delta_time if delta_time > 0 else 1/60.0)
        step_len = min(step_len, dist)
        step = (delta / dist) * step_len

        new_pos = cur_pos + step
        self._t_op.Set(new_pos, 0.0)
