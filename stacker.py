from omni.kit.scripting import BehaviorScript
from omni.usd import get_context
import carb.eventdispatcher
import time
from isaacsim.replicator.behavior.global_variables import EXPOSED_ATTR_NS
from isaacsim.replicator.behavior.utils.behavior_utils import (
    create_exposed_variables,
    get_exposed_variable,
)
from pxr import Sdf
import omni.timeline

event_dispatcher = carb.eventdispatcher.get_eventdispatcher_interface()
settings = carb.settings.get_settings()
NUM_OF_SLOT = 3

#Event to send
EVT_RETRIEVE_PALLET = "EVT_RETRIEVE_PALLET"

# Event to observe
EVT_AGV_PICK_UP_PALLET = "EVT_AGV_PICK_UP_PALLET"
EVT_AGV_DROP_PALLET = "EVT_AGV_DROP_PALLET"

class Stacker:
    def __init__(self, stacker_id):
        self.stacker_id = stacker_id
        self.pallet_list = []
        self.is_full = False

class StackerManager(BehaviorScript):
    BEHAVIOR_NS = "StackerManagerBehavior"

    VARIABLES_TO_EXPOSE = [
        {"attr_name": "stacker_id", "attr_type": Sdf.ValueTypeNames.Int, "default_value": 1},
    ]

    def on_init(self):
        self._stage = get_context().get_stage()
        full_path = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:stacker_id"
        create_exposed_variables(self.prim, EXPOSED_ATTR_NS, self.BEHAVIOR_NS, self.VARIABLES_TO_EXPOSE)
        self.stacker_id = get_exposed_variable(self.prim, full_path)
        self.stacker = Stacker(self.stacker_id)

        self._total_paused_time = 0.0
        self._pause_start = None

        self.agv_observer1 = self._get_event_from_dispatcher(EVT_AGV_PICK_UP_PALLET, self._return_payload_of_event)
        self.agv_observer2 = self._get_event_from_dispatcher(EVT_AGV_DROP_PALLET, self._return_payload_of_event)

        if self.stacker_id == 1:
            self._set_stacker_as_allocation_stacker()
        else:
            self._set_stacker_as_return_stacker()

        self.log(f"Initialized Stacker_{self.stacker_id}, prim valid: {self.prim.IsValid()}")
        # timeline = omni.timeline.get_timeline_interface()


    def on_play(self):
        if not hasattr(self, '_start_time'):
            self._start_time = time.time()
            self._total_paused_time = 0.0
        settings.set(f"simulation/stacker_{self.stacker_id}/pallet_list", self.stacker.pallet_list)
        # timeline = omni.timeline.get_timeline_interface()

    def on_pause(self):
        self._pause_start = time.time()


    def on_stop(self):
        self.log(f"Stacker_{self.stacker_id} simulation stopped")
        settings.destroy_item(f"simulation/stacker_{self.stacker_id}/pallet_list")
        if hasattr(self, '_start_time'):
            del self._start_time
        if hasattr(self, '_total_paused_time'):
            del self._total_paused_time
        if hasattr(self, '_pause_start'):
            del self._pause_start
        self.on_init()

    def on_destroy(self):
        self.agv_observer1.reset()
        self.agv_observer2.reset()
        self.log(f"Stacker_{self.stacker_id} behavior destroyed")

    def _set_stacker_as_allocation_stacker(self):
        allocation_stacker = settings.get("simulation/allocation_stacker") or []
        if isinstance(allocation_stacker, int):
            allocation_stacker = [allocation_stacker]
        if self.stacker_id not in allocation_stacker:
            allocation_stacker.append(self.stacker_id)
            settings.set("simulation/allocation_stacker", allocation_stacker)
        
        self.stacker.pallet_list = [1, 2, 3]
        settings.set_int_array(f"simulation/stacker_{self.stacker_id}/pallet_list", self.stacker.pallet_list)
        self.stacker.is_full = len(self.stacker.pallet_list) >= NUM_OF_SLOT
        self.log(f"Stacker_{self.stacker_id} set as allocation stacker with pallets: {self.stacker.pallet_list}")

    def _set_stacker_as_return_stacker(self):
        return_stacker = settings.get("simulation/return_stacker") or []
        if isinstance(return_stacker, int):
            return_stacker = [return_stacker]
        if self.stacker_id not in return_stacker:
            return_stacker.append(self.stacker_id)
            settings.set_int_array("simulation/return_stacker", return_stacker)
        
        self.stacker.pallet_list = []
        settings.set_int_array(f"simulation/stacker_{self.stacker_id}/pallet_list", self.stacker.pallet_list)
        self.stacker.is_full = False
        self.log(f"Stacker_{self.stacker_id} set as return stacker with pallets: {self.stacker.pallet_list}")

    def update_stacker_info(self, target_stacker, pallet_id):
        if self.stacker.stacker_id != target_stacker:
            return
        
        # self.log(f"Updating Stacker_{self.stacker_id} for pallet_{pallet_id}")
        current_pallet_list = settings.get(f"simulation/stacker_{self.stacker.stacker_id}/pallet_list") or []
        if isinstance(current_pallet_list, int):
            current_pallet_list = [current_pallet_list]

        allocation_stacker = settings.get("simulation/allocation_stacker") or []
        if isinstance(allocation_stacker, int):
            allocation_stacker = [allocation_stacker]

        if self.stacker.stacker_id in allocation_stacker:
            if pallet_id in current_pallet_list:
                current_pallet_list.remove(pallet_id)
                self.stacker.pallet_list = current_pallet_list
                settings.set_int_array(f"simulation/stacker_{self.stacker.stacker_id}/pallet_list", self.stacker.pallet_list)
                self.stacker.is_full = len(self.stacker.pallet_list) >= NUM_OF_SLOT
                self.log(f"Removed pallet_{pallet_id} from allocation Stacker_{self.stacker_id}, new pallet list: {self.stacker.pallet_list}")
        else:
            if pallet_id not in current_pallet_list:
                current_pallet_list.append(pallet_id)
                self.stacker.pallet_list = current_pallet_list
                settings.set_int_array(f"simulation/stacker_{self.stacker.stacker_id}/pallet_list", self.stacker.pallet_list)
                self.stacker.is_full = len(self.stacker.pallet_list) >= NUM_OF_SLOT
                if self.stacker.is_full:
                    return_stacker = settings.get("simulation/return_stacker") or []
                    if isinstance(return_stacker, int):
                        return_stacker = [return_stacker]
                    if self.stacker.stacker_id in return_stacker:
                        return_stacker.remove(self.stacker.stacker_id)
                        settings.set_int_array("simulation/return_stacker", return_stacker)
                self.log(f"Added pallet_{pallet_id} to return Stacker_{self.stacker_id}, new pallet list: {self.stacker.pallet_list}")
                self._send_event_to_order_processor(EVT_RETRIEVE_PALLET)
    
    def _send_event_to_order_processor(self, event_name):
        event_dispatcher.dispatch_event(
            event_name=str(event_name),
            payload={ }
        )    

    def _return_payload_of_event(self, event):
        payload = event.payload
        target_stacker = payload.get("stacker_id")
        pallet_id = payload.get("pallet_id")

        if self.stacker.stacker_id == target_stacker:
            self.log(f"Received event {event.event_name}, payload: {event.payload}")
            self.update_stacker_info(target_stacker, pallet_id)
            
        if target_stacker is None or pallet_id is None:
            # self.log(f"Error: Invalid payload for {event.event_name}, stacker_id: {target_stacker}, pallet_id: {pallet_id}")
            return

    def _get_event_from_dispatcher(self, event_name, callback_func):
        observer = event_dispatcher.observe_event(
            event_name=event_name,
            on_event=callback_func,
            order=0,
        )
        return observer

    def log(self, message: str):
        print(f"{simulation_time(self)} [Stacker] Stacker_{self.stacker_id}: {message}")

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