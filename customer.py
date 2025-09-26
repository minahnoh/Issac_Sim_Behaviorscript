from omni.kit.scripting import BehaviorScript
import carb.eventdispatcher
import omni.kit.app
from pxr import Sdf
import carb.settings
import time
from isaacsim.replicator.behavior.global_variables import EXPOSED_ATTR_NS
from isaacsim.replicator.behavior.utils.behavior_utils import (
    create_exposed_variables,
    get_exposed_variable,
)

_event_dispatcher = carb.eventdispatcher.get_eventdispatcher_interface()
settings = carb.settings.get_settings()

class Customer(BehaviorScript):
    """Represents a customer who generates orders in the simulation."""

    BEHAVIOR_NS = "CustomerBehavior"

    VARIABLES_TO_EXPOSE = [
        {"attr_name": "customerId", "attr_type": Sdf.ValueTypeNames.Int, "default_value": 1},
    ]

    def on_init(self):
        self._stage = omni.usd.get_context().get_stage()
        self.customer_id = self._get_exposed_int("customerId", 1)
        create_exposed_variables(self.prim, EXPOSED_ATTR_NS, self.BEHAVIOR_NS, self.VARIABLES_TO_EXPOSE)
        omni.kit.window.property.get_window().request_rebuild()
        self._log("Initialized Customer Behavior Script")

    def on_play(self):
        if not hasattr(self, '_start_time'):
            self._start_time = time.time()
            self._total_paused_time = 0.0
            print("===========================================================")
            print("Simulation started")
            self._log(f"Customer_0{self.customer_id} Made an Order")
            self._send_order_event()
        else:
            if hasattr(self, '_pause_start') and self._pause_start is not None:
                pause_duration = time.time() - self._pause_start
                self._total_paused_time += pause_duration
                self._pause_start = None
                self._log("Simulation resumed")

    def on_pause(self):
        self._pause_start = time.time()
        self._log("Simulation paused")

    def on_stop(self):
        self._log("Simulation stopped")
        if hasattr(self, '_start_time'):
            del self._start_time
        if hasattr(self, '_total_paused_time'):
            del self._total_paused_time
        if hasattr(self, '_pause_start'):
            del self._pause_start
        # customer_id 리셋 (Stop 시 초기화)
        settings.set("customer_id", 0)

    def on_destroy(self):
        self._log("Customer Behavior Script Is Destroyed")

    def _get_exposed_int(self, key: str, default: int = 0):
        full = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:{key}"
        v = get_exposed_variable(self.prim, full)
        return int(v) if v is not None else default

    def _elapsed(self):
        if not hasattr(self, '_start_time'):
            return "[00:00:00]"
        total_paused_time = getattr(self, '_total_paused_time', 0.0)
        pause_start = getattr(self, '_pause_start', None)
        current_time = time.time()
        if pause_start is not None:
            total_paused_time += current_time - pause_start
        elapsed = current_time - self._start_time - total_paused_time
        sec = int(elapsed)
        h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
        return f"[{h:02d}:{m:02d}:{s:02d}]"

    def _log(self, msg):
        print(f"{self._elapsed()} [CUSTOMER] {msg}")


    def _send_order_event(self):
        customer_id = settings.get("customer_id")
        if customer_id is None:
            customer_id = 0  # Stop 시 0으로 리셋되므로 1부터 시작
        else:
            customer_id = int(customer_id)
        customer_id += 1
        settings.set("customer_id", customer_id)
        customer_name = f"Customer_{customer_id:02d}"
        self._log(f"Dispatched order event for {customer_name} (ID: {customer_id})")
        _event_dispatcher.dispatch_event(
            event_name="EVT_CUSTOMER_CREATED_ORDER",
            payload={
                "priority": 0,
                "customer": str(self.prim_path),
                "customer_id": customer_id,
                "customer_name": customer_name,
                "item_count": 150
            }
        )
