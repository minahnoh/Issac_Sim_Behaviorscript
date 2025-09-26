import omni.usd
from omni.kit.scripting import BehaviorScript
import carb.events
import carb.eventdispatcher
import omni.kit.app
from pxr import UsdGeom, Gf, Usd, Sdf
import time
import logging
import sys
from isaacsim.replicator.behavior.global_variables import EXPOSED_ATTR_NS
from isaacsim.replicator.behavior.utils.behavior_utils import (
    create_exposed_variables,
    get_exposed_variable,
)

_event_bus = omni.kit.app.get_app().get_message_bus_event_stream()
_event_dispatcher = carb.eventdispatcher.get_eventdispatcher_interface()

EVT_PRINTER_REQ_STATE = carb.events.type_from_string("omni.my.extension.EVT_PRINTER_REQ_STATE")
EVT_PRINTER_STATE = carb.events.type_from_string("omni.my.extension.EVT_PRINTER_STATE")
EVT_AGV_DELIVER_PALLET = carb.events.type_from_string("omni.my.extension.EVT_AGV_DELIVER_PALLET")
EVT_PRINTER_DONE = carb.events.type_from_string("omni.my.extension.EVT_PRINTER_DONE")
EVT_STACKER_REQ_PALLET = carb.events.type_from_string("omni.my.extension.EVT_STACKER_REQ_PALLET")
EVT_STACKER_PALLET_STATE = carb.events.type_from_string("omni.my.extension.EVT_STACKER_PALLET_STATE")
EVT_STACKER_REQ_SLOT = carb.events.type_from_string("omni.my.extension.EVT_STACKER_REQ_SLOT")
EVT_STACKER_SLOT_STATE = carb.events.type_from_string("omni.my.extension.EVT_STACKER_SLOT_STATE")
EVT_AGV_DELIVER_PALLET_TO_STACKER = carb.events.type_from_string("omni.my.extension.EVT_AGV_DELIVER_PALLET_TO_STACKER")
EVT_PALLET_SEIZE = carb.events.type_from_string("omni.my.extension.EVT_PALLET_SEIZE")
EVT_PALLET_RELEASE = carb.events.type_from_string("omni.my.extension.EVT_PALLET_RELEASE")
EVT_PALLET_STATUS = carb.events.type_from_string("omni.my.extension.EVT_PALLET_STATUS")
EVT_JOB_ASSIGNS_PALLET_TO_AGV = "EVT_JOB_ASSIGNS_PALLET_TO_AGV"

class Agv(BehaviorScript):
    BEHAVIOR_NS = "agvBehavior"

    VARIABLES_TO_EXPOSE = [
        {"attr_name": "id", "attr_type": Sdf.ValueTypeNames.Int, "default_value": 1},
        {"attr_name": "agvName", "attr_type": Sdf.ValueTypeNames.String, "default_value": "AGV_01"},
        {"attr_name": "speed", "attr_type": Sdf.ValueTypeNames.Float, "default_value": 100.0},
        {"attr_name": "tolerance", "attr_type": Sdf.ValueTypeNames.Float, "default_value": 1.0},
        {"attr_name": "originPath", "attr_type": Sdf.ValueTypeNames.String, "default_value": "/World/agv_target_pos/agv_origin_pos"},
        {"attr_name": "stacker01Path", "attr_type": Sdf.ValueTypeNames.String, "default_value": "/World/Stacker_01"},
        {"attr_name": "printer01Path", "attr_type": Sdf.ValueTypeNames.String, "default_value": "/World/Printer_01"},
        {"attr_name": "stacker02Path", "attr_type": Sdf.ValueTypeNames.String, "default_value": "/World/Stacker_02"},
        {"attr_name": "useTargetPath", "attr_type": Sdf.ValueTypeNames.Bool, "default_value": False},
        {"attr_name": "targetPath", "attr_type": Sdf.ValueTypeNames.String, "default_value": ""},
        {"attr_name": "targetLabel", "attr_type": Sdf.ValueTypeNames.String, "default_value": "target"},
        {"attr_name": "returnToOrigin", "attr_type": Sdf.ValueTypeNames.Bool, "default_value": False},
        {"attr_name": "priority", "attr_type": Sdf.ValueTypeNames.Int, "default_value": 1},
    ]

    def _get_exposed_str(self, key: str, default: str = ""):
        full = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:{key}"
        v = get_exposed_variable(self.prim, full)
        return str(v) if v not in (None, "") else default

    def _get_exposed_int(self, key: str, default: int = 0):
        full = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:{key}"
        v = get_exposed_variable(self.prim, full)
        return int(v) if v is not None else default

    def _get_exposed_bool(self, key: str, default: bool = False):
        full = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:{key}"
        v = get_exposed_variable(self.prim, full)
        return bool(v) if v is not None else default

    def _get_exposed_float(self, key: str, default: float = 0.0):
        full = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:{key}"
        v = get_exposed_variable(self.prim, full)
        return float(v) if v is not None else default

    def _get_world_translate(self, prim):
        return UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(Usd.TimeCode.Default()).ExtractTranslation()

    def _world_to_local(self, parent_prim, world_pos: Gf.Vec3d):
        parent_xf = UsdGeom.Xformable(parent_prim).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        inv = Gf.Matrix4d(parent_xf).GetInverse()
        return inv.Transform(Gf.Vec3d(world_pos))

    def _ensure_translate_op(self):
        self._xf = UsdGeom.Xformable(self.prim)
        ops = self._xf.GetOrderedXformOps()
        t_op = next((op for op in ops if op.GetOpType() == UsdGeom.XformOp.TypeTranslate), None)
        if t_op is None:
            t_op = self._xf.AddTranslateOp()
        self._t_op = t_op
        return True

    def _set_local_translate(self, local_pos: Gf.Vec3d):
        if self._t_op:
            self._t_op.Set(local_pos, Usd.TimeCode.Default())

    def _elapsed(self):
        if not self._start_time:
            return "[00:00:00]"
        sec = int(time.time() - self._start_time)
        h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
        return f"[{h:02d}:{m:02d}:{s:02d}]"

    def _log(self, msg, level="info"):
        line = f"{self._elapsed()} [AGV:{self.agv_name}] {msg}"
        if level == "warning":
            self.logger.warning(line)
        elif level == "error":
            self.logger.error(line)
        else:
            self.logger.info(line)

    def initialize_waypoints(self):
        self._waypoints = []
        self._stage = omni.usd.get_context().get_stage()
        path_seq = [
            self._get_exposed_str("originPath"),
            self._get_exposed_str("stacker01Path"),
            self._get_exposed_str("printer01Path"),
            self._get_exposed_str("stacker02Path"),
            self._get_exposed_str("originPath")
        ]
        label_seq = ["origin", "stacker_01", "printer_01", "stacker_02", "origin"]
        for p, lbl in zip(path_seq, label_seq):
            prim = self._stage.GetPrimAtPath(p)
            if prim and prim.IsValid():
                self._waypoints.append((prim, lbl))
            else:
                self._log(f"Invalid prim path: {p}", level="warning")
        self._log(f"Waypoints initialized: {len(self._waypoints)} waypoints")

    def on_init(self):
        self._start_time = time.time()
        self._stage = omni.usd.get_context().get_stage()
        self.id = self._get_exposed_int("id", 1)
        self.agv_name = self._get_exposed_str("agvName", "AGV_01")
        self.speed = self._get_exposed_float("speed", 100.0)
        self.tolerance = self._get_exposed_float("tolerance", 1.0)
        self.priority = self._get_exposed_int("priority", 1)
        self.logger = logging.getLogger(f"AGV_{self.id}")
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

        create_exposed_variables(self.prim, EXPOSED_ATTR_NS, self.BEHAVIOR_NS, self.VARIABLES_TO_EXPOSE)
        omni.kit.window.property.get_window().request_rebuild()

        self._log(f"Initialized {self.prim_path}")

        self._event_sub_job = _event_dispatcher.observe_event(
            event_name=EVT_JOB_ASSIGNS_PALLET_TO_AGV,
            on_event=self.on_job_event,
            order=self.priority,
            observer_name=f"AGV_{self.id}_Job_Observer"
        )
        self._event_sub_pallet = _event_bus.create_subscription_to_pop_by_type(EVT_PALLET_STATUS, self.on_pallet_event, name=f"agv_{self.id}_pallet")
        self._event_sub_printer = _event_bus.create_subscription_to_pop_by_type(EVT_PRINTER_STATE, self.on_printer_event, name=f"agv_{self.id}_printer")
        self._event_sub_printer_done = _event_bus.create_subscription_to_pop_by_type(EVT_PRINTER_DONE, self.on_printer_event, name=f"agv_{self.id}_printer_done")
        self._event_sub_stacker = _event_bus.create_subscription_to_pop_by_type(EVT_STACKER_PALLET_STATE, self.on_stacker_event, name=f"agv_{self.id}_stacker")
        self._event_sub_slot = _event_bus.create_subscription_to_pop_by_type(EVT_STACKER_SLOT_STATE, self.on_stacker_event, name=f"agv_{self.id}_slot")

        self.current_pallet = None
        self.current_target = None
        self._waiting_for_pallet = False
        self._waiting_for_printer = False
        self._waiting_for_slot = False
        self.initialize_waypoints()
        self._current_waypoint = 0
        self._ensure_translate_op()

    def on_job_event(self, event: carb.eventdispatcher.Event):
        if event.event_name == EVT_JOB_ASSIGNS_PALLET_TO_AGV and event.payload["priority"] == self.priority:
            self.current_pallet = event.payload["pallet_id"]
            self.current_target = event.payload["target_stacker"]
            self._log(f"Assigned {self.current_pallet} from Job, moving to {self.current_target}")
            self._waiting_for_pallet = True
            _event_bus.push(EVT_STACKER_REQ_PALLET, {
                "stacker": self.current_target,
                "pallet": self.current_pallet,
                "requester": self.prim_path,
                "original_requester": self.prim_path,
            })
            self._log(f"Requested pallet state from {self.current_target}")

    def on_pallet_event(self, event: carb.events.IEvent):
        if event.payload["requester"] == self.prim_path and event.payload["pallet"] == self.current_pallet:
            if event.payload["status"] == "seized" and event.payload["owner"] == self.prim_path:
                self._waiting_for_pallet = False
                self._log(f"Picked up {self.current_pallet} from {self.current_target}")
                self._waiting_for_printer = True
                _event_bus.push(EVT_PRINTER_REQ_STATE, {
                    "printer": self._get_exposed_str("printer01Path"),
                    "requester": self.prim_path,
                })
                self._log(f"Requested printer state from {self._get_exposed_str('printer01Path')}")
            elif event.payload.get("error"):
                self._log(f"Cannot seize {self.current_pallet}: {event.payload['error']}", level="warning")
                self.current_pallet = None

    def on_stacker_event(self, event: carb.events.IEvent):
        if event.type == EVT_STACKER_PALLET_STATE and event.payload["requester"] == self.prim_path:
            if event.payload["has_pallet"]:
                self._log(f"{self.current_pallet} confirmed in stacker, seizing")
                _event_bus.push(EVT_PALLET_SEIZE, {
                    "pallet": self.current_pallet,
                    "requester": self.prim_path,
                })
            else:
                self._log(f"{self.current_pallet} not available in {self.current_target}", level="warning")
                self.current_pallet = None
        elif event.type == EVT_STACKER_SLOT_STATE and event.payload["requester"] == self.prim_path:
            self._waiting_for_slot = False
            if event.payload["has_empty_slot"]:
                self._log(f"Stacker_02 has empty slot, delivering {self.current_pallet}")
                _event_bus.push(EVT_AGV_DELIVER_PALLET_TO_STACKER, {
                    "stacker": event.payload["stacker"],
                    "pallet": self.current_pallet,
                    "requester": self.prim_path,
                })
                _event_bus.push(EVT_PALLET_RELEASE, {
                    "pallet": self.current_pallet,
                    "requester": self.prim_path,
                })
                self._log(f"Placed {self.current_pallet} in stacker_02")
                self.current_pallet = None
                self._current_waypoint += 1
            else:
                self._log(f"No empty slot in {event.payload['stacker']}", level="warning")

    def on_printer_event(self, event: carb.events.IEvent):
        if event.type == EVT_PRINTER_STATE and event.payload["requester"] == self.prim_path:
            self._waiting_for_printer = False
            if event.payload["free"]:
                self._log(f"Printer is idle, delivering {self.current_pallet}")
                _event_bus.push(EVT_AGV_DELIVER_PALLET, {
                    "printer": event.payload["printer"],
                    "pallet": self.current_pallet,
                    "requester": self.prim_path,
                })
                _event_bus.push(EVT_PALLET_RELEASE, {
                    "pallet": self.current_pallet,
                    "requester": self.prim_path,
                })
                self._log(f"Delivered {self.current_pallet} to printer")
                self._current_waypoint += 1
            else:
                self._log(f"Printer is busy, cannot deliver {self.current_pallet}", level="warning")
        elif event.type == EVT_PRINTER_DONE and event.payload["pallet"] == self.current_pallet:
            self._log(f"Printer completed job for {self.current_pallet}, picking up")
            _event_bus.push(EVT_PALLET_SEIZE, {
                "pallet": self.current_pallet,
                "requester": self.prim_path,
            })
            self._waiting_for_slot = True
            _event_bus.push(EVT_STACKER_REQ_SLOT, {
                "stacker": self._get_exposed_str("stacker02Path"),
                "requester": self.prim_path,
            })
            self._log(f"Requested slot state from {self._get_exposed_str('stacker02Path')}")

    def on_update(self, current_time: float, delta_time: float):
        if self._current_waypoint >= len(self._waypoints):
            self._log("Sequence finished")
            return
        target_prim, target_label = self._waypoints[self._current_waypoint]
        target_pos = self._get_world_translate(target_prim)
        current_pos = self._get_world_translate(self.prim)
        dist = (target_pos - current_pos).GetLength()
        if dist > self.tolerance:
            direction = (target_pos - current_pos).GetNormalized()
            move = direction * min(self.speed * delta_time, dist)
            new_pos = current_pos + move
            self._set_local_translate(self._world_to_local(self.prim.GetParent(), new_pos))
        else:
            self._log(f"Reached {target_label}")
            if target_label == "stacker_01" and self.current_pallet:
                self._waiting_for_pallet = True
                _event_bus.push(EVT_STACKER_REQ_PALLET, {
                    "stacker": self._get_exposed_str("stacker01Path"),
                    "pallet": self.current_pallet,
                    "requester": self.prim_path,
                    "original_requester": self.prim_path,
                })
                self._log(f"Requested pallet state from {self._get_exposed_str('stacker01Path')}")
            elif target_label == "printer_01" and self.current_pallet:
                self._waiting_for_printer = True
                _event_bus.push(EVT_PRINTER_REQ_STATE, {
                    "printer": self._get_exposed_str("printer01Path"),
                    "requester": self.prim_path,
                })
                self._log(f"Requested printer state from {self._get_exposed_str('printer01Path')}")
            elif target_label == "stacker_02" and self.current_pallet:
                self._waiting_for_slot = True
                _event_bus.push(EVT_STACKER_REQ_SLOT, {
                    "stacker": self._get_exposed_str("stacker02Path"),
                    "requester": self.prim_path,
                })
                self._log(f"Requested slot state from {self._get_exposed_str('stacker02Path')}")
            elif target_label == "origin" and not self.current_pallet:
                self._log("Sequence finished")
                return
            self._current_waypoint += 1

    def on_destroy(self):
        self._log("Destroyed")
        for sub in [self._event_sub_pallet, self._event_sub_printer, self._event_sub_printer_done, self._event_sub_stacker, self._event_sub_slot]:
            if hasattr(self, sub.__name__) and getattr(self, sub.__name__):
                getattr(self, sub.__name__).unsubscribe()
        if hasattr(self, '_event_sub_job'):
            self._event_sub_job.reset()
        for h in list(self.logger.handlers):
            try:
                h.close()
            except:
                pass
            self.logger.removeHandler(h)