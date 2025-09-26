from omni.kit.scripting import BehaviorScript
import carb.eventdispatcher
import time
import carb.settings

# Global singletons:
# - event_dispatcher: Omniverse's central event bus (IEventDispatcher) used to publish/subscribe named events.
# - dms: Carbonite settings database (ISettings) used here as a lightweight shared KV store between behaviors.
event_dispatcher = carb.eventdispatcher.get_eventdispatcher_interface()
dms = carb.settings.get_settings()

# ---------------------------
# Event names this behavior OBSERVES (subscribes to)
# ---------------------------
EVT_ASK_PALLET_ASSIGNMENT = "EVT_ASK_PALLET_ASSIGNMENT"  # someone asks the scheduler to assign a pallet for a job
EVT_ASSIGN_PRINTER = "EVT_ASSIGN_PRINTER"                # AGV (or controller) requests a printer assignment
EVT_PRINTER_IS_FINISHED = "EVT_PRINTER_IS_FINISHED"      # printer signals its job is done
EVT_STACKER_ASSIGNMENT = "EVT_STACKER_ASSIGNMENT"        # request to choose a stacker for return/drop

# ---------------------------
# Event names this behavior EMITS (publishes)
# ---------------------------
EVT_ASSIGN_PALLET_TO_AGV = "EVT_ASSIGN_PALLET_TO_AGV"          # tell an AGV which pallet/job to pick and from where
EVT_LET_AGV_MOVE_TO_PRINTER = "EVT_LET_AGV_MOVE_TO_PRINTER"    # instruct AGV to move to a specific printer
EVT_LET_AGV_MOVE_TO_STACKER = "EVT_LET_AGV_MOVE_TO_STACKER"    # instruct AGV to move to a specific stacker

# Static resource counts (could be exposed variables or settings in a larger system)
NUM_PALLET = 3
NUM_STACKER = 2
NUM_PRINTER = 2
NUM_AGV = 1

# Optional availability signal events (not used directly in this class)
EVT_AVAILABLE_PALLET = "EVT_AVAILABLE_PALLET"
EVT_AVAILABLE_AGV = "EVT_AVAILABLE_AGV"


class ResourceAssigner(BehaviorScript):
    """
    Central dispatcher that:
      - listens to high-level requests (assign pallet/printer/stacker),
      - reads/writes availability state in the settings DB (dms),
      - emits control events guiding AGV movement and resource selection.

    """
    BEHAVIOR_NS = "ResourceAssignerBehavior"

    def on_init(self):
        # Set up internal state and register event observers.
        self._log("ResourceAssigner initialized")
        self._total_paused_time = 0.0
        self._pause_start = None

        # Local mirrors (lists) are not strictly required because we persist availability in dms,
        # but they can be useful if you want to cache or debug.
        self.available_pallet_list = []
        self.pallet_list_in_stacker = []
        self.assigned_pallet_list = []
        self.available_printer_list = []
        self.agv_job_queue = []  # jobs waiting for an AGV when none is currently free

        # ---------------------------
        # Initialize availability in the settings DB (dms)
        # Use a simple path convention: "simulation/<resource>/<id>" -> value
        # ---------------------------
        for i in range(1, NUM_PALLET + 1):
            # Mark pallet i as available: /simulation/available_pallet_list/1 -> 1, etc.
            dms.set(f"simulation/available_pallet_list/{i}", i)

        for i in range(1, NUM_AGV + 1):
            # Mark AGV i as available
            dms.set(f"simulation/available_agv/{i}", i)

        for i in range(1, NUM_STACKER + 1):
            # For each stacker, keep a list of pallet ids currently stored there
            dms.set_int_array(f"simulation/stacker_{i}/pallet_list", [])
        # NOTE: printer/return stacks commented out here. Make sure they exist before being used elsewhere.
        # dms.set_int_array("simulation/available_printer_list", [1, 2])
        # dms.set_int_array("simulation/completed_printer_list", [])
        # dms.set_int_array("simulation/return_stacker", [1, 2])

        # ---------------------------
        # Subscribe to events and route them to a single handler
        # Each call returns an ObserverGuard (has reset() to unsubscribe)
        # ---------------------------
        self.pallet_assigner = get_event_payload_from_dispatcher(EVT_ASK_PALLET_ASSIGNMENT, self.return_payload_of_event)
        self.printer_assigner = get_event_payload_from_dispatcher(EVT_ASSIGN_PRINTER, self.return_payload_of_event)
        self.agv_assigner = get_event_payload_from_dispatcher(EVT_PRINTER_IS_FINISHED, self.return_payload_of_event)
        self.stacker_assigner = get_event_payload_from_dispatcher(EVT_STACKER_ASSIGNMENT, self.return_payload_of_event)

    def on_play(self):
        # Start (or resume) the wall-clock timer used in logging.
        if not hasattr(self, '_start_time'):
            self._start_time = time.time()
            self._total_paused_time = 0.0
        self._log("ResourceAssigner started processing events")

    def on_update(self):
        """
        Called every frame while the timeline is playing.
        Typical place to:
          - poll availability from dms,
          - drain queues,
          - issue assignments if resources freed up.
        """
        print("sssssss")

        # Try to acquire any available AGV from the settings DB.
        # IMPORTANT: If none is found, 'agv' must be defined as False to avoid UnboundLocalError.
        for i in range(NUM_AGV):
            available_agv = dms.get(f"simulation/available_agv/{i+1}")
            if available_agv is not None:
                # Consume the availability token so others won't grab the same AGV.
                dms.destroy_item(f"simulation/available_agv/{i+1}")
                agv = True
                break
        # BUG NOTE: if loop finds no AGV, 'agv' is undefined here. Initialize agv=False before the loop.

        # If an AGV became free and there are pending jobs, schedule them.
        if agv and (self.agv_job_queue is not None):
            # BUG NOTE: This is a method reference; it is never called.
            # Probably intended: pop a job and call self.assign_pallet_to_agv(job_id, assigned_pallet)
            self.assign_pallet_to_agv
        # elif len(self.agv_job_queue) == 0
        # (Left as-is; consider handling 'no queued jobs' branch explicitly.)

    def on_pause(self):
        # Remember when pause started so we can subtract pause duration from elapsed time.
        self._pause_start = time.time()
        # self._log("ResourceAssigner paused")

    def on_stop(self):
        """
        Called when the timeline stops. Clean up memory and settings keys so a fresh play
        starts with a consistent state.
        """
        # self._log("ResourceAssigner stopped")

        # Reset local mirrors/queues
        self.available_pallet_list.clear()
        self.available_printer_list = []
        self.agv_job_queue.clear()

        # Drop timing attributes
        if hasattr(self, '_start_time'):
            del self._start_time
        if hasattr(self, '_total_paused_time'):
            del self._total_paused_time
        if hasattr(self, '_pause_start'):
            del self._pause_start

        # Clean up keys in the settings DB (defensive: wrap in try/except)
        try:
            for i in range(1, NUM_PALLET + 1):
                dms.destroy_item(f"simulation/available_pallet_list/{i}")
            for i in range(1, NUM_STACKER + 1):
                dms.set_int_array(f"simulation/stacker_{i}/pallet_list", [])
            # dms.set_int_array("simulation/available_printer_list", [])
            dms.set_int_array("simulation/completed_printer_list", [])
            dms.set_int_array("simulation/return_stacker", [])
        except Exception as e:
            self._log(f"Error during dms cleanup: {str(e)}")

        # Reinitialize subscriptions and state for next run
        self.on_init()

    def on_destroy(self):
        """
        Called when the behavior is removed from the prim or the app is closing.
        Unsubscribe from all event observers to avoid dangling callbacks.
        """
        if hasattr(self, 'pallet_assigner') and self.pallet_assigner:
            self.pallet_assigner.reset()
        if hasattr(self, 'printer_assigner') and self.printer_assigner:
            self.printer_assigner.reset()
        if hasattr(self, 'agv_assigner') and self.agv_assigner:
            self.agv_assigner.reset()
        if hasattr(self, 'stacker_assigner') and self.stacker_assigner:
            self.stacker_assigner.reset()
        self._log("ResourceAssigner destroyed")

    # ---------------------------
    # Assignment routines
    # ---------------------------

    def assign_pallet_to_job(self, job_id):
        """
        Choose an available pallet for the given job and immediately try to hand it to an AGV.
        Availability is represented as keys under /simulation/available_pallet_list/<id> -> id.
        """
        for i in range(NUM_PALLET):
            available_pallet = dms.get(f"simulation/available_pallet_list/{i+1}")
            if available_pallet is not None:
                # Consume (remove) the pallet's availability key so it can't be double-assigned.
                dms.destroy_item(f"simulation/available_pallet_list/{i+1}")
                break
        else:
            self._log(f"Error: No available pallets for job_{job_id}")
            return

        assigned_pallet = available_pallet
        self._log(f"ResourceAssigner assigned job_{job_id} to pallet_{assigned_pallet}")

        # Attempt to assign an AGV for this pallet+job pair.
        self.assign_pallet_to_agv(job_id, assigned_pallet)

    def assign_pallet_to_agv(self, job_id, assigned_pallet):
        """
        Try to grab an available AGV for the given job+pallet.
        If none is available, enqueue the job for later.
        Then decide whether the source is a stacker or a completed printer,
        and emit EVT_ASSIGN_PALLET_TO_AGV with a payload describing the task.
        """
        available_agv = None

        # Search for any free AGV token and consume it.
        for i in range(NUM_AGV):
            available_agv = dms.get(f"simulation/available_agv/{i+1}")
            if available_agv is not None:
                dms.destroy_item(f"simulation/available_agv/{i+1}")
                break

        if available_agv is None:
            # No AGV right now -> queue and prefer smaller job id later.
            self.agv_job_queue.append(job_id)
            self.agv_job_queue.sort()  # priority to low job number
            self._log(f"job_{job_id} is delayed in agv_job_queue{self.agv_job_queue}")
            return

        # Figure out from where the pallet should be picked:
        # - If pallet is in some stacker list, source = stacker_id
        # - Else fall back to a printer that has completed (completed_printer_list acts as a FIFO)
        for i in range(NUM_STACKER):
            pallet_list_in_stacker = dms.get(f"simulation/stacker_{i+1}/pallet_list") or []
            if assigned_pallet in pallet_list_in_stacker:
                stacker_id = i + 1
                payload = {
                    "target": "stacker",
                    "job_id": job_id,
                    "pallet_id": assigned_pallet,
                    "stacker_id": stacker_id,
                    "assigned_agv": available_agv,
                }
                break
        else:
            # No stacker claims the pallet -> try completed printers.
            completed_printer = dms.get("simulation/completed_printer_list")
            if not completed_printer:
                self._log(f"Error: No completed printers for job_{job_id}")
                return
            # Pop the first completed printer id (FIFO)
            target_printer = completed_printer.pop(0)
            dms.set_int_array("simulation/completed_printer_list", completed_printer)

            payload = {
                "target": "printer",
                "job_id": job_id,
                "pallet_id": assigned_pallet,
                "printer_id": target_printer,
                "assigned_agv": available_agv,
            }

        self._log(f"pallet_{assigned_pallet} (job_{job_id}) is assigned to AGV_{available_agv}")
        # Notify the AGV (or its controller) what to do next
        send_event_to_dispatcher(EVT_ASSIGN_PALLET_TO_AGV, payload)

    def assign_pallet_to_printer(self, agv_id, pallet_id, processing_job):
        """
        Select an available printer for the pallet currently carried by the AGV and
        tell the AGV to move to that printer.
        """
        for i in range(1, NUM_PRINTER):
            # NOTE: This assumes a key layout /simulation/available_printer_list/<id> -> <id>.
            # If you use a *list* instead, prefer a single array key and pop from it.
            available_printer = dms.get(f"simulation/available_printer_list/{i}") or []
            if available_printer is not None:
                # Mark the slot as occupied (or toggle the token); semantics depend on your design.
                dms.set(f"simulation/available_printer_list/{i}", i)
                # self._log(f"[DEBUG] available printers for pallet_{pallet_id} (job_{processing_job} : printer_{available_printer})")
                break

        assigned_printer = available_printer
        self._log(f"pallet_{pallet_id}(job_{processing_job}) is assigned to printer_{assigned_printer}")

        # Instruct the AGV to head to that printer
        payload = {"agv_id": agv_id, "assigned_printer": assigned_printer}
        send_event_to_dispatcher(EVT_LET_AGV_MOVE_TO_PRINTER, payload)

    def assign_stacker_to_agv(self, agv_id, pallet_id, processing_job):
        """
        Choose a return stacker (e.g., after printing) and instruct the AGV to move there.
        Uses /simulation/return_stacker as an int array of candidate stacker ids.
        """
        available_return_stacker = dms.get("simulation/return_stacker") or []
        if not available_return_stacker:
            self._log(f"Error: No available return stackers for pallet_{pallet_id}")
            return

        return_stacker = available_return_stacker[0]  # Simple choice policy: take the first one.

        payload = {
            "agv_id": agv_id,
            "pallet": pallet_id,
            "job": processing_job,
            "target_stacker": return_stacker,
        }
        send_event_to_dispatcher(EVT_LET_AGV_MOVE_TO_STACKER, payload)

    # ---------------------------
    # Event dispatch entrypoint
    # ---------------------------

    def return_payload_of_event(self, event):
        """
        Single handler for all observed events.
        Inspects event.event_name and routes to the appropriate assignment method.
        """
        event_name = event.event_name
        payload = event.payload

        if event_name == EVT_ASK_PALLET_ASSIGNMENT:
            job_id = payload.get("job_id")
            self.assign_pallet_to_job(job_id)

        elif event_name == EVT_ASSIGN_PRINTER:
            agv_id = payload.get("agv_id")
            pallet_id = payload.get("has_pallet")
            processing_job = payload.get("processing_job")
            self.assign_pallet_to_printer(agv_id, pallet_id, processing_job)

        elif event_name == EVT_PRINTER_IS_FINISHED:
            # When the printer finishes, we need to send an AGV to pick the pallet.
            pallet = payload.get("pallet")
            processing_job = payload.get("processing_job")
            self.assign_pallet_to_agv(processing_job, pallet)

        elif event_name == EVT_STACKER_ASSIGNMENT:
            agv_id = payload.get("agv_id")
            pallet_id = payload.get("has_pallet")
            processing_job = payload.get("processing_job")
            self.assign_stacker_to_agv(agv_id, pallet_id, processing_job)

    # ---------------------------
    # Logging helpers
    # ---------------------------

    def _log(self, msg):
        # Prefix log lines with an elapsed [HH:MM:SS] wall-clock marker.
        print(f"{self.elapsed()} [RESOURCE_ASSIGNER] {msg}")

    def elapsed(self):
        """
        Compute wall time since start excluding pause durations.
        This makes logs easier to read during play/pause cycles.
        """
        start_time = getattr(self, '_start_time', time.time())
        total_paused_time = getattr(self, '_total_paused_time', 0.0)
        pause_start = getattr(self, '_pause_start', None)
        current_time = time.time()

        # If we are currently paused, include that unfinished pause in the total (once).
        if pause_start is not None:
            total_paused_time += current_time - pause_start
            self._total_paused_time = total_paused_time
            self._pause_start = None  # prevent double-counting next call

        elapsed = current_time - start_time - total_paused_time
        sec = int(elapsed)
        h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
        return f"[{h:02d}:{m:02d}:{s:02d}]"


# ---------------------------
# Thin wrappers around event dispatcher API
# ---------------------------

def send_event_to_dispatcher(event_name, payload):
    """
    Publish a named event with a plain dict payload.
    Other behaviors subscribed to the same event_name will receive it.
    """
    event_dispatcher.dispatch_event(
        event_name=str(event_name),
        payload=payload
    )

def get_event_payload_from_dispatcher(event_name, callback_func):
    """
    Subscribe to a named event and call 'callback_func(event)' on each occurrence.
    Returns an ObserverGuard which must be reset() on destroy to unsubscribe.
    """
    observer = event_dispatcher.observe_event(
        event_name=event_name,
        on_event=callback_func,
        order=0,  # delivery priority (lower runs earlier)
    )
    return observer
