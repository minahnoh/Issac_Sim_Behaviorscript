from omni.kit.scripting import BehaviorScript
import carb.eventdispatcher
import omni.kit.app
from pxr import Sdf
import time
import carb.settings
from isaacsim.replicator.behavior.global_variables import EXPOSED_ATTR_NS
from isaacsim.replicator.behavior.utils.behavior_utils import (
    create_exposed_variables,
    get_exposed_variable,
)

settings = carb.settings.get_settings()
event_dispatcher = carb.eventdispatcher.get_eventdispatcher_interface()

ITEM_PER_ORDER = 150
EVT_CUSTOMER_CREATED_ORDER = "EVT_CUSTOMER_CREATED_ORDER"
EVT_CUSTOMER_RESET = "EVT_CUSTOMER_RESET"


class Order:
    def __init__(self, customer_id, order_id: int):
        self.customer_id = customer_id
        self.order_id = order_id
        self.num_item = ITEM_PER_ORDER


class Customer(BehaviorScript):
    BEHAVIOR_NS = "CustomerBehavior"
    
    VARIABLES_TO_EXPOSE = [
        {"attr_name": "customerId", "attr_type": Sdf.ValueTypeNames.Int, "default_value": 1},
    ]
    
    def on_init(self):
        self._stage = omni.usd.get_context().get_stage()
        self.customer_id = self._retrieve_exposed_value("customerId", default=1)
        self.order_counter = 0
        self._total_paused_time = 0.0
        self._pause_start = None
        self._last_order_time = None
        create_exposed_variables(self.prim, EXPOSED_ATTR_NS, self.BEHAVIOR_NS, self.VARIABLES_TO_EXPOSE)
        # self._log(f"Initialized Customer_{self.customer_id}")
    
    def on_play(self):
        if not hasattr(self, '_start_time'):
            self._start_time = time.time()
            self._total_paused_time = 0.0
            self._last_order_time = self._start_time
        print("==========================================================================================")
        print("Simulation started")
        print("")
        self._create_order()
    
    def on_pause(self):
        self._pause_start = time.time()
        self.order_counter = 0
        self.customer_id = 1
        settings.set("customer_id", 1)
        self._start_time = time.time()
        self._total_paused_time = 0.0
        self._last_order_time = self._start_time
        full_path = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:customerId"
        self.prim.CreateAttribute(full_path, Sdf.ValueTypeNames.Int).Set(1)
        try:
            count = event_dispatcher.dispatch_event(
                event_name=EVT_CUSTOMER_RESET,
                payload={"customer_id": self.customer_id, "action": "reset"}
            )
            # self._log(f"Customer_{self.customer_id} simulation paused and reset: customer_id={self.customer_id}, order_counter={self.order_counter}, called {count} observers")
        except Exception as e:
            self._log(f"Customer_{self.customer_id} failed to send reset event: {str(e)}")
            raise
    
    def on_stop(self):
        # self._log(f"Customer_{self.customer_id} simulation stopped")
        if hasattr(self, '_start_time'):
            del self._start_time
        if hasattr(self, '_total_paused_time'):
            del self._total_paused_time
        if hasattr(self, '_pause_start'):
            del self._pause_start
        settings.set("customer_id", 0)
        self.on_init()
    
    def on_destroy(self):
        try:
            self._log(f"Customer_{self.customer_id} behavior script destroyed")
        except AttributeError:
            print("[CUSTOMER] Destroyed without customer_id")
    
    def _on_update(self, event):
        order_interval = settings.get("/app/customer/order_interval") or 10.0
        current_time = time.time()
        if (current_time - self._last_order_time) >= order_interval:
            self._create_order()
            self._last_order_time = current_time
            self._log(f"Customer_{self.customer_id}: Periodic order created")
    
    def _get_next_customer(self) -> int:
        next_id = int(self.customer_id) + 1
        self.customer_id = f"{next_id:02d}"
        settings.set("customer_id", next_id)
        self.prim.CreateAttribute(f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:customerId", Sdf.ValueTypeNames.Int).Set(next_id)
        self._log(f"Generated next customer ID: {next_id}")
        return next_id
    
    def _create_order(self) -> Order:
        self.order_counter += 1
        order_id = f"{self.order_counter:02d}"
        order = Order(self.customer_id, order_id)
        self._log(f"Customer_{self.customer_id}: Created Order_{order_id}")
        self._check_items_for_order(order)
        return order
    
    def _check_items_for_order(self, order) -> int:
        self.item_count = order.num_item
        self._log(f"Customer_{order.customer_id}: Order_{order.order_id}: Checked {self.item_count} items")
        self.send_order_to_order_processor(order)
        return self.item_count
    
    def send_order_to_order_processor(self, order):
        self._log(f"Send Order_{order.order_id} (Customer_{order.customer_id}, {order.num_item} items) to order processor")
        send_event_to_dispatcher(EVT_CUSTOMER_CREATED_ORDER, order)
    
    def _retrieve_exposed_value(self, key, default: int = 0) -> str:
        full_path = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:{key}"
        value = get_exposed_variable(self.prim, full_path)
        customer_id = int(value) if value is not None else default
        return f"{customer_id:02d}"
    
    def _log(self, message: str):
        print(f"{self._simulation_time()} [CUSTOMER] {message}")
    
    def _simulation_time(self) -> str:
        start_time = getattr(self, '_start_time', time.time())
        total_paused_time = getattr(self, '_total_paused_time', 0.0)
        pause_start = getattr(self, '_pause_start', None)
        current_time = time.time()
        if pause_start is not None:
            total_paused_time += current_time - pause_start
            self._total_paused_time = total_paused_time
        elapsed = current_time - start_time - total_paused_time
        sec = int(elapsed)
        h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
        return f"[{h:02d}:{m:02d}:{s:02d}]"


# global function

# send event to dispatcher
def send_event_to_dispatcher(event_name, payload):
    event_dispatcher.dispatch_event(
        event_name=str(event_name),
        payload={
            "customer_id": payload.customer_id,
            "order_id": payload.order_id,
            "item_count": payload.num_item
        }
    )