import omni.usd
from omni.kit.scripting import BehaviorScript
import carb.events
import omni.kit.app
from pxr import UsdGeom, Gf, Usd, Sdf
import time, logging, sys
from isaacsim.replicator.behavior.global_variables import EXPOSED_ATTR_NS
from isaacsim.replicator.behavior.utils.behavior_utils import (
    create_exposed_variables,
    get_exposed_variable,
)

# 커스텀 이벤트 정의
EVT_PRINTER_REQ_STATE = carb.events.type_from_string("omni.my.extension.EVT_PRINTER_REQ_STATE")
EVT_PRINTER_STATE = carb.events.type_from_string("omni.my.extension.EVT_PRINTER_STATE")
EVT_AGV_DELIVER_PALLET = carb.events.type_from_string("omni.my.extension.EVT_AGV_DELIVER_PALLET")
EVT_PRINTER_DONE = carb.events.type_from_string("omni.my.extension.EVT_PRINTER_DONE")
EVT_STACKER_REQ_PALLET = carb.events.type_from_string("omni.my.extension.EVT_STACKER_REQ_PALLET")
EVT_STACKER_PALLET_STATE = carb.events.type_from_string("omni.my.extension.EVT_STACKER_PALLET_STATE")
EVT_STACKER_REQ_SLOT = carb.events.type_from_string("omni.my.extension.EVT_STACKER_REQ_SLOT")
EVT_STACKER_SLOT_STATE = carb.events.type_from_string("omni.my.extension.EVT_STACKER_SLOT_STATE")
EVT_AGV_DELIVER_PALLET_TO_STACKER = carb.events.type_from_string("omni.my.extension.EVT_AGV_DELIVER_PALLET_TO_STACKER")

# 이벤트 버스 가져오기
_event_bus = omni.kit.app.get_app().get_message_bus_event_stream()

class Agv(BehaviorScript):
    BEHAVIOR_NS = "agvBehavior"  # Namespace of Agv(BehaviorScript)

    VARIABLES_TO_EXPOSE = [
        {"attr_name": "agvId", "attr_type": Sdf.ValueTypeNames.Int, "default_value": 1},
        {"attr_name": "agvName", "attr_type": Sdf.ValueTypeNames.String, "default_value": "AGV_01"},
        {"attr_name": "speed", "attr_type": Sdf.ValueTypeNames.Float, "default_value": 100.0},
        {"attr_name": "tolerance", "attr_type": Sdf.ValueTypeNames.Float, "default_value": 1.0},
        {"attr_name": "originPath", "attr_type": Sdf.ValueTypeNames.String, "default_value": "/World/agv_target_pos/agv_origin_pos"},
        {"attr_name": "stacker01Path", "attr_type": Sdf.ValueTypeNames.String, "default_value": "/World/Stacker_01"},
        {"attr_name": "printer01Path", "attr_type": Sdf.ValueTypeNames.String, "default_value": "/World/Printer_01"},
        {"attr_name": "stacker02Path", "attr_type": Sdf.ValueTypeNames.String, "default_value": "/World/agv_target_pos/stacker02_pos"},
        {"attr_name": "useTargetPath", "attr_type": Sdf.ValueTypeNames.Bool, "default_value": False},
        {"attr_name": "targetPath", "attr_type": Sdf.ValueTypeNames.String, "default_value": ""},
        {"attr_name": "targetLabel", "attr_type": Sdf.ValueTypeNames.String, "default_value": "target"},
        {"attr_name": "returnToOrigin", "attr_type": Sdf.ValueTypeNames.Bool, "default_value": False},
    ]

    def _get_exposed_str(self, key: str, default: str = ""):
        full = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:{key}"
        v = get_exposed_variable(self.prim, full)
        if v is None or v == "" or '<' in str(v):
            if hasattr(self, 'logger'):
                self._log(f"[WARN] Exposed variable {key} is empty or invalid, using default: {default}", level="warning")
            else:
                print(f"[WARN] [AGV] Exposed variable {key} is empty or invalid, using default: {default}")
            return default
        return str(v).strip()

    def _get_exposed_int(self, key: str, default: int = 0):
        full = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:{key}"
        v = get_exposed_variable(self.prim, full)
        return int(v) if v is not None else default

    def _get_exposed_bool(self, key: str, default: bool = False):
        full = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:{key}"
        v = get_exposed_variable(self.prim, full)
        if v is None or v == "" or '<' in str(v):
            if hasattr(self, 'logger'):
                self._log(f"[WARN] Exposed variable {key} is empty or invalid, using default: {default}", level="warning")
            else:
                print(f"[WARN] [AGV] Exposed variable {key} is empty or invalid, using default: {default}")
            return default
        try:
            return bool(v) if isinstance(v, bool) else str(v).lower() in ('true', '1', 'yes')
        except:
            if hasattr(self, 'logger'):
                self._log(f"[WARN] Invalid boolean {key}: {v}, using default", level="warning")
            else:
                print(f"[WARN] [AGV] Invalid boolean {key}: {v}, using default")
            return default

    def _get_exposed_float(self, key: str, default: float = 0.0):
        full = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:{key}"
        v = get_exposed_variable(self.prim, full)
        try:
            return float(v) if v is not None else default
        except:
            if hasattr(self, 'logger'):
                self._log(f"[WARN] Invalid float {key}: {v}, using default", level="warning")
            else:
                print(f"[WARN] [AGV] Invalid float {key}: {v}, using default")
            return default

    def _get_world_translate(self, prim):
        if not prim or not prim.IsValid():
            self._log(f"[ERROR] Invalid prim in _get_world_translate", level="error")
            return Gf.Vec3d(0, 0, 0)
        return (UsdGeom.Xformable(prim)
                .ComputeLocalToWorldTransform(Usd.TimeCode.Default())
                .ExtractTranslation())

    def _world_to_local(self, parent_prim, world_pos: Gf.Vec3d):
        if not parent_prim or not parent_prim.IsValid():
            self._log(f"[ERROR] Invalid parent prim in _world_to_local", level="error")
            return world_pos
        parent_xf = UsdGeom.Xformable(parent_prim).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        inv = Gf.Matrix4d(parent_xf).GetInverse()
        return inv.Transform(Gf.Vec3d(world_pos))

    def _ensure_translate_op(self):
        if not self._xf or not self.prim.IsValid():
            self._log("[ERROR] Invalid Xformable or prim in _ensure_translate_op", level="error")
            return False
        ops = self._xf.GetOrderedXformOps()
        t_op = None
        for op in ops:
            if op.GetOpType() == UsdGeom.XformOp.TypeTranslate:
                t_op = op
                break
        if t_op is None:
            try:
                t_op = self._xf.AddTranslateOp()
                self._log("Added new translate op")
            except Exception as e:
                self._log(f"[ERROR] Failed to add translate op: {str(e)}", level="error")
                return False
        self._t_op = t_op
        return True

    def _set_local_translate(self, local_pos: Gf.Vec3d):
        if self._t_op is None:
            self._log("[ERROR] _t_op is None in _set_local_translate", level="error")
            return
        try:
            self._t_op.Set(local_pos, Usd.TimeCode.Default())
        except Exception as e:
            self._log(f"[ERROR] Failed to set translate op: {str(e)}", level="error")

    def _elapsed(self):
        if not self._start_time:
            return "[00:00:00]"
        sec = int(time.time() - self._start_time)
        h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
        return f"[{h:02d}:{m:02d}:{s:02d}]"

    def _log(self, msg, level="info"):
        line = f"{self._elapsed()} [AGV:{self._agv_id}] {msg}"
        if not hasattr(self, 'logger'):
            print(f"[LOG] {line}")
            return
        if level == "warning":
            self.logger.warning(line)
        elif level == "error":
            self.logger.error(line)
        else:
            self.logger.info(line)

    def initialize_waypoints(self):
        """Initialize waypoints based on target mode."""
        self._waypoints = []
        if not self._stage:
            self._log("[ERROR] Stage not initialized in initialize_waypoints", level="error")
            return False
        if self._use_target and self._target_path:
            origin_path = self._get_exposed_str("originPath")
            target_path = self._target_path
            if not origin_path or not target_path or '<' in origin_path or '<' in target_path:
                self._log(f"[ERROR] Invalid path: origin={origin_path}, target={target_path}", level="error")
                return False
            try:
                origin_prim = self._stage.GetPrimAtPath(origin_path)
                target_prim = self._stage.GetPrimAtPath(target_path)
                if not (target_prim and target_prim.IsValid()):
                    self._log(f"[ERROR] Target prim not found: {target_path}", level="error")
                    return False
                if origin_prim and origin_prim.IsValid():
                    self._waypoints.append((origin_prim, "origin"))
                self._waypoints.append((target_prim, self._target_label))
                if self._return_to_origin and origin_prim and origin_prim.IsValid():
                    self._waypoints.append((origin_prim, "origin"))
            except Exception as e:
                self._log(f"[ERROR] Prim access failed: {str(e)}", level="error")
                return False
        else:
            path_seq = [
                self._get_exposed_str("originPath"),
                self._get_exposed_str("stacker01Path"),
                self._get_exposed_str("printer01Path"),
                self._get_exposed_str("stacker02Path"),
                self._get_exposed_str("originPath")
            ]
            label_seq = ["origin", "stacker_01", "3D_printer_01", "stacker_02", "origin"]
            for p, lbl in zip(path_seq, label_seq):
                if not p or p.strip() == "" or '<' in p:
                    self._log(f"[ERROR] Invalid path {lbl}: {p}", level="error")
                    continue
                try:
                    prim = self._stage.GetPrimAtPath(p)
                    if prim and prim.IsValid():
                        self._waypoints.append((prim, lbl))
                    else:
                        self._log(f"[WARN] Prim not found or invalid: {p}", level="warning")
                except Exception as e:
                    self._log(f"[ERROR] Prim access failed {p}: {str(e)}", level="error")
            self._log(f"Waypoints initialized: {len(self._waypoints)} waypoints")
        return len(self._waypoints) > 0

    def reset_position(self):
        """Reset AGV position to origin."""
        origin_path = self._get_exposed_str("originPath")
        if not origin_path or '<' in origin_path:
            self._log(f"[ERROR] Invalid origin path: {origin_path}", level="error")
            return
        origin_prim = self._stage.GetPrimAtPath(origin_path)
        if origin_prim and origin_prim.IsValid():
            origin_w = self._get_world_translate(origin_prim)
            parent = self.prim.GetParent()
            if not self._ensure_translate_op():
                self._log("[ERROR] Failed to ensure translate op in reset_position", level="error")
                return
            if parent and parent.IsValid():
                new_local = self._world_to_local(parent, origin_w)
                self._set_local_translate(new_local)
            else:
                self._set_local_translate(origin_w)
        else:
            self._log(f"[ERROR] Origin prim not found: {origin_path}", level="error")

    def move_to_target(self, delta_time):
        """Move AGV to current target."""
        if not self._moving or not self._cur_target or not self._cur_target[0].IsValid():
            return
        cur_w = self._get_world_translate(self.prim)
        tgt_w = self._get_world_translate(self._cur_target[0])
        delta_w = tgt_w - cur_w
        dist = float(delta_w.GetLength())
        if dist < self._tol:
            self._log(f"Reached {self._cur_target[1]}")  # 이동 완료 로그
            self._handle_target_reached()
            return
        elif self._waiting_for_state:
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

    def request_state(self, target_type):
        """Request state from target (printer or stacker)."""
        if target_type == "3D_printer_01":
            printer_path = self._get_exposed_str("printer01Path")
            if printer_path and printer_path != "":
                _event_bus.push(EVT_PRINTER_REQ_STATE, payload={
                    "printer": printer_path,
                    "requester": str(self.prim_path)
                })
                self._log(f"Requested printer state from {printer_path}")
            else:
                self._log("[ERROR] Printer path is empty", level="error")
        elif target_type == "stacker_01":
            stacker_path = self._get_exposed_str("stacker01Path")
            if stacker_path and stacker_path != "":
                _event_bus.push(EVT_STACKER_REQ_PALLET, payload={
                    "stacker": stacker_path,
                    "requester": str(self.prim_path)
                })
                self._log(f"Requested pallet state from {stacker_path}")
            else:
                self._log("[ERROR] Stacker path is empty", level="error")
        self._waiting_for_state = True

    def pickup_pallet(self, target_type):
        """Handle pallet pickup or delivery based on target type."""
        if target_type == "3D_printer_01":
            if self._waiting_for_state and not self._moving:
                return
            _event_bus.push(EVT_AGV_DELIVER_PALLET, payload={
                "printer": self._get_exposed_str("printer01Path"),
                "pallet": "pallet_01"
            })
            self._log(f"Delivered pallet_01 to printer_01")  # 전달 완료 로그
        elif target_type == "stacker_01":
            self._log("Picked up pallet_01 from stacker_01")  # 픽업 완료 로그
            _event_bus.push(EVT_AGV_DELIVER_PALLET_TO_STACKER, payload={
                "stacker": self._get_exposed_str("stacker01Path"),
                "pallet": "pallet_01"
            })

    def _handle_target_reached(self):
        """Handle logic when a target is reached."""
        target_type = self._cur_target[1]
        if target_type == "stacker_01":
            self.request_state(target_type)  # Stacker 상태 요청
        elif target_type == "3D_printer_01":
            self.request_state(target_type)  # Printer 상태 요청
        else:
            self._idx += 1
            if self._idx >= len(self._waypoints):
                self._log("Sequence finished")
                self._moving = False
                return
            self._cur_target = self._waypoints[self._idx]
            self._moving = True

    def on_init(self):
        self._start_time = time.time()
        self._stage = omni.usd.get_context().get_stage()
        if not self._stage:
            print("[ERROR] [AGV] USD Stage not available in on_init")
            return
        if not self.prim or not self.prim.IsValid():
            print(f"[ERROR] [AGV] Invalid prim: {self.prim_path}")
            return
        prim_path_str = str(self.prim_path)
        if prim_path_str and ('<>' in prim_path_str or '</<Default Prim>>' in prim_path_str):
            print(f"[ERROR] [AGV] Invalid prim path: {prim_path_str}. Check USD file")
            return

        # logger 먼저 초기화
        self._agv_id = self._get_exposed_int("agvId", 1)
        self._agv_name = self._get_exposed_str("agvName", default=self.prim.GetName())
        self.logger = logging.getLogger(self._agv_name)
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False
        for h in list(self.logger.handlers):
            try:
                h.close()
            except:
                pass
            self.logger.removeHandler(h)
        sh = logging.StreamHandler(stream=sys.stdout)
        sh.setLevel(logging.INFO)
        sh.setFormatter(logging.Formatter("%(message)s"))
        self.logger.addHandler(sh)

        # 나머지 속성 초기화
        self._xf = UsdGeom.Xformable(self.prim)
        self._t_op = None
        if not self._ensure_translate_op():
            self._log("[ERROR] Failed to initialize translate op in on_init", level="error")
            return
        self._moving = False
        self._idx = 0
        self._cur_target = None
        self._waypoints = []
        self._speed = self._get_exposed_float("speed", 100.0)
        self._tol = self._get_exposed_float("tolerance", 1.0)
        self._use_target = self._get_exposed_bool("useTargetPath", False)
        self._target_path = self._get_exposed_str("targetPath", "")
        self._target_label = self._get_exposed_str("targetLabel", "target")
        self._return_to_origin = self._get_exposed_bool("returnToOrigin", False)
        self._waiting_for_state = False
        self._event_sub = None
        self._event_sub_stacker = None

        try:
            create_exposed_variables(self.prim, EXPOSED_ATTR_NS, self.BEHAVIOR_NS, self.VARIABLES_TO_EXPOSE)
            self._log("Exposed variables created")
        except Exception as e:
            self._log(f"[ERROR] Failed to create exposed variables: {str(e)}", level="error")
            return

        try:
            prop_window = omni.kit.window.property.get_window()
            if prop_window:
                prop_window.request_rebuild()
                self._log("Property window rebuilt")
            else:
                self._log("[WARN] Property window not found", level="warning")
        except Exception as e:
            self._log(f"[ERROR] Property window rebuild failed: {str(e)}", level="error")

        self._log(f"Initialized {self.prim_path}")
        if _event_bus is None:
            self._log("[ERROR] Event bus not available", level="error")
            return
        try:
            self._event_sub = _event_bus.create_subscription_to_pop_by_type(EVT_PRINTER_STATE, self.on_event, name="agv_printer_state")
            self._event_sub_stacker = _event_bus.create_subscription_to_pop_by_type(EVT_STACKER_PALLET_STATE, self.on_event, name="agv_stacker_state")
            self._log("Event bus subscribed")
        except Exception as e:
            self._log(f"[ERROR] Event bus subscription failed: {str(e)}", level="error")
            return

    def on_play(self):
        self._log("Simulation started")
        self._start_time = time.time()
        self._agv_id = self._get_exposed_int("agvId", 1)
        self._agv_name = self._get_exposed_str("agvName", default=self.prim.GetName())
        self._speed = self._get_exposed_float("speed", 100.0)
        self._tol = self._get_exposed_float("tolerance", 1.0)
        self._use_target = self._get_exposed_bool("useTargetPath", False)
        self._target_path = self._get_exposed_str("targetPath", "")
        self._target_label = self._get_exposed_str("targetLabel", "target")
        self._return_to_origin = self._get_exposed_bool("returnToOrigin", False)

        if not self._stage:
            self._log("[ERROR] Stage not ready, skipping init", level="error")
            return
        if not self.initialize_waypoints():
            self._log("[ERROR] Waypoints init failed - check prim paths", level="error")
            return
        self.reset_position()
        self._idx = 1 if len(self._waypoints) >= 2 and self._waypoints[0][1] == "origin" else 0
        self._cur_target = self._waypoints[self._idx] if self._idx < len(self._waypoints) else None
        self._moving = self._cur_target is not None
        mode_str = "single-target" if self._use_target else "waypoints"
        self._log(f"Started ({mode_str}) with speed={self._speed}, tol={self._tol}")

    def on_pause(self):
        self._log("Simulation paused")

    def on_stop(self):
        self._moving = False
        self._cur_target = None
        self._waiting_for_state = False
        self.reset_position()
        self._log("Simulation stopped")

    def on_update(self, current_time: float, delta_time: float):
        self.move_to_target(delta_time)  # 로그 제거, 이동 완료 시 move_to_target에서 처리
        if self._cur_target and self._cur_target[1] == "3D_printer_01":
            self.pickup_pallet("3D_printer_01")

    def on_event(self, event: carb.events.IEvent):
        if event.type == EVT_PRINTER_STATE:
            payload = event.payload
            if payload["printer"] == self._get_exposed_str("printer01Path") and payload["requester"] == str(self.prim_path):
                self._waiting_for_state = False
                if payload["free"]:
                    self.pickup_pallet("3D_printer_01")  # Printer로 pallet 전달
                    self._idx += 1  # 다음 waypoint로 이동
                    if self._idx < len(self._waypoints):
                        self._cur_target = self._waypoints[self._idx]
                        self._moving = True
                    self._log("Printer is idle, delivered pallet_01 and moving to next target")
                else:
                    self._log("Printer is busy, waiting")
        elif event.type == EVT_STACKER_PALLET_STATE:
            payload = event.payload
            if payload["stacker"] == self._get_exposed_str("stacker01Path") and payload["requester"] == str(self.prim_path):
                self._waiting_for_state = False
                if payload["has_pallet"]:
                    self.pickup_pallet("stacker_01")  # pallet_01 픽업
                    self.request_state("3D_printer_01")  # Printer 상태 즉시 요청
                    self._log("Pallet_01 confirmed in stacker, requesting printer status")
                else:
                    self._log("No pallet in stacker_01, waiting")

    def on_destroy(self):
        self._log("Destroyed")
        if hasattr(self, '_event_sub'):
            self._event_sub.unsubscribe()
        if hasattr(self, '_event_sub_stacker'):
            self._event_sub_stacker.unsubscribe()
        for h in list(self.logger.handlers):
            try:
                h.close()
            except:
                pass
            self.logger.removeHandler(h)