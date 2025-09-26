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

event_dispatcher = carb.eventdispatcher.get_eventdispatcher_interface()
settings = carb.settings.get_settings()

EVT_LET_PRINTER_WORK = "EVT_LET_PRINTER_WORK"
EVT_PRINTER_IS_FINISHED = "EVT_PRINTER_IS_FINISHED"
EVT_AGV_PICK_UP_PALLET = "EVT_AGV_PICK_UP_PALLET"

def simulation_time(obj) -> str:
    """Calculate simulation time in [HH:MM:SS] format, accounting for paused time."""
    start_time = getattr(obj, '_start_time', time.time())
    total_paused_time = getattr(obj, '_total_paused_time', 0.0)
    pause_start = getattr(self, '_pause_start', None)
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
    def __init__(self, printer_id, manager):
        self.printer_id = printer_id
        self.status = "idle" #idle, busy
        self.has_pallet = None
        self.processing_job = None
        self._manager = manager  # Reference to PrinterManager for time data

    def load(self, printer):
        """Load a pallet onto the printer, taking 2 seconds."""
        self._log(f"printer_{printer.printer_id}: loading...")
        printer.status = "busy"
        time.sleep(2)  # Simulate 5 seconds for loading
        return self.build(printer)

    def build(self, printer):
        """Build a job on the loaded pallet, taking 5 seconds."""
        self._log(f"printer_{printer.printer_id}: building...")
        time.sleep(5)  # Simulate 10 seconds for building
        self.unload(printer)

    def unload(self, printer):
        """Unload the pallet from the printer, taking 2 seconds."""
        time.sleep(2)  # Simulate 5 seconds for unloading
        self._log(f"printer_{printer.printer_id}: unloading...")
        
        # printer.has_pallet = None
        # printer.processing_job = None
        printer.status = "idle"
        self._log(f"Printer_{self.printer_id} finished pallet_{printer.has_pallet}(job_{printer.processing_job})")
        return True
    
    def _log(self, message: str):
        print(f"{simulation_time(self._manager)} [PRINTER] {message}")

class PrinterManager(BehaviorScript):
    BEHAVIOR_NS = "PrinterManagerBehavior"
    
    VARIABLES_TO_EXPOSE = [
        {"attr_name": "printer_id", "attr_type": Sdf.ValueTypeNames.Int, "default_value": 1}
    ]

    def on_init(self):
        full_path = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:printer_id"
        create_exposed_variables(self.prim, EXPOSED_ATTR_NS, self.BEHAVIOR_NS, self.VARIABLES_TO_EXPOSE)
        printer_id = get_exposed_variable(self.prim, full_path)
        self.printer = Printer(printer_id, self)
        settings.set(f"simulation/available_printer_list/{printer_id}", printer_id)
        self.completed_printer_list = []
        self.agv_observer1 = self.get_event_from_dispatcher(EVT_LET_PRINTER_WORK, self._return_payload_of_event)
        self.agv_observer2 = self.get_event_from_dispatcher(EVT_AGV_PICK_UP_PALLET, self._return_payload_of_event)

        self._total_paused_time = 0.0
        self._pause_start = None
        self._log("[DEBUG] printer script is initialized")
    
    def on_play(self):
        if not hasattr(self, '_start_time'):
            self._start_time = time.time()
            self._total_paused_time = 0.0
        self._log(f"Printer {self.printer.printer_id} simulation started")

    def on_pause(self):
        self._pause_start = time.time()
        self._log(f"Printer {self.printer.printer_id} simulation paused")

    def on_stop(self):
        self._log(f"Printer {self.printer.printer_id} simulation stopped")
        if hasattr(self, '_start_time'):
            del self._start_time
        if hasattr(self, '_total_paused_time'):
            del self._total_paused_time
        if hasattr(self, '_pause_start'):
            del self._pause_start
        settings.set(f"simulation/available_printer_list/{self.printer.printer_id}", self.printer.printer_id)
        self.on_init()
    
    def on_destroy(self):
        self.agv_observer1.reset()
        self.agv_observer2.reset()

    def operate_printer(self, printer, assigned_printer):
        if printer.has_pallet is not None:
            pallet_id = printer.has_pallet
            processing_job = printer.processing_job
            if printer.printer_id == assigned_printer:
                self._log(f"Printer_{printer.printer_id} starts to work pallet_{printer.has_pallet}(job_{printer.processing_job})")
                printer.load(printer)
                #completed_printer_list=settings.get("simulation/completed_printer_list")
                self.completed_printer_list.append(printer.printer_id)
                settings.set_int_array("simulation/completed_printer_list", self.completed_printer_list)
                self.send_event_to_resource_assigner(EVT_PRINTER_IS_FINISHED, printer.printer_id, pallet_id, printer.processing_job)
    
    def update_printer_info(self, printer):
        completed_printer_list = settings.get("simulation/completed_printer_list")
        if printer.printer_id in completed_printer_list:
            completed_printer_list.remove(printer.printer_id)
            settings.set_int_array("simulation/completed_printer_list", completed_printer_list)
        #settings.set_int_array(f"simulation/available_printer_list/{printer.printer_id}", printer.printer_id)

    def _return_payload_of_event(self, event):
        '''
        Return the payload of event that Printer Manager obeserves
        payload={
            "pallet": pallet_id,
            "processing_job": processing_job,
            "assigned_printer" : assigned_printer
            }
        '''

        payload = event.payload
        assigned_printer = payload.get("assigned_printer")
        if self.printer.printer_id == assigned_printer: 
            self.printer.has_pallet = payload.get("pallet")
            self.printer.processing_job = payload.get("processing_job")

        if event.event_name == EVT_LET_PRINTER_WORK:
            self._log("[DEBUG] receive EVT_LET_PRINTER_WORK")
            self.operate_printer(self.printer, assigned_printer)
        elif event.event_name == EVT_AGV_PICK_UP_PALLET:
            self.update_printer_info(self.printer)

    def send_event_to_resource_assigner(self, event_name, printer_id, pallet_id, processing_job):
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
        observer = event_dispatcher.observe_event(
            event_name=event_name,
            on_event=callback_func,
            order=0,
        )
        return observer
    
    def _log(self, message: str):
        print(f"{simulation_time(self)} [PRINTER] {message}")
    
    

def retrieve_exposed_value(self, key) -> int:
    full_path = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:{key}"
    value = get_exposed_variable(self.prim, full_path)
    return value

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
    
    
