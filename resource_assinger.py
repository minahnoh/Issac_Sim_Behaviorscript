from omni.kit.scripting import BehaviorScript
import carb.eventdispatcher
import time
import carb.settings

event_dispatcher = carb.eventdispatcher.get_eventdispatcher_interface()
settings = carb.settings.get_settings()

# Event to observe
EVT_ASK_PALLET_ASSIGNMENT = "EVT_ASK_PALLET_ASSIGNMENT"
EVT_ASSIGN_PRINTER = "EVT_ASSIGN_PRINTER"
EVT_PRINTER_IS_FINISHED = "EVT_PRINTER_IS_FINISHED"
EVT_STACKER_ASSIGNMENT = "EVT_STACKER_ASSIGNMENT"

# Event to send
EVT_ASSIGN_PALLET_TO_AGV = "EVT_ASSIGN_PALLET_TO_AGV"
EVT_LET_AGV_MOVE_TO_PRINTER = "EVT_LET_AGV_MOVE_TO_PRINTER"
EVT_LET_AGV_MOVE_TO_STACKER = "EVT_LET_AGV_MOVE_TO_STACKER"

NUM_PALLET = 3
NUM_STACKER = 2
NUM_PRINTER = 2
NUM_AGV = 1

EVT_AVAILABLE_PALLET = "EVT_AVAILABLE_PALLET"
EVT_AVAILABLE_AGV = "EVT_AVAILABLE_AGV"

class ResourceAssigner(BehaviorScript):
    BEHAVIOR_NS = "ResourceAssignerBehavior"

    def on_init(self):
        self._log("ResourceAssigner initialized")
        self._total_paused_time = 0.0
        self._pause_start = None
        self.available_pallet_list = []
        self.pallet_list_in_stacker = []
        self.assigned_pallet_list = []
        self.available_printer_list = []
        self.agv_job_queue = []
        # 초기화
        for i in range(1, NUM_PALLET + 1):
            settings.set(f"simulation/available_pallet_list/{i}", i)
        for i in range(1, NUM_AGV + 1):
            settings.set(f"simulation/available_agv/{i}", i)
        for i in range(1, NUM_STACKER + 1):
            settings.set_int_array(f"simulation/stacker_{i}/pallet_list", [])
        #settings.set_int_array("simulation/available_printer_list", [1, 2])
        #settings.set_int_array("simulation/completed_printer_list", [])
        #settings.set_int_array("simulation/return_stacker", [1, 2])
        self.pallet_assigner = get_event_payload_from_dispatcher(EVT_ASK_PALLET_ASSIGNMENT, self.return_payload_of_event)
        self.printer_assigner = get_event_payload_from_dispatcher(EVT_ASSIGN_PRINTER, self.return_payload_of_event)
        self.agv_assigner = get_event_payload_from_dispatcher(EVT_PRINTER_IS_FINISHED, self.return_payload_of_event)
        self.stacker_assigner = get_event_payload_from_dispatcher(EVT_STACKER_ASSIGNMENT, self.return_payload_of_event)

    def on_play(self):
        if not hasattr(self, '_start_time'):
            self._start_time = time.time()
            self._total_paused_time = 0.0
        self._log("ResourceAssigner started processing events")

    def on_update(self):
        print("sssssss")
        for i in range(NUM_AGV):
            available_agv = settings.get(f"simulation/available_agv/{i+1}")
            if available_agv is not None:
                settings.destroy_item(f"simulation/available_agv/{i+1}")
                agv=True
                break
        if agv and (self.agv_job_queue is not None):
            self.assign_pallet_to_agv
        # elif len(self.agv_job_queue) == 0

    def on_pause(self):
        self._pause_start = time.time()
        # self._log("ResourceAssigner paused")

    def on_stop(self):
        # self._log("ResourceAssigner stopped")
        self.available_pallet_list.clear()
        self.available_printer_list = []
        self.agv_job_queue.clear()
        if hasattr(self, '_start_time'):
            del self._start_time
        if hasattr(self, '_total_paused_time'):
            del self._total_paused_time
        if hasattr(self, '_pause_start'):
            del self._pause_start
        # 설정 초기화
        try:
            for i in range(1, NUM_PALLET + 1):
                settings.destroy_item(f"simulation/available_pallet_list/{i}")
            for i in range(1, NUM_STACKER + 1):
                settings.set_int_array(f"simulation/stacker_{i}/pallet_list", [])
            # settings.set_int_array("simulation/available_printer_list", [])
            settings.set_int_array("simulation/completed_printer_list", [])
            settings.set_int_array("simulation/return_stacker", [])
        except Exception as e:
            self._log(f"Error during settings cleanup: {str(e)}")
        self.on_init()

    def on_destroy(self):
        if hasattr(self, 'pallet_assigner') and self.pallet_assigner:
            self.pallet_assigner.reset()
        if hasattr(self, 'printer_assigner') and self.printer_assigner:
            self.printer_assigner.reset()
        if hasattr(self, 'agv_assigner') and self.agv_assigner:
            self.agv_assigner.reset()
        if hasattr(self, 'stacker_assigner') and self.stacker_assigner:
            self.stacker_assigner.reset()
        self._log("ResourceAssigner destroyed")

    def assign_pallet_to_job(self, job_id):
        for i in range(NUM_PALLET):
            available_pallet = settings.get(f"simulation/available_pallet_list/{i+1}")
            if available_pallet is not None:
                settings.destroy_item(f"simulation/available_pallet_list/{i+1}")
                break
        else:
            self._log(f"Error: No available pallets for job_{job_id}")
            return

        assigned_pallet = available_pallet
        self._log(f"ResourceAssigner assigned job_{job_id} to pallet_{assigned_pallet}")
        self.assign_pallet_to_agv(job_id, assigned_pallet)

    def assign_pallet_to_agv(self, job_id, assigned_pallet):
        available_agv = None
        for i in range(NUM_AGV):
            available_agv = settings.get(f"simulation/available_agv/{i+1}")
            if available_agv is not None:
                settings.destroy_item(f"simulation/available_agv/{i+1}")
                break
        if available_agv is None:
            self.agv_job_queue.append(job_id)
            self.agv_job_queue.sort() # priority to low job number
            self._log(f"job_{job_id} is delayed in agv_job_queue{self.agv_job_queue}")
            return

        for i in range(NUM_STACKER):
            pallet_list_in_stacker = settings.get(f"simulation/stacker_{i+1}/pallet_list") or []
            if assigned_pallet in pallet_list_in_stacker:
                stacker_id = i + 1
                payload = {
                    "target": "stacker",
                    "job_id": job_id,
                    "pallet_id": assigned_pallet,
                    "stacker_id": stacker_id,
                    "assigned_agv": available_agv
                }
                break
        else:
            completed_printer = settings.get("simulation/completed_printer_list")
            if not completed_printer:
                self._log(f"Error: No completed printers for job_{job_id}")
                return
            target_printer = completed_printer.pop(0)
            settings.set_int_array("simulation/completed_printer_list", completed_printer)
            payload = {
                "target": "printer",
                "job_id": job_id,
                "pallet_id": assigned_pallet,
                "printer_id": target_printer,
                "assigned_agv": available_agv
            }

        self._log(f"pallet_{assigned_pallet} (job_{job_id}) is assigned to AGV_{available_agv}")
        send_event_to_dispatcher(EVT_ASSIGN_PALLET_TO_AGV, payload)
 
    def assign_pallet_to_printer(self, agv_id, pallet_id, processing_job):
        for i in range(1, NUM_PRINTER):
            available_printer = settings.get(f"simulation/available_printer_list/{i}") or []
            if available_printer is not None:
                settings.set(f"simulation/available_printer_list/{i}",i)
                # self._log(f"[DEBUG] available printers for pallet_{pallet_id} (job_{processing_job} : printer_{available_printer})")
                break
                
        assigned_printer = available_printer
        self._log(f"pallet_{pallet_id}(job_{processing_job}) is assigned to printer_{assigned_printer}")
        payload = {"agv_id": agv_id, "assigned_printer": assigned_printer}
        send_event_to_dispatcher(EVT_LET_AGV_MOVE_TO_PRINTER, payload)

    def assign_stacker_to_agv(self, agv_id, pallet_id, processing_job):
        available_return_stacker = settings.get("simulation/return_stacker") or []
        if not available_return_stacker:
            self._log(f"Error: No available return stackers for pallet_{pallet_id}")
            return
        return_stacker = available_return_stacker[0]
        payload = {
            "agv_id": agv_id,
            "pallet": pallet_id,
            "job": processing_job,
            "target_stacker": return_stacker
        }
        send_event_to_dispatcher(EVT_LET_AGV_MOVE_TO_STACKER, payload)

    def return_payload_of_event(self, event):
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
            pallet = payload.get("pallet")
            processing_job = payload.get("processing_job")
            self.assign_pallet_to_agv(processing_job, pallet)
        elif event_name == EVT_STACKER_ASSIGNMENT:
            agv_id = payload.get("agv_id")
            pallet_id = payload.get("has_pallet")
            processing_job = payload.get("processing_job")
            self.assign_stacker_to_agv(agv_id, pallet_id, processing_job)

    def _log(self, msg):
        print(f"{self.elapsed()} [RESOURCE_ASSIGNER] {msg}")

    def elapsed(self):
        start_time = getattr(self, '_start_time', time.time())
        total_paused_time = getattr(self, '_total_paused_time', 0.0)
        pause_start = getattr(self, '_pause_start', None)
        current_time = time.time()
        if pause_start is not None:
            total_paused_time += current_time - pause_start
            self._total_paused_time = total_paused_time
            self._pause_start = None  # 중복 계산 방지
        elapsed = current_time - start_time - total_paused_time
        sec = int(elapsed)
        h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
        return f"[{h:02d}:{m:02d}:{s:02d}]"

def send_event_to_dispatcher(event_name, payload):
    event_dispatcher.dispatch_event(
        event_name=str(event_name),
        payload=payload
    )

def get_event_payload_from_dispatcher(event_name, callback_func):
    observer = event_dispatcher.observe_event(
        event_name=event_name,
        on_event=callback_func,
        order=0,
    )
    return observer