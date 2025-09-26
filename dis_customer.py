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

# Get the event dispatcher interface for sending and receiving events
dms = carb.settings.get_settings()  # DMS (Data Management System) for storing and retrieving simulation data
event_dispatcher = carb.eventdispatcher.get_eventdispatcher_interface()  # Interface for dispatching events

ITEM_PER_ORDER = 150  # Constant defining the number of items per order
EVT_CUSTOMER_CREATED_ORDER = "EVT_CUSTOMER_CREATED_ORDER"  # Event name for when a customer creates an order
EVT_CUSTOMER_RESET = "EVT_CUSTOMER_RESET"  # Event name for resetting the customer state


class Order:
    def __init__(self, customer_id, order_id: int):
        """Initialize an Order object.
        
        Args:
            customer_id: The ID of the customer placing the order.
            order_id: The unique ID for the order.
        """
        self.customer_id = customer_id  # Store customer ID
        self.order_id = order_id  # Store order ID
        self.num_item = ITEM_PER_ORDER  # Set the number of items to the constant value


class Customer(BehaviorScript):
    BEHAVIOR_NS = "CustomerBehavior"  # Namespace for the behavior attributes
    
    VARIABLES_TO_EXPOSE = [
        {"attr_name": "customerId", "attr_type": Sdf.ValueTypeNames.Int, "default_value": 1},
    ]  # List of variables to expose in the USD prim
    
    def on_init(self):
        """Initialize the Customer behavior script.
        
        Sets up the stage, customer ID, order counter, and time-related variables.
        Exposes variables for the prim.
        """
        self._stage = omni.usd.get_context().get_stage()  # Get the current USD stage
        self.customer_id = self._retrieve_exposed_value("customerId", default=1)  # Retrieve or set default customer ID
        self.order_counter = 0  # Initialize order counter to 0
        self._total_paused_time = 0.0  # Total time the simulation was paused
        self._pause_start = None  # Time when pause started
        self._last_order_time = None  # Time of the last order creation
        create_exposed_variables(self.prim, EXPOSED_ATTR_NS, self.BEHAVIOR_NS, self.VARIABLES_TO_EXPOSE)  # Expose variables to the prim
        # self._log(f"Initialized Customer_{self.customer_id}")  # Commented out log for initialization
    
    def on_play(self):
        """Handle the start of the simulation.
        
        Sets the start time if not already set, resets the last order time, prints simulation start message, and creates the first order.
        """
        if not hasattr(self, '_start_time'):
            self._start_time = time.time()  # Set simulation start time
            self._total_paused_time = 0.0  # Reset paused time
            self._last_order_time = self._start_time  # Set last order time to start time
        print("==========================================================================================")
        print("Simulation started")
        print("")
        self._create_order()  # Create the first order when simulation plays
    
    def on_pause(self):
        """Handle simulation pause.
        
        Records the pause start time, resets counters and IDs, updates DMS, and resets the prim attribute.
        Dispatches a reset event.
        """
        self._pause_start = time.time()  # Record pause start time
        self.order_counter = 0  # Reset order counter
        self.customer_id = 1  # Reset customer ID to 1
        dms.set("customer_id", 1)  # Update DMS with reset customer ID
        self._start_time = time.time()  # Reset start time
        self._total_paused_time = 0.0  # Reset paused time
        self._last_order_time = self._start_time  # Reset last order time
        full_path = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:customerId"
        self.prim.CreateAttribute(full_path, Sdf.ValueTypeNames.Int).Set(1)  # Reset exposed customer ID attribute
        try:
            count = event_dispatcher.dispatch_event(
                event_name=EVT_CUSTOMER_RESET,
                payload={"customer_id": self.customer_id, "action": "reset"}
            )  # Dispatch reset event and get observer count
            # self._log(f"Customer_{self.customer_id} simulation paused and reset: customer_id={self.customer_id}, order_counter={self.order_counter}, called {count} observers")  # Commented out detailed log
        except Exception as e:
            self._log(f"Customer_{self.customer_id} failed to send reset event: {str(e)}")  # Log error if event dispatch fails
            raise  # Re-raise the exception
    
    def on_stop(self):
        """Handle simulation stop.
        
        Logs the stop message, cleans up time variables, resets DMS customer ID, and calls on_init for reinitialization.
        """
        self._log(f"Customer_{self.customer_id} simulation stopped")  # Log stop message
        if hasattr(self, '_start_time'):
            del self._start_time  # Delete start time attribute
        if hasattr(self, '_total_paused_time'):
            del self._total_paused_time  # Delete paused time attribute
        if hasattr(self, '_pause_start'):
            del self._pause_start  # Delete pause start attribute
        dms.set("customer_id", 0)  # Reset DMS customer ID to 0
        self.on_init()  # Reinitialize the script
    
    def on_destroy(self):
        """Handle behavior destruction.
        
        Logs the destruction message, handling cases where customer_id might not be set.
        """
        try:
            self._log(f"Customer_{self.customer_id} behavior script destroyed")  # Log destruction with customer ID
        except AttributeError:
            print("[CUSTOMER] Destroyed without customer_id")  # Fallback log if customer_id not available
    
    def _on_update(self, event):
        """Handle update event (not used in the code, but potentially for periodic order creation).
        
        Checks if enough time has passed since the last order and creates a new order if so.
        """
        order_interval = dms.get("/app/customer/order_interval") or 10.0  # Get order interval from DMS or default to 10.0 seconds
        current_time = time.time()  # Get current time
        if (current_time - self._last_order_time) >= order_interval:  # Check if interval has passed
            self._create_order()  # Create a new order
            self._last_order_time = current_time  # Update last order time
            self._log(f"Customer_{self.customer_id}: Periodic order created")  # Log periodic order creation
    
    def _get_next_customer(self) -> int:
        """Generate the next customer ID.
        
        Increments the customer ID, formats it as two digits, updates DMS and prim attribute.
        Returns the new customer ID.
        """
        next_id = int(self.customer_id) + 1  # Increment customer ID
        self.customer_id = f"{next_id:02d}"  # Format as two digits
        dms.set("customer_id", next_id)  # Update DMS with new ID
        self.prim.CreateAttribute(f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:customerId", Sdf.ValueTypeNames.Int).Set(next_id)  # Update exposed attribute
        self._log(f"Generated next customer ID: {next_id}")  # Log new ID
        return next_id  # Return the new ID
    
    def _create_order(self) -> Order:
        """Create a new order.
        
        Increments the order counter, formats order ID, creates Order object, and processes it.
        Returns the created Order.
        """
        self.order_counter += 1  # Increment order counter
        order_id = f"{self.order_counter:02d}"  # Format order ID as two digits
        order = Order(self.customer_id, order_id)  # Create Order object
        self._log(f"Customer_{self.customer_id}: Created Order_{order_id}")  # Log order creation
        self._check_items_for_order(order)  # Check items for the order
        return order  # Return the order
    
    def _check_items_for_order(self, order) -> int:
        """Check the number of items for an order.
        
        Sets item count from order and logs it.
        Sends the order to the order processor.
        Returns the item count.
        """
        self.item_count = order.num_item  # Set item count from order
        self._log(f"Customer_{order.customer_id}: Order_{order.order_id}: Checked {self.item_count} items")  # Log item check
        self.send_order_to_order_processor(order)  # Send order to processor
        return self.item_count  # Return item count
    
    def send_order_to_order_processor(self, order):
        """Send the order to the order processor.
        
        Logs the send action and dispatches the event.
        """
        self._log(f"Send Order_{order.order_id} (Customer_{order.customer_id}, {order.num_item} items) to order processor")  # Log send action
        send_event_to_dispatcher(EVT_CUSTOMER_CREATED_ORDER, order)  # Dispatch the event
    
    def _retrieve_exposed_value(self, key, default: int = 0) -> str:
        """Retrieve an exposed value from the prim.
        
        Args:
            key: The attribute name to retrieve.
            default: Default value if not found.
        Returns:
            The value formatted as two digits.
        """
        full_path = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:{key}"  # Construct full path
        value = get_exposed_variable(self.prim, full_path)  # Get exposed value
        customer_id = int(value) if value is not None else default  # Convert to int or use default
        return f"{customer_id:02d}"  # Format as two digits
    
    def _log(self, message: str):
        """Log a message with simulation time."""
        print(f"{self._simulation_time()} [CUSTOMER] {message}")
    
    def _simulation_time(self) -> str:
        """Calculate and return the formatted simulation time."""
        start_time = getattr(self, '_start_time', time.time())  # Get start time or current time
        total_paused_time = getattr(self, '_total_paused_time', 0.0)  # Get paused time
        pause_start = getattr(self, '_pause_start', None)  # Get pause start time
        current_time = time.time()  # Get current time
        if pause_start is not None:
            total_paused_time += current_time - pause_start  # Add current pause duration
            self._total_paused_time = total_paused_time  # Update total paused time
        elapsed = current_time - start_time - total_paused_time  # Calculate elapsed time excluding pauses
        sec = int(elapsed)  # Convert to integer seconds
        h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60  # Convert seconds to hours, minutes, seconds
        return f"[{h:02d}:{m:02d}:{s:02d}]"  # Return formatted time string


# global function

# send event to dispatcher
def send_event_to_dispatcher(event_name, payload):
    """Send an event to the dispatcher with order details.
    
    Args:
        event_name: The name of the event to dispatch.
        payload: The Order object containing customer_id, order_id, and num_item.
    """
    event_dispatcher.dispatch_event(
        event_name=str(event_name),
        payload={
            "customer_id": payload.customer_id,
            "order_id": payload.order_id,
            "item_count": payload.num_item
        }
    )