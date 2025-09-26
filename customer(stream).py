from omni.kit.scripting import BehaviorScript
import carb.events
import omni.kit.app
from pxr import Sdf
import time
import carb.settings
from isaacsim.replicator.behavior.global_variables import EXPOSED_ATTR_NS
from isaacsim.replicator.behavior.utils.behavior_utils import (
    create_exposed_variables,
    get_exposed_variable,
)

_cached_settings = carb.settings.get_settings()
_events_interface = carb.events.get_events_interface()

ITEM = 150
EVT_ORDER_CREATED = 1001
EVT_CUSTOMER_RESET = 1009

class Order:
    def __init__(self, order_id: int, customer_id: int, item_count: int = 0):
        self.order_id = order_id
        self.customer_id = customer_id
        self.item_count = item_count
        self._start_time = time.time()
        self._total_paused_time = 0.0
        self._pause_start = None
        self._event_stream = _events_interface.create_event_stream(name="OrderStream")
        self._log_message(f"Customer_0{self.customer_id}: Initialized Order_0{self.order_id}")
    
    def check_items_for_order(self) -> int:
        self.item_count = ITEM
        self._log_message(f"Customer_0{self.customer_id}: Order_0{self.order_id}: Checked {self.item_count} items")
        return self.item_count
    
    def send_order_event_to_order_processor(self):
        payload = {
            "customer_id": self.customer_id,
            "order_id": self.order_id,
            "item_count": self.item_count
        }
        try:
            self._event_stream.push(
                event_type=EVT_ORDER_CREATED,
                sender=self.customer_id,
                payload=payload
            )
            self._log_message(f"Customer_0{self.customer_id}: Successfully sent order event for Order_0{self.order_id} with {self.item_count} items")
            self._log_message(f"OrderStream event count after push: {self._event_stream.event_count}")
        except Exception as e:
            self._log_message(f"Customer_0{self.customer_id}: Failed to send order event for Order_0{self.order_id}: {str(e)}")
            raise
    
    def _format_elapsed_simulation_time(self) -> str:
        total_paused_time = getattr(self, '_total_paused_time', 0.0)
        pause_start = getattr(self, '_pause_start', None)
        current_time = time.time()
        if pause_start is not None:
            total_paused_time += current_time - pause_start
        elapsed = current_time - self._start_time - total_paused_time
        sec = int(elapsed)
        h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
        return f"[{h:02d}:{m:02d}:{s:02d}]"
    
    def _log_message(self, message: str):
        print(f"{self._format_elapsed_simulation_time()} [ORDER] {message}")

class Customer(BehaviorScript):
    BEHAVIOR_NS = "CustomerBehavior"
    
    VARIABLES_TO_EXPOSE = [
        {"attr_name": "customerId", "attr_type": Sdf.ValueTypeNames.Int, "default_value": 1},
    ]
    
    def on_init(self):
        self._stage = omni.usd.get_context().get_stage()
        self.customer_id = self._retrieve_exposed_customer_id(default=1)
        self.order_counter = 0
        self._start_time = time.time()
        self._total_paused_time = 0.0
        self._pause_start = None
        self._last_order_time = None
        self._update_subscription = None
        create_exposed_variables(self.prim, EXPOSED_ATTR_NS, self.BEHAVIOR_NS, self.VARIABLES_TO_EXPOSE)
        self._log_message(f"Initialized Customer_0{self.customer_id}")
    
    def on_play(self):
        if not hasattr(self, '_start_time'):
            self._start_time = time.time()
            self._total_paused_time = 0.0
            self._last_order_time = self._start_time
        print("========================================")
        print("Simulation started")
        self.create_order()
        self._log_message(f"Customer_0{self.customer_id} simulation started")
    
    def on_pause(self):
        self._pause_start = time.time()
        self.order_counter = 0
        self.customer_id = 1
        _cached_settings.set("customer_id", 1)
        self._start_time = time.time()
        self._total_paused_time = 0.0
        self._last_order_time = self._start_time
        if self._update_subscription:
            self._update_subscription = None
        full_path = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:customerId"
        self.prim.CreateAttribute(full_path, Sdf.ValueTypeNames.Int).Set(1)
        event_stream = _events_interface.create_event_stream(name="OrderStream")
        try:
            event_stream.push(
                event_type=EVT_CUSTOMER_RESET,
                sender=self.customer_id,
                payload={"customer_id": self.customer_id, "action": "reset"}
            )
            self._log_message(f"Customer_0{self.customer_id} simulation paused and reset: customer_id={self.customer_id}, order_counter={self.order_counter}")
        except Exception as e:
            self._log_message(f"Customer_0{self.customer_id} failed to send reset event: {str(e)}")
            raise
    
    def on_stop(self):
        if self._update_subscription:
            self._update_subscription = None
        self._log_message(f"Customer_0{self.customer_id} simulation stopped")
        if hasattr(self, '_start_time'):
            del self._start_time
        if hasattr(self, '_total_paused_time'):
            del self._total_paused_time
        if hasattr(self, '_pause_start'):
            del self._pause_start
        _cached_settings.set("customer_id", 0)
    
    def on_destroy(self):
        self._log_message(f"Customer_0{self.customer_id} behavior script destroyed")
    
    def _on_update(self, event):
        order_interval = _cached_settings.get("/app/customer/order_interval") or 10.0
        current_time = time.time()
        if (current_time - self._last_order_time) >= order_interval:
            self.create_order()
            self._last_order_time = current_time
            self._log_message(f"Customer_0{self.customer_id}: Periodic order created")
    
    def get_next_customer(self) -> int:
        next_id = self.customer_id + 1
        self.customer_id = next_id
        _cached_settings.set("customer_id", next_id)
        self.prim.CreateAttribute(f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:customerId", Sdf.ValueTypeNames.Int).Set(next_id)
        self._log_message(f"Generated next customer ID: {next_id}")
        return next_id
    
    def create_order(self) -> Order:
        self.order_counter += 1
        order_id = self.order_counter
        order = Order(order_id, self.customer_id)
        self._log_message(f"Customer_0{self.customer_id}: Created Order_0{order_id}")
        item_count = order.check_items_for_order()
        order.send_order_event_to_order_processor()
        return order
    
    def _retrieve_exposed_customer_id(self, default: int = 0) -> int:
        full_path = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:customerId"
        value = get_exposed_variable(self.prim, full_path)
        customer_id = int(value) if value is not None else default
        self._log_message(f"Retrieved customer ID: {customer_id}")
        return customer_id
    
    def _format_elapsed_simulation_time(self) -> str:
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
    
    def _log_message(self, message: str):
        print(f"{self._format_elapsed_simulation_time()} [CUSTOMER] {message}")