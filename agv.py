# -*- coding: utf-8 -*-
import carb, omni.usd
from omni.kit.scripting import BehaviorScript
from pxr import UsdGeom, Gf, Usd, Sdf
import time, os, logging

class AGVWaypointMover(BehaviorScript):
    VARIABLES_TO_EXPOSE = [
        {"attr_name": "agvName", "attr_type": Sdf.ValueTypeNames.String, "default_value": "AGV_01"},
        {"attr_name": "speed", "attr_type": Sdf.ValueTypeNames.Float, "default_value": 100.0},
        {"attr_name": "tolerance", "attr_type": Sdf.ValueTypeNames.Float, "default_value": 1.0},
        {"attr_name": "originPath", "attr_type": Sdf.ValueTypeNames.String, "default_value": "/World/agv_target_pos/agv_origin_pos"},
        {"attr_name": "stacker01Path", "attr_type": Sdf.ValueTypeNames.String, "default_value": "/World/agv_target_pos/stacker01_pos"},
        {"attr_name": "printer01Path", "attr_type": Sdf.ValueTypeNames.String, "default_value": "/World/agv_target_pos/_Dprinter01_pos"},
        {"attr_name": "stacker02Path", "attr_type": Sdf.ValueTypeNames.String, "default_value": "/World/agv_target_pos/stacker02_pos"},
    ]

    # ---------- 내부 유틸 ----------
    def _attr(self, name):
        a = self.prim.GetAttribute(f"user:{name}")
        return a.Get() if a and a.IsValid() else None

    def _get_world_translate(self, prim):
        return (UsdGeom.Xformable(prim)
                .ComputeLocalToWorldTransform(Usd.TimeCode.Default())
                .ExtractTranslation())

    def _world_to_local(self, parent_prim, world_pos: Gf.Vec3d) -> Gf.Vec3d:
        parent_xf = UsdGeom.Xformable(parent_prim).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        inv = Gf.Matrix4d(parent_xf).GetInverse()
        return inv.Transform(Gf.Vec3d(world_pos))

    def _ensure_translate_op(self):
        ops = self._xf.GetOrderedXformOps()
        t_op = None
        for op in ops:
            if op.GetOpType() == UsdGeom.XformOp.TypeTranslate:
                t_op = op
                break
        if t_op is None:
            t_op = self._xf.AddTranslateOp()
        self._t_op = t_op

    def _set_local_translate(self, local_pos: Gf.Vec3d):
        self._t_op.Set(local_pos, Usd.TimeCode.Default())

    # ---------- 로그 ----------
    def _elapsed(self):
        if not self._start_time:
            return "[00:00:00]"
        sec = int(time.time() - self._start_time)
        h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
        return f"[{h:02d}:{m:02d}:{s:02d}]"

    def _log(self, msg):
        line = f"{self._elapsed()} {msg}"
        carb.log_info(line)           # 콘솔
        self.logger.info(line)        # 파일

    # ---------- 라이프사이클 ----------
    def on_init(self):
        self._stage = omni.usd.get_context().get_stage()
        self._xf = UsdGeom.Xformable(self.prim)
        self._ensure_translate_op()

        self._started = False
        self._moving = False
        self._idx = 0
        self._cur_target = None
        self._waypoints = []    # (prim, label)
        self._speed = 100.0
        self._tol = 1.0
        self._agv_name = "AGV_01"
        self._start_time = None

        # 로그 파일 세팅
        log_dir = os.path.join(os.getcwd(), "logs")
        os.makedirs(log_dir, exist_ok=True)
        log_file = os.path.join(log_dir, f"agv_log_{int(time.time())}.txt")
        self.logger = logging.getLogger(f"AGV_{id(self)}")
        self.logger.setLevel(logging.INFO)
        if not self.logger.handlers:
            fh = logging.FileHandler(log_file, mode="w", encoding="utf-8")
            fmt = logging.Formatter("%(message)s")
            fh.setFormatter(fmt)
            self.logger.addHandler(fh)
        self._log("Logger initialized")

    def on_play(self):
        self._start_time = time.time()
        self._agv_name = self._attr("agvName") or "AGV_01"
        self._speed    = float(self._attr("speed") or 100.0)
        self._tol      = float(self._attr("tolerance") or 1.0)

        origin_path    = self._attr("originPath")    or "/World/agv_target_pos/agv_origin_pos"
        stacker01_path = self._attr("stacker01Path") or "/World/agv_target_pos/stacker01_pos"
        printer01_path = self._attr("printer01Path") or "/World/agv_target_pos/_Dprinter01_pos"
        stacker02_path = self._attr("stacker02Path") or "/World/agv_target_pos/stacker02_pos"

        # 웨이포인트 (prim, label) 튜플로 저장
        path_seq  = [origin_path, stacker01_path, printer01_path, stacker02_path, origin_path]
        label_seq = ["origin", "stacker_01", "3D_printer_01", "stacker_02", "origin"]
        self._waypoints = []
        for p, lbl in zip(path_seq, label_seq):
            prim = self._stage.GetPrimAtPath(p)
            if not prim or not prim.IsValid():
                carb.log_warn(f"[{self._agv_name}] target prim not found: {p}")
            self._waypoints.append((prim, lbl))

        # 처음에 원점으로 리셋
        if not self._started and self._waypoints[0][0] and self._waypoints[0][0].IsValid():
            origin_w = self._get_world_translate(self._waypoints[0][0])
            parent = self.prim.GetParent()
            if parent and parent.IsValid():
                origin_local = self._world_to_local(parent, origin_w)
                self._set_local_translate(origin_local)
            else:
                self._set_local_translate(origin_w)
            self._started = True

        # 다음 타겟부터 이동 시작
        self._idx = 1
        self._cur_target = self._waypoints[self._idx] if self._idx < len(self._waypoints) else None
        self._moving = self._cur_target is not None
        self._log(f"{self._agv_name} started. speed={self._speed}, tol={self._tol}")

    def on_pause(self):
        self._log("Paused")

    def on_stop(self):
        self._moving = False
        self._cur_target = None
        self._log("Stopped")

    def on_update(self, current_time: float, delta_time: float):
        if not self._moving or not self._cur_target or not self._cur_target[0].IsValid():
            return

        cur_w = self._get_world_translate(self.prim)
        tgt_w = self._get_world_translate(self._cur_target[0])

        delta_w = tgt_w - cur_w
        dist = float(delta_w.GetLength())
        if dist < self._tol:
            self._log(f"{self._agv_name} reached {self._cur_target[1]}")
            self._idx += 1
            if self._idx >= len(self._waypoints):
                self._log(f"{self._agv_name} sequence finished.")
                self._moving = False
                return
            self._cur_target = self._waypoints[self._idx]
            return

        step_len = self._speed * (delta_time if (delta_time and delta_time > 0) else 1/60.0)
        step_len = min(step_len, dist)
        step_w = (delta_w / dist) * step_len
        new_w = cur_w + step_w

        parent = self.prim.GetParent()
        if parent and parent.IsValid():
            new_local = self._world_to_local(parent, new_w)
            self._set_local_translate(new_local)
        else:
            self._set_local_translate(new_w)
