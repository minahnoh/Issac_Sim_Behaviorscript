from omni.kit.scripting import BehaviorScript
import carb.eventdispatcher
import omni.kit.app
import carb.settings
import time
from pxr import Sdf
from typing import List

# Initialize the event dispatcher interface for sending and receiving events
event_dispatcher = carb.eventdispatcher.get_eventdispatcher_interface()
# Initialize settings interface for storing and retrieving simulation data
dms = carb.settings.get_settings()

# Event names for observation
EVT_CUSTOMER_CREATED_ORDER = "EVT_CUSTOMER_CREATED_ORDER"  # Event triggered when a customer creates an order
EVT_RETRIEVE_PALLET = "EVT_RETRIEVE_PALLET"  # Event triggered when a pallet is retrieved

# Event name for sending
EVT_ASK_PALLET_ASSIGNMENT = "EVT_ASK_PALLET_ASSIGNMENT"  # Event to request pallet assignment
JOB_POLICY = 50  # Number of items per job, used to split orders into manageable jobs


class Job:
    def __init__(self, job_id: int, item_count: int, order_id: int):
        """Initialize a Job object to represent a subset of an order.

        Args:
            job_id (int): Unique identifier for the job.
            item_count (int): Number of items in the job.
            order_id (int): Identifier of the order this job belongs to.
        """
        self.job_id = job_id  # Unique job identifier
        self.item_count = item_count  # Number of items in this job
        self.status = "pending"  # Job status: pending, assigned, or completed
        self.order_id = order_id  # Associated order identifier


class OrderProcessor(BehaviorScript):
    """Manages the processing of customer orders and job distribution in a simulation environment."""
    
    BEHAVIOR_NS = "OrderProcessorBehavior"  # Namespace for behavior attributes

    def on_init(self):
        """Initialize the OrderProcessor behavior script.

        Sets up the USD stage, job counter, job list, and time-related variables.
        Initializes event observers for customer orders and pallet retrieval.
        """
        self._stage = omni.usd.get_context().get_stage()  # Get the current USD stage
        self.job_counter = 0  # Initialize job counter
        self.job_list = []  # List to store job information
        self._total_paused_time = 0.0  # Total time the simulation was paused
        self._pause_start = None  # Timestamp when pause started
        self._current_job = None  # Reference to the current job being processed
        # Initialize observers for events
        self.order_observer = self.get_event_from_dispatcher(EVT_CUSTOMER_CREATED_ORDER, self._check_order_from_customer)
        self.pallet_observer = self.get_event_from_dispatcher(EVT_RETRIEVE_PALLET, self.job_completion)
        self.agv_observer = None  # Placeholder for AGV observer, initialized as needed
        # self._log("Order Processor initialized")  # Commented out initialization log

    def on_play(self):
        """Handle the start of the simulation.

        Sets the start time and resets paused time if not already set.
        """
        if not hasattr(self, '_start_time'):
            self._start_time = time.time()  # Set simulation start time
            self._total_paused_time = 0.0  # Reset total paused time
        # self._log("Order Processor started processing events")  # Commented out start log

    def on_pause(self):
        """Handle simulation pause.

        Records the time when the simulation is paused.
        """
        self._pause_start = time.time()  # Record pause start time
        # self._log("Order Processor paused")  # Commented out pause log

    def on_stop(self):
        """Handle simulation stop.

        Logs the stop event, cleans up time variables, resets job-related data in DMS,
        and clears the job list and counter.
        """
        self._log("Order Processor stopped")  # Log stop event
        if hasattr(self, '_start_time'):
            del self._start_time  # Delete start time attribute
        if hasattr(self, '_total_paused_time'):
            del self._total_paused_time  # Delete paused time attribute
        if hasattr(self, '_pause_start'):
            del self._pause_start  # Delete pause start attribute
        dms.set("/simulation/global_job_id", 0)  # Reset global job ID in DMS
        self.job_list = []  # Clear the job list
        self.job_counter = 0  # Reset job counter
        # self.on_init()  # Commented out reinitialization call

    def on_destroy(self):
        """Handle behavior destruction.

        Resets all event observers and logs the destruction event.
        """
        if hasattr(self, 'order_observer') and self.order_observer:
            self.order_observer.reset()  # Reset customer order observer
        if hasattr(self, 'pallet_observer') and self.pallet_observer:
            self.pallet_observer.reset()  # Reset pallet retrieval observer
        if hasattr(self, 'agv_observer') and self.agv_observer:
            self.agv_observer.reset()  # Reset AGV observer if initialized
        self._log("Order Processor Behavior Script Is Destroyed")  # Log destruction

    def _check_order_from_customer(self, event):
        """Process a customer order event.

        Extracts order details from the event payload and creates jobs for the order.

        Args:
            event: The event object containing the order payload.
        """
        order = event.payload if event else {}  # Extract payload or use empty dict
        customer_id = order.get("customer_id", "unknown")  # Get customer ID or default
        order_id = order.get("order_id", "unknown")  # Get order ID or default
        num_item = order.get("item_count", 0)  # Get item count or default
        self._log(f"Received Order_{order_id} (Customer_{customer_id}, {num_item} items)")  # Log order receipt
        self._create_jobs_for_order(order_id, num_item)  # Create jobs for the order

    def _create_jobs_for_order(self, order_id, item_count):
        """Split an order into multiple jobs and create events.

        Divides the order's items into jobs based on JOB_POLICY and adds them to the job list.

        Args:
            order_id: The ID of the order.
            item_count: The total number of items in the order.
        """
        job_count = (item_count + JOB_POLICY - 1) // JOB_POLICY  # Calculate number of jobs needed
        self._log(f"Order_{order_id}: Creating {job_count} jobs for {item_count} items")  # Log job creation
        for i in range(job_count):
            job_items = JOB_POLICY if i < job_count - 1 else item_count % JOB_POLICY or JOB_POLICY  # Determine items per job
            self.job_counter += 1  # Increment job counter
            self.job = Job(self.job_counter, job_items, order_id)  # Create new Job object
            self._log(f"Created Job_{self.job.job_id} with {self.job.item_count} items (Order_{order_id})")  # Log job creation
            # Add job to job_list as a dictionary
            self.job_list.append({"job_id": self.job.job_id, "item_count": self.job.item_count})
            self.ask_pallet_assignment(self.job)  # Request pallet assignment for the job

    def ask_pallet_assignment(self, job):
        """Request pallet assignment for a job.

        Sends an event to assign a pallet to the job.

        Args:
            job: The Job object to assign a pallet to.
        """
        self._send_event_to_dispatcher(EVT_ASK_PALLET_ASSIGNMENT, job)  # Dispatch pallet assignment event

    def job_completion(self, event):
        """Handle job completion event.

        Updates the job status to completed if the job ID matches the completed job ID in DMS.

        Args:
            event: The event object containing job completion details.
        """
        job_id = dms.get("simulation/completion_job")  # Get completed job ID from DMS
        if self.job.job_id == job_id:  # Check if current job matches completed job
            self._log(f"Job_{self.job.job_id} for Order_{self.job.order_id} is completed")  # Log completion

    def get_event_from_dispatcher(self, event_name, callback_func):
        """Subscribe to an event with a callback function.

        Args:
            event_name: The name of the event to observe.
            callback_func: The function to call when the event is triggered.
        Returns:
            The observer object for the event.
        """
        observer = event_dispatcher.observe_event(
            event_name=event_name,
            on_event=callback_func,
            order=0,
        )
        return observer

    def _send_event_to_dispatcher(self, event_name, payload):
        """Send an event to the dispatcher with job details.

        Args:
            event_name: The name of the event to dispatch.
            payload: The Job object containing job details.
        """
        event_dispatcher.dispatch_event(
            event_name=str(event_name),
            payload={
                "job_id": payload.job_id,
                "item_count": payload.item_count,
                "job_status": payload.status
            }
        )

    def simulation_time(self):
        """Calculate and return the formatted simulation time.

        Accounts for paused time to provide accurate simulation duration.
        Returns:
            A string in [HH:MM:SS] format representing the elapsed simulation time.
        """
        start_time = getattr(self, '_start_time', time.time())  # Get start time or current time
        total_paused_time = getattr(self, '_total_paused_time', 0.0)  # Get total paused time
        pause_start = getattr(self, '_pause_start', None)  # Get pause start time
        current_time = time.time()  # Get current time
        if pause_start is not None:
            total_paused_time += current_time - pause_start  # Add current pause duration
            self._total_paused_time = total_paused_time  # Update total paused time
            self._pause_start = None  # Prevent double-counting
        elapsed = current_time - start_time - total_paused_time  # Calculate elapsed time excluding pauses
        sec = int(elapsed)  # Convert to integer seconds
        h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60  # Convert to hours, minutes, seconds
        return f"[{h:02d}:{m:02d}:{s:02d}]"  # Return formatted time string

    def _log(self, msg):
        """Log a message with simulation time.

        Args:
            msg: The message to log.
        """
        print(f"{self.simulation_time()} [ORDER_PROCESSOR] {msg}")