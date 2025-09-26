from omni.kit.scripting import BehaviorScript
import carb.eventdispatcher
import omni.usd
from pxr import UsdGeom, Gf, Usd, Sdf
import time
from isaacsim.replicator.behavior.global_variables import EXPOSED_ATTR_NS
from isaacsim.replicator.behavior.utils.behavior_utils import (
    create_exposed_variables,
    get_exposed_variable,
)
import omni.kit.app
import omni.timeline

event_dispatcher = carb.eventdispatcher.get_eventdispatcher_interface()
dms = carb.settings.get_settings()

# Event to send
EVT_ASSIGN_PRINTER = "EVT_ASSIGN_PRINTER"
EVT_AGV_PICK_UP_PALLET = "EVT_AGV_PICK_UP_PALLET"
EVT_AGV_DROP_PALLET = "EVT_AGV_DROP_PALLET" 
EVT_LET_PRINTER_WORK = "EVT_LET_PRINTER_WORK"
EVT_STACKER_ASSIGNMENT = "EVT_STACKER_ASSIGNMENT"

# Event to receive
EVT_ASSIGN_PALLET_TO_AGV = "EVT_ASSIGN_PALLET_TO_AGV"
EVT_LET_AGV_MOVE_TO_STACKER = "EVT_LET_AGV_MOVE_TO_STACKER"
EVT_LET_AGV_MOVE_TO_PRINTER = 'EVT_LET_AGV_MOVE_TO_PRINTER'


ORIGIN_POS = "/World/agv_target_pos/agv_origin_pos"
STACKER_PATH = ["/World/agv_target_pos/stacker01_pos", "/World/agv_target_pos/stacker02_pos"]
PRINTER_PATH = ["/World/agv_target_pos/_Dprinter01_pos", "/World/agv_target_pos/_Dprinter02_pos"]

EVT_AVAILABLE_AGV = "EVT_AVAILABLE_AGV"

class AGV:
    def __init__(self, agv_id, manager):
        """Initialize AGV object with ID, manager reference, and default attributes."""
        self._stage = omni.usd.get_context().get_stage()
        self.agv_id = agv_id
        self.status = "idle"  # idle, busy, breakdown
        self.pallet_to_pick = None
        self.has_pallet = None
        self.processing_job = None
        self.target = None
        self._cur_target = None
        self._cur_target_type = None
        self._speed = 50.0
        self._moving = False
        self._tol = 0.2
        self._xf = None
        self._t_op = None
        self._manager = manager  # Reference to AGVManager for time data

    def pick_up_pallet(self, pallet_id):
        """Simulate picking up a pallet, with a 3-second delay, and update status."""
        time.sleep(3)
        self._log(f"AGV_{self.agv_id} picked up the pallet_{pallet_id}")
        self.has_pallet = pallet_id

    def drop_pallet(self, pallet_id):
        """Simulate dropping a pallet, with a 3-second delay, and update status."""
        time.sleep(3)
        self._log(f"AGV_{self.agv_id} dropped the pallet_{pallet_id}")

    def move_to_target(self, prim_path, delta_time: float = 1/60.0):
        """Move AGV to the specified prim path, checking distance and updating position."""
        if prim_path is None:
            self._log(f"[ERROR] move_to_target called with None prim_path")
            return False
        sdf_path = Sdf.Path(prim_path)
        if not sdf_path.IsAbsolutePath() or not sdf_path.IsPrimPath():
            self._log(f"Invalid prim path: {prim_path}")
            return False
        target_prim = self._stage.GetPrimAtPath(sdf_path)
        if not target_prim or not target_prim.IsValid():
            self._log(f"Prim not found at: {prim_path}")
            return False

        cur_mat = self._xf.ComputeLocalToWorldTransform(0.0)
        cur_pos = cur_mat.ExtractTranslation()

        tgt_mat = UsdGeom.Xformable(target_prim).ComputeLocalToWorldTransform(0.0)
        tgt_pos = tgt_mat.ExtractTranslation()

        delta = tgt_pos - cur_pos
        dist = float(delta.GetLength())


        if dist < self._tol:
            return True
        
        step_len = self._speed * (delta_time if delta_time > 0 else 1/60.0)
        step_len = min(step_len, dist)
        step = (delta / dist) * step_len

        new_pos = cur_pos + step
        self._t_op.Set(new_pos)

        return False

    def _get_world_translate(self, prim) -> Gf.Vec3d:
        """Get the world translation of a prim."""
        if not prim or not prim.IsValid():
            return Gf.Vec3d(0, 0, 0)
        xform = omni.usd.get_world_transform_matrix(prim)
        return xform.ExtractTranslation()

    def _world_to_local(self, parent_prim, world_pos: Gf.Vec3d) -> Gf.Vec3d:
        """Convert world position to local position relative to a parent prim."""
        if not parent_prim or not parent_prim.IsValid():
            return world_pos
        parent_xform = omni.usd.get_world_transform_matrix(parent_prim)
        parent_xform_inv = parent_xform.GetInverse()
        return parent_xform_inv.Transform(world_pos)

    def _set_local_translate(self, pos: Gf.Vec3d):
        """Set the local translation of the AGV prim."""
        if not self.prim or not self.prim.IsValid():
            self._log("Invalid AGV prim")
            return
        xformable = UsdGeom.Xformable(self.prim)
        if xformable:
            ops = xformable.GetOrderedXformOps()
            translate_op = None
            for op in ops:
                if op.GetOpType() == UsdGeom.XformOp.TypeTranslate:
                    translate_op = op
                    break
            if not translate_op:
                translate_op = xformable.AddTranslateOp()
            translate_op.Set(Gf.Vec3d(pos))
            #omni.kit.app.get_app().update()

    def _log(self, message: str):
        """Log a message with simulation time."""
        print(f"{simulation_time(self._manager)} [AGV]: {message}")

class AGVManager(BehaviorScript):
    BEHAVIOR_NS = "AGVManagerBehavior"

    VARIABLES_TO_EXPOSE = [
        {"attr_name": "agv_id", "attr_type": Sdf.ValueTypeNames.Int, "default_value": 1},
    ]

    def on_init(self):
        """Initialize the AGVManager, set up observers, and initialize AGV object."""
        self._stage = omni.usd.get_context().get_stage()
        create_exposed_variables(self.prim, EXPOSED_ATTR_NS, self.BEHAVIOR_NS, self.VARIABLES_TO_EXPOSE)
        self.agv_id = self._retrieve_exposed_value("agv_id")
        dms.set(f"simulation/available_agv/{self.agv_id}", self.agv_id)

        self._total_paused_time = 0.0
        self._pause_start = None
        self.agv = AGV(self.agv_id, self)
        self.agv.prim = self.prim
        self.agv._xf = UsdGeom.Xformable(self.prim)
        self.agv._ops = self.agv._xf.GetOrderedXformOps()
        if not self.agv._ops:
            self.agv._ops = [self.agv._xf.AddTranslateOp()]
        self.agv._t_op = self.agv._ops[0]

        self.assigned_pallets = []
        self.has_pallet = None
        # self._moving = False
        self.Before=False

        self.pallet_observer = self.get_event_from_dispatcher(EVT_ASSIGN_PALLET_TO_AGV, self._return_payload_of_event)
        self.printer_observer = self.get_event_from_dispatcher(EVT_LET_AGV_MOVE_TO_PRINTER, self._return_payload_of_event)
        self.stacker_observer = self.get_event_from_dispatcher(EVT_LET_AGV_MOVE_TO_STACKER, self._return_payload_of_event)

        self._log(f"Initialized AGV_{self.agv_id}, prim valid: {self.prim.IsValid()}")

    def on_play(self):
        """Start the simulation, set start time if not set."""
        if not hasattr(self, '_start_time'):
            self._start_time = time.time()
            self._total_paused_time = 0.0
        dms.set(f"simulation/available_agv/{self.agv_id}", self.agv_id)

    def on_pause(self):
        """Pause the simulation, record pause start time."""
        self._pause_start = time.time()
        self.agv._moving = False
        self._log(f"AGV {self.agv_id} simulation paused")

    def on_stop(self):
        """Stop the simulation, reset position, and clean up."""
        self.agv._moving = False
        self._log(f"AGV {self.agv_id} simulation stopped")
        dms.set(f"simulation/available_agv/{self.agv_id}", self.agv_id)

        origin_prim = self._stage.GetPrimAtPath(ORIGIN_POS)
        if origin_prim and origin_prim.IsValid():
            origin_pos = self.agv._get_world_translate(origin_prim)
            self.agv._set_local_translate(origin_pos)
            self._log(f"AGV {self.agv_id} position reset to agv_origin_pos at {origin_pos}")
            # omni.kit.app.get_app().update()
        else:
            self._log(f"Error: Could not find agv_origin_pos at {ORIGIN_POS}")

        if hasattr(self, '_start_time'):
            del self._start_time
        if hasattr(self, '_total_paused_time'):
            del self._total_paused_time
        if hasattr(self, '_pause_start'):
            del self._pause_start
        self.on_init()

    def on_destroy(self):
        """Destroy the behavior, reset observers."""
        self.pallet_observer.reset()
        self.printer_observer.reset()
        self.stacker_observer.reset()
        self._log(f"AGV {self.agv_id} behavior destroyed")

    def on_update(self, current_time: float, delta_time: float):
        """Update AGV position every frame if moving."""
        if not self.agv._cur_target:
            if self.agv._moving:
                    self._log(f"[ERROR] _moving is True but _cur_target is None, resetting _moving")
                    
            return
        if self.agv._moving and self.agv._cur_target:
            reached = self.agv.move_to_target(self.agv._cur_target, delta_time)
            if reached:
                self.agv._moving = False
                self._process_target_reached(self.agv._cur_target_type, self.agv.agv_id)
                

    def _process_target_reached(self, target, assigned_agv):
        """Process actions when AGV reaches target."""
        if self.agv.agv_id != assigned_agv:
            return
        self._log(f"AGV_{self.agv_id} reached at {target}_{self.agv.target}")
        if target == "stacker":
            allocation_stacker = dms.get("simulation/allocation_stacker") or []

            if isinstance(allocation_stacker, int):
                allocation_stacker = [allocation_stacker]

            if self.agv.target in allocation_stacker:
                self.agv.pick_up_pallet(self.agv.pallet_to_pick)
                self.agv.has_pallet = self.agv.pallet_to_pick
                self.send_event_to_stacker(EVT_AGV_PICK_UP_PALLET, self.agv.target, self.agv.has_pallet)
                self.send_event_to_resource_assigner(EVT_ASSIGN_PRINTER, self.agv)

            else:
                self.agv.drop_pallet(self.agv.has_pallet)
                dms.set("simulation/completion_job",self.agv.processing_job)
                self.send_event_to_stacker(EVT_AGV_DROP_PALLET, self.agv.target, self.agv.has_pallet)
                current_agv_list = dms.get("simulation/available_agv_list") or []
                if self.agv.agv_id not in current_agv_list:
                    current_agv_list.append(self.agv_id)
                    dms.set_int_array("simulation/available_agv_list", current_agv_list)
                    dms.set(f"simulation/available_agv/{self.agv_id}", self.agv_id)
                self.agv.status = "idle"
                self.agv.has_pallet = None
                self.agv.processing_job = None

        elif target == "printer":
            if self.agv.has_pallet is not None:
                self.agv.drop_pallet(self.agv.has_pallet)
                current_agv_list = dms.get("simulation/available_agv_list") or []
                if self.agv.agv_id not in current_agv_list:
                    current_agv_list.append(self.agv_id)
                    dms.set_int_array("simulation/available_agv_list", current_agv_list)
                self.send_event_to_printer(EVT_LET_PRINTER_WORK, self.agv)
                self.agv.has_pallet = None
                self.agv.processing_job = None

            else:
                self.agv.pick_up_pallet(self.agv.pallet_to_pick)
                self.agv.has_pallet = self.agv.pallet_to_pick
                self.send_event_to_printer(EVT_AGV_PICK_UP_PALLET, self.agv)
                self.send_event_to_resource_assigner(EVT_STACKER_ASSIGNMENT, self.agv)
            self.agv.status = "idle"

    def _inform_target_pos_to_agv(self, target, assigned_agv):
        """Inform AGV of target position and initiate movement."""
        if self.agv.agv_id != assigned_agv:
            self._log(f"Ignoring event for AGV_{assigned_agv}")
            return

        if target == "stacker":
            if self.agv.target is None or self.agv.target < 1 or self.agv.target > len(STACKER_PATH):
                self._log(f"Invalid stacker target: {self.agv.target}")
                return
            
            prim_path = STACKER_PATH[self.agv.target - 1]
            self.agv._cur_target = prim_path
            self.agv._cur_target_type = target
            self.agv._moving = True
            self.agv.status = "busy"
            self._log(f"AGV_{self.agv.agv_id} is moving to stacker_{self.agv.target}...")
            # print(f"[DEBUG] self.agv._moving: {self.agv._moving} and self.agv._cur_target:{self.agv._cur_target}")
            self.agv.move_to_target(prim_path, delta_time=1/60)

        elif target == "printer":
            if self.agv.target is None or self.agv.target < 1 or self.agv.target > len(PRINTER_PATH):
                self._log(f"Invalid printer target: {self.agv.target}")
                return
            prim_path = PRINTER_PATH[self.agv.target-1]
            self.agv._cur_target = prim_path
            self.agv._cur_target_type = target
            #print(f"[DEBUG] {self.agv._cur_target}, {self.agv._cur_target_type}")
            self.agv._moving = True
            self.agv.status = "busy"
            self._log(f"AGV_{self.agv_id} is moving to printer_{self.agv.target}...")
            # print(f"[DEBUG] self.agv._moving: {self.agv._moving} and self.agv._cur_target:{self.agv._cur_target}")
            self.agv.move_to_target(prim_path, delta_time=1/60)
        else:
            self._log(f"Invalid target type: {target}")

    def _log(self, message: str):
        """Log a message with simulation time."""
        print(f"{simulation_time(self)} [AGV]: {message}")

    def _retrieve_exposed_value(self, key, default: int = 0) -> int:
        """Retrieve an exposed value from the prim."""
        full_path = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:{key}"
        value = get_exposed_variable(self.prim, full_path)
        return value

    def _return_payload_of_event(self, event):
        """Handle received events and return payload."""
        self._log(f"Received event {event.event_name}, payload: {event.payload}")
        payload = event.payload
        if event.event_name == EVT_ASSIGN_PALLET_TO_AGV:
            target = payload.get("target")
            if not target:
                self._log("Error: No target in EVT_ASSIGN_PALLET_TO_AGV payload")
                return
            if self.agv._moving:
                # self._log(f"[DEBUG] Ignoring EVT_ASSIGN_PALLET_TO_AGV: AGV is moving to {self.agv._cur_target}")
                return
            self.agv.processing_job = payload.get("job_id")
            self.agv.pallet_to_pick = payload.get("pallet_id")
            self.agv.target = payload.get("stacker_id" if target == "stacker" else "printer_id")
            assigned_agv = payload.get("assigned_agv")
            if self.agv.target is None:
                self._log(f"Error: Invalid target ID for {target}")
                return
            # print(f"[DEBUG] Setting target: {target}, target_id: {self.agv.target}")
            self._inform_target_pos_to_agv(target, assigned_agv)
            return target, assigned_agv
        
        elif event.event_name in (EVT_LET_AGV_MOVE_TO_PRINTER, EVT_LET_AGV_MOVE_TO_STACKER):
            assigned_agv = payload.get("agv_id")
            target = "printer" if event.event_name == EVT_LET_AGV_MOVE_TO_PRINTER else "stacker"
            if event.event_name == EVT_LET_AGV_MOVE_TO_PRINTER:
                self.agv.target = payload.get("assigned_printer")
                # print(f"[DEBUG] EVT_LET_AGV_MOVE_TO_PRINTER, assigned_printer: {self.agv.target}")
            elif event.event_name == EVT_LET_AGV_MOVE_TO_STACKER:
                self.agv.processing_job = payload.get("job")
                self.agv.has_pallet = payload.get("pallet")
                self.agv.target = payload.get("target_stacker")
                # print(f"[DEBUG] EVT_LET_AGV_MOVE_TO_STACKER, target_stacker: {self.agv.target}")
            if self.agv.target is None:
                self._log(f"Error: Invalid target ID for {target}")
                return
            self._inform_target_pos_to_agv(target, assigned_agv)
            return target, assigned_agv

    def send_event_to_resource_assigner(self, event_name, agv):
        """Send event to resource assigner."""
        self._log(f"Sending {event_name}: agv_id={agv.agv_id}, pallet_id={agv.has_pallet}, job_id={agv.processing_job}")
        event_dispatcher.dispatch_event(
            event_name=str(event_name),
            payload={
                "agv_id": agv.agv_id,
                "has_pallet": agv.has_pallet,
                "processing_job": agv.processing_job
            }
        )

    def send_event_to_printer(self, event_name, agv):
        """Send event to printer."""
        self._log(f"Sending {event_name}: agv_id={agv.agv_id}, pallet_id={agv.has_pallet}, job_id={agv.processing_job}, printer_id={agv.target}")
        event_dispatcher.dispatch_event(
            event_name=str(event_name),
            payload={
                "agv_id": agv.agv_id,
                "pallet": agv.has_pallet,
                "processing_job": agv.processing_job,
                "assigned_printer": agv.target
            }
        )

    def send_event_to_stacker(self, event_name, stacker_id, pallet_id):
        """Send event to stacker."""
        self._log(f"Sending {event_name}: stacker_id={stacker_id}, pallet_id={pallet_id}")
        event_dispatcher.dispatch_event(
            event_name=str(event_name),
            payload={
                "stacker_id": stacker_id,
                "pallet_id": pallet_id
            }
        )

    def get_event_from_dispatcher(self, event_name, callback_func):
        """Subscribe to an event."""
        observer = event_dispatcher.observe_event(
            event_name=event_name,
            on_event=callback_func,
            order=0,
        )
        return observer
    

def simulation_time(obj) -> str:
    """Calculate simulation time in [HH:MM:SS] format, accounting for paused time."""
    start_time = getattr(obj, '_start_time', time.time())
    total_paused_time = getattr(obj, '_total_paused_time', 0.0)
    pause_start = getattr(obj, '_pause_start', None)
    current_time = time.time()
    if pause_start is not None:
        total_paused_time += current_time - pause_start
        obj._total_paused_time = total_paused_time
        obj._pause_start = None  # Prevent double-counting
    elapsed = current_time - start_time - total_paused_time
    sec = int(elapsed)
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return f"[{h:02d}:{m:02d}:{s:02d}]"