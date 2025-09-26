from omni.kit.scripting import BehaviorScript
import carb.eventdispatcher
import omni.kit.app
import carb.settings
import time
from pxr import Sdf
from typing import List

event_dispatcher = carb.eventdispatcher.get_eventdispatcher_interface()
settings = carb.settings.get_settings()

# Event to observe
EVT_CUSTOMER_CREATED_ORDER = "EVT_CUSTOMER_CREATED_ORDER"
EVT_RETRIEVE_PALLET ="EVT_RETRIEVE_PALLET"

# Event to send
EVT_ASK_PALLET_ASSIGNMENT = "EVT_ASK_PALLET_ASSIGNMENT"
JOB_POLICY = 50  # Items per job


class Job:
    def __init__(self, job_id: int, item_count: int, order_id: int):
        self.job_id = job_id
        self.item_count = item_count
        self.status = "pending"  # pending, assigned, completed
        self.order_id = order_id


class OrderProcessor(BehaviorScript):
    """Manages the processing of customer orders and job distribution in a simulation environment."""

    BEHAVIOR_NS = "OrderProcessorBehavior"
    
    def on_init(self):
        self._stage = omni.usd.get_context().get_stage()
        self.job_counter = 0
        self.job_list = []
        self._total_paused_time = 0.0
        self._pause_start = None
        self._current_job = None
        # Initialize observers
        self.order_observer = self.get_event_from_dispatcher(EVT_CUSTOMER_CREATED_ORDER, self._check_order_from_customer)
        self.pallet_observer = self.get_event_from_dispatcher(EVT_RETRIEVE_PALLET, self.job_completion)
        self.agv_observer = None  # Initialize as needed
        # self._log("Order Processor initialized")

    def on_play(self):
        if not hasattr(self, '_start_time'):
            self._start_time = time.time()
            self._total_paused_time = 0.0
        # self._log("Order Processor started processing events")

    def on_pause(self):
        self._pause_start = time.time()
        # self._log("Order Processor paused")

    def on_stop(self):
        self._log("Order Processor stopped")
        if hasattr(self, '_start_time'):
            del self._start_time
        if hasattr(self, '_total_paused_time'):
            del self._total_paused_time
        if hasattr(self, '_pause_start'):
            del self._pause_start
        settings.set("/simulation/global_job_id", 0)
        self.job_list = []
        self.job_counter = 0
        #self.on_init()  # 올바른 초기화 호출

    def on_destroy(self):
        if hasattr(self, 'order_observer') and self.order_observer:
            self.order_observer.reset()
        if hasattr(self, 'pallet_observer') and self.pallet_observer:
            self.pallet_observer.reset()
        if hasattr(self, 'agv_observer') and self.agv_observer:
            self.agv_observer.reset()
        self._log("Order Processor Behavior Script Is Destroyed")

    def _check_order_from_customer(self, event):
        order = event.payload if event else {}
        customer_id = order.get("customer_id", "unknown")
        order_id = order.get("order_id", "unknown")
        num_item = order.get("item_count", 0)
        self._log(f"Received Order_{order_id} (Customer_{customer_id}, {num_item} items)")
        self._create_jobs_for_order(order_id, num_item)

    def _create_jobs_for_order(self, order_id, item_count):
        """Split order into multiple jobs and create events."""
        job_count = (item_count + JOB_POLICY - 1) // JOB_POLICY
        self._log(f"Order_{order_id}: Creating {job_count} jobs for {item_count} items")
        for i in range(job_count):
            job_items = JOB_POLICY if i < job_count - 1 else item_count % JOB_POLICY or JOB_POLICY
            self.job_counter += 1
            self.job = Job(self.job_counter, job_items, order_id)
            self._log(f"Created Job_{self.job.job_id} with {self.job.item_count} items (Order_{order_id})")
            self.job_list.append({"job_id": self.job.job_id, "item_count": self.job.item_count})
            self.ask_pallet_assignment(self.job)

    def ask_pallet_assignment(self, job):
        self._send_event_to_dispatcher(EVT_ASK_PALLET_ASSIGNMENT, job)

    def job_completion(self, event):
        job_id = settings.get("simulation/completion_job")
        if self.job.job_id == job_id:
            self._log(f"Job_{self.job.job_id} for Order{self.job.order_id} is completed")

    def get_event_from_dispatcher(self, event_name, callback_func):
        observer = event_dispatcher.observe_event(
            event_name=event_name,
            on_event=callback_func,
            order=0,
        )
        return observer

    def _send_event_to_dispatcher(self, event_name, payload):
        event_dispatcher.dispatch_event(
            event_name=str(event_name),
            payload={
                "job_id": payload.job_id,
                "item_count": payload.item_count,
                "job_status": payload.status
            }
        )

    def simulation_time(self):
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

    def _log(self, msg):
        print(f"{self.simulation_time()} [ORDER_PROCESSOR] {msg}")