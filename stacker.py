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

# Global singletons:
# - event_dispatcher: central bus for named events (publish/subscribe)
# - dms: Carbonite settings DB used here as a shared KV store among behaviors
event_dispatcher = carb.eventdispatcher.get_eventdispatcher_interface()
dms = carb.settings.get_settings()

# Logical capacity per stacker (number of slots)
NUM_OF_SLOT = 3

# ---------------------------
# Events this behavior EMITS
# ---------------------------
EVT_RETRIEVE_PALLET = "EVT_RETRIEVE_PALLET"  # notify upstream order logic that a pallet is available to retrieve

# ---------------------------
# Events this behavior OBSERVES
# ---------------------------
EVT_AGV_PICK_UP_PALLET = "EVT_AGV_PICK_UP_PALLET"  # AGV picked a pallet from a stacker
EVT_AGV_DROP_PALLET   = "EVT_AGV_DROP_PALLET"      # AGV dropped a pallet at a stacker


class Stacker:
    """Lightweight data holder for a single stacker unit."""
    def __init__(self, stacker_id):
        self.stacker_id = stacker_id
        self.pallet_list = []  # list of pallet IDs stored in this stacker (ints)
        self.is_full = False   # convenience flag derived from pallet_list length


class StackerManager(BehaviorScript):
    """
    BehaviorScript that owns one Stacker instance and synchronizes its state with:
      - the global settings DB (dms) under /simulation/stacker_<id>/pallet_list
      - the allocation/return stacker pools
    It also reacts to AGV pick/drop events to remove/add pallet IDs.
    """
    BEHAVIOR_NS = "StackerManagerBehavior"

    # Expose 'stacker_id' on the prim to configure which stacker this manager controls
    VARIABLES_TO_EXPOSE = [
        {"attr_name": "stacker_id", "attr_type": Sdf.ValueTypeNames.Int, "default_value": 1},
    ]

    def on_init(self):
        """
        Initialize exposed attribute, create the Stacker, subscribe to events,
        and register this stacker in allocation/return pools.
        """
        self._stage = get_context().get_stage()

        # Ensure exposed variable exists and fetch its current value from the prim
        full_path = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:stacker_id"
        create_exposed_variables(self.prim, EXPOSED_ATTR_NS, self.BEHAVIOR_NS, self.VARIABLES_TO_EXPOSE)
        self.stacker_id = get_exposed_variable(self.prim, full_path)

        # Local model representing this stacker
        self.stacker = Stacker(self.stacker_id)

        # For formatted elapsed log timestamps
        self._total_paused_time = 0.0
        self._pause_start = None

        # Subscribe to AGV pick/drop events; keep ObserverGuard to reset() on destroy
        self.agv_observer1 = self._get_event_from_dispatcher(EVT_AGV_PICK_UP_PALLET, self._return_payload_of_event)
        self.agv_observer2 = self._get_event_from_dispatcher(EVT_AGV_DROP_PALLET, self._return_payload_of_event)

        # Register this stacker either as an allocation source (preloaded) or a return sink (empty)
        if self.stacker_id == 1:
            self._set_stacker_as_allocation_stacker()
        else:
            self._set_stacker_as_return_stacker()

        self.log(f"Initialized Stacker_{self.stacker_id}, prim valid: {self.prim.IsValid()}")
        # timeline = omni.timeline.get_timeline_interface()  # (not used yet)

    def on_play(self):
        """Start/resume elapsed timer and push current pallet list to dms."""
        if not hasattr(self, '_start_time'):
            self._start_time = time.time()
            self._total_paused_time = 0.0
        # Persist this stacker's current contents in dms (list or int array)
        dms.set(f"simulation/stacker_{self.stacker_id}/pallet_list", self.stacker.pallet_list)
        # timeline = omni.timeline.get_timeline_interface()

    def on_pause(self):
        """Capture pause start to exclude from elapsed time."""
        self._pause_start = time.time()

    def on_stop(self):
        """
        Tear down runtime state and remove this stacker list from dms,
        then re-init so next Play starts with clean subscriptions/state.
        NOTE: on_init() creates new observers; without resetting old ones here,
              repeated Play/Stop can lead to duplicate subscriptions.
        """
        self.log(f"Stacker_{self.stacker_id} simulation stopped")

        # Remove this stacker's list key from dms for a clean slate
        dms.destroy_item(f"simulation/stacker_{self.stacker_id}/pallet_list")

        # Drop timing fields
        if hasattr(self, '_start_time'):
            del self._start_time
        if hasattr(self, '_total_paused_time'):
            del self._total_paused_time
        if hasattr(self, '_pause_start'):
            del self._pause_start

        # WARNING: This immediately re-subscribes observers (on_init) without resetting existing ones.
        # Consider resetting observers here first to avoid duplicates on repeated Play/Stop.
        self.on_init()

    def on_destroy(self):
        """Unsubscribe from events to avoid dangling callbacks after removal."""
        self.agv_observer1.reset()
        self.agv_observer2.reset()
        self.log(f"Stacker_{self.stacker_id} behavior destroyed")

    # ---------------------------
    # Initialization helpers
    # ---------------------------

    def _set_stacker_as_allocation_stacker(self):
        """
        Mark this stacker as an 'allocation' source:
          - add its id to /simulation/allocation_stacker (list)
          - preload pallet slots (here: [1,2,3] as a demo)
        """
        allocation_stacker = dms.get("simulation/allocation_stacker") or []
        if isinstance(allocation_stacker, int):  # be tolerant if stored as a single int
            allocation_stacker = [allocation_stacker]
        if self.stacker_id not in allocation_stacker:
            allocation_stacker.append(self.stacker_id)
            dms.set("simulation/allocation_stacker", allocation_stacker)

        # Demo preload: three pallets available at stacker_1
        self.stacker.pallet_list = [1, 2, 3]
        dms.set_int_array(f"simulation/stacker_{self.stacker_id}/pallet_list", self.stacker.pallet_list)

        # Update capacity flag
        self.stacker.is_full = len(self.stacker.pallet_list) >= NUM_OF_SLOT
        self.log(f"Stacker_{self.stacker_id} set as allocation stacker with pallets: {self.stacker.pallet_list}")

    def _set_stacker_as_return_stacker(self):
        """
        Mark this stacker as a 'return' sink:
          - add its id to /simulation/return_stacker (int array)
          - start empty
        """
        return_stacker = dms.get("simulation/return_stacker") or []
        if isinstance(return_stacker, int):
            return_stacker = [return_stacker]
        if self.stacker_id not in return_stacker:
            return_stacker.append(self.stacker_id)
            dms.set_int_array("simulation/return_stacker", return_stacker)

        # Start with no pallets
        self.stacker.pallet_list = []
        dms.set_int_array(f"simulation/stacker_{self.stacker_id}/pallet_list", self.stacker.pallet_list)

        self.stacker.is_full = False
        self.log(f"Stacker_{self.stacker_id} set as return stacker with pallets: {self.stacker.pallet_list}")

    # ---------------------------
    # State updates in response to events
    # ---------------------------

    def update_stacker_info(self, target_stacker, pallet_id):
        """
        Adjust this stacker's pallet list when a pallet is picked up or dropped,
        depending on whether this is an allocation or return stacker.
        """
        # Ignore if event targets a different stacker
        if self.stacker.stacker_id != target_stacker:
            return

        # Read current contents from dms (be tolerant of int vs list)
        current_pallet_list = dms.get(f"simulation/stacker_{self.stacker.stacker_id}/pallet_list") or []
        if isinstance(current_pallet_list, int):
            current_pallet_list = [current_pallet_list]

        # Identify whether THIS stacker is in the allocation pool
        allocation_stacker = dms.get("simulation/allocation_stacker") or []
        if isinstance(allocation_stacker, int):
            allocation_stacker = [allocation_stacker]

        if self.stacker.stacker_id in allocation_stacker:
            # Allocation stacker: AGV picking up a pallet should REMOVE it from the list
            if pallet_id in current_pallet_list:
                current_pallet_list.remove(pallet_id)
                self.stacker.pallet_list = current_pallet_list
                dms.set_int_array(f"simulation/stacker_{self.stacker.stacker_id}/pallet_list", self.stacker.pallet_list)
                self.stacker.is_full = len(self.stacker.pallet_list) >= NUM_OF_SLOT
                self.log(
                    f"Removed pallet_{pallet_id} from allocation Stacker_{self.stacker_id}, "
                    f"new pallet list: {self.stacker.pallet_list}"
                )
        else:
            # Return stacker: AGV dropping a pallet should ADD it to the list
            if pallet_id not in current_pallet_list:
                current_pallet_list.append(pallet_id)
                self.stacker.pallet_list = current_pallet_list
                dms.set_int_array(f"simulation/stacker_{self.stacker.stacker_id}/pallet_list", self.stacker.pallet_list)
                self.stacker.is_full = len(self.stacker.pallet_list) >= NUM_OF_SLOT

                # If stacker becomes full, remove it from the return_stacker pool so it
                # won't be chosen as a target for returns until space frees up
                if self.stacker.is_full:
                    return_stacker = dms.get("simulation/return_stacker") or []
                    if isinstance(return_stacker, int):
                        return_stacker = [return_stacker]
                    if self.stacker.stacker_id in return_stacker:
                        return_stacker.remove(self.stacker.stacker_id)
                        dms.set_int_array("simulation/return_stacker", return_stacker)

                self.log(
                    f"Added pallet_{pallet_id} to return Stacker_{self.stacker_id}, "
                    f"new pallet list: {self.stacker.pallet_list}"
                )

                # Notify upstream logic that a pallet is now available to be retrieved
                self._send_event_to_order_processor(EVT_RETRIEVE_PALLET)

    # ---------------------------
    # Event helpers
    # ---------------------------

    def _send_event_to_order_processor(self, event_name):
        """Publish a simple signal to the order processor (payload is empty for now)."""
        event_dispatcher.dispatch_event(
            event_name=str(event_name),
            payload={}
        )

    def _return_payload_of_event(self, event):
        """
        Handle both AGV pick and drop events. Expected payload:
          {
            "stacker_id": <int>,   # target stacker's id
            "pallet_id":  <int>,   # pallet id involved
            ... (other fields ignored)
          }
        """
        payload = event.payload
        target_stacker = payload.get("stacker_id")
        pallet_id = payload.get("pallet_id")

        # If this event is aimed at our stacker, update its contents
        if self.stacker.stacker_id == target_stacker:
            self.log(f"Received event {event.event_name}, payload: {event.payload}")
            self.update_stacker_info(target_stacker, pallet_id)

        # Minimal validation (quiet return on missing fields)
        if target_stacker is None or pallet_id is None:
            # self.log(f"Error: Invalid payload for {event.event_name}, stacker_id: {target_stacker}, pallet_id: {pallet_id}")
            return

    def _get_event_from_dispatcher(self, event_name, callback_func):
        """Subscribe to a named event and return an ObserverGuard for later reset()."""
        observer = event_dispatcher.observe_event(
            event_name=event_name,
            on_event=callback_func,
            order=0,  # delivery order (lower = earlier)
        )
        return observer

    # ---------------------------
    # Logging
    # ---------------------------

    def log(self, message: str):
        """Uniform log format with elapsed clock and stacker id."""
        print(f"{simulation_time(self)} [Stacker] Stacker_{self.stacker_id}: {message}")


def simulation_time(obj) -> str:
    """
    Compute elapsed wall time since first on_play() while excluding paused durations.
    Returns a compact [HH:MM:SS] string for consistent log prefixes.
    """
    start_time = getattr(obj, '_start_time', time.time())
    total_paused_time = getattr(obj, '_total_paused_time', 0.0)
    pause_start = getattr(obj, '_pause_start', None)
    current_time = time.time()

    # If we are currently paused, include the partial pause interval once, then clear the marker
    if pause_start is not None:
        total_paused_time += current_time - pause_start
        obj._total_paused_time = total_paused_time
        obj._pause_start = None  # Prevent double-counting

    elapsed = current_time - start_time - total_paused_time
    sec = int(elapsed)
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return f"[{h:02d}:{m:02d}:{s:02d}]"
