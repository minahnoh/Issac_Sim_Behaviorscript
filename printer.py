from omni.kit.scripting import BehaviorScript
import omni.kit.app
from config import *
from logger import get_logger, set_sim_time  

logger = get_logger()
_event_bus = omni.kit.app.get_app().get_event_stream()

class Printer(BehaviorScript):
    def on_init(self):
        self.id_order = 1
        self.id_printer = PRINTER_IDS.get(self.prim_path, -1)
        self.busy = False
        self.current_pallet = None
        logger.info(f"[PRINTER:{self.id_printer}][ORDER:{self.id_order}] 초기화 {self.prim_path}")
        _event_bus.subscribe_to_pop(self.on_event)

    def on_update(self, current_time: float, delta_time: float):
        set_sim_time(current_time)

    def on_event(self, event_name, payload=None):
        if event_name == EVT_PRINTER_START_JOB and payload["printer"] == self.prim_path:
            self.start_job(payload["pallet"])

        elif event_name == EVT_PRINTER_REQ_STATE and payload["printer"] == self.prim_path:
            _event_bus.push(EVT_PRINTER_STATE, {
                "printer": self.prim_path,
                "free": not self.busy,
                "requester": payload["requester"],
            })

    def start_job(self, pallet):
        if self.busy:
            logger.info(f"[PRINTER:{self.id_printer}] 이미 작업 중")
            return
        self.busy = True
        self.current_pallet = pallet
        logger.info(f"[PRINTER:{self.id_printer}] {pallet} 작업 시작 → load → build → unload")
        omni.kit.app.get_app().schedule(self.finish_job, PRINTER_JOB_DURATION)

    def finish_job(self):
        logger.info(f"[PRINTER:{self.id_printer}] {self.current_pallet} 작업 완료")
        pallet = self.current_pallet
        self.busy = False
        self.current_pallet = None
        _event_bus.push(EVT_PRINTER_DONE, {"printer": self.prim_path, "pallet": pallet})