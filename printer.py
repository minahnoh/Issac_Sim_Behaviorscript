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

# Global singletons
event_dispatcher = carb.eventdispatcher.get_eventdispatcher_interface()  # central named-event bus
dms = carb.settings.get_settings()  # Carbonite settings DB (used here as shared KV store)

# ---------------------------
# Event names used by Printer/Manager
# ---------------------------
EVT_LET_PRINTER_WORK = "EVT_LET_PRINTER_WORK"      # Controller tells printer to start working on a pallet
EVT_PRINTER_IS_FINISHED = "EVT_PRINTER_IS_FINISHED"  # Printer notifies when done
EVT_AGV_PICK_UP_PALLET = "EVT_AGV_PICK_UP_PALLET"  # AGV notifies pickup (or manager asks printer to release info)


def simulation_time(obj) -> str:
    """
    Calculate simulation time in [HH:MM:SS] format, accounting for paused time.

    NOTE: This first definition has a small bug: it references 'self' instead of 'obj'.
    Also, another simulation_time() is defined later that is correct and will override this one.
    Leaving as-is per your request (comments only), but you should delete this duplicate.
    """
    start_time = getattr(obj, '_start_time', time.time())
    total_paused_time = getattr(obj, '_total_paused_time', 0.0)
    pause_start = getattr(self, '_pause_start', None)  # BUG: should be 'obj', not 'self'
    current_time = time.time()
    if pause_start is not None:
        total_paused_time += current_time - pause_start
        obj._total_paused_time = total_paused_time
        obj._pause_start = None  # Prevent double-counting
    elapsed = current_time - start_time - total_paused_time
    sec = int(elapsed)
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return f"[{h:02d}:{m:02d}:{s:02d}]"


class Printer:
    """
    Lightweight logical printer model:
      - status: 'idle' or 'busy'
      - has_pallet: current pallet id (int or None)
      - processing_job: current job id (int or None)
    Uses blocking time.sleep() to emulate load/build/unload durations for demo purposes.
    """

    def __init__(self, printer_id, manager):
        self.printer_id = printer_id
        self.status = "idle"  # idle | busy
        self.has_pallet = None
        self.processing_job = None
        self._manager = manager  # back-reference so we can access manager's timing for logs

    def load(self, printer):
        """Simulate loading a pallet onto the printer (blocking sleep)."""
        self._log(f"printer_{printer.printer_id}: loading...")
        printer.status = "busy"
        time.sleep(2)  # emulate loading time (2s in this demo)
        return self.build(printer)

    def build(self, printer):
        """Simulate printing/build time (blocking sleep)."""
        self._log(f"printer_{printer.printer_id}: building...")
        time.sleep(5)  # emulate build time (5s in this demo)
        self.unload(printer)

    def unload(self, printer):
        """Simulate unloading (blocking sleep), mark printer idle, and report completion."""
        time.sleep(2)  # emulate unload time (2s in this demo)
        self._log(f"printer_{printer.printer_id}: unloading...")

        # If you want to clear pallet/job at this moment, uncomment the following lines:
        # printer.has_pallet = None
        # printer.processing_job = None
        printer.status = "idle"
        self._log(
            f"Printer_{self.printer_id} finished pallet_{printer.has_pallet}(job_{printer.processing_job})"
        )
        return True

    def _log(self, message: str):
        # Use manager's timing state to create consistent elapsed timestamps
        print(f"{simulation_time(self._manager)} [PRINTER] {message}")


class PrinterManager(BehaviorScript):
    """
    BehaviorScript that owns a single Printer instance and mediates events:
      - Exposes 'printer_id' on the prim.
      - Subscribes to EVT_LET_PRINTER_WORK and EVT_AGV_PICK_UP_PALLET.
      - Writes completion to dms and emits EVT_PRINTER_IS_FINISHED when done.
    """
    BEHAVIOR_NS = "PrinterManagerBehavior"

    # Expose an integer attribute 'printer_id' on the attached prim (BehaviorScript UI)
    VARIABLES_TO_EXPOSE = [
        {"attr_name": "printer_id", "attr_type": Sdf.ValueTypeNames.Int, "default_value": 1}
    ]

    def on_init(self):
        """
        Initialize exposed attributes, construct the Printer, register availability in dms,
        and subscribe to relevant events.
        """
        # Make sure exposed variable exists on the prim
        full_path = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:printer_id"
        create_exposed_variables(self.prim, EXPOSED_ATTR_NS, self.BEHAVIOR_NS, self.VARIABLES_TO_EXPOSE)
        printer_id = get_exposed_variable(self.prim, full_path)

        # Create and register this printer
        self.printer = Printer(printer_id, self)

        # Mark this printer as available in the settings DB (token per id)
        dms.set(f"simulation/available_printer_list/{printer_id}", printer_id)

        # Local cache of completed printers (mirrored to dms as an int array)
        self.completed_printer_list = []

        # Subscribe to events this manager cares about (store ObserverGuard so we can reset() on destroy)
        self.agv_observer1 = self.get_event_from_dispatcher(EVT_LET_PRINTER_WORK, self._return_payload_of_event)
        self.agv_observer2 = self.get_event_from_dispatcher(EVT_AGV_PICK_UP_PALLET, self._return_payload_of_event)

        # Timing state for pretty elapsed timestamps
        self._total_paused_time = 0.0
        self._pause_start = None
        self._log("[DEBUG] printer script is initialized")

    def on_play(self):
        """Start or resume timing for elapsed log stamps."""
        if not hasattr(self, '_start_time'):
            self._start_time = time.time()
            self._total_paused_time = 0.0
        self._log(f"Printer {self.printer.printer_id} simulation started")

    def on_pause(self):
        """Mark pause start so elapsed excludes paused duration."""
        self._pause_start = time.time()
        self._log(f"Printer {self.printer.printer_id} simulation paused")

    def on_stop(self):
        """
        Reset run-time fields and mark this printer available again in dms.
        Re-enter on_init() to restore observers/state for the next play.
        """
        self._log(f"Printer {self.printer.printer_id} simulation stopped")

        # Drop timing fields
        if hasattr(self, '_start_time'):
            del self._start_time
        if hasattr(self, '_total_paused_time'):
            del self._total_paused_time
        if hasattr(self, '_pause_start'):
            del self._pause_start

        # Put this printer back to 'available' for next run
        dms.set(f"simulation/available_printer_list/{self.printer.printer_id}", self.printer.printer_id)

        # Reinitialize (creates new observers and resets state)
        self.on_init()

    def on_destroy(self):
        """Unsubscribe event observers to avoid dangling callbacks after removal/shutdown."""
        self.agv_observer1.reset()
        self.agv_observer2.reset()

    def operate_printer(self, printer, assigned_printer):
        """
        If this printer has a pallet and it matches the assigned_printer id,
        run the load -> build -> unload sequence (blocking), then mark completion.
        """
        if printer.has_pallet is not None:
            pallet_id = printer.has_pallet
            processing_job = printer.processing_job

            # Only act if the controller assigned THIS printer id
            if printer.printer_id == assigned_printer:
                self._log(
                    f"Printer_{printer.printer_id} starts to work "
                    f"pallet_{printer.has_pallet}(job_{printer.processing_job})"
                )

                # Run the sequential process (blocking sleeps, demo-style)
                printer.load(printer)

                # Update completion list (local and dms). dms key is an int array.
                self.completed_printer_list.append(printer.printer_id)
                dms.set_int_array("simulation/completed_printer_list", self.completed_printer_list)

                # Notify the scheduler/resource assigner that printing is finished
                self.send_event_to_resource_assigner(
                    EVT_PRINTER_IS_FINISHED, printer.printer_id, pallet_id, printer.processing_job
                )

    def update_printer_info(self, printer):
        """
        When AGV picks up the pallet, remove this printer from the completed list in dms (if present).
        """
        completed_printer_list = dms.get("simulation/completed_printer_list")
        if completed_printer_list and printer.printer_id in completed_printer_list:
            completed_printer_list.remove(printer.printer_id)
            dms.set_int_array("simulation/completed_printer_list", completed_printer_list)
        # If you're managing availability as per-id tokens, you could also re-add availability here.

    def _return_payload_of_event(self, event):
        """
        Main event callback for both observed events.

        Expected payload schema:
          {
            "pallet": <pallet_id:int>,
            "processing_job": <job_id:int>,
            "assigned_printer": <printer_id:int>
          }
        """
        payload = event.payload
        assigned_printer = payload.get("assigned_printer")

        # If the assignment targets THIS printer, latch the pallet/job onto our printer instance.
        if self.printer.printer_id == assigned_printer:
            self.printer.has_pallet = payload.get("pallet")
            self.printer.processing_job = payload.get("processing_job")

        # Route by event name
        if event.event_name == EVT_LET_PRINTER_WORK:
            self._log("[DEBUG] receive EVT_LET_PRINTER_WORK")
            self.operate_printer(self.printer, assigned_printer)

        elif event.event_name == EVT_AGV_PICK_UP_PALLET:
            # AGV signals pickup; clear completion bookkeeping in dms
            self.update_printer_info(self.printer)

    def send_event_to_resource_assigner(self, event_name, printer_id, pallet_id, processing_job):
        """Publish completion (or other signals) to the scheduler with a structured payload."""
        self._log(f"Sending {event_name}: printer={printer_id}, pallet={pallet_id}, job={processing_job}")
        event_dispatcher.dispatch_event(
            event_name=str(event_name),
            payload={
                "printer": printer_id,
                "pallet": pallet_id,
                "processing_job": processing_job
            }
        )

    def get_event_from_dispatcher(self, event_name, callback_func):
        """Subscribe to a named event; returns an ObserverGuard used to unsubscribe later."""
        observer = event_dispatcher.observe_event(
            event_name=event_name,
            on_event=callback_func,
            order=0,  # lower = earlier delivery
        )
        return observer

    def _log(self, message: str):
        """Uniform log prefix with elapsed timestamp and PRINTER tag."""
        print(f"{simulation_time(self)} [PRINTER] {message}")


def retrieve_exposed_value(self, key) -> int:
    """
    Helper to fetch an exposed variable on this BehaviorScript's prim by key.
    Example: retrieve_exposed_value(self, "printer_id")
    """
    full_path = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:{key}"
    value = get_exposed_variable(self.prim, full_path)
    return value


def simulation_time(obj) -> str:
    """
    Calculate simulation time in [HH:MM:SS] format, accounting for paused time.

    NOTE: This second definition is CORRECT and overrides the earlier buggy one.
    Consider keeping only this function to avoid confusion.
    """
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
